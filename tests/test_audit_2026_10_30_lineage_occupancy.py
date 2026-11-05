"""Occupancy and merge-bucket cleanup regressions for lineage segments."""


import pytest

from typing import Literal

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.provenance import MigrationEvent, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline import provision_lineage, select_active_version_ex
from lawvm.core.timeline_addresses import _address_prefix_matches
from lawvm.core.timeline_lineage import (
    MERGE_BUCKET_CLEANUP_UNACCOUNTED_REASON_CODE,
    LineageBranchAmbiguityError,
    LineageSegment,
    MergeBucketCleanupAccount,
    MergeBucketCleanupAccountError,
    MergeBucketCleanupDrop,
    NonMonotoneLineageChainError,
    check_lineage_acyclic,
    current_address_from_migration_events,
    current_address_with_prefix_migrations_from_events,
    lineage_address_chain,
    lineage_segments,
    provision_lineage as core_provision_lineage,
    rekey_timelines_with_migration_events,
)


def _section(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _chapter_section(chapter: str, section: str) -> LegalAddress:
    return LegalAddress(path=(("chapter", chapter), ("section", section)))


def _event(
    event_id: str,
    source: LegalAddress,
    destination: LegalAddress,
    effective: str,
    *,
    source_statute: str = "",
) -> MigrationEvent:
    return MigrationEvent(
        event_id=event_id,
        kind="renumber",
        from_address=source,
        to_address=destination,
        effective=effective,
        source_statute=source_statute,
    )


def _version(
    effective: str,
    text: str,
    *,
    statute_id: str,
    expires: str = "",
    content_hash: str = "",
    applicability: tuple[ScopePredicate, ...] = (),
    operation_sequence: int = 0,
    variant_kind: Literal["permanent", "temporary"] = "permanent",
    snapshot_ownership: str = "unresolved",
    replay_origin: ProvisionWriteOrigin | None = None,
    branch_id: str = "",
) -> ProvisionVersion:
    return ProvisionVersion(
        effective=effective,
        enacted=effective,
        expires=expires,
        variant_kind=variant_kind,
        content=IRNode(kind=IRNodeKind.SECTION, label="5", text=text),
        source=OperationSource(statute_id=statute_id, branch_id=branch_id),
        operation_sequence=operation_sequence,
        applicability=applicability,
        content_hash=content_hash,
        replay_origin=replay_origin,
        snapshot_ownership=snapshot_ownership,
    )


def _chain(
    origin: LegalAddress,
    events: tuple[MigrationEvent, ...],
    *,
    as_of_date: str = "",
) -> tuple[LegalAddress, ...]:
    return lineage_address_chain(
        origin,
        events,
        as_of_date=as_of_date,
        address_prefix_matches=_address_prefix_matches,
    )


def _segments(
    origin: LegalAddress,
    events: tuple[MigrationEvent, ...],
) -> tuple[LegalAddress, ...]:
    return tuple(
        segment.to_address
        for segment in lineage_segments(
            origin,
            events,
            address_prefix_matches=_address_prefix_matches,
        )
    )


def test_later_arrival_does_not_continue_into_an_earlier_move() -> None:
    origin = _section("A")
    middle = _section("B")
    earlier_destination = _section("C")
    earlier = _event("mig:b-to-c", middle, earlier_destination, "2020-01-01", source_statute="2020/1")
    later = _event("mig:a-to-b", origin, middle, "2021-01-01", source_statute="2021/1")
    events = (earlier, later)
    arrived = _version("2021-01-01", "arrived at B", statute_id="2021/1")
    previous = _version("2020-01-01", "previous occupant of C", statute_id="2020/1")
    timelines = {
        middle: ProvisionTimeline(address=middle, versions=(arrived,)),
        earlier_destination: ProvisionTimeline(
            address=earlier_destination,
            versions=(previous,),
        ),
    }

    assert _chain(origin, events) == (origin, middle)
    assert _segments(origin, events) == (origin, middle)
    assert provision_lineage(timelines, origin, migration_events=events) == [arrived]
    assert previous not in provision_lineage(timelines, origin, migration_events=events)


def test_dated_return_is_kept_and_is_not_a_cycle() -> None:
    origin = _section("A")
    other = _section("B")
    departure = _event("mig:a-to-b", origin, other, "2020-01-01", source_statute="2020/1")
    returning = _event("mig:b-to-a", other, origin, "2021-01-01", source_statute="2021/1")
    events = (returning, departure)
    before = _version("2019-01-01", "before the move", statute_id="2019/1")
    away = _version("2020-06-01", "while away", statute_id="2020/1")
    after = _version("2021-06-01", "after the return", statute_id="2021/1")
    timelines = {
        origin: ProvisionTimeline(address=origin, versions=(before, after)),
        other: ProvisionTimeline(address=other, versions=(away,)),
    }

    assert _chain(origin, events) == (origin, other, origin)
    assert _segments(origin, events) == (origin, other, origin)
    assert check_lineage_acyclic(events).acyclic is True
    assert (
        current_address_from_migration_events(
            origin,
            events,
            as_of_date="2022-01-01",
            address_prefix_matches=_address_prefix_matches,
        )
        == origin
    )
    assert (
        current_address_with_prefix_migrations_from_events(
            origin,
            events,
            as_of_date="2022-01-01",
        )
        == origin
    )
    lineage = provision_lineage(timelines, origin, migration_events=events)
    assert lineage == [before, away, after]


def test_same_wave_shift_and_swap_keep_pre_wave_identity() -> None:
    """Same-time edges match the address held before the wave.

    ``lineage_segments`` has no separate same-wave comment. This pins the
    occupancy rule: a shift does not feed its destination into the next
    same-time edge, and a swap does not walk back inside the wave.
    """

    first = _section("A")
    second = _section("B")
    third = _section("C")
    shift = (
        _event("mig:shift-a", first, second, "2020-01-01", source_statute="2020/1"),
        _event("mig:shift-b", second, third, "2020-01-01", source_statute="2020/1"),
    )
    assert _chain(first, shift) == (first, second)
    assert _chain(second, shift) == (second, third)
    assert _segments(first, shift) == (first, second)
    assert check_lineage_acyclic(shift).acyclic is True
    assert (
        current_address_from_migration_events(
            first,
            shift,
            address_prefix_matches=_address_prefix_matches,
        )
        == second
    )
    assert (
        current_address_with_prefix_migrations_from_events(first, shift)
        == second
    )

    swap = (
        _event("mig:swap-b", second, first, "2020-01-01", source_statute="2020/1"),
        _event("mig:swap-a", first, second, "2020-01-01", source_statute="2020/1"),
    )
    assert _chain(first, swap) == (first, second)
    assert _chain(second, swap) == (second, first)
    assert check_lineage_acyclic(swap).acyclic is True
    assert (
        current_address_from_migration_events(
            first,
            swap,
            address_prefix_matches=_address_prefix_matches,
        )
        == second
    )
    assert current_address_with_prefix_migrations_from_events(first, swap) == second
    assert provision_lineage({}, first, migration_events=swap) == []

    later = _event("mig:later", first, second, "2021-01-01")
    earlier = _event("mig:earlier", second, first, "2020-01-01")

    def _regressing(*_args: object, **_kwargs: object) -> tuple[LineageSegment, ...]:
        return (
            LineageSegment(from_address=first, to_address=first),
            LineageSegment(from_address=first, to_address=second, event=later),
            LineageSegment(from_address=second, to_address=first, event=earlier),
        )

    with pytest.raises(NonMonotoneLineageChainError):
        core_provision_lineage(
            {},
            first,
            migration_events=swap,
            lineage_segments_fn=_regressing,
        )


def test_same_time_conflict_is_not_ordered_by_event_id() -> None:
    origin = _section("A")
    left = _section("B")
    right = _section("C")
    low_id = _event(
        "mig:aaa",
        origin,
        left,
        "2020-01-01",
        source_statute="1999/1",
    )
    high_id = _event(
        "mig:zzz",
        origin,
        right,
        "2020-01-01",
        source_statute="2000/1",
    )

    def _raise(events: tuple[MigrationEvent, ...]) -> str:
        with pytest.raises(LineageBranchAmbiguityError) as caught:
            lineage_segments(
                origin,
                events,
                address_prefix_matches=_address_prefix_matches,
            )
        with pytest.raises(LineageBranchAmbiguityError):
            lineage_address_chain(
                origin,
                events,
                address_prefix_matches=_address_prefix_matches,
            )
        with pytest.raises(LineageBranchAmbiguityError):
            provision_lineage({}, origin, migration_events=events)
        return str(caught.value)

    forward = _raise((low_id, high_id))
    reverse = _raise((high_id, low_id))
    assert forward == reverse
    assert str(left) in forward
    assert str(right) in forward


def test_later_events_follow_time_not_event_id() -> None:
    origin = _section("A")
    middle = _section("B")
    final = _section("C")
    early = _event("mig:zzz", origin, middle, "2020-01-01", source_statute="2020/1")
    late = _event("mig:aaa", middle, final, "2021-01-01", source_statute="2021/1")
    assert _chain(origin, (late, early)) == (origin, middle, final)
    assert _chain(origin, (early, late)) == (origin, middle, final)


def test_same_date_chain_is_not_ordered_by_source_statute() -> None:
    """No statute id orders a same-date chain. Both resolvers stop at the first hop."""

    origin = _section("1")
    middle = _section("1a")
    final = _section("1aa")
    events = (
        _event("mig:second", middle, final, "2020-01-01", source_statute="1999/1"),
        _event("mig:first", origin, middle, "2020-01-01", source_statute="2000/1"),
    )
    assert (
        current_address_from_migration_events(
            origin,
            events,
            as_of_date="2020-12-31",
            address_prefix_matches=_address_prefix_matches,
        )
        == middle
    )
    assert (
        current_address_with_prefix_migrations_from_events(
            origin,
            events,
            as_of_date="2020-12-31",
        )
        == middle
    )
    assert _chain(origin, events) == (origin, middle)


def _rekey_pair(
    left: ProvisionVersion,
    right: ProvisionVersion,
    *,
    cleanup,
):
    source = _chapter_section("1", "5")
    destination = _chapter_section("2", "5")
    event = _event("mig:chapter", source, destination, "2020-01-01", source_statute="2020/1")

    def _resolve(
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

    return rekey_timelines_with_migration_events(
        {
            source: ProvisionTimeline(address=source, versions=(left,)),
            destination: ProvisionTimeline(address=destination, versions=(right,)),
        },
        (event,),
        as_of_date="2021-01-01",
        current_address_with_prefix_migrations_fn=_resolve,
        address_prefix_matches=_address_prefix_matches,
        retarget_version_content_fn=lambda version, _address: version,
        merge_bucket_cleanup_fn=cleanup,
    )


def test_cleanup_omission_without_equivalence_does_not_shrink() -> None:
    shared_hash = "sha256:" + ("ab" * 32)
    moved = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        expires="2012-01-01",
        content_hash=shared_hash,
    )
    native = _version(
        "2010-01-01",
        "same words",
        statute_id="2011/1",
        expires="2013-01-01",
        content_hash=shared_hash,
    )

    def _omit(versions: list[ProvisionVersion]) -> MergeBucketCleanupAccount:
        return MergeBucketCleanupAccount(kept=(versions[0],))

    rekeyed = _rekey_pair(moved, native, cleanup=_omit)
    retained = rekeyed[_chapter_section("2", "5")].versions
    assert moved in retained
    assert native in retained
    omitted = [
        item
        for item in rekeyed.rejected_items
        if item.reason_code == MERGE_BUCKET_CLEANUP_UNACCOUNTED_REASON_CODE
    ]
    assert len(omitted) == 1
    assert omitted[0].item.version in retained


def test_equal_text_keeps_unproved_selection_distinctions() -> None:
    shared_hash = "sha256:" + ("ab" * 32)
    territory = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        content_hash=shared_hash,
        applicability=(ScopePredicate(dimension="territory", includes=frozenset({"FI"})),),
    )
    other_territory = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        content_hash=shared_hash,
        applicability=(ScopePredicate(dimension="territory", includes=frozenset({"AX"})),),
    )
    retained = _rekey_pair(territory, other_territory, cleanup=None)[
        _chapter_section("2", "5")
    ].versions
    assert len(retained) == 2
    assert all(
        item.reason_code != "migration_rekey_duplicate_content_hash"
        for item in _rekey_pair(territory, other_territory, cleanup=None).rejected_items
    )

    sequenced = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        content_hash=shared_hash,
        operation_sequence=2,
    )
    originated = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        content_hash=shared_hash,
        replay_origin=ProvisionWriteOrigin(
            op_id="op-1",
            action=StructuralAction.REPLACE,
            original_target=_chapter_section("1", "5"),
            landed_target=_chapter_section("1", "5"),
        ),
    )
    owned = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        content_hash=shared_hash,
        snapshot_ownership="node_only",
    )
    temporary = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        expires="2012-01-01",
        content_hash=shared_hash,
        variant_kind="temporary",
    )
    branched = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        content_hash=shared_hash,
        branch_id="proposal-1",
    )
    base = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        content_hash=shared_hash,
    )
    for other in (sequenced, originated, owned, temporary, branched):
        pair = _rekey_pair(base, other, cleanup=None)
        assert len(pair[_chapter_section("2", "5")].versions) == 2
    # Temporary carries an expiry the base does not, which was already part
    # of the old key. The variant itself must also survive when the expiry
    # matches and only temporary/permanent status differs.
    same_expiry = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        expires="2012-01-01",
        content_hash=shared_hash,
        variant_kind="permanent",
    )
    pair = _rekey_pair(same_expiry, temporary, cleanup=None)
    assert len(pair[_chapter_section("2", "5")].versions) == 2
    duplicate = _rekey_pair(base, base, cleanup=None)
    assert len(duplicate[_chapter_section("2", "5")].versions) == 1
    assert any(
        item.reason_code == "migration_rekey_duplicate_content_hash"
        for item in duplicate.rejected_items
    )


def test_equal_text_with_different_source_stays_distinct_without_a_rule() -> None:
    shared_hash = "sha256:" + ("cd" * 32)
    moved = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        content_hash=shared_hash,
    )
    native = _version(
        "2010-01-01",
        "same words",
        statute_id="2011/1",
        content_hash=shared_hash,
    )
    rekeyed = _rekey_pair(moved, native, cleanup=None)
    retained = rekeyed[_chapter_section("2", "5")].versions
    assert [version.source.statute_id for version in retained if version.source is not None] == [
        "2010/1",
        "2011/1",
    ]


def test_named_equivalence_rule_can_drop_equal_text() -> None:
    shared_hash = "sha256:" + ("ef" * 32)
    moved = _version(
        "2010-01-01",
        "same words",
        statute_id="2010/1",
        expires="2012-01-01",
        content_hash=shared_hash,
    )
    native = _version(
        "2010-01-01",
        "same words",
        statute_id="2011/1",
        expires="2013-01-01",
        content_hash=shared_hash,
    )

    def _equate(versions: list[ProvisionVersion]) -> MergeBucketCleanupAccount:
        return MergeBucketCleanupAccount(
            kept=(versions[0],),
            dropped=(
                MergeBucketCleanupDrop(
                    version=versions[1],
                    equivalent_to=versions[0],
                    equivalence_rule_id="core.timeline.same_provision_text_v1",
                    reason="caller witnessed these rows as one provision",
                ),
            ),
        )

    rekeyed = _rekey_pair(moved, native, cleanup=_equate)
    retained = rekeyed[_chapter_section("2", "5")].versions
    assert len(retained) == 1
    dropped = [
        item
        for item in rekeyed.rejected_items
        if item.reason_code == "core.timeline.same_provision_text_v1"
    ]
    assert len(dropped) == 1
    assert dropped[0].item.version is not retained[0]
    assert dropped[0].reason == "caller witnessed these rows as one provision"


def test_cleanup_account_rejects_a_version_it_did_not_receive() -> None:
    shared_hash = "sha256:" + ("11" * 32)
    moved = _version("2010-01-01", "one", statute_id="2010/1", content_hash=shared_hash)
    native = _version(
        "2010-01-01",
        "two",
        statute_id="2011/1",
        expires="2014-01-01",
        content_hash="other-hash",
    )
    stranger = _version("2010-01-01", "stranger", statute_id="2012/1", content_hash="nope")

    def _invent(versions: list[ProvisionVersion]) -> MergeBucketCleanupAccount:
        return MergeBucketCleanupAccount(kept=(*versions, stranger))

    with pytest.raises(MergeBucketCleanupAccountError):
        _rekey_pair(moved, native, cleanup=_invent)


def _rekey_default_chapter_pair(
    left: ProvisionVersion,
    right: ProvisionVersion,
):
    """Merge one moved row into a native row with production retarget."""

    source = _chapter_section("1", "5")
    destination = _chapter_section("2", "5")
    event = _event("mig:chapter-structure", source, destination, "2020-01-01", source_statute="2020/1")

    def _resolve(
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

    return rekey_timelines_with_migration_events(
        {
            source: ProvisionTimeline(address=source, versions=(left,)),
            destination: ProvisionTimeline(address=destination, versions=(right,)),
        },
        (event,),
        as_of_date="2021-01-01",
        current_address_with_prefix_migrations_fn=_resolve,
        address_prefix_matches=_address_prefix_matches,
    )


def test_rekey_keeps_same_flat_text_when_child_structure_differs() -> None:
    """Flattened text is not the content component of a rekey merge."""

    subsections = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="A"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="B"),
        ),
    )
    paragraphs = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="A"),
            IRNode(kind=IRNodeKind.PARAGRAPH, label="b", text="B"),
        ),
    )
    flat_hash = irnode_content_hash(subsections)
    assert flat_hash == irnode_content_hash(paragraphs)
    source = OperationSource(statute_id="2010/1", effective="2010-01-01")
    moved = ProvisionVersion(
        effective="2010-01-01",
        enacted="2010-01-01",
        content=subsections,
        source=source,
        content_hash=flat_hash,
    )
    native = ProvisionVersion(
        effective="2010-01-01",
        enacted="2010-01-01",
        content=paragraphs,
        source=source,
        content_hash=flat_hash,
    )
    rekeyed = _rekey_default_chapter_pair(moved, native)
    retained = rekeyed[_chapter_section("2", "5")].versions
    assert len(retained) == 2
    assert all(
        item.reason_code != "migration_rekey_duplicate_content_hash"
        for item in rekeyed.rejected_items
    )
    selection = select_active_version_ex(
        rekeyed[_chapter_section("2", "5")],
        "2011-01-01",
    )
    assert selection.selection_status == "ambiguous_equal_rank"

    different_text = ProvisionVersion(
        effective="2010-01-01",
        enacted="2010-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="5", text="beta"),
        source=source,
        content_hash=flat_hash,
    )
    text_conflict = _rekey_default_chapter_pair(moved, different_text)
    assert len(text_conflict[_chapter_section("2", "5")].versions) == 2
    assert select_active_version_ex(
        text_conflict[_chapter_section("2", "5")],
        "2011-01-01",
    ).selection_status == "ambiguous_equal_rank"

    duplicate = ProvisionVersion(
        effective="2010-01-01",
        enacted="2010-01-01",
        content=subsections,
        source=source,
        content_hash=flat_hash,
    )
    coalesced = _rekey_default_chapter_pair(moved, duplicate)
    assert len(coalesced[_chapter_section("2", "5")].versions) == 1
    assert any(
        item.reason_code == "migration_rekey_duplicate_content_hash"
        for item in coalesced.rejected_items
    )
    assert select_active_version_ex(
        coalesced[_chapter_section("2", "5")],
        "2011-01-01",
    ).selection_status == "selected"


def test_rekey_preserves_corrected_source_revision_for_selector_conflict() -> None:
    """``corrected_by`` is provenance the selector compares, not duplicate text.

    Both revisions survive rekey. The selector then withholds the equal-rank
    conflict instead of selecting the uncorrected row. An identical corrected
    revision still coalesces, and the selected provenance is that revision.
    """
    content = IRNode(kind=IRNodeKind.SECTION, label="5", text="same words")
    shared_hash = irnode_content_hash(content)
    destination = _chapter_section("2", "5")

    def _corrected(corrected_by: str) -> ProvisionVersion:
        return ProvisionVersion(
            effective="2010-01-01",
            enacted="2010-01-01",
            content=content,
            source=OperationSource(statute_id="2010/1", corrected_by=corrected_by),
            content_hash=shared_hash,
        )

    uncorrected = _corrected("")
    corrected = _corrected("corr/1")
    for moved, native in ((uncorrected, corrected), (corrected, uncorrected)):
        rekeyed = _rekey_default_chapter_pair(moved, native)
        retained = rekeyed[destination].versions
        assert len(retained) == 2
        assert {version.source.corrected_by for version in retained if version.source is not None} == {
            "",
            "corr/1",
        }
        assert all(
            item.reason_code != "migration_rekey_duplicate_content_hash"
            for item in rekeyed.rejected_items
        )
        selection = select_active_version_ex(rekeyed[destination], "2011-01-01")
        assert selection.selection_status == "ambiguous_equal_rank"
        assert selection.version is None
        assert [conflict.conflict_kind for conflict in selection.precedence_conflicts] == [
            "same_source_equal_rank"
        ]
        provenances = {
            state.source.corrected_by
            for conflict in selection.precedence_conflicts
            for state in conflict.candidate_states
            if state.source is not None
        }
        assert provenances == {"", "corr/1"}

    coalesced = _rekey_default_chapter_pair(corrected, corrected)
    assert len(coalesced[destination].versions) == 1
    assert any(
        item.reason_code == "migration_rekey_duplicate_content_hash"
        for item in coalesced.rejected_items
    )
    selected = select_active_version_ex(coalesced[destination], "2011-01-01")
    assert selected.selection_status == "selected"
    assert selected.version is not None
    assert selected.version.source is not None
    assert selected.version.source.corrected_by == "corr/1"
    assert selected.version.content is not None
    assert selected.version.content.text == "same words"


def test_cleanup_callback_must_return_an_account() -> None:
    moved = _version("2010-01-01", "one", statute_id="2010/1", content_hash="hash-a")
    native = _version(
        "2010-01-01",
        "two",
        statute_id="2011/1",
        expires="2014-01-01",
        content_hash="hash-b",
    )

    def _bare_list(versions: list[ProvisionVersion]) -> list[ProvisionVersion]:
        return versions[:1]

    with pytest.raises(TypeError, match="MergeBucketCleanupAccount"):
        _rekey_pair(moved, native, cleanup=_bare_list)
