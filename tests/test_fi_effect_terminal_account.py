from typing import cast

import pytest

from lawvm.core.effect_lifecycle import EffectRef, SourceInstrumentRef, SourceProvisionRef
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.phase_result import Finding, OBSERVATION_ROLE
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.finland.effect_terminal_account import (
    assess_fi_sv_effect_terminal_coverage,
    FiSvEffectTerminalStatus,
    FI_SV_TERMINAL_SOURCE_EFFECT_RECONCILIATION_RULE_ID,
    FI_PAYLOAD_RECOVERY_PROOF_PRECEDENCE_RULE_ID,
    FI_SV_PAYLOAD_SCOPE_CROSSWALK_RULE_ID,
    FI_SV_PAYLOAD_SCOPED_PROOF_PRECEDENCE_RULE_ID,
    FI_SV_TERMINAL_LEGAL_OPERATION_RECONCILIATION_RULE_ID,
    PayloadBindingJoinMode,
    build_fi_sv_effect_terminal_account,
    summarize_fi_sv_effect_terminal_strata,
)
from lawvm.finland.helpers import canonical_structural_address
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ResolvedOp,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
)


def _operation(
    op_id: str,
    action: StructuralAction,
    *,
    payload: bool,
    source_statute: str = "2020/1",
    target_label: str = "1",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=action,
        target=LegalAddress(path=(("section", target_label),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label=target_label) if payload else None,
        source=OperationSource(statute_id=source_statute),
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


def _source_effect(
    effect_id: str,
    *,
    span_id: str,
    target: LegalAddress | None,
    rule_id: str = "fi.temporal_event.lifecycle_projection",
) -> EffectRef:
    instrument = SourceInstrumentRef(instrument_id="2020/1")
    return EffectRef(
        effect_id=effect_id,
        source_instrument=instrument,
        target_statute="1968/360",
        target_address=target,
        source_provision=SourceProvisionRef(
            instrument=instrument,
            path=(span_id,),
            span_id=span_id,
            rule_id=rule_id,
        ),
    )


def test_sv_terminal_account_retains_unjoined_temporal_source_effect() -> None:
    effect = _source_effect(
        "fi-effect:2020/1:temporal-1",
        span_id="temporal-1",
        target=LegalAddress(path=(("section", "1"),)),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        source_effects=(effect,),
        observations=(),
        findings=(),
    )

    assert len(rows) == 1
    assert rows[0].effect_id == effect.effect_id
    assert rows[0].status is FiSvEffectTerminalStatus.TEMPORAL_BINDING_UNRESOLVED
    assert rows[0].witness_rule_id == FI_SV_TERMINAL_SOURCE_EFFECT_RECONCILIATION_RULE_ID

    coverage = assess_fi_sv_effect_terminal_coverage(
        legal_operations=(),
        source_effects=(effect,),
        observations=(),
        findings=(),
        terminals=rows,
    )
    assert coverage.complete
    assert coverage.source_effect_count == 1
    assert coverage.unaccounted_source_effect_count == 1
    assert coverage.missing_source_effect_ids == ()


def test_sv_terminal_account_keeps_non_temporal_effect_family_distinct() -> None:
    effect = _source_effect(
        "fi-effect:2020/1:pending-1",
        span_id="pending-1",
        target=None,
        rule_id="fi.pending_amendment_composed_effect_declaration",
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        source_effects=(effect,),
        observations=(),
        findings=(),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.UNSUPPORTED_OPERATION_FAMILY
    assert rows[0].status is not FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION


def test_sv_terminal_account_accepts_legacy_scalar_observation_detail() -> None:
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        source_effects=(),
        observations=({"kind": "ELAB.SOURCE_PATHOLOGY", "detail": "meta_kind=other"},),
        findings=(),
    )

    assert rows == ()


def test_sv_terminal_account_joins_operation_backed_source_effect_once() -> None:
    operation = _operation("replace-1", StructuralAction.REPLACE, payload=True)
    effect = _source_effect(
        "fi-effect:2020/1:replace-1",
        span_id="replace-1",
        target=operation.target,
        rule_id="fi.legal_operation.effect_declaration",
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        source_effects=(effect,),
        observations=(_audit("replace-1", "replace", "APPLIED"),),
        findings=(_payload_binding_finding(),),
    )

    assert len(rows) == 1
    assert rows[0].effect_id == ""
    coverage = assess_fi_sv_effect_terminal_coverage(
        legal_operations=(operation,),
        source_effects=(effect,),
        observations=(_audit("replace-1", "replace", "APPLIED"),),
        findings=(_payload_binding_finding(),),
        terminals=rows,
    )
    assert coverage.complete
    assert coverage.source_effect_count == 1
    assert coverage.unaccounted_source_effect_count == 0


def _payload_binding_finding(
    *,
    source_statute: str = "2020/1",
    target_path: tuple[tuple[str, str], ...] = (("section", "1"),),
    binding_status: str = "PROVED",
    relation: str = "IDENTICAL_ADDRESS",
    payload_source_path: tuple[tuple[str, str], ...] | None = None,
    binding_ref: str = "binding-1",
    recovery_rule_id: str = "",
) -> Finding:
    source_path = payload_source_path or target_path
    return Finding(
        kind="SOURCE.EXPRESSION_PAYLOAD_BINDING",
        role=OBSERVATION_ROLE,
        stage="process_muutoslaki",
        source_statute=source_statute,
        blocking=False,
        detail={
            "legal_target_path": target_path,
            "binding_status": binding_status,
            "relation": relation,
            "payload_source_address_path": source_path,
            "binding_ref": binding_ref,
            "recovery_rule_id": recovery_rule_id,
        },
    )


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
        findings=(_payload_binding_finding(),),
    )

    assert [row.status for row in rows] == [
        FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
        FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE,
    ]


def test_fi_sv_effect_terminal_coverage_proves_each_source_occurrence_once() -> None:
    operations = (
        _operation("replace-1", StructuralAction.REPLACE, payload=True),
        _operation("repeal-1", StructuralAction.REPEAL, payload=False),
    )
    observations = (
        _audit("replace-1", "replace", "APPLIED"),
        _audit("repeal-1", "repeal", "APPLIED"),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=operations,
        observations=observations,
        findings=(_payload_binding_finding(),),
    )

    coverage = assess_fi_sv_effect_terminal_coverage(
        legal_operations=operations,
        observations=observations,
        findings=(_payload_binding_finding(),),
        terminals=rows,
    )

    assert coverage.complete
    assert coverage.expected_occurrence_count == 2
    assert coverage.source_occurrence_count == 2
    assert coverage.closed_status_count == 2
    assert coverage.missing_source_keys == ()
    assert coverage.status_counts == (
        (FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE, 1),
        (FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD, 1),
    )
    assert coverage.stratum_counts[0].action_family == "repeal"
    assert coverage.stratum_counts[0].target_granularity == "section"
    assert coverage.stratum_counts[0].source_decade == "2020s"
    assert coverage.stratum_counts[0].payload_mode == "payload_free"
    assert sum(item.count for item in coverage.stratum_counts) == 2
    observation = coverage.to_observation(source_statute="2020/1")
    detail = observation["detail"]
    assert isinstance(detail, dict)
    assert detail["status_counts"] == {
        "APPLIED_PAYLOAD_FREE": 1,
        "APPLIED_WITH_EXACT_SV_PAYLOAD": 1,
    }
    assert detail["stratum_counts"]


def test_terminal_strata_keep_unresolved_target_and_source_explicit() -> None:
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "<unbound-source>",
                "detail": {
                    "op_id": "orphan-1",
                    "action_type": "replace",
                    "target_norm": "chapter:7kap",
                    "disposition": "APPLY_FAILED",
                },
            },
        ),
        findings=(),
    )

    strata = summarize_fi_sv_effect_terminal_strata(rows)
    assert len(strata) == 1
    assert strata[0].target_granularity == "UNRESOLVED"
    assert strata[0].source_decade == "UNKNOWN"
    assert strata[0].action_family == "replace"


def test_fi_sv_effect_terminal_coverage_rejects_duplicate_identity() -> None:
    operation = _operation("replace-1", StructuralAction.REPLACE, payload=True)
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation, operation),
        observations=(_audit("replace-1", "replace", "APPLIED"),),
        findings=(),
    )

    coverage = assess_fi_sv_effect_terminal_coverage(
        legal_operations=(operation, operation),
        observations=(_audit("replace-1", "replace", "APPLIED"),),
        findings=(),
        terminals=rows,
    )

    assert not coverage.complete
    assert coverage.duplicate_source_keys
    assert coverage.duplicate_terminal_keys


def test_fi_sv_effect_terminal_account_closes_each_orphan_audit() -> None:
    observations = (
        {
            "kind": "APPLY.RESOLVED_OP_AUDIT",
            "source_statute": "2020/1",
            "detail": {
                "op_id": "orphan-1",
                "action_type": "replace",
                "target_norm": "9",
                "disposition": "APPLY_FAILED",
            },
        },
        {
            "kind": "APPLY.RESOLVED_OP_AUDIT",
            "source_statute": "2020/1",
            "detail": {
                "op_id": "orphan-1",
                "action_type": "replace",
                "target_norm": "10",
                "disposition": "APPLY_FAILED",
            },
        },
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(), observations=observations, findings=()
    )

    assert len(rows) == 2
    coverage = assess_fi_sv_effect_terminal_coverage(
        legal_operations=(), observations=observations, findings=(), terminals=rows
    )
    assert coverage.complete
    assert coverage.orphan_audit_count == 2
    assert coverage.orphan_terminal_count == 2


def test_fi_sv_effect_terminal_coverage_rejects_duplicate_matching_audits() -> None:
    """An extra matching apply audit cannot make one terminal row complete."""

    operation = _operation("replace-1", StructuralAction.REPLACE, payload=True)
    audit = _audit("replace-1", "replace", "APPLIED")
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(audit, audit),
        findings=(),
    )

    assert len(rows) == 1
    assert rows[0].disposition == "DUPLICATE_AUDIT"
    coverage = assess_fi_sv_effect_terminal_coverage(
        legal_operations=(operation,),
        observations=(audit, audit),
        findings=(),
        terminals=rows,
    )

    assert coverage.duplicate_audit_count == 1
    assert coverage.expected_occurrence_count == 2
    assert coverage.terminal_row_count == 1
    assert not coverage.complete


def test_fi_sv_effect_terminal_account_owns_missing_apply_audit() -> None:
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(_operation("replace-1", StructuralAction.REPLACE, payload=True),),
        observations=(),
        findings=(),
    )

    assert len(rows) == 1
    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING
    assert rows[0].disposition == "MISSING_AUDIT"


def test_fi_sv_terminal_account_reconciles_legal_operation_after_resolved_stage() -> None:
    """A typed post-lowering operation cannot vanish from terminal accounting."""

    source_statute = "2009/1050"
    resolved = ResolvedOp(
        op=AmendmentOp(
            op_id="replace-section-1",
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="section",
            source_statute=source_statute,
        ),
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"),
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="1",
        target_unit_kind="section",
        op_id="replace-section-1",
        _op_type_seed=OpType.REPLACE,
        _target_address_override=LegalAddress(path=(("section", "1"),)),
        _source_statute_override=source_statute,
    )
    post_lowering = LegalOperation(
        op_id="pure_item_repeal_7_2_3_2009/1050",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("chapter", "2"),
                ("section", "7"),
                ("subsection", "2"),
                ("item", "3"),
            )
        ),
        payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="3"),
        source=OperationSource(statute_id=source_statute),
    )
    timeline_projection = LegalOperation(
        op_id="exact_descendant_timeline_replace-section-1",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
        source=OperationSource(statute_id=source_statute),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(post_lowering, timeline_projection),
        resolved_operations=(resolved,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "replace-section-1",
                    "target_norm": "1",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(),
    )

    assert len(rows) == 2
    reconciled = next(
        row for row in rows if row.op_id == "pure_item_repeal_7_2_3_2009/1050"
    )
    assert reconciled.witness_rule_id == (
        FI_SV_TERMINAL_LEGAL_OPERATION_RECONCILIATION_RULE_ID
    )
    assert reconciled.disposition == "MISSING_AUDIT"
    coverage = assess_fi_sv_effect_terminal_coverage(
        legal_operations=(post_lowering, timeline_projection),
        resolved_operations=(resolved,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "replace-section-1",
                    "target_norm": "1",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(),
        terminals=rows,
    )
    assert coverage.complete
    assert coverage.expected_occurrence_count == 2
    assert coverage.missing_source_keys == ()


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


def test_scope_missing_witness_does_not_masquerade_as_missing_sv_source() -> None:
    finding = Finding(
        kind="APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP",
        role=OBSERVATION_ROLE,
        stage="apply",
        source_statute="2020/1",
        blocking=False,
        detail={
            "op_id": "replace-1",
            "scope_residual": {
                "reason_code": "canonical_legal_operation_missing",
                "source_statute": "2020/1",
            },
        },
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(_operation("replace-1", StructuralAction.REPLACE, payload=True),),
        observations=(_audit("replace-1", "replace", "APPLIED"),),
        findings=(finding,),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS
    assert "binding witness" in rows[0].reason
    assert rows[0].status is not FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING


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


def test_fi_sv_effect_terminal_account_joins_multi_target_same_op_by_typed_path() -> None:
    operation_source = OperationSource(statute_id="2020/1")
    operations = (
        LegalOperation(
            op_id="replace-rows",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("section", "1"), ("subsection", "1"), ("item", "9"))
            ),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
            source=operation_source,
        ),
        LegalOperation(
            op_id="replace-rows",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("section", "1"), ("subsection", "1"), ("item", "17"))
            ),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
            source=operation_source,
        ),
    )
    observations = (
        {
            "kind": "APPLY.RESOLVED_OP_AUDIT",
            "source_statute": "2020/1",
            "detail": {
                "op_id": "replace-rows",
                "target_unit_kind": "section",
                "target_norm": "1",
                "target_paragraph": "1",
                "target_item": "9",
                "disposition": "APPLIED",
            },
        },
        {
            "kind": "APPLY.RESOLVED_OP_AUDIT",
            "source_statute": "2020/1",
            "detail": {
                "op_id": "replace-rows",
                "target_unit_kind": "section",
                "target_norm": "1",
                "target_paragraph": "1",
                "target_item": "17",
                "disposition": "APPLIED",
            },
        },
    )

    rows = build_fi_sv_effect_terminal_account(
        legal_operations=operations,
        observations=observations,
        findings=(
            _payload_binding_finding(
                target_path=(
                    ("section", "1"),
                    ("subsection", "1"),
                    ("item", "9"),
                ),
                binding_ref="binding-9",
            ),
            _payload_binding_finding(
                target_path=(
                    ("section", "1"),
                    ("subsection", "1"),
                    ("item", "17"),
                ),
                binding_ref="binding-17",
            ),
        ),
    )

    assert [row.status for row in rows] == [
        FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
        FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
    ]
    assert [str(row.target_address) for row in rows] == [
        "section:1/subsection:1/item:9",
        "section:1/subsection:1/item:17",
    ]


def test_fi_sv_effect_terminal_account_keeps_canonical_declines_visible() -> None:
    from lawvm.core.stage_result import Residual

    finding = Finding(
        kind="ELAB.STRICT_REJECTED_OPERATION",
        role="obligation",
        stage="frontend_compile",
        detail={
            "amendment_id": "2020/2",
            "description": "REPLACE 2 luku 8 §",
            "reason_code": "ELAB.REJECTED_NO_SOURCE_PAYLOAD",
            "reason": "no source payload node",
            "target_unit_kind": "section",
            "target_section": "8",
            "target_chapter": "2 luku",
        },
        blocking=True,
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        canonical_op_residuals=(
            Residual(
                kind="unowned_violation",
                reason="operation rejected before apply",
                scope="ELAB.STRICT_REJECTED_OPERATION",
                source_unit_id="2020/2",
                text="8",
                blocking=True,
            ),
        ),
        observations=(),
        findings=(finding,),
    )

    assert len(rows) == 1
    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING
    assert rows[0].target_address is None
    detail = cast(dict[str, object], rows[0].to_observation()["detail"])
    assert detail["target_address"] == ""
    assert rows[0].target_norm == "8"


def test_fi_sv_effect_terminal_account_keeps_unpartitioned_strict_decline_visible() -> None:
    """A strict finding without a StageResult residual still gets a terminal row."""
    finding = Finding(
        kind="ELAB.STRICT_REJECTED_OPERATION",
        role="obligation",
        stage="frontend_compile",
        source_statute="2011/250",
        detail={
            "action": "replace",
            "target_path": (("appendix", ""),),
            "reason_code": "ELAB.UNSUPPORTED_TOP_LEVEL_TARGET",
            "reason": "unsupported Finland top-level appendix target",
        },
        blocking=True,
    )

    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        canonical_op_residuals=(),
        observations=(),
        findings=(finding,),
    )

    assert len(rows) == 1
    assert rows[0].source_statute == "2011/250"
    assert rows[0].action_type == "replace"
    assert rows[0].target_norm == "appendix"
    assert rows[0].status is FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION
    assert "unsupported Finland top-level appendix target" in rows[0].reason


def test_fi_sv_effect_terminal_account_uses_typed_lo_payload_for_recovery() -> None:
    """A recovery ROP may carry its payload only on the neutral LO shell."""

    from dataclasses import replace

    from lawvm.finland.uncovered_recovery_support import (
        UncoveredRopDraft,
        build_uncovered_rop,
    )
    from lawvm.finland.uncovered_recovery_state import (
        FI_RECOVERY_UNCOVERED_BODY_RULE_ID,
    )

    payload = IRNode(kind=IRNodeKind.SECTION, label="7")
    rop = build_uncovered_rop(
        UncoveredRopDraft(
            op_type=OpType.REPLACE,
            target_label="7",
            target_chapter="3",
            target_part=None,
            muutos_ir=payload,
            op_id="uncovered_replace_7",
        ),
        amendment_id="2020/3",
        op_source=OperationSource(statute_id="2020/3"),
    )
    # Model the representation split that prompted this seam: the typed LO
    # still owns the source subtree even when the late IR slots are empty.
    rop = replace(rop, muutos_ir=None, cross_ir=None, amend_sub_ir=None)

    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        resolved_operations=(rop,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2020/3",
                "detail": {
                    "op_id": "uncovered_replace_7",
                    "action_type": "replace",
                    "target_norm": "7",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute="2020/3",
                target_path=(("chapter", "3"), ("section", "7")),
                binding_ref="binding-chapter-3-section-7",
                recovery_rule_id=FI_RECOVERY_UNCOVERED_BODY_RULE_ID,
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD


def test_fi_sv_effect_terminal_account_joins_recovery_binding_by_typed_rule() -> None:
    """Coverage-owned recovery evidence beats the ordinary same-address binding."""

    from lawvm.finland.uncovered_recovery_state import (
        FI_RECOVERY_UNCOVERED_BODY_RULE_ID,
    )
    from lawvm.finland.uncovered_recovery_support import (
        UncoveredRopDraft,
        build_uncovered_rop,
    )

    rop = build_uncovered_rop(
        UncoveredRopDraft(
            op_type=OpType.REPLACE,
            target_label="160",
            target_chapter=None,
            target_part=None,
            muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="160"),
            op_id="uncovered_replace_160",
        ),
        amendment_id="2023/389",
        op_source=OperationSource(statute_id="2023/389"),
    )
    target = (("section", "160"),)
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        resolved_operations=(rop,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2023/389",
                "detail": {
                    "op_id": "uncovered_replace_160",
                    "action_type": "replace",
                    "target_norm": "160",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute="2023/389",
                target_path=target,
                binding_ref="ordinary-section-160",
            ),
            _payload_binding_finding(
                source_statute="2023/389",
                target_path=target,
                binding_ref="coverage-section_160",
                recovery_rule_id=FI_RECOVERY_UNCOVERED_BODY_RULE_ID,
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert rows[0].payload_binding_ref == "coverage-section_160"
    assert (
        rows[0].payload_binding_join_rule_id
        == FI_PAYLOAD_RECOVERY_PROOF_PRECEDENCE_RULE_ID
    )


def test_fi_sv_effect_terminal_account_requires_proved_payload_binding_when_present() -> None:
    binding = Finding(
        kind="SOURCE.EXPRESSION_PAYLOAD_BINDING",
        role=OBSERVATION_ROLE,
        stage="process_muutoslaki",
        source_statute="2020/3",
        blocking=False,
        detail={
            "legal_target_path": (("section", "7"),),
            "binding_status": "AMBIGUOUS",
            "relation": "AMBIGUOUS",
            "payload_source_address_path": (("section", "8"),),
            "binding_ref": "binding-1",
        },
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(
            _operation(
                "replace-7",
                StructuralAction.REPLACE,
                payload=True,
                source_statute="2020/3",
                target_label="7",
            ),
        ),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2020/3",
                "detail": {
                    "op_id": "replace-7",
                    "action_type": "replace",
                    "target_norm": "7",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(binding,),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS
    assert rows[0].payload_binding_status is not None
    assert rows[0].payload_binding_status.value == "AMBIGUOUS"
    assert rows[0].payload_binding_ref == "binding-1"


def test_fi_sv_effect_terminal_account_prefers_exact_binding_over_ancestor() -> None:
    """A chapter binding must not shadow its exact section realization."""

    operation = LegalOperation(
        op_id="replace-7-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "7"), ("section", "1"))),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
        source=OperationSource(statute_id="2020/3"),
    )
    ancestor = Finding(
        kind="SOURCE.EXPRESSION_PAYLOAD_BINDING",
        role=OBSERVATION_ROLE,
        stage="process_muutoslaki",
        source_statute="2020/3",
        blocking=False,
        detail={
            "legal_target_path": (("chapter", "7"),),
            "binding_status": "AMBIGUOUS",
            "relation": "AMBIGUOUS",
            "payload_source_address_path": (("chapter", "7"),),
            "binding_ref": "chapter-binding",
        },
    )
    exact = Finding(
        kind="SOURCE.EXPRESSION_PAYLOAD_BINDING",
        role=OBSERVATION_ROLE,
        stage="process_muutoslaki",
        source_statute="2020/3",
        blocking=False,
        detail={
            "legal_target_path": (("chapter", "7"), ("section", "1")),
            "binding_status": "PROVED",
            "relation": "IDENTICAL_ADDRESS",
            "payload_source_address_path": (("chapter", "7"), ("section", "1")),
            "binding_ref": "section-binding",
        },
    )

    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2020/3",
                "detail": {
                    "op_id": "replace-7-1",
                    "action_type": "replace",
                    "target_unit_kind": "section",
                    "target_norm": "1",
                    "target_section": "1",
                    "target_chapter": "7",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(ancestor, exact),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert rows[0].payload_binding_ref == "section-binding"


def test_fi_sv_effect_terminal_account_prefers_nearest_ancestor_binding() -> None:
    """A section source witness beats its containing chapter for a child op."""

    operation = LegalOperation(
        op_id="replace-5-26-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("chapter", "5"), ("section", "26"), ("subsection", "1"))
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="26"),
        source=OperationSource(statute_id="2020/3"),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2020/3",
                "detail": {
                    "op_id": "replace-5-26-1",
                    "action_type": "replace",
                    "target_unit_kind": "section",
                    "target_norm": "26",
                    "target_section": "26",
                    "target_chapter": "5",
                    "target_paragraph": "1",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute="2020/3",
                target_path=(("chapter", "5"),),
                binding_ref="chapter-5",
            ),
            _payload_binding_finding(
                source_statute="2020/3",
                target_path=(("chapter", "5"), ("section", "26")),
                binding_ref="section-26",
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert rows[0].payload_binding_ref == "section-26"


def test_fi_sv_effect_terminal_account_joins_heading_to_its_container_binding() -> None:
    """A heading facet consumes its proved chapter container, not descendants."""

    source_statute = "2023/216"
    operation = LegalOperation(
        op_id="replace-chapter-5-heading",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("chapter", "5"),),
            special=FacetKind.HEADING,
        ),
        payload=IRNode(kind=IRNodeKind.CHAPTER, label="5"),
        source=OperationSource(statute_id=source_statute),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "replace-chapter-5-heading",
                    "action_type": "replace",
                    "target_unit_kind": "chapter",
                    "target_norm": "5",
                    "target_special": "otsikko",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute=source_statute,
                target_path=(("chapter", "5"),),
                payload_source_path=(("chapter", "5"),),
                binding_ref="chapter-5",
            ),
            _payload_binding_finding(
                source_statute=source_statute,
                target_path=(("chapter", "5"), ("section", "70")),
                payload_source_path=(("chapter", "5"), ("section", "70")),
                binding_ref="chapter-5-section-70",
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert rows[0].payload_binding_ref == "chapter-5"
    assert rows[0].payload_binding_join_mode is PayloadBindingJoinMode.EXACT_TARGET


def test_fi_sv_effect_terminal_account_joins_intro_facet_to_its_host() -> None:
    """The legacy FI ``johd`` audit token maps to the core intro facet."""

    source_statute = "2022/121"
    operation = LegalOperation(
        op_id="repeal-section-17-intro",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("chapter", "3"), ("section", "17")),
            special=FacetKind.INTRO,
        ),
        payload=None,
        source=OperationSource(statute_id=source_statute),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "repeal-section-17-intro",
                    "action_type": "repeal",
                    "target_unit_kind": "section",
                    "target_norm": "17",
                    "target_chapter": "3",
                    "target_special": "johd",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE
    assert rows[0].target_address == operation.target


def test_fi_sv_effect_terminal_account_enriches_late_waist_facet_identity() -> None:
    """A resolved host plus ``johd`` retains the facet in the join key."""

    source_statute = "2022/121"
    host = LegalAddress(path=(("chapter", "3"), ("section", "17")))
    resolved = ResolvedOp(
        op=AmendmentOp(
            op_id="repeal-section-17-intro-late",
            op_type=OpType.REPEAL,
            target_section="17",
            target_unit_kind="section",
            target_chapter="3",
            source_statute=source_statute,
        ),
        muutos_ir=None,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="17",
        target_unit_kind="section",
        op_id="repeal-section-17-intro-late",
        _op_type_seed=OpType.REPEAL,
        _target_address_override=host,
        _target_special_override="johd",
        _source_statute_override=source_statute,
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        resolved_operations=(resolved,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "repeal-section-17-intro-late",
                    "action_type": "repeal",
                    "target_unit_kind": "section",
                    "target_norm": "17",
                    "target_chapter": "3",
                    "target_special": "johd",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE
    assert rows[0].target_address == LegalAddress(
        path=host.path,
        special=FacetKind.INTRO,
    )


def test_fi_sv_effect_terminal_account_keeps_unknown_audit_facet_unmatched() -> None:
    """An unknown legacy facet cannot silently collapse onto its host node."""

    operation = _operation(
        "replace-1-heading",
        StructuralAction.REPLACE,
        payload=False,
        source_statute="2020/9",
        target_label="1",
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2020/9",
                "detail": {
                    "op_id": "replace-1-heading",
                    "action_type": "replace",
                    "target_unit_kind": "section",
                    "target_norm": "1",
                    "target_special": "unknown-facet",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING
    assert rows[0].disposition == "MISSING_AUDIT"


def test_fi_sv_effect_terminal_account_reconciles_unique_unscoped_source_container() -> None:
    """A bare FI section binding may witness one explicitly scoped replay target."""

    operation = LegalOperation(
        op_id="replace-46-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("chapter", "11"), ("section", "46"), ("subsection", "1"))
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="46"),
        source=OperationSource(statute_id="1995/1171"),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "1995/1171",
                "detail": {
                    "op_id": "replace-46-1",
                    "action_type": "replace",
                    "target_unit_kind": "section",
                    "target_norm": "46",
                    "target_chapter": "11",
                    "target_paragraph": "1",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute="1995/1171",
                target_path=(("section", "46"),),
                binding_ref="bare-section-46",
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert (
        rows[0].payload_binding_join_mode
        is PayloadBindingJoinMode.UNSCOPED_SOURCE_CONTAINER
    )
    assert rows[0].payload_binding_ref == "bare-section-46"


def test_fi_sv_effect_terminal_account_prefers_unscoped_leaf_over_ancestor() -> None:
    """A unique source leaf must not be shadowed by its chapter container."""

    operation = LegalOperation(
        op_id="insert-23a",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("chapter", "4"), ("section", "23a"))),
        payload=IRNode(kind=IRNodeKind.SECTION, label="23a"),
        source=OperationSource(statute_id="2005/275"),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2005/275",
                "detail": {
                    "op_id": "insert-23a",
                    "action_type": "insert",
                    "target_unit_kind": "section",
                    "target_norm": "23a",
                    "target_chapter": "4",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute="2005/275",
                target_path=(("chapter", "4"),),
                binding_ref="chapter-4",
            ),
            _payload_binding_finding(
                source_statute="2005/275",
                target_path=(("section", "23a"),),
                payload_source_path=(("section", "23a"),),
                binding_ref="section-23a",
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert rows[0].payload_binding_ref == "section-23a"
    assert (
        rows[0].payload_binding_join_mode
        is PayloadBindingJoinMode.UNSCOPED_SOURCE_CONTAINER
    )


def test_fi_sv_effect_terminal_account_prefers_scoped_proof_over_bare_conflict() -> None:
    """A bare contradictory effect must not shadow a proved scoped body."""

    source_statute = "2025/572"
    operation = LegalOperation(
        op_id="op-11",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("chapter", "2"),
                ("section", "15"),
                ("subsection", "2"),
            )
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="15"),
        source=OperationSource(statute_id=source_statute),
    )
    audit = {
        "kind": "APPLY.RESOLVED_OP_AUDIT",
        "source_statute": source_statute,
        "detail": {
            "op_id": "op-11",
            "action_type": "replace",
            "target_unit_kind": "section",
            "target_norm": "15",
            "target_chapter": "2",
            "target_paragraph": "2",
            "disposition": "APPLIED",
        },
    }
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(audit,),
        findings=(
            _payload_binding_finding(
                source_statute=source_statute,
                target_path=(("chapter", "2"), ("section", "15")),
                payload_source_path=(("chapter", "2"), ("section", "15")),
                binding_ref="scoped-section-2-15",
            ),
            _payload_binding_finding(
                source_statute=source_statute,
                target_path=(("section", "15"),),
                binding_status="CONTRADICTION",
                relation="AMBIGUOUS",
                binding_ref="bare-section-15-conflict",
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert rows[0].payload_binding_ref == "scoped-section-2-15"
    assert (
        rows[0].payload_binding_join_mode
        is PayloadBindingJoinMode.SCOPED_SOURCE_CONTAINER
    )
    assert (
        rows[0].payload_binding_join_rule_id
        == FI_SV_PAYLOAD_SCOPED_PROOF_PRECEDENCE_RULE_ID
    )


def test_fi_sv_effect_terminal_account_keeps_bare_conflict_without_scoped_proof() -> None:
    """The precedence rule cannot manufacture a missing scoped witness."""

    source_statute = "2025/572"
    operation = LegalOperation(
        op_id="op-11",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(
                ("chapter", "2"),
                ("section", "15"),
                ("subsection", "2"),
            )
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="15"),
        source=OperationSource(statute_id=source_statute),
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "op-11",
                    "action_type": "replace",
                    "target_unit_kind": "section",
                    "target_norm": "15",
                    "target_chapter": "2",
                    "target_paragraph": "2",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute=source_statute,
                target_path=(("section", "15"),),
                binding_status="CONTRADICTION",
                relation="AMBIGUOUS",
                binding_ref="bare-section-15-conflict",
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION
    assert rows[0].payload_binding_join_mode is PayloadBindingJoinMode.UNSCOPED_SOURCE_CONTAINER
    assert rows[0].payload_binding_join_rule_id == ""


def test_fi_sv_effect_terminal_account_reconciles_typed_unique_scope_rewrite() -> None:
    """A proved FI chapter rewrite may join its source-body chapter alias."""

    source_statute = "2005/275"
    target = LegalAddress(path=(("chapter", "6"), ("section", "31")))
    payload = IRNode(kind=IRNodeKind.SECTION, label="31")
    scope = ScopeConfidence(
        tag="chapter_scope_stripped_unique_section",
        source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
        confidence=ScopeResolutionConfidence.REWRITTEN,
        resolved_chapter="6",
    )
    resolved = ResolvedOp(
        op=AmendmentOp(
            op_id="replace-31",
            op_type=OpType.REPLACE,
            target_section="31",
            target_unit_kind="section",
            target_chapter="6",
            source_statute=source_statute,
            scope_provenance_tags=("chapter_scope_stripped_unique_section",),
            scope_confidence=scope,
        ),
        muutos_ir=payload,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="31",
        target_unit_kind="section",
        op_id="replace-31",
        _op_type_seed=OpType.REPLACE,
        _target_address_override=target,
        _source_statute_override=source_statute,
        scope_provenance_tags=("chapter_scope_stripped_unique_section",),
        scope_confidence=scope,
    )
    binding = _payload_binding_finding(
        source_statute=source_statute,
        target_path=(("chapter", "4"), ("section", "31")),
        payload_source_path=(("chapter", "4"), ("section", "31")),
        binding_ref="source-chapter-4-section-31",
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        resolved_operations=(resolved,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "replace-31",
                    "action_type": "replace",
                    "target_unit_kind": "section",
                    "target_norm": "31",
                    "target_chapter": "6",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(binding,),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert rows[0].payload_binding_ref == "source-chapter-4-section-31"
    assert (
        rows[0].payload_binding_join_mode
        is PayloadBindingJoinMode.SOURCE_SCOPE_RECONCILED
    )
    assert rows[0].payload_binding_join_rule_id == FI_SV_PAYLOAD_SCOPE_CROSSWALK_RULE_ID


def test_fi_sv_effect_terminal_account_reconciles_base_scope_for_descendant() -> None:
    """An immutable-base chapter crosswalk also covers a typed descendant."""

    source_statute = "1995/1171"
    target = LegalAddress(
        path=(("chapter", "11"), ("section", "48"), ("subsection", "2"))
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label="48")
    scope = ScopeConfidence(
        tag="chapter_scope_from_base_unique_descendant",
        source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter="11",
    )
    resolved = ResolvedOp(
        op=AmendmentOp(
            op_id="replace-48-2",
            op_type=OpType.REPLACE,
            target_section="48",
            target_unit_kind="section",
            target_chapter="11",
            target_paragraph=2,
            source_statute=source_statute,
            scope_provenance_tags=("chapter_scope_from_base_unique_descendant",),
            scope_confidence=scope,
        ),
        muutos_ir=payload,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="48",
        target_unit_kind="section",
        op_id="replace-48-2",
        _op_type_seed=OpType.REPLACE,
        _target_address_override=target,
        _source_statute_override=source_statute,
        scope_provenance_tags=("chapter_scope_from_base_unique_descendant",),
        scope_confidence=scope,
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        resolved_operations=(resolved,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "replace-48-2",
                    "action_type": "replace",
                    "target_unit_kind": "section",
                    "target_norm": "48",
                    "target_chapter": "11",
                    "target_paragraph": "2",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute=source_statute,
                target_path=(("chapter", "3"), ("section", "48")),
                payload_source_path=(("chapter", "4"), ("section", "48")),
                binding_ref="source-chapter-4-section-48",
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
    assert rows[0].payload_binding_join_mode is PayloadBindingJoinMode.SOURCE_SCOPE_RECONCILED
    assert rows[0].payload_binding_join_rule_id == FI_SV_PAYLOAD_SCOPE_CROSSWALK_RULE_ID


def test_fi_sv_effect_terminal_account_does_not_reconcile_unwitnessed_scope_alias() -> None:
    """A same-label chapter change without the unique rewrite proof stays blocked."""

    source_statute = "2005/275"
    target = LegalAddress(path=(("chapter", "6"), ("section", "31")))
    payload = IRNode(kind=IRNodeKind.SECTION, label="31")
    resolved = ResolvedOp(
        op=AmendmentOp(
            op_id="replace-31",
            op_type=OpType.REPLACE,
            target_section="31",
            target_unit_kind="section",
            target_chapter="6",
            source_statute=source_statute,
        ),
        muutos_ir=payload,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="31",
        target_unit_kind="section",
        op_id="replace-31",
        _op_type_seed=OpType.REPLACE,
        _target_address_override=target,
        _source_statute_override=source_statute,
    )
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(),
        resolved_operations=(resolved,),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": source_statute,
                "detail": {
                    "op_id": "replace-31",
                    "action_type": "replace",
                    "target_unit_kind": "section",
                    "target_norm": "31",
                    "target_chapter": "6",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(
            _payload_binding_finding(
                source_statute=source_statute,
                target_path=(("chapter", "4"), ("section", "31")),
                payload_source_path=(("chapter", "4"), ("section", "31")),
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS
    assert rows[0].payload_binding_join_mode is None


def test_fi_sv_effect_terminal_account_keeps_duplicate_unscoped_containers_ambiguous() -> None:
    operation = LegalOperation(
        op_id="replace-46-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("chapter", "11"), ("section", "46"), ("subsection", "1"))
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="46"),
        source=OperationSource(statute_id="1995/1171"),
    )
    audit = {
        "kind": "APPLY.RESOLVED_OP_AUDIT",
        "source_statute": "1995/1171",
        "detail": {
            "op_id": "replace-46-1",
            "action_type": "replace",
            "target_unit_kind": "section",
            "target_norm": "46",
            "target_chapter": "11",
            "target_paragraph": "1",
            "disposition": "APPLIED",
        },
    }
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(operation,),
        observations=(audit,),
        findings=(
            _payload_binding_finding(
                source_statute="1995/1171",
                target_path=(("section", "46"),),
                binding_ref="bare-section-46-a",
            ),
            _payload_binding_finding(
                source_statute="1995/1171",
                target_path=(("section", "46"),),
                binding_ref="bare-section-46-b",
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS
    assert rows[0].payload_binding_join_mode is PayloadBindingJoinMode.AMBIGUOUS


def test_sv_replay_terminal_account_prefers_exact_section_binding() -> None:
    """Real FI/SV replay witness for the ancestor-shadowing regression.

    Named repeal-expires preparation is now a supported parent compiler-input
    disposition, so unresolved siblings beside ordinary terminals no longer
    blank the prepared-membership crosswalk for 2010/76.
    """

    from pathlib import Path

    from farchive import Farchive

    from lawvm.finland.expression_lane import (
        ExpressionLaneSourceMissing,
        FinlandExpressionLane,
    )
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.transparent_store import TransparentCorpusStore

    archive_path = Path("data/finlex.farchive")
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True), cache_only=True
    )
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        lane.source_pair(store, "2017/411")
    except ExpressionLaneSourceMissing:
        pytest.skip("the local archive lacks the 2017/411 FI/SV expression pair")

    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2010/76",
            mode="legal_pit",
            corpus=store,
            quiet=True,
            build_full_products=True,
            expression_lane=lane,
        )
    )
    rows = {
        row.op_id: row
        for row in replay.products.fi_sv_effect_terminal_account
        if row.source_statute == "2017/411"
    }
    coverage = replay.products.fi_sv_effect_terminal_coverage
    assert coverage is not None
    assert coverage.complete
    assert coverage.terminal_row_count == coverage.expected_occurrence_count

    for op_id in ("op_14", "op_15", "op_17"):
        row = rows[op_id]
        assert row.status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
        assert row.payload_binding_status is not None
        assert row.payload_binding_status.value == "PROVED"
        assert row.payload_binding_relation is not None
        assert row.payload_binding_relation.value == "IDENTICAL_ADDRESS"


def test_sv_2000_1259_legal_pit_refuses_all_unresolved_parent_population() -> None:
    """All-unresolved multi-source legal_pit must refuse, not degrade silently.

    2000/1259 currently retains only unresolved parent terminals. The unresolved
    companion exemption requires at least one ordinary or checked terminal; an
    all-unresolved population stays OutcomeRefusal. Nearest-section SV binding
    remains pinned by synthetic fixtures in this module.
    """

    from pathlib import Path

    from farchive import Farchive

    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionReceivingOutcomeRefusal,
        replay_xml,
    )
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.transparent_store import TransparentCorpusStore

    archive_path = Path("data/finlex.farchive")
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True), cache_only=True
    )
    try:
        with pytest.raises(FinlandParentCompositionReceivingOutcomeRefusal) as refused:
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2000/1259",
                    mode="legal_pit",
                    corpus=store,
                    quiet=True,
                    build_full_products=True,
                    expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
                )
            )
        findings = refused.value.finland_disagreement.findings
        assert findings
        assert all(
            finding.code is FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED
            for finding in findings
        )
        terminals = refused.value.finland_disagreement.candidate.source_terminals
        assert len(terminals) >= 2
        assert all(
            terminal.terminal_kind.name == "UNRESOLVED" for terminal in terminals
        )
    finally:
        store.close()


def test_sv_2011_587_official_refuses_unresolved_parent_with_prepared_membership() -> None:
    """2011/587 official_consolidation must not blank-bypass parent disagreement.

    The 2025/572 scoped-proof SV binding remains covered by synthetic fixtures
    using FI_SV_PAYLOAD_SCOPED_PROOF_PRECEDENCE_RULE_ID. Full parent replay
    currently retains unresolved companions with a prepared-membership
    crosswalk gap; OutcomeRefusal conserves that account.
    """

    from pathlib import Path

    from farchive import Farchive

    from lawvm.finland.checked_transition_history_ingress import (
        FinlandParentReceivingFindingCode,
    )
    from lawvm.finland.expression_lane import (
        ExpressionLaneSourceMissing,
        FinlandExpressionLane,
    )
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionReceivingOutcomeRefusal,
        replay_xml,
    )
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.transparent_store import TransparentCorpusStore

    archive_path = Path("data/finlex.farchive")
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True), cache_only=True
    )
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "2025/572")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 2025/572 FI/SV expression pair")
        with pytest.raises(FinlandParentCompositionReceivingOutcomeRefusal) as refused:
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2011/587",
                    mode="official_consolidation",
                    corpus=store,
                    quiet=True,
                    build_full_products=True,
                    expression_lane=lane,
                )
            )
        codes = {
            finding.code for finding in refused.value.finland_disagreement.findings
        }
        assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in codes
        assert FinlandParentReceivingFindingCode.COMPILER_INPUT_MEMBERSHIP in codes
    finally:
        store.close()


def test_sv_replay_terminal_account_proves_uncovered_body_payload() -> None:
    """A recovered body INSERT is closed by its coverage-source binding."""

    from pathlib import Path

    from farchive import Farchive

    from lawvm.finland.expression_lane import (
        ExpressionLaneSourceMissing,
        FinlandExpressionLane,
    )
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.transparent_store import TransparentCorpusStore

    archive_path = Path("data/finlex.farchive")
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True), cache_only=True
    )
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            lane.source_pair(store, "2002/1300")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 2002/1300 FI/SV expression pair")
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1985/434",
                mode="official_consolidation",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        row = next(
            row
            for row in replay.products.fi_sv_effect_terminal_account
            if row.source_statute == "2002/1300" and row.op_id == "uncovered_insert_1"
        )
        assert row.status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
        assert row.payload_binding_status is not None
        assert row.payload_binding_status.value == "PROVED"
        assert row.payload_binding_ref.endswith(":coverage:section_1:section_1")
    finally:
        store.close()


def test_sv_replay_terminal_account_reconciles_historical_scoped_sections() -> None:
    """Real 1993/1058 witness for FI leaf bindings under scoped replay paths."""

    from pathlib import Path

    from farchive import Farchive

    from lawvm.finland.expression_lane import (
        ExpressionLaneSourceMissing,
        FinlandExpressionLane,
    )
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.transparent_store import TransparentCorpusStore

    archive_path = Path("data/finlex.farchive")
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True), cache_only=True
    )
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        lane.source_pair(store, "1995/1171")
    except ExpressionLaneSourceMissing:
        store.close()
        pytest.skip("the local archive lacks the 1995/1171 FI/SV expression pair")
    try:
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1993/1058",
                mode="official_consolidation",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=lane,
            )
        )
        rows = {
            row.op_id: row
            for row in replay.products.fi_sv_effect_terminal_account
            if row.source_statute == "1995/1171"
        }
        coverage = replay.products.fi_sv_effect_terminal_coverage
        assert coverage is not None
        assert coverage.complete
        assert coverage.terminal_row_count == coverage.expected_occurrence_count

        for op_id in ("op_7", "op_54"):
            row = rows[op_id]
            assert row.status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
            assert (
                row.payload_binding_join_mode
                is PayloadBindingJoinMode.UNSCOPED_SOURCE_CONTAINER
            )
        for op_id in ("op_43", "op_46", "op_47", "op_48"):
            row = rows[op_id]
            assert row.status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
            assert row.payload_binding_join_mode is PayloadBindingJoinMode.SOURCE_SCOPE_RECONCILED
            assert row.payload_binding_join_rule_id == FI_SV_PAYLOAD_SCOPE_CROSSWALK_RULE_ID
    finally:
        store.close()


def test_sv_replay_terminal_account_reconciles_unique_source_scope_rewrite() -> None:
    """Real 2002/195 witness for FI body chapter 4 versus live chapter 6."""

    from pathlib import Path

    from farchive import Farchive

    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.transparent_store import TransparentCorpusStore

    archive_path = Path("data/finlex.farchive")
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True), cache_only=True
    )
    try:
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2002/195",
                mode="legal_pit",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
            )
        )
        row = next(
            row
            for row in replay.products.fi_sv_effect_terminal_account
            if row.source_statute == "2005/275" and row.op_id == "op_15"
        )
        assert row.status is FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD
        assert row.payload_binding_join_mode is PayloadBindingJoinMode.SOURCE_SCOPE_RECONCILED
        assert str(row.target_address) == "chapter:6/section:31"
        assert str(row.payload_source_address) == "chapter:4/section:31"
    finally:
        store.close()


def test_fi_sv_effect_terminal_account_rejects_source_shaped_chapter() -> None:
    row = build_fi_sv_effect_terminal_account(
        legal_operations=(
            LegalOperation(
                op_id="replace-7",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=LegalAddress(
                    path=(("chapter", "7kap"), ("section", "4"))
                ),
                payload=IRNode(kind=IRNodeKind.SECTION, label="4"),
                source=OperationSource(statute_id="2020/4"),
            ),
        ),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2020/4",
                "detail": {
                    "op_id": "replace-7",
                    "action_type": "replace",
                    "target_norm": "4",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(),
    )

    assert row[0].target_address is None
    assert "7kap" not in str(row[0].to_observation())


def test_fi_sv_effect_terminal_account_does_not_join_source_shaped_legacy_audit() -> None:
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(
            LegalOperation(
                op_id="replace-7",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=LegalAddress(
                    path=(("chapter", "7"), ("section", "4"))
                ),
                payload=IRNode(kind=IRNodeKind.SECTION, label="4"),
                source=OperationSource(statute_id="2020/4"),
            ),
        ),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2020/4",
                "detail": {
                    "op_id": "replace-7",
                    "action_type": "replace",
                    "target_unit_kind": "chapter",
                    "target_norm": "7kap",
                    "disposition": "APPLIED",
                },
            },
        ),
        findings=(),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING
    assert rows[0].disposition == "MISSING_AUDIT"


def test_fi_sv_effect_terminal_account_consumes_typed_relabel_skip_as_noop() -> None:
    rows = build_fi_sv_effect_terminal_account(
        legal_operations=(
            _operation(
                "renumber-2a",
                StructuralAction.RENUMBER,
                payload=False,
                source_statute="2000/649",
                target_label="2a",
            ),
        ),
        observations=(
            {
                "kind": "APPLY.RESOLVED_OP_AUDIT",
                "source_statute": "2000/649",
                "detail": {
                    "op_id": "renumber-2a",
                    "action_type": "renumber",
                    "target_norm": "2a",
                    "disposition": "APPLY_FAILED",
                },
            },
        ),
        findings=(
            Finding(
                kind="APPLY.RELABEL_SKIPPED",
                role="obligation",
                stage="apply",
                detail={
                    "op_id": "renumber-2a",
                    "reason_code": "destination_exists",
                },
                source_statute="2000/649",
                blocking=True,
            ),
        ),
    )

    assert rows[0].status is FiSvEffectTerminalStatus.DECLARED_NOOP


def test_sv_replay_repeated_equivalent_item_insert_is_audited_noop() -> None:
    """Real FI/SV witness: 1989/661 repeats item 4a from 1988/1248."""
    from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks

    failed_ops = []
    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="1968/360",
            mode="official_consolidation",
            quiet=True,
            build_full_products=True,
            include_attachment_supplements=False,
            oracle_selector=ConsolidatedArtifactSelector.exact_embedded_version("20260023"),
            expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
        ),
        sinks=ReplayXmlSinks(failed_ops_out=failed_ops),
    )

    row = next(
        row
        for row in replay.products.fi_sv_effect_terminal_account
        if row.source_statute == "1989/661" and row.op_id == "op_20"
    )
    assert row.status is FiSvEffectTerminalStatus.DECLARED_NOOP
    assert str(row.target_address) == "chapter:2/section:8/subsection:1/item:4a"
    assert not [op for op in failed_ops if getattr(op, "amendment_id", "") == "1989/661"]
    assert any(
        finding.source_statute == "1989/661"
        and finding.detail.get("code") == "ITEM_TARGET_SLOT_OCCUPIED"
        and finding.detail.get("resolution_rule_id")
        == "fi.item_insert.occupied_equivalent_payload_noop.v1"
        for finding in replay.findings
    )


def test_sv_replay_accounts_unsupported_top_level_operation_candidates() -> None:
    """2009/1182 keeps appendix/nimike declines in the terminal account."""
    from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest

    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2009/1182",
            mode="official_consolidation",
            quiet=True,
            build_full_products=True,
            include_attachment_supplements=False,
            oracle_selector=ConsolidatedArtifactSelector.bench_comparable(),
            expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
        )
    )

    strict_declines = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
        and finding.detail.get("reason_code") == "ELAB.UNSUPPORTED_TOP_LEVEL_TARGET"
    )
    assert strict_declines
    terminal_reasons = tuple(
        row.reason for row in replay.products.fi_sv_effect_terminal_account
    )
    assert len(strict_declines) <= sum(
        "unsupported Finland top-level" in reason for reason in terminal_reasons
    )


def test_canonical_structural_address_preserves_typed_address_metadata() -> None:
    address = LegalAddress(
        path=(
            ("part", "II avdelningen"),
            ("chapter", "7 kap."),
            ("section", "4"),
        ),
        ordinals=((1, 2),),
        root="supplements",
    )

    canonical = canonical_structural_address(address)

    assert canonical is not None
    assert canonical.path == (
        ("part", "2"),
        ("chapter", "7"),
        ("section", "4"),
    )
    assert canonical.ordinals == ((1, 2),)
    assert canonical.root == "supplements"
