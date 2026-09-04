"""Internal Finland actual-enacted fixed-date planning account.

This module consumes one checked exact-section Replace handoff and produces a
closed, nonauthorizing plan account.  It joins already-owned typed source and
temporal facts; it does not parse source text, accept legacy operations, read
mutable legal state, bind targets, apply mutations, or write history/PIT.

The retained same-date conflict relation is general, but conflict is not
realizable inside this single-handoff whole-section profile: equal write
regions require duplicate member labels, which the upstream handoff rejects,
and identity-distinct whole sections cannot contain one another. Cross-source
same-date conflict belongs to the whole-work programme recorded here as
``NOT_COMPUTED``. Consequently the typed ``Withheld`` arm is retained for the
closed algebra but is unreachable in this profile until a withholding input
owner exists.
"""

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import combinations
from typing import final

from lawvm.core.branch_authority import (
    BranchContext,
    COMMENCED_STATUS,
    DEFAULT_ENACTED_CONTEXT,
    ENACTED_AUTHORITY,
    UNKNOWN_AUTHORITY_CONTEXT,
)
from lawvm.core.canonical_intent import NodeTarget
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    freeze_mapping,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.temporal import (
    ActivationRule,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalEventKind,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.timeline_temporal_events import (
    TemporalStandaloneEvent,
    temporal_event_execution_date,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    ConservedUpstreamResidual,
    FinlandCompiledApplicabilityStatus,
    FinlandCompiledContextualBindingNeed,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledExactSectionReplaceConstruction,
    FinlandCompiledExactSectionReplaceOccurrence,
    FinlandCompiledExactSectionReplaceSource,
    FinlandCompiledExactSectionReplaceSourceClaims,
    FinlandCompiledLineageStatus,
    FinlandCompiledOccurrenceCoverage,
    FinlandCompiledSourceTemporalStatus,
    NonPositiveMember,
)
from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffectPopulation
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.effective_date_authority import (
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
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
from lawvm.finland.metadata import FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID
from lawvm.finland.process_acquisition import (
    FI_SOURCE_WITNESS_PROJECTION_RULE_ID,
    FiSourceWitnessProjection,
)
from lawvm.finland.process_result_builder import (
    FinlandCheckedCompiledExactSectionReplace,
    ProcessResultBuilder,
)
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.source_revision_physical_occurrence import (
    FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY,
    FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE,
    FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR,
    FinlandSourceFormulaOccurrenceAccount,
    FinlandSourceFormulaOccurrenceProfile,
)
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import (
    Availability,
    Locator,
    LogicalKind,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceLocatorRef,
    SourceUnit,
)


_PLAN_PROFILE_ID = "lawvm.fi.actual_enacted_fixed_date_plan.v1"
_PLAN_PRODUCER_ID = "lawvm.finland.actual_enacted_fixed_date_plan_producer.v1"
_JOIN_RULE_ID = "fi.actual_enacted_fixed_date_occurrence_join.v1"
_DEPENDENCY_RULE_ID = "fi.actual_enacted_fixed_date.same_date_dependency.v1"
_CONFLICT_RULE_ID = "fi.actual_enacted_fixed_date.overlapping_write_region.v1"
_INPUT_SUBJECT_DOMAIN = "fi.actual_enacted_fixed_date_plan.input_subject.v3"
_INPUT_CARRIER_DOMAIN = "fi.actual_enacted_fixed_date_plan.input_carrier.v4"
_JOIN_FACT_POPULATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.join_facts.v1"
_JOIN_DOMAIN = "fi.actual_enacted_fixed_date_plan.occurrence_join.v1"
_OCCURRENCE_TERMINAL_DOMAIN = "fi.actual_enacted_fixed_date_plan.occurrence_terminal.v1"
_EVENT_POPULATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.event_population.v1"
_EVENT_TERMINAL_DOMAIN = "fi.actual_enacted_fixed_date_plan.event_terminal.v1"
_MEMBER_REF_DOMAIN = "fi.actual_enacted_fixed_date_plan.member_ref.v2"
_MEMBERSHIP_DOMAIN = "fi.actual_enacted_fixed_date_plan.membership.v1"
_DEPENDENCY_DOMAIN = "fi.actual_enacted_fixed_date_plan.dependencies.v1"
_CONFLICT_DOMAIN = "fi.actual_enacted_fixed_date_plan.conflicts.v1"
_WAVE_DOMAIN = "fi.actual_enacted_fixed_date_plan.waves.v1"
_LINEARIZATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.linearization.v1"
_PLAN_VALUE_DOMAIN = "fi.actual_enacted_fixed_date_plan.value.v1"
_PLAN_ACCOUNT_DOMAIN = "fi.actual_enacted_fixed_date_plan.account.v2"
_INPUT_CROSSWALK_DOMAIN = "fi.actual_enacted_fixed_date_plan.input_crosswalk.v1"
_EMPTY_MIGRATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.migrations.v1"
_EMPTY_CONTRIBUTION_DOMAIN = "fi.actual_enacted_fixed_date_plan.contributions.v1"
_POLICY_DOMAIN = "fi.actual_enacted_fixed_date_plan.policy.v1"
_EVENT_REF_DOMAIN = "fi.actual_enacted_fixed_date_plan.event_ref.v1"
_FI_SOURCE_LANE = "finlex_farchive_cache"
_MAX_PLAN_UNITS = 128


def _require_text(value: str, field_name: str, maximum: int = 400) -> str:
    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or len(value) > maximum
    ):
        raise ValueError(f"{field_name} must be bounded exact non-blank text")
    return value


def _require_root(value: str, field_name: str) -> str:
    if (
        type(value) is not str
        or len(value) != 71
        or not value.startswith("sha256:")
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _require_date(value: str, field_name: str) -> str:
    _require_text(value, field_name, 10)
    try:
        parsed = dt.date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{field_name} must be an exact ISO date") from error
    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} must be an exact ISO date")
    return value


def _address_projection(address: LegalAddress) -> dict[str, JsonValue]:
    if type(address) is not LegalAddress:
        raise TypeError("plan address must be exactly LegalAddress")
    return {
        "root": address.root,
        "path": [list(segment) for segment in address.path],
        "ordinals": [list(pair) for pair in address.ordinals],
        "special": address.special.value if address.special is not None else None,
    }


def _activation_projection(rule: ActivationRule) -> dict[str, JsonValue]:
    if type(rule) is not ActivationRule:
        raise TypeError("plan activation rule must be exactly ActivationRule")
    return {
        "kind": rule.kind,
        "effective_date": rule.effective_date,
        "condition_ref": rule.condition_ref,
        "raw_text": rule.raw_text,
    }


def _policy_projection(policy: BranchContext) -> dict[str, JsonValue]:
    if type(policy) is not BranchContext:
        raise TypeError("plan policy must be exactly BranchContext")
    return {
        "authority_layer": policy.authority_layer,
        "legal_status": policy.legal_status,
        "branch_id": policy.branch_id,
        "scenario_id": policy.scenario_id,
    }


def _policy_root(policy: BranchContext) -> str:
    return leaf_hash(_POLICY_DOMAIN, _policy_projection(policy))


def _authority_projection(
    authority: FixedEntryIntoForceAuthority,
) -> dict[str, JsonValue]:
    if type(authority) is not FixedEntryIntoForceAuthority:
        raise TypeError("fixed-date authority must be exactly typed")
    return {
        "source_ref": authority.source_ref,
        "source_locator": authority.source_locator,
        "clause_text": authority.clause_text,
        "surface_rule_id": authority.surface_rule_id,
        "scope": authority.scope.value,
        "temporal_shape": authority.temporal_shape.value,
        "effective_date": authority.effective_date.isoformat(),
        "activation_rule": _activation_projection(authority.activation_rule),
        "source_anchor": authority.source_anchor.as_jsonable(),
        "excluded_target_state_commencements": [
            _excluded_target_state_projection(exclusion)
            for exclusion in authority.excluded_target_state_commencements
        ],
        "rule_id": authority.rule_id,
    }


def _excluded_target_state_projection(
    exclusion: ExcludedTargetStateCommencement,
) -> dict[str, JsonValue]:
    if type(exclusion) is not ExcludedTargetStateCommencement:
        raise TypeError("fixed-date exclusion must be exactly typed")
    return {
        "source_locator": exclusion.source_locator,
        "clause_text": exclusion.clause_text,
        "surface_rule_id": exclusion.surface_rule_id,
        "scope": exclusion.scope.value,
        "source_anchor": exclusion.source_anchor.as_jsonable(),
        "rule_id": exclusion.rule_id,
    }


def _cross_source_commencement_projection(
    trigger: CrossSourceCommencementTrigger | None,
) -> JsonValue:
    if trigger is None:
        return None
    if type(trigger) is not CrossSourceCommencementTrigger:
        raise TypeError("cross-source trigger must be exactly typed")
    return {
        "target_statute_id": trigger.target_statute_id,
        "target_instrument_id": trigger.target_instrument_id,
        "trigger_source_ref": trigger.trigger_source_ref,
        "trigger_source_provision_ref": trigger.trigger_source_provision_ref,
        "clause_text": trigger.clause_text,
        "effective_date": trigger.effective_date.isoformat(),
        "source_anchor": trigger.source_anchor.as_jsonable(),
        "activation_rule": _activation_projection(trigger.activation_rule),
        "rule_id": trigger.rule_id,
    }


def _cross_act_change_projection(
    change: CrossActCommencementChange | None,
) -> JsonValue:
    if change is None:
        return None
    if type(change) is not CrossActCommencementChange:
        raise TypeError("cross-act commencement change must be exactly typed")
    return {
        "source_ref": change.source_ref,
        "target_statute": change.target_statute,
        "default_effective_date": change.default_effective_date.isoformat(),
        "target_address": _address_projection(change.target_address),
        "exception_effective_date": change.exception_effective_date.isoformat(),
        "exception_temporal_qualifier": change.exception_temporal_qualifier.value,
        "schedule_clause_text": change.schedule_clause_text,
        "source_locator": change.source_locator,
        "source_anchor": change.source_anchor.as_jsonable(),
        "operative_clause_text": change.operative_clause_text,
        "operative_verb": change.operative_verb.value,
        "operative_verb_text": change.operative_verb_text,
        "operative_source_locator": change.operative_source_locator,
        "operative_source_anchor": change.operative_source_anchor.as_jsonable(),
        "affected_document_href": change.affected_document_href,
        "affected_document_source_locator": (
            change.affected_document_source_locator
        ),
        "affected_document_source_anchor": (
            change.affected_document_source_anchor.as_jsonable()
        ),
        "rule_id": change.rule_id,
    }


def _cross_act_residual_projection(
    residual: CrossActCommencementResidual | None,
) -> JsonValue:
    if residual is None:
        return None
    if type(residual) is not CrossActCommencementResidual:
        raise TypeError("cross-act commencement residual must be exactly typed")
    return {
        "source_ref": residual.source_ref,
        "reason_code": residual.reason_code,
        "clause_snippet": residual.clause_snippet,
        "source_locator": residual.source_locator,
        "replay_authorized": residual.replay_authorized,
    }


def _qualification_projection(
    qualification: FixedEntryIntoForceQualification | None,
) -> JsonValue:
    if qualification is None:
        return None
    if type(qualification) is not FixedEntryIntoForceQualification:
        raise TypeError("fixed-date qualification must be exactly typed")
    return {
        "qualification_status": qualification.qualification_status.value,
        "reason_code": qualification.reason_code,
        "clause_snippet": qualification.clause_snippet,
        "authority": (
            _authority_projection(qualification.authority)
            if qualification.authority is not None
            else None
        ),
        "cross_source_commencement_trigger": (
            _cross_source_commencement_projection(
                qualification.cross_source_commencement_trigger
            )
        ),
        "cross_act_commencement_change": _cross_act_change_projection(
            qualification.cross_act_commencement_change
        ),
        "cross_act_commencement_residual": _cross_act_residual_projection(
            qualification.cross_act_commencement_residual
        ),
    }


def _temporal_authority_projection(
    authority: AmendmentTemporalAuthority | None,
) -> JsonValue:
    if authority is None:
        return None
    if type(authority) is not AmendmentTemporalAuthority:
        raise TypeError("amendment temporal authority must be exactly typed")
    return {
        "effective_date": (
            authority.effective_date.isoformat()
            if authority.effective_date is not None
            else None
        ),
        "expiry_date": (
            authority.expiry_date.isoformat()
            if authority.expiry_date is not None
            else None
        ),
        "issue_date": (
            authority.issue_date.isoformat()
            if authority.issue_date is not None
            else None
        ),
        "effective_step": authority.effective_step,
        "primary_activation_rule": _activation_projection(
            authority.primary_activation_rule
        ),
        "typed_contingent": authority.typed_contingent,
        "fixed_entry_into_force_authority": (
            _authority_projection(authority.fixed_entry_into_force_authority)
            if authority.fixed_entry_into_force_authority is not None
            else None
        ),
        "cross_source_commencement_trigger": (
            _cross_source_commencement_projection(
                authority.cross_source_commencement_trigger
            )
        ),
    }


def _source_projection(
    projection: FiSourceWitnessProjection | None,
) -> JsonValue:
    if projection is None:
        return None
    if type(projection) is not FiSourceWitnessProjection:
        raise TypeError("source projection must be exactly typed")
    record = projection.record
    return {
        "source_statute": projection.source_statute,
        "record": (
            {
                "source_record": record.source_record.to_canonical_dict(),
                "source_unit": record.source_unit.to_canonical_dict(),
                "manifestation": record.manifestation.to_canonical_dict(),
                "lane_selection": {
                    "rule_id": record.lane_selection.rule_id,
                    "phase": record.lane_selection.phase,
                    "reason": record.lane_selection.reason,
                    "selected_lane": record.lane_selection.selected_lane,
                    "selected_locator": record.lane_selection.selected_locator,
                    "blocking": record.lane_selection.blocking,
                    "strict_disposition": record.lane_selection.strict_disposition,
                    "quirks_disposition": (
                        record.lane_selection.quirks_disposition.value
                    ),
                    "detail": dict(record.lane_selection.detail),
                    "attempts": [
                        {
                            "lane": attempt.lane,
                            "locator": attempt.locator,
                            "lane_attempt_status": attempt.lane_attempt_status,
                            "detail": dict(attempt.detail),
                        }
                        for attempt in record.lane_selection.attempts
                    ],
                },
                "residuals": [
                    residual.to_canonical_dict() for residual in record.residuals
                ],
                "record_leaf_hash": record.record_leaf_hash,
            }
            if record is not None
            else None
        ),
        "residuals": [
            residual.to_canonical_dict() for residual in projection.residuals
        ],
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanProfile:
    """Closed Finland profile; changed values denote a coherent other domain."""

    profile_id: str = _PLAN_PROFILE_ID
    jurisdiction: str = "FI"
    source_lane: str = _FI_SOURCE_LANE
    logical_kind: str = LogicalKind.ACT_XML.value
    source_role: str = SourceRole.AMENDMENT.value
    artifact_kind: str = "amendment_xml"
    media_type: str = "application/xml"
    source_extraction_profile_id: str = FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE
    source_construction_family: str = FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY
    source_occurrence_discriminator: str = (
        FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR
    )
    source_selection_rule_id: str = FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID
    source_witness_extraction_profile: str = (
        FI_SOURCE_WITNESS_PROJECTION_RULE_ID
    )

    def __post_init__(self) -> None:
        for field_name, value in (
            ("profile_id", self.profile_id),
            ("jurisdiction", self.jurisdiction),
            ("source_lane", self.source_lane),
            ("logical_kind", self.logical_kind),
            ("source_role", self.source_role),
            ("artifact_kind", self.artifact_kind),
            ("media_type", self.media_type),
            ("source_extraction_profile_id", self.source_extraction_profile_id),
            ("source_construction_family", self.source_construction_family),
            (
                "source_occurrence_discriminator",
                self.source_occurrence_discriminator,
            ),
            ("source_selection_rule_id", self.source_selection_rule_id),
            (
                "source_witness_extraction_profile",
                self.source_witness_extraction_profile,
            ),
        ):
            _require_text(value, f"plan profile {field_name}")


FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE = (
    FinlandActualEnactedFixedDatePlanProfile()
)


def _profile_projection(
    profile: FinlandActualEnactedFixedDatePlanProfile,
) -> dict[str, JsonValue]:
    if type(profile) is not FinlandActualEnactedFixedDatePlanProfile:
        raise TypeError("plan profile must be exactly typed")
    return {
        "profile_id": profile.profile_id,
        "jurisdiction": profile.jurisdiction,
        "source_lane": profile.source_lane,
        "logical_kind": profile.logical_kind,
        "source_role": profile.source_role,
        "artifact_kind": profile.artifact_kind,
        "media_type": profile.media_type,
        "source_extraction_profile_id": profile.source_extraction_profile_id,
        "source_construction_family": profile.source_construction_family,
        "source_occurrence_discriminator": profile.source_occurrence_discriminator,
        "source_selection_rule_id": profile.source_selection_rule_id,
        "source_witness_extraction_profile": (
            profile.source_witness_extraction_profile
        ),
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateSourceUnitSnapshot:
    """Canonical immutable source-unit input with exact typed restoration."""

    manifestation_id: str
    source_record_id: str
    work_id: str
    source_role: str
    extraction_profile: str
    canonical_text: str
    source_locator: SourceLocatorRef
    text_profile: str
    semantic_metadata: FrozenDict | None
    normalization_facts: tuple[str, ...]
    schema: str

    @classmethod
    def capture(
        cls,
        source_unit: SourceUnit,
    ) -> "FinlandActualEnactedFixedDateSourceUnitSnapshot":
        if type(source_unit) is not SourceUnit:
            raise TypeError("source-unit snapshot requires exactly SourceUnit")
        metadata = source_unit.semantic_metadata
        if metadata is not None and type(metadata) not in (dict, FrozenDict):
            raise TypeError(
                "source-unit snapshot metadata must be an exact JSON mapping or absent"
            )
        return cls(
            manifestation_id=source_unit.manifestation_id,
            source_record_id=source_unit.source_record_id,
            work_id=source_unit.work_id,
            source_role=source_unit.source_role,
            extraction_profile=source_unit.extraction_profile,
            canonical_text=source_unit.canonical_text,
            source_locator=source_unit.source_locator,
            text_profile=source_unit.text_profile,
            semantic_metadata=(
                freeze_mapping(metadata, path="plan_input.source_unit.semantic_metadata")
                if metadata is not None
                else None
            ),
            normalization_facts=tuple(source_unit.normalization_facts),
            schema=source_unit.schema,
        )

    def restore(self) -> SourceUnit:
        metadata: dict[str, JsonValue] | None = None
        if self.semantic_metadata is not None:
            restored = json.loads(canonical_json_bytes(self.semantic_metadata))
            if type(restored) is not dict:
                raise TypeError("retained source-unit metadata did not restore as a dict")
            metadata = restored
        return SourceUnit(
            manifestation_id=self.manifestation_id,
            source_record_id=self.source_record_id,
            work_id=self.work_id,
            source_role=self.source_role,
            extraction_profile=self.extraction_profile,
            canonical_text=self.canonical_text,
            source_locator=self.source_locator,
            text_profile=self.text_profile,
            semantic_metadata=metadata,
            normalization_facts=self.normalization_facts,
            schema=self.schema,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateSourceWitnessRecordSnapshot:
    """Deeply immutable retained projection of one source-witness record."""

    source_record: SourceRecord
    source_unit: FinlandActualEnactedFixedDateSourceUnitSnapshot
    manifestation: SourceManifestation
    lane_selection: SourceLaneSelectionEvidence

    @classmethod
    def capture(
        cls,
        record: SourceWitnessRecord,
    ) -> "FinlandActualEnactedFixedDateSourceWitnessRecordSnapshot":
        if type(record) is not SourceWitnessRecord:
            raise TypeError("source-witness snapshot requires exactly SourceWitnessRecord")
        snapshot = cls(
            source_record=record.source_record,
            source_unit=FinlandActualEnactedFixedDateSourceUnitSnapshot.capture(
                record.source_unit
            ),
            manifestation=record.manifestation,
            lane_selection=record.lane_selection,
        )
        restored = snapshot.restore()
        if (
            restored.residuals != record.residuals
            or restored.record_leaf_hash != record.record_leaf_hash
        ):
            raise ValueError("source-witness snapshot refuses a stale retained record")
        return snapshot

    def restore(self) -> SourceWitnessRecord:
        return SourceWitnessRecord(
            source_record=self.source_record,
            source_unit=self.source_unit.restore(),
            manifestation=self.manifestation,
            lane_selection=self.lane_selection,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateSourceWitnessSnapshot:
    """Immutable source projection retained by the plan input carrier."""

    source_statute: str
    record: FinlandActualEnactedFixedDateSourceWitnessRecordSnapshot | None
    residuals: tuple[PromotionResidual, ...]

    @classmethod
    def capture(
        cls,
        projection: FiSourceWitnessProjection,
    ) -> "FinlandActualEnactedFixedDateSourceWitnessSnapshot":
        if type(projection) is not FiSourceWitnessProjection:
            raise TypeError("source projection snapshot requires the exact projection")
        return cls(
            source_statute=projection.source_statute,
            record=(
                FinlandActualEnactedFixedDateSourceWitnessRecordSnapshot.capture(
                    projection.record
                )
                if projection.record is not None
                else None
            ),
            residuals=tuple(projection.residuals),
        )

    def restore(self) -> FiSourceWitnessProjection:
        return FiSourceWitnessProjection(
            source_statute=self.source_statute,
            record=self.record.restore() if self.record is not None else None,
            residuals=self.residuals,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateFactInput:
    """One positive W2A occurrence plus the retained source/date facts."""

    occurrence: CompiledExactSectionReplace
    source_witness: FiSourceWitnessProjection | None
    qualification: FixedEntryIntoForceQualification | None
    temporal_authority: AmendmentTemporalAuthority | None

    def __post_init__(self) -> None:
        if type(self.occurrence) is not CompiledExactSectionReplace:
            raise TypeError("date-fact occurrence must be exactly typed")
        if self.source_witness is not None and type(
            self.source_witness
        ) is not FiSourceWitnessProjection:
            raise TypeError("date-fact source witness must be exactly typed or absent")
        if self.qualification is not None and type(
            self.qualification
        ) is not FixedEntryIntoForceQualification:
            raise TypeError("date-fact qualification must be exactly typed or absent")
        if self.temporal_authority is not None and type(
            self.temporal_authority
        ) is not AmendmentTemporalAuthority:
            raise TypeError(
                "date-fact temporal authority must be exactly typed or absent"
            )


def _fact_projection(
    fact: FinlandActualEnactedFixedDateFactInput,
) -> dict[str, JsonValue]:
    if type(fact) is not FinlandActualEnactedFixedDateFactInput:
        raise TypeError("date-fact input must be exactly typed")
    occurrence = fact.occurrence.occurrence
    return {
        "occurrence_id": occurrence.occurrence_id,
        "replace_action_root": occurrence.construction.replace_action_root,
        "source_witness": _source_projection(fact.source_witness),
        "qualification": _qualification_projection(fact.qualification),
        "temporal_authority": _temporal_authority_projection(
            fact.temporal_authority
        ),
    }


def _join_fact_population_root(
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...],
) -> str:
    return leaf_hash(
        _JOIN_FACT_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_join_facts.v1",
            "facts": sorted(
                (_fact_projection(fact) for fact in facts),
                key=canonical_json_bytes,
            ),
        },
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateFactPopulation:
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...]
    claimed_population_root: str

    def __post_init__(self) -> None:
        if type(self.facts) is not tuple or any(
            type(fact) is not FinlandActualEnactedFixedDateFactInput
            for fact in self.facts
        ):
            raise TypeError("date-fact population must contain exact typed facts")
        if len(self.facts) > _MAX_PLAN_UNITS:
            raise ValueError("date-fact population exceeds its declared bound")
        _require_root(self.claimed_population_root, "date-fact population root")

    @classmethod
    def from_facts(
        cls,
        facts: tuple[FinlandActualEnactedFixedDateFactInput, ...],
    ) -> "FinlandActualEnactedFixedDateFactPopulation":
        if type(facts) is not tuple:
            raise TypeError("date-fact population facts must be a tuple")
        return cls(
            facts=facts,
            claimed_population_root=_join_fact_population_root(facts),
        )

    def recompute_population_root(self) -> str:
        return _join_fact_population_root(self.facts)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateRetainedFactInput:
    """Deeply immutable retained form of one join fact."""

    occurrence: CompiledExactSectionReplace
    source_witness: FinlandActualEnactedFixedDateSourceWitnessSnapshot | None
    qualification: FixedEntryIntoForceQualification | None
    temporal_authority: AmendmentTemporalAuthority | None

    @classmethod
    def capture(
        cls,
        fact: FinlandActualEnactedFixedDateFactInput,
    ) -> "FinlandActualEnactedFixedDateRetainedFactInput":
        if type(fact) is not FinlandActualEnactedFixedDateFactInput:
            raise TypeError("retained fact requires the exact join fact")
        return cls(
            occurrence=fact.occurrence,
            source_witness=(
                FinlandActualEnactedFixedDateSourceWitnessSnapshot.capture(
                    fact.source_witness
                )
                if fact.source_witness is not None
                else None
            ),
            qualification=fact.qualification,
            temporal_authority=fact.temporal_authority,
        )

    def restore(self) -> FinlandActualEnactedFixedDateFactInput:
        return FinlandActualEnactedFixedDateFactInput(
            occurrence=self.occurrence,
            source_witness=(
                self.source_witness.restore()
                if self.source_witness is not None
                else None
            ),
            qualification=self.qualification,
            temporal_authority=self.temporal_authority,
        )


def _retained_fact_projection(
    fact: FinlandActualEnactedFixedDateRetainedFactInput,
) -> dict[str, JsonValue]:
    if type(fact) is not FinlandActualEnactedFixedDateRetainedFactInput:
        raise TypeError("retained date fact must be exactly typed")
    return _fact_projection(fact.restore())


def _retained_join_fact_population_root(
    facts: tuple[FinlandActualEnactedFixedDateRetainedFactInput, ...],
) -> str:
    return leaf_hash(
        _JOIN_FACT_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_join_facts.v1",
            "facts": sorted(
                (_retained_fact_projection(fact) for fact in facts),
                key=canonical_json_bytes,
            ),
        },
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateRetainedFactPopulation:
    """Canonical immutable fact population retained by the account."""

    facts: tuple[FinlandActualEnactedFixedDateRetainedFactInput, ...]
    claimed_population_root: str

    def __post_init__(self) -> None:
        if type(self.facts) is not tuple or any(
            type(fact) is not FinlandActualEnactedFixedDateRetainedFactInput
            for fact in self.facts
        ):
            raise TypeError("retained fact population requires exact frozen facts")
        if len(self.facts) > _MAX_PLAN_UNITS:
            raise ValueError("retained fact population exceeds its declared bound")
        _require_root(self.claimed_population_root, "retained fact population root")

    @classmethod
    def capture(
        cls,
        population: FinlandActualEnactedFixedDateFactPopulation,
    ) -> "FinlandActualEnactedFixedDateRetainedFactPopulation":
        if type(population) is not FinlandActualEnactedFixedDateFactPopulation:
            raise TypeError("retained fact population requires the exact population")
        facts = tuple(
            sorted(
                (
                    FinlandActualEnactedFixedDateRetainedFactInput.capture(fact)
                    for fact in population.facts
                ),
                key=lambda fact: canonical_json_bytes(
                    _retained_fact_projection(fact)
                ),
            )
        )
        return cls(
            facts=facts,
            claimed_population_root=population.claimed_population_root,
        )

    def restore(self) -> FinlandActualEnactedFixedDateFactPopulation:
        return FinlandActualEnactedFixedDateFactPopulation(
            facts=tuple(fact.restore() for fact in self.facts),
            claimed_population_root=self.claimed_population_root,
        )

    def recompute_population_root(self) -> str:
        return _retained_join_fact_population_root(self.facts)


def _event_source_projection(event: TemporalStandaloneEvent) -> JsonValue:
    source = event.event.source
    if source is None:
        return None
    return {
        "statute_id": source.statute_id,
        "title": source.title,
        "enacted": source.enacted,
        "effective": source.effective,
        "expires": source.expires,
        "expires_original": source.expires_original,
        "expiry_chain": [
            {
                "source_statute_id": override.source_statute_id,
                "source_title": override.source_title,
                "enacted": override.enacted,
                "effective": override.effective,
                "new_expires": override.new_expires,
                "section_labels": sorted(override.section_labels),
            }
            for override in source.expiry_chain
        ],
        "raw_text": source.raw_text,
        "source_anchor": (
            source.source_anchor.as_jsonable()
            if source.source_anchor is not None
            else None
        ),
        "corrected_by": source.corrected_by,
        "commencement_source": source.commencement_source,
        "commencement_title": source.commencement_title,
        "authority_layer": source.authority_layer,
        "legal_status": source.legal_status,
        "branch_id": source.branch_id,
        "scenario_id": source.scenario_id,
        "expected_apply_count": source.expected_apply_count,
    }


def _event_projection(event: TemporalStandaloneEvent) -> dict[str, JsonValue]:
    if type(event) is not TemporalStandaloneEvent:
        raise TypeError("standalone event must be exactly typed")
    temporal = event.event
    return {
        "execution_date": event.execution_date,
        "event_id": event.event_id,
        "event": {
            "event_id": temporal.event_id,
            "kind": temporal.kind,
            "scope": {
                "target_statute": temporal.scope.target_statute,
                "exact_addresses": [
                    _address_projection(address)
                    for address in temporal.scope.exact_addresses
                ],
                "address_prefixes": [
                    _address_projection(address)
                    for address in temporal.scope.address_prefixes
                ],
                "predicates": list(temporal.scope.predicates),
                "include_future_descendants": (
                    temporal.scope.include_future_descendants
                ),
            },
            "effective": temporal.effective,
            "expires": temporal.expires,
            "source": _event_source_projection(event),
            "activation_rule": (
                _activation_projection(temporal.activation_rule)
                if temporal.activation_rule is not None
                else None
            ),
            "group_id": temporal.group_id,
            "derived_from_effect_intent": temporal.derived_from_effect_intent,
            "target_operation": (
                {
                    "source_statute": temporal.target_operation.source_statute,
                    "operation_id": temporal.target_operation.operation_id,
                    "supersedes_group_id": (
                        temporal.target_operation.supersedes_group_id
                    ),
                }
                if temporal.target_operation is not None
                else None
            ),
            "binding_mode": (
                temporal.binding_mode.value
                if temporal.binding_mode is not None
                else None
            ),
        },
    }


def _event_population_root(events: tuple[TemporalStandaloneEvent, ...]) -> str:
    return leaf_hash(
        _EVENT_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_events.v1",
            "events": sorted(
                (_event_projection(event) for event in events),
                key=canonical_json_bytes,
            ),
        },
    )


def _freeze_event_predicates(
    predicates: tuple[JsonValue, ...],
) -> tuple[FrozenDiagnosticValue, ...]:
    """Snapshot the event predicate JSON without retaining caller containers."""

    frozen: list[FrozenDiagnosticValue] = []
    for index, predicate in enumerate(predicates):
        envelope = require_frozen_diagnostic_mapping(
            {"predicate": predicate},
            path=f"plan_input.standalone_events.predicates[{index}]",
        )
        frozen.append(envelope["predicate"])
    return tuple(frozen)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateStandaloneEventSnapshot:
    """Canonical immutable projection of one retained standalone event."""

    execution_date: str
    event_id: str
    temporal_event_id: str
    kind: TemporalEventKind
    scope_target_statute: str
    scope_exact_addresses: tuple[LegalAddress, ...]
    scope_address_prefixes: tuple[LegalAddress, ...]
    scope_predicates: tuple[FrozenDiagnosticValue, ...]
    scope_include_future_descendants: bool
    effective: str
    expires: str
    source: OperationSource | None
    activation_rule: ActivationRule | None
    group_id: str | None
    derived_from_effect_intent: str | None
    target_operation: TemporalOperationSelector | None
    binding_mode: TemporalEventBindingMode

    @classmethod
    def capture(
        cls,
        standalone: TemporalStandaloneEvent,
    ) -> "FinlandActualEnactedFixedDateStandaloneEventSnapshot":
        if type(standalone) is not TemporalStandaloneEvent:
            raise TypeError("standalone event snapshot requires the exact event")
        temporal = standalone.event
        if type(temporal) is not TemporalEvent:
            raise TypeError("standalone event snapshot requires the exact temporal event")
        scope = temporal.scope
        if type(scope) is not TemporalScope:
            raise TypeError("standalone event snapshot requires the exact temporal scope")
        binding_mode = temporal.binding_mode
        if type(binding_mode) is not TemporalEventBindingMode:
            raise TypeError("standalone event snapshot requires an exact binding mode")
        return cls(
            execution_date=standalone.execution_date,
            event_id=standalone.event_id,
            temporal_event_id=temporal.event_id,
            kind=temporal.kind,
            scope_target_statute=scope.target_statute,
            scope_exact_addresses=tuple(scope.exact_addresses),
            scope_address_prefixes=tuple(scope.address_prefixes),
            scope_predicates=_freeze_event_predicates(tuple(scope.predicates)),
            scope_include_future_descendants=scope.include_future_descendants,
            effective=temporal.effective,
            expires=temporal.expires,
            source=temporal.source,
            activation_rule=temporal.activation_rule,
            group_id=temporal.group_id,
            derived_from_effect_intent=temporal.derived_from_effect_intent,
            target_operation=temporal.target_operation,
            binding_mode=binding_mode,
        )

    def restore(self) -> TemporalStandaloneEvent:
        predicates = tuple(
            json.loads(canonical_json_bytes(predicate))
            for predicate in self.scope_predicates
        )
        event = TemporalEvent(
            event_id=self.temporal_event_id,
            kind=self.kind,
            scope=TemporalScope(
                target_statute=self.scope_target_statute,
                exact_addresses=self.scope_exact_addresses,
                address_prefixes=self.scope_address_prefixes,
                predicates=predicates,
                include_future_descendants=(
                    self.scope_include_future_descendants
                ),
            ),
            effective=self.effective,
            expires=self.expires,
            source=self.source,
            activation_rule=self.activation_rule,
            group_id=self.group_id,
            derived_from_effect_intent=self.derived_from_effect_intent,
            target_operation=self.target_operation,
            binding_mode=self.binding_mode,
        )
        return TemporalStandaloneEvent(
            execution_date=self.execution_date,
            event_id=self.event_id,
            event=event,
        )

    def projection(self) -> dict[str, JsonValue]:
        return _event_projection(self.restore())


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateStandaloneEventPopulation:
    events: tuple[TemporalStandaloneEvent, ...]
    claimed_population_root: str

    def __post_init__(self) -> None:
        if type(self.events) is not tuple or any(
            type(event) is not TemporalStandaloneEvent for event in self.events
        ):
            raise TypeError("standalone event population must contain exact events")
        if len(self.events) > _MAX_PLAN_UNITS:
            raise ValueError("standalone event population exceeds its declared bound")
        _require_root(self.claimed_population_root, "standalone event population root")

    @classmethod
    def from_events(
        cls,
        events: tuple[TemporalStandaloneEvent, ...],
    ) -> "FinlandActualEnactedFixedDateStandaloneEventPopulation":
        if type(events) is not tuple:
            raise TypeError("standalone events must be a tuple")
        return cls(events=events, claimed_population_root=_event_population_root(events))

    def recompute_population_root(self) -> str:
        return _event_population_root(self.events)


def _retained_event_population_root(
    events: tuple[FinlandActualEnactedFixedDateStandaloneEventSnapshot, ...],
) -> str:
    return leaf_hash(
        _EVENT_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_events.v1",
            "events": sorted(
                (event.projection() for event in events),
                key=canonical_json_bytes,
            ),
        },
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateRetainedStandaloneEventPopulation:
    """Canonical immutable standalone-event population retained by the account."""

    events: tuple[FinlandActualEnactedFixedDateStandaloneEventSnapshot, ...]
    claimed_population_root: str

    def __post_init__(self) -> None:
        if type(self.events) is not tuple or any(
            type(event)
            is not FinlandActualEnactedFixedDateStandaloneEventSnapshot
            for event in self.events
        ):
            raise TypeError("retained event population requires exact snapshots")
        if len(self.events) > _MAX_PLAN_UNITS:
            raise ValueError("retained event population exceeds its declared bound")
        _require_root(self.claimed_population_root, "retained event population root")

    @classmethod
    def capture(
        cls,
        population: FinlandActualEnactedFixedDateStandaloneEventPopulation,
    ) -> "FinlandActualEnactedFixedDateRetainedStandaloneEventPopulation":
        if type(population) is not FinlandActualEnactedFixedDateStandaloneEventPopulation:
            raise TypeError("retained event population requires the exact population")
        events = tuple(
            sorted(
                (
                    FinlandActualEnactedFixedDateStandaloneEventSnapshot.capture(
                        event
                    )
                    for event in population.events
                ),
                key=lambda event: canonical_json_bytes(event.projection()),
            )
        )
        return cls(
            events=events,
            claimed_population_root=population.claimed_population_root,
        )

    def restore(self) -> FinlandActualEnactedFixedDateStandaloneEventPopulation:
        return FinlandActualEnactedFixedDateStandaloneEventPopulation(
            events=tuple(event.restore() for event in self.events),
            claimed_population_root=self.claimed_population_root,
        )

    def recompute_population_root(self) -> str:
        return _retained_event_population_root(self.events)


def _empty_population_root(domain: str, schema: str) -> str:
    return leaf_hash(domain, {"schema": schema, "count": 0, "unit_refs": []})


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateMigrationPopulation:
    unit_refs: tuple[str, ...]
    claimed_population_root: str

    def __post_init__(self) -> None:
        if type(self.unit_refs) is not tuple or any(
            type(unit_ref) is not str or not unit_ref for unit_ref in self.unit_refs
        ):
            raise TypeError("migration population unit refs must be exact text")
        _require_root(self.claimed_population_root, "migration population root")

    @classmethod
    def empty(cls) -> "FinlandActualEnactedFixedDateMigrationPopulation":
        return cls(
            unit_refs=(),
            claimed_population_root=_empty_population_root(
                _EMPTY_MIGRATION_DOMAIN,
                "lawvm.fi.actual_enacted_fixed_date_migrations.v1",
            ),
        )

    def recompute_population_root(self) -> str:
        return leaf_hash(
            _EMPTY_MIGRATION_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_migrations.v1",
                "count": len(self.unit_refs),
                "unit_refs": sorted(self.unit_refs),
            },
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateCommittedContributionPopulation:
    unit_refs: tuple[str, ...]
    claimed_population_root: str

    def __post_init__(self) -> None:
        if type(self.unit_refs) is not tuple or any(
            type(unit_ref) is not str or not unit_ref for unit_ref in self.unit_refs
        ):
            raise TypeError("contribution population unit refs must be exact text")
        _require_root(self.claimed_population_root, "contribution population root")

    @classmethod
    def empty(
        cls,
    ) -> "FinlandActualEnactedFixedDateCommittedContributionPopulation":
        return cls(
            unit_refs=(),
            claimed_population_root=_empty_population_root(
                _EMPTY_CONTRIBUTION_DOMAIN,
                "lawvm.fi.actual_enacted_fixed_date_contributions.v1",
            ),
        )

    def recompute_population_root(self) -> str:
        return leaf_hash(
            _EMPTY_CONTRIBUTION_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_contributions.v1",
                "count": len(self.unit_refs),
                "unit_refs": sorted(self.unit_refs),
            },
        )


class FinlandActualEnactedFixedDateJoinCheck(StrEnum):
    CHECKED_ACCOUNT_AGREEMENT = "checked_account_agreement"
    SOURCE_WITNESS = "source_witness"
    SOURCE_DOMAIN = "source_domain"
    OCCURRENCE_PROFILE = "occurrence_profile"
    SOURCE_SUBJECT = "source_subject"
    FIXED_AUTHORITY = "fixed_authority"
    TEMPORAL_AGGREGATE = "temporal_aggregate"
    ENACTED_POLICY = "enacted_policy"
    W2A_NONCOMPUTATION = "w2a_noncomputation"


class FinlandActualEnactedFixedDateJoinDisposition(StrEnum):
    PASSED = "passed"
    INVALID = "invalid"
    UNAVAILABLE = "unavailable"
    CONTRADICTED = "contradicted"
    DOMAIN_EXCLUDED = "domain_excluded"


class FinlandActualEnactedFixedDateJoinReason(StrEnum):
    EXACT_MEMBER = "exact_member"
    RUNTIME_TYPE = "runtime_type"
    STALE_W2A_ROOT = "stale_w2a_root"
    OCCURRENCE_OUTSIDE_CHECKED_ACCOUNT = "occurrence_outside_checked_account"
    SOURCE_PROJECTION_ABSENT = "source_projection_absent"
    SOURCE_RECORD_ABSENT = "source_record_absent"
    SOURCE_WITNESS_BLOCKED = "source_witness_blocked"
    SOURCE_LINK_INVALID = "source_link_invalid"
    SOURCE_WITNESS_DISAGREEMENT = "source_witness_disagreement"
    SOURCE_DOMAIN_EXCLUDED = "source_domain_excluded"
    OCCURRENCE_PROFILE_EXCLUDED = "occurrence_profile_excluded"
    SOURCE_SUBJECT_DISAGREEMENT = "source_subject_disagreement"
    QUALIFICATION_ABSENT = "qualification_absent"
    FIXED_AUTHORITY_ABSENT = "fixed_authority_absent"
    QUALIFICATION_UNRESOLVED = "qualification_unresolved"
    TEMPORAL_FAMILY_EXCLUDED = "temporal_family_excluded"
    FIXED_AUTHORITY_INVALID = "fixed_authority_invalid"
    TEMPORAL_AGGREGATE_ABSENT = "temporal_aggregate_absent"
    TEMPORAL_AGGREGATE_DISAGREEMENT = "temporal_aggregate_disagreement"
    FACT_POPULATION_ROOT_DISAGREEMENT = "fact_population_root_disagreement"
    POLICY_EXCLUDED = "policy_excluded"
    POLICY_UNAVAILABLE = "policy_unavailable"
    W2A_CLAIM_DISAGREEMENT = "w2a_claim_disagreement"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateJoinCheckResult:
    check: FinlandActualEnactedFixedDateJoinCheck
    disposition: FinlandActualEnactedFixedDateJoinDisposition
    reason: FinlandActualEnactedFixedDateJoinReason
    witness_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.check) is not FinlandActualEnactedFixedDateJoinCheck:
            raise TypeError("occurrence join check must be exactly typed")
        if type(self.disposition) is not FinlandActualEnactedFixedDateJoinDisposition:
            raise TypeError("occurrence join disposition must be exactly typed")
        if type(self.reason) is not FinlandActualEnactedFixedDateJoinReason:
            raise TypeError("occurrence join reason must be exactly typed")
        if type(self.witness_refs) is not tuple or any(
            type(ref) is not str or not ref for ref in self.witness_refs
        ):
            raise TypeError("occurrence join witness refs must be exact text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ActualEnactedFixedDateFactInvalid:
    reason: FinlandActualEnactedFixedDateJoinReason
    offending_fact_ref: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ActualEnactedFixedDateFactUnavailable:
    reason: FinlandActualEnactedFixedDateJoinReason
    missing_fact_ref: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ActualEnactedFixedDateFactContradicted:
    reason: FinlandActualEnactedFixedDateJoinReason
    witness_refs: tuple[str, ...]


class FinlandFixedDateExclusionAxis(StrEnum):
    HISTORY_DOMAIN = "history_domain"
    APPLICABILITY = "applicability"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ActualEnactedFixedDateDomainExcluded:
    reason: FinlandActualEnactedFixedDateJoinReason
    axis: FinlandFixedDateExclusionAxis
    witness_refs: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ActualEnactedFixedDateMember:
    occurrence_id: str
    replace_action_root: str
    effective_instant: str
    policy_root: str
    profile_id: str

    def __post_init__(self) -> None:
        _require_root(self.occurrence_id, "date member occurrence id")
        _require_root(self.replace_action_root, "date member action root")
        _require_date(self.effective_instant, "date member effective instant")
        _require_root(self.policy_root, "date member policy root")
        _require_text(self.profile_id, "date member profile id")


type FinlandActualEnactedFixedDateJoinTerminal = (
    ActualEnactedFixedDateFactInvalid
    | ActualEnactedFixedDateFactUnavailable
    | ActualEnactedFixedDateFactContradicted
    | ActualEnactedFixedDateDomainExcluded
    | ActualEnactedFixedDateMember
)


def _join_check_projection(
    result: FinlandActualEnactedFixedDateJoinCheckResult,
) -> dict[str, JsonValue]:
    return {
        "check": result.check.value,
        "disposition": result.disposition.value,
        "reason": result.reason.value,
        "witness_refs": list(result.witness_refs),
    }


def _join_terminal_projection(
    terminal: FinlandActualEnactedFixedDateJoinTerminal,
) -> dict[str, JsonValue]:
    if type(terminal) is ActualEnactedFixedDateFactInvalid:
        return {
            "terminal": "invalid",
            "reason": terminal.reason.value,
            "offending_fact_ref": terminal.offending_fact_ref,
        }
    if type(terminal) is ActualEnactedFixedDateFactUnavailable:
        return {
            "terminal": "unavailable",
            "reason": terminal.reason.value,
            "missing_fact_ref": terminal.missing_fact_ref,
        }
    if type(terminal) is ActualEnactedFixedDateFactContradicted:
        return {
            "terminal": "contradicted",
            "reason": terminal.reason.value,
            "witness_refs": list(terminal.witness_refs),
        }
    if type(terminal) is ActualEnactedFixedDateDomainExcluded:
        return {
            "terminal": "domain_excluded",
            "reason": terminal.reason.value,
            "axis": terminal.axis.value,
            "witness_refs": list(terminal.witness_refs),
        }
    if type(terminal) is ActualEnactedFixedDateMember:
        return {
            "terminal": "member",
            "occurrence_id": terminal.occurrence_id,
            "replace_action_root": terminal.replace_action_root,
            "effective_instant": terminal.effective_instant,
            "policy_root": terminal.policy_root,
            "profile_id": terminal.profile_id,
        }
    raise TypeError("occurrence join terminal is outside the closed algebra")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateOccurrenceJoin:
    """Nine-check result for one exact positive W2A occurrence."""

    occurrence_id: str
    replace_action_root: str
    check_results: tuple[FinlandActualEnactedFixedDateJoinCheckResult, ...]
    terminal: FinlandActualEnactedFixedDateJoinTerminal
    relation_root: str = field(init=False)

    authorizes_mutation = False
    replay_authorized = False

    def __post_init__(self) -> None:
        _require_root(self.occurrence_id, "join occurrence id")
        _require_root(self.replace_action_root, "join action root")
        if type(self.check_results) is not tuple or tuple(
            result.check for result in self.check_results
        ) != tuple(FinlandActualEnactedFixedDateJoinCheck):
            raise ValueError("occurrence join must account for all nine checks in order")
        if type(self.terminal) not in (
            ActualEnactedFixedDateFactInvalid,
            ActualEnactedFixedDateFactUnavailable,
            ActualEnactedFixedDateFactContradicted,
            ActualEnactedFixedDateDomainExcluded,
            ActualEnactedFixedDateMember,
        ):
            raise TypeError("occurrence join terminal is outside the closed algebra")
        object.__setattr__(
            self,
            "relation_root",
            leaf_hash(
                _JOIN_DOMAIN,
                {
                    "schema": "lawvm.fi.actual_enacted_fixed_date_join.v1",
                    "rule_id": _JOIN_RULE_ID,
                    "occurrence_id": self.occurrence_id,
                    "replace_action_root": self.replace_action_root,
                    "checks": [
                        _join_check_projection(result)
                        for result in self.check_results
                    ],
                    "terminal": _join_terminal_projection(self.terminal),
                },
            ),
        )


def _passed(
    check: FinlandActualEnactedFixedDateJoinCheck,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    return FinlandActualEnactedFixedDateJoinCheckResult(
        check=check,
        disposition=FinlandActualEnactedFixedDateJoinDisposition.PASSED,
        reason=FinlandActualEnactedFixedDateJoinReason.EXACT_MEMBER,
    )


def _failed(
    check: FinlandActualEnactedFixedDateJoinCheck,
    disposition: FinlandActualEnactedFixedDateJoinDisposition,
    reason: FinlandActualEnactedFixedDateJoinReason,
    *witness_refs: str,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    return FinlandActualEnactedFixedDateJoinCheckResult(
        check=check,
        disposition=disposition,
        reason=reason,
        witness_refs=tuple(witness_refs),
    )


def _checked_account_check(
    checked: FinlandCheckedCompiledExactSectionReplace,
    occurrence: CompiledExactSectionReplace,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    check = FinlandActualEnactedFixedDateJoinCheck.CHECKED_ACCOUNT_AGREEMENT
    if (
        type(checked) is not FinlandCheckedCompiledExactSectionReplace
        or type(checked.account) is not FinlandCompiledExactSectionReplaceAccount
        or type(checked.agreement)
        is not FinlandCompiledExactSectionReplaceVerificationAgreement
        or type(occurrence) is not CompiledExactSectionReplace
    ):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE,
        )
    try:
        verification = verify_finland_compiled_exact_section_replace(
            checked_population=checked.account.source_population,
            product=checked.account,
        )
    except (TypeError, ValueError):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.STALE_W2A_ROOT,
            checked.account.account_root,
        )
    if (
        type(verification)
        is not FinlandCompiledExactSectionReplaceVerificationAgreement
        or verification != checked.agreement
    ):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.STALE_W2A_ROOT,
            checked.account.account_root,
        )
    matching = tuple(
        terminal
        for terminal in checked.account.member_terminals
        if type(terminal) is CompiledExactSectionReplace
        and terminal.occurrence.occurrence_id
        == occurrence.occurrence.occurrence_id
    )
    if len(matching) != 1 or matching[0] != occurrence:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.OCCURRENCE_OUTSIDE_CHECKED_ACCOUNT,
            occurrence.occurrence.occurrence_id,
        )
    return _passed(check)


def _source_witness_check(
    occurrence: CompiledExactSectionReplace,
    projection: FiSourceWitnessProjection | None,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    check = FinlandActualEnactedFixedDateJoinCheck.SOURCE_WITNESS
    if projection is None:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_PROJECTION_ABSENT,
            occurrence.occurrence.occurrence_id,
        )
    if type(projection) is not FiSourceWitnessProjection:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE,
        )
    record = projection.record
    if record is None:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_RECORD_ABSENT,
            projection.recompute_id(),
        )
    if (
        type(record) is not SourceWitnessRecord
        or type(record.source_record) is not SourceRecord
        or type(record.source_unit) is not SourceUnit
        or type(record.manifestation) is not SourceManifestation
        or type(record.lane_selection) is not SourceLaneSelectionEvidence
    ):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_LINK_INVALID,
        )
    try:
        live_root = record.recompute_leaf_hash()
        live_residuals = record.recompute_residuals()
    except (TypeError, ValueError):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_LINK_INVALID,
        )
    if live_root != record.record_leaf_hash or live_residuals != record.residuals:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_LINK_INVALID,
            record.record_leaf_hash,
        )
    if projection.residuals or record.residuals:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_WITNESS_BLOCKED,
            projection.recompute_id(),
        )
    retained_root = (
        occurrence.occurrence.source.formula_account.source_witness_record_leaf_hash
    )
    if retained_root != live_root:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_WITNESS_DISAGREEMENT,
            retained_root or occurrence.occurrence.occurrence_id,
            live_root,
        )
    return _passed(check)


def _source_domain_check(
    occurrence: CompiledExactSectionReplace,
    projection: FiSourceWitnessProjection | None,
    profile: FinlandActualEnactedFixedDatePlanProfile,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    del occurrence
    check = FinlandActualEnactedFixedDateJoinCheck.SOURCE_DOMAIN
    if projection is None or projection.record is None:
        return _passed(check)
    record = projection.record
    source_record = record.source_record
    unit = record.source_unit
    manifestation = record.manifestation
    lane = record.lane_selection
    selected_locator = f"finlex://sd/{projection.source_statute}/fin/main.xml"
    selected = (
        profile == FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
        and source_record.jurisdiction == "fi"
        and source_record.logical_kind == LogicalKind.ACT_XML
        and source_record.keeper == _FI_SOURCE_LANE
        and unit.source_role == SourceRole.AMENDMENT
        and unit.extraction_profile == FI_SOURCE_WITNESS_PROJECTION_RULE_ID
        and unit.source_locator.jurisdiction == "fi"
        and unit.source_locator.artifact_kind == "amendment_xml"
        and unit.source_locator.source_id == projection.source_statute
        and manifestation.media_type == "application/xml"
        and manifestation.availability == Availability.AVAILABLE_IN_BUNDLE
        and manifestation.locator.scheme == "farchive"
        and manifestation.locator.value == selected_locator
        and lane.selected_lane == _FI_SOURCE_LANE
        and lane.selected_locator == selected_locator
    )
    if not selected:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_DOMAIN_EXCLUDED,
            record.record_leaf_hash,
        )
    return _passed(check)


def _occurrence_profile_check(
    occurrence: CompiledExactSectionReplace,
    profile: FinlandActualEnactedFixedDatePlanProfile,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    check = FinlandActualEnactedFixedDateJoinCheck.OCCURRENCE_PROFILE
    occurrence_profile = occurrence.occurrence.source.request.profile
    if type(occurrence_profile) is not FinlandSourceFormulaOccurrenceProfile:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE,
        )
    selected = (
        profile == FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
        and occurrence_profile.extraction_profile_id
        == profile.source_extraction_profile_id
        and occurrence_profile.construction_family
        == profile.source_construction_family
        and occurrence_profile.occurrence_discriminator
        == profile.source_occurrence_discriminator
        and occurrence_profile.expected_selection_rule_id
        == profile.source_selection_rule_id
        and occurrence_profile.expected_logical_kind == profile.logical_kind
        and occurrence_profile.expected_source_role == profile.source_role
        and occurrence_profile.expected_artifact_kind == profile.artifact_kind
        and occurrence_profile.expected_media_type == profile.media_type
    )
    if not selected:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED,
            FinlandActualEnactedFixedDateJoinReason.OCCURRENCE_PROFILE_EXCLUDED,
            occurrence.occurrence.occurrence_id,
        )
    return _passed(check)


def _source_subject_check(
    occurrence: CompiledExactSectionReplace,
    projection: FiSourceWitnessProjection | None,
    qualification: FixedEntryIntoForceQualification | None,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    check = FinlandActualEnactedFixedDateJoinCheck.SOURCE_SUBJECT
    if projection is None or projection.record is None or qualification is None:
        return _passed(check)
    authority = qualification.authority
    if authority is None:
        return _passed(check)
    request = occurrence.occurrence.source.request
    profile = request.profile
    record = projection.record
    sources = (
        request.affecting_work_id,
        profile.source_artifact_id,
        record.source_record.logical_key,
        record.source_unit.work_id,
        projection.source_statute,
        authority.source_ref,
        authority.source_anchor.source_artifact_id,
    )
    if len(set(sources)) != 1:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_SUBJECT_DISAGREEMENT,
            *sources,
        )
    return _passed(check)


def _fixed_authority_check(
    occurrence: CompiledExactSectionReplace,
    qualification: FixedEntryIntoForceQualification | None,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    check = FinlandActualEnactedFixedDateJoinCheck.FIXED_AUTHORITY
    if qualification is None:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.QUALIFICATION_ABSENT,
            occurrence.occurrence.occurrence_id,
        )
    if type(qualification) is not FixedEntryIntoForceQualification:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE,
        )
    status = qualification.qualification_status
    if status is FixedEntryIntoForceQualificationStatus.ABSENT:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.FIXED_AUTHORITY_ABSENT,
            qualification.reason_code,
        )
    if status in (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    ):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED,
            FinlandActualEnactedFixedDateJoinReason.TEMPORAL_FAMILY_EXCLUDED,
            qualification.reason_code,
        )
    if status is FixedEntryIntoForceQualificationStatus.UNRESOLVED:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.QUALIFICATION_UNRESOLVED,
            qualification.reason_code,
        )
    authority = qualification.authority
    if authority is None:
        if qualification.cross_source_commencement_trigger is not None:
            return _failed(
                check,
                FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED,
                FinlandActualEnactedFixedDateJoinReason.TEMPORAL_FAMILY_EXCLUDED,
                qualification.cross_source_commencement_trigger.rule_id,
            )
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.FIXED_AUTHORITY_ABSENT,
            qualification.reason_code,
        )
    if type(authority) is not FixedEntryIntoForceAuthority:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.FIXED_AUTHORITY_INVALID,
            qualification.reason_code,
        )
    if authority.source_anchor.source_artifact_id != authority.source_ref:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.SOURCE_SUBJECT_DISAGREEMENT,
            authority.source_ref,
            authority.source_anchor.source_artifact_id,
        )
    if (
        authority.scope is not MetaClauseScope.LAW_WIDE
        or authority.temporal_shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        or authority.activation_rule.kind != "fixed_date"
        or authority.activation_rule.effective_date
        != authority.effective_date.isoformat()
        or authority.activation_rule.raw_text != authority.clause_text
    ):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.FIXED_AUTHORITY_INVALID,
            qualification.reason_code,
        )
    return _passed(check)


def _temporal_aggregate_check(
    qualification: FixedEntryIntoForceQualification | None,
    temporal: AmendmentTemporalAuthority | None,
    *,
    aggregate_root_matches: bool,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    check = FinlandActualEnactedFixedDateJoinCheck.TEMPORAL_AGGREGATE
    if type(aggregate_root_matches) is not bool:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE,
        )
    if not aggregate_root_matches:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.FACT_POPULATION_ROOT_DISAGREEMENT,
        )
    if temporal is None:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.TEMPORAL_AGGREGATE_ABSENT,
        )
    if type(temporal) is not AmendmentTemporalAuthority:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE,
        )
    if qualification is None:
        return _passed(check)
    qualification_trigger = qualification.cross_source_commencement_trigger
    if qualification_trigger is not None:
        if (
            temporal.cross_source_commencement_trigger == qualification_trigger
            and temporal.fixed_entry_into_force_authority is None
        ):
            return _failed(
                check,
                FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED,
                FinlandActualEnactedFixedDateJoinReason.TEMPORAL_FAMILY_EXCLUDED,
                qualification_trigger.rule_id,
            )
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.TEMPORAL_AGGREGATE_DISAGREEMENT,
            qualification_trigger.rule_id,
        )
    if qualification.authority is None:
        return _passed(check)
    authority = qualification.authority
    if temporal.fixed_entry_into_force_authority is None:
        if temporal.cross_source_commencement_trigger is not None:
            return _failed(
                check,
                FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED,
                FinlandActualEnactedFixedDateJoinReason.TEMPORAL_FAMILY_EXCLUDED,
            )
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.TEMPORAL_AGGREGATE_ABSENT,
        )
    if (
        temporal.fixed_entry_into_force_authority != authority
        or temporal.effective_date != authority.effective_date
        or temporal.primary_activation_rule != authority.activation_rule
        or temporal.effective_step != FI_TYPED_ENTRY_INTO_FORCE_STEP
        or temporal.cross_source_commencement_trigger is not None
    ):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.TEMPORAL_AGGREGATE_DISAGREEMENT,
            authority.source_ref,
        )
    return _passed(check)


def _enacted_policy_check(
    policy: BranchContext,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    check = FinlandActualEnactedFixedDateJoinCheck.ENACTED_POLICY
    if type(policy) is not BranchContext:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.INVALID,
            FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE,
        )
    if policy == UNKNOWN_AUTHORITY_CONTEXT or policy.is_unbound:
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
            FinlandActualEnactedFixedDateJoinReason.POLICY_UNAVAILABLE,
        )
    if (
        policy != DEFAULT_ENACTED_CONTEXT
        or policy.authority_layer != ENACTED_AUTHORITY
        or policy.legal_status != COMMENCED_STATUS
        or policy.branch_id
        or policy.scenario_id
    ):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED,
            FinlandActualEnactedFixedDateJoinReason.POLICY_EXCLUDED,
        )
    return _passed(check)


def _w2a_noncomputation_check(
    occurrence: CompiledExactSectionReplace,
) -> FinlandActualEnactedFixedDateJoinCheckResult:
    check = FinlandActualEnactedFixedDateJoinCheck.W2A_NONCOMPUTATION
    claims = occurrence.occurrence.source_claims
    if (
        claims.temporal is not FinlandCompiledSourceTemporalStatus.NOT_COMPUTED
        or claims.applicability
        is not FinlandCompiledApplicabilityStatus.NOT_COMPUTED
    ):
        return _failed(
            check,
            FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
            FinlandActualEnactedFixedDateJoinReason.W2A_CLAIM_DISAGREEMENT,
            occurrence.occurrence.occurrence_id,
        )
    return _passed(check)


_JOIN_PRECEDENCE = (
    FinlandActualEnactedFixedDateJoinDisposition.INVALID,
    FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE,
    FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED,
    FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED,
)


type _RelationRuntimeElement = (
    ActivationRule
    | AmendmentTemporalAuthority
    | Availability
    | BranchContext
    | CompiledExactSectionReplace
    | ConservedUpstreamResidual
    | CrossSourceCommencementTrigger
    | dt.date
    | ExcludedTargetStateCommencement
    | FiSourceWitnessProjection
    | FinlandActualEnactedFixedDatePlanProfile
    | FinlandAmendmentMemberEffectPopulation
    | FinlandCheckedCompiledExactSectionReplace
    | FinlandCompiledApplicabilityStatus
    | FinlandCompiledContextualBindingNeed
    | FinlandCompiledExactSectionReplaceAccount
    | FinlandCompiledExactSectionReplaceConstruction
    | FinlandCompiledExactSectionReplaceOccurrence
    | FinlandCompiledExactSectionReplaceSource
    | FinlandCompiledExactSectionReplaceSourceClaims
    | FinlandCompiledExactSectionReplaceVerificationAgreement
    | FinlandCompiledLineageStatus
    | FinlandCompiledOccurrenceCoverage
    | FinlandCompiledSourceTemporalStatus
    | FinlandSourceFormulaOccurrenceAccount
    | FinlandSourceFormulaOccurrenceProfile
    | FinlandSourceFormulaOccurrenceRequest
    | FixedEntryIntoForceAuthority
    | FixedEntryIntoForceQualification
    | FixedEntryIntoForceQualificationStatus
    | LegalAddress
    | Locator
    | LogicalKind
    | MetaClauseScope
    | MetaClauseTemporalShape
    | NodeTarget
    | NonPositiveMember
    | PromotionResidual
    | SourceAnchor
    | SourceLaneAttempt
    | SourceLaneSelectionEvidence
    | SourceLocatorRef
    | SourceManifestation
    | SourceRecord
    | SourceRole
    | SourceUnit
    | SourceWitnessRecord
    | bool
    | int
    | str
)
type _RelationRuntimeTuple = tuple[_RelationRuntimeElement, ...]
type _RelationRuntimeValue = _RelationRuntimeElement | _RelationRuntimeTuple | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _RelationRuntimeTypeShapeRow:
    """One ordered edge in the join relation's closed runtime type graph."""

    path: str
    parent_paths: tuple[str, ...]
    reader: Callable[[], _RelationRuntimeValue]
    exact_types: tuple[type[_RelationRuntimeElement] | type[_RelationRuntimeTuple], ...]
    allow_none: bool = False
    element_types: tuple[type[_RelationRuntimeElement], ...] = ()

    def accepts(self, value: _RelationRuntimeValue) -> bool:
        if value is None:
            return self.allow_none
        if type(value) not in self.exact_types:
            return False
        if not self.element_types:
            return True
        if type(value) is not tuple:
            return False
        return all(type(element) in self.element_types for element in value)


def _source_anchor_type_shape(
    *,
    path: str,
    reader: Callable[[], _RelationRuntimeValue],
) -> tuple[_RelationRuntimeTypeShapeRow, ...]:
    def source_anchor() -> SourceAnchor:
        value = reader()
        if type(value) is not SourceAnchor:
            raise TypeError("source-anchor type row requires its validated parent")
        return value

    return (
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.source_artifact_id",
            parent_paths=(path,),
            reader=lambda: source_anchor().source_artifact_id,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.byte_offset",
            parent_paths=(path,),
            reader=lambda: source_anchor().byte_offset,
            exact_types=(int,),
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.byte_len",
            parent_paths=(path,),
            reader=lambda: source_anchor().byte_len,
            exact_types=(int,),
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.quote_hash",
            parent_paths=(path,),
            reader=lambda: source_anchor().quote_hash,
            exact_types=(str,),
        ),
    )


def _activation_rule_type_shape(
    *,
    path: str,
    reader: Callable[[], _RelationRuntimeValue],
) -> tuple[_RelationRuntimeTypeShapeRow, ...]:
    def activation_rule() -> ActivationRule:
        value = reader()
        if type(value) is not ActivationRule:
            raise TypeError("activation-rule type row requires its validated parent")
        return value

    return tuple(
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.{field_name}",
            parent_paths=(path,),
            reader=field_reader,
            exact_types=(str,),
        )
        for field_name, field_reader in (
            ("kind", lambda: activation_rule().kind),
            ("effective_date", lambda: activation_rule().effective_date),
            ("condition_ref", lambda: activation_rule().condition_ref),
            ("raw_text", lambda: activation_rule().raw_text),
        )
    )


def _fixed_authority_type_shape(
    *,
    path: str,
    reader: Callable[[], _RelationRuntimeValue],
) -> tuple[_RelationRuntimeTypeShapeRow, ...]:
    def authority() -> FixedEntryIntoForceAuthority:
        value = reader()
        if type(value) is not FixedEntryIntoForceAuthority:
            raise TypeError("fixed-authority type row requires its validated parent")
        return value

    return (
        *tuple(
            _RelationRuntimeTypeShapeRow(
                path=f"{path}.{field_name}",
                parent_paths=(path,),
                reader=field_reader,
                exact_types=(str,),
            )
            for field_name, field_reader in (
                ("source_ref", lambda: authority().source_ref),
                ("source_locator", lambda: authority().source_locator),
                ("clause_text", lambda: authority().clause_text),
                ("surface_rule_id", lambda: authority().surface_rule_id),
                ("rule_id", lambda: authority().rule_id),
            )
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.source_anchor",
            parent_paths=(path,),
            reader=lambda: authority().source_anchor,
            exact_types=(SourceAnchor,),
        ),
        *_source_anchor_type_shape(
            path=f"{path}.source_anchor",
            reader=lambda: authority().source_anchor,
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.activation_rule",
            parent_paths=(path,),
            reader=lambda: authority().activation_rule,
            exact_types=(ActivationRule,),
        ),
        *_activation_rule_type_shape(
            path=f"{path}.activation_rule",
            reader=lambda: authority().activation_rule,
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.scope",
            parent_paths=(path,),
            reader=lambda: authority().scope,
            exact_types=(MetaClauseScope,),
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.temporal_shape",
            parent_paths=(path,),
            reader=lambda: authority().temporal_shape,
            exact_types=(MetaClauseTemporalShape,),
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.effective_date",
            parent_paths=(path,),
            reader=lambda: authority().effective_date,
            exact_types=(dt.date,),
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.excluded_target_state_commencements",
            parent_paths=(path,),
            reader=lambda: authority().excluded_target_state_commencements,
            exact_types=(tuple,),
            element_types=(ExcludedTargetStateCommencement,),
        ),
    )


def _cross_source_trigger_type_shape(
    *,
    path: str,
    reader: Callable[[], _RelationRuntimeValue],
) -> tuple[_RelationRuntimeTypeShapeRow, ...]:
    def trigger() -> CrossSourceCommencementTrigger:
        value = reader()
        if type(value) is not CrossSourceCommencementTrigger:
            raise TypeError("trigger type row requires its validated parent")
        return value

    return (
        *tuple(
            _RelationRuntimeTypeShapeRow(
                path=f"{path}.{field_name}",
                parent_paths=(path,),
                reader=field_reader,
                exact_types=(str,),
            )
            for field_name, field_reader in (
                ("target_statute_id", lambda: trigger().target_statute_id),
                ("target_instrument_id", lambda: trigger().target_instrument_id),
                ("trigger_source_ref", lambda: trigger().trigger_source_ref),
                (
                    "trigger_source_provision_ref",
                    lambda: trigger().trigger_source_provision_ref,
                ),
                ("clause_text", lambda: trigger().clause_text),
                ("rule_id", lambda: trigger().rule_id),
            )
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.source_anchor",
            parent_paths=(path,),
            reader=lambda: trigger().source_anchor,
            exact_types=(SourceAnchor,),
        ),
        *_source_anchor_type_shape(
            path=f"{path}.source_anchor",
            reader=lambda: trigger().source_anchor,
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.activation_rule",
            parent_paths=(path,),
            reader=lambda: trigger().activation_rule,
            exact_types=(ActivationRule,),
        ),
        *_activation_rule_type_shape(
            path=f"{path}.activation_rule",
            reader=lambda: trigger().activation_rule,
        ),
        _RelationRuntimeTypeShapeRow(
            path=f"{path}.effective_date",
            parent_paths=(path,),
            reader=lambda: trigger().effective_date,
            exact_types=(dt.date,),
        ),
    )


def _relation_runtime_type_shape(
    *,
    checked: FinlandCheckedCompiledExactSectionReplace,
    occurrence: CompiledExactSectionReplace,
    source_witness: FiSourceWitnessProjection | None,
    qualification: FixedEntryIntoForceQualification | None,
    temporal_authority: AmendmentTemporalAuthority | None,
    policy: BranchContext,
    profile: FinlandActualEnactedFixedDatePlanProfile,
    aggregate_root_matches: bool,
) -> tuple[_RelationRuntimeTypeShapeRow, ...]:
    """Build the closed type graph read by the fixed nine-check relation."""

    def witness_projection() -> FiSourceWitnessProjection:
        if type(source_witness) is not FiSourceWitnessProjection:
            raise TypeError("source-witness rows require their validated projection")
        return source_witness

    def witness_record() -> SourceWitnessRecord:
        record = witness_projection().record
        if type(record) is not SourceWitnessRecord:
            raise TypeError("source-witness rows require their validated record")
        return record

    def qualification_value() -> FixedEntryIntoForceQualification:
        if type(qualification) is not FixedEntryIntoForceQualification:
            raise TypeError("qualification rows require their validated parent")
        return qualification

    def qualification_authority() -> _RelationRuntimeValue:
        return qualification_value().authority

    def qualification_trigger() -> _RelationRuntimeValue:
        return qualification_value().cross_source_commencement_trigger

    def temporal_value() -> AmendmentTemporalAuthority:
        if type(temporal_authority) is not AmendmentTemporalAuthority:
            raise TypeError("temporal rows require their validated parent")
        return temporal_authority

    def temporal_fixed_authority() -> _RelationRuntimeValue:
        return temporal_value().fixed_entry_into_force_authority

    def temporal_trigger() -> _RelationRuntimeValue:
        return temporal_value().cross_source_commencement_trigger

    rows = (
        _RelationRuntimeTypeShapeRow(
            path="checked", parent_paths=(), reader=lambda: checked,
            exact_types=(FinlandCheckedCompiledExactSectionReplace,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.account", parent_paths=("checked",),
            reader=lambda: checked.account,
            exact_types=(FinlandCompiledExactSectionReplaceAccount,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.agreement", parent_paths=("checked",),
            reader=lambda: checked.agreement,
            exact_types=(FinlandCompiledExactSectionReplaceVerificationAgreement,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.account.source_population",
            parent_paths=("checked.account",),
            reader=lambda: checked.account.source_population,
            exact_types=(FinlandAmendmentMemberEffectPopulation,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.account.member_terminals",
            parent_paths=("checked.account",),
            reader=lambda: checked.account.member_terminals,
            exact_types=(tuple,),
            element_types=(CompiledExactSectionReplace, NonPositiveMember),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.account.member_terminals[].occurrence",
            parent_paths=("checked.account.member_terminals",),
            reader=lambda: tuple(
                terminal.occurrence
                for terminal in checked.account.member_terminals
                if type(terminal) is CompiledExactSectionReplace
            ),
            exact_types=(tuple,),
            element_types=(FinlandCompiledExactSectionReplaceOccurrence,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.account.member_terminals[].occurrence.occurrence_id",
            parent_paths=("checked.account.member_terminals[].occurrence",),
            reader=lambda: tuple(
                terminal.occurrence.occurrence_id
                for terminal in checked.account.member_terminals
                if type(terminal) is CompiledExactSectionReplace
            ),
            exact_types=(tuple,),
            element_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.account.account_root",
            parent_paths=("checked.account",),
            reader=lambda: checked.account.account_root,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.account.upstream_residuals",
            parent_paths=("checked.account",),
            reader=lambda: checked.account.upstream_residuals,
            exact_types=(tuple,),
            element_types=(ConservedUpstreamResidual,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="checked.account.coverage",
            parent_paths=("checked.account",),
            reader=lambda: checked.account.coverage,
            exact_types=(FinlandCompiledOccurrenceCoverage,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence", parent_paths=(), reader=lambda: occurrence,
            exact_types=(CompiledExactSectionReplace,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence", parent_paths=("occurrence",),
            reader=lambda: occurrence.occurrence,
            exact_types=(FinlandCompiledExactSectionReplaceOccurrence,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.occurrence_id",
            parent_paths=("occurrence.occurrence",),
            reader=lambda: occurrence.occurrence.occurrence_id,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source",
            parent_paths=("occurrence.occurrence",),
            reader=lambda: occurrence.occurrence.source,
            exact_types=(FinlandCompiledExactSectionReplaceSource,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.construction",
            parent_paths=("occurrence.occurrence",),
            reader=lambda: occurrence.occurrence.construction,
            exact_types=(FinlandCompiledExactSectionReplaceConstruction,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source_claims",
            parent_paths=("occurrence.occurrence",),
            reader=lambda: occurrence.occurrence.source_claims,
            exact_types=(FinlandCompiledExactSectionReplaceSourceClaims,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source.request",
            parent_paths=("occurrence.occurrence.source",),
            reader=lambda: occurrence.occurrence.source.request,
            exact_types=(FinlandSourceFormulaOccurrenceRequest,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source.formula_account",
            parent_paths=("occurrence.occurrence.source",),
            reader=lambda: occurrence.occurrence.source.formula_account,
            exact_types=(FinlandSourceFormulaOccurrenceAccount,),
        ),
        _RelationRuntimeTypeShapeRow(
            path=(
                "occurrence.occurrence.source.formula_account."
                "source_witness_record_leaf_hash"
            ),
            parent_paths=("occurrence.occurrence.source.formula_account",),
            reader=lambda: (
                occurrence.occurrence.source.formula_account
                .source_witness_record_leaf_hash
            ),
            exact_types=(str,),
            allow_none=True,
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source.request.profile",
            parent_paths=("occurrence.occurrence.source.request",),
            reader=lambda: occurrence.occurrence.source.request.profile,
            exact_types=(FinlandSourceFormulaOccurrenceProfile,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source.request.affecting_work_id",
            parent_paths=("occurrence.occurrence.source.request",),
            reader=lambda: occurrence.occurrence.source.request.affecting_work_id,
            exact_types=(str,),
        ),
        *tuple(
            _RelationRuntimeTypeShapeRow(
                path=(
                    "occurrence.occurrence.source.request.profile."
                    f"{field_name}"
                ),
                parent_paths=("occurrence.occurrence.source.request.profile",),
                reader=field_reader,
                exact_types=(str,),
            )
            for field_name, field_reader in (
                (
                    "source_artifact_id",
                    lambda: occurrence.occurrence.source.request.profile.source_artifact_id,
                ),
                (
                    "extraction_profile_id",
                    lambda: occurrence.occurrence.source.request.profile.extraction_profile_id,
                ),
                (
                    "construction_family",
                    lambda: occurrence.occurrence.source.request.profile.construction_family,
                ),
                (
                    "occurrence_discriminator",
                    lambda: occurrence.occurrence.source.request.profile.occurrence_discriminator,
                ),
                (
                    "expected_logical_kind",
                    lambda: occurrence.occurrence.source.request.profile.expected_logical_kind,
                ),
                (
                    "expected_source_role",
                    lambda: occurrence.occurrence.source.request.profile.expected_source_role,
                ),
                (
                    "expected_artifact_kind",
                    lambda: occurrence.occurrence.source.request.profile.expected_artifact_kind,
                ),
                (
                    "expected_media_type",
                    lambda: occurrence.occurrence.source.request.profile.expected_media_type,
                ),
                (
                    "expected_selection_rule_id",
                    lambda: occurrence.occurrence.source.request.profile.expected_selection_rule_id,
                ),
            )
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.construction.target",
            parent_paths=("occurrence.occurrence.construction",),
            reader=lambda: occurrence.occurrence.construction.target,
            exact_types=(NodeTarget,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.construction.target.address",
            parent_paths=("occurrence.occurrence.construction.target",),
            reader=lambda: occurrence.occurrence.construction.target.address,
            exact_types=(LegalAddress,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source_claims.temporal",
            parent_paths=("occurrence.occurrence.source_claims",),
            reader=lambda: occurrence.occurrence.source_claims.temporal,
            exact_types=(FinlandCompiledSourceTemporalStatus,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source_claims.applicability",
            parent_paths=("occurrence.occurrence.source_claims",),
            reader=lambda: occurrence.occurrence.source_claims.applicability,
            exact_types=(FinlandCompiledApplicabilityStatus,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source_claims.lineage",
            parent_paths=("occurrence.occurrence.source_claims",),
            reader=lambda: occurrence.occurrence.source_claims.lineage,
            exact_types=(FinlandCompiledLineageStatus,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="occurrence.occurrence.source_claims.contextual_binding_need",
            parent_paths=("occurrence.occurrence.source_claims",),
            reader=lambda: occurrence.occurrence.source_claims.contextual_binding_need,
            exact_types=(FinlandCompiledContextualBindingNeed,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness", parent_paths=(), reader=lambda: source_witness,
            exact_types=(FiSourceWitnessProjection,), allow_none=True,
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record", parent_paths=("source_witness",),
            reader=lambda: witness_projection().record,
            exact_types=(SourceWitnessRecord,), allow_none=True,
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.residuals", parent_paths=("source_witness",),
            reader=lambda: witness_projection().residuals,
            exact_types=(tuple,), element_types=(PromotionResidual,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.source_statute",
            parent_paths=("source_witness",),
            reader=lambda: witness_projection().source_statute,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.source_record",
            parent_paths=("source_witness.record",),
            reader=lambda: witness_record().source_record,
            exact_types=(SourceRecord,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.source_unit",
            parent_paths=("source_witness.record",),
            reader=lambda: witness_record().source_unit,
            exact_types=(SourceUnit,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.manifestation",
            parent_paths=("source_witness.record",),
            reader=lambda: witness_record().manifestation,
            exact_types=(SourceManifestation,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.lane_selection",
            parent_paths=("source_witness.record",),
            reader=lambda: witness_record().lane_selection,
            exact_types=(SourceLaneSelectionEvidence,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.residuals",
            parent_paths=("source_witness.record",),
            reader=lambda: witness_record().residuals,
            exact_types=(tuple,), element_types=(PromotionResidual,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.record_leaf_hash",
            parent_paths=("source_witness.record",),
            reader=lambda: witness_record().record_leaf_hash,
            exact_types=(str,),
        ),
        *tuple(
            _RelationRuntimeTypeShapeRow(
                path=f"source_witness.record.source_record.{field_name}",
                parent_paths=("source_witness.record.source_record",),
                reader=field_reader,
                exact_types=(exact_type,),
            )
            for field_name, field_reader, exact_type in (
                (
                    "jurisdiction",
                    lambda: witness_record().source_record.jurisdiction,
                    str,
                ),
                ("keeper", lambda: witness_record().source_record.keeper, str),
                (
                    "logical_kind",
                    lambda: witness_record().source_record.logical_kind,
                    LogicalKind,
                ),
                (
                    "logical_key",
                    lambda: witness_record().source_record.logical_key,
                    str,
                ),
            )
        ),
        *tuple(
            _RelationRuntimeTypeShapeRow(
                path=f"source_witness.record.source_unit.{field_name}",
                parent_paths=("source_witness.record.source_unit",),
                reader=field_reader,
                exact_types=(exact_type,),
            )
            for field_name, field_reader, exact_type in (
                ("work_id", lambda: witness_record().source_unit.work_id, str),
                (
                    "source_role",
                    lambda: witness_record().source_unit.source_role,
                    SourceRole,
                ),
                (
                    "extraction_profile",
                    lambda: witness_record().source_unit.extraction_profile,
                    str,
                ),
            )
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.source_unit.source_locator",
            parent_paths=("source_witness.record.source_unit",),
            reader=lambda: witness_record().source_unit.source_locator,
            exact_types=(SourceLocatorRef,),
        ),
        *tuple(
            _RelationRuntimeTypeShapeRow(
                path=(
                    "source_witness.record.source_unit.source_locator."
                    f"{field_name}"
                ),
                parent_paths=(
                    "source_witness.record.source_unit.source_locator",
                ),
                reader=field_reader,
                exact_types=(str,),
            )
            for field_name, field_reader in (
                (
                    "jurisdiction",
                    lambda: witness_record().source_unit.source_locator.jurisdiction,
                ),
                (
                    "artifact_kind",
                    lambda: witness_record().source_unit.source_locator.artifact_kind,
                ),
                (
                    "source_id",
                    lambda: witness_record().source_unit.source_locator.source_id,
                ),
            )
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.manifestation.locator",
            parent_paths=("source_witness.record.manifestation",),
            reader=lambda: witness_record().manifestation.locator,
            exact_types=(Locator,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.manifestation.media_type",
            parent_paths=("source_witness.record.manifestation",),
            reader=lambda: witness_record().manifestation.media_type,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.manifestation.availability",
            parent_paths=("source_witness.record.manifestation",),
            reader=lambda: witness_record().manifestation.availability,
            exact_types=(Availability,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.manifestation.locator.scheme",
            parent_paths=("source_witness.record.manifestation.locator",),
            reader=lambda: witness_record().manifestation.locator.scheme,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.manifestation.locator.value",
            parent_paths=("source_witness.record.manifestation.locator",),
            reader=lambda: witness_record().manifestation.locator.value,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.lane_selection.attempts",
            parent_paths=("source_witness.record.lane_selection",),
            reader=lambda: witness_record().lane_selection.attempts,
            exact_types=(tuple,), element_types=(SourceLaneAttempt,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.lane_selection.selected_lane",
            parent_paths=("source_witness.record.lane_selection",),
            reader=lambda: witness_record().lane_selection.selected_lane,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="source_witness.record.lane_selection.selected_locator",
            parent_paths=("source_witness.record.lane_selection",),
            reader=lambda: witness_record().lane_selection.selected_locator,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="qualification", parent_paths=(), reader=lambda: qualification,
            exact_types=(FixedEntryIntoForceQualification,), allow_none=True,
        ),
        _RelationRuntimeTypeShapeRow(
            path="qualification.qualification_status",
            parent_paths=("qualification",),
            reader=lambda: qualification_value().qualification_status,
            exact_types=(FixedEntryIntoForceQualificationStatus,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="qualification.reason_code",
            parent_paths=("qualification",),
            reader=lambda: qualification_value().reason_code,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="qualification.authority", parent_paths=("qualification",),
            reader=qualification_authority,
            exact_types=(FixedEntryIntoForceAuthority,), allow_none=True,
        ),
        *_fixed_authority_type_shape(
            path="qualification.authority", reader=qualification_authority,
        ),
        _RelationRuntimeTypeShapeRow(
            path="qualification.cross_source_commencement_trigger",
            parent_paths=("qualification",), reader=qualification_trigger,
            exact_types=(CrossSourceCommencementTrigger,), allow_none=True,
        ),
        *_cross_source_trigger_type_shape(
            path="qualification.cross_source_commencement_trigger",
            reader=qualification_trigger,
        ),
        _RelationRuntimeTypeShapeRow(
            path="temporal_authority", parent_paths=(),
            reader=lambda: temporal_authority,
            exact_types=(AmendmentTemporalAuthority,), allow_none=True,
        ),
        _RelationRuntimeTypeShapeRow(
            path="temporal_authority.primary_activation_rule",
            parent_paths=("temporal_authority",),
            reader=lambda: temporal_value().primary_activation_rule,
            exact_types=(ActivationRule,),
        ),
        *_activation_rule_type_shape(
            path="temporal_authority.primary_activation_rule",
            reader=lambda: temporal_value().primary_activation_rule,
        ),
        _RelationRuntimeTypeShapeRow(
            path="temporal_authority.effective_date",
            parent_paths=("temporal_authority",),
            reader=lambda: temporal_value().effective_date,
            exact_types=(dt.date,),
            allow_none=True,
        ),
        _RelationRuntimeTypeShapeRow(
            path="temporal_authority.effective_step",
            parent_paths=("temporal_authority",),
            reader=lambda: temporal_value().effective_step,
            exact_types=(str,),
        ),
        _RelationRuntimeTypeShapeRow(
            path="temporal_authority.fixed_entry_into_force_authority",
            parent_paths=("temporal_authority",), reader=temporal_fixed_authority,
            exact_types=(FixedEntryIntoForceAuthority,), allow_none=True,
        ),
        *_fixed_authority_type_shape(
            path="temporal_authority.fixed_entry_into_force_authority",
            reader=temporal_fixed_authority,
        ),
        _RelationRuntimeTypeShapeRow(
            path="temporal_authority.cross_source_commencement_trigger",
            parent_paths=("temporal_authority",), reader=temporal_trigger,
            exact_types=(CrossSourceCommencementTrigger,), allow_none=True,
        ),
        *_cross_source_trigger_type_shape(
            path="temporal_authority.cross_source_commencement_trigger",
            reader=temporal_trigger,
        ),
        _RelationRuntimeTypeShapeRow(
            path="policy", parent_paths=(), reader=lambda: policy,
            exact_types=(BranchContext,),
        ),
        *tuple(
            _RelationRuntimeTypeShapeRow(
                path=f"policy.{field_name}",
                parent_paths=("policy",),
                reader=field_reader,
                exact_types=(exact_type,),
            )
            for field_name, field_reader, exact_type in (
                ("authority_layer", lambda: policy.authority_layer, str),
                ("legal_status", lambda: policy.legal_status, str),
                ("branch_id", lambda: policy.branch_id, str),
                ("scenario_id", lambda: policy.scenario_id, str),
                ("is_unbound", lambda: policy.is_unbound, bool),
            )
        ),
        _RelationRuntimeTypeShapeRow(
            path="profile", parent_paths=(), reader=lambda: profile,
            exact_types=(FinlandActualEnactedFixedDatePlanProfile,),
        ),
        *tuple(
            _RelationRuntimeTypeShapeRow(
                path=f"profile.{field_name}",
                parent_paths=("profile",),
                reader=field_reader,
                exact_types=(str,),
            )
            for field_name, field_reader in (
                ("profile_id", lambda: profile.profile_id),
                ("jurisdiction", lambda: profile.jurisdiction),
                ("source_lane", lambda: profile.source_lane),
                ("logical_kind", lambda: profile.logical_kind),
                ("source_role", lambda: profile.source_role),
                ("artifact_kind", lambda: profile.artifact_kind),
                ("media_type", lambda: profile.media_type),
                (
                    "source_extraction_profile_id",
                    lambda: profile.source_extraction_profile_id,
                ),
                (
                    "source_construction_family",
                    lambda: profile.source_construction_family,
                ),
                (
                    "source_occurrence_discriminator",
                    lambda: profile.source_occurrence_discriminator,
                ),
                (
                    "source_selection_rule_id",
                    lambda: profile.source_selection_rule_id,
                ),
                (
                    "source_witness_extraction_profile",
                    lambda: profile.source_witness_extraction_profile,
                ),
            )
        ),
        _RelationRuntimeTypeShapeRow(
            path="aggregate_root_matches", parent_paths=(),
            reader=lambda: aggregate_root_matches, exact_types=(bool,),
        ),
    )
    return rows


def _relation_runtime_type_failures(
    *,
    checked: FinlandCheckedCompiledExactSectionReplace,
    occurrence: CompiledExactSectionReplace,
    source_witness: FiSourceWitnessProjection | None,
    qualification: FixedEntryIntoForceQualification | None,
    temporal_authority: AmendmentTemporalAuthority | None,
    policy: BranchContext,
    profile: FinlandActualEnactedFixedDatePlanProfile,
    aggregate_root_matches: bool,
) -> tuple[str, ...]:
    """Validate the complete closed input graph before any check runs."""

    rows = _relation_runtime_type_shape(
        checked=checked,
        occurrence=occurrence,
        source_witness=source_witness,
        qualification=qualification,
        temporal_authority=temporal_authority,
        policy=policy,
        profile=profile,
        aggregate_root_matches=aggregate_root_matches,
    )
    blocked_paths: set[str] = set()
    invalid_paths: list[str] = []
    for row in rows:
        if any(parent in blocked_paths for parent in row.parent_paths):
            blocked_paths.add(row.path)
            continue
        value = row.reader()
        if value is None and row.allow_none:
            blocked_paths.add(row.path)
            continue
        if not row.accepts(value):
            invalid_paths.append(row.path)
            blocked_paths.add(row.path)
    return tuple(invalid_paths)


def join_finland_actual_enacted_fixed_date_occurrence(
    *,
    checked: FinlandCheckedCompiledExactSectionReplace,
    occurrence: CompiledExactSectionReplace,
    source_witness: FiSourceWitnessProjection | None,
    qualification: FixedEntryIntoForceQualification | None,
    temporal_authority: AmendmentTemporalAuthority | None,
    policy: BranchContext,
    profile: FinlandActualEnactedFixedDatePlanProfile,
    aggregate_root_matches: bool = True,
) -> FinlandActualEnactedFixedDateOccurrenceJoin:
    """Evaluate the fixed nine-check relation without minting authority."""

    runtime_invalid_inputs = _relation_runtime_type_failures(
        checked=checked,
        occurrence=occurrence,
        source_witness=source_witness,
        qualification=qualification,
        temporal_authority=temporal_authority,
        policy=policy,
        profile=profile,
        aggregate_root_matches=aggregate_root_matches,
    )

    if not runtime_invalid_inputs:
        occurrence_id = occurrence.occurrence.occurrence_id
        replace_action_root = occurrence.occurrence.construction.replace_action_root
    else:
        occurrence_id = leaf_hash(
            _JOIN_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_invalid_input.v1",
                "field": "occurrence",
            },
        )
        replace_action_root = leaf_hash(
            _JOIN_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_invalid_input.v1",
                "field": "replace_action",
            },
        )

    if runtime_invalid_inputs:
        checks = tuple(
            _failed(
                check,
                FinlandActualEnactedFixedDateJoinDisposition.INVALID,
                FinlandActualEnactedFixedDateJoinReason.RUNTIME_TYPE,
                *runtime_invalid_inputs,
            )
            for check in FinlandActualEnactedFixedDateJoinCheck
        )
    else:
        evaluators: tuple[
            Callable[[], FinlandActualEnactedFixedDateJoinCheckResult], ...
        ] = (
            lambda: _checked_account_check(checked, occurrence),
            lambda: _source_witness_check(occurrence, source_witness),
            lambda: _source_domain_check(occurrence, source_witness, profile),
            lambda: _occurrence_profile_check(occurrence, profile),
            lambda: _source_subject_check(
                occurrence, source_witness, qualification
            ),
            lambda: _fixed_authority_check(occurrence, qualification),
            lambda: _temporal_aggregate_check(
                qualification,
                temporal_authority,
                aggregate_root_matches=aggregate_root_matches,
            ),
            lambda: _enacted_policy_check(policy),
            lambda: _w2a_noncomputation_check(occurrence),
        )
        evaluated: list[FinlandActualEnactedFixedDateJoinCheckResult] = []
        for evaluator in evaluators:
            result = evaluator()
            evaluated.append(result)
            if (
                result.disposition
                is FinlandActualEnactedFixedDateJoinDisposition.INVALID
            ):
                evaluated.extend(
                    _failed(
                        check,
                        FinlandActualEnactedFixedDateJoinDisposition.INVALID,
                        result.reason,
                        *result.witness_refs,
                    )
                    for check in tuple(FinlandActualEnactedFixedDateJoinCheck)[
                        len(evaluated) :
                    ]
                )
                break
        checks = tuple(evaluated)
    selected: FinlandActualEnactedFixedDateJoinCheckResult | None = None
    for disposition in _JOIN_PRECEDENCE:
        selected = next(
            (result for result in checks if result.disposition is disposition),
            None,
        )
        if selected is not None:
            break
    if selected is None:
        if qualification is None or qualification.authority is None:
            raise AssertionError("positive join lacks the authority proved by its checks")
        terminal: FinlandActualEnactedFixedDateJoinTerminal = (
            ActualEnactedFixedDateMember(
                occurrence_id=occurrence_id,
                replace_action_root=replace_action_root,
                effective_instant=qualification.authority.effective_date.isoformat(),
                policy_root=_policy_root(policy),
                profile_id=profile.profile_id,
            )
        )
    elif selected.disposition is FinlandActualEnactedFixedDateJoinDisposition.INVALID:
        terminal = ActualEnactedFixedDateFactInvalid(
            reason=selected.reason,
            offending_fact_ref=(selected.witness_refs[0] if selected.witness_refs else occurrence_id),
        )
    elif selected.disposition is FinlandActualEnactedFixedDateJoinDisposition.UNAVAILABLE:
        terminal = ActualEnactedFixedDateFactUnavailable(
            reason=selected.reason,
            missing_fact_ref=(selected.witness_refs[0] if selected.witness_refs else occurrence_id),
        )
    elif selected.disposition is FinlandActualEnactedFixedDateJoinDisposition.CONTRADICTED:
        terminal = ActualEnactedFixedDateFactContradicted(
            reason=selected.reason,
            witness_refs=selected.witness_refs or (occurrence_id,),
        )
    elif selected.disposition is FinlandActualEnactedFixedDateJoinDisposition.DOMAIN_EXCLUDED:
        axis = (
            FinlandFixedDateExclusionAxis.APPLICABILITY
            if selected.check is FinlandActualEnactedFixedDateJoinCheck.ENACTED_POLICY
            else FinlandFixedDateExclusionAxis.HISTORY_DOMAIN
        )
        terminal = ActualEnactedFixedDateDomainExcluded(
            reason=selected.reason,
            axis=axis,
            witness_refs=selected.witness_refs or (occurrence_id,),
        )
    else:
        raise AssertionError("join precedence selected an unsupported disposition")
    return FinlandActualEnactedFixedDateOccurrenceJoin(
        occurrence_id=occurrence_id,
        replace_action_root=replace_action_root,
        check_results=checks,
        terminal=terminal,
    )


class FinlandActualEnactedFixedDatePlanReason(StrEnum):
    JOIN_DOMAIN_EXCLUDED = "join_domain_excluded"
    JOIN_INVALID = "join_invalid"
    JOIN_UNAVAILABLE = "join_unavailable"
    JOIN_CONTRADICTED = "join_contradicted"
    LOCAL_WITHHOLD = "local_withhold"
    TRANSITIVE_WITHHOLD = "transitive_withhold"
    OVERLAPPING_WRITE_REGION = "overlapping_write_region"
    EVENT_HISTORY_DOMAIN = "event_history_domain"
    EVENT_APPLICABILITY = "event_applicability"
    EVENT_INVALID = "event_invalid"
    EVENT_UNAVAILABLE = "event_unavailable"
    EVENT_CONTRADICTED = "event_contradicted"
    DUPLICATE_FACT = "duplicate_fact"
    EXTRA_FACT = "extra_fact"
    MISSING_FACT = "missing_fact"
    STALE_FACT_POPULATION_ROOT = "stale_fact_population_root"
    STALE_EVENT_POPULATION_ROOT = "stale_event_population_root"
    NONEMPTY_MIGRATION_POPULATION = "nonempty_migration_population"
    NONEMPTY_CONTRIBUTION_POPULATION = "nonempty_contribution_population"
    EMPTY_ARM_ROOT_DISAGREEMENT = "empty_arm_root_disagreement"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncludedExecutable:
    member_ref: str
    effective_instant: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedHistoryDomain:
    reason: FinlandActualEnactedFixedDatePlanReason
    witness_refs: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedApplicability:
    reason: FinlandActualEnactedFixedDatePlanReason
    witness_refs: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class WithheldLocal:
    reason: FinlandActualEnactedFixedDatePlanReason
    witness_refs: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class WithheldTransitive:
    predecessor_refs: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Conflicting:
    conflict_refs: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Invalid:
    reason: FinlandActualEnactedFixedDatePlanReason
    offending_fact_ref: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Unavailable:
    reason: FinlandActualEnactedFixedDatePlanReason
    missing_fact_ref: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Contradicted:
    reason: FinlandActualEnactedFixedDatePlanReason
    witness_refs: tuple[str, ...]


type FinlandActualEnactedFixedDateOccurrenceTerminal = (
    IncludedExecutable
    | ExcludedHistoryDomain
    | ExcludedApplicability
    | WithheldLocal
    | WithheldTransitive
    | Conflicting
    | Invalid
    | Unavailable
    | Contradicted
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateOccurrenceTerminalRow:
    occurrence_id: str
    terminal: FinlandActualEnactedFixedDateOccurrenceTerminal

    def __post_init__(self) -> None:
        _require_root(self.occurrence_id, "plan occurrence terminal id")
        if type(self.terminal) not in (
            IncludedExecutable,
            ExcludedHistoryDomain,
            ExcludedApplicability,
            WithheldLocal,
            WithheldTransitive,
            Conflicting,
            Invalid,
            Unavailable,
            Contradicted,
        ):
            raise TypeError("plan occurrence terminal is outside the closed algebra")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncludedStandaloneEvent:
    event_ref: str
    effective_instant: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedEventHistoryDomain:
    reason: FinlandActualEnactedFixedDatePlanReason


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedEventApplicability:
    reason: FinlandActualEnactedFixedDatePlanReason


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class InvalidStandaloneEvent:
    reason: FinlandActualEnactedFixedDatePlanReason


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnavailableStandaloneEvent:
    reason: FinlandActualEnactedFixedDatePlanReason


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ContradictedStandaloneEvent:
    reason: FinlandActualEnactedFixedDatePlanReason
    witness_refs: tuple[str, ...]


type FinlandActualEnactedFixedDateStandaloneEventTerminal = (
    IncludedStandaloneEvent
    | ExcludedEventHistoryDomain
    | ExcludedEventApplicability
    | InvalidStandaloneEvent
    | UnavailableStandaloneEvent
    | ContradictedStandaloneEvent
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateStandaloneEventTerminalRow:
    event_id: str
    terminal: FinlandActualEnactedFixedDateStandaloneEventTerminal

    def __post_init__(self) -> None:
        _require_text(self.event_id, "plan standalone event id")
        if type(self.terminal) not in (
            IncludedStandaloneEvent,
            ExcludedEventHistoryDomain,
            ExcludedEventApplicability,
            InvalidStandaloneEvent,
            UnavailableStandaloneEvent,
            ContradictedStandaloneEvent,
        ):
            raise TypeError("standalone event terminal is outside the closed algebra")


class FinlandSameDateDependencyRule(StrEnum):
    DECLARED_TYPED_ORDER = _DEPENDENCY_RULE_ID


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandSameDateDependencyWitness:
    source_fact_ref: str

    def __post_init__(self) -> None:
        _require_text(self.source_fact_ref, "same-date dependency witness")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SameDateDependency:
    predecessor: str
    dependent: str
    rule: FinlandSameDateDependencyRule
    witness: FinlandSameDateDependencyWitness

    def __post_init__(self) -> None:
        _require_root(self.predecessor, "dependency predecessor")
        _require_root(self.dependent, "dependency dependent")
        if self.predecessor == self.dependent:
            raise ValueError("same-date dependency must be irreflexive")
        if type(self.rule) is not FinlandSameDateDependencyRule:
            raise TypeError("same-date dependency rule must be exactly typed")
        if type(self.witness) is not FinlandSameDateDependencyWitness:
            raise TypeError("same-date dependency witness must be exactly typed")


class FinlandSameDateConflictRule(StrEnum):
    OVERLAPPING_WRITE_REGION = _CONFLICT_RULE_ID


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandSameDateConflictWitness:
    overlapping_addresses: tuple[LegalAddress, ...]

    def __post_init__(self) -> None:
        if type(self.overlapping_addresses) is not tuple or not self.overlapping_addresses:
            raise ValueError("same-date conflict witness requires an overlap")
        if any(type(address) is not LegalAddress for address in self.overlapping_addresses):
            raise TypeError("same-date conflict addresses must be exactly typed")
        canonical = tuple(
            sorted(
                set(self.overlapping_addresses),
                key=lambda address: canonical_json_bytes(
                    _address_projection(address)
                ),
            )
        )
        if self.overlapping_addresses != canonical:
            raise ValueError(
                "same-date conflict addresses must be a canonical distinct set"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SameDateConflict:
    first: str
    second: str
    rule: FinlandSameDateConflictRule
    witness: FinlandSameDateConflictWitness
    conflict_ref: str = field(init=False)

    def __post_init__(self) -> None:
        _require_root(self.first, "conflict first endpoint")
        _require_root(self.second, "conflict second endpoint")
        if self.first >= self.second:
            raise ValueError("same-date conflict endpoints must be canonical and distinct")
        if type(self.rule) is not FinlandSameDateConflictRule:
            raise TypeError("same-date conflict rule must be exactly typed")
        if type(self.witness) is not FinlandSameDateConflictWitness:
            raise TypeError("same-date conflict witness must be exactly typed")
        object.__setattr__(
            self,
            "conflict_ref",
            leaf_hash(
                _CONFLICT_DOMAIN + ".relation.v1",
                {
                    "first": self.first,
                    "second": self.second,
                    "rule": self.rule.value,
                    "overlapping_addresses": [
                        _address_projection(address)
                        for address in self.witness.overlapping_addresses
                    ],
                },
            ),
        )

    def connects(self, left: str, right: str) -> bool:
        return {left, right} == {self.first, self.second}


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanMember:
    member_ref: str
    occurrence_id: str
    replace_action_root: str
    affecting_work_id: str
    source_member_order: int
    effective_instant: str
    write_regions: tuple[LegalAddress, ...]

    def __post_init__(self) -> None:
        _require_root(self.member_ref, "plan member ref")
        _require_root(self.occurrence_id, "plan member occurrence id")
        _require_root(self.replace_action_root, "plan member action root")
        _require_text(self.affecting_work_id, "plan member affecting work", 80)
        if type(self.source_member_order) is not int or self.source_member_order < 0:
            raise ValueError("plan member source order must be non-negative")
        _require_date(self.effective_instant, "plan member effective instant")
        if type(self.write_regions) is not tuple or not self.write_regions:
            raise ValueError("plan member requires a write region")
        if any(type(address) is not LegalAddress for address in self.write_regions):
            raise TypeError("plan member write regions must be exactly typed")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateStandaloneEventMember:
    event_ref: str
    event_id: str
    effective_instant: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateWave:
    effective_instant: str
    occurrence_member_refs: tuple[str, ...]
    event_refs: tuple[str, ...]


class FinlandPlanInputOwnerKind(StrEnum):
    POSITIVE_OCCURRENCE = "positive_occurrence"
    NON_POSITIVE_MEMBER = "non_positive_member"
    UPSTREAM_RESIDUAL = "upstream_residual"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateInputCrosswalkRow:
    input_ref: str
    owner_kind: FinlandPlanInputOwnerKind
    owner_ref: str


class FinlandPlanComputationStatus(StrEnum):
    NOT_COMPUTED = "not_computed"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanResidual:
    reason: FinlandActualEnactedFixedDatePlanReason
    unit_ref: str
    contradicted: bool

    def __post_init__(self) -> None:
        if type(self.reason) is not FinlandActualEnactedFixedDatePlanReason:
            raise TypeError("plan residual reason must be exactly typed")
        _require_text(self.unit_ref, "plan residual unit ref")
        if type(self.contradicted) is not bool:
            raise TypeError("plan residual contradiction flag must be bool")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanInput:
    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    date_facts: FinlandActualEnactedFixedDateFactPopulation
    standalone_events: FinlandActualEnactedFixedDateStandaloneEventPopulation
    profile: FinlandActualEnactedFixedDatePlanProfile
    policy: BranchContext
    migrations: FinlandActualEnactedFixedDateMigrationPopulation
    committed_contributions: (
        FinlandActualEnactedFixedDateCommittedContributionPopulation
    )
    def __post_init__(self) -> None:
        expected_types = (
            type(self.checked_handoff) is FinlandCheckedCompiledExactSectionReplace,
            type(self.date_facts) is FinlandActualEnactedFixedDateFactPopulation,
            type(self.standalone_events)
            is FinlandActualEnactedFixedDateStandaloneEventPopulation,
            type(self.profile) is FinlandActualEnactedFixedDatePlanProfile,
            type(self.policy) is BranchContext,
            type(self.migrations)
            is FinlandActualEnactedFixedDateMigrationPopulation,
            type(self.committed_contributions)
            is FinlandActualEnactedFixedDateCommittedContributionPopulation,
        )
        if not all(expected_types):
            raise TypeError("plan input requires exact immutable carriers")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateCheckedOccurrenceInput:
    """Checker-complete typed inputs for one positive W2A occurrence."""

    occurrence: CompiledExactSectionReplace
    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    request_affecting_work_id: str
    occurrence_profile: FinlandSourceFormulaOccurrenceProfile
    source_claims: FinlandCompiledExactSectionReplaceSourceClaims
    source_member_order: int
    target_regions: tuple[LegalAddress, ...]
    write_regions: tuple[LegalAddress, ...]

    def __post_init__(self) -> None:
        if type(self.occurrence) is not CompiledExactSectionReplace:
            raise TypeError("checked occurrence input must retain the exact occurrence")
        if type(self.checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
            raise TypeError("checked occurrence input must retain its exact handoff")
        _require_text(
            self.request_affecting_work_id,
            "checked occurrence request affecting work",
            80,
        )
        if type(self.occurrence_profile) is not FinlandSourceFormulaOccurrenceProfile:
            raise TypeError("checked occurrence input profile must be exactly typed")
        if (
            type(self.source_claims)
            is not FinlandCompiledExactSectionReplaceSourceClaims
        ):
            raise TypeError("checked occurrence input source claims must be exactly typed")
        if type(self.source_member_order) is not int or self.source_member_order < 0:
            raise ValueError("checked occurrence source order must be non-negative")
        for field_name, regions in (
            ("target regions", self.target_regions),
            ("write regions", self.write_regions),
        ):
            if type(regions) is not tuple or not regions:
                raise ValueError(f"checked occurrence {field_name} must be non-empty")
            if any(type(region) is not LegalAddress for region in regions):
                raise TypeError(
                    f"checked occurrence {field_name} must be exactly typed"
                )

        compiled = self.occurrence.occurrence
        expected_region = (compiled.construction.target.address,)
        matching = tuple(
            terminal
            for terminal in self.checked_handoff.account.member_terminals
            if type(terminal) is CompiledExactSectionReplace
            and terminal.occurrence.occurrence_id == compiled.occurrence_id
        )
        if (
            len(matching) != 1
            or matching[0] != self.occurrence
            or self.request_affecting_work_id
            != compiled.source.request.affecting_work_id
            or self.occurrence_profile != compiled.source.request.profile
            or self.source_claims != compiled.source_claims
            or self.source_member_order != self.occurrence.source_relation.source_order
            or self.target_regions != expected_region
            or self.write_regions != expected_region
        ):
            raise ValueError(
                "checked occurrence input differs from its retained W2A occurrence"
            )


def _checked_occurrence_input(
    occurrence: CompiledExactSectionReplace,
    checked_handoff: FinlandCheckedCompiledExactSectionReplace,
) -> FinlandActualEnactedFixedDateCheckedOccurrenceInput:
    compiled = occurrence.occurrence
    region = (compiled.construction.target.address,)
    return FinlandActualEnactedFixedDateCheckedOccurrenceInput(
        occurrence=occurrence,
        checked_handoff=checked_handoff,
        request_affecting_work_id=compiled.source.request.affecting_work_id,
        occurrence_profile=compiled.source.request.profile,
        source_claims=compiled.source_claims,
        source_member_order=occurrence.source_relation.source_order,
        target_regions=region,
        write_regions=region,
    )


def _checked_occurrence_input_projection(
    checked_input: FinlandActualEnactedFixedDateCheckedOccurrenceInput,
) -> dict[str, JsonValue]:
    occurrence = checked_input.occurrence.occurrence
    return {
        "occurrence_id": occurrence.occurrence_id,
        "replace_action_root": occurrence.construction.replace_action_root,
        "checked_account_root": checked_input.checked_handoff.account.account_root,
        "request_affecting_work_id": checked_input.request_affecting_work_id,
        "source_member_order": checked_input.source_member_order,
        "occurrence_profile": {
            "source_artifact_id": checked_input.occurrence_profile.source_artifact_id,
            "extraction_profile_id": checked_input.occurrence_profile.extraction_profile_id,
            "construction_family": checked_input.occurrence_profile.construction_family,
            "occurrence_discriminator": (
                checked_input.occurrence_profile.occurrence_discriminator
            ),
            "expected_logical_kind": (
                checked_input.occurrence_profile.expected_logical_kind
            ),
            "expected_source_role": (
                checked_input.occurrence_profile.expected_source_role
            ),
            "expected_artifact_kind": (
                checked_input.occurrence_profile.expected_artifact_kind
            ),
            "expected_media_type": checked_input.occurrence_profile.expected_media_type,
            "expected_selection_rule_id": (
                checked_input.occurrence_profile.expected_selection_rule_id
            ),
        },
        "source_claims": {
            "temporal": checked_input.source_claims.temporal.value,
            "applicability": checked_input.source_claims.applicability.value,
            "lineage": checked_input.source_claims.lineage.value,
            "contextual_binding_need": (
                checked_input.source_claims.contextual_binding_need.value
            ),
        },
        "target_regions": [
            _address_projection(region) for region in checked_input.target_regions
        ],
        "write_regions": [
            _address_projection(region) for region in checked_input.write_regions
        ],
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanInputCarrier:
    """Closed frozen input from which every plan proposition is reconstructible."""

    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    date_facts: FinlandActualEnactedFixedDateRetainedFactPopulation
    standalone_events: (
        FinlandActualEnactedFixedDateRetainedStandaloneEventPopulation
    )
    profile: FinlandActualEnactedFixedDatePlanProfile
    policy: BranchContext
    migrations: FinlandActualEnactedFixedDateMigrationPopulation
    committed_contributions: (
        FinlandActualEnactedFixedDateCommittedContributionPopulation
    )
    positive_occurrences: tuple[
        FinlandActualEnactedFixedDateCheckedOccurrenceInput, ...
    ]
    input_subject_root: str = field(init=False)
    carrier_root: str = field(init=False)

    def __post_init__(self) -> None:
        expected_types = (
            type(self.checked_handoff) is FinlandCheckedCompiledExactSectionReplace,
            type(self.date_facts)
            is FinlandActualEnactedFixedDateRetainedFactPopulation,
            type(self.standalone_events)
            is FinlandActualEnactedFixedDateRetainedStandaloneEventPopulation,
            type(self.profile) is FinlandActualEnactedFixedDatePlanProfile,
            type(self.policy) is BranchContext,
            type(self.migrations)
            is FinlandActualEnactedFixedDateMigrationPopulation,
            type(self.committed_contributions)
            is FinlandActualEnactedFixedDateCommittedContributionPopulation,
            type(self.positive_occurrences) is tuple,
        )
        if (
            not all(expected_types)
            or any(
                type(occurrence)
                is not FinlandActualEnactedFixedDateCheckedOccurrenceInput
                for occurrence in self.positive_occurrences
            )
        ):
            raise TypeError("plan input carrier requires exact immutable inputs")
        if self.date_facts.facts != tuple(
            sorted(self.date_facts.facts, key=lambda fact: canonical_json_bytes(
                _retained_fact_projection(fact)
            ))
        ):
            raise ValueError("plan input carrier date facts must be canonical")
        if self.standalone_events.events != tuple(
            sorted(
                self.standalone_events.events,
                key=lambda event: canonical_json_bytes(event.projection()),
            )
        ):
            raise ValueError("plan input carrier events must be canonical")
        if self.migrations.unit_refs != tuple(sorted(self.migrations.unit_refs)):
            raise ValueError("plan input carrier migrations must be canonical")
        if self.committed_contributions.unit_refs != tuple(
            sorted(self.committed_contributions.unit_refs)
        ):
            raise ValueError("plan input carrier contributions must be canonical")
        expected_occurrences = tuple(
            sorted(
                (
                    _checked_occurrence_input(terminal, self.checked_handoff)
                    for terminal in self.checked_handoff.account.member_terminals
                    if type(terminal) is CompiledExactSectionReplace
                ),
                key=lambda retained: (
                    retained.source_member_order,
                    retained.occurrence.occurrence.occurrence_id,
                ),
            )
        )
        if self.positive_occurrences != expected_occurrences:
            raise ValueError(
                "plan input carrier positive occurrences are not the W2A denominator"
            )
        object.__setattr__(self, "input_subject_root", _input_subject_root(self))
        object.__setattr__(
            self,
            "carrier_root",
            leaf_hash(_INPUT_CARRIER_DOMAIN, _input_carrier_projection(self)),
        )

    @classmethod
    def from_plan_input(
        cls,
        plan_input: FinlandActualEnactedFixedDatePlanInput,
    ) -> "FinlandActualEnactedFixedDatePlanInputCarrier":
        if type(plan_input) is not FinlandActualEnactedFixedDatePlanInput:
            raise TypeError("plan input carrier requires the exact plan input")
        positives = tuple(
            sorted(
                (
                    _checked_occurrence_input(terminal, plan_input.checked_handoff)
                    for terminal in plan_input.checked_handoff.account.member_terminals
                    if type(terminal) is CompiledExactSectionReplace
                ),
                key=lambda retained: (
                    retained.source_member_order,
                    retained.occurrence.occurrence.occurrence_id,
                ),
            )
        )
        return cls(
            checked_handoff=plan_input.checked_handoff,
            date_facts=(
                FinlandActualEnactedFixedDateRetainedFactPopulation.capture(
                    plan_input.date_facts
                )
            ),
            standalone_events=(
                FinlandActualEnactedFixedDateRetainedStandaloneEventPopulation.capture(
                    plan_input.standalone_events
                )
            ),
            profile=plan_input.profile,
            policy=plan_input.policy,
            migrations=FinlandActualEnactedFixedDateMigrationPopulation(
                unit_refs=tuple(sorted(plan_input.migrations.unit_refs)),
                claimed_population_root=plan_input.migrations.claimed_population_root,
            ),
            committed_contributions=(
                FinlandActualEnactedFixedDateCommittedContributionPopulation(
                    unit_refs=tuple(
                        sorted(plan_input.committed_contributions.unit_refs)
                    ),
                    claimed_population_root=(
                        plan_input.committed_contributions.claimed_population_root
                    ),
                )
            ),
            positive_occurrences=positives,
        )

    def recompute_input_subject_root(self) -> str:
        return _input_subject_root(self)

    def recompute_carrier_root(self) -> str:
        return leaf_hash(_INPUT_CARRIER_DOMAIN, _input_carrier_projection(self))

    def restore_plan_input(self) -> FinlandActualEnactedFixedDatePlanInput:
        """Restore a fresh exact checker input from only retained values."""

        return FinlandActualEnactedFixedDatePlanInput(
            checked_handoff=self.checked_handoff,
            date_facts=self.date_facts.restore(),
            standalone_events=self.standalone_events.restore(),
            profile=self.profile,
            policy=self.policy,
            migrations=self.migrations,
            committed_contributions=self.committed_contributions,
        )


def _input_carrier_projection(
    carrier: FinlandActualEnactedFixedDatePlanInputCarrier,
) -> dict[str, JsonValue]:
    if type(carrier) is not FinlandActualEnactedFixedDatePlanInputCarrier:
        raise TypeError("input carrier projection requires the exact carrier")

    def checked_projection(
        checked: FinlandCheckedCompiledExactSectionReplace,
    ) -> dict[str, JsonValue]:
        agreement = checked.agreement
        return {
            "source_population_root": checked.account.source_population.population_root,
            "successful_population_root": checked.account.successful_population_root,
            "account_root": checked.account.account_root,
            "agreement": {
                "checker_id": agreement.checker_id,
                "boundary": agreement.boundary,
                "checked_population_root": agreement.checked_population_root,
                "occurrence_ids": list(agreement.occurrence_ids),
                "replace_action_roots": list(agreement.replace_action_roots),
                "successful_population_root": agreement.successful_population_root,
                "account_root": agreement.account_root,
                "input_member_total": agreement.input_member_total,
                "positive_terminal_total": agreement.positive_terminal_total,
                "non_positive_terminal_total": agreement.non_positive_terminal_total,
                "upstream_residual_terminal_total": (
                    agreement.upstream_residual_terminal_total
                ),
            },
        }

    return {
        "schema": "lawvm.fi.actual_enacted_fixed_date_input_carrier.v4",
        "input_subject_root": carrier.input_subject_root,
        "checked_handoff": checked_projection(carrier.checked_handoff),
        "date_facts": {
            "claimed_population_root": carrier.date_facts.claimed_population_root,
            "recomputed_population_root": carrier.date_facts.recompute_population_root(),
            "facts": sorted(
                (
                    _retained_fact_projection(fact)
                    for fact in carrier.date_facts.facts
                ),
                key=canonical_json_bytes,
            ),
        },
        "standalone_events": {
            "claimed_population_root": (
                carrier.standalone_events.claimed_population_root
            ),
            "recomputed_population_root": (
                carrier.standalone_events.recompute_population_root()
            ),
            "events": sorted(
                (
                    event.projection()
                    for event in carrier.standalone_events.events
                ),
                key=canonical_json_bytes,
            ),
        },
        "profile": _profile_projection(carrier.profile),
        "policy": _policy_projection(carrier.policy),
        "migrations": {
            "claimed_population_root": carrier.migrations.claimed_population_root,
            "recomputed_population_root": carrier.migrations.recompute_population_root(),
            "unit_refs": sorted(carrier.migrations.unit_refs),
        },
        "committed_contributions": {
            "claimed_population_root": (
                carrier.committed_contributions.claimed_population_root
            ),
            "recomputed_population_root": (
                carrier.committed_contributions.recompute_population_root()
            ),
            "unit_refs": sorted(carrier.committed_contributions.unit_refs),
        },
        "positive_occurrences": [
            _checked_occurrence_input_projection(occurrence)
            for occurrence in carrier.positive_occurrences
        ],
    }


def consume_finland_actual_enacted_fixed_date_plan_input(
    *,
    result_builder: ProcessResultBuilder,
    date_facts: FinlandActualEnactedFixedDateFactPopulation,
    standalone_events: FinlandActualEnactedFixedDateStandaloneEventPopulation,
    profile: FinlandActualEnactedFixedDatePlanProfile,
    policy: BranchContext,
    migrations: FinlandActualEnactedFixedDateMigrationPopulation,
    committed_contributions: (
        FinlandActualEnactedFixedDateCommittedContributionPopulation
    ),
) -> FinlandActualEnactedFixedDatePlanInput:
    """Consume the process-local handoff exactly once into the closed input."""

    if type(result_builder) is not ProcessResultBuilder:
        raise TypeError("plan input consumer requires the exact process builder")
    checked = result_builder._consume_checked_compiled_exact_section_replace()
    return FinlandActualEnactedFixedDatePlanInput(
        checked_handoff=checked,
        date_facts=date_facts,
        standalone_events=standalone_events,
        profile=profile,
        policy=policy,
        migrations=migrations,
        committed_contributions=committed_contributions,
    )


def _input_subject_root(
    plan_input: (
        FinlandActualEnactedFixedDatePlanInput
        | FinlandActualEnactedFixedDatePlanInputCarrier
    ),
) -> str:
    return leaf_hash(
        _INPUT_SUBJECT_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_plan_input.v3",
            "profile": _profile_projection(plan_input.profile),
            "policy": _policy_projection(plan_input.policy),
            "policy_root": _policy_root(plan_input.policy),
            "w2a_handoff": {
                "account_root": plan_input.checked_handoff.account.account_root,
                "agreement": {
                    "checker_id": plan_input.checked_handoff.agreement.checker_id,
                    "checked_population_root": (
                        plan_input.checked_handoff.agreement.checked_population_root
                    ),
                    "successful_population_root": (
                        plan_input.checked_handoff.agreement.successful_population_root
                    ),
                    "account_root": plan_input.checked_handoff.agreement.account_root,
                },
            },
            "date_fact_population_root": plan_input.date_facts.claimed_population_root,
            "standalone_event_population_root": (
                plan_input.standalone_events.claimed_population_root
            ),
            "migration_population_root": plan_input.migrations.claimed_population_root,
            "contribution_population_root": (
                plan_input.committed_contributions.claimed_population_root
            ),
        },
    )


def _plan_member_ref(
    *,
    input_subject_root: str,
    occurrence_id: str,
    replace_action_root: str,
) -> str:
    return leaf_hash(
        _MEMBER_REF_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_member_ref.v2",
            "input_subject_root": input_subject_root,
            "occurrence_id": occurrence_id,
            "replace_action_root": replace_action_root,
        },
    )


def _event_ref(*, standalone: TemporalStandaloneEvent) -> str:
    return leaf_hash(
        _EVENT_REF_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_event_ref.v1",
            "event": _event_projection(standalone),
        },
    )


def _occurrence_terminal_projection(
    row: FinlandActualEnactedFixedDateOccurrenceTerminalRow,
) -> dict[str, JsonValue]:
    terminal = row.terminal
    common: dict[str, JsonValue] = {"occurrence_id": row.occurrence_id}
    if type(terminal) is IncludedExecutable:
        common.update(
            terminal="included_executable",
            member_ref=terminal.member_ref,
            effective_instant=terminal.effective_instant,
        )
    elif type(terminal) is ExcludedHistoryDomain:
        common.update(
            terminal="excluded_history_domain",
            reason=terminal.reason.value,
            witness_refs=list(terminal.witness_refs),
        )
    elif type(terminal) is ExcludedApplicability:
        common.update(
            terminal="excluded_applicability",
            reason=terminal.reason.value,
            witness_refs=list(terminal.witness_refs),
        )
    elif type(terminal) is WithheldLocal:
        common.update(
            terminal="withheld_local",
            reason=terminal.reason.value,
            witness_refs=list(terminal.witness_refs),
        )
    elif type(terminal) is WithheldTransitive:
        common.update(
            terminal="withheld_transitive",
            predecessor_refs=list(terminal.predecessor_refs),
        )
    elif type(terminal) is Conflicting:
        common.update(terminal="conflicting", conflict_refs=list(terminal.conflict_refs))
    elif type(terminal) is Invalid:
        common.update(
            terminal="invalid",
            reason=terminal.reason.value,
            offending_fact_ref=terminal.offending_fact_ref,
        )
    elif type(terminal) is Unavailable:
        common.update(
            terminal="unavailable",
            reason=terminal.reason.value,
            missing_fact_ref=terminal.missing_fact_ref,
        )
    elif type(terminal) is Contradicted:
        common.update(
            terminal="contradicted",
            reason=terminal.reason.value,
            witness_refs=list(terminal.witness_refs),
        )
    else:
        raise TypeError("occurrence terminal is outside the closed algebra")
    return common


def _event_terminal_projection(
    row: FinlandActualEnactedFixedDateStandaloneEventTerminalRow,
) -> dict[str, JsonValue]:
    terminal = row.terminal
    common: dict[str, JsonValue] = {"event_id": row.event_id}
    if type(terminal) is IncludedStandaloneEvent:
        common.update(
            terminal="included_standalone_event",
            event_ref=terminal.event_ref,
            effective_instant=terminal.effective_instant,
        )
    elif type(terminal) is ExcludedEventHistoryDomain:
        common.update(
            terminal="excluded_event_history_domain",
            reason=terminal.reason.value,
        )
    elif type(terminal) is ExcludedEventApplicability:
        common.update(
            terminal="excluded_event_applicability",
            reason=terminal.reason.value,
        )
    elif type(terminal) is InvalidStandaloneEvent:
        common.update(
            terminal="invalid_standalone_event",
            reason=terminal.reason.value,
        )
    elif type(terminal) is UnavailableStandaloneEvent:
        common.update(
            terminal="unavailable_standalone_event",
            reason=terminal.reason.value,
        )
    elif type(terminal) is ContradictedStandaloneEvent:
        common.update(
            terminal="contradicted_standalone_event",
            reason=terminal.reason.value,
            witness_refs=list(terminal.witness_refs),
        )
    else:
        raise TypeError("event terminal is outside the closed algebra")
    return common


def _member_projection(
    member: FinlandActualEnactedFixedDatePlanMember,
) -> dict[str, JsonValue]:
    return {
        "member_ref": member.member_ref,
        "occurrence_id": member.occurrence_id,
        "replace_action_root": member.replace_action_root,
        "affecting_work_id": member.affecting_work_id,
        "source_member_order": member.source_member_order,
        "effective_instant": member.effective_instant,
        "write_regions": [_address_projection(address) for address in member.write_regions],
    }


def _dependency_projection(dependency: SameDateDependency) -> dict[str, JsonValue]:
    return {
        "predecessor": dependency.predecessor,
        "dependent": dependency.dependent,
        "rule": dependency.rule.value,
        "witness": dependency.witness.source_fact_ref,
    }


def _conflict_projection(conflict: SameDateConflict) -> dict[str, JsonValue]:
    return {
        "conflict_ref": conflict.conflict_ref,
        "first": conflict.first,
        "second": conflict.second,
        "rule": conflict.rule.value,
        "overlapping_addresses": [
            _address_projection(address)
            for address in conflict.witness.overlapping_addresses
        ],
    }


def _wave_projection(wave: FinlandActualEnactedFixedDateWave) -> dict[str, JsonValue]:
    return {
        "effective_instant": wave.effective_instant,
        "occurrence_member_refs": list(wave.occurrence_member_refs),
        "event_refs": list(wave.event_refs),
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateLinearization:
    occurrence_member_refs: tuple[str, ...]
    event_refs: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanCoverage:
    w2a_member_inputs: int
    w2a_residual_inputs: int
    crosswalk_rows: int
    positive_occurrences: int
    occurrence_terminals: int
    standalone_event_inputs: int
    standalone_event_terminals: int
    executable_occurrences: int
    executable_events: int

    def __post_init__(self) -> None:
        counts = (
            self.w2a_member_inputs,
            self.w2a_residual_inputs,
            self.crosswalk_rows,
            self.positive_occurrences,
            self.occurrence_terminals,
            self.standalone_event_inputs,
            self.standalone_event_terminals,
            self.executable_occurrences,
            self.executable_events,
        )
        if any(type(count) is not int or count < 0 for count in counts):
            raise ValueError("plan coverage counts must be non-negative ints")
        if self.crosswalk_rows != self.w2a_member_inputs + self.w2a_residual_inputs:
            raise ValueError("plan crosswalk does not conserve the W2A denominator")
        if self.occurrence_terminals != self.positive_occurrences:
            raise ValueError("plan occurrence terminals do not conserve positives")
        if self.standalone_event_terminals != self.standalone_event_inputs:
            raise ValueError("plan event terminals do not conserve events")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlan:
    members: tuple[FinlandActualEnactedFixedDatePlanMember, ...]
    standalone_event_members: tuple[
        FinlandActualEnactedFixedDateStandaloneEventMember, ...
    ]
    dependencies: tuple[SameDateDependency, ...]
    conflicts: tuple[SameDateConflict, ...]
    waves: tuple[FinlandActualEnactedFixedDateWave, ...]
    linearization: FinlandActualEnactedFixedDateLinearization
    membership_root: str
    dependency_root: str
    conflict_root: str
    wave_root: str
    linearization_root: str
    plan_value_root: str

    authorizes_mutation = False
    replay_authorized = False


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanAccount:
    producer_id: str
    input_subject_root: str
    input_carrier: FinlandActualEnactedFixedDatePlanInputCarrier
    joins: tuple[FinlandActualEnactedFixedDateOccurrenceJoin, ...]
    occurrence_terminals: tuple[
        FinlandActualEnactedFixedDateOccurrenceTerminalRow, ...
    ]
    event_terminals: tuple[
        FinlandActualEnactedFixedDateStandaloneEventTerminalRow, ...
    ]
    input_crosswalk: tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...]
    members: tuple[FinlandActualEnactedFixedDatePlanMember, ...]
    standalone_event_members: tuple[
        FinlandActualEnactedFixedDateStandaloneEventMember, ...
    ]
    dependencies: tuple[SameDateDependency, ...]
    conflicts: tuple[SameDateConflict, ...]
    waves: tuple[FinlandActualEnactedFixedDateWave, ...]
    linearization: FinlandActualEnactedFixedDateLinearization
    residuals: tuple[FinlandActualEnactedFixedDatePlanResidual, ...]
    coverage: FinlandActualEnactedFixedDatePlanCoverage
    occurrence_terminal_root: str
    event_terminal_root: str
    input_crosswalk_root: str
    membership_root: str
    dependency_root: str
    conflict_root: str
    wave_root: str
    linearization_root: str
    plan_value_root: str | None
    whole_work_programme: FinlandPlanComputationStatus
    base_origin: FinlandPlanComputationStatus
    account_root: str

    authorizes_mutation = False
    replay_authorized = False

    def __post_init__(self) -> None:
        if type(self.input_carrier) is not FinlandActualEnactedFixedDatePlanInputCarrier:
            raise TypeError("plan account input carrier must be exactly typed")
        if self.input_carrier.input_subject_root != self.input_subject_root:
            raise ValueError("plan account input carrier does not join its subject root")
        if self.input_carrier.recompute_carrier_root() != self.input_carrier.carrier_root:
            raise ValueError("plan account input carrier root is stale")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Produced:
    plan: FinlandActualEnactedFixedDatePlan
    account: FinlandActualEnactedFixedDatePlanAccount

    authorizes_mutation = False
    replay_authorized = False


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Withheld:
    account: FinlandActualEnactedFixedDatePlanAccount

    authorizes_mutation = False
    replay_authorized = False


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlanUnavailable:
    account: FinlandActualEnactedFixedDatePlanAccount

    authorizes_mutation = False
    replay_authorized = False


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlanContradicted:
    account: FinlandActualEnactedFixedDatePlanAccount

    authorizes_mutation = False
    replay_authorized = False


type ActualEnactedFixedDatePlanOutcome = (
    Produced | Withheld | PlanUnavailable | PlanContradicted
)


def _addresses_overlap(left: LegalAddress, right: LegalAddress) -> bool:
    if left.root != right.root or left.special != right.special:
        return False
    smaller = min(len(left.path), len(right.path))
    if left.path[:smaller] != right.path[:smaller]:
        return False
    if left.ordinals and right.ordinals:
        ordinal_smaller = min(len(left.ordinals), len(right.ordinals))
        return left.ordinals[:ordinal_smaller] == right.ordinals[:ordinal_smaller]
    return True


def _same_date_conflicts(
    members: tuple[FinlandActualEnactedFixedDatePlanMember, ...],
) -> tuple[SameDateConflict, ...]:
    conflicts: list[SameDateConflict] = []
    for left, right in combinations(members, 2):
        if left.effective_instant != right.effective_instant:
            continue
        overlap_pairs = tuple(
            (left_address, right_address)
            for left_address in left.write_regions
            for right_address in right.write_regions
            if _addresses_overlap(left_address, right_address)
        )
        if not overlap_pairs:
            continue
        overlaps = tuple(
            sorted(
                {
                    address
                    for left_address, right_address in overlap_pairs
                    for address in (left_address, right_address)
                },
                key=lambda address: canonical_json_bytes(
                    _address_projection(address)
                ),
            )
        )
        first, second = sorted((left.member_ref, right.member_ref))
        conflicts.append(
            SameDateConflict(
                first=first,
                second=second,
                rule=FinlandSameDateConflictRule.OVERLAPPING_WRITE_REGION,
                witness=FinlandSameDateConflictWitness(
                    overlapping_addresses=overlaps
                ),
            )
        )
    return tuple(sorted(conflicts, key=lambda conflict: conflict.conflict_ref))


def _member_sort_key(
    member: FinlandActualEnactedFixedDatePlanMember,
) -> tuple[str, str, int, str]:
    return (
        member.effective_instant,
        member.affecting_work_id,
        member.source_member_order,
        member.occurrence_id,
    )


def _topological_linearization(
    members: tuple[FinlandActualEnactedFixedDatePlanMember, ...],
    dependencies: tuple[SameDateDependency, ...],
) -> tuple[str, ...]:
    by_ref = {member.member_ref: member for member in members}
    incoming = {member_ref: 0 for member_ref in by_ref}
    outgoing: dict[str, list[str]] = {member_ref: [] for member_ref in by_ref}
    for dependency in dependencies:
        if dependency.predecessor not in by_ref or dependency.dependent not in by_ref:
            raise ValueError("same-date dependency endpoint is outside membership")
        predecessor = by_ref[dependency.predecessor]
        dependent = by_ref[dependency.dependent]
        if predecessor.effective_instant != dependent.effective_instant:
            raise ValueError("same-date dependency crosses effective instants")
        incoming[dependency.dependent] += 1
        outgoing[dependency.predecessor].append(dependency.dependent)
    ready = sorted(
        (member for member in members if incoming[member.member_ref] == 0),
        key=_member_sort_key,
    )
    ordered: list[str] = []
    while ready:
        member = ready.pop(0)
        ordered.append(member.member_ref)
        for dependent_ref in sorted(outgoing[member.member_ref]):
            incoming[dependent_ref] -= 1
            if incoming[dependent_ref] == 0:
                ready.append(by_ref[dependent_ref])
                ready.sort(key=_member_sort_key)
    if len(ordered) != len(members):
        raise ValueError("same-date dependency relation contains a cycle")
    return tuple(ordered)


def _event_terminal(
    *,
    standalone: TemporalStandaloneEvent,
    stale_population: bool,
    duplicate: bool,
    affected_works: frozenset[str],
) -> tuple[
    FinlandActualEnactedFixedDateStandaloneEventTerminal,
    FinlandActualEnactedFixedDateStandaloneEventMember | None,
]:
    event = standalone.event
    if duplicate:
        return (
            InvalidStandaloneEvent(
                reason=FinlandActualEnactedFixedDatePlanReason.EVENT_INVALID
            ),
            None,
        )
    if stale_population:
        return (
            ContradictedStandaloneEvent(
                reason=FinlandActualEnactedFixedDatePlanReason.STALE_EVENT_POPULATION_ROOT,
                witness_refs=(standalone.event_id,),
            ),
            None,
        )
    if event.event_id != standalone.event_id:
        return (
            ContradictedStandaloneEvent(
                reason=FinlandActualEnactedFixedDatePlanReason.EVENT_CONTRADICTED,
                witness_refs=(standalone.event_id, event.event_id),
            ),
            None,
        )
    if event.binding_mode is not TemporalEventBindingMode.SCOPE_STANDALONE:
        return (
            InvalidStandaloneEvent(
                reason=FinlandActualEnactedFixedDatePlanReason.EVENT_INVALID
            ),
            None,
        )
    recomputed_date = temporal_event_execution_date(event)
    if not recomputed_date:
        return (
            UnavailableStandaloneEvent(
                reason=FinlandActualEnactedFixedDatePlanReason.EVENT_UNAVAILABLE
            ),
            None,
        )
    if standalone.execution_date != recomputed_date:
        return (
            ContradictedStandaloneEvent(
                reason=FinlandActualEnactedFixedDatePlanReason.EVENT_CONTRADICTED,
                witness_refs=(standalone.execution_date, recomputed_date),
            ),
            None,
        )
    try:
        _require_date(recomputed_date, "standalone event effective instant")
    except ValueError:
        return (
            InvalidStandaloneEvent(
                reason=FinlandActualEnactedFixedDatePlanReason.EVENT_INVALID
            ),
            None,
        )
    source = event.source
    if source is not None and (
        source.authority_layer != ENACTED_AUTHORITY
        or source.legal_status != COMMENCED_STATUS
        or source.branch_id
        or source.scenario_id
    ):
        return (
            ExcludedEventApplicability(
                reason=FinlandActualEnactedFixedDatePlanReason.EVENT_APPLICABILITY
            ),
            None,
        )
    target_statute = event.scope.target_statute
    if affected_works and target_statute and target_statute not in affected_works:
        return (
            ExcludedEventHistoryDomain(
                reason=FinlandActualEnactedFixedDatePlanReason.EVENT_HISTORY_DOMAIN
            ),
            None,
        )
    event_ref = _event_ref(standalone=standalone)
    return (
        IncludedStandaloneEvent(
            event_ref=event_ref,
            effective_instant=recomputed_date,
        ),
        FinlandActualEnactedFixedDateStandaloneEventMember(
            event_ref=event_ref,
            event_id=standalone.event_id,
            effective_instant=recomputed_date,
        ),
    )


def _crosswalk(
    account: FinlandCompiledExactSectionReplaceAccount,
) -> tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...]:
    rows: list[FinlandActualEnactedFixedDateInputCrosswalkRow] = []
    for terminal in account.member_terminals:
        if type(terminal) is CompiledExactSectionReplace:
            input_ref = terminal.occurrence.occurrence_id
            owner_kind = FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
            owner_ref = terminal.occurrence.occurrence_id
        elif type(terminal) is NonPositiveMember:
            input_ref = terminal.source_relation.member_effect.effect_root
            owner_kind = FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER
            owner_ref = leaf_hash(
                _INPUT_CROSSWALK_DOMAIN + ".non_positive.v1",
                {
                    "account_root": account.account_root,
                    "source_order": terminal.source_relation.source_order,
                    "effect_root": input_ref,
                    "disposition": terminal.disposition.value,
                },
            )
        else:
            raise TypeError("W2A member terminal is outside the closed algebra")
        rows.append(
            FinlandActualEnactedFixedDateInputCrosswalkRow(
                input_ref=input_ref,
                owner_kind=owner_kind,
                owner_ref=owner_ref,
            )
        )
    rows.extend(
        FinlandActualEnactedFixedDateInputCrosswalkRow(
            input_ref=residual.residual_id,
            owner_kind=FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL,
            owner_ref=residual.residual_id,
        )
        for residual in account.upstream_residuals
    )
    return tuple(
        sorted(rows, key=lambda row: (row.owner_kind.value, row.input_ref, row.owner_ref))
    )


def _rooted_rows(
    domain: str,
    schema: str,
    rows: list[dict[str, JsonValue]],
) -> str:
    return leaf_hash(domain, {"schema": schema, "rows": rows})


def _residual_projection(
    residual: FinlandActualEnactedFixedDatePlanResidual,
) -> dict[str, JsonValue]:
    return {
        "reason": residual.reason.value,
        "unit_ref": residual.unit_ref,
        "contradicted": residual.contradicted,
    }


def produce_finland_actual_enacted_fixed_date_plan(
    *,
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> ActualEnactedFixedDatePlanOutcome:
    """Produce a complete, deterministic, nonauthorizing fixed-date account."""

    if type(plan_input) is not FinlandActualEnactedFixedDatePlanInput:
        raise TypeError("plan producer accepts only the closed plan input")
    input_carrier = FinlandActualEnactedFixedDatePlanInputCarrier.from_plan_input(
        plan_input
    )
    checked = input_carrier.checked_handoff
    account = checked.account
    input_subject_root = input_carrier.input_subject_root
    residuals: list[FinlandActualEnactedFixedDatePlanResidual] = []

    try:
        w2a_verification = verify_finland_compiled_exact_section_replace(
            checked_population=account.source_population,
            product=account,
        )
        w2a_valid = w2a_verification == checked.agreement
    except (TypeError, ValueError):
        w2a_valid = False
    if not w2a_valid:
        residuals.append(
            FinlandActualEnactedFixedDatePlanResidual(
                reason=FinlandActualEnactedFixedDatePlanReason.JOIN_INVALID,
                unit_ref=account.account_root,
                contradicted=False,
            )
        )
    positive_inputs = input_carrier.positive_occurrences
    positives = tuple(checked_input.occurrence for checked_input in positive_inputs)

    fact_root_matches = (
        input_carrier.date_facts.claimed_population_root
        == input_carrier.date_facts.recompute_population_root()
    )
    if not fact_root_matches:
        residuals.append(
            FinlandActualEnactedFixedDatePlanResidual(
                reason=(
                    FinlandActualEnactedFixedDatePlanReason.STALE_FACT_POPULATION_ROOT
                ),
                unit_ref=input_carrier.date_facts.claimed_population_root,
                contradicted=True,
            )
        )
    facts_by_key: dict[
        tuple[str, str], list[FinlandActualEnactedFixedDateRetainedFactInput]
    ] = {}
    for fact in input_carrier.date_facts.facts:
        key = (
            fact.occurrence.occurrence.occurrence_id,
            fact.occurrence.occurrence.construction.replace_action_root,
        )
        facts_by_key.setdefault(key, []).append(fact)

    positive_keys = {
        (
            positive.occurrence.occurrence_id,
            positive.occurrence.construction.replace_action_root,
        )
        for positive in positives
    }
    for key, matching_facts in facts_by_key.items():
        if key not in positive_keys:
            for fact in matching_facts:
                residuals.append(
                    FinlandActualEnactedFixedDatePlanResidual(
                        reason=FinlandActualEnactedFixedDatePlanReason.EXTRA_FACT,
                        unit_ref=fact.occurrence.occurrence.occurrence_id,
                        contradicted=False,
                    )
                )

    joins: list[FinlandActualEnactedFixedDateOccurrenceJoin] = []
    provisional_members: list[FinlandActualEnactedFixedDatePlanMember] = []
    terminal_rows: list[FinlandActualEnactedFixedDateOccurrenceTerminalRow] = []
    for checked_input in positive_inputs:
        positive = checked_input.occurrence
        occurrence = positive.occurrence
        key = (occurrence.occurrence_id, occurrence.construction.replace_action_root)
        matching_facts = facts_by_key[key] if key in facts_by_key else []
        unique_fact = matching_facts[0] if len(matching_facts) == 1 else None
        if len(matching_facts) > 1:
            residuals.append(
                FinlandActualEnactedFixedDatePlanResidual(
                    reason=FinlandActualEnactedFixedDatePlanReason.DUPLICATE_FACT,
                    unit_ref=occurrence.occurrence_id,
                    contradicted=False,
                )
            )
        joined = join_finland_actual_enacted_fixed_date_occurrence(
            checked=checked_input.checked_handoff,
            occurrence=positive,
            source_witness=(
                unique_fact.source_witness.restore()
                if unique_fact is not None
                and unique_fact.source_witness is not None
                else None
            ),
            qualification=(
                unique_fact.qualification if unique_fact is not None else None
            ),
            temporal_authority=(
                unique_fact.temporal_authority if unique_fact is not None else None
            ),
            policy=input_carrier.policy,
            profile=input_carrier.profile,
            aggregate_root_matches=fact_root_matches,
        )
        joins.append(joined)
        join_terminal = joined.terminal
        if type(join_terminal) is ActualEnactedFixedDateMember:
            member_ref = _plan_member_ref(
                input_subject_root=input_subject_root,
                occurrence_id=join_terminal.occurrence_id,
                replace_action_root=join_terminal.replace_action_root,
            )
            provisional_members.append(
                FinlandActualEnactedFixedDatePlanMember(
                    member_ref=member_ref,
                    occurrence_id=join_terminal.occurrence_id,
                    replace_action_root=join_terminal.replace_action_root,
                    affecting_work_id=checked_input.request_affecting_work_id,
                    source_member_order=checked_input.source_member_order,
                    effective_instant=join_terminal.effective_instant,
                    write_regions=checked_input.write_regions,
                )
            )
            terminal = IncludedExecutable(
                member_ref=member_ref,
                effective_instant=join_terminal.effective_instant,
            )
        elif type(join_terminal) is ActualEnactedFixedDateFactInvalid:
            terminal = Invalid(
                reason=FinlandActualEnactedFixedDatePlanReason.JOIN_INVALID,
                offending_fact_ref=join_terminal.offending_fact_ref,
            )
        elif type(join_terminal) is ActualEnactedFixedDateFactUnavailable:
            if not matching_facts:
                unavailable_reason = (
                    FinlandActualEnactedFixedDatePlanReason.MISSING_FACT
                )
            elif len(matching_facts) > 1:
                unavailable_reason = (
                    FinlandActualEnactedFixedDatePlanReason.DUPLICATE_FACT
                )
            else:
                unavailable_reason = (
                    FinlandActualEnactedFixedDatePlanReason.JOIN_UNAVAILABLE
                )
            terminal = Unavailable(
                reason=unavailable_reason,
                missing_fact_ref=join_terminal.missing_fact_ref,
            )
        elif type(join_terminal) is ActualEnactedFixedDateFactContradicted:
            terminal = Contradicted(
                reason=FinlandActualEnactedFixedDatePlanReason.JOIN_CONTRADICTED,
                witness_refs=join_terminal.witness_refs,
            )
        elif type(join_terminal) is ActualEnactedFixedDateDomainExcluded:
            if join_terminal.axis is FinlandFixedDateExclusionAxis.APPLICABILITY:
                terminal = ExcludedApplicability(
                    reason=FinlandActualEnactedFixedDatePlanReason.JOIN_DOMAIN_EXCLUDED,
                    witness_refs=join_terminal.witness_refs,
                )
            else:
                terminal = ExcludedHistoryDomain(
                    reason=FinlandActualEnactedFixedDatePlanReason.JOIN_DOMAIN_EXCLUDED,
                    witness_refs=join_terminal.witness_refs,
                )
        else:
            raise TypeError("join terminal is outside the closed algebra")
        terminal_rows.append(
            FinlandActualEnactedFixedDateOccurrenceTerminalRow(
                occurrence_id=occurrence.occurrence_id,
                terminal=terminal,
            )
        )

    conflicts = _same_date_conflicts(tuple(provisional_members))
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
            FinlandActualEnactedFixedDateOccurrenceTerminalRow
        ] = []
        for row in terminal_rows:
            member = member_by_occurrence.get(row.occurrence_id)
            if member is None or member.member_ref not in conflicted_refs:
                replaced_rows.append(row)
                continue
            conflict_refs = tuple(
                conflict.conflict_ref
                for conflict in conflicts
                if member.member_ref in (conflict.first, conflict.second)
            )
            replaced_rows.append(
                FinlandActualEnactedFixedDateOccurrenceTerminalRow(
                    occurrence_id=row.occurrence_id,
                    terminal=Conflicting(conflict_refs=conflict_refs),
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
            key=_member_sort_key,
        )
    )

    event_root_matches = (
        input_carrier.standalone_events.claimed_population_root
        == input_carrier.standalone_events.recompute_population_root()
    )
    standalone_events = tuple(
        snapshot.restore() for snapshot in input_carrier.standalone_events.events
    )
    event_id_counts: dict[str, int] = {}
    for standalone in standalone_events:
        event_id_counts[standalone.event_id] = (
            event_id_counts.get(standalone.event_id, 0) + 1
        )
    affected_works = frozenset(
        positive.occurrence.construction.affected_work_id for positive in positives
    )
    event_rows: list[FinlandActualEnactedFixedDateStandaloneEventTerminalRow] = []
    event_members: list[FinlandActualEnactedFixedDateStandaloneEventMember] = []
    for standalone in standalone_events:
        event_terminal, event_member = _event_terminal(
            standalone=standalone,
            stale_population=not event_root_matches,
            duplicate=event_id_counts[standalone.event_id] != 1,
            affected_works=affected_works,
        )
        event_rows.append(
            FinlandActualEnactedFixedDateStandaloneEventTerminalRow(
                event_id=standalone.event_id,
                terminal=event_terminal,
            )
        )
        if event_member is not None:
            event_members.append(event_member)
    if not event_root_matches and not standalone_events:
        residuals.append(
            FinlandActualEnactedFixedDatePlanResidual(
                reason=FinlandActualEnactedFixedDatePlanReason.STALE_EVENT_POPULATION_ROOT,
                unit_ref=input_carrier.standalone_events.claimed_population_root,
                contradicted=True,
            )
        )

    for population, nonempty_reason in (
        (
            input_carrier.migrations,
            FinlandActualEnactedFixedDatePlanReason.NONEMPTY_MIGRATION_POPULATION,
        ),
        (
            input_carrier.committed_contributions,
            FinlandActualEnactedFixedDatePlanReason.NONEMPTY_CONTRIBUTION_POPULATION,
        ),
    ):
        live_root = population.recompute_population_root()
        if population.claimed_population_root != live_root:
            residuals.append(
                FinlandActualEnactedFixedDatePlanResidual(
                    reason=FinlandActualEnactedFixedDatePlanReason.EMPTY_ARM_ROOT_DISAGREEMENT,
                    unit_ref=population.claimed_population_root,
                    contradicted=True,
                )
            )
        elif population.unit_refs:
            residuals.extend(
                FinlandActualEnactedFixedDatePlanResidual(
                    reason=nonempty_reason,
                    unit_ref=unit_ref,
                    contradicted=False,
                )
                for unit_ref in population.unit_refs
            )

    dependencies: tuple[SameDateDependency, ...] = ()
    occurrence_linearization = _topological_linearization(members, dependencies)
    event_members_tuple = tuple(
        sorted(event_members, key=lambda member: (member.effective_instant, member.event_id))
    )
    event_linearization = tuple(member.event_ref for member in event_members_tuple)
    linearization = FinlandActualEnactedFixedDateLinearization(
        occurrence_member_refs=occurrence_linearization,
        event_refs=event_linearization,
    )
    instants = sorted(
        {member.effective_instant for member in members}
        | {member.effective_instant for member in event_members_tuple}
    )
    waves = tuple(
        FinlandActualEnactedFixedDateWave(
            effective_instant=instant,
            occurrence_member_refs=tuple(
                member_ref
                for member_ref in occurrence_linearization
                if next(
                    member for member in members if member.member_ref == member_ref
                ).effective_instant
                == instant
            ),
            event_refs=tuple(
                member.event_ref
                for member in event_members_tuple
                if member.effective_instant == instant
            ),
        )
        for instant in instants
    )

    terminal_rows_tuple = tuple(
        sorted(terminal_rows, key=lambda row: row.occurrence_id)
    )
    event_rows_tuple = tuple(
        sorted(event_rows, key=lambda row: (row.event_id, str(type(row.terminal))))
    )
    crosswalk = tuple(
        sorted(
            (
                row
                for row in _crosswalk(account)
            ),
            key=lambda row: (row.owner_kind.value, row.input_ref, row.owner_ref),
        )
    )
    joins_tuple = tuple(sorted(joins, key=lambda joined: joined.occurrence_id))
    residuals_tuple = tuple(
        sorted(residuals, key=lambda residual: (residual.reason.value, residual.unit_ref))
    )

    occurrence_terminal_root = _rooted_rows(
        _OCCURRENCE_TERMINAL_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_occurrence_terminals.v1",
        [_occurrence_terminal_projection(row) for row in terminal_rows_tuple],
    )
    event_terminal_root = _rooted_rows(
        _EVENT_TERMINAL_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_event_terminals.v1",
        [_event_terminal_projection(row) for row in event_rows_tuple],
    )
    input_crosswalk_root = _rooted_rows(
        _INPUT_CROSSWALK_DOMAIN,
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
        _MEMBERSHIP_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_membership.v1",
            "occurrence_members": [_member_projection(member) for member in members],
            "standalone_event_members": [
                {
                    "event_ref": member.event_ref,
                    "event_id": member.event_id,
                    "effective_instant": member.effective_instant,
                }
                for member in event_members_tuple
            ],
        },
    )
    dependency_root = _rooted_rows(
        _DEPENDENCY_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_dependencies.v1",
        [_dependency_projection(dependency) for dependency in dependencies],
    )
    conflict_root = _rooted_rows(
        _CONFLICT_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_conflicts.v1",
        [_conflict_projection(conflict) for conflict in conflicts],
    )
    wave_root = _rooted_rows(
        _WAVE_DOMAIN,
        "lawvm.fi.actual_enacted_fixed_date_waves.v1",
        [_wave_projection(wave) for wave in waves],
    )
    linearization_root = leaf_hash(
        _LINEARIZATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_linearization.v1",
            "occurrence_member_refs": list(linearization.occurrence_member_refs),
            "event_refs": list(linearization.event_refs),
        },
    )

    has_contradiction = any(residual.contradicted for residual in residuals_tuple) or any(
        type(row.terminal) in (Contradicted, ContradictedStandaloneEvent)
        for row in (*terminal_rows_tuple, *event_rows_tuple)
    )
    has_unavailable = any(not residual.contradicted for residual in residuals_tuple) or any(
        type(row.terminal)
        in (Invalid, Unavailable, InvalidStandaloneEvent, UnavailableStandaloneEvent)
        for row in (*terminal_rows_tuple, *event_rows_tuple)
    )
    has_withholding = bool(conflicts) or any(
        type(row.terminal) in (WithheldLocal, WithheldTransitive, Conflicting)
        for row in terminal_rows_tuple
    )
    produced = not has_contradiction and not has_unavailable and not has_withholding
    plan_value_root = (
        leaf_hash(
            _PLAN_VALUE_DOMAIN,
            {
                "schema": "lawvm.fi.actual_enacted_fixed_date_plan_value.v1",
                "profile_id": input_carrier.profile.profile_id,
                "policy_root": _policy_root(input_carrier.policy),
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
    coverage = FinlandActualEnactedFixedDatePlanCoverage(
        w2a_member_inputs=len(account.member_terminals),
        w2a_residual_inputs=len(account.upstream_residuals),
        crosswalk_rows=len(crosswalk),
        positive_occurrences=len(positives),
        occurrence_terminals=len(terminal_rows_tuple),
        standalone_event_inputs=len(input_carrier.standalone_events.events),
        standalone_event_terminals=len(event_rows_tuple),
        executable_occurrences=len(members),
        executable_events=len(event_members_tuple),
    )
    account_root = leaf_hash(
        _PLAN_ACCOUNT_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_plan_account.v2",
            "producer_id": _PLAN_PRODUCER_ID,
            "input_subject_root": input_subject_root,
            "input_carrier_root": input_carrier.carrier_root,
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
            "residuals": [_residual_projection(residual) for residual in residuals_tuple],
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
                "date_facts": input_carrier.date_facts.recompute_population_root(),
                "standalone_events": (
                    input_carrier.standalone_events.recompute_population_root()
                ),
                "migrations": input_carrier.migrations.recompute_population_root(),
                "committed_contributions": (
                    input_carrier.committed_contributions.recompute_population_root()
                ),
            },
            "whole_work_programme": FinlandPlanComputationStatus.NOT_COMPUTED.value,
            "base_origin": FinlandPlanComputationStatus.NOT_COMPUTED.value,
        },
    )
    plan_account = FinlandActualEnactedFixedDatePlanAccount(
        producer_id=_PLAN_PRODUCER_ID,
        input_subject_root=input_subject_root,
        input_carrier=input_carrier,
        joins=joins_tuple,
        occurrence_terminals=terminal_rows_tuple,
        event_terminals=event_rows_tuple,
        input_crosswalk=crosswalk,
        members=members,
        standalone_event_members=event_members_tuple,
        dependencies=dependencies,
        conflicts=conflicts,
        waves=waves,
        linearization=linearization,
        residuals=residuals_tuple,
        coverage=coverage,
        occurrence_terminal_root=occurrence_terminal_root,
        event_terminal_root=event_terminal_root,
        input_crosswalk_root=input_crosswalk_root,
        membership_root=membership_root,
        dependency_root=dependency_root,
        conflict_root=conflict_root,
        wave_root=wave_root,
        linearization_root=linearization_root,
        plan_value_root=plan_value_root,
        whole_work_programme=FinlandPlanComputationStatus.NOT_COMPUTED,
        base_origin=FinlandPlanComputationStatus.NOT_COMPUTED,
        account_root=account_root,
    )
    if has_contradiction:
        return PlanContradicted(account=plan_account)
    if has_unavailable:
        return PlanUnavailable(account=plan_account)
    if has_withholding:
        return Withheld(account=plan_account)
    if plan_value_root is None:
        raise AssertionError("produced outcome must carry a plan value root")
    plan = FinlandActualEnactedFixedDatePlan(
        members=members,
        standalone_event_members=event_members_tuple,
        dependencies=dependencies,
        conflicts=conflicts,
        waves=waves,
        linearization=linearization,
        membership_root=membership_root,
        dependency_root=dependency_root,
        conflict_root=conflict_root,
        wave_root=wave_root,
        linearization_root=linearization_root,
        plan_value_root=plan_value_root,
    )
    return Produced(plan=plan, account=plan_account)
