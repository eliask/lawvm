"""Replay output-capture policy for the Finland replay entrypoint."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, SupportsIndex

from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import IRNodeKind


def _section_snapshot_index_key(item: Any) -> tuple[str, tuple[tuple[str, str], ...]] | None:
    if not isinstance(item, LegalOperation):
        return None
    if not item.op_id.startswith("snapshot_section_"):
        return None
    if item.payload is None or item.payload.kind is not IRNodeKind.SECTION:
        return None
    return item.op_id, item.target.path


class ReplayLegalOperationCaptureList(list[Any]):
    """LawVM-owned legal-operation capture list with invalidatable local indexes."""

    __slots__ = (
        "base_provision_index_cache",
        "base_section_node_cache",
        "base_subsection_node_cache",
        "base_target_exists_cache",
        "prior_paragraph_label_index",
        "snapshot_index",
        "timeline_exact_target_index",
        "timeline_latest_repeal_placeholder_index",
        "timeline_latest_target_op_index",
        "timeline_payload_target_index",
        "timeline_target_exists_cache",
    )

    def __init__(self) -> None:
        super().__init__()
        self.base_provision_index_cache: object | None = None
        self.base_section_node_cache: object | None = None
        self.base_subsection_node_cache: object | None = None
        self.base_target_exists_cache: object | None = None
        self.prior_paragraph_label_index: object | None = None
        self.snapshot_index: object | None = None
        self.timeline_exact_target_index: object | None = None
        self.timeline_latest_repeal_placeholder_index: object | None = None
        self.timeline_latest_target_op_index: object | None = None
        self.timeline_payload_target_index: object | None = None
        self.timeline_target_exists_cache: object | None = None

    def _invalidate_indexes(
        self,
        *,
        preserve_base_ir_indexes: bool = False,
        preserve_snapshot_index: bool = False,
    ) -> None:
        if not preserve_base_ir_indexes:
            self.base_provision_index_cache = None
            self.base_section_node_cache = None
            self.base_subsection_node_cache = None
            self.base_target_exists_cache = None
        self.prior_paragraph_label_index = None
        if not preserve_snapshot_index:
            self.snapshot_index = None
        self.timeline_exact_target_index = None
        self.timeline_latest_repeal_placeholder_index = None
        self.timeline_latest_target_op_index = None
        self.timeline_payload_target_index = None
        self.timeline_target_exists_cache = None

    def append(self, item: Any) -> None:
        super().append(item)

    def extend(self, items: Any) -> None:
        super().extend(items)

    def __iadd__(self, items: Any) -> "ReplayLegalOperationCaptureList":
        super().__iadd__(items)
        return self

    def __setitem__(self, key: Any, value: Any) -> None:
        preserve_snapshot_index = False
        if isinstance(key, SupportsIndex):
            index = key.__index__()
            try:
                old_item = self[index]
            except IndexError:
                old_item = None
            preserve_snapshot_index = _section_snapshot_index_key(old_item) == _section_snapshot_index_key(value)
        self._invalidate_indexes(
            preserve_base_ir_indexes=True,
            preserve_snapshot_index=preserve_snapshot_index,
        )
        super().__setitem__(key, value)

    def __delitem__(self, key: Any) -> None:
        self._invalidate_indexes()
        super().__delitem__(key)

    def insert(self, index: SupportsIndex, item: Any) -> None:
        self._invalidate_indexes()
        super().insert(index, item)

    def clear(self) -> None:
        self._invalidate_indexes()
        super().clear()

    def pop(self, index: SupportsIndex = -1) -> Any:
        self._invalidate_indexes()
        return super().pop(index)

    def remove(self, value: Any) -> None:
        self._invalidate_indexes()
        super().remove(value)

    def reverse(self) -> None:
        self._invalidate_indexes()
        super().reverse()

    def sort(self, *args: Any, **kwargs: Any) -> None:
        self._invalidate_indexes()
        super().sort(*args, **kwargs)


@dataclass(frozen=True, slots=True)
class ReplayCaptureSinks:
    """Concrete lists used while replaying one statute."""

    compiled_ops: list[dict[str, object]] | None
    legal_operations: list[Any] | None
    failed_ops: list[Any] | None
    # Caller destinations are projections only.  They are retained here so
    # the entrypoint can export after the immutable ReplayResult exists; none
    # of these lists is ever passed into the replay fold.
    compiled_ops_out: list[dict[str, object]] | None = None
    legal_operations_out: list[Any] | None = None
    failed_ops_out: list[Any] | None = None
    # Evidence-only observations emitted by the typed law-level text patcher.
    # This sink is deliberately separate from write receipts: a global text
    # patch does not have a LegalAddress write receipt yet, and the observation
    # must not be mistaken for one.
    text_patch_observations: list[Any] | None = None

    def export_legacy_destinations(self) -> None:
        """Project private capture into caller lists after result assembly."""

        if self.compiled_ops_out is not None and self.compiled_ops is not None:
            self.compiled_ops_out.extend(self.compiled_ops)
        if self.legal_operations_out is not None and self.legal_operations is not None:
            self.legal_operations_out.extend(self.legal_operations)
        if self.failed_ops_out is not None and self.failed_ops is not None:
            self.failed_ops_out.extend(self.failed_ops)


@dataclass(frozen=True, slots=True)
class ReplayCaptureRequest:
    """Requested replay output sinks plus product-construction policy."""

    compiled_ops_out: list[dict[str, object]] | None
    lo_ops_out: list[Any] | None
    failed_ops_out: list[Any] | None
    build_full_products: bool


def resolve_replay_capture_sinks(request: ReplayCaptureRequest) -> ReplayCaptureSinks:
    """Return concrete capture lists needed by the replay/product pipeline.

    Full product construction needs compiled ops, legal operations, and failed
    ops even when the caller did not request those side channels. Legal
    operations are also the canonical replay-history waist consumed by later
    amendments, so their internal capture is unconditional; lightweight mode
    still omits the optional compiled/failed projections.
    """
    # Never use a caller-provided list as a working buffer.  In particular,
    # ``lo_ops_out`` is later consumed by temporal lowering/materialization and
    # therefore cannot be an alias of an output projection.  The destination
    # is exported only after the immutable ReplayResult has been assembled.
    return ReplayCaptureSinks(
        compiled_ops=(
            []
            if request.build_full_products or request.compiled_ops_out is not None
            else None
        ),
        legal_operations=ReplayLegalOperationCaptureList(),
        failed_ops=(
            []
            if request.build_full_products or request.failed_ops_out is not None
            else None
        ),
        compiled_ops_out=request.compiled_ops_out,
        legal_operations_out=request.lo_ops_out,
        failed_ops_out=request.failed_ops_out,
        text_patch_observations=[],
    )
