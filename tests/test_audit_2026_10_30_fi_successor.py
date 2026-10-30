"""CORE-01: a post-write failure must not publish the landed tree as the next statute.

Synthetic drivers. They are not corpus proof. The authority failure is injected
at the production post-write gate; the successor is the value the executor installs.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from lxml import etree

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    LandedWriteMissingFindingSinkError,
    WriteReceiptTotalityError,
    apply_resolved_op_with_audit,
)
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.target_selector_facades import fi_section_target


def _ctx(state: ReplayState) -> StatuteContext:
    return StatuteContext(
        id="100/2010",
        title="Synthetic",
        base_ir=state.ir,
        base_xml_bytes=b"<akn/>",
    )


def _replace_rop(op_id: str, text: str) -> ResolvedOp:
    source = LegalAddress(path=(("section", "1"),))
    lo = LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=source,
        source=OperationSource(statute_id="12/2015", effective="2024-06-01"),
    )
    op = AmendmentOp(
        op_id=op_id,
        op_type=OpType.REPLACE,
        source_statute="12/2015",
        lo=lo,
        **fi_section_target("1"),
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1", text=text),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=source,
        op_source=lo.source,
    )


def _body(text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=text),),
    )


def _section_text(tree: IRNode) -> str:
    return tree.children[0].text or ""


def _drive_post_write_failure(
    *,
    findings: list[Any] | None,
) -> tuple[Any, ApplyResolvedOpSinks, IRNode, ReplayState]:
    import lawvm.finland.apply_resolved_op as apply_mod

    before = _body("old")
    state = ReplayState(before)
    failed = _body("failed-candidate")
    rop = _replace_rop("replace_failed", "failed-candidate")

    def _land(current: ReplayState, *_args: Any, **_kwargs: Any) -> ReplayState:
        return current.with_ir(failed)

    def _refuse(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("authority refused after receipt")

    sinks = ApplyResolvedOpSinks(
        findings_out=findings,
        mutation_events_out=[],
        failed_ops_out=[],
    )
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        patch.setattr(apply_mod, "_enforce_per_op_apply_authority", _refuse)
        result = apply_resolved_op_with_audit(request, sinks)
    return result, sinks, failed, state


def test_post_write_authority_failure_keeps_prestate_with_and_without_findings() -> None:
    findings: list[Any] = []
    present, present_sinks, failed, prestate = _drive_post_write_failure(
        findings=findings,
    )
    assert present.disposition == "APPLY_FAILED"
    assert present.state is prestate
    assert present.state.ir is not failed
    assert present.landed_evidence is not None
    assert present.landed_evidence.full_tree_after is failed
    assert present.landed_evidence.receipt is present_sinks.write_receipts_out[0]
    rejected = present.rejected_landed_write
    assert rejected is not None
    assert rejected.failed_candidate.ir is failed
    assert rejected.receipt is present.landed_evidence.receipt
    assert rejected.exception_type == "builtins.RuntimeError"
    assert rejected.exception_diagnostic == "authority refused after receipt"
    assert any(
        finding.blocking
        and finding.detail.get("post_write_gate_exception") is True
        and finding.detail.get("post_write_gate_error")
        == "authority refused after receipt"
        for finding in findings
    )

    absent, absent_sinks, absent_failed, absent_prestate = _drive_post_write_failure(
        findings=None,
    )
    assert absent_sinks.findings_out is None
    assert absent.disposition == "APPLY_FAILED"
    assert absent.state is absent_prestate
    assert absent.state.ir is not absent_failed
    assert absent.landed_evidence is not None
    assert absent.landed_evidence.full_tree_after is absent_failed
    assert absent_sinks.write_receipts_out == [absent.landed_evidence.receipt]
    absent_rejected = absent.rejected_landed_write
    assert absent_rejected is not None
    assert absent_rejected.failed_candidate.ir is absent_failed
    assert absent_rejected.exception_diagnostic == "authority refused after receipt"
    assert absent_rejected.receipt is absent.landed_evidence.receipt


def test_following_executor_op_does_not_see_failed_candidate() -> None:
    import lawvm.finland.apply_ops_executor as executor_mod
    import lawvm.finland.apply_resolved_op as apply_mod

    initial = _body("old")
    failed = _body("failed-candidate")
    second = _body("second-applied")
    state = ReplayState(initial)
    resolved = [
        _replace_rop("replace_failed", "failed-candidate"),
        _replace_rop("replace_next", "second-applied"),
    ]
    seen: list[tuple[str, IRNode]] = []
    real_apply = executor_mod.apply_resolved_op_with_audit

    def _spy(request: ApplyResolvedOpRequest, sinks: ApplyResolvedOpSinks) -> Any:
        seen.append((request.rop.op_id or "", request.state.ir))
        return real_apply(request, sinks)

    def _land(current: ReplayState, *_args: Any, **kwargs: Any) -> ReplayState:
        op_id = kwargs["rop"].op_id
        if op_id == "replace_failed":
            return current.with_ir(failed)
        return current.with_ir(second)

    def _refuse(*_args: Any, **kwargs: Any) -> None:
        if kwargs["rop"].op_id == "replace_failed":
            raise RuntimeError("authority refused after receipt")

    findings: list[Any] = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(executor_mod, "apply_resolved_op_with_audit", _spy)
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        patch.setattr(apply_mod, "_enforce_per_op_apply_authority", _refuse)
        result = _apply_ops_to_tree_typed(
            ApplyOpsRequest(
                state=state,
                ctx=_ctx(state),
                resolved=resolved,
                ops=[rop.op for rop in resolved],
                source_model=AmendmentSourceModel.from_tree(
                    etree.fromstring(b"<body/>")
                ),
                johto="",
                amendment_id="12/2015",
                source_title="Synthetic",
                amendment_issue_date=dt.date(2024, 6, 1),
                amendment_effective_date=dt.date(2024, 6, 1),
                amendment_expiry_date=None,
                replay_mode="official_consolidation",
                strict_profile=None,
                vts_ops_enrich_done=True,
            ),
            ApplyOpsSinks(
                lo_ops_out=[],
                failed_ops_out=[],
                source_pathologies_out=[],
                mutation_events_out=[],
                findings_out=findings,
            ),
        )

    assert [op_id for op_id, _tree in seen] == ["replace_failed", "replace_next"]
    assert seen[0][1] is initial
    assert seen[1][1] is initial
    assert _section_text(seen[1][1]) == "old"
    assert result.ir is second
    assert _section_text(result.ir) == "second-applied"
    assert any(
        finding.detail.get("post_write_gate_exception") is True
        for finding in findings
    )


def test_following_executor_op_without_findings_keeps_receipt_and_prestate() -> None:
    import lawvm.finland.apply_ops_executor as executor_mod
    import lawvm.finland.apply_resolved_op as apply_mod

    initial = _body("old")
    failed = _body("failed-candidate")
    state = ReplayState(initial)
    resolved = [
        _replace_rop("replace_failed", "failed-candidate"),
        _replace_rop("replace_next", "second-applied"),
    ]
    seen: list[IRNode] = []
    real_apply = executor_mod.apply_resolved_op_with_audit

    def _spy(request: ApplyResolvedOpRequest, sinks: ApplyResolvedOpSinks) -> Any:
        seen.append(request.state.ir)
        return real_apply(request, sinks)

    def _land(current: ReplayState, *_args: Any, **kwargs: Any) -> ReplayState:
        if kwargs["rop"].op_id == "replace_failed":
            return current.with_ir(failed)
        return current

    def _refuse(*_args: Any, **kwargs: Any) -> None:
        if kwargs["rop"].op_id == "replace_failed":
            raise RuntimeError("authority refused after receipt")

    sinks = ApplyOpsSinks(
        lo_ops_out=[],
        mutation_events_out=[],
        source_pathologies_out=[],
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(executor_mod, "apply_resolved_op_with_audit", _spy)
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        patch.setattr(apply_mod, "_enforce_per_op_apply_authority", _refuse)
        result = _apply_ops_to_tree_typed(
            ApplyOpsRequest(
                state=state,
                ctx=_ctx(state),
                resolved=resolved,
                ops=[rop.op for rop in resolved],
                source_model=AmendmentSourceModel.from_tree(
                    etree.fromstring(b"<body/>")
                ),
                johto="",
                amendment_id="12/2015",
                source_title="Synthetic",
                amendment_issue_date=dt.date(2024, 6, 1),
                amendment_effective_date=dt.date(2024, 6, 1),
                amendment_expiry_date=None,
                replay_mode="official_consolidation",
                strict_profile=None,
                vts_ops_enrich_done=True,
            ),
            sinks,
        )

    assert sinks.findings_out is None
    assert seen == [initial, initial]
    assert result.ir is initial
    assert sinks.write_receipts_out
    assert sinks.write_receipts_out[0].post_hashes
    assert not any(
        operation.payload is not None and "failed-candidate" in str(operation.payload)
        for operation in (sinks.lo_ops_out or [])
    )


def test_admitted_apply_still_publishes_landed_state() -> None:
    import lawvm.finland.apply_resolved_op as apply_mod

    before = _body("old")
    state = ReplayState(before)
    landed = _body("admitted")
    rop = _replace_rop("replace_ok", "admitted")

    def _land(current: ReplayState, *_args: Any, **_kwargs: Any) -> ReplayState:
        return current.with_ir(landed)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        result = apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=_ctx(state),
                rop=rop,
                amendment_id="12/2015",
                replay_mode="official_consolidation",
            ),
            ApplyResolvedOpSinks(findings_out=[], mutation_events_out=[]),
        )

    assert result.disposition == "APPLIED"
    assert result.state.ir is landed
    assert result.rejected_landed_write is None
    assert result.landed_evidence is not None
    assert result.landed_evidence.full_tree_after is landed


def test_no_write_apply_failed_still_returns_prestate() -> None:
    import lawvm.finland.apply_resolved_op as apply_mod

    state = ReplayState(_body("old"))
    rop = _replace_rop("replace_soft", "unused")

    def _boom(*_args: Any, **_kwargs: Any) -> ReplayState:
        raise RuntimeError("typed apply exploded")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _boom)
        result = apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=_ctx(state),
                rop=rop,
                amendment_id="12/2015",
                replay_mode="official_consolidation",
            ),
            ApplyResolvedOpSinks(
                findings_out=[],
                mutation_events_out=[],
                failed_ops_out=[],
            ),
        )

    assert result.state is state
    assert result.disposition == "APPLY_FAILED"
    assert result.landed_evidence is None
    assert result.rejected_landed_write is None


def test_post_write_fail_loud_families_still_raise() -> None:
    import lawvm.finland.apply_resolved_op as apply_mod

    state = ReplayState(_body("old"))
    rop = _replace_rop("replace_loud", "x")
    landed = _body("landed")
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=_ctx(state),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
    )

    def _land(current: ReplayState, *_args: Any, **_kwargs: Any) -> ReplayState:
        return current.with_ir(landed)

    def _fi_contract(*_args: Any, **_kwargs: Any) -> ReplayState:
        raise RuntimeError("FI_MIGRATION_REBASE_PATH_EMPTY")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _fi_contract)
        with pytest.raises(RuntimeError, match="^FI_MIGRATION_REBASE_PATH_EMPTY$"):
            apply_resolved_op_with_audit(
                request,
                ApplyResolvedOpSinks(findings_out=[], mutation_events_out=[]),
            )

    def _type_error(*_args: Any, **_kwargs: Any) -> None:
        raise TypeError("post-write programming defect")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        patch.setattr(apply_mod, "_enforce_per_op_apply_authority", _type_error)
        with pytest.raises(TypeError, match="post-write programming defect"):
            apply_resolved_op_with_audit(
                request,
                ApplyResolvedOpSinks(findings_out=[], mutation_events_out=[]),
            )

    def _totality(*_args: Any, **_kwargs: Any) -> None:
        raise WriteReceiptTotalityError("one landed write, zero receipts")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        patch.setattr(apply_mod, "_collect_op_write_receipt", _totality)
        with pytest.raises(WriteReceiptTotalityError):
            apply_resolved_op_with_audit(
                request,
                ApplyResolvedOpSinks(findings_out=[], mutation_events_out=[]),
            )

    def _receiptless(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("receipt exploded")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apply_mod, "_apply_op_with_attempt_recorder", _land)
        patch.setattr(apply_mod, "_collect_op_write_receipt", _receiptless)
        with pytest.raises(LandedWriteMissingFindingSinkError):
            apply_resolved_op_with_audit(
                request,
                ApplyResolvedOpSinks(mutation_events_out=[]),
            )
