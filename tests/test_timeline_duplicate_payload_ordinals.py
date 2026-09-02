"""Regression tests for duplicate labels carried by parent timeline payloads."""

import json

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope, FIXED_DATE_KIND
from lawvm.core.timeline import _iter_nodes_with_address, compile_timelines
from lawvm.core.timeline_invariants import (
    check_all_timeline_invariants_typed,
    check_no_overlapping_permanent_versions,
)
from lawvm.core.timeline_output_verification import (
    TimelineOutputVerificationAgreement,
)

def _commencement(source: OperationSource, group_id: str, statute_id: str) -> TemporalEvent:
    return TemporalEvent(
        event_id=f"commence:{group_id}",
        kind="commence",
        scope=TemporalScope(target_statute=statute_id),
        effective=source.effective,
        source=source,
        activation_rule=ActivationRule(
            kind=FIXED_DATE_KIND,
            effective_date=source.effective,
        ),
        group_id=group_id,
    )


def test_flattened_payload_descendants_assign_ordinals_to_direct_duplicate_siblings() -> None:
    """Direct duplicate-labelled siblings receive ordinals, not only transparent-carrier cases."""

    from lawvm.core.timeline_addresses import iter_flattened_addressed_descendants

    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="first"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="second"),
        ),
    )
    root = LegalAddress(path=(("section", "1"),))

    rows = [
        (address, node.text)
        for address, node in iter_flattened_addressed_descendants(body, root)
    ]

    assert rows == [
        (
            LegalAddress(
                path=(("section", "1"), ("paragraph", "a")),
                ordinals=((1, 1),),
            ),
            "first",
        ),
        (
            LegalAddress(
                path=(("section", "1"), ("paragraph", "a")),
                ordinals=((1, 2),),
            ),
            "second",
        ),
    ]


def test_parent_replace_indexes_duplicate_payload_children_by_ordinal() -> None:
    statute_id = "test/duplicate-payload/1"
    source = OperationSource(statute_id=statute_id, effective="2020-01-01")
    base = IRStatute(
        statute_id=statute_id,
        title="Duplicate payload",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="base"),),
        ),
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="first"),),
            ),
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="second"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="b", text="unique"),
                ),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="replace-section-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=payload,
        source=source,
        group_id="effect-1",
    )

    timelines = compile_timelines(
        base,
        [operation],
        base_date="2000-01-01",
        temporal_events=(_commencement(source, "effect-1", statute_id),),
    )

    first = LegalAddress(
        path=(("section", "1"), ("paragraph", "a")),
        ordinals=((1, 1),),
    )
    second = LegalAddress(
        path=(("section", "1"), ("paragraph", "a")),
        ordinals=((1, 2),),
    )
    unique = LegalAddress(path=(("section", "1"), ("paragraph", "b")))

    assert first in timelines
    assert second in timelines
    assert unique in timelines
    assert LegalAddress(path=(("section", "1"), ("paragraph", "a"))) not in timelines
    first_content = timelines[first].versions[0].content
    second_content = timelines[second].versions[0].content
    assert first_content is not None
    assert second_content is not None
    assert first_content.text == "first"
    assert second_content.text == "second"
    assert check_no_overlapping_permanent_versions(timelines) == []


def test_replay_invariant_checker_keeps_duplicate_payload_children_distinct() -> None:
    """A materialized duplicate payload must not become a false shadow pair."""

    statute_id = "test/duplicate-payload/checker"
    source = OperationSource(statute_id=statute_id, effective="2020-01-01")
    base = IRStatute(
        statute_id=statute_id,
        title="Duplicate payload checker",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="base"),),
        ),
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="first"),),
            ),
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="second"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="b", text="unique"),
                ),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="replace-section-1-checker",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=payload,
        source=source,
        group_id="effect-checker",
    )
    timelines = compile_timelines(
        base,
        [operation],
        base_date="2000-01-01",
        temporal_events=(_commencement(source, "effect-checker", statute_id),),
    )
    materialized = IRStatute(
        statute_id=statute_id,
        title="Duplicate payload checker",
        body=IRNode(kind=IRNodeKind.BODY, children=(payload,)),
    )

    violations = check_all_timeline_invariants_typed(
        materialized,
        timelines,
        "2020-01-01",
    )

    assert not [
        violation
        for violation in violations
        if violation.kind == "same_source_descendant_shadow"
    ]


def test_address_traversal_preserves_duplicate_top_level_labeled_siblings() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.PART, label="2", text="first part two"),
            IRNode(kind=IRNodeKind.PART, label="2", text="second part two"),
        ),
    )

    rows = [
        (address, node.text)
        for address, node in _iter_nodes_with_address(body)
        if address.path == (("part", "2"),)
    ]

    assert rows == [
        (LegalAddress(path=(("part", "2"),), ordinals=((0, 1),)), "first part two"),
        (LegalAddress(path=(("part", "2"),), ordinals=((0, 2),)), "second part two"),
    ]


def test_address_traversal_preserves_duplicates_through_anonymous_carriers() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="first"),),
            ),
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="second"),),
            ),
        ),
    )

    rows = [
        (address, node.text)
        for address, node in _iter_nodes_with_address(body)
        if address.path == (("section", "1"),)
    ]

    assert rows == [
        (LegalAddress(path=(("section", "1"),), ordinals=((0, 1),)), "first"),
        (LegalAddress(path=(("section", "1"),), ordinals=((0, 2),)), "second"),
    ]


def test_nested_duplicate_families_preserve_parent_and_child_ordinals() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.P1GROUP,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.PARAGRAPH,
                                        label="a",
                                        text="first parent / first child",
                                    ),
                                    IRNode(
                                        kind=IRNodeKind.PARAGRAPH,
                                        label="a",
                                        text="first parent / second child",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.P1GROUP,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.P1GROUP,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.PARAGRAPH,
                                        label="a",
                                        text="second parent / first child",
                                    ),
                                    IRNode(
                                        kind=IRNodeKind.PARAGRAPH,
                                        label="a",
                                        text="second parent / second child",
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    rows = [
        (address, node.text)
        for address, node in _iter_nodes_with_address(body)
        if address.path == (("section", "1"), ("paragraph", "a"))
    ]

    assert rows == [
        (
            LegalAddress(
                path=(("section", "1"), ("paragraph", "a")),
                ordinals=((0, 1), (1, 1)),
            ),
            "first parent / first child",
        ),
        (
            LegalAddress(
                path=(("section", "1"), ("paragraph", "a")),
                ordinals=((0, 1), (1, 2)),
            ),
            "first parent / second child",
        ),
        (
            LegalAddress(
                path=(("section", "1"), ("paragraph", "a")),
                ordinals=((0, 2), (1, 1)),
            ),
            "second parent / first child",
        ),
        (
            LegalAddress(
                path=(("section", "1"), ("paragraph", "a")),
                ordinals=((0, 2), (1, 2)),
            ),
            "second parent / second child",
        ),
    ]


def test_rooted_schedule_with_transparent_carrier_matches_legacy_timeline_seed() -> None:
    """Invariant lookup consumes a top-level schedule root and anonymous carrier."""

    statute = IRStatute(
        statute_id="test/rooted-schedule/1",
        title="Rooted schedule",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 1",
                children=(
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="1",
                                text="schedule paragraph",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    timelines = compile_timelines(
        statute,
        [],
        base_date="2020-01-01",
    )
    violations = check_all_timeline_invariants_typed(
        statute,
        timelines,
        "2020-01-01",
    )

    assert not any(
        violation.kind == "timeline_without_ir"
        and violation.address_path.endswith("schedule:SCHEDULE 1/paragraph:1")
        for violation in violations
    )


def test_numeric_schedule_seed_matches_prefixed_replay_root() -> None:
    """The legacy numeric schedule label aliases the enacted ``SCHEDULE`` form."""

    def _statute(schedule_label: str) -> IRStatute:
        return IRStatute(
            statute_id="test/rooted-schedule/alias",
            title="Rooted schedule alias",
            body=IRNode(kind=IRNodeKind.BODY, children=()),
            supplements=(
                IRNode(
                    kind=IRNodeKind.SCHEDULE,
                    label=schedule_label,
                    children=(
                        IRNode(
                            kind=IRNodeKind.P1GROUP,
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="1",
                                    text="schedule paragraph",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )

    source_seed = _statute("22")
    replayed = _statute("SCHEDULE 22")
    timelines = compile_timelines(source_seed, [], base_date="2020-01-01")
    violations = check_all_timeline_invariants_typed(
        replayed,
        timelines,
        "2020-01-01",
    )

    assert not any(
        violation.kind == "timeline_without_ir"
        and violation.address_path.endswith("schedule:22/paragraph:1")
        for violation in violations
    )


def test_duplicate_top_level_supplements_produce_and_reconcile() -> None:
    """Duplicate supplements retain intrinsic placements and verifier agreement."""

    from lawvm.core.timeline import compile_timelines_ex

    statute = IRStatute(
        statute_id="test/duplicate-supplements/1",
        title="Duplicate supplements",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="A",
                children=(
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="1",
                                text="first supplement",
                            ),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="A",
                children=(
                    IRNode(
                        kind=IRNodeKind.P1GROUP,
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="1",
                                text="second supplement",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    compiled = compile_timelines_ex(statute, [], include_plan=False)
    product = compiled.frozen_output_product
    assert product is not None
    agreement = compiled.output_verification_agreement
    assert type(agreement) is TimelineOutputVerificationAgreement
    placement = json.loads(product.placement_relation_projection)
    schedule_rows = tuple(row for row in placement["placements"] if row["address"]["path"] == [["schedule", "A"]])
    assert len(schedule_rows) == 2
    ordinals = {tuple(tuple(pair) for pair in row["address"]["ordinals"]) for row in schedule_rows}
    assert ordinals == {((0, 1),), ((0, 2),)}
    assert len({row["output_occurrence_id"] for row in schedule_rows}) == 2
    assert all(row["final_version_commitment"].startswith("sha256:") for row in schedule_rows)
    assert agreement.occurrence_mapping_root == product.root_inventory.occurrence_mapping.baseline_root


def test_duplicate_base_content_uses_only_committed_serving_address_ordinal() -> None:
    """Equal flattened content retains its exact serving-map location key."""

    from lawvm.core.timeline import compile_timelines_ex

    duplicate = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="A",
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="1",
                text="byte-identical supplement",
            ),
        ),
    )
    statute = IRStatute(
        statute_id="test/identical-duplicate-supplements/1",
        title="Identical duplicate supplements",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(duplicate, duplicate),
    )

    compiled = compile_timelines_ex(statute, [], include_plan=False)
    product = compiled.frozen_output_product
    assert product is not None
    agreement = compiled.output_verification_agreement
    assert type(agreement) is TimelineOutputVerificationAgreement
    outputs = json.loads(product.output_account.produced_outputs)
    schedule_rows = tuple(row for row in outputs["rows"] if row["address"]["path"] == [["schedule", "A"]])
    assert len(schedule_rows) == 2
    first_row, second_row = schedule_rows
    assert {tuple(tuple(pair) for pair in row["address"]["ordinals"]) for row in schedule_rows} == {
        ((0, 1),),
        ((0, 2),),
    }
    assert first_row["final_version_commitment"] == second_row["final_version_commitment"]
    assert first_row["producer_root"] != second_row["producer_root"]
    assert first_row["output_occurrence_id"] != second_row["output_occurrence_id"]
    placement = json.loads(product.placement_relation_projection)
    assert {
        row["output_occurrence_id"] for row in placement["placements"] if row["address"]["path"] == [["schedule", "A"]]
    } == {row["output_occurrence_id"] for row in schedule_rows}
    assert all(
        any(
            address.path == (("schedule", "A"),)
            and tuple(tuple(pair) for pair in address.ordinals)
            == tuple(tuple(pair) for pair in row["address"]["ordinals"])
            for address in compiled.timelines
        )
        for row in schedule_rows
    )
    assert agreement.output_account_root == product.root_inventory.output_account.baseline_root
