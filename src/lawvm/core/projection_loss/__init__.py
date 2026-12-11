"""Shared projection-loss receipt protocol (Pro 21e Wave E item 5 / §24).

Every lossy public projection must carry a machine-readable statement of what
it discarded and a route back to the exact source account.  This package owns
the *shared receipt protocol* and the declared projection of the closed core
``UnresolvedReason`` vocabulary (:mod:`~lawvm.core.projection_loss.reason_projection`);
it does not own projection semantics for any particular consumer vocabulary.

Receipts never authorize replay or mutation.
"""

from lawvm.core.projection_loss.receipt import (
    PROJECTION_LOSS_MAPPING_VERSION,
    PROJECTION_LOSS_PROTOCOL_ID,
    SCHEMA_PROJECTION_LOSS_RECEIPT,
    CollapsedDistinction,
    ProjectionLossError,
    ProjectionLossReceipt,
    ProjectionLossResidual,
    ProjectionLossResidualCode,
    ReversibilityClass,
    assert_lossy_projection_conserved,
    mint_projection_loss_receipt,
    projection_loss_receipts_root,
)
from lawvm.core.projection_loss.reason_projection import ReasonProjection

__all__ = [
    "PROJECTION_LOSS_MAPPING_VERSION",
    "PROJECTION_LOSS_PROTOCOL_ID",
    "SCHEMA_PROJECTION_LOSS_RECEIPT",
    "CollapsedDistinction",
    "ProjectionLossError",
    "ProjectionLossReceipt",
    "ProjectionLossResidual",
    "ProjectionLossResidualCode",
    "ReasonProjection",
    "ReversibilityClass",
    "assert_lossy_projection_conserved",
    "mint_projection_loss_receipt",
    "projection_loss_receipts_root",
]
