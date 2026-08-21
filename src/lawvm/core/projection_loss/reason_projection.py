'\nExact mappings are lossless; the\ndeclared lossy collapses emit :class:`ProjectionLossReceipt` rows so the\nwire projection cannot silently erase LawVM distinctions (Pro 21e §19/§24).\n'

from collections.abc import Iterable
from typing import Final

from lawvm.core.projection_loss.receipt import (
    CollapsedDistinction,
    ProjectionLossReceipt,
    ReversibilityClass,
    mint_projection_loss_receipt,
)
from lawvm.substrate.roots import leaf_hash

REASON_SOURCE_SCHEMA: Final[str] = "lawvm.unresolved_reason.v1"
REASON_TARGET_SCHEMA: Final[str] = (
    "lawvm.unresolved_reason.v1"
)
REASON_MAPPING_VERSION: Final[str] = (
    "lawvm.reason_projection.v1"
)


# Exact (non-lossy) mappings are intentionally absent — they need no receipt.
LOSSY_REASON_COLLAPSES: Final[dict[str, str]] = {
    "independent_path_unavailable": "no_verifying_evidence",
    "independent_apply_disagreement": "witness_disagreement",
    "equivalence_masking_risk": "content_difference",
    "within_source_contradiction": "source_ambiguous",
    "ownership_conflict": "source_ambiguous",
    "position_unverified": "no_verifying_evidence",
    "empty_no_claim": "no_verifying_evidence",
}


def _reason_root(schema: str, value: str) -> str:
    return leaf_hash(
        "projection_loss_reason_token",
        {"schema": schema, "value": value},
    )


def reason_projection_loss(
    lawvm_reason: str,
) -> ProjectionLossReceipt | None:
    '\n    Exact vocabulary members return ``None`` (no distinction dropped).\n    Unknown reasons raise from the AssessmentBundle owner; this bridge only\n    accounts declared lossy collapses.\n    '

    if type(lawvm_reason) is not str or not lawvm_reason:
        raise TypeError("lawvm_reason must be a non-empty str")
    target = LOSSY_REASON_COLLAPSES.get(lawvm_reason)
    if target is None:
        return None
    return mint_projection_loss_receipt(
        source_schema=REASON_SOURCE_SCHEMA,
        source_root=_reason_root(REASON_SOURCE_SCHEMA, lawvm_reason),
        target_schema=REASON_TARGET_SCHEMA,
        target_root=_reason_root(REASON_TARGET_SCHEMA, target),
        omitted_dimensions=("lawvm_unresolved_reason_exact_member",),
        collapsed_distinctions=(
            CollapsedDistinction(
                source_dimension="lawvm_unresolved_reason",
                source_value=lawvm_reason,
                target_dimension="lawvm_unresolved_reason",
                target_value=target,
            ),
        ),
        mapping_version=REASON_MAPPING_VERSION,
        reversibility_class=ReversibilityClass.RECOVERABLE_FROM_LOCATOR,
        retained_exact_source_locator=f"lawvm.unresolved_reason:{lawvm_reason}",
    )


def iter_reason_projection_losses(
    lawvm_reasons: Iterable[str],
) -> tuple[ProjectionLossReceipt, ...]:
    """Collect unique projection-loss receipts for a set of LawVM reasons."""

    receipts: dict[str, ProjectionLossReceipt] = {}
    for reason in lawvm_reasons:
        receipt = reason_projection_loss(reason)
        if receipt is not None:
            receipts[receipt.receipt_id] = receipt
    return tuple(sorted(receipts.values(), key=lambda item: item.receipt_id))
