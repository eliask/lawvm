"""Minimal decide-and-discard closure for Finland fixed-date planning.

Phase A is the sole reader of the checked W2A handoff and rich source/date
facts.  It commits one result for each applicable proposition and discards the
rich graph.  Phase B accepts only the closed population below and has no
replay, history, mutation, or serving authority.
"""

import datetime as dt
import hashlib
from dataclasses import dataclass, field
from enum import Enum

from lawvm.core.branch_authority import (
    COMMENCED_STATUS,
    ENACTED_AUTHORITY,
    UNBOUND_AUTHORITY,
    BranchContext,
    DEFAULT_ENACTED_CONTEXT,
)
from lawvm.core.canonical_intent import NodeTarget
from lawvm.core.ir import LegalAddress
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.core.provenance import SourceAnchor
from lawvm.core.semantic_types import FacetKind
from lawvm.core.source_lane import SourceLaneSelectionEvidence
from lawvm.core.temporal import ActivationRule
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    ConservedUpstreamResidual,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledExactSectionReplaceConstruction,
    FinlandCompiledExactSectionReplaceOccurrence,
    FinlandCompiledExactSectionReplaceSource,
    FinlandCompiledMemberSourceRelation,
    FinlandCompiledOccurrenceCoverage,
    NonPositiveMember,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
)
from lawvm.finland.effective_date_authority import (
    CrossActCommencementChange,
    CrossActCommencementResidual,
    CrossSourceCommencementTrigger,
    ExcludedTargetStateCommencement,
    FixedEntryIntoForceAuthority,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
)
from lawvm.finland.metadata import CommencementTemporalQualifier
from lawvm.finland.process_acquisition import (
    FI_SOURCE_WITNESS_PROJECTION_RULE_ID,
    FiSourceWitnessProjection,
)
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
)
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceFormulaOccurrenceAccount,
    FinlandSourceFormulaOccurrenceProfile,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import (
    Availability,
    Locator,
    LogicalKind,
    SourceLocatorRef,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

(
    _PLAN_PROFILE_ID, _CLOSURE_PRODUCER_ID,
    _PLAN_PRODUCER_ID, _FI_SOURCE_LANE,
) = (
    "lawvm.fi.actual_enacted_fixed_date_plan.v1",
    "lawvm.finland.actual_enacted_fixed_date_closure.v3",
    "lawvm.finland.actual_enacted_fixed_date_plan_producer.v2",
    "finlex_farchive_cache",
)
(
    _FACT_POPULATION_DOMAIN, _FACT_COMMITMENT_DOMAIN, _SOURCE_FACT_DOMAIN,
    _DATE_FACT_DOMAIN, _FIXED_AUTHORITY_DOMAIN, _CROSS_ACT_DOMAIN,
    _CROSS_SOURCE_DOMAIN, _CROSS_ACT_RESIDUAL_DOMAIN,
    _W2A_BINDING_EVIDENCE_DOMAIN, _SOURCE_AVAILABILITY_EVIDENCE_DOMAIN,
    _SOURCE_DOMAIN_EVIDENCE_DOMAIN, _OCCURRENCE_PROFILE_EVIDENCE_DOMAIN,
    _PLAN_PROFILE_EVIDENCE_DOMAIN, _POLICY_EVIDENCE_DOMAIN,
    _QUALIFICATION_EVIDENCE_DOMAIN, _FIXED_AUTHORITY_EVIDENCE_DOMAIN,
    _SUBJECT_EVIDENCE_DOMAIN, _SOURCE_ROOT_EVIDENCE_DOMAIN,
    _LAW_DATE_EVIDENCE_DOMAIN, _FACT_JOIN_EVIDENCE_DOMAIN,
    _FACT_CLAIM_EVIDENCE_DOMAIN,
) = (
    "fi.actual_enacted_fixed_date_plan.boundary_facts.v3",
    "fi.actual_enacted_fixed_date_plan.boundary_fact.v2",
    "fi.actual_enacted_fixed_date.phase_a.source_fact.v1",
    "fi.actual_enacted_fixed_date.phase_a.date_fact.v1",
    "fi.actual_enacted_fixed_date.phase_a.fixed_authority.v1",
    "fi.actual_enacted_fixed_date.phase_a.cross_act_change.v1",
    "fi.actual_enacted_fixed_date.phase_a.cross_source_trigger.v1",
    "fi.actual_enacted_fixed_date.phase_a.cross_act_residual.v1",
    "fi.actual_enacted_fixed_date.phase_a.w2a_checked_binding.v1",
    "fi.actual_enacted_fixed_date.phase_a.source_availability.v1",
    "fi.actual_enacted_fixed_date.phase_a.source_domain_admission.v1",
    "fi.actual_enacted_fixed_date.phase_a.occurrence_profile_admission.v1",
    "fi.actual_enacted_fixed_date.phase_a.selected_plan_profile.v1",
    "fi.actual_enacted_fixed_date.phase_a.selected_policy.v1",
    "fi.actual_enacted_fixed_date.phase_a.qualification_disposition.v1",
    "fi.actual_enacted_fixed_date.phase_a.fixed_authority_coherence.v1",
    "fi.actual_enacted_fixed_date.phase_a.subject_agreement.v1",
    "fi.actual_enacted_fixed_date.phase_a.source_use_root_agreement.v1",
    "fi.actual_enacted_fixed_date.phase_a.law_wide_date_agreement.v1",
    "fi.actual_enacted_fixed_date.phase_a.fact_multiplicity_join.v1",
    "fi.actual_enacted_fixed_date.phase_a.claimed_fact_population_root.v1",
)
(
    _RELATION_DOMAIN, _CLOSED_INPUT_DOMAIN, _INPUT_CROSSWALK_DOMAIN,
    _MEMBER_REF_DOMAIN, _MEMBERSHIP_DOMAIN, _SERIALIZATION_DOMAIN,
    _WAVE_DOMAIN, _PLAN_VALUE_DOMAIN,
    _PLAN_ACCOUNT_DOMAIN, _EMPTY_EVENT_DOMAIN,
    _EMPTY_MIGRATION_DOMAIN, _EMPTY_CONTRIBUTION_DOMAIN,
) = (
    "fi.actual_enacted_fixed_date_plan.occurrence_relation.v4",
    "fi.actual_enacted_fixed_date_plan.closed_input.v3",
    "fi.actual_enacted_fixed_date_plan.input_crosswalk.v2",
    "fi.actual_enacted_fixed_date_plan.member_ref.v3",
    "fi.actual_enacted_fixed_date_plan.membership.v2",
    "fi.actual_enacted_fixed_date_plan.serialization.v1",
    "fi.actual_enacted_fixed_date_plan.waves.v2",
    "fi.actual_enacted_fixed_date_plan.value.v2",
    "fi.actual_enacted_fixed_date_plan.account.v3",
    "fi.actual_enacted_fixed_date_plan.events.v2",
    "fi.actual_enacted_fixed_date_plan.migrations.v2",
    "fi.actual_enacted_fixed_date_plan.contributions.v2",
)
(
    _W2A_BINDING_EVIDENCE_SCHEMA, _SOURCE_AVAILABILITY_EVIDENCE_SCHEMA,
    _SOURCE_DOMAIN_EVIDENCE_SCHEMA, _OCCURRENCE_PROFILE_EVIDENCE_SCHEMA,
    _PLAN_PROFILE_EVIDENCE_SCHEMA, _POLICY_EVIDENCE_SCHEMA,
    _QUALIFICATION_EVIDENCE_SCHEMA, _FIXED_AUTHORITY_EVIDENCE_SCHEMA,
    _SUBJECT_EVIDENCE_SCHEMA, _SOURCE_ROOT_EVIDENCE_SCHEMA,
    _LAW_DATE_EVIDENCE_SCHEMA, _FACT_JOIN_EVIDENCE_SCHEMA,
    _FACT_CLAIM_EVIDENCE_SCHEMA,
) = (
    "lawvm.fi.actual_enacted_fixed_date.phase_a.w2a_checked_binding.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.source_availability.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.source_domain_admission.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.occurrence_profile_admission.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.selected_plan_profile.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.selected_policy.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.qualification_disposition.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.fixed_authority_coherence.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.subject_agreement.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.source_use_root_agreement.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.law_wide_date_agreement.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.fact_multiplicity_join.v1",
    "lawvm.fi.actual_enacted_fixed_date.phase_a.claimed_fact_population_root.v1",
)


def _is_root(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 71
        and value.startswith("sha256:")
        and all(character in "0123456789abcdef" for character in value[7:])
    )


def _text_digest(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _phase_a_exact[T](
    value: object,
    exact_type: type[T],
    field_path: str,
    failures: list[str],
) -> T | None:
    """Local exact-species guard used by one proposition at a time."""
    if type(value) is not exact_type:
        failures.append(field_path)
        return None
    assert isinstance(value, exact_type)
    return value


def _phase_a_optional_exact[T](
    value: T | None,
    exact_type: type[T],
    field_path: str,
    failures: list[str],
) -> T | None:
    return None if value is None else _phase_a_exact(value, exact_type, field_path, failures)


def _phase_a_commit(domain: str, schema: str, values: dict[str, JsonValue]) -> str:
    return leaf_hash(domain, {"schema": schema, **values})


def _phase_a_observation(
    *,
    proposition: FinlandActualEnactedFixedDateClosureProposition,
    reason: FinlandActualEnactedFixedDateClosureReason,
    domain: str,
    schema: str,
    values: dict[str, JsonValue],
    failures: list[str],
) -> FinlandActualEnactedFixedDateClosureObservation:
    unique_failures = sorted(set(failures))
    if unique_failures:
        reason = FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
    return FinlandActualEnactedFixedDateClosureObservation(
        proposition=proposition,
        reason_code=reason,
        evidence_commitment_root=_phase_a_commit(
            domain,
            schema,
            {**values, "failed_field_paths": unique_failures},
        ),
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanProfile:
    """Selected first-profile identity; fixed semantics remain code-owned."""

    profile_id: str = _PLAN_PROFILE_ID


FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE = FinlandActualEnactedFixedDatePlanProfile()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateFactInput:
    """One rich source/date fact keyed to a checked W2A occurrence."""

    occurrence_id: str
    replace_action_root: str
    source_witness: FiSourceWitnessProjection | None
    qualification: FixedEntryIntoForceQualification | None

    @classmethod
    def from_occurrence(
        cls,
        *,
        occurrence: CompiledExactSectionReplace,
        source_witness: FiSourceWitnessProjection | None,
        qualification: FixedEntryIntoForceQualification | None,
    ) -> FinlandActualEnactedFixedDateFactInput:
        return cls(
            occurrence_id=occurrence.occurrence.occurrence_id,
            replace_action_root=occurrence.occurrence.construction.replace_action_root,
            source_witness=source_witness,
            qualification=qualification,
        )


# _FIXED_DATE_PHASE_A_SENTINEL
def _anchor_evidence(
    anchor_value: SourceAnchor,
    *,
    field_path: str,
    clause_text: str | None,
    failures: list[str],
) -> dict[str, JsonValue]:
    anchor = _phase_a_exact(anchor_value, SourceAnchor, field_path, failures)
    if anchor is None:
        return {"source_artifact_id": None, "byte_offset": None, "byte_len": None, "quote_hash": None}
    source_id, offset, length, quote_hash = (
        _phase_a_exact(anchor.source_artifact_id, str, f"{field_path}.source_artifact_id", failures),
        _phase_a_exact(anchor.byte_offset, int, f"{field_path}.byte_offset", failures),
        _phase_a_exact(anchor.byte_len, int, f"{field_path}.byte_len", failures),
        _phase_a_exact(anchor.quote_hash, str, f"{field_path}.quote_hash", failures),
    )
    if clause_text is not None and (
        length != len(clause_text.encode("utf-8")) or quote_hash != _text_digest(clause_text)
    ):
        failures.append(f"{field_path}.clause_anchor_coherence")
    return {
        "source_artifact_id": source_id,
        "byte_offset": offset,
        "byte_len": length,
        "quote_hash": quote_hash,
    }


def _activation_evidence(
    activation_value: ActivationRule,
    *,
    field_path: str,
    failures: list[str],
) -> dict[str, JsonValue]:
    activation = _phase_a_exact(activation_value, ActivationRule, field_path, failures)
    if activation is None:
        return {"kind": None, "effective_date": None, "raw_text_digest": None}
    kind, effective_date, raw_text = (
        _phase_a_exact(activation.kind, str, f"{field_path}.kind", failures),
        _phase_a_exact(activation.effective_date, str, f"{field_path}.effective_date", failures),
        _phase_a_exact(activation.raw_text, str, f"{field_path}.raw_text", failures),
    )
    return {
        "kind": kind,
        "effective_date": effective_date,
        "raw_text_digest": _text_digest(raw_text) if raw_text is not None else None,
    }


def _fixed_authority_root(
    authority_value: FixedEntryIntoForceAuthority,
    *,
    field_path: str,
    failures: list[str],
) -> str:
    authority = _phase_a_exact(
        authority_value,
        FixedEntryIntoForceAuthority,
        field_path,
        failures,
    )
    if authority is None:
        return _phase_a_commit(
            _FIXED_AUTHORITY_DOMAIN,
            "lawvm.fi.actual_enacted_fixed_date.fixed_authority.v1",
            {"authority": None, "failed_field_paths": sorted(set(failures))},
        )
    source_ref, source_locator, clause, surface_rule, scope, temporal_shape, effective_date, rule_id = (
        _phase_a_exact(authority.source_ref, str, f"{field_path}.source_ref", failures),
        _phase_a_exact(authority.source_locator, str, f"{field_path}.source_locator", failures),
        _phase_a_exact(authority.clause_text, str, f"{field_path}.clause_text", failures),
        _phase_a_exact(authority.surface_rule_id, str, f"{field_path}.surface_rule_id", failures),
        _phase_a_exact(authority.scope, MetaClauseScope, f"{field_path}.scope", failures),
        _phase_a_exact(authority.temporal_shape, MetaClauseTemporalShape, f"{field_path}.temporal_shape", failures),
        _phase_a_exact(authority.effective_date, dt.date, f"{field_path}.effective_date", failures),
        _phase_a_exact(authority.rule_id, str, f"{field_path}.rule_id", failures),
    )
    activation = _activation_evidence(
        authority.activation_rule,
        field_path=f"{field_path}.activation_rule",
        failures=failures,
    )
    anchor = _anchor_evidence(
        authority.source_anchor,
        field_path=f"{field_path}.source_anchor",
        clause_text=clause,
        failures=failures,
    )
    exclusion_values = _phase_a_exact(
        authority.excluded_target_state_commencements,
        tuple,
        f"{field_path}.excluded_target_state_commencements",
        failures,
    )
    exclusions: list[dict[str, JsonValue]] = []
    if exclusion_values is not None:
        for index, exclusion_value in enumerate(exclusion_values):
            prefix = f"{field_path}.excluded_target_state_commencements[{index}]"
            exclusion = _phase_a_exact(
                exclusion_value,
                ExcludedTargetStateCommencement,
                prefix,
                failures,
            )
            if exclusion is None:
                continue
            exclusion_clause, exclusion_scope = (
                _phase_a_exact(exclusion.clause_text, str, f"{prefix}.clause_text", failures),
                _phase_a_exact(exclusion.scope, MetaClauseScope, f"{prefix}.scope", failures),
            )
            exclusions.append(
                {
                    "source_locator": _phase_a_exact(
                        exclusion.source_locator,
                        str,
                        f"{prefix}.source_locator",
                        failures,
                    ),
                    "surface_rule_id": _phase_a_exact(
                        exclusion.surface_rule_id,
                        str,
                        f"{prefix}.surface_rule_id",
                        failures,
                    ),
                    "scope": exclusion_scope.value if exclusion_scope is not None else None,
                    "source_anchor": _anchor_evidence(
                        exclusion.source_anchor,
                        field_path=f"{prefix}.source_anchor",
                        clause_text=exclusion_clause,
                        failures=failures,
                    ),
                    "rule_id": _phase_a_exact(
                        exclusion.rule_id,
                        str,
                        f"{prefix}.rule_id",
                        failures,
                    ),
                }
            )
    if clause is not None and (
        activation["kind"] != "fixed_date"
        or activation["effective_date"]
        != (effective_date.isoformat() if effective_date is not None else None)
        or activation["raw_text_digest"] != _text_digest(clause)
    ):
        failures.append(f"{field_path}.activation_rule.coherence")
    return _phase_a_commit(
        _FIXED_AUTHORITY_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date.fixed_authority.v1",
        {
            "source_ref": source_ref,
            "source_locator": source_locator,
            "surface_rule_id": surface_rule,
            "scope": scope.value if scope is not None else None,
            "temporal_shape": temporal_shape.value if temporal_shape is not None else None,
            "effective_date": effective_date.isoformat() if effective_date is not None else None,
            "rule_id": rule_id,
            "activation": activation,
            "source_anchor": anchor,
            "exclusions": exclusions,
            "failed_field_paths": sorted(set(failures)),
        },
    )


def _cross_source_root(
    trigger_value: CrossSourceCommencementTrigger,
    *,
    field_path: str,
    failures: list[str],
) -> str:
    trigger = _phase_a_exact(
        trigger_value,
        CrossSourceCommencementTrigger,
        field_path,
        failures,
    )
    if trigger is None:
        values: dict[str, JsonValue] = {"trigger": None}
    else:
        clause = _phase_a_exact(trigger.clause_text, str, f"{field_path}.clause_text", failures)
        date = _phase_a_exact(trigger.effective_date, dt.date, f"{field_path}.effective_date", failures)
        values = {
            "target_statute_id": _phase_a_exact(trigger.target_statute_id, str, f"{field_path}.target_statute_id", failures),
            "target_instrument_id": _phase_a_exact(trigger.target_instrument_id, str, f"{field_path}.target_instrument_id", failures),
            "trigger_source_ref": _phase_a_exact(trigger.trigger_source_ref, str, f"{field_path}.trigger_source_ref", failures),
            "trigger_source_provision_ref": _phase_a_exact(trigger.trigger_source_provision_ref, str, f"{field_path}.trigger_source_provision_ref", failures),
            "effective_date": date.isoformat() if date is not None else None,
            "rule_id": _phase_a_exact(trigger.rule_id, str, f"{field_path}.rule_id", failures),
            "source_anchor": _anchor_evidence(trigger.source_anchor, field_path=f"{field_path}.source_anchor", clause_text=clause, failures=failures),
        }
    return _phase_a_commit(
        _CROSS_SOURCE_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date.cross_source_trigger.v1",
        {**values, "failed_field_paths": sorted(set(failures))},
    )


def _cross_act_root(
    change_value: CrossActCommencementChange,
    *,
    field_path: str,
    failures: list[str],
) -> str:
    change = _phase_a_exact(change_value, CrossActCommencementChange, field_path, failures)
    if change is None:
        values: dict[str, JsonValue] = {"change": None}
    else:
        default_date, exception_date, qualifier, target, schedule_clause, operative_verb_text, affected_href = (
            _phase_a_exact(change.default_effective_date, dt.date, f"{field_path}.default_effective_date", failures),
            _phase_a_exact(change.exception_effective_date, dt.date, f"{field_path}.exception_effective_date", failures),
            _phase_a_exact(change.exception_temporal_qualifier, CommencementTemporalQualifier, f"{field_path}.exception_temporal_qualifier", failures),
            _phase_a_exact(change.target_address, LegalAddress, f"{field_path}.target_address", failures),
            _phase_a_exact(change.schedule_clause_text, str, f"{field_path}.schedule_clause_text", failures),
            _phase_a_exact(change.operative_verb_text, str, f"{field_path}.operative_verb_text", failures),
            _phase_a_exact(change.affected_document_href, str, f"{field_path}.affected_document_href", failures),
        )
        target_root, target_path, target_ordinals, target_special = (
            _phase_a_optional_exact(target.root, str, f"{field_path}.target_address.root", failures),
            _phase_a_exact(target.path, tuple, f"{field_path}.target_address.path", failures),
            _phase_a_exact(target.ordinals, tuple, f"{field_path}.target_address.ordinals", failures),
            _phase_a_optional_exact(target.special, FacetKind, f"{field_path}.target_address.special", failures),
        ) if target is not None else (None, None, None, None)
        path_projection = []
        if target_path is not None:
            for index, segment_value in enumerate(target_path):
                segment = _phase_a_exact(segment_value, tuple, f"{field_path}.target_address.path[{index}]", failures)
                if segment is None or len(segment) != 2:
                    failures.append(f"{field_path}.target_address.path[{index}].shape")
                    continue
                kind, label = (
                    _phase_a_exact(segment[0], str, f"{field_path}.target_address.path[{index}][0]", failures),
                    _phase_a_exact(segment[1], str, f"{field_path}.target_address.path[{index}][1]", failures),
                )
                path_projection.append([kind, label])
        ordinal_projection = []
        if target_ordinals is not None:
            for index, pair_value in enumerate(target_ordinals):
                pair = _phase_a_exact(pair_value, tuple, f"{field_path}.target_address.ordinals[{index}]", failures)
                if pair is None or len(pair) != 2:
                    failures.append(f"{field_path}.target_address.ordinals[{index}].shape")
                    continue
                ordinal_projection.append([
                    _phase_a_exact(pair[0], int, f"{field_path}.target_address.ordinals[{index}][0]", failures),
                    _phase_a_exact(pair[1], int, f"{field_path}.target_address.ordinals[{index}][1]", failures),
                ])
        values = {
            "source_ref": _phase_a_exact(change.source_ref, str, f"{field_path}.source_ref", failures),
            "target_statute": _phase_a_exact(change.target_statute, str, f"{field_path}.target_statute", failures),
            "default_effective_date": default_date.isoformat() if default_date is not None else None,
            "target_address": (
                {
                    "root": target_root,
                    "path": path_projection,
                    "ordinals": ordinal_projection,
                    "special": target_special.value if target_special is not None else None,
                }
                if target is not None
                else None
            ),
            "exception_effective_date": exception_date.isoformat() if exception_date is not None else None,
            "exception_temporal_qualifier": qualifier.value if qualifier is not None else None,
            "rule_id": _phase_a_exact(change.rule_id, str, f"{field_path}.rule_id", failures),
            "schedule_anchor": _anchor_evidence(change.source_anchor, field_path=f"{field_path}.source_anchor", clause_text=schedule_clause, failures=failures),
            "operative_anchor": _anchor_evidence(change.operative_source_anchor, field_path=f"{field_path}.operative_source_anchor", clause_text=operative_verb_text, failures=failures),
            "affected_document_anchor": _anchor_evidence(change.affected_document_source_anchor, field_path=f"{field_path}.affected_document_source_anchor", clause_text=affected_href, failures=failures),
            "affected_document_href_digest": _text_digest(affected_href) if affected_href is not None else None,
        }
    return _phase_a_commit(
        _CROSS_ACT_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date.cross_act_change.v1",
        {**values, "failed_field_paths": sorted(set(failures))},
    )


def _cross_act_residual_root(
    residual_value: CrossActCommencementResidual,
    *,
    field_path: str,
    failures: list[str],
) -> str:
    residual = _phase_a_exact(residual_value, CrossActCommencementResidual, field_path, failures)
    if residual is None:
        values: dict[str, JsonValue] = {"residual": None}
    else:
        snippet = _phase_a_exact(residual.clause_snippet, str, f"{field_path}.clause_snippet", failures)
        values = {
            "source_ref": _phase_a_exact(residual.source_ref, str, f"{field_path}.source_ref", failures),
            "reason_code": _phase_a_exact(residual.reason_code, str, f"{field_path}.reason_code", failures),
            "source_locator": _phase_a_exact(residual.source_locator, str, f"{field_path}.source_locator", failures),
            "clause_snippet_digest": _text_digest(snippet) if snippet is not None else None,
        }
    return _phase_a_commit(
        _CROSS_ACT_RESIDUAL_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date.cross_act_residual.v1",
        {**values, "failed_field_paths": sorted(set(failures))},
    )


def _source_subject_candidates(
    source_value: FiSourceWitnessProjection | None,
) -> tuple[dict[str, JsonValue], tuple[str, ...]]:
    failures: list[str] = []
    source = _phase_a_exact(source_value, FiSourceWitnessProjection, "date_fact.source_witness", failures) if source_value is not None else None
    record = _phase_a_optional_exact(source.record, SourceWitnessRecord, "date_fact.source_witness.record", failures) if source is not None else None
    source_record, unit = (
        _phase_a_exact(record.source_record, SourceRecord, "date_fact.source_witness.record.source_record", failures),
        _phase_a_exact(record.source_unit, SourceUnit, "date_fact.source_witness.record.source_unit", failures),
    ) if record is not None else (None, None)
    locator = _phase_a_exact(unit.source_locator, SourceLocatorRef, "date_fact.source_witness.record.source_unit.source_locator", failures) if unit is not None else None
    values: dict[str, JsonValue] = {
        "source_projection_statute": _phase_a_exact(source.source_statute, str, "date_fact.source_witness.source_statute", failures) if source is not None else None,
        "source_record_logical_key": _phase_a_exact(source_record.logical_key, str, "date_fact.source_witness.record.source_record.logical_key", failures) if source_record is not None else None,
        "source_unit_work_id": _phase_a_exact(unit.work_id, str, "date_fact.source_witness.record.source_unit.work_id", failures) if unit is not None else None,
        "source_locator_source_id": _phase_a_exact(locator.source_id, str, "date_fact.source_witness.record.source_unit.source_locator.source_id", failures) if locator is not None else None,
    }
    return values, tuple(sorted(set(failures)))


def _promotion_residual_ids(
    value: tuple[PromotionResidual, ...],
    *,
    field_path: str,
    failures: list[str],
) -> list[str]:
    residual_values = _phase_a_exact(value, tuple, field_path, failures)
    identifiers: list[str] = []
    if residual_values is not None:
        for index, residual_value in enumerate(residual_values):
            residual = _phase_a_exact(residual_value, PromotionResidual, f"{field_path}[{index}]", failures)
            identifier = _phase_a_exact(residual.residual_id, str, f"{field_path}[{index}].residual_id", failures) if residual is not None else None
            if identifier is not None:
                identifiers.append(identifier)
    return sorted(identifiers)


def _authority_subject_date(
    qualification_value: FixedEntryIntoForceQualification | None,
) -> tuple[dict[str, JsonValue], tuple[str, ...]]:
    failures: list[str] = []
    qualification = _phase_a_exact(qualification_value, FixedEntryIntoForceQualification, "date_fact.qualification", failures) if qualification_value is not None else None
    subject: str | None = None
    effective_date: dt.date | None = None
    if qualification is not None:
        change, trigger, residual, authority = (
            _phase_a_optional_exact(qualification.cross_act_commencement_change, CrossActCommencementChange, "date_fact.qualification.cross_act_commencement_change", failures),
            _phase_a_optional_exact(qualification.cross_source_commencement_trigger, CrossSourceCommencementTrigger, "date_fact.qualification.cross_source_commencement_trigger", failures),
            _phase_a_optional_exact(qualification.cross_act_commencement_residual, CrossActCommencementResidual, "date_fact.qualification.cross_act_commencement_residual", failures),
            _phase_a_optional_exact(qualification.authority, FixedEntryIntoForceAuthority, "date_fact.qualification.authority", failures),
        )
        if change is not None:
            subject, effective_date = (
                _phase_a_exact(change.source_ref, str, "date_fact.qualification.cross_act_commencement_change.source_ref", failures),
                _phase_a_exact(change.exception_effective_date, dt.date, "date_fact.qualification.cross_act_commencement_change.exception_effective_date", failures),
            )
        elif trigger is not None:
            subject, effective_date = (
                _phase_a_exact(trigger.target_statute_id, str, "date_fact.qualification.cross_source_commencement_trigger.target_statute_id", failures),
                _phase_a_exact(trigger.effective_date, dt.date, "date_fact.qualification.cross_source_commencement_trigger.effective_date", failures),
            )
        elif residual is not None:
            subject = _phase_a_exact(residual.source_ref, str, "date_fact.qualification.cross_act_commencement_residual.source_ref", failures)
        elif authority is not None:
            subject, effective_date = (
                _phase_a_exact(authority.source_ref, str, "date_fact.qualification.authority.source_ref", failures),
                _phase_a_exact(authority.effective_date, dt.date, "date_fact.qualification.authority.effective_date", failures),
            )
    return {
        "authority_subject": subject,
        "authority_date": effective_date.isoformat() if effective_date is not None else None,
    }, tuple(sorted(set(failures)))


def _minimal_fact_projection(fact_value: FinlandActualEnactedFixedDateFactInput, *, field_path: str) -> dict[str, JsonValue]:
    return _phase_a_fact_decision(fact_value, field_path=field_path).projection


def _declared_fact_population_root(facts: tuple[FinlandActualEnactedFixedDateFactInput, ...]) -> str:
    projections = [
        _minimal_fact_projection(fact, field_path=f"date_facts.facts[{index}]")
        for index, fact in enumerate(facts)
    ]
    return leaf_hash(
        _FACT_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_boundary_facts.v3",
            "facts": sorted(projections, key=canonical_json_bytes),
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateFactPopulation:
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...]
    claimed_population_root: str

    @classmethod
    def from_facts(
        cls,
        facts: tuple[FinlandActualEnactedFixedDateFactInput, ...],
    ) -> FinlandActualEnactedFixedDateFactPopulation:
        return cls(facts=facts, claimed_population_root=_declared_fact_population_root(facts))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanInput:
    """Rich boundary input consumed only by phase A."""

    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    date_facts: FinlandActualEnactedFixedDateFactPopulation
    law_wide_effective_date: dt.date | None = None
    profile: FinlandActualEnactedFixedDatePlanProfile = FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
    policy: BranchContext = DEFAULT_ENACTED_CONTEXT


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _FinlandActualEnactedFixedDatePhaseAPositive:
    occurrence_id: str
    replace_action_root: str
    affecting_work_id: str | None
    affected_work_id: str | None
    write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion | None
    source_member_order: int | None
    source_use_evidence_root: str | None
    occurrence_profile_observation: FinlandActualEnactedFixedDateClosureObservation


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _FinlandActualEnactedFixedDatePhaseAFactDecision:
    occurrence_id: str | None
    replace_action_root: str | None
    projection: dict[str, JsonValue]
    source_use_evidence_root: str | None
    observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...]
    subject_candidates: tuple[tuple[str, str | None], ...]
    subject_failures: tuple[str, ...]
    authority_effective_date: str | None


class FinlandActualEnactedFixedDateClosureProposition(Enum):
    W2A_CHECKED_BINDING = "w2a_checked_binding"
    SOURCE_AVAILABILITY = "source_availability"
    SOURCE_DOMAIN_ADMISSION = "source_domain_admission"
    OCCURRENCE_PROFILE_ADMISSION = "occurrence_profile_admission"
    SELECTED_PLAN_PROFILE = "selected_plan_profile"
    SELECTED_POLICY = "selected_policy"
    QUALIFICATION_DISPOSITION = "qualification_disposition"
    FIXED_AUTHORITY_COHERENCE = "fixed_authority_coherence"
    SUBJECT_AGREEMENT = "subject_agreement"
    SOURCE_USE_ROOT_AGREEMENT = "source_use_root_agreement"
    LAW_WIDE_DATE_AGREEMENT = "law_wide_date_agreement"
    FACT_MULTIPLICITY_JOIN = "fact_multiplicity_join"
    CLAIMED_FACT_POPULATION_ROOT = "claimed_fact_population_root"


class FinlandActualEnactedFixedDateClosureReason(Enum):
    W2A_BINDING_CURRENT = "w2a_binding_current"
    SOURCE_AVAILABLE = "source_available"
    SOURCE_DOMAIN_ADMITTED = "source_domain_admitted"
    OCCURRENCE_PROFILE_ADMITTED = "occurrence_profile_admitted"
    PLAN_PROFILE_ADMITTED = "plan_profile_admitted"
    POLICY_ADMITTED = "policy_admitted"
    QUALIFICATION_FIXED_DATE = "qualification_fixed_date"
    FIXED_AUTHORITY_COHERENT = "fixed_authority_coherent"
    SUBJECTS_AGREE = "subjects_agree"
    SOURCE_EVIDENCE_AGREES = "source_evidence_agrees"
    LAW_WIDE_FIXED_DATE_AGREES = "law_wide_fixed_date_agrees"
    FACT_EXACT = "fact_exact"
    FACT_POPULATION_CURRENT = "fact_population_current"
    WRONG_BOUNDARY_SPECIES = "wrong_boundary_species"
    STALE_W2A_BINDING = "stale_w2a_binding"
    STALE_FACT_POPULATION_ROOT = "stale_fact_population_root"
    DUPLICATE_FACT = "duplicate_fact"
    EXTRA_FACT = "extra_fact"
    MISSING_FACT = "missing_fact"
    SOURCE_PROJECTION_ABSENT = "source_projection_absent"
    SOURCE_RECORD_ABSENT = "source_record_absent"
    SOURCE_WITNESS_BLOCKED = "source_witness_blocked"
    FIXED_AUTHORITY_ABSENT = "fixed_authority_absent"
    POLICY_UNAVAILABLE = "policy_unavailable"
    SOURCE_EVIDENCE_DISAGREEMENT = "source_evidence_disagreement"
    SOURCE_SUBJECT_DISAGREEMENT = "source_subject_disagreement"
    QUALIFICATION_UNRESOLVED = "qualification_unresolved"
    LAW_WIDE_FIXED_DATE_DISAGREEMENT = "law_wide_fixed_date_disagreement"
    SOURCE_DOMAIN_EXCLUDED = "source_domain_excluded"
    OCCURRENCE_PROFILE_EXCLUDED = "occurrence_profile_excluded"
    TEMPORAL_FAMILY_EXCLUDED = "temporal_family_excluded"
    POLICY_EXCLUDED = "policy_excluded"


class FinlandPlanInputOwnerKind(Enum):
    POSITIVE_OCCURRENCE = "positive_occurrence"
    NON_POSITIVE_MEMBER = "non_positive_member"
    UPSTREAM_RESIDUAL = "upstream_residual"


class FinlandPlanComputationStatus(Enum):
    NOT_COMPUTED = "not_computed"


class FinlandActualEnactedFixedDatePlanInvariantError(RuntimeError):
    """A closed plan carrier violates its constructor-owned algebra."""


(
    _INVALID_REASONS,
    _UNAVAILABLE_REASONS,
    _CONTRADICTED_REASONS,
    _HISTORY_EXCLUDED_REASONS,
    _APPLICABILITY_EXCLUDED_REASONS,
    _SUCCESS_REASONS,
) = (
    frozenset({
        FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
        FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
        FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
        FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
    }),
    frozenset({
        FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_RECORD_ABSENT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED,
        FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
        FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE,
        FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED,
    }),
    frozenset({
        FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
        FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
    }),
    frozenset({
        FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
        FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
        FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
    }),
    frozenset({FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED}),
    frozenset({
        FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_ADMITTED,
        FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_ADMITTED,
        FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_ADMITTED,
        FinlandActualEnactedFixedDateClosureReason.POLICY_ADMITTED,
        FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE,
        FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT,
        FinlandActualEnactedFixedDateClosureReason.SUBJECTS_AGREE,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_AGREES,
        FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
        FinlandActualEnactedFixedDateClosureReason.FACT_EXACT,
        FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_CURRENT,
    }),
)


def _decide_plan_profile(
    profile_value: FinlandActualEnactedFixedDatePlanProfile,
) -> tuple[str, FinlandActualEnactedFixedDateClosureObservation]:
    failures: list[str] = []
    profile = _phase_a_exact(
        profile_value,
        FinlandActualEnactedFixedDatePlanProfile,
        "profile",
        failures,
    )
    profile_id = _phase_a_exact(profile.profile_id, str, "profile.profile_id", failures) if profile is not None else None
    selected = profile_id == _PLAN_PROFILE_ID
    observation = _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE,
        reason=(FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_ADMITTED if selected else FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED),
        domain=_PLAN_PROFILE_EVIDENCE_DOMAIN,
        schema=_PLAN_PROFILE_EVIDENCE_SCHEMA,
        values={"profile_id": profile_id},
        failures=failures,
    )
    return (profile_id if profile_id is not None else _PLAN_PROFILE_ID, observation)


def _decide_policy(policy_value: BranchContext) -> FinlandActualEnactedFixedDateClosureObservation:
    failures: list[str] = []
    policy = _phase_a_exact(policy_value, BranchContext, "policy", failures)
    authority, legal_status, branch_id, scenario_id = (
        _phase_a_exact(policy.authority_layer, str, "policy.authority_layer", failures) if policy is not None else None,
        _phase_a_exact(policy.legal_status, str, "policy.legal_status", failures) if policy is not None else None,
        _phase_a_exact(policy.branch_id, str, "policy.branch_id", failures) if policy is not None else None,
        _phase_a_exact(policy.scenario_id, str, "policy.scenario_id", failures) if policy is not None else None,
    )
    reason = (
        FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE
        if authority == UNBOUND_AUTHORITY
        else FinlandActualEnactedFixedDateClosureReason.POLICY_ADMITTED
        if authority == ENACTED_AUTHORITY and legal_status == COMMENCED_STATUS and not branch_id and not scenario_id
        else FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED
    )
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY,
        reason=reason,
        domain=_POLICY_EVIDENCE_DOMAIN,
        schema=_POLICY_EVIDENCE_SCHEMA,
        values={
            "authority_layer": authority,
            "legal_status": legal_status,
            "branch_id": branch_id,
            "scenario_id": scenario_id,
        },
        failures=failures,
    )


def _extract_w2a_crosswalk(
    account: FinlandCompiledExactSectionReplaceAccount,
    failures: list[str],
) -> tuple[
    tuple[_FinlandActualEnactedFixedDatePhaseAPositive, ...],
    tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...],
]:
    member_values, residual_values = (
        _phase_a_exact(account.member_terminals, tuple, "checked_handoff.account.member_terminals", failures),
        _phase_a_exact(account.upstream_residuals, tuple, "checked_handoff.account.upstream_residuals", failures),
    )
    positives: list[_FinlandActualEnactedFixedDatePhaseAPositive] = []
    rows: list[FinlandActualEnactedFixedDateInputCrosswalkRow] = []
    if member_values is not None:
        for index, terminal_value in enumerate(member_values):
            prefix = f"checked_handoff.account.member_terminals[{index}]"
            if type(terminal_value) is CompiledExactSectionReplace:
                positive = _phase_a_exact(terminal_value, CompiledExactSectionReplace, prefix, failures)
                if positive is None:
                    continue
                occurrence, relation = (
                    _phase_a_exact(positive.occurrence, FinlandCompiledExactSectionReplaceOccurrence, f"{prefix}.occurrence", failures),
                    _phase_a_exact(positive.source_relation, FinlandCompiledMemberSourceRelation, f"{prefix}.source_relation", failures),
                )
                construction, source = (
                    _phase_a_exact(occurrence.construction, FinlandCompiledExactSectionReplaceConstruction, f"{prefix}.occurrence.construction", failures),
                    _phase_a_exact(occurrence.source, FinlandCompiledExactSectionReplaceSource, f"{prefix}.occurrence.source", failures),
                ) if occurrence is not None else (None, None)
                request, formula_account, target = (
                    _phase_a_exact(source.request, FinlandSourceFormulaOccurrenceRequest, f"{prefix}.occurrence.source.request", failures) if source is not None else None,
                    _phase_a_exact(source.formula_account, FinlandSourceFormulaOccurrenceAccount, f"{prefix}.occurrence.source.formula_account", failures) if source is not None else None,
                    _phase_a_exact(construction.target, NodeTarget, f"{prefix}.occurrence.construction.target", failures) if construction is not None else None,
                )
                address, occurrence_id, action_root, affecting_work_id, affected_work_id, source_order, source_root = (
                    _phase_a_exact(target.address, LegalAddress, f"{prefix}.occurrence.construction.target.address", failures) if target is not None else None,
                    _phase_a_exact(occurrence.occurrence_id, str, f"{prefix}.occurrence.occurrence_id", failures) if occurrence is not None else None,
                    _phase_a_exact(construction.replace_action_root, str, f"{prefix}.occurrence.construction.replace_action_root", failures) if construction is not None else None,
                    _phase_a_exact(request.affecting_work_id, str, f"{prefix}.occurrence.source.request.affecting_work_id", failures) if request is not None else None,
                    _phase_a_exact(construction.affected_work_id, str, f"{prefix}.occurrence.construction.affected_work_id", failures) if construction is not None else None,
                    _phase_a_exact(relation.source_order, int, f"{prefix}.source_relation.source_order", failures) if relation is not None else None,
                    _phase_a_exact(formula_account.source_witness_record_leaf_hash, str, f"{prefix}.occurrence.source.formula_account.source_witness_record_leaf_hash", failures) if formula_account is not None else None,
                )
                write_region = None
                if address is not None:
                    path, ordinals, root, special = (
                        _phase_a_exact(address.path, tuple, f"{prefix}.occurrence.construction.target.address.path", failures),
                        _phase_a_exact(address.ordinals, tuple, f"{prefix}.occurrence.construction.target.address.ordinals", failures),
                        _phase_a_optional_exact(address.root, str, f"{prefix}.occurrence.construction.target.address.root", failures),
                        _phase_a_optional_exact(address.special, FacetKind, f"{prefix}.occurrence.construction.target.address.special", failures),
                    )
                    segment = _phase_a_exact(path[0], tuple, f"{prefix}.occurrence.construction.target.address.path[0]", failures) if path is not None and len(path) == 1 else None
                    kind, label = (
                        _phase_a_exact(segment[0], str, f"{prefix}.occurrence.construction.target.address.path[0][0]", failures),
                        _phase_a_exact(segment[1], str, f"{prefix}.occurrence.construction.target.address.path[0][1]", failures),
                    ) if segment is not None and len(segment) == 2 else (None, None)
                    if kind == "section" and label and not ordinals and root is None and special is None:
                        write_region = FinlandActualEnactedFixedDateWholeSectionWriteRegion(address=LegalAddress(path=(("section", label),)))
                    else:
                        failures.append(f"{prefix}.occurrence.construction.target.address.whole_section_shape")
                profile_failures: list[str] = []
                profile = _phase_a_exact(request.profile, FinlandSourceFormulaOccurrenceProfile, f"{prefix}.occurrence.source.request.profile", profile_failures) if request is not None else None
                profile_artifact = _phase_a_exact(profile.source_artifact_id, str, f"{prefix}.occurrence.source.request.profile.source_artifact_id", profile_failures) if profile is not None else None
                profile_observation = _decide_occurrence_profile(source_artifact_id=profile_artifact, affecting_work_id=affecting_work_id, failures=profile_failures)
                if occurrence_id is not None and action_root is not None and source_order is not None:
                    positives.append(_FinlandActualEnactedFixedDatePhaseAPositive(
                        occurrence_id=occurrence_id,
                        replace_action_root=action_root,
                        affecting_work_id=affecting_work_id,
                        affected_work_id=affected_work_id,
                        write_region=write_region,
                        source_member_order=source_order,
                        source_use_evidence_root=source_root,
                        occurrence_profile_observation=profile_observation,
                    ))
                    rows.append(FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=occurrence_id, owner_kind=FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE, owner_ref=action_root, source_member_order=source_order))
            elif type(terminal_value) is NonPositiveMember:
                terminal = _phase_a_exact(terminal_value, NonPositiveMember, prefix, failures)
                if terminal is None:
                    continue
                relation, disposition = (
                    _phase_a_exact(terminal.source_relation, FinlandCompiledMemberSourceRelation, f"{prefix}.source_relation", failures),
                    _phase_a_exact(terminal.disposition, FinlandAmendmentMemberDisposition, f"{prefix}.disposition", failures),
                )
                member_effect, source_order = (
                    _phase_a_exact(relation.member_effect, FinlandAmendmentMemberEffect, f"{prefix}.source_relation.member_effect", failures),
                    _phase_a_exact(relation.source_order, int, f"{prefix}.source_relation.source_order", failures),
                ) if relation is not None else (None, None)
                effect_root = _phase_a_exact(member_effect.effect_root, str, f"{prefix}.source_relation.member_effect.effect_root", failures) if member_effect is not None else None
                if disposition is not None and source_order is not None and effect_root is not None:
                    exact_account_root = _phase_a_exact(account.account_root, str, "checked_handoff.account.account_root", failures)
                    if exact_account_root is None:
                        continue
                    owner_ref = leaf_hash(_INPUT_CROSSWALK_DOMAIN + ".non_positive.v1", {
                        "account_root": exact_account_root,
                        "source_order": source_order,
                        "effect_root": effect_root,
                        "disposition": disposition.value,
                    })
                    rows.append(FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=effect_root, owner_kind=FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER, owner_ref=owner_ref, source_member_order=source_order))
            else:
                failures.append(prefix)
    if residual_values is not None:
        for index, residual_value in enumerate(residual_values):
            prefix = f"checked_handoff.account.upstream_residuals[{index}]"
            residual = _phase_a_exact(residual_value, ConservedUpstreamResidual, prefix, failures)
            if residual is None:
                continue
            residual_id = _phase_a_exact(residual.residual_id, str, f"{prefix}.residual_id", failures)
            if residual_id is not None:
                rows.append(FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=residual_id, owner_kind=FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL, owner_ref=residual_id, source_member_order=None))
    return (
        tuple(positives),
        tuple(sorted(rows, key=lambda row: row.sort_key())),
    )


def _decide_w2a_checked_binding(
    account: FinlandCompiledExactSectionReplaceAccount | None,
    agreement: FinlandCompiledExactSectionReplaceVerificationAgreement | None,
    crosswalk: tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...],
    failures: list[str],
) -> tuple[
    FinlandActualEnactedFixedDateW2ABinding,
    FinlandActualEnactedFixedDateClosureObservation,
    tuple[tuple[str, str], ...],
]:
    coverage, source_population = (
        _phase_a_exact(account.coverage, FinlandCompiledOccurrenceCoverage, "checked_handoff.account.coverage", failures) if account is not None else None,
        _phase_a_exact(account.source_population, FinlandAmendmentMemberEffectPopulation, "checked_handoff.account.source_population", failures) if account is not None else None,
    )
    account_checked, account_success, account_root, agreement_checked, agreement_success, agreement_root = (
        _phase_a_exact(source_population.population_root, str, "checked_handoff.account.source_population.population_root", failures) if source_population is not None else None,
        _phase_a_exact(account.successful_population_root, str, "checked_handoff.account.successful_population_root", failures) if account is not None else None,
        _phase_a_exact(account.account_root, str, "checked_handoff.account.account_root", failures) if account is not None else None,
        _phase_a_exact(agreement.checked_population_root, str, "checked_handoff.agreement.checked_population_root", failures) if agreement is not None else None,
        _phase_a_exact(agreement.successful_population_root, str, "checked_handoff.agreement.successful_population_root", failures) if agreement is not None else None,
        _phase_a_exact(agreement.account_root, str, "checked_handoff.agreement.account_root", failures) if agreement is not None else None,
    )
    agreement_counts = (
        _phase_a_exact(agreement.input_member_total, int, "checked_handoff.agreement.input_member_total", failures) if agreement is not None else None,
        _phase_a_exact(agreement.positive_terminal_total, int, "checked_handoff.agreement.positive_terminal_total", failures) if agreement is not None else None,
        _phase_a_exact(agreement.non_positive_terminal_total, int, "checked_handoff.agreement.non_positive_terminal_total", failures) if agreement is not None else None,
        _phase_a_exact(agreement.upstream_residual_terminal_total, int, "checked_handoff.agreement.upstream_residual_terminal_total", failures) if agreement is not None else None,
    )
    coverage_counts = (
        _phase_a_exact(coverage.input_member_total, int, "checked_handoff.account.coverage.input_member_total", failures) if coverage is not None else None,
        _phase_a_exact(coverage.positive_terminal_total, int, "checked_handoff.account.coverage.positive_terminal_total", failures) if coverage is not None else None,
        _phase_a_exact(coverage.non_positive_terminal_total, int, "checked_handoff.account.coverage.non_positive_terminal_total", failures) if coverage is not None else None,
        _phase_a_exact(coverage.upstream_residual_terminal_total, int, "checked_handoff.account.coverage.upstream_residual_terminal_total", failures) if coverage is not None else None,
    )
    occurrence_ids = _phase_a_exact(agreement.occurrence_ids, tuple, "checked_handoff.agreement.occurrence_ids", failures) if agreement is not None else None
    action_roots = _phase_a_exact(agreement.replace_action_roots, tuple, "checked_handoff.agreement.replace_action_roots", failures) if agreement is not None else None
    pair_values: list[list[str]] = []
    if occurrence_ids is not None and action_roots is not None and len(occurrence_ids) == len(action_roots):
        for index, (occurrence_value, action_value) in enumerate(zip(occurrence_ids, action_roots, strict=True)):
            occurrence_id, action_root_value = (
                _phase_a_exact(occurrence_value, str, f"checked_handoff.agreement.occurrence_ids[{index}]", failures),
                _phase_a_exact(action_value, str, f"checked_handoff.agreement.replace_action_roots[{index}]", failures),
            )
            if occurrence_id is not None and action_root_value is not None:
                pair_values.append([occurrence_id, action_root_value])
    elif occurrence_ids is not None and action_roots is not None:
        failures.append("checked_handoff.agreement.positive_pairs")
    roots_current = (
        account_checked == agreement_checked
        and account_success == agreement_success
        and account_root == agreement_root
    )
    counts_current = coverage_counts == agreement_counts
    denominators_current = (
        agreement_counts[0] == sum(value for value in agreement_counts[1:3] if value is not None)
        and agreement_counts[1] == len(pair_values)
        and agreement_counts[0] == sum(row.owner_kind is not FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL for row in crosswalk)
        and agreement_counts[3] == sum(row.owner_kind is FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL for row in crosswalk)
    )
    account_pair_values = [
        [row.input_ref, row.owner_ref]
        for row in crosswalk
        if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
    ]
    pairs_current = sorted(pair_values) == sorted(account_pair_values)
    checked_root, successful_root, selected_account_root, input_total, positive_total, non_positive_total, residual_total = (
        agreement_checked if agreement_checked is not None else account_checked,
        agreement_success if agreement_success is not None else account_success,
        agreement_root if agreement_root is not None else account_root,
        agreement_counts[0] if agreement_counts[0] is not None else coverage_counts[0],
        agreement_counts[1] if agreement_counts[1] is not None else coverage_counts[1],
        agreement_counts[2] if agreement_counts[2] is not None else coverage_counts[2],
        agreement_counts[3] if agreement_counts[3] is not None else coverage_counts[3],
    )
    if (
        checked_root is None
        or successful_root is None
        or selected_account_root is None
        or input_total is None
        or positive_total is None
        or non_positive_total is None
        or residual_total is None
    ):
        raise TypeError("closure cannot recover exact W2A binding scalars")
    binding = FinlandActualEnactedFixedDateW2ABinding(
        checked_population_root=checked_root,
        successful_population_root=successful_root,
        account_root=selected_account_root,
        input_member_total=input_total,
        positive_terminal_total=positive_total,
        non_positive_terminal_total=non_positive_total,
        upstream_residual_terminal_total=residual_total,
    )
    current = roots_current and counts_current and denominators_current and pairs_current
    observation = _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING,
        reason=(FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT if current else FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING),
        domain=_W2A_BINDING_EVIDENCE_DOMAIN,
        schema=_W2A_BINDING_EVIDENCE_SCHEMA,
        values={
            "account_roots": [account_checked, account_success, account_root],
            "agreement_roots": [agreement_checked, agreement_success, agreement_root],
            "account_counts": list(coverage_counts),
            "agreement_counts": list(agreement_counts),
            "agreement_positive_pairs": sorted(pair_values),
            "crosswalk": [row.projection() for row in crosswalk],
        },
        failures=failures,
    )
    selected_pairs = pair_values if len(pair_values) == positive_total else account_pair_values
    return binding, observation, tuple((pair[0], pair[1]) for pair in selected_pairs)


def _decide_source_availability(
    source_value: FiSourceWitnessProjection | None,
) -> tuple[FinlandActualEnactedFixedDateClosureObservation, str | None]:
    failures: list[str] = []
    source = _phase_a_exact(source_value, FiSourceWitnessProjection, "date_fact.source_witness", failures) if source_value is not None else None
    source_statute, projection_ids, record = (
        _phase_a_exact(source.source_statute, str, "date_fact.source_witness.source_statute", failures) if source is not None else None,
        _promotion_residual_ids(source.residuals, field_path="date_fact.source_witness.residuals", failures=failures) if source is not None else [],
        _phase_a_optional_exact(source.record, SourceWitnessRecord, "date_fact.source_witness.record", failures) if source is not None else None,
    )
    source_root, record_ids, manifestation = (
        _phase_a_exact(record.record_leaf_hash, str, "date_fact.source_witness.record.record_leaf_hash", failures),
        _promotion_residual_ids(record.residuals, field_path="date_fact.source_witness.record.residuals", failures=failures),
        _phase_a_exact(record.manifestation, SourceManifestation, "date_fact.source_witness.record.manifestation", failures),
    ) if record is not None else (None, [], None)
    availability = _phase_a_exact(manifestation.availability, Availability, "date_fact.source_witness.record.manifestation.availability", failures) if manifestation is not None else None
    if source is None:
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT
    elif record is None:
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_RECORD_ABSENT
    elif projection_ids or record_ids or availability is not Availability.AVAILABLE_IN_BUNDLE or not _is_root(source_root):
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED
    else:
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE
    observation = _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY,
        reason=reason,
        domain=_SOURCE_AVAILABILITY_EVIDENCE_DOMAIN,
        schema=_SOURCE_AVAILABILITY_EVIDENCE_SCHEMA,
        values={
            "source_statute": source_statute,
            "record_leaf_hash": source_root,
            "availability": availability.value if availability is not None else None,
            "projection_residual_ids": projection_ids,
            "record_residual_ids": record_ids,
        },
        failures=failures,
    )
    return observation, source_root if observation.reason_code is FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE else None

def _decide_source_domain(
    source_value: FiSourceWitnessProjection | None,
    *,
    profile_id: str,
) -> FinlandActualEnactedFixedDateClosureObservation:
    failures: list[str] = []
    source = _phase_a_exact(source_value, FiSourceWitnessProjection, "date_fact.source_witness", failures)
    record = _phase_a_exact(source.record, SourceWitnessRecord, "date_fact.source_witness.record", failures) if source is not None else None
    source_record, unit, manifestation, lane = (
        _phase_a_exact(record.source_record, SourceRecord, "date_fact.source_witness.record.source_record", failures),
        _phase_a_exact(record.source_unit, SourceUnit, "date_fact.source_witness.record.source_unit", failures),
        _phase_a_exact(record.manifestation, SourceManifestation, "date_fact.source_witness.record.manifestation", failures),
        _phase_a_exact(record.lane_selection, SourceLaneSelectionEvidence, "date_fact.source_witness.record.lane_selection", failures),
    ) if record is not None else (None, None, None, None)
    locator_ref, locator = (
        _phase_a_exact(unit.source_locator, SourceLocatorRef, "date_fact.source_witness.record.source_unit.source_locator", failures) if unit is not None else None,
        _phase_a_exact(manifestation.locator, Locator, "date_fact.source_witness.record.manifestation.locator", failures) if manifestation is not None else None,
    )
    source_statute, jurisdiction, keeper, logical_kind, source_role, extraction_profile, locator_jurisdiction, artifact_kind, source_id, media_type, locator_scheme, locator_value, selected_lane, selected_locator = (
        _phase_a_exact(source.source_statute, str, "date_fact.source_witness.source_statute", failures) if source is not None else None,
        _phase_a_exact(source_record.jurisdiction, str, "date_fact.source_witness.record.source_record.jurisdiction", failures) if source_record is not None else None,
        _phase_a_exact(source_record.keeper, str, "date_fact.source_witness.record.source_record.keeper", failures) if source_record is not None else None,
        _phase_a_exact(source_record.logical_kind, LogicalKind, "date_fact.source_witness.record.source_record.logical_kind", failures) if source_record is not None else None,
        _phase_a_exact(unit.source_role, SourceRole, "date_fact.source_witness.record.source_unit.source_role", failures) if unit is not None else None,
        _phase_a_exact(unit.extraction_profile, str, "date_fact.source_witness.record.source_unit.extraction_profile", failures) if unit is not None else None,
        _phase_a_exact(locator_ref.jurisdiction, str, "date_fact.source_witness.record.source_unit.source_locator.jurisdiction", failures) if locator_ref is not None else None,
        _phase_a_exact(locator_ref.artifact_kind, str, "date_fact.source_witness.record.source_unit.source_locator.artifact_kind", failures) if locator_ref is not None else None,
        _phase_a_exact(locator_ref.source_id, str, "date_fact.source_witness.record.source_unit.source_locator.source_id", failures) if locator_ref is not None else None,
        _phase_a_exact(manifestation.media_type, str, "date_fact.source_witness.record.manifestation.media_type", failures) if manifestation is not None else None,
        _phase_a_exact(locator.scheme, str, "date_fact.source_witness.record.manifestation.locator.scheme", failures) if locator is not None else None,
        _phase_a_exact(locator.value, str, "date_fact.source_witness.record.manifestation.locator.value", failures) if locator is not None else None,
        _phase_a_exact(lane.selected_lane, str, "date_fact.source_witness.record.lane_selection.selected_lane", failures) if lane is not None else None,
        _phase_a_exact(lane.selected_locator, str, "date_fact.source_witness.record.lane_selection.selected_locator", failures) if lane is not None else None,
    )
    expected_locator = f"finlex://sd/{source_statute}/fin/main.xml" if source_statute is not None else None
    selected = profile_id == _PLAN_PROFILE_ID and jurisdiction == "fi" and keeper == _FI_SOURCE_LANE and logical_kind is LogicalKind.ACT_XML and source_role is SourceRole.AMENDMENT and extraction_profile == FI_SOURCE_WITNESS_PROJECTION_RULE_ID and locator_jurisdiction == "fi" and artifact_kind == "amendment_xml" and source_id == source_statute and media_type == "application/xml" and locator_scheme == "farchive" and locator_value == expected_locator and selected_lane == _FI_SOURCE_LANE and selected_locator == expected_locator
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION,
        reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_ADMITTED if selected else FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
        domain=_SOURCE_DOMAIN_EVIDENCE_DOMAIN,
        schema=_SOURCE_DOMAIN_EVIDENCE_SCHEMA,
        values={
            "profile_id": profile_id, "jurisdiction": jurisdiction, "keeper": keeper,
            "logical_kind": logical_kind.value if logical_kind is not None else None,
            "source_role": source_role.value if source_role is not None else None,
            "extraction_profile": extraction_profile, "locator_jurisdiction": locator_jurisdiction,
            "artifact_kind": artifact_kind, "source_id": source_id, "media_type": media_type,
            "locator_scheme": locator_scheme, "locator_value": locator_value,
            "selected_lane": selected_lane, "selected_locator": selected_locator,
        },
        failures=failures,
    )

def _decide_occurrence_profile(
    *,
    source_artifact_id: str | None,
    affecting_work_id: str | None,
    failures: list[str],
) -> FinlandActualEnactedFixedDateClosureObservation:
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION,
        reason=(FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_ADMITTED if source_artifact_id == affecting_work_id and affecting_work_id is not None else FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED),
        domain=_OCCURRENCE_PROFILE_EVIDENCE_DOMAIN,
        schema=_OCCURRENCE_PROFILE_EVIDENCE_SCHEMA,
        values={
            "profile_id": _PLAN_PROFILE_ID,
            "source_artifact_id": source_artifact_id,
            "affecting_work_id": affecting_work_id,
        },
        failures=failures,
    )


def _decide_qualification(
    qualification_value: FixedEntryIntoForceQualification | None,
) -> FinlandActualEnactedFixedDateClosureObservation:
    failures: list[str] = []
    values: dict[str, JsonValue] = {
        "qualification_status": None,
        "reason_code": None,
        "clause_snippet_digest": None,
        "nested_kind": None,
        "nested_root": None,
    }
    if qualification_value is None:
        reason = FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT
    else:
        qualification = _phase_a_exact(
            qualification_value,
            FixedEntryIntoForceQualification,
            "date_fact.qualification",
            failures,
        )
        reason = FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT
        if qualification is not None:
            status, reason_code, snippet = (
                _phase_a_exact(qualification.qualification_status, FixedEntryIntoForceQualificationStatus, "date_fact.qualification.qualification_status", failures),
                _phase_a_exact(qualification.reason_code, str, "date_fact.qualification.reason_code", failures),
                _phase_a_exact(qualification.clause_snippet, str, "date_fact.qualification.clause_snippet", failures),
            )
            authority, cross_source, cross_act, cross_act_residual = (
                _phase_a_optional_exact(qualification.authority, FixedEntryIntoForceAuthority, "date_fact.qualification.authority", failures),
                _phase_a_optional_exact(qualification.cross_source_commencement_trigger, CrossSourceCommencementTrigger, "date_fact.qualification.cross_source_commencement_trigger", failures),
                _phase_a_optional_exact(qualification.cross_act_commencement_change, CrossActCommencementChange, "date_fact.qualification.cross_act_commencement_change", failures),
                _phase_a_optional_exact(qualification.cross_act_commencement_residual, CrossActCommencementResidual, "date_fact.qualification.cross_act_commencement_residual", failures),
            )
            values.update({
                "qualification_status": status.value if status is not None else None,
                "reason_code": reason_code,
                "clause_snippet_digest": _text_digest(snippet) if snippet is not None else None,
            })
            reason = (
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED
                if status in {
                    FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
                    FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                }
                else FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED
                if status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
                else FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT
            )
            if cross_act is not None:
                values["nested_kind"], values["nested_root"], reason = (
                    "cross_act_change",
                    _cross_act_root(cross_act, field_path="date_fact.qualification.cross_act_commencement_change", failures=failures),
                    FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                )
            elif cross_source is not None:
                values["nested_kind"], values["nested_root"], reason = (
                    "cross_source_trigger",
                    _cross_source_root(cross_source, field_path="date_fact.qualification.cross_source_commencement_trigger", failures=failures),
                    FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                )
            elif cross_act_residual is not None:
                values["nested_kind"], values["nested_root"], reason = (
                    "cross_act_residual",
                    _cross_act_residual_root(cross_act_residual, field_path="date_fact.qualification.cross_act_commencement_residual", failures=failures),
                    FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED,
                )
            elif authority is not None:
                values["nested_kind"], values["nested_root"], reason = (
                    "fixed_authority",
                    _fixed_authority_root(authority, field_path="date_fact.qualification.authority", failures=failures),
                    FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE,
                )
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION,
        reason=reason,
        domain=_QUALIFICATION_EVIDENCE_DOMAIN,
        schema=_QUALIFICATION_EVIDENCE_SCHEMA,
        values=values,
        failures=failures,
    )


def _decide_fixed_authority(
    qualification_value: FixedEntryIntoForceQualification | None,
) -> FinlandActualEnactedFixedDateClosureObservation | None:
    failures: list[str] = []
    qualification = _phase_a_optional_exact(
        qualification_value,
        FixedEntryIntoForceQualification,
        "date_fact.qualification",
        failures,
    )
    if qualification is None:
        return None
    authority = _phase_a_optional_exact(
        qualification.authority,
        FixedEntryIntoForceAuthority,
        "date_fact.qualification.authority",
        failures,
    )
    if authority is None:
        return None
    authority_root = _fixed_authority_root(authority, field_path="date_fact.qualification.authority", failures=failures)
    source_ref, effective_date, scope, temporal_shape, clause, activation, anchor = (
        _phase_a_exact(authority.source_ref, str, "date_fact.qualification.authority.source_ref", failures),
        _phase_a_exact(authority.effective_date, dt.date, "date_fact.qualification.authority.effective_date", failures),
        _phase_a_exact(authority.scope, MetaClauseScope, "date_fact.qualification.authority.scope", failures),
        _phase_a_exact(authority.temporal_shape, MetaClauseTemporalShape, "date_fact.qualification.authority.temporal_shape", failures),
        _phase_a_exact(authority.clause_text, str, "date_fact.qualification.authority.clause_text", failures),
        _phase_a_exact(authority.activation_rule, ActivationRule, "date_fact.qualification.authority.activation_rule", failures),
        _phase_a_exact(authority.source_anchor, SourceAnchor, "date_fact.qualification.authority.source_anchor", failures),
    )
    anchor_subject = _phase_a_exact(anchor.source_artifact_id, str, "date_fact.qualification.authority.source_anchor.source_artifact_id", failures) if anchor is not None else None
    activation_kind, activation_date, activation_text = (
        _phase_a_exact(activation.kind, str, "date_fact.qualification.authority.activation_rule.kind", failures),
        _phase_a_exact(activation.effective_date, str, "date_fact.qualification.authority.activation_rule.effective_date", failures),
        _phase_a_exact(activation.raw_text, str, "date_fact.qualification.authority.activation_rule.raw_text", failures),
    ) if activation is not None else (None, None, None)
    if source_ref is not None and anchor_subject is not None and source_ref != anchor_subject:
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT
    elif (
        scope is MetaClauseScope.LAW_WIDE
        and temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        and activation_kind == "fixed_date"
        and effective_date is not None
        and activation_date == effective_date.isoformat()
        and activation_text == clause
    ):
        reason = FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT
    else:
        failures.append("date_fact.qualification.authority.coherence")
        reason = FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE,
        reason=reason,
        domain=_FIXED_AUTHORITY_EVIDENCE_DOMAIN,
        schema=_FIXED_AUTHORITY_EVIDENCE_SCHEMA,
        values={
            "authority_evidence_root": authority_root,
            "source_ref": source_ref,
            "effective_date": effective_date.isoformat() if effective_date is not None else None,
        },
        failures=failures,
    )


def _decide_subject_agreement(
    *,
    affecting_work_id: str | None,
    subject_candidates: tuple[tuple[str, str | None], ...],
    failures: tuple[str, ...],
) -> FinlandActualEnactedFixedDateClosureObservation | None:
    candidates = dict(subject_candidates)
    if candidates["authority_subject"] is None and not failures:
        return None
    candidates["w2a_affecting_work_id"] = affecting_work_id
    reason = FinlandActualEnactedFixedDateClosureReason.SUBJECTS_AGREE if None not in candidates.values() and len(set(candidates.values())) == 1 else FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT,
        reason=reason,
        domain=_SUBJECT_EVIDENCE_DOMAIN,
        schema=_SUBJECT_EVIDENCE_SCHEMA,
        values=candidates,
        failures=list(failures),
    )

def _decide_source_root_agreement(
    *,
    w2a_source_root: str | None,
    source_root: str | None,
) -> FinlandActualEnactedFixedDateClosureObservation:
    reason = (
        FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_AGREES
        if w2a_source_root is not None and w2a_source_root == source_root and _is_root(w2a_source_root)
        else FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT
    )
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT,
        reason=reason,
        domain=_SOURCE_ROOT_EVIDENCE_DOMAIN,
        schema=_SOURCE_ROOT_EVIDENCE_SCHEMA,
        values={"w2a_source_root": w2a_source_root, "fact_source_root": source_root},
        failures=[],
    )


def _decide_law_wide_date(
    law_date_value: dt.date | None,
    authority_date: str | None,
) -> FinlandActualEnactedFixedDateClosureObservation:
    failures: list[str] = []
    law_date = None if law_date_value is None else _phase_a_exact(law_date_value, dt.date, "law_wide_effective_date", failures)
    law_date_text = law_date.isoformat() if law_date is not None else None
    reason = FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT if authority_date is None or law_date_text is None else (FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES if law_date_text == authority_date else FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT)
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT,
        reason=reason,
        domain=_LAW_DATE_EVIDENCE_DOMAIN,
        schema=_LAW_DATE_EVIDENCE_SCHEMA,
        values={"law_wide_effective_date": law_date_text, "authority_effective_date": authority_date},
        failures=failures,
    )


def _phase_a_fact_decision(
    fact_value: FinlandActualEnactedFixedDateFactInput,
    *,
    field_path: str,
) -> _FinlandActualEnactedFixedDatePhaseAFactDecision:
    fact_failures: list[str] = []
    fact = _phase_a_exact(fact_value, FinlandActualEnactedFixedDateFactInput, field_path, fact_failures)
    occurrence_id, action_root = (
        _phase_a_exact(fact.occurrence_id, str, f"{field_path}.occurrence_id", fact_failures) if fact is not None else None,
        _phase_a_exact(fact.replace_action_root, str, f"{field_path}.replace_action_root", fact_failures) if fact is not None else None,
    )
    source_value = fact.source_witness if fact is not None else None
    qualification_value = fact.qualification if fact is not None else None
    (availability, source_use_root), (source_candidates, source_failures) = (
        _decide_source_availability(source_value),
        _source_subject_candidates(source_value),
    )
    source_domain = _decide_source_domain(source_value, profile_id=_PLAN_PROFILE_ID) if availability.reason_code is FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE else None
    qualification, fixed_authority, (authority_candidates, authority_failures) = (
        _decide_qualification(qualification_value),
        _decide_fixed_authority(qualification_value),
        _authority_subject_date(qualification_value),
    )
    source_fact_root = _phase_a_commit(
        _SOURCE_FACT_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date.source_fact.v1",
        {
            "availability_observation_root": availability.evidence_commitment_root,
            "source_use_root": source_use_root,
            "source_domain_observation_root": source_domain.evidence_commitment_root if source_domain is not None else None,
            "subject_candidates": source_candidates,
            "failed_field_paths": list(source_failures),
        },
    )
    if fact_failures:
        source_fact_root = _phase_a_commit(
            _SOURCE_FACT_DOMAIN,
            "lawvm.fi.actual_enacted_fixed_date.source_fact.v1",
            {"failed_field_paths": sorted(set(fact_failures)), "source_fact_commitment_root": source_fact_root},
        )
    return _FinlandActualEnactedFixedDatePhaseAFactDecision(
        occurrence_id=occurrence_id,
        replace_action_root=action_root,
        projection={
            "occurrence_id": occurrence_id,
            "replace_action_root": action_root,
            "source_fact_commitment_root": source_fact_root,
            "date_fact_commitment_root": _phase_a_commit(
                _DATE_FACT_DOMAIN,
                "lawvm.fi.actual_enacted_fixed_date.date_fact.v1",
                {
                    "qualification_observation_root": qualification.evidence_commitment_root,
                    "fixed_authority_observation_root": fixed_authority.evidence_commitment_root if fixed_authority is not None else None,
                    **authority_candidates,
                    "failed_field_paths": list(authority_failures),
                },
            ),
        },
        source_use_evidence_root=source_use_root,
        observations=tuple(item for item in (availability, source_domain, qualification, fixed_authority) if item is not None),
        subject_candidates=tuple((*source_candidates.items(), ("authority_subject", authority_candidates["authority_subject"]))),
        subject_failures=(*source_failures, *authority_failures),
        authority_effective_date=authority_candidates["authority_date"],
    )

def _decide_fact_join(
    *,
    occurrence_id: str,
    replace_action_root: str,
    matching_projections: tuple[dict[str, JsonValue], ...],
) -> FinlandActualEnactedFixedDateClosureObservation:
    reason = (
        FinlandActualEnactedFixedDateClosureReason.MISSING_FACT
        if not matching_projections
        else FinlandActualEnactedFixedDateClosureReason.FACT_EXACT
        if len(matching_projections) == 1
        else FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT
    )
    matching_roots = sorted(
        leaf_hash(_FACT_COMMITMENT_DOMAIN, projection)
        for projection in matching_projections
    )
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN,
        reason=reason,
        domain=_FACT_JOIN_EVIDENCE_DOMAIN,
        schema=_FACT_JOIN_EVIDENCE_SCHEMA,
        values={
            "occurrence_id": occurrence_id,
            "replace_action_root": replace_action_root,
            "matching_fact_commitment_roots": matching_roots,
        },
        failures=[],
    )


def _decide_fact_population_claim(
    *,
    claimed_root_value: str,
    computed_root: str,
    failures: list[str],
) -> FinlandActualEnactedFixedDateClosureObservation:
    claimed_root = _phase_a_exact(
        claimed_root_value,
        str,
        "date_facts.claimed_population_root",
        failures,
    )
    reason = (
        FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_CURRENT
        if claimed_root == computed_root
        else FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT
    )
    return _phase_a_observation(
        proposition=FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT,
        reason=reason,
        domain=_FACT_CLAIM_EVIDENCE_DOMAIN,
        schema=_FACT_CLAIM_EVIDENCE_SCHEMA,
        values={"claimed_root": claimed_root, "computed_root": computed_root},
        failures=failures,
    )


def _canonical_phase_a_observations(
    observations: list[FinlandActualEnactedFixedDateClosureObservation],
) -> tuple[FinlandActualEnactedFixedDateClosureObservation, ...]:
    by_proposition: dict[
        FinlandActualEnactedFixedDateClosureProposition,
        FinlandActualEnactedFixedDateClosureObservation,
    ] = {}
    for observation in observations:
        if observation.proposition in by_proposition:
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "phase A emitted two observations for one proposition"
            )
        by_proposition[observation.proposition] = observation
    return tuple(
        sorted(
            by_proposition.values(),
            key=lambda item: (item.proposition.value, item.reason_code.value),
        )
    )


def _winning_phase_a_observation(
    observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...],
) -> FinlandActualEnactedFixedDateClosureObservation | None:
    return next(
        (
            item
            for reasons in (
                _INVALID_REASONS,
                _UNAVAILABLE_REASONS,
                _CONTRADICTED_REASONS,
                _HISTORY_EXCLUDED_REASONS,
                _APPLICABILITY_EXCLUDED_REASONS,
            )
            for item in observations
            if item.reason_code in reasons
        ),
        None,
    )


def _select_phase_a_terminal(
    *,
    occurrence_id: str,
    replace_action_root: str,
    affecting_work_id: str | None,
    affected_work_id: str | None,
    write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion | None,
    source_member_order: int | None,
    source_use_evidence_root: str | None,
    observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...],
    global_observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...],
    law_wide_effective_date: str | None,
    w2a_account_root: str,
    profile_root: str,
    policy_root: str,
) -> FinlandActualEnactedFixedDateOccurrenceTerminal:
    winner = _winning_phase_a_observation((*global_observations, *observations))
    if winner is not None:
        terminal_type = (
            InvalidBoundaryInput
            if winner.reason_code in _INVALID_REASONS
            else UnavailableFixedDateFact
            if winner.reason_code in _UNAVAILABLE_REASONS
            else ContradictedFixedDateFact
            if winner.reason_code in _CONTRADICTED_REASONS
            else ExcludedHistoryDomain
            if winner.reason_code in _HISTORY_EXCLUDED_REASONS
            else ExcludedApplicability
        )
        return terminal_type(
            occurrence_id=occurrence_id,
            replace_action_root=replace_action_root,
            reason_code=winner.reason_code,
            witness_commitment_root=winner.evidence_commitment_root,
        )
    if (
        affecting_work_id is None
        or affected_work_id is None
        or write_region is None
        or source_member_order is None
        or source_use_evidence_root is None
        or law_wide_effective_date is None
    ):
        raise FinlandActualEnactedFixedDatePlanInvariantError(
            "phase A classified incomplete retained facts as included"
        )
    satisfied = [
        item.evidence_commitment_root
        for item in (*global_observations, *observations)
        if item.reason_code in _SUCCESS_REASONS
    ]
    fixed_relation_root = IncludedFixedDateOccurrence.commitment_root(
        occurrence_id=occurrence_id,
        replace_action_root=replace_action_root,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        write_region=write_region,
        source_member_order=source_member_order,
        source_use_evidence_root=source_use_evidence_root,
        w2a_account_root=w2a_account_root,
        law_wide_effective_date=law_wide_effective_date,
        profile_root=profile_root,
        policy_root=policy_root,
        satisfied_observation_roots=satisfied,
    )
    return IncludedFixedDateOccurrence(
        occurrence_id=occurrence_id,
        replace_action_root=replace_action_root,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        write_region=write_region,
        source_member_order=source_member_order,
        source_use_evidence_root=source_use_evidence_root,
        fixed_date_relation_root=fixed_relation_root,
    )


def _decide_relation(
    *,
    positive: _FinlandActualEnactedFixedDatePhaseAPositive,
    facts: tuple[_FinlandActualEnactedFixedDatePhaseAFactDecision, ...],
    law_wide_date_value: dt.date | None,
    global_observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...],
    w2a_account_root: str,
    profile_root: str,
    policy_root: str,
) -> FinlandActualEnactedFixedDateOccurrenceRelation:
    occurrence_id, action_root = positive.occurrence_id, positive.replace_action_root
    matching_indexes = tuple(
        index
        for index, fact in enumerate(facts)
        if fact.occurrence_id == occurrence_id
        and fact.replace_action_root == action_root
    )
    matching_projections = tuple(facts[index].projection for index in matching_indexes)
    local_observations = [
        _decide_fact_join(
            occurrence_id=occurrence_id,
            replace_action_root=action_root,
            matching_projections=matching_projections,
        )
    ]
    source_use_root: str | None = None
    if len(matching_indexes) == 1:
        fact = facts[matching_indexes[0]]
        source_use_root = fact.source_use_evidence_root
        local_observations.extend(
            observation
            for observation in (
                *fact.observations,
                positive.occurrence_profile_observation,
                _decide_subject_agreement(
                    affecting_work_id=positive.affecting_work_id,
                    subject_candidates=fact.subject_candidates,
                    failures=fact.subject_failures,
                ),
                _decide_source_root_agreement(
                    w2a_source_root=positive.source_use_evidence_root,
                    source_root=source_use_root,
                )
                if source_use_root is not None and positive.source_use_evidence_root is not None
                else None,
                _decide_law_wide_date(law_wide_date_value, fact.authority_effective_date)
                if any(item.reason_code is FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE for item in fact.observations)
                else None,
            )
            if observation is not None
        )
    canonical = _canonical_phase_a_observations(local_observations)
    law_date = (
        law_wide_date_value.isoformat()
        if type(law_wide_date_value) is dt.date
        else None
    )
    terminal = _select_phase_a_terminal(
        occurrence_id=occurrence_id,
        replace_action_root=action_root,
        affecting_work_id=positive.affecting_work_id,
        affected_work_id=positive.affected_work_id,
        write_region=positive.write_region,
        source_member_order=positive.source_member_order,
        source_use_evidence_root=source_use_root,
        observations=canonical,
        global_observations=global_observations,
        law_wide_effective_date=law_date,
        w2a_account_root=w2a_account_root,
        profile_root=profile_root,
        policy_root=policy_root,
    )
    return FinlandActualEnactedFixedDateOccurrenceRelation(
        terminal=terminal,
        observations=canonical,
    )


def close_finland_actual_enacted_fixed_date_plan_input(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDateClosedInput:
    """Decide each boundary proposition and retain only its closed account."""

    if type(plan_input) is not FinlandActualEnactedFixedDatePlanInput:
        raise TypeError("closure requires the exact rich plan input")
    w2a_failures: list[str] = []
    checked = _phase_a_exact(
        plan_input.checked_handoff,
        FinlandCheckedCompiledExactSectionReplace,
        "checked_handoff",
        w2a_failures,
    )
    if checked is None:
        raise TypeError("closure cannot recover a wrong-species W2A wrapper")
    account, agreement = (
        _phase_a_exact(checked.account, FinlandCompiledExactSectionReplaceAccount, "checked_handoff.account", w2a_failures),
        _phase_a_exact(checked.agreement, FinlandCompiledExactSectionReplaceVerificationAgreement, "checked_handoff.agreement", w2a_failures),
    )
    positives, crosswalk = _extract_w2a_crosswalk(account, w2a_failures) if account is not None else ((), ())
    binding, w2a_observation, agreement_pairs = _decide_w2a_checked_binding(account, agreement, crosswalk, w2a_failures)
    account_rows = crosswalk
    crosswalk = tuple(sorted((
        *(row for row in account_rows if row.owner_kind is not FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE),
        *(FinlandActualEnactedFixedDateInputCrosswalkRow(
            input_ref=pair[0],
            owner_kind=FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE,
            owner_ref=pair[1],
            source_member_order=next((row.source_member_order for row in account_rows if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE and (row.input_ref, row.owner_ref) == pair), None),
        ) for pair in agreement_pairs),
    ), key=lambda row: row.sort_key()))
    if len(crosswalk) != binding.input_member_total + binding.upstream_residual_terminal_total:
        raise TypeError("closure cannot recover exact W2A crosswalk identities")
    (profile_id, profile_observation), policy_observation = (
        _decide_plan_profile(plan_input.profile),
        _decide_policy(plan_input.policy),
    )
    profile_root, policy_root = (
        profile_observation.evidence_commitment_root,
        policy_observation.evidence_commitment_root,
    )
    population_failures: list[str] = []
    population = _phase_a_exact(
        plan_input.date_facts,
        FinlandActualEnactedFixedDateFactPopulation,
        "date_facts",
        population_failures,
    )
    fact_values, claimed_root_value = (), ""
    if population is not None:
        exact_facts = _phase_a_exact(
            population.facts,
            tuple,
            "date_facts.facts",
            population_failures,
        )
        if exact_facts is not None:
            fact_values = exact_facts
        claimed_root_value = _phase_a_exact(
            population.claimed_population_root, str, "date_facts.claimed_population_root", population_failures
        ) or ""
    law_date = _phase_a_optional_exact(
        plan_input.law_wide_effective_date,
        dt.date,
        "law_wide_effective_date",
        population_failures,
    )
    fact_decisions = tuple(
        _phase_a_fact_decision(value, field_path=f"date_facts.facts[{index}]")
        for index, value in enumerate(fact_values)
    )
    fact_projections = tuple(item.projection for item in fact_decisions)
    fact_population_root = leaf_hash(
        _FACT_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_boundary_facts.v3",
            "facts": sorted(fact_projections, key=canonical_json_bytes),
        },
    )
    fact_claim_observation = _decide_fact_population_claim(
        claimed_root_value=claimed_root_value,
        computed_root=fact_population_root,
        failures=population_failures,
    )
    population_observations = _canonical_phase_a_observations(
        [w2a_observation, profile_observation, policy_observation, fact_claim_observation]
    )
    relations: list[FinlandActualEnactedFixedDateOccurrenceRelation] = []
    represented: set[tuple[str, str]] = set()
    for positive in positives:
        if (positive.occurrence_id, positive.replace_action_root) not in agreement_pairs:
            continue
        relation = _decide_relation(
            positive=positive,
            facts=fact_decisions,
            law_wide_date_value=law_date,
            global_observations=population_observations,
            w2a_account_root=binding.account_root,
            profile_root=profile_root,
            policy_root=policy_root,
        )
        identity = FinlandActualEnactedFixedDateClosedInput.terminal_identity(relation.terminal)
        if identity not in represented:
            relations.append(relation)
            represented.add(identity)
    residuals = [
        FinlandActualEnactedFixedDateClosureResidual(
            reason_code=observation.reason_code,
            witness_commitment_root=observation.evidence_commitment_root,
        )
        for observation in (w2a_observation, fact_claim_observation)
        if observation.reason_code not in _SUCCESS_REASONS
    ]
    for pair in agreement_pairs:
        if (
            len(pair) == 2
            and type(pair[0]) is str
            and type(pair[1]) is str
            and pair not in represented
        ):
            fallback_terminal = InvalidBoundaryInput(
                occurrence_id=pair[0],
                replace_action_root=pair[1],
                reason_code=w2a_observation.reason_code,
                witness_commitment_root=w2a_observation.evidence_commitment_root,
            )
            relations.append(
                FinlandActualEnactedFixedDateOccurrenceRelation(
                    terminal=fallback_terminal,
                    observations=(),
                )
            )
            represented.add(pair)
    positive_keys = set(agreement_pairs)
    residuals.extend(
        FinlandActualEnactedFixedDateClosureResidual(
            reason_code=(
                FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT
                if type(projection["occurrence_id"]) is str
                and type(projection["replace_action_root"]) is str
                else FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
            ),
            witness_commitment_root=leaf_hash(_FACT_COMMITMENT_DOMAIN, projection),
        )
        for projection in fact_projections
        if type(projection["occurrence_id"]) is not str
        or type(projection["replace_action_root"]) is not str
        or (projection["occurrence_id"], projection["replace_action_root"]) not in positive_keys
    )
    return FinlandActualEnactedFixedDateClosedInput(
        closure_producer_id=_CLOSURE_PRODUCER_ID,
        w2a_binding=binding,
        profile_id=profile_id,
        law_wide_effective_date=(law_date.isoformat() if type(law_date) is dt.date else None),
        fact_population_root=fact_population_root,
        population_observations=population_observations,
        relations=tuple(
            sorted(
                relations,
                key=lambda item: (
                    next(
                        (
                            row.source_member_order
                            if row.source_member_order is not None
                            else 10**9
                            for row in crosswalk
                            if (row.input_ref, row.owner_ref) == FinlandActualEnactedFixedDateClosedInput.terminal_identity(item.terminal)
                        ),
                        10**9,
                    ),
                    *FinlandActualEnactedFixedDateClosedInput.terminal_identity(item.terminal),
                ),
            )
        ),
        input_crosswalk=tuple(sorted(crosswalk, key=lambda row: row.sort_key())),
        residuals=tuple(
            sorted(
                residuals,
                key=lambda item: (
                    item.reason_code.value,
                    item.witness_commitment_root,
                ),
            )
        ),
        whole_work_programme=FinlandPlanComputationStatus.NOT_COMPUTED,
        base_origin=FinlandPlanComputationStatus.NOT_COMPUTED,
    )


# _FIXED_DATE_PHASE_B_SENTINEL


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateWholeSectionWriteRegion:
    address: LegalAddress

    def __post_init__(self) -> None:
        if (
            type(self.address) is not LegalAddress
            or self.address.root is not None
            or self.address.special is not None
            or type(self.address.ordinals) is not tuple
            or self.address.ordinals
            or type(self.address.path) is not tuple
            or len(self.address.path) != 1
            or type(self.address.path[0]) is not tuple
            or len(self.address.path[0]) != 2
            or self.address.path[0][0] != "section"
            or type(self.address.path[0][1]) is not str
            or not self.address.path[0][1]
        ):
            raise FinlandActualEnactedFixedDateWriteRegionError(
                "first fixed-date profile requires one ordinary section address"
            )

    def projection(self) -> dict:
        return {
            "root": self.address.root,
            "path": [list(segment) for segment in self.address.path],
            "ordinals": [list(pair) for pair in self.address.ordinals],
            "special": None,
        }


class FinlandActualEnactedFixedDateWriteRegionError(ValueError):
    """An address is outside the first profile's whole-section grammar."""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateW2ABinding:
    checked_population_root: str
    successful_population_root: str
    account_root: str
    input_member_total: int
    positive_terminal_total: int
    non_positive_terminal_total: int
    upstream_residual_terminal_total: int

    def __post_init__(self) -> None:
        for value in (
            self.checked_population_root,
            self.successful_population_root,
            self.account_root,
        ):
            FinlandActualEnactedFixedDateClosedInput.require_root(value)
        if (
            any(type(value) is not int or value < 0 for value in (
                self.input_member_total,
                self.positive_terminal_total,
                self.non_positive_terminal_total,
                self.upstream_residual_terminal_total,
            ))
            or self.input_member_total != self.positive_terminal_total + self.non_positive_terminal_total
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("W2A binding counts must be exact and conserve")

    def projection(self) -> dict:
        return {
            "checked_population_root": self.checked_population_root,
            "successful_population_root": self.successful_population_root,
            "account_root": self.account_root,
            "input_member_total": self.input_member_total,
            "positive_terminal_total": self.positive_terminal_total,
            "non_positive_terminal_total": self.non_positive_terminal_total,
            "upstream_residual_terminal_total": self.upstream_residual_terminal_total,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateClosureObservation:
    proposition: FinlandActualEnactedFixedDateClosureProposition
    reason_code: FinlandActualEnactedFixedDateClosureReason
    evidence_commitment_root: str

    def __post_init__(self) -> None:
        if (
            type(self.proposition) is not FinlandActualEnactedFixedDateClosureProposition
            or type(self.reason_code) is not FinlandActualEnactedFixedDateClosureReason
        ):
            raise TypeError("closure proposition and reason must be exactly typed")
        FinlandActualEnactedFixedDateClosedInput.require_root(
            self.evidence_commitment_root
        )

    def projection(self) -> dict:
        return {
            "proposition": self.proposition.value,
            "reason_code": self.reason_code.value,
            "evidence_commitment_root": self.evidence_commitment_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncludedFixedDateOccurrence:
    occurrence_id: str
    replace_action_root: str
    affecting_work_id: str
    affected_work_id: str
    write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion
    source_member_order: int
    source_use_evidence_root: str
    fixed_date_relation_root: str

    def __post_init__(self) -> None:
        for value in (self.occurrence_id, self.replace_action_root, self.source_use_evidence_root, self.fixed_date_relation_root):
            FinlandActualEnactedFixedDateClosedInput.require_root(value)
        for value in (self.affecting_work_id, self.affected_work_id):
            FinlandActualEnactedFixedDateClosedInput.require_text(value)
        if type(self.write_region) is not FinlandActualEnactedFixedDateWholeSectionWriteRegion:
            raise TypeError("included occurrence write region must be exactly typed")
        if type(self.source_member_order) is not int or self.source_member_order < 0:
            raise FinlandActualEnactedFixedDatePlanInvariantError("included occurrence source order must be non-negative")

    @staticmethod
    def commitment_root(
        *, occurrence_id: str, replace_action_root: str, affecting_work_id: str,
        affected_work_id: str, write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion,
        source_member_order: int, source_use_evidence_root: str, w2a_account_root: str,
        law_wide_effective_date: str, profile_root: str, policy_root: str,
        satisfied_observation_roots: list[str],
    ) -> str:
        return leaf_hash("fi.actual_enacted_fixed_date_plan.fixed_date_relation.v2", {
            "schema": "lawvm.fi.actual_enacted_fixed_date_relation.v2",
            "occurrence_id": occurrence_id, "replace_action_root": replace_action_root,
            "affecting_work_id": affecting_work_id, "affected_work_id": affected_work_id,
            "write_region": write_region.projection(), "source_member_order": source_member_order,
            "w2a_account_root": w2a_account_root, "law_wide_effective_date": law_wide_effective_date,
            "profile_root": profile_root, "policy_root": policy_root,
            "source_use_evidence_root": source_use_evidence_root,
            "satisfied_observation_roots": sorted(satisfied_observation_roots),
        })

    def projection(self) -> dict:
        return {
            "terminal": "included_fixed_date_occurrence",
            "occurrence_id": self.occurrence_id,
            "replace_action_root": self.replace_action_root,
            "affecting_work_id": self.affecting_work_id,
            "affected_work_id": self.affected_work_id,
            "write_region": self.write_region.projection(),
            "source_member_order": self.source_member_order,
            "source_use_evidence_root": self.source_use_evidence_root,
            "fixed_date_relation_root": self.fixed_date_relation_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedHistoryDomain:
    occurrence_id: str
    replace_action_root: str
    reason_code: FinlandActualEnactedFixedDateClosureReason
    witness_commitment_root: str

    def terminal_parameters(self) -> tuple[str, frozenset[FinlandActualEnactedFixedDateClosureReason]]:
        return (
            ("excluded_history_domain", _HISTORY_EXCLUDED_REASONS)
            if type(self) is ExcludedHistoryDomain
            else ("excluded_applicability", _APPLICABILITY_EXCLUDED_REASONS)
            if type(self) is ExcludedApplicability
            else ("unavailable_fixed_date_fact", _UNAVAILABLE_REASONS)
            if type(self) is UnavailableFixedDateFact
            else ("contradicted_fixed_date_fact", _CONTRADICTED_REASONS)
            if type(self) is ContradictedFixedDateFact
            else ("invalid_boundary_input", _INVALID_REASONS)
        )

    def __post_init__(self) -> None:
        FinlandActualEnactedFixedDateClosedInput.validate_non_positive(
            self, self.terminal_parameters()[1]
        )

    def projection(self) -> dict:
        return FinlandActualEnactedFixedDateClosedInput.non_positive_projection(
            self, self.terminal_parameters()[0]
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedApplicability(ExcludedHistoryDomain):
    pass


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnavailableFixedDateFact(ExcludedHistoryDomain):
    pass


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ContradictedFixedDateFact(ExcludedHistoryDomain):
    pass


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class InvalidBoundaryInput(ExcludedHistoryDomain):
    pass


type FinlandActualEnactedFixedDateOccurrenceTerminal = (
    IncludedFixedDateOccurrence
    | ExcludedHistoryDomain
    | ExcludedApplicability
    | UnavailableFixedDateFact
    | ContradictedFixedDateFact
    | InvalidBoundaryInput
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateOccurrenceRelation:
    terminal: FinlandActualEnactedFixedDateOccurrenceTerminal
    observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...]
    relation_root: str = field(init=False)

    def __post_init__(self) -> None:
        if (
            type(self.terminal) not in {
                IncludedFixedDateOccurrence,
                ExcludedHistoryDomain,
                ExcludedApplicability,
                UnavailableFixedDateFact,
                ContradictedFixedDateFact,
                InvalidBoundaryInput,
            }
            or type(self.observations) is not tuple
            or any(type(item) is not FinlandActualEnactedFixedDateClosureObservation for item in self.observations)
            or (keys := [(item.proposition.value, item.reason_code.value) for item in self.observations]) != sorted(keys)
            or len(self.observations) != len({item.proposition for item in self.observations})
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("relation terminal or observations are not canonical")
        object.__setattr__(self, "relation_root", leaf_hash(_RELATION_DOMAIN, self.projection()))

    def projection(self) -> dict:
        return {
            "schema": "lawvm.fi.actual_enacted_fixed_date_occurrence_relation.v4",
            "terminal": self.terminal.projection(),
            "observations": [item.projection() for item in self.observations],
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateInputCrosswalkRow:
    input_ref: str
    owner_kind: FinlandPlanInputOwnerKind
    owner_ref: str
    source_member_order: int | None

    def __post_init__(self) -> None:
        FinlandActualEnactedFixedDateClosedInput.require_root(self.input_ref)
        FinlandActualEnactedFixedDateClosedInput.require_root(self.owner_ref)
        if type(self.owner_kind) is not FinlandPlanInputOwnerKind or (
            self.source_member_order is not None
            and (type(self.source_member_order) is not int or self.source_member_order < 0)
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("crosswalk owner or source order is invalid")

    def sort_key(self) -> str:
        order = str(self.source_member_order) if self.source_member_order is not None else ""
        rank = {FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE: 0, FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER: 1, FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL: 2}[self.owner_kind]
        return f"{rank}:{'1' if self.source_member_order is None else '0'}:{len(order):020d}:{order}:{self.input_ref}:{self.owner_ref}"

    def projection(self) -> dict:
        return {
            "input_ref": self.input_ref,
            "owner_kind": self.owner_kind.value,
            "owner_ref": self.owner_ref,
            "source_member_order": self.source_member_order,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateClosureResidual:
    reason_code: FinlandActualEnactedFixedDateClosureReason
    witness_commitment_root: str

    def __post_init__(self) -> None:
        if self.reason_code not in {
            FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
            FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
            FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
            FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
        }:
            raise FinlandActualEnactedFixedDatePlanInvariantError("closure residual has no population-level owner")
        FinlandActualEnactedFixedDateClosedInput.require_root(
            self.witness_commitment_root
        )

    def projection(self) -> dict:
        return {
            "reason_code": self.reason_code.value,
            "witness_commitment_root": self.witness_commitment_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateClosedInput:
    closure_producer_id: str
    w2a_binding: FinlandActualEnactedFixedDateW2ABinding
    profile_id: str
    profile_root: str = field(init=False)
    policy_root: str = field(init=False)
    law_wide_effective_date: str | None
    fact_population_root: str
    population_observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...]
    relations: tuple[FinlandActualEnactedFixedDateOccurrenceRelation, ...]
    input_crosswalk: tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...]
    residuals: tuple[FinlandActualEnactedFixedDateClosureResidual, ...]
    event_population_root: str = field(init=False)
    migration_population_root: str = field(init=False)
    committed_contribution_population_root: str = field(init=False)
    whole_work_programme: FinlandPlanComputationStatus
    base_origin: FinlandPlanComputationStatus
    closed_input_root: str = field(init=False)

    @staticmethod
    def terminal_identity(
        terminal: IncludedFixedDateOccurrence | ExcludedHistoryDomain | ExcludedApplicability | UnavailableFixedDateFact | ContradictedFixedDateFact | InvalidBoundaryInput,
    ) -> tuple[str, str]:
        return terminal.occurrence_id, terminal.replace_action_root

    @staticmethod
    def require_root(value: str) -> None:
        if (
            type(value) is not str
            or len(value) != 71
            or not value.startswith("sha256:")
            or any(character not in "0123456789abcdef" for character in value[7:])
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed root must be an exact sha256 digest")

    @staticmethod
    def require_text(value: str, maximum: int = 400) -> None:
        if type(value) is not str or not value or value != value.strip() or len(value) > maximum:
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed text must be bounded, exact, and non-blank")

    @staticmethod
    def require_date(value: str) -> None:
        FinlandActualEnactedFixedDateClosedInput.require_text(value, 10)
        try:
            parsed = dt.date.fromisoformat(value)
        except ValueError as error:
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed date must be exact ISO text") from error
        if parsed.isoformat() != value:
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed date must be exact ISO text")

    @staticmethod
    def validate_non_positive(
        terminal: ExcludedHistoryDomain | ExcludedApplicability | UnavailableFixedDateFact | ContradictedFixedDateFact | InvalidBoundaryInput,
        reasons: frozenset[FinlandActualEnactedFixedDateClosureReason],
    ) -> None:
        FinlandActualEnactedFixedDateClosedInput.require_root(terminal.occurrence_id)
        FinlandActualEnactedFixedDateClosedInput.require_root(terminal.replace_action_root)
        if type(terminal.reason_code) is not FinlandActualEnactedFixedDateClosureReason:
            raise TypeError("non-positive terminal reason must be exactly typed")
        if terminal.reason_code not in reasons:
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "non-positive reason is outside its terminal subset"
            )
        FinlandActualEnactedFixedDateClosedInput.require_root(
            terminal.witness_commitment_root
        )

    @staticmethod
    def non_positive_projection(
        terminal: ExcludedHistoryDomain | ExcludedApplicability | UnavailableFixedDateFact | ContradictedFixedDateFact | InvalidBoundaryInput,
        label: str,
    ) -> dict:
        return {
            "terminal": label,
            "occurrence_id": terminal.occurrence_id,
            "replace_action_root": terminal.replace_action_root,
            "reason_code": terminal.reason_code.value,
            "witness_commitment_root": terminal.witness_commitment_root,
        }

    def __post_init__(self) -> None:
        self.require_text(self.closure_producer_id)
        if type(self.w2a_binding) is not FinlandActualEnactedFixedDateW2ABinding:
            raise TypeError("closed input W2A binding must be exactly typed")
        self.require_text(self.profile_id)
        self.require_root(self.fact_population_root)
        if self.law_wide_effective_date is not None:
            self.require_date(self.law_wide_effective_date)
        if (
            type(self.population_observations) is not tuple
            or any(type(item) is not FinlandActualEnactedFixedDateClosureObservation for item in self.population_observations)
            or type(self.relations) is not tuple
            or any(type(item) is not FinlandActualEnactedFixedDateOccurrenceRelation for item in self.relations)
            or type(self.input_crosswalk) is not tuple
            or any(type(item) is not FinlandActualEnactedFixedDateInputCrosswalkRow for item in self.input_crosswalk)
            or type(self.residuals) is not tuple
            or any(type(item) is not FinlandActualEnactedFixedDateClosureResidual for item in self.residuals)
        ):
            raise TypeError("closed populations must be exact tuples")
        population_keys = [item.proposition.value for item in self.population_observations]
        if population_keys != sorted(population_keys) or len(population_keys) != len(set(population_keys)):
            raise FinlandActualEnactedFixedDatePlanInvariantError("population observations are not proposition-canonical")
        roots_by_proposition = {item.proposition: item.evidence_commitment_root for item in self.population_observations}
        try:
            profile_root = roots_by_proposition[FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE]
            policy_root = roots_by_proposition[FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY]
        except KeyError as error:
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed input lacks a profile or policy commitment") from error
        object.__setattr__(self, "profile_root", profile_root)
        object.__setattr__(self, "policy_root", policy_root)
        empty_roots = (
            leaf_hash(_EMPTY_EVENT_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_events.v2", "count": 0}),
            leaf_hash(_EMPTY_MIGRATION_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_migrations.v2", "count": 0}),
            leaf_hash(_EMPTY_CONTRIBUTION_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_contributions.v2", "count": 0}),
        )
        for name, root in zip(("event_population_root", "migration_population_root", "committed_contribution_population_root"), empty_roots, strict=True):
            object.__setattr__(self, name, root)
        if [item.sort_key() for item in self.input_crosswalk] != sorted(
            item.sort_key() for item in self.input_crosswalk
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed crosswalk must be canonical")
        identities = [self.terminal_identity(item.terminal) for item in self.relations]
        if len(identities) != len(set(identities)):
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed relations must have unique identities")
        positive_rows = {
            (row.input_ref, row.owner_ref)
            for row in self.input_crosswalk
            if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
        }
        if positive_rows != set(identities):
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed relations and positive crosswalk disagree")
        expected_crosswalk = self.w2a_binding.input_member_total + self.w2a_binding.upstream_residual_terminal_total
        if (
            len(self.relations) != self.w2a_binding.positive_terminal_total
            or len(self.input_crosswalk) != expected_crosswalk
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                f"closed input does not conserve its W2A denominator: relations={len(self.relations)}/"
                f"{self.w2a_binding.positive_terminal_total}, crosswalk={len(self.input_crosswalk)}/{expected_crosswalk}"
            )
        for relation in self.relations:
            self.validate_relation_terminal(relation)
        if (
            self.whole_work_programme is not FinlandPlanComputationStatus.NOT_COMPUTED
            or self.base_origin is not FinlandPlanComputationStatus.NOT_COMPUTED
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("first profile requires noncomputed arms")
        object.__setattr__(
            self,
            "closed_input_root",
            leaf_hash(_CLOSED_INPUT_DOMAIN, self.projection()),
        )

    def validate_relation_terminal(
        self,
        relation: FinlandActualEnactedFixedDateOccurrenceRelation,
    ) -> None:
        observations = (*self.population_observations, *relation.observations)
        if len(observations) != len({item.proposition for item in observations}):
            raise FinlandActualEnactedFixedDatePlanInvariantError("population and relation observations overlap")
        winner = next(
            (
                item
                for reasons in (
                    _INVALID_REASONS,
                    _UNAVAILABLE_REASONS,
                    _CONTRADICTED_REASONS,
                    _HISTORY_EXCLUDED_REASONS,
                    _APPLICABILITY_EXCLUDED_REASONS,
                )
                for item in observations
                if item.reason_code in reasons
            ),
            None,
        )
        terminal = relation.terminal
        if winner is None:
            if type(terminal) is not IncludedFixedDateOccurrence:
                raise FinlandActualEnactedFixedDatePlanInvariantError(
                    "successful relation does not carry the included terminal"
                )
            if self.law_wide_effective_date is None or terminal.fixed_date_relation_root != terminal.commitment_root(
                occurrence_id=terminal.occurrence_id,
                replace_action_root=terminal.replace_action_root,
                affecting_work_id=terminal.affecting_work_id,
                affected_work_id=terminal.affected_work_id,
                write_region=terminal.write_region,
                source_member_order=terminal.source_member_order,
                source_use_evidence_root=terminal.source_use_evidence_root,
                w2a_account_root=self.w2a_binding.account_root,
                law_wide_effective_date=self.law_wide_effective_date or "",
                profile_root=self.profile_root,
                policy_root=self.policy_root,
                satisfied_observation_roots=[item.evidence_commitment_root for item in observations if item.reason_code in _SUCCESS_REASONS],
            ):
                raise FinlandActualEnactedFixedDatePlanInvariantError("included relation commitment is not closed over its inputs")
            return
        expected_type = (
            InvalidBoundaryInput
            if winner.reason_code in _INVALID_REASONS
            else UnavailableFixedDateFact
            if winner.reason_code in _UNAVAILABLE_REASONS
            else ContradictedFixedDateFact
            if winner.reason_code in _CONTRADICTED_REASONS
            else ExcludedHistoryDomain
            if winner.reason_code in _HISTORY_EXCLUDED_REASONS
            else ExcludedApplicability
        )
        if isinstance(terminal, IncludedFixedDateOccurrence):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "non-positive precedence selected an included terminal"
            )
        terminal_reason, terminal_root = terminal.reason_code, terminal.witness_commitment_root
        if type(terminal) is not expected_type or terminal_reason is not winner.reason_code or terminal_root != winner.evidence_commitment_root:
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "relation terminal disagrees with proposition precedence"
            )

    def projection(self) -> dict:
        return {
            "schema": "lawvm.fi.actual_enacted_fixed_date_closed_input.v3",
            "closure_producer_id": self.closure_producer_id,
            "w2a_binding": self.w2a_binding.projection(),
            "profile_id": self.profile_id,
            "profile_root": self.profile_root,
            "policy_root": self.policy_root,
            "law_wide_effective_date": self.law_wide_effective_date,
            "fact_population_root": self.fact_population_root,
            "population_observations": [item.projection() for item in self.population_observations],
            "relations": [
                {**item.projection(), "relation_root": item.relation_root}
                for item in self.relations
            ],
            "input_crosswalk": [item.projection() for item in self.input_crosswalk],
            "residuals": [item.projection() for item in self.residuals],
            "event_population_root": self.event_population_root,
            "migration_population_root": self.migration_population_root,
            "committed_contribution_population_root": self.committed_contribution_population_root,
            "whole_work_programme": self.whole_work_programme.value,
            "base_origin": self.base_origin.value,
        }

    def assert_integrity(self) -> None:
        if (
            leaf_hash(_CLOSED_INPUT_DOMAIN, self.projection()) != self.closed_input_root
            or any(leaf_hash(_RELATION_DOMAIN, relation.projection()) != relation.relation_root for relation in self.relations)
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "closed input commitment changed after closure"
            )

    def build_plan(self) -> FinlandActualEnactedFixedDatePlan:
        included = tuple(
            relation.terminal
            for relation in self.relations
            if type(relation.terminal) is IncludedFixedDateOccurrence
        )
        if included and self.law_wide_effective_date is None:
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "included membership lacks the law-wide date"
            )
        members = tuple(
            FinlandActualEnactedFixedDatePlanMember.from_terminal(
                terminal,
                self.law_wide_effective_date,
            )
            for terminal in included
            if self.law_wide_effective_date is not None
        )
        membership_root = leaf_hash(
            _MEMBERSHIP_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_membership.v2",
                "member_refs": sorted(member.member_ref for member in members),
            },
        )
        serialization_root = leaf_hash(
            _SERIALIZATION_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_serialization.v1",
                "member_refs": [member.member_ref for member in members],
            },
        )
        waves = (
            (
                FinlandActualEnactedFixedDateWave(
                    member_refs=tuple(member.member_ref for member in members),
                    effective_dates=(self.law_wide_effective_date,),
                ),
            )
            if members and self.law_wide_effective_date is not None
            else ()
        )
        wave_root = leaf_hash(
            _WAVE_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_waves.v2",
                "waves": [wave.projection() for wave in waves],
            },
        )
        value_projection: dict[str, JsonValue] = {
            "schema": "lawvm.fi.actual_enacted_fixed_date_plan_value.v2",
            "profile_id": self.profile_id,
            "profile_root": self.profile_root,
            "policy_root": self.policy_root,
            "members": [member.projection() for member in members],
            "membership_root": membership_root,
            "serialization_root": serialization_root,
            "waves": [wave.projection() for wave in waves],
            "wave_root": wave_root,
        }
        return FinlandActualEnactedFixedDatePlan(
            profile_id=self.profile_id,
            profile_root=self.profile_root,
            policy_root=self.policy_root,
            members=members,
            waves=waves,
            membership_root=membership_root,
            serialization_root=serialization_root,
            wave_root=wave_root,
            plan_value_root=leaf_hash(_PLAN_VALUE_DOMAIN, value_projection),
        )

    def result_reason(self) -> FinlandActualEnactedFixedDatePlanResultReason:
        terminal_types = {type(relation.terminal) for relation in self.relations}
        return (
            FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED
            if ContradictedFixedDateFact in terminal_types
            else FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE
            if UnavailableFixedDateFact in terminal_types or InvalidBoundaryInput in terminal_types or self.residuals
            else FinlandActualEnactedFixedDatePlanResultReason.PRODUCED
        )

    def coverage(
        self,
        plan: FinlandActualEnactedFixedDatePlan,
    ) -> FinlandActualEnactedFixedDatePlanCoverage:
        terminal_types = tuple(type(relation.terminal) for relation in self.relations)
        return FinlandActualEnactedFixedDatePlanCoverage(
            w2a_input_member_total=self.w2a_binding.input_member_total,
            w2a_positive_total=self.w2a_binding.positive_terminal_total,
            w2a_non_positive_total=self.w2a_binding.non_positive_terminal_total,
            w2a_upstream_residual_total=self.w2a_binding.upstream_residual_terminal_total,
            included_total=terminal_types.count(IncludedFixedDateOccurrence),
            history_excluded_total=terminal_types.count(ExcludedHistoryDomain),
            applicability_excluded_total=terminal_types.count(ExcludedApplicability),
            unavailable_total=terminal_types.count(UnavailableFixedDateFact),
            contradicted_total=terminal_types.count(ContradictedFixedDateFact),
            invalid_total=terminal_types.count(InvalidBoundaryInput),
            closure_residual_total=len(self.residuals),
            planned_member_total=len(plan.members),
            wave_total=len(plan.waves),
        )

    def build_account(
        self,
        plan: FinlandActualEnactedFixedDatePlan,
        reason: FinlandActualEnactedFixedDatePlanResultReason,
    ) -> FinlandActualEnactedFixedDatePlanAccount:
        coverage, relation_root, plan_root = (
            self.coverage(plan),
            leaf_hash(
                _RELATION_DOMAIN + ".population.v1",
                {
                    "schema": "lawvm.fi.actual_enacted_fixed_date_relation_population.v1",
                    "relation_roots": [item.relation_root for item in self.relations],
                    "residuals": [item.projection() for item in self.residuals],
                },
            ),
            plan.plan_value_root
            if reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED
            else None,
        )
        projection: dict[str, JsonValue] = {
            "schema": "lawvm.fi.actual_enacted_fixed_date_plan_account.v3",
            "producer_id": _PLAN_PRODUCER_ID,
            "result_reason": reason.value,
            "closed_input_root": self.closed_input_root,
            "relation_account_root": relation_root,
            "plan_value_root": plan_root,
            "coverage": coverage.projection(),
            "relation_roots": [item.relation_root for item in self.relations],
            "input_crosswalk": [item.projection() for item in self.input_crosswalk],
            "residuals": [item.projection() for item in self.residuals],
            "event_population_root": self.event_population_root,
            "migration_population_root": self.migration_population_root,
            "committed_contribution_population_root": self.committed_contribution_population_root,
            "whole_work_programme": self.whole_work_programme.value,
            "base_origin": self.base_origin.value,
        }
        return FinlandActualEnactedFixedDatePlanAccount(
            producer_id=_PLAN_PRODUCER_ID,
            result_reason=reason,
            closed_input_root=self.closed_input_root,
            relation_account_root=relation_root,
            plan_value_root=plan_root,
            coverage=coverage,
            relations=self.relations,
            input_crosswalk=self.input_crosswalk,
            residuals=self.residuals,
            event_population_root=self.event_population_root,
            migration_population_root=self.migration_population_root,
            committed_contribution_population_root=self.committed_contribution_population_root,
            whole_work_programme=self.whole_work_programme,
            base_origin=self.base_origin,
            account_root=leaf_hash(_PLAN_ACCOUNT_DOMAIN, projection),
        )

    def produce(self) -> FinlandActualEnactedFixedDatePlanResult:
        self.assert_integrity()
        plan = self.build_plan()
        reason = self.result_reason()
        account = self.build_account(plan, reason)
        return (
            PlanContradicted(account=account)
            if reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED
            else PlanUnavailable(account=account)
            if reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE
            else Produced(plan=plan, account=account)
        )


class FinlandActualEnactedFixedDatePlanResultReason(Enum):
    PRODUCED = "produced"
    CLOSED_INPUT_UNAVAILABLE = "closed_input_unavailable"
    CLOSED_INPUT_CONTRADICTED = "closed_input_contradicted"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanMember:
    member_ref: str
    occurrence_id: str
    replace_action_root: str
    affecting_work_id: str
    affected_work_id: str
    write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion
    source_member_order: int
    effective_date: str

    def __post_init__(self) -> None:
        for root in (self.member_ref, self.occurrence_id, self.replace_action_root):
            FinlandActualEnactedFixedDateClosedInput.require_root(root)
        FinlandActualEnactedFixedDateClosedInput.require_text(self.affecting_work_id)
        FinlandActualEnactedFixedDateClosedInput.require_text(self.affected_work_id)
        if (
            type(self.write_region) is not FinlandActualEnactedFixedDateWholeSectionWriteRegion
            or type(self.source_member_order) is not int
            or self.source_member_order < 0
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("plan member region or source order is invalid")
        FinlandActualEnactedFixedDateClosedInput.require_date(self.effective_date)

    @classmethod
    def from_terminal(
        cls,
        terminal: IncludedFixedDateOccurrence,
        effective_date: str,
    ) -> FinlandActualEnactedFixedDatePlanMember:
        return cls(
            member_ref=leaf_hash(_MEMBER_REF_DOMAIN, {
                "schema": "lawvm.fi.actual_enacted_fixed_date_member_ref.v3",
                "occurrence_id": terminal.occurrence_id,
                "replace_action_root": terminal.replace_action_root,
            }),
            occurrence_id=terminal.occurrence_id,
            replace_action_root=terminal.replace_action_root,
            affecting_work_id=terminal.affecting_work_id,
            affected_work_id=terminal.affected_work_id,
            write_region=terminal.write_region,
            source_member_order=terminal.source_member_order,
            effective_date=effective_date,
        )

    def projection(self) -> dict:
        return {
            "member_ref": self.member_ref,
            "occurrence_id": self.occurrence_id,
            "replace_action_root": self.replace_action_root,
            "affecting_work_id": self.affecting_work_id,
            "affected_work_id": self.affected_work_id,
            "write_region": self.write_region.projection(),
            "source_member_order": self.source_member_order,
            "effective_date": self.effective_date,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateWave:
    member_refs: tuple[str, ...]
    effective_dates: tuple[str, ...]

    def __post_init__(self) -> None:
        if (
            type(self.member_refs) is not tuple
            or not self.member_refs
            or type(self.effective_dates) is not tuple
            or len(self.effective_dates) != 1
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("a fixed-date wave requires exact members and one date")
        for value in self.member_refs:
            FinlandActualEnactedFixedDateClosedInput.require_root(value)
        FinlandActualEnactedFixedDateClosedInput.require_date(self.effective_dates[0])

    def projection(self) -> dict:
        return {
            "member_refs": list(self.member_refs),
            "effective_dates": list(self.effective_dates),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanCoverage:
    w2a_input_member_total: int
    w2a_positive_total: int
    w2a_non_positive_total: int
    w2a_upstream_residual_total: int
    included_total: int
    history_excluded_total: int
    applicability_excluded_total: int
    unavailable_total: int
    contradicted_total: int
    invalid_total: int
    closure_residual_total: int
    planned_member_total: int
    wave_total: int

    def __post_init__(self) -> None:
        if (
            any(type(value) is not int or value < 0 for value in self.projection().values())
            or self.w2a_positive_total != sum((self.included_total, self.history_excluded_total, self.applicability_excluded_total, self.unavailable_total, self.contradicted_total, self.invalid_total))
            or self.planned_member_total != self.included_total
            or self.wave_total not in {0, 1}
            or ((self.planned_member_total == 0) != (self.wave_total == 0))
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("plan coverage is not a conserved first-profile census")

    def projection(self) -> dict:
        return {
            "w2a_input_member_total": self.w2a_input_member_total,
            "w2a_positive_total": self.w2a_positive_total,
            "w2a_non_positive_total": self.w2a_non_positive_total,
            "w2a_upstream_residual_total": self.w2a_upstream_residual_total,
            "included_total": self.included_total,
            "history_excluded_total": self.history_excluded_total,
            "applicability_excluded_total": self.applicability_excluded_total,
            "unavailable_total": self.unavailable_total,
            "contradicted_total": self.contradicted_total,
            "invalid_total": self.invalid_total,
            "closure_residual_total": self.closure_residual_total,
            "planned_member_total": self.planned_member_total,
            "wave_total": self.wave_total,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlan:
    profile_id: str
    profile_root: str
    policy_root: str
    members: tuple[FinlandActualEnactedFixedDatePlanMember, ...]
    waves: tuple[FinlandActualEnactedFixedDateWave, ...]
    membership_root: str
    serialization_root: str
    wave_root: str
    plan_value_root: str

    def __post_init__(self) -> None:
        FinlandActualEnactedFixedDateClosedInput.require_text(self.profile_id)
        for root in (self.profile_root, self.policy_root, self.membership_root, self.serialization_root, self.wave_root, self.plan_value_root):
            FinlandActualEnactedFixedDateClosedInput.require_root(root)
        if (
            type(self.members) is not tuple
            or any(type(item) is not FinlandActualEnactedFixedDatePlanMember for item in self.members)
            or type(self.waves) is not tuple
            or any(type(item) is not FinlandActualEnactedFixedDateWave for item in self.waves)
            or (keys := [(item.source_member_order, item.occurrence_id, item.replace_action_root) for item in self.members]) != sorted(keys)
            or len(self.waves) != (1 if self.members else 0)
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError("plan populations, order, or wave cardinality are inconsistent")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanAccount:
    producer_id: str
    result_reason: FinlandActualEnactedFixedDatePlanResultReason
    closed_input_root: str
    relation_account_root: str
    plan_value_root: str | None
    coverage: FinlandActualEnactedFixedDatePlanCoverage
    relations: tuple[FinlandActualEnactedFixedDateOccurrenceRelation, ...]
    input_crosswalk: tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...]
    residuals: tuple[FinlandActualEnactedFixedDateClosureResidual, ...]
    event_population_root: str
    migration_population_root: str
    committed_contribution_population_root: str
    whole_work_programme: FinlandPlanComputationStatus
    base_origin: FinlandPlanComputationStatus
    account_root: str

    def __post_init__(self) -> None:
        FinlandActualEnactedFixedDateClosedInput.require_text(self.producer_id)
        if (
            type(self.result_reason) is not FinlandActualEnactedFixedDatePlanResultReason
            or type(self.coverage) is not FinlandActualEnactedFixedDatePlanCoverage
        ):
            raise TypeError("plan account reason and coverage must be exactly typed")
        for root in (
            self.closed_input_root,
            self.relation_account_root,
            self.event_population_root,
            self.migration_population_root,
            self.committed_contribution_population_root,
            self.account_root,
            *((self.plan_value_root,) if self.plan_value_root is not None else ()),
        ):
            FinlandActualEnactedFixedDateClosedInput.require_root(root)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Produced:
    plan: FinlandActualEnactedFixedDatePlan
    account: FinlandActualEnactedFixedDatePlanAccount


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlanUnavailable:
    account: FinlandActualEnactedFixedDatePlanAccount


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlanContradicted:
    account: FinlandActualEnactedFixedDatePlanAccount


type FinlandActualEnactedFixedDatePlanResult = Produced | PlanUnavailable | PlanContradicted


def produce_finland_actual_enacted_fixed_date_plan(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandActualEnactedFixedDatePlanResult:
    """Exact-check and dispatch the closed first-profile population."""

    if type(closed_input) is not FinlandActualEnactedFixedDateClosedInput:
        raise TypeError("planner requires the exact closed input")
    return closed_input.produce()
