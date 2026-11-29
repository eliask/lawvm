"""Non-mutating Polish operation admission report."""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core import tree_ops
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.poland.target_resolution import (
    _APPENDIX_AMBIGUOUS_REASON,
    _APPENDIX_AMBIGUOUS_RULE_ID,
    _POSITION_INSERT_RULE_ID,
    _UNSERVED_ADDRESS_REASON,
    _UNSERVED_ADDRESS_RULE_ID,
    _appendix_path,
    _resolve_poland_address,
    _unserved_operation_addresses,
)

POLAND_DRY_RUN_SCHEMA = "lawvm.poland.dry_run.v1"


class PLDryRunDisposition(StrEnum):
    WOULD_APPLY = "would_apply"
    TARGET_ABSENT = "target_absent"
    TARGET_OCCUPIED = "target_occupied"
    PAYLOAD_MISSING = "payload_missing"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class PLDryRunRow:
    operation_id: str
    disposition: PLDryRunDisposition
    target: str
    rule_id: str
    reason: str
    replay_authorized: bool = False


@dataclass(frozen=True, slots=True)
class PLDryRunReport:
    rows: tuple[PLDryRunRow, ...]
    would_apply_count: int
    rejected_count: int
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "rows", tuple(self.rows))
        if self.replay_authorized:
            raise ValueError("dry-run reports cannot authorize replay")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": POLAND_DRY_RUN_SCHEMA,
            "rows": [
                {
                    "operation_id": row.operation_id,
                    "disposition": row.disposition.value,
                    "target": row.target,
                    "rule_id": row.rule_id,
                    "reason": row.reason,
                    "replay_authorized": False,
                }
                for row in self.rows
            ],
            "would_apply_count": self.would_apply_count,
            "rejected_count": self.rejected_count,
            "replay_authorized": False,
        }


def dry_run_poland_operations(
    state: IRNode,
    operations: tuple[LegalOperation, ...] | list[LegalOperation],
) -> PLDryRunReport:
    """Check exact occupancy/payload preconditions without rebuilding state."""

    if not isinstance(state, IRNode):
        raise TypeError("dry_run_poland_operations state must be IRNode")
    rows: list[PLDryRunRow] = []
    for operation in operations:
        if _unserved_operation_addresses(operation):
            rows.append(PLDryRunRow(
                operation_id=operation.op_id, disposition=PLDryRunDisposition.UNSUPPORTED,
                target=str(operation.target), rule_id=_UNSERVED_ADDRESS_RULE_ID, reason=_UNSERVED_ADDRESS_REASON,
            ))
            continue
        if operation.witness_rule_id == _POSITION_INSERT_RULE_ID and operation.anchor is not None:
            try:
                anchor = _resolve_poland_address(state, operation.anchor)
            except tree_ops.AmbiguousLookupError:
                if not _appendix_path(operation.anchor):
                    raise
                rows.append(PLDryRunRow(
                    operation_id=operation.op_id, disposition=PLDryRunDisposition.UNSUPPORTED,
                    target=str(operation.target), rule_id=_APPENDIX_AMBIGUOUS_RULE_ID,
                    reason=_APPENDIX_AMBIGUOUS_REASON,
                ))
                continue
            if anchor is None:
                rows.append(PLDryRunRow(
                    operation_id=operation.op_id, disposition=PLDryRunDisposition.TARGET_ABSENT,
                    target=str(operation.target), rule_id="POLAND.DRY_RUN.POSITION_ANCHOR_ABSENT",
                    reason="the declared position anchor is absent in the supplied state",
                ))
                continue
        target = tree_ops.resolve(state, operation.target.path)
        if operation.action.value in {"replace", "repeal", "renumber", "text_patch"} and target is None:
            rows.append(
                PLDryRunRow(
                    operation_id=operation.op_id,
                    disposition=PLDryRunDisposition.TARGET_ABSENT,
                    target=str(operation.target),
                    rule_id="POLAND.DRY_RUN.EXACT_TARGET_ABSENT",
                    reason="declared target is absent in the supplied state",
                )
            )
            continue
        if operation.action.value in {"replace", "insert"} and operation.payload is None:
            rows.append(
                PLDryRunRow(
                    operation_id=operation.op_id,
                    disposition=PLDryRunDisposition.PAYLOAD_MISSING,
                    target=str(operation.target),
                    rule_id="POLAND.DRY_RUN.PAYLOAD_MISSING",
                    reason="structural operation has no typed payload",
                )
            )
            continue
        if operation.action.value == "insert" and target is not None:
            rows.append(
                PLDryRunRow(
                    operation_id=operation.op_id,
                    disposition=PLDryRunDisposition.TARGET_OCCUPIED,
                    target=str(operation.target),
                    rule_id="POLAND.DRY_RUN.INSERT_OCCUPIED",
                    reason="insert target is already occupied",
                )
            )
            continue
        if operation.action.value not in {
            "replace",
            "repeal",
            "insert",
            "renumber",
            "text_patch",
        }:
            rows.append(
                PLDryRunRow(
                    operation_id=operation.op_id,
                    disposition=PLDryRunDisposition.UNSUPPORTED,
                    target=str(operation.target),
                    rule_id="POLAND.DRY_RUN.ACTION_UNSUPPORTED",
                    reason=f"action {operation.action.value!r} is outside Polish v1",
                )
            )
            continue
        rows.append(
            PLDryRunRow(
                operation_id=operation.op_id,
                disposition=PLDryRunDisposition.WOULD_APPLY,
                target=str(operation.target),
                rule_id="POLAND.DRY_RUN.PRECONDITIONS_PASSED",
                reason="typed target and payload preconditions passed",
            )
        )
    would_apply = sum(row.disposition is PLDryRunDisposition.WOULD_APPLY for row in rows)
    return PLDryRunReport(
        rows=tuple(rows),
        would_apply_count=would_apply,
        rejected_count=len(rows) - would_apply,
    )


__all__ = [
    "PLDryRunDisposition",
    "PLDryRunReport",
    "PLDryRunRow",
    "POLAND_DRY_RUN_SCHEMA",
    "dry_run_poland_operations",
]
