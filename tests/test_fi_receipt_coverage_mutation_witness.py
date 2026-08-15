"""Production-path witness for the FI receipt/coverage mutation frontier."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

import lawvm.finland.apply_resolved_op as _apply_module
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_staged,
)
from lawvm.finland.ops import AmendmentOp, ResolvedOp
from lawvm.finland.statute import ReplayState
from lawvm.finland.target_selector_facades import fi_section_target


def _section(text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text=text),),
    )


def _state(text: str) -> ReplayState:
    return ReplayState(
        ir=IRNode(kind=IRNodeKind.BODY, children=(_section(text),))
    )


def _request(state: ReplayState) -> ApplyResolvedOpRequest:
    operation = AmendmentOp(
        op_id="fi_receipt_coverage_witness",
        op_type=cast(Any, "REPLACE"),
        **fi_section_target("1"),
    )
    rop = ResolvedOp.from_amendment_op(
        operation,
        muutos_ir=_section("new"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )
    return ApplyResolvedOpRequest(
        state=state,
        ctx=cast(
            Any,
            SimpleNamespace(
                id="fi/receipt-coverage",
                title="synthetic receipt coverage witness",
                base_ir=state.ir,
                base_xml_bytes=b"<akn/>",
            ),
        ),
        rop=rop,
        amendment_id="fi/receipt-coverage",
        replay_mode="official_consolidation",
        force_apply_pass=True,
    )


def _land_replacement(
    state: ReplayState,
    *_args: object,
    **_kwargs: object,
) -> ReplayState:
    return state.with_ir(_state("new").ir)


def test_staged_apply_receipt_and_coverage_are_both_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real staged apply seam must emit both typed conservation accounts."""
    monkeypatch.setattr(
        _apply_module,
        "_apply_op_with_attempt_recorder",
        _land_replacement,
    )
    sinks = ApplyResolvedOpSinks()
    result = apply_resolved_op_staged(_request(_state("old")), sinks)

    assert result.coverage.unit == "paths"
    assert result.coverage.is_partition()
    assert result.coverage.total == 1
    assert result.coverage.owned == 1
    assert result.coverage.violation == 0
    assert len(sinks.write_receipts_out) == 1
    assert len(sinks.write_audits_out) == 1
    assert sinks.write_audits_out[0].audit_status == "clean"
