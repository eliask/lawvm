''

import pytest

from lawvm.core.assessment_bundle import (
    UnitRecord,
    UniverseAccount,
    assert_reason_projection_conserved,
    reason_projection,
)
from lawvm.core.projection_loss import (
    CollapsedDistinction,
    ProjectionLossError,
    ReversibilityClass,
    assert_lossy_projection_conserved,
    reason_projection_loss,
    mint_projection_loss_receipt,
)
from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
)
from lawvm.substrate.roots import leaf_hash


def _root(label: str) -> str:
    return leaf_hash("projection_loss_test", label)


def test_lossy_projection_without_receipt_is_silent_loss() -> None:
    """Strongest falsifier (Pro §24 / system DoD): silent distinction loss fails."""

    with pytest.raises(ProjectionLossError, match="silent_loss"):
        assert_lossy_projection_conserved(
            claimed_lossy=True,
            receipts=(),
            subject_locator="unit:test",
        )


def test_minted_receipt_conserves_collapsed_distinction() -> None:
    receipt = mint_projection_loss_receipt(
        source_schema="lawvm.test.source.v1",
        source_root=_root("source"),
        target_schema="lawvm.test.target.v1",
        target_root=_root("target"),
        omitted_dimensions=("precision",),
        collapsed_distinctions=(
            CollapsedDistinction(
                source_dimension="reason",
                source_value="fine_grained",
                target_dimension="reason",
                target_value="coarse",
            ),
        ),
        reversibility_class=ReversibilityClass.RECOVERABLE_FROM_LOCATOR,
        retained_exact_source_locator="lawvm.test:fine_grained",
    )
    assert receipt.is_lossy()
    assert receipt.authorizes_mutation is False
    assert receipt.replay_authorized is False
    assert_lossy_projection_conserved(
        claimed_lossy=True,
        receipts=(receipt,),
        subject_locator=receipt.retained_exact_source_locator,
    )


def test_lossless_receipt_rejects_claimed_collapses() -> None:
    with pytest.raises(ProjectionLossError, match="lossless"):
        mint_projection_loss_receipt(
            source_schema="lawvm.test.source.v1",
            source_root=_root("source"),
            target_schema="lawvm.test.target.v1",
            target_root=_root("target"),
            omitted_dimensions=("precision",),
            collapsed_distinctions=(),
            reversibility_class=ReversibilityClass.LOSSLESS,
            retained_exact_source_locator="lawvm.test:none",
        )


def test_lossy_reason_emits_projection_loss_receipt() -> None:
    reason = UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE
    assert reason_projection(reason) == "no_verifying_evidence"
    receipt = assert_reason_projection_conserved(reason)
    assert receipt is not None
    assert receipt.collapsed_distinctions[0].source_value == reason.value
    assert receipt.collapsed_distinctions[0].target_value == "no_verifying_evidence"
    assert (
        receipt.retained_exact_source_locator
        == f"lawvm.unresolved_reason:{reason.value}"
    )


def test_exact_reason_needs_no_projection_loss_receipt() -> None:
    reason = UnresolvedReason.WITNESS_DISAGREEMENT
    assert reason_projection(reason) == "witness_disagreement"
    assert assert_reason_projection_conserved(reason) is None
    assert reason_projection_loss(reason.value) is None


def test_universe_account_surfaces_projection_loss_receipts() -> None:
    account = UniverseAccount(
        units=(
            UnitRecord(
                unit_id="unit:1",
                classification="duplicate",
                disposition=Unresolved(
                    reason=UnresolvedReason.OWNERSHIP_CONFLICT,
                    required_action="deduplicate",
                ),
            ),
            UnitRecord(
                unit_id="unit:2",
                classification="matched",
                disposition=ReferenceExact(
                    reference_id="ref:unit:2",
                    equivalence_id="spec:strict_byte_identity",
                ),
            ),
        ),
        source_occurrences=(),
        reference_occurrences=(),
        source_lowering_id="source",
        reference_lowering_id="reference",
    )
    receipts = account.projection_loss_receipts()
    assert len(receipts) == 1
    assert receipts[0].collapsed_distinctions[0].source_value == (
        UnresolvedReason.OWNERSHIP_CONFLICT.value
    )
    assert account.projection_loss_receipts_root().startswith("sha256:")
