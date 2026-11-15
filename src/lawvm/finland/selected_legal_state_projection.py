"""Public projections of the served Finnish selected legal-state value.

The tools layer prints a selected value and its residual account. Both
``replay_products`` and the CLI consume these projections; owning them here
keeps the tools out of the internal replay waist and avoids a second copy.
"""

from typing import TYPE_CHECKING

from lawvm.core.address_closed_legal_state import AddressClosedLegalStateValue
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_to_text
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


def selected_legal_state_projection(
    value: AddressClosedLegalStateValue,
) -> dict[str, JsonValue]:
    """Lossless identity, title, body and attachments of the served value."""
    return {
        "value_root": value.value_root,
        "scope": value.scope.value,
        "work_reference": value.state.work_reference,
        "title": None if value.title is None else value.title.text,
        "body": _irnode_payload(value.body),
        "attachments": [
            {
                "kind": attachment.kind.value,
                "label": attachment.label or "",
                "text_char_count": len(irnode_to_text(attachment)),
                "body": _irnode_payload(attachment),
            }
            for attachment in value.attachments
        ],
    }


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
