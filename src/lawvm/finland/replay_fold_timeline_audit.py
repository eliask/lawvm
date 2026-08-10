"""Observation-only audit for replay-fold/timeline authority disagreement.

This module must never mint timeline authority from the replay fold.  The fold
is a legal-state product, not a source witness, and comparing it with a later
timeline projection can only identify an unresolved authority seam.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, cast

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
)
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.temporal import TemporalEvent
from lawvm.core.timeline import compile_timelines, select_active_version_ex
from lawvm.core.timeline_lineage import prefix_migration_event_signatures
from lawvm.core.timeline_results import TimelineIssue

FI_REPLAY_FOLD_TIMELINE_AUTHORITY_AUDIT_RULE_ID = (
    "fi.replay.fold_timeline_authority_audit"
)
_FI_EXACT_RECOVERY_PROJECTION_WITNESS_RULE_ID = (
    "fi.timeline.exact_subparagraph_recovery_projection.v1"
)
_FI_EXACT_ITEM_PROJECTION_WITNESS_RULE_ID = (
    "fi.timeline.exact_item_node_projection.v1"
)

_BACKFILL_STRUCTURAL_KINDS = frozenset(
    {
        IRNodeKind.SECTION,
    }
)


@dataclass(frozen=True, slots=True)
class FoldTimelineAuthorityResidual:
    """One observed fold/timeline disagreement lacking execution authority."""

    address: str
    source_statute: str
    effective: str
    reason_code: str
    witness_rule_id: str = FI_REPLAY_FOLD_TIMELINE_AUTHORITY_AUDIT_RULE_ID


@dataclass(frozen=True, slots=True)
class FoldTimelineAuthorityAudit:
    """Authority residuals plus the unchanged timelines audited."""

    residuals: tuple[FoldTimelineAuthorityResidual, ...]
    raw_timelines: dict[LegalAddress, ProvisionTimeline]
    rekeyed_timelines: dict[LegalAddress, ProvisionTimeline]
    timeline_issues: tuple[TimelineIssue, ...] = ()


def _content_is_repeal_placeholder(node: IRNode) -> bool:
    return node.attrs.get("lawvm_repeal_placeholder") == "1"


def _normalized_node_text(node: IRNode) -> str:
    return " ".join(irnode_to_text(node).split())


def _section_outline(node: IRNode) -> tuple[tuple[str, str], ...]:
    outline: list[tuple[str, str]] = []

    def visit(current: IRNode) -> None:
        if current.kind in {
            IRNodeKind.SUBSECTION,
            IRNodeKind.PARAGRAPH,
            IRNodeKind.ITEM,
            IRNodeKind.SUBPARAGRAPH,
            IRNodeKind.HEADING,
        }:
            outline.append((current.kind.value, current.label or ""))
        for child in current.children:
            visit(child)

    visit(node)
    return tuple(outline)


def _node_content_matches(left: IRNode, right: IRNode) -> bool:
    return (
        _normalized_node_text(left) == _normalized_node_text(right)
        and _section_outline(left) == _section_outline(right)
    )


def _remove_normalized_text_once(text: str, needle: str) -> str:
    index = text.find(needle)
    if index < 0:
        return text
    return " ".join((text[:index] + " " + text[index + len(needle) :]).split())


def _fold_parent_text_is_conserved_after_missing_descendants(
    *,
    parent_text: str,
    fold_text: str,
    missing_descendant_texts: tuple[str, ...],
) -> bool:
    if not missing_descendant_texts:
        return False
    remaining_fold_text = fold_text
    for descendant_text in sorted(missing_descendant_texts, key=len, reverse=True):
        remaining_fold_text = _remove_normalized_text_once(
            remaining_fold_text,
            descendant_text,
        )
    return remaining_fold_text == parent_text or parent_text in remaining_fold_text


def _provision_roots(ir: IRNode) -> tuple[IRNode, ...]:
    if (
        len(ir.children) == 1
        and ir.children[0].kind is IRNodeKind.HCONTAINER
        and ir.children[0].attrs.get("name") == "statuteProvisionsWrapper"
    ):
        return ir.children[0].children
    return ir.children


def _iter_fold_section_nodes(
    node: IRNode,
    path: tuple[tuple[str, str], ...] = (),
) -> Iterator[tuple[tuple[tuple[str, str], ...], IRNode]]:
    if node.kind in {IRNodeKind.PART, IRNodeKind.CHAPTER} and node.label:
        path = path + ((node.kind.value, node.label),)
        child_kinds = {IRNodeKind.PART, IRNodeKind.CHAPTER, IRNodeKind.SECTION}
        for child in node.children:
            if child.kind in child_kinds:
                yield from _iter_fold_section_nodes(child, path)
        return
    if node.kind is IRNodeKind.SECTION and node.label:
        yield path + (("section", node.label),), node
        return
    children = _provision_roots(node) if node.kind is IRNodeKind.BODY else node.children
    for child in children:
        if child.kind in {
            IRNodeKind.PART,
            IRNodeKind.CHAPTER,
            IRNodeKind.HCONTAINER,
            IRNodeKind.SECTION,
        }:
            yield from _iter_fold_section_nodes(child, path)


def _address_is_prefix(prefix: LegalAddress, address: LegalAddress) -> bool:
    if len(prefix.path) > len(address.path):
        return False
    return address.path[: len(prefix.path)] == prefix.path


def _migration_source_for_address(
    address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
) -> tuple[str, str]:
    candidates = [
        event
        for event in migration_events
        if event.source_statute
        and event.effective
        and (
            _address_is_prefix(event.to_address, address)
            or _address_is_prefix(address, event.to_address)
            or _address_is_prefix(event.from_address, address)
        )
    ]
    if not candidates:
        return "", ""
    latest = max(candidates, key=lambda event: (event.effective, event.event_id))
    return latest.source_statute, latest.effective


def _address_has_migration_authority(
    address: LegalAddress,
    migration_events: tuple[MigrationEvent, ...],
) -> bool:
    source_statute, effective = _migration_source_for_address(address, migration_events)
    return bool(source_statute and effective)


def _active_timeline_content(
    timelines: dict[LegalAddress, ProvisionTimeline],
    address: LegalAddress,
    *,
    as_of: str,
    cache: dict[LegalAddress, IRNode | None] | None = None,
) -> IRNode | None:
    if cache is not None and address in cache:
        return cache[address]
    timeline = timelines.get(address)
    if timeline is None:
        if cache is not None:
            cache[address] = None
        return None
    selection = select_active_version_ex(timeline, as_of)
    version = selection.version
    if version is None or version.content is None:
        if cache is not None:
            cache[address] = None
        return None
    if cache is not None:
        cache[address] = version.content
    return version.content


def _container_includes_section_label(container: IRNode, section_label: str) -> bool:
    return any(
        child.kind is IRNodeKind.SECTION and child.label == section_label
        for child in container.children
    )


def _timeline_intentionally_absent(
    timelines: dict[LegalAddress, ProvisionTimeline],
    address: LegalAddress,
    *,
    as_of: str,
    active_content_cache: dict[LegalAddress, IRNode | None] | None = None,
) -> bool:
    """Return whether PIT absence is already explained by repeal/expiry authority."""
    timeline = timelines.get(address)
    if timeline is None:
        return False
    if _active_timeline_content(timelines, address, as_of=as_of, cache=active_content_cache) is not None:
        return False
    for version in timeline.versions:
        if version.content is None:
            return True
        expires = str(getattr(version, "expires", "") or "")
        if expires and expires <= as_of:
            return True
    return False


def _find_descendant_by_relative_path(
    root: IRNode,
    relative_path: tuple[tuple[str, str], ...],
) -> IRNode | None:
    current = root
    for kind, label in relative_path:
        current = next(
            (
                child
                for child in current.children
                if child.kind.value == kind and child.label == label
            ),
            None,
        )
        if current is None:
            return None
    return current


def _stale_parent_hides_active_fold_descendant(
    timelines: dict[LegalAddress, ProvisionTimeline],
    address: LegalAddress,
    *,
    parent_timeline_content: IRNode,
    fold_node: IRNode,
    as_of: str,
    active_content_cache: dict[LegalAddress, IRNode | None],
    recovery_projection_addresses: frozenset[LegalAddress] = frozenset(),
) -> bool:
    """Return whether a stale parent version hides live descendant timelines.

    Sparse amendment payloads can compile a parent section/subsection timeline
    version that omits live child provisions even though those child timelines
    remain active and the replay fold still contains them. In that case a fold
    section snapshot is a conservation repair, not a generic preference for the
    fold over the timeline.
    """
    parent_text = _normalized_node_text(parent_timeline_content)
    fold_text = _normalized_node_text(fold_node)
    missing_descendant_texts: list[str] = []
    fold_matching_missing_descendants = 0
    for descendant_address in timelines:
        if descendant_address == address:
            continue
        if not _address_is_prefix(address, descendant_address):
            continue
        if (
            recovery_projection_addresses
            and descendant_address not in recovery_projection_addresses
        ):
            continue
        descendant_content = _active_timeline_content(
            timelines,
            descendant_address,
            as_of=as_of,
            cache=active_content_cache,
        )
        if descendant_content is None:
            continue
        fold_descendant = _find_descendant_by_relative_path(
            fold_node,
            descendant_address.path[len(address.path) :],
        )
        if fold_descendant is None:
            continue
        descendant_text = _normalized_node_text(descendant_content)
        if (
            descendant_text
            and descendant_text not in parent_text
            and _node_content_matches(descendant_content, fold_descendant)
        ):
            missing_descendant_texts.append(descendant_text)
            fold_matching_missing_descendants += 1
    if _fold_parent_text_is_conserved_after_missing_descendants(
        parent_text=parent_text,
        fold_text=fold_text,
        missing_descendant_texts=tuple(missing_descendant_texts),
    ):
        return True
    # A parent snapshot can carry stale sibling text as well as omit a newly
    # authorized child.  In that shape text subtraction is not a complete
    # conservation witness: the parent's old sibling payload is not present
    # in the fold at all.  The typed child timelines still provide an
    # observation-only witness when their active payloads match the fold's
    # corresponding descendants and are absent from the parent snapshot.
    # This reports the authority disagreement; it never projects the fold
    # into a timeline or changes materialization.
    return bool(fold_matching_missing_descendants)


def _has_timeline_authority(
    timelines: dict[LegalAddress, ProvisionTimeline],
    address: LegalAddress,
    *,
    as_of: str,
    active_content_cache: dict[LegalAddress, IRNode | None] | None = None,
) -> bool:
    if _timeline_intentionally_absent(
        timelines,
        address,
        as_of=as_of,
        active_content_cache=active_content_cache,
    ):
        return True
    if _active_timeline_content(timelines, address, as_of=as_of, cache=active_content_cache) is not None:
        return True
    if not address.path or address.path[-1][0] != "section":
        return False
    section_label = address.path[-1][1]
    for prefix_len in range(len(address.path) - 1, 0, -1):
        ancestor = LegalAddress(path=address.path[:prefix_len])
        if _timeline_intentionally_absent(
            timelines,
            ancestor,
            as_of=as_of,
            active_content_cache=active_content_cache,
        ):
            continue
        ancestor_content = _active_timeline_content(
            timelines,
            ancestor,
            as_of=as_of,
            cache=active_content_cache,
        )
        if ancestor_content is None:
            continue
        if _container_includes_section_label(ancestor_content, section_label):
            return True
    return False


def _preview_rekeyed_timelines(
    *,
    base_ir: IRStatute,
    lo_ops: list[LegalOperation],
    migration_events: tuple[MigrationEvent, ...],
    as_of: str,
    temporal_events: tuple[object, ...],
    base_enacted_date: str,
    raw_timelines: dict[LegalAddress, ProvisionTimeline] | None = None,
    raw_timeline_issues: tuple[TimelineIssue, ...] = (),
) -> FoldTimelineAuthorityAudit:
    from lawvm.finland.replay_products import (
        _rekey_timelines_with_migration_events,
        fi_label_norm,
    )

    if raw_timelines is None:
        issue_sink: list[TimelineIssue] = []
        raw_timelines = compile_timelines(
            base_ir,
            lo_ops,
            base_enacted_date=base_enacted_date,
            label_norm=fi_label_norm,
            temporal_events=cast(tuple[TemporalEvent, ...], temporal_events),
            migration_events=migration_events,
            issue_sink=issue_sink,
        )
        raw_timeline_issues = tuple(issue_sink)
    rekeyed_timelines = _rekey_timelines_with_migration_events(
        raw_timelines,
        migration_events,
        as_of=as_of,
    )
    return FoldTimelineAuthorityAudit(
        residuals=(),
        raw_timelines=raw_timelines,
        rekeyed_timelines=rekeyed_timelines,
        timeline_issues=raw_timeline_issues,
    )


def _active_migration_signature_key(
    migration_events: tuple[MigrationEvent, ...],
    *,
    as_of: str,
) -> tuple[object, ...]:
    """Return the migration-projection state visible at ``as_of``.

    Prefix migration projection only changes when a migration event becomes
    active. Transition-graph exports materialize many non-migration change
    dates, so caching by this signature avoids rekeying the same timeline map
    for every ordinary amendment date.
    """
    return tuple(
        signature
        for signature in prefix_migration_event_signatures(migration_events)
        if not signature.effective or not as_of or signature.effective <= as_of
    )


def audit_fold_timeline_authority(
    *,
    lo_ops: list[LegalOperation],
    replay_fold_ir: IRNode,
    base_ir: IRNode,
    base_statute_id: str,
    base_title: str = "",
    migration_events: tuple[MigrationEvent, ...],
    as_of: str,
    temporal_events: tuple[object, ...] = (),
    base_enacted_date: str = "",
    preview_raw_timelines: dict[LegalAddress, ProvisionTimeline] | None = None,
    preview_timeline_issues: tuple[TimelineIssue, ...] = (),
    preview_rekeyed_timelines_cache: dict[object, object] | None = None,
) -> FoldTimelineAuthorityAudit:
    """Report fold sections whose source-authorized timelines disagree.

    The audit is observation-only: it returns the exact raw and rekeyed
    timelines it inspected and never appends an operation or a version.  A
    disagreement must be repaired at the source/parser/apply receipt owner.
    """
    preview_base = IRStatute(
        statute_id=base_statute_id,
        title=base_title,
        body=base_ir,
    )
    preview_cache: dict[object, object] | None = None
    preview_cache_key: tuple[object, ...] | None = None
    preview: FoldTimelineAuthorityAudit | None = None
    if preview_raw_timelines is not None and preview_rekeyed_timelines_cache is not None:
        preview_cache = preview_rekeyed_timelines_cache
        preview_cache_key = (
            "fold_backfill_preview_rekeyed_timelines",
            id(preview_raw_timelines),
            len(preview_raw_timelines),
            _active_migration_signature_key(migration_events, as_of=as_of),
        )
        cached_preview = preview_cache.get(preview_cache_key)
        if isinstance(cached_preview, FoldTimelineAuthorityAudit):
            preview = cached_preview
    if preview is None:
        preview = _preview_rekeyed_timelines(
            base_ir=preview_base,
            lo_ops=lo_ops,
            migration_events=migration_events,
            as_of=as_of,
            temporal_events=temporal_events,
            base_enacted_date=base_enacted_date,
            raw_timelines=preview_raw_timelines,
            raw_timeline_issues=preview_timeline_issues,
        )
        if preview_cache is not None and preview_cache_key is not None:
            preview_cache[preview_cache_key] = preview
    recovery_projection_addresses = frozenset(
        operation.target
        for operation in lo_ops
        if operation.witness_rule_id
        == _FI_EXACT_RECOVERY_PROJECTION_WITNESS_RULE_ID
    )
    item_projection_addresses = frozenset(
        operation.target
        for operation in lo_ops
        if operation.witness_rule_id
        == _FI_EXACT_ITEM_PROJECTION_WITNESS_RULE_ID
    )
    residuals: list[FoldTimelineAuthorityResidual] = []
    active_content_cache: dict[LegalAddress, IRNode | None] = {}
    for path, node in _iter_fold_section_nodes(replay_fold_ir):
        if _content_is_repeal_placeholder(node):
            continue
        address = LegalAddress(path=path)
        timeline_content = _active_timeline_content(
            preview.rekeyed_timelines,
            address,
            as_of=as_of,
            cache=active_content_cache,
        )
        stale_timeline_authority = timeline_content is not None and not _node_content_matches(
            timeline_content,
            node,
        )
        stale_migration_authority = (
            stale_timeline_authority
            and timeline_content is not None
            and _address_has_migration_authority(address, migration_events)
        )
        stale_parent_hides_descendants = (
            stale_timeline_authority
            and timeline_content is not None
            and _stale_parent_hides_active_fold_descendant(
                preview.rekeyed_timelines,
                address,
                parent_timeline_content=timeline_content,
                fold_node=node,
                as_of=as_of,
                active_content_cache=active_content_cache,
                recovery_projection_addresses=recovery_projection_addresses,
            )
        )
        source_statute, effective = _migration_source_for_address(
            address,
            migration_events,
        )
        parent_timeline = preview.rekeyed_timelines.get(address)
        stale_authority_disagreement = (
            (stale_migration_authority or stale_parent_hides_descendants)
            and not (
                stale_timeline_authority
                and timeline_content is not None
                and parent_timeline is not None
                and len(parent_timeline.versions) > 1
                and bool(item_projection_addresses)
                and _stale_parent_hides_active_fold_descendant(
                    preview.rekeyed_timelines,
                    address,
                    parent_timeline_content=timeline_content,
                    fold_node=node,
                    as_of=as_of,
                    active_content_cache=active_content_cache,
                    recovery_projection_addresses=item_projection_addresses,
                )
            )
        )
        if not stale_authority_disagreement and _has_timeline_authority(
            preview.rekeyed_timelines,
            address,
            as_of=as_of,
            active_content_cache=active_content_cache,
        ):
            continue
        reason_code = (
            "stale_migration_timeline_disagrees_with_fold"
            if stale_migration_authority
            else (
                "stale_parent_timeline_hides_active_descendants"
                if stale_parent_hides_descendants
                else "fold_section_lacks_timeline_authority"
            )
        )
        residuals.append(
            FoldTimelineAuthorityResidual(
                address=str(address),
                source_statute=source_statute,
                effective=effective,
                reason_code=reason_code,
            )
        )
    return FoldTimelineAuthorityAudit(
        residuals=tuple(residuals),
        raw_timelines=preview.raw_timelines,
        rekeyed_timelines=preview.rekeyed_timelines,
        timeline_issues=preview.timeline_issues,
    )


__all__ = [
    "FI_REPLAY_FOLD_TIMELINE_AUTHORITY_AUDIT_RULE_ID",
    "FoldTimelineAuthorityAudit",
    "FoldTimelineAuthorityResidual",
    "audit_fold_timeline_authority",
]
