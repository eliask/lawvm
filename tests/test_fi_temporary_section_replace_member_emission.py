"""Temporary whole-section REPLACE member emission under a source expiry."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from lawvm.core import timeline_results as core
from lawvm.core.timeline import (
    TimelineCheckedHistoryCompositionRefusal,
    TimelineOutputVerificationRefusal,
)
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland.replay_entrypoint import ReplayXmlRequest, replay_xml
from lawvm.finland.scope import SourceDescendantScopeDisposition


@pytest.fixture(scope="module")
def terminal_two():
    captured: dict[str, Any] = {}
    real_adapt = ingress.adapt_finland_parent_receiving_to_core_input

    def capture(disagreement: Any) -> Any:
        captured["disagreement"] = disagreement
        return real_adapt(disagreement)

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            ingress,
            "adapt_finland_parent_receiving_to_core_input",
            capture,
        )
        with pytest.raises(
            (
                TimelineCheckedHistoryCompositionRefusal,
                TimelineOutputVerificationRefusal,
            )
        ) as exc:
            replay_xml(
                request=ReplayXmlRequest(parent_id="1988/718", quiet=True)
            )
        captured["refusal"] = exc.value
    disagreement = captured["disagreement"]
    process = disagreement.candidate.source_terminals[2].process_evidence
    neutral = real_adapt(disagreement)
    execution = (
        neutral.receiving_input.source_terminals[2].execution_evidence
    )
    return process, execution, captured["refusal"]


def _temporary_resolved_op(process):
    return next(
        member.rop
        for member in process.applied_members
        if member.rop.op.lo is not None
        and member.rop.op.lo.target.path == (("section", "15"),)
    )


def test_1988_718_temporary_section_replace_and_heading_facet_repeals_join(
    terminal_two,
) -> None:
    process, execution, _refusal = terminal_two
    assert len(process.applied_members) == 10
    assert len(execution.member_emission_relations) == 10
    relation_members = {
        relation.member.normalized_operation.op_id
        for relation in execution.member_emission_relations
    }
    assert relation_members == {
        "op_0",
        "op_1",
        "op_2",
        "op_3",
        "op_4",
        "op_5",
        "op_6",
        "op_7",
        "op_10",
        "op_11",
    }

    temporary = _temporary_resolved_op(process)
    assert (
        ingress.finland_parent_temporary_section_replace_member_emission_profile_supported(
            temporary
        )
    )
    for label in ("9", "10"):
        member = next(
            member
            for member in process.applied_members
            if member.rop.op.lo is not None
            and member.rop.op.lo.target.path == (("section", label),)
        )
        assert (
            member.rop._source_descendant_scope_result.disposition
            is SourceDescendantScopeDisposition.CLEAN_NEGATIVE
        )
        assert ingress._finland_parent_original_member_emission_profile_supported_either(
            member.rop
        )


def test_temporary_section_replace_relation_passes_core_consumer(
    terminal_two,
) -> None:
    _process, execution, _refusal = terminal_two
    findings: list[tuple[str, str, str]] = []
    core.check_timeline_parent_member_emission_relations(
        execution,
        path="execution",
        refuse=lambda code, path, detail: findings.append(
            (code.value, path, detail)
        ),
    )
    relation_index = next(
        index
        for index, relation in enumerate(execution.member_emission_relations)
        if relation.member.normalized_operation.op_id == "op_11"
    )
    relation_prefix = f"execution.member_emission_relations[{relation_index}]"
    assert not any(
        path.startswith(relation_prefix) for _code, path, _detail in findings
    )
    assert findings == []


def test_temporary_section_replace_profile_requires_temporary_op(
    terminal_two,
) -> None:
    process, _execution, _refusal = terminal_two
    temporary = _temporary_resolved_op(process)
    assert not ingress.finland_parent_temporary_section_replace_member_emission_profile_supported(
        dataclasses.replace(temporary, is_temporary=False)
    )


def test_temporary_section_replace_profile_requires_source_expiry(
    terminal_two,
) -> None:
    process, _execution, _refusal = terminal_two
    temporary = _temporary_resolved_op(process)
    legal_operation = temporary.op.lo
    assert legal_operation is not None and legal_operation.source is not None
    stripped_lo = dataclasses.replace(
        legal_operation,
        source=dataclasses.replace(
            legal_operation.source,
            expires="",
            expires_original="",
            expiry_chain=(),
        ),
    )
    stripped = dataclasses.replace(
        temporary,
        op=dataclasses.replace(temporary.op, lo=stripped_lo),
    )
    assert not ingress.finland_parent_temporary_section_replace_member_emission_profile_supported(
        stripped
    )


def test_temporary_section_replace_profile_requires_section_replace(
    terminal_two,
) -> None:
    from lawvm.core.semantic_types import StructuralAction

    process, _execution, _refusal = terminal_two
    temporary = _temporary_resolved_op(process)
    legal_operation = temporary.op.lo
    assert legal_operation is not None
    inserted_lo = dataclasses.replace(
        legal_operation, action=StructuralAction.INSERT
    )
    inserted = dataclasses.replace(
        temporary,
        op=dataclasses.replace(temporary.op, lo=inserted_lo),
    )
    assert not ingress.finland_parent_temporary_section_replace_member_emission_profile_supported(
        inserted
    )


def test_1988_718_member_closure_reaches_frozen_output_verification(
    terminal_two,
) -> None:
    _process, _execution, refusal = terminal_two
    assert type(refusal) is TimelineOutputVerificationRefusal
    assert "ordinary_history_composition.ordinary_intervals" in str(refusal)
