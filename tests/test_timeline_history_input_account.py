"""Core-neutral checked-transition history input: carriers, CORE-1, CORE-2, PIT-1.

The suite has finite freedom and rejection coverage for the closed grammar.
Dedicated guard-removal witnesses qualify the named terminal-root and
intrinsic-identity cuts.  The species witness qualifies intact public/helper
rejection plus an explicit helper-bypass experiment; it does not claim exact
source-cut removal.  Nothing here imports a frontend; the AST pin at the end
proves the Core module does not either.
"""

import ast
import copy
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from typing import Any
from pathlib import Path

import pytest

import lawvm.core.timeline_results as timeline_results
from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    version_source_grouping_key,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline_addresses import _retarget_version_content
from lawvm.core.timeline_frozen_detachment import detach_timeline_frozen_provision_version
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_invariants import check_all_timeline_invariants_typed
from lawvm.core.timeline_materialization import collect_tombstones
from lawvm.core.timeline_occurrence import (
    BaseVersionProducer,
    CommittedContributionVersionProducer,
    OutputKey,
    TimelineCommittedContributionPrimaryOutputSubject,
    TimelineDeclaredProducerPopulation,
    TimelineFrozenOutputAccount,
    TimelineFrozenOutputProduct,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineMapWorkspace,
    TimelineOutputKeyCollisionError,
    TimelineOutputRootInventory,
    TimelineOutputRootInventoryEntry,
    TimelineProducedVersionOutputRole,
    _compute_output_key,
    _full_provision_version_projection,
    _intrinsic_final_version_projection,
    _provision_version_root,
    _validate_output_subject_for_producer_with_types,
)
from lawvm.core.timeline_output_verification import (
    TimelineOutputVerificationAgreement,
    TimelineOutputVerificationDisagreementCode,
    verify_timeline_frozen_output,
)
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineAbsenceWriteBinding,
    TimelineBenignNoWriteInput,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCheckedTransitionSourceAccountRoots,
    TimelineCommittedContributionCandidateDerivation,
    TimelineCommittedContributionOriginDerivation,
    TimelineCommittedContributionPrimaryOutputDerivation,
    TimelineCommittedContributionProducerDerivation,
    TimelineCommittedContributionVersionIndexItem,
    TimelineCommittedContributionZeroOutputReceipt,
    TimelineCommittedVersionInput,
    TimelineCompleteHistoryInputAgreement,
    TimelineCompleteHistoryInputDisagreement,
    TimelineCompleteHistoryInputDisagreementCode,
    TimelineContributionCandidateFacts,
    TimelineContributionSourceRepresentation,
    contribution_index_items,
    contribution_zero_output_receipts_from_terminals,
    contribution_zero_output_species_for_source_terminal_kind,
    contribution_zero_output_terminals_from_account,
    TimelineHistoryInputSourceTerminalKind,
    TimelineHistoryInputTerminal,
    TimelineInfluenceActivation,
    TimelineInfluenceDischarge,
    TimelineInfluenceQuery,
    TimelineInfluenceQueryType,
    TimelineInvalidOrUnreadableInput,
    TimelineProvedExclusionInput,
    TimelineRequiredEffectInfluence,
    TimelineRequiredEffectInfluenceAccount,
    TimelineRequiredEffectUnresolvedInput,
    TimelineSourceCompilationActionOverflowMetadata,
    TimelineSourceCompilationCountedOverflow,
    TimelineSourceCompilationProvenanceRoots,
    TimelineSourceCompilationSourceNegativeArm,
    TimelineSourceCompilationUnitRow,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
    check_timeline_complete_history_input_account,
    classify_timeline_required_effect_influence,
    classify_timeline_required_effect_influence_account,
    derive_committed_contribution_candidate,
    derive_committed_contribution_primary_output,
    derive_committed_contribution_version_producer,
    derive_committed_contribution_version_producers,
    derive_committed_contribution_write_origin,
    derive_timeline_required_effect_influence,
)
from lawvm.core.timeline_selection import (
    _candidate_state,
    _source_statute_id,
    select_active_version_ex,
)
from lawvm.substrate.timeline_selection_account import _version_identity
from tests.test_timeline_output_verification import (
    _assert_disagreement,
    _canonical_bytes,
    _raw_carrier,
    _recompute_production_join_roots,
    _recompute_reconciliation_roots,
    _root as _hash_root,
)

_K = TimelineHistoryInputSourceTerminalKind
_PROFILE = "lawvm.test.history_input_profile.v1"
_AFFECTING = "2026/87"
_AFFECTED = "2023/127"
_INSTANT = "2026-01-26"


def _root(tag: str) -> str:
    return "sha256:" + hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _section(label: str, text: str = "content") -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text="",
        children=(IRNode(kind=IRNodeKind.CONTENT, label=None, text=text),),
    )


def _snapshot(node: IRNode) -> ImmutableIRStateSnapshot:
    return ImmutableIRStateSnapshot(exclusively_owned_root=node)


def _committed(**overrides: object) -> TimelineCommittedVersionInput:
    values: dict[str, Any] = {
        "profile_id": _PROFILE,
        "source_terminal_kind": _K.REPLACE_SUCCESSOR_INPUT,
        "input_unit_ref": _root("occ-3"),
        "input_owner_ref": _root("act-3"),
        "compiled_occurrence_root": _root("occ-3"),
        "plan_value_root": _root("plan"),
        "plan_member_ref": _root("member-3"),
        "checked_transition_outcome_root": _root("outcome-3"),
        "transition_check_root": _root("check-3"),
        "disposition_root": _root("disposition-3"),
        "affecting_work_id": _AFFECTING,
        "affected_work_id": _AFFECTED,
        "resolved_target_path": (("section", "3"),),
        "transition_instant": _INSTANT,
        "state_revision": 0,
        "source_member_order": 0,
        "landed_section": _snapshot(_section("3")),
        "checked_postcondition_root": _root("after-3"),
        "returned_afterstate_root": _root("after-3"),
    }
    values.update(overrides)
    return TimelineCommittedVersionInput(**values)


def _benign(**overrides: object) -> TimelineBenignNoWriteInput:
    values: dict[str, Any] = {
        "profile_id": _PROFILE,
        "source_terminal_kind": _K.REPLACE_BENIGN_HEAD_PRESERVED,
        "input_unit_ref": _root("occ-4"),
        "input_owner_ref": _root("act-4"),
        "compiled_occurrence_root": _root("occ-4"),
        "plan_value_root": _root("plan"),
        "plan_member_ref": _root("member-4"),
        "checked_transition_outcome_root": _root("outcome-4"),
        "transition_check_root": _root("check-4"),
        "disposition_root": _root("disposition-4"),
        "idempotence_account_root": _root("idempotence-4"),
        "affecting_work_id": _AFFECTING,
        "affected_work_id": _AFFECTED,
        "resolved_target_path": (("section", "4"),),
        "transition_instant": _INSTANT,
        "state_revision": 1,
        "source_member_order": 1,
    }
    values.update(overrides)
    return TimelineBenignNoWriteInput(**values)


def _exclusion(**overrides: object) -> TimelineProvedExclusionInput:
    values: dict[str, object] = {
        "profile_id": _PROFILE,
        "source_terminal_kind": _K.EXCLUDED_APPLICABILITY,
        "input_unit_ref": _root("occ-5"),
        "input_owner_ref": _root("act-5"),
        "compiled_occurrence_root": _root("occ-5"),
        "exclusion_relation_root": _root("relation-5"),
        "affecting_work_id": _AFFECTING,
        "affected_work_id": _AFFECTED,
        "source_member_order": 2,
    }
    values.update(overrides)
    return TimelineProvedExclusionInput(**values)


_WITH_OCCURRENCE = (
    _K.REPLACE_ATTEMPT_REJECTED,
    _K.REPLACE_ATTEMPT_WITHHELD,
    _K.REPLACE_ATTEMPT_UNAVAILABLE,
    _K.REPLACE_ATTEMPT_CONTRADICTED,
    _K.UNAVAILABLE_FIXED_DATE_FACT,
    _K.CONTRADICTED_FIXED_DATE_FACT,
    _K.INVALID_BOUNDARY_INPUT,
    _K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
)
_WITH_PLAN = {
    _K.REPLACE_ATTEMPT_REJECTED,
    _K.REPLACE_ATTEMPT_WITHHELD,
    _K.REPLACE_ATTEMPT_UNAVAILABLE,
    _K.REPLACE_ATTEMPT_CONTRADICTED,
}
_UNRESOLVED_KINDS = (
    *_WITH_OCCURRENCE,
    _K.W2A_NON_POSITIVE_MEMBER,
    _K.SOURCE_COMPILATION_UNIT_UNRESOLVED,
    _K.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
    _K.W2A_UPSTREAM_RESIDUAL,
    _K.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
    _K.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL,
    _K.W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL,
)
_RESIDUAL_STAGE = {
    _K.W2A_UPSTREAM_RESIDUAL,
    _K.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
    _K.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL,
    _K.W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL,
}


def _unresolved(
    kind: TimelineHistoryInputSourceTerminalKind = _K.REPLACE_ATTEMPT_REJECTED,
    *,
    tag: str = "u",
    overrides: dict[str, object] | None = None,
) -> TimelineRequiredEffectUnresolvedInput:
    with_occurrence = kind in _WITH_OCCURRENCE
    with_owner = (
        with_occurrence
        or kind is _K.W2A_NON_POSITIVE_MEMBER
        or kind is _K.SOURCE_COMPILATION_UNIT_UNRESOLVED
    )
    values: dict[str, object] = {
        "profile_id": _PROFILE,
        "source_terminal_kind": kind,
        "input_unit_ref": _root(f"unit-{tag}-{kind.value}"),
        "input_owner_ref": _root(f"owner-{tag}") if with_owner else None,
        "source_member_order": (
            None
            if kind is _K.SOURCE_COMPILATION_UNIT_UNRESOLVED
            else (7 if with_owner else None)
        ),
        "affected_work_id": _AFFECTED,
        "affecting_work_id": _AFFECTING,
        "compiled_occurrence_root": _root(f"occ-{tag}") if with_occurrence else None,
        "plan_member_ref": _root(f"member-{tag}") if kind in _WITH_PLAN else None,
        "checked_transition_outcome_root": (_root(f"outcome-{tag}") if kind in _WITH_PLAN else None),
        "outer_result_reason": (
            "closed_input_unavailable"
            if kind is _K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN
            else (
                "eligibility_unavailable"
                if kind is _K.SOURCE_COMPILATION_UNIT_UNRESOLVED
                else None
            )
        ),
        "upstream_unresolved_root": _root(f"unresolved-{tag}"),
        "scope": (
            ExactInfluenceScope(write_region=(("section", "9"),), dependency_paths=())
            if with_occurrence
            else UnknownInfluenceScope()
        ),
        "activation": (KnownEffectiveInstant(value=_INSTANT) if kind in _WITH_PLAN else UnknownEffectiveInstant()),
        "reason_codes": (kind.value,),
    }
    values.update(overrides or {})
    return TimelineRequiredEffectUnresolvedInput(**values)


def _roots(**overrides: object) -> TimelineCheckedTransitionSourceAccountRoots:
    values: dict[str, object] = {
        "checked_input_account_root": _root("w2a-account"),
        "checked_closure_root": _root("closed-input"),
        "checked_plan_account_root": _root("plan-account"),
        "plan_value_root": _root("plan"),
        "checked_transition_root": _root("checked-transition"),
        "checked_disposition_root": _root("consumer-account"),
    }
    values.update(overrides)
    return TimelineCheckedTransitionSourceAccountRoots(**values)


def _compilation_roots(
    terminal: TimelineRequiredEffectUnresolvedInput | None = None,
    **overrides: object,
) -> TimelineSourceCompilationProvenanceRoots:
    if terminal is None:
        row = TimelineSourceCompilationUnitRow(
            source_unit_root=_root("source_unit0"),
            eligibility_terminal_root=_root("elig0"),
            represented_unit_count=1,
            disposition=TimelineSourceCompilationSourceNegativeArm(
                history_terminal_root=_root("unit0"),
                upstream_negative_root=_root("upstream0"),
            ),
        )
        eligibility_account_root = _root("eligibility")
    else:
        row = TimelineSourceCompilationUnitRow(
            source_unit_root=terminal.input_unit_ref,
            eligibility_terminal_root=terminal.upstream_unresolved_root,
            represented_unit_count=1,
            disposition=TimelineSourceCompilationSourceNegativeArm(
                history_terminal_root=terminal.terminal_root,
                upstream_negative_root=terminal.upstream_unresolved_root,
            ),
        )
        eligibility_account_root = terminal.input_owner_ref or _root("eligibility")
    values: dict[str, object] = {
        "affecting_work_id": _AFFECTING,
        "affected_work_id": _AFFECTED,
        "acquired_revision_root": _root("acquired"),
        "denominator_account_root": _root("denominator"),
        "receiving_relation_root": _root("receiving"),
        "eligibility_account_root": eligibility_account_root,
        "unit_rows": (row,),
        "expression_overflow": TimelineSourceCompilationCountedOverflow(
            original_overflow_root=None,
            omitted_count=0,
            omitted_digest=None,
        ),
        "residual_overflow": TimelineSourceCompilationCountedOverflow(
            original_overflow_root=None,
            omitted_count=0,
            omitted_digest=None,
        ),
        "action_overflow": TimelineSourceCompilationActionOverflowMetadata(
            action_overflow_root=None
        ),
    }
    values.update(overrides)
    return TimelineSourceCompilationProvenanceRoots(**values)

def _account(
    members: tuple[TimelineHistoryInputTerminal, ...] | None = None,
    residuals: tuple[TimelineHistoryInputTerminal, ...] | None = None,
) -> TimelineCheckedTransitionHistoryInputAccount:
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(members if members is not None else (_committed(), _benign(), _exclusion(), _unresolved())),
        account_residual_terminals=(
            residuals if residuals is not None else (_unresolved(_K.W2A_UPSTREAM_RESIDUAL, tag="r"),)
        ),
        source_account_roots=_roots(),
    )


# --- terminal carriers: rejection/freedom pairs -------------------------------


def test_committed_terminal_derives_identity_facts_and_roots() -> None:
    terminal = _committed()
    assert type(terminal) is TimelineCommittedVersionInput
    assert terminal.landed_section_root == terminal.landed_section.snapshot_root
    facts = terminal.candidate_facts
    assert type(facts) is TimelineContributionCandidateFacts
    assert facts.effective == _INSTANT
    assert facts.enacted == "" and facts.expires == ""
    assert facts.variant_kind == "permanent"
    assert facts.source_representation is (TimelineContributionSourceRepresentation.ABSENT_OPERATION_SOURCE)
    assert facts.operation_sequence == 0
    assert facts.applicability_count == 0
    assert facts.snapshot_ownership == "complete_subtree"
    assert len(facts.content_hash) == 64
    # Identity facts change the intrinsic occurrence identity ...
    changed = _committed(transition_instant="2026-02-01")
    assert changed.contribution_occurrence_root != terminal.contribution_occurrence_root
    # ... evidence roots do not, though the terminal root still records them.
    evidence = _committed(transition_check_root=_root("other-check"))
    assert evidence.contribution_occurrence_root == terminal.contribution_occurrence_root
    assert evidence.terminal_root != terminal.terminal_root
    content = _committed(landed_section=_snapshot(_section("3", "other")))
    assert content.contribution_occurrence_root == terminal.contribution_occurrence_root
    assert content.candidate_facts.content_hash != facts.content_hash
    # The committed terminal carries no origin, producer, role, or receipt.
    field_names = set(TimelineCommittedVersionInput.__slots__)
    for forbidden in (
        "replay_origin",
        "origin_root",
        "contribution_producer_root",
        "producer_root",
        "output_role",
        "output_key",
        "receipt",
    ):
        assert forbidden not in field_names
    assert terminal.authorizes_mutation is False
    assert terminal.replay_authorized is False
    assert terminal.grants_execution_permit is False
    assert terminal.executes_operations is False


@pytest.mark.parametrize(
    "mutation",
    (
        {"source_terminal_kind": _K.REPLACE_BENIGN_HEAD_PRESERVED},
        {"landed_section": _snapshot(_section("4"))},
        {"landed_section": _section("3")},
        {"returned_afterstate_root": _root("other-after")},
        {"resolved_target_path": ()},
        {"resolved_target_path": (("section", " 3"),)},
        {"transition_instant": "2026-1-26"},
        {"state_revision": -1},
        {"source_member_order": "0"},
        {"profile_id": " "},
        {"affected_work_id": ""},
        {"plan_member_ref": "member"},
        {"source_expiry": "2027-1-1"},
        {"source_expiry": 20270101},
    ),
)
def test_committed_terminal_rejects_one_mutation_per_arm(mutation: dict[str, object]) -> None:
    with pytest.raises((TypeError, ValueError)):
        _committed(**mutation)


def test_committed_terminal_derives_temporary_profile_from_source_expiry() -> None:
    permanent = _committed()
    temporary = _committed(source_expiry="2027-01-01")
    assert temporary.candidate_facts.expires == "2027-01-01"
    assert temporary.candidate_facts.variant_kind == "temporary"
    assert permanent.candidate_facts.expires == ""
    assert permanent.candidate_facts.variant_kind == "permanent"
    assert temporary.candidate_facts.facts_root != permanent.candidate_facts.facts_root
    assert temporary.contribution_occurrence_root == permanent.contribution_occurrence_root
    assert temporary.terminal_root != permanent.terminal_root


def test_contribution_candidate_facts_reject_expiry_variant_disagreement() -> None:
    temporary = _committed(source_expiry="2027-01-01")
    with pytest.raises(ValueError, match="must agree"):
        dataclasses.replace(
            temporary.candidate_facts,
            variant_kind="permanent",
        )
    permanent = _committed()
    with pytest.raises(ValueError, match="must agree"):
        dataclasses.replace(
            permanent.candidate_facts,
            variant_kind="temporary",
        )


@pytest.mark.parametrize(
    "mutation",
    (
        {"source_terminal_kind": _K.REPLACE_SUCCESSOR_INPUT},
        {"idempotence_account_root": "proof"},
        {"resolved_target_path": (("section",),)},
        {"transition_instant": ""},
        {"state_revision": 1.0},
    ),
)
def test_benign_terminal_rejects_one_mutation_per_arm(mutation: dict[str, object]) -> None:
    with pytest.raises((TypeError, ValueError)):
        _benign(**mutation)


def test_benign_and_exclusion_terminals_are_zero_output_and_derive_roots() -> None:
    benign = _benign()
    exclusion = _exclusion()
    assert type(benign) is TimelineBenignNoWriteInput
    assert type(exclusion) is TimelineProvedExclusionInput
    assert benign.terminal_root != exclusion.terminal_root
    assert _exclusion(source_terminal_kind=_K.EXCLUDED_HISTORY_DOMAIN).terminal_root != (exclusion.terminal_root)
    for carrier in (benign, exclusion):
        assert carrier.authorizes_mutation is False
        assert carrier.replay_authorized is False


@pytest.mark.parametrize(
    "mutation",
    (
        {"source_terminal_kind": _K.UNAVAILABLE_FIXED_DATE_FACT},
        {"exclusion_relation_root": None},
        {"source_member_order": -2},
        {"affecting_work_id": None},
    ),
)
def test_exclusion_terminal_rejects_one_mutation_per_arm(mutation: dict[str, object]) -> None:
    with pytest.raises((TypeError, ValueError)):
        _exclusion(**mutation)


@pytest.mark.parametrize("kind", _UNRESOLVED_KINDS)
def test_unresolved_terminal_presence_follows_the_kind(
    kind: TimelineHistoryInputSourceTerminalKind,
) -> None:
    terminal = _unresolved(kind)
    assert type(terminal) is TimelineRequiredEffectUnresolvedInput
    assert (terminal.compiled_occurrence_root is not None) == (kind in _WITH_OCCURRENCE)
    assert (terminal.plan_member_ref is not None) == (kind in _WITH_PLAN)
    assert (type(terminal.scope) is ExactInfluenceScope) == (kind in _WITH_OCCURRENCE)
    assert (type(terminal.activation) is KnownEffectiveInstant) == (kind in _WITH_PLAN)
    influence = derive_timeline_required_effect_influence(terminal)
    assert type(influence) is TimelineRequiredEffectInfluence
    assert influence.history_input_terminal_root == terminal.terminal_root
    assert influence.discharge is TimelineInfluenceDischarge.UNDISCHARGED
    assert influence.scope == terminal.scope
    assert influence.activation == terminal.activation


@pytest.mark.parametrize(
    ("kind", "mutation"),
    (
        (_K.W2A_NON_POSITIVE_MEMBER, {"compiled_occurrence_root": _root("x")}),
        (_K.REPLACE_ATTEMPT_REJECTED, {"plan_member_ref": None}),
        (_K.UNAVAILABLE_FIXED_DATE_FACT, {"plan_member_ref": _root("m")}),
        (
            _K.W2A_NON_POSITIVE_MEMBER,
            {"scope": ExactInfluenceScope(write_region=(("section", "1"),), dependency_paths=())},
        ),
        (_K.UNAVAILABLE_FIXED_DATE_FACT, {"activation": KnownEffectiveInstant(value=_INSTANT)}),
        (_K.REPLACE_ATTEMPT_WITHHELD, {"activation": UnknownEffectiveInstant()}),
        (_K.REPLACE_ATTEMPT_WITHHELD, {"scope": UnknownInfluenceScope()}),
        (_K.INVALID_BOUNDARY_INPUT, {"outer_result_reason": "closed_input_unavailable"}),
        (_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN, {"outer_result_reason": None}),
        (_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN, {"plan_member_ref": _root("m")}),
        (_K.W2A_UPSTREAM_RESIDUAL, {"input_owner_ref": _root("owner")}),
        (_K.W2A_UPSTREAM_RESIDUAL, {"source_member_order": 0}),
        (_K.W2A_NON_POSITIVE_MEMBER, {"input_owner_ref": None}),
        (_K.REPLACE_ATTEMPT_REJECTED, {"reason_codes": ()}),
        (_K.REPLACE_ATTEMPT_REJECTED, {"reason_codes": ("",)}),
        (_K.REPLACE_ATTEMPT_REJECTED, {"affecting_work_id": None}),
        (_K.REPLACE_ATTEMPT_REJECTED, {"upstream_unresolved_root": "root"}),
        (_K.REPLACE_ATTEMPT_REJECTED, {"source_terminal_kind": _K.REPLACE_SUCCESSOR_INPUT}),
        (_K.REPLACE_ATTEMPT_REJECTED, {"scope": (("section", "1"),)}),
        (_K.REPLACE_ATTEMPT_REJECTED, {"activation": _INSTANT}),
    ),
)
def test_unresolved_terminal_rejects_one_mutation_per_arm(
    kind: TimelineHistoryInputSourceTerminalKind,
    mutation: dict[str, object],
) -> None:
    with pytest.raises((TypeError, ValueError)):
        _unresolved(kind, overrides=mutation)


@pytest.mark.parametrize(
    "value",
    ("2026-13-01", "2026-1-1", "", "20260101", 20260101),
)
def test_known_instant_and_scope_reject_non_canonical_values(value: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        KnownEffectiveInstant(value=value)  # ty: ignore[invalid-argument-type]
    with pytest.raises((TypeError, ValueError)):
        ExactInfluenceScope(write_region=(), dependency_paths=())
    with pytest.raises((TypeError, ValueError)):
        ExactInfluenceScope(write_region=(("section", "1"),), dependency_paths=("",))


@pytest.mark.parametrize("kind", tuple(_K))
def test_invalid_or_unreadable_arm_admits_no_first_profile_kind(
    kind: TimelineHistoryInputSourceTerminalKind,
) -> None:
    with pytest.raises(ValueError, match="not admitted"):
        TimelineInvalidOrUnreadableInput(
            profile_id=_PROFILE,
            source_terminal_kind=kind,
            input_unit_ref=_root("slot"),
            affected_work_id=_AFFECTED,
            detail="unreadable",
        )


# --- account: staged denominator, canonical order, anchors -------------------


def test_account_derives_every_count_and_conserves_the_staged_denominator() -> None:
    account = _account()
    assert type(account) is TimelineCheckedTransitionHistoryInputAccount
    assert account.member_terminal_count == 4
    assert account.account_residual_terminal_count == 1
    assert account.history_input_terminal_count == 5
    assert account.committed_version_terminal_count == 1
    assert account.benign_no_write_terminal_count == 1
    assert account.proved_exclusion_terminal_count == 1
    assert account.unresolved_required_effect_terminal_count == 2
    assert account.invalid_or_unreadable_terminal_count == 0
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
    assert type(account.influence_account) is TimelineRequiredEffectInfluenceAccount
    assert account.influence_account.influence_count == 2
    assert len(account.contribution_occurrence_roots) == 1
    assert account.replay_authorized is False
    assert account.authorizes_mutation is False


def test_account_root_is_order_independent_and_constructor_requires_canonical_order() -> None:
    members = (_committed(), _benign(), _exclusion(), _unresolved())
    residuals = (
        _unresolved(_K.W2A_UPSTREAM_RESIDUAL, tag="r1"),
        _unresolved(_K.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL, tag="r2"),
    )
    forward = _account(members, residuals)
    backward = _account(tuple(reversed(members)), tuple(reversed(residuals)))
    assert forward.history_input_account_root == backward.history_input_account_root
    assert forward.influence_account.influence_account_root == (backward.influence_account.influence_account_root)
    assert forward.member_terminals == backward.member_terminals
    canonical = forward.member_terminals
    with pytest.raises(ValueError, match="canonical order"):
        TimelineCheckedTransitionHistoryInputAccount(
            profile_id=_PROFILE,
            affecting_work_id=_AFFECTING,
            affected_work_id=_AFFECTED,
            member_terminals=tuple(reversed(canonical)),
            account_residual_terminals=forward.account_residual_terminals,
            source_account_roots=_roots(),
        )


@pytest.mark.parametrize(
    ("members", "residuals", "match"),
    (
        ((_committed(), _committed()), (), "duplicate terminal"),
        (
            (_committed(), _committed(transition_check_root=_root("other"))),
            (),
            "duplicate",
        ),
        ((_unresolved(_K.W2A_UPSTREAM_RESIDUAL),), (), "wrong stage"),
        ((), (_unresolved(),), "wrong stage"),
        ((_committed(affected_work_id="2000/1"),), (), "affected work"),
        ((_committed(affecting_work_id="2000/1"),), (), "affecting work"),
        ((_committed(profile_id="other.profile"),), (), "profile"),
    ),
)
def test_account_rejects_one_mutation_per_relation(
    members: tuple[TimelineHistoryInputTerminal, ...],
    residuals: tuple[TimelineHistoryInputTerminal, ...],
    match: str,
) -> None:
    with pytest.raises((TypeError, ValueError), match=match):
        _account(members, residuals)


def test_account_rejects_foreign_species_and_bad_roots() -> None:
    with pytest.raises(TypeError):
        _account((object(),), ())  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError, match="present together"):
        _roots(checked_disposition_root=None)
    with pytest.raises(ValueError, match="produced plan value"):
        _roots(plan_value_root=None)
    assert type(_roots(plan_value_root=None, checked_transition_root=None, checked_disposition_root=None)) is (
        TimelineCheckedTransitionSourceAccountRoots
    )


# --- CORE-1 checker -------------------------------------------------------------


def test_core_checker_agrees_with_a_well_formed_account() -> None:
    account = _account()
    result = check_timeline_complete_history_input_account(account)
    assert type(result) is TimelineCompleteHistoryInputAgreement
    assert result.history_input_account_root == account.history_input_account_root
    assert result.history_input_terminal_count == 5
    assert result.committed_version_terminal_count == 1
    assert result.influence_count == 2
    assert result.replay_authorized is False


def _tampered(
    account: TimelineCheckedTransitionHistoryInputAccount,
    field_name: str,
    value: object,
) -> TimelineCheckedTransitionHistoryInputAccount:
    tampered = copy.copy(account)
    object.__setattr__(tampered, field_name, value)
    return tampered


def _tampered_member(
    account: TimelineCheckedTransitionHistoryInputAccount,
    index: int,
    field_name: str,
    value: object,
) -> TimelineCheckedTransitionHistoryInputAccount:
    terminal = copy.copy(account.member_terminals[index])
    object.__setattr__(terminal, field_name, value)
    members = list(account.member_terminals)
    members[index] = terminal
    return _tampered(account, "member_terminals", tuple(members))


def _facts_with(
    facts: TimelineContributionCandidateFacts,
    field_name: str,
    value: object,
) -> TimelineContributionCandidateFacts:
    forged = copy.copy(facts)
    object.__setattr__(forged, field_name, value)
    return forged


def _committed_index(account: TimelineCheckedTransitionHistoryInputAccount) -> int:
    return next(
        index
        for index, terminal in enumerate(account.member_terminals)
        if type(terminal) is TimelineCommittedVersionInput
    )


def _unresolved_index(account: TimelineCheckedTransitionHistoryInputAccount) -> int:
    return next(
        index
        for index, terminal in enumerate(account.member_terminals)
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )


def _reseal_account_after_member_mutation(
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> TimelineCheckedTransitionHistoryInputAccount:
    """Recompute enclosing commitments without reconstructing supplied members."""

    members = account.member_terminals
    residuals = account.account_residual_terminals
    contribution_roots = tuple(
        terminal.contribution_occurrence_root for terminal in members if type(terminal) is TimelineCommittedVersionInput
    )
    influences = tuple(
        sorted(
            (
                derive_timeline_required_effect_influence(terminal)
                for terminal in (*members, *residuals)
                if type(terminal) is TimelineRequiredEffectUnresolvedInput
            ),
            key=lambda influence: influence.history_input_terminal_root,
        )
    )
    influence_account = TimelineRequiredEffectInfluenceAccount(
        affected_work_id=account.affected_work_id,
        influences=influences,
    )
    member_root = timeline_identity_hash(
        {
            "schema": "timeline.history_input_terminal_population.internal.v1",
            "stage": "member",
            "count": len(members),
            "terminal_roots": [terminal.terminal_root for terminal in members],
        }
    )
    residual_root = timeline_identity_hash(
        {
            "schema": "timeline.history_input_terminal_population.internal.v1",
            "stage": "account_residual",
            "count": len(residuals),
            "terminal_roots": [terminal.terminal_root for terminal in residuals],
        }
    )
    resealed = copy.copy(account)
    object.__setattr__(resealed, "contribution_occurrence_roots", contribution_roots)
    object.__setattr__(resealed, "influence_account", influence_account)
    object.__setattr__(resealed, "influence_count", influence_account.influence_count)
    object.__setattr__(resealed, "member_terminal_population_root", member_root)
    object.__setattr__(
        resealed,
        "account_residual_terminal_population_root",
        residual_root,
    )
    checked_roots = resealed.source_account_roots
    assert checked_roots is not None
    object.__setattr__(
        resealed,
        "history_input_account_root",
        timeline_identity_hash(
            {
                "schema": resealed.schema,
                "profile_id": resealed.profile_id,
                "affecting_work_id": resealed.affecting_work_id,
                "affected_work_id": resealed.affected_work_id,
                "member_terminal_count": resealed.member_terminal_count,
                "account_residual_terminal_count": resealed.account_residual_terminal_count,
                "committed_version_terminal_count": (resealed.committed_version_terminal_count),
                "benign_no_write_terminal_count": resealed.benign_no_write_terminal_count,
                "proved_exclusion_terminal_count": resealed.proved_exclusion_terminal_count,
                "unresolved_required_effect_terminal_count": (resealed.unresolved_required_effect_terminal_count),
                "invalid_or_unreadable_terminal_count": (resealed.invalid_or_unreadable_terminal_count),
                "member_terminal_population_root": member_root,
                "account_residual_terminal_population_root": residual_root,
                "contribution_occurrence_roots": list(contribution_roots),
                "influence_account_root": influence_account.influence_account_root,
                "source_account_roots_root": checked_roots.roots_root,
            }
        ),
    )
    return resealed


def test_core_checker_rejects_a_false_nested_influence_count_at_the_public_receiver() -> None:
    account = _account()
    assert type(check_timeline_complete_history_input_account(account)) is (TimelineCompleteHistoryInputAgreement)
    influence_account = copy.copy(account.influence_account)
    object.__setattr__(influence_account, "influence_count", 999)
    corrupted = _tampered(account, "influence_account", influence_account)
    result = check_timeline_complete_history_input_account(corrupted)
    assert type(result) is TimelineCompleteHistoryInputDisagreement
    assert result.code is TimelineCompleteHistoryInputDisagreementCode.COUNT
    assert result.path == "account.influence_account.influence_count"


def test_core_checker_rejects_a_wrong_present_field_species_at_the_public_receiver() -> None:
    account = _account()
    assert type(check_timeline_complete_history_input_account(account)) is (TimelineCompleteHistoryInputAgreement)
    corrupted = _tampered(account, "influence_account", object())
    result = check_timeline_complete_history_input_account(corrupted)
    assert type(result) is TimelineCompleteHistoryInputDisagreement
    assert result.code is TimelineCompleteHistoryInputDisagreementCode.SPECIES
    assert result.path == "account.influence_account"


def test_core_checker_rejects_a_coherently_rooted_wrong_landed_target() -> None:
    account = _account()
    assert type(check_timeline_complete_history_input_account(account)) is (TimelineCompleteHistoryInputAgreement)
    index = _committed_index(account)
    terminal = account.member_terminals[index]
    assert type(terminal) is TimelineCommittedVersionInput
    forged = copy.copy(terminal)
    object.__setattr__(forged, "resolved_target_path", (("section", "999"),))
    object.__setattr__(
        forged,
        "contribution_occurrence_root",
        timeline_results._recompute_contribution_occurrence_root(forged),
    )
    object.__setattr__(
        forged,
        "terminal_root",
        timeline_results._recompute_terminal_root(forged),
    )
    members = list(account.member_terminals)
    members[index] = forged
    corrupted = _tampered(account, "member_terminals", tuple(members))
    corrupted = _reseal_account_after_member_mutation(corrupted)
    result = check_timeline_complete_history_input_account(corrupted)
    assert type(result) is TimelineCompleteHistoryInputDisagreement
    assert result.code is TimelineCompleteHistoryInputDisagreementCode.RELATION
    assert result.path.endswith(".landed_section")


def test_core_checker_rejects_a_coherently_rooted_invalid_calendar_date() -> None:
    account = _account()
    assert type(check_timeline_complete_history_input_account(account)) is (TimelineCompleteHistoryInputAgreement)
    index = _committed_index(account)
    terminal = account.member_terminals[index]
    assert type(terminal) is TimelineCommittedVersionInput
    forged = copy.copy(terminal)
    object.__setattr__(forged, "transition_instant", "2026-99-99")
    object.__setattr__(
        forged,
        "contribution_occurrence_root",
        timeline_results._recompute_contribution_occurrence_root(forged),
    )
    facts = copy.copy(forged.candidate_facts)
    object.__setattr__(facts, "effective", "2026-99-99")
    object.__setattr__(
        facts,
        "facts_root",
        timeline_results._recompute_candidate_facts_root(facts),
    )
    object.__setattr__(forged, "candidate_facts", facts)
    object.__setattr__(
        forged,
        "terminal_root",
        timeline_results._recompute_terminal_root(forged),
    )
    members = list(account.member_terminals)
    members[index] = forged
    corrupted = _tampered(account, "member_terminals", tuple(members))
    corrupted = _reseal_account_after_member_mutation(corrupted)
    result = check_timeline_complete_history_input_account(corrupted)
    assert type(result) is TimelineCompleteHistoryInputDisagreement
    assert result.code is TimelineCompleteHistoryInputDisagreementCode.RELATION
    assert result.path.startswith("account.member_terminals[")
    assert "YYYY-MM-DD" in result.detail


@pytest.mark.parametrize("kind", _WITH_OCCURRENCE)
def test_core_checker_rejects_coherently_rooted_missing_affecting_work(
    kind: TimelineHistoryInputSourceTerminalKind,
) -> None:
    terminal = copy.copy(_unresolved(kind))
    object.__setattr__(terminal, "affecting_work_id", None)
    object.__setattr__(
        terminal,
        "terminal_root",
        timeline_results._recompute_terminal_root(terminal),
    )
    account = _account(members=(terminal,), residuals=())
    result = check_timeline_complete_history_input_account(account)
    assert type(result) is TimelineCompleteHistoryInputDisagreement
    assert result.code is TimelineCompleteHistoryInputDisagreementCode.ACTIVATION
    assert result.path.endswith(".affecting_work_id")


def test_core_checker_retains_valid_absent_affecting_work_for_account_residual() -> None:
    terminal = _unresolved(
        _K.W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL,
        overrides={"affecting_work_id": None},
    )
    assert type(terminal.scope) is UnknownInfluenceScope
    assert type(terminal.activation) is UnknownEffectiveInstant
    account = _account(members=(), residuals=(terminal,))
    result = check_timeline_complete_history_input_account(account)
    assert type(result) is TimelineCompleteHistoryInputAgreement


def _opposite_presence_value(
    *,
    field_name: str,
    presence: timeline_results._TimelineUnresolvedFieldPresence,
) -> str | int | None:
    if presence is timeline_results._TimelineUnresolvedFieldPresence.REQUIRED:
        return None
    if presence is timeline_results._TimelineUnresolvedFieldPresence.ABSENT:
        if field_name == "source_member_order":
            return 17
        if field_name == "outer_result_reason":
            return "unexpected_outer_reason"
        return _root(f"unexpected-{field_name}")
    raise ValueError(f"optional field {field_name!r} has no invalid opposite presence")


def test_shared_unresolved_kind_grammar_is_exhaustive_and_live_at_receiver() -> None:
    shapes = timeline_results._TIMELINE_UNRESOLVED_KIND_CONSTRAINT_SHAPES
    assert len(shapes) == len(_UNRESOLVED_KINDS) == 15
    assert {shape.source_terminal_kind for shape in shapes} == set(_UNRESOLVED_KINDS)

    checked = 0
    for shape in shapes:
        presence_fields = (
            ("input_owner_ref", shape.input_owner_ref),
            ("source_member_order", shape.source_member_order),
            ("affecting_work_id", shape.affecting_work_id),
            ("compiled_occurrence_root", shape.compiled_occurrence_root),
            ("plan_member_ref", shape.plan_member_ref),
            (
                "checked_transition_outcome_root",
                shape.checked_transition_outcome_root,
            ),
            ("outer_result_reason", shape.outer_result_reason),
        )
        mutations: list[tuple[str, object]] = [
            (
                field_name,
                _opposite_presence_value(
                    field_name=field_name,
                    presence=presence,
                ),
            )
            for field_name, presence in presence_fields
            if presence is not timeline_results._TimelineUnresolvedFieldPresence.OPTIONAL
        ]
        mutations.extend(
            (
                (
                    "scope",
                    (
                        UnknownInfluenceScope()
                        if shape.scope is timeline_results._TimelineUnresolvedScopeShape.EXACT
                        else ExactInfluenceScope(
                            write_region=(("section", "9"),),
                            dependency_paths=(),
                        )
                    ),
                ),
                (
                    "activation",
                    (
                        UnknownEffectiveInstant()
                        if shape.activation is timeline_results._TimelineUnresolvedActivationShape.KNOWN
                        else KnownEffectiveInstant(value=_INSTANT)
                    ),
                ),
            )
        )
        for field_name, value in mutations:
            terminal = copy.copy(_unresolved(shape.source_terminal_kind))
            object.__setattr__(terminal, field_name, value)
            object.__setattr__(
                terminal,
                "terminal_root",
                timeline_results._recompute_terminal_root(terminal),
            )
            if shape.source_terminal_kind in _RESIDUAL_STAGE:
                account = _account(members=(), residuals=(terminal,))
            elif (
                shape.source_terminal_kind
                is _K.SOURCE_COMPILATION_UNIT_UNRESOLVED
            ):
                account = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
                    profile_id=_PROFILE,
                    affecting_work_id=_AFFECTING,
                    affected_work_id=_AFFECTED,
                    member_terminals=(terminal,),
                    account_residual_terminals=(),
                    source_account_roots=None,
                    source_compilation_provenance=_compilation_roots(terminal=terminal),
                    schema=(
                        timeline_results
                        ._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
                    ),
                )
            else:
                account = _account(members=(terminal,), residuals=())
            result = check_timeline_complete_history_input_account(account)
            assert type(result) is TimelineCompleteHistoryInputDisagreement, (
                shape.source_terminal_kind,
                field_name,
            )
            assert result.path.endswith(f".{field_name}"), (
                shape.source_terminal_kind,
                field_name,
                result,
            )
            checked += 1
    assert checked == 128


def test_constructor_and_receiver_consume_every_shared_unresolved_shape_axis() -> None:
    source = Path(timeline_results.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    constructor = next(
        item
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "TimelineRequiredEffectUnresolvedInput"
        for item in node.body
        if isinstance(item, ast.FunctionDef) and item.name == "__post_init__"
    )
    receiver = next(
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_check_unresolved_shape"
    )
    declared_axes = set(timeline_results._TimelineUnresolvedKindConstraintShape.__slots__) - {"source_terminal_kind"}

    def consumed_shape_axes(node: ast.AST) -> set[str]:
        return {
            child.attr
            for child in ast.walk(node)
            if isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name) and child.value.id == "shape"
        }

    assert consumed_shape_axes(constructor) == declared_axes
    assert consumed_shape_axes(receiver) == declared_axes
    for node in (constructor, receiver):
        assert not any(
            isinstance(child, ast.Compare)
            and any(isinstance(part, ast.Name) and part.id == "kind" for part in ast.walk(child))
            for child in ast.walk(node)
        )


def test_core_checker_rejects_species_count_identity_root_and_anchor_corruption() -> None:
    account = _account()
    code = TimelineCompleteHistoryInputDisagreementCode
    committed = _committed_index(account)
    unresolved = _unresolved_index(account)
    cases: tuple[tuple[str, object, TimelineCompleteHistoryInputDisagreementCode], ...] = (
        ("species", object(), code.SPECIES),
        ("count", _tampered(account, "committed_version_terminal_count", 2), code.COUNT),
        ("cardinality", _tampered(account, "all_other_terminal_successor_count", 1), code.COUNT),
        ("account_root", _tampered(account, "history_input_account_root", _root("forged")), code.ROOT),
        (
            "population_root",
            _tampered(account, "member_terminal_population_root", _root("forged")),
            code.ROOT,
        ),
        (
            # The terminal root binds the intrinsic identity, so a bare forge
            # is caught by root recomputation first; the re-rooted forge below
            # reaches the identity recomputation itself.
            "identity_under_root",
            _tampered_member(account, committed, "contribution_occurrence_root", _root("forged")),
            code.ROOT,
        ),
        (
            "terminal_root",
            _tampered_member(account, committed, "terminal_root", _root("forged")),
            code.ROOT,
        ),
        (
            "anchor",
            _tampered_member(account, committed, "affected_work_id", "2000/1"),
            code.ANCHOR,
        ),
        (
            "order",
            _tampered(account, "member_terminals", tuple(reversed(account.member_terminals))),
            code.ROOT,
        ),
        (
            "stage",
            _tampered(
                account,
                "member_terminals",
                (*account.member_terminals, *account.account_residual_terminals),
            ),
            code.COUNT,
        ),
        (
            "candidate_facts",
            _tampered_member(
                account,
                committed,
                "candidate_facts",
                _facts_with(
                    account.member_terminals[committed].candidate_facts,  # ty: ignore[unresolved-attribute]
                    "operation_sequence",
                    9,
                ),
            ),
            code.CANDIDATE_FACTS,
        ),
        (
            "activation",
            _tampered_member(account, unresolved, "activation", UnknownEffectiveInstant()),
            code.ACTIVATION,
        ),
        (
            "influence",
            _tampered(
                account,
                "influence_account",
                TimelineRequiredEffectInfluenceAccount(affected_work_id=_AFFECTED, influences=()),
            ),
            code.COUNT,
        ),
        (
            "contribution_roots",
            _tampered(account, "contribution_occurrence_roots", ()),
            code.IDENTITY,
        ),
        (
            "postcondition",
            _tampered_member(account, committed, "returned_afterstate_root", _root("other")),
            code.RELATION,
        ),
    )
    for label, corrupted, expected_code in cases:
        result = check_timeline_complete_history_input_account(corrupted)  # ty: ignore[invalid-argument-type]
        assert type(result) is TimelineCompleteHistoryInputDisagreement, label
        assert result.code is expected_code, (label, result)


def test_core_public_and_terminal_helper_reject_foreign_species() -> None:
    account = _account()
    corrupted = _tampered(
        account,
        "member_terminals",
        (object(), *account.member_terminals[1:]),
    )
    result = check_timeline_complete_history_input_account(corrupted)
    assert type(result) is TimelineCompleteHistoryInputDisagreement
    assert result.code is TimelineCompleteHistoryInputDisagreementCode.SPECIES
    with pytest.raises(timeline_results._TimelineHistoryInputCheckFailure) as failure:
        timeline_results._check_terminal_closed_grammar(
            object(),  # ty: ignore[invalid-argument-type]
            "account.member_terminals[0]",
        )
    assert failure.value.code is TimelineCompleteHistoryInputDisagreementCode.SPECIES
    assert failure.value.path == "account.member_terminals[0]"
    # Explicitly bypass the helper's membership cut.  Attribute access then
    # fails, demonstrating the post-cut path without claiming an exact
    # source-level guard-removal witness.
    with pytest.raises(AttributeError):
        timeline_results._check_terminal_closed_grammar(
            object(),  # ty: ignore[invalid-argument-type]
            "account.member_terminals[0]",
            _terminal_types=frozenset((*timeline_results._HISTORY_INPUT_TERMINAL_TYPES, object)),
        )


def test_core_checker_identity_recomputation_catches_a_rerooted_forge() -> None:
    account = _account()
    committed = _committed_index(account)
    forged_terminal = copy.copy(account.member_terminals[committed])
    object.__setattr__(forged_terminal, "contribution_occurrence_root", _root("forged"))
    object.__setattr__(
        forged_terminal,
        "terminal_root",
        timeline_results._recompute_terminal_root(forged_terminal),
    )
    members = list(account.member_terminals)
    members[committed] = forged_terminal
    corrupted = _tampered(account, "member_terminals", tuple(members))
    corrupted = _reseal_account_after_member_mutation(corrupted)
    result = check_timeline_complete_history_input_account(corrupted)
    assert type(result) is TimelineCompleteHistoryInputDisagreement
    assert result.code is TimelineCompleteHistoryInputDisagreementCode.IDENTITY
    timeline_results._check_complete_history_input_account_or_raise(
        corrupted,
        _recompute_contribution_occurrence_root=(lambda terminal: terminal.contribution_occurrence_root),
    )


def test_core_checker_candidate_facts_recomputation_is_independent() -> None:
    account = _account()
    committed = _committed_index(account)
    terminal = account.member_terminals[committed]
    assert type(terminal) is TimelineCommittedVersionInput
    forged_facts = copy.copy(terminal.candidate_facts)
    object.__setattr__(forged_facts, "content_hash", "0" * 64)
    object.__setattr__(
        forged_facts,
        "facts_root",
        timeline_results._recompute_candidate_facts_root(forged_facts),
    )
    forged_terminal = copy.copy(terminal)
    object.__setattr__(forged_terminal, "candidate_facts", forged_facts)
    object.__setattr__(
        forged_terminal,
        "terminal_root",
        timeline_results._recompute_terminal_root(forged_terminal),
    )
    members = list(account.member_terminals)
    members[committed] = forged_terminal
    corrupted = _tampered(account, "member_terminals", tuple(members))
    result = check_timeline_complete_history_input_account(corrupted)
    assert type(result) is TimelineCompleteHistoryInputDisagreement
    assert result.code is TimelineCompleteHistoryInputDisagreementCode.CANDIDATE_FACTS


@pytest.mark.parametrize(
    ("helper", "field_name", "target"),
    (
        ("_recompute_contribution_occurrence_root", "contribution_occurrence_root", "committed"),
        ("_recompute_terminal_root", "terminal_root", "committed"),
        ("_recompute_terminal_root", "terminal_root", "unresolved"),
    ),
)
def test_core_checker_guard_removal_meta(
    monkeypatch: pytest.MonkeyPatch,
    helper: str,
    field_name: str,
    target: str,
) -> None:
    """Removing the recomputation guard lets the forged root pass: the guard is live."""

    account = _account()
    index = _committed_index(account) if target == "committed" else _unresolved_index(account)
    forged = _root("forged")
    corrupted = _tampered_member(account, index, field_name, forged)
    if field_name == "terminal_root":
        # Keep the population roots and account root coherent with the forged
        # terminal root so the only remaining detector is the recomputation.
        members = corrupted.member_terminals
        population_root = timeline_identity_hash(
            {
                "schema": "timeline.history_input_terminal_population.internal.v1",
                "stage": "member",
                "count": len(members),
                "terminal_roots": [terminal.terminal_root for terminal in members],
            }
        )
        corrupted = _tampered(corrupted, "member_terminal_population_root", population_root)
        influences = tuple(
            sorted(
                (
                    derive_timeline_required_effect_influence(terminal)
                    for terminal in members
                    if type(terminal) is TimelineRequiredEffectUnresolvedInput
                ),
                key=lambda influence: influence.history_input_terminal_root,
            )
        )
        residual_influences = tuple(
            derive_timeline_required_effect_influence(terminal)
            for terminal in corrupted.account_residual_terminals
            if type(terminal) is TimelineRequiredEffectUnresolvedInput
        )
        influence_account = TimelineRequiredEffectInfluenceAccount(
            affected_work_id=_AFFECTED,
            influences=tuple(
                sorted(
                    (*influences, *residual_influences),
                    key=lambda influence: influence.history_input_terminal_root,
                )
            ),
        )
        corrupted = _tampered(corrupted, "influence_account", influence_account)
    else:
        contribution_roots = tuple(
            terminal.contribution_occurrence_root
            for terminal in corrupted.member_terminals
            if type(terminal) is TimelineCommittedVersionInput
        )
        corrupted = _tampered(corrupted, "contribution_occurrence_roots", contribution_roots)
        forged_terminal = corrupted.member_terminals[index]
        object.__setattr__(
            forged_terminal,
            "terminal_root",
            timeline_results._recompute_terminal_root(forged_terminal),
        )
        population_root = timeline_identity_hash(
            {
                "schema": "timeline.history_input_terminal_population.internal.v1",
                "stage": "member",
                "count": len(corrupted.member_terminals),
                "terminal_roots": [t.terminal_root for t in corrupted.member_terminals],
            }
        )
        corrupted = _tampered(corrupted, "member_terminal_population_root", population_root)
    checked_roots = corrupted.source_account_roots
    assert checked_roots is not None
    account_root = timeline_identity_hash(
        {
            "schema": corrupted.schema,
            "profile_id": corrupted.profile_id,
            "affecting_work_id": corrupted.affecting_work_id,
            "affected_work_id": corrupted.affected_work_id,
            "member_terminal_count": corrupted.member_terminal_count,
            "account_residual_terminal_count": corrupted.account_residual_terminal_count,
            "committed_version_terminal_count": corrupted.committed_version_terminal_count,
            "benign_no_write_terminal_count": corrupted.benign_no_write_terminal_count,
            "proved_exclusion_terminal_count": corrupted.proved_exclusion_terminal_count,
            "unresolved_required_effect_terminal_count": (corrupted.unresolved_required_effect_terminal_count),
            "invalid_or_unreadable_terminal_count": corrupted.invalid_or_unreadable_terminal_count,
            "member_terminal_population_root": corrupted.member_terminal_population_root,
            "account_residual_terminal_population_root": (corrupted.account_residual_terminal_population_root),
            "contribution_occurrence_roots": list(corrupted.contribution_occurrence_roots),
            "influence_account_root": corrupted.influence_account.influence_account_root,
            "source_account_roots_root": checked_roots.roots_root,
        }
    )
    corrupted = _tampered(corrupted, "history_input_account_root", account_root)
    guarded = check_timeline_complete_history_input_account(corrupted)
    assert type(guarded) is TimelineCompleteHistoryInputDisagreement
    original = getattr(timeline_results, helper)

    def neutralized(terminal: object, *args: object, **kwargs: object) -> str:
        if terminal is corrupted.member_terminals[index]:
            return forged
        return original(terminal, *args, **kwargs)

    # Rebinding the module global does not reach the checker: identity
    # helpers are captured at definition time, so a call-time rebinding
    # cannot remove the guard.
    monkeypatch.setattr(timeline_results, helper, neutralized)
    assert type(check_timeline_complete_history_input_account(corrupted)) is (TimelineCompleteHistoryInputDisagreement)
    monkeypatch.undo()
    # Only an explicit substitution at the private checker cut removes the
    # guard.  The public CORE-1 entry point exposes no checker-replacement
    # parameter.
    if helper == "_recompute_contribution_occurrence_root":
        timeline_results._check_complete_history_input_account_or_raise(
            corrupted,
            _recompute_contribution_occurrence_root=neutralized,
        )
    elif helper == "_recompute_terminal_root":
        timeline_results._check_complete_history_input_account_or_raise(
            corrupted,
            _recompute_terminal_root=neutralized,
        )
    else:
        raise AssertionError(f"unhandled recomputation guard {helper}")


# --- CORE-2 producer derivation ---------------------------------------------------


def test_committed_terminal_derives_a_real_producer_that_may_be_declared() -> None:
    terminal = _committed()
    derivation = derive_committed_contribution_version_producer(terminal)
    assert type(derivation) is TimelineCommittedContributionProducerDerivation
    producer = derivation.producer
    assert type(producer) is CommittedContributionVersionProducer
    assert producer.contribution_occurrence_root == terminal.contribution_occurrence_root
    assert producer.producer_root == timeline_identity_hash(
        {
            "schema": "timeline.committed_contribution_version_producer.internal.v1",
            "contribution_occurrence_root": terminal.contribution_occurrence_root,
        }
    )
    # Landed content and evidence do not enter the producer.
    other = derive_committed_contribution_version_producer(
        _committed(landed_section=_snapshot(_section("3", "other")), transition_check_root=_root("x"))
    )
    assert other.producer.producer_root == producer.producer_root
    # A forged intrinsic identity is refused before any producer exists.
    forged = copy.copy(terminal)
    object.__setattr__(forged, "contribution_occurrence_root", _root("forged"))
    with pytest.raises(ValueError, match="does not recompute"):
        derive_committed_contribution_version_producer(forged)
    with pytest.raises(TypeError):
        derive_committed_contribution_version_producer(_benign())  # ty: ignore[invalid-argument-type]
    population = TimelineDeclaredProducerPopulation(
        base=(),
        operation=(),
        temporal_event=(),
        migration=(),
        committed_contribution=(producer,),
    )
    assert population.committed_contribution == (producer,)
    with pytest.raises(ValueError, match="duplicate contribution occurrence root"):
        TimelineDeclaredProducerPopulation(
            base=(),
            operation=(),
            temporal_event=(),
            migration=(),
            committed_contribution=(producer, producer),
        )


def test_account_derives_exactly_one_producer_per_committed_terminal() -> None:
    account = _account(
        (
            _committed(),
            _committed(
                input_unit_ref=_root("occ-9"),
                compiled_occurrence_root=_root("occ-9"),
                plan_member_ref=_root("member-9"),
                resolved_target_path=(("section", "9"),),
                landed_section=_snapshot(_section("9")),
                source_member_order=1,
                state_revision=1,
            ),
        ),
        (),
    )
    derivations = derive_committed_contribution_version_producers(account)
    assert len(derivations) == 2
    assert len({item.producer.producer_root for item in derivations}) == 2
    with pytest.raises(TypeError):
        derive_committed_contribution_version_producers(object())  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError, match="does not derive"):
        TimelineCommittedContributionProducerDerivation(
            contribution_occurrence_root=_root("other"),
            producer=derivations[0].producer,
        )


# --- PIT-1 pure activation relation ---------------------------------------------


def _query(
    instant: str = _INSTANT,
    path: tuple[tuple[str, str], ...] | None = (("section", "9"),),
    work: str = _AFFECTED,
    query_type: TimelineInfluenceQueryType = TimelineInfluenceQueryType.GOVERNING,
) -> TimelineInfluenceQuery:
    return TimelineInfluenceQuery(
        affected_work_id=work,
        instant=instant,
        query_type=query_type,
        requested_path=path,
    )


def test_known_instant_activates_on_and_after_and_unknown_activates_every_query() -> None:
    known = derive_timeline_required_effect_influence(_unresolved())
    unknown = derive_timeline_required_effect_influence(_unresolved(_K.UNAVAILABLE_FIXED_DATE_FACT))
    classify = classify_timeline_required_effect_influence
    active = TimelineInfluenceActivation.ACTIVE
    inactive = TimelineInfluenceActivation.INACTIVE
    assert classify(influence=known, query=_query("2026-01-25")) is inactive
    assert classify(influence=known, query=_query("2026-01-26")) is active
    assert classify(influence=known, query=_query("2026-01-27")) is active
    assert (
        classify(influence=known, query=_query("2026-01-27", query_type=TimelineInfluenceQueryType.IN_FORCE)) is active
    )
    assert classify(influence=unknown, query=_query("1900-01-01")) is active


def test_exact_scope_narrows_by_prefix_and_unknown_scope_covers_the_work() -> None:
    exact = derive_timeline_required_effect_influence(_unresolved())
    unknown_scope = derive_timeline_required_effect_influence(_unresolved(_K.W2A_NON_POSITIVE_MEMBER))
    dependent = derive_timeline_required_effect_influence(
        _unresolved(
            overrides={
                "scope": ExactInfluenceScope(
                    write_region=(("section", "9"),),
                    dependency_paths=("section:1",),
                )
            }
        )
    )
    classify = classify_timeline_required_effect_influence
    active = TimelineInfluenceActivation.ACTIVE
    inactive = TimelineInfluenceActivation.INACTIVE
    assert classify(influence=exact, query=_query(path=(("section", "9"), ("subsection", "1")))) is active
    assert classify(influence=exact, query=_query(path=(("section", "8"),))) is inactive
    assert classify(influence=exact, query=_query(path=None)) is active
    assert classify(influence=unknown_scope, query=_query(path=(("section", "8"),))) is active
    assert classify(influence=dependent, query=_query(path=(("section", "8"),))) is active
    with pytest.raises(ValueError, match="different affected works"):
        classify(influence=exact, query=_query(work="2000/1"))
    with pytest.raises(TypeError):
        classify(influence=object(), query=_query())  # ty: ignore[invalid-argument-type]


def test_influence_account_classification_lists_active_roots_only() -> None:
    account = _account()
    classification = classify_timeline_required_effect_influence_account(
        account=account.influence_account,
        query=_query("2026-01-25", path=(("section", "8"),)),
    )
    # The residual influence has an unknown instant and scope and is always
    # active; the rejected attempt is pre-instant and out of scope.
    assert classification.activation is TimelineInfluenceActivation.ACTIVE
    assert len(classification.active_influence_roots) == 1
    everything = classify_timeline_required_effect_influence_account(
        account=account.influence_account,
        query=_query(path=None),
    )
    assert len(everything.active_influence_roots) == 2
    with pytest.raises(ValueError, match="different affected works"):
        classify_timeline_required_effect_influence_account(
            account=account.influence_account,
            query=_query(work="2000/1"),
        )
    with pytest.raises(ValueError, match="unique"):
        TimelineRequiredEffectInfluenceAccount(
            affected_work_id=_AFFECTED,
            influences=(account.influence_account.influences[0],) * 2,
        )


# --- determinism ------------------------------------------------------------------


def test_account_roots_are_stable_across_python_hash_seeds() -> None:
    repository = Path(__file__).resolve().parents[1]
    script = (
        "from tests.test_timeline_history_input_account import _account\n"
        "account = _account()\n"
        "print(account.history_input_account_root)\n"
        "print(account.influence_account.influence_account_root)\n"
        "print('|'.join(account.contribution_occurrence_roots))\n"
        "print('|'.join(t.terminal_root for t in account.member_terminals))\n"
    )
    outputs: list[str] = []
    for seed in ("1", "17", "random"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = seed
        environment["PYTHONPATH"] = (
            f"{repository / 'src'}{os.pathsep}{repository}"
        )
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            cwd=repository,
            env=environment,
            text=True,
        )
        outputs.append(completed.stdout)
    assert len(set(outputs)) == 1, outputs
    assert outputs[0].count("sha256:") >= 7


# --- no-frontend pin ---------------------------------------------------------------


def test_core_history_input_region_imports_no_frontend() -> None:
    source = Path(timeline_results.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module is not None
            assert not node.module.startswith("lawvm.finland"), node.module
            assert not node.module.startswith("lawvm.uk"), node.module
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("lawvm.finland"), alias.name
    for name in (
        "TimelineCommittedVersionInput",
        "TimelineBenignNoWriteInput",
        "TimelineProvedExclusionInput",
        "TimelineRequiredEffectUnresolvedInput",
        "TimelineInvalidOrUnreadableInput",
        "TimelineCheckedTransitionHistoryInputAccount",
        "TimelineRequiredEffectInfluence",
        "TimelineRequiredEffectInfluenceAccount",
        "check_timeline_complete_history_input_account",
        "contribution_zero_output_terminals_from_account",
        "contribution_checked_transition_history_input_projection",
    ):
        assert hasattr(timeline_results, name), name


# --- CORE-3: producer to origin ----------------------------------------------


def _origin_derivation(
    terminal: TimelineCommittedVersionInput | None = None,
) -> TimelineCommittedContributionOriginDerivation:
    subject = _committed() if terminal is None else terminal
    return derive_committed_contribution_write_origin(
        subject,
        derive_committed_contribution_version_producer(subject),
    )


def test_core3_projects_exactly_the_specified_origin_fields() -> None:
    terminal = _committed()
    producer = derive_committed_contribution_version_producer(terminal)
    derivation = derive_committed_contribution_write_origin(terminal, producer)

    origin = derivation.origin
    assert type(origin) is CommittedContributionWriteOrigin
    assert origin.compiled_occurrence_root == terminal.compiled_occurrence_root
    assert origin.plan_value_root == terminal.plan_value_root
    assert origin.plan_member_ref == terminal.plan_member_ref
    assert origin.checked_transition_outcome_root == terminal.checked_transition_outcome_root
    assert origin.affecting_work_id == terminal.affecting_work_id
    assert origin.affected_work_id == terminal.affected_work_id
    assert origin.resolved_target_path == terminal.resolved_target_path
    assert origin.transition_instant == terminal.transition_instant
    assert origin.state_revision == terminal.state_revision
    assert origin.contribution_producer_root == producer.producer.producer_root
    assert derivation.terminal_root == terminal.terminal_root
    assert derivation.producer_root == producer.producer.producer_root


def test_core3_carries_no_execution_or_operation_surface() -> None:
    origin = _origin_derivation().origin
    for proposition in (
        "authorizes_mutation",
        "replay_authorized",
        "grants_execution_permit",
        "executes_operations",
    ):
        assert getattr(origin, proposition) is False, proposition
    for absent in (
        "op_id",
        "action",
        "operation",
        "executor",
        "confidence",
        "bind",
        "resolve",
        "_retarget_for_compilation",
        "from_operation",
        "_seal",
    ):
        assert not hasattr(origin, absent), absent


def test_core3_origin_root_commits_to_every_semantic_field() -> None:
    baseline = _origin_derivation().origin
    assert baseline.origin_root == _origin_derivation().origin.origin_root

    # Vary each constructor field directly while holding the others fixed.
    # Deriving through a changed terminal would also move
    # contribution_producer_root and confound the attribution.
    for field_name, replacement in (
        ("compiled_occurrence_root", _root("occ-other")),
        ("plan_value_root", _root("plan-other")),
        ("plan_member_ref", "member-other"),
        ("checked_transition_outcome_root", _root("outcome-other")),
        ("affecting_work_id", "2026/999"),
        ("affected_work_id", "2023/999"),
        ("resolved_target_path", (("section", "4"),)),
        ("transition_instant", "2026-02-01"),
        ("state_revision", 7),
        ("contribution_producer_root", _root("producer-other")),
    ):
        altered = dataclasses.replace(baseline, **{field_name: replacement})
        assert altered.origin_root != baseline.origin_root, field_name

    # Pin the EXACT production preimage by positive equality.  Asserting only
    # that a mutated-codec dict hashes differently is vacuous: it also holds
    # when production omits the codec entirely, since the two dicts differ in
    # shape either way.  Equality fails if the codec, the kind tag, any field
    # name, or the path encoding changes.
    from lawvm.core.ir import COMMITTED_CONTRIBUTION_WRITE_ORIGIN_CODEC

    expected_preimage_root = timeline_identity_hash(
        {
            "codec": COMMITTED_CONTRIBUTION_WRITE_ORIGIN_CODEC,
            "kind": "committed_contribution",
            "compiled_occurrence_root": baseline.compiled_occurrence_root,
            "plan_value_root": baseline.plan_value_root,
            "plan_member_ref": baseline.plan_member_ref,
            "checked_transition_outcome_root": (baseline.checked_transition_outcome_root),
            "affecting_work_id": baseline.affecting_work_id,
            "affected_work_id": baseline.affected_work_id,
            "resolved_target_path": [[kind, label] for kind, label in baseline.resolved_target_path],
            "transition_instant": baseline.transition_instant,
            "state_revision": baseline.state_revision,
            "contribution_producer_root": baseline.contribution_producer_root,
        }
    )
    assert baseline.origin_root == expected_preimage_root


def test_core3_omits_the_evidence_roots_that_may_disagree() -> None:
    # transition_check_root and disposition_root are retained evidence that may
    # disagree; the origin commits to the checked relation, not to them.
    baseline = _origin_derivation().origin
    altered = _origin_derivation(
        _committed(
            transition_check_root=_root("check-other"),
            disposition_root=_root("disposition-other"),
        )
    ).origin
    assert altered.origin_root == baseline.origin_root
    assert not hasattr(altered, "transition_check_root")
    assert not hasattr(altered, "disposition_root")


def test_core3_refuses_a_producer_derived_from_another_terminal() -> None:
    terminal = _committed()
    other = _committed(
        input_unit_ref=_root("occ-9"),
        compiled_occurrence_root=_root("occ-9"),
        plan_member_ref=_root("member-9"),
    )
    foreign = derive_committed_contribution_version_producer(other)
    assert foreign.producer.producer_root != (
        derive_committed_contribution_version_producer(terminal).producer.producer_root
    )
    with pytest.raises(ValueError, match="does not belong to this committed terminal"):
        derive_committed_contribution_write_origin(terminal, foreign)


@pytest.mark.parametrize(
    "terminal, producer",
    [
        (_benign(), None),
        (object(), None),
        (None, None),
    ],
)
def test_core3_refuses_a_non_committed_terminal(
    terminal: object,
    producer: object,
) -> None:
    subject = _committed()
    with pytest.raises(TypeError, match="exact TimelineCommittedVersionInput"):
        derive_committed_contribution_write_origin(
            terminal,  # ty: ignore[invalid-argument-type]
            derive_committed_contribution_version_producer(subject),
        )


@pytest.mark.parametrize("producer", [object(), None, "producer"])
def test_core3_refuses_a_non_producer_derivation(producer: object) -> None:
    with pytest.raises(TypeError, match="exact TimelineCommittedContributionProducerDerivation"):
        derive_committed_contribution_write_origin(
            _committed(),
            producer,  # ty: ignore[invalid-argument-type]
        )


def test_core3_derivation_refuses_an_origin_with_a_foreign_producer_root() -> None:
    derivation = _origin_derivation()
    with pytest.raises(ValueError, match="does not carry the derived producer root"):
        TimelineCommittedContributionOriginDerivation(
            terminal_root=derivation.terminal_root,
            producer_root=_root("producer-other"),
            origin=derivation.origin,
        )


def test_core3_derivation_root_is_derived_and_immutable() -> None:
    derivation = _origin_derivation()
    assert derivation.derivation_root.startswith("sha256:")
    assert derivation.derivation_root == _origin_derivation().derivation_root
    with pytest.raises(dataclasses.FrozenInstanceError):
        derivation.derivation_root = _root("x")  # ty: ignore[invalid-assignment]
    for proposition in (
        "authorizes_mutation",
        "replay_authorized",
        "grants_execution_permit",
        "executes_operations",
    ):
        assert getattr(derivation, proposition) is False, proposition


def test_core3_derivation_is_not_a_declared_producer_population() -> None:
    # CORE-3 derives an origin only; it does not attach one to a version write.
    terminal = _committed()
    producer = derive_committed_contribution_version_producer(terminal).producer
    derivation = derive_committed_contribution_write_origin(
        terminal,
        derive_committed_contribution_version_producer(terminal),
    )
    assert isinstance(derivation.origin, CommittedContributionWriteOrigin)
    assert derivation.producer_root == producer.producer_root
    assert not hasattr(derivation, "candidate")
    population = TimelineDeclaredProducerPopulation(
        base=(),
        operation=(),
        temporal_event=(),
        migration=(),
        committed_contribution=(producer,),
    )
    assert population.writable_members() == (producer,)


# --- CORE-4: origin to candidate ----------------------------------------------


def _candidate_derivation(
    terminal: TimelineCommittedVersionInput | None = None,
) -> TimelineCommittedContributionCandidateDerivation:
    subject = _committed() if terminal is None else terminal
    producer = derive_committed_contribution_version_producer(subject)
    origin = derive_committed_contribution_write_origin(subject, producer)
    return derive_committed_contribution_candidate(subject, producer, origin)


def test_core4_projects_exactly_the_section_52_candidate_fields() -> None:
    terminal = _committed()
    producer = derive_committed_contribution_version_producer(terminal)
    origin = derive_committed_contribution_write_origin(terminal, producer)
    derivation = derive_committed_contribution_candidate(terminal, producer, origin)

    candidate = derivation.candidate
    facts = terminal.candidate_facts
    assert type(derivation) is TimelineCommittedContributionCandidateDerivation
    assert type(candidate) is ProvisionVersion
    assert candidate.effective == facts.effective == terminal.transition_instant
    assert candidate.enacted == "" and candidate.expires == ""
    assert candidate.variant_kind == "permanent"
    assert candidate.source is None
    assert candidate.operation_sequence == facts.operation_sequence == terminal.source_member_order
    assert candidate.applicability == ()
    assert candidate.content_hash == facts.content_hash
    assert candidate.replay_origin is origin.origin
    assert candidate.snapshot_ownership == "complete_subtree"
    landed = terminal.landed_section.to_ir_node()
    assert candidate.content is not landed
    assert candidate.content == landed
    assert derivation.terminal_root == terminal.terminal_root
    assert derivation.producer_root == producer.producer.producer_root
    assert derivation.origin_root == origin.origin.origin_root
    assert derivation.candidate_version_root.startswith("sha256:")
    assert derivation.derivation_root.startswith("sha256:")


def test_core4_carries_no_execution_or_operation_surface() -> None:
    derivation = _candidate_derivation()
    for proposition in (
        "authorizes_mutation",
        "replay_authorized",
        "grants_execution_permit",
        "executes_operations",
    ):
        assert getattr(derivation, proposition) is False, proposition
    for absent in (
        "op_id",
        "action",
        "operation",
        "executor",
        "confidence",
        "bind",
        "resolve",
        "_retarget_for_compilation",
        "from_operation",
        "_seal",
    ):
        assert not hasattr(derivation.candidate, absent), absent


def test_core4_candidate_version_root_commits_to_every_semantic_field() -> None:
    baseline = _candidate_derivation().candidate
    assert _candidate_derivation().candidate_version_root == _candidate_derivation().candidate_version_root

    for field_name, replacement in (
        ("effective", "2026-02-01"),
        ("enacted", "2026-01-01"),
        ("expires", "2027-01-01"),
        ("variant_kind", "temporary"),
        ("operation_sequence", 9),
        ("snapshot_ownership", "unresolved"),
    ):
        altered = dataclasses.replace(baseline, **{field_name: replacement})
        assert timeline_results._contribution_candidate_version_root(
            altered
        ) != timeline_results._contribution_candidate_version_root(baseline), field_name

    other_content = dataclasses.replace(
        baseline,
        content=_section("3", "other"),
        content_hash=irnode_content_hash(_section("3", "other")),
    )
    assert timeline_results._contribution_candidate_version_root(
        other_content
    ) != timeline_results._contribution_candidate_version_root(baseline)

    baseline_origin = baseline.replay_origin
    assert isinstance(baseline_origin, CommittedContributionWriteOrigin)
    other_origin = dataclasses.replace(
        baseline_origin,
        affecting_work_id="2026/999",
    )
    with_origin = dataclasses.replace(baseline, replay_origin=other_origin)
    assert timeline_results._contribution_candidate_version_root(
        with_origin
    ) != timeline_results._contribution_candidate_version_root(baseline)

    with_source = dataclasses.replace(
        baseline,
        source=OperationSource(statute_id="2026/87"),
    )
    with pytest.raises(ValueError, match="ruled empty absence"):
        TimelineCommittedContributionCandidateDerivation(
            terminal_root=_candidate_derivation().terminal_root,
            producer_root=_candidate_derivation().producer_root,
            origin_root=_candidate_derivation().origin_root,
            candidate=with_source,
        )


def test_core4_evidence_roots_do_not_change_the_candidate() -> None:
    baseline = _candidate_derivation().candidate
    altered = _candidate_derivation(
        _committed(
            transition_check_root=_root("check-other"),
            disposition_root=_root("disposition-other"),
        )
    ).candidate
    assert altered.replay_origin == baseline.replay_origin
    assert altered == baseline


def test_core4_refuses_non_positive_terminal_and_foreign_bindings() -> None:
    terminal = _committed()
    producer = derive_committed_contribution_version_producer(terminal)
    origin = derive_committed_contribution_write_origin(terminal, producer)
    other = _committed(
        input_unit_ref=_root("occ-9"),
        compiled_occurrence_root=_root("occ-9"),
        plan_member_ref=_root("member-9"),
    )
    foreign_producer = derive_committed_contribution_version_producer(other)
    foreign_origin = derive_committed_contribution_write_origin(other, foreign_producer)
    with pytest.raises(TypeError, match="exact TimelineCommittedVersionInput"):
        derive_committed_contribution_candidate(
            _benign(),  # ty: ignore[invalid-argument-type]
            producer,
            origin,
        )
    with pytest.raises(ValueError, match="does not belong to this committed terminal"):
        derive_committed_contribution_candidate(terminal, foreign_producer, origin)
    with pytest.raises(ValueError, match="does not belong to this committed terminal"):
        derive_committed_contribution_candidate(terminal, producer, foreign_origin)
    forged = copy.copy(terminal)
    object.__setattr__(forged, "contribution_occurrence_root", _root("forged"))
    with pytest.raises(ValueError, match="does not belong to this committed terminal"):
        derive_committed_contribution_candidate(forged, producer, origin)


@pytest.mark.parametrize("binding", [object(), None, "producer"])
def test_core4_refuses_a_non_producer_derivation(binding: object) -> None:
    terminal = _committed()
    origin = derive_committed_contribution_write_origin(
        terminal,
        derive_committed_contribution_version_producer(terminal),
    )
    with pytest.raises(
        TypeError,
        match="exact TimelineCommittedContributionProducerDerivation",
    ):
        derive_committed_contribution_candidate(
            terminal,
            binding,  # ty: ignore[invalid-argument-type]
            origin,
        )


@pytest.mark.parametrize("binding", [object(), None, "origin"])
def test_core4_refuses_a_non_origin_derivation(binding: object) -> None:
    terminal = _committed()
    producer = derive_committed_contribution_version_producer(terminal)
    with pytest.raises(
        TypeError,
        match="exact TimelineCommittedContributionOriginDerivation",
    ):
        derive_committed_contribution_candidate(
            terminal,
            producer,
            binding,  # ty: ignore[invalid-argument-type]
        )


def test_core4_derivation_refuses_a_candidate_with_a_foreign_origin_root() -> None:
    derivation = _candidate_derivation()
    with pytest.raises(ValueError, match="does not carry the derived origin root"):
        TimelineCommittedContributionCandidateDerivation(
            terminal_root=derivation.terminal_root,
            producer_root=derivation.producer_root,
            origin_root=_root("origin-other"),
            candidate=derivation.candidate,
        )


def test_core4_derivation_root_is_derived_and_immutable() -> None:
    derivation = _candidate_derivation()
    assert derivation.derivation_root == _candidate_derivation().derivation_root
    with pytest.raises(dataclasses.FrozenInstanceError):
        derivation.derivation_root = _root("x")  # ty: ignore[invalid-assignment]


# --- W1-1: candidate to primary subject/key -----------------------------------


def _primary_output_derivation(
    terminal: TimelineCommittedVersionInput | None = None,
) -> TimelineCommittedContributionPrimaryOutputDerivation:
    candidate = _candidate_derivation(terminal)
    return derive_committed_contribution_primary_output(
        producer=derive_committed_contribution_version_producer(
            _committed() if terminal is None else terminal
        ).producer,
        candidate_derivation=candidate,
    )


def test_w1_1_projects_one_qualified_primary_output_row() -> None:
    terminal = _committed()
    candidate = _candidate_derivation(terminal)
    producer = derive_committed_contribution_version_producer(terminal)
    derivation = derive_committed_contribution_primary_output(
        producer=producer.producer,
        candidate_derivation=candidate,
    )

    assert type(derivation) is TimelineCommittedContributionPrimaryOutputDerivation
    assert derivation.producer_root == producer.producer.producer_root
    assert derivation.candidate_version_root == _provision_version_root(candidate.candidate)
    assert derivation.address.path == terminal.resolved_target_path
    subject = derivation.output_subject
    assert type(subject) is TimelineCommittedContributionPrimaryOutputSubject
    assert subject.address == derivation.address
    assert subject.contribution_occurrence_root == producer.producer.contribution_occurrence_root
    assert subject.candidate_version_root == derivation.candidate_version_root
    assert subject.identity_root.startswith("sha256:")
    output_key = derivation.output_key
    assert output_key.output_role is TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
    assert output_key.producer_root == derivation.producer_root
    assert output_key.output_subject_identity_root == subject.identity_root
    assert output_key.address == derivation.address
    assert output_key.final_version_root == derivation.candidate_version_root
    assert derivation.derivation_root.startswith("sha256:")


def test_w1_1_subject_and_output_key_bind_occurrence_and_candidate() -> None:
    first = _committed()
    second = _committed(
        input_unit_ref=_root("occ-other"),
        compiled_occurrence_root=_root("occ-other"),
        plan_member_ref=_root("member-other"),
    )
    rows = [_primary_output_derivation(terminal) for terminal in (first, second)]
    assert rows[0].output_subject.identity_root != rows[1].output_subject.identity_root
    assert rows[0].output_key.key_root != rows[1].output_key.key_root
    assert first.landed_section.to_ir_node() == second.landed_section.to_ir_node()


def test_w1_1_refuses_foreign_bindings() -> None:
    terminal = _committed()
    candidate = _candidate_derivation(terminal)
    producer = derive_committed_contribution_version_producer(terminal)
    other = _committed(
        input_unit_ref=_root("occ-9"),
        compiled_occurrence_root=_root("occ-9"),
        plan_member_ref=_root("member-9"),
    )
    foreign_producer = derive_committed_contribution_version_producer(other)
    with pytest.raises(TypeError, match="exact CommittedContributionVersionProducer"):
        derive_committed_contribution_primary_output(
            producer=_benign(),  # ty: ignore[invalid-argument-type]
            candidate_derivation=candidate,
        )
    with pytest.raises(
        TypeError,
        match="exact TimelineCommittedContributionCandidateDerivation",
    ):
        derive_committed_contribution_primary_output(
            producer=producer.producer,
            candidate_derivation=object(),  # ty: ignore[invalid-argument-type]
        )
    with pytest.raises(ValueError, match="does not match the candidate derivation"):
        derive_committed_contribution_primary_output(
            producer=foreign_producer.producer,
            candidate_derivation=candidate,
        )
    with pytest.raises(ValueError, match="must bind the checked target path"):
        derive_committed_contribution_primary_output(
            producer=producer.producer,
            candidate_derivation=candidate,
            address=LegalAddress(path=(("section", "999"),)),
        )


def test_w1_1_derivation_root_is_derived_and_immutable() -> None:
    derivation = _primary_output_derivation()
    assert derivation.derivation_root == _primary_output_derivation().derivation_root
    with pytest.raises(dataclasses.FrozenInstanceError):
        derivation.derivation_root = _root("x")  # ty: ignore[invalid-assignment]


# --- W1-2: qualified row to workspace/final map --------------------------------


def _positive_account(
    terminal: TimelineCommittedVersionInput | None = None,
) -> TimelineCheckedTransitionHistoryInputAccount:
    committed = _committed() if terminal is None else terminal
    return _account((committed,), ())


def _zero_output_account(
    terminal: TimelineCommittedVersionInput | None = None,
) -> TimelineCheckedTransitionHistoryInputAccount:
    committed = _committed() if terminal is None else terminal
    return _account((committed, _benign(), _exclusion(), _unresolved()), ())


def _contribution_land_fixture(
    *,
    history_account: TimelineCheckedTransitionHistoryInputAccount | None = None,
    declare_history: bool = True,
) -> tuple[
    TimelineCommittedVersionInput,
    CommittedContributionVersionProducer,
    TimelineCommittedContributionCandidateDerivation,
    LegalAddress,
    TimelineMapWorkspace,
]:
    if history_account is None:
        terminal = _committed()
        account = _positive_account(terminal)
    else:
        account = history_account
        committed = tuple(
            item
            for item in (*account.member_terminals, *account.account_residual_terminals)
            if type(item) is TimelineCommittedVersionInput
        )
        assert len(committed) == 1
        terminal = committed[0]
    producer_derivation = derive_committed_contribution_version_producer(terminal)
    origin = derive_committed_contribution_write_origin(terminal, producer_derivation)
    candidate = derive_committed_contribution_candidate(terminal, producer_derivation, origin)
    address = LegalAddress(path=terminal.resolved_target_path)
    workspace = TimelineMapWorkspace(input_account_root=terminal.terminal_root)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(),
            operation=(),
            temporal_event=(),
            migration=(),
            committed_contribution=(producer_derivation.producer,),
        )
    )
    if declare_history:
        workspace.declare_contribution_zero_output_terminals(account)
    return (
        terminal,
        producer_derivation.producer,
        candidate,
        address,
        workspace,
    )


def _qualified_contribution_primary(
    producer: CommittedContributionVersionProducer,
    candidate: TimelineCommittedContributionCandidateDerivation,
    address: LegalAddress | None = None,
) -> TimelineCommittedContributionPrimaryOutputDerivation:
    return derive_committed_contribution_primary_output(
        producer=producer,
        candidate_derivation=candidate,
        address=address,
    )


def _land_contribution_primary(
    workspace: TimelineMapWorkspace,
    producer: CommittedContributionVersionProducer,
    candidate: TimelineCommittedContributionCandidateDerivation,
    address: LegalAddress,
) -> TimelineCommittedContributionPrimaryOutputDerivation:
    qualified = _qualified_contribution_primary(producer, candidate, address)
    workspace.land_committed_contribution_primary(
        qualified_output=qualified,
        address=address,
        version=candidate.candidate,
        producer=producer,
    )
    return qualified


def test_w1_2_lands_once_and_independent_checker_agrees() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    qualified = _land_contribution_primary(workspace, producer, candidate, address)
    with pytest.raises(TimelineOutputKeyCollisionError):
        workspace.land_committed_contribution_primary(
            qualified_output=qualified,
            address=address,
            version=candidate.candidate,
            producer=producer,
        )
    bundle = workspace.finish()
    verification = verify_timeline_frozen_output(bundle.frozen_product)
    assert type(verification) is TimelineOutputVerificationAgreement
    row = bundle.produced_version_population.rows[0]
    assert row.output_role is TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
    assert row.output_subject.identity_root == qualified.output_subject.identity_root
    assert row.output_key.key_root == qualified.output_key.key_root


def test_w1_2_refuses_a_non_qualified_row() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    with pytest.raises(
        TypeError,
        match="exact TimelineCommittedContributionPrimaryOutputDerivation",
    ):
        workspace.land_committed_contribution_primary(
            qualified_output=object(),  # ty: ignore[invalid-argument-type]
            address=address,
            version=candidate.candidate,
            producer=producer,
        )


def _contribution_frozen_product() -> TimelineFrozenOutputProduct:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    _land_contribution_primary(workspace, producer, candidate, address)
    return workspace.finish().frozen_product


def _zero_output_frozen_product() -> TimelineFrozenOutputProduct:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture(
        history_account=_zero_output_account()
    )
    _land_contribution_primary(workspace, producer, candidate, address)
    return workspace.finish().frozen_product


def _mutated_contribution_frozen_product(
    product: TimelineFrozenOutputProduct,
    *,
    mutate: Any,
    mutate_address: Any | None = None,
) -> TimelineFrozenOutputProduct:
    """Recompute every one-output commitment after a contribution final-version mutation."""

    serving = json.loads(product.serving_value_map_projection)
    final_version = serving["timelines"][0]["versions"][0]
    mutate(final_version)
    final_commitment = _hash_root(final_version)

    account = json.loads(product.output_account.canonical_preimage)
    produced = account["produced_outputs"]
    row = produced["rows"][0]
    if mutate_address is not None:
        mutate_address(row["address"])
        serving["timelines"][0]["address"] = json.loads(_canonical_bytes(row["address"]))
    row["final_version"] = json.loads(_canonical_bytes(final_version))
    row["initial_version_commitment"] = final_commitment
    row["final_version_commitment"] = final_commitment
    producer_member = next(
        member
        for member in account["declared_population"]["partitions"]["committed_contribution"]
        if member["producer_root"] == row["producer_root"]
    )
    subject_root = _hash_root(
        {
            "schema": "timeline.produced_version_output_subject.internal.v3",
            "output_role": row["output_role"],
            "address": row["address"],
            "intrinsic_facts": {
                "contribution_occurrence_root": (producer_member["contribution_occurrence_root"]),
                "candidate_version_root": final_commitment,
            },
        }
    )
    row["output_subject"]["identity_root"] = subject_root
    output_id = _hash_root(
        {
            "schema": "timeline.output_key.internal.v2",
            "producer_root": row["producer_root"],
            "output_role": row["output_role"],
            "output_subject_identity_root": row["output_subject"]["identity_root"],
            "address": row["address"],
            "final_version_root": final_commitment,
        }
    )
    row["output_occurrence_id"] = output_id
    row_identity = _hash_root(
        {
            "schema": "timeline.produced_version_row_identity.internal.v4",
            "output_key_root": output_id,
        }
    )
    row["row_identity"] = row_identity
    producer_body = {
        "kind": "committed_contribution",
        "contribution_occurrence_root": producer_member["contribution_occurrence_root"],
    }
    row_root = _hash_root(
        {
            "schema": "timeline.produced_version_row.internal.v4",
            "row_identity": row_identity,
            "output_key_root": output_id,
            "producer": producer_body,
            "output_role": row["output_role"],
            "output_subject_identity_root": row["output_subject"]["identity_root"],
            "address": row["address"],
            "initial_version_root": final_commitment,
            "final_version": final_version,
            "enrichment_chain_root": None,
        }
    )
    row["row_root"] = row_root
    produced["population_root"] = _hash_root(
        {
            "schema": "timeline.produced_version_population.internal.v3",
            "row_roots": [row_root],
        }
    )
    terminal = produced["output_occurrence_terminals"][0]
    terminal["output_occurrence_id"] = output_id
    terminal["version_commitment"] = final_commitment

    if "contribution_version_index" in account:
        origin = final_version.get("replay_origin")
        if isinstance(origin, dict) and origin.get("kind") == "committed_contribution" and "origin_root" in origin:
            index_item = {
                "schema": "timeline.committed_contribution_version_index_item.internal.v1",
                "origin_root": origin["origin_root"],
                "producer_root": row["producer_root"],
                "output_key_root": output_id,
                "address_path": row["address"]["path"],
                "population_coordinate": 0,
                "version_root": final_commitment,
                "snapshot_ownership": "complete_subtree",
                "placement_row_root": row_root,
            }
            index_item["item_root"] = _hash_root(index_item)
            account["contribution_version_index"] = {
                "schema": "timeline.contribution_version_index.internal.v1",
                "index_items": [index_item],
            }

    join = next(item for item in account["production_joins"]["joins"] if item["producer_root"] == row["producer_root"])
    join["produced_rows"] = [{"row_identity": row_identity, "row_root": row_root}]
    _recompute_production_join_roots(account)

    value_preimage = json.loads(product.root_inventory.value_map.canonical_preimage)
    value_preimage["timelines"][0]["final_version_commitments"] = [final_commitment]
    value_root = _hash_root(value_preimage)
    occurrence_preimage = json.loads(product.root_inventory.occurrence_mapping.canonical_preimage)
    placement = occurrence_preimage["placements"][0]
    placement["output_occurrence_id"] = output_id
    placement["final_version_commitment"] = final_commitment
    occurrence_root = _hash_root(occurrence_preimage)
    account["value_map_root"] = value_root
    account["occurrence_mapping_root"] = occurrence_root

    receipt = account["reconciliation_receipts"]["receipts"][0]
    receipt["output_occurrence_id"] = output_id
    receipt["final_version_commitment"] = final_commitment
    receipt["produced_row_identity"] = row_identity
    receipt["produced_row_root"] = row_root
    receipt["map_occurrence_root"] = _hash_root(
        {
            "schema": "timeline.final_output_occurrence.internal.v2",
            "address": placement["address"],
            "output_key_root": output_id,
            "final_version_root": final_commitment,
        }
    )
    _recompute_reconciliation_roots(account)

    section_names = (
        "declared_population",
        "production_joins",
        "produced_outputs",
        "transformations",
        "writer_coordinate_receipts",
        "reconciliation_receipts",
        "standalone_planning_inputs",
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account)
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **{name: _canonical_bytes(account[name]) for name in section_names},
        canonical_preimage=account_preimage,
        checked_history_input_expectation=(
            product.output_account.checked_history_input_expectation
        ),
        checked_history_composition_expectation=(
            product.output_account.checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            product.output_account.ordinary_history_composition_expectation
        ),
    )
    old_inventory = product.root_inventory
    value_bytes = _canonical_bytes(value_preimage)
    occurrence_bytes = _canonical_bytes(occurrence_preimage)
    forged_inventory = _raw_carrier(
        TimelineOutputRootInventory,
        value_map=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.value_map.domain,
            schema=old_inventory.value_map.schema,
            profile=old_inventory.value_map.profile,
            canonical_preimage=value_bytes,
            baseline_root=value_root,
        ),
        occurrence_mapping=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.occurrence_mapping.domain,
            schema=old_inventory.occurrence_mapping.schema,
            profile=old_inventory.occurrence_mapping.profile,
            canonical_preimage=occurrence_bytes,
            baseline_root=occurrence_root,
        ),
        output_account=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.output_account.domain,
            schema=old_inventory.output_account.schema,
            profile=old_inventory.output_account.profile,
            canonical_preimage=account_preimage,
            baseline_root=_hash_root(account),
        ),
    )
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=_canonical_bytes(serving),
        placement_relation_projection=occurrence_bytes,
        output_account=forged_account,
        root_inventory=forged_inventory,
    )


_FABRICATED_CONTRIBUTION_SOURCE = {
    "authority_layer": "enacted",
    "branch_id": "",
    "effective": "2026-01-01",
    "legal_status": "commenced",
    "scenario_id": "",
    "source_anchor": None,
    "statute_id": "2026/999",
}

_OPERATION_REPLAY_ORIGIN_REPLACEMENT = {
    "action": None,
    "declared_destination": None,
    "landed_target": None,
    "original_target": None,
    "resolved_effective": None,
}


@pytest.mark.parametrize(
    ("mutant", "expected_code"),
    (
        ("nonempty-enacted", TimelineOutputVerificationDisagreementCode.OUTPUT_KEY),
        ("fabricated-source", TimelineOutputVerificationDisagreementCode.OUTPUT_KEY),
        ("wrong-ownership", TimelineOutputVerificationDisagreementCode.OUTPUT_KEY),
        ("wrong-target-join", TimelineOutputVerificationDisagreementCode.PLACEMENT),
        ("temporary-variant", TimelineOutputVerificationDisagreementCode.OUTPUT_KEY),
        ("nonempty-applicability", TimelineOutputVerificationDisagreementCode.OUTPUT_KEY),
        ("wrong-effective", TimelineOutputVerificationDisagreementCode.OUTPUT_KEY),
        ("operation-origin", TimelineOutputVerificationDisagreementCode.OUTPUT_KEY),
        ("zero-content-root", TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH),
    ),
)
def test_frozen_contribution_checker_refuses_root_coherent_malformed_versions(
    mutant: str,
    expected_code: TimelineOutputVerificationDisagreementCode,
) -> None:
    """Grammar-only checks used to agree with STOP-review contribution mutants."""

    product = _contribution_frozen_product()
    assert type(verify_timeline_frozen_output(product)) is TimelineOutputVerificationAgreement

    def mutate(version: dict[str, object]) -> None:
        if mutant == "nonempty-enacted":
            version["enacted"] = "2026-01-02"
        elif mutant == "fabricated-source":
            version["source"] = dict(_FABRICATED_CONTRIBUTION_SOURCE)
        elif mutant == "wrong-ownership":
            version["snapshot_ownership"] = "node_only"
        elif mutant == "wrong-target-join":
            pass
        elif mutant == "temporary-variant":
            version["variant_kind"] = "temporary"
        elif mutant == "nonempty-applicability":
            version["applicability"] = [["territory", ["FI"]]]
        elif mutant == "wrong-effective":
            version["effective"] = "2099-01-01"
        elif mutant == "operation-origin":
            version["replay_origin"] = dict(_OPERATION_REPLAY_ORIGIN_REPLACEMENT)
        elif mutant == "zero-content-root":
            version["content_root"] = "0" * 64
        else:
            raise AssertionError(f"unknown mutant {mutant!r}")

    forged = _mutated_contribution_frozen_product(
        product,
        mutate=mutate,
        mutate_address=(
            (lambda address: address.__setitem__("path", [["section", "999"]]))
            if mutant == "wrong-target-join"
            else None
        ),
    )
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        expected_code,
    )


def test_frozen_account_lists_committed_terminal_facts_for_candidate_reconstruction() -> None:
    terminal, _producer, candidate, _address, workspace = _contribution_land_fixture()
    _land_contribution_primary(workspace, _producer, candidate, _address)
    product = workspace.finish().frozen_product
    account = json.loads(product.output_account.canonical_preimage)
    history = account["checked_transition_history_input"]
    assert history["schema"] == "timeline.checked_transition_history_input.frozen.v4"
    assert history["benign_terminals"] == []
    assert history["exclusion_terminals"] == []
    assert history["history_input_account_root"] == (_positive_account(terminal).history_input_account_root)
    assert history["profile_id"] == terminal.profile_id
    assert history["affecting_work_id"] == terminal.affecting_work_id
    assert history["affected_work_id"] == terminal.affected_work_id
    assert history["member_terminal_roots"] == [terminal.terminal_root]
    assert history["account_residual_terminal_roots"] == []
    assert history["contribution_occurrence_roots"] == [terminal.contribution_occurrence_root]
    assert len(history["committed_terminals"]) == 1
    row = history["committed_terminals"][0]
    assert row["contribution_occurrence_root"] == terminal.contribution_occurrence_root
    assert row["compiled_occurrence_root"] == terminal.compiled_occurrence_root
    assert row["input_unit_ref"] == terminal.input_unit_ref
    assert row["transition_check_root"] == terminal.transition_check_root
    assert row["landed_section_root"] == terminal.landed_section_root
    assert row["transition_instant"] == terminal.transition_instant
    assert row["source_member_order"] == terminal.source_member_order
    assert row["expires"] == ""
    assert row["variant_kind"] == "permanent"
    assert row["landed_section"] == terminal.landed_section.to_ir_node().to_jsonable_dict()
    assert row["candidate_version_root"] == candidate.candidate_version_root
    origin = candidate.candidate.replay_origin
    assert type(origin) is CommittedContributionWriteOrigin
    serving = json.loads(product.serving_value_map_projection)
    produced = serving["timelines"][0]["versions"][0]
    assert produced["replay_origin"]["origin_root"] == origin.origin_root
    assert produced["content"] == row["landed_section"]
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_temporary_committed_contribution_freezes_and_verifies() -> None:
    terminal = _committed(source_expiry="2027-01-01")
    account = _positive_account(terminal)
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture(
        history_account=account
    )
    _land_contribution_primary(workspace, producer, candidate, address)
    product = workspace.finish().frozen_product
    frozen_account = json.loads(product.output_account.canonical_preimage)
    history = frozen_account["checked_transition_history_input"]
    row = history["committed_terminals"][0]
    assert row["expires"] == "2027-01-01"
    assert row["variant_kind"] == "temporary"
    serving = json.loads(product.serving_value_map_projection)
    produced = serving["timelines"][0]["versions"][0]
    assert produced["expires"] == "2027-01-01"
    assert produced["variant_kind"] == "temporary"
    assert type(verify_timeline_frozen_output(product)) is (
        TimelineOutputVerificationAgreement
    )


def test_frozen_contribution_checker_refuses_hash_coherent_content_swap() -> None:
    product = _contribution_frozen_product()
    replacement_text = "matching-contribution"
    replacement_digest = hashlib.sha256(replacement_text.encode("utf-8")).hexdigest()

    def mutate(version: dict[str, Any]) -> None:
        version["content"] = {
            "kind": "section",
            "label": "3",
            "text": replacement_text,
            "attrs": {},
            "children": [],
        }
        version["content_root"] = replacement_digest

    forged = _mutated_contribution_frozen_product(product, mutate=mutate)
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def test_frozen_checker_refuses_expiry_variant_disagreement() -> None:
    product = _contribution_frozen_product()
    account = json.loads(product.output_account.canonical_preimage)
    history = account["checked_transition_history_input"]
    row = history["committed_terminals"][0]
    assert row["expires"] == ""
    row["variant_kind"] = "temporary"
    forged = _forge_contribution_account_product(product, account)
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    assert disagreement.path.endswith(".variant_kind")


def _forged_committed_listing_matching_version_product(
    product: TimelineFrozenOutputProduct,
    *,
    replacement_text: str = "matching-contribution",
) -> TimelineFrozenOutputProduct:
    """Forge the committed-terminal listing together with a matching version."""

    replacement_digest = hashlib.sha256(replacement_text.encode("utf-8")).hexdigest()

    def mutate(version: dict[str, Any]) -> None:
        version["content"] = {
            "kind": "section",
            "label": "3",
            "text": replacement_text,
            "attrs": {},
            "children": [],
        }
        version["content_root"] = replacement_digest

    forged_version = _mutated_contribution_frozen_product(product, mutate=mutate)
    account = json.loads(forged_version.output_account.canonical_preimage)
    history = account["checked_transition_history_input"]
    assert type(history) is dict
    terminals = history["committed_terminals"]
    assert type(terminals) is list and terminals
    row = terminals[0]
    assert type(row) is dict
    serving = json.loads(forged_version.serving_value_map_projection)
    produced = serving["timelines"][0]["versions"][0]
    origin = produced["replay_origin"]
    assert type(origin) is dict
    row["landed_section"] = {
        "kind": "section",
        "label": "3",
        "text": replacement_text,
        "attrs": {},
        "children": [],
    }
    row["candidate_version_root"] = timeline_identity_hash(
        {
            "schema": "timeline.committed_contribution_candidate_version.internal.v1",
            "effective": row["transition_instant"],
            "enacted": "",
            "expires": "",
            "variant_kind": "permanent",
            "content_hash": replacement_digest,
            "operation_sequence": row["source_member_order"],
            "applicability_count": 0,
            "source": None,
            "snapshot_ownership": "complete_subtree",
            "replay_origin_root": origin["origin_root"],
        }
    )
    return _forge_contribution_account_product(forged_version, account)


def test_frozen_checker_refuses_forged_listing_with_matching_produced_version() -> None:
    """Listing+version pairs must be the reconstruction of frozen CORE-1 facts."""

    product = _contribution_frozen_product()
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)
    forged = _forged_committed_listing_matching_version_product(product)
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    assert disagreement.path.endswith(".landed_section_root")


def _forged_hash_coherent_landed_section_root_product(
    product: TimelineFrozenOutputProduct,
) -> TimelineFrozenOutputProduct:
    """Swap landed_section_root and recompute every enclosing listing root."""

    account = json.loads(product.output_account.canonical_preimage)
    history = account["checked_transition_history_input"]
    assert type(history) is dict
    terminals = history["committed_terminals"]
    assert type(terminals) is list and terminals
    row = terminals[0]
    assert type(row) is dict
    honest = _committed()
    assert row["landed_section_root"] == honest.landed_section_root
    assert history["member_terminal_roots"] == [honest.terminal_root]
    forged_landed_root = _root("forged-landed-section-root")
    assert forged_landed_root != honest.landed_section_root
    forged_terminal_root = _hash_root(
        {
            "schema": "timeline.history_input_terminal.internal.v1",
            "species": "committed_version",
            "profile_id": row["profile_id"],
            "source_terminal_kind": row["source_terminal_kind"],
            "input_unit_ref": row["input_unit_ref"],
            "input_owner_ref": row["input_owner_ref"],
            "contribution_occurrence_root": row["contribution_occurrence_root"],
            "transition_check_root": row["transition_check_root"],
            "disposition_root": row["disposition_root"],
            "landed_section_root": forged_landed_root,
            "checked_postcondition_root": row["checked_postcondition_root"],
            "returned_afterstate_root": row["returned_afterstate_root"],
            "candidate_facts_root": honest.candidate_facts.facts_root,
        }
    )
    row["landed_section_root"] = forged_landed_root
    history["member_terminal_roots"] = [forged_terminal_root]
    source_roots = history["source_account_roots"]
    assert type(source_roots) is dict
    member_population_root = _hash_root(
        {
            "schema": "timeline.history_input_terminal_population.internal.v1",
            "stage": "member",
            "count": 1,
            "terminal_roots": [forged_terminal_root],
        }
    )
    residual_population_root = _hash_root(
        {
            "schema": "timeline.history_input_terminal_population.internal.v1",
            "stage": "account_residual",
            "count": 0,
            "terminal_roots": [],
        }
    )
    source_account_roots_root = _hash_root(
        {
            "schema": "timeline.checked_transition_source_account_roots.internal.v1",
            "checked_input_account_root": source_roots["checked_input_account_root"],
            "checked_closure_root": source_roots["checked_closure_root"],
            "checked_plan_account_root": source_roots["checked_plan_account_root"],
            "plan_value_root": source_roots["plan_value_root"],
            "checked_transition_root": source_roots["checked_transition_root"],
            "checked_disposition_root": source_roots["checked_disposition_root"],
        }
    )
    history["history_input_account_root"] = _hash_root(
        {
            "schema": "timeline.checked_transition_history_input_account.internal.v1",
            "profile_id": history["profile_id"],
            "affecting_work_id": history["affecting_work_id"],
            "affected_work_id": history["affected_work_id"],
            "member_terminal_count": 1,
            "account_residual_terminal_count": 0,
            "committed_version_terminal_count": 1,
            "benign_no_write_terminal_count": 0,
            "proved_exclusion_terminal_count": 0,
            "unresolved_required_effect_terminal_count": 0,
            "invalid_or_unreadable_terminal_count": 0,
            "member_terminal_population_root": member_population_root,
            "account_residual_terminal_population_root": residual_population_root,
            "contribution_occurrence_roots": history["contribution_occurrence_roots"],
            "influence_account_root": history["influence_account_root"],
            "source_account_roots_root": source_account_roots_root,
        }
    )
    return _forge_contribution_account_product(product, account)


def test_frozen_checker_refuses_hash_coherent_landed_section_root_swap() -> None:
    """landed_section_root must reconstruct from the frozen landed IR JSON."""

    product = _contribution_frozen_product()
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)
    forged = _forged_hash_coherent_landed_section_root_product(product)
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    assert disagreement.path.endswith(".landed_section_root")


def _recompute_frozen_history_input_account_root(history: dict[str, Any]) -> str:
    source_roots = history["source_account_roots"]
    assert type(source_roots) is dict
    member_roots = history["member_terminal_roots"]
    residual_roots = history["account_residual_terminal_roots"]
    assert type(member_roots) is list
    assert type(residual_roots) is list
    stubs = history["zero_output_terminals"]
    assert type(stubs) is list
    committed = history["committed_terminals"]
    assert type(committed) is list
    member_population_root = _hash_root(
        {
            "schema": "timeline.history_input_terminal_population.internal.v1",
            "stage": "member",
            "count": len(member_roots),
            "terminal_roots": member_roots,
        }
    )
    residual_population_root = _hash_root(
        {
            "schema": "timeline.history_input_terminal_population.internal.v1",
            "stage": "account_residual",
            "count": len(residual_roots),
            "terminal_roots": residual_roots,
        }
    )
    source_account_roots_root = _hash_root(
        {
            "schema": "timeline.checked_transition_source_account_roots.internal.v1",
            "checked_input_account_root": source_roots["checked_input_account_root"],
            "checked_closure_root": source_roots["checked_closure_root"],
            "checked_plan_account_root": source_roots["checked_plan_account_root"],
            "plan_value_root": source_roots["plan_value_root"],
            "checked_transition_root": source_roots["checked_transition_root"],
            "checked_disposition_root": source_roots["checked_disposition_root"],
        }
    )
    return _hash_root(
        {
            "schema": "timeline.checked_transition_history_input_account.internal.v1",
            "profile_id": history["profile_id"],
            "affecting_work_id": history["affecting_work_id"],
            "affected_work_id": history["affected_work_id"],
            "member_terminal_count": len(member_roots),
            "account_residual_terminal_count": len(residual_roots),
            "committed_version_terminal_count": len(committed),
            "benign_no_write_terminal_count": sum(1 for stub in stubs if stub["species"] == "benign"),
            "proved_exclusion_terminal_count": sum(1 for stub in stubs if stub["species"] == "exclusion"),
            "unresolved_required_effect_terminal_count": sum(1 for stub in stubs if stub["species"] == "unresolved"),
            "invalid_or_unreadable_terminal_count": 0,
            "member_terminal_population_root": member_population_root,
            "account_residual_terminal_population_root": residual_population_root,
            "contribution_occurrence_roots": history["contribution_occurrence_roots"],
            "influence_account_root": history["influence_account_root"],
            "source_account_roots_root": source_account_roots_root,
        }
    )


def _forged_hash_coherent_zero_output_terminal_root_product(
    product: TimelineFrozenOutputProduct,
    *,
    species: str,
) -> TimelineFrozenOutputProduct:
    """Swap one zero-output stub root and recompute every enclosing listing hash."""

    account = json.loads(product.output_account.canonical_preimage)
    history = account["checked_transition_history_input"]
    assert type(history) is dict
    stubs = history["zero_output_terminals"]
    assert type(stubs) is list
    section = account["contribution_zero_output_receipts"]
    assert type(section) is dict
    terminals = section["terminals"]
    receipts = section["receipts"]
    assert type(terminals) is list
    assert type(receipts) is list
    forged_root = _root(f"forged-{species}-terminal-root")
    honest_root: str | None = None
    for stub in stubs:
        assert type(stub) is dict
        if stub["species"] != species:
            continue
        honest_root = stub["terminal_root"]
        assert type(honest_root) is str
        assert forged_root != honest_root
        stub["terminal_root"] = forged_root
        break
    else:
        raise AssertionError(f"expected a {species} zero-output terminal")
    assert honest_root is not None
    for row in (*terminals, *receipts):
        assert type(row) is dict
        if row["terminal_root"] != honest_root:
            continue
        row["terminal_root"] = forged_root
        if "receipt_root" not in row:
            continue
        row["receipt_root"] = timeline_identity_hash(
            {
                "schema": row["schema"],
                "terminal_root": row["terminal_root"],
                "source_terminal_kind": row["source_terminal_kind"],
                "species": row["species"],
                "influence_count": row["influence_count"],
            }
        )
    stubs.sort(key=lambda row: str(row["terminal_root"]))
    terminals.sort(key=lambda row: str(row["terminal_root"]))
    receipts.sort(key=lambda row: str(row["terminal_root"]))
    member_roots = history["member_terminal_roots"]
    residual_roots = history["account_residual_terminal_roots"]
    assert type(member_roots) is list
    assert type(residual_roots) is list
    history["member_terminal_roots"] = [forged_root if root == honest_root else root for root in member_roots]
    history["account_residual_terminal_roots"] = [
        forged_root if root == honest_root else root for root in residual_roots
    ]
    history["history_input_account_root"] = _recompute_frozen_history_input_account_root(history)
    return _forge_contribution_account_product(product, account)


@pytest.mark.parametrize("species", ("benign", "exclusion"))
def test_frozen_checker_refuses_hash_coherent_zero_output_terminal_root_swap(
    species: str,
) -> None:
    """Benign/exclusion terminal_root must reconstruct from frozen CORE-1 fields."""

    product = _zero_output_frozen_product()
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)
    forged = _forged_hash_coherent_zero_output_terminal_root_product(
        product,
        species=species,
    )
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    assert disagreement.path.endswith(".terminal_root")


def test_frozen_checker_refuses_same_species_exclusion_kind_swap() -> None:
    """Stub/receipt exclusion kind must join the reconstructed CORE-1 terminal.

    Same-species substitution (excluded_applicability → excluded_history_domain)
    with preserved terminal_root, staged populations, and account root is a
    false agreement unless this join holds. Astra Checkpoint-2 witness.
    """

    product = _zero_output_frozen_product()
    assert type(verify_timeline_frozen_output(product)) is TimelineOutputVerificationAgreement
    account = json.loads(product.output_account.canonical_preimage)
    history = account["checked_transition_history_input"]
    assert type(history) is dict
    stubs = history["zero_output_terminals"]
    assert type(stubs) is list
    section = account["contribution_zero_output_receipts"]
    assert type(section) is dict
    terminals = section["terminals"]
    receipts = section["receipts"]
    assert type(terminals) is list
    assert type(receipts) is list
    swapped = "excluded_history_domain"
    honest_root: str | None = None
    for stub in stubs:
        assert type(stub) is dict
        if stub["species"] != "exclusion":
            continue
        assert stub["source_terminal_kind"] == "excluded_applicability"
        honest_root = stub["terminal_root"]
        assert type(honest_root) is str
        stub["source_terminal_kind"] = swapped
        break
    else:
        raise AssertionError("expected an exclusion zero-output terminal")
    assert honest_root is not None
    for row in terminals:
        assert type(row) is dict
        if row["terminal_root"] != honest_root:
            continue
        row["source_terminal_kind"] = swapped
    for receipt in receipts:
        assert type(receipt) is dict
        if receipt["terminal_root"] != honest_root:
            continue
        receipt["source_terminal_kind"] = swapped
        receipt["receipt_root"] = timeline_identity_hash(
            {
                "schema": receipt["schema"],
                "terminal_root": receipt["terminal_root"],
                "source_terminal_kind": receipt["source_terminal_kind"],
                "species": receipt["species"],
                "influence_count": receipt["influence_count"],
            }
        )
    forged = _forge_contribution_account_product(product, account)
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    assert disagreement.path.endswith(".source_terminal_kind")


def test_frozen_contribution_checker_refuses_hash_coherent_origin_swap() -> None:
    product = _contribution_frozen_product()
    forged_occurrence = _root("forged-compiled-occurrence")

    def mutate(version: dict[str, Any]) -> None:
        origin = version["replay_origin"]
        assert type(origin) is dict
        origin["compiled_occurrence_root"] = forged_occurrence
        origin["origin_root"] = timeline_identity_hash(
            {
                "codec": origin["codec"],
                "kind": origin["kind"],
                "compiled_occurrence_root": origin["compiled_occurrence_root"],
                "plan_value_root": origin["plan_value_root"],
                "plan_member_ref": origin["plan_member_ref"],
                "checked_transition_outcome_root": origin["checked_transition_outcome_root"],
                "affecting_work_id": origin["affecting_work_id"],
                "affected_work_id": origin["affected_work_id"],
                "resolved_target_path": origin["resolved_target_path"],
                "transition_instant": origin["transition_instant"],
                "state_revision": origin["state_revision"],
                "contribution_producer_root": origin["contribution_producer_root"],
            }
        )

    forged = _mutated_contribution_frozen_product(product, mutate=mutate)
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def test_frozen_contribution_checker_refuses_content_bytes_without_matching_digest() -> None:
    product = _contribution_frozen_product()

    def mutate(version: dict[str, Any]) -> None:
        content = version["content"]
        assert type(content) is dict
        children = content["children"]
        assert type(children) is list
        child = children[0]
        assert type(child) is dict
        child["text"] = "mutated-without-digest"

    forged = _mutated_contribution_frozen_product(product, mutate=mutate)
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    assert disagreement.path.endswith(".content_root")


def test_w1_2_refuses_wrong_address() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    qualified = _qualified_contribution_primary(producer, candidate, address)
    wrong_address = LegalAddress(path=(("section", "999"),))
    with pytest.raises(ValueError, match="address mismatch"):
        workspace.land_committed_contribution_primary(
            qualified_output=qualified,
            address=wrong_address,
            version=candidate.candidate,
            producer=producer,
        )


def test_w1_2_refuses_address_that_does_not_join_origin() -> None:
    _terminal, producer, candidate, _address, workspace = _contribution_land_fixture()
    wrong_address = LegalAddress(path=(("section", "999"),))
    version_root = _provision_version_root(candidate.candidate)
    subject = TimelineCommittedContributionPrimaryOutputSubject(
        address=wrong_address,
        contribution_occurrence_root=producer.contribution_occurrence_root,
        candidate_version_root=version_root,
    )
    output_key = OutputKey(
        producer_root=producer.producer_root,
        output_role=TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY,
        output_subject_identity_root=subject.identity_root,
        address=wrong_address,
        final_version_root=version_root,
    )
    qualified = TimelineCommittedContributionPrimaryOutputDerivation(
        producer_root=producer.producer_root,
        candidate_version_root=version_root,
        address=wrong_address,
        output_subject=subject,
        output_key=output_key,
    )
    with pytest.raises(ValueError, match="origin.resolved_target_path"):
        workspace.land_committed_contribution_primary(
            qualified_output=qualified,
            address=wrong_address,
            version=candidate.candidate,
            producer=producer,
        )


def test_w1_2_refuses_mismatched_candidate() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    qualified = _qualified_contribution_primary(producer, candidate, address)
    other_version = dataclasses.replace(
        candidate.candidate,
        effective="2027-01-01",
    )
    with pytest.raises(ValueError, match="candidate mismatch"):
        workspace.land_committed_contribution_primary(
            qualified_output=qualified,
            address=address,
            version=other_version,
            producer=producer,
        )


def test_w1_2_refuses_mismatched_producer() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    qualified = _qualified_contribution_primary(producer, candidate, address)
    other = _committed(
        input_unit_ref=_root("occ-foreign"),
        compiled_occurrence_root=_root("occ-foreign"),
        plan_member_ref=_root("member-foreign"),
    )
    foreign_producer = derive_committed_contribution_version_producer(other).producer
    with pytest.raises(ValueError, match="producer root mismatch"):
        workspace.land_committed_contribution_primary(
            qualified_output=qualified,
            address=address,
            version=candidate.candidate,
            producer=foreign_producer,
        )


def test_w1_2_refuses_mismatched_subject() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    honest = _qualified_contribution_primary(producer, candidate, address)
    wrong_address = LegalAddress(path=(("section", "999"),))
    subject = TimelineCommittedContributionPrimaryOutputSubject(
        address=wrong_address,
        contribution_occurrence_root=producer.contribution_occurrence_root,
        candidate_version_root=honest.candidate_version_root,
    )
    output_key = OutputKey(
        producer_root=producer.producer_root,
        output_role=TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY,
        output_subject_identity_root=subject.identity_root,
        address=address,
        final_version_root=honest.candidate_version_root,
    )
    qualified = TimelineCommittedContributionPrimaryOutputDerivation(
        producer_root=producer.producer_root,
        candidate_version_root=honest.candidate_version_root,
        address=address,
        output_subject=subject,
        output_key=output_key,
    )
    with pytest.raises(ValueError, match="subject mismatch"):
        workspace.land_committed_contribution_primary(
            qualified_output=qualified,
            address=address,
            version=candidate.candidate,
            producer=producer,
        )


def test_w1_2_refuses_mismatched_key() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    honest = _qualified_contribution_primary(producer, candidate, address)
    wrong_address = LegalAddress(path=(("section", "999"),))
    output_key = OutputKey(
        producer_root=producer.producer_root,
        output_role=TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY,
        output_subject_identity_root=honest.output_subject.identity_root,
        address=wrong_address,
        final_version_root=honest.candidate_version_root,
    )
    qualified = TimelineCommittedContributionPrimaryOutputDerivation(
        producer_root=producer.producer_root,
        candidate_version_root=honest.candidate_version_root,
        address=address,
        output_subject=honest.output_subject,
        output_key=output_key,
    )
    with pytest.raises(ValueError, match="key mismatch"):
        workspace.land_committed_contribution_primary(
            qualified_output=qualified,
            address=address,
            version=candidate.candidate,
            producer=producer,
        )


def test_w1_2_refuses_second_output_from_same_producer() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    _land_contribution_primary(workspace, producer, candidate, address)
    second_version = dataclasses.replace(
        candidate.candidate,
        effective="2027-01-01",
    )
    second_candidate = TimelineCommittedContributionCandidateDerivation(
        terminal_root=candidate.terminal_root,
        producer_root=candidate.producer_root,
        origin_root=candidate.origin_root,
        candidate=second_version,
    )
    second_qualified = derive_committed_contribution_primary_output(
        producer=producer,
        candidate_derivation=second_candidate,
        address=address,
    )
    with pytest.raises(ValueError, match="exactly one primary output"):
        workspace.land_committed_contribution_primary(
            qualified_output=second_qualified,
            address=address,
            version=second_version,
            producer=producer,
        )


def test_w1_3_finish_freezes_contribution_version_index() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    _land_contribution_primary(workspace, producer, candidate, address)
    bundle = workspace.finish()
    account = json.loads(bundle.frozen_product.output_account.canonical_preimage)
    assert "contribution_version_index" in account
    items = contribution_index_items(bundle.produced_version_population.rows)
    assert len(items) == 1
    assert type(items[0]) is TimelineCommittedContributionVersionIndexItem
    projected = account["contribution_version_index"]["index_items"][0]
    assert projected["item_root"] == items[0].item_root
    assert projected["origin_root"] == items[0].origin_root
    assert projected["producer_root"] == producer.producer_root
    assert projected["placement_row_root"] == items[0].placement_row_root
    assert projected["snapshot_ownership"] == "complete_subtree"
    verification = verify_timeline_frozen_output(bundle.frozen_product)
    assert type(verification) is TimelineOutputVerificationAgreement


def test_w1_3_frozen_checker_refuses_stale_index_origin_root() -> None:
    product = _contribution_frozen_product()
    account = json.loads(product.output_account.canonical_preimage)
    item = account["contribution_version_index"]["index_items"][0]
    item["origin_root"] = _root("foreign-origin")
    item["item_root"] = _hash_root(
        {
            "schema": item["schema"],
            "origin_root": item["origin_root"],
            "producer_root": item["producer_root"],
            "output_key_root": item["output_key_root"],
            "address_path": item["address_path"],
            "population_coordinate": item["population_coordinate"],
            "version_root": item["version_root"],
            "snapshot_ownership": item["snapshot_ownership"],
            "placement_row_root": item["placement_row_root"],
        }
    )
    section_names = (
        "declared_population",
        "production_joins",
        "produced_outputs",
        "transformations",
        "writer_coordinate_receipts",
        "reconciliation_receipts",
        "standalone_planning_inputs",
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account)
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **{name: _canonical_bytes(account[name]) for name in section_names},
        canonical_preimage=account_preimage,
        checked_history_input_expectation=(
            product.output_account.checked_history_input_expectation
        ),
        checked_history_composition_expectation=(
            product.output_account.checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            product.output_account.ordinary_history_composition_expectation
        ),
    )
    old_inventory = product.root_inventory
    forged_inventory = _raw_carrier(
        TimelineOutputRootInventory,
        value_map=old_inventory.value_map,
        occurrence_mapping=old_inventory.occurrence_mapping,
        output_account=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.output_account.domain,
            schema=old_inventory.output_account.schema,
            profile=old_inventory.output_account.profile,
            canonical_preimage=account_preimage,
            baseline_root=_hash_root(account),
        ),
    )
    forged = _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=product.serving_value_map_projection,
        placement_relation_projection=product.placement_relation_projection,
        output_account=forged_account,
        root_inventory=forged_inventory,
    )
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def test_w1_3_frozen_checker_refuses_missing_index_for_contribution() -> None:
    product = _contribution_frozen_product()
    account = json.loads(product.output_account.canonical_preimage)
    del account["contribution_version_index"]
    section_names = (
        "declared_population",
        "production_joins",
        "produced_outputs",
        "transformations",
        "writer_coordinate_receipts",
        "reconciliation_receipts",
        "standalone_planning_inputs",
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account)
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **{name: _canonical_bytes(account[name]) for name in section_names},
        canonical_preimage=account_preimage,
        checked_history_input_expectation=(
            product.output_account.checked_history_input_expectation
        ),
        checked_history_composition_expectation=(
            product.output_account.checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            product.output_account.ordinary_history_composition_expectation
        ),
    )
    old_inventory = product.root_inventory
    forged = _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=product.serving_value_map_projection,
        placement_relation_projection=product.placement_relation_projection,
        output_account=forged_account,
        root_inventory=_raw_carrier(
            TimelineOutputRootInventory,
            value_map=old_inventory.value_map,
            occurrence_mapping=old_inventory.occurrence_mapping,
            output_account=_raw_carrier(
                TimelineOutputRootInventoryEntry,
                domain=old_inventory.output_account.domain,
                schema=old_inventory.output_account.schema,
                profile=old_inventory.output_account.profile,
                canonical_preimage=account_preimage,
                baseline_root=_hash_root(account),
            ),
        ),
    )
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def _forge_contribution_account_product(
    product: TimelineFrozenOutputProduct,
    account: dict[str, object],
) -> TimelineFrozenOutputProduct:
    section_names = (
        "declared_population",
        "production_joins",
        "produced_outputs",
        "transformations",
        "writer_coordinate_receipts",
        "reconciliation_receipts",
        "standalone_planning_inputs",
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account)
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **{name: _canonical_bytes(account[name]) for name in section_names},
        canonical_preimage=account_preimage,
        checked_history_input_expectation=(
            product.output_account.checked_history_input_expectation
        ),
        checked_history_composition_expectation=(
            product.output_account.checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            product.output_account.ordinary_history_composition_expectation
        ),
    )
    old_inventory = product.root_inventory
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=product.serving_value_map_projection,
        placement_relation_projection=product.placement_relation_projection,
        output_account=forged_account,
        root_inventory=_raw_carrier(
            TimelineOutputRootInventory,
            value_map=old_inventory.value_map,
            occurrence_mapping=old_inventory.occurrence_mapping,
            output_account=_raw_carrier(
                TimelineOutputRootInventoryEntry,
                domain=old_inventory.output_account.domain,
                schema=old_inventory.output_account.schema,
                profile=old_inventory.output_account.profile,
                canonical_preimage=account_preimage,
                baseline_root=_hash_root(account),
            ),
        ),
    )


def test_w1_4_finish_freezes_zero_output_receipts() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture(
        history_account=_zero_output_account()
    )
    zero_terminals = contribution_zero_output_terminals_from_account(_zero_output_account())
    _land_contribution_primary(workspace, producer, candidate, address)
    alone = _contribution_frozen_product()
    alone_account = json.loads(alone.output_account.canonical_preimage)
    bundle = workspace.finish()
    account = json.loads(bundle.frozen_product.output_account.canonical_preimage)
    assert "contribution_zero_output_receipts" in account
    assert "checked_transition_history_input" in account
    section = account["contribution_zero_output_receipts"]
    receipts = contribution_zero_output_receipts_from_terminals(zero_terminals)
    assert len(section["receipts"]) == 3
    assert section["influence_count"] == 1
    assert {row["species"] for row in section["receipts"]} == {
        "benign",
        "exclusion",
        "unresolved",
    }
    assert [row["receipt_root"] for row in section["receipts"]] == [receipt.receipt_root for receipt in receipts]
    assert type(receipts[0]) is TimelineCommittedContributionZeroOutputReceipt
    history = account["checked_transition_history_input"]
    assert history["zero_output_terminals"] == section["terminals"]
    benign = _benign()
    exclusion = _exclusion()
    assert history["schema"] == "timeline.checked_transition_history_input.frozen.v4"
    assert history["benign_terminals"] == [
        {
            "profile_id": benign.profile_id,
            "source_terminal_kind": benign.source_terminal_kind.value,
            "input_unit_ref": benign.input_unit_ref,
            "input_owner_ref": benign.input_owner_ref,
            "compiled_occurrence_root": benign.compiled_occurrence_root,
            "plan_value_root": benign.plan_value_root,
            "plan_member_ref": benign.plan_member_ref,
            "checked_transition_outcome_root": benign.checked_transition_outcome_root,
            "transition_check_root": benign.transition_check_root,
            "disposition_root": benign.disposition_root,
            "idempotence_account_root": benign.idempotence_account_root,
            "affecting_work_id": benign.affecting_work_id,
            "affected_work_id": benign.affected_work_id,
            "resolved_target_path": [list(step) for step in benign.resolved_target_path],
            "transition_instant": benign.transition_instant,
            "state_revision": benign.state_revision,
            "source_member_order": benign.source_member_order,
        }
    ]
    assert history["exclusion_terminals"] == [
        {
            "profile_id": exclusion.profile_id,
            "source_terminal_kind": exclusion.source_terminal_kind.value,
            "input_unit_ref": exclusion.input_unit_ref,
            "input_owner_ref": exclusion.input_owner_ref,
            "compiled_occurrence_root": exclusion.compiled_occurrence_root,
            "exclusion_relation_root": exclusion.exclusion_relation_root,
            "affecting_work_id": exclusion.affecting_work_id,
            "affected_work_id": exclusion.affected_work_id,
            "source_member_order": exclusion.source_member_order,
        }
    ]
    unresolved_stubs = [stub for stub in history["zero_output_terminals"] if stub["species"] == "unresolved"]
    assert unresolved_stubs
    for stub in unresolved_stubs:
        assert set(stub) == {"terminal_root", "source_terminal_kind", "species"}
    assert alone_account["contribution_zero_output_receipts"]["receipts"] == []
    assert alone_account["checked_transition_history_input"]["zero_output_terminals"] == []
    assert alone_account["checked_transition_history_input"]["benign_terminals"] == []
    assert alone_account["checked_transition_history_input"]["exclusion_terminals"] == []
    assert alone.output_account.canonical_preimage != bundle.frozen_product.output_account.canonical_preimage
    verification = verify_timeline_frozen_output(bundle.frozen_product)
    assert type(verification) is TimelineOutputVerificationAgreement
    empty_verification = verify_timeline_frozen_output(alone)
    assert type(empty_verification) is TimelineOutputVerificationAgreement


def test_w1_4_frozen_checker_refuses_dropped_receipts() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture(
        history_account=_zero_output_account()
    )
    _land_contribution_primary(workspace, producer, candidate, address)
    product = workspace.finish().frozen_product
    account = json.loads(product.output_account.canonical_preimage)
    account["contribution_zero_output_receipts"]["receipts"] = []
    account["contribution_zero_output_receipts"]["influence_count"] = 0
    forged = _forge_contribution_account_product(product, account)
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def test_w1_4_frozen_checker_refuses_wipe_both_when_account_lists_rows() -> None:
    """Account-owned non-positive rows plus empty frozen receipts disagree."""

    _terminal, producer, candidate, address, workspace = _contribution_land_fixture(
        history_account=_zero_output_account()
    )
    _land_contribution_primary(workspace, producer, candidate, address)
    product = workspace.finish().frozen_product
    account = json.loads(product.output_account.canonical_preimage)
    history_terminals = account["checked_transition_history_input"]["zero_output_terminals"]
    assert {row["species"] for row in history_terminals} == {
        "benign",
        "exclusion",
        "unresolved",
    }
    account["contribution_zero_output_receipts"]["terminals"] = []
    account["contribution_zero_output_receipts"]["receipts"] = []
    account["contribution_zero_output_receipts"]["influence_count"] = 0
    forged = _forge_contribution_account_product(product, account)
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def test_w1_4_empty_account_and_empty_receipts_agree() -> None:
    product = _contribution_frozen_product()
    account = json.loads(product.output_account.canonical_preimage)
    history = account["checked_transition_history_input"]
    assert history["zero_output_terminals"] == []
    assert history["benign_terminals"] == []
    assert history["exclusion_terminals"] == []
    assert account["contribution_zero_output_receipts"]["receipts"] == []
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement


def test_w1_4_frozen_checker_refuses_missing_section_for_contribution() -> None:
    product = _contribution_frozen_product()
    account = json.loads(product.output_account.canonical_preimage)
    assert account["contribution_zero_output_receipts"]["receipts"] == []
    del account["contribution_zero_output_receipts"]
    forged = _forge_contribution_account_product(product, account)
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def test_w1_4_frozen_checker_refuses_missing_history_input_for_contribution() -> None:
    product = _contribution_frozen_product()
    account = json.loads(product.output_account.canonical_preimage)
    del account["checked_transition_history_input"]
    forged = _forge_contribution_account_product(product, account)
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def test_w1_4_finish_refuses_undeclared_history_account() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture(declare_history=False)
    _land_contribution_primary(workspace, producer, candidate, address)
    with pytest.raises(
        ValueError,
        match="checked-history output requires retained Core-neutral wave accounts",
    ):
        workspace.finish()


def test_w1_4_declare_refuses_terminal_tuple() -> None:
    _terminal, _producer, _candidate, _address, workspace = _contribution_land_fixture(declare_history=False)
    with pytest.raises(TypeError, match="Core-neutral"):
        workspace.declare_contribution_zero_output_terminals((_committed(),))  # ty: ignore[invalid-argument-type]


def test_w1_4_declare_refuses_occurrence_root_mismatch() -> None:
    _terminal, _producer, _candidate, _address, workspace = _contribution_land_fixture(declare_history=False)
    foreign = _committed(transition_instant="2026-02-01")
    with pytest.raises(ValueError, match="occurrence roots"):
        workspace.declare_contribution_zero_output_terminals(_positive_account(foreign))


def test_w1_4_declare_refuses_core1_disagreement() -> None:
    terminal, _producer, _candidate, _address, workspace = _contribution_land_fixture(declare_history=False)
    corrupted = _tampered(
        _positive_account(terminal),
        "committed_version_terminal_count",
        99,
    )
    with pytest.raises(ValueError, match="CORE-1 agreement"):
        workspace.declare_contribution_zero_output_terminals(corrupted)


def test_w1_4_receipt_refuses_species_that_does_not_join_kind() -> None:
    benign = _benign()
    assert contribution_zero_output_species_for_source_terminal_kind(benign.source_terminal_kind) == "benign"
    with pytest.raises(ValueError, match="must join source_terminal_kind"):
        TimelineCommittedContributionZeroOutputReceipt(
            terminal_root=benign.terminal_root,
            source_terminal_kind=benign.source_terminal_kind,
            species="unresolved",
            influence_count=1,
        )


def test_w1_4_frozen_checker_refuses_species_kind_swap() -> None:
    """Carried species must join source_terminal_kind; coherent swaps refuse."""

    _terminal, producer, candidate, address, workspace = _contribution_land_fixture(
        history_account=_zero_output_account()
    )
    _land_contribution_primary(workspace, producer, candidate, address)
    product = workspace.finish().frozen_product
    account = json.loads(product.output_account.canonical_preimage)
    section = account["contribution_zero_output_receipts"]
    history_terminals = account["checked_transition_history_input"]["zero_output_terminals"]
    for index, terminal in enumerate(section["terminals"]):
        if terminal["species"] != "benign":
            continue
        terminal["species"] = "unresolved"
        history_terminals[index]["species"] = "unresolved"
        receipt = section["receipts"][index]
        receipt["species"] = "unresolved"
        receipt["influence_count"] = 1
        receipt["receipt_root"] = timeline_identity_hash(
            {
                "schema": receipt["schema"],
                "terminal_root": receipt["terminal_root"],
                "source_terminal_kind": receipt["source_terminal_kind"],
                "species": receipt["species"],
                "influence_count": receipt["influence_count"],
            }
        )
        break
    else:
        raise AssertionError("expected a benign zero-output terminal")
    section["influence_count"] = sum(receipt["influence_count"] for receipt in section["receipts"])
    forged = _forge_contribution_account_product(product, account)
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def _contribution_candidate_version() -> tuple[str, ProvisionVersion, LegalAddress]:
    terminal = _committed()
    producer_derivation = derive_committed_contribution_version_producer(terminal)
    origin = derive_committed_contribution_write_origin(terminal, producer_derivation)
    candidate = derive_committed_contribution_candidate(terminal, producer_derivation, origin)
    address = LegalAddress(path=terminal.resolved_target_path)
    return terminal.terminal_root, candidate.candidate, address


_ALIEN_WRITER_REFUSAL = "land_committed_contribution_primary"


def test_base_seed_refuses_contribution_origin() -> None:
    input_root, version, address = _contribution_candidate_version()
    base_producer = BaseVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
        ),
        base_occurrence_root=_root("base-occ"),
        terminal_receipt_root=_root("base-receipt"),
        seed_kind="structural",
    )
    workspace = TimelineMapWorkspace(input_account_root=input_root)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(base_producer,),
            operation=(),
            temporal_event=(),
            migration=(),
            committed_contribution=(),
        )
    )
    with pytest.raises(TypeError, match=_ALIEN_WRITER_REFUSAL):
        workspace.seed_base_structural_version(
            address=address,
            version=version,
            producer=base_producer,
        )


def test_base_title_or_facet_seed_refuses_contribution_origin() -> None:
    input_root, version, address = _contribution_candidate_version()
    base_producer = BaseVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
        ),
        base_occurrence_root=_root("base-occ"),
        terminal_receipt_root=_root("base-receipt"),
        seed_kind="title_or_facet",
    )
    workspace = TimelineMapWorkspace(input_account_root=input_root)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(base_producer,),
            operation=(),
            temporal_event=(),
            migration=(),
            committed_contribution=(),
        )
    )
    with pytest.raises(TypeError, match=_ALIEN_WRITER_REFUSAL):
        workspace.seed_base_title_or_facet_version(
            address=address,
            version=version,
            producer=base_producer,
        )


def test_temporal_event_refuses_contribution_origin() -> None:
    from lawvm.core.timeline_occurrence import TemporalEventVersionProducer

    input_root, version, address = _contribution_candidate_version()
    temporal_producer = TemporalEventVersionProducer(
        event_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=0,
        ),
        event_occurrence_root=_root("event-occ"),
    )
    workspace = TimelineMapWorkspace(input_account_root=input_root)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(),
            operation=(),
            temporal_event=(temporal_producer,),
            migration=(),
            committed_contribution=(),
        )
    )
    with pytest.raises(TypeError, match=_ALIEN_WRITER_REFUSAL):
        workspace.land_temporal_event_output(
            address=address,
            version=version,
            event_occurrence_ref=temporal_producer.event_occurrence_ref,
            event_occurrence_root=temporal_producer.event_occurrence_root,
        )


def test_enrich_landed_version_refuses_contribution_after_version() -> None:
    from lawvm.core.timeline_occurrence import TemporalEventVersionProducer

    input_root, contribution_version, address = _contribution_candidate_version()
    base_version = _operation_consumer_version()
    base_producer = BaseVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
        ),
        base_occurrence_root=_root("base-occ"),
        terminal_receipt_root=_root("base-receipt"),
        seed_kind="structural",
    )
    temporal_producer = TemporalEventVersionProducer(
        event_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=0,
        ),
        event_occurrence_root=_root("event-occ"),
    )
    workspace = TimelineMapWorkspace(input_account_root=input_root)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(base_producer,),
            operation=(),
            temporal_event=(temporal_producer,),
            migration=(),
            committed_contribution=(),
        )
    )
    workspace.seed_base_structural_version(
        address=address,
        version=base_version,
        producer=base_producer,
    )
    with pytest.raises(TypeError, match=_ALIEN_WRITER_REFUSAL):
        workspace.enrich_landed_version(
            address=address,
            occurrence_handle=0,
            before_version=base_version,
            after_version=contribution_version,
            temporal_event_producer=temporal_producer,
            creator_producer_root=base_producer.producer_root,
        )


def test_enrich_landed_version_refuses_contribution_before_version() -> None:
    from lawvm.core.timeline_occurrence import TemporalEventVersionProducer

    terminal, producer, candidate, address, _workspace = _contribution_land_fixture()
    temporal_producer = TemporalEventVersionProducer(
        event_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=terminal.terminal_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=0,
        ),
        event_occurrence_root=_root("event-occ"),
    )
    workspace = TimelineMapWorkspace(input_account_root=terminal.terminal_root)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(),
            operation=(),
            temporal_event=(temporal_producer,),
            migration=(),
            committed_contribution=(producer,),
        )
    )
    _land_contribution_primary(workspace, producer, candidate, address)
    with pytest.raises(TypeError, match=_ALIEN_WRITER_REFUSAL):
        workspace.enrich_landed_version(
            address=address,
            occurrence_handle=0,
            before_version=candidate.candidate,
            after_version=candidate.candidate,
            temporal_event_producer=temporal_producer,
            creator_producer_root=producer.producer_root,
        )


@pytest.mark.parametrize(
    "land_method",
    (
        "land_operation_primary",
        "land_payload_descendant",
        "land_renumber_source",
        "land_renumber_destination",
        "land_ancestor_derived_descendant",
    ),
)
def test_operation_landings_refuse_contribution_origin(land_method: str) -> None:
    from lawvm.core.timeline_occurrence import OperationVersionProducer

    input_root, version, address = _contribution_candidate_version()
    operation_producer = OperationVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
        ),
        operation_occurrence_root=_root("op-occ"),
        execution_terminal_receipt_root=_root("exec-receipt"),
        candidate_occurrence_root=_root("candidate-occ"),
    )
    workspace = TimelineMapWorkspace(input_account_root=input_root)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(),
            operation=(operation_producer,),
            temporal_event=(),
            migration=(),
            committed_contribution=(),
        )
    )
    land = getattr(workspace, land_method)
    with pytest.raises(TypeError, match=_ALIEN_WRITER_REFUSAL):
        land(
            address=address,
            version=version,
            occurrence_coordinate=0,
            candidate_occurrence_root=operation_producer.candidate_occurrence_root,
            operation_occurrence_root=operation_producer.operation_occurrence_root,
            execution_terminal_receipt_root=(operation_producer.execution_terminal_receipt_root),
        )


def test_contribution_primary_refuses_operation_origin() -> None:
    _terminal, producer, candidate, address, workspace = _contribution_land_fixture()
    qualified = _qualified_contribution_primary(producer, candidate, address)
    operation_version = _operation_consumer_version()
    with pytest.raises(TypeError, match="CommittedContributionWriteOrigin"):
        workspace.land_committed_contribution_primary(
            qualified_output=qualified,
            address=address,
            version=operation_version,
            producer=producer,
        )


def test_contribution_free_operation_finish_remains_byte_stable() -> None:
    import tests.test_timeline_frozen_output_product as frozen

    bundle, version = frozen._finish_one()
    verification = verify_timeline_frozen_output(bundle.frozen_product)
    assert type(verification) is TimelineOutputVerificationAgreement
    projection = _intrinsic_final_version_projection(version)
    assert "kind" not in projection["replay_origin"]


# --- the closed origin union on ProvisionVersion ------------------------------


def test_provision_version_admits_both_exact_origin_species() -> None:
    committed = _origin_derivation().origin
    operation = ProvisionWriteOrigin.from_operation(
        LegalOperation(
            op_id="test:replace",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "3"),)),
            payload=_section("3"),
        ),
        LegalAddress(path=(("section", "3"),)),
    )
    assert (
        type(ProvisionVersion(effective="2026-01-01", replay_origin=committed).replay_origin)
        is CommittedContributionWriteOrigin
    )
    assert type(ProvisionVersion(effective="2026-01-01", replay_origin=operation).replay_origin) is ProvisionWriteOrigin
    assert ProvisionVersion(effective="2026-01-01", replay_origin=None).replay_origin is None


@pytest.mark.parametrize(
    "value",
    [object(), "origin", 3, (), {"kind": "committed_contribution"}],
)
def test_provision_version_refuses_an_unknown_origin_shape(value: object) -> None:
    # There is no operation-decoder fallback: an unknown shape is refused, not
    # retried as an operation origin.
    with pytest.raises(TypeError, match="must be exactly"):
        ProvisionVersion(
            effective="2026-01-01",
            replay_origin=value,  # ty: ignore[invalid-argument-type]
        )


def test_committed_origin_refuses_a_subclass_of_itself() -> None:
    # Exact-type membership, not isinstance: a subclass is a different species
    # and must not be admitted as this one.
    origin = _origin_derivation().origin
    values = {
        name: getattr(origin, name)
        for name in (
            "compiled_occurrence_root",
            "plan_value_root",
            "plan_member_ref",
            "checked_transition_outcome_root",
            "affecting_work_id",
            "affected_work_id",
            "resolved_target_path",
            "transition_instant",
            "state_revision",
            "contribution_producer_root",
        )
    }

    class _Subclass(CommittedContributionWriteOrigin):  # ty: ignore[subclass-of-final-class]
        pass

    with pytest.raises(TypeError, match="must be exactly"):
        ProvisionVersion(effective="2026-01-01", replay_origin=_Subclass(**values))


def test_operation_origin_refuses_a_subclass_of_itself() -> None:
    operation = ProvisionWriteOrigin.from_operation(
        LegalOperation(
            op_id="test:replace",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "3"),)),
            payload=_section("3"),
        ),
        LegalAddress(path=(("section", "3"),)),
    )

    class _Subclass(ProvisionWriteOrigin):
        pass

    with pytest.raises(TypeError, match="must be exactly"):
        ProvisionVersion(
            effective="2026-01-01",
            replay_origin=_Subclass(
                op_id=operation.op_id,
                action=operation.action,
                original_target=operation.original_target,
                landed_target=operation.landed_target,
                declared_destination=operation.declared_destination,
                resolved_effective=operation.resolved_effective,
            ),
        )


@pytest.mark.parametrize(
    "field_name, value",
    [
        ("compiled_occurrence_root", "not-a-root"),
        ("compiled_occurrence_root", ""),
        ("plan_value_root", "sha256:short"),
        ("plan_member_ref", " padded "),
        ("plan_member_ref", ""),
        ("affecting_work_id", ""),
        ("affected_work_id", "  "),
        ("contribution_producer_root", "sha1:" + "a" * 40),
    ],
)
def test_committed_origin_refuses_malformed_text_and_roots(
    field_name: str,
    value: object,
) -> None:
    origin = _origin_derivation().origin
    values = {
        name: getattr(origin, name)
        for name in (
            "compiled_occurrence_root",
            "plan_value_root",
            "plan_member_ref",
            "checked_transition_outcome_root",
            "affecting_work_id",
            "affected_work_id",
            "resolved_target_path",
            "transition_instant",
            "state_revision",
            "contribution_producer_root",
        )
    }
    values[field_name] = value
    with pytest.raises(TypeError):
        CommittedContributionWriteOrigin(**values)


@pytest.mark.parametrize(
    "field_name, value, exception",
    [
        ("resolved_target_path", (), ValueError),
        ("resolved_target_path", ("section",), TypeError),
        ("resolved_target_path", (("section",),), TypeError),
        ("resolved_target_path", ((" section ", "3"),), TypeError),
        ("transition_instant", "2026-1-1", ValueError),
        ("transition_instant", "2026-13-01", ValueError),
        # 10 characters and parses, but as an ISO week date meaning
        # 2025-12-29; the producing terminal round-trips and refuses it.
        ("transition_instant", "2026-W01-1", ValueError),
        ("state_revision", -1, ValueError),
        ("state_revision", True, ValueError),
    ],
)
def test_committed_origin_refuses_malformed_path_date_and_revision(
    field_name: str,
    value: object,
    exception: type[Exception],
) -> None:
    origin = _origin_derivation().origin
    values = {
        name: getattr(origin, name)
        for name in (
            "compiled_occurrence_root",
            "plan_value_root",
            "plan_member_ref",
            "checked_transition_outcome_root",
            "affecting_work_id",
            "affected_work_id",
            "resolved_target_path",
            "transition_instant",
            "state_revision",
            "contribution_producer_root",
        )
    }
    values[field_name] = value
    with pytest.raises(exception):
        CommittedContributionWriteOrigin(**values)


def test_committed_origin_root_is_not_caller_supplied() -> None:
    origin = _origin_derivation().origin
    with pytest.raises(TypeError):
        CommittedContributionWriteOrigin(
            compiled_occurrence_root=origin.compiled_occurrence_root,
            plan_value_root=origin.plan_value_root,
            plan_member_ref=origin.plan_member_ref,
            checked_transition_outcome_root=origin.checked_transition_outcome_root,
            affecting_work_id=origin.affecting_work_id,
            affected_work_id=origin.affected_work_id,
            resolved_target_path=origin.resolved_target_path,
            transition_instant=origin.transition_instant,
            state_revision=origin.state_revision,
            contribution_producer_root=origin.contribution_producer_root,
            origin_root=_root("forged"),  # ty: ignore[unknown-argument]
        )


def test_absence_write_binding_refuses_committed_contribution_origin() -> None:
    """Operation-only absence binding must not read a contribution origin.

    ``TimelineAbsenceWriteBinding.from_version`` authorizes selected-absence
    admission from an exact operation write-origin.  A committed-contribution
    origin has no ``op_id``, action, or compile seal, so the binding path must
    treat it as absent and return ``None`` rather than misreading operation
    fields that the contribution species does not carry.
    """

    contribution = _origin_derivation().origin
    version = ProvisionVersion(
        effective="2026-01-01",
        replay_origin=contribution,
    )
    assert (
        TimelineAbsenceWriteBinding.from_version(
            LegalAddress(path=(("section", "1"),)),
            version,
        )
        is None
    )


# --- origin-union consumer dispositions (carry vs refuse) --------------------


def _contribution_consumer_origin(*, affecting_work_id: str = "2026/87") -> CommittedContributionWriteOrigin:
    return _origin_derivation(_committed(affecting_work_id=affecting_work_id)).origin


def _contribution_consumer_version(
    *,
    affecting_work_id: str = "2026/87",
    origin: CommittedContributionWriteOrigin | None = None,
    operation_sequence: int = 0,
) -> ProvisionVersion:
    content = _section("3")
    return ProvisionVersion(
        effective="2026-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
        replay_origin=origin or _contribution_consumer_origin(affecting_work_id=affecting_work_id),
        snapshot_ownership="complete_subtree",
        operation_sequence=operation_sequence,
    )


def _operation_consumer_version(*, statute_id: str = "2026/87") -> ProvisionVersion:
    content = _section("3")
    address = LegalAddress(path=(("section", "3"),))
    operation = LegalOperation(
        op_id="test:replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=address,
        payload=content,
        source=OperationSource(statute_id=statute_id),
    )
    origin = ProvisionWriteOrigin.from_operation(operation, address)
    return ProvisionVersion(
        effective="2026-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
        source=OperationSource(statute_id=statute_id),
        replay_origin=origin,
        snapshot_ownership="complete_subtree",
    )


def _select_consumer_versions(rows: tuple[ProvisionVersion, ...]):
    return select_active_version_ex(
        ProvisionTimeline(
            address=LegalAddress(path=(("section", "3"),)),
            versions=rows,
        ),
        as_of="2026-01-01",
    )


def test_candidate_state_distinguishes_contribution_origins_and_none() -> None:
    a = _contribution_consumer_version(affecting_work_id="2026/87")
    b = _contribution_consumer_version(affecting_work_id="2026/999")
    absent = dataclasses.replace(a, replay_origin=None)
    origin_a = a.replay_origin
    origin_b = b.replay_origin
    assert type(origin_a) is CommittedContributionWriteOrigin
    assert type(origin_b) is CommittedContributionWriteOrigin
    assert origin_a.origin_root != origin_b.origin_root
    assert _candidate_state(a) != _candidate_state(b)
    assert _candidate_state(a) != _candidate_state(absent)
    assert _candidate_state(b) != _candidate_state(absent)


def test_selection_reports_conflict_for_distinct_contribution_affecting_works() -> None:
    a = _contribution_consumer_version(affecting_work_id="2026/87")
    b = _contribution_consumer_version(affecting_work_id="2026/999")
    forward = _select_consumer_versions((a, b))
    reverse = _select_consumer_versions((b, a))
    assert forward.selection_status == "ambiguous_equal_rank"
    assert reverse.selection_status == "ambiguous_equal_rank"
    assert forward.version is None
    assert reverse.version is None


def test_selection_identity_distinguishes_contribution_origins_and_none() -> None:
    a = _contribution_consumer_version(affecting_work_id="2026/87")
    b = _contribution_consumer_version(affecting_work_id="2026/999")
    absent = dataclasses.replace(a, replay_origin=None)
    assert _version_identity(a) != _version_identity(b)
    assert _version_identity(a) != _version_identity(absent)
    assert _version_identity(b) != _version_identity(absent)


def test_frozen_intrinsic_projection_tags_contribution_origin() -> None:
    version = _contribution_consumer_version()
    origin = version.replay_origin
    assert type(origin) is CommittedContributionWriteOrigin
    projection = _intrinsic_final_version_projection(version)
    replay = projection["replay_origin"]
    assert isinstance(replay, dict)
    assert replay["kind"] == "committed_contribution"
    assert "action" not in replay
    assert replay["origin_root"] == origin.origin_root
    content = projection["content"]
    assert isinstance(content, dict)
    assert content["kind"] == "section"
    assert projection["content_root"] == irnode_content_hash(version.content)


def test_frozen_full_projection_tags_contribution_origin() -> None:
    version = _contribution_consumer_version()
    origin = version.replay_origin
    assert type(origin) is CommittedContributionWriteOrigin
    projection = _full_provision_version_projection(version)
    replay = projection["replay_origin"]
    assert isinstance(replay, dict)
    assert replay["kind"] == "committed_contribution"
    assert "op_id" not in replay
    assert replay["affecting_work_id"] == origin.affecting_work_id


def test_frozen_version_root_commits_contribution_origin() -> None:
    version = _contribution_consumer_version()
    root = _provision_version_root(version)
    assert root.startswith("sha256:")
    other = _contribution_consumer_version(affecting_work_id="2026/999")
    assert _provision_version_root(other) != root


def test_frozen_detach_reconstructs_contribution_origin() -> None:
    version = _contribution_consumer_version()
    origin = version.replay_origin
    assert type(origin) is CommittedContributionWriteOrigin
    detached = detach_timeline_frozen_provision_version(version)
    assert type(detached.replay_origin) is CommittedContributionWriteOrigin
    assert detached.replay_origin is not origin
    assert detached.replay_origin.origin_root == origin.origin_root
    assert detached.replay_origin.affecting_work_id == origin.affecting_work_id


def test_contribution_output_subject_validation_accepts_matching_producer() -> None:
    terminal = _committed()
    candidate = _candidate_derivation(terminal)
    producer = derive_committed_contribution_version_producer(terminal).producer
    version = candidate.candidate
    version_root = _provision_version_root(version)
    replay_origin = version.replay_origin
    assert isinstance(replay_origin, CommittedContributionWriteOrigin)
    subject = TimelineCommittedContributionPrimaryOutputSubject(
        address=LegalAddress(path=replay_origin.resolved_target_path),
        contribution_occurrence_root=producer.contribution_occurrence_root,
        candidate_version_root=version_root,
    )
    _validate_output_subject_for_producer_with_types(
        output_role=TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY,
        output_subject=subject,
        address=subject.address,
        producer=producer,
    )


def test_contribution_output_subject_validation_refuses_foreign_occurrence() -> None:
    terminal = _committed()
    other = _committed(
        input_unit_ref=_root("occ-other"),
        compiled_occurrence_root=_root("occ-other"),
    )
    candidate = _candidate_derivation(terminal)
    producer = derive_committed_contribution_version_producer(terminal).producer
    foreign_producer = derive_committed_contribution_version_producer(other).producer
    version = candidate.candidate
    replay_origin = version.replay_origin
    assert isinstance(replay_origin, CommittedContributionWriteOrigin)
    subject = TimelineCommittedContributionPrimaryOutputSubject(
        address=LegalAddress(path=replay_origin.resolved_target_path),
        contribution_occurrence_root=producer.contribution_occurrence_root,
        candidate_version_root=_provision_version_root(version),
    )
    with pytest.raises(ValueError, match="intrinsic facts do not match"):
        _validate_output_subject_for_producer_with_types(
            output_role=TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY,
            output_subject=subject,
            address=subject.address,
            producer=foreign_producer,
        )


def test_contribution_compute_output_key_binds_frozen_version_root() -> None:
    terminal = _committed()
    candidate = _candidate_derivation(terminal)
    producer = derive_committed_contribution_version_producer(terminal).producer
    version = candidate.candidate
    version_root = _provision_version_root(version)
    replay_origin = version.replay_origin
    assert isinstance(replay_origin, CommittedContributionWriteOrigin)
    subject = TimelineCommittedContributionPrimaryOutputSubject(
        address=LegalAddress(path=replay_origin.resolved_target_path),
        contribution_occurrence_root=producer.contribution_occurrence_root,
        candidate_version_root=version_root,
    )
    output_key = _compute_output_key(
        producer=producer,
        output_role=TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY,
        output_subject=subject,
        address=subject.address,
        final_version=version,
    )
    assert output_key.final_version_root == version_root
    assert output_key.producer_root == producer.producer_root
    assert output_key.output_subject_identity_root == subject.identity_root


def test_contribution_compute_output_key_refuses_stale_candidate_root() -> None:
    terminal = _committed()
    candidate = _candidate_derivation(terminal)
    producer = derive_committed_contribution_version_producer(terminal).producer
    version = candidate.candidate
    replay_origin = version.replay_origin
    assert isinstance(replay_origin, CommittedContributionWriteOrigin)
    subject = TimelineCommittedContributionPrimaryOutputSubject(
        address=LegalAddress(path=replay_origin.resolved_target_path),
        contribution_occurrence_root=producer.contribution_occurrence_root,
        candidate_version_root=_root("stale-candidate-root"),
    )
    with pytest.raises(
        ValueError,
        match="candidate_version_root does not match final version",
    ):
        _compute_output_key(
            producer=producer,
            output_role=TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY,
            output_subject=subject,
            address=subject.address,
            final_version=version,
        )


def test_operation_workspace_refuses_to_serve_contribution_origin() -> None:
    import tests.test_timeline_frozen_output_product as frozen

    version = _contribution_consumer_version()
    with pytest.raises(TypeError, match=_ALIEN_WRITER_REFUSAL):
        frozen._finish_one(version=version, address_label="3")


def test_retarget_refuses_contribution_origin() -> None:
    version = _contribution_consumer_version()
    with pytest.raises(TypeError, match="cannot be retargeted"):
        _retarget_version_content(version, LegalAddress(path=(("section", "4"),)))


def test_two_contributions_from_different_affecting_works_never_share_empty_source_identity() -> None:
    a = _contribution_consumer_version(affecting_work_id="2026/87")
    b = _contribution_consumer_version(affecting_work_id="2026/999")
    assert a.source is None and b.source is None
    assert _source_statute_id(a) == "2026/87"
    assert _source_statute_id(b) == "2026/999"
    assert _source_statute_id(a) != ""
    assert _source_statute_id(b) != ""
    assert _source_statute_id(a) != _source_statute_id(b)


def test_operation_and_contribution_from_same_affecting_work_share_grouping_key() -> None:
    contribution = _contribution_consumer_version(affecting_work_id="2026/87")
    operation = _operation_consumer_version(statute_id="2026/87")
    assert _source_statute_id(contribution) == _source_statute_id(operation)
    result = _select_consumer_versions((contribution, operation))
    assert result.selection_status == "ambiguous_equal_rank"


def test_equal_contributions_from_distinct_transition_occurrences_retain_multiplicity() -> None:
    first = _contribution_consumer_origin(affecting_work_id="2026/87")
    second = dataclasses.replace(
        first,
        compiled_occurrence_root=_root("occ-other"),
    )
    assert first.origin_root != second.origin_root
    a = _contribution_consumer_version(origin=first)
    b = _contribution_consumer_version(origin=second)
    assert _source_statute_id(a) == _source_statute_id(b)
    assert _candidate_state(a) != _candidate_state(b)
    result = _select_consumer_versions((a, b))
    assert result.selection_status == "ambiguous_equal_rank"


def test_contribution_origin_never_witnesses_repeal_tombstone_or_operation_absence() -> None:
    origin = _contribution_consumer_origin()
    absence = ProvisionVersion(
        effective="2026-01-01",
        content=None,
        content_hash=irnode_content_hash(None),
        replay_origin=origin,
    )
    address = LegalAddress(path=(("section", "3"),))
    assert TimelineAbsenceWriteBinding.from_version(address, absence) is None

    # The tombstone arm needs an ADVERSARIAL witness.  A contribution normally
    # carries source=None, and collect_tombstones independently refuses a
    # sourceless version -- so a sourceless witness passes even with the
    # origin veto deleted, proving nothing about the origin.  Give this one a
    # source and a REPEAL-shaped address so the only thing standing between it
    # and a tombstone is the operation-origin check itself.
    sourced_absence = ProvisionVersion(
        effective="2026-01-01",
        content=None,
        content_hash=irnode_content_hash(None),
        replay_origin=origin,
        source=OperationSource(statute_id="2026/87", effective="2026-01-01"),
    )
    assert (
        collect_tombstones(
            active={address: None},
            active_versions={address: sourced_absence},
        )
        == ()
    )

    tombstones = collect_tombstones(
        active={address: None},
        active_versions={address: absence},
    )
    assert tombstones == ()


# --- source grouping reaches the production rank filter ----------------------


def _contribution_version(
    affecting: str,
    *,
    sequence: int,
    effective: str = "2026-01-01",
    text: str = "content",
    source: object = None,
) -> ProvisionVersion:
    """One permanent section-3 version carrying a real contribution origin."""

    terminal = _committed(
        affecting_work_id=affecting,
        input_unit_ref=_root(f"occ-{affecting}"),
        compiled_occurrence_root=_root(f"occ-{affecting}"),
        landed_section=_snapshot(_section("3", text)),
    )
    origin = derive_committed_contribution_write_origin(
        terminal, derive_committed_contribution_version_producer(terminal)
    ).origin
    return ProvisionVersion(
        effective=effective,
        enacted=effective,
        content=_section("3", text),
        operation_sequence=sequence,
        replay_origin=origin,
        source=source,  # ty: ignore[invalid-argument-type]
    )


def test_unequal_sequence_contributions_from_distinct_works_are_not_one_rank_group() -> None:
    """The production selector must not merge distinct affecting works.

    Both versions carry ``source=None``.  An inline empty-source grouping key
    puts them in one rank bucket, drops the lower sequence before any equality
    check runs, and returns the survivor as a clean selection in either input
    order.  That is a silent wrong answer, not a refusal.
    """

    a = _contribution_version("2026/87", sequence=0, text="from-a")
    b = _contribution_version("2026/999", sequence=1, text="from-b")

    for versions in ((a, b), (b, a)):
        result = select_active_version_ex(
            ProvisionTimeline(
                address=LegalAddress(path=(("section", "3"),)),
                versions=list(versions),
            ),
            as_of="2026-06-01",
        )
        assert result.selection_status != "selected", (
            "distinct affecting works were ranked as one empty-source group "
            "and silently resolved to a single version: "
            f"{result.selection_status}"
        )


def test_contribution_and_operation_sharing_a_work_use_one_grouping_key() -> None:
    contribution = _contribution_version("2026/87", sequence=0, text="from-contribution")
    assert version_source_grouping_key(contribution) == "2026/87"

    operation = ProvisionVersion(
        effective="2026-01-01",
        enacted="2026-01-01",
        content=_section("3", "from-operation"),
        operation_sequence=1,
        source=OperationSource(statute_id="2026/87"),
    )
    assert version_source_grouping_key(operation) == "2026/87"
    assert version_source_grouping_key(contribution) == version_source_grouping_key(operation)

    # Equal helper keys are not the proposition that matters.  Assert the
    # BEHAVIOUR: sharing one affecting work means one rank group, so the
    # higher source-local sequence wins in either input order.  Without this
    # the test passes even with the defective rank filter restored.
    for versions in ((contribution, operation), (operation, contribution)):
        result = select_active_version_ex(
            ProvisionTimeline(
                address=LegalAddress(path=(("section", "3"),)),
                versions=list(versions),
            ),
            as_of="2026-06-01",
        )
        assert result.selection_status == "selected", result.selection_status
        assert result.version is not None
        assert result.version.operation_sequence == 1


def test_cross_work_overlap_is_reported_by_the_typed_invariant_checker() -> None:
    """The invariant checker must see the ambiguity the selector now preserves.

    Two contributions from different affecting works, both ``source=None``,
    at unequal sequences.  An inline empty-source key in the overlap checker
    drops the lower sequence, leaving a singleton that skips conflict
    checking, so a genuine cross-work overlap is silently unreported.
    """

    a = _contribution_version("2026/87", sequence=0, text="from-a")
    b = _contribution_version("2026/999", sequence=1, text="from-b")

    for versions in ((a, b), (b, a)):
        timeline = ProvisionTimeline(
            address=LegalAddress(path=(("section", "3"),)),
            versions=list(versions),
        )
        typed = check_all_timeline_invariants_typed(
            _section("3"),
            {timeline.address: timeline},
            "2026-06-01",
            families=("temporal_overlap",),
        )
        kinds = {violation.kind for violation in typed}
        assert "overlapping_permanent" in kinds, (
            "cross-work permanent overlap went unreported; distinct affecting "
            f"works were merged into one rank group. kinds={sorted(kinds)}"
        )


def test_absent_origin_and_absent_source_still_group_empty() -> None:
    plain = ProvisionVersion(effective="2026-01-01", content=_section("3"))
    assert version_source_grouping_key(plain) == ""


def test_no_version_level_source_grouping_is_re_derived_inline() -> None:
    """Structural ratchet: one owner for version-level source grouping.

    This defect class has recurred repeatedly — an origin-aware helper beside
    a non-aware inline expression, then a second module's helper missed, then
    two MULTILINE derivations that a line-oriented scan could not see.  A
    regex over lines is not enough: it caught one spelling and missed
    multiline, renamed-variable, and plain-``if`` forms of the same defect.

    So this walks the AST instead, which is layout- and name-independent for
    the spellings it does cover.  It is a bounded syntactic check, NOT proof
    of repository-wide ownership: it detects adjacent ``.source.statute_id``
    reads in three named modules outside the exempted sites.  It cannot see a
    derivation that never spells that chain — binding ``src = version.source``
    first, or reaching the field through ``getattr`` — so alias and data-flow
    coverage remain a stated limit.  The allowlist is keyed by enclosing
    function, so a NEW grouping read added inside an already-exempt function
    would pass; tightening that granularity is recorded as a hardening
    residual.

    ``timeline.py`` is deliberately NOT scanned: it reads
    ``operation.source.statute_id`` legitimately in many places, and operation
    provenance is a different contract that must not be swept into version
    grouping.
    """

    # (module, enclosing function) -> why a direct read is correct there.
    # Not "these are not grouping": the first entry IS source-local grouping,
    # at its canonical typed owner rather than as an independent version-level
    # re-derivation, which is the distinction that actually matters.  The rest
    # are presentation or operation-seal validation.  Adding to this list is a
    # deliberate act that needs a reason, which is the point.
    allowed: dict[tuple[str, str], str] = {
        (
            "timeline_selection.py",
            "source_statute",
        ): (
            "this IS the canonical candidate-state accessor; it reads the "
            "state's own OperationSource and falls back to the contribution "
            "affecting work itself"
        ),
        (
            "timeline_invariants.py",
            "check_temporary_overlay_consistency",
        ): "renders a human-readable source hint in a violation message",
        (
            "timeline_invariants.py",
            "check_all_timeline_invariants_typed",
        ): "renders a human-readable source hint in a violation message",
        (
            "timeline_materialization.py",
            "admit_replay_bound_absences",
        ): (
            "compares a version's source against the SEALED OPERATION's "
            "source; operation provenance, and a contribution origin is "
            "already narrowed away before this point"
        ),
    }

    offenders: list[str] = []
    for name in (
        "timeline_selection.py",
        "timeline_invariants.py",
        "timeline_materialization.py",
    ):
        path = Path(timeline_results.__file__).with_name(name)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        enclosing: dict[ast.AST, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                for child in ast.walk(node):
                    enclosing.setdefault(child, node.name)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "statute_id"
                and isinstance(node.value, ast.Attribute)
                and node.value.attr == "source"
            ):
                where = enclosing.get(node, "<module>")
                if (name, where) in allowed:
                    continue
                offenders.append(f"{name}::{where}")

    assert not offenders, (
        "version-level source grouping must call "
        "lawvm.core.ir::version_source_grouping_key, not read "
        ".source.statute_id directly; a contribution carries source=None and "
        "would collapse into the empty-source group. Offending sites: " + ", ".join(sorted(set(offenders)))
    )
