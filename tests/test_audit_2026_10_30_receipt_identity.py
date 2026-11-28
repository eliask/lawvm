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
from lawvm.core.tree_ops import (
    AmbiguousLookupError,
    MissingPathError,
    receipt_from_diff,
    replace_at_witnessed,
    resolve,
    resolve_unique_raw_occurrence,
)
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


def _hcontainer(eid: str, *children: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.HCONTAINER,
        label="",
        attrs={"eId": eid},
        children=children,
    )


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, label="", text=text)


def _deep_section(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(_content(text),),
            ),
        ),
    )


def _anonymous_wrapper_body(other_text: str, changed_text: str) -> IRNode:
    return _body(
        _hcontainer("preface", _deep_section("1", other_text)),
        _hcontainer("main", _deep_section("3", changed_text)),
    )


_ANONYMOUS_CONTENT_PATH = (
    ("hcontainer", ""),
    ("section", "3"),
    ("subsection", "1"),
    ("content", ""),
)


def test_unique_suffix_under_duplicate_hcontainer_names_one_occurrence() -> None:
    before = _anonymous_wrapper_body("OTHER", "OLD")
    after = _anonymous_wrapper_body("OTHER", "NEW")
    assert diff_ir_paths_identity_pruned(before, after) == (_ANONYMOUS_CONTENT_PATH,)
    old_content = before.children[1].children[0].children[0].children[0]
    new_content = after.children[1].children[0].children[0].children[0]
    other_content = before.children[0].children[0].children[0].children[0]
    assert resolve_unique_raw_occurrence(before, _ANONYMOUS_CONTENT_PATH) is old_content
    assert resolve(before, _ANONYMOUS_CONTENT_PATH) is old_content

    outcome = replace_at_witnessed(
        before,
        (("hcontainer", ""), ("section", "3")),
        _deep_section("3", "NEW"),
        op_id="wrapped-section",
    )
    address = receipt_address_string(_ANONYMOUS_CONTENT_PATH)
    assert outcome.audit.audit_status == "clean"
    assert outcome.receipt.pre_hashes[address] == structural_subtree_hash(old_content)
    assert outcome.receipt.post_hashes[address] == structural_subtree_hash(new_content)
    assert outcome.receipt.pre_hashes[address] != structural_subtree_hash(other_content)

    synthesized = _synthesize_receipt(
        before,
        after,
        _replace(_ANONYMOUS_CONTENT_PATH, "wrapped-section"),
        profile=_profile(),
        observed_paths=(_ANONYMOUS_CONTENT_PATH,),
    )
    assert synthesized is not None
    assert synthesized.pre_hashes[address] == structural_subtree_hash(old_content)
    assert synthesized.post_hashes[address] == structural_subtree_hash(new_content)


def _colliding_sections(eid: str) -> IRNode:
    return _hcontainer(eid, _section("3", "LEFT"), _section("3.", "RIGHT"))


def _unrelated_section(eid: str) -> IRNode:
    return _hcontainer(eid, _section("1", "OTHER"))


def _wrapper_snapshot(
    tree: IRNode,
) -> tuple[tuple[str, tuple[tuple[str | None, str], ...]], ...]:
    return tuple(
        (
            str(child.attrs["eId"]),
            tuple((section.label, section.text) for section in child.children),
        )
        for child in tree.children
    )


def test_selected_anonymous_wrapper_binds_its_complete_raw_exact_walk() -> None:
    path = (("hcontainer", ""), ("section", "3"))
    replacement = _section("3", "NEW")
    only = _body(_colliding_sections("target"))
    first = _body(_colliding_sections("target"), _unrelated_section("other"))
    later = _body(_unrelated_section("other"), _colliding_sections("target"))
    assert later.children[0].attrs["eId"] != later.children[1].attrs["eId"]
    assert first.children[0].attrs["eId"] != first.children[1].attrs["eId"]

    for tree in (only, first, later):
        snapshot = _wrapper_snapshot(tree)
        outcome = replace_at_witnessed(tree, path, replacement, op_id="collide")
        target = next(child for child in outcome.tree.children if child.attrs["eId"] == "target")
        assert [(child.label, child.text) for child in target.children] == [
            ("3", "NEW"), ("3.", "RIGHT")
        ]
        assert outcome.audit.audit_status == "clean"
        assert _wrapper_snapshot(tree) == snapshot

    unique_later = _body(_unrelated_section("other"), _hcontainer("target", _section("3", "OLD")))
    unique_snapshot = _wrapper_snapshot(unique_later)
    outcome = replace_at_witnessed(unique_later, path, replacement, op_id="later-unique")
    assert outcome.audit.audit_status == "clean"
    assert outcome.receipt.bound_target_path == path
    assert outcome.tree.children[0] is unique_later.children[0]
    assert unique_later.children[1].children[0].text == "OLD"
    assert [(child.label, child.text) for child in outcome.tree.children[1].children] == [
        ("3", "NEW")
    ]
    assert _wrapper_snapshot(unique_later) == unique_snapshot

    selected_before_unused = _body(
        _hcontainer("target", _section("3", "OLD")),
        _colliding_sections("unused"),
    )
    selected = replace_at_witnessed(
        selected_before_unused,
        path,
        replacement,
        op_id="selected-unique",
    )
    assert selected.audit.audit_status == "clean"
    assert [(child.label, child.text) for child in selected.tree.children[0].children] == [
        ("3", "NEW")
    ]
    assert selected.tree.children[1] is selected_before_unused.children[1]
    assert _wrapper_snapshot(selected_before_unused) == (
        ("target", (("3", "OLD"),)),
        ("unused", (("3", "LEFT"), ("3.", "RIGHT"))),
    )


def test_two_raw_walks_stay_ambiguous_when_resolve_returns_the_first() -> None:
    before = _body(
        _hcontainer("left", _deep_section("3", "LEFT")),
        _hcontainer("right", _deep_section("3", "RIGHT")),
    )
    path = _ANONYMOUS_CONTENT_PATH
    assert resolve(before, path) is before.children[0].children[0].children[0].children[0]
    with pytest.raises(AmbiguousLookupError, match=r"not a unique raw occurrence: \('hcontainer', ''\)"):
        resolve_unique_raw_occurrence(before, path)
    with pytest.raises(AmbiguousLookupError, match="not a unique raw occurrence"):
        receipt_from_diff(
            before,
            before,
            op_id="two-walks",
            helper="test",
            action="replace",
            bound_target_path=path,
            observed_paths=(path,),
        )
    with pytest.raises(AmbiguousLookupError, match="not a unique raw occurrence"):
        _synthesize_receipt(
            before,
            before,
            _replace(path, "two-walks"),
            profile=_profile(),
            observed_paths=(path,),
        )

    missing_suffix = (("hcontainer", ""), ("section", "9"))
    with pytest.raises(AmbiguousLookupError, match=r"not a unique raw occurrence: \('hcontainer', ''\)"):
        resolve_unique_raw_occurrence(before, missing_suffix)
    with pytest.raises(MissingPathError, match="receipt diff path is absent"):
        resolve_unique_raw_occurrence(_body(_section("1", "A")), (("section", "9"),))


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
                observed_changed_paths=receipt.declared_footprint(),
            ),
        ),
        receipts_expected=True,
    )
    assert report.is_total() is False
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
                observed_changed_paths=shared.declared_footprint(),
            ),
            ReceiptLedgerEntry(
                op_id="legacy",
                attempt_key="attempt-2",
                landed=True,
                receipt=shared,
                observed_changed_paths=shared.declared_footprint(),
            ),
        ),
        receipts_expected=True,
    )
    assert reused.is_total() is False
    assert "attempt-2" in reused.reused_receipt_keys
    assert any(finding.detail["arm"] == "reused_receipt" for finding in reused.findings)

    distinct = check_receipt_totality(
        (
            ReceiptLedgerEntry(
                op_id="legacy",
                attempt_key="attempt-1",
                landed=True,
                receipt=_receipt("legacy"),
                observed_changed_paths=_receipt("legacy").declared_footprint(),
            ),
            ReceiptLedgerEntry(
                op_id="legacy",
                attempt_key="attempt-2",
                landed=True,
                receipt=_receipt("legacy"),
                observed_changed_paths=_receipt("legacy").declared_footprint(),
            ),
        ),
        receipts_expected=True,
    )
    assert distinct.is_total() is True
    assert distinct.footprint_verified is True


def test_missing_observation_is_not_footprint_verified() -> None:
    receipt = _receipt("A")
    report = check_receipt_totality(
        (ReceiptLedgerEntry(op_id="A", landed=True, receipt=receipt),),
        receipts_expected=True,
    )
    assert report.is_total() is True
    assert report.footprint_verified is False
    assert report.account_violated() is True
    assert report.footprint_mismatch_op_ids == ()
    assert report.footprint_unobserved_op_ids == ("A",)
    assert report.findings == ()
