"""Universe-accounting protocol (Pro 2026-08-21e Wave B1 / P0 §1)."""

import pytest

from lawvm.core.stage_result import (
    CoverageAssertionState,
    asserted_complete_coverage,
    blocked_coverage,
)
from lawvm.core.universe_accounting import (
    EnumerationPolicy,
    EnumerationTermination,
    UniverseComparisonDisposition,
    UniverseDeclaration,
    UniverseRejectedRegion,
    compare_universe_enumerations,
    declare_universe,
    enumerate_universe,
    producer_declared_partition_receipt,
)
from lawvm.substrate.roots import leaf_hash


def _source_unit_declaration(*, subject: str = "bundle-1") -> UniverseDeclaration:
    return declare_universe(
        subject_id=f"test.universe:{subject}",
        input_root=leaf_hash("lawvm.test.universe.input", {"subject": subject}),
        population_kind="source_units",
        enumeration_policy=EnumerationPolicy.INDEPENDENT_SCAN,
        enumerator_implementation="tests.test_universe_accounting",
        item_id_root="lawvm.test.source_unit.v1",
    )


def test_declaration_id_stable_and_field_sensitive() -> None:
    a = _source_unit_declaration(subject="a")
    b = _source_unit_declaration(subject="b")
    assert a.declaration_id() == a.declaration_id()
    assert a.declaration_id() != b.declaration_id()


def test_delete_one_source_unit_changes_universe_root_or_blocks() -> None:
    """Strongest falsifier: omit one unit before enumeration completes."""
    declaration = _source_unit_declaration()
    members = ("su-1", "su-2", "su-3")
    full = enumerate_universe(declaration, discovered_members=members)
    omitted = enumerate_universe(declaration, discovered_members=members[:-1])
    assert full.universe_identity() != omitted.universe_identity()
    assert full.receipt_root() != omitted.receipt_root()

    complete = asserted_complete_coverage(
        receipt=full, unit="source_units", total=3, owned=3
    )
    after_delete = asserted_complete_coverage(
        receipt=omitted, unit="source_units", total=2, owned=2
    )
    assert complete.is_clean() is True
    assert after_delete.is_clean() is True
    assert complete.universe_identity != after_delete.universe_identity
    assert complete.universe_enumeration_root != after_delete.universe_enumeration_root

    unread = enumerate_universe(
        declaration,
        discovered_members=members[:-1],
        rejected_regions=(
            UniverseRejectedRegion(region_id="su-3", reason="unreadable_source_unit"),
        ),
        termination_status=EnumerationTermination.BLOCKED,
    )
    blocked = blocked_coverage(
        receipt=unread,
        unit="source_units",
        total=3,
        owned=2,
        residual=1,
    )
    assert blocked.assertion_state is CoverageAssertionState.BLOCKED
    assert blocked.is_clean() is False
    with pytest.raises(ValueError, match="COMPLETE"):
        asserted_complete_coverage(
            receipt=unread, unit="source_units", total=2, owned=2
        )


def test_universe_comparison_detects_deleted_member() -> None:
    declaration = _source_unit_declaration()
    producer = enumerate_universe(
        declaration, discovered_members=("su-1", "su-2", "su-3")
    )
    comparison = enumerate_universe(
        declaration,
        discovered_members=("su-1", "su-2"),
    )
    result = compare_universe_enumerations(
        producer,
        comparison,
        comparison_kind="independent_scan",
    )
    assert result.disposition is UniverseComparisonDisposition.DIVERGED
    assert result.only_in_producer == ("su-3",)
    assert result.only_in_comparison == ()


def test_universe_comparison_agrees_on_same_set() -> None:
    declaration = _source_unit_declaration()
    members = ("su-1", "su-2")
    producer = enumerate_universe(declaration, discovered_members=members)
    other_decl = declare_universe(
        subject_id="test.universe:alt-enumerator",
        input_root=leaf_hash("lawvm.test.universe.input", {"subject": "alt"}),
        population_kind="source_units",
        enumeration_policy=EnumerationPolicy.EXTERNAL_MANIFEST,
        enumerator_implementation="tests.test_universe_accounting.manifest",
        item_id_root="lawvm.test.source_unit.v1",
    )
    comparison = enumerate_universe(other_decl, discovered_members=members)
    result = compare_universe_enumerations(
        producer, comparison, comparison_kind="external_manifest"
    )
    assert result.disposition is UniverseComparisonDisposition.AGREED


def test_producer_declared_partition_receipt_backs_legacy_complete() -> None:
    receipt = producer_declared_partition_receipt("tokens")
    assert receipt.supports_asserted_complete()
    assert receipt.declaration.enumeration_policy is EnumerationPolicy.PRODUCER_DECLARED
    cert = asserted_complete_coverage(
        receipt=receipt, unit="tokens", total=4, owned=4
    )
    assert cert.universe_enumeration_root == receipt.receipt_root()
    assert cert.is_clean() is True


def test_complete_receipt_rejects_nonempty_rejected_regions() -> None:
    declaration = _source_unit_declaration()
    with pytest.raises(ValueError, match="rejected_regions"):
        enumerate_universe(
            declaration,
            discovered_members=("su-1",),
            rejected_regions=(
                UniverseRejectedRegion(region_id="x", reason="bad"),
            ),
            termination_status=EnumerationTermination.COMPLETE,
        )
