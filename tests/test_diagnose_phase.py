from __future__ import annotations

import json
import os
from argparse import Namespace
from types import SimpleNamespace

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.tools import diagnose_phase


def test_diagnose_phase_json_suppresses_raw_replay_chatter_for_1978_38(monkeypatch, capsys) -> None:
    clean_ir = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),))
    clean_state = SimpleNamespace(ir=clean_ir)

    class FakeCorpus:
        def read_source(self, _sid: str) -> bytes:
            return b"<root/>"

    def fake_replay_xml(*, request, sinks=None):
        print("COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED")
        print("REPLACE 10 luku otsikko → FAILED")
        return SimpleNamespace(replay_fold_state=clean_state, state=clean_state)

    def fake_process_muutoslaki(request):
        print("INSERT 10 luku 16 § 2 mom → FAILED")
        return SimpleNamespace(output=request.state)

    monkeypatch.setattr("lawvm.finland.corpus.get_corpus", lambda: FakeCorpus())
    monkeypatch.setattr(
        "lawvm.finland.statute.StatuteContext.from_xml",
        lambda _xml, _postprocessor: SimpleNamespace(base_ir=clean_ir),
    )
    monkeypatch.setattr(
        "lawvm.finland.amendment_selection.resolve_applicable_amendment_records",
        lambda _sid, _mode: ([{"statute_id": "2001/1"}, {"statute_id": "2002/1"}], None, None),
    )
    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    monkeypatch.setattr("lawvm.finland.process_pipeline.process_muutoslaki", fake_process_muutoslaki)

    diagnose_phase.main(
        Namespace(
            statute_id="1991/1",
            source="2001/1",
            target="",
            detector="duplicate_label",
            mode="legal_pit",
            first_bad_amendment="",
            certificate=False,
            json=True,
        )
    )

    captured = capsys.readouterr()
    merged = captured.out + captured.err

    assert "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED" not in merged
    assert "REPLACE 10 luku otsikko → FAILED" not in merged
    assert "INSERT 10 luku 16 § 2 mom → FAILED" not in merged
    payload = json.loads(captured.out)
    assert payload["statute_id"] == "1991/1"
    assert payload["source_id"] == "2001/1"
    assert "phases" in payload
    assert payload["timeline_explanation"]["capture_status"] == "available"
    assert payload["timeline_explanation"]["diagnostic_status"] == "complete"
    assert payload["timeline_explanation"]["plan"]["operations"] == []


def test_build_diagnose_phase_bundle_emits_captured_timeline_plan(monkeypatch) -> None:
    """The available-plan branch is live through the production bundle builder."""
    clean_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
    )
    clean_state = SimpleNamespace(ir=clean_ir)
    address = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="op-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2001/1"),
        group_id="g-1",
    )
    event = TemporalEvent(
        event_id="event-1",
        kind="commence",
        scope=TemporalScope(
            target_statute="1991/1",
            exact_addresses=(address,),
        ),
        effective="2001-01-01",
        group_id="g-1",
    )

    class FakeCorpus:
        def read_source(self, _sid: str) -> bytes:
            return b"<root/>"

    def fake_replay_xml(*, request, sinks=None):
        if sinks is not None:
            assert sinks.lo_ops_out is not None
            assert sinks.temporal_events_out is not None
            sinks.lo_ops_out.append(operation)
            sinks.temporal_events_out.append(event)
        return SimpleNamespace(replay_fold_state=clean_state, state=clean_state)

    def fake_process_muutoslaki(request):
        return SimpleNamespace(output=request.state)

    monkeypatch.setattr("lawvm.finland.corpus.get_corpus", lambda: FakeCorpus())
    monkeypatch.setattr(
        "lawvm.finland.statute.StatuteContext.from_xml",
        lambda _xml, _postprocessor: SimpleNamespace(base_ir=clean_ir),
    )
    monkeypatch.setattr(
        "lawvm.finland.amendment_selection.resolve_applicable_amendment_records",
        lambda _sid, _mode: ([{"statute_id": "2001/1"}, {"statute_id": "2002/1"}], None, None),
    )
    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    monkeypatch.setattr("lawvm.finland.process_pipeline.process_muutoslaki", fake_process_muutoslaki)

    bundle = diagnose_phase.build_diagnose_phase_bundle(
        statute_id="1991/1",
        source_id="2001/1",
        mode="legal_pit",
    )

    explanation = bundle["timeline_explanation"]
    assert explanation["capture_status"] == "available"
    assert explanation["diagnostic_status"] == "complete"
    assert explanation["plan"]["operations"][0]["reference"]["operation_id"] == "op-1"
    assert explanation["plan"]["replay_authorized"] is False
    assert explanation["planner_profile_id"] == "core.timeline.diagnostic.default.v1"
    assert explanation["materialization_profile_id"] == "core.pit.diagnostic.far_future.governing.v1"
    assert explanation["label_policy_capture"] == "not_captured"
    assert explanation["production_equivalence"] == "not_claimed"


@pytest.mark.skipif(
    not os.environ.get("LAWVM_CANONICAL_DATA_ROOT"),
    reason="canonical Finlex archive is required for the real TM-1B diagnostic witness",
)
def test_real_diagnose_phase_qualifies_timeline_plan_observation() -> None:
    """Drive the opt-in plan through a real FI replay/product capture."""
    bundle = diagnose_phase.build_diagnose_phase_bundle(
        statute_id="1995/398",
        source_id="2013/982",
        mode="legal_pit",
    )

    explanation = bundle["timeline_explanation"]
    plan = explanation["plan"]
    assert explanation["capture_status"] == "available"
    assert explanation["production_equivalence"] == "not_claimed"
    assert plan is not None
    assert plan["observation_root"].startswith("sha256:")
    assert plan["operations"]
    assert plan["events"]
    assert plan["migrations"]
    assert plan["issue_count"] == len(plan["issues"])
    assert explanation["replay_authorized"] is False

    repeat = diagnose_phase.build_diagnose_phase_bundle(
        statute_id="1995/398",
        source_id="2013/982",
        mode="legal_pit",
    )
    assert (
        repeat["timeline_explanation"]["plan"]["observation_root"]
        == plan["observation_root"]
    )


def test_diagnose_phase_flattened_sublist_detector_uses_typed_lint_bridge() -> None:
    tree = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=tuple(
                    IRNode(kind=IRNodeKind.PARAGRAPH, label=label, text=label)
                    for label in ("a", "b", "1", "2", "a", "b")
                ),
            ),
        ),
    )

    result = diagnose_phase._run_tree_detector(tree, "flattened_sublist_family")

    assert result == ["body/section:1: flattened paragraph family interleaved (alpha) [a, b, 1, 2, a, b]"]


def test_diagnose_phase_tree_detector_uses_typed_invariant_target_paths() -> None:
    tree = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SECTION,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                ),
            ),
        ),
    )

    result = diagnose_phase._run_tree_detector(tree, "duplicate_label", target_path="section:2")

    assert result == ["body/section:2: duplicate subsection:1 (2 times)"]


def test_timeline_diagnose_consumer_uses_incumbent_owner_and_is_non_authorizing() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/diagnose-plan",
        title="Diagnose plan",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="op-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/1"),
        group_id="g-1",
    )
    event = TemporalEvent(
        event_id="event-1",
        kind="commence",
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(address,)),
        effective="2024-01-01",
        group_id="g-1",
    )

    explanation = diagnose_phase._timeline_diagnostic_explanation(
        base=base,
        legal_operations=[operation],
        temporal_events=[event],
        migration_events=[],
    )

    assert explanation.capture_status == "available"
    assert explanation.input_account_complete is True
    assert explanation.plan is not None
    assert explanation.plan.replay_authorized is False
    assert explanation.diagnostic_status == "complete"
    assert explanation.materialization_status == "materialized"
