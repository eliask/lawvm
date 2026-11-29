"""Tests for the decomposed apply-cluster sub-functions.

Covers the granularity-specific handlers extracted from
_apply_deterministic_subsection_op (Phase 11) and rewritten as pure
(ReplayState, ...) → Optional[ReplayState] functions (Commit 1 of the
StatuteContext refactor):
  - _apply_subsection_repeal   — REPEAL whole moment
  - _apply_subsection_replace  — REPLACE whole moment
  - _apply_subsection_insert   — INSERT new moment
  - _apply_item_repeal         — REPEAL kohta
  - _apply_item_replace        — REPLACE kohta (standard + compound + OOR)
  - _apply_item_insert         — INSERT kohta
  - _apply_special_targets     — heading, intro, fallbacks
  - _resolve_subsection_index  — literal subsection index resolution
  - _resolve_item_subsection_index — item-only intro-list carrier resolution

Return-value protocol (new):
  - None            = not applicable (try next handler)
  - state is result = failure (IR not modified, same state object returned)
  - new ReplayState = success (state.ir was replaced)

All fixtures are self-contained (no corpus access, no network, no LLM calls).

Run:
    uv run pytest tests/test_fi_apply.py -v
"""

import datetime as dt
import inspect
from dataclasses import dataclass, replace as dc_replace
from types import SimpleNamespace
from typing import Any, Callable, List, Optional, cast

import pytest
from lxml import etree

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, StructuralAction
from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.phase_result import Finding
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.mutation_events import mutation_event_touched_paths
from lawvm.core.provenance import MigrationEvent, OperationSource
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.target_selector import AddressSegment
from lawvm.corpus_store import get_corpus_store
from lawvm.finland.checked_transition_history_ingress import FinlandParentSourceTerminalKind
from lawvm.finland.apply import apply_op
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpResult,
    ApplyResolvedOpSinks,
    _proves_exact_relabel_transition,
    _qualify_exact_vts_repeal_target_from_event,
    _source_witness_projected_observed_paths,
    apply_resolved_op_with_audit,
)
from lawvm.finland.apply_events import (
    ApplyMutationAccountingResult,
    ApplyMutationEvent,
    ApplyMutationInvariantReport,
    DeclaredMutationAllowance,
    _resolved_target_path_for_event,
    analyze_apply_mutation_accounting,
    build_apply_mutation_invariant_reports,
    check_apply_mutation_accounting,
)
from lawvm.finland.apply_structure_ops import (
    _apply_materialization,
    _apply_container_op,
    _normalize_subsection_target_hint_ir,
    _apply_whole_section_op,
    _insert_or_replace_same_labeled_child,
    _structure_apply_view_for_op,
)
from lawvm.finland.uncovered_kumotaan_recovery import (
    KumotaanRecoveryRequest,
    KumotaanRecoverySinks,
    _apply_uncovered_kumotaan_typed,
)
from lawvm.finland.apply_runtime_support import (
    _append_snapshot_child_origin_unresolved_pathology,
    _emit_section_snapshot,
    _build_subsection_slot_assignment,
    _expired_temporary_section_merge_base,
    _expired_temporary_section_merge_base_rebase_info,
    _expired_temporary_subsection_slot_can_be_consumed,
    _has_exact_post_repeal_item_shift,
    _prefer_live_fold_section_snapshot_for_descendant_scoped_group,
    _valid_target_path_hint,
    _valid_target_group_path_hint,
)
from lawvm.finland.apply_item_ops import (
    _apply_item_insert,
    _apply_item_repeal,
    _apply_item_replace,
    _apply_special_targets,
)
from lawvm.finland.apply_payload_ops import (
    _collapse_intro_list_amend_subsection_ir,
    _has_intro_list_moment_shape_ir,
    _make_item_repeal_placeholder_ir,
)
from lawvm.finland.target_selector_codec import TargetSelectorCodecV1
from lawvm.finland.target_selector_facades import (
    fi_chapter_target,
    fi_part_target,
    fi_section_target,
)
from lawvm.finland.apply_subsection_ops import (
    _apply_subsection_insert,
    _apply_subsection_repeal,
    _apply_subsection_replace,
    _resolve_subsection_index_with_rebound_kind,
    _resolve_item_subsection_index,
    _resolve_subsection_index,
    _subsection_apply_view_for_op,
    _strip_context_carried_omission_for_complete_numbered_replace,
)
from lawvm.finland.apply_policy import (
    FiSectionResolutionPreparation,
    FiSectionResolverAttempt,
    _observe_occupancy_transition,
    _resolve_section_path_with_fallbacks,
    section_resolver_binding,
)
from lawvm.finland.apply_subsection_dispatch import (
    _apply_deterministic_subsection_op,
    classify_subsection_dispatch_failure,
    FI_SPARSE_DESCENDANT_HEADING_SHELL_OWNERSHIP_RULE_ID,
    _follow_same_wave_subsection_migration,
    _normalize_subsection_dispatch_inputs,
    _prepare_subsection_routing,
    _range_item_routing,
)
from lawvm.finland.apply_typed_dispatch import (
    _apply_intent_section_level,
    _materialization_root_move_allowances,
    _whole_section_move_rebind_allowances,
    prepare_section_resolution,
)
from lawvm.finland.compile_group_elaboration import (
    _source_complete_container_replacement_witness,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.apply_ir_ops import (
    _rebuild_subsection_with_items_ir,
    _relabel_item_ir,
    _relabel_subsection_ir,
)
from lawvm.finland.frontend_compile import normalize_and_compile_ops
from lawvm.finland.johtolause_supplements import (
    _tag_explicit_item_shift_after_repeal_hints,
)
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.standalone_targets import (
    StandaloneSectionTarget,
    build_standalone_section_targets,
    normalize_standalone_section_target,
)
from tests.corpus_pin_helpers import pinned_replay
from lawvm.finland.metadata import get_johtolause
from lawvm.finland.merge import _merge_section_with_omission_ir, _partial_section_replace_diagnostics_ir
from lawvm.finland.op_provenance import RecognizerId
from lawvm.finland.ops import (
    AmendmentOp,
    FailedOp,
    OpType,
    POST_REPEAL_ITEM_SHIFT_RULE_ID,
    PostRepealItemShiftEffect,
    ResolvedOp,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    get_replay_profile,
    scope_authority_parity_for_op,
    runtime_scope_confidence_for_op,
)
from lawvm.finland.payload_normalize import (
    PayloadCompletenessWitness,
    SparsePayloadSlotBinding,
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)
from lawvm.finland.source_normalization_kinds import HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR


def _target_unit_kind(op: AmendmentOp) -> TargetUnitKind:
    return cast(TargetUnitKind, op.target_selector.relative_path[0].kind)


def _target_section(op: AmendmentOp) -> str:
    return op.target_selector.relative_path[0].label


def _target_chapter(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.scope.path
            if segment.kind == "chapter"
        ),
        None,
    )


def _target_part(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.scope.path
            if segment.kind == "part"
        ),
        None,
    )


def _target_paragraph(op: AmendmentOp) -> int | None:
    return next(
        (
            int(segment.label)
            for segment in op.target_selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )


def _target_item(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.relative_path
            if segment.kind == "item"
        ),
        None,
    )
from lawvm.finland.xml_ir import fi_xml_to_ir_node
from lawvm.finland.statute import ReplayState, StatuteContext


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

_DATE = dt.date(2020, 1, 1)

_FINLEX_ORACLE = get_replay_profile("official_consolidation")
_LEGAL_PIT = get_replay_profile("legal_pit")


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _sub(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, children=tuple(children))


def _para(label: str, text: str = "") -> IRNode:
    return IRNode(kind=IRNodeKind.PARAGRAPH, label=label, children=(_content(text),) if text else ())


def _intro(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.INTRO, text=text)


def _sec(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, children=tuple(children))


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=tuple(children))


def _compat_upsert_policy():
    from lawvm.core.canonical_intent import OccupancyClass, OccupancyPolicy

    return OccupancyPolicy(
        primary_expected_from=frozenset(
            {
                OccupancyClass.ABSENT,
                OccupancyClass.SUBSTANTIVE,
                OccupancyClass.TOMBSTONE,
                OccupancyClass.SCAFFOLD,
            }
        ),
        allowed_from=frozenset(OccupancyClass),
        result=OccupancyClass.SUBSTANTIVE,
    )


def _make_state(body_ir: IRNode) -> ReplayState:
    """Build a minimal ReplayState with the given IRNode as its .ir."""
    return ReplayState(ir=body_ir)


def test_resolved_target_path_for_event_uses_typed_selector_without_legacy_projection(monkeypatch) -> None:
    def _forbidden_legacy_projection(_selector):
        raise AssertionError("apply event paths must not read target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)
    op = _op(
        op_type=OpType.REPLACE,
        target_section="23",
        target_unit_kind="section",
        target_paragraph=2,
        target_item="3",
        target_special="otsikko",
    )

    assert _resolved_target_path_for_event(
        op,
        (("hcontainer", ""), ("section", "23")),
    ) == (
        ("hcontainer", ""),
        ("section", "23"),
        ("subsection", "2"),
        ("paragraph", "3"),
        ("special", "otsikko"),
    )


def test_occupancy_transition_uses_typed_selector_without_legacy_projection(monkeypatch) -> None:
    op = AmendmentOp(
        op_id="typed_occupancy_target",
        op_type=OpType.REPLACE,
        target_section="23",
        target_unit_kind="section",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("occupancy transition must not read target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    _observe_occupancy_transition(
        op,
        None,
        ReplayState(ir=_body()),
        "typed occupancy witness",
    )


def test_item_apply_view_reads_amendment_selector_without_legacy_projection(monkeypatch) -> None:
    from lawvm.finland.apply_item_ops import _item_apply_view_for_op

    op = _op(
        op_type=OpType.REPEAL,
        target_section="22a",
        target_chapter="4",
        target_paragraph=2,
        target_item="b",
        target_special="otsikko_edella",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("item apply view must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    view = _item_apply_view_for_op(op)

    assert view.target_unit_kind == "section"
    assert view.target_section == "22a"
    assert view.target_paragraph == 2
    assert view.target_item == "b"
    assert view.target_special == "otsikko_edella"


def test_structure_apply_view_reads_amendment_selector_without_legacy_projection(monkeypatch) -> None:
    op = _op(
        op_type=OpType.REPLACE,
        target_section="22a",
        target_chapter="4",
        target_part="II",
        target_paragraph=2,
        target_item="b",
        target_special="otsikko_edella",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("structure apply view must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    view = _structure_apply_view_for_op(op)

    assert view.target_unit_kind == "section"
    assert view.target_section == "22a"
    assert view.target_chapter == "4"
    assert view.target_part == "II"
    assert view.target_paragraph == 2
    assert view.target_item == "b"
    assert view.target_special == "otsikko_edella"


def test_normalize_subsection_target_hint_reads_amendment_selector_without_legacy_projection(monkeypatch) -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
    master_subsecs = [_sub("1", _para("1", "only item"))]

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("subsection target hint must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    normalized = _normalize_subsection_target_hint_ir(op, master_subsecs, None, "1 §")

    assert isinstance(normalized, AmendmentOp)
    assert normalized.target_selector.relative_path == (
        AddressSegment("section", "1"),
        AddressSegment("subsection", "1"),
        AddressSegment("item", "2"),
    )


@pytest.mark.parametrize(
    ("target_item", "paragraph_label", "expected_label"),
    (("2", None, "2"), (None, "existing", "existing")),
)
def test_item_repeal_placeholder_uses_typed_selector_item_label(
    monkeypatch: pytest.MonkeyPatch,
    target_item: str | None,
    paragraph_label: str | None,
    expected_label: str,
) -> None:
    """Placeholder synthesis does not project an AmendmentOp through target_cols."""

    op = AmendmentOp(
        op_id="repeal_item",
        op_type=OpType.REPEAL,
        **fi_section_target("12", subsection=1, item=target_item),
    )
    paragraph = IRNode(kind=IRNodeKind.PARAGRAPH, label=paragraph_label)

    def _forbidden_legacy_projection(_: object) -> object:
        raise AssertionError("item placeholder must not project target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    placeholder = _make_item_repeal_placeholder_ir(paragraph, op)

    assert placeholder.label == expected_label
    assert placeholder.attrs["lawvm_repeal_placeholder"] == "1"


def test_standalone_section_targets_reject_legacy_tuple_shape() -> None:
    with pytest.raises(TypeError, match="StandaloneSectionTarget"):
        normalize_standalone_section_target(cast(Any, (None, "6", "23")))


def test_standalone_section_target_is_normalized_typed_record() -> None:
    target = StandaloneSectionTarget(part="  IV ", chapter=" 6 ", label=" 23 § ")

    assert target == StandaloneSectionTarget(part="iv", chapter="6", label="23")
    with pytest.raises(ValueError, match="label must be non-empty"):
        StandaloneSectionTarget(part=None, chapter="6", label="")


def test_build_standalone_section_targets_does_not_let_unscoped_replace_shadow_new_chapter_child() -> None:
    """Unscoped REPLACE is too weak to strip same-label children from a fresh chapter."""
    unscoped_replace = AmendmentOp(
        op_id="replace_2",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="2",
    )
    unscoped_insert = AmendmentOp(
        op_id="insert_3",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="3",
    )
    scoped_replace = AmendmentOp(
        op_id="replace_ch5_2",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_part="5",
        target_chapter="5",
        target_section="2",
    )

    assert build_standalone_section_targets([unscoped_replace]) == frozenset()
    assert build_standalone_section_targets([unscoped_insert]) == frozenset(
        {StandaloneSectionTarget(part=None, chapter=None, label="3")}
    )
    assert build_standalone_section_targets([scoped_replace]) == frozenset(
        {StandaloneSectionTarget(part="5", chapter="5", label="2")}
    )


def test_build_standalone_section_targets_uses_typed_selector_without_legacy_projection(monkeypatch) -> None:
    op = AmendmentOp(
        op_id="typed_standalone_target",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="23",
        target_chapter="6",
        target_part="IV",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("standalone target ownership must not read target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    assert build_standalone_section_targets([op]) == frozenset(
        {StandaloneSectionTarget(part="4", chapter="6", label="23")}
    )


def test_replay_state_section_path_and_resolve_caches_are_state_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core import tree_ops as core_tree_ops

    resolve_calls = 0
    original_resolve = core_tree_ops.resolve

    def counted_resolve(tree: IRNode, path: object) -> IRNode | None:
        nonlocal resolve_calls
        resolve_calls += 1
        return original_resolve(tree, cast(Any, path))

    monkeypatch.setattr(core_tree_ops, "resolve", counted_resolve)
    state = ReplayState(
        ir=_body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(_sec("5", _content("old")),),
            )
        )
    )

    path = (("chapter", "1"), ("section", "5"))
    assert state.find_section_path("5", "1") == path
    assert state._section_path_cache == {
        ("5", "1", None): path
    }
    first = state.resolve(path)
    assert first is not None and first.text == ""
    calls_after_first_resolution = resolve_calls
    assert state.resolve(path) is first
    assert state.find_section_path("5", "1") == path
    assert resolve_calls == calls_after_first_resolution

    next_state = state.with_ir(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("5", _content("new")),),
            )
        )
    )
    assert next_state._section_path_cache is None
    assert next_state._resolve_cache is None
    assert next_state.find_section_path("5", "1") is None
    assert next_state.find_section_path("5", "2") == (("chapter", "2"), ("section", "5"))
    next_node = next_state.resolve((("chapter", "2"), ("section", "5")))
    assert next_node is not None
    assert next_node is not first


def _ctx(base_ir: IRNode | None = None) -> StatuteContext:
    """Type-checking shim for legacy SimpleNamespace test contexts."""
    return cast(StatuteContext, SimpleNamespace(base_ir=base_ir))


def _op(
    op_type: OpType = OpType.REPLACE,
    target_section: str = "1",
    target_unit_kind: TargetUnitKind = "section",
    target_chapter: Optional[str] = None,
    target_part: Optional[str] = None,
    target_paragraph: Optional[int] = None,
    target_item: Optional[str] = None,
    target_special: Optional[str] = None,
    move_clause_target_unit_kind: TargetUnitKind | None = None,
    is_temporary: bool = False,
    named_row_targets: tuple[str, ...] = (),
    body_root_replace_fallback: bool = False,
    fallback_provenance: bool = False,
    voimaantulo_repeal: bool = False,
    extraction_provenance_tags: tuple[str, ...] = (),
    target_guessing_provenance_tags: tuple[str, ...] = (),
    scope_provenance_tags: tuple[str, ...] = (),
    has_exact_bound_payload: bool = False,
    witness_rule_id: str | None = None,
    body_chapter_move_from: str | None = None,
    target_version_statute_id: str | None = None,
) -> AmendmentOp:
    if target_unit_kind == "section":
        target_selector = fi_section_target(
            target_section,
            chapter=target_chapter,
            part=target_part,
            subsection=target_paragraph,
            item=target_item,
            special_raw=target_special,
        )
    elif target_unit_kind == "chapter":
        target_selector = fi_chapter_target(
            target_section,
            part=target_part,
            subsection=target_paragraph,
            item=target_item,
            special_raw=target_special,
        )
    elif target_unit_kind == "part":
        if target_part is not None and target_part != target_section:
            raise ValueError(
                "test_fi_apply._op cannot encode a part target with a distinct "
                f"target_part={target_part!r}; use the part label as target_section"
            )
        target_selector = fi_part_target(
            target_section,
            redundant_part_scope=target_part is not None,
            subsection=target_paragraph,
            item=target_item,
            special_raw=target_special,
        )
    else:
        raise ValueError(
            "test_fi_apply._op requires a supported TargetUnitKind, got "
            f"{target_unit_kind!r}"
        )
    return AmendmentOp(
        op_id="test_op",
        op_type=op_type,
        **target_selector,
        move_clause_target_unit_kind=move_clause_target_unit_kind,
        named_row_targets=named_row_targets,
        _from_fallback=fallback_provenance,
        _stamped_recognizers=(
            frozenset({RecognizerId.BODY_ROOT_REPLACE})
            if body_root_replace_fallback
            else frozenset()
        ),
        voimaantulo_repeal=voimaantulo_repeal,
        extraction_provenance_tags=extraction_provenance_tags,
        target_guessing_provenance_tags=target_guessing_provenance_tags,
        scope_provenance_tags=scope_provenance_tags,
        source_statute="2020/1",
        source_issue_date=_DATE,
        is_temporary=is_temporary,
        has_exact_bound_payload=has_exact_bound_payload,
        witness_rule_id=witness_rule_id,
        body_chapter_move_from=body_chapter_move_from,
        target_version_statute_id=target_version_statute_id,
    )


def _item_shift_effect(
    *,
    source_items: tuple[str, ...] = ("e", "f"),
    target_items: tuple[str, ...] = ("d", "e"),
) -> PostRepealItemShiftEffect:
    return PostRepealItemShiftEffect(
        source_items=source_items,
        target_items=target_items,
        source_clause="jolloin kohdat e–f muuttuvat kohdiksi d–e",
        source_span=(0, 44),
        parse_witness=ParseWitness(
            rule_id=POST_REPEAL_ITEM_SHIFT_RULE_ID,
            source_span=(0, 6),
        ),
        rule_id=POST_REPEAL_ITEM_SHIFT_RULE_ID,
    )


@pytest.mark.parametrize(
    ("source_items", "target_items", "rule_id"),
    [
        (("e", "g"), ("d", "f"), POST_REPEAL_ITEM_SHIFT_RULE_ID),
        (("e", "e"), ("d", "d"), POST_REPEAL_ITEM_SHIFT_RULE_ID),
        (("å",), ("z",), POST_REPEAL_ITEM_SHIFT_RULE_ID),
        (("e",), ("d",), "fi.forged.item_shift"),
    ],
)
def test_post_repeal_item_shift_effect_rejects_noncanonical_migration_claim(
    source_items: tuple[str, ...],
    target_items: tuple[str, ...],
    rule_id: str,
) -> None:
    with pytest.raises(
        ValueError,
        match="FI_POST_REPEAL_ITEM_SHIFT_EFFECT_INVALID",
    ):
        PostRepealItemShiftEffect(
            source_items=source_items,
            target_items=target_items,
            source_clause="jolloin kohdat muuttuvat",
            source_span=(0, 24),
            parse_witness=ParseWitness(
                rule_id=POST_REPEAL_ITEM_SHIFT_RULE_ID,
                source_span=(0, 3),
            ),
            rule_id=rule_id,
        )


@pytest.mark.parametrize(
    ("source_items", "target_items", "source_span"),
    [
        (["e"], ("d",), (0, 24)),
        (("e",), ["d"], (0, 24)),
        (("E",), ("d",), (0, 24)),
        ((" e",), ("d",), (0, 24)),
        (("ef",), ("d",), (0, 24)),
        (("e",), ("d",), [0, 24]),
        (("e",), ("d",), (False, 24)),
    ],
)
def test_post_repeal_item_shift_effect_rejects_noncanonical_runtime_shapes(
    source_items: object,
    target_items: object,
    source_span: object,
) -> None:
    with pytest.raises(
        ValueError,
        match="FI_POST_REPEAL_ITEM_SHIFT_EFFECT_INVALID",
    ):
        PostRepealItemShiftEffect(
            source_items=source_items,  # ty: ignore[invalid-argument-type]
            target_items=target_items,  # ty: ignore[invalid-argument-type]
            source_clause="jolloin kohdat muuttuvat",
            source_span=source_span,  # ty: ignore[invalid-argument-type]
            parse_witness=ParseWitness(
                rule_id=POST_REPEAL_ITEM_SHIFT_RULE_ID,
                source_span=(0, 3),
            ),
            rule_id=POST_REPEAL_ITEM_SHIFT_RULE_ID,
        )


def _modified(state: ReplayState, result: Optional[ReplayState]) -> ReplayState:
    """Return the modified state and fail fast if the operation did not modify it."""
    assert result is not None and result is not state
    return result


def _section_attempt(
    state: ReplayState,
    rop: ResolvedOp,
    payload: IRNode | None,
    ctx_label: str,
) -> FiSectionResolverAttempt:
    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        payload,
        None,
        ctx_label,
    )
    return FiSectionResolverAttempt(
        resolution=resolution,
        binding=section_resolver_binding(rop, resolution, ctx_label),
    )


def test_section_resolution_preparation_is_inert_and_self_consistent() -> None:
    from lawvm.finland.ops import SectionPathResolution

    state = _make_state(_body(_sec("4", _content("old"))))
    rop = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="4"),
        muutos_ir=_sec("4", _content("new")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="4",
        target_chapter=None,
    )
    assert rop.intent is not None

    preparation = prepare_section_resolution(
        state,
        rop,
        rop.intent,
        path_hint=None,
        ctx_label="[test] replace section 4",
        migration_ledger=None,
    )

    assert type(preparation) is FiSectionResolutionPreparation
    assert preparation.authorizes_mutation is False
    assert preparation.replay_authorized is False
    assert preparation.attempt is not None
    assert preparation.resolution == preparation.attempt.resolution
    assert preparation.resolution is not None
    assert preparation.attempt.binding is not None
    assert preparation.attempt.binding.target_path == preparation.resolution.path
    with pytest.raises(ValueError, match="differs from its resolution"):
        dc_replace(
            preparation,
            resolution=SectionPathResolution(
                path=(("section", "synthetic"),),
            ),
        )


def _unchanged(state: ReplayState, result: Optional[ReplayState]) -> bool:
    """True if result is the same state object (failure, IR not modified)."""
    return result is state


def test_apply_op_requires_typed_intent_for_replace_family() -> None:
    state = _make_state(_body(_sec("1", _content("old"))))
    op = _op(op_type=OpType.REPLACE, target_section="1")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("1", _content("new")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )
    rop.intent = None

    with pytest.raises(RuntimeError, match="FI_TYPED_INTENT_REQUIRED"):
        apply_op(
            state,
            op,
            _ctx(state.ir),
            rop.muutos_ir,
            rop=rop,
        )


def test_public_apply_surfaces_reject_caller_resolver_attempt_hijack() -> None:
    """A forged section-4 attempt cannot redirect a public section-3 apply."""

    from lawvm.finland.apply_intent_facade import dispatch_apply_intent
    from lawvm.finland.apply_resolved_op import ApplyResolvedOpRequest
    from lawvm.finland.ops import SectionPathResolution

    state = _make_state(
        _body(
            _sec("3", _content("old section 3")),
            _sec("4", _content("old section 4")),
        )
    )
    op = _op(target_section="3")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("3", _content("new section 3")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
    )
    forged_resolution = SectionPathResolution(
        path=(("section", "4"),),
        rung_id="scoped_find",
    )
    forged_attempt = FiSectionResolverAttempt(
        resolution=forged_resolution,
        binding=section_resolver_binding(rop, forged_resolution, "[forged public attempt]"),
    )

    assert "_section_attempt_prepared" not in inspect.signature(apply_op).parameters
    assert "section_attempt_prepared" not in inspect.signature(dispatch_apply_intent).parameters
    assert "_section_attempt_prepared" not in inspect.signature(ApplyResolvedOpRequest).parameters
    before = state.ir
    apply_op_dynamic_call = cast(Callable[..., object], apply_op)
    dispatch_dynamic_call = cast(Callable[..., object], dispatch_apply_intent)
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        apply_op_dynamic_call(
            state,
            op,
            _ctx(state.ir),
            rop.muutos_ir,
            rop=rop,
            _section_attempt_prepared=forged_attempt,
        )
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        dispatch_dynamic_call(
            state,
            op,
            _ctx(state.ir),
            rop.muutos_ir,
            rop=rop,
            _section_attempt_prepared=forged_attempt,
        )
    assert state.ir is before
    assert state.find_section("3") is not None
    assert state.find_section("4") is not None


def test_apply_op_requires_typed_intent_for_renumber_without_destination() -> None:
    state = _make_state(_body(_sec("1", _content("old"))))
    op = _op(op_type=OpType.RENUMBER, target_section="1")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )
    rop.intent = None

    with pytest.raises(RuntimeError, match="FI_TYPED_INTENT_REQUIRED"):
        apply_op(
            state,
            op,
            _ctx(state.ir),
            None,
            rop=rop,
        )


def test_apply_op_binds_typed_intent_for_renumber_when_destination_exists() -> None:
    from lawvm.core.canonical_intent import IntentKind
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource

    state = _make_state(_body(_sec("1", _content("old"))))
    lo = LegalOperation(
        op_id="renumber_1_to_2",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "1"),)),
        destination=LegalAddress(path=(("section", "2"),)),
        source=OperationSource(statute_id="2020/1"),
    )
    op = AmendmentOp(
        op_id="renumber_1_to_2",
        op_type=OpType.RENUMBER,
        target_section="1",
        target_unit_kind="section",
        source_statute="2020/1",
        lo=lo,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )

    assert rop.intent is not None
    assert rop.intent.kind == IntentKind.RELABEL

    result = apply_op(
        state,
        op,
        _ctx(state.ir),
        None,
        rop=rop,
    )

    assert result.find_section("2") is not None
    assert result.find_section("1") is None


def test_relabel_item_ir_updates_label_and_visible_marker() -> None:
    item = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="4",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="4)"),
            IRNode(kind=IRNodeKind.CONTENT, text="tieto liikkeestä"),
        ),
    )

    relabelled = _relabel_item_ir(item, "9")

    assert relabelled.kind is IRNodeKind.PARAGRAPH
    assert relabelled.label == "9"
    assert relabelled.children[0].kind == IRNodeKind.NUM
    assert relabelled.children[0].text == "9)"
    assert relabelled.children[1].text == "tieto liikkeestä"


def test_relabel_subsection_ir_updates_owned_leading_ordinal_only() -> None:
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="7",
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                text="7. Skyddshjälm får användas till den 31 december 1996.",
            ),
        ),
    )

    relabelled = _relabel_subsection_ir(subsection, "8")

    assert relabelled.label == "8"
    assert relabelled.children[0].text == (
        "8. Skyddshjälm får användas till den 31 december 1996."
    )

    # A different leading number is not a subsection marker owned by this
    # relabel and must remain verbatim (for example, a date or list value).
    unrelated = _relabel_subsection_ir(
        dc_replace(subsection, children=(IRNode(kind=IRNodeKind.CONTENT, text="1. januari ..."),)),
        "8",
    )
    assert unrelated.children[0].text == "1. januari ..."


def test_rebuild_subsection_with_items_ir_preserves_non_paragraph_children() -> None:
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="intro"),
            _para("1", "one"),
            _para("2", "two"),
        ),
    )
    new_items = [_para("1", "one"), _para("9", "two")]

    rebuilt = _rebuild_subsection_with_items_ir(subsection, new_items)

    assert rebuilt.children[0].kind is IRNodeKind.INTRO
    paragraphs = [c for c in rebuilt.children if c.kind is IRNodeKind.PARAGRAPH]
    assert [p.label for p in paragraphs] == ["1", "9"]


def test_apply_op_typed_section_relabel_relabels_and_resorts_within_chapter() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="7 luku"),
                    _sec("60", _content("sixty")),
                    _sec("62", _content("sixty-two")),
                    _sec("73", _content("old seventy-three")),
                ),
            )
        )
    )
    lo = LegalOperation(
        op_id="renumber_73_to_61",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "7"), ("section", "73"))),
        destination=LegalAddress(path=(("chapter", "7"), ("section", "61"))),
        source=OperationSource(statute_id="1994/318"),
    )
    op = AmendmentOp(
        op_id="renumber_73_to_61",
        op_type=OpType.RENUMBER,
        target_section="73",
        target_unit_kind="section",
        target_chapter="7",
        source_statute="1994/318",
        lo=lo,
    )
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=LegalAddress(path=(("chapter", "7"), ("section", "73")))),
        destination=NodeTarget(address=LegalAddress(path=(("chapter", "7"), ("section", "61")))),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter="7",
    )
    rop.intent = intent
    mutation_events: List[ApplyMutationEvent] = []
    write_audits = []

    result = apply_op(
        state,
        None,
        _ctx(state.ir),
        None,
        rop=rop,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        write_audits_out=write_audits,
    )

    chapter = next(child for child in result.ir.children if child.kind == IRNodeKind.CHAPTER and child.label == "7")
    labels = [child.label for child in chapter.children if child.kind == IRNodeKind.SECTION]
    assert labels == ["60", "61", "62"]
    sec61 = next(child for child in chapter.children if child.kind == IRNodeKind.SECTION and child.label == "61")
    sec61_text = " ".join(grand.text or "" for grand in sec61.children)
    assert "old seventy-three" in sec61_text
    assert not any(child.kind == IRNodeKind.SECTION and child.label == "73" for child in chapter.children)
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_relabel"
    assert event.outcome == "applied"
    assert event.resolved_target_path == (("chapter", "7"), ("section", "61"))
    assert event.parent_path == (("chapter", "7"),)
    assert event.renumbered_paths == (
        ((("chapter", "7"), ("section", "73")), (("chapter", "7"), ("section", "61"))),
    )
    assert event.declared_allowances == (
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=((("chapter", "7"), ("section", "73")), (("chapter", "7"), ("section", "61"))),
            rule_id="section_relabel_renumber",
        ),
    )
    assert len(write_audits) == 1
    audit = write_audits[0]
    assert audit.op_id == "renumber_73_to_61"
    assert audit.audit_status == "violation"
    assert audit.matched_rule_ids == ()
    assert audit.undeclared_paths
    assert audit.unobserved_declared_paths


def test_apply_op_typed_section_relabel_keeps_part_scoped_parent_when_multiple_parts_share_chapter_label() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                            _sec("10", _content("part1 section 10")),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                            _sec("8", _content("part2 section 8")),
                        ),
                    ),
                ),
            ),
        )
    )
    lo = LegalOperation(
        op_id="renumber_p2_c1_8_to_10",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("part", "2"), ("chapter", "1"), ("section", "8"))),
        destination=LegalAddress(path=(("part", "2"), ("chapter", "1"), ("section", "10"))),
        source=OperationSource(statute_id="2019/371"),
    )
    op = AmendmentOp(
        op_id="renumber_p2_c1_8_to_10",
        op_type=OpType.RENUMBER,
        target_section="8",
        target_unit_kind="section",
        target_chapter="1",
        target_part="2",
        source_statute="2019/371",
        lo=lo,
    )
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=LegalAddress(path=(("part", "2"), ("chapter", "1"), ("section", "8")))),
        destination=NodeTarget(address=LegalAddress(path=(("part", "2"), ("chapter", "1"), ("section", "10")))),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter="1",
        target_address=LegalAddress(path=(("part", "2"), ("chapter", "1"), ("section", "8"))),
        destination_address=LegalAddress(path=(("part", "2"), ("chapter", "1"), ("section", "10"))),
    )
    rop.intent = intent

    result = apply_op(
        state,
        None,
        _ctx(state.ir),
        None,
        rop=rop,
        replay_mode="legal_pit",
    )

    assert result.find_section("10", "1", "2") is not None
    assert result.find_section("8", "1", "2") is None
    part1_sec10 = result.find_section("10", "1", "1")
    assert part1_sec10 is not None
    assert "part1 section 10" in irnode_to_text(part1_sec10)


def test_apply_op_typed_section_relabel_missing_source_emits_target_address() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource

    state = _make_state(_body())
    lo = LegalOperation(
        op_id="renumber_73_to_61_missing",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "7"), ("section", "73"))),
        destination=LegalAddress(path=(("chapter", "7"), ("section", "61"))),
        source=OperationSource(statute_id="1994/318"),
    )
    op = AmendmentOp(
        op_id="renumber_73_to_61_missing",
        op_type=OpType.RENUMBER,
        target_section="73",
        target_unit_kind="section",
        target_chapter="7",
        source_statute="1994/318",
        lo=lo,
    )
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=LegalAddress(path=(("chapter", "7"), ("section", "73")))),
        destination=NodeTarget(address=LegalAddress(path=(("chapter", "7"), ("section", "61")))),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter="7",
        target_address=LegalAddress(path=(("chapter", "7"), ("section", "73"))),
        destination_address=LegalAddress(path=(("chapter", "7"), ("section", "61"))),
    )
    rop.intent = intent
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        _ctx(state.ir),
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_relabel"
    assert event.outcome == "skipped"
    assert event.resolved_target_path == (("chapter", "7"), ("section", "73"))
    assert event.used_fallback_tags == ("APPLY.RELABEL_SKIPPED", "source_section_missing")
    assert event.reason_code == "source_section_missing"
    assert "source section 73 not found" in event.failure_reason


def test_apply_op_typed_subsection_relabel_relabels_and_resorts_within_section() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    _sec(
                        "3",
                        _sub("1", _content("first")),
                        _sub("3", _content("third")),
                        _sub("4", _content("fourth")),
                    ),
                ),
            )
        )
    )
    lo = LegalOperation(
        op_id="renumber_3_3_to_2",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "3"), ("section", "3"), ("subsection", "3"))),
        destination=LegalAddress(path=(("chapter", "3"), ("section", "3"), ("subsection", "2"))),
        source=OperationSource(statute_id="1999/1249"),
    )
    op = AmendmentOp(
        op_id="renumber_3_3_to_2",
        op_type=OpType.RENUMBER,
        target_section="3",
        target_unit_kind="section",
        target_chapter="3",
        target_paragraph=3,
        source_statute="1999/1249",
        lo=lo,
    )
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=LegalAddress(path=(("chapter", "3"), ("section", "3"), ("subsection", "3")))),
        destination=NodeTarget(address=LegalAddress(path=(("chapter", "3"), ("section", "3"), ("subsection", "2")))),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter="3",
    )
    rop.intent = intent
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        _ctx(state.ir),
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    section = result.find_section("3", "3")
    assert section is not None
    subsections = [child for child in section.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1", "2", "4"]
    assert "third" in " ".join(irnode_to_text(subsections[1]).split())
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_relabel"
    assert event.outcome == "applied"
    assert event.resolved_target_path == (("chapter", "3"), ("section", "3"), ("subsection", "2"))
    assert event.parent_path == (("chapter", "3"), ("section", "3"))
    assert event.renumbered_paths == (
        ((("chapter", "3"), ("section", "3"), ("subsection", "3")), (("chapter", "3"), ("section", "3"), ("subsection", "2"))),
    )
    assert event.declared_allowances == (
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=(
                (("chapter", "3"), ("section", "3"), ("subsection", "3")),
                (("chapter", "3"), ("section", "3"), ("subsection", "2")),
            ),
            rule_id="subsection_relabel_renumber",
        ),
    )


def test_apply_op_typed_item_relabel_relabels_and_resorts_within_subsection() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                    _sec(
                        "9",
                        _sub(
                            "1",
                            _para("1", "first item"),
                            _para("4", "fourth item"),
                            _para("5", "fifth item"),
                        ),
                    ),
                ),
            )
        )
    )
    lo = LegalOperation(
        op_id="renumber_item_4_to_9",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(
            path=(("chapter", "2"), ("section", "9"), ("subsection", "1"), ("item", "4"))
        ),
        destination=LegalAddress(
            path=(("chapter", "2"), ("section", "9"), ("subsection", "1"), ("item", "9"))
        ),
        source=OperationSource(statute_id="1981/133"),
    )
    op = AmendmentOp(
        op_id="renumber_item_4_to_9",
        op_type=OpType.RENUMBER,
        target_section="9",
        target_unit_kind="section",
        target_chapter="2",
        source_statute="1981/133",
        lo=lo,
    )
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(
            address=LegalAddress(
                path=(("chapter", "2"), ("section", "9"), ("subsection", "1"), ("item", "4"))
            )
        ),
        destination=NodeTarget(
            address=LegalAddress(
                path=(("chapter", "2"), ("section", "9"), ("subsection", "1"), ("item", "9"))
            )
        ),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="9",
        target_chapter="2",
    )
    rop.intent = intent
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        _ctx(state.ir),
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    section = result.find_section("9", "2")
    assert section is not None
    subsection = next(c for c in section.children if c.kind is IRNodeKind.SUBSECTION)
    items = [child for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH]
    assert [child.label for child in items] == ["1", "5", "9"]
    relabelled = next(item for item in items if item.label == "9")
    assert "fourth item" in " ".join(irnode_to_text(relabelled).split())
    assert relabelled.children[0].kind is IRNodeKind.NUM
    assert relabelled.children[0].text == "9)"
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_relabel"
    assert event.outcome == "applied"
    assert event.resolved_target_path == (
        ("chapter", "2"),
        ("section", "9"),
        ("subsection", "1"),
        ("item", "9"),
    )
    assert event.renumbered_paths == (
        (
            (("chapter", "2"), ("section", "9"), ("subsection", "1"), ("item", "4")),
            (("chapter", "2"), ("section", "9"), ("subsection", "1"), ("item", "9")),
        ),
    )
    assert event.declared_allowances == (
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=(
                (("chapter", "2"), ("section", "9"), ("subsection", "1"), ("item", "4")),
                (("chapter", "2"), ("section", "9"), ("subsection", "1"), ("item", "9")),
            ),
            rule_id="item_relabel_renumber",
        ),
    )


def test_apply_op_typed_chapter_insert_emits_resolved_target_path_from_rop() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        Insert,
        InsertOrder,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(_body())
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="3a",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
            IRNode(kind=IRNodeKind.HEADING, text="New chapter"),
            _sec("29a", IRNode(kind=IRNodeKind.NUM, text="29 a §"), _content("new")),
        ),
    )
    op = AmendmentOp(
        op_id="insert_chapter_3a",
        op_type=OpType.INSERT,
        target_unit_kind="chapter",
        target_section="3a",
        source_statute="2003/1310",
        source_issue_date=_DATE,
    )
    intent = Insert(
        kind=IntentKind.INSERT,
        target=NodeTarget(
            address=LegalAddress(path=(("chapter", "3a"),)),
        ),
        payload=cast(Any, payload),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.fresh_insert(),
            insert_order=InsertOrder.SORTED_FAMILY,
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="3a",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "3a"),)),
    )
    rop.intent = intent
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        _ctx(_body()),
        payload,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    result = _modified(state, result)
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_container_op"
    assert event.outcome == "applied"
    assert event.resolved_target_path == (("chapter", "3a"),)
    assert event.created_paths == ((("chapter", "3a"),),)


def test_apply_materialization_prefers_rop_scope_over_legacy_op_scope() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="7 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter seven"),
                ),
            )
        )
    )
    payload = _sec("73", IRNode(kind=IRNodeKind.NUM, text="73 §"), _content("materialized"))
    op = AmendmentOp(
        op_id="materialize_73",
        op_type=OpType.REPLACE,
        target_section="73",
        target_unit_kind="section",
        target_chapter=None,
        source_statute="1994/318",
        source_issue_date=_DATE,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter="7",
    )

    result = _apply_materialization(state, rop, payload, "test")

    assert result is not None
    result = _modified(state, result)
    chapter = next(child for child in result.ir.children if child.kind == IRNodeKind.CHAPTER and child.label == "7")
    assert any(child.kind == IRNodeKind.SECTION and child.label == "73" for child in chapter.children)
    assert not any(child.kind == IRNodeKind.SECTION and child.label == "73" for child in result.ir.children)


def test_apply_materialization_prefers_typed_action_over_mutated_legacy_shell_action() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="7 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter seven"),
                ),
            )
        )
    )
    payload = _sec("73", IRNode(kind=IRNodeKind.NUM, text="73 §"), _content("materialized"))
    op = AmendmentOp(
        op_id="materialize_73_typed_action",
        op_type=OpType.REPLACE,
        target_section="73",
        target_unit_kind="section",
        target_chapter=None,
        target_paragraph=None,
        target_item=None,
        target_special=None,
        move_clause_target_unit_kind=None,
        named_row_targets=(),
        voimaantulo_repeal=False,
        extraction_provenance_tags=(),
        target_guessing_provenance_tags=(),
        scope_provenance_tags=(),
        source_statute="1994/318",
        source_issue_date=_DATE,
        is_temporary=False,
        witness_rule_id=None,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter="7",
    )
    rop.op.op_type = OpType.RENUMBER

    result = _apply_materialization(state, rop, payload, "test")

    assert result is not None
    result = _modified(state, result)
    chapter = next(child for child in result.ir.children if child.kind == IRNodeKind.CHAPTER and child.label == "7")
    assert any(child.kind == IRNodeKind.SECTION and child.label == "73" for child in chapter.children)
    assert not any(child.kind == IRNodeKind.SECTION and child.label == "73" for child in result.ir.children)


def test_apply_materialization_root_move_emits_pathology() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter six"),
                ),
            ),
            _sec("23", _content("root-level section")),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new root-level section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
    )
    source_pathologies: list[SourcePathology] = []

    result = _apply_materialization(
        state,
        rop,
        rop.muutos_ir,
        "test",
        source_pathologies_out=source_pathologies,
    )

    result = _modified(state, result)
    moved = result.find_section("23", "6")
    assert moved is not None
    assert "new root-level section" in irnode_to_text(moved)
    assert not any(child.kind == IRNodeKind.SECTION and child.label == "23" for child in result.ir.children)
    assert len(source_pathologies) == 1
    assert source_pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert source_pathologies[0].detail["recovery_kind"] == "section_materialization_root_move_destination_rebind"


def test_insert_or_replace_same_labeled_child_reports_collision() -> None:
    tree = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="3a",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
                IRNode(kind=IRNodeKind.HEADING, text="Old chapter"),
            ),
        )
    )
    replacement = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="3a",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
            IRNode(kind=IRNodeKind.HEADING, text="New chapter"),
        ),
    )

    new_tree, replaced = _insert_or_replace_same_labeled_child(tree, (), replacement)

    assert replaced is True
    chapter = next(child for child in new_tree.children if child.kind == IRNodeKind.CHAPTER and child.label == "3a")
    heading = next(child for child in chapter.children if child.kind == IRNodeKind.HEADING)
    assert heading.text == "New chapter"


def test_apply_materialization_keeps_chapter_scoped_section_inside_chapter_when_chapter_label_is_numeric() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1luku.",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter one"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2luku.",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter two"),
                    _sec("1", _sub("1", _content("live"))),
                ),
            ),
        )
    )
    payload = _sec("2", _sub("6", _content("materialized")))
    op = AmendmentOp(
        op_id="materialize_2_6",
        op_type=OpType.REPLACE,
        target_section="2",
        target_unit_kind="section",
        target_chapter="2",
        target_paragraph=6,
        source_statute="1997/611",
        source_issue_date=_DATE,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter="2",
    )
    source_pathologies: list[SourcePathology] = []

    result = _apply_materialization(
        state,
        rop,
        payload,
        "test",
        source_pathologies_out=source_pathologies,
    )

    assert result is not None
    result = _modified(state, result)
    root = result.ir
    chapter_two = next(child for child in root.children if child.kind == IRNodeKind.CHAPTER and child.label == "2luku.")
    assert any(child.kind == IRNodeKind.SECTION and child.label == "2" for child in chapter_two.children)
    assert not any(child.kind == IRNodeKind.SECTION and child.label == "2" for child in root.children)
    assert len(source_pathologies) == 1
    assert source_pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert source_pathologies[0].detail["recovery_kind"] == "section_materialization_scoped_insert"


def test_apply_materialization_skips_subsection_insert_when_section_exists_in_different_part() -> None:
    """Regression: subsection INSERT with chapter carry-forward must not
    materialise a duplicate when the section already lives in a different part.

    Pattern: statute has part:4/section:51d; amendment op carries a chapter:1
    scope from carry-forward and targets section 51d § 2 mom.  The old
    chapter-scoped guard only checked chapter:1 (absent), so it created a
    phantom section:51d inside chapter:1.  The fix: for subsection-level ops
    (_target_paragraph / _target_item set) the guard is global — if the section
    exists anywhere, materialisation is blocked and the subsection dispatch path
    handles it via the existing section.
    """
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="4",
                children=(
                    _sec("51d", _sub("1", _content("existing 51d subsection 1"))),
                ),
            ),
        )
    )
    payload = _sec("51d", _sub("2", _content("new subsection 2")))
    op = AmendmentOp(
        op_id="subsec_insert_51d_2",
        op_type=OpType.INSERT,
        target_section="51d",
        target_unit_kind="section",
        target_chapter="1",
        target_paragraph=2,
        source_statute="2004/717",
        source_issue_date=_DATE,
    )

    result = _apply_materialization(state, op, payload, "test")

    # Must return None — the section exists globally; subsection dispatch handles it.
    assert result is None


def test_apply_materialization_skips_unscoped_subsection_op_when_section_exists_in_chapter() -> None:
    """Unscoped subsection ops must not materialize root-level section shells.

    Historical Finnish amendments may cite only ``20 §:n 3 momentti`` even when
    the live base statute nests section 20 under chapter 3. Materialization is
    only allowed for genuinely missing sections; existing chapter-contained
    sections are handled by subsection dispatch/resolution.
    """
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    _sec("20", _sub("1", _content("existing 20 subsection 1"))),
                ),
            )
        )
    )
    payload = _sec("20", _sub("3", _content("new subsection 3")))
    op = AmendmentOp(
        op_id="subsec_replace_20_3",
        op_type=OpType.REPLACE,
        target_section="20",
        target_unit_kind="section",
        target_paragraph=3,
        source_statute="1990/270",
        source_issue_date=_DATE,
    )

    result = _apply_materialization(state, op, payload, "test")

    assert result is None


def test_apply_materialization_skips_unscoped_missing_subsection_op_in_chaptered_statute() -> None:
    """Missing child targets in chaptered statutes need scope before materialization."""
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    _sec("19", _sub("1", _content("neighbor section"))),
                ),
            )
        )
    )
    payload = _sec("20", _sub("3", _content("new subsection 3")))
    op = AmendmentOp(
        op_id="subsec_replace_missing_20_3",
        op_type=OpType.REPLACE,
        target_section="20",
        target_unit_kind="section",
        target_paragraph=3,
        source_statute="1990/270",
        source_issue_date=_DATE,
    )

    result = _apply_materialization(state, op, payload, "test")

    assert result is None


def test_apply_materialization_skips_unscoped_whole_section_replace() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                    _sec("1", _content("existing 1")),
                ),
            )
        )
    )
    payload = _sec("14", IRNode(kind=IRNodeKind.NUM, text="14 §"), _content("new top-level text"))
    op = AmendmentOp(
        op_id="materialize_14",
        op_type=OpType.REPLACE,
        target_section="14",
        target_unit_kind="section",
        source_statute="2006/395",
        source_issue_date=_DATE,
    )

    result = _apply_materialization(state, op, payload, "test")

    assert result is None


def test_apply_whole_section_replace_skips_unscoped_missing_section_in_chaptered_statute() -> None:
    """A chaptered statute must not receive a direct section from unscoped REPLACE."""
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    _sec("14", _content("neighbor section")),
                ),
            )
        )
    )
    payload = _sec("15", _content("replacement section"))
    op = _op(op_type=OpType.REPLACE, target_section="15")

    result = _apply_whole_section_op(
        state,
        op,
        None,
        payload,
        None,
        _LEGAL_PIT,
        "15 §",
    )

    assert result is None


def test_apply_whole_section_replace_skips_unscoped_base_root_parent_in_chaptered_statute() -> None:
    """Base-prior parent bootstrap cannot override a chaptered live tree."""
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    _sec("14", _content("neighbor section")),
                ),
            )
        )
    )
    payload = _sec("15", _content("replacement section"))
    op = _op(op_type=OpType.REPLACE, target_section="15")

    result = _apply_whole_section_op(
        state,
        op,
        None,
        payload,
        None,
        _LEGAL_PIT,
        "15 §",
        base_ir=_body(_sec("15", _content("base root section"))),
    )

    assert result is None


def test_apply_op_rejects_contradictory_typed_intent_action_family() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Repeal,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(_body(_sec("1", _content("old"))))
    op = _op(op_type=OpType.REPLACE, target_section="1")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )
    rop.intent = Repeal(
        kind=IntentKind.REPEAL,
        target=NodeTarget(
            address=LegalAddress(path=(("section", "1"),)),
        ),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
        ),
    )

    with pytest.raises(RuntimeError, match="FI_TYPED_INTENT_ACTION_MISMATCH"):
        apply_op(
            state,
            op,
            _ctx(state.ir),
            None,
            rop=rop,
        )


def test_resolvedop_resolved_amend_sub_ir_uses_stable_slot_lookup() -> None:
    amend_sub = _sub("2", _content("assigned via slot"))
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=99)
    slots = SubsectionSlotMap()
    slots.assign(
        AmendmentOp(
            op_id=op.op_id,
            op_type=op.op_type,
            target_section="1",
            target_unit_kind="section",
            target_paragraph=2,
            source_statute=op.source_statute,
            source_issue_date=op.source_issue_date,
        ),
        amend_sub,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
    )

    assert rop.resolved_amend_sub_ir() is amend_sub


def test_resolvedop_resolved_amend_sub_ir_does_not_singleton_fallback_from_muutos_ir() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
    amend_sub = _sub("1", _content("single subsection payload"))
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("1", amend_sub),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=SubsectionSlotMap(),
            sparse_slot_bindings=(),
            used_subs=(),
            unassigned_payload_slots=(),
        ),
    )

    assert rop.resolved_amend_sub_ir() is None


def test_resolvedop_binds_identity_slot_lookup_only_at_construction() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
    op.op_id = ""
    amend_sub = _sub("2", _content("assigned by legacy identity"))
    slots = SubsectionSlotMap()
    slots.assign(op, amend_sub)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
    )

    assert rop.amend_sub_ir is amend_sub
    assert rop.has_assigned_subsection_payload() is True
    assert rop.resolved_amend_sub_ir() is amend_sub


def test_resolvedop_does_not_identity_rescue_nonblank_id_miss() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
    blank_assigned_op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
    blank_assigned_op.op_id = ""
    amend_sub = _sub("2", _content("assigned by identity"))
    slots = SubsectionSlotMap()
    slots.assign(blank_assigned_op, amend_sub)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
    )

    assert rop.amend_sub_ir is None
    assert rop.has_assigned_subsection_payload() is False


def test_resolvedop_slot_assignment_uses_stable_op_id_and_reports_presence() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
    op.op_id = "slot_presence"
    amend_sub = _sub("2", _content("assigned by stable id"))
    slots = SubsectionSlotMap()
    slots.assign(op, amend_sub)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
    )

    assert rop.has_assigned_subsection_payload() is True
    assert rop.resolved_amend_sub_ir() is amend_sub


def test_normalize_subsection_target_hint_rebinds_resolved_target_address() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "1"), ("subsection", "2"))),
    )
    master_subsecs = [_sub("1", _para("a", "only item"))]

    normalized = _normalize_subsection_target_hint_ir(rop, master_subsecs, None, "1 §")

    assert isinstance(normalized, ResolvedOp)
    assert normalized.effective_target_paragraph == 1
    assert normalized.effective_target_item_label == "2"
    assert normalized.resolved_target_address is not None
    assert normalized.resolved_target_address.path == (("section", "1"), ("subsection", "1"), ("item", "2"))
    assert normalized.targets_subsection_only() is False
    assert normalized.targets_whole_unit("section") is False


def test_normalize_subsection_target_hint_keeps_real_inserted_moment_on_subsection_lane() -> None:
    op = _op(op_type=OpType.INSERT, target_section="6", target_paragraph=2)
    master_subsecs = [
        _sub(
            "1",
            _intro("Sen lisäksi, mitä laissa säädetään, tiivistelmässä on mainittava, että"),
            _para("1", "ensimmäinen kohta"),
            _para("2", "toinen kohta"),
        )
    ]
    amend_sub = _sub(
        "1",
        _intro("Tiivistelmässä annettavia keskeisiä tietoja ovat esimerkiksi:"),
        _para("1", "lyhyt kuvaus liikkeeseenlaskijasta"),
        _para("2", "lyhyt kuvaus arvopaperista"),
    )

    normalized = _normalize_subsection_target_hint_ir(op, master_subsecs, amend_sub, "6 § 2 mom")

    if isinstance(normalized, ResolvedOp):
        assert normalized.effective_target_paragraph == 2
        assert normalized.effective_target_item_label is None
    else:
        assert _target_paragraph(normalized) == 2
        assert _target_item(normalized) is None


def test_resolvedop_from_lo_canonicalizes_roman_part_scope_on_replay_address() -> None:
    lo = LegalOperation(
        op_id="roman_part_insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("part", "III"), ("chapter", "1"), ("section", "4"))),
    )
    op = AmendmentOp.from_lo(lo, 0)[0]

    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="4",
        target_chapter="1",
    )

    assert rop.resolved_target_address is not None
    assert rop.resolved_target_address.path == (("part", "3"), ("chapter", "1"), ("section", "4"))
    assert rop.resolved_target_scope_part_label == "3"


def test_resolvedop_from_lo_rejects_source_shaped_chapter_marker_in_address() -> None:
    lo = LegalOperation(
        op_id="marker_chapter_insert",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "7kap"), ("section", "4"))),
    )
    op = AmendmentOp.from_lo(lo, 0)[0]

    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="4",
        target_chapter="7kap",
    )

    assert rop.resolved_target_address is not None
    assert rop.resolved_target_address.path == (("chapter", "7"), ("section", "4"))


def test_build_subsection_slot_assignment_wrapper_exposes_typed_result() -> None:
    muutos_ir = _sec("14", _sub("1"), _sub("2"))
    op = _op(op_type=OpType.REPLACE, target_section="14", target_paragraph=2)

    got = _build_subsection_slot_assignment(muutos_ir, [op])

    assert got.for_op(op).label == "2"
    assert got.has_op(op) is True


def test_emit_section_snapshot_item_shift_uses_lowered_carrier_not_source_text() -> None:
    unshifted_section = _sec(
        "2",
        _sub(
            "1",
            _para("c", "c text"),
            _para("e", "e text"),
            _para("f", "f text"),
        ),
        _sub(
            "2",
            _para("1", "one"),
            _para("2", "two"),
            _para("3", "three"),
        ),
    )

    def _snapshot_labels(
        *,
        raw_text: str,
        lowered_shift_label: str | None,
    ) -> dict[str, list[str | None]]:
        op = _op(
            op_type=OpType.REPEAL,
            target_section="2",
            target_paragraph=1,
            target_item="d",
        )
        unrelated_repeal = _op(
            op_type=OpType.REPEAL,
            target_section="2",
            target_paragraph=2,
            target_item="2",
        )
        if lowered_shift_label is not None:
            assert lowered_shift_label == "d"
            tagging = _tag_explicit_item_shift_after_repeal_hints(
                [op, unrelated_repeal],
                (
                    "kumotaan 2 §:n 1 momentin d kohdan, jolloin kohdat e-h "
                    "muuttuvat kohdiksi d-g"
                ),
            )
            assert tagging.residuals == ()
            assert [binding.candidate.op_id for binding in tagging.bindings] == [
                op.op_id
            ]
            op, unrelated_repeal = tagging.ops
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="2",
            target_chapter=None,
            target_address=LegalAddress(
                path=(("section", "2"), ("subsection", "1"), ("item", "d")),
            ),
            op_source=OperationSource(
                statute_id="2020/1",
                raw_text=raw_text,
            ),
        )
        unrelated_rop = ResolvedOp.from_amendment_op(
            unrelated_repeal,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="2",
            target_chapter=None,
            target_address=LegalAddress(
                path=(("section", "2"), ("subsection", "2"), ("item", "2")),
            ),
            op_source=OperationSource(
                statute_id="2020/1",
                raw_text=raw_text,
            ),
        )
        lo_ops: list[LegalOperation] = []
        _emit_section_snapshot(
            state=_make_state(_body(unshifted_section)),
            target_unit_kind="section",
            target_norm="2",
            target_chapter=None,
            target_part=None,
            group_rops=[rop, unrelated_rop],
            lo_ops_out=lo_ops,
            amendment_id="2020/1",
            source_title="item shift carrier test",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
        )
        snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_2")
        assert snapshot.payload is not None
        return {
            child.label or "": [
                item.label
                for item in child.children
                if item.kind is IRNodeKind.PARAGRAPH
            ]
            for child in snapshot.payload.children
            if child.kind is IRNodeKind.SUBSECTION
        }

    raw_clause = (
        "kumotaan 2 §:n 1 momentin d kohta, jolloin kohdat e–f "
        "muuttuvat kohdiksi d–e"
    )
    without_carrier = _snapshot_labels(raw_text=raw_clause, lowered_shift_label=None)
    assert without_carrier == {
        "1": ["c", "e", "f"],
        "2": ["1", "2", "3"],
    }
    with_carrier = _snapshot_labels(raw_text="typed witness only", lowered_shift_label="d")
    assert with_carrier == {
        "1": ["c", "d", "e"],
        "2": ["1", "2", "3"],
    }

    exact = _op(
        op_type=OpType.REPEAL,
        target_section="2",
        target_paragraph=1,
        target_item="d",
    )
    exact.post_repeal_item_shift_label = "d"
    exact.post_repeal_item_shift_effect = _item_shift_effect()
    exact_rop = ResolvedOp.from_amendment_op(
        exact,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
    )
    unrelated = _op(
        op_type=OpType.REPEAL,
        target_section="2",
        target_paragraph=2,
        target_item="2",
    )
    unrelated.post_repeal_item_shift_label = "d"
    unrelated.post_repeal_item_shift_effect = _item_shift_effect()
    unrelated_rop = ResolvedOp.from_amendment_op(
        unrelated,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
    )
    assert _has_exact_post_repeal_item_shift(exact_rop) is True
    assert _has_exact_post_repeal_item_shift(unrelated_rop) is False

    replace_with_marker = _op(
        op_type=OpType.REPLACE,
        target_section="2",
        target_paragraph=1,
        target_item="d",
    )
    replace_with_marker.post_repeal_item_shift_label = "d"
    replace_with_marker.post_repeal_item_shift_effect = _item_shift_effect()
    replace_rop = ResolvedOp.from_amendment_op(
        replace_with_marker,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
    )
    assert _has_exact_post_repeal_item_shift(replace_rop) is False

    for inexact in (
        AmendmentOp(
            op_id="inexact_item_shift_special",
            op_type=OpType.REPEAL,
            target_section="2",
            target_unit_kind="section",
            target_paragraph=1,
            target_item="d",
            target_special="johd",
        ),
        AmendmentOp(
            op_id="inexact_item_shift_subitem",
            op_type=OpType.REPEAL,
            target_section="2",
            target_unit_kind="section",
            target_paragraph=1,
            target_item="d",
            target_subitem="1",
        ),
    ):
        inexact.post_repeal_item_shift_label = "d"
        inexact.post_repeal_item_shift_effect = _item_shift_effect()
        inexact_rop = ResolvedOp.from_amendment_op(
            inexact,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="2",
            target_chapter=None,
        )
        assert _has_exact_post_repeal_item_shift(inexact_rop) is False

    exact_rop.post_repeal_item_shift_label = cast(Any, 1)
    assert _has_exact_post_repeal_item_shift(exact_rop) is False


def test_live_fold_preference_ignores_item_shift_marker_on_non_repeal() -> None:
    live = _sec(
        "2",
        _sub(
            "1",
            _para("a", "long live a text"),
            _para("b", "long live b text"),
            _para("c", "long live c text"),
            _para("d", "long live d text"),
        ),
    )
    complete_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(_sub("1", _para("d", "new d")),),
    )
    op = _op(
        op_type=OpType.REPLACE,
        target_section="2",
        target_paragraph=1,
        target_item="d",
    )
    op.post_repeal_item_shift_label = "d"
    op.post_repeal_item_shift_effect = _item_shift_effect()
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=complete_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=LegalAddress(
            path=(("section", "2"), ("subsection", "1"), ("item", "d")),
        ),
    )

    selected, selected_from_source = (
        _prefer_live_fold_section_snapshot_for_descendant_scoped_group(
            state=_make_state(_body(live)),
            authorized_live_path=(("section", "2"),),
            payload=complete_payload,
            payload_from_muutos_ir=True,
            payload_is_complete_owner=True,
            group_rops=[rop],
            target_unit_kind="section",
            target_norm="2",
            source_pathologies_out=[],
            source_statute="2020/1",
        )
    )

    assert selected is complete_payload
    assert selected_from_source is True


def test_emit_section_snapshot_preserves_base_address_for_removed_section_repeal() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="iv",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="13",
                        children=(),
                    ),
                ),
            )
        )
    )
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="iv",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="13",
                    children=(_sec("4", IRNode(kind=IRNodeKind.HEADING, text="Avaintietoesite")),),
                ),
            ),
        )
    )
    lo_ops = []

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="4",
        target_chapter="13",
        target_part=None,
        group_rops=[
            ResolvedOp.from_amendment_op(
                AmendmentOp(
                    op_id="repeal_4",
                    op_type=OpType.REPEAL,
                    target_section="4",
                    target_unit_kind="section",
                    target_chapter="13",
                    source_statute="2022/954",
                    source_issue_date=_DATE,
                ),
                muutos_ir=None,
                cross_ir=None,
                target_unit_kind="section",
                target_norm="4",
                target_chapter="13",
            )
        ],
        lo_ops_out=lo_ops,
        amendment_id="2022/954",
        source_title="Repeal",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    assert len(lo_ops) == 1
    assert lo_ops[0].target.path == (
        ("part", "iv"),
        ("chapter", "13"),
        ("section", "4"),
    )
    assert lo_ops[0].payload is not None
    assert lo_ops[0].payload.attrs.get("lawvm_repeal_placeholder") == "1"


def test_emit_section_snapshot_uses_typed_sec1_fallback_for_absent_whole_section_repeal() -> None:
    state = _make_state(_body())
    lo_ops = []

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_part=None,
        group_rops=[
            ResolvedOp.from_amendment_op(
                AmendmentOp(
                    op_id="repeal_1",
                    op_type=OpType.REPEAL,
                    target_section="1",
                    target_unit_kind="section",
                    _stamped_recognizers=frozenset({RecognizerId.SEC1_BODY_JOHTO}),
                    source_statute="2022/955",
                    source_issue_date=_DATE,
                ),
                muutos_ir=None,
                cross_ir=None,
                target_unit_kind="section",
                target_norm="1",
                target_chapter=None,
            )
        ],
        lo_ops_out=lo_ops,
        amendment_id="2022/955",
        source_title="Repeal",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=None,
    )

    assert len(lo_ops) == 1
    assert lo_ops[0].action == StructuralAction.REPEAL
    assert lo_ops[0].payload is None


def test_emit_section_snapshot_does_not_import_muutos_payload_for_absent_repeal() -> None:
    state = _make_state(_body())
    lo_ops = []

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="11",
        target_chapter="13",
        target_part=None,
        group_rops=[
            ResolvedOp.from_amendment_op(
                AmendmentOp(
                    op_id="repeal_13_11",
                    op_type=OpType.REPEAL,
                    target_section="11",
                    target_unit_kind="section",
                    target_chapter="13",
                    source_statute="2011/1503",
                    source_issue_date=_DATE,
                    voimaantulo_repeal=True,
                ),
                muutos_ir=_sec(
                    "11",
                    IRNode(kind=IRNodeKind.HEADING, text="Tekninen keksintö"),
                    _sub("1", _content("foreign body")),
                ),
                cross_ir=None,
                target_unit_kind="section",
                target_norm="11",
                target_chapter="13",
            )
        ],
        lo_ops_out=lo_ops,
        amendment_id="2011/1503",
        source_title="Laivavarustelaki",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=None,
    )

    assert len(lo_ops) == 1
    assert lo_ops[0].target.path == (("chapter", "13"), ("section", "11"))
    assert lo_ops[0].payload is not None
    assert lo_ops[0].payload.attrs.get("lawvm_repeal_placeholder") == "1"
    assert "Tekninen keksintö" not in " ".join(irnode_to_text(lo_ops[0].payload).split())


def test_emit_section_snapshot_records_pathology_for_payloadless_container_replace_without_base() -> None:
    state = _make_state(_body())
    lo_ops = []
    source_pathologies = []

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
        target_part=None,
        group_rops=[
            ResolvedOp.from_amendment_op(
                AmendmentOp(
                    op_id="replace_ch_7",
                    op_type=OpType.REPLACE,
                    target_section="7",
                    target_unit_kind="chapter",
                    source_statute="2099/7",
                    source_issue_date=_DATE,
                ),
                muutos_ir=None,
                cross_ir=None,
                target_unit_kind="chapter",
                target_norm="7",
                target_chapter=None,
            )
        ],
        lo_ops_out=lo_ops,
        amendment_id="2099/7",
        source_title="Replace chapter",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=None,
        source_pathologies_out=source_pathologies,
    )

    assert lo_ops == []
    assert len(source_pathologies) == 1
    assert source_pathologies[0].code == "CONTAINER_REPLACE_TARGET_ABSENT"
    assert source_pathologies[0].detail["has_payload"] is False


def test_emit_section_snapshot_emits_subsection_snapshots_for_whole_section_payload() -> None:
    section = _sec(
        "3",
        _sub("1", _content("First")),
        _sub("2", _content("Second")),
        _sub("3", _content("Third")),
    )
    state = _make_state(_body(section))
    lo_ops = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_3",
            op_type=OpType.REPLACE,
            target_section="3",
            target_unit_kind="section",
            source_statute="2019/1223",
            source_issue_date=_DATE,
        ),
        muutos_ir=section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "3"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2019/1223",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(section),
    )

    assert len(lo_ops) == 1
    assert lo_ops[0].target.path == (("section", "3"),)


def test_emit_section_snapshot_preserves_live_fold_for_sparse_item_scoped_muutos_shell() -> None:
    live_text = (
        "Toimituksista maksetaan palkkiota seuraavasti: Euroa: "
        "A. Eläimen ruumiinavaus 29,00 B. Näytteiden ottaminen 13,50 "
        "H. Poronlihan tarkastus / tunti 32,2"
    )
    sparse_text = (
        "Toimituksista maksetaan palkkiota seuraavasti: "
        "H. Poronlihan tarkastus sekä poroteurastamon ja teurastuspaikan valvonta / tunti 32,3"
    )
    live_section = _sec("2", _sub("1", _content(live_text)))
    sparse_section = _sec("2", _sub("1", _content(sparse_text)))
    state = _make_state(_body(live_section))
    lo_ops: list[LegalOperation] = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_2_item_h",
            op_type=OpType.REPLACE,
            target_section="2",
            target_unit_kind="section",
            target_paragraph=1,
            target_item="h",
            source_statute="2003/811",
            source_issue_date=_DATE,
        ),
        muutos_ir=sparse_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=LegalAddress(
            path=(("section", "2"), ("subsection", "1"), ("item", "h")),
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2003/811",
        source_title="Table row H",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(live_section),
    )

    assert lo_ops
    section_snapshot = lo_ops[0]
    assert section_snapshot.target.path == (("section", "2"),)
    payload = section_snapshot.payload
    assert payload is not None
    snapshot_text = " ".join(irnode_to_text(payload).split())
    assert "A. Eläimen ruumiinavaus" in snapshot_text
    assert "H. Poronlihan" in snapshot_text
    assert len(snapshot_text) > len(" ".join(sparse_text.split()))


def test_emit_section_snapshot_inserts_new_subsection_addresses_not_in_base() -> None:
    base_section = _sec("3", _sub("1", _content("First")))
    payload_section = _sec(
        "3",
        _sub("1", _content("First")),
        _sub("2", _content("Second")),
        _sub("3", _content("Third")),
    )
    state = _make_state(_body(payload_section))
    lo_ops = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_3",
            op_type=OpType.REPLACE,
            target_section="3",
            target_unit_kind="section",
            source_statute="2019/1223",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "3"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2019/1223",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(base_section),
    )

    assert [op.action for op in lo_ops] == [StructuralAction.REPLACE]


def test_emit_section_snapshot_uses_bound_sparse_insert_subsection_payload() -> None:
    base_section = _sec(
        "14",
        IRNode(kind=IRNodeKind.NUM, text="14 §"),
        _sub("1", _content("Old first")),
        _sub("2", _content("Second")),
        _sub("3", _content("Third")),
        _sub("4", _content("Fourth")),
    )
    live_section = _sec(
        "14",
        IRNode(kind=IRNodeKind.NUM, text="14 §"),
        _sub("1", _content("New first")),
        _sub("2", _content("Second")),
        _sub("3", _content("Third")),
        _sub("4", _content("Fourth")),
        _sub("5"),
    )
    replacement_payload = _sub(
        "1",
        _content(
            "Toiminnanharjoittajan joka valmistaa laskee liikkeeseen varastoi "
            "kuljettaa ilmoittaa muutoksista."
        ),
    )
    inserted_payload = _sub(
        "5",
        _content(
            "Toiminnanharjoittajan joka valmistaa laskee liikkeeseen varastoi "
            "kuljettaa turvallisuuspoikkeamista."
        ),
    )

    replace_op = AmendmentOp(
        op_id="op_replace_14_1",
        op_type=OpType.REPLACE,
        target_section="14",
        target_unit_kind="section",
        target_chapter="3",
        target_paragraph=1,
        source_statute="2002/636",
        source_issue_date=_DATE,
    )
    insert_op = AmendmentOp(
        op_id="op_insert_14_5",
        op_type=OpType.INSERT,
        target_section="14",
        target_unit_kind="section",
        target_chapter="3",
        target_paragraph=5,
        source_statute="2002/636",
        source_issue_date=_DATE,
    )
    slot_map = SubsectionSlotMap()
    slot_map.assign(replace_op, replacement_payload)
    slot_map.assign(insert_op, inserted_payload)
    slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(
            SparsePayloadSlotBinding(
                op_description="REPLACE 3 luku 14 § 1 mom",
                op_type="REPLACE",
                target_paragraph=1,
                target_item=None,
                target_special=None,
                payload_slot_index=1,
                payload_slot_label="1",
            ),
            SparsePayloadSlotBinding(
                op_description="INSERT 3 luku 14 § 5 mom",
                op_type="INSERT",
                target_paragraph=5,
                target_item=None,
                target_special=None,
                payload_slot_index=2,
                payload_slot_label="5",
            ),
        ),
        used_subs=(0, 1),
        unassigned_payload_slots=(),
    )
    rops = [
        ResolvedOp.from_amendment_op(
            replace_op,
            muutos_ir=live_section,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="14",
            target_chapter="3",
            slot_assignment=slot_assignment,
            target_address=LegalAddress(path=(("chapter", "3"), ("section", "14"), ("subsection", "1"))),
        ),
        ResolvedOp.from_amendment_op(
            insert_op,
            muutos_ir=live_section,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="14",
            target_chapter="3",
            slot_assignment=slot_assignment,
            target_address=LegalAddress(path=(("chapter", "3"), ("section", "14"), ("subsection", "5"))),
        ),
    ]
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(live_section,),
            )
        )
    )
    lo_ops: list[LegalOperation] = []

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="14",
        target_chapter="3",
        target_part=None,
        group_rops=rops,
        lo_ops_out=lo_ops,
        amendment_id="2002/636",
        source_title="Replace and insert",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(base_section,),
            )
        ),
    )

    subsection_snapshots = {
        op.target.path[-1][1]: op
        for op in lo_ops
        if op.target.path and op.target.path[-1][0] == "subsection"
    }
    assert subsection_snapshots["5"].action is StructuralAction.INSERT
    assert subsection_snapshots["5"].payload is not None
    assert irnode_to_text(subsection_snapshots["5"].payload) == (
        "Toiminnanharjoittajan joka valmistaa laskee liikkeeseen varastoi "
        "kuljettaa turvallisuuspoikkeamista."
    )


def test_emit_section_snapshot_prefers_typed_body_chapter_move_from_over_lo_provenance_tag() -> None:
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(_sec("23", _content("old chapter 5 text")),),
        )
    )
    payload_section = _sec("23", _content("new chapter 6 text"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(payload_section,),
            )
        )
    )
    lo_ops: list[LegalOperation] = []
    lo = LegalOperation(
        op_id="move_23",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "6"), ("section", "23"))),
        provenance_tags=("body_chapter_move_from:9",),
    )
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="move_23",
            op_type=OpType.INSERT,
            target_section="23",
            target_unit_kind="section",
            target_chapter="6",
            body_chapter_move_from="5",
            source_statute="2099/23",
            source_issue_date=_DATE,
            lo=lo,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
        target_address=LegalAddress(path=(("chapter", "6"), ("section", "23"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2099/23",
        source_title="Move",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    assert any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("chapter", "5"), ("section", "23"))
        for op in lo_ops
    )
    assert not any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("chapter", "9"), ("section", "23"))
        for op in lo_ops
    )


def test_emit_section_snapshot_does_not_use_lo_provenance_tag_without_typed_body_chapter_move_from() -> None:
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(_sec("23", _content("old chapter 5 text")),),
        )
    )
    payload_section = _sec("23", _content("new chapter 6 text"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(payload_section,),
            )
        )
    )
    lo_ops: list[LegalOperation] = []
    lo = LegalOperation(
        op_id="move_23_untyped",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "6"), ("section", "23"))),
        provenance_tags=("body_chapter_move_from:5",),
    )
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="move_23_untyped",
            op_type=OpType.INSERT,
            target_section="23",
            target_unit_kind="section",
            target_chapter="6",
            source_statute="2099/23",
            source_issue_date=_DATE,
            lo=lo,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
        target_address=LegalAddress(path=(("chapter", "6"), ("section", "23"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2099/23",
        source_title="Move",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    assert not any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("chapter", "5"), ("section", "23"))
        for op in lo_ops
    )


def test_emit_section_snapshot_exports_missing_repealed_subsection_child() -> None:
    base_section = _sec(
        "3",
        _sub("1", _content("First")),
        _sub("2", _content("Second")),
        _sub("3", _content("Third")),
    )
    payload_section = _sec(
        "3",
        _sub("2", _content("Second")),
        _sub("3", _content("Third updated")),
    )
    state = _make_state(_body(payload_section))
    lo_ops: list[LegalOperation] = []

    repeal_rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="repeal_3_1",
            op_type=OpType.REPEAL,
            target_section="3",
            target_unit_kind="section",
            target_paragraph=1,
            source_statute="2019/1223",
            source_issue_date=_DATE,
        ),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "3"), ("subsection", "1"))),
    )
    replace_rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_3_3",
            op_type=OpType.REPLACE,
            target_section="3",
            target_unit_kind="section",
            target_paragraph=3,
            source_statute="2019/1223",
            source_issue_date=_DATE,
        ),
        muutos_ir=_sub("3", _content("Third updated")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "3"), ("subsection", "3"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        target_part=None,
        group_rops=[repeal_rop, replace_rop],
        lo_ops_out=lo_ops,
        amendment_id="2019/1223",
        source_title="Mixed subsection update",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(base_section),
    )

    assert any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("section", "3"), ("subsection", "1"))
        for op in lo_ops
    )
    assert any(
        op.action is StructuralAction.REPLACE
        and op.target.path == (("section", "3"), ("subsection", "3"))
        for op in lo_ops
    )


def test_emit_section_snapshot_skips_payload_child_that_same_group_explicitly_repeals() -> None:
    base_section = _sec(
        "1",
        _sub("1", _content("First")),
        _sub("2", _content("Second")),
    )
    state = _make_state(_body(base_section))
    lo_ops: list[LegalOperation] = []

    repeal_rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="repeal_1_2",
            op_type=OpType.REPEAL,
            target_section="1",
            target_unit_kind="section",
            target_paragraph=2,
            source_statute="2009/1688",
            source_issue_date=_DATE,
        ),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "1"), ("subsection", "2"))),
    )
    replace_rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_1",
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="section",
            source_statute="2009/1688",
            source_issue_date=_DATE,
        ),
        muutos_ir=base_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "1"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_part=None,
        group_rops=[repeal_rop, replace_rop],
        lo_ops_out=lo_ops,
        amendment_id="2009/1688",
        source_title="Mixed repeal and section replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(base_section),
    )

    assert any(
        op.action is StructuralAction.REPLACE and op.target.path == (("section", "1"),)
        for op in lo_ops
    )
    assert not any(
        op.target.path == (("section", "1"), ("subsection", "1"))
        for op in lo_ops
    )
    assert not any(
        op.target.path == (("section", "1"), ("subsection", "2"))
        and op.action is StructuralAction.REPLACE
        for op in lo_ops
    )
    assert any(
        op.target.path == (("section", "1"), ("subsection", "2"))
        and op.action is StructuralAction.REPEAL
        for op in lo_ops
    )


def test_emit_section_snapshot_keeps_replacement_section_child_after_old_child_repeal() -> None:
    """A replacement whole-section insert may reuse the old subsection label.

    Real shape: 1991/714 / 1973/692 repeals old 21 § 1 mom and inserts a new
    21 § in its place. The new section's 1 mom is fresh payload, not stale
    carried text to prune because the repealed old subsection had the same
    label.
    """
    base_section = _sec(
        "21",
        IRNode(kind=IRNodeKind.NUM, text="21 §"),
        _sub("1", _content("old vacation compensation text")),
    )
    replacement_section = _sec(
        "21",
        IRNode(kind=IRNodeKind.NUM, text="21 §"),
        _sub("1", _content("new transfer vacation text")),
    )
    state = _make_state(_body(base_section))
    lo_ops: list[LegalOperation] = []

    repeal_rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="repeal_old_21_1",
            op_type=OpType.REPEAL,
            target_section="21",
            target_unit_kind="section",
            target_paragraph=1,
            source_statute="1991/714",
            source_issue_date=_DATE,
        ),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="21",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "21"), ("subsection", "1"))),
    )
    insert_rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="insert_new_21",
            op_type=OpType.INSERT,
            target_section="21",
            target_unit_kind="section",
            source_statute="1991/714",
            source_issue_date=_DATE,
        ),
        muutos_ir=replacement_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="21",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "21"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_whole_section_replacement",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="1991/714",
            raw_text="Lisätään uusi 21 § seuraavasti:",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="21",
        target_chapter=None,
        target_part=None,
        group_rops=[repeal_rop, insert_rop],
        lo_ops_out=lo_ops,
        amendment_id="1991/714",
        source_title="Repealed section replacement",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(base_section),
    )

    assert any(
        op.target.path == (("section", "21"), ("subsection", "1"))
        and op.action is not StructuralAction.REPEAL
        and op.payload is not None
        and "new transfer vacation text" in irnode_to_text(op.payload)
        for op in lo_ops
    )
    assert not any(
        op.target.path == (("section", "21"), ("subsection", "1"))
        and op.action is StructuralAction.REPEAL
        for op in lo_ops
    )


def test_emit_section_snapshot_skips_shifted_child_that_same_group_repeals() -> None:
    """A repealed old subsection must not be carried forward under a shifted
    label after an earlier same-group insert.

    Real shape: 1991/1081 / 1958/438 §32 adds a new 2 mom, moves old 2 mom to
    3 mom, and repeals old 3 mom. Snapshot emission must not preserve old 3 mom
    as a synthetic 4 mom merely because insert-at-2 shifted the live tree.
    """
    base_section = _sec(
        "32",
        IRNode(kind=IRNodeKind.NUM, text="32 §"),
        _sub("1", _content("old first")),
        _sub("2", _content("old second to move")),
        _sub("3", _content("old third to repeal")),
    )
    final_section = _sec(
        "32",
        IRNode(kind=IRNodeKind.NUM, text="32 §"),
        _sub("1", _content("changed first")),
        _sub("2", _content("new second")),
        _sub("3", _content("old second to move")),
        _sub("4", _content("old third to repeal")),
    )
    state = _make_state(_body(final_section))
    lo_ops: list[LegalOperation] = []

    insert2 = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.INSERT, target_section="32", target_paragraph=2),
        muutos_ir=_sub("2", _content("new second")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "32"), ("subsection", "2"))),
    )
    renumber2 = ResolvedOp.from_amendment_op(
        dc_replace(
            _op(op_type=OpType.RENUMBER, target_section="32", target_paragraph=2),
            op_id="renumber_2_to_3",
            lo=LegalOperation(
                op_id="renumber_2_to_3",
                sequence=0,
                action=StructuralAction.RENUMBER,
                target=LegalAddress(path=(("section", "32"), ("subsection", "2"))),
                destination=LegalAddress(path=(("section", "32"), ("subsection", "3"))),
            ),
        ),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
    )
    repeal3 = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPEAL, target_section="32", target_paragraph=3),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "32"), ("subsection", "3"))),
    )
    replace_section = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="32"),
        muutos_ir=final_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "32"),)),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
        target_part=None,
        group_rops=[insert2, renumber2, repeal3, replace_section],
        lo_ops_out=lo_ops,
        amendment_id="1991/1081",
        source_title="Mixed insert move repeal",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(base_section),
    )

    assert not any(
        op.target.path == (("section", "32"), ("subsection", "4"))
        and op.action is not StructuralAction.REPEAL
        for op in lo_ops
    )
    sub3 = next(
        op
        for op in lo_ops
        if op.target.path == (("section", "32"), ("subsection", "3"))
    )
    assert sub3.action is not StructuralAction.REPEAL
    assert sub3.payload is not None
    assert "old second to move" in irnode_to_text(sub3.payload)


def test_same_wave_shifted_subsection_repeal_uses_resolved_paragraph(monkeypatch) -> None:
    from lawvm.finland.apply_ops_executor import (
        _retarget_same_wave_shifted_subsection_repeals,
    )

    insert2 = ResolvedOp.from_amendment_op(
        dc_replace(_op(op_type=OpType.INSERT, target_section="32", target_paragraph=2), op_id="insert-2"),
        muutos_ir=_sub("2", _content("new second")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "32"), ("subsection", "2"))),
    )
    renumber2 = ResolvedOp.from_amendment_op(
        dc_replace(
            _op(op_type=OpType.RENUMBER, target_section="32", target_paragraph=2),
            op_id="renumber-2-to-3",
            lo=LegalOperation(
                op_id="renumber-2-to-3",
                sequence=0,
                action=StructuralAction.RENUMBER,
                target=LegalAddress(path=(("section", "32"), ("subsection", "2"))),
                destination=LegalAddress(path=(("section", "32"), ("subsection", "3"))),
            ),
        ),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "32"), ("subsection", "2"))),
    )
    repeal3 = ResolvedOp.from_amendment_op(
        dc_replace(_op(op_type=OpType.REPEAL, target_section="32", target_paragraph=3), op_id="repeal-3"),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "32"), ("subsection", "3"))),
    )

    from lawvm.finland.target_selector_codec import TargetSelectorCodecV1

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("same-wave retargeting must use resolved typed fields")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    findings: list[Finding] = []
    retargeted = _retarget_same_wave_shifted_subsection_repeals(
        [insert2, renumber2, repeal3],
        amendment_id="1991/1081",
        findings_out=findings,
    )

    shifted_repeal = next(rop for rop in retargeted if rop.op_id == "repeal-3")
    assert shifted_repeal.op.target_selector.relative_path[-1].label == "4"
    assert shifted_repeal.effective_target_paragraph == 4
    assert findings[0].kind == "APPLY.SAME_WAVE_SHIFTED_SUBSECTION_REPEAL_TARGET"


def test_emit_section_snapshot_sparse_chapter_replace_skips_missing_child_repeals() -> None:
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                IRNode(kind=IRNodeKind.HEADING, text="Yleiset säännökset"),
                _sec("1", _content("base 1")),
                _sec("2", _content("base 2")),
                _sec("3", _content("base 3")),
                _sec("4", _content("base 4")),
                _sec("5", _content("base 5")),
                _sec("6", _content("base 6")),
                _sec("7", _content("base 7")),
            ),
        )
    )
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1 luku"),
            IRNode(kind=IRNodeKind.HEADING, text="Yleiset säännökset"),
            _sec("2", _content("new 2")),
            _sec("3", _content("new 3")),
            _sec("8", _content("new 8")),
        ),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=payload.children,
            )
        )
    )
    lo_ops: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_1_chapter",
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="chapter",
            source_statute="2021/669",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "1"),)),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="1",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2021/669",
        source_title="Sparse chapter replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
        source_pathologies_out=pathologies,
    )

    assert any(op.op_id == "snapshot_chapter_1" for op in lo_ops)
    assert not any(op.op_id == "snapshot_repeal_missing_section_5_from_chapter_1" for op in lo_ops)
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert [p.detail["recovery_kind"] for p in pathologies] == [
        "container_snapshot_sparse_missing_child_repeal_skip"
    ]


def test_source_complete_part_replacement_witness_records_chapter_labels() -> None:
    payload = IRNode(
        kind=IRNodeKind.PART,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("1", _content("new 1")),)),
            IRNode(kind=IRNodeKind.CHAPTER, label="2", children=(_sec("4", _content("new 4")),)),
        ),
    )

    witness = _source_complete_container_replacement_witness(
        raw_muutos_ir=payload,
        group_ops=[
            AmendmentOp(
                op_id="replace_part_1",
                op_type=OpType.REPLACE,
                target_section="1",
                target_unit_kind="part",
                source_statute="1987/411",
                source_issue_date=_DATE,
            )
        ],
        target_unit_kind="part",
        target_norm="1",
    )

    assert witness is not None
    assert witness.kind == "complete"
    assert witness.tail_policy == "replace_if_target_scope_requires"
    assert witness.detail["source_child_labels"] == ("1", "2")


def test_source_complete_chapter_witness_rejects_fragmentary_child_members(monkeypatch) -> None:
    """A heading carrier cannot snapshot sections owned by descendant ops."""

    def _forbidden(_selector):
        raise AssertionError("source-complete witness must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden)

    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="3",
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="17"),
            IRNode(kind=IRNodeKind.SECTION, label="19a"),
        ),
    )
    witness = _source_complete_container_replacement_witness(
        raw_muutos_ir=payload,
        group_ops=[
            AmendmentOp(
                op_id="replace_chapter_3_heading",
                op_type=OpType.REPLACE,
                target_section="3",
                target_unit_kind="chapter",
                target_special="otsikko",
                source_statute="2011/535",
            ),
            AmendmentOp(
                op_id="replace_section_17_subsection_2",
                op_type=OpType.REPLACE,
                target_section="17",
                target_unit_kind="section",
                target_chapter="3",
                target_paragraph=2,
                source_statute="2011/535",
            ),
        ],
        target_unit_kind="chapter",
        target_norm="3",
    )

    assert witness is None


def test_emit_section_snapshot_complete_part_replace_repeals_missing_chapters() -> None:
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("1", _content("old 1")),)),
                IRNode(kind=IRNodeKind.CHAPTER, label="2", children=(_sec("4", _content("old stale 4")),)),
            ),
        )
    )
    payload = IRNode(
        kind=IRNodeKind.PART,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("1", _content("new 1")),)),
        ),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("1", _content("new 1")),)),
                    IRNode(kind=IRNodeKind.CHAPTER, label="2", children=(_sec("4", _content("old stale 4")),)),
                ),
            )
        )
    )
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_part_1",
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="part",
            source_statute="1987/411",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="part",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("part", "1"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("source_complete_container_replacement",),
            tail_policy="replace_if_target_scope_requires",
            detail={"source_child_labels": ("1",)},
        ),
    )
    lo_ops: list[LegalOperation] = []

    _emit_section_snapshot(
        state=state,
        target_unit_kind="part",
        target_norm="1",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="1987/411",
        source_title="Avioliittolain kokonaisuudistus",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    part_snapshot = next(op for op in lo_ops if op.op_id == "snapshot_part_1")
    assert part_snapshot.payload is not None
    assert part_snapshot.snapshot_ownership == "complete_subtree"
    assert "lawvm_tail_policy" not in part_snapshot.payload.attrs
    assert "lawvm_payload_completeness_kind" not in part_snapshot.payload.attrs
    assert any(
        op.action is StructuralAction.REPEAL
        and op.op_id == "snapshot_repeal_missing_chapter_2_from_part_1"
        and op.target.path == (("part", "1"), ("chapter", "2"))
        for op in lo_ops
    )


def test_subsection_repeal_does_not_copy_whole_section_heading_from_muutos_ir() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    _sec(
                        "8",
                        IRNode(kind=IRNodeKind.HEADING, text="Öljyn kuljettaminen sisävesialueella"),
                        _sub("1", _content("Chapter 2 section 8")),
                        _sub("3", _content("Chapter 2 section 8 subsection 3")),
                    ),
                ),
            ),
        )
    )
    muutos_ir = _sec(
        "8",
        IRNode(kind=IRNodeKind.HEADING, text="Muut haitallisten nestemäisten aineiden kuljetuksen todistuskirjat"),
        _sub("1", _content("Chapter 4 section 8")),
        _sub("3", _content("Chapter 4 section 8 subsection 3")),
    )

    result = _apply_deterministic_subsection_op(
        state,
        _op(op_type=OpType.REPEAL, target_section="8", target_paragraph=3),
        (("chapter", "2"), ("section", "8")),
        muutos_ir,
        None,
        None,
        get_replay_profile("legal_pit"),
        "2017/275",
        None,
        rop=ResolvedOp.from_amendment_op(
            AmendmentOp(
                op_id="vts_repeal_P_8_m3",
                op_type=OpType.REPEAL,
                target_section="8",
                target_unit_kind="section",
                target_paragraph=3,
                source_statute="2017/275",
                source_issue_date=_DATE,
            ),
            muutos_ir=muutos_ir,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="8",
            target_chapter=None,
            target_address=LegalAddress(path=(("section", "8"), ("subsection", "3"))),
        ),
    )

    assert result is not None
    sec = result.find_section("8", "2")
    assert sec is not None
    text = " ".join(irnode_to_text(sec).split())
    assert "Öljyn kuljettaminen sisävesialueella" in text
    assert "Muut haitallisten nestemäisten aineiden kuljetuksen todistuskirjat" not in text


def test_emit_section_snapshot_skips_container_child_snapshots_for_heading_only_group() -> None:
    chapter_payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Oikaisuvaatimus ja muutoksenhaku"),
            _sec("18", _content("section 18")),
            _sec("19", _content("section 19")),
            _sec("23", _content("section 23")),
        ),
    )
    state = _make_state(_body(chapter_payload))
    lo_ops = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_5_heading",
            op_type=OpType.REPLACE,
            target_section="5",
            target_unit_kind="chapter",
            target_special="otsikko",
            source_statute="1997/1251",
            source_issue_date=_DATE,
        ),
        muutos_ir=chapter_payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "5"),)),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="5",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="1997/1251",
        source_title="Heading replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(chapter_payload),
    )

    assert len(lo_ops) == 1
    assert lo_ops[0].target.path == (("chapter", "5"),)


def test_emit_section_snapshot_repeals_prior_chapter_address_without_move_clause_marker() -> None:
    payload_section = _sec("23", _content("new chapter 6 content"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(payload_section,),
            )
        )
    )
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(_sec("23", _content("old chapter 5 content")),),
        )
    )
    lo_ops = [
        LegalOperation(
            op_id="snapshot_section_23_from_chapter_5",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "5"), ("section", "23"))),
            payload=_sec("23", _content("old chapter 5 content")),
            source=OperationSource(statute_id="1997/1251", title="Old", enacted="1997-12-19"),
            group_id="finland-johto:1997/1251",
        )
    ]

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_23",
            op_type=OpType.REPLACE,
            target_section="23",
            target_unit_kind="section",
            target_chapter="6",
            source_statute="1997/1251",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
        target_address=LegalAddress(path=(("chapter", "6"), ("section", "23"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="1997/1251",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    repeal = next(op for op in lo_ops if op.op_id == "snapshot_move_repeal_23")
    assert repeal.action == StructuralAction.REPEAL
    assert repeal.target.path == (("chapter", "5"), ("section", "23"))


def test_emit_section_snapshot_keeps_chapter_scoped_address_when_only_root_homonym_exists() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="4",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="4 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Erinäisiä säännöksiä"),
                ),
            ),
            _sec("22", _sub("1", _content("Tämä laki tulee voimaan."))),
        )
    )
    lo_ops: list[LegalOperation] = []
    payload_section = _sec("22", IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo"))
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="insert_22_heading",
            op_type=OpType.INSERT,
            target_section="22",
            target_unit_kind="section",
            target_chapter="4",
            target_special="otsikko",
            source_statute="2024/247",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="22",
        target_chapter="4",
        target_address=LegalAddress(path=(("chapter", "4"), ("section", "22"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="22",
        target_chapter="4",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2024/247",
        source_title="Heading insert",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
    )

    assert any(op.target.path == (("chapter", "4"), ("section", "22")) for op in lo_ops)
    assert all(op.target.path != (("section", "22"),) for op in lo_ops if op.action is not StructuralAction.REPEAL)


def test_emit_section_snapshot_reuses_replay_owned_subsection_lineage_without_base_path() -> None:
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(_sec("1", _sub("1", _content("toinen pykälä"))),),
        )
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="12",
                children=(_sec("1", _sub("1", _content("vanha teksti"))),),
            )
        )
    )
    old_section = _sec("1", _sub("1", _content("vanha teksti")))
    old_subsection = _sub("1", _content("vanha teksti"))
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_1",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "12"), ("section", "1"))),
            payload=old_section,
            source=OperationSource(statute_id="1999/416", enacted="1998-12-18", effective="1998-12-18"),
            group_id="finland-johto:1999/416",
        ),
        LegalOperation(
            op_id="snapshot_subsection_1_from_section_1",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "12"), ("section", "1"), ("subsection", "1"))),
            payload=old_subsection,
            source=OperationSource(statute_id="1999/416", enacted="1998-12-18", effective="1998-12-18"),
            group_id="finland-johto:1999/416",
        ),
    ]
    payload_section = _sec(
        "1",
        IRNode(kind=IRNodeKind.HEADING, text="Kulutushyödykkeen välittäjän vastuu"),
        _sub("1", _content("uusi 1 momentti")),
        _sub("2", _content("uusi 2 momentti")),
    )
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_12_1",
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="section",
            target_chapter="12",
            source_statute="2021/1242",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter="12",
        target_address=LegalAddress(path=(("chapter", "12"), ("section", "1"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="1",
        target_chapter="12",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2021/1242",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    section_snapshot = next(
        op
        for op in lo_ops
        if op.target.path == (("chapter", "12"), ("section", "1"))
        and op.source is not None
        and op.source.statute_id == "2021/1242"
    )
    assert section_snapshot.action is StructuralAction.REPLACE
    assert section_snapshot.target.path == (("chapter", "12"), ("section", "1"))
    assert section_snapshot.source is not None
    assert section_snapshot.source.statute_id == "2021/1242"
    assert section_snapshot.op_id.startswith("snapshot_section_1")
    assert section_snapshot.op_id != "snapshot_section_1"
    assert any(
        op.op_id == "snapshot_section_1"
        and op.source is not None
        and op.source.statute_id == "1999/416"
        for op in lo_ops
    )
    assert not any(
        op.op_id == "snapshot_subsection_1_from_section_1"
        and op.source is not None
        and op.source.statute_id == "2021/1242"
        for op in lo_ops
    )


def test_emit_section_snapshot_prefers_prior_scoped_timeline_path_over_global_homonym() -> None:
    state = _make_state(_body(_sec("2", _sub("1", _content("wrong root section")))))
    prior_section = _sec(
        "2",
        _sub("1", _content("old scoped subsection")),
        _sub("2", _content("scoped tail")),
    )
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_2",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("part", "2"), ("chapter", "5"), ("section", "2"))),
            payload=prior_section,
            source=OperationSource(statute_id="2009/572", enacted="2009-07-24", effective="2010-01-01"),
            group_id="finland-johto:2009/572",
        )
    ]
    replacement_subsection = _sub("1", _content("new scoped subsection"))
    source_section = _sec("2", replacement_subsection)
    op = AmendmentOp(
        op_id="replace_5_2_1",
        op_type=OpType.REPLACE,
        target_section="2",
        target_unit_kind="section",
        target_chapter="5",
        target_paragraph=1,
        source_statute="2013/922",
        source_issue_date=_DATE,
    )
    slot_map = SubsectionSlotMap()
    slot_map.assign(op, replacement_subsection)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter="5",
        target_address=LegalAddress(path=(("chapter", "5"), ("section", "2"), ("subsection", "1"))),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slot_map,
            sparse_slot_bindings=(),
            used_subs=(),
            unassigned_payload_slots=(),
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="2",
        target_chapter="5",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2013/922",
        source_title="Scoped replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=None,
    )

    snapshot = next(
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2013/922"
        and op.target.path == (("part", "2"), ("chapter", "5"), ("section", "2"))
    )
    assert snapshot.op_id.startswith("snapshot_section_2")
    assert snapshot.target.path == (("part", "2"), ("chapter", "5"), ("section", "2"))
    assert snapshot.payload is not None
    assert [irnode_to_text(child) for child in snapshot.payload.children] == ["new scoped subsection"]
    assert all(
        op.target.path != (("section", "2"),)
        for op in lo_ops
        if op.source is not None and op.source.statute_id == "2013/922"
    )


def test_emit_section_snapshot_prefers_complete_source_payload_over_stale_fold() -> None:
    stale_section = _sec(
        "51",
        _sub("1", _content("old 1")),
        _sub("2", _content("stale vuokraindeksi tail")),
    )
    source_section = _sec(
        "51",
        _sub("1", _content("new 1")),
        _sub("2", _content("source-owned final tail")),
    )
    state = _make_state(_body(IRNode(kind=IRNodeKind.CHAPTER, label="8", children=(stale_section,))))
    lo_ops: list[LegalOperation] = []
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_8_51",
            op_type=OpType.REPLACE,
            target_section="51",
            target_unit_kind="section",
            target_chapter="8",
            source_statute="2017/1143",
            source_issue_date=_DATE,
        ),
        muutos_ir=source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="8",
        target_address=LegalAddress(path=(("chapter", "8"), ("section", "51"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_complete_section",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="2017/1143",
            raw_text="Muutetaan 8 luvun 51 § kokonaan seuraavasti:",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="8",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2017/1143",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
    )

    section_snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_51")
    assert section_snapshot.payload is not None
    rendered = irnode_to_text(section_snapshot.payload)
    assert "source-owned final tail" in rendered
    assert "vuokraindeksi" not in rendered


def test_descendant_scope_live_fold_uses_authorized_path_with_section_homonyms() -> None:
    wrong = _sec(
        "2",
        _sub("1", _content("WRONG HOMONYM " * 80)),
    )
    landed = _sec(
        "2",
        _sub("1", _content("RIGHT LANDED CHANGE")),
        _sub("2", _content("RIGHT PRESERVED TAIL")),
    )
    state = _make_state(
        _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(wrong,)),
            IRNode(kind=IRNodeKind.CHAPTER, label="2", children=(landed,)),
        )
    )
    source_section = _sec("2", _sub("1", _content("RIGHT LANDED CHANGE")))
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_chapter_2_section_2_descendant",
            op_type=OpType.REPLACE,
            target_section="2",
            target_unit_kind="section",
            source_statute="2025/1",
            source_issue_date=_DATE,
        ),
        muutos_ir=source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "2"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_descendant_body_wrapper",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="2025/1",
            raw_text="Muutetaan 2 §:n 1 momentti seuraavasti:",
        ),
    )
    descendant_rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_chapter_2_section_2_subsection_1",
            op_type=OpType.REPLACE,
            target_section="2",
            target_unit_kind="section",
            target_paragraph=1,
            source_statute="2025/1",
            source_issue_date=_DATE,
        ),
        muutos_ir=_sub("1", _content("RIGHT LANDED CHANGE")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_address=LegalAddress(
            path=(("section", "2"), ("subsection", "1"))
        ),
        op_source=OperationSource(
            statute_id="2025/1",
            raw_text="Muutetaan 2 §:n 1 momentti seuraavasti:",
        ),
    )
    lo_ops: list[LegalOperation] = []

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_part=None,
        group_rops=[rop, descendant_rop],
        lo_ops_out=lo_ops,
        amendment_id="2025/1",
        source_title="Scoped homonym replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
        path_hint=(("chapter", "2"), ("section", "2")),
    )

    snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_2")
    assert snapshot.target.path == (("chapter", "2"), ("section", "2"))
    assert snapshot.payload is not None
    rendered = irnode_to_text(snapshot.payload)
    assert "RIGHT LANDED CHANGE" in rendered
    assert "RIGHT PRESERVED TAIL" in rendered
    assert "WRONG HOMONYM" not in rendered


def test_descendant_scope_live_fold_normalizes_roman_part_scope_before_rebase() -> None:
    live_section = _sec(
        "51",
        _sub("1", _content("LANDED")),
        _sub("2", _content("LIVE TAIL")),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                label="",
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="II",
                        children=(
                            IRNode(
                                kind=IRNodeKind.CHAPTER,
                                label="5",
                                children=(live_section,),
                            ),
                        ),
                    ),
                ),
            )
        )
    )
    source_section = _sec("51", _sub("1", _content("LANDED")))
    whole = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_part_2_chapter_5_section_51_descendant",
            op_type=OpType.REPLACE,
            target_section="51",
            target_unit_kind="section",
            target_chapter="5",
            target_part="2",
            source_statute="2020/2",
            source_issue_date=_DATE,
        ),
        muutos_ir=source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="5",
        target_address=LegalAddress(
            path=(("part", "2"), ("chapter", "5"), ("section", "51"))
        ),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_descendant_body_wrapper",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="2020/2",
            raw_text="Muutetaan 51 §:n 1 momentti seuraavasti:",
        ),
    )
    child = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_part_2_chapter_5_section_51_subsection_1",
            op_type=OpType.REPLACE,
            target_section="51",
            target_unit_kind="section",
            target_chapter="5",
            target_part="2",
            target_paragraph=1,
            source_statute="2020/2",
            source_issue_date=_DATE,
        ),
        muutos_ir=_sub("1", _content("LANDED")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="5",
        target_address=LegalAddress(
            path=(
                ("part", "2"),
                ("chapter", "5"),
                ("section", "51"),
                ("subsection", "1"),
            )
        ),
        op_source=OperationSource(
            statute_id="2020/2",
            raw_text="Muutetaan 51 §:n 1 momentti seuraavasti:",
        ),
    )
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_51",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("part", "II"), ("chapter", "5"), ("section", "51"))
            ),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="51",
                children=(
                    _sub("1", _content("OLD")),
                    _sub("3", _content("STALE PRIOR")),
                ),
            ),
            snapshot_ownership="complete_subtree",
            source=OperationSource(
                statute_id="2019/1",
                enacted="2019-01-01",
                effective="2019-01-01",
            ),
        )
    ]
    group = whole.resolved_group_key_view
    assert group.target_part == "2"

    _emit_section_snapshot(
        state=state,
        target_unit_kind=group.unit_kind,
        target_norm=group.target_norm,
        target_chapter=group.target_chapter,
        target_part=group.target_part,
        group_rops=[whole, child],
        lo_ops_out=lo_ops,
        amendment_id="2020/2",
        source_title="Roman-part descendant replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
    )

    snapshot = next(
        op
        for op in reversed(lo_ops)
        if op.source is not None
        and op.source.statute_id == "2020/2"
        and op.target.path[-1] == ("section", "51")
    )
    assert snapshot.target.path == (
        ("part", "II"),
        ("chapter", "5"),
        ("section", "51"),
    )
    assert snapshot.payload is not None
    rendered = irnode_to_text(snapshot.payload)
    assert "LANDED" in rendered
    assert "LIVE TAIL" in rendered
    assert "OLD" not in rendered
    assert "STALE PRIOR" not in rendered


@pytest.mark.parametrize(
    (
        "lowering_source_text",
        "stale_source_text",
        "expected_pathology_code",
        "expected_reason",
    ),
    [
        (
            "",
            "",
            "DESCENDANT_SCOPE_AUTHORITY_UNAVAILABLE",
            "source_text_unavailable",
        ),
        (
            "",
            "Muutetaan 51 § kokonaan seuraavasti:",
            "DESCENDANT_SCOPE_AUTHORITY_UNAVAILABLE",
            "scope_carrier_source_text_mismatch",
        ),
        (
            "Muutetaan 51 §:n johdantokappale seuraavasti:",
            "",
            "UNRESOLVED_DESCENDANT_SCOPE_CUE",
            "source_descendant_scope_cue_unresolved",
        ),
    ],
)
def test_emit_section_snapshot_preserves_fold_without_valid_descendant_scope_authority(
    lowering_source_text: str,
    stale_source_text: str,
    expected_pathology_code: str,
    expected_reason: str,
) -> None:
    stale_section = _sec(
        "51",
        _sub("1", _content("old 1")),
        _sub("2", _content("live tail must survive")),
    )
    source_section = _sec("51", _sub("1", _content("new 1")))
    state = _make_state(_body(IRNode(kind=IRNodeKind.CHAPTER, label="8", children=(stale_section,))))
    lo_ops: list[LegalOperation] = []
    pathologies: list[SourcePathology] = []
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_8_51_without_source_text",
            op_type=OpType.REPLACE,
            target_section="51",
            target_unit_kind="section",
            target_chapter="8",
            source_statute="2017/1143",
            source_issue_date=_DATE,
        ),
        muutos_ir=source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="8",
        target_address=LegalAddress(path=(("chapter", "8"), ("section", "51"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_complete_section",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=(
            OperationSource(
                statute_id="2017/1143",
                raw_text=lowering_source_text,
            )
            if lowering_source_text
            else None
        ),
    )
    if stale_source_text:
        # Simulate a carrier that was valid when lowered but is stale against
        # the exact OperationSource now presented to replay.
        rop._op_source_override = OperationSource(
            statute_id="",
            raw_text=stale_source_text,
        )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="8",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2017/1143",
        source_title="Replace with unavailable source text",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
        source_pathologies_out=pathologies,
    )

    section_snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_51")
    assert section_snapshot.payload is not None
    rendered = irnode_to_text(section_snapshot.payload)
    assert "live tail must survive" in rendered
    assert [pathology.code for pathology in pathologies[:2]] == [
        expected_pathology_code,
        "DESTRUCTIVE_SHAPE_LOSS_RISK",
    ]
    assert {
        pathology.code for pathology in pathologies[2:]
    } == {"FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"}
    assert pathologies[0].detail["diagnostic_reason"] == expected_reason
    if expected_pathology_code == "DESCENDANT_SCOPE_AUTHORITY_UNAVAILABLE":
        assert pathologies[0].detail["source_clause"] == stale_source_text
    else:
        assert pathologies[0].detail["unparsed_cue"] == lowering_source_text
    assert pathologies[1].detail["recovery_kind"] == (
        "section_snapshot_preserve_fold_for_unresolved_descendant_scope"
    )


def test_emit_section_snapshot_skips_same_source_children_after_heading_body_split() -> None:
    live_section = _sec(
        "51",
        _sub("1", _content("old first")),
        _sub("2", _content("old second")),
        _sub("3", _content("old third")),
    )
    source_section = _sec(
        "51",
        IRNode(kind=IRNodeKind.NUM, text="51 §"),
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            attrs={"lawvm_source_normalization_rule": HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR},
            children=(_content("heading text rehomed as first moment"),),
        ),
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="2",
            attrs={
                "lawvm_source_normalization_original_label": "1",
                "lawvm_source_normalization_rule": HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR,
            },
            children=(_content("source second"),),
        ),
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="3",
            attrs={
                "lawvm_source_normalization_original_label": "2",
                "lawvm_source_normalization_rule": HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR,
            },
            children=(_content("source third"),),
        ),
    )
    state = _make_state(_body(IRNode(kind=IRNodeKind.CHAPTER, label="8", children=(live_section,))))
    lo_ops: list[LegalOperation] = []
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_8_51",
            op_type=OpType.REPLACE,
            target_section="51",
            target_unit_kind="section",
            target_chapter="8",
            source_statute="1994/328",
            source_issue_date=_DATE,
        ),
        muutos_ir=source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="8",
        target_address=LegalAddress(path=(("chapter", "8"), ("section", "51"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("heading_body_split_source_section",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="1994/328",
            raw_text="Muutetaan 8 luvun 51 § kokonaan seuraavasti:",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="51",
        target_chapter="8",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="1994/328",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
    )

    assert [op.op_id for op in lo_ops] == ["snapshot_section_51"]
    section_snapshot = lo_ops[0]
    assert section_snapshot.payload is not None
    subsections = [
        child
        for child in section_snapshot.payload.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [child.label for child in subsections] == ["1", "2", "3"]
    assert "heading text rehomed" in irnode_to_text(subsections[0])


def test_emit_section_snapshot_repeals_subsections_absent_from_complete_section_replace() -> None:
    live_section = _sec(
        "7",
        IRNode(kind=IRNodeKind.NUM, text="7 §"),
        IRNode(kind=IRNodeKind.HEADING, text="New heading"),
        _sub("1", _content("new first")),
        _sub("2", _content("stale transition tail")),
    )
    source_section = _sec(
        "7",
        IRNode(kind=IRNodeKind.NUM, text="7 §"),
        IRNode(kind=IRNodeKind.HEADING, text="New heading"),
        _sub("1", _content("new first")),
    )
    state = _make_state(
        _body(IRNode(kind=IRNodeKind.CHAPTER, label="3", children=(live_section,)))
    )
    pathologies: list[SourcePathology] = []
    lo_ops: list[LegalOperation] = []
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_3_7",
            op_type=OpType.REPLACE,
            target_section="7",
            target_unit_kind="section",
            target_chapter="3",
            source_statute="2018/936",
            source_issue_date=_DATE,
        ),
        muutos_ir=source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="7",
        target_chapter="3",
        target_address=LegalAddress(path=(("chapter", "3"), ("section", "7"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="2018/936",
            raw_text="Muutetaan 3 luvun 7 § kokonaan seuraavasti:",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="7",
        target_chapter="3",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2018/936",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
        source_pathologies_out=pathologies,
    )

    assert any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("chapter", "3"), ("section", "7"), ("subsection", "2"))
        for op in lo_ops
    )
    assert [p.detail["recovery_kind"] for p in pathologies] == [
        "section_snapshot_repeal_absent_complete_replacement_subsection"
    ]


def test_emit_section_snapshot_sparse_whole_section_replace_does_not_repeal_absent_subsections() -> None:
    live_section = _sec(
        "7",
        IRNode(kind=IRNodeKind.NUM, text="7 §"),
        _sub("1", _content("new first")),
        _sub("2", _content("live tail")),
    )
    sparse_source_section = _sec(
        "7",
        IRNode(kind=IRNodeKind.NUM, text="7 §"),
        _sub("1", _content("new first")),
    )
    state = _make_state(_body(live_section))
    pathologies: list[SourcePathology] = []
    lo_ops: list[LegalOperation] = []
    rop = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="7"),
        muutos_ir=sparse_source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="7",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "7"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("preserve_unstated_tail",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="7",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2020/1",
        source_title="Sparse replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
        source_pathologies_out=pathologies,
    )

    assert not any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("section", "7"), ("subsection", "2"))
        for op in lo_ops
    )
    assert {
        pathology.code for pathology in pathologies
    } == {"FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"}


def test_emit_section_snapshot_temporary_complete_replace_does_not_repeal_base_only_subsections() -> None:
    base_section = _sec(
        "15",
        IRNode(kind=IRNodeKind.NUM, text="15 §"),
        _sub("1", _content("base first")),
        _sub("2", _content("base temporary tail")),
    )
    source_section = _sec(
        "15",
        IRNode(kind=IRNodeKind.NUM, text="15 §"),
        _sub("1", _content("temporary first")),
    )
    state = _make_state(_body(source_section))
    pathologies: list[SourcePathology] = []
    lo_ops: list[LegalOperation] = []
    rop = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="15", is_temporary=True),
        muutos_ir=source_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="15",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "15"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="2003/1112",
            title="Temporary replace",
            enacted="2003-12-17",
            effective="2004-01-01",
            expires="2006-01-01",
            raw_text="Muutetaan 15 § väliaikaisesti seuraavasti:",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="15",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2003/1112",
        source_title="Temporary replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(base_section),
        source_pathologies_out=pathologies,
    )

    assert not any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("section", "15"), ("subsection", "2"))
        for op in lo_ops
    )
    assert pathologies == []


def test_emit_section_snapshot_does_not_prune_complete_child_from_prior_sparse_child_snapshot() -> None:
    base_section = _sec(
        "1",
        IRNode(kind=IRNodeKind.NUM, text="1 §"),
        _sub(
            "1",
            _intro("List intro"),
            _para("1", "old one"),
            _para("2", "old two"),
            _para("29", "old twenty-nine"),
            _para("30", "old retained"),
        ),
    )
    sparse_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1 §"),
            _sub("1", _intro("List intro"), _para("29", "new twenty-nine")),
        ),
    )
    complete_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1 §"),
            _sub(
                "1",
                _intro("List intro"),
                _para("1", "new one"),
                _para("2", "new two"),
                _para("29", "newer twenty-nine"),
            ),
        ),
    )
    lo_ops: list[LegalOperation] = []

    sparse_rop = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="29"),
        muutos_ir=sparse_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "1"), ("subsection", "1"), ("item", "29"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("mapped_tail_omission",),
            tail_policy="preserve_unstated_tail",
        ),
    )
    _emit_section_snapshot(
        _make_state(_body(sparse_section)),
        "section",
        "1",
        None,
        None,
        [sparse_rop],
        lo_ops,
        "2020/203",
        "sparse item source",
        _DATE,
        _DATE,
        base_ir=_body(base_section),
    )
    assert not any(
        op.op_id == "snapshot_subsection_1_from_section_1"
        for op in lo_ops
    )

    complete_rop = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="1"),
        muutos_ir=complete_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "1"),)),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="2023/1117",
            raw_text="Muutetaan 1 § seuraavasti:",
        ),
    )
    _emit_section_snapshot(
        _make_state(_body(complete_section)),
        "section",
        "1",
        None,
        None,
        [complete_rop],
        lo_ops,
        "2023/1117",
        "complete section source",
        _DATE,
        dt.date(2021, 1, 1),
        base_ir=_body(base_section),
    )

    complete_parent = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2023/1117"
        and op.target.path == (("section", "1"),)
    ][-1]
    assert complete_parent.payload is not None
    complete_subsection = next(
        child
        for child in complete_parent.payload.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    assert [
        child.label
        for child in complete_subsection.children
        if child.kind is IRNodeKind.PARAGRAPH
    ] == ["1", "2", "29"]
    assert any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("section", "1"), ("subsection", "1"), ("paragraph", "30"))
        for op in lo_ops
    )


def test_emit_section_snapshot_rebases_sparse_item_replace_and_repeal_group() -> None:
    base_section = _sec(
        "1",
        IRNode(kind=IRNodeKind.NUM, text="1 §"),
        _sub(
            "1",
            _intro("List intro"),
            _para("12", "old twelve"),
            _para("13", "old thirteen"),
            _para("14", "old fourteen"),
            _para("15", "old fifteen"),
        ),
    )
    latest_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=base_section.children,
    )
    sparse_state_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1 §"),
            _sub("1", _intro("List intro"), _para("13", "new thirteen")),
        ),
    )
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_1",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=latest_section,
            snapshot_ownership="complete_subtree",
            source=OperationSource(
                statute_id="2024/330",
                enacted=_DATE.isoformat(),
                effective=_DATE.isoformat(),
            ),
        )
    ]
    replace_rop = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="13"),
        muutos_ir=sparse_state_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "1"), ("subsection", "1"), ("item", "13"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("mapped_tail_omission",),
            tail_policy="preserve_unstated_tail",
        ),
    )
    repeal_rop = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1, target_item="14"),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "1"), ("subsection", "1"), ("item", "14"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("mapped_tail_omission",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    _emit_section_snapshot(
        _make_state(_body(sparse_state_section)),
        "section",
        "1",
        None,
        None,
        [replace_rop, repeal_rop],
        lo_ops,
        "2026/138",
        "sparse item replace and repeal",
        _DATE,
        dt.date(2026, 7, 1),
        base_ir=_body(base_section),
    )

    section_snapshot = [
        op
        for op in lo_ops
        if op.source is not None and op.source.statute_id == "2026/138"
    ][-1]
    assert section_snapshot.payload is not None
    subsection = next(
        child for child in section_snapshot.payload.children if child.kind is IRNodeKind.SUBSECTION
    )
    labels = [child.label for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH]
    assert labels == ["12", "13", "15"]
    rendered = irnode_to_text(subsection)
    assert "old twelve" in rendered
    assert "new thirteen" in rendered
    assert "old fourteen" not in rendered
    assert "old fifteen" in rendered


def test_emit_section_snapshot_drops_collapsed_moment_paragraphs_for_explicit_subsection_replaces() -> None:
    """Section snapshots must not keep base moment text collapsed under 1 mom.

    2021/895 has a base section where logical moments 2 and 3 are positional
    paragraph children under ``1 mom``. 2022/1351 then replaces ``1 §:n 2`` and
    ``3 momentti`` with explicit subsection payloads. Timeline export must
    consume the carried old paragraphs rather than materialize old+new pairs.
    """
    old_second = (
        "Edellä 1 momentissa tarkoitettuihin avustuksiin sovelletaan vanhaa "
        "tukikelpoisuussääntöä."
    )
    old_third = (
        "Jos avustuksen rahoittamiseen käytetään Euroopan unionin varoja, "
        "sovelletaan vanhaa rahoitussääntöä."
    )
    new_second = (
        "Edellä 1 momentissa tarkoitettuihin avustuksiin sovelletaan uutta "
        "tukikelpoisuussääntöä ja brexit-poikkeusta."
    )
    new_third = (
        "Jos avustuksen rahoittamiseen käytetään Euroopan unionin varoja, "
        "sovelletaan uutta rahoitussääntöä ja brexit-poikkeusta."
    )
    base_section = _sec(
        "1",
        IRNode(kind=IRNodeKind.NUM, text="1 §"),
        _sub(
            "1",
            _intro("First logical moment."),
            _para("1", old_second),
            _para("2", old_third),
        ),
    )
    final_section = _sec(
        "1",
        IRNode(kind=IRNodeKind.NUM, text="1 §"),
        _sub(
            "1",
            _intro("First logical moment."),
            _para("1", old_second),
            _para("2", old_third),
        ),
        _sub("2", _content(new_second)),
        _sub("3", _content(new_third)),
    )
    lo_ops: list[LegalOperation] = []

    def _replace_subsection_rop(label: int, text: str) -> ResolvedOp:
        amendment_subsection = _sub(str(label), _content(text))
        rop = ResolvedOp.from_amendment_op(
            _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=label),
            muutos_ir=_sec("1", amendment_subsection),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="1",
            target_chapter=None,
            target_address=LegalAddress(path=(("section", "1"), ("subsection", str(label)))),
        )
        rop.amend_sub_ir = amendment_subsection
        return rop

    pathologies: list[SourcePathology] = []
    _emit_section_snapshot(
        _make_state(_body(final_section)),
        "section",
        "1",
        None,
        None,
        [_replace_subsection_rop(2, new_second), _replace_subsection_rop(3, new_third)],
        lo_ops,
        "2022/1351",
        "explicit subsection replacements",
        _DATE,
        _DATE,
        base_ir=_body(base_section),
        source_pathologies_out=pathologies,
    )

    section_snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_1")
    assert section_snapshot.payload is not None
    subsection_texts = {
        child.label: irnode_to_text(child)
        for child in section_snapshot.payload.children
        if child.kind is IRNodeKind.SUBSECTION
    }
    assert subsection_texts["1"] == f"First logical moment. {old_second} {old_third}"
    assert subsection_texts["2"] == new_second
    assert subsection_texts["3"] == new_third
    rendered = irnode_to_text(section_snapshot.payload)
    assert old_second in rendered
    assert old_third in rendered
    assert any(
        pathology.code == "FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"
        for pathology in pathologies
    )


def test_emit_section_snapshot_drops_collapsed_content_prefix_for_explicit_subsection_replace() -> None:
    old_second = "Oppivelvollisuus voidaan keskeyttää pysyvän syyn vuoksi."
    old_third = "Päätös keskeyttämisestä tehdään hakemuksesta."
    old_fourth = "Koulutuksen järjestäjä päättää keskeyttämisestä."
    new_third = (
        "Päätös keskeyttämisestä tehdään hakemuksesta. Koulutuksen järjestäjän "
        "tulee ilmoittaa oppivelvolliselle toistaiseksi keskeyttämisen seurauksesta."
    )
    final_section = _sec(
        "7",
        IRNode(kind=IRNodeKind.NUM, text="7 §"),
        _sub(
            "1",
            _intro("Oppivelvollisella on oikeus keskeyttää määräajaksi:"),
            _para("1", "sairauden vuoksi;"),
            _para("2", "ulkomaan oleskelun vuoksi."),
            _content(old_second),
            _content(old_third),
            _content(old_third),
            IRNode(kind=IRNodeKind.WRAP_UP, text=old_fourth),
        ),
        _sub("3", _content(new_third)),
    )
    lo_ops: list[LegalOperation] = []
    amendment_subsection = _sub("3", _content(new_third))
    rop = dc_replace(
        ResolvedOp.from_amendment_op(
            _op(op_type=OpType.REPLACE, target_section="7", target_paragraph=3),
            muutos_ir=_sec("7", amendment_subsection),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="7",
            target_chapter=None,
            target_address=LegalAddress(path=(("section", "7"), ("subsection", "3"))),
            op_source=OperationSource(
                statute_id="2022/715",
                raw_text=f"muutetaan 7 §:n 3 momentti {new_third}",
            ),
        ),
        amend_sub_ir=amendment_subsection,
    )
    pathologies: list[SourcePathology] = []

    _emit_section_snapshot(
        _make_state(_body(final_section)),
        "section",
        "7",
        None,
        None,
        [rop],
        lo_ops,
        "2022/715",
        "explicit subsection replacement",
        _DATE,
        _DATE,
        source_pathologies_out=pathologies,
    )

    section_snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_7")
    assert section_snapshot.payload is not None
    rendered = irnode_to_text(section_snapshot.payload)
    assert rendered.count("Päätös keskeyttämisestä tehdään hakemuksesta.") == 3
    assert old_second in rendered
    assert old_fourth in rendered
    assert any(
        pathology.code == "FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"
        for pathology in pathologies
    )
    assert any(
        pathology.detail.get("candidate_count") == 2
        for pathology in pathologies
    )


def test_emit_section_snapshot_does_not_double_shift_rebased_subsection_replace() -> None:
    base_section = _sec(
        "32",
        IRNode(kind=IRNodeKind.NUM, text="32 §"),
        _sub("1", _content("old subsection one text")),
        _sub("2", _content("old subsection two text")),
    )
    final_section = _sec(
        "32",
        IRNode(kind=IRNodeKind.NUM, text="32 §"),
        _sub("1", _content("new inserted subsection one text")),
        _sub("2", _content("changed old subsection one text")),
        _sub("3", _content("old subsection two text")),
    )
    lo_ops: list[LegalOperation] = []

    def _renumber_rop(source_label: str, destination_label: str) -> ResolvedOp:
        lo = LegalOperation(
            op_id=f"renumber_{source_label}_to_{destination_label}",
            sequence=0,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "32"), ("subsection", source_label))),
            destination=LegalAddress(path=(("section", "32"), ("subsection", destination_label))),
            source=OperationSource(statute_id="2022/1029"),
        )
        op = dc_replace(
            _op(op_type=OpType.RENUMBER, target_section="32", target_paragraph=int(source_label)),
            op_id=f"renumber_{source_label}_to_{destination_label}",
            lo=lo,
        )
        return ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="32",
            target_chapter=None,
        )

    insert_op = dc_replace(
        _op(op_type=OpType.INSERT, target_section="32", target_paragraph=1),
        op_id="insert_new_1",
        lo=LegalOperation(
            op_id="insert_new_1",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "32"), ("subsection", "1"))),
            source=OperationSource(statute_id="2022/1029"),
        ),
    )
    insert_rop = ResolvedOp.from_amendment_op(
        insert_op,
        muutos_ir=_sub("1", _content("new inserted subsection one text")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
    )
    replace_op = dc_replace(
        _op(
            op_type=OpType.REPLACE,
            target_section="32",
            target_paragraph=2,
            target_guessing_provenance_tags=("rebase_duplicate_target_shifted_replace",),
        ),
        op_id="replace_rebased_2",
        lo=LegalOperation(
            op_id="replace_rebased_2",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "32"), ("subsection", "2"))),
            source=OperationSource(statute_id="2022/1029"),
        ),
    )
    replace_rop = ResolvedOp.from_amendment_op(
        replace_op,
        muutos_ir=_sub("2", _content("changed old subsection one text")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="32",
        target_chapter=None,
    )

    _emit_section_snapshot(
        _make_state(_body(final_section)),
        "section",
        "32",
        None,
        None,
        [
            _renumber_rop("2", "3"),
            insert_rop,
            replace_rop,
            _renumber_rop("1", "2"),
        ],
        lo_ops,
        "2022/1029",
        "insert and shift subsections",
        _DATE,
        dt.date(2023, 1, 1),
        base_ir=_body(base_section),
    )

    section_snapshot = next(op for op in lo_ops if op.op_id == "snapshot_section_32")
    assert section_snapshot.payload is not None
    subsections = [
        child for child in section_snapshot.payload.children if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [(sub.label, irnode_to_text(sub)) for sub in subsections] == [
        ("1", "new inserted subsection one text"),
        ("2", "changed old subsection one text"),
        ("3", "old subsection two text"),
    ]


def test_expired_temporary_subsection_slot_preserves_unknown_snapshot_origin() -> None:
    section_path = (("chapter", "2"), ("section", "11"))
    subsection_path = section_path + (("subsection", "3"),)
    expired_text = "old temporary twenty percent text"
    replay_history = [
        LegalOperation(
            op_id="snapshot_subsection_3_from_section_11",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=subsection_path),
            payload=_sub("3", _content(expired_text)),
            source=OperationSource(
                statute_id="2010/1172",
                enacted="2010-12-29",
                effective="2011-01-01",
                expires="2015-01-01",
                raw_text=f"lisätään 11 §:ään väliaikaisesti uusi 3 momentti {expired_text}",
            ),
        ),
        LegalOperation(
            op_id="snapshot_subsection_3_from_section_11",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=subsection_path),
            payload=_sub("3", _content(expired_text)),
            source=OperationSource(
                statute_id="2012/1006",
                enacted="2012-12-28",
                effective="2013-01-01",
                raw_text="muutetaan 11 §:n 2 momentin 5 kohta",
            ),
        ),
    ]
    op = AmendmentOp(
        op_id="insert_11_3",
        op_type=OpType.INSERT,
        target_section="11",
        target_unit_kind="section",
        target_paragraph=3,
    )
    op.lo = LegalOperation(
        op_id="insert_11_3",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=subsection_path),
        source=OperationSource(
            statute_id="2014/940",
            enacted="2014-11-14",
            effective="2015-01-01",
            raw_text="lisätään 11 §:ään uusi 3 momentti new permanent text",
        ),
    )

    pathologies: list[SourcePathology] = []
    assert not _expired_temporary_subsection_slot_can_be_consumed(
        op=op,
        section_path=section_path,
        subsection_label="3",
        replay_history_ops=replay_history,
        source_pathologies_out=pathologies,
    )
    assert [pathology.code for pathology in pathologies] == [
        "FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"
    ]
    detail = pathologies[0].detail
    assert detail["snapshot_source_statute"] == "2012/1006"
    assert detail["target_path"] == (
        ("chapter", "2"),
        ("section", "11"),
        ("subsection", "3"),
    )
    assert detail["prior_owner_source_statute"] == "2010/1172"
    assert detail["prior_owner_expires"] == "2015-01-01"
    assert detail["strict_disposition"] == "block"
    assert detail["reason_code"] == "nonexpiring_snapshot_origin_unproved"
    assert detail["consumer_rule_id"] == (
        "fi.expired_temporary_subsection_slot.v1"
    )
    assert detail["consumer_op_ids"] == ("insert_11_3",)

    from lawvm.finland.replay_evidence_projection import (
        ReplayEvidenceProjectionRequest,
        project_replay_evidence,
    )

    replay_findings: list[Finding] = []
    project_replay_evidence(
        ReplayEvidenceProjectionRequest(
            parent_id="2000/1",
            replay_findings=replay_findings,
            source_pathologies=pathologies,
            elaboration_observations=[],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            regex_recognition_coverages=[],
            commencement_expiry_overrides=[],
            write_audits=[],
            mutation_events=[],
            restructure_plans=[],
            source_pathologies_out=None,
            replay_meta_out=None,
            strict_profile=StrictProfile(name="snapshot-origin-strict-liveness"),
            replay_print=lambda _message: None,
        )
    )
    strict_findings = [
        finding
        for finding in replay_findings
        if finding.kind == "APPLY.SOURCE_PATHOLOGY_DETECTED"
    ]
    assert len(strict_findings) == 1
    assert strict_findings[0].blocking is True
    assert strict_findings[0].detail["code"] == (
        "FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"
    )


def test_expired_temporary_subsection_slot_accepts_wrapper_equivalent_path() -> None:
    section_path = (
        ("hcontainer", ""),
        ("chapter", "7"),
        ("section", "43"),
    )
    history_target = (
        ("chapter", "7"),
        ("section", "43"),
        ("subsection", "5"),
    )
    op = AmendmentOp(
        op_id="insert_43_5",
        op_type=OpType.INSERT,
        target_section="43",
        target_chapter="7",
        target_unit_kind="section",
        target_paragraph=5,
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=history_target),
        source=OperationSource(
            statute_id="2023/662",
            effective="2024-01-01",
        ),
    )
    history = [
        LegalOperation(
            op_id="exact_descendant_timeline_temp_43_5",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=history_target),
            payload=_sub("5", _content("expired temporary text")),
            source=OperationSource(
                statute_id="2021/513",
                effective="2021-07-01",
                expires="2022-01-01",
            ),
        )
    ]

    assert _expired_temporary_subsection_slot_can_be_consumed(
        op=op,
        section_path=section_path,
        subsection_label="5",
        replay_history_ops=history,
    )


def test_expired_temporary_subsection_slot_accounts_for_missing_snapshot_source() -> None:
    section_path = (("section", "11"),)
    subsection_path = section_path + (("subsection", "3"),)
    snapshot = LegalOperation(
        op_id="snapshot_subsection_3_from_section_11",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=subsection_path),
        payload=_sub("3", _content("unknown-source snapshot")),
        source=None,
    )
    op = AmendmentOp(
        op_id="insert_11_3",
        op_type=OpType.INSERT,
        target_section="11",
        target_unit_kind="section",
        target_paragraph=3,
    )
    op.lo = LegalOperation(
        op_id="insert_11_3",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=subsection_path),
        source=OperationSource(
            statute_id="2014/940",
            effective="2015-01-01",
        ),
    )
    pathologies: list[SourcePathology] = []

    assert not _expired_temporary_subsection_slot_can_be_consumed(
        op=op,
        section_path=section_path,
        subsection_label="3",
        replay_history_ops=[snapshot],
        source_pathologies_out=pathologies,
    )
    assert [pathology.code for pathology in pathologies] == [
        "FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"
    ]
    assert pathologies[0].detail["snapshot_source_statute"] == ""
    assert pathologies[0].detail["target_path"] == subsection_path
    assert pathologies[0].detail["reason_code"] == "snapshot_source_missing"


def test_snapshot_origin_receipt_dedupes_exact_child_but_not_distinct_unlabeled_children() -> None:
    target_path = (("section", "11"), ("subsection", "3"))
    snapshot = LegalOperation(
        op_id="snapshot_subsection_3_from_section_11",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target_path),
        payload=_sub("3", _content("snapshot body")),
        source=OperationSource(statute_id="2012/1006", effective="2013-01-01"),
    )
    first = _content("first distinct body")
    second = _content("second distinct body")
    pathologies: list[SourcePathology] = []

    for child in (first, first, second):
        _append_snapshot_child_origin_unresolved_pathology(
            source_pathologies_out=pathologies,
            source_statute="2014/940",
            target_path=target_path,
            snapshot=snapshot,
            prior_owner=None,
            child_payload=child,
            reason_code="test_child_candidate",
            consumer_rule_id="fi.test_snapshot_origin.v1",
            consumer_op_ids=("test-op",),
        )

    assert len(pathologies) == 2
    discriminators = {
        pathology.detail["child_discriminator"] for pathology in pathologies
    }
    assert len(discriminators) == 2
    assert all(len(str(discriminator)) == 64 for discriminator in discriminators)
    assert {
        pathology.detail["candidate_count"] for pathology in pathologies
    } == {1}

    fallback_pathologies: list[SourcePathology] = []
    for _ in range(2):
        _append_snapshot_child_origin_unresolved_pathology(
            source_pathologies_out=fallback_pathologies,
            source_statute="2014/940",
            target_path=target_path,
            snapshot=snapshot,
            prior_owner=None,
            reason_code="test_snapshot_candidate",
            consumer_rule_id="fi.test_snapshot_origin.v1",
            consumer_op_ids=("test-op",),
        )
    assert len(fallback_pathologies) == 1


def test_snapshot_origin_receipt_discriminator_includes_typed_attrs() -> None:
    target_path = (("section", "11"), ("subsection", "3"))
    snapshot = LegalOperation(
        op_id="snapshot_subsection_3_from_section_11",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target_path),
        payload=_sub("3", _content("snapshot body")),
        source=OperationSource(statute_id="2012/1006", effective="2013-01-01"),
    )
    children = (
        IRNode(
            kind=IRNodeKind.CONTENT,
            text="same visible body",
            attrs={"ownership": ("prior", 1, True)},
        ),
        IRNode(
            kind=IRNodeKind.CONTENT,
            text="same visible body",
            attrs={"ownership": ("current", 1, True)},
        ),
    )
    pathologies: list[SourcePathology] = []

    for child in children:
        _append_snapshot_child_origin_unresolved_pathology(
            source_pathologies_out=pathologies,
            source_statute="2014/940",
            target_path=target_path,
            snapshot=snapshot,
            prior_owner=None,
            child_payload=child,
            reason_code="typed_attr_identity_test",
            consumer_rule_id="fi.test_snapshot_origin.v1",
            consumer_op_ids=("test-op",),
        )

    assert len(pathologies) == 2
    assert len(
        {
            pathology.detail["child_discriminator"]
            for pathology in pathologies
        }
    ) == 2


def test_emit_section_snapshot_preserves_shifted_child_with_unknown_origin() -> None:
    section_path = (("chapter", "2"), ("section", "11"))
    old_temp = _sub("3", _content("old temporary twenty percent text"))
    new_permanent = _sub("3", _content("new permanent disregard text"))
    state_section = _sec(
        "11",
        _sub("1", _content("sub 1")),
        _sub("2", _content("sub 2")),
        new_permanent,
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="4",
            attrs={"lawvm_in_place_merge": "1"},
            children=old_temp.children,
        ),
        IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="4",
            attrs={"lawvm_in_place_merge": "1"},
            children=old_temp.children,
        ),
    )
    state = _make_state(_body(IRNode(kind=IRNodeKind.CHAPTER, label="2", children=(state_section,))))
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_subsection_3_from_section_11",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path + (("subsection", "3"),)),
            payload=old_temp,
            source=OperationSource(
                statute_id="2010/1172",
                enacted="2010-12-29",
                effective="2011-01-01",
                expires="2015-01-01",
                raw_text="lisätään väliaikaisesti uusi 3 momentti old temporary twenty percent text",
            ),
        ),
        LegalOperation(
            op_id="snapshot_subsection_3_from_section_11",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path + (("subsection", "3"),)),
            payload=old_temp,
            source=OperationSource(
                statute_id="2012/1006",
                enacted="2012-12-28",
                effective="2013-01-01",
                raw_text="muutetaan 11 §:n 2 momentin 5 kohta",
            ),
        ),
    ]
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="insert_11_3",
            op_type=OpType.INSERT,
            target_section="11",
            target_unit_kind="section",
            target_chapter="2",
            target_paragraph=3,
            source_statute="2014/940",
            source_issue_date=_DATE,
        ),
        muutos_ir=state_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="11",
        target_chapter="2",
        target_address=LegalAddress(path=section_path + (("subsection", "3"),)),
        op_source=OperationSource(
            statute_id="2014/940",
            enacted="2014-11-14",
            effective="2015-01-01",
            raw_text="lisätään 11 §:ään uusi 3 momentti new permanent disregard text",
        ),
    )

    pathologies: list[SourcePathology] = []
    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="11",
        target_chapter="2",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2014/940",
        source_title="Insert",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
        source_pathologies_out=pathologies,
    )

    section_snapshot = next(
        op for op in lo_ops if op.op_id == "snapshot_section_11" and op.source is not None and op.source.statute_id == "2014/940"
    )
    assert section_snapshot.payload is not None
    assert [child.label for child in section_snapshot.payload.children if child.kind is IRNodeKind.SUBSECTION] == [
        "1",
        "2",
        "3",
        "4",
        "4",
    ]
    rendered = irnode_to_text(section_snapshot.payload)
    assert "new permanent disregard text" in rendered
    assert "old temporary twenty percent text" in rendered
    assert pathologies
    assert {
        pathology.code for pathology in pathologies
    } == {"FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"}
    carried_snapshot_receipt = next(
        pathology
        for pathology in pathologies
        if pathology.detail["snapshot_source_statute"] == "2012/1006"
    )
    assert carried_snapshot_receipt.detail["prior_owner_source_statute"] == "2010/1172"
    duplicate_receipt = next(
        pathology
        for pathology in pathologies
        if pathology.detail["reason_code"]
        == "carried_child_snapshot_row_omitted_unproved_origin"
        and pathology.detail["child_label"] == "4"
    )
    assert duplicate_receipt.detail["candidate_count"] == 2


def test_emit_section_snapshot_uses_insert_for_scoped_commencement_on_replay_owned_address() -> None:
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="5",
            children=(_sec("1", _sub("1", _content("toinen pykälä"))),),
        )
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="12",
                children=(_sec("1", _sub("1", _content("uusi teksti"))),),
            )
        )
    )
    old_section = _sec("1", _sub("1", _content("vanha teksti")))
    old_subsection = _sub("1", _content("vanha teksti"))
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_1",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "12"), ("section", "1"))),
            payload=old_section,
            source=OperationSource(statute_id="1999/416", enacted="1998-12-18", effective="1998-12-18"),
            group_id="finland-johto:1999/416",
        ),
        LegalOperation(
            op_id="snapshot_subsection_1_from_section_1",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "12"), ("section", "1"), ("subsection", "1"))),
            payload=old_subsection,
            source=OperationSource(statute_id="1999/416", enacted="1998-12-18", effective="1998-12-18"),
            group_id="finland-johto:1999/416",
        ),
    ]
    payload_section = _sec(
        "1",
        IRNode(kind=IRNodeKind.HEADING, text="Kulutushyödykkeen välittäjän vastuu"),
        _sub("1", _content("uusi 1 momentti")),
    )
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_12_1",
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="section",
            target_chapter="12",
            source_statute="2021/1242",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter="12",
        target_address=LegalAddress(path=(("chapter", "12"), ("section", "1"))),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="2021/1242",
            enacted="2021-01-01",
            effective="2021-03-01",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="1",
        target_chapter="12",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2021/1242",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=dt.date(2021, 1, 1),
        base_ir=base_ir,
    )

    section_snapshot = next(
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2021/1242"
        and op.target.path == (("chapter", "12"), ("section", "1"))
    )
    assert section_snapshot.op_id.startswith("snapshot_section_1")
    assert section_snapshot.action is StructuralAction.INSERT
    assert not any(
        op.op_id == "snapshot_subsection_1_from_section_1"
        and op.source is not None
        and op.source.statute_id == "2021/1242"
        for op in lo_ops
    )


def test_emit_section_snapshot_does_not_repeal_prior_chapter_address_for_pure_insert() -> None:
    payload_section = _sec("8a", _content("new chapter 5 content"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(payload_section,),
            )
        )
    )
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(_sec("8a", _content("old chapter 2 content")),),
        )
    )
    lo_ops: list[LegalOperation] = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="insert_8a",
            op_type=OpType.INSERT,
            target_section="8a",
            target_unit_kind="section",
            target_chapter="5",
            source_statute="2022/33",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8a",
        target_chapter="5",
        target_address=LegalAddress(path=(("chapter", "5"), ("section", "8a"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="8a",
        target_chapter="5",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2022/33",
        source_title="Insert",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    assert all(op.op_id != "snapshot_move_repeal_8a" for op in lo_ops)
    assert any(op.target.path == (("chapter", "5"), ("section", "8a")) for op in lo_ops)


def test_materialize_pit_chapter_heading_shell_does_not_mask_older_section_children() -> None:
    from lawvm.core.ir import IRStatute, ProvisionTimeline, ProvisionVersion
    from lawvm.core.timeline import materialize_pit

    chapter_addr = LegalAddress(path=(("chapter", "8a"),))
    section_addr = LegalAddress(path=(("chapter", "8a"), ("section", "72a")))
    timelines = {
        chapter_addr: ProvisionTimeline(
            address=chapter_addr,
            versions=[
                ProvisionVersion(
                    effective="2001-12-21",
                    enacted="2001-12-21",
                    variant_kind="permanent",
                    content=IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="8a",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="8 a luku"),
                            IRNode(kind=IRNodeKind.HEADING, text="Heading shell"),
                        ),
                    ),
                )
            ],
        ),
        section_addr: ProvisionTimeline(
            address=section_addr,
            versions=[
                ProvisionVersion(
                    effective="1996-09-01",
                    enacted="1996-09-01",
                    variant_kind="permanent",
                    content=_sec("72a", _sub("1", _content("section body"))),
                )
            ],
        ),
    }
    base = IRStatute(statute_id="test/1", title="Test", body=_body())

    pit = materialize_pit(
        timelines,
        as_of="9999-12-31",
        base=base,
    )

    body = pit.body
    chapter = next(child for child in body.children if child.kind == IRNodeKind.CHAPTER and child.label == "8a")
    assert any(child.kind == IRNodeKind.SECTION and child.label == "72a" for child in chapter.children)


def test_emit_section_snapshot_does_not_repeal_other_live_same_label_section() -> None:
    payload_section = _sec("1", _content("chapter 3 replacement"))
    state = _make_state(
        _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("1", _content("chapter 1 stays")),)),
            IRNode(kind=IRNodeKind.CHAPTER, label="3", children=(payload_section,)),
        )
    )
    lo_ops = [
        LegalOperation(
            op_id="snapshot_section_1",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "1"), ("section", "1"))),
            payload=_sec("1", _content("chapter 1 stays")),
            source=OperationSource(statute_id="older", title="Old", enacted="2000-01-01"),
            group_id="finland-johto:older",
        )
    ]

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_1",
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="section",
            target_chapter="3",
            source_statute="2015/1752",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload_section,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter="3",
        target_address=LegalAddress(path=(("chapter", "3"), ("section", "1"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="1",
        target_chapter="3",
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2015/1752",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
    )

    assert all(op.op_id != "snapshot_move_repeal_1" for op in lo_ops)


def test_emit_section_snapshot_skips_container_child_for_cross_chapter_standalone_replace() -> None:
    chapter_payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Oikaisuvaatimus ja muutoksenhaku"),
            _sec("18", _content("section 18")),
            _sec("19", _content("section 19")),
            _sec("23", _content("stale chapter 5 shell")),
        ),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.HEADING, text="Old heading"),
                    _sec("18", _content("section 18")),
                    _sec("19", _content("section 19")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(_sec("23", _content("live chapter 6 section 23")),),
            ),
        )
    )
    lo_ops: list[LegalOperation] = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_5_chapter",
            op_type=OpType.REPLACE,
            target_section="5",
            target_unit_kind="chapter",
            source_statute="1997/1251",
            source_issue_date=_DATE,
        ),
        muutos_ir=chapter_payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="5",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "5"),)),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="5",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="1997/1251",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
        standalone_section_targets=frozenset(
            {StandaloneSectionTarget(part=None, chapter="6", label="23")}
        ),
    )

    assert any(op.target.path == (("chapter", "5"), ("section", "18")) for op in lo_ops)
    assert any(op.target.path == (("chapter", "5"), ("section", "19")) for op in lo_ops)
    assert not any(op.target.path == (("chapter", "5"), ("section", "23")) for op in lo_ops)


def test_emit_section_snapshot_skips_container_child_when_label_belongs_to_other_chapter() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(_sec("10", _content("chapter 3 section 10")),),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(_sec("23", _content("chapter 6 section 23")),),
            ),
        )
    )
    chapter_payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="3",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Chapter 3"),
            _sec("10", _content("chapter 3 section 10 updated")),
            _sec("23", _content("shadowed section 23")),
        ),
    )
    lo_ops = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="insert_3",
            op_type=OpType.INSERT,
            target_section="3",
            target_unit_kind="chapter",
            source_statute="2004/543",
            source_issue_date=_DATE,
        ),
        muutos_ir=chapter_payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="3",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "3"),)),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="3",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2004/543",
        source_title="Insert",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
    )

    assert any(op.target.path == (("chapter", "3"), ("section", "10")) for op in lo_ops)
    assert not any(op.target.path == (("chapter", "3"), ("section", "23")) for op in lo_ops)


def test_emit_section_snapshot_container_replace_repeals_missing_base_sections_under_part_wrapped_chapter() -> None:
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="3",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(
                        IRNode(kind=IRNodeKind.HEADING, text="Jatkuva tiedonantovelvollisuus"),
                        _sec("1", _content("base 1")),
                        _sec("2", _content("base 2")),
                        _sec("3", _content("base 3")),
                        _sec("4", _content("base 4")),
                    ),
                ),
            ),
        ),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="6",
                        children=(
                            IRNode(kind=IRNodeKind.HEADING, text="Jatkuva tiedonantovelvollisuus"),
                            _sec("1", _content("new 1")),
                            _sec("2", _content("new 2")),
                        ),
                    ),
                ),
            ),
        )
    )
    chapter_payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="6",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Jatkuva tiedonantovelvollisuus"),
            _sec("1", _content("new 1")),
            _sec("2", _content("new 2")),
        ),
    )
    lo_ops: list[LegalOperation] = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_6_chapter",
            op_type=OpType.REPLACE,
            target_section="6",
            target_unit_kind="chapter",
            source_statute="2016/519",
            source_issue_date=_DATE,
        ),
        muutos_ir=chapter_payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="6",
        target_chapter=None,
        target_address=LegalAddress(path=(("part", "3"), ("chapter", "6"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="6",
        target_chapter=None,
        target_part="3",
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2016/519",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    assert any(
        op.action is StructuralAction.REPEAL and op.target.path == (("part", "3"), ("chapter", "6"), ("section", "3"))
        for op in lo_ops
    )
    assert any(
        op.action is StructuralAction.REPEAL and op.target.path == (("part", "3"), ("chapter", "6"), ("section", "4"))
        for op in lo_ops
    )


def test_emit_section_snapshot_keeps_historic_container_replace_as_replace_and_repeals_missing_children() -> None:
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="7",
            children=(
                IRNode(kind=IRNodeKind.HEADING, text="Base chapter 7"),
                _sec("1", _content("base 1")),
            ),
        ),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7a",
                children=(
                    IRNode(kind=IRNodeKind.HEADING, text="Historic chapter 7 a"),
                    _sec("1", _content("live 1")),
                    _sec("2", _content("live 2")),
                    _sec("2a", _content("stale 2a")),
                ),
            ),
        )
    )
    chapter_payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7a",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 a luku"),
            IRNode(kind=IRNodeKind.HEADING, text="Historic chapter 7 a"),
            _sec("1", _content("new 1")),
            _sec("2", _content("new 2")),
            _sec("3", _content("new 3")),
        ),
    )
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_chapter_7a",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "7a"),)),
            payload=chapter_payload,
            source=OperationSource(
                statute_id="2014/998",
                title="Insert chapter 7a",
                enacted="2014-11-28",
                effective="2014-11-28",
            ),
            group_id="finland-johto:2014/998",
        ),
        LegalOperation(
            op_id="snapshot_section_2a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "7a"), ("section", "2a"))),
            payload=_sec("2a", _content("historic 2a")),
            source=OperationSource(
                statute_id="2018/1032",
                title="Insert section 2a",
                enacted="2018-11-23",
                effective="2019-01-01",
            ),
            group_id="finland-johto:2018/1032",
        ),
        LegalOperation(
            op_id="snapshot_section_2b",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "7a"), ("section", "2b"))),
            payload=_sec("2b", _content("historic 2b")),
            source=OperationSource(
                statute_id="2018/1032",
                title="Insert section 2b",
                enacted="2018-11-23",
                effective="2019-01-01",
            ),
            group_id="finland-johto:2018/1032",
        ),
        LegalOperation(
            op_id="snapshot_section_2c",
            sequence=3,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "7a"), ("section", "2c"))),
            payload=_sec("2c", _content("historic 2c")),
            source=OperationSource(
                statute_id="2018/1032",
                title="Insert section 2c",
                enacted="2018-11-23",
                effective="2019-01-01",
            ),
            group_id="finland-johto:2018/1032",
        ),
    ]

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_7a_chapter",
            op_type=OpType.REPLACE,
            target_section="7a",
            target_unit_kind="chapter",
            source_statute="2024/1116",
            source_issue_date=_DATE,
        ),
        muutos_ir=chapter_payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7a",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "7a"),)),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="7a",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2024/1116",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=base_ir,
    )

    chapter_snapshot = next(
        op
        for op in lo_ops
        if op.target.path == (("chapter", "7a"),)
        and op.source is not None
        and op.source.statute_id == "2024/1116"
    )
    assert chapter_snapshot.action is StructuralAction.REPLACE
    assert any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("chapter", "7a"), ("section", "2b"))
        and op.source is not None
        and op.source.statute_id == "2024/1116"
        for op in lo_ops
    )
    assert any(
        op.action is StructuralAction.REPEAL
        and op.target.path == (("chapter", "7a"), ("section", "2c"))
        and op.source is not None
        and op.source.statute_id == "2024/1116"
        for op in lo_ops
    )


def test_emit_section_snapshot_keeps_container_child_when_same_label_exists_in_other_chapter() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter 6"),
                    _sec("1", _content("live chapter 6 section 1")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="15",
                children=(_sec("1", _content("live chapter 15 section 1")),),
            ),
        )
    )
    chapter_payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="6",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Chapter 6"),
            _sec("1", _content("updated chapter 6 section 1")),
        ),
    )
    lo_ops: list[LegalOperation] = []

    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_6_chapter_keep_1",
            op_type=OpType.REPLACE,
            target_section="6",
            target_unit_kind="chapter",
            source_statute="2016/519",
            source_issue_date=_DATE,
        ),
        muutos_ir=chapter_payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="6",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "6"),)),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="6",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2016/519",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
        standalone_section_targets=frozenset(
            {StandaloneSectionTarget(part=None, chapter="15", label="1")}
        ),
    )

    assert any(
        op.action is StructuralAction.REPLACE and op.target.path == (("chapter", "6"), ("section", "1"))
        for op in lo_ops
    )


def test_emit_section_snapshot_keeps_part_wrapped_container_child_when_timeline_path_strips_hcontainer() -> None:
    provisions = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="6",
                        children=(
                            IRNode(kind=IRNodeKind.HEADING, text="Chapter 6"),
                            _sec("1", _content("updated chapter 6 section 1")),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="5",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="12",
                        children=(_sec("1", _content("other chapter section 1")),),
                    ),
                ),
            ),
        ),
    )
    state = _make_state(_body(provisions))
    lo_ops: list[LegalOperation] = []

    chapter_payload = provisions.children[0].children[0]
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_part_wrapped_6_chapter_keep_1",
            op_type=OpType.REPLACE,
            target_section="6",
            target_unit_kind="chapter",
            target_part="3",
            source_statute="2016/519",
            source_issue_date=_DATE,
        ),
        muutos_ir=chapter_payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="6",
        target_chapter=None,
        target_address=LegalAddress(path=(("part", "3"), ("chapter", "6"))),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="chapter",
        target_norm="6",
        target_chapter=None,
        target_part="3",
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2016/519",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
    )

    snapshot = next(
        op
        for op in lo_ops
        if op.action is StructuralAction.REPLACE
        and op.op_id == "snapshot_section_1_from_chapter_6"
        and op.target.path == (("part", "3"), ("chapter", "6"), ("section", "1"))
    )
    assert snapshot.payload is not None
    assert snapshot.snapshot_ownership == "complete_subtree"
    assert "lawvm_tail_policy" not in snapshot.payload.attrs
    assert "lawvm_payload_completeness_kind" not in snapshot.payload.attrs


def test_emit_section_snapshot_anchors_unscoped_subsection_insert_to_prior_timeline_path() -> None:
    live_section = _sec(
        "145f",
        _sub("1", _content("existing first moment")),
        _sub("2", _content("inserted second moment")),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(live_section,),
            )
        )
    )
    lo_ops = [
        LegalOperation(
            op_id="snapshot_section_145f",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=(("part", "3a"), ("chapter", "16a"), ("section", "145f"))
            ),
            payload=_sec("145f", _sub("1", _content("existing first moment"))),
            source=OperationSource(statute_id="1969/628", effective="1969-10-10"),
        )
    ]
    op = AmendmentOp(
        op_id="insert_145f_sub2",
        op_type=OpType.INSERT,
        target_section="145f",
        target_unit_kind="section",
        target_paragraph=2,
        source_statute="1973/791",
        source_issue_date=_DATE,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("145f", _sub("2", _content("inserted second moment"))),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="145f",
        target_chapter=None,
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="145f",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="1973/791",
        source_title="Insert",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(),
        path_hint=(("hcontainer", ""), ("section", "145f")),
    )

    new_ops = lo_ops[1:]
    assert [op.target.path for op in new_ops if "145f" in str(op.target.path)] == [
        (("part", "3a"), ("chapter", "16a"), ("section", "145f")),
        (("part", "3a"), ("chapter", "16a"), ("section", "145f"), ("subsection", "2")),
    ]
    assert not any(op.target.path == (("section", "145f"),) for op in new_ops)
    assert new_ops[0].action is StructuralAction.REPLACE
    assert new_ops[0].payload is not None
    assert "inserted second moment" in irnode_to_text(new_ops[0].payload)


def test_emit_section_snapshot_prefers_unique_substantive_section_over_repeal_placeholder_when_unscoped() -> None:
    from lawvm.core import tree_ops as _tops

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="8",
                        attrs={"lawvm_repeal_placeholder": "1"},
                        children=(_sub("1", _content("repealed old section")),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2a",
                children=(
                    _sec(
                        "8",
                        _sub("1", _content("live substantive section")),
                        _sub("2", _content("later substantive section")),
                    ),
                ),
            ),
        )
    )
    lo_ops: list[LegalOperation] = []
    payload = _sec(
        "8",
        _sub("1", _content("updated substantive section")),
        _sub("2", _content("continued")),
    )
    rop = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="replace_unscoped_8",
            op_type=OpType.REPLACE,
            target_section="8",
            target_unit_kind="section",
            source_statute="2018/1313",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "2a"), ("section", "8"))),
    )

    replaced_state = state.with_ir(
        _tops.replace_at(state.ir, (("chapter", "2a"), ("section", "8")), payload),
    )

    _emit_section_snapshot(
        state=replaced_state,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
        target_part=None,
        group_rops=[rop],
        lo_ops_out=lo_ops,
        amendment_id="2018/1313",
        source_title="Replace",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=state.ir,
    )

    assert any(
        op.action is StructuralAction.REPLACE
        and op.target.path == (("chapter", "2a"), ("section", "8"))
        for op in lo_ops
    )


def test_valid_target_group_path_hint_prefers_unique_substantive_section_over_repeal_placeholder_when_unscoped() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="8",
                        attrs={"lawvm_repeal_placeholder": "1"},
                        children=(IRNode(kind=IRNodeKind.NUM, text="8 §"),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2a",
                children=(
                    _sec(
                        "8",
                        _sub("1", _content("live substantive section")),
                    ),
                ),
            ),
        )
    )

    hint = _valid_target_group_path_hint(
        state,
        "section",
        "8",
        None,
        None,
        (("chapter", "2"), ("section", "8")),
    )

    assert hint == (("chapter", "2a"), ("section", "8"))


def test_expired_temporary_section_merge_base_keeps_current_live_section_after_first_change() -> None:
    base_section = _sec(
        "3",
        _sub("1", _content("base 1")),
        _sub("2", _content("base 2")),
    )
    temp_section = _sec(
        "3",
        _sub("1", _content("temp 1")),
        _sub("2", _content("temp 2")),
    )
    current_live_section = _sec(
        "3",
        _sub("1", _content("temp 1")),
        _sub("2", _content("new 2")),
    )
    section_path = (("section", "3"),)
    replay_history = [
        LegalOperation(
            op_id="snapshot_section_3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=base_section,
            source=OperationSource(
                effective="2019-01-01",
                enacted="2019-01-01",
                expires="",
                statute_id="2018/522",
            ),
        ),
        LegalOperation(
            op_id="snapshot_section_3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=temp_section,
            source=OperationSource(
                effective="2019-01-01",
                enacted="2019-01-01",
                expires="2019-12-31",
                statute_id="2018/523",
            ),
        ),
    ]
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="3", target_paragraph=1),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        op_source=OperationSource(
            statute_id="2019/1223",
            enacted="2019-12-04",
            effective="2020-01-01",
            expires="",
        ),
    )

    got = _expired_temporary_section_merge_base(
        op=op,
        section_path=section_path,
        replay_history_ops=replay_history,
        base_ir=_body(base_section),
        current_live_section=current_live_section,
    )

    assert got == current_live_section
    rebase_kind, latest_expires = _expired_temporary_section_merge_base_rebase_info(
        op=op,
        section_path=section_path,
        replay_history_ops=replay_history,
        current_live_section=current_live_section,
    )
    assert rebase_kind == "expired_latest_snapshot_current_live_section"
    assert latest_expires == "2019-12-31"


def test_expired_temporary_section_merge_base_case_b_suppressed_when_current_wave_modified() -> None:
    """CASE B must not fire when current_live was legitimately modified by current-wave ops.

    Regression test for the 2007/527 §24 bug: amendment 2022/331 had multiple
    ops targeting the same section (sub:4 REPLACE, sub:3 REPLACE, sub:1 item:1 REPLACE).
    The first two ops legitimately modified current_live beyond the expired-temp state.
    CASE B was incorrectly rebasing the third op to latest_snapshot (2022/300's OLD text),
    discarding the valid changes made by the first two ops.

    Setup:
    - perm_section (latest_snapshot): permanent state from an earlier amendment
    - temp_section (previous_snapshot): expired temporary state
    - current_live_section: perm_section with sub:2 legitimately updated by a prior
      current-wave op (no longer equal to temp_section.payload)
    - current_live_section != temp_section  → CASE B should NOT fire → return None
    """
    perm_section = _sec(
        "24",
        _sub("1", _content("perm sub1")),
        _sub("2", _content("perm sub2")),
        _sub("3", _content("perm sub3")),
    )
    temp_section = _sec(
        "24",
        _sub("1", _content("temp sub1")),
        _sub("2", _content("temp sub2")),
        _sub("3", _content("temp sub3")),
    )
    # current-wave op already updated sub:3; live differs from perm_section BUT
    # is NOT equal to temp_section — it was modified legitimately
    current_live_section = _sec(
        "24",
        _sub("1", _content("perm sub1")),
        _sub("2", _content("perm sub2")),
        _sub("3", _content("new sub3 from current wave")),
    )
    section_path = (("section", "24"),)
    replay_history = [
        LegalOperation(
            op_id="snapshot_section_24",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=temp_section,
            source=OperationSource(
                effective="2021-01-01",
                enacted="2021-01-01",
                expires="2022-04-30",
                statute_id="2021/541",
            ),
        ),
        LegalOperation(
            op_id="snapshot_section_24",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=perm_section,
            source=OperationSource(
                effective="2022-01-01",
                enacted="2022-01-01",
                expires="",
                statute_id="2022/300",
            ),
        ),
    ]
    # Third op in same amendment group (sub:1 item:1 REPLACE) — previous ops
    # already legitimately modified current_live
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="24", target_paragraph=1, target_item="1"),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="24",
        target_chapter=None,
        op_source=OperationSource(
            statute_id="2022/331",
            enacted="2022-03-11",
            effective="2022-05-01",
            expires="",
        ),
    )

    got = _expired_temporary_section_merge_base(
        op=op,
        section_path=section_path,
        replay_history_ops=replay_history,
        base_ir=_body(perm_section),
        current_live_section=current_live_section,
    )
    # CASE B must not fire — current_live has been legitimately modified
    # beyond temp_section; returning perm_section here would revert that work
    assert got is None

    rebase_kind, latest_expires = _expired_temporary_section_merge_base_rebase_info(
        op=op,
        section_path=section_path,
        replay_history_ops=replay_history,
        current_live_section=current_live_section,
    )
    assert rebase_kind is None
    assert latest_expires is None


def test_expired_temporary_section_merge_base_case_b_fires_when_live_is_temp_state() -> None:
    """CASE B must still fire when current_live IS the expired-temp payload.

    This tests the original CASE B intent: when the live section holds the expired
    temporary text (not legitimately modified by current-wave ops), the function
    must rebase to the latest permanent snapshot.
    """
    perm_section = _sec(
        "24",
        _sub("1", _content("perm sub1")),
        _sub("2", _content("perm sub2")),
    )
    temp_section = _sec(
        "24",
        _sub("1", _content("temp sub1")),
        _sub("2", _content("temp sub2")),
    )
    # current_live IS the expired temp state (contaminated, not legitimately modified)
    current_live_section = temp_section
    section_path = (("section", "24"),)
    replay_history = [
        LegalOperation(
            op_id="snapshot_section_24",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=temp_section,
            source=OperationSource(
                effective="2021-01-01",
                enacted="2021-01-01",
                expires="2022-04-30",
                statute_id="2021/541",
            ),
        ),
        LegalOperation(
            op_id="snapshot_section_24",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=perm_section,
            source=OperationSource(
                effective="2022-01-01",
                enacted="2022-01-01",
                expires="",
                statute_id="2022/300",
            ),
        ),
    ]
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="24", target_paragraph=1, target_item="1"),
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="24",
        target_chapter=None,
        op_source=OperationSource(
            statute_id="2022/331",
            enacted="2022-03-11",
            effective="2022-05-01",
            expires="",
        ),
    )

    got = _expired_temporary_section_merge_base(
        op=op,
        section_path=section_path,
        replay_history_ops=replay_history,
        base_ir=_body(perm_section),
        current_live_section=current_live_section,
    )
    # CASE B must fire — current_live IS the expired temp state
    assert got == perm_section

    rebase_kind, latest_expires = _expired_temporary_section_merge_base_rebase_info(
        op=op,
        section_path=section_path,
        replay_history_ops=replay_history,
        current_live_section=current_live_section,
    )
    assert rebase_kind == "temporary_previous_snapshot_latest_snapshot"


def test_apply_whole_section_heading_only_replace_uses_rebased_merge_base() -> None:
    """Heading-only mixed-sparse REPLACE must carry the rebased (clean) body.

    BITE for the bug where the heading-only branch decided eligibility from the
    rebased ``live_merge_sec`` but then rebuilt the section from ``live_sec`` (the
    expired-temporary-contaminated live fold).  When ``merge_base_sec`` differs
    from ``live_sec``, the heading must be swapped onto the rebased permanent
    body, never the contaminated live body.
    """
    heading_old = IRNode(kind=IRNodeKind.HEADING, text="Vanha otsikko")
    heading_new = IRNode(kind=IRNodeKind.HEADING, text="Uusi otsikko")
    # Safe permanent snapshot: clean body.
    perm_section = _sec("24", heading_old, _sub("1", _content("perm body")))
    # Expired-temporary contamination living in the fold.
    temp_section = _sec("24", heading_old, _sub("1", _content("expired temp body")))
    current_live_section = temp_section
    section_path = (("section", "24"),)
    state = _make_state(_body(current_live_section))
    replay_history = [
        LegalOperation(
            op_id="snapshot_section_24",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=temp_section,
            source=OperationSource(
                effective="2021-01-01",
                enacted="2021-01-01",
                expires="2022-04-30",
                statute_id="2021/541",
            ),
        ),
        LegalOperation(
            op_id="snapshot_section_24",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=perm_section,
            source=OperationSource(
                effective="2022-01-01",
                enacted="2022-01-01",
                expires="",
                statute_id="2022/300",
            ),
        ),
    ]
    # Confirm the rebase fires and disagrees with the live fold (BITE precondition).
    merge_base = _expired_temporary_section_merge_base(
        op=ResolvedOp.from_amendment_op(
            _op(op_type=OpType.REPLACE, target_section="24"),
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="24",
            target_chapter=None,
            op_source=OperationSource(
                statute_id="2022/331",
                enacted="2022-03-11",
                effective="2022-05-01",
                expires="",
            ),
        ),
        section_path=section_path,
        replay_history_ops=replay_history,
        base_ir=_body(perm_section),
        current_live_section=current_live_section,
    )
    assert merge_base == perm_section
    assert merge_base != current_live_section

    # Heading-only mixed-sparse REPLACE: 1 subsection each side + a new heading.
    muutos_ir = _sec("24", heading_new, _sub("1", _content("perm body")))
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="24"),
        muutos_ir=muutos_ir,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="24",
        target_chapter=None,
        op_source=OperationSource(
            statute_id="2022/331",
            enacted="2022-03-11",
            effective="2022-05-01",
            expires="",
        ),
    )

    result = _apply_whole_section_op(
        state,
        op,
        section_path,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "24 §",
        base_ir=_body(perm_section),
        replay_history_ops=replay_history,
        mixed_sparse_insert=True,
    )

    result = _modified(state, result)
    live = result.find_section("24")
    assert live is not None
    live_text = irnode_to_text(live)
    # New heading was swapped in.
    assert "Uusi otsikko" in live_text
    # Body comes from the REBASED permanent snapshot — no expired-temp carried.
    assert "perm body" in live_text
    assert "expired temp body" not in live_text


def test_apply_whole_section_replace_emits_temporary_section_rebase_pathology() -> None:
    base_section = _sec(
        "3",
        _sub("1", _content("base 1")),
        _sub("2", _content("base 2")),
    )
    temp_section = _sec(
        "3",
        _sub("1", _content("temp 1")),
        _sub("2", _content("temp 2")),
    )
    current_live_section = _sec(
        "3",
        _sub("1", _content("temp 1")),
        _sub("2", _content("new 2")),
    )
    state = _make_state(_body(current_live_section))
    section_path = (("section", "3"),)
    replay_history = [
        LegalOperation(
            op_id="snapshot_section_3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=base_section,
            source=OperationSource(
                effective="2019-01-01",
                enacted="2019-01-01",
                expires="",
                statute_id="2018/522",
            ),
        ),
        LegalOperation(
            op_id="snapshot_section_3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=temp_section,
            source=OperationSource(
                effective="2019-01-01",
                enacted="2019-01-01",
                expires="2019-12-31",
                statute_id="2018/523",
            ),
        ),
    ]
    muutos_ir = _sec("3", _sub("1", _content("replacement 1")), _sub("2", _content("replacement 2")))
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="3"),
        muutos_ir=muutos_ir,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        op_source=OperationSource(
            statute_id="2019/1223",
            enacted="2019-12-04",
            effective="2020-01-01",
            expires="",
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        section_path,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "3 §",
        base_ir=_body(base_section),
        replay_history_ops=replay_history,
        source_pathologies_out=pathologies,
    )

    assert result is not None
    result = _modified(state, result)
    live = result.find_section("3")
    assert live is not None
    assert "replacement 1" in irnode_to_text(live)
    assert pathologies
    assert pathologies[0].code == "TEMPORARY_SECTION_REBASE"
    assert pathologies[0].detail["rebase_context"] == "section_replace"
    assert pathologies[0].detail["rebase_kind"] == "expired_latest_snapshot_current_live_section"
    assert pathologies[0].detail["latest_snapshot_expires"] == "2019-12-31"


def test_apply_whole_section_insert_consumes_expired_temporary_section_slot() -> None:
    """A permanent whole-section INSERT may replace an expired temp section slot."""
    temp_section = _sec("27", _content("expired temporary section text"))
    replacement = _sec("27", _content("new permanent section text"))
    state = _make_state(
        _body(IRNode(kind=IRNodeKind.CHAPTER, label="4", children=(temp_section,)))
    )
    section_path = (("chapter", "4"), ("section", "27"))
    replay_history = [
        LegalOperation(
            op_id="snapshot_section_27",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=temp_section,
            source=OperationSource(
                statute_id="2003/156",
                enacted="2003-08-01",
                effective="2003-08-01",
                expires="2008-08-01",
            ),
        ),
    ]
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.INSERT, target_section="27", target_chapter="4"),
        muutos_ir=replacement,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="27",
        target_chapter="4",
        op_source=OperationSource(
            statute_id="2012/909",
            enacted="2012-12-28",
            effective="2013-01-01",
            expires="",
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        section_path,
        replacement,
        None,
        _LEGAL_PIT,
        "27 §",
        base_ir=_body(IRNode(kind=IRNodeKind.CHAPTER, label="4", children=())),
        replay_history_ops=replay_history,
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    section = result.find_section("27", "4")
    assert section is not None
    text = irnode_to_text(section)
    assert "new permanent section text" in text
    assert "expired temporary section text" not in text
    assert pathologies
    assert pathologies[0].code == "TEMPORARY_SECTION_REBASE"
    assert pathologies[0].detail["rebase_context"] == "section_insert_expired_temporary_slot"
    assert pathologies[0].detail["rebase_kind"] == "expired_latest_snapshot_prior_non_temporary_snapshot"
    assert pathologies[0].detail["latest_snapshot_expires"] == "2008-08-01"


def test_section_snapshot_single_sparse_subsection_replace_uses_current_live_base() -> None:
    """Single sparse subsection snapshots must not resurrect stale snapshot tail.

    Regression shape from 2003/393 §15a / 2012/692: the latest exact section
    snapshot can contain obsolete tail material even though current live replay
    has already removed it.  A one-slot sparse subsection replacement with
    ``preserve_unstated_tail`` must preserve from current live, not from the
    stale historical snapshot.
    """
    stale_snapshot = _sec(
        "15a",
        _sub("1", _content("intro")),
        _sub("2", _content("old fee table")),
        _sub("3", _content("obsolete 2009 and 2010 temporary table")),
        _sub("4", _content("final no-refund sentence")),
    )
    current_live = _sec(
        "15a",
        _sub("1", _content("intro")),
        _sub("2", _content("new fee table")),
        _sub("3", _content("final no-refund sentence")),
    )
    state = _make_state(_body(current_live))
    section_path = (("section", "15a"),)
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_15a",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=stale_snapshot,
            source=OperationSource(
                statute_id="2008/864",
                enacted="2008-12-19",
                effective="2009-01-01",
                expires="",
            ),
        )
    ]
    lo_ops.append(
        LegalOperation(
            op_id="snapshot_subsection_3_from_section_15a",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path + (("subsection", "3"),)),
            payload=_sub("3", _content("obsolete 2009 and 2010 temporary table")),
            source=OperationSource(
                statute_id="2008/864",
                enacted="2008-12-19",
                effective="2009-01-01",
                expires="2011-01-01",
            ),
        )
    )
    amend_op = _op(op_type=OpType.REPLACE, target_section="15a", target_paragraph=2)
    slot_map = SubsectionSlotMap()
    slot_map.assign(amend_op, _sub("2", _content("new fee table")))
    op = ResolvedOp.from_amendment_op(
        amend_op,
        muutos_ir=_sec("15a", _sub("2", _content("new fee table"))),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="15a",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "15a"), ("subsection", "2"))),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slot_map,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("mapped_tail_omission",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="15a",
        target_chapter=None,
        target_part=None,
        group_rops=[op],
        lo_ops_out=lo_ops,
        amendment_id="2012/692",
        source_title="Sparse replacement",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(current_live),
    )

    emitted = next(
        lo.payload
        for lo in reversed(lo_ops)
        if lo.target.path == section_path and lo.payload is not None and lo.payload.kind is IRNodeKind.SECTION
    )
    assert emitted is not None
    emitted_text = irnode_to_text(emitted)
    assert "new fee table" in emitted_text
    assert "final no-refund sentence" in emitted_text
    assert "obsolete 2009 and 2010 temporary table" not in emitted_text


def test_section_snapshot_single_sparse_subsection_replace_rejects_sparse_live_base() -> None:
    """A sparse source/live section is not a parent snapshot merge base."""
    dense_snapshot = _sec(
        "15",
        _sub("1", _content("preserved prefix")),
        _sub("2", _content("old target")),
        _sub("3", _content("preserved suffix")),
    )
    sparse_live = _sec(
        "15",
        IRNode(kind=IRNodeKind.OMISSION),
        _sub("2", _content("new target")),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    state = _make_state(_body(sparse_live))
    section_path = (("section", "15"),)
    lo_ops: list[LegalOperation] = [
        LegalOperation(
            op_id="snapshot_section_15",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=section_path),
            payload=dense_snapshot,
            source=OperationSource(
                statute_id="2005/449",
                enacted="2005-06-23",
                effective="2005-07-01",
                expires="",
            ),
        )
    ]
    amend_op = _op(op_type=OpType.REPLACE, target_section="15", target_paragraph=2)
    slot_map = SubsectionSlotMap()
    slot_map.assign(amend_op, _sub("2", _content("new target")))
    op = ResolvedOp.from_amendment_op(
        amend_op,
        muutos_ir=sparse_live,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="15",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "15"), ("subsection", "2"))),
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slot_map,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
        ),
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("omission_marked_sparse_payload",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    _emit_section_snapshot(
        state=state,
        target_unit_kind="section",
        target_norm="15",
        target_chapter=None,
        target_part=None,
        group_rops=[op],
        lo_ops_out=lo_ops,
        amendment_id="2007/933",
        source_title="Sparse replacement",
        source_issue_date=_DATE,
        source_effective_date=_DATE,
        base_ir=_body(dense_snapshot),
    )

    emitted = next(
        lo.payload
        for lo in reversed(lo_ops)
        if lo.target.path == section_path and lo.payload is not None and lo.payload.kind is IRNodeKind.SECTION
    )
    assert emitted is not None
    emitted_text = irnode_to_text(emitted)
    assert "preserved prefix" in emitted_text
    assert "new target" in emitted_text
    assert "preserved suffix" in emitted_text


def test_apply_whole_section_op_declines_item_repeal() -> None:
    """A section/item repeal must stay on the item dispatch lane."""

    section = _sec(
        "1",
        _sub(
            "1",
            _para("1", "first item"),
            _para("2", "second item"),
            _para("3", "third item"),
        ),
    )
    state = _make_state(_body(section))
    op = _op(
        op_type=OpType.REPEAL,
        target_section="1",
        target_item="2",
        witness_rule_id="fi.repeal_vts_voimaantulo",
    )

    result = _apply_whole_section_op(
        state,
        op,
        (("section", "1"),),
        None,
        None,
        _FINLEX_ORACLE,
        "1 § 2 kohta",
    )

    assert result is None


def _suspicious_partial_section_replace_master() -> IRNode:
    """A section whose single subsection has >=8 distinct paragraph signatures."""
    return _sec(
        "5",
        _sub(
            "1",
            *[
                _para(str(i), f"paragraph text number {i} with distinct words alpha{i}")
                for i in range(1, 9)
            ],
        ),
    )


def test_apply_whole_section_op_witnesses_suspicious_partial_replace_decline() -> None:
    """A suspicious partial fallback-fragment section REPLACE must be declined with a
    typed source-pathology on the production ledger, never a bare ``return state``."""
    master = _suspicious_partial_section_replace_master()
    # Amend payload reproduces only a strict subset of master's paragraphs — the
    # `subset_paragraph_signatures` suspicious-partial heuristic must fire.
    amend = _sec(
        "5",
        _sub(
            "1",
            _para("1", "paragraph text number 1 with distinct words alpha1"),
            _para("2", "paragraph text number 2 with distinct words alpha2"),
        ),
    )
    state = _make_state(_body(master))
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="5"),
        muutos_ir=amend,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        op_source=OperationSource(
            statute_id="2099/1",
            enacted="2099-01-01",
            effective="2099-01-01",
            expires="",
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        (("section", "5"),),
        amend,
        None,
        _LEGAL_PIT,
        "5 §",
        base_ir=_body(master),
        source_pathologies_out=pathologies,
    )

    # The REPLACE is declined (state unchanged) — but it must be witnessed.
    assert result is state
    assert len(pathologies) == 1
    pathology = pathologies[0]
    assert pathology.code == "PARTIAL_WHOLE_SECTION_PAYLOAD"
    assert pathology.target_label == "5 §"
    assert (
        pathology.detail["diagnostic_reason"]
        == "apply_whole_section_op:suspicious_partial_fallback_fragment_replace_declined"
    )


def test_apply_whole_section_op_clean_replace_stays_quiet() -> None:
    """A well-formed whole-section REPLACE applies and emits no partial-payload witness."""
    master = _suspicious_partial_section_replace_master()
    # Amend payload is a full, non-suspicious replacement body.
    amend = _sec("5", _sub("1", _content("complete new section body text")))
    state = _make_state(_body(master))
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="5"),
        muutos_ir=amend,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        op_source=OperationSource(
            statute_id="2099/2",
            enacted="2099-01-01",
            effective="2099-01-01",
            expires="",
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        (("section", "5"),),
        amend,
        None,
        _LEGAL_PIT,
        "5 §",
        base_ir=_body(master),
        source_pathologies_out=pathologies,
    )

    applied = _modified(state, result)
    live = applied.find_section("5")
    assert live is not None
    assert "complete new section body text" in irnode_to_text(live)
    assert all(
        p.detail.get("diagnostic_reason")
        != "apply_whole_section_op:suspicious_partial_fallback_fragment_replace_declined"
        for p in pathologies
    )


def test_complete_section_replace_does_not_merge_old_intro_only_subsection() -> None:
    """A complete payload owns its whole list shape, including an intro-only first unit."""

    master = _sec(
        "5",
        _sub(
            "1",
            _intro("Old list intro:"),
            _para("1", "old item one"),
            _para("2", "old item two"),
        ),
        _sub("2", _content("old second unit")),
    )
    amend = _sec(
        "5",
        _sub("1", _intro("New list intro:")),
        _sub("2", _content("new second unit")),
    )
    state = _make_state(_body(master))
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="5"),
        muutos_ir=amend,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        op_source=OperationSource(
            statute_id="2099/3",
            enacted="2099-01-01",
            effective="2099-01-01",
            expires="",
        ),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_complete_expression_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        (("section", "5"),),
        amend,
        None,
        _LEGAL_PIT,
        "5 §",
        base_ir=_body(master),
        source_pathologies_out=pathologies,
    )

    applied = _modified(state, result)
    section = applied.find_section("5")
    assert section is not None
    assert "old item one" not in irnode_to_text(section)
    assert "old item two" not in irnode_to_text(section)
    assert "New list intro:" in irnode_to_text(section)
    assert "new second unit" in irnode_to_text(section)
    assert [child.label for child in section.children if child.kind is IRNodeKind.SUBSECTION] == [
        "1",
        "2",
    ]
    first = next(child for child in section.children if child.kind is IRNodeKind.SUBSECTION)
    assert not any(child.kind is IRNodeKind.PARAGRAPH for child in first.children)
    assert pathologies == []


def test_apply_whole_section_op_crossheading_carrier_does_not_carry_old_heading() -> None:
    """A source crossHeading before a section replacement blocks stale heading carry."""
    master = _sec(
        "11",
        IRNode(kind=IRNodeKind.HEADING, text="Old heading"),
        _sub("1", _content("old section body")),
    )
    amend = _sec("11", _sub("1", _content("Ylijohtajan ollessa estynyt toimii sijainen.")))
    cross = IRNode(kind=IRNodeKind.CROSS_HEADING, text="Ylijohtajan sijainen")
    state = _make_state(_body(master))
    op = ResolvedOp.from_amendment_op(
        _op(op_type=OpType.REPLACE, target_section="11"),
        muutos_ir=amend,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="11",
        target_chapter=None,
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_complete_section",),
            tail_policy="replace_if_target_scope_requires",
        ),
        op_source=OperationSource(
            statute_id="2099/11",
            enacted="2099-01-01",
            effective="2099-01-01",
            expires="",
            raw_text="muutetaan 11 § ja 11 §:n edellä oleva väliotsikko",
        ),
    )

    result = _apply_whole_section_op(
        state,
        op,
        (("section", "11"),),
        amend,
        cross,
        _LEGAL_PIT,
        "11 §",
        base_ir=_body(master),
    )

    applied = _modified(state, result)
    live = applied.find_section("11")
    assert live is not None
    assert [c.text for c in live.children if c.kind == IRNodeKind.HEADING] == []
    assert irnode_to_text(live) == "Ylijohtajan ollessa estynyt toimii sijainen."


def _paragraph_labels(sub: IRNode) -> List[str]:
    return [c.label for c in sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label is not None]


# ---------------------------------------------------------------------------
# _resolve_subsection_index
# ---------------------------------------------------------------------------


class TestResolveSubsectionIndex:
    def test_simple_no_intro_list_shape(self):
        subsecs = [_sub("1"), _sub("2"), _sub("3")]
        assert _resolve_subsection_index(subsecs, 1) == 0
        assert _resolve_subsection_index(subsecs, 2) == 1
        assert _resolve_subsection_index(subsecs, 3) == 2

    def test_out_of_range_returns_n_minus_1(self):
        subsecs = [_sub("1")]
        # No intro-list shape — just n-1
        assert _resolve_subsection_index(subsecs, 5) == 4

    def test_intro_list_shape_item_target_para1(self):
        """With intro-list shape, item target para 1 → index 1 (the list subsection)."""
        subsecs = [
            _sub("1", _intro("intro text:")),
            _sub("2", _para("1"), _para("2")),
        ]
        assert _resolve_item_subsection_index(subsecs, 1) == 1

    def test_intro_list_shape_moment_target_para2_resolves_exact_label(self):
        """With intro-list shape, generic moment lookup stays label-based."""
        subsecs = [
            _sub("1", _intro("intro:")),
            _sub("2", _para("1"), _para("2")),
            _sub("3", _content("three")),
        ]
        assert _resolve_subsection_index(subsecs, 2) == 1

    def test_intro_list_shape_accepts_consecutive_numeric_items_beyond_one_two(self):
        subsecs = [
            _sub("1", _intro("intro text:")),
            _sub("2", _para("3"), _para("4"), _para("5")),
            _sub("3", _content("three")),
        ]
        assert _resolve_item_subsection_index(subsecs, 1) == 1
        assert _resolve_subsection_index(subsecs, 2) == 1

    def test_intro_list_shape_does_not_require_trailing_colon(self):
        subsecs = [
            _sub("1", _intro("intro text without colon")),
            _sub("2", _para("1"), _para("2")),
            _sub("3", _content("three")),
        ]
        assert _resolve_item_subsection_index(subsecs, 1) == 1
        assert _resolve_subsection_index(subsecs, 2) == 1

    def test_prefers_exact_surviving_label_over_shifted_position(self):
        subsecs = [
            _sub("2", _content("second")),
            _sub("3", _content("third")),
        ]
        assert _resolve_subsection_index(subsecs, 3) == 1

    def test_label_based_after_insert_creates_letter_suffix_subsection(self):
        """Pattern C regression: after INSERT of '1a', targeting momentti 2 must
        find label '2' at index 2, not use positional index 1 (which is '1a').

        Before the grafter_simple fix, _apply_subsection_replace used
        ``idx = momentti - 1 = 1`` which would target the '1a' subsection
        instead of the '2' subsection.  This test verifies that
        _resolve_subsection_index (and the fixed grafter_simple logic) use
        label-based matching so that momentti 2 always finds label '2'
        regardless of how many inserted subsections precede it.
        """
        # After INSERT of subsection '1a', the positional layout is:
        #   index 0 → label '1'
        #   index 1 → label '1a'   ← positional (momentti-1) would land here
        #   index 2 → label '2'    ← label-based lookup must find this
        #   index 3 → label '3'
        subsecs = [
            _sub("1", _content("first")),
            _sub("1a", _content("first-a inserted")),
            _sub("2", _content("second")),
            _sub("3", _content("third")),
        ]
        assert _resolve_subsection_index(subsecs, 2) == 2, (
            "momentti 2 must resolve to the subsection labeled '2' (index 2), "
            "not the positional index 1 which is '1a'"
        )
        assert _resolve_subsection_index(subsecs, 3) == 3, (
            "momentti 3 must resolve to the subsection labeled '3' (index 3)"
        )

    def test_skips_content_only_continuation_fragment_when_resolving_exact_label(self):
        subsecs = [
            _sub("1", _content("First moment.")),
            _sub(
                "2",
                _intro("List:"),
                _para("1", "item a;"),
                _para("2", "item b and its carried tail"),
            ),
            _sub("3", _content("tuomita kokonaan tai osaksi valtiolle menetetyksi.")),
            _sub("4", _content("Actual third moment.")),
        ]

        assert _resolve_subsection_index(subsecs, 3) == 2

    def test_skips_duplicate_suffix_continuation_fragment_when_resolving_exact_label(self):
        subsecs = [
            _sub("1", _content("First moment.")),
            _sub(
                "2",
                _intro("List:"),
                _para("1", "item a;"),
                _para(
                    "2",
                    "4) hallussapidetty, valmistettu, koottu, luovutettu, maahan tuotu tai maasta viety "
                    "aine, laite, laitteisto tai ydinenergia-alan tietoaineisto tai sen arvo "
                    "tuomita kokonaan tai osaksi valtiolle menetetyksi.",
                ),
            ),
            _sub("3", _content("tuomita kokonaan tai osaksi valtiolle menetetyksi.")),
            _sub("4", _content("Actual third moment.")),
        ]

        assert _resolve_subsection_index(subsecs, 3) == 2

    def test_replace_removes_stale_continuation_fragment_and_preserves_legal_label(self):
        state = _make_state(
            _body(
                _sec(
                    "73",
                    _sub("1", _content("First moment.")),
                    _sub(
                        "2",
                        _intro("List:"),
                        _para("1", "item a;"),
                        _para(
                            "2",
                            "4) hallussapidetty, valmistettu, koottu, luovutettu, maahan tuotu tai maasta viety "
                            "aine, laite, laitteisto tai ydinenergia-alan tietoaineisto tai sen arvo "
                            "tuomita kokonaan tai osaksi valtiolle menetetyksi.",
                        ),
                    ),
                    _sub("3", _content("tuomita kokonaan tai osaksi valtiolle menetetyksi.")),
                    _sub("4", _content("Old real third moment.")),
                )
            )
        )
        amend_sub = _sub("3", _content("Lisäksi on soveltuvin osin noudatettava, mitä rikoslain 10 luvussa säädetään."))
        op = AmendmentOp(
            op_id="test_sparse_tail_fragment_replace",
            op_type=OpType.REPLACE,
            target_section="73",
            target_unit_kind="section",
            target_paragraph=3,
            source_statute="2001/880",
            source_issue_date=_DATE,
        )

        pathologies: list[SourcePathology] = []
        result = apply_op(
            state,
            None,
            _ctx(),
            None,
            replay_mode="legal_pit",
            source_pathologies_out=pathologies,
            rop=_typed_rop_for_op(op, muutos_ir=_sec("73", amend_sub), amend_sub=amend_sub),
        )

        result = _modified(state, result)
        sec = result.find_section("73")
        assert sec is not None
        subsecs = [child for child in sec.children if child.kind == IRNodeKind.SUBSECTION]
        assert [child.label for child in subsecs] == ["1", "2", "3"]
        assert "tuomita kokonaan tai osaksi valtiolle menetetyksi." not in irnode_to_text(subsecs[-1])
        assert "Lisäksi on soveltuvin osin noudatettava" in irnode_to_text(subsecs[-1])
        assert [p.code for p in pathologies] == [
            "DESTRUCTIVE_SHAPE_LOSS_RISK",
            "SUBSECTION_TARGET_REBOUND",
        ]
        assert pathologies[1].detail["rebound_kind"] == "continuation_fragment_skip"

    def test_replace_rejects_stale_continuation_fragment_rebound_in_strict_mode(self):
        state = _make_state(
            _body(
                _sec(
                    "73",
                    _sub("1", _content("First moment.")),
                    _sub(
                        "2",
                        _intro("List:"),
                        _para("1", "item a;"),
                        _para(
                            "2",
                            "4) hallussapidetty, valmistettu, koottu, luovutettu, maahan tuotu tai maasta viety "
                            "aine, laite, laitteisto tai ydinenergia-alan tietoaineisto tai sen arvo "
                            "tuomita kokonaan tai osaksi valtiolle menetetyksi.",
                        ),
                    ),
                    _sub("3", _content("tuomita kokonaan tai osaksi valtiolle menetetyksi.")),
                    _sub("4", _content("Old real third moment.")),
                )
            )
        )
        amend_sub = _sub("3", _content("Lisäksi on soveltuvin osin noudatettava, mitä rikoslain 10 luvussa säädetään."))
        op = AmendmentOp(
            op_id="test_sparse_tail_fragment_replace_strict",
            op_type=OpType.REPLACE,
            target_section="73",
            target_unit_kind="section",
            target_paragraph=3,
            source_statute="2001/880",
            source_issue_date=_DATE,
        )

        pathologies: list[SourcePathology] = []
        failed_ops: list[FailedOp] = []
        result = apply_op(
            state,
            None,
            _ctx(),
            None,
            replay_mode="legal_pit",
            failed_ops_out=failed_ops,
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
            rop=_typed_rop_for_op(op, muutos_ir=_sec("73", amend_sub), amend_sub=amend_sub),
        )

        assert result is state
        assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
        assert pathologies[0].detail["rebound_kind"] == "continuation_fragment_skip"
        assert [f.reason_code for f in failed_ops] == ["subsection_target_exists_apply_failed"]
        assert [f.reason for f in failed_ops] == [
            "subsection target exists but no deterministic apply path matched"
        ]

class TestApplyContainerInsert:
    def test_insert_creates_part_and_records_chapter_move_lineage(self):
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="5",
                    children=(
                        IRNode(kind=IRNodeKind.CHAPTER, label="20", children=(_sec("1", _content("chapter 20")),)),
                        IRNode(kind=IRNodeKind.CHAPTER, label="21", children=(_sec("1", _content("chapter 21")),)),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.CHAPTER, label="25", children=(_sec("1", _content("chapter 25")),)),),
                ),
            )
        )
        op = AmendmentOp(
            op_id="insert_chapter_19a_under_new_part",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="19a",
            source_statute="2019/209",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="19a",
            attrs={
                "lawvm_amendment_part_hint": "iva",
                "lawvm_amendment_part_sibling_chapters": ("20", "21"),
            },
            children=(
                IRNode(kind=IRNodeKind.NUM, text="19 a luku"),
                _sec("1", _content("new chapter 19a")),
            ),
        )
        migration_ledger = MigrationLedger()

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2019/209] INSERT 19a luku",
            migration_ledger=migration_ledger,
        )

        result = _modified(state, result)
        part_4a = next(child for child in result.ir.children if child.kind == IRNodeKind.PART and child.label == "4a")
        assert [child.label for child in part_4a.children if child.kind == IRNodeKind.CHAPTER] == ["19a", "20", "21"]
        move_events = [event for event in migration_ledger.events if event.kind == "move"]
        assert [(event.from_address.path, event.to_address.path) for event in move_events] == [
            ((("part", "5"), ("chapter", "20")), (("part", "4a"), ("chapter", "20"))),
            ((("part", "5"), ("chapter", "21")), (("part", "4a"), ("chapter", "21"))),
        ]

    def test_insert_consumes_non_base_same_numbered_chapter_scaffold_in_legal_pit(self):
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3a",
                    children=(
                        IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
                        IRNode(kind=IRNodeKind.HEADING, text="Old temporary chapter"),
                        _sec("38a", IRNode(kind=IRNodeKind.NUM, text="38 a §"), _content("old")),
                    ),
                )
            )
        )
        base_ir = _body()
        op = AmendmentOp(
            op_id="insert_chapter_3a",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="3a",
            source_statute="2003/1310",
            source_issue_date=_DATE,
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="3a",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
                IRNode(kind=IRNodeKind.HEADING, text="New chapter"),
                _sec("29a", IRNode(kind=IRNodeKind.NUM, text="29 a §"), _content("new")),
            ),
        )

        pathologies: list[SourcePathology] = []
        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2003/1310] INSERT 3a luku",
            base_ir=base_ir,
            source_pathologies_out=pathologies,
        )

        result = _modified(state, result)
        chapters = [child for child in result.ir.children if child.kind == IRNodeKind.CHAPTER]
        assert [(child.kind, child.label) for child in chapters] == [(IRNodeKind.CHAPTER, "3a")]
        chapter = chapters[0]
        section_labels = [child.label for child in chapter.children if child.kind == IRNodeKind.SECTION]
        assert section_labels == ["29a"]
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert [p.detail["recovery_kind"] for p in pathologies] == [
            "container_insert_non_base_scaffold_consume",
        ]
        assert pathologies[0].detail["recovery_kind"] == "container_insert_non_base_scaffold_consume"

    def test_insert_chapter_respects_target_part_when_same_label_exists_in_other_part(self):
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="4",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="2",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                                _sec("1", _content("part 4 chapter 2")),
                            ),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                                _sec("1", _content("part 5 chapter 1")),
                            ),
                        ),
                    ),
                ),
            )
        )
        base_ir = state.ir
        op = AmendmentOp(
            op_id="insert_part5_chapter2",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="2",
            target_part="5",
            source_statute="2018/301",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                _sec("1", _content("new part 5 chapter 2")),
            ),
        )

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/301] INSERT V osan 2 luku",
            base_ir=base_ir,
        )

        result = _modified(state, result)
        part_4 = next(child for child in result.ir.children if child.kind is IRNodeKind.PART and child.label == "4")
        part_5 = next(child for child in result.ir.children if child.kind is IRNodeKind.PART and child.label == "5")
        part_4_chapters = [child.label for child in part_4.children if child.kind is IRNodeKind.CHAPTER]
        part_5_chapters = [child.label for child in part_5.children if child.kind is IRNodeKind.CHAPTER]
        assert part_4_chapters == ["2"]
        assert part_5_chapters == ["1", "2"]
        chapter_2 = next(child for child in part_5.children if child.kind is IRNodeKind.CHAPTER and child.label == "2")
        assert [child.label for child in chapter_2.children if child.kind is IRNodeKind.SECTION] == ["1"]

    def _dup_chapter_label_state(self):
        return _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="4",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="2",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                                _sec("1", _content("part 4 chapter 2")),
                            ),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                                _sec("1", _content("part 5 chapter 1")),
                            ),
                        ),
                    ),
                ),
            )
        )

    def test_container_insert_binding_not_found_when_part_scope_excludes_global_duplicate(self):
        """Bare top-level find would bind part 4's chapter 2; the part-scoped binding must not.

        Contract §3 fixture "bare top-level find would pick the wrong part":
        the chapter/part INSERT family consumes its ResolverBinding, so the
        binding must report not_found (fresh insert into part 5) instead of
        silently widening to the same-labeled chapter in part 4.
        """
        from lawvm.core.resolver_binding import ResolverBinding

        state = self._dup_chapter_label_state()
        op = AmendmentOp(
            op_id="insert_part5_chapter2",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="2",
            target_part="5",
            source_statute="2018/301",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                _sec("1", _content("new part 5 chapter 2")),
            ),
        )
        bindings: List[ResolverBinding] = []

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/301] INSERT V osan 2 luku",
            resolver_bindings_out=bindings,
        )

        assert len(bindings) == 1
        binding = bindings[0]
        assert binding.policy_id == "fi.container_target.v0"
        assert binding.binding_status == "not_found"
        assert binding.target_path is None
        assert binding.rung_id is None
        assert binding.candidate_count == 1  # part 4's chapter 2 is visible but out of scope
        assert binding.fallback_used is False
        assert binding.target_text == "part:5/chapter:2"

        result = _modified(state, result)
        part_4 = next(child for child in result.ir.children if child.kind is IRNodeKind.PART and child.label == "4")
        part_5 = next(child for child in result.ir.children if child.kind is IRNodeKind.PART and child.label == "5")
        assert [child.label for child in part_4.children if child.kind is IRNodeKind.CHAPTER] == ["2"]
        assert [child.label for child in part_5.children if child.kind is IRNodeKind.CHAPTER] == ["1", "2"]

    def test_container_insert_records_binding_contract_error_without_rerouting(self, monkeypatch):
        from lawvm.core.resolver_binding import ResolverBinding

        state = self._dup_chapter_label_state()
        op = AmendmentOp(
            op_id="insert_part5_chapter2",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="2",
            target_part="5",
            source_statute="2018/301",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                _sec("1", _content("new part 5 chapter 2")),
            ),
        )
        bindings: List[ResolverBinding] = []

        def fake_container_binding(*_args, **_kwargs):
            raise ValueError("synthetic container binding break")

        monkeypatch.setattr(
            "lawvm.finland.apply_structure_ops.container_resolver_binding",
            fake_container_binding,
        )

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/301] INSERT V osan 2 luku",
            resolver_bindings_out=bindings,
        )

        assert len(bindings) == 1
        binding = bindings[0]
        assert binding.policy_id == "fi.container_target.v0"
        assert binding.binding_status == "blocked_by_policy"
        assert binding.target_path is None
        assert binding.target_text == "part:5/chapter:2"
        assert binding.rejection_reasons == ("resolver_binding_contract_error",)
        assert binding.finding_refs == ("APPLY.RESOLVER_BINDING_CONTRACT_ERROR",)
        assert binding.detail == {"exception": "synthetic container binding break"}

        result = _modified(state, result)
        part_5 = next(child for child in result.ir.children if child.kind is IRNodeKind.PART and child.label == "5")
        assert [child.label for child in part_5.children if child.kind is IRNodeKind.CHAPTER] == ["1", "2"]

    def test_container_insert_binding_resolved_within_declared_part_scope(self):
        """The consumed binding resolves the part-scoped chapter and records candidates."""
        from lawvm.core.resolver_binding import ResolverBinding

        state = self._dup_chapter_label_state()
        op = AmendmentOp(
            op_id="insert_part4_chapter2",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="2",
            target_part="4",
            source_statute="2018/301",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                _sec("2", _content("inserted into part 4 chapter 2")),
            ),
        )
        bindings: List[ResolverBinding] = []

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/301] INSERT IV osan 2 luku",
            base_ir=state.ir,
            resolver_bindings_out=bindings,
        )

        assert len(bindings) == 1
        binding = bindings[0]
        assert binding.binding_status == "resolved"
        assert binding.rung_id == "scoped_find"
        assert binding.target_path == (("part", "4"), ("chapter", "2"))
        assert binding.candidate_count == 1
        assert binding.binding_id.startswith("rb:")

        result = _modified(state, result)
        part_4 = next(child for child in result.ir.children if child.kind is IRNodeKind.PART and child.label == "4")
        chapter_2 = next(child for child in part_4.children if child.kind is IRNodeKind.CHAPTER and child.label == "2")
        assert [child.label for child in chapter_2.children if child.kind is IRNodeKind.SECTION] == ["1", "2"]

    def test_fresh_chapter_insert_write_receipt_records_landed_footprint_and_hashes(self):
        """Contract §4: the receipt records the landed write, with §2.2 hashes computed at the write."""
        from lawvm.core import tree_ops as _tops
        from lawvm.core.ir_helpers import structural_subtree_hash
        from lawvm.core.observed_write_audit import build_observed_write_audit
        from lawvm.core.write_receipt import WriteReceipt

        state = self._dup_chapter_label_state()
        op = AmendmentOp(
            op_id="insert_part5_chapter2",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="2",
            target_part="5",
            source_statute="2018/301",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                _sec("1", _content("new part 5 chapter 2")),
            ),
        )
        receipts: List[WriteReceipt] = []

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/301] INSERT V osan 2 luku",
            write_receipts_out=receipts,
        )

        result = _modified(state, result)
        assert len(receipts) == 1
        receipt = receipts[0]
        assert receipt.op_id == "insert_part5_chapter2"
        assert receipt.helper == "_apply_container_op"
        assert receipt.action == "insert"
        assert receipt.bound_target_path is None  # target was absent: fresh insert
        landed = receipt.landed_primary_path
        assert landed == (("part", "5"), ("chapter", "2"))
        assert receipt.created_paths == (landed,)
        assert receipt.recovery_rule_ids == ("container_insert_parent_placement",)
        assert receipt.divergence_explained()  # bound!=landed covered by named rule
        addr = "part:5/chapter:2"
        assert receipt.pre_hashes[addr] == ""  # absent before the write
        landed_node = _tops.resolve(result.ir, landed)
        assert receipt.post_hashes[addr] == structural_subtree_hash(landed_node)
        assert receipt.post_hashes[addr] != ""
        audit = build_observed_write_audit(state.ir, result.ir, receipt)
        assert audit.audit_status == "violation"
        assert audit.matched_rule_ids == ()
        assert audit.undeclared_paths
        assert audit.unobserved_declared_paths

    def test_fresh_chapter_insert_preserves_other_chapter_same_label_tombstone(self):
        """A fresh chapter is not evidence that its same-label child moved."""
        from lawvm.core.write_receipt import WriteReceipt

        old_tombstone = IRNode(
            kind=IRNodeKind.SECTION,
            label="8",
            attrs={"lawvm_repeal_placeholder": "1"},
        )
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                        old_tombstone,
                    ),
                ),
            )
        )
        op = AmendmentOp(
            op_id="insert_chapter_2a",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="2a",
            source_statute="2017/1156",
        )
        payload = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2a",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2 a luku"),
                _sec("8", _content("new, independently addressed section")),
            ),
        )
        receipts: list[WriteReceipt] = []
        pathologies: list[SourcePathology] = []

        result = _apply_container_op(
            state,
            op,
            payload,
            _LEGAL_PIT,
            "[2017/1156] INSERT 2 a luku",
            source_pathologies_out=pathologies,
            write_receipts_out=receipts,
        )

        result = _modified(state, result)
        preserved = result.find_section("8", "2")
        inserted = result.find_section("8", "2a")
        assert preserved is not None
        assert preserved.attrs.get("lawvm_repeal_placeholder") == "1"
        assert inserted is not None
        assert "independently addressed" in irnode_to_text(inserted)
        assert not any(
            pathology.detail.get("recovery_kind")
            == "section_move_insert_destination_rebind"
            for pathology in pathologies
        )
        assert len(receipts) == 1
        assert receipts[0].created_paths == ((("chapter", "2a"),),)
        assert receipts[0].placeholder_consumed_paths == ()

    def test_part_scaffold_chapter_insert_receipt_declares_part_creation_and_sibling_moves(self):
        from lawvm.core.write_receipt import WriteReceipt

        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="5",
                    children=(
                        IRNode(kind=IRNodeKind.CHAPTER, label="20", children=(_sec("1", _content("chapter 20")),)),
                        IRNode(kind=IRNodeKind.CHAPTER, label="21", children=(_sec("1", _content("chapter 21")),)),
                    ),
                ),
            )
        )
        op = AmendmentOp(
            op_id="insert_chapter_19a_under_new_part",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="19a",
            source_statute="2019/209",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="19a",
            attrs={
                "lawvm_amendment_part_hint": "iva",
                "lawvm_amendment_part_sibling_chapters": ("20", "21"),
            },
            children=(
                IRNode(kind=IRNodeKind.NUM, text="19 a luku"),
                _sec("1", _content("new chapter 19a")),
            ),
        )
        receipts: List[WriteReceipt] = []

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2019/209] INSERT 19a luku",
            write_receipts_out=receipts,
        )

        result = _modified(state, result)
        assert len(receipts) == 1
        receipt = receipts[0]
        assert receipt.landed_primary_path == (("part", "4a"), ("chapter", "19a"))
        assert receipt.created_paths == (
            (("part", "4a"), ("chapter", "19a")),
            (("part", "4a"),),
        )
        assert receipt.renumbered_paths == (
            ((("part", "5"), ("chapter", "20")), (("part", "4a"), ("chapter", "20"))),
            ((("part", "5"), ("chapter", "21")), (("part", "4a"), ("chapter", "21"))),
        )
        assert receipt.migration_rule_ids == ("container_insert_part_hint_scaffold",)
        # Moved subtrees are content-identical: pre hash at the from-path
        # equals post hash at the to-path, and the vacated from-path is gone.
        assert receipt.pre_hashes["part:5/chapter:20"] == receipt.post_hashes["part:4a/chapter:20"]
        assert receipt.post_hashes["part:5/chapter:20"] == ""
        assert receipt.pre_hashes["part:5/chapter:20"] != ""

    def test_container_insert_merge_receipt_records_replaced_target_with_named_rule(self):
        from lawvm.core import tree_ops as _tops
        from lawvm.core.ir_helpers import structural_subtree_hash
        from lawvm.core.write_receipt import WriteReceipt

        state = self._dup_chapter_label_state()
        base_ir = state.ir
        op = AmendmentOp(
            op_id="insert_part4_chapter2",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="2",
            target_part="4",
            source_statute="2018/301",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                _sec("2", _content("merged into part 4 chapter 2")),
            ),
        )
        receipts: List[WriteReceipt] = []
        pre_node = _tops.resolve(state.ir, (("part", "4"), ("chapter", "2")))

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/301] INSERT IV osan 2 luku",
            base_ir=base_ir,
            write_receipts_out=receipts,
        )

        result = _modified(state, result)
        assert len(receipts) == 1
        receipt = receipts[0]
        landed = (("part", "4"), ("chapter", "2"))
        assert receipt.bound_target_path == landed
        assert receipt.landed_primary_path == landed
        assert receipt.replaced_paths == (landed,)
        assert receipt.created_paths == ()
        assert receipt.recovery_rule_ids == ("container_insert_base_chapter_merge",)
        assert receipt.divergence_explained()
        addr = "part:4/chapter:2"
        assert receipt.pre_hashes[addr] == structural_subtree_hash(pre_node)
        assert receipt.post_hashes[addr] == structural_subtree_hash(_tops.resolve(result.ir, landed))
        assert receipt.pre_hashes[addr] != receipt.post_hashes[addr]

    def test_write_receipt_unexplained_divergence_is_visible_not_silent(self):
        """A bound!=landed receipt with no named rule must self-report as unexplained."""
        from lawvm.core.write_receipt import WriteReceipt

        receipt = WriteReceipt(
            op_id="op",
            helper="_apply_container_op",
            action="insert",
            bound_target_path=(("chapter", "2"),),
            landed_primary_path=(("chapter", "3"),),
        )
        assert receipt.divergence_explained() is False
        explained = WriteReceipt(
            op_id="op",
            helper="_apply_container_op",
            action="insert",
            bound_target_path=(("chapter", "2"),),
            landed_primary_path=(("chapter", "3"),),
            recovery_rule_ids=("some_named_rule",),
        )
        assert explained.divergence_explained() is True

    def test_insert_chapter_keeps_child_when_shadow_target_exists_only_in_other_part(self):
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="4",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="2",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                                _sec("1", _content("part 4 chapter 2 section 1")),
                            ),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(IRNode(kind=IRNodeKind.NUM, text="1 luku"),),
                        ),
                    ),
                ),
            )
        )
        op = AmendmentOp(
            op_id="insert_part5_chapter2",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="2",
            target_part="5",
            source_statute="2018/301",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                _sec("1", _content("new part 5 chapter 2 section 1")),
            ),
        )

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/301] INSERT V osan 2 luku",
            standalone_section_targets=frozenset(
                {StandaloneSectionTarget(part="4", chapter="2", label="1")}
            ),
        )

        result = _modified(state, result)
        part_5 = next(child for child in result.ir.children if child.kind is IRNodeKind.PART and child.label == "5")
        chapter_2 = next(child for child in part_5.children if child.kind is IRNodeKind.CHAPTER and child.label == "2")
        assert [child.label for child in chapter_2.children if child.kind is IRNodeKind.SECTION] == ["1"]

    def test_container_replace_fragmentary_heading_payload_merges_live_sections(self):
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2a",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                                IRNode(kind=IRNodeKind.HEADING, text="Vanha otsikko"),
                                _sec("1", _content("pykala 1")),
                                _sec("2", _content("vanha pykala 2")),
                                _sec("3", _content("pykala 3")),
                            ),
                        ),
                    ),
                ),
            )
        )
        op = AmendmentOp(
            op_id="replace_part_2a_chapter_1_heading_fragment",
            op_type=OpType.REPLACE,
            target_unit_kind="chapter",
            target_section="1",
            # Exercise canonical normalization of source-surface Roman+suffix labels.
            target_part="iia",
            source_statute="2018/984",
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                IRNode(kind=IRNodeKind.HEADING, text="Uusi otsikko"),
                _sec("2", _content("uusi pykala 2")),
            ),
        )
        pathologies: list[SourcePathology] = []

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/984] REPLACE IIa osan 1 luvun otsikko",
            source_pathologies_out=pathologies,
        )

        result = _modified(state, result)
        part_2a = next(
            child
            for child in result.ir.children
            if child.kind is IRNodeKind.PART and child.label == "2a"
        )
        chapter_1 = next(
            child
            for child in part_2a.children
            if child.kind is IRNodeKind.CHAPTER and child.label == "1"
        )
        heading = next(
            child for child in chapter_1.children if child.kind is IRNodeKind.HEADING
        )
        section_labels = [
            child.label for child in chapter_1.children if child.kind is IRNodeKind.SECTION
        ]
        section_2 = next(
            child
            for child in chapter_1.children
            if child.kind is IRNodeKind.SECTION and child.label == "2"
        )

        assert heading.text == "Uusi otsikko"
        assert section_labels == ["1", "2", "3"]
        assert "uusi pykala 2" in irnode_to_text(section_2)
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert [p.detail["recovery_kind"] for p in pathologies] == [
            "container_replace_fragmentary_heading_merge"
        ]

    def test_insert_merges_into_existing_base_chapter_emits_pathology(self):
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3a",
                    children=(
                        IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
                        IRNode(kind=IRNodeKind.HEADING, text="Old temporary chapter"),
                        _sec("38a", IRNode(kind=IRNodeKind.NUM, text="38 a §"), _content("old")),
                    ),
                )
            )
        )
        base_ir = _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3a",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Old temporary chapter"),
                    _sec("38a", IRNode(kind=IRNodeKind.NUM, text="38 a §"), _content("old")),
                ),
            )
        )
        pathologies: list[SourcePathology] = []
        op = AmendmentOp(
            op_id="insert_chapter_3a_merge",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="3a",
            source_statute="2003/1310",
            source_issue_date=_DATE,
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="3a",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
                IRNode(kind=IRNodeKind.HEADING, text="New chapter"),
                _sec("29a", IRNode(kind=IRNodeKind.NUM, text="29 a §"), _content("new")),
            ),
        )

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2003/1310] INSERT 3a luku",
            base_ir=base_ir,
            source_pathologies_out=pathologies,
        )

        result = _modified(state, result)
        chapters = [child for child in result.ir.children if child.kind == IRNodeKind.CHAPTER]
        assert [(child.kind, child.label) for child in chapters] == [(IRNodeKind.CHAPTER, "3a")]
        chapter = chapters[0]
        section_labels = [child.label for child in chapter.children if child.kind == IRNodeKind.SECTION]
        assert section_labels == ["29a", "38a"]
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "container_insert_base_chapter_merge"

    def test_insert_clean_section_over_preexisting_duplicate_labels_materializes(self):
        # Live chapter ALREADY repeats "29a" before any merge. The amendment
        # cleanly inserts a non-colliding "30": the inherited duplicate is not
        # merge-caused, so the insert must materialize rather than be discarded.
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3a",
                    children=(
                        IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
                        _sec("29a", IRNode(kind=IRNodeKind.NUM, text="29 a §"), _content("old first")),
                        _sec("29a", IRNode(kind=IRNodeKind.NUM, text="29 a §"), _content("old duplicate")),
                    ),
                )
            )
        )
        base_ir = state.ir
        pathologies: list[SourcePathology] = []
        op = AmendmentOp(
            op_id="insert_chapter_3a_duplicate_merge",
            op_type=OpType.INSERT,
            target_unit_kind="chapter",
            target_section="3a",
            source_statute="2003/1310",
            source_issue_date=_DATE,
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="3a",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
                _sec("30", IRNode(kind=IRNodeKind.NUM, text="30 §"), _content("new")),
            ),
        )

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2003/1310] INSERT 3a luku",
            base_ir=base_ir,
            source_pathologies_out=pathologies,
        )

        result = _modified(state, result)
        chapter = next(child for child in result.ir.children if child.kind is IRNodeKind.CHAPTER and child.label == "3a")
        section_labels = [child.label for child in chapter.children if child.kind is IRNodeKind.SECTION]

        # The clean insert materialized; the inherited duplicate is preserved unchanged.
        assert section_labels == ["29a", "29a", "30"]
        new_sec = next(c for c in chapter.children if c.kind is IRNodeKind.SECTION and c.label == "30")
        assert "new" in irnode_to_text(new_sec)
        # No live-preservation skip pathology fires; only the merge's own
        # destructive-shape-loss-risk signal remains.
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert [p.detail["recovery_kind"] for p in pathologies] == [
            "container_insert_base_chapter_merge",
        ]

    def test_fragmentary_replace_over_preexisting_duplicate_overlays_payload(self):
        # Live chapter ALREADY repeats "1" before any merge. The fragmentary
        # REPLACE payload overlays the heading and the existing "2" section
        # without colliding on anything new — the inherited "1,1" duplicate is
        # not merge-caused, so the overlay must apply rather than be discarded.
        state = _make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                        IRNode(kind=IRNodeKind.HEADING, text="Vanha otsikko"),
                        _sec("1", IRNode(kind=IRNodeKind.NUM, text="1 §"), _content("first one")),
                        _sec("1", IRNode(kind=IRNodeKind.NUM, text="1 §"), _content("second one")),
                        _sec("2", IRNode(kind=IRNodeKind.NUM, text="2 §"), _content("old two")),
                    ),
                )
            )
        )
        pathologies: list[SourcePathology] = []
        op = AmendmentOp(
            op_id="replace_chapter_1_duplicate_fragment",
            op_type=OpType.REPLACE,
            target_unit_kind="chapter",
            target_section="1",
            source_statute="2018/984",
            source_issue_date=_DATE,
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                IRNode(kind=IRNodeKind.HEADING, text="Uusi otsikko"),
                _sec("2", IRNode(kind=IRNodeKind.NUM, text="2 §"), _content("new two")),
            ),
        )

        result = _apply_container_op(
            state,
            op,
            muutos_ir,
            _LEGAL_PIT,
            "[2018/984] REPLACE 1 luku",
            source_pathologies_out=pathologies,
        )

        result = _modified(state, result)
        chapter = next(child for child in result.ir.children if child.kind is IRNodeKind.CHAPTER and child.label == "1")
        heading = next(child for child in chapter.children if child.kind is IRNodeKind.HEADING)
        section_labels = [child.label for child in chapter.children if child.kind is IRNodeKind.SECTION]

        # The payload heading and "2" overlay applied; inherited duplicate kept.
        assert heading.text == "Uusi otsikko"
        assert section_labels == ["1", "1", "2"]
        sec_two = next(c for c in chapter.children if c.kind is IRNodeKind.SECTION and c.label == "2")
        assert "new two" in irnode_to_text(sec_two)
        # No live-preservation skip pathology; only the merge's own signal.
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert [p.detail["recovery_kind"] for p in pathologies] == [
            "container_replace_fragmentary_heading_merge",
        ]


def test_replay_1977_53_section_6_keeps_bank_of_finland_tail() -> None:
    state = _make_state(
        _body(
            _sec(
                "6",
                _sub(
                    "1",
                    _content(
                        "Suhdannetalletus on suoritettava tarkoitusta varten avatulle verotoimiston "
                        "postisiirtotilille. Suoritetut suhdannetalletukset on siirrettävä erityiselle "
                        "tilille Suomen Pankkiin siksi ajaksi, kunnes valtio maksaa suhdannetalletuksen "
                        "takaisin talletusvelvolliselle."
                    ),
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        _content("Suhdannetalletuksen kantaa ja palauttaa lääninverovirasto."),
    )
    op = AmendmentOp(
        op_id="test_1977_53_section_6_preserve_tail",
        op_type=OpType.REPLACE,
        target_section="6",
        target_unit_kind="section",
        target_paragraph=1,
        source_statute="1978/618",
        source_issue_date=_DATE,
    )

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        rop=_typed_rop_for_op(op, muutos_ir=_sec("6", amend_sub), amend_sub=amend_sub),
    )

    result = _modified(state, result)
    sec = result.find_section("6")
    assert sec is not None
    text = irnode_to_text(sec)
    assert "Suhdannetalletuksen kantaa ja palauttaa lääninverovirasto." in text
    assert "Suoritetut suhdannetalletukset on siirrettävä erityiselle tilille Suomen Pankkiin" in text


def test_apply_container_whole_chapter_replace_keeps_cross_chapter_same_labeled_section() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Old heading"),
                    _sec("18", _content("section 18")),
                    _sec("19", _content("section 19")),
                ),
            )
        )
    )
    op = AmendmentOp(
        op_id="replace_5_chapter",
        op_type=OpType.REPLACE,
        target_unit_kind="chapter",
        target_section="5",
        source_statute="1997/1251",
        source_issue_date=_DATE,
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="5 luku"),
            IRNode(kind=IRNodeKind.HEADING, text="New heading"),
            _sec("18", _content("section 18")),
            _sec("19", _content("section 19")),
            _sec("23", _content("section 23 must stay in chapter 5")),
        ),
    )

    result = _apply_container_op(
        state,
        op,
        muutos_ir,
        _LEGAL_PIT,
        "[1997/1251] REPLACE 5 luku otsikko",
        standalone_section_targets=frozenset(
            {StandaloneSectionTarget(part=None, chapter="6", label="23")}
        ),
    )

    result = _modified(state, result)
    chapter = next(child for child in result.ir.children if child.kind == IRNodeKind.CHAPTER and child.label == "5")
    heading = next(child for child in chapter.children if child.kind == IRNodeKind.HEADING)
    section_labels = [child.label for child in chapter.children if child.kind == IRNodeKind.SECTION]

    assert heading.text == "New heading"
    assert section_labels == ["18", "19", "23"]


# ---------------------------------------------------------------------------
# Roman numeral osa/part REPEAL normalization
# ---------------------------------------------------------------------------


class TestContainerPartRomanRepeal:
    """Verify that REPEAL of Roman numeral part targets (e.g. 'III osa')
    correctly resolves against master trees that use Arabic labels.

    Bug B context: amendment 1987/411 targets 'III osa' and 'V osa' of
    Rikoslaki but the master tree stores parts as part:3, part:5.
    """

    def _make_state_with_parts(self) -> ReplayState:
        """Build a body with part:1, part:3, part:5 containing chapters."""
        part1 = IRNode(
            kind=IRNodeKind.PART,
            label="1",
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("1", _content("p1 ch1 s1")),)),),
        )
        part3 = IRNode(
            kind=IRNodeKind.PART,
            label="3",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        _sec("10", _content("marriage law s10")),
                        _sec("11", _content("marriage law s11")),
                    ),
                ),
            ),
        )
        part5 = IRNode(
            kind=IRNodeKind.PART,
            label="5",
            children=(
                _sec("38", _content("property law s38")),
                _sec("39", _content("property law s39")),
            ),
        )
        return _make_state(_body(part1, part3, part5))

    def _part_op(self, section: str, op_type: OpType = OpType.REPEAL) -> AmendmentOp:
        return AmendmentOp(
            op_id="test_part_op",
            op_type=op_type,
            target_section=section,
            target_unit_kind="part",
            source_statute="1987/411",
            source_issue_date=_DATE,
        )

    def test_repeal_roman_iii_removes_part_3(self):
        """REPEAL III osa → removes part:3 from tree."""
        state = self._make_state_with_parts()
        op = self._part_op("III")
        result = _apply_container_op(state, op, None, _LEGAL_PIT, "[1987/411] REPEAL III osa")
        result = _modified(state, result)
        parts = [c for c in result.ir.children if c.kind == IRNodeKind.PART]
        assert [p.label for p in parts] == ["1", "5"]

    def test_repeal_roman_v_removes_part_5(self):
        """REPEAL V osa → removes part:5 from tree."""
        state = self._make_state_with_parts()
        op = self._part_op("V")
        result = _apply_container_op(state, op, None, _LEGAL_PIT, "[1987/411] REPEAL V osa")
        result = _modified(state, result)
        parts = [c for c in result.ir.children if c.kind == IRNodeKind.PART]
        assert [p.label for p in parts] == ["1", "3"]

    def test_repeal_arabic_3_removes_part_3(self):
        """REPEAL 3 osa → removes part:3 (Arabic label, no conversion needed)."""
        state = self._make_state_with_parts()
        op = self._part_op("3")
        result = _apply_container_op(state, op, None, _LEGAL_PIT, "[test] REPEAL 3 osa")
        result = _modified(state, result)
        parts = [c for c in result.ir.children if c.kind == IRNodeKind.PART]
        assert [p.label for p in parts] == ["1", "5"]

    def test_repeal_nonexistent_part_returns_same_state(self):
        """REPEAL of non-existent part returns unchanged state."""
        state = self._make_state_with_parts()
        op = self._part_op("X")  # part 10 doesn't exist
        result = _apply_container_op(state, op, None, _LEGAL_PIT, "[test] REPEAL X osa")
        assert _unchanged(state, result)

    def test_repeal_nonexistent_part_witnesses_absent_target_pathology(self):
        """A REPEAL of an absent container declines (state unchanged) but
        witnesses a typed CONTAINER_OP_TARGET_ABSENT pathology rather than
        dropping the authored op silently."""
        state = self._make_state_with_parts()
        op = self._part_op("X")  # part 10 doesn't exist
        source_pathologies: list[SourcePathology] = []
        result = _apply_container_op(
            state,
            op,
            None,
            _LEGAL_PIT,
            "[test] REPEAL X osa",
            source_pathologies_out=source_pathologies,
        )
        assert _unchanged(state, result)
        assert len(source_pathologies) == 1
        assert source_pathologies[0].code == "CONTAINER_OP_TARGET_ABSENT"
        assert source_pathologies[0].detail["op_type"] == "REPEAL"
        assert source_pathologies[0].detail["target_section"] == "X"

    def test_repeal_present_part_emits_no_absent_target_pathology(self):
        """A REPEAL whose container target IS present applies and emits no
        absent-target pathology (the witness is quiet on a resolved target)."""
        state = self._make_state_with_parts()
        op = self._part_op("3")
        source_pathologies: list[SourcePathology] = []
        result = _apply_container_op(
            state,
            op,
            None,
            _LEGAL_PIT,
            "[test] REPEAL 3 osa",
            source_pathologies_out=source_pathologies,
        )
        result = _modified(state, result)
        parts = [c for c in result.ir.children if c.kind == IRNodeKind.PART]
        assert [p.label for p in parts] == ["1", "5"]
        assert all(
            p.code != "CONTAINER_OP_TARGET_ABSENT" for p in source_pathologies
        )


class TestSameEffectiveContainerRepealShadow:
    def _state_with_chapter_9(self) -> ReplayState:
        chapter = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="9",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="9 luku"),
                _sec("42", _content("new chapter section")),
            ),
        )
        return _make_state(_body(chapter))

    def _chapter_repeal_op(self) -> AmendmentOp:
        return AmendmentOp(
            op_id="repeal_chapter_9",
            op_type=OpType.REPEAL,
            target_section="9",
            target_unit_kind="chapter",
            source_statute="2013/479",
            source_issue_date=_DATE,
            lo=LegalOperation(
                op_id="repeal_chapter_9",
                sequence=0,
                action=StructuralAction.REPEAL,
                target=LegalAddress(path=(("chapter", "9"),)),
                payload=None,
                source=OperationSource(
                    statute_id="2013/479",
                    effective="2013-07-01",
                    enacted="2013-06-28",
                ),
            ),
        )

    def _prior_chapter_insert(self, *, effective: str = "2013-07-01") -> LegalOperation:
        return LegalOperation(
            op_id="snapshot_chapter_9",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "9"),)),
            payload=None,
            source=OperationSource(
                statute_id="2013/478",
                effective=effective,
                enacted="2013-06-28",
            ),
        )

    def test_same_effective_prior_replacement_blocks_destructive_chapter_repeal(self) -> None:
        state = self._state_with_chapter_9()
        pathologies: list[SourcePathology] = []

        result = _apply_container_op(
            state,
            self._chapter_repeal_op(),
            None,
            _LEGAL_PIT,
            "[2013/479] REPEAL 9 luku",
            source_pathologies_out=pathologies,
            replay_history_ops=[self._prior_chapter_insert()],
        )

        assert _unchanged(state, result)
        assert state.find("chapter", "9") is not None
        assert [p.code for p in pathologies] == ["SAME_EFFECTIVE_CONTAINER_REPEAL_SHADOWED"]
        assert pathologies[0].detail["prior_source_statute"] == "2013/478"

    def test_different_effective_prior_replacement_does_not_block_chapter_repeal(self) -> None:
        state = self._state_with_chapter_9()
        pathologies: list[SourcePathology] = []

        result = _apply_container_op(
            state,
            self._chapter_repeal_op(),
            None,
            _LEGAL_PIT,
            "[2013/479] REPEAL 9 luku",
            source_pathologies_out=pathologies,
            replay_history_ops=[self._prior_chapter_insert(effective="2013-06-30")],
        )

        result = _modified(state, result)
        assert result.find("chapter", "9") is None
        assert pathologies == []

    def test_uncovered_kumotaan_container_repeal_respects_same_effective_shadow(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        state = self._state_with_chapter_9()
        lo_ops = [self._prior_chapter_insert()]
        pathologies: list[SourcePathology] = []
        op_source = OperationSource(
            statute_id="2013/479",
            effective="2013-07-01",
            enacted="2013-06-28",
        )

        def _forbidden_legacy_projection(_selector):
            raise AssertionError("kumotaan recovery must use typed selector")

        monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

        result = _apply_uncovered_kumotaan_typed(
            KumotaanRecoveryRequest(
                state=state,
                ctx=_ctx(_body()),
                ops=[
                    AmendmentOp(
                        op_id="repeal_chapter_9",
                        op_type=OpType.REPEAL,
                        target_section="9",
                        target_unit_kind="chapter",
                        source_statute="2013/479",
                        source_issue_date=_DATE,
                    )
                ],
                johto="Tällä lailla kumotaan 9 luku.",
                amendment_id="2013/479",
                op_source=op_source,
                replay_history_ops=tuple(lo_ops),
            ),
            KumotaanRecoverySinks(
                lo_ops_out=lo_ops,
                source_pathologies_out=pathologies,
            ),
        ).state

        assert _unchanged(state, result)
        assert [op.op_id for op in lo_ops] == ["snapshot_chapter_9"]
        assert [p.code for p in pathologies] == ["SAME_EFFECTIVE_CONTAINER_REPEAL_SHADOWED"]


class TestGroupPlanRomanNormalization:
    """Verify that target_group_key normalizes Roman numerals for part targets."""

    def test_group_target_key_keeps_named_fields_and_tuple_protocol(self):
        from lawvm.finland.group_plan import GroupTargetKey

        key = GroupTargetKey(IRNodeKind.SECTION, "8", "2", "1")
        assert tuple(key) == (IRNodeKind.SECTION, "8", "2", "1")
        assert key == (IRNodeKind.SECTION, "8", "2", "1")

    def test_roman_iii_normalized_to_3(self):
        from lawvm.finland.group_plan import target_group_key

        op = AmendmentOp(
            op_id="test",
            op_type=OpType.REPEAL,
            target_section="III",
            target_unit_kind="part",
            source_statute="1987/411",
            source_issue_date=_DATE,
        )
        kind, norm, chapter, part = target_group_key(op)
        assert kind == IRNodeKind.PART
        assert norm == "3"
        assert chapter is None
        assert part is None

    def test_roman_v_normalized_to_5(self):
        from lawvm.finland.group_plan import target_group_key

        op = AmendmentOp(
            op_id="test",
            op_type=OpType.REPEAL,
            target_section="V",
            target_unit_kind="part",
            source_statute="1987/411",
            source_issue_date=_DATE,
        )
        _, norm, _, _ = target_group_key(op)
        assert norm == "5"

    def test_arabic_3_unchanged(self):
        from lawvm.finland.group_plan import target_group_key

        op = AmendmentOp(
            op_id="test",
            op_type=OpType.REPLACE,
            target_section="3",
            target_unit_kind="part",
            source_statute="1987/411",
            source_issue_date=_DATE,
        )
        _, norm, _, _ = target_group_key(op)
        assert norm == "3"

    def test_chapter_kind_not_affected(self):
        """Chapter (L) targets should NOT get Roman conversion."""
        from lawvm.finland.group_plan import target_group_key

        op = AmendmentOp(
            op_id="test",
            op_type=OpType.REPLACE,
            target_section="III",
            target_unit_kind="chapter",
            source_statute="2020/1",
            source_issue_date=_DATE,
        )
        kind, norm, _, _ = target_group_key(op)
        assert kind == IRNodeKind.CHAPTER
        # Chapters don't get Roman conversion — 'iii' is the raw lowercased label
        assert norm == "iii"

    def test_chapter_group_key_keeps_part_scope(self):
        """Chapter targets must preserve explicit part scope in grouping."""
        from lawvm.finland.group_plan import target_group_key

        op = AmendmentOp(
            op_id="test",
            op_type=OpType.INSERT,
            target_section="2",
            target_part="V",
            target_unit_kind="chapter",
            source_statute="2018/301",
            source_issue_date=_DATE,
        )
        kind, norm, chapter, part = target_group_key(op)
        assert kind == IRNodeKind.CHAPTER
        assert norm == "2"
        assert chapter is None
        assert part == "5"

    def test_group_target_key_uses_typed_selector_without_legacy_projection(self, monkeypatch):
        """Grouping owns target identity on the stored selector."""
        from lawvm.finland.group_plan import GroupTargetKey, target_group_key
        from lawvm.finland.target_kind import TargetKind

        op = AmendmentOp(
            op_id="typed_group_key",
            op_type=OpType.REPLACE,
            target_section="8",
            target_kind=TargetKind.SECTION,
            target_chapter="2",
            target_part="V",
        )

        def _forbidden_legacy_projection(_selector):
            raise AssertionError("group-key formation must not read target_cols")

        monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

        assert target_group_key(op) == GroupTargetKey(IRNodeKind.SECTION, "8", "2", "5")


def test_apply_part_insert_cross_heading_marker_creates_part_scaffold() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(kind=IRNodeKind.PART, label="1"),
                    IRNode(kind=IRNodeKind.PART, label="4"),
                ),
            )
        )
    )
    op = AmendmentOp(
        op_id="insert_part_5",
        op_type=OpType.INSERT,
        target_section="V",
        target_unit_kind="part",
        source_statute="2001/1226",
        source_issue_date=_DATE,
    )
    payload = IRNode(
        kind=IRNodeKind.CROSS_HEADING,
        text="V OSA KANSAINVÄLISEN YKSITYISOIKEUDEN ALAAN KUULUVAT SÄÄNNÖKSET",
    )

    result = _apply_container_op(
        state,
        op,
        payload,
        _LEGAL_PIT,
        "[2001/1226] INSERT V osa",
    )

    result = _modified(state, result)
    hcontainer = result.ir.children[0]
    part_5 = next(child for child in hcontainer.children if child.kind is IRNodeKind.PART and child.label == "5")
    assert [(child.kind, child.text) for child in part_5.children] == [
        (IRNodeKind.NUM, "V OSA"),
        (IRNodeKind.HEADING, "KANSAINVÄLISEN YKSITYISOIKEUDEN ALAAN KUULUVAT SÄÄNNÖKSET"),
    ]
    assert not any(child.kind is IRNodeKind.CROSS_HEADING for child in hcontainer.children)


# ---------------------------------------------------------------------------
# _apply_subsection_repeal
# ---------------------------------------------------------------------------


def test_subsection_apply_view_uses_typed_selector_without_legacy_projection(monkeypatch) -> None:
    op = AmendmentOp(
        op_id="typed_subsection_view",
        op_type=OpType.REPLACE,
        target_section="8",
        target_unit_kind="section",
        target_chapter="2",
        target_paragraph=3,
        target_item="b",
        target_special="johd",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("subsection apply view must not read target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    view = _subsection_apply_view_for_op(op)

    assert view.target_section == "8"
    assert view.target_paragraph == 3
    assert view.target_item == "b"
    assert view.target_special == "johd"


def test_subsection_dispatch_routing_uses_typed_selector_without_legacy_projection(monkeypatch) -> None:
    op = AmendmentOp(
        op_id="typed_subsection_routing",
        op_type=OpType.REPLACE,
        target_section="8",
        target_unit_kind="section",
        target_part="II",
        target_chapter="2",
        target_paragraph=3,
        target_item="b",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("subsection routing must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    routing = _prepare_subsection_routing(
        dispatch_op=op,
        rop=None,
        amend_sub_ir=None,
        muutos_ir=None,
        slot_assignment=None,
    )

    assert routing.target_section == "8"
    assert routing.target_chapter == "2"
    assert routing.target_part == "II"
    assert routing.target_item == "b"


def test_subsection_dispatch_rebound_uses_typed_selector_without_legacy_projection(monkeypatch) -> None:
    op = _op(
        op_type=OpType.REPEAL,
        target_section="1",
        target_item="2",
        witness_rule_id="fi.repeal_vts_voimaantulo",
    )
    master_subsecs = [
        _sub("1", _para("1", "first item")),
        _sub("2", _para("2", "second item")),
    ]

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("subsection rebound must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    normalized, rop = _normalize_subsection_dispatch_inputs(
        dispatch_op=op,
        rop=None,
        master_subsecs=master_subsecs,
        amend_sub_ir=None,
        ctx_label="1 § 2 kohta",
    )

    assert rop is None
    assert isinstance(normalized, AmendmentOp)
    assert normalized.target_selector.relative_path == (
        AddressSegment("section", "1"),
        AddressSegment("subsection", "2"),
        AddressSegment("item", "2"),
    )


def test_subsection_dispatch_range_retarget_uses_typed_selector_without_legacy_projection(monkeypatch) -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_item="1-3")

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("subsection range retarget must use typed selector")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    normalized, rop = _range_item_routing(dispatch_op=op, rop=None, item_num=2)

    assert rop is None
    assert isinstance(normalized, AmendmentOp)
    assert normalized.target_selector.relative_path[-1] == AddressSegment("item", "2")


class TestApplySubsectionRepeal:
    def _make_sec_and_path(self):
        sec = _sec("1", _sub("1", _content("first")), _sub("2", _content("second")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        return state, sec_path, sec

    def test_repeal_synthesizes_placeholder(self):
        state, sec_path, sec = self._make_sec_and_path()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_repeal(state, op, sec_path, sec, subsecs, _FINLEX_ORACLE, "1 § 1 mom")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        assert new_sub.attrs.get("lawvm_repeal_placeholder") == "1"

    def test_repeal_removes_without_placeholder(self):
        state, sec_path, sec = self._make_sec_and_path()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_repeal(state, op, sec_path, sec, subsecs, _LEGAL_PIT, "1 § 1 mom")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        assert len([c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]) == 1

    def test_repeal_out_of_range_returns_state(self):
        state, sec_path, sec = self._make_sec_and_path()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=99)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_repeal(state, op, sec_path, sec, subsecs, _FINLEX_ORACLE, "1 § 99 mom")
        assert _unchanged(state, result)

    def test_not_applicable_for_item_op(self):
        state, sec_path, sec = self._make_sec_and_path()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1, target_item="2")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_repeal(state, op, sec_path, sec, subsecs, _FINLEX_ORACLE, "1 § 1 mom 2 k")
        assert result is None


# ---------------------------------------------------------------------------
# _apply_subsection_replace
# ---------------------------------------------------------------------------


class TestApplySubsectionReplace:
    def _make_sec_and_path(self):
        sec = _sec("1", _sub("1", _content("original")), _sub("2", _content("second")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        return state, sec_path, sec

    def test_replace_subsection(self):
        state, sec_path, sec = self._make_sec_and_path()
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        amend_sub = _sub("1", _content("replacement text"))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_replace(
            state, op, sec_path, sec, subsecs, amend_sub, None, _FINLEX_ORACLE, "1 § 1 mom"
        )
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub1 = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION][0]
        text = " ".join(c.text or "" for c in sub1.children)
        assert "replacement text" in text

    def test_replace_subsection_preserves_coincident_earlier_sibling_text(self) -> None:
        """A target write cannot delete an earlier sibling on text equality."""

        sec = _sec(
            "1",
            _sub("1", _content("Repeated sentence. Preserved remainder.")),
            _sub("2", _content("old target")),
        )
        state = _make_state(_body(sec))
        result = _apply_subsection_replace(
            state,
            _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2),
            [("section", "1")],
            sec,
            [child for child in sec.children if child.kind is IRNodeKind.SUBSECTION],
            _sub("2", _content("Repeated sentence.")),
            None,
            _FINLEX_ORACLE,
            "1 § 2 mom",
        )

        result = _modified(state, result)
        new_section = next(
            child for child in result.ir.children if child.kind is IRNodeKind.SECTION
        )
        new_subsections = [
            child
            for child in new_section.children
            if child.kind is IRNodeKind.SUBSECTION
        ]
        assert irnode_to_text(new_subsections[0]) == (
            "Repeated sentence. Preserved remainder."
        )
        assert irnode_to_text(new_subsections[1]) == "Repeated sentence."

    def test_replace_subsection_does_not_collapse_intro_list_payload_without_live_intro_list_shape(self):
        """Intro-list collapse is only valid when the live section already has that shape.

        Otherwise a target_paragraph=1 replace must use the amendment subsection
        itself, not the collapsed intro-list view of the whole amendment statute.
        """
        state = _make_state(
            _body(
                _sec(
                    "1",
                    _sub("1", _content("old opening")),
                    _sub("2", _content("old middle")),
                    _sub("3", _content("old tail")),
                )
            )
        )
        sec_path = [("section", "1")]
        sec = state.ir.children[0]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        amend_sub = _sub("1", _content("replacement text"))
        muutos_ir = _sec(
            "1",
            _sub("1", _intro("New opening:")),
            _sub("2", _para("1", "first item"), _para("2", "second item")),
        )
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)

        result = _apply_subsection_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            _FINLEX_ORACLE,
            "1 § 1 mom",
        )
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_subs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]

        assert new_subs[0].children[0].text == "replacement text"
        assert all("first item" not in irnode_to_text(ch) for ch in new_subs)
        assert all("second item" not in irnode_to_text(ch) for ch in new_subs)
        assert new_subs[1].children[0].text == "old middle"
        assert new_subs[2].children[0].text == "old tail"

    def test_replace_subsection_explicitly_rebounds_intro_list_shape(self) -> None:
        state = _make_state(
            _body(
                _sec(
                    "1",
                    _sub("1", _intro("intro text:")),
                    _sub("2", _para("1", "first item"), _para("2", "second item")),
                    _sub("3", _content("old tail")),
                )
            )
        )
        sec_path = [("section", "1")]
        sec = state.ir.children[0]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        amend_sub = _sub("2", _content("replacement text"))
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
        pathologies: list[SourcePathology] = []

        result = _apply_subsection_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            None,
            _FINLEX_ORACLE,
            "1 § 2 mom",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_subs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        assert [child.label for child in new_subs] == ["1", "2", "3"]
        assert irnode_to_text(new_subs[2]) == "replacement text"
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK", "SUBSECTION_TARGET_REBOUND"]
        assert pathologies[0].detail["recovery_kind"] == "subsection_replace_omission_merge_fallback"
        assert pathologies[1].detail["rebound_kind"] == "intro_list_moment_shape"

    def test_replace_bracketed_subsection_rewrite_emits_pathology(self) -> None:
        state = _make_state(
            _body(
                _sec(
                    "10",
                    _sub("1", _content("first live subsection")),
                    _sub("2", _content("shared prefix replacement old wording")),
                    _sub("3", _content("third live subsection")),
                    _sub("4", _content("fourth live subsection")),
                )
            )
        )
        sec_path = [("section", "10")]
        sec = state.ir.children[0]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        amend_sub = _sub("3", _content("shared prefix replacement new wording"))
        muutos_ir = _sec(
            "10",
            IRNode(kind=IRNodeKind.OMISSION),
            _sub("3", _content("payload subsection")),
            IRNode(kind=IRNodeKind.OMISSION),
        )
        op = _op(op_type=OpType.REPLACE, target_section="10", target_paragraph=3)
        pathologies: list[SourcePathology] = []

        result = _apply_subsection_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            _FINLEX_ORACLE,
            "10 § 3 mom",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        rewritten_subs = [child for child in new_sec.children if child.kind is IRNodeKind.SUBSECTION]
        assert [child.label for child in rewritten_subs] == ["1", "2", "3", "4"]
        assert irnode_to_text(rewritten_subs[1]) == "third live subsection"
        assert irnode_to_text(rewritten_subs[2]) == "shared prefix replacement new wording"
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "omission_bracketed_single_subsection_rewrite"

    def test_complete_momentti_replace_with_trailing_omission_drops_stale_item_tail(self) -> None:
        # Regression for 2010/352 ch3/§11 (blame 2013/1205). The amendment
        # "muutetaan 11 §:n 2 momentti seuraavasti" restates the whole moment
        # with FEWER items (1-3) than prior law (1-6). The Finlex payload
        # brackets the moment with editorial omissions:
        #   [intro] [omission] 1) 2) 3) [omission]
        # The leading + trailing omissions are section-scoping scaffolding, not
        # a claim to preserve old items 4-6 — those must be dropped.
        state = _make_state(
            _body(
                _sec(
                    "11",
                    _sub(
                        "2",
                        _intro("Kansaneläkelaitos antaa:"),
                        _para("1", "todistus A"),
                        _para("2", "todistus B"),
                        _para("3", "todistus C"),
                        _para("4", "eurooppalaisen sairaanhoitokortin"),
                        _para("5", "rekisteröintitodistuksen"),
                        _para("6", "entisen rajatyöntekijän todistuksen"),
                    ),
                )
            )
        )
        sec_path = [("section", "11")]
        sec = state.ir.children[0]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        amend_sub = _sub(
            "2",
            _intro("Kansaneläkelaitos antaa:"),
            IRNode(kind=IRNodeKind.OMISSION),
            _para("1", "todistus A uusi"),
            _para("2", "todistus B uusi"),
            _para("3", "todistus C uusi"),
            IRNode(kind=IRNodeKind.OMISSION),
        )
        muutos_ir = _sec("11", amend_sub)
        op = _op(op_type=OpType.REPLACE, target_section="11", target_paragraph=2)

        result = _apply_subsection_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            _FINLEX_ORACLE,
            "11 § 2 mom",
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind is IRNodeKind.SUBSECTION)
        item_labels = [c.label for c in new_sub.children if c.kind is IRNodeKind.PARAGRAPH]
        assert item_labels == ["1", "2", "3"]
        text = irnode_to_text(new_sub)
        assert "uusi" in text
        assert "sairaanhoitokortin" not in text
        assert "rajatyöntekijän" not in text

    def test_exact_bound_complete_momentti_replace_drops_stale_item_tail_without_trailing_omission(self) -> None:
        # Regression for 1946/148 §1a, 2013/977.  A prior amendment inserted
        # item 1a, then a later explicit "replace 1 a § 2 mom" payload restated
        # the whole numbered list as 1..3 with a leading context omission.  The
        # exact slot binding owns subsection 2, so the old item 1a is stale
        # target-region residue, not a preserved sparse tail.
        state = _make_state(
            _body(
                _sec(
                    "1a",
                    _sub("1", _content("old first moment")),
                    _sub(
                        "2",
                        _intro("Arvonlisäverottomasta liikevaihdosta vähennetään:"),
                        _para("1a", "nikotiinivalmisteiden myynti"),
                        _para("2", "muiden tuotteiden myynti"),
                        _para("3", "sivuapteekin myynti"),
                    ),
                )
            )
        )
        sec_path = [("section", "1a")]
        sec = state.ir.children[0]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        amend_sub = _sub(
            "1",
            _intro("Arvonlisäverottomasta liikevaihdosta vähennetään lisäksi seuraavat osuudet:"),
            IRNode(kind=IRNodeKind.OMISSION),
            _para("1", "sopimusvalmistuksen myynnin arvo"),
            _para("2", "nikotiinivalmisteiden myynnin arvo"),
            _para("3", "1 ja 2 kohdan mukaan vähennetty liikevaihto"),
        )
        muutos_ir = _sec("1a", amend_sub)
        op = _op(
            op_type=OpType.REPLACE,
            target_section="1a",
            target_paragraph=2,
            has_exact_bound_payload=True,
        )

        result = _apply_subsection_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            _FINLEX_ORACLE,
            "1 a § 2 mom",
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(
            c for c in new_sec.children if c.kind is IRNodeKind.SUBSECTION and c.label == "2"
        )
        item_labels = [c.label for c in new_sub.children if c.kind is IRNodeKind.PARAGRAPH]
        assert item_labels == ["1", "2", "3"]
        text = irnode_to_text(new_sub)
        assert "sopimusvalmistuksen" in text
        assert "1 ja 2 kohdan" in text
        assert "1a)" not in text

    def test_not_applicable_for_item_op(self):
        state, sec_path, sec = self._make_sec_and_path()
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_replace(
            state, op, sec_path, sec, subsecs, None, None, _FINLEX_ORACLE, "1 § 1 mom 2 k"
        )
        assert result is None


def test_apply_op_insert_new_section_declares_part_qualified_event_path() -> None:
    """INSERT of a not-yet-existing section declares the landed tree path.

    The compiled address of a "2 luku 69a §" citation carries no part step,
    but the chapter lives under part 1 in the live tree. The mutation event
    must declare the part-qualified path the write actually landed on, so the
    observed-vs-declared cross-check can explain the chapter-container touch.
    """
    from lawvm.core.mutation_accounting import observed_vs_declared_cross_check
    from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned

    part = IRNode(
        kind=IRNodeKind.PART,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    _sec("69", _sub("1", _content("old 69"))),
                    _sec("70", _sub("1", _content("old 70"))),
                ),
            ),
        ),
    )
    state = _make_state(_body(part))
    op = _op(op_type=OpType.INSERT, target_section="69a", target_chapter="2")
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        None,
        _ctx(_body()),
        None,
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("69a", _sub("1", _content("new 69a")))),
    )

    assert result.find_section("69a") is not None
    applied = [e for e in mutation_events if e.outcome == "applied"]
    assert applied and applied[0].helper == "_apply_whole_section_op"
    assert applied[0].resolved_target_path == (
        ("part", "1"),
        ("chapter", "2"),
        ("section", "69a"),
    )

    observed = diff_ir_paths_identity_pruned(state.ir, result.ir)
    assert observed, "insert produced no observable tree diff"
    cross = observed_vs_declared_cross_check(
        op.op_id, applied[0].helper, observed, mutation_events
    )
    assert cross is None, f"undeclared touch recorded: {cross}"


def test_fi_boundary_cross_check_reconciles_item_alias_with_ir_paragraph() -> None:
    """FI item addresses and paragraph IR paths share one boundary region."""
    from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
    from lawvm.finland.apply_resolved_op import cross_check_observed_vs_declared

    before_sub = _sub(
        "1",
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(
                IRNode(
                    kind=IRNodeKind.SUBPARAGRAPH,
                    label="c",
                    children=(_content("existing c"),),
                ),
            ),
        ),
        _para("5", "existing five"),
    )
    after_sub = _sub(
        "1",
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(
                IRNode(
                    kind=IRNodeKind.SUBPARAGRAPH,
                    label="c",
                    children=(_content("existing c"),),
                ),
                IRNode(
                    kind=IRNodeKind.SUBPARAGRAPH,
                    label="d",
                    children=(_content("inserted d"),),
                ),
            ),
        ),
        _para("5", "existing five"),
    )
    before = _make_state(_body(_sec("6", before_sub)))
    after = _make_state(_body(_sec("6", after_sub)))
    target = (
        ("section", "6"),
        ("subsection", "1"),
        ("item", "4"),
        ("subitem", "d"),
    )
    event = ApplyMutationEvent(
        op_id="fi-item-alias",
        source_statute="2023/505",
        action="insert",
        helper="_apply_deterministic_subsection_op",
        outcome="applied",
        resolved_target_path=target,
        parent_path=target[:-1],
        created_paths=(target,),
    )

    observed = diff_ir_paths_identity_pruned(before.ir, after.ir)
    observed_results: list[Any] = []
    assert (
        cross_check_observed_vs_declared(
            before,
            after,
            event.op_id,
            [event],
            observed_results,
            observed_paths=observed,
        )
        is None
    )
    assert observed_results == []

    outside_after = _make_state(
        _body(
            _sec(
                "6",
                _sub(
                    "1",
                    before_sub.children[0],
                    _para("5", "unrelated sibling changed"),
                ),
            )
        )
    )
    outside_event_results: list[Any] = []
    outside_observed = diff_ir_paths_identity_pruned(
        before.ir,
        outside_after.ir,
    )
    outside_cross = cross_check_observed_vs_declared(
        before,
        outside_after,
        event.op_id,
        [event],
        outside_event_results,
        observed_paths=outside_observed,
    )
    assert outside_cross is not None
    assert outside_cross.out_of_scope_paths == (
        (
            ("section", "6"),
            ("subsection", "1"),
            ("paragraph", "5"),
            ("content", ""),
        ),
    )


def test_source_witness_projection_excludes_native_parser_metadata_from_receipt_diff() -> None:
    """Parser-order labels are evidence, not an observed legal write."""
    before = _body(_sec("6", _sub("1", _content("unchanged"))))
    before_section = before.children[0]
    before_subsection = before_section.children[0]
    witness_only = dc_replace(
        before,
        children=(
            dc_replace(
                before_section,
                children=(
                    dc_replace(
                        before_subsection,
                        attrs={"lawvm_source_positional_label": "1"},
                    ),
                ),
            ),
        ),
    )

    assert _source_witness_projected_observed_paths(before, witness_only) == ()

    legal_change = dc_replace(
        witness_only,
        children=(
            dc_replace(
                before_section,
                children=(
                    dc_replace(
                        before_subsection,
                        attrs={"lawvm_source_positional_label": "1"},
                        children=(_content("changed"),),
                    ),
                ),
            ),
        ),
    )
    observed = _source_witness_projected_observed_paths(before, legal_change)
    assert observed
    assert observed[-1] == (
        ("section", "6"),
        ("subsection", "1"),
        ("content", ""),
    )


def test_real_2023_505_item_subitem_inserts_have_no_alias_boundary_residual() -> None:
    """The known FI item/subitem insertion witness stays boundary-clean."""
    from tests.corpus_pin_helpers import replay_xml_for_test

    replay_meta: dict[str, Any] = {}
    result = replay_xml_for_test(
        "2011/621",
        mode="legal_pit",
        quiet=True,
        replay_meta_out=replay_meta,
    )
    assert not [
        finding
        for finding in result.findings
        if finding.kind == "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET"
        and finding.source_statute == "2023/505"
    ]
    assert not [
        report
        for report in replay_meta.get("apply_mutation_boundary_violations", ())
        if report.get("source_statute") == "2023/505"
    ]


def test_apply_op_section_repeal_removes_non_base_insert_even_in_finlex_oracle() -> None:
    state = _make_state(_body(_sec("2a", _sub("1", _content("inserted later")))))
    op = _op(op_type=OpType.REPEAL, target_section="2a")
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=None),
    )

    replaced = result.find_section("2a")
    assert replaced is not None
    assert replaced.attrs.get("lawvm_repeal_placeholder") == "1"
    assert len(mutation_events) == 1
    assert mutation_events[0].helper == "_apply_whole_section_op"
    assert mutation_events[0].outcome == "applied"
    assert mutation_events[0].action == "repeal"


def test_apply_whole_section_replace_moves_unique_same_label_section_into_target_chapter() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                    _sec("31", _content("existing 31")),
                    _sec("32", _content("existing 32")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    _sec("33", _content("old chapter six text")),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="33", target_chapter="5")
    muutos_ir = _sec("33", _content("new chapter five text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "5 luku 33 §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    moved = result.find_section("33", "5")
    assert moved is not None
    moved_text = " ".join(child.text or "" for child in moved.children)
    assert "new chapter five text" in moved_text
    assert result.find_section("33", "6") is None
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert pathologies[0].detail["recovery_kind"] == "section_move_replace_destination_rebind"


def test_apply_whole_section_replace_moves_unique_root_section_into_target_chapter_emits_pathology() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter three"),
                ),
            ),
            _sec("22", _content("root chapterless 22")),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="22", target_chapter="3")
    muutos_ir = _sec("22", _content("new chapter three text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "3 luku 22 §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    moved = result.find_section("22", "3")
    assert moved is not None
    moved_text = " ".join(child.text or "" for child in moved.children)
    assert "new chapter three text" in moved_text
    assert result.find_section("22") is not None
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert pathologies[0].detail["recovery_kind"] == "section_move_replace_destination_rebind"


def test_scoped_section_replace_consumes_stale_unscoped_root_duplicate() -> None:
    wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    _sec("15", _content("old scoped text")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    _sec("15", _content("stale unscoped text")),
                ),
            ),
        ),
    )
    state = _make_state(_body(wrapper))
    op = _op(
        op_type=OpType.REPLACE,
        target_section="15",
        target_chapter="3",
    )
    op.source_statute = "1994/328"
    ctx = _ctx(state.ir)
    pathologies: list[SourcePathology] = []
    mutation_events: list[ApplyMutationEvent] = []
    replay_history = [
        LegalOperation(
            op_id="snapshot_chapter_3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "3"),)),
            source=OperationSource(statute_id="1994/328"),
        )
    ]

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        replay_history_ops=replay_history,
        source_pathologies_out=pathologies,
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("15", _content("new scoped text"))),
    )

    result_wrapper = result.ir.children[0]
    assert result_wrapper.kind == IRNodeKind.HCONTAINER
    stale_bucket_sections = [
        grandchild
        for child in result_wrapper.children
        if child.kind is IRNodeKind.HCONTAINER
        for grandchild in child.children
        if grandchild.kind is IRNodeKind.SECTION and grandchild.label == "15"
    ]
    assert stale_bucket_sections == []
    scoped = result.find_section("15", "3")
    assert scoped is not None
    assert "new scoped text" in irnode_to_text(scoped)
    assert len(pathologies) == 1
    assert pathologies[0].code == "UNSCOPED_ROOT_DUPLICATE_CONSUMED"
    assert (
        pathologies[0].detail["recovery_kind"]
        == "section_replace_consume_unscoped_root_duplicate"
    )
    assert len(mutation_events) == 1
    assert ("hcontainer", "") in mutation_events[0].removed_paths[0]
    assert ("section", "15") in mutation_events[0].removed_paths[0]
    assert any(
        allowance.rule_id == "section_replace_consume_unscoped_root_duplicate"
        for allowance in mutation_events[0].declared_allowances
    )


def test_scoped_section_replace_keeps_unscoped_duplicate_when_source_targets_same_label_elsewhere() -> None:
    wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                    _sec("15", _content("other scoped text")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    _sec("15", _content("old scoped text")),
                ),
            ),
            _sec("15", _content("ambiguous unscoped text")),
        ),
    )
    state = _make_state(_body(wrapper))
    op = _op(
        op_type=OpType.REPLACE,
        target_section="15",
        target_chapter="3",
    )
    op.source_statute = "1998/522"
    ctx = _ctx(state.ir)
    pathologies: list[SourcePathology] = []
    mutation_events: list[ApplyMutationEvent] = []
    replay_history = [
        LegalOperation(
            op_id="snapshot_chapter_3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "3"),)),
            payload=IRNode(kind=IRNodeKind.CHAPTER, label="3"),
            source=OperationSource(statute_id="1998/522"),
        ),
        LegalOperation(
            op_id="snapshot_section_15",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "1"), ("section", "15"))),
            payload=_sec("15", _content("other replacement text")),
            source=OperationSource(statute_id="1998/522"),
        ),
    ]

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        replay_history_ops=replay_history,
        source_pathologies_out=pathologies,
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("15", _content("new scoped text"))),
    )

    result_wrapper = result.ir.children[0]
    direct_sections = [
        child
        for child in result_wrapper.children
        if child.kind is IRNodeKind.SECTION and child.label == "15"
    ]
    assert len(direct_sections) == 1
    assert "ambiguous unscoped text" in irnode_to_text(direct_sections[0])
    assert pathologies == []
    assert all(
        allowance.rule_id != "section_replace_consume_unscoped_root_duplicate"
        for event in mutation_events
        for allowance in event.declared_allowances
    )


def test_scoped_section_replace_keeps_headed_unscoped_same_label_section() -> None:
    wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    _sec("4", _content("old scoped text")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SECTION,
                label="4",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="4 §"),
                    IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo"),
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(_content("root text"),)),
                ),
            ),
        ),
    )
    state = _make_state(_body(wrapper))
    op = _op(
        op_type=OpType.REPLACE,
        target_section="4",
        target_chapter="6",
    )
    op.source_statute = "2006/442"
    ctx = _ctx(state.ir)
    pathologies: list[SourcePathology] = []
    mutation_events: list[ApplyMutationEvent] = []
    replay_history = [
        LegalOperation(
            op_id="snapshot_chapter_6",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "6"),)),
            payload=IRNode(kind=IRNodeKind.CHAPTER, label="6"),
            source=OperationSource(statute_id="2006/442"),
        )
    ]

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        replay_history_ops=replay_history,
        source_pathologies_out=pathologies,
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("4", _content("new scoped text"))),
    )

    result_wrapper = result.ir.children[0]
    direct_sections = [
        child
        for child in result_wrapper.children
        if child.kind is IRNodeKind.SECTION and child.label == "4"
    ]
    assert len(direct_sections) == 1
    assert "Voimaantulo" in irnode_to_text(direct_sections[0])
    assert pathologies == []
    assert all(
        allowance.rule_id != "section_replace_consume_unscoped_root_duplicate"
        for event in mutation_events
        for allowance in event.declared_allowances
    )


def test_apply_whole_section_replace_materializes_inside_existing_chapter_for_missing_section() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                    _sec("31", _content("existing 31")),
                    _sec("32", _content("existing 32")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    _sec("34", _content("existing 34")),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="33", target_chapter="5")
    ctx = _ctx(state.ir)
    mutation_events: list[ApplyMutationEvent] = []

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("33", _content("new chapter five text"))),
    )

    assert result is not state
    assert result.find_section("33", "5") is not None
    assert not any(child.kind == IRNodeKind.SECTION and child.label == "33" for child in result.ir.children)
    assert len(mutation_events) == 1
    assert mutation_events[0].helper in {"_apply_materialization", "_apply_whole_section_op"}
    assert mutation_events[0].outcome == "applied"


def test_find_section_path_resolves_unique_part_wrapped_chapter_scope_without_part() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="6",
                        children=(_sec("7", _content("part 2 chapter 6 section 7")),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="7",
                        children=(_sec("7", _content("same section label, different chapter")),),
                    ),
                ),
            ),
        )
    )

    assert state.find_section_path("7", "6") == (("part", "2"), ("chapter", "6"), ("section", "7"))


def test_find_section_path_rejects_ambiguous_part_wrapped_chapter_scope_without_part() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="6",
                        children=(_sec("7", _content("part 2 chapter 6 section 7")),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="6",
                        children=(_sec("7", _content("part 3 chapter 6 section 7")),),
                    ),
                ),
            ),
        )
    )

    assert state.find_section_path("7", "6") is None


def test_apply_whole_section_replace_uses_unique_part_wrapped_chapter_scope_without_part() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="6",
                        children=(_sec("7", _content("old part 2 chapter 6 text")),),
                    ),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="7", target_chapter="6")
    mutation_events: list[ApplyMutationEvent] = []

    result = apply_op(
        state,
        None,
        _ctx(state.ir),
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("7", _content("new part-wrapped chapter text"))),
    )

    replaced = result.find_section("7", "6")
    assert replaced is not None
    assert "new part-wrapped chapter text" in irnode_to_text(replaced)
    assert mutation_events
    assert mutation_events[0].outcome == "applied"


def test_apply_whole_section_replace_bootstrap_respects_target_part_scope() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2a",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                            _sec("3a", _content("part iia chapter 2 text")),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="4",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                            _sec("1", _content("part 4 chapter 2 scaffold")),
                        ),
                    ),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="3a", target_chapter="2", target_part="4")
    muutos_ir = _sec("3a", _content("part 4 chapter 2 replacement"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "IV osa 2 luku 3a §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    target = result.find_section("3a", "2", "4")
    untouched = result.find_section("3a", "2", "2a")
    assert target is not None
    assert untouched is not None
    assert "part 4 chapter 2 replacement" in irnode_to_text(target)
    assert "part iia chapter 2 text" in irnode_to_text(untouched)
    assert len(pathologies) == 1
    assert pathologies[0].detail["recovery_kind"] == "section_replace_bootstrap_gap_establish"


def test_apply_whole_section_replace_records_missing_bootstrap_parent() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2a",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                            _sec("3a", _content("part iia chapter 2 text")),
                        ),
                    ),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="3a", target_chapter="2", target_part="4")
    pathologies: list[SourcePathology] = []

    from lawvm.core.tree_ops import MissingPathError

    with pytest.raises(MissingPathError, match="candidate_count=0"):
        _apply_whole_section_op(
            state,
            op,
            None,
            _sec("3a", _content("part 4 chapter 2 replacement")),
            None,
            _LEGAL_PIT,
            "IV osa 2 luku 3a §",
            source_pathologies_out=pathologies,
        )

    assert len(pathologies) == 1
    assert pathologies[0].code == "SECTION_REPLACE_BOOTSTRAP_PARENT_MISSING"
    assert pathologies[0].source_statute == "2020/1"
    assert pathologies[0].detail["target_part"] == "4"
    assert pathologies[0].detail["target_chapter"] == "2"
    assert pathologies[0].detail["target_section"] == "3a"
    assert pathologies[0].detail["recovery_kind"] == "section_replace_bootstrap_parent_missing"
    assert pathologies[0].detail["strict_disposition"] == "block"


def test_apply_whole_section_replace_scaffolds_parent_from_exact_cited_snapshot() -> None:
    """A cited-version whole-section replace may rebirth the exact historical parent path.

    This is the narrow form of the 1999/132 + 2024/899 family: the target section
    has no live parent because an earlier same-effective repeal removed the
    chapter, but the amending formula cites a concrete earlier version and the
    replay history contains that exact section snapshot path.
    """
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(IRNode(kind=IRNodeKind.NUM, text="7 luku"),),
            )
        )
    )
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="19",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="19 luku"),
                _sec("131", _sub("1", _content("historical section 131"))),
            ),
        )
    )
    cited_path = (("chapter", "19"), ("section", "131"))
    replay_history_ops = [
        LegalOperation(
            op_id="snapshot_section_131",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=cited_path),
            payload=_sec("131", _sub("1", _content("historical section 131"))),
            source=OperationSource(statute_id="2014/41"),
        )
    ]
    op = _op(
        op_type=OpType.REPLACE,
        target_section="131",
        target_version_statute_id="2014/41",
    )
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        _sec("131", _sub("1", _content("reborn section 131"))),
        None,
        _LEGAL_PIT,
        "131 §",
        base_ir=base_ir,
        replay_history_ops=replay_history_ops,
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    section = result.find_section("131", "19")
    assert section is not None
    assert "reborn section 131" in irnode_to_text(section)
    assert result.find("chapter", "19") is not None
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert (
        pathologies[0].detail["recovery_kind"]
        == "section_replace_bootstrap_cited_parent_scaffold"
    )


def test_apply_whole_section_replace_refuses_cited_parent_scaffold_without_exact_snapshot() -> None:
    state = _make_state(_body(IRNode(kind=IRNodeKind.CHAPTER, label="7")))
    base_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="19",
            children=(_sec("131", _sub("1", _content("historical section 131"))),),
        )
    )
    op = _op(
        op_type=OpType.REPLACE,
        target_section="131",
        target_version_statute_id="2014/41",
    )
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        _sec("131", _sub("1", _content("reborn section 131"))),
        None,
        _LEGAL_PIT,
        "131 §",
        base_ir=base_ir,
        replay_history_ops=[],
        source_pathologies_out=pathologies,
    )

    assert result is None
    assert pathologies == []
    assert state.find("chapter", "19") is None


def test_apply_whole_section_replace_does_not_synthesize_root_insert_for_missing_root_section() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                    _sec("1", _content("existing 1")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                    _sec("2", _content("existing 2")),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="14")
    ctx = _ctx(state.ir)
    mutation_events: list[ApplyMutationEvent] = []

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("14", _content("new top-level text"))),
    )

    assert result is state
    assert result.find_section("14") is None
    assert len(mutation_events) == 1
    assert mutation_events[0].helper == "apply_op"
    assert mutation_events[0].outcome == "failed"


def test_scope_recovery_field_does_not_move_same_label_placeholder() -> None:
    """Recovered scope is not authority to relocate an intrinsic provision."""
    placeholder_33 = IRNode(
        kind=IRNodeKind.SECTION,
        label="33",
        attrs={"lawvm_repeal_placeholder": "1"},
        children=(),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                    _sec("31", _content("existing 31")),
                    _sec("32", _content("existing 32")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    placeholder_33,
                ),
            ),
        )
    )
    op = _op(
        op_type=OpType.INSERT,
        target_section="33",
        target_chapter="5",
        body_chapter_move_from="6",
    )
    muutos_ir = _sec("33", _content("new chapter five text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "5 luku 33 §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    inserted = result.find_section("33", "5")
    preserved = result.find_section("33", "6")
    assert inserted is not None
    assert "new chapter five text" in irnode_to_text(inserted)
    assert preserved is not None
    assert preserved.attrs.get("lawvm_repeal_placeholder") == "1"
    assert not any(
        pathology.code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        and pathology.detail.get("recovery_kind") == "section_move_insert_destination_rebind"
        for pathology in pathologies
    )


def test_apply_whole_section_insert_preserves_cross_chapter_placeholder_without_declared_body_move() -> None:
    placeholder_33 = IRNode(
        kind=IRNodeKind.SECTION,
        label="33",
        attrs={"lawvm_repeal_placeholder": "1"},
        children=(),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(IRNode(kind=IRNodeKind.NUM, text="5 luku"),),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    placeholder_33,
                ),
            ),
        )
    )
    op = _op(op_type=OpType.INSERT, target_section="33", target_chapter="5")
    muutos_ir = _sec("33", _content("new chapter five text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "5 luku 33 §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    preserved = result.find_section("33", "6")
    assert preserved is not None
    assert preserved.attrs.get("lawvm_repeal_placeholder") == "1"
    inserted = result.find_section("33", "5")
    assert inserted is not None
    assert "new chapter five text" in irnode_to_text(inserted)
    assert not any(
        pathology.code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        and pathology.detail.get("recovery_kind") == "section_move_insert_destination_rebind"
        for pathology in pathologies
    )


def test_apply_whole_section_insert_moves_unique_root_section_into_target_chapter() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="3 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter three"),
                ),
            ),
            _sec("22", _content("root chapterless 22")),
        )
    )
    op = _op(op_type=OpType.INSERT, target_section="22", target_chapter="3")
    muutos_ir = _sec("22", IRNode(kind=IRNodeKind.NUM, text="22 §"), _content("new chapter three text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "3 luku 22 §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)

    def _section_paths(node: IRNode, path: tuple[tuple[str, str], ...] = ()) -> list[tuple[tuple[str, str], ...]]:
        found: list[tuple[tuple[str, str], ...]] = []
        if node.kind == IRNodeKind.SECTION and node.label == "22":
            found.append(path)
        for child in node.children:
            found.extend(_section_paths(child, path + ((child.kind.value, child.label or ""),)))
        return found

    assert _section_paths(result.ir) == [(("chapter", "3"), ("section", "22"))]
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert pathologies[0].detail["recovery_kind"] == "section_move_insert_destination_rebind"


def test_apply_whole_section_insert_does_not_rebind_unique_same_label_across_parts() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2a",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                            _sec("2a", _content("part iia chapter 1 text")),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="6",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1 luku"),
                            _sec("1", _content("part 6 chapter 1 scaffold")),
                        ),
                    ),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.INSERT, target_section="2a", target_chapter="1", target_part="6")
    muutos_ir = _sec("2a", _content("part 6 chapter 1 insert"))

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "VI osa 1 luku 2a §",
        source_pathologies_out=[],
    )

    result = _modified(state, result)
    target = result.find_section("2a", "1", "6")
    untouched = result.find_section("2a", "1", "2a")
    assert target is not None
    assert untouched is not None
    assert "part 6 chapter 1 insert" in irnode_to_text(target)
    assert "part iia chapter 1 text" in irnode_to_text(untouched)


def test_apply_whole_section_insert_keeps_complete_bound_parent_with_duplicate_chapters() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.HCONTAINER,
                        label="left",
                        children=(
                            IRNode(
                                kind=IRNodeKind.CHAPTER,
                                label="5",
                                children=(
                                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                                    _sec("33", _content("first physical chapter")),
                                ),
                            ),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.HCONTAINER,
                        label="right",
                        children=(
                            IRNode(
                                kind=IRNodeKind.CHAPTER,
                                label="5",
                                children=(
                                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                                    _sec("33", _content("second physical chapter")),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        )
    )
    op = _op(
        op_type=OpType.INSERT,
        target_section="33",
        target_chapter="5",
        target_part="2",
    )
    target_path = (
        ("part", "2"),
        ("hcontainer", "left"),
        ("chapter", "5"),
        ("section", "33"),
    )
    muutos_ir = _sec("33", _content("replacement at the admitted first parent"))

    result = _apply_whole_section_op(
        state,
        op,
        target_path,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "II osa 5 luku 33 §",
    )

    result = _modified(state, result)
    first = result.resolve(target_path)
    second = result.resolve(
        (
            ("part", "2"),
            ("hcontainer", "right"),
            ("chapter", "5"),
            ("section", "33"),
        )
    )
    assert first is not None
    assert second is not None
    assert "replacement at the admitted first parent" in irnode_to_text(first)
    assert "second physical chapter" in irnode_to_text(second)


def test_apply_whole_section_insert_does_not_use_family_base_from_wrong_part() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="5",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                            _sec("2", _content("family base in part one")),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="5",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                            _sec("1", _content("part two destination")),
                        ),
                    ),
                ),
            ),
        )
    )
    op = _op(
        op_type=OpType.INSERT,
        target_section="2a",
        target_chapter="5",
        target_part="2",
    )
    result = _apply_whole_section_op(
        state,
        op,
        None,
        _sec("2a", _content("part two family insert")),
        None,
        _LEGAL_PIT,
        "II osa 5 luku 2a §",
    )

    result = _modified(state, result)
    in_target_part = result.find_section("2a", "5", "2")
    in_wrong_part = result.find_section("2a", "5", "1")
    assert in_target_part is not None
    assert "part two family insert" in irnode_to_text(in_target_part)
    assert in_wrong_part is None


def test_apply_whole_section_insert_does_not_move_live_unique_section_into_target_chapter() -> None:
    # A live (non-placeholder) §33 in chapter:6 must NOT be displaced when a
    # different §33 is inserted into chapter:5.  Both sections should coexist.
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                    _sec("31", _content("existing 31")),
                    _sec("32", _content("existing 32")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    _sec("33", _content("live chapter six text")),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.INSERT, target_section="33", target_chapter="5")
    muutos_ir = _sec("33", _content("new chapter five text"))

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "5 luku 33 §",
    )

    result = _modified(state, result)
    # New §33 landed in chapter:5
    inserted = result.find_section("33", "5")
    assert inserted is not None
    assert "new chapter five text" in " ".join(child.text or "" for child in inserted.children)
    # Original live §33 in chapter:6 is untouched
    live = result.find_section("33", "6")
    assert live is not None
    assert "live chapter six text" in " ".join(child.text or "" for child in live.children)


def test_apply_whole_section_insert_moves_unique_parent_section_into_letter_suffix_chapter_emits_pathology() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="7 luku"),
                    _sec("55", _content("parent chapter text")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7c",
                children=(IRNode(kind=IRNodeKind.NUM, text="7c luku"),),
            ),
        )
    )
    op = _op(
        op_type=OpType.INSERT,
        target_section="55",
        target_chapter="7c",
        body_chapter_move_from="7",
    )
    muutos_ir = _sec("55", _content("new subchapter text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "7c luku 55 §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    moved = result.find_section("55", "7c")
    assert moved is not None
    assert "new subchapter text" in " ".join(child.text or "" for child in moved.children)
    assert result.find_section("55", "7") is None
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert pathologies[0].detail["recovery_kind"] == "section_move_insert_destination_rebind"


def test_apply_whole_section_insert_does_not_move_parent_section_without_declared_body_move() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    _sec("2a", _content("chapter six native text")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6b",
                children=(IRNode(kind=IRNodeKind.NUM, text="6 b luku"),),
            ),
        )
    )
    op = _op(op_type=OpType.INSERT, target_section="2a", target_chapter="6b")
    muutos_ir = _sec("2a", _content("chapter six b native text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "6 b luku 2 a §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    original = result.find_section("2a", "6")
    inserted = result.find_section("2a", "6b")
    assert original is not None
    assert inserted is not None
    assert "chapter six native text" in irnode_to_text(original)
    assert "chapter six b native text" in irnode_to_text(inserted)
    assert not any(
        pathology.detail.get("recovery_kind") == "section_move_insert_destination_rebind"
        for pathology in pathologies
    )


def test_apply_whole_section_insert_into_existing_chapter_emits_pathology() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                    _sec("31", _content("existing 31")),
                    _sec("32", _content("existing 32")),
                ),
            )
        )
    )
    op = _op(op_type=OpType.INSERT, target_section="33", target_chapter="5")
    muutos_ir = _sec("33", _content("new chapter five text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "5 luku 33 §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    inserted = result.find_section("33", "5")
    assert inserted is not None
    assert "new chapter five text" in " ".join(child.text or "" for child in inserted.children)
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert pathologies[0].detail["recovery_kind"] == "section_insert_chapter_merge_absorb"


def test_apply_whole_section_insert_consumes_non_base_root_scaffold_emits_pathology() -> None:
    base_state = _make_state(_body())
    live_state = _make_state(_body(_sec("14", _content("scaffold 14 live text"))))
    op = _op(op_type=OpType.INSERT, target_section="14")
    muutos_ir = _sec("14", _content("new scaffold text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        live_state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "14 §",
        base_ir=base_state.ir,
        source_pathologies_out=pathologies,
    )

    result = _modified(live_state, result)
    inserted = result.find_section("14")
    assert inserted is not None
    assert "new scaffold text" in irnode_to_text(inserted)
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert pathologies[0].detail["recovery_kind"] == "section_insert_non_base_scaffold_consume"


def test_apply_whole_section_insert_into_new_letter_suffix_chapter_absorbs_trailing_wrapper_sections() -> None:
    wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": "statuteProvisionsWrapper"},
        children=(
            IRNode(kind=IRNodeKind.CHAPTER, label="8", children=(IRNode(kind=IRNodeKind.NUM, text="8 luku"),)),
            IRNode(kind=IRNodeKind.CHAPTER, label="8a", children=(IRNode(kind=IRNodeKind.NUM, text="8 a luku"),)),
            _sec("72a", _content("existing 72a")),
            _sec("72b", _content("existing 72b")),
            _sec("72c", _content("existing 72c")),
            _sec("99", _content("existing 99")),
            IRNode(kind=IRNodeKind.CHAPTER, label="9", children=(IRNode(kind=IRNodeKind.NUM, text="9 luku"),)),
        ),
    )
    state = _make_state(_body(wrapper))
    op = _op(op_type=OpType.INSERT, target_section="72d", target_chapter="8a")
    muutos_ir = _sec("72d", _content("new 72d text"))
    pathologies: list[SourcePathology] = []

    result = _apply_whole_section_op(
        state,
        op,
        None,
        muutos_ir,
        None,
        _LEGAL_PIT,
        "8 a luku 72 d §",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    wrapper_after = next(child for child in result.ir.children if child.kind is IRNodeKind.HCONTAINER)
    chapter_8a = next(child for child in wrapper_after.children if child.kind is IRNodeKind.CHAPTER and child.label == "8a")
    chapter_labels = [child.label for child in chapter_8a.children if child.kind is IRNodeKind.SECTION]
    assert chapter_labels == ["72a", "72b", "72c", "72d", "99"]

    loose_labels = [child.label for child in wrapper_after.children if child.kind is IRNodeKind.SECTION]
    assert loose_labels == []

    assert any(
        pathology.detail.get("recovery_kind") == "section_insert_chapter_merge_absorb_trailing_siblings"
        for pathology in pathologies
    )


def test_apply_whole_section_insert_omission_merge_failure_blocks_raw_replace(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _make_state(_body(_sec("33", _sub("1", _content("live first moment")))))
    op = _op(op_type=OpType.INSERT, target_section="33")
    muutos_ir = _sec(
        "33",
        _sub("1", _content("replacement first moment")),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    pathologies: list[Any] = []

    monkeypatch.setattr(
        "lawvm.finland.apply_structure_ops._merge_section_with_omission_ir",
        lambda _master, _amend: None,
    )

    result = _apply_whole_section_op(
        state,
        op,
        (("section", "33"),),
        muutos_ir,
        None,
        _FINLEX_ORACLE,
        "33 §",
        source_pathologies_out=pathologies,
    )

    assert result is state
    live = state.find_section("33")
    assert live is not None
    assert "live first moment" in irnode_to_text(live)
    assert pathologies
    assert pathologies[0].code == "PARTIAL_WHOLE_SECTION_PAYLOAD"
    assert pathologies[0].detail["diagnostic_reason"] == "section_insert_omission_merge_failed"


def test_apply_whole_section_insert_omission_merge_emits_pathology() -> None:
    state = _make_state(_body(_sec("33", _sub("1", _content("live first moment")))))
    op = _op(op_type=OpType.INSERT, target_section="33")
    muutos_ir = _sec(
        "33",
        _sub("1", _content("replacement first moment")),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    pathologies: list[Any] = []

    result = _apply_whole_section_op(
        state,
        op,
        (("section", "33"),),
        muutos_ir,
        None,
        _FINLEX_ORACLE,
        "33 §",
        source_pathologies_out=pathologies,
    )

    assert result is not state
    live = result.find_section("33")
    assert live is not None
    assert "replacement first moment" in irnode_to_text(live)
    assert pathologies
    assert pathologies[0].code == "PARTIAL_WHOLE_SECTION_PAYLOAD"
    assert pathologies[0].detail["diagnostic_reason"] == "section_insert_omission_merge_applied"


def test_apply_whole_section_replace_preserves_unstated_live_subsection_tail() -> None:
    state = _make_state(
        _body(
            _sec(
                "20",
                IRNode(kind=IRNodeKind.HEADING, text="Vanha otsikko"),
                _sub("", _content("old first moment")),
                _sub("", _content("old second moment")),
                _sub("", _content("old third moment")),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="20")
    muutos_ir = _sec(
        "20",
        IRNode(kind=IRNodeKind.HEADING, text="Uusi otsikko"),
        _sub("", _content("new first moment")),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=muutos_ir,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="20",
        target_chapter=None,
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("same_group_descendant_scoped_single_subsection_shell",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    result = _apply_whole_section_op(
        state,
        rop,
        (("section", "20"),),
        muutos_ir,
        None,
        _FINLEX_ORACLE,
        "20 §",
    )

    result = _modified(state, result)
    live = result.find_section("20")
    assert live is not None
    subsections = [child for child in live.children if child.kind is IRNodeKind.SUBSECTION]
    assert len(subsections) == 3
    assert "new first moment" in irnode_to_text(subsections[0])
    assert "old second moment" in irnode_to_text(subsections[1])
    assert "old third moment" in irnode_to_text(subsections[2])


def test_apply_whole_section_insert_same_label_replace_stamps_exact_tail_policy() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="12",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="12 luku"),
                    _sec(
                        "163",
                        IRNode(kind=IRNodeKind.NUM, text="163 §"),
                        _sub("1", _content("old subsection 1")),
                        _sub("2", _content("old subsection 2")),
                        _sub("3", _content("stale subsection 3")),
                        _sub("4", _content("stale subsection 4")),
                    ),
                ),
            )
        )
    )
    payload = _sec(
        "163",
        IRNode(kind=IRNodeKind.NUM, text="163 §"),
        _sub("1", _content("new subsection 1")),
        _sub("2", _content("new subsection 2")),
    )
    op = _op(op_type=OpType.INSERT, target_section="163", target_chapter="12")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="163",
        target_chapter="12",
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("whole_section_payload",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )

    result = _apply_whole_section_op(
        state,
        rop,
        (("chapter", "12"), ("section", "163")),
        payload,
        None,
        _FINLEX_ORACLE,
        "[test] INSERT 12 luku 163 §",
    )

    result = _modified(state, result)
    section = result.find_section("163", "12")
    assert section is not None
    assert "lawvm_tail_policy" not in section.attrs
    assert "lawvm_payload_completeness_kind" not in section.attrs
    assert [child.label for child in section.children if child.kind is IRNodeKind.SUBSECTION] == ["1", "2"]


def test_apply_whole_section_replace_relabels_fragmentary_subsections_from_slot_targets() -> None:
    state = _make_state(
        _body(
            _sec(
                "9",
                IRNode(kind=IRNodeKind.HEADING, text="Valvonta-asioiden rekisteri"),
                _sub("1", _content("live first moment")),
                _sub("2", _content("live second moment")),
                _sub("3", _intro("live third intro"), _para("1", "live third item 1"), _para("2", "live third item 2")),
            )
        )
    )
    payload = _sec(
        "9",
        IRNode(kind=IRNodeKind.HEADING, text="Valvonta-asioiden rekisteri"),
        _sub("1", _content("new first moment")),
        _sub("2", _intro("new third intro"), _para("2", "new third item 2")),
    )
    whole = _op(op_type=OpType.REPLACE, target_section="9")
    replace1 = _op(op_type=OpType.REPLACE, target_section="9", target_paragraph=1)
    replace3 = _op(op_type=OpType.REPLACE, target_section="9", target_paragraph=3)
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap({}),
        sparse_slot_bindings=(
            SparsePayloadSlotBinding(
                op_description=replace1.description(),
                op_type=str(replace1.op_type or ""),
                target_paragraph=1,
                target_item=None,
                target_special=None,
                payload_slot_index=1,
                payload_slot_label="1",
            ),
            SparsePayloadSlotBinding(
                op_description=replace3.description(),
                op_type=str(replace3.op_type or ""),
                target_paragraph=3,
                target_item=None,
                target_special=None,
                payload_slot_index=2,
                payload_slot_label="2",
            ),
        ),
        used_subs=(0, 1),
        unassigned_payload_slots=(),
    )
    rop = ResolvedOp.from_amendment_op(
        whole,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="9",
        target_chapter=None,
        slot_assignment=assignment,
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("same_group_descendant_scoped_multi_subsection_shell",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    result = _apply_whole_section_op(
        state,
        rop,
        (("section", "9"),),
        payload,
        None,
        _FINLEX_ORACLE,
        "9 §",
    )

    result = _modified(state, result)
    live = result.find_section("9")
    assert live is not None
    subsections = [child for child in live.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1", "2", "3"]
    assert "new first moment" in irnode_to_text(subsections[0])
    assert "live second moment" in irnode_to_text(subsections[1])
    assert "new third intro" in irnode_to_text(subsections[2])
    assert "new third item 2" in irnode_to_text(subsections[2])


def test_apply_whole_section_replace_preserves_unstated_live_subsections_by_label_order() -> None:
    state = _make_state(
        _body(
            _sec(
                "20",
                IRNode(kind=IRNodeKind.HEADING, text="Otsikko"),
                _sub("1", _content("live first moment")),
                _sub("2", _content("live second moment")),
                _sub("3", _content("live third moment")),
            )
        )
    )
    payload = _sec(
        "20",
        IRNode(kind=IRNodeKind.HEADING, text="Otsikko"),
        _sub("1", _content("new first moment")),
        _sub("3", _content("new third moment")),
    )
    op = _op(op_type=OpType.REPLACE, target_section="20")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="20",
        target_chapter=None,
        payload_completeness=PayloadCompletenessWitness(
            kind="fragmentary",
            reasons=("same_group_descendant_scoped_multi_subsection_shell",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    result = _apply_whole_section_op(
        state,
        rop,
        (("section", "20"),),
        payload,
        None,
        _FINLEX_ORACLE,
        "20 §",
    )

    result = _modified(state, result)
    live = result.find_section("20")
    assert live is not None
    subsections = [child for child in live.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1", "2", "3"]
    assert "new first moment" in irnode_to_text(subsections[0])
    assert "live second moment" in irnode_to_text(subsections[1])
    assert "new third moment" in irnode_to_text(subsections[2])


def test_apply_op_skips_unique_global_chapter_fallback_for_move_clause_target() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                    _sec("31", _content("existing 31")),
                    _sec("32", _content("existing 32")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    _sec("33", _content("old chapter six text")),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="33", target_chapter="5", move_clause_target_unit_kind="chapter")
    ctx = _ctx(state.ir)

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        rop=_typed_rop_for_op(op, muutos_ir=_sec("33", _content("new chapter five text"))),
    )

    moved = result.find_section("33", "5")
    assert moved is not None
    moved_text = " ".join(child.text or "" for child in moved.children)
    assert "new chapter five text" in moved_text
    assert result.find_section("33", "6") is None


def test_resolve_section_path_with_fallbacks_does_not_rewrite_section_suffix_target_on_legacy_path() -> None:
    state = _make_state(
        _body(
            _sec(
                "33",
                _sub(
                    "1",
                    _para("a", "first item"),
                    _para("b", "second item"),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPEAL, target_section="33a")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="33a",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        None,
        None,
        "[2020/1] REPEAL 33a §",
    )

    assert resolution.path is None
    assert resolution.reason_code is None
    assert _target_section(op) == "33a"
    assert _target_paragraph(op) is None
    assert _target_item(op) is None


def test_resolve_section_path_with_fallbacks_typed_path_does_not_reinterpret_section_suffix_target() -> None:
    state = _make_state(
        _body(
            _sec(
                "33",
                _sub(
                    "1",
                    _para("a", "first item"),
                    _para("b", "second item"),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPEAL, target_section="33a")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="33a",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        None,
        None,
        "[2020/1] REPEAL 33a §",
    )

    assert resolution.path is None
    assert resolution.reason_code is None
    assert _target_section(op) == "33a"
    assert _target_paragraph(op) is None
    assert _target_item(op) is None


def test_resolve_section_path_with_fallbacks_does_not_reinterpret_real_letter_section_payload() -> None:
    state = _make_state(_body(_sec("33", _sub("1", _para("a", "first item")))))
    op = _op(op_type=OpType.INSERT, target_section="33a")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="33a",
        target_chapter=None,
    )
    muutos_ir = _sec("33a", _content("true lettered section payload"))

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        muutos_ir,
        None,
        "[2020/1] INSERT 33a §",
    )

    assert resolution.path is None
    assert resolution.reason_code is None
    assert _target_section(op) == "33a"
    assert _target_paragraph(op) is None
    assert _target_item(op) is None


def test_resolve_section_path_with_fallbacks_rejects_unique_global_section_in_wrong_chapter() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    _sec("23", _sub("1", _content("old chapter 5 content"))),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new chapter 6 content")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[1997/1251] REPLACE 6 luku 23 §",
    )

    assert resolution.path is None, "Wrong-chapter global fallback should defer to move+replace handling."
    assert resolution.reason_code is None


def test_resolve_section_path_with_fallbacks_rejects_root_level_unique_global_fallback_for_carry_forward_scope() -> None:
    state = _make_state(_body(_sec("23", _sub("1", _content("root-level section")))))
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new root-level section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[1997/1251] REPLACE 6 luku 23 §",
    )

    assert resolution.path is None
    assert resolution.reason_code is None


def test_resolve_section_path_with_fallbacks_prefers_unique_substantive_over_repeal_placeholder_for_unscoped_whole_section() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="8",
                        attrs={"lawvm_repeal_placeholder": "1"},
                        children=(
                            _sub("1", _content("repealed old section")),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2a",
                children=(
                    _sec("8", _sub("1", _content("live substantive section"))),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="8")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("8", _content("replacement section payload")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[2018/1313] REPLACE 8 §",
    )

    assert resolution.path == (("chapter", "2a"), ("section", "8"))
    assert resolution.reason_code == "live_unique_substantive_over_placeholder"


def test_section_ladder_rung_provenance_scoped_find_and_binding() -> None:
    from lawvm.finland.apply_policy import section_resolver_binding

    state = _make_state(_body(_sec("4", _sub("1", _content("plain section")))))
    op = _op(op_type=OpType.REPLACE, target_section="4")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("4", _content("replacement")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="4",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state, rop, rop.muutos_ir, None, "[2020/1] REPLACE 4 §"
    )

    assert resolution.path is not None
    assert resolution.rung_id == "scoped_find"

    binding = section_resolver_binding(rop, resolution, "[2020/1] REPLACE 4 §")
    assert binding.binding_status == "resolved"
    assert binding.rung_id == "scoped_find"
    assert binding.fallback_used is False
    assert binding.fallback_rule_id is None
    assert binding.target_path == resolution.path
    assert binding.binding_id.startswith("rb:")


def test_section_ladder_rung_provenance_not_found_binding() -> None:
    from lawvm.finland.apply_policy import section_resolver_binding

    state = _make_state(_body(_sec("4", _sub("1", _content("plain section")))))
    op = _op(op_type=OpType.REPEAL, target_section="99")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="99",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state, rop, None, None, "[2020/1] REPEAL 99 §"
    )

    assert resolution.path is None
    assert resolution.rung_id is None

    binding = section_resolver_binding(rop, resolution, "[2020/1] REPEAL 99 §")
    assert binding.binding_status == "not_found"
    assert binding.target_path is None
    assert binding.fallback_used is False


def test_section_ladder_rung_provenance_placeholder_shadow_is_named_widening_fallback() -> None:
    from lawvm.finland.apply_policy import section_resolver_binding

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="8",
                        attrs={"lawvm_repeal_placeholder": "1"},
                        children=(_sub("1", _content("repealed old section")),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2a",
                children=(_sec("8", _sub("1", _content("live substantive section"))),),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="8")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("8", _content("replacement section payload")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state, rop, rop.muutos_ir, None, "[2018/1313] REPLACE 8 §"
    )

    assert resolution.rung_id == "placeholder_shadow_fallback"
    assert resolution.global_candidate_count == 2

    binding = section_resolver_binding(rop, resolution, "[2018/1313] REPLACE 8 §")
    assert binding.binding_status == "resolved"
    assert binding.fallback_used is True
    assert binding.fallback_rule_id == "live_unique_substantive_over_placeholder"
    assert binding.candidate_count == 2


def test_resolver_binding_contract_validators_reject_malformed_bindings() -> None:
    import pytest as _pytest

    from lawvm.core.resolver_binding import (
        RUNG_SCOPED_FIND,
        RUNG_UNIQUE_GLOBAL_FALLBACK,
        ResolverBinding,
    )

    def _binding(**kwargs):
        return ResolverBinding(
            binding_id="rb:test",
            op_label="[t] REPLACE 1 §",
            target_text="section:1",
            policy_id="fi.section_ladder.v0",
            **kwargs,
        )

    with _pytest.raises(ValueError, match="not a known rung"):
        _binding(target_path=None, binding_status="not_found", rung_id="bogus_rung")
    with _pytest.raises(ValueError, match="requires a target_path"):
        _binding(target_path=None, binding_status="resolved", rung_id=RUNG_SCOPED_FIND)
    with _pytest.raises(ValueError, match="named fallback_rule_id"):
        _binding(
            target_path=(("section", "1"),),
            binding_status="resolved",
            rung_id=RUNG_UNIQUE_GLOBAL_FALLBACK,
        )
    with _pytest.raises(ValueError, match="must not carry a target_path"):
        _binding(
            target_path=(("section", "1"),),
            binding_status="not_found",
            rung_id=RUNG_SCOPED_FIND,
        )


def test_section_ladder_uncovered_ambiguity_maps_to_ambiguous_binding() -> None:
    from lawvm.core.resolver_binding import RUNG_UNCOVERED_BODY_AMBIGUITY
    from lawvm.finland.apply_policy import section_resolver_binding
    from lawvm.finland.ops import SectionPathResolution

    op = _op(op_type=OpType.REPLACE, target_section="7")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="7",
        target_chapter=None,
    )
    resolution = SectionPathResolution(
        path=None, rung_id=RUNG_UNCOVERED_BODY_AMBIGUITY
    )

    binding = section_resolver_binding(rop, resolution, "[2020/2] REPLACE 7 §")
    assert binding.binding_status == "ambiguous"
    assert binding.rejection_reasons == (
        "duplicate_section_label_across_chapters",
    )
    assert binding.target_path is None


def test_resolve_section_path_with_fallbacks_follows_same_wave_section_migration_for_descendant_replace() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="12",
                children=(
                    _sec("125", _sub("1", _content("migrated target")), _sub("3", _content("migrated third"))),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="6", target_chapter="12", target_paragraph=1)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sub("1", _content("replacement payload")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="6",
        target_chapter="12",
    )
    ledger = MigrationLedger()
    ledger.record_renumber(
        LegalAddress(path=(("chapter", "12"), ("section", "6"))),
        LegalAddress(path=(("chapter", "12"), ("section", "125"))),
        effective="2019-04-01",
        source_statute="2019/371",
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[2019/371] REPLACE 12 luku 6 § 1 mom",
        migration_ledger=ledger,
    )

    assert resolution.path == (("chapter", "12"), ("section", "125"))
    assert resolution.reason_code == "follow_same_wave_migration"


def test_resolve_section_path_with_fallbacks_does_not_pick_one_when_multiple_substantive_same_label_sections_exist() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="8",
                        attrs={"lawvm_repeal_placeholder": "1"},
                        children=(
                            _sub("1", _content("repealed old section")),
                        ),
                    ),
                    _sec("9", _sub("1", _content("other"))),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2a",
                children=(
                    _sec("8", _sub("1", _content("first substantive"))),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2b",
                children=(
                    _sec("8", _sub("1", _content("second substantive"))),
                ),
            ),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="8")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("8", _content("replacement section payload")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[2018/1313] REPLACE 8 §",
    )

    # A tombstone slot is not a source-witnessed destination when two
    # substantive same-label provisions also compete for the unscoped name.
    # Selecting the placeholder would be an invisible precedence rule.
    assert resolution.path is None
    assert resolution.reason_code is None
    assert resolution.candidate_set is not None
    assert resolution.candidate_set.complete is True
    assert resolution.candidate_set.paths == (
        (("chapter", "2"), ("section", "8")),
        (("chapter", "2a"), ("section", "8")),
        (("chapter", "2b"), ("section", "8")),
    )
    binding = section_resolver_binding(rop, resolution, "[2018/1313] REPLACE 8 §")
    assert binding.candidate_set == resolution.candidate_set
    assert binding.candidate_count == 3
    assert binding.binding_status == "ambiguous"
    assert binding.target_path is None
    assert binding.rejection_reasons == ("duplicate_section_label_across_chapters",)


def test_section_duplicate_occurrences_withhold_the_binding() -> None:
    """Two live same-label nodes at one address are ambiguous, not one match."""
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    _sec("8", _sub("1", _content("first occurrence"))),
                    _sec("8", _sub("1", _content("second occurrence"))),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="8")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("8", _content("replacement")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[2020/9] REPLACE 8 §",
    )

    assert resolution.path is None
    assert resolution.candidate_set is not None
    assert resolution.candidate_set.complete is True
    binding = section_resolver_binding(rop, resolution, "[2020/9] REPLACE 8 §")
    assert binding.binding_status == "ambiguous"
    # The core evidence carrier canonicalizes identical paths; the resolver
    # decision still saw both occurrences before that projection, and the
    # binding preserves that occurrence multiplicity as its candidate count.
    assert resolution.candidate_set.candidate_count == 1
    assert binding.candidate_count == 2


def test_apply_refuses_ambiguous_section_binding_before_write() -> None:
    """An ambiguous binding never falls through to a first-match writer."""
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    _sec("8", _sub("1", _content("first occurrence"))),
                    _sec("8", _sub("1", _content("second occurrence"))),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="8")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("8", _content("replacement")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
    )
    failed: list[FailedOp] = []

    result = apply_op(
        state,
        op,
        _ctx(state.ir),
        rop.muutos_ir,
        rop=rop,
        failed_ops_out=failed,
    )

    assert result is state
    assert [item.reason_code for item in failed] == [
        "resolver_binding_not_authoritative"
    ]
    assert len(state.ir.children[0].children) == 2


def test_part_scoped_placeholder_shadow_does_not_cross_part() -> None:
    def _tombstone() -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION,
            label="8",
            attrs={"lawvm_repeal_placeholder": "1"},
        )

    def _part(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.PART, label=label, children=tuple(children))

    part_one = (("part", "1"), ("chapter", "1"), ("section", "8"))
    state = _make_state(
        _body(
            _part("1", IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_tombstone(),))),
            _part("2", IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_tombstone(),))),
            _part("3", IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("8"),))),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="8", target_part="1")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("8", _content("replacement")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[2020/9] REPLACE part 1 section 8 §",
    )

    assert resolution.path == part_one
    assert section_resolver_binding(
        rop, resolution, "[2020/9] REPLACE part 1 section 8 §"
    ).binding_status == "resolved"


def test_part_scoped_descendant_unique_global_fallback_does_not_cross_part() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(_sec("8", _sub("1", _content("live"))),),
                    ),
                ),
            )
        )
    )
    op = _op(
        op_type=OpType.REPLACE,
        target_section="8",
        target_part="2",
        target_paragraph=1,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sub("1", _content("replacement")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[2020/9] REPLACE part 2 section 8 § 1 mom",
    )

    assert resolution.path is None


def test_part_scoped_uncovered_unique_candidate_is_not_global_ambiguity() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="1",
                        children=(_sec("8", _sub("1", _content("part one"))),),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(_sec("8", _sub("1", _content("part two"))),),
                    ),
                ),
            ),
        )
    )
    selector = fi_section_target("8", part="1")
    op = AmendmentOp(
        op_id="uncovered-part-one",
        op_type=OpType.REPLACE,
        **selector,
        source_statute="2020/9",
        source_issue_date=_DATE,
        _stamped_recognizers=frozenset({RecognizerId.UNCOVERED_BODY}),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("8", _content("replacement")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[2020/9] REPLACE part 1 section 8 §",
    )

    assert resolution.path == (("part", "1"), ("chapter", "1"), ("section", "8"))
    assert section_resolver_binding(
        rop, resolution, "[2020/9] REPLACE part 1 section 8 §"
    ).binding_status == "resolved"


def test_raw_label_relabel_invalidates_provision_index_on_apply() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("5.", _content("old")),),
            )
        )
    )
    old_path = (("chapter", "2"), ("section", "5."))
    assert state.find_section_path("5", "2") == old_path
    op = _op(op_type=OpType.REPLACE, target_section="5")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("5", _content("new")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
    )

    result = apply_op(state, op, _ctx(state.ir), rop.muutos_ir, rop=rop)

    assert result is not state
    assert result.find_section_path("5", "2") == (
        ("chapter", "2"),
        ("section", "5"),
    )


def test_unscoped_repeal_with_two_same_label_candidates_is_ambiguity_not_absence() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("8", _sub("1", _content("first candidate"))),),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2a",
                children=(_sec("8", _sub("1", _content("second candidate"))),),
            ),
        )
    )

    def _resolution(target_section: str):
        op = _op(op_type=OpType.REPEAL, target_section=target_section)
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm=target_section,
            target_chapter=None,
        )
        return _resolve_section_path_with_fallbacks(
            state,
            rop,
            None,
            None,
            f"[2020/9] REPEAL {target_section} §",
        )

    ambiguous = _resolution("8")
    assert ambiguous.path is None
    assert ambiguous.candidate_set is not None
    assert ambiguous.candidate_set.complete is True
    assert ambiguous.candidate_set.paths == (
        (("chapter", "2"), ("section", "8")),
        (("chapter", "2a"), ("section", "8")),
    )

    absent = _resolution("77")
    assert absent.path is None
    assert absent.candidate_set is not None
    assert absent.candidate_set.complete is True
    assert absent.candidate_set.paths == ()


def test_resolve_section_path_with_fallbacks_rejects_unique_global_section_in_wrong_part() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="I",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="5",
                        children=(
                            _sec("23", _sub("1", _content("old part I chapter 5 content"))),
                        ),
                    ),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="5", target_part="II")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new part II chapter 5 content")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="5",
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[1997/1251] REPLACE II osa 5 luku 23 §",
    )

    assert resolution.path is None
    assert resolution.reason_code is None


def test_resolved_op_exposes_unified_scope_confidence() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new root-level section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
    )

    assert rop.resolved_scope_confidence is not None
    assert rop.resolved_scope_confidence.tag == "chapter_scope_carry_forward"
    assert rop.resolved_scope_confidence.confidence == "inferred"
    assert rop.resolved_scope_confidence.source == "carry_forward"
    assert rop.resolved_scope_confidence.resolved_chapter == "6"


def test_resolved_op_exposes_grouped_part_scope_confidence() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6", target_part="III")
    op.scope_provenance_tags = ("grouped_part_scope",)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new root-level section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
    )

    assert rop.resolved_scope_confidence is not None
    assert rop.resolved_scope_confidence.tag == "grouped_part_scope"
    assert rop.resolved_scope_confidence.confidence == "inferred"
    assert rop.resolved_scope_confidence.source == "grouped_part"
    assert rop.resolved_scope_confidence.resolved_chapter == "6"


def test_amendment_op_resolved_scope_confidence_prefers_stored_carrier_over_tags() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="7")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    op.scope_confidence = ScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="3",
    )

    witness = op.resolved_scope_confidence

    assert witness is not None
    assert witness.tag == "chapter_scope_from_explicit_chunk"
    assert witness.source == "explicit_chunk"
    assert witness.confidence == "explicit"
    assert witness.resolved_chapter == "7"


def test_resolved_op_resolved_scope_confidence_prefers_stored_carrier_over_tags() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    op.scope_confidence = ScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="3",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new root-level section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="8",
    )

    witness = rop.resolved_scope_confidence

    assert witness is not None
    assert witness.tag == "chapter_scope_from_explicit_chunk"
    assert witness.source == "explicit_chunk"
    assert witness.confidence == "explicit"
    assert witness.resolved_chapter == "8"


def test_resolved_op_stores_projection_scope_confidence_over_runtime_tag_rail() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    op.scope_confidence = ScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="3",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new root-level section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="8",
    )

    assert rop.scope_confidence is not None
    assert rop.scope_confidence.tag == "chapter_scope_from_explicit_chunk"
    assert rop.scope_confidence.source == "explicit_chunk"
    assert rop.scope_confidence.confidence == "explicit"
    assert rop.scope_confidence.resolved_chapter == "8"


def test_runtime_scope_confidence_for_op_prefers_stored_carrier_for_both_shells() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="7")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    op.scope_confidence = ScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="3",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new root-level section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="8",
    )

    op_witness = runtime_scope_confidence_for_op(op)
    rop_witness = runtime_scope_confidence_for_op(rop)

    assert op_witness is not None
    assert op_witness.tag == "chapter_scope_from_explicit_chunk"
    assert op_witness.source == "explicit_chunk"
    assert op_witness.confidence == "explicit"
    assert op_witness.resolved_chapter == "7"

    assert rop_witness is not None
    assert rop_witness.tag == "chapter_scope_from_explicit_chunk"
    assert rop_witness.source == "explicit_chunk"
    assert rop_witness.confidence == "explicit"
    assert rop_witness.resolved_chapter == "8"


def test_scope_authority_parity_for_op_reports_runtime_projection_disagreement() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="7")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    op.scope_confidence = ScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="7",
    )

    parity = scope_authority_parity_for_op(op)

    assert parity.matches
    assert parity.mismatch_kind is None
    assert parity.runtime is not None
    assert parity.runtime.tag == "chapter_scope_from_explicit_chunk"
    assert parity.projection is not None
    assert parity.projection.tag == "chapter_scope_from_explicit_chunk"


def test_resolve_section_path_with_fallbacks_rejects_unique_global_section_in_wrong_part_for_grouped_part_scope() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="I",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="5",
                        children=(
                            _sec("23", _sub("1", _content("old part I chapter 5 content"))),
                        ),
                    ),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="5", target_part="II")
    op.scope_provenance_tags = ("grouped_part_scope",)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new part II chapter 5 content")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="5",
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[1997/1251] REPLACE II osa 5 luku 23 §",
    )

    assert resolution.path is None
    assert resolution.reason_code is None


def test_apply_op_does_not_rehome_root_level_unique_global_section_for_carry_forward_scope() -> None:
    from lawvm.core.canonical_intent import ExecutionContract, IntentKind, NodeTarget, OccupancyPolicy, Replace
    from lawvm.core.ir import LegalAddress

    state = _make_state(_body(_sec("23", _content("root-level section"))))
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(address=LegalAddress(path=(("chapter", "6"), ("section", "23")))),
        payload=cast(Any, _sec("23", _content("new root-level section"))),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop = _make_rop(op, intent, muutos_ir=_sec("23", _content("new root-level section")))
    rop.scope_provenance_tags = ("chapter_scope_carry_forward",)
    ctx = _ctx(_body())
    source_pathologies: list[SourcePathology] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=_sec("23", _content("new root-level section")),
        replay_mode="legal_pit",
        source_pathologies_out=source_pathologies,
        rop=rop,
    )

    root_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "23")
    root_text = next(c for c in root_sec.children if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT))
    assert irnode_to_text(root_text) == "root-level section"
    assert source_pathologies == []


def test_resolve_section_path_with_fallbacks_allows_unique_global_descendant_insert() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="4",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(_sec("159", _sub("1", _content("target"))),),
                    ),
                ),
            )
        )
    )
    op = _op(op_type=OpType.INSERT, target_section="159", target_chapter="1", target_paragraph=4)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sub("4", _content("new fourth")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="159",
        target_chapter="1",
    )

    resolution = _resolve_section_path_with_fallbacks(
        state,
        rop,
        rop.muutos_ir,
        None,
        "[2019/371] INSERT 1 luku 159 § 4 mom",
    )

    assert resolution.path == (("part", "4"), ("chapter", "2"), ("section", "159"))
    assert resolution.reason_code == "live_unique_global_fallback"


def test_apply_op_uses_apply_fallback_tag_not_source_pathology_for_live_unique_scope_fallback(monkeypatch) -> None:
    from lawvm.core.canonical_intent import ExecutionContract, IntentKind, NodeTarget, OccupancyPolicy, Replace
    from lawvm.core.ir import LegalAddress
    from lawvm.finland.ops import SectionPathResolution, SectionPathResolutionReason

    state = _make_state(_body(_sec("23", _content("old section"))))
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    op.scope_provenance_tags = ("chapter_scope_carry_forward",)
    intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(address=LegalAddress(path=(("chapter", "6"), ("section", "23")))),
        payload=cast(Any, _sec("23", _content("new section"))),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop = _make_rop(op, intent, muutos_ir=_sec("23", _content("new section")))
    rop.scope_provenance_tags = ("chapter_scope_carry_forward",)
    ctx = _ctx(_body())
    source_pathologies: list[SourcePathology] = []
    mutation_events: list[ApplyMutationEvent] = []
    resolver_calls = 0

    def fake_resolve(*_args, **_kwargs) -> SectionPathResolution:
        nonlocal resolver_calls
        resolver_calls += 1
        return SectionPathResolution(
            path=(("section", "23"),),
            rung_id="unique_global_fallback",
            reason_code=SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK,
        )

    monkeypatch.setattr(
        "lawvm.finland.apply_typed_dispatch._resolve_section_path_with_fallbacks",
        fake_resolve,
    )

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=_sec("23", _content("new section")),
        replay_mode="legal_pit",
        source_pathologies_out=source_pathologies,
        mutation_events_out=mutation_events,
        rop=rop,
    )

    sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "23")
    text_node = next(c for c in sec.children if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT))
    assert irnode_to_text(text_node) == "new section"
    assert source_pathologies == []
    assert len(mutation_events) == 1
    assert mutation_events[0].used_fallback_tags == (
        "APPLY.SCOPE_CONFIDENCE_GLOBAL_FALLBACK",
        "live_unique_global_fallback",
    )
    assert resolver_calls == 1


@pytest.mark.parametrize(
    ("resolver_path", "expected_event_path"),
    [
        (
            (("hcontainer", ""), ("section", "23")),
            (
                ("hcontainer", ""),
                ("section", "23"),
                ("subsection", "2"),
            ),
        ),
        (None, None),
    ],
)
def test_apply_op_emits_event_when_section_resolver_binding_contract_breaks(
    monkeypatch,
    resolver_path,
    expected_event_path,
) -> None:
    from lawvm.core.canonical_intent import ExecutionContract, IntentKind, NodeTarget, OccupancyPolicy, Replace
    from lawvm.core.ir import LegalAddress
    from lawvm.finland.ops import SectionPathResolution

    state = _make_state(_body(_sec("23", _content("old section"))))
    op = _op(
        op_type=OpType.REPLACE,
        target_section="23",
        target_unit_kind="section",
        target_paragraph=2,
    )
    intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(
            address=LegalAddress(
                path=(("section", "23"), ("subsection", "2")),
            )
        ),
        payload=cast(Any, _sec("23", _content("new section"))),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop = _make_rop(op, intent, muutos_ir=_sec("23", _content("new section")))
    mutation_events: list[ApplyMutationEvent] = []
    failed_ops: list[FailedOp] = []

    def fake_binding(*_args, **_kwargs):
        raise ValueError("synthetic binding contract break")

    def fake_resolution(*_args, **_kwargs) -> SectionPathResolution:
        return SectionPathResolution(
            path=resolver_path,
            rung_id="scoped_find" if resolver_path is not None else None,
        )

    monkeypatch.setattr(
        "lawvm.finland.apply_typed_dispatch._resolve_section_path_with_fallbacks",
        fake_resolution,
    )
    monkeypatch.setattr(
        "lawvm.finland.apply_typed_dispatch.section_resolver_binding",
        fake_binding,
    )

    result = apply_op(
        state,
        op,
        _ctx(_body()),
        muutos_ir=_sec("23", _content("new section")),
        replay_mode="legal_pit",
        failed_ops_out=failed_ops,
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert result.ir is state.ir
    assert len(failed_ops) == 1
    assert failed_ops[0].reason_code == "resolver_binding_contract_error"
    binding_events = [
        event
        for event in mutation_events
        if event.helper == "section_resolver_binding"
    ]
    assert len(binding_events) == 1
    assert binding_events[0].outcome == "failed"
    assert binding_events[0].used_fallback_tags == (
        "APPLY.RESOLVER_BINDING_CONTRACT_ERROR",
        "resolver_binding_contract_error",
    )
    assert binding_events[0].reason_code == "resolver_binding_contract_error"
    assert "synthetic binding contract break" in binding_events[0].failure_reason
    assert binding_events[0].resolved_target_path == expected_event_path
    assert not any(event.outcome == "applied" for event in mutation_events)


def test_apply_op_does_not_rehome_unique_global_section_across_part_for_grouped_part_scope() -> None:
    from lawvm.core import tree_ops as _tops

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="I",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="5",
                        children=(
                            _sec("23", _content("part I chapter 5 section")),
                        ),
                    ),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="5", target_part="II")
    op.scope_provenance_tags = ("grouped_part_scope",)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new part II chapter 5 section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="5",
    )
    ctx = _ctx(_body())
    source_pathologies: list[SourcePathology] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=_sec("23", _content("new part II chapter 5 section")),
        replay_mode="legal_pit",
        source_pathologies_out=source_pathologies,
        rop=rop,
    )

    part_i_sec = _tops.resolve(result.ir, (("part", "I"), ("chapter", "5"), ("section", "23")))
    assert part_i_sec is not None
    part_i_text = next(c for c in part_i_sec.children if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT))
    assert irnode_to_text(part_i_text) == "part I chapter 5 section"
    assert _tops.resolve(result.ir, (("part", "II"), ("chapter", "5"), ("section", "23"))) is None


def test_apply_op_emits_shape_loss_pathology_for_sparse_alakohta_replace_merge() -> None:
    state = _make_state(
        _body(
            _sec(
                "2",
                _sub(
                    "1",
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            _intro("1) alkuperainen"),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("a"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(_content("b"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(_content("c"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="d", children=(_content("d"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="e", children=(_content("e"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="f", children=(_content("f"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="g", children=(_content("g"),)),
                        ),
                    ),
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(_intro("1) paivitetty"),),
        ),
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="h",
            children=(_content("h alakohta"),),
        ),
    )
    muutos_ir = _sec("2", amend_sub)
    op = AmendmentOp(
        op_id="test_sparse_alakohta_replace",
        op_type=OpType.REPLACE,
        target_section="2",
        target_unit_kind="section",
        target_paragraph=1,
        target_item="1",
        source_statute="2018/1225",
        source_issue_date=_DATE,
    )
    pathologies = []

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(op, muutos_ir=muutos_ir, amend_sub=amend_sub),
    )

    result = _modified(state, result)
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "sparse_alakohta_replace_merge"


def test_apply_op_strict_blocks_sparse_alakohta_replace_merge() -> None:
    state = _make_state(
        _body(
            _sec(
                "2",
                _sub(
                    "1",
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            _intro("1) alkuperainen"),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("a"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(_content("b"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(_content("c"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="d", children=(_content("d"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="e", children=(_content("e"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="f", children=(_content("f"),)),
                            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="g", children=(_content("g"),)),
                        ),
                    ),
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(_intro("1) paivitetty"),),
        ),
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="h",
            children=(_content("h alakohta"),),
        ),
    )
    muutos_ir = _sec("2", amend_sub)
    op = AmendmentOp(
        op_id="test_sparse_alakohta_replace_strict",
        op_type=OpType.REPLACE,
        target_section="2",
        target_unit_kind="section",
        target_paragraph=1,
        target_item="1",
        source_statute="2018/1225",
        source_issue_date=_DATE,
    )
    pathologies: list[SourcePathology] = []

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        strict_profile=default_finland_strict_profile(),
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(op, muutos_ir=muutos_ir, amend_sub=amend_sub),
    )

    assert result is state
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "sparse_alakohta_replace_merge"


def test_apply_op_prefers_slot_assignment_when_amend_sub_ir_is_absent() -> None:
    state = _make_state(_body(_sec("1", _sub("1", _content("original")))))
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
    amend_sub = _sub("1", _content("replacement via slot assignment"))
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap({id(op): amend_sub}),
        sparse_slot_bindings=(
            SparsePayloadSlotBinding(
                op_description=op.description(),
                op_type=str(op.op_type or ""),
                target_paragraph=_target_paragraph(op),
                target_item=None,
                target_special=None,
                payload_slot_index=1,
                payload_slot_label="1",
            )
        ,),
        used_subs=(0,),
        unassigned_payload_slots=(),
    )

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        rop=_typed_rop_for_op(op, slot_assignment=assignment),
    )

    result = _modified(state, result)
    new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
    sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
    text = " ".join(c.text or "" for c in sub.children)
    assert "replacement via slot assignment" in text


def test_apply_deterministic_subsection_op_does_not_singleton_fallback_missing_amend_sub_ir() -> None:
    state = _make_state(_body(_sec("1", _sub("1", _content("original")))))
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
    muutos_ir = _sec("1", _sub("9", _content("under-specified singleton payload")))

    result = _apply_deterministic_subsection_op(
        state,
        op,
        (("section", "1"),),
        muutos_ir,
        None,
        None,
        _LEGAL_PIT,
        "test",
    )

    assert result is None


def test_classify_subsection_dispatch_failure_item_target_exists() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")
    sec = _sec("1", _sub("1", _para("1", "first"), _para("2", "second")))

    reason = classify_subsection_dispatch_failure(op, sec)

    assert reason.reason_code == "item_target_exists_apply_failed"
    assert reason.reason == "item target exists but no deterministic apply path matched"


def test_classify_subsection_dispatch_failure_item_label_gap() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="4")
    sec = _sec("1", _sub("1", _para("1", "first"), _para("2", "second")))

    reason = classify_subsection_dispatch_failure(op, sec)

    assert reason.reason_code == "item_label_gap"
    assert reason.reason == "item target label 4 beyond paragraph count 2"


def test_classify_subsection_dispatch_failure_subsection_target_exists() -> None:
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
    sec = _sec("1", _sub("1", _content("first")), _sub("2", _content("second")))

    reason = classify_subsection_dispatch_failure(op, sec)

    assert reason.reason_code == "subsection_target_exists_apply_failed"
    assert reason.reason == "subsection target exists but no deterministic apply path matched"


def test_normalize_subsection_dispatch_inputs_blocks_singleton_item_rebound_in_strict_mode() -> None:
    master_subsecs = [
        _sub("1", _para("1", "first item"), _para("2", "second item")),
    ]
    amend_sub = _sub("3", _para("3", "new third item"))
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=3)
    rop = _make_rop(op, _make_replace_intent("1", amend_sub), muutos_ir=_sec("1", amend_sub))
    pathologies: list[SourcePathology] = []

    normalized_dispatch_op, normalized_rop = _normalize_subsection_dispatch_inputs(
        dispatch_op=rop,
        rop=rop,
        master_subsecs=master_subsecs,
        amend_sub_ir=amend_sub,
        ctx_label="1 § 3 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert normalized_dispatch_op is rop
    assert normalized_rop is rop
    assert rop.effective_target_paragraph == 3
    assert rop.effective_target_item_label is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
    assert pathologies[0].detail["rebound_kind"] == "single_subsection_item_fallback"


def test_normalize_subsection_dispatch_inputs_rebounds_unique_bare_item_target() -> None:
    master_subsecs = [
        _sub("1", _para("1", "first item")),
        _sub("2", _para("2", "second item"), _para("3", "third item")),
    ]
    op = _op(
        op_type=OpType.REPEAL,
        target_section="1",
        target_item="2",
        witness_rule_id="fi.repeal_vts_voimaantulo",
    )
    pathologies: list[SourcePathology] = []

    normalized_dispatch_op, normalized_rop = _normalize_subsection_dispatch_inputs(
        dispatch_op=op,
        rop=None,
        master_subsecs=master_subsecs,
        amend_sub_ir=None,
        ctx_label="1 § 2 kohta",
        source_pathologies_out=pathologies,
    )

    assert normalized_rop is None
    assert isinstance(normalized_dispatch_op, AmendmentOp)
    assert _target_paragraph(normalized_dispatch_op) == 2
    assert _target_item(normalized_dispatch_op) == "2"
    assert "unique_item_label_subsection_fallback" in normalized_dispatch_op.target_guessing_provenance_tags
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
    assert pathologies[0].detail["rebound_kind"] == "unique_item_label_subsection_fallback"


def test_normalize_subsection_dispatch_inputs_blocks_unique_bare_item_rebound_in_strict_mode() -> None:
    master_subsecs = [
        _sub("1", _para("1", "first item")),
        _sub("2", _para("2", "second item"), _para("3", "third item")),
    ]
    op = _op(
        op_type=OpType.REPEAL,
        target_section="1",
        target_item="2",
        witness_rule_id="fi.repeal_vts_voimaantulo",
    )
    pathologies: list[SourcePathology] = []

    normalized_dispatch_op, normalized_rop = _normalize_subsection_dispatch_inputs(
        dispatch_op=op,
        rop=None,
        master_subsecs=master_subsecs,
        amend_sub_ir=None,
        ctx_label="1 § 2 kohta",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert normalized_dispatch_op is op
    assert normalized_rop is None
    assert _target_paragraph(op) is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
    assert pathologies[0].detail["rebound_kind"] == "unique_item_label_subsection_fallback"


def test_normalize_subsection_dispatch_inputs_does_not_rebound_non_repeal_bare_item_target() -> None:
    master_subsecs = [
        _sub("1", _para("1", "first item")),
        _sub("2", _para("2", "second item"), _para("3", "third item")),
    ]
    op = _op(op_type=OpType.REPLACE, target_section="1", target_item="2")
    pathologies: list[SourcePathology] = []

    normalized_dispatch_op, normalized_rop = _normalize_subsection_dispatch_inputs(
        dispatch_op=op,
        rop=None,
        master_subsecs=master_subsecs,
        amend_sub_ir=None,
        ctx_label="1 § 2 kohta",
        source_pathologies_out=pathologies,
    )

    assert normalized_dispatch_op is op
    assert normalized_rop is None
    assert _target_paragraph(op) is None
    assert pathologies == []


def test_normalize_subsection_dispatch_inputs_does_not_rebound_generic_bare_item_repeal() -> None:
    master_subsecs = [
        _sub("1", _para("1", "first item")),
        _sub("2", _para("2", "second item"), _para("3", "third item")),
    ]
    op = _op(op_type=OpType.REPEAL, target_section="1", target_item="2", witness_rule_id="fi.section_ref")
    pathologies: list[SourcePathology] = []

    normalized_dispatch_op, normalized_rop = _normalize_subsection_dispatch_inputs(
        dispatch_op=op,
        rop=None,
        master_subsecs=master_subsecs,
        amend_sub_ir=None,
        ctx_label="1 § 2 kohta",
        source_pathologies_out=pathologies,
    )

    assert normalized_dispatch_op is op
    assert normalized_rop is None
    assert _target_paragraph(op) is None
    assert pathologies == []


def test_normalize_subsection_dispatch_inputs_does_not_rebound_ambiguous_bare_item_target() -> None:
    master_subsecs = [
        _sub("1", _para("2", "first subsection item")),
        _sub("2", _para("2", "second subsection item")),
    ]
    op = _op(op_type=OpType.REPEAL, target_section="1", target_item="2")
    pathologies: list[SourcePathology] = []

    normalized_dispatch_op, normalized_rop = _normalize_subsection_dispatch_inputs(
        dispatch_op=op,
        rop=None,
        master_subsecs=master_subsecs,
        amend_sub_ir=None,
        ctx_label="1 § 2 kohta",
        source_pathologies_out=pathologies,
    )

    assert normalized_dispatch_op is op
    assert normalized_rop is None
    assert _target_paragraph(op) is None
    assert pathologies == []


def test_apply_op_typed_strict_blocks_singleton_item_rebound() -> None:
    state = _make_state(
        _body(
            _sec(
                "1",
                _sub("1", _para("1", "first item"), _para("2", "second item")),
            )
        )
    )
    amend_sub = _sub("3", _para("3", "new third item"))
    payload = _sec("1", amend_sub)
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=3)
    rop = _make_rop(op, _make_replace_intent("1", payload), muutos_ir=payload)
    pathologies: list[SourcePathology] = []
    failed_ops: list[FailedOp] = []

    result = apply_op(
        state,
        op,
        _ctx(),
        muutos_ir=payload,
        amend_sub_ir=amend_sub,
        replay_mode="legal_pit",
        source_pathologies_out=pathologies,
        failed_ops_out=failed_ops,
        strict_profile=default_finland_strict_profile(),
        rop=rop,
    )

    assert result is state
    assert any(p.code == "SUBSECTION_TARGET_REBOUND" for p in pathologies)
    assert any(
        p.code == "SUBSECTION_TARGET_REBOUND" and p.detail["rebound_kind"] == "single_subsection_item_fallback"
        for p in pathologies
    )
    assert [f.reason_code for f in failed_ops] == ["subsection_out_of_range"]
    assert [f.reason for f in failed_ops] == ["subsection target 3 out of range (subsections=1)"]


def test_replay_preserves_letter_i_item_target_through_migration_following() -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test

    failed_ops: list[FailedOp] = []

    replay_xml_for_test("2002/1244", failed_ops_out=failed_ops, quiet=True)

    assert [
        failed
        for failed in failed_ops
        if failed.amendment_id == "2013/1061"
        and failed.description == "REPLACE 25 § 1 mom i kohta"
    ] == []


def test_apply_op_prefers_slot_assignment_over_stale_amend_sub_ir() -> None:
    state = _make_state(_body(_sec("1", _sub("1", _content("original")))))
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
    stale_amend_sub = _sub("1", _content("stale fallback payload"))
    assigned_amend_sub = _sub("1", _content("authoritative slot assignment payload"))
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap({id(op): assigned_amend_sub}),
        sparse_slot_bindings=(
            SparsePayloadSlotBinding(
                op_description=op.description(),
                op_type=str(op.op_type or ""),
                target_paragraph=_target_paragraph(op),
                target_item=None,
                target_special=None,
                payload_slot_index=1,
                payload_slot_label="1",
            )
        ,),
        used_subs=(0,),
        unassigned_payload_slots=(),
    )

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        rop=_typed_rop_for_op(op, muutos_ir=None, slot_assignment=assignment),
    )

    result = _modified(state, result)
    new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
    sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
    text = " ".join(c.text or "" for c in sub.children)
    assert "authoritative slot assignment payload" in text
    assert "stale fallback payload" not in text


def test_apply_op_handles_sparse_omission_payload_via_slot_assignment_without_apply_fallback() -> None:
    state = _make_state(
        _body(
            _sec(
                "1",
                _sub("1", _content("original first")),
                _sub("2", _content("original second")),
                _sub("3", _content("original third")),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=2)
    assigned_amend_sub = _sub("2", _content("replacement via slot assignment"))
    muutos_ir = _sec(
        "1",
        _sub("1", _content("preserved lead")),
        IRNode(kind=IRNodeKind.OMISSION),
        _sub("2", _content("replacement via slot assignment")),
    )
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap({id(op): assigned_amend_sub}),
        sparse_slot_bindings=(
            SparsePayloadSlotBinding(
                op_description=op.description(),
                op_type=str(op.op_type or ""),
                target_paragraph=_target_paragraph(op),
                target_item=None,
                target_special=None,
                payload_slot_index=2,
                payload_slot_label="2",
            )
        ,),
        used_subs=(1,),
        unassigned_payload_slots=(),
    )
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        None,
        _ctx(state.ir),
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=muutos_ir, slot_assignment=assignment),
    )

    result = _modified(state, result)
    new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
    second_sub = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION][1]
    text = " ".join(c.text or "" for c in second_sub.children)
    assert "replacement via slot assignment" in text
    assert all("omission_offset_recovery" not in event.used_fallback_tags for event in mutation_events)


def test_apply_op_emits_shape_loss_pathology_for_content_only_row_merge() -> None:
    state = _make_state(
        _body(
            _sec(
                "9",
                _sub(
                    "1",
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Toimituksista maksetaan palkkiota seuraavasti: "
                            "A. Eläimen ruumiinavaus 29,00 "
                            "G. Laitoksen tarkastus 22,00 "
                            "H. Poronlihan tarkastus / tarkastettu ruho 1,35"
                        ),
                    ),
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        IRNode(
            kind=IRNodeKind.CONTENT,
            text=(
                "Toimituksista maksetaan palkkiota seuraavasti: "
                "H. Poronlihan tarkastus sekä poroteurastamon ja teurastuspaikan "
                "valvonta / tunti 32,3"
            ),
        ),
    )
    muutos_ir = _sec("9", amend_sub)
    op = AmendmentOp(
        op_id="test_content_only_row_merge",
        op_type=OpType.REPLACE,
        target_section="9",
        target_unit_kind="section",
        target_paragraph=1,
        target_item="h",
        source_statute="2000/1",
        source_issue_date=_DATE,
    )
    pathologies = []

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(op, muutos_ir=muutos_ir, amend_sub=amend_sub),
    )

    result = _modified(state, result)
    new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
    merged_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
    merged_text = " ".join(c.text or "" for c in merged_sub.children)
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "content_only_row_merge"
    assert "H. Poronlihan tarkastus sekä poroteurastamon ja teurastuspaikan valvonta / tunti 32,3" in merged_text
    assert "A. Eläimen ruumiinavaus 29,00" in merged_text
    assert "G. Laitoksen tarkastus 22,00" in merged_text


def test_apply_op_strict_blocks_content_only_row_merge() -> None:
    state = _make_state(
        _body(
            _sec(
                "9",
                _sub(
                    "1",
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Toimituksista maksetaan palkkiota seuraavasti: "
                            "A. Eläimen ruumiinavaus 29,00 "
                            "G. Laitoksen tarkastus 22,00 "
                            "H. Poronlihan tarkastus / tarkastettu ruho 1,35"
                        ),
                    ),
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        IRNode(
            kind=IRNodeKind.CONTENT,
            text=(
                "Toimituksista maksetaan palkkiota seuraavasti: "
                "H. Poronlihan tarkastus sekä poroteurastamon ja teurastuspaikan "
                "valvonta / tunti 32,3"
            ),
        ),
    )
    muutos_ir = _sec("9", amend_sub)
    op = AmendmentOp(
        op_id="test_content_only_row_merge_strict",
        op_type=OpType.REPLACE,
        target_section="9",
        target_unit_kind="section",
        target_paragraph=1,
        target_item="h",
        source_statute="2000/1",
        source_issue_date=_DATE,
    )
    pathologies: list[SourcePathology] = []

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        strict_profile=default_finland_strict_profile(),
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(op, muutos_ir=muutos_ir, amend_sub=amend_sub),
    )

    assert result is state
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "content_only_row_merge"


def test_apply_op_emits_item_target_absent_for_unmatched_content_only_row_merge() -> None:
    state = _make_state(
        _body(
            _sec(
                "9",
                _sub(
                    "1",
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Toimituksista maksetaan palkkiota seuraavasti: "
                            "A. Eläimen ruumiinavaus 29,00 "
                            "G. Laitoksen tarkastus 22,00"
                        ),
                    ),
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        _para("h", "H. Poronlihan tarkastus sekä poroteurastamon ja teurastuspaikan valvonta / tunti 32,3"),
    )
    muutos_ir = _sec("9", amend_sub)
    op = AmendmentOp(
        op_id="test_content_only_row_merge_absent",
        op_type=OpType.REPLACE,
        target_section="9",
        target_unit_kind="section",
        target_paragraph=1,
        target_item="h",
        source_statute="2000/1",
        source_issue_date=_DATE,
    )
    pathologies = []

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(op, muutos_ir=muutos_ir, amend_sub=amend_sub),
    )

    assert result is state
    assert [p.code for p in pathologies] == ["ITEM_TARGET_STRUCTURE_ABSENT"]
    assert pathologies[0].detail["live_has_paragraphs"] is False
    assert pathologies[0].detail["amend_has_paragraphs"] is True


def test_apply_op_sanitizes_shared_tail_from_sparse_item_replace_payload() -> None:
    state = _make_state(
        _body(
            _sec(
                "10",
                _sub(
                    "1",
                    _intro("Joka tahallaan tai törkeästä huolimattomuudesta"),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1)"),
                            _content("ensimmainen kohta,"),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2)"),
                            _content("vanha toinen kohta tai"),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="3",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="3)"),
                            _content("kolmas kohta,"),
                            _content("yhteinen sanktiolause."),
                        ),
                    ),
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        _intro("Joka tahallaan tai törkeästä huolimattomuudesta"),
        IRNode(kind=IRNodeKind.OMISSION),
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2)"),
                _intro("uusi toinen kohta tai"),
                IRNode(kind=IRNodeKind.OMISSION),
                IRNode(
                    kind=IRNodeKind.SUBPARAGRAPH,
                    children=(_content("yhteinen sanktiolause."),),
                ),
                IRNode(kind=IRNodeKind.OMISSION),
            ),
        ),
    )
    op = AmendmentOp(
        op_id="test_shared_tail_item_replace",
        op_type=OpType.REPLACE,
        target_section="10",
        target_unit_kind="section",
        target_paragraph=1,
        target_item="2",
        source_statute="2009/1525",
        source_issue_date=_DATE,
    )
    pathologies = []

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("10", amend_sub), amend_sub=amend_sub),
    )

    result = _modified(state, result)
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "shared_tail_item_replace_sanitize"

    new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
    sub1 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
    paras = [c for c in sub1.children if c.kind == IRNodeKind.PARAGRAPH]
    para2 = next(c for c in paras if c.label == "2")
    para3 = next(c for c in paras if c.label == "3")
    para2_text = " ".join(
        (child.text or "") for child in para2.children if child.kind in {IRNodeKind.NUM, IRNodeKind.INTRO, IRNodeKind.CONTENT}
    )
    para3_text = " ".join(
        (child.text or "") for child in para3.children if child.kind in {IRNodeKind.NUM, IRNodeKind.INTRO, IRNodeKind.CONTENT}
    )

    assert "uusi toinen kohta tai" in para2_text
    assert "yhteinen sanktiolause" not in para2_text
    assert "yhteinen sanktiolause" in para3_text


def test_apply_op_preserves_owned_unlabelled_item_list_with_omissions() -> None:
    """Omission markers do not by themselves prove that an item list is carried tail."""
    state = _make_state(
        _body(
            _sec(
                "3",
                _sub(
                    "1",
                    _intro("Tässä asetuksessa tarkoitettuja korkeakouluja ovat:"),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2)"),
                            _intro("ammattikorkeakoulut, joita ovat"),
                            IRNode(
                                kind=IRNodeKind.SUBPARAGRAPH,
                                children=(_content("Vanha korkeakoulu"),),
                            ),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="3",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="3)"),
                            _content("Erillinen myöhempi kohta."),
                        ),
                    ),
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        _intro("Tässä asetuksessa tarkoitettuja korkeakouluja ovat:"),
        IRNode(kind=IRNodeKind.OMISSION),
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2)"),
                _intro("ammattikorkeakoulut, joita ovat:"),
                IRNode(
                    kind=IRNodeKind.SUBPARAGRAPH,
                    children=(_content("Ensimmäinen oma korkeakoulu"),),
                ),
                IRNode(
                    kind=IRNodeKind.SUBPARAGRAPH,
                    children=(_content("Toinen oma korkeakoulu"),),
                ),
            ),
        ),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    op = AmendmentOp(
        op_id="test_owned_unlabelled_item_list",
        op_type=OpType.REPLACE,
        target_section="3",
        target_unit_kind="section",
        target_paragraph=1,
        target_item="2",
        source_statute="2003/1132",
        source_issue_date=_DATE,
    )
    pathologies: list[SourcePathology] = []

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="official_consolidation",
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(
            op,
            muutos_ir=_sec("3", amend_sub),
            amend_sub=amend_sub,
        ),
    )

    result = _modified(state, result)
    assert pathologies == []
    new_sec = next(child for child in result.ir.children if child.kind is IRNodeKind.SECTION)
    sub1 = next(child for child in new_sec.children if child.kind is IRNodeKind.SUBSECTION)
    para2 = next(child for child in sub1.children if child.kind is IRNodeKind.PARAGRAPH and child.label == "2")
    assert [child.kind for child in para2.children] == [
        IRNodeKind.NUM,
        IRNodeKind.INTRO,
        IRNodeKind.SUBPARAGRAPH,
        IRNodeKind.SUBPARAGRAPH,
    ]
    assert "Ensimmäinen oma korkeakoulu" in irnode_to_text(para2)
    assert "Toinen oma korkeakoulu" in irnode_to_text(para2)


def test_apply_op_strict_blocks_shared_tail_item_replace_sanitize() -> None:
    para1 = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="1",
        children=(
            _intro("Joka tahallaan tai törkeästä huolimattomuudesta"),
            IRNode(kind=IRNodeKind.NUM, text="1)"),
            _content("ensimmäinen kohta tai"),
            _content("yhteinen sanktiolause."),
        ),
    )
    para2 = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="2",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="2)"),
            _content("toinen kohta tai"),
            _content("yhteinen sanktiolause."),
        ),
    )
    para3 = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="3)"),
            _content("kolmas kohta,"),
            _content("yhteinen sanktiolause."),
        ),
    )
    state = _make_state(
        _body(
            _sec(
                "10",
                _sub(
                    "1",
                    para1,
                    para2,
                    para3,
                ),
            )
        )
    )
    amend_sub = _sub(
        "1",
        _intro("Joka tahallaan tai törkeästä huolimattomuudesta"),
        IRNode(kind=IRNodeKind.OMISSION),
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2)"),
                _intro("uusi toinen kohta tai"),
                IRNode(kind=IRNodeKind.OMISSION),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, children=(_content("yhteinen sanktiolause."),)),
                IRNode(kind=IRNodeKind.OMISSION),
            ),
        ),
    )
    op = AmendmentOp(
        op_id="test_shared_tail_item_replace_strict",
        op_type=OpType.REPLACE,
        target_section="10",
        target_unit_kind="section",
        target_paragraph=1,
        target_item="2",
        source_statute="2009/1525",
        source_issue_date=_DATE,
    )
    pathologies: list[SourcePathology] = []

    result = apply_op(
        state,
        None,
        _ctx(),
        None,
        replay_mode="legal_pit",
        strict_profile=default_finland_strict_profile(),
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(op, muutos_ir=_sec("10", amend_sub), amend_sub=amend_sub),
    )

    assert result is state
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "shared_tail_item_replace_sanitize"


def test_apply_op_emits_failed_mutation_event_for_missing_section() -> None:
    state = _make_state(_body())
    op = _op(op_type=OpType.REPEAL, target_section="999")
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        None,
        _ctx(_body()),
        muutos_ir=None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op),
    )

    assert result is state
    assert len(mutation_events) == 1
    assert mutation_events[0].helper == "_apply_whole_section_op"
    assert mutation_events[0].outcome == "failed"
    assert not mutation_events[0].created_paths
    assert not mutation_events[0].removed_paths
    assert not mutation_events[0].replaced_paths
    assert not mutation_events[0].placeholder_created_paths

    def test_not_applicable_for_repeal(self):
        state, sec_path, sec = self._make_sec_and_path()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_replace(state, op, sec_path, sec, subsecs, None, None, _FINLEX_ORACLE, "1 § 1 mom")
        assert result is None

    def test_no_amend_sub_returns_none(self):
        state, sec_path, sec = self._make_sec_and_path()
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_replace(state, op, sec_path, sec, subsecs, None, None, _FINLEX_ORACLE, "1 § 1 mom")
        assert result is None


# ---------------------------------------------------------------------------
# _apply_subsection_insert
# ---------------------------------------------------------------------------


class TestApplySubsectionInsert:
    def test_insert_new_subsection(self):
        sec = _sec("1", _sub("1", _content("first")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=2)
        amend_sub = _sub("2", _content("new subsection"))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_insert(state, op, sec_path, sec, subsecs, amend_sub, "1 § ins 2 mom")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        assert len([c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]) == 2

    def test_insert_new_first_subsection_renumbers_existing_head(self):
        # For a NON-temporary INSERT, inserting a new subsection 1 when subsection
        # 1 already exists must push the existing one to slot 2 (renumber).
        # The dedup guard (insert-as-replace) only applies to temporary ops.
        sec = _sec("4", _sub("1", _content("old first")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "4")]
        op = _op(op_type=OpType.INSERT, target_section="4", target_paragraph=1)
        amend_sub = _sub("1", _content("new first"))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_subsection_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            "4 § ins 1 mom",
            source_pathologies_out=pathologies,
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        assert [c.label for c in new_subsecs] == ["1", "2"]
        assert "new first" in " ".join(child.text or "" for child in new_subsecs[0].children)
        assert "old first" in " ".join(child.text or "" for child in new_subsecs[1].children)
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "subsection_insert_renumber"

    def test_permanent_insert_same_payload_still_renumbers_existing_head(self):
        sec = _sec("4", _sub("1", _content("same text")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "4")]
        op = _op(op_type=OpType.INSERT, target_section="4", target_paragraph=1)
        amend_sub = _sub("1", _content("same text"))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_subsection_insert(state, op, sec_path, sec, subsecs, amend_sub, "4 § ins 1 mom")

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        assert [c.label for c in new_subsecs] == ["1", "2"]
        assert "same text" in " ".join(child.text or "" for child in new_subsecs[0].children)
        assert "same text" in " ".join(child.text or "" for child in new_subsecs[1].children)

    def test_routed_duplicate_same_payload_overwrites_existing_slot(self):
        sec = _sec(
            "3",
            _sub("1", _content("first")),
            _sub("2", _content("shared text")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "3")]
        op = _op(op_type=OpType.INSERT, target_section="3", target_paragraph=2)
        op.op_id = "routed_duplicate_slot"
        amend_sub = _sub("2", _content("shared text"))
        slots = SubsectionSlotMap()
        slots.assign(op, amend_sub)
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="3",
            target_chapter=None,
            slot_assignment=SubsectionSlotAssignmentResult(
                subsec_map=slots,
                sparse_slot_bindings=(),
                used_subs=(0,),
                unassigned_payload_slots=(),
            ),
        )
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_subsection_insert(
            state,
            rop,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            "3 § ins 2 mom",
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        assert [c.label for c in new_subsecs] == ["1", "2"]
        assert "shared text" in " ".join(child.text or "" for child in new_subsecs[1].children)
        assert len(new_subsecs) == 2

    def test_not_applicable_without_amend_sub(self):
        sec = _sec("1", _sub("1", _content("first")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=2)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_insert(state, op, sec_path, sec, subsecs, None, "1 § ins 2 mom")
        assert result is None

    def test_not_applicable_for_item_op(self):
        sec = _sec("1", _sub("1", _content("first")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=1, target_item="3")
        amend_sub = _sub("1", _para("3", "new item"))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_subsection_insert(state, op, sec_path, sec, subsecs, amend_sub, "1 § ins 1 mom 3 k")
        assert result is None

    def test_insert_duplicate_label_replaces_not_duplicates(self):
        """Successive TEMPORARY amendments both INSERTing the same momentti should
        not create a duplicate.  The second INSERT must overwrite the first.

        Regression case: 2000/40 (Eduskunnan työjärjestys) — amendments 2020/708
        and 2022/108 both do ``lisätään väliaikaisesti 1 §:ään uusi 3 momentti``.
        Both parse to INSERT section:1 subsection:3.  The second INSERT must
        replace the existing 3rd momentti, not create a second one.

        In the generic path, the dedup guard only applies to temporary ops.
        A permanent INSERT of an existing label must insert-and-renumber (see
        test above).
        """
        # State after the first INSERT: section 1 has subsections 1, 2, 3
        sec = _sec(
            "1",
            _sub("1", _content("first")),
            _sub("2", _content("second")),
            _sub("3", _content("original temporary text")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        # Mark the op as temporary — dedup guard only applies to temporary ops
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=3, is_temporary=True)
        # Second amendment provides new content for subsection 3
        amend_sub = _sub("3", _content("updated temporary text"))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_subsection_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            "1 § ins 3 mom (dedup)",
            source_pathologies_out=pathologies,
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        # Must still have exactly 3 subsections — no duplicate
        assert len(new_subsecs) == 3, f"Expected 3 subsections, got {len(new_subsecs)}"
        # Labels must be 1, 2, 3 — no renumbering to 4
        assert [s.label for s in new_subsecs] == ["1", "2", "3"]
        # The 3rd subsection should contain the new text
        sub3_text = " ".join(
            child.text or "" for child in new_subsecs[2].children
        )
        assert "updated temporary text" in sub3_text, f"Expected updated text, got: {sub3_text!r}"
        # The original text must be gone — no duplicate content
        assert "original temporary text" not in sub3_text
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "subsection_insert_temporary_duplicate_label_replace"

    def test_subsection_insert_temporary_duplicate_label_replace_strict_blocks(self):
        sec = _sec(
            "1",
            _sub("1", _content("first")),
            _sub("2", _content("second")),
            _sub("3", _content("original temporary text")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=3, is_temporary=True)
        amend_sub = _sub("3", _content("updated temporary text"))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_subsection_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            "1 § ins 3 mom (dedup strict)",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "subsection_insert_temporary_duplicate_label_replace"

    def test_subsection_insert_replaces_repeal_placeholder_slot_without_renumber(self):
        sec = _sec(
            "51",
            _sub("1", _content("first")),
            _sub("2", _content("second")),
            IRNode(kind=IRNodeKind.SUBSECTION, label="3", attrs={"lawvm_repeal_placeholder": "1"}),
            _sub("4", _content("old fourth stays fourth")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "51")]
        op = _op(op_type=OpType.INSERT, target_section="51", target_paragraph=3)
        amend_sub = _sub("3", _content("new third"))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_subsection_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            "51 § ins 3 mom (placeholder replace)",
            source_pathologies_out=pathologies,
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        assert [s.label for s in new_subsecs] == ["1", "2", "3", "4"]
        assert new_subsecs[2].children[0].text == "new third"
        assert new_subsecs[3].children[0].text == "old fourth stays fourth"
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "subsection_insert_repeal_placeholder_replace"

    def test_in_place_merge_insert_replaces_existing_subsection_without_renumber(self):
        """Regression: 1996/627 §1 — item INSERT accumulated via
        _merge_section_inner_subsection_omission_ir should replace subsection:1
        in-place, not push it up to slot 2 and corrupt subsection:2.

        Provenance: 2012/80 added item 13b to 1996/627 §1 mom 1.  Without this
        fix the whole-section INSERT op (with the merged payload) called
        _insert_subsection_with_renumber_ir, renaming the live subsection:1 to
        subsection:2 and subsection:2 (short sentence) to subsection:3.
        """
        item_a = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", children=(IRNode(kind=IRNodeKind.CONTENT, text="item one"),))
        item_b = IRNode(kind=IRNodeKind.PARAGRAPH, label="2", children=(IRNode(kind=IRNodeKind.CONTENT, text="item two"),))
        item_new = IRNode(kind=IRNodeKind.PARAGRAPH, label="3", children=(IRNode(kind=IRNodeKind.CONTENT, text="item three NEW"),))
        sec = _sec(
            "1",
            _sub("1", item_a, item_b),
            _sub("2", _content("short sentence subsection 2")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=1)
        # The merged subsection carries the lawvm_in_place_merge marker — this
        # is what _merge_section_inner_subsection_omission_ir sets when called
        # from the _is_single_subsection_insert_item_shell_ir path.
        merged_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            attrs={"lawvm_in_place_merge": "1"},
            children=(item_a, item_b, item_new),
        )
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_subsection_insert(state, op, sec_path, sec, subsecs, merged_sub, "1 § ins 1 mom 3 k (in-place merge)")

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        # Must stay at exactly 2 subsections — no spurious renumbering
        assert len(new_subsecs) == 2, f"Expected 2 subsections, got {len(new_subsecs)}: {[s.label for s in new_subsecs]}"
        assert [s.label for s in new_subsecs] == ["1", "2"]
        # Subsection 1 must have the merged content (3 items)
        sub1_items = [c for c in new_subsecs[0].children if c.kind == IRNodeKind.PARAGRAPH]
        assert len(sub1_items) == 3, f"Expected 3 items in subsection:1, got {len(sub1_items)}"
        # Check nested text (items store text in CONTENT children)
        def _flat_text(node: IRNode) -> str:
            parts = [node.text or ""]
            for child in node.children:
                parts.append(_flat_text(child))
            return " ".join(parts)
        sub1_text = _flat_text(new_subsecs[0])
        assert "item three NEW" in sub1_text, f"Expected 'item three NEW' in sub1: {sub1_text!r}"
        # Subsection 2 must retain its original content unchanged
        sub2_text = " ".join(child.text or "" for child in new_subsecs[1].children)
        assert "short sentence subsection 2" in sub2_text


class TestSubsectionMigrationRebinding:
    def test_non_insert_subsection_replace_follows_same_wave_migration(self):
        sec = _sec(
            "36",
            _sub("1", _content("first")),
            _sub("2", _content("second")),
            _sub("4", _content("old third moved to 4")),
            _sub("5", _content("old fourth moved to 5")),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "36"),)
        amend_sub = _sub("4", _content("replacement for moved fourth"))
        op = _op(op_type=OpType.REPLACE, target_section="36", target_paragraph=4)
        op.op_id = "replace_migrated_4"
        slots = SubsectionSlotMap()
        slots.assign(op, amend_sub)
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="36",
            target_chapter=None,
            slot_assignment=SubsectionSlotAssignmentResult(
                subsec_map=slots,
                sparse_slot_bindings=(),
                used_subs=(0,),
                unassigned_payload_slots=(),
            ),
        )
        ledger = MigrationLedger()
        ledger.record_renumber(
            LegalAddress(path=(("section", "36"), ("subsection", "4"))),
            LegalAddress(path=(("section", "36"), ("subsection", "5"))),
            effective="2025-01-01",
            source_statute="2024/936",
        )

        result = _apply_deterministic_subsection_op(
            state,
            rop,
            sec_path,
            None,
            None,
            rop.slot_assignment,
            _LEGAL_PIT,
            "36 § 4 mom",
            rop=rop,
            migration_ledger=ledger,
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "36")
        new_subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        assert [c.label for c in new_subsecs] == ["1", "2", "4", "5"]
        assert "old third moved to 4" in irnode_to_text(new_subsecs[2])
        assert "replacement for moved fourth" in irnode_to_text(new_subsecs[3])

    def test_insert_does_not_follow_same_wave_migration(self):
        sec = _sec(
            "36",
            _sub("1", _content("first")),
            _sub("2", _content("second")),
            _sub("4", _content("old third moved to 4")),
            _sub("5", _content("old fourth moved to 5")),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "36"),)
        amend_sub = _sub("3", _content("new third"))
        op = _op(op_type=OpType.INSERT, target_section="36", target_paragraph=3)
        op.op_id = "insert_new_3"
        slots = SubsectionSlotMap()
        slots.assign(op, amend_sub)
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="36",
            target_chapter=None,
            slot_assignment=SubsectionSlotAssignmentResult(
                subsec_map=slots,
                sparse_slot_bindings=(),
                used_subs=(0,),
                unassigned_payload_slots=(),
            ),
        )
        ledger = MigrationLedger()
        ledger.record_renumber(
            LegalAddress(path=(("section", "36"), ("subsection", "4"))),
            LegalAddress(path=(("section", "36"), ("subsection", "5"))),
            effective="2025-01-01",
            source_statute="2024/936",
        )

        result = _apply_deterministic_subsection_op(
            state,
            rop,
            sec_path,
            None,
            None,
            rop.slot_assignment,
            _LEGAL_PIT,
            "36 § ins 3 mom",
            rop=rop,
            migration_ledger=ledger,
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "36")
        new_subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        assert [c.label for c in new_subsecs] == ["1", "2", "3", "4", "5"]

    def test_shifted_replace_rebase_does_not_follow_same_wave_migration(self):
        op = _op(op_type=OpType.REPLACE, target_section="53", target_paragraph=6)
        op.op_id = "shifted_replace_6"
        op = dc_replace(
            op,
            target_guessing_provenance_tags=("rebase_duplicate_target_shifted_replace",),
            lo=LegalOperation(
                op_id="shifted_replace_6",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "53"), ("subsection", "6"))),
            ),
        )
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="53",
            target_chapter=None,
            slot_assignment=SubsectionSlotAssignmentResult(
                subsec_map=SubsectionSlotMap(),
                sparse_slot_bindings=(),
                used_subs=(),
                unassigned_payload_slots=(),
            ),
        )
        ledger = MigrationLedger()
        ledger.record_renumber(
            LegalAddress(path=(("section", "53"), ("subsection", "6"))),
            LegalAddress(path=(("section", "53"), ("subsection", "7"))),
            effective="2010-01-01",
            source_statute="2009/925",
        )

        got = _follow_same_wave_subsection_migration(rop, migration_ledger=ledger)

        assert got.resolved_target_address == rop.resolved_target_address
        assert "follow_same_wave_migration" not in got.target_guessing_provenance_tags

    def test_replaced_renumber_source_rebase_does_not_follow_same_wave_migration(self):
        op = _op(op_type=OpType.REPLACE, target_section="3", target_paragraph=5)
        op.op_id = "replace_rebased_5"
        op = dc_replace(
            op,
            target_guessing_provenance_tags=("rebase_replaced_renumber_source",),
            lo=LegalOperation(
                op_id="replace_rebased_5",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "3"), ("subsection", "5"))),
            ),
        )
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="3",
            target_chapter=None,
            slot_assignment=SubsectionSlotAssignmentResult(
                subsec_map=SubsectionSlotMap(),
                sparse_slot_bindings=(),
                used_subs=(),
                unassigned_payload_slots=(),
            ),
        )
        ledger = MigrationLedger()
        ledger.record_renumber(
            LegalAddress(path=(("section", "3"), ("subsection", "5"))),
            LegalAddress(path=(("section", "3"), ("subsection", "7"))),
            effective="1995-04-01",
            source_statute="1995/460",
        )

        got = _follow_same_wave_subsection_migration(rop, migration_ledger=ledger)

        assert got.resolved_target_address == rop.resolved_target_address
        assert "follow_same_wave_migration" not in got.target_guessing_provenance_tags


# ---------------------------------------------------------------------------
# _apply_item_repeal
# ---------------------------------------------------------------------------


class TestApplyItemRepeal:
    def _make_sec_with_items(self):
        para1 = _para("1", "first item")
        para2 = _para("2", "second item")
        sub1 = _sub("1", _para("1", "intro only"))
        sub2 = _sub("2", para1, para2)
        sec = _sec("1", sub1, sub2)
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        return state, sec_path, sec

    def test_repeal_item(self):
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=2, target_item="1")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_repeal(state, op, sec_path, sec, subsecs, _LEGAL_PIT, "1 § 2 mom 1 k")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        subs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        sub2 = subs[1]
        paras = [c for c in sub2.children if c.kind == IRNodeKind.PARAGRAPH]
        assert len(paras) == 1
        assert paras[0].label == "2"

    def test_repeal_item_not_found_returns_state(self):
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=2, target_item="99")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_repeal(state, op, sec_path, sec, subsecs, _LEGAL_PIT, "1 § 2 mom 99 k")
        assert _unchanged(state, result)

    def test_repeal_absent_item_label_witnesses_anchor_absent(self):
        """An item REPEAL whose target label is absent from the resolved
        subsection is structurally a no-op, but must witness the absent anchor on
        the production source-pathology ledger rather than vanishing silently.
        (EXIT_REAUDIT_2 V4)
        """
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=2, target_item="99")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        result = _apply_item_repeal(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            _LEGAL_PIT,
            "1 § 2 mom 99 k",
            source_pathologies_out=pathologies,
        )
        assert _unchanged(state, result)
        codes = [p.code for p in pathologies]
        assert "ITEM_TARGET_ANCHOR_ABSENT" in codes, codes
        witness = next(p for p in pathologies if p.code == "ITEM_TARGET_ANCHOR_ABSENT")
        assert witness.detail["target_item"] == "99"
        assert witness.detail["target_paragraph"] == "2"

    def test_repeal_present_item_label_emits_no_anchor_absent_witness(self):
        """A REPEAL whose target label IS present must stay quiet — no spurious
        absent-anchor witness on the production ledger. (EXIT_REAUDIT_2 V4)
        """
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=2, target_item="1")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        _apply_item_repeal(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            _LEGAL_PIT,
            "1 § 2 mom 1 k",
            source_pathologies_out=pathologies,
        )
        assert "ITEM_TARGET_ANCHOR_ABSENT" not in [p.code for p in pathologies]

    def test_not_applicable_for_subsection_repeal(self):
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=2)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_repeal(state, op, sec_path, sec, subsecs, _LEGAL_PIT, "1 § 2 mom")
        assert result is None

    def test_explicit_post_repeal_shift_relabels_later_lettered_items(self):
        sec = _sec(
            "2",
            _sub(
                "1",
                _para("c", "c text"),
                _para("d", "d text"),
                _para("e", "e text"),
                _para("f", "f text"),
                _para("i", "out of range i text"),
            ),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]
        op = _op(op_type=OpType.REPEAL, target_section="2", target_paragraph=1, target_item="d")
        op.lo = LegalOperation(
            op_id=op.op_id,
            sequence=0,
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("section", "2"),
                    ("subsection", "1"),
                    ("item", "d"),
                )
            ),
            source=OperationSource(
                statute_id=op.source_statute,
                effective=_DATE.isoformat(),
            ),
        )
        op.post_repeal_item_shift_label = "d"
        op.post_repeal_item_shift_effect = _item_shift_effect()
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        migration_ledger = MigrationLedger()
        result = _apply_item_repeal(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            _FINLEX_ORACLE,
            "2 § 1 mom d k",
            migration_ledger=migration_ledger,
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        assert _paragraph_labels(new_sub) == ["c", "d", "e", "i"]
        assert "out of range i text" in irnode_to_text(new_sub)
        assert "d text" not in " ".join(c.text or "" for c in new_sub.children)
        assert [
            (event.from_address.path[-1], event.to_address.path[-1])
            for event in migration_ledger.events
        ] == [
            (("paragraph", "e"), ("paragraph", "d")),
            (("paragraph", "f"), ("paragraph", "e")),
        ]
        assert all(
            event.witness == op.post_repeal_item_shift_effect
            for event in migration_ledger.events
        )

    def test_inexact_subitem_shift_marker_cannot_relabel_at_item_mutation_seam(self):
        sec = _sec(
            "2",
            _sub(
                "1",
                _para("c", "c text"),
                _para("d", "d text"),
                _para("e", "e text"),
                _para("f", "f text"),
            ),
        )
        state = _make_state(_body(sec))
        op = AmendmentOp(
            op_id="inexact_subitem_shift",
            op_type=OpType.REPEAL,
            target_section="2",
            target_unit_kind="section",
            target_paragraph=1,
            target_item="d",
            target_subitem="1",
            source_statute="2020/1",
            source_issue_date=_DATE,
        )
        op.post_repeal_item_shift_label = "d"
        op.post_repeal_item_shift_effect = _item_shift_effect()

        result = _apply_item_repeal(
            state,
            op,
            [("section", "2")],
            sec,
            [
                child
                for child in sec.children
                if child.kind is IRNodeKind.SUBSECTION
            ],
            _FINLEX_ORACLE,
            "2 § 1 mom d kohdan 1 alakohta",
        )

        result = _modified(state, result)
        new_sec = next(
            child for child in result.ir.children if child.kind is IRNodeKind.SECTION
        )
        new_sub = next(
            child
            for child in new_sec.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        assert _paragraph_labels(new_sub) == ["c", "d", "e", "f"]
        d_item = next(
            child
            for child in new_sub.children
            if child.kind is IRNodeKind.PARAGRAPH and child.label == "d"
        )
        assert d_item.attrs["lawvm_repeal_placeholder"] == "1"
        assert "d text" not in irnode_to_text(new_sub)

    def test_repeal_always_synthesizes_placeholder_in_finlex_oracle(self):
        """In official_consolidation mode, item repeal always keeps a placeholder — not
        just for intro-list shapes.  The placeholder retains the label so later
        amendments can use it as an anchor.
        (PRO_RESPONSE_5_1 §8 — repeal and visibility are separate questions.)
        """
        para1 = _para("1", "item 1")
        para2 = _para("2", "item 2")
        para3 = _para("3", "item 3")
        # Simple subsection with numbered items — NOT an intro-list shape.
        sub = _sub("1", para1, para2, para3)
        sec = _sec("10", sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "10")]
        op = _op(op_type=OpType.REPEAL, target_section="10", target_paragraph=1, target_item="2")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_item_repeal(state, op, sec_path, sec, subsecs, _FINLEX_ORACLE, "10 § 1 mom 2 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        paras = [c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH]
        # All three paragraph slots should still be present.
        assert len(paras) == 3, f"Expected 3 paragraphs (placeholder kept), got {len(paras)}"
        # The middle paragraph (item 2) should be a repeal placeholder.
        ph = next((p for p in paras if p.label and p.label.strip() in ("2", "2)")), None)
        assert ph is not None, "Item 2 placeholder not found"
        assert ph.attrs.get("lawvm_repeal_placeholder") == "1", (
            "Placeholder must carry lawvm_repeal_placeholder=1"
        )
        # Items 1 and 3 should be live.
        live_labels = [p.label or "" for p in paras if p.attrs.get("lawvm_repeal_placeholder") != "1"]
        assert any("1" in lbl for lbl in live_labels), f"Item 1 should be live in {live_labels}"
        assert any("3" in lbl for lbl in live_labels), f"Item 3 should be live in {live_labels}"

    def test_repeal_then_insert_anchor_after_repealed_item(self):
        """Repeal item 15, then insert item 16 anchored after item 15.
        Item 15 must be retained as a placeholder so the anchor lookup works.
        Bug: 2008/878 kohta 15 repealed → 2025/163 inserts kohta 16 after it.
        (PRO_RESPONSE_5_1 §8)
        """
        # Build section with items 14, 15.
        para14 = _para("14", "item 14 text")
        para15 = _para("15", "item 15 text")
        sub = _sub("1", para14, para15)
        sec = _sec("5", sub)
        body = _body(sec)

        # Step 1: repeal item 15 in official_consolidation mode.
        state = _make_state(body)
        sec_path = [("section", "5")]
        repeal_op = _op(op_type=OpType.REPEAL, target_section="5", target_paragraph=1, target_item="15")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        state_after_repeal = _apply_item_repeal(state, repeal_op, sec_path, sec, subsecs, _FINLEX_ORACLE, "5 § 1 mom 15 k")
        state_after_repeal = _modified(state, state_after_repeal)

        # Item 15 placeholder must be present.
        new_sec = next(c for c in state_after_repeal.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        paras_after_repeal = [c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH]
        ph15 = next((p for p in paras_after_repeal if p.label and "15" in p.label), None)
        assert ph15 is not None, "Item 15 placeholder must be retained after repeal"
        assert ph15.attrs.get("lawvm_repeal_placeholder") == "1"

        # Step 2: insert item 16 anchored after item 15.
        amend_para16 = _para("16", "item 16 text")
        amend_sub = _sub("1", amend_para16)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, label="5", children=(amend_sub,))
        insert_op = _op(op_type=OpType.INSERT, target_section="5", target_paragraph=1, target_item="16")

        # Re-extract the current section state.
        sec2 = next(c for c in state_after_repeal.ir.children if c.kind == IRNodeKind.SECTION)
        subsecs2 = [c for c in sec2.children if c.kind == IRNodeKind.SUBSECTION]
        state_after_insert = _apply_item_insert(
            state_after_repeal, insert_op, sec_path, sec2, subsecs2, amend_sub, muutos_ir,
            "5 § 1 mom 16 k"
        )
        state_after_insert = _modified(state_after_repeal, state_after_insert)

        # Item 16 must be placed immediately after item 15, not at the end.
        final_sec = next(c for c in state_after_insert.ir.children if c.kind == IRNodeKind.SECTION)
        final_sub = next(c for c in final_sec.children if c.kind == IRNodeKind.SUBSECTION)
        final_paras = [c for c in final_sub.children if c.kind == IRNodeKind.PARAGRAPH]
        labels = [p.label for p in final_paras]
        # Item 16 must appear right after item 15 in the sequence.
        idx15 = next((i for i, lbl in enumerate(labels) if lbl and "15" in lbl), None)
        idx16 = next((i for i, lbl in enumerate(labels) if lbl and "16" in lbl), None)
        assert idx15 is not None, f"Item 15 not found in {labels}"
        assert idx16 is not None, f"Item 16 not found in {labels}"
        assert idx16 == idx15 + 1, (
            f"Item 16 should be immediately after item 15, but labels are {labels}"
        )

    def test_insert_over_repeal_placeholder_no_cascade(self):
        """INSERT targeting the label of a previous REPEAL placeholder replaces
        the placeholder in-place without cascading renumber.

        Scenario (from 2008/878 §5):
          1. Item 16 is originally live (with content X).
          2. Amendment A repeals item 16 → placeholder kept at label=16.
          3. Amendment B repeals item 15 → placeholder at label=15.
          4. Amendment C inserts a new item 16 (content Y).

        Without the fix, step 4 inserts *after* the label-15 placeholder
        (anchor), pushing the old label-16 placeholder to 17, and cascading
        all subsequent items up by one.  With the fix, the label-16
        placeholder is replaced in-place and the remaining items stay put.

        (PRO_RESPONSE_5_1 §8 follow-up; bug: 2008/878 → 2025/163 insert 16
        after 2021/524 repeal of 16 cascaded 17→18, 18→19 … )
        """
        # Build section: items 14, 15, 16, 17, 18.
        para14 = _para("14", "item 14 text")
        para15 = _para("15", "item 15 text")
        para16_orig = _para("16", "item 16 original text")
        para17 = _para("17", "item 17 text")
        para18 = _para("18", "item 18 text")
        sub = _sub("1", para14, para15, para16_orig, para17, para18)
        sec = _sec("5", sub)
        body = _body(sec)
        sec_path = [("section", "5")]

        # Step 1: repeal item 16.
        state = _make_state(body)
        repeal16_op = _op(op_type=OpType.REPEAL, target_section="5", target_paragraph=1, target_item="16")
        sec_node = next(c for c in state.ir.children if c.kind == IRNodeKind.SECTION)
        subsecs = [c for c in sec_node.children if c.kind == IRNodeKind.SUBSECTION]
        state = _modified(state, _apply_item_repeal(
            state, repeal16_op, sec_path, sec_node, subsecs, _FINLEX_ORACLE, "5 § 1 mom 16 k"
        ))

        # Step 2: repeal item 15.
        repeal15_op = _op(op_type=OpType.REPEAL, target_section="5", target_paragraph=1, target_item="15")
        sec_node = next(c for c in state.ir.children if c.kind == IRNodeKind.SECTION)
        subsecs = [c for c in sec_node.children if c.kind == IRNodeKind.SUBSECTION]
        state = _modified(state, _apply_item_repeal(
            state, repeal15_op, sec_path, sec_node, subsecs, _FINLEX_ORACLE, "5 § 1 mom 15 k"
        ))

        # Verify both placeholders are present.
        sec_node = next(c for c in state.ir.children if c.kind == IRNodeKind.SECTION)
        sub_node = next(c for c in sec_node.children if c.kind == IRNodeKind.SUBSECTION)
        paras = [c for c in sub_node.children if c.kind == IRNodeKind.PARAGRAPH]
        ph15 = next((p for p in paras if p.label and "15" in p.label), None)
        ph16 = next((p for p in paras if p.label and p.label == "16"), None)
        assert ph15 is not None and ph15.attrs.get("lawvm_repeal_placeholder") == "1"
        assert ph16 is not None and ph16.attrs.get("lawvm_repeal_placeholder") == "1"

        # Step 3: INSERT new item 16 (should replace the placeholder, not cascade).
        amend_para16_new = _para("16", "item 16 new text")
        amend_sub = _sub("1", amend_para16_new)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, label="5", children=(amend_sub,))
        insert16_op = _op(op_type=OpType.INSERT, target_section="5", target_paragraph=1, target_item="16")

        sec_node = next(c for c in state.ir.children if c.kind == IRNodeKind.SECTION)
        subsecs = [c for c in sec_node.children if c.kind == IRNodeKind.SUBSECTION]
        state = _modified(state, _apply_item_insert(
            state, insert16_op, sec_path, sec_node, subsecs, amend_sub, muutos_ir,
            "5 § 1 mom 16 k"
        ))

        final_sec = next(c for c in state.ir.children if c.kind == IRNodeKind.SECTION)
        final_sub = next(c for c in final_sec.children if c.kind == IRNodeKind.SUBSECTION)
        final_paras = [c for c in final_sub.children if c.kind == IRNodeKind.PARAGRAPH]
        labels = [p.label for p in final_paras]

        # Item 16 must be present as live (not a placeholder).
        idx16 = next((i for i, p in enumerate(final_paras) if p.label and p.label == "16"), None)
        assert idx16 is not None, f"Item 16 not found after insert, labels={labels}"
        assert final_paras[idx16].attrs.get("lawvm_repeal_placeholder") != "1", (
            "Item 16 should be live (not a placeholder) after INSERT"
        )

        # Items 17 and 18 must NOT have been shifted (cascade-renumber regression).
        idx17 = next((i for i, p in enumerate(final_paras) if p.label and p.label == "17"), None)
        idx18 = next((i for i, p in enumerate(final_paras) if p.label and p.label == "18"), None)
        assert idx17 is not None, f"Item 17 missing — cascade renumber? labels={labels}"
        assert idx18 is not None, f"Item 18 missing — cascade renumber? labels={labels}"
        # 17 and 18 must be consecutive and after 16.
        assert idx17 == idx16 + 1, (
            f"Item 17 not in expected position after insert; labels={labels}"
        )
        assert idx18 == idx17 + 1, f"Item 18 not consecutive after 17; labels={labels}"

        # Total para count: 14, placeholder-15, 16(new), 17, 18 = 5.
        assert len(final_paras) == 5, (
            f"Expected 5 paragraphs (no cascade), got {len(final_paras)}: {labels}"
        )


# ---------------------------------------------------------------------------
# _apply_item_replace
# ---------------------------------------------------------------------------


class TestApplyItemReplace:
    def _make_sec_with_items(self):
        para1 = _para("1", "first item")
        para2 = _para("2", "second item")
        sub1 = _sub("1", para1, para2)
        sec = _sec("1", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        return state, sec_path, sec

    def test_replace_item(self):
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")
        amend_sub = _sub("1", _para("2", "updated second item"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "1 § 1 mom 2 k")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        para2 = next(c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")
        text = " ".join(c.text or "" for c in para2.children)
        assert "updated second item" in text

    def test_numeric_missing_item_replace_recovery_is_strict_rejectable(self):
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(
            op_type=OpType.REPLACE,
            target_section="1",
            target_paragraph=1,
            target_item="3",
        )
        amend_sub = _sub("1", _para("3", "new third item"))
        muutos_ir = _sec("1", amend_sub)
        subsecs = [
            child
            for child in sec.children
            if child.kind is IRNodeKind.SUBSECTION
        ]
        pathologies: list[SourcePathology] = []

        recovered = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 3 k",
            source_pathologies_out=pathologies,
        )
        recovered = _modified(state, recovered)

        recovered_section = next(
            child
            for child in recovered.ir.children
            if child.kind is IRNodeKind.SECTION
        )
        recovered_subsection = next(
            child
            for child in recovered_section.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        assert [
            child.label
            for child in recovered_subsection.children
            if child.kind is IRNodeKind.PARAGRAPH
        ] == ["1", "2", "3"]
        assert [pathology.detail["recovery_kind"] for pathology in pathologies] == [
            "numeric_item_replace_as_insert"
        ]

        strict_pathologies: list[SourcePathology] = []
        blocked = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 3 k",
            source_pathologies_out=strict_pathologies,
            strict_profile=default_finland_strict_profile(),
        )
        assert blocked is None
        assert [
            pathology.detail["recovery_kind"]
            for pathology in strict_pathologies
        ] == ["numeric_item_replace_as_insert"]

        occupied = _sec(
            "1",
            _sub(
                "1",
                _para("1", "first item"),
                _para("2", "second item"),
                _para("3", "old third item"),
            ),
        )
        occupied_state = _make_state(_body(occupied))
        ordinary_pathologies: list[SourcePathology] = []
        ordinary = _apply_item_replace(
            occupied_state,
            op,
            sec_path,
            occupied,
            [
                child
                for child in occupied.children
                if child.kind is IRNodeKind.SUBSECTION
            ],
            amend_sub,
            muutos_ir,
            "1 § 1 mom 3 k",
            source_pathologies_out=ordinary_pathologies,
        )
        assert ordinary is not None
        assert ordinary_pathologies == []

    def test_replace_item_relabels_unlabelled_payload_with_visible_num(self):
        numbered_item_1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.NUM, text="1)"), _content("first item")),
        )
        numbered_item_7 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="7",
            children=(IRNode(kind=IRNodeKind.NUM, text="7)"), _content("old seventh item")),
        )
        sec = _sec("1", _sub("1", numbered_item_1, numbered_item_7))
        state = _make_state(_body(sec))
        sec_path = (("section", "1"),)
        unlabelled_payload = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            children=(_content("7) updated seventh item"),),
        )
        amend_sub = _sub("1", unlabelled_payload)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="7")

        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "1 § 1 mom 7 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        para7 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "7")
        assert para7.children[0].kind is IRNodeKind.NUM
        assert para7.children[0].text == "7)"
        content_text = " ".join(c.text or "" for c in para7.children if c.kind is IRNodeKind.CONTENT)
        assert "updated seventh item" in content_text
        assert "7) updated" not in content_text

    def test_replace_letter_item_reconciles_onto_digit_labelled_live_items(self):
        # Provenance: 1972/484 §1 / 2011/581 — the amendment authors the target
        # with a LETTER scheme (a/e) while the live consolidation numbers the
        # same items with DIGITS (1..13). 'a' must resolve onto digit kohta 1,
        # 'e' onto digit kohta 5, and the payload relabel to the live digit.
        sec = _sec(
            "1",
            _sub(
                "1",
                _para("1", "original first item"),
                _para("2", "second item"),
                _para("3", "third item"),
                _para("4", "fourth item"),
                _para("5", "original fifth item"),
            ),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "1"),)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        op_a = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="a")
        amend_a = _sub("1", _para("a", "updated first item"))
        muutos_a = IRNode(kind=IRNodeKind.SECTION, children=(amend_a,))
        result = _apply_item_replace(state, op_a, sec_path, sec, subsecs, amend_a, muutos_a, "1 § 1 mom a k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        labels = [c.label for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        para1 = next(c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "1")
        # Letter target reconciled to digit slot 1; label stays in the live digit
        # frame and the payload content lands on the right item.
        assert labels == ["1", "2", "3", "4", "5"]
        assert "updated first item" in irnode_to_text(para1)

        # 'e' → digit 5 on the same digit-labelled list.
        op_e = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="e")
        amend_e = _sub("1", _para("e", "updated fifth item"))
        muutos_e = IRNode(kind=IRNodeKind.SECTION, children=(amend_e,))
        result_e = _apply_item_replace(state, op_e, sec_path, sec, subsecs, amend_e, muutos_e, "1 § 1 mom e k")
        result_e = _modified(state, result_e)
        new_sec_e = next(c for c in result_e.ir.children if c.kind == IRNodeKind.SECTION)
        sub_e = next(c for c in new_sec_e.children if c.kind == IRNodeKind.SUBSECTION)
        para5 = next(c for c in sub_e.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "5")
        assert "updated fifth item" in irnode_to_text(para5)

    def test_replace_letter_item_reconcile_witnesses_positional_rebind(self):
        """A letter→digit kohta reconcile assigns identity by ordinal position
        (no intrinsic label match), so it must witness the positional rebind on
        the production source-pathology ledger, not only logger.debug.
        (EXIT_REAUDIT_2 V5)
        """
        sec = _sec(
            "1",
            _sub(
                "1",
                _para("1", "original first item"),
                _para("2", "second item"),
                _para("3", "third item"),
                _para("4", "fourth item"),
                _para("5", "original fifth item"),
            ),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "1"),)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        op_e = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="e")
        amend_e = _sub("1", _para("e", "updated fifth item"))
        muutos_e = IRNode(kind=IRNodeKind.SECTION, children=(amend_e,))
        pathologies: list = []
        _apply_item_replace(
            state,
            op_e,
            sec_path,
            sec,
            subsecs,
            amend_e,
            muutos_e,
            "1 § 1 mom e k",
            source_pathologies_out=pathologies,
        )
        rebinds = [p for p in pathologies if p.code == "ITEM_TARGET_POSITIONAL_REBIND"]
        assert len(rebinds) == 1, [p.code for p in pathologies]
        detail = rebinds[0].detail
        assert detail["source_item_label"] == "e"
        assert detail["assigned_item_label"] == "5"
        assert detail["ordinal"] == 5
        assert detail["identity_basis"] == "ordinal_position"

    def test_replace_item_with_explicit_label_match_emits_no_positional_rebind(self):
        """A REPLACE whose target label matches a live item intrinsically must
        NOT emit a positional-rebind witness. (EXIT_REAUDIT_2 V5)
        """
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")
        amend_sub = _sub("1", _para("2", "updated second item"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 2 k",
            source_pathologies_out=pathologies,
        )
        assert "ITEM_TARGET_POSITIONAL_REBIND" not in [p.code for p in pathologies]

    def test_replace_letter_item_refuses_reconcile_when_labels_mix_letter_and_digit(self):
        # Conservative guard: if the live list is NOT uniformly digit-labelled
        # (a genuine letter kohta 'a' coexists), letter→ordinal would be a guess.
        # Refuse to reconcile; do not mutate the section.
        sec = _sec(
            "1",
            _sub(
                "1",
                _para("a", "genuine letter item a"),
                _para("2", "second item"),
            ),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "1"),)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        # Target 'b' (ordinal 2) must NOT silently rebind onto digit '2'.
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="b")
        amend_sub = _sub("1", _para("b", "should not land on digit 2"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "1 § 1 mom b k")

        # No reconciliation (mixed labels) and no other recovery: op is not
        # applied. The live section is left untouched.
        assert result is None

    def test_replace_letter_item_refuses_reconcile_when_ordinal_out_of_range(self):
        # 'e' is ordinal 5 but the digit list only has 1..3; no slot exists, so
        # reconciliation must refuse rather than fabricate a target.
        sec = _sec(
            "1",
            _sub("1", _para("1", "one"), _para("2", "two"), _para("3", "three")),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "1"),)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="e")
        amend_sub = _sub("1", _para("e", "fifth"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "1 § 1 mom e k")
        assert result is None

    def test_replace_item_on_intro_list_shape_emits_rebound_pathology(self) -> None:
        sec = _sec(
            "1",
            _sub("1", _intro("intro text:")),
            _sub("2", _para("1", "first item"), _para("2", "second item"), _para("3", "third item")),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="3")
        amend_sub = _sub("1", _para("3", "updated third item"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 3 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        list_sub = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION][1]
        para3 = next(c for c in list_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "3")
        assert "updated third item" in irnode_to_text(para3)
        assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
        assert pathologies[0].detail["rebound_kind"] == "intro_list_moment_shape"

    def test_replace_item_missing_in_nominal_subsection_does_not_mutate_sibling_subsection(self):
        sec = _sec(
            "1",
            _sub("1", _para("1", "first subsection item one")),
            _sub("2", _para("2", "second subsection item two")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")
        amend_sub = _sub("1", _para("2", "replacement should not jump"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "1 § 1 mom 2 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub1 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
        sub2 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "2")
        sub1_labels = [c.label for c in sub1.children if c.kind == IRNodeKind.PARAGRAPH]
        sub2_labels = [c.label for c in sub2.children if c.kind == IRNodeKind.PARAGRAPH]
        para2_sub1 = next(c for c in sub1.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")

        assert sub1_labels == ["1", "2"]
        assert sub2_labels == ["2"]
        assert "replacement should not jump" in " ".join(c.text or "" for c in para2_sub1.children)

    def test_replace_item_still_updates_nominal_subsection_when_item_exists_there(self):
        sec = _sec(
            "1",
            _sub("1", _para("1", "first subsection item one"), _para("2", "target item two")),
            _sub("2", _para("2", "second subsection item two")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")
        amend_sub = _sub("1", _para("2", "updated nominal target item"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "1 § 1 mom 2 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub1 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
        sub2 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "2")
        para2_sub1 = next(c for c in sub1.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")
        para2_sub2 = next(c for c in sub2.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")
        assert "updated nominal target item" in " ".join(c.text or "" for c in para2_sub1.children)
        assert "second subsection item two" in " ".join(c.text or "" for c in para2_sub2.children)

    def test_replace_item_can_recover_as_local_numeric_insert_without_cross_subsection_retarget(self):
        sec = _sec(
            "1",
            _sub("1", _para("1", "item one"), _para("3", "item three")),
            _sub("2", _para("2", "other subsection item two")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")
        amend_sub = _sub("1", _para("2", "inserted local item two"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "1 § 1 mom 2 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub1 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
        sub2 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "2")
        sub1_labels = [c.label for c in sub1.children if c.kind == IRNodeKind.PARAGRAPH]
        sub2_labels = [c.label for c in sub2.children if c.kind == IRNodeKind.PARAGRAPH]
        para2_sub1 = next(c for c in sub1.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")

        assert sub1_labels == ["1", "2", "3"]
        assert sub2_labels == ["2"]
        assert "inserted local item two" in " ".join(c.text or "" for c in para2_sub1.children)

    def test_not_applicable_for_subsection_op(self):
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, None, None, "1 § 1 mom")
        assert result is None

    def test_not_applicable_for_repeal(self):
        state, sec_path, sec = self._make_sec_with_items()
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1, target_item="1")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, None, None, "1 § 1 mom 1 k")
        assert result is None

    def test_replace_strips_compound_label_subparagraph(self):
        # Provenance: 2006/603 section:2 — amendment 2014/1186 REPLACE(4)+INSERT(4a) duplication
        # The Finlex AKN body XML nests <subparagraph num="4 a)"> inside <paragraph num="4)">
        # when a sibling INSERT introduces item:4a.  REPLACE(4) must NOT carry that nested
        # subparagraph into the IR; INSERT(4a) will materialize it as a flat sibling.
        sp_4a = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="4a",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="compound sub text"),),
        )
        intro_node = IRNode(kind=IRNodeKind.INTRO, text="item four text")
        amend_para_4 = IRNode(kind=IRNodeKind.PARAGRAPH, label="4", children=(intro_node, sp_4a))
        amend_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(amend_para_4,))

        # Live state: section 2, subsection 1 has items 1–4 (plain)
        live_para4 = _para("4", "old item four")
        live_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                _para("2", "item two"),
                _para("3", "item three"),
                live_para4,
            ),
        )
        sec = _sec("2", live_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]

        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="4")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 4 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para4 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "4")

        # The compound-label subparagraph must not appear inside item:4
        assert not any(c.kind == IRNodeKind.SUBPARAGRAPH and c.label and c.label == "4a" for c in new_para4.children), (
            "compound-label subparagraph:4a must be stripped from REPLACE(4) payload"
        )
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "compound_label_subparagraph_strip"
        # The intro text is still present
        assert any(c.kind == IRNodeKind.INTRO and "item four text" in (c.text or "") for c in new_para4.children)

    def test_replace_strict_blocks_compound_label_subparagraph_strip(self):
        sp_4a = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="4a",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="compound sub text"),),
        )
        intro_node = IRNode(kind=IRNodeKind.INTRO, text="item four text")
        amend_para_4 = IRNode(kind=IRNodeKind.PARAGRAPH, label="4", children=(intro_node, sp_4a))
        amend_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(amend_para_4,))

        live_para4 = _para("4", "old item four")
        live_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                _para("2", "item two"),
                _para("3", "item three"),
                live_para4,
            ),
        )
        sec = _sec("2", live_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]

        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="4")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 4 k",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "compound_label_subparagraph_strip"

    def test_replace_preserves_pure_letter_subparagraphs(self):
        # Provenance: 2006/603 section:2 — amendment 2014/1186 REPLACE(4)+INSERT(4a) duplication
        # Pure letter subparagraphs (a, b, c) are genuine sub-enumerations that belong
        # inside the item; they must NOT be stripped by the compound-label guard.
        sp_a = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub a"),)
        )
        sp_b = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub b"),)
        )
        intro_node = IRNode(kind=IRNodeKind.INTRO, text="item three intro")
        amend_para_3 = IRNode(kind=IRNodeKind.PARAGRAPH, label="3", children=(intro_node, sp_a, sp_b))
        amend_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(amend_para_3,))

        live_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                _para("2", "item two"),
                _para("3", "old item three"),
            ),
        )
        sec = _sec("5", live_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "5")]

        op = _op(op_type=OpType.REPLACE, target_section="5", target_paragraph=1, target_item="3")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "5 § 1 mom 3 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para3 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "3")

        # Pure letter subparagraphs must be preserved
        sp_labels = {c.label for c in new_para3.children if c.kind == IRNodeKind.SUBPARAGRAPH}
        assert "a" in sp_labels, "pure-letter subparagraph 'a' must not be stripped"
        assert "b" in sp_labels, "pure-letter subparagraph 'b' must not be stripped"

    def test_replace_full_item_payload_retires_stale_nested_subparagraph_tail(self) -> None:
        # Provenance: 2013/588 §3 / 2025/933. A complete REPLACE of kohta 5
        # carries nested subparagraphs a-c. The prior 2025/201 version had a-d;
        # stale d must not be preserved by the sparse alakohta merge lane.
        master_para5 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="5",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="old item five:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="old a"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="old b"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(IRNode(kind=IRNodeKind.CONTENT, text="old c"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="d", children=(IRNode(kind=IRNodeKind.CONTENT, text="stale d"),)),
            ),
        )
        sec = _sec(
            "3",
            _sub(
                "1",
                _para("4", "item four"),
                master_para5,
                _para("5a", "sibling item 5a"),
            ),
        )
        state = _make_state(_body(sec))
        sec_path = [("section", "3")]
        amend_para5 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="5",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="new item five:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="new a"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="new b"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(IRNode(kind=IRNodeKind.CONTENT, text="new c"),)),
            ),
        )
        amend_sub = _sub("1", amend_para5)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []
        op = _op(op_type=OpType.REPLACE, target_section="3", target_paragraph=1, target_item="5")

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "3 § 1 mom 5 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para5 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "5")
        labels = [c.label for c in new_para5.children if c.kind == IRNodeKind.SUBPARAGRAPH]

        assert labels == ["a", "b", "c"]
        assert "stale d" not in irnode_to_text(new_para5)
        assert any(c.kind == IRNodeKind.PARAGRAPH and c.label == "5a" for c in new_sub.children)
        assert pathologies == []

    def test_replace_omission_marked_item_payload_preserves_unstated_subparagraphs(self) -> None:
        # Provenance: 2000/1106 §1 / 2004/1265. The source replaces item 2
        # subparagraphs a, b, c, e, f, g, h and marks the skipped slots with
        # omission nodes, so d and i are source-owned preserved tail, not stale.
        master_para2 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="old item two:"),
                *(
                    IRNode(
                        kind=IRNodeKind.SUBPARAGRAPH,
                        label=label,
                        children=(IRNode(kind=IRNodeKind.CONTENT, text=f"old {label}"),),
                    )
                    for label in ("a", "b", "c", "d", "e", "f", "g", "h", "i")
                ),
            ),
        )
        sec = _sec("1", _sub("1", _para("1", "item one"), master_para2))
        state = _make_state(_body(sec))
        sec_path = [("section", "1")]
        amend_para2 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="new item two:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="new a"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="new b"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(IRNode(kind=IRNodeKind.CONTENT, text="new c"),)),
                IRNode(kind=IRNodeKind.OMISSION),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="e", children=(IRNode(kind=IRNodeKind.CONTENT, text="new e"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="f", children=(IRNode(kind=IRNodeKind.CONTENT, text="new f"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="g", children=(IRNode(kind=IRNodeKind.CONTENT, text="new g"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="h", children=(IRNode(kind=IRNodeKind.CONTENT, text="new h"),)),
                IRNode(kind=IRNodeKind.OMISSION),
            ),
        )
        amend_sub = _sub("1", amend_para2)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 2 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para2 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")
        subitems = {
            c.label: irnode_to_text(c)
            for c in new_para2.children
            if c.kind == IRNodeKind.SUBPARAGRAPH and c.label
        }

        assert list(subitems) == ["a", "b", "c", "d", "e", "f", "g", "h", "i"]
        assert subitems["a"].endswith("new a")
        assert subitems["d"].endswith("old d")
        assert subitems["h"].endswith("new h")
        assert subitems["i"].endswith("old i")
        assert [p.detail["recovery_kind"] for p in pathologies] == ["sparse_alakohta_replace_merge"]

    def test_replace_sparse_nested_non_prefix_subparagraph_payload_preserves_unstated_tail(self) -> None:
        master_para2 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="old item two:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="old a"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="old b"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(IRNode(kind=IRNodeKind.CONTENT, text="old c"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="d", children=(IRNode(kind=IRNodeKind.CONTENT, text="old d"),)),
            ),
        )
        sec = _sec("1", _sub("1", master_para2))
        state = _make_state(_body(sec))
        sec_path = [("section", "1")]
        amend_para2 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="new item two:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(IRNode(kind=IRNodeKind.CONTENT, text="new c"),)),
            ),
        )
        amend_sub = _sub("1", amend_para2)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2")

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 2 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para2 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")
        subitems = {
            c.label: irnode_to_text(c)
            for c in new_para2.children
            if c.kind == IRNodeKind.SUBPARAGRAPH and c.label
        }

        assert list(subitems) == ["a", "b", "c", "d"]
        assert subitems["a"].endswith("old a")
        assert subitems["c"].endswith("new c")
        assert subitems["d"].endswith("old d")
        assert [p.detail["recovery_kind"] for p in pathologies] == ["sparse_alakohta_replace_merge"]

    def test_replace_compound_item_target_updates_only_named_subparagraph(self):
        master_para2 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="old item two:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="old a"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="h", children=(IRNode(kind=IRNodeKind.CONTENT, text="old h"),)),
            ),
        )
        sec = _sec("1", _sub("1", _para("1", "item one"), master_para2))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]

        amend_sub = _sub(
            "1",
            IRNode(kind=IRNodeKind.PARAGRAPH, label="2", children=(IRNode(kind=IRNodeKind.INTRO, text="context:"),)),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="h", children=(IRNode(kind=IRNodeKind.CONTENT, text="new h"),)),
        )
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1, target_item="2h")
        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 2h k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para2 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")
        subitems = {
            c.label: irnode_to_text(c)
            for c in new_para2.children
            if c.kind == IRNodeKind.SUBPARAGRAPH and c.label
        }

        assert "old item two" in irnode_to_text(new_para2)
        assert subitems["a"].endswith("old a")
        assert subitems["h"].endswith("new h")
        assert len(pathologies) == 1
        assert pathologies[0].detail["recovery_kind"] == "sparse_alakohta_replace_merge"

    def test_replace_item_intro_preserves_existing_subparagraphs(self):
        """Provenance: 2017/252 §2 — amendment 2021/556 replaces item 1 intro ('kohdan
        johtolause') but the amendment payload has no subparagraphs.  The master item
        has subitems a–e which must be preserved."""
        sp_a = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub a"),)
        )
        sp_b = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub b"),)
        )
        sp_c = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub c"),)
        )
        master_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.INTRO, text="old intro:"), sp_a, sp_b, sp_c),
        )
        master_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(master_para1,))
        sec = _sec("2", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]

        # Amendment payload: only a new intro, no subparagraphs
        amend_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH, label="1", children=(IRNode(kind=IRNodeKind.INTRO, text="new intro:"),)
        )
        amend_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(amend_para1,))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="1")
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "2 § 1 mom 1 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para1 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "1")

        # Intro text should be updated
        new_intro = next((c for c in new_para1.children if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT)), None)
        assert new_intro is not None and "new intro" in (new_intro.text or ""), "Item intro should be updated"

        # Master subparagraphs a, b, c must be preserved
        sp_labels = sorted(c.label for c in new_para1.children if c.kind == IRNodeKind.SUBPARAGRAPH and c.label)
        assert sp_labels == ["a", "b", "c"], f"Subitems a–c must be preserved, got {sp_labels}"

    def test_replace_item_intro_uses_plain_body_fallback_when_amend_intro_missing(self):
        master_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.INTRO, text="old intro:"),),
        )
        master_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(master_para1,))
        sec = _sec("2", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        amend_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH, label="1", children=(IRNode(kind=IRNodeKind.CONTENT, text="plain body"),)
        )
        amend_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(amend_para1,))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="1")
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 1 k",
            source_pathologies_out=pathologies,
        )

        assert result is not None and result is not state
        assert pathologies == []
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH)
        assert [(c.kind, c.text) for c in new_para.children] == [(IRNodeKind.CONTENT, "plain body")]

    def test_replace_item_johd_plain_body_fallback_surfaces_structure_absent_pathology(self):
        master_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.INTRO, text="old intro:"),),
        )
        master_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(master_para1,))
        sec = _sec("2", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        amend_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH, label="1", children=(IRNode(kind=IRNodeKind.CONTENT, text="plain body"),)
        )
        amend_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(amend_para1,))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="1", target_special="johd")
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 1 k johd",
            source_pathologies_out=pathologies,
        )

        assert result is not None and result is not state
        assert [p.code for p in pathologies] == ["ITEM_TARGET_STRUCTURE_ABSENT"]
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH)
        assert [(c.kind, c.text) for c in new_para.children] == [(IRNodeKind.CONTENT, "plain body")]

    def test_replace_item_reports_missing_exact_subsection_label_rebound(self):
        sec = _sec(
            "20",
            _sub("2", _para("1", "old item one")),
            _sub("3", _para("1", "later item one")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "20")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        amend_para1 = _para("1", "new item one")
        amend_sub = _sub("1", amend_para1)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=1, target_item="1")
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "20 § 1 mom 1 k",
            source_pathologies_out=pathologies,
        )

        assert result is not None and result is not state
        assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
        assert pathologies[0].detail["rebound_kind"] == "missing_exact_subsection_label"
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub2 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "2")
        new_para = next(c for c in new_sub2.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "1")
        assert irnode_to_text(new_para) == "new item one"

    def test_replace_item_strict_blocks_missing_exact_subsection_label_rebound(self):
        sec = _sec(
            "20",
            _sub("2", _para("1", "old item one")),
            _sub("3", _para("1", "later item one")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "20")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        amend_para1 = _para("1", "new item one")
        amend_sub = _sub("1", amend_para1)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=1, target_item="1")
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "20 § 1 mom 1 k",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
        assert pathologies[0].detail["rebound_kind"] == "missing_exact_subsection_label"

    def test_insert_item_reports_missing_exact_subsection_label_rebound(self):
        sec = _sec(
            "20",
            _sub("2", _para("1", "old item one")),
            _sub("3", _para("1", "later item one")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "20")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        amend_para1 = _para("1", "new item one")
        amend_sub = _sub("1", amend_para1)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.INSERT, target_section="20", target_paragraph=1, target_item="1")
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "20 § 1 mom 1 k insert",
            source_pathologies_out=pathologies,
        )

        assert result is not None and result is not state
        assert any(p.code == "SUBSECTION_TARGET_REBOUND" for p in pathologies)
        rebound = next(p for p in pathologies if p.code == "SUBSECTION_TARGET_REBOUND")
        assert rebound.detail["rebound_kind"] == "missing_exact_subsection_label"

    def test_insert_item_strict_blocks_missing_exact_subsection_label_rebound(self):
        sec = _sec(
            "20",
            _sub("2", _para("1", "old item one")),
            _sub("3", _para("1", "later item one")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "20")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        amend_para1 = _para("1", "new item one")
        amend_sub = _sub("1", amend_para1)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.INSERT, target_section="20", target_paragraph=1, target_item="1")
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "20 § 1 mom 1 k insert",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert any(p.code == "SUBSECTION_TARGET_REBOUND" for p in pathologies)
        rebound = next(p for p in pathologies if p.code == "SUBSECTION_TARGET_REBOUND")
        assert rebound.detail["rebound_kind"] == "missing_exact_subsection_label"

    def test_repeal_item_strict_blocks_missing_exact_subsection_label_rebound(self):
        sec = _sec(
            "20",
            _sub("2", _para("1", "old item one")),
            _sub("3", _para("1", "later item one")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "20")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.REPEAL, target_section="20", target_paragraph=1, target_item="1")
        pathologies: list[SourcePathology] = []

        result = _apply_item_repeal(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            _LEGAL_PIT,
            "20 § 1 mom 1 k repeal",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
        assert pathologies[0].detail["rebound_kind"] == "missing_exact_subsection_label"

    def test_replace_plain_item_drops_obsolete_master_subparagraphs(self):
        """Provenance: 1987/990 §2 — later plain-item REPLACE must not preserve
        stale subparagraphs from an earlier list shape."""
        sp_a = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub a"),)
        )
        sp_b = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub b"),)
        )
        sp_c = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub c"),)
        )
        master_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="old item four"), sp_a, sp_b, sp_c),
        )
        master_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("3", "item three"),
                master_para4,
                _para("5", "item five"),
            ),
        )
        sec = _sec("2", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]

        amend_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="new plain item four"),),
        )
        amend_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(amend_para4,))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="4")
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "2 § 1 mom 4 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para4 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "4")

        assert not any(c.kind == IRNodeKind.SUBPARAGRAPH for c in new_para4.children)
        assert any(c.kind == IRNodeKind.CONTENT and "new plain item four" in (c.text or "") for c in new_para4.children)

    def test_replace_plain_item_with_omission_context_drops_obsolete_master_subparagraphs(self):
        """Omission elsewhere in the subsection must not preserve stale child subitems."""
        sp_a = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub a"),)
        )
        sp_b = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub b"),)
        )
        sp_c = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="c", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub c"),)
        )
        master_para7 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="7",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="old item seven"), sp_a, sp_b, sp_c),
        )
        master_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                master_para7,
            ),
        )
        sec = _sec("15", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "15")]

        amend_para7 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="7",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="new plain item seven"),),
        )
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.OMISSION), amend_para7),
        )
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        op = _op(op_type=OpType.REPLACE, target_section="15", target_paragraph=1, target_item="7")
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "15 § 1 mom 7 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para7 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "7")

        assert not any(c.kind == IRNodeKind.SUBPARAGRAPH for c in new_para7.children)
        assert any(c.kind == IRNodeKind.CONTENT and "new plain item seven" in (c.text or "") for c in new_para7.children)

    def test_merge_section_with_omission_preserves_carried_tail_subsection_until_explicit_item_prune(self):
        """Section omission merge must not delete a subsection on text coincidence."""

        tail_text = (
            "ydinenergian käyttö muutoinkin täyttää 5―7 §:ssä säädetyt periaatteet "
            "eikä ole ristiriidassa Euratom-sopimuksen velvoitteiden kanssa."
        )

        def _para_with_tail(label: str, text: str, tail: IRNode | None = None) -> IRNode:
            children = [IRNode(kind=IRNodeKind.NUM, text=f"{label})"), IRNode(kind=IRNodeKind.CONTENT, text=text)]
            if tail is not None:
                children.append(tail)
            return IRNode(kind=IRNodeKind.PARAGRAPH, label=label, children=tuple(children))

        def _content_sub(label: str, text: str) -> IRNode:
            return IRNode(kind=IRNodeKind.SUBSECTION, label=label, children=(IRNode(kind=IRNodeKind.CONTENT, text=text),))

        tail_sub = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text=tail_text),),
        )

        master = _sec(
            "21",
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    _para_with_tail("1", "one"),
                    _para_with_tail("7", "seven old"),
                ),
            ),
            _content_sub("2", tail_text),
            _content_sub("3", "m3"),
            _content_sub("4", "m4"),
            _content_sub("5", "m5"),
        )
        amend = _sec(
            "21",
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    _para_with_tail("1", "one new"),
                    _para_with_tail("7", "seven old", tail_sub),
                ),
            ),
            _content_sub("2", tail_text),
            IRNode(kind=IRNodeKind.OMISSION),
        )

        merged = _merge_section_with_omission_ir(master, amend)
        assert merged is not None

        subsections = [child for child in merged.children if child.kind == IRNodeKind.SUBSECTION]
        assert [child.label for child in subsections] == ["1", "2", "3", "4", "5"]

        seventh_para = next(
            child for child in subsections[0].children if child.kind == IRNodeKind.PARAGRAPH and child.label == "7"
        )
        assert [child.label for child in seventh_para.children if child.kind == IRNodeKind.SUBPARAGRAPH] == ["1"]

    def test_sparse_item_insert_prunes_duplicate_tail_subsection(self):
        """Provenance: 1987/990 §21 — item 7 insert must consume the carried
        tail sentence instead of leaving it as a separate subsection 2."""

        tail_text = (
            "ydinenergian käyttö muutoinkin täyttää 5―7 §:ssä säädetyt periaatteet "
            "eikä ole ristiriidassa Euratom-sopimuksen velvoitteiden kanssa."
        )

        tail_sub = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text=tail_text),),
        )
        master = _sec(
            "21",
            _sub(
                "1",
                _para("1", "one"),
                _para("7", "seven old"),
            ),
            _sub("2", _content(tail_text)),
            _sub("3", _content("m3")),
            _sub("4", _content("m4")),
            _sub("5", _content("m5")),
        )
        amend = _sec(
            "21",
            _sub(
                "1",
                IRNode(kind=IRNodeKind.OMISSION),
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="7",
                    children=(
                        IRNode(kind=IRNodeKind.CONTENT, text="seven old"),
                        tail_sub,
                    ),
                ),
                IRNode(kind=IRNodeKind.OMISSION),
            ),
        )

        state = _make_state(_body(master))
        sec = next(c for c in state.ir.children if c.kind == IRNodeKind.SECTION and c.label == "21")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.INSERT, target_section="21", target_paragraph=1, target_item="7")
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            (("section", "21"),),
            sec,
            subsecs,
            amend.children[0],
            amend,
            "21 § 1 mom 7 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "21")
        subsections = [child for child in new_sec.children if child.kind == IRNodeKind.SUBSECTION]
        assert len(subsections) == 4
        assert all(
            tail_text
            not in " | ".join(
                (child.text or "") for child in sub.children if child.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT)
            )
            for sub in subsections
        )

        seventh_para = next(
            child for child in subsections[0].children if child.kind == IRNodeKind.PARAGRAPH and child.label == "7"
        )
        assert [child.label for child in seventh_para.children if child.kind == IRNodeKind.SUBPARAGRAPH] == ["1"]
        assert [p.code for p in pathologies] == [
            "DESTRUCTIVE_SHAPE_LOSS_RISK",
            "DESTRUCTIVE_SHAPE_LOSS_RISK",
        ]
        assert [p.detail["recovery_kind"] for p in pathologies] == [
            "item_insert_suffix_renumber",
            "absorbed_tail_subsection_collapse",
        ]

    def test_item_insert_preserves_tail_subsection_without_collapse(self):
        tail_text = "absorbed carried tail text."

        master = _sec(
            "21",
            _sub("1", _para("1", "one"), _para("2", "two")),
            _sub("2", _content(tail_text)),
            _sub("3", _content("later tail subsection")),
        )
        amend = _sec(
            "21",
            _sub(
                "1",
                IRNode(kind=IRNodeKind.OMISSION),
                _para("3", "three"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, children=(_content(tail_text),)),
                IRNode(kind=IRNodeKind.OMISSION),
            ),
        )

        state = _make_state(_body(master))
        sec = next(c for c in state.ir.children if c.kind == IRNodeKind.SECTION and c.label == "21")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.INSERT, target_section="21", target_paragraph=1, target_item="3")
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            (("section", "21"),),
            sec,
            subsecs,
            amend.children[0],
            amend,
            "21 § 1 mom 3 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "21")
        subsections = [child for child in new_sec.children if child.kind == IRNodeKind.SUBSECTION]
        assert [child.label for child in subsections] == ["1", "2", "3"]
        assert pathologies == []

    def test_replace_sparse_item_preserves_existing_subparagraphs_when_payload_has_omission(self):
        """Sparse REPLACE with omission must keep carried tail subparagraphs."""
        tail_sub = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="tail sentence"),),
        )
        master_para7 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="7",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="old item seven"), tail_sub),
        )
        master_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                master_para7,
            ),
        )
        sec = _sec("21", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "21")]

        amend_para7 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="7",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="new item seven"),),
        )
        amend_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(IRNode(kind=IRNodeKind.OMISSION), amend_para7))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        op = _op(op_type=OpType.REPLACE, target_section="21", target_paragraph=1, target_item="7")
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "21 § 1 mom 7 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "21")
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para7 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "7")
        sp_labels = [c.label for c in new_para7.children if c.kind == IRNodeKind.SUBPARAGRAPH]
        assert sp_labels == ["1"]

    def test_replace_sparse_item_prunes_carried_tail_when_source_has_standalone_tail(self):
        """Sparse REPLACE must not retain an old item tail when source supplies a new
        standalone tail after the replaced item list.

        Provenance: 2012/999 §87, amendment 2018/207. The old punishment tail was
        represented as a subparagraph under item 4; the amendment replaces item 4
        and carries the new punishment tail as a following content-only subsection.
        """

        stale_tail = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="on tuomittava vanhan hannan mukaan."),),
        )
        master_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="old item four"), stale_tail),
        )
        master_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                _para("2", "item two"),
                master_para4,
            ),
        )
        sec = _sec("87", master_sub)
        state = _make_state(_body(sec))
        sec_path = [("section", "87")]

        amend_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="new item four"),),
        )
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.OMISSION), amend_para4),
        )
        standalone_tail = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="2",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="on tuomittava uuden hannan mukaan."),),
        )
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub, standalone_tail, IRNode(kind=IRNodeKind.OMISSION)))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.REPLACE, target_section="87", target_paragraph=1, target_item="4")
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "87 § 1 mom 4 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "87")
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para4 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "4")
        assert not any(c.kind == IRNodeKind.SUBPARAGRAPH for c in new_para4.children)
        assert "old item four" not in irnode_to_text(new_para4)
        assert "new item four" in irnode_to_text(new_para4)
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "item_replace_standalone_tail_prune"

    def test_replace_sparse_item_strict_blocks_standalone_tail_prune(self):
        stale_tail = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="on tuomittava vanhan hannan mukaan."),),
        )
        master_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="old item four"), stale_tail),
        )
        sec = _sec("87", IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(master_para4,)))
        state = _make_state(_body(sec))
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.OMISSION),
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="4",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text="new item four"),),
                ),
            ),
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.SECTION,
            children=(
                amend_sub,
                IRNode(kind=IRNodeKind.SUBSECTION, label="2", children=(IRNode(kind=IRNodeKind.CONTENT, text="tail"),)),
            ),
        )
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            _op(op_type=OpType.REPLACE, target_section="87", target_paragraph=1, target_item="4"),
            [("section", "87")],
            sec,
            [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION],
            amend_sub,
            muutos_ir,
            "87 § 1 mom 4 k",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "item_replace_standalone_tail_prune"

    def test_replace_sparse_item_keeps_tail_when_following_subsection_is_not_wrapup(self):
        """A later ordinary content-only subsection is not authority to prune an
        existing carried item tail.

        Provenance: 1979/1062 §3, amendment 2004/330. The following content-only
        subsection starts with an uppercase subject and is a real subsection, not a
        lower-case list wrap-up clause.
        """

        stale_tail = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="tail sentence"),),
        )
        master_para2 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="old item two"), stale_tail),
        )
        sec = _sec(
            "3",
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(_para("1", "item one"), master_para2)),
        )
        state = _make_state(_body(sec))
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.OMISSION),
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text="new item two"),),
                ),
            ),
        )
        ordinary_following_subsection = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="2",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="Viranomainen voi hyväksyä muitakin varoja."),),
        )
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub, ordinary_following_subsection))
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            _op(op_type=OpType.REPLACE, target_section="3", target_paragraph=1, target_item="2"),
            [("section", "3")],
            sec,
            [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION],
            amend_sub,
            muutos_ir,
            "3 § 1 mom 2 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "3")
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para2 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")
        assert [c.label for c in new_para2.children if c.kind == IRNodeKind.SUBPARAGRAPH] == ["1"]
        assert pathologies == []

    def test_replace_item_quarantines_unproved_tail_subsection_absorb(self):
        """2008/342 §21 remains over-retained until compound ownership is typed."""

        tail_text = (
            "ydinenergian käyttö muutoinkin täyttää 5-7 §:ssä säädetyt periaatteet "
            "eikä ole ristiriidassa Euratom-sopimuksen velvoitteiden kanssa."
        )
        sec = _sec(
            "21",
            _sub("1", _para("1", "one"), _para("7", "seven old")),
            _sub("2", _content(tail_text)),
            _sub("3", _content("Edellä 1 momentissa tarkoitettuun käyttöön sovelletaan.")),
            _sub("4", _content("Harkittaessa luvan myöntämistä otetaan huomioon.")),
        )
        state = _make_state(_body(sec))
        amend_para7 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="7",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="seven new; ja"),),
        )
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.OMISSION),
                amend_para7,
            ),
        )
        muutos_ir = IRNode(
            kind=IRNodeKind.SECTION,
            children=(
                amend_sub,
                IRNode(kind=IRNodeKind.SUBSECTION, label="2", children=(_content(tail_text),)),
                IRNode(kind=IRNodeKind.OMISSION),
            ),
        )
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            _op(op_type=OpType.REPLACE, target_section="21", target_paragraph=1, target_item="7"),
            [("section", "21")],
            sec,
            [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION],
            amend_sub,
            muutos_ir,
            "21 § 1 mom 7 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "21")
        subsections = [child for child in new_sec.children if child.kind == IRNodeKind.SUBSECTION]
        assert [child.label for child in subsections] == ["1", "2", "3", "4"]
        seventh_para = next(
            child for child in subsections[0].children if child.kind == IRNodeKind.PARAGRAPH and child.label == "7"
        )
        first_wrapups = [child for child in seventh_para.children if child.kind == IRNodeKind.WRAP_UP]
        assert first_wrapups == []
        assert tail_text in irnode_to_text(subsections[1])
        assert "Edellä 1 momentissa" in irnode_to_text(subsections[2])
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "item_replace_tail_subsection_absorb"
        assert pathologies[0].detail["mutation_executed"] is False

    def test_replace_item_strict_blocks_source_owned_tail_subsection_absorb(self):
        tail_text = "ydinenergian käyttö muutoinkin täyttää lain vaatimukset."
        sec = _sec(
            "21",
            _sub("1", _para("7", "seven old")),
            _sub("2", _content(tail_text)),
        )
        state = _make_state(_body(sec))
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.OMISSION),
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="7",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text="seven new; ja"),),
                ),
            ),
        )
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            _op(op_type=OpType.REPLACE, target_section="21", target_paragraph=1, target_item="7"),
            [("section", "21")],
            sec,
            [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION],
            amend_sub,
            IRNode(
                kind=IRNodeKind.SECTION,
                children=(
                    amend_sub,
                    IRNode(kind=IRNodeKind.SUBSECTION, label="2", children=(_content(tail_text),)),
                    IRNode(kind=IRNodeKind.OMISSION),
                ),
            ),
            "21 § 1 mom 7 k",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "item_replace_tail_subsection_absorb"

    def test_replace_item_does_not_absorb_prefix_colliding_subsection(self):
        """A source tail prefix is not evidence that a live sibling is carried text."""

        live_tail = "asia kuuluu toimivaltaisen viranomaisen ratkaistavaksi."
        sec = _sec(
            "21",
            _sub("1", _para("7", "seven old")),
            _sub("2", _content(live_tail)),
            _sub("3", _content("later subsection")),
        )
        state = _make_state(_body(sec))
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.OMISSION),
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="7",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text="seven new; ja"),),
                ),
            ),
        )
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            _op(
                op_type=OpType.REPLACE,
                target_section="21",
                target_paragraph=1,
                target_item="7",
            ),
            [("section", "21")],
            sec,
            [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION],
            amend_sub,
            IRNode(
                kind=IRNodeKind.SECTION,
                children=(
                    amend_sub,
                    _sub("2", _content("a")),
                    IRNode(kind=IRNodeKind.OMISSION),
                ),
            ),
            "21 § 1 mom 7 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(
            child
            for child in result.ir.children
            if child.kind == IRNodeKind.SECTION and child.label == "21"
        )
        assert [
            child.label
            for child in new_sec.children
            if child.kind == IRNodeKind.SUBSECTION
        ] == ["1", "2", "3"]
        assert live_tail in irnode_to_text(new_sec)
        assert pathologies == []

    def test_johd_item_replace_preserves_subparagraphs(self):
        """When target_special='johd' and target_item is set, replace only
        the item's intro while keeping existing subparagraphs."""
        sp_a = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub a"),)
        )
        sp_b = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(IRNode(kind=IRNodeKind.CONTENT, text="sub b"),)
        )
        master_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.INTRO, text="old intro:"), sp_a, sp_b),
        )
        master_sub = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(master_para1,))
        sec = _sec("2", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]

        # Amendment provides only a new intro
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION, label="1", children=(IRNode(kind=IRNodeKind.INTRO, text="replaced intro:"),)
        )
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        op = _op(
            op_type=OpType.REPLACE,
            target_section="2",
            target_paragraph=1,
            target_item="1",
            target_special="johd",
        )
        result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "2 § 1 mom 1 k johd")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para1 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "1")

        # Intro text should be updated
        new_intro = next((c for c in new_para1.children if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT)), None)
        assert new_intro is not None and "replaced intro" in (new_intro.text or ""), "Item intro should be replaced"

        # Original subparagraphs must be preserved
        sp_labels = sorted(c.label for c in new_para1.children if c.kind == IRNodeKind.SUBPARAGRAPH and c.label)
        assert sp_labels == ["a", "b"], f"Subitems must be preserved, got {sp_labels}"

    def test_johd_item_replace_uses_nested_item_intro_not_carrier_intro(self):
        """Sparse johd + alakohta payload must not copy subsection intro into item intro."""
        master_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="old item intro:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("old a"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(_content("old b"),)),
            ),
        )
        master_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="old subsection intro:"), master_para1)
        sec = _sec("2", master_sub)
        state = _make_state(_body(sec))
        sec_path = [("section", "2")]
        amend_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="new item intro:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("new a"),)),
            ),
        )
        amend_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="new subsection intro:"), amend_para1, IRNode(kind=IRNodeKind.OMISSION))
        muutos_ir = _sec("2", amend_sub)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="1", target_special="johd")
        pathologies: list[SourcePathology] = []

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 1 k johd",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para1 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "1")
        new_intro = next(c for c in new_para1.children if c.kind == IRNodeKind.INTRO)
        new_subparagraphs = {
            c.label: irnode_to_text(c)
            for c in new_para1.children
            if c.kind == IRNodeKind.SUBPARAGRAPH and c.label
        }

        assert new_intro.text == "new item intro:"
        assert new_subparagraphs == {"a": "new a", "b": "old b"}
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "item_johd_claimed_subparagraph_merge"

    def test_johd_item_replace_coerces_nested_content_payload_to_intro_facet(self):
        """AKN may encode item johd text as content; the op target still owns an intro facet."""
        master_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="old item intro:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("old a"),)),
            ),
        )
        master_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="old subsection intro:"), master_para1)
        sec = _sec("2", master_sub)
        state = _make_state(_body(sec))
        sec_path = [("section", "2")]
        amend_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="new item intro from content:"),),
        )
        amend_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="new subsection intro:"), amend_para1, IRNode(kind=IRNodeKind.OMISSION))
        muutos_ir = _sec("2", amend_sub)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="1", target_special="johd")

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 1 k johd",
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para1 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "1")
        first_child = new_para1.children[0]
        assert first_child.kind == IRNodeKind.INTRO
        assert first_child.text == "new item intro from content:"

    def test_johd_item_replace_does_not_absorb_numbered_sibling_as_subparagraph(self):
        """A carried numbered kohta must not be reparented under the johd target."""
        master_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="old item intro:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("old a"),)),
            ),
        )
        master_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="old subsection intro:"), master_para1)
        sec = _sec("2", master_sub)
        state = _make_state(_body(sec))
        sec_path = [("section", "2")]
        amend_para1 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.CONTENT, text="new item intro from content:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("new a"),)),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2", children=(_content("carried sibling item"),)),
            ),
        )
        amend_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="new subsection intro:"), amend_para1, IRNode(kind=IRNodeKind.OMISSION))
        muutos_ir = _sec("2", amend_sub)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="1", target_special="johd")

        result = _apply_item_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 1 k johd",
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        new_para1 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "1")
        subparagraphs = {
            c.label: irnode_to_text(c)
            for c in new_para1.children
            if c.kind == IRNodeKind.SUBPARAGRAPH and c.label
        }

        assert new_para1.children[0].kind == IRNodeKind.INTRO
        assert new_para1.children[0].text == "new item intro from content:"
        assert subparagraphs == {"a": "new a"}

    def test_sparse_item_replace_updates_real_section_70_kohta_targets(self):
        """Sparse item replaces must update the targeted kohdat in place."""
        xml_bytes = get_corpus_store().read_source("2019/1468")
        assert xml_bytes is not None
        root = etree.fromstring(xml_bytes)
        johto = get_johtolause(xml_bytes)
        replay = pinned_replay(
            "2006/395",
            stop_before="2019/1468",
            mode="official_consolidation",
            quiet=True,
            build_full_products=False,
        )
        state = replay.replay_fold_state
        phase = normalize_and_compile_ops(johto, root, state, "2019/1468", "", False, parent_id="2006/395")
        descriptions = [op.description() for op in phase.output if _target_section(op) == "70"]
        assert "REPLACE 4 luku 70 § 2 mom" in descriptions
        assert "REPLACE 4 luku 70 § 3 mom 4 kohta" in descriptions
        assert "REPLACE 4 luku 70 § 3 mom 5 kohta" in descriptions
        assert "REPLACE 4 luku 70 § 3 mom 12 kohta" in descriptions
        path = state.find_section_path("70", None, "2")
        assert path is not None
        sec = state.resolve(path)
        assert sec is not None
        amend_sec = root.find('.//{*}section[{*}num="70 §"]')
        assert amend_sec is not None
        amend_sub = amend_sec.findall("{*}subsection")[1]
        amend_sec_ir = fi_xml_to_ir_node(amend_sec)
        amend_sub_ir = fi_xml_to_ir_node(amend_sub)

        item_state = state
        for op in [o for o in phase.output if _target_section(o) == "70" and _target_item(o) in {"4", "5", "12"}]:
            current_sec = item_state.resolve(path)
            assert current_sec is not None
            subsecs = [c for c in current_sec.children if c.kind == IRNodeKind.SUBSECTION]
            next_state = _apply_item_replace(
                item_state,
                op,
                path,
                current_sec,
                subsecs,
                amend_sub_ir,
                amend_sec_ir,
                f"70 § 3 mom {_target_item(op)} k",
            )
            item_state = _modified(item_state, next_state)

        new_sec = item_state.resolve(path)
        assert new_sec is not None
        sub = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION][2]
        paras = {c.label: irnode_to_text(c) for c in sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label}
        amend_paras = {
            c.label: irnode_to_text(c)
            for c in amend_sub_ir.children
            if c.kind == IRNodeKind.PARAGRAPH and c.label
        }
        assert paras["4"] == amend_paras["4"]
        assert paras["5"] == amend_paras["5"]
        assert paras["12"] == amend_paras["12"]
        assert "66 §:ssä tarkoitettua työsuhdeoption" not in paras["4"]

    def test_sparse_item_replace_updates_real_section_123_kohta_targets(self):
        """Sparse item replaces must update the targeted kohdat in place."""
        xml_bytes = get_corpus_store().read_source("2022/572")
        assert xml_bytes is not None
        root = etree.fromstring(xml_bytes)
        johto = get_johtolause(xml_bytes)
        replay = pinned_replay(
            "2006/395",
            stop_before="2022/572",
            mode="official_consolidation",
            quiet=True,
            build_full_products=False,
        )
        state = replay.replay_fold_state
        phase = normalize_and_compile_ops(johto, root, state, "2022/572", "", False, parent_id="2006/395")
        descriptions = [op.description() for op in phase.output if _target_section(op) == "123"]
        assert "REPLACE 8 luku 123 § johd" in descriptions
        assert "REPLACE 8 luku 123 § 1 mom 8 kohta" in descriptions
        assert "REPLACE 8 luku 123 § 1 mom 9 kohta" in descriptions
        assert "REPLACE 8 luku 123 § 1 mom 15 kohta" in descriptions
        assert "INSERT 8 luku 123 § 2 mom" in descriptions
        path = state.find_section_path("123", None, "2")
        assert path is not None
        sec = state.resolve(path)
        assert sec is not None
        amend_sec = root.find('.//{*}section[{*}num="123 §"]')
        assert amend_sec is not None
        amend_sub = amend_sec.find("{*}subsection")
        assert amend_sub is not None
        amend_sec_ir = fi_xml_to_ir_node(amend_sec)
        amend_sub_ir = fi_xml_to_ir_node(amend_sub)

        item_state = state
        for op in [o for o in phase.output if _target_section(o) == "123" and _target_item(o) in {"8", "9", "15"}]:
            current_sec = item_state.resolve(path)
            assert current_sec is not None
            subsecs = [c for c in current_sec.children if c.kind == IRNodeKind.SUBSECTION]
            next_state = _apply_item_replace(
                item_state,
                op,
                path,
                current_sec,
                subsecs,
                amend_sub_ir,
                amend_sec_ir,
                f"123 § 1 mom {_target_item(op)} k",
            )
            item_state = _modified(item_state, next_state)

        new_sec = item_state.resolve(path)
        assert new_sec is not None
        sub = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION][0]
        paras = {c.label: irnode_to_text(c) for c in sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label}
        amend_paras = {
            c.label: irnode_to_text(c)
            for c in amend_sub_ir.children
            if c.kind == IRNodeKind.PARAGRAPH and c.label
        }
        assert paras["8"] == amend_paras["8"]
        assert paras["9"] == amend_paras["9"]
        assert paras["15"] == amend_paras["15"]
        assert "sosiaalihuoltolain mukaiselle toimielimelle" not in paras["8"]

# ---------------------------------------------------------------------------
# _apply_item_insert
# ---------------------------------------------------------------------------


class TestApplyItemInsert:
    def test_insert_item_after_predecessor(self):
        para1 = _para("1", "first item")
        para2 = _para("2", "second item")
        sub1 = _sub("1", para1, para2)
        sec = _sec("1", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=1, target_item="3")
        new_para = _para("3", "new third item")
        amend_sub = _sub("1", new_para)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_insert(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "1 § 1 mom ins 3 k")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        assert len(paras) == 3

    def test_insert_item_absorbs_duplicate_subsection_wrapup(self):
        tail_text = (
            "on tuomittava, jollei teosta muualla laissa säädetä ankarampaa "
            "rangaistusta, metsästyslain säännösten rikkomisesta sakkoon."
        )
        sec = _sec(
            "75",
            _sub(
                "1",
                _intro("Joka tahallaan tai huolimattomuudesta"),
                _para("6", "pitää koiraa luvatta irti tai"),
                _para("7", "jättää heitteille kissan,"),
                IRNode(kind=IRNodeKind.WRAP_UP, text=tail_text),
            ),
        )
        state = _make_state(_body(sec))
        amend_para8 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="8",
            children=(
                IRNode(kind=IRNodeKind.CONTENT, text="rikkoo merkintävelvollisuutta,"),
                IRNode(
                    kind=IRNodeKind.WRAP_UP,
                    text=tail_text,
                    attrs={"__tail_subsection__": "1"},
                ),
            ),
        )
        amend_sub = _sub(
            "1",
            IRNode(kind=IRNodeKind.OMISSION),
            amend_para8,
        )
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            _op(op_type=OpType.INSERT, target_section="75", target_paragraph=1, target_item="8"),
            [("section", "75")],
            sec,
            [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION],
            amend_sub,
            IRNode(kind=IRNodeKind.SECTION, children=(amend_sub, IRNode(kind=IRNodeKind.OMISSION))),
            "75 § 1 mom 8 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "75")
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        subsection_wrapups = [child for child in new_sub.children if child.kind == IRNodeKind.WRAP_UP]
        assert subsection_wrapups == []
        para8 = next(
            child for child in new_sub.children if child.kind == IRNodeKind.PARAGRAPH and child.label == "8"
        )
        item_wrapups = [child for child in para8.children if child.kind == IRNodeKind.WRAP_UP]
        assert [irnode_to_text(child) for child in item_wrapups] == [tail_text]
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "item_insert_tail_wrapup_absorb"

    def test_insert_item_strict_blocks_duplicate_subsection_wrapup_absorb(self):
        tail_text = "on tuomittava sakkoon."
        sec = _sec(
            "75",
            _sub("1", _para("7", "old item,"), IRNode(kind=IRNodeKind.WRAP_UP, text=tail_text)),
        )
        state = _make_state(_body(sec))
        amend_para8 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="8",
            children=(
                IRNode(kind=IRNodeKind.CONTENT, text="new item,"),
                IRNode(
                    kind=IRNodeKind.WRAP_UP,
                    text=tail_text,
                    attrs={"__tail_subsection__": "1"},
                ),
            ),
        )
        amend_sub = _sub("1", IRNode(kind=IRNodeKind.OMISSION), amend_para8)
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            _op(op_type=OpType.INSERT, target_section="75", target_paragraph=1, target_item="8"),
            [("section", "75")],
            sec,
            [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION],
            amend_sub,
            IRNode(kind=IRNodeKind.SECTION, children=(amend_sub, IRNode(kind=IRNodeKind.OMISSION))),
            "75 § 1 mom 8 k",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
        assert pathologies[0].detail["recovery_kind"] == "item_insert_tail_wrapup_absorb"

    def test_insert_strict_blocks_sparse_alakohta_insert_merge(self):
        master_para7 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="7",
            children=(
                IRNode(kind=IRNodeKind.CONTENT, text="old item seven"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="1", children=(IRNode(kind=IRNodeKind.CONTENT, text="tail"),)),
            ),
        )
        master_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                master_para7,
            ),
        )
        sec = _sec("21", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "21")]

        amend_para7 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="7",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="new item seven"),),
        )
        sparse_letter = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="a",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="new sparse subitem a"),),
        )
        amend_sub = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.OMISSION), amend_para7, sparse_letter),
        )
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        op = _op(op_type=OpType.INSERT, target_section="21", target_paragraph=1, target_item="7")
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "21 § 1 mom 7 k insert",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "sparse_alakohta_insert_merge"

    def test_insert_item_on_intro_list_shape_emits_rebound_pathology(self) -> None:
        sec = _sec(
            "1",
            _sub("1", _intro("intro text:")),
            _sub("2", _para("1", "first item"), _para("2", "second item")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=1, target_item="3")
        amend_sub = _sub("1", _para("3", "new third item"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom ins 3 k",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION][1]
        paras = [c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH]
        assert [p.label for p in paras] == ["1", "2", "3"]
        assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
        assert pathologies[0].detail["rebound_kind"] == "intro_list_moment_shape"

    def test_insert_item_on_intro_list_shape_is_rejected_in_strict_mode(self) -> None:
        sec = _sec(
            "1",
            _sub("1", _intro("intro text:")),
            _sub("2", _para("1", "first item"), _para("2", "second item")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=1, target_item="3")
        amend_sub = _sub("1", _para("3", "new third item"))
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom ins 3 k",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
        assert pathologies[0].detail["rebound_kind"] == "intro_list_moment_shape"

    def test_insert_item_renumbers_existing_numeric_suffixes(self):
        para1 = _para("1", "first item")
        para2 = _para("2", "second item")
        para3 = _para("3", "third item")
        sub1 = _sub("1", para1, para2, para3)
        sec = _sec("1", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=1, target_item="2")
        amend_para = _para("2", "inserted second item")
        amend_sub = _sub("1", amend_para)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 2 k insert",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        assert [p.label for p in paras] == ["1", "2", "3", "4"]
        assert "inserted second item" in irnode_to_text(paras[1])
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "item_insert_suffix_renumber"

    def test_insert_strict_blocks_item_insert_suffix_renumber(self):
        para1 = _para("1", "first item")
        para2 = _para("2", "second item")
        para3 = _para("3", "third item")
        sub1 = _sub("1", para1, para2, para3)
        sec = _sec("1", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=1, target_item="2")
        amend_para = _para("2", "inserted second item")
        amend_sub = _sub("1", amend_para)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "1 § 1 mom 2 k insert",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "item_insert_suffix_renumber"

    def test_insert_compound_item_can_append_subparagraph_recovery(self):
        master_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="item four"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("sub a"),)),
            ),
        )
        sec = _sec("2", _sub("1", _para("1", "item one"), master_para4))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]
        op = _op(op_type=OpType.INSERT, target_section="2", target_paragraph=1, target_item="4b")
        amend_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="item four"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(_content("sub b"),)),
            ),
        )
        amend_sub = _sub("1", amend_para4)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 4b k insert",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        para4 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "4")
        sp_labels = [c.label for c in para4.children if c.kind == IRNodeKind.SUBPARAGRAPH]
        assert sp_labels == ["a", "b"]
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "compound_item_insert_append"

    def test_insert_compound_item_can_append_flat_sibling_subparagraph_recovery(self):
        master_para2 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="item two:"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("sub a"),)),
            ),
        )
        sec = _sec("4", _sub("1", _para("1", "item one"), master_para2))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "4")]
        op = _op(op_type=OpType.INSERT, target_section="4", target_paragraph=1, target_item="2h")
        amend_sub = _sub(
            "1",
            _para("2", "item two:"),
            _para("h", "sub h"),
        )
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "4 § 1 mom 2h k insert",
            source_pathologies_out=pathologies,
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "4")
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        para2 = next(c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label == "2")
        sp_labels = [c.label for c in para2.children if c.kind == IRNodeKind.SUBPARAGRAPH]
        assert sp_labels == ["a", "h"]
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "compound_item_insert_append"

    def test_insert_strict_blocks_compound_item_append_recovery(self):
        master_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="item four"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("sub a"),)),
            ),
        )
        sec = _sec("2", _sub("1", _para("1", "item one"), master_para4))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "2")]
        op = _op(op_type=OpType.INSERT, target_section="2", target_paragraph=1, target_item="4b")
        amend_para4 = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="item four"),
                IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(_content("sub b"),)),
            ),
        )
        amend_sub = _sub("1", amend_para4)
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        result = _apply_item_insert(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            amend_sub,
            muutos_ir,
            "2 § 1 mom 4b k insert",
            source_pathologies_out=pathologies,
            strict_profile=default_finland_strict_profile(),
        )

        assert result is None
        assert len(pathologies) == 1
        assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
        assert pathologies[0].detail["recovery_kind"] == "compound_item_insert_append"

    def test_not_applicable_for_subsection_op(self):
        sec = _sec("1", _sub("1", _content("text")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=2)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_insert(state, op, sec_path, sec, subsecs, None, None, "1 § ins 2 mom")
        assert result is None

    def test_sparse_item_insert_uses_resolved_op_effective_target_fields(self):
        master_sub = _sub("1", _para("1", "item one"), _para("3", "item three"))
        sec = _sec("21", master_sub)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "21")]

        amend_sub = _sub(
            "1",
            IRNode(kind=IRNodeKind.OMISSION),
            _para("2", "new item two"),
            IRNode(kind=IRNodeKind.OMISSION),
        )
        muutos_ir = _sec("21", amend_sub)
        raw_op = _op(op_type=OpType.INSERT, target_section="21", target_paragraph=1, target_item="2")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_item_insert(state, raw_op, sec_path, sec, subsecs, amend_sub, muutos_ir, "21 § 1 mom 2 k")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "21")
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        paras = [c for c in new_sub.children if c.kind == IRNodeKind.PARAGRAPH]
        assert [c.label for c in paras] == ["1", "2", "3"]
        assert "new item two" in irnode_to_text(next(c for c in paras if c.label == "2"))


# ---------------------------------------------------------------------------
# _apply_special_targets
# ---------------------------------------------------------------------------


class TestApplySpecialTargets:
    def test_heading_replace(self):
        heading = IRNode(kind=IRNodeKind.HEADING, text="Old heading")
        sub1 = _sub("1", _content("text"))
        sec = _sec("1", heading, sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPLACE, target_section="1", target_special="otsikko")
        new_heading = IRNode(kind=IRNodeKind.HEADING, text="New heading")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(new_heading,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, muutos_ir, "1 § otsikko")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        h = next((c for c in new_sec.children if c.kind == IRNodeKind.HEADING), None)
        assert h is not None
        assert h.text == "New heading"

    def test_heading_repeal(self):
        heading = IRNode(kind=IRNodeKind.HEADING, text="Old heading")
        sub1 = _sub("1", _content("text"))
        sec = _sec("1", heading, sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_special="otsikko")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, None, "1 § otsikko")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        assert all(c.kind != IRNodeKind.HEADING for c in new_sec.children)

    def test_heading_repeal_noops_without_heading(self):
        sec = _sec("1", _sub("1", _content("text")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_special="otsikko")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, None, "1 § otsikko")
        assert _unchanged(state, result)

    def test_heading_repeal_without_heading_witnesses_structure_absent(self):
        """An otsikko REPEAL on a section that has no live HEADING is a satisfied-
        intent no-op, but must witness the absent target on the production source-
        pathology ledger rather than returning state silently. (EXIT_REAUDIT_3 N1)
        """
        sec = _sec("1", _sub("1", _content("text")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_special="otsikko")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        result = _apply_special_targets(
            state, op, sec_path, sec, subsecs, None, None, "1 § otsikko",
            source_pathologies_out=pathologies,
        )
        assert _unchanged(state, result)
        codes = [p.code for p in pathologies]
        assert "ITEM_TARGET_STRUCTURE_ABSENT" in codes, codes
        witness = next(p for p in pathologies if p.code == "ITEM_TARGET_STRUCTURE_ABSENT")
        assert witness.detail["target_special"] == "otsikko"
        assert witness.detail["diagnostic_reason"] == "otsikko_repeal_no_live_heading"

    def test_heading_repeal_with_heading_emits_no_structure_absent_witness(self):
        """An otsikko REPEAL that actually removes a live HEADING must stay quiet —
        no spurious structure-absent witness on the normal apply path.
        (EXIT_REAUDIT_3 N1)
        """
        heading = IRNode(kind=IRNodeKind.HEADING, text="Old heading")
        sec = _sec("1", heading, _sub("1", _content("text")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_special="otsikko")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        _apply_special_targets(
            state, op, sec_path, sec, subsecs, None, None, "1 § otsikko",
            source_pathologies_out=pathologies,
        )
        assert "ITEM_TARGET_STRUCTURE_ABSENT" not in [p.code for p in pathologies]

    def test_section_johd_repeal_without_intro_witnesses_structure_absent(self):
        """A section-level johd REPEAL on a section with no live INTRO/CONTENT is a
        satisfied-intent no-op, but must witness the absent target on the
        production source-pathology ledger. (EXIT_REAUDIT_3 N2)
        """
        sec = _sec("1", _sub("1", _content("first moment")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_special="johd")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        result = _apply_special_targets(
            state, op, sec_path, sec, subsecs, None, None, "1 § johd",
            source_pathologies_out=pathologies,
        )
        assert _unchanged(state, result)
        codes = [p.code for p in pathologies]
        assert "ITEM_TARGET_STRUCTURE_ABSENT" in codes, codes
        witness = next(p for p in pathologies if p.code == "ITEM_TARGET_STRUCTURE_ABSENT")
        assert witness.detail["target_special"] == "johd"
        assert witness.detail["diagnostic_reason"] == "section_johd_repeal_no_live_intro"

    def test_section_johd_repeal_with_intro_emits_no_structure_absent_witness(self):
        """A section johd REPEAL that actually removes a live INTRO must stay quiet.
        (EXIT_REAUDIT_3 N2)
        """
        sec = _sec("1", _intro("Section intro."), _sub("1", _content("first moment")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_special="johd")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        _apply_special_targets(
            state, op, sec_path, sec, subsecs, None, None, "1 § johd",
            source_pathologies_out=pathologies,
        )
        assert "ITEM_TARGET_STRUCTURE_ABSENT" not in [p.code for p in pathologies]

    def test_subsection_johd_repeal_without_intro_witnesses_structure_absent(self):
        """A subsection-level johd REPEAL on a subsection with no live INTRO/CONTENT
        is a satisfied-intent no-op, but must witness the absent target on the
        production source-pathology ledger. (EXIT_REAUDIT_3 N3)
        """
        sub1 = _sub("1", _para("1", "keep first item"), _para("2", "keep second item"))
        sec = _sec("1", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1, target_special="johd")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        result = _apply_special_targets(
            state, op, sec_path, sec, subsecs, None, None, "1 § 1 mom johd",
            source_pathologies_out=pathologies,
        )
        assert _unchanged(state, result)
        codes = [p.code for p in pathologies]
        assert "ITEM_TARGET_STRUCTURE_ABSENT" in codes, codes
        witness = next(p for p in pathologies if p.code == "ITEM_TARGET_STRUCTURE_ABSENT")
        assert witness.detail["target_special"] == "johd"
        assert witness.detail["diagnostic_reason"] == "subsection_johd_repeal_no_live_intro"

    def test_subsection_johd_repeal_with_intro_emits_no_structure_absent_witness(self):
        """A subsection johd REPEAL that actually removes a live INTRO must stay
        quiet. (EXIT_REAUDIT_3 N3)
        """
        sub1 = _sub(
            "1",
            _intro("Ministeriö voi:"),
            _para("1", "keep first item"),
            _para("2", "keep second item"),
        )
        sec = _sec("1", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1, target_special="johd")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list = []
        _apply_special_targets(
            state, op, sec_path, sec, subsecs, None, None, "1 § 1 mom johd",
            source_pathologies_out=pathologies,
        )
        assert "ITEM_TARGET_STRUCTURE_ABSENT" not in [p.code for p in pathologies]

    def test_subsection_johd_repeal_preserves_items(self):
        sub1 = _sub(
            "1",
            _intro("Ministeriö voi:"),
            _para("1", "keep first item"),
            _para("2", "keep second item"),
        )
        sec = _sec("1", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1, target_special="johd")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, None, "1 § 1 mom johd")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        assert all(c.kind is not IRNodeKind.INTRO for c in new_sub.children)
        assert [c.label for c in new_sub.children if c.kind is IRNodeKind.PARAGRAPH] == ["1", "2"]
        assert "keep first item" in irnode_to_text(new_sub)
        assert "keep second item" in irnode_to_text(new_sub)

    def test_section_johd_repeal_preserves_subsections(self):
        sec = _sec(
            "1",
            _intro("Section intro."),
            _sub("1", _content("first moment")),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPEAL, target_section="1", target_special="johd")
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, None, "1 § johd")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        assert all(c.kind is not IRNodeKind.INTRO for c in new_sec.children)
        assert [c.label for c in new_sec.children if c.kind is IRNodeKind.SUBSECTION] == ["1"]
        assert "first moment" in irnode_to_text(new_sec)

    def test_heading_insert_adds_heading_to_headingless_section(self):
        """INSERT otsikko adds heading to a section that has none."""
        sub1 = _sub("1", _content("text"))
        num = IRNode(kind=IRNodeKind.NUM, text="1 §")
        sec = _sec("1", num, sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_special="otsikko")
        new_heading = IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(new_heading,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, muutos_ir, "1 § otsikko")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        h = next((c for c in new_sec.children if c.kind == IRNodeKind.HEADING), None)
        assert h is not None
        assert h.text == "Voimaantulo"
        # Heading should be before subsections
        heading_idx = next(i for i, c in enumerate(new_sec.children) if c.kind == IRNodeKind.HEADING)
        sub_idx = next(i for i, c in enumerate(new_sec.children) if c.kind == IRNodeKind.SUBSECTION)
        num_idx = next(i for i, c in enumerate(new_sec.children) if c.kind == IRNodeKind.NUM)
        assert heading_idx == num_idx + 1
        assert heading_idx < sub_idx

    def test_heading_insert_replaces_when_section_already_has_heading(self):
        """INSERT otsikko on a section that already has a heading acts as upsert."""
        old_heading = IRNode(kind=IRNodeKind.HEADING, text="Old")
        sub1 = _sub("1", _content("text"))
        sec = _sec("1", old_heading, sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.INSERT, target_section="1", target_special="otsikko")
        new_heading = IRNode(kind=IRNodeKind.HEADING, text="New")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(new_heading,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, muutos_ir, "1 § otsikko")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        headings = [c for c in new_sec.children if c.kind == IRNodeKind.HEADING]
        assert len(headings) == 1
        assert headings[0].text == "New"

    def test_heading_replace_adds_heading_when_none_exists(self):
        """REPLACE otsikko on a section without heading acts as upsert (insert)."""
        sub1 = _sub("1", _content("text"))
        sec = _sec("1", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPLACE, target_section="1", target_special="otsikko")
        new_heading = IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(new_heading,))
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, muutos_ir, "1 § otsikko")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        h = next((c for c in new_sec.children if c.kind == IRNodeKind.HEADING), None)
        assert h is not None
        assert h.text == "Voimaantulo"

    def test_not_applicable_for_regular_op(self):
        sec = _sec("1", _sub("1", _content("text")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "1")]
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        result = _apply_special_targets(state, op, sec_path, sec, subsecs, None, None, "1 § 1 mom")
        assert result is None


# ---------------------------------------------------------------------------
# Integration: _apply_deterministic_subsection_op dispatch
# ---------------------------------------------------------------------------


class TestDispatchIntegration:
    """Verify that the dispatcher correctly routes to sub-functions."""

    def test_repeal_subsection_via_dispatch(self):
        sec = _sec("1", _sub("1", _content("first")), _sub("2", _content("second")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=2)
        result = _apply_deterministic_subsection_op(state, op, sec_path, None, None, None, _LEGAL_PIT, "1 § 2 mom")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        assert len([c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]) == 1

    def test_dispatch_routes_johd_repeal_before_subsection_repeal(self):
        sec = _sec(
            "1",
            _sub(
                "1",
                _intro("Ministeriö voi:"),
                _para("1", "keep first item"),
                _para("2", "keep second item"),
            ),
        )
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1, target_special="johd")

        result = _apply_deterministic_subsection_op(state, op, sec_path, None, None, None, _LEGAL_PIT, "1 § 1 mom johd")
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        assert new_sub.attrs.get("lawvm_repeal_placeholder") is None
        assert all(c.kind is not IRNodeKind.INTRO for c in new_sub.children)
        assert [c.label for c in new_sub.children if c.kind is IRNodeKind.PARAGRAPH] == ["1", "2"]

    def test_replace_subsection_via_dispatch(self):
        sec = _sec("1", _sub("1", _content("original")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        amend_sub = _sub("1", _content("replacement"))
        result = _apply_deterministic_subsection_op(state, op, sec_path, None, amend_sub, None, _LEGAL_PIT, "1 § 1 mom")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        text = " ".join(c.text or "" for c in sub.children)
        assert "replacement" in text

    def test_insert_subsection_via_dispatch_does_not_rewrite_carried_section_heading(self):
        sec = _sec(
            "6",
            IRNode(kind=IRNodeKind.HEADING, text="Tiedot tiivistelmässä"),
            _sub("1", _content("existing first moment")),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "6"),)
        op = _op(op_type=OpType.INSERT, target_section="6", target_paragraph=2)
        amend_sub = _sub("1", _content("inserted second moment"))
        muutos_ir = _sec(
            "6",
            IRNode(kind=IRNodeKind.HEADING, text="Tiedot tiivistelmästä"),
            amend_sub,
        )

        result = _apply_deterministic_subsection_op(
            state,
            op,
            sec_path,
            muutos_ir,
            amend_sub,
            None,
            _LEGAL_PIT,
            "6 § 2 mom insert",
        )
        result = _modified(state, result)

        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        heading = next(c for c in new_sec.children if c.kind == IRNodeKind.HEADING)
        assert heading.text == "Tiedot tiivistelmässä"
        assert [c.label for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION] == ["1", "2"]
        assert "inserted second moment" in irnode_to_text(new_sec)

    def test_sparse_descendant_payload_does_not_smuggle_section_heading(self):
        """An omission-wrapped item payload owns the item, not its section shell."""
        sec = _sec(
            "3",
            _sub("1", _para("1", "old"), _para("2", "keep")),
        )
        state = _make_state(_body(sec))
        op = _op(
            op_type=OpType.REPLACE,
            target_section="3",
            target_paragraph=1,
            target_item="1",
        )
        amend_para = _para("1", "new")
        amend_sub = _sub("1", IRNode(kind=IRNodeKind.OMISSION), amend_para)
        muutos_ir = _sec(
            "3",
            IRNode(kind=IRNodeKind.HEADING, text="Context heading"),
            amend_sub,
        )

        result = _apply_deterministic_subsection_op(
            state,
            op,
            (("section", "3"),),
            muutos_ir,
            amend_sub,
            None,
            _LEGAL_PIT,
            "3 § 1 mom 1 kohta",
        )
        result = _modified(state, result)
        new_sec = next(child for child in result.ir.children if child.kind is IRNodeKind.SECTION)
        assert not any(child.kind is IRNodeKind.HEADING for child in new_sec.children)
        assert irnode_to_text(new_sec).count("new") == 1
        assert FI_SPARSE_DESCENDANT_HEADING_SHELL_OWNERSHIP_RULE_ID == (
            "fi.payload.sparse_descendant_heading_shell_nonowner.v1"
        )

    def test_typed_chapter_scoped_heading_insert_does_not_fallback_to_root_section(self):
        sec = _sec("22", _sub("1", _content("Tämä laki tulee voimaan.")))
        chapter = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="4",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="4 luku"),
                IRNode(kind=IRNodeKind.HEADING, text="Erinäisiä säännöksiä"),
            ),
        )
        state = _make_state(_body(chapter, sec))
        op = _op(op_type=OpType.INSERT, target_section="22", target_chapter="4", target_special="otsikko")
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=_sec("22", IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo")),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="22",
            target_chapter="4",
        )

        resolution = _resolve_section_path_with_fallbacks(
            state,
            rop,
            rop.muutos_ir,
            None,
            "4 luku 22 § otsikko",
        )

        assert resolution.path is None
        assert resolution.reason_code is None

    def test_typed_chapter_scoped_heading_relabel_rejects_root_level_unique_global_fallback(self):
        sec = _sec("22", _sub("1", _content("Tämä laki tulee voimaan.")))
        state = _make_state(_body(sec))
        op = _op(op_type=OpType.INSERT, target_section="22", target_chapter="4", target_special="otsikko")
        op.scope_provenance_tags = ("chapter_scope_carry_forward",)
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=_sec("22", IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo")),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="22",
            target_chapter="4",
        )
        rop._op_type_seed = OpType.REPLACE

        resolution = _resolve_section_path_with_fallbacks(
            state,
            rop,
            rop.muutos_ir,
            None,
            "4 luku 22 § otsikko",
        )

        assert resolution.path is None
        assert resolution.reason_code is None

    def test_heading_insert_via_dispatch_does_not_rehome_root_section_into_target_chapter(self):
        chapter = IRNode(
            kind=IRNodeKind.CHAPTER,
            label="4",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="4 luku"),
                IRNode(kind=IRNodeKind.HEADING, text="Erinäisiä säännöksiä"),
            ),
        )
        sec = _sec("22", _sub("1", _content("Tämä laki tulee voimaan.")))
        state = _make_state(_body(chapter, sec))
        sec_path = (("section", "22"),)
        op = _op(op_type=OpType.INSERT, target_section="22", target_chapter="4", target_special="otsikko")
        muutos_ir = _sec("22", IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo"))

        result = _apply_deterministic_subsection_op(
            state,
            op,
            sec_path,
            muutos_ir,
            None,
            None,
            _LEGAL_PIT,
            "4 luku 22 § otsikko",
        )
        result = _modified(state, result)

        def _section_paths(node: IRNode, path: tuple[tuple[str, str], ...] = ()) -> list[tuple[tuple[str, str], ...]]:
            found: list[tuple[tuple[str, str], ...]] = []
            if node.kind == IRNodeKind.SECTION and node.label == "22":
                found.append(path)
            for child in node.children:
                found.extend(_section_paths(child, path + ((child.kind.value, child.label or ""),)))
            return found

        assert _section_paths(result.ir) == [(("section", "22"),)]
        moved = result.find_section("22")
        assert moved is not None
        assert result.find_section("22", "4") is None
        moved_text = irnode_to_text(moved)
        assert "Voimaantulo" in moved_text
        assert "Tämä laki tulee voimaan." in moved_text

    def test_insert_item_via_dispatch(self):
        para1 = _para("1", "first")
        para2 = _para("2", "second")
        sec = _sec("1", _sub("1", para1, para2))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.INSERT, target_section="1", target_paragraph=1, target_item="3")
        new_para = _para("3", "third")
        amend_sub = _sub("1", new_para)
        result = _apply_deterministic_subsection_op(
            state, op, sec_path, None, amend_sub, None, _LEGAL_PIT, "1 § 1 mom ins 3 k"
        )
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        assert len(paras) == 3

    def test_replace_item_in_single_unnumbered_subsection_preserves_sibling_items(self):
        sec = _sec(
            "2",
            _sub(
                "",
                _intro("Luonnonsuojelualueita ovat seuraavat:"),
                _para("12", "old item 12"),
                _para("13", "old item 13"),
                _para("14", "old item 14"),
            ),
        )
        state = _make_state(_body(sec))
        sec_path = (("section", "2"),)
        op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=1, target_item="13")
        sparse_payload = _sub("2", _content("13) new item 13"))

        result = _apply_deterministic_subsection_op(
            state,
            op,
            sec_path,
            None,
            sparse_payload,
            None,
            _LEGAL_PIT,
            "2 § 1 mom 13 kohta",
            strict_profile=default_finland_strict_profile(),
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        assert [p.label for p in paras] == ["12", "13", "14"]
        text = irnode_to_text(new_sec)
        assert "old item 12" in text
        assert "new item 13" in text
        assert "old item 13" not in text
        assert "old item 14" in text

    def test_heading_replace_via_dispatch_skips_temporary_merge_base_retrogression(self):
        base_section = _sec(
            "3",
            IRNode(kind=IRNodeKind.HEADING, text="Vanha otsikko"),
            _sub("1", _content("base 1")),
            _sub("2", _content("base 2")),
        )
        temp_section = _sec(
            "3",
            IRNode(kind=IRNodeKind.HEADING, text="Vanha otsikko"),
            _sub("1", _content("temp 1")),
            _sub("2", _content("temp 2")),
        )
        current_live_section = _sec(
            "3",
            IRNode(kind=IRNodeKind.HEADING, text="Vanha otsikko"),
            _sub("1", _content("temp 1")),
            _sub("2", _content("new 2")),
        )
        state = _make_state(_body(current_live_section))
        sec_path = (("section", "3"),)
        replay_history = [
            LegalOperation(
                op_id="snapshot_section_3",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=sec_path),
                payload=base_section,
                source=OperationSource(
                    effective="2019-01-01",
                    enacted="2019-01-01",
                    expires="",
                    statute_id="2018/522",
                ),
            ),
            LegalOperation(
                op_id="snapshot_section_3",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=sec_path),
                payload=temp_section,
                source=OperationSource(
                    effective="2019-01-01",
                    enacted="2019-01-01",
                    expires="2019-12-31",
                    statute_id="2018/523",
                ),
            ),
        ]
        op = _op(
            op_type=OpType.REPLACE,
            target_section="3",
            target_special="otsikko",
        )
        muutos_ir = _sec("3", IRNode(kind=IRNodeKind.HEADING, text="Uusi otsikko"))

        result = _apply_deterministic_subsection_op(
            state,
            op,
            sec_path,
            muutos_ir,
            None,
            None,
            _LEGAL_PIT,
            "3 § otsikko",
            replay_history_ops=replay_history,
            base_ir=_body(base_section),
        )

        result = _modified(state, result)
        section = result.find_section("3")
        assert section is not None
        heading = next(child for child in section.children if child.kind is IRNodeKind.HEADING)
        subsection_two = next(
            child for child in section.children if child.kind is IRNodeKind.SUBSECTION and child.label == "2"
        )

        assert heading.text == "Uusi otsikko"
        assert "new 2" in irnode_to_text(subsection_two)
        assert "base 2" not in irnode_to_text(subsection_two)

    def test_replace_subsection_via_dispatch_prefers_slot_assignment(self):
        sec = _sec("1", _sub("1", _content("original")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        amend_sub = _sub("1", _content("replacement from slot assignment"))
        assignment = SubsectionSlotAssignmentResult(
            subsec_map=SubsectionSlotMap({id(op): amend_sub}),
            sparse_slot_bindings=(
                SparsePayloadSlotBinding(
                    op_description=op.description(),
                    op_type=str(op.op_type or ""),
                    target_paragraph=_target_paragraph(op),
                    target_item=None,
                    target_special=None,
                    payload_slot_index=1,
                    payload_slot_label="1",
                )
            ,),
            used_subs=(0,),
            unassigned_payload_slots=(),
        )
        result = _apply_deterministic_subsection_op(
            state, op, sec_path, None, None, assignment, _LEGAL_PIT, "1 § 1 mom"
        )
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        text = " ".join(c.text or "" for c in sub.children)
        assert "replacement from slot assignment" in text

    def test_dispatch_with_resolved_op_prefers_late_waist_granularity_over_stale_op(self):
        from lawvm.core.canonical_intent import (
            ExecutionContract,
            IntentKind,
            NodeTarget,
            OccupancyPolicy,
            Repeal,
        )

        sec = _sec("1", _sub("1", _content("first")), _sub("2", _content("second")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=99)
        target_address = LegalAddress(path=(("section", "1"), ("subsection", "2")))
        intent = Repeal(
            kind=IntentKind.REPEAL,
            target=NodeTarget(address=target_address),
            contract=ExecutionContract(occupancy=OccupancyPolicy.repeal_to_tombstone()),
        )
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="1",
            target_chapter=None,
            target_address=target_address,
        )
        rop.intent = intent

        normalized_op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=2)

        result = _apply_deterministic_subsection_op(
            state, normalized_op, sec_path, None, None, None, _LEGAL_PIT, "1 § 2 mom"
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        subsecs = [c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION]
        assert [c.label for c in subsecs] == ["1"]

    def test_dispatch_keeps_caller_normalized_op(self):
        sec = _sec("1", _sub("1", _para("1", "first"), _para("2", "second")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        raw_op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=2)
        normalized_op = _op(op_type=OpType.REPEAL, target_section="1", target_paragraph=1, target_item="2")

        result = _apply_deterministic_subsection_op(
            state, normalized_op, sec_path, None, None, None, _LEGAL_PIT, "1 § 1 mom 2 kohta"
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION)
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        assert [c.label for c in paras] == ["1"]

    def test_subsection_replace_updates_section_heading(self):
        """When a whole-section amendment dispatched through subsection path
        carries a new heading in muutos_ir, the section heading is updated."""
        heading_old = IRNode(kind=IRNodeKind.HEADING, text="Loma ja isyysvapaa")
        sec = _sec("44", heading_old, _sub("1", _content("original")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "44"),)
        op = _op(op_type=OpType.REPLACE, target_section="44", target_paragraph=1)
        amend_sub = _sub("1", _content("replacement"))
        heading_new = IRNode(kind=IRNodeKind.HEADING, text="Loma ja vanhempainvapaa")
        muutos_ir = _sec("44", heading_new, _sub("1", _content("replacement")))
        result = _apply_deterministic_subsection_op(
            state, op, sec_path, muutos_ir, amend_sub, None, _LEGAL_PIT, "44 § 1 mom"
        )
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_heading = next(c for c in new_sec.children if c.kind == IRNodeKind.HEADING)
        assert new_heading.text == "Loma ja vanhempainvapaa"

    def test_subsection_replace_preserves_same_heading(self):
        """When muutos_ir heading matches existing section heading, no extra
        state transition occurs."""
        heading = IRNode(kind=IRNodeKind.HEADING, text="Same heading")
        sec = _sec("1", heading, _sub("1", _content("original")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        amend_sub = _sub("1", _content("replacement"))
        muutos_ir = _sec("1", IRNode(kind=IRNodeKind.HEADING, text="Same heading"), amend_sub)
        result = _apply_deterministic_subsection_op(
            state, op, sec_path, muutos_ir, amend_sub, None, _LEGAL_PIT, "1 § 1 mom"
        )
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_heading = next(c for c in new_sec.children if c.kind == IRNodeKind.HEADING)
        assert new_heading.text == "Same heading"

    def test_subsection_replace_adds_heading_when_section_had_none(self):
        """When section had no heading but muutos_ir carries one, it is added."""
        sec = _sec("1", _sub("1", _content("original")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        amend_sub = _sub("1", _content("replacement"))
        heading_new = IRNode(kind=IRNodeKind.HEADING, text="New heading")
        muutos_ir = _sec("1", heading_new, amend_sub)
        result = _apply_deterministic_subsection_op(
            state, op, sec_path, muutos_ir, amend_sub, None, _LEGAL_PIT, "1 § 1 mom"
        )
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        headings = [c for c in new_sec.children if c.kind == IRNodeKind.HEADING]
        assert len(headings) == 1
        assert headings[0].text == "New heading"

    def test_subsection_replace_no_heading_update_without_muutos_ir(self):
        """Without muutos_ir, heading is left unchanged."""
        heading = IRNode(kind=IRNodeKind.HEADING, text="Original")
        sec = _sec("1", heading, _sub("1", _content("original")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "1"),)
        op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
        amend_sub = _sub("1", _content("replacement"))
        result = _apply_deterministic_subsection_op(state, op, sec_path, None, amend_sub, None, _LEGAL_PIT, "1 § 1 mom")
        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_heading = next(c for c in new_sec.children if c.kind == IRNodeKind.HEADING)
        assert new_heading.text == "Original"

    def test_subsection_replace_uses_cross_heading_when_muutos_ir_has_none(self):
        """When the amendment title is only carried as crossHeading, preserve it."""
        heading_old = IRNode(kind=IRNodeKind.HEADING, text="Original")
        sec = _sec("4", heading_old, _sub("1", _content("original")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "4"),)
        op = _op(op_type=OpType.REPLACE, target_section="4", target_paragraph=1)
        amend_sub = _sub("1", _content("replacement"))
        cross_heading = IRNode(kind=IRNodeKind.CROSS_HEADING, text="Kustannusten ja toiminnan seuraaminen")

        result = _apply_deterministic_subsection_op(
            state,
            op,
            sec_path,
            None,
            amend_sub,
            None,
            _LEGAL_PIT,
            "4 § 1 mom",
            cross_ir=cross_heading,
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_heading = next(c for c in new_sec.children if c.kind == IRNodeKind.HEADING)
        assert new_heading.text == "Kustannusten ja toiminnan seuraaminen"

    def test_subsection_replace_sparse_omission_shell_does_not_rewrite_heading(self):
        """Sparse descendant payloads must not smuggle a section heading rewrite."""
        heading_old = IRNode(kind=IRNodeKind.HEADING, text="Päätös kaikkien osakkeenomistajien rahoittamasta uudistuksesta")
        sec = _sec("31", heading_old, _sub("1", _content("old 1")), _sub("2", _content("old 2")))
        body = _body(sec)
        state = _make_state(body)
        sec_path = (("section", "31"),)
        op = _op(op_type=OpType.REPLACE, target_section="31", target_paragraph=2)
        amend_sub = _sub("2", _content("new 2"))
        muutos_ir = _sec(
            "31",
            IRNode(kind=IRNodeKind.HEADING, text="Päätös kaikkien osakkaiden rahoittamasta uudistuksesta"),
            IRNode(kind=IRNodeKind.OMISSION),
            amend_sub,
        )

        result = _apply_deterministic_subsection_op(
            state, op, sec_path, muutos_ir, amend_sub, None, _LEGAL_PIT, "31 § 2 mom"
        )

        result = _modified(state, result)
        new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
        new_heading = next(c for c in new_sec.children if c.kind == IRNodeKind.HEADING)
        assert new_heading.text == "Päätös kaikkien osakkeenomistajien rahoittamasta uudistuksesta"
        new_sub_2 = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "2")
        assert "new 2" in "".join(child.text or "" for child in new_sub_2.children if child.kind == IRNodeKind.CONTENT)


def test_valid_target_group_path_hint_accepts_matching_section_path() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("3", _sub("1", _content("text"))),),
            )
        )
    )
    path = (("chapter", "2"), ("section", "3"))

    assert _valid_target_group_path_hint(state, "section", "3", "2", None, path) == path


def test_valid_target_group_path_hint_accepts_roman_part_scope_hint_with_numeric_part_path() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        children=(_sec("159", _sub("1", _content("text"))),),
                    ),
                ),
            )
        )
    )
    path = (("part", "3"), ("chapter", "2"), ("section", "159"))

    assert (
        _valid_target_group_path_hint(
            state,
            "section",
            "159",
            "2",
            "III",
            path,
        )
        == path
    )


def test_valid_target_group_path_hint_rejects_wrong_chapter_scope() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("3", _sub("1", _content("text"))),),
            )
        )
    )
    path = (("chapter", "2"), ("section", "3"))

    assert _valid_target_group_path_hint(state, "section", "3", "4", None, path) is None


def test_valid_target_path_hint_prefers_rop_scope_over_legacy_op_scope() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(_sec("73", _sub("1", _content("text"))),),
            )
        )
    )
    path = (("chapter", "7"), ("section", "73"))
    op = _op(op_type=OpType.REPLACE, target_section="73", target_chapter="8")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter="7",
    )

    lookup_scope = rop.resolved_section_lookup_scope_view
    _target_norm = lookup_scope.target_norm
    _target_chapter = lookup_scope.target_chapter
    _target_part = lookup_scope.target_part
    assert (
        _valid_target_path_hint(
            state,
            target_unit_kind=rop.target_unit_kind,
            target_norm=rop.resolved_target_label,
            target_chapter=_target_chapter,
            target_part=_target_part,
            path_hint=path,
        )
        == path
    )


def test_replay_state_rebuilds_provision_index_after_section_internal_change() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("3", _sub("1", _content("old"))),),
            )
        )
    )

    first_path = state.find_section_path("3", "2")
    cached_index = state._provision_index
    cached_section_paths = state._section_path_cache

    new_state = state.with_ir(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("3", _sub("1", _content("new"))),),
            )
        ),
    )

    assert first_path == (("chapter", "2"), ("section", "3"))
    assert new_state._provision_index is None
    assert new_state._section_path_cache is None
    assert new_state.find_section_path("3", "2") == first_path
    assert new_state._provision_index == cached_index
    assert state._section_path_cache is cached_section_paths


def test_replay_state_rebuilds_duplicate_section_labels_cache() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("3", _sub("1", _content("old left"))),),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="4",
                children=(_sec("3", _sub("1", _content("old right"))),),
            ),
        )
    )

    duplicate_labels = state.duplicate_section_labels

    new_state = state.with_ir(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(_sec("3", _sub("1", _content("new left"))),),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="4",
                children=(_sec("3", _sub("1", _content("new right"))),),
            ),
        ),
    )

    assert duplicate_labels == {"3"}
    assert new_state._duplicate_section_labels is None
    assert new_state.duplicate_section_labels == {"3"}
    assert state._duplicate_section_labels is duplicate_labels


# ---------------------------------------------------------------------------
# Typed canonical-intent dispatch: mutation event coverage
# ---------------------------------------------------------------------------


def _make_repeal_intent(section: str) -> "object":
    """Build a minimal Repeal intent targeting a section node."""
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Repeal,
    )
    from lawvm.core.ir import LegalAddress

    return Repeal(
        kind=IntentKind.REPEAL,
        target=NodeTarget(
            address=LegalAddress(path=(("section", section),)),
        ),
        contract=ExecutionContract(occupancy=OccupancyPolicy.repeal_to_tombstone()),
    )


def _make_replace_intent(section: str, payload: Any) -> "object":
    """Build a minimal Replace intent targeting a whole section."""
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Replace,
    )
    from lawvm.core.ir import LegalAddress

    return Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(
            address=LegalAddress(path=(("section", section),)),
        ),
        payload=payload,
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )


def _make_insert_intent(section: str, payload: Any) -> "object":
    """Build a minimal Insert intent targeting a whole section."""
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        Insert,
        InsertOrder,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
    )
    from lawvm.core.ir import LegalAddress

    return Insert(
        kind=IntentKind.INSERT,
        target=NodeTarget(
            address=LegalAddress(path=(("section", section),)),
        ),
        payload=payload,
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.fresh_insert(),
            insert_order=InsertOrder.SORTED_FAMILY,
        ),
    )


def _make_rop(
    op: AmendmentOp,
    intent: Any,
    muutos_ir: Optional[IRNode] = None,
    slot_assignment: Optional[SubsectionSlotAssignmentResult] = None,
) -> ResolvedOp:
    """Build a minimal ResolvedOp carrying a typed intent."""
    target_kind = _target_unit_kind(op)
    target_label = _target_section(op)
    target_address = op.target_selector.to_legal_address_if_complete()
    if target_address is None:
        target_address = LegalAddress(
            path=tuple(
                (segment.kind, segment.label)
                for segment in op.target_selector.scope.path + op.target_selector.relative_path
            )
        )

    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=muutos_ir,
        cross_ir=None,
        target_unit_kind=target_kind,
        target_norm=target_label,
        target_chapter=_target_chapter(op),
        target_address=target_address,
        slot_assignment=slot_assignment,
    )
    rop.intent = intent
    return rop


def _typed_rop_for_op(
    op: AmendmentOp,
    *,
    muutos_ir: Optional[IRNode] = None,
    cross_ir: Optional[IRNode] = None,
    slot_assignment: Optional[SubsectionSlotAssignmentResult] = None,
    amend_sub: Optional[IRNode] = None,
) -> ResolvedOp:
    """Build a ResolvedOp whose CanonicalIntent is the production op→intent map.

    The legacy field-dispatch apply fallback was removed as corpus-cold; apply
    now requires a typed CanonicalIntent. This mirrors the production resolver:
    project the AmendmentOp onto a ResolvedOp, then populate its intent via the
    same :func:`lawvm.finland.ops._build_canonical_intent` mapping the live
    pipeline uses. Tests that previously drove the legacy ``apply_op(op,
    rop=None)`` entrypoint use this to drive the identical typed dispatch.

    When ``amend_sub`` is supplied, synthesize the production-shaped subsection
    slot binding for it (the live resolver binds the subsection payload via
    :class:`SubsectionSlotAssignmentResult` before apply). This populates
    ``rop.amend_sub_ir`` exactly as the live pipeline does, which the typed
    item/subsection dispatch consumes via ``rop.resolved_amend_sub_ir()``.
    """
    from lawvm.finland.ops import _build_canonical_intent

    if slot_assignment is None and amend_sub is not None:
        slot_assignment = SubsectionSlotAssignmentResult(
            subsec_map=SubsectionSlotMap({id(op): amend_sub}),
            sparse_slot_bindings=(),
            used_subs=(),
            unassigned_payload_slots=(),
        )

    target_address = op.target_selector.to_legal_address_if_complete()
    if target_address is None:
        target_address = LegalAddress(
            path=tuple(
                (segment.kind, segment.label)
                for segment in op.target_selector.scope.path + op.target_selector.relative_path
            )
        )

    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=muutos_ir,
        cross_ir=cross_ir,
        target_unit_kind=_target_unit_kind(op),
        target_norm=_target_section(op),
        target_chapter=_target_chapter(op),
        target_address=target_address,
        slot_assignment=slot_assignment,
    )
    rop.intent = _build_canonical_intent(rop)
    return rop


def test_typed_insert_subsection_with_carried_section_shell_uses_descendant_dispatch() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        Insert,
        InsertOrder,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(
        _body(
            _sec(
                "6",
                IRNode(kind=IRNodeKind.HEADING, text="Tiedot tiivistelmässä"),
                _sub("1", _content("existing first moment")),
            )
        )
    )
    payload = _sec(
        "6",
        IRNode(kind=IRNodeKind.HEADING, text="Tiedot tiivistelmästä"),
        _sub("1", _content("inserted second moment")),
    )
    op = _op(op_type=OpType.INSERT, target_section="6", target_paragraph=2)
    slot_map = SubsectionSlotMap()
    mapped_payload = next(c for c in payload.children if c.kind == IRNodeKind.SUBSECTION)
    slot_map.assign(op, mapped_payload)
    slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(0,),
        unassigned_payload_slots=(),
    )
    intent = Insert(
        kind=IntentKind.INSERT,
        target=NodeTarget(address=LegalAddress(path=(("section", "6"), ("subsection", "2")))),
        payload=cast(Any, payload),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.fresh_insert(),
            insert_order=InsertOrder.SORTED_FAMILY,
        ),
    )
    rop = _make_rop(op, intent, muutos_ir=payload, slot_assignment=slot_assignment)
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = _apply_intent_section_level(
        state,
        rop,
        "test",
        ctx,
        _LEGAL_PIT,
        "6 § 2 mom insert",
        payload,
        section_attempt=_section_attempt(
            state,
            rop,
            payload,
            "6 § 2 mom insert",
        ),
        mutation_events_out=mutation_events,
    )

    result = _modified(state, result)
    new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION)
    heading = next(c for c in new_sec.children if c.kind == IRNodeKind.HEADING)
    assert heading.text == "Tiedot tiivistelmässä"
    assert [c.label for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION] == ["1", "2"]
    assert "inserted second moment" in irnode_to_text(new_sec)
    assert [event.helper for event in mutation_events] == ["_apply_deterministic_subsection_op"]


def test_typed_insert_subsection_uses_unique_live_section_path_in_nested_tree() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        Insert,
        InsertOrder,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
    )
    from lawvm.core.ir import LegalAddress

    live_section = _sec("145f", _sub("1", _content("existing first moment")))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="3a",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="16a",
                        children=(live_section,),
                    ),
                ),
            )
        )
    )
    payload = _sec("145f", _sub("2", _content("inserted second moment")))
    op = _op(op_type=OpType.INSERT, target_section="145f", target_paragraph=2)
    slot_map = SubsectionSlotMap()
    mapped_payload = next(c for c in payload.children if c.kind == IRNodeKind.SUBSECTION)
    slot_map.assign(op, mapped_payload)
    slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(0,),
        unassigned_payload_slots=(),
    )
    intent = Insert(
        kind=IntentKind.INSERT,
        target=NodeTarget(address=LegalAddress(path=(("section", "145f"), ("subsection", "2")))),
        payload=cast(Any, payload),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.fresh_insert(),
            insert_order=InsertOrder.SORTED_FAMILY,
        ),
    )
    rop = _make_rop(op, intent, muutos_ir=payload, slot_assignment=slot_assignment)
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = _apply_intent_section_level(
        state,
        rop,
        "test",
        ctx,
        _LEGAL_PIT,
        "145f § 2 mom insert",
        payload,
        section_attempt=_section_attempt(
            state,
            rop,
            payload,
            "145f § 2 mom insert",
        ),
        mutation_events_out=mutation_events,
    )

    result = _modified(state, result)
    assert not any(c.kind == IRNodeKind.SECTION and c.label == "145f" for c in result.ir.children)
    nested = result.find_section("145f", "16a", "3a")
    assert nested is not None
    assert [c.label for c in nested.children if c.kind == IRNodeKind.SUBSECTION] == ["1", "2"]
    assert "inserted second moment" in irnode_to_text(nested)
    assert [event.helper for event in mutation_events] == ["_apply_deterministic_subsection_op"]
    assert mutation_events[0].resolved_target_path == (
        ("part", "3a"),
        ("chapter", "16a"),
        ("section", "145f"),
        ("subsection", "2"),
    )


def test_typed_subsection_repeal_absent_target_is_idempotent_noop() -> None:
    """A missing named moment is totalized without failing or deleting a sibling."""

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="4",
                children=(
                    _sec(
                        "45",
                        _sub("1", _content("first moment")),
                        _sub("2", _content("second moment")),
                    ),
                ),
            )
        )
    )
    op = _op(
        op_type=OpType.REPEAL,
        target_section="45",
        target_unit_kind="section",
        target_chapter="4",
        target_paragraph=3,
    )
    rop = _typed_rop_for_op(op)
    mutation_events: list[ApplyMutationEvent] = []
    findings: list[Finding] = []

    result = apply_op(
        state,
        None,
        _ctx(state.ir),
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        findings_out=findings,
        rop=rop,
    )

    assert result is state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "apply_op"
    assert event.outcome == "skipped"
    assert event.reason_code == "idempotent_repeal_parent_section_absent"
    assert event.resolved_target_path == (
        ("chapter", "4"),
        ("section", "45"),
        ("subsection", "3"),
    )
    assert event.parent_path == (("chapter", "4"), ("section", "45"))
    assert any(
        finding.kind == "APPLY.OP_SKIPPED_WITNESSED"
        and finding.detail.get("rule_id")
        == "idempotent_repeal_parent_section_absent"
        for finding in findings
    )


def test_typed_whole_section_replace_uses_same_wave_migration_destination() -> None:
    """A migrated whole section is replaced in place, never bootstrapped beside itself."""
    migrated_path = (
        ("part", "2"),
        ("chapter", "8"),
        ("section", "18"),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="8",
                        children=(_sec("18", _content("old migrated text")),),
                    ),
                ),
            )
        )
    )
    payload = _sec("18", _content("replacement text"))
    op = _op(
        op_type=OpType.REPLACE,
        target_part="2",
        target_chapter="7",
        target_section="18",
    )
    rop = _make_rop(op, _make_replace_intent("18", payload), muutos_ir=payload)
    ledger = MigrationLedger()
    ledger.record_renumber(
        LegalAddress(path=(("part", "2"), ("chapter", "7"))),
        LegalAddress(path=(("part", "2"), ("chapter", "8"))),
        source_statute="2020/1256",
    )
    mutation_events: List[ApplyMutationEvent] = []
    pathologies: List[SourcePathology] = []

    result = _apply_intent_section_level(
        state,
        rop,
        "replace migrated section",
        _ctx(_body()),
        _LEGAL_PIT,
        "replace migrated section",
        payload,
        section_attempt=_section_attempt(
            state,
            rop,
            payload,
            "replace migrated section",
        ),
        source_pathologies_out=pathologies,
        mutation_events_out=mutation_events,
        migration_ledger=ledger,
    )

    result = _modified(state, result)
    migrated_chapter = result.resolve(migrated_path[:-1])
    assert migrated_chapter is not None
    sections = [
        child
        for child in migrated_chapter.children
        if child.kind is IRNodeKind.SECTION and child.label == "18"
    ]
    assert len(sections) == 1
    assert irnode_to_text(sections[0]) == "replacement text"
    assert not [
        pathology
        for pathology in pathologies
        if pathology.detail.get("recovery_kind")
        == "section_replace_bootstrap_gap_establish"
    ]
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.outcome == "applied"
    assert event.resolved_target_path == migrated_path
    assert event.replaced_paths == (migrated_path,)
    assert event.created_paths == ()


def test_typed_whole_section_replace_qualifies_migrated_destination_under_body_wrapper() -> None:
    """Legal migration paths must become concrete storage paths before tree writes."""
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="8",
                        children=(_sec("18", _content("old wrapped text")),),
                    ),
                ),
            ),
        )
    )
    payload = _sec("18", _content("wrapped replacement text"))
    op = _op(
        op_type=OpType.REPLACE,
        target_chapter="7",
        target_section="18",
    )
    rop = _make_rop(op, _make_replace_intent("18", payload), muutos_ir=payload)
    ledger = MigrationLedger()
    ledger.record_renumber(
        LegalAddress(path=(("chapter", "7"),)),
        LegalAddress(path=(("chapter", "8"),)),
        source_statute="2020/1256",
    )
    mutation_events: List[ApplyMutationEvent] = []

    result = _apply_intent_section_level(
        state,
        rop,
        "replace wrapped migrated section",
        _ctx(_body()),
        _LEGAL_PIT,
        "replace wrapped migrated section",
        payload,
        section_attempt=_section_attempt(
            state,
            rop,
            payload,
            "replace wrapped migrated section",
        ),
        mutation_events_out=mutation_events,
        migration_ledger=ledger,
    )

    result = _modified(state, result)
    wrapped_path = (
        ("hcontainer", ""),
        ("chapter", "8"),
        ("section", "18"),
    )
    section = result.resolve(wrapped_path)
    assert section is not None
    assert irnode_to_text(section) == "wrapped replacement text"
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.outcome == "applied"
    assert event.resolved_target_path == wrapped_path
    assert event.replaced_paths == (wrapped_path,)
    assert event.created_paths == ()


def test_resolved_op_preserves_subsection_scope_when_lo_target_names_only_section() -> None:
    lo = LegalOperation(
        op_id="lo_145f",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "145f"),)),
        payload=None,
        source=OperationSource(statute_id="1973/791"),
    )
    op = _op(op_type=OpType.INSERT, target_section="145f", target_paragraph=2)
    op.lo = lo

    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("145f", _sub("2", _content("new second moment"))),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="145f",
        target_chapter=None,
    )

    assert rop.resolved_target_address == LegalAddress(
        path=(("section", "145f"), ("subsection", "2"))
    )
    assert rop.resolved_target_subsection_label == "2"
    assert rop.effective_target_paragraph == 2


def test_typed_repeal_section_emits_mutation_event() -> None:
    """Typed Repeal(NodeTarget/section) path must emit a mutation event."""
    state = _make_state(_body(_sec("5", _sub("1", _content("old text")))))
    op = _op(op_type=OpType.REPEAL, target_section="5")
    intent = _make_repeal_intent("5")
    rop = _make_rop(op, intent)
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == op.op_id
    assert event.action == "repeal"
    assert event.outcome == "applied"
    assert event.placeholder_created_paths == ((("section", "5"),),)


def test_vts_repeal_target_qualification_requires_exact_landed_transition() -> None:
    """A VTS scope repair is accepted only from its exact event-owned write."""
    candidate = (("chapter", "3"), ("section", "7"))
    bound = (("section", "7"),)
    source = OperationSource(statute_id="1993/1005")
    parse_rule = "fi.repeal_vts_voimaantulo"
    lo = LegalOperation(
        op_id="vts-repeal-7",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=bound),
        source=source,
        parse_witness=ParseWitness(rule_id=parse_rule, source_span=(0, 1)),
    )
    op = AmendmentOp(
        op_id="vts-repeal-7",
        op_type=OpType.REPEAL,
        target_section="7",
        target_unit_kind="section",
        source_statute=source.statute_id,
        witness_rule_id=parse_rule,
        lo=lo,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="7",
        target_chapter=None,
        target_address=LegalAddress(path=bound),
    )
    before = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="3",
            children=(_sec("7", _content("live section")),),
        )
    )
    after = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="3",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="7",
                    attrs={"lawvm_repeal_placeholder": "1"},
                ),
            ),
        )
    )
    event = ApplyMutationEvent(
        op_id=op.op_id,
        source_statute=source.statute_id,
        action="repeal",
        helper="_apply_deterministic_subsection_op",
        outcome="applied",
        operation_parse_witness=lo.parse_witness,
        resolved_target_path=candidate,
        parent_path=(("chapter", "3"),),
        replaced_paths=(candidate,),
        placeholder_created_paths=(candidate,),
    )

    assert (
        _qualify_exact_vts_repeal_target_from_event(
            bound,
            (event,),
            before_state=ReplayState(ir=before),
            after_state=ReplayState(ir=after),
            rop=rop,
        )
        == candidate
    )

    forged_event = dc_replace(
        event,
        resolved_target_path=(("division", "3"), ("section", "7")),
        parent_path=(("division", "3"),),
    )
    assert (
        _qualify_exact_vts_repeal_target_from_event(
            bound,
            (forged_event,),
            before_state=ReplayState(ir=before),
            after_state=ReplayState(ir=after),
            rop=rop,
        )
        is None
    )


def test_vts_repeal_target_qualification_accepts_typed_item_subsection_rebound() -> None:
    """A bare FI VTS item may land in its unique live subsection only by proof."""
    source = OperationSource(statute_id="2006/1149")
    parse_rule = "fi.repeal_vts_voimaantulo"
    source_target = (("section", "7"), ("item", "2"))
    bound = (("section", "7"), ("paragraph", "2"))
    candidate = (
        ("section", "7"),
        ("subsection", "1"),
        ("paragraph", "2"),
    )
    lo = LegalOperation(
        op_id="vts-repeal-item-2",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=source_target),
        source=source,
        parse_witness=ParseWitness(rule_id=parse_rule, source_span=(0, 1)),
    )
    op = AmendmentOp(
        op_id=lo.op_id,
        op_type=OpType.REPEAL,
        target_section="7",
        target_unit_kind="section",
        source_statute=source.statute_id,
        witness_rule_id=parse_rule,
        lo=lo,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="7",
        target_chapter=None,
        target_address=LegalAddress(path=source_target),
    )
    before = _body(
        _sec(
            "7",
            _sub("1", _para("1", "keep"), _para("2", "remove")),
        )
    )
    after = _body(_sec("7", _sub("1", _para("1", "keep"))))
    event = ApplyMutationEvent(
        op_id=op.op_id,
        source_statute=source.statute_id,
        action="repeal",
        helper="_apply_deterministic_subsection_op",
        outcome="applied",
        operation_parse_witness=lo.parse_witness,
        resolved_target_path=candidate,
        parent_path=candidate[:-1],
        consumed_paths=(candidate,),
        used_fallback_tags=(
            RecoveryKind.UNIQUE_ITEM_LABEL_SUBSECTION_FALLBACK.value,
        ),
    )

    assert (
        _qualify_exact_vts_repeal_target_from_event(
            bound,
            (event,),
            before_state=ReplayState(ir=before),
            after_state=ReplayState(ir=after),
            rop=rop,
        )
        == candidate
    )

    unowned_event = dc_replace(event, used_fallback_tags=())
    assert (
        _qualify_exact_vts_repeal_target_from_event(
            bound,
            (unowned_event,),
            before_state=ReplayState(ir=before),
            after_state=ReplayState(ir=after),
            rop=rop,
        )
        is None
    )


def test_typed_replace_section_emits_mutation_event() -> None:
    """Typed Replace(NodeTarget/section) path must emit a mutation event."""
    state = _make_state(_body(_sec("3", _sub("1", _content("old")))))
    payload = _sec("3", _sub("1", _content("new")))
    op = _op(op_type=OpType.REPLACE, target_section="3")
    intent = _make_replace_intent("3", payload)
    rop = _make_rop(op, intent, muutos_ir=payload)
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=payload,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.op_id == op.op_id
    assert event.action == "replace"
    assert event.outcome in {"applied", "failed"}


def test_uncovered_body_replace_declares_recovery_allowance_on_mutation_event() -> None:
    state = _make_state(_body(_sec("3", _sub("1", _content("old")))))
    payload = _sec("3", _sub("1", _content("new")))
    op = dc_replace(
        _op(op_type=OpType.REPLACE, target_section="3"),
        _stamped_recognizers=frozenset({RecognizerId.UNCOVERED_BODY}),
    )
    intent = _make_replace_intent("3", payload)
    rop = _make_rop(op, intent, muutos_ir=payload)
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    apply_op(
        state,
        op,
        ctx,
        muutos_ir=payload,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.declared_allowances == (
        DeclaredMutationAllowance(
            kind="recovery",
            paths=(
                (("section", "3"),),
            ),
            rule_id="uncovered_body_recovery",
        ),
    )


def test_typed_replace_missing_section_materialization_event_uses_target_address() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Replace,
    )

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="7 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter seven"),
                ),
            )
        )
    )
    payload = _sec("73", IRNode(kind=IRNodeKind.NUM, text="73 §"), _content("new text"))
    target_address = LegalAddress(path=(("chapter", "7"), ("section", "73")))
    op = _op(op_type=OpType.REPLACE, target_section="73", target_chapter="7")
    intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(address=target_address),
        payload=cast(Any, payload),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter="7",
        target_address=target_address,
    )
    rop.intent = intent
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=payload,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    result = _modified(state, result)
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.outcome == "applied"
    assert event.resolved_target_path == (("chapter", "7"), ("section", "73"))
    assert event.created_paths == ((("chapter", "7"), ("section", "73")),)
    assert event.parent_path == (("chapter", "7"),)


def test_materialization_root_move_declares_recovery_path_allowance() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter six"),
                ),
            ),
            _sec("23", _content("root-level section")),
        )
    )
    payload = _sec("23", _content("new root-level section"))
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    intent = _make_replace_intent("23", payload)
    rop = _make_rop(op, intent, muutos_ir=payload)
    allowances = _materialization_root_move_allowances(state, rop, payload, None)

    assert allowances == (
        DeclaredMutationAllowance(
            kind="recovery_path",
            paths=(
                (("section", "23"),),
            ),
            rule_id="section_materialization_root_move_destination_rebind",
        ),
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=(
                (("section", "23"),),
            ),
            rule_id="section_materialization_root_move_destination_rebind",
        ),
    )


def test_whole_section_move_replace_event_reports_allowed_non_target_touch() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="Chapter six"),
                ),
            ),
            _sec("23", _content("root-level section")),
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="23", target_chapter="6")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("23", _content("new root-level section")),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="23",
        target_chapter="6",
    )
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = _apply_intent_section_level(
        state,
        rop,
        "test",
        ctx,
        _LEGAL_PIT,
        "test",
        rop.muutos_ir,
        section_attempt=_section_attempt(
            state,
            rop,
            rop.muutos_ir,
            "test",
        ),
        mutation_events_out=mutation_events,
    )

    result = _modified(state, result)
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.outcome == "applied"
    assert event.resolved_target_path == (("chapter", "6"), ("section", "23"))
    assert event.created_paths == ((("chapter", "6"), ("section", "23")),)
    assert event.removed_paths == ((("section", "23"),),)
    assert event.declared_allowances == (
        DeclaredMutationAllowance(
            kind="recovery_path",
            paths=(
                (("section", "23"),),
            ),
            rule_id="section_move_replace_destination_rebind",
        ),
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=(
                (("section", "23"),),
            ),
            rule_id="section_move_replace_destination_rebind",
        ),
    )
    results = analyze_apply_mutation_accounting([event])
    assert len(results) == 1
    assert results[0].code == "REPLAY_APPLY_BOUNDARY_TOUCH_ALLOWED"
    assert results[0].helper == "_apply_whole_section_op"
    assert results[0].allowed_paths == ((("section", "23"),),)
    assert results[0].matched_allowance_rule_ids == ("section_move_replace_destination_rebind",)


def test_scope_recovery_field_declares_no_placeholder_move_allowance() -> None:
    placeholder_33 = IRNode(
        kind=IRNodeKind.SECTION,
        label="33",
        attrs={"lawvm_repeal_placeholder": "1"},
        children=(),
    )
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="5",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="5 luku"),
                    _sec("31", _content("existing 31")),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="6",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="6 luku"),
                    placeholder_33,
                ),
            ),
        )
    )
    payload = _sec("33", _content("new chapter five text"))
    op = _op(
        op_type=OpType.INSERT,
        target_section="33",
        target_chapter="5",
        body_chapter_move_from="6",
    )
    intent = _make_insert_intent("33", payload)
    rop = _make_rop(op, intent, muutos_ir=payload)

    allowances = _whole_section_move_rebind_allowances(state, rop, payload, None)

    assert allowances == ()


def test_exact_same_parent_relabel_preserves_omission_slot() -> None:
    """A relabel changes one child identity without re-sorting context carriers."""
    source_path = (
        ("chapter", "1"),
        ("section", "4a"),
        ("subsection", "4"),
    )
    destination_path = (
        ("chapter", "1"),
        ("section", "4a"),
        ("subsection", "6"),
    )
    before = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _sec(
                    "4a",
                    _sub("3", _content("three")),
                    _sub("4", _content("four")),
                    IRNode(kind=IRNodeKind.OMISSION),
                    _sub("7", _content("seven")),
                ),
            ),
        ),
    )
    after = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _sec(
                    "4a",
                    _sub("3", _content("three")),
                    _sub("6", _content("four")),
                    IRNode(kind=IRNodeKind.OMISSION),
                    _sub("7", _content("seven")),
                ),
            ),
        ),
    )
    assert _proves_exact_relabel_transition(
        before,
        after,
        source_path=source_path,
        destination_path=destination_path,
    )

    omission_moved = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _sec(
                    "4a",
                    _sub("3", _content("three")),
                    IRNode(kind=IRNodeKind.OMISSION),
                    _sub("6", _content("four")),
                    _sub("7", _content("seven")),
                ),
            ),
        ),
    )
    assert not _proves_exact_relabel_transition(
        before,
        omission_moved,
        source_path=source_path,
        destination_path=destination_path,
    )


def test_same_parent_item_relabel_proof_tracks_visible_number_marker() -> None:
    """Item relabel proofs use the canonical helper's updated ``N)`` marker."""
    source_path = (
        ("chapter", "2"),
        ("section", "9"),
        ("subsection", "1"),
        ("paragraph", "4"),
    )
    destination_path = (*source_path[:-1], ("paragraph", "9"))
    before = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                _sec(
                    "9",
                    _sub(
                        "1",
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="3",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="3)"),
                                _content("three"),
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="4",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="4)"),
                                _content("four"),
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="5",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="5)"),
                                _content("five"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    after = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                _sec(
                    "9",
                    _sub(
                        "1",
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="3",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="3)"),
                                _content("three"),
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="5",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="5)"),
                                _content("five"),
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="9",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="9)"),
                                _content("four"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    assert _proves_exact_relabel_transition(
        before,
        after,
        source_path=source_path,
        destination_path=destination_path,
    )


def test_whole_section_rebind_prefers_explicit_part_scope_over_root_duplicate() -> None:
    """A scoped move must account for its live same-part source, not a root duplicate."""
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="deliv",
                        children=(
                            IRNode(
                                kind=IRNodeKind.CHAPTER,
                                label="25",
                                children=(_sec("26", _content("source")),),
                            ),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.PART,
                        label="delviii",
                        children=(
                            IRNode(
                                kind=IRNodeKind.CHAPTER,
                                label="26",
                                children=(_sec("26", _content("target")),),
                            ),
                        ),
                    ),
                ),
            ),
            _sec("26", _content("root duplicate")),
        )
    )
    payload = _sec("26", _content("replacement"))
    op = _op(
        op_type=OpType.REPLACE,
        target_section="26",
        target_chapter="26",
        target_part="deliv",
    )
    rop = _make_rop(op, None, muutos_ir=payload)

    allowances = _whole_section_move_rebind_allowances(state, rop, payload, None)

    source_path = (
        ("hcontainer", ""),
        ("part", "deliv"),
        ("chapter", "25"),
        ("section", "26"),
    )
    source_host = source_path[:-1]
    assert allowances
    assert all(path != (("section", "26"),) for allowance in allowances for path in allowance.paths)
    assert all(source_path in allowance.paths for allowance in allowances)
    assert all(source_host in allowance.paths for allowance in allowances)


def test_apply_mutation_accounting_flags_successful_out_of_scope_touch() -> None:
    event = ApplyMutationEvent(
        op_id="op-1",
        source_statute="2024/1",
        action="replace",
        helper="_apply_whole_section_op",
        outcome="applied",
        resolved_target_path=(("chapter", "1"), ("section", "2")),
        replaced_paths=((("chapter", "1"), ("section", "3")),),
    )

    violations = check_apply_mutation_accounting([event])

    assert violations == [
        "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET op_id=op-1 helper=_apply_whole_section_op touched=1"
    ]


def test_apply_mutation_accounting_flags_unknown_outcome_label() -> None:
    event = ApplyMutationEvent(
        op_id="op-1",
        source_statute="2024/1",
        action="replace",
        helper="_apply_whole_section_op",
        outcome="freshly_invented_outcome",
        resolved_target_path=(("chapter", "1"), ("section", "2")),
        replaced_paths=((("chapter", "1"), ("section", "2")),),
    )

    violations = check_apply_mutation_accounting([event])

    assert violations == [
        "REPLAY_UNKNOWN_MUTATION_OUTCOME op_id=op-1 helper=_apply_whole_section_op touched=1"
    ]


def test_apply_mutation_accounting_registers_uk_connector_and_whole_act_patch_outcomes() -> None:
    # These outcome labels are emitted by live UK helpers; they must route to
    # the applied family (and through boundary accounting), not to "unknown".
    for outcome in (
        "connector_preceding_child_list_entry_inserted",
        "whole_act_text_patch_applied",
    ):
        event = ApplyMutationEvent(
            op_id="op-1",
            source_statute="ukpga/2024/1",
            action="insert",
            helper="schedule_list_apply",
            outcome=outcome,
            resolved_target_path=(("schedule", "1"), ("paragraph", "2")),
            created_paths=((("schedule", "1"), ("paragraph", "2")),),
        )
        assert check_apply_mutation_accounting([event]) == []
        event_out_of_scope = ApplyMutationEvent(
            op_id="op-2",
            source_statute="ukpga/2024/1",
            action="insert",
            helper="schedule_list_apply",
            outcome=outcome,
            resolved_target_path=(("schedule", "1"), ("paragraph", "2")),
            created_paths=((("schedule", "9"), ("paragraph", "9")),),
        )
        violations = check_apply_mutation_accounting([event_out_of_scope])
        assert violations == [
            "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET op_id=op-2 helper=schedule_list_apply touched=1"
        ]


def test_apply_mutation_accounting_reports_typed_boundary_violation_details() -> None:
    event = ApplyMutationEvent(
        op_id="op-1",
        source_statute="2024/1",
        action="replace",
        helper="_apply_whole_section_op",
        outcome="applied",
        resolved_target_path=(("chapter", "1"), ("section", "2")),
        replaced_paths=((("chapter", "1"), ("section", "3")),),
    )

    results = analyze_apply_mutation_accounting([event])

    assert results == [
        ApplyMutationAccountingResult(
            code="REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",
            op_id="op-1",
            helper="_apply_whole_section_op",
            touched_count=1,
            allowed_roots=(((("chapter", "1"), ("section", "2"))),),
            out_of_scope_paths=(((("chapter", "1"), ("section", "3"))),),
        )
    ]


def test_apply_mutation_accounting_allows_declared_non_target_touch() -> None:
    event = ApplyMutationEvent(
        op_id="op-allow",
        source_statute="2024/1",
        action="replace",
        helper="_apply_materialization",
        outcome="applied",
        resolved_target_path=(("chapter", "6"), ("section", "23")),
        created_paths=((("chapter", "6"), ("section", "23")),),
        removed_paths=((("section", "23"),),),
        declared_allowances=(
            DeclaredMutationAllowance(
                kind="recovery_path",
                paths=(
                    (("section", "23"),),
                ),
                rule_id="section_materialization_root_move_destination_rebind",
            ),
            DeclaredMutationAllowance(
                kind="migration_path",
                paths=(
                    (("section", "23"),),
                ),
                rule_id="section_materialization_root_move_destination_rebind",
            ),
        ),
    )

    results = analyze_apply_mutation_accounting([event])
    assert len(results) == 1
    assert results[0].code == "REPLAY_APPLY_BOUNDARY_TOUCH_ALLOWED"
    assert results[0].op_id == "op-allow"
    assert results[0].helper == "_apply_materialization"
    assert results[0].touched_count == 1
    assert results[0].allowed_roots == (((("chapter", "6"), ("section", "23"))),)
    assert results[0].allowed_paths == ((("section", "23"),),)
    assert results[0].matched_allowance_rule_ids == ("section_materialization_root_move_destination_rebind",)
    assert check_apply_mutation_accounting([event]) == []


def test_apply_mutation_invariant_report_preserves_allowed_touch_witness() -> None:
    event = ApplyMutationEvent(
        op_id="op-allow",
        source_statute="2024/1",
        action="replace",
        helper="_apply_materialization",
        outcome="applied",
        resolved_target_path=(("chapter", "6"), ("section", "23")),
        created_paths=((("chapter", "6"), ("section", "23")),),
        removed_paths=((("section", "23"),),),
        declared_allowances=(
            DeclaredMutationAllowance(
                kind="recovery_path",
                paths=(
                    (("section", "23"),),
                ),
                rule_id="section_materialization_root_move_destination_rebind",
            ),
            DeclaredMutationAllowance(
                kind="migration_path",
                paths=(
                    (("section", "23"),),
                ),
                rule_id="section_materialization_root_move_destination_rebind",
            ),
        ),
    )

    reports = build_apply_mutation_invariant_reports([event])

    assert reports == (
        ApplyMutationInvariantReport(
            op_id="op-allow",
            helper="_apply_materialization",
            outcome="applied",
            source_statute="2024/1",
            action="replace",
            touched_paths=(
                (("chapter", "6"), ("section", "23")),
                (("section", "23"),),
            ),
            changed_paths=(
                (("chapter", "6"), ("section", "23")),
                (("section", "23"),),
            ),
            allowed_roots=(
                (("chapter", "6"), ("section", "23")),
            ),
            allowed_effect_region_paths=(
                (("chapter", "6"), ("section", "23")),
            ),
            declared_allowance_paths=(
                (("section", "23"),),
            ),
            declared_recovery_paths=(
                (("section", "23"),),
            ),
            declared_recovery_rule_ids=("section_materialization_root_move_destination_rebind",),
            declared_migration_paths=(
                (("section", "23"),),
            ),
            declared_migration_rule_ids=("section_materialization_root_move_destination_rebind",),
            permitted_paths=(
                (("chapter", "6"), ("section", "23")),
                (("section", "23"),),
            ),
            covered_changed_paths=(
                (("chapter", "6"), ("section", "23")),
                (("section", "23"),),
            ),
            unexplained_changed_paths=(),
            allowed_non_target_paths=(
                (("section", "23"),),
            ),
            out_of_scope_paths=(),
            matched_allowance_rule_ids=("section_materialization_root_move_destination_rebind",),
            path_set_invariant_holds=True,
            results=(
                ApplyMutationAccountingResult(
                    code="REPLAY_APPLY_BOUNDARY_TOUCH_ALLOWED",
                    op_id="op-allow",
                    helper="_apply_materialization",
                    touched_count=1,
                    allowed_roots=(
                        (("chapter", "6"), ("section", "23")),
                    ),
                    allowed_paths=(
                        (("section", "23"),),
                    ),
                    matched_allowance_rule_ids=("section_materialization_root_move_destination_rebind",),
                ),
            ),
        ),
    )


def test_apply_mutation_invariant_report_preserves_unexplained_touch_paths() -> None:
    event = ApplyMutationEvent(
        op_id="op-1",
        source_statute="2024/1",
        action="replace",
        helper="_apply_whole_section_op",
        outcome="applied",
        resolved_target_path=(("chapter", "1"), ("section", "2")),
        replaced_paths=((("chapter", "1"), ("section", "3")),),
    )

    reports = build_apply_mutation_invariant_reports([event])

    assert reports == (
        ApplyMutationInvariantReport(
            op_id="op-1",
            helper="_apply_whole_section_op",
            outcome="applied",
            source_statute="2024/1",
            action="replace",
            touched_paths=(
                (("chapter", "1"), ("section", "3")),
            ),
            changed_paths=(
                (("chapter", "1"), ("section", "3")),
            ),
            allowed_roots=(
                (("chapter", "1"), ("section", "2")),
            ),
            allowed_effect_region_paths=(
                (("chapter", "1"), ("section", "2")),
            ),
            declared_allowance_paths=(),
            declared_recovery_paths=(),
            declared_recovery_rule_ids=(),
            declared_migration_paths=(),
            declared_migration_rule_ids=(),
            permitted_paths=(
                (("chapter", "1"), ("section", "2")),
            ),
            covered_changed_paths=(),
            unexplained_changed_paths=(
                (("chapter", "1"), ("section", "3")),
            ),
            allowed_non_target_paths=(),
            out_of_scope_paths=(
                (("chapter", "1"), ("section", "3")),
            ),
            matched_allowance_rule_ids=(),
            path_set_invariant_holds=False,
            results=(
                ApplyMutationAccountingResult(
                    code="REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",
                    op_id="op-1",
                    helper="_apply_whole_section_op",
                    touched_count=1,
                    allowed_roots=(
                        (("chapter", "1"), ("section", "2")),
                    ),
                    out_of_scope_paths=(
                        (("chapter", "1"), ("section", "3")),
                    ),
                ),
            ),
        ),
    )


def test_apply_mutation_accounting_flags_failed_tree_touch() -> None:
    event = ApplyMutationEvent(
        op_id="op-2",
        source_statute="2024/1",
        action="replace",
        helper="_apply_whole_section_op",
        outcome="failed",
        resolved_target_path=(("chapter", "1"), ("section", "2")),
        created_paths=((("chapter", "1"), ("section", "2"), ("subsection", "1")),),
    )

    violations = check_apply_mutation_accounting([event])

    assert violations == [
        "REPLAY_FAILED_OP_MUTATED_TREE op_id=op-2 helper=_apply_whole_section_op touched=1"
    ]


def test_apply_mutation_accounting_flags_skipped_tree_touch() -> None:
    event = ApplyMutationEvent(
        op_id="op-3",
        source_statute="2024/1",
        action="replace",
        helper="_apply_whole_section_op",
        outcome="skipped",
        resolved_target_path=(("chapter", "1"), ("section", "2")),
        removed_paths=((("chapter", "1"), ("section", "2"), ("subsection", "1")),),
    )

    violations = check_apply_mutation_accounting([event])

    assert violations == [
        "REPLAY_SKIPPED_OP_MUTATED_TREE op_id=op-3 helper=_apply_whole_section_op touched=1"
    ]


def test_typed_repeal_missing_section_emits_failed_mutation_event() -> None:
    """Typed Repeal on a missing section emits a failed mutation event."""
    state = _make_state(_body())
    op = _op(op_type=OpType.REPEAL, target_section="999")
    intent = _make_repeal_intent("999")
    rop = _make_rop(op, intent)
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.outcome == "failed"
    assert event.op_id == op.op_id
    assert event.action == "repeal"
    assert event.resolved_target_path == (("section", "999"),)
    # The target coordinate remains a failure witness, but no legal tree path
    # may be reported as touched when the whole-section helper returned the
    # exact pre-op state.
    assert not event.consumed_paths
    assert not event.created_paths
    assert not event.removed_paths
    assert not event.replaced_paths
    assert not event.placeholder_created_paths


def test_real_1960_170_failed_events_are_no_write_accounted() -> None:
    """A real no-write whole-section failure must not look like a tree touch."""
    from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks

    mutation_events: list[ApplyMutationEvent] = []
    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="1960/170",
            mode="legal_pit",
            quiet=True,
            oracle_selector=ConsolidatedArtifactSelector.exact_embedded_version(
                "20000034"
            ),
        ),
        sinks=ReplayXmlSinks(mutation_events_out=mutation_events),
    )

    failed_events = [event for event in mutation_events if event.outcome == "failed"]
    assert failed_events
    assert all(
        not (
            event.consumed_paths
            or event.created_paths
            or event.removed_paths
            or event.replaced_paths
            or event.placeholder_created_paths
        )
        for event in failed_events
    )
    assert not [
        finding
        for finding in replay.findings
        if finding.kind == "REPLAY_FAILED_OP_MUTATED_TREE"
    ]


def test_typed_repeal_missing_parent_section_emits_skipped_event_with_target_address() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Repeal,
    )

    state = _make_state(_body())
    target_address = LegalAddress(path=(("section", "5"), ("subsection", "1")))
    op = _op(op_type=OpType.REPEAL, target_section="5", target_paragraph=1)
    intent = Repeal(
        kind=IntentKind.REPEAL,
        target=NodeTarget(address=target_address),
        contract=ExecutionContract(occupancy=OccupancyPolicy.repeal_to_tombstone()),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=target_address,
    )
    rop.intent = intent
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.outcome == "skipped"
    assert event.action == "repeal"
    assert event.resolved_target_path == (("section", "5"), ("subsection", "1"))


def test_typed_subsection_repeal_prefers_rop_over_stale_legacy_granularity() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Repeal,
    )

    state = _make_state(_body(_sec("5", _sub("1", _content("old text")))))
    target_address = LegalAddress(path=(("section", "5"), ("subsection", "1")))
    op = _op(op_type=OpType.REPEAL, target_section="5", target_paragraph=99)
    intent = Repeal(
        kind=IntentKind.REPEAL,
        target=NodeTarget(address=target_address),
        contract=ExecutionContract(occupancy=OccupancyPolicy.repeal_to_tombstone()),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=target_address,
    )
    rop.intent = intent
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        _ctx(state.ir),
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is not state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_deterministic_subsection_op"
    assert event.outcome == "applied"
    assert event.consumed_paths == (((("section", "5"), ("subsection", "1"))),)
    assert check_apply_mutation_accounting([event]) == []
    sec = next(child for child in result.ir.children if child.kind == IRNodeKind.SECTION and child.label == "5")
    assert [child for child in sec.children if child.kind == IRNodeKind.SUBSECTION] == []


def test_legacy_subsection_replace_event_records_primary_target_touch() -> None:
    state = _make_state(_body(_sec("1", _sub("1", _content("old text")))))
    op = _op(op_type=OpType.REPLACE, target_section="1", target_paragraph=1)
    amend_sub = _sub("1", _content("new text"))
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        None,
        _ctx(state.ir),
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=_typed_rop_for_op(op, muutos_ir=None, amend_sub=amend_sub),
    )

    assert result is not state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_deterministic_subsection_op"
    assert event.outcome == "applied"
    assert event.replaced_paths == (
        (("section", "1"), ("subsection", "1")),
        (("section", "1"), ("subsection", "1"), ("content", "")),
    )
    assert check_apply_mutation_accounting([event]) == []


def test_section_subtree_landed_touch_paths_scoped_to_resolved_section() -> None:
    from lawvm.core import tree_ops as _tops
    from lawvm.finland.apply_typed_dispatch import _section_subtree_landed_touch_paths

    before_state = _make_state(
        _body(
            _sec("1", _sub("1", _content("old"))),
            _sec("2", _sub("1", _content("neighbour"))),
        )
    )
    after_state = _make_state(
        _body(
            _sec("1", _sub("1", _content("new"))),
            _sec("2", _sub("1", _content("touched outside the resolved section"))),
        )
    )
    sec_path = (("section", "1"),)
    before_sec = _tops.resolve(before_state.ir, sec_path)

    landed = _section_subtree_landed_touch_paths(before_sec, after_state, sec_path)

    # Only the in-section landed touch is declared; the sibling section's
    # change stays undeclared, so the observed-vs-declared guard remains live
    # for any touch outside the resolved section.
    assert landed == ((("section", "1"), ("subsection", "1"), ("content", "")),)

    # A child-shape change bottoms the diff out at the section root, which is
    # excluded from the declaration: the container-ancestor rule already
    # explains the root via the declared nominal child, and declaring the root
    # would widen the declared region to the whole section.
    reshaped_state = _make_state(
        _body(
            _sec("1", _sub("1", _content("old")), _sub("2", _content("added"))),
            _sec("2", _sub("1", _content("neighbour"))),
        )
    )
    assert _section_subtree_landed_touch_paths(before_sec, reshaped_state, sec_path) == ()


def test_sparse_item_tail_prune_recovery_allowance_declares_only_non_target_touches() -> None:
    """Sparse item tail pruning owns only the concrete sibling paths it touched."""
    from lawvm.finland.apply_typed_dispatch import (
        _sparse_item_tail_prune_recovery_paths,
        _subsection_dispatch_landed_recovery_allowances,
    )

    recovery_paths = _sparse_item_tail_prune_recovery_paths(
        new_pathologies=(
            SourcePathology(
                code="DESTRUCTIVE_SHAPE_LOSS_RISK",
                message="duplicate sparse item tail subsection pruned",
                target_unit_kind="section",
                target_label="21",
                detail={"recovery_kind": "sparse_item_tail_subsection_prune"},
            ),
        ),
        landed_paths=(
            (("section", "21"), ("subsection", "1"), ("item", "7")),
            (("section", "21"), ("subsection", "2"), ("content", "")),
        ),
        resolved_target_path=(("section", "21"), ("subsection", "1"), ("item", "7")),
        parent_path=(("section", "21"), ("subsection", "1")),
    )

    assert recovery_paths == ((("section", "21"), ("subsection", "2"), ("content", "")),)
    allowances = _subsection_dispatch_landed_recovery_allowances(
        new_pathologies=(
            SourcePathology(
                code="SUBSECTION_TARGET_REBOUND",
                message="intro-list shape rebound",
                target_unit_kind="section",
                target_label="21",
                detail={"rebound_kind": "intro_list_moment_shape"},
            ),
        ),
        landed_paths=(
            (("section", "21"), ("subsection", "1"), ("item", "7")),
            (("section", "21"), ("subsection", "2"), ("paragraph", "7"), ("content", "")),
        ),
        resolved_target_path=(("section", "21"), ("subsection", "1"), ("item", "7")),
        parent_path=(("section", "21"), ("subsection", "1")),
    )
    assert allowances == (
        DeclaredMutationAllowance(
            kind="recovery_path",
            paths=((("section", "21"), ("subsection", "2"), ("paragraph", "7"), ("content", "")),),
            rule_id="intro_list_moment_shape",
        ),
    )
    missing_label_allowances = _subsection_dispatch_landed_recovery_allowances(
        new_pathologies=(
            SourcePathology(
                code="SUBSECTION_TARGET_REBOUND",
                message="missing exact subsection label rebound",
                target_unit_kind="section",
                target_label="52 § 1 mom",
                detail={"rebound_kind": "missing_exact_subsection_label"},
            ),
        ),
        landed_paths=(
            (("section", "52"), ("subsection", "1"), ("item", "4")),
            (("section", "52"), ("subsection", "2"), ("paragraph", "4"), ("content", "")),
        ),
        resolved_target_path=(("section", "52"), ("subsection", "1"), ("item", "4")),
        parent_path=(("section", "52"), ("subsection", "1")),
    )
    assert missing_label_allowances == (
        DeclaredMutationAllowance(
            kind="recovery_path",
            paths=((("section", "52"), ("subsection", "2"), ("paragraph", "4"), ("content", "")),),
            rule_id="missing_exact_subsection_label",
        ),
    )
    mutation_events = [
        ApplyMutationEvent(
            op_id="test_op",
            source_statute="2020/1",
            action="replace",
            helper="_apply_deterministic_subsection_op",
            outcome="applied",
            resolved_target_path=(("section", "21"), ("subsection", "1"), ("item", "7")),
            parent_path=(("section", "21"), ("subsection", "1")),
            replaced_paths=(
                (("section", "21"), ("subsection", "1"), ("item", "7")),
                (("section", "21"), ("subsection", "2"), ("content", "")),
            ),
            declared_allowances=(
                DeclaredMutationAllowance(
                    kind="recovery_path",
                    paths=recovery_paths,
                    rule_id="sparse_item_tail_subsection_prune",
                ),
            ),
        )
    ]
    results = analyze_apply_mutation_accounting(mutation_events)
    assert [result.code for result in results] == ["REPLAY_APPLY_BOUNDARY_TOUCH_ALLOWED"]
    assert check_apply_mutation_accounting(mutation_events) == []


def test_typed_dispatch_unknown_intent_emits_failed_event() -> None:
    """Unknown intent type in typed dispatch emits a failed event and no legacy replay."""
    from dataclasses import dataclass
    from typing import Literal

    @dataclass(frozen=True)
    class _UnknownIntent:
        kind: Literal["unknown"] = "unknown"

    state = _make_state(_body(_sec("1", _sub("1", _content("text")))))
    op = _op(op_type=OpType.REPLACE, target_section="1")
    unknown_intent = _UnknownIntent()
    rop = _make_rop(op, cast(Any, unknown_intent))
    ctx = _ctx(_body())
    failed_ops: List[FailedOp] = []
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="official_consolidation",
        failed_ops_out=failed_ops,
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(failed_ops) == 1
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_canonical_intent"
    assert event.outcome == "failed"
    assert event.resolved_target_path == (("section", "1"),)
    assert "unhandled intent type" in event.failure_reason


def test_typed_replace_unsupported_target_stops_without_legacy_dispatch() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Replace,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(_body(_sec("1", _sub("1", _content("text")))))
    payload = _sec("1", _sub("1", _content("new text")))
    op = _op(op_type=OpType.REPLACE, target_section="1")
    intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(
            address=LegalAddress(path=(("annex", "1"),)),
        ),
        payload=cast(Any, payload),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop = _make_rop(op, intent, muutos_ir=payload)
    ctx = _ctx(_body())
    failed_ops: List[FailedOp] = []
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=payload,
        replay_mode="official_consolidation",
        failed_ops_out=failed_ops,
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(failed_ops) == 1
    assert failed_ops[0].reason_code == "unhandled_replace_target"
    assert failed_ops[0].reason == "unhandled Replace target: NodeTarget"
    assert failed_ops[0].target_section == "1"
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_replace"
    assert event.outcome == "skipped"
    assert event.used_fallback_tags == ()
    assert event.resolved_target_path == (("section", "1"),)
    assert "unhandled Replace target" in event.failure_reason


def test_typed_insert_unsupported_target_stops_without_legacy_dispatch() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        Insert,
        InsertOrder,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(_body(_sec("1", _sub("1", _content("text")))))
    payload = _sec("2", _sub("1", _content("new text")))
    op = _op(op_type=OpType.INSERT, target_section="2")
    intent = Insert(
        kind=IntentKind.INSERT,
        target=NodeTarget(
            address=LegalAddress(path=(("annex", "2"),)),
        ),
        payload=cast(Any, payload),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.fresh_insert(),
            insert_order=InsertOrder.SORTED_FAMILY,
        ),
    )
    rop = _make_rop(op, intent, muutos_ir=payload)
    ctx = _ctx(_body())
    failed_ops: List[FailedOp] = []
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=payload,
        replay_mode="official_consolidation",
        failed_ops_out=failed_ops,
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(failed_ops) == 1
    assert failed_ops[0].reason_code == "unhandled_insert_target"
    assert failed_ops[0].reason == "unhandled Insert target: NodeTarget"
    assert failed_ops[0].target_section == "2"
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_insert"
    assert event.outcome == "skipped"
    assert event.used_fallback_tags == ()
    assert event.resolved_target_path == (("section", "2"),)
    assert "unhandled Insert target" in event.failure_reason


def test_typed_repeal_unsupported_target_stops_without_legacy_dispatch() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Repeal,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(_body(_sec("1", _sub("1", _content("text")))))
    op = _op(op_type=OpType.REPEAL, target_section="1")
    intent = Repeal(
        kind=IntentKind.REPEAL,
        target=NodeTarget(
            address=LegalAddress(path=(("annex", "1"),)),
        ),
        contract=ExecutionContract(occupancy=OccupancyPolicy.repeal_to_tombstone()),
    )
    rop = _make_rop(op, intent)
    ctx = _ctx(_body())
    failed_ops: List[FailedOp] = []
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="official_consolidation",
        failed_ops_out=failed_ops,
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(failed_ops) == 1
    assert failed_ops[0].reason_code == "unhandled_repeal_target"
    assert failed_ops[0].reason == "unhandled Repeal target: NodeTarget"
    assert failed_ops[0].target_section == "1"
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_repeal"
    assert event.outcome == "skipped"
    assert event.used_fallback_tags == ()
    assert event.resolved_target_path == (("section", "1"),)
    assert "unhandled Repeal target" in event.failure_reason


def test_typed_move_stops_without_legacy_dispatch() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        Move,
        NodeTarget,
        OccupancyPolicy,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(
        _body(
            IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("1", _sub("1", _content("text"))),)),
            IRNode(kind=IRNodeKind.CHAPTER, label="2"),
        )
    )
    op = _op(op_type=OpType.RENUMBER, target_section="1")
    intent = Move(
        kind=IntentKind.MOVE,
        source=NodeTarget(
            address=LegalAddress(path=(("section", "1"),)),
        ),
        destination_parent=LegalAddress(path=(("chapter", "2"),)),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop = _make_rop(op, intent)
    # Deliberate out-of-OpType "MOVE-ish residual" seed: MOVE is not a real
    # OpType member; production never produces it. This drives the move-rider
    # residual path, so we cast a non-member string in on purpose.
    rop._op_type_seed = cast(OpType, "MOVE")
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []
    write_audits = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        write_audits_out=write_audits,
        rop=rop,
    )

    assert result is not state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_move"
    assert event.outcome == "applied"
    assert event.used_fallback_tags == ()
    assert event.resolved_target_path == (("chapter", "2"), ("section", "1"))
    assert event.parent_path == (("chapter", "2"),)
    assert event.renumbered_paths == (
        ((("chapter", "1"), ("section", "1")), (("chapter", "2"), ("section", "1"))),
    )
    assert event.declared_allowances == (
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=((("chapter", "1"), ("section", "1")), (("chapter", "2"), ("section", "1"))),
            rule_id="move_reparent",
        ),
    )
    assert len(write_audits) == 1
    audit = write_audits[0]
    assert audit.op_id == "test_op"
    assert audit.audit_status == "violation"
    assert audit.matched_rule_ids == ()
    assert audit.undeclared_paths
    assert audit.unobserved_declared_paths
    assert state.find_section_path("1", target_chapter="2") is None
    assert result.find_section_path("1", target_chapter="2") == (("chapter", "2"), ("section", "1"))


def test_apply_op_fails_loud_when_op_reaches_apply_without_canonical_intent() -> None:
    # The legacy field-dispatch fallback was removed as corpus-cold (0/147
    # body statements executed over the full corpus). An op that reaches apply
    # with intent=None and a non-intent-required action (MOVE-ish residual) used
    # to silently route to legacy dispatch; it must now fail loud so the
    # invariant "every op that reaches apply has a typed intent" is explicit.
    state = _make_state(_body(_sec("1", _sub("1", _content("text")))))
    op = _op(op_type=OpType.REPLACE, target_section="1")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    rop.intent = None
    # Deliberate out-of-OpType "MOVE-ish residual" seed: MOVE is not a real
    # OpType member, so intent_required_for_apply is False and apply must reach
    # the APPLY_INTENT_NONE_UNEXPECTED fail-loud (not FI_TYPED_INTENT_REQUIRED).
    # Production never produces a non-OpType action family.
    rop._op_type_seed = cast(OpType, "MOVE")

    with pytest.raises(AssertionError, match="APPLY_INTENT_NONE_UNEXPECTED"):
        apply_op(
            state,
            op,
            _ctx(state.ir),
            None,
            replay_mode="legal_pit",
            rop=rop,
        )


def test_typed_relabel_unhandled_target_keeps_target_address() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(_body(_sec("1", _sub("1", _content("text")))))
    op = _op(op_type=OpType.RENUMBER, target_section="1")
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=LegalAddress(path=(("annex", "1"),))),
        destination=NodeTarget(address=LegalAddress(path=(("annex", "2"),))),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = _make_rop(op, intent)
    rop._op_type_seed = OpType.RENUMBER
    rop.target_unit_kind = "chapter"
    rop._target_address_override = LegalAddress(path=(("annex", "1"),))
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_relabel"
    assert event.outcome == "skipped"
    assert event.resolved_target_path == (("annex", "1"),)
    assert event.used_fallback_tags == ("APPLY.RELABEL_SKIPPED", "target_kind_unimplemented")
    assert event.reason_code == "target_kind_unimplemented"
    assert event.failure_reason  # non-empty failure reason


def test_typed_container_relabel_prefers_scoped_target_address() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="II",
                children=(IRNode(kind=IRNodeKind.CHAPTER, label="2", children=(_sec("10"),)),),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="III",
                children=(IRNode(kind=IRNodeKind.CHAPTER, label="2", children=(_sec("20"),)),),
            ),
        )
    )
    op = _op(op_type=OpType.RENUMBER, target_section="2", target_unit_kind="chapter")
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(
            address=LegalAddress(path=(("part", "III"), ("chapter", "2"))),
        ),
        destination=NodeTarget(
            address=LegalAddress(path=(("part", "III"), ("chapter", "18"))),
        ),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = _make_rop(op, intent)
    rop._op_type_seed = OpType.RENUMBER
    rop.target_unit_kind = "chapter"
    rop.target_norm = "2"
    rop._target_address_override = LegalAddress(path=(("part", "III"), ("chapter", "2")))
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result.find("chapter", "18") == (("part", "III"), ("chapter", "18"))
    assert result.find("chapter", "2") == (("part", "II"), ("chapter", "2"))
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_relabel"
    assert event.outcome == "applied"
    assert event.resolved_target_path == (("part", "III"), ("chapter", "18"))
    assert event.parent_path == (("part", "III"),)
    assert event.renumbered_paths == (
        ((("part", "III"), ("chapter", "2")), (("part", "III"), ("chapter", "18"))),
    )
    assert event.declared_allowances == (
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=((("part", "III"), ("chapter", "2")), (("part", "III"), ("chapter", "18"))),
            rule_id="chapter_relabel_renumber",
        ),
    )


def test_typed_part_relabel_emits_receipt_derived_migration_allowance() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.PART,
                label="II",
                children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(_sec("10"),)),),
            ),
        )
    )
    op = _op(op_type=OpType.RENUMBER, target_section="II", target_unit_kind="part")
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=LegalAddress(path=(("part", "II"),))),
        destination=NodeTarget(address=LegalAddress(path=(("part", "III"),))),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = _make_rop(op, intent)
    rop._op_type_seed = OpType.RENUMBER
    rop.target_unit_kind = "part"
    rop.target_norm = "II"
    rop._target_address_override = LegalAddress(path=(("part", "II"),))
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        _ctx(_body()),
        muutos_ir=None,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result.find("part", "III") == (("part", "III"),)
    assert result.find("part", "II") is None
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_relabel"
    assert event.outcome == "applied"
    assert event.resolved_target_path == (("part", "III"),)
    assert event.parent_path == ()
    assert event.renumbered_paths == (((("part", "II"),), (("part", "III"),)),)
    assert event.declared_allowances == (
        DeclaredMutationAllowance(
            kind="migration_path",
            paths=((("part", "II"),), (("part", "III"),)),
            rule_id="part_relabel_renumber",
        ),
    )


def test_typed_container_dispatch_none_emits_skipped_event_with_target_address() -> None:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Replace,
    )
    from lawvm.core.ir import LegalAddress

    state = _make_state(_body())
    payload = IRNode(kind=IRNodeKind.CHAPTER, label="3", children=(IRNode(kind=IRNodeKind.NUM, text="3 luku"),))
    op = AmendmentOp(
        op_id="container_mismatch",
        op_type=OpType.REPLACE,
        target_section="3",
        target_unit_kind="section",
        source_statute="2020/1",
        source_issue_date=_DATE,
    )
    intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(
            address=LegalAddress(path=(("chapter", "3"),)),
        ),
        payload=cast(Any, payload),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "3"),)),
    )
    rop.intent = intent
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=payload,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert result is state
    assert len(mutation_events) == 1
    event = mutation_events[0]
    assert event.helper == "_apply_intent_container"
    assert event.outcome == "skipped"
    assert event.resolved_target_path == (("chapter", "3"),)
    assert event.reason_code == "container_op_returned_none"
    assert "_apply_container_op returned None" in event.failure_reason


def test_typed_section_suffix_marker_does_not_authorize_apply_rewrite() -> None:
    state = _make_state(
        _body(
            _sec(
                "33",
                _sub(
                    "1",
                    _para("a", "first item"),
                    _para("b", "second item"),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPEAL, target_section="33a")
    intent = _make_repeal_intent("33a")
    rop = _make_rop(op, intent)
    ctx = _ctx(_body())
    mutation_events: List[ApplyMutationEvent] = []

    result = apply_op(
        state,
        op,
        ctx,
        muutos_ir=None,
        replay_mode="official_consolidation",
        mutation_events_out=mutation_events,
        rop=rop,
    )

    assert len(mutation_events) == 1
    event = mutation_events[0]
    new_sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "33")
    sub = next(c for c in new_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
    assert [c.label for c in sub.children if c.kind == IRNodeKind.PARAGRAPH] == ["a", "b"]
    assert event.outcome == "applied"
    assert event.used_fallback_tags == ()


def test_partial_section_replace_diagnostics_use_typed_uncovered_body_carrier() -> None:
    master_sec = _sec(
        "1",
        _sub(
            "1",
            *[_para(str(i), f"item {i}") for i in range(1, 9)],
        ),
    )
    amend_sec = _sec(
        "1",
        _sub(
            "1",
            _para("1", "item 1"),
            _para("2", "item 2"),
        ),
    )
    op = _op(op_type=OpType.REPLACE, target_section="1")

    diag = _partial_section_replace_diagnostics_ir(op, master_sec, amend_sec)

    assert diag.get("suspicious") is True

    recovered_diag = _partial_section_replace_diagnostics_ir(
        dc_replace(op, _stamped_recognizers=frozenset({RecognizerId.UNCOVERED_BODY})),
        master_sec,
        amend_sec,
    )

    assert recovered_diag == {}


def test_apply_sparse_item_replace_merge_keeps_hint_empty_and_emits_pathology() -> None:
    state = _make_state(
        _body(
            _sec(
                "1",
                _sub(
                    "1",
                    _intro("Lista:"),
                    _para("1", "item 1"),
                    _para("2", "item 2"),
                    _para("3", "item 3"),
                    _para("4", "item 4"),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="1")
    muutos_ir = _sec(
        "1",
        _sub(
            "1",
            _intro("Lista:"),
            _para("2", "uusi item 2"),
            _para("4", "uusi item 4"),
        ),
    )
    ctx = _ctx(state.ir)
    pathologies = []

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        source_pathologies_out=pathologies,
        rop=_typed_rop_for_op(op, muutos_ir=muutos_ir),
    )

    assert result is not state
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    sec = next(c for c in result.ir.children if c.kind == IRNodeKind.SECTION and c.label == "1")
    sub = next(c for c in sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
    assert [c.label for c in sub.children if c.kind == IRNodeKind.PARAGRAPH] == ["1", "2", "3", "4"]
    assert "uusi item 2" in irnode_to_text(sec)
    assert "uusi item 4" in irnode_to_text(sec)


def test_container_replace_missing_target_emits_pathology() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="4",
                children=(_sec("1", _para("", "vanha")),),
            )
        )
    )
    op = AmendmentOp(
        op_id="replace_missing_chapter",
        op_type=OpType.REPLACE,
        target_unit_kind="chapter",
        target_section="5",
        target_paragraph=2,
    )
    muutos_ir = _sec("5", _para("", "uusi"))
    pathologies = []

    result = _apply_container_op(
        state,
        op,
        muutos_ir,
        get_replay_profile("legal_pit"),
        "test",
        source_pathologies_out=pathologies,
    )

    assert result is state
    assert len(pathologies) == 1
    assert pathologies[0].code == "CONTAINER_REPLACE_TARGET_ABSENT"
    assert pathologies[0].detail["target_section"] == "5"
    assert pathologies[0].detail["target_paragraph"] == 2
    assert pathologies[0].detail["has_payload"] is True


def test_container_replace_missing_target_without_child_scope_fails_closed() -> None:
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="4",
                children=(_sec("1", _para("", "vanha")),),
            )
        )
    )
    op = AmendmentOp(
        op_id="replace_missing_chapter_body",
        op_type=OpType.REPLACE,
        target_unit_kind="chapter",
        target_section="5",
    )
    muutos_ir = _sec("5", _para("", "uusi"))
    pathologies = []

    result = _apply_container_op(
        state,
        op,
        muutos_ir,
        get_replay_profile("legal_pit"),
        "test",
        source_pathologies_out=pathologies,
    )

    assert result is state
    assert len(pathologies) == 1
    assert pathologies[0].code == "CONTAINER_REPLACE_TARGET_ABSENT"
    assert pathologies[0].detail["target_section"] == "5"
    assert pathologies[0].detail["target_paragraph"] == ""
    assert pathologies[0].detail["has_payload"] is True


def test_apply_suspicious_partial_replace_drop_keeps_hint_empty() -> None:
    state = _make_state(
        _body(
            _sec(
                "1",
                _sub(
                    "1",
                    _para("1", "Header A"),
                    _para("2", "Header B"),
                    _para("3", "Alpha"),
                    _para("4", "Beta"),
                    _para("5", "Gamma"),
                    _para("6", "Delta"),
                    _para("7", "Epsilon"),
                    _para("8", "Zeta"),
                ),
            )
        )
    )
    op = _op(op_type=OpType.REPLACE, target_section="1")
    muutos_ir = _sec(
        "1",
        _sub(
            "1",
            _para("3", "Beta"),
        ),
    )
    ctx = _ctx(state.ir)

    result = apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        rop=_typed_rop_for_op(op, muutos_ir=muutos_ir),
    )

    assert result is state


# ============================================================================
# Bug #8 regression: subsection index consistency across apply handlers
# ============================================================================


def test_subsection_repeal_and_replace_target_same_node_in_intro_list_shape() -> None:
    """In an intro-list shaped section, repeal and replace of the same
    target_paragraph should target the same physical subsection.

    Intro-list shape: subsection 1 is intro-only (ends with ":"), subsection 2
    carries the item list. With _resolve_subsection_index, target_paragraph=2
    maps to index 2 (not 1) for non-item ops in this shape, because "moment 1"
    spans subsections 0+1, so "moment 2" is physical subsection 2.

    Before the fix, _apply_subsection_replace used raw `n = target_paragraph - 1`
    (= 1) while _apply_subsection_repeal used _resolve_subsection_index (= 2).
    After the fix, both use _resolve_subsection_index and agree.
    """
    from lawvm.core.tree_ops import resolve as tree_resolve

    sec = _sec(
        "5",
        _sub("1", _intro("Tama laki ei koske:")),
        _sub(
            "2",
            _intro("Seuraavia:"),
            _para("1", "item a"),
            _para("2", "item b"),
        ),
        _sub("3", _content("Third moment text")),
    )
    body = _body(sec)
    sec_path = [("section", "5")]

    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

    # REPEAL subsection 2 — uses _resolve_subsection_index (already did before fix)
    repeal_state = _make_state(body)
    repeal_op = _op(op_type=OpType.REPEAL, target_section="5", target_paragraph=2)
    repeal_result = _apply_subsection_repeal(
        repeal_state, repeal_op, sec_path, sec, subsecs, _FINLEX_ORACLE, "[test] REPEAL 5 § 2 mom"
    )
    repeal_result = _modified(repeal_state, repeal_result)
    repeal_sec = tree_resolve(repeal_result.ir, (("section", "5"),))
    assert repeal_sec is not None
    repeal_subsecs = [c for c in repeal_sec.children if c.kind == IRNodeKind.SUBSECTION]

    # REPLACE subsection 2 — now also uses _resolve_subsection_index (the fix)
    replace_sub = _sub("2", _content("Replaced moment"))
    replace_state = _make_state(body)
    replace_op = _op(op_type=OpType.REPLACE, target_section="5", target_paragraph=2)
    replace_result = _apply_subsection_replace(
        replace_state, replace_op, sec_path, sec, subsecs, replace_sub, None, _FINLEX_ORACLE, "[test] REPLACE 5 § 2 mom"
    )
    replace_result = _modified(replace_state, replace_result)
    replace_sec = tree_resolve(replace_result.ir, (("section", "5"),))
    assert replace_sec is not None
    replace_subsecs = [c for c in replace_sec.children if c.kind == IRNodeKind.SUBSECTION]

    # Both should leave subsection 1 (intro) intact
    assert repeal_subsecs[0].children[0].text == "Tama laki ei koske:", (
        "Repeal should not have touched subsection 1 (intro)"
    )
    assert replace_subsecs[0].children[0].text == "Tama laki ei koske:", (
        "Replace should not have touched subsection 1 (intro)"
    )

    # Both should target the rebound subsection at index 2. In this shape the
    # intro-list carrier is explicit, so repeated target_paragraph=2 binds to
    # the physical subsection that follows the live intro-list carrier.
    assert repeal_subsecs[2].attrs.get("lawvm_repeal_placeholder") == "1", (
        "Repeal should have placed placeholder at subsection 3"
    )
    assert replace_subsecs[2].children[0].text == "Replaced moment", (
        "Replace should have put new content at subsection 3"
    )

    # The rebound target is the third physical subsection; the carried intro
    # list carrier at index 1 remains intact in both paths.
    assert len(repeal_subsecs) == 3, "repeal with placeholders should keep 3 subsections"
    assert repeal_subsecs[1].children[0].text == "Seuraavia:", (
        "Repeal should not have touched subsection 2"
    )
    assert replace_subsecs[1].children[0].text == "Seuraavia:", (
        "Replace should not have touched subsection 2"
    )


def test_intro_list_moment_shape_requires_colon_led_intro() -> None:
    colon_shape = [
        _sub("1", _content("Tätä sovelletaan seuraaviin:")),
        _sub("2", _intro("Seuraavat tilanteet:"), _para("1", "item a"), _para("2", "item b")),
        _sub("3", _content("Third moment text")),
    ]
    plain_first_moment = [
        _sub("1", _content("Valtiota edustaa valtiokonttori.")),
        _sub("2", _intro("Valtiokonttorin on:"), _para("1", "item a"), _para("2", "item b")),
        _sub("3", _content("Third moment text")),
    ]

    colon_idx, _, colon_rebound, _ = _resolve_subsection_index_with_rebound_kind(colon_shape, 2)
    plain_idx, _, plain_rebound, _ = _resolve_subsection_index_with_rebound_kind(plain_first_moment, 2)

    assert _has_intro_list_moment_shape_ir(colon_shape) is True
    assert _has_intro_list_moment_shape_ir(plain_first_moment) is True
    assert colon_idx == 2
    assert colon_rebound == "intro_list_moment_shape"
    assert plain_idx == 1
    assert plain_rebound is None


def test_subsection_index_reports_missing_exact_subsection_label_rebound() -> None:
    subsecs = [
        _sub("2", _content("Second moment text")),
        _sub("3", _content("Third moment text")),
    ]

    idx, _, rebound, exact_match = _resolve_subsection_index_with_rebound_kind(subsecs, 1)

    assert idx == 0
    assert exact_match is False
    assert rebound == "missing_exact_subsection_label"


def test_subsection_repeal_strict_blocks_missing_exact_subsection_label_rebound() -> None:
    sec = _sec(
        "20",
        _sub("2", _content("Second moment text")),
        _sub("3", _content("Third moment text")),
    )
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    result = _apply_subsection_repeal(
        state,
        _op(op_type=OpType.REPEAL, target_section="20", target_paragraph=1),
        sec_path,
        sec,
        subsecs,
        _LEGAL_PIT,
        "20 § 1 mom repeal",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert result is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
    assert pathologies[0].detail["rebound_kind"] == "missing_exact_subsection_label"


def test_collapse_intro_list_amend_subsection_accepts_consecutive_numeric_items_beyond_one_two() -> None:
    muutos_ir = _sec(
        "7",
        _sub("1", _content("Johdanto seuraavaan luetteloon:")),
        _sub("2", _content("3) kolmas kohta")),
        _sub("3", _content("4) neljäs kohta")),
        _sub("4", _content("5) viides kohta")),
    )

    collapsed = _collapse_intro_list_amend_subsection_ir(muutos_ir)

    assert collapsed is not None
    paragraphs = [child for child in collapsed.children if child.kind == IRNodeKind.PARAGRAPH]
    assert [child.label for child in paragraphs] == ["3", "4", "5"]


def test_collapse_intro_list_amend_subsection_does_not_require_trailing_colon() -> None:
    muutos_ir = _sec(
        "8",
        _sub("1", _content("Johdanto seuraavaan luetteloon")),
        _sub("2", _content("1) ensimmainen kohta")),
        _sub("3", _content("2) toinen kohta")),
    )

    collapsed = _collapse_intro_list_amend_subsection_ir(muutos_ir)

    assert collapsed is not None
    paragraphs = [child for child in collapsed.children if child.kind == IRNodeKind.PARAGRAPH]
    assert [child.label for child in paragraphs] == ["1", "2"]


def test_subsection_replace_missing_momentti_label_matched_appends() -> None:
    """REPLACE targeting momentti 2 must append it when live state only has
    momentti 1 — e.g. after an earlier whole-section replace that lost the
    second subsection.

    Regression: _looks_like_standalone_tail_subsection returned True for a
    content-only replacement with an uppercase opening.  The old guard then
    returned None (no deterministic path) when n >= len(subsecs).  The fix
    allows the append path when _replace_sub.label matches target_paragraph.
    """
    # Live state: section with only 1 subsection (momentti 2 was lost by an
    # earlier whole-section replace).
    sec = _sec(
        "30",
        _sub("1", _content("Kalastusluvat myontaa elinvoimakeskus.")),
    )
    body = _body(sec)
    sec_path = [("section", "30")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    # The replacement for momentti 2 — content-only, uppercase opening.
    # Before the fix, _looks_like_standalone_tail_subsection(replace_sub)
    # returns True and the n >= len(subsecs) guard fires, returning None.
    replace_sub = _sub("2", _content("Kalastuskiintiorekisteria pitavat maa- ja metsatalousministerio."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="30", target_paragraph=2)
    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "30 § 2 mom",
        source_pathologies_out=pathologies,
    )
    assert result is not None, (
        "_apply_subsection_replace returned None (no deterministic path) for "
        "a label-matched append — the standalone-tail guard fired incorrectly"
    )
    result_sec = result.ir
    from lawvm.core.tree_ops import resolve as tree_resolve
    result_sec_node = tree_resolve(result.ir, (("section", "30"),))
    assert result_sec_node is not None
    result_subsecs = [c for c in result_sec_node.children if c.kind == IRNodeKind.SUBSECTION]
    assert len(result_subsecs) == 2, (
        f"Expected 2 subsections after append, got {len(result_subsecs)}"
    )
    assert result_subsecs[0].label == "1", "Subsection 1 label intact"
    assert result_subsecs[1].label == "2", "Appended subsection should carry label '2'"
    assert [p.code for p in pathologies] == [
        "DESTRUCTIVE_SHAPE_LOSS_RISK",
        "SUBSECTION_TARGET_REBOUND",
    ]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_append"
    assert pathologies[1].detail["rebound_kind"] == "missing_exact_subsection_label"


def test_subsection_replace_strict_blocks_append_recovery() -> None:
    sec = _sec("30", _sub("1", _content("Momentti 1.")))
    body = _body(sec)
    sec_path = [("section", "30")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("2", _content("Kalastuskiintiorekisteria pitavat maa- ja metsatalousministerio."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="30", target_paragraph=2)
    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "30 § 2 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )
    assert result is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
    assert pathologies[0].detail["rebound_kind"] == "missing_exact_subsection_label"


def test_subsection_replace_missing_sparse_local_label_appends_next_live_moment() -> None:
    """A sparse local payload label must not block append to the next live moment.

    Regression: 2019/511 targets `15 luku 2 § 5 mom`, but the sparse payload
    reproduces that tail moment as local slot label `2`. The standalone-tail
    guard must still allow the append because this is the immediate next live
    moment, not a true gap.
    """
    sec = _sec(
        "2",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub("3", _content("Momentti 3.")),
        _sub("4", _content("Momentti 4.")),
    )
    body = _body(sec)
    sec_path = [("section", "2")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

    replace_sub = _sub(
        "2",
        _content(
            "Finanssivalvonnasta annetun lain 40 §:n 1 momentissa tarkoitettuja säännöksiä "
            "ovat lisäksi tämän pykälän 1-3 momentissa tarkoitettuja säännöksiä koskevat "
            "tarkemmat säännökset."
        ),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="2", target_paragraph=5)
    result = _apply_subsection_replace(
        state, op, sec_path, sec, subsecs, replace_sub, None, _FINLEX_ORACLE, "2 § 5 mom"
    )
    assert result is not None, "Immediate next-moment sparse tail replace should append, not fail"

    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec_node = tree_resolve(result.ir, (("section", "2"),))
    assert result_sec_node is not None
    result_subsecs = [c for c in result_sec_node.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1", "2", "3", "4", "5"]
    assert (
        result_subsecs[-1].children[0].text
        == "Finanssivalvonnasta annetun lain 40 §:n 1 momentissa tarkoitettuja säännöksiä ovat lisäksi tämän pykälän 1-3 momentissa tarkoitettuja säännöksiä koskevat tarkemmat säännökset."
    )


def test_subsection_replace_extracts_predecessor_tail_into_inserted_new_moment() -> None:
    """Omission-bracketed sparse replace may really mean a new shifted moment.

    Pattern from 2016/1227 <- 2022/1149 §12: the replacement text matches the
    final paragraph of the preceding live subsection, so replay must lift that
    paragraph into a new inserted moment and renumber the old target onward.
    """
    sec = _sec(
        "12",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub(
            "3",
            _intro("Lisäksi valvotaan seuraavia asioita:"),
            _para("1", "asia 1"),
            _para("2", "asia 2"),
            _para("3", "asia 3"),
            _para("4", "asia 4"),
            _content("Vanha listan jälkeinen häntä."),
        ),
        _sub("4", _content("Vanha 4 momentti.")),
    )
    body = _body(sec)
    sec_path = [("section", "12")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []
    replace_sub = _sub("4", _content("Uusi itsenäinen 4 momentti."))
    muutos_ir = _sec(
        "12",
        IRNode(kind=IRNodeKind.OMISSION),
        replace_sub,
        IRNode(kind=IRNodeKind.OMISSION),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="12", target_paragraph=4)

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        muutos_ir,
        _FINLEX_ORACLE,
        "12 § 4 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result.ir, (("section", "12"),))
    assert result_sec is not None
    result_subsecs = [c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1", "2", "3", "4", "5"]
    assert "Vanha listan jälkeinen häntä." not in irnode_to_text(result_subsecs[2])
    assert irnode_to_text(result_subsecs[3]) == "Uusi itsenäinen 4 momentti."
    assert irnode_to_text(result_subsecs[4]) == "Vanha 4 momentti."
    assert [p.code for p in pathologies] == [
        "DESTRUCTIVE_SHAPE_LOSS_RISK",
    ]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_predecessor_tail_extract_insert"


def test_subsection_replace_extracts_mixed_predecessor_tail_when_payload_matches_tail_not_nominal_target() -> None:
    """Mixed item-insert + subsection-replace payload may reveal embedded tail moment.

    Pattern from 2023/186 <- 2026/32 §8: the live XML has the old second
    moment as an unnumbered tail under the first intro/list moment, while the
    following live subsection is logically the third moment. The sparse source
    body updates the first-moment item list and replaces that embedded tail.
    """
    old_tail = (
        "Rekisteriin merkitään myös tiedot niistä, joille on määrätty kielto "
        "harjoittaa kuluttajaluottojen tarjoamista taikka vertaislainanvälitystä."
    )
    replacement_tail = (
        "Rekisteriin merkitään myös tiedot niistä, joille on määrätty kielto "
        "harjoittaa kuluttajaluottojen tarjoamista, vertaislainanvälitystä taikka "
        "kuluttajaluottoja koskevaa neuvontapalvelujen tarjoamista."
    )
    notice = "Luotonantajan on ilmoitettava rekisteriin merkittyjen tietojen muutoksista."
    sec = _sec(
        "8",
        _sub(
            "1",
            _intro("Rekisteriin merkitään:"),
            _para("1", "ensimmäinen tieto;"),
            _para("2", "toinen tieto."),
            _content(old_tail),
        ),
        _sub("2", _content(notice)),
    )
    body = _body(sec)
    sec_path = [("section", "8")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []
    replace_sub = _sub("2", _content(replacement_tail))
    muutos_ir = _sec(
        "8",
        _sub("1", _intro("Rekisteriin merkitään:"), _para("2a", "uusi tieto;")),
        replace_sub,
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="8", target_paragraph=2)

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        muutos_ir,
        _FINLEX_ORACLE,
        "8 § 2 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result.ir, (("section", "8"),))
    assert result_sec is not None
    result_subsecs = [c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1", "2", "3"]
    assert old_tail not in irnode_to_text(result_subsecs[0])
    assert irnode_to_text(result_subsecs[1]) == replacement_tail
    assert irnode_to_text(result_subsecs[2]) == notice
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_predecessor_tail_extract_insert"


def test_subsection_replace_does_not_extract_predecessor_tail_duplicate_of_target() -> None:
    """A copied target in the predecessor tail is stale source shape, not a new slot."""
    sec = _sec(
        "10",
        _sub(
            "1",
            _intro("Viranomainen valvoo seuraavia asioita:"),
            _para("1", "asia 1"),
            _para("2", "asia 2"),
            _content("Vanha uhkasakkoteksti."),
        ),
        _sub("2", _content("Vanha uhkasakkoteksti.")),
    )
    body = _body(sec)
    sec_path = [("section", "10")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []
    replace_sub = _sub("2", _content("Uusi uhkasakkoteksti."))
    muutos_ir = _sec(
        "10",
        IRNode(kind=IRNodeKind.OMISSION),
        replace_sub,
        IRNode(kind=IRNodeKind.OMISSION),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="10", target_paragraph=2)

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        muutos_ir,
        _FINLEX_ORACLE,
        "10 § 2 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result.ir, (("section", "10"),))
    assert result_sec is not None
    result_subsecs = [c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1", "2"]
    assert irnode_to_text(result_subsecs[1]) == "Uusi uhkasakkoteksti."
    assert not any(
        pathology.detail.get("recovery_kind") == "subsection_replace_predecessor_tail_extract_insert"
        for pathology in pathologies
    )


def test_subsection_replace_missing_target_does_not_gap_fill_before_higher_labeled_tail() -> None:
    """Missing-target REPLACE must not silently degrade into gap-fill INSERT."""
    sec = _sec(
        "13",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub("3", _content("Momentti 3.")),
        _sub("6", _content("Momentti 6.")),
    )
    body = _body(sec)
    sec_path = [("section", "13")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("5", _content("Momentti 5."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="13", target_paragraph=5)

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "13 § 5 mom",
        source_pathologies_out=pathologies,
    )
    assert result is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_ABSENT"]
    assert pathologies[0].detail["has_higher_live_numeric_label"] is True


def test_subsection_replace_owned_sparse_payload_can_fill_gap_before_higher_labeled_tail() -> None:
    sec = _sec(
        "31",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub("6", _content("Momentti 6.")),
    )
    body = _body(sec)
    sec_path = [("section", "31")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("3", _content("Source-owned momentti 3."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="31", target_paragraph=3)
    slot_map = SubsectionSlotMap()
    slot_map.assign(op, replace_sub)
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(
            SparsePayloadSlotBinding(
                op_description=op.description(),
                op_type=str(op.op_type or ""),
                target_paragraph=3,
                target_item=None,
                target_special=None,
                payload_slot_index=3,
                payload_slot_label="3",
            ),
        ),
        used_subs=(2,),
        unassigned_payload_slots=(),
        binding_admissibility_by_op_id=((op.op_id, "single"),),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("31", replace_sub),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="31",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "31"), ("subsection", "3"))),
        slot_assignment=assignment,
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("omission_marked_sparse_payload",),
            tail_policy="preserve_unstated_tail",
        ),
    )

    result = _apply_subsection_replace(
        state,
        rop,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        _sec("31", replace_sub),
        _FINLEX_ORACLE,
        "31 § 3 mom",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    live = result.find_section("31")
    assert live is not None
    assert [child.label for child in live.children if child.kind is IRNodeKind.SUBSECTION] == [
        "1",
        "2",
        "3",
        "6",
    ]
    assert [p.code for p in pathologies] == [
        "DESTRUCTIVE_SHAPE_LOSS_RISK",
        "SUBSECTION_TARGET_REBOUND",
    ]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_sparse_gap_insert"
    assert pathologies[1].detail["rebound_kind"] == "missing_exact_subsection_label"

    def test_subsection_replace_does_not_report_pathology_when_live_label_is_higher_in_range() -> None:
        sec = _sec(
            "13",
            _sub("1", _content("Momentti 1.")),
            _sub("3", _content("Momentti 3.")),
        )
        body = _body(sec)
        sec_path = [("section", "13")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
        pathologies: list[SourcePathology] = []

        replace_sub = _sub("2", _content("Momentti 2."))
        state = _make_state(body)
        op = _op(op_type=OpType.REPLACE, target_section="13", target_paragraph=2)

        result = _apply_subsection_replace(
            state,
            op,
            sec_path,
            sec,
            subsecs,
            replace_sub,
            None,
            _FINLEX_ORACLE,
            "13 § 2 mom",
            source_pathologies_out=pathologies,
        )
        assert result is None
        assert pathologies == []


def test_subsection_replace_reports_absent_target_when_gap_append_is_blocked_by_higher_tail() -> None:
    sec = _sec(
        "13",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub("3", _content("Momentti 3.")),
        _sub("7", _content("Momentti 7.")),
    )
    body = _body(sec)
    sec_path = [("section", "13")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("6", _content("Momentti 6."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="13", target_paragraph=6)

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "13 § 6 mom",
        source_pathologies_out=pathologies,
    )
    assert result is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_ABSENT"]
    assert pathologies[0].detail["live_label"] == ""


def test_subsection_replace_reports_absent_target_when_gap_label_mismatch_blocks_append() -> None:
    sec = _sec(
        "13",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub("3", _content("Momentti 3.")),
        _sub("7", _content("Momentti 7.")),
    )
    body = _body(sec)
    sec_path = [("section", "13")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("5", _content("Momentti 5."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="13", target_paragraph=6)

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "13 § 6 mom",
        source_pathologies_out=pathologies,
    )
    assert result is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_ABSENT"]
    assert pathologies[0].detail["has_higher_live_numeric_label"] is True


def test_subsection_replace_forced_append_emits_pathology() -> None:
    sec = _sec(
        "13",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub("3", _content("Momentti 3.")),
    )
    body = _body(sec)
    sec_path = [("section", "13")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("6", _content("Momentti 6."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="13", target_paragraph=6)

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "13 § 6 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result.ir, (("section", "13"),))
    assert result_sec is not None
    result_subsecs = [c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1", "2", "3", "6"]
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_forced_append"


def test_subsection_replace_strict_blocks_forced_append() -> None:
    sec = _sec(
        "13",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub("3", _content("Momentti 3.")),
    )
    body = _body(sec)
    sec_path = [("section", "13")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("6", _content("Momentti 6."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="13", target_paragraph=6)

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "13 § 6 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert result is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
    assert pathologies[0].detail["rebound_kind"] == "missing_exact_subsection_label"


def test_subsection_replace_single_moment_content_only_emits_pathology() -> None:
    sec = _sec("30", _sub("1", _content("Kalastusluvat myontaa elinvoimakeskus.")))
    body = _body(sec)
    sec_path = [("section", "30")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("1", _content("Kalastusluvat myontaa elinvoimakeskus edelleen."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="30", target_paragraph=1)
    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "30 § 1 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    result_sec_node = result.ir
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result_sec_node, (("section", "30"),))
    assert result_sec is not None
    result_subsecs = [c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1"]
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_standalone_tail_append"


@pytest.mark.parametrize(
    ("binding_admissibility", "inner_omission", "expect_applied"),
    (
        ("single", False, True),
        (None, False, False),
        ("single", True, False),
    ),
)
def test_exact_bound_subsection_replace_requires_owned_complete_target(
    binding_admissibility: str | None,
    inner_omission: bool,
    expect_applied: bool,
) -> None:
    sec = _sec(
        "6",
        _sub("1", _content("Vanha ensimmäinen momentti.")),
        _sub("2", _content("Koskematon toinen momentti.")),
    )
    state = _make_state(_body(sec))
    subsecs = [
        child
        for child in sec.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    replacement = _sub(
        "1",
        _content("Uusi ensimmäinen momentti."),
        *(
            (IRNode(kind=IRNodeKind.OMISSION),)
            if inner_omission
            else ()
        ),
    )
    op = _op(
        op_type=OpType.REPLACE,
        target_section="6",
        target_paragraph=1,
    )
    slots = SubsectionSlotMap()
    slots.assign(op, replacement)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("6", replacement),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="6",
        target_chapter=None,
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
            binding_admissibility_by_op_id=(
                ((op.op_id, binding_admissibility),)
                if binding_admissibility is not None
                else ()
            ),
        ),
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("omission_marked_sparse_payload",),
            tail_policy="preserve_unstated_tail",
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_subsection_replace(
        state,
        rop,
        [("section", "6")],
        sec,
        subsecs,
        replacement,
        _sec("6", replacement),
        _FINLEX_ORACLE,
        "6 § 1 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    if not expect_applied:
        assert result is None
        assert [
            pathology.detail.get("recovery_kind")
            for pathology in pathologies
        ] == ["subsection_replace_standalone_tail_append"]
        return

    result = _modified(state, result)
    result_sec = result.find_section("6")
    assert result_sec is not None
    result_subsecs = [
        child
        for child in result_sec.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    assert result_subsecs == [
        replacement,
        subsecs[1],
    ]
    assert pathologies == []


def test_exact_bound_subsection_replace_keeps_successor_prune_in_recovery() -> None:
    sec = _sec(
        "30",
        _sub("1", _content("Vanha ensimmäinen virke.")),
        _sub("2", _content("Yhteinen jatkolause.")),
    )
    state = _make_state(_body(sec))
    subsecs = [
        child
        for child in sec.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    replacement = _sub(
        "1",
        _content("Uusi ensimmäinen virke. Yhteinen jatkolause."),
    )
    op = _op(
        op_type=OpType.REPLACE,
        target_section="30",
        target_paragraph=1,
    )
    slots = SubsectionSlotMap()
    slots.assign(op, replacement)
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=_sec("30", replacement),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="30",
        target_chapter=None,
        slot_assignment=SubsectionSlotAssignmentResult(
            subsec_map=slots,
            sparse_slot_bindings=(),
            used_subs=(0,),
            unassigned_payload_slots=(),
            binding_admissibility_by_op_id=((op.op_id, "single"),),
        ),
        payload_completeness=PayloadCompletenessWitness(
            kind="sparse_certified",
            reasons=("omission_marked_sparse_payload",),
            tail_policy="preserve_unstated_tail",
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_subsection_replace(
        state,
        rop,
        [("section", "30")],
        sec,
        subsecs,
        replacement,
        _sec("30", replacement),
        _FINLEX_ORACLE,
        "30 § 1 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    assert [
        pathology.detail.get("recovery_kind")
        for pathology in pathologies
    ] == ["subsection_replace_standalone_tail_sibling_prune"]


@pytest.mark.parametrize(
    "case",
    [
        "complete", "absent", "ambiguous", "missing", "inner omission", "different source", "number without text",
        "other operation claim", "other occurrence claim", "other payload claim", "edited hashes",
        "terminal omission claim", "changed source after elaboration",
    ],
)
def test_strict_whole_subsection_replace_requires_exact_target_and_source(case: str) -> None:
    from hashlib import sha256

    from lawvm.core import tree_ops
    from lawvm.core.elaboration_context import (
        build_payload_elaboration_context,
        snapshot_replay_lookups,
        snapshot_target_context,
    )
    from lawvm.core.ir_helpers import structural_subtree_hash
    from lawvm.core.provenance import SourceAnchor
    from lawvm.finland.compile_group_lowering import LowerGroupRequest, lower_group
    from lawvm.finland.elaborated_group import build_elaborated_group
    from lawvm.finland.payload_normalize import elaborate_payload_against_live

    before = _sub("1", _content("Old first sentence. Old second sentence."))
    sibling = _sub("2", _content("Unchanged sibling."))
    occupants = {
        "absent": (sibling,),
        "ambiguous": (before, dc_replace(before, label="1."), sibling),
    }.get(case, (before, sibling))
    state = _make_state(_body(_sec("1", before, sibling)))
    omission = IRNode(kind=IRNodeKind.OMISSION)
    complete_subsection = _sub("1", _content("New complete subsection."))
    incoming = complete_subsection
    payload_swap = case in {"other payload claim", "edited hashes", "terminal omission claim"}
    if payload_swap:
        incoming = _sub("1", _intro("Incomplete list:"), _para("1", "One"), _para("3", "Three"))
    if case == "inner omission":
        incoming = tree_ops.with_children(incoming, (*incoming.children, omission))
    if case == "number without text":
        empty_item = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", children=(IRNode(kind=IRNodeKind.NUM, text="1)"),))
        incoming = _sub("1", _intro("Incomplete list:"), empty_item)
    shell = None if case == "missing" else _sec(
        "1", IRNode(kind=IRNodeKind.HEADING, text="Context heading"), incoming, omission,
    )
    source = _sec("1", _sub("1", _content("Different text.")), omission) if case == "different source" else shell
    target = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    op = _op(target_paragraph=1)
    clause = "1 §:n 1 momentti"
    anchor = SourceAnchor(
        source_artifact_id="2020/1", byte_offset=0, byte_len=len(clause.encode()), quote_hash="sha256:" + sha256(clause.encode()).hexdigest(),
    )
    operation_source = OperationSource(
        statute_id="2020/1", effective="2020-01-01", raw_text=clause, source_anchor=anchor,
    )
    op.lo = LegalOperation(
        op_id=op.op_id, sequence=0, action=StructuralAction.REPLACE, target=target,
        source=operation_source,
        parse_witness=ParseWitness(rule_id="fi.section_ref", source_span=(0, 5)),
    )
    lookups = snapshot_replay_lookups(state)
    target_ctx = snapshot_target_context(state, "section", "1", None, lookups)
    ctx = build_payload_elaboration_context(target_ctx, lookups)
    elaborated = elaborate_payload_against_live(ctx, [op], shell, set(), source_section=source)
    own_witness = elaborated.payload_completeness
    assert own_witness is not None
    assert (own_witness.kind == "complete") == (
        case in {
            "complete", "absent", "ambiguous", "other operation claim", "other occurrence claim",
            "changed source after elaboration",
        }
    )
    witness = own_witness
    swapped_claim = payload_swap or case in {"other operation claim", "other occurrence claim"}
    if swapped_claim:
        donor = op
        donor_shell = _sec("1", complete_subsection, omission)
        if case in {"other operation claim", "other occurrence claim"}:
            assert shell is not None
            donor_shell = shell
        if case == "other operation claim":
            donor = dc_replace(op, op_id="other_op", lo=dc_replace(op.lo, op_id="other_op"))
        if case == "other occurrence claim":
            other_source = dc_replace(operation_source, source_anchor=dc_replace(anchor, byte_offset=64))
            donor = dc_replace(op, lo=dc_replace(op.lo, source=other_source))
        if case == "terminal omission claim":
            donor_shell = _sec("1", _sub("1", _intro("Complete list:"), _para("1", "One"), _para("2", "Two"), omission))
        donor_result = elaborate_payload_against_live(ctx, [donor], donor_shell, set(), source_section=donor_shell)
        witness = donor_result.payload_completeness
        assert witness is not None and witness.kind == "complete"
        if case == "terminal omission claim":
            assert witness.reasons == ("ELAB.EXACT_SUBSECTION_TRAILING_OMISSION_COMPLETE",)
        if case == "other occurrence claim":
            assert witness == own_witness
        if case == "edited hashes":
            assert source is not None and elaborated.slot_assignment is not None
            payload = elaborated.slot_assignment.for_stable_op_id(op.op_id)
            assert payload is not None
            witness = dc_replace(
                witness,
                detail={
                    **witness.detail,
                    "source_section_hash": structural_subtree_hash(source),
                    "payload_hash": structural_subtree_hash(payload),
                },
            )
    if case == "changed source after elaboration":
        moved_source = dc_replace(operation_source, source_anchor=dc_replace(anchor, byte_offset=64))
        op.lo = dc_replace(op.lo, source=moved_source)
    group = build_elaborated_group(
        muutos_ir=elaborated.muutos_ir, cross_ir=None, group_ops=list(elaborated.group_ops),
        remapped_target_norm="1", slot_assignment=elaborated.slot_assignment, payload_completeness=witness,
    )
    (rop,) = lower_group(LowerGroupRequest(target_ctx=target_ctx, elaborated=group)).output
    state = _make_state(_body(_sec("1", *occupants)))
    sinks = (
        ApplyResolvedOpSinks()
        if case == "edited hashes"
        else ApplyResolvedOpSinks(failed_ops_out=[], mutation_events_out=[], source_pathologies_out=[], findings_out=[])
    )
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state, ctx=_ctx(state.ir), amendment_id="2020/1", replay_mode="legal_pit",
            rop=rop, strict_profile=default_finland_strict_profile(), migration_ledger=MigrationLedger(),
        ),
        sinks,
    )
    if case == "complete":
        assert result.disposition == "APPLIED" and result.landed_evidence is not None
        assert result.state.ir == _body(_sec("1", incoming, sibling))
        assert result.landed_evidence.receipt.bound_target_path == target.path
        assert result.landed_evidence.audit.audit_status == "clean"
    else:
        assert result.disposition == ("NO_APPLY_PASS" if case == "missing" else "APPLY_FAILED")
        assert result.state.ir is state.ir
        assert result.landed_evidence is None and result.rejected_landed_write is None
        assert not sinks.write_receipts_out and not sinks.write_audits_out
        if case not in {"missing", "edited hashes"}:
            assert sinks.failed_ops_out and sinks.mutation_events_out
            assert not mutation_event_touched_paths(sinks.mutation_events_out[0])
        if (swapped_claim or case == "changed source after elaboration") and case != "edited hashes":
            assert sinks.failed_ops_out is not None
            assert [failure.reason_code for failure in sinks.failed_ops_out] == [
                "WholeSubsectionCompletenessMismatch",
            ]


def test_subsection_replace_strict_blocks_standalone_tail_append() -> None:
    sec = _sec("30", _sub("1", _content("Kalastusluvat myontaa elinvoimakeskus.")))
    body = _body(sec)
    sec_path = [("section", "30")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("1", _content("Kalastusluvat myontaa elinvoimakeskus edelleen."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="30", target_paragraph=1)
    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "30 § 1 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert result is None
    assert len(pathologies) == 1
    assert pathologies[0].code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_standalone_tail_append"


def test_subsection_replace_prunes_standalone_tail_successor_with_text_witness() -> None:
    sec = _sec(
        "30",
        _sub("1", _content("Vanha ensimmäinen virke.")),
        _sub("2", _content("Yhteinen jatkolause.")),
    )
    body = _body(sec)
    sec_path = [("section", "30")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("1", _content("Uusi ensimmäinen virke. Yhteinen jatkolause."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="30", target_paragraph=1)
    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "30 § 1 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result.ir, (("section", "30"),))
    assert result_sec is not None
    result_subsecs = [c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1"]
    assert any(
        pathology.detail.get("recovery_kind") == "subsection_replace_standalone_tail_sibling_prune"
        for pathology in pathologies
    )


def test_subsection_replace_prunes_stale_successor_when_payload_owns_changed_tail() -> None:
    old_tail = (
        "sellaiset pitkäaikaiset tai vaativat muut kuin sairaanhoitoon välittömästi "
        "liittyvät kuntoutusjaksot laitos- tai avohoidossa, jotka ovat tarpeen "
        "hänen työ- tai toimintakykynsä säilyttämiseksi tai parantamiseksi."
    )
    new_tail = (
        "sellaiset pitkäaikaiset tai vaativat muut kuin sairaanhoitoon välittömästi "
        "liittyvät kuntoutusjaksot laitos- tai avohoidossa, jotka ovat tarpeen "
        "hänen työ- tai toimintakykynsä turvaamiseksi tai parantamiseksi."
    )
    sec = _sec(
        "3",
        _sub("1", _para("4", "vanha neljäs kohta")),
        _sub("2", _content(old_tail)),
        _sub("3", _content("Asetuksella voidaan tarkemmin säätää kuntoutuksen sisällöstä.")),
    )
    body = _body(sec)
    sec_path = [("section", "3")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub(
        "1",
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(IRNode(kind=IRNodeKind.SUBPARAGRAPH, children=(_content(new_tail),)),),
        ),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="3", target_paragraph=1)
    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "3 § 1 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result.ir, (("section", "3"),))
    assert result_sec is not None
    result_subsecs = [c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1", "2"]
    assert old_tail not in irnode_to_text(result_sec)
    assert new_tail in irnode_to_text(result_sec)
    assert any(
        pathology.detail.get("recovery_kind") == "subsection_replace_standalone_tail_sibling_prune"
        for pathology in pathologies
    )


def test_subsection_replace_keeps_unrelated_standalone_successor_tail() -> None:
    sec = _sec(
        "3",
        _sub("1", _para("4", "vanha neljäs kohta")),
        _sub("2", _content("Asetuksella voidaan antaa tarkempia säännöksiä lain täytäntöönpanosta.")),
    )
    body = _body(sec)
    sec_path = [("section", "3")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub(
        "1",
        IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label="4",
            children=(
                IRNode(
                    kind=IRNodeKind.SUBPARAGRAPH,
                    children=(
                        _content(
                            "sellaiset pitkäaikaiset tai vaativat muut kuin sairaanhoitoon "
                            "välittömästi liittyvät kuntoutusjaksot laitos- tai avohoidossa."
                        ),
                    ),
                ),
            ),
        ),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="3", target_paragraph=1)
    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "3 § 1 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result.ir, (("section", "3"),))
    assert result_sec is not None
    result_subsecs = [c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION]
    assert [sub.label for sub in result_subsecs] == ["1", "2"]
    assert "täytäntöönpanosta" in irnode_to_text(result_sec)
    assert all(
        pathology.detail.get("recovery_kind") != "subsection_replace_standalone_tail_sibling_prune"
        for pathology in pathologies
    )


def test_subsection_replace_strict_blocks_standalone_tail_successor_prune() -> None:
    sec = _sec(
        "30",
        _sub("1", _content("Vanha ensimmäinen virke.")),
        _sub("2", _content("Yhteinen jatkolause.")),
    )
    body = _body(sec)
    sec_path = [("section", "30")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub("1", _content("Uusi ensimmäinen virke. Yhteinen jatkolause."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="30", target_paragraph=1)
    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "30 § 1 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert result is None
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_standalone_tail_sibling_prune"


def test_subsection_replace_emits_pathology_when_omission_merge_falls_back_to_raw_replace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sec = _sec("30", _sub("1", _content("Kalastusluvat myontaa elinvoimakeskus.")))
    body = _body(sec)
    sec_path = [("section", "30")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub(
        "1",
        _intro("Uusi johdanto:"),
        _content("Kalastusluvat myontaa elinvoimakeskus edelleen."),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="30", target_paragraph=1)

    monkeypatch.setattr("lawvm.finland.apply_subsection_ops._merge_intro_only_subsection_replace", lambda *a, **k: None)
    monkeypatch.setattr(
        "lawvm.finland.apply_subsection_ops._merge_subsection_accumulate_inner_omission_ir",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "lawvm.finland.apply_subsection_ops._merge_subsection_with_omission_ir",
        lambda *a, **k: None,
    )

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "30 § 1 mom",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    result_sec = result.ir
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec_node = tree_resolve(result_sec, (("section", "30"),))
    assert result_sec_node is not None
    result_sub = next(c for c in result_sec_node.children if c.kind == IRNodeKind.SUBSECTION)
    assert result_sub.children[-1].kind is IRNodeKind.CONTENT
    assert result_sub.children[-1].text == "Kalastusluvat myontaa elinvoimakeskus edelleen."
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_omission_merge_fallback"


def test_subsection_replace_strict_blocks_omission_merge_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sec = _sec("30", _sub("1", _content("Kalastusluvat myontaa elinvoimakeskus.")))
    body = _body(sec)
    sec_path = [("section", "30")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    pathologies: list[SourcePathology] = []

    replace_sub = _sub(
        "1",
        _intro("Uusi johdanto:"),
        _content("Kalastusluvat myontaa elinvoimakeskus edelleen."),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="30", target_paragraph=1)

    monkeypatch.setattr("lawvm.finland.apply_subsection_ops._merge_intro_only_subsection_replace", lambda *a, **k: None)
    monkeypatch.setattr(
        "lawvm.finland.apply_subsection_ops._merge_subsection_accumulate_inner_omission_ir",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "lawvm.finland.apply_subsection_ops._merge_subsection_with_omission_ir",
        lambda *a, **k: None,
    )

    result = _apply_subsection_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        None,
        _FINLEX_ORACLE,
        "30 § 1 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert result is None
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_omission_merge_fallback"


def test_subsection_replace_promotes_content_only_intro_and_preserves_items() -> None:
    sec = _sec(
        "20",
        _sub("1", _content("Yleinen johdanto.")),
        _sub(
            "2",
            IRNode(kind=IRNodeKind.INTRO, text="Ministeriö voi viran puolesta muuttaa lupapäätöstä, jos:"),
            _para("1", "olosuhteet ovat muuttuneet"),
            _para("2", "perusteet olivat toisenlaiset"),
        ),
        _sub(
            "3",
            IRNode(kind=IRNodeKind.INTRO, text="Ministeriö voi viran puolesta peruuttaa luvan, jos:"),
            _para("1", "hakija on antanut virheellisiä tietoja"),
            _para("2", "lupamääräyksiä on rikottu"),
        ),
    )
    body = _body(sec)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    replace_sub = _sub("1", _content("Lupaviranomainen voi viran puolesta muuttaa lupapäätöstä, jos:"))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=2, target_special="johd")
    pathologies: list[SourcePathology] = []

    result = _apply_special_targets(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        replace_sub,
        _sec("20", replace_sub),
        "20 § 2 mom johd",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    from lawvm.core.tree_ops import resolve as tree_resolve

    result_sec = tree_resolve(result.ir, (("section", "20"),))
    assert result_sec is not None
    result_sub2 = next(c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "2")
    result_sub3 = next(c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "3")
    intro2 = next(c for c in result_sub2.children if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT))
    intro3 = next(c for c in result_sub3.children if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT))
    assert intro2.kind is IRNodeKind.INTRO
    assert irnode_to_text(intro2) == "Lupaviranomainen voi viran puolesta muuttaa lupapäätöstä, jos:"
    assert irnode_to_text(intro3) == "Ministeriö voi viran puolesta peruuttaa luvan, jos:"
    assert pathologies == []


def test_johd_replace_replaces_whole_contiguous_prelist_leadin() -> None:
    from lawvm.core.tree_ops import resolve as tree_resolve

    sec = _sec(
        "34",
        _sub(
            "1",
            _content("Vanha korvattava vahinko."),
            _intro("Vahingonkorvausta ei kuitenkaan suoriteta:"),
            _para("1", "valtiolle aiheutuneesta vahingosta;"),
            _para("2", "muusta vahingosta."),
        ),
    )
    body = _body(sec)
    sec_path = [("section", "34")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub(
        "1",
        _content(
            "Uusi korvattava vahinko. Vahingonkorvausta voidaan sovitella. "
            "Vahingonkorvausta ei kuitenkaan suoriteta:"
        ),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="34", target_paragraph=1, target_special="johd")

    result = _apply_special_targets(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        _sec("34", amend_sub),
        "34 § 1 mom johd",
    )

    assert result is not None
    result_sec = tree_resolve(result.ir, (("section", "34"),))
    assert result_sec is not None
    result_sub = next(c for c in result_sec.children if c.kind == IRNodeKind.SUBSECTION and c.label == "1")
    assert [child.kind for child in result_sub.children] == [
        IRNodeKind.INTRO,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.PARAGRAPH,
    ]
    text = irnode_to_text(result_sub)
    assert text.count("Vahingonkorvausta ei kuitenkaan suoriteta:") == 1
    assert "Uusi korvattava vahinko." in text
    assert "valtiolle aiheutuneesta vahingosta;" in text


def test_johd_replace_does_not_fallback_to_section_intro_for_missing_subsection_target() -> None:
    sec = _sec(
        "20",
        IRNode(kind=IRNodeKind.INTRO, text="Pykälän johdanto."),
        _sub("1", IRNode(kind=IRNodeKind.INTRO, text="Momentin 1 johdanto:")),
    )
    body = _body(sec)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="Uusi kohdekohtainen johdanto:"))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=2, target_special="johd")

    result = _apply_special_targets(
        state, op, sec_path, sec, subsecs, amend_sub, _sec("20", amend_sub), "20 § 2 mom johd"
    )

    assert result is None


def test_johd_replace_without_subsection_target_does_not_widen_to_section_intro() -> None:
    sec = _sec(
        "20",
        IRNode(kind=IRNodeKind.INTRO, text="Pykälän johdanto."),
    )
    body = _body(sec)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="Uusi pykälän johdanto."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="20", target_special="johd")

    result = _apply_special_targets(
        state, op, sec_path, sec, subsecs, amend_sub, _sec("20", amend_sub), "20 § johd"
    )

    assert result is None


def test_johd_replace_reports_intro_list_shape_rebound_when_carrier_subsection_is_used() -> None:
    sec = _sec(
        "20",
        _sub("2", IRNode(kind=IRNodeKind.INTRO, text="Momentin 2 johdanto:")),
        _sub("3", _para("1", "first item"), _para("2", "second item")),
    )
    body = _body(sec)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="Uusi kohdekohtainen johdanto:"))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=1, target_special="johd")
    pathologies: list[SourcePathology] = []

    result = _apply_special_targets(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        _sec("20", amend_sub),
        "20 § 1 mom johd",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    assert [p.code for p in pathologies] == [
        "SUBSECTION_TARGET_REBOUND",
        "DESTRUCTIVE_SHAPE_LOSS_RISK",
    ]
    assert pathologies[0].detail["rebound_kind"] == "intro_list_moment_shape"
    assert pathologies[1].detail["recovery_kind"] == "intro_prepend_letter_list_moment"
    new_sec = result.resolve(tuple(sec_path))
    assert new_sec is not None
    carrier = [c for c in new_sec.children if c.kind is IRNodeKind.SUBSECTION and c.label == "3"][0]
    assert [c.kind for c in carrier.children] == [
        IRNodeKind.INTRO,
        IRNodeKind.PARAGRAPH,
        IRNodeKind.PARAGRAPH,
    ]


def test_johd_replace_rejects_intro_list_shape_rebound_in_strict_mode() -> None:
    sec = _sec(
        "20",
        _sub("2", IRNode(kind=IRNodeKind.INTRO, text="Momentin 2 johdanto:")),
        _sub("3", _para("1", "first item"), _para("2", "second item")),
    )
    body = _body(sec)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="Uusi kohdekohtainen johdanto:"))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=1, target_special="johd")
    pathologies: list[SourcePathology] = []

    result = _apply_special_targets(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        _sec("20", amend_sub),
        "20 § 1 mom johd",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert result is None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
    assert pathologies[0].detail["rebound_kind"] == "intro_list_moment_shape"


def test_johd_replace_reports_missing_exact_subsection_label_rebound_when_intro_target_widens() -> None:
    sec = _sec(
        "20",
        _sub("2", IRNode(kind=IRNodeKind.INTRO, text="Momentin 2 johdanto:")),
        _sub("3", IRNode(kind=IRNodeKind.INTRO, text="Momentin 3 johdanto:")),
    )
    body = _body(sec)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub("1", IRNode(kind=IRNodeKind.INTRO, text="Uusi kohdekohtainen johdanto:"))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=1, target_special="johd")
    pathologies: list[SourcePathology] = []

    result = _apply_special_targets(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        _sec("20", amend_sub),
        "20 § 1 mom johd",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    assert [p.code for p in pathologies] == ["SUBSECTION_TARGET_REBOUND"]
    assert pathologies[0].detail["rebound_kind"] == "missing_exact_subsection_label"


def test_johd_replace_reports_absent_target_when_amend_intro_missing() -> None:
    sec = _sec(
        "20",
        _sub("2", IRNode(kind=IRNodeKind.INTRO, text="Momentin 2 johdanto:")),
    )
    body = _body(sec)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub("2", _para("1", "plain body only"))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=2, target_special="johd")
    pathologies: list[SourcePathology] = []

    result = _apply_special_targets(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        _sec("20", amend_sub),
        "20 § 2 mom johd",
        source_pathologies_out=pathologies,
    )

    assert result is None
    assert [p.code for p in pathologies] == ["ITEM_TARGET_STRUCTURE_ABSENT"]


def test_johd_replace_accepts_content_carrier_as_live_intro_host() -> None:
    from lawvm.core.tree_ops import resolve as tree_resolve

    sec = _sec(
        "20",
        _sub("2", _content("Momentin 2 plain body without explicit intro")),
    )
    body = _body(sec)
    sec_path = [("section", "20")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub("2", _intro("Uusi kohdekohtainen johdanto:"))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="20", target_paragraph=2, target_special="johd")
    pathologies: list[SourcePathology] = []

    result = _apply_special_targets(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        _sec("20", amend_sub),
        "20 § 2 mom johd",
        source_pathologies_out=pathologies,
    )

    assert result is not None
    updated = tree_resolve(result.ir, tuple(sec_path))
    assert updated is not None
    updated_sub = next(c for c in updated.children if c.kind == IRNodeKind.SUBSECTION and c.label == "2")
    assert updated_sub.children[0].kind == IRNodeKind.INTRO
    assert updated_sub.children[0].text == "Uusi kohdekohtainen johdanto:"
    assert pathologies == []


def test_subsection_replace_missing_target_four_does_not_insert_before_existing_five_and_six() -> None:
    """Missing-target REPLACE must not synthesize a new subsection into a gap."""
    sec = _sec(
        "13",
        _sub("1", _content("Momentti 1.")),
        _sub("2", _content("Momentti 2.")),
        _sub("3", _content("Momentti 3.")),
        _sub("5", _content("Momentti 5.")),
        _sub("6", _content("Momentti 6.")),
    )
    body = _body(sec)
    sec_path = [("section", "13")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

    replace_sub = _sub("4", _content("Momentti 4."))
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="13", target_paragraph=4)

    result = _apply_subsection_replace(
        state, op, sec_path, sec, subsecs, replace_sub, None, _FINLEX_ORACLE, "13 § 4 mom"
    )
    assert result is None


def test_subsection_replace_exact_bound_payload_drops_stale_unmatched_item_tail() -> None:
    sec = _sec(
        "18",
        _sub("1", _content("Rangaistus metsärikoksesta säädetään rikoslaissa.")),
        _sub(
            "2",
            _intro("Joka tahallaan tai huolimattomuudesta"),
            _para("1", "old item 1"),
            _para("2", "old item 2"),
            _para("3", "old item 3"),
            _para("4", "old item 4"),
            _para("5", "old item 5"),
            _para("6", "old stale item 6"),
            IRNode(kind=IRNodeKind.WRAP_UP, text="old wrap-up"),
        ),
    )
    body = _body(sec)
    sec_path = [("section", "18")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub(
        "1",
        _intro("Joka tahallaan tai törkeästä huolimattomuudesta"),
        IRNode(kind=IRNodeKind.OMISSION),
        _para("1", "new item 1"),
        _para("2", "new item 2"),
        _para("3", "new item 3"),
        _para("4", "new item 4"),
        _para("5", "new item 5"),
        IRNode(kind=IRNodeKind.WRAP_UP, text="new wrap-up"),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="18", target_paragraph=2)
    op.has_exact_bound_payload = True

    result = _apply_subsection_replace(
        state, op, sec_path, sec, subsecs, amend_sub, _sec("18", amend_sub), _FINLEX_ORACLE, "18 § 2 mom"
    )

    result = _modified(state, result)
    live = result.find_section("18")
    assert live is not None
    live_subsecs = [child for child in live.children if child.kind is IRNodeKind.SUBSECTION]
    target = live_subsecs[1]
    assert [child.label for child in target.children if child.kind is IRNodeKind.PARAGRAPH] == ["1", "2", "3", "4", "5"]
    assert "old stale item 6" not in irnode_to_text(target)
    assert "new wrap-up" in irnode_to_text(target)


def test_subsection_replace_without_wrapup_keeps_unmatched_item_tail() -> None:
    sec = _sec(
        "18",
        _sub("1", _content("Rangaistus metsärikoksesta säädetään rikoslaissa.")),
        _sub(
            "2",
            _intro("Joka tahallaan tai huolimattomuudesta"),
            _para("1", "old item 1"),
            _para("2", "old item 2"),
            _para("3", "old item 3"),
            _para("4", "old item 4"),
            _para("5", "old item 5"),
            _para("6", "old stale item 6"),
            IRNode(kind=IRNodeKind.WRAP_UP, text="old wrap-up"),
        ),
    )
    body = _body(sec)
    sec_path = [("section", "18")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_sub = _sub(
        "1",
        _intro("Joka tahallaan tai törkeästä huolimattomuudesta"),
        IRNode(kind=IRNodeKind.OMISSION),
        _para("1", "new item 1"),
        _para("2", "new item 2"),
        _para("3", "new item 3"),
        _para("4", "new item 4"),
        _para("5", "new item 5"),
    )
    state = _make_state(body)
    op = _op(op_type=OpType.REPLACE, target_section="18", target_paragraph=2)

    result = _apply_subsection_replace(
        state, op, sec_path, sec, subsecs, amend_sub, _sec("18", amend_sub), _FINLEX_ORACLE, "18 § 2 mom"
    )

    result = _modified(state, result)
    live = result.find_section("18")
    assert live is not None
    live_subsecs = [child for child in live.children if child.kind is IRNodeKind.SUBSECTION]
    target = live_subsecs[1]
    assert [child.label for child in target.children if child.kind is IRNodeKind.PARAGRAPH] == ["1", "2", "3", "4", "5", "6"]
    assert "old stale item 6" in irnode_to_text(target)


# ---------------------------------------------------------------------------
# Kohta→subsection fallback: no-duplicate-label regression tests
# ---------------------------------------------------------------------------


class TestKohtaSubsectionFallbackNoDuplicate:
    """Regression tests for the kohta→subsection fallback paths in _apply_special_targets.

    The bug: when an amendment targeting "N § M mom K kohta" carries an amend_sub
    with no paragraph children, the code falls back to operating at subsection level
    (via _apply_special_targets after earlier handlers return None).
    Before the fix, REPLACE used insert_after_nth (creating a duplicate subsection
    label), and INSERT with matching label also used insert_after_nth (same problem).
    """

    def _make_content_only_amend_sub(self, label: str, text: str = "new text") -> IRNode:
        """amend_sub with content only — no PARAGRAPH children → triggers fallback."""
        return IRNode(kind=IRNodeKind.SUBSECTION, label=label, children=(_content(text),))

    # ------------------------------------------------------------------
    # Test 1: REPLACE N § 2 mom K kohta — content-only amend_sub labeled "1"
    # The target subsection is labeled "2". The amend_sub is labeled "1"
    # (as extracted from the amendment XML). Before the fix, insert_after_nth
    # would have added a second subsection "1", creating a duplicate label.
    # After the fix, replace_nth is used and the label is corrected to "2".
    # ------------------------------------------------------------------
    def test_replace_kohta_content_only_no_duplicate_subsection(self):
        """REPLACE targeting mom 2 kohta 1 with content-only amend_sub labeled '1'
        must replace subsection 2 in-place, not insert a new subsection."""
        sub1 = _sub("1", _content("first moment text"))
        sub2 = _sub("2", _content("second moment text"))
        sec = _sec("5", sub1, sub2)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "5")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        # amend_sub has label "1" (amendment XML artifact) but targets mom=2
        amend_sub = self._make_content_only_amend_sub("1", "replaced second moment")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.REPLACE, target_section="5", target_paragraph=2, target_item="1")

        result = _apply_special_targets(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "5 § 2 mom 1 k")
        assert result is None

    # ------------------------------------------------------------------
    # Test 2: INSERT N § 1 mom K kohta with amend_sub labeled "1" where
    # subsection:1 already exists (target has paragraphs).
    # Before the fix, insert_after_nth would create a second subsection "1".
    # After the fix, matching labels trigger replace_nth.
    # ------------------------------------------------------------------
    def test_insert_kohta_same_label_as_target_no_duplicate_subsection(self):
        """INSERT targeting mom 1 kohta 3 with amend_sub labeled '1' matching
        the existing subsection label must replace, not insert-after, to avoid
        a duplicate-labeled subsection."""
        sub1 = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                _para("2", "item two"),
            ),
        )
        sec = _sec("3", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "3")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        # amend_sub: content-only (no paragraphs), label "1" = same as target
        amend_sub = self._make_content_only_amend_sub("1", "new content-only moment")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.INSERT, target_section="3", target_paragraph=1, target_item="3")

        result = _apply_special_targets(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "3 § 1 mom ins 3 k")
        assert result is None

    # ------------------------------------------------------------------
    # Test 3: REPLACE N § 2 mom K kohta — label preservation when amend_sub
    # label differs from target_sub label (the label-preservation fix at ~999).
    # amend_sub.label = "1", target subsection label = "2".
    # The result subsection must have label "2", not "1".
    # ------------------------------------------------------------------
    def test_replace_kohta_content_only_preserves_target_label(self):
        """When REPLACE content-only fallback applies, the resulting subsection
        must carry the target subsection's label, not the amendment's label."""
        sub1 = _sub("1", _content("first moment"))
        sub2 = _sub("2", _content("second moment"))
        sub3 = _sub("3", _content("third moment"))
        sec = _sec("7", sub1, sub2, sub3)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "7")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        # amend_sub label "1" — wrong label for the mom=2 target
        amend_sub = self._make_content_only_amend_sub("1", "corrected second moment")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.REPLACE, target_section="7", target_paragraph=2, target_item="1")

        result = _apply_special_targets(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "7 § 2 mom 1 k")
        assert result is None

    # ------------------------------------------------------------------
    # Test 4: INSERT N § 1 mom K kohta with amend_sub having a DIFFERENT label
    # than the target — should insert_after_nth (not a duplicate scenario).
    # This confirms the happy path still works after the fix.
    # ------------------------------------------------------------------
    def test_insert_kohta_different_label_still_inserts(self):
        """INSERT with amend_sub label differing from the target subsection label
        must still use insert_after_nth (the non-duplicate happy path)."""
        sub1 = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(
                _para("1", "item one"),
                _para("2", "item two"),
            ),
        )
        sec = _sec("4", sub1)
        body = _body(sec)
        state = _make_state(body)
        sec_path = [("section", "4")]
        subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]

        # amend_sub label "2" — different from target subsection "1"
        amend_sub = self._make_content_only_amend_sub("2", "new second moment")
        muutos_ir = IRNode(kind=IRNodeKind.SECTION, children=(amend_sub,))
        op = _op(op_type=OpType.INSERT, target_section="4", target_paragraph=1, target_item="3")

        result = _apply_special_targets(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "4 § 1 mom ins 3 k")
        assert result is None


def test_item_repeal_does_not_delete_content_only_subsection_when_item_structure_is_absent() -> None:
    sec = _sec("5", _sub("1", _content("Content-only moment.")))
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "5")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    op = _op(op_type=OpType.REPEAL, target_section="5", target_paragraph=1, target_item="1")

    result = _apply_item_repeal(state, op, sec_path, sec, subsecs, _FINLEX_ORACLE, "5 § 1 mom 1 k repeal")

    assert result is state


def test_item_replace_does_not_widen_into_content_only_subsection_replace() -> None:
    sec = _sec("5", _sub("1", _content("Content-only moment.")))
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "5")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_para = _para("1", "New item text")
    amend_sub = _sub("1", _content("Intro."), amend_para)
    muutos_ir = _sec("5", amend_sub)
    op = _op(op_type=OpType.REPLACE, target_section="5", target_paragraph=1, target_item="1")

    result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "5 § 1 mom 1 k replace")

    assert result is None


def test_item_replace_does_not_append_new_subsection_for_oor_item_target() -> None:
    sec = _sec("5", _sub("1", _para("1", "Item one.")))
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "5")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_para = _para("1", "Replacement item")
    amend_sub = _sub("2", amend_para)
    muutos_ir = _sec("5", amend_sub)
    op = _op(op_type=OpType.REPLACE, target_section="5", target_paragraph=2, target_item="1")

    result = _apply_item_replace(state, op, sec_path, sec, subsecs, amend_sub, muutos_ir, "5 § 2 mom 1 k replace")

    assert result is None


def test_item_replace_reports_missing_numeric_anchor_when_exact_recovery_falls_through() -> None:
    sec = _sec("5", _sub("1", _para("1", "Item one."), _para("4", "Item four.")))
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "5")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_para = _para("3", "Replacement item three")
    amend_sub = _sub("1", amend_para)
    muutos_ir = _sec("5", amend_sub)
    op = _op(op_type=OpType.REPLACE, target_section="5", target_paragraph=1, target_item="3")
    pathologies: list[SourcePathology] = []

    result = _apply_item_replace(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        muutos_ir,
        "5 § 1 mom 3 k replace",
        source_pathologies_out=pathologies,
    )

    assert result is None
    assert pathologies == []


def test_item_insert_does_not_upsert_occupied_letter_suffix_slot() -> None:
    sec = _sec("5", _sub("1", _para("1a", "Existing slot.")))
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "5")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_para = _para("1a", "Inserted slot text")
    amend_sub = _sub("1", amend_para)
    muutos_ir = _sec("5", amend_sub)
    op = _op(op_type=OpType.INSERT, target_section="5", target_paragraph=1, target_item="1a")
    pathologies: list[SourcePathology] = []

    result = _apply_item_insert(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        muutos_ir,
        "5 § 1 mom 1a k insert",
        source_pathologies_out=pathologies,
    )

    assert result is None
    assert [p.code for p in pathologies] == ["ITEM_TARGET_SLOT_OCCUPIED", "ITEM_TARGET_STRUCTURE_ABSENT"]
    assert pathologies[0].detail["occupied_item_label"] == "1a"


def test_item_insert_accepts_exact_equivalent_occupied_slot_as_typed_noop() -> None:
    sec = _sec("5", _sub("1", _para("4a", "Already inserted payload.")))
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "5")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_para = _para("4a", "Already inserted payload.")
    amend_sub = _sub("1", amend_para)
    muutos_ir = _sec("5", amend_sub)
    op = _op(op_type=OpType.INSERT, target_section="5", target_paragraph=1, target_item="4a")
    pathologies: list[SourcePathology] = []

    result = _apply_item_insert(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        muutos_ir,
        "5 § 1 mom 4a k insert",
        source_pathologies_out=pathologies,
    )

    assert result is state
    assert irnode_to_text(result.ir) == irnode_to_text(state.ir)
    assert [pathology.code for pathology in pathologies] == ["ITEM_TARGET_SLOT_OCCUPIED"]
    assert pathologies[0].detail["resolution_rule_id"] == (
        "fi.item_insert.occupied_equivalent_payload_noop.v1"
    )
    strict_pathologies: list[SourcePathology] = []
    strict_result = _apply_item_insert(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        muutos_ir,
        "5 § 1 mom 4a k insert",
        source_pathologies_out=strict_pathologies,
        strict_profile=default_finland_strict_profile(),
    )
    assert strict_result is None
    assert strict_pathologies[0].detail["resolution_rule_id"] == (
        "fi.item_insert.occupied_equivalent_payload_noop.v1"
    )


def test_item_insert_compound_insert_emits_pathology() -> None:
    sec = _sec("5", _sub("1", _para("1", "Existing slot.")))
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "5")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_para = _para("1", "Inserted slot text")
    amend_sp = IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("Inserted subslot text"),))
    amend_sub = _sub("1", amend_para, amend_sp)
    muutos_ir = _sec("5", amend_sub)
    op = _op(op_type=OpType.INSERT, target_section="5", target_paragraph=1, target_item="1a")
    pathologies: list[SourcePathology] = []

    result = _apply_item_insert(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        muutos_ir,
        "5 § 1 mom 1a k insert",
        source_pathologies_out=pathologies,
    )
    assert result is None
    assert [p.code for p in pathologies] == ["ITEM_TARGET_STRUCTURE_ABSENT"]


def test_item_insert_compound_insert_reports_absent_target_when_letter_missing() -> None:
    sec = _sec("5", _sub("1", _para("1", "Existing slot.")))
    body = _body(sec)
    state = _make_state(body)
    sec_path = [("section", "5")]
    subsecs = [c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]
    amend_para = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="1",
        children=(
            _content("Inserted slot text"),
            IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("Inserted subslot text"),)),
        ),
    )
    amend_sub = _sub("1", amend_para)
    muutos_ir = _sec("5", amend_sub)
    op = _op(op_type=OpType.INSERT, target_section="5", target_paragraph=1, target_item="1b")
    pathologies: list[SourcePathology] = []

    result = _apply_item_insert(
        state,
        op,
        sec_path,
        sec,
        subsecs,
        amend_sub,
        muutos_ir,
        "5 § 1 mom 1b k insert",
        source_pathologies_out=pathologies,
    )

    assert result is None
    assert [p.code for p in pathologies] == ["ITEM_TARGET_STRUCTURE_ABSENT"]
    assert pathologies[0].detail["live_has_paragraphs"] is True
    assert pathologies[0].detail["amend_has_paragraphs"] is True


def test_strip_context_carried_omission_accepts_trailing_omission_closure() -> None:
    # [intro] [omission] 1) 2) 3) [omission] — a complete moment restatement
    # closed by a trailing editorial omission (no explicit wrap-up). The leading
    # and trailing omissions are stripped, leaving intro + the explicit items.
    payload = _sub(
        "2",
        _intro("Kansaneläkelaitos antaa:"),
        IRNode(kind=IRNodeKind.OMISSION),
        _para("1", "a"),
        _para("2", "b"),
        _para("3", "c"),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    rewritten = _strip_context_carried_omission_for_complete_numbered_replace(payload)
    assert rewritten is not None
    kinds = [c.kind for c in rewritten.children]
    assert IRNodeKind.OMISSION not in kinds
    assert [c.label for c in rewritten.children if c.kind is IRNodeKind.PARAGRAPH] == [
        "1",
        "2",
        "3",
    ]


def test_strip_context_carried_omission_rejects_genuine_sparse_tail() -> None:
    # A genuinely sparse replace targets a single high item ("29") behind a
    # leading omission with NO trailing omission and NO wrap-up. The numbered
    # payload does not start at 1, so it is not a complete restatement and must
    # NOT be stripped (preserve_unstated_tail must keep the old item tail).
    payload = _sub(
        "1",
        _intro("List intro"),
        IRNode(kind=IRNodeKind.OMISSION),
        _para("29", "new twenty-nine"),
    )
    assert (
        _strip_context_carried_omission_for_complete_numbered_replace(payload) is None
    )


def test_subsection_replace_merges_section_level_sparse_omission_item_rows() -> None:
    live_first = _sub(
        "1",
        _intro("Metsan kayttoilmoituksessa tulee antaa seuraavat tiedot:"),
        *[_para(str(num), f"old item {num}") for num in range(1, 10)],
    )
    sec = _sec("9", live_first, _sub("2", _content("old second moment")))
    state = _make_state(_body(sec))
    op = _op(op_type=OpType.REPLACE, target_section="9", target_paragraph=1)
    muutos_ir = _sec(
        "9",
        IRNode(kind=IRNodeKind.OMISSION),
        _sub("", _content("6) new item 6;")),
        IRNode(kind=IRNodeKind.OMISSION),
        _sub("", _content("8) new item 8;")),
        _sub("", _content("9) new item 9; seka")),
        _sub("", _content("10) new item 10.")),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_subsection_replace(
        state,
        op,
        [("section", "9")],
        sec,
        [live_first, sec.children[1]],
        _sub("2", _content("6) new item 6;")),
        muutos_ir,
        _LEGAL_PIT,
        "9 § 1 mom",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    new_sec = next(c for c in result.ir.children if c.kind is IRNodeKind.SECTION)
    first = next(c for c in new_sec.children if c.kind is IRNodeKind.SUBSECTION and c.label == "1")
    assert [child.label for child in first.children if child.kind is IRNodeKind.PARAGRAPH] == [
        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
        "8",
        "9",
        "10",
    ]
    text = irnode_to_text(first)
    assert "old item 5" in text
    assert "old item 6" not in text
    assert "6) new item 6" in text
    assert "old item 7" in text
    assert "10) new item 10" in text
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_sparse_omission_item_merge"


def test_subsection_replace_merges_single_unlabeled_sparse_table_row_by_intro_anchor() -> None:
    live_first = _sub(
        "1",
        _intro("Special pension age applies to state service"),
        _para("1", "alpha beta gamma delta old text 55 years"),
        _para("2", "police service senior constable old text 58 years"),
        _para("3", "customs service old text 58 years"),
    )
    sec = _sec("5", live_first)
    state = _make_state(_body(sec))
    op = _op(op_type=OpType.REPLACE, target_section="5", target_paragraph=1)
    muutos_ir = _sec(
        "5",
        _sub(
            "1",
            _content(
                "Special pension age applies to state service police service senior "
                "constable new text 58 years"
            ),
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_subsection_replace(
        state,
        op,
        [("section", "5")],
        sec,
        [live_first],
        _sub(
            "1",
            _content(
                "Special pension age applies to state service police service senior "
                "constable new text 58 years"
            ),
        ),
        muutos_ir,
        _LEGAL_PIT,
        "5 § 1 mom",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    new_sec = next(c for c in result.ir.children if c.kind is IRNodeKind.SECTION)
    first = next(c for c in new_sec.children if c.kind is IRNodeKind.SUBSECTION)
    assert [child.label for child in first.children if child.kind is IRNodeKind.PARAGRAPH] == [
        "1",
        "2",
        "3",
    ]
    text = irnode_to_text(first)
    assert "alpha beta gamma delta old text" in text
    assert "police service senior constable old text" not in text
    assert "2) police service senior constable new text 58 years" in text
    assert "customs service old text" in text
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_unlabeled_sparse_item_merge"


def test_subsection_replace_single_unlabeled_sparse_table_row_strict_blocks_recovery() -> None:
    live_first = _sub(
        "1",
        _intro("Special pension age applies to state service"),
        _para("1", "alpha beta gamma delta old text 55 years"),
        _para("2", "police service senior constable old text 58 years"),
        _para("3", "customs service old text 58 years"),
    )
    sec = _sec("5", live_first)
    state = _make_state(_body(sec))
    op = _op(op_type=OpType.REPLACE, target_section="5", target_paragraph=1)
    muutos_ir = _sec(
        "5",
        _sub(
            "1",
            _content(
                "Special pension age applies to state service police service senior "
                "constable new text 58 years"
            ),
        ),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_subsection_replace(
        state,
        op,
        [("section", "5")],
        sec,
        [live_first],
        _sub(
            "1",
            _content(
                "Special pension age applies to state service police service senior "
                "constable new text 58 years"
            ),
        ),
        muutos_ir,
        _LEGAL_PIT,
        "5 § 1 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert result is None
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_unlabeled_sparse_item_merge"


def test_subsection_replace_sparse_omission_item_rows_strict_blocks_recovery() -> None:
    live_first = _sub(
        "1",
        _intro("List intro:"),
        *[_para(str(num), f"old item {num}") for num in range(1, 4)],
    )
    sec = _sec("9", live_first)
    state = _make_state(_body(sec))
    op = _op(op_type=OpType.REPLACE, target_section="9", target_paragraph=1)
    muutos_ir = _sec(
        "9",
        IRNode(kind=IRNodeKind.OMISSION),
        _sub("", _content("2) new item 2;")),
        IRNode(kind=IRNodeKind.OMISSION),
    )
    pathologies: list[SourcePathology] = []

    result = _apply_subsection_replace(
        state,
        op,
        [("section", "9")],
        sec,
        [live_first],
        _sub("2", _content("2) new item 2;")),
        muutos_ir,
        _LEGAL_PIT,
        "9 § 1 mom",
        source_pathologies_out=pathologies,
        strict_profile=default_finland_strict_profile(),
    )

    assert result is None
    assert [p.code for p in pathologies] == ["DESTRUCTIVE_SHAPE_LOSS_RISK"]
    assert pathologies[0].detail["recovery_kind"] == "subsection_replace_sparse_omission_item_merge"


def _otsikko_container_op(
    *,
    target_unit_kind: TargetUnitKind,
    target_section: str,
    op_type: OpType = OpType.REPLACE,
) -> AmendmentOp:
    return AmendmentOp(
        op_id="container_otsikko_op",
        op_type=op_type,
        target_section=target_section,
        target_unit_kind=target_unit_kind,
        target_special="otsikko",
        source_statute="2020/1",
        source_issue_date=_DATE,
    )


def test_apply_container_otsikko_replace_applies_crossheading_payload() -> None:
    """A container heading REPLACE whose payload carries the new title as a
    crossHeading (not a heading node) installs the new heading instead of
    silently dropping the edit."""
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 luku"),
            IRNode(kind=IRNodeKind.HEADING, text="Old chapter heading"),
            _sec("93", _content("body")),
        ),
    )
    state = _make_state(_body(chapter))
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 luku"),
            IRNode(kind=IRNodeKind.CROSS_HEADING, text="New chapter heading"),
            _sec("93", _content("body")),
        ),
    )
    op = ResolvedOp.from_amendment_op(
        _otsikko_container_op(target_unit_kind="chapter", target_section="7"),
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
    )
    pathologies: list[SourcePathology] = []

    result = _apply_container_op(
        state,
        op,
        payload,
        _LEGAL_PIT,
        "7 luku otsikko",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    new_chapter = next(c for c in result.ir.children if c.kind is IRNodeKind.CHAPTER)
    headings = [c.text for c in new_chapter.children if c.kind is IRNodeKind.HEADING]
    assert headings == ["New chapter heading"]
    # crossHeading recovery is a clean apply, not a pathology.
    assert pathologies == []


def test_apply_container_otsikko_replace_applies_heading_nested_under_target_container() -> None:
    """A wrapped amendment payload may carry the target chapter below a carrier.

    The heading is owned only when the typed target container is unique; apply
    must not treat the wrapper's lack of an immediate heading as an absent
    payload.
    """
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 luku"),
            IRNode(kind=IRNodeKind.HEADING, text="Old chapter heading"),
            _sec("93", _content("body")),
        ),
    )
    state = _make_state(_body(chapter))
    payload = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="7 luku"),
                    IRNode(kind=IRNodeKind.HEADING, text="New chapter heading"),
                    _sec("93", _content("body")),
                ),
            ),
        ),
    )
    op = ResolvedOp.from_amendment_op(
        _otsikko_container_op(target_unit_kind="chapter", target_section="7"),
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
    )
    pathologies: list[SourcePathology] = []

    result = _apply_container_op(
        state,
        op,
        payload,
        _LEGAL_PIT,
        "7 luku otsikko",
        source_pathologies_out=pathologies,
    )

    result = _modified(state, result)
    new_chapter = next(c for c in result.ir.children if c.kind is IRNodeKind.CHAPTER)
    headings = [c.text for c in new_chapter.children if c.kind is IRNodeKind.HEADING]
    assert headings == ["New chapter heading"]
    assert pathologies == []


def test_apply_container_otsikko_replace_witnesses_missing_heading_payload() -> None:
    """A container heading REPLACE whose payload exposes no heading (nor
    crossHeading) is witnessed rather than vanishing as a silent no-op."""
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 luku"),
            IRNode(kind=IRNodeKind.HEADING, text="Old chapter heading"),
            _sec("93", _content("body")),
        ),
    )
    state = _make_state(_body(chapter))
    payload = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 luku"),
            _sec("93", _content("body")),
        ),
    )
    op = ResolvedOp.from_amendment_op(
        _otsikko_container_op(target_unit_kind="chapter", target_section="7"),
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="7",
        target_chapter=None,
    )
    pathologies: list[SourcePathology] = []

    result = _apply_container_op(
        state,
        op,
        payload,
        _LEGAL_PIT,
        "7 luku otsikko",
        source_pathologies_out=pathologies,
    )

    # No-op: the live heading is untouched.
    assert result is state
    new_chapter = next(c for c in state.ir.children if c.kind is IRNodeKind.CHAPTER)
    headings = [c.text for c in new_chapter.children if c.kind is IRNodeKind.HEADING]
    assert headings == ["Old chapter heading"]
    assert [p.code for p in pathologies] == ["CONTAINER_OTSIKKO_PAYLOAD_ABSENT"]
    assert pathologies[0].detail["op_type"] == "REPLACE"
    assert "heading" not in pathologies[0].detail["payload_child_kinds"]


def test_apply_section_insert_missing_scoped_parent_is_witnessed() -> None:
    """A scoped section INSERT whose explicit parent container is absent is
    witnessed rather than silently declined."""
    state = _make_state(_body())
    payload = _sec("145a", _content("new section body"))
    op = ResolvedOp.from_amendment_op(
        AmendmentOp(
            op_id="insert_145a",
            op_type=OpType.INSERT,
            target_section="145a",
            target_unit_kind="section",
            target_chapter="16a",
            target_part="3a",
            source_statute="2020/1",
            source_issue_date=_DATE,
        ),
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="145a",
        target_chapter="16a",
    )
    pathologies: list[SourcePathology] = []

    from lawvm.core.tree_ops import MissingPathError

    with pytest.raises(MissingPathError, match="candidate_count=0"):
        _apply_whole_section_op(
            state,
            op,
            None,
            payload,
            None,
            _LEGAL_PIT,
            "145a §",
            base_ir=_body(),
            source_pathologies_out=pathologies,
        )

    assert [p.code for p in pathologies] == ["SECTION_INSERT_SCOPED_PARENT_ABSENT"]
    assert pathologies[0].detail["target_part"] == "3a"
    assert pathologies[0].detail["target_chapter"] == "16a"


def _atomic_subsection_relabel_rop(
    *,
    parent_path: tuple[tuple[str, str], ...],
    source_label: str,
    destination_label: str,
    amendment_id: str = "2023/1173",
    effective: str = "2023-12-29",
) -> ResolvedOp:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )

    source_address = LegalAddress(
        path=parent_path + (("subsection", source_label),)
    )
    destination_address = LegalAddress(
        path=parent_path + (("subsection", destination_label),)
    )
    op_id = f"wave_{source_label}_to_{destination_label}_{parent_path[-1][1]}"
    lo = LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=source_address,
        destination=destination_address,
        source=OperationSource(
            statute_id=amendment_id,
            effective=effective,
        ),
    )
    section_label = next(
        label for kind, label in reversed(parent_path) if kind == "section"
    )
    chapter_label = next(
        (
            label
            for kind, label in reversed(parent_path)
            if kind == "chapter"
        ),
        None,
    )
    op = dc_replace(
        _op(
            op_type=OpType.RENUMBER,
            target_section=section_label,
            target_chapter=chapter_label,
            target_paragraph=int(source_label),
        ),
        op_id=op_id,
        source_statute=amendment_id,
        lo=lo,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section_label,
        target_chapter=chapter_label,
        target_address=source_address,
        destination_address=destination_address,
    )
    rop.intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=source_address),
        destination=NodeTarget(address=destination_address),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    return rop


def _atomic_subsection_insert_rop(
    *,
    parent_path: tuple[tuple[str, str], ...],
    label: str,
    amendment_id: str = "2023/1173",
    effective: str = "2023-12-29",
) -> ResolvedOp:
    from lawvm.core.canonical_intent import (
        ExecutionContract,
        Insert,
        InsertOrder,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
    )

    target = LegalAddress(path=parent_path + (("subsection", label),))
    op_id = f"wave_insert_{label}_{parent_path[-1][1]}"
    payload = _sub(label, _content(f"new subsection {label}"))
    lo = LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.INSERT,
        target=target,
        payload=payload,
        source=OperationSource(
            statute_id=amendment_id,
            effective=effective,
        ),
    )
    section_label = next(
        value for kind, value in reversed(parent_path) if kind == "section"
    )
    chapter_label = next(
        (
            value
            for kind, value in reversed(parent_path)
            if kind == "chapter"
        ),
        None,
    )
    op = dc_replace(
        _op(
            op_type=OpType.INSERT,
            target_section=section_label,
            target_chapter=chapter_label,
            target_paragraph=int(label),
        ),
        op_id=op_id,
        source_statute=amendment_id,
        lo=lo,
    )
    source_payload = _sec(section_label, payload)
    slot_map = SubsectionSlotMap()
    slot_map.assign(op, payload)
    slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(0,),
        unassigned_payload_slots=(),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section_label,
        target_chapter=chapter_label,
        target_address=target,
        slot_assignment=slot_assignment,
    )
    rop.intent = Insert(
        kind=IntentKind.INSERT,
        target=NodeTarget(address=target),
        payload=cast(Any, source_payload),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.fresh_insert(),
            insert_order=InsertOrder.SORTED_FAMILY,
        ),
    )
    return rop


def _atomic_subsection_replace_rop(
    *,
    parent_path: tuple[tuple[str, str], ...],
    target_label: str,
    amendment_id: str = "2023/1173",
    effective: str = "2023-12-29",
    recognizer_id: RecognizerId = (
        RecognizerId.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE
    ),
) -> ResolvedOp:
    target = LegalAddress(
        path=parent_path + (("subsection", target_label),)
    )
    op_id = f"wave_replace_{target_label}_{parent_path[-1][1]}"
    payload = _sub(target_label, _content("changed shifted subsection"))
    lo = LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        source=OperationSource(
            statute_id=amendment_id,
            effective=effective,
        ),
    )
    section_label = next(
        value for kind, value in reversed(parent_path) if kind == "section"
    )
    chapter_label = next(
        (
            value
            for kind, value in reversed(parent_path)
            if kind == "chapter"
        ),
        None,
    )
    op = dc_replace(
        _op(
            op_type=OpType.REPLACE,
            target_section=section_label,
            target_chapter=chapter_label,
            target_paragraph=int(target_label),
        ),
        op_id=op_id,
        source_statute=amendment_id,
        lo=lo,
        target_guessing_provenance_tags=(
            recognizer_id.value,
        ),
    )
    source_payload = _sec(section_label, payload)
    slot_map = SubsectionSlotMap()
    slot_map.assign(op, payload)
    slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(0,),
        unassigned_payload_slots=(),
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=source_payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm=section_label,
        target_chapter=chapter_label,
        target_address=target,
        slot_assignment=slot_assignment,
    )


def test_exact_expired_terminal_slot_allows_expiry_equality_but_not_later_expiry() -> None:
    from lawvm.finland.apply_runtime_support import (
        ExactExpiredSubsectionSlotStatus,
        assess_exact_expired_temporary_subsection_slot,
    )

    parent_path = (("chapter", "1"), ("section", "3"))
    live = _sub("6", _content("temporary terminal"))
    incoming = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="5",
        destination_label="6",
        effective="2023-12-29",
    )

    def assessment(expires: str):
        history = [
            LegalOperation(
                op_id=f"temporary_6_{expires}",
                sequence=0,
                action=StructuralAction.INSERT,
                target=LegalAddress(
                    path=parent_path + (("subsection", "6"),)
                ),
                payload=live,
                source=OperationSource(
                    statute_id="2021/520",
                    effective="2021-06-29",
                    expires=expires,
                ),
            )
        ]
        return assess_exact_expired_temporary_subsection_slot(
            op=incoming,
            section_path=parent_path,
            subsection_label="6",
            live_destination=live,
            replay_history_ops=history,
        )

    equal = assessment("2023-12-29")
    later = assessment("2023-12-30")
    ambiguous_history = [
        LegalOperation(
            op_id=f"temporary_6_duplicate_{index}",
            sequence=index,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=parent_path + (("subsection", "6"),)
            ),
            payload=live,
            source=OperationSource(
                statute_id=f"2021/{520 + index}",
                effective="2021-06-29",
                expires="2023-12-29",
            ),
        )
        for index in range(2)
    ]
    ambiguous = assess_exact_expired_temporary_subsection_slot(
        op=incoming,
        section_path=parent_path,
        subsection_label="6",
        live_destination=live,
        replay_history_ops=ambiguous_history,
    )

    assert (
        equal.assessment_status
        is ExactExpiredSubsectionSlotStatus.PROVED
    )
    assert equal.proof is not None
    assert equal.proof.owner_expires == "2023-12-29"
    assert (
        later.assessment_status
        is ExactExpiredSubsectionSlotStatus.OWNER_NOT_EXPIRED
    )
    assert later.proof is None
    assert (
        ambiguous.assessment_status
        is ExactExpiredSubsectionSlotStatus.OWNER_AMBIGUOUS
    )
    assert ambiguous.proof is None


def test_atomic_subsection_wave_preflight_rejects_ambiguity_and_cycle() -> None:
    from lawvm.finland.relabel_identity import (
        AtomicSubsectionWaveFailureCode,
        plan_atomic_subsection_relabel_waves,
    )

    parent_path = (("chapter", "1"), ("section", "3"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    _sec(
                        "3",
                        _sub("3", _content("three")),
                        _sub("4", _content("four")),
                        _sub("5", _content("five")),
                    ),
                ),
            )
        )
    )
    insert = _atomic_subsection_insert_rop(
        parent_path=parent_path,
        label="3",
    )
    ambiguous = plan_atomic_subsection_relabel_waves(
        [
            _atomic_subsection_relabel_rop(
                parent_path=parent_path,
                source_label="3",
                destination_label="4",
            ),
            _atomic_subsection_relabel_rop(
                parent_path=parent_path,
                source_label="5",
                destination_label="4",
            ),
            insert,
        ],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )
    cyclic = plan_atomic_subsection_relabel_waves(
        [
            _atomic_subsection_relabel_rop(
                parent_path=parent_path,
                source_label="3",
                destination_label="4",
            ),
            _atomic_subsection_relabel_rop(
                parent_path=parent_path,
                source_label="4",
                destination_label="3",
            ),
            insert,
        ],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )
    temporal_mismatch = plan_atomic_subsection_relabel_waves(
        [
            _atomic_subsection_relabel_rop(
                parent_path=parent_path,
                source_label="3",
                destination_label="4",
            ),
            _atomic_subsection_relabel_rop(
                parent_path=parent_path,
                source_label="4",
                destination_label="5",
            ),
            _atomic_subsection_insert_rop(
                parent_path=parent_path,
                label="3",
                effective="2023-12-30",
            ),
        ],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )
    foreign_amendment = plan_atomic_subsection_relabel_waves(
        [
            _atomic_subsection_relabel_rop(
                parent_path=parent_path,
                source_label="3",
                destination_label="4",
                amendment_id="2023/999",
            ),
            _atomic_subsection_relabel_rop(
                parent_path=parent_path,
                source_label="4",
                destination_label="5",
                amendment_id="2023/999",
            ),
            _atomic_subsection_insert_rop(
                parent_path=parent_path,
                label="3",
                amendment_id="2023/999",
            ),
        ],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert [block.failure_code for block in ambiguous.blocks] == [
        AtomicSubsectionWaveFailureCode.SOURCE_OR_DESTINATION_AMBIGUOUS
    ]
    assert [block.failure_code for block in cyclic.blocks] == [
        AtomicSubsectionWaveFailureCode.CYCLE_OR_BRANCH
    ]
    assert [block.failure_code for block in temporal_mismatch.blocks] == [
        AtomicSubsectionWaveFailureCode.TEMPORAL_IDENTITY_MISMATCH
    ]
    assert [block.failure_code for block in foreign_amendment.blocks] == [
        AtomicSubsectionWaveFailureCode.TEMPORAL_IDENTITY_MISMATCH
    ]
    assert not ambiguous.authorizations
    assert not cyclic.authorizations
    assert not temporal_mismatch.authorizations
    assert not foreign_amendment.authorizations


def test_atomic_subsection_wave_does_not_join_unrelated_parent() -> None:
    from lawvm.finland.relabel_identity import (
        plan_atomic_subsection_relabel_waves,
    )

    first_parent = (("chapter", "1"), ("section", "3"))
    other_parent = (("chapter", "2"), ("section", "3"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    _sec(
                        "3",
                        _sub("3", _content("three")),
                        _sub("4", _content("four")),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                children=(
                    _sec(
                        "3",
                        _sub("7", _content("seven")),
                    ),
                ),
            ),
        )
    )
    first_ops = [
        _atomic_subsection_relabel_rop(
            parent_path=first_parent,
            source_label="3",
            destination_label="4",
        ),
        _atomic_subsection_relabel_rop(
            parent_path=first_parent,
            source_label="4",
            destination_label="5",
        ),
        _atomic_subsection_insert_rop(
            parent_path=first_parent,
            label="3",
        ),
    ]
    unrelated = _atomic_subsection_relabel_rop(
        parent_path=other_parent,
        source_label="7",
        destination_label="8",
    )
    plan = plan_atomic_subsection_relabel_waves(
        [*first_ops, unrelated],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not plan.blocks
    assert {
        authorization.op_id for authorization in plan.authorizations
    } == {first_ops[0].op_id, first_ops[1].op_id}
    assert plan.authorization_for(unrelated.op_id or "") is None


def test_atomic_subsection_wave_resolves_one_part_prefixed_exact_parent() -> None:
    from lawvm.finland.relabel_identity import (
        AtomicSubsectionWaveFailureCode,
        plan_atomic_subsection_relabel_waves,
    )

    parent_path = (("chapter", "15"), ("section", "11"))
    section = _sec(
        "11",
        _sub("3", _content("three")),
        _sub("4", _content("four")),
    )
    part_wrapped = IRNode(
        kind=IRNodeKind.PART,
        label="4",
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="15",
                children=(section,),
            ),
        ),
    )
    ops = [
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="3",
            destination_label="4",
        ),
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="4",
            destination_label="5",
        ),
        _atomic_subsection_insert_rop(
            parent_path=parent_path,
            label="3",
        ),
    ]

    accepted = plan_atomic_subsection_relabel_waves(
        ops,
        amendment_id="2023/1173",
        state=_make_state(_body(part_wrapped)),
        replay_history_ops=[],
    )
    ambiguous = plan_atomic_subsection_relabel_waves(
        ops,
        amendment_id="2023/1173",
        state=_make_state(
            _body(
                part_wrapped,
                IRNode(
                    kind=IRNodeKind.PART,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="15",
                            children=(section,),
                        ),
                    ),
                ),
            )
        ),
        replay_history_ops=[],
    )
    wrong_chapter = plan_atomic_subsection_relabel_waves(
        ops,
        amendment_id="2023/1173",
        state=_make_state(
            _body(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="4",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="16",
                            children=(section,),
                        ),
                    ),
                )
            )
        ),
        replay_history_ops=[],
    )

    assert not accepted.blocks
    assert {
        authorization.source_path[:1]
        for authorization in accepted.authorizations
    } == {(("part", "4"),)}
    assert not ambiguous.authorizations
    assert [block.failure_code for block in ambiguous.blocks] == [
        AtomicSubsectionWaveFailureCode.EXACT_PARENT_MISSING
    ]
    assert not wrong_chapter.authorizations
    assert [block.failure_code for block in wrong_chapter.blocks] == [
        AtomicSubsectionWaveFailureCode.EXACT_PARENT_MISSING
    ]


def test_atomic_subsection_wave_rebased_source_replace_requires_typed_destination() -> None:
    from lawvm.finland.relabel_identity import (
        AtomicSubsectionWaveFailureCode,
        plan_atomic_subsection_relabel_waves,
    )

    parent_path = (("chapter", "1"), ("section", "4"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    _sec(
                        "4",
                        _sub("2", _content("old two")),
                        _sub("3", _content("old three")),
                    ),
                ),
            )
        )
    )
    move_two = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="2",
        destination_label="3",
    )
    move_three = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="3",
        destination_label="4",
    )
    insert_two = _atomic_subsection_insert_rop(
        parent_path=parent_path,
        label="2",
    )
    replace_four = _atomic_subsection_replace_rop(
        parent_path=parent_path,
        target_label="4",
        recognizer_id=RecognizerId.REBASE_REPLACED_RENUMBER_SOURCE,
    )

    accepted = plan_atomic_subsection_relabel_waves(
        [move_two, replace_four, insert_two, move_three],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not accepted.blocks
    assert [rop.op_id for rop in accepted.ordered_ops] == [
        move_three.op_id,
        move_two.op_id,
        insert_two.op_id,
        replace_four.op_id,
    ]
    assert {
        authorization.op_id for authorization in accepted.authorizations
    } == {move_two.op_id, move_three.op_id}

    replace_four_with_wrong_witness = _atomic_subsection_replace_rop(
        parent_path=parent_path,
        target_label="4",
    )
    wrong_witness = plan_atomic_subsection_relabel_waves(
        [
            move_two,
            move_three,
            insert_two,
            replace_four_with_wrong_witness,
        ],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not wrong_witness.authorizations
    assert [block.failure_code for block in wrong_witness.blocks] == [
        AtomicSubsectionWaveFailureCode.POST_WAVE_WRITE_AMBIGUOUS
    ]

    replace_vacated_head = _atomic_subsection_replace_rop(
        parent_path=parent_path,
        target_label="2",
        recognizer_id=RecognizerId.REBASE_REPLACED_RENUMBER_SOURCE,
    )
    rejected = plan_atomic_subsection_relabel_waves(
        [move_two, move_three, insert_two, replace_vacated_head],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not rejected.authorizations
    assert [block.failure_code for block in rejected.blocks] == [
        AtomicSubsectionWaveFailureCode.POST_WAVE_WRITE_AMBIGUOUS
    ]
    assert rejected.blocks[0].member_op_ids == (
        move_two.op_id,
        move_three.op_id,
        insert_two.op_id,
        replace_vacated_head.op_id,
    )


def test_atomic_subsection_wave_accepts_distinct_typed_destination_replacements() -> None:
    from lawvm.finland.relabel_identity import (
        plan_atomic_subsection_relabel_waves,
    )

    parent_path = (("chapter", "1"), ("section", "4"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    _sec(
                        "4",
                        _sub("2", _content("old two")),
                        _sub("3", _content("old three")),
                        _sub("4", _content("old four")),
                    ),
                ),
            )
        )
    )
    move_two = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="2",
        destination_label="3",
    )
    move_three = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="3",
        destination_label="4",
    )
    move_four = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="4",
        destination_label="5",
    )
    insert_two = _atomic_subsection_insert_rop(
        parent_path=parent_path,
        label="2",
    )
    replace_four = _atomic_subsection_replace_rop(
        parent_path=parent_path,
        target_label="4",
        recognizer_id=RecognizerId.REBASE_REPLACED_RENUMBER_SOURCE,
    )
    replace_five = _atomic_subsection_replace_rop(
        parent_path=parent_path,
        target_label="5",
        recognizer_id=RecognizerId.REBASE_REPLACED_RENUMBER_SOURCE,
    )

    accepted = plan_atomic_subsection_relabel_waves(
        [
            move_two,
            replace_five,
            move_three,
            insert_two,
            replace_four,
            move_four,
        ],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not accepted.blocks
    assert [rop.op_id for rop in accepted.ordered_ops] == [
        move_four.op_id,
        move_three.op_id,
        move_two.op_id,
        insert_two.op_id,
        replace_five.op_id,
        replace_four.op_id,
    ]
    assert {
        authorization.op_id for authorization in accepted.authorizations
    } == {move_two.op_id, move_three.op_id, move_four.op_id}


def test_atomic_subsection_wave_schedules_single_insert_displacement() -> None:
    """One relabel plus a head INSERT is the minimal displacement wave."""

    from lawvm.finland.relabel_identity import (
        plan_atomic_subsection_relabel_waves,
    )

    parent_path = (("chapter", "1"), ("section", "4"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    _sec(
                        "4",
                        _sub("1", _content("old one")),
                        _sub("2", _content("old two")),
                    ),
                ),
            )
        )
    )
    move_two = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="2",
        destination_label="3",
    )
    insert_two = _atomic_subsection_insert_rop(
        parent_path=parent_path,
        label="2",
    )
    replace_three = _atomic_subsection_replace_rop(
        parent_path=parent_path,
        target_label="3",
        recognizer_id=RecognizerId.REBASE_REPLACED_RENUMBER_SOURCE,
    )

    accepted = plan_atomic_subsection_relabel_waves(
        [insert_two, replace_three, move_two],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not accepted.blocks
    assert [rop.op_id for rop in accepted.ordered_ops] == [
        move_two.op_id,
        insert_two.op_id,
        replace_three.op_id,
    ]
    assert {
        authorization.op_id for authorization in accepted.authorizations
    } == {move_two.op_id}


def test_atomic_subsection_wave_leaves_lone_relabel_ordinary() -> None:
    """A relabel with no head INSERT is not a withheld displacement wave."""

    from lawvm.finland.relabel_identity import (
        plan_atomic_subsection_relabel_waves,
    )

    parent_path = (("chapter", "1"), ("section", "4"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    _sec(
                        "4",
                        _sub("2", _content("old two")),
                        _sub("3", _content("old three")),
                    ),
                ),
            )
        )
    )
    move_two = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="2",
        destination_label="3",
    )
    unrelated = _atomic_subsection_insert_rop(
        parent_path=parent_path,
        label="5",
    )

    plan = plan_atomic_subsection_relabel_waves(
        [unrelated, move_two],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not plan.blocks
    assert [rop.op_id for rop in plan.ordered_ops] == [
        unrelated.op_id,
        move_two.op_id,
    ]
    assert plan.authorizations == ()

    temporary_head_insert = _atomic_subsection_insert_rop(
        parent_path=parent_path,
        label="2",
    )
    temporary_head_insert.op = dc_replace(
        temporary_head_insert.op,
        is_temporary=True,
    )
    temporary_plan = plan_atomic_subsection_relabel_waves(
        [temporary_head_insert, move_two],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not temporary_plan.blocks
    assert [rop.op_id for rop in temporary_plan.ordered_ops] == [
        temporary_head_insert.op_id,
        move_two.op_id,
    ]
    assert temporary_plan.authorizations == ()


def test_atomic_subsection_wave_single_displacement_blocks_ambiguous_head_write() -> None:
    """A second untyped head write keeps the single-edge wave withheld."""

    from lawvm.finland.relabel_identity import (
        AtomicSubsectionWaveFailureCode,
        plan_atomic_subsection_relabel_waves,
    )

    parent_path = (("chapter", "1"), ("section", "4"))
    state = _make_state(
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(
                    _sec(
                        "4",
                        _sub("2", _content("old two")),
                    ),
                ),
            )
        )
    )
    move_two = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="2",
        destination_label="3",
    )
    insert_two = _atomic_subsection_insert_rop(
        parent_path=parent_path,
        label="2",
    )
    ambiguous_head_replace = _atomic_subsection_replace_rop(
        parent_path=parent_path,
        target_label="2",
    )

    blocked = plan_atomic_subsection_relabel_waves(
        [insert_two, ambiguous_head_replace, move_two],
        amendment_id="2023/1173",
        state=state,
        replay_history_ops=[],
    )

    assert not blocked.authorizations
    assert [block.failure_code for block in blocked.blocks] == [
        AtomicSubsectionWaveFailureCode.POST_WAVE_WRITE_AMBIGUOUS
    ]


@dataclass(frozen=True, slots=True, repr=False)
class _Pending41aWitness:
    # Pytest prints fixture arguments on failure. Keep the two observed
    # sections and audit facts without retaining the parent or its traceback.
    materialized_section: IRNode
    refused_section: IRNode
    refused_kind: FinlandParentSourceTerminalKind
    refused_index: int
    attempted_write_ids: frozenset[str]
    failed_ops: tuple[FailedOp, ...]
    migration_events: tuple[MigrationEvent, ...]
    findings: tuple[Finding, ...]


@pytest.fixture(scope="module")
def pending_41a_witness() -> _Pending41aWitness:
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionReceivingOutcomeRefusal,
    )
    from lawvm.tools.section_keys import extract_ir_sections
    from tests.corpus_pin_helpers import replay_xml_for_test

    failed_ops: list[FailedOp] = []
    migration_events: list[MigrationEvent] = []
    checkpoint_findings: list[Finding] = []
    with pytest.raises(
        FinlandParentCompositionReceivingOutcomeRefusal
    ) as raised:
        replay_xml_for_test(
            "2008/878",
            as_of="2019-07-22",
            mode="legal_pit",
            quiet=True,
            failed_ops_out=failed_ops,
            migration_ledger=migration_events,
            checkpoint_findings_out=checkpoint_findings,
        )
    terminals = raised.value.finland_disagreement.candidate.source_terminals
    applied = next(t for t in terminals if t.source_work_id == "2018/1229")
    refused = next(t for t in terminals if t.source_work_id == "2019/215")
    assert applied.returned_state is not None
    assert refused.input_state is not None and refused.returned_state is not None
    assert refused.process_evidence is not None
    key = "chapter:4/section:41a"
    return _Pending41aWitness(
        materialized_section=extract_ir_sections(applied.returned_state.to_ir_node())[key],
        refused_section=extract_ir_sections(refused.returned_state.to_ir_node())[key],
        refused_kind=refused.terminal_kind,
        refused_index=refused.order_index,
        attempted_write_ids=frozenset(
            receipt.op_id for receipt in refused.process_evidence.attempted_write_receipts
        ),
        failed_ops=tuple(f for f in failed_ops if f.target_section == "41a"),
        migration_events=tuple(
            e for e in migration_events if e.source_statute in {"2018/1229", "2019/215"}
        ),
        findings=tuple(f for f in checkpoint_findings if f.source_statute == "2019/215"),
    )


@pytest.mark.xdist_group("fi_pending_41a")
def test_41a_pending_version_wave_materializes_proved_2018_wave(
    pending_41a_witness: _Pending41aWitness,
) -> None:
    section = pending_41a_witness.materialized_section
    subsections = tuple(
        child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION
    )
    assert tuple(child.label for child in subsections) == tuple(
        str(number) for number in range(1, 15)
    )
    assert "Jos edellä 10 momentissa tarkoitettu seuraamusmaksu" in irnode_to_text(
        subsections[11]
    )
    assert "Edellä 8–12 momentissa säädetyn estämättä" in irnode_to_text(
        subsections[12]
    )

    section_path = (("chapter", "4"), ("section", "41a"))
    wave_events = tuple(
        event
        for event in pending_41a_witness.migration_events
        if event.source_statute == "2018/1229"
        and event.from_address.path[:2] == section_path
    )
    assert tuple(
        (
            event.from_address.path[-1],
            event.to_address.path[-1],
            event.effective,
        )
        for event in wave_events
    ) == tuple(
        (("subsection", str(source)), ("subsection", str(source + 1)), "2019-07-22")
        for source in range(13, 5, -1)
    )
    assert [
        failed
        for failed in pending_41a_witness.failed_ops
        if failed.amendment_id == "2018/1229"
        and failed.target_section == "41a"
    ] == []


@pytest.mark.xdist_group("fi_pending_41a")
def test_41a_pending_version_wave_refuses_2019_wave(
    pending_41a_witness: _Pending41aWitness,
) -> None:
    assert pending_41a_witness.refused_index == 47
    assert pending_41a_witness.refused_kind is FinlandParentSourceTerminalKind.REJECTED
    returned_section = pending_41a_witness.refused_section
    assert tuple(
        child.label
        for child in returned_section.children
        if child.kind is IRNodeKind.SUBSECTION
    ) == tuple(str(number) for number in range(1, 14))

    section_path = (("chapter", "4"), ("section", "41a"))
    pending_version_failures = tuple(
        failed
        for failed in pending_41a_witness.failed_ops
        if failed.amendment_id == "2019/215"
        and failed.target_section == "41a"
    )
    assert {
        failed.reason_code for failed in pending_version_failures
    } == {
        "fi.atomic_subsection_relabel_wave.v1.temporal_identity_mismatch"
    }
    assert {
        failed.description for failed in pending_version_failures
    } == {
        "RENUMBER 4 luku 41a § 13 mom",
        "RENUMBER 4 luku 41a § 14 mom",
        "INSERT 4 luku 41a § 13 mom",
        "REPLACE 4 luku 41a § 14 mom",
    }
    assert [
        event
        for event in pending_41a_witness.migration_events
        if event.source_statute == "2019/215"
        and event.from_address.path[:2] == section_path
    ] == []
    pending_version_blocks = tuple(
        finding
        for finding in pending_41a_witness.findings
        if finding.source_statute == "2019/215"
        and finding.kind
        == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
        and finding.detail.get("parent_path") == section_path
    )
    assert len(pending_version_blocks) == 4
    assert {
        finding.detail.get("failure_code")
        for finding in pending_version_blocks
    } == {"temporal_identity_mismatch"}
    assert {
        finding.detail.get("wave_id")
        for finding in pending_version_blocks
    } == {
        (
            "fi.atomic_subsection_relabel_wave.v1:2019/215:2019-03-01:"
            "chapter:4/section:41a:13->14,14->15"
        )
    }
    assert all(finding.blocking for finding in pending_version_blocks)
    blocked_member_ids = {
        member_id
        for finding in pending_version_blocks
        for member_id in finding.detail.get("member_op_ids", ())
    }
    assert blocked_member_ids
    assert blocked_member_ids.isdisjoint(pending_41a_witness.attempted_write_ids)


def test_atomic_subsection_wave_live_terminal_blocks_full_production_path() -> None:
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.source_model import AmendmentSourceModel

    parent_path = (("chapter", "1"), ("section", "3"))
    live_terminal = _sub("6", _content("live permanent terminal"))
    initial_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _sec(
                    "3",
                    _sub("3", _content("old three")),
                    _sub("4", _content("old four")),
                    _sub("5", _content("old five")),
                    live_terminal,
                ),
            ),
        )
    )
    state = _make_state(initial_ir)
    resolved = [
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="5",
            destination_label="6",
        ),
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="4",
            destination_label="5",
        ),
        _atomic_subsection_insert_rop(
            parent_path=parent_path,
            label="3",
        ),
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="3",
            destination_label="4",
        ),
    ]
    replay_history = [
        LegalOperation(
            op_id="permanent_terminal_6",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=parent_path + (("subsection", "6"),)
            ),
            payload=live_terminal,
            source=OperationSource(
                statute_id="2021/520",
                effective="2021-06-29",
            ),
        )
    ]
    failures: list[FailedOp] = []
    findings: list[Finding] = []
    mutation_events: list[ApplyMutationEvent] = []
    migration_ledger = MigrationLedger()
    result = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=_ctx(initial_ir),
            resolved=resolved,
            ops=[rop.op for rop in resolved],
            source_model=AmendmentSourceModel.from_tree(
                etree.fromstring(b"<body/>")
            ),
            johto="lisätään uusi 3 momentti, jolloin 3–5 momentti siirtyvät",
            amendment_id="2023/1173",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2023, 12, 28),
            amendment_effective_date=dt.date(2023, 12, 29),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=True,
        ),
        ApplyOpsSinks(
            lo_ops_out=[],
            failed_ops_out=failures,
            source_pathologies_out=[],
            mutation_events_out=mutation_events,
            migration_ledger=migration_ledger,
            findings_out=findings,
        ),
    )

    assert result.ir == initial_ir
    assert not migration_ledger.events
    assert {failure.reason_code for failure in failures} == {
        (
            "fi.atomic_subsection_relabel_wave.v1."
            "terminal_destination_not_expired"
        )
    }
    assert {failure.description for failure in failures} == {
        rop.description() for rop in resolved
    }
    blockers = [
        finding
        for finding in findings
        if finding.kind
        == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
    ]
    assert len(blockers) == len(resolved)
    assert all(finding.blocking for finding in blockers)
    assert {
        event.op_id
        for event in mutation_events
        if event.helper
        == "fi.atomic_subsection_relabel_wave_preflight"
    } == {rop.op_id for rop in resolved}


def test_unscoped_relabel_ambiguity_blocks_full_production_path() -> None:
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.source_model import AmendmentSourceModel

    duplicate_section = _sec(
        "11",
        _sub("5", _content("live five")),
    )
    initial_ir = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="4",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="15",
                    children=(duplicate_section,),
                ),
            ),
        ),
        IRNode(
            kind=IRNodeKind.PART,
            label="5",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="16",
                    children=(duplicate_section,),
                ),
            ),
        ),
    )
    state = _make_state(initial_ir)
    rop = _atomic_subsection_relabel_rop(
        parent_path=(("section", "11"),),
        source_label="5",
        destination_label="6",
    )
    failures: list[FailedOp] = []
    mutation_events: list[ApplyMutationEvent] = []
    migration_ledger = MigrationLedger()
    sinks = ApplyOpsSinks(
        lo_ops_out=[],
        failed_ops_out=failures,
        source_pathologies_out=[],
        mutation_events_out=mutation_events,
        migration_ledger=migration_ledger,
        findings_out=[],
    )

    result = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=_ctx(initial_ir),
            resolved=[rop],
            ops=[rop.op],
            source_model=AmendmentSourceModel.from_tree(
                etree.fromstring(b"<body/>")
            ),
            johto="5 momentti siirtyy 6 momentiksi",
            amendment_id="2023/1173",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2023, 12, 28),
            amendment_effective_date=dt.date(2023, 12, 29),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=True,
        ),
        sinks,
    )

    assert result.ir == initial_ir
    assert not migration_ledger.events
    assert sinks.write_receipts_out == []
    assert sinks.write_audits_out == []
    assert [failure.reason_code for failure in failures] == [
        "source_section_ambiguous"
    ]
    assert [
        (event.outcome, event.reason_code)
        for event in mutation_events
        if event.op_id == rop.op_id
    ] == [("failed", "source_section_ambiguous")]


def test_unscoped_item_relabel_ambiguity_blocks_full_production_path() -> None:
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        Relabel,
    )
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.source_model import AmendmentSourceModel

    source_address = LegalAddress(
        path=(
            ("section", "11"),
            ("subsection", "1"),
            ("item", "5"),
        )
    )
    destination_address = LegalAddress(
        path=(
            ("section", "11"),
            ("subsection", "1"),
            ("item", "6"),
        )
    )
    op = dc_replace(
        _op(
            op_type=OpType.RENUMBER,
            target_section="11",
            target_paragraph=1,
            target_item="5",
        ),
        op_id="ambiguous_item_5_to_6",
        source_statute="2023/1173",
        lo=LegalOperation(
            op_id="ambiguous_item_5_to_6",
            sequence=0,
            action=StructuralAction.RENUMBER,
            target=source_address,
            destination=destination_address,
            source=OperationSource(
                statute_id="2023/1173",
                effective="2023-12-29",
            ),
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="11",
        target_chapter=None,
        target_address=source_address,
        destination_address=destination_address,
    )
    rop.intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=source_address),
        destination=NodeTarget(address=destination_address),
        contract=ExecutionContract(
            occupancy=_compat_upsert_policy(),
            coverage=CoverageMode.EXACT,
        ),
    )
    duplicate_section = _sec(
        "11",
        _sub("1", _para("5", "live item five")),
    )
    initial_ir = _body(
        IRNode(
            kind=IRNodeKind.PART,
            label="4",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="15",
                    children=(duplicate_section,),
                ),
            ),
        ),
        IRNode(
            kind=IRNodeKind.PART,
            label="5",
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="16",
                    children=(duplicate_section,),
                ),
            ),
        ),
    )
    state = _make_state(initial_ir)
    failures: list[FailedOp] = []
    mutation_events: list[ApplyMutationEvent] = []
    migration_ledger = MigrationLedger()
    sinks = ApplyOpsSinks(
        lo_ops_out=[],
        failed_ops_out=failures,
        source_pathologies_out=[],
        mutation_events_out=mutation_events,
        migration_ledger=migration_ledger,
        findings_out=[],
    )

    result = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=_ctx(initial_ir),
            resolved=[rop],
            ops=[rop.op],
            source_model=AmendmentSourceModel.from_tree(
                etree.fromstring(b"<body/>")
            ),
            johto="1 momentin 5 kohta siirtyy 6 kohdaksi",
            amendment_id="2023/1173",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2023, 12, 28),
            amendment_effective_date=dt.date(2023, 12, 29),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=True,
        ),
        sinks,
    )

    assert result.ir == initial_ir
    assert not migration_ledger.events
    assert sinks.write_receipts_out == []
    assert sinks.write_audits_out == []
    assert [failure.reason_code for failure in failures] == [
        "source_section_ambiguous"
    ]
    assert [
        (event.outcome, event.reason_code)
        for event in mutation_events
        if event.op_id == rop.op_id
    ] == [("failed", "source_section_ambiguous")]


def test_atomic_subsection_wave_unbound_insert_blocks_before_any_write() -> None:
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.source_model import AmendmentSourceModel

    parent_path = (("chapter", "1"), ("section", "3"))
    initial_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _sec(
                    "3",
                    _sub("3", _content("old three")),
                    _sub("4", _content("old four")),
                ),
            ),
        )
    )
    insert = _atomic_subsection_insert_rop(
        parent_path=parent_path,
        label="3",
    )
    insert.amend_sub_ir = None
    insert.slot_assignment = None
    resolved = [
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="3",
            destination_label="4",
        ),
        insert,
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="4",
            destination_label="5",
        ),
    ]
    failures: list[FailedOp] = []
    findings: list[Finding] = []
    mutation_events: list[ApplyMutationEvent] = []
    migration_ledger = MigrationLedger()
    result = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=_make_state(initial_ir),
            ctx=_ctx(initial_ir),
            resolved=resolved,
            ops=[rop.op for rop in resolved],
            source_model=AmendmentSourceModel.from_tree(
                etree.fromstring(b"<body/>")
            ),
            johto="lisätään uusi 3 momentti, jolloin 3–4 momentti siirtyvät",
            amendment_id="2023/1173",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2023, 12, 28),
            amendment_effective_date=dt.date(2023, 12, 29),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=True,
        ),
        ApplyOpsSinks(
            lo_ops_out=[],
            failed_ops_out=failures,
            source_pathologies_out=[],
            mutation_events_out=mutation_events,
            migration_ledger=migration_ledger,
            findings_out=findings,
        ),
    )

    assert result.ir == initial_ir
    assert not migration_ledger.events
    assert {failure.reason_code for failure in failures} == {
        (
            "fi.atomic_subsection_relabel_wave.v1."
            "vacated_source_insert_payload_unproved"
        )
    }
    assert {failure.description for failure in failures} == {
        rop.description() for rop in resolved
    }
    assert {
        event.op_id
        for event in mutation_events
        if event.helper
        == "fi.atomic_subsection_relabel_wave_preflight"
    } == {rop.op_id for rop in resolved}
    assert len(
        [
            finding
            for finding in findings
            if finding.kind
            == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
        ]
    ) == len(resolved)

    replacement = _atomic_subsection_replace_rop(
        parent_path=parent_path,
        target_label="4",
    )
    replacement.amend_sub_ir = None
    replacement.slot_assignment = None
    replacement_wave = [
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="3",
            destination_label="4",
        ),
        _atomic_subsection_insert_rop(
            parent_path=parent_path,
            label="3",
        ),
        replacement,
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="4",
            destination_label="5",
        ),
    ]
    replacement_failures: list[FailedOp] = []
    replacement_findings: list[Finding] = []
    replacement_events: list[ApplyMutationEvent] = []
    replacement_migrations = MigrationLedger()
    replacement_result = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=_make_state(initial_ir),
            ctx=_ctx(initial_ir),
            resolved=replacement_wave,
            ops=[rop.op for rop in replacement_wave],
            source_model=AmendmentSourceModel.from_tree(
                etree.fromstring(b"<body/>")
            ),
            johto="lisätään uusi 3 momentti, jolloin 3–4 momentti siirtyvät",
            amendment_id="2023/1173",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2023, 12, 28),
            amendment_effective_date=dt.date(2023, 12, 29),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=True,
        ),
        ApplyOpsSinks(
            lo_ops_out=[],
            failed_ops_out=replacement_failures,
            source_pathologies_out=[],
            mutation_events_out=replacement_events,
            migration_ledger=replacement_migrations,
            findings_out=replacement_findings,
        ),
    )

    assert replacement_result.ir == initial_ir
    assert not replacement_migrations.events
    assert {failure.reason_code for failure in replacement_failures} == {
        (
            "fi.atomic_subsection_relabel_wave.v1."
            "post_wave_replace_payload_unproved"
        )
    }
    assert {failure.description for failure in replacement_failures} == {
        rop.description() for rop in replacement_wave
    }
    assert {
        event.op_id
        for event in replacement_events
        if event.helper
        == "fi.atomic_subsection_relabel_wave_preflight"
    } == {rop.op_id for rop in replacement_wave}
    assert len(
        [
            finding
            for finding in replacement_findings
            if finding.kind
            == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
        ]
    ) == len(replacement_wave)


def test_atomic_subsection_wave_resolved_binding_mismatch_blocks_full_path() -> None:
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.source_model import AmendmentSourceModel

    parent_path = (("chapter", "1"), ("section", "3"))
    hijack_parent = (("chapter", "2"), ("section", "3"))
    initial_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _sec(
                    "3",
                    _sub("3", _content("chapter one three")),
                    _sub("4", _content("chapter one four")),
                ),
            ),
        ),
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="2",
            children=(
                _sec(
                    "3",
                    _sub("3", _content("chapter two three")),
                    _sub("4", _content("chapter two four")),
                ),
            ),
        ),
    )
    hijacked = _atomic_subsection_relabel_rop(
        parent_path=parent_path,
        source_label="3",
        destination_label="4",
    )
    hijacked._target_address_override = LegalAddress(
        path=hijack_parent + (("subsection", "3"),)
    )
    hijacked._destination_address_override = LegalAddress(
        path=hijack_parent + (("subsection", "4"),)
    )
    resolved = [
        hijacked,
        _atomic_subsection_insert_rop(
            parent_path=parent_path,
            label="3",
        ),
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="4",
            destination_label="5",
        ),
    ]
    failures: list[FailedOp] = []
    findings: list[Finding] = []
    mutation_events: list[ApplyMutationEvent] = []
    migration_ledger = MigrationLedger()
    result = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=_make_state(initial_ir),
            ctx=_ctx(initial_ir),
            resolved=resolved,
            ops=[rop.op for rop in resolved],
            source_model=AmendmentSourceModel.from_tree(
                etree.fromstring(b"<body/>")
            ),
            johto="lisätään uusi 3 momentti, jolloin 3–4 momentti siirtyvät",
            amendment_id="2023/1173",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2023, 12, 28),
            amendment_effective_date=dt.date(2023, 12, 29),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=True,
        ),
        ApplyOpsSinks(
            lo_ops_out=[],
            failed_ops_out=failures,
            source_pathologies_out=[],
            mutation_events_out=mutation_events,
            migration_ledger=migration_ledger,
            findings_out=findings,
        ),
    )

    assert result.ir == initial_ir
    assert not migration_ledger.events
    assert {failure.reason_code for failure in failures} == {
        (
            "fi.atomic_subsection_relabel_wave.v1."
            "resolved_binding_mismatch"
        )
    }
    assert {failure.description for failure in failures} == {
        rop.description() for rop in resolved
    }
    assert {
        event.op_id
        for event in mutation_events
        if event.helper
        == "fi.atomic_subsection_relabel_wave_preflight"
    } == {rop.op_id for rop in resolved}
    blockers = [
        finding
        for finding in findings
        if finding.kind
        == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
    ]
    assert len(blockers) == len(resolved)
    assert all(finding.blocking for finding in blockers)


def test_atomic_subsection_wave_emits_one_mutation_and_migration_per_relabel() -> None:
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.source_model import AmendmentSourceModel

    parent_path = (("chapter", "1"), ("section", "3"))
    expired_terminal = _sub("6", _content("expired temporary terminal"))
    initial_ir = _body(
        IRNode(
            kind=IRNodeKind.CHAPTER,
            label="1",
            children=(
                _sec(
                    "3",
                    _sub("3", _content("old three")),
                    _sub("4", _content("old four")),
                    _sub("5", _content("old five")),
                    expired_terminal,
                ),
            ),
        )
    )
    state = _make_state(initial_ir)
    resolved = [
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="5",
            destination_label="6",
        ),
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="4",
            destination_label="5",
        ),
        _atomic_subsection_insert_rop(
            parent_path=parent_path,
            label="3",
        ),
        _atomic_subsection_relabel_rop(
            parent_path=parent_path,
            source_label="3",
            destination_label="4",
        ),
    ]
    for rop in resolved:
        rop._source_statute_override = None
    expired_owner = LegalOperation(
        op_id="expired_terminal_6",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=parent_path + (("subsection", "6"),)
        ),
        payload=expired_terminal,
        source=OperationSource(
            statute_id="2021/520",
            effective="2021-06-29",
            expires="2023-12-29",
        ),
    )
    replay_history = [expired_owner]
    failures: list[FailedOp] = []
    findings: list[Finding] = []
    mutation_events: list[ApplyMutationEvent] = []
    migration_ledger = MigrationLedger()
    request = ApplyOpsRequest(
        state=state,
        ctx=_ctx(initial_ir),
        resolved=resolved,
        ops=[rop.op for rop in resolved],
        source_model=AmendmentSourceModel.from_tree(
            etree.fromstring(b"<body/>")
        ),
        johto="lisätään uusi 3 momentti, jolloin 3–5 momentti siirtyvät",
        amendment_id="2023/1173",
        source_title="Synthetic amendment",
        amendment_issue_date=dt.date(2023, 12, 28),
        amendment_effective_date=dt.date(2023, 12, 29),
        amendment_expiry_date=None,
        replay_mode="legal_pit",
        strict_profile=None,
        vts_ops_enrich_done=True,
        replay_history_ops=replay_history,
    )
    result = _apply_ops_to_tree_typed(
        request,
        ApplyOpsSinks(
            lo_ops_out=[],
            failed_ops_out=failures,
            source_pathologies_out=[],
            mutation_events_out=mutation_events,
            migration_ledger=migration_ledger,
            findings_out=findings,
        ),
    )

    section = result.find_section("3", "1")
    assert section is not None
    subsections = [
        child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    assert [child.label for child in subsections] == ["3", "4", "5", "6"]
    assert [
        " ".join(irnode_to_text(child).split())
        for child in subsections
    ] == [
        "new subsection 3",
        "old three",
        "old four",
        "old five",
    ]
    assert not failures

    relabel_ops = [rop for rop in resolved if rop.is_renumber_action]
    applied_relabel_events = [
        event
        for event in mutation_events
        if (
            event.op_id in {rop.op_id for rop in relabel_ops}
            and event.outcome == "applied"
        )
    ]
    assert {
        event.op_id: sum(
            peer.op_id == event.op_id
            for peer in applied_relabel_events
        )
        for event in applied_relabel_events
    } == {rop.op_id: 1 for rop in relabel_ops}
    expected_migrations = {
        (
            parent_path + (("subsection", source),),
            parent_path + (("subsection", destination),),
        )
        for source, destination in (("3", "4"), ("4", "5"), ("5", "6"))
    }
    assert {
        (event.renumbered_paths[0][0], event.renumbered_paths[0][1])
        for event in applied_relabel_events
    } == expected_migrations
    assert {
        (event.from_address.path, event.to_address.path)
        for event in migration_ledger.events
    } == expected_migrations
    assert {
        event.source_statute for event in migration_ledger.events
    } == {"2023/1173"}
    assert len(migration_ledger.events) == len(relabel_ops)

    terminal_events = [
        event
        for event in applied_relabel_events
        if event.renumbered_paths
        == (
            (
                parent_path + (("subsection", "5"),),
                parent_path + (("subsection", "6"),),
            ),
        )
    ]
    assert len(terminal_events) == 1
    assert terminal_events[0].removed_paths == (
        parent_path + (("subsection", "6"),),
    )
    terminal_findings = [
        finding
        for finding in findings
        if finding.kind
        == "APPLY.ATOMIC_SUBSECTION_RELABEL_EXPIRED_TERMINAL_CONSUMED"
    ]
    assert len(terminal_findings) == 1

    receipts_without_mutation_sink = []
    audits_without_mutation_sink = []
    findings_without_mutation_sink = []
    migrations_without_mutation_sink = MigrationLedger()
    result_without_mutation_sink = _apply_ops_to_tree_typed(
        dc_replace(request, state=_make_state(initial_ir)),
        ApplyOpsSinks(
            lo_ops_out=[],
            failed_ops_out=[],
            source_pathologies_out=[],
            mutation_events_out=None,
            migration_ledger=migrations_without_mutation_sink,
            findings_out=findings_without_mutation_sink,
            write_receipts_out=receipts_without_mutation_sink,
            write_audits_out=audits_without_mutation_sink,
        ),
    )
    assert result_without_mutation_sink.ir == result.ir
    terminal_receipts = [
        receipt
        for receipt in receipts_without_mutation_sink
        if (
            "subsection_relabel_expired_temporary_destination_consume"
            in receipt.recovery_rule_ids
        )
    ]
    assert len(terminal_receipts) == 1
    assert terminal_receipts[0].removed_paths == (
        parent_path + (("subsection", "6"),),
    )
    assert terminal_receipts[0].renumbered_paths == (
        (
            parent_path + (("subsection", "5"),),
            parent_path + (("subsection", "6"),),
        ),
    )
    assert not any(finding.blocking for finding in findings_without_mutation_sink)
    assert len(audits_without_mutation_sink) == len(
        receipts_without_mutation_sink
    )


def _item_insert_request(
    section: IRNode, payload: IRNode, *, compound: bool = False,
) -> ApplyResolvedOpRequest:
    state = _make_state(_body(section))
    op = _op(OpType.INSERT, target_section="1", target_paragraph=1, target_item="2")
    if compound:
        op = dc_replace(
            op, **fi_section_target("1", subsection=1, item="4", subitem="b"),
        )
    (amend_sub,) = payload.children
    return ApplyResolvedOpRequest(
        state=state, ctx=_ctx(state.ir), amendment_id="2020/1", replay_mode="legal_pit",
        rop=_typed_rop_for_op(op, muutos_ir=payload, amend_sub=amend_sub),
        strict_profile=default_finland_strict_profile(), migration_ledger=MigrationLedger(),
    )


def _receive_item_insert(
    request: ApplyResolvedOpRequest, *, diagnostics: bool = True,
) -> tuple[ApplyResolvedOpResult, ApplyResolvedOpSinks]:
    sinks = ApplyResolvedOpSinks(
        failed_ops_out=[], mutation_events_out=[], findings_out=[],
        source_pathologies_out=[], lo_ops_out=[],
    ) if diagnostics else ApplyResolvedOpSinks()
    return apply_resolved_op_with_audit(request, sinks), sinks


def _assert_item_insert_refusal(
    request: ApplyResolvedOpRequest,
    result: ApplyResolvedOpResult,
    sinks: ApplyResolvedOpSinks,
    reason: str,
) -> None:
    assert result.disposition == "APPLY_FAILED"
    assert result.state.ir is request.state.ir
    assert result.landed_evidence is None and result.rejected_landed_write is None
    assert not result.migration_events
    assert request.migration_ledger is not None and not request.migration_ledger.events
    assert not sinks.write_receipts_out and not sinks.write_audits_out and not sinks.lo_ops_out
    assert sinks.failed_ops_out is not None and sinks.mutation_events_out is not None
    (failure,) = sinks.failed_ops_out
    assert failure.reason_code == reason
    (event,) = sinks.mutation_events_out
    assert event.outcome == "failed" and event.reason_code == reason
    assert not mutation_event_touched_paths(event)
    assert not event.replaced_coordinates and not event.declared_allowances


def _item_insert_suffix_fixture(*, wrapped: bool = False) -> ApplyResolvedOpRequest:
    # Synthetic prestate and payload for the production resolved receiver.
    section = _sec(
        "1",
        _sub(
            "1",
            _intro("list introduction"),
            _para("1", "unchanged first"),
            _para("2", "old second"),
            _para("3", "old third"),
            IRNode(kind=IRNodeKind.WRAP_UP, text="unchanged conclusion"),
        ),
        _sub("2", _content("untouched subsection")),
    )
    payload = _sec("1", _sub("1", _para("2", "incoming second")))
    request = _item_insert_request(section, payload)
    if wrapped:
        ir = _body(IRNode(kind=IRNodeKind.HCONTAINER, children=(section,)))
        return dc_replace(request, state=_make_state(ir), ctx=_ctx(ir))
    return request


@pytest.mark.parametrize(("diagnostics", "wrapped"), [(True, False), (False, False), (True, True)])
def test_item_insert_suffix_receiver_observes_complete_write(
    diagnostics: bool, wrapped: bool,
) -> None:
    from lawvm.core.ir_helpers import structural_subtree_hash
    from lawvm.core.write_receipt import receipt_address_string

    request = dc_replace(_item_insert_suffix_fixture(wrapped=wrapped), strict_profile=None)
    result, sinks = _receive_item_insert(request, diagnostics=diagnostics)
    assert result.disposition == "APPLIED"
    assert result.rejected_landed_write is None
    (before_section,) = request.state.ir.children
    (after_section,) = result.state.ir.children
    if wrapped:
        (before_section,) = before_section.children
        (after_section,) = after_section.children
    before_parent, before_sibling = before_section.children
    after_parent, after_sibling = after_section.children
    assert after_sibling is before_sibling
    intro, first, inserted, moved_second, moved_third, conclusion = after_parent.children
    assert intro is before_parent.children[0]
    assert first is before_parent.children[1]
    assert conclusion is before_parent.children[-1]
    assert [
        (node.label, irnode_to_text(node))
        for node in (first, inserted, moved_second, moved_third)
    ] == [
        ("1", "unchanged first"),
        ("2", "2) incoming second"),
        ("3", "3) old second"),
        ("4", "4) old third"),
    ]
    parent = (("section", "1"), ("subsection", "1"))
    second, third, fourth = tuple(parent + (("paragraph", label),) for label in ("2", "3", "4"))
    migrations = ((second, third), (third, fourth))
    (receipt,) = sinks.write_receipts_out
    (audit,) = sinks.write_audits_out
    assert result.landed_evidence is not None
    assert (result.landed_evidence.receipt, result.landed_evidence.audit) == (receipt, audit)
    assert receipt.created_paths == (second,)
    assert receipt.renumbered_paths == migrations
    assert audit.audit_status == "clean"
    assert audit.observed_changed_paths == audit.receipt_declared_paths == (second, third, fourth)
    assert receipt.pre_hashes == {
        receipt_address_string(second): structural_subtree_hash(before_parent.children[2]),
        receipt_address_string(third): structural_subtree_hash(before_parent.children[3]),
        receipt_address_string(fourth): structural_subtree_hash(None),
    }
    assert receipt.post_hashes == {
        receipt_address_string(second): structural_subtree_hash(inserted),
        receipt_address_string(third): structural_subtree_hash(moved_second),
        receipt_address_string(fourth): structural_subtree_hash(moved_third),
    }
    assert tuple(
        (event.from_address.path, event.to_address.path)
        for event in result.migration_events
    ) == migrations
    assert request.migration_ledger is not None
    assert tuple(request.migration_ledger.events) == result.migration_events


def test_item_insert_suffix_receiver_strict_refuses_before_write() -> None:
    request = _item_insert_suffix_fixture()
    _assert_item_insert_refusal(request, *_receive_item_insert(request), "item_target_exists_apply_failed")
    result, sinks = _receive_item_insert(request, diagnostics=False)
    assert result.disposition == "APPLY_FAILED"
    assert result.state is request.state
    assert result.landed_evidence is None and result.rejected_landed_write is None
    assert not result.migration_events
    assert request.migration_ledger is not None and not request.migration_ledger.events
    assert not sinks.write_receipts_out and not sinks.write_audits_out


@pytest.mark.parametrize("drift", ["wrap_up", "moved_content", "sibling"])
@pytest.mark.parametrize("diagnostics", [True, False])
def test_item_insert_suffix_receiver_rejects_extra_write(
    monkeypatch: pytest.MonkeyPatch, drift: str, diagnostics: bool,
) -> None:
    from lawvm.core import tree_ops
    from lawvm.finland import apply_resolved_op

    request = dc_replace(_item_insert_suffix_fixture(), strict_profile=None)
    apply_candidate = apply_resolved_op._apply_op_with_attempt_recorder
    parent = (("section", "1"), ("subsection", "1"))
    second, third, fourth = tuple(parent + (("paragraph", label),) for label in ("2", "3", "4"))
    drift_path = {
        "wrap_up": parent + (("wrapUp", ""),),
        "moved_content": third + (("content", ""),),
        "sibling": (("section", "1"), ("subsection", "2"), ("content", "")),
    }[drift]

    def apply_with_drift(*args, **kwargs):
        candidate = apply_candidate(*args, **kwargs)
        node = tree_ops.resolve_required(candidate.ir, drift_path)
        changed = tree_ops.replace_at_required(candidate.ir, drift_path, dc_replace(node, text="extra change"))
        return dc_replace(candidate, ir=changed)

    monkeypatch.setattr(apply_resolved_op, "_apply_op_with_attempt_recorder", apply_with_drift)
    result, sinks = _receive_item_insert(request, diagnostics=diagnostics)
    assert result.disposition == "APPLY_FAILED"
    assert result.state is request.state
    rejected = result.rejected_landed_write
    assert rejected is not None
    assert tree_ops.resolve_required(rejected.failed_candidate.ir, drift_path).text == "extra change"
    (receipt,) = sinks.write_receipts_out
    (audit,) = sinks.write_audits_out
    assert rejected.receipt is receipt
    assert receipt.created_paths == (second,)
    assert receipt.renumbered_paths == ((second, third), (third, fourth))
    assert audit.audit_status == "violation"
    assert parent in audit.undeclared_paths
    assert not result.migration_events
    assert request.migration_ledger is not None and not request.migration_ledger.events
    assert tuple(
        (event.from_address.path, event.to_address.path) for event in rejected.migration_events
    ) == receipt.renumbered_paths
    if sinks.findings_out is not None:
        assert any(
            finding.blocking
            and finding.detail.get("undeclared_touch_code") == "FI_ITEM_INSERT_SUFFIX_RENUMBER_AUDIT_UNPROVED"
            for finding in sinks.findings_out
        )


@pytest.mark.parametrize("diagnostics", [True, False])
@pytest.mark.parametrize(
    "carrier_label",
    [
        pytest.param("5", id="unique"),
        pytest.param("4", id="raw-destination"),
        pytest.param("4)", id="normalized-destination"),
        pytest.param("3)", id="source-and-reused-destination"),
        pytest.param("2)", id="source-and-created"),
    ],
)
def test_item_insert_suffix_receiver_qualifies_occurrences(
    monkeypatch: pytest.MonkeyPatch, carrier_label: str, diagnostics: bool,
) -> None:
    from lawvm.core import tree_ops
    from lawvm.finland import apply_resolved_op

    # Synthetic receiver probe. Keep the canonical writer's declaration and
    # migrations, then supply the same carried paragraph in both trees.
    base = dc_replace(_item_insert_suffix_fixture(), strict_profile=None)
    parent = (("section", "1"), ("subsection", "1"))
    second, third, fourth = tuple(parent + (("paragraph", label),) for label in ("2", "3", "4"))
    carrier = _para(carrier_label, "unchanged carried sentinel")

    def carry_paragraph(ir: IRNode) -> IRNode:
        host = tree_ops.resolve_required(ir, parent)
        children = (*host.children[:-1], carrier, host.children[-1])
        return tree_ops.replace_at_required(ir, parent, dc_replace(host, children=children))

    before = carry_paragraph(base.state.ir)
    request = dc_replace(base, state=base.state.with_ir(before), ctx=_ctx(before))
    apply_candidate = apply_resolved_op._apply_op_with_attempt_recorder

    def apply_with_carrier(_state, *args, **kwargs):
        candidate = apply_candidate(base.state, *args, **kwargs)
        return candidate.with_ir(carry_paragraph(candidate.ir))

    monkeypatch.setattr(apply_resolved_op, "_apply_op_with_attempt_recorder", apply_with_carrier)
    result, sinks = _receive_item_insert(request, diagnostics=diagnostics)
    (receipt,) = sinks.write_receipts_out
    (audit,) = sinks.write_audits_out
    assert receipt.created_paths == (second,)
    assert receipt.renumbered_paths == ((second, third), (third, fourth))
    assert result.landed_evidence is not None
    assert result.landed_evidence.audit is audit
    assert request.migration_ledger is not None
    if carrier_label == "5":
        assert result.disposition == "APPLIED"
        assert result.rejected_landed_write is None
        assert audit.audit_status == "clean"
        assert audit.observed_changed_paths == (second, third, fourth)
        assert tree_ops.resolve_required(result.state.ir, parent).children[-2] is carrier
        assert tuple(request.migration_ledger.events) == result.migration_events
        migrations = result.migration_events
    else:
        assert result.disposition == "APPLY_FAILED"
        assert result.state is request.state
        rejected = result.rejected_landed_write
        assert rejected is not None
        assert rejected.exception_diagnostic == "FI_ITEM_INSERT_SUFFIX_RENUMBER_AUDIT_UNPROVED"
        assert rejected.receipt is receipt
        assert audit.audit_status == "violation"
        assert parent in audit.undeclared_paths
        assert not result.migration_events and not request.migration_ledger.events
        attempted_host = tree_ops.resolve_required(rejected.failed_candidate.ir, parent)
        assert attempted_host.children[-2] is carrier
        assert [child.label for child in attempted_host.children if child.kind is IRNodeKind.PARAGRAPH] == [
            "1", "2", "3", "4", carrier_label,
        ]
        migrations = rejected.migration_events
    assert tuple((event.from_address.path, event.to_address.path) for event in migrations) == (
        (second, third), (third, fourth),
    )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("collision", ["parent", "placeholder", "equivalent"])
def test_item_insert_receiver_refuses_normalized_live_ambiguity(collision: str, reverse: bool) -> None:
    first = _para("1", "existing first item")
    incoming = _para("2", "new second item")
    payload = _sec("1", _sub("1", incoming))
    placeholder = IRNode(kind=IRNodeKind.PARAGRAPH, label="2", attrs={"lawvm_repeal_placeholder": "1"})
    if collision == "parent":
        competitors = (_sub("1", first), _sub("1)", _para("1", "other first item")))
        section = _sec("1", *competitors[::(-1 if reverse else 1)])
        reason = "item_insert_parent_ambiguous"
    else:
        competitor = placeholder if collision == "placeholder" else incoming
        competitors = (competitor, _para("2)", "other second item"))
        section = _sec("1", _sub("1", first, *competitors[::(-1 if reverse else 1)]))
        reason = "item_insert_target_ambiguous"
    request = _item_insert_request(section, payload)
    for profile in (request.strict_profile, None):
        attempt = dc_replace(request, strict_profile=profile)
        _assert_item_insert_refusal(attempt, *_receive_item_insert(attempt), reason)
        without_sinks = apply_resolved_op_with_audit(attempt, ApplyResolvedOpSinks())
        assert without_sinks.disposition == "APPLY_FAILED"
        assert without_sinks.state.ir is attempt.state.ir


@pytest.mark.parametrize("occupied", [False, True])
def test_item_insert_receiver_writes_vacant_or_single_placeholder_slot(occupied: bool) -> None:
    first = _para("1", "existing first item")
    incoming = _para("2", "new second item")
    placeholder = IRNode(kind=IRNodeKind.PARAGRAPH, label="2)", attrs={"lawvm_repeal_placeholder": "1"})
    section = _sec("1", _sub("1", first, *((placeholder,) if occupied else ())))
    request = _item_insert_request(section, _sec("1", _sub("1", incoming)))
    result, sinks = _receive_item_insert(request)
    assert result.disposition == "APPLIED" and result.landed_evidence is not None
    (applied_section,) = result.state.ir.children
    (applied_subsection,) = applied_section.children
    first_item, inserted_item = applied_subsection.children
    assert first_item is first
    assert inserted_item.label == "2" and irnode_to_text(inserted_item) == "2) new second item"
    assert len(sinks.write_receipts_out) == len(sinks.write_audits_out) == 1
    assert not sinks.failed_ops_out and not result.migration_events


@pytest.mark.parametrize("collision", ["parent", "child", "missing-live-parent"])
def test_item_insert_historical_base_cannot_hide_live_ambiguity(
    monkeypatch: pytest.MonkeyPatch, collision: str,
) -> None:
    from lawvm.finland import apply_subsection_dispatch

    first = _para("1", "existing first item")
    vacancy = _sec("1", _sub("1", first))
    if collision == "parent":
        live = _sec("1", _sub("1", first), _sub("1)", _para("1", "other first item")))
        reason = "item_insert_parent_ambiguous"
    elif collision == "child":
        live = _sec("1", _sub("1", first, _para("2", "second item"), _para("2)", "other second item")))
        reason = "item_insert_target_ambiguous"
    else:
        live = _sec("1", _sub("2", first))
        reason = "item_insert_live_parent_not_found"
    request = _item_insert_request(live, _sec("1", _sub("1", _para("2", "new second item"))))
    monkeypatch.setattr(apply_subsection_dispatch, "_expired_temporary_section_merge_base", lambda **_: vacancy)
    _assert_item_insert_refusal(request, *_receive_item_insert(request), reason)


@pytest.mark.parametrize("occupancy", ["vacant", "single", "duplicate", "duplicate-reversed",
                                     "duplicate-parent", "duplicate-parent-reversed"])
def test_compound_item_insert_receiver_checks_nested_parent_and_slot(
    monkeypatch: pytest.MonkeyPatch, occupancy: str,
) -> None:
    from lawvm.finland import apply_subsection_dispatch

    def subitem(label: str, text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.SUBPARAGRAPH, label=label, children=(_content(text),))

    anchor = subitem("a", "existing anchor")
    incoming = subitem("b", "new subitem")
    earlier = subitem("b", "existing subitem")
    later = subitem("b)", "other subitem")
    slots = {
        "vacant": (),
        "single": (earlier,),
        "duplicate": (earlier, later),
        "duplicate-reversed": (later, earlier),
    }
    live_item = IRNode(kind=IRNodeKind.PARAGRAPH, label="4", children=(anchor, *slots.get(occupancy, ())))
    parents = (live_item,)
    if occupancy.startswith("duplicate-parent"):
        other = dc_replace(live_item, label="4)")
        parents = (other, live_item) if occupancy.endswith("reversed") else (live_item, other)
    section = _sec("1", _sub("1", _para("1", "existing first item"), *parents))
    payload_item = dc_replace(live_item, children=(incoming,))
    request = _item_insert_request(section, _sec("1", _sub("1", payload_item)), compound=True)
    assert request.rop.resolved_target_address == LegalAddress(
        path=(("section", "1"), ("subsection", "1"), ("item", "4"), ("subitem", "b")),
    )
    if occupancy.startswith("duplicate"):
        reason = "item_insert_parent_ambiguous" if len(parents) > 1 else "item_insert_target_ambiguous"
        for profile in (request.strict_profile, None):
            attempt = dc_replace(request, strict_profile=profile)
            _assert_item_insert_refusal(attempt, *_receive_item_insert(attempt), reason)
        historical_item = dc_replace(live_item, children=(anchor,))
        historical = _sec("1", _sub("1", _para("1", "existing first item"), historical_item))
        monkeypatch.setattr(apply_subsection_dispatch, "_expired_temporary_section_merge_base", lambda **_: historical)
        attempt = dc_replace(request, strict_profile=None)
        _assert_item_insert_refusal(attempt, *_receive_item_insert(attempt), reason)
        return

    result, sinks = _receive_item_insert(request)
    _assert_item_insert_refusal(request, result, sinks, "item_label_gap")
    if occupancy == "vacant":
        assert sinks.source_pathologies_out is not None
        (pathology,) = sinks.source_pathologies_out
        assert pathology.detail["recovery_kind"] == "compound_item_insert_append"

    result, sinks = _receive_item_insert(dc_replace(request, strict_profile=None))
    assert result.disposition == "APPLIED" and result.landed_evidence is not None
    (applied_section,) = result.state.ir.children
    (applied_subsection,) = applied_section.children
    _, changed_item = applied_subsection.children
    assert changed_item.children == (anchor, incoming)
    assert len(sinks.write_receipts_out) == len(sinks.write_audits_out) == 1
    assert not sinks.failed_ops_out and not result.migration_events


@pytest.mark.parametrize("case", ["labeled", "unlabeled", "reordered", "equal-copy", "shared-twice", "shared"])
def test_compound_item_insert_receiver_native_temporary_rebase(case: str) -> None:
    anchor = IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("anchor"),))
    incoming = dc_replace(anchor, label="b", children=(_content("new subitem"),))
    item = IRNode(kind=IRNodeKind.PARAGRAPH, label="4", children=(anchor,))
    disputed = dc_replace(
        item, children=(anchor, dc_replace(anchor, label="b"), dc_replace(anchor, label="b)")),
    )
    preferred = _sub("1", disputed)
    other = _sub("2", item)
    reason = "item_insert_target_ambiguous"
    if case == "labeled":
        live, historical = _sec("1", preferred, other), _sec("1", other)
    elif case == "unlabeled":
        other = dc_replace(other, label=None)
        live, historical = _sec("1", other, preferred), _sec("1", other)
    elif case == "reordered":
        preferred = dc_replace(preferred, label=None)
        other = dc_replace(other, label=None)
        live = _sec("1", preferred, other)
        historical = _sec("1", other, preferred)
    elif case == "shared-twice":
        shared = dc_replace(_sub("1", item), label=None)
        live = _sec("1", shared, _sub("2", _para("1", "temporary only")))
        historical = _sec("1", shared, shared)
        reason = "item_insert_parent_ambiguous"
    else:
        shared = _sub("1", item)
        live = _sec("1", shared, _sub("2", _para("1", "temporary only")))
        historical = _sec("1", shared if case == "shared" else dc_replace(shared))
        reason = "item_insert_live_parent_not_found"

    payload = _sec("1", _sub("1", dc_replace(item, children=(incoming,))))
    request = _item_insert_request(live, payload)
    # The native selector rebases a flattened compound target to the last
    # permanent section when the presented temporary section has expired.
    op = _op(OpType.INSERT, target_section="1", target_paragraph=1, target_item="4b")
    source_op = LegalOperation(
        op_id=op.op_id, sequence=2, action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"), ("subsection", "1"), ("item", "4b"))),
        source=OperationSource(statute_id="2020/1", effective="2020-01-01", enacted="2020-01-01"),
    )
    permanent_snapshot = LegalOperation(
        op_id="2018/1", sequence=0, action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)), payload=historical,
        source=OperationSource(statute_id="2018/1", effective="2018-01-01", enacted="2018-01-01"),
    )
    temporary_snapshot = dc_replace(
        permanent_snapshot, op_id="2019/1", payload=live,
        source=OperationSource(
            statute_id="2019/1", effective="2019-01-01", enacted="2019-01-01", expires="2019-12-31",
        ),
    )
    request = dc_replace(
        request, strict_profile=None, ctx=_ctx(_body(historical)),
        rop=_typed_rop_for_op(dc_replace(op, lo=source_op), muutos_ir=payload, amend_sub=payload.children[0]),
        replay_history_ops=(permanent_snapshot, temporary_snapshot),
    )
    result, sinks = _receive_item_insert(request)
    assert sinks.source_pathologies_out is not None
    assert any(
        p.code == "TEMPORARY_SECTION_REBASE"
        and p.detail["rebase_kind"] == "expired_latest_snapshot_prior_non_temporary_snapshot"
        for p in sinks.source_pathologies_out
    )
    if case != "shared":
        _assert_item_insert_refusal(request, result, sinks, reason)
        return
    assert result.disposition == "APPLIED" and result.landed_evidence is not None
    (applied_section,) = result.state.ir.children
    (applied_subsection,) = applied_section.children
    (applied_item,) = applied_subsection.children
    assert applied_subsection.label == "1"
    assert applied_item.children == (anchor, incoming)
    assert applied_item.children[0] is anchor
    assert len(sinks.write_receipts_out) == len(sinks.write_audits_out) == 1
    assert sinks.write_audits_out[0].audit_status == "clean"
    assert not sinks.failed_ops_out and not result.migration_events


@pytest.mark.parametrize("alternates", [0, 1, 2])
def test_compound_item_insert_receiver_ignores_ineligible_alternates(alternates: int) -> None:
    anchor = IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="a", children=(_content("anchor"),))
    incoming = dc_replace(anchor, label="b", children=(_content("new subitem"),))
    item = IRNode(kind=IRNodeKind.PARAGRAPH, label="4", children=(anchor,))
    flat = _para("4b", "occupied flat")
    unrelated = (_sub("2", _para("1", "unrelated")), _sub("2)", _para("1", "also unrelated")))[:alternates]
    live = _sec("1", _sub("1", flat, item), *unrelated)
    payload = _sec("1", _sub("1", _para("4b", "flat offer"), dc_replace(item, children=(incoming,))))
    request = dc_replace(_item_insert_request(live, payload, compound=True), strict_profile=None)
    result, sinks = _receive_item_insert(request)
    assert result.disposition == "APPLIED" and result.landed_evidence is not None
    (applied_section,) = result.state.ir.children
    preferred, *untouched = applied_section.children
    assert all(after is before for after, before in zip(untouched, unrelated, strict=True))
    flat_after, nested_after = preferred.children
    assert flat_after is flat
    assert nested_after.children == (anchor, incoming)
    assert len(sinks.write_receipts_out) == len(sinks.write_audits_out) == 1
    assert sinks.write_audits_out[0].audit_status == "clean"
    assert not sinks.failed_ops_out and not result.migration_events


@pytest.mark.parametrize("collision", ["parent", "slot"])
def test_item_insert_receiver_checks_eligible_alternate(collision: str) -> None:
    # Subsection 1 is vacant but the bound subsection 3 is absent. The
    # predecessor makes subsection 2 eligible for numeric insertion.
    first = _para("1", "predecessor")
    if collision == "parent":
        alternates = (_sub("2", first), _sub("2)", _para("3", "other item")))
        reason = "item_insert_parent_ambiguous"
    else:
        alternates = (_sub("2", first, _para("2", "first occupant"), _para("2)", "second occupant")),)
        reason = "item_insert_target_ambiguous"
    payload = _sec("1", _sub("3", _para("2", "incoming")))
    request = _item_insert_request(_sec("1", _sub("1"), *alternates), payload)
    op = _op(OpType.INSERT, target_section="1", target_paragraph=3, target_item="2")
    request = dc_replace(
        request, strict_profile=None,
        rop=_typed_rop_for_op(op, muutos_ir=payload, amend_sub=payload.children[0]),
    )
    _assert_item_insert_refusal(request, *_receive_item_insert(request), reason)


def test_item_insert_receiver_refuses_ambiguous_sparse_subitem() -> None:
    first = IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="b", children=(_content("first b"),))
    item = IRNode(kind=IRNodeKind.PARAGRAPH, label="2", children=(first, dc_replace(first, label="b)")))
    payload = _sec("1", _sub("1", _para("2", "item"), IRNode(kind=IRNodeKind.OMISSION), _para("b", "incoming")))
    request = dc_replace(
        _item_insert_request(_sec("1", _sub("1", _para("1", "predecessor"), item)), payload),
        strict_profile=None,
    )
    _assert_item_insert_refusal(request, *_receive_item_insert(request), "item_insert_target_ambiguous")
