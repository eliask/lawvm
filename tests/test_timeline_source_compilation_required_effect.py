"""Core grammar for source-compilation unresolved required-effect provenance."""

from __future__ import annotations

import hashlib

import pytest

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineBenignNoWriteInput,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCheckedTransitionSourceAccountRoots,
    TimelineCommittedVersionInput,
    TimelineCompleteHistoryInputAgreement,
    TimelineCompleteHistoryInputDisagreement,
    TimelineHistoryInputSourceTerminalKind,
    TimelineHistoryInputTerminal,
    TimelineProvedExclusionInput,
    TimelineCompleteHistoryInputDisagreementCode,
    TimelineRequiredEffectUnresolvedInput,
    TimelineSourceCompilationActionOverflowMetadata,
    TimelineSourceCompilationCheckedMemberArm,
    TimelineSourceCompilationCheckedMemberOutcome,
    TimelineSourceCompilationCheckedMemberRef,
    TimelineSourceCompilationCountedOverflow,
    TimelineSourceCompilationOrdinaryHandoffArm,
    TimelineSourceCompilationOrdinaryHandoffJoinInput,
    TimelineSourceCompilationOrdinaryHandoffJoinAgreement,
    TimelineSourceCompilationProvenanceRoots,
    TimelineSourceCompilationSourceNegativeArm,
    TimelineSourceCompilationUnitRow,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
    _source_compilation_disposition_wire,
    check_timeline_complete_history_input_account,
    check_timeline_source_compilation_ordinary_handoff_join,
    derive_timeline_required_effect_influence,
    timeline_identity_hash,
)

_ACCOUNT_SCHEMA_V2 = (
    "timeline.checked_transition_history_input_account.internal.v2"
)
_PROFILE = "timeline.history_input.internal.test"
_AFFECTING = "2026/87"
_AFFECTED = "2023/127"


def _root(label: str) -> str:
    return "sha256:" + hashlib.sha256(label.encode("utf-8")).hexdigest()


def _reroot_history_account(account: TimelineCheckedTransitionHistoryInputAccount) -> None:
    """Coherently rehash a tampered test carrier without reusing its constructor."""
    payload: dict[str, JsonValue] = {
        "schema": account.schema,
        "profile_id": account.profile_id,
        "affecting_work_id": account.affecting_work_id,
        "affected_work_id": account.affected_work_id,
        "member_terminal_count": len(account.member_terminals),
        "account_residual_terminal_count": len(account.account_residual_terminals),
        "committed_version_terminal_count": account.committed_version_terminal_count,
        "benign_no_write_terminal_count": account.benign_no_write_terminal_count,
        "proved_exclusion_terminal_count": account.proved_exclusion_terminal_count,
        "unresolved_required_effect_terminal_count": account.unresolved_required_effect_terminal_count,
        "invalid_or_unreadable_terminal_count": account.invalid_or_unreadable_terminal_count,
        "member_terminal_population_root": account.member_terminal_population_root,
        "account_residual_terminal_population_root": account.account_residual_terminal_population_root,
        "contribution_occurrence_roots": list(account.contribution_occurrence_roots),
        "influence_account_root": account.influence_account.influence_account_root,
    }
    if account.source_account_roots is not None:
        payload["source_account_roots_root"] = account.source_account_roots.roots_root
    if account.source_compilation_provenance is not None:
        payload["source_compilation_provenance_root"] = (
            account.source_compilation_provenance.roots_root
        )
    object.__setattr__(account, "history_input_account_root", timeline_identity_hash(payload))


def _empty_overflow() -> TimelineSourceCompilationCountedOverflow:
    return TimelineSourceCompilationCountedOverflow(
        original_overflow_root=None,
        omitted_count=0,
        omitted_digest=None,
    )


def _source_compilation_terminal(
    *,
    tag: str = "unit",
    input_unit_ref: str | None = None,
    input_owner_ref: str | None = None,
    upstream_unresolved_root: str | None = None,
    reason: str = "eligibility_unavailable",
) -> TimelineRequiredEffectUnresolvedInput:
    return TimelineRequiredEffectUnresolvedInput(
        profile_id=_PROFILE,
        source_terminal_kind=(
            TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        ),
        input_unit_ref=input_unit_ref or _root(f"source-{tag}"),
        input_owner_ref=input_owner_ref or _root("eligibility"),
        source_member_order=None,
        affected_work_id=_AFFECTED,
        affecting_work_id=_AFFECTING,
        compiled_occurrence_root=None,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        outer_result_reason=reason,
        upstream_unresolved_root=upstream_unresolved_root or _root(f"upstream-{tag}"),
        scope=UnknownInfluenceScope(),
        activation=UnknownEffectiveInstant(),
        reason_codes=(reason,),
    )


def _source_negative_row(
    terminal: TimelineRequiredEffectUnresolvedInput,
    *,
    eligibility_terminal_root: str | None = None,
    represented_unit_count: int = 1,
) -> TimelineSourceCompilationUnitRow:
    return TimelineSourceCompilationUnitRow(
        source_unit_root=terminal.input_unit_ref,
        eligibility_terminal_root=(
            eligibility_terminal_root or terminal.upstream_unresolved_root
        ),
        represented_unit_count=represented_unit_count,
        disposition=TimelineSourceCompilationSourceNegativeArm(
            history_terminal_root=terminal.terminal_root,
            upstream_negative_root=terminal.upstream_unresolved_root,
        ),
    )


def _compilation_roots(
    *,
    terminals: tuple[TimelineRequiredEffectUnresolvedInput, ...] | None = None,
    rows: tuple[TimelineSourceCompilationUnitRow, ...] | None = None,
    expression_overflow: TimelineSourceCompilationCountedOverflow | None = None,
    residual_overflow: TimelineSourceCompilationCountedOverflow | None = None,
    action_overflow: TimelineSourceCompilationActionOverflowMetadata | None = None,
) -> TimelineSourceCompilationProvenanceRoots:
    if rows is None:
        if terminals is None:
            terminal = _source_compilation_terminal()
            terminals = (terminal,)
        rows = tuple(_source_negative_row(terminal) for terminal in terminals)
    return TimelineSourceCompilationProvenanceRoots(
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        acquired_revision_root=_root("acquired"),
        denominator_account_root=_root("denominator"),
        receiving_relation_root=_root("receiving"),
        eligibility_account_root=_root("eligibility"),
        unit_rows=rows,
        expression_overflow=expression_overflow or _empty_overflow(),
        residual_overflow=residual_overflow or _empty_overflow(),
        action_overflow=action_overflow
        or TimelineSourceCompilationActionOverflowMetadata(action_overflow_root=None),
    )


def _account_for(
    terminal: TimelineRequiredEffectUnresolvedInput,
    provenance: TimelineSourceCompilationProvenanceRoots,
) -> TimelineCheckedTransitionHistoryInputAccount:
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=provenance,
        schema=_ACCOUNT_SCHEMA_V2,
    )


def _benign_terminal(tag: str = "member", order: int = 0) -> TimelineBenignNoWriteInput:
    return TimelineBenignNoWriteInput(
        profile_id=_PROFILE,
        source_terminal_kind=(
            TimelineHistoryInputSourceTerminalKind.REPLACE_BENIGN_HEAD_PRESERVED
        ),
        input_unit_ref=_root(f"checked-unit-{tag}"),
        input_owner_ref=_root(f"checked-owner-{tag}"),
        compiled_occurrence_root=_root(f"occurrence-{tag}"),
        plan_value_root=_root(f"plan-{tag}"),
        plan_member_ref=_root(f"plan-member-{tag}"),
        checked_transition_outcome_root=_root(f"outcome-{tag}"),
        transition_check_root=_root(f"transition-check-{tag}"),
        disposition_root=_root(f"disposition-{tag}"),
        idempotence_account_root=_root(f"idempotence-{tag}"),
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        resolved_target_path=(("section", str(order + 1)),),
        transition_instant="2026-01-26",
        state_revision=order,
        source_member_order=order,
    )


def _committed_terminal(tag: str, order: int) -> TimelineCommittedVersionInput:
    label = str(order + 1)
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text="",
        children=(IRNode(kind=IRNodeKind.CONTENT, label=None, text=f"payload-{tag}"),),
    )
    afterstate = _root(f"afterstate-{tag}")
    return TimelineCommittedVersionInput(
        profile_id=_PROFILE,
        source_terminal_kind=TimelineHistoryInputSourceTerminalKind.REPLACE_SUCCESSOR_INPUT,
        input_unit_ref=_root(f"committed-unit-{tag}"),
        input_owner_ref=_root(f"committed-owner-{tag}"),
        compiled_occurrence_root=_root(f"committed-occurrence-{tag}"),
        plan_value_root=_root(f"committed-plan-{tag}"),
        plan_member_ref=_root(f"committed-plan-member-{tag}"),
        checked_transition_outcome_root=_root(f"committed-outcome-{tag}"),
        transition_check_root=_root(f"committed-check-{tag}"),
        disposition_root=_root(f"committed-disposition-{tag}"),
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        resolved_target_path=(("section", label),),
        transition_instant="2026-01-26",
        state_revision=order,
        source_member_order=order,
        landed_section=ImmutableIRStateSnapshot(exclusively_owned_root=section),
        checked_postcondition_root=afterstate,
        returned_afterstate_root=afterstate,
    )


def _checked_unresolved_terminal(
    tag: str, order: int,
) -> TimelineRequiredEffectUnresolvedInput:
    kind = TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_REJECTED
    return TimelineRequiredEffectUnresolvedInput(
        profile_id=_PROFILE,
        source_terminal_kind=kind,
        input_unit_ref=_root(f"unresolved-unit-{tag}"),
        input_owner_ref=_root(f"unresolved-owner-{tag}"),
        source_member_order=order,
        affected_work_id=_AFFECTED,
        affecting_work_id=_AFFECTING,
        compiled_occurrence_root=_root(f"unresolved-occurrence-{tag}"),
        plan_member_ref=_root(f"unresolved-plan-member-{tag}"),
        checked_transition_outcome_root=_root(f"unresolved-outcome-{tag}"),
        outer_result_reason=None,
        upstream_unresolved_root=_root(f"unresolved-upstream-{tag}"),
        scope=ExactInfluenceScope(
            write_region=(("section", str(order + 1)),), dependency_paths=(),
        ),
        activation=KnownEffectiveInstant(value="2026-01-26"),
        reason_codes=(kind.value,),
    )


def _proved_exclusion_terminal() -> TimelineProvedExclusionInput:
    return TimelineProvedExclusionInput(
        profile_id=_PROFILE,
        source_terminal_kind=TimelineHistoryInputSourceTerminalKind.EXCLUDED_APPLICABILITY,
        input_unit_ref=_root("excluded-member-unit"),
        input_owner_ref=_root("excluded-member-owner"),
        compiled_occurrence_root=_root("excluded-member-occurrence"),
        exclusion_relation_root=_root("excluded-member-relation"),
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        source_member_order=0,
    )


def _account_residual_terminal() -> TimelineRequiredEffectUnresolvedInput:
    kind = TimelineHistoryInputSourceTerminalKind.W2A_UPSTREAM_RESIDUAL
    return TimelineRequiredEffectUnresolvedInput(
        profile_id=_PROFILE,
        source_terminal_kind=kind,
        input_unit_ref=_root("account-residual-unit"),
        input_owner_ref=None,
        source_member_order=None,
        affected_work_id=_AFFECTED,
        affecting_work_id=_AFFECTING,
        compiled_occurrence_root=None,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        outer_result_reason=None,
        upstream_unresolved_root=_root("account-residual-upstream"),
        scope=UnknownInfluenceScope(),
        activation=UnknownEffectiveInstant(),
        reason_codes=(kind.value,),
    )


def _checked_stage_roots() -> TimelineCheckedTransitionSourceAccountRoots:
    return TimelineCheckedTransitionSourceAccountRoots(
        checked_input_account_root=_root("checked-input-account"),
        checked_closure_root=_root("checked-closure"),
        checked_plan_account_root=_root("checked-plan-account"),
        plan_value_root=_root("checked-plan-value"),
        checked_transition_root=_root("checked-transition"),
        checked_disposition_root=_root("checked-disposition"),
    )


def _checked_member_row(
    *,
    tag: str,
    crosswalk: tuple[TimelineSourceCompilationCheckedMemberRef, ...],
) -> TimelineSourceCompilationUnitRow:
    return TimelineSourceCompilationUnitRow(
        source_unit_root=_root(f"parser-unit-{tag}"),
        eligibility_terminal_root=_root(f"eligibility-row-{tag}"),
        represented_unit_count=1,
        disposition=TimelineSourceCompilationCheckedMemberArm(member_crosswalk=crosswalk),
    )


def _v2_account(
    *,
    members: tuple[TimelineHistoryInputTerminal, ...],
    provenance: TimelineSourceCompilationProvenanceRoots,
    residuals: tuple[TimelineHistoryInputTerminal, ...] = (),
) -> TimelineCheckedTransitionHistoryInputAccount:
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=members,
        account_residual_terminals=residuals,
        source_account_roots=_checked_stage_roots(),
        source_compilation_provenance=provenance,
        schema=_ACCOUNT_SCHEMA_V2,
    )


def test_source_compilation_unresolved_kind_shape_and_influence() -> None:
    terminal = _source_compilation_terminal()
    influence = derive_timeline_required_effect_influence(terminal)
    assert influence.source_terminal_kind is (
        TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
    )
    assert influence.compiled_occurrence_root is None
    assert type(influence.scope) is UnknownInfluenceScope


def test_source_compilation_provenance_account_v2_closes_with_bijective_join() -> None:
    terminal = _source_compilation_terminal(reason="eligibility_contradicted")
    account = _account_for(terminal, _compilation_roots(terminals=(terminal,)))
    assert account.unresolved_required_effect_terminal_count == 1
    assert account.source_account_roots is None
    assert account.source_compilation_provenance is not None
    assert account.source_compilation_provenance.retained_source_negative_count == 1
    assert account.source_compilation_provenance.represented_unit_weight == 1
    verdict = check_timeline_complete_history_input_account(account)
    assert type(verdict) is TimelineCompleteHistoryInputAgreement


def test_unrelated_binding_and_history_roots_are_rejected() -> None:
    terminal = _source_compilation_terminal()
    foreign = _source_compilation_terminal(tag="foreign")
    unrelated = _compilation_roots(
        rows=(
            TimelineSourceCompilationUnitRow(
                source_unit_root=foreign.input_unit_ref,
                eligibility_terminal_root=foreign.upstream_unresolved_root,
                represented_unit_count=1,
                disposition=TimelineSourceCompilationSourceNegativeArm(
                    history_terminal_root=foreign.terminal_root,
                    upstream_negative_root=foreign.upstream_unresolved_root,
                ),
            ),
        )
    )
    account = _account_for(terminal, unrelated)
    verdict = check_timeline_complete_history_input_account(account)
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert "bijective" in verdict.detail or "join" in verdict.detail


def test_v1_account_refuses_compilation_provenance_arm() -> None:
    terminal = _source_compilation_terminal()
    with pytest.raises(ValueError, match="schema must be v2"):
        TimelineCheckedTransitionHistoryInputAccount.from_terminals(
            profile_id=_PROFILE,
            affecting_work_id=_AFFECTING,
            affected_work_id=_AFFECTED,
            member_terminals=(terminal,),
            account_residual_terminals=(),
            source_account_roots=None,
            source_compilation_provenance=_compilation_roots(terminals=(terminal,)),
        )


def test_expression_overflow_digest_required_when_omitted_count_nonzero() -> None:
    with pytest.raises(ValueError, match="omitted_digest"):
        TimelineSourceCompilationCountedOverflow(
            original_overflow_root=None,
            omitted_count=2,
            omitted_digest=None,
        )


def test_equal_weight_omit_duplicate_and_swap_reroot() -> None:
    left_terminal = _source_compilation_terminal(tag="a")
    right_terminal = _source_compilation_terminal(tag="b")
    left = _source_negative_row(left_terminal, represented_unit_count=2)
    right = _source_negative_row(right_terminal, represented_unit_count=3)
    original = _compilation_roots(rows=(left, right))
    duplicate = _source_negative_row(
        left_terminal,
        eligibility_terminal_root=_root("duplicate-eligibility"),
        represented_unit_count=3,
    )
    omitted = _compilation_roots(rows=(left, duplicate))
    swapped = _compilation_roots(
        rows=(
            _source_negative_row(left_terminal, represented_unit_count=3),
            _source_negative_row(right_terminal, represented_unit_count=2),
        )
    )
    assert original.roots_root != omitted.roots_root
    assert original.roots_root != swapped.roots_root
    assert original.represented_unit_weight == omitted.represented_unit_weight
    assert original.represented_unit_weight == swapped.represented_unit_weight
    original_account = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(left_terminal, right_terminal),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=original,
        schema=_ACCOUNT_SCHEMA_V2,
    )
    assert type(check_timeline_complete_history_input_account(original_account)) is (
        TimelineCompleteHistoryInputAgreement
    )
    omitted_account = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(left_terminal, right_terminal),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=omitted,
        schema=_ACCOUNT_SCHEMA_V2,
    )
    verdict = check_timeline_complete_history_input_account(omitted_account)
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert verdict.code is TimelineCompleteHistoryInputDisagreementCode.IDENTITY
    assert "source-negative history terminal roots" in verdict.detail
    with pytest.raises(ValueError, match="eligibility_terminal_root"):
        _compilation_roots(rows=(left, left))


def test_checked_member_benign_omission_and_foreign_contribution_fail_join() -> None:
    source = _source_compilation_terminal(tag="omitted-benign")
    member = _benign_terminal()
    verdict = check_timeline_complete_history_input_account(
        _v2_account(
            members=(source, member),
            provenance=_compilation_roots(rows=(_source_negative_row(source),)),
        )
    )
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert "bijection" in verdict.detail


def test_checked_member_crosswalk_joins_input_unit_not_plan_member() -> None:
    source = _source_compilation_terminal(tag="with-member")
    member = _benign_terminal()
    row = _checked_member_row(
        tag="with-member",
        crosswalk=(
            TimelineSourceCompilationCheckedMemberRef(
                member_ref=member.input_unit_ref,
                history_terminal_root=member.terminal_root,
                member_outcome=TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE,
            ),
        ),
    )
    assert row.source_unit_root != member.input_unit_ref
    assert member.plan_member_ref != member.input_unit_ref
    provenance = _compilation_roots(rows=(_source_negative_row(source), row))
    valid = check_timeline_complete_history_input_account(
        _v2_account(members=(source, member), provenance=provenance)
    )
    assert type(valid) is TimelineCompleteHistoryInputAgreement
    bad_row = _checked_member_row(
        tag="foreign-plan-member",
        crosswalk=(
            TimelineSourceCompilationCheckedMemberRef(
                member_ref=member.plan_member_ref,
                history_terminal_root=member.terminal_root,
                member_outcome=TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE,
            ),
        ),
    )
    bad = check_timeline_complete_history_input_account(
        _v2_account(
            members=(source, member),
            provenance=_compilation_roots(rows=(_source_negative_row(source), bad_row)),
        )
    )
    assert type(bad) is TimelineCompleteHistoryInputDisagreement
    assert bad.path.endswith("member_ref")
    assert "input_unit_ref" in bad.detail


def test_checked_member_duplicate_across_source_rows_fails_join() -> None:
    source = _source_compilation_terminal(tag="duplicate-member")
    first = _benign_terminal("first", 0)
    omitted = _benign_terminal("omitted", 1)
    entry = TimelineSourceCompilationCheckedMemberRef(
        member_ref=first.input_unit_ref,
        history_terminal_root=first.terminal_root,
        member_outcome=TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE,
    )
    provenance = _compilation_roots(
        rows=(
            _source_negative_row(source),
            _checked_member_row(tag="member-row-a", crosswalk=(entry,)),
            _checked_member_row(tag="member-row-b", crosswalk=(entry,)),
        ),
    )
    verdict = check_timeline_complete_history_input_account(
        _v2_account(members=(source, first, omitted), provenance=provenance)
    )
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert "globally unique" in verdict.detail


def test_checked_member_cannot_borrow_account_residual_terminal() -> None:
    source = _source_compilation_terminal(tag="residual-foreign")
    member = _benign_terminal()
    residual = _account_residual_terminal()
    member_entry = TimelineSourceCompilationCheckedMemberRef(
        member_ref=member.input_unit_ref,
        history_terminal_root=member.terminal_root,
        member_outcome=TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE,
    )
    residual_entry = TimelineSourceCompilationCheckedMemberRef(
        member_ref=residual.input_unit_ref,
        history_terminal_root=residual.terminal_root,
        member_outcome=TimelineSourceCompilationCheckedMemberOutcome.REQUIRED_EFFECT_UNRESOLVED,
    )
    verdict = check_timeline_complete_history_input_account(
        _v2_account(
            members=(source, member),
            residuals=(residual,),
            provenance=_compilation_roots(
                rows=(
                    _source_negative_row(source),
                    _checked_member_row(tag="real-member", crosswalk=(member_entry,)),
                    _checked_member_row(tag="residual-row", crosswalk=(residual_entry,)),
                )
            ),
        )
    )
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert "does not join a history terminal" in verdict.detail


def test_v2_refuses_member_species_without_crosswalk_outcome() -> None:
    source = _source_compilation_terminal(tag="excluded-member")
    verdict = check_timeline_complete_history_input_account(
        _v2_account(
            members=(source, _proved_exclusion_terminal()),
            provenance=_compilation_roots(rows=(_source_negative_row(source),)),
        )
    )
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert "proved-exclusion" in verdict.detail.lower()


def test_checked_member_fanout_joins_committed_benign_and_unresolved() -> None:
    committed = _committed_terminal("real", 0)
    benign = _benign_terminal("benign-fanout", 1)
    unresolved = _checked_unresolved_terminal("unresolved-fanout", 2)
    entries = (
        TimelineSourceCompilationCheckedMemberRef(
            member_ref=committed.input_unit_ref,
            history_terminal_root=committed.terminal_root,
            member_outcome=TimelineSourceCompilationCheckedMemberOutcome.COMMITTED,
        ),
        TimelineSourceCompilationCheckedMemberRef(
            member_ref=benign.input_unit_ref,
            history_terminal_root=benign.terminal_root,
            member_outcome=TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE,
        ),
        TimelineSourceCompilationCheckedMemberRef(
            member_ref=unresolved.input_unit_ref,
            history_terminal_root=unresolved.terminal_root,
            member_outcome=TimelineSourceCompilationCheckedMemberOutcome.REQUIRED_EFFECT_UNRESOLVED,
        ),
    )
    row = _checked_member_row(tag="mixed-fanout", crosswalk=entries)
    provenance = _compilation_roots(rows=(row,))
    account = _v2_account(members=(committed, benign, unresolved), provenance=provenance)
    assert row.source_unit_root not in {
        committed.input_unit_ref, benign.input_unit_ref, unresolved.input_unit_ref,
    }
    assert provenance.represented_unit_weight == 1
    assert provenance.checked_member_ref_count == 3
    assert account.committed_version_terminal_count == 1
    assert account.benign_no_write_terminal_count == 1
    assert account.unresolved_required_effect_terminal_count == 1
    assert account.influence_count == 1
    assert type(check_timeline_complete_history_input_account(account)) is (
        TimelineCompleteHistoryInputAgreement
    )
    foreign_committed = _committed_terminal("foreign", 3)
    foreign_entries = (
        TimelineSourceCompilationCheckedMemberRef(
            member_ref=foreign_committed.input_unit_ref,
            history_terminal_root=committed.terminal_root,
            member_outcome=TimelineSourceCompilationCheckedMemberOutcome.COMMITTED,
        ),
        entries[1],
        entries[2],
    )
    foreign_verdict = check_timeline_complete_history_input_account(
        _v2_account(
            members=(committed, benign, unresolved),
            provenance=_compilation_roots(
                rows=(_checked_member_row(tag="foreign-fanout", crosswalk=foreign_entries),)
            ),
        )
    )
    assert type(foreign_verdict) is TimelineCompleteHistoryInputDisagreement
    assert foreign_verdict.path.endswith("member_ref")
    assert "input_unit_ref" in foreign_verdict.detail


def test_v1_checked_stage_account_still_agrees_without_v2_provenance() -> None:
    roots = _checked_stage_roots()
    account = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(_benign_terminal(),),
        account_residual_terminals=(),
        source_account_roots=roots,
    )
    assert account.schema == "timeline.checked_transition_history_input_account.internal.v1"
    assert account.source_account_roots == roots
    assert account.source_compilation_provenance is None
    assert type(check_timeline_complete_history_input_account(account)) is (
        TimelineCompleteHistoryInputAgreement
    )


def test_overflow_category_swap_and_action_overflow_weight_zero() -> None:
    expression = TimelineSourceCompilationCountedOverflow(
        original_overflow_root=_root("expr-overflow"),
        omitted_count=2,
        omitted_digest=_root("expr-digest"),
    )
    residual = TimelineSourceCompilationCountedOverflow(
        original_overflow_root=_root("resid-overflow"),
        omitted_count=2,
        omitted_digest=_root("resid-digest"),
    )
    terminal = _source_compilation_terminal()
    base = _compilation_roots(
        terminals=(terminal,),
        expression_overflow=expression,
        residual_overflow=residual,
    )
    swapped = _compilation_roots(
        terminals=(terminal,),
        expression_overflow=residual,
        residual_overflow=expression,
    )
    assert base.roots_root != swapped.roots_root
    action = TimelineSourceCompilationActionOverflowMetadata(
        action_overflow_root=_root("action-overflow")
    )
    with_action = _compilation_roots(terminals=(terminal,), action_overflow=action)
    assert with_action.action_overflow.action_overflow_metadata_root != (
        TimelineSourceCompilationActionOverflowMetadata(
            action_overflow_root=None
        ).action_overflow_metadata_root
    )
    # Action overflow must not change represented unit weight.
    assert with_action.represented_unit_weight == base.represented_unit_weight


def test_retained_negative_count_distinct_from_represented_weight() -> None:
    terminal = _source_compilation_terminal()
    row = _source_negative_row(terminal, represented_unit_count=3)
    provenance = _compilation_roots(rows=(row,))
    assert provenance.retained_source_negative_count == 1
    assert provenance.represented_unit_weight == 3
    assert provenance.checked_member_ref_count == 0


def test_source_expression_fanout_checked_member_crosswalk_shape() -> None:
    crosswalk = (
        TimelineSourceCompilationCheckedMemberRef(
            member_ref=_root("member-a"),
            history_terminal_root=_root("term-a"),
            member_outcome=TimelineSourceCompilationCheckedMemberOutcome.COMMITTED,
        ),
        TimelineSourceCompilationCheckedMemberRef(
            member_ref=_root("member-b"),
            history_terminal_root=_root("term-b"),
            member_outcome=TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE,
        ),
        TimelineSourceCompilationCheckedMemberRef(
            member_ref=_root("member-c"),
            history_terminal_root=_root("term-c"),
            member_outcome=(
                TimelineSourceCompilationCheckedMemberOutcome.REQUIRED_EFFECT_UNRESOLVED
            ),
        ),
    )
    row = TimelineSourceCompilationUnitRow(
        source_unit_root=_root("expression"),
        eligibility_terminal_root=_root("elig-fanout"),
        represented_unit_count=1,
        disposition=TimelineSourceCompilationCheckedMemberArm(
            member_crosswalk=crosswalk
        ),
    )
    provenance = TimelineSourceCompilationProvenanceRoots(
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        acquired_revision_root=_root("acquired"),
        denominator_account_root=_root("denominator"),
        receiving_relation_root=_root("receiving"),
        eligibility_account_root=_root("eligibility"),
        unit_rows=(row,),
        expression_overflow=_empty_overflow(),
        residual_overflow=_empty_overflow(),
        action_overflow=TimelineSourceCompilationActionOverflowMetadata(
            action_overflow_root=None
        ),
    )
    assert provenance.represented_unit_weight == 1
    assert provenance.checked_member_ref_count == 3
    assert provenance.retained_source_negative_count == 0


def test_ordinary_handoff_arm_is_not_applied_success_without_join_input() -> None:
    handoff = _root("handoff")
    ops = (_root("op-a"), _root("op-b"))
    population_root = timeline_identity_hash(
        {
            "schema": (
                "timeline.source_compilation_ordinary_operation_population.internal.v2"
            ),
            "checked_partition_handoff_ref": handoff,
            "ordinary_operation_refs": list(ops),
        }
    )
    row = TimelineSourceCompilationUnitRow(
        source_unit_root=_root("outside"),
        eligibility_terminal_root=_root("elig-outside"),
        represented_unit_count=1,
        disposition=TimelineSourceCompilationOrdinaryHandoffArm(
            checked_partition_handoff_ref=handoff,
            ordinary_operation_population_root=population_root,
            ordinary_zero_output_receipt_root=None,
        ),
    )
    provenance = TimelineSourceCompilationProvenanceRoots(
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        acquired_revision_root=_root("acquired"),
        denominator_account_root=_root("denominator"),
        receiving_relation_root=_root("receiving"),
        eligibility_account_root=_root("eligibility"),
        unit_rows=(row,),
        expression_overflow=_empty_overflow(),
        residual_overflow=_empty_overflow(),
        action_overflow=TimelineSourceCompilationActionOverflowMetadata(
            action_overflow_root=None
        ),
    )
    assert provenance.ordinary_handoff_row_count == 1
    # Missing join inputs refuse; presence of the arm alone is not success.
    missing = check_timeline_source_compilation_ordinary_handoff_join(provenance, ())
    assert type(missing) is TimelineCompleteHistoryInputDisagreement
    joined = check_timeline_source_compilation_ordinary_handoff_join(
        provenance,
        (
            TimelineSourceCompilationOrdinaryHandoffJoinInput(
                checked_partition_handoff_ref=handoff,
                ordinary_operation_population_root=population_root,
                ordinary_zero_output_receipt_root=None,
                ordinary_operation_refs=ops,
            ),
        ),
    )
    assert type(joined) is TimelineSourceCompilationOrdinaryHandoffJoinAgreement
    assert joined.provenance_roots_root == provenance.roots_root
    assert joined.matched_handoff_refs == (handoff,)
    duplicate_handoff_row = TimelineSourceCompilationUnitRow(
        source_unit_root=_root("outside-duplicate"),
        eligibility_terminal_root=_root("elig-outside-duplicate"),
        represented_unit_count=1,
        disposition=row.disposition,
    )
    duplicate_handoff = check_timeline_source_compilation_ordinary_handoff_join(
        _compilation_roots(rows=(row, duplicate_handoff_row)),
        (),
    )
    assert type(duplicate_handoff) is TimelineCompleteHistoryInputDisagreement
    assert duplicate_handoff.path == "provenance.unit_rows"
    assert "handoff refs must be unique" in duplicate_handoff.detail


def test_checked_roots_remain_mandatory_shape() -> None:
    roots = TimelineCheckedTransitionSourceAccountRoots(
        checked_input_account_root=_root("input"),
        checked_closure_root=_root("closure"),
        checked_plan_account_root=_root("plan"),
        plan_value_root=None,
        checked_transition_root=None,
        checked_disposition_root=None,
    )
    assert roots.checked_input_account_root
    with pytest.raises(ValueError, match="present together"):
        TimelineCheckedTransitionSourceAccountRoots(
            checked_input_account_root=_root("input"),
            checked_closure_root=_root("closure"),
            checked_plan_account_root=_root("plan"),
            plan_value_root=_root("plan_value"),
            checked_transition_root=_root("transition"),
            checked_disposition_root=None,
        )


def test_core_checker_rejects_rerooted_zero_weight_source_row() -> None:
    terminal = _source_compilation_terminal(tag="zero-weight")
    row = _source_negative_row(terminal)
    object.__setattr__(row, "represented_unit_count", 0)
    object.__setattr__(
        row,
        "row_root",
        timeline_identity_hash(
            {
                "schema": "timeline.source_compilation_unit_row.internal.v2",
                "source_unit_root": row.source_unit_root,
                "eligibility_terminal_root": row.eligibility_terminal_root,
                "represented_unit_count": 0,
                "disposition": _source_compilation_disposition_wire(row.disposition),
            }
        ),
    )
    account = _account_for(terminal, _compilation_roots(rows=(row,)))
    verdict = check_timeline_complete_history_input_account(account)
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert verdict.code is TimelineCompleteHistoryInputDisagreementCode.COUNT
    assert verdict.path.endswith("represented_unit_count")


def test_ordinary_join_reconstructs_counts_after_provenance_rows_are_erased() -> None:
    provenance = _compilation_roots()
    object.__setattr__(provenance, "unit_rows", ())
    verdict = check_timeline_source_compilation_ordinary_handoff_join(provenance, ())
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert verdict.code is TimelineCompleteHistoryInputDisagreementCode.COUNT
    assert verdict.path == "provenance.represented_unit_weight"


def test_ordinary_join_rejects_nonempty_refs_for_zero_output_receipt() -> None:
    handoff = _root("zero-handoff")
    receipt = _root("zero-receipt")
    row = TimelineSourceCompilationUnitRow(
        source_unit_root=_root("ordinary-source"),
        eligibility_terminal_root=_root("ordinary-eligibility"),
        represented_unit_count=1,
        disposition=TimelineSourceCompilationOrdinaryHandoffArm(
            checked_partition_handoff_ref=handoff,
            ordinary_operation_population_root=None,
            ordinary_zero_output_receipt_root=receipt,
        ),
    )
    provenance = _compilation_roots(rows=(row,))
    join = TimelineSourceCompilationOrdinaryHandoffJoinInput(
        checked_partition_handoff_ref=handoff,
        ordinary_operation_population_root=None,
        ordinary_zero_output_receipt_root=receipt,
        ordinary_operation_refs=(),
    )
    object.__setattr__(join, "ordinary_operation_refs", (_root("unaccounted-op"),))
    verdict = check_timeline_source_compilation_ordinary_handoff_join(provenance, (join,))
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert verdict.path.endswith("ordinary_operation_refs")


def test_core_checker_repeats_v2_and_checked_roots_terminal_obligations() -> None:
    source = _source_compilation_terminal(tag="schema-bypass")
    v1_bypass = _account_for(source, _compilation_roots(terminals=(source,)))
    object.__setattr__(v1_bypass, "source_account_roots", _checked_stage_roots())
    object.__setattr__(v1_bypass, "source_compilation_provenance", None)
    object.__setattr__(
        v1_bypass,
        "schema",
        "timeline.checked_transition_history_input_account.internal.v1",
    )
    _reroot_history_account(v1_bypass)
    rejected_sourcecomp = check_timeline_complete_history_input_account(v1_bypass)
    assert type(rejected_sourcecomp) is TimelineCompleteHistoryInputDisagreement
    assert rejected_sourcecomp.code is TimelineCompleteHistoryInputDisagreementCode.SPECIES
    assert "SOURCE_COMPILATION_UNIT_UNRESOLVED" in rejected_sourcecomp.detail

    benign = _benign_terminal("missing-roots", 0)
    row = _checked_member_row(
        tag="missing-roots",
        crosswalk=(
            TimelineSourceCompilationCheckedMemberRef(
                member_ref=benign.input_unit_ref,
                history_terminal_root=benign.terminal_root,
                member_outcome=TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE,
            ),
        ),
    )
    mixed = _v2_account(
        members=(source, benign),
        provenance=_compilation_roots(rows=(_source_negative_row(source), row)),
    )
    object.__setattr__(mixed, "source_account_roots", None)
    _reroot_history_account(mixed)
    rejected_checked = check_timeline_complete_history_input_account(mixed)
    assert type(rejected_checked) is TimelineCompleteHistoryInputDisagreement
    assert rejected_checked.code is TimelineCompleteHistoryInputDisagreementCode.SPECIES
    assert "checked-stage terminals" in rejected_checked.detail


def test_core_checker_rejects_zero_overflow_count_with_retained_roots() -> None:
    terminal = _source_compilation_terminal(tag="overflow-shape")
    overflow = TimelineSourceCompilationCountedOverflow(
        original_overflow_root=_root("omitted-original"),
        omitted_count=2,
        omitted_digest=_root("omitted-digest"),
    )
    provenance = _compilation_roots(terminals=(terminal,), expression_overflow=overflow)
    account = _account_for(terminal, provenance)
    object.__setattr__(overflow, "omitted_count", 0)
    verdict = check_timeline_complete_history_input_account(account)
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert verdict.code is TimelineCompleteHistoryInputDisagreementCode.COUNT
    assert verdict.path.endswith("expression_overflow")


def test_core_checker_repeats_empty_compilation_account_root_obligation() -> None:
    account = _v2_account(members=(), provenance=_compilation_roots(rows=()))
    assert type(check_timeline_complete_history_input_account(account)) is (
        TimelineCompleteHistoryInputAgreement
    )
    object.__setattr__(account, "source_account_roots", None)
    _reroot_history_account(account)
    verdict = check_timeline_complete_history_input_account(account)
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert verdict.code is TimelineCompleteHistoryInputDisagreementCode.SPECIES
    assert verdict.path == "account.source_account_roots"
    assert "without unresolved terminals" in verdict.detail


def test_ordinary_join_rejects_non_tuple_provenance_rows_before_rehash() -> None:
    provenance = _compilation_roots()
    object.__setattr__(provenance, "unit_rows", list(provenance.unit_rows))
    verdict = check_timeline_source_compilation_ordinary_handoff_join(provenance, ())
    assert type(verdict) is TimelineCompleteHistoryInputDisagreement
    assert verdict.code is TimelineCompleteHistoryInputDisagreementCode.SPECIES
    assert verdict.path == "provenance.unit_rows"
