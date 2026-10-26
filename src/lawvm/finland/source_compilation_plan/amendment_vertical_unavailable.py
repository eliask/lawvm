"""Unavailable observation terminals for the unit-owned amendment vertical.

Evidence-plane outcomes when normalize/compile member-meaning producers are
poisoned and canonical-stage / compile-derived signal capture is not restored.
Observation only — does not mint mutation or serving authority.
"""

from dataclasses import dataclass

from lawvm.substrate.roots import leaf_hash

_CANONICAL_STAGE_DOMAIN = (
    "fi.amendment_vertical.canonical_stage_unavailable.v0"
)
_SOURCE_GROUP_BINDING_DOMAIN = (
    "fi.amendment_vertical.source_group_binding_unavailable.v0"
)
_ORDINARY_DOSSIER_DOMAIN = (
    "fi.amendment_vertical.ordinary_dossier_observation_unavailable.v0"
)
_COMPILE_SIGNAL_PROFILE_ABSENT_DOMAIN = (
    "fi.amendment_vertical.compile_derived_signal_profile_absent.v0"
)
_MAINTAINED_BINDING_MISSING_DOMAIN = (
    "fi.amendment_vertical.maintained_binding_missing.v0"
)
_OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_DOMAIN = (
    "fi.amendment_vertical.outside_selected_family_compatibility.v0"
)

CANONICAL_STAGE_UNAVAILABLE_FINDING_KIND = (
    "EVID.FI_AMENDMENT_VERTICAL_CANONICAL_STAGE_UNAVAILABLE"
)
COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT_FINDING_KIND = (
    "EVID.FI_AMENDMENT_VERTICAL_COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT"
)
MAINTAINED_BINDING_MISSING_FINDING_KIND = (
    "EVID.FI_AMENDMENT_VERTICAL_MAINTAINED_BINDING_MISSING"
)
OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND = (
    "EVID.FI_AMENDMENT_VERTICAL_OUTSIDE_SELECTED_FAMILY_COMPATIBILITY"
)
SOURCE_GROUP_BINDING_UNAVAILABLE_CODE = (
    "FI_AMENDMENT_VERTICAL_SOURCE_GROUP_BINDING_UNAVAILABLE"
)
ORDINARY_DOSSIER_OBSERVATION_UNAVAILABLE_CODE = (
    "FI_AMENDMENT_VERTICAL_ORDINARY_DOSSIER_OBSERVATION_UNAVAILABLE"
)
MAINTAINED_BINDING_MISSING_CODE = (
    "FI_AMENDMENT_VERTICAL_MAINTAINED_BINDING_MISSING"
)
OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_CODE = (
    "FI_AMENDMENT_VERTICAL_OUTSIDE_SELECTED_FAMILY_COMPATIBILITY"
)


@dataclass(frozen=True, slots=True)
class CanonicalStageUnavailableForAmendmentVerticalV0:
    """Canonical-stage observation withheld under the unit-owned vertical."""

    amendment_id: str
    reason_code: str
    detail: str
    evidence_refs: tuple[str, ...]
    terminal_id: str

    authorizes_mutation: bool = False
    replay_authorized: bool = False
    grants_execution_permit: bool = False

    @staticmethod
    def build(
        *,
        amendment_id: str,
        reason_code: str,
        detail: str,
        evidence_refs: tuple[str, ...] = (),
    ) -> CanonicalStageUnavailableForAmendmentVerticalV0:
        bounded_detail = detail[:400]
        bounded_refs = tuple(ref[:400] for ref in evidence_refs)
        terminal_id = leaf_hash(
            _CANONICAL_STAGE_DOMAIN,
            {
                "amendment_id": amendment_id,
                "reason_code": reason_code,
                "detail": bounded_detail,
                "evidence_refs": bounded_refs,
            },
        )
        return CanonicalStageUnavailableForAmendmentVerticalV0(
            amendment_id=amendment_id,
            reason_code=reason_code,
            detail=bounded_detail,
            evidence_refs=bounded_refs,
            terminal_id=terminal_id,
        )


@dataclass(frozen=True, slots=True)
class SourceGroupBindingUnavailable:
    """Binding sink terminal when canonical stages are unavailable."""

    amendment_id: str
    code: str
    detail: str
    evidence_refs: tuple[str, ...]
    terminal_id: str
    blocking: bool = True

    authorizes_mutation: bool = False
    replay_authorized: bool = False
    grants_execution_permit: bool = False

    @staticmethod
    def build(
        *,
        amendment_id: str,
        detail: str,
        evidence_refs: tuple[str, ...] = (),
        code: str = SOURCE_GROUP_BINDING_UNAVAILABLE_CODE,
    ) -> SourceGroupBindingUnavailable:
        bounded_detail = detail[:400]
        bounded_refs = tuple(ref[:400] for ref in evidence_refs)
        terminal_id = leaf_hash(
            _SOURCE_GROUP_BINDING_DOMAIN,
            {
                "amendment_id": amendment_id,
                "code": code,
                "detail": bounded_detail,
                "evidence_refs": bounded_refs,
            },
        )
        return SourceGroupBindingUnavailable(
            amendment_id=amendment_id,
            code=code,
            detail=bounded_detail,
            evidence_refs=bounded_refs,
            terminal_id=terminal_id,
            blocking=True,
        )


@dataclass(frozen=True, slots=True)
class OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0:
    """Ordinary-dossier observation withheld under the unit-owned vertical."""

    amendment_id: str
    code: str
    detail: str
    evidence_refs: tuple[str, ...]
    terminal_id: str
    blocking: bool = True

    authorizes_mutation: bool = False
    replay_authorized: bool = False
    grants_execution_permit: bool = False

    @property
    def valid(self) -> bool:
        return False

    @staticmethod
    def build(
        *,
        amendment_id: str,
        detail: str,
        evidence_refs: tuple[str, ...] = (),
        code: str = ORDINARY_DOSSIER_OBSERVATION_UNAVAILABLE_CODE,
    ) -> OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0:
        bounded_detail = detail[:400]
        bounded_refs = tuple(ref[:400] for ref in evidence_refs)
        terminal_id = leaf_hash(
            _ORDINARY_DOSSIER_DOMAIN,
            {
                "amendment_id": amendment_id,
                "code": code,
                "detail": bounded_detail,
                "evidence_refs": bounded_refs,
            },
        )
        return OrdinaryCandidateDossierObservationUnavailableForAmendmentVerticalV0(
            amendment_id=amendment_id,
            code=code,
            detail=bounded_detail,
            evidence_refs=bounded_refs,
            terminal_id=terminal_id,
            blocking=True,
        )


@dataclass(frozen=True, slots=True)
class CompileDerivedSignalProfileAbsentForAmendmentVerticalV0:
    """Compile-derived commencement/lifecycle signals are profile-absent.

    Distinguishes withheld compile-signal production from an observed empty
    compile PhaseResult. Fixed-date / temporal-authority inputs already used
    by the checked plan remain separate; this terminal does not mint them.
    """

    amendment_id: str
    reason_code: str
    detail: str
    evidence_refs: tuple[str, ...]
    terminal_id: str

    authorizes_mutation: bool = False
    replay_authorized: bool = False
    grants_execution_permit: bool = False

    @staticmethod
    def build(
        *,
        amendment_id: str,
        reason_code: str = "unit_owned_compile_derived_signal_profile_absent",
        detail: str,
        evidence_refs: tuple[str, ...] = (),
    ) -> CompileDerivedSignalProfileAbsentForAmendmentVerticalV0:
        bounded_detail = detail[:400]
        bounded_refs = tuple(ref[:400] for ref in evidence_refs)
        terminal_id = leaf_hash(
            _COMPILE_SIGNAL_PROFILE_ABSENT_DOMAIN,
            {
                "amendment_id": amendment_id,
                "reason_code": reason_code,
                "detail": bounded_detail,
                "evidence_refs": bounded_refs,
            },
        )
        return CompileDerivedSignalProfileAbsentForAmendmentVerticalV0(
            amendment_id=amendment_id,
            reason_code=reason_code,
            detail=bounded_detail,
            evidence_refs=bounded_refs,
            terminal_id=terminal_id,
        )


@dataclass(frozen=True, slots=True)
class MaintainedSelectedFamilyBindingMissingV0:
    """Maintained selected-family attempt lacked its complete process handoff.

    Typed negative terminal: ``maintained_selected_family_requirement_set``
    membership established the maintained obligation, but the complete
    ``FinlandSelectedFamilyProcessHandoffBundle`` is absent (missing handoff
    or bare staged admission only). Caller outside-profile disclosure and
    optional formula-request custody do not waive the obligation. Does not
    authorize normalize/compile/residual-constructor member meaning or fold.
    """

    amendment_id: str
    parent_id: str
    code: str
    detail: str
    evidence_refs: tuple[str, ...]
    terminal_id: str
    blocking: bool = True

    authorizes_mutation: bool = False
    replay_authorized: bool = False
    grants_execution_permit: bool = False

    @staticmethod
    def build(
        *,
        amendment_id: str,
        parent_id: str,
        detail: str,
        evidence_refs: tuple[str, ...] = (),
        code: str = MAINTAINED_BINDING_MISSING_CODE,
    ) -> MaintainedSelectedFamilyBindingMissingV0:
        bounded_detail = detail[:400]
        bounded_refs = tuple(ref[:400] for ref in evidence_refs)
        terminal_id = leaf_hash(
            _MAINTAINED_BINDING_MISSING_DOMAIN,
            {
                "amendment_id": amendment_id,
                "parent_id": parent_id,
                "code": code,
                "detail": bounded_detail,
                "evidence_refs": bounded_refs,
            },
        )
        return MaintainedSelectedFamilyBindingMissingV0(
            amendment_id=amendment_id,
            parent_id=parent_id,
            code=code,
            detail=bounded_detail,
            evidence_refs=bounded_refs,
            terminal_id=terminal_id,
            blocking=True,
        )


@dataclass(frozen=True, slots=True)
class OutsideSelectedFamilyCompatibilityDispositionV0:
    """Returned outside-profile disposition for retained compatibility.

    Observation only: requirement membership is outside the bounded maintained
    claim. Caller disclosure is recorded and non-authorizing; this carrier does
    not mint mutation, serving, or migrated unit authority.
    """

    amendment_id: str
    parent_id: str
    code: str
    detail: str
    evidence_refs: tuple[str, ...]
    terminal_id: str
    explicit_outside_selected_family_compatibility: bool
    blocking: bool = False

    authorizes_mutation: bool = False
    replay_authorized: bool = False
    grants_execution_permit: bool = False

    @staticmethod
    def build(
        *,
        amendment_id: str,
        parent_id: str,
        detail: str,
        explicit_outside_selected_family_compatibility: bool,
        evidence_refs: tuple[str, ...] = (),
        code: str = OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_CODE,
    ) -> OutsideSelectedFamilyCompatibilityDispositionV0:
        bounded_detail = detail[:400]
        bounded_refs = tuple(ref[:400] for ref in evidence_refs)
        terminal_id = leaf_hash(
            _OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_DOMAIN,
            {
                "amendment_id": amendment_id,
                "parent_id": parent_id,
                "code": code,
                "detail": bounded_detail,
                "evidence_refs": bounded_refs,
                "explicit_outside_selected_family_compatibility": (
                    explicit_outside_selected_family_compatibility
                ),
            },
        )
        return OutsideSelectedFamilyCompatibilityDispositionV0(
            amendment_id=amendment_id,
            parent_id=parent_id,
            code=code,
            detail=bounded_detail,
            evidence_refs=bounded_refs,
            terminal_id=terminal_id,
            explicit_outside_selected_family_compatibility=(
                explicit_outside_selected_family_compatibility
            ),
            blocking=False,
        )
