"""Round-trip + fail-closed pins for the FI execution-subject adapter (step 3.2b-i).

`extract_closed_executable_operation(rop)` projects one fully-elaborated `ResolvedOp`
into the closed mapping the FROZEN neutral `ExecutionSubjectDescriptor` binds. These
tests prove (a) a plain-node Replace projection is ACCEPTED by the neutral carrier
end-to-end (so the adapter's grammar matches the frozen v3 contract), and (b) the
adapter FAILS CLOSED with EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT when a required
runner read is absent — an incomplete op yields no subject, never a degraded one.
"""

import datetime as dt
from dataclasses import replace as dc_replace
from typing import Any, cast

import pytest

from lawvm.core.canonical_intent import (
    ExecutionContract,
    IntentKind,
    NodeTarget,
    OccupancyPolicy,
    Replace,
)
from lawvm.core.ir import (
    IRNode,
    LEGAL_OPERATION_OCCURRENCE_IDENTITY_ONLY_FIELDS,
    LegalAddress,
    LegalOperation,
    OperationSource,
)
from lawvm.core.compile_result import AdmissibleBindingCoverage
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord
from lawvm.core.promotion_chain_carriers.execution_subject import (
    ExecutionSubjectMember,
    ExecutionSubjectRejectionCode,
    UnrepresentableSubjectError,
    applicability_extent_commitment,
    closed_legal_operation_projection,
    elaborated_payload_commitment,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
)
from lawvm.core.mutation_boundary_proof import (
    PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.execution_subject_adapter import (
    FI_EXECUTION_SUBJECT_ADAPTER_VERSION,
    FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID,
    FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX,
    FI_OPERATION_PROJECTION_ARTIFACT_SCHEMA,
    FiOperationProjectionArtifact,
    fi_composite_operation_projection_for_resolved_op,
    fi_composite_operation_projection,
    fi_comparison_operation_projection_for_resolved_op,
    fi_operation_projection_artifact_for_operation,
    fi_operation_projection_crosswalk,
    extract_closed_executable_operation,
    project_closed_elaboration_bundle,
)
from lawvm.finland.op_provenance import Parsed
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ResolvedOp,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
)
from lawvm.finland.payload_normalize import (
    SparsePayloadSlotBinding,
    SubsectionSlotAssignmentResult,
    SubsectionSlotMap,
)

_UNPROJECTED = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT

def _replace_rop(*, with_intent=True, with_lo=True, with_source=True, with_provenance=True):
    address = LegalAddress(path=(("section", "1"),))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new text")
    lo = (
        LegalOperation(
            op_id="op:fi:1",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=payload,
            parse_witness=ParseWitness(
                rule_id="fi.section_ref",
                source_span=(0, 1),
            ),
        )
        if with_lo
        else None
    )
    op = AmendmentOp(
        op_id="op:fi:1",
        op_type=OpType.REPLACE,
        target_section="1",
        target_unit_kind="section",
        source_statute="1234/2020",
    )
    op.lo = lo
    rop = ResolvedOp(
        op=op,
        muutos_ir=payload,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="1",
        target_unit_kind="section",
        op_id="op:fi:1",
    )
    if with_intent:
        rop.intent = Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(address),
            payload=cast("Any", payload),
            contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
        )
    rop._target_address_override = address
    if with_source:
        rop._op_source_override = OperationSource(
            statute_id="1234/2020", enacted="2020-01-01", effective="2020-02-01"
        )
        rop._source_statute_override = "1234/2020"
    from lawvm.finland.scope import source_names_descendant_scope_below_section

    rop._source_descendant_scope_result = source_names_descendant_scope_below_section(
        rop.resolved_op_source,
        address,
    )
    rop._provenance = Parsed(grammar_rule_id="R1") if with_provenance else None
    return rop, address, payload


def _scoped_replace_rop() -> tuple[ResolvedOp, ScopeConfidence]:
    rop, address, payload = _replace_rop()
    scoped_address = LegalAddress(
        path=(("chapter", "4"), ("section", address.path[-1][1]))
    )
    scope = ScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="4",
    )
    assert rop.op.lo is not None
    rop.op.lo = dc_replace(
        rop.op.lo,
        target=scoped_address,
        scope_confidence=scope,
    )
    rop.op.scope_confidence = scope
    rop.scope_confidence = scope
    rop.scope_provenance_tags = ("chapter_scope_from_explicit_chunk",)
    rop._target_address_override = scoped_address
    rop.intent = Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(scoped_address),
        payload=cast("Any", payload),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    return rop, scope


def _claim_for(closed) -> CandidateClaim:
    return CandidateClaim(
        source_witness_set_id=canonical_json_hash({"f": "sws"}),
        candidate_set_hash=canonical_json_hash({"f": "cs"}),
        candidate=CandidateRecord(
            candidate_id="candidate:fi:1",
            action_family="replace",
            target_address=(("section", "1"),),
            target_region=("section:1",),
            payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
            payload_materiality_commitment=elaborated_payload_commitment(closed["elaboration_bundle"]),
            effective_time_scope=EffectiveTimeScope(valid_from="2026-01-01"),
            extent_commitment=applicability_extent_commitment(closed["applicability"]),
            branch_id="actual",
            authority_regime="enacted",
            jurisdiction="fi",
            expected_migration_paths=("section:1",),
        ),
        parser_lineage_id="parser:fi:v1",
        elaborator_lineage_id="elaborator:fi:v1",
        lowerer_lineage_id="lowerer:fi:v1",
    )


# --------------------------------------------------------------------------- round-trip


def test_plain_replace_projection_accepted_by_carrier():
    rop, _address, _payload = _replace_rop()
    closed = extract_closed_executable_operation(rop)
    # The projection is accepted end-to-end by the FROZEN neutral carrier.
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=_claim_for(closed),
        resolver_binding_id="rb:" + "a" * 24,
        closed_executable_operation=closed,
    )
    assert member.member_leaf_hash.startswith("sha256:")


def _d(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value)


def test_projection_shape_and_key_fields():
    rop, _address, _payload = _replace_rop()
    closed = extract_closed_executable_operation(rop)
    assert _d(closed["projection_schema"])["adapter_id"] == "fi.execution_subject_adapter"
    assert FI_EXECUTION_SUBJECT_ADAPTER_VERSION == "v10"
    assert FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID == "fi.execution_subject_read_set.v9"
    assert _d(closed["projection_schema"])["adapter_version"] == "v10"
    assert _d(closed["projection_schema"])["read_set_manifest_id"] == (
        "fi.execution_subject_read_set.v9"
    )
    boundary_binding = _d(closed["mutation_boundary_binding"])
    expected_projection = closed_legal_operation_projection(rop.op.lo)
    expected_projection.setdefault("range_migration", None)
    assert boundary_binding["legal_operation_projection_hash"] == (
        canonical_json_hash(expected_projection)
    )
    assert boundary_binding["strip_root_prefix"] == [
        list(step) for step in FI_PROMOTION_MUTATION_BOUNDARY_STRIP_ROOT_PREFIX
    ]
    assert (
        boundary_binding["recipe_id"]
        == PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID
    )
    identity = _d(closed["operation_identity"])
    assert identity["op_id"] == "op:fi:1"
    assert identity["amendment_op_id"] == "op:fi:1"
    assert identity["legal_operation_id"] == "op:fi:1"
    assert identity["intrinsic_operation_id"].startswith("fi-op:v1:sha256:")
    assert identity["intrinsic_identity_role"] == (
        "source_local_evidence_not_replay_or_public_join_key"
    )
    assert identity["qualification_residual_code"] == (
        "FI_INTRINSIC_OPERATION_V1_SOURCE_ARTIFACT_DIGEST_UNBOUND"
    )
    # The EFFECTIVE resolved action (OpType), not the lossy lo.action compat shell.
    assert _d(closed["execution_action"])["action"] == "REPLACE"
    routing = _d(closed["routing_intent"])
    assert routing["kind"] == "Replace"
    assert routing["target_family"] == "node"
    assert routing["target_leaf_kind"] == "section"
    assert _d(_d(closed["resolved_target"])["address"])["path"] == [["section", "1"]]
    assert _d(closed["elaboration_bundle"])["payload_materiality_kind"] == "payload"
    assert _d(closed["execution_provenance"])["variant"] == "parsed"
    assert _d(_d(closed["source_execution_slice"])["descendant_scope_result"])[
        "disposition"
    ] == "source_unavailable"


def test_scoped_composite_projection_commits_rider_and_preserves_core_lane():
    rop, scope = _scoped_replace_rop()
    operation = rop.op.lo
    assert operation is not None
    composite = fi_composite_operation_projection_for_resolved_op(rop)
    assert composite.scoped is True
    assert composite.target_chapter == "4"
    assert composite.scope_projection == {
        "tag": scope.tag,
        "source": scope.source.value,
        "scope_resolution_confidence": scope.confidence.value,
        "resolved_chapter": "4",
        "fallback_reason": None,
        "rung_id": scope.rung_id,
    }
    assert composite.projection["scope_confidence"] == composite.scope_projection
    assert composite.core_projection["scope_confidence"] is None
    assert composite.composite_hash != composite.core_hash
    # Core still rejects the opaque rider; only the detached copy is sent there.
    with pytest.raises(TypeError, match="frontend-private scope_confidence"):
        closed_legal_operation_projection(operation)


def test_scoped_composite_projection_rejects_foreign_same_value_rider():
    rop, scope = _scoped_replace_rop()

    class ForeignScope:
        tag = scope.tag
        source = scope.source
        confidence = scope.confidence
        resolved_chapter = scope.resolved_chapter
        fallback_reason = scope.fallback_reason

        @property
        def rung_id(self) -> str:
            return scope.rung_id

    object.__setattr__(rop.op.lo, "scope_confidence", ForeignScope())
    with pytest.raises(UnrepresentableSubjectError, match="not exactly a ScopeConfidence"):
        fi_composite_operation_projection_for_resolved_op(rop)


def test_scoped_composite_projection_rejects_lo_and_rop_rider_substitution():
    rop, scope = _scoped_replace_rop()
    replacement = ScopeConfidence(
        tag="chapter_scope_from_grouped_part",
        source=ScopeResolutionSource.GROUPED_PART,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter="4",
    )
    object.__setattr__(rop.op.lo, "scope_confidence", replacement)
    with pytest.raises(UnrepresentableSubjectError, match="owners disagree"):
        fi_composite_operation_projection_for_resolved_op(rop)
    object.__setattr__(rop.op.lo, "scope_confidence", scope)
    object.__setattr__(rop, "scope_confidence", replacement)
    with pytest.raises(UnrepresentableSubjectError, match="owners disagree"):
        fi_composite_operation_projection_for_resolved_op(rop)


def test_scoped_rider_mutation_changes_the_composite_hash():
    rop, scope = _scoped_replace_rop()
    baseline = fi_composite_operation_projection_for_resolved_op(rop)
    changed = ScopeConfidence(
        tag="grouped_part_scope",
        source=ScopeResolutionSource.GROUPED_PART,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter=scope.resolved_chapter,
    )
    object.__setattr__(rop.op.lo, "scope_confidence", changed)
    object.__setattr__(rop, "scope_confidence", changed)
    object.__setattr__(rop, "scope_provenance_tags", (changed.tag,))
    current = fi_composite_operation_projection_for_resolved_op(rop)
    assert current.composite_hash != baseline.composite_hash


def test_scoped_composite_projection_rejects_scope_target_chapter_mismatch():
    rop, _scope = _scoped_replace_rop()
    wrong_target = LegalAddress(path=(("chapter", "9"), ("section", "1")))
    object.__setattr__(rop, "_target_address_override", wrong_target)
    with pytest.raises(UnrepresentableSubjectError, match="scope-confidence owners disagree"):
        fi_composite_operation_projection_for_resolved_op(rop)
    assert rop.op.lo is not None
    with pytest.raises(UnrepresentableSubjectError, match="differs from resolved target chapter"):
        fi_composite_operation_projection(
            rop.op.lo,
            target_address=wrong_target,
        )


def test_exact_chapterless_target_scope_projects():
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    target = LegalAddress(path=(("section", "4a"), ("subsection", "3")))
    scope = ScopeConfidence(
        tag="target_scope_from_jolloin_renumber_pair",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter=None,
    )
    chapterless = dc_replace(rop.op.lo, target=target, scope_confidence=scope)

    projection = fi_composite_operation_projection(chapterless)

    assert projection.target_chapter is None
    assert projection.scope_projection["resolved_chapter"] is None


def test_unproved_chapterless_scope_refuses():
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    target = LegalAddress(path=(("section", "4a"), ("subsection", "3")))
    unresolved = ScopeConfidence(
        tag="chapter_scope_carry_forward",
        source=ScopeResolutionSource.CARRY_FORWARD,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter=None,
    )
    chapterless = dc_replace(rop.op.lo, target=target, scope_confidence=unresolved)

    with pytest.raises(
        UnrepresentableSubjectError,
        match="not a proved exact-target witness",
    ):
        fi_composite_operation_projection(chapterless)


def test_unique_section_scope_rewrite_is_an_exact_chapterless_target() -> None:
    """A unique-section chapter strip proves the part-scoped target exactly."""
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    target = LegalAddress(
        path=(("part", "II"), ("section", "86"), ("subsection", "2"))
    )
    exact = ScopeConfidence(
        tag="chapter_scope_stripped_unique_section",
        source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
        confidence=ScopeResolutionConfidence.REWRITTEN,
        resolved_chapter=None,
    )
    chapterless = dc_replace(rop.op.lo, target=target, scope_confidence=exact)

    projection = fi_composite_operation_projection(chapterless)

    assert projection.target_chapter is None
    assert projection.scoped


def test_duplicate_label_chapter_strip_stays_unproved() -> None:
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    target = LegalAddress(
        path=(("part", "II"), ("section", "86"), ("subsection", "2"))
    )
    ambiguous = ScopeConfidence(
        tag="chapter_scope_stripped_duplicate_label_outside_stated_chapter",
        source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
        confidence=ScopeResolutionConfidence.REWRITTEN,
        resolved_chapter=None,
    )
    chapterless = dc_replace(rop.op.lo, target=target, scope_confidence=ambiguous)

    with pytest.raises(
        UnrepresentableSubjectError,
        match="not a proved exact-target witness",
    ):
        fi_composite_operation_projection(chapterless)


def test_flat_unique_descendant_strip_is_an_exact_chapterless_target() -> None:
    """A flat-unique-descendant chapter strip proves the part target exactly."""
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    target = LegalAddress(
        path=(("part", "V"), ("section", "86"), ("subsection", "2"))
    )
    exact = ScopeConfidence(
        tag="chapter_scope_stripped_flat_unique_descendant",
        source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
        confidence=ScopeResolutionConfidence.REWRITTEN,
        resolved_chapter=None,
    )
    chapterless = dc_replace(rop.op.lo, target=target, scope_confidence=exact)

    projection = fi_composite_operation_projection(chapterless)

    assert projection.target_chapter is None
    assert projection.scoped


def test_cited_version_part_root_binding_is_an_exact_chapterless_target() -> None:
    """The cited-scope owner proves direct part-root placement, not omission."""
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    target = LegalAddress(
        path=(("part", "V"), ("section", "86"), ("subsection", "2"))
    )
    exact = ScopeConfidence(
        tag="chapter_scope_from_cited_version_part_root",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter=None,
    )
    chapterless = dc_replace(rop.op.lo, target=target, scope_confidence=exact)

    projection = fi_composite_operation_projection(chapterless)

    assert projection.target_chapter is None
    assert projection.scoped


def test_unproved_cited_version_chapterless_binding_still_refuses() -> None:
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    target = LegalAddress(
        path=(("part", "V"), ("section", "86"), ("subsection", "2"))
    )
    unresolved = ScopeConfidence(
        tag="chapter_scope_from_cited_version_binding",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter=None,
    )
    chapterless = dc_replace(rop.op.lo, target=target, scope_confidence=unresolved)

    with pytest.raises(
        UnrepresentableSubjectError,
        match="not a proved exact-target witness",
    ):
        fi_composite_operation_projection(chapterless)


def test_chapter_scoped_witness_refuses_chapterless_target():
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    target = LegalAddress(path=(("section", "4a"), ("subsection", "3")))
    scoped = ScopeConfidence(
        tag="chapter_scope_from_explicit_chunk",
        source=ScopeResolutionSource.EXPLICIT_CHUNK,
        confidence=ScopeResolutionConfidence.EXPLICIT,
        resolved_chapter="4",
    )
    chapterless = dc_replace(rop.op.lo, target=target, scope_confidence=scoped)

    with pytest.raises(
        UnrepresentableSubjectError,
        match="scope/target chapter is incomplete",
    ):
        fi_composite_operation_projection(chapterless)


def test_projection_crosswalk_requires_exact_old_core_read_set():
    rop, _scope = _scoped_replace_rop()
    composite = fi_composite_operation_projection_for_resolved_op(rop)
    crosswalk = fi_operation_projection_crosswalk(
        composite,
        old_projection=composite.core_projection,
    )
    assert crosswalk.old_hash == composite.core_hash
    assert crosswalk.new_hash == composite.composite_hash
    assert crosswalk.semantic_equivalence is True
    assert crosswalk.authorizes_mutation is False
    with pytest.raises(ValueError, match="differs from the complete detached core"):
        fi_operation_projection_crosswalk(
            composite,
            old_projection={**composite.core_projection, "sequence": 99},
        )
    with pytest.raises(ValueError, match="scope rider that differs"):
        old_scoped = dict(composite.projection)
        old_scoped["scope_confidence"] = {
            **cast(dict[str, Any], composite.scope_projection),
            "tag": "changed",
        }
        fi_operation_projection_crosswalk(composite, old_projection=old_scoped)


def test_comparison_projection_has_distinct_domain_and_exact_hash():
    rop, _scope = _scoped_replace_rop()
    exact = fi_composite_operation_projection_for_resolved_op(rop)
    comparison = fi_comparison_operation_projection_for_resolved_op(rop)
    assert comparison.exact_hash == exact.composite_hash
    assert comparison.comparison_hash != comparison.exact_hash
    assert comparison.projection["op_id"] == ""
    assert comparison.projection["sequence"] == 0


def test_projection_artifact_roundtrip_and_deterministic_rebuild():
    rop, _scope = _scoped_replace_rop()
    operation = rop.op.lo
    assert operation is not None
    artifact = fi_operation_projection_artifact_for_operation(operation)
    encoded = artifact.to_canonical_dict()
    assert encoded["schema"] == FI_OPERATION_PROJECTION_ARTIFACT_SCHEMA
    decoded = FiOperationProjectionArtifact.from_canonical_dict(encoded)
    assert decoded == artifact
    rebuilt = fi_operation_projection_artifact_for_operation(operation)
    decoded.validate_against(
        fi_composite_operation_projection_for_resolved_op(rop)
    )
    assert rebuilt == artifact


def test_unscoped_artifact_selects_the_unchanged_core_hash():
    rop, _address, _payload = _replace_rop()
    assert rop.op.lo is not None
    artifact = fi_operation_projection_artifact_for_operation(rop.op.lo)
    core = closed_legal_operation_projection(rop.op.lo)
    assert artifact.scope_bound is False
    assert artifact.projection_schema == "lawvm.core.legal_operation_projection.v1"
    assert artifact.projection_domain == "lawvm.core.closed_legal_operation_projection"
    assert artifact.projection == core
    assert artifact.projection_hash == canonical_json_hash(core)


def test_projection_artifact_rejects_old_generation_and_stale_fields():
    rop, _scope = _scoped_replace_rop()
    operation = rop.op.lo
    assert operation is not None
    artifact = fi_operation_projection_artifact_for_operation(operation)
    old = artifact.to_canonical_dict()
    old["adapter_version"] = "v8"
    with pytest.raises(UnrepresentableSubjectError, match="stale FI adapter version"):
        FiOperationProjectionArtifact.from_canonical_dict(old)
    stale = artifact.to_canonical_dict()
    stale_projection = cast(dict[str, Any], stale["projection"])
    stale_scope = cast(dict[str, Any], stale_projection["scope_confidence"])
    stale["projection"] = {
        **stale_projection,
        "scope_confidence": {**stale_scope, "tag": "mutated"},
    }
    with pytest.raises(UnrepresentableSubjectError, match="composite hash is stale"):
        FiOperationProjectionArtifact.from_canonical_dict(stale)


def test_blank_nested_legacy_id_is_dual_carried_without_positional_stamping():
    rop, _address, _payload = _replace_rop()
    lo = rop.op.lo
    assert lo is not None
    object.__setattr__(lo, "op_id", "")

    closed = extract_closed_executable_operation(rop)
    identity = _d(closed["operation_identity"])

    assert identity["op_id"] == "op:fi:1"
    assert identity["amendment_op_id"] == "op:fi:1"
    assert identity["legal_operation_id"] == ""
    assert identity["intrinsic_operation_id"].startswith("fi-op:v1:sha256:")
    assert identity["intrinsic_identity_schema"] == (
        "lawvm.fi.legal_operation_intrinsic_id.v1"
    )
    assert identity["intrinsic_identity_role"] == (
        "source_local_evidence_not_replay_or_public_join_key"
    )
    assert identity["qualification_residual_code"] == (
        "FI_INTRINSIC_OPERATION_V1_SOURCE_ARTIFACT_DIGEST_UNBOUND"
    )


def test_same_legacy_id_with_distinct_v1_ids_stays_unqualified_evidence():
    first, _address, _payload = _replace_rop()
    second, _address, _payload = _replace_rop()
    first_lo = first.op.lo
    second_lo = second.op.lo
    assert first_lo is not None and second_lo is not None
    object.__setattr__(first_lo, "op_id", "")
    object.__setattr__(second_lo, "op_id", "")
    object.__setattr__(
        second_lo,
        "parse_witness",
        ParseWitness(rule_id="fi.section_ref", source_span=(1, 2)),
    )

    first_identity = _d(
        extract_closed_executable_operation(first)["operation_identity"]
    )
    second_identity = _d(
        extract_closed_executable_operation(second)["operation_identity"]
    )

    assert first_identity["op_id"] == second_identity["op_id"] == "op:fi:1"
    assert (
        first_identity["intrinsic_operation_id"]
        != second_identity["intrinsic_operation_id"]
    )
    for identity in (first_identity, second_identity):
        assert identity["intrinsic_identity_role"] == (
            "source_local_evidence_not_replay_or_public_join_key"
        )
        assert identity["qualification_residual_code"] == (
            "FI_INTRINSIC_OPERATION_V1_SOURCE_ARTIFACT_DIGEST_UNBOUND"
        )


def test_deterministic_projection():
    rop_a, _, _ = _replace_rop()
    rop_b, _, _ = _replace_rop()
    assert extract_closed_executable_operation(rop_a) == extract_closed_executable_operation(rop_b)


def test_candidate_elaboration_projection_accepts_exact_empty_slot_assignment():
    rop, _, payload = _replace_rop()
    absent = extract_closed_executable_operation(rop)
    rop.slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=SubsectionSlotMap(),
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )
    projected = extract_closed_executable_operation(rop)
    bundle = _d(projected["elaboration_bundle"])
    assert _d(bundle)["primary_ir"] == payload.to_jsonable_dict()
    assert _d(bundle)["selected_slot_ir"] is None
    assert _d(bundle)["sparse_slot_bindings"] == []
    assert projected == absent


def test_candidate_elaboration_projection_projects_complete_slot_assignment():
    rop, _address, payload = _replace_rop()
    slot_map = SubsectionSlotMap()
    slot_map.assign(rop.op, payload)
    rop.slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(
            SparsePayloadSlotBinding(
                op_description="REPLACE section 1",
                op_type="REPLACE",
                target_paragraph=1,
                target_item=None,
                target_special=None,
                payload_slot_index=0,
                payload_slot_label="1",
                op_id=rop.op_id,
            ),
        ),
        used_subs=(0,),
        unassigned_payload_slots=(),
        binding_certificates=(
            AdmissibleBindingCoverage(
                slot_id=0,
                amendment_id="1234/2020",
                candidate_count=1,
                admissibility="single",
            ),
        ),
        binding_admissibility_by_op_id=((rop.op_id, "single"),),
    )
    projected = extract_closed_executable_operation(rop)
    bundle = _d(projected["elaboration_bundle"])
    assert _d(bundle)["selected_slot_ir"] == payload.to_jsonable_dict()
    rows = cast("list[dict[str, Any]]", bundle["sparse_slot_bindings"])
    assert rows[0]["op_id"] == rop.op_id
    assert rows[0]["binding_admissibility"] == "single"
    assert _d(rows[0]["binding_certificate"])["candidate_count"] == 1


def test_candidate_elaboration_projection_rejects_live_slot_binding():
    rop, _, payload = _replace_rop()
    slot_map = SubsectionSlotMap()
    slot_map.bind_stable_op_id(rop.op_id, payload)
    rop.slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        project_closed_elaboration_bundle(rop)
    assert exc.value.code is _UNPROJECTED


def test_candidate_elaboration_projection_rejects_stable_only_slot_binding():
    rop, _, payload = _replace_rop()
    slot_map = SubsectionSlotMap(
        by_stable_op_id={"different-op": payload},
    )
    assert len(slot_map) == 0
    rop.slot_assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


@pytest.mark.parametrize("shadow_owner", ["assignment", "map"])
def test_candidate_elaboration_projection_rejects_exact_empty_predicate_shadow(
    shadow_owner: str,
) -> None:
    rop, _, payload = _replace_rop()
    slot_map = SubsectionSlotMap(by_stable_op_id={"different-op": payload})
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )
    if shadow_owner == "assignment":
        object.__setattr__(assignment, "is_exactly_empty", lambda: True)
    else:
        cast("Any", slot_map).is_exactly_empty = lambda: True
    rop.slot_assignment = assignment
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


@pytest.mark.parametrize("shadow_owner", ["assignment", "map"])
def test_candidate_elaboration_projection_rejects_runner_method_shadow(
    shadow_owner: str,
) -> None:
    rop, _, payload = _replace_rop()
    slot_map = SubsectionSlotMap()
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )
    if shadow_owner == "assignment":
        object.__setattr__(
            assignment,
            "has_owned_bound_payload_for_stable_op_id",
            lambda _op_id: True,
        )
    else:
        cast("Any", slot_map).for_stable_op_id = lambda _op_id: payload
    rop.slot_assignment = assignment
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


@pytest.mark.parametrize("owner_name", ["assignment", "map"])
def test_candidate_elaboration_projection_typed_rejects_rehash_bomb_instance_key(
    owner_name: str,
) -> None:
    class RehashBomb:
        def __init__(self) -> None:
            self.calls = 0

        def __hash__(self) -> int:
            self.calls += 1
            if self.calls > 1:
                raise RuntimeError("hostile second hash")
            return 937_451

    rop, _, _ = _replace_rop()
    slot_map = SubsectionSlotMap()
    assignment = SubsectionSlotAssignmentResult(
        subsec_map=slot_map,
        sparse_slot_bindings=(),
        used_subs=(),
        unassigned_payload_slots=(),
    )
    owner = assignment if owner_name == "assignment" else slot_map
    state = object.__getattribute__(owner, "__dict__")
    state[RehashBomb()] = True
    rop.slot_assignment = assignment
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


# ----------------------------------------------------------------- fail-closed guards


def test_absent_intent_fails_closed():
    rop, _, _ = _replace_rop(with_intent=False)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_absent_legal_operation_fails_closed():
    rop, _, _ = _replace_rop(with_lo=False)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_absent_source_statute_fails_closed():
    rop, _, _ = _replace_rop(with_source=False)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_none_provenance_projects_absence_variant_not_blocked():
    # sol MED 6: None is the LEGITIMATE no-recovery stamp; project {"variant":"none"},
    # do not block and do not fabricate Parsed.
    rop, _, _ = _replace_rop(with_provenance=False)
    closed = extract_closed_executable_operation(rop)
    assert _d(closed["execution_provenance"])["variant"] == "none"
    # And the projection is still accepted end-to-end by the frozen carrier.
    member = ExecutionSubjectMember(
        member_ordinal=0,
        candidate_claim=_claim_for(closed),
        resolver_binding_id="rb:" + "a" * 24,
        closed_executable_operation=closed,
    )
    assert member.member_leaf_hash.startswith("sha256:")


# ------------------------------------------- v0 read-set: fail closed on unprojectable ops


def test_nonempty_raw_text_with_cross_heading_fails_closed():
    # Raw prose can still drive the cross-heading mutation lane when cross_ir exists.
    rop, _, _ = _replace_rop()
    source = rop.resolved_op_source
    assert source is not None
    rop.cross_ir = IRNode(
        kind=IRNodeKind.HEADING,
        text="A preceding heading",
    )
    rop._op_source_override = dc_replace(
        source,
        raw_text="muutetaan 1 § joka samalla siirretään ...",
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED
    assert "cross_ir is populated" in str(exc.value)


def test_nonempty_raw_text_without_cross_heading_is_hash_bound_and_accepted():
    rop, _, _ = _replace_rop()
    source = rop.resolved_op_source
    assert source is not None
    rop._op_source_override = dc_replace(
        source,
        raw_text="Muutetaan 1 § seuraavasti:",
    )
    # The lowering-owned descendant-scope carrier must bind the changed text.
    from lawvm.finland.scope import source_names_descendant_scope_below_section

    rop._source_descendant_scope_result = source_names_descendant_scope_below_section(
        rop.resolved_op_source,
        rop.resolved_target_address,
    )

    closed = extract_closed_executable_operation(rop)

    assert _d(_d(closed["source_execution_slice"])["descendant_scope_result"])[
        "source_text_hash"
    ]

    # A changed raw clause cannot reuse the prior typed carrier, and once the
    # canonical lowering parser rebinds it the subject identity changes.
    rop._op_source_override = dc_replace(
        rop.resolved_op_source,
        raw_text="Muutetaan 1 § kokonaan seuraavasti:",
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED

    rop._source_descendant_scope_result = source_names_descendant_scope_below_section(
        rop.resolved_op_source,
        rop.resolved_target_address,
    )
    changed = extract_closed_executable_operation(rop)
    assert canonical_json_hash(changed) != canonical_json_hash(closed)


@pytest.mark.parametrize(
    ("enacted", "effective"),
    [
        ("", "2020-02-01"),
        ("2020-01-01", ""),
    ],
)
def test_incomplete_source_timing_fails_closed_before_apply_fallback(
    enacted: str,
    effective: str,
) -> None:
    rop, _, _ = _replace_rop()
    source = rop.resolved_op_source
    assert source is not None
    rop._op_source_override = dc_replace(
        source,
        enacted=enacted,
        effective=effective,
    )
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_missing_lowering_owned_descendant_scope_result_fails_closed() -> None:
    rop, _, _ = _replace_rop()
    rop._source_descendant_scope_result = None
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_lowering_factory_carries_descendant_scope_without_late_reparse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = OperationSource(
        statute_id="1234/2020",
        raw_text="Muutetaan 1 §:n 2 momentti seuraavasti:",
    )
    target = LegalAddress(path=(("section", "1"),))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    lo = LegalOperation(
        op_id="op:scope:1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=payload,
        source=source,
    )
    op = AmendmentOp.from_lo(lo, 0)[0]
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )
    carried = rop._source_descendant_scope_result
    assert carried is not None and carried.matched is True

    monkeypatch.setattr(
        "lawvm.finland.scope.source_names_descendant_scope_below_section",
        lambda _text, _label: pytest.fail("apply re-parsed raw source text"),
    )
    from lawvm.finland.apply_runtime_support import (
        _validate_section_source_descendant_scope,
    )

    validation = _validate_section_source_descendant_scope(rop, "1")
    assert validation.result is carried
    assert validation.failure is None

    # The typed fact is not reusable after its source witness changes.
    rop._op_source_override = OperationSource(
        statute_id="1234/2020",
        raw_text="Muutetaan 1 § kokonaan seuraavasti:",
    )
    validation = _validate_section_source_descendant_scope(rop, "1")
    assert validation.result is None
    assert validation.failure is not None
    assert validation.failure.value == "scope_carrier_source_text_mismatch"


def test_lowering_reuses_exact_upstream_parse_without_second_grammar_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.finland import scope
    from lawvm.finland.scope import source_descendant_scope_parse_from_result

    text = "Muutetaan 1 §:n 2 momentti seuraavasti:"
    source = OperationSource(statute_id="1234/2020", raw_text=text)
    target = LegalAddress(path=(("section", "1"),))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    parsed_scope = source_descendant_scope_parse_from_result(
        parse_clause(text),
        source_text=text,
    )
    legacy_scope = scope._parse_source_descendant_scope_targets(text)
    assert (
        parsed_scope.authority_blocked,
        parsed_scope.matched,
        parsed_scope.whole_section,
        parsed_scope.unresolved,
    ) == (
        legacy_scope.authority_blocked,
        legacy_scope.matched,
        legacy_scope.whole_section,
        legacy_scope.unresolved,
    )
    with pytest.raises(ValueError, match="minted by the canonical projector"):
        dc_replace(parsed_scope, authority_blocked=not parsed_scope.authority_blocked)
    monkeypatch.setattr(
        "lawvm.finland.scope._parse_source_descendant_scope_targets",
        lambda _text: pytest.fail("exact upstream parse was reparsed"),
    )
    op = AmendmentOp.from_lo(
        LegalOperation(
            op_id="op:scope:preparsed",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=target,
            payload=payload,
            source=source,
        ),
        0,
    )[0]

    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        source_descendant_scope_parse=parsed_scope,
    )

    carried = rop._source_descendant_scope_result
    assert carried is not None and carried.matched is True


def test_lowering_factory_binds_exact_homonym_section_hosts_from_real_formula() -> None:
    from lawvm.finland.johtolause import extract_legal_ops
    from lawvm.finland.scope import SourceDescendantScopeDisposition

    source_text = (
        "muutetaan oikeudenkäymiskaaren 2 luvun 1 §:n 8 momentti, "
        "sellaisena kuin se on 6 päivänä kesäkuuta 1952 annetussa laissa "
        "(238/52), ja 6 luvun 1 §, sellaisena kuin se on 27 päivänä "
        "huhtikuuta 1868 annetussa asetuksessa, näin kuuluviksi:"
    )
    source = OperationSource(statute_id="1968/184", raw_text=source_text)
    los = extract_legal_ops(source_text)
    assert [lo.target for lo in los] == [
        LegalAddress(
            path=(("chapter", "2"), ("section", "1"), ("subsection", "8"))
        ),
        LegalAddress(path=(("chapter", "6"), ("section", "1"))),
    ]

    carried = []
    for index, lo in enumerate(los):
        op = AmendmentOp.from_lo(lo, index)[0]
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="1",
            target_chapter=dict(lo.target.path).get("chapter"),
            op_source=source,
        )
        assert rop._source_descendant_scope_result is not None
        carried.append(rop._source_descendant_scope_result)

    assert [result.target_address for result in carried] == [
        LegalAddress(path=(("chapter", "2"), ("section", "1"))),
        LegalAddress(path=(("chapter", "6"), ("section", "1"))),
    ]
    assert [result.disposition for result in carried] == [
        SourceDescendantScopeDisposition.MATCHED,
        SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
    ]


def test_lowering_factory_marks_nonsection_descendant_scope_not_applicable() -> None:
    from lawvm.finland.scope import SourceDescendantScopeDisposition

    target = LegalAddress(path=(("chapter", "2"),))
    lo = LegalOperation(
        op_id="op:scope:chapter",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.CHAPTER, label="2", text="new"),
        source=OperationSource(
            statute_id="1234/2020",
            raw_text="Muutetaan 2 luku seuraavasti:",
        ),
    )
    op = AmendmentOp.from_lo(lo, 0)[0]
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=lo.payload,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm="2",
        target_chapter="2",
    )
    carried = rop._source_descendant_scope_result
    assert carried is not None
    assert carried.disposition is SourceDescendantScopeDisposition.NOT_APPLICABLE
    assert carried.target_address == target


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (
            LegalAddress(path=(("section", "1"),), root="supplements"),
            LegalAddress(path=(("section", "1"),), root="schedules"),
        ),
        (
            LegalAddress(path=(("section", "1"),), ordinals=((0, 1),)),
            LegalAddress(path=(("section", "1"),), ordinals=((0, 2),)),
        ),
        (
            LegalAddress(
                path=(("hcontainer", ""), ("section", "1")),
                ordinals=((0, 1),),
            ),
            LegalAddress(
                path=(("hcontainer", ""), ("section", "1")),
                ordinals=((0, 2),),
            ),
        ),
    ],
)
def test_closed_adapter_rejects_scope_carrier_reuse_across_rich_addresses(
    first: LegalAddress,
    second: LegalAddress,
) -> None:
    def build(address: LegalAddress, index: int) -> ResolvedOp:
        source = OperationSource(
            statute_id="1234/2020",
            enacted="2020-01-01",
            effective="2020-02-01",
        )
        lo = LegalOperation(
            op_id=f"op:scope:rich:{index}",
            sequence=index,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            source=source,
            parse_witness=ParseWitness(
                rule_id="fi.section_ref",
                source_span=(index, index + 1),
            ),
        )
        op = AmendmentOp(
            op_id=lo.op_id,
            op_type=OpType.REPLACE,
            target_section="1",
            target_unit_kind="section",
            source_statute=source.statute_id,
        )
        op.lo = lo
        rop = ResolvedOp.from_amendment_op(
            op,
            muutos_ir=lo.payload,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="1",
            target_chapter=None,
            target_address=address,
            op_source=source,
        )
        assert rop.resolved_target_address == address
        rop._source_statute_override = "1234/2020"
        return rop

    owner = build(first, 1)
    other = build(second, 2)
    other._source_descendant_scope_result = owner._source_descendant_scope_result

    with pytest.raises(
        UnrepresentableSubjectError,
        match="does not bind the ResolvedOp section-host address",
    ):
        extract_closed_executable_operation(other)


def test_descendant_scope_parser_preserves_unavailable_and_unparsed_cues() -> None:
    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        SourceDescendantScopeResult,
        source_names_descendant_scope_below_section,
    )

    def section_address(
        label: str, *, chapter: str | None = None
    ) -> LegalAddress:
        prefix = (("chapter", chapter),) if chapter is not None else ()
        return LegalAddress(path=prefix + (("section", label),))

    unavailable = source_names_descendant_scope_below_section(
        OperationSource(statute_id="1234/2020", raw_text=" \n\t "),
        section_address("1"),
    )
    assert unavailable.disposition is SourceDescendantScopeDisposition.SOURCE_UNAVAILABLE

    publisher_wrapped = source_names_descendant_scope_below_section(
        OperationSource(
            statute_id="1234/2020",
            raw_text="Muutetaan IV osan 52 §:n 2 momentti seuraavasti:",
        ),
        LegalAddress(
            path=(
                ("hcontainer", ""),
                ("part", "4"),
                ("section", "52"),
            )
        ),
    )
    assert (
        publisher_wrapped.disposition
        is SourceDescendantScopeDisposition.MATCHED
    )
    assert publisher_wrapped.target_address.path == (
        ("hcontainer", ""),
        ("part", "4"),
        ("section", "52"),
    )
    for unresolved_wrapper_address in (
        LegalAddress(
            path=(("hcontainer", "named"), ("section", "52"))
        ),
        LegalAddress(
            path=(
                ("hcontainer", ""),
                ("hcontainer", ""),
                ("section", "52"),
            )
        ),
        LegalAddress(
            path=(
                ("part", "4"),
                ("hcontainer", ""),
                ("section", "52"),
            )
        ),
    ):
        unresolved_wrapper = source_names_descendant_scope_below_section(
            OperationSource(
                statute_id="1234/2020",
                raw_text="Muutetaan 52 §:n 2 momentti seuraavasti:",
            ),
            unresolved_wrapper_address,
        )
        assert (
            unresolved_wrapper.disposition
            is SourceDescendantScopeDisposition.UNRESOLVED_CUE
        )

    unresolved = source_names_descendant_scope_below_section(
        OperationSource(
            statute_id="1234/2020",
            raw_text="Muutetaan 1 §:n johdantokappale seuraavasti:",
        ),
        section_address("1"),
    )
    assert unresolved.disposition is SourceDescendantScopeDisposition.UNRESOLVED_CUE
    assert unresolved.unparsed_cue is not None

    mixed_formula = OperationSource(
        statute_id="1103/1998",
        raw_text=(
            "Muutetaan 13 ja 15 § sekä 16 §:n 1 momentti seuraavasti:"
        ),
    )
    whole_section = source_names_descendant_scope_below_section(
        mixed_formula,
        section_address("15"),
    )
    descendant_section = source_names_descendant_scope_below_section(
        mixed_formula,
        section_address("16"),
    )
    assert (
        whole_section.disposition
        is SourceDescendantScopeDisposition.CLEAN_NEGATIVE
    )
    assert (
        descendant_section.disposition
        is SourceDescendantScopeDisposition.MATCHED
    )

    scoped_homonyms = OperationSource(
        statute_id="1968/184",
        raw_text=(
            "muutetaan 2 luvun 1 §:n 8 momentti ja "
            "6 luvun 1 § seuraavasti"
        ),
    )
    scoped_descendant = source_names_descendant_scope_below_section(
        scoped_homonyms,
        section_address("1", chapter="2"),
    )
    scoped_whole = source_names_descendant_scope_below_section(
        scoped_homonyms,
        section_address("1", chapter="6"),
    )
    assert (
        scoped_descendant.disposition
        is SourceDescendantScopeDisposition.MATCHED
    )
    assert (
        scoped_whole.disposition
        is SourceDescendantScopeDisposition.CLEAN_NEGATIVE
    )

    spaced_suffix = source_names_descendant_scope_below_section(
        OperationSource(
            statute_id="1234/2020",
            raw_text="Muutetaan 15 a §:n 1 momentti seuraavasti:",
        ),
        section_address("15a"),
    )
    spaced_suffix_facet = source_names_descendant_scope_below_section(
        OperationSource(
            statute_id="1234/2020",
            raw_text="Muutetaan 15 a §:n johdantokappale seuraavasti:",
        ),
        section_address("15a"),
    )
    assert (
        spaced_suffix.disposition
        is SourceDescendantScopeDisposition.MATCHED
    )
    assert (
        spaced_suffix_facet.disposition
        is SourceDescendantScopeDisposition.UNRESOLVED_CUE
    )

    shared_sign = OperationSource(
        statute_id="1234/2020",
        raw_text=(
            "muutetaan 5 ja 6 §:n numero 7 ja 8:ksi ja "
            "mainittujen pykälien 1 momentti"
        ),
    )
    for target in ("5", "6"):
        result = source_names_descendant_scope_below_section(
            shared_sign,
            section_address(target),
        )
        assert result.disposition is SourceDescendantScopeDisposition.UNRESOLVED_CUE

    missed_scoped_descendant = OperationSource(
        statute_id="1234/2020",
        raw_text=(
            "muutetaan 2 luvun 1 §:n 8 momentti ja "
            "6 luvun 1 §:n mainitun 2 momentti näin kuuluviksi"
        ),
    )
    missed = source_names_descendant_scope_below_section(
        missed_scoped_descendant,
        section_address("1", chapter="6"),
    )
    assert missed.disposition is SourceDescendantScopeDisposition.UNRESOLVED_CUE
    colliding_label_miss = source_names_descendant_scope_below_section(
        OperationSource(
            statute_id="1234/2020",
            raw_text=(
                "muutetaan 2 luvun 1 §:n 8 momentti ja "
                "6 luvun 1 §:n mainitun 1 momentti näin kuuluviksi"
            ),
        ),
        section_address("1", chapter="6"),
    )
    assert (
        colliding_label_miss.disposition
        is SourceDescendantScopeDisposition.UNRESOLVED_CUE
    )
    annotation_hidden_descendant = source_names_descendant_scope_below_section(
        OperationSource(
            statute_id="1234/2020",
            raw_text=(
                "muutetaan 1 § sekä mainitun 1 §:n 2 momentti seuraavasti"
            ),
        ),
        section_address("1"),
    )
    assert (
        annotation_hidden_descendant.disposition
        is SourceDescendantScopeDisposition.UNRESOLVED_CUE
    )
    assert annotation_hidden_descendant.unparsed_cue is not None
    for statute_id, formula, target in (
        (
            "1970/762",
            "muutetaan lain (270/60) 4 §:n 2 momenttinäin kuuluvaksi:",
            section_address("4"),
        ),
        (
            "1974/530",
            "muutetaan rakennuslain (370/58) 141 §:n I momentti näin kuuluvaksi:",
            section_address("141"),
        ),
        (
            "1979/46",
            "muutetaan asetuksen 3 §: n 3 kohtanäin kuuluvaksi:",
            section_address("3"),
        ),
    ):
        historical_transport = source_names_descendant_scope_below_section(
            OperationSource(statute_id=statute_id, raw_text=formula),
            target,
        )
        assert (
            historical_transport.disposition
            is SourceDescendantScopeDisposition.MATCHED
        )

    named_row = source_names_descendant_scope_below_section(
        OperationSource(
            statute_id="2003/252",
            raw_text=(
                "muutetaan 20 päivänä joulukuuta 1988 annetun "
                "ammattitautiasetuksen (1347/1988) 3 §:n kemiallisten "
                "tekijöiden 22, 23, 28, 30 ja 33 kohta sekä biologisten "
                "tekijöiden 1 ja 3 kohta, seuraavasti:"
            ),
        ),
        section_address("3"),
    )
    assert (
        named_row.disposition
        is SourceDescendantScopeDisposition.UNRESOLVED_CUE
    )

    for formula, targets in (
        ("muutetaan 43 §:n näin kuuluvaksi", ("43",)),
        ("muutetaan 7, 9 ja 14 §:n näin kuuluviksi", ("7", "9", "14")),
    ):
        for target in targets:
            whole_genitive = source_names_descendant_scope_below_section(
                OperationSource(
                    statute_id="1234/2020",
                    raw_text=formula,
                ),
                section_address(target),
            )
            assert (
                whole_genitive.disposition
                is SourceDescendantScopeDisposition.CLEAN_NEGATIVE
            )

    legacy_fallback = source_names_descendant_scope_below_section(
        OperationSource(
            statute_id="1234/2020",
            raw_text=(
                "lisätään asetukseen uusi 35 a § lukuun 5, "
                "104 a § lukuun 6 ja 133 b § lukuun 7 seuraavasti"
            ),
        ),
        section_address("35a"),
    )
    assert (
        legacy_fallback.disposition
        is SourceDescendantScopeDisposition.UNRESOLVED_CUE
    )

    # The public result shape alone cannot mint a parser-authenticated negative.
    with pytest.raises(TypeError):
        cast("Any", SourceDescendantScopeResult)(
            disposition=SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
            target_address=section_address("1"),
            source_statute="1234/2020",
            source_text_hash="sha256:" + "0" * 64,
        )

    from dataclasses import replace

    with pytest.raises(TypeError):
        replace(
            cast("Any", unavailable),
            disposition=SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
        )
    address_tamper = source_names_descendant_scope_below_section(
        OperationSource(statute_id="1234/2020", raw_text=" "),
        section_address("1"),
    )
    object.__setattr__(
        address_tamper,
        "_target_address",
        LegalAddress(path=(("section", "1"),), root="supplements"),
    )
    from lawvm.finland.scope import source_descendant_scope_result_is_well_formed

    assert source_descendant_scope_result_is_well_formed(address_tamper) is False
    ordinal_tamper = source_names_descendant_scope_below_section(
        OperationSource(statute_id="1234/2020", raw_text=" "),
        section_address("1"),
    )
    object.__setattr__(
        ordinal_tamper,
        "_target_address",
        LegalAddress(path=(("section", "1"),), ordinals=((0, 2),)),
    )
    assert source_descendant_scope_result_is_well_formed(ordinal_tamper) is False
    object.__setattr__(
        unavailable,
        "_disposition",
        SourceDescendantScopeDisposition.CLEAN_NEGATIVE,
    )

    assert source_descendant_scope_result_is_well_formed(unavailable) is False


def test_descendant_scope_binds_source_named_levels_under_inferred_chapter() -> None:
    """A source-named section host binds under an independently proved chapter."""

    from lawvm.finland.scope import (
        SourceDescendantScopeDisposition,
        source_names_descendant_scope_below_section,
    )

    descendant_source = OperationSource(
        statute_id="2022/352",
        raw_text=(
            "muutetaan pelastustoimen järjestämisestä annetun lain "
            "(613/2021) 9 §:n 2 ja 3 momentti seuraavasti:"
        ),
    )
    matched = source_names_descendant_scope_below_section(
        descendant_source,
        LegalAddress(path=(("chapter", "3"), ("section", "9"))),
    )
    assert matched.disposition is SourceDescendantScopeDisposition.MATCHED

    whole_source = OperationSource(
        statute_id="2024/470",
        raw_text=(
            "kumotaan pelastustoimen järjestämisestä annetun lain "
            "(613/2021) 9 ja 10 §, sellaisena kuin niistä on 9 § osaksi "
            "laissa 352/2022, sekä muutetaan 8 ja 15 § seuraavasti:"
        ),
    )
    whole = source_names_descendant_scope_below_section(
        whole_source,
        LegalAddress(path=(("chapter", "3"), ("section", "8"))),
    )
    assert whole.disposition is SourceDescendantScopeDisposition.CLEAN_NEGATIVE

    conflicting_source = OperationSource(
        statute_id="1234/2020",
        raw_text="muutetaan 1 luvun 9 §:n 2 momentti seuraavasti:",
    )
    conflicting = source_names_descendant_scope_below_section(
        conflicting_source,
        LegalAddress(path=(("chapter", "3"), ("section", "9"))),
    )
    assert conflicting.disposition is SourceDescendantScopeDisposition.UNRESOLVED_CUE


def test_is_temporary_rider_fails_closed():
    # sol HIGH 3: a populated tree/timeline rider blocks (default-valued != inert).
    rop, _, _ = _replace_rop()
    rop.is_temporary = True
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_target_version_statute_id_rider_fails_closed():
    rop, _, _ = _replace_rop()
    rop.target_version_statute_id = "1234/2019"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_move_clause_rider_fails_closed():
    rop, _, _ = _replace_rop()
    rop.move_clause_target_unit_kind = "chapter"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_manifest_covers_every_resolved_op_field():
    # sol HIGH 3: an EXHAUSTIVE disposition manifest — a new ResolvedOp runner read cannot
    # be added without a disposition (else this ratchet fails and the field is invisible).
    import dataclasses as dc

    from lawvm.finland.execution_subject_adapter import _RESOLVED_OP_DISPOSITIONS
    from lawvm.finland.ops import ResolvedOp

    assert {f.name for f in dc.fields(ResolvedOp)} == set(_RESOLVED_OP_DISPOSITIONS)


def test_boundary_manifest_covers_every_legal_operation_field():
    import dataclasses as dc

    from lawvm.finland.execution_subject_adapter import (
        _LEGAL_OPERATION_BOUNDARY_READ_SET,
        _LEGAL_OPERATION_NON_BOUNDARY_IDENTITY_SET,
    )

    assert {field.name for field in dc.fields(LegalOperation)} == set(
        _LEGAL_OPERATION_BOUNDARY_READ_SET
        | _LEGAL_OPERATION_NON_BOUNDARY_IDENTITY_SET
    )
    assert _LEGAL_OPERATION_NON_BOUNDARY_IDENTITY_SET == (
        LEGAL_OPERATION_OCCURRENCE_IDENTITY_ONLY_FIELDS
    )


@pytest.mark.parametrize(
    ("field_name", "forged_value"),
    (
        ("action", "replace"),
        ("payload", object()),
    ),
)
def test_boundary_projection_totalizes_forged_legal_operation_lane(
    field_name: str,
    forged_value: object,
) -> None:
    rop, _, _ = _replace_rop()
    operation = rop.op.lo
    assert type(operation) is LegalOperation
    object.__setattr__(operation, field_name, forged_value)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_boundary_projection_totalizes_noncanonical_authorization_detail() -> None:
    rop, _, _ = _replace_rop()
    operation = rop.op.lo
    assert type(operation) is LegalOperation
    authorization = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="authorized",
        authorization_rule_id="test.authorization.v1",
        owner_phase="test",
        strict_disposition="allow",
        safe_default="block",
    )
    object.__setattr__(authorization, "detail", {"bad": object()})
    object.__setattr__(operation, "execution_authorization", authorization)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_target_norm_mismatch_fails_closed():
    # sol HIGH 3: target_norm re-routes replay grouping independently of the address.
    rop, _, _ = _replace_rop()
    rop.target_norm = "999"  # address stays section:1
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_source_metadata_runner_views_are_projected_separately():
    rop, _, _ = _replace_rop()
    rop._source_issue_date_override = dt.date(2020, 1, 2)
    rop._source_title_override = "Resolved amendment title"
    source = rop._op_source_override
    assert source is not None
    rop._op_source_override = dc_replace(
        source,
        title="Operation-source title",
    )
    closed = extract_closed_executable_operation(rop)
    source_slice = _d(closed["source_execution_slice"])
    assert source_slice["operation_source_title"] == "Operation-source title"
    assert source_slice["resolved_source_issue_date"] == "2020-01-02"
    assert source_slice["resolved_source_title"] == "Resolved amendment title"


def test_malformed_source_metadata_runner_views_fail_closed():
    rop, _, _ = _replace_rop()
    rop._source_issue_date_override = cast("Any", dt.datetime(2020, 1, 2))
    rop._source_title_override = cast("Any", 3)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_falsey_malformed_source_title_override_fails_closed():
    rop, _, _ = _replace_rop()
    rop._source_title_override = cast("Any", 0)
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_nondefault_source_metadata_fails_closed():
    # sol HIGH 3: non-default OperationSource metadata survives into emitted timeline ops.
    rop, _, _ = _replace_rop()
    rop._op_source_override = OperationSource(statute_id="1234/2020", corrected_by="corr/1")
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_inner_op_type_mismatch_fails_closed():
    # sol HIGH 2 residual: the subsection heading side-effect branches on op.op_type, not
    # the resolved action. A disagreeing inner op_type must block.
    rop, _, _ = _replace_rop()
    rop.op.op_type = OpType.INSERT  # resolved_action_type stays REPLACE
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_inner_body_chapter_move_from_fails_closed():
    # sol HIGH 3: apply reads rop.op.body_chapter_move_from (the nested owner).
    rop, _, _ = _replace_rop()
    rop.op.body_chapter_move_from = "3"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_lo_move_destination_decoy_fails_closed():
    # sol HIGH 5 residual: a non-null lo.move_destination is an unvalidated relocation decoy.
    rop, _, _ = _replace_rop()
    object.__setattr__(rop.op.lo, "move_destination", LegalAddress(path=(("chapter", "3"),)))
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_payloadless_replace_fails_closed():
    # sol MED 7: Replace/Insert MUST carry payload; a payloadless Replace is FI-impossible.
    rop, _, _ = _replace_rop()
    rop.muutos_ir = None  # Replace intent but no payload
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_statute_id_divergence_fails_closed():
    # sol pass-3 §3: OperationSource.statute_id must equal the projected resolved_source_statute.
    rop, _, _ = _replace_rop()
    rop._op_source_override = OperationSource(statute_id="9999/2020")  # resolved override is 1234/2020
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_nested_lo_target_divergence_fails_closed():
    # sol pass-3 §2: the landed-write boundary reads lo.target; a divergent nested target blocks.
    rop, _, _ = _replace_rop()
    object.__setattr__(rop.op.lo, "target", LegalAddress(path=(("section", "2"),)))
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_nested_lo_action_divergence_fails_closed():
    rop, _, _ = _replace_rop()
    object.__setattr__(rop.op.lo, "action", StructuralAction.REPEAL)  # maps to REPEAL != REPLACE
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_nested_lo_op_id_divergence_fails_closed():
    rop, _, _ = _replace_rop()
    object.__setattr__(rop.op.lo, "op_id", "op:fi:OTHER")
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_empty_statute_id_divergence_fails_closed():
    # sol pass-4: an EMPTY OperationSource.statute_id is emitted as the empty timeline
    # source identity, so it must still equal the projected resolved_source_statute.
    rop, _, _ = _replace_rop()
    rop._op_source_override = OperationSource(statute_id="")  # resolved override is "1234/2020"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_absent_op_source_with_nonempty_resolved_statute_fails_closed():
    # sol pass-5 HIGH: source PRESENCE is timeline-selecting. With resolved_op_source
    # None, snapshot emission falls back to amendment-level source metadata (source_title
    # + group dates), whereas a default-valued concrete source with the same resolved
    # statute preserves its own empty title — the two project identically but emit a
    # DIFFERENT ProvisionVersion.source. v0 must fail closed on the absent-source case
    # even when the resolved source statute is nonempty (distinct from the empty-statute
    # block, which trips on the source-slice statute owner).
    rop, _, _ = _replace_rop()
    rop._op_source_override = None  # resolved_source_statute override stays "1234/2020"
    assert rop.resolved_source_statute == "1234/2020"
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED


def test_missing_structural_unit_target_norm_fails_closed():
    # sol pass-4: when the address lacks the target_unit_kind structural step, the old
    # resolved_target_label fallback made the target_norm check vacuous. A subsection-only
    # address with target_unit_kind="section" must block (no fallback).
    address = LegalAddress(path=(("subsection", "1"),))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="x")
    lo = LegalOperation(
        op_id="op:fi:1", sequence=0, action=StructuralAction.REPLACE, target=address, payload=payload
    )
    op = AmendmentOp(
        op_id="op:fi:1", op_type=OpType.REPLACE, target_unit_kind="section", source_statute="1234/2020"
    )
    op.lo = lo
    rop = ResolvedOp(
        op=op, muutos_ir=payload, cross_ir=None, amend_sub_ir=None,
        target_norm="5", target_unit_kind="section", op_id="op:fi:1",
    )
    rop.intent = Replace(
        kind=IntentKind.REPLACE, target=NodeTarget(address), payload=cast("Any", payload),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace()),
    )
    rop._target_address_override = address
    rop._op_source_override = OperationSource(statute_id="1234/2020")
    rop._source_statute_override = "1234/2020"
    rop._provenance = Parsed(grammar_rule_id="R1")
    with pytest.raises(UnrepresentableSubjectError) as exc:
        extract_closed_executable_operation(rop)
    assert exc.value.code is _UNPROJECTED
