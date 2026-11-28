"""Tests for the apply write-receipt seam: conservation receipts by construction.

These pin the three guarantees the seam adds:

1. Totality — performing a tree write through the witnessed primitives yields a
   WriteReceipt + ObservedWriteAudit by construction; in a small
   renumber/replace/insert scenario the receipt count equals the landed-write
   count and every audit is clean.
2. Boundary blocking — a landed write whose declared mutation events do not
   explain its observed footprint (an undeclared tree touch) trips a BLOCKING
   Finding REGARDLESS of the caller's StrictProfile (the firewall is not gated on
   strict mode: a permissive or None profile cannot silently authorize a write
   that landed outside its declared target).
3. Non-optional sink — the apply sinks always carry a receipt accumulator; a
   caller cannot drive the apply path without one (the field is non-Optional and
   defaults to a fresh list).

All fixtures are self-contained (no corpus, no network).

Run:
    uv run pytest tests/test_fi_apply_write_receipt_seam.py -v
"""

from dataclasses import replace as dc_replace
from types import SimpleNamespace
from typing import Any, List, cast

import pytest

from lawvm.core import tree_ops as _tops
from lawvm.core.compile_result import StrictProfile
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_accounting import observed_vs_declared_cross_check
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import (
    WriteOutcome,
    insert_sorted_witnessed,
    receipt_from_diff,
    remove_at_witnessed,
    replace_at_witnessed,
)
from lawvm.core.write_receipt import DivergenceKind, WriteReceipt
import lawvm.finland.apply_resolved_op as _aro
from lawvm.finland.apply_ops_boundary import ApplyOpsSinks
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.apply_resolved_op import (
    WRITE_RECEIPT_VIOLATION_FINDING_CODE,
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    WriteReceiptTotalityError,
    _collect_op_write_receipt,
    _proves_exact_full_tree_replace_transition,
    apply_resolved_op_with_audit,
)
from lawvm.finland.ops import (
    AmendmentOp,
    ResolvedOp,
    SectionPathResolutionReason,
)
from lawvm.finland.statute import ReplayState
from lawvm.finland.target_selector_facades import (
    fi_chapter_target,
    fi_section_target,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _sec(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        children=(_content(text),),
    )


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=tuple(children))


def _chapter(label: str, *children: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.CHAPTER,
        label=label,
        children=tuple(children),
    )


def _resolved_op(op_id: str, action: str) -> ResolvedOp:
    op = AmendmentOp(
        op_id=op_id,
        op_type=cast("Any", action),
        **fi_section_target("1"),
        source_statute="2020/1",
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )


# ---------------------------------------------------------------------------
# 1. totality — witnessed primitives yield a receipt + clean audit
# ---------------------------------------------------------------------------


def test_replace_at_witnessed_yields_receipt_and_clean_audit() -> None:
    tree = _body(_sec("1", "old one"), _sec("2", "two"))
    outcome = replace_at_witnessed(
        tree,
        (("section", "1"),),
        _sec("1", "new one"),
        op_id="replace_1",
    )
    assert isinstance(outcome, WriteOutcome)
    # The mutated tree and the receipt are inseparable.
    assert outcome.tree is not tree
    sec1 = next(c for c in outcome.tree.children if c.label == "1")
    assert (sec1.children[0].text or "") == "new one"
    assert isinstance(outcome.receipt, WriteReceipt)
    assert outcome.receipt.op_id == "replace_1"
    assert outcome.receipt.action == "replace"
    # Audit is clean: the receipt footprint equals the observed diff.
    assert isinstance(outcome.audit, ObservedWriteAudit)
    assert outcome.audit.audit_status == "clean"
    assert outcome.audit.undeclared_paths == ()
    assert outcome.audit.unobserved_declared_paths == ()


def test_remove_at_witnessed_yields_receipt_and_clean_audit() -> None:
    tree = _body(_sec("1", "one"), _sec("2", "two"))
    outcome = remove_at_witnessed(tree, (("section", "2"),), op_id="remove_2")
    assert [c.label for c in outcome.tree.children] == ["1"]
    assert outcome.receipt.action == "remove"
    assert outcome.audit.audit_status == "clean"


def test_insert_sorted_witnessed_yields_receipt_and_clean_audit() -> None:
    tree = _body(_sec("1", "one"), _sec("3", "three"))
    outcome = insert_sorted_witnessed(
        tree,
        (),
        _sec("2", "two"),
        op_id="insert_2",
    )
    assert [c.label for c in outcome.tree.children] == ["1", "2", "3"]
    assert outcome.receipt.action == "insert"
    assert outcome.audit.audit_status == "clean"


def test_witnessed_writes_receipt_count_equals_landed_write_count() -> None:
    """|receipts| == |landed writes| across a renumber/replace/insert sequence."""
    tree = _body(_sec("1", "one"), _sec("2", "two"))
    receipts: List[WriteReceipt] = []
    audits: List[ObservedWriteAudit] = []

    # write 1: replace section 1
    o1 = replace_at_witnessed(tree, (("section", "1"),), _sec("1", "ONE"), op_id="w1")
    receipts.append(o1.receipt)
    audits.append(o1.audit)
    # write 2: renumber section 2 -> 2 by remove + insert (two landed writes)
    o2 = remove_at_witnessed(o1.tree, (("section", "2"),), op_id="w2")
    receipts.append(o2.receipt)
    audits.append(o2.audit)
    # write 3: insert section 2 back, renamed text
    o3 = insert_sorted_witnessed(o2.tree, (), _sec("2", "TWO"), op_id="w3")
    receipts.append(o3.receipt)
    audits.append(o3.audit)

    # three landed writes, three receipts, three audits, all clean.
    assert len(receipts) == 3
    assert len(audits) == 3
    assert all(a.audit_status == "clean" for a in audits)
    sec2 = next(c for c in o3.tree.children if c.label == "2")
    assert (sec2.children[0].text or "") == "TWO"


def test_producer_capture_resolves_canonical_empty_path_to_wrapper_not_body() -> None:
    """Canonical ``()`` names FI's provisions wrapper after prefix stripping."""

    before_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"frame": "before"},
        children=(_sec("1", "same"),),
    )
    after_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"frame": "after"},
        children=before_wrapper.children,
    )
    prev_state = ReplayState(ir=_body(before_wrapper))
    new_state = ReplayState(ir=_body(after_wrapper))
    sinks = ApplyResolvedOpSinks()

    evidence = _collect_op_write_receipt(
        prev_state,
        new_state,
        rop=_resolved_op("wrapper_change", "REPLACE"),
        strict_profile=None,
        source_statute="2020/1",
        sinks=sinks,
    )

    assert evidence is not None
    assert evidence.receipt.declared_footprint() == ((),)
    assert len(evidence.path_states) == 1
    state = evidence.path_states[0]
    assert state.path == ()
    assert state.before_node == before_wrapper
    assert state.after_node == after_wrapper
    assert state.before_node != prev_state.ir
    assert evidence.receipt.pre_hashes[""] == structural_subtree_hash(
        before_wrapper
    )
    assert evidence.receipt.post_hashes[""] == structural_subtree_hash(
        after_wrapper
    )
    assert evidence.full_tree_before == prev_state.ir
    assert evidence.full_tree_after == new_state.ir
    assert structural_subtree_hash(evidence.full_tree_before) != (
        evidence.receipt.pre_hashes[""]
    )


# ---------------------------------------------------------------------------
# 2. strict-mode blocking on a violation-status write
# ---------------------------------------------------------------------------


def _strict_profile() -> StrictProfile:
    # allows_target_guessing=False ⇒ the strict gate that refuses un-accounted
    # writes is active.
    return StrictProfile(name="test_strict", allows_target_guessing=False)


def _permissive_profile() -> StrictProfile:
    return StrictProfile(name="test_permissive", allows_target_guessing=True)


def _states_with_change() -> tuple[ReplayState, ReplayState]:
    before = _body(_sec("1", "one"), _sec("2", "two"))
    after = _tops.replace_at(before, (("section", "1"),), _sec("1", "ONE"))
    return ReplayState(ir=before), ReplayState(ir=after)


def test_strict_mode_blocks_undeclared_tree_touch() -> None:
    """A landed write with an undeclared-touch signal trips a blocking finding.

    This drives the production strict-mode promotion in _collect_op_write_receipt
    with a genuine undeclared-tree-touch cross-check result (the passive
    observed-vs-declared signal) — not a hand-constructed finding.
    """
    prev_state, new_state = _states_with_change()
    rop = _resolved_op("violating_op", "REPLACE")
    findings: List[Finding] = []
    sinks = ApplyResolvedOpSinks(findings_out=findings)

    # A real undeclared-tree-touch result: the op changed section:1 but declared
    # no mutation events explaining it. This is exactly what
    # observed_vs_declared_cross_check produces in production when an op's
    # observed footprint is not covered by its declared events.
    undeclared = observed_vs_declared_cross_check(
        "violating_op",
        "test_helper",
        _tops.diff_ir_paths_identity_pruned(prev_state.ir, new_state.ir),
        events=(),  # no declared events ⇒ everything observed is undeclared
    )
    assert undeclared is not None
    assert undeclared.code == "REPLAY_UNDECLARED_TREE_TOUCH"

    _collect_op_write_receipt(
        prev_state,
        new_state,
        rop=rop,
        strict_profile=_strict_profile(),
        source_statute="2020/1",
        sinks=sinks,
        undeclared_touch=undeclared,
    )

    # totality still holds: one landed write ⇒ one receipt + one audit
    assert len(sinks.write_receipts_out) == 1
    assert len(sinks.write_audits_out) == 1
    # strict mode promoted the undeclared touch to a blocking finding.
    blocking = [f for f in findings if f.blocking]
    assert blocking, "expected a blocking finding for the undeclared-tree-touch write"
    assert blocking[0].kind == WRITE_RECEIPT_VIOLATION_FINDING_CODE
    assert blocking[0].role == "violation"
    assert blocking[0].detail["undeclared_touch_code"] == "REPLAY_UNDECLARED_TREE_TOUCH"


def test_undeclared_tree_touch_blocks_regardless_of_profile() -> None:
    """The undeclared-touch boundary finding is DECOUPLED from strict mode (bug [6]).

    Surfacing the blocking REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET finding no
    longer depends on the caller's StrictProfile: an undeclared tree touch is a
    genuine landed-reality boundary violation, so a permissive (or None) profile
    must NOT silently authorize a write that landed outside its declared target.
    Both a permissive profile and a None profile now emit the blocking finding —
    the firewall bites for every caller.
    """
    for profile in (_permissive_profile(), None):
        prev_state, new_state = _states_with_change()
        rop = _resolved_op("perm_op", "REPLACE")
        findings: List[Finding] = []
        sinks = ApplyResolvedOpSinks(findings_out=findings)
        undeclared = observed_vs_declared_cross_check(
            "perm_op",
            "test_helper",
            _tops.diff_ir_paths_identity_pruned(prev_state.ir, new_state.ir),
            events=(),
        )
        assert undeclared is not None
        _collect_op_write_receipt(
            prev_state,
            new_state,
            rop=rop,
            strict_profile=profile,
            source_statute="2020/1",
            sinks=sinks,
            undeclared_touch=undeclared,
        )
        assert len(sinks.write_receipts_out) == 1
        blocking = [f for f in findings if f.blocking]
        assert blocking, "undeclared touch must block regardless of profile"
        assert blocking[0].kind == WRITE_RECEIPT_VIOLATION_FINDING_CODE


def test_collect_op_write_receipt_strict_clean_write_no_finding() -> None:
    """A clean landed write produces a receipt + audit but no blocking finding."""
    prev_state, new_state = _states_with_change()
    rop = _resolved_op("clean_op", "REPLACE")
    findings: List[Finding] = []
    sinks = ApplyResolvedOpSinks(findings_out=findings)

    _collect_op_write_receipt(
        prev_state,
        new_state,
        rop=rop,
        strict_profile=_strict_profile(),
        source_statute="2020/1",
        sinks=sinks,
    )

    # one landed write ⇒ one receipt + one audit.
    assert len(sinks.write_receipts_out) == 1
    assert len(sinks.write_audits_out) == 1
    # the op-level receipt records the observed footprint, so the audit is clean
    # and no blocking finding fires.
    assert sinks.write_audits_out[0].audit_status == "clean"
    assert not any(f.blocking for f in findings)


def test_collect_op_write_receipt_noop_yields_no_receipt() -> None:
    """No tree change ⇒ no landed write ⇒ no receipt (totality holds)."""
    state = ReplayState(ir=_body(_sec("1", "one")))
    rop = _resolved_op("noop", "REPLACE")
    findings: List[Finding] = []
    sinks = ApplyResolvedOpSinks(findings_out=findings)

    _collect_op_write_receipt(
        state,
        state,  # identical state: no write landed
        rop=rop,
        strict_profile=_strict_profile(),
        source_statute="2020/1",
        sinks=sinks,
    )
    assert sinks.write_receipts_out == []
    assert sinks.write_audits_out == []


def test_bare_repeal_receipt_qualifies_only_one_unique_live_section() -> None:
    """A parent-level diff may refine to one exact, unique nested deletion."""

    section_path = (("chapter", "3"), ("section", "27a"))
    before_ir = _body(
        _chapter("3", _sec("27a", "repeal me"), _sec("27b", "keep")),
    )
    after_ir = _tops.remove_at(before_ir, section_path)
    op = AmendmentOp(
        op_id="repeal_27a",
        op_type=cast("Any", "REPEAL"),
        **fi_section_target("27a"),
        source_statute="2005/937",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="27a",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "27a"),)),
    )
    sinks = ApplyResolvedOpSinks()

    _collect_op_write_receipt(
        ReplayState(ir=before_ir),
        ReplayState(ir=after_ir),
        rop=rop,
        strict_profile=None,
        source_statute="2005/937",
        sinks=sinks,
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == section_path
    assert receipt.landed_primary_path == section_path
    assert receipt.consumed_paths == (section_path,)
    assert receipt.recovery_rule_ids == (
        SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK.value,
    )
    assert receipt.divergence_kind is DivergenceKind.EXACT_MATCH
    assert sinks.write_audits_out[0].audit_status == "clean"


def test_bare_repeal_receipt_does_not_choose_between_duplicate_live_sections() -> None:
    """Observed parent location cannot authorize an ambiguous bare target."""

    removed_path = (("chapter", "3"), ("section", "27a"))
    before_ir = _body(
        _chapter("3", _sec("27a", "first")),
        _chapter("4", _sec("27a", "second")),
    )
    after_ir = _tops.remove_at(before_ir, removed_path)
    op = AmendmentOp(
        op_id="ambiguous_repeal_27a",
        op_type=cast("Any", "REPEAL"),
        **fi_section_target("27a"),
        source_statute="2099/1",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="27a",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "27a"),)),
    )
    sinks = ApplyResolvedOpSinks()

    _collect_op_write_receipt(
        ReplayState(ir=before_ir),
        ReplayState(ir=after_ir),
        rop=rop,
        strict_profile=None,
        source_statute="2099/1",
        sinks=sinks,
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == (("section", "27a"),)
    assert receipt.landed_primary_path == (("chapter", "3"),)
    assert receipt.recovery_rule_ids == ()
    assert receipt.divergence_kind is DivergenceKind.UNEXPLAINED_DIVERGENCE


def test_placeholder_shadow_receipt_binds_only_typed_unique_substantive_target() -> None:
    target = (("chapter", "2a"), ("section", "8"))
    placeholder = IRNode(
        kind=IRNodeKind.SECTION,
        label="8",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    before_ir = _body(
        _chapter("2", placeholder),
        _chapter("2a", _sec("8", "live substantive")),
    )
    replacement = _sec("8", "replacement")
    after_ir = _tops.replace_at(before_ir, target, replacement)
    op = AmendmentOp(
        op_id="replace_8",
        op_type=cast("Any", "REPLACE"),
        **fi_section_target("8"),
        source_statute="2018/1313",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=replacement,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "8"),)),
    )
    event = ApplyMutationEvent(
        op_id="replace_8",
        source_statute="2018/1313",
        action="replace",
        helper="_apply_whole_section_op",
        outcome="applied",
        resolved_target_path=target,
        parent_path=target[:-1],
        replaced_paths=(target,),
        used_fallback_tags=(
            "APPLY.LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER",
            SectionPathResolutionReason
            .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
            .value,
        ),
    )
    sinks = ApplyResolvedOpSinks()

    evidence = _collect_op_write_receipt(
        ReplayState(ir=before_ir),
        ReplayState(ir=after_ir),
        rop=rop,
        strict_profile=None,
        source_statute="2018/1313",
        sinks=sinks,
        mutation_events=(event,),
    )

    assert evidence is not None
    assert evidence.receipt.bound_target_path == target
    assert evidence.receipt.landed_primary_path == target
    assert evidence.receipt.replaced_paths == (target,)
    assert evidence.receipt.recovery_rule_ids == (
        SectionPathResolutionReason
        .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
        .value,
    )
    assert evidence.receipt.divergence_kind is DivergenceKind.EXACT_MATCH
    assert evidence.exact_target_state is not None
    assert evidence.exact_target_state.path == target

    for hostile_event in (
        dc_replace(event, helper="forged_helper"),
        dc_replace(event, removed_paths=((("chapter", "2"), ("section", "8")),)),
    ):
        hostile_sinks = ApplyResolvedOpSinks()
        _collect_op_write_receipt(
            ReplayState(ir=before_ir),
            ReplayState(ir=after_ir),
            rop=rop,
            strict_profile=None,
            source_statute="2018/1313",
            sinks=hostile_sinks,
            mutation_events=(hostile_event,),
        )
        hostile_receipt = hostile_sinks.write_receipts_out[0]
        assert hostile_receipt.bound_target_path == (("section", "8"),)
        assert hostile_receipt.recovery_rule_ids == ()
        assert (
            hostile_receipt.divergence_kind
            is DivergenceKind.UNEXPLAINED_DIVERGENCE
        )


def test_placeholder_shadow_receipt_refuses_two_substantive_owners() -> None:
    target = (("chapter", "2a"), ("section", "8"))
    before_ir = _body(
        _chapter("2", _sec("8", "other live substantive")),
        _chapter("2a", _sec("8", "selected substantive")),
    )
    replacement = _sec("8", "replacement")
    after_ir = _tops.replace_at(before_ir, target, replacement)
    op = AmendmentOp(
        op_id="replace_8",
        op_type=cast("Any", "REPLACE"),
        **fi_section_target("8"),
        source_statute="2099/8",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=replacement,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="8",
        target_chapter=None,
        target_address=LegalAddress(path=(("section", "8"),)),
    )
    event = ApplyMutationEvent(
        op_id="replace_8",
        source_statute="2099/8",
        action="replace",
        helper="_apply_whole_section_op",
        outcome="applied",
        resolved_target_path=target,
        parent_path=target[:-1],
        replaced_paths=(target,),
        used_fallback_tags=(
            "APPLY.LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER",
            SectionPathResolutionReason
            .LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER
            .value,
        ),
    )
    sinks = ApplyResolvedOpSinks()

    _collect_op_write_receipt(
        ReplayState(ir=before_ir),
        ReplayState(ir=after_ir),
        rop=rop,
        strict_profile=None,
        source_statute="2099/8",
        sinks=sinks,
        mutation_events=(event,),
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == (("section", "8"),)
    assert receipt.recovery_rule_ids == ()
    assert receipt.divergence_kind is DivergenceKind.UNEXPLAINED_DIVERGENCE


def test_whole_chapter_repeal_receipt_refines_root_diff_to_exact_container() -> None:
    """Deleting one named chapter is an exact repeal, not a root replacement."""

    chapter_path = (("chapter", "2a"),)
    before_ir = _body(
        _chapter("1", _sec("1", "keep")),
        _chapter("2a", _sec("6b", "remove"), _sec("6c", "remove")),
    )
    after_ir = _tops.remove_at(before_ir, chapter_path)
    op = AmendmentOp(
        op_id="repeal_chapter_2a",
        op_type=cast("Any", "REPEAL"),
        **fi_chapter_target("2a"),
        source_statute="2022/1386",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="2a",
        target_chapter=None,
        target_address=LegalAddress(path=chapter_path),
    )
    sinks = ApplyResolvedOpSinks()

    _collect_op_write_receipt(
        ReplayState(ir=before_ir),
        ReplayState(ir=after_ir),
        rop=rop,
        strict_profile=None,
        source_statute="2022/1386",
        sinks=sinks,
    )

    receipt = sinks.write_receipts_out[0]
    assert receipt.bound_target_path == chapter_path
    assert receipt.landed_primary_path == chapter_path
    assert receipt.consumed_paths == (chapter_path,)
    assert receipt.recovery_rule_ids == ()
    assert receipt.divergence_kind is DivergenceKind.EXACT_MATCH
    assert sinks.write_audits_out[0].audit_status == "clean"


def _chapter_insert_rop(payload: IRNode) -> ResolvedOp:
    op = AmendmentOp(
        op_id="insert_chapter_8",
        op_type=cast("Any", "INSERT"),
        **fi_chapter_target("8"),
        source_statute="1990/811",
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="8",
        target_chapter=None,
        target_address=LegalAddress(path=(("chapter", "8"),)),
    )


def test_whole_chapter_insert_refines_wrapper_diff_to_exact_container() -> None:
    """One absent→live chapter and no other wrapper delta is an exact insert."""

    target = (("chapter", "8"),)
    payload = _chapter("8", _sec("1", "new chapter"))
    before_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"frame": "unchanged"},
        children=(_chapter("9", _sec("1", "keep")),),
    )
    after_wrapper = _tops.insert_sorted(before_wrapper, (), payload)
    sinks = ApplyResolvedOpSinks()

    evidence = _collect_op_write_receipt(
        ReplayState(ir=_body(before_wrapper)),
        ReplayState(ir=_body(after_wrapper)),
        rop=_chapter_insert_rop(payload),
        strict_profile=None,
        source_statute="1990/811",
        sinks=sinks,
    )

    assert evidence is not None
    assert evidence.exact_target_state is not None
    assert evidence.exact_target_state.path == target
    assert evidence.exact_target_state.before_node is None
    assert evidence.exact_target_state.after_node == payload
    assert evidence.receipt.bound_target_path == target
    assert evidence.receipt.landed_primary_path == target
    assert evidence.receipt.created_paths == (target,)
    assert evidence.receipt.replaced_paths == ()
    assert evidence.receipt.consumed_paths == ()
    assert evidence.receipt.divergence_kind is DivergenceKind.EXACT_MATCH
    assert evidence.audit.audit_status == "clean"


@pytest.mark.parametrize("hostile", ["sibling_delta", "occupied", "duplicate"])
def test_whole_chapter_insert_refinement_rejects_non_single_delta(
    hostile: str,
) -> None:
    target = (("chapter", "8"),)
    payload = _chapter("8", _sec("1", "new chapter"))
    keep = _chapter("9", _sec("1", "keep"))
    before_children = (
        (payload, keep) if hostile == "occupied" else (keep,)
    )
    after_children = {
        "sibling_delta": (
            payload,
            _chapter("9", _sec("1", "changed sibling")),
        ),
        "occupied": (
            _chapter("8", _sec("1", "replacement")),
            keep,
        ),
        "duplicate": (payload, payload, keep),
    }[hostile]
    before_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"frame": "unchanged"},
        children=before_children,
    )
    after_wrapper = dc_replace(
        before_wrapper,
        children=after_children,
    )
    sinks = ApplyResolvedOpSinks()

    evidence = _collect_op_write_receipt(
        ReplayState(ir=_body(before_wrapper)),
        ReplayState(ir=_body(after_wrapper)),
        rop=_chapter_insert_rop(payload),
        strict_profile=None,
        source_statute="1990/811",
        sinks=sinks,
    )

    assert evidence is not None
    assert not (
        evidence.receipt.bound_target_path == target
        and evidence.receipt.landed_primary_path == target
        and evidence.receipt.created_paths == (target,)
        and evidence.receipt.replaced_paths == ()
        and evidence.receipt.consumed_paths == ()
    )


def test_whole_chapter_insert_rejects_root_wrapper_address_collision() -> None:
    """Equal-address body and wrapper nodes leave the compartment unresolved."""

    target = (("chapter", "8"),)
    root_copy = _chapter("8", _sec("1", "same structural value"))
    payload = _chapter("8", _sec("1", "same structural value"))
    keep = _chapter("9", _sec("1", "keep"))
    before_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(keep,),
    )
    after_wrapper = dc_replace(
        before_wrapper,
        children=(payload, keep),
    )
    sinks = ApplyResolvedOpSinks()

    evidence = _collect_op_write_receipt(
        ReplayState(ir=_body(root_copy, before_wrapper)),
        ReplayState(ir=_body(root_copy, after_wrapper)),
        rop=_chapter_insert_rop(payload),
        strict_profile=None,
        source_statute="1990/811",
        sinks=sinks,
    )

    assert evidence is not None
    assert not (
        evidence.receipt.bound_target_path == target
        and evidence.receipt.landed_primary_path == target
        and evidence.receipt.created_paths == (target,)
    )


def test_duplicate_chapter_identity_withholds_exact_replace_authority() -> None:
    """The production receipt seam bottoms out before ambiguous siblings."""

    target = (("chapter", "8"),)
    first = _chapter("8", _sec("1", "first"))
    prior_second = _chapter("8", _sec("1", "prior second"))
    changed_second = _chapter("8", _sec("1", "changed second"))
    before_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(first, prior_second),
    )
    after_wrapper = dc_replace(
        before_wrapper,
        children=(first, changed_second),
    )
    op = AmendmentOp(
        op_id="replace_ambiguous_chapter_8",
        op_type=cast("Any", "REPLACE"),
        **fi_chapter_target("8"),
        source_statute="2099/8",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=changed_second,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="8",
        target_chapter=None,
        target_address=LegalAddress(path=target),
    )
    sinks = ApplyResolvedOpSinks()

    evidence = _collect_op_write_receipt(
        ReplayState(ir=_body(before_wrapper)),
        ReplayState(ir=_body(after_wrapper)),
        rop=rop,
        strict_profile=None,
        source_statute="2099/8",
        sinks=sinks,
    )

    assert evidence is not None
    assert evidence.receipt.landed_primary_path == ()
    assert evidence.receipt.replaced_paths != (target,)
    assert evidence.audit.observed_changed_paths == ((),)


def test_full_tree_replace_proof_rejects_every_non_target_delta() -> None:
    target = (("section", "9"), ("subsection", "1"))
    before_target = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(_content("before"),),
    )
    after_target = dc_replace(
        before_target,
        children=(_content("after"),),
    )
    sibling = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        children=(_content("same sibling"),),
    )
    before_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        attrs={"ancestor": "same"},
        children=(before_target, sibling),
    )
    after_section = dc_replace(
        before_section,
        children=(after_target, sibling),
    )
    outside = _chapter("10", _sec("1", "same outside"))
    before_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(before_section, outside),
    )
    after_wrapper = dc_replace(
        before_wrapper,
        children=(after_section, outside),
    )
    before = _body(before_wrapper)
    after = _body(after_wrapper)

    assert _proves_exact_full_tree_replace_transition(
        before,
        after,
        target_path=target,
    )

    changed_sibling = dc_replace(
        sibling,
        children=(_content("changed sibling"),),
    )
    changed_outside = _chapter("10", _sec("1", "changed outside"))
    hostile_after_sections = (
        dc_replace(
            after_section,
            children=(after_target, changed_sibling),
        ),
        dc_replace(after_section, attrs={"ancestor": "changed"}),
    )
    for hostile_section in hostile_after_sections:
        hostile_wrapper = dc_replace(
            after_wrapper,
            children=(hostile_section, outside),
        )
        assert not _proves_exact_full_tree_replace_transition(
            before,
            _body(hostile_wrapper),
            target_path=target,
        )
    assert not _proves_exact_full_tree_replace_transition(
        before,
        _body(
            dc_replace(
                after_wrapper,
                children=(after_section, changed_outside),
            )
        ),
        target_path=target,
    )

    duplicate_wrapper = dc_replace(
        after_wrapper,
        children=(after_section, after_section, outside),
    )
    assert not _proves_exact_full_tree_replace_transition(
        before,
        _body(duplicate_wrapper),
        target_path=target,
    )

    assert not _proves_exact_full_tree_replace_transition(
        _body(before_section, before_wrapper),
        _body(before_section, after_wrapper),
        target_path=target,
    )


def test_root_coarse_diff_refines_only_proved_exact_subsection_repeal() -> None:
    """A root-level diff carrier may be narrowed only by the full-tree proof."""

    target = (("section", "9"), ("subsection", "1"))
    removed = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(_content("remove"),),
    )
    sibling = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        children=(_content("keep"),),
    )
    before_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        children=(removed, sibling),
    )
    after_section = dc_replace(before_section, children=(sibling,))
    before = _body(before_section)
    after = _body(after_section)
    op = AmendmentOp(
        op_id="repeal_section_9_subsection_1",
        op_type=cast("Any", "REPEAL"),
        **fi_section_target("9", subsection=1),
        source_statute="2099/9",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="9",
        target_chapter=None,
        target_address=LegalAddress(path=target),
    )
    sinks = ApplyResolvedOpSinks()

    evidence = _collect_op_write_receipt(
        ReplayState(ir=before),
        ReplayState(ir=after),
        rop=rop,
        strict_profile=None,
        source_statute="2099/9",
        sinks=sinks,
        observed_paths=((),),
    )

    assert evidence is not None
    assert evidence.receipt.bound_target_path == target
    assert evidence.receipt.landed_primary_path == target
    assert evidence.receipt.consumed_paths == (target,)
    assert evidence.receipt.divergence_kind is DivergenceKind.EXACT_MATCH
    assert evidence.exact_target_state is not None
    assert evidence.exact_target_state.path == target
    assert evidence.exact_target_state.before_node == removed
    assert evidence.exact_target_state.after_node is None

    hostile_after = _body(
        dc_replace(
            after_section,
            children=(
                dc_replace(
                    sibling,
                    children=(_content("changed sibling"),),
                ),
            ),
        )
    )
    hostile_sinks = ApplyResolvedOpSinks()
    hostile_evidence = _collect_op_write_receipt(
        ReplayState(ir=before),
        ReplayState(ir=hostile_after),
        rop=rop,
        strict_profile=None,
        source_statute="2099/9",
        sinks=hostile_sinks,
        observed_paths=((),),
    )

    assert hostile_evidence is not None
    assert hostile_evidence.receipt.landed_primary_path == ()
    assert hostile_evidence.receipt.consumed_paths != (target,)
    assert hostile_evidence.receipt.divergence_kind is DivergenceKind.PREFIX_OF_LANDED


# ---------------------------------------------------------------------------
# 2b. totality breach is LOUD — not swallowed into APPLY_FAILED
# ---------------------------------------------------------------------------


def test_totality_error_in_apply_lane_propagates_not_swallowed(monkeypatch: Any) -> None:
    """A WriteReceiptTotalityError raised in the apply lane must propagate.

    The waist-level conservation totality invariant ("one landed write ⇒ one
    receipt + one audit") is a blocking invariant breach. The apply lane's broad
    ``except Exception`` must NOT downgrade it to a generic, catchable
    APPLY_FAILED with console-only logging — that would mute the conservation
    guarantee. Re-raising is the correct semantics; this pins it.
    """

    def _no_op_apply(state: Any, *args: Any, **kwargs: Any) -> Any:
        # Land a write (mutate the IR) so the lane proceeds to receipt collection,
        # but do not touch any sinks.
        return ReplayState(ir=_body(_sec("1", "mutated")))

    def _raise_totality(*args: Any, **kwargs: Any) -> None:
        raise WriteReceiptTotalityError("op 'x' landed a write but produced 0 receipts")

    monkeypatch.setattr(
        _aro,
        "_apply_op_with_attempt_recorder",
        _no_op_apply,
    )
    monkeypatch.setattr(_aro, "_collect_op_write_receipt", _raise_totality)

    rop = _resolved_op("totality_op", "REPLACE")
    request = ApplyResolvedOpRequest(
        state=ReplayState(ir=_body(_sec("1", "one"))),
        ctx=cast(
            "Any",
            SimpleNamespace(base_ir=_body(_sec("1", "one"))),
        ),  # patched apply_op ignores all but the typed base_ir seam
        rop=rop,
        amendment_id="2020/1",
        replay_mode="official_consolidation",
        force_apply_pass=True,
    )

    try:
        apply_resolved_op_with_audit(request, ApplyResolvedOpSinks())
    except WriteReceiptTotalityError:
        pass  # correct: the invariant breach surfaced loudly
    else:
        raise AssertionError(
            "WriteReceiptTotalityError was swallowed into APPLY_FAILED instead of "
            "propagating as a hard conservation-invariant failure"
        )


def test_generic_apply_error_still_downgrades_to_apply_failed(monkeypatch: Any) -> None:
    """Narrowing the except must not change the generic-error path.

    A non-totality Exception raised during apply still downgrades to the
    APPLY_FAILED disposition (the legacy behavior) — only the conservation
    totality family is promoted to a hard failure.
    """

    def _no_op_apply(state: Any, *args: Any, **kwargs: Any) -> Any:
        return ReplayState(ir=_body(_sec("1", "mutated")))

    def _raise_value_error(*args: Any, **kwargs: Any) -> None:
        raise ValueError("some ordinary per-op apply failure")

    monkeypatch.setattr(
        _aro,
        "_apply_op_with_attempt_recorder",
        _no_op_apply,
    )
    monkeypatch.setattr(_aro, "_collect_op_write_receipt", _raise_value_error)

    rop = _resolved_op("generic_op", "REPLACE")
    request = ApplyResolvedOpRequest(
        state=ReplayState(ir=_body(_sec("1", "one"))),
        ctx=cast(
            "Any",
            SimpleNamespace(base_ir=_body(_sec("1", "one"))),
        ),
        rop=rop,
        amendment_id="2020/1",
        replay_mode="official_consolidation",
        force_apply_pass=True,
    )

    result = apply_resolved_op_with_audit(request, ApplyResolvedOpSinks())
    assert result.disposition == "APPLY_FAILED"


# ---------------------------------------------------------------------------
# 3. non-optional receipt sink
# ---------------------------------------------------------------------------


def test_apply_resolved_op_sinks_receipt_accumulator_is_non_optional() -> None:
    """The receipt accumulator is always present; you cannot get None."""
    sinks = ApplyResolvedOpSinks()
    assert sinks.write_receipts_out == []
    assert sinks.write_audits_out == []
    # distinct lists per instance (no shared mutable default)
    other = ApplyResolvedOpSinks()
    sinks.write_receipts_out.append(
        WriteReceipt(op_id="x", helper="h", action="a", bound_target_path=None, landed_primary_path=None)
    )
    assert other.write_receipts_out == []


def test_apply_ops_sinks_receipt_accumulator_is_non_optional() -> None:
    sinks = ApplyOpsSinks()
    assert sinks.write_receipts_out == []
    assert sinks.write_audits_out == []
    other = ApplyOpsSinks()
    assert other.write_receipts_out is not sinks.write_receipts_out


def test_receipt_from_diff_records_landed_reality() -> None:
    """receipt_from_diff derives footprint + hashes from the actual diff."""
    before = _body(_sec("1", "one"))
    after = _tops.replace_at(before, (("section", "1"),), _sec("1", "ONE"))
    receipt = receipt_from_diff(
        before,
        after,
        op_id="r",
        helper="h",
        action="replace",
        bound_target_path=(("section", "1"),),
    )
    # The pre/post hashes are keyed on the actual observed diff paths (landed
    # reality), and the changed path's hashes differ.
    assert receipt.pre_hashes  # non-empty: the tree moved
    assert set(receipt.pre_hashes) == set(receipt.post_hashes)
    changed = [
        addr for addr in receipt.pre_hashes if receipt.pre_hashes[addr] != receipt.post_hashes[addr]
    ]
    assert changed, "expected at least one changed-hash path"
    # declared footprint covers the observed change ⇒ a clean audit.
    audit = _tops.build_observed_write_audit(before, after, receipt)
    assert audit.audit_status == "clean"


def test_receipt_from_diff_can_defer_hashes_for_final_footprint_refinement() -> None:
    """The internal refinement seam may skip hashes until its final footprint."""
    before = _body(_sec("1", "one"))
    after = _tops.replace_at(before, (("section", "1"),), _sec("1", "ONE"))
    receipt = receipt_from_diff(
        before,
        after,
        op_id="r",
        helper="h",
        action="replace",
        bound_target_path=(("section", "1"),),
        compute_hashes=False,
    )
    assert receipt.replaced_paths
    assert receipt.replaced_paths[0][:1] == (("section", "1"),)
    assert receipt.pre_hashes == {}
    assert receipt.post_hashes == {}


# ---------------------------------------------------------------------------
# iter2 W5 M5 — Post-construction freeze of ``WriteReceipt.pre_hashes`` /
# ``post_hashes``. ``pre_hashes`` / ``post_hashes`` are canonical structural
# subtree hashes that downstream consumers (mutation events, certificate
# transition leaves) read as evidence (AGENTS.md §1.9 / §1.10 at a typed
# semantic boundary). A late mutation would silently rewrite history — exactly
# the silent-failure shape §0 / §1.10 forbid. ``ExecutionAuthorization.detail``
# took this shape via ``freeze_mapping``; these tests pin the parallel
# behaviour on ``WriteReceipt`` after ``__post_init__`` (mirror).
# ---------------------------------------------------------------------------


def _bare_receipt_for_freeze_test(
    *,
    pre_hashes: dict[str, str] | None = None,
    post_hashes: dict[str, str] | None = None,
) -> WriteReceipt:
    """Build a minimal receipt exercising only the hash-mapping fields."""
    return WriteReceipt(
        op_id="op-test-001",
        helper="test_helper",
        action="REPLACE",
        bound_target_path=None,
        landed_primary_path=None,
        pre_hashes=pre_hashes or {"section/1": "abc123"},
        post_hashes=post_hashes or {"section/1": "def456"},
    )


class TestWriteReceiptHashesAreFrozen:
    """``pre_hashes`` / ``post_hashes`` MUST be ``FrozenDict`` instances that
    reject mutation post-construction, mirroring ``ExecutionAuthorization.detail``."""

    def test_pre_hashes_is_frozendict_instance(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        assert isinstance(receipt.pre_hashes, FrozenDict), (
            "pre_hashes must be frozen via freeze_mapping at __post_init__; "
            "a plain dict would let late mutation silently rewrite history."
        )

    def test_post_hashes_is_frozendict_instance(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        assert isinstance(receipt.post_hashes, FrozenDict), (
            "post_hashes must be frozen via freeze_mapping at __post_init__; "
            "a plain dict would let late mutation silently rewrite history."
        )

    def test_setitem_on_pre_hashes_raises(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        # Cast to FrozenDict so ty accepts the mutating call — the field's
        # declared type is ``Mapping[str, str]`` (read-only), but at runtime
        # the value IS a FrozenDict whose ``__setitem__`` override raises.
        pre_hashes = cast(FrozenDict, receipt.pre_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            pre_hashes["section/1"] = "tampered"

    def test_setitem_on_post_hashes_raises(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        post_hashes = cast(FrozenDict, receipt.post_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            post_hashes["section/1"] = "tampered"

    def test_setitem_new_key_on_pre_hashes_raises(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        pre_hashes = cast(FrozenDict, receipt.pre_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            pre_hashes["section/new"] = "tampered"

    def test_pop_on_pre_hashes_raises(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        pre_hashes = cast(FrozenDict, receipt.pre_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            pre_hashes.pop("section/1")

    def test_clear_on_post_hashes_raises(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        post_hashes = cast(FrozenDict, receipt.post_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            post_hashes.clear()

    def test_update_on_pre_hashes_raises(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        pre_hashes = cast(FrozenDict, receipt.pre_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            pre_hashes.update({"section/1": "tampered"})

    def test_setdefault_on_post_hashes_raises(self) -> None:
        receipt = _bare_receipt_for_freeze_test()
        post_hashes = cast(FrozenDict, receipt.post_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            post_hashes.setdefault("section/2", "tampered")


class TestWriteReceiptDefaultFactoriesProduceFrozen:
    """The default_factory=dict defaults MUST also produce frozen dicts when no
    value is supplied, so callers building a receipt without explicit hashes
    cannot accidentally receive a mutable dict at the boundary."""

    def test_default_pre_hashes_is_frozen(self) -> None:
        receipt = WriteReceipt(
            op_id="op-test-002",
            helper="test_helper",
            action="REPLACE",
            bound_target_path=None,
            landed_primary_path=None,
        )
        assert isinstance(receipt.pre_hashes, FrozenDict)
        assert isinstance(receipt.post_hashes, FrozenDict)

    def test_default_pre_hashes_rejects_mutation(self) -> None:
        receipt = WriteReceipt(
            op_id="op-test-003",
            helper="test_helper",
            action="REPLACE",
            bound_target_path=None,
            landed_primary_path=None,
        )
        pre_hashes = cast(FrozenDict, receipt.pre_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            pre_hashes["any"] = "rejected"


class TestWriteReceiptFreezeIsDeep:
    """Nested values inside the hash mappings must also be frozen —
    ``freeze_mapping`` recursively freezes nested containers (per
    ``core/frozen_values.py``); this guards against the case where a caller
    hands in a dict-of-dict and would otherwise receive a partially-mutable
    view."""

    def test_deepcopy_round_trip_preserves_freeze(self) -> None:
        import copy

        receipt = _bare_receipt_for_freeze_test()
        cloned = copy.deepcopy(receipt)
        assert isinstance(cloned.pre_hashes, FrozenDict)
        assert isinstance(cloned.post_hashes, FrozenDict)
        pre_hashes = cast(FrozenDict, cloned.pre_hashes)
        with pytest.raises(TypeError, match="FrozenDict is immutable"):
            pre_hashes["section/1"] = "tampered"

    def test_underlying_dict_passing_is_copied_not_aliased(self) -> None:
        # Mutating the source dict after construction MUST NOT leak into the
        # receipt — the freeze is a value copy, not a reference alias.
        pre_source = {"section/1": "abc123"}
        receipt = _bare_receipt_for_freeze_test(pre_hashes=pre_source)
        pre_source["section/1"] = "tampered"
        assert receipt.pre_hashes["section/1"] == "abc123", (
            "freeze_mapping must deep-copy its input so the receipt's view "
            "is unaffected by later mutation of the source mapping."
        )


def test_complete_section_replace_audit_refinement_is_captured_on_supported_branch() -> None:
    """Seam evidence retains the original raw-to-target record by reference.

    Synthetic fixture (``synthetic_exact_complete_section`` completeness
    reason). Capture only through ``_collect_op_write_receipt``; no parent
    checker or storage helper.
    """

    from lawvm.core.observed_write_audit import (
        COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE,
        ObservedCompleteSectionReplaceAuditRefinement,
        build_observed_write_audit,
    )
    from lawvm.core.ir import LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness
    from lawvm.finland.ops import OpType

    target = (("section", "1"),)
    before_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(_content("old"),),
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(_content("new"),),
    )
    before = _body(before_section)
    after = _body(payload)
    observed = ((*target, ("content", "")),)
    op = AmendmentOp(
        op_id="op_0",
        op_type=cast("Any", OpType.REPLACE),
        **fi_section_target("1"),
        source_statute="2098/125",
    )
    op.lo = LegalOperation(
        op_id=op.op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target),
        payload=payload,
        source=OperationSource(statute_id="2098/125", effective="2098-01-01"),
        snapshot_ownership="complete_subtree",
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_address=LegalAddress(path=target),
        payload_completeness=PayloadCompletenessWitness(
            kind="complete",
            reasons=("synthetic_exact_complete_section",),
            tail_policy="replace_if_target_scope_requires",
        ),
    )
    sinks = ApplyResolvedOpSinks()
    evidence = _collect_op_write_receipt(
        ReplayState(ir=before),
        ReplayState(ir=after),
        rop=rop,
        strict_profile=None,
        source_statute="2098/125",
        sinks=sinks,
        observed_paths=observed,
    )
    assert evidence is not None
    refinement = evidence.complete_section_replace_audit_refinement
    assert type(refinement) is ObservedCompleteSectionReplaceAuditRefinement
    assert refinement.profile_id == COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE
    assert refinement.original_operation is rop.op.lo
    assert refinement.producer_observed_paths == observed
    assert refinement.refinement_selected_paths == (target,)
    assert refinement.pre_refinement_receipt is not evidence.receipt
    assert refinement.pre_refinement_receipt.declared_footprint() == observed
    assert evidence.receipt.declared_footprint() == (target,)
    assert evidence.audit.observed_changed_paths == (target,)
    assert evidence.audit.audit_status == "clean"
    assert refinement.complete_physical_audit == build_observed_write_audit(
        before,
        after,
        refinement.pre_refinement_receipt,
    )


def test_unsupported_exact_target_branch_does_not_capture_complete_section_refinement() -> None:
    """Unsupported chapter-insert refinement leaves the optional record absent."""

    target = (("chapter", "8"),)
    payload = _chapter("8", _sec("1", "new chapter"))
    before_wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"frame": "unchanged"},
        children=(_chapter("9", _sec("1", "keep")),),
    )
    after_wrapper = _tops.insert_sorted(before_wrapper, (), payload)
    sinks = ApplyResolvedOpSinks()
    evidence = _collect_op_write_receipt(
        ReplayState(ir=_body(before_wrapper)),
        ReplayState(ir=_body(after_wrapper)),
        rop=_chapter_insert_rop(payload),
        strict_profile=None,
        source_statute="1990/811",
        sinks=sinks,
    )
    assert evidence is not None
    assert evidence.receipt.bound_target_path == target
    assert evidence.complete_section_replace_audit_refinement is None
    # Unsupported-branch absence preserves the existing exact-target receipt/audit.
    assert evidence.receipt.landed_primary_path == target
    assert evidence.receipt.declared_footprint() == (target,)
    assert evidence.audit.audit_status == "clean"
    assert evidence.audit.observed_changed_paths == (target,)
    assert evidence.audit.receipt_declared_paths == (target,)
