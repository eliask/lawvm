from typing import Any, cast

import dataclasses
import pytest

from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.timeline_lineage import (
    LineageSegment,
    MaterializationLineageBridgeClassification,
    PrefixMigrationEventSignature,
    PrefixMigrationWavePlanMemo,
    ScopeMigrationClassification,
    TimelineSplitBucket,
    current_address_from_migration_events,
    current_address_with_prefix_migrations_from_event_signatures,
    current_address_with_prefix_migrations_from_events,
    prefix_migration_event_signatures,
    replace_address_prefix,
    rekey_timelines_with_migration_events,
)
from lawvm.core.timeline_addresses import _address_prefix_matches

def _address(label: str = "1") -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _migration_event() -> MigrationEvent:
    return MigrationEvent(
        event_id="mig:test:1",
        kind="renumber",
        from_address=_address("1"),
        to_address=_address("2"),
        effective="2024-01-01",
    )


def _version(*, effective: str = "2000-01-01", enacted: str = "2000-01-01") -> ProvisionVersion:
    return ProvisionVersion(
        effective=effective,
        enacted=enacted,
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="one"),
    )


def test_timeline_split_bucket_survives_caller_list_mutation_after_construct() -> None:
    caller_owned = [_version(effective="2000-01-01")]
    bucket = TimelineSplitBucket(
        address=_address("1"),
        versions=caller_owned,  # ty: ignore[invalid-argument-type]
        force_native=False,
    )
    expected = bucket.versions
    caller_owned.append(_version(effective="2001-01-01"))
    assert bucket.versions == expected
    assert len(bucket.versions) == 1


def test_timeline_split_bucket_versions_is_immutable_tuple() -> None:
    bucket = TimelineSplitBucket(
        address=_address("1"),
        versions=(_version(),),
        force_native=False,
    )
    assert isinstance(bucket.versions, tuple)
    assert not isinstance(bucket.versions, list)
    with pytest.raises(AttributeError):
        cast(Any, bucket.versions).append(_version())
    with pytest.raises(dataclasses.FrozenInstanceError):
        bucket.versions = ()  # ty: ignore[invalid-assignment]


def test_lineage_segment_accepts_typed_addresses_and_event() -> None:
    segment = LineageSegment(
        from_address=_address("1"),
        to_address=_address("2"),
        event=_migration_event(),
    )

    assert segment.to_address == _address("2")


def test_lineage_segment_rejects_string_addresses() -> None:
    with pytest.raises(ValueError, match="from_address"):
        LineageSegment(
            from_address=cast(Any, "section:1"),
            to_address=_address("2"),
        )


def test_lineage_segment_rejects_untyped_event() -> None:
    with pytest.raises(ValueError, match="event"):
        LineageSegment(
            from_address=_address("1"),
            to_address=_address("2"),
            event=cast(Any, object()),
        )


def test_scope_migration_classification_rejects_non_boolean_flags() -> None:
    with pytest.raises(ValueError, match="noncolliding"):
        ScopeMigrationClassification(
            active_scope_changing=True,
            noncolliding=cast(Any, "yes"),
            destination_occupancy_collision=False,
        )


def test_materialization_lineage_bridge_classification_rejects_non_boolean_flags() -> None:
    with pytest.raises(ValueError, match="native_rebirth_after_renumber"):
        MaterializationLineageBridgeClassification(
            native_rebirth_after_renumber=cast(Any, "true"),
        )


def test_rekey_timelines_uses_precomputed_prefix_migration_signatures() -> None:
    source = _address("1")
    target = _address("2")
    event = MigrationEvent(
        event_id="mig:test:signature",
        kind="renumber",
        from_address=source,
        to_address=target,
        effective="2020-01-01",
    )
    timeline = ProvisionTimeline(
        address=source,
        versions=[
            ProvisionVersion(
                effective="2000-01-01",
                enacted="2000-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="one"),
            )
        ],
    )
    signature_calls = 0

    def event_resolver_should_not_run(
        _address: LegalAddress,
        _events: tuple[MigrationEvent, ...],
        _as_of_date: str,
    ) -> LegalAddress:
        raise AssertionError("rekey should use the precomputed signature resolver")

    def signature_resolver(
        address: LegalAddress,
        event_signatures: tuple[PrefixMigrationEventSignature, ...],
        as_of_date: str,
        not_before: str,
        wave_plans: PrefixMigrationWavePlanMemo,
    ) -> LegalAddress:
        nonlocal signature_calls
        signature_calls += 1
        return current_address_with_prefix_migrations_from_event_signatures(
            address,
            event_signatures,
            as_of_date=as_of_date,
            not_before=not_before,
            wave_plans=wave_plans,
        )

    rekeyed = rekey_timelines_with_migration_events(
        {source: timeline},
        (event,),
        as_of_date="2021-01-01",
        current_address_with_prefix_migrations_fn=event_resolver_should_not_run,
        current_address_with_prefix_migration_signatures_fn=signature_resolver,
        address_prefix_matches=lambda address, prefix: address.has_path_prefix(prefix),
    )

    assert signature_calls == 1
    assert tuple(str(address) for address in rekeyed) == ("section:2",)


def test_prefix_migration_wave_plan_memo_cold_warm_parity_and_changed_premise() -> None:
    """A caller-owned wave-plan memo never changes the resolved address.

    The memo key is the full (signatures, as_of_date, not_before) premise: a
    changed date premise builds and keeps its own plan instead of reusing the
    warm one.
    """
    first = MigrationEvent(
        event_id="mig:test:wave:1",
        kind="renumber",
        from_address=_address("1"),
        to_address=_address("2"),
        effective="2020-01-01",
    )
    second = MigrationEvent(
        event_id="mig:test:wave:2",
        kind="renumber",
        from_address=_address("2"),
        to_address=_address("3"),
        effective="2022-01-01",
    )
    events = (first, second)
    signatures = prefix_migration_event_signatures(events)
    memo: PrefixMigrationWavePlanMemo = {}

    def resolve(as_of_date: str, wave_plans: PrefixMigrationWavePlanMemo | None) -> str:
        return str(
            current_address_with_prefix_migrations_from_event_signatures(
                _address("1"),
                signatures,
                as_of_date=as_of_date,
                wave_plans=wave_plans,
            )
        )

    cold = resolve("2021-01-01", memo)
    (warm_plan,) = memo.values()
    warm = resolve("2021-01-01", memo)
    assert cold == warm == resolve("2021-01-01", None) == "section:2"
    assert tuple(memo.values()) == (warm_plan,)

    changed = resolve("2023-01-01", memo)
    assert changed == resolve("2023-01-01", None) == "section:3" != warm
    assert len(memo) == 2
    assert memo[(signatures, "2021-01-01", "")] is warm_plan


def test_rekey_source_path_index_matches_full_prefix_scan() -> None:
    source = LegalAddress(
        path=(("chapter", "1"), ("section", "5")),
    )
    destination = LegalAddress(
        path=(("chapter", "2"), ("section", "5")),
    )
    event = MigrationEvent(
        event_id="mig:test:indexed-prefix",
        kind="renumber",
        from_address=LegalAddress(path=(("chapter", "1"),)),
        to_address=LegalAddress(path=(("chapter", "2"),)),
        effective="2020-01-01",
    )
    timeline = ProvisionTimeline(
        address=source,
        versions=(
            ProvisionVersion(
                effective="2000-01-01",
                enacted="2000-01-01",
                content=IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    text="five",
                ),
            ),
        ),
    )

    def resolve(
        address: LegalAddress,
        events: tuple[MigrationEvent, ...],
        as_of_date: str,
    ) -> LegalAddress:
        return current_address_from_migration_events(
            address,
            events,
            as_of_date=as_of_date,
            address_prefix_matches=_address_prefix_matches,
        )

    indexed = rekey_timelines_with_migration_events(
        {source: timeline},
        (event,),
        as_of_date="2021-01-01",
        current_address_with_prefix_migrations_fn=resolve,
        address_prefix_matches=_address_prefix_matches,
    )
    full_scan = rekey_timelines_with_migration_events(
        {source: timeline},
        (event,),
        as_of_date="2021-01-01",
        current_address_with_prefix_migrations_fn=resolve,
        address_prefix_matches=lambda address, prefix: _address_prefix_matches(
            address,
            prefix,
        ),
    )

    assert indexed == full_scan
    assert tuple(indexed) == (destination,)


def test_replace_address_prefix_preserves_full_suffix_identity() -> None:
    address = LegalAddress(
        path=(
            ("chapter", "1"),
            ("section", "2"),
            ("subsection", "1"),
        ),
        special=FacetKind.HEADING,
        ordinals=((1, 2), (2, 3)),
        root="supplements",
    )
    source = LegalAddress(
        path=(("chapter", "1"), ("section", "2")),
        ordinals=((1, 2),),
        root="supplements",
    )
    destination = LegalAddress(
        path=(("part", "A"), ("chapter", "4"), ("section", "9")),
        ordinals=((2, 4),),
        root=None,
    )

    migrated = replace_address_prefix(address, source, destination)

    assert migrated == LegalAddress(
        path=(
            ("part", "A"),
            ("chapter", "4"),
            ("section", "9"),
            ("subsection", "1"),
        ),
        special=FacetKind.HEADING,
        ordinals=((2, 4), (3, 3)),
        root=None,
    )


def test_prefix_migration_does_not_cross_root_or_duplicate_ordinal() -> None:
    source = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 2),),
        root="supplements",
    )
    destination = LegalAddress(
        path=(("section", "2"),),
        ordinals=((0, 2),),
        root="supplements",
    )
    event = MigrationEvent(
        event_id="mig:test:full-address",
        kind="renumber",
        from_address=source,
        to_address=destination,
        effective="2024-01-01",
    )

    assert current_address_with_prefix_migrations_from_events(
        source,
        (event,),
        as_of_date="2024-01-01",
    ) == destination
    assert current_address_with_prefix_migrations_from_events(
        LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 1),),
            root="supplements",
        ),
        (event,),
        as_of_date="2024-01-01",
    ) == LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
        root="supplements",
    )
    assert current_address_with_prefix_migrations_from_events(
        LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 2),),
        ),
        (event,),
        as_of_date="2024-01-01",
    ) == LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 2),),
    )


def test_rekey_collision_order_is_permutation_invariant_for_ordinal_sources() -> None:
    """Display strings must not decide merge order for duplicate occurrences."""

    first = LegalAddress(path=(("section", "1"),), ordinals=((0, 1),))
    second = LegalAddress(path=(("section", "1"),), ordinals=((0, 2),))
    destination = LegalAddress(path=(("section", "2"),), ordinals=((0, 1),))
    timelines = {
        first: ProvisionTimeline(
            address=first,
            versions=(
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted="2000-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1", text="first"),
                ),
            ),
        ),
        second: ProvisionTimeline(
            address=second,
            versions=(
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted="2000-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1", text="second"),
                ),
            ),
        ),
    }
    events = (
        MigrationEvent(
            event_id="mig:test:ordinal-first",
            kind="move",
            from_address=first,
            to_address=destination,
            effective="2010-01-01",
        ),
        MigrationEvent(
            event_id="mig:test:ordinal-second",
            kind="move",
            from_address=second,
            to_address=destination,
            effective="2010-01-01",
        ),
    )

    def rekeyed(input_timelines: dict[LegalAddress, ProvisionTimeline]) -> tuple[str, ...]:
        result = rekey_timelines_with_migration_events(
            input_timelines,
            events,
            as_of_date="2020-01-01",
            current_address_with_prefix_migrations_fn=(
                lambda address, migration_events, as_of_date: (
                    current_address_from_migration_events(
                        address,
                        migration_events,
                        as_of_date=as_of_date,
                        address_prefix_matches=lambda candidate, prefix: candidate.has_path_prefix(prefix),
                    )
                )
            ),
            address_prefix_matches=lambda candidate, prefix: candidate.has_path_prefix(prefix),
        )
        return tuple(version.content.text for version in result[destination].versions if version.content is not None)

    forward = rekeyed(dict(timelines.items()))
    reverse = rekeyed(dict(reversed(tuple(timelines.items()))))

    assert forward == reverse == ("first", "second")


def test_rekey_timelines_uses_frontend_renumber_source_prefilter_for_native_split() -> None:
    address = _address("9")
    event = MigrationEvent(
        event_id="mig:test:unrelated",
        kind="renumber",
        from_address=_address("1"),
        to_address=_address("2"),
        effective="2020-01-01",
    )
    timeline = ProvisionTimeline(
        address=address,
        versions=[
            ProvisionVersion(
                effective="2000-01-01",
                enacted="2000-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="9", text="nine"),
            )
        ],
    )
    prefilter_calls = 0

    def identity_resolver(
        original: LegalAddress,
        _events: tuple[MigrationEvent, ...],
        _as_of_date: str,
    ) -> LegalAddress:
        return original

    def prefix_match_should_not_run(_address: LegalAddress, _prefix: LegalAddress) -> bool:
        raise AssertionError("native split should trust the frontend prefilter miss")

    def renumber_source_prefix_may_match(_address: LegalAddress) -> bool:
        nonlocal prefilter_calls
        prefilter_calls += 1
        return False

    rekeyed = rekey_timelines_with_migration_events(
        {address: timeline},
        (event,),
        as_of_date="2021-01-01",
        current_address_with_prefix_migrations_fn=identity_resolver,
        address_prefix_matches=prefix_match_should_not_run,
        renumber_source_prefix_may_match_fn=renumber_source_prefix_may_match,
    )

    assert prefilter_calls == 1
    assert tuple(rekeyed) == (address,)


class TestLineageDagAcyclicity:
    """Undated migration loops can repeat and fail closed.

    A known later return and a same-time swap are finite waves. Reflexive
    edges are ignored: a renumber to self is a benign no-op.
    """

    def test_assert_acyclic_fires_on_two_node_cycle(self) -> None:
        from lawvm.core.timeline_results import LineageCycleError, assert_acyclic

        e1 = MigrationEvent(
            event_id="m1",
            kind="renumber",
            from_address=_address("1"),
            to_address=_address("2"),
            effective="",
        )
        e2 = MigrationEvent(
            event_id="m2",
            kind="renumber",
            from_address=_address("2"),
            to_address=_address("1"),
            effective="",
        )
        with pytest.raises(LineageCycleError) as exc_info:
            assert_acyclic((e1, e2))

        assert len(exc_info.value.cycle_events) == 2
        addresses = frozenset(
            str(a)
            for ev in exc_info.value.cycle_events
            for a in (ev.from_address, ev.to_address)
        )
        assert str(_address("1")) in addresses
        assert str(_address("2")) in addresses

    def test_assert_acyclic_silent_on_dag_chain(self) -> None:
        from lawvm.core.timeline_results import assert_acyclic

        # 1 -> 2 -> 3 is a legitimate renumber line; must NOT fire.
        e1 = MigrationEvent(
            event_id="m1",
            kind="renumber",
            from_address=_address("1"),
            to_address=_address("2"),
            effective="2024-01-01",
        )
        e2 = MigrationEvent(
            event_id="m2",
            kind="renumber",
            from_address=_address("2"),
            to_address=_address("3"),
            effective="2024-01-02",
        )
        assert_acyclic((e1, e2))  # must not raise

    def test_assert_acyclic_keeps_ordinal_distinct_addresses_distinct(self) -> None:
        from lawvm.core.timeline_results import assert_acyclic

        # LegalAddress.__str__ is a display form and intentionally omits
        # ordinal occurrence identity.  These two independent migrations
        # therefore look like 1 -> 2 and 2 -> 1 when rendered, but are a DAG
        # over two distinct ordinal-bearing address pairs.
        section_one_first = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 1),),
        )
        section_two_first = LegalAddress(
            path=(("section", "2"),),
            ordinals=((0, 1),),
        )
        section_two_second = LegalAddress(
            path=(("section", "2"),),
            ordinals=((0, 2),),
        )
        section_one_second = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 2),),
        )
        first = MigrationEvent(
            event_id="m-ordinal-1",
            kind="move",
            from_address=section_one_first,
            to_address=section_two_first,
            effective="2024-01-01",
        )
        second = MigrationEvent(
            event_id="m-ordinal-2",
            kind="move",
            from_address=section_two_second,
            to_address=section_one_second,
            effective="2024-01-02",
        )

        assert_acyclic((first, second))

    def test_assert_acyclic_silent_on_reflexive_event(self) -> None:
        from lawvm.core.timeline_results import assert_acyclic

        # Reflexive (from == to) is a benign identity no-op, not a cycle.
        e = MigrationEvent(
            event_id="m1",
            kind="renumber",
            from_address=_address("1"),
            to_address=_address("1"),
            effective="2024-01-01",
        )
        assert_acyclic((e,))  # must not raise

    def test_assert_acyclic_silent_on_empty(self) -> None:
        from lawvm.core.timeline_results import assert_acyclic

        assert_acyclic(())  # must not raise

    def test_assert_acyclic_fires_on_longer_cycle(self) -> None:
        from lawvm.core.timeline_results import LineageCycleError, assert_acyclic

        # 1 -> 2 -> 3 -> 1 forms a 3-node cycle.
        e1 = MigrationEvent(
            event_id="m1", kind="renumber",
            from_address=_address("1"), to_address=_address("2"),
            effective="",
        )
        e2 = MigrationEvent(
            event_id="m2", kind="renumber",
            from_address=_address("2"), to_address=_address("3"),
            effective="",
        )
        e3 = MigrationEvent(
            event_id="m3", kind="renumber",
            from_address=_address("3"), to_address=_address("1"),
            effective="",
        )
        with pytest.raises(LineageCycleError):
            assert_acyclic((e1, e2, e3))

    def test_materialization_lineage_plan_rejects_cyclic_events(self) -> None:
        """Guard-liveness (§2.9): a cyclic migrationevents bag must be rejected at
        typed-carrier construction (the full production path through
        ``materialize_pit_ex``, since every caller must build a
        ``MaterializationLineagePlan`` first)."""
        from lawvm.core.timeline_results import MaterializationLineagePlan

        e1 = MigrationEvent(
            event_id="m1", kind="renumber",
            from_address=_address("1"), to_address=_address("2"),
            effective="",
        )
        e2 = MigrationEvent(
            event_id="m2", kind="renumber",
            from_address=_address("2"), to_address=_address("1"),
            effective="",
        )
        with pytest.raises(ValueError, match="(?i)cycle|cyclic"):
            MaterializationLineagePlan(
                mode="raw_with_migrations",
                migration_events=(e1, e2),
            )

    def test_materialization_lineage_plan_accepts_dag(self) -> None:
        from lawvm.core.timeline_results import MaterializationLineagePlan

        e1 = MigrationEvent(
            event_id="m1", kind="renumber",
            from_address=_address("1"), to_address=_address("2"),
            effective="2024-01-01",
        )
        e2 = MigrationEvent(
            event_id="m2", kind="renumber",
            from_address=_address("2"), to_address=_address("3"),
            effective="2024-01-02",
        )
        plan = MaterializationLineagePlan(
            mode="raw_with_migrations",
            migration_events=(e1, e2),
        )
        assert plan.migration_events == (e1, e2)
# ---------------------------------------------------------------------------
# LS-11: lineage/migration DAG acyclicity
# ---------------------------------------------------------------------------


def _renumber_event(from_label: str, to_label: str, *, event_id: str = "") -> MigrationEvent:
    return MigrationEvent(
        event_id=event_id or f"mig:test:{from_label}->{to_label}",
        kind="renumber",
        from_address=_address(from_label),
        to_address=_address(to_label),
        effective="2024-01-01",
    )


def test_check_lineage_acyclic_empty_is_acyclic() -> None:
    from lawvm.core.timeline_lineage import check_lineage_acyclic

    result = check_lineage_acyclic(())
    assert result.acyclic is True
    assert result.cycle == ()


def test_check_lineage_acyclic_linear_chain_is_acyclic() -> None:
    from lawvm.core.timeline_lineage import check_lineage_acyclic

    events = (
        _renumber_event("1", "2"),
        _renumber_event("2", "3"),
        _renumber_event("3", "4"),
    )
    assert check_lineage_acyclic(events).acyclic is True


def test_check_lineage_acyclic_self_edge_is_not_a_cycle() -> None:
    from lawvm.core.timeline_lineage import check_lineage_acyclic

    # from == to is an identity no-op the resolvers skip, not a cycle.
    assert check_lineage_acyclic((_renumber_event("1", "1"),)).acyclic is True


def test_check_lineage_acyclic_same_date_swap_is_one_wave() -> None:
    from lawvm.core.timeline_lineage import check_lineage_acyclic

    events = (
        _renumber_event("1", "2"),
        _renumber_event("2", "1"),
    )
    assert check_lineage_acyclic(events).acyclic is True


def test_check_lineage_acyclic_detects_two_node_cycle() -> None:
    from lawvm.core.timeline_lineage import check_lineage_acyclic

    events = (
        dataclasses.replace(_renumber_event("1", "2"), effective=""),
        dataclasses.replace(_renumber_event("2", "1"), effective=""),
    )
    result = check_lineage_acyclic(events)
    assert result.acyclic is False
    # Cycle witness is a closed loop of addresses.
    assert result.cycle[0] == result.cycle[-1]
    assert {str(a) for a in result.cycle} == {str(_address("1")), str(_address("2"))}


def test_check_lineage_acyclic_detects_three_node_cycle() -> None:
    from lawvm.core.timeline_lineage import check_lineage_acyclic

    events = (
        dataclasses.replace(_renumber_event("1", "2"), effective=""),
        dataclasses.replace(_renumber_event("2", "3"), effective=""),
        dataclasses.replace(_renumber_event("3", "1"), effective=""),
    )
    result = check_lineage_acyclic(events)
    assert result.acyclic is False
    assert result.cycle[0] == result.cycle[-1]


def test_check_lineage_acyclic_is_deterministic() -> None:
    from lawvm.core.timeline_lineage import check_lineage_acyclic

    events = (
        dataclasses.replace(_renumber_event("2", "1"), effective=""),
        dataclasses.replace(_renumber_event("1", "2"), effective=""),
    )
    first = check_lineage_acyclic(events)
    second = check_lineage_acyclic(events)
    assert first.cycle == second.cycle


def test_assert_acyclic_passes_on_dag() -> None:
    from lawvm.core.timeline_lineage import assert_acyclic

    assert_acyclic((_renumber_event("1", "2"), _renumber_event("2", "3")))


def test_assert_acyclic_raises_lineage_cycle_error_on_cycle() -> None:
    from lawvm.core.timeline_lineage import LineageCycleError, assert_acyclic

    events = (
        dataclasses.replace(_renumber_event("1", "2"), effective=""),
        dataclasses.replace(_renumber_event("2", "1"), effective=""),
    )
    with pytest.raises(LineageCycleError, match="LINEAGE.CYCLE"):
        assert_acyclic(events)


def test_lineage_acyclicity_result_rejects_inconsistent_state() -> None:
    from lawvm.core.timeline_lineage import LineageAcyclicityResult

    with pytest.raises(ValueError):
        LineageAcyclicityResult(acyclic=True, cycle=(_address("1"),))
    with pytest.raises(ValueError):
        LineageAcyclicityResult(acyclic=False, cycle=())
