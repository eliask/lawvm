"""Receipt identity, coverage occurrence, and totality binding.

Synthetic calls through the production hash, coverage, and totality
functions. They do not replay a frontend.
"""

import pytest

from lawvm.core.apply_seam import (
    ApplyProfile,
    MaterializeResult,
    _coverage_delta_for_op,
    _synthesize_receipt,
)
from lawvm.core.coverage import CoverageClaim, CoverageUnit
from lawvm.core.coverage_totality import (
    COVERAGE_UNIT_UNCLASSIFIED,
    admitted_coverage_occurrence_id,
    assert_coverage_totality,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.core.receipt_totality import ReceiptLedgerEntry, check_receipt_totality
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import AmbiguousLookupError, receipt_from_diff
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=children)


def _profile() -> ApplyProfile[IRNode]:
    def _materializer(before: IRNode, _op: LegalOperation) -> MaterializeResult[IRNode]:
        return MaterializeResult(new_state=before, applied=False)

    return ApplyProfile(jurisdiction="syn", materializer=_materializer, emit_coverage=True)


def _replace(path: tuple[tuple[str, str], ...], op_id: str = "op") -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=path),
        payload=IRNode(kind=IRNodeKind.SECTION, label=path[-1][1], text="payload"),
        source=OperationSource(statute_id="act/2026", effective="2026-01-01"),
    )


def _receipt(op_id: str, path: tuple[tuple[str, str], ...] = (("section", "1"),)) -> WriteReceipt:
    return WriteReceipt(
        op_id=op_id,
        helper="test",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        replaced_paths=(path,),
    )


def test_normalized_sibling_does_not_supply_the_changed_hash() -> None:
    keep = _section("1", "KEEP")
    before_changed = _section("1.", "OLD")
    after_changed = _section("1.", "NEW")
    before = _body(keep, before_changed)
    after = _body(keep, after_changed)
    diff_path = (("section", "1."),)
    assert diff_ir_paths_identity_pruned(before, after) == (diff_path,)

    receipt = receipt_from_diff(
        before,
        after,
        op_id="dot",
        helper="test",
        action="replace",
        bound_target_path=diff_path,
    )
    synthesized = _synthesize_receipt(
        before,
        after,
        _replace(diff_path, "dot"),
        profile=_profile(),
        observed_paths=(diff_path,),
    )
    assert synthesized is not None
    address = receipt_address_string(diff_path)
    keep_hash = structural_subtree_hash(keep)
    for produced in (receipt, synthesized):
        assert produced.pre_hashes[address] == structural_subtree_hash(before_changed)
        assert produced.post_hashes[address] == structural_subtree_hash(after_changed)
        assert produced.pre_hashes[address] != keep_hash
        assert produced.post_hashes[address] != keep_hash


def test_raw_unique_normalization_collision_succeeds_and_duplicates_fail() -> None:
    keep = _section("1", "KEEP")
    before = _body(keep, _section("1.", "OLD"))
    after = _body(keep, _section("1.", "NEW"))
    path = (("section", "1."),)
    receipt = receipt_from_diff(
        before,
        after,
        op_id="raw-unique",
        helper="test",
        action="replace",
        bound_target_path=path,
    )
    assert receipt.pre_hashes[receipt_address_string(path)] == structural_subtree_hash(
        before.children[1]
    )

    duplicate_before = _body(_section("1.", "A"), _section("1.", "B"))
    duplicate_after = _body(_section("1.", "A"), _section("1.", "C"))
    with pytest.raises(AmbiguousLookupError, match="not a unique raw occurrence"):
        receipt_from_diff(
            duplicate_before,
            duplicate_after,
            op_id="duplicate",
            helper="test",
            action="replace",
            bound_target_path=path,
            observed_paths=(path,),
        )
    with pytest.raises(AmbiguousLookupError, match="not a unique raw occurrence"):
        _synthesize_receipt(
            duplicate_before,
            duplicate_after,
            _replace(path, "duplicate"),
            profile=_profile(),
            observed_paths=(path,),
        )


def test_scoped_chapter_section_does_not_cover_the_other_chapter() -> None:
    chapter_1 = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    chapter_2 = LegalAddress(path=(("chapter", "2"), ("section", "1")))
    op = _replace(chapter_1.path, "ch1")
    delta = _coverage_delta_for_op(op, profile=_profile())
    assert len(delta.claims) == 1
    claim = delta.claims[0]
    assert claim.target == chapter_1
    occurrence_1 = admitted_coverage_occurrence_id(chapter_1)
    occurrence_2 = admitted_coverage_occurrence_id(chapter_2)
    assert claim.covered_unit_ids == frozenset({occurrence_1})
    assert occurrence_2 not in claim.covered_unit_ids
    assert "section_1" not in claim.covered_unit_ids

    def _unit(unit_id: str, parent: str) -> CoverageUnit:
        return CoverageUnit(
            unit_id=unit_id,
            kind="section",
            observed_label="1",
            parent_label=parent,
            payload_ref=None,
        )

    units = [
        _unit(occurrence_1, "1"),
        _unit(occurrence_2, "2"),
        _unit("section_1", "2"),
    ]
    observations, _report = assert_coverage_totality(
        units,
        [op],
        units,
        list(delta.claims),
        classify=lambda _unit: None,
    )
    uncovered = {
        observation.detail["unit_id"]
        for observation in observations
        if observation.kind == COVERAGE_UNIT_UNCLASSIFIED
    }
    assert occurrence_1 not in uncovered
    assert uncovered == {occurrence_2, "section_1"}

    broad = CoverageClaim(
        claim_kind="broad",
        target=chapter_1,
        covered_unit_ids=frozenset({occurrence_1, occurrence_2}),
    )
    broad_observations, _broad_report = assert_coverage_totality(
        units[:2],
        [op],
        units[:2],
        [broad],
        classify=lambda _unit: None,
    )
    assert broad_observations == ()


def test_receipt_for_op_a_attached_to_attempt_b_is_not_total() -> None:
    receipt = _receipt("A")
    report = check_receipt_totality(
        (
            ReceiptLedgerEntry(
                op_id="B",
                attempt_key="attempt-B",
                landed=True,
                receipt=receipt,
                observed_changed_paths=receipt.declared_footprint,
            ),
        ),
        receipts_expected=True,
    )
    assert report.is_total is False
    assert report.unbound_receipt_op_ids == ("B",)
    assert report.findings[0].detail["arm"] == "unbound_receipt"


def test_reused_receipt_object_is_not_a_bijection_but_op_ids_may_repeat() -> None:
    shared = _receipt("legacy")
    reused = check_receipt_totality(
        (
            ReceiptLedgerEntry(
                op_id="legacy",
                attempt_key="attempt-1",
                landed=True,
                receipt=shared,
                observed_changed_paths=shared.declared_footprint,
            ),
            ReceiptLedgerEntry(
                op_id="legacy",
                attempt_key="attempt-2",
                landed=True,
                receipt=shared,
                observed_changed_paths=shared.declared_footprint,
            ),
        ),
        receipts_expected=True,
    )
    assert reused.is_total is False
    assert "attempt-2" in reused.reused_receipt_keys
    assert any(finding.detail["arm"] == "reused_receipt" for finding in reused.findings)

    distinct = check_receipt_totality(
        (
            ReceiptLedgerEntry(
                op_id="legacy",
                attempt_key="attempt-1",
                landed=True,
                receipt=_receipt("legacy"),
                observed_changed_paths=_receipt("legacy").declared_footprint,
            ),
            ReceiptLedgerEntry(
                op_id="legacy",
                attempt_key="attempt-2",
                landed=True,
                receipt=_receipt("legacy"),
                observed_changed_paths=_receipt("legacy").declared_footprint,
            ),
        ),
        receipts_expected=True,
    )
    assert distinct.is_total is True
    assert distinct.footprint_verified is True


def test_missing_observation_is_not_footprint_verified() -> None:
    receipt = _receipt("A")
    report = check_receipt_totality(
        (ReceiptLedgerEntry(op_id="A", landed=True, receipt=receipt),),
        receipts_expected=True,
    )
    assert report.is_total is True
    assert report.footprint_verified is False
    assert report.account_violated is True
    assert report.footprint_mismatch_op_ids == ()
    assert report.footprint_unobserved_op_ids == ("A",)
    assert report.findings == ()
