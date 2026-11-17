"""Fail-loud witnesses for reconcile-sweep replay and section seams."""
from types import MappingProxyType

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.provision_state import ProvisionStateRuntime
from lawvm.tools import reconcile_sweep as sweep


def test_replay_failure_retains_typed_witness(monkeypatch) -> None:
    import lawvm.finland.replay_entrypoint as replay_entrypoint

    monkeypatch.setattr(
        replay_entrypoint,
        "replay_xml",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("replay failed")),
    )

    result = sweep.reconcile_statute("2020/1", 2, as_of="2026-01-01")

    assert result.failures[0].rule_id == "lawvm_reconcile_sweep_replay_failed"
    assert result.failures[0].stage == "replay_statute"
    assert result.replay_error == result.failures[0].detail


def test_section_failure_retains_typed_witness(monkeypatch) -> None:
    statute = IRStatute(
        statute_id="2020/1",
        title="",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    runtime = ProvisionStateRuntime(
        statute_id="2020/1",
        title="",
        timelines=MappingProxyType({}),
        migration_events=(),
        absence_admission_context=None,
        base=statute,
        timeline_breaks=(),
        temporal_schedule_deltas=(),
        findings=(),
        source_xml_provider=lambda _locator: None,
    )
    seen_runtimes = []

    def _fail_reconcile(**kwargs):
        seen_runtimes.append(kwargs["runtime"])
        raise RuntimeError("section failed")

    monkeypatch.setattr(
        sweep,
        "reconcile_provision",
        _fail_reconcile,
    )
    result = sweep.StatuteSweepResult("2020/1", 2, "2026-01-01")

    sweep._reconcile_sections(
        result,
        "2020/1",
        ["section:1"],
        "2026-01-01",
        "in_force",
        runtime,
    )

    assert seen_runtimes == [runtime]
    assert result.failures[0].rule_id == "lawvm_reconcile_sweep_section_failed"
    assert result.failures[0].locator == "section:1"
    assert result.diverging[0]["failure"]["rule_id"] == "lawvm_reconcile_sweep_section_failed"


def test_failure_witness_fields_are_bounded() -> None:
    failure = sweep.ReconcileSweepFailure("s" * 500, "t" * 200, "d" * 600, "l" * 300, "r" * 200)

    assert len(failure.statute_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert len(failure.locator) == 200
    assert len(failure.rule_id) == 120
