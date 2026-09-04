"""Closed-account tests for the internal Finland fixed-date planner."""

import ast
import copy
import dataclasses
import datetime as dt
import hashlib
import inspect
import os
import subprocess
import sys
import textwrap
import typing
from collections.abc import Mapping
from enum import Enum, StrEnum
from pathlib import Path
from types import MappingProxyType

import lxml.etree as etree
import pytest

import lawvm.finland.actual_enacted_fixed_date_plan as plan_owner
from lawvm.core.branch_authority import BranchContext, DEFAULT_ENACTED_CONTEXT
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.temporal import (
    ActivationRule,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalScope,
)
from lawvm.core.timeline_temporal_events import TemporalStandaloneEvent
from lawvm.finland.actual_enacted_fixed_date_plan import (
    FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    ActualEnactedFixedDateDomainExcluded,
    ActualEnactedFixedDateFactContradicted,
    ActualEnactedFixedDateFactInvalid,
    ActualEnactedFixedDateFactUnavailable,
    ActualEnactedFixedDateMember,
    Contradicted,
    ContradictedStandaloneEvent,
    Conflicting,
    ExcludedApplicability,
    ExcludedEventApplicability,
    ExcludedEventHistoryDomain,
    FinlandActualEnactedFixedDateCommittedContributionPopulation,
    FinlandActualEnactedFixedDateFactInput,
    FinlandActualEnactedFixedDateFactPopulation,
    FinlandActualEnactedFixedDateJoinReason,
    FinlandActualEnactedFixedDateJoinDisposition,
    FinlandActualEnactedFixedDateMigrationPopulation,
    FinlandActualEnactedFixedDatePlanInputCarrier,
    FinlandActualEnactedFixedDatePlanInput,
    FinlandActualEnactedFixedDatePlanProfile,
    FinlandActualEnactedFixedDatePlanReason,
    FinlandActualEnactedFixedDateStandaloneEventPopulation,
    FinlandActualEnactedFixedDateJoinCheck,
    FinlandPlanComputationStatus,
    IncludedExecutable,
    Invalid,
    InvalidStandaloneEvent,
    PlanContradicted,
    PlanUnavailable,
    Produced,
    SameDateConflict,
    Unavailable,
    UnavailableStandaloneEvent,
    Withheld,
    _addresses_overlap,
    _same_date_conflicts,
    consume_finland_actual_enacted_fixed_date_plan_input,
    join_finland_actual_enacted_fixed_date_occurrence,
    produce_finland_actual_enacted_fixed_date_plan,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.effective_date_authority import (
    FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID,
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
    CrossActCommencementResidual,
    CrossSourceCommencementTrigger,
    ExcludedTargetStateCommencement,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
    qualify_fixed_entry_into_force_authority,
)
from lawvm.finland.johtolause.surface_model import MetaClauseScope
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceHandoffAlreadyConsumed,
    ProcessResultBuilder,
    _CheckedCompiledExactSectionReplaceHandoffState,
)
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import SourceRole
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from tests.test_fi_compiled_exact_section_replace import (
    _all_unavailable_population,
    _request,
    _run_process_route,
)


def _checked(population) -> FinlandCheckedCompiledExactSectionReplace:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population
    )
    agreement = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=account,
    )
    assert type(agreement) is FinlandCompiledExactSectionReplaceVerificationAgreement
    return FinlandCheckedCompiledExactSectionReplace(
        account=account,
        agreement=agreement,
    )


def _plan_input(
    checked: FinlandCheckedCompiledExactSectionReplace,
    *,
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...] = (),
    events: tuple[TemporalStandaloneEvent, ...] = (),
    profile: FinlandActualEnactedFixedDatePlanProfile = (
        FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
    ),
    policy: BranchContext = DEFAULT_ENACTED_CONTEXT,
    fact_population: FinlandActualEnactedFixedDateFactPopulation | None = None,
    event_population: (
        FinlandActualEnactedFixedDateStandaloneEventPopulation | None
    ) = None,
    migrations: FinlandActualEnactedFixedDateMigrationPopulation | None = None,
    contributions: (
        FinlandActualEnactedFixedDateCommittedContributionPopulation | None
    ) = None,
) -> FinlandActualEnactedFixedDatePlanInput:
    return FinlandActualEnactedFixedDatePlanInput(
        checked_handoff=checked,
        date_facts=(
            fact_population
            if fact_population is not None
            else FinlandActualEnactedFixedDateFactPopulation.from_facts(facts)
        ),
        standalone_events=(
            event_population
            if event_population is not None
            else FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                events
            )
        ),
        profile=profile,
        policy=policy,
        migrations=(
            migrations
            if migrations is not None
            else FinlandActualEnactedFixedDateMigrationPopulation.empty()
        ),
        committed_contributions=(
            contributions
            if contributions is not None
            else FinlandActualEnactedFixedDateCommittedContributionPopulation.empty()
        ),
    )


def _real_input(
    *,
    amendment_id: str,
    parent_id: str,
    request: FinlandSourceFormulaOccurrenceRequest,
) -> FinlandActualEnactedFixedDatePlanInput:
    projections: list[FiSourceWitnessProjection] = []
    _, populations = _run_process_route(
        amendment_id=amendment_id,
        parent_id=parent_id,
        request=request,
        member_sink_present=True,
        source_witness_projections_out=projections,
    )
    checked = _checked(populations[0])
    source_bytes = get_corpus().read_source(amendment_id)
    assert source_bytes is not None
    qualification = qualify_fixed_entry_into_force_authority(
        etree.fromstring(source_bytes),
        source_ref=amendment_id,
        source_bytes=source_bytes,
    )
    authority = qualification.authority
    assert authority is not None
    temporal = AmendmentTemporalAuthority(
        effective_date=authority.effective_date,
        expiry_date=None,
        issue_date=None,
        effective_step=FI_TYPED_ENTRY_INTO_FORCE_STEP,
        primary_activation_rule=authority.activation_rule,
        typed_contingent=False,
        fixed_entry_into_force_authority=authority,
    )
    facts = tuple(
        FinlandActualEnactedFixedDateFactInput(
            occurrence=terminal,
            source_witness=projections[0],
            qualification=qualification,
            temporal_authority=temporal,
        )
        for terminal in checked.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    return _plan_input(checked, facts=facts)


@pytest.fixture(scope="module")
def primary_input() -> FinlandActualEnactedFixedDatePlanInput:
    return _real_input(
        amendment_id="2026/87",
        parent_id="2023/127",
        request=_request(),
    )


@pytest.fixture(scope="module")
def replication_input() -> FinlandActualEnactedFixedDatePlanInput:
    return _real_input(
        amendment_id="2026/100",
        parent_id="2024/716",
        request=FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
            affecting_work_id="2026/100",
            affected_work_id="2024/716",
            labels=("1",),
        ),
    )


def _input_with_exclusion_value(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
    marker: str,
) -> FinlandActualEnactedFixedDatePlanInput:
    """Change only the typed target-state exclusion in one retained fact."""

    first = plan_input.date_facts.facts[0]
    qualification = first.qualification
    temporal_authority = first.temporal_authority
    assert qualification is not None
    authority = qualification.authority
    assert authority is not None
    clause_text = f"target-state commencement witness {marker}"
    byte_offset = authority.source_anchor.byte_offset + 100 + len(marker)
    exclusion = ExcludedTargetStateCommencement(
        source_locator=(
            "hcontainer:name=statuteTextWrapper/content/"
            f"p[target-state@byte:{byte_offset}]"
        ),
        clause_text=clause_text,
        surface_rule_id="meta_parse:commencement_target_provision",
        scope=MetaClauseScope.TARGET_PROVISION,
        source_anchor=SourceAnchor(
            source_artifact_id=authority.source_ref,
            byte_offset=byte_offset,
            byte_len=len(clause_text.encode("utf-8")),
            quote_hash=(
                "sha256:"
                + hashlib.sha256(clause_text.encode("utf-8")).hexdigest()
            ),
        ),
    )
    changed_authority = dataclasses.replace(
        authority,
        excluded_target_state_commencements=(exclusion,),
    )
    changed_qualification = dataclasses.replace(
        qualification,
        authority=changed_authority,
        clause_snippet=changed_authority.clause_text,
    )
    assert temporal_authority is not None
    changed_temporal_authority = dataclasses.replace(
        temporal_authority,
        fixed_entry_into_force_authority=changed_authority,
    )
    changed_fact = dataclasses.replace(
        first,
        qualification=changed_qualification,
        temporal_authority=changed_temporal_authority,
    )
    return dataclasses.replace(
        plan_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (changed_fact, *plan_input.date_facts.facts[1:])
        ),
    )


@dataclasses.dataclass(frozen=True, slots=True)
class _AccountInputReconstruction:
    input_subject_root: str
    w2a_agreements: tuple[
        FinlandCompiledExactSectionReplaceVerificationAgreement, ...
    ]
    joins: tuple[plan_owner.FinlandActualEnactedFixedDateOccurrenceJoin, ...]
    occurrence_terminals: tuple[
        plan_owner.FinlandActualEnactedFixedDateOccurrenceTerminalRow, ...
    ]
    members: tuple[plan_owner.FinlandActualEnactedFixedDatePlanMember, ...]
    conflicts: tuple[SameDateConflict, ...]
    waves: tuple[plan_owner.FinlandActualEnactedFixedDateWave, ...]
    linearization: plan_owner.FinlandActualEnactedFixedDateLinearization
    membership_root: str
    conflict_root: str
    wave_root: str
    linearization_root: str
    plan_value_root: str | None
    account_root: str


def _reconstruct_from_account_input(
    account: plan_owner.FinlandActualEnactedFixedDatePlanAccount,
) -> _AccountInputReconstruction:
    """Recompute required valid vectors from only the retained input carrier."""

    carrier = account.input_carrier
    checked = carrier.checked_handoff
    w2a_account = checked.account
    verification = verify_finland_compiled_exact_section_replace(
        checked_population=w2a_account.source_population,
        product=w2a_account,
    )
    assert type(verification) is FinlandCompiledExactSectionReplaceVerificationAgreement
    verifications = (verification,)
    assert verification == checked.agreement
    assert carrier.carrier_root == carrier.recompute_carrier_root()
    input_subject_root = carrier.recompute_input_subject_root()

    facts_by_key: dict[
        tuple[str, str],
        tuple[plan_owner.FinlandActualEnactedFixedDateRetainedFactInput, ...],
    ] = {}
    for fact in carrier.date_facts.facts:
        key = (
            fact.occurrence.occurrence.occurrence_id,
            fact.occurrence.occurrence.construction.replace_action_root,
        )
        facts_by_key[key] = (*facts_by_key.get(key, ()), fact)
    assert (
        carrier.date_facts.claimed_population_root
        == carrier.date_facts.recompute_population_root()
    )

    joins: list[plan_owner.FinlandActualEnactedFixedDateOccurrenceJoin] = []
    provisional_members: list[
        plan_owner.FinlandActualEnactedFixedDatePlanMember
    ] = []
    terminal_rows: list[
        plan_owner.FinlandActualEnactedFixedDateOccurrenceTerminalRow
    ] = []
    for checked_occurrence in carrier.positive_occurrences:
        positive = checked_occurrence.occurrence
        occurrence = positive.occurrence
        key = (occurrence.occurrence_id, occurrence.construction.replace_action_root)
        matching_facts = facts_by_key[key]
        assert len(matching_facts) == 1
        fact = matching_facts[0]
        joined = join_finland_actual_enacted_fixed_date_occurrence(
            checked=checked_occurrence.checked_handoff,
            occurrence=positive,
            source_witness=(
                fact.source_witness.restore()
                if fact.source_witness is not None
                else None
            ),
            qualification=fact.qualification,
            temporal_authority=fact.temporal_authority,
            policy=carrier.policy,
            profile=carrier.profile,
            aggregate_root_matches=True,
        )
        joins.append(joined)
        terminal = joined.terminal
        if type(terminal) is ActualEnactedFixedDateMember:
            member_ref = plan_owner._plan_member_ref(
                input_subject_root=input_subject_root,
                occurrence_id=terminal.occurrence_id,
                replace_action_root=terminal.replace_action_root,
            )
            provisional_members.append(
                plan_owner.FinlandActualEnactedFixedDatePlanMember(
                    member_ref=member_ref,
                    occurrence_id=terminal.occurrence_id,
                    replace_action_root=terminal.replace_action_root,
                    affecting_work_id=(
                        checked_occurrence.request_affecting_work_id
                    ),
                    source_member_order=checked_occurrence.source_member_order,
                    effective_instant=terminal.effective_instant,
                    write_regions=checked_occurrence.write_regions,
                )
            )
            plan_terminal = IncludedExecutable(
                member_ref=member_ref,
                effective_instant=terminal.effective_instant,
            )
        else:
            assert type(terminal) is ActualEnactedFixedDateDomainExcluded
            if terminal.axis is plan_owner.FinlandFixedDateExclusionAxis.APPLICABILITY:
                plan_terminal = ExcludedApplicability(
                    reason=FinlandActualEnactedFixedDatePlanReason.JOIN_DOMAIN_EXCLUDED,
                    witness_refs=terminal.witness_refs,
                )
            else:
                plan_terminal = plan_owner.ExcludedHistoryDomain(
                    reason=FinlandActualEnactedFixedDatePlanReason.JOIN_DOMAIN_EXCLUDED,
                    witness_refs=terminal.witness_refs,
                )
        terminal_rows.append(
            plan_owner.FinlandActualEnactedFixedDateOccurrenceTerminalRow(
                occurrence_id=occurrence.occurrence_id,
                terminal=plan_terminal,
            )
        )

    conflicts = plan_owner._same_date_conflicts(tuple(provisional_members))
    conflicted_refs = {
        endpoint
        for conflict in conflicts
        for endpoint in (conflict.first, conflict.second)
    }
    member_by_occurrence = {
        member.occurrence_id: member for member in provisional_members
    }
    if conflicted_refs:
        replaced_rows: list[
            plan_owner.FinlandActualEnactedFixedDateOccurrenceTerminalRow
        ] = []
        for row in terminal_rows:
            member = member_by_occurrence.get(row.occurrence_id)
            if member is None or member.member_ref not in conflicted_refs:
                replaced_rows.append(row)
                continue
            replaced_rows.append(
                plan_owner.FinlandActualEnactedFixedDateOccurrenceTerminalRow(
                    occurrence_id=row.occurrence_id,
                    terminal=Conflicting(
                        conflict_refs=tuple(
                            conflict.conflict_ref
                            for conflict in conflicts
                            if member.member_ref in (conflict.first, conflict.second)
                        )
                    ),
                )
            )
        terminal_rows = replaced_rows
    members = tuple(
        sorted(
            (
                member
                for member in provisional_members
                if member.member_ref not in conflicted_refs
            ),
            key=plan_owner._member_sort_key,
        )
    )

    assert carrier.standalone_events.events == ()
    assert (
        carrier.standalone_events.claimed_population_root
        == carrier.standalone_events.recompute_population_root()
    )
    assert carrier.migrations.unit_refs == ()
    assert (
        carrier.migrations.claimed_population_root
        == carrier.migrations.recompute_population_root()
    )
    assert carrier.committed_contributions.unit_refs == ()
    assert (
        carrier.committed_contributions.claimed_population_root
        == carrier.committed_contributions.recompute_population_root()
    )

    dependencies: tuple[plan_owner.SameDateDependency, ...] = ()
    occurrence_linearization = plan_owner._topological_linearization(
        members, dependencies
    )
    linearization = plan_owner.FinlandActualEnactedFixedDateLinearization(
        occurrence_member_refs=occurrence_linearization,
        event_refs=(),
    )
    instants = sorted({member.effective_instant for member in members})
    waves = tuple(
        plan_owner.FinlandActualEnactedFixedDateWave(
            effective_instant=instant,
            occurrence_member_refs=tuple(
                member_ref
                for member_ref in occurrence_linearization
                if next(
                    member for member in members if member.member_ref == member_ref
                ).effective_instant
                == instant
            ),
            event_refs=(),
        )
        for instant in instants
    )
    joins_tuple = tuple(sorted(joins, key=lambda joined: joined.occurrence_id))
    terminal_rows_tuple = tuple(
        sorted(terminal_rows, key=lambda row: row.occurrence_id)
    )
    crosswalk = tuple(
        sorted(
            plan_owner._crosswalk(w2a_account),
            key=lambda row: (row.owner_kind.value, row.input_ref, row.owner_ref),
        )
    )

    occurrence_terminal_root = plan_owner._rooted_rows(
        plan_owner._OCCURRENCE_TERMINAL_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_occurrence_terminals.v1",
        [
            plan_owner._occurrence_terminal_projection(row)
            for row in terminal_rows_tuple
        ],
    )
    event_terminal_root = plan_owner._rooted_rows(
        plan_owner._EVENT_TERMINAL_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_event_terminals.v1",
        [],
    )
    input_crosswalk_root = plan_owner._rooted_rows(
        plan_owner._INPUT_CROSSWALK_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_input_crosswalk.v1",
        [
            {
                "input_ref": row.input_ref,
                "owner_kind": row.owner_kind.value,
                "owner_ref": row.owner_ref,
            }
            for row in crosswalk
        ],
    )
    membership_root = leaf_hash(
        plan_owner._MEMBERSHIP_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_membership.v1",
            "occurrence_members": [
                plan_owner._member_projection(member) for member in members
            ],
            "standalone_event_members": [],
        },
    )
    dependency_root = plan_owner._rooted_rows(
        plan_owner._DEPENDENCY_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_dependencies.v1",
        [],
    )
    conflict_root = plan_owner._rooted_rows(
        plan_owner._CONFLICT_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_conflicts.v1",
        [plan_owner._conflict_projection(conflict) for conflict in conflicts],
    )
    wave_root = plan_owner._rooted_rows(
        plan_owner._WAVE_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_waves.v1",
        [plan_owner._wave_projection(wave) for wave in waves],
    )
    linearization_root = leaf_hash(
        plan_owner._LINEARIZATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_linearization.v1",
            "occurrence_member_refs": list(linearization.occurrence_member_refs),
            "event_refs": [],
        },
    )
    produced = not conflicts
    plan_value_root = (
        leaf_hash(
            plan_owner._PLAN_VALUE_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_plan_value.v1",
                "profile_id": carrier.profile.profile_id,
                "policy_root": plan_owner._policy_root(carrier.policy),
                "membership_root": membership_root,
                "dependency_root": dependency_root,
                "conflict_root": conflict_root,
                "wave_root": wave_root,
                "linearization_root": linearization_root,
            },
        )
        if produced
        else None
    )
    coverage = plan_owner.FinlandActualEnactedFixedDatePlanCoverage(
        w2a_member_inputs=len(w2a_account.member_terminals),
        w2a_residual_inputs=len(w2a_account.upstream_residuals),
        crosswalk_rows=len(crosswalk),
        positive_occurrences=len(carrier.positive_occurrences),
        occurrence_terminals=len(terminal_rows_tuple),
        standalone_event_inputs=0,
        standalone_event_terminals=0,
        executable_occurrences=len(members),
        executable_events=0,
    )
    account_root = leaf_hash(
        plan_owner._PLAN_ACCOUNT_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_plan_account.v2",
            "producer_id": plan_owner._PLAN_PRODUCER_ID,
            "input_subject_root": input_subject_root,
            "input_carrier_root": carrier.carrier_root,
            "join_roots": [joined.relation_root for joined in joins_tuple],
            "occurrence_terminal_root": occurrence_terminal_root,
            "event_terminal_root": event_terminal_root,
            "input_crosswalk_root": input_crosswalk_root,
            "membership_root": membership_root,
            "dependency_root": dependency_root,
            "conflict_root": conflict_root,
            "wave_root": wave_root,
            "linearization_root": linearization_root,
            "plan_value_root": plan_value_root,
            "residuals": [],
            "coverage": {
                "w2a_member_inputs": coverage.w2a_member_inputs,
                "w2a_residual_inputs": coverage.w2a_residual_inputs,
                "crosswalk_rows": coverage.crosswalk_rows,
                "positive_occurrences": coverage.positive_occurrences,
                "occurrence_terminals": coverage.occurrence_terminals,
                "standalone_event_inputs": coverage.standalone_event_inputs,
                "standalone_event_terminals": coverage.standalone_event_terminals,
                "executable_occurrences": coverage.executable_occurrences,
                "executable_events": coverage.executable_events,
            },
            "live_input_roots": {
                "date_facts": carrier.date_facts.recompute_population_root(),
                "standalone_events": (
                    carrier.standalone_events.recompute_population_root()
                ),
                "migrations": carrier.migrations.recompute_population_root(),
                "committed_contributions": (
                    carrier.committed_contributions.recompute_population_root()
                ),
            },
            "whole_work_programme": FinlandPlanComputationStatus.NOT_COMPUTED.value,
            "base_origin": FinlandPlanComputationStatus.NOT_COMPUTED.value,
        },
    )
    return _AccountInputReconstruction(
        input_subject_root=input_subject_root,
        w2a_agreements=verifications,
        joins=joins_tuple,
        occurrence_terminals=terminal_rows_tuple,
        members=members,
        conflicts=conflicts,
        waves=waves,
        linearization=linearization,
        membership_root=membership_root,
        conflict_root=conflict_root,
        wave_root=wave_root,
        linearization_root=linearization_root,
        plan_value_root=plan_value_root,
        account_root=account_root,
    )


def _assert_account_input_reconstructs(
    account: plan_owner.FinlandActualEnactedFixedDatePlanAccount,
) -> None:
    reconstructed = _reconstruct_from_account_input(account)
    assert reconstructed.input_subject_root == account.input_subject_root
    assert reconstructed.w2a_agreements == (
        account.input_carrier.checked_handoff.agreement,
    )
    assert reconstructed.joins == account.joins
    assert tuple(joined.terminal for joined in reconstructed.joins) == tuple(
        joined.terminal for joined in account.joins
    )
    assert reconstructed.occurrence_terminals == account.occurrence_terminals
    assert reconstructed.members == account.members
    assert reconstructed.conflicts == account.conflicts
    assert reconstructed.waves == account.waves
    assert reconstructed.linearization == account.linearization
    assert reconstructed.membership_root == account.membership_root
    assert reconstructed.conflict_root == account.conflict_root
    assert reconstructed.wave_root == account.wave_root
    assert reconstructed.linearization_root == account.linearization_root
    assert reconstructed.plan_value_root == account.plan_value_root
    assert reconstructed.account_root == account.account_root


def _attempt_frozen_assignment(
    carrier: object,
    field_name: str,
    replacement: object,
) -> None:
    setattr(carrier, field_name, replacement)


def _assert_entire_object_graph_is_deeply_immutable(root: object) -> None:
    """Walk every account value; no mutable object may survive retention."""

    pending: list[tuple[str, object]] = [("account", root)]
    visited: set[int] = set()
    violations: list[str] = []
    while pending:
        path, value = pending.pop()
        if id(value) in visited:
            continue
        visited.add(id(value))
        if isinstance(value, (dict, list, set, bytearray)):
            violations.append(
                f"mutable {type(value).__name__} reachable at {path}"
            )
            if isinstance(value, dict):
                pending.extend(
                    (f"{path}.key[{index}]", key)
                    for index, key in enumerate(value)
                )
                pending.extend(
                    (f"{path}[{key!r}]", nested)
                    for key, nested in value.items()
                )
            else:
                pending.extend(
                    (f"{path}[{index}]", nested)
                    for index, nested in enumerate(value)
                )
            continue
        if value is None or isinstance(
            value,
            (str, int, float, bool, bytes, dt.date, Enum),
        ):
            continue
        if dataclasses.is_dataclass(value):
            parameters = type(value).__dataclass_params__
            if not parameters.frozen:
                violations.append(f"non-frozen dataclass reachable at {path}")
            if hasattr(value, "__dict__"):
                violations.append(
                    f"dataclass with writable __dict__ reachable at {path}: "
                    f"{type(value).__name__}"
                )
            pending.extend(
                (f"{path}.{field.name}", getattr(value, field.name))
                for field in dataclasses.fields(value)
            )
            continue
        if isinstance(value, Mapping):
            if type(value) not in (FrozenDict, MappingProxyType):
                violations.append(f"non-frozen mapping reachable at {path}")
            pending.extend(
                (f"{path}.key[{index}]", key)
                for index, key in enumerate(value)
            )
            pending.extend(
                (f"{path}[{key!r}]", nested)
                for key, nested in value.items()
            )
            continue
        if isinstance(value, (tuple, frozenset)):
            pending.extend(
                (f"{path}[{index}]", nested)
                for index, nested in enumerate(value)
            )
            continue
        if hasattr(value, "__dict__"):
            violations.append(
                f"object with writable __dict__ reachable at {path}: "
                f"{type(value).__name__}"
            )
            pending.extend(
                (f"{path}.{name}", nested)
                for name, nested in vars(value).items()
            )
            continue
        slots: list[str] = []
        for value_type in type(value).__mro__:
            declared_slots = value_type.__dict__.get("__slots__", ())
            if type(declared_slots) is str:
                slots.append(declared_slots)
            else:
                slots.extend(declared_slots)
        if not slots:
            violations.append(
                f"uninspectable object reachable at {path}: {type(value).__name__}"
            )
        pending.extend(
            (f"{path}.{slot}", getattr(value, slot))
            for slot in slots
            if slot not in {"__dict__", "__weakref__"} and hasattr(value, slot)
        )
    assert not violations, "\n".join(violations)


def test_retained_input_is_deeply_immutable_and_exactly_restorable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    baseline = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    assert type(baseline) is Produced
    _assert_account_input_reconstructs(baseline.account)

    mutable_leaf = ["before"]
    affected_work = (
        primary_input.date_facts.facts[0]
        .occurrence.occurrence.source.request.affected_work_id
    )
    event = TemporalEvent(
        event_id="retained-event",
        kind="commence",
        scope=TemporalScope(
            target_statute=affected_work,
            predicates=({"probe": mutable_leaf},),
        ),
        effective="2099-01-02",
    )
    event_input = dataclasses.replace(
        primary_input,
        standalone_events=(
            FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                (
                    TemporalStandaloneEvent(
                        execution_date="2099-01-02",
                        event_id="retained-event",
                        event=event,
                    ),
                )
            )
        ),
    )
    outcome = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=event_input
    )
    assert type(outcome) is Produced
    carrier = outcome.account.input_carrier
    _assert_entire_object_graph_is_deeply_immutable(outcome.account)

    retained_fact = carrier.date_facts.facts[0]
    snapshot = retained_fact.source_witness
    assert snapshot is not None and snapshot.record is not None
    metadata = snapshot.record.source_unit.semantic_metadata
    assert type(metadata) is FrozenDict
    carrier_root = carrier.carrier_root
    subject_root = carrier.input_subject_root
    with pytest.raises(TypeError, match="immutable"):
        metadata["language"] = "sv"

    mutable_leaf.append("after")

    assert carrier.recompute_carrier_root() == carrier_root
    assert carrier.recompute_input_subject_root() == subject_root

    restored_first = carrier.restore_plan_input()
    restored_second = carrier.restore_plan_input()
    assert type(restored_first) is FinlandActualEnactedFixedDatePlanInput
    assert type(restored_second) is FinlandActualEnactedFixedDatePlanInput
    first_projection = restored_first.date_facts.facts[0].source_witness
    second_projection = restored_second.date_facts.facts[0].source_witness
    assert type(first_projection) is FiSourceWitnessProjection
    assert type(second_projection) is FiSourceWitnessProjection
    assert first_projection == second_projection
    assert first_projection is not second_projection
    assert first_projection.record is not None
    assert second_projection.record is not None
    assert first_projection.record is not second_projection.record
    assert type(first_projection.record.source_unit.semantic_metadata) is dict
    first_predicate = (
        restored_first.standalone_events.events[0].event.scope.predicates[0]
    )
    second_predicate = (
        restored_second.standalone_events.events[0].event.scope.predicates[0]
    )
    assert first_predicate == {"probe": ["before"]}
    assert second_predicate == first_predicate
    assert first_predicate is not second_predicate
    reconstructed = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=restored_first
    )
    assert type(reconstructed) is Produced
    assert reconstructed.account == outcome.account

    changed_metadata = FrozenDict(
        {**dict(metadata), "retained_value_probe": "changed"}
    )
    changed_unit = dataclasses.replace(
        snapshot.record.source_unit,
        semantic_metadata=changed_metadata,
    )
    changed_record = dataclasses.replace(snapshot.record, source_unit=changed_unit)
    changed_snapshot = dataclasses.replace(snapshot, record=changed_record)
    changed_fact = dataclasses.replace(
        retained_fact,
        source_witness=changed_snapshot,
    )
    changed_population = dataclasses.replace(
        carrier.date_facts,
        facts=(changed_fact, *carrier.date_facts.facts[1:]),
    )
    changed_carrier = dataclasses.replace(carrier, date_facts=changed_population)
    assert changed_carrier.input_subject_root == carrier.input_subject_root
    assert changed_carrier.carrier_root != carrier.carrier_root


def test_typed_authority_exclusions_are_injective_in_fact_and_account_identity(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    first_input = _input_with_exclusion_value(primary_input, "alpha")
    second_input = _input_with_exclusion_value(primary_input, "beta")
    first = produce_finland_actual_enacted_fixed_date_plan(plan_input=first_input)
    second = produce_finland_actual_enacted_fixed_date_plan(plan_input=second_input)

    assert type(first) is Produced
    assert type(second) is Produced
    first_member_refs = {
        member.occurrence_id: member.member_ref for member in first.plan.members
    }
    second_member_refs = {
        member.occurrence_id: member.member_ref for member in second.plan.members
    }
    assert first_member_refs != second_member_refs
    assert first.plan.plan_value_root != second.plan.plan_value_root
    assert first.account.plan_value_root != second.account.plan_value_root
    assert first.account.plan_value_root == first.plan.plan_value_root
    assert second.account.plan_value_root == second.plan.plan_value_root
    assert (
        first_input.date_facts.claimed_population_root
        != second_input.date_facts.claimed_population_root
    )
    assert first.account.account_root != second.account.account_root
    assert (
        type(first.account.input_carrier)
        is FinlandActualEnactedFixedDatePlanInputCarrier
    )
    assert (
        type(second.account.input_carrier)
        is FinlandActualEnactedFixedDatePlanInputCarrier
    )
    assert (
        first.account.input_carrier.carrier_root
        != second.account.input_carrier.carrier_root
    )
    assert (
        first.account.input_carrier.input_subject_root
        == first.account.input_subject_root
    )
    assert (
        second.account.input_carrier.input_subject_root
        == second.account.input_subject_root
    )
    first_facts = first.account.input_carrier.date_facts
    second_facts = second.account.input_carrier.date_facts
    assert first_facts != second_facts
    with pytest.raises(dataclasses.FrozenInstanceError):
        _attempt_frozen_assignment(
            first.account.input_carrier, "date_facts", second_facts
        )
    with pytest.raises(dataclasses.FrozenInstanceError):
        _attempt_frozen_assignment(
            first.account.input_carrier.date_facts,
            "facts",
            second_facts.facts,
        )
    assert first.account.input_subject_root != second.account.input_subject_root


def test_primary_join_and_disjoint_wave_are_exact(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    result = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    assert type(result) is Produced
    assert [type(joined.terminal) for joined in result.account.joins] == [
        ActualEnactedFixedDateMember,
        ActualEnactedFixedDateMember,
    ]
    assert [member.effective_instant for member in result.plan.members] == [
        "2026-01-26",
        "2026-01-26",
    ]
    assert [member.write_regions[0].path[0][1] for member in result.plan.members] == [
        "3",
        "4",
    ]
    assert result.plan.dependencies == ()
    assert result.plan.conflicts == ()
    assert len(result.plan.waves) == 1
    assert result.plan.waves[0].occurrence_member_refs == (
        result.plan.linearization.occurrence_member_refs
    )
    assert result.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
    assert result.account.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
    assert result.authorizes_mutation is False
    assert result.replay_authorized is False
    assert result.plan.authorizes_mutation is False
    assert result.plan.replay_authorized is False


def test_replication_join_is_singleton_at_exact_date(
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    result = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=replication_input
    )
    assert type(result) is Produced
    assert len(result.plan.members) == 1
    assert result.plan.members[0].effective_instant == "2026-02-01"
    assert result.plan.members[0].write_regions[0].path == (("section", "1"),)
    assert result.plan.dependencies == result.plan.conflicts == ()


def test_join_has_nine_checks_and_explicit_terminal_precedence(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = primary_input.date_facts.facts[0]
    occurrence = fact.occurrence
    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=occurrence,
        source_witness=None,
        qualification=None,
        temporal_authority=None,
        policy=BranchContext(
            authority_layer="proposal",
            legal_status="commenced",
            branch_id="synthetic-proposal",
        ),
        profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        aggregate_root_matches=False,
    )
    assert tuple(result.check for result in joined.check_results) == tuple(
        FinlandActualEnactedFixedDateJoinCheck
    )
    assert len(joined.check_results) == 9
    assert type(joined.terminal) is ActualEnactedFixedDateFactUnavailable


@pytest.mark.parametrize(
    ("mutation", "expected"),
    (
        ("missing_source", ActualEnactedFixedDateFactUnavailable),
        ("wrong_profile", ActualEnactedFixedDateDomainExcluded),
        ("wrong_source", ActualEnactedFixedDateFactContradicted),
        ("absent_authority", ActualEnactedFixedDateFactUnavailable),
        ("deferred_authority", ActualEnactedFixedDateDomainExcluded),
        ("unresolved_authority", ActualEnactedFixedDateFactContradicted),
        ("nondefault_policy", ActualEnactedFixedDateDomainExcluded),
        ("stale_w2a_root", ActualEnactedFixedDateFactInvalid),
        ("mismatched_aggregate", ActualEnactedFixedDateFactContradicted),
    ),
)
def test_join_negative_domain_matrix(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    mutation: str,
    expected: type,
) -> None:
    fact = primary_input.date_facts.facts[0]
    checked = primary_input.checked_handoff
    projection = fact.source_witness
    qualification = fact.qualification
    temporal = fact.temporal_authority
    policy = primary_input.policy
    profile = primary_input.profile
    aggregate_matches = True
    if mutation == "missing_source":
        projection = None
    elif mutation == "wrong_profile":
        profile = dataclasses.replace(profile, source_role="official_checkpoint")
    elif mutation == "wrong_source":
        assert projection is not None
        projection = dataclasses.replace(projection, source_statute="2099/999")
    elif mutation == "absent_authority":
        qualification = FixedEntryIntoForceQualification(
            qualification_status=FixedEntryIntoForceQualificationStatus.ABSENT,
            reason_code="fi_entry_into_force_source_unavailable",
        )
    elif mutation == "deferred_authority":
        qualification = FixedEntryIntoForceQualification(
            qualification_status=(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA
            ),
            reason_code="fi_entry_into_force_explicit_metadata_present",
        )
    elif mutation == "unresolved_authority":
        qualification = FixedEntryIntoForceQualification(
            qualification_status=FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            reason_code="fi_entry_into_force_act_ambiguous",
        )
    elif mutation == "nondefault_policy":
        policy = BranchContext(
            authority_layer="proposal",
            legal_status="commenced",
            branch_id="synthetic-proposal",
        )
    elif mutation == "stale_w2a_root":
        stale_account = copy.copy(checked.account)
        object.__setattr__(stale_account, "account_root", "sha256:" + "0" * 64)
        checked = copy.copy(checked)
        object.__setattr__(checked, "account", stale_account)
    elif mutation == "mismatched_aggregate":
        aggregate_matches = False
    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=checked,
        occurrence=fact.occurrence,
        source_witness=projection,
        qualification=qualification,
        temporal_authority=temporal,
        policy=policy,
        profile=profile,
        aggregate_root_matches=aggregate_matches,
    )
    assert type(joined.terminal) is expected


def test_anchor_only_subject_perturbation_is_contradicted(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = primary_input.date_facts.facts[0]
    qualification = fact.qualification
    assert qualification is not None
    authority = qualification.authority
    assert authority is not None
    changed_anchor = dataclasses.replace(
        authority.source_anchor,
        source_artifact_id="2099/999",
    )
    # The typed authority constructor correctly rejects this hostile
    # disagreement; bypass it only to exercise the join's terminal algebra.
    changed_authority = copy.copy(authority)
    object.__setattr__(changed_authority, "source_anchor", changed_anchor)
    changed_qualification = dataclasses.replace(
        qualification,
        authority=changed_authority,
    )
    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=fact.source_witness,
        qualification=changed_qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    fixed_authority = next(
        result
        for result in joined.check_results
        if result.check is FinlandActualEnactedFixedDateJoinCheck.FIXED_AUTHORITY
    )
    source_subject = next(
        result
        for result in joined.check_results
        if result.check is FinlandActualEnactedFixedDateJoinCheck.SOURCE_SUBJECT
    )
    assert (
        source_subject.disposition
        is FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED
    )
    assert (
        source_subject.reason
        is FinlandActualEnactedFixedDateJoinReason.SOURCE_SUBJECT_DISAGREEMENT
    )
    assert (
        fixed_authority.disposition
        is FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED
    )
    assert type(joined.terminal) is ActualEnactedFixedDateFactContradicted


def _cross_source_temporal_facts(
    fact: FinlandActualEnactedFixedDateFactInput,
) -> tuple[FixedEntryIntoForceQualification, AmendmentTemporalAuthority]:
    trigger_source = "2027/11"
    clause_text = (
        "Tama myohempi saados tulee voimaan 1 paivana tammikuuta 2027."
    )
    activation_rule = ActivationRule(
        kind="fixed_date",
        effective_date="2027-01-01",
        raw_text=clause_text,
    )
    trigger = CrossSourceCommencementTrigger(
        target_statute_id=(
            fact.occurrence.occurrence.source.request.affecting_work_id
        ),
        target_instrument_id=trigger_source,
        trigger_source_ref=trigger_source,
        trigger_source_provision_ref="entry-into-force",
        clause_text=clause_text,
        effective_date=dt.date(2027, 1, 1),
        source_anchor=SourceAnchor(
            source_artifact_id=trigger_source,
            byte_offset=0,
            byte_len=len(clause_text.encode("utf-8")),
            quote_hash=(
                "sha256:"
                + hashlib.sha256(clause_text.encode("utf-8")).hexdigest()
            ),
        ),
        activation_rule=activation_rule,
    )
    residual = CrossActCommencementResidual(
        source_ref=trigger.target_statute_id,
        reason_code="fi_cross_act_commencement_schedule_unqualified",
        clause_snippet="foreign commencement remains outside this profile",
    )
    qualification = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.QUALIFIED,
        reason_code=FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID,
        clause_snippet=clause_text,
        cross_source_commencement_trigger=trigger,
        cross_act_commencement_residual=residual,
    )
    temporal_authority = AmendmentTemporalAuthority(
        effective_date=trigger.effective_date,
        expiry_date=None,
        issue_date=None,
        effective_step=FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
        primary_activation_rule=trigger.activation_rule,
        typed_contingent=False,
        cross_source_commencement_trigger=trigger,
    )
    return qualification, temporal_authority


def test_cross_source_temporal_family_is_excluded_but_absent_authority_is_unavailable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = primary_input.date_facts.facts[0]
    qualification, temporal_authority = _cross_source_temporal_facts(fact)
    excluded = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=fact.source_witness,
        qualification=qualification,
        temporal_authority=temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(excluded.terminal) is ActualEnactedFixedDateDomainExcluded
    assert (
        excluded.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.TEMPORAL_FAMILY_EXCLUDED
    )

    absent = FixedEntryIntoForceQualification(
        qualification_status=FixedEntryIntoForceQualificationStatus.ABSENT,
        reason_code="fi_entry_into_force_source_unavailable",
    )
    unavailable = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=fact.source_witness,
        qualification=absent,
        temporal_authority=None,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(unavailable.terminal) is ActualEnactedFixedDateFactUnavailable


def test_missing_fact_runs_each_join_and_preserves_stale_w2a_invalidity(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    stale_account = copy.copy(primary_input.checked_handoff.account)
    object.__setattr__(stale_account, "account_root", "sha256:" + "0" * 64)
    stale_checked = copy.copy(primary_input.checked_handoff)
    object.__setattr__(stale_checked, "account", stale_account)
    empty_facts = FinlandActualEnactedFixedDateFactPopulation.from_facts(())
    result = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            checked_handoff=stale_checked,
            date_facts=empty_facts,
        )
    )

    assert type(result) is PlanUnavailable
    positives = tuple(
        terminal
        for terminal in stale_account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    assert len(result.account.joins) == len(positives)
    assert all(
        type(joined.terminal) is ActualEnactedFixedDateFactInvalid
        for joined in result.account.joins
    )
    for joined in result.account.joins:
        terminal = joined.terminal
        assert type(terminal) is ActualEnactedFixedDateFactInvalid
        assert terminal.reason is FinlandActualEnactedFixedDateJoinReason.STALE_W2A_ROOT
    assert len(result.account.occurrence_terminals) == len(positives)
    assert all(
        type(row.terminal) is Invalid
        and row.terminal.reason
        is FinlandActualEnactedFixedDatePlanReason.JOIN_INVALID
        for row in result.account.occurrence_terminals
    )
    invalid_residuals = tuple(
        residual
        for residual in result.account.residuals
        if residual.reason is FinlandActualEnactedFixedDatePlanReason.JOIN_INVALID
    )
    assert len(invalid_residuals) == 1
    assert invalid_residuals[0].unit_ref == stale_account.account_root


def test_join_runtime_type_inputs_are_total_invalid_terminals(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = primary_input.date_facts.facts[0]
    wrong_occurrence = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=object(),  # ty: ignore[invalid-argument-type]
        source_witness=fact.source_witness,
        qualification=fact.qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(wrong_occurrence.terminal) is ActualEnactedFixedDateFactInvalid
    assert (
        wrong_occurrence.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
    )

    wrong_source_witness = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=object(),  # ty: ignore[invalid-argument-type]
        qualification=fact.qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert (
        type(wrong_source_witness.terminal)
        is ActualEnactedFixedDateFactInvalid
    )
    assert (
        wrong_source_witness.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
    )


def _resolved_check_attribute_paths(
    check_function: typing.Callable[
        ..., plan_owner.FinlandActualEnactedFixedDateJoinCheckResult
    ],
    parameter_roots: Mapping[str, str],
) -> frozenset[str]:
    """Resolve direct and simply aliased parameter reads in one check AST."""

    tree = ast.parse(textwrap.dedent(inspect.getsource(check_function)))
    aliases = dict(parameter_roots)

    def resolved_path(node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            return aliases.get(node.id)
        if isinstance(node, ast.Attribute):
            parent = resolved_path(node.value)
            return f"{parent}.{node.attr}" if parent is not None else None
        return None

    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
            ):
                path = resolved_path(node.value)
                target = node.targets[0].id
                if path is not None and aliases.get(target) != path:
                    aliases[target] = path
                    changed = True
            elif isinstance(node, ast.comprehension) and isinstance(
                node.target, ast.Name
            ):
                path = resolved_path(node.iter)
                target = node.target.id
                if path is not None:
                    element_path = f"{path}[]"
                    if aliases.get(target) != element_path:
                        aliases[target] = element_path
                        changed = True

    called_attributes = {
        id(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    paths: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or id(node) in called_attributes:
            continue
        path = resolved_path(node)
        if path is not None:
            paths.add(path)
    return frozenset(paths)


def test_runtime_type_shape_covers_every_nine_check_attribute_read(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    fact = primary_input.date_facts.facts[0]
    check_parameters = (
        (
            plan_owner._checked_account_check,
            {"checked": "checked", "occurrence": "occurrence"},
        ),
        (
            plan_owner._source_witness_check,
            {"occurrence": "occurrence", "projection": "source_witness"},
        ),
        (
            plan_owner._source_domain_check,
            {
                "occurrence": "occurrence",
                "projection": "source_witness",
                "profile": "profile",
            },
        ),
        (
            plan_owner._occurrence_profile_check,
            {"occurrence": "occurrence", "profile": "profile"},
        ),
        (
            plan_owner._source_subject_check,
            {
                "occurrence": "occurrence",
                "projection": "source_witness",
                "qualification": "qualification",
            },
        ),
        (
            plan_owner._fixed_authority_check,
            {"occurrence": "occurrence", "qualification": "qualification"},
        ),
        (
            plan_owner._temporal_aggregate_check,
            {
                "qualification": "qualification",
                "temporal": "temporal_authority",
                "aggregate_root_matches": "aggregate_root_matches",
            },
        ),
        (plan_owner._enacted_policy_check, {"policy": "policy"}),
        (
            plan_owner._w2a_noncomputation_check,
            {"occurrence": "occurrence"},
        ),
    )
    check_paths = frozenset().union(
        *(
            _resolved_check_attribute_paths(check_function, parameters)
            for check_function, parameters in check_parameters
        )
    )
    type_rows = plan_owner._relation_runtime_type_shape(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=fact.source_witness,
        qualification=fact.qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
        aggregate_root_matches=True,
    )
    type_paths = frozenset(row.path for row in type_rows)
    assert check_paths <= type_paths, sorted(check_paths - type_paths)


class _OtherLogicalKind(StrEnum):
    ACT_XML = "act_xml"


class _OtherSourceRole(StrEnum):
    AMENDMENT = "amendment"


class _OtherAvailability(StrEnum):
    AVAILABLE_IN_BUNDLE = "available_in_bundle"


@pytest.mark.parametrize(
    "malformed_path",
    (
        "qualification.authority.source_ref",
        "source_witness.source_statute",
        "qualification.authority.activation_rule.kind",
        "temporal_authority.effective_step",
        "source_witness.record.source_record.logical_kind",
        "source_witness.record.source_unit.source_role",
        "source_witness.record.manifestation.availability",
    ),
)
def test_runtime_type_shape_rejects_nested_enum_and_container_values_with_nine_rows(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    malformed_path: str,
) -> None:
    fact = primary_input.date_facts.facts[0]
    source_witness = copy.copy(fact.source_witness)
    qualification = copy.copy(fact.qualification)
    temporal = copy.copy(fact.temporal_authority)
    assert source_witness is not None and source_witness.record is not None
    assert qualification is not None and qualification.authority is not None
    assert temporal is not None

    record = copy.copy(source_witness.record)
    source_record = copy.copy(record.source_record)
    source_unit = copy.copy(record.source_unit)
    manifestation = copy.copy(record.manifestation)
    authority = copy.copy(qualification.authority)
    activation_rule = copy.copy(authority.activation_rule)
    if malformed_path == "qualification.authority.source_ref":
        object.__setattr__(authority, "source_ref", [])
        object.__setattr__(qualification, "authority", authority)
    elif malformed_path == "source_witness.source_statute":
        object.__setattr__(source_witness, "source_statute", [])
    elif malformed_path == "qualification.authority.activation_rule.kind":
        object.__setattr__(activation_rule, "kind", [])
        object.__setattr__(authority, "activation_rule", activation_rule)
        object.__setattr__(qualification, "authority", authority)
    elif malformed_path == "temporal_authority.effective_step":
        object.__setattr__(temporal, "effective_step", [])
    elif malformed_path == "source_witness.record.source_record.logical_kind":
        object.__setattr__(source_record, "logical_kind", _OtherLogicalKind.ACT_XML)
        object.__setattr__(record, "source_record", source_record)
        object.__setattr__(source_witness, "record", record)
    elif malformed_path == "source_witness.record.source_unit.source_role":
        object.__setattr__(source_unit, "source_role", _OtherSourceRole.AMENDMENT)
        object.__setattr__(record, "source_unit", source_unit)
        object.__setattr__(source_witness, "record", record)
    else:
        assert malformed_path == "source_witness.record.manifestation.availability"
        object.__setattr__(
            manifestation,
            "availability",
            _OtherAvailability.AVAILABLE_IN_BUNDLE,
        )
        object.__setattr__(record, "manifestation", manifestation)
        object.__setattr__(source_witness, "record", record)

    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=source_witness,
        qualification=qualification,
        temporal_authority=temporal,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(joined.terminal) is ActualEnactedFixedDateFactInvalid
    assert (
        joined.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
    )
    assert tuple(row.check for row in joined.check_results) == tuple(
        FinlandActualEnactedFixedDateJoinCheck
    )
    assert all(
        row.disposition is FinlandActualEnactedFixedDateJoinDisposition.INVALID
        and row.reason is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
        for row in joined.check_results
    )


def test_semantic_plan_module_contains_no_typing_cast() -> None:
    source = inspect.getsource(plan_owner)
    assert "cast(" not in source
    assert "typing.cast" not in source


@pytest.mark.parametrize(
    "malformed_path",
    (
        "occurrence.occurrence",
        "occurrence.occurrence.construction",
        "occurrence.occurrence.source",
        "occurrence.occurrence.source_claims",
        "source_witness.residuals",
        "qualification.qualification_status",
    ),
)
def test_adjacent_nested_runtime_types_are_total_nine_row_invalid_accounts(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    malformed_path: str,
) -> None:
    fact = primary_input.date_facts.facts[0]
    occurrence = copy.copy(fact.occurrence)
    compiled_occurrence = copy.copy(fact.occurrence.occurrence)
    source_witness = copy.copy(fact.source_witness)
    qualification = copy.copy(fact.qualification)
    assert source_witness is not None
    assert qualification is not None

    if malformed_path == "occurrence.occurrence":
        object.__setattr__(occurrence, "occurrence", object())
    elif malformed_path == "occurrence.occurrence.construction":
        object.__setattr__(compiled_occurrence, "construction", object())
        object.__setattr__(occurrence, "occurrence", compiled_occurrence)
    elif malformed_path == "occurrence.occurrence.source":
        object.__setattr__(compiled_occurrence, "source", object())
        object.__setattr__(occurrence, "occurrence", compiled_occurrence)
    elif malformed_path == "occurrence.occurrence.source_claims":
        object.__setattr__(compiled_occurrence, "source_claims", object())
        object.__setattr__(occurrence, "occurrence", compiled_occurrence)
    elif malformed_path == "source_witness.residuals":
        object.__setattr__(source_witness, "residuals", [])
    else:
        assert malformed_path == "qualification.qualification_status"
        object.__setattr__(qualification, "qualification_status", object())

    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=occurrence,
        source_witness=source_witness,
        qualification=qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(joined.terminal) is ActualEnactedFixedDateFactInvalid
    assert (
        joined.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
    )
    assert tuple(row.check for row in joined.check_results) == tuple(
        FinlandActualEnactedFixedDateJoinCheck
    )
    assert all(
        row.disposition is FinlandActualEnactedFixedDateJoinDisposition.INVALID
        and row.reason is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
        for row in joined.check_results
    )


@pytest.mark.parametrize(
    "malformed_path",
    (
        "qualification.authority",
        "qualification.authority.source_anchor",
        "qualification.authority.activation_rule",
        "qualification.cross_source_commencement_trigger",
        "temporal_authority.primary_activation_rule",
        "temporal_authority.fixed_entry_into_force_authority",
        "temporal_authority.fixed_entry_into_force_authority.source_anchor",
        "temporal_authority.cross_source_commencement_trigger",
    ),
)
def test_nested_authority_runtime_types_are_total_nine_row_invalid_accounts(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    malformed_path: str,
) -> None:
    fact = primary_input.date_facts.facts[0]
    qualification = copy.copy(fact.qualification)
    temporal = copy.copy(fact.temporal_authority)
    assert qualification is not None
    assert temporal is not None
    authority = copy.copy(qualification.authority)
    temporal_authority = copy.copy(temporal.fixed_entry_into_force_authority)
    assert authority is not None
    assert temporal_authority is not None

    if malformed_path == "qualification.authority":
        object.__setattr__(qualification, "authority", object())
    elif malformed_path == "qualification.authority.source_anchor":
        object.__setattr__(authority, "source_anchor", object())
        object.__setattr__(qualification, "authority", authority)
    elif malformed_path == "qualification.authority.activation_rule":
        object.__setattr__(authority, "activation_rule", object())
        object.__setattr__(qualification, "authority", authority)
    elif malformed_path == "qualification.cross_source_commencement_trigger":
        object.__setattr__(
            qualification,
            "cross_source_commencement_trigger",
            object(),
        )
    elif malformed_path == "temporal_authority.primary_activation_rule":
        object.__setattr__(temporal, "primary_activation_rule", object())
    elif malformed_path == "temporal_authority.fixed_entry_into_force_authority":
        object.__setattr__(
            temporal,
            "fixed_entry_into_force_authority",
            object(),
        )
    elif (
        malformed_path
        == "temporal_authority.fixed_entry_into_force_authority.source_anchor"
    ):
        object.__setattr__(temporal_authority, "source_anchor", object())
        object.__setattr__(
            temporal,
            "fixed_entry_into_force_authority",
            temporal_authority,
        )
    else:
        assert malformed_path == "temporal_authority.cross_source_commencement_trigger"
        object.__setattr__(
            temporal,
            "cross_source_commencement_trigger",
            object(),
        )

    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=fact.source_witness,
        qualification=qualification,
        temporal_authority=temporal,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(joined.terminal) is ActualEnactedFixedDateFactInvalid
    assert (
        joined.terminal.reason
        is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
    )
    assert len(joined.check_results) == 9
    assert tuple(row.check for row in joined.check_results) == tuple(
        FinlandActualEnactedFixedDateJoinCheck
    )
    assert all(
        row.disposition is FinlandActualEnactedFixedDateJoinDisposition.INVALID
        and row.reason is FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE
        for row in joined.check_results
    )


@pytest.mark.parametrize(
    "role",
    (SourceRole.PREPARATORY, SourceRole.CURRENT_CONSOLIDATION_ORACLE),
)
def test_non_authorizing_source_roles_remain_unavailable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    role: SourceRole,
) -> None:
    fact = primary_input.date_facts.facts[0]
    projection = fact.source_witness
    assert projection is not None and projection.record is not None
    record = projection.record
    blocked_record = SourceWitnessRecord(
        source_record=record.source_record,
        source_unit=dataclasses.replace(record.source_unit, source_role=role),
        manifestation=record.manifestation,
        lane_selection=record.lane_selection,
    )
    assert blocked_record.residuals
    joined = join_finland_actual_enacted_fixed_date_occurrence(
        checked=primary_input.checked_handoff,
        occurrence=fact.occurrence,
        source_witness=FiSourceWitnessProjection(
            source_statute=projection.source_statute,
            record=blocked_record,
        ),
        qualification=fact.qualification,
        temporal_authority=fact.temporal_authority,
        policy=primary_input.policy,
        profile=primary_input.profile,
    )
    assert type(joined.terminal) is ActualEnactedFixedDateFactUnavailable


def test_empty_and_event_only_outcomes_are_total() -> None:
    checked = _checked(_all_unavailable_population())
    empty = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(checked)
    )
    assert type(empty) is Produced
    assert empty.plan.members == empty.plan.standalone_event_members == ()
    assert empty.plan.waves == ()
    assert empty.account.coverage.crosswalk_rows == (
        empty.account.coverage.w2a_member_inputs
        + empty.account.coverage.w2a_residual_inputs
    )
    event = TemporalEvent(
        event_id="synthetic-event",
        kind="commence",
        scope=TemporalScope(target_statute="2098/11"),
        effective="2099-01-02",
    )
    event_only = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(
            checked,
            events=(
                TemporalStandaloneEvent(
                    execution_date="2099-01-02",
                    event_id="synthetic-event",
                    event=event,
                ),
            ),
        )
    )
    assert type(event_only) is Produced
    assert len(event_only.plan.standalone_event_members) == 1
    assert event_only.plan.waves[0].event_refs == (
        event_only.plan.standalone_event_members[0].event_ref,
    )


def test_all_excluded_invalid_unavailable_and_contradicted_outcomes_are_total(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    excluded = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="synthetic-proposal",
            ),
        )
    )
    assert type(excluded) is Produced
    assert excluded.plan.members == ()
    assert all(
        type(row.terminal) is ExcludedApplicability
        for row in excluded.account.occurrence_terminals
    )

    unavailable = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
        )
    )
    assert type(unavailable) is PlanUnavailable
    assert all(
        type(row.terminal) is Unavailable
        for row in unavailable.account.occurrence_terminals
    )

    first = primary_input.date_facts.facts[0]
    invalid = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                (first, first, *primary_input.date_facts.facts[1:])
            ),
        )
    )
    assert type(invalid) is PlanUnavailable
    duplicate_rows = tuple(
        row
        for row in invalid.account.occurrence_terminals
        if row.occurrence_id == first.occurrence.occurrence.occurrence_id
    )
    assert len(duplicate_rows) == 1
    duplicate_terminal = duplicate_rows[0].terminal
    assert type(duplicate_terminal) is Unavailable
    assert (
        duplicate_terminal.reason
        is FinlandActualEnactedFixedDatePlanReason.DUPLICATE_FACT
    )
    assert any(
        type(row.terminal) is IncludedExecutable
        for row in invalid.account.occurrence_terminals
    )
    assert any(
        residual.reason
        is FinlandActualEnactedFixedDatePlanReason.DUPLICATE_FACT
        for residual in invalid.account.residuals
    )

    stale_population = dataclasses.replace(
        primary_input.date_facts,
        claimed_population_root="sha256:" + "0" * 64,
    )
    contradicted = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(primary_input, date_facts=stale_population)
    )
    assert type(contradicted) is PlanContradicted
    assert all(
        type(row.terminal) is Contradicted
        for row in contradicted.account.occurrence_terminals
    )


def test_same_section_conflict_is_symmetric_and_never_executable(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    produced = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    assert type(produced) is Produced
    first = produced.plan.members[0]
    disjoint = produced.plan.members[1]
    equal_address = first.write_regions[0]
    disjoint_address = disjoint.write_regions[0]
    assert _addresses_overlap(equal_address, equal_address)
    assert not _addresses_overlap(equal_address, disjoint_address)
    assert not _addresses_overlap(disjoint_address, equal_address)
    assert _same_date_conflicts((first, disjoint)) == ()
    second = dataclasses.replace(
        disjoint,
        member_ref=leaf_hash("synthetic.same_section_member.v1", {"member": 2}),
        write_regions=first.write_regions,
    )
    conflicts = _same_date_conflicts((first, second))
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert type(conflict) is SameDateConflict
    assert conflict.connects(first.member_ref, second.member_ref)
    assert conflict.connects(second.member_ref, first.member_ref)
    executable = tuple(
        member
        for member in (first, second)
        if member.member_ref not in (conflict.first, conflict.second)
    )
    assert executable == ()


def test_containment_conflict_is_symmetric_in_identity_and_witness(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    produced = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    assert type(produced) is Produced
    parent_address = LegalAddress(path=(("section", "3"),))
    child_address = LegalAddress(
        path=(("section", "3"), ("subsection", "1"))
    )
    assert _addresses_overlap(parent_address, child_address)
    assert _addresses_overlap(child_address, parent_address)
    parent = dataclasses.replace(
        produced.plan.members[0],
        member_ref=leaf_hash(
            "synthetic.containment_member.v1", {"endpoint": "parent"}
        ),
        write_regions=(parent_address,),
    )
    child = dataclasses.replace(
        produced.plan.members[1],
        member_ref=leaf_hash(
            "synthetic.containment_member.v1", {"endpoint": "child"}
        ),
        write_regions=(child_address,),
    )
    forward = _same_date_conflicts((parent, child))
    reverse = _same_date_conflicts((child, parent))
    assert len(forward) == len(reverse) == 1
    forward_conflict = forward[0]
    reverse_conflict = reverse[0]
    assert forward_conflict.conflict_ref == reverse_conflict.conflict_ref
    assert (forward_conflict.first, forward_conflict.second) == (
        reverse_conflict.first,
        reverse_conflict.second,
    )
    assert forward_conflict.witness == reverse_conflict.witness
    assert set(forward_conflict.witness.overlapping_addresses) == {
        parent_address,
        child_address,
    }


def test_realizable_single_handoff_vectors_have_no_conflict_or_withheld(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    empty_checked = _checked(_all_unavailable_population())
    empty_input = _plan_input(empty_checked)
    event = TemporalEvent(
        event_id="single-handoff-event",
        kind="commence",
        scope=TemporalScope(target_statute="2098/11"),
        effective="2099-01-02",
    )
    all_excluded_input = dataclasses.replace(
        primary_input,
        policy=BranchContext(
            authority_layer="proposal",
            legal_status="commenced",
            branch_id="synthetic-proposal",
        ),
    )
    first_fact = primary_input.date_facts.facts[0]
    missing_fact_input = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
    )
    duplicate_fact_input = dataclasses.replace(
        primary_input,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
            (first_fact, first_fact, *primary_input.date_facts.facts[1:])
        ),
    )
    invalid_migrations = FinlandActualEnactedFixedDateMigrationPopulation(
        unit_refs=("unsupported-migration",),
        claimed_population_root=leaf_hash(
            "fi.actual_enacted_fixed_date_plan.migrations.v1",
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_migrations.v1",
                "count": 1,
                "unit_refs": ["unsupported-migration"],
            },
        ),
    )
    contradicted_population = dataclasses.replace(
        primary_input.date_facts,
        claimed_population_root="sha256:" + "0" * 64,
    )
    vector_inputs = {
        "primary": primary_input,
        "replication": replication_input,
        "all_excluded": all_excluded_input,
        "empty": empty_input,
        "event_only": dataclasses.replace(
            empty_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2099-01-02",
                            event_id=event.event_id,
                            event=event,
                        ),
                    )
                )
            ),
        ),
        "missing_fact": missing_fact_input,
        "duplicate_fact": duplicate_fact_input,
        "invalid": dataclasses.replace(
            empty_input,
            migrations=invalid_migrations,
        ),
        "contradicted": dataclasses.replace(
            primary_input,
            date_facts=contradicted_population,
        ),
    }
    outcomes = {
        name: produce_finland_actual_enacted_fixed_date_plan(
            plan_input=plan_input
        )
        for name, plan_input in vector_inputs.items()
    }
    assert type(outcomes["primary"]) is Produced
    assert type(outcomes["replication"]) is Produced
    assert type(outcomes["all_excluded"]) is Produced
    assert type(outcomes["empty"]) is Produced
    assert type(outcomes["event_only"]) is Produced
    assert type(outcomes["missing_fact"]) is PlanUnavailable
    assert type(outcomes["duplicate_fact"]) is PlanUnavailable
    assert type(outcomes["invalid"]) is PlanUnavailable
    assert type(outcomes["contradicted"]) is PlanContradicted
    for outcome in outcomes.values():
        assert type(outcome) is not Withheld
        assert outcome.account.conflicts == ()
        assert all(
            type(row.terminal) is not Conflicting
            for row in outcome.account.occurrence_terminals
        )


def test_account_input_carrier_reconstructs_required_plan_vectors(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
    replication_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    primary = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    replication = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=replication_input
    )
    all_excluded = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            policy=BranchContext(
                authority_layer="proposal",
                legal_status="commenced",
                branch_id="synthetic-proposal",
            ),
        )
    )
    assert type(primary) is Produced
    assert type(replication) is Produced
    assert type(all_excluded) is Produced
    for outcome in (primary, replication, all_excluded):
        _assert_account_input_reconstructs(outcome.account)


def test_standalone_event_terminal_algebra_is_total(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    included_event = TemporalEvent(
        event_id="event-terminal-vector",
        kind="commence",
        scope=TemporalScope(target_statute="2023/127"),
        effective="2026-01-26",
    )

    history = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2026-01-26",
                            event_id=included_event.event_id,
                            event=dataclasses.replace(
                                included_event,
                                scope=TemporalScope(target_statute="2099/999"),
                            ),
                        ),
                    )
                )
            ),
        )
    )
    assert type(history) is Produced
    assert type(history.account.event_terminals[0].terminal) is ExcludedEventHistoryDomain

    applicability_event = dataclasses.replace(
        included_event,
        source=OperationSource(
            statute_id="2026/87",
            authority_layer="proposal",
            branch_id="synthetic-proposal",
        ),
    )
    applicability = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2026-01-26",
                            event_id=applicability_event.event_id,
                            event=applicability_event,
                        ),
                    )
                )
            ),
        )
    )
    assert type(applicability) is Produced
    assert (
        type(applicability.account.event_terminals[0].terminal)
        is ExcludedEventApplicability
    )

    invalid_event = dataclasses.replace(
        included_event,
        group_id="synthetic-group",
        binding_mode=TemporalEventBindingMode.OPERATION_GROUP,
    )
    invalid = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2026-01-26",
                            event_id=invalid_event.event_id,
                            event=invalid_event,
                        ),
                    )
                )
            ),
        )
    )
    assert type(invalid) is PlanUnavailable
    assert type(invalid.account.event_terminals[0].terminal) is InvalidStandaloneEvent

    unavailable_event = dataclasses.replace(included_event, effective="")
    unavailable = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="",
                            event_id=unavailable_event.event_id,
                            event=unavailable_event,
                        ),
                    )
                )
            ),
        )
    )
    assert type(unavailable) is PlanUnavailable
    assert (
        type(unavailable.account.event_terminals[0].terminal)
        is UnavailableStandaloneEvent
    )

    contradicted = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            standalone_events=(
                FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(
                    (
                        TemporalStandaloneEvent(
                            execution_date="2026-01-27",
                            event_id=included_event.event_id,
                            event=included_event,
                        ),
                    )
                )
            ),
        )
    )
    assert type(contradicted) is PlanContradicted
    assert (
        type(contradicted.account.event_terminals[0].terminal)
        is ContradictedStandaloneEvent
    )


def test_input_reorder_preserves_all_roots(
    primary_input: FinlandActualEnactedFixedDatePlanInput,
) -> None:
    forward = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=primary_input
    )
    reverse = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=dataclasses.replace(
            primary_input,
            date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(
                tuple(reversed(primary_input.date_facts.facts))
            ),
        )
    )
    assert type(forward) is Produced
    assert type(reverse) is Produced
    assert forward.account == reverse.account
    assert forward.plan == reverse.plan


def test_root_perturbation_stays_in_its_owned_domains() -> None:
    checked = _checked(_all_unavailable_population())
    base = produce_finland_actual_enacted_fixed_date_plan(plan_input=_plan_input(checked))
    assert type(base) is Produced
    changed_profile = dataclasses.replace(
        FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        source_role="coherent_other_role",
    )
    changed = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(checked, profile=changed_profile)
    )
    assert type(changed) is Produced
    assert changed.account.input_subject_root != base.account.input_subject_root
    assert changed.account.account_root != base.account.account_root
    assert changed.account.occurrence_terminal_root == base.account.occurrence_terminal_root
    assert changed.account.event_terminal_root == base.account.event_terminal_root
    assert changed.account.membership_root == base.account.membership_root
    assert changed.account.plan_value_root == base.account.plan_value_root


def test_empty_arm_nonempty_and_root_disagreement_refuse() -> None:
    checked = _checked(_all_unavailable_population())
    nonempty = FinlandActualEnactedFixedDateMigrationPopulation(
        unit_refs=("synthetic-migration",),
        claimed_population_root=leaf_hash(
            "fi.actual_enacted_fixed_date_plan.migrations.v1",
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_migrations.v1",
                "count": 1,
                "unit_refs": ["synthetic-migration"],
            },
        ),
    )
    invalid = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(checked, migrations=nonempty)
    )
    assert type(invalid) is PlanUnavailable
    stale = dataclasses.replace(
        FinlandActualEnactedFixedDateCommittedContributionPopulation.empty(),
        claimed_population_root="sha256:" + "0" * 64,
    )
    contradicted = produce_finland_actual_enacted_fixed_date_plan(
        plan_input=_plan_input(checked, contributions=stale)
    )
    assert type(contradicted) is PlanContradicted


def test_consume_operation_builds_the_only_closed_input_and_refuses_reuse() -> None:
    checked = _checked(_all_unavailable_population())
    builder = object.__new__(ProcessResultBuilder)
    object.__setattr__(
        builder,
        "_checked_compiled_exact_section_replace_state",
        _CheckedCompiledExactSectionReplaceHandoffState.EMPTY,
    )
    builder.retain_checked_compiled_exact_section_replace(checked)
    plan_input = consume_finland_actual_enacted_fixed_date_plan_input(
        result_builder=builder,
        date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
        standalone_events=(
            FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(())
        ),
        profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
        policy=DEFAULT_ENACTED_CONTEXT,
        migrations=FinlandActualEnactedFixedDateMigrationPopulation.empty(),
        committed_contributions=(
            FinlandActualEnactedFixedDateCommittedContributionPopulation.empty()
        ),
    )
    assert plan_input.checked_handoff is checked
    with pytest.raises(FinlandCompiledExactSectionReplaceHandoffAlreadyConsumed):
        consume_finland_actual_enacted_fixed_date_plan_input(
            result_builder=builder,
            date_facts=plan_input.date_facts,
            standalone_events=plan_input.standalone_events,
            profile=plan_input.profile,
            policy=plan_input.policy,
            migrations=plan_input.migrations,
            committed_contributions=plan_input.committed_contributions,
        )


def test_producer_surface_cannot_accept_operations_or_mutable_state() -> None:
    signature = inspect.signature(produce_finland_actual_enacted_fixed_date_plan)
    assert tuple(signature.parameters) == ("plan_input",)
    hints = typing.get_type_hints(produce_finland_actual_enacted_fixed_date_plan)
    surface = " ".join(repr(value) for value in hints.values())
    for forbidden in (
        "ResolvedOp",
        "LegalOperation",
        "ReplayState",
        "IRNode",
        "_TimelineExecutionSelection",
    ):
        assert forbidden not in surface


def test_empty_plan_roots_are_stable_across_three_hash_seeds() -> None:
    script = """
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
from lawvm.finland.actual_enacted_fixed_date_plan import *
from lawvm.finland.compiled_exact_section_replace import adapt_finland_amendment_member_effect_population
from lawvm.finland.compiled_exact_section_replace_verification import verify_finland_compiled_exact_section_replace
from lawvm.finland.process_result_builder import FinlandCheckedCompiledExactSectionReplace
from tests.test_fi_compiled_exact_section_replace import _all_unavailable_population
p = _all_unavailable_population()
a = adapt_finland_amendment_member_effect_population(checked_population=p)
v = verify_finland_compiled_exact_section_replace(checked_population=p, product=a)
c = FinlandCheckedCompiledExactSectionReplace(account=a, agreement=v)
i = FinlandActualEnactedFixedDatePlanInput(
    checked_handoff=c,
    date_facts=FinlandActualEnactedFixedDateFactPopulation.from_facts(()),
    standalone_events=FinlandActualEnactedFixedDateStandaloneEventPopulation.from_events(()),
    profile=FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE,
    policy=DEFAULT_ENACTED_CONTEXT,
    migrations=FinlandActualEnactedFixedDateMigrationPopulation.empty(),
    committed_contributions=FinlandActualEnactedFixedDateCommittedContributionPopulation.empty(),
)
r = produce_finland_actual_enacted_fixed_date_plan(plan_input=i)
print(r.account.input_subject_root, r.account.plan_value_root, r.account.account_root)
"""
    outputs = []
    for seed in ("1", "17", "101"):
        environment = os.environ.copy()
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).parents[1],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout.strip())
    assert len(set(outputs)) == 1
