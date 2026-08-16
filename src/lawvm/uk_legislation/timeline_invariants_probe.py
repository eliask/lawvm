"""§2.9 production-lane guard-liveness for the UK timeline-invariants probe (Tier B PR5).

Wired at commit `74d7c552`; pit_date-unavailable skip added at `d36a47f2`;
pit_date CLI threading fixed at `7deef9da`. Migrated to the shared
``lawvm.uk_legislation.probe_base`` harness per §2.6.

The TimelineInvariantViolation→CompileAdjudication conversion now uses
``detail_mapping_to_json_safe_dict`` + ``make_probe_observed_adjudication``
from the harness. The pit_date-unavailable and general-exception skip cases
both flow through ``make_probe_skip_adjudication`` with their custom
reason text in ``shortfall_probe_skip_reason``.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace as dc_replace
from typing import Iterator, List, Optional, Sequence

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.timeline import Timelines, compile_timelines
from lawvm.core.timeline_addresses import (
    _iter_nodes_with_address,
    legal_address_identity_token,
)
from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL
from lawvm.core.timeline_invariants import (
    TimelineInvariantViolation,
    check_all_timeline_invariants_typed,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.probe_base import (
    ProbeSpec,
    detail_mapping_to_json_safe_dict,
    make_probe_observed_adjudication,
    make_probe_skip_adjudication,
    probe_env_enabled,
)
from lawvm.uk_legislation.witness_builders import _uk_temporal_events_from_ops
from lawvm.uk_legislation.replay_state import (
    UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
)
from lawvm.uk_legislation.provenance_notes import (
    NOTE_TEXT_REWRITE_RULE,
    _table_column_insert_selector,
)
from lawvm.uk_legislation.replay_table_geometry import (
    strip_uk_identity_attrs_recursive,
    uk_table_column_insert_plans,
    uk_table_column_payload_cells,
    uk_table_selector_tables,
)
from lawvm.uk_legislation.table_selectors import UK_TABLE_COLUMN_INSERT_RULE_ID
from lawvm.uk_legislation.text_selectors import US
from lawvm.uk_legislation.normative_table_geometry import (
    UKTableGeometryIssue,
    UKTableIncarnationId,
    UKTableGeometryUnavailable,
    build_uk_fine_scale_table_geometry,
)
from lawvm.uk_legislation.normative_table_geometry_checker import (
    UKNormativeTableGeometryTransition,
    observe_uk_normative_table_transition,
)

UK_TIMELINE_INVARIANTS_KIND = "uk_replay_timeline_invariants_observed"
UK_TIMELINE_SNAPSHOT_COMPOSITION_KIND = (
    "uk_replay_timeline_same_effect_snapshot_composed"
)
UK_TIMELINE_SNAPSHOT_COMPOSITION_RULE_ID = (
    "uk_replay_timeline_same_effect_snapshot_composed"
)
UK_TIMELINE_CROSS_SOURCE_TEXT_PATCH_COMPOSITION_KIND = (
    "uk_replay_timeline_cross_source_text_patch_snapshot_composed"
)
UK_TIMELINE_CROSS_SOURCE_TEXT_PATCH_COMPOSITION_RULE_ID = (
    "uk_replay_timeline_cross_source_text_patch_snapshot_composed"
)
UK_TIMELINE_CROSS_SOURCE_INSERT_ACTION_FAMILY_RULE_ID = (
    "uk_replay_timeline_cross_source_insert_action_family_preserved"
)
UK_TIMELINE_PARENT_SNAPSHOT_LEAF_BINDING_KIND = (
    "uk_replay_timeline_parent_snapshot_leaf_bound"
)
UK_TIMELINE_PARENT_SNAPSHOT_LEAF_BINDING_RULE_ID = (
    "uk_replay_timeline_parent_snapshot_leaf_bound"
)
UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_KIND = (
    "uk_replay_timeline_anonymous_container_snapshot_bound"
)
UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_RULE_ID = (
    "uk_replay_timeline_anonymous_container_snapshot_bound"
)
UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_KIND = (
    "uk_replay_timeline_table_column_snapshot_bound"
)
UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_RULE_ID = (
    "uk_replay_timeline_table_column_snapshot_bound"
)
UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_KIND = (
    "uk_replay_timeline_normative_table_geometry_observed"
)
UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_RULE_ID = (
    "uk_replay_timeline_normative_table_geometry.v1"
)
UK_TIMELINE_COMPLETE_PARENT_SNAPSHOT_BINDING_KIND = (
    "uk_replay_timeline_complete_parent_snapshot_bound"
)
UK_TIMELINE_COMPLETE_PARENT_SNAPSHOT_BINDING_RULE_ID = (
    "uk_replay_timeline_complete_parent_snapshot_bound"
)
UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_KIND = (
    "uk_replay_timeline_definition_parent_snapshot_bound"
)
UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_RULE_ID = (
    "uk_replay_timeline_definition_parent_snapshot_bound"
)
UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_KIND = (
    "uk_replay_timeline_schedule_partition_text_patch_bound"
)
UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_RULE_ID = (
    "uk_replay_timeline_schedule_partition_text_patch_bound"
)
_UK_DEFINITION_PARENT_SNAPSHOT_RULE_TAGS = frozenset(
    {
        NOTE_TEXT_REWRITE_RULE + "uk_effect_definition_child_repeal_text_patch",
        NOTE_TEXT_REWRITE_RULE
        + "uk_effect_definition_child_tail_after_anchor_to_end_text_patch",
        NOTE_TEXT_REWRITE_RULE + "uk_effect_after_definition_text_insertion_patch",
    }
)
UK_TIMELINE_SCHEDULE_ROOT_ALIAS_KIND = (
    "uk_replay_timeline_schedule_root_label_alias"
)
UK_TIMELINE_SCHEDULE_ROOT_ALIAS_RULE_ID = (
    "uk_replay_timeline_schedule_root_label_alias"
)
UK_TIMELINE_SCHEDULE_ROOT_LEGACY_TARGET_BOUND_RULE_ID = (
    "uk_replay_timeline_schedule_root_legacy_target_bound"
)


@dataclass(frozen=True, slots=True)
class UKTimelineSnapshotComposition:
    """Witness for composing sequential physical snapshots of one effect.

    UK lowering can emit several typed fragments for one source effect (for
    example, a definition-child deletion plus its preceding connector).  Each
    fragment is replayed in order and the executor records the post-fragment
    physical snapshot.  Those snapshots are not competing legal versions: the
    last one is the state produced by the complete effect at that effective
    instant.  This carrier keeps that projection-only normalization explicit;
    it never changes the source operation stream or grants replay authority.
    """

    source_statute_id: str
    group_id: str
    effective: str
    operation_sequence: int
    physical_target: LegalAddress
    source_op_ids: tuple[str, ...]
    snapshot_op_ids: tuple[str, ...]
    retained_snapshot_op_id: str
    rule_id: str = UK_TIMELINE_SNAPSHOT_COMPOSITION_RULE_ID


@dataclass(frozen=True, slots=True)
class UKTimelineCrossSourceTextPatchComposition:
    """Witness for one exact cross-source text-patch succession.

    A later source may have the same effective date as an earlier source while
    applying a typed ``TEXT_PATCH`` to the earlier source's physical snapshot.
    This is not generic same-date precedence: the patch's literal selector must
    be present in the immediately preceding replay-owned snapshot payload, the
    replacement must be present in the later snapshot, and the source
    operation/sequence/physical target axes must all agree. The carrier
    documents the projection-only collapse; it never grants replay authority or
    changes the source operation stream.
    """

    effective: str
    physical_target: LegalAddress
    logical_target: LegalAddress
    prior_source_statute_id: str
    patch_source_statute_id: str
    prior_group_id: str
    patch_group_id: str
    prior_operation_sequence: int
    patch_operation_sequence: int
    prior_source_op_id: str
    patch_source_op_id: str
    prior_snapshot_op_id: str
    patch_snapshot_op_id: str
    match_text: str
    replacement: str | None
    retained_action: StructuralAction
    action_family_rule_id: str = ""
    rule_id: str = UK_TIMELINE_CROSS_SOURCE_TEXT_PATCH_COMPOSITION_RULE_ID


@dataclass(frozen=True, slots=True)
class UKTimelineParentSnapshotLeafBinding:
    """Witness for projecting one source payload leaf from a parent snapshot.

    UK copy-on-write replay can report the enclosing Part/Schedule snapshot
    even though the source operation names a newly inserted child.  This
    projection is admitted only when the source payload contains exactly one
    target leaf and the replay-owned parent snapshot contains exactly one
    matching typed leaf (by stable ``eId`` or structural IR equality).  The
    parent snapshot itself never becomes replay authority; the resulting
    operation is a timeline-only leaf projection.
    """

    effective: str
    logical_target: LegalAddress
    physical_target: LegalAddress
    source_statute_id: str
    group_id: str
    operation_sequence: int
    source_op_id: str
    snapshot_op_id: str
    leaf_eid: str
    rule_id: str = UK_TIMELINE_PARENT_SNAPSHOT_LEAF_BINDING_RULE_ID


@dataclass(frozen=True, slots=True)
class UKTimelineAnonymousContainerSnapshotBinding:
    """Witness for an exact anonymous payload carried by a named container.

    UK table rows and crossheadings are intentionally unlabelled IR nodes, so
    the canonical address walk cannot give them an independent timeline key.
    Copy-on-write replay nevertheless records the exact anonymous payload
    inside a named physical container snapshot.  This carrier permits a
    timeline-only state refresh at that enclosing address after proving:
    structural equality, a unique container, and a unique physical match for
    the source target.  It never promotes a text match or changes replay state.
    """

    effective: str
    logical_target: LegalAddress
    physical_target: LegalAddress
    source_statute_id: str
    group_id: str
    operation_sequence: int
    source_op_id: str
    snapshot_op_id: str
    payload_kind: str
    container_kind: str
    container_label: str
    rule_id: str = UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_RULE_ID


@dataclass(frozen=True, slots=True)
class UKTimelineTableColumnSnapshotBinding:
    """Witness for a source-owned table-column insert in a parent snapshot.

    The source payload is a one-column table, while replay's physical snapshot
    contains the rebuilt named section/table.  This projection is admitted
    only after the typed column selector resolves one table and every inserted
    post-replay column cell matches the source column in row order; spanning
    rows are accounted for separately.  It is timeline-only evidence and never
    authorizes or replays the column mutation.
    """

    effective: str
    logical_target: LegalAddress
    physical_target: LegalAddress
    source_statute_id: str
    group_id: str
    operation_sequence: int
    source_op_id: str
    snapshot_op_id: str
    after_column_index: int
    before_column_index: int
    payload_row_count: int
    inserted_row_count: int
    adjusted_span_row_count: int
    rule_id: str = UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_RULE_ID


@dataclass(frozen=True, slots=True)
class UKTimelineCompleteParentSnapshotBinding:
    """Witness for a complete top-level schedule replacement projection.

    UK replay can expose a whole supplements-root schedule snapshot for a
    source ``REPLACE`` whose payload is the complete replacement subtree.  The
    timeline projection may carry a typed completeness marker so core applies
    the same narrow negative-space rule as PIT materialization: older direct
    schedule descendants omitted by that snapshot are intentionally retired.
    This carrier is observation-only; it never changes replay state or admits
    a source operation that was not already replay-authorized.
    """

    effective: str
    logical_target: LegalAddress
    physical_target: LegalAddress
    source_statute_id: str
    group_id: str
    operation_sequence: int
    source_op_id: str
    snapshot_op_id: str
    root_kind: str
    root_label: str
    rule_id: str = UK_TIMELINE_COMPLETE_PARENT_SNAPSHOT_BINDING_RULE_ID


@dataclass(frozen=True, slots=True)
class UKTimelineDefinitionParentSnapshotBinding:
    """Witness for a typed definition-list rewrite in a parent snapshot.

    UK definition-list lowering emits typed selectors for child deletion,
    child-tail replacement, and insertion after a named definition.  When
    replay exposes the containing subsection as the physical snapshot, the
    source-owned selector plus the marked Definition payload prove that the
    parent snapshot is complete.  The completeness marker is projection-only
    evidence; it never changes the source operation or grants replay authority.
    """

    effective: str
    logical_target: LegalAddress
    physical_target: LegalAddress
    source_statute_id: str
    group_id: str
    operation_sequence: int
    source_op_id: str
    snapshot_op_id: str
    definition_term: str
    definition_child_label: str
    selector_family: str = "definition_child_delete"
    rule_id: str = UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_RULE_ID


@dataclass(frozen=True, slots=True)
class UKTimelineSchedulePartitionTextPatchBinding:
    """Witness for a text patch below one named schedule-part carrier.

    UK source addresses can flatten a schedule partition while replay records
    the physical ``schedule/part/...`` path.  A text patch has no source
    payload leaf for the generic parent-leaf projection, so this seam admits
    only one exact typed carrier insertion: the same supplements-rooted
    schedule, one non-empty ``part`` immediately below it, and every remaining
    source path component in order.  The source ``TEXT_PATCH`` action and its
    selector remain intact.  The replay-owned post-patch payload is carried so
    the core timeline can materialize the typed text-patch version without
    rescanning source text; this is timeline evidence, never a replay target
    recovery.
    """

    effective: str
    logical_target: LegalAddress
    physical_target: LegalAddress
    source_statute_id: str
    group_id: str
    operation_sequence: int
    source_op_id: str
    snapshot_op_id: str
    partition_kind: str
    partition_label: str
    rule_id: str = UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_RULE_ID


@dataclass(frozen=True, slots=True)
class UKTimelineScheduleRootAliasBinding:
    """Witness for the typed ``22``/``SCHEDULE 22`` root spelling alias.

    UK extraction preserves the source-facing numeric schedule label while the
    enacted IR/replay snapshot may expose the presentation-prefixed label.
    The alias is admitted only on the already-selected supplements root and
    only when every remaining path component is an exact case-folded match.
    It is a timeline projection observation; it never broadens target lookup or
    changes replay authority.
    """

    effective: str
    logical_target: LegalAddress
    physical_target: LegalAddress
    source_statute_id: str
    group_id: str
    operation_sequence: int
    source_op_id: str
    snapshot_op_id: str
    logical_schedule_label: str
    physical_schedule_label: str
    rule_id: str = UK_TIMELINE_SCHEDULE_ROOT_ALIAS_RULE_ID


@dataclass(frozen=True, slots=True)
class _SnapshotCompositionKey:
    source_statute_id: str
    group_id: str
    effective: str
    operation_sequence: int
    physical_target: LegalAddress


@dataclass(frozen=True, slots=True)
class _SnapshotCompositionState:
    output_index: int
    source_op_id: str
    snapshot_op_id: str


@dataclass(frozen=True, slots=True)
class _CrossSourceSnapshotCompositionState:
    output_index: int
    source_operation: LegalOperation
    projected_operation: LegalOperation
    ambiguous: bool = False


@dataclass(frozen=True, slots=True)
class _TimelineProjectionEntry:
    """Keep a source operation beside its admitted physical projection."""

    source_operation: LegalOperation
    projected_operation: LegalOperation
    admitted_snapshot: bool


@dataclass(frozen=True, slots=True)
class _SnapshotCompositionIdentity:
    """Identity axes that prove fragments belong to one source effect."""

    source_statute_id: str
    group_id: str
    effective: str
    operation_sequence: int


_PROBE_SPEC = ProbeSpec(
    env_flag="LAWVM_UK_TIMELINE_INVARIANTS_PROBE",
    kind=UK_TIMELINE_INVARIANTS_KIND,
    skipped_kind="uk_replay_timeline_invariants_probe_skipped",
    family="timeline_invariants",
    audit_module_path=(
        "core.timeline_invariants.check_all_timeline_invariants_typed + "
        "core.timeline.compile_timelines"
    ),
    witness_prior_art=(
        "fi_replay_timeline_diagnostics_project_timeline_invariant_findings"
    ),
    # No single core_registry_finding_kind — the audit emits a family of
    # invariant-kind codes (temporal_overlap, temporary_overlay,
    # expiry_chain, replay_timeline, replay_timeline_robust); each
    # violation carries its own ``kind`` field exposed as ``audit_kind``.
    core_registry_finding_kind="",
)


def _timeline_payload_leaf_matches_target(
    node: IRNode,
    target: LegalAddress,
) -> bool:
    """Match one typed payload node to the source target leaf.

    Labels in UK source operations may omit the presentation prefix carried by
    enacted IR (``chapter:5`` vs ``Chapter 5``).  The source payload's stable
    ``eId`` is the identity witness for that presentation-only alias; no text
    predicate is used here.
    """

    if not target.path:
        return False
    target_kind, target_label = target.path[-1]
    if node.kind.value.casefold() != str(target_kind).casefold():
        return False
    node_label = str(node.label or "")
    wanted_label = str(target_label or "")
    if node_label.casefold() == wanted_label.casefold():
        return True
    node_eid = node.attrs.get("eId")
    if not isinstance(node_eid, str) or not node_eid:
        return False
    eid_leaf = f"{target_kind}-{target_label}".casefold()
    return node_eid.casefold() == eid_leaf or node_eid.casefold().endswith(
        f"-{eid_leaf}"
    )


def _unique_payload_leaf(
    payload: IRNode,
    target: LegalAddress,
) -> tuple[LegalAddress, IRNode] | None:
    candidates = [
        (address, node)
        for address, node in _iter_nodes_with_address(payload)
        if _timeline_payload_leaf_matches_target(node, target)
    ]
    if len(candidates) != 1:
        return None
    return candidates[0]


def _unique_snapshot_leaf(
    payload: IRNode,
    source_leaf: IRNode,
) -> tuple[LegalAddress, IRNode] | None:
    source_eid = source_leaf.attrs.get("eId")
    if isinstance(source_eid, str) and source_eid:
        candidates = [
            (address, node)
            for address, node in _iter_nodes_with_address(payload)
            if node.attrs.get("eId") == source_eid
        ]
    else:
        candidates = [
            (address, node)
            for address, node in _iter_nodes_with_address(payload)
            if node == source_leaf
        ]
    if len(candidates) != 1:
        return None
    return candidates[0]


def _iter_snapshot_nodes_with_container(
    snapshot: LegalOperation,
) -> Iterator[tuple[LegalAddress, IRNode, LegalAddress, IRNode]]:
    """Yield snapshot nodes with their nearest named physical container.

    ``_iter_nodes_with_address`` deliberately omits anonymous rows and
    crossheadings.  Projection needs to inspect those nodes, but it must keep
    the canonical address waist: anonymous carriers do not add path elements.
    A duplicate labelled path is therefore yielded more than once and remains
    rejectable by the caller rather than being selected by traversal order.
    """

    payload = snapshot.payload
    if payload is None or not snapshot.target.path:
        return

    root_address = snapshot.target

    def _walk(
        node: IRNode,
        address: LegalAddress,
        container_address: LegalAddress,
        container_node: IRNode,
    ) -> Iterator[tuple[LegalAddress, IRNode, LegalAddress, IRNode]]:
        yield address, node, container_address, container_node
        for child in node.children:
            if child.label is None:
                child_address = address
                child_container_address = container_address
                child_container_node = container_node
            else:
                child_address = LegalAddress(
                    path=address.path + ((child.kind.value, child.label),),
                    ordinals=address.ordinals,
                    root=address.root,
                )
                child_container_address = child_address
                child_container_node = child
            yield from _walk(
                child,
                child_address,
                child_container_address,
                child_container_node,
            )

    yield from _walk(payload, root_address, root_address, payload)


def _path_suffix_matches(
    candidate: LegalAddress,
    suffix: tuple[tuple[str, str], ...],
) -> bool:
    if not suffix or len(candidate.path) < len(suffix):
        return False
    return all(
        candidate_kind.casefold() == suffix_kind.casefold()
        and candidate_label.casefold() == suffix_label.casefold()
        for (candidate_kind, candidate_label), (suffix_kind, suffix_label)
        in zip(candidate.path[-len(suffix) :], suffix, strict=True)
    )


def _uk_normative_table_geometry_statute_nodes(
    statute: IRStatute,
) -> Iterator[tuple[LegalAddress, IRNode]]:
    """Yield geometry candidates with the statute compartment preserved."""

    yield from _iter_nodes_with_address(statute.body)
    for supplement in statute.supplements:
        for address, node in _iter_nodes_with_address(supplement):
            yield dc_replace(address, root=STATUTE_SUPPLEMENTS_ROOT_LABEL), node


def _uk_normative_table_geometry_address_matches(
    candidate: LegalAddress,
    target: LegalAddress,
) -> bool:
    """Match a target suffix without dropping its root or sparse ordinals."""

    if candidate.root != target.root or candidate.special != target.special:
        return False
    if not target.path or len(candidate.path) < len(target.path):
        return False
    offset = len(candidate.path) - len(target.path)
    for candidate_part, target_part in zip(
        candidate.path[offset:], target.path, strict=True
    ):
        if tuple(part.casefold() for part in candidate_part) != tuple(
            part.casefold() for part in target_part
        ):
            return False
    expected_ordinals = tuple(
        (offset + index, ordinal) for index, ordinal in target.ordinals
    )
    return candidate.ordinals == expected_ordinals


def _uk_normative_table_geometry_unavailable(
    table_id: UKTableIncarnationId,
    reason_code: str,
    detail: str,
) -> UKTableGeometryUnavailable:
    return UKTableGeometryUnavailable(
        subject=table_id.value,
        reason_code=reason_code,
        issues=(UKTableGeometryIssue(reason_code, detail),),
    )


def _uk_normative_table_geometry_snapshot_for_operation(
    operation: LegalOperation,
    replay_snapshots: Sequence[LegalOperation],
) -> tuple[LegalOperation, ...]:
    """Return only replay-owned physical snapshots for one exact source op."""

    source_id = operation.source.statute_id if operation.source is not None else ""
    return tuple(
        snapshot
        for snapshot in replay_snapshots
        if snapshot.witness_rule_id == UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID
        and snapshot.sequence == operation.sequence
        and str(snapshot.group_id or "") == str(operation.group_id or "")
        and (
            snapshot.source.statute_id if snapshot.source is not None else ""
        )
        == source_id
        and (
            snapshot.op_id == operation.op_id
            or snapshot.op_id.endswith("_" + operation.op_id)
        )
    )


def _uk_normative_table_geometry_target_table(
    statute: IRStatute,
    operation: LegalOperation,
    *,
    table_id: UKTableIncarnationId,
    binding: UKTimelineTableColumnSnapshotBinding,
) -> IRNode | UKTableGeometryUnavailable:
    """Resolve one table from an earlier typed replay-owned binding."""

    if (
        binding.source_op_id != operation.op_id
        or binding.operation_sequence != operation.sequence
        or binding.logical_target != operation.target
        or binding.source_statute_id
        != (operation.source.statute_id if operation.source is not None else "")
    ):
        return _uk_normative_table_geometry_unavailable(
            table_id,
            "typed_table_binding_mismatch",
            "table-column snapshot binding does not name the exact source operation",
        )
    target_matches = tuple(
        node
        for address, node in _uk_normative_table_geometry_statute_nodes(statute)
        if _uk_normative_table_geometry_address_matches(
            address, binding.physical_target
        )
    )
    if len(target_matches) != 1:
        return UKTableGeometryUnavailable(
            subject=table_id.value,
            reason_code="target_scope_unresolved",
            issues=(
                UKTableGeometryIssue(
                    "target_scope_unresolved",
                    f"typed table target resolved to {len(target_matches)} nodes",
                ),
            ),
        )
    target_node = target_matches[0]
    direct_tables = tuple(
        child for child in target_node.children if child.kind is IRNodeKind.TABLE
    )
    subsection_ones = tuple(
        child
        for child in target_node.children
        if child.kind is IRNodeKind.SUBSECTION
        and (child.label or "").strip() == "1"
    )
    implicit_tables = tuple(
        table
        for subsection in subsection_ones
        for table in subsection.children
        if table.kind is IRNodeKind.TABLE
    )
    candidate_tables = (*direct_tables, *implicit_tables)
    if len(candidate_tables) != 1:
        return UKTableGeometryUnavailable(
            subject=table_id.value,
            reason_code="table_identity_unresolved",
            issues=(
                UKTableGeometryIssue(
                    "table_identity_unresolved",
                    f"typed table binding resolved to {len(candidate_tables)} tables",
                ),
            ),
        )
    return candidate_tables[0]


def _uk_normative_table_geometry_snapshot_table(
    snapshot: LegalOperation,
    operation: LegalOperation,
    *,
    table_id: UKTableIncarnationId,
    binding: UKTimelineTableColumnSnapshotBinding,
) -> IRNode | UKTableGeometryUnavailable:
    """Resolve the post-state table from the matched physical snapshot payload."""

    if snapshot.payload is None:
        return _uk_normative_table_geometry_unavailable(
            table_id,
            "snapshot_payload_unavailable",
            f"replay-owned snapshot {snapshot.op_id!r} has no physical payload",
        )
    if (
        binding.snapshot_op_id != snapshot.op_id
        or binding.source_op_id != operation.op_id
        or binding.logical_target != operation.target
    ):
        return _uk_normative_table_geometry_unavailable(
            table_id,
            "typed_table_binding_mismatch",
            "table-column snapshot binding does not name the matched physical snapshot",
        )
    if snapshot.payload.kind is IRNodeKind.TABLE:
        if (
            binding.physical_target.path
            and binding.physical_target.path[-1][0].casefold() == "table"
        ):
            return snapshot.payload
        return _uk_normative_table_geometry_unavailable(
            table_id,
            "snapshot_table_identity_unresolved",
            "table payload does not match the typed physical target",
        )
    target_matches = tuple(
        node
        for address, node in _iter_nodes_with_address(snapshot.payload)
        if _uk_normative_table_geometry_address_matches(
            dc_replace(address, root=binding.physical_target.root),
            binding.physical_target,
        )
    )
    if len(target_matches) != 1:
        return _uk_normative_table_geometry_unavailable(
            table_id,
            "snapshot_table_identity_unresolved",
            f"physical snapshot payload resolved to {len(target_matches)} target nodes",
        )
    target_node = target_matches[0]
    direct_tables = tuple(
        child for child in target_node.children if child.kind is IRNodeKind.TABLE
    )
    subsection_ones = tuple(
        child
        for child in target_node.children
        if child.kind is IRNodeKind.SUBSECTION
        and (child.label or "").strip() == "1"
    )
    implicit_tables = tuple(
        table
        for subsection in subsection_ones
        for table in subsection.children
        if table.kind is IRNodeKind.TABLE
    )
    candidate_tables = (*direct_tables, *implicit_tables)
    if len(candidate_tables) != 1:
        return _uk_normative_table_geometry_unavailable(
            table_id,
            "snapshot_table_identity_unresolved",
            f"physical snapshot target resolved to {len(candidate_tables)} tables",
        )
    return candidate_tables[0]


def _uk_normative_table_geometry_table_id(
    base_ir: IRStatute,
    operation: LegalOperation,
) -> UKTableIncarnationId:
    """Derive the one bounded observation id for every residual branch."""

    return UKTableIncarnationId(
        f"{base_ir.statute_id}:{legal_address_identity_token(operation.target)}:fine_scale_table"
    )


def _uk_normative_table_geometry_observations(
    base_ir: IRStatute,
    materialized_ir: IRStatute,
    operations: Sequence[LegalOperation],
    replay_snapshots: Sequence[LegalOperation],
    table_column_bindings: Sequence[UKTimelineTableColumnSnapshotBinding],
) -> tuple[UKNormativeTableGeometryTransition, ...]:
    """Observe one landed fine-scale column insert without replay authority."""

    matching_operations = tuple(
        operation
        for operation in operations
        if operation.witness_rule_id == UK_TABLE_COLUMN_INSERT_RULE_ID
    )
    observations: list[UKNormativeTableGeometryTransition] = []
    if not matching_operations:
        return ()
    # A final materialized tree is not a per-op snapshot.  Refuse to attribute
    # it when a source effect fanned out to multiple exact table operations.
    if len(matching_operations) != 1:
        for operation in matching_operations:
            table_id = _uk_normative_table_geometry_table_id(base_ir, operation)
            unavailable = _uk_normative_table_geometry_unavailable(
                table_id,
                "multiple_operations_unresolved",
                "more than one exact table-column operation is present; a final tree cannot attribute a per-operation transition",
            )
            observations.append(
                observe_uk_normative_table_transition(
                    table_id.value,
                    unavailable,
                    unavailable,
                    rule_id=UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_RULE_ID,
                    operation_id=operation.op_id,
                    operation_sequence=operation.sequence,
                    effective=(operation.source.effective if operation.source is not None else "") or "",
                )
            )
        return tuple(observations)

    # The supplied input base is a trustworthy per-operation pre-state only for
    # the bounded pilot's one-operation stream.  Ancestor/descendant writes can
    # touch the same physical table without sharing an address token, so token
    # equality is not an isolation proof.
    if len(operations) != 1:
        for operation in matching_operations:
            table_id = _uk_normative_table_geometry_table_id(base_ir, operation)
            unavailable = _uk_normative_table_geometry_unavailable(
                table_id,
                "operation_stream_unisolated",
                "the bounded geometry pilot requires exactly one operation to prove the supplied input base is its pre-state",
            )
            observations.append(
                observe_uk_normative_table_transition(
                    table_id.value,
                    unavailable,
                    unavailable,
                    rule_id=UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_RULE_ID,
                    operation_id=operation.op_id,
                    operation_sequence=operation.sequence,
                    effective=(operation.source.effective if operation.source is not None else "") or "",
                )
            )
        return tuple(observations)

    operation = matching_operations[0]
    table_id = _uk_normative_table_geometry_table_id(base_ir, operation)
    snapshots = _uk_normative_table_geometry_snapshot_for_operation(
        operation, replay_snapshots
    )
    if len(snapshots) != 1:
        unavailable = _uk_normative_table_geometry_unavailable(
            table_id,
            "landed_snapshot_unavailable",
            f"expected exactly one replay-owned physical snapshot for operation {operation.op_id!r}, found {len(snapshots)}",
        )
        return (
            observe_uk_normative_table_transition(
                table_id.value,
                unavailable,
                unavailable,
                rule_id=UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_RULE_ID,
                operation_id=operation.op_id,
                operation_sequence=operation.sequence,
                effective=(operation.source.effective if operation.source is not None else "") or "",
            ),
        )
    snapshot = snapshots[0]
    bindings = tuple(
        binding
        for binding in table_column_bindings
        if binding.source_op_id == operation.op_id
        and binding.snapshot_op_id == snapshot.op_id
    )
    if len(bindings) != 1:
        unavailable = _uk_normative_table_geometry_unavailable(
            table_id,
            "typed_table_binding_unavailable",
            f"expected exactly one typed table-column snapshot binding, found {len(bindings)}",
        )
        return (
            observe_uk_normative_table_transition(
                table_id.value,
                unavailable,
                unavailable,
                rule_id=UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_RULE_ID,
                operation_id=operation.op_id,
                operation_sequence=operation.sequence,
                effective=(operation.source.effective if operation.source is not None else "") or "",
                snapshot_id=snapshot.op_id,
            ),
        )
    binding = bindings[0]
    before_table = _uk_normative_table_geometry_target_table(
        base_ir, operation, table_id=table_id, binding=binding
    )
    after_table = _uk_normative_table_geometry_snapshot_table(
        snapshot, operation, table_id=table_id, binding=binding
    )
    before_result = (
        build_uk_fine_scale_table_geometry(before_table, table_id=table_id)
        if isinstance(before_table, IRNode)
        else before_table
    )
    after_result = (
        build_uk_fine_scale_table_geometry(after_table, table_id=table_id)
        if isinstance(after_table, IRNode)
        else after_table
    )
    observations.append(
        observe_uk_normative_table_transition(
            table_id.value,
            before_result,
            after_result,
            rule_id=UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_RULE_ID,
            operation_id=operation.op_id,
            operation_sequence=operation.sequence,
            effective=(operation.source.effective if operation.source is not None else "") or "",
            snapshot_id=snapshot.op_id,
            before_state_witness="single_operation_input_base_prestate.v1",
        )
    )
    return tuple(observations)


def _anonymous_container_snapshot_projection(
    source_operation: LegalOperation,
    snapshot: LegalOperation,
) -> tuple[LegalOperation, UKTimelineAnonymousContainerSnapshotBinding] | None:
    """Bind an exact anonymous payload to its unique named snapshot container.

    This is narrower than a generic parent snapshot: the source payload itself
    must be an anonymous IR node and must occur exactly once, by structural IR
    equality, inside the replay-owned payload.  The source target must also
    resolve to exactly one physical labelled node under that same container.
    A broad parent, duplicate payload, mismatched root, or absent target stays
    unresolved on the original source operation.
    """

    if (
        source_operation.action
        not in {StructuralAction.INSERT, StructuralAction.REPLACE}
        or source_operation.payload is None
        or source_operation.payload.label is not None
        or not source_operation.target.path
        or snapshot.payload is None
        or not snapshot.target.path
        or source_operation.target.special is not None
        or snapshot.target.special is not None
        or source_operation.target.root != snapshot.target.root
    ):
        return None

    nodes = tuple(_iter_snapshot_nodes_with_container(snapshot))
    payload_matches = [
        entry for entry in nodes if entry[1] == source_operation.payload
    ]
    if len(payload_matches) == 1:
        _payload_address, payload_node, container_address, container_node = (
            payload_matches[0]
        )
    elif (
        not payload_matches
        and source_operation.payload.kind is IRNodeKind.TABLE
        and source_operation.payload.children
    ):
        # Table insertion/rewrite lowering may rebuild the anonymous table
        # wrapper while retaining the source rows.  Admit that shape only when
        # the complete direct-row sequence occurs exactly once in one typed
        # table node.  This disambiguates repeated ``rowspan`` text by its
        # structural predecessor/successor, never by a global text match.
        source_rows = source_operation.payload.children
        if not all(row.kind is IRNodeKind.ROW for row in source_rows):
            return None
        sequence_matches: list[
            tuple[LegalAddress, LegalAddress, IRNode]
        ] = []
        for table_address, table_node, container_address, container_node in nodes:
            if table_node.kind is not IRNodeKind.TABLE:
                continue
            width = len(source_rows)
            for start in range(len(table_node.children) - width + 1):
                if table_node.children[start : start + width] == source_rows:
                    sequence_matches.append(
                        (table_address, container_address, container_node)
                    )
        if len(sequence_matches) != 1:
            return None
        _payload_address, container_address, container_node = sequence_matches[0]
        payload_node = source_operation.payload
    else:
        return None
    if payload_node.label is not None or not container_address.path:
        return None

    target_matches = [
        entry
        for entry in nodes
        if entry[1].label is not None
        and _path_suffix_matches(entry[0], source_operation.target.path)
    ]
    if len(target_matches) != 1:
        return None
    target_address = target_matches[0][0]
    if not (
        target_address.has_path_prefix(container_address)
        or container_address.has_path_prefix(target_address)
    ):
        return None

    source = source_operation.source
    snapshot_source = snapshot.source
    if (
        source is None
        or snapshot_source is None
        or not source.statute_id
        or source.statute_id != snapshot_source.statute_id
        or not source.effective
        or source.effective != snapshot_source.effective
        or str(source_operation.group_id or "")
        != str(snapshot.group_id or "")
    ):
        return None

    projected = dc_replace(
        source_operation,
        op_id=snapshot.op_id,
        target=container_address,
        payload=container_node,
        witness_rule_id=UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_RULE_ID,
    )
    return projected, UKTimelineAnonymousContainerSnapshotBinding(
        effective=source.effective,
        logical_target=source_operation.target,
        physical_target=container_address,
        source_statute_id=source.statute_id,
        group_id=str(source_operation.group_id or ""),
        operation_sequence=source_operation.sequence,
        source_op_id=source_operation.op_id,
        snapshot_op_id=snapshot.op_id,
        payload_kind=source_operation.payload.kind.value,
        container_kind=container_node.kind.value,
        container_label=str(container_node.label or ""),
    )


def _table_column_snapshot_projection(
    source_operation: LegalOperation,
    snapshot: LegalOperation,
) -> tuple[LegalOperation, UKTimelineTableColumnSnapshotBinding] | None:
    """Bind a typed table-column insert to its named physical snapshot.

    Table-column lowering intentionally represents the inserted column as one
    anonymous table whose rows do not equal the replayed rows: rowspans and
    the existing header geometry are rebuilt in place.  The selector and
    replay-owned snapshot therefore provide the proof boundary.  We require a
    unique physical target/table, then validate the post-replay inserted column
    against the source-owned payload cells in the exact order consumed by the
    geometry planner.  No text search or fallback target selection is allowed.
    """

    if (
        source_operation.action is not StructuralAction.INSERT
        or source_operation.payload is None
        or source_operation.payload.kind is not IRNodeKind.TABLE
        or source_operation.payload.label is not None
        or source_operation.witness_rule_id != UK_TABLE_COLUMN_INSERT_RULE_ID
        or not source_operation.target.path
        or source_operation.target.special is not None
        or snapshot.payload is None
        or not snapshot.target.path
        or snapshot.target.special is not None
        or source_operation.target.root != snapshot.target.root
    ):
        return None

    selector = _table_column_insert_selector(source_operation)
    if selector is None or str(selector.get("source_payload_mode") or "") != "single_column_table":
        return None
    raw_after = selector.get("after_column_index")
    raw_before = selector.get("before_column_index")
    if type(raw_after) is not int or type(raw_before) is not int:
        return None
    after_column_index = raw_after
    before_column_index = raw_before
    if after_column_index < 1 or before_column_index != after_column_index + 1:
        return None

    payload_cells_result = uk_table_column_payload_cells(source_operation.payload)
    if payload_cells_result.reason_code:
        return None
    payload_cells = tuple(payload_cells_result.cells)
    raw_payload_row_count = selector.get("payload_row_count")
    if type(raw_payload_row_count) is int and raw_payload_row_count != len(payload_cells):
        return None
    if not payload_cells:
        return None

    nodes = tuple(_iter_snapshot_nodes_with_container(snapshot))
    target_matches = [
        entry
        for entry in nodes
        if entry[1].label is not None
        and entry[1].kind.value.casefold()
        == source_operation.target.path[-1][0].casefold()
        and _path_suffix_matches(entry[0], source_operation.target.path)
    ]
    if len(target_matches) != 1:
        return None
    _target_address, target_node, container_address, container_node = target_matches[0]
    table_selection = uk_table_selector_tables(target_node, selector)
    if len(table_selection.tables) != 1:
        return None
    table = table_selection.tables[0]

    payload_index = 0
    inserted_row_count = 0
    adjusted_span_row_count = 0
    for plan in uk_table_column_insert_plans(table):
        spanning_ranges = [
            owned_range
            for owned_range in plan.owned_ranges
            if owned_range.start_col <= after_column_index
            and owned_range.end_col >= before_column_index
        ]
        if len(spanning_ranges) > 1:
            return None
        if spanning_ranges:
            adjusted_span_row_count += 1
            continue
        if payload_index >= len(payload_cells):
            return None
        actual_cell = plan.row_cells.get(before_column_index)
        expected_cell = payload_cells[payload_index]
        if actual_cell is None:
            return None
        if strip_uk_identity_attrs_recursive(actual_cell) != expected_cell:
            return None
        payload_index += 1
        inserted_row_count += 1
    if payload_index != len(payload_cells) or inserted_row_count == 0:
        return None

    source = source_operation.source
    snapshot_source = snapshot.source
    if (
        source is None
        or snapshot_source is None
        or not source.statute_id
        or source.statute_id != snapshot_source.statute_id
        or not source.effective
        or source.effective != snapshot_source.effective
        or str(source_operation.group_id or "")
        != str(snapshot.group_id or "")
    ):
        return None

    projected = dc_replace(
        source_operation,
        op_id=snapshot.op_id,
        target=container_address,
        payload=container_node,
        witness_rule_id=UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_RULE_ID,
    )
    return projected, UKTimelineTableColumnSnapshotBinding(
        effective=source.effective,
        logical_target=source_operation.target,
        physical_target=container_address,
        source_statute_id=source.statute_id,
        group_id=str(source_operation.group_id or ""),
        operation_sequence=source_operation.sequence,
        source_op_id=source_operation.op_id,
        snapshot_op_id=snapshot.op_id,
        after_column_index=after_column_index,
        before_column_index=before_column_index,
        payload_row_count=len(payload_cells),
        inserted_row_count=inserted_row_count,
        adjusted_span_row_count=adjusted_span_row_count,
    )


def _physical_leaf_path_matches_source(
    source_operation: LegalOperation,
    snapshot: LegalOperation,
    source_leaf: IRNode,
) -> bool:
    """Prove that a physical leaf path is the source path plus carriers.

    A named carrier may be inserted between source path components, but the
    source root and leaf remain anchored.  Interior source components must
    each have one exact typed match; a different schedule or repeated carrier
    leaves the projection unresolved.  The payload/eId check remains the
    final leaf witness.
    """

    source_path = source_operation.target.path
    physical_path = snapshot.target.path
    if len(source_path) < 2 or len(physical_path) < len(source_path):
        return False
    source_kind, source_label = source_path[0]
    if (
        source_operation.target.root == STATUTE_SUPPLEMENTS_ROOT_LABEL
        and source_kind.casefold() == "schedule"
    ):
        physical_kind, physical_label = physical_path[0]
        if physical_kind.casefold() != source_kind.casefold():
            return False
        if not (
            source_label.casefold() == physical_label.casefold()
            or _schedule_root_labels_match(source_label, physical_label)
        ):
            return False
        cursor = 1
    else:
        first_matches = [
            index
            for index in range(0, len(physical_path) - 1)
            if physical_path[index][0].casefold() == source_kind.casefold()
            and physical_path[index][1].casefold() == source_label.casefold()
        ]
        if len(first_matches) != 1:
            return False
        cursor = first_matches[0] + 1
    for source_kind, source_label in source_path[1:-1]:
        matches = [
            index
            for index in range(cursor, len(physical_path) - 1)
            if physical_path[index][0].casefold() == source_kind.casefold()
            and physical_path[index][1].casefold() == source_label.casefold()
        ]
        if len(matches) != 1:
            return False
        cursor = matches[0] + 1

    physical_leaf_target = LegalAddress(
        path=(physical_path[-1],),
        root=snapshot.target.root,
    )
    return _timeline_payload_leaf_matches_target(source_leaf, physical_leaf_target)


def _parent_snapshot_leaf_projection(
    source_operation: LegalOperation,
    snapshot: LegalOperation,
) -> tuple[LegalOperation, UKTimelineParentSnapshotLeafBinding] | None:
    """Project an exact source payload leaf from a replay-owned snapshot.

    UK replay may expose either the enclosing named carrier (the historical
    parent-snapshot shape) or the exact leaf below that carrier.  Both forms
    are admitted only after the source payload and replay snapshot identify one
    structural leaf; the physical path is evidence, never a target search.
    """

    if (
        source_operation.action not in {
            StructuralAction.INSERT,
            StructuralAction.REPLACE,
        }
        or source_operation.payload is None
        or not source_operation.target.path
        or snapshot.payload is None
        or not snapshot.target.path
        or source_operation.target.special is not None
        or snapshot.target.special is not None
        or source_operation.target.root != snapshot.target.root
    ):
        return None

    source_leaf_entry = _unique_payload_leaf(
        source_operation.payload,
        source_operation.target,
    )
    if source_leaf_entry is None:
        return None
    _source_leaf_address, source_leaf = source_leaf_entry
    snapshot_leaf_entry = _unique_snapshot_leaf(snapshot.payload, source_leaf)
    if snapshot_leaf_entry is None:
        return None
    snapshot_leaf_path, snapshot_leaf = snapshot_leaf_entry

    payload_root = next(
        (
            address
            for address, node in _iter_nodes_with_address(snapshot.payload)
            if node is snapshot.payload
        ),
        None,
    )
    if payload_root is None:
        return None
    if payload_root.path == snapshot.target.path:
        # Parent snapshot: retain the full physical leaf path discovered in
        # the replay-owned payload and merge its sparse occurrence selectors.
        physical_target = snapshot_leaf_path
    elif snapshot_leaf is snapshot.payload or snapshot_leaf == snapshot.payload:
        # Exact leaf snapshot below a named carrier (for example
        # schedule/part/paragraph).  The payload itself is the identity
        # witness; the snapshot target supplies the full physical path.
        if not _physical_leaf_path_matches_source(
            source_operation,
            snapshot,
            source_leaf,
        ):
            return None
        physical_target = snapshot.target
    else:
        return None

    merged_ordinals = dict(snapshot.target.ordinals)
    for index, ordinal in physical_target.ordinals:
        existing = merged_ordinals.get(index)
        if existing is not None and existing != ordinal:
            return None
        merged_ordinals[index] = ordinal
    physical_target = LegalAddress(
        path=physical_target.path,
        ordinals=tuple(sorted(merged_ordinals.items())),
        root=snapshot.target.root,
    )
    source = source_operation.source
    if source is None or not source.statute_id or not source.effective:
        return None
    projected = dc_replace(
        source_operation,
        op_id=snapshot.op_id,
        target=physical_target,
        payload=snapshot_leaf,
        witness_rule_id=UK_TIMELINE_PARENT_SNAPSHOT_LEAF_BINDING_RULE_ID,
    )
    leaf_eid = source_leaf.attrs.get("eId")
    return projected, UKTimelineParentSnapshotLeafBinding(
        effective=source.effective,
        logical_target=source_operation.target,
        physical_target=physical_target,
        source_statute_id=source.statute_id,
        group_id=str(source_operation.group_id or ""),
        operation_sequence=source_operation.sequence,
        source_op_id=source_operation.op_id,
        snapshot_op_id=snapshot.op_id,
        leaf_eid=leaf_eid if isinstance(leaf_eid, str) else "",
    )


def _schedule_root_labels_match(source_label: str, physical_label: str) -> bool:
    """Match the two typed UK schedule-root presentation spellings."""

    source_folded = " ".join(str(source_label).strip().casefold().split())
    physical_folded = " ".join(str(physical_label).strip().casefold().split())
    if source_folded == physical_folded:
        return True
    return source_folded.removeprefix("schedule ").strip() == physical_folded.removeprefix(
        "schedule "
    ).strip()


def _physical_snapshot_suffix_matches(
    source_operation: LegalOperation,
    snapshot: LegalOperation,
    source_path: tuple[tuple[str, str], ...],
    physical_path: tuple[tuple[str, str], ...],
) -> tuple[bool, bool]:
    """Compare one snapshot suffix, returning ``(matches, used_alias)``.

    The only non-byte-identical match is a top-level schedule label on the
    explicit supplements compartment.  All other kinds and labels remain
    exact (case-folded) matches, so this helper cannot widen a target into a
    sibling or another root.
    """

    if not source_path or len(physical_path) < len(source_path):
        return False, False
    offset = len(physical_path) - len(source_path)
    used_alias = False
    for source_index, (source_kind, source_label) in enumerate(source_path):
        physical_kind, physical_label = physical_path[offset + source_index]
        if source_kind != physical_kind:
            return False, False
        if source_label == physical_label:
            continue
        if (
            source_index == 0
            and offset == 0
            and source_operation.target.root == STATUTE_SUPPLEMENTS_ROOT_LABEL
            and source_kind == "schedule"
            and _schedule_root_labels_match(source_label, physical_label)
        ):
            used_alias = True
            continue
        return False, False
    return True, used_alias


def _complete_schedule_parent_snapshot_projection(
    source_operation: LegalOperation,
    snapshot: LegalOperation,
) -> tuple[LegalOperation, UKTimelineCompleteParentSnapshotBinding] | None:
    """Mark one exact UK schedule replacement snapshot as complete.

    This is deliberately narrower than the generic parent-leaf projection:
    only a source-owned ``REPLACE`` of an explicitly supplements-rooted,
    top-level schedule can prove that the replay-owned parent payload is a
    complete subtree snapshot.  The source and replay payloads must be equal,
    the physical root must be the same typed schedule (allowing only the
    numeric/presentation spelling alias), and the snapshot must target the
    payload root itself.  Any sparse child operation, body replacement,
    rootless target, or payload mismatch remains unresolved.
    """

    if (
        source_operation.action is not StructuralAction.REPLACE
        or source_operation.payload is None
        or snapshot.payload is None
        or source_operation.target.root != STATUTE_SUPPLEMENTS_ROOT_LABEL
        or snapshot.target.root != STATUTE_SUPPLEMENTS_ROOT_LABEL
        or len(source_operation.target.path) != 1
        or len(snapshot.target.path) != 1
        or source_operation.target.special is not None
        or snapshot.target.special is not None
        or source_operation.payload != snapshot.payload
    ):
        return None

    source_kind, source_label = source_operation.target.path[0]
    snapshot_kind, snapshot_label = snapshot.target.path[0]
    if (
        source_kind.casefold() != "schedule"
        or snapshot_kind.casefold() != "schedule"
        or not _schedule_root_labels_match(source_label, snapshot_label)
    ):
        return None

    payload_root = next(
        (
            address
            for address, node in _iter_nodes_with_address(snapshot.payload)
            if node is snapshot.payload
        ),
        None,
    )
    if payload_root is None or payload_root.path != snapshot.target.path:
        return None
    payload_kind, payload_label = payload_root.path[0]
    if (
        payload_kind.casefold() != snapshot_kind.casefold()
        or not _schedule_root_labels_match(payload_label, snapshot_label)
    ):
        return None

    source = source_operation.source
    snapshot_source = snapshot.source
    if (
        source is None
        or snapshot_source is None
        or not source.statute_id
        or source.statute_id != snapshot_source.statute_id
        or not source.effective
        or source.effective != snapshot_source.effective
        or str(source_operation.group_id or "")
        != str(snapshot.group_id or "")
    ):
        return None

    stamped_payload = dc_replace(
        snapshot.payload,
        attrs={
            **dict(snapshot.payload.attrs),
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        },
    )
    projected = dc_replace(snapshot, payload=stamped_payload)
    return projected, UKTimelineCompleteParentSnapshotBinding(
        effective=source.effective,
        logical_target=source_operation.target,
        physical_target=snapshot.target,
        source_statute_id=source.statute_id,
        group_id=str(source_operation.group_id or ""),
        operation_sequence=source_operation.sequence,
        source_op_id=source_operation.op_id,
        snapshot_op_id=snapshot.op_id,
        root_kind=snapshot_kind,
        root_label=snapshot_label,
    )


def _definition_parent_snapshot_projection(
    source_operation: LegalOperation,
    snapshot: LegalOperation,
) -> tuple[LegalOperation, UKTimelineDefinitionParentSnapshotBinding] | None:
    """Mark one typed definition-list parent snapshot as complete.

    The source selector is the owner of the definition rewrite family.
    Admission also requires the existing Definition-list payload marker and
    proves that every metadata child is typed.  A child deletion additionally
    proves that its named term/label is absent.  This is a timeline projection
    witness only; malformed selectors, wrong target granularity, missing
    payload markers, or untyped children stay on the unresolved path.
    """

    patch = source_operation.text_patch
    rule_tag = next(
        (
            tag
            for tag in source_operation.provenance_tags
            if tag in _UK_DEFINITION_PARENT_SNAPSHOT_RULE_TAGS
        ),
        None,
    )
    if (
        source_operation.action is not StructuralAction.TEXT_PATCH
        or patch is None
        or snapshot.payload is None
        or source_operation.target.root != snapshot.target.root
        or len(source_operation.target.path) != 2
        or source_operation.target.path[-1][0].casefold() != "subsection"
        or snapshot.target.path[-1][0].casefold() != "subsection"
        or rule_tag is None
    ):
        return None

    selector = patch.selector.match_text
    definition_term = ""
    child_label = ""
    selector_family = ""
    requires_absence = False
    if rule_tag.endswith("uk_effect_definition_child_repeal_text_patch"):
        if patch.kind is not TextPatchKindEnum.DELETE:
            return None
        prefix = "TEXT_DEFINITION_CHILD_"
        if not selector.startswith(prefix):
            return None
        selector_parts = selector[len(prefix) :].split(US)
        if len(selector_parts) != 2:
            return None
        kind_and_term, child_label = selector_parts
        child_kind, separator, definition_term = kind_and_term.partition("_")
        definition_term = definition_term.strip()
        child_label = child_label.strip()
        if (
            child_kind.casefold() != "paragraph"
            or not separator
            or not definition_term
            or not child_label
        ):
            return None
        selector_family = "definition_child_delete"
        requires_absence = True
    elif rule_tag.endswith(
        "uk_effect_definition_child_tail_after_anchor_to_end_text_patch"
    ):
        prefix = "TEXT_IN_DEFINITION_CHILD_TAIL" + US
        if not selector.startswith(prefix):
            return None
        selector_parts = selector.split(US)
        if (
            len(selector_parts) != 7
            or selector_parts[0] != "TEXT_IN_DEFINITION_CHILD_TAIL"
            or selector_parts[2].casefold() != "paragraph"
            or selector_parts[4] != "AFTER"
            or selector_parts[6] != "TO_END"
        ):
            return None
        definition_term = selector_parts[1].strip()
        child_label = selector_parts[3].strip()
        if not definition_term or not child_label or not selector_parts[5].strip():
            return None
        selector_family = "definition_child_tail"
    elif rule_tag.endswith("uk_effect_after_definition_text_insertion_patch"):
        prefix = "TEXT_AFTER_DEFINITION_"
        if not selector.startswith(prefix):
            return None
        definition_term = selector[len(prefix) :].strip()
        if not definition_term:
            return None
        selector_family = "definition_anchor_insert"
    else:
        return None

    source_path = tuple(
        (str(kind).strip().casefold(), str(label).strip().casefold())
        for kind, label in source_operation.target.path
    )
    physical_path = tuple(
        (str(kind).strip().casefold(), str(label).strip().casefold())
        for kind, label in snapshot.target.path
    )
    suffix_matches, used_schedule_alias = _physical_snapshot_suffix_matches(
        source_operation,
        snapshot,
        source_path,
        physical_path,
    )
    if not suffix_matches or used_schedule_alias:
        return None

    payload = snapshot.payload
    if (
        str(payload.attrs.get("source_definition_list_class") or "").casefold()
        != "definition"
        or not str(payload.attrs.get("source_definition_list_rule_id") or "").strip()
    ):
        return None

    metadata_children = [
        node
        for _address, node in _iter_nodes_with_address(payload)
        if node.attrs.get("definition_child_label") is not None
    ]
    if not metadata_children or any(
        not str(node.attrs.get("definition_child_label") or "").strip()
        or not str(node.attrs.get("definition_term") or "").strip()
        for node in metadata_children
    ):
        return None
    if requires_absence:
        normalized_term = " ".join(definition_term.casefold().split())
        normalized_label = child_label.casefold()
        if any(
            " ".join(str(node.attrs.get("definition_term") or "").casefold().split())
            == normalized_term
            and str(node.attrs.get("definition_child_label") or "").casefold()
            == normalized_label
            for node in metadata_children
        ):
            return None

    stamped_payload = dc_replace(
        payload,
        attrs={
            **dict(payload.attrs),
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        },
    )
    projected = dc_replace(snapshot, payload=stamped_payload)
    source = source_operation.source
    snapshot_source = snapshot.source
    if (
        source is None
        or snapshot_source is None
        or not source.statute_id
        or source.statute_id != snapshot_source.statute_id
        or not source.effective
        or source.effective != snapshot_source.effective
        or str(source_operation.group_id or "")
        != str(snapshot.group_id or "")
    ):
        return None
    return projected, UKTimelineDefinitionParentSnapshotBinding(
        effective=source.effective,
        logical_target=source_operation.target,
        physical_target=snapshot.target,
        source_statute_id=source.statute_id,
        group_id=str(source_operation.group_id or ""),
        operation_sequence=source_operation.sequence,
        source_op_id=source_operation.op_id,
        snapshot_op_id=snapshot.op_id,
        definition_term=definition_term,
        definition_child_label=child_label,
        selector_family=selector_family,
    )


def _schedule_partition_text_patch_projection(
    source_operation: LegalOperation,
    snapshot: LegalOperation,
) -> tuple[LegalOperation, UKTimelineSchedulePartitionTextPatchBinding] | None:
    """Project one typed text patch through a named schedule ``part``.

    This deliberately does not inspect snapshot text or payload equality.  A
    text patch owns its semantic selector in ``source_operation.text_patch``;
    the replay snapshot contributes only its already-witnessed physical path.
    The exact one-carrier shape prevents a broad schedule snapshot or an
    arbitrary wrapper from becoming a timeline target.
    """

    source = source_operation.source
    snapshot_source = snapshot.source
    source_path = source_operation.target.path
    physical_path = snapshot.target.path
    if (
        source_operation.action is not StructuralAction.TEXT_PATCH
        or source_operation.text_patch is None
        or snapshot.payload is None
        or source is None
        or snapshot_source is None
        or source_operation.target.root != STATUTE_SUPPLEMENTS_ROOT_LABEL
        or snapshot.target.root != STATUTE_SUPPLEMENTS_ROOT_LABEL
        or source_operation.target.special is not None
        or snapshot.target.special is not None
        or not source.statute_id
        or source.statute_id != snapshot_source.statute_id
        or not source.effective
        or source.effective != snapshot_source.effective
        or source_operation.sequence != snapshot.sequence
        or str(source_operation.group_id or "")
        != str(snapshot.group_id or "")
        or not source_path
        or len(physical_path) != len(source_path) + 1
        or (
            snapshot.op_id != source_operation.op_id
            and not snapshot.op_id.endswith("_" + source_operation.op_id)
        )
    ):
        return None

    source_schedule_kind, source_schedule_label = source_path[0]
    physical_schedule_kind, physical_schedule_label = physical_path[0]
    partition_kind, partition_label = physical_path[1]
    if (
        source_schedule_kind.casefold() != "schedule"
        or physical_schedule_kind.casefold() != "schedule"
        or not _schedule_root_labels_match(
            source_schedule_label,
            physical_schedule_label,
        )
        or partition_kind.casefold() != "part"
        or not partition_label.strip()
    ):
        return None
    for source_component, physical_component in zip(
        source_path[1:], physical_path[2:], strict=True
    ):
        if tuple(value.casefold() for value in source_component) != tuple(
            value.casefold() for value in physical_component
        ):
            return None

    projected = dc_replace(
        source_operation,
        op_id=snapshot.op_id,
        target=snapshot.target,
        payload=snapshot.payload,
        witness_rule_id=UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_RULE_ID,
    )
    return projected, UKTimelineSchedulePartitionTextPatchBinding(
        effective=source.effective,
        logical_target=source_operation.target,
        physical_target=snapshot.target,
        source_statute_id=source.statute_id,
        group_id=str(source_operation.group_id or ""),
        operation_sequence=source_operation.sequence,
        source_op_id=source_operation.op_id,
        snapshot_op_id=snapshot.op_id,
        partition_kind=partition_kind,
        partition_label=partition_label,
    )


def _timeline_ops_with_physical_snapshots(
    ops: Sequence[LegalOperation],
    replay_snapshots: Sequence[LegalOperation],
    *,
    composition_observations_out: Optional[list[UKTimelineSnapshotComposition]] = None,
    cross_source_composition_observations_out: Optional[
        list[UKTimelineCrossSourceTextPatchComposition]
    ] = None,
    parent_snapshot_leaf_bindings_out: Optional[
        list[UKTimelineParentSnapshotLeafBinding]
    ] = None,
    anonymous_container_snapshot_bindings_out: Optional[
        list[UKTimelineAnonymousContainerSnapshotBinding]
    ] = None,
    table_column_snapshot_bindings_out: Optional[
        list[UKTimelineTableColumnSnapshotBinding]
    ] = None,
    complete_parent_snapshot_bindings_out: Optional[
        list[UKTimelineCompleteParentSnapshotBinding]
    ] = None,
    definition_parent_snapshot_bindings_out: Optional[
        list[UKTimelineDefinitionParentSnapshotBinding]
    ] = None,
    schedule_partition_text_patch_bindings_out: Optional[
        list[UKTimelineSchedulePartitionTextPatchBinding]
    ] = None,
    schedule_root_alias_bindings_out: Optional[
        list[UKTimelineScheduleRootAliasBinding]
    ] = None,
) -> list[LegalOperation]:
    """Bind timeline projection to one exact replay-owned physical snapshot.

    UK effect rows often address ``section:N`` while the enacted IR stores that
    section below a transparent ``part``/``crossheading`` carrier.  The replay
    executor already records a physical snapshot at the mutation site, with a
    stable witness rule and an op-id suffix naming its source operation.  This
    helper uses that evidence only for the timeline *projection*; it never
    changes the replay operation stream or resolves a target from raw text.

    A snapshot is admitted only when exactly one source operation matches its
    sequence/group/source identity and the snapshot id has that operation's
    exact suffix.  If no unique witness exists, the original operation remains
    in the stream so the invariant probe reports the unresolved address instead
    of silently selecting by list order.
    """
    if not ops or not replay_snapshots:
        return list(ops)

    indexed: dict[tuple[int, str, str], list[tuple[int, LegalOperation]]] = defaultdict(list)
    for index, operation in enumerate(ops):
        source_id = operation.source.statute_id if operation.source is not None else ""
        indexed[(operation.sequence, str(operation.group_id or ""), source_id)].append(
            (index, operation)
        )

    snapshots_by_index: dict[int, list[LegalOperation]] = defaultdict(list)
    for snapshot in replay_snapshots:
        if snapshot.witness_rule_id != UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID:
            continue
        source_id = snapshot.source.statute_id if snapshot.source is not None else ""
        key = (snapshot.sequence, str(snapshot.group_id or ""), source_id)
        candidates = [
            (index, operation)
            for index, operation in indexed.get(key, ())
            if (
                snapshot.op_id == operation.op_id
                or snapshot.op_id.endswith("_" + operation.op_id)
            )
        ]
        if len(candidates) == 1:
            snapshots_by_index[candidates[0][0]].append(snapshot)

    # Keep the source operation beside each projected value.  The association
    # is needed below to prove that two snapshots are fragments of one exact
    # source effect; carrying only the snapshot list would make that grouping
    # an unowned inference from snapshot ids.
    projected_entries: list[_TimelineProjectionEntry] = []
    for index, operation in enumerate(ops):
        candidates = snapshots_by_index.get(index, ())
        if len(candidates) == 1:
            snapshot = next(iter(candidates))
            complete_parent_projection = (
                _complete_schedule_parent_snapshot_projection(operation, snapshot)
            )
            if complete_parent_projection is not None:
                projected_operation, binding = complete_parent_projection
                projected_entries.append(
                    _TimelineProjectionEntry(
                        source_operation=operation,
                        projected_operation=projected_operation,
                        admitted_snapshot=True,
                    )
                )
                if complete_parent_snapshot_bindings_out is not None:
                    complete_parent_snapshot_bindings_out.append(binding)
                if (
                    schedule_root_alias_bindings_out is not None
                    and operation.target.path[0][1]
                    != snapshot.target.path[0][1]
                ):
                    schedule_root_alias_bindings_out.append(
                        UKTimelineScheduleRootAliasBinding(
                            effective=operation.source.effective
                            if operation.source is not None
                            else "",
                            logical_target=operation.target,
                            physical_target=snapshot.target,
                            source_statute_id=operation.source.statute_id
                            if operation.source is not None
                            else "",
                            group_id=str(operation.group_id or ""),
                            operation_sequence=operation.sequence,
                            source_op_id=operation.op_id,
                            snapshot_op_id=snapshot.op_id,
                            logical_schedule_label=operation.target.path[0][1],
                            physical_schedule_label=snapshot.target.path[0][1],
                        )
                )
                continue
            definition_parent_projection = _definition_parent_snapshot_projection(
                operation,
                snapshot,
            )
            if definition_parent_projection is not None:
                projected_operation, binding = definition_parent_projection
                projected_entries.append(
                    _TimelineProjectionEntry(
                        source_operation=operation,
                        projected_operation=projected_operation,
                        admitted_snapshot=True,
                    )
                )
                if definition_parent_snapshot_bindings_out is not None:
                    definition_parent_snapshot_bindings_out.append(binding)
                continue
            schedule_partition_text_patch_projection = (
                _schedule_partition_text_patch_projection(operation, snapshot)
            )
            if schedule_partition_text_patch_projection is not None:
                projected_operation, binding = schedule_partition_text_patch_projection
                projected_entries.append(
                    _TimelineProjectionEntry(
                        source_operation=operation,
                        projected_operation=projected_operation,
                        admitted_snapshot=True,
                    )
                )
                if schedule_partition_text_patch_bindings_out is not None:
                    schedule_partition_text_patch_bindings_out.append(binding)
                if (
                    schedule_root_alias_bindings_out is not None
                    and operation.target.path[0][1].casefold()
                    != snapshot.target.path[0][1].casefold()
                ):
                    schedule_root_alias_bindings_out.append(
                        UKTimelineScheduleRootAliasBinding(
                            effective=binding.effective,
                            logical_target=operation.target,
                            physical_target=snapshot.target,
                            source_statute_id=binding.source_statute_id,
                            group_id=binding.group_id,
                            operation_sequence=operation.sequence,
                            source_op_id=operation.op_id,
                            snapshot_op_id=snapshot.op_id,
                            logical_schedule_label=operation.target.path[0][1],
                            physical_schedule_label=snapshot.target.path[0][1],
                        )
                    )
                continue
            # Admit only an exact *leaf* binding: the physical path must be a
            # strict wrapper extension whose suffix is the source path.  A
            # wrapper-root snapshot (for example ``part:PART I``) is too broad
            # to stand in for a section operation and stays on the source op.
            source_path = tuple(
                (str(kind).strip().casefold(), str(label).strip().casefold())
                for kind, label in operation.target.path
            )
            physical_path = tuple(
                (str(kind).strip().casefold(), str(label).strip().casefold())
                for kind, label in snapshot.target.path
            )
            suffix_matches, used_schedule_alias = _physical_snapshot_suffix_matches(
                operation,
                snapshot,
                source_path,
                physical_path,
            )
            if suffix_matches:
                projected_entries.append(
                    _TimelineProjectionEntry(
                        source_operation=operation,
                        projected_operation=snapshot,
                        admitted_snapshot=True,
                    )
                )
                if used_schedule_alias and schedule_root_alias_bindings_out is not None:
                    source = operation.source
                    snapshot_source = snapshot.source
                    if (
                        source is not None
                        and snapshot_source is not None
                        and source.statute_id == snapshot_source.statute_id
                        and source.effective
                        and operation.target.path
                        and snapshot.target.path
                    ):
                        schedule_root_alias_bindings_out.append(
                            UKTimelineScheduleRootAliasBinding(
                                effective=source.effective,
                                logical_target=operation.target,
                                physical_target=snapshot.target,
                                source_statute_id=source.statute_id,
                                group_id=str(operation.group_id or ""),
                                operation_sequence=operation.sequence,
                                source_op_id=operation.op_id,
                                snapshot_op_id=snapshot.op_id,
                                logical_schedule_label=operation.target.path[0][1],
                                physical_schedule_label=snapshot.target.path[0][1],
                            )
                        )
                continue
            table_column_projection = _table_column_snapshot_projection(
                operation,
                snapshot,
            )
            if table_column_projection is not None:
                projected_operation, binding = table_column_projection
                projected_entries.append(
                    _TimelineProjectionEntry(
                        source_operation=operation,
                        projected_operation=projected_operation,
                        admitted_snapshot=True,
                    )
                )
                if table_column_snapshot_bindings_out is not None:
                    table_column_snapshot_bindings_out.append(binding)
                continue
            anonymous_container_projection = (
                _anonymous_container_snapshot_projection(operation, snapshot)
            )
            if anonymous_container_projection is not None:
                projected_operation, binding = anonymous_container_projection
                projected_entries.append(
                    _TimelineProjectionEntry(
                        source_operation=operation,
                        projected_operation=projected_operation,
                        admitted_snapshot=True,
                    )
                )
                if anonymous_container_snapshot_bindings_out is not None:
                    anonymous_container_snapshot_bindings_out.append(binding)
                continue
            parent_projection = _parent_snapshot_leaf_projection(
                operation,
                snapshot,
            )
            if parent_projection is not None:
                projected_operation, binding = parent_projection
                projected_entries.append(
                    _TimelineProjectionEntry(
                        source_operation=operation,
                        projected_operation=projected_operation,
                        admitted_snapshot=True,
                    )
                )
                if parent_snapshot_leaf_bindings_out is not None:
                    parent_snapshot_leaf_bindings_out.append(binding)
                continue
        projected_entries.append(
            _TimelineProjectionEntry(
                source_operation=operation,
                projected_operation=operation,
                admitted_snapshot=False,
            )
        )

    projected: list[LegalOperation] = []
    composition_states: dict[
        _SnapshotCompositionKey, _SnapshotCompositionState
    ] = {}
    cross_source_states: dict[
        tuple[str, LegalAddress], _CrossSourceSnapshotCompositionState
    ] = {}

    def _effect_identity(
        operation: LegalOperation,
    ) -> _SnapshotCompositionIdentity | None:
        source = operation.source
        group_id = str(operation.group_id or "")
        if source is None or not source.statute_id or not group_id or not source.effective:
            return None
        return _SnapshotCompositionIdentity(
            source_statute_id=source.statute_id,
            group_id=group_id,
            effective=source.effective,
            operation_sequence=operation.sequence,
        )

    for entry in projected_entries:
        source_operation = entry.source_operation
        projected_operation = entry.projected_operation
        admitted_snapshot = entry.admitted_snapshot
        if not admitted_snapshot:
            # An unresolved physical binding is a proof boundary.  Do not let
            # a later snapshot for the same effect compose across that gap.
            identity = _effect_identity(source_operation)
            if identity is not None:
                composition_states = {
                    key: state
                    for key, state in composition_states.items()
                    if not (
                        key.source_statute_id == identity.source_statute_id
                        and key.group_id == identity.group_id
                        and key.effective == identity.effective
                        and key.operation_sequence == identity.operation_sequence
                    )
                }
            source = source_operation.source
            if source is not None and source.effective:
                cross_source_states = {
                    key: state
                    for key, state in cross_source_states.items()
                    if not (
                        key[0] == source.effective
                        and state.source_operation.target == source_operation.target
                    )
                }
            projected.append(projected_operation)
            continue

        source = source_operation.source
        snapshot_source = projected_operation.source
        group_id = str(source_operation.group_id or "")
        if (
            source is None
            or snapshot_source is None
            or not source.statute_id
            or source.statute_id != snapshot_source.statute_id
            or source.effective == ""
            or source.effective != snapshot_source.effective
            or not group_id
        ):
            projected.append(projected_operation)
            continue

        key = _SnapshotCompositionKey(
            source_statute_id=source.statute_id,
            group_id=group_id,
            effective=source.effective,
            operation_sequence=source_operation.sequence,
            physical_target=projected_operation.target,
        )
        prior = composition_states.get(key)
        if prior is None:
            composition_states[key] = _SnapshotCompositionState(
                output_index=len(projected),
                source_op_id=source_operation.op_id,
                snapshot_op_id=projected_operation.op_id,
            )
            projected.append(projected_operation)
            projected_output_index = len(projected) - 1
            appended_new_snapshot = True
        else:
            # Keep the final replay-owned snapshot at the first fragment's
            # stable position. Same-effect fragments share an explicit source
            # group and sequence, so this is composition at one legal instant,
            # not a choice between independently ordered versions.
            projected[prior.output_index] = projected_operation
            projected_output_index = prior.output_index
            appended_new_snapshot = False
            if composition_observations_out is not None:
                composition_observations_out.append(
                    UKTimelineSnapshotComposition(
                        source_statute_id=source.statute_id,
                        group_id=group_id,
                        effective=source.effective,
                        operation_sequence=source_operation.sequence,
                        physical_target=projected_operation.target,
                        source_op_ids=(prior.source_op_id, source_operation.op_id),
                        snapshot_op_ids=(
                            prior.snapshot_op_id,
                            projected_operation.op_id,
                        ),
                        retained_snapshot_op_id=projected_operation.op_id,
                    )
                )
            composition_states[key] = _SnapshotCompositionState(
                output_index=prior.output_index,
                source_op_id=source_operation.op_id,
                snapshot_op_id=projected_operation.op_id,
            )

        cross_key = (source.effective, projected_operation.target)
        prior_cross = cross_source_states.get(cross_key)
        patch = source_operation.text_patch
        prior_source = (
            prior_cross.source_operation.source if prior_cross is not None else None
        )
        same_sequence_conflict = (
            prior_cross is not None
            and source_operation.sequence == prior_cross.source_operation.sequence
            and (
                prior_source is None
                or prior_source.statute_id != source.statute_id
                or str(prior_cross.source_operation.group_id or "") != group_id
            )
        )
        if same_sequence_conflict and prior_cross is not None:
            # Equal-sequence distinct effects have no typed precedence. Keep
            # the ambiguity visible and prevent a later patch from selecting
            # whichever equal-sequence row happened to be visited last.
            cross_source_states[cross_key] = _CrossSourceSnapshotCompositionState(
                output_index=projected_output_index,
                source_operation=source_operation,
                projected_operation=projected_operation,
                ambiguous=True,
            )
            prior_cross = cross_source_states[cross_key]
            prior_source = source_operation.source
        can_compose_cross_source = (
            prior_cross is not None
            and not prior_cross.ambiguous
            and prior_source is not None
            and prior_source.statute_id
            and prior_source.statute_id != source.statute_id
            and prior_cross.source_operation.target == source_operation.target
            and source_operation.sequence > prior_cross.source_operation.sequence
            and source_operation.action is StructuralAction.TEXT_PATCH
            and patch is not None
            and patch.kind is TextPatchKindEnum.REPLACE
            and prior_cross.projected_operation.payload is not None
            and projected_operation.payload is not None
            and patch.selector.match_text
            in irnode_to_text(prior_cross.projected_operation.payload)
            and patch.replacement is not None
            and patch.replacement in irnode_to_text(projected_operation.payload)
        )
        if can_compose_cross_source:
            assert prior_cross is not None
            assert prior_source is not None
            assert patch is not None
            if appended_new_snapshot:
                projected.pop()
            retained_action = projected_operation.action
            action_family_rule_id = ""
            if (
                prior_cross.projected_operation.action is StructuralAction.INSERT
                and projected_operation.action is StructuralAction.REPLACE
            ):
                # A same-effective cross-source patch may collapse an INSERT
                # snapshot into its final payload. Preserve the prior INSERT
                # family so a target absent from the base timeline remains an
                # admitted new provision rather than becoming a missing-target
                # REPLACE. The exact preimage/replacement witness above still
                # governs composition; this only conserves the timeline action
                # family at the projection waist.
                projected_operation = dc_replace(
                    projected_operation,
                    action=StructuralAction.INSERT,
                )
                retained_action = StructuralAction.INSERT
                action_family_rule_id = (
                    UK_TIMELINE_CROSS_SOURCE_INSERT_ACTION_FAMILY_RULE_ID
                )
            projected[prior_cross.output_index] = projected_operation
            projected_output_index = prior_cross.output_index
            if cross_source_composition_observations_out is not None:
                cross_source_composition_observations_out.append(
                    UKTimelineCrossSourceTextPatchComposition(
                        effective=source.effective,
                        physical_target=projected_operation.target,
                        logical_target=source_operation.target,
                        prior_source_statute_id=prior_source.statute_id,
                        patch_source_statute_id=source.statute_id,
                        prior_group_id=str(
                            prior_cross.source_operation.group_id or ""
                        ),
                        patch_group_id=group_id,
                        prior_operation_sequence=prior_cross.source_operation.sequence,
                        patch_operation_sequence=source_operation.sequence,
                        prior_source_op_id=prior_cross.source_operation.op_id,
                        patch_source_op_id=source_operation.op_id,
                        prior_snapshot_op_id=prior_cross.projected_operation.op_id,
                        patch_snapshot_op_id=projected_operation.op_id,
                        match_text=patch.selector.match_text,
                        replacement=patch.replacement,
                        retained_action=retained_action,
                        action_family_rule_id=action_family_rule_id,
                    )
                )

        # The most recent admitted snapshot is the only candidate a following
        # patch may consume. If input is not sequence-ordered, retain the
        # higher-sequence witness rather than letting iteration order invent a
        # precedence relation.
        if (
            prior_cross is None
            or source_operation.sequence >= prior_cross.source_operation.sequence
        ):
            cross_source_states[cross_key] = _CrossSourceSnapshotCompositionState(
                output_index=projected_output_index,
                source_operation=source_operation,
                projected_operation=projected_operation,
                ambiguous=(
                    prior_cross.ambiguous
                    if prior_cross is not None
                    and source_operation.sequence == prior_cross.source_operation.sequence
                    else False
                ),
            )
    return projected


def probe_uk_timeline_invariants(
    base_ir: Optional[IRStatute],
    ops: Optional[Sequence[LegalOperation]],
    *,
    adjudications_out: Optional[list[CompileAdjudication]] = None,
    source_statute: str = "",
    pit_date: str = "",
    materialized_ir: Optional[IRStatute] = None,
    migration_events: Optional[Sequence[MigrationEvent]] = None,
    replay_snapshots: Optional[Sequence[LegalOperation]] = None,
) -> List[TimelineInvariantViolation]:
    """Run the timeline-invariants probe, appending a non-blocking
    ``CompileAdjudication`` per ``TimelineInvariantViolation``.

    See the module docstring for the composition details (compile_timelines
    issue_sink=None deduplication + pit_date resolution + pit_date_
    unavailable skip) — these are preserved unchanged from the pre-migration
    ``74d7c552`` / ``d36a47f2`` / ``7deef9da`` implementations.
    """
    if not probe_env_enabled(_PROBE_SPEC.env_flag):
        return []
    if base_ir is None or not ops:
        return []
    statute_id = str(source_statute or base_ir.statute_id or "")
    # Timelines are compiled from the enacted base plus accepted operations,
    # but replay consistency must be checked against the materialized PIT tree.
    # The old UK wire passed ``base_ir`` to both sides, which made every active
    # inserted provision look like ``timeline_without_ir`` even when replay had
    # landed it.  Keep the base as the backwards-compatible default for direct
    # probe callers; production folds pass the replayed IR explicitly.
    materialized = materialized_ir if materialized_ir is not None else base_ir
    if not pit_date:
        metadata = base_ir.metadata or {}
        pit_date = str(
            metadata.get("pit_date")
            or metadata.get("effective_date")
            or metadata.get("enacted_date")
            or ""
        )
    if not pit_date:
        if adjudications_out is not None:
            adjudications_out.append(
                make_probe_skip_adjudication(
                    _PROBE_SPEC,
                    statute_id=statute_id,
                    reason=(
                        "pit_date_unavailable: base_ir.metadata carries no "
                        "pit_date / effective_date / enacted_date AND the "
                        "caller did not supply an explicit pit_date argument; "
                        "check_all_timeline_invariants_typed requires a "
                        "non-empty as_of to select versions. Fix: invoke "
                        "lawvm uk-replay with --pit-date YYYY-MM-DD."
                    ),
                )
            )
        return []
    try:
        composition_observations: list[UKTimelineSnapshotComposition] = []
        cross_source_composition_observations: list[
            UKTimelineCrossSourceTextPatchComposition
        ] = []
        parent_snapshot_leaf_bindings: list[UKTimelineParentSnapshotLeafBinding] = []
        anonymous_container_snapshot_bindings: list[
            UKTimelineAnonymousContainerSnapshotBinding
        ] = []
        table_column_snapshot_bindings: list[
            UKTimelineTableColumnSnapshotBinding
        ] = []
        complete_parent_snapshot_bindings: list[
            UKTimelineCompleteParentSnapshotBinding
        ] = []
        definition_parent_snapshot_bindings: list[
            UKTimelineDefinitionParentSnapshotBinding
        ] = []
        schedule_partition_text_patch_bindings: list[
            UKTimelineSchedulePartitionTextPatchBinding
        ] = []
        schedule_root_alias_bindings: list[UKTimelineScheduleRootAliasBinding] = []
        timeline_ops = _timeline_ops_with_physical_snapshots(
            ops,
            tuple(replay_snapshots or ()),
            composition_observations_out=composition_observations,
            cross_source_composition_observations_out=(
                cross_source_composition_observations
            ),
            parent_snapshot_leaf_bindings_out=parent_snapshot_leaf_bindings,
            anonymous_container_snapshot_bindings_out=(
                anonymous_container_snapshot_bindings
            ),
            table_column_snapshot_bindings_out=table_column_snapshot_bindings,
            complete_parent_snapshot_bindings_out=complete_parent_snapshot_bindings,
            definition_parent_snapshot_bindings_out=definition_parent_snapshot_bindings,
            schedule_partition_text_patch_bindings_out=(
                schedule_partition_text_patch_bindings
            ),
            schedule_root_alias_bindings_out=schedule_root_alias_bindings,
        )
        normative_table_geometry_observations = (
            _uk_normative_table_geometry_observations(
                base_ir,
                materialized,
                ops,
                tuple(replay_snapshots or ()),
                tuple(table_column_snapshot_bindings),
            )
            if materialized_ir is not None
            else ()
        )
        if adjudications_out is not None:
            for observation in normative_table_geometry_observations:
                before_complete = observation.before_check.complete
                after_complete = observation.after_check.complete
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_KIND,
                        message=(
                            "UK timeline probe independently checked the bounded "
                            "normative-table geometry before and after a typed "
                            "table-column insertion; the result is observation-only."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": observation.rule_id,
                            "family": "normative_table_geometry",
                            "reason_code": (
                                "geometry_checked"
                                if before_complete and after_complete
                                else "geometry_unavailable"
                            ),
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "table_id": observation.subject,
                            "operation_id": observation.operation_id,
                            "operation_sequence": observation.operation_sequence,
                            "effective": observation.effective,
                            "snapshot_id": observation.snapshot_id,
                            "before_state_witness": observation.before_state_witness,
                            "before_root": observation.before_root,
                            "after_root": observation.after_root,
                            "before_coordinate_count": observation.before_coordinate_count,
                            "after_coordinate_count": observation.after_coordinate_count,
                            "before_complete": before_complete,
                            "after_complete": after_complete,
                            "before_issues": tuple(
                                f"{item.reason_code}:{item.detail}"
                                for item in observation.before_check.issues
                            ),
                            "after_issues": tuple(
                                f"{item.reason_code}:{item.detail}"
                                for item in observation.after_check.issues
                            ),
                            "replay_authorized": False,
                            "authorizes_mutation": False,
                        },
                    )
                )
        if adjudications_out is not None:
            for composition in composition_observations:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_SNAPSHOT_COMPOSITION_KIND,
                        message=(
                            "UK timeline projection composed sequential physical "
                            "snapshots from one source effect; the retained final "
                            "snapshot is the state at the effect's effective instant."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": composition.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": "same_effect_snapshot_composed",
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "source_statute_id": composition.source_statute_id,
                            "group_id": composition.group_id,
                            "effective": composition.effective,
                            "operation_sequence": composition.operation_sequence,
                            "physical_target": str(composition.physical_target),
                            "source_op_ids": composition.source_op_ids,
                            "snapshot_op_ids": composition.snapshot_op_ids,
                            "retained_snapshot_op_id": (
                                composition.retained_snapshot_op_id
                            ),
                        },
                    )
                )
            for composition in cross_source_composition_observations:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_CROSS_SOURCE_TEXT_PATCH_COMPOSITION_KIND,
                        message=(
                            "UK timeline projection composed a later cross-source "
                            "text patch with the immediately preceding physical "
                            "snapshot after an exact typed preimage witness."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": composition.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": (
                                "cross_source_text_patch_snapshot_composed"
                            ),
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "effective": composition.effective,
                            "physical_target": str(composition.physical_target),
                            "logical_target": str(composition.logical_target),
                            "prior_source_statute_id": (
                                composition.prior_source_statute_id
                            ),
                            "patch_source_statute_id": (
                                composition.patch_source_statute_id
                            ),
                            "prior_group_id": composition.prior_group_id,
                            "patch_group_id": composition.patch_group_id,
                            "prior_operation_sequence": (
                                composition.prior_operation_sequence
                            ),
                            "patch_operation_sequence": (
                                composition.patch_operation_sequence
                            ),
                            "prior_source_op_id": composition.prior_source_op_id,
                            "patch_source_op_id": composition.patch_source_op_id,
                            "prior_snapshot_op_id": composition.prior_snapshot_op_id,
                            "patch_snapshot_op_id": composition.patch_snapshot_op_id,
                            "match_text": composition.match_text,
                            "replacement": composition.replacement,
                            "retained_action": composition.retained_action.value,
                            "action_family_rule_id": composition.action_family_rule_id,
                        },
                    )
                )
            for binding in parent_snapshot_leaf_bindings:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_PARENT_SNAPSHOT_LEAF_BINDING_KIND,
                        message=(
                            "UK timeline projection bound a source payload leaf "
                            "to the unique matching node in a replay-owned parent "
                            "or named-carrier snapshot; the physical CoW path "
                            "remains evidence only."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": binding.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": "parent_snapshot_leaf_bound",
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "effective": binding.effective,
                            "logical_target": str(binding.logical_target),
                            "physical_target": str(binding.physical_target),
                            "source_statute_id": binding.source_statute_id,
                            "group_id": binding.group_id,
                            "operation_sequence": binding.operation_sequence,
                            "source_op_id": binding.source_op_id,
                            "snapshot_op_id": binding.snapshot_op_id,
                            "leaf_eid": binding.leaf_eid,
                        },
                    )
                )
            for binding in anonymous_container_snapshot_bindings:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_KIND,
                        message=(
                            "UK timeline projection bound an exact anonymous "
                            "payload to its unique named replay snapshot "
                            "container; the enclosing state refresh is "
                            "projection-only evidence."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": binding.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": "anonymous_container_snapshot_bound",
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "effective": binding.effective,
                            "logical_target": str(binding.logical_target),
                            "physical_target": str(binding.physical_target),
                            "source_statute_id": binding.source_statute_id,
                            "group_id": binding.group_id,
                            "operation_sequence": binding.operation_sequence,
                            "source_op_id": binding.source_op_id,
                            "snapshot_op_id": binding.snapshot_op_id,
                            "payload_kind": binding.payload_kind,
                            "container_kind": binding.container_kind,
                            "container_label": binding.container_label,
                        },
                    )
                )
            for binding in table_column_snapshot_bindings:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_KIND,
                        message=(
                            "UK timeline projection bound a source-owned table "
                            "column to the unique named replay snapshot after "
                            "typed geometry and row-alignment validation; the "
                            "projection is observation-only."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": binding.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": "table_column_snapshot_bound",
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "effective": binding.effective,
                            "logical_target": str(binding.logical_target),
                            "physical_target": str(binding.physical_target),
                            "source_statute_id": binding.source_statute_id,
                            "group_id": binding.group_id,
                            "operation_sequence": binding.operation_sequence,
                            "source_op_id": binding.source_op_id,
                            "snapshot_op_id": binding.snapshot_op_id,
                            "after_column_index": binding.after_column_index,
                            "before_column_index": binding.before_column_index,
                            "payload_row_count": binding.payload_row_count,
                            "inserted_row_count": binding.inserted_row_count,
                            "adjusted_span_row_count": binding.adjusted_span_row_count,
                        },
                    )
                )
            for binding in complete_parent_snapshot_bindings:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_COMPLETE_PARENT_SNAPSHOT_BINDING_KIND,
                        message=(
                            "UK timeline projection marked an exact supplements-root "
                            "schedule replacement snapshot complete; older direct "
                            "schedule descendants omitted by that payload are "
                            "owned negative space under the typed parent snapshot."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": binding.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": "complete_parent_snapshot_bound",
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "effective": binding.effective,
                            "logical_target": str(binding.logical_target),
                            "physical_target": str(binding.physical_target),
                            "source_statute_id": binding.source_statute_id,
                            "group_id": binding.group_id,
                            "operation_sequence": binding.operation_sequence,
                            "source_op_id": binding.source_op_id,
                            "snapshot_op_id": binding.snapshot_op_id,
                            "root_kind": binding.root_kind,
                            "root_label": binding.root_label,
                        },
                    )
                )
            for binding in definition_parent_snapshot_bindings:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_KIND,
                        message=(
                            "UK timeline projection marked a typed definition-list "
                            "rewrite snapshot complete after proving its selector "
                            "family and replay-owned Definition payload."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": binding.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": "definition_parent_snapshot_bound",
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "effective": binding.effective,
                            "logical_target": str(binding.logical_target),
                            "physical_target": str(binding.physical_target),
                            "source_statute_id": binding.source_statute_id,
                            "group_id": binding.group_id,
                            "operation_sequence": binding.operation_sequence,
                            "source_op_id": binding.source_op_id,
                            "snapshot_op_id": binding.snapshot_op_id,
                            "definition_term": binding.definition_term,
                            "definition_child_label": binding.definition_child_label,
                            "selector_family": binding.selector_family,
                        },
                    )
                )
            for binding in schedule_partition_text_patch_bindings:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_KIND,
                        message=(
                            "UK timeline projection bound a typed text patch "
                            "through one named schedule-part carrier; the source "
                            "selector and TEXT_PATCH action remain authoritative "
                            "while the physical carrier path is observation-only."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": binding.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": (
                                "schedule_partition_text_patch_bound"
                            ),
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "effective": binding.effective,
                            "logical_target": str(binding.logical_target),
                            "physical_target": str(binding.physical_target),
                            "source_statute_id": binding.source_statute_id,
                            "group_id": binding.group_id,
                            "operation_sequence": binding.operation_sequence,
                            "source_op_id": binding.source_op_id,
                            "snapshot_op_id": binding.snapshot_op_id,
                            "partition_kind": binding.partition_kind,
                            "partition_label": binding.partition_label,
                        },
                    )
                )
            for binding in schedule_root_alias_bindings:
                adjudications_out.append(
                    CompileAdjudication(
                        kind=UK_TIMELINE_SCHEDULE_ROOT_ALIAS_KIND,
                        message=(
                            "UK timeline projection matched a source-facing "
                            "numeric schedule root to the replay-owned "
                            "presentation-prefixed root on the same supplements "
                            "compartment."
                        ),
                        source_statute=statute_id,
                        blocking=False,
                        phase="replay_products",
                        detail={
                            "rule_id": binding.rule_id,
                            "family": "timeline_invariants",
                            "reason_code": "schedule_root_label_alias",
                            "probe_mode": "observation_only",
                            "strict_disposition": "record",
                            "owner_phase": "replay_invariants",
                            "effective": binding.effective,
                            "logical_target": str(binding.logical_target),
                            "physical_target": str(binding.physical_target),
                            "source_statute_id": binding.source_statute_id,
                            "group_id": binding.group_id,
                            "operation_sequence": binding.operation_sequence,
                            "source_op_id": binding.source_op_id,
                            "snapshot_op_id": binding.snapshot_op_id,
                            "logical_schedule_label": binding.logical_schedule_label,
                            "physical_schedule_label": binding.physical_schedule_label,
                        },
                    )
                )
        temporal_events = _uk_temporal_events_from_ops(
            timeline_ops,
            target_statute=statute_id,
        )
        timelines: Timelines = compile_timelines(
            base_ir,
            timeline_ops,
            temporal_events=temporal_events,
            migration_events=tuple(migration_events or ()),
            issue_sink=None,
            authorizations=(),
        )
        violations: List[TimelineInvariantViolation] = (
            check_all_timeline_invariants_typed(
                materialized,
                timelines,
                pit_date,
                families=None,
            )
        )
    # lawvm-failloud: probe failure emits a typed make_probe_skip_adjudication.
    except Exception as exc:  # noqa: BLE001 — fail-loud-as-no-op, never strict
        if adjudications_out is not None:
            adjudications_out.append(
                make_probe_skip_adjudication(
                    _PROBE_SPEC,
                    statute_id=statute_id,
                    reason=(
                        f"probe_unexpected_error: "
                        f"{exc.__class__.__name__}: {exc!r}"
                    ),
                )
            )
        return []
    if not violations:
        return []
    for violation in violations:
        violation_detail = detail_mapping_to_json_safe_dict(violation.detail)
        adjudication = make_probe_observed_adjudication(
            _PROBE_SPEC,
            statute_id=statute_id,
            message=(
                "UK replay fold exit: a timeline invariant is breached for "
                f"the materialized IRStatute at pit_date={pit_date or '<empty>'}. "
                "Per check_all_timeline_invariants_typed (FI's C3 evidence "
                "wiring). Emitted observably; strict enforcement stays multi-"
                "session pending a UK strict_profile lane."
            ),
            extra_detail={
                "reason_code": "timeline_invariant_violation_observed",
                "audit_kind": str(violation.kind),
                "section_label": str(violation.section_label),
                "address_path": str(violation.address_path),
                "audit_message": str(violation.message),
                "violation_detail": violation_detail,
                "pit_date": str(pit_date or ""),
            },
        )
        if adjudications_out is not None:
            adjudications_out.append(adjudication)
    return violations


__all__ = [
    "UK_TIMELINE_INVARIANTS_KIND",
    "UK_TIMELINE_SNAPSHOT_COMPOSITION_KIND",
    "UK_TIMELINE_SNAPSHOT_COMPOSITION_RULE_ID",
    "UK_TIMELINE_CROSS_SOURCE_TEXT_PATCH_COMPOSITION_KIND",
    "UK_TIMELINE_CROSS_SOURCE_TEXT_PATCH_COMPOSITION_RULE_ID",
    "UK_TIMELINE_CROSS_SOURCE_INSERT_ACTION_FAMILY_RULE_ID",
    "UK_TIMELINE_PARENT_SNAPSHOT_LEAF_BINDING_KIND",
    "UK_TIMELINE_PARENT_SNAPSHOT_LEAF_BINDING_RULE_ID",
    "UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_KIND",
    "UK_TIMELINE_ANONYMOUS_CONTAINER_SNAPSHOT_BINDING_RULE_ID",
    "UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_KIND",
    "UK_TIMELINE_TABLE_COLUMN_SNAPSHOT_BINDING_RULE_ID",
    "UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_KIND",
    "UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_RULE_ID",
    "UK_TIMELINE_COMPLETE_PARENT_SNAPSHOT_BINDING_KIND",
    "UK_TIMELINE_COMPLETE_PARENT_SNAPSHOT_BINDING_RULE_ID",
    "UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_KIND",
    "UK_TIMELINE_DEFINITION_PARENT_SNAPSHOT_BINDING_RULE_ID",
    "UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_KIND",
    "UK_TIMELINE_SCHEDULE_PARTITION_TEXT_PATCH_BINDING_RULE_ID",
    "UK_TIMELINE_SCHEDULE_ROOT_LEGACY_TARGET_BOUND_RULE_ID",
    "UKTimelineSnapshotComposition",
    "UKTimelineCrossSourceTextPatchComposition",
    "UKTimelineParentSnapshotLeafBinding",
    "UKTimelineAnonymousContainerSnapshotBinding",
    "UKTimelineTableColumnSnapshotBinding",
    "UKNormativeTableGeometryTransition",
    "_uk_normative_table_geometry_observations",
    "UKTimelineCompleteParentSnapshotBinding",
    "UKTimelineDefinitionParentSnapshotBinding",
    "UKTimelineSchedulePartitionTextPatchBinding",
    "_timeline_ops_with_physical_snapshots",
    "probe_uk_timeline_invariants",
]
