"""Finland adapter: checked W2A/W2B/W2C bodies to the Core-neutral account.

Real fixtures (2026/87 -> 2023/127 sections 3-4; 2026/100 -> 2024/716
section 1) drive the applied path; resealing the same checked plan on
synthetic states drives benign, each negative disposition, the mixed
blocked population, and the coherent reroot; a residual-carrying closure
drives the included-but-outer-blocked member; a profile exclusion drives the
proved-exclusion path; synthetic crosswalk rows drive the W2A non-positive,
unreadable-slot, upstream-residual, and closure-residual units.

The frame helpers here are imported by the checker test module.
"""

import copy
import dataclasses
from dataclasses import dataclass
from typing import Any, Callable, cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import WriteOutcome
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineBenignNoWriteInput,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCommittedVersionInput,
    TimelineCompleteHistoryInputAgreement,
    TimelineHistoryInputSourceTerminalKind,
    TimelineProvedExclusionInput,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
    check_timeline_complete_history_input_account,
    derive_committed_contribution_version_producers,
)
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateClosureResidual,
    FinlandActualEnactedFixedDateInputCrosswalkRow,
    FinlandActualEnactedFixedDateW2ABinding,
    FinlandPlanInputOwnerKind,
    PlanUnavailable,
    Produced,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.actual_enacted_fixed_date_plan_verification import (
    FinlandActualEnactedFixedDatePlanVerificationAgreement,
    FinlandCheckedActualEnactedFixedDatePlan,
    verify_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.checked_transition_history_ingress import (
    FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
    FinlandCheckedTransitionHistoryIngressInput,
    FinlandCheckedTransitionOutcomeBodies,
    HistoryIngressProcessCheckpointExpectation,
    adapt_finland_checked_transitions_to_history_input,
)
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
)
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.statute import ReplayState
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionSealResult,
    TransitionApplied,
    seal_finland_structural_replace_transition_population,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
    ReplaceSuccessorInput,
    consume_finland_structural_replace_transition_outcomes,
)
from lawvm.substrate.roots import leaf_hash
from tests.test_fi_structural_replace_transition import (
    _RouteCapture,
    _capture_route,
    _farchive_available,
    _request_100,
    _root,
)

_K = TimelineHistoryInputSourceTerminalKind


def _snapshot(tree: IRNode) -> ImmutableIRStateSnapshot:
    return ImmutableIRStateSnapshot(exclusively_owned_root=tree)


@dataclass(slots=True)
class ProcessInstall:
    """One process-owned ``with_ir`` installation captured outside the graph."""

    pre_revision: int
    pre_root: str
    post_revision: int
    post_root: str


@dataclass(slots=True)
class IngressFrame:
    capture: _RouteCapture
    state: IRNode
    context: FinlandStructuralReplaceTransitionContext
    seal: FinlandStructuralReplaceTransitionSealResult | None
    consumer_result: (
        FinlandStructuralReplaceConsumerAccount
        | FinlandStructuralReplaceConsumerBlocked
        | None
    )
    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    ingress: FinlandCheckedTransitionHistoryIngressInput
    account: TimelineCheckedTransitionHistoryInputAccount


def build_route(
    *,
    amendment_id: str = "2026/87",
    parent_id: str = "2023/127",
    request: FinlandSourceFormulaOccurrenceRequest | None = None,
) -> tuple[_RouteCapture, tuple[ProcessInstall, ...]]:
    """Run the real route while recording every process installation."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    installs: list[ProcessInstall] = []
    original = ReplayState.with_ir

    def recorded(self: ReplayState, new_ir: IRNode, **kwargs: bool) -> ReplayState:
        before = _snapshot(self.ir).snapshot_root
        successor = original(self, new_ir, **kwargs)
        installs.append(
            ProcessInstall(
                pre_revision=self.revision,
                pre_root=before,
                post_revision=successor.revision,
                post_root=_snapshot(successor.ir).snapshot_root,
            )
        )
        return successor

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(ReplayState, "with_ir", recorded)
    try:
        capture = _capture_route(
            monkeypatch,
            amendment_id=amendment_id,
            parent_id=parent_id,
            request=request,
        )
    finally:
        monkeypatch.undo()
    return capture, tuple(installs)


def _bodies(
    capture: _RouteCapture,
    *,
    seal: FinlandStructuralReplaceTransitionSealResult,
    context: FinlandStructuralReplaceTransitionContext,
    result: FinlandStructuralReplaceConsumerAccount | FinlandStructuralReplaceConsumerBlocked,
    state: IRNode,
    member_effect_population: object | None = None,
) -> FinlandCheckedTransitionOutcomeBodies:
    return FinlandCheckedTransitionOutcomeBodies(
        transition_context=context,
        checked_population=seal.checked_population,
        attempt_population=seal.attempt_population,
        member_effect_population=(
            member_effect_population
            if member_effect_population is not None
            else capture.seal_kwargs["member_effect_population"]
        ),  # ty: ignore[invalid-argument-type]
        consumer_result=result,
        initial_snapshot=_snapshot(state),
        final_private_fold_snapshot=(
            None if seal.fold_state is None else _snapshot(seal.fold_state)
        ),
    )


def frame_from_capture(
    capture: _RouteCapture,
    installs: tuple[ProcessInstall, ...],
) -> IngressFrame:
    """Frame the real route with the process-captured checkpoint pairs."""

    context = capture.consumer_kwargs["transition_context"]
    state = capture.seal_kwargs["immediate_state"]
    matching = [row for row in installs if row.pre_root == context.before_state_root]
    assert len(matching) == 1, installs
    install = matching[0]
    checkpoint = HistoryIngressProcessCheckpointExpectation(
        pre_w2c_state_root=install.pre_root,
        pre_w2c_revision=install.pre_revision,
        post_w2c_state_root=install.post_root,
        post_w2c_revision=install.post_revision,
    )
    ingress = FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=capture.seal_kwargs["checked_handoff"],
        checked_plan=context.checked_plan,
        transition_bodies=_bodies(
            capture,
            seal=capture.seal_result,
            context=context,
            result=capture.consumer_result,
            state=state,
        ),
        checkpoint=checkpoint,
    )
    return IngressFrame(
        capture=capture,
        state=state,
        context=context,
        seal=capture.seal_result,
        consumer_result=capture.consumer_result,
        checked_handoff=capture.seal_kwargs["checked_handoff"],
        ingress=ingress,
        account=adapt_finland_checked_transitions_to_history_input(ingress),
    )


def reseal_frame(
    capture: _RouteCapture,
    state: IRNode,
    *,
    revision: int = 0,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan | None = None,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace | None = None,
    checkpoint: HistoryIngressProcessCheckpointExpectation | None = None,
) -> IngressFrame:
    """Reseal the checked plan on ``state`` and frame it.

    The default checkpoint is a synthetic-fixture convenience derived from
    this resealed result.  It does not independently qualify process capture;
    checkpoint tests pass both already-recorded process pairs explicitly.
    """

    handoff = checked_handoff or capture.seal_kwargs["checked_handoff"]
    population = handoff.account.source_population
    plan = checked_plan or capture.seal_kwargs["transition_context"].checked_plan
    context = FinlandStructuralReplaceTransitionContext(
        before_state_root=_root(state),
        initial_state_revision=revision,
        checked_plan=plan,
    )
    seal = seal_finland_structural_replace_transition_population(
        checked_handoff=handoff,
        member_effect_population=population,
        immediate_state=state,
        state_revision=revision,
        transition_context=context,
    )
    result = consume_finland_structural_replace_transition_outcomes(
        checked_population=seal.checked_population,
        checked_plan=plan,
        checked_handoff=handoff,
        attempt_population=seal.attempt_population,
        fold_state=seal.fold_state,
        expected_before_state_root=context.before_state_root,
        member_effect_population=population,
        live_witnesses=seal.live_witnesses,
        transition_context=context,
    )
    if checkpoint is None:
        post_root = context.before_state_root
        post_revision = revision
        if (
            type(result) is FinlandStructuralReplaceConsumerAccount
            and result.folded_state.snapshot_root != context.before_state_root
        ):
            post_root = result.folded_state.snapshot_root
            post_revision = revision + 1
        checkpoint = HistoryIngressProcessCheckpointExpectation(
            pre_w2c_state_root=context.before_state_root,
            pre_w2c_revision=revision,
            post_w2c_state_root=post_root,
            post_w2c_revision=post_revision,
        )
    ingress = FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=handoff,
        checked_plan=plan,
        transition_bodies=_bodies(
            capture,
            seal=seal,
            context=context,
            result=result,
            state=state,
            member_effect_population=population,
        ),
        checkpoint=checkpoint,
    )
    return IngressFrame(
        capture=capture,
        state=state,
        context=context,
        seal=seal,
        consumer_result=result,
        checked_handoff=handoff,
        ingress=ingress,
        account=adapt_finland_checked_transitions_to_history_input(ingress),
    )


def checked_plan_for(
    closed: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandCheckedActualEnactedFixedDatePlan:
    product = produce_finland_actual_enacted_fixed_date_plan(closed)
    agreement = verify_finland_actual_enacted_fixed_date_plan(
        closed_input=closed,
        product=product,
    )
    assert type(agreement) is FinlandActualEnactedFixedDatePlanVerificationAgreement, agreement
    return FinlandCheckedActualEnactedFixedDatePlan(
        closed_input=closed,
        product=product,
        agreement=agreement,
    )


def closed_with_extra_residual(
    closed: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandActualEnactedFixedDateClosedInput:
    residual = FinlandActualEnactedFixedDateClosureResidual(
        reason_code=FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
        witness_commitment_root=leaf_hash(
            "test.fi.history_ingress.extra_fact", {"witness": "synthetic"}
        ),
    )
    return FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=closed.w2a_binding,
        law_wide_effective_date=closed.law_wide_effective_date,
        fact_population_root=closed.fact_population_root,
        population_observations=closed.population_observations,
        relations=closed.relations,
        input_crosswalk=closed.input_crosswalk,
        residuals=(*closed.residuals, residual),
    )


def closed_with_synthetic_w2a_rows(
    closed: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandActualEnactedFixedDateClosedInput:
    """Add one non-positive member, one unreadable member slot, one residual."""

    binding = closed.w2a_binding
    synthetic_binding = FinlandActualEnactedFixedDateW2ABinding(
        checked_population_root=binding.checked_population_root,
        successful_population_root=binding.successful_population_root,
        account_root=binding.account_root,
        input_member_total=binding.input_member_total + 2,
        positive_terminal_total=binding.positive_terminal_total,
        non_positive_terminal_total=binding.non_positive_terminal_total + 2,
        upstream_residual_terminal_total=binding.upstream_residual_terminal_total + 1,
    )
    unreadable_root = leaf_hash("test.fi.history_ingress.unreadable_slot", {"slot": 1})
    rows = (
        FinlandActualEnactedFixedDateInputCrosswalkRow(
            input_ref=leaf_hash("test.fi.history_ingress.effect", {"member": 1}),
            owner_kind=FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER,
            owner_ref=leaf_hash("test.fi.history_ingress.owner", {"member": 1}),
            source_member_order=5,
        ),
        FinlandActualEnactedFixedDateInputCrosswalkRow(
            input_ref=unreadable_root,
            owner_kind=FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
            owner_ref=None,
            source_member_order=None,
        ),
        FinlandActualEnactedFixedDateInputCrosswalkRow(
            input_ref=leaf_hash("test.fi.history_ingress.residual", {"unit": 1}),
            owner_kind=FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL,
            owner_ref=None,
            source_member_order=None,
        ),
    )
    return FinlandActualEnactedFixedDateClosedInput.from_phase_a(
        w2a_binding=synthetic_binding,
        law_wide_effective_date=closed.law_wide_effective_date,
        fact_population_root=closed.fact_population_root,
        population_observations=closed.population_observations,
        relations=closed.relations,
        input_crosswalk=(*closed.input_crosswalk, *rows),
        residuals=(
            *closed.residuals,
            FinlandActualEnactedFixedDateClosureResidual(
                reason_code=FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                witness_commitment_root=unreadable_root,
            ),
        ),
    )


def plan_only_frame(
    capture: _RouteCapture,
    checked_plan: FinlandCheckedActualEnactedFixedDatePlan,
    *,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace | None = None,
) -> IngressFrame:
    """Frame a plan that produced no member: no W2C ran, the pair is unchanged."""

    state = capture.seal_kwargs["immediate_state"]
    context = FinlandStructuralReplaceTransitionContext(
        before_state_root=_root(state),
        initial_state_revision=0,
        checked_plan=checked_plan,
    )
    ingress = FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=checked_handoff or capture.seal_kwargs["checked_handoff"],
        checked_plan=checked_plan,
        transition_bodies=None,
        checkpoint=HistoryIngressProcessCheckpointExpectation(
            pre_w2c_state_root=_root(state),
            pre_w2c_revision=0,
            post_w2c_state_root=_root(state),
            post_w2c_revision=0,
        ),
    )
    return IngressFrame(
        capture=capture,
        state=state,
        context=context,
        seal=None,
        consumer_result=None,
        checked_handoff=ingress.checked_handoff,
        ingress=ingress,
        account=adapt_finland_checked_transitions_to_history_input(ingress),
    )


def without_section(tree: IRNode, label: str) -> IRNode:
    children = tuple(
        without_section(child, label)
        for child in tree.children
        if not (child.kind is IRNodeKind.SECTION and child.label == label)
    )
    return dataclasses.replace(tree, children=children)


def rerooted_base(tree: IRNode) -> IRNode:
    """The same base with one unrelated trailing section: every root changes."""

    extra = IRNode(
        kind=IRNodeKind.SECTION,
        label="999",
        text="",
        children=(IRNode(kind=IRNodeKind.CONTENT, label=None, text="unrelated"),),
    )
    return dataclasses.replace(tree, children=(*tree.children, extra))


def empty_body() -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, label=None, text="", children=())


def duplicate_payload_body(capture: _RouteCapture) -> IRNode:
    payload = capture.seal_result.population.computations[0].subject.payload_snapshot.to_ir_node()
    return IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(copy.deepcopy(payload), copy.deepcopy(payload)),
    )


def with_unavailable_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.structural_replace_transition as transition

    def unavailable(*_args: object, **_kwargs: object) -> object:
        raise ValueError("synthetic witnessed write unavailable")

    monkeypatch.setattr(transition, "replace_at_witnessed", unavailable)


def with_poisoned_write(monkeypatch: pytest.MonkeyPatch) -> None:
    import lawvm.finland.structural_replace_transition as transition

    original = cast(Callable[..., WriteOutcome], transition.replace_at_witnessed)

    def poisoned(*args: Any, **kwargs: Any) -> WriteOutcome:
        from lawvm.core.observed_write_audit import build_observed_write_audit

        write = original(*args, **kwargs)
        candidate = dataclasses.replace(write.tree, text="outside-target poison")
        return dataclasses.replace(
            write,
            tree=candidate,
            audit=build_observed_write_audit(
                cast(IRNode, args[0]),
                candidate,
                write.receipt,
            ),
        )

    monkeypatch.setattr(transition, "replace_at_witnessed", poisoned)


@pytest.fixture(scope="module")
def primary_route() -> tuple[_RouteCapture, tuple[ProcessInstall, ...]]:
    return build_route()


@pytest.fixture(scope="module")
def primary_frame(
    primary_route: tuple[_RouteCapture, tuple[ProcessInstall, ...]],
) -> IngressFrame:
    capture, installs = primary_route
    return frame_from_capture(capture, installs)


@pytest.fixture(scope="module")
def replication_frame() -> IngressFrame:
    capture, installs = build_route(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=_request_100(),
    )
    return frame_from_capture(capture, installs)


def _kinds(account: TimelineCheckedTransitionHistoryInputAccount) -> list[str]:
    return [
        terminal.source_terminal_kind.value
        for terminal in (*account.member_terminals, *account.account_residual_terminals)
    ]


def assert_conserved(frame: IngressFrame) -> None:
    account = frame.account
    binding = frame.ingress.checked_plan.closed_input.w2a_binding
    assert account.member_terminal_count == binding.input_member_total
    assert account.account_residual_terminal_count == (
        binding.upstream_residual_terminal_total
        + len(frame.ingress.checked_plan.closed_input.residuals)
        + 0
    )
    assert account.history_input_terminal_count == (
        account.member_terminal_count + account.account_residual_terminal_count
    )
    assert account.history_input_terminal_count == (
        account.committed_version_terminal_count
        + account.benign_no_write_terminal_count
        + account.proved_exclusion_terminal_count
        + account.unresolved_required_effect_terminal_count
        + account.invalid_or_unreadable_terminal_count
    )
    assert account.candidate_count == account.committed_version_terminal_count
    assert account.produced_timeline_occurrence_count == account.committed_version_terminal_count
    assert account.influence_count == account.unresolved_required_effect_terminal_count
    assert account.all_other_terminal_successor_count == 0
    assert account.invalid_or_unreadable_terminal_count == 0
    assert account.profile_id == FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID
    assert type(check_timeline_complete_history_input_account(account)) is (
        TimelineCompleteHistoryInputAgreement
    )


# --- real fixtures -----------------------------------------------------------------


def test_primary_fixture_adapts_two_applied_members_to_committed_terminals(
    primary_frame: IngressFrame,
) -> None:
    account = primary_frame.account
    assert _kinds(account) == ["replace_successor_input", "replace_successor_input"]
    assert account.committed_version_terminal_count == 2
    assert account.influence_count == 0
    seal = primary_frame.seal
    result = primary_frame.consumer_result
    assert seal is not None and type(result) is FinlandStructuralReplaceConsumerAccount
    pre_revision = primary_frame.context.initial_state_revision
    applied_before = 0
    for terminal, computation, disposition in zip(
        account.member_terminals,
        seal.population.computations,
        result.dispositions,
        strict=True,
    ):
        assert type(terminal) is TimelineCommittedVersionInput
        assert type(disposition) is ReplaceSuccessorInput
        assert type(computation.result) is TransitionApplied
        member = computation.subject.plan_member
        assert terminal.resolved_target_path == tuple(member.write_region.address.path)
        assert terminal.transition_instant == member.effective_date
        assert terminal.plan_member_ref == member.member_ref
        assert terminal.compiled_occurrence_root == computation.subject.compiled_occurrence.occurrence_id
        assert terminal.state_revision == pre_revision + applied_before
        assert terminal.state_revision == computation.result.outcome.state_revision
        applied_before += 1
        assert terminal.landed_section == disposition.landed_section
        assert terminal.landed_section == computation.subject.payload_snapshot
        assert terminal.checked_postcondition_root == disposition.checked_postcondition_root
        assert terminal.returned_afterstate_root == computation.result.outcome.after_state_root
        assert terminal.candidate_facts.effective == member.effective_date
        assert terminal.candidate_facts.operation_sequence == member.source_member_order
        assert terminal.affecting_work_id == "2026/87"
        assert terminal.affected_work_id == "2023/127"
    assert [
        t.resolved_target_path
        for t in account.member_terminals
        if type(t) is TimelineCommittedVersionInput
    ] == [
        (("section", "3"),),
        (("section", "4"),),
    ]
    assert primary_frame.ingress.checkpoint.post_w2c_revision == pre_revision + 1
    assert primary_frame.ingress.checkpoint.post_w2c_state_root == result.folded_state.snapshot_root
    assert_conserved(primary_frame)
    derivations = derive_committed_contribution_version_producers(account)
    assert len(derivations) == 2
    roots = account.source_account_roots
    assert roots is not None
    assert roots.checked_transition_root == seal.checked_population.checked_root
    assert roots.checked_disposition_root == result.account_root


def test_replication_fixture_adapts_one_committed_terminal(
    replication_frame: IngressFrame,
) -> None:
    account = replication_frame.account
    assert _kinds(account) == ["replace_successor_input"]
    terminal = account.member_terminals[0]
    assert type(terminal) is TimelineCommittedVersionInput
    assert terminal.resolved_target_path == (("section", "1"),)
    assert terminal.affecting_work_id == "2026/100"
    assert terminal.affected_work_id == "2024/716"
    assert terminal.state_revision == replication_frame.context.initial_state_revision
    assert_conserved(replication_frame)
    # Re-adapting the same frame is a pure function of the bodies.
    assert adapt_finland_checked_transitions_to_history_input(
        replication_frame.ingress
    ).history_input_account_root == account.history_input_account_root


# --- synthetic dispositions over the real checked plan ---------------------------


def test_benign_reseal_yields_benign_terminals_and_no_influence(
    primary_frame: IngressFrame,
) -> None:
    seal = primary_frame.seal
    assert seal is not None and seal.fold_state is not None
    frame = reseal_frame(primary_frame.capture, seal.fold_state, revision=2)
    assert _kinds(frame.account) == [
        "replace_benign_head_preserved",
        "replace_benign_head_preserved",
    ]
    for terminal in frame.account.member_terminals:
        assert type(terminal) is TimelineBenignNoWriteInput
        assert terminal.state_revision == 2
    assert frame.account.influence_count == 0
    assert frame.ingress.checkpoint.post_w2c_revision == 2
    assert_conserved(frame)


@pytest.mark.parametrize(
    ("shape", "expected_kind"),
    (
        ("rejected", _K.REPLACE_ATTEMPT_REJECTED),
        ("withheld", _K.REPLACE_ATTEMPT_WITHHELD),
        ("unavailable", _K.REPLACE_ATTEMPT_UNAVAILABLE),
        ("contradicted", _K.REPLACE_ATTEMPT_CONTRADICTED),
    ),
)
def test_each_negative_disposition_yields_one_unresolved_terminal_and_influence(
    primary_frame: IngressFrame,
    monkeypatch: pytest.MonkeyPatch,
    shape: str,
    expected_kind: TimelineHistoryInputSourceTerminalKind,
) -> None:
    capture = primary_frame.capture
    if shape == "rejected":
        state = empty_body()
    elif shape == "withheld":
        state = duplicate_payload_body(capture)
    else:
        state = primary_frame.state
        if shape == "unavailable":
            with_unavailable_write(monkeypatch)
        else:
            with_poisoned_write(monkeypatch)
    frame = reseal_frame(capture, state)
    monkeypatch.undo()
    assert type(frame.consumer_result) is FinlandStructuralReplaceConsumerBlocked
    first = frame.account.member_terminals[0]
    assert type(first) is TimelineRequiredEffectUnresolvedInput
    assert first.source_terminal_kind is expected_kind
    assert type(first.scope) is ExactInfluenceScope
    assert first.scope.write_region == (("section", "3"),)
    assert type(first.activation) is KnownEffectiveInstant
    assert first.activation.value == frame.context.checked_plan.closed_input.law_wide_effective_date
    unresolved = frame.consumer_result.dispositions[0].unresolved
    assert unresolved is not None
    assert first.upstream_unresolved_root == unresolved.unresolved_root
    assert first.reason_codes == unresolved.reason_codes
    assert frame.account.influence_count == frame.account.unresolved_required_effect_terminal_count
    assert frame.account.influence_count == len(frame.account.member_terminals)
    assert frame.ingress.checkpoint.post_w2c_state_root == frame.ingress.checkpoint.pre_w2c_state_root
    assert_conserved(frame)


def test_mixed_blocked_population_keeps_the_applied_member_and_one_influence(
    primary_frame: IngressFrame,
) -> None:
    frame = reseal_frame(primary_frame.capture, without_section(primary_frame.state, "4"))
    assert type(frame.consumer_result) is FinlandStructuralReplaceConsumerBlocked
    assert _kinds(frame.account) == ["replace_successor_input", "replace_attempt_rejected"]
    committed = frame.account.member_terminals[0]
    assert type(committed) is TimelineCommittedVersionInput
    assert committed.state_revision == 0
    assert frame.account.influence_count == 1
    # A privately applied member in a blocked population is not a process
    # installation: the process pair stays unchanged.
    assert frame.ingress.checkpoint.post_w2c_revision == frame.ingress.checkpoint.pre_w2c_revision
    assert frame.ingress.checkpoint.post_w2c_state_root == frame.ingress.checkpoint.pre_w2c_state_root
    assert_conserved(frame)


def test_coherently_rerooted_graph_adapts_to_a_distinct_consistent_account(
    primary_frame: IngressFrame,
) -> None:
    frame = reseal_frame(primary_frame.capture, rerooted_base(primary_frame.state))
    assert type(frame.consumer_result) is FinlandStructuralReplaceConsumerAccount
    assert _kinds(frame.account) == ["replace_successor_input", "replace_successor_input"]
    assert frame.account.history_input_account_root != primary_frame.account.history_input_account_root
    assert frame.account.contribution_occurrence_roots != (
        primary_frame.account.contribution_occurrence_roots
    )
    assert frame.ingress.checkpoint.pre_w2c_state_root != (
        primary_frame.ingress.checkpoint.pre_w2c_state_root
    )
    assert_conserved(frame)


# --- W2B-owned shapes: outer-blocked members, exclusions, synthetic W2A rows ------


def test_included_member_under_outer_unavailable_plan_is_member_owned_unresolved(
    primary_frame: IngressFrame,
) -> None:
    closed = closed_with_extra_residual(primary_frame.context.checked_plan.closed_input)
    checked_plan = checked_plan_for(closed)
    assert type(checked_plan.product) is PlanUnavailable
    frame = plan_only_frame(primary_frame.capture, checked_plan)
    assert _kinds(frame.account) == [
        "w2b_included_occurrence_without_produced_plan",
        "w2b_included_occurrence_without_produced_plan",
        "w2b_account_only_closure_residual",
    ]
    for terminal in frame.account.member_terminals:
        assert type(terminal) is TimelineRequiredEffectUnresolvedInput
        assert terminal.outer_result_reason == "closed_input_unavailable"
        assert terminal.plan_member_ref is None
        assert terminal.checked_transition_outcome_root is None
        assert terminal.compiled_occurrence_root is not None
        assert type(terminal.scope) is ExactInfluenceScope
        assert type(terminal.activation) is UnknownEffectiveInstant
    residual = frame.account.account_residual_terminals[0]
    assert type(residual) is TimelineRequiredEffectUnresolvedInput
    assert residual.reason_codes == ("extra_fact",)
    assert type(residual.scope) is UnknownInfluenceScope
    assert frame.account.influence_count == 3
    source_roots = frame.account.source_account_roots
    assert source_roots is not None
    assert source_roots.checked_transition_root is None
    assert_conserved(frame)


def test_profile_exclusion_yields_nonblocking_proved_exclusions(
    primary_frame: IngressFrame,
) -> None:
    from tests.test_fi_actual_enacted_fixed_date_plan import _close, _real_input, _request

    plan_input = _real_input(amendment_id="2026/87", parent_id="2023/127", request=_request())
    excluded = dataclasses.replace(
        plan_input,
        profile=dataclasses.replace(plan_input.profile, profile_id="coherent_other_history_domain"),
    )
    checked_plan = checked_plan_for(_close(excluded))
    assert type(checked_plan.product) is Produced
    assert checked_plan.product.plan.members == ()
    frame = plan_only_frame(
        primary_frame.capture,
        checked_plan,
        checked_handoff=plan_input.checked_handoff,
    )
    assert _kinds(frame.account) == ["excluded_history_domain", "excluded_history_domain"]
    for terminal in frame.account.member_terminals:
        assert type(terminal) is TimelineProvedExclusionInput
    assert frame.account.influence_count == 0
    assert frame.account.proved_exclusion_terminal_count == 2
    assert_conserved(frame)


def test_synthetic_w2a_rows_adapt_to_unknown_scope_terminals(
    primary_frame: IngressFrame,
) -> None:
    closed = closed_with_synthetic_w2a_rows(primary_frame.context.checked_plan.closed_input)
    checked_plan = checked_plan_for(closed)
    frame = plan_only_frame(primary_frame.capture, checked_plan)
    kinds = _kinds(frame.account)
    assert kinds == [
        "w2b_included_occurrence_without_produced_plan",
        "w2b_included_occurrence_without_produced_plan",
        "w2a_non_positive_member",
        "unreadable_non_positive_member_slot",
        "w2a_upstream_residual",
        "w2b_account_only_closure_residual",
    ]
    members = frame.account.member_terminals
    residuals = frame.account.account_residual_terminals
    non_positive = members[2]
    unreadable = members[3]
    upstream = residuals[0]
    closure = residuals[1]
    assert type(non_positive) is TimelineRequiredEffectUnresolvedInput
    assert type(unreadable) is TimelineRequiredEffectUnresolvedInput
    assert type(upstream) is TimelineRequiredEffectUnresolvedInput
    assert type(closure) is TimelineRequiredEffectUnresolvedInput
    for terminal in (non_positive, unreadable, upstream, closure):
        assert type(terminal.scope) is UnknownInfluenceScope
        assert type(terminal.activation) is UnknownEffectiveInstant
        assert terminal.compiled_occurrence_root is None
        assert terminal.affecting_work_id == "2026/87"
    assert non_positive.source_member_order == 5
    assert non_positive.input_owner_ref is not None
    assert unreadable.input_owner_ref is None
    assert closure.reason_codes == ("wrong_boundary_species",)
    assert closure.input_unit_ref == unreadable.input_unit_ref
    assert frame.account.member_terminal_count == 4
    assert frame.account.account_residual_terminal_count == 2
    assert_conserved(frame)


# --- refusals ----------------------------------------------------------------------


def test_adapter_refuses_missing_or_extra_transition_bodies(
    primary_frame: IngressFrame,
) -> None:
    ingress = primary_frame.ingress
    missing = FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=ingress.checked_handoff,
        checked_plan=ingress.checked_plan,
        transition_bodies=None,
        checkpoint=ingress.checkpoint,
    )
    with pytest.raises(ValueError, match="requires the checked W2C bodies"):
        adapt_finland_checked_transitions_to_history_input(missing)
    blocked_plan = checked_plan_for(
        closed_with_extra_residual(ingress.checked_plan.closed_input)
    )
    extra = FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=ingress.checked_handoff,
        checked_plan=blocked_plan,
        transition_bodies=ingress.transition_bodies,
        checkpoint=ingress.checkpoint,
    )
    with pytest.raises(ValueError, match="W2C bodies were supplied"):
        adapt_finland_checked_transitions_to_history_input(extra)
    with pytest.raises(TypeError):
        adapt_finland_checked_transitions_to_history_input(object())  # ty: ignore[invalid-argument-type]


def test_adapter_content_gate_refuses_a_tampered_landed_section(
    primary_frame: IngressFrame,
) -> None:
    result = primary_frame.consumer_result
    assert type(result) is FinlandStructuralReplaceConsumerAccount
    first = result.dispositions[0]
    assert type(first) is ReplaceSuccessorInput
    section = first.landed_section.to_ir_node()
    tampered_section = dataclasses.replace(
        section,
        children=(*section.children, IRNode(kind=IRNodeKind.CONTENT, label=None, text="smuggled")),
    )
    forged = copy.copy(first)
    object.__setattr__(forged, "landed_section", _snapshot(tampered_section))
    forged_result = copy.copy(result)
    object.__setattr__(forged_result, "dispositions", (forged, *result.dispositions[1:]))
    bodies = primary_frame.ingress.transition_bodies
    assert bodies is not None
    forged_bodies = copy.copy(bodies)
    object.__setattr__(forged_bodies, "consumer_result", forged_result)
    forged_ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(forged_ingress, "transition_bodies", forged_bodies)
    with pytest.raises(ValueError, match="detached landed section"):
        adapt_finland_checked_transitions_to_history_input(forged_ingress)


def test_process_checkpoint_expectation_rejects_incoherent_pairs(
    primary_frame: IngressFrame,
) -> None:
    checkpoint = primary_frame.ingress.checkpoint
    pre = checkpoint.pre_w2c_state_root
    post = checkpoint.post_w2c_state_root
    assert pre != post
    with pytest.raises(ValueError, match="increments the revision by one"):
        HistoryIngressProcessCheckpointExpectation(
            pre_w2c_state_root=pre,
            pre_w2c_revision=0,
            post_w2c_state_root=post,
            post_w2c_revision=2,
        )
    with pytest.raises(ValueError, match="unchanged process state root"):
        HistoryIngressProcessCheckpointExpectation(
            pre_w2c_state_root=pre,
            pre_w2c_revision=0,
            post_w2c_state_root=pre,
            post_w2c_revision=1,
        )
    with pytest.raises(ValueError):
        HistoryIngressProcessCheckpointExpectation(
            pre_w2c_state_root=pre,
            pre_w2c_revision=-1,
            post_w2c_state_root=pre,
            post_w2c_revision=-1,
        )
    with pytest.raises(ValueError):
        HistoryIngressProcessCheckpointExpectation(
            pre_w2c_state_root="root",
            pre_w2c_revision=0,
            post_w2c_state_root="root",
            post_w2c_revision=0,
        )
    assert checkpoint.replay_authorized is False
    assert checkpoint.authorizes_mutation is False
