"""Legal-PIT whole-section true removals through the checked history owners.

The 1992/1015 amendment repeals 5, 8, 9 and 10 § outright while replacing
2 §:n 2 momentti and 15 §.  The checked base-origin consumer is the replay
product population; ``lawvm show`` keeps its existing unresolved-influence
refusal for this work and date, so this module reads the materialized state
directly instead of bypassing that safety gate.
"""

from __future__ import annotations

from typing import Any

import pytest

from lawvm.core import timeline_results as core
from lawvm.core import tree_ops
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland.replay_entrypoint import ReplayXmlRequest, replay_xml
from lawvm.finland.statute import ReplayResult

_SECTION_TARGETS = {
    (("section", "5"),),
    (("section", "8"),),
    (("section", "9"),),
    (("section", "10"),),
}


@pytest.fixture(scope="module")
def pit_1993() -> tuple[Any, Any, ReplayResult]:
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
        captured["result"] = replay_xml(
            request=ReplayXmlRequest(
                parent_id="1988/718",
                mode="legal_pit",
                as_of="1993-01-01",
                quiet=True,
            )
        )
    process = captured["disagreement"].candidate.source_terminals[2].process_evidence
    execution = real_adapt(captured["disagreement"]).receiving_input.source_terminals[2].execution_evidence
    return process, execution, captured["result"]


def test_1988_718_1993_section_removal_members_all_join(pit_1993) -> None:
    process, execution, result = pit_1993

    assert type(result) is ReplayResult
    assert len(process.applied_members) == 10
    assert len(process.member_emission_captures) == 10
    assert len(execution.member_emission_relations) == 10

    removed_targets = {
        member.rop.op.lo.target.path
        for member in process.applied_members
        if member.rop.resolved_action_type == "REPEAL"
        and member.rop.op.lo is not None
        and member.rop.op.lo.target.path in _SECTION_TARGETS
    }
    assert removed_targets == _SECTION_TARGETS
    captured_targets = {
        capture.emitted_operation.target.path
        for capture in process.member_emission_captures
        if capture.emitted_operation.target.path in _SECTION_TARGETS
    }
    assert captured_targets == _SECTION_TARGETS

    findings: list[tuple[str, str, str]] = []
    core.check_timeline_parent_member_emission_relations(
        execution,
        path="execution",
        refuse=lambda code, path, detail: findings.append(
            (code.value, path, detail)
        ),
    )
    assert findings == []


def test_1988_718_1993_materialized_state_holds_removals_and_replacements(
    pit_1993,
) -> None:
    _process, _execution, result = pit_1993
    ir = result.products.materialized_state.ir

    for target in sorted(_SECTION_TARGETS):
        assert tree_ops.resolve(ir, target) is None

    replacement = tree_ops.resolve(
        ir, (("section", "15"), ("subsection", "1"), ("content", ""))
    )
    assert replacement is not None
    assert "31 päivään joulukuuta 1996" in replacement.text

    subsection_two = tree_ops.resolve(
        ir, (("section", "2"), ("subsection", "2"), ("content", ""))
    )
    assert subsection_two is not None
    assert subsection_two.text.startswith("Vuoden 1993 alusta lukien")

    section_six = tree_ops.resolve(ir, (("section", "6"), ("subsection", "2")))
    assert section_six is not None
    remaining_labels = {
        child.label for child in section_six.children if child.kind.value == "paragraph"
    }
    assert remaining_labels == {"1", "3", "7", "8", "9"}
