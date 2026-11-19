"""Independent checkers for Finland exact Replace idempotence evidence.

The live-witness relation is owned here rather than by E2 or the consumer.
Those phases only project an already-checked, phase-local witness into their
own observation/accounting surfaces.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from lawvm.core.canonical_intent import IntentKind
from lawvm.finland.exact_prestate_binding import (
    FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS,
)
from lawvm.finland.exact_replace_idempotence import (
    FINLAND_EXACT_REPLACE_IDEMPOTENCE_RULE_ID,
    FinlandExactReplaceEqualityRule,
    FinlandExactReplaceIdempotenceAccount,
    FinlandExactReplaceIdempotenceProposition,
    FinlandExactReplaceIdempotenceTerminal,
    FinlandExactReplaceTargetKind,
    _EXPECTED_HELPER,
    _ZERO_HASH,
    _require_hash,
)
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.core.ir import IRNode
    from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffect
    from lawvm.finland.exact_prestate_binding import (
        FinlandPlannedExactSectionReplaceSubject,
    )
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionLiveWitness,
        TransitionApplied,
        TransitionBenignNoWrite,
    )

_ACCOUNT_DOMAIN = "fi.exact_replace_idempotence_account.v2"
_PROPOSITION_DOMAIN = "fi.exact_replace_idempotence_proposition.v1"


def _path_json(path: tuple[tuple[str, str], ...]) -> list[list[str]]:
    return [[kind, label] for kind, label in path]


def _recompute_proposition_root(
    proposition: FinlandExactReplaceIdempotenceProposition,
) -> str:
    return leaf_hash(
        _PROPOSITION_DOMAIN,
        {
            "member_identity": proposition.member_identity,
            "source_expression_member_root": proposition.source_expression_member_root,
            "replace_action_root": proposition.replace_action_root,
            "payload_value_root": proposition.payload_value_root,
            "intent_kind": proposition.intent_kind.value,
            "target_kind": proposition.target_kind.value,
            "target_path": _path_json(proposition.target_path),
            "equality_rule": proposition.equality_rule.value,
            "rule_id": FINLAND_EXACT_REPLACE_IDEMPOTENCE_RULE_ID,
        },
    )


def recompute_finland_exact_replace_idempotence_root(
    account: FinlandExactReplaceIdempotenceAccount,
) -> str:
    """Recompute the account root without using the producer constructor."""

    if type(account) is not FinlandExactReplaceIdempotenceAccount:
        raise TypeError("idempotence account must be exactly typed")
    return leaf_hash(
        _ACCOUNT_DOMAIN,
        {
            "subject_root": account.subject_root,
            "transition_instant": account.transition_instant,
            "member_identity": account.member_identity,
            "member_effect_root": account.member_effect_root,
            "operation_identity": account.operation_identity,
            "replace_action_root": account.replace_action_root,
            "proposition_root": account.proposition.proposition_root,
            "admission_decision_root": account.admission_decision_root,
            "committed_prestate_root": account.committed_prestate_root,
            "before_state_root": account.before_state_root,
            "selected_candidate_root": account.selected_candidate_root,
            "selected_target_path": _path_json(account.selected_target_path),
            "selected_node_root": account.selected_node_root,
            "requested_payload_root": account.requested_payload_root,
            "observed_after_state_root": account.observed_after_state_root,
            "observed_candidate_selected_node_root": (account.observed_candidate_selected_node_root),
            "receipt_root": account.receipt_root,
            "audit_root": account.audit_root,
            "boundary_root": account.boundary_root,
            "receipt_op_id": account.receipt_op_id,
            "audit_op_id": account.audit_op_id,
            "witnessed_helper": account.witnessed_helper,
            "witnessed_action": account.witnessed_action,
            "audit_status": account.audit_status,
            "unexplained_boundary_path_count": account.unexplained_boundary_path_count,
            "terminal": account.terminal.value,
            "detail": account.detail,
            "rule_id": FINLAND_EXACT_REPLACE_IDEMPOTENCE_RULE_ID,
        },
    )


def check_finland_exact_replace_idempotence_proposition(
    proposition: FinlandExactReplaceIdempotenceProposition,
) -> None:
    """Check the typed Replace/NodeTarget/equality proposition independently."""

    if type(proposition) is not FinlandExactReplaceIdempotenceProposition:
        raise TypeError("idempotence proposition must be exactly typed")
    if proposition.intent_kind is not IntentKind.REPLACE:
        raise ValueError("idempotence proposition must name CanonicalIntent.Replace")
    if proposition.target_kind is not FinlandExactReplaceTargetKind.NODE_TARGET:
        raise ValueError("idempotence proposition must name a NodeTarget")
    for field_name, value in (
        ("member_identity", proposition.member_identity),
        ("source_expression_member_root", proposition.source_expression_member_root),
        ("replace_action_root", proposition.replace_action_root),
        ("payload_value_root", proposition.payload_value_root),
    ):
        _require_hash(value, f"proposition.{field_name}")
    if proposition.equality_rule is not FinlandExactReplaceEqualityRule.PAYLOAD_EQUALS_SELECTED_PRESTATE:
        raise ValueError("unsupported exact Replace equality rule")
    if proposition.proposition_root != _recompute_proposition_root(proposition):
        raise ValueError("idempotence proposition root does not recompute")


def check_finland_exact_replace_idempotence_account(
    account: FinlandExactReplaceIdempotenceAccount,
    *,
    subject: "FinlandPlannedExactSectionReplaceSubject | None" = None,
) -> None:
    """Check account integrity and, when supplied, its exact planned subject.

    Detached checking is subordinate integrity evidence. The production live
    proof supplies the externally joined subject and actual write bodies.
    """

    if type(account) is not FinlandExactReplaceIdempotenceAccount:
        raise TypeError("idempotence account must be exactly typed")
    _ = check_finland_exact_replace_idempotence_proposition(account.proposition)
    hash_fields = (
        ("subject_root", account.subject_root),
        ("member_identity", account.member_identity),
        ("member_effect_root", account.member_effect_root),
        ("operation_identity", account.operation_identity),
        ("replace_action_root", account.replace_action_root),
        ("admission_decision_root", account.admission_decision_root),
        ("committed_prestate_root", account.committed_prestate_root),
        ("before_state_root", account.before_state_root),
        ("selected_candidate_root", account.selected_candidate_root),
        ("selected_node_root", account.selected_node_root),
        ("requested_payload_root", account.requested_payload_root),
        ("observed_after_state_root", account.observed_after_state_root),
        (
            "observed_candidate_selected_node_root",
            account.observed_candidate_selected_node_root,
        ),
        ("receipt_root", account.receipt_root),
        ("audit_root", account.audit_root),
        ("boundary_root", account.boundary_root),
    )
    for field_name, value in hash_fields:
        _require_hash(value, field_name)
    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandActualEnactedFixedDateClosedInput,
    )

    FinlandActualEnactedFixedDateClosedInput.require_date(account.transition_instant)
    if subject is not None:
        from lawvm.core.canonical_intent import NodeTarget
        from lawvm.finland.amendment_member_effect import _replace_action_root

        source_address = subject.compiled_occurrence.source.payload_binding_observation.operation_address
        if account.subject_root != subject.subject_root:
            raise ValueError("idempotence account does not join the planned subject")
        if account.transition_instant != subject.transition_instant:
            raise ValueError("idempotence account does not join the planned instant")
        if account.replace_action_root != subject.construction.replace_action_root:
            raise ValueError("idempotence account does not join the planned Replace action")
        if account.selected_target_path != subject.target.address.path:
            raise ValueError("selected node path does not join the planned Replace target")
        if account.proposition.target_path != source_address.path:
            raise ValueError("idempotence proposition does not join the bare source selector")
        source_action_root = _replace_action_root(
            intent=replace(subject.construction.replace_value, target=NodeTarget(address=source_address)),
            payload_value_root=subject.payload_value_root,
        )
        if account.proposition.replace_action_root != source_action_root:
            raise ValueError("idempotence proposition does not join the source Replace action")
    else:
        if account.proposition.replace_action_root != account.replace_action_root:
            raise ValueError("idempotence proposition does not join the Replace action")
        if account.selected_target_path != account.proposition.target_path:
            raise ValueError("selected node path does not join the Replace target")
    if account.proposition.member_identity != account.member_identity:
        raise ValueError("idempotence proposition does not join the member")
    if account.proposition.payload_value_root != account.requested_payload_root:
        raise ValueError("idempotence proposition does not join the payload")
    _require_hash(account.account_root, "account_root")
    if account.committed_prestate_root != account.before_state_root:
        raise ValueError("idempotence account does not join committed prestate")
    if account.receipt_op_id != account.member_identity:
        raise ValueError("idempotence receipt was not produced for this member")
    if account.audit_op_id != account.receipt_op_id:
        raise ValueError("idempotence audit does not join the witnessed receipt")
    if account.witnessed_helper != _EXPECTED_HELPER:
        raise ValueError("idempotence account names a different write primitive")
    if account.witnessed_action != "replace":
        raise ValueError("idempotence account does not name a Replace write")
    if account.audit_status not in {"clean", "qualified"}:
        raise ValueError("idempotence account requires a non-violation audit")
    if account.unexplained_boundary_path_count != 0:
        raise ValueError("idempotence account retains unexplained boundary paths")

    if account.terminal is FinlandExactReplaceIdempotenceTerminal.PROVED:
        if account.before_state_root != account.observed_after_state_root:
            raise ValueError("proved idempotence requires unchanged committed state")
        if account.requested_payload_root != account.selected_node_root:
            raise ValueError("requested payload differs from exact selected prestate")
        if account.observed_candidate_selected_node_root != account.selected_node_root:
            raise ValueError("observed candidate selected node differs from prestate")
        if account.requested_payload_root != account.observed_candidate_selected_node_root:
            raise ValueError("observed selected node does not equal requested payload")
    elif account.terminal is not FinlandExactReplaceIdempotenceTerminal.REJECTED:
        raise ValueError("unknown idempotence terminal")

    if account.authorizes_mutation or account.replay_authorized:
        raise ValueError("idempotence account must remain nonauthorizing")
    if account.grants_execution_permit:
        raise ValueError("idempotence account must not grant execution permits")
    if recompute_finland_exact_replace_idempotence_root(account) != account.account_root:
        raise ValueError("idempotence account root does not recompute")


def _kind_label(node: "IRNode") -> tuple[str, str]:
    from lawvm.core.semantic_types import IRNodeKind

    if type(node.kind) is not IRNodeKind:
        raise TypeError("exact legal-path node kind must be exactly IRNodeKind")
    kind = node.kind.value
    label = node.label
    if type(label) is not str:
        if label is not None:
            raise TypeError("exact legal-path node label must be str or None")
        label = ""
    return kind, label


def resolve_finland_exact_legal_path(
    tree: "IRNode",
    path: tuple[tuple[str, str], ...],
) -> "IRNode":
    """Resolve one legal path through transparent publisher wrappers.

    Wrapper descent is a storage projection only.  More than one visible
    match is ambiguity, never a reason to use child order as a resolver.
    """

    from lawvm.core.ir import IRNode

    if type(tree) is not IRNode:
        raise TypeError("exact legal-path root must be exactly IRNode")
    if type(path) is not tuple or not path:
        raise ValueError("exact legal path must be a non-empty path")

    def visible_children(node: IRNode, wanted: tuple[str, str]) -> list[IRNode]:
        matches: list[IRNode] = []
        for child in node.children:
            child_key = _kind_label(child)
            if child_key == wanted:
                matches.append(child)
            elif (
                child_key[0]
                in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS
            ):
                matches.extend(visible_children(child, wanted))
        return matches

    current: list[IRNode] = [tree]
    for step in path:
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
            or not step[0].strip()
            or not step[1].strip()
        ):
            raise ValueError("exact legal path contains a non-canonical step")
        next_nodes: list[IRNode] = []
        for node in current:
            next_nodes.extend(visible_children(node, step))
        if len(next_nodes) != 1:
            raise ValueError(
                "exact legal path must resolve to exactly one node; "
                f"step={step!r} matches={len(next_nodes)}"
            )
        current = next_nodes
    return current[0]


def check_finland_exact_replace_live_witness(
    *,
    subject: "FinlandPlannedExactSectionReplaceSubject",
    member: "FinlandAmendmentMemberEffect",
    result: "TransitionApplied | TransitionBenignNoWrite",
    before_tree: "IRNode | None",
    after_tree: "IRNode | None",
    live_witness: "FinlandStructuralReplaceTransitionLiveWitness | None",
) -> tuple["IRNode", "IRNode"]:
    """Check the complete phase-local live relation for a foldable Replace.

    This is evidence validation, not a permit.  It requires the exact live
    snapshots and actual receipt/audit/boundary bodies, then recomputes the
    source payload, path, state, and body joins.  E2 and the consumer may use
    the returned nodes only for their local projections.
    """

    from lawvm.core.canonical_intent import NodeTarget
    from lawvm.core.ir import IRNode
    from lawvm.core.mutation_boundary import (
        MutationBoundaryReport,
        build_mutation_boundary_report,
    )
    from lawvm.core.observed_write_audit import (
        ObservedWriteAudit,
        build_observed_write_audit,
    )
    from lawvm.core.promotion_chain_carriers.state_snapshot import (
        ImmutableIRStateSnapshot,
    )
    from lawvm.core.tree_ops import resolve_required
    from lawvm.core.write_receipt import WriteReceipt
    from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffect
    from lawvm.finland.exact_prestate_binding import snapshot_native_mutation_path
    from lawvm.finland.exact_prestate_binding import (
        FinlandPlannedExactSectionReplaceSubject,
    )
    from lawvm.finland.exact_prestate_binding_check import (
        check_finland_exact_prestate_binding,
    )
    from lawvm.finland.exact_node_replace_seal_adapter import (
        FinlandExactNodeReplacePostconditionKind,
        attrs_inclusive_payload_value_root,
        check_finland_exact_node_replace_checked_postcondition,
        require_checked_exact_node_replace_for_applied_seal,
        require_checked_exact_node_replace_for_no_write_seal,
    )
    from lawvm.finland.structural_replace_transition import (
        FinlandStructuralReplaceTransitionLiveWitness,
        TransitionApplied,
        TransitionBenignNoWrite,
        structural_replace_audit_root,
        structural_replace_boundary_root,
        structural_replace_receipt_root,
    )
    from lawvm.finland.structural_replace_transition_check import (
        check_finland_structural_replace_outcome_against_attempt,
    )

    if type(member) is not FinlandAmendmentMemberEffect:
        raise TypeError("live-witness member must be exactly FinlandAmendmentMemberEffect")
    if type(subject) is not FinlandPlannedExactSectionReplaceSubject:
        raise TypeError("live-witness subject must be exactly typed")
    if type(result) not in {TransitionApplied, TransitionBenignNoWrite}:
        raise TypeError("live-witness result must be one positive transition species")
    outcome = result.outcome
    if type(live_witness) is not FinlandStructuralReplaceTransitionLiveWitness:
        raise ValueError("foldable outcome requires its exact live witness")
    for field_name, body, expected_type in (
        ("receipt", live_witness.receipt, WriteReceipt),
        ("audit", live_witness.audit, ObservedWriteAudit),
        ("boundary", live_witness.boundary, MutationBoundaryReport),
    ):
        if type(body) is not expected_type:
            raise TypeError(
                f"live witness {field_name} must be exactly {expected_type.__name__}"
            )
    if before_tree is None or after_tree is None:
        raise ValueError("foldable outcome requires before and after IR trees")
    if type(before_tree) is not IRNode or type(after_tree) is not IRNode:
        raise TypeError("live-witness before/after trees must be exactly IRNode")
    if outcome.subject != subject or live_witness.subject != subject:
        raise ValueError("live witness does not join the exact planned subject")
    if outcome.transition_instant != subject.transition_instant:
        raise ValueError("live witness outcome does not join the planned instant")
    attempt = live_witness.attempt
    _ = check_finland_structural_replace_outcome_against_attempt(
        member=member,
        outcome=outcome,
        attempt=attempt,
        affected_work_id=attempt.binding.affected_work_id,
        live_witness=live_witness,
    )
    if live_witness.attempt_order != outcome.attempt_order:
        raise ValueError("live witness order does not join outcome")
    if live_witness.member_identity != member.member_identity:
        raise ValueError("live witness member does not join effect")
    if live_witness.member_effect_root != member.effect_root:
        raise ValueError("live witness effect root does not join member")
    if live_witness.operation_identity != outcome.operation_identity:
        raise ValueError("live witness operation does not join outcome")
    if live_witness.transaction_identity != outcome.transaction_identity:
        raise ValueError("live witness transaction does not join outcome")
    legal_path = outcome.resolved_target_path
    if legal_path is None or live_witness.canonical_legal_path != legal_path:
        raise ValueError("foldable outcome requires the exact canonical legal path")
    declared_target = tuple(subject.target.address.path)
    if (
        legal_path != declared_target
        or outcome.declared_target_path != declared_target
        or live_witness.attempt.binding.declared_target_path != declared_target
    ):
        raise ValueError(
            "foldable outcome canonical address does not equal declared target"
        )

    before_live = live_witness.before_snapshot.to_ir_node()
    after_live = live_witness.after_snapshot.to_ir_node()
    passed_before = ImmutableIRStateSnapshot(exclusively_owned_root=before_tree)
    passed_after = ImmutableIRStateSnapshot(exclusively_owned_root=after_tree)
    if passed_before.snapshot_root != live_witness.before_snapshot.snapshot_root:
        raise ValueError("before IR tree does not join live witness snapshot")
    if passed_after.snapshot_root != live_witness.after_snapshot.snapshot_root:
        raise ValueError("after IR tree does not join live witness snapshot")
    if live_witness.before_snapshot.snapshot_root != outcome.before_state_root:
        raise ValueError("before snapshot root does not join outcome")
    if live_witness.after_snapshot.snapshot_root != outcome.after_state_root:
        raise ValueError("after snapshot root does not join outcome")
    if outcome.before_node_count != live_witness.before_snapshot.node_count:
        raise ValueError("before node count does not join live snapshot")
    if outcome.after_node_count != live_witness.after_snapshot.node_count:
        raise ValueError("after node count does not join live snapshot")

    binding = attempt.binding
    _ = check_finland_exact_prestate_binding(
        binding,
        prestate_snapshot=live_witness.before_snapshot,
        planning_envelope=binding.planning_envelope,
    )

    if outcome.audit_status != live_witness.audit.audit_status:
        raise ValueError("outcome audit status does not join the live audit")
    if outcome.unexplained_boundary_path_count != len(
        live_witness.boundary.unexplained_changed_paths
    ):
        raise ValueError("outcome boundary count does not join the live boundary")

    before_node = resolve_finland_exact_legal_path(before_live, legal_path)
    after_node = resolve_finland_exact_legal_path(after_live, legal_path)
    resolve_required(before_live, live_witness.native_mutation_path)
    resolve_required(after_live, live_witness.native_mutation_path)
    payload = subject.payload_snapshot.to_ir_node()
    payload_root = subject.payload_value_root
    replace_action_root = subject.construction.replace_action_root
    if attrs_inclusive_payload_value_root(payload) != payload_root:
        raise ValueError("planned payload snapshot commitment does not recompute")
    if member.payload_value_root != payload_root:
        raise ValueError("member payload does not join the planned construction")
    if live_witness.selected_candidate_root == _ZERO_HASH:
        raise ValueError("foldable outcome requires a selected candidate root")
    if attrs_inclusive_payload_value_root(after_node) != payload_root:
        raise ValueError("after node does not join the source-owned payload root")
    proposition = member.idempotence_proposition
    intent = member.replace_intent
    if proposition is None or intent is None:
        raise ValueError("foldable outcome requires the member-owned Replace proposition")
    if proposition.member_identity != member.member_identity:
        raise ValueError("Replace proposition does not join the source member")
    if proposition.source_expression_member_root != member.source_expression_member_root:
        raise ValueError("Replace proposition does not join the source member root")
    if proposition.replace_action_root != member.replace_action_root:
        raise ValueError("Replace proposition does not join the source action")
    if proposition.payload_value_root != member.payload_value_root:
        raise ValueError("Replace proposition does not join the source payload")
    if type(intent.target) is not NodeTarget:
        raise ValueError("foldable outcome member target is not a NodeTarget")
    if intent.target.address != subject.compiled_occurrence.source.payload_binding_observation.operation_address:
        raise ValueError("foldable outcome member does not join the bare source selector")
    if proposition.target_path != intent.target.address.path:
        raise ValueError("Replace proposition does not join the source target")
    selected_candidate = binding.selected_candidate
    if selected_candidate is None:
        raise ValueError("foldable attempt requires a selected exact candidate")
    if live_witness.selected_candidate_root != selected_candidate.candidate_root:
        raise ValueError("live witness selected candidate does not join exact binding")
    if live_witness.canonical_legal_path != selected_candidate.resolved_path:
        raise ValueError("live witness legal path does not join selected candidate")
    if selected_candidate.resolved_path is None:
        raise ValueError("foldable attempt selected candidate lacks legal path")
    if (
        selected_candidate.resolved_path != declared_target
        or selected_candidate.declared_target_path != declared_target
    ):
        raise ValueError(
            "selected candidate canonical address does not join the planned target"
        )
    expected_native_path = snapshot_native_mutation_path(
        selected_candidate.snapshot_local_coordinate,
        legal_path=selected_candidate.resolved_path,
    ).native_path
    if live_witness.native_mutation_path != expected_native_path:
        raise ValueError("live witness native path does not join selected candidate")
    selected_before_node = resolve_required(before_live, expected_native_path)
    selected_before_snapshot = ImmutableIRStateSnapshot(
        exclusively_owned_root=selected_before_node
    )
    if selected_before_snapshot.snapshot_root != selected_candidate.target_subtree_root:
        raise ValueError("selected candidate subtree does not join live prestate")

    account = outcome.idempotence_account
    if account != attempt.idempotence_account:
        raise ValueError("outcome idempotence account does not join typed attempt")
    if (
        type(result) is TransitionApplied and account is not None
    ):
        raise ValueError("applied outcome cannot carry an idempotence account")
    if type(result) is TransitionBenignNoWrite:
        if account is None:
            raise ValueError("no-write outcome requires its idempotence account")
        _ = check_finland_exact_replace_idempotence_account(
            account,
            subject=subject,
        )
        if account.member_identity != member.member_identity:
            raise ValueError("idempotence account does not join source member")
        if account.member_effect_root != member.effect_root:
            raise ValueError("idempotence account does not join source effect")
        if account.operation_identity != outcome.operation_identity:
            raise ValueError("idempotence account does not join operation")
        if account.admission_decision_root != outcome.admission_decision_root:
            raise ValueError("idempotence account does not join admission")
        if account.selected_candidate_root != live_witness.selected_candidate_root:
            raise ValueError("idempotence account does not join selected candidate")
        if account.selected_target_path != legal_path:
            raise ValueError("idempotence account does not join legal target")
        if account.replace_action_root != replace_action_root:
            raise ValueError("idempotence account does not join Replace action")
        if account.proposition != proposition:
            raise ValueError("idempotence account does not join source proposition")
        if account.committed_prestate_root != live_witness.before_snapshot.snapshot_root:
            raise ValueError("idempotence account does not join committed prestate")
        if account.before_state_root != outcome.before_state_root:
            raise ValueError("idempotence account does not join before state")
        if account.observed_after_state_root != outcome.after_state_root:
            raise ValueError("idempotence account does not join after state")
        if account.receipt_root != outcome.receipt_root:
            raise ValueError("idempotence account does not join receipt root")
        if account.audit_root != outcome.audit_root:
            raise ValueError("idempotence account does not join audit root")
        if account.boundary_root != outcome.boundary_root:
            raise ValueError("idempotence account does not join boundary root")
        if account.audit_status != outcome.audit_status:
            raise ValueError("idempotence account does not join audit status")
        if account.unexplained_boundary_path_count != outcome.unexplained_boundary_path_count:
            raise ValueError("idempotence account does not join boundary count")
        if account.selected_node_root != attrs_inclusive_payload_value_root(before_node):
            raise ValueError("idempotence account does not join before node")
        if account.requested_payload_root != payload_root:
            raise ValueError("idempotence account does not join requested payload")
        if account.observed_candidate_selected_node_root != attrs_inclusive_payload_value_root(after_node):
            raise ValueError("idempotence account does not join after node")
        if account.before_state_root != live_witness.before_snapshot.snapshot_root:
            raise ValueError("idempotence account does not join before snapshot")
        if account.observed_after_state_root != live_witness.after_snapshot.snapshot_root:
            raise ValueError("idempotence account does not join after snapshot")

    if live_witness.receipt.helper != _EXPECTED_HELPER:
        raise ValueError("live witness uses a different Replace write helper")
    if type(result) is TransitionApplied:
        validator_postcondition = require_checked_exact_node_replace_for_applied_seal(
            subject=subject,
            operation_id=member.member_identity,
            subject_path=live_witness.native_mutation_path,
            subject_coordinate=selected_candidate.snapshot_local_coordinate,
            payload_value_root=payload_root,
            replace_action_root=replace_action_root,
            before_state_root=live_witness.before_snapshot.snapshot_root,
            after_state_root=live_witness.after_snapshot.snapshot_root,
            before_tree=before_live,
            after_tree=after_live,
            receipt=live_witness.receipt,
            audit=live_witness.audit,
            population_complete=(
                not live_witness.boundary.unexplained_changed_paths
                and live_witness.audit.audit_status != "violation"
            ),
            witness_helper=_EXPECTED_HELPER,
        )
        checked_postcondition = (
            check_finland_exact_node_replace_checked_postcondition(
                postcondition=validator_postcondition,
                kind=FinlandExactNodeReplacePostconditionKind.APPLIED,
                subject=subject,
                operation_id=member.member_identity,
                subject_path=live_witness.native_mutation_path,
                subject_coordinate=selected_candidate.snapshot_local_coordinate,
                payload_value_root=payload_root,
                replace_action_root=replace_action_root,
                before_state_root=live_witness.before_snapshot.snapshot_root,
                after_state_root=live_witness.after_snapshot.snapshot_root,
                before_tree=before_live,
                after_tree=after_live,
                receipt=live_witness.receipt,
                audit=live_witness.audit,
                population_complete=(
                    not live_witness.boundary.unexplained_changed_paths
                    and live_witness.audit.audit_status != "violation"
                ),
                witness_helper=_EXPECTED_HELPER,
            )
        )
    else:
        validator_postcondition = (
            require_checked_exact_node_replace_for_no_write_seal(
                subject=subject,
                operation_id=member.member_identity,
                subject_path=live_witness.native_mutation_path,
                subject_coordinate=selected_candidate.snapshot_local_coordinate,
                payload_value_root=payload_root,
                replace_action_root=replace_action_root,
                before_state_root=live_witness.before_snapshot.snapshot_root,
                after_state_root=live_witness.after_snapshot.snapshot_root,
                before_tree=before_live,
                after_tree=after_live,
                receipt=live_witness.receipt,
                audit=live_witness.audit,
                population_complete=(
                    not live_witness.boundary.unexplained_changed_paths
                    and live_witness.audit.audit_status != "violation"
                ),
                witness_helper=_EXPECTED_HELPER,
            )
        )
        checked_postcondition = (
            check_finland_exact_node_replace_checked_postcondition(
                postcondition=validator_postcondition,
                kind=FinlandExactNodeReplacePostconditionKind.BENIGN_NO_WRITE,
                subject=subject,
                operation_id=member.member_identity,
                subject_path=live_witness.native_mutation_path,
                subject_coordinate=selected_candidate.snapshot_local_coordinate,
                payload_value_root=payload_root,
                replace_action_root=replace_action_root,
                before_state_root=live_witness.before_snapshot.snapshot_root,
                after_state_root=live_witness.after_snapshot.snapshot_root,
                before_tree=before_live,
                after_tree=after_live,
                receipt=live_witness.receipt,
                audit=live_witness.audit,
                population_complete=(
                    not live_witness.boundary.unexplained_changed_paths
                    and live_witness.audit.audit_status != "violation"
                ),
                witness_helper=_EXPECTED_HELPER,
            )
        )
    if checked_postcondition != live_witness.exact_node_replace_postcondition:
        raise ValueError(
            "fresh exact-node postcondition does not bind the live witness"
        )
    if (
        outcome.exact_node_replace_postcondition_root
        != checked_postcondition.postcondition_root
    ):
        raise ValueError(
            "fresh exact-node postcondition does not bind the outcome commitment"
        )
    if type(result) is TransitionBenignNoWrite:
        if attrs_inclusive_payload_value_root(before_node) != payload_root:
            raise ValueError("no-write before node does not equal member payload")
        if outcome.before_state_root != outcome.after_state_root:
            raise ValueError("no-write outcome state changed")

    receipt = live_witness.receipt
    audit = live_witness.audit
    boundary = live_witness.boundary
    if receipt.op_id != member.member_identity:
        raise ValueError("receipt body does not join member")
    if receipt.bound_target_path != live_witness.native_mutation_path:
        raise ValueError("receipt bound path does not join native witness")
    landed_path = receipt.landed_primary_path
    native_path = live_witness.native_mutation_path
    if landed_path != native_path and (
        landed_path is None or landed_path[: len(native_path)] != native_path
    ):
        raise ValueError("receipt landed path does not join native witness")
    if structural_replace_receipt_root(receipt) != outcome.receipt_root:
        raise ValueError("receipt body does not recompute outcome receipt root")
    if structural_replace_audit_root(audit) != outcome.audit_root:
        raise ValueError("audit body does not recompute outcome audit root")
    if structural_replace_boundary_root(boundary) != outcome.boundary_root:
        raise ValueError("boundary body does not recompute outcome boundary root")
    expected_audit = build_observed_write_audit(before_live, after_live, receipt)
    if audit != expected_audit:
        raise ValueError("audit body is not the audit of live snapshots and receipt")
    expected_boundary = build_mutation_boundary_report(
        before_live,
        after_live,
        (live_witness.native_mutation_path,),
    )
    if boundary != expected_boundary:
        raise ValueError("boundary body is not the report of live snapshots")
    if type(result) is TransitionBenignNoWrite:
        if (
            receipt.created_paths
            or receipt.replaced_paths
            or receipt.removed_paths
            or receipt.consumed_paths
            or receipt.renumbered_paths
            or receipt.placeholder_created_paths
            or receipt.placeholder_consumed_paths
            or receipt.pre_hashes
            or receipt.post_hashes
        ):
            raise ValueError("no-write receipt claims a mutation")
        if (
            audit.audit_status not in {"clean", "qualified"}
            or audit.observed_changed_paths
            or audit.receipt_declared_paths
            or audit.undeclared_paths
            or audit.unobserved_declared_paths
            or audit.matched_rule_ids
            or boundary.changed_paths
            or boundary.covered_changed_paths
            or boundary.unexplained_changed_paths
        ):
            raise ValueError("no-write body is not an empty clean witness")
    return before_node, after_node


__all__ = [
    "check_finland_exact_replace_live_witness",
    "check_finland_exact_replace_idempotence_account",
    "check_finland_exact_replace_idempotence_proposition",
    "recompute_finland_exact_replace_idempotence_root",
    "resolve_finland_exact_legal_path",
]
