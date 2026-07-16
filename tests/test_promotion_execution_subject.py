"""Adversarial pins for the closed execution-subject carrier (consolidation step 3.2).

`ExecutionSubjectDescriptor` binds the exact operation(s) a later ExecutionPermit
may execute, as ONE closed jurisdiction-neutral projection of the late execution
waist (sol reconcile 2026-07-16). It is EVIDENCE ONLY. These tests pin, per sol §7:
every load-bearing payload/target/relocation/temporal/scope-confidence/provenance
value changes the subject; the closed shape is total (missing/surplus key rejected);
non-canonical values reject (never repr); a CandidateClaim v1 path-tuple paired with
a facet/ordinal/compartment address is unrepresentable; ordering is by member_ordinal
via seq_root; and a nested in-place tamper is caught by live recompute.
"""

from __future__ import annotations

import pytest

from lawvm.core.ir import IRNode, LegalAddress, ScopePredicate
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.promotion_chain_carriers import (
    CandidateClaim,
    EffectiveTimeScope,
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    ExecutionSubjectRejectionCode,
    PayloadMaterialityKind,
    SCHEMA_EXECUTION_SUBJECT,
    SubjectKind,
    UnrepresentableSubjectError,
    canonical_json_hash,
    closed_address_projection,
    closed_ir_projection,
    closed_scope_predicate_projection,
)


def _hash(label: str) -> str:
    return canonical_json_hash({"fixture": label})


def _claim(*, candidate_id: str = "candidate:fi:1", target=(("section", "1"),)) -> CandidateClaim:
    return CandidateClaim(
        source_witness_set_id=_hash("source-witness-set"),
        candidate_set_hash=_hash("candidate-set"),
        candidate_id=candidate_id,
        action_family="replace",
        target_address=target,
        target_region=("section:1",),
        payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
        payload_materiality_commitment=_hash("payload"),
        effective_time_scope=EffectiveTimeScope(valid_from="2026-01-01"),
        extent_commitment=_hash("extent"),
        branch_id="actual",
        authority_regime="enacted",
        jurisdiction="fi",
        parser_lineage_id="parser:fi:v1",
        elaborator_lineage_id="elaborator:fi:v1",
        lowerer_lineage_id="lowerer:fi:v1",
        expected_migration_paths=("section:1",),
    )


def _addr(*, path=(("section", "1"),), special=None, ordinals=(), root=None):
    return {
        "path": [[kind, label] for kind, label in path],
        "special": special,
        "ordinals": [[index, ordinal] for index, ordinal in ordinals],
        "root": root,
    }


def _closed_op(
    *,
    primary_ir=None,
    cross_ir=None,
    assigned_subsection_ir=None,
    selected_slot_ir=None,
    sparse_slot_bindings=None,
    payload_completeness=None,
    enacted="2020-01-01",
    effective="2020-02-01",
    expires=None,
    scope_confidence=None,
    execution_provenance=None,
    applicability=None,
    move_destination=None,
    target_special=None,
    target_ordinals=(),
    target_root=None,
):
    default_ir = {"kind": "section", "label": "1", "text": "x", "attrs": {}, "children": []}
    return {
        "operation_identity": {"op_id": "op:fi:1"},
        "execution_action": {"action": "set_subtree"},
        "resolved_target": {
            "address": _addr(special=target_special, ordinals=target_ordinals, root=target_root),
            "target_unit_kind": "section",
            "effective_special_mode": None,
        },
        "resolved_relocation": {
            "destination_address": None,
            "move_destination": move_destination,
        },
        "routing_intent": {
            "kind": "Replace",
            "target_family": "node",
            "target_leaf_kind": "section",
            "target_facet": None,
            "relabel_source": None,
            "relabel_destination": None,
            "move_source": None,
            "move_destination_parent": None,
        },
        "elaboration_bundle": {
            "payload_materiality_kind": "payload",
            "primary_ir": default_ir if primary_ir is None else primary_ir,
            "cross_ir": cross_ir,
            "assigned_subsection_ir": assigned_subsection_ir,
            "selected_slot_ir": selected_slot_ir,
            "sparse_slot_bindings": [] if sparse_slot_bindings is None else sparse_slot_bindings,
            "payload_completeness": payload_completeness,
        },
        "source_execution_slice": {
            "source_statute": "1234/2020",
            "enacted": enacted,
            "effective": effective,
            "expires": expires,
            "source_anchor": None,
            "descendant_scope_result": None,
        },
        "scope_confidence": scope_confidence,
        "execution_provenance": (
            {"variant": "Parsed", "grammar_rule_id": "R1"}
            if execution_provenance is None
            else execution_provenance
        ),
        "applicability": [] if applicability is None else applicability,
    }


def _member(*, ordinal=0, claim=None, closed=None, resolver="rb:" + "a" * 24):
    return ExecutionSubjectMember(
        member_ordinal=ordinal,
        candidate_claim=claim if claim is not None else _claim(),
        resolver_binding_id=resolver,
        closed_executable_operation=closed if closed is not None else _closed_op(),
    )


def _single(closed=None, claim=None):
    return ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(_member(closed=closed, claim=claim),),
    )


# --------------------------------------------------------------------------- basics


def test_schema_id_frozen():
    assert SCHEMA_EXECUTION_SUBJECT == "lawvm.execution_subject.v1"


def test_single_subject_deterministic_and_recomputes():
    a = _single()
    b = _single()
    assert a.execution_subject_root == b.execution_subject_root
    assert a.recompute_root() == a.execution_subject_root


def test_evidence_plane_authorizes_nothing():
    body = _single().to_canonical_dict()
    assert body["authority_plane"] == "evidence"
    assert body["authorizes_mutation"] is False
    assert "replay_authorized" not in body
    member_body = body["members"][0]
    assert member_body["authorizes_mutation"] is False


# --------------------------------------------------------------- closed-shape totality


def test_missing_nested_key_rejected():
    closed = _closed_op()
    del closed["resolved_target"]["effective_special_mode"]
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert (
        exc.value.code
        is ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION
    )


def test_surplus_top_level_key_rejected():
    closed = _closed_op()
    closed["smuggled_runner_input"] = "x"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert (
        exc.value.code
        is ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION
    )


def test_surplus_nested_key_rejected():
    closed = _closed_op()
    closed["elaboration_bundle"]["mystery"] = None
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_noncanonical_float_rejected_never_repr():
    # A float would either be silently accepted by json or repr'd; the carrier must
    # reject it so an adapter is forced to stringify (e.g. a ScopeConfidence score).
    closed = _closed_op(scope_confidence={"tag": "explicit", "confidence": 0.5})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert (
        exc.value.code
        is ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION
    )


def test_noncanonical_set_rejected():
    closed = _closed_op(applicability=[{"dimension": "d", "includes": {"a", "b"}}])
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


# ----------------------------------------- CandidateClaim target representability (§4)


def test_facet_target_unrepresentable():
    closed = _closed_op(target_special="heading")
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert (
        exc.value.code
        is ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE
    )


def test_ordinal_target_unrepresentable():
    closed = _closed_op(target_ordinals=((0, 2),))
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert (
        exc.value.code
        is ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE
    )


def test_compartment_root_target_unrepresentable():
    closed = _closed_op(target_root="supplements")
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert (
        exc.value.code
        is ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE
    )


def test_body_address_with_empty_facet_allowed():
    # FacetKind.NONE projects to "" (no facet); a plain body address must pass.
    member = _member(closed=_closed_op(target_special=""))
    assert member.member_leaf_hash.startswith("sha256:")


# ----------------------------------- every load-bearing field changes the subject (§7)


def _root(**closed_kwargs):
    return _single(closed=_closed_op(**closed_kwargs)).execution_subject_root


def test_mutate_primary_ir_attrs_only_changes_subject():
    base = closed_ir_projection(IRNode(kind=IRNodeKind.SECTION, label="1", text="x"))
    tampered = closed_ir_projection(
        IRNode(kind=IRNodeKind.SECTION, label="1", text="x", attrs={"repealed": "true"})
    )
    assert _root(primary_ir=base) != _root(primary_ir=tampered)


def test_mutate_cross_ir_changes_subject():
    heading = closed_ir_projection(IRNode(kind=IRNodeKind.HEADING, text="Otsikko"))
    assert _root(cross_ir=None) != _root(cross_ir=heading)


def test_swap_selected_slot_node_changes_subject():
    a = closed_ir_projection(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="a"))
    b = closed_ir_projection(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="b"))
    assert _root(selected_slot_ir=a) != _root(selected_slot_ir=b)


def test_change_sparse_binding_changes_subject():
    assert _root(sparse_slot_bindings=[{"slot": "1", "kohta": "a"}]) != _root(
        sparse_slot_bindings=[{"slot": "1", "kohta": "b"}]
    )


def test_change_payload_completeness_changes_subject():
    assert _root(payload_completeness={"complete": True}) != _root(
        payload_completeness={"complete": False}
    )


def test_change_source_enacted_changes_subject():
    assert _root(enacted="2020-01-01") != _root(enacted="2021-01-01")


def test_change_source_effective_changes_subject():
    assert _root(effective="2020-02-01") != _root(effective="2020-03-01")


def test_flip_scope_confidence_changes_subject():
    assert _root(scope_confidence={"tag": "explicit"}) != _root(
        scope_confidence={"tag": "carried"}
    )


def test_add_rebase_recognizer_changes_subject():
    parsed = {"variant": "Parsed", "grammar_rule_id": "R1"}
    recovered = {
        "variant": "Recovered",
        "surface": "s",
        "recognizer_ids": ["REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE"],
        "tier": "1",
    }
    assert _root(execution_provenance=parsed) != _root(execution_provenance=recovered)


def test_change_move_destination_changes_subject():
    dest = closed_address_projection(LegalAddress(path=(("chapter", "3"),)))
    assert _root(move_destination=None) != _root(move_destination=dest)


def test_change_applicability_changes_subject():
    a = closed_scope_predicate_projection((ScopePredicate(dimension="territory", includes=frozenset({"AX"})),))
    assert _root(applicability=[]) != _root(applicability=a)


# ---------------------------------------------- projection helper correctness (§4/§5)


def test_address_projection_is_lossless_over_ordinals_and_root():
    rich = LegalAddress(
        path=(("chapter", "3"), ("section", "1")),
        special=FacetKind.HEADING,
        ordinals=((1, 2),),
        root="supplements",
    )
    proj = closed_address_projection(rich)
    assert proj == {
        "path": [["chapter", "3"], ["section", "1"]],
        "special": "heading",
        "ordinals": [[1, 2]],
        "root": "supplements",
    }
    # An ordinal-free body address differs from the rich one.
    plain = closed_address_projection(LegalAddress(path=(("chapter", "3"), ("section", "1"))))
    assert plain != proj
    assert closed_address_projection(None) is None


def test_applicability_sorts_inner_preserves_outer_order():
    p1 = ScopePredicate(dimension="a", includes=frozenset({"z", "a"}))
    p2 = ScopePredicate(dimension="b", includes=frozenset({"m"}))
    forward = closed_scope_predicate_projection((p1, p2))
    reverse = closed_scope_predicate_projection((p2, p1))
    assert forward == [
        {"dimension": "a", "includes": ["a", "z"]},  # inner sorted
        {"dimension": "b", "includes": ["m"]},
    ]
    assert forward != reverse  # outer order significant


# ------------------------------------------------------ live recompute / tamper (§7)


def test_nested_inplace_tamper_detected_by_recompute():
    closed = _closed_op()
    subject = _single(closed=closed)
    stored = subject.execution_subject_root
    # Mutate the closed projection in place AFTER construction (dict is mutable).
    closed["source_execution_slice"]["effective"] = "2099-12-31"
    assert subject.recompute_root() != stored


def test_member_scalars_bound_to_claim():
    other = _single(claim=_claim(candidate_id="candidate:fi:DIFFERENT"))
    assert other.execution_subject_root != _single().execution_subject_root


# ---------------------------------------------------------- SINGLE / ATOMIC_GROUP


def test_single_rejects_two_members():
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE,
            members=(_member(ordinal=0), _member(ordinal=1)),
        )


def test_single_rejects_atomic_group_id():
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE,
            members=(_member(ordinal=0),),
            atomic_group_id="grp:1",
        )


def test_atomic_group_requires_group_id_and_two_members():
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(kind=SubjectKind.ATOMIC_GROUP, members=(_member(ordinal=0),))
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(
            kind=SubjectKind.ATOMIC_GROUP,
            members=(_member(ordinal=0), _member(ordinal=1, claim=_claim(candidate_id="c2"))),
        )


def test_atomic_group_ordinals_must_be_contiguous():
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(
            kind=SubjectKind.ATOMIC_GROUP,
            members=(_member(ordinal=0), _member(ordinal=2, claim=_claim(candidate_id="c2"))),
            atomic_group_id="grp:1",
        )


def test_atomic_group_ordering_by_ordinal_is_canonical():
    m0 = _member(ordinal=0)
    m1 = _member(ordinal=1, claim=_claim(candidate_id="c2"))
    forward = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP, members=(m0, m1), atomic_group_id="grp:1"
    )
    reverse = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP, members=(m1, m0), atomic_group_id="grp:1"
    )
    # Input order is irrelevant (members sorted by ordinal) → same root.
    assert forward.execution_subject_root == reverse.execution_subject_root


def test_swapping_member_ordinals_changes_root():
    claim_b = _claim(candidate_id="c2")
    base = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(_member(ordinal=0), _member(ordinal=1, claim=claim_b)),
        atomic_group_id="grp:1",
    )
    swapped = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(_member(ordinal=1), _member(ordinal=0, claim=claim_b)),
        atomic_group_id="grp:1",
    )
    # Order is significant (seq_root): swapping which op is first changes the subject.
    assert base.execution_subject_root != swapped.execution_subject_root
