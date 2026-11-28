from dataclasses import FrozenInstanceError, replace as dc_replace
from typing import Any, cast

import pytest
import lawvm.core.timeline as timeline_module

from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_legal_operation_projection,
)
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationOccurrenceDerivation,
    OperationSource,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
    TargetVersionDependency,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.provenance import MigrationEvent, SourceAnchor
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.timeline import (
    compile_timelines,
    compile_timelines_ex,
    materialize_pit_ex,
)
from lawvm.core.timeline_occurrence import (
    TimelineSnapshotOwnership,
    TimelineVersionExecutionDisposition,
    TimelineVersionIndexAccount,
    TimelineVersionIndexDisposition,
)
from lawvm.core.timeline_results import (
    MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    MaterializationLineageDecision,
    MaterializationLineagePlan,
    MaterializationAccount,
    MaterializationCoverage,
    MaterializationResult,
    MaterializationSelectorContextMismatch,
    MaterializationUnavailableError,
    TimelineBaseSeedAccount,
    TombstoneRecord,
    TimelineCompilationInputAccount,
    TimelineCompilationResult,
    TimelineIssue,
    TimelineIssueFindingDetail,
)
from lawvm.core.stage_result import Residual
from lawvm.core.temporary_expiry_presence import TemporaryExpiryPresenceAccount
from lawvm.core.timeline_plan import (
    TimelineCompilationPlan,
    TimelineDiagnosticExplanation,
    TimelinePlanEvent,
    TimelinePlanOperationIdentity,
    TimelinePlanOperationRef,
    TIMELINE_PLAN_OPERATION_IDENTITY_UNAVAILABLE,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes


def _address() -> LegalAddress:
    return LegalAddress(path=(("section", "1"),))


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="test/results",
        title="Results",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def test_timeline_input_residual_code_requires_an_exact_string() -> None:
    from lawvm.core.timeline_results import TimelineCompilationInputResidual

    class ResidualCodeSubtype(str):
        pass

    with pytest.raises(TypeError, match="code must be an exact string"):
        TimelineCompilationInputResidual(
            code=cast(
                Any,
                ResidualCodeSubtype("TIMELINE_INPUT_BASE_PROJECTION_UNAVAILABLE"),
            ),
            detail="exact field-species witness",
        )


def _expiry_account() -> TemporaryExpiryPresenceAccount:
    return TemporaryExpiryPresenceAccount(
        work_id="test/results",
        as_of="2024-01-01",
        expiry_horizon="2024-01-01",
        query_type="governing",
        territory=None,
        account_root="expiry-root",
    )


def test_timeline_plan_observation_is_typed_and_noninterfering() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/plan",
        title="Plan",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="op-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/1"),
        applicability=(
            ScopePredicate(dimension="territory", includes=frozenset({"FI"})),
            ScopePredicate(dimension="authority", includes=frozenset({"pilot"})),
        ),
        group_id="g-1",
    )
    event = TemporalEvent(
        event_id="event-1",
        kind="commence",
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(address,)),
        effective="2024-01-01",
        group_id="g-1",
    )

    without_plan = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    with_plan = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        include_plan=True,
    )
    with_plan_again = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        include_plan=True,
    )

    assert with_plan.timelines == without_plan.timelines
    assert with_plan.issues == without_plan.issues
    assert with_plan.base_seed_account is not None
    assert isinstance(with_plan.base_seed_account, TimelineBaseSeedAccount)
    assert with_plan.base_seed_account.seeded_address_count == 1
    assert with_plan.base_seed_account.effective_seed_date == "0000-00-00"
    assert with_plan.base_seed_account.enacted_seed_date == "0000-00-00"
    assert with_plan.base_seed_account.replay_authorized is False
    assert with_plan.preexecution_observation is not None
    assert with_plan.preexecution_observation.plan is with_plan.timeline_plan
    assert with_plan.preexecution_observation.base_seed_account is with_plan.base_seed_account
    assert with_plan.preexecution_observation.footprint_status == "not_computed"
    assert with_plan.preexecution_observation.replay_authorized is False
    assert with_plan.preexecution_observation.observation_root().startswith("sha256:")
    assert "base_seed_account" not in with_plan.to_wire_artifact().payload
    assert "preexecution_observation" not in with_plan.to_wire_artifact().payload
    assert without_plan.base_seed_account is None
    assert without_plan.preexecution_observation is None
    assert without_plan.timeline_plan is None
    plan = with_plan.timeline_plan
    assert plan is not None
    assert plan.replay_authorized is False
    assert plan.observation_status == "complete"
    assert plan.declared_population_status == "complete"
    assert plan.identity_capture_status == "partial"
    assert plan.execution_observation_status == "not_observed"
    input_account = with_plan.input_account
    assert input_account is not None
    assert plan.input_account_root == input_account.account_root
    assert plan.operations[0].reference.operation_id == "op-1"
    assert plan.operations[0].reference.identity.identity_status == "partial"
    assert plan.operations[0].reference.identity.effect_id.startswith("sha256:")
    assert "occurrence_source_anchor_missing" in (plan.operations[0].reference.identity.residual_codes)
    assert plan.operations[0].disposition == "planned"
    assert plan.operations[0].effective == "2024-01-01"
    applicability_by_dimension = {value.dimension: value for value in plan.operations[0].applicability}
    assert applicability_by_dimension["territory"].includes == ("FI",)
    assert applicability_by_dimension["authority"].includes == ("pilot",)
    assert plan.operations[0].unsupported_applicability_dimensions == ("authority",)
    assert plan.operations[0].authority_context.is_enacted_default()
    assert plan.events[0].event_id == "event-1"
    assert plan.events[0].selected is True
    assert plan.selected_operation_order == (plan.operations[0].reference,)
    assert plan.observation_root().startswith("sha256:")
    assert plan.to_wire()["observation_root"] == plan.observation_root()
    assert plan.issue_count == len(plan.issues) == 0
    assert plan.input_residuals == ()
    assert with_plan_again.timeline_plan is not None
    assert with_plan_again.timeline_plan.observation_root() == plan.observation_root()

    durable_artifact = with_plan.to_wire_artifact()
    assert "timeline_plan" not in durable_artifact.payload
    assert "observation_root" not in durable_artifact.payload
    assert "operations" not in durable_artifact.payload


def test_complete_history_input_account_is_always_live_and_projects_legacy_byte_identically() -> None:
    """The complete-history account is the one
    always-live canonical owner, not an opt-in post-hoc wrapper.

    ``compile_timelines_ex`` must build ``complete_history_input_account``
    on every call regardless of whether a caller requests the legacy
    observation sink, and it must not change the exact incumbent
    ``TimelineCompilationInputAccount`` root/wire it wraps. The contribution
    population is declared empty by construction under the current
    complete-history policy.
    """
    base = _statute()
    baseline = compile_timelines_ex(base, [])
    again = compile_timelines_ex(base, [])

    # The canonical owner is unconditional on the returned result.
    assert baseline.complete_history_input_account is not None
    assert again.complete_history_input_account is not None
    assert again.input_account == baseline.input_account
    assert again.to_wire_artifact().payload == baseline.to_wire_artifact().payload

    legacy_account = again.input_account
    baseline_account = baseline.input_account
    assert legacy_account is not None
    assert baseline_account is not None
    assert legacy_account.account_root == baseline_account.account_root
    assert legacy_account.to_wire() == baseline_account.to_wire()

    complete_account = again.complete_history_input_account
    baseline_complete_account = baseline.complete_history_input_account
    assert baseline_complete_account is not None
    assert complete_account.legacy_input_account is legacy_account
    assert complete_account.contribution_count == 0
    assert complete_account.complete() == legacy_account.complete()
    assert complete_account.account_root.startswith("sha256:")
    # The complete root uses a distinct hash domain from the legacy account
    # root it wraps, even though both project empty populations
    # deterministically.
    assert complete_account.account_root != legacy_account.account_root
    # Byte-identical across independent unconditional builds of the same
    # input (no opt-in-vs-not divergence).
    assert complete_account.account_root == baseline_complete_account.account_root

    # The private carrier has no public schema id/rider or public `to_wire()`.
    assert not complete_account.schema.startswith("lawvm.")
    assert not hasattr(complete_account, "to_wire")
    assert not hasattr(complete_account, "replay_authorized")
    assert not hasattr(complete_account.contribution_policy, "admits_nonempty_contribution")
    assert not hasattr(complete_account.contribution_policy, "to_wire")
    assert not complete_account.contribution_policy.schema.startswith("lawvm.")
    assert not complete_account.contribution_policy.policy_id.startswith("lawvm.")


def test_contribution_policy_admits_only_registered_policies() -> None:
    from lawvm.core.timeline_results import (
        TimelineContributionPolicy,
        _TIMELINE_CONTRIBUTION_POLICY_CHECKED,
        _TIMELINE_CONTRIBUTION_POLICY_EMPTY,
    )

    empty = TimelineContributionPolicy()
    assert empty.policy_id == _TIMELINE_CONTRIBUTION_POLICY_EMPTY
    assert empty.policy_root().startswith("sha256:")

    checked = TimelineContributionPolicy(policy_id=_TIMELINE_CONTRIBUTION_POLICY_CHECKED)
    assert checked.policy_id == _TIMELINE_CONTRIBUTION_POLICY_CHECKED
    assert checked.policy_root() != empty.policy_root()

    with pytest.raises(ValueError, match="not a registered"):
        TimelineContributionPolicy(policy_id="timeline.contribution_policy.internal.enabling")


def test_complete_history_input_account_rejects_nonempty_contribution_claim() -> None:
    from lawvm.core.timeline_results import (
        TimelineCompleteHistoryInputAccount,
        TimelineContributionPolicy,
        _contribution_input_population_root,
        _ordered_temporal_event_population_root,
    )

    base = _statute()
    result = compile_timelines_ex(base, [])
    legacy_account = result.input_account
    assert legacy_account is not None
    owned = ("sha256:" + ("a" * 64),)
    with pytest.raises(ValueError, match="proved-empty"):
        TimelineCompleteHistoryInputAccount(
            legacy_input_account=legacy_account,
            contribution_policy=TimelineContributionPolicy(),
            ordered_temporal_event_root=_ordered_temporal_event_population_root(()),
            contribution_count=1,
            contribution_occurrence_roots=owned,
            contribution_population_root=_contribution_input_population_root(owned),
        )


def test_checked_contribution_policy_refuses_unaccounted_and_miscounted_population() -> None:
    """STOP Finding 5: invented roots/counts cannot acquire admission."""

    from lawvm.core.timeline_results import (
        TimelineCompleteHistoryInputAccount,
        TimelineContributionPolicy,
        _TIMELINE_CONTRIBUTION_POLICY_CHECKED,
        _contribution_input_population_root,
        _ordered_temporal_event_population_root,
    )

    base = _statute()
    result = compile_timelines_ex(base, [])
    legacy_account = result.input_account
    assert legacy_account is not None
    ordered_root = _ordered_temporal_event_population_root(())
    invented = "sha256:" + ("c" * 64)
    owned = ("sha256:" + ("d" * 64),)

    with pytest.raises(ValueError, match="owned contribution occurrence-root cardinality"):
        TimelineCompleteHistoryInputAccount(
            legacy_input_account=legacy_account,
            contribution_policy=TimelineContributionPolicy(policy_id=_TIMELINE_CONTRIBUTION_POLICY_CHECKED),
            ordered_temporal_event_root=ordered_root,
            contribution_count=999,
            contribution_occurrence_roots=(),
            contribution_population_root=invented,
        )

    with pytest.raises(ValueError, match="does not recompute"):
        TimelineCompleteHistoryInputAccount(
            legacy_input_account=legacy_account,
            contribution_policy=TimelineContributionPolicy(policy_id=_TIMELINE_CONTRIBUTION_POLICY_CHECKED),
            ordered_temporal_event_root=ordered_root,
            contribution_count=1,
            contribution_occurrence_roots=owned,
            contribution_population_root=invented,
        )

    with pytest.raises(ValueError, match="owned contribution occurrence-root cardinality"):
        TimelineCompleteHistoryInputAccount(
            legacy_input_account=legacy_account,
            contribution_policy=TimelineContributionPolicy(policy_id=_TIMELINE_CONTRIBUTION_POLICY_CHECKED),
            ordered_temporal_event_root=ordered_root,
            contribution_count=1,
            contribution_occurrence_roots=owned + owned,
            contribution_population_root=_contribution_input_population_root(owned + owned),
        )


def test_checked_contribution_policy_admits_owned_recomputed_population() -> None:
    from lawvm.core.timeline_results import (
        TimelineCompleteHistoryInputAccount,
        _TIMELINE_CONTRIBUTION_POLICY_CHECKED,
        _TIMELINE_CONTRIBUTION_POLICY_EMPTY,
        _contribution_input_population_root,
        _ordered_temporal_event_population_root,
    )

    base = _statute()
    result = compile_timelines_ex(base, [])
    legacy_account = result.input_account
    assert legacy_account is not None
    ordered_root = _ordered_temporal_event_population_root(())
    owned = (
        "sha256:" + ("e" * 64),
        "sha256:" + ("f" * 64),
    )

    account = TimelineCompleteHistoryInputAccount.from_legacy_with_checked_contribution_population(
        legacy_account,
        ordered_temporal_event_root=ordered_root,
        contribution_occurrence_roots=owned,
    )
    assert account.contribution_policy.policy_id == _TIMELINE_CONTRIBUTION_POLICY_CHECKED
    assert account.contribution_count == 2
    assert account.contribution_occurrence_roots == owned
    assert account.contribution_population_root == _contribution_input_population_root(owned)
    assert account.legacy_input_account is legacy_account

    empty = TimelineCompleteHistoryInputAccount.from_legacy(
        legacy_account,
        ordered_temporal_event_root=ordered_root,
    )
    assert empty.contribution_policy.policy_id == _TIMELINE_CONTRIBUTION_POLICY_EMPTY
    assert empty.contribution_count == 0
    assert empty.contribution_occurrence_roots == ()
    assert empty.account_root != account.account_root


def test_complete_history_input_account_from_legacy_has_no_caller_selectable_policy() -> None:
    """No call site may choose a nonempty contribution policy.

    ``from_legacy`` always instantiates the sole registered empty policy
    internally; it takes no ``contribution_policy`` argument at all.
    """
    import inspect

    from lawvm.core.timeline_results import TimelineCompleteHistoryInputAccount

    signature = inspect.signature(TimelineCompleteHistoryInputAccount.from_legacy)
    assert "contribution_policy" not in signature.parameters
    checked = inspect.signature(TimelineCompleteHistoryInputAccount.from_legacy_with_checked_contribution_population)
    assert "contribution_policy" not in checked.parameters
    assert "contribution_occurrence_roots" in checked.parameters


def test_timeline_base_seed_account_binds_dates_and_base_forest() -> None:
    base = _statute()
    first = compile_timelines_ex(
        base,
        [],
        base_date="2000-01-01",
        base_enacted_date="2000-01-02",
        include_plan=True,
    )
    changed_date = compile_timelines_ex(
        base,
        [],
        base_date="2000-01-01",
        base_enacted_date="2000-01-03",
        include_plan=True,
    )
    changed_base = compile_timelines_ex(
        IRStatute(
            statute_id=base.statute_id,
            title="Changed title",
            body=base.body,
        ),
        [],
        base_date="2000-01-01",
        base_enacted_date="2000-01-02",
        include_plan=True,
    )

    assert first.base_seed_account is not None
    assert changed_date.base_seed_account is not None
    assert changed_base.base_seed_account is not None
    assert changed_date.base_seed_account.account_root != first.base_seed_account.account_root
    assert changed_base.base_seed_account.account_root != first.base_seed_account.account_root


def test_compile_owner_return_rejects_a_product_from_another_finish() -> None:
    """The serving map stays the finish bundle, and a swapped product cannot be owned."""

    from lawvm.core.timeline import _TimelineCompileOwnerReturn, _compile_timelines_owner

    base = _statute()
    owned = _compile_timelines_owner(base, [])
    other = _compile_timelines_owner(
        IRStatute(statute_id="test/other-finish", title="Other", body=base.body),
        [],
    )
    with pytest.raises(ValueError, match="frozen output must be the finish bundle"):
        _TimelineCompileOwnerReturn(
            compile_context_root=owned.compile_context_root,
            accepted_operations=owned.accepted_operations,
            execution_account=owned.execution_account,
            frozen_output_product=other.frozen_output_product,
            output_verification_agreement=owned.output_verification_agreement,
            finish_bundle=owned.finish_bundle,
        )
    public = compile_timelines(base, [])
    extended = compile_timelines_ex(base, [])
    assert public == dict(extended.timelines)
    assert extended.finish_bundle is not None
    assert extended.frozen_output_product is extended.finish_bundle.frozen_product
    assert extended.frozen_output_product == owned.frozen_output_product
    assert extended.output_verification_agreement == owned.output_verification_agreement


def test_parent_composition_relation_rejects_a_foreign_expectation() -> None:
    """A composition relation owns one expectation. A foreign one is not that relation."""

    from lawvm.core.timeline_results import (
        TimelineCheckedHistoryComposition,
        TimelineCheckedHistoryCompositionExpectedPopulation,
        TimelineParentCheckedCompositionRelation,
        TimelineParentCheckedOutputComposition,
        TimelineParentOrdinaryCompositionRelation,
    )

    composition = object.__new__(TimelineCheckedHistoryComposition)
    owned_expectation = object.__new__(TimelineCheckedHistoryCompositionExpectedPopulation)
    foreign_expectation = object.__new__(TimelineCheckedHistoryCompositionExpectedPopulation)
    object.__setattr__(composition, "expected_population", owned_expectation)
    with pytest.raises(ValueError, match="does not own the supplied expectation"):
        TimelineParentCheckedCompositionRelation(
            composition=composition,
            expected_population=foreign_expectation,
        )
    relation = TimelineParentCheckedCompositionRelation(
        composition=composition,
        expected_population=owned_expectation,
    )
    assert relation.composition is composition
    assert relation.expected_population is owned_expectation
    ordinary_shell = object.__new__(TimelineParentOrdinaryCompositionRelation)
    with pytest.raises(TypeError, match="checked parent output requires its checked relation"):
        TimelineParentCheckedOutputComposition(
            relation=cast(Any, ordinary_shell),
            output_binding=cast(Any, object()),
        )


def test_compile_timelines_has_no_posthoc_plan_rail() -> None:
    import inspect

    source = inspect.getsource(timeline_module._write_admitted_timelines)
    assert "_append_observation_plan" not in source
    assert "candidate is cited" not in source
    assert "selected_iteration" in source
    assert "_build_prewrite_compilation_plan" not in source
    assert "compute_incumbent_prewrite_plan" in source
    assert "_project_prewrite_compilation_plan" in source
    assert "_TimelineExecutionSelection" not in source
    assert "prewrite_plan.observation_status" not in source
    assert "planner_input_out" not in source
    assert "TimelineBindingSeedInput" not in source
    assert "seed_timeline_target_binding_account" not in source
    assert "execute_timeline_version" in source
    assert "TimelineVersionExecutionAccount" in source
    assert "insert payload is missing" not in source
    assert "replace payload is missing" not in source
    assert "_resolve_target" not in source
    for function in (
        compile_timelines,
        compile_timelines_ex,
        timeline_module._compile_timelines_owner,
    ):
        assert not any(
            name.endswith("_out") for name in inspect.signature(function).parameters
        )


def test_timeline_q2_execution_selection_is_captured_before_incumbent_fold() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/effective-date-execution-selection",
        title="Effective-date execution selection",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="effective-date-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/effective-date", effective="2024-01-01"),
        group_id="effective-date-group",
    )
    event = TemporalEvent(
        event_id="effective-date-event",
        kind="commence",
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(address,)),
        effective="2024-01-01",
        group_id="effective-date-group",
    )
    result = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    ordinary = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )

    assert result.timelines == ordinary.timelines
    assert result.issues == ordinary.issues
    index_account = result.version_index_account
    assert type(index_account) is TimelineVersionIndexAccount
    execution_account = index_account.execution_account
    assert execution_account.original_operations == (operation,)
    assert execution_account.original_temporal_events == (event,)
    assert execution_account.prewrite_plan.selected_operation_order[0].operation_id == "effective-date-op"
    outcome = execution_account.operation_executions[0]
    assert outcome.occurrence_ref.occurrence_coordinate == 0
    assert outcome.named_binding is not None
    assert outcome.named_binding.bound_target == address
    assert type(outcome.prestate) is ProvisionTimeline
    prestate_content = outcome.prestate.versions[0].content
    assert prestate_content is not None
    assert prestate_content.text == "old"
    assert type(execution_account.event_executions[0].plan_occurrence) is TimelinePlanEvent
    assert execution_account.event_executions[0].plan_occurrence.event_id == "effective-date-event"
    assert execution_account.executes_versions is True
    assert execution_account.authorizes_mutation is False
    assert execution_account.binds_targets is False
    assert execution_account.seeds_versions is False
    assert execution_account.operation_executions[0].disposition is TimelineVersionExecutionDisposition.EXECUTED
    executed = execution_account.operation_executions[0]
    assert executed.write_address == address
    assert len(executed.deltas) == 1
    assert executed.deltas[0].version.content is not None
    assert executed.deltas[0].version.content.text == "new"
    assert type(index_account) is TimelineVersionIndexAccount
    assert index_account.indexes_versions() is True
    assert index_account.executes_versions() is False
    assert index_account.authorizes_mutation is False
    assert index_account.binds_targets() is False
    assert index_account.seeds_versions() is False
    indexed = index_account.operation_items[0]
    assert indexed.disposition is TimelineVersionIndexDisposition.INDEXED
    assert indexed.address == address
    assert indexed.version is executed.deltas[0].version
    assert indexed.snapshot_ownership is not None
    assert indexed.snapshot_ownership is not TimelineSnapshotOwnership.UNRESOLVED
    assert index_account.names_snapshot_ownership() is True
    assert any(version == indexed.version for version in result.timelines[address].versions)
    assert all(version is not indexed.version for version in result.timelines[address].versions)
    content = result.timelines[address].versions[-1].content
    assert content is not None
    assert content.text == "new"


def test_timeline_issue_rejects_unknown_kind() -> None:
    with pytest.raises(ValueError, match="kind"):
        TimelineIssue(kind=cast(Any, "python_order_won"), message="unowned selection")


@pytest.mark.parametrize(
    ("identity_status", "effect_id", "occurrence_id"),
    [
        ("resolved", "", "sha256:occurrence"),
        ("resolved", "sha256:effect", None),
        ("partial", "", None),
        ("partial", "sha256:effect", "sha256:occurrence"),
        ("unresolved", "sha256:effect", None),
        ("unavailable", "sha256:effect", None),
    ],
)
def test_timeline_plan_identity_status_cannot_overclaim_shape(
    identity_status: str,
    effect_id: str,
    occurrence_id: str | None,
) -> None:
    with pytest.raises(ValueError, match="identity_status|occurrence_id"):
        TimelinePlanOperationIdentity(
            identity_status=cast(Any, identity_status),
            effect_id=effect_id,
            occurrence_id=occurrence_id,
        )


def test_timeline_plan_blank_operation_id_accepts_canonical_identity_verdict() -> None:
    identity = TimelinePlanOperationIdentity(
        identity_status="partial",
        effect_id="sha256:effect",
        residual_codes=("occurrence_source_anchor_missing",),
    )

    reference = TimelinePlanOperationRef(
        source_statute="",
        operation_id="",
        sequence=0,
        target=_address(),
        occurrence_index=0,
        identity=identity,
    )
    assert reference.identity is identity

    unavailable_identity = TimelinePlanOperationIdentity(
        identity_status="unavailable",
        residual_codes=(TIMELINE_PLAN_OPERATION_IDENTITY_UNAVAILABLE,),
    )
    reference = TimelinePlanOperationRef(
        source_statute="",
        operation_id="",
        sequence=0,
        target=_address(),
        occurrence_index=0,
        identity=unavailable_identity,
    )
    assert reference.operation_id == ""
    assert reference.identity is unavailable_identity


def test_timeline_plan_and_production_share_blank_id_partial_verdict() -> None:
    address = _address()
    base = IRStatute(
        statute_id="test/unaddressable-plan-reference",
        title="Unaddressable plan reference",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id=""),
    )

    result = compile_timelines_ex(base, [operation], include_plan=True)

    plan = result.timeline_plan
    assert plan is not None
    row = plan.operations[0]
    assert row.reference.operation_id == ""
    assert row.reference.identity.identity_status == "partial"
    assert row.reference.identity.effect_id
    assert row.reference.identity.occurrence_id is None
    assert row.reference.identity.residual_codes == (
        "occurrence_effect_moment_missing",
        "occurrence_source_anchor_missing",
        "occurrence_source_unit_missing",
    )


def test_blank_id_resolved_identity_is_shared_by_owner_production_and_plan() -> None:
    from lawvm.core.ir import build_legal_operation_without_scope_confidence
    from lawvm.core.operation_calculus import project_operation_identity_population

    address = _address()
    base = IRStatute(
        statute_id="test/resolved-blank-plan-reference",
        title="Resolved blank plan reference",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="",
        sequence=7,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/resolved-blank",
            effective="2024-01-01",
            source_anchor=SourceAnchor(
                source_artifact_id="artifact:resolved-blank",
                byte_offset=0,
                byte_len=4,
                quote_hash="sha256:" + ("3c" * 32),
            ),
        ),
    )
    owner = (
        project_operation_identity_population((build_legal_operation_without_scope_confidence(operation),))
        .rows[0]
        .identity
    )
    result = compile_timelines_ex(base, [operation], include_plan=True)

    assert owner.effect_id and owner.occurrence_id
    plan = result.timeline_plan
    assert plan is not None
    plan_identity = plan.operations[0].reference.identity
    assert plan_identity.identity_status == "resolved"
    assert plan_identity.effect_id == owner.effect_id
    assert plan_identity.occurrence_id == owner.occurrence_id


def test_timeline_output_refuses_repeated_operation_without_intrinsic_distinction() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/repeated-operation-occurrence",
        title="Repeated operation occurrence",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="duplicate-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/duplicate"),
    )
    from lawvm.core.timeline_occurrence import (
        TimelineProducerIdentityCollisionError,
    )

    with pytest.raises(
        TimelineProducerIdentityCollisionError,
        match="duplicate producer root",
    ):
        compile_timelines_ex(base, [operation, operation], include_plan=True)


def test_timeline_output_refuses_duplicate_intrinsic_plan_identity() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/duplicate-identity",
        title="Duplicate identity",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    source_anchor = SourceAnchor(
        source_artifact_id="fi:duplicate-identity",
        byte_offset=0,
        byte_len=4,
        quote_hash="sha256:" + "a" * 64,
    )

    def operation(*, op_id: str, sequence: int) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            source=OperationSource(
                statute_id="2024/duplicate-identity",
                effective="2024-01-01",
                source_anchor=source_anchor,
            ),
        )

    from lawvm.core.timeline_occurrence import (
        TimelineProducerIdentityCollisionError,
    )

    with pytest.raises(
        TimelineProducerIdentityCollisionError,
        match="duplicate producer root",
    ):
        compile_timelines_ex(
            base,
            [
                operation(op_id="batch:1", sequence=1),
                operation(op_id="batch:2", sequence=2),
            ],
            include_plan=True,
        )


def test_forged_distinct_derivation_riders_cannot_mint_producer_distinction() -> None:
    from lawvm.core.operation_calculus import (
        OperationIdentityResidualCode,
        project_operation_identity,
        project_operation_identity_population,
    )
    from lawvm.core.timeline_occurrence import TimelineProducerIdentityCollisionError

    address = _address()
    proposed_parent = LegalAddress(path=(("section", "2"),))
    anchor = SourceAnchor(
        source_artifact_id="artifact:forged-distinct-riders",
        byte_offset=4,
        byte_len=8,
        quote_hash="sha256:" + ("4d" * 32),
    )
    source = OperationSource(
        statute_id="2024/forged-distinct-riders",
        effective="2024-01-01",
        source_anchor=anchor,
    )

    def child(parent_effect_id: str, *, op_id: str, sequence: int) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            source=source,
            group_id="group:forged-distinct-riders",
            producer_occurrence_derivation=OperationOccurrenceDerivation(
                rule_id="test.forged_derivation",
                parent_effect_id=parent_effect_id,
                parent_action=StructuralAction.INSERT,
                parent_target=proposed_parent,
            ),
        )

    first = child("sha256:" + ("11" * 32), op_id="forged-a", sequence=1)
    second = child("sha256:" + ("22" * 32), op_id="forged-b", sequence=2)
    population = project_operation_identity_population((first, second))

    assert population.rows[0].identity.occurrence_id == population.rows[1].identity.occurrence_id
    assert all(
        row.derivation_proof is None
        and tuple(residual.code for residual in row.derivation_residuals)
        == (OperationIdentityResidualCode.DERIVATION_PARENT_NOT_IN_POPULATION,)
        for row in population.rows
    )
    assert (
        population.rows[0].identity.occurrence_id
        == project_operation_identity(dc_replace(first, producer_occurrence_derivation=None)).occurrence_id
    )

    base = IRStatute(
        statute_id="test/forged-distinct-riders",
        title="Forged distinct riders",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    with pytest.raises(TimelineProducerIdentityCollisionError):
        compile_timelines_ex(base, [first, second], include_plan=True)


def test_failed_derivation_proposal_cannot_distinguish_duplicate_producer() -> None:
    from lawvm.core.operation_calculus import (
        OperationIdentityResidualCode,
        project_operation_identity_population,
    )
    from lawvm.core.timeline_occurrence import (
        TimelineProducerIdentityCollisionError,
    )

    address = _address()
    source = OperationSource(
        statute_id="2024/failed-proposal-duplicate",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:failed-proposal-duplicate",
            byte_offset=5,
            byte_len=11,
            quote_hash="sha256:" + ("3c" * 32),
        ),
    )
    first = LegalOperation(
        op_id="legacy:first",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=source,
    )
    second = dc_replace(
        first,
        op_id="legacy:second",
        sequence=2,
        producer_occurrence_derivation=OperationOccurrenceDerivation(
            rule_id="test.absent_parent_proposal.v1",
            parent_effect_id="sha256:" + ("7a" * 32),
            parent_action=StructuralAction.INSERT,
            parent_target=LegalAddress(path=(("section", "9"),)),
        ),
    )

    population = project_operation_identity_population((first, second))
    first_row, failed_proposal_row = population.rows
    assert failed_proposal_row.derivation_proof is None
    assert tuple(residual.code for residual in failed_proposal_row.derivation_residuals) == (
        OperationIdentityResidualCode.DERIVATION_PARENT_NOT_IN_POPULATION,
    )
    assert tuple(residual.code for residual in failed_proposal_row.identity.residuals) == (
        OperationIdentityResidualCode.DERIVATION_PARENT_NOT_IN_POPULATION,
    )
    (unridered_row,) = project_operation_identity_population(
        (dc_replace(second, producer_occurrence_derivation=None),)
    ).rows
    assert failed_proposal_row.producer_identity == unridered_row.producer_identity
    assert (
        first_row.producer_identity.producer_occurrence_root
        == failed_proposal_row.producer_identity.producer_occurrence_root
    )
    assert first_row.producer_identity.residual_codes == ()
    assert failed_proposal_row.producer_identity.residual_codes == ()

    base = IRStatute(
        statute_id="test/failed-proposal-duplicate",
        title="Failed proposal duplicate",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    with pytest.raises(
        TimelineProducerIdentityCollisionError,
        match="duplicate producer root",
    ):
        compile_timelines_ex(base, [first, second], include_plan=True)


def test_same_parent_relation_collides_while_distinct_parent_relations_compile() -> None:
    from lawvm.core.operation_calculus import (
        project_operation_identity,
        project_operation_identity_population,
        project_operation_producer_identity,
    )

    child_target = _address()
    parent_targets = (
        LegalAddress(path=(("section", "2"),)),
        LegalAddress(path=(("section", "3"),)),
    )
    source = OperationSource(
        statute_id="2024/proved-riders",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:proved-riders",
            byte_offset=12,
            byte_len=9,
            quote_hash="sha256:" + ("5e" * 32),
        ),
    )
    parents = tuple(
        LegalOperation(
            op_id=f"parent-{index}",
            sequence=index,
            action=StructuralAction.INSERT,
            target=target,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label=target.leaf_label(),
                text=f"parent {index}",
            ),
            source=source,
            group_id="group:proved-riders",
        )
        for index, target in enumerate(parent_targets)
    )
    parent_effect_ids = tuple(project_operation_identity(parent).effect_id for parent in parents)

    def child(index: int) -> LegalOperation:
        return LegalOperation(
            op_id=f"child-{index}",
            sequence=10 + index,
            action=StructuralAction.REPLACE,
            target=child_target,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="child"),
            source=source,
            group_id="group:proved-riders",
            producer_occurrence_derivation=OperationOccurrenceDerivation(
                rule_id="test.proved_derivation",
                parent_effect_id=parent_effect_ids[index],
                parent_action=StructuralAction.INSERT,
                parent_target=parent_targets[index],
            ),
        )

    children = (child(0), child(1))
    proved = project_operation_identity_population((*parents, *children))
    proved_rows = proved.rows[-2:]
    assert all(row.derivation_proof is not None for row in proved_rows)
    assert len({row.identity.occurrence_id for row in proved_rows}) == 2

    shared_proposal = children[0].producer_occurrence_derivation
    assert shared_proposal is not None
    forged_children = (
        children[0],
        dc_replace(children[1], producer_occurrence_derivation=shared_proposal),
    )
    forged = project_operation_identity_population((*parents, *forged_children))
    forged_rows = forged.rows[-2:]
    assert all(row.derivation_proof is not None for row in forged_rows)
    assert len({row.identity.occurrence_id for row in forged_rows}) == 1
    assert project_operation_producer_identity(forged_rows[0]) == project_operation_producer_identity(forged_rows[1])


def test_proposal_spelling_cannot_distinguish_one_causal_parent_relation() -> None:
    from lawvm.core.operation_calculus import (
        project_operation_identity,
        project_operation_identity_population,
    )
    from lawvm.core.timeline_occurrence import TimelineProducerIdentityCollisionError

    source = OperationSource(
        statute_id="2024/proposal-spelling",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:proposal-spelling",
            byte_offset=8,
            byte_len=12,
            quote_hash="sha256:" + ("6a" * 32),
        ),
    )
    parent_target = LegalAddress(path=(("section", "2"),))
    parent = LegalOperation(
        op_id="parent",
        sequence=0,
        action=StructuralAction.INSERT,
        target=parent_target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="parent"),
        source=source,
        group_id="group:proposal-spelling",
    )
    parent_effect_id = project_operation_identity(parent).effect_id

    def child(*, rule_id: str, op_id: str, sequence: int) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=_address(),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="child"),
            source=source,
            group_id="group:proposal-spelling",
            producer_occurrence_derivation=OperationOccurrenceDerivation(
                rule_id=rule_id,
                parent_effect_id=parent_effect_id,
                parent_action=parent.action,
                parent_target=parent.target,
            ),
        )

    children = (
        child(rule_id="test.proposal.spelling.a", op_id="child-a", sequence=1),
        child(rule_id="test.proposal.spelling.b", op_id="child-b", sequence=2),
    )
    population = project_operation_identity_population((parent, *children))
    child_rows = population.rows[-2:]

    assert all(row.derivation_proof is not None for row in child_rows)
    assert child_rows[0].derivation_proof is not None and child_rows[1].derivation_proof is not None
    assert child_rows[0].derivation_proof.proposal.rule_id != child_rows[1].derivation_proof.proposal.rule_id
    assert child_rows[0].identity.effect_id == child_rows[1].identity.effect_id
    assert child_rows[0].identity.occurrence_body == child_rows[1].identity.occurrence_body
    assert child_rows[0].identity.occurrence_id == child_rows[1].identity.occurrence_id
    assert child_rows[0].identity.legacy != child_rows[1].identity.legacy
    assert (
        child_rows[0].producer_identity.producer_occurrence_root
        == child_rows[1].producer_identity.producer_occurrence_root
    )
    occurrence_body = child_rows[0].identity.occurrence_body
    assert occurrence_body is not None and occurrence_body.derivation is not None
    assert occurrence_body.to_projection()["derivation"] == {
        "relation_kind": "derived_from_admitted_parent_occurrence",
        "parent_admitted_occurrence_root": (population.rows[0].producer_identity.producer_occurrence_root),
    }

    base = IRStatute(
        statute_id="test/proposal-spelling",
        title="Proposal spelling",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    with pytest.raises(TimelineProducerIdentityCollisionError):
        compile_timelines_ex(base, [parent, *children])


def test_mutual_derivation_cycle_is_typed_and_refused() -> None:
    from lawvm.core.operation_calculus import (
        OperationIdentityResidualCode,
        project_operation_identity,
        project_operation_identity_population,
    )
    from lawvm.core.timeline_occurrence import TimelineProducerIdentityCollisionError

    source = OperationSource(
        statute_id="2024/mutual-derivation-cycle",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:mutual-derivation-cycle",
            byte_offset=0,
            byte_len=10,
            quote_hash="sha256:" + ("7b" * 32),
        ),
    )
    sibling = LegalOperation(
        op_id="sibling",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="same"),
        source=source,
        group_id="group:mutual-derivation-cycle",
    )
    sibling_effect_id = project_operation_identity(sibling).effect_id

    def cyclic_sibling(*, op_id: str, sequence: int, rule_id: str) -> LegalOperation:
        return dc_replace(
            sibling,
            op_id=op_id,
            sequence=sequence,
            producer_occurrence_derivation=OperationOccurrenceDerivation(
                rule_id=rule_id,
                parent_effect_id=sibling_effect_id,
                parent_action=sibling.action,
                parent_target=sibling.target,
            ),
        )

    operations = (
        cyclic_sibling(op_id="sibling-a", sequence=1, rule_id="test.cycle.a"),
        cyclic_sibling(op_id="sibling-b", sequence=2, rule_id="test.cycle.b"),
    )
    population = project_operation_identity_population(operations)

    assert all(row.derivation_proof is None for row in population.rows)
    assert all(
        tuple(residual.code for residual in row.derivation_residuals)
        == (OperationIdentityResidualCode.DERIVATION_CYCLE,)
        for row in population.rows
    )
    assert all(
        tuple(residual.code for residual in row.identity.residuals) == (OperationIdentityResidualCode.DERIVATION_CYCLE,)
        for row in population.rows
    )
    assert (
        population.rows[0].producer_identity.producer_occurrence_root
        == population.rows[1].producer_identity.producer_occurrence_root
    )

    base = IRStatute(
        statute_id="test/mutual-derivation-cycle",
        title="Mutual derivation cycle",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    with pytest.raises(TimelineProducerIdentityCollisionError):
        compile_timelines_ex(base, list(operations))


def test_chained_derivation_binds_the_admitted_parent_occurrence() -> None:
    from lawvm.core.operation_calculus import (
        OperationIdentityPopulationProjection,
        project_operation_identity,
        project_operation_identity_population,
    )

    source = OperationSource(
        statute_id="2024/chained-derivations",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:chained-derivations",
            byte_offset=16,
            byte_len=12,
            quote_hash="sha256:" + ("8c" * 32),
        ),
    )
    parent_targets = (
        LegalAddress(path=(("section", "2"),)),
        LegalAddress(path=(("section", "3"),)),
    )

    def root_parent(index: int) -> LegalOperation:
        target = parent_targets[index]
        return LegalOperation(
            op_id=f"root-parent-{index}",
            sequence=index,
            action=StructuralAction.INSERT,
            target=target,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label=target.leaf_label(),
                text=f"root parent {index}",
            ),
            source=source,
            group_id="group:chained-derivations",
        )

    middle_base = LegalOperation(
        op_id="middle",
        sequence=10,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "4"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="4", text="middle"),
        source=source,
        group_id="group:chained-derivations",
    )
    middle_effect_id = project_operation_identity(middle_base).effect_id
    leaf = LegalOperation(
        op_id="leaf",
        sequence=20,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "5"),)),
        destination=LegalAddress(path=(("section", "6"),)),
        source=source,
        group_id="group:chained-derivations",
        producer_occurrence_derivation=OperationOccurrenceDerivation(
            rule_id="test.chain.leaf",
            parent_effect_id=middle_effect_id,
            parent_action=middle_base.action,
            parent_target=middle_base.target,
        ),
    )

    def population_for_parent(index: int) -> OperationIdentityPopulationProjection:
        parent = root_parent(index)
        middle = dc_replace(
            middle_base,
            producer_occurrence_derivation=OperationOccurrenceDerivation(
                rule_id=f"test.chain.middle.{index}",
                parent_effect_id=project_operation_identity(parent).effect_id,
                parent_action=parent.action,
                parent_target=parent.target,
            ),
        )
        return project_operation_identity_population((parent, middle, leaf))

    first = population_for_parent(0)
    second = population_for_parent(1)
    first_middle, first_leaf = first.rows[1:]
    second_middle, second_leaf = second.rows[1:]

    assert first_middle.derivation_proof is not None
    assert first_leaf.derivation_proof is not None
    assert second_middle.derivation_proof is not None
    assert second_leaf.derivation_proof is not None
    assert first_leaf.derivation_proof.parent_occurrence_id == (first_middle.identity.occurrence_id)
    assert first_leaf.derivation_proof.parent_admitted_occurrence_root == (
        first_middle.producer_identity.producer_occurrence_root
    )
    assert second_leaf.derivation_proof.parent_occurrence_id == (second_middle.identity.occurrence_id)
    assert second_leaf.derivation_proof.parent_admitted_occurrence_root == (
        second_middle.producer_identity.producer_occurrence_root
    )
    assert first_leaf.derivation_proof.parent_occurrence_id != second_leaf.derivation_proof.parent_occurrence_id
    assert (
        first_leaf.derivation_proof.parent_admitted_occurrence_root
        != second_leaf.derivation_proof.parent_admitted_occurrence_root
    )
    assert (
        first_middle.producer_identity.producer_occurrence_root
        != second_middle.producer_identity.producer_occurrence_root
    )
    assert (
        first_leaf.producer_identity.producer_occurrence_root != second_leaf.producer_identity.producer_occurrence_root
    )


def test_production_consumes_the_frozen_population_producer_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.operation_calculus as calculus_module
    from lawvm.core.timeline_occurrence import (
        TimelineProducerIdentityCollisionError,
    )
    from lawvm.core.timeline_output_verification import TimelineOutputVerificationAgreement

    base = IRStatute(
        statute_id="test/frozen-operation-producer-root",
        title="Frozen operation producer root",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    source = OperationSource(
        statute_id="2024/frozen-operation-producer-root",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:frozen-operation-producer-root",
            byte_offset=0,
            byte_len=8,
            quote_hash="sha256:" + ("9d" * 32),
        ),
    )

    def operation(*, op_id: str, sequence: int) -> LegalOperation:
        return LegalOperation(
            op_id=op_id,
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=_address(),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            source=source,
        )

    first = operation(op_id="legacy:first", sequence=1)
    second = operation(op_id="legacy:second", sequence=2)
    foreign = dc_replace(
        first,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="foreign producer fact",
        ),
    )
    first_row = calculus_module.project_operation_identity_population((first,)).rows[0]
    foreign_row = calculus_module.project_operation_identity_population((foreign,)).rows[0]
    with pytest.raises(ValueError, match="does not recompute"):
        dc_replace(
            first_row,
            producer_identity=foreign_row.producer_identity,
        )

    baseline = compile_timelines_ex(base, [first])
    baseline_product = baseline.frozen_output_product
    assert baseline_product is not None
    baseline_agreement = baseline.output_verification_agreement
    assert type(baseline_agreement) is TimelineOutputVerificationAgreement

    def legacy_projector(row: Any) -> dict[str, object]:
        return {"legacy_operation_id": row.operation.op_id}

    monkeypatch.setattr(
        calculus_module,
        "project_operation_producer_identity",
        legacy_projector,
    )
    monkeypatch.setattr(
        calculus_module,
        "_operation_producer_identity_body",
        legacy_projector,
    )
    monkeypatch.setattr(
        timeline_module,
        "project_operation_producer_identity",
        legacy_projector,
        raising=False,
    )

    compiled = compile_timelines_ex(base, [first])
    assert compiled.frozen_output_product == baseline_product
    assert compiled.output_verification_agreement == baseline_agreement
    with pytest.raises(TimelineProducerIdentityCollisionError):
        compile_timelines_ex(base, [first, second])


def test_population_row_recomputation_rejects_delegating_builder_widening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.operation_calculus as calculus_module
    from lawvm.core.operation_calculus import (
        OperationIdentityProjection,
        OperationProducerIdentityProjection,
        ProvedOperationOccurrenceDerivation,
    )

    operation = LegalOperation(
        op_id="legacy:poisoned-builder",
        sequence=73,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/poisoned-builder",
            effective="2024-01-01",
            source_anchor=SourceAnchor(
                source_artifact_id="artifact:poisoned-builder",
                byte_offset=3,
                byte_len=9,
                quote_hash="sha256:" + ("8b" * 32),
            ),
        ),
    )
    real_builder = calculus_module._build_operation_producer_identity_projection

    def widened_builder(
        candidate: LegalOperation,
        identity: OperationIdentityProjection,
        proved_derivation: ProvedOperationOccurrenceDerivation | None,
    ) -> OperationProducerIdentityProjection:
        projection = real_builder(candidate, identity, proved_derivation)
        occurrence_preimage = dict(projection.occurrence_preimage)
        occurrence_preimage["legacy_operation_id"] = candidate.op_id
        return dc_replace(
            projection,
            occurrence_preimage=occurrence_preimage,
        )

    monkeypatch.setattr(
        calculus_module,
        "_build_operation_producer_identity_projection",
        widened_builder,
    )
    with pytest.raises(
        ValueError,
        match="producer_identity does not recompute from the admitted row",
    ):
        calculus_module.project_operation_identity_population((operation,))


def test_population_row_recomputation_rejects_rebound_preimage_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.operation_calculus as calculus_module
    from lawvm.core.operation_calculus import (
        OperationIdentityProjection,
        ProvedOperationOccurrenceDerivation,
    )

    source = OperationSource(
        statute_id="2024/rebound-preimage",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:rebound-preimage",
            byte_offset=2,
            byte_len=8,
            quote_hash="sha256:" + ("5b" * 32),
        ),
    )
    first = LegalOperation(
        op_id="legacy:preimage:first",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=source,
    )
    second = dc_replace(
        first,
        op_id="legacy:preimage:second",
        sequence=2,
    )
    real_preimage = calculus_module._operation_producer_occurrence_preimage

    def widened_preimage(
        operation: LegalOperation,
        identity: OperationIdentityProjection,
        proved_derivation: ProvedOperationOccurrenceDerivation | None,
    ) -> dict[str, object]:
        projection = real_preimage(operation, identity, proved_derivation)
        return {
            **projection,
            "legacy_operation_id": operation.op_id,
        }

    monkeypatch.setattr(
        calculus_module,
        "_operation_producer_occurrence_preimage",
        widened_preimage,
    )
    with pytest.raises(
        ValueError,
        match="producer_identity does not recompute from the admitted row",
    ):
        calculus_module.project_operation_identity_population((first, second))


def test_population_row_recomputation_rejects_rebound_identity_projector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.operation_calculus as calculus_module
    from lawvm.core.operation_calculus import (
        OperationIdentityResidual,
        OperationIdentityProjection,
        ProvedOperationOccurrenceDerivation,
    )

    source = OperationSource(
        statute_id="2024/rebound-identity-projector",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:rebound-identity-projector",
            byte_offset=4,
            byte_len=12,
            quote_hash="sha256:" + ("6c" * 32),
        ),
    )
    first = LegalOperation(
        op_id="legacy:identity:first",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=source,
    )
    second = dc_replace(
        first,
        op_id="legacy:identity:second",
        sequence=2,
    )
    real_projector = calculus_module._project_operation_identity

    def widened_projector(
        operation: LegalOperation,
        *,
        proved_derivation: ProvedOperationOccurrenceDerivation | None,
        derivation_residuals: tuple[OperationIdentityResidual, ...],
    ) -> OperationIdentityProjection:
        projected = real_projector(
            operation,
            proved_derivation=proved_derivation,
            derivation_residuals=derivation_residuals,
        )
        occurrence_body = projected.occurrence_body
        if occurrence_body is None:
            raise AssertionError("attack requires a complete occurrence")
        forged_id = "sha256:" + (("31" if operation.op_id.endswith("first") else "32") * 32)
        return dc_replace(
            projected,
            effect_id=forged_id,
            occurrence_body=dc_replace(
                occurrence_body,
                effect_id=forged_id,
            ),
            occurrence_id=forged_id,
        )

    monkeypatch.setattr(
        calculus_module,
        "_project_operation_identity",
        widened_projector,
    )
    with pytest.raises(
        ValueError,
        match="identity does not recompute from the exact operation row",
    ):
        calculus_module.project_operation_identity_population((first, second))


def test_operation_identity_carriers_refuse_nonexact_scalar_witnesses() -> None:
    from lawvm.core.operation_calculus import (
        project_operation_identity_population,
    )

    operation = LegalOperation(
        op_id="legacy:exact-identity-scalars",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 1),),
        ),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/exact-identity-scalars",
            effective="2024-01-01",
            source_anchor=SourceAnchor(
                source_artifact_id="artifact:exact-identity-scalars",
                byte_offset=1,
                byte_len=8,
                quote_hash="sha256:" + ("4a" * 32),
            ),
        ),
    )
    (row,) = project_operation_identity_population((operation,)).rows
    occurrence_body = row.identity.occurrence_body
    assert occurrence_body is not None

    class TextSubtype(str):
        pass

    with pytest.raises(TypeError, match="source_unit_id must be an exact str"):
        dc_replace(
            occurrence_body,
            source_unit_id=TextSubtype(occurrence_body.source_unit_id),
        )
    with pytest.raises(TypeError, match="source_span must contain exact ints"):
        dc_replace(
            occurrence_body,
            source_span=(True, occurrence_body.source_span[1]),
        )

    bool_ordinal_address = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, True),),
    )
    with pytest.raises(TypeError, match="ordinal must be an exact int"):
        dc_replace(
            row.identity.effect_body,
            target=bool_ordinal_address,
        )


def test_operation_rider_and_payload_projection_refuse_nonexact_scalars() -> None:
    from lawvm.core.ir import TextSplitChildSpec, TextSplitSpec
    from lawvm.core.operation_calculus import (
        OperationIdentityResidualCode,
        _text_patch_projection,
        project_operation_identity_population,
    )
    from lawvm.core.semantic_types import TextPatchKindEnum

    source = OperationSource(
        statute_id="2024/exact-rider-payload-scalars",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:exact-rider-payload-scalars",
            byte_offset=2,
            byte_len=9,
            quote_hash="sha256:" + ("5b" * 32),
        ),
    )
    integer_selector = TextSelector(match_text="old", occurrence=1)
    boolean_selector = TextSelector(match_text="old", occurrence=True)
    assert integer_selector == boolean_selector
    selector_operation = LegalOperation(
        op_id="legacy:boolean-selector",
        sequence=7,
        action=StructuralAction.TEXT_PATCH,
        target=_address(),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=boolean_selector,
            replacement="new",
        ),
        source=source,
    )
    (selector_row,) = project_operation_identity_population((selector_operation,)).rows
    assert selector_row.identity.effect_id == ""
    assert OperationIdentityResidualCode.EFFECT_RIDER_UNAVAILABLE in {
        residual.code for residual in selector_row.identity.residuals
    }
    assert "occurrence must be an exact int" in selector_row.identity.residuals[0].detail

    class ComparisonEqualLabel(str):
        def __eq__(self, other: object) -> bool:
            return other == "1"

        __hash__ = str.__hash__

    canonical_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="same text",
    )
    subtype_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label=ComparisonEqualLabel("different projection"),
        text="same text",
    )
    assert subtype_payload == canonical_payload
    payload_operation = LegalOperation(
        op_id="legacy:subtype-payload-label",
        sequence=8,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=subtype_payload,
        source=source,
    )
    (payload_row,) = project_operation_identity_population((payload_operation,)).rows
    assert payload_row.identity.effect_id == ""
    assert OperationIdentityResidualCode.EFFECT_PAYLOAD_UNAVAILABLE in {
        residual.code for residual in payload_row.identity.residuals
    }
    assert "IRNode.label must be an exact str" in payload_row.identity.residuals[0].detail

    malformed_patch = TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text="old"),
        replacement="new",
    )
    object.__setattr__(malformed_patch, "kind", "replace")
    with pytest.raises(TypeError, match="exactly TextPatchKindEnum"):
        _text_patch_projection(malformed_patch)

    split_operation = LegalOperation(
        op_id="legacy:subtype-split-label",
        sequence=9,
        action=StructuralAction.RENUMBER,
        target=_address(),
        text_split=TextSplitSpec(
            prefix_selector=TextSelector(
                match_text="intro",
                occurrence=True,
            ),
            children=(
                TextSplitChildSpec(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                ),
            ),
            source_rule_id="test.exact_split_projection",
        ),
        source=source,
    )
    (split_row,) = project_operation_identity_population((split_operation,)).rows
    assert split_row.identity.effect_id == ""
    assert OperationIdentityResidualCode.EFFECT_RIDER_UNAVAILABLE in {
        residual.code for residual in split_row.identity.residuals
    }
    assert "occurrence must be an exact int" in (split_row.identity.residuals[0].detail)


def test_timeline_identity_chokepoint_refuses_input_and_plan_text_subtypes() -> None:
    from lawvm.core.timeline_identity import TimelineIdentityProjectionError
    from lawvm.core.timeline_plan import (
        TIMELINE_PLAN_OPERATION_IDENTITY_SCHEMA,
    )

    class ComparisonEqualText(str):
        def __new__(cls, value: str, registered: str):
            instance = super().__new__(cls, value)
            cast(Any, instance).registered = registered
            return instance

        def __eq__(self, other: object) -> bool:
            return other == cast(Any, self).registered

        def __hash__(self) -> int:
            return hash(cast(Any, self).registered)

    base_id = ComparisonEqualText(
        "alternate-base-id",
        "test/exact-input-projection",
    )
    assert base_id == "test/exact-input-projection"
    base = IRStatute(
        statute_id=base_id,
        title="Exact input projection",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    with pytest.raises(
        TimelineIdentityProjectionError,
        match="statute_id.*exact JSON scalar",
    ):
        compile_timelines_ex(base, [])

    with pytest.raises(TypeError, match="MigrationEvent.source_statute"):
        MigrationEvent(
            event_id="migration:exact-input-projection",
            kind="move",
            from_address=LegalAddress(path=(("section", "1"),)),
            to_address=LegalAddress(path=(("section", "2"),)),
            source_statute=ComparisonEqualText(
                "alternate-source-statute",
                "2024/registered-source",
            ),
        )

    with pytest.raises(TypeError, match="identity_status.*string"):
        TimelinePlanOperationIdentity(
            effect_id="sha256:" + ("31" * 32),
            occurrence_id="sha256:" + ("32" * 32),
            identity_status=cast(
                Any,
                ComparisonEqualText("alternate-status", "resolved"),
            ),
        )
    with pytest.raises(TypeError, match="identity_schema.*string"):
        TimelinePlanOperationIdentity(
            effect_id="sha256:" + ("31" * 32),
            occurrence_id="sha256:" + ("32" * 32),
            identity_status="resolved",
            identity_schema=ComparisonEqualText(
                "alternate-schema",
                TIMELINE_PLAN_OPERATION_IDENTITY_SCHEMA,
            ),
        )


def test_projected_typed_digest_propagates_internal_type_error() -> None:
    from lawvm.core.operation_calculus import _projected_typed_digest

    def internal_failure(_value: object) -> JsonValue:
        raise TypeError("internal projection contract violation")

    with pytest.raises(TypeError, match="internal projection contract violation"):
        _projected_typed_digest(
            "test_internal_projection",
            object(),
            field="test",
            project=internal_failure,
        )


def test_step3_identity_hash_surface_has_one_checked_owner() -> None:
    import ast
    from pathlib import Path

    core = Path(__file__).resolve().parents[1] / "src" / "lawvm" / "core"
    owner = core / "timeline_identity.py"
    independent_verifier = core / "timeline_output_verification.py"
    identity_modules = tuple(sorted(core.glob("timeline*.py")))
    bypasses: list[str] = []
    for path in identity_modules:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        substrate_imports = [
            (node.lineno, alias.name)
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "lawvm.substrate.canonical_json"
            for alias in node.names
            if alias.name == "semantic_hash"
        ]
        canonical_serializer_imports = [
            (node.lineno, alias.name)
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "lawvm.substrate.canonical_json"
            for alias in node.names
            if alias.name == "canonical_json_bytes"
        ]
        hashlib_imports = [
            (node.lineno, alias.name)
            for node in ast.walk(tree)
            if (isinstance(node, ast.Import) and any(alias.name == "hashlib" for alias in node.names))
            or (isinstance(node, ast.ImportFrom) and node.module == "hashlib")
            for alias in node.names
        ]
        direct_calls = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id == "semantic_hash")
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "semantic_hash")
            )
        ]
        if path == owner:
            assert substrate_imports == []
            assert len(canonical_serializer_imports) == 1
            assert canonical_serializer_imports[0][1] == "canonical_json_bytes"
            assert [name for _line, name in hashlib_imports] == ["sha256"]
            assert direct_calls == []
            continue
        if path == independent_verifier:
            assert substrate_imports == []
            assert canonical_serializer_imports == []
            assert [name for _line, name in hashlib_imports] == ["sha256"]
            assert direct_calls == []
            continue
        bypasses.extend(f"{path.name}:{line}: substrate semantic_hash import" for line, _name in substrate_imports)
        bypasses.extend(f"{path.name}:{line}: direct semantic_hash call" for line in direct_calls)
        bypasses.extend(f"{path.name}:{line}: direct {name} hash substrate import" for line, name in hashlib_imports)
    assert bypasses == []

    routed_modules = {
        "timeline.py",
        "timeline_occurrence.py",
        "timeline_plan.py",
        "timeline_results.py",
    }
    for module_name in routed_modules:
        source = (core / module_name).read_text(encoding="utf-8")
        assert "from lawvm.core.timeline_identity import" in source
        assert "timeline_identity_hash" in source

    closed_semantic_helpers = frozenset(
        {
            "TimelinePlanOperationIdentity",
            "TimelineVersionIndexAccount",
            "TimelineVersionIndexItem",
            "_absence_address_wire",
            "_absence_operation_population_root",
            "_activation_wire",
            "_admit_replay_bound_absences",
            "_address_wire",
            "_address_structural_identity",
            "_applicability_row",
            "_applicability_projection",
            "_build_output_subject_validator",
            "_require_operation_shaped_origin_for_frozen_projection",
            "_build_reconciliation_receipts",
            "_build_timeline_base_seed_account",
            "_build_timeline_compilation_input_account",
            "_branch_context_wire",
            "_canonical_address_projection_key",
            "_canonical_enrichment_version_projection_key",
            "_closed_address_projection_value",
            "_closed_output_subject_for_producer",
            "_compute_output_key",
            "_compute_row_identity",
            "_compute_row_root",
            "_contribution_occurrence_root",
            "_contribution_candidate_version_root",
            "_contribution_input_population_root",
            "_decode_timeline_canonical_preimage",
            "_detach_timeline_serving_map",
            "_enrichment_changed_fields",
            "_enrichment_provision_version_projection",
            "_expiry_override_projection",
            "_freeze_timeline_output_product",
            "_frozen_committed_contribution_origin_projection",
            "_frozen_version_replay_origin_projection",
            "_full_provision_version_projection",
            "_history_input_population_root",
            "_indexed_version_joins_enrichment_chain",
            "_intrinsic_version_source_occurrence_projection",
            "_intrinsic_final_version_projection",
            "_iter_timeline_base_seed_nodes",
            "_normalize_timelines",
            "_operation_output_subject_identity_root",
            "_operation_source_projection",
            "_ordered_temporal_event_population_root",
            "_ordered_temporal_event_root_from_tuple",
            "_origin_projection",
            "_output_subject_identity_root",
            "_path_wire",
            "_prepare_map_version_landing",
            "_producer_canonical_body",
            "_production_join_input_root_from_producer",
            "_production_join_replacing_output_row",
            "_production_join_root",
            "_production_join_terminal_root_from_producer",
            "_require_sorted_applicability_population",
            "_require_timeline_selected_operation_applicability_row",
            "_production_join_with_base_row",
            "_production_join_with_enrichment",
            "_production_join_with_output_row",
            "_provision_version_root",
            "_recompute_activation_wire",
            "_recompute_candidate_facts_root",
            "_recompute_contribution_occurrence_root",
            "_recompute_influence_root",
            "_recompute_scope_wire",
            "_recompute_terminal_root",
            "_check_influence_closed_grammar",
            "_check_scope_and_activation_closed_grammar",
            "_check_source_account_roots_closed_grammar",
            "_check_terminal_closed_grammar",
            "_renumber_destination_payload_matches_root",
            "_replay_origin_projection",
            "_require_account_root",
            "_require_canonical_path",
            "_require_content_hash",
            "_require_exact_timeline_identity_projection",
            "_require_iso_date",
            "_require_kind",
            "_require_non_negative_int",
            "_require_reason_codes",
            "_require_text",
            "_require_sha256_root",
            "_require_unresolved_constructor_field_presence",
            "_require_constructed_frozen_output_product",
            "_require_timeline_finish_bundle_frozen_consistency",
            "_require_timeline_frozen_output_product",
            "_require_timeline_issue_semantic_detail_kind",
            "_require_timeline_map_key_address_join",
            "_require_timeline_output_root_inventory",
            "_require_timeline_selected_operation_address",
            "_require_timeline_selected_operation_effect_body",
            "_require_timeline_selected_operation_predecessor",
            "_require_version_execution_issue_kind",
            "_require_workspace_production_join_totality",
            "_same_enrichment_version_projection",
            "_same_identity_address",
            "_same_output_key_identity",
            "_same_output_subject_identity",
            "_scope_predicate_projection",
            "_scope_wire",
            "_temporal_event_root_from_ordered_events",
            "_timeline_base_seed_identity_projection",
            "_timeline_base_seed_account_root",
            "_timeline_base_seed_rows",
            "_timeline_identity_projection_error",
            "_timeline_input_address_projection",
            "_timeline_input_base_projection",
            "_timeline_input_occurrence_ref_primitive",
            "_timeline_input_migration_projection",
            "_timeline_input_rows_root",
            "_timeline_input_source_projection",
            "_timeline_input_temporal_event_projection",
            "_timeline_intrinsic_temporal_event_projection",
            "_timeline_coordinate_receipt_primitive",
            "_timeline_declared_population_primitive",
            "_timeline_declared_producer_primitive",
            "_timeline_diagnostic_primitive",
            "_timeline_issue_semantic_detail_primitive",
            "_timeline_issue_candidate_replay_origin_commitment",
            "_timeline_issue_candidate_source_commitment",
            "_timeline_issue_candidate_state_root",
            "_timeline_enrichment_join_primitive",
            "_timeline_occurrence_mapping_root",
            "_timeline_output_account_root",
            # Additive account profiles retain the same closed root owner.
            "_timeline_output_account_zero_only_history_root",
            "_timeline_output_account_composition_root",
            "_timeline_output_account_single_wave_composition_root",
            "_timeline_output_account_zero_wave_influence_composition_root",
            "_timeline_produced_output_primitive",
            "_timeline_production_join_primitive",
            "_timeline_reconciliation_receipt_primitive",
            "_timeline_root_from_canonical_preimage",
            "_timeline_snapshot_primitive",
            "_timeline_serving_value_map_primitive",
            "_timeline_standalone_application_primitive",
            "_timeline_standalone_planning_input_population_primitive",
            "_timeline_standalone_planning_input_primitive",
            "_timeline_selected_operation_identity_primitive",
            "_timeline_transformation_primitive",
            "_timeline_value_map_root",
            "_timeline_writer_receipt_primitive",
            "_timeline_writer_subject_primitive",
            "_timeline_compilation_input_account_root",
            "_timeline_compilation_plan_identity_wire",
            "_timeline_compilation_plan_observation_root",
            "_timeline_complete_history_input_account_from_legacy",
            "_timeline_complete_history_input_account_root",
            "_timeline_contribution_policy_root",
            "_timeline_history_order_policy_root",
            "_timeline_preexecution_observation_root",
            "_timeline_versions_at",
            "_temporal_event_authority_binding",
            "_temporal_event_authority_source",
            "timeline_snapshot_ownership_key",
            "_validate_final_version_carrier",
            "_validate_output_key_against_row_fields",
            "_validate_output_subject_for_producer",
            "_validate_output_subject_for_producer_with_types",
            "_validate_standalone_event_planning_subject",
            "absence_write_bindings_from_timelines",
            "admit_replay_bound_absences",
            "assemble_timeline_version_index",
            "build_timeline_issue_candidate_state_commitment",
            "classify_timeline_snapshot_ownership",
            "closed_address_projection",
            "closed_ir_projection",
            "closed_legal_operation_projection",
            "closed_source_anchor_projection",
            "plan_standalone_temporal_event",
            "require_exact_timeline_identity_projection",
            "timeline_identity_hash",
            "timeline_identity_projection_error",
            "timeline_temporal_event_occurrence_root",
            "timeline_version_state_root",
        }
    )

    # These names match the deliberately broad mechanical naming surface, but
    # their owners are outside the step-3 identity/enrichment/validation graph.
    # Keeping the rationale per name makes a future reclassification explicit.
    non_step3_semantic_helper_exclusions = {
        "_absence_write_bindings_root": ("materialization absence-admission integrity, after timeline output"),
        "_address_wire_full": "materialization artifact address projection",
        "_address_wire_path": "materialization artifact address-path projection",
        "_build_active_child_overrides": "PIT materialization tree assembly",
        "_require_choice": ("generic transport and materialization carrier scalar validation"),
        "_materialization_residual_wire": ("materialization result residual projection after timeline output"),
        "_same_source_descendant_shadow_message": ("timeline-invariant diagnostic presentation"),
        "_same_source_descendant_shadow_violations": ("timeline-invariant diagnostics after timeline output"),
        "_standalone_event_planning_outcome_projection": (
            "step-4 transient canonical planner comparison; not a retained root"
        ),
        "_standalone_event_snapshot_population_root": (
            "step-4 transient event-plan preflight comparison; not a retained root"
        ),
        "_temporary_expiry_account_wire_full": ("materialization artifact temporary-expiry projection"),
        "_timeline_issue_wire_full": ("materialization artifact timeline-issue projection"),
        "_tombstone_wire_full": "materialization artifact tombstone projection",
        "_validate_bool_field": "timeline-lineage wire decoding",
        "_validate_coverage_date": "PIT selection query validation",
        "_validate_coverage_query": "PIT selection query validation",
        "_validate_query_date": "PIT selection query validation",
        "_validate_query_type": "PIT selection query validation",
        "_validate_selection_query": "PIT selection query validation",
        "_validate_temporary_expiry_selector": ("materialization selector validation after timeline output"),
        "contribution_index_projection": (
            "private W1-3 contribution version-index JSON after produced rows; "
            "lives past the occurrence-import waist, so it cannot be a Step-3 "
            "definition-time capture; conserved by frozen-output verification"
        ),
        "contribution_version_index_projection": (
            "private W1-3 contribution version-index account section after "
            "produced rows; same occurrence-import waist / frozen-output check"
        ),
        "contribution_zero_output_receipt_projection": (
            "private W1-4 zero-output receipt JSON after finish; same waist / "
            "frozen-output conservation"
        ),
        "contribution_zero_output_receipts_projection": (
            "private W1-4 zero-output receipts account section after finish; "
            "same waist / frozen-output conservation"
        ),
        "contribution_checked_transition_history_input_projection": (
            "private CORE-1 history-input JSON after finish; same waist / "
            "frozen-output reconstruction of history_input_account_root from "
            "committed-terminal CORE-4 facts, benign and exclusion CORE-1 "
            "preimages, staged terminal roots, and W1-4's exogenous denominator"
        ),
        "timeline_checked_history_composition_output_projection": (
            "prewrite CORE composition JSON at the existing workspace setup "
            "waist; it composes the retained history-input and receipt "
            "projections, then frozen-output verification reconstructs it and "
            "checked-history binding compares the finished product"
        ),
        "require_materialized_statute": "materialization result extraction",
    }
    independent_verifier_semantic_helpers = frozenset(
        {
            "_compute_canonical_address_identity_token",
            # Root of preimage bytes the verifier's own decoder accepted.
            "_decoded_preimage_root",
            # Exact-species structural equality owned by the verifier.
            "_same_primitive",
            "_history_input_population_root",
            "_reconstruct_benign_no_write_terminal_root",
            "_reconstruct_proved_exclusion_terminal_root",
            # Exact root-shape check owned by the independent verifier.
            "_require_binding_root",
            "_require_exact_primitive",
            "_require_scalar_string",
            "_require_sorted",
            "_operation_identity_domain_root",
            "_optional_root",
            "_root",
            "_validate_address_outcomes",
            "_validate_candidate_state",
            "_validate_contribution_intrinsic_version_invariants",
            "_validate_enrichment_chains",
            "_validate_frozen_address",
            "_validate_writer_receipt_address_copies",
            "_validate_operation_occurrence_derivation",
            "_validate_operation_occurrence_predecessor",
            "_validate_residual_finding",
            "_validate_selected_operation_identity",
            "_validate_semantic_detail",
            "_validate_source_projection",
            "_validate_standalone_planning_input_reference",
            "_validate_standalone_planning_inputs",
            "_validate_standalone_request",
            "_validate_standalone_writes",
            "_validate_temporal_event_projection",
            "_validate_unresolved_operation_effect_body",
            "_validate_writer_coordinate_receipts",
        }
    )
    independent_verifier_semantic_members = frozenset(
        {
            "TimelineFrozenOutputProductPrimitiveSource.placement_relation_projection",
            "TimelineFrozenOutputProductPrimitiveSource.serving_value_map_projection",
            "TimelineOutputRootInventoryEntryPrimitiveSource.baseline_root",
        }
    )

    closed_semantic_members = frozenset(
        {
            "TimelineBaseSeedAccount.account_root",
            "TimelineBaseSeedAccount.to_wire",
            "TimelineCompilationInputAccount.account_root",
            "TimelineCompilationInputAccount.to_wire",
            "TimelineCompilationInputResidual.to_wire",
            "TimelineCompilationPlan._identity_wire",
            "TimelineCompilationPlan.observation_root",
            "TimelineCompilationPlan.to_wire",
            "TimelineCompleteHistoryInputAccount.account_root",
            "TimelineCompleteHistoryInputAccount.from_legacy",
            "TimelineContributionPolicy.policy_root",
            "TimelineHistoryOrderPolicy.policy_root",
            "TimelineInputOccurrenceRef.to_wire",
            "TimelineMapWorkspaceFinishBundle.require_frozen_consistency",
            "TimelinePlanApplicability.to_wire",
            "TimelinePlanDependency.to_wire",
            "TimelinePlanEvent.to_wire",
            "TimelinePlanInputResidual.to_wire",
            "TimelinePlanIssue.to_wire",
            "TimelinePlanMigration.to_wire",
            "TimelinePlanOperation.to_wire",
            "TimelinePlanOperationIdentity.to_wire",
            "TimelinePlanOperationRef.to_wire",
            "TimelinePreExecutionObservation.observation_root",
            "TimelinePreExecutionObservation.to_wire",
            "TimelineAbsenceWriteBinding.from_version",
        }
    )
    non_step3_semantic_member_exclusions = {
        "MaterializationResult.to_wire_artifact": ("materialization artifact projection after timeline output"),
        "TimelineAbsenceAdmissionContext.write_bindings_root": (
            "materialization absence-admission integrity after timeline output"
        ),
        "TimelineAbsenceWriteBinding.to_wire": (
            "materialization absence-admission row projection after timeline output"
        ),
        "TimelineCompilationResult.to_wire_artifact": (
            "non-reliance result transport projection after timeline output"
        ),
        "TimelineMapWorkspace.bind_history_composition_projection": (
            "prewrite workspace setup retains exact composition JSON for "
            "finish; frozen-output verification reconstructs it and checked-"
            "history binding compares the finished product"
        ),
        "TimelineDiagnosticExplanation.to_wire": ("diagnose-phase presentation projection after timeline compilation"),
    }
    closed_projection_sweep_routes = frozenset(
        {
            "TimelineAbsenceWriteBinding.from_version",
            "_build_timeline_base_seed_account",
            "_build_timeline_compilation_input_account",
            "_timeline_input_source_projection",
            "absence_write_bindings_from_timelines",
            "admit_replay_bound_absences",
            "closed_ir_projection",
            "closed_legal_operation_projection",
            "timeline_version_state_root",
        }
    )
    module_projection_sweep_route_owners = frozenset(
        route_name for route_name in closed_projection_sweep_routes if "." not in route_name
    )
    member_projection_sweep_route_owners = closed_projection_sweep_routes - module_projection_sweep_route_owners
    semantic_member_leaf_names = frozenset(
        member_name.rsplit(".", maxsplit=1)[1]
        for member_name in closed_semantic_members
    )
    callable_semantic_member_leaf_names = frozenset(
        {
            "_canonical_body",
            "_identity_wire",
            "from_legacy",
            "from_version",
            "occurrence_root",
            "to_wire",
            "to_wire_artifact",
        }
    )

    type CallableNode = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda

    def _parameter_defaults(
        node: CallableNode,
    ) -> tuple[tuple[ast.arg, ast.expr], ...]:
        positional = (*node.args.posonlyargs, *node.args.args)
        positional_defaults = tuple(
            zip(
                (positional[-len(node.args.defaults) :] if node.args.defaults else ()),
                node.args.defaults,
                strict=True,
            )
        )
        keyword_defaults = tuple(
            (argument, default)
            for argument, default in zip(
                node.args.kwonlyargs,
                node.args.kw_defaults,
                strict=True,
            )
            if default is not None
        )
        return positional_defaults + keyword_defaults

    def _declared_helper_reference(node: ast.AST) -> str | None:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in closed_semantic_helpers:
            return node.id
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and node.attr in closed_semantic_helpers:
            return node.attr
        return None

    def _declared_member_reference(
        node: ast.AST,
        *,
        parents: dict[ast.AST, ast.AST] | None = None,
    ) -> str | None:
        if not isinstance(node, ast.Attribute) or not isinstance(node.ctx, ast.Load):
            return None
        if node.attr in {"fget", "__func__"}:
            return _declared_member_reference(node.value, parents=parents)
        if isinstance(node.value, ast.Name):
            member_name = f"{node.value.id}.{node.attr}"
            if member_name in closed_semantic_members:
                return member_name
        if node.attr in (semantic_member_leaf_names - callable_semantic_member_leaf_names):
            return f"*.{node.attr}"
        if (
            parents is not None
            and node.attr in callable_semantic_member_leaf_names
            and isinstance(parent := parents.get(node), ast.Call)
            and parent.func is node
        ):
            return f"*.{node.attr}"
        return None

    def _nearest_class(
        node: ast.AST,
        parents: dict[ast.AST, ast.AST],
    ) -> ast.ClassDef | None:
        current = node
        while current in parents:
            current = parents[current]
            if isinstance(current, ast.ClassDef):
                return current
        return None

    def _declared_semantic_reference(
        node: ast.AST,
        *,
        parents: dict[ast.AST, ast.AST] | None = None,
    ) -> str | None:
        helper_name = _declared_helper_reference(node)
        if helper_name is not None:
            return helper_name
        member_name = _declared_member_reference(node, parents=parents)
        if member_name is not None:
            return member_name
        if (
            parents is not None
            and isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and isinstance(node.value, ast.Name)
            and node.value.id in {"self", "cls"}
            and (class_owner := _nearest_class(node, parents)) is not None
        ):
            member_name = f"{class_owner.name}.{node.attr}"
            if member_name in closed_semantic_members:
                return member_name
        return None

    def _definition_time_captured_parameters(
        node: CallableNode,
    ) -> frozenset[str]:
        return frozenset(
            argument.arg
            for argument, default in _parameter_defaults(node)
            if _declared_semantic_reference(default) is not None
        )

    def _semantic_surface_name(name: str) -> bool:
        return (
            name.endswith(("_root", "_projection", "_projection_key"))
            or "_wire" in name
            or name == "from_legacy"
            or name == "from_version"
            or name.endswith("_from_legacy")
            or name.startswith(
                (
                    "_build_",
                    "_compute_",
                    "_same_",
                    "_validate_",
                    "_require_",
                    "require_",
                )
            )
            or name
            in {
                "timeline_identity_hash",
                "timeline_identity_projection_error",
            }
        )

    def _module_level_semantic_surface(tree: ast.Module) -> frozenset[str]:
        names: set[str] = set()
        for node in tree.body:
            candidates: tuple[str, ...] = ()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                candidates = (node.name,)
            elif isinstance(node, ast.Assign):
                candidates = tuple(target.id for target in node.targets if isinstance(target, ast.Name))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                candidates = (node.target.id,)
            names.update(name for name in candidates if _semantic_surface_name(name))
        return frozenset(names)

    def _class_member_semantic_surface(tree: ast.Module) -> frozenset[str]:
        return frozenset(
            f"{class_node.name}.{member.name}"
            for class_node in tree.body
            if isinstance(class_node, ast.ClassDef)
            for member in class_node.body
            if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and _semantic_surface_name(member.name)
        )

    def _unclassified_semantic_surface(tree: ast.Module) -> tuple[str, ...]:
        classified = (
            closed_semantic_helpers
            | non_step3_semantic_helper_exclusions.keys()
            | independent_verifier_semantic_helpers
        )
        return tuple(sorted(_module_level_semantic_surface(tree) - classified))

    def _unclassified_semantic_members(tree: ast.Module) -> tuple[str, ...]:
        classified = (
            closed_semantic_members
            | non_step3_semantic_member_exclusions.keys()
            | independent_verifier_semantic_members
        )
        return tuple(sorted(_class_member_semantic_surface(tree) - classified))

    def _nearest_callable(
        node: ast.AST,
        parents: dict[ast.AST, ast.AST],
    ) -> CallableNode | None:
        current = node
        while current in parents:
            current = parents[current]
            if isinstance(
                current,
                (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda),
            ):
                return current
        return None

    def _is_callable_body_reference(
        node: ast.AST,
        owner: CallableNode,
        parents: dict[ast.AST, ast.AST],
    ) -> bool:
        current = node
        while parents[current] is not owner:
            current = parents[current]
        if isinstance(owner, ast.Lambda):
            return current is owner.body
        return current in owner.body

    def _is_annotation_reference(
        node: ast.AST,
        parents: dict[ast.AST, ast.AST],
    ) -> bool:
        current = node
        while current in parents:
            parent = parents[current]
            if isinstance(parent, ast.arg) and current is parent.annotation:
                return True
            if isinstance(parent, ast.AnnAssign) and current is parent.annotation:
                return True
            if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)) and current is parent.returns:
                return True
            current = parent
        return False

    def _module_alias_diagnostics(
        tree: ast.Module,
        *,
        source_name: str,
    ) -> list[str]:
        diagnostics: list[str] = []
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name not in closed_semantic_helpers:
                        continue
                    bound_name = alias.asname or alias.name
                    if bound_name != alias.name and (
                        alias.name not in module_projection_sweep_route_owners
                        or bound_name not in closed_semantic_helpers
                    ):
                        diagnostics.append(
                            f"{source_name}:{node.lineno}: renamed import of {alias.name} as {bound_name}"
                        )
                continue
            value: ast.expr | None = None
            if isinstance(node, ast.Assign):
                value = node.value
            elif isinstance(node, ast.AnnAssign):
                value = node.value
            if value is None:
                continue
            parents = {child: parent for parent in ast.walk(value) for child in ast.iter_child_nodes(parent)}
            for reference in ast.walk(value):
                helper_name = _declared_semantic_reference(reference)
                if helper_name is None:
                    continue
                parent = parents.get(reference)
                if isinstance(parent, ast.Call) and reference is parent.func:
                    continue
                diagnostics.append(
                    f"{source_name}:{getattr(reference, 'lineno', 0)}: module alias value contains {helper_name}"
                )
        return diagnostics

    def _projection_sweep_route_import_bindings(
        tree: ast.Module,
    ) -> frozenset[str]:
        return frozenset(
            imported.asname or imported.name
            for node in tree.body
            if isinstance(node, ast.ImportFrom)
            for imported in node.names
            if imported.name in module_projection_sweep_route_owners
        )

    def _indirect_default_diagnostics(
        tree: ast.Module,
        *,
        source_name: str,
    ) -> list[str]:
        diagnostics: list[str] = []
        for callable_node in ast.walk(tree):
            if not isinstance(
                callable_node,
                (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda),
            ):
                continue
            for argument, default in _parameter_defaults(callable_node):
                helper_names = sorted(
                    {
                        helper_name
                        for candidate in ast.walk(default)
                        if (helper_name := _declared_semantic_reference(candidate)) is not None
                    }
                )
                if not helper_names:
                    continue
                if _declared_semantic_reference(default) is not None:
                    continue
                diagnostics.append(
                    f"{source_name}:{getattr(default, 'lineno', 0)}: "
                    f"indirect default for {argument.arg} contains "
                    f"{','.join(helper_names)}"
                )
        return diagnostics

    def _dynamic_lookup_diagnostics(
        tree: ast.Module,
        *,
        source_name: str,
    ) -> list[str]:
        semantic_lookup_names = closed_semantic_helpers | {
            member_name.rsplit(".", maxsplit=1)[1] for member_name in closed_semantic_members
        }
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        diagnostics: list[str] = []
        for node in ast.walk(tree):
            helper_name: str | None = None
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, (ast.Name, ast.Attribute))
                and (
                    (isinstance(node.func, ast.Name) and node.func.id == "getattr")
                    or (isinstance(node.func, ast.Attribute) and node.func.attr == "getattr")
                )
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and type(node.args[1].value) is str
                and node.args[1].value in semantic_lookup_names
            ):
                helper_name = node.args[1].value
            elif (
                isinstance(node, ast.Subscript)
                and isinstance(node.slice, ast.Constant)
                and type(node.slice.value) is str
                and node.slice.value in semantic_lookup_names
                and (
                    (
                        isinstance(node.value, ast.Call)
                        and isinstance(node.value.func, ast.Name)
                        and node.value.func.id in {"globals", "locals", "vars"}
                    )
                    or (isinstance(node.value, ast.Attribute) and node.value.attr == "__dict__")
                )
            ):
                helper_name = node.slice.value
            if helper_name is None:
                continue
            callable_owner = _nearest_callable(node, parents)
            if callable_owner is None or not _is_callable_body_reference(
                node,
                callable_owner,
                parents,
            ):
                continue
            diagnostics.append(f"{source_name}:{getattr(node, 'lineno', 0)}: dynamic call-time lookup of {helper_name}")
        return diagnostics

    def _callable_owner_name(
        owner: CallableNode,
        parents: dict[ast.AST, ast.AST],
    ) -> str:
        class_owner = _nearest_class(owner, parents)
        if class_owner is not None and isinstance(
            owner,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            return f"{class_owner.name}.{owner.name}"
        if isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return owner.name
        return "<lambda>"

    def _excluded_semantic_reference(
        node: ast.AST,
        aliases: dict[str, str] | None = None,
    ) -> str | None:
        if aliases is not None and isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in aliases:
            return aliases[node.id]
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id in non_step3_semantic_helper_exclusions
        ):
            return node.id
        if not isinstance(node, ast.Attribute) or not isinstance(node.ctx, ast.Load):
            return None
        if node.attr in non_step3_semantic_helper_exclusions:
            return node.attr
        if isinstance(node.value, ast.Name):
            qualified_name = f"{node.value.id}.{node.attr}"
            if qualified_name in non_step3_semantic_member_exclusions:
                return qualified_name
        matching_exclusions = tuple(
            member_name
            for member_name in non_step3_semantic_member_exclusions
            if member_name.rsplit(".", maxsplit=1)[1] == node.attr
        )
        if len(matching_exclusions) == 1:
            return matching_exclusions[0]
        return None

    def _module_excluded_aliases(tree: ast.Module) -> dict[str, str]:
        aliases: dict[str, str] = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                for imported in node.names:
                    if imported.name in non_step3_semantic_helper_exclusions:
                        aliases[imported.asname or imported.name] = imported.name
                continue
            value: ast.expr | None = None
            targets: tuple[ast.expr, ...] = ()
            if isinstance(node, ast.Assign):
                value = node.value
                targets = tuple(node.targets)
            elif isinstance(node, ast.AnnAssign):
                value = node.value
                targets = (node.target,)
            if value is None:
                continue
            excluded_name = _excluded_semantic_reference(value, aliases)
            if excluded_name is None:
                continue
            for target in targets:
                if isinstance(target, ast.Name):
                    aliases[target.id] = excluded_name
        return aliases

    def _callable_excluded_aliases(
        callable_node: CallableNode,
        parents: dict[ast.AST, ast.AST],
        module_aliases: dict[str, str],
    ) -> dict[str, str]:
        aliases = dict(module_aliases)
        local_assignments: list[tuple[str, ast.expr]] = []
        local_imports: list[tuple[str, str]] = []
        for node in ast.walk(callable_node):
            if _nearest_callable(node, parents) is not callable_node:
                continue
            if isinstance(node, ast.ImportFrom):
                for imported in node.names:
                    if imported.name in non_step3_semantic_helper_exclusions:
                        local_imports.append((imported.asname or imported.name, imported.name))
                continue
            value: ast.expr | None = None
            targets: tuple[ast.expr, ...] = ()
            if isinstance(node, ast.Assign):
                value = node.value
                targets = tuple(node.targets)
            elif isinstance(node, ast.AnnAssign):
                value = node.value
                targets = (node.target,)
            if value is None:
                continue
            local_assignments.extend((target.id, value) for target in targets if isinstance(target, ast.Name))
        parameter_names = {
            argument.arg
            for argument in (
                *callable_node.args.posonlyargs,
                *callable_node.args.args,
                *callable_node.args.kwonlyargs,
            )
        }
        if callable_node.args.vararg is not None:
            parameter_names.add(callable_node.args.vararg.arg)
        if callable_node.args.kwarg is not None:
            parameter_names.add(callable_node.args.kwarg.arg)
        for shadowed_name in parameter_names | {name for name, _value in local_assignments}:
            aliases.pop(shadowed_name, None)
        aliases.update(local_imports)
        unresolved = list(local_assignments)
        while unresolved:
            next_unresolved: list[tuple[str, ast.expr]] = []
            changed = False
            for alias_name, value in unresolved:
                excluded_name = _excluded_semantic_reference(value, aliases)
                if excluded_name is None:
                    next_unresolved.append((alias_name, value))
                    continue
                aliases[alias_name] = excluded_name
                changed = True
            if not changed:
                break
            unresolved = next_unresolved
        return aliases

    def _direct_excluded_dependency_diagnostics(
        tree: ast.Module,
        *,
        source_name: str,
    ) -> list[str]:
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        checked_owners = closed_semantic_helpers | closed_semantic_members | closed_projection_sweep_routes
        module_aliases = _module_excluded_aliases(tree)
        diagnostics: list[str] = []
        for callable_node in ast.walk(tree):
            if not isinstance(
                callable_node,
                (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda),
            ):
                continue
            owner_name = _callable_owner_name(callable_node, parents)
            if owner_name not in checked_owners:
                continue
            callable_aliases = _callable_excluded_aliases(
                callable_node,
                parents,
                module_aliases,
            )
            for argument, default in _parameter_defaults(callable_node):
                excluded_names = sorted(
                    {
                        excluded_name
                        for candidate in ast.walk(default)
                        if (
                            excluded_name := _excluded_semantic_reference(
                                candidate,
                                module_aliases,
                            )
                        )
                        is not None
                    }
                )
                diagnostics.extend(
                    f"{source_name}:{getattr(default, 'lineno', 0)}: "
                    f"{owner_name} captures excluded dependency {excluded_name} "
                    f"as {argument.arg}"
                    for excluded_name in excluded_names
                )
            for call in ast.walk(callable_node):
                if not isinstance(call, ast.Call):
                    continue
                if _nearest_callable(call, parents) is not callable_node:
                    continue
                if not _is_callable_body_reference(call, callable_node, parents):
                    continue
                excluded_name = _excluded_semantic_reference(
                    call.func,
                    callable_aliases,
                )
                if excluded_name is not None:
                    diagnostics.append(
                        f"{source_name}:{call.lineno}: {owner_name} directly calls excluded dependency {excluded_name}"
                    )
        return diagnostics

    def _callable_owner_surface(tree: ast.Module) -> frozenset[str]:
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        return frozenset(
            _callable_owner_name(node, parents)
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        )

    def _semantic_constant_name(name: str) -> bool:
        constant_name = name.lstrip("_")
        return len(constant_name) > 1 and constant_name.isupper()

    def _module_level_semantic_constant_surface(
        tree: ast.Module,
    ) -> frozenset[str]:
        names: set[str] = set()
        for node in tree.body:
            candidates: tuple[str, ...] = ()
            if isinstance(node, ast.ImportFrom):
                candidates = tuple(alias.asname or alias.name for alias in node.names)
            elif isinstance(node, ast.Import):
                candidates = tuple(alias.asname or alias.name for alias in node.names)
            elif isinstance(node, ast.Assign):
                candidates = tuple(target.id for target in node.targets if isinstance(target, ast.Name))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                candidates = (node.target.id,)
            names.update(name for name in candidates if _semantic_constant_name(name))
        return frozenset(names)

    def _constant_capture_diagnostics(
        tree: ast.Module,
        *,
        source_name: str,
    ) -> list[str]:
        constant_surface = _module_level_semantic_constant_surface(tree)
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        diagnostics: list[str] = []
        for callable_node in ast.walk(tree):
            if not isinstance(
                callable_node,
                (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda),
            ):
                continue
            owner_name = _callable_owner_name(callable_node, parents)
            if owner_name not in closed_semantic_helpers | closed_semantic_members:
                continue
            parameters = {
                argument.arg
                for argument in (
                    *callable_node.args.posonlyargs,
                    *callable_node.args.args,
                    *callable_node.args.kwonlyargs,
                )
            }
            body_nodes: tuple[ast.AST, ...] = (
                (callable_node.body,) if isinstance(callable_node, ast.Lambda) else tuple(callable_node.body)
            )
            for body_node in body_nodes:
                for reference in ast.walk(body_node):
                    if (
                        isinstance(reference, ast.Name)
                        and isinstance(reference.ctx, ast.Load)
                        and reference.id in constant_surface
                        and reference.id not in parameters
                    ):
                        diagnostics.append(
                            f"{source_name}:{reference.lineno}: call-time module "
                            f"constant {reference.id} in {owner_name}"
                        )
        return diagnostics

    def _closure_diagnostics(
        tree: ast.Module,
        *,
        source_name: str,
    ) -> list[str]:
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        diagnostics: list[str] = []
        for node in ast.walk(tree):
            helper_name = _declared_semantic_reference(node, parents=parents)
            if helper_name is not None:
                if _is_annotation_reference(node, parents):
                    continue
                callable_owner = _nearest_callable(node, parents)
                if callable_owner is None:
                    continue
                owner_name = _callable_owner_name(callable_owner, parents)
                if helper_name.startswith("*.") and (
                    owner_name in non_step3_semantic_helper_exclusions
                    or owner_name in non_step3_semantic_member_exclusions
                ):
                    continue
                if _is_callable_body_reference(node, callable_owner, parents):
                    if not (
                        isinstance(node, ast.Name)
                        and helper_name in _definition_time_captured_parameters(callable_owner)
                    ):
                        diagnostics.append(f"{source_name}:{getattr(node, 'lineno', 0)}: call-time {helper_name}")
                    continue
                if _nearest_callable(callable_owner, parents) is not None:
                    diagnostics.append(f"{source_name}:{getattr(node, 'lineno', 0)}: nested-time {helper_name}")
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            callable_owner = _nearest_callable(node, parents)
            if callable_owner is None or not _is_callable_body_reference(
                node,
                callable_owner,
                parents,
            ):
                continue
            for alias in node.names:
                imported_names = {name for name in (alias.name, alias.asname) if name is not None}
                closed_imports = imported_names & closed_semantic_helpers
                diagnostics.extend(
                    f"{source_name}:{node.lineno}: call-time import {name}" for name in sorted(closed_imports)
                )
        return diagnostics

    semantic_surface: set[str] = set()
    semantic_member_surface: set[str] = set()
    completeness_bypasses: list[str] = []
    member_completeness_bypasses: list[str] = []
    alias_bypasses: list[str] = []
    indirect_default_bypasses: list[str] = []
    dynamic_lookup_bypasses: list[str] = []
    closure_bypasses: list[str] = []
    constant_capture_bypasses: list[str] = []
    direct_excluded_dependency_bypasses: list[str] = []
    swept_route_owner_surface: set[str] = set()
    swept_route_import_binding_surface: set[str] = set()
    for path in identity_modules:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        swept_route_owner_surface.update(_callable_owner_surface(tree))
        swept_route_import_binding_surface.update(_projection_sweep_route_import_bindings(tree))
        semantic_surface.update(_module_level_semantic_surface(tree))
        semantic_member_surface.update(_class_member_semantic_surface(tree))
        completeness_bypasses.extend(
            f"{path.name}: unclassified semantic helper {name}" for name in _unclassified_semantic_surface(tree)
        )
        member_completeness_bypasses.extend(
            f"{path.name}: unclassified semantic member {name}" for name in _unclassified_semantic_members(tree)
        )
        if path == independent_verifier:
            continue
        alias_bypasses.extend(_module_alias_diagnostics(tree, source_name=path.name))
        indirect_default_bypasses.extend(_indirect_default_diagnostics(tree, source_name=path.name))
        dynamic_lookup_bypasses.extend(_dynamic_lookup_diagnostics(tree, source_name=path.name))
        closure_bypasses.extend(_closure_diagnostics(tree, source_name=path.name))
        constant_capture_bypasses.extend(_constant_capture_diagnostics(tree, source_name=path.name))
        direct_excluded_dependency_bypasses.extend(
            _direct_excluded_dependency_diagnostics(
                tree,
                source_name=path.name,
            )
        )
    projection_waist_path = core / "promotion_chain_carriers" / "execution_subject.py"
    projection_waist_tree = ast.parse(
        projection_waist_path.read_text(encoding="utf-8"),
        filename=str(projection_waist_path),
    )
    swept_route_owner_surface.update(_callable_owner_surface(projection_waist_tree))
    swept_route_import_binding_surface.update(_projection_sweep_route_import_bindings(projection_waist_tree))
    alias_bypasses.extend(
        _module_alias_diagnostics(
            projection_waist_tree,
            source_name=projection_waist_path.name,
        )
    )
    indirect_default_bypasses.extend(
        _indirect_default_diagnostics(
            projection_waist_tree,
            source_name=projection_waist_path.name,
        )
    )
    dynamic_lookup_bypasses.extend(
        _dynamic_lookup_diagnostics(
            projection_waist_tree,
            source_name=projection_waist_path.name,
        )
    )
    closure_bypasses.extend(
        _closure_diagnostics(
            projection_waist_tree,
            source_name=projection_waist_path.name,
        )
    )
    constant_capture_bypasses.extend(
        _constant_capture_diagnostics(
            projection_waist_tree,
            source_name=projection_waist_path.name,
        )
    )
    direct_excluded_dependency_bypasses.extend(
        _direct_excluded_dependency_diagnostics(
            projection_waist_tree,
            source_name=projection_waist_path.name,
        )
    )
    stale_exclusions = sorted(non_step3_semantic_helper_exclusions.keys() - semantic_surface)
    stale_independent_verifier_helpers = sorted(independent_verifier_semantic_helpers - semantic_surface)
    stale_member_exclusions = sorted(non_step3_semantic_member_exclusions.keys() - semantic_member_surface)
    stale_independent_verifier_members = sorted(independent_verifier_semantic_members - semantic_member_surface)
    missing_swept_routes = sorted(closed_projection_sweep_routes - swept_route_owner_surface)
    missing_closed_route_helpers = sorted(
        (module_projection_sweep_route_owners | swept_route_import_binding_surface) - closed_semantic_helpers
    )
    missing_closed_route_members = sorted(member_projection_sweep_route_owners - closed_semantic_members)
    assert completeness_bypasses == []
    assert member_completeness_bypasses == []
    assert stale_exclusions == []
    assert stale_independent_verifier_helpers == []
    assert stale_member_exclusions == []
    assert stale_independent_verifier_members == []
    assert missing_swept_routes == []
    assert missing_closed_route_helpers == []
    assert missing_closed_route_members == []
    assert alias_bypasses == []
    assert indirect_default_bypasses == []
    assert dynamic_lookup_bypasses == []
    assert closure_bypasses == []
    assert constant_capture_bypasses == []
    assert direct_excluded_dependency_bypasses == []

    completeness_probe = ast.parse("def _unclassified_step3_root():\n    return 'unclassified'\n")
    assert _unclassified_semantic_surface(completeness_probe) == ("_unclassified_step3_root",)

    member_completeness_probe = ast.parse(
        "class UnclassifiedCarrier:\n    @property\n    def projection_root(self):\n        return 'unclassified'\n"
    )
    assert _unclassified_semantic_members(member_completeness_probe) == ("UnclassifiedCarrier.projection_root",)

    member_resolver_probe = ast.parse("def resolve(candidate):\n    return candidate.occurrence_root()\n")
    member_resolver_diagnostics = _closure_diagnostics(
        member_resolver_probe,
        source_name="member_resolver_probe.py",
    )
    assert len(member_resolver_diagnostics) == 1
    assert "call-time *.occurrence_root" in member_resolver_diagnostics[0]

    wire_completeness_probe = ast.parse(
        "def _unclassified_step3_wire(value):\n"
        "    return {'value': value}\n\n"
        "class UnclassifiedWireCarrier:\n"
        "    def to_wire(self):\n"
        "        return {}\n"
    )
    assert _unclassified_semantic_surface(wire_completeness_probe) == ("_unclassified_step3_wire",)
    assert _unclassified_semantic_members(wire_completeness_probe) == ("UnclassifiedWireCarrier.to_wire",)

    alias_probe = ast.parse("_helper_alias = _timeline_value_map_root\n")
    alias_probe_diagnostics = _module_alias_diagnostics(
        alias_probe,
        source_name="alias_probe.py",
    )
    assert len(alias_probe_diagnostics) == 1
    assert "module alias value contains _timeline_value_map_root" in alias_probe_diagnostics[0]

    container_default_probe = ast.parse(
        "def resolve(_helpers={'root': _timeline_value_map_root}):\n"
        "    return _helpers['root']()\n\n"
        "def resolve_many(_helpers=[_timeline_value_map_root for _ in (0,)]):\n"
        "    return _helpers[0]()\n"
    )
    container_default_diagnostics = _indirect_default_diagnostics(
        container_default_probe,
        source_name="container_default_probe.py",
    )
    assert len(container_default_diagnostics) == 2
    assert all(
        "indirect default for _helpers contains _timeline_value_map_root" in diagnostic
        for diagnostic in container_default_diagnostics
    )

    renamed_import_probe = ast.parse("from example import _timeline_value_map_root as helper_alias\n")
    renamed_import_diagnostics = _module_alias_diagnostics(
        renamed_import_probe,
        source_name="renamed_import_probe.py",
    )
    assert len(renamed_import_diagnostics) == 1
    assert "renamed import of _timeline_value_map_root" in renamed_import_diagnostics[0]
    closed_route_alias_probe = ast.parse(
        "from example import admit_replay_bound_absences as "
        "_admit_replay_bound_absences\n"
        "def serve():\n"
        "    return _admit_replay_bound_absences()\n"
    )
    assert _projection_sweep_route_import_bindings(closed_route_alias_probe) == frozenset(
        {"_admit_replay_bound_absences"}
    )
    assert (
        _module_alias_diagnostics(
            closed_route_alias_probe,
            source_name="closed_route_alias_probe.py",
        )
        == []
    )
    closed_route_alias_diagnostics = _closure_diagnostics(
        closed_route_alias_probe,
        source_name="closed_route_alias_probe.py",
    )
    assert len(closed_route_alias_diagnostics) == 1
    assert "call-time _admit_replay_bound_absences" in (closed_route_alias_diagnostics[0])
    same_name_reexport_probe = ast.parse("from example import _timeline_value_map_root as _timeline_value_map_root\n")
    assert (
        _module_alias_diagnostics(
            same_name_reexport_probe,
            source_name="same_name_reexport_probe.py",
        )
        == []
    )

    dynamic_lookup_probe = ast.parse("def resolve():\n    return globals()['_timeline_value_map_root']()\n")
    dynamic_lookup_diagnostics = _dynamic_lookup_diagnostics(
        dynamic_lookup_probe,
        source_name="dynamic_lookup_probe.py",
    )
    assert len(dynamic_lookup_diagnostics) == 1
    assert "dynamic call-time lookup of _timeline_value_map_root" in (dynamic_lookup_diagnostics[0])

    constant_capture_probe = ast.parse(
        "_PROBE_ROOT_SCHEMA = 'probe.v1'\ndef _timeline_value_map_root():\n    return {'schema': _PROBE_ROOT_SCHEMA}\n"
    )
    constant_capture_diagnostics = _constant_capture_diagnostics(
        constant_capture_probe,
        source_name="constant_capture_probe.py",
    )
    assert len(constant_capture_diagnostics) == 1
    assert "call-time module constant _PROBE_ROOT_SCHEMA" in (constant_capture_diagnostics[0])

    captured_constant_probe = ast.parse(
        "_PROBE_ROOT_SCHEMA = 'probe.v1'\n"
        "def _timeline_value_map_root(_schema=_PROBE_ROOT_SCHEMA):\n"
        "    return {'schema': _schema}\n"
    )
    assert (
        _constant_capture_diagnostics(
            captured_constant_probe,
            source_name="captured_constant_probe.py",
        )
        == []
    )

    direct_exclusion_probe = ast.parse(
        "def admit_replay_bound_absences(value):\n    return _validate_selection_query(value)\n"
    )
    direct_exclusion_diagnostics = _direct_excluded_dependency_diagnostics(
        direct_exclusion_probe,
        source_name="direct_exclusion_probe.py",
    )
    assert len(direct_exclusion_diagnostics) == 1
    assert "directly calls excluded dependency _validate_selection_query" in (direct_exclusion_diagnostics[0])

    aliased_exclusion_probe = ast.parse(
        "_selection_validator = _validate_selection_query\n"
        "def admit_replay_bound_absences(value):\n"
        "    return _selection_validator(value)\n"
    )
    aliased_exclusion_diagnostics = _direct_excluded_dependency_diagnostics(
        aliased_exclusion_probe,
        source_name="aliased_exclusion_probe.py",
    )
    assert len(aliased_exclusion_diagnostics) == 1
    assert "directly calls excluded dependency _validate_selection_query" in (aliased_exclusion_diagnostics[0])

    renamed_exclusion_probe = ast.parse(
        "from example import _validate_selection_query as selection_validator\n"
        "def admit_replay_bound_absences(value):\n"
        "    return selection_validator(value)\n"
    )
    renamed_exclusion_diagnostics = _direct_excluded_dependency_diagnostics(
        renamed_exclusion_probe,
        source_name="renamed_exclusion_probe.py",
    )
    assert len(renamed_exclusion_diagnostics) == 1
    assert "directly calls excluded dependency _validate_selection_query" in (renamed_exclusion_diagnostics[0])

    captured_exclusion_probe = ast.parse(
        "def admit_replay_bound_absences(\n"
        "    value, _validate=_validate_selection_query\n"
        "):\n"
        "    return _validate(value)\n"
    )
    captured_exclusion_diagnostics = _direct_excluded_dependency_diagnostics(
        captured_exclusion_probe,
        source_name="captured_exclusion_probe.py",
    )
    assert len(captured_exclusion_diagnostics) == 1
    assert "captures excluded dependency _validate_selection_query" in (captured_exclusion_diagnostics[0])

    assert "account_root" in semantic_member_leaf_names
    assert "require_frozen_consistency" in semantic_member_leaf_names
    assert "bind_history_composition_projection" not in semantic_member_leaf_names
    setup_member_outside_closed_owner = ast.parse(
        "def compile_timelines(workspace, value):\n"
        "    return workspace.bind_history_composition_projection(value)\n"
    )
    assert (
        _direct_excluded_dependency_diagnostics(
            setup_member_outside_closed_owner,
            source_name="setup_member_outside_closed_owner.py",
        )
        == []
    )
    setup_member_inside_closed_owner = ast.parse(
        "def _timeline_output_account_root(value, workspace):\n"
        "    return workspace.bind_history_composition_projection(value)\n"
    )
    setup_member_diagnostics = _direct_excluded_dependency_diagnostics(
        setup_member_inside_closed_owner,
        source_name="setup_member_inside_closed_owner.py",
    )
    assert len(setup_member_diagnostics) == 1
    assert (
        "directly calls excluded dependency "
        "TimelineMapWorkspace.bind_history_composition_projection"
    ) in setup_member_diagnostics[0]
    setup_member_alias_inside_closed_owner = ast.parse(
        "def _timeline_output_account_root(value, workspace):\n"
        "    setup = workspace.bind_history_composition_projection\n"
        "    return setup(value)\n"
    )
    setup_member_alias_diagnostics = _direct_excluded_dependency_diagnostics(
        setup_member_alias_inside_closed_owner,
        source_name="setup_member_alias_inside_closed_owner.py",
    )
    assert len(setup_member_alias_diagnostics) == 1
    assert (
        "directly calls excluded dependency "
        "TimelineMapWorkspace.bind_history_composition_projection"
    ) in setup_member_alias_diagnostics[0]

    reclassified_dependency_control = ast.parse(
        "def admit_replay_bound_absences(\n"
        "    value, _version_root=timeline_version_state_root\n"
        "):\n"
        "    return _version_root(value)\n"
    )
    assert (
        _direct_excluded_dependency_diagnostics(
            reclassified_dependency_control,
            source_name="reclassified_dependency_control.py",
        )
        == []
    )


def _ordinary_plan_projection_subject() -> tuple[IRStatute, LegalOperation]:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/ordinary-plan-projection",
        title="Ordinary plan projection",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="ordinary-plan-projection-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/ordinary-plan-projection",
            effective="2024-01-01",
        ),
    )
    return base, operation


def _version_state_projection_subjects() -> tuple[ProvisionVersion, ProvisionVersion]:
    from lawvm.core.provenance import ExpiryOverride

    address = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
        root="body",
    )
    anchor = SourceAnchor(
        source_artifact_id="sha256:" + ("a" * 64),
        byte_offset=12,
        byte_len=8,
        quote_hash="sha256:" + ("b" * 64),
    )
    source = OperationSource(
        statute_id="2024/1",
        title="Title",
        enacted="2024-01-01",
        effective="2024-02-01",
        expires="2025-01-01",
        expires_original="2024-12-01",
        expiry_chain=(
            ExpiryOverride(
                source_statute_id="2024/2",
                source_title="Extension",
                enacted="2024-03-01",
                effective="2024-04-01",
                new_expires="2026-01-01",
                section_labels=frozenset({"2", "1"}),
            ),
        ),
        raw_text="raw",
        source_anchor=anchor,
        corrected_by="corr",
        commencement_source="2024/3",
        commencement_title="Commencement",
        branch_id="branch",
        scenario_id="scenario",
        expected_apply_count=2,
    )
    origin = ProvisionWriteOrigin(
        op_id="op",
        action=StructuralAction.REPEAL,
        original_target=address,
        landed_target=address,
        resolved_effective="2024-02-01",
    )
    applicability = (
        ScopePredicate(
            dimension="territory",
            includes=frozenset({"SE", "FI"}),
        ),
    )
    absent = ProvisionVersion(
        effective="2024-02-01",
        enacted="2024-01-01",
        expires="2025-01-01",
        variant_kind="temporary",
        source=source,
        operation_sequence=3,
        applicability=applicability,
        content_hash="sha256:" + ("c" * 64),
        replay_origin=origin,
    )
    content = ProvisionVersion(
        effective="2024-02-01",
        enacted="2024-01-01",
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="Text",
            attrs={"z": 1},
            children=(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    text="Child",
                ),
            ),
        ),
        source=source,
        operation_sequence=3,
        applicability=applicability,
        content_hash="sha256:" + ("d" * 64),
        replay_origin=origin,
    )
    return absent, content


def test_version_state_projection_family_is_captured_and_byte_stable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_results as results_module

    absent, content = _version_state_projection_subjects()
    version_state_root = results_module.timeline_version_state_root
    expected_roots = (
        "sha256:cb169bc46a18f69bb5858b5cb7a7fb0d961c6c78e841aa501f115382bba0bcad",
        "sha256:296e29ca464783324d14277dfcd1a1874035602e51814989cda39b1d338e5ff3",
    )
    assert (
        version_state_root(absent),
        version_state_root(content),
    ) == expected_roots

    address_calls = 0
    scope_calls = 0
    expiry_calls = 0
    source_calls = 0
    origin_calls = 0
    content_calls = 0
    anchor_projector_calls = 0
    anchor_member_calls = 0
    content_member_calls = 0
    identity_hash_calls = 0

    def changed_address(_address: LegalAddress) -> Any:
        nonlocal address_calls
        address_calls += 1
        return {"replacement": "address"}

    def changed_scope(_predicate: ScopePredicate) -> Any:
        nonlocal scope_calls
        scope_calls += 1
        return {"replacement": "scope"}

    def changed_expiry(_override: object) -> Any:
        nonlocal expiry_calls
        expiry_calls += 1
        return {"replacement": "expiry"}

    def changed_source(_source: OperationSource | None) -> Any:
        nonlocal source_calls
        source_calls += 1
        return {"replacement": "source"}

    def changed_origin(_version: ProvisionVersion) -> Any:
        nonlocal origin_calls
        origin_calls += 1
        return {"replacement": "origin"}

    def changed_content(_node: IRNode | None) -> Any:
        nonlocal content_calls
        content_calls += 1
        return {"replacement": "content"}

    def changed_anchor_projector(_anchor: SourceAnchor) -> Any:
        nonlocal anchor_projector_calls
        anchor_projector_calls += 1
        return {"replacement": "anchor"}

    def changed_anchor_member(_anchor: SourceAnchor) -> Any:
        nonlocal anchor_member_calls
        anchor_member_calls += 1
        return {"replacement": "anchor-member"}

    def changed_content_member(_node: IRNode) -> Any:
        nonlocal content_member_calls
        content_member_calls += 1
        return {"replacement": "content-member"}

    def changed_identity_hash(_projection: JsonValue) -> str:
        nonlocal identity_hash_calls
        identity_hash_calls += 1
        return "sha256:" + ("f" * 64)

    monkeypatch.setattr(results_module, "_absence_address_wire", changed_address)
    monkeypatch.setattr(results_module, "_scope_predicate_projection", changed_scope)
    monkeypatch.setattr(results_module, "_expiry_override_projection", changed_expiry)
    monkeypatch.setattr(results_module, "_operation_source_projection", changed_source)
    monkeypatch.setattr(results_module, "_origin_projection", changed_origin)
    monkeypatch.setattr(results_module, "closed_ir_projection", changed_content)
    monkeypatch.setattr(
        results_module,
        "closed_source_anchor_projection",
        changed_anchor_projector,
    )
    monkeypatch.setattr(SourceAnchor, "as_jsonable", changed_anchor_member)
    monkeypatch.setattr(IRNode, "to_jsonable_dict", changed_content_member)
    monkeypatch.setattr(results_module, "timeline_identity_hash", changed_identity_hash)
    monkeypatch.setattr(
        results_module,
        "_TIMELINE_VERSION_STATE_ROOT_SCHEMA",
        "replacement.version_state.v1",
    )

    assert (
        version_state_root(absent),
        version_state_root(content),
    ) == expected_roots
    assert (
        address_calls,
        scope_calls,
        expiry_calls,
        source_calls,
        origin_calls,
        content_calls,
        anchor_projector_calls,
        anchor_member_calls,
        content_member_calls,
        identity_hash_calls,
    ) == (0,) * 10


def test_source_anchor_method_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base, _operation = _ordinary_plan_projection_subject()
    anchor = SourceAnchor(
        source_artifact_id="sha256:" + ("a" * 64),
        byte_offset=12,
        byte_len=8,
        quote_hash="sha256:" + ("b" * 64),
    )
    operation = LegalOperation(
        op_id="ordinary-source-anchor-capture-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/ordinary-source-anchor-capture",
            effective="2024-01-01",
            source_anchor=anchor,
        ),
    )
    baseline_projection = closed_legal_operation_projection(operation)
    baseline_projection_bytes = canonical_json_bytes(baseline_projection)
    source_projection = cast(
        "dict[str, JsonValue]",
        baseline_projection["source"],
    )
    assert canonical_json_bytes(source_projection["source_anchor"]) == (canonical_json_bytes(anchor.as_jsonable()))
    baseline = compile_timelines_ex(base, [operation], include_plan=True)
    assert baseline.input_account is not None
    assert baseline.complete_history_input_account is not None
    assert baseline.timeline_plan is not None
    original = SourceAnchor.as_jsonable
    replacement_calls = 0

    def changed_anchor(value: SourceAnchor) -> dict[str, Any]:
        nonlocal replacement_calls
        replacement_calls += 1
        projection = original(value)
        projection["quote_hash"] = "sha256:" + ("c" * 64)
        return projection

    monkeypatch.setattr(SourceAnchor, "as_jsonable", changed_anchor)
    projected = closed_legal_operation_projection(operation)
    compiled = compile_timelines_ex(base, [operation], include_plan=True)
    assert compiled.input_account is not None
    assert compiled.complete_history_input_account is not None
    assert compiled.timeline_plan is not None
    assert replacement_calls == 0
    assert canonical_json_bytes(projected) == baseline_projection_bytes
    assert compiled.input_account == baseline.input_account
    assert compiled.complete_history_input_account == baseline.complete_history_input_account
    assert compiled.timeline_plan == baseline.timeline_plan
    assert compiled.timelines == baseline.timelines


def test_plan_address_wire_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_plan as plan_module

    base, operation = _ordinary_plan_projection_subject()
    baseline = compile_timelines_ex(base, [operation], include_plan=True)
    assert baseline.timeline_plan is not None
    assert baseline.preexecution_observation is not None
    original = plan_module._address_wire
    replacement_calls = 0

    def changed_wire(address: LegalAddress | None) -> Any:
        nonlocal replacement_calls
        replacement_calls += 1
        return {"replacement_path": original(address)}

    monkeypatch.setattr(plan_module, "_address_wire", changed_wire)
    compiled = compile_timelines_ex(base, [operation], include_plan=True)
    assert compiled.timeline_plan is not None
    assert compiled.preexecution_observation is not None
    assert replacement_calls == 0
    assert compiled.timeline_plan == baseline.timeline_plan
    assert compiled.preexecution_observation == baseline.preexecution_observation
    assert compiled.timelines == baseline.timelines


def test_identity_carrier_text_validator_replacements_are_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_plan as plan_module
    import lawvm.core.timeline_results as results_module
    from lawvm.core.timeline_plan import TimelinePlanApplicability

    base, operation = _ordinary_plan_projection_subject()
    baseline = compile_timelines_ex(base, [operation])
    assert baseline.input_account is not None
    assert baseline.complete_history_input_account is not None
    original_results = results_module._require_text
    original_plan = plan_module._require_text
    results_replacement_calls = 0
    plan_replacement_calls = 0

    def permissive_results_text(
        value: JsonValue,
        name: str,
        *,
        allow_empty: bool = False,
    ) -> str:
        nonlocal results_replacement_calls
        results_replacement_calls += 1
        if type(value) is str:
            return value
        return original_results(value, name, allow_empty=allow_empty)

    def permissive_plan_text(
        value: JsonValue,
        name: str,
        *,
        allow_empty: bool = False,
    ) -> str:
        nonlocal plan_replacement_calls
        plan_replacement_calls += 1
        if type(value) is str:
            return value
        return original_plan(value, name, allow_empty=allow_empty)

    monkeypatch.setattr(results_module, "_require_text", permissive_results_text)
    monkeypatch.setattr(plan_module, "_require_text", permissive_plan_text)
    with pytest.raises(ValueError, match="base_statute_id.*non-empty"):
        dc_replace(baseline.input_account, base_statute_id="   ")
    with pytest.raises(ValueError, match="schema.*non-empty"):
        dc_replace(baseline.complete_history_input_account, schema="   ")
    with pytest.raises(ValueError, match="dimension.*non-empty"):
        TimelinePlanApplicability(dimension="   ", includes=())
    assert results_replacement_calls == 0
    assert plan_replacement_calls == 0


def test_timeline_identity_routes_refuse_boolean_ordinal_scope() -> None:
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.timeline import (
        _timeline_base_seed_identity_projection,
        _timeline_input_temporal_event_projection,
        _timeline_intrinsic_temporal_event_projection,
    )
    from lawvm.core.timeline_results import _ordered_temporal_event_population_root
    from lawvm.core.timeline_occurrence import (
        _temporal_event_root_from_ordered_events,
    )
    from lawvm.core.timeline_temporal_events import matches_scope_addresses

    integer_address = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
    )
    boolean_address = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, True),),
    )
    assert integer_address == boolean_address
    event = TemporalEvent(
        event_id="event:boolean-ordinal-expiry",
        kind="expire",
        scope=TemporalScope(
            target_statute="test/boolean-ordinal-expiry",
            exact_addresses=(boolean_address,),
        ),
        effective="2000-01-01",
    )

    with pytest.raises(TypeError, match="ordinal must be an exact int"):
        _timeline_base_seed_identity_projection(
            boolean_address,
            content_root="sha256:" + ("6c" * 32),
        )
    with pytest.raises(TypeError, match="ordinal must be an exact int"):
        _ordered_temporal_event_population_root((event,))
    with pytest.raises(TypeError, match="ordinal must be an exact int"):
        _temporal_event_root_from_ordered_events((event,))
    with pytest.raises(TypeError, match="ordinal must be an exact int"):
        matches_scope_addresses(event.scope, (integer_address,))

    class TextSubtype(str):
        pass

    source_subtype_event = TemporalEvent(
        event_id="event:source-subtype",
        kind="expire",
        scope=TemporalScope(target_statute="test/boolean-ordinal-expiry"),
        effective="2000-01-01",
        source=OperationSource(
            statute_id=TextSubtype("2024/source-subtype"),
        ),
    )
    for projector in (
        _timeline_input_temporal_event_projection,
        _timeline_intrinsic_temporal_event_projection,
    ):
        with pytest.raises(TypeError, match="timeline.source.statute_id"):
            projector(source_subtype_event)
    with pytest.raises(TypeError, match="timeline.source.statute_id"):
        _ordered_temporal_event_population_root((source_subtype_event,))

    first = IRNode(kind=IRNodeKind.SECTION, label="1", text="first")
    second = IRNode(kind=IRNodeKind.SECTION, label="1", text="second")
    base = IRStatute(
        statute_id="test/boolean-ordinal-expiry",
        title="Boolean ordinal expiry",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(first, second),
        ),
    )
    assert irnode_content_hash(first) != irnode_content_hash(second)
    with pytest.raises(TypeError, match="ordinal must be an exact int"):
        compile_timelines_ex(base, [], temporal_events=(event,))


def test_operation_derivation_refuses_projection_distinct_parent_target() -> None:
    from lawvm.core.operation_calculus import (
        project_operation_identity,
        project_operation_identity_population,
    )

    source = OperationSource(
        statute_id="2024/derivation-parent-target",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:derivation-parent-target",
            byte_offset=1,
            byte_len=8,
            quote_hash="sha256:" + ("7a" * 32),
        ),
    )
    integer_parent_target = LegalAddress(
        path=(("section", "1"),),
        ordinals=((0, 1),),
    )
    parent = LegalOperation(
        op_id="legacy:derivation-parent",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=integer_parent_target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="parent"),
        source=source,
    )
    parent_effect_id = project_operation_identity(parent).effect_id
    child = LegalOperation(
        op_id="legacy:derivation-child",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "2"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="child"),
        source=source,
        producer_occurrence_derivation=OperationOccurrenceDerivation(
            rule_id="test.derived_from_parent",
            parent_effect_id=parent_effect_id,
            parent_action=parent.action,
            parent_target=LegalAddress(
                path=(("section", "1"),),
                ordinals=((0, True),),
            ),
        ),
    )

    with pytest.raises(TypeError, match="ordinal must be an exact int"):
        project_operation_identity_population((parent, child))


def test_operation_identity_freeze_chain_uses_captured_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.frozen_values as frozen_values_module
    from lawvm.core.operation_calculus import (
        project_operation_identity_population,
    )

    operation = LegalOperation(
        op_id="legacy:captured-freeze-chain",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/captured-freeze-chain",
            effective="2024-01-01",
            source_anchor=SourceAnchor(
                source_artifact_id="artifact:captured-freeze-chain",
                byte_offset=2,
                byte_len=8,
                quote_hash="sha256:" + ("5a" * 32),
            ),
        ),
    )
    (baseline,) = project_operation_identity_population((operation,)).rows

    def replacement_freeze_value(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the replacement helper must not be traversed")

    monkeypatch.setattr(
        frozen_values_module,
        "_freeze_value",
        replacement_freeze_value,
    )
    (recomputed,) = project_operation_identity_population((operation,)).rows
    assert recomputed.producer_identity.producer_occurrence_root == baseline.producer_identity.producer_occurrence_root
    assert canonical_json_bytes(recomputed.identity.to_projection()) == (
        canonical_json_bytes(baseline.identity.to_projection())
    )


def test_operation_identity_captures_semantic_projection_methods(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.frozen_values as frozen_values_module
    from lawvm.core.operation_calculus import (
        EffectIdentityBody,
        OccurrenceIdentityBody,
        OperationProducerIdentityProjection,
        project_operation_identity_population,
    )
    from lawvm.core.range_migration import (
        RangeMigrationSpec,
        RangeMigrationStep,
    )

    source = OperationSource(
        statute_id="2024/captured-projection-methods",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:captured-projection-methods",
            byte_offset=3,
            byte_len=8,
            quote_hash="sha256:" + ("6a" * 32),
        ),
    )
    payload_operation = LegalOperation(
        op_id="legacy:captured-payload-method",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="new",
            attrs={"nested": {"value": "captured"}},
        ),
        source=source,
    )
    range_source = LegalAddress(
        path=(("chapter", "1"), ("section", "8")),
    )
    range_destination = LegalAddress(
        path=(("chapter", "1"), ("section", "9")),
    )
    range_operation = LegalOperation(
        op_id="legacy:captured-range-method",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=range_source,
        destination=range_destination,
        range_migration=RangeMigrationSpec(
            steps=(
                RangeMigrationStep(
                    source=range_source,
                    destination=range_destination,
                ),
            )
        ),
        source=source,
    )
    baseline = project_operation_identity_population((payload_operation, range_operation))

    def replacement_projection(*_args: Any, **_kwargs: Any) -> dict[str, JsonValue]:
        return {"replacement": True}

    monkeypatch.setattr(IRNode, "to_jsonable_dict", replacement_projection)
    monkeypatch.setattr(RangeMigrationSpec, "as_dict", replacement_projection)
    monkeypatch.setattr(EffectIdentityBody, "to_projection", replacement_projection)
    monkeypatch.setattr(
        OccurrenceIdentityBody,
        "to_projection",
        replacement_projection,
    )
    monkeypatch.setattr(
        OperationProducerIdentityProjection,
        "identity_schema",
        "replacement.identity.schema",
    )

    def replacement_jsonable_value(*_args: Any, **_kwargs: Any) -> JsonValue:
        raise AssertionError("the replacement JSON projector must not be traversed")

    monkeypatch.setattr(
        frozen_values_module,
        "_jsonable_value",
        replacement_jsonable_value,
    )

    recomputed = project_operation_identity_population((payload_operation, range_operation))
    assert tuple(canonical_json_bytes(row.identity.to_projection()) for row in recomputed.rows) == tuple(
        canonical_json_bytes(row.identity.to_projection()) for row in baseline.rows
    )
    assert tuple(row.producer_identity.producer_occurrence_root for row in recomputed.rows) == tuple(
        row.producer_identity.producer_occurrence_root for row in baseline.rows
    )


def test_unresolved_effect_preimage_commits_known_effect_body() -> None:
    from lawvm.core.operation_calculus import (
        OperationIdentityResidualCode,
        project_operation_identity_population,
    )
    from lawvm.core.semantic_types import TextPatchKindEnum

    source = OperationSource(
        statute_id="2024/unresolved-effect-body",
        effective="2024-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:unresolved-effect-body",
            byte_offset=6,
            byte_len=10,
            quote_hash="sha256:" + ("7d" * 32),
        ),
    )
    payload_failure = LegalOperation(
        op_id="malformed:payload",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="payload failure",
            attrs={"non_canonical": cast(Any, b"payload")},
        ),
        source=source,
    )
    rider_failure = LegalOperation(
        op_id="malformed:rider",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=_address(),
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="different valid payload",
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old"),
            replacement=cast(Any, b"replacement"),
        ),
        source=source,
    )

    payload_row, rider_row = project_operation_identity_population((payload_failure, rider_failure)).rows
    assert payload_row.identity.effect_id == rider_row.identity.effect_id == ""
    assert payload_row.identity.effect_body != rider_row.identity.effect_body
    assert tuple(residual.code for residual in payload_row.identity.residuals) == (
        OperationIdentityResidualCode.EFFECT_PAYLOAD_UNAVAILABLE,
        OperationIdentityResidualCode.EFFECT_ID_MISSING,
    )
    assert tuple(residual.code for residual in rider_row.identity.residuals) == (
        OperationIdentityResidualCode.EFFECT_RIDER_UNAVAILABLE,
        OperationIdentityResidualCode.EFFECT_ID_MISSING,
    )
    assert payload_row.producer_identity.residual_codes == (str(OperationIdentityResidualCode.EFFECT_ID_MISSING),)
    assert rider_row.producer_identity.residual_codes == (str(OperationIdentityResidualCode.EFFECT_ID_MISSING),)
    assert canonical_json_bytes(
        payload_row.producer_identity.occurrence_preimage["effect_body"]
    ) == canonical_json_bytes(payload_row.identity.effect_body.to_projection())
    assert canonical_json_bytes(rider_row.producer_identity.occurrence_preimage["effect_body"]) == canonical_json_bytes(
        rider_row.identity.effect_body.to_projection()
    )
    assert (
        payload_row.producer_identity.producer_occurrence_root != rider_row.producer_identity.producer_occurrence_root
    )

    (valid_row,) = project_operation_identity_population(
        (dc_replace(payload_failure, payload=IRNode(kind=IRNodeKind.SECTION)),)
    ).rows
    assert "effect_body" not in valid_row.producer_identity.occurrence_preimage

    base = IRStatute(
        statute_id="test/unresolved-effect-body",
        title="Unresolved effect body",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    with pytest.raises((TypeError, ValueError)):
        compile_timelines_ex(base, [payload_failure], include_plan=True)
    with pytest.raises((TypeError, ValueError)):
        compile_timelines_ex(base, [rider_failure], include_plan=True)


def test_anchorless_parent_effect_proof_distinguishes_causal_suffix_stages() -> None:
    from lawvm.core.operation_calculus import (
        OperationIdentityResidualCode,
        project_operation_identity,
        project_operation_identity_population,
        project_operation_producer_identity,
    )

    source = OperationSource(
        statute_id="2025/anchorless-causal-stages",
        effective="2026-01-01",
    )
    parent_targets = (
        LegalAddress(path=(("section", "16"), ("paragraph", "12"))),
        LegalAddress(path=(("section", "16"), ("paragraph", "13"))),
    )
    parents = tuple(
        LegalOperation(
            op_id=f"parent-{index}",
            sequence=index,
            action=StructuralAction.INSERT,
            target=target,
            payload=IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=target.leaf_label(),
                text=f"new {target.leaf_label()}",
            ),
            source=source,
            group_id="group:anchorless-causal-stages",
        )
        for index, target in enumerate(parent_targets)
    )
    parent_effect_ids = tuple(project_operation_identity(parent).effect_id for parent in parents)
    repeated_target = LegalAddress(path=(("section", "16"), ("paragraph", "13")))
    repeated_destination = LegalAddress(path=(("section", "16"), ("paragraph", "14")))

    def child(index: int) -> LegalOperation:
        return LegalOperation(
            op_id=f"suffix-stage-{index}",
            sequence=10 + index,
            action=StructuralAction.RENUMBER,
            target=repeated_target,
            destination=repeated_destination,
            source=source,
            group_id="group:anchorless-causal-stages",
            producer_occurrence_derivation=OperationOccurrenceDerivation(
                rule_id="test.anchorless_parent_effect_derivation.v1",
                parent_effect_id=parent_effect_ids[index],
                parent_action=StructuralAction.INSERT,
                parent_target=parent_targets[index],
            ),
        )

    children = (child(0), child(1))
    population = project_operation_identity_population((*parents, *children))
    child_rows = population.rows[-2:]
    assert all(row.derivation_proof is not None for row in child_rows)
    assert all(
        row.derivation_proof is not None and row.derivation_proof.parent_occurrence_id is None for row in child_rows
    )
    assert all(row.identity.occurrence_id is None for row in child_rows)
    assert child_rows[0].identity.effect_id == child_rows[1].identity.effect_id
    assert all(
        tuple(residual.code for residual in row.identity.residuals)
        == (OperationIdentityResidualCode.SOURCE_ANCHOR_MISSING,)
        for row in child_rows
    )
    producer_identities = tuple(project_operation_producer_identity(row) for row in child_rows)
    assert producer_identities[0] != producer_identities[1]
    assert {
        row.derivation_proof.proposal.parent_effect_id for row in child_rows if row.derivation_proof is not None
    } == set(parent_effect_ids)

    reversed_population = project_operation_identity_population(tuple(reversed((*parents, *children))))
    reversed_by_operation = {
        row.operation.op_id: project_operation_producer_identity(row) for row in reversed_population.rows
    }
    assert tuple(reversed_by_operation[child_operation.op_id] for child_operation in children) == producer_identities

    repeated_child = dc_replace(
        children[0],
        op_id="suffix-stage-repeat",
        sequence=99,
    )
    repeated_population = project_operation_identity_population((parents[0], children[0], repeated_child))
    repeated_rows = repeated_population.rows[-2:]
    assert all(row.derivation_proof is not None for row in repeated_rows)
    assert project_operation_producer_identity(repeated_rows[0]) == project_operation_producer_identity(
        repeated_rows[1]
    )
    from lawvm.core.timeline_occurrence import TimelineProducerIdentityCollisionError

    base = IRStatute(
        statute_id="test/anchorless-causal-stages",
        title="Anchorless causal stages",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="16",
                    children=(
                        IRNode(kind=IRNodeKind.PARAGRAPH, label="12"),
                        IRNode(kind=IRNodeKind.PARAGRAPH, label="13"),
                    ),
                ),
            ),
        ),
    )
    with pytest.raises(TimelineProducerIdentityCollisionError):
        compile_timelines_ex(
            base,
            [parents[0], children[0], repeated_child],
        )


def test_timeline_output_refuses_events_distinguished_only_by_event_id() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/duplicate-event-identity",
        title="Duplicate event identity",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="text"),),
        ),
    )

    def event(event_id: str) -> TemporalEvent:
        return TemporalEvent(
            event_id=event_id,
            kind="expire",
            expires="2024-01-01",
            source=OperationSource(
                statute_id="2024/duplicate-events",
                expires="2024-01-01",
            ),
            scope=TemporalScope(
                target_statute=base.statute_id,
                exact_addresses=(address,),
            ),
        )

    from lawvm.core.timeline_occurrence import (
        TimelineProducerIdentityCollisionError,
    )

    with pytest.raises(
        TimelineProducerIdentityCollisionError,
        match="duplicate producer root",
    ):
        compile_timelines_ex(
            base,
            [],
            temporal_events=(event("batch:event:1"), event("batch:event:2")),
            include_plan=True,
        )


def test_timeline_observer_failure_is_unavailable_without_mutating_timelines() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/observer-failure",
        title="Observer failure",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="observer-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/observer"),
    )
    issues: list[TimelineIssue] = []

    owned = timeline_module._compile_timelines_owner(
        base,
        [operation],
        issue_sink=issues,
        plan_input_account_root="not-a-root",
    )
    ordinary = compile_timelines(base, [operation], issue_sink=[])

    assert dict(owned.finish_bundle.timelines) == ordinary
    assert owned.prewrite_plan().input_account_root.startswith("sha256:")
    assert owned.prewrite_plan().input_account_root != "not-a-root"
    assert owned.plan_observation is None
    assert len(owned.prewrite_plan().operation_members) == len(owned.execution_account.original_operations)
    first_selection_row = owned.prewrite_plan().operation_members[0].selection_row
    assert first_selection_row is not None
    assert first_selection_row.operation is operation
    assert owned.prewrite_plan().selected_operation_order
    assert owned.prewrite_plan().selected_operation_order[0].occurrence_index == 0
    rejected = cast(Any, compile_timelines_ex)
    with pytest.raises(TypeError):
        rejected(base, [operation], complete_history_input_account_out=[])


def test_compile_timelines_ex_isolates_observer_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/wrapper-observer-failure",
        title="Wrapper observer failure",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="wrapper-observer-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/wrapper-observer"),
    )

    real_plan_type = timeline_module.TimelineCompilationPlan

    def fail_plan_construction(**kwargs: Any) -> Any:
        if kwargs.get("operations"):
            raise ValueError("synthetic observer plan failure")
        return real_plan_type(**kwargs)

    monkeypatch.setattr(
        timeline_module,
        "TimelineCompilationPlan",
        fail_plan_construction,
    )
    observed = compile_timelines_ex(base, [operation], include_plan=True)
    ordinary = compile_timelines_ex(base, [operation], include_plan=False)

    assert observed.timelines == ordinary.timelines
    assert observed.issues == ordinary.issues
    assert observed.timeline_plan is not None
    assert observed.timeline_plan.observation_status == "unavailable"
    assert observed.timeline_plan.declared_population_status == "complete"
    assert observed.input_account is not None
    assert observed.timeline_plan.input_account_root == observed.input_account.account_root
    assert [residual.code for residual in observed.timeline_plan.input_residuals] == [
        "TIMELINE_PLAN_OBSERVER_UNAVAILABLE"
    ]


def test_timeline_plan_retains_input_account_residuals() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/plan-input-residual",
        title="Plan input residual",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="residual-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/1", effective="2024-01-01"),
    )

    result = compile_timelines_ex(
        base,
        [operation],
        label_norm=lambda value: value,
        include_plan=True,
    )

    plan = result.timeline_plan
    assert plan is not None
    assert plan.observation_status == "degraded"
    assert plan.declared_population_status == "degraded"
    assert [residual.code for residual in plan.input_residuals] == ["TIMELINE_INPUT_LABEL_NORMALIZATION_UNROOTED"]
    assert plan.input_residuals[0].blocking is True
    assert plan.input_residuals[0].detail
    assert result.input_account is not None
    assert not result.input_account.complete()
    assert result.base_seed_account is not None
    assert result.base_seed_account.seed_status == "degraded"
    assert [residual.code for residual in result.base_seed_account.residuals] == [
        "TIMELINE_INPUT_LABEL_NORMALIZATION_UNROOTED"
    ]


def test_timeline_input_account_closes_enacted_date_and_label_policy_pair() -> None:
    base = IRStatute(
        statute_id="test/input-account-regression",
        title="Input account regression",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    rooted = compile_timelines_ex(
        base,
        [],
        base_date="2024-01-01",
        base_enacted_date="2023-06-01",
        label_norm=lambda value: value.casefold(),
        label_normalization_policy_id="test.labels.v1",
    )
    assert rooted.input_account is not None
    assert rooted.input_account.base_enacted_date == "2023-06-01"
    assert rooted.input_account.label_normalization_policy_id == "test.labels.v1"
    assert rooted.input_account.complete()
    promotion_subject = "test/input-account-regression|overlay|section|1"
    promotion = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="promoted",
        authorization_rule_id=promotion_subject,
        owner_phase="timeline_input_account_test",
        strict_disposition="block",
        safe_default="skip_replay_until_promotion_explicit",
        detail={"subject_id": promotion_subject},
    )
    authorized = compile_timelines_ex(
        base,
        [],
        authorizations=(promotion,),
    )
    assert authorized.input_account is not None
    assert authorized.input_account.authorization_count == 1
    assert authorized.input_account.complete()
    assert authorized.input_account.authorization_root != rooted.input_account.authorization_root
    plain = compile_timelines(
        base,
        [],
        base_date="2024-01-01",
        base_enacted_date="2023-06-01",
        label_norm=lambda value: value.casefold(),
    )
    assert rooted.timelines == plain
    positional_legacy = compile_timelines_ex(
        base,
        [],
        "2024-01-01",
        lambda value: value.casefold(),
    )
    plain_legacy = compile_timelines(
        base,
        [],
        base_date="2024-01-01",
        label_norm=lambda value: value.casefold(),
    )
    assert dict(positional_legacy.timelines) == plain_legacy

    changed_date = compile_timelines_ex(
        base,
        [],
        base_date="2024-01-01",
        base_enacted_date="2023-06-02",
        label_norm=lambda value: value.casefold(),
        label_normalization_policy_id="test.labels.v1",
    )
    assert changed_date.input_account is not None
    assert changed_date.input_account.account_root != rooted.input_account.account_root

    missing_callable = compile_timelines_ex(
        base,
        [],
        label_normalization_policy_id="test.labels.v1",
    )
    assert missing_callable.input_account is not None
    assert any(
        residual.code == "TIMELINE_INPUT_LABEL_NORMALIZATION_POLICY_WITHOUT_CALLABLE"
        for residual in missing_callable.input_account.residuals
    )


def test_timeline_plan_accounts_branch_exclusion_without_authorizing_it() -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/branch-plan",
        title="Branch plan",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    branch_operation = LegalOperation(
        op_id="proposal-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="proposal"),
        source=OperationSource(
            statute_id="2024/proposal",
            authority_layer="proposal",
            legal_status="pending_condition",
            branch_id="branch-1",
            scenario_id="scenario-a",
        ),
    )

    result = compile_timelines_ex(base, [branch_operation], include_plan=True)

    plan = result.timeline_plan
    assert plan is not None
    assert plan.observation_status == "degraded"
    operation = plan.operations[0]
    assert operation.disposition == "excluded_authority_context"
    assert operation.authority_context.authority_layer == "proposal"
    assert operation.authority_context.legal_status == "pending_condition"
    assert operation.authority_context.branch_id == "branch-1"
    assert operation.authority_context.scenario_id == "scenario-a"
    assert operation.to_wire()["authority_context"] == {
        "authority_layer": "proposal",
        "legal_status": "pending_condition",
        "branch_id": "branch-1",
        "scenario_id": "scenario-a",
    }
    assert operation.reference.operation_id == "proposal-op"
    assert plan.issue_count == len(plan.issues) == 1
    assert plan.issues[0].kind == "excluded_authority_context"


def test_timeline_plan_accepts_event_and_migration_only_populations() -> None:
    address = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/event-migration-only",
        title="Event and migration only",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    event = TemporalEvent(
        event_id="event-only",
        kind="commence",
        effective="2024-01-01",
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(address,),
        ),
    )
    migration = MigrationEvent(
        event_id="migration-only",
        kind="renumber",
        from_address=address,
        to_address=destination,
        effective="2024-01-01",
        source_statute="2024/event-migration-only",
    )

    result = compile_timelines_ex(
        base,
        [],
        temporal_events=(event,),
        migration_events=(migration,),
        include_plan=True,
    )

    plan = result.timeline_plan
    assert plan is not None
    assert plan.observation_status == "complete"
    assert plan.declared_population_status == "complete"
    assert plan.operations == ()
    assert [row.event_id for row in plan.events] == ["event-only"]
    assert [row.event_id for row in plan.migrations] == ["migration-only"]


def test_timeline_plan_accepts_intentionally_empty_population() -> None:
    base = IRStatute(
        statute_id="test/intentionally-empty",
        title="Intentionally empty",
        body=IRNode(kind=IRNodeKind.BODY),
    )

    result = compile_timelines_ex(base, [], include_plan=True)

    plan = result.timeline_plan
    assert plan is not None
    assert plan.observation_status == "complete"
    assert plan.declared_population_status == "complete"
    assert plan.operations == ()
    assert plan.events == ()
    assert plan.migrations == ()
    assert plan.replay_authorized is False


def test_timeline_plan_retains_dependency_standalone_and_migration_rows() -> None:
    address = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/plan-account",
        title="Plan account",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operations = [
        LegalOperation(
            op_id="producer",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="producer"),
            source=OperationSource(
                statute_id="2025/1",
                effective="2025-01-01",
            ),
            group_id="g:plan",
        ),
        LegalOperation(
            op_id="dependent",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="dependent"),
            source=OperationSource(
                statute_id="2025/1",
                effective="2025-01-01",
            ),
            group_id="g:plan",
            target_version_dependency=TargetVersionDependency(
                source_statute_id="2025/1",
                target=address,
                rule_id="test.target_version",
                source_span=(0, 7),
            ),
        ),
    ]
    events = (
        TemporalEvent(
            event_id="ev:plan-commence",
            kind="commence",
            group_id="g:plan",
            effective="2025-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
        ),
        TemporalEvent(
            event_id="ev:plan-expire",
            kind="expire",
            expires="2030-01-01",
            scope=TemporalScope(
                target_statute=base.statute_id,
                exact_addresses=(address,),
            ),
        ),
    )
    migration = MigrationEvent(
        event_id="migration:plan",
        kind="renumber",
        from_address=address,
        to_address=destination,
        effective="2026-01-01",
        source_statute="2025/1",
    )

    result = compile_timelines_ex(
        base,
        operations,
        temporal_events=events,
        migration_events=(migration,),
        include_plan=True,
    )

    plan = result.timeline_plan
    assert plan is not None
    assert {event.event_id for event in plan.events} == {
        "ev:plan-commence",
        "ev:plan-expire",
    }
    assert plan.standalone_event_ids == ("ev:plan-expire",)
    assert plan.migrations[0].event_id == "migration:plan"
    assert any(
        dependency.disposition in {"admitted", "withheld", "independent_new_insert"} for dependency in plan.dependencies
    )
    assert any(
        dependency.dependent.operation_id == "dependent" and dependency.rule_id == "test.target_version"
        for dependency in plan.dependencies
    )
    assert plan.issue_count == len(plan.issues)


def test_timeline_issue_is_a_non_positional_frozen_carrier() -> None:
    """Timeline diagnostics must not grow ambient dict/tuple semantics."""
    assert "__dict__" not in TimelineIssue.__slots__
    assert not hasattr(TimelineIssue, "__match_args__")

    issue = TimelineIssue(kind="missing_replace_target", message="target missing")
    with pytest.raises((AttributeError, FrozenInstanceError)):
        cast(Any, issue).message = "mutated"
    with pytest.raises(TypeError, match="positional argument"):
        cast(Any, TimelineIssue)("missing_replace_target", "target missing")


def test_timeline_issue_finding_detail_projects_the_owned_issue_wire() -> None:
    issue = TimelineIssue(
        kind="missing_replace_target",
        message="target missing",
        source_statute="2024/1",
        witness_event_ids=("event-1",),
    )
    detail = TimelineIssueFindingDetail(issue=issue)

    assert "__dict__" not in TimelineIssueFindingDetail.__slots__
    assert detail._to_jsonable() == issue.to_jsonable_dict()
    with pytest.raises(TypeError, match="must be TimelineIssue"):
        TimelineIssueFindingDetail(issue=cast(Any, object()))


@pytest.mark.parametrize(
    "carrier",
    (
        MaterializationLineagePlan,
        MaterializationLineageDecision,
        MaterializationCoverage,
        TombstoneRecord,
        MaterializationResult,
        TimelineCompilationInputAccount,
        TimelineCompilationResult,
        TimelineCompilationPlan,
        TimelineDiagnosticExplanation,
    ),
)
def test_timeline_result_carriers_are_slotted_keyword_only_and_non_positional(
    carrier: type[object],
) -> None:
    assert "__dict__" not in cast(Any, carrier).__slots__
    assert not hasattr(carrier, "__match_args__")
    with pytest.raises(TypeError, match="positional argument"):
        cast(Any, carrier)("positional")


def test_timeline_issue_normalizes_witness_iterables() -> None:
    issue = TimelineIssue(
        kind="missing_replace_target",
        message="target missing",
        witness_event_ids=cast(Any, ["evt-2", "evt-1"]),
        witness_source_statutes=cast(Any, ["2024/2", "2024/1", "2024/1"]),
        witness_execution_dates=cast(Any, ["2024-02-01", "2024-01-01", "2024-01-01"]),
    )

    assert issue.witness_event_ids == ("evt-1", "evt-2")
    assert issue.witness_source_statutes == ("2024/1", "2024/2")
    assert issue.witness_execution_dates == ("2024-01-01", "2024-02-01")


@pytest.mark.parametrize(
    "field_name",
    ("witness_event_ids", "witness_source_statutes", "witness_execution_dates"),
)
def test_timeline_issue_rejects_scalar_witness_strings(field_name: str) -> None:
    with pytest.raises(TypeError, match="iterable of strings"):
        TimelineIssue(
            kind="missing_replace_target",
            message="target missing",
            **cast(Any, {field_name: "evt-1"}),
        )


def test_materialization_coverage_normalizes_required_dimensions() -> None:
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
        required_dimensions=cast(Any, ["territory"]),
    )

    assert certificate.required_dimensions == ("territory",)


def test_materialization_coverage_rejects_scalar_string_dimensions() -> None:
    with pytest.raises(TypeError, match="required_dimensions must be an iterable of strings, not a string"):
        MaterializationCoverage(
            as_of="2024-01-01",
            query_type="governing",
            required_dimensions=cast(Any, "territory"),
        )


def test_materialization_coverage_rejects_duplicate_dimensions() -> None:
    with pytest.raises(ValueError, match="required_dimensions must have unique dimensions"):
        MaterializationCoverage(
            as_of="2024-01-01",
            query_type="governing",
            required_dimensions=("territory", "territory"),
        )


@pytest.mark.parametrize(
    ("as_of", "query_type", "match"),
    [
        ("not-a-date", "governing", "as_of must be an exact YYYY-MM-DD date"),
        ("2024-02-30", "governing", "as_of must be a real calendar date"),
        ("2024-01-01", "unknown", "query_type is not supported"),
    ],
)
def test_materialization_coverage_rejects_invalid_query_rail(
    as_of: str,
    query_type: str,
    match: str,
) -> None:
    with pytest.raises(ValueError, match=match):
        MaterializationCoverage(as_of=as_of, query_type=cast(Any, query_type))


def test_materialization_coverage_accepts_base_sentinel_query_date() -> None:
    certificate = MaterializationCoverage(as_of="0000-00-00", query_type="governing")

    assert certificate.as_of == "0000-00-00"


def test_materialization_result_rejects_scalar_string_dimensions() -> None:
    with pytest.raises(TypeError, match="required_dimensions must be an iterable of strings, not a string"):
        MaterializationResult(
            materialization_status="degraded_missing_scope",
            statute=_statute(),
            required_dimensions=cast(Any, "territory"),
        )


def test_materialization_result_rejects_duplicate_dimensions() -> None:
    with pytest.raises(ValueError, match="required_dimensions must have unique dimensions"):
        MaterializationResult(
            materialization_status="degraded_missing_scope",
            statute=_statute(),
            required_dimensions=("territory", "territory"),
        )


def test_materialization_result_rejects_duplicate_ambiguous_addresses() -> None:
    address = _address()
    with pytest.raises(ValueError, match="ambiguous_addresses must have unique addresses"):
        MaterializationResult(
            materialization_status="degraded_missing_scope",
            statute=_statute(),
            required_dimensions=("territory",),
            ambiguous_addresses=(address, address),
        )


def test_materialization_result_rejects_materialized_with_blocking_issue() -> None:
    issue = TimelineIssue(kind="missing_replace_target", message="target missing")

    with pytest.raises(ValueError, match="blocking issues"):
        MaterializationResult(materialization_status="materialized", statute=_statute(), issues=(issue,))


def test_materialization_account_rejects_unaccounted_missing_certificate() -> None:
    with pytest.raises(ValueError, match="blocking coverage residual"):
        MaterializationAccount(
            materialization_status="materialized",
            statute_id="test/results",
        )


def test_materialization_account_rejects_materialized_blocking_issue() -> None:
    issue = TimelineIssue(kind="missing_replace_target", message="target missing")
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
    )
    with pytest.raises(ValueError, match="cannot carry blocking issues"):
        MaterializationAccount(
            materialization_status="materialized",
            statute_id="test/results",
            as_of="2024-01-01",
            query_type="governing",
            certificate=certificate,
            issues=(issue,),
        )


def test_materialization_account_missing_certificate_is_degraded_when_accounted() -> None:
    account = MaterializationAccount(
        materialization_status="materialized",
        statute_id="test/results",
        residuals=(
            Residual(
                kind="unowned_violation",
                reason=MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
                scope="test/results",
                blocking=True,
            ),
        ),
    )

    assert account.is_degraded
    assert account.blocking_rule_ids == (MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,)


def test_materialization_account_projections_recompute_on_replace() -> None:
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
    )
    clean = MaterializationResult(
        materialization_status="materialized",
        statute=_statute(),
        certificate=certificate,
    )
    issue = TimelineIssue(kind="missing_replace_target", message="target missing")

    degraded = dc_replace(
        clean,
        materialization_status="degraded_timeline_issues",
        issues=(issue,),
    )

    assert clean.account.is_degraded is False
    assert clean.account.blocking_rule_ids == ()
    assert degraded.account.is_degraded is True
    assert degraded.account.blocking_rule_ids == (issue.rule_id,)
    assert degraded.account is not clean.account

    restored = dc_replace(
        degraded.account,
        materialization_status="materialized",
        issues=(),
    )
    assert restored.is_degraded is False
    assert restored.blocking_rule_ids == ()

    with pytest.raises(TypeError, match="init=False"):
        dc_replace(clean, account=degraded.account)
    with pytest.raises(TypeError, match="init=False"):
        dc_replace(degraded.account, blocking_rule_ids=())


def test_materialization_account_selector_successor_recomputes_projections() -> None:
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
    )
    result = MaterializationResult(
        materialization_status="materialized",
        statute=_statute(),
        certificate=certificate,
    )

    successor = result.account.with_selector_context(
        statute_id="test/results-successor",
        as_of="2024-01-01",
        query_type="governing",
        territory=None,
    )

    assert successor is not result.account
    assert successor.statute_id == "test/results-successor"
    assert successor.certificate is result.account.certificate
    assert successor.is_degraded is False
    assert successor.blocking_rule_ids == ()


def test_materialization_account_selector_successor_rejects_certificate_drift() -> None:
    account = MaterializationResult(
        materialization_status="materialized",
        statute=_statute(),
        certificate=MaterializationCoverage(
            as_of="2024-01-01",
            query_type="governing",
        ),
    ).account

    with pytest.raises(MaterializationSelectorContextMismatch, match="as_of"):
        account.with_selector_context(
            statute_id=account.statute_id,
            as_of="2024-01-02",
            query_type="governing",
            territory=None,
        )


@pytest.mark.parametrize(
    ("as_of", "query_type", "match"),
    [
        ("not-a-date", "governing", "as_of"),
        ("2024-01-01", None, "query_type"),
    ],
)
def test_materialization_unavailable_validates_selector_without_certificate(
    as_of: str, query_type: str | None, match: str
) -> None:
    result = MaterializationResult(
        materialization_status="materialized",
        statute=_statute(),
        certificate=None,
    )

    with pytest.raises(ValueError, match=match):
        MaterializationUnavailableError(
            result,
            consumer="test.selector",
            as_of=as_of,
            query_type=query_type,
        )


def test_materialization_account_preserves_ambiguous_missing_scope_without_dimensions() -> None:
    address = _address()
    result = MaterializationResult(
        materialization_status="degraded_missing_scope",
        statute=_statute(),
        ambiguous_addresses=(address,),
        certificate=MaterializationCoverage(
            as_of="2024-01-01",
            query_type="governing",
            ambiguous_address_count=1,
        ),
    )

    account = result.account

    assert account.required_dimensions == ()
    assert account.ambiguous_addresses == (address,)
    assert account.is_degraded


@pytest.mark.parametrize(
    ("field", "value"),
    (("as_of", "2024-01-02"), ("query_type", "in_force"), ("territory", "FI")),
)
def test_materialization_result_rejects_expiry_selector_drift(field: str, value: object) -> None:
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
        territory=None,
    )
    expiry_account = dc_replace(_expiry_account(), **{field: value})
    issue = TimelineIssue(kind="missing_replace_target", message="target missing")

    with pytest.raises(ValueError, match=f"temporary-expiry account {field}"):
        MaterializationResult(
            materialization_status="degraded_timeline_issues",
            statute=_statute(),
            issues=(issue,),
            certificate=certificate,
            temporary_expiry_presence_account=expiry_account,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    (("as_of", "2024-01-02"), ("query_type", "in_force"), ("territory", "FI")),
)
def test_materialization_account_rejects_expiry_selector_drift(field: str, value: object) -> None:
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
        territory=None,
    )
    expiry_account = dc_replace(_expiry_account(), **{field: value})
    issue = TimelineIssue(kind="missing_replace_target", message="target missing")

    with pytest.raises(ValueError, match=f"temporary-expiry account {field}"):
        MaterializationAccount(
            materialization_status="degraded_timeline_issues",
            statute_id="test/results",
            as_of="2024-01-01",
            query_type="governing",
            territory=None,
            certificate=certificate,
            issues=(issue,),
            temporary_expiry_presence_account=expiry_account,
        )


def test_materialization_result_rejects_missing_scope_without_dimensions() -> None:
    with pytest.raises(ValueError, match="required_dimensions"):
        MaterializationResult(materialization_status="degraded_missing_scope", statute=_statute())


def _tombstone() -> TombstoneRecord:
    return TombstoneRecord(
        address=_address(),
        kind=IRNodeKind.SECTION.value,
        label="1",
        source_statute="2024/1",
    )


def test_tombstone_record_rejects_unknown_kind() -> None:
    with pytest.raises(ValueError, match="unsupported TombstoneRecord.kind"):
        TombstoneRecord(
            address=_address(),
            kind="not-an-ir-node-kind",
            label="1",
            source_statute="2024/1",
        )


def test_tombstone_record_requires_kind_and_label_to_match_address_leaf() -> None:
    with pytest.raises(ValueError, match="kind/label.*address leaf"):
        TombstoneRecord(
            address=_address(),
            kind=IRNodeKind.SUBSECTION.value,
            label="1",
            source_statute="2024/1",
        )


def test_materialization_result_rejects_duplicate_tombstone_addresses() -> None:
    tombstone = _tombstone()
    with pytest.raises(ValueError, match="tombstones must have unique addresses"):
        MaterializationResult(
            materialization_status="materialized",
            statute=_statute(),
            tombstones=(tombstone, tombstone),
        )


@pytest.mark.parametrize(
    ("as_of", "query_type", "match"),
    [
        ("not-a-date", "governing", "as_of must be an exact YYYY-MM-DD date"),
        ("2024-01-01", "unknown", "query_type must be one of"),
    ],
)
def test_empty_materialization_validates_query_boundary(
    as_of: str,
    query_type: str,
    match: str,
) -> None:
    """An empty timeline still emits a governed PIT certificate."""
    with pytest.raises(ValueError, match=match):
        materialize_pit_ex({}, as_of, query_type=cast(Any, query_type))


def test_materialization_result_rejects_certificate_count_drift() -> None:
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
        ambiguous_address_count=2,
        required_dimensions=("territory",),
    )

    with pytest.raises(ValueError, match="ambiguous_address_count"):
        MaterializationResult(
            materialization_status="degraded_missing_scope",
            statute=_statute(),
            required_dimensions=("territory",),
            ambiguous_addresses=(_address(),),
            certificate=certificate,
        )


def test_materialization_wire_artifact_preserves_tombstones() -> None:
    tombstone = TombstoneRecord(
        address=_address(),
        kind=IRNodeKind.SECTION.value,
        label="1",
        source_statute="2024/1",
        effective="2024-02-01",
        enacted="2024-01-01",
        variant_kind="temporary",
        op_id="op:repeal:1",
        disposition="temporary_expiry",
    )

    artifact = MaterializationResult(
        materialization_status="materialized",
        statute=_statute(),
        tombstones=(tombstone,),
    ).to_wire_artifact()

    payload = artifact.payload
    assert payload["tombstones"] == (tombstone.to_jsonable_dict(),)
    wire = artifact.to_jsonable_dict()
    wire_payload = cast(dict[str, Any], wire["payload"])
    assert wire_payload["tombstones"] == [
        {
            "address": [{"kind": "section", "label": "1"}],
            "kind": "section",
            "label": "1",
            "source_statute": "2024/1",
            "effective": "2024-02-01",
            "enacted": "2024-01-01",
            "variant_kind": "temporary",
            "op_id": "op:repeal:1",
            "disposition": "temporary_expiry",
        }
    ]


def test_materialization_wire_artifact_marks_missing_scope_as_partial() -> None:
    artifact = MaterializationResult(
        materialization_status="degraded_missing_scope",
        statute=_statute(),
        required_dimensions=("territory",),
        certificate=MaterializationCoverage(
            as_of="2024-01-01",
            query_type="governing",
            required_dimensions=("territory",),
        ),
    ).to_wire_artifact()

    assert artifact.processing_status.kind == "partial"
    assert artifact.processing_status.blockers == ("materialization_degraded_missing_scope",)


def test_materialization_wire_artifact_marks_missing_certificate_as_partial() -> None:
    artifact = MaterializationResult(
        materialization_status="materialized",
        statute=_statute(),
    ).to_wire_artifact()

    assert artifact.processing_status.kind == "partial"
    assert artifact.processing_status.blockers == (MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,)


def test_timeline_compilation_result_freezes_timeline_mapping() -> None:
    address = _address()
    timelines = {address: ProvisionTimeline(address=address)}
    result = TimelineCompilationResult(timelines=timelines)

    timelines[LegalAddress(path=(("section", "2"),))] = ProvisionTimeline(
        address=LegalAddress(path=(("section", "2"),))
    )

    assert tuple(result.timelines) == (address,)
    with pytest.raises(TypeError):
        cast(Any, result.timelines)[LegalAddress(path=(("section", "3"),))] = ProvisionTimeline(
            address=LegalAddress(path=(("section", "3"),))
        )


def test_timeline_compilation_result_rejects_mismatched_mapping_key() -> None:
    with pytest.raises(ValueError, match="mapping key"):
        TimelineCompilationResult(
            timelines={_address(): ProvisionTimeline(address=LegalAddress(path=(("section", "2"),)))}
        )


def test_materialization_lineage_plan_normalizes_migration_events() -> None:
    source = _address()
    destination = LegalAddress(path=(("section", "2"),))
    event = MigrationEvent(
        event_id="mig:test:1",
        kind="move",
        from_address=source,
        to_address=destination,
        effective="2024-01-01",
    )

    plan = MaterializationLineagePlan(
        mode="raw_with_migrations",
        migration_events=cast(Any, [event]),
    )

    assert plan.migration_events == (event,)


def test_materialization_lineage_plan_rejects_invalid_mode() -> None:
    with pytest.raises(ValueError, match="mode"):
        MaterializationLineagePlan(mode=cast(Any, "raw_last_write_wins"))


def test_materialization_lineage_decision_freezes_timeline_mapping() -> None:
    address = _address()
    timelines = {address: ProvisionTimeline(address=address)}

    decision = MaterializationLineageDecision(
        timelines=timelines,
        timeline_source="raw",
        lineage_plan=MaterializationLineagePlan(mode="raw_with_migrations"),
    )

    timelines[LegalAddress(path=(("section", "2"),))] = ProvisionTimeline(
        address=LegalAddress(path=(("section", "2"),))
    )

    assert tuple(decision.timelines) == (address,)
    with pytest.raises(TypeError):
        cast(Any, decision.timelines)[LegalAddress(path=(("section", "3"),))] = ProvisionTimeline(
            address=LegalAddress(path=(("section", "3"),))
        )


def test_materialization_lineage_decision_rejects_invalid_source() -> None:
    with pytest.raises(ValueError, match="timeline_source"):
        MaterializationLineageDecision(
            timelines={_address(): ProvisionTimeline(address=_address())},
            timeline_source=cast(Any, "python_order"),
            lineage_plan=MaterializationLineagePlan(mode="raw_with_migrations"),
        )


def test_result_carriers_capture_timeline_normalizer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import MappingProxyType

    import lawvm.core.timeline_results as results_module

    mapping_key = _address()
    mismatched = {
        mapping_key: ProvisionTimeline(
            address=LegalAddress(path=(("section", "999"),)),
        )
    }
    replacement_calls = 0

    def plain_mapping_freezer(values: Any) -> object:
        nonlocal replacement_calls
        replacement_calls += 1
        return MappingProxyType(dict(values))

    monkeypatch.setattr(
        results_module,
        "_normalize_timelines",
        plain_mapping_freezer,
    )
    with pytest.raises(ValueError, match="mapping key"):
        TimelineCompilationResult(timelines=mismatched)
    with pytest.raises(ValueError, match="mapping key"):
        MaterializationLineageDecision(
            timelines=mismatched,
            timeline_source="raw",
            lineage_plan=MaterializationLineagePlan(
                mode="raw_with_migrations",
            ),
        )
    assert replacement_calls == 0


def test_timeline_identity_hash_captures_recursive_projection_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_identity as identity_module

    class TextSubtype(str):
        pass

    projection = {"value": TextSubtype("projection-subtype")}
    replacement_calls = 0

    def pass_through(value: JsonValue, *, path: str) -> JsonValue:
        del path
        nonlocal replacement_calls
        replacement_calls += 1
        return value

    monkeypatch.setattr(
        identity_module,
        "require_exact_timeline_identity_projection",
        pass_through,
    )
    with pytest.raises(
        identity_module.TimelineIdentityProjectionError,
        match="exact JSON scalar",
    ):
        identity_module.timeline_identity_hash(projection)
    assert replacement_calls == 0


def _incumbent_dependency_inputs():
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(statute_id="test/incumbent-owned-plan", title="Plan", body=IRNode(
        IRNodeKind.BODY, children=(IRNode(IRNodeKind.SECTION, label="1", text="base"),)))
    producer = LegalOperation(op_id="producer", sequence=0, action=StructuralAction.REPLACE,
        target=address, payload=IRNode(IRNodeKind.SECTION, label="1", text="producer"),
        source=OperationSource(statute_id="2025/1", effective="2025-01-01"), group_id="producer-group")
    dependent = LegalOperation(op_id="dependent", sequence=1, action=StructuralAction.REPLACE,
        target=address, payload=IRNode(IRNodeKind.SECTION, label="1", text="dependent"),
        source=OperationSource(statute_id="2025/2", effective="2025-01-01"), group_id="dependent-group",
        target_version_dependency=TargetVersionDependency(source_statute_id="2025/1", target=address,
            rule_id="test.incumbent.dependency", source_span=(0, 8)))
    events = tuple(TemporalEvent(event_id="commence:" + operation.op_id, kind="commence",
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(address,)),
        effective="2025-01-01", group_id=operation.group_id, source=operation.source)
        for operation in (producer, dependent))
    return base, (producer, dependent), events


@pytest.mark.parametrize("mutation", ["order", "date", "drop", "exception"])
def test_diagnostic_projection_cannot_change_actual_plan_execution_or_pit(monkeypatch, mutation):
    base, operations, events = _incumbent_dependency_inputs()
    baseline = compile_timelines_ex(base, list(operations), temporal_events=events, include_plan=True)
    real = timeline_module.TimelineCompilationPlan

    def project(**kwargs):
        if kwargs.get("operations"):
            if mutation == "exception":
                raise ValueError("diagnostic projection unavailable")
            if mutation == "order":
                kwargs["selected_operation_order"] = tuple(reversed(kwargs["selected_operation_order"]))
            elif mutation == "date":
                kwargs["operations"] = tuple(dc_replace(row, effective="2099-01-01") for row in kwargs["operations"])
            else:
                kwargs["operations"] = ()
                kwargs["selected_operation_order"] = ()
                kwargs["dependencies"] = ()
        return real(**kwargs)

    monkeypatch.setattr(timeline_module, "TimelineCompilationPlan", project)
    observed = compile_timelines_ex(base, list(operations), temporal_events=events, include_plan=True)
    assert observed.timelines == baseline.timelines
    assert observed.issues == baseline.issues
    assert observed.frozen_output_product == baseline.frozen_output_product
    assert baseline.version_index_account is not None
    assert observed.version_index_account is not None
    before = baseline.version_index_account.execution_account
    after = observed.version_index_account.execution_account
    assert tuple((row.occurrence_ref, row.disposition, row.deltas) for row in after.operation_executions) == tuple(
        (row.occurrence_ref, row.disposition, row.deltas) for row in before.operation_executions)
    assert [ref.operation_id for ref in after.prewrite_plan.selected_operation_order] == ["producer", "dependent"]
    actual_pit = None
    for instant in ("2024-12-31", "2025-01-01", "2025-01-02"):
        actual_pit = timeline_module.materialize_compiled_pit_ex(observed, instant, base=base)
        baseline_pit = timeline_module.materialize_compiled_pit_ex(baseline, instant, base=base)
        assert actual_pit.statute == baseline_pit.statute
        assert actual_pit.issues == baseline_pit.issues
        assert actual_pit.account == baseline_pit.account
    assert actual_pit is not None
    assert any(issue.kind == "cross_source_same_moment_selection_conflict" for issue in actual_pit.issues)
    assert observed.timeline_plan is not None
    if mutation == "order":
        assert [ref.operation_id for ref in observed.timeline_plan.selected_operation_order] == ["dependent", "producer"]
    elif mutation == "date":
        assert all(row.effective == "2099-01-01" for row in observed.timeline_plan.operations)
    elif mutation == "drop":
        assert observed.timeline_plan.operations == ()
    else:
        assert observed.timeline_plan.observation_status == "unavailable"


def test_no_legacy_observation_graph_on_default_actual_plan_path(monkeypatch):
    import lawvm.core.timeline_plan as plan_owner
    base, operations, events = _incumbent_dependency_inputs()

    def forbidden(**kwargs):
        pytest.fail("the default actual plan constructed a legacy observer")
    monkeypatch.setattr(timeline_module, "TimelineCompilationPlan", forbidden)
    monkeypatch.setattr(plan_owner, "TimelineCompilationPlan", forbidden)
    assert not hasattr(timeline_module, "_TimelineExecutionSelection")
    compiled = compile_timelines_ex(base, list(operations), temporal_events=events)
    assert compiled.timeline_plan is None
    assert compiled.version_index_account is not None
    assert compiled.version_index_account.execution_account.prewrite_plan.selected_operation_order
    assert all(row.disposition is TimelineVersionExecutionDisposition.EXECUTED
        for row in compiled.version_index_account.execution_account.operation_executions)
    pit = timeline_module.materialize_compiled_pit_ex(compiled, "2025-01-01", base=base)
    assert any(issue.kind == "cross_source_same_moment_selection_conflict" for issue in pit.issues)


@pytest.mark.parametrize("mutation", ["root", "member", "order"])
def test_incumbent_plan_refuses_substituted_original_or_order_before_operations(monkeypatch, mutation):
    base, operations, events = _incumbent_dependency_inputs()
    real = timeline_module.compute_incumbent_prewrite_plan
    executions = []
    execute = timeline_module.execute_timeline_version

    def observe(*args, **kwargs):
        executions.append(True)
        return execute(*args, **kwargs)

    def altered(**kwargs):
        plan = real(**kwargs)
        if mutation == "root":
            return dc_replace(plan, input_account_root="sha256:" + "0" * 64)
        if mutation == "order":
            return dc_replace(plan, selected_operation_order=tuple(reversed(plan.selected_operation_order)))
        member = plan.operation_members[0]
        foreign = dc_replace(member.info.reference, operation_id="foreign")
        info = dc_replace(member.info, reference=foreign)
        dependency = dc_replace(member.dependency, dependent=foreign)
        members = (dc_replace(member, info=info, dependency=dependency), *plan.operation_members[1:])
        return dc_replace(plan, operation_members=members,
            selected_operation_order=(foreign, *plan.selected_operation_order[1:]))

    monkeypatch.setattr(timeline_module, "execute_timeline_version", observe)
    monkeypatch.setattr(timeline_module, "compute_incumbent_prewrite_plan", altered)
    with pytest.raises(ValueError, match="original|producers"):
        compile_timelines_ex(base, list(operations), temporal_events=events)
    assert executions == []  # Private base seeding is not an ordinary operation.


def test_incumbent_source_sequence_is_only_a_same_moment_order_constraint():
    base, operations, events = _incumbent_dependency_inputs()
    earlier = dc_replace(operations[1], sequence=9, target_version_dependency=None,
        source=dc_replace(operations[0].source, effective="2024-01-01"))
    later = dc_replace(operations[0], sequence=0)
    earlier_event = dc_replace(events[1], effective="2024-01-01", source=earlier.source)
    compiled = compile_timelines_ex(base, [later, earlier], temporal_events=(events[0], earlier_event))
    assert compiled.version_index_account is not None
    plan = compiled.version_index_account.execution_account.prewrite_plan
    assert [ref.operation_id for ref in plan.selected_operation_order] == ["dependent", "producer"]
    pit = timeline_module.materialize_compiled_pit_ex(compiled, "2024-06-01", base=base)
    assert pit.statute.body.children[0].text == "dependent"
    pit = timeline_module.materialize_compiled_pit_ex(compiled, "2025-06-01", base=base)
    assert pit.statute.body.children[0].text == "producer"


def test_actual_plan_uses_admitted_temporal_account_and_observer_keeps_full_input_context():
    base, operations, events = _incumbent_dependency_inputs()
    operation = dc_replace(operations[0], source=dc_replace(operations[0].source, effective=""))
    proposal = dc_replace(events[0], source=dc_replace(events[0].source,
        authority_layer="proposal", legal_status="pending_condition", branch_id="branch", scenario_id="scenario"))
    compiled = compile_timelines_ex(base, [operation], temporal_events=(proposal,), include_plan=True)
    assert compiled.version_index_account is not None
    assert compiled.timeline_plan is not None
    actual = compiled.version_index_account.execution_account
    assert actual.prewrite_plan.operation_members[0].info.effective == ""
    assert actual.prewrite_plan.operation_members[0].info.selected_event_ids == ()
    assert compiled.timeline_plan.operations[0].effective == "2025-01-01"
    assert compiled.timeline_plan.operations[0].selected_event_ids == ("commence:producer",)
    assert actual.operation_executions[0].disposition is TimelineVersionExecutionDisposition.SKIPPED_PREWRITE
    assert actual.prewrite_plan.events[0].excluded_authority_context is True
    pit = timeline_module.materialize_compiled_pit_ex(compiled, "2025-06-01", base=base)
    assert pit.statute.body.children[0].text == "base"
