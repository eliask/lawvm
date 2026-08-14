"""Core operation-group admission and all-or-none receipt witnesses."""

from __future__ import annotations

from dataclasses import replace

from lawvm.core.apply_seam import (
    ApplyFailure,
    ApplyProfile,
    IR_STATUTE_PATH_METRIC,
    MaterializeResult,
    apply_op,
)
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.operation_group import (
    OperationGroup,
    OperationGroupMember,
    OperationGroupMemberStatus,
    OperationGroupStatus,
    admit_operation_group,
    apply_operation_group,
)
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.state_head import StateHeadCache
from lawvm.core import tree_ops


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="target",
        title="Test statute",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="A"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="C"),
            ),
        ),
    )


def _op(
    op_id: str,
    label: str,
    old: str,
    new: str,
    *,
    group_id: str = "compound-1",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=99,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", label),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=old),
            replacement=new,
        ),
        source=OperationSource(statute_id="act", effective="2024-01-01"),
        group_id=group_id,
    )


def _profile() -> ApplyProfile[IRStatute]:
    def materializer(
        statute: IRStatute, operation: LegalOperation
    ) -> MaterializeResult[IRStatute]:
        patch = operation.text_patch
        if patch is None:
            return MaterializeResult(
                new_state=statute,
                applied=False,
                failure=ApplyFailure(
                    op=operation,
                    reason_code="test_patch_missing",
                    message="test operation has no text patch",
                    state=statute,
                ),
            )
        node = tree_ops.resolve(statute.body, operation.target.path)
        if node is None or patch.replacement is None:
            return MaterializeResult(
                new_state=statute,
                applied=False,
                failure=ApplyFailure(
                    op=operation,
                    reason_code="test_target_missing",
                    message="test target does not resolve",
                    state=statute,
                ),
            )
        updated = IRNode(
            kind=node.kind,
            label=node.label,
            text=patch.replacement,
            attrs=dict(node.attrs),
            children=node.children,
        )
        return MaterializeResult(
            new_state=replace(
                statute,
                body=tree_ops.replace_at_required(
                    statute.body, operation.target.path, updated
                ),
            ),
            applied=True,
        )

    return ApplyProfile(
        jurisdiction="TEST",
        materializer=materializer,
        region_metric=IR_STATUTE_PATH_METRIC,
        boundary_mode="off",
        closure_mode="off",
        footprint_mode="off",
        emit_receipts=False,
    )


def test_operation_group_uses_explicit_ordinals_not_transport_order() -> None:
    first = _op("op-1", "1", "A", "B")
    second = _op("op-2", "2", "C", "D")
    group = OperationGroup(
        group_id="compound-1",
        members=(
            OperationGroupMember(operation=second, ordinal=1),
            OperationGroupMember(operation=first, ordinal=0),
        ),
    )

    result = apply_operation_group(_statute(), group, profile=_profile())

    assert result.status is OperationGroupStatus.COMMITTED
    assert result.atomic_commit_proved
    assert result.after.body.children[0].text == "B"
    assert result.after.body.children[1].text == "D"
    assert [item.status for item in result.members] == [
        OperationGroupMemberStatus.APPLIED,
        OperationGroupMemberStatus.APPLIED,
    ]
    assert [item.operation_id for item in result.members] == ["op-1", "op-2"]


def test_operation_group_rolls_back_private_writes_and_conserves_tail() -> None:
    first = _op("op-1", "1", "A", "B")
    missing = _op("op-2", "9", "C", "D")
    before = _statute()
    result = apply_operation_group(
        before,
        OperationGroup(
            group_id="compound-1",
            members=(
                OperationGroupMember(operation=first, ordinal=0),
                OperationGroupMember(operation=missing, ordinal=1),
            ),
        ),
        profile=_profile(),
    )

    assert result.status is OperationGroupStatus.ROLLED_BACK
    assert result.atomic_commit_proved
    assert result.after is before
    assert [item.status for item in result.members] == [
        OperationGroupMemberStatus.ROLLED_BACK,
        OperationGroupMemberStatus.REJECTED,
    ]
    assert result.issues[0].code == "member_not_landed"


def test_operation_group_admission_rejects_missing_order_without_applying() -> None:
    first = _op("op-1", "1", "A", "B")
    admission = admit_operation_group(
        OperationGroup(
            group_id="compound-1",
            members=(OperationGroupMember(operation=first, ordinal=None),),
        )
    )

    assert not admission.accepted
    assert any(issue.code == "member_ordinal_missing" for issue in admission.issues)
    result = apply_operation_group(
        _statute(),
        OperationGroup(
            group_id="compound-1",
            members=(OperationGroupMember(operation=first, ordinal=None),),
        ),
        profile=_profile(),
    )
    assert result.status is OperationGroupStatus.ADMISSION_REJECTED
    assert result.members[0].status is OperationGroupMemberStatus.ADMISSION_REJECTED
    assert result.after is result.before


def test_apply_state_head_cache_preserves_all_typed_outputs() -> None:
    """The bounded hash cache is an evidence optimization, not a semantic fork."""

    operation = _op("op-1", "1", "A", "B", group_id="single")
    profile = _profile()
    uncached = apply_op(
        _statute(),
        operation,
        provenance=operation.source,
        profile=profile,
        source_statute="target",
    )
    cached = apply_op(
        _statute(),
        operation,
        provenance=operation.source,
        profile=profile,
        source_statute="target",
        _state_head_cache=StateHeadCache(),
    )

    assert cached.new_state == uncached.new_state
    assert cached.outcome == uncached.outcome
    assert cached.operation_observation == uncached.operation_observation
    assert cached.transition_account == uncached.transition_account
    assert cached.invariant_account == uncached.invariant_account
