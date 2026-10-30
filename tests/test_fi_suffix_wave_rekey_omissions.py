"""Suffix-wave rekey receipts every version the projector leaves out."""

from lawvm.core.compile_result import SourcePathology
from lawvm.core.filter_result import RejectedItem
from lawvm.core.ir import IRNode, LegalAddress, OperationSource, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.provenance import MigrationEvent
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_lineage import MigrationRekeySkip, RekeyedTimelines
from lawvm.finland.replay_products import (
    FINLAND_SUFFIX_WAVE_REKEY_CONTENTLESS_SHADOWED,
    FINLAND_SUFFIX_WAVE_REKEY_DUPLICATE_CONTENT_HASH,
    _rekey_timelines_with_migration_events,
)


def _address(label: int) -> LegalAddress:
    return LegalAddress(
        path=(
            ("section", "1"),
            ("subsection", "1"),
            ("paragraph", str(label)),
        )
    )


def _node(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.PARAGRAPH, label=label, text=text)


def _version(
    *,
    label: str,
    text: str | None,
    effective: str,
    sequence: int,
    statute_id: str,
    content_hash: str | None = None,
) -> ProvisionVersion:
    content = None if text is None else _node(label, text)
    return ProvisionVersion(
        effective=effective,
        enacted=effective,
        content=content,
        source=OperationSource(statute_id=statute_id, effective=effective),
        operation_sequence=sequence,
        content_hash=irnode_content_hash(content) if content_hash is None else content_hash,
    )


def test_suffix_wave_rekey_records_each_omitted_version() -> None:
    """A pre-wave owner wave keeps substantive text and receipts every omission.

    The production rekey entry must record one rejected item for the shadowed
    tombstone, one for the moved duplicate key, and one for the owner-version
    duplicate key. The substantive copies stay in the accepted map.
    """

    source = _address(2)
    destination = _address(3)
    shifted = _version(
        label="2",
        text="shifted",
        effective="2018-01-01",
        sequence=0,
        statute_id="base",
    )
    moved_duplicate = _version(
        label="2",
        text="kept-source",
        effective="2019-01-01",
        sequence=0,
        statute_id="base",
    )
    inserted = _version(
        label="2",
        text="inserted",
        effective="2020-01-01",
        sequence=1,
        statute_id="wave",
    )
    kept_source = _version(
        label="3",
        text="kept-source",
        effective="2019-01-01",
        sequence=0,
        statute_id="dest",
    )
    occupant = _version(
        label="3",
        text="occupant",
        effective="2020-01-01",
        sequence=1,
        statute_id="wave",
    )
    shadowed_tombstone = _version(
        label="3",
        text=None,
        effective="2020-01-01",
        sequence=1,
        statute_id="wave",
        content_hash="shadowed-tombstone",
    )
    unshadowed_tombstone = _version(
        label="3",
        text=None,
        effective="2017-01-01",
        sequence=0,
        statute_id="base",
        content_hash="unshadowed-tombstone",
    )
    timelines = {
        source: ProvisionTimeline(
            address=source,
            versions=(shifted, moved_duplicate, inserted),
        ),
        destination: ProvisionTimeline(
            address=destination,
            versions=(unshadowed_tombstone, kept_source, occupant, shadowed_tombstone),
        ),
    }
    event = MigrationEvent(
        event_id="wave:2->3",
        kind="renumber",
        from_address=source,
        to_address=destination,
        effective="2020-01-01",
        source_statute="wave",
        witness=SourcePathology(
            code="FI_ITEM_INSERT_SUFFIX_RENUMBER",
            message="ordered-list suffix migration",
            detail={
                "recovery_kind": RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER,
                "owner_op_id": "wave",
                "owner_operation_sequence": 1,
            },
        ),
    )

    rekeyed = _rekey_timelines_with_migration_events(
        timelines,
        (event,),
        as_of="2025-01-01",
    )

    assert isinstance(rekeyed, RekeyedTimelines)
    assert set(rekeyed) == {source, destination}
    source_texts = [
        version.content.text if version.content is not None else None for version in rekeyed[source].versions
    ]
    destination_texts = [
        version.content.text if version.content is not None else None for version in rekeyed[destination].versions
    ]
    assert source_texts == ["inserted"]
    assert destination_texts == [None, "kept-source", "occupant", "shifted"]
    assert shadowed_tombstone not in rekeyed[destination].versions
    assert unshadowed_tombstone in rekeyed[destination].versions
    assert kept_source in rekeyed[destination].versions
    assert occupant in rekeyed[destination].versions
    assert inserted in rekeyed[source].versions

    rejected = rekeyed.rejected_items
    assert all(isinstance(item, RejectedItem) for item in rejected)
    assert all(isinstance(item.item, MigrationRekeySkip) for item in rejected)
    assert [item.reason_code for item in rejected] == [
        FINLAND_SUFFIX_WAVE_REKEY_DUPLICATE_CONTENT_HASH,
        FINLAND_SUFFIX_WAVE_REKEY_CONTENTLESS_SHADOWED,
        FINLAND_SUFFIX_WAVE_REKEY_DUPLICATE_CONTENT_HASH,
    ]
    assert FINLAND_SUFFIX_WAVE_REKEY_CONTENTLESS_SHADOWED != "migration_rekey_contentless_shadowed"
    assert FINLAND_SUFFIX_WAVE_REKEY_DUPLICATE_CONTENT_HASH != "migration_rekey_duplicate_content_hash"
    move_skip, shadow_skip, owner_skip = rejected
    assert move_skip.item.version is not None
    assert move_skip.item.version.content is not None
    assert move_skip.item.version.content.text == "kept-source"
    assert move_skip.item.source_address == source
    assert move_skip.item.migrated_address == destination
    assert move_skip.item.version not in rekeyed[destination].versions
    assert shadow_skip.item.version is shadowed_tombstone
    assert shadow_skip.item.version.content is None
    assert shadow_skip.item.source_address == destination
    assert shadow_skip.item.migrated_address == destination
    assert shadowed_tombstone not in rekeyed[source].versions
    assert owner_skip.item.version is inserted
    assert owner_skip.item.source_address == source
    assert owner_skip.item.migrated_address == source
    assert inserted in rekeyed[source].versions
