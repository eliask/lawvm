"""Adversarial pins for the closed execution-subject carrier (consolidation step 3.2).

`ExecutionSubjectDescriptor` binds the exact operation(s) a later ExecutionPermit
may execute, as ONE closed jurisdiction-neutral projection of the late execution
waist (after adversarial closure of its carrier invariants). EVIDENCE
ONLY. These tests pin: immutable identity (no member→descriptor tamper window);
deep grammar closure (degenerate address / malformed IR / partial subrecords
rejected); claim⟂projection denotation (a claim cannot bind an unrelated operation);
representability across EVERY executable address lane; non-canonical rejection
(never repr); ordering by member_ordinal via seq_root; and live-recompute tamper
detection.
"""

import copy
import dataclasses as dc
import json
from typing import cast

import pytest

import lawvm.core.promotion_chain_carriers.execution_subject as execution_subject_module
from lawvm.core.execution_authorization import (
    AssessmentVerdict,
    ExecutionAuthorization,
)
from lawvm.core.ir import (
    IRNode,
    LEGAL_OPERATION_OCCURRENCE_IDENTITY_ONLY_FIELDS,
    LegalAddress,
    LegalOperation,
    OperationOccurrenceDerivation,
    ParameterUpdateSpec,
    ScopePredicate,
    TextSelector,
    TextSplitChildSpec,
    TextSplitSpec,
    TargetVersionDependency,
)
from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    ExecutionSubjectRejectionCode,
    SubjectKind,
    UnrepresentableSubjectError,
    applicability_extent_commitment,
    closed_address_projection,
    closed_ir_projection,
    closed_legal_operation_projection,
    closed_scope_predicate_projection,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    SCHEMA_EXECUTION_SUBJECT,
    canonical_json_hash,
)
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    execution_subject_root_from_canonical_projection,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes

_UNREPRESENTABLE = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION
_UNREPR_ADDR = ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE
_CLAIM_MISMATCH = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_CLAIM_PROJECTION_MISMATCH
_INTERNAL = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_INTERNAL_PROJECTION_INCONSISTENT

def _hash(label: str) -> str:
    return canonical_json_hash({"fixture": label})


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
    destination_address=None,
    routing_overrides=None,
    payload_kind="payload",
    target_special=None,
    target_ordinals=(),
    target_root=None,
    target_path=(("section", "1"),),
    effective_special_mode=None,
):
    default_ir = {"kind": "section", "label": "1", "text": "x", "attrs": {}, "children": []}
    routing = {
        "kind": "Replace",
        "target_family": "node",
        "target_leaf_kind": target_path[-1][0],
        "target_facet": None,
        "relabel_source": None,
        "relabel_destination": None,
        "move_source": None,
        "move_destination_parent": None,
    }
    if routing_overrides:
        routing.update(routing_overrides)
    return {
        "projection_schema": {
            "adapter_id": "fi.execution_subject_adapter",
            "adapter_version": "v0",
            "read_set_manifest_id": "fi.read_set.v0",
        },
        "operation_identity": {
            "op_id": "op:fi:1",
            "amendment_op_id": "op:fi:1",
            "legal_operation_id": "",
            "intrinsic_operation_id": "fi-op:v1:sha256:" + "1" * 64,
            "intrinsic_identity_schema": "lawvm.fi.legal_operation_intrinsic_id.v1",
            "intrinsic_identity_role": "source_local_evidence_not_replay_key",
            "qualification_residual_code": "SOURCE_ARTIFACT_DIGEST_UNBOUND",
        },
        "execution_action": {"action": "set_subtree"},
        "mutation_boundary_binding": {
            "legal_operation_projection_hash": _hash("legal-operation"),
            "strip_root_prefix": [],
            "recipe_id": "lawvm.mutation_boundary.verify_per_op.v1",
        },
        "resolved_target": {
            "address": _addr(
                path=target_path, special=target_special, ordinals=target_ordinals, root=target_root
            ),
            "target_unit_kind": "section",
            "effective_special_mode": effective_special_mode,
        },
        "resolved_relocation": {
            "destination_address": destination_address,
            "move_destination": move_destination,
        },
        "routing_intent": routing,
        "elaboration_bundle": {
            "payload_materiality_kind": payload_kind,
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
            "operation_source_title": "",
            "resolved_source_issue_date": "",
            "resolved_source_title": "",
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


def _claim_for(
    closed,
    *,
    target=(("section", "1"),),
    action_family="replace",
    payload_kind=PayloadMaterialityKind.PAYLOAD,
    candidate_id="candidate:fi:1",
    payload_commitment=None,
    extent_commitment=None,
) -> CandidateClaim:
    return CandidateClaim(
        source_witness_set_id=_hash("source-witness-set"),
        candidate_set_hash=_hash("candidate-set"),
        candidate=CandidateRecord(
            candidate_id=candidate_id,
            action_family=action_family,
            target_address=target,
            target_region=("section:1",),
            payload_materiality_kind=payload_kind,
            payload_materiality_commitment=payload_commitment
            if payload_commitment is not None
            else elaborated_payload_commitment(closed["elaboration_bundle"]),
            effective_time_scope=EffectiveTimeScope(valid_from="2026-01-01"),
            extent_commitment=extent_commitment
            if extent_commitment is not None
            else applicability_extent_commitment(closed["applicability"]),
            branch_id="actual",
            authority_regime="enacted",
            jurisdiction="fi",
            expected_migration_paths=("section:1",),
        ),
        parser_lineage_id="parser:fi:v1",
        elaborator_lineage_id="elaborator:fi:v1",
        lowerer_lineage_id="lowerer:fi:v1",
    )


def _member(*, ordinal=0, closed=None, claim=None, resolver="rb:" + "a" * 24, **claim_kwargs):
    closed = _closed_op() if closed is None else closed
    if claim is None:
        claim = _claim_for(closed, **claim_kwargs)
    return ExecutionSubjectMember(
        member_ordinal=ordinal,
        candidate_claim=claim,
        resolver_binding_id=resolver,
        closed_executable_operation=closed,
    )


def _single(closed=None, claim=None, **claim_kwargs):
    return ExecutionSubjectDescriptor(
        kind=SubjectKind.SINGLE,
        members=(_member(closed=closed, claim=claim, **claim_kwargs),),
    )


def _root(**closed_kwargs):
    return _single(closed=_closed_op(**closed_kwargs)).execution_subject_root


# --------------------------------------------------------------------------- basics


def test_detached_projection_recomputes_subject_root_without_trusting_caches() -> None:
    subject = _single()
    projection = subject.to_canonical_dict()

    assert execution_subject_root_from_canonical_projection(projection) == (
        subject.execution_subject_root
    )

    stale_root = copy.deepcopy(projection)
    stale_root["execution_subject_root"] = _hash("stale-subject")
    with pytest.raises(ValueError, match="root is stale"):
        execution_subject_root_from_canonical_projection(stale_root)

    stale_member = copy.deepcopy(projection)
    stale_member["members"][0]["candidate_id"] = "forged-candidate"
    with pytest.raises(ValueError, match="stale leaf hash"):
        execution_subject_root_from_canonical_projection(stale_member)


def test_schema_id_frozen():
    assert SCHEMA_EXECUTION_SUBJECT == "lawvm.execution_subject.v4"


def test_closed_legal_operation_projection_binds_every_core_owned_lane():
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="replacement")
    operation = LegalOperation(
        op_id="op:1",
        sequence=7,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=payload,
        source=OperationSource(
            statute_id="2/2020",
            enacted="2020-01-01",
            effective="2020-02-01",
        ),
        applicability=(ScopePredicate("territory", frozenset({"AX"})),),
        group_id="group:1",
        raw_text="replaces section 1",
        target_version_dependency=TargetVersionDependency(
            source_statute_id="1/2020",
            target=LegalAddress(path=(("section", "1"),)),
            rule_id="test.target_version",
            source_span=(2, 4),
        ),
        parameter_update=ParameterUpdateSpec(
            rule_id="test.parameter_update",
            kind="quantity",
            before_value="2",
            after_value="3",
            source_clause_digest="digest",
        ),
    )
    projection = closed_legal_operation_projection(operation)
    # ``range_migration`` is an additive optional projection lane: ordinary
    # operations intentionally omit it so their v1 identity bytes remain
    # stable, while populated range riders are committed and validated.
    assert set(projection) | {"range_migration"} == (
        {
            field.name for field in dc.fields(LegalOperation)
        }
        - LEGAL_OPERATION_OCCURRENCE_IDENTITY_ONLY_FIELDS
    )
    assert projection.get("range_migration") is None
    assert projection["op_id"] == "op:1"
    assert projection["sequence"] == 7
    assert projection["payload"] == payload.to_jsonable_dict()
    assert projection["applicability"] == [
        {"dimension": "territory", "includes": ["AX"]}
    ]
    assert projection["group_id"] == "group:1"
    assert projection["raw_text"] == "replaces section 1"
    assert projection["target_version_dependency"] == {
        "source_statute_id": "1/2020",
        "target": {
            "path": [["section", "1"]],
            "special": None,
            "ordinals": [],
            "root": None,
        },
        "rule_id": "test.target_version",
        "source_span": [2, 4],
    }
    assert projection["parameter_update"] == {
        "rule_id": "test.parameter_update",
        "kind": "quantity",
        "before_value": "2",
        "after_value": "3",
        "source_clause_digest": "digest",
    }
    changed = dc.replace(operation, sequence=8)
    assert closed_legal_operation_projection(changed) != projection
    assert operation.target_version_dependency is not None
    changed_dependency = dc.replace(
        operation,
        target_version_dependency=dc.replace(
            operation.target_version_dependency,
            source_statute_id="3/2020",
        ),
    )
    assert closed_legal_operation_projection(changed_dependency) != projection

    occurrence_derived = dc.replace(
        operation,
        producer_occurrence_derivation=OperationOccurrenceDerivation(
            rule_id="test.generated_parent_effect.v1",
            parent_effect_id=f"sha256:{'a' * 64}",
            parent_action=operation.action,
            parent_target=operation.target,
        ),
    )
    assert occurrence_derived == operation
    assert closed_legal_operation_projection(occurrence_derived) == projection


def test_closed_legal_operation_projection_binds_populated_renumber_text_split():
    split = TextSplitSpec(
        prefix_selector=TextSelector(match_text="intro"),
        children=(TextSplitChildSpec(kind=IRNodeKind.SUBSECTION, label="1"),),
        source_rule_id="fi.test.renumber_split",
    )
    operation = LegalOperation(
        op_id="op:split",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "1"),)),
        text_split=split,
    )
    without_split = dc.replace(operation, text_split=None)

    with_split = closed_legal_operation_projection(operation)
    without = closed_legal_operation_projection(without_split)

    assert with_split["text_split"] is not None
    assert without["text_split"] is None
    assert canonical_json_hash(with_split) != canonical_json_hash(without)


def test_closed_legal_operation_projection_commits_non_authorizing_range_rider():
    source = LegalAddress(
        path=(("chapter", "1"), ("section", "8")),
        ordinals=((1, 2),),
    )
    destination = LegalAddress(
        path=(("chapter", "1"), ("section", "9")),
    )
    operation = LegalOperation(
        op_id="op:range",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=source,
        destination=destination,
        range_migration=RangeMigrationSpec(
            steps=(RangeMigrationStep(source=source, destination=destination),)
        ),
    )
    projection = closed_legal_operation_projection(operation)
    rider = cast("dict[str, JsonValue]", projection["range_migration"])
    assert rider["replay_authorized"] is False
    steps = cast("list[JsonValue]", rider["steps"])
    first_step = cast("dict[str, JsonValue]", steps[0])
    source = cast("dict[str, JsonValue]", first_step["source"])
    assert source["ordinals"] == [[1, 2]]


def test_closed_legal_operation_projection_captures_transitive_projectors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = LegalAddress(path=(("chapter", "1"), ("section", "8")))
    destination = LegalAddress(path=(("chapter", "1"), ("section", "9")))
    operation = LegalOperation(
        op_id="op:captured-projectors",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=source,
        destination=destination,
        payload=IRNode(kind=IRNodeKind.SECTION, label="9", text="replacement"),
        source=OperationSource(
            statute_id="2/2020",
            source_anchor=SourceAnchor(
                source_artifact_id="artifact:2/2020",
                byte_offset=4,
                byte_len=11,
                quote_hash=f"sha256:{'a' * 64}",
            ),
        ),
        execution_authorization=ExecutionAuthorization(
            assessment_verdict=AssessmentVerdict.SATISFIED,
            authorization_status="promoted",
            authorization_rule_id="test.captured_projectors",
            owner_phase="promotion_subject_test",
            strict_disposition="block",
            safe_default="skip_until_phase_local_admission",
        ),
        range_migration=RangeMigrationSpec(
            steps=(RangeMigrationStep(source=source, destination=destination),)
        ),
    )
    baseline = canonical_json_bytes(closed_legal_operation_projection(operation))
    calls: dict[str, int] = {}

    def _replacement(name: str):
        def replacement(*_args: object, **_kwargs: object) -> dict[str, JsonValue]:
            calls[name] = calls.get(name, 0) + 1
            return {"replacement": name}

        return replacement

    for owner, name in (
        (SourceAnchor, "as_jsonable"),
        (IRNode, "to_jsonable_dict"),
        (ExecutionAuthorization, "to_dict"),
        (RangeMigrationSpec, "as_dict"),
        (RangeMigrationStep, "as_dict"),
    ):
        monkeypatch.setattr(owner, name, _replacement(f"{owner.__name__}.{name}"))
    for name in (
        "closed_address_projection",
        "closed_ir_projection",
        "closed_scope_predicate_projection",
        "closed_source_anchor_projection",
    ):
        monkeypatch.setattr(
            execution_subject_module,
            name,
            _replacement(f"execution_subject.{name}"),
        )

    assert canonical_json_bytes(closed_legal_operation_projection(operation)) == baseline
    assert calls == {}


def test_closed_legal_operation_projection_rejects_frontend_private_scope():
    operation = LegalOperation(
        op_id="op:1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
    )
    object.__setattr__(operation, "scope_confidence", object())
    with pytest.raises(TypeError, match="frontend-private scope_confidence"):
        closed_legal_operation_projection(operation)


def test_single_subject_deterministic_and_recomputes():
    a = _single()
    b = _single()
    assert a.execution_subject_root == b.execution_subject_root
    assert a.recompute_root() == a.execution_subject_root


def test_evidence_plane_authorizes_nothing():
    body = _single().to_canonical_dict()
    assert body["authority_plane"] == "evidence"
    assert body["authorizes_mutation"] is False
    assert "effect_execution_authorization" not in body
    assert body["members"][0]["authorizes_mutation"] is False


# --------------------------------------------------------------- closed-shape totality


def test_missing_nested_key_rejected():
    closed = _closed_op()
    del closed["resolved_target"]["effective_special_mode"]
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPRESENTABLE


def test_surplus_top_level_key_rejected():
    closed = _closed_op()
    closed["smuggled_runner_input"] = "x"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPRESENTABLE


def test_v2_projection_without_boundary_binding_has_no_automatic_crosswalk() -> None:
    closed = _closed_op()
    del closed["mutation_boundary_binding"]
    closed["projection_schema"]["adapter_version"] = "v5"
    closed["projection_schema"]["read_set_manifest_id"] = (
        "fi.execution_subject_read_set.v4"
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPRESENTABLE
    assert "missing keys ['mutation_boundary_binding']" in str(exc.value)


def test_surplus_nested_key_rejected():
    closed = _closed_op()
    closed["elaboration_bundle"]["mystery"] = None
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_missing_projection_schema_rejected():
    closed = _closed_op()
    del closed["projection_schema"]
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPRESENTABLE


def test_empty_projection_schema_value_rejected():
    closed = _closed_op()
    closed["projection_schema"]["adapter_id"] = "  "
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_unknown_mutation_boundary_recipe_rejected() -> None:
    closed = _closed_op()
    closed["mutation_boundary_binding"]["recipe_id"] = "fi.decorative-recipe"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPRESENTABLE


def test_malformed_mutation_boundary_prefix_rejected() -> None:
    closed = _closed_op()
    closed["mutation_boundary_binding"]["strip_root_prefix"] = [["   ", "label"]]
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPRESENTABLE


# ---------------------------------------------------- deep grammar closure (HIGH 2)


def test_degenerate_empty_address_rejected():
    closed = _closed_op()
    closed["resolved_target"]["address"] = {}
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_address_missing_key_rejected():
    closed = _closed_op()
    del closed["resolved_target"]["address"]["ordinals"]
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_malformed_ir_node_rejected():
    closed = _closed_op()
    closed["elaboration_bundle"]["primary_ir"] = {"kind": "section"}  # missing keys
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_ir_child_recursively_validated():
    closed = _closed_op()
    closed["elaboration_bundle"]["primary_ir"] = {
        "kind": "section",
        "label": "1",
        "text": "x",
        "attrs": {},
        "children": [{"kind": "subsection"}],  # malformed child
    }
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_provenance_missing_variant_rejected():
    closed = _closed_op(execution_provenance={"grammar_rule_id": "R1"})
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_unsorted_applicability_includes_rejected():
    closed = _closed_op(applicability=[{"dimension": "d", "includes": ["z", "a"]}])
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_empty_applicability_dimension_rejected():
    closed = _closed_op(applicability=[{"dimension": "", "includes": ["a"]}])
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_duplicate_applicability_includes_rejected():
    closed = _closed_op(applicability=[{"dimension": "d", "includes": ["a", "a"]}])
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_empty_op_id_rejected():
    closed = _closed_op()
    closed["operation_identity"]["op_id"] = ""
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_intrinsic_identity_evidence_requires_qualification_residual():
    closed = _closed_op()
    identity = closed["operation_identity"]
    identity["qualification_residual_code"] = ""
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_empty_target_family_rejected():
    closed = _closed_op(routing_overrides={"target_family": ""})
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_integer_source_anchor_rejected():
    # HIGH 1: the core SourceAnchor lane has an exact grammar; an integer is not it.
    closed = _closed_op()
    closed["source_execution_slice"]["source_anchor"] = 42
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_partial_source_anchor_rejected():
    closed = _closed_op()
    closed["source_execution_slice"]["source_anchor"] = {"source_artifact_id": "a"}
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_well_formed_source_anchor_accepted():
    closed = _closed_op()
    closed["source_execution_slice"]["source_anchor"] = {
        "source_artifact_id": "he:1/2023",
        "span_unit": "byte",
        "byte_offset": 10,
        "byte_len": 5,
        "quote_hash": "sha256:" + "ab" * 32,
    }
    assert _member(closed=closed).member_leaf_hash.startswith("sha256:")


def test_noncanonical_float_rejected_never_repr():
    closed = _closed_op(scope_confidence={"tag": "explicit", "confidence": 0.5})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPRESENTABLE


def test_noncanonical_set_rejected():
    closed = _closed_op()
    closed["scope_confidence"] = {"tags": {"a", "b"}}
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


# ---------------------------- CandidateClaim target representability, all lanes (§4/HIGH 4)


def test_facet_target_unrepresentable():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(target_special="heading"))
    assert exc.value.code is _UNREPR_ADDR


def test_ordinal_target_unrepresentable():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(target_ordinals=((0, 2),)))
    assert exc.value.code is _UNREPR_ADDR


def test_compartment_root_target_unrepresentable():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(target_root="supplements"))
    assert exc.value.code is _UNREPR_ADDR


def test_effective_special_mode_unrepresentable():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(effective_special_mode="heading_before"))
    assert exc.value.code is _UNREPR_ADDR


def test_rich_destination_address_unrepresentable():
    # HIGH 4: a rich address hiding in the relocation lane must also be caught.
    closed = _closed_op(destination_address=_addr(path=(("chapter", "3"),), special="heading"))
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPR_ADDR


def test_rich_move_destination_parent_unrepresentable():
    closed = _closed_op(
        routing_overrides={"move_destination_parent": _addr(path=(("chapter", "3"),), ordinals=((0, 2),))}
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPR_ADDR


def test_coherent_facet_target_unrepresentable():
    # A COHERENT facet target (concrete facet mirror) is v1-UNREPRESENTABLE (the claim
    # carries no facet discriminator), NOT an internal contradiction.
    closed = _closed_op(routing_overrides={"target_family": "facet", "target_facet": "heading"})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPR_ADDR


def test_facet_family_without_concrete_mirror_is_internal_contradiction():
    # facet family + null facet mirror is INCOHERENT (a projection contradiction).
    closed = _closed_op(routing_overrides={"target_family": "facet", "target_facet": None})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_facet_family_with_sentinel_facet_is_internal_contradiction():
    # NONE ("") / WHOLE_ACT are not concrete facets for a facet-family target.
    closed = _closed_op(routing_overrides={"target_family": "facet", "target_facet": ""})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_text_family_with_facet_mirror_is_internal_contradiction():
    closed = _closed_op(routing_overrides={"target_family": "text", "target_facet": "heading"})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_mixed_defect_contradiction_wins_over_rich_address():
    # A record that is both family/facet-contradictory and address-rich must report
    # the internal contradiction first (coherence is checked before richness).
    closed = _closed_op(
        target_special="heading",  # rich target address
        routing_overrides={"target_family": "facet", "target_facet": None},  # incoherent facet
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_mixed_defect_contradiction_wins_over_effective_special_mode():
    closed = _closed_op(
        effective_special_mode="heading_before",  # rich execution mode
        routing_overrides={"target_family": "text", "target_facet": "heading"},  # incoherent text
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_text_family_unrepresentable():
    closed = _closed_op(routing_overrides={"target_family": "text"})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPR_ADDR


def test_facet_on_node_family_is_internal_contradiction():
    # A facet mirror set on a node-family target is a projection contradiction.
    closed = _closed_op(routing_overrides={"target_facet": "heading"})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_null_leaf_kind_mirror_rejected():
    # HIGH 3: a null routing leaf mirror leaves a duplicated authority uncollapsed.
    closed = _closed_op(routing_overrides={"target_leaf_kind": None})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_target_unit_kind_absent_from_path_rejected():
    closed = _closed_op(routing_overrides={"target_leaf_kind": "section"})
    closed["resolved_target"]["target_unit_kind"] = "chapter"  # not in a section-only path
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_plain_relocation_containment_deferred_to_adapter():
    # A plain (facet-free) relocation destination is REPRESENTABLE by a v1 path-tuple
    # claim, so it passes this carrier even though it is unrelated to the claim's target
    # region. Whether that destination is AUTHORIZED by the claim's target/migration/
    # recovery/editorial regions is a containment proof DEFERRED to the FI adapter +
    # consumption seam (step 3.2b, residual 5); the neutral carrier rules only on
    # representability.
    closed = _closed_op(destination_address=_addr(path=(("chapter", "3"),)))
    assert _member(closed=closed).member_leaf_hash.startswith("sha256:")


# ---------- deferred-to-3.2b boundary pins (accepted here = EVIDENCE ONLY, not authority)


def test_invented_projection_schema_tag_accepted_evidence_only():
    # Residual 1: proving the named adapter actually ran (registry/read-set tie to the
    # transition context) needs inputs this carrier does not hold. An invented tag is
    # accepted as evidence and MUST be rejected at 3.2b, not here.
    closed = _closed_op()
    closed["projection_schema"] = {
        "adapter_id": "invented",
        "adapter_version": "bogus",
        "read_set_manifest_id": "not-a-manifest",
    }
    assert _member(closed=closed).member_leaf_hash.startswith("sha256:")


def test_arbitrary_resolver_binding_id_accepted_evidence_only():
    # Residual 4: recomputing binding_id_for + resolved-path/region containment needs the
    # full ResolverBinding, which this carrier does not hold. An arbitrary id is accepted
    # as evidence; the 3.2b builder/verifier must recompute and reject a forged id.
    assert _member(resolver="rb:invented").member_leaf_hash.startswith("sha256:")


def test_caller_matched_claim_bundle_consistent_not_authoritative():
    # Residual 3: a claim whose commitments match a caller-built bundle is CONSISTENT here
    # (hashing two mutually-fabricated objects), but only AUTHORITATIVE once the 3.2b
    # consumer proves the claim is the unique accepted CandidateRecord of a closed set and
    # both were reconstructed from the independent late waist.
    assert _member().member_leaf_hash.startswith("sha256:")


def test_three_way_reelaboration_and_independent_reconstruction_deferred_to_consumption():
    # Residual 6: a self-consistent descriptor constructs from a SINGLE self-presented
    # projection, with NO dry-run ResolvedOp, NO pre-apply ResolvedOp, and no pinned
    # parser/elaborator/lowerer/context. Its recompute_root() equalling its stored root is
    # only local self-consistency; it is NOT the deferred three-way proof (subject leaf ==
    # dry-run extracted leaf == immediately-pre-apply extracted leaf) that the permit
    # consumption seam MUST enforce (blocking EXECUTION_SUBJECT_REELABORATION_MISMATCH
    # before any tree write / nonce consumption). This carrier cannot and does not perform
    # it; it remains evidence-only.
    subject = _single()
    assert subject.recompute_root() == subject.execution_subject_root  # local self-consistency ONLY
    body = subject.to_canonical_dict()
    assert body["authorizes_mutation"] is False  # never authority on possession alone


def test_empty_facet_none_unrepresentable():
    # FacetKind.NONE ("") is a non-null special LegalAddress distinguishes; v1 claim cannot.
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(target_special=""))
    assert exc.value.code is _UNREPR_ADDR


def test_invalid_special_value_rejected():
    # A special that is not a FacetKind value is malformed grammar, not a rich address.
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(target_special="bogus"))
    assert exc.value.code is _UNREPRESENTABLE


def test_out_of_range_ordinal_index_rejected():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(target_ordinals=((5, 1),)))  # path depth 1
    assert exc.value.code is _UNREPRESENTABLE


def test_zero_ordinal_value_rejected():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(target_ordinals=((0, 0),)))
    assert exc.value.code is _UNREPRESENTABLE


def test_empty_compartment_root_rejected():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(target_root=""))
    assert exc.value.code is _UNREPRESENTABLE


def test_invalid_target_unit_kind_rejected():
    closed = _closed_op()
    closed["resolved_target"]["target_unit_kind"] = "banana"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _UNREPRESENTABLE


def test_invalid_routing_kind_rejected():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(routing_overrides={"kind": "Invented"}))
    assert exc.value.code is _UNREPRESENTABLE


def test_invalid_ir_kind_rejected():
    closed = _closed_op()
    closed["elaboration_bundle"]["primary_ir"]["kind"] = "invented"
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_empty_applicability_include_rejected():
    closed = _closed_op(applicability=[{"dimension": "d", "includes": [""]}])
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_invalid_span_unit_rejected():
    closed = _closed_op()
    closed["source_execution_slice"]["source_anchor"] = {
        "source_artifact_id": "a",
        "span_unit": "characters",
        "byte_offset": 0,
        "byte_len": 1,
        "quote_hash": "sha256:" + "ab" * 32,
    }
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_bad_quote_hash_rejected():
    closed = _closed_op()
    closed["source_execution_slice"]["source_anchor"] = {
        "source_artifact_id": "a",
        "span_unit": "byte",
        "byte_offset": 0,
        "byte_len": 1,
        "quote_hash": "sha256:x",
    }
    with pytest.raises(UnrepresentableSubjectError):
        _member(closed=closed)


def test_empty_enacted_and_effective_allowed():
    # Typed default-empty source timing is a load-bearing absence, not malformed grammar.
    assert _member(
        closed=_closed_op(enacted="", effective="")
    ).member_leaf_hash.startswith("sha256:")


def test_nested_foreign_mapping_subclass_rejected_before_commitment():
    class DivergentItems(dict[str, object]):
        def items(self):
            return (("substituted", "payload"),)

    closed = _closed_op(
        scope_confidence={
            "tag": "explicit",
            "foreign_nested": DivergentItems({"validated": "payload"}),
        }
    )
    claim = _claim_for(closed)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed, claim=claim)
    assert exc.value.code is _UNREPRESENTABLE


# ------------------------------------- claim ⟂ projection denotation (HIGH 3)


def test_claim_target_path_mismatch_rejected():
    closed = _closed_op(target_path=(("section", "999"),))
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed, target=(("section", "1"),))
    assert exc.value.code is _CLAIM_MISMATCH


def test_action_family_reconciliation_deferred_to_adapter():
    # `.lower()` string equality is neither necessary nor sufficient as
    # action lowering, so it is NOT enforced in neutral core — a claim family that
    # differs from the routing kind spelling is accepted here (the FI adapter proves the
    # typed action mapping at step 3.2b). This pins the intentional non-enforcement.
    assert _member(closed=_closed_op(), action_family="renumber").member_leaf_hash.startswith(
        "sha256:"
    )


def test_routing_leaf_kind_mismatch_rejected():
    closed = _closed_op(routing_overrides={"target_leaf_kind": "chapter"})
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=closed)
    assert exc.value.code is _INTERNAL


def test_claim_payload_kind_mismatch_rejected():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(payload_kind="payload"), payload_kind=PayloadMaterialityKind.TOMBSTONE)
    assert exc.value.code is _CLAIM_MISMATCH


def test_claim_payload_commitment_mismatch_rejected():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(), payload_commitment=_hash("unrelated-payload"))
    assert exc.value.code is _CLAIM_MISMATCH


def test_claim_extent_commitment_mismatch_rejected():
    with pytest.raises(UnrepresentableSubjectError) as exc:
        _member(closed=_closed_op(), extent_commitment=_hash("unrelated-extent"))
    assert exc.value.code is _CLAIM_MISMATCH


def test_well_formed_claim_and_projection_accepted():
    # Applicability that actually binds, with matching claim commitments.
    applic = closed_scope_predicate_projection(
        (ScopePredicate(dimension="territory", includes=frozenset({"AX"})),)
    )
    closed = _closed_op(applicability=applic)
    assert _member(closed=closed).member_leaf_hash.startswith("sha256:")


# ----------------------------------- every load-bearing field changes the subject (§7)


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
    assert _root(scope_confidence={"tag": "explicit"}) != _root(scope_confidence={"tag": "carried"})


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
    a = closed_scope_predicate_projection(
        (ScopePredicate(dimension="territory", includes=frozenset({"AX"})),)
    )
    # Each side gets a claim whose extent commitment matches its own applicability.
    left = _single(closed=_closed_op(applicability=[])).execution_subject_root
    right = _single(closed=_closed_op(applicability=a)).execution_subject_root
    assert left != right


# ---------------------------------------------- projection helper correctness (§4/§5)


def test_address_projection_is_lossless_over_ordinals_and_root():
    rich = LegalAddress(
        path=(("chapter", "3"), ("section", "1")),
        special=FacetKind.HEADING,
        ordinals=((1, 2),),
        root="supplements",
    )
    assert closed_address_projection(rich) == {
        "path": [["chapter", "3"], ["section", "1"]],
        "special": "heading",
        "ordinals": [[1, 2]],
        "root": "supplements",
    }
    plain = closed_address_projection(LegalAddress(path=(("chapter", "3"), ("section", "1"))))
    assert plain != closed_address_projection(rich)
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


# ------------------------------------------------------ live recompute / tamper (HIGH 1)


def test_frozen_projection_decouples_from_caller_dict():
    # HIGH 1: mutating the caller's original dict after member construction must NOT
    # change the member's committed identity (identity is anchored to canonical bytes).
    closed = _closed_op()
    member = _member(closed=closed)
    stored = member.member_leaf_hash
    assert member.operation_id() == "op:fi:1"
    closed["operation_identity"]["op_id"] = "op:caller-forged"
    closed["source_execution_slice"]["effective"] = "2099-12-31"
    assert member.operation_id() == "op:fi:1"
    assert member.recompute_leaf_hash() == stored


def test_member_projection_is_immutable():
    member = _member()
    with pytest.raises(TypeError):
        member.closed_executable_operation["operation_identity"]["op_id"] = "op:forged"


def test_adversarial_dict_descriptor_is_inapplicable():
    # FrozenDict is a closed Mapping carrier rather than a dict subclass, so the
    # raw dict descriptor cannot reach its immutable storage.
    member = _member()
    stored = member.member_leaf_hash
    inner = member.closed_executable_operation["operation_identity"]
    with pytest.raises(TypeError):
        dict.__setitem__(inner, "op_id", "op:forged")
    assert member.closed_executable_operation["operation_identity"]["op_id"] == "op:fi:1"
    assert member.operation_id() == "op:fi:1"
    assert member.recompute_leaf_hash() == stored


def test_descriptor_rejects_stale_member_leaf():
    # HIGH 1: if a member's cached leaf is made stale, the descriptor recomputes and
    # rejects it (defence in depth on top of the bytes-anchored identity).
    member = _member()
    object.__setattr__(member, "member_leaf_hash", "sha256:" + "00" * 32)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        ExecutionSubjectDescriptor(kind=SubjectKind.SINGLE, members=(member,))
    assert exc.value.code is _UNREPRESENTABLE


def test_swapped_canonical_bytes_detected_by_recompute():
    # Corrupting the immutable identity source makes the live recompute diverge from the
    # cached leaf (which the descriptor then rejects, and consumption reconstruction
    # would too).
    member = _member()
    stored = member.member_leaf_hash
    tampered = copy.deepcopy(_closed_op())
    tampered["source_execution_slice"]["effective"] = "2099-12-31"
    object.__setattr__(member, "_closed_operation_canonical", json.dumps(tampered))
    assert member.recompute_leaf_hash() != stored


def test_member_scalars_bound_to_claim():
    other = _single(candidate_id="candidate:fi:DIFFERENT")
    assert other.execution_subject_root != _single().execution_subject_root


# ---------------------------------------------------------- SINGLE / ATOMIC_GROUP


def _distinct_member(ordinal, candidate_id):
    return _member(ordinal=ordinal, candidate_id=candidate_id)


def test_single_rejects_two_members():
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE,
            members=(_distinct_member(0, "c1"), _distinct_member(1, "c2")),
        )


def test_single_rejects_atomic_group_id():
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE, members=(_member(),), atomic_group_id="grp:1"
        )


def test_atomic_group_requires_group_id_and_two_members():
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(kind=SubjectKind.ATOMIC_GROUP, members=(_member(),))
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(
            kind=SubjectKind.ATOMIC_GROUP,
            members=(_distinct_member(0, "c1"), _distinct_member(1, "c2")),
        )


def test_atomic_group_ordinals_must_be_contiguous():
    with pytest.raises(ValueError):
        ExecutionSubjectDescriptor(
            kind=SubjectKind.ATOMIC_GROUP,
            members=(_distinct_member(0, "c1"), _distinct_member(2, "c2")),
            atomic_group_id="grp:1",
        )


def test_atomic_group_ordering_by_ordinal_is_canonical():
    m0 = _distinct_member(0, "c1")
    m1 = _distinct_member(1, "c2")
    forward = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP, members=(m0, m1), atomic_group_id="grp:1"
    )
    reverse = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP, members=(m1, m0), atomic_group_id="grp:1"
    )
    assert forward.execution_subject_root == reverse.execution_subject_root


def test_swapping_member_ordinals_changes_root():
    base = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(_distinct_member(0, "c1"), _distinct_member(1, "c2")),
        atomic_group_id="grp:1",
    )
    swapped = ExecutionSubjectDescriptor(
        kind=SubjectKind.ATOMIC_GROUP,
        members=(_distinct_member(1, "c1"), _distinct_member(0, "c2")),
        atomic_group_id="grp:1",
    )
    assert base.execution_subject_root != swapped.execution_subject_root
