"""Minimal decide-and-discard closure for Finland fixed-date planning.

Phase A is the sole reader of the checked W2A handoff and rich source/date
facts.  It commits one result for each applicable proposition and discards the
rich graph.  Phase B accepts only the closed population below and has no
replay, history, mutation, or serving authority.
"""

import datetime as dt
import hashlib
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from lawvm.core.timeline_results import (
        TimelineCheckedTransitionHistoryInputAccount,
    )
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeConsumption,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        SourceOwnedProgrammeClosure,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        SpanSupersessionRecord,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumption,
    )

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
    FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID,
    FixedEntryIntoForceAuthority,
    OwnLawProvisionScopedCommencement,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
    SameSentenceWholeActValidity,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
)
from lawvm.finland.metadata import (
    CommencementTemporalQualifier,
    WholeLawValidityParse,
)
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
    _PLAN_PROFILE_ID,
    _CLOSURE_PRODUCER_ID,
    _PLAN_PRODUCER_ID,
    _FI_SOURCE_LANE,
) = (
    "lawvm.fi.actual_enacted_fixed_date_plan.v1",
    "lawvm.finland.actual_enacted_fixed_date_closure.v3",
    "lawvm.finland.actual_enacted_fixed_date_plan_producer.v2",
    "finlex_farchive_cache",
)
(
    _FACT_POPULATION_DOMAIN,
    _FACT_COMMITMENT_DOMAIN,
    _SOURCE_FACT_DOMAIN,
    _DATE_FACT_DOMAIN,
    _FIXED_AUTHORITY_DOMAIN,
    _CROSS_ACT_DOMAIN,
    _CROSS_SOURCE_DOMAIN,
    _CROSS_ACT_RESIDUAL_DOMAIN,
    _W2A_BINDING_EVIDENCE_DOMAIN,
    _SOURCE_AVAILABILITY_EVIDENCE_DOMAIN,
    _SOURCE_DOMAIN_EVIDENCE_DOMAIN,
    _OCCURRENCE_PROFILE_EVIDENCE_DOMAIN,
    _PLAN_PROFILE_EVIDENCE_DOMAIN,
    _POLICY_EVIDENCE_DOMAIN,
    _QUALIFICATION_EVIDENCE_DOMAIN,
    _FIXED_AUTHORITY_EVIDENCE_DOMAIN,
    _SUBJECT_EVIDENCE_DOMAIN,
    _SOURCE_ROOT_EVIDENCE_DOMAIN,
    _LAW_DATE_EVIDENCE_DOMAIN,
    _FACT_JOIN_EVIDENCE_DOMAIN,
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
    _RELATION_DOMAIN,
    _CLOSED_INPUT_DOMAIN,
    _INPUT_CROSSWALK_DOMAIN,
    _MEMBER_REF_DOMAIN,
    _MEMBERSHIP_DOMAIN,
    _SERIALIZATION_DOMAIN,
    _WAVE_DOMAIN,
    _PLAN_VALUE_DOMAIN,
    _PLAN_ACCOUNT_DOMAIN,
    _EMPTY_EVENT_DOMAIN,
    _EMPTY_MIGRATION_DOMAIN,
    _EMPTY_CONTRIBUTION_DOMAIN,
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
    _W2A_BINDING_EVIDENCE_SCHEMA,
    _SOURCE_AVAILABILITY_EVIDENCE_SCHEMA,
    _SOURCE_DOMAIN_EVIDENCE_SCHEMA,
    _OCCURRENCE_PROFILE_EVIDENCE_SCHEMA,
    _PLAN_PROFILE_EVIDENCE_SCHEMA,
    _POLICY_EVIDENCE_SCHEMA,
    _QUALIFICATION_EVIDENCE_SCHEMA,
    _FIXED_AUTHORITY_EVIDENCE_SCHEMA,
    _SUBJECT_EVIDENCE_SCHEMA,
    _SOURCE_ROOT_EVIDENCE_SCHEMA,
    _LAW_DATE_EVIDENCE_SCHEMA,
    _FACT_JOIN_EVIDENCE_SCHEMA,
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
    return type(value) is str and len(value) == 71 and value.startswith("sha256:") and all(character in "0123456789abcdef" for character in value[7:])


def _text_digest(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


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
        return cls(occurrence_id=occurrence.occurrence.occurrence_id, replace_action_root=occurrence.occurrence.construction.replace_action_root, source_witness=source_witness, qualification=qualification)


# _FIXED_DATE_PHASE_A_SENTINEL


def _phase_a_exact[T](
    owner: object,
    field_name: str | None,
    exact_type: type[T],
    field_path: str,
    failures: list[str],
    *,
    allow_none: bool = False,
) -> T | None:
    if owner is None:
        if allow_none:
            return None
        failures.append(field_path)
        return None
    value = owner if field_name is None else object.__getattribute__(owner, field_name)
    if value is None and allow_none:
        return None
    if type(value) is not exact_type:
        failures.append(field_path)
        return None
    assert isinstance(value, exact_type)
    return value


def _phase_a_commit(domain: str, schema: str, values: dict[str, JsonValue]) -> str:
    return leaf_hash(domain, {"schema": schema, **values})


def _anchor_evidence(
    *,
    source_id: str | None,
    quote_hash: str | None,
    offset: int | None = None,
    length: int | None = None,
    witness_text: str | None,
    include_span: bool,
    failures: list[str],
    mismatch_path: str,
) -> dict[str, JsonValue]:
    if include_span:
        if witness_text is not None and (length != bytes.__len__(str.encode(witness_text, "utf-8")) or quote_hash != _text_digest(witness_text)):
            failures += [mismatch_path]
        return {
            "source_artifact_id": source_id,
            "byte_offset": offset,
            "byte_len": length,
            "quote_hash": quote_hash,
        }
    if witness_text is not None and quote_hash != _text_digest(witness_text):
        failures += [mismatch_path]
    return {"source_artifact_id": source_id, "quote_hash": quote_hash}


def _activation_evidence(
    activation_value: ActivationRule | None,
    *,
    failures: list[str],
) -> dict[str, JsonValue]:
    activation = _phase_a_exact(activation_value, None, ActivationRule, "date_fact.qualification.authority.activation_rule", failures)
    if activation is None:
        return {"kind": None, "effective_date": None, "raw_text_digest": None}
    kind, effective_date, raw_text = (
        _phase_a_exact(activation, 'kind', str, 'date_fact.qualification.authority.activation_rule.kind', failures),
        _phase_a_exact(activation, 'effective_date', str, 'date_fact.qualification.authority.activation_rule.effective_date', failures),
        _phase_a_exact(activation, 'raw_text', str, 'date_fact.qualification.authority.activation_rule.raw_text', failures),
    )
    return {
        "kind": kind,
        "effective_date": effective_date,
        "raw_text_digest": _text_digest(raw_text) if raw_text is not None else None,
    }


def _provision_scoped_commencement_evidence(
    companion_values: tuple[object, ...] | None,
    *,
    failures: list[str],
) -> list[dict[str, JsonValue]]:
    companions: list[dict[str, JsonValue]] = []
    if companion_values is None:
        return companions
    for index, companion_value in enumerate(companion_values):
        companion = _phase_a_exact(
            companion_value,
            None,
            OwnLawProvisionScopedCommencement,
            f"date_fact.qualification.authority.provision_scoped_commencements[{index}]",
            failures,
        )
        if companion is None:
            continue
        clause = _phase_a_exact(
            companion,
            "clause_text",
            str,
            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].clause_text",
            failures,
        )
        scope = _phase_a_exact(
            companion,
            "scope",
            MetaClauseScope,
            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].scope",
            failures,
        )
        qualifier = _phase_a_exact(
            companion,
            "temporal_qualifier",
            CommencementTemporalQualifier,
            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].temporal_qualifier",
            failures,
        )
        effective = _phase_a_exact(
            companion,
            "effective_date",
            date,
            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].effective_date",
            failures,
        )
        provision = _phase_a_exact(
            companion,
            "provision",
            LegalAddress,
            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision",
            failures,
        )
        provision_path = (
            _phase_a_exact(
                provision,
                "path",
                tuple,
                f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.path",
                failures,
            )
            if provision is not None
            else None
        )
        path_projection: list[list[str | None]] = []
        if provision_path is not None:
            for fact_index, segment_value in enumerate(provision_path):
                segment = _phase_a_exact(
                    segment_value,
                    None,
                    tuple,
                    f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.path[{fact_index}]",
                    failures,
                )
                if segment is None or len(segment) != 2:
                    failures += [
                        f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.path[{fact_index}].shape"
                    ]
                    continue
                segment_kind_value, segment_label_value = segment[0], segment[1]
                path_projection += [
                    [
                        _phase_a_exact(
                            segment_kind_value,
                            None,
                            str,
                            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.path[{fact_index}][0]",
                            failures,
                        ),
                        _phase_a_exact(
                            segment_label_value,
                            None,
                            str,
                            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.path[{fact_index}][1]",
                            failures,
                        ),
                    ]
                ]
        anchor = _phase_a_exact(
            companion,
            "source_anchor",
            SourceAnchor,
            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].source_anchor",
            failures,
        )
        provision_special = (
            _phase_a_exact(
                provision,
                "special",
                FacetKind,
                f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.special",
                failures,
                allow_none=True,
            )
            if provision is not None
            else None
        )
        companions += [
            {
                "source_locator": _phase_a_exact(
                    companion,
                    "source_locator",
                    str,
                    f"date_fact.qualification.authority.provision_scoped_commencements[{index}].source_locator",
                    failures,
                ),
                "surface_rule_id": _phase_a_exact(
                    companion,
                    "surface_rule_id",
                    str,
                    f"date_fact.qualification.authority.provision_scoped_commencements[{index}].surface_rule_id",
                    failures,
                ),
                "scope": (
                    _phase_a_exact(
                        scope,
                        "value",
                        str,
                        f"date_fact.qualification.authority.provision_scoped_commencements[{index}].scope.value",
                        failures,
                    )
                    if scope is not None
                    else None
                ),
                "target_statute_id": _phase_a_exact(
                    companion,
                    "target_statute_id",
                    str,
                    f"date_fact.qualification.authority.provision_scoped_commencements[{index}].target_statute_id",
                    failures,
                ),
                "provision_path": path_projection,
                "provision_ordinals": (
                    _phase_a_exact(
                        provision,
                        "ordinals",
                        tuple,
                        f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.ordinals",
                        failures,
                    )
                    if provision is not None
                    else None
                ),
                "provision_root": (
                    _phase_a_exact(
                        provision,
                        "root",
                        str,
                        f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.root",
                        failures,
                        allow_none=True,
                    )
                    if provision is not None
                    else None
                ),
                "provision_special": (
                    _phase_a_exact(
                        provision_special,
                        "value",
                        str,
                        f"date_fact.qualification.authority.provision_scoped_commencements[{index}].provision.special.value",
                        failures,
                    )
                    if provision_special is not None
                    else None
                ),
                "effective_date": date.isoformat(effective) if effective is not None else None,
                "temporal_qualifier": (
                    _phase_a_exact(
                        qualifier,
                        "value",
                        str,
                        f"date_fact.qualification.authority.provision_scoped_commencements[{index}].temporal_qualifier.value",
                        failures,
                    )
                    if qualifier is not None
                    else None
                ),
                "rule_id": _phase_a_exact(
                    companion,
                    "rule_id",
                    str,
                    f"date_fact.qualification.authority.provision_scoped_commencements[{index}].rule_id",
                    failures,
                ),
                "source_anchor": _anchor_evidence(
                    source_id=(
                        _phase_a_exact(
                            anchor,
                            "source_artifact_id",
                            str,
                            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].source_anchor.source_artifact_id",
                            failures,
                        )
                        if anchor is not None
                        else None
                    ),
                    quote_hash=(
                        _phase_a_exact(
                            anchor,
                            "quote_hash",
                            str,
                            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].source_anchor.quote_hash",
                            failures,
                        )
                        if anchor is not None
                        else None
                    ),
                    offset=(
                        _phase_a_exact(
                            anchor,
                            "byte_offset",
                            int,
                            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].source_anchor.byte_offset",
                            failures,
                        )
                        if anchor is not None
                        else None
                    ),
                    length=(
                        _phase_a_exact(
                            anchor,
                            "byte_len",
                            int,
                            f"date_fact.qualification.authority.provision_scoped_commencements[{index}].source_anchor.byte_len",
                            failures,
                        )
                        if anchor is not None
                        else None
                    ),
                    witness_text=clause,
                    include_span=True,
                    failures=failures,
                    mismatch_path=(
                        "date_fact.qualification.authority.provision_scoped_commencements"
                        f"[{index}].source_anchor.clause_anchor_coherence"
                    ),
                ),
            }
        ]
    return companions


def _same_sentence_whole_act_validity_evidence(
    companion_value: SameSentenceWholeActValidity | None,
    *,
    authority: FixedEntryIntoForceAuthority | None,
    failures: list[str],
) -> dict[str, JsonValue] | None:
    if companion_value is None:
        return None
    companion = _phase_a_exact(
        companion_value,
        None,
        SameSentenceWholeActValidity,
        "date_fact.qualification.same_sentence_whole_act_validity",
        failures,
    )
    if companion is None:
        return None
    sentence_text = _phase_a_exact(
        companion,
        "sentence_text",
        str,
        "date_fact.qualification.same_sentence_whole_act_validity.sentence_text",
        failures,
    )
    parse = _phase_a_exact(
        companion,
        "validity_parse",
        WholeLawValidityParse,
        "date_fact.qualification.same_sentence_whole_act_validity.validity_parse",
        failures,
    )
    anchor_value = _phase_a_exact(
        companion,
        "source_anchor",
        SourceAnchor,
        "date_fact.qualification.same_sentence_whole_act_validity.source_anchor",
        failures,
    )
    valid_until = (
        _phase_a_exact(
            parse,
            "valid_until",
            date,
            "date_fact.qualification.same_sentence_whole_act_validity.validity_parse.valid_until",
            failures,
            allow_none=True,
        )
        if parse is not None
        else None
    )
    effective_from = (
        _phase_a_exact(
            parse,
            "effective_from",
            date,
            "date_fact.qualification.same_sentence_whole_act_validity.validity_parse.effective_from",
            failures,
            allow_none=True,
        )
        if parse is not None
        else None
    )
    if authority is not None and effective_from is not None:
        authority_date = _phase_a_exact(
            authority,
            "effective_date",
            date,
            "date_fact.qualification.authority.effective_date",
            failures,
        )
        if (
            authority_date is not None
            and effective_from != authority_date
            and not failures
        ):
            failures += [
                "date_fact.qualification.same_sentence_whole_act_validity.effective_from.coherence"
            ]
    return {
        "rule_id": _phase_a_exact(
            companion,
            "rule_id",
            str,
            "date_fact.qualification.same_sentence_whole_act_validity.rule_id",
            failures,
        ),
        "sentence_text_digest": _text_digest(sentence_text)
        if sentence_text is not None
        else None,
        "valid_until": date.isoformat(valid_until)
        if isinstance(valid_until, date)
        else None,
        "effective_from": date.isoformat(effective_from)
        if isinstance(effective_from, date)
        else None,
        "source_anchor": _anchor_evidence(
            source_id=_phase_a_exact(
                anchor_value,
                "source_artifact_id",
                str,
                "date_fact.qualification.same_sentence_whole_act_validity.source_anchor.source_artifact_id",
                failures,
            )
            if anchor_value is not None
            else None,
            quote_hash=_phase_a_exact(
                anchor_value,
                "quote_hash",
                str,
                "date_fact.qualification.same_sentence_whole_act_validity.source_anchor.quote_hash",
                failures,
            )
            if anchor_value is not None
            else None,
            offset=_phase_a_exact(
                anchor_value,
                "byte_offset",
                int,
                "date_fact.qualification.same_sentence_whole_act_validity.source_anchor.byte_offset",
                failures,
            )
            if anchor_value is not None
            else None,
            length=_phase_a_exact(
                anchor_value,
                "byte_len",
                int,
                "date_fact.qualification.same_sentence_whole_act_validity.source_anchor.byte_len",
                failures,
            )
            if anchor_value is not None
            else None,
            witness_text=sentence_text,
            include_span=True,
            failures=failures,
            mismatch_path=(
                "date_fact.qualification.same_sentence_whole_act_validity."
                "source_anchor.clause_anchor_coherence"
            ),
        ),
    }


def _decide_fixed_authority(
    authority_value: FixedEntryIntoForceAuthority,
    *,
    failures: list[str],
) -> _PhaseAObservationState:
    authority = _phase_a_exact(authority_value, None, FixedEntryIntoForceAuthority, "date_fact.qualification.authority", failures)
    if authority is None:
        return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE, reason=FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT, domain=_FIXED_AUTHORITY_EVIDENCE_DOMAIN, schema=_FIXED_AUTHORITY_EVIDENCE_SCHEMA, values={'authority_evidence_root': None}, failures=failures)
    source_ref, source_locator, clause, surface_rule, scope, temporal_shape, effective_date, rule_id = (
        _phase_a_exact(authority, 'source_ref', str, 'date_fact.qualification.authority.source_ref', failures),
        _phase_a_exact(authority, 'source_locator', str, 'date_fact.qualification.authority.source_locator', failures),
        _phase_a_exact(authority, 'clause_text', str, 'date_fact.qualification.authority.clause_text', failures),
        _phase_a_exact(authority, 'surface_rule_id', str, 'date_fact.qualification.authority.surface_rule_id', failures),
        _phase_a_exact(authority, 'scope', MetaClauseScope, 'date_fact.qualification.authority.scope', failures),
        _phase_a_exact(authority, 'temporal_shape', MetaClauseTemporalShape, 'date_fact.qualification.authority.temporal_shape', failures),
        _phase_a_exact(authority, 'effective_date', date, 'date_fact.qualification.authority.effective_date', failures),
        _phase_a_exact(authority, 'rule_id', str, 'date_fact.qualification.authority.rule_id', failures),
    )
    activation_value = _phase_a_exact(authority, 'activation_rule', ActivationRule, 'date_fact.qualification.authority.activation_rule', failures)
    activation = _activation_evidence(activation_value, failures=failures)
    anchor_value = _phase_a_exact(authority, 'source_anchor', SourceAnchor, 'date_fact.qualification.authority.source_anchor', failures)
    anchor_subject = _phase_a_exact(anchor_value, 'source_artifact_id', str, 'date_fact.qualification.authority.source_anchor.source_artifact_id', failures) if anchor_value is not None else None
    anchor = _anchor_evidence(
        source_id=anchor_subject,
        quote_hash=_phase_a_exact(anchor_value, 'quote_hash', str, 'date_fact.qualification.authority.source_anchor.quote_hash', failures) if anchor_value is not None else None,
        offset=_phase_a_exact(anchor_value, 'byte_offset', int, 'date_fact.qualification.authority.source_anchor.byte_offset', failures) if anchor_value is not None else None,
        length=_phase_a_exact(anchor_value, 'byte_len', int, 'date_fact.qualification.authority.source_anchor.byte_len', failures) if anchor_value is not None else None,
        witness_text=clause,
        include_span=True,
        failures=failures,
        mismatch_path='date_fact.qualification.authority.source_anchor.clause_anchor_coherence',
    )
    exclusion_values = _phase_a_exact(authority, 'excluded_target_state_commencements', tuple, 'date_fact.qualification.authority.excluded_target_state_commencements', failures)
    exclusions: list[dict[str, JsonValue]] = []
    if exclusion_values is not None:
        for index, exclusion_value in enumerate(exclusion_values):
            exclusion = _phase_a_exact(exclusion_value, None, ExcludedTargetStateCommencement, f"date_fact.qualification.authority.excluded_target_state_commencements[{index}]", failures)
            if exclusion is None:
                continue
            exclusion_clause, exclusion_scope = (
                _phase_a_exact(exclusion, 'clause_text', str, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].clause_text', failures),
                _phase_a_exact(exclusion, 'scope', MetaClauseScope, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].scope', failures),
            )
            exclusion_anchor = _phase_a_exact(exclusion, 'source_anchor', SourceAnchor, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].source_anchor', failures)
            exclusions += [
                {
                    "source_locator": _phase_a_exact(exclusion, 'source_locator', str, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].source_locator', failures),
                    "surface_rule_id": _phase_a_exact(exclusion, 'surface_rule_id', str, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].surface_rule_id', failures),
                    "scope": _phase_a_exact(exclusion_scope, 'value', str, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].scope.value', failures) if exclusion_scope is not None else None,
                    "source_anchor": _anchor_evidence(
                        source_id=_phase_a_exact(exclusion_anchor, 'source_artifact_id', str, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].source_anchor.source_artifact_id', failures) if exclusion_anchor is not None else None,
                        quote_hash=_phase_a_exact(exclusion_anchor, 'quote_hash', str, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].source_anchor.quote_hash', failures) if exclusion_anchor is not None else None,
                        offset=_phase_a_exact(exclusion_anchor, 'byte_offset', int, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].source_anchor.byte_offset', failures) if exclusion_anchor is not None else None,
                        length=_phase_a_exact(exclusion_anchor, 'byte_len', int, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].source_anchor.byte_len', failures) if exclusion_anchor is not None else None,
                        witness_text=exclusion_clause,
                        include_span=True,
                        failures=failures,
                        mismatch_path=f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].source_anchor.clause_anchor_coherence',
                    ),
                    "rule_id": _phase_a_exact(exclusion, 'rule_id', str, f'date_fact.qualification.authority.excluded_target_state_commencements[{index}].rule_id', failures),
                }
            ]
    companion_values = _phase_a_exact(authority, 'provision_scoped_commencements', tuple, 'date_fact.qualification.authority.provision_scoped_commencements', failures)
    companions = _provision_scoped_commencement_evidence(companion_values, failures=failures)
    coherent = scope is MetaClauseScope.LAW_WIDE and temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE and clause is not None and activation["kind"] == "fixed_date" and activation["effective_date"] == (date.isoformat(effective_date) if effective_date is not None else None) and activation["raw_text_digest"] == _text_digest(clause)
    if not coherent and not failures:
        failures += ["date_fact.qualification.authority.activation_rule.coherence"]
    authority_root = _phase_a_commit(_FIXED_AUTHORITY_DOMAIN, 'lawvm.fi.actual_enacted_fixed_date.fixed_authority.v1', {'source_ref': source_ref, 'source_locator': source_locator, 'surface_rule_id': surface_rule, 'scope': _phase_a_exact(scope, 'value', str, 'date_fact.qualification.authority.scope.value', failures) if scope is not None else None, 'temporal_shape': _phase_a_exact(temporal_shape, 'value', str, 'date_fact.qualification.authority.temporal_shape.value', failures) if temporal_shape is not None else None, 'effective_date': date.isoformat(effective_date) if effective_date is not None else None, 'rule_id': rule_id, 'activation': activation, 'source_anchor': anchor, 'exclusions': exclusions, 'provision_scoped_commencements': companions, 'failed_field_paths': sorted(set(failures))})
    reason = FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT if coherent and source_ref == anchor_subject else FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_EVIDENCE_MISMATCH
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE, reason=reason, domain=_FIXED_AUTHORITY_EVIDENCE_DOMAIN, schema=_FIXED_AUTHORITY_EVIDENCE_SCHEMA, values={'authority_evidence_root': authority_root, 'source_ref': source_ref, 'effective_date': date.isoformat(effective_date) if effective_date is not None else None}, failures=failures)


def _cross_source_root(
    trigger_value: CrossSourceCommencementTrigger,
    *,
    failures: list[str],
) -> str:
    trigger = _phase_a_exact(trigger_value, None, CrossSourceCommencementTrigger, "date_fact.qualification.cross_source_commencement_trigger", failures)
    if trigger is None:
        values: dict[str, JsonValue] = {"trigger": None}
    else:
        effective_date = _phase_a_exact(trigger, 'effective_date', date, 'date_fact.qualification.cross_source_commencement_trigger.effective_date', failures)
        anchor_value = _phase_a_exact(trigger, 'source_anchor', SourceAnchor, 'date_fact.qualification.cross_source_commencement_trigger.source_anchor', failures)
        values = {
            "target_statute_id": _phase_a_exact(trigger, 'target_statute_id', str, 'date_fact.qualification.cross_source_commencement_trigger.target_statute_id', failures),
            "target_instrument_id": _phase_a_exact(trigger, 'target_instrument_id', str, 'date_fact.qualification.cross_source_commencement_trigger.target_instrument_id', failures),
            "trigger_source_ref": _phase_a_exact(trigger, 'trigger_source_ref', str, 'date_fact.qualification.cross_source_commencement_trigger.trigger_source_ref', failures),
            "trigger_source_provision_ref": _phase_a_exact(trigger, 'trigger_source_provision_ref', str, 'date_fact.qualification.cross_source_commencement_trigger.trigger_source_provision_ref', failures),
            "effective_date": date.isoformat(effective_date) if effective_date is not None else None,
            "rule_id": _phase_a_exact(trigger, 'rule_id', str, 'date_fact.qualification.cross_source_commencement_trigger.rule_id', failures),
            "source_anchor": _anchor_evidence(
                source_id=_phase_a_exact(anchor_value, 'source_artifact_id', str, 'date_fact.qualification.cross_source_commencement_trigger.source_anchor.source_artifact_id', failures) if anchor_value is not None else None,
                quote_hash=_phase_a_exact(anchor_value, 'quote_hash', str, 'date_fact.qualification.cross_source_commencement_trigger.source_anchor.quote_hash', failures) if anchor_value is not None else None,
                witness_text=None,
                include_span=False,
                failures=failures,
                mismatch_path='date_fact.qualification.cross_source_commencement_trigger.source_anchor.quote_anchor_coherence',
            ),
        }
    return _phase_a_commit(_CROSS_SOURCE_DOMAIN, 'lawvm.fi.actual_enacted_fixed_date.cross_source_trigger.v1', {**values, 'failed_field_paths': sorted(set(failures))})


def _cross_act_root(
    change_value: CrossActCommencementChange,
    *,
    failures: list[str],
) -> str:
    change = _phase_a_exact(change_value, None, CrossActCommencementChange, "date_fact.qualification.cross_act_commencement_change", failures)
    if change is None:
        values: dict[str, JsonValue] = {"change": None}
    else:
        default_date, exception_date, qualifier, target, schedule_clause, operative_verb_text, affected_href = (
            _phase_a_exact(change, 'default_effective_date', date, 'date_fact.qualification.cross_act_commencement_change.default_effective_date', failures),
            _phase_a_exact(change, 'exception_effective_date', date, 'date_fact.qualification.cross_act_commencement_change.exception_effective_date', failures),
            _phase_a_exact(change, 'exception_temporal_qualifier', CommencementTemporalQualifier, 'date_fact.qualification.cross_act_commencement_change.exception_temporal_qualifier', failures),
            _phase_a_exact(change, 'target_address', LegalAddress, 'date_fact.qualification.cross_act_commencement_change.target_address', failures),
            _phase_a_exact(change, 'schedule_clause_text', str, 'date_fact.qualification.cross_act_commencement_change.schedule_clause_text', failures),
            _phase_a_exact(change, 'operative_verb_text', str, 'date_fact.qualification.cross_act_commencement_change.operative_verb_text', failures),
            _phase_a_exact(change, 'affected_document_href', str, 'date_fact.qualification.cross_act_commencement_change.affected_document_href', failures),
        )
        target_root, target_path, target_ordinals, target_special = (
            (
                _phase_a_exact(target, 'root', str, 'date_fact.qualification.cross_act_commencement_change.target_address.root', failures, allow_none=True),
                _phase_a_exact(target, 'path', tuple, 'date_fact.qualification.cross_act_commencement_change.target_address.path', failures),
                _phase_a_exact(target, 'ordinals', tuple, 'date_fact.qualification.cross_act_commencement_change.target_address.ordinals', failures),
                _phase_a_exact(target, 'special', FacetKind, 'date_fact.qualification.cross_act_commencement_change.target_address.special', failures, allow_none=True),
            )
            if target is not None
            else (None, None, None, None)
        )
        path_projection = []
        if target_path is not None:
            for index, segment_value in enumerate(target_path):
                segment = _phase_a_exact(segment_value, None, tuple, f'date_fact.qualification.cross_act_commencement_change.target_address.path[{index}]', failures)
                if segment is None or len(segment) != 2:
                    failures += [f"date_fact.qualification.cross_act_commencement_change.target_address.path[{index}].shape"]
                    continue
                segment_kind_value, segment_label_value = segment[0], segment[1]
                kind, label = (
                    _phase_a_exact(segment_kind_value, None, str, f'date_fact.qualification.cross_act_commencement_change.target_address.path[{index}][0]', failures),
                    _phase_a_exact(segment_label_value, None, str, f'date_fact.qualification.cross_act_commencement_change.target_address.path[{index}][1]', failures),
                )
                path_projection += [[kind, label]]
        ordinal_projection = []
        if target_ordinals is not None:
            for index, pair_value in enumerate(target_ordinals):
                pair = _phase_a_exact(pair_value, None, tuple, f'date_fact.qualification.cross_act_commencement_change.target_address.ordinals[{index}]', failures)
                if pair is None or len(pair) != 2:
                    failures += [f"date_fact.qualification.cross_act_commencement_change.target_address.ordinals[{index}].shape"]
                    continue
                ordinal_first, ordinal_second = pair[0], pair[1]
                ordinal_projection += [
                    [
                        _phase_a_exact(ordinal_first, None, int, f'date_fact.qualification.cross_act_commencement_change.target_address.ordinals[{index}][0]', failures),
                        _phase_a_exact(ordinal_second, None, int, f'date_fact.qualification.cross_act_commencement_change.target_address.ordinals[{index}][1]', failures),
                    ]
                ]
        schedule_anchor = _phase_a_exact(change, 'source_anchor', SourceAnchor, 'date_fact.qualification.cross_act_commencement_change.source_anchor', failures)
        operative_anchor = _phase_a_exact(change, 'operative_source_anchor', SourceAnchor, 'date_fact.qualification.cross_act_commencement_change.operative_source_anchor', failures)
        affected_anchor = _phase_a_exact(change, 'affected_document_source_anchor', SourceAnchor, 'date_fact.qualification.cross_act_commencement_change.affected_document_source_anchor', failures)
        values = {
            "source_ref": _phase_a_exact(change, 'source_ref', str, 'date_fact.qualification.cross_act_commencement_change.source_ref', failures),
            "target_statute": _phase_a_exact(change, 'target_statute', str, 'date_fact.qualification.cross_act_commencement_change.target_statute', failures),
            "default_effective_date": date.isoformat(default_date) if default_date is not None else None,
            "target_address": (
                {
                    "root": target_root,
                    "path": path_projection,
                    "ordinals": ordinal_projection,
                    "special": _phase_a_exact(target_special, 'value', str, 'date_fact.qualification.cross_act_commencement_change.target_address.special', failures) if target_special is not None else None,
                }
                if target is not None
                else None
            ),
            "exception_effective_date": date.isoformat(exception_date) if exception_date is not None else None,
            "exception_temporal_qualifier": _phase_a_exact(qualifier, 'value', str, 'date_fact.qualification.cross_act_commencement_change.exception_temporal_qualifier', failures) if qualifier is not None else None,
            "rule_id": _phase_a_exact(change, 'rule_id', str, 'date_fact.qualification.cross_act_commencement_change.rule_id', failures),
            "schedule_anchor": _anchor_evidence(
                source_id=_phase_a_exact(schedule_anchor, 'source_artifact_id', str, 'date_fact.qualification.cross_act_commencement_change.source_anchor.source_artifact_id', failures) if schedule_anchor is not None else None,
                quote_hash=_phase_a_exact(schedule_anchor, 'quote_hash', str, 'date_fact.qualification.cross_act_commencement_change.source_anchor.quote_hash', failures) if schedule_anchor is not None else None,
                witness_text=schedule_clause,
                include_span=False,
                failures=failures,
                mismatch_path='date_fact.qualification.cross_act_commencement_change.source_anchor.quote_anchor_coherence',
            ),
            "operative_anchor": _anchor_evidence(
                source_id=_phase_a_exact(operative_anchor, 'source_artifact_id', str, 'date_fact.qualification.cross_act_commencement_change.operative_source_anchor.source_artifact_id', failures) if operative_anchor is not None else None,
                quote_hash=_phase_a_exact(operative_anchor, 'quote_hash', str, 'date_fact.qualification.cross_act_commencement_change.operative_source_anchor.quote_hash', failures) if operative_anchor is not None else None,
                witness_text=operative_verb_text,
                include_span=False,
                failures=failures,
                mismatch_path='date_fact.qualification.cross_act_commencement_change.operative_source_anchor.quote_anchor_coherence',
            ),
            "affected_document_anchor": _anchor_evidence(
                source_id=_phase_a_exact(affected_anchor, 'source_artifact_id', str, 'date_fact.qualification.cross_act_commencement_change.affected_document_source_anchor.source_artifact_id', failures) if affected_anchor is not None else None,
                quote_hash=_phase_a_exact(affected_anchor, 'quote_hash', str, 'date_fact.qualification.cross_act_commencement_change.affected_document_source_anchor.quote_hash', failures) if affected_anchor is not None else None,
                witness_text=affected_href,
                include_span=False,
                failures=failures,
                mismatch_path='date_fact.qualification.cross_act_commencement_change.affected_document_source_anchor.quote_anchor_coherence',
            ),
        }
    return _phase_a_commit(_CROSS_ACT_DOMAIN, 'lawvm.fi.actual_enacted_fixed_date.cross_act_change.v1', {**values, 'failed_field_paths': sorted(set(failures))})


def _cross_act_residual_root(
    residual_value: CrossActCommencementResidual,
    *,
    failures: list[str],
) -> str:
    residual = _phase_a_exact(residual_value, None, CrossActCommencementResidual, "date_fact.qualification.cross_act_commencement_residual", failures)
    if residual is None:
        values: dict[str, JsonValue] = {"residual": None}
    else:
        snippet = _phase_a_exact(residual, 'clause_snippet', str, 'date_fact.qualification.cross_act_commencement_residual.clause_snippet', failures)
        values = {
            "source_ref": _phase_a_exact(residual, 'source_ref', str, 'date_fact.qualification.cross_act_commencement_residual.source_ref', failures),
            "reason_code": _phase_a_exact(residual, 'reason_code', str, 'date_fact.qualification.cross_act_commencement_residual.reason_code', failures),
            "source_locator": _phase_a_exact(residual, 'source_locator', str, 'date_fact.qualification.cross_act_commencement_residual.source_locator', failures),
            "clause_snippet_digest": _text_digest(snippet) if snippet is not None else None,
        }
    return _phase_a_commit(_CROSS_ACT_RESIDUAL_DOMAIN, 'lawvm.fi.actual_enacted_fixed_date.cross_act_residual.v1', {**values, 'failed_field_paths': sorted(set(failures))})


def _source_subject_candidates(
    source_value: FiSourceWitnessProjection | None,
) -> tuple[dict[str, JsonValue], tuple[str, ...]]:
    failures: list[str] = []
    source = _phase_a_exact(source_value, None, FiSourceWitnessProjection, 'date_fact.source_witness', failures) if source_value is not None else None
    record = _phase_a_exact(source, 'record', SourceWitnessRecord, 'date_fact.source_witness.record', failures, allow_none=True) if source is not None else None
    source_record, unit = (
        (
            _phase_a_exact(record, 'source_record', SourceRecord, 'date_fact.source_witness.record.source_record', failures),
            _phase_a_exact(record, 'source_unit', SourceUnit, 'date_fact.source_witness.record.source_unit', failures),
        )
        if record is not None
        else (None, None)
    )
    locator = (
        _phase_a_exact(unit, 'source_locator', SourceLocatorRef, 'date_fact.source_witness.record.source_unit.source_locator', failures)
        if unit is not None
        else None
    )
    values: dict[str, JsonValue] = {
        "source_projection_statute": _phase_a_exact(source, 'source_statute', str, 'date_fact.source_witness.source_statute', failures) if source is not None else None,
        "source_record_logical_key": _phase_a_exact(source_record, 'logical_key', str, 'date_fact.source_witness.record.source_record.logical_key', failures) if source_record is not None else None,
        "source_unit_work_id": _phase_a_exact(unit, 'work_id', str, 'date_fact.source_witness.record.source_unit.work_id', failures) if unit is not None else None,
        "source_locator_source_id": _phase_a_exact(locator, 'source_id', str, 'date_fact.source_witness.record.source_unit.source_locator.source_id', failures) if locator is not None else None,
    }
    return values, tuple(sorted(set(failures)))


def _promotion_residual_ids(
    residual_values: tuple[PromotionResidual, ...] | None,
    *,
    record_level: bool,
    failures: list[str],
) -> list[str]:
    identifiers: list[str] = []
    if residual_values is not None:
        for index, residual_value in enumerate(residual_values):
            if record_level:
                residual = _phase_a_exact(residual_value, None, PromotionResidual, f'date_fact.source_witness.record.residuals[{index}]', failures)
                identifier = _phase_a_exact(residual, 'residual_id', str, f'date_fact.source_witness.record.residuals[{index}].residual_id', failures) if residual is not None else None
            else:
                residual = _phase_a_exact(residual_value, None, PromotionResidual, f'date_fact.source_witness.residuals[{index}]', failures)
                identifier = _phase_a_exact(residual, 'residual_id', str, f'date_fact.source_witness.residuals[{index}].residual_id', failures) if residual is not None else None
            if identifier is not None:
                identifiers += [identifier]
    return sorted(identifiers)


def _authority_subject_date(
    qualification_value: FixedEntryIntoForceQualification | None,
) -> tuple[dict[str, JsonValue], tuple[str, ...]]:
    failures: list[str] = []
    qualification = _phase_a_exact(qualification_value, None, FixedEntryIntoForceQualification, 'date_fact.qualification', failures) if qualification_value is not None else None
    subject: str | None = None
    effective_date: dt.date | None = None
    if qualification is not None:
        change, trigger, residual, authority = (
            _phase_a_exact(qualification, 'cross_act_commencement_change', CrossActCommencementChange, 'date_fact.qualification.cross_act_commencement_change', failures, allow_none=True),
            _phase_a_exact(qualification, 'cross_source_commencement_trigger', CrossSourceCommencementTrigger, 'date_fact.qualification.cross_source_commencement_trigger', failures, allow_none=True),
            _phase_a_exact(qualification, 'cross_act_commencement_residual', CrossActCommencementResidual, 'date_fact.qualification.cross_act_commencement_residual', failures, allow_none=True),
            _phase_a_exact(qualification, 'authority', FixedEntryIntoForceAuthority, 'date_fact.qualification.authority', failures, allow_none=True),
        )
        if change is not None:
            subject, effective_date = (
                _phase_a_exact(change, 'source_ref', str, 'date_fact.qualification.cross_act_commencement_change.source_ref', failures),
                _phase_a_exact(change, 'exception_effective_date', date, 'date_fact.qualification.cross_act_commencement_change.exception_effective_date', failures),
            )
        elif trigger is not None:
            subject, effective_date = (
                _phase_a_exact(trigger, 'target_statute_id', str, 'date_fact.qualification.cross_source_commencement_trigger.target_statute_id', failures),
                _phase_a_exact(trigger, 'effective_date', date, 'date_fact.qualification.cross_source_commencement_trigger.effective_date', failures),
            )
        elif residual is not None:
            subject = _phase_a_exact(residual, 'source_ref', str, 'date_fact.qualification.cross_act_commencement_residual.source_ref', failures)
        elif authority is not None:
            subject, effective_date = (
                _phase_a_exact(authority, 'source_ref', str, 'date_fact.qualification.authority.source_ref', failures),
                _phase_a_exact(authority, 'effective_date', date, 'date_fact.qualification.authority.effective_date', failures),
            )
    return {
        "authority_subject": subject,
        "authority_date": date.isoformat(effective_date) if effective_date is not None else None,
    }, tuple(sorted(set(failures)))


def _declared_fact_population_root(facts: tuple[object, ...]) -> str:
    projections = [_phase_a_fact_decision(fact)["projection"] for fact in facts]
    return leaf_hash(_FACT_POPULATION_DOMAIN, {'schema': 'lawvm.fi.actual_enacted_fixed_date_boundary_facts.v3', 'facts': sorted(projections, key=canonical_json_bytes)})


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


class _FinlandActualEnactedFixedDatePhaseAPositive(TypedDict):
    occurrence_id: str
    replace_action_root: str
    affecting_work_id: str | None
    affected_work_id: str | None
    write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion | None
    source_member_order: int | None
    source_use_evidence_root: str | None
    occurrence_profile_observation: _PhaseAObservationState


class _FinlandActualEnactedFixedDatePhaseAFactDecision(TypedDict):
    occurrence_id: str | None
    replace_action_root: str | None
    projection: dict[str, JsonValue]
    source_use_evidence_root: str | None
    observations: tuple[_PhaseAObservationState, ...]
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
    SOURCE_AVAILABILITY_WRONG_BOUNDARY_SPECIES = "source_availability_wrong_boundary_species"
    SOURCE_DOMAIN_WRONG_BOUNDARY_SPECIES = "source_domain_wrong_boundary_species"
    OCCURRENCE_PROFILE_WRONG_BOUNDARY_SPECIES = "occurrence_profile_wrong_boundary_species"
    PLAN_PROFILE_WRONG_BOUNDARY_SPECIES = "plan_profile_wrong_boundary_species"
    POLICY_WRONG_BOUNDARY_SPECIES = "policy_wrong_boundary_species"
    QUALIFICATION_WRONG_BOUNDARY_SPECIES = "qualification_wrong_boundary_species"
    FIXED_AUTHORITY_WRONG_BOUNDARY_SPECIES = "fixed_authority_wrong_boundary_species"
    LAW_WIDE_DATE_WRONG_BOUNDARY_SPECIES = "law_wide_date_wrong_boundary_species"
    FACT_JOIN_WRONG_BOUNDARY_SPECIES = "fact_join_wrong_boundary_species"
    FACT_POPULATION_WRONG_BOUNDARY_SPECIES = "fact_population_wrong_boundary_species"
    STALE_W2A_BINDING = "stale_w2a_binding"
    STALE_FACT_POPULATION_ROOT = "stale_fact_population_root"
    DUPLICATE_FACT = "duplicate_fact"
    EXTRA_FACT = "extra_fact"
    MISSING_FACT = "missing_fact"
    SOURCE_PROJECTION_ABSENT = "source_projection_absent"
    SOURCE_RECORD_ABSENT = "source_record_absent"
    SOURCE_WITNESS_BLOCKED = "source_witness_blocked"
    SOURCE_AVAILABILITY_NOT_EVALUATED = "source_availability_not_evaluated"
    SOURCE_DOMAIN_NOT_EVALUATED = "source_domain_not_evaluated"
    OCCURRENCE_PROFILE_NOT_EVALUATED = "occurrence_profile_not_evaluated"
    QUALIFICATION_NOT_EVALUATED = "qualification_not_evaluated"
    FIXED_AUTHORITY_NOT_EVALUATED = "fixed_authority_not_evaluated"
    SUBJECT_AGREEMENT_NOT_EVALUATED = "subject_agreement_not_evaluated"
    SOURCE_USE_ROOT_NOT_EVALUATED = "source_use_root_not_evaluated"
    LAW_WIDE_DATE_NOT_EVALUATED = "law_wide_date_not_evaluated"
    FIXED_AUTHORITY_ABSENT = "fixed_authority_absent"
    QUALIFICATION_ABSENT = "qualification_absent"
    POLICY_UNAVAILABLE = "policy_unavailable"
    SOURCE_EVIDENCE_DISAGREEMENT = "source_evidence_disagreement"
    QUALIFICATION_EVIDENCE_MISMATCH = "qualification_evidence_mismatch"
    FIXED_AUTHORITY_EVIDENCE_MISMATCH = "fixed_authority_evidence_mismatch"
    SOURCE_SUBJECT_DISAGREEMENT = "source_subject_disagreement"
    QUALIFICATION_UNRESOLVED = "qualification_unresolved"
    LAW_WIDE_FIXED_DATE_UNAVAILABLE = "law_wide_fixed_date_unavailable"
    LAW_WIDE_FIXED_DATE_DISAGREEMENT = "law_wide_fixed_date_disagreement"
    SOURCE_DOMAIN_EXCLUDED = "source_domain_excluded"
    OCCURRENCE_PROFILE_EXCLUDED = "occurrence_profile_excluded"
    PLAN_PROFILE_EXCLUDED = "plan_profile_excluded"
    TEMPORAL_FAMILY_EXCLUDED = "temporal_family_excluded"
    POLICY_EXCLUDED = "policy_excluded"


class FinlandPlanInputOwnerKind(Enum):
    POSITIVE_OCCURRENCE = "positive_occurrence"
    NON_POSITIVE_MEMBER = "non_positive_member"
    UPSTREAM_RESIDUAL = "upstream_residual"
    UNREADABLE_NON_POSITIVE_MEMBER_SLOT = "unreadable_non_positive_member_slot"
    UNREADABLE_UPSTREAM_RESIDUAL_SLOT = "unreadable_upstream_residual_slot"


class FinlandPlanComputationStatus(Enum):
    NOT_COMPUTED = "not_computed"


class FinlandActualEnactedFixedDatePlanInvariantError(RuntimeError):
    """A closed plan carrier violates its constructor-owned algebra."""


class FinlandActualEnactedFixedDateClosureAdmissionError(RuntimeError):
    reason_code = FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
    field_path = "checked_handoff"
    expected_owner = "FinlandCheckedCompiledExactSectionReplace"


_REASONS_BY_PROPOSITION = {
    FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING: frozenset({FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT, FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING, FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES}),
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: frozenset({FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE, FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT, FinlandActualEnactedFixedDateClosureReason.SOURCE_RECORD_ABSENT, FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED, FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_WRONG_BOUNDARY_SPECIES, FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_NOT_EVALUATED}),
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: frozenset({FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_ADMITTED, FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED, FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_WRONG_BOUNDARY_SPECIES, FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED}),
    FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: frozenset({FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_ADMITTED, FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED, FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_WRONG_BOUNDARY_SPECIES, FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_NOT_EVALUATED}),
    FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE: frozenset({FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_ADMITTED, FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_EXCLUDED, FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_WRONG_BOUNDARY_SPECIES}),
    FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY: frozenset({FinlandActualEnactedFixedDateClosureReason.POLICY_ADMITTED, FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED, FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE, FinlandActualEnactedFixedDateClosureReason.POLICY_WRONG_BOUNDARY_SPECIES}),
    FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: frozenset({FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE, FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_ABSENT, FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED, FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED, FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_WRONG_BOUNDARY_SPECIES, FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_EVIDENCE_MISMATCH, FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_NOT_EVALUATED}),
    FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: frozenset({FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT, FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT, FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_WRONG_BOUNDARY_SPECIES, FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_EVIDENCE_MISMATCH, FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_NOT_EVALUATED}),
    FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: frozenset({FinlandActualEnactedFixedDateClosureReason.SUBJECTS_AGREE, FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT, FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED}),
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: frozenset({FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_AGREES, FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT, FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED}),
    FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: frozenset({FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_WRONG_BOUNDARY_SPECIES, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_NOT_EVALUATED}),
    FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN: frozenset({FinlandActualEnactedFixedDateClosureReason.FACT_EXACT, FinlandActualEnactedFixedDateClosureReason.MISSING_FACT, FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT, FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT, FinlandActualEnactedFixedDateClosureReason.FACT_JOIN_WRONG_BOUNDARY_SPECIES}),
    FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT: frozenset({FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_CURRENT, FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT, FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_WRONG_BOUNDARY_SPECIES}),
}
_PROPOSITION_BY_REASON = {reason: proposition for proposition, reasons in dict.items(_REASONS_BY_PROPOSITION) for reason in reasons}
assert len(_PROPOSITION_BY_REASON) == sum(map(len, dict.values(_REASONS_BY_PROPOSITION))) and set(_PROPOSITION_BY_REASON) == set(FinlandActualEnactedFixedDateClosureReason)

_LAW_WIDE_DATE_PRESENCE_REASON_ALLOWED = {
    (False, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES): False,
    (False, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE): True,
    (False, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT): False,
    (True, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES): True,
    (True, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE): False,
    (True, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT): True,
}
_LAW_WIDE_DATE_EVALUATED_REASONS = frozenset(
    reason for _present, reason in _LAW_WIDE_DATE_PRESENCE_REASON_ALLOWED
)

_TERMINAL_CATEGORY_BY_REASON = {
    **{
        reason: "invalid"
        for reason in {
            FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
            FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
            FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
            FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_EVIDENCE_MISMATCH,
            FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_EVIDENCE_MISMATCH,
            FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.POLICY_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.FACT_JOIN_WRONG_BOUNDARY_SPECIES,
            FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_WRONG_BOUNDARY_SPECIES,
        }
    },
    **{
        reason: "unavailable"
        for reason in {
            FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_RECORD_ABSENT,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED,
            FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE,
            FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_ABSENT,
            FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED,
            FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE,
        }
    },
    **{
        reason: "contradicted"
        for reason in {
            FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
        }
    },
    **{
        reason: "history_excluded"
        for reason in {
            FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_EXCLUDED,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
            FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
            FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
        }
    },
    FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED: "applicability_excluded",
    **{
        reason: "neutral"
        for reason in {
            FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_NOT_EVALUATED,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED,
            FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_NOT_EVALUATED,
            FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_NOT_EVALUATED,
            FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_NOT_EVALUATED,
            FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
            FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
            FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_NOT_EVALUATED,
        }
    },
}
_SUCCESS_REASONS = frozenset({FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT, FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE, FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_ADMITTED, FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_ADMITTED, FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_ADMITTED, FinlandActualEnactedFixedDateClosureReason.POLICY_ADMITTED, FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE, FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT, FinlandActualEnactedFixedDateClosureReason.SUBJECTS_AGREE, FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_AGREES, FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES, FinlandActualEnactedFixedDateClosureReason.FACT_EXACT, FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_CURRENT})
_TERMINAL_CATEGORY_BY_REASON |= {
    **{reason: "success" for reason in _SUCCESS_REASONS},
    FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT: "residual_only",
}
assert set(_TERMINAL_CATEGORY_BY_REASON) == set(FinlandActualEnactedFixedDateClosureReason)

_POPULATION_PROPOSITIONS = frozenset({FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING, FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE, FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY, FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT})
_NOT_EVALUATED_REASON_BY_PROPOSITION = {
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_NOT_EVALUATED,
}
_WRONG_REASON_BY_PROPOSITION = {
    FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING: FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE: FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY: FinlandActualEnactedFixedDateClosureReason.POLICY_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN: FinlandActualEnactedFixedDateClosureReason.FACT_JOIN_WRONG_BOUNDARY_SPECIES,
    FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT: FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_WRONG_BOUNDARY_SPECIES,
}
_WRONG_BOUNDARY_REASONS = frozenset({FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES, *dict.values(_WRONG_REASON_BY_PROPOSITION)})
_DIAGNOSTIC_REASON_BY_REASON = {reason: (FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES if reason in _WRONG_BOUNDARY_REASONS else reason) for reason in FinlandActualEnactedFixedDateClosureReason}


class _PhaseAObservationState(TypedDict):
    observation: FinlandActualEnactedFixedDateClosureObservation
    reason_code: FinlandActualEnactedFixedDateClosureReason
    evidence_commitment_root: str


class _PhaseAW2ABindingValues(TypedDict):
    checked_population_root: str
    successful_population_root: str
    account_root: str
    input_member_total: int
    positive_terminal_total: int
    non_positive_terminal_total: int
    upstream_residual_terminal_total: int
    account_roots: list[str | None]
    agreement_roots: list[str | None]
    account_counts: list[int | None]
    agreement_counts: list[int | None]
    agreement_positive_pairs: tuple[tuple[str, str], ...]


class _PhaseACrosswalkState(TypedDict):
    positives: tuple[_FinlandActualEnactedFixedDatePhaseAPositive, ...]
    rows: tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...]
    row_projections: tuple[dict[str, JsonValue], ...]
    residuals: tuple[FinlandActualEnactedFixedDateClosureResidual, ...]


class _PhaseAW2AClosedState(TypedDict):
    binding: FinlandActualEnactedFixedDateW2ABinding
    observation: _PhaseAObservationState
    positive_pairs: tuple[tuple[str, str], ...]
    positives: tuple[_FinlandActualEnactedFixedDatePhaseAPositive, ...]
    rows: tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...]
    residuals: tuple[FinlandActualEnactedFixedDateClosureResidual, ...]


def _phase_a_observation(
    *,
    proposition: FinlandActualEnactedFixedDateClosureProposition,
    reason: FinlandActualEnactedFixedDateClosureReason,
    domain: str,
    schema: str,
    values: dict[str, JsonValue],
    failures: list[str],
) -> _PhaseAObservationState:
    unique_failures = sorted(set(failures))
    reason = _WRONG_REASON_BY_PROPOSITION[proposition] if any("coherence" not in failure for failure in unique_failures) else reason
    root = _phase_a_commit(domain, schema, {**values, "failed_field_paths": unique_failures})
    return {
        "observation": FinlandActualEnactedFixedDateClosureObservation(reason_code=reason, evidence_commitment_root=root),
        "reason_code": reason,
        "evidence_commitment_root": root,
    }


def _decide_plan_profile(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> _PhaseAObservationState:
    failures: list[str] = []
    profile = _phase_a_exact(plan_input, 'profile', FinlandActualEnactedFixedDatePlanProfile, 'profile', failures)
    profile_id = _phase_a_exact(profile, 'profile_id', str, 'profile.profile_id', failures) if profile is not None else None
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE, reason=FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_ADMITTED if profile_id == _PLAN_PROFILE_ID else FinlandActualEnactedFixedDateClosureReason.PLAN_PROFILE_EXCLUDED, domain=_PLAN_PROFILE_EVIDENCE_DOMAIN, schema=_PLAN_PROFILE_EVIDENCE_SCHEMA, values={'profile_id': profile_id}, failures=failures)


def _decide_policy(plan_input: FinlandActualEnactedFixedDatePlanInput) -> _PhaseAObservationState:
    failures: list[str] = []
    policy = _phase_a_exact(plan_input, 'policy', BranchContext, 'policy', failures)
    authority, legal_status, branch_id, scenario_id = (
        _phase_a_exact(policy, 'authority_layer', str, 'policy.authority_layer', failures) if policy is not None else None,
        _phase_a_exact(policy, 'legal_status', str, 'policy.legal_status', failures) if policy is not None else None,
        _phase_a_exact(policy, 'branch_id', str, 'policy.branch_id', failures) if policy is not None else None,
        _phase_a_exact(policy, 'scenario_id', str, 'policy.scenario_id', failures) if policy is not None else None,
    )
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY, reason=FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE if authority == UNBOUND_AUTHORITY else FinlandActualEnactedFixedDateClosureReason.POLICY_ADMITTED if authority == ENACTED_AUTHORITY and legal_status == COMMENCED_STATUS and (not branch_id) and (not scenario_id) else FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED, domain=_POLICY_EVIDENCE_DOMAIN, schema=_POLICY_EVIDENCE_SCHEMA, values={'authority_layer': authority, 'legal_status': legal_status, 'branch_id': branch_id, 'scenario_id': scenario_id}, failures=failures)


def _unreadable_w2a_slot_root(
    binding: _PhaseAW2ABindingValues,
    *,
    collection: str,
    slot_index: int,
    failed_field_path: str,
) -> str:
    return leaf_hash('fi.actual_enacted_fixed_date_plan.unreadable_w2a_slot.v1', {'schema': 'lawvm.fi.actual_enacted_fixed_date_plan.unreadable_w2a_slot.v1', 'checked_population_root': binding['checked_population_root'], 'successful_population_root': binding['successful_population_root'], 'account_root': binding['account_root'], 'input_member_total': binding['input_member_total'], 'positive_terminal_total': binding['positive_terminal_total'], 'non_positive_terminal_total': binding['non_positive_terminal_total'], 'upstream_residual_terminal_total': binding['upstream_residual_terminal_total'], 'collection': collection, 'slot_index': slot_index, 'failed_field_path': failed_field_path})


def _extract_w2a_crosswalk(
    account: FinlandCompiledExactSectionReplaceAccount | None,
    binding: _PhaseAW2ABindingValues,
    failures: list[str],
) -> _PhaseACrosswalkState:
    positives: list[_FinlandActualEnactedFixedDatePhaseAPositive] = []
    rows: list[FinlandActualEnactedFixedDateInputCrosswalkRow] = []
    row_projections: list[dict[str, JsonValue]] = []
    residuals: list[FinlandActualEnactedFixedDateClosureResidual] = []
    unreadable_member_slots: list[tuple[int, str]] = []
    member_values = None
    residual_values = None
    if account is not None:
        member_values = _phase_a_exact(account, 'member_terminals', tuple, 'checked_handoff.account.member_terminals', failures)
        residual_values = _phase_a_exact(account, 'upstream_residuals', tuple, 'checked_handoff.account.upstream_residuals', failures)
    readable_non_positive_total = 0
    if member_values is not None:
        for index, terminal_value in enumerate(member_values):
            if type(terminal_value) is CompiledExactSectionReplace:
                positive = _phase_a_exact(terminal_value, None, CompiledExactSectionReplace, f'checked_handoff.account.member_terminals[{index}]', failures)
                if positive is None:
                    continue
                occurrence, relation = (
                    _phase_a_exact(positive, 'occurrence', FinlandCompiledExactSectionReplaceOccurrence, f'checked_handoff.account.member_terminals[{index}].occurrence', failures),
                    _phase_a_exact(positive, 'source_relation', FinlandCompiledMemberSourceRelation, f'checked_handoff.account.member_terminals[{index}].source_relation', failures),
                )
                construction, source = (
                    _phase_a_exact(occurrence, 'construction', FinlandCompiledExactSectionReplaceConstruction, f'checked_handoff.account.member_terminals[{index}].occurrence.construction', failures)
                    if occurrence is not None
                    else None,
                    _phase_a_exact(occurrence, 'source', FinlandCompiledExactSectionReplaceSource, f'checked_handoff.account.member_terminals[{index}].occurrence.source', failures)
                    if occurrence is not None
                    else None,
                )
                request, formula_account = (
                    _phase_a_exact(source, 'request', FinlandSourceFormulaOccurrenceRequest, f'checked_handoff.account.member_terminals[{index}].occurrence.source.request', failures)
                    if source is not None
                    else None,
                    _phase_a_exact(source, 'formula_account', FinlandSourceFormulaOccurrenceAccount, f'checked_handoff.account.member_terminals[{index}].occurrence.source.formula_account', failures)
                    if source is not None
                    else None,
                )
                target = (
                    _phase_a_exact(construction, 'target', NodeTarget, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target', failures)
                    if construction is not None
                    else None
                )
                address = (
                    _phase_a_exact(target, 'address', LegalAddress, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address', failures)
                    if target is not None
                    else None
                )
                occurrence_id, action_root, affecting_work_id, affected_work_id, source_order, source_root = (
                    _phase_a_exact(occurrence, 'occurrence_id', str, f'checked_handoff.account.member_terminals[{index}].occurrence.occurrence_id', failures)
                    if occurrence is not None
                    else None,
                    _phase_a_exact(construction, 'replace_action_root', str, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.replace_action_root', failures)
                    if construction is not None
                    else None,
                    _phase_a_exact(request, 'affecting_work_id', str, f'checked_handoff.account.member_terminals[{index}].occurrence.source.request.affecting_work_id', failures)
                    if request is not None
                    else None,
                    _phase_a_exact(construction, 'affected_work_id', str, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.affected_work_id', failures)
                    if construction is not None
                    else None,
                    _phase_a_exact(relation, 'source_order', int, f'checked_handoff.account.member_terminals[{index}].source_relation.source_order', failures)
                    if relation is not None
                    else None,
                    _phase_a_exact(formula_account, 'source_witness_record_leaf_hash', str, f'checked_handoff.account.member_terminals[{index}].occurrence.source.formula_account.source_witness_record_leaf_hash', failures)
                    if formula_account is not None
                    else None,
                )
                write_region = None
                if address is not None:
                    path, ordinals, root, special = (
                        _phase_a_exact(address, 'path', tuple, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address.path', failures),
                        _phase_a_exact(address, 'ordinals', tuple, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address.ordinals', failures),
                        _phase_a_exact(address, 'root', str, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address.root', failures, allow_none=True),
                        _phase_a_exact(address, 'special', FacetKind, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address.special', failures, allow_none=True),
                    )
                    segment_value = path[0] if path is not None and len(path) == 1 else None
                    segment = _phase_a_exact(segment_value, None, tuple, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address.path[0]', failures)
                    kind_value, label_value = (
                        segment[0] if segment is not None and len(segment) == 2 else None,
                        segment[1] if segment is not None and len(segment) == 2 else None,
                    )
                    kind, label = (
                        _phase_a_exact(kind_value, None, str, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address.path[0][0]', failures),
                        _phase_a_exact(label_value, None, str, f'checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address.path[0][1]', failures),
                    )
                    if kind == "section" and label and not ordinals and root is None and special is None:
                        write_region = FinlandActualEnactedFixedDateWholeSectionWriteRegion(address=LegalAddress(path=(("section", label),)))
                    else:
                        failures += [f"checked_handoff.account.member_terminals[{index}].occurrence.construction.target.address.whole_section_shape"]
                profile_failures: list[str] = []
                profile = (
                    _phase_a_exact(request, 'profile', FinlandSourceFormulaOccurrenceProfile, f'checked_handoff.account.member_terminals[{index}].occurrence.source.request.profile', profile_failures)
                    if request is not None
                    else None
                )
                profile_artifact = (
                    _phase_a_exact(profile, 'source_artifact_id', str, f'checked_handoff.account.member_terminals[{index}].occurrence.source.request.profile.source_artifact_id', profile_failures)
                    if profile is not None
                    else None
                )
                profile_observation = _decide_occurrence_profile(source_artifact_id=profile_artifact, affecting_work_id=affecting_work_id, failures=profile_failures)
                if occurrence_id is not None and action_root is not None:
                    positives += [
                        {
                            "occurrence_id": occurrence_id,
                            "replace_action_root": action_root,
                            "affecting_work_id": affecting_work_id,
                            "affected_work_id": affected_work_id,
                            "write_region": write_region,
                            "source_member_order": source_order,
                            "source_use_evidence_root": source_root,
                            "occurrence_profile_observation": profile_observation,
                        }
                    ]
            elif type(terminal_value) is NonPositiveMember:
                slot_failures: list[str] = []
                terminal = _phase_a_exact(terminal_value, None, NonPositiveMember, f'checked_handoff.account.member_terminals[{index}]', slot_failures)
                if terminal is None:
                    continue
                relation, disposition = (
                    _phase_a_exact(terminal, 'source_relation', FinlandCompiledMemberSourceRelation, f'checked_handoff.account.member_terminals[{index}].source_relation', slot_failures),
                    _phase_a_exact(terminal, 'disposition', FinlandAmendmentMemberDisposition, f'checked_handoff.account.member_terminals[{index}].disposition', slot_failures),
                )
                member_effect, source_order = (
                    _phase_a_exact(relation, 'member_effect', FinlandAmendmentMemberEffect, f'checked_handoff.account.member_terminals[{index}].source_relation.member_effect', slot_failures)
                    if relation is not None
                    else None,
                    _phase_a_exact(relation, 'source_order', int, f'checked_handoff.account.member_terminals[{index}].source_relation.source_order', slot_failures)
                    if relation is not None
                    else None,
                )
                effect_root = (
                    _phase_a_exact(member_effect, 'effect_root', str, f'checked_handoff.account.member_terminals[{index}].source_relation.member_effect.effect_root', slot_failures)
                    if member_effect is not None
                    else None
                )
                disposition_value = _phase_a_exact(disposition, 'value', str, f'checked_handoff.account.member_terminals[{index}].disposition', slot_failures) if disposition is not None else None
                if source_order is not None and effect_root is not None and disposition_value is not None:
                    owner_ref = leaf_hash(_INPUT_CROSSWALK_DOMAIN + '.non_positive.v1', {'account_root': binding['account_root'], 'source_order': source_order, 'effect_root': effect_root, 'disposition': disposition_value})
                    rows += [
                        FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=effect_root, owner_kind=FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER, owner_ref=owner_ref, source_member_order=source_order)
                    ]
                    row_projections += [
                        {
                            "input_ref": effect_root,
                            "owner_kind": "non_positive_member",
                            "owner_ref": owner_ref,
                            "source_member_order": source_order,
                        }
                    ]
                    readable_non_positive_total += 1
                else:
                    unreadable_member_slots += [(index, slot_failures[0])]
            else:
                unreadable_member_slots += [(index, f"checked_handoff.account.member_terminals[{index}]")]
    needed_unreadable_non_positive = binding["non_positive_terminal_total"] - readable_non_positive_total
    if needed_unreadable_non_positive != len(unreadable_member_slots) or (unreadable_member_slots and len(positives) != binding["positive_terminal_total"]):
        raise FinlandActualEnactedFixedDateClosureAdmissionError("unreadable W2A member slots cannot be classified without invented identity")
    if needed_unreadable_non_positive:
        for slot_index, failed_path in unreadable_member_slots:
            receipt_root = _unreadable_w2a_slot_root(binding, collection='member_terminals', slot_index=slot_index, failed_field_path=failed_path)
            rows += [
                FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=receipt_root, owner_kind=FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT, owner_ref=None, source_member_order=None)
            ]
            row_projections += [
                {
                    "input_ref": receipt_root,
                    "owner_kind": "unreadable_non_positive_member_slot",
                    "owner_ref": None,
                    "source_member_order": None,
                }
            ]
            residuals += [
                FinlandActualEnactedFixedDateClosureResidual(reason_code=FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES, witness_commitment_root=receipt_root)
            ]
    if residual_values is not None:
        for index, residual_value in enumerate(residual_values):
            slot_failures = []
            residual = _phase_a_exact(residual_value, None, ConservedUpstreamResidual, f'checked_handoff.account.upstream_residuals[{index}]', slot_failures)
            residual_id = _phase_a_exact(residual, 'residual_id', str, f'checked_handoff.account.upstream_residuals[{index}].residual_id', slot_failures) if residual is not None else None
            if residual_id is not None:
                rows += [
                    FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=residual_id, owner_kind=FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL, owner_ref=None, source_member_order=None)
                ]
                row_projections += [
                    {
                        "input_ref": residual_id,
                        "owner_kind": "upstream_residual",
                        "owner_ref": None,
                        "source_member_order": None,
                    }
                ]
            else:
                receipt_root = _unreadable_w2a_slot_root(binding, collection='upstream_residuals', slot_index=index, failed_field_path=slot_failures[0])
                rows += [
                    FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=receipt_root, owner_kind=FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT, owner_ref=None, source_member_order=None)
                ]
                row_projections += [
                    {
                        "input_ref": receipt_root,
                        "owner_kind": "unreadable_upstream_residual_slot",
                        "owner_ref": None,
                        "source_member_order": None,
                    }
                ]
                residuals += [
                    FinlandActualEnactedFixedDateClosureResidual(reason_code=FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES, witness_commitment_root=receipt_root)
                ]
    return {
        "positives": tuple(positives),
        "rows": tuple(rows),
        "row_projections": tuple(row_projections),
        "residuals": tuple(residuals),
    }


def _read_w2a_binding_values(
    account: FinlandCompiledExactSectionReplaceAccount | None,
    agreement: FinlandCompiledExactSectionReplaceVerificationAgreement | None,
    failures: list[str],
) -> _PhaseAW2ABindingValues:
    coverage, source_population = (
        _phase_a_exact(account, 'coverage', FinlandCompiledOccurrenceCoverage, 'checked_handoff.account.coverage', failures) if account is not None else None,
        _phase_a_exact(account, 'source_population', FinlandAmendmentMemberEffectPopulation, 'checked_handoff.account.source_population', failures)
        if account is not None
        else None,
    )
    account_checked, account_success, account_root, agreement_checked, agreement_success, agreement_root = (
        _phase_a_exact(source_population, 'population_root', str, 'checked_handoff.account.source_population.population_root', failures)
        if source_population is not None
        else None,
        _phase_a_exact(account, 'successful_population_root', str, 'checked_handoff.account.successful_population_root', failures) if account is not None else None,
        _phase_a_exact(account, 'account_root', str, 'checked_handoff.account.account_root', failures) if account is not None else None,
        _phase_a_exact(agreement, 'checked_population_root', str, 'checked_handoff.agreement.checked_population_root', failures) if agreement is not None else None,
        _phase_a_exact(agreement, 'successful_population_root', str, 'checked_handoff.agreement.successful_population_root', failures)
        if agreement is not None
        else None,
        _phase_a_exact(agreement, 'account_root', str, 'checked_handoff.agreement.account_root', failures) if agreement is not None else None,
    )
    agreement_counts = (
        _phase_a_exact(agreement, 'input_member_total', int, 'checked_handoff.agreement.input_member_total', failures) if agreement is not None else None,
        _phase_a_exact(agreement, 'positive_terminal_total', int, 'checked_handoff.agreement.positive_terminal_total', failures) if agreement is not None else None,
        _phase_a_exact(agreement, 'non_positive_terminal_total', int, 'checked_handoff.agreement.non_positive_terminal_total', failures)
        if agreement is not None
        else None,
        _phase_a_exact(agreement, 'upstream_residual_terminal_total', int, 'checked_handoff.agreement.upstream_residual_terminal_total', failures)
        if agreement is not None
        else None,
    )
    coverage_counts = (
        _phase_a_exact(coverage, 'input_member_total', int, 'checked_handoff.account.coverage.input_member_total', failures) if coverage is not None else None,
        _phase_a_exact(coverage, 'positive_terminal_total', int, 'checked_handoff.account.coverage.positive_terminal_total', failures)
        if coverage is not None
        else None,
        _phase_a_exact(coverage, 'non_positive_terminal_total', int, 'checked_handoff.account.coverage.non_positive_terminal_total', failures)
        if coverage is not None
        else None,
        _phase_a_exact(coverage, 'upstream_residual_terminal_total', int, 'checked_handoff.account.coverage.upstream_residual_terminal_total', failures)
        if coverage is not None
        else None,
    )
    occurrence_ids = _phase_a_exact(agreement, 'occurrence_ids', tuple, 'checked_handoff.agreement.occurrence_ids', failures) if agreement is not None else None
    action_roots = _phase_a_exact(agreement, 'replace_action_roots', tuple, 'checked_handoff.agreement.replace_action_roots', failures) if agreement is not None else None
    pair_values = (
        [
            (occurrence_id, action_root_value)
            for index, (occurrence_value, action_value) in enumerate(zip(occurrence_ids, action_roots, strict=True))
            if (
                occurrence_id := _phase_a_exact(occurrence_value, None, str, f'checked_handoff.agreement.occurrence_ids[{index}]', failures)
            )
            is not None
            and (
                action_root_value := _phase_a_exact(action_value, None, str, f'checked_handoff.agreement.replace_action_roots[{index}]', failures)
            )
            is not None
        ]
        if occurrence_ids is not None and action_roots is not None and len(occurrence_ids) == len(action_roots)
        else []
    )
    if occurrence_ids is not None and action_roots is not None and len(occurrence_ids) != len(action_roots):
        failures += ["checked_handoff.agreement.positive_pairs"]
    (
        checked_root,
        successful_root,
        selected_account_root,
        input_total,
        positive_total,
        non_positive_total,
        residual_total,
    ) = (
        agreement_checked if agreement_checked is not None else account_checked,
        agreement_success if agreement_success is not None else account_success,
        agreement_root if agreement_root is not None else account_root,
        agreement_counts[0] if agreement_counts[0] is not None else coverage_counts[0],
        agreement_counts[1] if agreement_counts[1] is not None else coverage_counts[1],
        agreement_counts[2] if agreement_counts[2] is not None else coverage_counts[2],
        agreement_counts[3] if agreement_counts[3] is not None else coverage_counts[3],
    )
    if checked_root is None or successful_root is None or selected_account_root is None or input_total is None or positive_total is None or non_positive_total is None or residual_total is None:
        raise FinlandActualEnactedFixedDateClosureAdmissionError("closure cannot recover the mandatory W2A roots and counts")
    return {
        "checked_population_root": checked_root,
        "successful_population_root": successful_root,
        "account_root": selected_account_root,
        "input_member_total": input_total,
        "positive_terminal_total": positive_total,
        "non_positive_terminal_total": non_positive_total,
        "upstream_residual_terminal_total": residual_total,
        "account_roots": [account_checked, account_success, account_root],
        "agreement_roots": [agreement_checked, agreement_success, agreement_root],
        "account_counts": list(coverage_counts),
        "agreement_counts": list(agreement_counts),
        "agreement_positive_pairs": tuple(pair_values),
    }


def _decide_w2a_checked_binding(
    binding_values: _PhaseAW2ABindingValues,
    crosswalk: _PhaseACrosswalkState,
    failures: list[str],
) -> _PhaseAW2AClosedState:
    binding = FinlandActualEnactedFixedDateW2ABinding(checked_population_root=binding_values['checked_population_root'], successful_population_root=binding_values['successful_population_root'], account_root=binding_values['account_root'], input_member_total=binding_values['input_member_total'], positive_terminal_total=binding_values['positive_terminal_total'], non_positive_terminal_total=binding_values['non_positive_terminal_total'], upstream_residual_terminal_total=binding_values['upstream_residual_terminal_total'])
    agreement_pairs = binding_values["agreement_positive_pairs"]
    account_pairs = tuple((positive["occurrence_id"], positive["replace_action_root"]) for positive in crosswalk["positives"])
    positive_total = binding_values["positive_terminal_total"]
    selected_pairs = agreement_pairs if len(agreement_pairs) == positive_total else account_pairs
    if len(selected_pairs) != positive_total:
        raise FinlandActualEnactedFixedDateClosureAdmissionError("closure cannot recover exact W2A positive identities")
    rows = list(crosswalk["rows"])
    row_projections = list(crosswalk["row_projections"])
    for pair in selected_pairs:
        source_order = next((positive['source_member_order'] for positive in crosswalk['positives'] if (positive['occurrence_id'], positive['replace_action_root']) == pair), None)
        rows += [
            FinlandActualEnactedFixedDateInputCrosswalkRow(input_ref=pair[0], owner_kind=FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE, owner_ref=pair[1], source_member_order=source_order)
        ]
        row_projections += [
            {
                "input_ref": pair[0],
                "owner_kind": "positive_occurrence",
                "owner_ref": pair[1],
                "source_member_order": source_order,
            }
        ]
    non_positive_rows = sum(projection["owner_kind"] in {"non_positive_member", "unreadable_non_positive_member_slot"} for projection in row_projections)
    upstream_rows = sum(projection["owner_kind"] in {"upstream_residual", "unreadable_upstream_residual_slot"} for projection in row_projections)
    denominators_current = binding_values["input_member_total"] == binding_values["positive_terminal_total"] + binding_values["non_positive_terminal_total"] and len(selected_pairs) == binding_values["positive_terminal_total"] and non_positive_rows == binding_values["non_positive_terminal_total"] and upstream_rows == binding_values["upstream_residual_terminal_total"]
    pairs_current = sorted(agreement_pairs) == sorted(account_pairs)
    current = binding_values["account_roots"] == binding_values["agreement_roots"] and binding_values["account_counts"] == binding_values["agreement_counts"] and denominators_current and pairs_current
    observation = _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING, reason=FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT if current else FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING, domain=_W2A_BINDING_EVIDENCE_DOMAIN, schema=_W2A_BINDING_EVIDENCE_SCHEMA, values={'account_roots': binding_values['account_roots'], 'agreement_roots': binding_values['agreement_roots'], 'account_counts': binding_values['account_counts'], 'agreement_counts': binding_values['agreement_counts'], 'account_positive_pairs': [list(pair) for pair in sorted(account_pairs)], 'agreement_positive_pairs': [list(pair) for pair in sorted(agreement_pairs)], 'crosswalk': sorted(row_projections, key=canonical_json_bytes)}, failures=failures)
    return {
        "binding": binding,
        "observation": observation,
        "positive_pairs": selected_pairs,
        "positives": crosswalk["positives"],
        "rows": tuple(rows),
        "residuals": crosswalk["residuals"],
    }


def _decide_source_availability(
    source_value: FiSourceWitnessProjection | None,
) -> tuple[_PhaseAObservationState, str | None]:
    failures: list[str] = []
    source = _phase_a_exact(source_value, None, FiSourceWitnessProjection, 'date_fact.source_witness', failures) if source_value is not None else None
    source_statute, projection_ids, record = (
        _phase_a_exact(source, 'source_statute', str, 'date_fact.source_witness.source_statute', failures) if source is not None else None,
        _promotion_residual_ids(_phase_a_exact(source, 'residuals', tuple, 'date_fact.source_witness.residuals', failures), record_level=False, failures=failures)
        if source is not None
        else [],
        _phase_a_exact(source, 'record', SourceWitnessRecord, 'date_fact.source_witness.record', failures, allow_none=True) if source is not None else None,
    )
    source_root, record_ids, manifestation = (
        (
            _phase_a_exact(record, 'record_leaf_hash', str, 'date_fact.source_witness.record.record_leaf_hash', failures),
            _promotion_residual_ids(_phase_a_exact(record, 'residuals', tuple, 'date_fact.source_witness.record.residuals', failures), record_level=True, failures=failures),
            _phase_a_exact(record, 'manifestation', SourceManifestation, 'date_fact.source_witness.record.manifestation', failures),
        )
        if record is not None
        else (None, [], None)
    )
    availability = (
        _phase_a_exact(manifestation, 'availability', Availability, 'date_fact.source_witness.record.manifestation.availability', failures)
        if manifestation is not None
        else None
    )
    if source is None:
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT
    elif record is None:
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_RECORD_ABSENT
    elif projection_ids or record_ids or availability is not Availability.AVAILABLE_IN_BUNDLE or not _is_root(source_root):
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED
    else:
        reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE
    observation = _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY, reason=reason, domain=_SOURCE_AVAILABILITY_EVIDENCE_DOMAIN, schema=_SOURCE_AVAILABILITY_EVIDENCE_SCHEMA, values={'source_statute': source_statute, 'record_leaf_hash': source_root, 'availability': _phase_a_exact(availability, 'value', str, 'date_fact.source_witness.record.manifestation.availability', failures) if availability is not None else None, 'projection_residual_ids': projection_ids, 'record_residual_ids': record_ids}, failures=failures)
    return observation, source_root if observation["reason_code"] is FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE else None


def _decide_source_domain(
    source_value: FiSourceWitnessProjection | None,
) -> _PhaseAObservationState:
    failures: list[str] = []
    source = _phase_a_exact(source_value, None, FiSourceWitnessProjection, 'date_fact.source_witness', failures)
    record = _phase_a_exact(source, 'record', SourceWitnessRecord, 'date_fact.source_witness.record', failures) if source is not None else None
    source_record, unit, manifestation, lane = (
        (
            _phase_a_exact(record, 'source_record', SourceRecord, 'date_fact.source_witness.record.source_record', failures),
            _phase_a_exact(record, 'source_unit', SourceUnit, 'date_fact.source_witness.record.source_unit', failures),
            _phase_a_exact(record, 'manifestation', SourceManifestation, 'date_fact.source_witness.record.manifestation', failures),
            _phase_a_exact(record, 'lane_selection', SourceLaneSelectionEvidence, 'date_fact.source_witness.record.lane_selection', failures),
        )
        if record is not None
        else (None, None, None, None)
    )
    locator_ref, locator = (
        _phase_a_exact(unit, 'source_locator', SourceLocatorRef, 'date_fact.source_witness.record.source_unit.source_locator', failures)
        if unit is not None
        else None,
        _phase_a_exact(manifestation, 'locator', Locator, 'date_fact.source_witness.record.manifestation.locator', failures) if manifestation is not None else None,
    )
    (
        source_statute,
        jurisdiction,
        keeper,
        logical_kind,
        source_role,
        extraction_profile,
        locator_jurisdiction,
        artifact_kind,
        source_id,
        media_type,
        locator_scheme,
        locator_value,
        selected_lane,
        selected_locator,
    ) = (
        _phase_a_exact(source, 'source_statute', str, 'date_fact.source_witness.source_statute', failures) if source is not None else None,
        _phase_a_exact(source_record, 'jurisdiction', str, 'date_fact.source_witness.record.source_record.jurisdiction', failures) if source_record is not None else None,
        _phase_a_exact(source_record, 'keeper', str, 'date_fact.source_witness.record.source_record.keeper', failures) if source_record is not None else None,
        _phase_a_exact(source_record, 'logical_kind', LogicalKind, 'date_fact.source_witness.record.source_record.logical_kind', failures)
        if source_record is not None
        else None,
        _phase_a_exact(unit, 'source_role', SourceRole, 'date_fact.source_witness.record.source_unit.source_role', failures) if unit is not None else None,
        _phase_a_exact(unit, 'extraction_profile', str, 'date_fact.source_witness.record.source_unit.extraction_profile', failures) if unit is not None else None,
        _phase_a_exact(locator_ref, 'jurisdiction', str, 'date_fact.source_witness.record.source_unit.source_locator.jurisdiction', failures)
        if locator_ref is not None
        else None,
        _phase_a_exact(locator_ref, 'artifact_kind', str, 'date_fact.source_witness.record.source_unit.source_locator.artifact_kind', failures)
        if locator_ref is not None
        else None,
        _phase_a_exact(locator_ref, 'source_id', str, 'date_fact.source_witness.record.source_unit.source_locator.source_id', failures)
        if locator_ref is not None
        else None,
        _phase_a_exact(manifestation, 'media_type', str, 'date_fact.source_witness.record.manifestation.media_type', failures) if manifestation is not None else None,
        _phase_a_exact(locator, 'scheme', str, 'date_fact.source_witness.record.manifestation.locator.scheme', failures) if locator is not None else None,
        _phase_a_exact(locator, 'value', str, 'date_fact.source_witness.record.manifestation.locator.value', failures) if locator is not None else None,
        _phase_a_exact(lane, 'selected_lane', str, 'date_fact.source_witness.record.lane_selection.selected_lane', failures) if lane is not None else None,
        _phase_a_exact(lane, 'selected_locator', str, 'date_fact.source_witness.record.lane_selection.selected_locator', failures) if lane is not None else None,
    )
    expected_locator = f"finlex://sd/{source_statute}/fin/main.xml" if source_statute is not None else None
    selected = (
        jurisdiction == "fi"
        and keeper == _FI_SOURCE_LANE
        and logical_kind is LogicalKind.ACT_XML
        and source_role is SourceRole.AMENDMENT
        and extraction_profile == FI_SOURCE_WITNESS_PROJECTION_RULE_ID
        and locator_jurisdiction == "fi"
        and artifact_kind == "amendment_xml"
        and source_id == source_statute
        and media_type == "application/xml"
        and locator_scheme == "farchive"
        and locator_value == expected_locator
        and selected_lane == _FI_SOURCE_LANE
        and selected_locator == expected_locator
    )
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION, reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_ADMITTED if selected else FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED, domain=_SOURCE_DOMAIN_EVIDENCE_DOMAIN, schema=_SOURCE_DOMAIN_EVIDENCE_SCHEMA, values={'jurisdiction': jurisdiction, 'keeper': keeper, 'logical_kind': _phase_a_exact(logical_kind, 'value', str, 'date_fact.source_witness.record.source_record.logical_kind', failures) if logical_kind is not None else None, 'source_role': _phase_a_exact(source_role, 'value', str, 'date_fact.source_witness.record.source_unit.source_role', failures) if source_role is not None else None, 'extraction_profile': extraction_profile, 'locator_jurisdiction': locator_jurisdiction, 'artifact_kind': artifact_kind, 'source_id': source_id, 'media_type': media_type, 'locator_scheme': locator_scheme, 'locator_value': locator_value, 'selected_lane': selected_lane, 'selected_locator': selected_locator}, failures=failures)


def _decide_occurrence_profile(
    *,
    source_artifact_id: str | None,
    affecting_work_id: str | None,
    failures: list[str],
) -> _PhaseAObservationState:
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION, reason=FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_ADMITTED if source_artifact_id == affecting_work_id and affecting_work_id is not None else FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED, domain=_OCCURRENCE_PROFILE_EVIDENCE_DOMAIN, schema=_OCCURRENCE_PROFILE_EVIDENCE_SCHEMA, values={'source_artifact_id': source_artifact_id, 'affecting_work_id': affecting_work_id}, failures=failures)


def _decide_qualification(
    qualification_value: FixedEntryIntoForceQualification | None,
) -> tuple[_PhaseAObservationState, _PhaseAObservationState | None]:
    failures: list[str] = []
    fixed_authority: _PhaseAObservationState | None = None
    values: dict[str, JsonValue] = {
        "qualification_status": None,
        "reason_code": None,
        "clause_snippet_digest": None,
        "nested_kind": None,
        "nested_root": None,
    }
    if qualification_value is None:
        reason = FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_ABSENT
    else:
        qualification = _phase_a_exact(qualification_value, None, FixedEntryIntoForceQualification, 'date_fact.qualification', failures)
        reason = FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_ABSENT
        if qualification is not None:
            status, reason_code, snippet = (
                _phase_a_exact(qualification, 'qualification_status', FixedEntryIntoForceQualificationStatus, 'date_fact.qualification.qualification_status', failures),
                _phase_a_exact(qualification, 'reason_code', str, 'date_fact.qualification.reason_code', failures),
                _phase_a_exact(qualification, 'clause_snippet', str, 'date_fact.qualification.clause_snippet', failures),
            )
            authority, cross_source, cross_act, cross_act_residual, fused_validity = (
                _phase_a_exact(qualification, 'authority', FixedEntryIntoForceAuthority, 'date_fact.qualification.authority', failures, allow_none=True),
                _phase_a_exact(qualification, 'cross_source_commencement_trigger', CrossSourceCommencementTrigger, 'date_fact.qualification.cross_source_commencement_trigger', failures, allow_none=True),
                _phase_a_exact(qualification, 'cross_act_commencement_change', CrossActCommencementChange, 'date_fact.qualification.cross_act_commencement_change', failures, allow_none=True),
                _phase_a_exact(qualification, 'cross_act_commencement_residual', CrossActCommencementResidual, 'date_fact.qualification.cross_act_commencement_residual', failures, allow_none=True),
                _phase_a_exact(qualification, 'same_sentence_whole_act_validity', SameSentenceWholeActValidity, 'date_fact.qualification.same_sentence_whole_act_validity', failures, allow_none=True),
            )
            fused_evidence = _same_sentence_whole_act_validity_evidence(
                fused_validity,
                authority=authority,
                failures=failures,
            )
            if fused_evidence is not None:
                values["same_sentence_whole_act_validity"] = fused_evidence
            if (
                reason_code
                == FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID
                and fused_evidence is None
                and not failures
            ):
                failures += [
                    "date_fact.qualification.same_sentence_whole_act_validity.required"
                ]
            if (
                reason_code != FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID
                and fused_validity is not None
                and not failures
            ):
                failures += [
                    "date_fact.qualification.same_sentence_whole_act_validity.unexpected"
                ]
            values = {
                **values,
                "qualification_status": _phase_a_exact(status, 'value', str, 'date_fact.qualification.qualification_status', failures) if status is not None else None,
                "reason_code": reason_code,
                "clause_snippet_digest": _text_digest(snippet) if snippet is not None else None,
            }
            reason = (
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED
                if status
                in {
                    FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
                    FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                }
                else FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED
                if status is FixedEntryIntoForceQualificationStatus.UNRESOLVED
                else FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_ABSENT
            )
            if cross_act is not None:
                values["nested_kind"], values["nested_root"], reason = (
                    "cross_act_change",
                    _cross_act_root(cross_act, failures=failures),
                    FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                )
            elif cross_source is not None:
                values["nested_kind"], values["nested_root"], reason = (
                    "cross_source_trigger",
                    _cross_source_root(cross_source, failures=failures),
                    FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                )
            elif cross_act_residual is not None:
                values["nested_kind"], values["nested_root"], reason = (
                    "cross_act_residual",
                    _cross_act_residual_root(cross_act_residual, failures=failures),
                    FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED,
                )
            elif authority is not None:
                fixed_authority = _decide_fixed_authority(authority, failures=failures)
                values["nested_kind"], values["nested_root"], reason = (
                    "fixed_authority",
                    fixed_authority["evidence_commitment_root"],
                    FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE,
                )
    reason = FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_EVIDENCE_MISMATCH if failures and all("coherence" in failure for failure in failures) else reason
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION, reason=reason, domain=_QUALIFICATION_EVIDENCE_DOMAIN, schema=_QUALIFICATION_EVIDENCE_SCHEMA, values=values, failures=failures), fixed_authority


def _decide_subject_agreement(
    *,
    affecting_work_id: str | None,
    subject_candidates: tuple[tuple[str, str | None], ...],
    failures: tuple[str, ...],
) -> _PhaseAObservationState:
    candidates = dict(subject_candidates)
    candidates["w2a_affecting_work_id"] = affecting_work_id
    candidate_values = tuple(candidates[key] for key in sorted(candidates))
    reason = FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED if failures or None in candidate_values else FinlandActualEnactedFixedDateClosureReason.SUBJECTS_AGREE if len(set(candidate_values)) == 1 else FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT, reason=reason, domain=_SUBJECT_EVIDENCE_DOMAIN, schema=_SUBJECT_EVIDENCE_SCHEMA, values={**candidates, 'failed_field_paths': list(failures)}, failures=[])


def _decide_source_root_agreement(
    *,
    w2a_source_root: str | None,
    source_root: str | None,
) -> _PhaseAObservationState:
    reason = FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED if w2a_source_root is None or source_root is None else FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_AGREES if w2a_source_root == source_root and _is_root(w2a_source_root) else FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT, reason=reason, domain=_SOURCE_ROOT_EVIDENCE_DOMAIN, schema=_SOURCE_ROOT_EVIDENCE_SCHEMA, values={'w2a_source_root': w2a_source_root, 'fact_source_root': source_root}, failures=[])


def _decide_law_wide_date(
    law_date_value: dt.date | None,
    authority_date: str | None,
) -> _PhaseAObservationState:
    failures: list[str] = []
    law_date = _phase_a_exact(law_date_value, None, date, 'law_wide_effective_date', failures, allow_none=True)
    law_date_text = date.isoformat(law_date) if law_date is not None else None
    reason = FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_NOT_EVALUATED if authority_date is None else FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE if law_date_text is None else FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES if law_date_text == authority_date else FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT, reason=reason, domain=_LAW_DATE_EVIDENCE_DOMAIN, schema=_LAW_DATE_EVIDENCE_SCHEMA, values={'law_wide_effective_date': law_date_text, 'authority_effective_date': authority_date}, failures=failures)


def _phase_a_fact_decision(
    fact_value: object,
) -> _FinlandActualEnactedFixedDatePhaseAFactDecision:
    fact_failures: list[str] = []
    source_input_failures: list[str] = []
    qualification_input_failures: list[str] = []
    fact = _phase_a_exact(fact_value, None, FinlandActualEnactedFixedDateFactInput, "date_facts.facts.member", fact_failures)
    occurrence_id, action_root = (
        _phase_a_exact(fact, 'occurrence_id', str, 'date_facts.facts.member.occurrence_id', fact_failures) if fact is not None else None,
        _phase_a_exact(fact, 'replace_action_root', str, 'date_facts.facts.member.replace_action_root', fact_failures) if fact is not None else None,
    )
    source_value = (
        _phase_a_exact(fact, 'source_witness', FiSourceWitnessProjection, 'date_facts.facts.member.source_witness', source_input_failures, allow_none=True)
        if fact is not None
        else None
    )
    qualification_value = (
        _phase_a_exact(fact, 'qualification', FixedEntryIntoForceQualification, 'date_facts.facts.member.qualification', qualification_input_failures, allow_none=True)
        if fact is not None
        else None
    )
    availability_result = _decide_source_availability(source_value)
    availability = availability_result[0]
    source_use_root = availability_result[1]
    source_subject_result = _source_subject_candidates(source_value)
    source_candidates = source_subject_result[0]
    source_failures = source_subject_result[1]
    combined_source_failures = [*source_input_failures, *source_failures]
    if combined_source_failures:
        availability = _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY, reason=FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE, domain=_SOURCE_AVAILABILITY_EVIDENCE_DOMAIN, schema=_SOURCE_AVAILABILITY_EVIDENCE_SCHEMA, values={'source_use_root': source_use_root}, failures=combined_source_failures)
    availability_reason = availability["reason_code"]
    source_domain = (
        _decide_source_domain(source_value)
        if availability_reason is FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE
        else _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION, availability_reason)
    )
    qualification_result = _decide_qualification(qualification_value)
    qualification = qualification_result[0]
    fixed_authority = qualification_result[1]
    if qualification_input_failures:
        qualification = _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION, reason=qualification['reason_code'], domain=_QUALIFICATION_EVIDENCE_DOMAIN, schema=_QUALIFICATION_EVIDENCE_SCHEMA, values={'qualification': None}, failures=qualification_input_failures)
        fixed_authority = None
    authority_subject_result = _authority_subject_date(qualification_value)
    authority_candidates = authority_subject_result[0]
    authority_failures = authority_subject_result[1]
    if authority_failures:
        qualification = _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION, reason=qualification['reason_code'], domain=_QUALIFICATION_EVIDENCE_DOMAIN, schema=_QUALIFICATION_EVIDENCE_SCHEMA, values={'failed_authority_subject_paths': list(authority_failures)}, failures=list(authority_failures))
        fixed_authority = None
    source_fact_root = _phase_a_commit(_SOURCE_FACT_DOMAIN, 'lawvm.fi.actual_enacted_fixed_date.source_fact.v1', {'availability_observation_root': availability['evidence_commitment_root'], 'source_use_root': source_use_root, 'source_domain_observation_root': source_domain['evidence_commitment_root'], 'subject_candidates': source_candidates, 'failed_field_paths': list(source_failures)})
    if fact_failures:
        wrong_reason = FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
        source_fact_root = _phase_a_commit(_SOURCE_FACT_DOMAIN, 'lawvm.fi.actual_enacted_fixed_date.source_fact.v1', {'reason_code': _phase_a_exact(wrong_reason, 'value', str, 'wrong_boundary_reason.value', fact_failures), 'failed_field_paths': sorted(set(fact_failures)), 'source_fact_commitment_root': source_fact_root})
    return {
        "occurrence_id": occurrence_id,
        "replace_action_root": action_root,
        "projection": {
            "occurrence_id": occurrence_id,
            "replace_action_root": action_root,
            "source_fact_commitment_root": source_fact_root,
            "date_fact_commitment_root": _phase_a_commit(_DATE_FACT_DOMAIN, 'lawvm.fi.actual_enacted_fixed_date.date_fact.v1', {'qualification_observation_root': qualification['evidence_commitment_root'], 'fixed_authority_observation_root': fixed_authority["evidence_commitment_root"] if fixed_authority is not None else None, **authority_candidates, 'failed_field_paths': list(authority_failures)}),
        },
        "source_use_evidence_root": source_use_root,
        "observations": tuple(item for item in (availability, source_domain, qualification, fixed_authority) if item is not None),
        "subject_candidates": tuple((key, source_candidates[key]) for key in sorted(source_candidates)) + (("authority_subject", authority_candidates["authority_subject"]),),
        "subject_failures": (*source_failures, *authority_failures),
        "authority_effective_date": authority_candidates["authority_date"],
    }


def _decide_fact_join(
    *,
    occurrence_id: str,
    replace_action_root: str,
    matching_projections: tuple[dict[str, JsonValue], ...],
) -> _PhaseAObservationState:
    matching_roots = sorted(leaf_hash(_FACT_COMMITMENT_DOMAIN, projection) for projection in matching_projections)
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN, reason=FinlandActualEnactedFixedDateClosureReason.MISSING_FACT if not matching_projections else FinlandActualEnactedFixedDateClosureReason.FACT_EXACT if len(matching_projections) == 1 else FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT, domain=_FACT_JOIN_EVIDENCE_DOMAIN, schema=_FACT_JOIN_EVIDENCE_SCHEMA, values={'occurrence_id': occurrence_id, 'replace_action_root': replace_action_root, 'matching_fact_commitment_roots': matching_roots}, failures=[])


def _decide_fact_population_claim(
    *,
    claimed_root_value: str,
    computed_root: str,
    failures: list[str],
) -> _PhaseAObservationState:
    claimed_root = _phase_a_exact(claimed_root_value, None, str, 'date_facts.claimed_population_root', failures)
    return _phase_a_observation(proposition=FinlandActualEnactedFixedDateClosureProposition.CLAIMED_FACT_POPULATION_ROOT, reason=FinlandActualEnactedFixedDateClosureReason.FACT_POPULATION_CURRENT if claimed_root == computed_root else FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT, domain=_FACT_CLAIM_EVIDENCE_DOMAIN, schema=_FACT_CLAIM_EVIDENCE_SCHEMA, values={'claimed_root': claimed_root, 'computed_root': computed_root}, failures=failures)


def _not_evaluated_observation(
    proposition: FinlandActualEnactedFixedDateClosureProposition,
    blocking_reason: FinlandActualEnactedFixedDateClosureReason,
) -> _PhaseAObservationState:
    coordinates = {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: (_SOURCE_AVAILABILITY_EVIDENCE_DOMAIN, _SOURCE_AVAILABILITY_EVIDENCE_SCHEMA),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: (_SOURCE_DOMAIN_EVIDENCE_DOMAIN, _SOURCE_DOMAIN_EVIDENCE_SCHEMA),
        FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: (_OCCURRENCE_PROFILE_EVIDENCE_DOMAIN, _OCCURRENCE_PROFILE_EVIDENCE_SCHEMA),
        FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: (_QUALIFICATION_EVIDENCE_DOMAIN, _QUALIFICATION_EVIDENCE_SCHEMA),
        FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: (_FIXED_AUTHORITY_EVIDENCE_DOMAIN, _FIXED_AUTHORITY_EVIDENCE_SCHEMA),
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: (_SUBJECT_EVIDENCE_DOMAIN, _SUBJECT_EVIDENCE_SCHEMA),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: (_SOURCE_ROOT_EVIDENCE_DOMAIN, _SOURCE_ROOT_EVIDENCE_SCHEMA),
        FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: (_LAW_DATE_EVIDENCE_DOMAIN, _LAW_DATE_EVIDENCE_SCHEMA),
    }[proposition]
    return _phase_a_observation(proposition=proposition, reason=_NOT_EVALUATED_REASON_BY_PROPOSITION[proposition], domain=coordinates[0], schema=coordinates[1], values={'proposition': str(proposition), 'blocking_reason': str(blocking_reason)}, failures=[])


def _decide_relation(
    *,
    occurrence_id: str,
    replace_action_root: str,
    positive: _FinlandActualEnactedFixedDatePhaseAPositive | None,
    facts: tuple[_FinlandActualEnactedFixedDatePhaseAFactDecision, ...],
    law_wide_date_value: dt.date | None,
    global_observations: tuple[_PhaseAObservationState, ...],
) -> FinlandActualEnactedFixedDateOccurrenceRelation:
    matching_indexes = tuple(index for index, fact in enumerate(facts) if fact["occurrence_id"] == occurrence_id and fact["replace_action_root"] == replace_action_root)
    matching_projections = tuple(facts[index]["projection"] for index in matching_indexes)
    fact_join = _decide_fact_join(occurrence_id=occurrence_id, replace_action_root=replace_action_root, matching_projections=matching_projections)
    w2a_reason = global_observations[0]["reason_code"]
    source_use_root: str | None = None
    affecting_work_id, affected_work_id, write_region, source_member_order, w2a_source_root = (
        positive["affecting_work_id"] if positive is not None else None,
        positive["affected_work_id"] if positive is not None else None,
        positive["write_region"] if positive is not None else None,
        positive["source_member_order"] if positive is not None else None,
        positive["source_use_evidence_root"] if positive is not None else None,
    )
    occurrence_profile = (
        positive["occurrence_profile_observation"]
        if positive is not None and (w2a_reason is FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT or source_member_order is not None)
        else _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION, w2a_reason)
    )
    if len(matching_indexes) == 1:
        fact = facts[matching_indexes[0]]
        source_use_root = fact["source_use_evidence_root"]
        fact_states = {_PROPOSITION_BY_REASON[state["reason_code"]]: state for state in fact["observations"]}
        availability, source_domain, qualification = (
            fact_states[FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY],
            fact_states[FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION],
            fact_states[FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION],
        )
        fixed_authority = (
            fact_states[FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE]
            if qualification["reason_code"] is FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE
            and FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE in fact_states
            else _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE, qualification['reason_code'])
        )
        subject, source_root = (
            _decide_subject_agreement(affecting_work_id=affecting_work_id, subject_candidates=fact['subject_candidates'], failures=fact['subject_failures'])
            if w2a_reason is FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT and availability["reason_code"] is FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE and fixed_authority["reason_code"] is FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT
            else _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT, w2a_reason if w2a_reason is not FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT else availability["reason_code"] if availability["reason_code"] is not FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE else fixed_authority["reason_code"]),
            _decide_source_root_agreement(w2a_source_root=w2a_source_root, source_root=source_use_root)
            if w2a_reason is FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT and availability["reason_code"] is FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE
            else _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT, w2a_reason if w2a_reason is not FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT else availability["reason_code"]),
        )
        law_date = (
            _decide_law_wide_date(law_wide_date_value, fact["authority_effective_date"])
            if fixed_authority["reason_code"] is FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT
            else _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT, fixed_authority['reason_code'])
        )
    else:
        availability, qualification = (
            _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY, fact_join['reason_code']),
            _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION, fact_join['reason_code']),
        )
        source_domain, fixed_authority, subject, source_root = (
            _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION, availability['reason_code']),
            _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE, qualification['reason_code']),
            _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT, availability['reason_code']),
            _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT, availability['reason_code']),
        )
        law_date = _not_evaluated_observation(FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT, fixed_authority['reason_code'])
    local_states = (
        availability,
        source_domain,
        occurrence_profile,
        qualification,
        fixed_authority,
        subject,
        source_root,
        law_date,
        fact_join,
    )
    law_date = date.isoformat(law_wide_date_value) if type(law_wide_date_value) is date else None
    reasons = tuple(state["reason_code"] for state in (*global_observations, *local_states))
    terminal = FinlandActualEnactedFixedDateOccurrenceRelation.terminal_from_phase_a(occurrence_id=occurrence_id, replace_action_root=replace_action_root, affecting_work_id=affecting_work_id, affected_work_id=affected_work_id, write_region=write_region, source_member_order=source_member_order, source_use_evidence_root=source_use_root, law_wide_effective_date=law_date, reasons=reasons)
    return FinlandActualEnactedFixedDateOccurrenceRelation.from_phase_a(terminal=terminal, observations=tuple(state['observation'] for state in local_states))


def close_finland_actual_enacted_fixed_date_plan_input(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDateClosedInput:
    """Decide each boundary proposition and retain only its closed account."""

    if type(plan_input) is not FinlandActualEnactedFixedDatePlanInput:
        raise TypeError("closure requires the exact rich plan input")
    w2a_failures: list[str] = []
    checked = _phase_a_exact(plan_input, 'checked_handoff', FinlandCheckedCompiledExactSectionReplace, 'checked_handoff', w2a_failures)
    if checked is None:
        raise FinlandActualEnactedFixedDateClosureAdmissionError("closure requires the exact checked W2A wrapper")
    account, agreement = (
        _phase_a_exact(checked, 'account', FinlandCompiledExactSectionReplaceAccount, 'checked_handoff.account', w2a_failures),
        _phase_a_exact(checked, 'agreement', FinlandCompiledExactSectionReplaceVerificationAgreement, 'checked_handoff.agreement', w2a_failures),
    )
    binding_values = _read_w2a_binding_values(account, agreement, w2a_failures)
    if account is None and (binding_values["non_positive_terminal_total"] or binding_values["upstream_residual_terminal_total"]):
        raise FinlandActualEnactedFixedDateClosureAdmissionError("closure cannot conserve unreadable W2A collection slots")
    crosswalk_state = _extract_w2a_crosswalk(account, binding_values, w2a_failures)
    w2a_state = _decide_w2a_checked_binding(binding_values, crosswalk_state, w2a_failures)
    profile_observation = _decide_plan_profile(plan_input)
    policy_observation = _decide_policy(plan_input)
    population_failures: list[str] = []
    population = _phase_a_exact(plan_input, 'date_facts', FinlandActualEnactedFixedDateFactPopulation, 'date_facts', population_failures)
    fact_values, claimed_root_value = (), ""
    if population is not None:
        exact_facts = _phase_a_exact(population, 'facts', tuple, 'date_facts.facts', population_failures)
        if exact_facts is not None:
            fact_values = exact_facts
        claimed_root_value = _phase_a_exact(population, 'claimed_population_root', str, 'date_facts.claimed_population_root', population_failures) or ""
    law_date = _phase_a_exact(plan_input, 'law_wide_effective_date', date, 'law_wide_effective_date', population_failures, allow_none=True)
    fact_decisions = tuple(_phase_a_fact_decision(value) for value in fact_values)
    fact_projections = tuple(item["projection"] for item in fact_decisions)
    fact_population_root = leaf_hash(_FACT_POPULATION_DOMAIN, {'schema': 'lawvm.fi.actual_enacted_fixed_date_boundary_facts.v3', 'facts': sorted(fact_projections, key=canonical_json_bytes)})
    fact_claim_observation = _decide_fact_population_claim(claimed_root_value=claimed_root_value, computed_root=fact_population_root, failures=population_failures)
    population_states = (
        w2a_state["observation"],
        profile_observation,
        policy_observation,
        fact_claim_observation,
    )
    relations: list[FinlandActualEnactedFixedDateOccurrenceRelation] = []
    for pair in w2a_state["positive_pairs"]:
        positive = next((candidate for candidate in w2a_state['positives'] if (candidate['occurrence_id'], candidate['replace_action_root']) == pair), None)
        relation = _decide_relation(occurrence_id=pair[0], replace_action_root=pair[1], positive=positive, facts=fact_decisions, law_wide_date_value=law_date, global_observations=population_states)
        relations += [relation]
    positive_keys = set(w2a_state["positive_pairs"])
    residuals = list(w2a_state["residuals"])
    residuals += [
        FinlandActualEnactedFixedDateClosureResidual(reason_code=FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT if type(projection['occurrence_id']) is str and type(projection['replace_action_root']) is str else FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES, witness_commitment_root=leaf_hash(_FACT_COMMITMENT_DOMAIN, projection))
        for projection in fact_projections
        if type(projection["occurrence_id"]) is not str or type(projection["replace_action_root"]) is not str or (projection["occurrence_id"], projection["replace_action_root"]) not in positive_keys
    ]
    return FinlandActualEnactedFixedDateClosedInput.from_phase_a(w2a_binding=w2a_state['binding'], law_wide_effective_date=date.isoformat(law_date) if type(law_date) is date else None, fact_population_root=fact_population_root, population_observations=tuple(state['observation'] for state in population_states), relations=tuple(relations), input_crosswalk=w2a_state['rows'], residuals=tuple(residuals))


# _FIXED_DATE_PHASE_B_SENTINEL


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateWholeSectionWriteRegion:
    address: LegalAddress

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise FinlandActualEnactedFixedDateWriteRegionError("first fixed-date profile requires one ordinary section address")
        if self.address.root is not None or self.address.special is not None:
            raise FinlandActualEnactedFixedDateWriteRegionError("first fixed-date profile requires one ordinary section address")
        if type(self.address.ordinals) is not tuple or self.address.ordinals:
            raise FinlandActualEnactedFixedDateWriteRegionError("first fixed-date profile requires one ordinary section address")
        if type(self.address.path) is not tuple or len(self.address.path) != 1:
            raise FinlandActualEnactedFixedDateWriteRegionError("first fixed-date profile requires one ordinary section address")
        segment = self.address.path[0]
        if type(segment) is not tuple or len(segment) != 2:
            raise FinlandActualEnactedFixedDateWriteRegionError("first fixed-date profile requires one ordinary section address")
        kind, label = segment
        if type(kind) is not str or type(label) is not str:
            raise FinlandActualEnactedFixedDateWriteRegionError("first fixed-date profile requires one ordinary section address")
        if kind != "section" or not label:
            raise FinlandActualEnactedFixedDateWriteRegionError("first fixed-date profile requires one ordinary section address")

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
            any(
                type(value) is not int or value < 0
                for value in (
                    self.input_member_total,
                    self.positive_terminal_total,
                    self.non_positive_terminal_total,
                    self.upstream_residual_terminal_total,
                )
            )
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
    reason_code: FinlandActualEnactedFixedDateClosureReason
    evidence_commitment_root: str
    proposition: FinlandActualEnactedFixedDateClosureProposition = field(init=False)

    def __post_init__(self) -> None:
        if type(self.reason_code) is not FinlandActualEnactedFixedDateClosureReason:
            raise FinlandActualEnactedFixedDatePlanInvariantError("closure reason must be exactly typed")
        object.__setattr__(self, "proposition", _PROPOSITION_BY_REASON[self.reason_code])
        FinlandActualEnactedFixedDateClosedInput.require_root(self.evidence_commitment_root)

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

    def __post_init__(self) -> None:
        for value in (
            self.occurrence_id,
            self.replace_action_root,
            self.source_use_evidence_root,
        ):
            FinlandActualEnactedFixedDateClosedInput.require_root(value)
        for value in (self.affecting_work_id, self.affected_work_id):
            FinlandActualEnactedFixedDateClosedInput.require_text(value)
        if type(self.write_region) is not FinlandActualEnactedFixedDateWholeSectionWriteRegion:
            raise TypeError("included occurrence write region must be exactly typed")
        if type(self.source_member_order) is not int or self.source_member_order < 0:
            raise FinlandActualEnactedFixedDatePlanInvariantError("included occurrence source order must be non-negative")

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
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedHistoryDomain:
    occurrence_id: str
    replace_action_root: str

    def __post_init__(self) -> None:
        FinlandActualEnactedFixedDateClosedInput.require_root(self.occurrence_id)
        FinlandActualEnactedFixedDateClosedInput.require_root(self.replace_action_root)

    def projection(self) -> dict:
        labels: dict[type, str] = {
            ExcludedHistoryDomain: "excluded_history_domain",
            ExcludedApplicability: "excluded_applicability",
            UnavailableFixedDateFact: "unavailable_fixed_date_fact",
            ContradictedFixedDateFact: "contradicted_fixed_date_fact",
            InvalidBoundaryInput: "invalid_boundary_input",
        }
        try:
            label = labels[type(self)]
        except KeyError as error:
            raise FinlandActualEnactedFixedDatePlanInvariantError("non-positive terminal species is not classified") from error
        return {
            "terminal": label,
            "occurrence_id": self.occurrence_id,
            "replace_action_root": self.replace_action_root,
        }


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


type FinlandActualEnactedFixedDateOccurrenceTerminal = IncludedFixedDateOccurrence | ExcludedHistoryDomain | ExcludedApplicability | UnavailableFixedDateFact | ContradictedFixedDateFact | InvalidBoundaryInput


_RELATION_PROPOSITIONS = frozenset(
    {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION,
        FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION,
        FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION,
        FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE,
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT,
        FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT,
        FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN,
    }
)
_APPLICABLE_PROPOSITIONS_BY_TERMINAL: dict[
    type[FinlandActualEnactedFixedDateOccurrenceTerminal],
    frozenset[FinlandActualEnactedFixedDateClosureProposition],
] = {
    IncludedFixedDateOccurrence: _RELATION_PROPOSITIONS,
    ExcludedHistoryDomain: _RELATION_PROPOSITIONS,
    ExcludedApplicability: _RELATION_PROPOSITIONS,
    UnavailableFixedDateFact: _RELATION_PROPOSITIONS,
    ContradictedFixedDateFact: _RELATION_PROPOSITIONS,
    InvalidBoundaryInput: _RELATION_PROPOSITIONS,
}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateOccurrenceRelation:
    terminal: FinlandActualEnactedFixedDateOccurrenceTerminal
    observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...]
    relation_root: str = field(init=False)

    @staticmethod
    def terminal_type_for_reasons(
        reasons: tuple[FinlandActualEnactedFixedDateClosureReason, ...],
    ) -> type[FinlandActualEnactedFixedDateOccurrenceTerminal]:
        winning_category = next((category for category in ('invalid', 'unavailable', 'contradicted', 'history_excluded', 'applicability_excluded') if any((_TERMINAL_CATEGORY_BY_REASON[reason] == category for reason in reasons))), None)
        return InvalidBoundaryInput if winning_category == "invalid" else UnavailableFixedDateFact if winning_category == "unavailable" else ContradictedFixedDateFact if winning_category == "contradicted" else ExcludedHistoryDomain if winning_category == "history_excluded" else ExcludedApplicability if winning_category == "applicability_excluded" else IncludedFixedDateOccurrence

    @staticmethod
    def terminal_from_phase_a(
        *,
        occurrence_id: str,
        replace_action_root: str,
        affecting_work_id: str | None,
        affected_work_id: str | None,
        write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion | None,
        source_member_order: int | None,
        source_use_evidence_root: str | None,
        law_wide_effective_date: str | None,
        reasons: tuple[FinlandActualEnactedFixedDateClosureReason, ...],
    ) -> FinlandActualEnactedFixedDateOccurrenceTerminal:
        terminal_type = FinlandActualEnactedFixedDateOccurrenceRelation.terminal_type_for_reasons(reasons)
        if not issubclass(terminal_type, IncludedFixedDateOccurrence):
            return terminal_type(occurrence_id=occurrence_id, replace_action_root=replace_action_root)
        if affecting_work_id is None or affected_work_id is None or write_region is None or source_member_order is None or source_use_evidence_root is None or law_wide_effective_date is None:
            raise FinlandActualEnactedFixedDatePlanInvariantError("phase A classified incomplete retained facts as included")
        return IncludedFixedDateOccurrence(occurrence_id=occurrence_id, replace_action_root=replace_action_root, affecting_work_id=affecting_work_id, affected_work_id=affected_work_id, write_region=write_region, source_member_order=source_member_order, source_use_evidence_root=source_use_evidence_root)

    @classmethod
    def from_phase_a(
        cls,
        *,
        terminal: FinlandActualEnactedFixedDateOccurrenceTerminal,
        observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...],
    ) -> FinlandActualEnactedFixedDateOccurrenceRelation:
        return cls(
            terminal=terminal,
            observations=tuple(
                sorted(
                    observations,
                    key=lambda item: (item.proposition.value, item.reason_code.value),
                )
            ),
        )

    def __post_init__(self) -> None:
        if (
            type(self.terminal) not in _APPLICABLE_PROPOSITIONS_BY_TERMINAL
            or type(self.observations) is not tuple
            or any(type(item) is not FinlandActualEnactedFixedDateClosureObservation for item in self.observations)
            or (keys := [(item.proposition.value, item.reason_code.value) for item in self.observations]) != sorted(keys)
            or len(self.observations) != len({item.proposition for item in self.observations})
            or {item.proposition for item in self.observations} != _APPLICABLE_PROPOSITIONS_BY_TERMINAL[type(self.terminal)]
            or any(item.reason_code is FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT for item in self.observations)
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
    owner_ref: str | None
    source_member_order: int | None

    def __post_init__(self) -> None:
        FinlandActualEnactedFixedDateClosedInput.require_root(self.input_ref)
        if self.owner_ref is not None:
            FinlandActualEnactedFixedDateClosedInput.require_root(self.owner_ref)
        if type(self.owner_kind) is not FinlandPlanInputOwnerKind or (self.source_member_order is not None and (type(self.source_member_order) is not int or self.source_member_order < 0)):
            raise FinlandActualEnactedFixedDatePlanInvariantError("crosswalk owner or source order is invalid")
        if self.owner_kind in {
            FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL,
            FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
            FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
        } and (self.owner_ref is not None or self.source_member_order is not None):
            raise FinlandActualEnactedFixedDatePlanInvariantError("receipt-only crosswalk rows cannot invent owner identity or source order")
        if self.owner_kind is FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER and (self.owner_ref is None or self.source_member_order is None):
            raise FinlandActualEnactedFixedDatePlanInvariantError("readable non-positive rows require disposition ownership and source order")

    def sort_key(self) -> str:
        order = str(self.source_member_order) if self.source_member_order is not None else ""
        rank = {
            FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE: 0,
            FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER: 1,
            FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT: 2,
            FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL: 3,
            FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT: 4,
        }[self.owner_kind]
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
        if type(self.reason_code) is not FinlandActualEnactedFixedDateClosureReason or self.reason_code not in {
            FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
            FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
        }:
            raise FinlandActualEnactedFixedDatePlanInvariantError("closure residual has no population-level owner")
        FinlandActualEnactedFixedDateClosedInput.require_root(self.witness_commitment_root)

    def projection(self) -> dict:
        return {
            "reason_code": self.reason_code.value,
            "witness_commitment_root": self.witness_commitment_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateClosedInput:
    closure_producer_id: str = field(init=False)
    w2a_binding: FinlandActualEnactedFixedDateW2ABinding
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
    whole_work_programme: FinlandPlanComputationStatus = field(init=False)
    base_origin: FinlandPlanComputationStatus = field(init=False)
    closed_input_root: str = field(init=False)

    @classmethod
    def from_phase_a(
        cls,
        *,
        w2a_binding: FinlandActualEnactedFixedDateW2ABinding,
        law_wide_effective_date: str | None,
        fact_population_root: str,
        population_observations: tuple[FinlandActualEnactedFixedDateClosureObservation, ...],
        relations: tuple[FinlandActualEnactedFixedDateOccurrenceRelation, ...],
        input_crosswalk: tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...],
        residuals: tuple[FinlandActualEnactedFixedDateClosureResidual, ...],
    ) -> FinlandActualEnactedFixedDateClosedInput:
        return cls(
            w2a_binding=w2a_binding,
            law_wide_effective_date=law_wide_effective_date,
            fact_population_root=fact_population_root,
            population_observations=tuple(
                sorted(
                    population_observations,
                    key=lambda item: (item.proposition.value, item.reason_code.value),
                )
            ),
            relations=relations,
            input_crosswalk=tuple(sorted(input_crosswalk, key=FinlandActualEnactedFixedDateInputCrosswalkRow.sort_key)),
            residuals=tuple(
                sorted(
                    residuals,
                    key=lambda item: (item.reason_code.value, item.witness_commitment_root),
                )
            ),
        )

    @staticmethod
    def terminal_identity(
        terminal: IncludedFixedDateOccurrence | ExcludedHistoryDomain | ExcludedApplicability | UnavailableFixedDateFact | ContradictedFixedDateFact | InvalidBoundaryInput,
    ) -> tuple[str, str]:
        return terminal.occurrence_id, terminal.replace_action_root

    @staticmethod
    def require_root(value: str) -> None:
        if type(value) is not str or len(value) != 71 or not value.startswith("sha256:") or any(character not in "0123456789abcdef" for character in value[7:]):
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

    def __post_init__(self) -> None:
        if type(self.w2a_binding) is not FinlandActualEnactedFixedDateW2ABinding:
            raise TypeError("closed input W2A binding must be exactly typed")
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
        if [item.proposition.value for item in self.population_observations] != sorted(item.value for item in _POPULATION_PROPOSITIONS):
            raise FinlandActualEnactedFixedDatePlanInvariantError("population observations are not the exact proposition set")
        if [item.sort_key() for item in self.input_crosswalk] != sorted(item.sort_key() for item in self.input_crosswalk):
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed crosswalk must be canonical")
        self.canonical_relations()
        object.__setattr__(
            self,
            "profile_root",
            next(item.evidence_commitment_root for item in self.population_observations if item.proposition is FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE),
        )
        object.__setattr__(
            self,
            "policy_root",
            next(item.evidence_commitment_root for item in self.population_observations if item.proposition is FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY),
        )
        owner_totals = {kind: sum(row.owner_kind is kind for row in self.input_crosswalk) for kind in FinlandPlanInputOwnerKind}
        expected_crosswalk = self.w2a_binding.input_member_total + self.w2a_binding.upstream_residual_terminal_total
        if (
            len(self.relations) != self.w2a_binding.positive_terminal_total
            or len(self.input_crosswalk) != expected_crosswalk
            or owner_totals[FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE] != self.w2a_binding.positive_terminal_total
            or (owner_totals[FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER] + owner_totals[FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT]) != self.w2a_binding.non_positive_terminal_total
            or (owner_totals[FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL] + owner_totals[FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT]) != self.w2a_binding.upstream_residual_terminal_total
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError(f"closed input does not conserve its W2A denominator: relations={len(self.relations)}/{self.w2a_binding.positive_terminal_total}, crosswalk={len(self.input_crosswalk)}/{expected_crosswalk}")
        positive_orders = {
            (row.input_ref, row.owner_ref): row.source_member_order
            for row in self.input_crosswalk
            if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
        }
        for relation in self.relations:
            terminal = relation.terminal
            if type(terminal) is IncludedFixedDateOccurrence and positive_orders[self.terminal_identity(terminal)] != terminal.source_member_order:
                raise FinlandActualEnactedFixedDatePlanInvariantError("included terminal and positive crosswalk source orders disagree")
        unreadable_roots = [
            row.input_ref
            for row in self.input_crosswalk
            if row.owner_kind
            in {
                FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
                FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
            }
        ]
        wrong_residual_roots = [residual.witness_commitment_root for residual in self.residuals if residual.reason_code is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES]
        if any(unreadable_roots.count(root) != wrong_residual_roots.count(root) for root in set(unreadable_roots)):
            raise FinlandActualEnactedFixedDatePlanInvariantError("unreadable W2A slot receipts and residuals disagree")
        for relation in self.relations:
            self.validate_relation_terminal(relation)
        object.__setattr__(self, "closure_producer_id", _CLOSURE_PRODUCER_ID)
        object.__setattr__(self, "whole_work_programme", FinlandPlanComputationStatus.NOT_COMPUTED)
        object.__setattr__(self, "base_origin", FinlandPlanComputationStatus.NOT_COMPUTED)
        object.__setattr__(self, "event_population_root", leaf_hash(_EMPTY_EVENT_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_events.v2", "count": 0}))
        object.__setattr__(self, "migration_population_root", leaf_hash(_EMPTY_MIGRATION_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_migrations.v2", "count": 0}))
        object.__setattr__(self, "committed_contribution_population_root", leaf_hash(_EMPTY_CONTRIBUTION_DOMAIN, {"schema": "lawvm.fi.actual_enacted_fixed_date_contributions.v2", "count": 0}))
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
        reasons_by_proposition = {item.proposition: item.reason_code for item in observations}
        self.validate_not_evaluated(relation, reasons_by_proposition)
        expected_type = FinlandActualEnactedFixedDateOccurrenceRelation.terminal_type_for_reasons(tuple(item.reason_code for item in observations))
        terminal = relation.terminal
        date_reason = reasons_by_proposition[FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT]
        if date_reason in _LAW_WIDE_DATE_EVALUATED_REASONS and not _LAW_WIDE_DATE_PRESENCE_REASON_ALLOWED[(self.law_wide_effective_date is not None, date_reason)]:
            raise FinlandActualEnactedFixedDatePlanInvariantError("law-wide date presence disagrees with its evaluated reason")
        if type(terminal) is IncludedFixedDateOccurrence and (self.law_wide_effective_date is None or date_reason is not FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES):
            raise FinlandActualEnactedFixedDatePlanInvariantError("included terminal requires an agreeing present law-wide date")
        if type(terminal) is not expected_type or (expected_type is IncludedFixedDateOccurrence and any(item.reason_code not in _SUCCESS_REASONS for item in observations)):
            raise FinlandActualEnactedFixedDatePlanInvariantError("relation terminal disagrees with proposition precedence")

    def validate_not_evaluated(
        self,
        relation: FinlandActualEnactedFixedDateOccurrenceRelation,
        reasons: dict[
            FinlandActualEnactedFixedDateClosureProposition,
            FinlandActualEnactedFixedDateClosureReason,
        ],
    ) -> None:
        w2a_current, fact_exact, source_available, qualification_fixed, authority_coherent = (
            reasons[FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING] is FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT,
            reasons[FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN] is FinlandActualEnactedFixedDateClosureReason.FACT_EXACT,
            reasons[FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY] is FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE,
            reasons[FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION] is FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE,
            reasons[FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE] is FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT,
        )
        positive_row = next(row for row in self.input_crosswalk if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE and (row.input_ref, row.owner_ref) == self.terminal_identity(relation.terminal))
        checks = (
            (FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY, not fact_exact),
            (FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION, not source_available),
            (
                FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION,
                reasons[FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING] is not FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT and positive_row.source_member_order is None,
            ),
            (FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION, not fact_exact),
            (FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE, not qualification_fixed),
            (
                FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT,
                not (w2a_current and source_available and authority_coherent),
            ),
            (
                FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT,
                not (w2a_current and source_available),
            ),
            (FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT, not authority_coherent),
        )
        if any((reasons[proposition] is _NOT_EVALUATED_REASON_BY_PROPOSITION[proposition]) != prerequisite_blocked for proposition, prerequisite_blocked in checks):
            raise FinlandActualEnactedFixedDatePlanInvariantError("not-evaluated observation and blocking prerequisite disagree")

    def projection(self) -> dict:
        return {
            "schema": "lawvm.fi.actual_enacted_fixed_date_closed_input.v3",
            "closure_producer_id": self.closure_producer_id,
            "w2a_binding": self.w2a_binding.projection(),
            "profile_root": self.profile_root,
            "policy_root": self.policy_root,
            "law_wide_effective_date": self.law_wide_effective_date,
            "fact_population_root": self.fact_population_root,
            "population_observations": [item.projection() for item in self.population_observations],
            "relations": [{**item.projection(), "relation_root": item.relation_root} for item in self.canonical_relations()],
            "input_crosswalk": [item.projection() for item in self.input_crosswalk],
            "residuals": [item.projection() for item in self.residuals],
            "event_population_root": self.event_population_root,
            "migration_population_root": self.migration_population_root,
            "committed_contribution_population_root": self.committed_contribution_population_root,
            "whole_work_programme": self.whole_work_programme.value,
            "base_origin": self.base_origin.value,
        }

    def assert_integrity(self) -> None:
        if leaf_hash(_CLOSED_INPUT_DOMAIN, self.projection()) != self.closed_input_root or any(leaf_hash(_RELATION_DOMAIN, relation.projection()) != relation.relation_root for relation in self.relations):
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed input commitment changed after closure")

    def canonical_relations(self) -> tuple[FinlandActualEnactedFixedDateOccurrenceRelation, ...]:
        identities = [self.terminal_identity(item.terminal) for item in self.relations]
        positive_rows = tuple(
            (row.input_ref, row.owner_ref)
            for row in self.input_crosswalk
            if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
        )
        if len(identities) != len(set(identities)) or len(positive_rows) != len(identities) or set(positive_rows) != set(identities):
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed relations or positive crosswalk are not a bijection")
        relations_by_identity: dict[tuple[str, str | None], FinlandActualEnactedFixedDateOccurrenceRelation] = {
            self.terminal_identity(item.terminal): item for item in self.relations
        }
        return tuple(
            relations_by_identity[(row.input_ref, row.owner_ref)]
            for row in self.input_crosswalk
            if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
        )

    def build_plan(self) -> FinlandActualEnactedFixedDatePlan:
        included = tuple(relation.terminal for relation in self.canonical_relations() if type(relation.terminal) is IncludedFixedDateOccurrence)
        if included and self.law_wide_effective_date is None:
            raise FinlandActualEnactedFixedDatePlanInvariantError("included membership lacks the law-wide date")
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
            "profile_id": _PLAN_PROFILE_ID,
            "profile_root": self.profile_root,
            "policy_root": self.policy_root,
            "members": [member.projection() for member in members],
            "membership_root": membership_root,
            "serialization_root": serialization_root,
            "waves": [wave.projection() for wave in waves],
            "wave_root": wave_root,
        }
        return FinlandActualEnactedFixedDatePlan(
            profile_id=_PLAN_PROFILE_ID,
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
        population_categories = {_TERMINAL_CATEGORY_BY_REASON[item.reason_code] for item in self.population_observations}
        return FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED if ContradictedFixedDateFact in terminal_types or "contradicted" in population_categories else FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE if (UnavailableFixedDateFact in terminal_types or InvalidBoundaryInput in terminal_types or "unavailable" in population_categories or "invalid" in population_categories or self.residuals) else FinlandActualEnactedFixedDatePlanResultReason.PRODUCED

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
        relations = self.canonical_relations()
        coverage, relation_root, plan_root = (
            self.coverage(plan),
            leaf_hash(
                _RELATION_DOMAIN + ".population.v1",
                {
                    "schema": "lawvm.fi.actual_enacted_fixed_date_relation_population.v1",
                    "relation_roots": [item.relation_root for item in relations],
                    "residuals": [item.projection() for item in self.residuals],
                },
            ),
            plan.plan_value_root if reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED else None,
        )
        projection: dict[str, JsonValue] = {
            "schema": "lawvm.fi.actual_enacted_fixed_date_plan_account.v3",
            "producer_id": _PLAN_PRODUCER_ID,
            "result_reason": reason.value,
            "closed_input_root": self.closed_input_root,
            "relation_account_root": relation_root,
            "plan_value_root": plan_root,
            "coverage": coverage.projection(),
            "relation_roots": [item.relation_root for item in relations],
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
            relations=relations,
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
        return PlanContradicted(account=account) if reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED else PlanUnavailable(account=account) if reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE else Produced(plan=plan, account=account)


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
        if type(self.write_region) is not FinlandActualEnactedFixedDateWholeSectionWriteRegion or type(self.source_member_order) is not int or self.source_member_order < 0:
            raise FinlandActualEnactedFixedDatePlanInvariantError("plan member region or source order is invalid")
        FinlandActualEnactedFixedDateClosedInput.require_date(self.effective_date)

    @classmethod
    def from_terminal(
        cls,
        terminal: IncludedFixedDateOccurrence,
        effective_date: str,
    ) -> FinlandActualEnactedFixedDatePlanMember:
        return cls(
            member_ref=leaf_hash(
                _MEMBER_REF_DOMAIN,
                {
                    "schema": "lawvm.fi.actual_enacted_fixed_date_member_ref.v3",
                    "occurrence_id": terminal.occurrence_id,
                    "replace_action_root": terminal.replace_action_root,
                },
            ),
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
        if type(self.member_refs) is not tuple or not self.member_refs or type(self.effective_dates) is not tuple or len(self.effective_dates) != 1:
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
            or self.w2a_positive_total
            != sum(
                (
                    self.included_total,
                    self.history_excluded_total,
                    self.applicability_excluded_total,
                    self.unavailable_total,
                    self.contradicted_total,
                    self.invalid_total,
                )
            )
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
        for root in (
            self.profile_root,
            self.policy_root,
            self.membership_root,
            self.serialization_root,
            self.wave_root,
            self.plan_value_root,
        ):
            FinlandActualEnactedFixedDateClosedInput.require_root(root)
        if type(self.members) is not tuple or any(type(item) is not FinlandActualEnactedFixedDatePlanMember for item in self.members) or type(self.waves) is not tuple or any(type(item) is not FinlandActualEnactedFixedDateWave for item in self.waves) or (keys := [(item.source_member_order, item.occurrence_id, item.replace_action_root) for item in self.members]) != sorted(keys) or len(self.waves) != (1 if self.members else 0):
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
        if type(self.result_reason) is not FinlandActualEnactedFixedDatePlanResultReason or type(self.coverage) is not FinlandActualEnactedFixedDatePlanCoverage:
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
class FinlandActualEnactedFixedDateProgrammeReceipt:
    """Whole-work programme and checked history supplied to the planner.

    The closed input still carries ``NOT_COMPUTED``. This receipt is not
    hashed into the closed-input, plan, or account roots. ``source_owned_closure``
    is a ``SourceOwnedProgrammeClosure`` or none. Its retained date is copied
    onto the programme consumption. It is not commencement, an effective
    state, or a legal-state value, and its absence is not a proved vacancy.
    ``sentence3_supersession_observation`` is the record the whole-work
    receipt already carries. It is not a date, commencement, or effective
    state, and a missing observation is not a proved vacancy.
    """

    programme: "WholeWorkOriginalConsumption"
    history_account: "TimelineCheckedTransitionHistoryInputAccount | None" = None
    source_owned_closure: "SourceOwnedProgrammeClosure | None" = None
    sentence3_supersession_observation: "SpanSupersessionRecord | None" = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Produced:
    plan: FinlandActualEnactedFixedDatePlan
    account: FinlandActualEnactedFixedDatePlanAccount
    programme_consumption: "EffectiveTimeProgrammeConsumption | None" = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlanUnavailable:
    account: FinlandActualEnactedFixedDatePlanAccount
    programme_consumption: "EffectiveTimeProgrammeConsumption | None" = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlanContradicted:
    account: FinlandActualEnactedFixedDatePlanAccount
    programme_consumption: "EffectiveTimeProgrammeConsumption | None" = None


type FinlandActualEnactedFixedDatePlanResult = Produced | PlanUnavailable | PlanContradicted


def produce_finland_actual_enacted_fixed_date_plan(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
    *,
    whole_work_programme: FinlandActualEnactedFixedDateProgrammeReceipt | None = None,
) -> FinlandActualEnactedFixedDatePlanResult:
    """Exact-check and dispatch the closed first-profile population.

    With a programme receipt and its checked history, the result carries one
    programme/history projection. That projection is not a legal-state value.
    An optional source-owned closure is copied onto that consumption. Without
    that history, the result stays the closed plan and does not publish a
    missing-history withhold.
    """

    if type(closed_input) is not FinlandActualEnactedFixedDateClosedInput:
        raise TypeError("planner requires the exact closed input")
    product = closed_input.produce()
    if whole_work_programme is None:
        return product
    if type(whole_work_programme) is not FinlandActualEnactedFixedDateProgrammeReceipt:
        raise TypeError("planner requires the whole-work programme receipt")
    from dataclasses import replace
    from lawvm.finland.effective_time_programme_consumption import (
        assemble_effective_time_programme_consumption,
    )

    consumption = assemble_effective_time_programme_consumption(
        programme=whole_work_programme.programme,
        plan_result=product,
        history_account=whole_work_programme.history_account,
        source_owned_closure=whole_work_programme.source_owned_closure,
        sentence3_supersession_observation=whole_work_programme.sentence3_supersession_observation,
    )
    if consumption is None:
        return product
    return replace(product, programme_consumption=consumption)
