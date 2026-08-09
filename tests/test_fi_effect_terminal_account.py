from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.phase_result import Finding, OBSERVATION_ROLE
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.effect_terminal_account import (
    FiSvEffectTerminalStatus,
    build_fi_sv_effect_terminal_account,
)


def _operation(op_id: str, action: StructuralAction, *, payload: bool) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=action,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1") if payload else None,
        source=OperationSource(statute_id="2020/1"),
    )


def _audit(op_id: str, action: str, disposition: str) -> dict[str, object]:
    return {
        "kind": "APPLY.RESOLVED_OP_AUDIT",
        "source_statute": "2020/1",
        "detail": {
            "op_id": op_id,
            "action_type": action,
            "target_norm": "1",
            "disposition": disposition,
        },
    }


def test_fi_sv_effect_terminal_account_distinguishes_payload_free_repeal() -> None:
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(
            _operation("replace-1", StructuralAction.REPLACE, payload=True),
            _operation("repeal-1", StructuralAction.REPEAL, payload=False),
        ),
        observations=(
            _audit("replace-1", "replace", "APPLIED"),
            _audit("repeal-1", "repeal", "APPLIED"),
        ),
        findings=(),
    )

    assert [row.status for row in rows] == [
        FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
        FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE,
    ]


def test_fi_sv_effect_terminal_account_owns_missing_apply_audit() -> None:
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(_operation("replace-1", StructuralAction.REPLACE, payload=True),),
        observations=(),
        findings=(),
    )

    assert len(rows) == 1
    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING
    assert rows[0].disposition == "MISSING_AUDIT"


def test_fi_sv_effect_terminal_account_keeps_payload_ambiguity_typed() -> None:
    finding = Finding(
        kind="ELAB.AMBIGUOUS_BINDING",
        role=OBSERVATION_ROLE,
        stage="test",
        source_statute="2020/1",
        blocking=False,
        detail={"op_id": "replace-1", "reason": "payload ambiguous"},
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(_operation("replace-1", StructuralAction.REPLACE, payload=True),),
        observations=(_audit("replace-1", "replace", "APPLY_FAILED"),),
        findings=(finding,),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS


def test_fi_sv_effect_terminal_account_preserves_temporal_and_source_residuals() -> None:
    temporal = Finding(
        kind="ELAB.AMBIGUOUS_BINDING",
        role=OBSERVATION_ROLE,
        stage="test",
        source_statute="2020/1",
        blocking=False,
        detail={"op_id": "replace-1", "reason": "TEMPORAL binding unresolved"},
    )
    source = Finding(
        kind="ELAB.AMBIGUOUS_BINDING",
        role=OBSERVATION_ROLE,
        stage="test",
        source_statute="2020/1",
        blocking=False,
        detail={"op_id": "repeal-1", "reason": "SV source missing"},
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(
            _operation("replace-1", StructuralAction.REPLACE, payload=True),
            _operation("repeal-1", StructuralAction.REPEAL, payload=False),
        ),
        observations=(
            _audit("replace-1", "replace", "APPLY_FAILED"),
            _audit("repeal-1", "repeal", "APPLY_FAILED"),
        ),
        findings=(temporal, source),
    )

    assert [row.status for row in rows] == [
        FiSvEffectTerminalStatus.TEMPORAL_BINDING_UNRESOLVED,
        FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING,
    ]


def test_fi_sv_effect_terminal_account_does_not_collapse_duplicate_occurrences() -> None:
    operation = _operation("replace-1", StructuralAction.REPLACE, payload=True)
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation, operation),
        observations=(_audit("replace-1", "replace", "APPLIED"),),
        findings=(),
    )

    assert len(rows) == 2
    assert all(
        row.status is FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS
        for row in rows
    )
