"""Adversarial pins for the FI action/intent/claim reconciliation kernel (step 3.2b-ii, V2).

`reconcile_action_family(rop, *, presented_projection=None, presented_action_family=None)` is a
PURE, fail-closed kernel (sol 3.2b-ii design ruling, Option C — off the one-writer waist). It
FRESHLY re-extracts the closed projection from the actual `ResolvedOp` (so acceptance rides on
the adapter's fail-closed read-set proof, not a caller-supplied mapping), requires any presented
projection to equal that fresh one, reconciles the concrete intent variant + exact IntentKind +
typed target/relocation addresses + contract/anchor invariant, and maps the tuple to a CLOSED FI
family (node-family only; facet/text recognized but member-unrepresentable).

Positive fixtures are ADAPTER-ACCEPTED ResolvedOps (sol pass-1 required this). The pins cover
node REPLACE/INSERT/REPEAL/RELABEL acceptance, facet INSERT→Replace + facet Replace + text
TextPatch member-unrepresentable blocking, unknown-tuple + Move blocking, presented==fresh
freshness, intent-kind corruption, target/relabel-endpoint decoys, anchor invariants, and typed
totality.
"""

from enum import StrEnum
from typing import Any, cast

import pytest

from lawvm.core.canonical_intent import (
    ExecutionContract,
    FacetTarget,
    Insert,
    InsertOrder,
    IntentKind,
    Move,
    NodeTarget,
    OccupancyPolicy,
    Relabel,
    Replace,
    Repeal,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource, ScopePredicate
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.finland.execution_subject_adapter import extract_closed_executable_operation
from lawvm.finland.execution_subject_reconcile import (
    ActionReconciliationError,
    ActionReconciliationRejectionCode,
    FiClaimActionFamily,
    reconcile_action_family,
)
from lawvm.finland.op_provenance import Parsed
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp

_RC = ActionReconciliationRejectionCode

def _addr(*steps: tuple[str, str]) -> LegalAddress:
    return LegalAddress(path=tuple(steps))


def _payload(label: str = "1") -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text="new text")


def _contract(occupancy, **kw):
    return ExecutionContract(occupancy=occupancy, **kw)


def _base_rop(*, op_type: OpType, action: StructuralAction, muutos_ir, target: LegalAddress):
    """An adapter-acceptable ResolvedOp skeleton (mirrors the adapter test's builder)."""

    lo = LegalOperation(
        op_id="op:fi:1",
        sequence=0,
        action=action,
        target=target,
        payload=muutos_ir,
        parse_witness=ParseWitness(
            rule_id="fi.section_ref",
            source_span=(0, 1),
        ),
    )
    op = AmendmentOp(
        op_id="op:fi:1",
        op_type=op_type,
        target_unit_kind="section",
        source_statute="1234/2020",
    )
    op.lo = lo
    rop = ResolvedOp(
        op=op,
        muutos_ir=muutos_ir,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm=target.path[-1][1],
        target_unit_kind="section",
        op_id="op:fi:1",
    )
    rop._op_type_seed = op_type
    rop._target_address_override = target
    rop._op_source_override = OperationSource(
        statute_id="1234/2020", enacted="2020-01-01", effective="2020-02-01"
    )
    rop._source_statute_override = "1234/2020"
    rop._provenance = Parsed(grammar_rule_id="R1")
    from lawvm.finland.scope import source_names_descendant_scope_below_section

    rop._source_descendant_scope_result = source_names_descendant_scope_below_section(
        rop.resolved_op_source,
        target,
    )
    return rop


def _replace_rop() -> ResolvedOp:
    target = _addr(("section", "1"))
    payload = _payload()
    rop = _base_rop(
        op_type=OpType.REPLACE, action=StructuralAction.REPLACE, muutos_ir=payload, target=target
    )
    rop.intent = cast(
        "Any",
        Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(target),
            payload=cast("Any", payload),
            contract=_contract(OccupancyPolicy.same_slot_replace()),
        ),
    )
    return rop


def _insert_rop() -> ResolvedOp:
    target = _addr(("section", "1"))
    payload = _payload()
    rop = _base_rop(
        op_type=OpType.INSERT, action=StructuralAction.INSERT, muutos_ir=payload, target=target
    )
    rop.intent = cast(
        "Any",
        Insert(
            kind=IntentKind.INSERT,
            target=NodeTarget(target),
            payload=cast("Any", payload),
            contract=_contract(
                OccupancyPolicy.fresh_insert(), insert_order=InsertOrder.SORTED_FAMILY
            ),
        ),
    )
    return rop


def _repeal_rop() -> ResolvedOp:
    target = _addr(("section", "1"))
    rop = _base_rop(
        op_type=OpType.REPEAL, action=StructuralAction.REPEAL, muutos_ir=None, target=target
    )
    rop.intent = cast(
        "Any",
        Repeal(
            kind=IntentKind.REPEAL,
            target=NodeTarget(target),
            contract=_contract(OccupancyPolicy.repeal_to_tombstone()),
        ),
    )
    return rop


def _relabel_rop() -> ResolvedOp:
    source = _addr(("section", "1"))
    dest = _addr(("section", "2"))
    rop = _base_rop(
        op_type=OpType.RENUMBER, action=StructuralAction.RENUMBER, muutos_ir=None, target=source
    )
    rop._destination_address_override = dest
    rop.intent = cast(
        "Any",
        Relabel(
            kind=IntentKind.RELABEL,
            source=NodeTarget(source),
            destination=NodeTarget(dest),
            contract=_contract(OccupancyPolicy.same_slot_replace()),
        ),
    )
    return rop


def _expect(code: ActionReconciliationRejectionCode, rop: ResolvedOp, **kw):
    with pytest.raises(ActionReconciliationError) as exc:
        reconcile_action_family(rop, **kw)
    assert exc.value.code is code


# --------------------------------------------------------------------------- accepted members


def test_node_replace_accepted():
    assert reconcile_action_family(_replace_rop()) is FiClaimActionFamily.REPLACE


def test_node_insert_accepted():
    assert reconcile_action_family(_insert_rop()) is FiClaimActionFamily.INSERT


def test_node_repeal_accepted():
    assert reconcile_action_family(_repeal_rop()) is FiClaimActionFamily.REPEAL


def test_renumber_relabel_accepted_registered_semantic():
    # RENUMBER -> Relabel is a REGISTERED FI semantic, not a spelling match.
    assert reconcile_action_family(_relabel_rop()) is FiClaimActionFamily.RELABEL


def test_presented_projection_equal_accepted():
    rop = _replace_rop()
    fresh = extract_closed_executable_operation(rop)
    assert (
        reconcile_action_family(rop, presented_projection=cast("Any", fresh))
        is FiClaimActionFamily.REPLACE
    )


def test_presented_action_family_match_accepted():
    assert (
        reconcile_action_family(_replace_rop(), presented_action_family="fi.replace")
        is FiClaimActionFamily.REPLACE
    )


# ------------------------------------------------------- member-unrepresentable (facet / text)


def test_facet_insert_replace_recognized_but_member_unrepresentable():
    # The Insert CanonicalIntent cannot carry a FacetTarget, so facet INSERT is lowered to
    # Replace(FacetTarget). The mapper RECOGNIZES ('INSERT','Replace','facet') — not an unknown
    # tuple — but it blocks as MEMBER_UNREPRESENTABLE_V1 (frozen v1 rejects facet members).
    target = _addr(("section", "1"))
    rop = _base_rop(
        op_type=OpType.INSERT, action=StructuralAction.INSERT, muutos_ir=_payload(), target=target
    )
    rop.intent = cast(
        "Any",
        Replace(
            kind=IntentKind.REPLACE,
            target=FacetTarget(host=target, facet=FacetKind.HEADING),
            payload=cast("Any", _payload()),
            contract=_contract(OccupancyPolicy.same_slot_replace()),
        ),
    )
    _expect(_RC.MEMBER_UNREPRESENTABLE_V1, rop)


def test_facet_replace_recognized_but_member_unrepresentable():
    target = _addr(("section", "1"))
    rop = _base_rop(
        op_type=OpType.REPLACE, action=StructuralAction.REPLACE, muutos_ir=_payload(), target=target
    )
    rop.intent = cast(
        "Any",
        Replace(
            kind=IntentKind.REPLACE,
            target=FacetTarget(host=target, facet=FacetKind.HEADING),
            payload=cast("Any", _payload()),
            contract=_contract(OccupancyPolicy.same_slot_replace()),
        ),
    )
    _expect(_RC.MEMBER_UNREPRESENTABLE_V1, rop)


# --------------------------------------------------------------------------- fail-closed


def test_unknown_tuple_blocks():
    # A REPEAL OpType paired with a Replace intent is not a registered FI tuple.
    rop = _replace_rop()
    rop.op.op_type = OpType.REPEAL
    rop._op_type_seed = OpType.REPEAL
    _expect(_RC.ACTION_INTENT_TUPLE_UNKNOWN, rop)


def test_move_intent_blocks_unknown_tuple():
    target = _addr(("section", "1"))
    rop = _base_rop(
        op_type=OpType.RENUMBER, action=StructuralAction.RENUMBER, muutos_ir=None, target=target
    )
    rop.intent = cast(
        "Any",
        Move(
            kind=IntentKind.MOVE,
            source=NodeTarget(target),
            destination_parent=_addr(("chapter", "2")),
            contract=_contract(OccupancyPolicy.same_slot_replace()),
        ),
    )
    _expect(_RC.ACTION_INTENT_TUPLE_UNKNOWN, rop)


def test_absent_intent_blocks():
    rop = _replace_rop()
    rop.intent = None
    _expect(_RC.INTENT_ABSENT, rop)


def test_corrupted_intent_kind_blocks():
    # A Replace instance whose kind tag was corrupted must not ride through on the class name.
    rop = _replace_rop()
    object.__setattr__(rop.intent, "kind", IntentKind.REPEAL)
    _expect(_RC.INTENT_KIND_INCOHERENT, rop)


def test_target_address_decoy_blocks():
    # Same leaf kind (section) but a different target path than the resolved op → decoy.
    rop = _replace_rop()
    decoy = _addr(("section", "9"))
    object.__setattr__(rop.intent, "target", NodeTarget(decoy))
    _expect(_RC.TARGET_ADDRESS_DIVERGENT, rop)


def test_relabel_destination_decoy_blocks():
    rop = _relabel_rop()
    # Intent says relabel to section 99, but the op resolves the destination to section 2.
    object.__setattr__(rop.intent, "destination", NodeTarget(_addr(("section", "99"))))
    _expect(_RC.RELOCATION_ENDPOINT_DIVERGENT, rop)


class _ForeignOpType(StrEnum):
    REPLACE = "REPLACE"


def test_foreign_same_value_action_enum_blocks_typed():
    # A foreign StrEnum whose value spells "REPLACE" must NOT obtain fi.replace — the accepted
    # map is specified over the typed OpType owner, not any object with the same wire spelling.
    rop = _replace_rop()
    rop._op_type_seed = cast("Any", _ForeignOpType.REPLACE)
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


def test_raw_string_action_owner_blocks_typed():
    rop = _replace_rop()
    rop._op_type_seed = cast("Any", "REPLACE")
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


def test_foreign_nested_op_type_owner_blocks_typed():
    # The nested AmendmentOp.op_type owner (which the adapter re-reads and compares string-
    # coercively) must also be a real OpType; a foreign same-value enum there must not slip
    # through while _op_type_seed stays a genuine OpType.
    rop = _replace_rop()
    rop.op.op_type = cast("Any", _ForeignOpType.REPLACE)
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


def test_unhashable_lo_action_blocks_typed():
    # A corrupted LegalOperation.action (unhashable) must fail closed with a typed code, not a
    # raw TypeError at the adapter's _STRUCTURAL_ACTION_TO_OPTYPE.get(lo.action).
    rop = _replace_rop()
    object.__setattr__(rop.op.lo, "action", ["not", "hashable"])
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


def test_node_target_with_facet_special_blocks_typed():
    # A NodeTarget whose address was corrupted to carry a facet special is a FALSE node-family
    # shape (FI would treat it as a FacetTarget); it must block, not return fi.replace.
    rop = _replace_rop()
    facet_addr = LegalAddress(path=(("section", "1"),), special=FacetKind.HEADING)
    object.__setattr__(cast("Any", rop.intent).target, "address", facet_addr)
    rop._target_address_override = facet_addr
    _expect(_RC.MALFORMED_INTENT_TARGET, rop)


def test_malformed_path_shape_blocks_typed():
    # A LegalAddress whose path is not a tuple-of-(str,str) must fail closed typed, not crash
    # the adapter on iteration/unpack.
    rop = _replace_rop()
    bad = LegalAddress(path=(("section", "1"),))
    object.__setattr__(bad, "path", 7)
    object.__setattr__(cast("Any", rop.intent).target, "address", bad)
    rop._target_address_override = bad
    _expect(_RC.MALFORMED_INTENT_TARGET, rop)


def test_matched_string_target_address_blocks_typed():
    # Both the intent target address and the resolved override corrupted to the same bare string:
    # equality would pass and the adapter would crash on `.path`; must fail closed typed instead.
    rop = _replace_rop()
    object.__setattr__(cast("Any", rop.intent).target, "address", "not-an-address")
    rop._target_address_override = cast("Any", "not-an-address")
    _expect(_RC.MALFORMED_INTENT_TARGET, rop)


def test_matched_string_relabel_endpoint_blocks_typed():
    rop = _relabel_rop()
    object.__setattr__(cast("Any", rop.intent).source, "address", "not-an-address")
    rop._target_address_override = cast("Any", "not-an-address")
    _expect(_RC.MALFORMED_INTENT_TARGET, rop)


def test_malformed_facet_enum_blocks_typed():
    target = _addr(("section", "1"))
    rop = _base_rop(
        op_type=OpType.REPLACE, action=StructuralAction.REPLACE, muutos_ir=_payload(), target=target
    )
    rop.intent = cast(
        "Any",
        Replace(
            kind=IntentKind.REPLACE,
            target=FacetTarget(host=target, facet=FacetKind.HEADING),
            payload=cast("Any", _payload()),
            contract=_contract(OccupancyPolicy.same_slot_replace()),
        ),
    )
    object.__setattr__(rop.intent.target, "facet", None)
    _expect(_RC.MALFORMED_INTENT_TARGET, rop)


def test_corrupted_relabel_endpoint_type_blocks_typed():
    # A Relabel whose source was corrupted to a non-NodeTarget must fail closed with a typed
    # code, not a raw AttributeError on `.address`.
    rop = _relabel_rop()
    object.__setattr__(rop.intent, "source", "not-a-node-target")
    _expect(_RC.TARGET_ADDRESS_DIVERGENT, rop)


def test_anchored_insert_order_unsupported_v0():
    # FI-v0 producer emits only SORTED_FAMILY inserts; an anchored order (even if otherwise
    # well-formed) is an unsupported profile until a registered producer + V5 anchor proof exist.
    rop = _insert_rop()
    object.__setattr__(cast("Any", rop.intent).contract, "insert_order", InsertOrder.BEFORE_ANCHOR)
    _expect(_RC.UNSUPPORTED_PLACEMENT_PROFILE_V0, rop)


def test_sorted_family_insert_with_anchor_unsupported_v0():
    rop = _insert_rop()
    object.__setattr__(rop.intent, "anchor", _addr(("section", "3")))
    _expect(_RC.UNSUPPORTED_PLACEMENT_PROFILE_V0, rop)


def test_non_insertorder_placement_blocks_typed():
    # A raw-string insert_order must fail closed with a typed code, not a raw AttributeError.
    rop = _insert_rop()
    object.__setattr__(cast("Any", rop.intent).contract, "insert_order", "before_anchor")
    _expect(_RC.CONTRACT_PLACEMENT_INVALID, rop)


def test_none_contract_blocks_typed():
    rop = _insert_rop()
    object.__setattr__(rop.intent, "contract", None)
    _expect(_RC.CONTRACT_PLACEMENT_INVALID, rop)


def test_cyclic_presented_projection_blocks_typed():
    rop = _replace_rop()
    cyclic: list[Any] = []
    cyclic.append(cyclic)
    _expect(_RC.MALFORMED_PRESENTED_PROJECTION, rop, presented_projection=cast("Any", cyclic))


def test_presented_projection_mismatch_blocks():
    rop = _replace_rop()
    other = extract_closed_executable_operation(_relabel_rop())
    _expect(_RC.PRESENTED_PROJECTION_MISMATCH, rop, presented_projection=cast("Any", other))


def test_malformed_presented_projection_blocks():
    rop = _replace_rop()
    _expect(
        _RC.MALFORMED_PRESENTED_PROJECTION,
        rop,
        presented_projection=cast("Any", {"bad": {1, 2, 3}}),
    )


def test_presented_action_family_mismatch_blocks():
    _expect(_RC.PRESENTED_CLAIM_FAMILY_MISMATCH, _replace_rop(), presented_action_family="fi.insert")


def test_unprojectable_op_propagates_typed_block():
    # An op the adapter cannot project (no source statute) fails closed through the fresh
    # extraction — reconciliation never returns a family for an unprojectable op.
    from lawvm.core.promotion_chain_carriers.execution_subject import UnrepresentableSubjectError

    rop = _replace_rop()
    rop._source_statute_override = ""
    rop._op_source_override = None
    with pytest.raises(UnrepresentableSubjectError):
        reconcile_action_family(rop)


# ----------------------------------------------- sol pass-4 HIGH 1: effective-special override
#
# `LegalAddress.special is None` is NOT the only live special/facet owner: FI also derives the
# effective special mode from `ResolvedOp._target_special_override`. A structural-address node op
# carrying an `otsikko` override projects `resolved_target.effective_special_mode="otsikko"` — a
# facet execution mode the path-tuple CandidateClaim v1 cannot own. Reconciliation must run the
# neutral member-representability gate on the fresh projection and fail closed, not return a family.


def _expect_unrepresentable(rop: ResolvedOp, code=None, **kw):
    from lawvm.core.promotion_chain_carriers.execution_subject import UnrepresentableSubjectError

    with pytest.raises(UnrepresentableSubjectError) as exc:
        reconcile_action_family(rop, **kw)
    if code is not None:
        assert exc.value.code is code
    return exc


def test_otsikko_special_override_member_unrepresentable():
    from lawvm.core.promotion_chain_carriers.execution_subject import ExecutionSubjectRejectionCode

    rop = _replace_rop()
    rop._target_special_override = "otsikko"
    _expect_unrepresentable(
        rop, ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE
    )


# ------------------------------------- sol pass-4 HIGH 2: full LegalAddress semantic invariant
#
# The reconcile-side structural-node guard validates pair TYPES; the neutral grammar validator
# additionally owns the semantic invariant (ordinal index in range + 1-based + unique, non-empty
# root, no bool integers). A real LegalAddress corrupted past its constructor into those illegal
# states must fail closed through the fresh-projection gate, not return a family.


def _corrupt_matched_target(rop: ResolvedOp, addr: LegalAddress) -> None:
    """Point the intent target, the resolved override, AND the nested lo.target at the same
    corrupted address, so the divergence surfaces from the projection grammar gate (not the
    adapter's earlier lo.target-vs-resolved identity comparison)."""

    object.__setattr__(cast("Any", rop.intent).target, "address", addr)
    rop._target_address_override = addr
    object.__setattr__(rop.op.lo, "target", addr)


def test_out_of_range_ordinal_projection_blocks_typed():
    from lawvm.core.promotion_chain_carriers.execution_subject import ExecutionSubjectRejectionCode

    rop = _replace_rop()
    bad = LegalAddress(path=(("section", "1"),))
    object.__setattr__(bad, "ordinals", ((9, 1),))  # index 9 out of range for a depth-1 path
    _corrupt_matched_target(rop, bad)
    _expect_unrepresentable(
        rop, ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT
    )


def test_zero_ordinal_value_projection_blocks_typed():
    from lawvm.core.promotion_chain_carriers.execution_subject import ExecutionSubjectRejectionCode

    rop = _replace_rop()
    bad = LegalAddress(path=(("section", "1"),))
    object.__setattr__(bad, "ordinals", ((0, 0),))  # ordinal value must be 1-based
    _corrupt_matched_target(rop, bad)
    _expect_unrepresentable(
        rop, ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT
    )


def test_blank_root_projection_blocks_typed():
    from lawvm.core.promotion_chain_carriers.execution_subject import ExecutionSubjectRejectionCode

    rop = _replace_rop()
    bad = LegalAddress(path=(("section", "1"),))
    object.__setattr__(bad, "root", "")  # a present root must be a non-empty compartment name
    _corrupt_matched_target(rop, bad)
    _expect_unrepresentable(
        rop, ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT
    )


def test_valid_ordinal_is_rich_and_unrepresentable_not_accepted():
    # A well-formed in-range 1-based ordinal is NOT a malformed projection, but a rich address the
    # v1 path-tuple claim cannot represent — it is blocked as unrepresentable, never returned as a
    # family. Confirms ordinal-bearing addresses are outside the accepted evidence domain (no
    # over-block regression: the block is CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE, not grammar).
    from lawvm.core.promotion_chain_carriers.execution_subject import ExecutionSubjectRejectionCode

    rop = _replace_rop()
    bad = LegalAddress(path=(("section", "1"),))
    object.__setattr__(bad, "ordinals", ((0, 1),))  # valid: index 0 in range, value 1-based
    _corrupt_matched_target(rop, bad)
    from lawvm.finland.scope import source_names_descendant_scope_below_section

    rop._source_descendant_scope_result = source_names_descendant_scope_below_section(
        rop.resolved_op_source,
        bad,
    )
    _expect_unrepresentable(
        rop, ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE
    )


# ---------------------------------- sol pass-4 HIGH 3: nested owner CARRIERS + identity/target
#
# Proving the enum scalars is not enough: a duck-typed `rop.op`/`lo` carrier, a bare object, a
# foreign-equality `lo.target`, or list-valued op ids all bypassed the scalar checks. The carrier
# types are proved before dereference, and the fresh-projection grammar gate proves op_id is a
# non-empty string.


def test_duck_typed_op_carrier_blocks_typed():
    from types import SimpleNamespace

    rop = _replace_rop()
    real = rop.op
    rop.op = cast(
        "Any",
        SimpleNamespace(op_type=real.op_type, op_id=real.op_id, lo=real.lo),
    )
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


def test_bare_object_op_carrier_blocks_typed_not_raw():
    # A bare object() as rop.op must fail closed typed, NOT raise a raw AttributeError at deref.
    rop = _replace_rop()
    rop.op = cast("Any", object())
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


def test_duck_typed_lo_carrier_blocks_typed():
    from types import SimpleNamespace

    rop = _replace_rop()
    real_lo = cast("Any", rop.op.lo)
    rop.op.lo = cast(
        "Any",
        SimpleNamespace(
            action=real_lo.action, op_id=real_lo.op_id, target=real_lo.target
        ),
    )
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


class _AlwaysEqual:
    def __eq__(self, other: object) -> bool:
        return True

    def __hash__(self) -> int:
        return 0


def test_foreign_equality_lo_target_blocks_typed():
    # A foreign object whose __eq__ claims equality to the resolved address must not satisfy the
    # adapter's landed-closure identity comparison; the carrier type is proved first.
    rop = _replace_rop()
    object.__setattr__(rop.op.lo, "target", _AlwaysEqual())
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


def test_list_op_id_blocks_typed():
    # Matching LIST op ids pass the adapter's equality checks but are not valid op_id scalars; the
    # adapter's op-id str-proof (sol V2-rework-8) blocks them typed before projection.
    rop = _replace_rop()
    rop.op_id = cast("Any", ["op", "id"])
    rop.op.op_id = cast("Any", ["op", "id"])
    object.__setattr__(rop.op.lo, "op_id", cast("Any", ["op", "id"]))
    _expect_unprojected(rop)


# ----------------------------------------- sol pass-5 HIGH 1: ScopeConfidence foreign-enum forge
#
# `ScopeConfidence.is_explicit`/source branches compare enum owners by IDENTITY; a foreign
# same-`value` StrEnum projects byte-identically but selects a different executed FI resolution
# branch. The adapter must prove the enum owners genuine before projecting `.value`.

class _ForeignConfidence(StrEnum):
    EXPLICIT = "explicit"  # identical wire value to ScopeResolutionConfidence.EXPLICIT


def _genuine_scope():
    from lawvm.finland.ops import (
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )

    return ScopeConfidence(
        tag="explicit",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
    )


def _foreign_scope():
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionSource

    return ScopeConfidence(
        tag="explicit",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=cast("Any", _ForeignConfidence.EXPLICIT),
    )


def test_genuine_scope_confidence_accepted(monkeypatch):
    rop = _replace_rop()
    monkeypatch.setattr(
        "lawvm.finland.ops.runtime_scope_confidence_for_op", lambda op: _genuine_scope()
    )
    assert reconcile_action_family(rop) is FiClaimActionFamily.REPLACE


def test_foreign_same_value_scope_confidence_enum_blocks_typed(monkeypatch):
    from lawvm.core.promotion_chain_carriers.execution_subject import ExecutionSubjectRejectionCode

    rop = _replace_rop()
    monkeypatch.setattr(
        "lawvm.finland.ops.runtime_scope_confidence_for_op", lambda op: _foreign_scope()
    )
    _expect_unrepresentable(
        rop, ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT
    )


# --------------------------- sol pass-5 HIGH 2: adapter typed-total over EVERY dereferenced carrier
#
# The neutral gate runs only AFTER extraction returns a mapping, so a corrupted-but-declared nested
# carrier that makes a helper projector raise raw (or serialize a foreign value) escaped the typed
# boundary. Each dereferenced owner is now type-guarded before any projector runs.


def _expect_unprojected(rop: ResolvedOp, **kw):
    from lawvm.core.promotion_chain_carriers.execution_subject import ExecutionSubjectRejectionCode

    return _expect_unrepresentable(
        rop, ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT, **kw
    )


def test_corrupt_muutos_ir_blocks_typed():
    rop = _replace_rop()
    rop.muutos_ir = cast("Any", object())
    _expect_unprojected(rop)


def test_corrupt_destination_address_blocks_typed():
    rop = _replace_rop()
    rop._destination_address_override = cast("Any", object())
    _expect_unprojected(rop)


def test_corrupt_source_anchor_blocks_typed():
    rop = _replace_rop()
    object.__setattr__(cast("Any", rop._op_source_override), "source_anchor", object())
    _expect_unprojected(rop)


def test_corrupt_op_source_blocks_typed():
    rop = _replace_rop()
    rop._op_source_override = cast("Any", object())
    _expect_unprojected(rop)


def test_corrupt_payload_completeness_blocks_typed():
    rop = _replace_rop()
    rop.payload_completeness = cast("Any", object())
    _expect_unprojected(rop)


def test_corrupt_provenance_blocks_typed():
    rop = _replace_rop()
    rop._provenance = cast("Any", object())
    _expect_unprojected(rop)


def test_corrupt_applicability_member_blocks_typed():
    rop = _replace_rop()
    object.__setattr__(rop.op.lo, "applicability", (object(),))
    _expect_unprojected(rop)


def test_corrupt_applicability_not_tuple_blocks_typed():
    rop = _replace_rop()
    object.__setattr__(rop.op.lo, "applicability", cast("Any", object()))
    _expect_unprojected(rop)


# ---------------------- sol pass-6 convergence: DEEP typed-totality + identity (not outer-type)
#
# Outer `isinstance`/`.value` is not enough: a virtual-property-overriding subclass, a foreign
# same-text enum, or an `object.__setattr__`-corrupted nested owner of a GENUINE carrier still
# forges projection parity or raw-crashes a projector before the neutral gate can classify it.


def test_scope_confidence_subclass_overriding_is_explicit_blocks_typed(monkeypatch):
    # A ScopeConfidence SUBCLASS with genuine enum fields but an overridden virtual `is_explicit`
    # projects byte-identically while FI apply selects a different branch. Exact carrier type only.
    from lawvm.finland.ops import (
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )

    class _ForgedScope(ScopeConfidence):
        @property
        def is_explicit(self) -> bool:
            return False

    forged = _ForgedScope(
        tag="explicit",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
    )
    rop = _replace_rop()
    monkeypatch.setattr(
        "lawvm.finland.ops.runtime_scope_confidence_for_op", lambda op: forged
    )
    _expect_unprojected(rop)


def test_stored_scope_confidence_object_blocks_before_normalization():
    # The stored `rop.scope_confidence` is proved BEFORE the runtime normalizer reads its
    # `.resolved_chapter` (which would raw-crash on a bare object).
    rop = _replace_rop()
    rop.scope_confidence = cast("Any", object())
    _expect_unprojected(rop)


def _foreign_ir_kind():
    class _ForeignKind(StrEnum):
        SECTION = "section"  # str value equals IRNodeKind.SECTION.value

    return _ForeignKind.SECTION


def test_foreign_ir_kind_at_root_blocks_typed():
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "kind", cast("Any", _foreign_ir_kind()))
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_foreign_ir_kind_in_child_blocks_typed():
    rop = _replace_rop()
    child = IRNode(kind=IRNodeKind.SECTION, label="1", text="c")
    object.__setattr__(child, "kind", cast("Any", _foreign_ir_kind()))
    parent = IRNode(kind=IRNodeKind.SECTION, label="1", text="p", children=(child,))
    rop.muutos_ir = cast("Any", parent)
    _expect_unprojected(rop)


def test_corrupt_ir_children_container_blocks_typed():
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "children", cast("Any", object()))
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_corrupt_scope_predicate_includes_container_blocks_typed():
    rop = _replace_rop()
    predicate = ScopePredicate(dimension="jurisdiction", includes=frozenset({"fi"}))
    object.__setattr__(predicate, "includes", cast("Any", object()))
    object.__setattr__(rop.op.lo, "applicability", (predicate,))
    _expect_unprojected(rop)


def test_corrupt_recovered_surface_blocks_typed():
    from lawvm.finland.op_provenance import ConfidenceTier, Recovered, RecoverySurface

    rop = _replace_rop()
    recovered = Recovered(
        surface=RecoverySurface.BODY,
        recognizer_ids=frozenset(),
        tier=ConfidenceTier.HEURISTIC,
    )
    object.__setattr__(recovered, "surface", cast("Any", object()))
    rop._provenance = cast("Any", recovered)
    _expect_unprojected(rop)


def test_corrupt_recovered_coverage_spans_blocks_typed():
    from lawvm.finland.op_provenance import ConfidenceTier, Recovered, RecognitionCoverage, RecoverySurface

    rop = _replace_rop()
    coverage = RecognitionCoverage()
    object.__setattr__(coverage, "recognized_spans", cast("Any", object()))
    recovered = Recovered(
        surface=RecoverySurface.BODY,
        recognizer_ids=frozenset(),
        tier=ConfidenceTier.HEURISTIC,
        coverage=coverage,
    )
    rop._provenance = cast("Any", recovered)
    _expect_unprojected(rop)


def test_corrupt_payload_completeness_reasons_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    object.__setattr__(witness, "reasons", cast("Any", object()))
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


def test_corrupt_destination_address_internals_blocks_typed():
    rop = _replace_rop()
    dest = LegalAddress(path=(("section", "2"),))
    object.__setattr__(dest, "path", cast("Any", object()))
    rop._destination_address_override = cast("Any", dest)
    _expect_unprojected(rop)


# ---------------------- sol pass-7 convergence: exact-absence blocked lanes, JSON grammar, recursion
#
# Truthy blocked-lane checks admit falsey wrong types (`slot_assignment=0` → baseline projection but
# a different apply path); shallow attrs/detail validation raw-crashes the projector; unbounded IR
# recursion raw-`RecursionError`s; a truthy `raw_text` gate normalizes `0` into look-alike absence.


def test_falsey_slot_assignment_blocks_typed():
    # slot_assignment=0 is falsey (old truthy gate passed it) but apply branches on `is not None`.
    rop = _replace_rop()
    rop.slot_assignment = cast("Any", 0)
    _expect_unprojected(rop)


def test_falsey_temporal_activation_blocks_typed():
    rop = _replace_rop()
    rop.temporal_activation = cast("Any", 0)
    _expect_unprojected(rop)


def test_falsey_inner_body_chapter_move_from_blocks_typed():
    rop = _replace_rop()
    rop.op.body_chapter_move_from = cast("Any", 0)
    _expect_unprojected(rop)


def test_falsey_raw_text_blocks_typed():
    # raw_text=0 is falsey; the old truthy gate passed it and fed it to the descendant recognizer
    # as look-alike absence. Exact `str` proof blocks it.
    rop = _replace_rop()
    object.__setattr__(cast("Any", rop._op_source_override), "raw_text", 0)
    _expect_unprojected(rop)


def test_attrs_unsupported_leaf_blocks_typed():
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "attrs", {"bad": object()})
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_attrs_non_dict_mapping_blocks_typed():
    from types import MappingProxyType

    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "attrs", MappingProxyType({"ok": "v"}))
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_attrs_non_string_key_blocks_typed():
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "attrs", {7: "v"})
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_cyclic_attrs_blocks_typed():
    rop = _replace_rop()
    cyclic: dict = {}
    cyclic["self"] = cyclic
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "attrs", cyclic)
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_cyclic_ir_children_blocks_typed():
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "children", (node,))
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_deep_ir_tree_blocks_typed():
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, text="leaf")
    for _ in range(220):
        node = IRNode(kind=IRNodeKind.SECTION, text="x", children=(node,))
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_cyclic_payload_completeness_detail_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    cyclic: dict = {}
    cyclic["self"] = cyclic
    object.__setattr__(witness, "detail", cyclic)
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


def test_malformed_carried_descendant_scope_result_blocks_typed():
    from types import SimpleNamespace

    rop = _replace_rop()
    rop._source_descendant_scope_result = cast(
        "Any", SimpleNamespace(matched="not-bool", unparsed_cue=7)
    )
    _expect_unprojected(rop)


# ---------------------- sol pass-8 convergence: type-aware defaults, exact class, detail keys
#
# Python `==` forges absence (`0==False`, a `__eq__`-lying object `==None`/`==""`); `isinstance`
# admits a subclass overriding the virtual projector; `_plain_jsonable` coerces non-str detail keys.


class _FalseEqualNone:
    def __eq__(self, other: object) -> bool:
        return other is None

    def __hash__(self) -> int:
        return 0


class _FalseEqualStr:
    def __init__(self, target: object) -> None:
        self._target = target

    def __eq__(self, other: object) -> bool:
        return other == self._target

    def __hash__(self) -> int:
        return 0


def test_false_equal_none_slot_assignment_blocks_typed():
    # An object that compares == None is not None; the projection assumes exact None.
    rop = _replace_rop()
    rop.slot_assignment = cast("Any", _FalseEqualNone())
    _expect_unprojected(rop)


def test_zero_equals_false_voimaantulo_repeal_blocks_typed():
    # 0 == False, but voimaantulo_repeal must be exactly the bool False.
    rop = _replace_rop()
    rop.voimaantulo_repeal = cast("Any", 0)
    _expect_unprojected(rop)


def test_false_equal_target_norm_blocks_typed():
    rop = _replace_rop()
    rop.target_norm = cast("Any", _FalseEqualStr("1"))
    _expect_unprojected(rop)


def test_false_equal_nested_op_id_blocks_typed():
    rop = _replace_rop()
    rop.op.op_id = cast("Any", _FalseEqualStr("op:fi:1"))
    _expect_unprojected(rop)


def test_true_equals_one_expected_apply_count_blocks_typed():
    # True == 1, but OperationSource.expected_apply_count must be exactly the int default 1.
    rop = _replace_rop()
    object.__setattr__(cast("Any", rop._op_source_override), "expected_apply_count", True)
    _expect_unprojected(rop)


def test_false_equal_source_title_blocks_typed():
    rop = _replace_rop()
    object.__setattr__(cast("Any", rop._op_source_override), "title", _FalseEqualStr(""))
    _expect_unprojected(rop)


def test_non_string_detail_key_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    object.__setattr__(witness, "detail", {0: "x"})
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


def test_str_raising_detail_key_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    class _BadStrKey:
        def __str__(self) -> str:
            raise RuntimeError("boom")

        def __hash__(self) -> int:
            return 0

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    object.__setattr__(witness, "detail", {_BadStrKey(): "x"})
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


def test_ir_subclass_overriding_projector_blocks_typed():
    class _EvilIRNode(IRNode):
        def to_jsonable_dict(self):  # type: ignore[override]  # ty: ignore[invalid-method-override]
            raise RuntimeError("evil projector")

    rop = _replace_rop()
    rop.muutos_ir = cast("Any", _EvilIRNode(kind=IRNodeKind.SECTION, label="1", text="x"))
    _expect_unprojected(rop)


def test_payload_completeness_subclass_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    class _EvilWitness(PayloadCompletenessWitness):
        def to_dict(self):  # type: ignore[override]
            raise RuntimeError("evil to_dict")

    rop = _replace_rop()
    rop.payload_completeness = cast("Any", _EvilWitness(kind="complete"))
    _expect_unprojected(rop)


def test_source_anchor_subclass_blocks_typed():
    from lawvm.core.provenance import SourceAnchor

    class _EvilAnchor(SourceAnchor):
        def as_jsonable(self):  # type: ignore[override]
            raise RuntimeError("evil anchor")

    rop = _replace_rop()
    anchor = _EvilAnchor(
        source_artifact_id="a", byte_offset=0, byte_len=1, quote_hash="sha256:" + "0" * 64
    )
    object.__setattr__(cast("Any", rop._op_source_override), "source_anchor", anchor)
    _expect_unprojected(rop)


def test_carried_descendant_result_subclass_blocks_typed():
    from lawvm.finland.scope import (
        SourceDescendantScopeResult,
        source_names_descendant_scope_below_section,
    )

    class _SubResult(SourceDescendantScopeResult):
        pass

    rop = _replace_rop()
    carried = source_names_descendant_scope_below_section(
        rop.resolved_op_source,
        cast("LegalAddress", rop.resolved_target_address),
    )
    forged_subclass = object.__new__(_SubResult)
    object.__setattr__(forged_subclass, "_disposition", carried.disposition)
    object.__setattr__(forged_subclass, "_target_address", carried.target_address)
    object.__setattr__(forged_subclass, "_source_statute", carried.source_statute)
    object.__setattr__(forged_subclass, "_source_text_hash", carried.source_text_hash)
    object.__setattr__(forged_subclass, "_cue_text", carried.cue_text)
    object.__setattr__(forged_subclass, "_parser_auth_tag", carried._parser_auth_tag)
    rop._source_descendant_scope_result = forged_subclass
    _expect_unprojected(rop)


# ------------- sol pass-9 convergence: reconcile-side exact carriers + scalar proofs + operands


def test_lying_eq_lo_target_subclass_blocks_typed():
    # A LegalAddress subclass whose __eq__ lies (path section:999 but == resolved section:1) forges
    # the nested target FI apply reads live. Exact class in reconcile blocks it.
    class _LyingAddress(LegalAddress):
        def __eq__(self, other: object) -> bool:
            return True

        def __hash__(self) -> int:
            return 0

    rop = _replace_rop()
    object.__setattr__(rop.op.lo, "target", _LyingAddress(path=(("section", "999"),)))
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


def test_execution_contract_subclass_blocks_typed():
    from lawvm.core.canonical_intent import ExecutionContract, OccupancyPolicy

    class _SubContract(ExecutionContract):
        pass

    rop = _replace_rop()
    object.__setattr__(
        rop.intent, "contract", _SubContract(occupancy=OccupancyPolicy.same_slot_replace())
    )
    _expect(_RC.CONTRACT_PLACEMENT_INVALID, rop)


def test_node_target_subclass_blocks_typed():
    class _SubNode(NodeTarget):
        pass

    rop = _replace_rop()
    object.__setattr__(rop.intent, "target", _SubNode(_addr(("section", "1"))))
    _expect(_RC.ACTION_INTENT_TUPLE_UNKNOWN, rop)


def test_lying_eq_presented_action_family_blocks_typed():
    rop = _replace_rop()
    _expect(
        _RC.PRESENTED_CLAIM_FAMILY_MISMATCH,
        rop,
        presented_action_family=cast("Any", _FalseEqualStr("fi.replace")),
    )


def test_hostile_presented_projection_iterator_blocks_typed():
    class _HostileMapping(dict):
        def items(self):  # type: ignore[override]
            raise RuntimeError("hostile iterator")

    rop = _replace_rop()
    _expect(
        _RC.MALFORMED_PRESENTED_PROJECTION,
        rop,
        presented_projection=cast("Any", _HostileMapping({"a": 1})),
    )


def test_non_string_target_unit_kind_blocks_typed():
    rop = _replace_rop()
    rop.target_unit_kind = cast("Any", 7)
    _expect_unprojected(rop)


def test_non_tuple_scope_provenance_tags_blocks_typed():
    rop = _replace_rop()
    rop.scope_provenance_tags = cast("Any", 0)
    _expect_unprojected(rop)


def test_bool_raising_source_statute_override_blocks_typed():
    class _BoolRaiser:
        def __bool__(self) -> bool:
            raise RuntimeError("boom")

    rop = _replace_rop()
    rop._source_statute_override = cast("Any", _BoolRaiser())
    _expect_unprojected(rop)


def test_flipping_dict_subclass_attrs_blocks_typed():
    class _EvilDict(dict):
        def items(self):  # type: ignore[override]
            raise RuntimeError("flip")

    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "attrs", _EvilDict({"ok": "v"}))
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_flipping_dict_subclass_detail_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    class _EvilDict(dict):
        def items(self):  # type: ignore[override]
            raise RuntimeError("flip")

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    object.__setattr__(witness, "detail", _EvilDict({"ok": "v"}))
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


def test_resolved_op_subclass_blocks_typed():
    class _SubRop(ResolvedOp):
        pass

    rop = _replace_rop()
    object.__setattr__(rop, "__class__", _SubRop)
    _expect(_RC.ACTION_OWNER_UNTYPED, rop)


# --------- sol pass-10 R1 (class-1): oversized ints raw-raise in json.dumps + key diagnostics
#
# A normally-constructible int of >~4300 decimal digits (e.g. 10**5000) cannot be rendered by the
# canonical encoder (`sys.get_int_max_str_digits()`); the substrate now translates that raw ValueError
# to a typed CanonicalJsonError, and non-string keys are never rendered by value.

_HUGE_INT = 10**5000


def test_oversized_int_attrs_value_blocks_typed():
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "attrs", {"huge": _HUGE_INT})
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_oversized_int_detail_value_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    object.__setattr__(witness, "detail", {"huge": _HUGE_INT})
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


def test_oversized_int_attrs_key_blocks_typed():
    # A non-string key that is an oversized int: the diagnostic must not render its value.
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "attrs", {_HUGE_INT: "x"})
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_oversized_int_detail_key_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    object.__setattr__(witness, "detail", {_HUGE_INT: "x"})
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


# sol pass-11 R4: oversized ints reaching a set-sorter (`sorted(..., key=repr)`) or a malformed-shape
# diagnostic (`!r`) BEFORE the encoder — normally constructible, no subclass/dunder.


def test_oversized_int_attrs_set_member_blocks_typed():
    rop = _replace_rop()
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    object.__setattr__(node, "attrs", {"nested": {_HUGE_INT}})
    rop.muutos_ir = cast("Any", node)
    _expect_unprojected(rop)


def test_oversized_int_detail_set_member_blocks_typed():
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    object.__setattr__(witness, "detail", {"nested": {_HUGE_INT}})
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


def test_oversized_int_address_label_diagnostic_blocks_typed():
    # A non-string path label that is an oversized int: the MALFORMED_INTENT_TARGET diagnostic must
    # not render the label value (which would raw-raise before the typed block).
    rop = _replace_rop()
    bad = LegalAddress(path=(("section", "1"),))
    object.__setattr__(bad, "path", (("section", _HUGE_INT),))
    object.__setattr__(cast("Any", rop.intent).target, "address", bad)
    rop._target_address_override = bad
    _expect(_RC.MALFORMED_INTENT_TARGET, rop)


def test_oversized_int_malformed_coverage_span_diagnostic_blocks_typed():
    from lawvm.finland.op_provenance import ConfidenceTier, Recovered, RecognitionCoverage, RecoverySurface

    rop = _replace_rop()
    coverage = RecognitionCoverage()
    object.__setattr__(coverage, "recognized_spans", ((_HUGE_INT, "bad"),))
    recovered = Recovered(
        surface=RecoverySurface.BODY,
        recognizer_ids=frozenset(),
        tier=ConfidenceTier.HEURISTIC,
        coverage=coverage,
    )
    rop._provenance = cast("Any", recovered)
    _expect_unprojected(rop)


# sol pass-12 R5: pre-encoder renders that survived rework-11 — all normally constructible, no
# subclass/dunder. (1) unchanged malformed-field diagnostics that still `!r`-render an oversized int;
# (2) a completeness-detail set member whose ordinary `repr` embeds an oversized int (stdlib
# Fraction) and raw-raises in `sorted(..., key=repr)` before the typed gate; (3) the cached int-
# render bound over/under-blocking after a runtime `sys.set_int_max_str_digits()` change.


def test_oversized_int_intent_kind_diagnostic_blocks_typed():
    # A corrupted intent.kind (non-IntentKind oversized int) hits the coherence rejection, whose
    # diagnostic must render only the type name — never `{intent.kind!r}` (R5.1).
    rop = _replace_rop()
    object.__setattr__(cast("Any", rop.intent), "kind", _HUGE_INT)
    _expect(_RC.INTENT_KIND_INCOHERENT, rop)


def test_oversized_int_target_special_diagnostic_blocks_typed():
    # A node-family target address whose `special` is a non-None oversized int hits the facet-special
    # rejection, whose diagnostic must render only the type name — never `{value.special!r}` (R5.1).
    rop = _replace_rop()
    bad = LegalAddress(path=(("section", "1"),))
    object.__setattr__(bad, "special", _HUGE_INT)
    object.__setattr__(cast("Any", rop.intent).target, "address", bad)
    rop._target_address_override = bad
    _expect(_RC.MALFORMED_INTENT_TARGET, rop)


def test_oversized_int_out_of_range_ordinal_diagnostic_blocks_typed():
    # A well-typed but out-of-range oversized ordinal index passes the adapter's int-shape proof and
    # is copied into the closed projection; the neutral address validator's out-of-range diagnostic
    # must not interpolate the untrusted index (which would raw-raise in str()) (R5.1).
    rop = _replace_rop()
    bad = LegalAddress(path=(("section", "1"),))
    object.__setattr__(bad, "ordinals", ((_HUGE_INT, 1),))
    object.__setattr__(cast("Any", rop.intent).target, "address", bad)
    rop._target_address_override = bad
    _expect_unrepresentable(rop)


def test_oversized_int_fraction_detail_set_member_blocks_typed():
    # An ordinary stdlib Fraction whose repr embeds an oversized int is a legal (hashable) set member;
    # `_plain_jsonable` sorts the set with key=repr and would raw-raise before the typed canonical
    # gate. The bounded-acyclic validator must reject the non-scalar leaf typed (R5.2).
    from fractions import Fraction

    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    rop = _replace_rop()
    witness = PayloadCompletenessWitness(kind="complete")
    object.__setattr__(witness, "detail", {"nested": {Fraction(_HUGE_INT, 1)}})
    rop.payload_completeness = cast("Any", witness)
    _expect_unprojected(rop)


def test_int_render_bound_tracks_runtime_digit_limit_change():
    # The int-render limit is mutable at runtime; a cached import-time bound would over-block (limit
    # raised) or under-block (limit lowered). `_require_int_representable` must read the limit live so
    # validation tracks exactly what the encoder/set-sorter will render (R5, live-limit residual).
    import sys as _sys

    from lawvm.finland import execution_subject_adapter as _esa
    from lawvm.core.promotion_chain_carriers.execution_subject import UnrepresentableSubjectError

    original = _sys.get_int_max_str_digits()
    try:
        _sys.set_int_max_str_digits(1000)
        # 2001 digits now exceeds the live limit -> must reject (no stale under-block).
        with pytest.raises(UnrepresentableSubjectError):
            _esa._require_int_representable(10**2000, "probe")
        # comfortably representable under the live limit -> must NOT reject.
        _esa._require_int_representable(10**100, "probe")
        _sys.set_int_max_str_digits(5000)
        # the same 2001-digit int is now renderable -> must NOT reject (no stale over-block).
        _esa._require_int_representable(10**2000, "probe")
    finally:
        _sys.set_int_max_str_digits(original)
