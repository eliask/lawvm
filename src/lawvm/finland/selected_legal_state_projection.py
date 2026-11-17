"""Public projections of the served Finnish selected legal-state value.

The tools layer prints a selected value and its residual account. Both
``replay_products`` and the CLI consume these projections; owning them here
keeps the tools out of the internal replay waist and avoids a second copy.
"""

from typing import TYPE_CHECKING

from lawvm.core.address_closed_legal_state import AddressClosedLegalStateValue
from lawvm.core.address_occupancy_legal_state import (
    ADDRESS_OCCUPANCY_LEGAL_STATE_VALUE_PROFILE_V1,
    AddressOccupancyLegalStateValueV1,
)
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.promotion_chain_carriers.execution_subject import closed_address_projection
from lawvm.core.timeline_results import TombstoneRecord
from lawvm.substrate.canonical_json import JsonValue

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.account import (
        InterpretationResidualWitnessRow,
    )
    from lawvm.finland.transparent_direct_section_family_assembly import (
        DocumentaryOutsideValueResidual,
    )


def _irnode_payload(node: IRNode) -> dict[str, JsonValue]:
    """Lossless canonical payload for one served value node."""
    return {
        "kind": node.kind.value,
        "label": node.label,
        "text": node.text,
        "attrs": dict(node.attrs),
        "children": [_irnode_payload(child) for child in node.children],
    }


def selected_legal_state_positive_value(
    value: AddressClosedLegalStateValue | AddressOccupancyLegalStateValueV1,
) -> AddressClosedLegalStateValue:
    """The positive forest of either explicitly versioned legal-value profile."""
    return value.positive if type(value) is AddressOccupancyLegalStateValueV1 else value


def selected_legal_state_tombstones(
    value: AddressClosedLegalStateValue | AddressOccupancyLegalStateValueV1,
) -> tuple[TombstoneRecord, ...]:
    """Project checked vacancies to the existing absence-display carrier."""
    if type(value) is not AddressOccupancyLegalStateValueV1:
        return ()
    return tuple(
        TombstoneRecord(
            address=row.address,
            kind=row.address.path[-1][0],
            label=row.address.path[-1][1],
            source_statute=row.binding.source_statute,
            effective=row.effective,
            op_id=row.binding.op_id,
        )
        for row in value.vacant
    )


def selected_legal_state_projection(
    value: AddressClosedLegalStateValue | AddressOccupancyLegalStateValueV1,
) -> dict[str, JsonValue]:
    """Lossless positive forest and profile-owned explicit vacancies."""
    positive = selected_legal_state_positive_value(value)
    result: dict[str, JsonValue] = {
        "value_root": value.value_root,
        "scope": positive.scope.value,
        "work_reference": positive.state.work_reference,
        "title": None if positive.title is None else positive.title.text,
        "body": _irnode_payload(positive.body),
        "attachments": [
            {
                "kind": attachment.kind.value,
                "label": attachment.label or "",
                "text_char_count": len(irnode_to_text(attachment)),
                "body": _irnode_payload(attachment),
            }
            for attachment in positive.attachments
        ],
    }
    if type(value) is AddressOccupancyLegalStateValueV1:
        result["profile"] = ADDRESS_OCCUPANCY_LEGAL_STATE_VALUE_PROFILE_V1
        result["positive_value_root"] = positive.value_root
        result["vacant"] = [
            {
                "address": closed_address_projection(vacancy.address),
                "reason": vacancy.reason.value,
                "effective": vacancy.effective,
                "source_statute": vacancy.binding.source_statute,
                "op_id": vacancy.binding.op_id,
            }
            for vacancy in value.vacant
        ]
    return result


def selected_legal_state_residual_projection(
    *,
    outside_fragment_residuals: tuple[
        InterpretationResidualWitnessRow, ...
    ],
    documentary_outside_value_residuals: tuple[
        DocumentaryOutsideValueResidual, ...
    ],
) -> dict[str, JsonValue]:
    """Project the served value's outside-fragment residual account.

    The typed rows remain on ``ReplayProducts``. This projection gives a CLI or
    report consumer the exact counts and residual roots without turning benign
    documentary rows into violations.
    """
    outside_count = len(outside_fragment_residuals)
    documentary_count = len(documentary_outside_value_residuals)
    return {
        "outside_fragment_count": outside_count,
        "documentary_outside_value_count": documentary_count,
        "unresolved_outside_fragment_count": outside_count - documentary_count,
        "outside_fragment_roots": [
            row.residual_root for row in outside_fragment_residuals
        ],
        "documentary_outside_value_roots": [
            row.residual_root for row in documentary_outside_value_residuals
        ],
    }
