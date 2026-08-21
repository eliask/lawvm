"""Reconstruct the total legal-state transition account for one commit.

The commit owner reconstructs the account from exact category roots supplied
with the transition binding.  It does not re-derive legal meaning from raw
prose, does not accept a caller-authored account root as authority, and never
authorizes mutation.
"""

from collections.abc import Sequence

from lawvm.core.legal_state_commit.carriers import (
    LegalStateTransitionAccount,
    LegalStateTransitionBinding,
)
from lawvm.core.promotion_chain_carriers.hashing import is_content_hash


def _require_roots(values: Sequence[str], field_name: str) -> tuple[str, ...]:
    out: list[str] = []
    seen: set[str] = set()
    for index, value in enumerate(values):
        if type(value) is not str or not is_content_hash(value):
            raise ValueError(f"{field_name}[{index}] must be a sha256 content hash")
        if value in seen:
            raise ValueError(f"{field_name} must not contain duplicate roots")
        seen.add(value)
        out.append(value)
    return tuple(out)


def reconstruct_transition_account(
    binding: LegalStateTransitionBinding,
    *,
    applied_write_roots: Sequence[str] = (),
    declared_no_op_roots: Sequence[str] = (),
    tombstone_roots: Sequence[str] = (),
    rejection_roots: Sequence[str] = (),
    residual_roots: Sequence[str] = (),
    receipt_roots: Sequence[str] = (),
    observed_write_roots: Sequence[str] = (),
) -> LegalStateTransitionAccount:
    """Build the closed total account bound to ``binding.binding_root``.

    Every category is retained even when empty so absence cannot silently
    alias an empty set.  The account root is recomputed from the closed shape.
    """

    if type(binding) is not LegalStateTransitionBinding:
        raise TypeError("binding must be LegalStateTransitionBinding")
    return LegalStateTransitionAccount(
        binding_root=binding.binding_root,
        applied_write_roots=_require_roots(applied_write_roots, "applied_write_roots"),
        declared_no_op_roots=_require_roots(declared_no_op_roots, "declared_no_op_roots"),
        tombstone_roots=_require_roots(tombstone_roots, "tombstone_roots"),
        rejection_roots=_require_roots(rejection_roots, "rejection_roots"),
        residual_roots=_require_roots(residual_roots, "residual_roots"),
        receipt_roots=_require_roots(receipt_roots, "receipt_roots"),
        observed_write_roots=_require_roots(observed_write_roots, "observed_write_roots"),
    )


__all__ = ["reconstruct_transition_account"]
