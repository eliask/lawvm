from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    OccupancyPolicy,
    Replace,
)
from lawvm.core.canonical_intent_projection import (
    validate_exact_node_replace_projection,
)
from lawvm.core.ir import (
    IRNode,
    IRNodeKind,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ScopePredicate,
    StructuralAction,
)


def _address() -> LegalAddress:
    return LegalAddress(path=(("section", "4"),))


def _operation(*, payload: IRNode | None = None) -> LegalOperation:
    return LegalOperation(
        op_id="op:4",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=payload,
        source=OperationSource(statute_id="2020/1"),
        raw_text="muutetaan 4 § seuraavasti",
    )


def _proposal(*, payload: IRNode | None = None) -> Replace:
    return Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(_address()),
        payload=cast(
            Any,
            payload or IRNode(kind=IRNodeKind.SECTION, label="4", text="new"),
        ),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )


def test_exact_node_replace_projection_is_neutral_and_non_mutating() -> None:
    payload = IRNode(kind=IRNodeKind.SECTION, label="4", text="new")
    operation = _operation(payload=payload)
    proposal = _proposal(payload=payload)

    result = validate_exact_node_replace_projection(operation, proposal)

    assert result.value is proposal
    assert result.residuals == ()
    assert result.authority.is_neutral
    assert not result.authority.effect_execution_authorization


def test_projection_rejects_unelaborated_content_payload() -> None:
    operation = _operation(payload=IRNode(kind=IRNodeKind.CONTENT, text="raw"))

    result = validate_exact_node_replace_projection(operation, _proposal())

    assert result.value is None
    assert {
        residual.reason.split(":", 1)[0] for residual in result.residuals
    } == {"operation_payload_raw_content"}
    assert result.residuals[0].text == operation.raw_text
    assert result.authority.is_neutral


def test_projection_accounts_for_shape_mismatches_and_riders() -> None:
    operation = replace(
        _operation(payload=IRNode(kind=IRNodeKind.ITEM, label="4")),
        applicability=(ScopePredicate(dimension="territory", includes=frozenset({"FI"})),),
        text_patch=None,
        raw_text="x" * 500,
    )
    proposal = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(LegalAddress(path=(("section", "5"),))),
        payload=cast(Any, IRNode(kind=IRNodeKind.ITEM, label="5")),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.same_slot_replace(),
            coverage=CoverageMode.PRESERVE_UNSPECIFIED_WITHIN_TARGET,
        ),
    )

    result = validate_exact_node_replace_projection(operation, proposal)
    codes = {residual.reason.split(":", 1)[0] for residual in result.residuals}

    assert result.value is None
    assert {
        "target_address_mismatch",
        "proposal_payload_kind_mismatch",
        "operation_payload_kind_mismatch",
        "coverage_not_exact",
        "applicability_present",
    } <= codes
    assert all(residual.blocking for residual in result.residuals)
    assert all(len(residual.text) <= 400 for residual in result.residuals)
    assert result.authority.is_neutral


def test_projection_rejects_non_replace_action_or_intent() -> None:
    operation = replace(
        _operation(payload=IRNode(kind=IRNodeKind.SECTION, label="4")),
        action=StructuralAction.INSERT,
    )
    proposal = _proposal()

    result = validate_exact_node_replace_projection(operation, proposal)

    assert result.value is None
    assert {
        residual.reason.split(":", 1)[0] for residual in result.residuals
    } == {"action_not_replace"}
