"""Finland exact whole-section Replace seal does not use eId as identity."""

from types import SimpleNamespace

import pytest

from lawvm.core.exact_node_replace_check import (
    Checked,
    IdentityAddressEffects,
    PayloadMismatch,
)
from lawvm.core.exact_node_replace_check.check import check_exact_node_replace_transition
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import diff_ir_paths_identity_pruned
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import resolve
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.exact_node_replace_seal_adapter import (
    ExactNodeReplaceSealRejected,
    FinlandExactNodeReplacePostconditionKind,
    attrs_inclusive_payload_value_root,
    project_finland_exact_node_replace_transition,
    require_checked_exact_node_replace_for_applied_seal,
)
from lawvm.finland.exact_prestate_binding import (
    FinlandPlannedExactSectionReplaceSubject,
    FinlandExactPrestateSectionLabel,
    FinlandSnapshotLocalCoordinateStep,
)
from lawvm.substrate.roots import leaf_hash

_SUBJECT = (("section", "3"),)
_OPERATION_ID = "op-section-3"
_WITNESS_HELPER = "witness-helper"
_ACTION_ROOT = leaf_hash("fi.exact_node_replace_seal.test", "replace-action")
_BEFORE_STATE = leaf_hash("fi.exact_node_replace_seal.test", "before-state")
_AFTER_STATE = leaf_hash("fi.exact_node_replace_seal.test", "after-state")
_SUBJECT_ROOT = leaf_hash("fi.exact_node_replace_seal.test", "subject")


def _section(text: str, eid: str | None) -> IRNode:
    attrs: dict[str, str] = {}
    if eid is not None:
        attrs["eId"] = eid
    return IRNode(kind=IRNodeKind.SECTION, label="3", text=text, attrs=attrs)


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, label=None, text="", children=children)


def _same_slot_seal(
    *,
    before_eid: str | None,
    after_eid: str | None,
    landed_text: str = "after-text",
):
    """Project one same-slot Replace. Only the subject eId varies by argument."""

    before_section = _section("before-text", before_eid)
    payload = _section("after-text", after_eid)
    landed = _section(landed_text, after_eid)
    sibling = IRNode(kind=IRNodeKind.SECTION, label="4", text="stable")
    before_tree = _body(before_section, sibling)
    after_tree = _body(landed, sibling)
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=payload)
    payload_root = attrs_inclusive_payload_value_root(snapshot.to_ir_node())
    subject = object.__new__(FinlandPlannedExactSectionReplaceSubject)
    object.__setattr__(subject, "payload_snapshot", snapshot)
    object.__setattr__(subject, "subject_root", _SUBJECT_ROOT)
    object.__setattr__(
        subject,
        "compiled_occurrence",
        SimpleNamespace(
            construction=SimpleNamespace(
                payload_value_root=payload_root,
                replace_action_root=_ACTION_ROOT,
                target=SimpleNamespace(address=SimpleNamespace(path=_SUBJECT)),
            )
        ),
    )
    coordinate = (
        FinlandSnapshotLocalCoordinateStep(
            kind="section",
            label=FinlandExactPrestateSectionLabel(value="3"),
            sibling_ordinal=1,
        ),
    )
    changed = diff_ir_paths_identity_pruned(before_tree, after_tree)
    receipt = WriteReceipt(
        op_id=_OPERATION_ID,
        helper=_WITNESS_HELPER,
        action="replace",
        bound_target_path=_SUBJECT,
        landed_primary_path=changed[0] if changed else _SUBJECT,
        replaced_paths=changed,
        pre_hashes={
            receipt_address_string(path): structural_subtree_hash(resolve(before_tree, path))
            for path in changed
        },
        post_hashes={
            receipt_address_string(path): structural_subtree_hash(resolve(after_tree, path))
            for path in changed
        },
    )
    audit = build_observed_write_audit(before_tree, after_tree, receipt)
    kwargs = {
        "subject": subject,
        "operation_id": _OPERATION_ID,
        "subject_path": _SUBJECT,
        "subject_coordinate": coordinate,
        "payload_value_root": payload_root,
        "replace_action_root": _ACTION_ROOT,
        "before_state_root": _BEFORE_STATE,
        "after_state_root": _AFTER_STATE,
        "before_tree": before_tree,
        "after_tree": after_tree,
        "receipt": receipt,
        "audit": audit,
        "population_complete": True,
        "witness_helper": _WITNESS_HELPER,
    }
    return kwargs, before_tree, after_tree


def test_same_slot_replaces_differing_only_by_eid_are_not_an_identity_match() -> None:
    """Missing, changed, and reused eIds share one seal outcome.

    That outcome is the structural relation with provision identity
    uncomputed. It is not an identity match.
    """

    cases = (
        ("missing", None, None),
        ("changed", "eid-before", "eid-after"),
        ("reused", "eid-reused", "eid-reused"),
    )
    checker_results = []
    kinds = []
    observed_eids = []
    for _name, before_eid, after_eid in cases:
        kwargs, before_tree, after_tree = _same_slot_seal(
            before_eid=before_eid,
            after_eid=after_eid,
        )
        postcondition = require_checked_exact_node_replace_for_applied_seal(**kwargs)
        transition = project_finland_exact_node_replace_transition(**kwargs)
        checked = check_exact_node_replace_transition(transition)
        checker_results.append(checked)
        kinds.append(postcondition.kind)
        observed_eids.append(
            (
                before_tree.children[0].attrs.get("eId"),
                after_tree.children[0].attrs.get("eId"),
            )
        )
        assert transition.identity_effects == IdentityAddressEffects(
            declared=(),
            observed=(),
        )
        assert transition.operation.subject_path == _SUBJECT
        assert transition.after.subject_root == transition.operation.payload_root
        assert _SUBJECT in transition.footprint.declared_paths
        assert transition.footprint.observed_paths == (_SUBJECT,)

    assert observed_eids == [
        (None, None),
        ("eid-before", "eid-after"),
        ("eid-reused", "eid-reused"),
    ]
    assert checker_results[0] == checker_results[1] == checker_results[2]
    assert type(checker_results[0]) is Checked
    assert type(checker_results[0]) is not PayloadMismatch
    assert "provision identity not computed" in checker_results[0].detail
    assert kinds == [FinlandExactNodeReplacePostconditionKind.APPLIED] * 3


def test_reused_eid_does_not_excuse_a_payload_mismatch() -> None:
    kwargs, _before, _after = _same_slot_seal(
        before_eid="eid-reused",
        after_eid="eid-reused",
        landed_text="smuggled",
    )
    with pytest.raises(ExactNodeReplaceSealRejected) as raised:
        require_checked_exact_node_replace_for_applied_seal(**kwargs)
    assert type(raised.value.result) is PayloadMismatch
