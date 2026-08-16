from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.normative_table_geometry import (
    UKExplicitEmptySlotId,
    UKExplicitEmptySlotSeed,
    UKNormativeTableCellSeed,
    UKNormativeTableInput,
    UKTableCellId,
    UKTableColumnKey,
    UKTableCoordinate,
    UKTableIncarnationId,
    UKTableRowKey,
    UKTableGeometryUnavailable,
    UKHeaderAssociation,
    build_uk_fine_scale_table_geometry,
    build_uk_normative_table_geometry,
)
from lawvm.uk_legislation.normative_table_geometry_checker import (
    check_uk_normative_table_geometry,
    observe_uk_normative_table_transition,
)
from lawvm.uk_legislation.timeline_invariants_probe import (
    UKTimelineTableColumnSnapshotBinding,
    _uk_normative_table_geometry_observations,
    _uk_normative_table_geometry_target_table,
)


def _cell(text: str, **attrs: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CELL, text=text, attrs=attrs)


def _fine_table(*, inserted: bool = False, lexical_one: bool = False) -> IRNode:
    span_one = "01" if lexical_one else "1"
    if inserted:
        period_headings = (
            "Offence committed on or after 11 April 1983 and before 1 October 1992",
            "Offence committed on or after 1 May 1984 and before 1 October 1992",
            "Offence committed on or after 1 October 1992",
        )
        data = (
            ("1", "£25", "£50", "£200"),
            ("2", "£50", "£100", "£500"),
            ("3", "£200", "£400", "£1,000"),
            ("4", "£500", "£1,000", "£2,500"),
            ("5", "£1,000", "£2,000", "£5,000."),
        )
    else:
        period_headings = (
            "Offence committed on or after 11 April 1983 and before 1 October 1992",
            "Offence committed on or after 1 October 1992",
        )
        data = (
            ("1", "£25", "£200"),
            ("2", "£50", "£500"),
            ("3", "£200", "£1,000"),
            ("4", "£500", "£2,500"),
            ("5", "£1,000", "£5,000."),
        )
    rows = [
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                _cell("Level on the scale", rowspan="2", colspan=span_one),
                _cell("Amount of fine", colspan=str(len(period_headings))),
            ),
        ),
        IRNode(
            kind=IRNodeKind.ROW,
            children=tuple(_cell(value, rowspan=span_one, colspan=span_one) for value in period_headings),
        ),
    ]
    rows.extend(
        IRNode(
            kind=IRNodeKind.ROW,
            children=tuple(_cell(value, rowspan=span_one, colspan=span_one) for value in values),
        )
        for values in data
    )
    return IRNode(kind=IRNodeKind.TABLE, children=tuple(rows))


def _fine_result(table: IRNode, table_id: str = "ukpga/2020/17:section:122:fine"):
    return build_uk_fine_scale_table_geometry(
        table,
        table_id=UKTableIncarnationId(table_id),
    )


def _table_column_operation(target: LegalAddress, *, op_id: str = "column-op", sequence: int = 1) -> LegalOperation:
    selector = {
        "rule_id": "uk_effect_table_column_insert",
        "selector_mode": "between_columns",
        "after_column_index": 0,
        "before_column_index": 1,
    }
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=target,
        source=OperationSource(statute_id="ukpga/2022/32", effective="2022-06-28"),
        provenance_tags=(f"table_column_insert_selector:{json.dumps(selector)}",),
        witness_rule_id="uk_effect_table_column_insert",
    )


def _table_binding(
    operation: LegalOperation,
    *,
    snapshot_op_id: str = "snapshot-column-op",
) -> UKTimelineTableColumnSnapshotBinding:
    source_statute_id = operation.source.statute_id if operation.source is not None else ""
    return UKTimelineTableColumnSnapshotBinding(
        effective=operation.source.effective if operation.source is not None else "",
        logical_target=operation.target,
        physical_target=operation.target,
        source_statute_id=source_statute_id,
        group_id=str(operation.group_id or ""),
        operation_sequence=operation.sequence,
        source_op_id=operation.op_id,
        snapshot_op_id=snapshot_op_id,
        after_column_index=0,
        before_column_index=1,
        payload_row_count=1,
        inserted_row_count=1,
        adjusted_span_row_count=0,
    )


def test_fine_geometry_is_complete_and_lexical_span_defaults_are_semantic_noops() -> None:
    ordinary = _fine_result(_fine_table())
    lexical = _fine_result(_fine_table(lexical_one=True))
    assert not isinstance(ordinary, UKTableGeometryUnavailable)
    assert not isinstance(lexical, UKTableGeometryUnavailable)
    ordinary_check = check_uk_normative_table_geometry(ordinary)
    lexical_check = check_uk_normative_table_geometry(lexical)
    assert ordinary_check.complete is True
    assert lexical_check.complete is True
    assert len(ordinary.coordinate_ownership) == 21
    assert ordinary.geometry_root == lexical.geometry_root
    assert ordinary_check.recomputed_root == ordinary.geometry_root


def test_fine_geometry_records_column_insert_as_rooted_fanout() -> None:
    before = _fine_result(_fine_table())
    after = _fine_result(_fine_table(inserted=True))
    assert not isinstance(before, UKTableGeometryUnavailable)
    assert not isinstance(after, UKTableGeometryUnavailable)
    transition = observe_uk_normative_table_transition(
        "ukpga/2022/32:section:122:fine",
        before,
        after,
        rule_id="uk_replay_timeline_normative_table_geometry.v1",
    )
    assert transition.before_check.complete is True
    assert transition.after_check.complete is True
    assert transition.before_coordinate_count == 21
    assert transition.after_coordinate_count == 28
    assert transition.before_root != transition.after_root
    assert transition.replay_authorized is False
    assert transition.authorizes_mutation is False


def test_checker_catches_ownership_perturbation_without_builder_help() -> None:
    result = _fine_result(_fine_table())
    assert not isinstance(result, UKTableGeometryUnavailable)
    perturbed = replace(
        result,
        coordinate_ownership=tuple(reversed(result.coordinate_ownership)),
    )
    check = check_uk_normative_table_geometry(perturbed)
    assert check.complete is False
    assert any(issue.reason_code == "ownership_mismatch" for issue in check.issues)


def test_checker_catches_root_perturbation() -> None:
    result = _fine_result(_fine_table())
    assert not isinstance(result, UKTableGeometryUnavailable)
    check = check_uk_normative_table_geometry(
        replace(result, geometry_root="sha256:" + "0" * 64)
    )
    assert check.complete is False
    assert any(issue.reason_code == "geometry_root_mismatch" for issue in check.issues)


def test_generic_builder_distinguishes_explicit_empty_slot_from_empty_cell() -> None:
    rows = (UKTableRowKey("r1"), UKTableRowKey("r2"))
    columns = (UKTableColumnKey("c1"), UKTableColumnKey("c2"))
    table_id = UKTableIncarnationId("synthetic:table")
    empty_cell_input = UKNormativeTableInput(
        table_id=table_id,
        ordered_row_domain=rows,
        ordered_column_domain=columns,
        cells=tuple(
            UKNormativeTableCellSeed(
                UKTableCellId(f"cell:{row.value}:{column.value}"),
                "data",
                "" if row.value == "r2" and column.value == "c2" else "x",
                UKTableCoordinate(row, column),
            )
            for row in rows
            for column in columns
        ),
    )
    explicit_slot_input = replace(
        empty_cell_input,
        cells=empty_cell_input.cells[:-1],
        empty_slots=(
            UKExplicitEmptySlotSeed(
                UKExplicitEmptySlotId("hole:r2:c2"),
                UKTableCoordinate(rows[1], columns[1]),
                "synthetic.explicit_empty_slot",
            ),
        ),
    )
    empty_cell = build_uk_normative_table_geometry(empty_cell_input)
    explicit_slot = build_uk_normative_table_geometry(explicit_slot_input)
    assert not isinstance(empty_cell, UKTableGeometryUnavailable)
    assert not isinstance(explicit_slot, UKTableGeometryUnavailable)
    assert check_uk_normative_table_geometry(empty_cell).complete is True
    assert check_uk_normative_table_geometry(explicit_slot).complete is True
    assert empty_cell.geometry_root != explicit_slot.geometry_root
    assert explicit_slot.coordinate_ownership[-1].owner_kind == "empty_slot"


@pytest.mark.parametrize(
    ("attribute", "value"),
    (("rowspan", "0"), ("colspan", "oops")),
)
def test_fine_geometry_rejects_malformed_span_attributes(attribute: str, value: str) -> None:
    table = _fine_table()
    first_row = table.children[0]
    first_cell = first_row.children[0]
    malformed_cell = replace(first_cell, attrs={**dict(first_cell.attrs), attribute: value})
    malformed = replace(first_row, children=(malformed_cell, *first_row.children[1:]))
    result = _fine_result(replace(table, children=(malformed, *table.children[1:])))
    assert isinstance(result, UKTableGeometryUnavailable)
    assert result.issues[0].reason_code in {"malformed_span", "invalid_span"}


def test_fine_geometry_rejects_unbounded_span_attribute() -> None:
    table = _fine_table()
    first_row = table.children[0]
    first_cell = first_row.children[0]
    bounded = replace(
        first_cell,
        attrs={**dict(first_cell.attrs), "rowspan": "9" * 5000},
    )
    result = _fine_result(
        replace(table, children=(replace(first_row, children=(bounded, *first_row.children[1:])), *table.children[1:]))
    )
    assert isinstance(result, UKTableGeometryUnavailable)
    assert result.reason_code == "span_resource_bound"


def test_generic_builder_rejects_overlap_and_unowned_coordinates() -> None:
    rows = (UKTableRowKey("r1"), UKTableRowKey("r2"))
    columns = (UKTableColumnKey("c1"), UKTableColumnKey("c2"))
    table_id = UKTableIncarnationId("synthetic:invalid")
    result = build_uk_normative_table_geometry(
        UKNormativeTableInput(
            table_id=table_id,
            ordered_row_domain=rows,
            ordered_column_domain=columns,
            cells=(
                UKNormativeTableCellSeed(
                    UKTableCellId("a"),
                    "data",
                    "a",
                    UKTableCoordinate(rows[0], columns[0]),
                    row_span=2,
                    column_span=2,
                ),
                UKNormativeTableCellSeed(
                    UKTableCellId("b"),
                    "data",
                    "b",
                    UKTableCoordinate(rows[1], columns[1]),
                ),
            ),
        )
    )
    assert isinstance(result, UKTableGeometryUnavailable)
    assert result.reason_code == "overlapping_span"


def test_generic_builder_bounds_seed_families_before_coordinate_expansion() -> None:
    rows = (UKTableRowKey("r1"),)
    columns = (UKTableColumnKey("c1"),)
    table_id = UKTableIncarnationId("synthetic:bounded-input")
    cell = UKNormativeTableCellSeed(
        UKTableCellId("cell"),
        "data",
        "x",
        UKTableCoordinate(rows[0], columns[0]),
    )
    empty_slot = UKExplicitEmptySlotSeed(
        UKExplicitEmptySlotId("hole"),
        UKTableCoordinate(rows[0], columns[0]),
        "synthetic.explicit_empty_slot",
    )
    too_many_slots = build_uk_normative_table_geometry(
        UKNormativeTableInput(
            table_id=table_id,
            ordered_row_domain=rows,
            ordered_column_domain=columns,
            cells=(cell,),
            empty_slots=(empty_slot, empty_slot),
        )
    )
    assert isinstance(too_many_slots, UKTableGeometryUnavailable)
    assert too_many_slots.reason_code == "empty_slot_resource_bound"
    too_many_associations = build_uk_normative_table_geometry(
        UKNormativeTableInput(
            table_id=table_id,
            ordered_row_domain=rows,
            ordered_column_domain=columns,
            cells=(cell,),
            header_associations=(
                UKHeaderAssociation(UKTableCellId("cell"), UKTableCellId("other"), "column"),
                UKHeaderAssociation(UKTableCellId("cell"), UKTableCellId("other"), "column"),
            ),
        )
    )
    assert isinstance(too_many_associations, UKTableGeometryUnavailable)
    assert too_many_associations.reason_code == "header_association_resource_bound"


def test_checker_bounds_stored_association_domain_before_rehashing() -> None:
    result = _fine_result(_fine_table())
    assert not isinstance(result, UKTableGeometryUnavailable)
    bounded = replace(
        result,
        header_associations=result.header_associations * 2,
    )
    check = check_uk_normative_table_geometry(bounded)
    assert check.complete is False
    assert any(
        issue.reason_code == "header_association_resource_bound"
        for issue in check.issues
    )


def test_generic_builder_rejects_unbounded_domains_before_expansion() -> None:
    result = build_uk_normative_table_geometry(
        UKNormativeTableInput(
            table_id=UKTableIncarnationId("synthetic:wide"),
            ordered_row_domain=tuple(UKTableRowKey(f"r{index}") for index in range(257)),
            ordered_column_domain=(UKTableColumnKey("c1"),),
            cells=(),
        )
    )
    assert isinstance(result, UKTableGeometryUnavailable)
    assert result.reason_code == "domain_resource_bound"


def test_geometry_target_binding_preserves_compartment_and_duplicate_ordinals() -> None:
    target = LegalAddress(path=(("section", "122"),))
    body_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="122",
        children=(_fine_table(),),
    )
    supplement_section = replace(body_section)
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="synthetic",
        body=IRNode(kind=IRNodeKind.BODY, children=(body_section,)),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(supplement_section,),
            ),
        ),
    )
    body_operation = _table_column_operation(target)
    supplement_operation = _table_column_operation(
        replace(target, root="supplements"), op_id="supplement-op"
    )
    body_table = _uk_normative_table_geometry_target_table(
        statute,
        body_operation,
        table_id=UKTableIncarnationId("body-table"),
        binding=_table_binding(body_operation),
    )
    supplement_table = _uk_normative_table_geometry_target_table(
        statute,
        supplement_operation,
        table_id=UKTableIncarnationId("supplement-table"),
        binding=_table_binding(supplement_operation),
    )
    assert body_table is body_section.children[0]
    assert supplement_table is supplement_section.children[0]

    duplicate_body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.BLOCK, children=(body_section,)),
            IRNode(kind=IRNodeKind.BLOCK, children=(replace(body_section),)),
        ),
    )
    duplicate_statute = replace(statute, body=duplicate_body, supplements=())
    unresolved = _uk_normative_table_geometry_target_table(
        duplicate_statute,
        body_operation,
        table_id=UKTableIncarnationId("duplicate-table"),
        binding=_table_binding(body_operation),
    )
    assert isinstance(unresolved, UKTableGeometryUnavailable)
    assert unresolved.reason_code == "target_scope_unresolved"
    ordinal_operation = _table_column_operation(
        LegalAddress(path=(("section", "122"),), ordinals=((0, 2),)),
        op_id="ordinal-op",
    )
    ordinal_table = _uk_normative_table_geometry_target_table(
        duplicate_statute,
        ordinal_operation,
        table_id=UKTableIncarnationId("ordinal-table"),
        binding=_table_binding(ordinal_operation),
    )
    assert ordinal_table is duplicate_body.children[1].children[0].children[0]


def test_geometry_observer_requires_one_landed_snapshot_per_operation() -> None:
    section = IRNode(kind=IRNodeKind.SECTION, label="122", children=(_fine_table(),))
    statute = IRStatute(
        statute_id="ukpga/2020/17",
        title="synthetic",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )
    operation = _table_column_operation(LegalAddress(path=(("section", "122"),)))
    missing_snapshot = _uk_normative_table_geometry_observations(
        statute, statute, (operation,), (), ()
    )
    assert missing_snapshot[0].before_check.complete is False
    assert missing_snapshot[0].before_check.issues[0].reason_code == "landed_snapshot_unavailable"
    multiple = _uk_normative_table_geometry_observations(
        statute,
        statute,
        (operation, replace(operation, op_id="column-op-2", sequence=2)),
        (),
        (),
    )
    assert len(multiple) == 2
    assert all(
        item.before_check.issues[0].reason_code == "multiple_operations_unresolved"
        for item in multiple
    )
    prior = replace(
        operation,
        op_id="prior-section-operation",
        sequence=0,
        witness_rule_id="uk_effect_table_row_insert",
    )
    unisolated = _uk_normative_table_geometry_observations(
        statute,
        statute,
        (prior, operation),
        (),
        (),
    )
    assert unisolated[0].before_check.issues[0].reason_code == "operation_stream_unisolated"
    with_snapshot = _uk_normative_table_geometry_observations(
        statute,
        statute,
        (prior, operation),
        (
            replace(
                operation,
                op_id="uk_snapshot_section_122_column-op",
                witness_rule_id="uk_replay_physical_snapshot_path_bound",
            ),
        ),
        (_table_binding(operation, snapshot_op_id="uk_snapshot_section_122_column-op"),),
    )
    assert with_snapshot[0].before_check.issues[0].reason_code == "operation_stream_unisolated"


@pytest.mark.skipif(
    not (Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive").exists(),
    reason="UK farchive is not available",
)
def test_real_archive_fine_scale_column_insert_reaches_production_observer(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_TIMELINE_INVARIANTS_PROBE", "1")
    monkeypatch.setenv("LAWVM_UK_GUARD_LIVENESS", "1")
    from farchive import Farchive

    from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
    from lawvm.uk_legislation.enacted_base_loader import load_enacted_base
    from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
    from lawvm.uk_legislation.replay_executor import replay_uk_ops
    from lawvm.uk_legislation.source_context import evict_source_root_caches
    from lawvm.uk_legislation.timeline_invariants_probe import UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_KIND
    from lawvm.uk_legislation.uk_amendment_replay import compile_effect_to_ir_ops

    db_path = Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive"
    with Farchive(str(db_path), readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/2020/17", archive)
        effect = next(
            item
            for item in effects
            if item.effect_id == "key-299cf71156b4449409951628afdd5f42"
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        assert selection.extracted_el is not None
        source_root = selection.source_context.root if selection.source_context else None
        try:
            rejections: list[dict[str, object]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=source_root,
                lowering_rejections_out=rejections,
                allow_payload_identity_synthesis=False,
            )
            assert len(ops) == 1
            assert ops[0].witness_rule_id == "uk_effect_table_column_insert"
            base_url = "https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml"
            enacted_bytes = archive.get(base_url)
            assert enacted_bytes is not None
            base = load_enacted_base(
                "ukpga/2020/17",
                enacted_bytes,
                archive,
                source_path=base_url,
            ).base_ir
            snapshots = []
            adjudications = []
            replayed = replay_uk_ops(
                base,
                ops,
                allow_oracle_alignment=False,
                lo_ops_out=snapshots,
                adjudications_out=adjudications,
            )
            geometry_rows = [
                row
                for row in adjudications
                if row.kind == UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_KIND
            ]
            assert len(geometry_rows) == 1
            detail = geometry_rows[0].detail
            assert detail["reason_code"] == "geometry_checked"
            assert detail["before_coordinate_count"] == 21
            assert detail["after_coordinate_count"] == 28
            assert detail["before_state_witness"] == "single_operation_input_base_prestate.v1"
            assert detail["replay_authorized"] is False
            assert detail["authorizes_mutation"] is False
            assert detail["operation_id"] == ops[0].op_id
            assert detail["snapshot_id"]
            violating_snapshots = [snapshots[0]]
            violating_adjudications = []
            replay_uk_ops(
                base,
                ops,
                allow_oracle_alignment=False,
                lo_ops_out=violating_snapshots,
                adjudications_out=violating_adjudications,
            )
            violating_geometry = [
                row
                for row in violating_adjudications
                if row.kind == UK_TIMELINE_NORMATIVE_TABLE_GEOMETRY_KIND
            ]
            assert len(violating_geometry) == 1
            assert violating_geometry[0].detail["reason_code"] == "geometry_unavailable"
            assert any(
                "landed_snapshot_unavailable" in issue
                for issue in violating_geometry[0].detail["before_issues"]
            )
        finally:
            if source_root is not None:
                evict_source_root_caches(source_root)
