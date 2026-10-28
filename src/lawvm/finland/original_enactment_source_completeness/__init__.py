"""Original-enactment source-completeness join for Finnish 2023/127.

Producer connections only. The account this package can construct stays OPEN.
It does not close J4, mint a checked origin, or supply selected legal state.
"""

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
    original_enactment_universe,
)

__all__ = (
    "CompletenessComputationDisposition",
    "CompletenessOutcome",
    "CompletenessRowTerminal",
    "DenominatorRow",
    "FamilyCheckRefusal",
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
    "PopulationRecord",
    "ProposedContentFamilyValue",
    "ProposedFamilyValueKind",
    "RemainderRow",
    "RoleByteOffer",
    "bind_original_enactment_read",
    "check_original_enactment_source_completeness",
    "compute_original_enactment_source_completeness",
    "fi_original_enactment_source_w3a_primary_v0",
    "offered_revision_identity_is_prefix",
    "original_enactment_universe",
    "select_original_enactment_sources",
)
