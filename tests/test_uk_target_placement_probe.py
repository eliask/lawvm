"""Tests for the UK typed insertion-placement accounting seam."""

from __future__ import annotations

import dataclasses

import pytest

from lawvm.core.mutation_events import MutationEvent
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.target_placement_probe import (
    UK_TARGET_PLACEMENT_LINEAGE_GAP_KIND,
    UKInsertionPlacementWitness,
    derive_uk_insertion_placement_witnesses,
    probe_uk_target_placement,
)


def _event(
    *,
    target: tuple[tuple[str, str], ...] | None,
    created: tuple[tuple[tuple[str, str], ...], ...],
    outcome: str = "inserted_node",
) -> MutationEvent:
    return MutationEvent(
        op_id="op-placement",
        source_statute="ukpga/1999/22",
        action="insert",
        helper="_record_child_inserted",
        outcome=outcome,
        resolved_target_path=target,
        created_paths=created,
    )


def test_derive_witnesses_exact_leaf_at_routed_parent() -> None:
    witnesses = derive_uk_insertion_placement_witnesses(
        (
            _event(
                target=(("section", "2a"),),
                created=(
                    (
                        ("part", "PART I"),
                        ("section", "2A"),
                    ),
                ),
            ),
        )
    )
    assert len(witnesses) == 1
    witness = witnesses[0]
    assert witness.canonical_target_path == (("section", "2a"),)
    assert witness.placed_path == (
        ("part", "PART I"),
        ("section", "2A"),
    )
    assert witness.parent_path == (("part", "PART I"),)
    assert witness.placement_rule_id == "uk_resolve_insertion_parent"


def test_derive_ignores_case_only_full_path_difference() -> None:
    events = (
        _event(
            target=(("section", "2a"),),
            created=((("section", "2A"),),),
        ),
    )
    assert derive_uk_insertion_placement_witnesses(events) == ()


def test_derive_does_not_turn_label_or_kind_mismatch_into_placement_claim() -> None:
    events = (
        _event(
            target=(("section", "2a"),),
            created=((("part", "PART I"), ("section", "3")),),
        ),
        _event(
            target=(("section", "2a"),),
            created=((("part", "PART I"), ("subsection", "2a")),),
        ),
        _event(
            target=(("section", "2a"),),
            created=((("section", "2a"),),),
        ),
        _event(
            target=(("section", "2a"),),
            created=((("part", "PART I"), ("section", "2A")),),
            outcome="replaced_node",
        ),
    )
    assert derive_uk_insertion_placement_witnesses(events) == ()


def test_placement_witness_rejects_list_paths_and_root_target() -> None:
    witness = UKInsertionPlacementWitness(
        op_id="op-placement",
        source_statute="ukpga/1999/22",
        canonical_target_path=(("section", "2a"),),
        placed_path=(("part", "PART I"), ("section", "2A")),
        parent_path=(("part", "PART I"),),
        helper="_record_child_inserted",
        outcome="inserted_node",
    )
    with pytest.raises(TypeError, match="placed_path must be a tuple"):
        dataclasses.replace(witness, placed_path=[("section", "2A")])
    with pytest.raises(ValueError, match="canonical_target_path must not"):
        dataclasses.replace(witness, canonical_target_path=())
    with pytest.raises(TypeError, match="exact pair of strings"):
        dataclasses.replace(witness, parent_path=(("part", ["PART I"]),))


def test_probe_emits_typed_observation_when_enabled(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_TARGET_PLACEMENT_PROBE", "1")
    adjudications: list[CompileAdjudication] = []
    witnesses = probe_uk_target_placement(
        (
            _event(
                target=(("section", "2a"),),
                created=((("part", "PART I"), ("section", "2A")),),
            ),
        ),
        adjudications_out=adjudications,
        source_statute="ukpga/1970/9",
    )
    assert len(witnesses) == 1
    assert len(adjudications) == 1
    row = adjudications[0]
    assert row.kind == UK_TARGET_PLACEMENT_LINEAGE_GAP_KIND
    assert row.blocking is False
    assert row.detail["reason_code"] == "insert_target_physical_path_differs"
    assert row.detail["canonical_target_path"] == "section:2a"
    assert row.detail["placed_path"] == "part:PART I/section:2A"
    assert row.detail["authority"] == "observation_only"


def test_probe_is_default_off(monkeypatch) -> None:
    monkeypatch.delenv("LAWVM_UK_TARGET_PLACEMENT_PROBE", raising=False)
    adjudications: list[CompileAdjudication] = []
    assert (
        probe_uk_target_placement(
            (
                _event(
                    target=(("section", "2a"),),
                    created=((("part", "PART I"), ("section", "2A")),),
                ),
            ),
            adjudications_out=adjudications,
        )
        == ()
    )
    assert adjudications == []
