"""Finite Finland actual-enacted fixed-date occurrence closure and planner.

The closure is the only boundary that reads the checked W2A handoff and rich
source/date facts. It projects them once into a deeply owned nominal population
with one of six terminals per positive. The planner accepts only that closed
population. Neither stage authorizes mutation, replay, history, or serving.

This first single-handoff profile has exact-empty event, migration, and
committed-contribution populations. Included whole-section members are
serialized by source-member order and occurrence ID, not legal precedence.
"""

import datetime as dt
from dataclasses import dataclass, field
from enum import Enum
from typing import final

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
from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberDisposition
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    ConservedUpstreamResidual,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledExactSectionReplaceConstruction,
    FinlandCompiledExactSectionReplaceOccurrence,
    FinlandCompiledMemberSourceRelation,
    NonPositiveMember,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
)
from lawvm.finland.effective_date_authority import (
    FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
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
)
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.source_revision_physical_occurrence import (
    FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY,
    FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE,
    FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR,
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


_PLAN_PROFILE_ID = "lawvm.fi.actual_enacted_fixed_date_plan.v1"
_CLOSURE_PRODUCER_ID = "lawvm.finland.actual_enacted_fixed_date_closure.v2"
_PLAN_PRODUCER_ID = "lawvm.finland.actual_enacted_fixed_date_plan_producer.v2"
_FACT_POPULATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.boundary_facts.v2"
_FACT_COMMITMENT_DOMAIN = "fi.actual_enacted_fixed_date_plan.boundary_fact.v1"
_FIXED_DATE_RELATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.fixed_date_relation.v1"
_RELATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.occurrence_relation.v3"
_CLOSED_INPUT_DOMAIN = "fi.actual_enacted_fixed_date_plan.closed_input.v2"
_INPUT_CROSSWALK_DOMAIN = "fi.actual_enacted_fixed_date_plan.input_crosswalk.v2"
_OCCURRENCE_TERMINAL_DOMAIN = "fi.actual_enacted_fixed_date_plan.occurrence_terminal.v2"
_MEMBER_REF_DOMAIN = "fi.actual_enacted_fixed_date_plan.member_ref.v3"
_MEMBERSHIP_DOMAIN = "fi.actual_enacted_fixed_date_plan.membership.v2"
_SERIALIZATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.serialization.v1"
_WAVE_DOMAIN = "fi.actual_enacted_fixed_date_plan.waves.v2"
_PLAN_VALUE_DOMAIN = "fi.actual_enacted_fixed_date_plan.value.v2"
_PLAN_ACCOUNT_DOMAIN = "fi.actual_enacted_fixed_date_plan.account.v3"
_POLICY_DOMAIN = "fi.actual_enacted_fixed_date_plan.policy.v1"
_PROFILE_DOMAIN = "fi.actual_enacted_fixed_date_plan.profile.v1"
_EMPTY_EVENT_DOMAIN = "fi.actual_enacted_fixed_date_plan.events.v2"
_EMPTY_MIGRATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.migrations.v2"
_EMPTY_CONTRIBUTION_DOMAIN = "fi.actual_enacted_fixed_date_plan.contributions.v2"
_FI_SOURCE_LANE = "finlex_farchive_cache"
_MAX_PLAN_UNITS = 128


def _copy_exact_scalar[T](value: object, exact_type: type[T], field_name: str) -> T:
    """Copy one closure scalar only when its runtime species is exact."""
    if type(value) is not exact_type:
        raise TypeError(f"{field_name} must be exactly {exact_type.__name__}")
    if not isinstance(value, exact_type):
        raise TypeError(f"{field_name} exact scalar check was inconsistent")
    return value


def _require_text(value: str, field_name: str, maximum: int = 400) -> str:
    if type(value) is not str or not value or value != value.strip() or len(value) > maximum:
        raise ValueError(f"{field_name} must be bounded exact non-blank text")
    return value


def _is_root(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 71
        and value.startswith("sha256:")
        and all(character in "0123456789abcdef" for character in value[7:])
    )


def _require_root(value: str, field_name: str) -> str:
    if not _is_root(value):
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


def _copy_address(address: LegalAddress) -> LegalAddress:
    if type(address) is not LegalAddress:
        raise TypeError("closure write region must be exactly LegalAddress")
    return LegalAddress(
        path=tuple((_copy_exact_scalar(kind, str, "write-region kind"), _copy_exact_scalar(label, str, "write-region label")) for kind, label in address.path),
        special=(_copy_exact_scalar(address.special, FacetKind, "write-region facet") if address.special is not None else None),
        ordinals=tuple((_copy_exact_scalar(index, int, "write-region ordinal index"), _copy_exact_scalar(ordinal, int, "write-region ordinal")) for index, ordinal in address.ordinals),
        root=(_copy_exact_scalar(address.root, str, "write-region root") if address.root is not None else None),
    )


def _source_anchor_projection(anchor: SourceAnchor) -> dict[str, JsonValue]:
    if type(anchor) is not SourceAnchor:
        raise TypeError("date evidence anchor must be exactly SourceAnchor")
    return {
        "source_artifact_id": _copy_exact_scalar(anchor.source_artifact_id, str, "anchor source artifact"),
        "byte_offset": _copy_exact_scalar(anchor.byte_offset, int, "anchor byte offset"),
        "byte_len": _copy_exact_scalar(anchor.byte_len, int, "anchor byte length"),
        "quote_hash": _copy_exact_scalar(anchor.quote_hash, str, "anchor quote hash"),
    }


def _activation_projection(rule: ActivationRule) -> dict[str, JsonValue]:
    if type(rule) is not ActivationRule:
        raise TypeError("date evidence activation must be exactly ActivationRule")
    return {
        "kind": _copy_exact_scalar(rule.kind, str, "activation kind"),
        "effective_date": _copy_exact_scalar(rule.effective_date, str, "activation effective date"),
        "condition_ref": _copy_exact_scalar(rule.condition_ref, str, "activation condition"),
        "raw_text": _copy_exact_scalar(rule.raw_text, str, "activation source text"),
    }


def _policy_projection(policy: BranchContext) -> dict[str, JsonValue]:
    if type(policy) is not BranchContext:
        raise TypeError("plan policy must be exactly BranchContext")
    return {
        "authority_layer": _copy_exact_scalar(policy.authority_layer, str, "policy authority layer"),
        "legal_status": _copy_exact_scalar(policy.legal_status, str, "policy legal status"),
        "branch_id": _copy_exact_scalar(policy.branch_id, str, "policy branch"),
        "scenario_id": _copy_exact_scalar(policy.scenario_id, str, "policy scenario"),
    }


def _policy_root(policy: BranchContext) -> str:
    return leaf_hash(_POLICY_DOMAIN, _policy_projection(policy))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanProfile:
    """Closed profile; coherent changed values denote another domain."""

    profile_id: str = _PLAN_PROFILE_ID
    jurisdiction: str = "FI"
    source_lane: str = _FI_SOURCE_LANE
    logical_kind: str = LogicalKind.ACT_XML.value
    source_role: str = SourceRole.AMENDMENT.value
    artifact_kind: str = "amendment_xml"
    media_type: str = "application/xml"
    source_extraction_profile_id: str = FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE
    source_construction_family: str = FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY
    source_occurrence_discriminator: str = FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR
    source_selection_rule_id: str = FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID
    source_witness_extraction_profile: str = FI_SOURCE_WITNESS_PROJECTION_RULE_ID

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
            if type(value) is not str:
                raise TypeError(f"plan profile {field_name} must be exactly str")
            _require_text(value, f"plan profile {field_name}")


FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE = FinlandActualEnactedFixedDatePlanProfile()


def _profile_projection(
    profile: FinlandActualEnactedFixedDatePlanProfile,
) -> dict[str, JsonValue]:
    if type(profile) is not FinlandActualEnactedFixedDatePlanProfile:
        raise TypeError("plan profile must be exactly typed")
    return {
        "profile_id": _copy_exact_scalar(profile.profile_id, str, "profile id"),
        "jurisdiction": _copy_exact_scalar(profile.jurisdiction, str, "profile jurisdiction"),
        "source_lane": _copy_exact_scalar(profile.source_lane, str, "profile source lane"),
        "logical_kind": _copy_exact_scalar(profile.logical_kind, str, "profile logical kind"),
        "source_role": _copy_exact_scalar(profile.source_role, str, "profile source role"),
        "artifact_kind": _copy_exact_scalar(profile.artifact_kind, str, "profile artifact kind"),
        "media_type": _copy_exact_scalar(profile.media_type, str, "profile media type"),
        "source_extraction_profile_id": _copy_exact_scalar(profile.source_extraction_profile_id, str, "profile extraction id"),
        "source_construction_family": _copy_exact_scalar(profile.source_construction_family, str, "profile construction family"),
        "source_occurrence_discriminator": _copy_exact_scalar(profile.source_occurrence_discriminator, str, "profile occurrence discriminator"),
        "source_selection_rule_id": _copy_exact_scalar(profile.source_selection_rule_id, str, "profile selection rule"),
        "source_witness_extraction_profile": _copy_exact_scalar(profile.source_witness_extraction_profile, str, "profile witness extraction"),
    }


def _profile_root(profile: FinlandActualEnactedFixedDatePlanProfile) -> str:
    return leaf_hash(_PROFILE_DOMAIN, _profile_projection(profile))


def _residual_projection(residual: PromotionResidual) -> dict[str, JsonValue]:
    if type(residual) is not PromotionResidual:
        raise TypeError("source residual must be exactly PromotionResidual")
    return {
        "residual_id": _copy_exact_scalar(residual.residual_id, str, "source residual id"),
        "code": _copy_exact_scalar(residual.code, str, "source residual code"),
        "blocking": _copy_exact_scalar(residual.blocking, bool, "source residual blocking"),
        "open": _copy_exact_scalar(residual.open, bool, "source residual open"),
        "subject_id": _copy_exact_scalar(residual.subject_id, str, "source residual subject"),
        "detail_hash": _copy_exact_scalar(residual.detail_hash, str, "source residual detail hash"),
    }


def _source_projection(
    projection: FiSourceWitnessProjection | None,
) -> dict[str, JsonValue] | None:
    if projection is None:
        return None
    if type(projection) is not FiSourceWitnessProjection:
        raise TypeError("source fact must be exactly FiSourceWitnessProjection")
    if type(projection.residuals) is not tuple:
        raise TypeError("source fact residuals must be a tuple")
    residuals = [_residual_projection(residual) for residual in projection.residuals]
    record = projection.record
    if record is None:
        return {
            "source_statute": _copy_exact_scalar(projection.source_statute, str, "source witness statute"),
            "record": None,
            "residuals": residuals,
        }
    if (
        type(record) is not SourceWitnessRecord
        or type(record.source_record) is not SourceRecord
        or type(record.source_unit) is not SourceUnit
        or type(record.manifestation) is not SourceManifestation
        or type(record.lane_selection) is not SourceLaneSelectionEvidence
        or type(record.source_unit.source_locator) is not SourceLocatorRef
        or type(record.manifestation.locator) is not Locator
        or type(record.residuals) is not tuple
    ):
        raise TypeError("source fact graph has a wrong boundary species")
    source_record = record.source_record
    unit = record.source_unit
    manifestation = record.manifestation
    lane = record.lane_selection
    source_statute = _copy_exact_scalar(projection.source_statute, str, "source witness statute")
    record_leaf_hash = _copy_exact_scalar(record.record_leaf_hash, str, "source witness record root")
    jurisdiction = _copy_exact_scalar(source_record.jurisdiction, str, "source record jurisdiction")
    keeper = _copy_exact_scalar(source_record.keeper, str, "source record keeper")
    logical_kind = _copy_exact_scalar(source_record.logical_kind, LogicalKind, "source record logical kind")
    logical_key = _copy_exact_scalar(source_record.logical_key, str, "source record logical key")
    work_id = _copy_exact_scalar(unit.work_id, str, "source unit work id")
    source_role = _copy_exact_scalar(unit.source_role, SourceRole, "source unit role")
    extraction_profile = _copy_exact_scalar(unit.extraction_profile, str, "source unit extraction profile")
    locator_jurisdiction = _copy_exact_scalar(unit.source_locator.jurisdiction, str, "source locator jurisdiction")
    artifact_kind = _copy_exact_scalar(unit.source_locator.artifact_kind, str, "source locator artifact kind")
    source_id = _copy_exact_scalar(unit.source_locator.source_id, str, "source locator source id")
    quote_hash = _copy_exact_scalar(unit.source_locator.quote_hash, str, "source locator quote hash")
    media_type = _copy_exact_scalar(manifestation.media_type, str, "source manifestation media type")
    availability = _copy_exact_scalar(manifestation.availability, Availability, "source manifestation availability")
    locator_scheme = _copy_exact_scalar(manifestation.locator.scheme, str, "source manifestation locator scheme")
    locator_value = _copy_exact_scalar(manifestation.locator.value, str, "source manifestation locator value")
    selected_lane = _copy_exact_scalar(lane.selected_lane, str, "source selected lane")
    selected_locator = _copy_exact_scalar(lane.selected_locator, str, "source selected locator")
    return {
        "source_statute": source_statute,
        "record": {
            "record_leaf_hash": record_leaf_hash,
            "source_record": {
                "jurisdiction": jurisdiction,
                "keeper": keeper,
                "logical_kind": logical_kind.value,
                "logical_key": logical_key,
            },
            "source_unit": {
                "work_id": work_id,
                "source_role": source_role.value,
                "extraction_profile": extraction_profile,
                "source_locator": {
                    "jurisdiction": locator_jurisdiction,
                    "artifact_kind": artifact_kind,
                    "source_id": source_id,
                    "quote_hash": quote_hash,
                },
            },
            "manifestation": {
                "media_type": media_type,
                "availability": availability.value,
                "locator": {
                    "scheme": locator_scheme,
                    "value": locator_value,
                },
            },
            "lane": {
                "selected_lane": selected_lane,
                "selected_locator": selected_locator,
            },
            "residuals": [_residual_projection(residual) for residual in record.residuals],
        },
        "residuals": residuals,
    }


def _excluded_projection(
    exclusion: ExcludedTargetStateCommencement,
) -> dict[str, JsonValue]:
    if type(exclusion) is not ExcludedTargetStateCommencement:
        raise TypeError("target-state exclusion must be exactly typed")
    if type(exclusion.scope) is not MetaClauseScope:
        raise TypeError("target-state exclusion scope must be exactly typed")
    return {
        "source_locator": _copy_exact_scalar(exclusion.source_locator, str, "target exclusion locator"),
        "clause_text": _copy_exact_scalar(exclusion.clause_text, str, "target exclusion clause"),
        "surface_rule_id": _copy_exact_scalar(exclusion.surface_rule_id, str, "target exclusion surface rule"),
        "scope": _copy_exact_scalar(exclusion.scope, MetaClauseScope, "target exclusion scope").value,
        "source_anchor": _source_anchor_projection(exclusion.source_anchor),
        "rule_id": _copy_exact_scalar(exclusion.rule_id, str, "target exclusion rule"),
    }


def _authority_projection(
    authority: FixedEntryIntoForceAuthority,
) -> dict[str, JsonValue]:
    if type(authority) is not FixedEntryIntoForceAuthority:
        raise TypeError("fixed-date authority must be exactly typed")
    if (
        type(authority.scope) is not MetaClauseScope
        or type(authority.temporal_shape) is not MetaClauseTemporalShape
        or type(authority.effective_date) is not dt.date
        or type(authority.excluded_target_state_commencements) is not tuple
    ):
        raise TypeError("fixed-date authority has a wrong boundary species")
    return {
        "source_ref": _copy_exact_scalar(authority.source_ref, str, "fixed-date authority source"),
        "source_locator": _copy_exact_scalar(authority.source_locator, str, "fixed-date authority locator"),
        "clause_text": _copy_exact_scalar(authority.clause_text, str, "fixed-date authority clause"),
        "surface_rule_id": _copy_exact_scalar(authority.surface_rule_id, str, "fixed-date authority surface rule"),
        "scope": _copy_exact_scalar(authority.scope, MetaClauseScope, "fixed-date authority scope").value,
        "temporal_shape": _copy_exact_scalar(authority.temporal_shape, MetaClauseTemporalShape, "fixed-date authority shape").value,
        "effective_date": _copy_exact_scalar(authority.effective_date, dt.date, "fixed-date authority date").isoformat(),
        "activation_rule": _activation_projection(authority.activation_rule),
        "source_anchor": _source_anchor_projection(authority.source_anchor),
        "excluded_target_state_commencements": [
            _excluded_projection(exclusion) for exclusion in authority.excluded_target_state_commencements
        ],
        "rule_id": _copy_exact_scalar(authority.rule_id, str, "fixed-date authority rule"),
    }


def _trigger_projection(
    trigger: CrossSourceCommencementTrigger,
) -> dict[str, JsonValue]:
    if type(trigger) is not CrossSourceCommencementTrigger:
        raise TypeError("cross-source trigger must be exactly typed")
    if type(trigger.effective_date) is not dt.date:
        raise TypeError("cross-source trigger date must be exactly date")
    return {
        "target_statute_id": _copy_exact_scalar(trigger.target_statute_id, str, "trigger target statute"),
        "target_instrument_id": _copy_exact_scalar(trigger.target_instrument_id, str, "trigger target instrument"),
        "trigger_source_ref": _copy_exact_scalar(trigger.trigger_source_ref, str, "trigger source"),
        "trigger_source_provision_ref": _copy_exact_scalar(trigger.trigger_source_provision_ref, str, "trigger source provision"),
        "clause_text": _copy_exact_scalar(trigger.clause_text, str, "trigger clause"),
        "effective_date": _copy_exact_scalar(trigger.effective_date, dt.date, "trigger date").isoformat(),
        "source_anchor": _source_anchor_projection(trigger.source_anchor),
        "activation_rule": _activation_projection(trigger.activation_rule),
        "rule_id": _copy_exact_scalar(trigger.rule_id, str, "trigger rule"),
    }


def _qualification_projection(
    qualification: FixedEntryIntoForceQualification | None,
) -> dict[str, JsonValue] | None:
    if qualification is None:
        return None
    if (
        type(qualification) is not FixedEntryIntoForceQualification
        or type(qualification.qualification_status) is not FixedEntryIntoForceQualificationStatus
    ):
        raise TypeError("qualification has a wrong boundary species")
    return {
        "qualification_status": _copy_exact_scalar(qualification.qualification_status, FixedEntryIntoForceQualificationStatus, "qualification status").value,
        "reason_code": _copy_exact_scalar(qualification.reason_code, str, "qualification reason"),
        "authority": (_authority_projection(qualification.authority) if qualification.authority is not None else None),
        "cross_source_trigger": (
            _trigger_projection(qualification.cross_source_commencement_trigger)
            if qualification.cross_source_commencement_trigger is not None
            else None
        ),
        "cross_act_change_present": qualification.cross_act_commencement_change is not None,
        "cross_act_residual": (
            {
                "source_ref": _copy_exact_scalar(qualification.cross_act_commencement_residual.source_ref, str, "cross-act residual source"),
                "reason_code": _copy_exact_scalar(qualification.cross_act_commencement_residual.reason_code, str, "cross-act residual reason"),
                "source_locator": _copy_exact_scalar(qualification.cross_act_commencement_residual.source_locator, str, "cross-act residual locator"),
            }
            if qualification.cross_act_commencement_residual is not None
            else None
        ),
    }


def _temporal_projection(
    temporal: AmendmentTemporalAuthority | None,
) -> dict[str, JsonValue] | None:
    if temporal is None:
        return None
    if type(temporal) is not AmendmentTemporalAuthority:
        raise TypeError("temporal authority must be exactly typed")
    for value in (temporal.effective_date, temporal.expiry_date, temporal.issue_date):
        if value is not None and type(value) is not dt.date:
            raise TypeError("temporal authority dates must be exactly date")
    if type(temporal.typed_contingent) is not bool:
        raise TypeError("temporal contingent marker must be exactly bool")
    return {
        "effective_date": (_copy_exact_scalar(temporal.effective_date, dt.date, "temporal effective date").isoformat() if temporal.effective_date is not None else None),
        "expiry_date": (_copy_exact_scalar(temporal.expiry_date, dt.date, "temporal expiry date").isoformat() if temporal.expiry_date is not None else None),
        "issue_date": (_copy_exact_scalar(temporal.issue_date, dt.date, "temporal issue date").isoformat() if temporal.issue_date is not None else None),
        "effective_step": _copy_exact_scalar(temporal.effective_step, str, "temporal effective step"),
        "primary_activation_rule": _activation_projection(temporal.primary_activation_rule),
        "typed_contingent": _copy_exact_scalar(temporal.typed_contingent, bool, "temporal contingent marker"),
        "fixed_authority": (
            _authority_projection(temporal.fixed_entry_into_force_authority)
            if temporal.fixed_entry_into_force_authority is not None
            else None
        ),
        "cross_source_trigger": (
            _trigger_projection(temporal.cross_source_commencement_trigger)
            if temporal.cross_source_commencement_trigger is not None
            else None
        ),
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateFactInput:
    """One external source/date fact keyed to a checked W2A occurrence."""

    occurrence_id: str
    replace_action_root: str
    source_witness: FiSourceWitnessProjection | None
    qualification: FixedEntryIntoForceQualification | None
    temporal_authority: AmendmentTemporalAuthority | None

    def __post_init__(self) -> None:
        _require_root(self.occurrence_id, "fact occurrence id")
        _require_root(self.replace_action_root, "fact action root")

    @classmethod
    def from_occurrence(
        cls,
        *,
        occurrence: CompiledExactSectionReplace,
        source_witness: FiSourceWitnessProjection | None,
        qualification: FixedEntryIntoForceQualification | None,
        temporal_authority: AmendmentTemporalAuthority | None,
    ) -> "FinlandActualEnactedFixedDateFactInput":
        if type(occurrence) is not CompiledExactSectionReplace:
            raise TypeError("date fact occurrence must be exactly typed")
        return cls(
            occurrence_id=occurrence.occurrence.occurrence_id,
            replace_action_root=occurrence.occurrence.construction.replace_action_root,
            source_witness=source_witness,
            qualification=qualification,
            temporal_authority=temporal_authority,
        )


def _fact_projection(
    fact: FinlandActualEnactedFixedDateFactInput,
) -> dict[str, JsonValue]:
    if type(fact) is not FinlandActualEnactedFixedDateFactInput:
        raise TypeError("date fact must be exactly typed")
    _require_root(fact.occurrence_id, "fact occurrence id")
    _require_root(fact.replace_action_root, "fact action root")
    return {
        "occurrence_id": _copy_exact_scalar(fact.occurrence_id, str, "fact occurrence id"),
        "replace_action_root": _copy_exact_scalar(fact.replace_action_root, str, "fact action root"),
        "source_witness": _source_projection(fact.source_witness),
        "qualification": _qualification_projection(fact.qualification),
        "temporal_authority": _temporal_projection(fact.temporal_authority),
}


def _invalid_fact_projection(
    fact: FinlandActualEnactedFixedDateFactInput,
    error: TypeError | ValueError,
) -> dict[str, JsonValue]:
    return {
        "projection_status": "invalid_boundary_fact",
        "occurrence_id": _copy_exact_scalar(fact.occurrence_id, str, "invalid fact occurrence id"),
        "replace_action_root": _copy_exact_scalar(fact.replace_action_root, str, "invalid fact action root"),
        "diagnostic_type": type(error).__name__,
        "diagnostic": str(error),
    }


def _fact_population_projection(fact: FinlandActualEnactedFixedDateFactInput) -> dict[str, JsonValue]:
    try:
        return _fact_projection(fact)
    except (TypeError, ValueError) as error:
        return _invalid_fact_projection(fact, error)


def _fact_population_root(
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...],
) -> str:
    return leaf_hash(
        _FACT_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_boundary_facts.v2",
            "facts": sorted(
                (_fact_population_projection(fact) for fact in facts),
                key=canonical_json_bytes,
            ),
        },
    )


def _fact_commitment_root(fact: FinlandActualEnactedFixedDateFactInput) -> str:
    try:
        fact_projection: dict[str, JsonValue] = {
            "projection_status": "projected",
            "fact": _fact_projection(fact),
        }
    except (TypeError, ValueError) as error:
        fact_projection = _invalid_fact_projection(fact, error)
    return leaf_hash(
        _FACT_COMMITMENT_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_boundary_fact.v1",
            "fact_commitment": fact_projection,
        },
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateFactPopulation:
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...]
    claimed_population_root: str

    def __post_init__(self) -> None:
        if type(self.facts) is not tuple:
            raise TypeError("date fact population must be a tuple")
        if len(self.facts) > _MAX_PLAN_UNITS:
            raise ValueError("date fact population exceeds its declared bound")
        _require_root(self.claimed_population_root, "date fact population root")

    @classmethod
    def from_facts(
        cls,
        facts: tuple[FinlandActualEnactedFixedDateFactInput, ...],
    ) -> "FinlandActualEnactedFixedDateFactPopulation":
        if type(facts) is not tuple or any(type(fact) is not FinlandActualEnactedFixedDateFactInput for fact in facts):
            raise TypeError("date fact population requires exact fact inputs")
        return cls(facts=facts, claimed_population_root=_fact_population_root(facts))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanInput:
    """Rich boundary input consumed only by the closure function."""

    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    date_facts: FinlandActualEnactedFixedDateFactPopulation
    law_wide_effective_date: dt.date | None = None
    profile: FinlandActualEnactedFixedDatePlanProfile = FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
    policy: BranchContext = DEFAULT_ENACTED_CONTEXT

    def __post_init__(self) -> None:
        if type(self.date_facts) is not FinlandActualEnactedFixedDateFactPopulation:
            raise TypeError("closure input requires the exact date fact population")
        if self.law_wide_effective_date is not None and type(self.law_wide_effective_date) is not dt.date:
            raise TypeError("closure input law-wide effective date must be an exact date or absent")
        if type(self.profile) is not FinlandActualEnactedFixedDatePlanProfile:
            raise TypeError("closure input requires the exact plan profile")
        if type(self.policy) is not BranchContext:
            raise TypeError("closure input requires the exact plan policy")


class FinlandActualEnactedFixedDateClosureReason(Enum):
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
    TEMPORAL_AUTHORITY_ABSENT = "temporal_authority_absent"
    POLICY_UNAVAILABLE = "policy_unavailable"
    SOURCE_EVIDENCE_DISAGREEMENT = "source_evidence_disagreement"
    SOURCE_SUBJECT_DISAGREEMENT = "source_subject_disagreement"
    QUALIFICATION_UNRESOLVED = "qualification_unresolved"
    TEMPORAL_AUTHORITY_DISAGREEMENT = "temporal_authority_disagreement"
    LAW_WIDE_FIXED_DATE_DISAGREEMENT = "law_wide_fixed_date_disagreement"
    SOURCE_DOMAIN_EXCLUDED = "source_domain_excluded"
    OCCURRENCE_PROFILE_EXCLUDED = "occurrence_profile_excluded"
    TEMPORAL_FAMILY_EXCLUDED = "temporal_family_excluded"
    POLICY_EXCLUDED = "policy_excluded"
    EXACT_MEMBER = "exact_member"


class FinlandActualEnactedFixedDatePlanInvariantError(RuntimeError):
    """A nominal closed-plan carrier violates its constructor-owned algebra."""


class FinlandPlanInputOwnerKind(Enum):
    POSITIVE_OCCURRENCE = "positive_occurrence"
    NON_POSITIVE_MEMBER = "non_positive_member"
    UPSTREAM_RESIDUAL = "upstream_residual"


class FinlandPlanComputationStatus(Enum):
    NOT_COMPUTED = "not_computed"


@final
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
        for field_name, value in (
            ("checked population root", self.checked_population_root),
            ("successful population root", self.successful_population_root),
            ("account root", self.account_root),
        ):
            _require_root(value, field_name)
        counts = (
            self.input_member_total,
            self.positive_terminal_total,
            self.non_positive_terminal_total,
            self.upstream_residual_terminal_total,
        )
        if any(type(count) is not int or count < 0 for count in counts):
            raise ValueError("W2A binding counts must be non-negative exact ints")
        if self.input_member_total != (self.positive_terminal_total + self.non_positive_terminal_total):
            raise ValueError("W2A binding member cardinalities do not conserve")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateOccurrenceSubject:
    occurrence_id: str
    replace_action_root: str
    affecting_work_id: str
    affected_work_id: str
    write_region: LegalAddress
    source_member_order: int
    w2a_source_evidence_root: str

    def __post_init__(self) -> None:
        _require_root(self.occurrence_id, "closed occurrence id")
        _require_root(self.replace_action_root, "closed action root")
        _require_text(self.affecting_work_id, "closed affecting work", 80)
        _require_text(self.affected_work_id, "closed affected work", 80)
        if type(self.write_region) is not LegalAddress:
            raise TypeError("closed write region must be exactly LegalAddress")
        if type(self.source_member_order) is not int or self.source_member_order < 0:
            raise ValueError("closed source-member order must be non-negative")
        _require_root(self.w2a_source_evidence_root, "closed source evidence root")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateRelationObservation:
    reason_code: FinlandActualEnactedFixedDateClosureReason
    witness_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.reason_code) is not FinlandActualEnactedFixedDateClosureReason:
            raise TypeError("closure observation reason must be exactly typed")
        if type(self.witness_refs) is not tuple or any(type(ref) is not str or not ref for ref in self.witness_refs):
            raise TypeError("closure observation witnesses must be exact text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncludedFixedDateOccurrence:
    subject: FinlandActualEnactedFixedDateOccurrenceSubject
    effective_date: str
    profile_id: str
    profile_root: str
    policy_root: str
    source_use_evidence_root: str
    fixed_date_relation_root: str

    def __post_init__(self) -> None:
        if type(self.subject) is not FinlandActualEnactedFixedDateOccurrenceSubject:
            raise TypeError("included occurrence requires an exact nominal subject")
        _require_date(self.effective_date, "included effective date")
        _require_text(self.profile_id, "included profile id")
        _require_root(self.profile_root, "included profile root")
        _require_root(self.policy_root, "included policy root")
        _require_root(self.source_use_evidence_root, "included source evidence root")
        _require_root(self.fixed_date_relation_root, "included date relation root")


def _validate_nonmember_terminal(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    reason_code: FinlandActualEnactedFixedDateClosureReason,
    witness_refs: tuple[str, ...],
    allowed_reasons: frozenset[FinlandActualEnactedFixedDateClosureReason],
) -> None:
    if type(subject) is not FinlandActualEnactedFixedDateOccurrenceSubject:
        raise TypeError("nonmember terminal requires an exact nominal subject")
    if type(reason_code) is not FinlandActualEnactedFixedDateClosureReason:
        raise TypeError("nonmember terminal reason must be exactly typed")
    if reason_code not in allowed_reasons:
        raise FinlandActualEnactedFixedDatePlanInvariantError("nonmember terminal reason is outside its closed subset")
    if type(witness_refs) is not tuple or any(type(ref) is not str or not ref for ref in witness_refs):
        raise TypeError("nonmember terminal witnesses must be exact text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedHistoryDomain:
    subject: FinlandActualEnactedFixedDateOccurrenceSubject
    reason_code: FinlandActualEnactedFixedDateClosureReason
    witness_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _validate_nonmember_terminal(
            subject=self.subject,
            reason_code=self.reason_code,
            witness_refs=self.witness_refs,
            allowed_reasons=_HISTORY_EXCLUDED_REASONS,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExcludedApplicability:
    subject: FinlandActualEnactedFixedDateOccurrenceSubject
    reason_code: FinlandActualEnactedFixedDateClosureReason
    witness_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _validate_nonmember_terminal(
            subject=self.subject,
            reason_code=self.reason_code,
            witness_refs=self.witness_refs,
            allowed_reasons=_APPLICABILITY_EXCLUDED_REASONS,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnavailableFixedDateFact:
    subject: FinlandActualEnactedFixedDateOccurrenceSubject
    reason_code: FinlandActualEnactedFixedDateClosureReason
    witness_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _validate_nonmember_terminal(
            subject=self.subject,
            reason_code=self.reason_code,
            witness_refs=self.witness_refs,
            allowed_reasons=_UNAVAILABLE_REASONS,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ContradictedFixedDateFact:
    subject: FinlandActualEnactedFixedDateOccurrenceSubject
    reason_code: FinlandActualEnactedFixedDateClosureReason
    witness_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _validate_nonmember_terminal(
            subject=self.subject,
            reason_code=self.reason_code,
            witness_refs=self.witness_refs,
            allowed_reasons=_CONTRADICTED_REASONS,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class InvalidBoundaryInput:
    subject: FinlandActualEnactedFixedDateOccurrenceSubject
    reason_code: FinlandActualEnactedFixedDateClosureReason
    witness_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _validate_nonmember_terminal(
            subject=self.subject,
            reason_code=self.reason_code,
            witness_refs=self.witness_refs,
            allowed_reasons=_INVALID_REASONS,
        )


type FinlandActualEnactedFixedDateOccurrenceTerminal = (
    IncludedFixedDateOccurrence
    | ExcludedHistoryDomain
    | ExcludedApplicability
    | UnavailableFixedDateFact
    | ContradictedFixedDateFact
    | InvalidBoundaryInput
)


_TERMINAL_TYPES = (
    IncludedFixedDateOccurrence,
    ExcludedHistoryDomain,
    ExcludedApplicability,
    UnavailableFixedDateFact,
    ContradictedFixedDateFact,
    InvalidBoundaryInput,
)


def _terminal_subject(
    terminal: FinlandActualEnactedFixedDateOccurrenceTerminal,
) -> FinlandActualEnactedFixedDateOccurrenceSubject:
    if type(terminal) not in _TERMINAL_TYPES:
        raise TypeError("occurrence terminal is outside the six-terminal algebra")
    return terminal.subject


def _observation_projection(
    observation: FinlandActualEnactedFixedDateRelationObservation,
) -> dict[str, JsonValue]:
    if type(observation) is not FinlandActualEnactedFixedDateRelationObservation:
        raise TypeError("relation observation must be exactly typed")
    return {
        "reason_code": observation.reason_code.value,
        "witness_refs": list(observation.witness_refs),
    }


def _subject_projection(
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
) -> dict[str, JsonValue]:
    if type(subject) is not FinlandActualEnactedFixedDateOccurrenceSubject:
        raise TypeError("occurrence subject must be exactly typed")
    return {
        "occurrence_id": subject.occurrence_id,
        "replace_action_root": subject.replace_action_root,
        "affecting_work_id": subject.affecting_work_id,
        "affected_work_id": subject.affected_work_id,
        "write_region": _address_projection(subject.write_region),
        "source_member_order": subject.source_member_order,
        "w2a_source_evidence_root": subject.w2a_source_evidence_root,
    }


def _terminal_projection(
    terminal: FinlandActualEnactedFixedDateOccurrenceTerminal,
) -> dict[str, JsonValue]:
    common: dict[str, JsonValue] = {"subject": _subject_projection(_terminal_subject(terminal))}
    if type(terminal) is IncludedFixedDateOccurrence:
        common.update(
            {
                "terminal": "included_fixed_date_occurrence",
                "effective_date": terminal.effective_date,
                "profile_id": terminal.profile_id,
                "profile_root": terminal.profile_root,
                "policy_root": terminal.policy_root,
                "source_use_evidence_root": terminal.source_use_evidence_root,
                "fixed_date_relation_root": terminal.fixed_date_relation_root,
            }
        )
        return common
    labels = {
        ExcludedHistoryDomain: "excluded_history_domain",
        ExcludedApplicability: "excluded_applicability",
        UnavailableFixedDateFact: "unavailable_fixed_date_fact",
        ContradictedFixedDateFact: "contradicted_fixed_date_fact",
        InvalidBoundaryInput: "invalid_boundary_input",
    }
    common.update(
        {
            "terminal": labels[type(terminal)],
            "reason_code": terminal.reason_code.value,
            "witness_refs": list(terminal.witness_refs),
        }
    )
    return common


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateOccurrenceRelation:
    terminal: FinlandActualEnactedFixedDateOccurrenceTerminal
    observations: tuple[FinlandActualEnactedFixedDateRelationObservation, ...]
    relation_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.observations) is not tuple or not self.observations:
            raise ValueError("occurrence relation requires evaluated observations")
        if any(
            type(observation) is not FinlandActualEnactedFixedDateRelationObservation
            for observation in self.observations
        ):
            raise TypeError("occurrence relation observations must be exactly typed")
        keys = [(observation.reason_code.value, observation.witness_refs) for observation in self.observations]
        if keys != sorted(set(keys)):
            raise ValueError("occurrence relation observations must be canonical")
        _validate_relation_terminal(self.terminal, self.observations)
        object.__setattr__(
            self,
            "relation_root",
            leaf_hash(_RELATION_DOMAIN, _relation_projection(self)),
        )


def _relation_projection(
    relation: FinlandActualEnactedFixedDateOccurrenceRelation,
) -> dict[str, JsonValue]:
    if type(relation) is not FinlandActualEnactedFixedDateOccurrenceRelation:
        raise TypeError("occurrence relation must be exactly typed")
    return {
        "schema": "lawvm.fi.actual_enacted_fixed_date_occurrence_relation.v2",
        "terminal": _terminal_projection(relation.terminal),
        "observations": [_observation_projection(observation) for observation in relation.observations],
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateInputCrosswalkRow:
    input_ref: str
    owner_kind: FinlandPlanInputOwnerKind
    owner_ref: str
    source_member_order: int | None

    def __post_init__(self) -> None:
        _require_root(self.input_ref, "crosswalk input ref")
        if type(self.owner_kind) is not FinlandPlanInputOwnerKind:
            raise TypeError("crosswalk owner kind must be exactly typed")
        _require_root(self.owner_ref, "crosswalk owner ref")
        if self.source_member_order is not None and (
            type(self.source_member_order) is not int or self.source_member_order < 0
        ):
            raise ValueError("crosswalk source order must be non-negative or absent")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateClosureResidual:
    reason_code: FinlandActualEnactedFixedDateClosureReason
    fact_ref: str
    witness_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.reason_code not in {
            FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
            FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
            FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
            FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
        }:
            raise ValueError("closure residual has no population-level owner")
        _require_root(self.fact_ref, "closure residual fact ref")
        if type(self.witness_refs) is not tuple or any(type(ref) is not str or not ref for ref in self.witness_refs):
            raise TypeError("closure residual witnesses must be exact text")


def _empty_root(domain: str, schema: str) -> str:
    return leaf_hash(domain, {"schema": schema, "count": 0})


_EMPTY_EVENT_ROOT = _empty_root(_EMPTY_EVENT_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_events.v2")
_EMPTY_MIGRATION_ROOT = _empty_root(_EMPTY_MIGRATION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_migrations.v2")
_EMPTY_CONTRIBUTION_ROOT = _empty_root(
    _EMPTY_CONTRIBUTION_DOMAIN,
    "lawvm.fi.actual_enacted_fixed_date_contributions.v2",
)


def _crosswalk_projection(
    row: FinlandActualEnactedFixedDateInputCrosswalkRow,
) -> dict[str, JsonValue]:
    if type(row) is not FinlandActualEnactedFixedDateInputCrosswalkRow:
        raise TypeError("crosswalk row must be exactly typed")
    return {
        "input_ref": row.input_ref,
        "owner_kind": row.owner_kind.value,
        "owner_ref": row.owner_ref,
        "source_member_order": row.source_member_order,
    }


def _crosswalk_sort_key(
    row: FinlandActualEnactedFixedDateInputCrosswalkRow,
) -> tuple[int, int, str, str]:
    owner_rank = {
        FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE: 0,
        FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER: 1,
        FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL: 2,
    }[row.owner_kind]
    source_order = row.source_member_order if row.source_member_order is not None else 10**9
    return (owner_rank, source_order, row.input_ref, row.owner_ref)


def _binding_projection(
    binding: FinlandActualEnactedFixedDateW2ABinding,
) -> dict[str, JsonValue]:
    return {
        "checked_population_root": binding.checked_population_root,
        "successful_population_root": binding.successful_population_root,
        "account_root": binding.account_root,
        "input_member_total": binding.input_member_total,
        "positive_terminal_total": binding.positive_terminal_total,
        "non_positive_terminal_total": binding.non_positive_terminal_total,
        "upstream_residual_terminal_total": binding.upstream_residual_terminal_total,
    }


def _closure_residual_projection(
    residual: FinlandActualEnactedFixedDateClosureResidual,
) -> dict[str, JsonValue]:
    return {
        "reason_code": residual.reason_code.value,
        "fact_ref": residual.fact_ref,
        "witness_refs": list(residual.witness_refs),
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateClosedInput:
    """Nominal closure waist and the planner's complete input grammar."""

    closure_producer_id: str
    w2a_binding: FinlandActualEnactedFixedDateW2ABinding
    profile_id: str
    profile_root: str
    policy_root: str
    law_wide_effective_date: str | None
    relations: tuple[FinlandActualEnactedFixedDateOccurrenceRelation, ...]
    input_crosswalk: tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...]
    residuals: tuple[FinlandActualEnactedFixedDateClosureResidual, ...]
    event_population_root: str
    migration_population_root: str
    committed_contribution_population_root: str
    whole_work_programme: FinlandPlanComputationStatus
    base_origin: FinlandPlanComputationStatus
    closed_input_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_text(self.closure_producer_id, "closure producer id")
        if type(self.w2a_binding) is not FinlandActualEnactedFixedDateW2ABinding:
            raise TypeError("closed input requires an exact W2A binding")
        _require_text(self.profile_id, "closed profile id")
        _require_root(self.profile_root, "closed profile root")
        _require_root(self.policy_root, "closed policy root")
        if self.law_wide_effective_date is not None:
            _require_date(self.law_wide_effective_date, "closed law-wide effective date")
        if type(self.relations) is not tuple or any(
            type(relation) is not FinlandActualEnactedFixedDateOccurrenceRelation for relation in self.relations
        ):
            raise TypeError("closed input relations must be an exact tuple")
        if type(self.input_crosswalk) is not tuple or any(
            type(row) is not FinlandActualEnactedFixedDateInputCrosswalkRow for row in self.input_crosswalk
        ):
            raise TypeError("closed input crosswalk must be an exact tuple")
        if type(self.residuals) is not tuple or any(
            type(residual) is not FinlandActualEnactedFixedDateClosureResidual for residual in self.residuals
        ):
            raise TypeError("closed input residuals must be an exact tuple")
        for relation in self.relations:
            _validate_relation_terminal(relation.terminal, relation.observations)
            if relation.relation_root != leaf_hash(_RELATION_DOMAIN, _relation_projection(relation)):
                raise FinlandActualEnactedFixedDatePlanInvariantError(
                    "closed input contains an inconsistent occurrence relation"
                )
        relation_keys = [
            (
                _terminal_subject(relation.terminal).source_member_order,
                _terminal_subject(relation.terminal).occurrence_id,
                _terminal_subject(relation.terminal).replace_action_root,
            )
            for relation in self.relations
        ]
        if relation_keys != sorted(relation_keys):
            raise FinlandActualEnactedFixedDatePlanInvariantError("closed input relations must be canonically ordered")
        relation_identities = [
            (
                _terminal_subject(relation.terminal).occurrence_id,
                _terminal_subject(relation.terminal).replace_action_root,
            )
            for relation in self.relations
        ]
        if len(relation_identities) != len(set(relation_identities)):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "closed input relations must have unique occurrence identities"
            )
        crosswalk_keys = [_crosswalk_sort_key(row) for row in self.input_crosswalk]
        if crosswalk_keys != sorted(crosswalk_keys):
            raise ValueError("closed input crosswalk must be canonical")
        if len(self.relations) != self.w2a_binding.positive_terminal_total:
            raise ValueError("closed input does not conserve W2A positives")
        if len(self.input_crosswalk) != (
            self.w2a_binding.input_member_total + self.w2a_binding.upstream_residual_terminal_total
        ):
            raise ValueError("closed input does not conserve the W2A denominator")
        positive_crosswalk_items = [
            (row.input_ref, row.owner_ref)
            for row in self.input_crosswalk
            if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
        ]
        if len(positive_crosswalk_items) != len(set(positive_crosswalk_items)):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "closed input crosswalk repeats a positive occurrence identity"
            )
        positive_crosswalk = set(positive_crosswalk_items)
        relation_subjects = {
            (
                _terminal_subject(relation.terminal).occurrence_id,
                _terminal_subject(relation.terminal).replace_action_root,
            )
            for relation in self.relations
        }
        if positive_crosswalk != relation_subjects:
            raise ValueError("closed relations disagree with the W2A crosswalk")
        included_dates = {
            relation.terminal.effective_date
            for relation in self.relations
            if type(relation.terminal) is IncludedFixedDateOccurrence
        }
        if included_dates and included_dates != {self.law_wide_effective_date}:
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "included relations disagree with the handoff law-wide effective date"
            )
        if self.event_population_root != _EMPTY_EVENT_ROOT:
            raise ValueError("first fixed-date profile requires exact-empty events")
        if self.migration_population_root != _EMPTY_MIGRATION_ROOT:
            raise ValueError("first fixed-date profile requires exact-empty migrations")
        if self.committed_contribution_population_root != _EMPTY_CONTRIBUTION_ROOT:
            raise ValueError("first fixed-date profile requires exact-empty contributions")
        if self.whole_work_programme is not FinlandPlanComputationStatus.NOT_COMPUTED:
            raise ValueError("whole-work programme must remain NOT_COMPUTED")
        if self.base_origin is not FinlandPlanComputationStatus.NOT_COMPUTED:
            raise ValueError("base origin must remain NOT_COMPUTED")
        object.__setattr__(
            self,
            "closed_input_root",
            leaf_hash(_CLOSED_INPUT_DOMAIN, _closed_input_projection(self)),
        )


def _closed_input_projection(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> dict[str, JsonValue]:
    return {
        "schema": "lawvm.fi.actual_enacted_fixed_date_closed_input.v2",
        "closure_producer_id": closed_input.closure_producer_id,
        "w2a_binding": _binding_projection(closed_input.w2a_binding),
        "profile_id": closed_input.profile_id,
        "profile_root": closed_input.profile_root,
        "policy_root": closed_input.policy_root,
        "law_wide_effective_date": closed_input.law_wide_effective_date,
        "relations": [
            {**_relation_projection(relation), "relation_root": relation.relation_root}
            for relation in closed_input.relations
        ],
        "input_crosswalk": [_crosswalk_projection(row) for row in closed_input.input_crosswalk],
        "residuals": [_closure_residual_projection(residual) for residual in closed_input.residuals],
        "exact_empty_populations": {
            "events": closed_input.event_population_root,
            "migrations": closed_input.migration_population_root,
            "committed_contributions": (closed_input.committed_contribution_population_root),
        },
        "whole_work_programme": closed_input.whole_work_programme.value,
        "base_origin": closed_input.base_origin.value,
    }


def _checked_binding(
    checked: FinlandCheckedCompiledExactSectionReplace,
) -> tuple[
    FinlandActualEnactedFixedDateW2ABinding,
    tuple[CompiledExactSectionReplace, ...],
    tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...],
    bool,
]:
    if type(checked) is not FinlandCheckedCompiledExactSectionReplace:
        raise TypeError("closure requires the exact checked W2A wrapper")
    account = checked.account
    agreement = checked.agreement
    if (
        type(account) is not FinlandCompiledExactSectionReplaceAccount
        or type(agreement) is not FinlandCompiledExactSectionReplaceVerificationAgreement
    ):
        raise TypeError("checked W2A wrapper contains a wrong boundary species")
    coverage = account.coverage
    binding = FinlandActualEnactedFixedDateW2ABinding(
        checked_population_root=_copy_exact_scalar(agreement.checked_population_root, str, "checked population root"),
        successful_population_root=_copy_exact_scalar(agreement.successful_population_root, str, "successful population root"),
        account_root=_copy_exact_scalar(agreement.account_root, str, "checked account root"),
        input_member_total=_copy_exact_scalar(agreement.input_member_total, int, "checked input-member total"),
        positive_terminal_total=_copy_exact_scalar(agreement.positive_terminal_total, int, "checked positive total"),
        non_positive_terminal_total=_copy_exact_scalar(agreement.non_positive_terminal_total, int, "checked non-positive total"),
        upstream_residual_terminal_total=_copy_exact_scalar(agreement.upstream_residual_terminal_total, int, "checked residual total"),
    )
    positives: list[CompiledExactSectionReplace] = []
    crosswalk: list[FinlandActualEnactedFixedDateInputCrosswalkRow] = []
    boundary_valid = (
        _is_root(account.source_population.population_root)
        and _is_root(account.successful_population_root)
        and _is_root(account.account_root)
        and agreement.checked_population_root == account.source_population.population_root
        and agreement.successful_population_root == account.successful_population_root
        and agreement.account_root == account.account_root
        and agreement.input_member_total == coverage.input_member_total
        and agreement.positive_terminal_total == coverage.positive_terminal_total
        and agreement.non_positive_terminal_total == coverage.non_positive_terminal_total
        and agreement.upstream_residual_terminal_total == coverage.upstream_residual_terminal_total
    )
    for terminal in account.member_terminals:
        if type(terminal) is CompiledExactSectionReplace:
            positives.append(terminal)
            occurrence_id = _copy_exact_scalar(terminal.occurrence.occurrence_id, str, "crosswalk occurrence id")
            action_root = _copy_exact_scalar(terminal.occurrence.construction.replace_action_root, str, "crosswalk action root")
            source_order = _copy_exact_scalar(terminal.source_relation.source_order, int, "crosswalk source order")
            crosswalk.append(
                FinlandActualEnactedFixedDateInputCrosswalkRow(
                    input_ref=occurrence_id,
                    owner_kind=FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE,
                    owner_ref=action_root,
                    source_member_order=source_order,
                )
            )
        elif type(terminal) is NonPositiveMember:
            relation = terminal.source_relation
            effect_root = _copy_exact_scalar(relation.member_effect.effect_root, str, "non-positive effect root")
            source_order = _copy_exact_scalar(relation.source_order, int, "non-positive source order")
            disposition = _copy_exact_scalar(terminal.disposition, FinlandAmendmentMemberDisposition, "non-positive disposition")
            owner_ref = leaf_hash(
                _INPUT_CROSSWALK_DOMAIN + ".non_positive.v1",
                {
                    "account_root": _copy_exact_scalar(account.account_root, str, "non-positive account root"),
                    "source_order": source_order,
                    "effect_root": effect_root,
                    "disposition": disposition.value,
                },
            )
            crosswalk.append(
                FinlandActualEnactedFixedDateInputCrosswalkRow(
                    input_ref=effect_root,
                    owner_kind=FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER,
                    owner_ref=owner_ref,
                    source_member_order=source_order,
                )
            )
        else:
            boundary_valid = False
    for residual in account.upstream_residuals:
        if type(residual) is not ConservedUpstreamResidual:
            boundary_valid = False
            continue
        crosswalk.append(
            FinlandActualEnactedFixedDateInputCrosswalkRow(
                input_ref=_copy_exact_scalar(residual.residual_id, str, "upstream residual id"),
                owner_kind=FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL,
                owner_ref=_copy_exact_scalar(residual.residual_id, str, "upstream residual owner"),
                source_member_order=None,
            )
        )
    occurrence_ids = tuple(sorted(positive.occurrence.occurrence_id for positive in positives))
    action_roots = tuple(sorted(positive.occurrence.construction.replace_action_root for positive in positives))
    boundary_valid = (
        boundary_valid
        and len(positives) == binding.positive_terminal_total
        and len(account.member_terminals) == binding.input_member_total
        and len(account.upstream_residuals) == binding.upstream_residual_terminal_total
        and tuple(sorted(agreement.occurrence_ids)) == occurrence_ids
        and tuple(sorted(agreement.replace_action_roots)) == action_roots
    )
    return (
        binding,
        tuple(
            sorted(
                positives,
                key=lambda item: (
                    item.source_relation.source_order,
                    item.occurrence.occurrence_id,
                    item.occurrence.construction.replace_action_root,
                ),
            )
        ),
        tuple(sorted(crosswalk, key=_crosswalk_sort_key)),
        boundary_valid,
    )


def _positive_subject(
    positive: CompiledExactSectionReplace,
) -> FinlandActualEnactedFixedDateOccurrenceSubject:
    if type(positive) is not CompiledExactSectionReplace:
        raise TypeError("W2A positive must be exactly CompiledExactSectionReplace")
    if type(positive.source_relation) is not FinlandCompiledMemberSourceRelation:
        raise TypeError("W2A positive source relation has a wrong species")
    occurrence = positive.occurrence
    if type(occurrence) is not FinlandCompiledExactSectionReplaceOccurrence:
        raise TypeError("W2A occurrence has a wrong species")
    construction = occurrence.construction
    if type(construction) is not FinlandCompiledExactSectionReplaceConstruction:
        raise TypeError("W2A construction has a wrong species")
    if type(construction.target) is not NodeTarget:
        raise TypeError("W2A target has a wrong species")
    request = occurrence.source.request
    if type(request) is not FinlandSourceFormulaOccurrenceRequest:
        raise TypeError("W2A source request has a wrong species")
    evidence_root = occurrence.source.formula_account.source_witness_record_leaf_hash
    if evidence_root is None:
        raise ValueError("W2A positive lacks its source evidence root")
    return FinlandActualEnactedFixedDateOccurrenceSubject(
        occurrence_id=_copy_exact_scalar(occurrence.occurrence_id, str, "closed occurrence id"),
        replace_action_root=_copy_exact_scalar(construction.replace_action_root, str, "closed action root"),
        affecting_work_id=_copy_exact_scalar(request.affecting_work_id, str, "closed affecting work"),
        affected_work_id=_copy_exact_scalar(construction.affected_work_id, str, "closed affected work"),
        write_region=_copy_address(construction.target.address),
        source_member_order=_copy_exact_scalar(positive.source_relation.source_order, int, "closed source order"),
        w2a_source_evidence_root=_copy_exact_scalar(evidence_root, str, "closed source evidence root"),
    )


def _observation(
    reason: FinlandActualEnactedFixedDateClosureReason,
    *witness_refs: str,
) -> FinlandActualEnactedFixedDateRelationObservation:
    copied_witness_refs = tuple(
        _copy_exact_scalar(ref, str, "closure observation witness") for ref in witness_refs
    )
    return FinlandActualEnactedFixedDateRelationObservation(
        reason_code=_copy_exact_scalar(reason, FinlandActualEnactedFixedDateClosureReason, "closure reason"),
        witness_refs=tuple(ref for ref in copied_witness_refs if ref),
    )


def _source_observations(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    source_witness: FiSourceWitnessProjection | None,
    profile: FinlandActualEnactedFixedDatePlanProfile,
    authority_source_ref: str | None,
) -> tuple[list[FinlandActualEnactedFixedDateRelationObservation], str | None]:
    observations: list[FinlandActualEnactedFixedDateRelationObservation] = []
    if source_witness is None:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
                subject.occurrence_id,
            )
        )
        return observations, None
    if type(source_witness) is not FiSourceWitnessProjection:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        )
        return observations, None
    try:
        _source_projection(source_witness)
    except TypeError:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        )
        return observations, None
    if type(source_witness.residuals) is not tuple or any(
        type(residual) is not PromotionResidual for residual in source_witness.residuals
    ):
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        )
        return observations, None
    if source_witness.residuals:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED,
                *(residual.residual_id for residual in source_witness.residuals),
            )
        )
    record = source_witness.record
    if record is None:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_RECORD_ABSENT,
                subject.occurrence_id,
            )
        )
        return observations, None
    if (
        type(record) is not SourceWitnessRecord
        or type(record.source_record) is not SourceRecord
        or type(record.source_unit) is not SourceUnit
        or type(record.manifestation) is not SourceManifestation
        or type(record.lane_selection) is not SourceLaneSelectionEvidence
        or type(record.source_unit.source_locator) is not SourceLocatorRef
        or type(record.manifestation.locator) is not Locator
        or type(record.residuals) is not tuple
        or any(type(residual) is not PromotionResidual for residual in record.residuals)
    ):
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        )
        return observations, None
    if record.residuals:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED,
                *(residual.residual_id for residual in record.residuals),
            )
        )
    if not _is_root(record.record_leaf_hash):
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        )
        return observations, None
    if record.record_leaf_hash != subject.w2a_source_evidence_root:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
                subject.w2a_source_evidence_root,
                record.record_leaf_hash,
            )
        )
    source_record = record.source_record
    unit = record.source_unit
    manifestation = record.manifestation
    lane = record.lane_selection
    wrong_enum_species = (
        type(source_record.logical_kind) is not LogicalKind
        or type(unit.source_role) is not SourceRole
        or type(manifestation.availability) is not Availability
    )
    if wrong_enum_species:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                record.record_leaf_hash,
            )
        )
    selected_locator = f"finlex://sd/{source_witness.source_statute}/fin/main.xml"
    selected_domain = (
        not wrong_enum_species
        and source_record.jurisdiction == "fi"
        and source_record.logical_kind is LogicalKind.ACT_XML
        and source_record.keeper == _FI_SOURCE_LANE
        and unit.source_role is SourceRole.AMENDMENT
        and unit.extraction_profile == FI_SOURCE_WITNESS_PROJECTION_RULE_ID
        and unit.source_locator.jurisdiction == "fi"
        and unit.source_locator.artifact_kind == "amendment_xml"
        and unit.source_locator.source_id == source_witness.source_statute
        and manifestation.media_type == "application/xml"
        and manifestation.availability is Availability.AVAILABLE_IN_BUNDLE
        and manifestation.locator.scheme == "farchive"
        and manifestation.locator.value == selected_locator
        and lane.selected_lane == _FI_SOURCE_LANE
        and lane.selected_locator == selected_locator
    )
    if not selected_domain and not wrong_enum_species:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
                record.record_leaf_hash,
            )
        )
    subjects = (
        subject.affecting_work_id,
        source_witness.source_statute,
        source_record.logical_key,
        unit.work_id,
        authority_source_ref,
    )
    known_subjects = tuple(item for item in subjects if item is not None)
    if len(set(known_subjects)) != 1:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
                *known_subjects,
            )
        )
    if profile != FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
                profile.profile_id,
            )
        )
    return observations, record.record_leaf_hash


def _occurrence_profile_observations(
    *,
    positive: CompiledExactSectionReplace,
    profile: FinlandActualEnactedFixedDatePlanProfile,
) -> list[FinlandActualEnactedFixedDateRelationObservation]:
    occurrence_profile = positive.occurrence.source.request.profile
    if type(occurrence_profile) is not FinlandSourceFormulaOccurrenceProfile:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                positive.occurrence.occurrence_id,
            )
        ]
    selected = (
        profile == FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
        and occurrence_profile.extraction_profile_id == profile.source_extraction_profile_id
        and occurrence_profile.construction_family == profile.source_construction_family
        and occurrence_profile.occurrence_discriminator == profile.source_occurrence_discriminator
        and occurrence_profile.expected_selection_rule_id == profile.source_selection_rule_id
        and occurrence_profile.expected_logical_kind == profile.logical_kind
        and occurrence_profile.expected_source_role == profile.source_role
        and occurrence_profile.expected_artifact_kind == profile.artifact_kind
        and occurrence_profile.expected_media_type == profile.media_type
        and occurrence_profile.source_artifact_id == positive.occurrence.source.request.affecting_work_id
    )
    if selected:
        return []
    return [
        _observation(
            FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
            positive.occurrence.occurrence_id,
        )
    ]


def _qualification_observations(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    qualification: FixedEntryIntoForceQualification | None,
) -> tuple[
    list[FinlandActualEnactedFixedDateRelationObservation],
    FixedEntryIntoForceAuthority | None,
    CrossSourceCommencementTrigger | None,
]:
    if qualification is None:
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
                    subject.occurrence_id,
                )
            ],
            None,
            None,
        )
    if (
        type(qualification) is not FixedEntryIntoForceQualification
        or type(qualification.qualification_status) is not FixedEntryIntoForceQualificationStatus
    ):
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                    subject.occurrence_id,
                )
            ],
            None,
            None,
        )
    try:
        _qualification_projection(qualification)
    except TypeError:
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                    subject.occurrence_id,
                )
            ],
            None,
            None,
        )
    status = qualification.qualification_status
    if status is FixedEntryIntoForceQualificationStatus.ABSENT:
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
                    qualification.reason_code,
                )
            ],
            None,
            None,
        )
    if status in (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    ):
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                    qualification.reason_code,
                )
            ],
            None,
            None,
        )
    if status is FixedEntryIntoForceQualificationStatus.UNRESOLVED:
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED,
                    qualification.reason_code,
                )
            ],
            None,
            None,
        )
    authority = qualification.authority
    trigger = qualification.cross_source_commencement_trigger
    if trigger is not None:
        if type(trigger) is not CrossSourceCommencementTrigger:
            return (
                [
                    _observation(
                        FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                        qualification.reason_code,
                    )
                ],
                None,
                None,
            )
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                    trigger.rule_id,
                )
            ],
            None,
            trigger,
        )
    if authority is None:
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
                    qualification.reason_code,
                )
            ],
            None,
            None,
        )
    if type(authority) is not FixedEntryIntoForceAuthority:
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                    qualification.reason_code,
                )
            ],
            None,
            None,
        )
    if (
        type(authority.scope) is not MetaClauseScope
        or type(authority.temporal_shape) is not MetaClauseTemporalShape
        or type(authority.effective_date) is not dt.date
        or type(authority.activation_rule) is not ActivationRule
        or type(authority.source_anchor) is not SourceAnchor
        or type(authority.excluded_target_state_commencements) is not tuple
        or any(
            type(exclusion) is not ExcludedTargetStateCommencement
            for exclusion in authority.excluded_target_state_commencements
        )
    ):
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                    qualification.reason_code,
                )
            ],
            None,
            None,
        )
    if authority.source_anchor.source_artifact_id != authority.source_ref:
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
                    authority.source_ref,
                    authority.source_anchor.source_artifact_id,
                )
            ],
            authority,
            None,
        )
    valid_fixed_authority = (
        authority.scope is MetaClauseScope.LAW_WIDE
        and authority.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        and authority.activation_rule.kind == "fixed_date"
        and authority.activation_rule.effective_date == authority.effective_date.isoformat()
        and authority.activation_rule.raw_text == authority.clause_text
    )
    if not valid_fixed_authority:
        return (
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                    qualification.reason_code,
                )
            ],
            authority,
            None,
        )
    return [], authority, None


def _temporal_observations(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    temporal: AmendmentTemporalAuthority | None,
    authority: FixedEntryIntoForceAuthority | None,
    trigger: CrossSourceCommencementTrigger | None,
) -> list[FinlandActualEnactedFixedDateRelationObservation]:
    if temporal is None:
        if authority is None:
            return []
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_ABSENT,
                subject.occurrence_id,
            )
        ]
    try:
        _temporal_projection(temporal)
    except TypeError:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        ]
    if (
        type(temporal) is not AmendmentTemporalAuthority
        or type(temporal.primary_activation_rule) is not ActivationRule
        or type(temporal.typed_contingent) is not bool
        or any(
            value is not None and type(value) is not dt.date
            for value in (
                temporal.effective_date,
                temporal.expiry_date,
                temporal.issue_date,
            )
        )
    ):
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        ]
    if trigger is not None:
        temporal_trigger = temporal.cross_source_commencement_trigger
        coherent = (
            type(temporal_trigger) is CrossSourceCommencementTrigger
            and temporal.fixed_entry_into_force_authority is None
            and temporal.effective_step == FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP
            and _trigger_projection(temporal_trigger) == _trigger_projection(trigger)
        )
        if coherent:
            return []
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_DISAGREEMENT,
                trigger.rule_id,
            )
        ]
    if authority is None:
        return []
    temporal_authority = temporal.fixed_entry_into_force_authority
    if temporal_authority is None:
        if temporal.cross_source_commencement_trigger is not None:
            return [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                    subject.occurrence_id,
                )
            ]
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_ABSENT,
                subject.occurrence_id,
            )
        ]
    if type(temporal_authority) is not FixedEntryIntoForceAuthority:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        ]
    coherent = (
        temporal.effective_date == authority.effective_date
        and temporal.effective_step == FI_TYPED_ENTRY_INTO_FORCE_STEP
        and temporal.cross_source_commencement_trigger is None
        and _authority_projection(temporal_authority) == _authority_projection(authority)
        and _activation_projection(temporal.primary_activation_rule)
        == _activation_projection(authority.activation_rule)
    )
    if coherent:
        return []
    return [
        _observation(
            FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_DISAGREEMENT,
            authority.source_ref,
        )
    ]


def _policy_observations(
    policy: BranchContext,
) -> list[FinlandActualEnactedFixedDateRelationObservation]:
    if type(policy) is not BranchContext:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
            )
        ]
    if policy.authority_layer == UNBOUND_AUTHORITY:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE,
                _policy_root(policy),
            )
        ]
    if (
        policy.authority_layer != ENACTED_AUTHORITY
        or policy.legal_status != COMMENCED_STATUS
        or policy.branch_id
        or policy.scenario_id
    ):
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED,
                _policy_root(policy),
            )
        ]
    return []


_INVALID_REASONS = frozenset(
    {
        FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
        FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
        FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
        FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
    }
)
_UNAVAILABLE_REASONS = frozenset(
    {
        FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_RECORD_ABSENT,
        FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED,
        FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
        FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_ABSENT,
        FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE,
    }
)
_CONTRADICTED_REASONS = frozenset(
    {
        FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
        FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED,
        FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_DISAGREEMENT,
        FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
    }
)
_HISTORY_EXCLUDED_REASONS = frozenset(
    {
        FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
        FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
        FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
    }
)
_APPLICABILITY_EXCLUDED_REASONS = frozenset({FinlandActualEnactedFixedDateClosureReason.POLICY_EXCLUDED})


def _canonical_observations(
    observations: list[FinlandActualEnactedFixedDateRelationObservation],
) -> tuple[FinlandActualEnactedFixedDateRelationObservation, ...]:
    unique = {(observation.reason_code.value, observation.witness_refs): observation for observation in observations}
    return tuple(unique[key] for key in sorted(unique))


def _winning_observation(
    observations: tuple[FinlandActualEnactedFixedDateRelationObservation, ...],
    reasons: frozenset[FinlandActualEnactedFixedDateClosureReason],
) -> FinlandActualEnactedFixedDateRelationObservation | None:
    return next(
        (observation for observation in observations if observation.reason_code in reasons),
        None,
    )


def _validate_relation_terminal(
    terminal: FinlandActualEnactedFixedDateOccurrenceTerminal,
    observations: tuple[FinlandActualEnactedFixedDateRelationObservation, ...],
) -> None:
    """Require the terminal to equal the finite precedence winner."""

    subject = _terminal_subject(terminal)
    exact = _winning_observation(
        observations,
        frozenset({FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER}),
    )
    invalid = _winning_observation(observations, _INVALID_REASONS)
    if invalid is not None:
        if (
            type(terminal) is not InvalidBoundaryInput
            or terminal.reason_code is not invalid.reason_code
            or terminal.witness_refs != invalid.witness_refs
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "relation terminal disagrees with the invalid-boundary winner"
            )
        return
    unavailable = _winning_observation(observations, _UNAVAILABLE_REASONS)
    if unavailable is not None:
        if (
            type(terminal) is not UnavailableFixedDateFact
            or terminal.reason_code is not unavailable.reason_code
            or terminal.witness_refs != unavailable.witness_refs
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "relation terminal disagrees with the unavailable winner"
            )
        return
    contradicted = _winning_observation(observations, _CONTRADICTED_REASONS)
    if contradicted is not None:
        if (
            type(terminal) is not ContradictedFixedDateFact
            or terminal.reason_code is not contradicted.reason_code
            or terminal.witness_refs != contradicted.witness_refs
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "relation terminal disagrees with the contradicted winner"
            )
        return
    history = _winning_observation(observations, _HISTORY_EXCLUDED_REASONS)
    if history is not None:
        if (
            type(terminal) is not ExcludedHistoryDomain
            or terminal.reason_code is not history.reason_code
            or terminal.witness_refs != history.witness_refs
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "relation terminal disagrees with the history-domain winner"
            )
        return
    applicability = _winning_observation(observations, _APPLICABILITY_EXCLUDED_REASONS)
    if applicability is not None:
        if (
            type(terminal) is not ExcludedApplicability
            or terminal.reason_code is not applicability.reason_code
            or terminal.witness_refs != applicability.witness_refs
        ):
            raise FinlandActualEnactedFixedDatePlanInvariantError(
                "relation terminal disagrees with the applicability winner"
            )
        return
    if exact is None:
        raise FinlandActualEnactedFixedDatePlanInvariantError(
            "relation observations do not select one of the six terminals"
        )
    if type(terminal) is not IncludedFixedDateOccurrence:
        raise FinlandActualEnactedFixedDatePlanInvariantError("relation terminal disagrees with the included winner")
    if exact.witness_refs != (subject.occurrence_id, subject.replace_action_root):
        raise FinlandActualEnactedFixedDatePlanInvariantError("included terminal witnesses disagree with its subject")


def _relation_terminal(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    observations: tuple[FinlandActualEnactedFixedDateRelationObservation, ...],
    authority: FixedEntryIntoForceAuthority | None,
    source_use_evidence_root: str | None,
    profile: FinlandActualEnactedFixedDatePlanProfile,
    policy: BranchContext,
    fact: FinlandActualEnactedFixedDateFactInput | None,
    law_wide_effective_date: dt.date | None,
) -> FinlandActualEnactedFixedDateOccurrenceTerminal:
    for terminal_type, reasons in (
        (InvalidBoundaryInput, _INVALID_REASONS),
        (UnavailableFixedDateFact, _UNAVAILABLE_REASONS),
        (ContradictedFixedDateFact, _CONTRADICTED_REASONS),
        (ExcludedHistoryDomain, _HISTORY_EXCLUDED_REASONS),
        (ExcludedApplicability, _APPLICABILITY_EXCLUDED_REASONS),
    ):
        winner = _winning_observation(observations, reasons)
        if winner is not None:
            return terminal_type(
                subject=subject,
                reason_code=winner.reason_code,
                witness_refs=winner.witness_refs,
            )
    if authority is None or source_use_evidence_root is None or fact is None or law_wide_effective_date is None:
        raise RuntimeError("closure classified an incomplete fact as included")
    fixed_date_relation_root = leaf_hash(
        _FIXED_DATE_RELATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_relation.v1",
            "occurrence_id": subject.occurrence_id,
            "replace_action_root": subject.replace_action_root,
            "source_witness": _source_projection(fact.source_witness),
            "qualification": _qualification_projection(fact.qualification),
            "temporal_authority": _temporal_projection(fact.temporal_authority),
        },
    )
    return IncludedFixedDateOccurrence(
        subject=subject,
        effective_date=_copy_exact_scalar(law_wide_effective_date, dt.date, "included effective date").isoformat(),
        profile_id=_copy_exact_scalar(profile.profile_id, str, "included profile id"),
        profile_root=_profile_root(profile),
        policy_root=_policy_root(policy),
        source_use_evidence_root=_copy_exact_scalar(source_use_evidence_root, str, "included source evidence root"),
        fixed_date_relation_root=fixed_date_relation_root,
    )


def _close_positive(
    *,
    positive: CompiledExactSectionReplace,
    facts: tuple[FinlandActualEnactedFixedDateFactInput, ...],
    profile: FinlandActualEnactedFixedDatePlanProfile,
    policy: BranchContext,
    w2a_binding_valid: bool,
    fact_population_valid: bool,
    law_wide_effective_date: dt.date | None,
) -> FinlandActualEnactedFixedDateOccurrenceRelation:
    subject = _positive_subject(positive)
    matching = tuple(
        sorted(
            (
                fact
                for fact in facts
                if type(fact) is FinlandActualEnactedFixedDateFactInput
                and fact.occurrence_id == subject.occurrence_id
                and fact.replace_action_root == subject.replace_action_root
            ),
            key=_fact_commitment_root,
        )
    )
    observations: list[FinlandActualEnactedFixedDateRelationObservation] = []
    if law_wide_effective_date is not None and type(law_wide_effective_date) is not dt.date:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        )
    if not w2a_binding_valid:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING,
                subject.occurrence_id,
            )
        )
    if not fact_population_valid:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT,
                subject.occurrence_id,
            )
        )
    if not matching:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.MISSING_FACT,
                subject.occurrence_id,
                subject.replace_action_root,
            )
        )
        selected_fact = None
    else:
        selected_fact = matching[0] if len(matching) == 1 else None
        if len(matching) > 1:
            observations.append(
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
                    subject.occurrence_id,
                    subject.replace_action_root,
                    *(_fact_commitment_root(fact) for fact in matching),
                )
            )
    authority: FixedEntryIntoForceAuthority | None = None
    trigger: CrossSourceCommencementTrigger | None = None
    source_use_evidence_root: str | None = None
    for matching_fact in matching:
        qualification = matching_fact.qualification
        authority_source_ref = (
            qualification.authority.source_ref
            if type(qualification) is FixedEntryIntoForceQualification
            and type(qualification.authority) is FixedEntryIntoForceAuthority
            else (
                qualification.cross_source_commencement_trigger.target_statute_id
                if type(qualification) is FixedEntryIntoForceQualification
                and type(qualification.cross_source_commencement_trigger) is CrossSourceCommencementTrigger
                else None
            )
        )
        source_observations, source_use_evidence_root = _source_observations(
            subject=subject,
            source_witness=matching_fact.source_witness,
            profile=profile,
            authority_source_ref=authority_source_ref,
        )
        observations.extend(source_observations)
        observations.extend(_occurrence_profile_observations(positive=positive, profile=profile))
        qualification_observations, authority, trigger = _qualification_observations(
            subject=subject,
            qualification=qualification,
        )
        observations.extend(qualification_observations)
        observations.extend(
            _temporal_observations(
                subject=subject,
                temporal=matching_fact.temporal_authority,
                authority=authority,
                trigger=trigger,
            )
        )
        if authority is not None and law_wide_effective_date is None:
            observations.append(
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
                    subject.occurrence_id,
                )
            )
        elif (
            authority is not None
            and type(law_wide_effective_date) is dt.date
            and authority.effective_date != law_wide_effective_date
        ):
            observations.append(
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
                    law_wide_effective_date.isoformat(),
                    authority.effective_date.isoformat(),
                )
            )
        observations.extend(_policy_observations(policy))
        if len(matching) > 1:
            authority = None
            source_use_evidence_root = None
    if not observations:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER,
                subject.occurrence_id,
                subject.replace_action_root,
            )
        )
    canonical = _canonical_observations(observations)
    return FinlandActualEnactedFixedDateOccurrenceRelation(
        terminal=_relation_terminal(
            subject=subject,
            observations=canonical,
            authority=authority,
            source_use_evidence_root=source_use_evidence_root,
            profile=profile,
            policy=policy,
            fact=selected_fact,
            law_wide_effective_date=(law_wide_effective_date if type(law_wide_effective_date) is dt.date else None),
        ),
        observations=canonical,
    )


def close_finland_actual_enacted_fixed_date_plan_input(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDateClosedInput:
    """Project the rich W2A/source/date boundary exactly once."""

    if type(plan_input) is not FinlandActualEnactedFixedDatePlanInput:
        raise TypeError("closure requires the exact rich plan input")
    binding, positives, crosswalk, w2a_binding_valid = _checked_binding(plan_input.checked_handoff)
    population = plan_input.date_facts
    fact_population_valid = False
    if type(population.facts) is tuple and all(
        type(fact) is FinlandActualEnactedFixedDateFactInput for fact in population.facts
    ):
        try:
            fact_population_valid = _fact_population_root(population.facts) == population.claimed_population_root
        except TypeError, ValueError:
            fact_population_valid = False
    relations = tuple(
        _close_positive(
            positive=positive,
            facts=population.facts,
            profile=plan_input.profile,
            policy=plan_input.policy,
            w2a_binding_valid=w2a_binding_valid,
            fact_population_valid=fact_population_valid,
            law_wide_effective_date=plan_input.law_wide_effective_date,
        )
        for positive in positives
    )
    positive_keys = {
        (
            positive.occurrence.occurrence_id,
            positive.occurrence.construction.replace_action_root,
        )
        for positive in positives
    }
    residuals: list[FinlandActualEnactedFixedDateClosureResidual] = []
    if not w2a_binding_valid:
        residuals.append(
            FinlandActualEnactedFixedDateClosureResidual(
                reason_code=(FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING),
                fact_ref=binding.checked_population_root,
                witness_refs=(binding.account_root,),
            )
        )
    if not fact_population_valid:
        claimed_population_root = _copy_exact_scalar(
            population.claimed_population_root, str, "claimed fact-population root"
        )
        residuals.append(
            FinlandActualEnactedFixedDateClosureResidual(
                reason_code=(FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT),
                fact_ref=claimed_population_root,
                witness_refs=(claimed_population_root,),
            )
        )
    for fact in population.facts:
        if type(fact) is not FinlandActualEnactedFixedDateFactInput:
            continue
        if (fact.occurrence_id, fact.replace_action_root) not in positive_keys:
            residuals.append(
                FinlandActualEnactedFixedDateClosureResidual(
                    reason_code=FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
                    fact_ref=_fact_commitment_root(fact),
                    witness_refs=(
                        _copy_exact_scalar(fact.occurrence_id, str, "extra fact occurrence id"),
                        _copy_exact_scalar(fact.replace_action_root, str, "extra fact action root"),
                    ),
                )
            )
    closed_effective_date: str | None = None
    if plan_input.law_wide_effective_date is not None:
        try:
            closed_effective_date = _copy_exact_scalar(
                plan_input.law_wide_effective_date, dt.date, "closed effective date"
            ).isoformat()
        except TypeError:
            closed_effective_date = None
    return FinlandActualEnactedFixedDateClosedInput(
        closure_producer_id=_CLOSURE_PRODUCER_ID,
        w2a_binding=binding,
        profile_id=_copy_exact_scalar(plan_input.profile.profile_id, str, "closed profile id"),
        profile_root=_profile_root(plan_input.profile),
        policy_root=_policy_root(plan_input.policy),
        law_wide_effective_date=closed_effective_date,
        relations=relations,
        input_crosswalk=crosswalk,
        residuals=tuple(
            sorted(residuals, key=lambda residual: canonical_json_bytes(_closure_residual_projection(residual)))
        ),
        event_population_root=_EMPTY_EVENT_ROOT,
        migration_population_root=_EMPTY_MIGRATION_ROOT,
        committed_contribution_population_root=_EMPTY_CONTRIBUTION_ROOT,
        whole_work_programme=FinlandPlanComputationStatus.NOT_COMPUTED,
        base_origin=FinlandPlanComputationStatus.NOT_COMPUTED,
    )


class FinlandActualEnactedFixedDatePlanResultReason(Enum):
    PRODUCED = "produced"
    CLOSED_INPUT_UNAVAILABLE = "closed_input_unavailable"
    CLOSED_INPUT_CONTRADICTED = "closed_input_contradicted"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanMember:
    member_ref: str
    occurrence_id: str
    replace_action_root: str
    affecting_work_id: str
    affected_work_id: str
    write_region: LegalAddress
    source_member_order: int
    effective_date: str

    def __post_init__(self) -> None:
        for field_name, value in (
            ("member ref", self.member_ref),
            ("occurrence id", self.occurrence_id),
            ("replace action root", self.replace_action_root),
        ):
            _require_root(value, field_name)
        _require_text(self.affecting_work_id, "member affecting work", 80)
        _require_text(self.affected_work_id, "member affected work", 80)
        if type(self.write_region) is not LegalAddress:
            raise TypeError("plan member write region must be exactly LegalAddress")
        if type(self.source_member_order) is not int or self.source_member_order < 0:
            raise ValueError("plan member source order must be non-negative")
        _require_date(self.effective_date, "plan member effective date")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateWave:
    member_refs: tuple[str, ...]
    effective_dates: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.member_refs) is not tuple or not self.member_refs:
            raise ValueError("a fixed-date wave requires members")
        if any(not _is_root(ref) for ref in self.member_refs):
            raise ValueError("wave member refs must be sha256 digests")
        if type(self.effective_dates) is not tuple or len(self.effective_dates) != 1:
            raise ValueError("a fixed-date wave requires exactly one law-wide date")
        for value in self.effective_dates:
            _require_date(value, "wave effective date")


@final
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
        values = (
            self.w2a_input_member_total,
            self.w2a_positive_total,
            self.w2a_non_positive_total,
            self.w2a_upstream_residual_total,
            self.included_total,
            self.history_excluded_total,
            self.applicability_excluded_total,
            self.unavailable_total,
            self.contradicted_total,
            self.invalid_total,
            self.closure_residual_total,
            self.planned_member_total,
            self.wave_total,
        )
        if any(type(value) is not int or value < 0 for value in values):
            raise ValueError("plan coverage values must be non-negative exact ints")
        if self.w2a_positive_total != sum(
            (
                self.included_total,
                self.history_excluded_total,
                self.applicability_excluded_total,
                self.unavailable_total,
                self.contradicted_total,
                self.invalid_total,
            )
        ):
            raise ValueError("plan coverage does not conserve six terminals")
        if self.planned_member_total != self.included_total:
            raise ValueError("planned membership must equal included terminals")
        if self.wave_total not in {0, 1}:
            raise ValueError("first plan profile permits zero or one wave")
        if (self.planned_member_total == 0) != (self.wave_total == 0):
            raise ValueError("empty membership and wave cardinality disagree")


def _member_ref(*, occurrence_id: str, replace_action_root: str) -> str:
    return leaf_hash(
        _MEMBER_REF_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_member_ref.v3",
            "occurrence_id": occurrence_id,
            "replace_action_root": replace_action_root,
        },
    )


def _member_projection(
    member: FinlandActualEnactedFixedDatePlanMember,
) -> dict[str, JsonValue]:
    if type(member) is not FinlandActualEnactedFixedDatePlanMember:
        raise TypeError("plan member must be exactly typed")
    return {
        "member_ref": member.member_ref,
        "occurrence_id": member.occurrence_id,
        "replace_action_root": member.replace_action_root,
        "affecting_work_id": member.affecting_work_id,
        "affected_work_id": member.affected_work_id,
        "write_region": _address_projection(member.write_region),
        "source_member_order": member.source_member_order,
        "effective_date": member.effective_date,
    }


def _wave_projection(
    wave: FinlandActualEnactedFixedDateWave,
) -> dict[str, JsonValue]:
    if type(wave) is not FinlandActualEnactedFixedDateWave:
        raise TypeError("plan wave must be exactly typed")
    return {
        "member_refs": list(wave.member_refs),
        "effective_dates": list(wave.effective_dates),
    }


def _coverage_projection(
    coverage: FinlandActualEnactedFixedDatePlanCoverage,
) -> dict[str, JsonValue]:
    if type(coverage) is not FinlandActualEnactedFixedDatePlanCoverage:
        raise TypeError("plan coverage must be exactly typed")
    return {
        "w2a_input_member_total": coverage.w2a_input_member_total,
        "w2a_positive_total": coverage.w2a_positive_total,
        "w2a_non_positive_total": coverage.w2a_non_positive_total,
        "w2a_upstream_residual_total": coverage.w2a_upstream_residual_total,
        "included_total": coverage.included_total,
        "history_excluded_total": coverage.history_excluded_total,
        "applicability_excluded_total": coverage.applicability_excluded_total,
        "unavailable_total": coverage.unavailable_total,
        "contradicted_total": coverage.contradicted_total,
        "invalid_total": coverage.invalid_total,
        "closure_residual_total": coverage.closure_residual_total,
        "planned_member_total": coverage.planned_member_total,
        "wave_total": coverage.wave_total,
    }


@final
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
        _require_text(self.profile_id, "plan profile id")
        for field_name, value in (
            ("profile root", self.profile_root),
            ("policy root", self.policy_root),
            ("membership root", self.membership_root),
            ("serialization root", self.serialization_root),
            ("wave root", self.wave_root),
            ("plan value root", self.plan_value_root),
        ):
            _require_root(value, field_name)
        if type(self.members) is not tuple or any(
            type(member) is not FinlandActualEnactedFixedDatePlanMember for member in self.members
        ):
            raise TypeError("plan members must be an exact tuple")
        if type(self.waves) is not tuple or any(
            type(wave) is not FinlandActualEnactedFixedDateWave for wave in self.waves
        ):
            raise TypeError("plan waves must be an exact tuple")
        member_keys = [
            (member.source_member_order, member.occurrence_id, member.replace_action_root) for member in self.members
        ]
        if member_keys != sorted(member_keys):
            raise ValueError("plan members must use source-member serialization")
        if len(self.waves) != (1 if self.members else 0):
            raise ValueError("first profile requires one nonempty wave or no wave")
        if self.members:
            wave = self.waves[0]
            member_dates = {member.effective_date for member in self.members}
            if member_dates != set(wave.effective_dates):
                raise ValueError("plan members and the law-wide wave date disagree")


@final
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
        _require_text(self.producer_id, "plan producer id")
        if type(self.result_reason) is not FinlandActualEnactedFixedDatePlanResultReason:
            raise TypeError("plan result reason must be exactly typed")
        for field_name, value in (
            ("closed input root", self.closed_input_root),
            ("relation account root", self.relation_account_root),
            ("event population root", self.event_population_root),
            ("migration population root", self.migration_population_root),
            (
                "committed contribution population root",
                self.committed_contribution_population_root,
            ),
            ("plan account root", self.account_root),
        ):
            _require_root(value, field_name)
        if self.plan_value_root is not None:
            _require_root(self.plan_value_root, "account plan value root")
        if type(self.coverage) is not FinlandActualEnactedFixedDatePlanCoverage:
            raise TypeError("plan account coverage must be exactly typed")
        if type(self.relations) is not tuple or any(
            type(relation) is not FinlandActualEnactedFixedDateOccurrenceRelation for relation in self.relations
        ):
            raise TypeError("plan account relations must be an exact tuple")
        if type(self.input_crosswalk) is not tuple or any(
            type(row) is not FinlandActualEnactedFixedDateInputCrosswalkRow for row in self.input_crosswalk
        ):
            raise TypeError("plan account crosswalk must be an exact tuple")
        if type(self.residuals) is not tuple or any(
            type(residual) is not FinlandActualEnactedFixedDateClosureResidual for residual in self.residuals
        ):
            raise TypeError("plan account residuals must be an exact tuple")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Produced:
    plan: FinlandActualEnactedFixedDatePlan
    account: FinlandActualEnactedFixedDatePlanAccount


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlanUnavailable:
    account: FinlandActualEnactedFixedDatePlanAccount


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlanContradicted:
    account: FinlandActualEnactedFixedDatePlanAccount


type FinlandActualEnactedFixedDatePlanResult = Produced | PlanUnavailable | PlanContradicted


def _assert_closed_input_integrity(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> None:
    if type(closed_input) is not FinlandActualEnactedFixedDateClosedInput:
        raise TypeError("planner requires the exact closed nominal input")
    if any(
        relation.relation_root != leaf_hash(_RELATION_DOMAIN, _relation_projection(relation))
        for relation in closed_input.relations
    ):
        raise FinlandActualEnactedFixedDatePlanInvariantError(
            "closed occurrence relation commitment changed after closure"
        )
    expected_closed_root = leaf_hash(_CLOSED_INPUT_DOMAIN, _closed_input_projection(closed_input))
    if expected_closed_root != closed_input.closed_input_root:
        raise FinlandActualEnactedFixedDatePlanInvariantError("closed input commitment changed after closure")
    if (
        closed_input.event_population_root != _EMPTY_EVENT_ROOT
        or closed_input.migration_population_root != _EMPTY_MIGRATION_ROOT
        or closed_input.committed_contribution_population_root != _EMPTY_CONTRIBUTION_ROOT
        or closed_input.whole_work_programme is not FinlandPlanComputationStatus.NOT_COMPUTED
        or closed_input.base_origin is not FinlandPlanComputationStatus.NOT_COMPUTED
    ):
        raise FinlandActualEnactedFixedDatePlanInvariantError("closed first-profile markers changed after closure")


def _included_member(
    terminal: IncludedFixedDateOccurrence,
) -> FinlandActualEnactedFixedDatePlanMember:
    subject = terminal.subject
    return FinlandActualEnactedFixedDatePlanMember(
        member_ref=_member_ref(
            occurrence_id=subject.occurrence_id,
            replace_action_root=subject.replace_action_root,
        ),
        occurrence_id=subject.occurrence_id,
        replace_action_root=subject.replace_action_root,
        affecting_work_id=subject.affecting_work_id,
        affected_work_id=subject.affected_work_id,
        write_region=_copy_address(subject.write_region),
        source_member_order=subject.source_member_order,
        effective_date=terminal.effective_date,
    )


def _roots_and_plan(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandActualEnactedFixedDatePlan:
    members = tuple(
        _included_member(relation.terminal)
        for relation in closed_input.relations
        if type(relation.terminal) is IncludedFixedDateOccurrence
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
    if members and closed_input.law_wide_effective_date is None:
        raise FinlandActualEnactedFixedDatePlanInvariantError(
            "included membership lacks its handoff law-wide effective date"
        )
    waves = (
        (
            FinlandActualEnactedFixedDateWave(
                member_refs=tuple(member.member_ref for member in members),
                effective_dates=(closed_input.law_wide_effective_date,),
            ),
        )
        if members and closed_input.law_wide_effective_date is not None
        else ()
    )
    wave_root = leaf_hash(
        _WAVE_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_waves.v2",
            "waves": [_wave_projection(wave) for wave in waves],
        },
    )
    plan_value_root = leaf_hash(
        _PLAN_VALUE_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_plan_value.v2",
            "profile_id": closed_input.profile_id,
            "profile_root": closed_input.profile_root,
            "policy_root": closed_input.policy_root,
            "members": [_member_projection(member) for member in members],
            "membership_root": membership_root,
            "serialization_root": serialization_root,
            "waves": [_wave_projection(wave) for wave in waves],
            "wave_root": wave_root,
        },
    )
    return FinlandActualEnactedFixedDatePlan(
        profile_id=closed_input.profile_id,
        profile_root=closed_input.profile_root,
        policy_root=closed_input.policy_root,
        members=members,
        waves=waves,
        membership_root=membership_root,
        serialization_root=serialization_root,
        wave_root=wave_root,
        plan_value_root=plan_value_root,
    )


def _coverage(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
    plan: FinlandActualEnactedFixedDatePlan,
) -> FinlandActualEnactedFixedDatePlanCoverage:
    terminal_types = tuple(type(relation.terminal) for relation in closed_input.relations)
    binding = closed_input.w2a_binding
    return FinlandActualEnactedFixedDatePlanCoverage(
        w2a_input_member_total=binding.input_member_total,
        w2a_positive_total=binding.positive_terminal_total,
        w2a_non_positive_total=binding.non_positive_terminal_total,
        w2a_upstream_residual_total=binding.upstream_residual_terminal_total,
        included_total=terminal_types.count(IncludedFixedDateOccurrence),
        history_excluded_total=terminal_types.count(ExcludedHistoryDomain),
        applicability_excluded_total=terminal_types.count(ExcludedApplicability),
        unavailable_total=terminal_types.count(UnavailableFixedDateFact),
        contradicted_total=terminal_types.count(ContradictedFixedDateFact),
        invalid_total=terminal_types.count(InvalidBoundaryInput),
        closure_residual_total=len(closed_input.residuals),
        planned_member_total=len(plan.members),
        wave_total=len(plan.waves),
    )


def _result_reason(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandActualEnactedFixedDatePlanResultReason:
    terminal_types = {type(relation.terminal) for relation in closed_input.relations}
    residual_reasons = {residual.reason_code for residual in closed_input.residuals}
    if ContradictedFixedDateFact in terminal_types:
        return FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED
    if UnavailableFixedDateFact in terminal_types or InvalidBoundaryInput in terminal_types or residual_reasons:
        return FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE
    return FinlandActualEnactedFixedDatePlanResultReason.PRODUCED


def _relation_account_root(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> str:
    return leaf_hash(
        _RELATION_DOMAIN + ".population.v1",
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_relation_population.v1",
            "relation_roots": [relation.relation_root for relation in closed_input.relations],
            "residuals": [_closure_residual_projection(residual) for residual in closed_input.residuals],
        },
    )


def _account_projection(
    *,
    producer_id: str,
    result_reason: FinlandActualEnactedFixedDatePlanResultReason,
    closed_input: FinlandActualEnactedFixedDateClosedInput,
    relation_account_root: str,
    plan_value_root: str | None,
    coverage: FinlandActualEnactedFixedDatePlanCoverage,
) -> dict[str, JsonValue]:
    return {
        "schema": "lawvm.fi.actual_enacted_fixed_date_plan_account.v3",
        "producer_id": producer_id,
        "result_reason": result_reason.value,
        "closed_input_root": closed_input.closed_input_root,
        "relation_account_root": relation_account_root,
        "plan_value_root": plan_value_root,
        "coverage": _coverage_projection(coverage),
        "relation_roots": [relation.relation_root for relation in closed_input.relations],
        "input_crosswalk": [_crosswalk_projection(row) for row in closed_input.input_crosswalk],
        "residuals": [_closure_residual_projection(residual) for residual in closed_input.residuals],
        "event_population_root": closed_input.event_population_root,
        "migration_population_root": closed_input.migration_population_root,
        "committed_contribution_population_root": (closed_input.committed_contribution_population_root),
        "whole_work_programme": closed_input.whole_work_programme.value,
        "base_origin": closed_input.base_origin.value,
    }


def _plan_account(
    *,
    closed_input: FinlandActualEnactedFixedDateClosedInput,
    plan: FinlandActualEnactedFixedDatePlan,
    result_reason: FinlandActualEnactedFixedDatePlanResultReason,
) -> FinlandActualEnactedFixedDatePlanAccount:
    coverage = _coverage(closed_input, plan)
    relation_account_root = _relation_account_root(closed_input)
    plan_value_root = (
        plan.plan_value_root if result_reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED else None
    )
    projection = _account_projection(
        producer_id=_PLAN_PRODUCER_ID,
        result_reason=result_reason,
        closed_input=closed_input,
        relation_account_root=relation_account_root,
        plan_value_root=plan_value_root,
        coverage=coverage,
    )
    return FinlandActualEnactedFixedDatePlanAccount(
        producer_id=_PLAN_PRODUCER_ID,
        result_reason=result_reason,
        closed_input_root=closed_input.closed_input_root,
        relation_account_root=relation_account_root,
        plan_value_root=plan_value_root,
        coverage=coverage,
        relations=closed_input.relations,
        input_crosswalk=closed_input.input_crosswalk,
        residuals=closed_input.residuals,
        event_population_root=closed_input.event_population_root,
        migration_population_root=closed_input.migration_population_root,
        committed_contribution_population_root=(closed_input.committed_contribution_population_root),
        whole_work_programme=closed_input.whole_work_programme,
        base_origin=closed_input.base_origin,
        account_root=leaf_hash(_PLAN_ACCOUNT_DOMAIN, projection),
    )


def produce_finland_actual_enacted_fixed_date_plan(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandActualEnactedFixedDatePlanResult:
    """Plan only the closed nominal population; rich inputs cannot enter here."""

    _assert_closed_input_integrity(closed_input)
    plan = _roots_and_plan(closed_input)
    result_reason = _result_reason(closed_input)
    account = _plan_account(
        closed_input=closed_input,
        plan=plan,
        result_reason=result_reason,
    )
    if result_reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED:
        return PlanContradicted(account=account)
    if result_reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE:
        return PlanUnavailable(account=account)
    return Produced(plan=plan, account=account)
