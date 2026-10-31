"""Original-enactment source-completeness join for Finnish 2023/127.

The account reports ``SOURCE_DENOMINATOR_ACCOUNTED`` only when the complete
predicate holds. It does not close J4, mint a checked origin, or supply
selected legal state. J1 stays open.

Span projection surface for a later source-span consumer:
``InlinePreservedParagraphContribution.spans`` (``SourceTextSpan``).
"""

from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceAssessment,
    AbsenceCompartmentStatus,
    AbsenceLocatorSource,
    assess_original_enactment_absence,
)
from lawvm.finland.original_enactment_source_completeness.account import (
    CompletenessComputationDisposition,
    CompletenessOutcome,
    CompletenessRowTerminal,
    DenominatorRow,
    FamilyCheckRefusal,
    OriginalEnactmentCompletenessComputation,
    OriginalEnactmentSourceCompletenessAccount,
    PopulationRecord,
    RemainderRow,
)
from lawvm.finland.original_enactment_source_completeness.content_families import (
    ExclusionListContribution,
    InlinePreservedParagraphContribution,
    OperativeTableContribution,
    SourceSpanRole,
    SourceTextSpan,
)
from lawvm.finland.original_enactment_source_completeness.check import (
    OriginalEnactmentCompletenessViolation,
    check_original_enactment_source_completeness,
)
from lawvm.finland.original_enactment_source_completeness.compute import (
    OriginalEnactmentCompletenessRequest,
    ProposedContentFamilyValue,
    ProposedFamilyValueKind,
    RoleByteOffer,
    compute_original_enactment_source_completeness,
    offered_revision_identity_is_prefix,
)
from lawvm.finland.original_enactment_source_completeness.requirement import (
    OriginalEnactmentRequirementVariant,
    OriginalEnactmentSourceRequirement,
    OriginalEnactmentSourceRequirementSet,
    fi_original_enactment_source_w3a_primary_v0,
    original_enactment_requirements_for_work,
)
from lawvm.finland.original_enactment_source_completeness.selected_read import (
    OriginalEnactmentReadAccount,
    OriginalEnactmentReadAttempt,
    bind_original_enactment_read,
)
from lawvm.finland.original_enactment_source_completeness.selection import (
    OriginalEnactmentSelectionOutcome,
    select_original_enactment_sources,
)
from lawvm.finland.original_enactment_source_completeness.universe import (
    OriginalEnactmentUniverse,
    OriginalEnactmentUniverseMember,
    observed_original_enactment_universe,
    original_enactment_universe,
)

__all__ = (
    "AbsenceAssessment",
    "AbsenceCompartmentStatus",
    "AbsenceLocatorSource",
    "CompletenessComputationDisposition",
    "CompletenessOutcome",
    "CompletenessRowTerminal",
    "DenominatorRow",
    "ExclusionListContribution",
    "FamilyCheckRefusal",
    "InlinePreservedParagraphContribution",
    "OriginalEnactmentCompletenessComputation",
    "OriginalEnactmentCompletenessRequest",
    "OriginalEnactmentCompletenessViolation",
    "OriginalEnactmentReadAccount",
    "OriginalEnactmentReadAttempt",
    "OriginalEnactmentRequirementVariant",
    "OriginalEnactmentSelectionOutcome",
    "OriginalEnactmentSourceCompletenessAccount",
    "OriginalEnactmentSourceRequirement",
    "OriginalEnactmentSourceRequirementSet",
    "OriginalEnactmentUniverse",
    "OriginalEnactmentUniverseMember",
    "OperativeTableContribution",
    "PopulationRecord",
    "ProposedContentFamilyValue",
    "ProposedFamilyValueKind",
    "RemainderRow",
    "RoleByteOffer",
    "SourceSpanRole",
    "SourceTextSpan",
    "assess_original_enactment_absence",
    "bind_original_enactment_read",
    "check_original_enactment_source_completeness",
    "compute_original_enactment_source_completeness",
    "fi_original_enactment_source_w3a_primary_v0",
    "observed_original_enactment_universe",
    "offered_revision_identity_is_prefix",
    "original_enactment_requirements_for_work",
    "original_enactment_universe",
    "select_original_enactment_sources",
)
