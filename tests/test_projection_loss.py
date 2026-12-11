"""Falsifiers for projection-loss receipts and the declared reason projection."""

import pytest

from lawvm.core.assessment_bundle import (
    UnitRecord,
    UniverseAccount,
)
from lawvm.core.projection_loss import (
    CollapsedDistinction,
    ProjectionLossError,
    ReasonProjection,
    ReversibilityClass,
    assert_lossy_projection_conserved,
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


def _projection(
    *,
    overrides: dict[str, str] | None = None,
    collapsed: frozenset[str] = frozenset(),
) -> ReasonProjection:
    """A synthetic target vocabulary: identity by default, ``overrides`` rename members."""

    renaming = overrides or {}
    return ReasonProjection(
        target_schema="lawvm.test.reason_target.v1",
        target_dimension="test_reason",
        mapping_version="lawvm.test.reason_projection.v1",
        tokens=tuple(
            (member.value, renaming.get(member.value, member.value))
            for member in UnresolvedReason
        ),
        collapsed=collapsed,
    )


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


def test_collapsed_reason_emits_projection_loss_receipt() -> None:
    projection = _projection(
        overrides={"independent_path_unavailable": "no_verifying_evidence"},
        collapsed=frozenset({"independent_path_unavailable"}),
    )
    reason = UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE
    assert projection.project(reason) == "no_verifying_evidence"
    receipt = projection.assert_conserved(reason)
    assert receipt is not None
    assert receipt.source_schema == "lawvm.unresolved_reason.v1"
    assert receipt.target_schema == "lawvm.test.reason_target.v1"
    assert receipt.mapping_version == "lawvm.test.reason_projection.v1"
    assert receipt.omitted_dimensions == ("lawvm_unresolved_reason_exact_member",)
    assert receipt.collapsed_distinctions[0].source_value == reason.value
    assert receipt.collapsed_distinctions[0].target_value == "no_verifying_evidence"
    assert (
        receipt.retained_exact_source_locator
        == f"lawvm.unresolved_reason:{reason.value}"
    )
    assert receipt.authorizes_mutation is False
    assert receipt.replay_authorized is False


def test_exact_reason_needs_no_projection_loss_receipt() -> None:
    projection = _projection()
    reason = UnresolvedReason.WITNESS_DISAGREEMENT
    assert projection.token(reason) == "witness_disagreement"
    assert projection.assert_conserved(reason) is None
    assert projection.receipt(reason) is None


def test_projection_refuses_a_renaming_without_a_declared_collapse() -> None:
    """Strongest falsifier on the declaration: a silently narrowed target vocabulary fails."""

    with pytest.raises(ProjectionLossError, match="silent loss"):
        _projection(overrides={"independent_path_unavailable": "no_verifying_evidence"})


def test_projection_refuses_a_collapse_that_drops_no_distinction() -> None:
    with pytest.raises(ProjectionLossError, match="drops no distinction"):
        _projection(collapsed=frozenset({"witness_disagreement"}))


def test_projection_refuses_a_collapse_of_a_non_member() -> None:
    with pytest.raises(ProjectionLossError, match="not projected source reasons"):
        _projection(collapsed=frozenset({"not_a_lawvm_reason"}))


def test_projection_must_be_total_over_the_closed_vocabulary() -> None:
    with pytest.raises(ProjectionLossError, match="not total"):
        ReasonProjection(
            target_schema="lawvm.test.reason_target.v1",
            target_dimension="test_reason",
            mapping_version="lawvm.test.reason_projection.v1",
            tokens=((UnresolvedReason.WITNESS_DISAGREEMENT.value, "witness_disagreement"),),
            collapsed=frozenset(),
        )


def test_projection_refuses_a_non_member_token_and_a_duplicate() -> None:
    members = tuple((member.value, member.value) for member in UnresolvedReason)
    with pytest.raises(ProjectionLossError, match="non-member"):
        ReasonProjection(
            target_schema="lawvm.test.reason_target.v1",
            target_dimension="test_reason",
            mapping_version="lawvm.test.reason_projection.v1",
            tokens=(*members, ("invented_reason", "invented_reason")),
            collapsed=frozenset(),
        )
    with pytest.raises(ProjectionLossError, match="declared twice"):
        ReasonProjection(
            target_schema="lawvm.test.reason_target.v1",
            target_dimension="test_reason",
            mapping_version="lawvm.test.reason_projection.v1",
            tokens=(*members, (UnresolvedReason.HUMAN_REQUIRED.value, "human_required")),
            collapsed=frozenset(),
        )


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
    projection = _projection(
        overrides={
            "ownership_conflict": "source_ambiguous",
            "within_source_contradiction": "source_ambiguous",
        },
        collapsed=frozenset({"ownership_conflict", "within_source_contradiction"}),
    )
    receipts = account.projection_loss_receipts(projection)
    assert len(receipts) == 1
    assert receipts[0].collapsed_distinctions[0].source_value == (
        UnresolvedReason.OWNERSHIP_CONFLICT.value
    )
    assert account.projection_loss_receipts_root(projection).startswith("sha256:")


def test_account_receipts_are_order_independent() -> None:
    projection = _projection(
        overrides={
            "ownership_conflict": "source_ambiguous",
            "within_source_contradiction": "source_ambiguous",
            "position_unverified": "no_verifying_evidence",
            "empty_no_claim": "no_verifying_evidence",
        },
        collapsed=frozenset(
            {
                "ownership_conflict",
                "within_source_contradiction",
                "position_unverified",
                "empty_no_claim",
            }
        ),
    )
    units = tuple(
        UnitRecord(
            unit_id=f"unit:{reason.value}",
            classification="duplicate",
            disposition=Unresolved(reason=reason, required_action="deduplicate"),
        )
        for reason in (
            UnresolvedReason.OWNERSHIP_CONFLICT,
            UnresolvedReason.EMPTY_NO_CLAIM,
            UnresolvedReason.WITHIN_SOURCE_CONTRADICTION,
            UnresolvedReason.POSITION_UNVERIFIED,
        )
    )

    def account(rows: tuple[UnitRecord, ...]) -> UniverseAccount:
        return UniverseAccount(
            units=rows,
            source_occurrences=(),
            reference_occurrences=(),
            source_lowering_id="source",
            reference_lowering_id="reference",
        )

    forward = account(units)
    reversed_units = account(tuple(reversed(units)))
    assert forward.projection_loss_receipts(projection) == (
        reversed_units.projection_loss_receipts(projection)
    )
    assert len(forward.projection_loss_receipts(projection)) == 4
    assert forward.projection_loss_receipts_root(
        projection
    ) == reversed_units.projection_loss_receipts_root(projection)
