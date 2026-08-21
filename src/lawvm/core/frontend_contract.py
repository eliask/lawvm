"""Shared frontend capability declarations.

Frontend capability declarations are report/control-plane metadata. They say
which compiler waists a frontend surface exposes; they do not prove that a
particular parse result is replay-authorized and do not replace phase-surface
diagnostics.
"""

from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import ClassVar, Final, Literal, TypedDict
from collections.abc import Iterable, Mapping

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.projection_rows import (
    require_mapping_string,
    require_string_key_mapping,
    require_string_sequence,
    require_typed_rows,
)
from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, map_root

_FRONTEND_CAPABILITY_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "frontend_capability_as_replay_authorization",
    "frontend_capability_as_parse_success",
    "frontend_capability_as_canonical_effect_proof",
    "compatibility_output_as_semantic_authority",
)
FRONTEND_CAPABILITY_DETAIL_RULE_ID = "frontend_contract.capability_detail_mapping"
SURFACE_PARSE_RESULT_DETAIL_RULE_ID = "frontend_contract.surface_parse_detail_mapping"
DERIVED_COMPATIBILITY_DETAIL_RULE_ID = (
    "frontend_contract.derived_compatibility_detail_mapping"
)

CAPABILITY_PROFILE_REGISTRY_SCHEMA: Final[str] = (
    "lawvm.capability_profile_registry.v1"
)
CAPABILITY_PROFILE_SCHEMA: Final[str] = "lawvm.capability_profile.v1"
CAPABILITY_PROFILE_RULE_ID: Final[str] = (
    "core.frontend_contract.capability_profile_registry.v1"
)
_CAPABILITY_PROFILE_DOMAIN = "capability_profile"
_CAPABILITY_REGISTRY_DOMAIN = "capability_profile_registry"


class FrontendCapabilityWire(TypedDict):
    frontend_id: str
    jurisdiction: str
    scope: str
    capability_status: str
    capability_schema: str
    has_token_tape: bool
    has_annotation_overlay: bool
    has_surface_clause: bool
    has_enriched_surface: bool
    has_resolved_surface: bool
    has_clause_ast: bool
    has_payload_surface: bool
    has_payload_elaboration: bool
    has_canonical_effects: bool
    has_replay_apply: bool
    has_materialization: bool
    has_agreement_surface: bool
    compatibility_outputs: list[str]
    phase_names: list[str]
    caveats: list[str]
    detail: dict[str, WireValue]


class SurfaceParseResultWire(TypedDict):
    frontend_id: str
    jurisdiction: str
    source_hash: str
    parse_status: str
    original_surface_kind: str
    original_produced: bool
    enriched_surface_kind: str
    enriched: bool
    resolved_surface_kind: str
    resolved_produced: bool
    consumed_count: int
    enrichment_rule_ids: list[str]
    supplementary_surface_kinds: list[str]
    diagnostic_ids: list[str]
    detail: dict[str, WireValue]


class DerivedCompatibilityArtifactWire(TypedDict):
    artifact_id: str
    jurisdiction: str
    frontend_id: str
    artifact_kind: str
    source_artifact_id: str
    source_artifact_kind: str
    derivation_phase: str
    phase_status: str
    lossy: bool
    preserved_fields: list[str]
    lost_fields: list[str]
    input_artifacts: list[str]
    output_artifacts: list[str]
    effect_execution_authorization: bool
    semantic_authority: bool
    safe_default: str
    forbidden_shortcuts: list[str]
    detail: dict[str, WireValue]


@dataclass(frozen=True, slots=True, match_args=False)
class FrontendCapability:
    """Declare the phase waists a frontend surface supports."""

    frontend_id: str
    jurisdiction: str
    scope: str
    capability_status: str
    capability_schema: str = "lawvm.frontend_capability.v1"
    has_token_tape: bool = False
    has_annotation_overlay: bool = False
    has_surface_clause: bool = False
    has_enriched_surface: bool = False
    has_resolved_surface: bool = False
    has_clause_ast: bool = False
    has_payload_surface: bool = False
    has_payload_elaboration: bool = False
    has_canonical_effects: bool = False
    has_replay_apply: bool = False
    has_materialization: bool = False
    has_agreement_surface: bool = False
    compatibility_outputs: tuple[str, ...] = ()
    phase_names: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "frontend_id",
            _required_string("FrontendCapability.frontend_id", self.frontend_id),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("FrontendCapability.jurisdiction", self.jurisdiction),
        )
        object.__setattr__(self, "scope", _required_string("FrontendCapability.scope", self.scope))
        object.__setattr__(self, "capability_status", _required_string("FrontendCapability.capability_status", self.capability_status))
        object.__setattr__(
            self,
            "capability_schema",
            _required_string("FrontendCapability.capability_schema", self.capability_schema),
        )
        for field_name, value in (
            ("has_token_tape", self.has_token_tape),
            ("has_annotation_overlay", self.has_annotation_overlay),
            ("has_surface_clause", self.has_surface_clause),
            ("has_enriched_surface", self.has_enriched_surface),
            ("has_resolved_surface", self.has_resolved_surface),
            ("has_clause_ast", self.has_clause_ast),
            ("has_payload_surface", self.has_payload_surface),
            ("has_payload_elaboration", self.has_payload_elaboration),
            ("has_canonical_effects", self.has_canonical_effects),
            ("has_replay_apply", self.has_replay_apply),
            ("has_materialization", self.has_materialization),
            ("has_agreement_surface", self.has_agreement_surface),
        ):
            if not isinstance(value, bool):
                raise ValueError(f"FrontendCapability.{field_name} must be boolean")
        object.__setattr__(
            self,
            "compatibility_outputs",
            _string_tuple("FrontendCapability.compatibility_outputs", self.compatibility_outputs),
        )
        object.__setattr__(
            self,
            "phase_names",
            _string_tuple("FrontendCapability.phase_names", self.phase_names),
        )
        object.__setattr__(
            self,
            "caveats",
            _string_tuple("FrontendCapability.caveats", self.caveats),
        )
        object.__setattr__(
            self,
            "detail",
            freeze_mapping(
                require_string_key_mapping(
                    self.detail,
                    owner="FrontendCapability",
                    field_name="detail",
                    rule_id=FRONTEND_CAPABILITY_DETAIL_RULE_ID,
                )
            ),
        )

    def to_dict(self) -> FrontendCapabilityWire:
        return {
            "frontend_id": self.frontend_id,
            "jurisdiction": self.jurisdiction,
            "scope": self.scope,
            "capability_status": self.capability_status,
            "capability_schema": self.capability_schema,
            "has_token_tape": self.has_token_tape,
            "has_annotation_overlay": self.has_annotation_overlay,
            "has_surface_clause": self.has_surface_clause,
            "has_enriched_surface": self.has_enriched_surface,
            "has_resolved_surface": self.has_resolved_surface,
            "has_clause_ast": self.has_clause_ast,
            "has_payload_surface": self.has_payload_surface,
            "has_payload_elaboration": self.has_payload_elaboration,
            "has_canonical_effects": self.has_canonical_effects,
            "has_replay_apply": self.has_replay_apply,
            "has_materialization": self.has_materialization,
            "has_agreement_surface": self.has_agreement_surface,
            "compatibility_outputs": list(self.compatibility_outputs),
            "phase_names": list(self.phase_names),
            "caveats": list(self.caveats),
            "detail": _wire_mapping(self.detail, path="FrontendCapability.detail"),
        }


class CapabilityStateOrigin(StrEnum):
    """Origin of the state exposed by a descriptive capability row."""

    OBSERVED = "observed"
    REPLAYED = "replayed"
    PROPOSAL = "proposal"


class CapabilityAuthorityStatus(StrEnum):
    """Closed non-authority vocabulary for the capability registry."""

    ANALYSIS_ONLY = "analysis_only"
    OBSERVATION_ONLY = "observation_only"
    CHECKED_NON_AUTHORITY = "checked_non_authority"


class CapabilityCurrentnessStatus(StrEnum):
    """How a capability treats source/keeper currentness."""

    NOT_COMPUTED = "not_computed"
    HISTORICAL_ONLY = "historical_only"
    EXTERNAL_DEPENDENT = "external_dependent"
    QUERY_TIME_ONLY = "query_time_only"


CapabilityCheckerLevel = Literal["not_computed", "L0", "L1", "L2"]
CapabilityRegistryScope = Literal["declared_subset", "complete"]


class CapabilityRegistryError(ValueError):
    """A descriptive capability profile violates its closed schema."""


@dataclass(frozen=True, slots=True, match_args=False)
class CapabilitySurfaceAvailability:
    """Passive availability matrix for one capability profile.

    These booleans describe exposed surfaces only.  None is an execution
    permit, a clean-result assertion, or a public correctness claim.
    """

    analysis: bool = False
    dry_run: bool = False
    replay: bool = False
    checked: bool = False
    pit: bool = False
    api: bool = False
    cli: bool = False
    viewer: bool = False
    export: bool = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("analysis", self.analysis),
            ("dry_run", self.dry_run),
            ("replay", self.replay),
            ("checked", self.checked),
            ("pit", self.pit),
            ("api", self.api),
            ("cli", self.cli),
            ("viewer", self.viewer),
            ("export", self.export),
        ):
            if type(value) is not bool:
                raise CapabilityRegistryError(
                    f"availability.{field_name} must be an exact bool"
                )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "analysis": self.analysis,
            "dry_run": self.dry_run,
            "replay": self.replay,
            "checked": self.checked,
            "pit": self.pit,
            "api": self.api,
            "cli": self.cli,
            "viewer": self.viewer,
            "export": self.export,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CapabilityProfile:
    """One immutable descriptive row keyed by jurisdiction and profile id.

    The carrier deliberately does not include a validity, certification,
    authorization, or current boolean.  A profile is a control-plane
    declaration; its roots make the declaration reproducible but never turn it
    into replay authority.
    """

    jurisdiction: str
    capability_profile_id: str
    source_requirements: tuple[str, ...]
    source_languages: tuple[str, ...]
    expression_kinds: tuple[str, ...]
    deepest_qualified_waist: str
    supported_operation_families: tuple[str, ...]
    support_manifest_root: str | None
    state_origin: CapabilityStateOrigin
    availability: CapabilitySurfaceAvailability
    coverage_denominator: str
    residual_policy: str
    qualification_artifact_id: str | None
    qualification_date: str | None
    checker_level: CapabilityCheckerLevel
    currentness_status: CapabilityCurrentnessStatus
    authority_status: CapabilityAuthorityStatus
    nonclaims: tuple[str, ...]
    profile_root: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "jurisdiction", _capability_text(self.jurisdiction, "jurisdiction"))
        object.__setattr__(
            self,
            "capability_profile_id",
            _capability_text(self.capability_profile_id, "capability_profile_id"),
        )
        object.__setattr__(
            self,
            "deepest_qualified_waist",
            _capability_text(self.deepest_qualified_waist, "deepest_qualified_waist"),
        )
        object.__setattr__(
            self,
            "coverage_denominator",
            _capability_text(self.coverage_denominator, "coverage_denominator"),
        )
        object.__setattr__(
            self,
            "residual_policy",
            _capability_text(self.residual_policy, "residual_policy"),
        )
        object.__setattr__(
            self,
            "source_requirements",
            _capability_text_tuple(
                self.source_requirements,
                "source_requirements",
                required=True,
            ),
        )
        object.__setattr__(
            self,
            "source_languages",
            _capability_text_tuple(
                self.source_languages,
                "source_languages",
                required=True,
            ),
        )
        object.__setattr__(
            self,
            "expression_kinds",
            _capability_text_tuple(
                self.expression_kinds,
                "expression_kinds",
                required=True,
            ),
        )
        object.__setattr__(
            self,
            "supported_operation_families",
            _capability_text_tuple(
                self.supported_operation_families,
                "supported_operation_families",
                required=False,
            ),
        )
        object.__setattr__(
            self,
            "nonclaims",
            _capability_text_tuple(
                self.nonclaims,
                "nonclaims",
                required=True,
            ),
        )
        if type(self.state_origin) is not CapabilityStateOrigin:
            raise CapabilityRegistryError("state_origin must be CapabilityStateOrigin")
        if type(self.availability) is not CapabilitySurfaceAvailability:
            raise CapabilityRegistryError(
                "availability must be CapabilitySurfaceAvailability"
            )
        if self.checker_level not in {"not_computed", "L0", "L1", "L2"}:
            raise CapabilityRegistryError("checker_level is not registered")
        if type(self.currentness_status) is not CapabilityCurrentnessStatus:
            raise CapabilityRegistryError(
                "currentness_status must be CapabilityCurrentnessStatus"
            )
        if type(self.authority_status) is not CapabilityAuthorityStatus:
            raise CapabilityRegistryError(
                "authority_status must be CapabilityAuthorityStatus"
            )
        if self.supported_operation_families and self.support_manifest_root is None:
            raise CapabilityRegistryError(
                "supported operation families require a support_manifest_root"
            )
        if self.support_manifest_root is not None:
            _capability_hash(self.support_manifest_root, "support_manifest_root")
        if (self.qualification_artifact_id is None) != (
            self.qualification_date is None
        ):
            raise CapabilityRegistryError(
                "qualification artifact and date must be supplied together"
            )
        if self.qualification_artifact_id is not None:
            _capability_text(self.qualification_artifact_id, "qualification_artifact_id")
            _capability_date(self.qualification_date, "qualification_date")
        if self.availability.checked and (
            self.qualification_artifact_id is None
            or self.checker_level == "not_computed"
        ):
            raise CapabilityRegistryError(
                "checked availability requires a qualification artifact and checker level"
            )
        object.__setattr__(self, "profile_root", self.recompute_profile_root())

    def with_fields(self, **changes: object) -> "CapabilityProfile":
        """Named successor: patch init fields; recomputes profile_root."""
        allowed = {
            "jurisdiction",
            "capability_profile_id",
            "source_requirements",
            "source_languages",
            "expression_kinds",
            "deepest_qualified_waist",
            "supported_operation_families",
            "support_manifest_root",
            "state_origin",
            "availability",
            "coverage_denominator",
            "residual_policy",
            "qualification_artifact_id",
            "qualification_date",
            "checker_level",
            "currentness_status",
            "authority_status",
            "nonclaims",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CapabilityProfile.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CAPABILITY_PROFILE_SCHEMA,
            "jurisdiction": nfc(self.jurisdiction),
            "capability_profile_id": nfc(self.capability_profile_id),
            "source_requirements": list(self.source_requirements),
            "source_languages": list(self.source_languages),
            "expression_kinds": list(self.expression_kinds),
            "deepest_qualified_waist": nfc(self.deepest_qualified_waist),
            "supported_operation_families": list(self.supported_operation_families),
            "support_manifest_root": self.support_manifest_root,
            "state_origin": self.state_origin.value,
            "availability": self.availability.to_canonical_dict(),
            "coverage_denominator": nfc(self.coverage_denominator),
            "residual_policy": nfc(self.residual_policy),
            "qualification_artifact_id": self.qualification_artifact_id,
            "qualification_date": self.qualification_date,
            "checker_level": self.checker_level,
            "currentness_status": self.currentness_status.value,
            "authority_status": self.authority_status.value,
            "nonclaims": list(self.nonclaims),
            "replay_authorized": False,
            "authorizes_mutation": False,
        }

    def recompute_profile_root(self) -> str:
        return leaf_hash(_CAPABILITY_PROFILE_DOMAIN, self.to_canonical_dict())

    def validate(self) -> None:
        expected = self.recompute_profile_root()
        if expected != self.profile_root:
            raise CapabilityRegistryError(
                "capability profile root does not match its descriptive body"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class CapabilityProfileRegistry:
    """Immutable passive registry for descriptive capability rows."""

    profiles: tuple[CapabilityProfile, ...]
    registry_scope: CapabilityRegistryScope = "declared_subset"
    registry_root: str = field(init=False)

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.profiles) is not tuple:
            raise CapabilityRegistryError("profiles must be an exact tuple")
        if self.registry_scope not in {"declared_subset", "complete"}:
            raise CapabilityRegistryError("registry_scope is not registered")
        if self.registry_scope == "complete" and not self.profiles:
            raise CapabilityRegistryError(
                "a complete capability registry must contain at least one profile"
            )
        profiles = tuple(sorted(self.profiles, key=lambda row: (row.jurisdiction, row.capability_profile_id)))
        if any(type(row) is not CapabilityProfile for row in profiles):
            raise CapabilityRegistryError("profiles must contain CapabilityProfile rows")
        keys = [(row.jurisdiction, row.capability_profile_id) for row in profiles]
        if len(set(keys)) != len(keys):
            raise CapabilityRegistryError("duplicate capability profile key")
        for row in profiles:
            row.validate()
        object.__setattr__(self, "profiles", profiles)
        object.__setattr__(self, "registry_root", self.recompute_registry_root())

    def recompute_registry_root(self) -> str:
        return map_root(
            _CAPABILITY_REGISTRY_DOMAIN,
            {
                f"{row.jurisdiction}:{row.capability_profile_id}": row.profile_root
                for row in self.profiles
            },
        )

    def profile_for(
        self, jurisdiction: str, capability_profile_id: str
    ) -> CapabilityProfile | None:
        key = (_capability_text(jurisdiction, "jurisdiction"), _capability_text(capability_profile_id, "capability_profile_id"))
        return next(
            (
                row
                for row in self.profiles
                if (row.jurisdiction, row.capability_profile_id) == key
            ),
            None,
        )

    def with_profile(self, profile: CapabilityProfile) -> "CapabilityProfileRegistry":  # pep649-forward-ref: runtime-name / icontract
        if type(profile) is not CapabilityProfile:
            raise CapabilityRegistryError("profile must be exactly CapabilityProfile")
        if self.profile_for(profile.jurisdiction, profile.capability_profile_id) is not None:
            raise CapabilityRegistryError("capability profile key is already registered")
        return CapabilityProfileRegistry(
            profiles=(*self.profiles, profile), registry_scope=self.registry_scope
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CAPABILITY_PROFILE_REGISTRY_SCHEMA,
            "registry_scope": self.registry_scope,
            "profiles": [row.to_canonical_dict() for row in self.profiles],
            "profile_roots": [
                {
                    "jurisdiction": row.jurisdiction,
                    "capability_profile_id": row.capability_profile_id,
                    "profile_root": row.profile_root,
                }
                for row in self.profiles
            ],
            "replay_authorized": False,
            "authorizes_mutation": False,
        }

    def validate(self) -> None:
        for row in self.profiles:
            row.validate()
        expected = self.recompute_registry_root()
        if expected != self.registry_root:
            raise CapabilityRegistryError(
                "capability registry root does not match its profile map"
            )


def _capability_text(value: JsonValue | None, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != nfc(value):
        raise CapabilityRegistryError(
            f"{field_name} must be non-empty canonical NFC text"
        )
    if len(value) > 400:
        raise CapabilityRegistryError(f"{field_name} exceeds the text bound")
    return value


def _capability_text_tuple(
    values: JsonValue | None, field_name: str, *, required: bool = False
) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise CapabilityRegistryError(f"{field_name} must be an exact tuple")
    normalized_values = tuple(
        _capability_text(value, f"{field_name}[]") for value in values
    )
    if len(set(normalized_values)) != len(normalized_values):
        raise CapabilityRegistryError(f"{field_name} must not contain duplicates")
    normalized = tuple(sorted(normalized_values))
    if required and not normalized:
        raise CapabilityRegistryError(f"{field_name} must not be empty")
    return normalized


def _capability_hash(value: JsonValue | None, field_name: str) -> str:
    text = _capability_text(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise CapabilityRegistryError(f"{field_name} must be a sha256 content hash")
    try:
        int(text[7:], 16)
    except ValueError as error:
        raise CapabilityRegistryError(
            f"{field_name} must contain a hexadecimal digest"
        ) from error
    return text


def _capability_date(value: JsonValue | None, field_name: str) -> str:
    text = _capability_text(value, field_name)
    try:
        parsed = date.fromisoformat(text)
    except ValueError as error:
        raise CapabilityRegistryError(f"{field_name} must be YYYY-MM-DD") from error
    if parsed.isoformat() != text:
        raise CapabilityRegistryError(f"{field_name} must be YYYY-MM-DD")
    return text


@dataclass(frozen=True, slots=True, match_args=False)
class SurfaceParseResult:
    """Report-facing surface-parse waist projection.

    This object records original/enriched/resolved surface status without
    importing frontend-local surface classes into core. It is not replay
    authority; it makes enrichment and resolver consumption visible.
    """

    frontend_id: str
    jurisdiction: str
    source_hash: str
    parse_status: str
    original_surface_kind: str
    original_produced: bool
    enriched_surface_kind: str = ""
    enriched: bool = False
    resolved_surface_kind: str = ""
    resolved_produced: bool = False
    consumed_count: int = 0
    enrichment_rule_ids: tuple[str, ...] = ()
    supplementary_surface_kinds: tuple[str, ...] = ()
    diagnostic_ids: tuple[str, ...] = ()
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "frontend_id",
            _required_string("SurfaceParseResult.frontend_id", self.frontend_id),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("SurfaceParseResult.jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "source_hash",
            _required_string("SurfaceParseResult.source_hash", self.source_hash),
        )
        object.__setattr__(self, "parse_status", _required_string("SurfaceParseResult.parse_status", self.parse_status))
        object.__setattr__(
            self,
            "original_surface_kind",
            _required_string("SurfaceParseResult.original_surface_kind", self.original_surface_kind),
        )
        object.__setattr__(
            self,
            "enriched_surface_kind",
            _optional_string("SurfaceParseResult.enriched_surface_kind", self.enriched_surface_kind),
        )
        object.__setattr__(
            self,
            "resolved_surface_kind",
            _optional_string("SurfaceParseResult.resolved_surface_kind", self.resolved_surface_kind),
        )
        for field_name, value in (
            ("original_produced", self.original_produced),
            ("enriched", self.enriched),
            ("resolved_produced", self.resolved_produced),
        ):
            if not isinstance(value, bool):
                raise ValueError(f"SurfaceParseResult.{field_name} must be boolean")
        if not isinstance(self.consumed_count, int) or isinstance(self.consumed_count, bool) or self.consumed_count < 0:
            raise ValueError("SurfaceParseResult.consumed_count must be a non-negative integer")
        object.__setattr__(
            self,
            "enrichment_rule_ids",
            _string_tuple("SurfaceParseResult.enrichment_rule_ids", self.enrichment_rule_ids),
        )
        object.__setattr__(
            self,
            "supplementary_surface_kinds",
            _string_tuple(
                "SurfaceParseResult.supplementary_surface_kinds",
                self.supplementary_surface_kinds,
            ),
        )
        object.__setattr__(
            self,
            "diagnostic_ids",
            _string_tuple("SurfaceParseResult.diagnostic_ids", self.diagnostic_ids),
        )
        object.__setattr__(
            self,
            "detail",
            freeze_mapping(
                require_string_key_mapping(
                    self.detail,
                    owner="SurfaceParseResult",
                    field_name="detail",
                    rule_id=SURFACE_PARSE_RESULT_DETAIL_RULE_ID,
                )
            ),
        )

    def to_dict(self) -> SurfaceParseResultWire:
        return {
            "frontend_id": self.frontend_id,
            "jurisdiction": self.jurisdiction,
            "source_hash": self.source_hash,
            "parse_status": self.parse_status,
            "original_surface_kind": self.original_surface_kind,
            "original_produced": self.original_produced,
            "enriched_surface_kind": self.enriched_surface_kind,
            "enriched": self.enriched,
            "resolved_surface_kind": self.resolved_surface_kind,
            "resolved_produced": self.resolved_produced,
            "consumed_count": self.consumed_count,
            "enrichment_rule_ids": list(self.enrichment_rule_ids),
            "supplementary_surface_kinds": list(self.supplementary_surface_kinds),
            "diagnostic_ids": list(self.diagnostic_ids),
            "detail": _wire_mapping(self.detail, path="SurfaceParseResult.detail"),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class DerivedCompatibilityArtifact:
    """A compatibility artifact derived from a primary frontend artifact.

    This is a report/control-plane certificate for legacy or transitional
    outputs such as Finland ``ParsedOp`` rows. It records derivation and loss
    boundaries; it does not make the compatibility artifact semantic authority
    and does not authorize replay.
    """

    artifact_id: str
    jurisdiction: str
    frontend_id: str
    artifact_kind: str
    source_artifact_id: str
    source_artifact_kind: str
    derivation_phase: str
    phase_status: str
    lossy: bool
    preserved_fields: tuple[str, ...] = ()
    lost_fields: tuple[str, ...] = ()
    input_artifacts: tuple[str, ...] = ()
    output_artifacts: tuple[str, ...] = ()
    effect_execution_authorization: bool = False
    semantic_authority: bool = False
    safe_default: str = "treat_compatibility_artifact_as_projection_not_authority"
    forbidden_shortcuts: tuple[str, ...] = (
        "compatibility_artifact_as_semantic_authority",
        "compatibility_artifact_as_replay_authorization",
        "compatibility_projection_as_canonical_effect_proof",
    )
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "artifact_id",
            _required_string("DerivedCompatibilityArtifact.artifact_id", self.artifact_id),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("DerivedCompatibilityArtifact.jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "frontend_id",
            _required_string("DerivedCompatibilityArtifact.frontend_id", self.frontend_id),
        )
        object.__setattr__(
            self,
            "artifact_kind",
            _required_string("DerivedCompatibilityArtifact.artifact_kind", self.artifact_kind),
        )
        object.__setattr__(
            self,
            "source_artifact_id",
            _required_string(
                "DerivedCompatibilityArtifact.source_artifact_id",
                self.source_artifact_id,
            ),
        )
        object.__setattr__(
            self,
            "source_artifact_kind",
            _required_string(
                "DerivedCompatibilityArtifact.source_artifact_kind",
                self.source_artifact_kind,
            ),
        )
        object.__setattr__(
            self,
            "derivation_phase",
            _required_string("DerivedCompatibilityArtifact.derivation_phase", self.derivation_phase),
        )
        object.__setattr__(
            self,
            "phase_status",
            _required_string("DerivedCompatibilityArtifact.phase_status", self.phase_status),
        )
        object.__setattr__(
            self,
            "safe_default",
            _required_string("DerivedCompatibilityArtifact.safe_default", self.safe_default),
        )
        for field_name, value in (
            ("lossy", self.lossy),
            ("effect_execution_authorization", self.effect_execution_authorization),
            ("semantic_authority", self.semantic_authority),
        ):
            if not isinstance(value, bool):
                raise ValueError(f"DerivedCompatibilityArtifact.{field_name} must be boolean")
        object.__setattr__(
            self,
            "preserved_fields",
            _string_tuple(
                "DerivedCompatibilityArtifact.preserved_fields",
                self.preserved_fields,
            ),
        )
        object.__setattr__(
            self,
            "lost_fields",
            _string_tuple("DerivedCompatibilityArtifact.lost_fields", self.lost_fields),
        )
        object.__setattr__(
            self,
            "input_artifacts",
            _string_tuple(
                "DerivedCompatibilityArtifact.input_artifacts",
                self.input_artifacts,
            ),
        )
        object.__setattr__(
            self,
            "output_artifacts",
            _string_tuple(
                "DerivedCompatibilityArtifact.output_artifacts",
                self.output_artifacts,
            ),
        )
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple(
                "DerivedCompatibilityArtifact.forbidden_shortcuts",
                self.forbidden_shortcuts,
            ),
        )
        object.__setattr__(
            self,
            "detail",
            freeze_mapping(
                require_string_key_mapping(
                    self.detail,
                    owner="DerivedCompatibilityArtifact",
                    field_name="detail",
                    rule_id=DERIVED_COMPATIBILITY_DETAIL_RULE_ID,
                )
            ),
        )

    def to_dict(self) -> DerivedCompatibilityArtifactWire:
        return {
            "artifact_id": self.artifact_id,
            "jurisdiction": self.jurisdiction,
            "frontend_id": self.frontend_id,
            "artifact_kind": self.artifact_kind,
            "source_artifact_id": self.source_artifact_id,
            "source_artifact_kind": self.source_artifact_kind,
            "derivation_phase": self.derivation_phase,
            "phase_status": self.phase_status,
            "lossy": self.lossy,
            "preserved_fields": list(self.preserved_fields),
            "lost_fields": list(self.lost_fields),
            "input_artifacts": list(self.input_artifacts),
            "output_artifacts": list(self.output_artifacts),
            "effect_execution_authorization": self.effect_execution_authorization,
            "semantic_authority": self.semantic_authority,
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": _wire_mapping(
                self.detail,
                path="DerivedCompatibilityArtifact.detail",
            ),
        }


def frontend_capability_evidence_report(
    capability: FrontendCapability | Mapping[str, JsonValue],
    *,
    report_kind: str = "frontend_capability",
) -> EvidenceSurfaceReport:
    """Project a frontend capability declaration into a passive report row."""

    data = _frontend_capability_mapping(capability)
    row = _frontend_capability_row(data)
    supported_waists = tuple(row["supported_waists"])
    summary = {
        "frontend_capability_count": 1,
        "frontend_id": str(data.get("frontend_id") or ""),
        "scope": str(data.get("scope") or ""),
        "capability_status": str(data.get("capability_status") or ""),
        "supported_waists": supported_waists,
        "supported_waist_count": len(supported_waists),
        "compatibility_outputs": tuple(
            str(item) for item in (
                data["compatibility_outputs"] if "compatibility_outputs" in data else ()
            )
        ),
        "phase_names": tuple(
            str(item) for item in (data["phase_names"] if "phase_names" in data else ())
        ),
        "claim_flags": {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=str(data.get("jurisdiction") or ""),
        report_kind=report_kind,
        schema="lawvm.frontend_capability_report.v1",
        truth_claim="frontend capability declaration",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={
            "frontend_id": str(data.get("frontend_id") or ""),
            "scope": str(data.get("scope") or ""),
        },
        filtered_summary=summary,
        rows=(row,),
        rows_truncated=False,
        detail={
            "safe_default": "treat_capability_as_declaration_not_parse_or_replay_authority",
            "forbidden_shortcuts": _FRONTEND_CAPABILITY_FORBIDDEN_SHORTCUTS,
        },
    )


def frontend_capability_matrix_evidence_report(
    capabilities: tuple[FrontendCapability | Mapping[str, JsonValue], ...],
    *,
    jurisdiction: str = "multi",
    report_kind: str = "frontend_capability_matrix",
) -> EvidenceSurfaceReport:
    """Project multiple frontend declarations into one passive status matrix."""

    capability_rows = require_typed_rows(
            capabilities,
            owner="frontend_capability_matrix_evidence_report",
            field_name="capabilities",
            row_types=(FrontendCapability,),
            row_description="frontend capability",
        )
    rows = tuple(
        _frontend_capability_row(_frontend_capability_mapping(capability))
        for capability in capability_rows
    )
    summary = {
        "frontend_capability_count": len(rows),
        "jurisdiction_counts": _counts(str(row.get("jurisdiction") or "") for row in rows),
        "scope_counts": _counts(str(row.get("scope") or "") for row in rows),
        "status_counts": _counts(str(row.get("capability_status") or "") for row in rows),
        "frontend_ids": tuple(str(row.get("frontend_id") or "") for row in rows),
        "supported_waist_counts": {
            str(row.get("frontend_id") or ""): len(tuple(row.get("supported_waists") or ()))
            for row in rows
        },
        "claim_flags": {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction,
        report_kind=report_kind,
        schema="lawvm.frontend_capability_matrix_report.v1",
        truth_claim="frontend capability declarations matrix",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"jurisdiction": jurisdiction},
        filtered_summary=summary,
        rows=rows,
        rows_truncated=False,
        detail={
            "safe_default": "treat_capability_matrix_as_status_declaration_not_execution_authority",
            "forbidden_shortcuts": _FRONTEND_CAPABILITY_FORBIDDEN_SHORTCUTS,
        },
    )


def _frontend_capability_row(data: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    supported_waists = tuple(
        field_name
        for field_name in (
            "has_token_tape",
            "has_annotation_overlay",
            "has_surface_clause",
            "has_enriched_surface",
            "has_resolved_surface",
            "has_clause_ast",
            "has_payload_surface",
            "has_payload_elaboration",
            "has_canonical_effects",
            "has_replay_apply",
            "has_materialization",
            "has_agreement_surface",
        )
        if bool(data.get(field_name))
    )
    return {
        "surface": "frontend_capability",
        "row_id": str(data.get("frontend_id") or ""),
        "subject_id": str(data.get("frontend_id") or ""),
        "capability_status": str(data.get("capability_status") or "reported"),
        "effect_execution_authorization": False,
        "semantic_authority": False,
        "supported_waists": supported_waists,
        "forbidden_shortcuts": _FRONTEND_CAPABILITY_FORBIDDEN_SHORTCUTS,
        **data,
    }


def _frontend_capability_mapping(
    capability: FrontendCapability | Mapping[str, JsonValue],
) -> Mapping[str, JsonValue]:
    if isinstance(capability, FrontendCapability):
        return capability.to_dict()
    if not isinstance(capability, Mapping):
        raise TypeError("FrontendCapability must be a FrontendCapability or mapping")
    return FrontendCapability(
        frontend_id=require_mapping_string(
            capability.get("frontend_id"),
            owner="FrontendCapability",
            field_name="frontend_id",
            required=True,
        ),
        jurisdiction=require_mapping_string(
            capability.get("jurisdiction"),
            owner="FrontendCapability",
            field_name="jurisdiction",
            required=True,
        ),
        scope=require_mapping_string(
            capability.get("scope"),
            owner="FrontendCapability",
            field_name="scope",
            required=True,
        ),
        capability_status=require_mapping_string(
            capability.get("capability_status"),
            owner="FrontendCapability",
            field_name="capability_status",
            required=True,
        ),
        capability_schema=(
            require_mapping_string(
                capability.get("capability_schema"),
                owner="FrontendCapability",
                field_name="capability_schema",
                required=False,
            )
            or "lawvm.frontend_capability.v1"
        ),
        has_token_tape=_mapping_bool(capability, "has_token_tape"),
        has_annotation_overlay=_mapping_bool(capability, "has_annotation_overlay"),
        has_surface_clause=_mapping_bool(capability, "has_surface_clause"),
        has_enriched_surface=_mapping_bool(capability, "has_enriched_surface"),
        has_resolved_surface=_mapping_bool(capability, "has_resolved_surface"),
        has_clause_ast=_mapping_bool(capability, "has_clause_ast"),
        has_payload_surface=_mapping_bool(capability, "has_payload_surface"),
        has_payload_elaboration=_mapping_bool(capability, "has_payload_elaboration"),
        has_canonical_effects=_mapping_bool(capability, "has_canonical_effects"),
        has_replay_apply=_mapping_bool(capability, "has_replay_apply"),
        has_materialization=_mapping_bool(capability, "has_materialization"),
        has_agreement_surface=_mapping_bool(capability, "has_agreement_surface"),
        compatibility_outputs=require_string_sequence(
            capability.get("compatibility_outputs"),
            owner="FrontendCapability",
            field_name="compatibility_outputs",
        ),
        phase_names=require_string_sequence(
            capability.get("phase_names"),
            owner="FrontendCapability",
            field_name="phase_names",
        ),
        caveats=require_string_sequence(
            capability.get("caveats"),
            owner="FrontendCapability",
            field_name="caveats",
        ),
        detail=require_string_key_mapping(
            capability["detail"] if "detail" in capability else {},
            owner="FrontendCapability",
            field_name="detail",
            rule_id=FRONTEND_CAPABILITY_DETAIL_RULE_ID,
        ),
    ).to_dict()


def _mapping_bool(capability: Mapping[str, JsonValue], field_name: str) -> bool:
    value = capability.get(field_name)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise TypeError(f"FrontendCapability.{field_name} must be boolean")
    return value


def _required_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    if not value.strip():
        raise ValueError(f"{field_name} is required")
    return value


def _optional_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    return value


def _string_tuple(field_name: str, values: tuple[str, ...]) -> tuple[str, ...]:
    if isinstance(values, str):
        raise ValueError(f"{field_name} must be a tuple, not a string")
    try:
        normalized = tuple(values)
    except TypeError as exc:
        raise ValueError(f"{field_name} must be iterable") from exc
    if not all(isinstance(value, str) for value in normalized):
        raise TypeError(f"{field_name} must contain only strings")
    return normalized


def _sequence(value: JsonValue | None) -> tuple[JsonValue, ...]:
    if isinstance(value, str):
        return (value,) if value else ()
    if isinstance(value, list | tuple):
        return tuple(value)
    return ()


def _counts(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        if not value:
            continue
        counts[value] = (counts[value] if value in counts else 0) + 1
    return counts


def _wire_mapping(value: Mapping[str, JsonValue] | JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
