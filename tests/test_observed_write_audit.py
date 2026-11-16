from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.observed_write_audit import (
    COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE,
    ObservedCompleteSectionReplaceAuditRefinement,
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland._receipt_path_norm import (
    fi_mutation_boundary_strip_prefix_for_ir_diff,
)

def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=children)


def _wrapped(*children: IRNode, attrs: dict[str, str] | None = None) -> IRNode:
    return _body(
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            attrs=attrs or {},
            children=children,
        )
    )


def _double_empty_wrapped(*children: IRNode) -> IRNode:
    return _body(
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            label="",
            children=(
                IRNode(
                    kind=IRNodeKind.HCONTAINER,
                    label="",
                    children=children,
                ),
            ),
        )
    )


def _replace_receipt(op_id: str = "wrapped_replace") -> WriteReceipt:
    path = (("section", "1"),)
    return WriteReceipt(
        op_id=op_id,
        helper="test",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        replaced_paths=(path,),
    )


def test_observed_write_audit_clean_when_observed_and_receipt_paths_match() -> None:
    before = _body(_section("1", "old"))
    after = _body(_section("1", "new"))
    receipt = WriteReceipt(
        op_id="replace_1",
        helper="test",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
        replaced_paths=((("section", "1"),),),
    )

    audit = build_observed_write_audit(before, after, receipt)

    assert audit == build_observed_write_audit(
        before,
        after,
        receipt,
        strip_root_prefix=(),
    )
    assert audit.audit_status == "clean"
    assert audit.observed_changed_paths == ((("section", "1"),),)
    assert audit.receipt_declared_paths == ((("section", "1"),),)
    assert audit.undeclared_paths == ()
    assert audit.unobserved_declared_paths == ()
    assert audit.matched_rule_ids == ()


def test_observed_write_audit_uses_collision_free_ir_statute_compartment_paths() -> None:
    before = IRStatute(
        statute_id="base",
        title="Base",
        body=_body(_section("1", "body old")),
        supplements=(_section("1", "supplement old"),),
    )
    after = IRStatute(
        statute_id="base",
        title="Base",
        body=before.body,
        supplements=(_section("1", "supplement new"),),
    )
    path = (
        ("lawvm_root", "supplements"),
        ("section", "1"),
    )
    receipt = WriteReceipt(
        op_id="supplement_replace",
        helper="test",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        replaced_paths=(path,),
    )

    audit = build_observed_write_audit(before, after, receipt)

    assert audit.audit_status == "clean"
    assert audit.observed_changed_paths == (path,)
    assert audit.receipt_declared_paths == (path,)


def test_observed_write_audit_does_not_flatten_equal_body_and_supplement_labels() -> None:
    before = IRStatute(
        statute_id="base",
        title="Base",
        body=_body(_section("1", "body old")),
        supplements=(_section("1", "supplement old"),),
    )
    after = IRStatute(
        statute_id="base",
        title="Base",
        body=_body(_section("1", "body new")),
        supplements=before.supplements,
    )
    supplement_path = (
        ("lawvm_root", "supplements"),
        ("section", "1"),
    )
    receipt = WriteReceipt(
        op_id="wrong_compartment",
        helper="test",
        action="replace",
        bound_target_path=supplement_path,
        landed_primary_path=supplement_path,
        replaced_paths=(supplement_path,),
    )

    audit = build_observed_write_audit(before, after, receipt)

    assert audit.audit_status == "violation"
    assert audit.undeclared_paths == (
        (("lawvm_root", "body"), ("section", "1")),
    )
    assert audit.unobserved_declared_paths == (supplement_path,)


def test_observed_write_audit_prefix_relabel_is_a_violation() -> None:
    before = _body(_section("1", "same"))
    after = _body(_section("2", "same"))
    receipt = WriteReceipt(
        op_id="renumber_1_to_2",
        helper="test",
        action="renumber",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "2"),),
        renumbered_paths=(((("section", "1"),), (("section", "2"),)),),
        migration_rule_ids=("section_relabel_renumber",),
    )

    audit = build_observed_write_audit(before, after, receipt)

    assert audit.audit_status == "violation"
    assert audit.observed_changed_paths == ((),)
    assert audit.receipt_declared_paths == ((("section", "1"),), (("section", "2"),))
    assert audit.undeclared_paths == ((),)
    assert audit.unobserved_declared_paths == (
        (("section", "1"),),
        (("section", "2"),),
    )
    assert audit.matched_rule_ids == ()


def test_observed_write_audit_flags_declared_write_with_no_observed_change() -> None:
    before = _body(_section("1", "same"))
    after = before
    receipt = WriteReceipt(
        op_id="false_replace",
        helper="test",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
        replaced_paths=((("section", "1"),),),
    )

    audit = build_observed_write_audit(before, after, receipt)

    assert audit.audit_status == "violation"
    assert audit.observed_changed_paths == ()
    assert audit.receipt_declared_paths == ((("section", "1"),),)
    assert audit.undeclared_paths == ()
    assert audit.unobserved_declared_paths == ((("section", "1"),),)


def test_observed_write_audit_flags_observed_write_outside_receipt() -> None:
    before = _body(_section("1", "old"), _section("2", "old"))
    after = _body(_section("1", "old"), _section("2", "new"))
    receipt = WriteReceipt(
        op_id="misdeclared_replace",
        helper="test",
        action="replace",
        bound_target_path=(("section", "1"),),
        landed_primary_path=(("section", "1"),),
        replaced_paths=((("section", "1"),),),
    )

    audit = build_observed_write_audit(before, after, receipt)

    assert audit.audit_status == "violation"
    assert audit.observed_changed_paths == ((("section", "2"),),)
    assert audit.undeclared_paths == ((("section", "2"),),)
    assert audit.unobserved_declared_paths == ((("section", "1"),),)


def test_observed_write_audit_projects_one_exact_leading_prefix() -> None:
    before = _wrapped(_section("1", "old"))
    after = _wrapped(_section("1", "new"))
    receipt = _replace_receipt()

    raw = build_observed_write_audit(before, after, receipt)
    projected = build_observed_write_audit(
        before,
        after,
        receipt,
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert raw.audit_status == "violation"
    assert raw.observed_changed_paths == (
        (("hcontainer", ""), ("section", "1")),
    )
    assert projected.audit_status == "clean"
    assert projected.observed_changed_paths == ((("section", "1"),),)


def test_observed_write_audit_expanded_fi_strip_aligns_duplicate_body_wrappers() -> None:
    """Duplicate leading empty body wrappers must project like receipt norm."""
    before = _double_empty_wrapped(_section("1", "old"))
    after = _double_empty_wrapped(_section("1", "new"))
    path = (("section", "1"),)
    receipt = WriteReceipt(
        op_id="double_wrap",
        helper="test",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        replaced_paths=(path,),
    )
    strip_root_prefix = fi_mutation_boundary_strip_prefix_for_ir_diff(before, after)
    assert len(strip_root_prefix) == 2

    audit = build_observed_write_audit(
        before,
        after,
        receipt,
        strip_root_prefix=strip_root_prefix,
    )

    assert audit.audit_status == "clean"
    assert audit.observed_changed_paths == (path,)


def test_observed_write_audit_preserves_unmatched_or_named_prefix() -> None:
    before = _wrapped(_section("1", "old"))
    after = _wrapped(_section("1", "new"))
    receipt = _replace_receipt()

    audit = build_observed_write_audit(
        before,
        after,
        receipt,
        strip_root_prefix=(("hcontainer", "named"),),
    )

    assert audit.audit_status == "violation"
    assert audit.observed_changed_paths == (
        (("hcontainer", ""), ("section", "1")),
    )


def test_observed_write_audit_preserves_uniform_direct_coordinate_set() -> None:
    before = _body(_section("1", "old"))
    after = _body(_section("1", "new"))
    receipt = _replace_receipt("direct_replace")

    audit = build_observed_write_audit(
        before,
        after,
        receipt,
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "clean"
    assert audit.observed_changed_paths == ((("section", "1"),),)
    assert audit.undeclared_paths == ()


def test_observed_write_audit_rejects_direct_wrapped_alias_collision() -> None:
    before = _body(
        _section("1", "direct old"),
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            children=(_section("1", "wrapped old"),),
        ),
    )
    after = _body(
        _section("1", "direct new"),
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            children=(_section("1", "wrapped new"),),
        ),
    )
    receipt = _replace_receipt()

    audit = build_observed_write_audit(
        before,
        after,
        receipt,
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "violation"
    assert audit.observed_changed_paths == (
        (("section", "1"),),
        (("hcontainer", ""), ("section", "1")),
    )
    assert set(audit.undeclared_paths) == set(audit.observed_changed_paths)


def test_observed_write_audit_rejects_unchanged_coordinate_alias() -> None:
    receipt = _replace_receipt()
    before = _body(
        _section("1", "direct old"),
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            children=(_section("1", "wrapped old"),),
        ),
    )
    after_states = (
        _body(
            _section("1", "direct new"),
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(_section("1", "wrapped old"),),
            ),
        ),
        _body(
            _section("1", "direct old"),
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(_section("1", "wrapped new"),),
            ),
        ),
    )

    for after in after_states:
        audit = build_observed_write_audit(
            before,
            after,
            receipt,
            strip_root_prefix=(("hcontainer", ""),),
        )
        assert audit.audit_status == "violation"
        assert audit.undeclared_paths
        assert all(
            path in audit.observed_changed_paths
            for path in audit.undeclared_paths
        )


def test_observed_write_audit_totals_mixed_nonalias_coordinates() -> None:
    before = _body(
        _section("2", "direct old"),
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            children=(_section("1", "wrapped old"),),
        ),
    )
    after = _body(
        _section("2", "direct new"),
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            children=(_section("1", "wrapped new"),),
        ),
    )
    audit = build_observed_write_audit(
        before,
        after,
        _replace_receipt(),
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "violation"
    assert len(audit.observed_changed_paths) == 2
    assert all(
        path in audit.observed_changed_paths
        for path in audit.undeclared_paths
    )


def test_observed_write_audit_prefix_does_not_hide_sibling_change() -> None:
    before = _wrapped(_section("1", "old"), _section("2", "old"))
    after = _wrapped(_section("1", "new"), _section("2", "changed outside"))
    receipt = _replace_receipt()

    audit = build_observed_write_audit(
        before,
        after,
        receipt,
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "violation"
    assert audit.observed_changed_paths == (
        (("section", "1"),),
        (("section", "2"),),
    )
    assert audit.undeclared_paths == ((("section", "2"),),)


def test_observed_write_audit_prefix_does_not_hide_wrapper_change() -> None:
    before = _wrapped(_section("1", "old"), attrs={"role": "before"})
    after = _wrapped(_section("1", "new"), attrs={"role": "after"})
    receipt = _replace_receipt()

    audit = build_observed_write_audit(
        before,
        after,
        receipt,
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "violation"
    assert audit.observed_changed_paths == ((("hcontainer", ""),),)


def test_observed_write_audit_rejects_double_path_projection() -> None:
    before = _wrapped(_section("1", "old"))
    after = _wrapped(_section("1", "new"))
    receipt = _replace_receipt()

    with pytest.raises(ValueError, match="mutually exclusive"):
        build_observed_write_audit(
            before,
            after,
            receipt,
            observed_paths=((("section", "1"),),),
            strip_root_prefix=(("hcontainer", ""),),
        )


def test_observed_write_audit_rejects_noncanonical_prefix_shape() -> None:
    before = _wrapped(_section("1", "old"))
    after = _wrapped(_section("1", "new"))
    receipt = _replace_receipt()

    with pytest.raises(ValueError, match="exact pair of strings"):
        build_observed_write_audit(
            before,
            after,
            receipt,
            strip_root_prefix=cast(Any, (["hcontainer", ""],)),
        )


def test_observed_write_audit_validates_qualified_rule_ids() -> None:
    with pytest.raises(ValueError, match="qualified requires matched_rule_ids"):
        ObservedWriteAudit(
            op_id="op",
            observed_changed_paths=(),
            receipt_declared_paths=(),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="qualified",
        )


def test_observed_write_audit_rejects_contradictory_status_rows() -> None:
    path = (("section", "1"),)
    with pytest.raises(ValueError, match="clean requires observed and declared"):
        ObservedWriteAudit(
            op_id="forged-clean",
            observed_changed_paths=(path,),
            receipt_declared_paths=((("section", "2"),),),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        )

    with pytest.raises(ValueError, match="qualified cannot carry undeclared"):
        ObservedWriteAudit(
            op_id="forged-qualified",
            observed_changed_paths=(path,),
            receipt_declared_paths=(path,),
            undeclared_paths=(path,),
            unobserved_declared_paths=(),
            audit_status="qualified",
            matched_rule_ids=("named_rule",),
        )

    with pytest.raises(ValueError, match="violation requires a path divergence"):
        ObservedWriteAudit(
            op_id="forged-violation",
            observed_changed_paths=(path,),
            receipt_declared_paths=(path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="violation",
        )


def test_complete_section_replace_audit_refinement_is_keyword_only() -> None:
    path = (("section", "1"),)
    before = _body(_section("1", "old"))
    after = _body(_section("1", "new"))
    receipt = WriteReceipt(
        op_id="refine_replace",
        helper="test",
        action="replace",
        bound_target_path=path,
        landed_primary_path=path,
        replaced_paths=(path,),
    )
    audit = build_observed_write_audit(before, after, receipt)
    operation = LegalOperation(
        op_id="refine_replace",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=path),
    )
    producer_paths = (path,)
    canonicalized_paths = (path,)
    selected_paths = (path,)

    refinement = ObservedCompleteSectionReplaceAuditRefinement(
        profile_id=COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE,
        original_operation=operation,
        pre_refinement_receipt=receipt,
        complete_physical_audit=audit,
        producer_observed_paths=producer_paths,
        canonicalized_observed_paths=canonicalized_paths,
        refinement_selected_paths=selected_paths,
    )

    assert refinement.profile_id == COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE
    assert refinement.original_operation is operation
    assert refinement.pre_refinement_receipt is receipt
    assert refinement.complete_physical_audit is audit
    assert refinement.producer_observed_paths == producer_paths
    assert refinement.canonicalized_observed_paths == canonicalized_paths
    assert refinement.refinement_selected_paths == selected_paths

    with pytest.raises(TypeError, match="positional argument"):
        cast(Any, ObservedCompleteSectionReplaceAuditRefinement)(
            COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE,
            operation,
            receipt,
            audit,
            producer_paths,
            canonicalized_paths,
            selected_paths,
        )

    with pytest.raises(ValueError, match="profile_id must be"):
        ObservedCompleteSectionReplaceAuditRefinement(
            profile_id="not.the.complete_section_replace.profile",
            original_operation=operation,
            pre_refinement_receipt=receipt,
            complete_physical_audit=audit,
            producer_observed_paths=producer_paths,
            canonicalized_observed_paths=canonicalized_paths,
            refinement_selected_paths=selected_paths,
        )


def _repeal_receipt(child_path) -> WriteReceipt:
    return WriteReceipt(
        op_id="repeal_child",
        helper="test",
        action="repeal",
        bound_target_path=child_path,
        landed_primary_path=child_path,
        consumed_paths=(child_path,),
    )


def _ambiguous_root(*sections: IRNode, second: IRNode | None = None) -> IRNode:
    return _body(
        IRNode(kind=IRNodeKind.HCONTAINER, children=sections),
        IRNode(kind=IRNodeKind.HCONTAINER, children=() if second is None else (second,)),
    )


def test_observed_write_audit_maps_ambiguous_root_removal_to_consumed_child() -> None:
    from lawvm.core.observed_write_audit import (
        CONSUMED_CHILD_PARENT_HOST_RULE_ID,
    )

    child = (("section", "2"),)
    before = _ambiguous_root(_section("1", "one"), _section("2", "two"))
    after = _ambiguous_root(_section("1", "one"))

    audit = build_observed_write_audit(
        before,
        after,
        _repeal_receipt(child),
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "qualified"
    assert audit.observed_changed_paths == (child,)
    assert audit.receipt_declared_paths == (child,)
    assert audit.undeclared_paths == ()
    assert audit.unobserved_declared_paths == ()
    assert audit.matched_rule_ids == (CONSUMED_CHILD_PARENT_HOST_RULE_ID,)


def test_observed_write_audit_maps_single_wrapper_removal_to_consumed_child() -> None:
    from lawvm.core.observed_write_audit import (
        CONSUMED_CHILD_PARENT_HOST_RULE_ID,
    )

    child = (("section", "2"),)
    before = _wrapped(_section("1", "one"), _section("2", "two"))
    after = _wrapped(_section("1", "one"))

    audit = build_observed_write_audit(
        before,
        after,
        _repeal_receipt(child),
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "qualified"
    assert audit.observed_changed_paths == (child,)
    assert audit.undeclared_paths == ()
    assert audit.unobserved_declared_paths == ()
    assert audit.matched_rule_ids == (CONSUMED_CHILD_PARENT_HOST_RULE_ID,)


def test_observed_write_audit_single_wrapper_removal_rejects_sibling_change() -> None:
    child = (("section", "2"),)
    before = _wrapped(_section("1", "one"), _section("2", "two"))
    after = _wrapped(_section("1", "changed"))

    audit = build_observed_write_audit(
        before,
        after,
        _repeal_receipt(child),
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "violation"
    assert not audit.matched_rule_ids


def test_observed_write_audit_root_removal_rule_rejects_extra_child_change() -> None:
    child = (("section", "2"),)
    before = _ambiguous_root(_section("1", "one"), _section("2", "two"))
    after = _ambiguous_root(_section("1", "changed"))

    audit = build_observed_write_audit(
        before,
        after,
        _repeal_receipt(child),
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "violation"
    assert not audit.matched_rule_ids


def test_observed_write_audit_root_removal_rule_rejects_changed_host_metadata() -> None:
    child = (("section", "2"),)
    before = _body(
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            attrs={},
            children=(_section("1", "one"), _section("2", "two")),
        ),
    )
    after = _body(
        IRNode(
            kind=IRNodeKind.HCONTAINER,
            attrs={"changed": "1"},
            children=(_section("1", "one"),),
        ),
    )

    audit = build_observed_write_audit(
        before,
        after,
        _repeal_receipt(child),
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "violation"
    assert not audit.matched_rule_ids


def test_observed_write_audit_root_removal_rule_rejects_other_compartment_change() -> None:
    child = (("section", "2"),)
    before = _ambiguous_root(
        _section("1", "one"),
        _section("2", "two"),
        second=_section("3", "three"),
    )
    after = _ambiguous_root(
        _section("1", "one"),
        second=_section("3", "changed"),
    )

    audit = build_observed_write_audit(
        before,
        after,
        _repeal_receipt(child),
        strip_root_prefix=(("hcontainer", ""),),
    )

    assert audit.audit_status == "violation"
    assert not audit.matched_rule_ids
