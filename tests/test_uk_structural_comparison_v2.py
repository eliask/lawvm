from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.uk_structural_comparison_v2 import (
    UKComparisonDisposition,
    UKComparisonCollision,
    UKComparisonNodeKey,
    UKComparisonProfile,
    UKComparisonRow,
    UKComparisonSnapshot,
    UKCoordinateComparison,
    compare_snapshots,
    compare_snapshots_at_coordinate,
    comparison_address_text,
    comparison_counts,
    snapshot_from_ir,
)
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
    UKCoordinateDimension,
    UKCoordinateDimensionName,
    UKCoordinateDimensionStatus,
    UKEffectCheckpoint,
    UKEffectCheckpointKind,
    UKKeeperManifestation,
    UKKeeperManifestationKind,
    UKLegalStateCoordinate,
)


def _statute(*, body_children: tuple[IRNode, ...], supplements: tuple[IRNode, ...] = ()) -> IRStatute:
    return IRStatute(
        statute_id="ukpga/test/1",
        title="Test",
        body=IRNode(kind=IRNodeKind.BODY, children=body_children),
        supplements=supplements,
    )


def _section(label: str, text: str, *, eid: str | None = None) -> IRNode:
    attrs = {} if eid is None else {"eId": eid}
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text, attrs=attrs)


def _transparent_p1group(section: IRNode) -> IRNode:
    """Build the unlabeled wrapper shape emitted by UK source XML."""

    return IRNode(kind=IRNodeKind.P1GROUP, children=(section,))


def test_comparison_row_rejects_surface_selection_for_collision() -> None:
    statute = _statute(body_children=(_section("1", "text"),))
    snapshot = snapshot_from_ir(statute)
    surface = next(node for node in snapshot.nodes if node.key.address.path == (("section", "1"),))
    with pytest.raises(ValueError, match="collision rows must not select a surface"):
        UKComparisonRow(
            key=surface.key,
            disposition=UKComparisonDisposition.COLLISION,
            replay=surface,
            oracle=None,
            collision=UKComparisonCollision(
                key=surface.key,
                raw_eids=("one", "two"),
                node_count=2,
            ),
            replay_collision_count=2,
        )


def test_comparison_row_requires_surfaces_matching_disposition() -> None:
    key = UKComparisonNodeKey(
        statute_id="ukpga/test/1",
        address=LegalAddress(path=(("section", "1"),), root="body"),
    )
    with pytest.raises(ValueError, match="surfaces do not match disposition"):
        UKComparisonRow(
            key=key,
            disposition=UKComparisonDisposition.ONLY_REPLAY,
            replay=None,
            oracle=None,
        )


def test_comparison_key_rejects_untyped_statute_identity() -> None:
    with pytest.raises(TypeError, match="statute_id must be text"):
        UKComparisonNodeKey(
            statute_id=cast(Any, 17),
            address=LegalAddress(path=(("section", "1"),), root="body"),
        )


def test_snapshot_rejects_cross_statute_and_duplicate_collision_members() -> None:
    statute = _statute(body_children=(_section("1", "text"),))
    surface = next(node for node in snapshot_from_ir(statute).nodes if node.key.address.path == (("section", "1"),))
    foreign_key = UKComparisonNodeKey(
        statute_id="ukpga/other/1",
        address=surface.key.address,
    )
    with pytest.raises(ValueError, match="different statute"):
        UKComparisonSnapshot(
            statute_id=statute.statute_id,
            nodes=(replace(surface, key=foreign_key),),
            collisions=(),
        )
    collision = UKComparisonCollision(
        key=surface.key,
        raw_eids=("one", "two"),
        node_count=2,
    )
    with pytest.raises(ValueError, match="collision keys must be unique"):
        UKComparisonSnapshot(
            statute_id=statute.statute_id,
            nodes=(),
            collisions=(collision, collision),
        )


def test_comparison_surface_and_snapshot_reject_untyped_projection_lanes() -> None:
    statute = _statute(body_children=(_section("1", "text"),))
    surface = next(
        node
        for node in snapshot_from_ir(statute).nodes
        if node.key.address.path == (("section", "1"),)
    )
    with pytest.raises(TypeError, match="table_cells must be typed tuple"):
        replace(surface, table_cells=cast(Any, []))
    with pytest.raises(TypeError, match="snapshot nodes must be a tuple"):
        UKComparisonSnapshot(
            statute_id=statute.statute_id,
            nodes=cast(Any, list(snapshot_from_ir(statute).nodes)),
            collisions=(),
        )


def test_coordinate_comparison_rejects_untyped_rows() -> None:
    with pytest.raises(TypeError, match="rows must be typed tuple"):
        UKCoordinateComparison(
            commensurability=UKCheckpointCommensurability(
                left_digest="a" * 64,
                right_digest="a" * 64,
                status=UKCheckpointCommensurabilityStatus.EXACT,
                reason="exact",
            ),
            rows=cast(Any, []),
        )


def _coordinate(*, extent_status: UKCoordinateDimensionStatus) -> UKLegalStateCoordinate:
    def dimension(name: UKCoordinateDimensionName, value: str = "") -> UKCoordinateDimension:
        if extent_status is UKCoordinateDimensionStatus.UNKNOWN and name is UKCoordinateDimensionName.EXTENT:
            return UKCoordinateDimension(name=name, status=extent_status, reason="extent not supplied")
        return UKCoordinateDimension(
            name=name,
            status=(
                UKCoordinateDimensionStatus.RESOLVED
                if name in {UKCoordinateDimensionName.LEGAL_AS_OF, UKCoordinateDimensionName.SOURCE_CUTOFF}
                else UKCoordinateDimensionStatus.NOT_APPLICABLE
            ),
            value=value if name in {UKCoordinateDimensionName.LEGAL_AS_OF, UKCoordinateDimensionName.SOURCE_CUTOFF} else "",
            evidence_refs=(f"test:{name.value}",),
        )

    return UKLegalStateCoordinate(
        statute_id="ukpga/test/1",
        legal_as_of=dimension(UKCoordinateDimensionName.LEGAL_AS_OF, "2026-01-01"),
        extent=dimension(UKCoordinateDimensionName.EXTENT, "E+W"),
        application=dimension(UKCoordinateDimensionName.APPLICATION),
        purpose=dimension(UKCoordinateDimensionName.PURPOSE),
        savings=dimension(UKCoordinateDimensionName.SAVINGS),
        expiry=dimension(UKCoordinateDimensionName.EXPIRY),
        prospective=dimension(UKCoordinateDimensionName.PROSPECTIVE),
        source_cutoff=dimension(UKCoordinateDimensionName.SOURCE_CUTOFF, "2026-02-01"),
        effect_checkpoint=UKEffectCheckpoint(
            kind=UKEffectCheckpointKind.APPLIED_ONLY,
            account_root="a" * 64,
            source_cutoff="2026-02-01",
        ),
        keeper_manifestation=UKKeeperManifestation(
            kind=UKKeeperManifestationKind.LATEST_REVISED,
            locator="https://example.test/latest/data.xml",
            digest="b" * 64,
            legal_as_of="",
            effect_checkpoint=UKEffectCheckpointKind.APPLIED_ONLY,
            outstanding_unapplied_effects=False,
        ),
    )


def test_rooted_snapshot_keeps_body_and_supplement_same_labels_distinct() -> None:
    body = _section("1", "Body text", eid="body-section-1")
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        attrs={"eId": "schedule-1"},
        children=(_section("1", "Schedule text", eid="schedule-section-1"),),
    )

    snapshot = snapshot_from_ir(_statute(body_children=(body,), supplements=(schedule,)))

    keys = {node.key.address for node in snapshot.nodes}
    assert any(address.root == "body" for address in keys)
    assert any(address.root == "supplements" for address in keys)
    assert not snapshot.collisions


def test_supplement_root_uses_its_legal_schedule_path() -> None:
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        attrs={"eId": "schedule-1"},
        children=(_section("1", "Schedule text", eid="schedule-section-1"),),
    )

    snapshot = snapshot_from_ir(_statute(body_children=(), supplements=(schedule,)))

    addresses = {node.key.address for node in snapshot.nodes}
    assert LegalAddress(path=(("schedule", "1"),), root="supplements") in addresses
    assert LegalAddress(
        path=(("schedule", "1"), ("section", "1")), root="supplements"
    ) in addresses


def test_duplicate_same_label_is_collision_not_traversal_order_winner() -> None:
    snapshot = snapshot_from_ir(
        _statute(
            body_children=(),
            supplements=(
                IRNode(kind=IRNodeKind.SCHEDULE, label="1", attrs={"eId": "schedule-a"}),
                IRNode(kind=IRNodeKind.SCHEDULE, label="1", attrs={"eId": "schedule-b"}),
            ),
        )
    )

    assert len(snapshot.collisions) == 1
    assert snapshot.collisions[0].raw_eids == ("schedule-a", "schedule-b")
    rows = compare_snapshots(snapshot, snapshot)
    assert comparison_counts(rows)[UKComparisonDisposition.COLLISION] == 1
    collision_row = next(
        row for row in rows if row.disposition is UKComparisonDisposition.COLLISION
    )
    assert collision_row.replay_collision_count == 2
    assert collision_row.oracle_collision_count == 2
    assert collision_row.replay is None and collision_row.oracle is None


def test_one_sided_collision_conserves_the_noncollision_counterpart() -> None:
    """A collision on one side must not select or drop the other-side node."""
    replay = snapshot_from_ir(
        _statute(
            body_children=(),
            supplements=(
                IRNode(kind=IRNodeKind.SCHEDULE, label="1", attrs={"eId": "schedule-a"}),
                IRNode(kind=IRNodeKind.SCHEDULE, label="1", attrs={"eId": "schedule-b"}),
            ),
        )
    )
    oracle = snapshot_from_ir(
        _statute(
            body_children=(),
            supplements=(
                IRNode(kind=IRNodeKind.SCHEDULE, label="1", attrs={"eId": "schedule-current"}),
            ),
        )
    )

    rows = compare_snapshots(replay, oracle)
    collision_row = next(
        row for row in rows if row.disposition is UKComparisonDisposition.COLLISION
    )

    assert collision_row.replay is None and collision_row.oracle is None
    assert collision_row.replay_collision_count == 2
    assert collision_row.oracle_collision_count == 1
    assert collision_row.collision is not None
    assert collision_row.collision.node_count == 3
    assert collision_row.collision.raw_eids == (
        "schedule-a",
        "schedule-b",
        "schedule-current",
    )


def test_comparison_address_display_keeps_sparse_duplicate_ordinal() -> None:
    snapshot = snapshot_from_ir(
        _statute(
            body_children=(_section("1", "same"), _section("1", "same")),
        )
    )

    section_addresses = [
        node.key.address
        for node in snapshot.nodes
        if node.key.address.leaf_kind() == "section"
    ]
    assert [comparison_address_text(address) for address in section_addresses] == [
        "@body section:1[1]",
        "@body section:1[2]",
    ]


def test_exact_comparison_does_not_delete_punctuation_or_whitespace() -> None:
    replay = snapshot_from_ir(
        _statute(body_children=(_section("1", "2(9)"),))
    )
    oracle = snapshot_from_ir(
        _statute(body_children=(_section("1", "29"),))
    )

    rows = compare_snapshots(replay, oracle)

    assert comparison_counts(rows)[UKComparisonDisposition.TEXT_DIFF] == 1


def test_canonical_text_state_profile_only_normalizes_transport_text() -> None:
    replay = snapshot_from_ir(
        _statute(body_children=(_section("1", "café\r\ntext"),))
    )
    oracle = snapshot_from_ir(
        _statute(body_children=(_section("1", "cafe\u0301\ntext"),))
    )

    exact_rows = compare_snapshots(replay, oracle)
    canonical_rows = compare_snapshots(
        replay,
        oracle,
        profile=UKComparisonProfile.CANONICAL_TEXT_STATE,
    )

    assert comparison_counts(exact_rows)[UKComparisonDisposition.TEXT_DIFF] == 1
    assert comparison_counts(canonical_rows)[UKComparisonDisposition.TEXT_DIFF] == 0
    section_row = next(
        row for row in canonical_rows if row.key.address.leaf_kind() == "section"
    )
    assert section_row.disposition is UKComparisonDisposition.SAME
    assert section_row.profile.rule_id.endswith("canonical_text_state")
    assert all(
        row.profile is UKComparisonProfile.CANONICAL_TEXT_STATE
        for row in canonical_rows
    )


def test_presentation_profile_is_diagnostic_and_cannot_change_exact_verdict() -> None:
    replay = snapshot_from_ir(
        _statute(body_children=(_section("1", "2(9)  alpha"),))
    )
    oracle = snapshot_from_ir(
        _statute(body_children=(_section("1", "29 alpha"),))
    )

    exact_rows = compare_snapshots(replay, oracle)
    presentation_rows = compare_snapshots(
        replay,
        oracle,
        profile=UKComparisonProfile.PRESENTATION_INSPECTION,
    )

    assert comparison_counts(exact_rows)[UKComparisonDisposition.TEXT_DIFF] == 1
    assert comparison_counts(presentation_rows)[UKComparisonDisposition.TEXT_DIFF] == 0
    section_row = next(
        row for row in presentation_rows if row.key.address.leaf_kind() == "section"
    )
    assert section_row.disposition is UKComparisonDisposition.SAME
    assert section_row.profile.rule_id.endswith("presentation_inspection")
    assert all(
        row.profile is UKComparisonProfile.PRESENTATION_INSPECTION
        for row in presentation_rows
    )


def test_label_heading_and_own_text_are_separate_components() -> None:
    heading = IRNode(kind=IRNodeKind.HEADING, text="Heading")
    replay = snapshot_from_ir(
        _statute(body_children=(_section("1", "own", eid="s1"),))
    )
    with_heading = snapshot_from_ir(
        _statute(
            body_children=(
                replace(_section("1", "own", eid="s1"), children=(heading,)),
            )
        )
    )

    rows = compare_snapshots(replay, with_heading)
    row = next(row for row in rows if row.key.address.leaf_kind() == "section")
    assert row.disposition is UKComparisonDisposition.TEXT_DIFF
    assert row.replay is not None and row.oracle is not None
    assert row.replay.own_text == row.oracle.own_text
    assert row.replay.heading_text == ""
    assert row.oracle.heading_text == "Heading"


def test_table_surface_preserves_cell_coordinates() -> None:
    def table(first: str, second: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(
                        IRNode(kind=IRNodeKind.CELL, text=first),
                        IRNode(kind=IRNodeKind.CELL, text=second),
                    ),
                ),
            ),
        )

    replay = snapshot_from_ir(
        _statute(body_children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=(table("A", "B"),)),))
    )
    oracle = snapshot_from_ir(
        _statute(body_children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=(table("B", "A"),)),))
    )

    rows = compare_snapshots(replay, oracle)
    section_row = next(
        row for row in rows if row.key.address.leaf_kind() == "section"
    )
    assert section_row.disposition is UKComparisonDisposition.TEXT_DIFF
    assert section_row.replay is not None and section_row.oracle is not None
    assert section_row.replay.table_text == "A B"
    assert section_row.oracle.table_text == "B A"
    assert section_row.replay.table_cells[0].column_index == 0
    assert section_row.oracle.table_cells[0].text == "B"


def test_table_surface_retains_column_layout_witness() -> None:
    def section(column_id: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(
                IRNode(
                    kind=IRNodeKind.TABLE,
                    children=(
                        IRNode(
                            kind=IRNodeKind.ROW,
                            children=(
                                IRNode(
                                    kind=IRNodeKind.CELL,
                                    text="same",
                                    attrs={"column_id": column_id},
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )

    rows = compare_snapshots(
        snapshot_from_ir(_statute(body_children=(section("left"),))),
        snapshot_from_ir(_statute(body_children=(section("right"),))),
    )
    section_row = next(
        row for row in rows if row.key.address.leaf_kind() == "section"
    )
    assert section_row.disposition is UKComparisonDisposition.TEXT_DIFF


def test_container_topology_difference_is_not_suppressed() -> None:
    replay = snapshot_from_ir(
        _statute(body_children=(_section("1", "own", eid="s1"),))
    )
    oracle = snapshot_from_ir(
        _statute(
            body_children=(
                replace(
                    _section("1", "own", eid="s1"),
                    children=(_section("1", "child", eid="child"),),
                ),
            )
        )
    )

    rows = compare_snapshots(replay, oracle)

    assert comparison_counts(rows)[UKComparisonDisposition.TEXT_DIFF] == 2
    assert comparison_counts(rows)[UKComparisonDisposition.ONLY_ORACLE] == 1


def test_transparent_wrapper_identity_survives_inserted_sibling() -> None:
    """A new unlabeled p1group must not shift every later logical section."""

    replay = snapshot_from_ir(
        _statute(
            body_children=(
                IRNode(
                    kind=IRNodeKind.CROSSHEADING,
                    children=(
                        _transparent_p1group(_section("12", "twelve")),
                        _transparent_p1group(_section("15", "fifteen")),
                    ),
                ),
            )
        )
    )
    oracle = snapshot_from_ir(
        _statute(
            body_children=(
                IRNode(
                    kind=IRNodeKind.CROSSHEADING,
                    children=(
                        _transparent_p1group(_section("12", "twelve")),
                        _transparent_p1group(_section("14A", "inserted")),
                        _transparent_p1group(_section("15", "fifteen")),
                    ),
                ),
            )
        )
    )

    rows = compare_snapshots(replay, oracle)
    assert len({row.key.address for row in rows}) == len(rows)
    section_15 = next(
        row
        for row in rows
        if row.key.address.leaf_kind() == "section"
        and row.key.address.leaf_label() == "15"
    )
    assert section_15.disposition is UKComparisonDisposition.SAME
    assert section_15.replay is not None and section_15.oracle is not None
    assert section_15.replay.identity_token == section_15.oracle.identity_token
    assert section_15.replay.key.address != section_15.oracle.key.address
    assert not any(
        row.disposition in {
            UKComparisonDisposition.ONLY_REPLAY,
            UKComparisonDisposition.ONLY_ORACLE,
        }
        and row.replay is not None
        and row.replay.key.address.leaf_label() == "15"
        for row in rows
    )


def test_duplicate_transparent_anchors_are_collision_blocked() -> None:
    snapshot = snapshot_from_ir(
        _statute(
            body_children=(
                IRNode(
                    kind=IRNodeKind.CROSSHEADING,
                    children=(
                        _transparent_p1group(_section("1", "first")),
                        _transparent_p1group(_section("1", "second")),
                    ),
                ),
            )
        )
    )

    assert len(snapshot.collisions) >= 2
    rows = compare_snapshots(snapshot, snapshot)
    assert comparison_counts(rows)[UKComparisonDisposition.COLLISION] >= 2


def test_coordinate_guard_blocks_unknown_state_before_text_rows() -> None:
    snapshot = snapshot_from_ir(_statute(body_children=(_section("1", "same"),)))
    result = compare_snapshots_at_coordinate(
        snapshot,
        snapshot,
        replay_coordinate=_coordinate(extent_status=UKCoordinateDimensionStatus.UNKNOWN),
        oracle_coordinate=_coordinate(extent_status=UKCoordinateDimensionStatus.UNKNOWN),
    )
    assert result.comparable is False
    assert result.rows == ()


def test_coordinate_guard_blocks_snapshot_subject_mismatch_before_text_rows() -> None:
    """An exact coordinate cannot authorize a projection for another statute."""

    replay = snapshot_from_ir(_statute(body_children=(_section("1", "replay"),)))
    oracle = snapshot_from_ir(_statute(body_children=(_section("1", "oracle"),)))
    wrong_coordinate = _coordinate(extent_status=UKCoordinateDimensionStatus.RESOLVED)
    wrong_coordinate = replace(
        wrong_coordinate,
        statute_id="ukpga/other/99",
    )

    result = compare_snapshots_at_coordinate(
        replay,
        oracle,
        replay_coordinate=wrong_coordinate,
        oracle_coordinate=wrong_coordinate,
    )

    assert result.commensurability.status is UKCheckpointCommensurabilityStatus.NON_COMMENSURATE
    assert "replay_snapshot_statute_id" in result.commensurability.mismatched_dimensions
    assert "oracle_snapshot_statute_id" in result.commensurability.mismatched_dimensions
    assert result.rows == ()


def test_coordinate_guard_blocks_snapshot_subject_disagreement_without_raising() -> None:
    """The coordinate seam reports a subject disagreement instead of delegating to a raising comparator."""

    replay = snapshot_from_ir(_statute(body_children=(_section("1", "replay"),)))
    oracle_statute = replace(
        _statute(body_children=(_section("1", "oracle"),)),
        statute_id="ukpga/other/99",
    )
    oracle = snapshot_from_ir(oracle_statute)
    coordinate = _coordinate(extent_status=UKCoordinateDimensionStatus.RESOLVED)

    result = compare_snapshots_at_coordinate(
        replay,
        oracle,
        replay_coordinate=coordinate,
        oracle_coordinate=coordinate,
    )

    assert result.commensurability.status is UKCheckpointCommensurabilityStatus.NON_COMMENSURATE
    assert "snapshot_statute_id" in result.commensurability.mismatched_dimensions
    assert result.rows == ()
