"""FS6 side-by-side selection crosswalk and residual accounting tests."""

from __future__ import annotations

from dataclasses import replace

from lawvm.substrate.selection import (
    FiniteApplicabilityFact,
    FiniteSelectionDataset,
    FiniteSelectionInterval,
    FinitePrecedenceEvidence,
    FiniteScopeQuery,
    ScopePredicate,
    SelectionRow,
    TemporalBasis,
    derive_finite_selection_index,
    finite_v1_profiles,
)
from lawvm.substrate.selection_qualification import (
    SelectionCellCrosswalk,
    SelectionParityClassification,
    SelectionParityIssueCode,
    SelectionParityStatus,
    qualify_selection_parity,
)


def _dataset() -> FiniteSelectionDataset:
    fact = FiniteApplicabilityFact(
        work_id="work:qualification",
        address_id="section:1",
        node_version_id="node:v1",
        content_leaf_hash="leaf:node:v1",
        branch_id="actual",
        effect_interval=FiniteSelectionInterval("2020-01-01", "2022-01-01"),
        enactment_interval=FiniteSelectionInterval("2019-01-01", "2022-01-01"),
        account_interval=FiniteSelectionInterval("acct:1", "acct:2"),
        rail="permanent",
        scope_predicate=ScopePredicate(dimensions={}),
        precedence_class="same_rail_latest",
        precedence=FinitePrecedenceEvidence(source_id="source:one", source_order=1),
        temporal_basis=TemporalBasis(kind="fixed_date"),
        produced_by_transition_id="transition:one",
    )
    return FiniteSelectionDataset(
        work_id="work:qualification",
        source_bundle_root="sha256:source-bundle",
        source_policy_id="policy:qualification",
        effect_horizon=FiniteSelectionInterval("2020-01-01", "2022-01-01"),
        account_horizon=FiniteSelectionInterval("acct:1", "acct:2"),
        addresses=("section:1",),
        branches=("actual",),
        profiles=finite_v1_profiles()[:1],
        scope_queries=(FiniteScopeQuery(),),
        facts=(fact,),
    )


def _legacy_row(index) -> SelectionRow:
    finite = next(iter(index.rows.values()))
    return SelectionRow(
        work_id=finite.cell.work_id,
        query_profile_id=finite.cell.profile_id,
        branch_id=finite.cell.branch_id,
        address_id=finite.cell.address_id,
        scope_query_id=finite.cell.scope_query_id,
        effect_interval=(finite.cell.effect_interval.start, finite.cell.effect_interval.end),
        account_interval=(finite.cell.account_interval.start, finite.cell.account_interval.end),
        source_policy_id=finite.cell.source_policy_id,
        selection_status=finite.status.value,
        selected_node_version_id=finite.selected_node_version_id,
        required_scope_dimensions=finite.required_scope_dimensions,
        block_reason=finite.block_reason,
    )


def test_side_by_side_crosswalk_is_exact_when_typed_rows_agree() -> None:
    index = derive_finite_selection_index(_dataset())
    legacy = _legacy_row(index)
    cell_id = next(iter(index.rows))
    report = qualify_selection_parity(
        (legacy,),
        index,
        (SelectionCellCrosswalk(legacy.selection_key, cell_id),),
    )

    assert report.status is SelectionParityStatus.EXACT
    assert report.qualified
    assert report.compared_cells == 1
    assert report.replay_authorized is False


def test_unmapped_and_changed_rows_remain_classifiable_residuals() -> None:
    index = derive_finite_selection_index(_dataset())
    legacy = replace(_legacy_row(index), selected_node_version_id="node:wrong")
    cell_id = next(iter(index.rows))
    report = qualify_selection_parity(
        (legacy,),
        index,
        (SelectionCellCrosswalk(legacy.selection_key, cell_id),),
    )

    assert report.status is SelectionParityStatus.INCOMPLETE_CROSSWALK
    assert not report.qualified
    assert report.issues
    assert report.issues[0].classification is None

    classified = qualify_selection_parity(
        (legacy,),
        index,
        (SelectionCellCrosswalk(legacy.selection_key, cell_id),),
        classifications={
            report.issues[0].issue_id: SelectionParityClassification.FINITE_SELECTOR_DEFECT
        },
    )
    assert classified.status is SelectionParityStatus.CLASSIFIED
    assert not classified.qualified


def test_changed_coordinate_is_typed_delta_and_cannot_be_exact() -> None:
    index = derive_finite_selection_index(_dataset())
    legacy = replace(_legacy_row(index), address_id="section:changed")
    cell_id = next(iter(index.rows))

    report = qualify_selection_parity(
        (legacy,),
        index,
        (SelectionCellCrosswalk(legacy.selection_key, cell_id),),
    )

    assert report.status is SelectionParityStatus.INCOMPLETE_CROSSWALK
    assert not report.qualified
    assert [issue.code for issue in report.issues] == [
        SelectionParityIssueCode.COORDINATE_MISMATCH
    ]


def test_missing_crosswalk_is_not_silently_treated_as_empty_selection() -> None:
    index = derive_finite_selection_index(_dataset())
    legacy = _legacy_row(index)
    report = qualify_selection_parity(legacy_rows=(legacy,), finite_index=index, crosswalk=())

    assert report.status is SelectionParityStatus.INCOMPLETE_CROSSWALK
    assert any(issue.subject == next(iter(index.rows)) for issue in report.issues)
    assert any(issue.code.value.endswith("missing_finite_row") for issue in report.issues)


def test_duplicate_legacy_rows_are_retained_as_a_typed_delta() -> None:
    index = derive_finite_selection_index(_dataset())
    legacy = _legacy_row(index)
    report = qualify_selection_parity(
        legacy_rows=(legacy, legacy),
        finite_index=index,
        crosswalk=(SelectionCellCrosswalk(legacy.selection_key, next(iter(index.rows))),),
    )

    assert report.status is SelectionParityStatus.INCOMPLETE_CROSSWALK
    assert any(
        issue.code.value.endswith("duplicate_legacy_row")
        for issue in report.issues
    )
