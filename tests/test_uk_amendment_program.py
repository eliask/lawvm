from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.uk_legislation.amendment_program import (
    UKOrderingAdmissionReport,
    UKProgramConflict,
    UKProgramConflictRule,
    UKProgramEdgeRule,
    UKProgramOperation,
    build_uk_amendment_program,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline


def _op(
    op_id: str,
    action: StructuralAction,
    target: LegalAddress,
    *,
    sequence: int = 0,
    source_statute: str = "ukpga/2020/1",
    effective: str = "2020-01-01",
    payload: IRNode | None = None,
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=action,
        target=target,
        payload=payload,
        source=OperationSource(
            statute_id=source_statute,
            effective=effective,
        ),
    )


def test_program_operation_rejects_untyped_target_and_identity() -> None:
    with pytest.raises(TypeError, match="operation_key must be text"):
        UKProgramOperation(
            operation_key=cast(Any, 17),
            op_id="op-1",
            sequence=0,
            action="replace",
            target=LegalAddress(path=(("section", "1"),)),
            destination=None,
            source_statute_id="ukpga/test/1",
            source_effective="2020-01-01",
            group_id="",
            witness_rule_id="",
        )
    with pytest.raises(TypeError, match="target must be LegalAddress"):
        UKProgramOperation(
            operation_key="a" * 64,
            op_id="op-1",
            sequence=0,
            action="replace",
            target=cast(Any, "section:1"),
            destination=None,
            source_statute_id="ukpga/test/1",
            source_effective="2020-01-01",
            group_id="",
            witness_rule_id="",
        )


def test_program_admission_rejects_untyped_partition_members() -> None:
    with pytest.raises(TypeError, match="accepted_operation_keys must be a tuple"):
        UKOrderingAdmissionReport(
            input_operation_count=1,
            accepted_operation_keys=cast(Any, ["a" * 64]),
            rejected_operation_keys=(),
            edges=(),
            conflicts=(),
            cycles=(),
            duplicate_operation_keys=(),
            missing_dependency_operation_keys=(),
        )


def test_program_conflict_rejects_untyped_rule() -> None:
    with pytest.raises(TypeError, match="conflict rule"):
        UKProgramConflict(
            rule=cast(Any, "same_moment_incompatible_target"),
            operation_keys=("a" * 64,),
            reason="conflict",
        )


def test_program_names_insert_before_descendant_edit_and_is_permutation_stable() -> None:
    section = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    insert = _op(
        "insert-parent",
        StructuralAction.INSERT,
        section,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
    )
    edit = _op("edit-child", StructuralAction.REPLACE, child)

    first = build_uk_amendment_program("ukpga/test/1", (edit, insert))
    second = build_uk_amendment_program("ukpga/test/1", (insert, edit))

    assert first.account_root == second.account_root
    edge_rules = {(edge.before_key, edge.after_key, edge.rule) for edge in first.edges}
    insert_key = next(item.operation_key for item in first.operations if item.op_id == insert.op_id)
    edit_key = next(item.operation_key for item in first.operations if item.op_id == edit.op_id)
    assert (insert_key, edit_key, UKProgramEdgeRule.INSERT_BEFORE_SUBEDIT) in edge_rules
    assert first.admission.conserved is True
    assert first.admission.accepted_operation_keys == (insert_key, edit_key)
    assert first.admission.coverage.conserved is True


def test_program_does_not_cross_compartment_roots_for_dependency_edges() -> None:
    body_section = LegalAddress(path=(("section", "1"),), root="body")
    supplement_section = LegalAddress(path=(("section", "1"),), root="supplements")
    insert = _op(
        "insert-body",
        StructuralAction.INSERT,
        body_section,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
    )
    edit = _op("edit-supplement", StructuralAction.REPLACE, supplement_section)

    program = build_uk_amendment_program("ukpga/test/roots", (insert, edit))

    assert not any(
        edge.rule is UKProgramEdgeRule.INSERT_BEFORE_SUBEDIT
        for edge in program.edges
    )


def test_program_treats_legacy_rootless_body_as_explicit_body_for_dependencies() -> None:
    legacy_body = LegalAddress(path=(("section", "1"),))
    explicit_body_child = LegalAddress(
        path=(("section", "1"), ("subsection", "1")), root="body"
    )
    insert = _op(
        "insert-body",
        StructuralAction.INSERT,
        legacy_body,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
    )
    edit = _op("edit-body-child", StructuralAction.REPLACE, explicit_body_child)

    program = build_uk_amendment_program("ukpga/test/body-alias", (edit, insert))

    assert any(
        edge.rule is UKProgramEdgeRule.INSERT_BEFORE_SUBEDIT
        for edge in program.edges
    )


def test_program_reports_move_before_destination_edit() -> None:
    source = LegalAddress(path=(("section", "1"),), root="body")
    destination = LegalAddress(path=(("chapter", "2"),), root="body")
    moved_child = LegalAddress(
        path=(("chapter", "2"), ("section", "1")), root="body"
    )
    move = LegalOperation(
        op_id="move-section",
        sequence=1,
        action=StructuralAction.MOVE,
        target=source,
        destination=destination,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )
    edit = _op("edit-moved-section", StructuralAction.REPLACE, moved_child, sequence=2)

    program = build_uk_amendment_program("ukpga/test/move", (edit, move))

    move_key = next(item.operation_key for item in program.operations if item.op_id == move.op_id)
    edit_key = next(item.operation_key for item in program.operations if item.op_id == edit.op_id)
    assert (move_key, edit_key, UKProgramEdgeRule.MOVE_BEFORE_REFERENCE) in {
        (edge.before_key, edge.after_key, edge.rule) for edge in program.edges
    }
    assert program.admission.accepted_operation_keys.index(move_key) < program.admission.accepted_operation_keys.index(edit_key)


def test_program_identity_includes_anchor_and_text_patch_carriers() -> None:
    target = LegalAddress(path=(("section", "1"),), root="body")
    anchor_a = LegalAddress(path=(("section", "1"),), root="body")
    anchor_b = LegalAddress(path=(("section", "2"),), root="body")
    patch_a = TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text="old"),
        replacement="new",
    )
    patch_b = TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text="other"),
        replacement="new",
    )
    first = LegalOperation(
        op_id="carrier",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target,
        anchor=anchor_a,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )
    second = LegalOperation(
        op_id="carrier",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target,
        anchor=anchor_b,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )

    program = build_uk_amendment_program("ukpga/test/carriers", (first, second))

    assert len({operation.operation_key for operation in program.operations}) == 2
    assert program.admission.duplicate_operation_keys == ()
    first_projection = next(
        operation for operation in program.operations if operation.op_id == first.op_id
        and operation.anchor == anchor_a
    )
    assert first_projection.text_patch is None

    patch_first = LegalOperation(
        op_id="patch-carrier",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        text_patch=patch_a,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )
    patch_second = LegalOperation(
        op_id="patch-carrier",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        text_patch=patch_b,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )
    first_patch_program = build_uk_amendment_program(
        "ukpga/test/patch-carrier", (patch_first,)
    )
    second_patch_program = build_uk_amendment_program(
        "ukpga/test/patch-carrier", (patch_second,)
    )
    assert first_patch_program.account_root != second_patch_program.account_root
    assert first_patch_program.operations[0].text_patch == patch_a


def test_program_identity_preserves_root_and_sparse_duplicate_label_ordinal() -> None:
    """Distinct rooted occurrences must not collapse in the account plane."""

    first_target = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
        root="body",
    )
    second_target = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 2),),
        root="supplements",
    )
    first = _op("same-source-id", StructuralAction.REPLACE, first_target)
    second = _op("same-source-id", StructuralAction.REPLACE, second_target)

    program = build_uk_amendment_program("ukpga/test/identity", (first, second))

    assert len({operation.operation_key for operation in program.operations}) == 2
    assert program.admission.duplicate_operation_keys == ()
    assert program.admission.conserved is True
    projected = {operation.target.root for operation in program.operations}
    assert projected == {"body", "supplements"}


def test_program_preserves_move_destination_in_identity_and_projection() -> None:
    target = LegalAddress(path=(("section", "1"),), root="body")
    first_destination = LegalAddress(
        path=(("chapter", "2"),),
        ordinals=((0, 1),),
        root="body",
    )
    second_destination = LegalAddress(
        path=(("chapter", "3"),),
        ordinals=((0, 1),),
        root="body",
    )
    first = LegalOperation(
        op_id="move-scope",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        move_destination=first_destination,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )
    second = LegalOperation(
        op_id="move-scope",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        move_destination=second_destination,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )

    first_program = build_uk_amendment_program("ukpga/test/move-scope", (first,))
    second_program = build_uk_amendment_program("ukpga/test/move-scope", (second,))

    assert first_program.account_root != second_program.account_root
    first_operation = first_program.operations[0]
    assert first_operation.move_destination == first_destination
    projected = first_program.to_dict()["operations"]
    assert isinstance(projected, list)
    projected_operation = cast(dict[str, object], projected[0])
    assert projected_operation["move_destination"] == {
        "path": [{"kind": "chapter", "label": "2"}],
        "ordinals": [{"path_index": 0, "ordinal": 1}],
        "root": "body",
        "special": None,
    }


def test_program_reports_renumber_before_destination_reference() -> None:
    source = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    renumber = LegalOperation(
        op_id="renumber-1",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=source,
        destination=destination,
        source=OperationSource(statute_id="ukpga/2020/1", effective="2020-01-01"),
    )
    reference = _op("reference-2", StructuralAction.REPLACE, destination)

    program = build_uk_amendment_program("ukpga/test/1", (reference, renumber))

    assert any(edge.rule is UKProgramEdgeRule.RENUMBER_BEFORE_REFERENCE for edge in program.edges)


def test_program_withholds_same_moment_cross_act_whole_target_conflict() -> None:
    target = LegalAddress(path=(("section", "1"),))
    left = _op("left", StructuralAction.REPLACE, target, source_statute="ukpga/2020/1")
    right = _op("right", StructuralAction.REPEAL, target, source_statute="ukpga/2020/2")

    program = build_uk_amendment_program("ukpga/test/1", (left, right))

    assert any(
        conflict.rule is UKProgramConflictRule.SAME_MOMENT_INCOMPATIBLE_TARGET
        for conflict in program.admission.conflicts
    )
    assert program.admission.blocking is True
    assert len(program.admission.rejected_operation_keys) == 2


def test_program_cycle_is_blocking_and_conserved() -> None:
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    # Source sequence says edit before insert, while target ownership says the
    # containing insert must precede its descendant edit: this is a real cycle,
    # not an input-order accident.
    insert = _op(
        "insert-parent",
        StructuralAction.INSERT,
        parent,
        sequence=2,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
    )
    edit = _op("edit-child", StructuralAction.REPLACE, child, sequence=1)

    program = build_uk_amendment_program("ukpga/test/1", (insert, edit))

    assert program.admission.cycles
    assert program.admission.blocking is True
    assert program.admission.conserved is True
    assert len(program.admission.rejected_operation_keys) == 2


def test_compile_pipeline_can_emit_program_report_without_replay_authority() -> None:
    """The production compiler exposes its typed ordering projection on request."""

    reports = []
    compiled = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/test/empty",
        archive=object(),
        preloaded_effects=[],
        amendment_program_out=reports,
    )

    assert compiled == []
    assert len(reports) == 1
    assert reports[0].unit_id == "ukpga/test/empty"
    assert reports[0].admission.input_operation_count == 0
    assert reports[0].admission.conserved is True


def test_apply_pipeline_reports_supplied_program_before_canonical_prepare() -> None:
    """The apply seam reports the supplied op universe but still owns replay."""

    before = IRStatute(
        statute_id="ukpga/test/base",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    op = _op(
        "replace-section",
        StructuralAction.REPLACE,
        LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
    )
    reports = []

    after = UKReplayPipeline(Path(".")).apply_ops(
        before,
        [op],
        allow_oracle_alignment=False,
        amendment_program_out=reports,
    )

    assert after.body.children[0].text == "new"
    assert len(reports) == 1
    report = reports[0]
    assert report.unit_id == before.statute_id
    assert report.admission.input_operation_count == 1
    assert report.admission.conserved is True
    assert len(report.admission.accepted_operation_keys) == 1
