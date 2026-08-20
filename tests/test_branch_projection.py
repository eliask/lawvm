from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.branch_authority import BranchGraphEdge, LegalBranch
from lawvm.core.branch_projection import (
    BranchImpactProjection,
    BranchImpactRow,
    branch_impact_projection_from_edges,
    branch_impact_projection_from_operations,
    enrich_branch_impact_projection_texts,
)
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import StructuralAction

def _branch_source(branch_id: str) -> OperationSource:
    return OperationSource(
        statute_id="proposal/example/2026/1",
        authority_layer="proposal",
        legal_status="unknown",
        branch_id=branch_id,
        scenario_id="if_enacted_as_introduced",
    )


def _operation(
    op_id: str,
    *,
    action: StructuralAction,
    source: OperationSource,
    section: str = "1",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=action,
        target=LegalAddress(path=(("section", section),)),
        source=source,
    )


def test_branch_impact_row_detail_default_is_frozen_dict() -> None:
    row = BranchImpactRow(
        row_id="row-default-detail",
        branch_id="proposal:example:2026-1",
        edge_kind="would_amend",
        target_statute_id="base/1",
    )
    assert type(row.detail) is FrozenDict
    assert row.detail == FrozenDict()


def test_branch_impact_row_detail_does_not_alias_caller_dict() -> None:
    caller_owned: dict[str, object] = {"witnesses": ["source"]}
    row = BranchImpactRow(
        row_id="row-alias",
        branch_id="proposal:example:2026-1",
        edge_kind="would_amend",
        target_statute_id="base/1",
        detail=cast(Any, caller_owned),
    )
    assert row.detail is not caller_owned


def test_branch_impact_row_survives_caller_dict_mutation_after_construct() -> None:
    caller_owned: dict[str, object] = {"witnesses": ["source"]}
    row = BranchImpactRow(
        row_id="row-mutation",
        branch_id="proposal:example:2026-1",
        edge_kind="would_amend",
        target_statute_id="base/1",
        detail=cast(Any, caller_owned),
    )
    expected = row.detail
    caller_owned["extra"] = "injected"
    caller_owned["witnesses"] = ["mutated"]
    assert row.detail == expected
    assert row.detail["witnesses"] == ("source",)


def test_branch_impact_row_detail_nested_mutation_is_blocked() -> None:
    row = BranchImpactRow(
        row_id="row-immutable",
        branch_id="proposal:example:2026-1",
        edge_kind="would_amend",
        target_statute_id="base/1",
        detail=cast(Any, {"witnesses": ["source"]}),
    )
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, row.detail)["witnesses"] = ("mutated",)


def test_branch_impact_projection_from_edges_filters_and_orders_branch_rows() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        scenario_id="if_enacted_as_introduced",
        source_artifact_id="proposal/example/2026/1",
    )
    other_branch = LegalBranch(
        branch_id="proposal:example:2026-2",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/2",
    )
    later_edge = BranchGraphEdge(
        branch_id=branch.branch_id,
        edge_kind="would_replace",
        scenario_id=branch.scenario_id,
        source_artifact_id="proposal/example/2026/1",
        source_unit_id="clause:2",
        target_statute_id="base/1",
        target_address="section:2",
        operation_id="op-2",
    )
    earlier_edge = BranchGraphEdge(
        branch_id=branch.branch_id,
        edge_kind="would_insert",
        scenario_id=branch.scenario_id,
        source_artifact_id="proposal/example/2026/1",
        source_unit_id="clause:1",
        target_statute_id="base/1",
        target_address="section:1",
        operation_id="op-1",
    )
    ignored_edge = BranchGraphEdge(
        branch_id=other_branch.branch_id,
        edge_kind="would_repeal",
        target_statute_id="base/1",
        operation_id="op-other",
    )

    projection = branch_impact_projection_from_edges(
        branch,
        [later_edge, ignored_edge, earlier_edge],
    )
    data = cast(dict[str, Any], projection.to_dict())

    assert [row.row_id for row in projection.rows] == [
        "proposal:example:2026-1:if_enacted_as_introduced:would_insert:op-1",
        "proposal:example:2026-1:if_enacted_as_introduced:would_replace:op-2",
    ]
    assert data["branch"]["branch_id"] == "proposal:example:2026-1"
    assert data["rows"][0]["scenario_id"] == "if_enacted_as_introduced"
    assert data["rows"][0]["target_address"] == "section:1"
    assert data["rows"][1]["source_unit_id"] == "clause:2"


def test_branch_impact_row_requires_target_statute() -> None:
    with pytest.raises(ValueError, match="target_statute_id"):
        BranchImpactRow(
            row_id="row-1",
            branch_id="proposal:example:2026-1",
            edge_kind="would_amend",
            target_statute_id="",
        )


def test_branch_impact_row_requires_status_and_mapping_detail() -> None:
    with pytest.raises(ValueError, match="status"):
        BranchImpactRow(
            row_id="row-1",
            branch_id="proposal:example:2026-1",
            edge_kind="would_amend",
            target_statute_id="base/1",
            projection_status="",
        )


def test_branch_impact_projection_rejects_untyped_and_blank_scalars() -> None:
    with pytest.raises(TypeError, match="BranchImpactRow.row_id.*string"):
        BranchImpactRow(
            row_id=cast(Any, 1),
            branch_id="proposal:example:2026-1",
            edge_kind="would_amend",
            target_statute_id="base/1",
        )
    with pytest.raises(ValueError, match="BranchImpactRow.scenario_id.*empty or non-blank"):
        BranchImpactRow(
            row_id="row-1",
            branch_id="proposal:example:2026-1",
            edge_kind="would_amend",
            target_statute_id="base/1",
            scenario_id=" ",
        )
    with pytest.raises(TypeError, match="BranchImpactRow.current_text.*string"):
        BranchImpactRow(
            row_id="row-1",
            branch_id="proposal:example:2026-1",
            edge_kind="would_amend",
            target_statute_id="base/1",
            current_text=cast(Any, False),
        )
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )
    with pytest.raises(TypeError, match="BranchImpactProjection.message.*string"):
        BranchImpactProjection(branch=branch, message=cast(Any, 1))


def test_branch_impact_details_reject_nonstring_keys() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )
    row = BranchImpactRow(
        row_id="row-detail",
        branch_id=branch.branch_id,
        edge_kind="would_amend",
        target_statute_id="base/1",
    )
    projection = BranchImpactProjection(branch=branch, rows=(row,))

    with pytest.raises(
        TypeError,
        match=r"branch_projection\.row_detail_mapping",
    ):
        replace(row, detail=cast(Any, {1: "malformed witness"}))
    with pytest.raises(
        TypeError,
        match=r"branch_projection\.projection_detail_mapping",
    ):
        replace(projection, detail=cast(Any, {1: "malformed witness"}))


def test_branch_impact_wire_projection_rejects_unsupported_detail() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )
    row = BranchImpactRow(
        row_id="row-wire",
        branch_id=branch.branch_id,
        edge_kind="would_amend",
        target_statute_id="base/1",
    )
    projection = BranchImpactProjection(branch=branch, rows=(row,))

    with pytest.raises(
        TypeError,
        match=r"BranchImpactRow\.detail\.unsupported",
    ):
        replace(row, detail=cast(Any, {"unsupported": object()}))
    with pytest.raises(
        TypeError,
        match=r"BranchImpactProjection\.detail\.unsupported",
    ):
        replace(projection, detail=cast(Any, {"unsupported": object()}))

    with pytest.raises(
        TypeError,
        match=r"branch_projection\.projection_detail_mapping",
    ):
        replace(projection, detail=cast(Any, None))


def test_branch_impact_projection_validates_envelope() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )

    with pytest.raises(ValueError, match="status"):
        BranchImpactProjection(branch=branch, projection_status="")


def test_branch_impact_projection_rejects_row_branch_or_scenario_mismatch() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        scenario_id="if_enacted_as_introduced",
        source_artifact_id="proposal/example/2026/1",
    )

    with pytest.raises(ValueError, match="branch_id and scenario_id"):
        BranchImpactProjection(
            branch=branch,
            rows=(
                BranchImpactRow(
                    row_id="wrong-branch",
                    branch_id="proposal:example:other",
                    scenario_id=branch.scenario_id,
                    edge_kind="would_amend",
                    target_statute_id="base/1",
                ),
            ),
        )

    with pytest.raises(ValueError, match="branch_id and scenario_id"):
        BranchImpactProjection(
            branch=branch,
            rows=(
                BranchImpactRow(
                    row_id="wrong-scenario",
                    branch_id=branch.branch_id,
                    scenario_id="if_enacted_as_amended",
                    edge_kind="would_amend",
                    target_statute_id="base/1",
                ),
            ),
        )


def test_branch_impact_projection_rejects_duplicate_row_ids() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )
    row = BranchImpactRow(
        row_id="duplicate-row",
        branch_id=branch.branch_id,
        edge_kind="would_amend",
        target_statute_id="base/1",
    )

    with pytest.raises(ValueError, match=r"unique row_id.*branch_projection\.row_identity"):
        BranchImpactProjection(branch=branch, rows=(row, row))


def test_idless_branch_edge_row_id_is_stable_across_input_position() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )
    idless = BranchGraphEdge(
        branch_id=branch.branch_id,
        edge_kind="would_replace",
        target_statute_id="base/1",
        target_address="section:1",
    )
    other = BranchGraphEdge(
        branch_id=branch.branch_id,
        edge_kind="would_replace",
        target_statute_id="base/1",
        target_address="section:2",
        operation_id="op-2",
    )

    alone = branch_impact_projection_from_edges(branch, (idless,))
    mixed = branch_impact_projection_from_edges(branch, (other, idless))
    mixed_row = next(row for row in mixed.rows if row.target_address == "section:1")

    assert mixed_row.row_id == alone.rows[0].row_id
    assert "would_replace:1" not in mixed_row.row_id


def test_idless_duplicate_branch_edges_fail_instead_of_using_ordinals() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )
    edge = BranchGraphEdge(
        branch_id=branch.branch_id,
        edge_kind="would_replace",
        target_statute_id="base/1",
        target_address="section:1",
    )

    with pytest.raises(ValueError, match=r"unique row_id.*branch_projection\.row_identity"):
        branch_impact_projection_from_edges(branch, (edge, edge))


def test_branch_impact_projection_normalizes_rows_and_freezes_detail() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )
    row_detail = {"witnesses": ["source"]}
    row = BranchImpactRow(
        row_id="row-1",
        branch_id=branch.branch_id,
        edge_kind="would_amend",
        target_statute_id="base/1",
        detail=cast(Any, row_detail),
    )
    rows = [row]

    projection = BranchImpactProjection(
        branch=branch,
        rows=cast(Any, rows),
        detail=cast(Any, {"projection": {"ids": ["row-1"]}}),
    )

    rows.clear()
    row_detail["witnesses"].append("mutated")

    assert projection.rows == (row,)
    assert isinstance(row.detail, FrozenDict)
    row_detail_frozen = cast(Any, row.detail)
    projection_detail_frozen = cast(Any, projection.detail)
    assert row_detail_frozen["witnesses"] == ("source",)
    assert projection_detail_frozen["projection"]["ids"] == ("row-1",)


def test_branch_impact_projection_from_operations_uses_branch_edge_mapping() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        scenario_id="if_enacted_as_introduced",
        source_artifact_id="proposal/example/2026/1",
    )
    source = _branch_source(branch.branch_id)
    projection = branch_impact_projection_from_operations(
        branch,
        (
            _operation("op-replace", action=StructuralAction.REPLACE, source=source),
            _operation("op-insert", action=StructuralAction.INSERT, source=source, section="2"),
        ),
        target_statute_id="base/1",
    )

    assert [(row.edge_kind, row.operation_id, row.target_address) for row in projection.rows] == [
        ("would_replace", "op-replace", "section:1"),
        ("would_insert", "op-insert", "section:2"),
    ]
    assert {row.scenario_id for row in projection.rows} == {"if_enacted_as_introduced"}


def test_branch_impact_projection_from_edges_filters_scenario_mismatches() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        scenario_id="if_enacted_as_introduced",
        source_artifact_id="proposal/example/2026/1",
    )

    projection = branch_impact_projection_from_edges(
        branch,
        (
            BranchGraphEdge(
                branch_id=branch.branch_id,
                scenario_id=branch.scenario_id,
                edge_kind="would_replace",
                target_statute_id="base/1",
                operation_id="kept",
            ),
            BranchGraphEdge(
                branch_id=branch.branch_id,
                scenario_id="if_enacted_as_amended",
                edge_kind="would_replace",
                target_statute_id="base/1",
                operation_id="rejected",
            ),
        ),
    )

    assert tuple(row.operation_id for row in projection.rows) == ("kept",)


def test_enrich_branch_impact_projection_texts_uses_target_keys_without_lookup() -> None:
    branch = LegalBranch(
        branch_id="proposal:example:2026-1",
        authority_layer="proposal",
        source_artifact_id="proposal/example/2026/1",
    )
    projection = branch_impact_projection_from_edges(
        branch,
        (
            BranchGraphEdge(
                branch_id=branch.branch_id,
                edge_kind="would_replace",
                target_statute_id="base/1",
                target_address="section:1",
                operation_id="op-1",
            ),
        ),
    )

    enriched = enrich_branch_impact_projection_texts(
        projection,
        current_text_by_target={"base/1#section:1": "current text"},
        branch_text_by_target={"base/1#section:1": "branch text"},
    )

    assert enriched.rows[0].current_text == "current text"
    assert enriched.rows[0].branch_text == "branch text"
    assert projection.rows[0].current_text == ""
