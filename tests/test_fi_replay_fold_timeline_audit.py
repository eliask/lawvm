import pytest

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ProvisionTimeline,
    ProvisionVersion,
)
from lawvm.core.timeline import compile_timelines_ex
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import (
    TemporalEvent,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.finland import replay_fold_timeline_audit as backfill
from lawvm.finland.fi_timeline_pit_inclusion import (
    _pilot_relevant_fold_timeline_authority_residuals,
)

def test_pinned_fold_residual_scope_is_fail_closed_and_target_specific() -> None:
    target = LegalAddress(path=(("section", "2"),))
    disjoint = backfill.FoldTimelineAuthorityResidual(
        address="section:6",
        source_statute="",
        effective="",
        reason_code="stale_parent_timeline_hides_active_descendants",
    )
    related_wrapper = backfill.FoldTimelineAuthorityResidual(
        address="hcontainer:/section:2",
        source_statute="",
        effective="",
        reason_code="fold_section_lacks_timeline_authority",
    )
    malformed = backfill.FoldTimelineAuthorityResidual(
        address="section/2",
        source_statute="",
        effective="",
        reason_code="unknown",
    )

    relevant = _pilot_relevant_fold_timeline_authority_residuals(
        (disjoint, related_wrapper, malformed),
        target=target,
    )

    assert relevant == (related_wrapper, malformed)


def test_fold_backfill_reuses_preview_for_same_active_migration_set(monkeypatch) -> None:
    raw_timelines = {}
    cache: dict[object, object] = {}
    calls = 0

    def fake_preview(**kwargs):
        nonlocal calls
        calls += 1
        return backfill.FoldTimelineAuthorityAudit(
            residuals=(),
            raw_timelines=raw_timelines,
            rekeyed_timelines={},
        )

    monkeypatch.setattr(backfill, "_preview_rekeyed_timelines", fake_preview)

    replay_fold_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="fold text"),),
            ),
        ),
    )
    migration_events = (
        MigrationEvent(
            event_id="mig:fixture:section:9->section:10",
            kind="renumber",
            from_address=LegalAddress(path=(("section", "9"),)),
            to_address=LegalAddress(path=(("section", "10"),)),
            effective="2000-01-01",
            source_statute="2000/1",
        ),
    )

    for as_of in ("2001-01-01", "2002-01-01"):
        result = backfill.audit_fold_timeline_authority(
            lo_ops=[],
            replay_fold_ir=replay_fold_ir,
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_statute_id="1999/1",
            migration_events=migration_events,
            as_of=as_of,
            preview_raw_timelines=raw_timelines,
            preview_rekeyed_timelines_cache=cache,
        )
        assert len(result.residuals) == 1

    assert calls == 1


def test_fold_audit_reports_stale_migrated_timeline_without_mutating_it(
    monkeypatch,
) -> None:
    raw_timelines = {}
    stale_address = LegalAddress(
        path=(("chapter", "2a"), ("section", "14")),
    )

    def section(text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label="14", text=text)

    def fake_preview(**kwargs):
        return backfill.FoldTimelineAuthorityAudit(
            residuals=(),
            raw_timelines=raw_timelines,
            rekeyed_timelines={
                stale_address: ProvisionTimeline(
                    address=stale_address,
                    versions=[
                        ProvisionVersion(
                            effective="2016-09-01",
                            content=section("stale base text"),
                        ),
                    ],
                )
            },
        )

    monkeypatch.setattr(backfill, "_preview_rekeyed_timelines", fake_preview)

    replay_fold_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2a",
                children=(section("replayed migrated text"),),
            ),
        ),
    )
    migration_events = (
        MigrationEvent(
            event_id="mig:2017/52:chapter:2/section:14->chapter:2a/section:14",
            kind="move",
            from_address=LegalAddress(path=(("chapter", "2"), ("section", "14"))),
            to_address=stale_address,
            effective="2017-11-01",
            source_statute="2017/52",
        ),
    )

    result = backfill.audit_fold_timeline_authority(
        lo_ops=[],
        replay_fold_ir=replay_fold_ir,
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_statute_id="2016/769",
        migration_events=migration_events,
        as_of="2018-01-01",
        preview_raw_timelines=raw_timelines,
    )

    assert [record.address for record in result.residuals] == [
        "chapter:2a/section:14"
    ]
    assert result.residuals[0].source_statute == "2017/52"
    assert result.residuals[0].effective == "2017-11-01"
    assert (
        result.residuals[0].reason_code
        == "stale_migration_timeline_disagrees_with_fold"
    )
    assert result.rekeyed_timelines[stale_address].versions[0].content == section(
        "stale base text"
    )


def test_fold_audit_reports_child_overlay_when_parent_also_has_stale_siblings(
    monkeypatch,
) -> None:
    """Child authority remains a residual even when parent text is also stale."""

    def subparagraph(label: str, text: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label=label,
            children=(IRNode(kind=IRNodeKind.CONTENT, text=text),),
        )

    def section(text: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="2",
                            children=(
                                subparagraph("a", text),
                                subparagraph("b", "stable"),
                            ),
                        ),
                    ),
                ),
            ),
        )

    stale_parent = section("old child text")
    fold_parent = section("new child text")
    child_address = LegalAddress(
        path=(
            ("section", "1"),
            ("subsection", "1"),
            ("paragraph", "2"),
            ("subparagraph", "a"),
        )
    )

    def fake_preview(**kwargs):
        return backfill.FoldTimelineAuthorityAudit(
            residuals=(),
            raw_timelines={},
            rekeyed_timelines={
                LegalAddress(path=(("section", "1"),)): ProvisionTimeline(
                    address=LegalAddress(path=(("section", "1"),)),
                    versions=(
                        ProvisionVersion(effective="2000-01-01", content=stale_parent),
                    ),
                ),
                child_address: ProvisionTimeline(
                    address=child_address,
                    versions=(
                        ProvisionVersion(
                            effective="2001-01-01",
                            content=subparagraph("a", "new child text"),
                        ),
                    ),
                ),
            },
        )

    monkeypatch.setattr(backfill, "_preview_rekeyed_timelines", fake_preview)
    result = backfill.audit_fold_timeline_authority(
        lo_ops=[
            LegalOperation(
                op_id="projection-a",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=child_address,
                witness_rule_id=(
                    "fi.timeline.exact_subparagraph_recovery_projection.v1"
                ),
            )
        ],
        replay_fold_ir=IRNode(kind=IRNodeKind.BODY, children=(fold_parent,)),
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_statute_id="fixture/1",
        migration_events=(),
        as_of="2002-01-01",
        preview_raw_timelines={},
    )

    assert [record.address for record in result.residuals] == ["section:1"]
    assert result.residuals[0].reason_code == (
        "stale_parent_timeline_hides_active_descendants"
    )


def test_fold_audit_quarantines_same_group_ambiguous_exact_selector() -> None:
    addresses = (
        LegalAddress(path=(("section", "1"),)),
        LegalAddress(path=(("section", "2"),)),
    )
    ops = [
        LegalOperation(
            op_id="duplicated-op",
            sequence=sequence,
            action=StructuralAction.INSERT,
            target=address,
            group_id="shared-production-group",
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label=address.path[-1][1],
                text=f"payload {sequence}",
            ),
            source=OperationSource(statute_id="2018/414"),
        )
        for sequence, address in enumerate(addresses, start=1)
    ]
    event = TemporalEvent(
        event_id="2018/826:ambiguous-effect",
        kind="commence",
        scope=TemporalScope(
            target_statute="test/selector-audit",
            exact_addresses=addresses,
        ),
        effective="2018-11-01",
        group_id="shared-production-group",
        source=OperationSource(statute_id="2018/414"),
        target_operation=TemporalOperationSelector(
            source_statute="2018/414",
            operation_id="duplicated-op",
            supersedes_group_id="shared-production-group",
        ),
    )

    compiled = compile_timelines_ex(
        IRStatute(
            statute_id="test/selector-audit",
            title="Selector audit",
            body=IRNode(kind=IRNodeKind.BODY),
        ),
        ops,
        temporal_events=(event,),
    )
    result = backfill.audit_fold_timeline_authority(
        lo_ops=ops,
        replay_fold_ir=IRNode(kind=IRNodeKind.BODY),
        base_ir=IRNode(kind=IRNodeKind.BODY),
        base_statute_id="test/selector-audit",
        migration_events=(),
        as_of="2020-01-01",
        temporal_events=(event,),
        preview_raw_timelines=compiled.timelines,
        preview_timeline_issues=compiled.issues,
    )

    assert any(
        issue.kind == "temporal_operation_selector_ambiguous"
        for issue in result.timeline_issues
    )
    assert all(address not in result.raw_timelines for address in addresses)


def test_fold_audit_requires_compiled_preview_timelines() -> None:
    """The fold audit consumes a compiled preview; it does not compile."""

    with pytest.raises(ValueError, match="requires compiled preview timelines"):
        backfill.audit_fold_timeline_authority(
            lo_ops=[],
            replay_fold_ir=IRNode(kind=IRNodeKind.BODY),
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_statute_id="test/preview-required",
            migration_events=(),
            as_of="2020-01-01",
        )
