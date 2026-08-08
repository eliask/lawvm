"""Production-wire tests for UK migration evidence (AGENTS.md §2.8).

The UK frontend already had a typed ``MutationEvent`` → ``MigrationEvent``
projection, but the normal replay seams did not expose it to core timeline
consumers.  These tests drive the real direct, conserved, and pipeline replay
entry points so the projection cannot regress to an observation-only helper.
"""

from __future__ import annotations

from pathlib import Path

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.statute_tree_paths import root_statute_tree_path
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.replay_conserved import replay_uk_ops_conserved
from lawvm.uk_legislation.replay_executor import replay_uk_ops
from lawvm.uk_legislation.timeline_invariants_probe import (
    probe_uk_timeline_invariants,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline


def _base_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="12",
                    text="Original section twelve text.",
                ),
            ),
        ),
        supplements=(),
    )


def _descendant_renumber() -> LegalOperation:
    return LegalOperation(
        op_id="uk-migration-wire",
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "12"),)),
        destination=LegalAddress(
            path=(("section", "12"), ("subsection", "1"))
        ),
        source=OperationSource(
            statute_id="ukpga/2026/99",
            title="Amending Act",
            effective="2026-01-01",
        ),
        sequence=1,
    )


def _sentinel_event() -> MigrationEvent:
    return MigrationEvent(
        event_id="uk:mig:sentinel",
        kind="renumber",
        from_address=LegalAddress(path=(("section", "1"),)),
        to_address=LegalAddress(path=(("section", "2"),)),
    )


def test_direct_replay_projects_new_migration_events_without_rederiving_sink_history() -> None:
    """The direct production fold appends only events from this invocation."""

    migration_events = [_sentinel_event()]
    replay_uk_ops(
        _base_statute(),
        [_descendant_renumber()],
        allow_oracle_alignment=False,
        migration_events_out=migration_events,
    )

    assert migration_events[0].event_id == "uk:mig:sentinel"
    assert len(migration_events) == 2
    assert migration_events[1].kind == "move"
    assert migration_events[1].from_address.path == root_statute_tree_path(
        (("section", "12"),), root="body"
    )
    assert migration_events[1].to_address.path == root_statute_tree_path(
        (("section", "12"), ("subsection", "1")), root="body"
    )


def test_conserved_replay_returns_migration_evidence_and_conserves_op() -> None:
    """The §1.8 wrapper exposes the same projection and accepts the landed op."""

    migration_events: list[MigrationEvent] = []
    result = replay_uk_ops_conserved(
        _base_statute(),
        [_descendant_renumber()],
        allow_oracle_alignment=False,
        migration_events_out=migration_events,
    )

    assert result.filter_result.accepted_items == (_descendant_renumber(),)
    assert result.filter_result.rejected_items == ()
    assert result.migration_events == tuple(migration_events)
    assert len(result.migration_events) == 1
    assert result.migration_events[0].witness is not None


def test_pipeline_apply_ops_captures_migration_without_guard_environment() -> None:
    """The higher-level UK pipeline must not require an opt-in probe flag."""

    migration_events: list[MigrationEvent] = []
    UKReplayPipeline(Path(".")).apply_ops(
        _base_statute(),
        [_descendant_renumber()],
        allow_oracle_alignment=False,
        migration_events_out=migration_events,
    )

    assert len(migration_events) == 1
    assert migration_events[0].source_statute == "ukpga/2026/99"


def test_timeline_probe_forwards_migration_events_to_core(monkeypatch) -> None:
    """The timeline seam receives the typed lineage carrier, not raw events."""

    import lawvm.uk_legislation.timeline_invariants_probe as probe_module

    monkeypatch.setenv("LAWVM_UK_TIMELINE_INVARIANTS_PROBE", "1")
    captured: dict[str, object] = {}
    sentinel = _sentinel_event()

    def _compile(*args, **kwargs):
        captured.update(kwargs)
        return {}

    monkeypatch.setattr(probe_module, "compile_timelines", _compile)
    monkeypatch.setattr(
        probe_module,
        "check_all_timeline_invariants_typed",
        lambda *args, **kwargs: [],
    )
    probe_uk_timeline_invariants(
        _base_statute(),
        (_descendant_renumber(),),
        pit_date="2026-01-01",
        migration_events=(sentinel,),
    )

    assert captured["migration_events"] == (sentinel,)
