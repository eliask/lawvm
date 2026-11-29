"""Typed legal-time write-interval scheduling for provision timelines.

This is a narrow bridge from already-compiled ``LegalOperation`` payloads to
PIT read-model timelines.  It does not parse source text and it does not
authorize replay mutations.  If the compiled operation, window diagnostic, and
deferred occupant version do not agree exactly, the caller keeps the existing
timeline-integrity break.
"""

import hashlib
import json
from dataclasses import dataclass, replace
from typing import Protocol, runtime_checkable
from collections.abc import Iterable, Mapping, Sequence

from lawvm.contracts import WireValue
from lawvm.core.effect_lifecycle import legal_address_wire
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import _validate_optional_iso_date, _validate_required_iso_date
from lawvm.core.timeline_temporal_events import TemporalOperationSelectorKey

type OccupancyObservationKey = tuple[LegalAddress, TemporalOperationSelectorKey]


def occupancy_observation_key(
    address: LegalAddress | None, source: str, op_id: str | None,
) -> OccupancyObservationKey | None:
    if address is None or not source or type(op_id) is not str or not op_id or op_id != op_id.strip():
        return None
    return address, TemporalOperationSelectorKey(source_statute=source, operation_id=op_id)

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporalWriteInterval:
    """One proved write payload occupying a legal-time interval."""

    write_id: str
    op_id: str
    fold_sequence: int
    target_address: LegalAddress
    action: str
    effective: str
    expires: str
    enacted: str
    variant_kind: str
    payload_hash: str
    source_work_id: str
    source_locator: str
    receipt_id: str
    origin_rule_id: str
    provenance_findings: tuple[str, ...] = ()

    def to_wire(self, *, include_identity: bool = False) -> dict[str, WireValue]:
        return {
            "write_id": self.write_id,
            "op_id": self.op_id,
            "fold_sequence": self.fold_sequence,
            "target_address": _schedule_address_wire(self.target_address, include_identity=include_identity),
            "action": self.action,
            "effective": self.effective,
            "expires": self.expires,
            "bounds": "start_inclusive_end_exclusive",
            "enacted": self.enacted,
            "variant_kind": self.variant_kind,
            "payload_hash": self.payload_hash,
            "source_work_id": self.source_work_id,
            "source_locator": self.source_locator,
            "receipt_id": self.receipt_id,
            "origin_rule_id": self.origin_rule_id,
            "provenance_findings": list(self.provenance_findings),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporalScheduleDelta:
    """Read-model delta produced by scheduling a temporal write interval."""

    schedule_status: str
    scheduled_version_id: str
    interval: TemporalWriteInterval
    diagnostic_code: str
    occupant_source_work_id: str
    occupant_effective: str
    occupant_op_id: str

    def to_wire(self, *, include_identity: bool = False) -> dict[str, WireValue]:
        result = {
            "schedule_status": self.schedule_status,
            "scheduled_version_id": self.scheduled_version_id,
            "diagnostic_code": self.diagnostic_code,
            "occupant_source_work_id": self.occupant_source_work_id,
            "occupant_effective": self.occupant_effective,
            "interval": self.interval.to_wire(include_identity=include_identity),
        }
        if include_identity:
            result["occupant_op_id"] = self.occupant_op_id
        return result


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporalScheduleResult:
    """Output of applying proved temporal windows to timelines."""

    timelines: Mapping[LegalAddress, ProvisionTimeline]
    deltas: tuple[TemporalScheduleDelta, ...]
    unresolved_breaks: tuple[_TimelineBreakLike, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporalWindowPayload:
    """Proved temporal interval plus payload selected for scheduling."""

    interval: TemporalWriteInterval
    payload: IRNode
    operation: LegalOperation


@runtime_checkable
class _TimelineBreakLike(Protocol):
    @property
    def amendment_id(self) -> str: ...
    @property
    def diagnostic_code(self) -> str: ...
    @property
    def scope(self) -> str: ...
    @property
    def target_address(self) -> LegalAddress | None: ...
    @property
    def op_id(self) -> str: ...
    @property
    def observed_action(self) -> str: ...
    @property
    def effective(self) -> str: ...
    @property
    def occupant_address(self) -> LegalAddress | None: ...
    @property
    def occupant_op_id(self) -> str: ...
    @property
    def reconciles_occupancy(self) -> bool: ...
    @property
    def reason(self) -> str: ...
    @property
    def window_start(self) -> str: ...
    @property
    def window_end(self) -> str: ...
    @property
    def occupant_source_statute(self) -> str: ...
    @property
    def occupant_effective(self) -> str: ...
    @property
    def rule_id(self) -> str: ...


def materialize_temporal_write_windows(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    ops: Iterable[LegalOperation],
    timeline_breaks: Iterable[_TimelineBreakLike],
    *,
    include_identity: bool = False,
) -> TemporalScheduleResult:
    """Splice proved temporary-twin windows into provision timelines.

    The only accepted Stage-1 family is the fail-loud window diagnostic emitted
    for a temporary insert whose legal interval ends exactly when a deferred
    permanent occupant begins.  Unproved windows are returned unchanged in
    ``unresolved_breaks``.
    """

    op_list = tuple(ops)
    breaks = tuple(dict.fromkeys(timeline_breaks))
    windows_by_address: dict[LegalAddress, list[_TimelineBreakLike]] = {}
    violations: dict[OccupancyObservationKey, list[_TimelineBreakLike]] = {}
    for item in breaks:
        if not isinstance(item, _TimelineBreakLike):
            continue
        if item.scope == "window" and item.target_address is not None:
            windows_by_address.setdefault(item.target_address, []).append(item)
        if item.diagnostic_code == "APPLY.OCCUPANCY_POLICY_VIOLATION":
            key = occupancy_observation_key(item.target_address, item.amendment_id, item.op_id)
            if key is not None:
                violations.setdefault(key, []).append(item)

    next_timelines = dict(timelines)
    deltas: list[TemporalScheduleDelta] = []
    unresolved: list[_TimelineBreakLike] = []
    settled: set[OccupancyObservationKey] = set()
    for item in breaks:
        if not isinstance(item, _TimelineBreakLike) or item.scope != "window":
            unresolved.append(item)
            continue
        window = _interval_for_window(item, op_list, include_identity=include_identity)
        if window is None:
            unresolved.append(item)
            continue
        interval = window.interval
        target = interval.target_address
        timeline = next_timelines.get(target)
        key = occupancy_observation_key(target, item.amendment_id, item.op_id)
        original = violations.get(key, ()) if key is not None else ()
        if item.reconciles_occupancy and not matches_reconciled_occupancy(item, original):
            unresolved.append(item)
            continue
        if (
            timeline is None
            or timeline.address != target
            or has_competing_window(item, windows_by_address[target])
            or not _window_has_deferred_occupant(item, timeline, op_list)
        ):
            unresolved.append(item)
            continue

        version = ProvisionVersion(
            effective=interval.effective,
            enacted=interval.enacted,
            expires=interval.expires,
            variant_kind="temporary",
            content=window.payload,
            source=window.operation.source,
            operation_sequence=window.operation.sequence,
            applicability=window.operation.applicability,
            content_hash=interval.payload_hash,
            replay_origin=ProvisionWriteOrigin.from_operation(
                window.operation, target, resolved_effective=interval.effective,
            ),
        )
        overlaps = tuple(v for v in timeline.versions if _competes_with_window(v, interval))
        if overlaps and (
            len(overlaps) != 1 or not _same_temporary_write(overlaps[0], version)
        ):
            unresolved.append(item)
            continue
        if not overlaps:
            scheduled_versions = sorted(
                (*timeline.versions, version),
                key=lambda v: (
                    v.effective,
                    v.expires or "9999-99-99",
                    v.variant_kind,
                    _version_source_id(v),
                    v.content_hash,
                ),
            )
            next_timelines[target] = replace(timeline, versions=scheduled_versions)
        deltas.append(
            TemporalScheduleDelta(
                schedule_status="materialized",
                scheduled_version_id=_scheduled_version_id(interval, include_identity=include_identity),
                interval=interval,
                diagnostic_code=item.diagnostic_code,
                occupant_source_work_id=item.occupant_source_statute,
                occupant_effective=item.occupant_effective,
                occupant_op_id=item.occupant_op_id,
            )
        )
        if item.reconciles_occupancy and key is not None:
            settled.add(key)

    return TemporalScheduleResult(
        timelines=next_timelines,
        deltas=tuple(deltas),
        unresolved_breaks=tuple(
            item for item in unresolved
            if item.diagnostic_code != "APPLY.OCCUPANCY_POLICY_VIOLATION"
            or occupancy_observation_key(item.target_address, item.amendment_id, item.op_id) not in settled
        ),
    )


def matches_reconciled_occupancy(
    window: _TimelineBreakLike, originals: Sequence[_TimelineBreakLike],
) -> bool:
    return (
        len(originals) == 1
        and originals[0].reason == "substantive"
        and originals[0].observed_action == "INSERT"
        and originals[0].effective in ("", window.window_start)
    )


def has_competing_window(item: _TimelineBreakLike, claims: Sequence[_TimelineBreakLike]) -> bool:
    return any(
        other != item
        and (
            (other.amendment_id == item.amendment_id and other.op_id == item.op_id)
            or not other.window_start
            or not other.window_end
            or (item.window_start < other.window_end and other.window_start < item.window_end)
        )
        for other in claims
    )


def _interval_for_window(
    item: _TimelineBreakLike,
    ops: tuple[LegalOperation, ...],
    *,
    include_identity: bool,
) -> TemporalWindowPayload | None:
    source_work_id = item.amendment_id
    target = item.target_address
    effective = item.window_start
    expires = item.window_end
    rule_id = item.rule_id
    if (
        item.diagnostic_code != "TEMPORAL.WINDOW_UNMATERIALIZED"
        or rule_id != "temporally_disjoint_twin_insert"
        or not source_work_id or not item.op_id or target is None
        or target.leaf_kind() != "section" or target.special is not None
        or not effective or not expires or not effective < expires == item.occupant_effective
    ):
        return None
    try:
        _validate_required_iso_date(effective, field="temporary window start")
        _validate_required_iso_date(expires, field="temporary window end")
    except ValueError:
        return None
    exact = [
        op
        for op in ops
        if op.target == target
        and op.action in {StructuralAction.INSERT, StructuralAction.REPLACE}
        and op.source is not None
        and op.source.statute_id == source_work_id
        and op.source.effective == effective
        and op.source.expires == expires
    ]
    if len(exact) != 1 or exact[0].op_id != item.op_id:
        return None
    op = exact[0]
    if op.source is None or not isinstance(op.payload, IRNode) or op.payload.kind is not IRNodeKind.SECTION:
        return None
    try:
        _validate_optional_iso_date(op.source.enacted, field="temporary window enactment")
    except (TypeError, ValueError):
        return None
    payload_hash = irnode_content_hash(op.payload)
    interval = TemporalWriteInterval(
        write_id=_write_id(op, payload_hash, include_identity=include_identity),
        op_id=op.op_id,
        fold_sequence=op.sequence,
        target_address=op.target,
        action=_action_value(op.action),
        effective=effective,
        expires=expires,
        enacted=op.source.enacted,
        variant_kind="temporary",
        payload_hash=payload_hash,
        source_work_id=source_work_id,
        source_locator=f"finlex:{source_work_id}",
        receipt_id=f"temporal-window:{source_work_id}:{op.op_id}:{payload_hash}",
        origin_rule_id=rule_id or "temporally_disjoint_twin_insert",
        provenance_findings=("TEMPORAL.WINDOW_UNMATERIALIZED",),
    )
    return TemporalWindowPayload(
        interval=interval,
        payload=op.payload,
        operation=op,
    )


def _window_has_deferred_occupant(
    item: _TimelineBreakLike, timeline: ProvisionTimeline, ops: tuple[LegalOperation, ...],
) -> bool:
    if not item.occupant_source_statute or not item.occupant_op_id or item.occupant_address is None:
        return False
    permanent = [
        version for version in timeline.versions
        if version.effective == item.occupant_effective and version.variant_kind == "permanent"
    ]
    if len(permanent) != 1:
        return False
    occupant = permanent[0]
    if (
        occupant.content is None or occupant.expires or occupant.source is None
        or occupant.source.statute_id != item.occupant_source_statute
        or type(occupant.replay_origin) is not ProvisionWriteOrigin
    ):
        return False
    participants = [
        op for op in ops
        if op.target in {item.occupant_address, timeline.address}
        and op.action in {StructuralAction.INSERT, StructuralAction.REPLACE}
        and op.source is not None
        and op.source.effective == item.occupant_effective
        and not op.source.expires
    ]
    if len(participants) != 1:
        return False
    participant = participants[0]
    return (
        participant.target == item.occupant_address
        and participant.op_id == item.occupant_op_id
        and participant.source == occupant.source
        and participant.sequence == occupant.operation_sequence
        and participant.payload == occupant.content
        and occupant.replay_origin == ProvisionWriteOrigin.from_operation(
            participant, timeline.address, resolved_effective=occupant.effective,
        )
    )


def _competes_with_window(version: ProvisionVersion, interval: TemporalWriteInterval) -> bool:
    if version.variant_kind == "permanent":
        return interval.effective <= version.effective < interval.expires
    return (
        version.effective < interval.expires
        and (not version.expires or interval.effective < version.expires)
    )


def _same_temporary_write(existing: ProvisionVersion, proposed: ProvisionVersion) -> bool:
    # Only snapshot bookkeeping and an empty cached content hash may differ.
    # Complete structural payload, source/origin, dates and applicability bind.
    return replace(
        existing,
        snapshot_ownership=proposed.snapshot_ownership,
        content_hash=existing.content_hash or proposed.content_hash,
    ) == proposed


def _op_source_id(op: LegalOperation) -> str:
    return str(op.source.statute_id if op.source is not None else "")


def _version_source_id(version: ProvisionVersion) -> str:
    return str(version.source.statute_id if version.source is not None else "")


def _action_value(action: StructuralAction) -> str:
    return action.value


def _schedule_address_wire(address: LegalAddress, *, include_identity: bool) -> WireValue:
    return legal_address_wire(address) if include_identity else str(address)


def _write_id(op: LegalOperation, payload_hash: str, *, include_identity: bool) -> str:
    return "temporal-write:" + _sha256(
        {
            "op_id": op.op_id,
            "sequence": op.sequence,
            "target": _schedule_address_wire(op.target, include_identity=include_identity),
            "source_work_id": _op_source_id(op),
            "payload_hash": payload_hash,
        }
    )


def _scheduled_version_id(interval: TemporalWriteInterval, *, include_identity: bool) -> str:
    return "temporal-version:" + _sha256(
        {
            "write_id": interval.write_id,
            "target": _schedule_address_wire(interval.target_address, include_identity=include_identity),
            "effective": interval.effective,
            "expires": interval.expires,
            "payload_hash": interval.payload_hash,
        }
    )


def _sha256(payload: Mapping[str, WireValue]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


__all__ = [
    "TemporalScheduleDelta",
    "TemporalScheduleResult",
    "TemporalWriteInterval",
    "materialize_temporal_write_windows",
]
