import pytest
from typing import Any, cast
from dataclasses import replace

from lawvm.core.elaboration_context import (
    PayloadElaborationContext,
    ReplayLookups,
    TargetContext,
    _make_subsection_slot,
    snapshot_replay_lookups,
    snapshot_target_context,
)
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import Path

class _StaleSectionPathMaster:
    def __init__(self) -> None:
        self.ir = IRNode(kind=IRNodeKind.BODY, children=())

    def find_section_path(
        self,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None = None,
    ):
        return (("section", target_norm),)

    def find(
        self,
        kind: str,
        label: str,
        scope_kind: str | None = None,
        scope_label: str | None = None,
    ):
        return None


class _CountingProvisionIndex(dict[tuple[str, str], tuple[tuple[tuple[str, str], ...], ...]]):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.items_calls = 0

    def items(self):  # type: ignore[no-untyped-def]
        self.items_calls += 1
        return super().items()


class _IndexedMaster:
    def __init__(self, provision_index: _CountingProvisionIndex) -> None:
        self.provision_index = provision_index
        self.snapshot_rev = 1
        self.ir = IRNode(kind=IRNodeKind.BODY, children=())

    def find_section_path(
        self,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None = None,
    ) -> Path | None:
        del target_norm, target_chapter, target_part
        return None

    def find(
        self,
        kind: str,
        label: str,
        scope_kind: str | None = None,
        scope_label: str | None = None,
    ) -> Path | None:
        del kind, label, scope_kind, scope_label
        return None


def test_snapshot_replay_lookups_consumes_provision_index_once() -> None:
    index = _CountingProvisionIndex(
        {
            ("chapter", "1"): ((("chapter", "1"),),),
            ("part", "A"): ((("part", "A"),),),
            ("section", "2"): (
                (("chapter", "1"), ("section", "2")),
            ),
        }
    )

    lookups = snapshot_replay_lookups(_IndexedMaster(index))

    assert index.items_calls == 1
    assert lookups.unique_section_paths[("2", "1")] == (
        ("chapter", "1"),
        ("section", "2"),
    )
    assert lookups.chapter_members["1"] == frozenset({"2"})


def test_snapshot_target_context_treats_unresolved_path_as_absent_target() -> None:
    lookups = ReplayLookups(
        snapshot_rev=1,
        unique_section_paths={},
        chapter_members={},
        part_members={},
        all_section_labels=frozenset(),
    )

    ctx = snapshot_target_context(
        _StaleSectionPathMaster(),
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        lookups=lookups,
    )

    assert ctx.live_node is None
    assert ctx.node_path is None
    assert ctx.parent_node is not None


def test_target_context_rejects_subsection_slots_without_live_node() -> None:
    with pytest.raises(ValueError, match="subsection_slots"):
        TargetContext(
            target_unit_kind="section",
            target_norm="2",
            target_chapter=None,
            node_path=None,
            parent_path=(),
            live_node=None,
            parent_node=IRNode(kind=IRNodeKind.BODY, children=()),
            sibling_labels=(),
            subsection_slots=(
                _make_subsection_slot(1, IRNode(kind=IRNodeKind.SUBSECTION, label="1")),
            ),
        )


def test_payload_elaboration_context_rejects_live_indexes_without_live_node() -> None:
    lookups = ReplayLookups(
        snapshot_rev=1,
        unique_section_paths={},
        chapter_members={},
        part_members={},
        all_section_labels=frozenset(),
    )
    with pytest.raises(ValueError, match="live-derived indexes"):
        PayloadElaborationContext(
            target_unit_kind="section",
            target_norm="2",
            target_chapter=None,
            target_part=None,
            live_node=None,
            parent_node=None,
            subsection_slots=(),
            live_subsections=(),
            subsection_by_label={"1": IRNode(kind=IRNodeKind.SUBSECTION, label="1")},
            item_index={},
            row_anchor_index={},
            container_member_labels=None,
            lookups=lookups,
        )


def _empty_payload_elaboration_context() -> PayloadElaborationContext:
    lookups = ReplayLookups(
        snapshot_rev=1,
        unique_section_paths={},
        chapter_members={},
        part_members={},
        all_section_labels=frozenset(),
    )
    return PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_part=None,
        live_node=None,
        parent_node=None,
        subsection_slots=(),
        live_subsections=(),
        subsection_by_label={},
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=lookups,
    )


def test_payload_elaboration_context_row_anchor_aliases_default_is_frozen_dict() -> None:
    ctx = _empty_payload_elaboration_context()
    assert type(ctx.row_anchor_aliases) is FrozenDict
    assert ctx.row_anchor_aliases == FrozenDict()


def test_payload_elaboration_context_row_anchor_aliases_survive_caller_mutation() -> None:
    caller_owned: dict[str, str] = {"payload": "table-row-1"}
    ctx = replace(
        _empty_payload_elaboration_context(),
        row_anchor_aliases=caller_owned,
    )
    expected = ctx.row_anchor_aliases
    caller_owned["payload"] = "mutated"
    caller_owned["extra"] = "injected"
    assert ctx.row_anchor_aliases == expected
    assert isinstance(ctx.row_anchor_aliases, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        FrozenDict.__setitem__(ctx.row_anchor_aliases, "payload", "rewritten")


def test_replay_lookups_index_maps_survive_caller_mutation() -> None:
    """ReplayLookups owns its three index maps via MappingProxyType freeze."""
    unique: dict[tuple[str, str | None], Path] = {
        ("2", "1"): (("chapter", "1"), ("section", "2")),
    }
    chapters: dict[str, frozenset[str]] = {"1": frozenset({"2"})}
    parts: dict[str, frozenset[str]] = {"A": frozenset({"1"})}
    lookups = ReplayLookups(
        snapshot_rev=1,
        unique_section_paths=unique,
        chapter_members=chapters,
        part_members=parts,
        all_section_labels=frozenset({"2"}),
    )
    unique[("3", None)] = (("section", "3"),)
    chapters["1"] = frozenset({"2", "3"})
    parts["A"] = frozenset({"1", "2"})
    assert lookups.unique_section_paths == {
        ("2", "1"): (("chapter", "1"), ("section", "2")),
    }
    assert lookups.chapter_members == {"1": frozenset({"2"})}
    assert lookups.part_members == {"A": frozenset({"1"})}
    with pytest.raises(TypeError):
        cast(Any, lookups.unique_section_paths)[("9", None)] = (("section", "9"),)
    with pytest.raises(TypeError):
        cast(Any, lookups.chapter_members)["1"] = frozenset({"x"})
    with pytest.raises(TypeError):
        cast(Any, lookups.part_members)["A"] = frozenset({"x"})
