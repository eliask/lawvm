"""Shared projection-loss receipt protocol (Pro 21e Wave E item 5 / §24).

Every lossy public projection must carry a machine-readable statement of what
it discarded and a route back to the exact source account.  This package owns
the *shared receipt protocol* only — it does not own projection semantics for
any particular domain.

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
from lawvm.core.projection_loss.reason_projection import (
    REASON_MAPPING_VERSION,
    REASON_SOURCE_SCHEMA,
    REASON_TARGET_SCHEMA,
    LOSSY_REASON_COLLAPSES,
    reason_projection_loss,
    iter_reason_projection_losses,
)

__all__ = [
    "REASON_MAPPING_VERSION",
    "REASON_SOURCE_SCHEMA",
    "REASON_TARGET_SCHEMA",
    "LOSSY_REASON_COLLAPSES",
    "PROJECTION_LOSS_MAPPING_VERSION",
    "PROJECTION_LOSS_PROTOCOL_ID",
    "SCHEMA_PROJECTION_LOSS_RECEIPT",
    "CollapsedDistinction",
    "ProjectionLossError",
    "ProjectionLossReceipt",
    "ProjectionLossResidual",
    "ProjectionLossResidualCode",
    "ReversibilityClass",
    "assert_lossy_projection_conserved",
    "reason_projection_loss",
    "iter_reason_projection_losses",
    "mint_projection_loss_receipt",
    "projection_loss_receipts_root",
]
