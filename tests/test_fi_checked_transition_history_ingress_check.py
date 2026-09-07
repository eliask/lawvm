"""Finland receiving checker: FI-1..FI-6, the two revision domains, no-execution.

Every FI row has a freedom case (agreement on a real or resealed frame), a
rejection case (one mutation), and at least one guard-removal meta proving
the guard is live.  Frames are built by the adapter test module's helpers.
"""

import ast
import copy
import dataclasses
from pathlib import Path

import pytest

import lawvm.finland.checked_transition_history_ingress_check as ingress_check
from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCommittedVersionInput,
    TimelineHistoryInputSourceTerminalKind,
    TimelineRequiredEffectInfluenceAccount,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
)
from lawvm.finland.checked_transition_history_ingress import (
    FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID,
    FinlandCheckedTransitionHistoryIngressInput,
    HistoryIngressProcessCheckpointExpectation,
)
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandCheckedTransitionHistoryIngressAgreement,
    FinlandCheckedTransitionHistoryIngressCheckResult,
    FinlandCheckedTransitionHistoryIngressDisagreement,
    FinlandCheckedTransitionHistoryIngressDisagreementCode,
    check_finland_checked_transition_history_ingress,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    FinlandStructuralReplaceConsumerBlocked,
)
from tests.test_fi_checked_transition_history_ingress import (
    IngressFrame,
    ProcessInstall,
    _RouteCapture,
    build_route,
    checked_plan_for,
    closed_with_extra_residual,
    closed_with_synthetic_w2a_rows,
    frame_from_capture,
    plan_only_frame,
    rerooted_base,
    reseal_frame,
    without_section,
)

_C = FinlandCheckedTransitionHistoryIngressDisagreementCode
_K = TimelineHistoryInputSourceTerminalKind


@pytest.fixture(scope="module")
def primary_route() -> tuple[_RouteCapture, tuple[ProcessInstall, ...]]:
    return build_route()


@pytest.fixture(scope="module")
def primary_frame(
    primary_route: tuple[_RouteCapture, tuple[ProcessInstall, ...]],
) -> IngressFrame:
    capture, installs = primary_route
    return frame_from_capture(capture, installs)


def _check(frame: IngressFrame) -> FinlandCheckedTransitionHistoryIngressCheckResult:
    return check_finland_checked_transition_history_ingress(
        ingress=frame.ingress,
        account=frame.account,
    )


def _check_with(
    frame: IngressFrame,
    *,
    ingress: FinlandCheckedTransitionHistoryIngressInput | None = None,
    account: TimelineCheckedTransitionHistoryInputAccount | None = None,
) -> FinlandCheckedTransitionHistoryIngressCheckResult:
    return check_finland_checked_transition_history_ingress(
        ingress=ingress or frame.ingress,
        account=account or frame.account,
    )


def _assert_disagreement(
    result: FinlandCheckedTransitionHistoryIngressCheckResult,
    code: FinlandCheckedTransitionHistoryIngressDisagreementCode,
    path_prefix: str = "",
) -> FinlandCheckedTransitionHistoryIngressDisagreement:
    assert type(result) is FinlandCheckedTransitionHistoryIngressDisagreement, result
    assert result.code is code, result
    assert result.path.startswith(path_prefix), result
    return result


def _with_checkpoint(
    frame: IngressFrame,
    **overrides: object,
) -> FinlandCheckedTransitionHistoryIngressInput:
    checkpoint = frame.ingress.checkpoint
    values: dict[str, object] = {
        "pre_w2c_state_root": checkpoint.pre_w2c_state_root,
        "pre_w2c_revision": checkpoint.pre_w2c_revision,
        "post_w2c_state_root": checkpoint.post_w2c_state_root,
        "post_w2c_revision": checkpoint.post_w2c_revision,
    }
    values.update(overrides)
    return FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=frame.ingress.checked_handoff,
        checked_plan=frame.ingress.checked_plan,
        transition_bodies=frame.ingress.transition_bodies,
        checkpoint=HistoryIngressProcessCheckpointExpectation(**values),
    )


def _rebuilt_account(
    frame: IngressFrame,
    *,
    members: tuple[object, ...] | None = None,
    residuals: tuple[object, ...] | None = None,
) -> TimelineCheckedTransitionHistoryInputAccount:
    account = frame.account
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=account.profile_id,
        affecting_work_id=account.affecting_work_id,
        affected_work_id=account.affected_work_id,
        member_terminals=members if members is not None else account.member_terminals,  # ty: ignore[invalid-argument-type]
        account_residual_terminals=(
            residuals if residuals is not None else account.account_residual_terminals
        ),  # ty: ignore[invalid-argument-type]
        source_account_roots=account.source_account_roots,
    )


def _terminal_with(terminal: object, **overrides: object) -> object:
    """Rebuild a Core terminal through its constructor with overridden fields."""

    slots = tuple(name for name in type(terminal).__slots__ if not name.startswith("_"))  # ty: ignore[unresolved-attribute]
    derived = {
        "terminal_root",
        "landed_section_root",
        "contribution_occurrence_root",
        "candidate_facts",
    }
    values = {name: getattr(terminal, name) for name in slots if name not in derived}
    values.update(overrides)
    return type(terminal)(**values)


# --- freedom: agreements ----------------------------------------------------------


def test_checker_agrees_with_the_primary_frame_and_binds_every_root(
    primary_frame: IngressFrame,
) -> None:
    result = _check(primary_frame)
    assert type(result) is FinlandCheckedTransitionHistoryIngressAgreement
    ingress = primary_frame.ingress
    bodies = ingress.transition_bodies
    assert bodies is not None
    assert result.history_input_account_root == primary_frame.account.history_input_account_root
    assert result.checkpoint_expectation_root == ingress.checkpoint.expectation_root
    assert result.checked_input_account_root == ingress.checked_handoff.account.account_root
    assert result.checked_closure_root == ingress.checked_plan.closed_input.closed_input_root
    assert result.checked_transition_root == bodies.checked_population.checked_root
    assert type(bodies.consumer_result) is FinlandStructuralReplaceConsumerAccount
    assert result.checked_disposition_root == bodies.consumer_result.account_root
    assert result.committed_version_terminal_count == 2
    assert result.influence_count == 0
    assert result.replay_authorized is False


def test_checker_agrees_with_benign_blocked_mixed_outer_blocked_and_exclusion_frames(
    primary_frame: IngressFrame,
) -> None:
    seal = primary_frame.seal
    assert seal is not None and seal.fold_state is not None
    benign = reseal_frame(primary_frame.capture, seal.fold_state, revision=2)
    assert type(_check(benign)) is FinlandCheckedTransitionHistoryIngressAgreement
    mixed = reseal_frame(primary_frame.capture, without_section(primary_frame.state, "4"))
    assert type(mixed.consumer_result) is FinlandStructuralReplaceConsumerBlocked
    assert type(_check(mixed)) is FinlandCheckedTransitionHistoryIngressAgreement
    outer = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(closed_with_extra_residual(primary_frame.context.checked_plan.closed_input)),
    )
    outer_result = _check(outer)
    assert type(outer_result) is FinlandCheckedTransitionHistoryIngressAgreement
    assert outer_result.checked_transition_root is None
    assert outer_result.influence_count == 3


# --- FI-1 / FI-2 / FI-3: denominator, species, member joins -------------------------


def test_fi1_missing_duplicate_and_extra_terminals_disagree(
    primary_frame: IngressFrame,
) -> None:
    members = primary_frame.account.member_terminals
    missing = _rebuilt_account(primary_frame, members=members[:1])
    _assert_disagreement(_check_with(primary_frame, account=missing), _C.DENOMINATOR)
    stray_root = members[0].input_unit_ref[:-4] + "0000"
    stray = _terminal_with(
        members[0],
        input_unit_ref=stray_root,
        compiled_occurrence_root=stray_root,
    )
    extra = _rebuilt_account(primary_frame, members=(*members, stray))
    _assert_disagreement(_check_with(primary_frame, account=extra), _C.DENOMINATOR)
    outer = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(closed_with_extra_residual(primary_frame.context.checked_plan.closed_input)),
    )
    dropped_residual = _rebuilt_account(outer, residuals=())
    _assert_disagreement(_check_with(outer, account=dropped_residual), _C.DENOMINATOR)


def test_fi1_w2b_binding_totals_must_join_the_w2a_handoff(
    primary_frame: IngressFrame,
) -> None:
    synthetic = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(closed_with_synthetic_w2a_rows(primary_frame.context.checked_plan.closed_input)),
    )
    assert synthetic.account.member_terminal_count == 4
    _assert_disagreement(_check(synthetic), _C.JOIN, "checked_plan.closed_input.w2a_binding")


def test_fi2_included_occurrence_relabelled_as_outer_blocked_disagrees(
    primary_frame: IngressFrame,
) -> None:
    members = primary_frame.account.member_terminals
    committed = members[0]
    assert type(committed) is TimelineCommittedVersionInput
    # The Core grammar itself forbids an unknown scope for this kind ...
    with pytest.raises(ValueError):
        TimelineRequiredEffectUnresolvedInput(
            profile_id=committed.profile_id,
            source_terminal_kind=_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
            input_unit_ref=committed.input_unit_ref,
            input_owner_ref=committed.input_owner_ref,
            source_member_order=committed.source_member_order,
            affected_work_id=committed.affected_work_id,
            affecting_work_id=committed.affecting_work_id,
            compiled_occurrence_root=committed.compiled_occurrence_root,
            plan_member_ref=None,
            checked_transition_outcome_root=None,
            outer_result_reason="closed_input_unavailable",
            upstream_unresolved_root=committed.disposition_root,
            scope=UnknownInfluenceScope(),
            activation=UnknownEffectiveInstant(),
            reason_codes=("closed_input_unavailable",),
        )
    from lawvm.core.timeline_results import ExactInfluenceScope

    # ... and a coherent relabelling reaches the FI-1/FI-2 unit reconstruction.
    coherent = TimelineRequiredEffectUnresolvedInput(
        profile_id=committed.profile_id,
        source_terminal_kind=_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
        input_unit_ref=committed.input_unit_ref,
        input_owner_ref=committed.input_owner_ref,
        source_member_order=committed.source_member_order,
        affected_work_id=committed.affected_work_id,
        affecting_work_id=committed.affecting_work_id,
        compiled_occurrence_root=committed.compiled_occurrence_root,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        outer_result_reason="closed_input_unavailable",
        upstream_unresolved_root=committed.disposition_root,
        scope=ExactInfluenceScope(write_region=committed.resolved_target_path, dependency_paths=()),
        activation=UnknownEffectiveInstant(),
        reason_codes=("closed_input_unavailable",),
    )
    account = _rebuilt_account(primary_frame, members=(coherent, members[1]))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.DENOMINATOR)


def test_fi3_crossed_member_joins_and_wrong_outcome_disagree(
    primary_frame: IngressFrame,
) -> None:
    first, second = primary_frame.account.member_terminals
    assert type(first) is TimelineCommittedVersionInput
    assert type(second) is TimelineCommittedVersionInput
    crossed = _terminal_with(first, plan_member_ref=second.plan_member_ref)
    account = _rebuilt_account(primary_frame, members=(crossed, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN, "account.member_terminals[0]")
    wrong_outcome = _terminal_with(first, checked_transition_outcome_root=second.checked_transition_outcome_root)
    account = _rebuilt_account(primary_frame, members=(wrong_outcome, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN, "account.member_terminals[0]")
    wrong_instant = _terminal_with(first, transition_instant="2001-01-01")
    account = _rebuilt_account(primary_frame, members=(wrong_instant, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN)


def test_fi3_disposition_species_must_follow_the_transition_species(
    primary_frame: IngressFrame,
) -> None:
    bodies = primary_frame.ingress.transition_bodies
    assert bodies is not None
    result = bodies.consumer_result
    assert type(result) is FinlandStructuralReplaceConsumerAccount
    swapped = copy.copy(result)
    object.__setattr__(swapped, "dispositions", tuple(reversed(result.dispositions)))
    forged_bodies = copy.copy(bodies)
    object.__setattr__(forged_bodies, "consumer_result", swapped)
    ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(ingress, "transition_bodies", forged_bodies)
    disagreement = _check_with(primary_frame, ingress=ingress)
    assert type(disagreement) is FinlandCheckedTransitionHistoryIngressDisagreement
    assert disagreement.code in {_C.SUBCHECK, _C.JOIN}


# --- FI-4: two revision domains and process checkpoints ----------------------------


def test_fi4_private_final_revision_is_never_the_process_post_revision(
    primary_frame: IngressFrame,
) -> None:
    checkpoint = primary_frame.ingress.checkpoint
    # Two applied members: private final = pre + 2, process post = pre + 1.
    assert checkpoint.post_w2c_revision == checkpoint.pre_w2c_revision + 1
    with pytest.raises(ValueError, match="increments the revision by one"):
        _with_checkpoint(primary_frame, post_w2c_revision=checkpoint.pre_w2c_revision + 2)


@pytest.mark.parametrize(
    "mutation",
    ("stale_post", "future_pre", "swapped", "wrong_pre_root", "stale_post_root"),
)
def test_fi4_wrong_checkpoint_pairs_disagree(
    primary_frame: IngressFrame,
    mutation: str,
) -> None:
    checkpoint = primary_frame.ingress.checkpoint
    pre_root = checkpoint.pre_w2c_state_root
    post_root = checkpoint.post_w2c_state_root
    pre_revision = checkpoint.pre_w2c_revision
    if mutation == "stale_post":
        ingress = _with_checkpoint(
            primary_frame,
            post_w2c_state_root=pre_root,
            post_w2c_revision=pre_revision,
        )
    elif mutation == "future_pre":
        ingress = _with_checkpoint(
            primary_frame,
            pre_w2c_revision=pre_revision + 1,
            post_w2c_revision=pre_revision + 2,
        )
    elif mutation == "swapped":
        ingress = _with_checkpoint(
            primary_frame,
            pre_w2c_state_root=post_root,
            pre_w2c_revision=pre_revision + 1,
            post_w2c_state_root=pre_root,
            post_w2c_revision=pre_revision + 2,
        )
    elif mutation == "wrong_pre_root":
        ingress = _with_checkpoint(
            primary_frame,
            pre_w2c_state_root="sha256:" + "0" * 64,
        )
    else:
        ingress = _with_checkpoint(
            primary_frame,
            post_w2c_state_root="sha256:" + "1" * 64,
        )
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.CHECKPOINT, "checkpoint")


def test_fi4_coherently_rerooted_graph_disagrees_with_the_process_checkpoint(
    primary_frame: IngressFrame,
) -> None:
    rerooted = reseal_frame(primary_frame.capture, rerooted_base(primary_frame.state))
    assert type(_check(rerooted)) is FinlandCheckedTransitionHistoryIngressAgreement
    foreign = FinlandCheckedTransitionHistoryIngressInput(
        checked_handoff=rerooted.ingress.checked_handoff,
        checked_plan=rerooted.ingress.checked_plan,
        transition_bodies=rerooted.ingress.transition_bodies,
        checkpoint=primary_frame.ingress.checkpoint,
    )
    _assert_disagreement(_check_with(rerooted, ingress=foreign), _C.CHECKPOINT, "checkpoint.pre")


def test_fi4_blocked_population_installs_nothing_even_with_a_private_applied_member(
    primary_frame: IngressFrame,
) -> None:
    mixed = reseal_frame(primary_frame.capture, without_section(primary_frame.state, "4"))
    assert type(mixed.consumer_result) is FinlandStructuralReplaceConsumerBlocked
    applied = mixed.consumer_result.dispositions[0]
    assert applied.after_state_root != applied.before_state_root
    committed = mixed.account.member_terminals[0]
    assert type(committed) is TimelineCommittedVersionInput
    assert committed.state_revision == mixed.context.initial_state_revision
    assert type(_check(mixed)) is FinlandCheckedTransitionHistoryIngressAgreement
    installed = _with_checkpoint(
        mixed,
        post_w2c_state_root=applied.after_state_root,
        post_w2c_revision=mixed.context.initial_state_revision + 1,
    )
    _assert_disagreement(_check_with(mixed, ingress=installed), _C.CHECKPOINT, "checkpoint.post")


def test_fi4_private_pre_attempt_revision_must_equal_pre_plus_prior_applied(
    primary_frame: IngressFrame,
) -> None:
    first, second = primary_frame.account.member_terminals
    assert type(second) is TimelineCommittedVersionInput
    assert second.state_revision == primary_frame.context.initial_state_revision + 1
    wrong = _terminal_with(second, state_revision=primary_frame.context.initial_state_revision)
    account = _rebuilt_account(primary_frame, members=(first, wrong))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN)
    # A no-transition frame with a changed process pair disagrees too.
    outer = plan_only_frame(
        primary_frame.capture,
        checked_plan_for(closed_with_extra_residual(primary_frame.context.checked_plan.closed_input)),
    )
    changed = _with_checkpoint(
        outer,
        post_w2c_state_root=primary_frame.ingress.checkpoint.post_w2c_state_root,
        post_w2c_revision=1,
    )
    _assert_disagreement(_check_with(outer, ingress=changed), _C.CHECKPOINT, "checkpoint")


# --- FI-5: content sufficiency ---------------------------------------------------


def test_fi5_tampered_landed_content_and_afterstate_roots_disagree(
    primary_frame: IngressFrame,
) -> None:
    first, second = primary_frame.account.member_terminals
    assert type(first) is TimelineCommittedVersionInput
    section = first.landed_section.to_ir_node()
    smuggled = dataclasses.replace(
        section,
        children=(*section.children, IRNode(kind=IRNodeKind.CONTENT, label=None, text="smuggled")),
    )
    tampered = _terminal_with(
        first,
        landed_section=ImmutableIRStateSnapshot(exclusively_owned_root=smuggled),
    )
    account = _rebuilt_account(primary_frame, members=(tampered, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.CONTENT, "account.member_terminals[0].landed_section")
    assert type(second) is TimelineCommittedVersionInput
    wrong_after = _terminal_with(
        first,
        checked_postcondition_root=second.checked_postcondition_root,
        returned_afterstate_root=second.returned_afterstate_root,
    )
    account = _rebuilt_account(primary_frame, members=(wrong_after, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.CONTENT)
    wrong_path = _terminal_with(
        first,
        resolved_target_path=(("section", "4"),),
        landed_section=second.landed_section,
    )
    account = _rebuilt_account(primary_frame, members=(wrong_path, second))
    disagreement = _check_with(primary_frame, account=account)
    assert type(disagreement) is FinlandCheckedTransitionHistoryIngressDisagreement
    assert disagreement.code in {_C.CONTENT, _C.JOIN, _C.DENOMINATOR}


# --- FI-6: proofs, exclusions, influences ---------------------------------------


def test_fi6_benign_proof_root_and_negative_influences_are_joined(
    primary_frame: IngressFrame,
) -> None:
    seal = primary_frame.seal
    assert seal is not None and seal.fold_state is not None
    benign = reseal_frame(primary_frame.capture, seal.fold_state, revision=2)
    first, second = benign.account.member_terminals
    wrong_proof = _terminal_with(first, idempotence_account_root="sha256:" + "2" * 64)
    account = _rebuilt_account(benign, members=(wrong_proof, second))
    _assert_disagreement(_check_with(benign, account=account), _C.JOIN)
    mixed = reseal_frame(primary_frame.capture, without_section(primary_frame.state, "4"))
    committed, unresolved = mixed.account.member_terminals
    assert type(unresolved) is TimelineRequiredEffectUnresolvedInput
    orphaned = copy.copy(mixed.account)
    object.__setattr__(
        orphaned,
        "influence_account",
        TimelineRequiredEffectInfluenceAccount(
            affected_work_id=mixed.account.affected_work_id,
            influences=(),
        ),
    )
    _assert_disagreement(_check_with(mixed, account=orphaned), _C.INFLUENCE)
    with pytest.raises(ValueError, match="scope exactness"):
        # The Core grammar refuses an unknown scope for an attempt kind ...
        _terminal_with(unresolved, scope=UnknownInfluenceScope())
    from lawvm.core.timeline_results import ExactInfluenceScope

    moved_scope = _terminal_with(
        unresolved,
        scope=ExactInfluenceScope(write_region=(("section", "3"),), dependency_paths=()),
    )
    # ... and a coherent wrong write region reaches the FI-6 influence join.
    account = _rebuilt_account(mixed, members=(committed, moved_scope))
    _assert_disagreement(_check_with(mixed, account=account), _C.INFLUENCE, "account.member_terminals[1].scope")


# --- accepted subcheckers are joined to the exact subject ----------------------


def test_subchecker_results_are_bound_to_the_supplied_subjects(
    primary_frame: IngressFrame,
) -> None:
    plan = primary_frame.ingress.checked_plan
    forged_agreement = copy.copy(plan.agreement)
    object.__setattr__(forged_agreement, "account_root", "sha256:" + "3" * 64)
    forged_plan = copy.copy(plan)
    object.__setattr__(forged_plan, "agreement", forged_agreement)
    ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(ingress, "checked_plan", forged_plan)
    # A plan that no longer joins its own transition context is refused at the
    # context join; a coherently forged plan carried through the context
    # reaches the accepted W2B subchecker binding.
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.JOIN, "transition_bodies")
    bodies = ingress.transition_bodies
    assert bodies is not None
    forged_context = copy.copy(bodies.transition_context)
    object.__setattr__(forged_context, "checked_plan", forged_plan)
    forged_bodies = copy.copy(bodies)
    object.__setattr__(forged_bodies, "transition_context", forged_context)
    object.__setattr__(ingress, "transition_bodies", forged_bodies)
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.SUBCHECK, "checked_plan")
    handoff = primary_frame.ingress.checked_handoff
    forged_w2a = copy.copy(handoff.agreement)
    object.__setattr__(forged_w2a, "account_root", "sha256:" + "4" * 64)
    forged_handoff = copy.copy(handoff)
    object.__setattr__(forged_handoff, "agreement", forged_w2a)
    ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(ingress, "checked_handoff", forged_handoff)
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.SUBCHECK, "checked_handoff")


def test_source_account_roots_must_join_the_supplied_bodies(
    primary_frame: IngressFrame,
) -> None:
    roots = copy.copy(primary_frame.account.source_account_roots)
    object.__setattr__(roots, "checked_disposition_root", "sha256:" + "5" * 64)
    account = copy.copy(primary_frame.account)
    object.__setattr__(account, "source_account_roots", roots)
    _assert_disagreement(_check_with(primary_frame, account=account), _C.JOIN, "account.source_account_roots")
    _assert_disagreement(
        check_finland_checked_transition_history_ingress(
            ingress=primary_frame.ingress,
            account=object(),  # ty: ignore[invalid-argument-type]
        ),
        _C.SPECIES,
    )


# --- guard-removal metas ----------------------------------------------------------


def test_guard_removal_meta_checkpoint_join_is_live(
    primary_frame: IngressFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = _with_checkpoint(
        primary_frame,
        post_w2c_state_root=primary_frame.ingress.checkpoint.pre_w2c_state_root,
        post_w2c_revision=primary_frame.ingress.checkpoint.pre_w2c_revision,
    )
    _assert_disagreement(_check_with(primary_frame, ingress=stale), _C.CHECKPOINT)
    original = ingress_check._check_private_sequence_and_checkpoints

    def neutralized(ingress: object, bodies: object) -> object:
        return original(primary_frame.ingress, bodies)  # ty: ignore[invalid-argument-type]

    monkeypatch.setattr(ingress_check, "_check_private_sequence_and_checkpoints", neutralized)
    assert type(_check_with(primary_frame, ingress=stale)) is (
        FinlandCheckedTransitionHistoryIngressAgreement
    )


def test_guard_removal_meta_content_gate_is_live(
    primary_frame: IngressFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = primary_frame.account.member_terminals
    assert type(first) is TimelineCommittedVersionInput
    section = first.landed_section.to_ir_node()
    smuggled = dataclasses.replace(
        section,
        children=(*section.children, IRNode(kind=IRNodeKind.CONTENT, label=None, text="smuggled")),
    )
    tampered = _terminal_with(
        first,
        landed_section=ImmutableIRStateSnapshot(exclusively_owned_root=smuggled),
    )
    account = _rebuilt_account(primary_frame, members=(tampered, second))
    _assert_disagreement(_check_with(primary_frame, account=account), _C.CONTENT)
    monkeypatch.setattr(ingress_check, "_check_landed_content", lambda **_kwargs: None)
    assert type(_check_with(primary_frame, account=account)) is (
        FinlandCheckedTransitionHistoryIngressAgreement
    )


def test_guard_removal_meta_subcheck_join_is_live(
    primary_frame: IngressFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = primary_frame.ingress.checked_plan
    forged_agreement = copy.copy(plan.agreement)
    object.__setattr__(forged_agreement, "account_root", "sha256:" + "6" * 64)
    forged_plan = copy.copy(plan)
    object.__setattr__(forged_plan, "agreement", forged_agreement)
    ingress = copy.copy(primary_frame.ingress)
    object.__setattr__(ingress, "checked_plan", forged_plan)
    bodies = ingress.transition_bodies
    assert bodies is not None
    forged_context = copy.copy(bodies.transition_context)
    object.__setattr__(forged_context, "checked_plan", forged_plan)
    forged_bodies = copy.copy(bodies)
    object.__setattr__(forged_bodies, "transition_context", forged_context)
    object.__setattr__(ingress, "transition_bodies", forged_bodies)
    _assert_disagreement(_check_with(primary_frame, ingress=ingress), _C.SUBCHECK)
    monkeypatch.setattr(ingress_check, "_check_subchecks", lambda _ingress, _bodies: None)
    assert type(_check_with(primary_frame, ingress=ingress)) is (
        FinlandCheckedTransitionHistoryIngressAgreement
    )


# --- no-execution pins ---------------------------------------------------------------


_FORBIDDEN_NAMES = frozenset(
    {
        "compile_timelines_ex",
        "materialize_pit_ex",
        "materialize_pit",
        "TimelineMapWorkspace",
        "_replay_origin",
        "_seed_payload_descendants",
        "ProvisionVersion",
        "ProvisionWriteOrigin",
        "ResolvedOp",
        "LegalOperation",
        "lo_ops",
        "seal_finland_e2_shadow_history",
        "bind_finland_exact_prestate",
        "seal_finland_structural_replace_transition_population",
        "consume_finland_structural_replace_transition_outcomes",
        "replace_at_witnessed",
        "adapt_finland_amendment_member_effect_population",
        "produce_finland_actual_enacted_fixed_date_plan",
        "close_finland_actual_enacted_fixed_date_plan_input",
        "process_muutoslaki",
        "process_muutoslaki_resolved",
        "apply_resolved_op",
        "replace_at",
        "resolve_required",
        "resolve_finland_exact_legal_path",
        "with_ir",
        "parse_clause",
        "cast",
        "StrEnum",
        "Any",
        "getattr",
        "hasattr",
        "setattr",
        "delattr",
        "vars",
        "globals",
        "locals",
    }
)
_FORBIDDEN_MODULES = (
    "lawvm.core.timeline",
    "lawvm.core.timeline_occurrence",
    "lawvm.core.tree_ops",
    "lawvm.finland.process_pipeline",
    "lawvm.finland.e2_shadow_history",
    "lawvm.finland.ops",
    "lawvm.finland.replay_products",
    "lawvm.finland.compile_amendment",
    "lawvm.finland.johtolause",
)


@pytest.mark.parametrize(
    "filename",
    ("checked_transition_history_ingress.py", "checked_transition_history_ingress_check.py"),
)
def test_history_ingress_modules_do_not_execute_resolve_write_or_reflect(filename: str) -> None:
    path = Path("src/lawvm/finland") / filename
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for forbidden in _FORBIDDEN_MODULES:
                assert module != forbidden and not module.startswith(forbidden + "."), (path, module)
            for alias in node.names:
                assert alias.name not in _FORBIDDEN_NAMES, (path, alias.name)
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name not in _FORBIDDEN_MODULES, (path, alias.name)
        if isinstance(node, ast.Name):
            assert node.id not in _FORBIDDEN_NAMES, (path, node.id)
        if isinstance(node, ast.Attribute):
            assert node.attr not in _FORBIDDEN_NAMES, (path, node.attr)
            assert node.attr not in {"__dict__", "__dataclass_fields__", "__match_args__"}, path
    if filename.endswith("_check.py"):
        assert "adapt_finland_checked_transitions_to_history_input" not in path.read_text(encoding="utf-8")


def test_checker_profile_and_disagreement_vocabulary_are_closed() -> None:
    assert FINLAND_CHECKED_TRANSITION_HISTORY_INGRESS_PROFILE_ID.startswith("lawvm.fi.")
    assert {code.value for code in _C} == {
        "species",
        "subcheck",
        "denominator",
        "join",
        "checkpoint",
        "revision",
        "content",
        "influence",
    }
    with pytest.raises(TypeError):
        FinlandCheckedTransitionHistoryIngressDisagreement(code="join", path="x", detail="y")  # ty: ignore[invalid-argument-type]
