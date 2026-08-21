"""Production-path coverage for sparse timeline overlay ambiguity."""

from typing import Any, cast

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_occurrence import TimelineSnapshotOwnership
from lawvm.core.timeline_materialization import materialize_body
from lawvm.core.timeline_results import TimelineIssue

def _record_issue(sink: list[TimelineIssue] | None, **kwargs: object) -> None:
    if sink is None:
        return
    kwargs.pop("emit_warnings", None)
    sink.append(TimelineIssue(**cast(Any, kwargs)))


def _base_statute() -> IRStatute:
    return IRStatute(
        statute_id="test/sparse-overlay-ambiguity",
        title="Sparse overlay ambiguity",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="base one"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="base two"),
                    ),
                ),
            ),
        ),
    )


def test_duplicate_sparse_child_is_rejected_and_base_is_preserved() -> None:
    section = LegalAddress(path=(("section", "1"),))
    sparse = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="candidate one"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="candidate two"),
        ),
    )
    issues: list[TimelineIssue] = []

    body = materialize_body(
        {section: sparse},
        {},
        _base_statute(),
        issue_sink=cast(Any, issues),
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership={section: TimelineSnapshotOwnership.SPARSE_OVERLAY},
    )

    materialized = body.children[0]
    assert [(child.label, child.text) for child in materialized.children] == [
        ("1", "base one"),
        ("2", "base two"),
    ]
    ambiguity = [
        issue
        for issue in issues
        if issue.kind == "duplicate_sparse_overlay_child_ambiguous"
    ]
    assert len(ambiguity) == 1
    assert ambiguity[0].address == LegalAddress(
        path=(("section", "1"), ("subsection", "1"))
    )
    assert "candidate one" in ambiguity[0].message
    assert "candidate two" in ambiguity[0].message


def test_unique_sparse_child_still_overrides_and_preserves_omitted_tail() -> None:
    section = LegalAddress(path=(("section", "1"),))
    sparse = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="new one"),),
    )
    issues: list[TimelineIssue] = []

    body = materialize_body(
        {section: sparse},
        {},
        _base_statute(),
        issue_sink=cast(Any, issues),
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership={section: TimelineSnapshotOwnership.SPARSE_OVERLAY},
    )

    materialized = body.children[0]
    assert [(child.label, child.text) for child in materialized.children] == [
        ("1", "new one"),
        ("2", "base two"),
    ]
    assert not any(
        issue.kind == "duplicate_sparse_overlay_child_ambiguous" for issue in issues
    )


def test_duplicate_sparse_unlabeled_child_is_rejected_and_base_is_preserved() -> None:
    base = IRStatute(
        statute_id="test/sparse-overlay-unlabeled-ambiguity",
        title="Sparse unlabeled overlay ambiguity",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.INTRO, text="base intro"),
                    ),
                ),
            ),
        ),
    )
    section = LegalAddress(path=(("section", "1"),))
    sparse = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="candidate intro one"),
            IRNode(kind=IRNodeKind.INTRO, text="candidate intro two"),
        ),
    )
    issues: list[TimelineIssue] = []

    body = materialize_body(
        {section: sparse},
        {},
        base,
        issue_sink=cast(Any, issues),
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership={section: TimelineSnapshotOwnership.SPARSE_OVERLAY},
    )

    materialized = body.children[0]
    assert [(child.label, child.text) for child in materialized.children] == [
        (None, "base intro"),
    ]
    ambiguity = [
        issue
        for issue in issues
        if issue.kind == "duplicate_sparse_overlay_unlabeled_child_ambiguous"
    ]
    assert len(ambiguity) == 1
    assert ambiguity[0].address == LegalAddress(
        path=(("section", "1"), ("intro", ""))
    )
    assert "candidate intro one" in ambiguity[0].message
    assert "candidate intro two" in ambiguity[0].message


def test_unique_sparse_unlabeled_child_still_overrides() -> None:
    base = IRStatute(
        statute_id="test/sparse-overlay-unlabeled-unique",
        title="Sparse unlabeled overlay unique",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.INTRO, text="base intro"),),
                ),
            ),
        ),
    )
    section = LegalAddress(path=(("section", "1"),))
    sparse = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.INTRO, text="new intro"),),
    )
    issues: list[TimelineIssue] = []

    body = materialize_body(
        {section: sparse},
        {},
        base,
        issue_sink=cast(Any, issues),
        emit_warnings=False,
        record_issue=_record_issue,
        snapshot_ownership={section: TimelineSnapshotOwnership.SPARSE_OVERLAY},
    )

    assert [(child.label, child.text) for child in body.children[0].children] == [
        (None, "new intro"),
    ]
    assert not any(
        issue.kind == "duplicate_sparse_overlay_unlabeled_child_ambiguous"
        for issue in issues
    )
