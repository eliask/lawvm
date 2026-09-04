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
from lawvm.core.ir import FacetKind, LegalAddress
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.promotion_chain_carriers.types import PromotionResidual
from lawvm.core.provenance import SourceAnchor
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
    FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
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
)
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.source_revision_physical_occurrence import (
    FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY,
    FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE,
    FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR,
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


def _require_declared_exact_value[T](value: object, exact_type: type[T], field_name: str) -> T:
    """Validate a declared fact value before its population root is minted."""
    if type(value) is not exact_type:
        raise TypeError(f"{field_name} must be exactly {exact_type.__name__}")
    assert isinstance(value, exact_type)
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


class FinlandActualEnactedFixedDateWriteRegionError(ValueError):
    """An address is outside the first profile's whole-section grammar."""


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateWholeSectionWriteRegion:
    """One whole-section write region backed by Core's canonical address."""

    address: LegalAddress

    def __post_init__(self) -> None:
        address = _require_declared_exact_value(self.address, LegalAddress, "whole-section write region")
        path = _require_declared_exact_value(address.path, tuple, "write-region path")
        segment = _require_declared_exact_value(path[0], tuple, "write-region segment") if len(path) == 1 else ()
        if len(segment) != 2 or _require_declared_exact_value(segment[0], str, "write-region kind") != "section" or not _require_declared_exact_value(segment[1], str, "write-region label") or address.special is not None or _require_declared_exact_value(address.ordinals, tuple, "write-region ordinals") or address.root is not None:
            raise FinlandActualEnactedFixedDateWriteRegionError(
                "first fixed-date profile requires one ordinary whole-section address"
            )


def _source_anchor_projection(anchor: SourceAnchor) -> dict[str, JsonValue]:
    if type(anchor) is not SourceAnchor:
        raise TypeError("date evidence anchor must be exactly SourceAnchor")
    return {
        "source_artifact_id": _require_declared_exact_value(anchor.source_artifact_id, str, "anchor source artifact"),
        "byte_offset": _require_declared_exact_value(anchor.byte_offset, int, "anchor byte offset"),
        "byte_len": _require_declared_exact_value(anchor.byte_len, int, "anchor byte length"),
        "quote_hash": _require_declared_exact_value(anchor.quote_hash, str, "anchor quote hash"),
    }


def _activation_projection(rule: ActivationRule) -> dict[str, JsonValue]:
    if type(rule) is not ActivationRule:
        raise TypeError("date evidence activation must be exactly ActivationRule")
    return {
        "kind": _require_declared_exact_value(rule.kind, str, "activation kind"),
        "effective_date": _require_declared_exact_value(rule.effective_date, str, "activation effective date"),
        "condition_ref": _require_declared_exact_value(rule.condition_ref, str, "activation condition"),
        "raw_text": _require_declared_exact_value(rule.raw_text, str, "activation source text"),
    }


def _policy_projection(policy: BranchContext) -> dict[str, JsonValue]:
    if type(policy) is not BranchContext:
        raise TypeError("plan policy must be exactly BranchContext")
    return {
        "authority_layer": _require_declared_exact_value(policy.authority_layer, str, "policy authority layer"),
        "legal_status": _require_declared_exact_value(policy.legal_status, str, "policy legal status"),
        "branch_id": _require_declared_exact_value(policy.branch_id, str, "policy branch"),
        "scenario_id": _require_declared_exact_value(policy.scenario_id, str, "policy scenario"),
    }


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
        "profile_id": _require_declared_exact_value(profile.profile_id, str, "profile id"),
        "jurisdiction": _require_declared_exact_value(profile.jurisdiction, str, "profile jurisdiction"),
        "source_lane": _require_declared_exact_value(profile.source_lane, str, "profile source lane"),
        "logical_kind": _require_declared_exact_value(profile.logical_kind, str, "profile logical kind"),
        "source_role": _require_declared_exact_value(profile.source_role, str, "profile source role"),
        "artifact_kind": _require_declared_exact_value(profile.artifact_kind, str, "profile artifact kind"),
        "media_type": _require_declared_exact_value(profile.media_type, str, "profile media type"),
        "source_extraction_profile_id": _require_declared_exact_value(profile.source_extraction_profile_id, str, "profile extraction id"),
        "source_construction_family": _require_declared_exact_value(profile.source_construction_family, str, "profile construction family"),
        "source_occurrence_discriminator": _require_declared_exact_value(profile.source_occurrence_discriminator, str, "profile occurrence discriminator"),
        "source_selection_rule_id": _require_declared_exact_value(profile.source_selection_rule_id, str, "profile selection rule"),
        "source_witness_extraction_profile": _require_declared_exact_value(profile.source_witness_extraction_profile, str, "profile witness extraction"),
    }


def _residual_projection(residual: PromotionResidual) -> dict[str, JsonValue]:
    if type(residual) is not PromotionResidual:
        raise TypeError("source residual must be exactly PromotionResidual")
    return {
        "residual_id": _require_declared_exact_value(residual.residual_id, str, "source residual id"),
        "code": _require_declared_exact_value(residual.code, str, "source residual code"),
        "blocking": _require_declared_exact_value(residual.blocking, bool, "source residual blocking"),
        "open": _require_declared_exact_value(residual.open, bool, "source residual open"),
        "subject_id": _require_declared_exact_value(residual.subject_id, str, "source residual subject"),
        "detail_hash": _require_declared_exact_value(residual.detail_hash, str, "source residual detail hash"),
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
            "source_statute": _require_declared_exact_value(projection.source_statute, str, "source witness statute"),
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
    source_statute = _require_declared_exact_value(projection.source_statute, str, "source witness statute")
    record_leaf_hash = _require_root(_require_declared_exact_value(record.record_leaf_hash, str, "source witness record root"), "source witness record root")
    jurisdiction = _require_declared_exact_value(source_record.jurisdiction, str, "source record jurisdiction")
    keeper = _require_declared_exact_value(source_record.keeper, str, "source record keeper")
    logical_kind = _require_declared_exact_value(source_record.logical_kind, LogicalKind, "source record logical kind")
    logical_key = _require_declared_exact_value(source_record.logical_key, str, "source record logical key")
    work_id = _require_declared_exact_value(unit.work_id, str, "source unit work id")
    source_role = _require_declared_exact_value(unit.source_role, SourceRole, "source unit role")
    extraction_profile = _require_declared_exact_value(unit.extraction_profile, str, "source unit extraction profile")
    locator_jurisdiction = _require_declared_exact_value(unit.source_locator.jurisdiction, str, "source locator jurisdiction")
    artifact_kind = _require_declared_exact_value(unit.source_locator.artifact_kind, str, "source locator artifact kind")
    source_id = _require_declared_exact_value(unit.source_locator.source_id, str, "source locator source id")
    quote_hash = _require_declared_exact_value(unit.source_locator.quote_hash, str, "source locator quote hash")
    media_type = _require_declared_exact_value(manifestation.media_type, str, "source manifestation media type")
    availability = _require_declared_exact_value(manifestation.availability, Availability, "source manifestation availability")
    locator_scheme = _require_declared_exact_value(manifestation.locator.scheme, str, "source manifestation locator scheme")
    locator_value = _require_declared_exact_value(manifestation.locator.value, str, "source manifestation locator value")
    selected_lane = _require_declared_exact_value(lane.selected_lane, str, "source selected lane")
    selected_locator = _require_declared_exact_value(lane.selected_locator, str, "source selected locator")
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
        "source_locator": _require_declared_exact_value(exclusion.source_locator, str, "target exclusion locator"),
        "clause_text": _require_declared_exact_value(exclusion.clause_text, str, "target exclusion clause"),
        "surface_rule_id": _require_declared_exact_value(exclusion.surface_rule_id, str, "target exclusion surface rule"),
        "scope": _require_declared_exact_value(exclusion.scope, MetaClauseScope, "target exclusion scope").value,
        "source_anchor": _source_anchor_projection(exclusion.source_anchor),
        "rule_id": _require_declared_exact_value(exclusion.rule_id, str, "target exclusion rule"),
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
        "source_ref": _require_declared_exact_value(authority.source_ref, str, "fixed-date authority source"),
        "source_locator": _require_declared_exact_value(authority.source_locator, str, "fixed-date authority locator"),
        "clause_text": _require_declared_exact_value(authority.clause_text, str, "fixed-date authority clause"),
        "surface_rule_id": _require_declared_exact_value(authority.surface_rule_id, str, "fixed-date authority surface rule"),
        "scope": _require_declared_exact_value(authority.scope, MetaClauseScope, "fixed-date authority scope").value,
        "temporal_shape": _require_declared_exact_value(authority.temporal_shape, MetaClauseTemporalShape, "fixed-date authority shape").value,
        "effective_date": _require_declared_exact_value(authority.effective_date, dt.date, "fixed-date authority date").isoformat(),
        "activation_rule": _activation_projection(authority.activation_rule),
        "source_anchor": _source_anchor_projection(authority.source_anchor),
        "excluded_target_state_commencements": [
            _excluded_projection(exclusion) for exclusion in authority.excluded_target_state_commencements
        ],
        "rule_id": _require_declared_exact_value(authority.rule_id, str, "fixed-date authority rule"),
    }


def _trigger_projection(
    trigger: CrossSourceCommencementTrigger,
) -> dict[str, JsonValue]:
    if type(trigger) is not CrossSourceCommencementTrigger:
        raise TypeError("cross-source trigger must be exactly typed")
    if type(trigger.effective_date) is not dt.date:
        raise TypeError("cross-source trigger date must be exactly date")
    return {
        "target_statute_id": _require_declared_exact_value(trigger.target_statute_id, str, "trigger target statute"),
        "target_instrument_id": _require_declared_exact_value(trigger.target_instrument_id, str, "trigger target instrument"),
        "trigger_source_ref": _require_declared_exact_value(trigger.trigger_source_ref, str, "trigger source"),
        "trigger_source_provision_ref": _require_declared_exact_value(trigger.trigger_source_provision_ref, str, "trigger source provision"),
        "clause_text": _require_declared_exact_value(trigger.clause_text, str, "trigger clause"),
        "effective_date": _require_declared_exact_value(trigger.effective_date, dt.date, "trigger date").isoformat(),
        "source_anchor": _source_anchor_projection(trigger.source_anchor),
        "activation_rule": _activation_projection(trigger.activation_rule),
        "rule_id": _require_declared_exact_value(trigger.rule_id, str, "trigger rule"),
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
        "qualification_status": _require_declared_exact_value(qualification.qualification_status, FixedEntryIntoForceQualificationStatus, "qualification status").value,
        "reason_code": _require_declared_exact_value(qualification.reason_code, str, "qualification reason"),
        "authority": (_authority_projection(qualification.authority) if qualification.authority is not None else None),
        "cross_source_trigger": (
            _trigger_projection(qualification.cross_source_commencement_trigger)
            if qualification.cross_source_commencement_trigger is not None
            else None
        ),
        "cross_act_change_present": qualification.cross_act_commencement_change is not None,
        "cross_act_residual": (
            {
                "source_ref": _require_declared_exact_value(qualification.cross_act_commencement_residual.source_ref, str, "cross-act residual source"),
                "reason_code": _require_declared_exact_value(qualification.cross_act_commencement_residual.reason_code, str, "cross-act residual reason"),
                "source_locator": _require_declared_exact_value(qualification.cross_act_commencement_residual.source_locator, str, "cross-act residual locator"),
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
        "effective_date": (_require_declared_exact_value(temporal.effective_date, dt.date, "temporal effective date").isoformat() if temporal.effective_date is not None else None),
        "expiry_date": (_require_declared_exact_value(temporal.expiry_date, dt.date, "temporal expiry date").isoformat() if temporal.expiry_date is not None else None),
        "issue_date": (_require_declared_exact_value(temporal.issue_date, dt.date, "temporal issue date").isoformat() if temporal.issue_date is not None else None),
        "effective_step": _require_declared_exact_value(temporal.effective_step, str, "temporal effective step"),
        "primary_activation_rule": _activation_projection(temporal.primary_activation_rule),
        "typed_contingent": _require_declared_exact_value(temporal.typed_contingent, bool, "temporal contingent marker"),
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
    return {
        "occurrence_id": _require_root(_require_declared_exact_value(fact.occurrence_id, str, "fact occurrence id"), "fact occurrence id"),
        "replace_action_root": _require_root(_require_declared_exact_value(fact.replace_action_root, str, "fact action root"), "fact action root"),
        "source_witness": _source_projection(fact.source_witness),
        "qualification": _qualification_projection(fact.qualification),
        "temporal_authority": _temporal_projection(fact.temporal_authority),
}


def _declared_invalid_fact_projection(
    fact: FinlandActualEnactedFixedDateFactInput,
    error: TypeError | ValueError,
) -> dict[str, JsonValue]:
    return {
        "projection_status": "invalid_boundary_fact",
        "occurrence_id": _require_declared_exact_value(fact.occurrence_id, str, "invalid fact occurrence id"),
        "replace_action_root": _require_declared_exact_value(fact.replace_action_root, str, "invalid fact action root"),
        "diagnostic_type": type(error).__name__,
        "diagnostic": str(error),
    }


def _fact_population_projection(fact: FinlandActualEnactedFixedDateFactInput) -> dict[str, JsonValue]:
    try:
        return _fact_projection(fact)
    except (TypeError, ValueError) as error:
        return _declared_invalid_fact_projection(fact, error)


def _declared_fact_population_root(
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


def _declared_fact_commitment_root(
    fact: FinlandActualEnactedFixedDateFactInput,
) -> str:
    try:
        fact_projection: dict[str, JsonValue] = {
            "projection_status": "projected",
            "fact": _fact_projection(fact),
        }
    except (TypeError, ValueError) as error:
        fact_projection = _declared_invalid_fact_projection(fact, error)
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
        return cls(
            facts=facts,
            claimed_population_root=_declared_fact_population_root(facts),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanInput:
    """Rich boundary input consumed only by the ingress projector."""

    checked_handoff: FinlandCheckedCompiledExactSectionReplace
    date_facts: FinlandActualEnactedFixedDateFactPopulation
    law_wide_effective_date: dt.date | None = None
    profile: FinlandActualEnactedFixedDatePlanProfile = FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
    policy: BranchContext = DEFAULT_ENACTED_CONTEXT

    def __post_init__(self) -> None:
        if type(self.checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
            raise TypeError("closure input requires the exact checked W2A wrapper")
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
class FinlandActualEnactedFixedDateIngressSpeciesObservation:
    """One exact-species failure discovered by the sole rich-input reader."""

    field_path: str
    occurrence_id: str | None
    replace_action_root: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressPromotionResidual:
    residual_id: str | None
    code: str | None
    blocking: bool | None
    open: bool | None
    subject_id: str | None
    detail_hash: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressSource:
    source_statute: str | None
    projection_residuals: tuple[
        FinlandActualEnactedFixedDateIngressPromotionResidual, ...
    ] | None
    record_leaf_hash: str | None
    record_residuals: tuple[
        FinlandActualEnactedFixedDateIngressPromotionResidual, ...
    ] | None
    jurisdiction: str | None
    keeper: str | None
    logical_kind: LogicalKind | None
    logical_key: str | None
    work_id: str | None
    source_role: SourceRole | None
    extraction_profile: str | None
    locator_jurisdiction: str | None
    artifact_kind: str | None
    source_id: str | None
    locator_quote_hash: str | None
    media_type: str | None
    availability: Availability | None
    locator_scheme: str | None
    locator_value: str | None
    selected_lane: str | None
    selected_locator: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressAnchor:
    source_artifact_id: str | None
    byte_offset: int | None
    byte_len: int | None
    quote_hash: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressActivation:
    kind: str | None
    effective_date: str | None
    condition_ref: str | None
    raw_text: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressExclusion:
    source_locator: str | None
    clause_text: str | None
    surface_rule_id: str | None
    scope: MetaClauseScope | None
    source_anchor: FinlandActualEnactedFixedDateIngressAnchor | None
    rule_id: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressAuthority:
    source_ref: str | None
    source_locator: str | None
    clause_text: str | None
    surface_rule_id: str | None
    scope: MetaClauseScope | None
    temporal_shape: MetaClauseTemporalShape | None
    effective_date: dt.date | None
    activation_rule: FinlandActualEnactedFixedDateIngressActivation | None
    source_anchor: FinlandActualEnactedFixedDateIngressAnchor | None
    excluded_target_state_commencements: tuple[
        FinlandActualEnactedFixedDateIngressExclusion, ...
    ] | None
    rule_id: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressTrigger:
    target_statute_id: str | None
    target_instrument_id: str | None
    trigger_source_ref: str | None
    trigger_source_provision_ref: str | None
    clause_text: str | None
    effective_date: dt.date | None
    source_anchor: FinlandActualEnactedFixedDateIngressAnchor | None
    activation_rule: FinlandActualEnactedFixedDateIngressActivation | None
    rule_id: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressCrossActResidual:
    source_ref: str | None
    reason_code: str | None
    source_locator: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressQualification:
    qualification_status: FixedEntryIntoForceQualificationStatus | None
    reason_code: str | None
    authority: FinlandActualEnactedFixedDateIngressAuthority | None
    cross_source_trigger: FinlandActualEnactedFixedDateIngressTrigger | None
    cross_act_change_present: bool
    cross_act_residual: FinlandActualEnactedFixedDateIngressCrossActResidual | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressTemporal:
    effective_date: dt.date | None
    expiry_date: dt.date | None
    issue_date: dt.date | None
    effective_step: str | None
    primary_activation_rule: FinlandActualEnactedFixedDateIngressActivation | None
    typed_contingent: bool | None
    fixed_authority: FinlandActualEnactedFixedDateIngressAuthority | None
    cross_source_trigger: FinlandActualEnactedFixedDateIngressTrigger | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressFact:
    occurrence_id: str | None
    replace_action_root: str | None
    source_witness: FinlandActualEnactedFixedDateIngressSource | None
    qualification: FinlandActualEnactedFixedDateIngressQualification | None
    temporal_authority: FinlandActualEnactedFixedDateIngressTemporal | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressOccurrenceProfile:
    extraction_profile_id: str | None
    construction_family: str | None
    occurrence_discriminator: str | None
    expected_selection_rule_id: str | None
    expected_logical_kind: str | None
    expected_source_role: str | None
    expected_artifact_kind: str | None
    expected_media_type: str | None
    source_artifact_id: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressPositive:
    occurrence_id: str | None
    replace_action_root: str | None
    affecting_work_id: str | None
    affected_work_id: str | None
    address: LegalAddress | None
    source_member_order: int | None
    w2a_source_evidence_root: str | None
    occurrence_profile: FinlandActualEnactedFixedDateIngressOccurrenceProfile | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressNonPositive:
    effect_root: str | None
    source_member_order: int | None
    disposition: FinlandAmendmentMemberDisposition | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressBindingValues:
    checked_population_root: str | None
    successful_population_root: str | None
    account_root: str | None
    input_member_total: int | None
    positive_terminal_total: int | None
    non_positive_terminal_total: int | None
    upstream_residual_terminal_total: int | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressPolicy:
    authority_layer: str | None
    legal_status: str | None
    branch_id: str | None
    scenario_id: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngressProfile:
    profile_id: str | None
    jurisdiction: str | None
    source_lane: str | None
    logical_kind: str | None
    source_role: str | None
    artifact_kind: str | None
    media_type: str | None
    source_extraction_profile_id: str | None
    source_construction_family: str | None
    source_occurrence_discriminator: str | None
    source_selection_rule_id: str | None
    source_witness_extraction_profile: str | None


_EXPECTED_INGRESS_PROFILE = FinlandActualEnactedFixedDateIngressProfile(
    profile_id=_PLAN_PROFILE_ID,
    jurisdiction="FI",
    source_lane=_FI_SOURCE_LANE,
    logical_kind=LogicalKind.ACT_XML.value,
    source_role=SourceRole.AMENDMENT.value,
    artifact_kind="amendment_xml",
    media_type="application/xml",
    source_extraction_profile_id=FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE,
    source_construction_family=FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY,
    source_occurrence_discriminator=FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR,
    source_selection_rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
    source_witness_extraction_profile=FI_SOURCE_WITNESS_PROJECTION_RULE_ID,
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDateIngress:
    """Deeply owned output of the sole total rich-input projection."""

    account_binding: FinlandActualEnactedFixedDateIngressBindingValues
    agreement_binding: FinlandActualEnactedFixedDateIngressBindingValues
    agreement_occurrence_ids: tuple[str, ...] | None
    agreement_action_roots: tuple[str, ...] | None
    positives: tuple[FinlandActualEnactedFixedDateIngressPositive, ...]
    non_positives: tuple[FinlandActualEnactedFixedDateIngressNonPositive, ...]
    upstream_residual_ids: tuple[str, ...] | None
    facts: tuple[FinlandActualEnactedFixedDateIngressFact, ...]
    claimed_fact_population_root: str | None
    law_wide_effective_date: dt.date | None
    profile: FinlandActualEnactedFixedDateIngressProfile
    policy: FinlandActualEnactedFixedDateIngressPolicy
    species_observations: tuple[
        FinlandActualEnactedFixedDateIngressSpeciesObservation, ...
    ]


def _copy_exact_scalar[T](
    value: object,
    exact_type: type[T],
    field_path: str,
    observations: list[FinlandActualEnactedFixedDateIngressSpeciesObservation],
    key: tuple[str | None, str | None] = (None, None),
) -> T | None:
    """Return one exact ingress value or record its owned species failure."""

    if type(value) is not exact_type:
        observations.append(
            FinlandActualEnactedFixedDateIngressSpeciesObservation(
                field_path=field_path,
                occurrence_id=key[0],
                replace_action_root=key[1],
            )
        )
        return None
    assert isinstance(value, exact_type)
    return value


def _project_ingress(
    plan_input: FinlandActualEnactedFixedDatePlanInput,
) -> FinlandActualEnactedFixedDateIngress:
    """Copy the finite rich boundary once without evaluating its relations."""

    if type(plan_input) is not FinlandActualEnactedFixedDatePlanInput:
        raise TypeError("closure requires the exact rich plan-input carrier")
    if type(plan_input.checked_handoff) is not FinlandCheckedCompiledExactSectionReplace:
        raise TypeError("closure requires the exact checked W2A wrapper")

    observations: list[FinlandActualEnactedFixedDateIngressSpeciesObservation] = []

    def project_residual(
        residual: PromotionResidual,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressPromotionResidual:
        return FinlandActualEnactedFixedDateIngressPromotionResidual(
            residual_id=_copy_exact_scalar(
                residual.residual_id, str, f"{prefix}.residual_id", observations, key
            ),
            code=_copy_exact_scalar(
                residual.code, str, f"{prefix}.code", observations, key
            ),
            blocking=_copy_exact_scalar(
                residual.blocking, bool, f"{prefix}.blocking", observations, key
            ),
            open=_copy_exact_scalar(
                residual.open, bool, f"{prefix}.open", observations, key
            ),
            subject_id=_copy_exact_scalar(
                residual.subject_id, str, f"{prefix}.subject_id", observations, key
            ),
            detail_hash=_copy_exact_scalar(
                residual.detail_hash, str, f"{prefix}.detail_hash", observations, key
            ),
        )

    def project_residuals(
        value: tuple[PromotionResidual, ...],
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> tuple[FinlandActualEnactedFixedDateIngressPromotionResidual, ...] | None:
        residuals = _copy_exact_scalar(
            value, tuple, prefix, observations, key
        )
        if residuals is None:
            return None
        projected: list[FinlandActualEnactedFixedDateIngressPromotionResidual] = []
        for residual in residuals:
            exact = _copy_exact_scalar(
                residual, PromotionResidual, f"{prefix}[*]", observations, key
            )
            if exact is not None:
                projected.append(project_residual(exact, prefix=f"{prefix}[*]", key=key))
        return tuple(projected)

    def project_anchor(
        value: SourceAnchor,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressAnchor | None:
        anchor = _copy_exact_scalar(
            value, SourceAnchor, prefix, observations, key
        )
        if anchor is None:
            return None
        return FinlandActualEnactedFixedDateIngressAnchor(
            source_artifact_id=_copy_exact_scalar(
                anchor.source_artifact_id,
                str,
                f"{prefix}.source_artifact_id",
                observations,
                key,
            ),
            byte_offset=_copy_exact_scalar(
                anchor.byte_offset, int, f"{prefix}.byte_offset", observations, key
            ),
            byte_len=_copy_exact_scalar(
                anchor.byte_len, int, f"{prefix}.byte_len", observations, key
            ),
            quote_hash=_copy_exact_scalar(
                anchor.quote_hash, str, f"{prefix}.quote_hash", observations, key
            ),
        )

    def project_activation(
        value: ActivationRule,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressActivation | None:
        activation = _copy_exact_scalar(
            value, ActivationRule, prefix, observations, key
        )
        if activation is None:
            return None
        return FinlandActualEnactedFixedDateIngressActivation(
            kind=_copy_exact_scalar(
                activation.kind, str, f"{prefix}.kind", observations, key
            ),
            effective_date=_copy_exact_scalar(
                activation.effective_date,
                str,
                f"{prefix}.effective_date",
                observations,
                key,
            ),
            condition_ref=_copy_exact_scalar(
                activation.condition_ref,
                str,
                f"{prefix}.condition_ref",
                observations,
                key,
            ),
            raw_text=_copy_exact_scalar(
                activation.raw_text, str, f"{prefix}.raw_text", observations, key
            ),
        )

    def project_exclusion(
        exclusion: ExcludedTargetStateCommencement,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressExclusion:
        return FinlandActualEnactedFixedDateIngressExclusion(
            source_locator=_copy_exact_scalar(
                exclusion.source_locator,
                str,
                f"{prefix}.source_locator",
                observations,
                key,
            ),
            clause_text=_copy_exact_scalar(
                exclusion.clause_text, str, f"{prefix}.clause_text", observations, key
            ),
            surface_rule_id=_copy_exact_scalar(
                exclusion.surface_rule_id,
                str,
                f"{prefix}.surface_rule_id",
                observations,
                key,
            ),
            scope=_copy_exact_scalar(
                exclusion.scope, MetaClauseScope, f"{prefix}.scope", observations, key
            ),
            source_anchor=project_anchor(
                exclusion.source_anchor,
                prefix=f"{prefix}.source_anchor",
                key=key,
            ),
            rule_id=_copy_exact_scalar(
                exclusion.rule_id, str, f"{prefix}.rule_id", observations, key
            ),
        )

    def project_authority(
        value: FixedEntryIntoForceAuthority,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressAuthority | None:
        authority = _copy_exact_scalar(
            value, FixedEntryIntoForceAuthority, prefix, observations, key
        )
        if authority is None:
            return None
        exclusions_value = _copy_exact_scalar(
            authority.excluded_target_state_commencements,
            tuple,
            f"{prefix}.excluded_target_state_commencements",
            observations,
            key,
        )
        exclusions: list[FinlandActualEnactedFixedDateIngressExclusion] = []
        if exclusions_value is not None:
            for exclusion in exclusions_value:
                exact = _copy_exact_scalar(
                    exclusion,
                    ExcludedTargetStateCommencement,
                    f"{prefix}.excluded_target_state_commencements[*]",
                    observations,
                    key,
                )
                if exact is not None:
                    exclusions.append(
                        project_exclusion(
                            exact,
                            prefix=f"{prefix}.excluded_target_state_commencements[*]",
                            key=key,
                        )
                    )
        return FinlandActualEnactedFixedDateIngressAuthority(
            source_ref=_copy_exact_scalar(
                authority.source_ref, str, f"{prefix}.source_ref", observations, key
            ),
            source_locator=_copy_exact_scalar(
                authority.source_locator,
                str,
                f"{prefix}.source_locator",
                observations,
                key,
            ),
            clause_text=_copy_exact_scalar(
                authority.clause_text, str, f"{prefix}.clause_text", observations, key
            ),
            surface_rule_id=_copy_exact_scalar(
                authority.surface_rule_id,
                str,
                f"{prefix}.surface_rule_id",
                observations,
                key,
            ),
            scope=_copy_exact_scalar(
                authority.scope, MetaClauseScope, f"{prefix}.scope", observations, key
            ),
            temporal_shape=_copy_exact_scalar(
                authority.temporal_shape,
                MetaClauseTemporalShape,
                f"{prefix}.temporal_shape",
                observations,
                key,
            ),
            effective_date=_copy_exact_scalar(
                authority.effective_date,
                dt.date,
                f"{prefix}.effective_date",
                observations,
                key,
            ),
            activation_rule=project_activation(
                authority.activation_rule,
                prefix=f"{prefix}.activation_rule",
                key=key,
            ),
            source_anchor=project_anchor(
                authority.source_anchor, prefix=f"{prefix}.source_anchor", key=key
            ),
            excluded_target_state_commencements=(
                tuple(exclusions) if exclusions_value is not None else None
            ),
            rule_id=_copy_exact_scalar(
                authority.rule_id, str, f"{prefix}.rule_id", observations, key
            ),
        )

    def project_trigger(
        value: CrossSourceCommencementTrigger,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressTrigger | None:
        trigger = _copy_exact_scalar(
            value, CrossSourceCommencementTrigger, prefix, observations, key
        )
        if trigger is None:
            return None
        return FinlandActualEnactedFixedDateIngressTrigger(
            target_statute_id=_copy_exact_scalar(
                trigger.target_statute_id,
                str,
                f"{prefix}.target_statute_id",
                observations,
                key,
            ),
            target_instrument_id=_copy_exact_scalar(
                trigger.target_instrument_id,
                str,
                f"{prefix}.target_instrument_id",
                observations,
                key,
            ),
            trigger_source_ref=_copy_exact_scalar(
                trigger.trigger_source_ref,
                str,
                f"{prefix}.trigger_source_ref",
                observations,
                key,
            ),
            trigger_source_provision_ref=_copy_exact_scalar(
                trigger.trigger_source_provision_ref,
                str,
                f"{prefix}.trigger_source_provision_ref",
                observations,
                key,
            ),
            clause_text=_copy_exact_scalar(
                trigger.clause_text, str, f"{prefix}.clause_text", observations, key
            ),
            effective_date=_copy_exact_scalar(
                trigger.effective_date,
                dt.date,
                f"{prefix}.effective_date",
                observations,
                key,
            ),
            source_anchor=project_anchor(
                trigger.source_anchor, prefix=f"{prefix}.source_anchor", key=key
            ),
            activation_rule=project_activation(
                trigger.activation_rule,
                prefix=f"{prefix}.activation_rule",
                key=key,
            ),
            rule_id=_copy_exact_scalar(
                trigger.rule_id, str, f"{prefix}.rule_id", observations, key
            ),
        )

    def project_source(
        value: FiSourceWitnessProjection,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressSource | None:
        source = _copy_exact_scalar(
            value, FiSourceWitnessProjection, prefix, observations, key
        )
        if source is None:
            return None
        projection_residuals = project_residuals(
            source.residuals, prefix=f"{prefix}.residuals", key=key
        )
        source_statute = _copy_exact_scalar(
            source.source_statute, str, f"{prefix}.source_statute", observations, key
        )
        if source.record is None:
            return FinlandActualEnactedFixedDateIngressSource(
                source_statute=source_statute,
                projection_residuals=projection_residuals,
                record_leaf_hash=None,
                record_residuals=None,
                jurisdiction=None,
                keeper=None,
                logical_kind=None,
                logical_key=None,
                work_id=None,
                source_role=None,
                extraction_profile=None,
                locator_jurisdiction=None,
                artifact_kind=None,
                source_id=None,
                locator_quote_hash=None,
                media_type=None,
                availability=None,
                locator_scheme=None,
                locator_value=None,
                selected_lane=None,
                selected_locator=None,
            )
        record = _copy_exact_scalar(
            source.record,
            SourceWitnessRecord,
            f"{prefix}.record",
            observations,
            key,
        )
        if record is None:
            return FinlandActualEnactedFixedDateIngressSource(
                source_statute=source_statute,
                projection_residuals=projection_residuals,
                record_leaf_hash=None,
                record_residuals=None,
                jurisdiction=None,
                keeper=None,
                logical_kind=None,
                logical_key=None,
                work_id=None,
                source_role=None,
                extraction_profile=None,
                locator_jurisdiction=None,
                artifact_kind=None,
                source_id=None,
                locator_quote_hash=None,
                media_type=None,
                availability=None,
                locator_scheme=None,
                locator_value=None,
                selected_lane=None,
                selected_locator=None,
            )
        source_record = _copy_exact_scalar(
            record.source_record,
            SourceRecord,
            f"{prefix}.record.source_record",
            observations,
            key,
        )
        unit = _copy_exact_scalar(
            record.source_unit,
            SourceUnit,
            f"{prefix}.record.source_unit",
            observations,
            key,
        )
        manifestation = _copy_exact_scalar(
            record.manifestation,
            SourceManifestation,
            f"{prefix}.record.manifestation",
            observations,
            key,
        )
        lane = _copy_exact_scalar(
            record.lane_selection,
            SourceLaneSelectionEvidence,
            f"{prefix}.record.lane_selection",
            observations,
            key,
        )
        source_locator = (
            _copy_exact_scalar(
                unit.source_locator,
                SourceLocatorRef,
                f"{prefix}.record.source_unit.source_locator",
                observations,
                key,
            )
            if unit is not None
            else None
        )
        manifestation_locator = (
            _copy_exact_scalar(
                manifestation.locator,
                Locator,
                f"{prefix}.record.manifestation.locator",
                observations,
                key,
            )
            if manifestation is not None
            else None
        )
        return FinlandActualEnactedFixedDateIngressSource(
            source_statute=source_statute,
            projection_residuals=projection_residuals,
            record_leaf_hash=_copy_exact_scalar(
                record.record_leaf_hash,
                str,
                f"{prefix}.record.record_leaf_hash",
                observations,
                key,
            ),
            record_residuals=project_residuals(
                record.residuals, prefix=f"{prefix}.record.residuals", key=key
            ),
            jurisdiction=(
                _copy_exact_scalar(
                    source_record.jurisdiction,
                    str,
                    f"{prefix}.record.source_record.jurisdiction",
                    observations,
                    key,
                )
                if source_record is not None
                else None
            ),
            keeper=(
                _copy_exact_scalar(
                    source_record.keeper,
                    str,
                    f"{prefix}.record.source_record.keeper",
                    observations,
                    key,
                )
                if source_record is not None
                else None
            ),
            logical_kind=(
                _copy_exact_scalar(
                    source_record.logical_kind,
                    LogicalKind,
                    f"{prefix}.record.source_record.logical_kind",
                    observations,
                    key,
                )
                if source_record is not None
                else None
            ),
            logical_key=(
                _copy_exact_scalar(
                    source_record.logical_key,
                    str,
                    f"{prefix}.record.source_record.logical_key",
                    observations,
                    key,
                )
                if source_record is not None
                else None
            ),
            work_id=(
                _copy_exact_scalar(
                    unit.work_id,
                    str,
                    f"{prefix}.record.source_unit.work_id",
                    observations,
                    key,
                )
                if unit is not None
                else None
            ),
            source_role=(
                _copy_exact_scalar(
                    unit.source_role,
                    SourceRole,
                    f"{prefix}.record.source_unit.source_role",
                    observations,
                    key,
                )
                if unit is not None
                else None
            ),
            extraction_profile=(
                _copy_exact_scalar(
                    unit.extraction_profile,
                    str,
                    f"{prefix}.record.source_unit.extraction_profile",
                    observations,
                    key,
                )
                if unit is not None
                else None
            ),
            locator_jurisdiction=(
                _copy_exact_scalar(
                    source_locator.jurisdiction,
                    str,
                    f"{prefix}.record.source_unit.source_locator.jurisdiction",
                    observations,
                    key,
                )
                if source_locator is not None
                else None
            ),
            artifact_kind=(
                _copy_exact_scalar(
                    source_locator.artifact_kind,
                    str,
                    f"{prefix}.record.source_unit.source_locator.artifact_kind",
                    observations,
                    key,
                )
                if source_locator is not None
                else None
            ),
            source_id=(
                _copy_exact_scalar(
                    source_locator.source_id,
                    str,
                    f"{prefix}.record.source_unit.source_locator.source_id",
                    observations,
                    key,
                )
                if source_locator is not None
                else None
            ),
            locator_quote_hash=(
                _copy_exact_scalar(
                    source_locator.quote_hash,
                    str,
                    f"{prefix}.record.source_unit.source_locator.quote_hash",
                    observations,
                    key,
                )
                if source_locator is not None
                else None
            ),
            media_type=(
                _copy_exact_scalar(
                    manifestation.media_type,
                    str,
                    f"{prefix}.record.manifestation.media_type",
                    observations,
                    key,
                )
                if manifestation is not None
                else None
            ),
            availability=(
                _copy_exact_scalar(
                    manifestation.availability,
                    Availability,
                    f"{prefix}.record.manifestation.availability",
                    observations,
                    key,
                )
                if manifestation is not None
                else None
            ),
            locator_scheme=(
                _copy_exact_scalar(
                    manifestation_locator.scheme,
                    str,
                    f"{prefix}.record.manifestation.locator.scheme",
                    observations,
                    key,
                )
                if manifestation_locator is not None
                else None
            ),
            locator_value=(
                _copy_exact_scalar(
                    manifestation_locator.value,
                    str,
                    f"{prefix}.record.manifestation.locator.value",
                    observations,
                    key,
                )
                if manifestation_locator is not None
                else None
            ),
            selected_lane=(
                _copy_exact_scalar(
                    lane.selected_lane,
                    str,
                    f"{prefix}.record.lane_selection.selected_lane",
                    observations,
                    key,
                )
                if lane is not None
                else None
            ),
            selected_locator=(
                _copy_exact_scalar(
                    lane.selected_locator,
                    str,
                    f"{prefix}.record.lane_selection.selected_locator",
                    observations,
                    key,
                )
                if lane is not None
                else None
            ),
        )

    def project_qualification(
        value: FixedEntryIntoForceQualification,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressQualification | None:
        qualification = _copy_exact_scalar(
            value, FixedEntryIntoForceQualification, prefix, observations, key
        )
        if qualification is None:
            return None
        authority = (
            project_authority(
                qualification.authority, prefix=f"{prefix}.authority", key=key
            )
            if qualification.authority is not None
            else None
        )
        trigger = (
            project_trigger(
                qualification.cross_source_commencement_trigger,
                prefix=f"{prefix}.cross_source_commencement_trigger",
                key=key,
            )
            if qualification.cross_source_commencement_trigger is not None
            else None
        )
        cross_act_change = (
            _copy_exact_scalar(
                qualification.cross_act_commencement_change,
                CrossActCommencementChange,
                f"{prefix}.cross_act_commencement_change",
                observations,
                key,
            )
            if qualification.cross_act_commencement_change is not None
            else None
        )
        cross_act_residual_value = (
            _copy_exact_scalar(
                qualification.cross_act_commencement_residual,
                CrossActCommencementResidual,
                f"{prefix}.cross_act_commencement_residual",
                observations,
                key,
            )
            if qualification.cross_act_commencement_residual is not None
            else None
        )
        cross_act_residual = (
            FinlandActualEnactedFixedDateIngressCrossActResidual(
                source_ref=_copy_exact_scalar(
                    cross_act_residual_value.source_ref,
                    str,
                    f"{prefix}.cross_act_commencement_residual.source_ref",
                    observations,
                    key,
                ),
                reason_code=_copy_exact_scalar(
                    cross_act_residual_value.reason_code,
                    str,
                    f"{prefix}.cross_act_commencement_residual.reason_code",
                    observations,
                    key,
                ),
                source_locator=_copy_exact_scalar(
                    cross_act_residual_value.source_locator,
                    str,
                    f"{prefix}.cross_act_commencement_residual.source_locator",
                    observations,
                    key,
                ),
            )
            if cross_act_residual_value is not None
            else None
        )
        return FinlandActualEnactedFixedDateIngressQualification(
            qualification_status=_copy_exact_scalar(
                qualification.qualification_status,
                FixedEntryIntoForceQualificationStatus,
                f"{prefix}.qualification_status",
                observations,
                key,
            ),
            reason_code=_copy_exact_scalar(
                qualification.reason_code,
                str,
                f"{prefix}.reason_code",
                observations,
                key,
            ),
            authority=authority,
            cross_source_trigger=trigger,
            cross_act_change_present=cross_act_change is not None,
            cross_act_residual=cross_act_residual,
        )

    def project_temporal(
        value: AmendmentTemporalAuthority,
        *,
        prefix: str,
        key: tuple[str | None, str | None],
    ) -> FinlandActualEnactedFixedDateIngressTemporal | None:
        temporal = _copy_exact_scalar(
            value, AmendmentTemporalAuthority, prefix, observations, key
        )
        if temporal is None:
            return None
        return FinlandActualEnactedFixedDateIngressTemporal(
            effective_date=(
                _copy_exact_scalar(
                    temporal.effective_date,
                    dt.date,
                    f"{prefix}.effective_date",
                    observations,
                    key,
                )
                if temporal.effective_date is not None
                else None
            ),
            expiry_date=(
                _copy_exact_scalar(
                    temporal.expiry_date,
                    dt.date,
                    f"{prefix}.expiry_date",
                    observations,
                    key,
                )
                if temporal.expiry_date is not None
                else None
            ),
            issue_date=(
                _copy_exact_scalar(
                    temporal.issue_date,
                    dt.date,
                    f"{prefix}.issue_date",
                    observations,
                    key,
                )
                if temporal.issue_date is not None
                else None
            ),
            effective_step=_copy_exact_scalar(
                temporal.effective_step,
                str,
                f"{prefix}.effective_step",
                observations,
                key,
            ),
            primary_activation_rule=project_activation(
                temporal.primary_activation_rule,
                prefix=f"{prefix}.primary_activation_rule",
                key=key,
            ),
            typed_contingent=_copy_exact_scalar(
                temporal.typed_contingent,
                bool,
                f"{prefix}.typed_contingent",
                observations,
                key,
            ),
            fixed_authority=(
                project_authority(
                    temporal.fixed_entry_into_force_authority,
                    prefix=f"{prefix}.fixed_entry_into_force_authority",
                    key=key,
                )
                if temporal.fixed_entry_into_force_authority is not None
                else None
            ),
            cross_source_trigger=(
                project_trigger(
                    temporal.cross_source_commencement_trigger,
                    prefix=f"{prefix}.cross_source_commencement_trigger",
                    key=key,
                )
                if temporal.cross_source_commencement_trigger is not None
                else None
            ),
        )

    checked = plan_input.checked_handoff
    account = _copy_exact_scalar(
        checked.account,
        FinlandCompiledExactSectionReplaceAccount,
        "checked_handoff.account",
        observations,
    )
    agreement = _copy_exact_scalar(
        checked.agreement,
        FinlandCompiledExactSectionReplaceVerificationAgreement,
        "checked_handoff.agreement",
        observations,
    )
    source_population = (
        _copy_exact_scalar(
            account.source_population,
            FinlandAmendmentMemberEffectPopulation,
            "checked_handoff.account.source_population",
            observations,
        )
        if account is not None
        else None
    )
    coverage = (
        _copy_exact_scalar(
            account.coverage,
            FinlandCompiledOccurrenceCoverage,
            "checked_handoff.account.coverage",
            observations,
        )
        if account is not None
        else None
    )
    account_binding = FinlandActualEnactedFixedDateIngressBindingValues(
        checked_population_root=(
            _copy_exact_scalar(
                source_population.population_root,
                str,
                "checked_handoff.account.source_population.population_root",
                observations,
            )
            if source_population is not None
            else None
        ),
        successful_population_root=(
            _copy_exact_scalar(
                account.successful_population_root,
                str,
                "checked_handoff.account.successful_population_root",
                observations,
            )
            if account is not None
            else None
        ),
        account_root=(
            _copy_exact_scalar(
                account.account_root,
                str,
                "checked_handoff.account.account_root",
                observations,
            )
            if account is not None
            else None
        ),
        input_member_total=(
            _copy_exact_scalar(
                coverage.input_member_total,
                int,
                "checked_handoff.account.coverage.input_member_total",
                observations,
            )
            if coverage is not None
            else None
        ),
        positive_terminal_total=(
            _copy_exact_scalar(
                coverage.positive_terminal_total,
                int,
                "checked_handoff.account.coverage.positive_terminal_total",
                observations,
            )
            if coverage is not None
            else None
        ),
        non_positive_terminal_total=(
            _copy_exact_scalar(
                coverage.non_positive_terminal_total,
                int,
                "checked_handoff.account.coverage.non_positive_terminal_total",
                observations,
            )
            if coverage is not None
            else None
        ),
        upstream_residual_terminal_total=(
            _copy_exact_scalar(
                coverage.upstream_residual_terminal_total,
                int,
                "checked_handoff.account.coverage.upstream_residual_terminal_total",
                observations,
            )
            if coverage is not None
            else None
        ),
    )
    agreement_binding = FinlandActualEnactedFixedDateIngressBindingValues(
        checked_population_root=(
            _copy_exact_scalar(
                agreement.checked_population_root,
                str,
                "checked_handoff.agreement.checked_population_root",
                observations,
            )
            if agreement is not None
            else None
        ),
        successful_population_root=(
            _copy_exact_scalar(
                agreement.successful_population_root,
                str,
                "checked_handoff.agreement.successful_population_root",
                observations,
            )
            if agreement is not None
            else None
        ),
        account_root=(
            _copy_exact_scalar(
                agreement.account_root,
                str,
                "checked_handoff.agreement.account_root",
                observations,
            )
            if agreement is not None
            else None
        ),
        input_member_total=(
            _copy_exact_scalar(
                agreement.input_member_total,
                int,
                "checked_handoff.agreement.input_member_total",
                observations,
            )
            if agreement is not None
            else None
        ),
        positive_terminal_total=(
            _copy_exact_scalar(
                agreement.positive_terminal_total,
                int,
                "checked_handoff.agreement.positive_terminal_total",
                observations,
            )
            if agreement is not None
            else None
        ),
        non_positive_terminal_total=(
            _copy_exact_scalar(
                agreement.non_positive_terminal_total,
                int,
                "checked_handoff.agreement.non_positive_terminal_total",
                observations,
            )
            if agreement is not None
            else None
        ),
        upstream_residual_terminal_total=(
            _copy_exact_scalar(
                agreement.upstream_residual_terminal_total,
                int,
                "checked_handoff.agreement.upstream_residual_terminal_total",
                observations,
            )
            if agreement is not None
            else None
        ),
    )
    agreement_occurrence_values = (
        _copy_exact_scalar(
            agreement.occurrence_ids,
            tuple,
            "checked_handoff.agreement.occurrence_ids",
            observations,
        )
        if agreement is not None
        else None
    )
    agreement_occurrence_ids: list[str] = []
    if agreement_occurrence_values is not None:
        for value in agreement_occurrence_values:
            exact = _copy_exact_scalar(
                value,
                str,
                "checked_handoff.agreement.occurrence_ids[*]",
                observations,
            )
            if exact is not None:
                agreement_occurrence_ids.append(exact)
    agreement_action_values = (
        _copy_exact_scalar(
            agreement.replace_action_roots,
            tuple,
            "checked_handoff.agreement.replace_action_roots",
            observations,
        )
        if agreement is not None
        else None
    )
    agreement_action_roots: list[str] = []
    if agreement_action_values is not None:
        for value in agreement_action_values:
            exact = _copy_exact_scalar(
                value,
                str,
                "checked_handoff.agreement.replace_action_roots[*]",
                observations,
            )
            if exact is not None:
                agreement_action_roots.append(exact)

    positives: list[FinlandActualEnactedFixedDateIngressPositive] = []
    non_positives: list[FinlandActualEnactedFixedDateIngressNonPositive] = []
    member_values = (
        _copy_exact_scalar(
            account.member_terminals,
            tuple,
            "checked_handoff.account.member_terminals",
            observations,
        )
        if account is not None
        else None
    )
    if member_values is not None:
        for terminal in member_values:
            if type(terminal) is CompiledExactSectionReplace:
                source_relation = _copy_exact_scalar(
                    terminal.source_relation,
                    FinlandCompiledMemberSourceRelation,
                    "checked_handoff.account.member_terminals[*].source_relation",
                    observations,
                )
                occurrence = _copy_exact_scalar(
                    terminal.occurrence,
                    FinlandCompiledExactSectionReplaceOccurrence,
                    "checked_handoff.account.member_terminals[*].occurrence",
                    observations,
                )
                occurrence_id = (
                    _copy_exact_scalar(
                        occurrence.occurrence_id,
                        str,
                        "checked_handoff.account.member_terminals[*].occurrence.occurrence_id",
                        observations,
                    )
                    if occurrence is not None
                    else None
                )
                construction = (
                    _copy_exact_scalar(
                        occurrence.construction,
                        FinlandCompiledExactSectionReplaceConstruction,
                        "checked_handoff.account.member_terminals[*].occurrence.construction",
                        observations,
                    )
                    if occurrence is not None
                    else None
                )
                replace_action_root = (
                    _copy_exact_scalar(
                        construction.replace_action_root,
                        str,
                        "checked_handoff.account.member_terminals[*].occurrence.construction.replace_action_root",
                        observations,
                    )
                    if construction is not None
                    else None
                )
                key = (occurrence_id, replace_action_root)
                source = (
                    _copy_exact_scalar(
                        occurrence.source,
                        FinlandCompiledExactSectionReplaceSource,
                        "checked_handoff.account.member_terminals[*].occurrence.source",
                        observations,
                        key,
                    )
                    if occurrence is not None
                    else None
                )
                request = (
                    _copy_exact_scalar(
                        source.request,
                        FinlandSourceFormulaOccurrenceRequest,
                        "checked_handoff.account.member_terminals[*].occurrence.source.request",
                        observations,
                        key,
                    )
                    if source is not None
                    else None
                )
                formula_account = (
                    _copy_exact_scalar(
                        source.formula_account,
                        FinlandSourceFormulaOccurrenceAccount,
                        "checked_handoff.account.member_terminals[*].occurrence.source.formula_account",
                        observations,
                        key,
                    )
                    if source is not None
                    else None
                )
                profile = (
                    _copy_exact_scalar(
                        request.profile,
                        FinlandSourceFormulaOccurrenceProfile,
                        "checked_handoff.account.member_terminals[*].occurrence.source.request.profile",
                        observations,
                        key,
                    )
                    if request is not None
                    else None
                )
                target = (
                    _copy_exact_scalar(
                        construction.target,
                        NodeTarget,
                        "checked_handoff.account.member_terminals[*].occurrence.construction.target",
                        observations,
                        key,
                    )
                    if construction is not None
                    else None
                )
                address = (
                    _copy_exact_scalar(
                        target.address,
                        LegalAddress,
                        "checked_handoff.account.member_terminals[*].occurrence.construction.target.address",
                        observations,
                        key,
                    )
                    if target is not None
                    else None
                )
                address_copy: LegalAddress | None = None
                if address is not None:
                    path_value = _copy_exact_scalar(
                        address.path,
                        tuple,
                        "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.path",
                        observations,
                        key,
                    )
                    path: list[tuple[str, str]] = []
                    if path_value is not None:
                        for segment in path_value:
                            exact_segment = _copy_exact_scalar(
                                segment,
                                tuple,
                                "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.path[*]",
                                observations,
                                key,
                            )
                            if exact_segment is None or len(exact_segment) != 2:
                                observations.append(
                                    FinlandActualEnactedFixedDateIngressSpeciesObservation(
                                        field_path="checked_handoff.account.member_terminals[*].occurrence.construction.target.address.path[*].arity",
                                        occurrence_id=key[0],
                                        replace_action_root=key[1],
                                    )
                                )
                                continue
                            kind = _copy_exact_scalar(
                                exact_segment[0],
                                str,
                                "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.path[*].kind",
                                observations,
                                key,
                            )
                            label = _copy_exact_scalar(
                                exact_segment[1],
                                str,
                                "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.path[*].label",
                                observations,
                                key,
                            )
                            if kind is not None and label is not None:
                                path.append((kind, label))
                    ordinal_values = _copy_exact_scalar(
                        address.ordinals,
                        tuple,
                        "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.ordinals",
                        observations,
                        key,
                    )
                    ordinals: list[tuple[int, int]] = []
                    if ordinal_values is not None:
                        for pair in ordinal_values:
                            exact_pair = _copy_exact_scalar(
                                pair,
                                tuple,
                                "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.ordinals[*]",
                                observations,
                                key,
                            )
                            if exact_pair is None or len(exact_pair) != 2:
                                observations.append(
                                    FinlandActualEnactedFixedDateIngressSpeciesObservation(
                                        field_path="checked_handoff.account.member_terminals[*].occurrence.construction.target.address.ordinals[*].arity",
                                        occurrence_id=key[0],
                                        replace_action_root=key[1],
                                    )
                                )
                                continue
                            index = _copy_exact_scalar(
                                exact_pair[0],
                                int,
                                "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.ordinals[*].index",
                                observations,
                                key,
                            )
                            ordinal = _copy_exact_scalar(
                                exact_pair[1],
                                int,
                                "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.ordinals[*].ordinal",
                                observations,
                                key,
                            )
                            if index is not None and ordinal is not None:
                                ordinals.append((index, ordinal))
                    special = (
                        _copy_exact_scalar(
                            address.special,
                            FacetKind,
                            "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.special",
                            observations,
                            key,
                        )
                        if address.special is not None
                        else None
                    )
                    root = (
                        _copy_exact_scalar(
                            address.root,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.construction.target.address.root",
                            observations,
                            key,
                        )
                        if address.root is not None
                        else None
                    )
                    if path_value is not None and len(path) == len(path_value):
                        try:
                            address_copy = LegalAddress(
                                path=tuple(path),
                                special=special,
                                ordinals=tuple(ordinals),
                                root=root,
                            )
                        except (TypeError, ValueError):
                            observations.append(
                                FinlandActualEnactedFixedDateIngressSpeciesObservation(
                                    field_path="checked_handoff.account.member_terminals[*].occurrence.construction.target.address",
                                    occurrence_id=key[0],
                                    replace_action_root=key[1],
                                )
                            )
                occurrence_profile = (
                    FinlandActualEnactedFixedDateIngressOccurrenceProfile(
                        extraction_profile_id=_copy_exact_scalar(
                            profile.extraction_profile_id,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.extraction_profile_id",
                            observations,
                            key,
                        ),
                        construction_family=_copy_exact_scalar(
                            profile.construction_family,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.construction_family",
                            observations,
                            key,
                        ),
                        occurrence_discriminator=_copy_exact_scalar(
                            profile.occurrence_discriminator,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.occurrence_discriminator",
                            observations,
                            key,
                        ),
                        expected_selection_rule_id=_copy_exact_scalar(
                            profile.expected_selection_rule_id,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.expected_selection_rule_id",
                            observations,
                            key,
                        ),
                        expected_logical_kind=_copy_exact_scalar(
                            profile.expected_logical_kind,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.expected_logical_kind",
                            observations,
                            key,
                        ),
                        expected_source_role=_copy_exact_scalar(
                            profile.expected_source_role,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.expected_source_role",
                            observations,
                            key,
                        ),
                        expected_artifact_kind=_copy_exact_scalar(
                            profile.expected_artifact_kind,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.expected_artifact_kind",
                            observations,
                            key,
                        ),
                        expected_media_type=_copy_exact_scalar(
                            profile.expected_media_type,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.expected_media_type",
                            observations,
                            key,
                        ),
                        source_artifact_id=_copy_exact_scalar(
                            profile.source_artifact_id,
                            str,
                            "checked_handoff.account.member_terminals[*].occurrence.source.request.profile.source_artifact_id",
                            observations,
                            key,
                        ),
                    )
                    if profile is not None
                    else None
                )
                positives.append(
                    FinlandActualEnactedFixedDateIngressPositive(
                        occurrence_id=occurrence_id,
                        replace_action_root=replace_action_root,
                        affecting_work_id=(
                            _copy_exact_scalar(
                                request.affecting_work_id,
                                str,
                                "checked_handoff.account.member_terminals[*].occurrence.source.request.affecting_work_id",
                                observations,
                                key,
                            )
                            if request is not None
                            else None
                        ),
                        affected_work_id=(
                            _copy_exact_scalar(
                                construction.affected_work_id,
                                str,
                                "checked_handoff.account.member_terminals[*].occurrence.construction.affected_work_id",
                                observations,
                                key,
                            )
                            if construction is not None
                            else None
                        ),
                        address=address_copy,
                        source_member_order=(
                            _copy_exact_scalar(
                                source_relation.source_order,
                                int,
                                "checked_handoff.account.member_terminals[*].source_relation.source_order",
                                observations,
                                key,
                            )
                            if source_relation is not None
                            else None
                        ),
                        w2a_source_evidence_root=(
                            _copy_exact_scalar(
                                formula_account.source_witness_record_leaf_hash,
                                str,
                                "checked_handoff.account.member_terminals[*].occurrence.source.formula_account.source_witness_record_leaf_hash",
                                observations,
                                key,
                            )
                            if formula_account is not None
                            and formula_account.source_witness_record_leaf_hash is not None
                            else None
                        ),
                        occurrence_profile=occurrence_profile,
                    )
                )
            elif type(terminal) is NonPositiveMember:
                source_relation = _copy_exact_scalar(
                    terminal.source_relation,
                    FinlandCompiledMemberSourceRelation,
                    "checked_handoff.account.member_terminals[*].source_relation",
                    observations,
                )
                member_effect = (
                    _copy_exact_scalar(
                        source_relation.member_effect,
                        FinlandAmendmentMemberEffect,
                        "checked_handoff.account.member_terminals[*].source_relation.member_effect",
                        observations,
                    )
                    if source_relation is not None
                    else None
                )
                non_positives.append(
                    FinlandActualEnactedFixedDateIngressNonPositive(
                        effect_root=(
                            _copy_exact_scalar(
                                member_effect.effect_root,
                                str,
                                "checked_handoff.account.member_terminals[*].source_relation.member_effect.effect_root",
                                observations,
                            )
                            if member_effect is not None
                            else None
                        ),
                        source_member_order=(
                            _copy_exact_scalar(
                                source_relation.source_order,
                                int,
                                "checked_handoff.account.member_terminals[*].source_relation.source_order",
                                observations,
                            )
                            if source_relation is not None
                            else None
                        ),
                        disposition=_copy_exact_scalar(
                            terminal.disposition,
                            FinlandAmendmentMemberDisposition,
                            "checked_handoff.account.member_terminals[*].disposition",
                            observations,
                        ),
                    )
                )
            else:
                observations.append(
                    FinlandActualEnactedFixedDateIngressSpeciesObservation(
                        field_path="checked_handoff.account.member_terminals[*]",
                        occurrence_id=None,
                        replace_action_root=None,
                    )
                )

    upstream_values = (
        _copy_exact_scalar(
            account.upstream_residuals,
            tuple,
            "checked_handoff.account.upstream_residuals",
            observations,
        )
        if account is not None
        else None
    )
    upstream_residual_ids: list[str] = []
    if upstream_values is not None:
        for residual in upstream_values:
            exact = _copy_exact_scalar(
                residual,
                ConservedUpstreamResidual,
                "checked_handoff.account.upstream_residuals[*]",
                observations,
            )
            if exact is not None:
                residual_id = _copy_exact_scalar(
                    exact.residual_id,
                    str,
                    "checked_handoff.account.upstream_residuals[*].residual_id",
                    observations,
                )
                if residual_id is not None:
                    upstream_residual_ids.append(residual_id)

    population = _copy_exact_scalar(
        plan_input.date_facts,
        FinlandActualEnactedFixedDateFactPopulation,
        "date_facts",
        observations,
    )
    fact_values = (
        _copy_exact_scalar(
            population.facts, tuple, "date_facts.facts", observations
        )
        if population is not None
        else None
    )
    facts: list[FinlandActualEnactedFixedDateIngressFact] = []
    if fact_values is not None:
        for value in fact_values:
            fact = _copy_exact_scalar(
                value,
                FinlandActualEnactedFixedDateFactInput,
                "date_facts.facts[*]",
                observations,
            )
            if fact is None:
                continue
            occurrence_id = _copy_exact_scalar(
                fact.occurrence_id,
                str,
                "date_facts.facts[*].occurrence_id",
                observations,
            )
            replace_action_root = _copy_exact_scalar(
                fact.replace_action_root,
                str,
                "date_facts.facts[*].replace_action_root",
                observations,
            )
            key = (occurrence_id, replace_action_root)
            facts.append(
                FinlandActualEnactedFixedDateIngressFact(
                    occurrence_id=occurrence_id,
                    replace_action_root=replace_action_root,
                    source_witness=(
                        project_source(
                            fact.source_witness,
                            prefix="date_facts.facts[*].source_witness",
                            key=key,
                        )
                        if fact.source_witness is not None
                        else None
                    ),
                    qualification=(
                        project_qualification(
                            fact.qualification,
                            prefix="date_facts.facts[*].qualification",
                            key=key,
                        )
                        if fact.qualification is not None
                        else None
                    ),
                    temporal_authority=(
                        project_temporal(
                            fact.temporal_authority,
                            prefix="date_facts.facts[*].temporal_authority",
                            key=key,
                        )
                        if fact.temporal_authority is not None
                        else None
                    ),
                )
            )

    profile_value = _copy_exact_scalar(
        plan_input.profile,
        FinlandActualEnactedFixedDatePlanProfile,
        "profile",
        observations,
    )
    source_profile = (
        profile_value
        if profile_value is not None
        else FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
    )
    profile_values = (
        _copy_exact_scalar(
            source_profile.profile_id, str, "profile.profile_id", observations
        ),
        _copy_exact_scalar(
            source_profile.jurisdiction, str, "profile.jurisdiction", observations
        ),
        _copy_exact_scalar(
            source_profile.source_lane, str, "profile.source_lane", observations
        ),
        _copy_exact_scalar(
            source_profile.logical_kind, str, "profile.logical_kind", observations
        ),
        _copy_exact_scalar(
            source_profile.source_role, str, "profile.source_role", observations
        ),
        _copy_exact_scalar(
            source_profile.artifact_kind, str, "profile.artifact_kind", observations
        ),
        _copy_exact_scalar(
            source_profile.media_type, str, "profile.media_type", observations
        ),
        _copy_exact_scalar(
            source_profile.source_extraction_profile_id,
            str,
            "profile.source_extraction_profile_id",
            observations,
        ),
        _copy_exact_scalar(
            source_profile.source_construction_family,
            str,
            "profile.source_construction_family",
            observations,
        ),
        _copy_exact_scalar(
            source_profile.source_occurrence_discriminator,
            str,
            "profile.source_occurrence_discriminator",
            observations,
        ),
        _copy_exact_scalar(
            source_profile.source_selection_rule_id,
            str,
            "profile.source_selection_rule_id",
            observations,
        ),
        _copy_exact_scalar(
            source_profile.source_witness_extraction_profile,
            str,
            "profile.source_witness_extraction_profile",
            observations,
        ),
    )
    defaults = FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_PROFILE
    projected_profile = FinlandActualEnactedFixedDateIngressProfile(
        profile_id=(
            profile_values[0]
            if profile_values[0] is not None
            else defaults.profile_id
        ),
        jurisdiction=(
            profile_values[1]
            if profile_values[1] is not None
            else defaults.jurisdiction
        ),
        source_lane=(
            profile_values[2]
            if profile_values[2] is not None
            else defaults.source_lane
        ),
        logical_kind=(
            profile_values[3]
            if profile_values[3] is not None
            else defaults.logical_kind
        ),
        source_role=(
            profile_values[4]
            if profile_values[4] is not None
            else defaults.source_role
        ),
        artifact_kind=(
            profile_values[5]
            if profile_values[5] is not None
            else defaults.artifact_kind
        ),
        media_type=(
            profile_values[6]
            if profile_values[6] is not None
            else defaults.media_type
        ),
        source_extraction_profile_id=(
            profile_values[7]
            if profile_values[7] is not None
            else defaults.source_extraction_profile_id
        ),
        source_construction_family=(
            profile_values[8]
            if profile_values[8] is not None
            else defaults.source_construction_family
        ),
        source_occurrence_discriminator=(
            profile_values[9]
            if profile_values[9] is not None
            else defaults.source_occurrence_discriminator
        ),
        source_selection_rule_id=(
            profile_values[10]
            if profile_values[10] is not None
            else defaults.source_selection_rule_id
        ),
        source_witness_extraction_profile=(
            profile_values[11]
            if profile_values[11] is not None
            else defaults.source_witness_extraction_profile
        ),
    )
    policy_value = _copy_exact_scalar(
        plan_input.policy, BranchContext, "policy", observations
    )
    source_policy = policy_value if policy_value is not None else DEFAULT_ENACTED_CONTEXT
    projected_policy = FinlandActualEnactedFixedDateIngressPolicy(
        authority_layer=_copy_exact_scalar(
            source_policy.authority_layer,
            str,
            "policy.authority_layer",
            observations,
        ),
        legal_status=_copy_exact_scalar(
            source_policy.legal_status, str, "policy.legal_status", observations
        ),
        branch_id=_copy_exact_scalar(
            source_policy.branch_id, str, "policy.branch_id", observations
        ),
        scenario_id=_copy_exact_scalar(
            source_policy.scenario_id, str, "policy.scenario_id", observations
        ),
    )
    law_wide_effective_date = (
        _copy_exact_scalar(
            plan_input.law_wide_effective_date,
            dt.date,
            "law_wide_effective_date",
            observations,
        )
        if plan_input.law_wide_effective_date is not None
        else None
    )
    claimed_population_root = (
        _copy_exact_scalar(
            population.claimed_population_root,
            str,
            "date_facts.claimed_population_root",
            observations,
        )
        if population is not None
        else None
    )
    return FinlandActualEnactedFixedDateIngress(
        account_binding=account_binding,
        agreement_binding=agreement_binding,
        agreement_occurrence_ids=(
            tuple(agreement_occurrence_ids)
            if agreement_occurrence_values is not None
            else None
        ),
        agreement_action_roots=(
            tuple(agreement_action_roots)
            if agreement_action_values is not None
            else None
        ),
        positives=tuple(positives),
        non_positives=tuple(non_positives),
        upstream_residual_ids=(
            tuple(upstream_residual_ids) if upstream_values is not None else None
        ),
        facts=tuple(facts),
        claimed_fact_population_root=claimed_population_root,
        law_wide_effective_date=law_wide_effective_date,
        profile=projected_profile,
        policy=projected_policy,
        species_observations=tuple(observations),
    )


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
    write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion
    source_member_order: int
    w2a_source_evidence_root: str | None

    def __post_init__(self) -> None:
        _require_root(self.occurrence_id, "closed occurrence id")
        _require_root(self.replace_action_root, "closed action root")
        _require_text(self.affecting_work_id, "closed affecting work", 80)
        _require_text(self.affected_work_id, "closed affected work", 80)
        if type(self.write_region) is not FinlandActualEnactedFixedDateWholeSectionWriteRegion:
            raise TypeError("closed write region must be exactly the whole-section type")
        if type(self.source_member_order) is not int or self.source_member_order < 0:
            raise ValueError("closed source-member order must be non-negative")
        if self.w2a_source_evidence_root is not None:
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
    fixed_date_relation_root: str

    def __post_init__(self) -> None:
        if type(self.subject) is not FinlandActualEnactedFixedDateOccurrenceSubject:
            raise TypeError("included occurrence requires an exact nominal subject")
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
        "write_region": _address_projection(subject.write_region.address),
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
        has_population_species_receipt = any(
            residual.reason_code
            is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
            for residual in self.residuals
        )
        expected_crosswalk_total = (
            self.w2a_binding.input_member_total
            + self.w2a_binding.upstream_residual_terminal_total
        )
        if has_population_species_receipt:
            if len(self.relations) > self.w2a_binding.positive_terminal_total:
                raise ValueError("closed input exceeds the W2A positive denominator")
            if len(self.input_crosswalk) > expected_crosswalk_total:
                raise ValueError("closed input exceeds the W2A input denominator")
        else:
            if len(self.relations) != self.w2a_binding.positive_terminal_total:
                raise ValueError("closed input does not conserve W2A positives")
            if len(self.input_crosswalk) != expected_crosswalk_total:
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


def _ingress_binding(
    values: FinlandActualEnactedFixedDateIngressBindingValues,
) -> FinlandActualEnactedFixedDateW2ABinding | None:
    if (
        values.checked_population_root is None
        or values.successful_population_root is None
        or values.account_root is None
        or values.input_member_total is None
        or values.positive_terminal_total is None
        or values.non_positive_terminal_total is None
        or values.upstream_residual_terminal_total is None
    ):
        return None
    try:
        return FinlandActualEnactedFixedDateW2ABinding(
            checked_population_root=values.checked_population_root,
            successful_population_root=values.successful_population_root,
            account_root=values.account_root,
            input_member_total=values.input_member_total,
            positive_terminal_total=values.positive_terminal_total,
            non_positive_terminal_total=values.non_positive_terminal_total,
            upstream_residual_terminal_total=values.upstream_residual_terminal_total,
        )
    except (TypeError, ValueError):
        return None


def _checked_binding(
    ingress: FinlandActualEnactedFixedDateIngress,
) -> tuple[
    FinlandActualEnactedFixedDateW2ABinding,
    tuple[FinlandActualEnactedFixedDateIngressPositive, ...],
    tuple[FinlandActualEnactedFixedDateInputCrosswalkRow, ...],
    FinlandActualEnactedFixedDateClosureReason | None,
]:
    account_binding = _ingress_binding(ingress.account_binding)
    agreement_binding = _ingress_binding(ingress.agreement_binding)
    binding = agreement_binding or account_binding
    if binding is None:
        raise FinlandActualEnactedFixedDatePlanInvariantError(
            "ingress has no closed W2A denominator"
        )
    global_w2a_species = any(
        observation.occurrence_id is None
        and observation.field_path.startswith("checked_handoff")
        for observation in ingress.species_observations
    )
    crosswalk: list[FinlandActualEnactedFixedDateInputCrosswalkRow] = []
    for positive in ingress.positives:
        subject = _positive_subject(positive)
        if subject is not None:
            crosswalk.append(
                FinlandActualEnactedFixedDateInputCrosswalkRow(
                    input_ref=subject.occurrence_id,
                    owner_kind=FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE,
                    owner_ref=subject.replace_action_root,
                    source_member_order=subject.source_member_order,
                )
            )
    for terminal in ingress.non_positives:
        if (
            terminal.effect_root is not None
            and terminal.source_member_order is not None
            and terminal.disposition is not None
            and account_binding is not None
        ):
            owner_ref = leaf_hash(
                _INPUT_CROSSWALK_DOMAIN + ".non_positive.v1",
                {
                    "account_root": account_binding.account_root,
                    "source_order": terminal.source_member_order,
                    "effect_root": terminal.effect_root,
                    "disposition": terminal.disposition.value,
                },
            )
            crosswalk.append(
                FinlandActualEnactedFixedDateInputCrosswalkRow(
                    input_ref=terminal.effect_root,
                    owner_kind=FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER,
                    owner_ref=owner_ref,
                    source_member_order=terminal.source_member_order,
                )
            )
    for residual_id in ingress.upstream_residual_ids or ():
        crosswalk.append(
            FinlandActualEnactedFixedDateInputCrosswalkRow(
                input_ref=residual_id,
                owner_kind=FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL,
                owner_ref=residual_id,
                source_member_order=None,
            )
        )
    positive_ids = tuple(
        sorted(
            positive.occurrence_id
            for positive in ingress.positives
            if positive.occurrence_id is not None
        )
    )
    action_roots = tuple(
        sorted(
            positive.replace_action_root
            for positive in ingress.positives
            if positive.replace_action_root is not None
        )
    )
    boundary_valid = (
        not global_w2a_species
        and account_binding is not None
        and agreement_binding is not None
        and account_binding == agreement_binding
        and ingress.agreement_occurrence_ids is not None
        and ingress.agreement_action_roots is not None
        and tuple(sorted(ingress.agreement_occurrence_ids)) == positive_ids
        and tuple(sorted(ingress.agreement_action_roots)) == action_roots
        and len(ingress.positives) == binding.positive_terminal_total
        and len(ingress.positives) + len(ingress.non_positives)
        == binding.input_member_total
        and len(ingress.upstream_residual_ids or ())
        == binding.upstream_residual_terminal_total
    )
    binding_reason = (
        FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
        if global_w2a_species
        else None
        if boundary_valid
        else FinlandActualEnactedFixedDateClosureReason.STALE_W2A_BINDING
    )
    return (
        binding,
        tuple(
            sorted(
                ingress.positives,
                key=lambda item: (
                    item.source_member_order if item.source_member_order is not None else 10**9,
                    item.occurrence_id or "",
                    item.replace_action_root or "",
                ),
            )
        ),
        tuple(sorted(crosswalk, key=_crosswalk_sort_key)),
        binding_reason,
    )


def _positive_subject(
    positive: FinlandActualEnactedFixedDateIngressPositive,
) -> FinlandActualEnactedFixedDateOccurrenceSubject | None:
    if (
        positive.occurrence_id is None
        or positive.replace_action_root is None
        or positive.affecting_work_id is None
        or positive.affected_work_id is None
        or positive.address is None
        or positive.source_member_order is None
    ):
        return None
    try:
        write_region = FinlandActualEnactedFixedDateWholeSectionWriteRegion(
            address=positive.address
        )
        return FinlandActualEnactedFixedDateOccurrenceSubject(
            occurrence_id=positive.occurrence_id,
            replace_action_root=positive.replace_action_root,
            affecting_work_id=positive.affecting_work_id,
            affected_work_id=positive.affected_work_id,
            write_region=write_region,
            source_member_order=positive.source_member_order,
            w2a_source_evidence_root=positive.w2a_source_evidence_root,
        )
    except (TypeError, ValueError):
        return None


def _observation(
    reason: FinlandActualEnactedFixedDateClosureReason,
    *witness_refs: str,
) -> FinlandActualEnactedFixedDateRelationObservation:
    return FinlandActualEnactedFixedDateRelationObservation(
        reason_code=reason,
        witness_refs=tuple(ref for ref in witness_refs if ref),
    )


def _source_observations(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    source_witness: FinlandActualEnactedFixedDateIngressSource | None,
    profile_id: str,
    profile_selected: bool,
    authority_source_ref: str | None,
) -> list[FinlandActualEnactedFixedDateRelationObservation]:
    observations: list[FinlandActualEnactedFixedDateRelationObservation] = []
    if source_witness is None:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_PROJECTION_ABSENT,
                subject.occurrence_id,
            )
        ]
    if source_witness.projection_residuals:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED,
                *(
                    residual.residual_id
                    for residual in source_witness.projection_residuals
                    if residual.residual_id is not None
                ),
            )
        )
    if source_witness.record_leaf_hash is None:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_RECORD_ABSENT,
                subject.occurrence_id,
            )
        )
        return observations
    if source_witness.record_residuals:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_WITNESS_BLOCKED,
                *(
                    residual.residual_id
                    for residual in source_witness.record_residuals
                    if residual.residual_id is not None
                ),
            )
        )
    if subject.w2a_source_evidence_root is None:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                subject.occurrence_id,
            )
        )
    elif source_witness.record_leaf_hash != subject.w2a_source_evidence_root:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_EVIDENCE_DISAGREEMENT,
                subject.w2a_source_evidence_root,
                source_witness.record_leaf_hash,
            )
        )
    source_statute = source_witness.source_statute
    selected_locator = (
        f"finlex://sd/{source_statute}/fin/main.xml"
        if source_statute is not None
        else None
    )
    selected_domain = (
        source_witness.jurisdiction == "fi"
        and source_witness.logical_kind is LogicalKind.ACT_XML
        and source_witness.keeper == _FI_SOURCE_LANE
        and source_witness.source_role is SourceRole.AMENDMENT
        and source_witness.extraction_profile == FI_SOURCE_WITNESS_PROJECTION_RULE_ID
        and source_witness.locator_jurisdiction == "fi"
        and source_witness.artifact_kind == "amendment_xml"
        and source_witness.source_id == source_statute
        and source_witness.media_type == "application/xml"
        and source_witness.availability is Availability.AVAILABLE_IN_BUNDLE
        and source_witness.locator_scheme == "farchive"
        and source_witness.locator_value == selected_locator
        and source_witness.selected_lane == _FI_SOURCE_LANE
        and source_witness.selected_locator == selected_locator
    )
    if not selected_domain:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
                source_witness.record_leaf_hash,
            )
        )
    subjects = (
        subject.affecting_work_id,
        source_statute,
        source_witness.logical_key,
        source_witness.work_id,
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
    if not profile_selected:
        observations.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_EXCLUDED,
                profile_id,
            )
        )
    return observations


def _occurrence_profile_observations(
    *,
    positive: FinlandActualEnactedFixedDateIngressPositive,
    profile_selected: bool,
) -> list[FinlandActualEnactedFixedDateRelationObservation]:
    profile = positive.occurrence_profile
    selected = (
        profile is not None
        and profile_selected
        and profile.extraction_profile_id == FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE
        and profile.construction_family == FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY
        and profile.occurrence_discriminator == FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR
        and profile.expected_selection_rule_id == FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID
        and profile.expected_logical_kind == LogicalKind.ACT_XML.value
        and profile.expected_source_role == SourceRole.AMENDMENT.value
        and profile.expected_artifact_kind == "amendment_xml"
        and profile.expected_media_type == "application/xml"
        and profile.source_artifact_id == positive.affecting_work_id
    )
    if selected:
        return []
    return [
        _observation(
            FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_EXCLUDED,
            positive.occurrence_id or "",
        )
    ]


def _qualification_observations(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    qualification: FinlandActualEnactedFixedDateIngressQualification | None,
) -> tuple[
    list[FinlandActualEnactedFixedDateRelationObservation],
    FinlandActualEnactedFixedDateIngressAuthority | None,
    FinlandActualEnactedFixedDateIngressTrigger | None,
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
    status = qualification.qualification_status
    reason = qualification.reason_code or subject.occurrence_id
    if status is FixedEntryIntoForceQualificationStatus.ABSENT:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
                reason,
            )
        ], None, None
    if status in (
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
        FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    ):
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                reason,
            )
        ], None, None
    if status is FixedEntryIntoForceQualificationStatus.UNRESOLVED:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_UNRESOLVED,
                reason,
            )
        ], None, None
    trigger = qualification.cross_source_trigger
    if trigger is not None:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED,
                trigger.rule_id or reason,
            )
        ], None, trigger
    authority = qualification.authority
    if authority is None:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
                reason,
            )
        ], None, None
    anchor = authority.source_anchor
    activation = authority.activation_rule
    if anchor is None or authority.source_ref != anchor.source_artifact_id:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.SOURCE_SUBJECT_DISAGREEMENT,
                authority.source_ref or reason,
                (
                    anchor.source_artifact_id
                    if anchor is not None and anchor.source_artifact_id is not None
                    else reason
                ),
            )
        ], authority, None
    valid = (
        authority.scope is MetaClauseScope.LAW_WIDE
        and authority.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        and authority.effective_date is not None
        and activation is not None
        and activation.kind == "fixed_date"
        and activation.effective_date == authority.effective_date.isoformat()
        and activation.raw_text == authority.clause_text
    )
    if not valid:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                reason,
            )
        ], authority, None
    return [], authority, None


def _temporal_observations(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    temporal: FinlandActualEnactedFixedDateIngressTemporal | None,
    authority: FinlandActualEnactedFixedDateIngressAuthority | None,
    trigger: FinlandActualEnactedFixedDateIngressTrigger | None,
) -> list[FinlandActualEnactedFixedDateRelationObservation]:
    if temporal is None:
        return [] if authority is None else [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_ABSENT,
                subject.occurrence_id,
            )
        ]
    if trigger is not None:
        coherent = (
            temporal.cross_source_trigger == trigger
            and temporal.fixed_authority is None
            and temporal.effective_step == FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP
        )
        return [] if coherent else [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_DISAGREEMENT,
                trigger.rule_id or subject.occurrence_id,
            )
        ]
    if authority is None:
        return []
    temporal_authority = temporal.fixed_authority
    if temporal_authority is None:
        reason = (
            FinlandActualEnactedFixedDateClosureReason.TEMPORAL_FAMILY_EXCLUDED
            if temporal.cross_source_trigger is not None
            else FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_ABSENT
        )
        return [_observation(reason, subject.occurrence_id)]
    coherent = (
        temporal.effective_date == authority.effective_date
        and temporal.effective_step == FI_TYPED_ENTRY_INTO_FORCE_STEP
        and temporal.cross_source_trigger is None
        and temporal_authority == authority
        and temporal.primary_activation_rule == authority.activation_rule
    )
    return [] if coherent else [
        _observation(
            FinlandActualEnactedFixedDateClosureReason.TEMPORAL_AUTHORITY_DISAGREEMENT,
            authority.source_ref or subject.occurrence_id,
        )
    ]


def _policy_observations(
    policy: FinlandActualEnactedFixedDateIngressPolicy,
    policy_root: str,
) -> list[FinlandActualEnactedFixedDateRelationObservation]:
    if policy.authority_layer == UNBOUND_AUTHORITY:
        return [
            _observation(
                FinlandActualEnactedFixedDateClosureReason.POLICY_UNAVAILABLE,
                policy_root,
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
                policy_root,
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
    if subject.w2a_source_evidence_root is None:
        raise FinlandActualEnactedFixedDatePlanInvariantError("included terminal lacks source evidence")
    if exact.witness_refs != (subject.occurrence_id, subject.replace_action_root):
        raise FinlandActualEnactedFixedDatePlanInvariantError("included terminal witnesses disagree with its subject")


def _ingress_profile_projection(
    profile: FinlandActualEnactedFixedDateIngressProfile,
) -> dict[str, JsonValue]:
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
        "source_witness_extraction_profile": profile.source_witness_extraction_profile,
    }


def _ingress_policy_projection(
    policy: FinlandActualEnactedFixedDateIngressPolicy,
) -> dict[str, JsonValue]:
    return {
        "authority_layer": policy.authority_layer,
        "legal_status": policy.legal_status,
        "branch_id": policy.branch_id,
        "scenario_id": policy.scenario_id,
    }


def _ingress_residual_projection(
    residual: FinlandActualEnactedFixedDateIngressPromotionResidual,
) -> dict[str, JsonValue]:
    return {
        "residual_id": residual.residual_id,
        "code": residual.code,
        "blocking": residual.blocking,
        "open": residual.open,
        "subject_id": residual.subject_id,
        "detail_hash": residual.detail_hash,
    }


def _ingress_anchor_projection(
    anchor: FinlandActualEnactedFixedDateIngressAnchor | None,
) -> dict[str, JsonValue] | None:
    if anchor is None:
        return None
    return {
        "source_artifact_id": anchor.source_artifact_id,
        "byte_offset": anchor.byte_offset,
        "byte_len": anchor.byte_len,
        "quote_hash": anchor.quote_hash,
    }


def _ingress_activation_projection(
    activation: FinlandActualEnactedFixedDateIngressActivation | None,
) -> dict[str, JsonValue] | None:
    if activation is None:
        return None
    return {
        "kind": activation.kind,
        "effective_date": activation.effective_date,
        "condition_ref": activation.condition_ref,
        "raw_text": activation.raw_text,
    }


def _ingress_exclusion_projection(
    exclusion: FinlandActualEnactedFixedDateIngressExclusion,
) -> dict[str, JsonValue]:
    return {
        "source_locator": exclusion.source_locator,
        "clause_text": exclusion.clause_text,
        "surface_rule_id": exclusion.surface_rule_id,
        "scope": exclusion.scope.value if exclusion.scope is not None else None,
        "source_anchor": _ingress_anchor_projection(exclusion.source_anchor),
        "rule_id": exclusion.rule_id,
    }


def _ingress_authority_projection(
    authority: FinlandActualEnactedFixedDateIngressAuthority | None,
) -> dict[str, JsonValue] | None:
    if authority is None:
        return None
    return {
        "source_ref": authority.source_ref,
        "source_locator": authority.source_locator,
        "clause_text": authority.clause_text,
        "surface_rule_id": authority.surface_rule_id,
        "scope": authority.scope.value if authority.scope is not None else None,
        "temporal_shape": (
            authority.temporal_shape.value
            if authority.temporal_shape is not None
            else None
        ),
        "effective_date": (
            authority.effective_date.isoformat()
            if authority.effective_date is not None
            else None
        ),
        "activation_rule": _ingress_activation_projection(authority.activation_rule),
        "source_anchor": _ingress_anchor_projection(authority.source_anchor),
        "excluded_target_state_commencements": [
            _ingress_exclusion_projection(exclusion)
            for exclusion in authority.excluded_target_state_commencements or ()
        ],
        "rule_id": authority.rule_id,
    }


def _ingress_trigger_projection(
    trigger: FinlandActualEnactedFixedDateIngressTrigger | None,
) -> dict[str, JsonValue] | None:
    if trigger is None:
        return None
    return {
        "target_statute_id": trigger.target_statute_id,
        "target_instrument_id": trigger.target_instrument_id,
        "trigger_source_ref": trigger.trigger_source_ref,
        "trigger_source_provision_ref": trigger.trigger_source_provision_ref,
        "clause_text": trigger.clause_text,
        "effective_date": (
            trigger.effective_date.isoformat()
            if trigger.effective_date is not None
            else None
        ),
        "source_anchor": _ingress_anchor_projection(trigger.source_anchor),
        "activation_rule": _ingress_activation_projection(trigger.activation_rule),
        "rule_id": trigger.rule_id,
    }


def _ingress_source_projection(
    source: FinlandActualEnactedFixedDateIngressSource | None,
) -> dict[str, JsonValue] | None:
    if source is None:
        return None
    record = None
    if source.record_leaf_hash is not None:
        record = {
            "record_leaf_hash": source.record_leaf_hash,
            "source_record": {
                "jurisdiction": source.jurisdiction,
                "keeper": source.keeper,
                "logical_kind": (
                    source.logical_kind.value
                    if source.logical_kind is not None
                    else None
                ),
                "logical_key": source.logical_key,
            },
            "source_unit": {
                "work_id": source.work_id,
                "source_role": (
                    source.source_role.value if source.source_role is not None else None
                ),
                "extraction_profile": source.extraction_profile,
                "source_locator": {
                    "jurisdiction": source.locator_jurisdiction,
                    "artifact_kind": source.artifact_kind,
                    "source_id": source.source_id,
                    "quote_hash": source.locator_quote_hash,
                },
            },
            "manifestation": {
                "media_type": source.media_type,
                "availability": (
                    source.availability.value
                    if source.availability is not None
                    else None
                ),
                "locator": {
                    "scheme": source.locator_scheme,
                    "value": source.locator_value,
                },
            },
            "lane": {
                "selected_lane": source.selected_lane,
                "selected_locator": source.selected_locator,
            },
            "residuals": [
                _ingress_residual_projection(residual)
                for residual in source.record_residuals or ()
            ],
        }
    return {
        "source_statute": source.source_statute,
        "record": record,
        "residuals": [
            _ingress_residual_projection(residual)
            for residual in source.projection_residuals or ()
        ],
    }


def _ingress_qualification_projection(
    qualification: FinlandActualEnactedFixedDateIngressQualification | None,
) -> dict[str, JsonValue] | None:
    if qualification is None:
        return None
    return {
        "qualification_status": (
            qualification.qualification_status.value
            if qualification.qualification_status is not None
            else None
        ),
        "reason_code": qualification.reason_code,
        "authority": _ingress_authority_projection(qualification.authority),
        "cross_source_trigger": _ingress_trigger_projection(
            qualification.cross_source_trigger
        ),
        "cross_act_change_present": qualification.cross_act_change_present,
        "cross_act_residual": (
            {
                "source_ref": qualification.cross_act_residual.source_ref,
                "reason_code": qualification.cross_act_residual.reason_code,
                "source_locator": qualification.cross_act_residual.source_locator,
            }
            if qualification.cross_act_residual is not None
            else None
        ),
    }


def _ingress_temporal_projection(
    temporal: FinlandActualEnactedFixedDateIngressTemporal | None,
) -> dict[str, JsonValue] | None:
    if temporal is None:
        return None
    return {
        "effective_date": (
            temporal.effective_date.isoformat()
            if temporal.effective_date is not None
            else None
        ),
        "expiry_date": (
            temporal.expiry_date.isoformat()
            if temporal.expiry_date is not None
            else None
        ),
        "issue_date": (
            temporal.issue_date.isoformat()
            if temporal.issue_date is not None
            else None
        ),
        "effective_step": temporal.effective_step,
        "primary_activation_rule": _ingress_activation_projection(
            temporal.primary_activation_rule
        ),
        "typed_contingent": temporal.typed_contingent,
        "fixed_authority": _ingress_authority_projection(temporal.fixed_authority),
        "cross_source_trigger": _ingress_trigger_projection(
            temporal.cross_source_trigger
        ),
    }


def _ingress_fact_projection(
    fact: FinlandActualEnactedFixedDateIngressFact,
) -> dict[str, JsonValue]:
    return {
        "occurrence_id": fact.occurrence_id,
        "replace_action_root": fact.replace_action_root,
        "source_witness": _ingress_source_projection(fact.source_witness),
        "qualification": _ingress_qualification_projection(fact.qualification),
        "temporal_authority": _ingress_temporal_projection(fact.temporal_authority),
    }


def _fact_population_root(
    facts: tuple[FinlandActualEnactedFixedDateIngressFact, ...],
) -> str:
    return leaf_hash(
        _FACT_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_boundary_facts.v2",
            "facts": sorted(
                (_ingress_fact_projection(fact) for fact in facts),
                key=canonical_json_bytes,
            ),
        },
    )


def _fact_commitment_root(
    fact: FinlandActualEnactedFixedDateIngressFact,
) -> str:
    return leaf_hash(
        _FACT_COMMITMENT_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_boundary_fact.v1",
            "fact_commitment": {
                "projection_status": "projected",
                "fact": _ingress_fact_projection(fact),
            },
        },
    )


def _relation_terminal(
    *,
    subject: FinlandActualEnactedFixedDateOccurrenceSubject,
    observations: tuple[FinlandActualEnactedFixedDateRelationObservation, ...],
    authority: FinlandActualEnactedFixedDateIngressAuthority | None,
    fact: FinlandActualEnactedFixedDateIngressFact | None,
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
    if authority is None or fact is None:
        raise RuntimeError("closure classified an incomplete fact as included")
    fixed_date_relation_root = leaf_hash(
        _FIXED_DATE_RELATION_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_relation.v1",
            "occurrence_id": subject.occurrence_id,
            "replace_action_root": subject.replace_action_root,
            "source_witness": _ingress_source_projection(fact.source_witness),
            "qualification": _ingress_qualification_projection(fact.qualification),
            "temporal_authority": _ingress_temporal_projection(fact.temporal_authority),
        },
    )
    return IncludedFixedDateOccurrence(
        subject=subject,
        fixed_date_relation_root=fixed_date_relation_root,
    )


def _close_positive(
    *,
    positive: FinlandActualEnactedFixedDateIngressPositive,
    facts: tuple[FinlandActualEnactedFixedDateIngressFact, ...],
    species_observations: tuple[
        FinlandActualEnactedFixedDateIngressSpeciesObservation, ...
    ],
    profile_id: str,
    profile_selected: bool,
    policy: FinlandActualEnactedFixedDateIngressPolicy,
    policy_root: str,
    w2a_binding_reason: FinlandActualEnactedFixedDateClosureReason | None,
    fact_population_reason: FinlandActualEnactedFixedDateClosureReason | None,
    law_wide_effective_date: dt.date | None,
) -> FinlandActualEnactedFixedDateOccurrenceRelation | None:
    subject = _positive_subject(positive)
    if subject is None:
        return None
    keyed_species = tuple(
        observation.field_path
        for observation in species_observations
        if (
            observation.occurrence_id,
            observation.replace_action_root,
        )
        == (subject.occurrence_id, subject.replace_action_root)
    )
    global_species = tuple(
        observation.field_path
        for observation in species_observations
        if observation.occurrence_id is None
        and not observation.field_path.startswith("checked_handoff")
    )
    if (
        keyed_species
        or global_species
        or w2a_binding_reason
        is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
        or fact_population_reason
        is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
    ):
        observations = _canonical_observations(
            [
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                    subject.occurrence_id,
                    *(sorted(set((*keyed_species, *global_species)))),
                )
            ]
        )
        return FinlandActualEnactedFixedDateOccurrenceRelation(
            terminal=_relation_terminal(
                subject=subject,
                observations=observations,
                authority=None,
                fact=None,
            ),
            observations=observations,
        )
    matching = tuple(
        sorted(
            (
                fact
                for fact in facts
                if fact.occurrence_id == subject.occurrence_id
                and fact.replace_action_root == subject.replace_action_root
            ),
            key=_fact_commitment_root,
        )
    )
    observation_values: list[FinlandActualEnactedFixedDateRelationObservation] = []
    if w2a_binding_reason is not None:
        observation_values.append(
            _observation(
                w2a_binding_reason,
                subject.occurrence_id,
            )
        )
    if fact_population_reason is not None:
        observation_values.append(
            _observation(
                fact_population_reason,
                subject.occurrence_id,
            )
        )
    observation_values.extend(_policy_observations(policy, policy_root))
    if not matching:
        observation_values.append(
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
            observation_values.append(
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.DUPLICATE_FACT,
                    subject.occurrence_id,
                    subject.replace_action_root,
                    *(_fact_commitment_root(fact) for fact in matching),
                )
            )
    authority: FinlandActualEnactedFixedDateIngressAuthority | None = None
    trigger: FinlandActualEnactedFixedDateIngressTrigger | None = None
    for matching_fact in matching:
        qualification = matching_fact.qualification
        authority_source_ref = (
            qualification.authority.source_ref
            if qualification is not None and qualification.authority is not None
            else (
                qualification.cross_source_trigger.target_statute_id
                if qualification is not None
                and qualification.cross_source_trigger is not None
                else None
            )
        )
        source_observations = _source_observations(
            subject=subject,
            source_witness=matching_fact.source_witness,
            profile_id=profile_id,
            profile_selected=profile_selected,
            authority_source_ref=authority_source_ref,
        )
        observation_values.extend(source_observations)
        observation_values.extend(
            _occurrence_profile_observations(
                positive=positive,
                profile_selected=profile_selected,
            )
        )
        qualification_observations, authority, trigger = _qualification_observations(
            subject=subject,
            qualification=qualification,
        )
        observation_values.extend(qualification_observations)
        observation_values.extend(
            _temporal_observations(
                subject=subject,
                temporal=matching_fact.temporal_authority,
                authority=authority,
                trigger=trigger,
            )
        )
        if authority is not None and law_wide_effective_date is None:
            observation_values.append(
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_ABSENT,
                    subject.occurrence_id,
                )
            )
        elif (
            authority is not None
            and authority.effective_date is not None
            and law_wide_effective_date is not None
            and authority.effective_date != law_wide_effective_date
        ):
            observation_values.append(
                _observation(
                    FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
                    law_wide_effective_date.isoformat(),
                    authority.effective_date.isoformat(),
                )
            )
        if len(matching) > 1:
            authority = None
    if not observation_values:
        observation_values.append(
            _observation(
                FinlandActualEnactedFixedDateClosureReason.EXACT_MEMBER,
                subject.occurrence_id,
                subject.replace_action_root,
            )
        )
    canonical = _canonical_observations(observation_values)
    return FinlandActualEnactedFixedDateOccurrenceRelation(
        terminal=_relation_terminal(
            subject=subject,
            observations=canonical,
            authority=authority,
            fact=selected_fact,
        ),
        observations=canonical,
    )


def close_finland_actual_enacted_fixed_date_plan_input(
    ingress: FinlandActualEnactedFixedDateIngress,
) -> FinlandActualEnactedFixedDateClosedInput:
    """Evaluate relations only after the rich graph has been left behind."""

    if type(ingress) is not FinlandActualEnactedFixedDateIngress:
        raise TypeError("closure requires the exact projected ingress")
    binding, positives, crosswalk, w2a_binding_reason = _checked_binding(ingress)
    profile_projection = _ingress_profile_projection(ingress.profile)
    profile_id = ingress.profile.profile_id or _PLAN_PROFILE_ID
    profile_root = leaf_hash(_PROFILE_DOMAIN, profile_projection)
    profile_selected = profile_projection == _ingress_profile_projection(
        _EXPECTED_INGRESS_PROFILE
    )
    policy_projection = _ingress_policy_projection(ingress.policy)
    policy_root = leaf_hash(_POLICY_DOMAIN, policy_projection)
    law_wide_effective_date = ingress.law_wide_effective_date
    actual_population_root = _fact_population_root(ingress.facts)
    fact_population_reason = None
    claimed_population_root = ingress.claimed_fact_population_root
    has_fact_species_failure = any(
        observation.field_path.startswith("date_facts")
        for observation in ingress.species_observations
    )
    if has_fact_species_failure:
        fact_population_reason = FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
    if claimed_population_root is None:
        fact_population_reason = FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
        claimed_population_root = actual_population_root
    elif not has_fact_species_failure and actual_population_root != claimed_population_root:
        fact_population_reason = FinlandActualEnactedFixedDateClosureReason.STALE_FACT_POPULATION_ROOT
    relation_values = tuple(
        relation
        for positive in positives
        for relation in (
            _close_positive(
            positive=positive,
            facts=ingress.facts,
            species_observations=ingress.species_observations,
            profile_id=profile_id,
            profile_selected=profile_selected,
            policy=ingress.policy,
            policy_root=policy_root,
            w2a_binding_reason=w2a_binding_reason,
            fact_population_reason=fact_population_reason,
            law_wide_effective_date=law_wide_effective_date,
            ),
        )
        if relation is not None
    )
    positive_keys = {
        (positive.occurrence_id, positive.replace_action_root)
        for positive in positives
        if positive.occurrence_id is not None
        and positive.replace_action_root is not None
    }
    residuals: list[FinlandActualEnactedFixedDateClosureResidual] = []
    if w2a_binding_reason is not None:
        residuals.append(FinlandActualEnactedFixedDateClosureResidual(reason_code=w2a_binding_reason, fact_ref=binding.checked_population_root, witness_refs=(binding.account_root,)))
    if fact_population_reason is not None:
        residuals.append(FinlandActualEnactedFixedDateClosureResidual(reason_code=fact_population_reason, fact_ref=claimed_population_root, witness_refs=(actual_population_root, claimed_population_root)))
    projectable_positive_keys = {
        (subject.occurrence_id, subject.replace_action_root)
        for positive in positives
        for subject in (_positive_subject(positive),)
        if subject is not None
    }
    population_species = tuple(
        sorted(
            {
                observation.field_path
                for observation in ingress.species_observations
                if observation.occurrence_id is None
                or (
                    observation.occurrence_id,
                    observation.replace_action_root,
                )
                not in projectable_positive_keys
            }
        )
    )
    if population_species:
        residuals.append(
            FinlandActualEnactedFixedDateClosureResidual(
                reason_code=FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES,
                fact_ref=binding.checked_population_root,
                witness_refs=(binding.account_root, *population_species),
            )
        )
    for fact in ingress.facts:
        if fact.occurrence_id is None or fact.replace_action_root is None:
            continue
        fact_identity = (fact.occurrence_id, fact.replace_action_root)
        if fact_identity not in positive_keys:
            residuals.append(
                FinlandActualEnactedFixedDateClosureResidual(
                    reason_code=FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT,
                    fact_ref=_fact_commitment_root(fact),
                    witness_refs=fact_identity,
                )
            )
    closed_effective_date = law_wide_effective_date.isoformat() if law_wide_effective_date is not None else None
    return FinlandActualEnactedFixedDateClosedInput(
        closure_producer_id=_CLOSURE_PRODUCER_ID,
        w2a_binding=binding,
        profile_id=profile_id,
        profile_root=profile_root,
        policy_root=policy_root,
        law_wide_effective_date=closed_effective_date,
        relations=relation_values,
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


_CLOSURE_PHASE_B_HELPERS = (
    _canonical_observations,
    _winning_observation,
    _validate_relation_terminal,
    _ingress_binding,
    _checked_binding,
    _positive_subject,
    _observation,
    _source_observations,
    _occurrence_profile_observations,
    _qualification_observations,
    _temporal_observations,
    _policy_observations,
    _ingress_profile_projection,
    _ingress_policy_projection,
    _ingress_residual_projection,
    _ingress_anchor_projection,
    _ingress_activation_projection,
    _ingress_exclusion_projection,
    _ingress_authority_projection,
    _ingress_trigger_projection,
    _ingress_source_projection,
    _ingress_qualification_projection,
    _ingress_temporal_projection,
    _ingress_fact_projection,
    _fact_population_root,
    _fact_commitment_root,
    _relation_terminal,
    _close_positive,
    close_finland_actual_enacted_fixed_date_plan_input,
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
    write_region: FinlandActualEnactedFixedDateWholeSectionWriteRegion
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
        if type(self.write_region) is not FinlandActualEnactedFixedDateWholeSectionWriteRegion:
            raise TypeError("plan member write region must be exactly the whole-section type")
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
        "write_region": _address_projection(member.write_region.address),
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
    expected_closed_root = leaf_hash(_CLOSED_INPUT_DOMAIN, _closed_input_projection(closed_input))
    if expected_closed_root != closed_input.closed_input_root:
        raise FinlandActualEnactedFixedDatePlanInvariantError("closed input commitment changed after closure")


def _included_member(
    terminal: IncludedFixedDateOccurrence,
    effective_date: str,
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
        write_region=subject.write_region,
        source_member_order=subject.source_member_order,
        effective_date=effective_date,
    )


def _roots_and_plan(
    closed_input: FinlandActualEnactedFixedDateClosedInput,
) -> FinlandActualEnactedFixedDatePlan:
    included = tuple(
        relation.terminal
        for relation in closed_input.relations
        if type(relation.terminal) is IncludedFixedDateOccurrence
    )
    if included and closed_input.law_wide_effective_date is None:
        raise FinlandActualEnactedFixedDatePlanInvariantError(
            "included membership lacks its handoff law-wide effective date"
        )
    members = tuple(
        _included_member(terminal, closed_input.law_wide_effective_date)
        for terminal in included
        if closed_input.law_wide_effective_date is not None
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
    unprojected_positive_total = binding.positive_terminal_total - len(
        closed_input.relations
    )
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
        invalid_total=(
            terminal_types.count(InvalidBoundaryInput) + unprojected_positive_total
        ),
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
