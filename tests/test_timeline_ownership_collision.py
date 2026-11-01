"""Indexed snapshot ownership is selected without a fresh classification."""

from typing import Any, cast

import pytest

import lawvm.core.timeline_results  # noqa: F401  # results-first load; occurrence import is cyclic otherwise

from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_occurrence import (
    TimelineSnapshotOwnership,
    TimelineVersionIndexDisposition,
    classify_timeline_snapshot_ownership,
    selected_timeline_snapshot_ownership,
)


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
    """Indexed COMPLETE plus a timeline SPARSE classification stays unresolved."""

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

    assert owned[address] is TimelineSnapshotOwnership.UNRESOLVED
    assert owned[address] is not TimelineSnapshotOwnership.SPARSE_OVERLAY
    assert owned[address] is not TimelineSnapshotOwnership.COMPLETE_SUBTREE
