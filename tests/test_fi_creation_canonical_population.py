"""FI-C0B canonical INSERT population and conditional FI-C1 tests."""

from __future__ import annotations

import json
from dataclasses import fields, replace

import pytest

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.fi_creation_population import (
    FiCreationApplyDisposition,
    FiCreationCoverageDisposition,
    FiCreationOccupancy,
    FiCreationPopulationDisposition,
    build_fi_creation_population_account,
    project_fi_creation_c1_observations,
    project_fi_creation_canonical_member,
)
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.target_kind import TargetKind
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_pipeline import ReplaySignalBuffers
from lawvm.finland.replay_request import (
    ReplayCapturePolicy,
    ReplayXmlRequest,
    ReplayXmlSinks,
)
from lawvm.finland.relabel_identity import (
    AtomicSubsectionRelabelAuthorization,
    AtomicSubsectionWaveBlock,
    AtomicSubsectionWaveFailureCode,
)


def _synthetic_context(state: ReplayState) -> StatuteContext:
    return StatuteContext(
        id="synthetic/fi-c0b",
        title="FI-C0B synthetic",
        base_ir=state.ir,
        base_xml_bytes=b"<akn/>",
    )


def _synthetic_insert() -> tuple[ReplayState, LegalOperation, ResolvedOp]:
    existing = IRNode(
        kind=IRNodeKind.SECTION,
        label="59",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="existing"),),
    )
    state = ReplayState(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.HCONTAINER,
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="11",
                            children=(existing,),
                        ),
                    ),
                ),
            ),
        )
    )
    target = LegalAddress(path=(("chapter", "11"), ("section", "59a")))
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="59a",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="inserted"),),
    )
    source = OperationSource(
        statute_id="12/2015",
        effective="2015-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="12/2015",
            byte_offset=0,
            byte_len=4,
            quote_hash="sha256:" + "0" * 64,
        ),
    )
    operation = LegalOperation(
        op_id="synthetic_insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target,
        payload=payload,
        source=source,
    )
    amendment_op = AmendmentOp(
        op_id="synthetic_insert",
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="59a",
        target_chapter="11",
        lo=operation,
    )
    resolved = ResolvedOp.from_amendment_op(
        amendment_op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="59a",
        target_chapter="11",
    )
    return state, operation, resolved


def test_c0b_positive_uses_production_apply_boundary_and_closes_join() -> None:
    state, operation, resolved = _synthetic_insert()
    observations = []
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=_synthetic_context(state),
            rop=resolved,
            amendment_id="12/2015",
            replay_mode="official_consolidation",
        ),
        ApplyResolvedOpSinks(
            failed_ops_out=[],
            source_pathologies_out=[],
            mutation_events_out=[],
            findings_out=[],
            observed_touch_results_out=[],
            fi_creation_observations_out=observations,
        ),
    )

    assert result.disposition == "APPLIED"
    assert len(observations) == 1
    observation = observations[0]
    assert observation.apply_disposition is FiCreationApplyDisposition.APPLIED
    assert observation.target_after is FiCreationOccupancy.SUBSTANTIVE
    account = build_fi_creation_population_account(
        (project_fi_creation_canonical_member(operation),),
        tuple(observations),
    )
    assert account.canonical_insert_count == len(account.rows) == 1
    assert account.apply_observation_count == 1
    assert account.joined_apply_observation_count == 1
    assert not account.orphan_apply_observations
    assert account.rows[0].disposition is FiCreationPopulationDisposition.ELIGIBLE_CREATION_CANDIDATE
    projection = project_fi_creation_c1_observations(account)
    assert len(projection) == 1
    assert projection[0].authority == "observation_only"
    assert projection[0].replay_authorized is False
    assert projection[0].authorizes_mutation is False
    assert projection[0].apply_disposition is observation.apply_disposition
    assert projection[0].target_before is observation.target_before
    assert projection[0].target_after is observation.target_after
    assert projection[0].finding_codes == observation.finding_codes
    json.dumps(projection[0].to_projection(), sort_keys=True)
    assert projection[0].to_projection()["authorizes_mutation"] is False


def test_c0b_negative_dispositions_remain_typed_and_conserved() -> None:
    state, operation, resolved = _synthetic_insert()
    observations = []
    apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=_synthetic_context(state),
            rop=resolved,
            amendment_id="12/2015",
            replay_mode="official_consolidation",
        ),
        ApplyResolvedOpSinks(
            failed_ops_out=[],
            source_pathologies_out=[],
            mutation_events_out=[],
            findings_out=[],
            observed_touch_results_out=[],
            fi_creation_observations_out=observations,
        ),
    )
    positive = observations[0]
    member = project_fi_creation_canonical_member(operation)
    cases = (
        (replace(positive, apply_disposition=FiCreationApplyDisposition.NO_APPLY_PASS), FiCreationPopulationDisposition.NO_WRITE),
        (replace(positive, apply_disposition=FiCreationApplyDisposition.APPLY_FAILED), FiCreationPopulationDisposition.APPLY_FAILED),
        (replace(positive, parent_before=FiCreationOccupancy.ABSENT), FiCreationPopulationDisposition.PARENT_ABSENT),
        (replace(positive, target_before=FiCreationOccupancy.SUBSTANTIVE), FiCreationPopulationDisposition.TARGET_OCCUPIED),
        (replace(positive, target_after=FiCreationOccupancy.ABSENT), FiCreationPopulationDisposition.POST_TARGET_NOT_SUBSTANTIVE),
        (
            replace(positive, blocking_finding_codes=("blocking.synthetic",)),
            FiCreationPopulationDisposition.BLOCKING_FINDING,
        ),
        (
            replace(
                positive,
                coverage=FiCreationCoverageDisposition.RESIDUAL,
            ),
            FiCreationPopulationDisposition.RECEIPT_INCOMPLETE,
        ),
        (
            replace(positive, audit_status="violation"),
            FiCreationPopulationDisposition.AUDIT_VIOLATION,
        ),
        (
            replace(positive, boundary_disposition="violation"),
            FiCreationPopulationDisposition.CHANGED_PATH_OUTSIDE_TARGET,
        ),
        (
            replace(positive, residual_codes=("target_binding_mismatch",)),
            FiCreationPopulationDisposition.TARGET_BINDING_MISMATCH,
        ),
        (replace(positive, migration_count=1), FiCreationPopulationDisposition.MIGRATION_PRESENT),
        (replace(positive, identity=None), FiCreationPopulationDisposition.NOT_SENT_TO_APPLY),
    )
    for observation, expected in cases:
        account = build_fi_creation_population_account((member,), (observation,))
        assert account.canonical_insert_count == len(account.rows) == 1
        assert account.rows[0].disposition is expected
        assert account.apply_observation_count == 1
        assert account.joined_apply_observation_count + len(account.orphan_apply_observations) == 1
    unresolved_member = replace(
        member,
        identity=replace(
            member.identity,
            occurrence_body=None,
            occurrence_id=None,
        ),
    )
    unresolved_account = build_fi_creation_population_account(
        (unresolved_member,),
        (positive,),
    )
    assert (
        unresolved_account.rows[0].disposition
        is FiCreationPopulationDisposition.IDENTITY_UNRESOLVED
    )
    mismatched_member = replace(
        member,
        target_path=(("chapter", "11"), ("section", "60a")),
    )
    mismatched_account = build_fi_creation_population_account(
        (mismatched_member,),
        (positive,),
    )
    assert (
        mismatched_account.rows[0].disposition
        is FiCreationPopulationDisposition.TARGET_BINDING_MISMATCH
    )
    collision_account = build_fi_creation_population_account(
        (member, member),
        (positive,),
    )
    assert all(
        row.disposition is FiCreationPopulationDisposition.IDENTITY_UNRESOLVED
        for row in collision_account.rows
    )
    assert collision_account.joined_apply_observation_count == 0
    assert len(collision_account.orphan_apply_observations) == 1
    incomplete_account = build_fi_creation_population_account(
        (member,),
        (positive,),
        source_population_complete=False,
    )
    assert (
        incomplete_account.rows[0].disposition
        is FiCreationPopulationDisposition.SOURCE_POPULATION_INCOMPLETE
    )
    assert not incomplete_account.eligible_rows


def test_c0b_unmatched_apply_observation_is_not_dropped() -> None:
    state, operation, resolved = _synthetic_insert()
    observations = []
    apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=_synthetic_context(state),
            rop=resolved,
            amendment_id="12/2015",
            replay_mode="official_consolidation",
        ),
        ApplyResolvedOpSinks(fi_creation_observations_out=observations),
    )
    other_operation = replace(
        operation,
        target=LegalAddress(path=(("chapter", "11"), ("section", "60a"))),
    )
    other = project_fi_creation_canonical_member(other_operation)
    account = build_fi_creation_population_account((other,), tuple(observations))
    assert account.canonical_insert_count == 1
    assert account.rows[0].disposition is FiCreationPopulationDisposition.NOT_SENT_TO_APPLY
    assert len(account.orphan_apply_observations) == 1
    assert account.apply_observation_count == 1


def test_c0b_rows_are_compact_and_json_projectable() -> None:
    state, operation, resolved = _synthetic_insert()
    observations = []
    apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=state,
            ctx=_synthetic_context(state),
            rop=resolved,
            amendment_id="12/2015",
            replay_mode="official_consolidation",
        ),
        ApplyResolvedOpSinks(fi_creation_observations_out=observations),
    )
    observation = observations[0]
    assert all(not isinstance(getattr(observation, field.name), IRNode) for field in fields(observation))
    json.dumps(observation.to_projection(), sort_keys=True)
    assert observation.replay_authorized is False
    assert observation.authorizes_mutation is False


def test_c0b_insert_exception_is_retained_as_typed_apply_failure() -> None:
    state, operation, resolved = _synthetic_insert()
    observations = []
    with pytest.raises(ValueError, match="both authorized and blocked"):
        apply_resolved_op_with_audit(
            ApplyResolvedOpRequest(
                state=state,
                ctx=_synthetic_context(state),
                rop=resolved,
                amendment_id="12/2015",
                replay_mode="official_consolidation",
                atomic_subsection_wave_authorization=(
                    AtomicSubsectionRelabelAuthorization(
                        wave_id="synthetic-wave",
                        op_id="synthetic_insert",
                        source_path=(),
                        destination_path=(),
                    )
                ),
                atomic_subsection_wave_block=AtomicSubsectionWaveBlock(
                    wave_id="synthetic-wave",
                    parent_path=(),
                    member_op_ids=("synthetic_insert",),
                    failure_code=AtomicSubsectionWaveFailureCode.DUPLICATE_OR_BLANK_OP_ID,
                    reason="synthetic conflict",
                ),
            ),
            ApplyResolvedOpSinks(fi_creation_observations_out=observations),
        )
    assert len(observations) == 1
    assert observations[0].apply_disposition is FiCreationApplyDisposition.APPLY_EXCEPTION
    account = build_fi_creation_population_account(
        (project_fi_creation_canonical_member(operation),),
        tuple(observations),
    )
    assert account.rows[0].disposition is FiCreationPopulationDisposition.APPLY_FAILED


def test_c0b_capture_is_opt_in_and_never_hidden_replay_state() -> None:
    signals = ReplaySignalBuffers.empty()
    sinks = signals.process_sinks(
        compiled_ops_out=None,
        lo_ops_out=None,
        failed_ops_out=None,
        migration_events_out=None,
    )
    assert sinks.fi_creation_observations_out is None
    assert sinks.fi_creation_canonical_members_out is None


@pytest.mark.slow
def test_real_2000_547_insert_guard_liveness_and_c1_projection() -> None:
    observations = []
    accounts = []
    projections = []
    replay_xml(
        request=ReplayXmlRequest(
            parent_id="2000/547",
            mode="legal_pit",
            quiet=True,
            capture_policy=ReplayCapturePolicy(fi_creation_population=True),
        ),
        sinks=ReplayXmlSinks(
            fi_creation_observations_out=observations,
            fi_creation_population_accounts_out=accounts,
            fi_creation_c1_projections_out=projections,
        ),
    )
    assert accounts and accounts[0].canonical_insert_count == len(accounts[0].rows)
    assert any(row.target_path[-1] == ("section", "25a") for row in accounts[0].eligible_rows)
    assert len(projections) == len(accounts[0].eligible_rows)
    assert all(item.authority == "observation_only" for item in projections)


@pytest.mark.slow
def test_real_2021_978_45a_observation_is_separate_from_promotion_assessment() -> None:
    observations = []
    accounts = []
    replay_xml(
        request=ReplayXmlRequest(
            parent_id="2021/978",
            mode="legal_pit",
            quiet=True,
            capture_policy=ReplayCapturePolicy(fi_creation_population=True),
        ),
        sinks=ReplayXmlSinks(
            fi_creation_observations_out=observations,
            fi_creation_population_accounts_out=accounts,
        ),
    )
    assert accounts and accounts[0].canonical_insert_count == len(accounts[0].rows)
    assert any(
        row.target_path == (("chapter", "6"), ("section", "45a"))
        and row.disposition is FiCreationPopulationDisposition.ELIGIBLE_CREATION_CANDIDATE
        for row in accounts[0].rows
    )


@pytest.mark.slow
def test_c0b_sink_is_off_on_parity_for_legal_state_and_findings() -> None:
    plain = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2000/547",
            mode="legal_pit",
            quiet=True,
        ),
    )
    observations = []
    accounts = []
    observed = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2000/547",
            mode="legal_pit",
            quiet=True,
            capture_policy=ReplayCapturePolicy(fi_creation_population=True),
        ),
        sinks=ReplayXmlSinks(
            fi_creation_observations_out=observations,
            fi_creation_population_accounts_out=accounts,
        ),
    )
    assert observed.state.ir.to_jsonable_dict() == plain.state.ir.to_jsonable_dict()
    assert observed.products == plain.products
    assert observed.write_receipts == plain.write_receipts
    assert observed.migration_events == plain.migration_events
    assert observed.temporal_events == plain.temporal_events
    assert observed.timelines == plain.timelines
    assert observed.findings == plain.findings
    assert observed.projection_rows() == plain.projection_rows()
    assert accounts and accounts[0].canonical_insert_count == len(accounts[0].rows)
