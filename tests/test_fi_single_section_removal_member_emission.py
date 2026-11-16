"""Single-section payloadless REPEAL through the checked ingress.

`2016/607` is amended by `2020/681`, which repeals section 2 outright. The
capture carries a `FiSectionRemovalProjection` even though the old grouped
payloadless-repeal profile gate is false; the removal projection itself
authorizes the relation, and Core checks the exact correspondence.
"""

from __future__ import annotations

from typing import Any

import pytest

from lawvm.core import timeline_results as core
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland.replay_entrypoint import ReplayXmlRequest, replay_xml


@pytest.fixture(scope="module")
def terminal_two() -> tuple[Any, Any, Any, Any]:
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
        # The parent later refuses checked history on a nonempty executable
        # operation population. The neutral-copy disagreement is retained
        # before that later gate; this test observes the capture relation only.
        try:
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2016/607",
                    mode="legal_pit",
                    as_of="2025-01-01",
                    quiet=True,
                )
            )
        except Exception:
            pass
    disagreement = captured["disagreement"]
    process = disagreement.candidate.source_terminals[1].process_evidence
    neutral = real_adapt(disagreement)
    execution = neutral.receiving_input.source_terminals[1].execution_evidence
    return process, execution, disagreement, neutral


def test_2016_607_single_section_removal_capture_maps_to_core(terminal_two) -> None:
    process, execution, disagreement, neutral = terminal_two
    from lawvm.finland.replay_history_emission import (
        FiSectionRemovalProjection,
    )

    assert len(process.applied_members) == 1
    assert len(process.member_emission_captures) == 1
    capture = process.member_emission_captures[0]
    assert type(capture.projection) is FiSectionRemovalProjection
    assert capture.emitted_operation.target.path == (("section", "2"),)

    assert len(execution.member_emission_relations) == 1
    relation = execution.member_emission_relations[0]
    assert type(relation.payload_correspondence) is (
        core.ExactSectionRemovalCorrespondence
    )

    findings: list[tuple[str, str, str]] = []
    core.check_timeline_parent_member_emission_relations(
        execution,
        path="execution",
        refuse=lambda code, path, detail: findings.append(
            (code.value, path, detail)
        ),
    )
    assert findings == []

    neutral_findings = (
        ingress.check_finland_parent_neutral_original_copy(
            expected_population=disagreement.expected_population,
            candidate=disagreement.candidate,
            receiver_result=disagreement,
            prepared_input_relation=disagreement.prepared_input_relation,
            proposed_input=neutral.receiving_input,
            emission_bindings=neutral.emission_bindings,
            source_bindings=neutral.source_bindings,
        )
    )
    assert neutral_findings == ()


def test_removal_capture_exception_is_exact_projection_only() -> None:
    from types import SimpleNamespace

    from lawvm.core.ir import IRNode
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.finland.replay_history_emission import (
        FiSectionRemovalProjection,
    )

    witness = PayloadCompletenessWitness(
        kind="complete",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
    )
    removal = FiSectionRemovalProjection(
        payload_completeness=witness,
        target_path=(("section", "2"),),
        before_target=IRNode(
            kind=IRNodeKind.SECTION,
            label="2",
            text="removed",
        ),
    )
    assert ingress._finland_parent_removal_capture_projection(
        SimpleNamespace(projection=removal)
    )
    assert not ingress._finland_parent_removal_capture_projection(
        SimpleNamespace(projection=object())
    )
