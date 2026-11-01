"""Indexed snapshot ownership is selected without a fresh classification."""

from typing import Any, cast

import pytest

import lawvm.core.timeline_results  # noqa: F401  # results-first load; occurrence import is cyclic otherwise

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
)
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline import materialize_pit_ex
from lawvm.core.timeline_materialization import materialize_body
from lawvm.core.timeline_occurrence import (
    TimelineBindingSeedInput,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineSnapshotOwnership,
    TimelineVersionIndexAccount,
    TimelineVersionIndexDisposition,
    assemble_timeline_version_execution_account,
    assemble_timeline_version_index,
    bind_timeline_binding_work_account,
    classify_timeline_snapshot_ownership,
    consume_timeline_binding_seed_input,
    execute_timeline_bound_version_seed,
    seed_timeline_target_binding_account,
    selected_timeline_snapshot_ownership,
)
from lawvm.core.timeline_plan import (
    TimelineCompilationPlan,
    TimelinePlanOperation,
    TimelinePlanOperationRef,
)
from lawvm.core.timeline_results import TimelineIssue


class _IndexItem:
    def __init__(
        self,
        address: LegalAddress,
        version: ProvisionVersion,
        ownership: TimelineSnapshotOwnership,
    ) -> None:
        self.disposition = TimelineVersionIndexDisposition.INDEXED
        self.address = address
        self.version = version
        self.snapshot_ownership = ownership


class _IndexAccount:
    def __init__(self, items: tuple[_IndexItem, ...]) -> None:
        self.operation_items = items
        self.event_items = ()


def _version(ownership: str) -> ProvisionVersion:
    return ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="snapshot"),
        operation_sequence=1,
        content_hash="same-text",
        snapshot_ownership=ownership,
    )


def test_indexed_hit_does_not_call_the_classifier(monkeypatch: pytest.MonkeyPatch) -> None:
    """A retained index fact is the selection even if classification cannot run."""

    def _raise(_version: ProvisionVersion) -> TimelineSnapshotOwnership:
        raise AssertionError("classifier must not run for a retained index hit")

    monkeypatch.setattr(
        "lawvm.core.timeline_occurrence.classify_timeline_snapshot_ownership",
        _raise,
    )
    complete_address = LegalAddress(path=(("section", "1"),))
    sparse_address = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 2),),
    )
    complete = _version("complete_subtree")
    sparse = _version("sparse_overlay")
    account = _IndexAccount(
        (
            _IndexItem(
                complete_address,
                complete,
                TimelineSnapshotOwnership.COMPLETE_SUBTREE,
            ),
            _IndexItem(
                sparse_address,
                sparse,
                TimelineSnapshotOwnership.SPARSE_OVERLAY,
            ),
        )
    )
    owned = selected_timeline_snapshot_ownership(
        {complete_address: complete, sparse_address: sparse},
        version_index_account=cast(Any, account),
        _index_account_type=cast(Any, _IndexAccount),
    )

    assert owned[complete_address] is TimelineSnapshotOwnership.COMPLETE_SUBTREE
    assert owned[sparse_address] is TimelineSnapshotOwnership.SPARSE_OVERLAY


def test_ownership_collision_does_not_become_the_fresh_class() -> None:
    """A retained index fact stays put when the timeline would classify differently."""

    address = LegalAddress(path=(("section", "1"),))
    sparse = _version("sparse_overlay")
    assert (
        classify_timeline_snapshot_ownership(sparse)
        is TimelineSnapshotOwnership.SPARSE_OVERLAY
    )
    owned = selected_timeline_snapshot_ownership(
        {address: sparse},
        version_index_account=cast(
            Any,
            _IndexAccount(
                (
                    _IndexItem(
                        address,
                        sparse,
                        TimelineSnapshotOwnership.COMPLETE_SUBTREE,
                    ),
                )
            ),
        ),
        timelines={
            address: ProvisionTimeline(address=address, versions=(sparse,)),
        },
        _index_account_type=cast(Any, _IndexAccount),
    )

    assert owned[address] is TimelineSnapshotOwnership.COMPLETE_SUBTREE
    assert owned[address] is not TimelineSnapshotOwnership.SPARSE_OVERLAY
    assert owned[address] is not TimelineSnapshotOwnership.UNRESOLVED


def test_two_retained_facts_stay_unresolved_and_are_not_reclassified() -> None:
    """Two retained facts that disagree stay unresolved, not the fresh class."""

    address = LegalAddress(path=(("section", "1"),))
    sparse = _version("sparse_overlay")
    owned = selected_timeline_snapshot_ownership(
        {address: sparse},
        version_index_account=cast(
            Any,
            _IndexAccount(
                (
                    _IndexItem(
                        address,
                        sparse,
                        TimelineSnapshotOwnership.COMPLETE_SUBTREE,
                    ),
                    _IndexItem(
                        address,
                        sparse,
                        TimelineSnapshotOwnership.NODE_ONLY,
                    ),
                )
            ),
        ),
        timelines={
            address: ProvisionTimeline(address=address, versions=(sparse,)),
        },
        _index_account_type=cast(Any, _IndexAccount),
    )

    assert owned[address] is TimelineSnapshotOwnership.UNRESOLVED
    assert owned[address] is not TimelineSnapshotOwnership.SPARSE_OVERLAY
    assert owned[address] is not TimelineSnapshotOwnership.NODE_ONLY


_ROOT = "sha256:" + ("ab" * 32)


def _record_issue(sink: list[TimelineIssue] | None, **kwargs: object) -> None:
    if sink is None:
        return
    kwargs.pop("emit_warnings", None)
    sink.append(TimelineIssue(**cast(Any, kwargs)))


def _walk_text(node: IRNode) -> list[str]:
    found: list[str] = []
    if node.text:
        found.append(node.text)
    for child in node.children:
        found.extend(_walk_text(child))
    return found


def _production_index(
    ownerships: tuple[str, ...],
    *,
    address: LegalAddress | None = None,
    payload: IRNode | None = None,
) -> tuple[LegalAddress, tuple[ProvisionVersion, ...], TimelineVersionIndexAccount]:
    """Build a real index through the production assembler, not a duck-typed fake.

    A full ``compile_timelines`` is not required. The writes share one version
    key. One ownership is a retained fact; two different ownerships collide.
    """

    if address is None:
        address = LegalAddress(path=(("section", "1"),))
    if payload is None:
        payload = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="payload child"),),
        )
    source = OperationSource(statute_id="2024/own", effective="2024-01-01")
    refs = tuple(
        TimelinePlanOperationRef(
            source_statute="2024/own",
            operation_id=f"own-{index}",
            sequence=1,
            target=address,
            occurrence_index=index,
        )
        for index in range(len(ownerships))
    )
    plan = TimelineCompilationPlan(
        input_account_root=_ROOT,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=tuple(
            TimelinePlanOperation(
                reference=ref,
                action="replace",
                effective="2024-01-01",
                disposition="planned",
            )
            for ref in refs
        ),
        events=(),
        migrations=(),
        selected_operation_order=refs,
        standalone_event_ids=(),
        dependencies=(),
    )
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=plan,
        input_account_root=_ROOT,
        accepted_operation_refs=tuple(
            TimelineInputOccurrenceRef(
                input_account_root=_ROOT,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=index,
            )
            for index in range(len(ownerships))
        ),
        withheld_operation_refs=(),
        excluded_operation_refs=(),
        executable_event_refs=(),
        excluded_event_refs=(),
    )
    work = consume_timeline_binding_seed_input(seed_input)
    bound = bind_timeline_binding_work_account(
        work,
        owned_addresses=cast(Any, {address: object()}),
    )
    seed_version = ProvisionVersion(
        effective="2000-01-01",
        enacted="2000-01-01",
        content=None,
    )
    seeded = seed_timeline_target_binding_account(
        bound,
        versions_by_address={address: (seed_version,)},
    )
    executions = []
    versions: list[ProvisionVersion] = []
    for index, ownership in enumerate(ownerships):
        operation = LegalOperation(
            op_id=f"own-{index}",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=address,
            payload=payload,
            source=source,
            snapshot_ownership=ownership,
        )
        executed = execute_timeline_bound_version_seed(
            seeded.operation_seeds[index],
            operation,
            write_address=address,
            effective="2024-01-01",
            enacted="2024-01-01",
            temporal_expires="",
            temporal_applicability=(),
            operation_applicability=(),
            replay_origin=None,
        )
        executions.append(executed)
        versions.append(executed.deltas[0].version)
    assembled = assemble_timeline_version_execution_account(
        seeded,
        operation_executions=tuple(executions),
    )
    indexed = assemble_timeline_version_index(
        assembled,
        versions_by_address={address: tuple(versions)},
    )
    assert type(indexed) is TimelineVersionIndexAccount
    return address, tuple(versions), indexed


def test_real_index_is_not_reclassified_when_the_timeline_disagrees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retained COMPLETE stays selected when the timeline copy would be SPARSE."""

    from dataclasses import replace

    address, versions, indexed = _production_index(("complete_subtree",))
    complete = versions[0]
    sparse_copy = replace(complete, snapshot_ownership="sparse_overlay")
    assert (
        classify_timeline_snapshot_ownership(sparse_copy)
        is TimelineSnapshotOwnership.SPARSE_OVERLAY
    )
    calls: list[ProvisionVersion] = []
    real_classify = classify_timeline_snapshot_ownership

    def _spy(version: ProvisionVersion) -> TimelineSnapshotOwnership:
        calls.append(version)
        return real_classify(version)

    monkeypatch.setattr(
        "lawvm.core.timeline_occurrence.classify_timeline_snapshot_ownership",
        _spy,
    )
    timelines = {
        address: ProvisionTimeline(address=address, versions=(sparse_copy,)),
    }
    owned = selected_timeline_snapshot_ownership(
        {address: sparse_copy},
        version_index_account=indexed,
        timelines=timelines,
    )

    assert owned[address] is TimelineSnapshotOwnership.COMPLETE_SUBTREE
    assert sparse_copy not in calls
    assert complete not in calls

    base = IRStatute(
        statute_id="test/retained-ownership",
        title="Retained ownership",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="base tail"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="base other"),
                    ),
                ),
            ),
        ),
    )
    result = materialize_pit_ex(
        timelines,
        "2024-06-01",
        base=base,
        version_index_account=indexed,
    )
    texts = _walk_text(result.statute.body)
    assert "payload child" in texts
    assert "base other" not in texts
    assert result.materialization_status == "materialized"
    assert not any(
        issue.kind == "unresolved_snapshot_ownership" for issue in result.issues
    )


def test_real_index_collision_is_withheld_before_assembly() -> None:
    """Two retained facts stay unresolved at the PIT consumer."""

    address, versions, indexed = _production_index(("complete_subtree", "sparse_overlay"))
    assert indexed.operation_items[0].snapshot_ownership is (
        TimelineSnapshotOwnership.COMPLETE_SUBTREE
    )
    assert indexed.operation_items[1].snapshot_ownership is (
        TimelineSnapshotOwnership.SPARSE_OVERLAY
    )
    section_version = versions[1]
    assert (
        classify_timeline_snapshot_ownership(section_version)
        is TimelineSnapshotOwnership.SPARSE_OVERLAY
    )
    sibling = LegalAddress(path=(("section", "2"),))
    sibling_version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="2", text="kept sibling"),
        snapshot_ownership="complete_subtree",
    )
    graft = LegalAddress(path=(("section", "1"), ("subsection", "9")))
    graft_version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SUBSECTION, label="9", text="unmatched graft"),
        operation_sequence=4,
        snapshot_ownership="node_only",
    )
    timelines = {
        address: ProvisionTimeline(address=address, versions=(section_version,)),
        sibling: ProvisionTimeline(address=sibling, versions=(sibling_version,)),
        graft: ProvisionTimeline(address=graft, versions=(graft_version,)),
    }
    owned = selected_timeline_snapshot_ownership(
        {
            address: section_version,
            sibling: sibling_version,
            graft: graft_version,
        },
        version_index_account=indexed,
        timelines=timelines,
    )
    assert owned[address] is TimelineSnapshotOwnership.UNRESOLVED
    assert owned[address] is not TimelineSnapshotOwnership.SPARSE_OVERLAY
    assert owned[sibling] is TimelineSnapshotOwnership.COMPLETE_SUBTREE

    base = IRStatute(
        statute_id="test/unresolved-ownership",
        title="Unresolved ownership",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="base tail"),
                    ),
                ),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="base sibling"),
            ),
        ),
    )
    issues: list[TimelineIssue] = []
    body = materialize_body(
        {
            address: section_version.content,
            sibling: sibling_version.content,
            graft: graft_version.content,
        },
        {
            address: section_version,
            sibling: sibling_version,
            graft: graft_version,
        },
        base,
        issue_sink=issues,
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership=owned,
    )
    body_text = _walk_text(body)
    assert "unmatched graft" not in body_text
    assert "payload child" not in body_text
    assert "kept sibling" in body_text
    assert any(
        issue.kind == "unresolved_snapshot_ownership" and issue.address == address
        for issue in issues
    )
    assert not any(
        issue.kind == "missing_replace_target" and issue.address == graft
        for issue in issues
    )

    result = materialize_pit_ex(
        timelines,
        "2024-06-01",
        base=base,
        version_index_account=indexed,
    )
    pit_text = _walk_text(result.statute.body)
    assert "unmatched graft" not in pit_text
    assert "payload child" not in pit_text
    assert "kept sibling" in pit_text
    assert result.materialization_status == "degraded_timeline_issues"
    assert any(
        issue.kind == "unresolved_snapshot_ownership" and issue.address == address
        for issue in result.issues
    )


def test_node_only_appends_and_sparse_keeps_the_tail() -> None:
    """Honest node-only and sparse positives stay distinct from unresolved."""

    section = LegalAddress(path=(("section", "1"),))
    extra = LegalAddress(path=(("section", "1"), ("subsection", "9")))
    base = IRStatute(
        statute_id="test/ownership-positives",
        title="Ownership positives",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="base tail"),
                    ),
                ),
            ),
        ),
    )
    node_only = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="node text"),),
    )
    extra_node = IRNode(kind=IRNodeKind.SUBSECTION, label="9", text="extra child")
    node_issues: list[TimelineIssue] = []
    node_body = materialize_body(
        {section: node_only, extra: extra_node},
        {
            section: _version("node_only"),
            extra: _version("node_only"),
        },
        base,
        issue_sink=node_issues,
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership={
            section: TimelineSnapshotOwnership.NODE_ONLY,
            extra: TimelineSnapshotOwnership.NODE_ONLY,
        },
    )
    assert "extra child" in _walk_text(node_body)
    assert "node text" in _walk_text(node_body)
    assert node_issues == []

    sparse_node = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.HEADING, text="new heading"),),
    )
    sparse_issues: list[TimelineIssue] = []
    sparse_body = materialize_body(
        {section: sparse_node},
        {section: _version("sparse_overlay")},
        base,
        issue_sink=sparse_issues,
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership={section: TimelineSnapshotOwnership.SPARSE_OVERLAY},
    )
    sparse_text = _walk_text(sparse_body)
    assert "new heading" in sparse_text
    assert "base tail" in sparse_text
    assert sparse_issues == []


def _unresolved_issues(issues: list[TimelineIssue], address: LegalAddress) -> list[TimelineIssue]:
    return [
        issue
        for issue in issues
        if issue.kind == "unresolved_snapshot_ownership" and issue.address == address
    ]


def test_unresolved_child_snapshot_is_absent_from_pit_assembly() -> None:
    """An unresolved child is not installed, including on a sparse parent.

    The selected child text is absent at ``materialize_body`` and
    ``materialize_pit_ex``. The issue is emitted once. A sparse parent keeps
    the base tail because the unresolved child is not an overlay. A schedule
    root with no base supplement is absent. An unresolved ordinal match is
    not appended.
    """

    from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL

    section = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    payload = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="unresolved payload")
    _address, _versions, indexed = _production_index(
        ("complete_subtree", "sparse_overlay"),
        address=child,
        payload=payload,
    )
    child_version = _versions[1]
    parent_version = ProvisionVersion(
        effective="2020-01-01",
        enacted="2020-01-01",
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="embedded"),),
        ),
        snapshot_ownership="node_only",
    )
    timelines = {
        section: ProvisionTimeline(address=section, versions=(parent_version,)),
        child: ProvisionTimeline(address=child, versions=(child_version,)),
    }
    owned = selected_timeline_snapshot_ownership(
        {section: parent_version, child: child_version},
        version_index_account=indexed,
        timelines=timelines,
    )
    assert owned[section] is TimelineSnapshotOwnership.NODE_ONLY
    assert owned[child] is TimelineSnapshotOwnership.UNRESOLVED
    assert owned[child] is not TimelineSnapshotOwnership.COMPLETE_SUBTREE
    assert owned[child] is not TimelineSnapshotOwnership.SPARSE_OVERLAY

    base = IRStatute(
        statute_id="test/unresolved-child",
        title="Unresolved child",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="base tail"),
                    ),
                ),
            ),
        ),
    )
    issues: list[TimelineIssue] = []
    body = materialize_body(
        {section: parent_version.content, child: child_version.content},
        {section: parent_version, child: child_version},
        base,
        issue_sink=issues,
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership=owned,
    )
    assert "unresolved payload" not in _walk_text(body)
    assert "embedded" not in _walk_text(body)
    assert len(_unresolved_issues(issues, child)) == 1

    result = materialize_pit_ex(
        timelines,
        "2024-06-01",
        base=base,
        version_index_account=indexed,
    )
    assert "unresolved payload" not in _walk_text(result.statute.body)
    assert "embedded" not in _walk_text(result.statute.body)
    assert result.materialization_status == "degraded_timeline_issues"
    assert len(_unresolved_issues(list(result.issues), child)) == 1

    sparse_parent = ProvisionVersion(
        effective="2020-01-01",
        enacted="2020-01-01",
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.HEADING, text="new heading"),),
        ),
        snapshot_ownership="sparse_overlay",
    )
    sparse_timelines = {
        section: ProvisionTimeline(address=section, versions=(sparse_parent,)),
        child: ProvisionTimeline(address=child, versions=(child_version,)),
    }
    sparse_result = materialize_pit_ex(
        sparse_timelines,
        "2024-06-01",
        base=base,
        version_index_account=indexed,
    )
    sparse_text = _walk_text(sparse_result.statute.body)
    assert "unresolved payload" not in sparse_text
    assert "base tail" in sparse_text
    assert "new heading" in sparse_text
    assert len(_unresolved_issues(list(sparse_result.issues), child)) == 1

    schedule = LegalAddress(
        path=(("schedule", "1"),),
        root=STATUTE_SUPPLEMENTS_ROOT_LABEL,
    )
    schedule_payload = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        text="schedule payload",
    )
    _schedule_address, schedule_versions, schedule_index = _production_index(
        ("complete_subtree", "sparse_overlay"),
        address=schedule,
        payload=schedule_payload,
    )
    schedule_version = schedule_versions[1]
    schedule_result = materialize_pit_ex(
        {schedule: ProvisionTimeline(address=schedule, versions=(schedule_version,))},
        "2024-06-01",
        base=IRStatute(
            statute_id="test/unresolved-schedule",
            title="Unresolved schedule",
            body=IRNode(kind=IRNodeKind.BODY, children=()),
        ),
        version_index_account=schedule_index,
    )
    assert schedule_result.statute.supplements == ()
    assert "schedule payload" not in _walk_text(schedule_result.statute.body)
    assert len(_unresolved_issues(list(schedule_result.issues), schedule)) == 1

    ordinal = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
        ordinals=((1, 1),),
    )
    ordinal_node = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="ordinal payload")
    ordinal_version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=ordinal_node,
        snapshot_ownership="node_only",
    )
    ordinal_issues: list[TimelineIssue] = []
    ordinal_body = materialize_body(
        {section: parent_version.content, ordinal: ordinal_node},
        {section: parent_version, ordinal: ordinal_version},
        base,
        issue_sink=ordinal_issues,
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership={
            section: TimelineSnapshotOwnership.NODE_ONLY,
            ordinal: TimelineSnapshotOwnership.UNRESOLVED,
        },
    )
    assert "ordinal payload" not in _walk_text(ordinal_body)
    assert len(_unresolved_issues(ordinal_issues, ordinal)) == 1
    assert not any(issue.kind == "missing_replace_target" for issue in ordinal_issues)
