"""Scope recovery helpers for Finland group lowering."""

from __future__ import annotations

from collections.abc import Iterable

from lawvm.core.elaboration_context import TargetUnitKind
from lawvm.finland.ops import (
    AmendmentOp,
    ScopeResolutionSource,
    projection_scope_confidence,
)
from lawvm.finland.source_model import AmendmentSourceModel


def _selector_scope_chapter_label(op: AmendmentOp) -> str | None:
    """Return the typed chapter scope carried by one amendment operation.

    ``TargetSelector`` is the stored target owner.  The legacy ``target_cols``
    projection remains a codec surface and must not be consulted while scope
    recovery decides which typed witness to use.  Duplicate chapter segments
    are malformed selector input rather than a reason to let path order choose
    a scope implicitly, so fail loud with a named boundary diagnostic.
    """

    chapter_labels = tuple(
        segment.label
        for segment in op.target_selector.scope.path
        if segment.kind == "chapter"
    )
    if len(chapter_labels) > 1:
        raise ValueError(
            "FI_SCOPE_TARGET_SELECTOR_DUPLICATE_CHAPTER: target selector carries "
            f"multiple chapter scope segments {chapter_labels!r}"
        )
    return chapter_labels[0] if chapter_labels else None


def group_has_scope_source(
    group_ops: Iterable[AmendmentOp],
    source: ScopeResolutionSource,
) -> bool:
    """Return whether any op carries the requested typed scope-source witness.

    Scope-source values authorize target recovery.  Accepting a free-form string
    here would let a typo silently disable (or redirect) a recovery family after
    the typed witness waist.  Keep the boundary fail-loud and require the
    frontend-owned enum; callers that need a serialized value can use
    ``source.value`` at the projection edge.
    """
    if not isinstance(source, ScopeResolutionSource):
        raise TypeError(
            "FI_SCOPE_SOURCE_TYPED_BOUNDARY: group_has_scope_source requires "
            "ScopeResolutionSource"
        )
    return any(
        (
            (
                witness := projection_scope_confidence(
                    scope_confidence=op.scope_confidence,
                    scope_provenance_tags=op.scope_provenance_tags,
                    resolved_chapter=_selector_scope_chapter_label(op),
                )
            )
            is not None
            and witness.source is source
        )
        for op in group_ops
    )


def allow_unscoped_live_section_retarget(
    group_ops: Iterable[AmendmentOp],
) -> str | None:
    if group_has_scope_source(group_ops, ScopeResolutionSource.CARRY_FORWARD):
        return ScopeResolutionSource.CARRY_FORWARD.value
    if group_has_scope_source(group_ops, ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE):
        return ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE.value
    if group_has_scope_source(group_ops, ScopeResolutionSource.EXPLICIT_CHUNK):
        return ScopeResolutionSource.EXPLICIT_CHUNK.value
    return None


def resolve_group_surface_scope(
    *,
    source_model: AmendmentSourceModel,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
    group_ops: Iterable[AmendmentOp],
) -> tuple[str | None, str | None]:
    """Return the Stage-1 payload-extraction scope for one target group.

    This is intentionally source-facing. It may differ from the live/effective
    target scope when the amendment body still carries the section payload under
    an earlier chapter wrapper even though the lowering path has already been
    retargeted to the current live chapter.
    """
    surface_target_chapter = target_chapter
    surface_target_part = target_part
    carry_forward_scoped = group_has_scope_source(
        group_ops, ScopeResolutionSource.CARRY_FORWARD
    )

    if target_unit_kind != "section":
        return surface_target_chapter, surface_target_part

    body_scope = source_model.body_section_scope(target_norm)
    if (
        (target_chapter or target_part)
        and body_scope == (None, None)
        and source_model.has_proved_unscoped_payload_scope_reconciliation(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
    ):
        # The payload leaf is root-level by source shape, but the paired
        # expression binding has already proved the explicit FI scope.  Keep
        # that typed target scope at the payload lookup seam; do not broaden
        # to a same-labelled source sibling.
        return target_chapter, target_part
    if carry_forward_scoped and body_scope == (None, None):
        return None, None
    if target_chapter and body_scope is not None:
        body_part, body_chapter = body_scope
        scoped_node_exists = source_model.body_has_section(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        body_node_exists = source_model.body_has_section(
            target_norm,
            target_chapter=body_chapter,
            target_part=body_part,
        )
        if (
            not scoped_node_exists
            and body_node_exists
            and (body_chapter != target_chapter or body_part != target_part)
        ):
            return body_chapter, body_part

    return surface_target_chapter, surface_target_part
