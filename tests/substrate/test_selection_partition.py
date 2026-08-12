"""Production-path guards for the finite selection partition seam."""

from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.substrate.selection import (
    FiniteSelectionBoundary,
    FiniteSelectionDataset,
    FiniteSelectionInterval,
    SelectionPartitionError,
    SelectionPartitionInput,
    SelectionPartitionResidual,
    SelectionPartitionResidualCode,
    derive_finite_selection_index,
    finite_v1_profiles,
    FiniteScopeQuery,
)


def _empty_dataset(
    *,
    effect_boundaries: tuple[FiniteSelectionBoundary, ...] = (),
    account_boundaries: tuple[FiniteSelectionBoundary, ...] = (),
) -> FiniteSelectionDataset:
    """A real finite selector input with no applicability facts."""

    return FiniteSelectionDataset(
        work_id="work:partition-fixture",
        source_bundle_root="sha256:partition-source",
        source_policy_id="policy:partition-fixture",
        effect_horizon=FiniteSelectionInterval("2020-01-01", "2023-01-01"),
        account_horizon=FiniteSelectionInterval("acct:1", "acct:3"),
        addresses=("section:1",),
        branches=("actual",),
        profiles=finite_v1_profiles()[:1],
        scope_queries=(FiniteScopeQuery(),),
        facts=(),
        effect_boundaries=effect_boundaries,
        account_boundaries=account_boundaries,
    )


def test_partition_input_commits_boundary_owner_and_is_permutation_invariant() -> None:
    horizon = FiniteSelectionInterval("2020-01-01", "2023-01-01")
    boundary = FiniteSelectionBoundary(
        token="2021-01-01",
        owner_ref="event:commencement",
    )
    owned = SelectionPartitionInput(
        axis="effect",
        horizon=horizon,
        boundaries=(boundary,),
    )
    permuted = SelectionPartitionInput(
        axis="effect",
        horizon=horizon,
        boundaries=(
            FiniteSelectionBoundary(
                token="2021-01-01",
                owner_ref="event:commencement",
            ),
        ),
    )
    foreign_owner = replace(boundary, owner_ref="event:other")
    foreign = SelectionPartitionInput(
        axis="effect",
        horizon=horizon,
        boundaries=(foreign_owner,),
    )

    assert owned.resolved
    assert owned.derive_cells() == (
        FiniteSelectionInterval("2020-01-01", "2021-01-01"),
        FiniteSelectionInterval("2021-01-01", "2023-01-01"),
    )
    assert owned.partition_root == permuted.partition_root
    assert owned.partition_root != foreign.partition_root
    assert owned.to_canonical_dict()["replay_authorized"] is False


def test_unresolved_boundary_is_retained_and_blocks_real_selector_path() -> None:
    residual = SelectionPartitionResidual(
        code=SelectionPartitionResidualCode.UNRESOLVED_BOUNDARY,
        subject="event:contingent",
        detail="contingent commencement has no typed account/effect boundary",
        axis="effect",
    )
    partition = SelectionPartitionInput(
        axis="effect",
        horizon=FiniteSelectionInterval("2020-01-01", "2023-01-01"),
        residuals=(residual,),
    )

    assert partition.all_residuals == (residual,)
    assert partition.blocking_residuals == (residual,)
    assert not partition.resolved
    with pytest.raises(SelectionPartitionError) as error:
        partition.derive_cells()
    assert error.value.residuals == (residual,)

    dataset = _empty_dataset(
        effect_boundaries=(
            FiniteSelectionBoundary(
                token="2024-01-01",
                owner_ref="event:outside-horizon",
            ),
        )
    )
    production_input = dataset.effect_partition_input
    assert production_input.all_residuals[0].code is SelectionPartitionResidualCode.BOUNDARY_OUTSIDE_HORIZON
    with pytest.raises(SelectionPartitionError) as production_error:
        derive_finite_selection_index(dataset)
    assert production_error.value.residuals == production_input.blocking_residuals


def test_account_partition_reaches_index_with_account_owned_boundary() -> None:
    dataset = _empty_dataset(
        account_boundaries=(
            FiniteSelectionBoundary(
                token="acct:2",
                owner_ref="account:event",
                axis="account",
            ),
        )
    )

    assert dataset.account_partition_input.resolved
    assert dataset.account_cells == (
        FiniteSelectionInterval("acct:1", "acct:2"),
        FiniteSelectionInterval("acct:2", "acct:3"),
    )
    index = derive_finite_selection_index(dataset)
    assert len(index.rows) == 2


def test_partition_rejects_cross_axis_boundary_without_silent_reroute() -> None:
    production_input = SelectionPartitionInput(
        axis="effect",
        horizon=FiniteSelectionInterval("2020-01-01", "2023-01-01"),
        boundaries=(
            FiniteSelectionBoundary(
                token="acct:2",
                owner_ref="account:event",
                axis="account",
            ),
        ),
    )

    assert production_input.all_residuals[0].code is SelectionPartitionResidualCode.BOUNDARY_AXIS_MISMATCH
    with pytest.raises(SelectionPartitionError) as error:
        production_input.derive_cells()
    assert error.value.residuals == production_input.blocking_residuals


def test_duplicate_boundary_owner_is_a_typed_blocking_residual() -> None:
    boundary = FiniteSelectionBoundary(
        token="2021-01-01",
        owner_ref="event:duplicate",
    )
    partition = SelectionPartitionInput(
        axis="effect",
        horizon=FiniteSelectionInterval("2020-01-01", "2023-01-01"),
        boundaries=(boundary, boundary),
    )

    assert any(
        item.code is SelectionPartitionResidualCode.DUPLICATE_BOUNDARY
        for item in partition.all_residuals
    )
    with pytest.raises(SelectionPartitionError):
        partition.derive_cells()
