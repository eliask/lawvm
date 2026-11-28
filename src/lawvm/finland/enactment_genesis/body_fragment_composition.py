"""Scoped original BODY programme composition (cuts 2–4 + join).

The qualified default receives every declared original BODY section before
filtering, validates its admitted legal contribution under the construction
profile, and binds complete members/temporal claims to one Source5 account.
This is exact-source qualification of original 2023/127; it is not general
language coverage. Existing source constructions or reviewed source-bound
evidence must replace that qualification before a broader coverage claim.
Historical plain-five, Source4 and J3 profiles remain explicit and byte exact.

Emission remains BANK. Does **not** mint ``CheckedFinlandBaseOrigin``, a
full-work legal origin, timeless ``LegalStateValue``, or dated
``BaseHistoryOrigin``. Observation ``Produced`` plus an empty local violation
tuple is never sufficient for a positive composition arm.
"""

import contextvars
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, cast

from lawvm.core.address_closed_legal_state import (
    AddressClosedCandidate, AddressClosedLocus, AddressClosedProfile,
    AdmittedContentComponent, AdmittedContentKind, CompartmentParent, LocusParent,
    address_closed_profile_refusals,
)
from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.base_source_set.compartments import BaseCompartmentKind
from lawvm.finland.base_source_set.check import check_finland_base_source_set
from lawvm.finland.enactment_genesis.account import (
    BoundedContentBankClaim,
    EnactmentGenesisOutcome,
    FinlandEnactmentGenesisComputation,
    GenesisMemberTerminal,
    PlainSectionContentContribution,
    SourceOccurrenceTerminal,
)
from lawvm.finland.enactment_genesis.request import (
    FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1,
    FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1,
    FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
    FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
    FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
    FinlandEnactmentGenesisRequest,
)
from lawvm.substrate.roots import RootError, leaf_hash, set_root

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.check import (
        EnactmentGenesisCheckFinding,
        EnactmentGenesisCheckResult,
    )
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        FragmentProgrammeClaimComputation,
        SpanSupersessionRecord,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumption,
        _OriginalBodyInputs, _OriginalSectionInput,
    )

# Locus-order relation id; not a construction profile.
FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1 = (
    "fi_plain_section_fragment_locus_order_v1"
)
FI_ORIGINAL_BODY_SECTION_LOCUS_ORDER_V1 = "fi_original_body_section_locus_order_v1"
# Banked upstream relation ids — no in-lane typed owner yet.
MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION = (
    "missing_source_owned_temporal_claim_relation"
)
MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION = (
    "missing_genesis_grouping_dependency_relation"
)
MISSING_EMPTY_CLAIM_EVIDENCE = "missing_empty_claim_evidence"
GROUPING_DEPENDENCY_MISSING_SEMANTICS = "missing_semantics"
GROUPING_DEPENDENCY_EVIDENCED_EMPTY_NA = "evidenced_empty_na"

# Declared BSS↔fragment profile pairing (compatibility relation, not string eq).
FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_V1 = (
    "fi_fragment_composition_profile_pairing_v1:"
    f"{FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0}+"
    f"{FI_PLAIN_DIRECT_SECTION_CONTENT_V1}+"
    f"{FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1}+"
    f"{FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1}+"
    f"{FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1}+"
    f"{FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1}"
)
FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_HEADING_OPTIONAL_V1 = (
    "fi_fragment_composition_profile_pairing_heading_optional_v1:"
    f"{FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0}+"
    f"{FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1}+"
    f"{FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1}+"
    f"{FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1}+"
    f"{FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1}+"
    f"{FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1}"
)

MULTI_TRANSPARENT_CARRIER_WITHHELD = (
    "fi_plain_section_fragment_multi_transparent_carrier_withheld"
)
FRAGMENT_COMPARTMENT_ROOT_ID = "fragment_compartment_root"


class FragmentCompartmentDisposition(StrEnum):
    INCLUDED_LEGAL = "included-legal"
    EVIDENCE_ONLY = "evidence-only"
    PUBLICATION_ONLY = "publication-only"
    OUTSIDE_SCOPED_PRODUCT = "outside-scoped-product"
    UNAVAILABLE = "unavailable"
    UNCLASSIFIED = "unclassified"
    CONTRADICTED = "contradicted"


class FragmentElaborationOutcome(StrEnum):
    PRODUCED = "FragmentElaborationProduced"
    WITHHELD = "FragmentElaborationWithheld"
    UNAVAILABLE = "FragmentElaborationUnavailable"
    CONTRADICTED = "FragmentElaborationContradicted"


class ContributionConstructionOutcome(StrEnum):
    PRODUCED = "ContributionConstructionProduced"
    WITHHELD = "ContributionConstructionWithheld"
    UNAVAILABLE = "ContributionConstructionUnavailable"
    CONTRADICTED = "ContributionConstructionContradicted"


class ProgrammeClosureOutcome(StrEnum):
    PRODUCED = "ProgrammeClosureProduced"
    WITHHELD = "ProgrammeClosureWithheld"
    UNAVAILABLE = "ProgrammeClosureUnavailable"
    CONTRADICTED = "ProgrammeClosureContradicted"


class FragmentCompositionOutcome(StrEnum):
    PRODUCED = "FragmentCompositionProduced"
    WITHHELD = "FragmentCompositionWithheld"
    UNAVAILABLE = "FragmentCompositionUnavailable"
    CONTRADICTED = "FragmentCompositionContradicted"
    OBSERVATION_ONLY_CONTINUATION = (
        "FragmentCompositionObservationOnlyContinuation"
    )


class FragmentTemporalClaimKind(StrEnum):
    """Source-owned temporal/applicability claim at cut 4 (not occupancy)."""

    REPRESENTED_UNRESOLVED = "represented_unresolved"
    EVIDENCED_EMPTY_NA = "evidenced_empty_na"
    MISSING_SEMANTICS = "missing_semantics"
    SOURCE_FIXED_DATE_RETAINED = "source_fixed_date_retained"
    SOURCE_FIXED_DATE_EXPIRY = "source_fixed_date_expiry"


class FragmentCompositionCheckViolation(StrEnum):
    PROFILE_PAIRING_MISMATCH = "fragment_profile_pairing_mismatch"
    SUBJECT_IDENTITY_MISMATCH = "fragment_subject_identity_mismatch"
    CUT1_BSS_CHECK_FAILED = "fragment_cut1_bss_check_failed"
    CUT2_CHECK_FAILED = "fragment_cut2_check_failed"
    CUT3_CHECK_FAILED = "fragment_cut3_check_failed"
    CUT4_CHECK_FAILED = "fragment_cut4_check_failed"
    CARRIER_CARDINALITY = "fragment_carrier_cardinality"
    LOCUS_POPULATION = "fragment_locus_population"
    LOCUS_ORDER = "fragment_locus_order"
    LOCUS_PARENT = "fragment_locus_parent"
    LOCUS_SEGMENT = "fragment_locus_segment"
    ASSIGNMENT_COVERAGE = "fragment_assignment_coverage"
    EXTRA_LOCUS = "fragment_extra_locus"
    COMPARTMENT_DISPOSITION = "fragment_compartment_disposition"
    STRUCTURAL_DENOMINATOR_SHRUNK = "fragment_structural_denominator_shrunk"
    GAP_AS_ABSENCE = "fragment_gap_as_absence"
    INT_P_BANK_MISMATCH = "fragment_int_p_bank_mismatch"
    LEGAL_VALUE_ROOT_MISMATCH = "fragment_legal_value_root_mismatch"
    LEGAL_CONSTRUCTION_PROFILE_REFUSED = "original_body_legal_construction_profile_refused"
    BINDING_ROOT_MISMATCH = "fragment_binding_root_mismatch"
    SUPPORT_ROOT_MISMATCH = "fragment_support_root_mismatch"
    EVIDENCE_ROOT_MISMATCH = "fragment_evidence_root_mismatch"
    CUT3_RESULT_ROOT_MISMATCH = "fragment_cut3_result_root_mismatch"
    PROGRAMME_EXACT_ROOT_MISMATCH = "fragment_programme_exact_root_mismatch"
    PROGRAMME_MEMBER_CARDINALITY = "fragment_programme_member_cardinality"
    PROGRAMME_CROSSWALK = "fragment_programme_crosswalk"
    TEMPORAL_CLAIM_MISSING = "fragment_temporal_claim_missing"
    TEMPORAL_EMPTY_UNEVIDENCED = "fragment_temporal_empty_unevidenced"
    TEMPORAL_CONTINGENCY_WITHOUT_SOURCE = (
        "fragment_temporal_contingency_without_source"
    )
    GROUPING_DEPENDENCY_MISSING = "fragment_grouping_dependency_missing"
    ASSIGNMENT_LOCUS_UNBOUND = "fragment_assignment_locus_unbound"
    INTERMEDIATE_ROOT_MISMATCH = "fragment_intermediate_root_mismatch"
    OCCUPANCY_ASSERTED = "fragment_occupancy_asserted"
    LEGAL_STATE_VALUE_EMITTED = "fragment_legal_state_value_emitted"
    BASE_HISTORY_ORIGIN_EMITTED = "fragment_base_history_origin_emitted"
    CHECKED_ORIGIN_MINTED = "fragment_checked_origin_minted"
    CHECKED_FRAGMENT_REFERENCE_MINTED = (
        "fragment_checked_fragment_reference_minted"
    )
    WRAPPER_SUBSTITUTE_PATH = "fragment_wrapper_substitute_path"
    FOREIGN_CUT_RESULT_SPLICE = "fragment_foreign_cut_result_splice"
    UPSTREAM_CHECK_FAILED = "fragment_upstream_check_failed"
    CONTRIBUTION_PRODUCT_MISMATCH = "fragment_contribution_product_mismatch"
    ACCOUNT_ROOT_MISMATCH = "fragment_account_root_mismatch"
    CLAIM_ROOT_MISMATCH = "fragment_claim_root_mismatch"
    OUTCOME_INCONSISTENT = "fragment_outcome_inconsistent"
    OBSERVATION_PRODUCED_AS_JOIN = "fragment_observation_produced_as_join"
    MULTI_CARRIER_ACCEPTED = "fragment_multi_carrier_accepted"
    PLACEMENT_CLEARED_WITHOUT_LOCUS = (
        "fragment_placement_cleared_without_locus"
    )
    PLANE_CROSSING = "fragment_plane_crossing"
    COMMITMENT_CYCLE = "fragment_commitment_cycle"
    WHOLE_WORK_ORIGINAL_MISMATCH = "fragment_whole_work_original_mismatch"
    SOURCE_OWNED_CLOSURE_MISMATCH = "fragment_source_owned_closure_mismatch"


# --- Carriers ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FragmentCompartmentDispositionRow:
    compartment: BaseCompartmentKind
    disposition: FragmentCompartmentDisposition
    disposition_root: str


@dataclass(frozen=True, slots=True)
class FragmentLocusRow:
    locus_id: str
    parent_locus_id: str | None
    segment_kind: str
    contribution_key: str | None
    source_section_occurrence_id: str | None
    order_ordinal: int | None
    locus_root: str


@dataclass(frozen=True, slots=True)
class FragmentCandidateAssignmentRow:
    contribution_key: str
    locus_id: str
    source_section_occurrence_id: str
    content_value_root: str
    assignment_root: str


@dataclass(frozen=True, slots=True)
class _FragmentSourcePopulation:
    """Local cut-2 source requirements, before a candidate account exists."""

    outcome: FragmentElaborationOutcome
    carrier_ids: tuple[str, ...]
    contributions: tuple[PlainSectionContentContribution | FragmentCandidateAssignmentRow, ...]
    withhold_rule_id: str | None

    @property
    def carrier_id(self) -> str | None:
        return self.carrier_ids[0] if len(self.carrier_ids) == 1 else None


@dataclass(frozen=True, slots=True)
class FragmentElaborationAccount:
    profile_id: str
    locus_order_relation_id: str
    qualifying_carrier_count: int
    qualifying_carrier_candidate_id: str | None
    withhold_rule_id: str | None
    compartment_rows: tuple[FragmentCompartmentDispositionRow, ...]
    loci: tuple[FragmentLocusRow, ...]
    assignments: tuple[FragmentCandidateAssignmentRow, ...]
    ordered_contribution_keys: tuple[str, ...]
    structural_occurrence_count: int
    int_p_contribution_count: int
    int_p_bank_root: str
    interpretation_observation_root: str
    unresolved_external_placement_cleared: bool
    frontier_notes: tuple[str, ...]
    account_root: str


@dataclass(frozen=True, slots=True)
class FragmentElaborationComputation:
    profile_id: str
    outcome: FragmentElaborationOutcome
    account: FragmentElaborationAccount
    elaboration_root: str | None
    checker_subject_root: str
    check_result_root: str
    check_violations: tuple[FragmentCompositionCheckViolation, ...]


@dataclass(frozen=True, slots=True)
class GenesisContributionProduct:
    construction_profile_id: str
    work_id: str
    claimed_scope: str
    legal_value_root: str
    support_root: str
    evidence_root: str
    binding_root: str
    unresolved_external_placement: bool
    unresolved_temporal_applicability: bool
    identity_outside_profile: bool
    occupancy_asserted: bool
    contribution_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ContributionConstructionComputation:
    profile_id: str
    outcome: ContributionConstructionOutcome
    product: GenesisContributionProduct | None
    checker_subject_root: str
    check_result_root: str
    check_violations: tuple[FragmentCompositionCheckViolation, ...]
    construction_root: str | None


@dataclass(frozen=True, slots=True)
class FragmentProgrammeMemberRow:
    member_id: str
    contribution_key: str
    source_section_occurrence_id: str
    content_value_root: str
    revision_id: str
    member_root: str


@dataclass(frozen=True, slots=True)
class FragmentProgrammeCrosswalkRow:
    source_section_occurrence_id: str
    member_id: str
    contribution_key: str
    crosswalk_root: str


@dataclass(frozen=True, slots=True)
class FragmentTemporalClaimRow:
    member_id: str
    claim_kind: FragmentTemporalClaimKind
    claim_root: str
    # Required non-None for EVIDENCED_EMPTY_NA; None when semantics are missing.
    evidence_root: str | None


@dataclass(frozen=True, slots=True)
class ExactProgrammeCommitment:
    programme_profile_id: str
    enactment_genesis_programme_exact_root: str
    members: tuple[FragmentProgrammeMemberRow, ...]
    crosswalk: tuple[FragmentProgrammeCrosswalkRow, ...]
    temporal_claims: tuple[FragmentTemporalClaimRow, ...]
    grouping_dependency_disposition: str
    grouping_dependency_evidence_root: str | None
    genesis_contribution_legal_value_root: str
    genesis_contribution_binding_root: str
    cut3_check_result_root: str
    bss_claim_root: str
    bss_source_set_root: str | None
    observation_account_root: str


@dataclass(frozen=True, slots=True)
class ProgrammeClosureComputation:
    profile_id: str
    outcome: ProgrammeClosureOutcome
    commitment: ExactProgrammeCommitment | None
    checker_subject_root: str
    check_result_root: str
    check_violations: tuple[FragmentCompositionCheckViolation, ...]
    closure_root: str | None


@dataclass(frozen=True, slots=True)
class BodyFragmentCompositionAccount:
    composition_profile_id: str
    profile_pairing_id: str
    work_id: str
    cut1_bss_outcome: str
    cut2_outcome: FragmentElaborationOutcome
    cut3_outcome: ContributionConstructionOutcome
    cut4_outcome: ProgrammeClosureOutcome
    frontier_notes: tuple[str, ...]
    observation_genesis_outcome: str
    observation_programme_root: str | None
    int_p_bank_root: str
    # Explicit non-mint fields (always null / false on this candidate).
    checked_finland_base_origin: None
    checked_fragment_reference: None
    legal_state_value: None
    base_history_origin: None
    account_root: str


@dataclass(frozen=True, slots=True)
class SourceOwnedTemporalFact:
    """One retained temporal fact from the source-construction owner.

    A fixed date is not an effective state. A represented condition keeps
    its classification and withholds the query that would need its value.
    """

    claim_kind: FragmentTemporalClaimKind
    evidence_root: str
    section_eid: str | None
    retained_classification: str | None
    calendar_date: str | None

    def __post_init__(self) -> None:
        if self.claim_kind in (
            FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED,
            FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY,
        ):
            if (
                not self.calendar_date
                or not self.evidence_root
                or self.retained_classification is not None
            ):
                raise ValueError("source fixed date fact is incomplete")
            return
        if self.claim_kind is FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED:
            if (
                not self.retained_classification
                or not self.evidence_root
                or self.calendar_date is not None
            ):
                raise ValueError("represented condition fact is incomplete")
            return
        raise ValueError("source-owned fact kind is not retained")


@dataclass(frozen=True, slots=True)
class SourceOwnedGroupingFact:
    """One retained grouping classification from the source-construction account.

    Not a calendar date, a commencement, or an effective state. It is not a
    represented condition and it does not close the grouping arm.
    """

    evidence_root: str
    section_eid: str | None
    retained_classification: str

    claims_effective_state: ClassVar[bool] = False
    claims_commencement: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.evidence_root) is not str or not self.evidence_root:
            raise ValueError("source-owned grouping fact is incomplete")
        if type(self.retained_classification) is not str or not self.retained_classification:
            raise ValueError("source-owned grouping fact is incomplete")
        if self.section_eid is not None and type(self.section_eid) is not str:
            raise ValueError("source-owned grouping fact is incomplete")


@dataclass(frozen=True, slots=True)
class SourceOwnedNamedResidual:
    """One named residual already kept on the source-construction account.

    Not a calendar date, a commencement, an effective state, or a proved
    vacancy. It is not a represented condition and it is not a grouping fact.
    """

    residual_id: str
    locus_section_eid: str | None
    residual_root: str

    claims_effective_state: ClassVar[bool] = False
    claims_commencement: ClassVar[bool] = False
    proved_vacancy: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.residual_id) is not str or not self.residual_id:
            raise ValueError("source-owned named residual is incomplete")
        if type(self.residual_root) is not str or not self.residual_root:
            raise ValueError("source-owned named residual is incomplete")
        if self.locus_section_eid is not None and type(self.locus_section_eid) is not str:
            raise ValueError("source-owned named residual is incomplete")


@dataclass(frozen=True, slots=True)
class SourceOwnedFurnitureFact:
    """One retained furniture classification from the source-construction account.

    Not a calendar date, a commencement, or an effective state. The signing
    classification is issuance. It is not a represented condition, a grouping
    fact, or a named residual.
    """

    evidence_root: str
    section_eid: str | None
    retained_classification: str

    claims_effective_state: ClassVar[bool] = False
    claims_commencement: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.evidence_root) is not str or not self.evidence_root:
            raise ValueError("source-owned furniture fact is incomplete")
        if type(self.retained_classification) is not str or not self.retained_classification:
            raise ValueError("source-owned furniture fact is incomplete")
        if self.section_eid is not None and type(self.section_eid) is not str:
            raise ValueError("source-owned furniture fact is incomplete")


@dataclass(frozen=True, slots=True)
class SourceOwnedProgrammeClosure:
    """Side projection of a source-construction account.

    ``closed`` records that the owner produced the population with no
    residual. An account that is not produced may still carry an admitted
    fixed date, represented conditions, retained grouping classifications,
    the named residuals that account already keeps, and the furniture
    classifications that account already keeps. Those conditions, grouping
    facts, and furniture facts have no calendar date. A residual is not a
    calendar date. Signing is issuance, not commencement.
    ``claims_effective_state`` stays false. The checked origin stays
    unset. The value query stays withheld. A residual stays visible as a
    closure that is not closed, and as its own named row. An unclosed
    closure does not keep the grouping-arm owner rows.
    """

    closed: bool
    claims_effective_state: bool
    checked_finland_base_origin: None
    value_query_withheld: bool
    fixed_dates: tuple[SourceOwnedTemporalFact, ...]
    represented_conditions: tuple[SourceOwnedTemporalFact, ...]
    grouping_facts: tuple[SourceOwnedGroupingFact, ...]
    named_residuals: tuple[SourceOwnedNamedResidual, ...]
    furniture_facts: tuple[SourceOwnedFurnitureFact, ...]
    applicability_relation_id: str
    grouping_disposition: str
    grouping_evidence_root: str | None
    owner_profile_id: str | None
    owner_account_root: str | None

    def __post_init__(self) -> None:
        if self.claims_effective_state is not False:
            raise ValueError("source-owned closure does not claim an effective state")
        if self.checked_finland_base_origin is not None:
            raise ValueError("source-owned closure does not mint a checked origin")
        if self.value_query_withheld is not True:
            raise ValueError("source-owned value query stays withheld")
        if type(self.grouping_facts) is not tuple or any(
            type(fact) is not SourceOwnedGroupingFact for fact in self.grouping_facts
        ):
            raise ValueError("source-owned grouping facts have the wrong species")
        if type(self.named_residuals) is not tuple or any(
            type(row) is not SourceOwnedNamedResidual for row in self.named_residuals
        ):
            raise ValueError("source-owned named residuals have the wrong species")
        if type(self.furniture_facts) is not tuple or any(
            type(row) is not SourceOwnedFurnitureFact for row in self.furniture_facts
        ):
            raise ValueError("source-owned furniture facts have the wrong species")
        if self.closed:
            if (
                not self.fixed_dates
                or self.owner_profile_id is None
                or self.owner_account_root is None
                or self.grouping_evidence_root is None
            ):
                raise ValueError("closed source-owned programme lacks owner evidence")
            return
        if (
            self.owner_profile_id is not None
            or self.owner_account_root is not None
            or self.grouping_evidence_root is not None
        ):
            raise ValueError("withheld source-owned programme retains owner rows")
        if any(
            type(fact) is not SourceOwnedTemporalFact or fact.calendar_date is not None
            for fact in self.represented_conditions
        ):
            raise ValueError("represented condition contributes a date")


@dataclass(frozen=True, slots=True)
class FinlandBaseBodyFragmentComputation:
    """Scoped body-fragment composition candidate (not a full-work origin)."""

    composition_profile_id: str
    request: FinlandEnactmentGenesisRequest
    observation_genesis: FinlandEnactmentGenesisComputation
    cut2: FragmentElaborationComputation
    cut3: ContributionConstructionComputation
    cut4: ProgrammeClosureComputation
    outcome: FragmentCompositionOutcome
    account: BodyFragmentCompositionAccount
    composition_root: str | None
    claim_root: str
    checker_subject_root: str
    check_result_root: str
    check_violations: tuple[FragmentCompositionCheckViolation, ...]
    # One canonical claim account, received independently at each boundary.
    fpcp: "FragmentProgrammeClaimComputation | None"
    # Programme receipt of the observation genesis. Not an origin mint and
    # not an input of the composition account or claim roots.
    whole_work_original: "WholeWorkOriginalConsumption"
    @property
    def source_construction_account(self) -> "FragmentProgrammeClaimAccount | None":
        """The current source owner, shared with cut-4 and citation."""
        from lawvm.finland.enactment_genesis.fragment_programme_claims import (
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
        )

        if (
            self.fpcp is not None
            and self.fpcp.profile_id
            in (
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
            )
        ):
            return self.fpcp.account
        return None

    @property
    def source_owned_closure(self) -> SourceOwnedProgrammeClosure:
        """A view of the single account; receiving still runs its owner."""
        account = self.source_construction_account
        if account is None or self.fpcp is None or self.check_violations or self.fpcp.check_violations:
            return _withheld_source_owned_closure()
        return _source_owned_closure_from_account(account, profile_read=True)

    @property
    def sentence3_supersession_observation(self) -> "SpanSupersessionRecord | None":
        account = self.source_construction_account
        if account is None or self.fpcp is None or self.check_violations or self.fpcp.check_violations:
            return None
        return account.span_supersession


# --- Root constructors (shared by producer + independent checker) ------------


def fragment_compartment_disposition_root_for(
    *,
    compartment: BaseCompartmentKind,
    disposition: FragmentCompartmentDisposition,
    profile_id: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.compartment_disposition",
        {
            "compartment": str(compartment),
            "disposition": str(disposition),
            "profile_id": profile_id,
        },
    )


def fragment_locus_root_for(
    *,
    locus_id: str,
    parent_locus_id: str | None,
    segment_kind: str,
    contribution_key: str | None,
    source_section_occurrence_id: str | None,
    order_ordinal: int | None,
    relation_id: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.locus",
        {
            "locus_id": locus_id,
            "parent_locus_id": parent_locus_id,
            "segment_kind": segment_kind,
            "contribution_key": contribution_key,
            "source_section_occurrence_id": source_section_occurrence_id,
            "order_ordinal": order_ordinal,
            "relation_id": relation_id,
        },
    )


def fragment_assignment_root_for(
    *,
    contribution_key: str,
    locus_id: str,
    source_section_occurrence_id: str,
    content_value_root: str,
    profile_id: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.assignment",
        {
            "contribution_key": contribution_key,
            "locus_id": locus_id,
            "source_section_occurrence_id": source_section_occurrence_id,
            "content_value_root": content_value_root,
            "profile_id": profile_id,
        },
    )


def fragment_elaboration_account_root_for(
    *,
    profile_id: str,
    locus_order_relation_id: str,
    qualifying_carrier_count: int,
    qualifying_carrier_candidate_id: str | None,
    withhold_rule_id: str | None,
    compartment_rows: tuple[FragmentCompartmentDispositionRow, ...],
    loci: tuple[FragmentLocusRow, ...],
    assignments: tuple[FragmentCandidateAssignmentRow, ...],
    ordered_contribution_keys: tuple[str, ...],
    structural_occurrence_count: int,
    int_p_contribution_count: int,
    int_p_bank_root: str,
    interpretation_observation_root: str,
    unresolved_external_placement_cleared: bool,
    frontier_notes: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.body_fragment.elaboration_account",
        {
            "profile_id": profile_id,
            "locus_order_relation_id": locus_order_relation_id,
            "qualifying_carrier_count": qualifying_carrier_count,
            "qualifying_carrier_candidate_id": qualifying_carrier_candidate_id,
            "withhold_rule_id": withhold_rule_id,
            "compartment_rows": [
                {
                    "compartment": str(row.compartment),
                    "disposition": str(row.disposition),
                    "disposition_root": row.disposition_root,
                }
                for row in compartment_rows
            ],
            "loci": [
                {
                    "locus_id": row.locus_id,
                    "parent_locus_id": row.parent_locus_id,
                    "segment_kind": row.segment_kind,
                    "contribution_key": row.contribution_key,
                    "source_section_occurrence_id": (
                        row.source_section_occurrence_id
                    ),
                    "order_ordinal": row.order_ordinal,
                    "locus_root": row.locus_root,
                }
                for row in loci
            ],
            "assignments": [
                {
                    "contribution_key": row.contribution_key,
                    "locus_id": row.locus_id,
                    "source_section_occurrence_id": (
                        row.source_section_occurrence_id
                    ),
                    "content_value_root": row.content_value_root,
                    "assignment_root": row.assignment_root,
                }
                for row in assignments
            ],
            "ordered_contribution_keys": list(ordered_contribution_keys),
            "structural_occurrence_count": structural_occurrence_count,
            "int_p_contribution_count": int_p_contribution_count,
            "int_p_bank_root": int_p_bank_root,
            "interpretation_observation_root": interpretation_observation_root,
            "unresolved_external_placement_cleared": (
                unresolved_external_placement_cleared
            ),
            "frontier_notes": list(frontier_notes),
        },
    )


def fragment_elaboration_root_for(
    *,
    request_root: str,
    account_root: str,
    outcome: FragmentElaborationOutcome,
    profile_id: str = FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
) -> str:
    return leaf_hash(
        "fi.body_fragment.elaboration",
        {
            "request_root": request_root,
            "account_root": account_root,
            "outcome": str(outcome),
            "profile_id": profile_id,
        },
    )


def genesis_contribution_legal_value_root_for(
    *,
    construction_profile_id: str,
    work_id: str,
    claimed_scope: str,
    compartment_terminals: tuple[tuple[str, str], ...],
    content_value_roots: tuple[str, ...],
    locus_topology: tuple[tuple[str | None, str, int | None], ...],
    assignment_contents: tuple[tuple[int, str], ...],
) -> str:
    """Legal-value equality under W-evidence (revision/occurrence-free).

    Hashes construction profile, work, claimed semantic scope, compartment
    terminals, ordered content cores, and locus parent/segment/order plus
    ordered content assignments. Omits source revision ids, occurrence ids,
    contribution keys, Int-P bank/support/evidence, and checker subjects.
    """
    return leaf_hash(
        "fi.body_fragment.genesis_contribution_legal_value",
        {
            "construction_profile_id": construction_profile_id,
            "work_id": work_id,
            "claimed_scope": claimed_scope,
            "compartment_terminals": [
                list(item) for item in compartment_terminals
            ],
            "content_value_roots": list(content_value_roots),
            "locus_topology": [list(item) for item in locus_topology],
            "assignment_contents": [list(item) for item in assignment_contents],
        },
    )


def genesis_contribution_support_root_for(
    *,
    contribution_keys: tuple[str, ...],
    int_p_bank_root: str,
    mapping_support_marker: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.genesis_contribution_support",
        {
            "contribution_keys": list(contribution_keys),
            "int_p_bank_root": int_p_bank_root,
            "mapping_support_marker": mapping_support_marker,
        },
    )


def genesis_contribution_evidence_root_for(
    *,
    interpretation_observation_root: str,
    structural_occurrence_count: int,
    frontier_notes: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.body_fragment.genesis_contribution_evidence",
        {
            "interpretation_observation_root": interpretation_observation_root,
            "structural_occurrence_count": structural_occurrence_count,
            "frontier_notes": list(frontier_notes),
        },
    )


def genesis_contribution_binding_root_for(
    *,
    legal_value_root: str,
    support_root: str,
    evidence_root: str,
    unresolved_external_placement: bool,
    unresolved_temporal_applicability: bool,
    work_id: str,
    construction_profile_id: str,
    occurrence_binding_leaves: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.body_fragment.genesis_contribution_binding",
        {
            "legal_value_root": legal_value_root,
            "support_root": support_root,
            "evidence_root": evidence_root,
            "unresolved_external_placement": unresolved_external_placement,
            "unresolved_temporal_applicability": (
                unresolved_temporal_applicability
            ),
            "work_id": work_id,
            "construction_profile_id": construction_profile_id,
            "occurrence_binding_leaves": list(occurrence_binding_leaves),
        },
    )


def cut_checker_subject_root_for(
    *,
    cut: str,
    profile_id: str,
    request_root: str,
    work_id: str,
    int_p_bank_root: str,
    claimed_legal_value_root: str | None,
    claimed_binding_root: str | None,
    claimed_elaboration_account_root: str | None,
) -> str:
    return leaf_hash(
        "fi.body_fragment.cut_checker_subject",
        {
            "cut": cut,
            "profile_id": profile_id,
            "request_root": request_root,
            "work_id": work_id,
            "int_p_bank_root": int_p_bank_root,
            "claimed_legal_value_root": claimed_legal_value_root,
            "claimed_binding_root": claimed_binding_root,
            "claimed_elaboration_account_root": (
                claimed_elaboration_account_root
            ),
        },
    )


def cut_check_result_root_for(
    *,
    subject_root: str,
    verdict: str,
    violations: tuple[FragmentCompositionCheckViolation, ...],
) -> str:
    return leaf_hash(
        "fi.body_fragment.cut_check_result",
        {
            "subject_root": subject_root,
            "verdict": verdict,
            "violations": [str(item) for item in violations],
        },
    )


def fragment_programme_member_root_for(
    *,
    member_id: str,
    contribution_key: str,
    source_section_occurrence_id: str,
    content_value_root: str,
    revision_id: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.programme_member",
        {
            "member_id": member_id,
            "contribution_key": contribution_key,
            "source_section_occurrence_id": source_section_occurrence_id,
            "content_value_root": content_value_root,
            "revision_id": revision_id,
        },
    )


def fragment_programme_crosswalk_root_for(
    *,
    source_section_occurrence_id: str,
    member_id: str,
    contribution_key: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.programme_crosswalk",
        {
            "source_section_occurrence_id": source_section_occurrence_id,
            "member_id": member_id,
            "contribution_key": contribution_key,
        },
    )


def fragment_temporal_claim_root_for(
    *,
    member_id: str,
    claim_kind: FragmentTemporalClaimKind,
    evidence_root: str | None,
) -> str:
    return leaf_hash(
        "fi.body_fragment.temporal_claim",
        {
            "member_id": member_id,
            "claim_kind": str(claim_kind),
            "evidence_root": evidence_root,
        },
    )


def enactment_genesis_programme_exact_root_for(
    *,
    programme_profile_id: str,
    member_roots: tuple[str, ...],
    crosswalk_roots: tuple[str, ...],
    temporal_claim_roots: tuple[str, ...],
    grouping_dependency_disposition: str,
    grouping_dependency_evidence_root: str | None,
    genesis_contribution_legal_value_root: str,
    genesis_contribution_binding_root: str,
    cut3_check_result_root: str,
    bss_claim_root: str,
    bss_source_set_root: str | None,
    observation_account_root: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.enactment_genesis_programme_exact",
        {
            "programme_profile_id": programme_profile_id,
            "members_root": set_root(
                "fi.body_fragment.programme.members", member_roots
            ),
            "crosswalk_root": set_root(
                "fi.body_fragment.programme.crosswalk", crosswalk_roots
            ),
            "temporal_claims_root": set_root(
                "fi.body_fragment.programme.temporal", temporal_claim_roots
            ),
            "grouping_dependency_disposition": grouping_dependency_disposition,
            "grouping_dependency_evidence_root": (
                grouping_dependency_evidence_root
            ),
            "genesis_contribution_legal_value_root": (
                genesis_contribution_legal_value_root
            ),
            "genesis_contribution_binding_root": (
                genesis_contribution_binding_root
            ),
            "cut3_check_result_root": cut3_check_result_root,
            "bss_claim_root": bss_claim_root,
            "bss_source_set_root": bss_source_set_root,
            "observation_account_root": observation_account_root,
        },
    )


def contribution_construction_root_for(
    *,
    request_root: str,
    legal_value_root: str,
    binding_root: str,
    check_result_root: str,
    outcome: ContributionConstructionOutcome,
) -> str:
    return leaf_hash(
        "fi.body_fragment.contribution_construction",
        {
            "request_root": request_root,
            "legal_value_root": legal_value_root,
            "binding_root": binding_root,
            "check_result_root": check_result_root,
            "outcome": str(outcome),
        },
    )


def programme_closure_root_for(
    *,
    request_root: str,
    exact_root: str,
    check_result_root: str,
    outcome: ProgrammeClosureOutcome,
) -> str:
    return leaf_hash(
        "fi.body_fragment.programme_closure",
        {
            "request_root": request_root,
            "exact_root": exact_root,
            "check_result_root": check_result_root,
            "outcome": str(outcome),
        },
    )


def body_fragment_composition_account_root_for(
    *,
    composition_profile_id: str,
    profile_pairing_id: str,
    work_id: str,
    cut1_bss_outcome: str,
    cut2_outcome: FragmentElaborationOutcome,
    cut3_outcome: ContributionConstructionOutcome,
    cut4_outcome: ProgrammeClosureOutcome,
    frontier_notes: tuple[str, ...],
    observation_genesis_outcome: str,
    observation_programme_root: str | None,
    int_p_bank_root: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.composition_account",
        {
            "composition_profile_id": composition_profile_id,
            "profile_pairing_id": profile_pairing_id,
            "work_id": work_id,
            "cut1_bss_outcome": cut1_bss_outcome,
            "cut2_outcome": str(cut2_outcome),
            "cut3_outcome": str(cut3_outcome),
            "cut4_outcome": str(cut4_outcome),
            "frontier_notes": list(frontier_notes),
            "observation_genesis_outcome": observation_genesis_outcome,
            "observation_programme_root": observation_programme_root,
            "int_p_bank_root": int_p_bank_root,
            "checked_finland_base_origin": None,
            "checked_fragment_reference": None,
            "legal_state_value": None,
            "base_history_origin": None,
        },
    )


def body_fragment_composition_root_for(
    *,
    request_root: str,
    account_root: str,
    outcome: FragmentCompositionOutcome,
    cut2_elaboration_root: str | None,
    cut3_construction_root: str | None,
    cut4_closure_root: str | None,
    cut2_check_result_root: str,
    cut3_check_result_root: str,
    cut4_check_result_root: str,
    profile_id: str = FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
) -> str:
    return leaf_hash(
        "fi.body_fragment.composition",
        {
            "request_root": request_root,
            "account_root": account_root,
            "outcome": str(outcome),
            "cut2_elaboration_root": cut2_elaboration_root,
            "cut3_construction_root": cut3_construction_root,
            "cut4_closure_root": cut4_closure_root,
            "cut2_check_result_root": cut2_check_result_root,
            "cut3_check_result_root": cut3_check_result_root,
            "cut4_check_result_root": cut4_check_result_root,
            "profile_id": profile_id,
        },
    )


def body_fragment_composition_claim_root_for(
    *,
    request_root: str,
    outcome: FragmentCompositionOutcome,
    account_root: str,
    composition_root: str | None,
    check_result_root: str,
    profile_id: str = FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
) -> str:
    return leaf_hash(
        "fi.body_fragment.composition_claim",
        {
            "request_root": request_root,
            "outcome": str(outcome),
            "account_root": account_root,
            "composition_root": composition_root,
            "check_result_root": check_result_root,
            "profile_id": profile_id,
            "checked_origin": "NOT_MINTED",
            "emission": "BANK",
        },
    )


# --- Independent expected builders (checker path; no producer re-entry) ------


def _expected_compartment_rows(
    profile_id: str,
) -> tuple[FragmentCompartmentDispositionRow, ...]:
    mapping: dict[BaseCompartmentKind, FragmentCompartmentDisposition] = {
        BaseCompartmentKind.BODY: FragmentCompartmentDisposition.INCLUDED_LEGAL,
        BaseCompartmentKind.ATTACHMENT: (
            FragmentCompartmentDisposition.OUTSIDE_SCOPED_PRODUCT
        ),
        BaseCompartmentKind.SUPPLEMENT: (
            FragmentCompartmentDisposition.OUTSIDE_SCOPED_PRODUCT
        ),
        BaseCompartmentKind.PUBLICATION_MEDIA: (
            FragmentCompartmentDisposition.PUBLICATION_ONLY
        ),
    }
    rows: list[FragmentCompartmentDispositionRow] = []
    for compartment, disposition in mapping.items():
        rows.append(
            FragmentCompartmentDispositionRow(
                compartment=compartment,
                disposition=disposition,
                disposition_root=fragment_compartment_disposition_root_for(
                    compartment=compartment,
                    disposition=disposition,
                    profile_id=profile_id,
                ),
            )
        )
    return tuple(rows)


def _ordered_contributions_under_single_carrier(
    genesis: FinlandEnactmentGenesisComputation,
) -> tuple[
    int,
    str | None,
    tuple[PlainSectionContentContribution, ...],
    str | None,
]:
    """Return carrier count, carrier id, ordered Int-P contributions, withhold."""
    interp = genesis.elaboration.account.interpretation_observation
    bank = genesis.bounded_plain_section_content_bank
    carriers = interp.transparent_carriers
    if len(carriers) != 1:
        withhold = (
            None
            if len(carriers) == 0
            else MULTI_TRANSPARENT_CARRIER_WITHHELD
        )
        return len(carriers), None, (), withhold
    carrier = carriers[0]
    by_occ = {
        row.source_section_occurrence_id: row for row in bank.contributions
    }
    section_by_candidate = {
        row.candidate_id: row for row in interp.section_candidates
    }
    ordered: list[PlainSectionContentContribution] = []
    for child_id in carrier.ordered_child_candidate_ids:
        section = section_by_candidate.get(child_id)
        if section is None:
            continue
        matched = by_occ.get(section.source_occurrence_id)
        if matched is not None and matched not in ordered:
            ordered.append(matched)
    # Conserve Int-P positives not under the carrier order as frontier — they
    # must still appear in residual accounting; for locus universe only ordered
    # carrier children that are Int-P contributions qualify.
    return 1, carrier.candidate_id, tuple(ordered), None


def _original_body_contribution_key(request: FinlandEnactmentGenesisRequest, source: "_OriginalSectionInput") -> str:
    if source.plain is not None:
        return source.plain.contribution_key
    return f"{request.work_id}|{source.revision_id}|occ:{source.occurrence.occurrence_id}|original_section_legal_contribution_v1"


def _original_body_assignments(
    request: FinlandEnactmentGenesisRequest,
    inputs: "_OriginalBodyInputs",
) -> tuple[FragmentCandidateAssignmentRow, ...]:
    """Project source-admitted values; never filter the required population."""
    rows: list[FragmentCandidateAssignmentRow] = []
    for source, pure_root in zip(inputs.sources, inputs.structural_roots, strict=True):
        key = _original_body_contribution_key(request, source)
        locus = f"locus:{key}"
        rows.append(FragmentCandidateAssignmentRow(
            contribution_key=key, locus_id=locus,
            source_section_occurrence_id=source.occurrence.occurrence_id,
            content_value_root=pure_root,
            assignment_root=fragment_assignment_root_for(
                contribution_key=key, locus_id=locus,
                source_section_occurrence_id=source.occurrence.occurrence_id,
                content_value_root=pure_root, profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1,
            ),
        ))
    return tuple(rows)


def _cut2_outcome_from_original(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    inputs: "_OriginalBodyInputs",
) -> _FragmentSourcePopulation:
    """Declare BODY requirements from original roles/topology before admission.

    Unadmitted, unsupported or outside-carrier sections remain requirements.
    The historical plain bank supplies ancestor evidence, never this set.
    """
    from lawvm.finland.base_source_set.roles import BaseSourceRole
    from lawvm.finland.exact_source_topology.population import SourcePopulationChannel, SourceRegionKind
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import WholeWorkOriginalConsumptionStatus

    carriers = genesis.elaboration.account.interpretation_observation.transparent_carriers
    count = len(carriers)
    carrier_ids = tuple(row.candidate_id for row in carriers)
    required_roles = (BaseSourceRole.BODY_STRUCTURE_EXPRESSION, BaseSourceRole.BODY_TEXT_EXPRESSION)
    roles = tuple(row for row in request.base_source_set.account.role_rows if row.role in required_roles)
    revisions = {row.revision_id for row in roles if type(row.revision_id) is str}
    requirements = tuple(
        row for attempt in request.exact_source_topology.account.attempts
        if attempt.revision_id in revisions
        for row in attempt.occurrences
        if row.region is SourceRegionKind.BODY and row.channel is SourcePopulationChannel.IN_POPULATION
        and row.local_name == "section"
    )
    required_keys = tuple((row.revision_id, row.occurrence_id) for row in requirements)
    admitted_keys = tuple((row.revision_id, row.occurrence.occurrence_id) for row in inputs.sources)
    if genesis.outcome is not EnactmentGenesisOutcome.PRODUCED:
        return _FragmentSourcePopulation(FragmentElaborationOutcome.UNAVAILABLE, carrier_ids, (), "observation_genesis_not_produced")
    if count != 1:
        return _FragmentSourcePopulation(FragmentElaborationOutcome.WITHHELD, carrier_ids, (), MULTI_TRANSPARENT_CARRIER_WITHHELD if count > 1 else "missing_original_body_carrier")
    if (
        len(roles) != 2 or {row.role for row in roles} != set(required_roles)
        or any(row.revision_id is None for row in roles)
        or not required_keys or len(set(required_keys)) != len(required_keys)
        or len(set(admitted_keys)) != len(admitted_keys)
        or set(admitted_keys) != set(required_keys)
        or len(admitted_keys) != len(required_keys)
        or inputs.original.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED
    ):
        return _FragmentSourcePopulation(FragmentElaborationOutcome.WITHHELD, carrier_ids, (), "original_body_contribution_population_incomplete")
    return _FragmentSourcePopulation(FragmentElaborationOutcome.PRODUCED, carrier_ids, _original_body_assignments(request, inputs), None)


def _build_expected_cut2_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> tuple[FragmentElaborationOutcome, FragmentElaborationAccount]:
    profile_id = FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1 if original_inputs is None else FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    order_relation = FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1 if original_inputs is None else FI_ORIGINAL_BODY_SECTION_LOCUS_ORDER_V1
    bank = genesis.bounded_plain_section_content_bank
    structural_count = len(
        genesis.elaboration.account.structural_occurrence_rows
    )
    frontier: list[str] = []
    if original_inputs is not None:
        source_population = _cut2_outcome_from_original(request, genesis, original_inputs)
        outcome = source_population.outcome
        carrier_count = len(source_population.carrier_ids)
        carrier_id = source_population.carrier_id
        ordered = source_population.contributions
        withhold = source_population.withhold_rule_id
        if outcome is not FragmentElaborationOutcome.PRODUCED:
            frontier.append(withhold or "original_body_contributions_unavailable")
    else:
        carrier_count, carrier_id, ordered, withhold = _ordered_contributions_under_single_carrier(genesis)
        if genesis.outcome is not EnactmentGenesisOutcome.PRODUCED:
            frontier.append("observation_genesis_not_produced")
            outcome = FragmentElaborationOutcome.UNAVAILABLE
        elif bank.claim is not BoundedContentBankClaim.BOUNDED_UNPLACED_CONTENT_ONLY:
            frontier.append("int_p_bank_not_positive")
            outcome = FragmentElaborationOutcome.WITHHELD
        elif withhold is not None:
            frontier.append(withhold)
            outcome = FragmentElaborationOutcome.WITHHELD
        elif carrier_count == 0 or not ordered:
            frontier.append("no_qualifying_carrier_or_contributions")
            outcome = FragmentElaborationOutcome.WITHHELD
        else:
            outcome = FragmentElaborationOutcome.PRODUCED

    # Gap preservation belongs to either population; no discarded legacy
    # ordering or outcome computation precedes the modern source owner.
    if any(row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
           for row in genesis.elaboration.account.structural_occurrence_rows):
        frontier.append("source_gap_conserved")

    compartment_rows = _expected_compartment_rows(profile_id)
    loci: list[FragmentLocusRow] = []
    assignments: list[FragmentCandidateAssignmentRow] = []
    ordered_keys: list[str] = []
    placement_cleared = False

    if outcome is FragmentElaborationOutcome.PRODUCED:
        root_locus = FragmentLocusRow(
            locus_id=FRAGMENT_COMPARTMENT_ROOT_ID,
            parent_locus_id=None,
            segment_kind="fragment_compartment",
            contribution_key=None,
            source_section_occurrence_id=None,
            order_ordinal=None,
            locus_root=fragment_locus_root_for(
                locus_id=FRAGMENT_COMPARTMENT_ROOT_ID,
                parent_locus_id=None,
                segment_kind="fragment_compartment",
                contribution_key=None,
                source_section_occurrence_id=None,
                order_ordinal=None,
                relation_id=order_relation,
            ),
        )
        loci.append(root_locus)
        for ordinal, contrib in enumerate(ordered):
            locus_id = f"locus:{contrib.contribution_key}"
            loci.append(
                FragmentLocusRow(
                    locus_id=locus_id,
                    parent_locus_id=FRAGMENT_COMPARTMENT_ROOT_ID,
                    segment_kind="section",
                    contribution_key=contrib.contribution_key,
                    source_section_occurrence_id=(
                        contrib.source_section_occurrence_id
                    ),
                    order_ordinal=ordinal,
                    locus_root=fragment_locus_root_for(
                        locus_id=locus_id,
                        parent_locus_id=FRAGMENT_COMPARTMENT_ROOT_ID,
                        segment_kind="section",
                        contribution_key=contrib.contribution_key,
                        source_section_occurrence_id=(
                            contrib.source_section_occurrence_id
                        ),
                        order_ordinal=ordinal,
                        relation_id=order_relation,
                    ),
                )
            )
            assignments.append(
                FragmentCandidateAssignmentRow(
                    contribution_key=contrib.contribution_key,
                    locus_id=locus_id,
                    source_section_occurrence_id=(
                        contrib.source_section_occurrence_id
                    ),
                    content_value_root=contrib.content_value_root,
                    assignment_root=fragment_assignment_root_for(
                        contribution_key=contrib.contribution_key,
                        locus_id=locus_id,
                        source_section_occurrence_id=(
                            contrib.source_section_occurrence_id
                        ),
                        content_value_root=contrib.content_value_root,
                        profile_id=profile_id,
                    ),
                )
            )
            ordered_keys.append(contrib.contribution_key)
        placement_cleared = True

    account = FragmentElaborationAccount(
        profile_id=profile_id,
        locus_order_relation_id=order_relation,
        qualifying_carrier_count=carrier_count,
        qualifying_carrier_candidate_id=carrier_id,
        withhold_rule_id=withhold,
        compartment_rows=compartment_rows,
        loci=tuple(loci),
        assignments=tuple(assignments),
        ordered_contribution_keys=tuple(ordered_keys),
        structural_occurrence_count=structural_count,
        int_p_contribution_count=len(bank.contributions),
        int_p_bank_root=bank.bank_root,
        interpretation_observation_root=(
            genesis.elaboration.account.interpretation_observation.observation_root
        ),
        unresolved_external_placement_cleared=placement_cleared,
        frontier_notes=tuple(frontier),
        account_root="",  # filled below
    )
    account_root = fragment_elaboration_account_root_for(
        profile_id=account.profile_id,
        locus_order_relation_id=account.locus_order_relation_id,
        qualifying_carrier_count=account.qualifying_carrier_count,
        qualifying_carrier_candidate_id=account.qualifying_carrier_candidate_id,
        withhold_rule_id=account.withhold_rule_id,
        compartment_rows=account.compartment_rows,
        loci=account.loci,
        assignments=account.assignments,
        ordered_contribution_keys=account.ordered_contribution_keys,
        structural_occurrence_count=account.structural_occurrence_count,
        int_p_contribution_count=account.int_p_contribution_count,
        int_p_bank_root=account.int_p_bank_root,
        interpretation_observation_root=account.interpretation_observation_root,
        unresolved_external_placement_cleared=(
            account.unresolved_external_placement_cleared
        ),
        frontier_notes=account.frontier_notes,
    )
    account = FragmentElaborationAccount(
        profile_id=account.profile_id,
        locus_order_relation_id=account.locus_order_relation_id,
        qualifying_carrier_count=account.qualifying_carrier_count,
        qualifying_carrier_candidate_id=account.qualifying_carrier_candidate_id,
        withhold_rule_id=account.withhold_rule_id,
        compartment_rows=account.compartment_rows,
        loci=account.loci,
        assignments=account.assignments,
        ordered_contribution_keys=account.ordered_contribution_keys,
        structural_occurrence_count=account.structural_occurrence_count,
        int_p_contribution_count=account.int_p_contribution_count,
        int_p_bank_root=account.int_p_bank_root,
        interpretation_observation_root=account.interpretation_observation_root,
        unresolved_external_placement_cleared=(
            account.unresolved_external_placement_cleared
        ),
        frontier_notes=account.frontier_notes,
        account_root=account_root,
    )
    return outcome, account


def _cut2_outcome_from_source(
    genesis: FinlandEnactmentGenesisComputation,
) -> tuple[
    FragmentElaborationOutcome,
    int,
    str | None,
    tuple[PlainSectionContentContribution, ...],
    str | None,
]:
    """Typed source disposition for cut 2 — not a sealed account constructor."""
    bank = genesis.bounded_plain_section_content_bank
    carrier_count, carrier_id, ordered, withhold = (
        _ordered_contributions_under_single_carrier(genesis)
    )
    if genesis.outcome is not EnactmentGenesisOutcome.PRODUCED:
        return (
            FragmentElaborationOutcome.UNAVAILABLE,
            carrier_count,
            carrier_id,
            ordered,
            withhold,
        )
    if bank.claim is not BoundedContentBankClaim.BOUNDED_UNPLACED_CONTENT_ONLY:
        return (
            FragmentElaborationOutcome.WITHHELD,
            carrier_count,
            carrier_id,
            ordered,
            withhold,
        )
    if withhold is not None:
        return (
            FragmentElaborationOutcome.WITHHELD,
            carrier_count,
            carrier_id,
            ordered,
            withhold,
        )
    if carrier_count == 0 or not ordered:
        return (
            FragmentElaborationOutcome.WITHHELD,
            carrier_count,
            carrier_id,
            ordered,
            withhold,
        )
    return (
        FragmentElaborationOutcome.PRODUCED,
        carrier_count,
        carrier_id,
        ordered,
        withhold,
    )


def _original_body_cut2_species_holds(computation: FragmentElaborationComputation) -> bool:
    """Admit the transported member graph before equality or commitment use."""
    try:
        if type(computation) is not FragmentElaborationComputation:
            return False
        if not any(computation.outcome is member for member in FragmentElaborationOutcome):
            return False
        if not all(type(value) is str for value in (computation.profile_id, computation.checker_subject_root, computation.check_result_root)):
            return False
        if computation.elaboration_root is not None and type(computation.elaboration_root) is not str:
            return False
        if type(computation.check_violations) is not tuple or any(not any(value is member for member in FragmentCompositionCheckViolation) for value in computation.check_violations):
            return False
        account = computation.account
        if type(account) is not FragmentElaborationAccount:
            return False
        if not all(type(value) is str for value in (account.profile_id, account.locus_order_relation_id, account.int_p_bank_root, account.interpretation_observation_root, account.account_root)):
            return False
        if any(value is not None and type(value) is not str for value in (account.qualifying_carrier_candidate_id, account.withhold_rule_id)):
            return False
        if any(type(value) is not int or value < 0 for value in (account.qualifying_carrier_count, account.structural_occurrence_count, account.int_p_contribution_count)):
            return False
        if type(account.unresolved_external_placement_cleared) is not bool:
            return False
        if any(type(values) is not tuple or any(type(value) is not str for value in values) for values in (account.ordered_contribution_keys, account.frontier_notes)):
            return False
        if type(account.compartment_rows) is not tuple or type(account.loci) is not tuple or type(account.assignments) is not tuple:
            return False
        for row in account.compartment_rows:
            if type(row) is not FragmentCompartmentDispositionRow or type(row.disposition_root) is not str:
                return False
            if not any(row.compartment is member for member in BaseCompartmentKind) or not any(row.disposition is member for member in FragmentCompartmentDisposition):
                return False
        for row in account.loci:
            if type(row) is not FragmentLocusRow or not all(type(value) is str for value in (row.locus_id, row.segment_kind, row.locus_root)):
                return False
            if any(value is not None and type(value) is not str for value in (row.parent_locus_id, row.contribution_key, row.source_section_occurrence_id)):
                return False
            if row.order_ordinal is not None and (type(row.order_ordinal) is not int or row.order_ordinal < 0):
                return False
        for row in account.assignments:
            if type(row) is not FragmentCandidateAssignmentRow or not all(type(value) is str for value in (row.contribution_key, row.locus_id, row.source_section_occurrence_id, row.content_value_root, row.assignment_root)):
                return False
        return True
    except AttributeError:
        # A missing declared slot is malformed transport, not an unknown
        # legal construction or an exception that compilation may swallow.
        return False


def check_fragment_elaboration(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    computation: FragmentElaborationComputation,
    *,
    expected_profile_id: str = FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
    original: "WholeWorkOriginalConsumption | None" = None,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Receive the selected C2 subject; historical plain-five stays explicit."""
    if expected_profile_id == FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1:
        return _check_fragment_elaboration_from_inputs(request, genesis, computation)
    if expected_profile_id != FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1:
        return (FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH,)
    from lawvm.finland.enactment_genesis.check import check_finland_enactment_genesis
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import _receive_original_body_inputs

    if original is None or genesis.outcome is not EnactmentGenesisOutcome.PRODUCED or check_finland_enactment_genesis(request, genesis):
        return (FragmentCompositionCheckViolation.UPSTREAM_CHECK_FAILED,)
    inputs = _receive_original_body_inputs(genesis, original)
    if inputs is None:
        return (FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH,)
    issues = _check_fragment_elaboration_from_inputs(request, genesis, computation, _original_inputs=inputs)
    if issues:
        return issues
    if not _cut_check_binding_matches(
        cut="cut2", profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1,
        request=request, int_p_bank_root=computation.account.int_p_bank_root,
        claimed_legal_value_root=None, claimed_binding_root=None,
        claimed_elaboration_account_root=computation.account.account_root,
        checker_subject_root=computation.checker_subject_root, check_result_root=computation.check_result_root,
        independent_violations=issues, carried_violations=computation.check_violations,
    ):
        return (FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE,)
    return ()


def _check_fragment_elaboration_from_inputs(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    computation: FragmentElaborationComputation,
    *,
    _original_inputs: "_OriginalBodyInputs | None" = None,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent cut-2 checker — validates frozen account fields + source relations."""
    if _original_inputs is not None and not _original_body_cut2_species_holds(computation):
        return (FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH,)
    violations: list[FragmentCompositionCheckViolation] = []
    actual = computation.account
    expected_profile = FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1
    expected_order_relation = FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1
    if _original_inputs is None:
        (
            expected_outcome,
            expected_carrier_count,
            expected_carrier_id,
            expected_ordered,
            expected_withhold,
        ) = _cut2_outcome_from_source(genesis)
    else:
        expected_profile = FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
        expected_order_relation = FI_ORIGINAL_BODY_SECTION_LOCUS_ORDER_V1
        source_population = _cut2_outcome_from_original(request, genesis, _original_inputs)
        expected_outcome = source_population.outcome
        expected_carrier_count = len(source_population.carrier_ids)
        expected_carrier_id = source_population.carrier_id
        expected_ordered = source_population.contributions
        expected_withhold = source_population.withhold_rule_id
    expected_keys = tuple(row.contribution_key for row in expected_ordered)
    contrib_by_key = {
        row.contribution_key: row for row in expected_ordered
    }
    expected_compartments = _expected_compartment_rows(expected_profile)

    if actual.profile_id != expected_profile:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if computation.profile_id != expected_profile:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if actual.locus_order_relation_id != expected_order_relation:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if actual.int_p_bank_root != genesis.bounded_plain_section_content_bank.bank_root:
        violations.append(FragmentCompositionCheckViolation.INT_P_BANK_MISMATCH)

    recomputed_account_root = fragment_elaboration_account_root_for(
        profile_id=actual.profile_id,
        locus_order_relation_id=actual.locus_order_relation_id,
        qualifying_carrier_count=actual.qualifying_carrier_count,
        qualifying_carrier_candidate_id=actual.qualifying_carrier_candidate_id,
        withhold_rule_id=actual.withhold_rule_id,
        compartment_rows=actual.compartment_rows,
        loci=actual.loci,
        assignments=actual.assignments,
        ordered_contribution_keys=actual.ordered_contribution_keys,
        structural_occurrence_count=actual.structural_occurrence_count,
        int_p_contribution_count=actual.int_p_contribution_count,
        int_p_bank_root=actual.int_p_bank_root,
        interpretation_observation_root=actual.interpretation_observation_root,
        unresolved_external_placement_cleared=(
            actual.unresolved_external_placement_cleared
        ),
        frontier_notes=actual.frontier_notes,
    )
    if actual.account_root != recomputed_account_root:
        violations.append(FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH)

    if computation.outcome is FragmentElaborationOutcome.PRODUCED:
        expected_elaboration_root = fragment_elaboration_root_for(
            request_root=request.request_root,
            account_root=actual.account_root,
            outcome=computation.outcome,
            profile_id=expected_profile,
        )
        if computation.elaboration_root != expected_elaboration_root:
            violations.append(
                FragmentCompositionCheckViolation.INTERMEDIATE_ROOT_MISMATCH
            )
    elif computation.elaboration_root is not None:
        violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)

    if computation.outcome is not expected_outcome:
        # CONTRADICTED may be a sealed demotion after local violations.
        if not (
            computation.outcome is FragmentElaborationOutcome.CONTRADICTED
            and expected_outcome is FragmentElaborationOutcome.PRODUCED
            and computation.check_violations
        ):
            violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
    if actual.qualifying_carrier_count != expected_carrier_count:
        violations.append(FragmentCompositionCheckViolation.CARRIER_CARDINALITY)
    if actual.qualifying_carrier_candidate_id != expected_carrier_id:
        violations.append(FragmentCompositionCheckViolation.CARRIER_CARDINALITY)
    if (
        expected_withhold == MULTI_TRANSPARENT_CARRIER_WITHHELD
        and computation.outcome is FragmentElaborationOutcome.PRODUCED
    ):
        violations.append(FragmentCompositionCheckViolation.MULTI_CARRIER_ACCEPTED)

    # Full compartment population/disposition must match the profile table —
    # a resealed empty or partial compartment set is not source evidence.
    if len(actual.compartment_rows) != len(expected_compartments):
        violations.append(FragmentCompositionCheckViolation.COMPARTMENT_DISPOSITION)
    expected_by_compartment = {
        row.compartment: row for row in expected_compartments
    }
    seen_compartments: set[BaseCompartmentKind] = set()
    for row in actual.compartment_rows:
        if row.compartment in seen_compartments:
            violations.append(
                FragmentCompositionCheckViolation.COMPARTMENT_DISPOSITION
            )
        seen_compartments.add(row.compartment)
        expected_row = expected_by_compartment.get(row.compartment)
        if expected_row is None or row.disposition != expected_row.disposition:
            violations.append(
                FragmentCompositionCheckViolation.COMPARTMENT_DISPOSITION
            )
        recomputed = fragment_compartment_disposition_root_for(
            compartment=row.compartment,
            disposition=row.disposition,
            profile_id=actual.profile_id,
        )
        if row.disposition_root != recomputed:
            violations.append(
                FragmentCompositionCheckViolation.COMPARTMENT_DISPOSITION
            )
    if seen_compartments != set(expected_by_compartment):
        violations.append(FragmentCompositionCheckViolation.COMPARTMENT_DISPOSITION)

    locus_by_id = {row.locus_id: row for row in actual.loci}
    if len(locus_by_id) != len(actual.loci):
        violations.append(FragmentCompositionCheckViolation.LOCUS_POPULATION)
    for row in actual.loci:
        recomputed = fragment_locus_root_for(
            locus_id=row.locus_id,
            parent_locus_id=row.parent_locus_id,
            segment_kind=row.segment_kind,
            contribution_key=row.contribution_key,
            source_section_occurrence_id=row.source_section_occurrence_id,
            order_ordinal=row.order_ordinal,
            relation_id=actual.locus_order_relation_id,
        )
        if row.locus_root != recomputed:
            violations.append(FragmentCompositionCheckViolation.LOCUS_SEGMENT)
        # Parent closure: every non-root parent must be present in the locus set.
        if (
            row.parent_locus_id is not None
            and row.parent_locus_id not in locus_by_id
        ):
            violations.append(FragmentCompositionCheckViolation.LOCUS_PARENT)

    for row in actual.assignments:
        if row.locus_id not in locus_by_id:
            violations.append(
                FragmentCompositionCheckViolation.ASSIGNMENT_LOCUS_UNBOUND
            )
        else:
            locus = locus_by_id[row.locus_id]
            if locus.contribution_key != row.contribution_key:
                violations.append(
                    FragmentCompositionCheckViolation.ASSIGNMENT_LOCUS_UNBOUND
                )
            if (
                locus.source_section_occurrence_id
                != row.source_section_occurrence_id
            ):
                violations.append(
                    FragmentCompositionCheckViolation.ASSIGNMENT_LOCUS_UNBOUND
                )
        source = contrib_by_key.get(row.contribution_key)
        if source is None or source.content_value_root != row.content_value_root:
            violations.append(FragmentCompositionCheckViolation.ASSIGNMENT_COVERAGE)
        if (
            source is not None
            and source.source_section_occurrence_id
            != row.source_section_occurrence_id
        ):
            violations.append(FragmentCompositionCheckViolation.ASSIGNMENT_COVERAGE)
        recomputed = fragment_assignment_root_for(
            contribution_key=row.contribution_key,
            locus_id=row.locus_id,
            source_section_occurrence_id=row.source_section_occurrence_id,
            content_value_root=row.content_value_root,
            profile_id=actual.profile_id,
        )
        if row.assignment_root != recomputed:
            violations.append(FragmentCompositionCheckViolation.ASSIGNMENT_COVERAGE)

    if computation.outcome is FragmentElaborationOutcome.PRODUCED:
        root_loci = [
            row
            for row in actual.loci
            if row.locus_id == FRAGMENT_COMPARTMENT_ROOT_ID
        ]
        if (
            len(root_loci) != 1
            or root_loci[0].parent_locus_id is not None
            or root_loci[0].segment_kind != "fragment_compartment"
            or root_loci[0].contribution_key is not None
            or root_loci[0].source_section_occurrence_id is not None
            or root_loci[0].order_ordinal is not None
        ):
            violations.append(FragmentCompositionCheckViolation.LOCUS_POPULATION)
        section_loci = [
            row for row in actual.loci if row.segment_kind == "section"
        ]
        if len(section_loci) != len(expected_keys):
            violations.append(FragmentCompositionCheckViolation.LOCUS_POPULATION)
        if len(actual.loci) != len(expected_keys) + 1:
            # Root + one section locus per source-ordered contribution.
            violations.append(FragmentCompositionCheckViolation.LOCUS_POPULATION)
        for row in section_loci:
            if row.parent_locus_id != FRAGMENT_COMPARTMENT_ROOT_ID:
                violations.append(FragmentCompositionCheckViolation.LOCUS_PARENT)
        if actual.ordered_contribution_keys != expected_keys:
            violations.append(FragmentCompositionCheckViolation.LOCUS_ORDER)
        # Source-owned order is the locus ordinals + contribution keys jointly,
        # not only the parallel ordered_contribution_keys vector.
        section_by_key = {
            row.contribution_key: row for row in section_loci
        }
        if len(section_by_key) != len(section_loci):
            violations.append(FragmentCompositionCheckViolation.LOCUS_ORDER)
        for ordinal, key in enumerate(expected_keys):
            locus = section_by_key.get(key)
            source = contrib_by_key[key]
            if (
                locus is None
                or locus.order_ordinal != ordinal
                or locus.source_section_occurrence_id
                != source.source_section_occurrence_id
            ):
                violations.append(FragmentCompositionCheckViolation.LOCUS_ORDER)
        if tuple(row.contribution_key for row in actual.assignments) != expected_keys:
            violations.append(FragmentCompositionCheckViolation.ASSIGNMENT_COVERAGE)
        if len(actual.assignments) != len(expected_keys):
            violations.append(FragmentCompositionCheckViolation.ASSIGNMENT_COVERAGE)
        if any(
            row.segment_kind in {"subsection", "num", "heading", "content"}
            for row in actual.loci
        ):
            violations.append(FragmentCompositionCheckViolation.EXTRA_LOCUS)
        if (
            actual.unresolved_external_placement_cleared
            and not actual.assignments
        ):
            violations.append(
                FragmentCompositionCheckViolation.PLACEMENT_CLEARED_WITHOUT_LOCUS
            )

    if actual.structural_occurrence_count != len(
        genesis.elaboration.account.structural_occurrence_rows
    ):
        violations.append(
            FragmentCompositionCheckViolation.STRUCTURAL_DENOMINATOR_SHRUNK
        )
    if actual.int_p_contribution_count != len(
        genesis.bounded_plain_section_content_bank.contributions
    ):
        violations.append(FragmentCompositionCheckViolation.INT_P_BANK_MISMATCH)
    if actual.interpretation_observation_root != (
        genesis.elaboration.account.interpretation_observation.observation_root
    ):
        violations.append(FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH)

    for row in genesis.elaboration.account.structural_occurrence_rows:
        if row.terminal is SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE:
            violations.append(FragmentCompositionCheckViolation.GAP_AS_ABSENCE)

    # Source-relation failures mean the sealed cut-2 account is not the
    # source-owned account. Restore the prior account-mismatch class without
    # calling semantic candidate builders (independence preserved).
    if any(
        violation
        in {
            FragmentCompositionCheckViolation.CARRIER_CARDINALITY,
            FragmentCompositionCheckViolation.COMPARTMENT_DISPOSITION,
            FragmentCompositionCheckViolation.LOCUS_ORDER,
            FragmentCompositionCheckViolation.LOCUS_POPULATION,
            FragmentCompositionCheckViolation.LOCUS_PARENT,
        }
        for violation in violations
    ):
        violations.append(FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH)

    return tuple(dict.fromkeys(violations))


def _original_body_component_kind(inputs: "_OriginalBodyInputs", index: int) -> AdmittedContentKind:
    """Admitted section construction family, not homogeneous IR node kind."""
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        ExclusionListContribution, InlinePreservedParagraphContribution,
    )
    source = inputs.sources[index]
    if source.plain is not None:
        return AdmittedContentKind.TEXT
    if source.rich is None:
        raise ValueError("original body section has no admitted construction")
    if type(source.rich.contribution) is InlinePreservedParagraphContribution:
        return AdmittedContentKind.INLINE
    if type(source.rich.contribution) is ExclusionListContribution:
        return AdmittedContentKind.LIST
    return AdmittedContentKind.TABLE


def _original_body_declared_profile(
    request: FinlandEnactmentGenesisRequest,
    inputs: "_OriginalBodyInputs",
) -> AddressClosedProfile:
    """Declare legal-local loci from original requirements and admitted values."""
    loci = tuple(AddressClosedLocus(
        locus_id=f"section:{value.label}", compartment_id="BODY",
        parent=CompartmentParent(compartment_id="BODY"), sibling_order=source.source_order,
        occurrence_reference=f"body/section:{value.label}",
        content=(AdmittedContentComponent(kind=_original_body_component_kind(inputs, index), commitment=core),),
    ) for index, (source, value, core) in enumerate(zip(inputs.sources, inputs.values, inputs.structural_roots, strict=True)))
    return AddressClosedProfile(work_reference=request.work_id, expression_reference="original-body:fi", compartments=("BODY",), loci=loci)


def _original_body_candidate_profile(
    request: FinlandEnactmentGenesisRequest,
    account: FragmentElaborationAccount,
    inputs: "_OriginalBodyInputs",
) -> AddressClosedCandidate | None:
    """Convert actual assignments into the candidate that C3 will commit.

    No transported forest is accepted here. Assignment binding dereferences
    existing source-admitted local values; labels never create entity identity.
    """
    source_by_key = {
        _original_body_contribution_key(request, source): index for index, source in enumerate(inputs.sources)
    }
    loci = {row.locus_id: row for row in account.loci}
    local_ids = {f"locus:{key}": f"section:{inputs.values[index].label}" for key, index in source_by_key.items()}
    candidate: list[AddressClosedLocus] = []
    for assignment in account.assignments:
        index = source_by_key.get(assignment.contribution_key)
        locus = loci.get(assignment.locus_id)
        if index is None or locus is None or type(locus.order_ordinal) is not int or locus.order_ordinal < 0:
            return None
        value = inputs.values[index]
        if locus.parent_locus_id == FRAGMENT_COMPARTMENT_ROOT_ID:
            parent = CompartmentParent(compartment_id="BODY")
        elif locus.parent_locus_id is None:
            return None
        else:
            parent_id = local_ids.get(locus.parent_locus_id)
            if parent_id is None:
                return None
            parent = LocusParent(locus_id=parent_id)
        candidate.append(AddressClosedLocus(
            locus_id=f"section:{value.label}", compartment_id="BODY", parent=parent,
            sibling_order=locus.order_ordinal, occurrence_reference=f"body/section:{value.label}",
            content=(AdmittedContentComponent(kind=_original_body_component_kind(inputs, index), commitment=assignment.content_value_root),),
        ))
    return AddressClosedCandidate(work_reference=request.work_id, expression_reference="original-body:fi", compartments=("BODY",), loci=tuple(candidate))


def _original_body_contribution_root(candidate: AddressClosedCandidate) -> str:
    """Pure scoped contribution commitment, never a LegalStateValueRoot."""
    return leaf_hash("fi.original_body.genesis_contribution.v1", {
        "construction_profile_id": FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1,
        "claimed_scope": "original_body_section_contributions",
        "work": candidate.work_reference, "expression": candidate.expression_reference,
        "compartments": list(candidate.compartments),
        "loci": [{
            "locus": row.locus_id, "compartment": row.compartment_id,
            "parent": {"compartment": row.parent.compartment_id} if type(row.parent) is CompartmentParent else {"locus": row.parent.locus_id},
            "order": row.sibling_order, "occurrence": row.occurrence_reference,
            "content": [{"kind": component.kind.value, "commitment": component.commitment} for component in row.content],
        } for row in candidate.loci],
    })


def _build_expected_cut3_product(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    *,
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> tuple[ContributionConstructionOutcome, GenesisContributionProduct | None]:
    if cut2.outcome is not FragmentElaborationOutcome.PRODUCED:
        return ContributionConstructionOutcome.WITHHELD, None
    if cut2.check_violations:
        return ContributionConstructionOutcome.WITHHELD, None

    if original_inputs is not None:
        candidate = _original_body_candidate_profile(request, cut2.account, original_inputs)
        if candidate is None:
            return ContributionConstructionOutcome.WITHHELD, None
        legal, support, evidence, binding = _product_roots_from_cut2(request, cut2, original_candidate=candidate)
        return ContributionConstructionOutcome.PRODUCED, GenesisContributionProduct(
            construction_profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1,
            work_id=request.work_id, claimed_scope="original_body_section_contributions",
            legal_value_root=legal, support_root=support, evidence_root=evidence, binding_root=binding,
            unresolved_external_placement=False, unresolved_temporal_applicability=True,
            identity_outside_profile=True, occupancy_asserted=False,
            contribution_keys=cut2.account.ordered_contribution_keys,
        )

    account = cut2.account
    legal_value, support, evidence, binding = _product_roots_from_cut2(request, cut2)
    product = GenesisContributionProduct(
        construction_profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
        work_id=request.work_id,
        claimed_scope="plain_section_body_fragment",
        legal_value_root=legal_value,
        support_root=support,
        evidence_root=evidence,
        binding_root=binding,
        unresolved_external_placement=False,
        unresolved_temporal_applicability=True,
        identity_outside_profile=True,
        occupancy_asserted=False,
        contribution_keys=account.ordered_contribution_keys,
    )
    return ContributionConstructionOutcome.PRODUCED, product


def _product_roots_from_cut2(
    request: FinlandEnactmentGenesisRequest,
    cut2: FragmentElaborationComputation,
    *,
    original_candidate: AddressClosedCandidate | None = None,
) -> tuple[str, str, str, str]:
    """Recompute cut-3 product roots from the frozen cut-2 account."""
    account = cut2.account
    construction_profile = FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1
    if original_candidate is not None:
        construction_profile = FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
        legal_value = _original_body_contribution_root(original_candidate)
    else:
        legal_value = genesis_contribution_legal_value_root_for(
            construction_profile_id=construction_profile,
            work_id=request.work_id,
            claimed_scope="plain_section_body_fragment",
            compartment_terminals=tuple((str(row.compartment), str(row.disposition)) for row in account.compartment_rows),
            content_value_roots=tuple(row.content_value_root for row in account.assignments),
            locus_topology=tuple((row.parent_locus_id, row.segment_kind, row.order_ordinal) for row in account.loci),
            assignment_contents=tuple((ordinal, row.content_value_root) for ordinal, row in enumerate(account.assignments)),
        )
    support = genesis_contribution_support_root_for(
        contribution_keys=account.ordered_contribution_keys,
        int_p_bank_root=account.int_p_bank_root,
        mapping_support_marker=account.account_root,
    )
    evidence = genesis_contribution_evidence_root_for(
        interpretation_observation_root=account.interpretation_observation_root,
        structural_occurrence_count=account.structural_occurrence_count,
        frontier_notes=account.frontier_notes,
    )
    occurrence_leaves = tuple(
        leaf_hash(
            "fi.body_fragment.occurrence_binding",
            {
                "contribution_key": row.contribution_key,
                "source_section_occurrence_id": (
                    row.source_section_occurrence_id
                ),
            },
        )
        for row in account.assignments
    )
    binding = genesis_contribution_binding_root_for(
        legal_value_root=legal_value,
        support_root=support,
        evidence_root=evidence,
        unresolved_external_placement=False,
        unresolved_temporal_applicability=True,
        work_id=request.work_id,
        construction_profile_id=construction_profile,
        occurrence_binding_leaves=occurrence_leaves,
    )
    return legal_value, support, evidence, binding


def _cut_result_species_holds(computation: ContributionConstructionComputation | ProgrammeClosureComputation) -> bool:
    return (
        all(type(value) is str for value in (computation.profile_id, computation.checker_subject_root, computation.check_result_root))
        and type(computation.check_violations) is tuple
        and all(any(value is member for member in FragmentCompositionCheckViolation) for value in computation.check_violations)
    )


def _original_body_cut3_species_holds(computation: ContributionConstructionComputation) -> bool:
    try:
        if type(computation) is not ContributionConstructionComputation or not _cut_result_species_holds(computation):
            return False
        if not any(computation.outcome is member for member in ContributionConstructionOutcome):
            return False
        if computation.construction_root is not None and type(computation.construction_root) is not str:
            return False
        product = computation.product
        if product is None:
            return True
        return (
            type(product) is GenesisContributionProduct
            and all(type(value) is str for value in (product.construction_profile_id, product.work_id, product.claimed_scope, product.legal_value_root, product.support_root, product.evidence_root, product.binding_root))
            and all(type(value) is bool for value in (product.unresolved_external_placement, product.unresolved_temporal_applicability, product.identity_outside_profile, product.occupancy_asserted))
            and type(product.contribution_keys) is tuple and all(type(key) is str for key in product.contribution_keys)
        )
    except AttributeError:
        return False


def _original_body_cut4_species_holds(computation: ProgrammeClosureComputation) -> bool:
    try:
        if type(computation) is not ProgrammeClosureComputation or not _cut_result_species_holds(computation):
            return False
        if not any(computation.outcome is member for member in ProgrammeClosureOutcome):
            return False
        if computation.closure_root is not None and type(computation.closure_root) is not str:
            return False
        product = computation.commitment
        if product is None:
            return True
        if type(product) is not ExactProgrammeCommitment or not all(type(value) is str for value in (
            product.programme_profile_id, product.enactment_genesis_programme_exact_root, product.grouping_dependency_disposition,
            product.genesis_contribution_legal_value_root, product.genesis_contribution_binding_root,
            product.cut3_check_result_root, product.bss_claim_root, product.observation_account_root,
        )):
            return False
        if any(value is not None and type(value) is not str for value in (product.grouping_dependency_evidence_root, product.bss_source_set_root)):
            return False
        if any(type(rows) is not tuple for rows in (product.members, product.crosswalk, product.temporal_claims)):
            return False
        for row in product.members:
            if type(row) is not FragmentProgrammeMemberRow or not all(type(value) is str for value in (row.member_id, row.contribution_key, row.source_section_occurrence_id, row.content_value_root, row.revision_id, row.member_root)):
                return False
        for row in product.crosswalk:
            if type(row) is not FragmentProgrammeCrosswalkRow or not all(type(value) is str for value in (row.source_section_occurrence_id, row.member_id, row.contribution_key, row.crosswalk_root)):
                return False
        for row in product.temporal_claims:
            if type(row) is not FragmentTemporalClaimRow or type(row.member_id) is not str or type(row.claim_root) is not str:
                return False
            if row.evidence_root is not None and type(row.evidence_root) is not str:
                return False
            if not any(row.claim_kind is member for member in FragmentTemporalClaimKind):
                return False
        return True
    except AttributeError:
        return False


def check_contribution_construction(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    computation: ContributionConstructionComputation,
    *,
    expected_profile_id: str = FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
    original: "WholeWorkOriginalConsumption | None" = None,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Receive legal construction from its original, not local custody data."""
    if expected_profile_id == FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1:
        return _check_contribution_construction_from_inputs(request, genesis, cut2, computation)
    if expected_profile_id != FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1:
        return (FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH,)
    from lawvm.finland.enactment_genesis.check import check_finland_enactment_genesis
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import _receive_original_body_inputs

    if original is None or genesis.outcome is not EnactmentGenesisOutcome.PRODUCED or check_finland_enactment_genesis(request, genesis):
        return (FragmentCompositionCheckViolation.UPSTREAM_CHECK_FAILED,)
    inputs = _receive_original_body_inputs(genesis, original)
    if inputs is None:
        return (FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH,)
    cut2_issues = _check_fragment_elaboration_from_inputs(request, genesis, cut2, _original_inputs=inputs)
    if cut2_issues:
        return cut2_issues
    issues = _check_contribution_construction_from_inputs(request, genesis, cut2, computation, _original_inputs=inputs)
    if issues:
        return issues
    product = computation.product
    if not _cut_check_binding_matches(
        cut="cut3", profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1,
        request=request, int_p_bank_root=cut2.account.int_p_bank_root,
        claimed_legal_value_root=None if product is None else product.legal_value_root,
        claimed_binding_root=None if product is None else product.binding_root,
        claimed_elaboration_account_root=cut2.account.account_root,
        checker_subject_root=computation.checker_subject_root, check_result_root=computation.check_result_root,
        independent_violations=issues, carried_violations=computation.check_violations,
    ):
        return (FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE,)
    return ()


def _check_contribution_construction_from_inputs(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    computation: ContributionConstructionComputation,
    *,
    _original_inputs: "_OriginalBodyInputs | None" = None,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent cut-3 checker — validates frozen product against cut-2 fields."""
    if _original_inputs is not None and not _original_body_cut3_species_holds(computation):
        return (FragmentCompositionCheckViolation.CONTRIBUTION_PRODUCT_MISMATCH,)
    violations: list[FragmentCompositionCheckViolation] = []
    profile = FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1 if _original_inputs is None else FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    scope = "plain_section_body_fragment" if _original_inputs is None else "original_body_section_contributions"
    candidate = None
    cut2_ok = (
        cut2.outcome is FragmentElaborationOutcome.PRODUCED
        and not cut2.check_violations
    )
    if _original_inputs is not None and cut2_ok:
        candidate = _original_body_candidate_profile(request, cut2.account, _original_inputs)
        if candidate is None:
            return (FragmentCompositionCheckViolation.LEGAL_CONSTRUCTION_PROFILE_REFUSED,)
        declared = _original_body_declared_profile(request, _original_inputs)
        if address_closed_profile_refusals(declared, candidate):
            violations.append(FragmentCompositionCheckViolation.LEGAL_CONSTRUCTION_PROFILE_REFUSED)
    expected_outcome = (
        ContributionConstructionOutcome.PRODUCED
        if cut2_ok
        else ContributionConstructionOutcome.WITHHELD
    )
    if computation.outcome is not expected_outcome:
        if not (
            computation.outcome is ContributionConstructionOutcome.CONTRADICTED
            and expected_outcome is ContributionConstructionOutcome.PRODUCED
            and computation.check_violations
        ):
            violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
    if computation.profile_id != profile:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if not cut2_ok:
        if computation.product is not None:
            violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
        if computation.construction_root is not None:
            violations.append(
                FragmentCompositionCheckViolation.INTERMEDIATE_ROOT_MISMATCH
            )
        return tuple(dict.fromkeys(violations))
    product = computation.product
    if product is None:
        violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
        return tuple(dict.fromkeys(violations))
    legal_value, support, evidence, binding = _product_roots_from_cut2(
        request, cut2, original_candidate=candidate
    )
    if product.legal_value_root != legal_value:
        violations.append(
            FragmentCompositionCheckViolation.LEGAL_VALUE_ROOT_MISMATCH
        )
    if product.binding_root != binding:
        violations.append(FragmentCompositionCheckViolation.BINDING_ROOT_MISMATCH)
    if product.support_root != support:
        violations.append(FragmentCompositionCheckViolation.SUPPORT_ROOT_MISMATCH)
    if product.evidence_root != evidence:
        violations.append(FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH)
    if product.occupancy_asserted:
        violations.append(FragmentCompositionCheckViolation.OCCUPANCY_ASSERTED)
    if product.construction_profile_id != profile:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if product.work_id != request.work_id:
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    # Bind semantic product fields against the frozen cut-2 account, not roots only.
    if (
        product.claimed_scope != scope
        or product.contribution_keys != cut2.account.ordered_contribution_keys
        or product.unresolved_external_placement is not False
        or product.unresolved_temporal_applicability is not True
        or product.identity_outside_profile is not True
    ):
        violations.append(
            FragmentCompositionCheckViolation.CONTRIBUTION_PRODUCT_MISMATCH
        )
    if computation.outcome is ContributionConstructionOutcome.PRODUCED:
        if computation.check_result_root:
            expected_construction_root = contribution_construction_root_for(
                request_root=request.request_root,
                legal_value_root=product.legal_value_root,
                binding_root=product.binding_root,
                check_result_root=computation.check_result_root,
                outcome=computation.outcome,
            )
            if computation.construction_root != expected_construction_root:
                violations.append(
                    FragmentCompositionCheckViolation.INTERMEDIATE_ROOT_MISMATCH
                )
    elif computation.construction_root is not None:
        violations.append(
            FragmentCompositionCheckViolation.INTERMEDIATE_ROOT_MISMATCH
        )
    if product.legal_value_root in {
        genesis.bounded_plain_section_content_bank.bank_root,
        genesis.programme_root,
        genesis.claim_root,
    }:
        violations.append(FragmentCompositionCheckViolation.PLANE_CROSSING)
    return tuple(dict.fromkeys(violations))


def _source_owned_temporal_claim_available(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    *,
    checked_account: "FragmentProgrammeClaimComputation | None" = None,
) -> bool:
    """False unless the shared checked-account predicate holds.

    Omitted ``checked_account`` returns False without reading an account.
    The only true result is ``shared_exact_checked_account_ready``.
    """
    if checked_account is None:
        return False
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        shared_exact_checked_account_ready,
    )

    return shared_exact_checked_account_ready(
        checked_account.account,
        checked_account.check_violations,
        request,
        genesis,
        cut2_account_root=cut2.account.account_root,
        ordered_contribution_keys=cut2.account.ordered_contribution_keys,
    )


def _grouping_dependency_evidence_available(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    *,
    checked_account: "FragmentProgrammeClaimComputation | None" = None,
) -> bool:
    """False unless the shared checked-account predicate holds.

    Same arguments as the temporal helper. Omitted ``checked_account``
    returns False without reading an account. There is no arm-local true.
    """
    if checked_account is None:
        return False
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        shared_exact_checked_account_ready,
    )

    return shared_exact_checked_account_ready(
        checked_account.account,
        checked_account.check_violations,
        request,
        genesis,
        cut2_account_root=cut2.account.account_root,
        ordered_contribution_keys=cut2.account.ordered_contribution_keys,
    )


def _withheld_source_owned_closure() -> SourceOwnedProgrammeClosure:
    return SourceOwnedProgrammeClosure(
        closed=False,
        claims_effective_state=False,
        checked_finland_base_origin=None,
        value_query_withheld=True,
        fixed_dates=(),
        represented_conditions=(),
        grouping_facts=(),
        named_residuals=(),
        furniture_facts=(),
        applicability_relation_id=MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION,
        grouping_disposition=GROUPING_DEPENDENCY_MISSING_SEMANTICS,
        grouping_evidence_root=None,
        owner_profile_id=None,
        owner_account_root=None,
    )


# Source-construction completeness recomputes this composition. The
# re-entered call does not ask the owner again. Depth is per context: one
# request's re-entry must not withhold a different context.
_source_owned_close_depth: contextvars.ContextVar[int] = contextvars.ContextVar(
    "fi_source_owned_close_depth",
    default=0,
)
# Compositions already on the stack, and compositions entered from a close.
_composition_depth: contextvars.ContextVar[int] = contextvars.ContextVar(
    "fi_composition_depth",
    default=0,
)
# The default composition's own check. Re-entered checks are not that check.
_owner_check: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "fi_composition_owner_check",
    default=False,
)
_check_depth: contextvars.ContextVar[int] = contextvars.ContextVar(
    "fi_composition_check_depth",
    default=0,
)


def close_source_owned_programme(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
) -> SourceOwnedProgrammeClosure:
    """Project the source-construction account. Do not read cut-4 helpers.

    A fully produced account closes and keeps its admitted dates and
    represented conditions. An account that is not produced keeps an
    admitted fixed date already on that account, the represented
    conditions that account already carries, the retained grouping
    classifications that account already carries, the named residuals
    that account already carries, and the furniture classifications that
    account already carries. Those conditions, grouping facts, and
    furniture facts have no calendar date. Signing is issuance, not a
    date. A residual is not a date. A grouping row the account
    already has, with no witness, withholds the closure, including the
    date. A residual row the account already has, with no residual root,
    withholds the closure, including the date. A furniture row the account
    already has, with no witness, withholds the closure, including the
    date. The residual stays on the account. Unread source contributes no
    date. A re-entered call, made while this projection is already running,
    stays withheld.
    """
    closure, _account = _source_owned_programme_projection(request, genesis, cut2)
    return closure


def _source_owned_programme_projection(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
) -> tuple[SourceOwnedProgrammeClosure, "FragmentProgrammeClaimAccount | None"]:
    """Same projection as ``close_source_owned_programme``, plus its account.

    The account is the one ``compute_fragment_programme_claims`` already
    returned. This does not call that computer again. The account is
    ``None`` when the projection returns before that call.
    """
    if _source_owned_close_depth.get():
        return _withheld_source_owned_closure(), None
    token = _source_owned_close_depth.set(_source_owned_close_depth.get() + 1)
    try:
        return _project_source_owned_programme(request, genesis, cut2)
    finally:
        _source_owned_close_depth.reset(token)


def _source_owned_closure_from_account(
    account: "FragmentProgrammeClaimAccount",
    *,
    profile_read: bool,
) -> SourceOwnedProgrammeClosure:
    """Project a source-owned closure from an account already built.

    Does not call the claims computer. ``profile_read`` is the projection's
    own read of that account, not a second computation.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        TEMPORAL_APPLICABILITY_POPULATION,
        FragmentProgrammeClaimOutcome,
        GroupingArmDisposition,
        NamedResidualRow,
        OccurrenceDisposition,
        TemporalExpressionKind,
    )
    from lawvm.finland.enactment_genesis.furniture_source_construction import (
        DOCUMENT_NUMBER_RETAINED,
        DOCUMENT_YEAR_RETAINED,
        FORMULA_RETAINED,
        FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
        FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1,
        FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1,
        SIGNING_RETAINED,
    )
    from lawvm.finland.enactment_genesis.operative_source_construction import (
        FPCP_DOMAIN_CONDITION_NO_TEXT_STATE_COMMENCEMENT_V1,
        FPCP_OPERATIVE_NO_GENESIS_MEMBER_EDGE_V1,
        SEC2_GROUPING_RETAINED,
        SEC2_TEMPORAL_RETAINED,
        SEC3_GROUPING_RETAINED,
        SEC3_TEMPORAL_RETAINED,
        SEC4_GROUPING_RETAINED,
        SEC4_TEMPORAL_RETAINED,
        SEC8_GROUPING_RETAINED,
        SEC8_TEMPORAL_RETAINED,
    )
    from lawvm.finland.regulated_action_validity.types import (
        RETAINED_REGULATED_ACTION_CONDITION,
    )

    admitted_dates = tuple(
        occ
        for occ in account.temporal_occurrences
        if occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
    )
    produced = (
        profile_read
        and account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
        and account.named_residuals == ()
        and account.grouping.disposition is GroupingArmDisposition.EVIDENCED_EMPTY_NA
        and account.grouping.grouping_evidence_root is not None
        and account.grouping.empty_coverage is not None
        and bool(admitted_dates)
    )
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    fixed_dates: list[SourceOwnedTemporalFact] = []
    if profile_read and admitted_dates:
        for occ in admitted_dates:
            atom = atoms.get(occ.syntax_witness.coverage_atom_id)
            if (
                atom is None
                or not occ.occurrence_evidence_root
                or not occ.payload.calendar_date
            ):
                return _withheld_source_owned_closure()
            fixed_dates.append(
                SourceOwnedTemporalFact(
                    claim_kind=(
                        FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY
                        if occ.expression_kind
                        is TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_EXPIRY
                        else FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
                    ),
                    evidence_root=occ.occurrence_evidence_root,
                    section_eid=atom.section_eid,
                    retained_classification=None,
                    calendar_date=occ.payload.calendar_date,
                )
            )
    def represented_conditions() -> tuple[SourceOwnedTemporalFact, ...] | None:
        operative_ids = {
            SEC2_TEMPORAL_RETAINED,
            SEC3_TEMPORAL_RETAINED,
            SEC4_TEMPORAL_RETAINED,
            SEC8_TEMPORAL_RETAINED,
        }
        represented_ids = operative_ids | {RETAINED_REGULATED_ACTION_CONDITION}
        represented: list[SourceOwnedTemporalFact] = []
        for row in account.atom_dispositions:
            if row.relation_id != TEMPORAL_APPLICABILITY_POPULATION:
                continue
            classification = row.retained_classification
            if classification not in represented_ids:
                continue
            if (
                classification in operative_ids
                and row.irrelevance_rule_id
                != FPCP_DOMAIN_CONDITION_NO_TEXT_STATE_COMMENCEMENT_V1
            ):
                continue
            atom = atoms.get(row.atom_id)
            if atom is None or not row.witness_root:
                return None
            represented.append(
                SourceOwnedTemporalFact(
                    claim_kind=FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED,
                    evidence_root=row.witness_root,
                    section_eid=atom.section_eid,
                    retained_classification=classification,
                    calendar_date=None,
                )
            )
        return tuple(represented)

    def grouping_facts() -> tuple[SourceOwnedGroupingFact, ...] | None:
        grouping_ids = {
            SEC2_GROUPING_RETAINED,
            SEC3_GROUPING_RETAINED,
            SEC4_GROUPING_RETAINED,
            SEC8_GROUPING_RETAINED,
        }
        retained: list[SourceOwnedGroupingFact] = []
        for row in account.atom_dispositions:
            if row.relation_id != GENESIS_GROUPING_DEPENDENCY_POPULATION:
                continue
            classification = row.retained_classification
            if classification not in grouping_ids:
                continue
            if row.irrelevance_rule_id != FPCP_OPERATIVE_NO_GENESIS_MEMBER_EDGE_V1:
                continue
            atom = atoms.get(row.atom_id)
            if atom is None or not row.witness_root:
                return None
            retained.append(
                SourceOwnedGroupingFact(
                    evidence_root=row.witness_root,
                    section_eid=atom.section_eid,
                    retained_classification=classification,
                )
            )
        return tuple(retained)

    def named_residuals() -> tuple[SourceOwnedNamedResidual, ...] | None:
        copied: list[SourceOwnedNamedResidual] = []
        for row in account.named_residuals:
            if (
                type(row) is not NamedResidualRow
                or type(row.residual_id) is not str
                or not row.residual_id
                or type(row.residual_root) is not str
                or not row.residual_root
            ):
                return None
            if row.locus_section_eid is not None and type(row.locus_section_eid) is not str:
                return None
            copied.append(
                SourceOwnedNamedResidual(
                    residual_id=row.residual_id,
                    locus_section_eid=row.locus_section_eid,
                    residual_root=row.residual_root,
                )
            )
        return tuple(copied)

    def furniture_facts() -> tuple[SourceOwnedFurnitureFact, ...] | None:
        rule_by_retained = {
            DOCUMENT_YEAR_RETAINED: FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
            DOCUMENT_NUMBER_RETAINED: FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
            SIGNING_RETAINED: FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1,
            FORMULA_RETAINED: FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1,
        }
        copied: list[SourceOwnedFurnitureFact] = []
        for row in account.atom_dispositions:
            classification = row.retained_classification
            if classification not in rule_by_retained:
                continue
            if row.irrelevance_rule_id != rule_by_retained[classification]:
                continue
            atom = atoms.get(row.atom_id)
            if atom is None or not row.witness_root:
                return None
            copied.append(
                SourceOwnedFurnitureFact(
                    evidence_root=row.witness_root,
                    section_eid=atom.section_eid,
                    retained_classification=classification,
                )
            )
        return tuple(copied)

    if not produced:
        if not fixed_dates:
            return _withheld_source_owned_closure()
        unclosed_conditions = represented_conditions()
        unclosed_grouping = grouping_facts()
        unclosed_residuals = named_residuals()
        unclosed_furniture = furniture_facts()
        if (
            unclosed_conditions is None
            or unclosed_grouping is None
            or unclosed_residuals is None
            or unclosed_furniture is None
        ):
            return _withheld_source_owned_closure()
        return SourceOwnedProgrammeClosure(
            closed=False,
            claims_effective_state=False,
            checked_finland_base_origin=None,
            value_query_withheld=True,
            fixed_dates=tuple(fixed_dates),
            represented_conditions=unclosed_conditions,
            grouping_facts=unclosed_grouping,
            named_residuals=unclosed_residuals,
            furniture_facts=unclosed_furniture,
            applicability_relation_id=TEMPORAL_APPLICABILITY_POPULATION,
            grouping_disposition=GROUPING_DEPENDENCY_MISSING_SEMANTICS,
            grouping_evidence_root=None,
            owner_profile_id=None,
            owner_account_root=None,
        )
    represented = represented_conditions()
    if represented is None or furniture_facts() is None:
        return _withheld_source_owned_closure()
    return SourceOwnedProgrammeClosure(
        closed=True,
        claims_effective_state=False,
        checked_finland_base_origin=None,
        value_query_withheld=True,
        fixed_dates=tuple(fixed_dates),
        represented_conditions=tuple(represented),
        grouping_facts=(),
        named_residuals=(),
        furniture_facts=(),
        applicability_relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        grouping_disposition=GROUPING_DEPENDENCY_EVIDENCED_EMPTY_NA,
        grouping_evidence_root=account.grouping.grouping_evidence_root,
        owner_profile_id=account.profile_id,
        owner_account_root=account.account_root,
    )


def _project_source_owned_programme(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
) -> tuple[SourceOwnedProgrammeClosure, "FragmentProgrammeClaimAccount | None"]:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
        _source_bytes_from_request,
        compute_fragment_programme_claims,
    )

    owner_profile = (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4
    )
    source_bytes = _source_bytes_from_request(request)
    # The source-construction chain requires the pinned enactment bytes.
    # Any other payload is unread by that owner and stays withheld.
    if source_bytes is None:
        return _withheld_source_owned_closure(), None
    computation = compute_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=cut2.account.account_root,
        ordered_contribution_keys=cut2.account.ordered_contribution_keys,
        profile_id=owner_profile,
        source_bytes=source_bytes,
    )
    account = computation.account
    profile_read = (
        computation.check_violations == ()
        and computation.profile_id == owner_profile
        and account.profile_id == owner_profile
    )
    return (
        _source_owned_closure_from_account(account, profile_read=profile_read),
        account,
    )



def _source4_family_requested(request: FinlandEnactmentGenesisRequest) -> bool:
    """Recognize the intended exact-source family before qualification.

    Broken binding/topology for the pinned source remains on the modern
    rejection path. Other sources retain the explicit unqualified route.
    This selects a construction, not legal source or horizon.
    """
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_DIGEST,
        ORIGINAL_ENACTMENT_WORK_ID,
    )
    from lawvm.finland.source_model import content_digest_witness

    if request.work_id != ORIGINAL_ENACTMENT_WORK_ID:
        return False
    return (
        any(
            row.observed_content_digest == ORIGINAL_ENACTMENT_DIGEST
            or content_digest_witness(row.owned_bytes).digest == ORIGINAL_ENACTMENT_DIGEST
            for row in request.exact_source_topology.request.owned_byte_rows
        )
        or any(row.owned_bytes_digest == ORIGINAL_ENACTMENT_DIGEST for row in request.revision_syntax_bindings)
        or any(
            row.owned_bytes_digest == ORIGINAL_ENACTMENT_DIGEST
            for row in request.exact_source_topology.account.attempts
        )
    )


def _original_body_profile_pairing() -> str:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    )
    from lawvm.finland.enactment_genesis.original_section_construction import FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1

    return (
        "fi_original_body_genesis_profile_pairing_v1:"
        f"{FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0}+"
        f"{FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1}+"
        f"{FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1}+"
        f"{FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5}"
    )


def _plain_section_profile_pairing(request: FinlandEnactmentGenesisRequest) -> str:
    if (
        request.plain_direct_section_content_profile_id
        == FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1
    ):
        return FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_HEADING_OPTIONAL_V1
    return FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_V1


def _plain_section_source_scope(request, genesis, cut2, cut3):
    """Source scope for a plain-section programme from the farchive census.

    Coverage atoms are the request horizon. Legal contribution still requires
    the cut2 assignment and the cut3-produced whole-work section. Unclassified
    atoms stay residual at the claim overlay.
    """
    from types import SimpleNamespace

    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        reconstruct_coverage_atoms,
    )
    from lawvm.finland.enactment_genesis.original_source_scope import (
        OriginalSourceScopeRequest,
        _source_scope_from_original,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        consume_whole_work_original,
    )

    view = SimpleNamespace(
        fpcp=None,
        cut2=cut2,
        cut3=cut3,
        whole_work_original=consume_whole_work_original(genesis),
    )
    return _source_scope_from_original(
        OriginalSourceScopeRequest(request, None),
        cast("FinlandBaseBodyFragmentComputation", view),
        _coverage_atoms=reconstruct_coverage_atoms(request),
    )


def _plain_section_claim_profile(
    expected_profile: str,
    cut2,
    cut3,
    *,
    nested: bool,
    genesis,
    allow_rich_successor: bool,
) -> str:
    """Use the source-scope profile when cut2 and cut3 produced plain sections.

    Source5 stays on its own selector. This does not send another statute
    through that programme or through operative relation recognition.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
    )

    if (
        not nested
        and expected_profile == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
        and cut2.outcome is FragmentElaborationOutcome.PRODUCED
        and cut3.outcome is ContributionConstructionOutcome.PRODUCED
        and tuple(cut2.account.assignments)
    ):
        from lawvm.finland.enactment_genesis.rich_inline_source_scope import (
            produce_inline_source_scope_evidence,
        )

        if allow_rich_successor and produce_inline_source_scope_evidence(
            genesis.request, genesis
        ).bindings:
            return (
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE
            )
        return FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE
    return expected_profile


def _expected_programme_profile(
    request: FinlandEnactmentGenesisRequest,
    checked_account_profile_id: str | None,
    *,
    nested: bool,
) -> str:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    )

    if checked_account_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY:
        return FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    if checked_account_profile_id in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    ):
        return checked_account_profile_id
    if checked_account_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4 and not nested:
        return FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4
    if checked_account_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        return FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5
    if checked_account_profile_id is None and not nested and _source4_family_requested(request):
        return FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5
    # Historical opt-in miss and genuinely unqualified sources retain the old
    # non-ready account. A failed modern check never comes through this arm.
    return FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST


def _receive_programme_claim_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    fpcp: "FragmentProgrammeClaimComputation | None",
    *,
    expected_profile_id: str,
    original_inputs: "_OriginalBodyInputs | None" = None,
    cut3: ContributionConstructionComputation | None = None,
) -> "FragmentProgrammeClaimAccount | None":
    """Fresh full owning evaluation at this exact receiving boundary.

    A caller's profile, checked flag or empty violation tuple cannot choose
    the expected route or qualify an account. Returned immutable evidence is
    consumed only inside this computation.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        FragmentProgrammeClaimComputation,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
        fpcp_checker_subject_root_for, fpcp_check_result_root_for,
    )

    if expected_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        if type(fpcp) is not FragmentProgrammeClaimComputation:
            return None
        try:
            if not all(type(value) is str for value in (fpcp.profile_id, fpcp.checker_subject_root, fpcp.check_result_root)) or type(fpcp.check_violations) is not tuple:
                return None
            if type(fpcp.account) is not FragmentProgrammeClaimAccount or type(fpcp.account.profile_id) is not str:
                return None
        except AttributeError:
            return None
    if (
        fpcp is None
        or type(fpcp.account) is not FragmentProgrammeClaimAccount
        or fpcp.profile_id != expected_profile_id
        or fpcp.account.profile_id != expected_profile_id
    ):
        return None
    if fpcp.check_violations:
        return None
    received = _receive_exact_claim_account(
        request,
        genesis,
        cut2,
        fpcp.account,
        expected_profile_id=expected_profile_id,
        original_inputs=original_inputs,
        cut3=cut3,
    )
    if received is not None and expected_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        subject = fpcp_checker_subject_root_for(
            account_root=received.account_root, request_root=request.request_root,
            int_p_bank_root=received.int_p_bank_root, cut2_account_root=cut2.account.account_root,
        )
        if fpcp.checker_subject_root != subject or fpcp.check_result_root != fpcp_check_result_root_for(subject_root=subject, verdict="pass", violations=()):
            return None
    return received


def _receive_exact_claim_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    account: "FragmentProgrammeClaimAccount | None",
    *,
    expected_profile_id: str,
    original_inputs: "_OriginalBodyInputs | None" = None,
    cut3: ContributionConstructionComputation | None = None,
) -> "FragmentProgrammeClaimAccount | None":
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
        _check_original_body_claim_account,
        _source_bytes_from_request,
        check_fragment_programme_claims,
    )

    if type(account) is not FragmentProgrammeClaimAccount or account.profile_id != expected_profile_id:
        return None
    token = _source_owned_close_depth.set(_source_owned_close_depth.get() + 1)
    try:
        if expected_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
            if original_inputs is None:
                return None
            violations = _check_original_body_claim_account(
                request, genesis, account, cut2, original_inputs.original,
                source_bytes=_source_bytes_from_request(request), original_inputs=original_inputs,
            )
        else:
            from lawvm.finland.enactment_genesis.fragment_programme_claims import (
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
            )

            source_scope = None
            if expected_profile_id in (
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
            ):
                # A public checker must not reseal cut 3. The caller passes the
                # already-computed subject it is checking.
                if cut3 is None:
                    return None
                source_scope = _plain_section_source_scope(request, genesis, cut2, cut3)
            violations = check_fragment_programme_claims(
                request, genesis, account, cut2_account_root=cut2.account.account_root,
                ordered_contribution_keys=cut2.account.ordered_contribution_keys,
                source_bytes=_source_bytes_from_request(request),
                source_scope=source_scope,
            )
    finally:
        _source_owned_close_depth.reset(token)
    return None if violations else account


def _receive_source_owned_programme(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    account: "FragmentProgrammeClaimAccount | None",
) -> tuple[SourceOwnedProgrammeClosure, bool]:
    """Standalone source4 receiver; modern body shares its one admission."""
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
    )

    received = _receive_exact_claim_account(
        request,
        genesis,
        cut2,
        account,
        expected_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
    )
    if received is None:
        return _withheld_source_owned_closure(), _source4_family_requested(request)
    return _source_owned_closure_from_account(received, profile_read=True), False


def _ready_programme_account(
    account: "FragmentProgrammeClaimAccount | None",
    *,
    expected_profile_id: str,
    ordered_contribution_keys: tuple[str, ...],
) -> "FragmentProgrammeClaimAccount | None":
    """Project eligibility only inside this boundary's owning evaluation.

    Source5's canonical owner checks the complete declared member/source
    product and its PRODUCED biconditional. Its result needs no second
    summary/attachment/coverage traversal. Historical laws stay explicit.
    No public receiving entry accepts a profile/outcome in place of that
    fresh evaluation; Source5 citation has no unreceived fallback here.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
        FragmentProgrammeClaimOutcome,
        _exact_checked_account_ready_laws,
    )

    # FIRST is the explicit unqualified evidence route. The body has not
    # received its account as programme-ready, so it cannot enter these laws.
    if expected_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST:
        return None
    if expected_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        return account if (
            account is not None and account.profile_id == expected_profile_id
            and account.ordered_contribution_keys == ordered_contribution_keys
            and account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
        ) else None
    if (
        account is not None
        and account.profile_id == expected_profile_id
        and _exact_checked_account_ready_laws(
            account,
            ordered_contribution_keys=ordered_contribution_keys,
        )
    ):
        return account
    return None


def _build_expected_cut4_commitment(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    cut3: ContributionConstructionComputation,
    *,
    checked_account: "FragmentProgrammeClaimComputation | None" = None,
) -> tuple[ProgrammeClosureOutcome, ExactProgrammeCommitment | None]:
    """Explicit historical J3 constructor, with its fresh receiving check."""
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    )

    expected = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    account = _receive_programme_claim_account(
        request,
        genesis,
        cut2,
        checked_account,
        expected_profile_id=expected,
        cut3=cut3,
    )
    ready = _ready_programme_account(
        account, ordered_contribution_keys=cut2.account.ordered_contribution_keys, expected_profile_id=expected
    )
    return _build_cut4_from_account(request, genesis, cut2, cut3, ready_account=ready)


def _build_cut4_from_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    cut3: ContributionConstructionComputation,
    *,
    ready_account: "FragmentProgrammeClaimAccount | None",
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> tuple[ProgrammeClosureOutcome, ExactProgrammeCommitment | None]:
    if (
        cut3.outcome is not ContributionConstructionOutcome.PRODUCED
        or cut3.product is None
        or cut3.check_violations
    ):
        return ProgrammeClosureOutcome.WITHHELD, None

    profile = FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1 if original_inputs is None else FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    revision_by_occurrence = {} if original_inputs is None else {source.occurrence.occurrence_id: source.revision_id for source in original_inputs.sources}
    product = cut3.product
    members: list[FragmentProgrammeMemberRow] = []
    crosswalk: list[FragmentProgrammeCrosswalkRow] = []
    temporal: list[FragmentTemporalClaimRow] = []
    contrib_by_key = {
        row.contribution_key: row
        for row in (genesis.bounded_plain_section_content_bank.contributions if original_inputs is None else cut2.account.assignments)
    }
    ready = ready_account is not None
    bundles_by_key = {}
    if ready and ready_account is not None:
        bundles_by_key = {
            bundle.contribution_key: bundle
            for bundle in ready_account.member_bundles
        }
    for key in cut2.account.ordered_contribution_keys:
        contrib = contrib_by_key[key]
        if original_inputs is None:
            # The explicit historical owner supplies plain contributions.
            if type(contrib) is not PlainSectionContentContribution:
                raise AssertionError("invariant violated: type(contrib) is PlainSectionContentContribution")
            revision = contrib.revision_id
        else:
            revision = revision_by_occurrence[contrib.source_section_occurrence_id]
        member_id = f"fragment_member:{key}"
        member_root = fragment_programme_member_root_for(
            member_id=member_id,
            contribution_key=key,
            source_section_occurrence_id=contrib.source_section_occurrence_id,
            content_value_root=contrib.content_value_root,
            revision_id=revision,
        )
        members.append(
            FragmentProgrammeMemberRow(
                member_id=member_id,
                contribution_key=key,
                source_section_occurrence_id=contrib.source_section_occurrence_id,
                content_value_root=contrib.content_value_root,
                revision_id=revision,
                member_root=member_root,
            )
        )
        crosswalk.append(
            FragmentProgrammeCrosswalkRow(
                source_section_occurrence_id=contrib.source_section_occurrence_id,
                member_id=member_id,
                contribution_key=key,
                crosswalk_root=fragment_programme_crosswalk_root_for(
                    source_section_occurrence_id=(
                        contrib.source_section_occurrence_id
                    ),
                    member_id=member_id,
                    contribution_key=key,
                ),
            )
        )
        # False predicate keeps MISSING_SEMANTICS. The successor true path
        # projects the member summary root. No unresolved-null arm remains.
        if ready:
            bundle = bundles_by_key[key]
            claim_kind = FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
            evidence_root = bundle.summary_evidence_root
        else:
            claim_kind = FragmentTemporalClaimKind.MISSING_SEMANTICS
            evidence_root = None
        temporal.append(
            FragmentTemporalClaimRow(
                member_id=member_id,
                claim_kind=claim_kind,
                evidence_root=evidence_root,
                claim_root=fragment_temporal_claim_root_for(
                    member_id=member_id,
                    claim_kind=claim_kind,
                    evidence_root=evidence_root,
                ),
            )
        )

    if ready and ready_account is not None:
        grouping_disposition = GROUPING_DEPENDENCY_EVIDENCED_EMPTY_NA
        grouping_evidence = ready_account.grouping.grouping_evidence_root
        outcome = ProgrammeClosureOutcome.PRODUCED
    else:
        grouping_disposition = GROUPING_DEPENDENCY_MISSING_SEMANTICS
        grouping_evidence = None
        outcome = ProgrammeClosureOutcome.WITHHELD

    exact = enactment_genesis_programme_exact_root_for(
        programme_profile_id=profile,
        member_roots=tuple(row.member_root for row in members),
        crosswalk_roots=tuple(row.crosswalk_root for row in crosswalk),
        temporal_claim_roots=tuple(row.claim_root for row in temporal),
        grouping_dependency_disposition=grouping_disposition,
        grouping_dependency_evidence_root=grouping_evidence,
        genesis_contribution_legal_value_root=product.legal_value_root,
        genesis_contribution_binding_root=product.binding_root,
        cut3_check_result_root=cut3.check_result_root,
        bss_claim_root=request.bound_bss_claim_root,
        bss_source_set_root=request.bound_bss_source_set_root,
        observation_account_root=genesis.account.account_root,
    )
    commitment = ExactProgrammeCommitment(
        programme_profile_id=profile,
        enactment_genesis_programme_exact_root=exact,
        members=tuple(members),
        crosswalk=tuple(crosswalk),
        temporal_claims=tuple(temporal),
        grouping_dependency_disposition=grouping_disposition,
        grouping_dependency_evidence_root=grouping_evidence,
        genesis_contribution_legal_value_root=product.legal_value_root,
        genesis_contribution_binding_root=product.binding_root,
        cut3_check_result_root=cut3.check_result_root,
        bss_claim_root=request.bound_bss_claim_root,
        bss_source_set_root=request.bound_bss_source_set_root,
        observation_account_root=genesis.account.account_root,
    )
    return outcome, commitment


def check_programme_closure(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    cut3: ContributionConstructionComputation,
    computation: ProgrammeClosureComputation,
    *,
    checked_account: "FragmentProgrammeClaimComputation | None" = None,
    expected_profile_id: str | None = None,
    original: "WholeWorkOriginalConsumption | None" = None,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Receive cut-4 independently; the default verifies historical J3.

    A modern caller supplies Source5 and its actual original subject. The
    historical Source4 route remains explicit.
    The candidate profile never selects that expectation.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    )

    expected = expected_profile_id or FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    if expected == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        from lawvm.finland.enactment_genesis.check import check_finland_enactment_genesis
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import _receive_original_body_inputs

        if original is None or check_finland_enactment_genesis(request, genesis):
            return (FragmentCompositionCheckViolation.UPSTREAM_CHECK_FAILED,)
        inputs = _receive_original_body_inputs(genesis, original)
        if inputs is None:
            return (FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH,)
        cut2_issues = _check_fragment_elaboration_from_inputs(request, genesis, cut2, _original_inputs=inputs)
        if cut2_issues:
            return cut2_issues
        cut3_issues = _check_contribution_construction_from_inputs(request, genesis, cut2, cut3, _original_inputs=inputs)
        if cut2_issues or cut3_issues:
            return tuple(dict.fromkeys((*cut2_issues, *cut3_issues)))
        cut3_product = cut3.product
        if not _cut_check_binding_matches(
            cut="cut2", profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1,
            request=request, int_p_bank_root=cut2.account.int_p_bank_root,
            claimed_legal_value_root=None, claimed_binding_root=None,
            claimed_elaboration_account_root=cut2.account.account_root,
            checker_subject_root=cut2.checker_subject_root, check_result_root=cut2.check_result_root,
            independent_violations=cut2_issues, carried_violations=cut2.check_violations,
        ) or not _cut_check_binding_matches(
            cut="cut3", profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1,
            request=request, int_p_bank_root=cut2.account.int_p_bank_root,
            claimed_legal_value_root=None if cut3_product is None else cut3_product.legal_value_root,
            claimed_binding_root=None if cut3_product is None else cut3_product.binding_root,
            claimed_elaboration_account_root=cut2.account.account_root,
            checker_subject_root=cut3.checker_subject_root, check_result_root=cut3.check_result_root,
            independent_violations=cut3_issues, carried_violations=cut3.check_violations,
        ):
            return (FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE,)
        received = _receive_programme_claim_account(
            request,
            genesis,
            cut2,
            checked_account,
            expected_profile_id=expected,
            original_inputs=inputs,
            cut3=cut3,
        )
        ready = _ready_programme_account(received, ordered_contribution_keys=cut2.account.ordered_contribution_keys, expected_profile_id=expected)
        return _check_programme_closure_from_account(
            request, genesis, cut2, cut3, computation, ready_account=ready, original_inputs=inputs,
        )
    account = None
    if expected in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
    ):
        account = _receive_programme_claim_account(
            request,
            genesis,
            cut2,
            checked_account,
            expected_profile_id=expected,
            cut3=cut3,
        )
    ready_account = _ready_programme_account(
        account, ordered_contribution_keys=cut2.account.ordered_contribution_keys, expected_profile_id=expected
    )
    return _check_programme_closure_from_account(request, genesis, cut2, cut3, computation, ready_account=ready_account)


def _check_programme_closure_from_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    cut3: ContributionConstructionComputation,
    computation: ProgrammeClosureComputation,
    *,
    ready_account: "FragmentProgrammeClaimAccount | None",
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Check cut-4 fields inside the boundary that received this account.

    The public entry freshly evaluates the owner before calling this pure
    projection. No candidate ready flag or caller violation tuple enters it.
    """
    if original_inputs is not None and not _original_body_cut4_species_holds(computation):
        return (FragmentCompositionCheckViolation.PROGRAMME_MEMBER_CARDINALITY,)
    violations: list[FragmentCompositionCheckViolation] = []
    profile = FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1 if original_inputs is None else FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    revision_by_occurrence = {} if original_inputs is None else {source.occurrence.occurrence_id: source.revision_id for source in original_inputs.sources}
    cut3_ok = (
        cut3.outcome is ContributionConstructionOutcome.PRODUCED
        and cut3.product is not None
        and not cut3.check_violations
    )
    ready = ready_account is not None
    temporal_owned = grouping_owned = ready
    summary_by_member: dict[str, str | None] = {}
    grouping_evidence_expected: str | None = None
    if ready and ready_account is not None:
        summary_by_member = {
            bundle.member_id: bundle.summary_evidence_root
            for bundle in ready_account.member_bundles
        }
        grouping_evidence_expected = (
            ready_account.grouping.grouping_evidence_root
        )
    if not cut3_ok:
        expected_outcome = ProgrammeClosureOutcome.WITHHELD
        if computation.commitment is not None:
            violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
        if computation.outcome is not expected_outcome and not (
            computation.outcome is ProgrammeClosureOutcome.CONTRADICTED
            and computation.check_violations
        ):
            violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
        return tuple(dict.fromkeys(violations))

    expected_outcome = (
        ProgrammeClosureOutcome.PRODUCED
        if temporal_owned and grouping_owned
        else ProgrammeClosureOutcome.WITHHELD
    )
    if computation.outcome is not expected_outcome:
        if not (
            computation.outcome is ProgrammeClosureOutcome.CONTRADICTED
            and expected_outcome is ProgrammeClosureOutcome.PRODUCED
            and computation.check_violations
        ):
            violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
    if computation.profile_id != profile:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)

    commitment = computation.commitment
    if commitment is None:
        violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
        return tuple(dict.fromkeys(violations))

    product = cut3.product
    if product is None:
        raise AssertionError("invariant violated: product is not None")
    expected_keys = cut2.account.ordered_contribution_keys
    contrib_by_key = {
        row.contribution_key: row
        for row in (genesis.bounded_plain_section_content_bank.contributions if original_inputs is None else cut2.account.assignments)
    }
    if len(commitment.members) != len(expected_keys):
        violations.append(
            FragmentCompositionCheckViolation.PROGRAMME_MEMBER_CARDINALITY
        )
    if len(commitment.members) != len({m.member_id for m in commitment.members}):
        violations.append(
            FragmentCompositionCheckViolation.PROGRAMME_MEMBER_CARDINALITY
        )
    member_ids = {row.member_id for row in commitment.members}
    for key, member in zip(expected_keys, commitment.members, strict=False):
        if len(commitment.members) != len(expected_keys):
            break
        expected_member_id = f"fragment_member:{key}"
        contrib = contrib_by_key.get(key)
        if contrib is None:
            expected_revision = None
        elif original_inputs is None:
            if type(contrib) is not PlainSectionContentContribution:
                raise AssertionError("invariant violated: type(contrib) is PlainSectionContentContribution")
            expected_revision = contrib.revision_id
        else:
            expected_revision = revision_by_occurrence.get(contrib.source_section_occurrence_id)
        if (
            member.member_id != expected_member_id
            or member.contribution_key != key
            or contrib is None
            or member.source_section_occurrence_id
            != contrib.source_section_occurrence_id
            or member.content_value_root != contrib.content_value_root
            or member.revision_id != expected_revision
        ):
            violations.append(
                FragmentCompositionCheckViolation.PROGRAMME_MEMBER_CARDINALITY
            )
        recomputed = fragment_programme_member_root_for(
            member_id=member.member_id,
            contribution_key=member.contribution_key,
            source_section_occurrence_id=member.source_section_occurrence_id,
            content_value_root=member.content_value_root,
            revision_id=member.revision_id,
        )
        if member.member_root != recomputed:
            violations.append(
                FragmentCompositionCheckViolation.PROGRAMME_MEMBER_CARDINALITY
            )

    members_by_id = {row.member_id: row for row in commitment.members}
    if len(commitment.crosswalk) != len(commitment.members):
        violations.append(FragmentCompositionCheckViolation.PROGRAMME_CROSSWALK)
    seen_sources: set[str] = set()
    seen_crosswalk_members: set[str] = set()
    for row in commitment.crosswalk:
        if row.source_section_occurrence_id in seen_sources:
            violations.append(FragmentCompositionCheckViolation.PROGRAMME_CROSSWALK)
        seen_sources.add(row.source_section_occurrence_id)
        if row.member_id in seen_crosswalk_members:
            violations.append(FragmentCompositionCheckViolation.PROGRAMME_CROSSWALK)
        seen_crosswalk_members.add(row.member_id)
        member = members_by_id.get(row.member_id)
        # Crosswalk must bind the corresponding member's source + contribution —
        # membership alone admits crosswired / foreign source rows.
        if (
            member is None
            or member.source_section_occurrence_id
            != row.source_section_occurrence_id
            or member.contribution_key != row.contribution_key
        ):
            violations.append(FragmentCompositionCheckViolation.PROGRAMME_CROSSWALK)
        recomputed = fragment_programme_crosswalk_root_for(
            source_section_occurrence_id=row.source_section_occurrence_id,
            member_id=row.member_id,
            contribution_key=row.contribution_key,
        )
        if row.crosswalk_root != recomputed:
            violations.append(FragmentCompositionCheckViolation.PROGRAMME_CROSSWALK)
    if seen_crosswalk_members != member_ids:
        violations.append(FragmentCompositionCheckViolation.PROGRAMME_CROSSWALK)

    if len(commitment.temporal_claims) != len(commitment.members):
        violations.append(FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING)
    seen_temporal_members: set[str] = set()
    for claim in commitment.temporal_claims:
        if claim.member_id not in member_ids:
            violations.append(FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING)
        if claim.member_id in seen_temporal_members:
            # Exact member coverage — substitution/duplication is not totality.
            violations.append(FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING)
        seen_temporal_members.add(claim.member_id)
        recomputed = fragment_temporal_claim_root_for(
            member_id=claim.member_id,
            claim_kind=claim.claim_kind,
            evidence_root=claim.evidence_root,
        )
        if claim.claim_root != recomputed:
            violations.append(FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING)
        # Non-null evidence digests must resolve to a typed source-owned
        # emptiness/N/A or temporal witness. No owner ⇒ refuse invented hashes.
        if claim.evidence_root is not None:
            if not temporal_owned and not grouping_owned:
                violations.append(
                    FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH
                )
            elif claim.claim_kind is FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA:
                if not grouping_owned:
                    violations.append(
                        FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH
                    )
            elif claim.claim_kind is FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED:
                if not temporal_owned:
                    violations.append(
                        FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH
                    )
            elif claim.claim_kind is FragmentTemporalClaimKind.MISSING_SEMANTICS:
                violations.append(
                    FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH
                )
            elif (
                claim.claim_kind
                is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
            ):
                expected_root = summary_by_member.get(claim.member_id)
                if (
                    not ready
                    or expected_root is None
                    or claim.evidence_root != expected_root
                ):
                    violations.append(
                        FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH
                    )
        if claim.claim_kind is FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA:
            if claim.evidence_root is None:
                violations.append(
                    FragmentCompositionCheckViolation.TEMPORAL_EMPTY_UNEVIDENCED
                )
            if ready:
                violations.append(
                    FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING
                )
        elif claim.claim_kind is FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED:
            violations.append(
                FragmentCompositionCheckViolation.TEMPORAL_CONTINGENCY_WITHOUT_SOURCE
            )
        elif claim.claim_kind is FragmentTemporalClaimKind.MISSING_SEMANTICS:
            if computation.outcome is ProgrammeClosureOutcome.PRODUCED or ready:
                violations.append(
                    FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING
                )
        elif (
            claim.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
        ):
            expected_root = summary_by_member.get(claim.member_id)
            if not ready or claim.evidence_root is None or expected_root is None:
                violations.append(
                    FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING
                )
            elif claim.evidence_root != expected_root:
                violations.append(
                    FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH
                )
        else:
            violations.append(FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING)
    if seen_temporal_members != member_ids:
        violations.append(FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING)

    if (
        commitment.grouping_dependency_disposition
        == GROUPING_DEPENDENCY_MISSING_SEMANTICS
        or commitment.grouping_dependency_evidence_root is None
    ):
        if computation.outcome is ProgrammeClosureOutcome.PRODUCED:
            violations.append(
                FragmentCompositionCheckViolation.GROUPING_DEPENDENCY_MISSING
            )
        elif not grouping_owned and (
            commitment.grouping_dependency_disposition
            != GROUPING_DEPENDENCY_MISSING_SEMANTICS
            or commitment.grouping_dependency_evidence_root is not None
        ):
            violations.append(
                FragmentCompositionCheckViolation.GROUPING_DEPENDENCY_MISSING
            )
    elif not grouping_owned:
        violations.append(
            FragmentCompositionCheckViolation.GROUPING_DEPENDENCY_MISSING
        )
    if ready and (
        commitment.grouping_dependency_disposition
        != GROUPING_DEPENDENCY_EVIDENCED_EMPTY_NA
        or commitment.grouping_dependency_evidence_root is None
        or commitment.grouping_dependency_evidence_root != grouping_evidence_expected
    ):
        violations.append(
            FragmentCompositionCheckViolation.GROUPING_DEPENDENCY_MISSING
        )

    if commitment.cut3_check_result_root != cut3.check_result_root:
        violations.append(FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE)
    if commitment.genesis_contribution_legal_value_root != product.legal_value_root:
        violations.append(
            FragmentCompositionCheckViolation.LEGAL_VALUE_ROOT_MISMATCH
        )
    if commitment.genesis_contribution_binding_root != product.binding_root:
        violations.append(FragmentCompositionCheckViolation.BINDING_ROOT_MISMATCH)
    if commitment.bss_claim_root != request.bound_bss_claim_root:
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    if commitment.bss_source_set_root != request.bound_bss_source_set_root:
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    if commitment.observation_account_root != genesis.account.account_root:
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    if commitment.programme_profile_id != profile:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)

    try:
        expected_exact = enactment_genesis_programme_exact_root_for(
            programme_profile_id=commitment.programme_profile_id,
            member_roots=tuple(row.member_root for row in commitment.members),
            crosswalk_roots=tuple(
                row.crosswalk_root for row in commitment.crosswalk
            ),
            temporal_claim_roots=tuple(
                row.claim_root for row in commitment.temporal_claims
            ),
            grouping_dependency_disposition=(
                commitment.grouping_dependency_disposition
            ),
            grouping_dependency_evidence_root=(
                commitment.grouping_dependency_evidence_root
            ),
            genesis_contribution_legal_value_root=(
                commitment.genesis_contribution_legal_value_root
            ),
            genesis_contribution_binding_root=(
                commitment.genesis_contribution_binding_root
            ),
            cut3_check_result_root=commitment.cut3_check_result_root,
            bss_claim_root=commitment.bss_claim_root,
            bss_source_set_root=commitment.bss_source_set_root,
            observation_account_root=commitment.observation_account_root,
        )
    except RootError:
        violations.append(
            FragmentCompositionCheckViolation.PROGRAMME_EXACT_ROOT_MISMATCH
        )
    else:
        if commitment.enactment_genesis_programme_exact_root != expected_exact:
            violations.append(
                FragmentCompositionCheckViolation.PROGRAMME_EXACT_ROOT_MISMATCH
            )
    if commitment.enactment_genesis_programme_exact_root == genesis.programme_root:
        violations.append(FragmentCompositionCheckViolation.PLANE_CROSSING)

    if computation.outcome is ProgrammeClosureOutcome.PRODUCED:
        if computation.check_result_root:
            expected_closure = programme_closure_root_for(
                request_root=request.request_root,
                exact_root=commitment.enactment_genesis_programme_exact_root,
                check_result_root=computation.check_result_root,
                outcome=computation.outcome,
            )
            if computation.closure_root != expected_closure:
                violations.append(
                    FragmentCompositionCheckViolation.INTERMEDIATE_ROOT_MISMATCH
                )
    elif computation.closure_root is not None:
        violations.append(
            FragmentCompositionCheckViolation.INTERMEDIATE_ROOT_MISMATCH
        )
    return tuple(dict.fromkeys(violations))


# --- Producers ---------------------------------------------------------------


def _fragment_composition_outcome(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    cut3: ContributionConstructionComputation,
    cut4: ProgrammeClosureComputation | None,
) -> FragmentCompositionOutcome:
    """Aggregate actual cuts; None is an unrequested, nonready fourth stage.

    The full composition always supplies its sealed cut4. J4's historical
    shape projection requests only cuts2/3, so cannot acquire PRODUCED here.
    This projection is not a certificate for a supplied programme account.
    """
    if (
        cut2.outcome is FragmentElaborationOutcome.PRODUCED
        and cut3.outcome is ContributionConstructionOutcome.PRODUCED
        and cut4 is not None
        and cut4.outcome is ProgrammeClosureOutcome.PRODUCED
        and not cut2.check_violations
        and not cut3.check_violations
        and not cut4.check_violations
    ):
        return FragmentCompositionOutcome.PRODUCED
    if (
        cut2.outcome is FragmentElaborationOutcome.CONTRADICTED
        or cut3.outcome is ContributionConstructionOutcome.CONTRADICTED
        or (cut4 is not None and cut4.outcome is ProgrammeClosureOutcome.CONTRADICTED)
    ):
        return FragmentCompositionOutcome.CONTRADICTED
    if (
        cut2.outcome is FragmentElaborationOutcome.UNAVAILABLE
        or request.base_source_set.outcome is not BaseSourceSetOutcome.PRODUCED
    ):
        return FragmentCompositionOutcome.UNAVAILABLE
    if genesis.outcome is EnactmentGenesisOutcome.PRODUCED and (
        cut2.outcome is not FragmentElaborationOutcome.PRODUCED
    ):
        return FragmentCompositionOutcome.OBSERVATION_ONLY_CONTINUATION
    return FragmentCompositionOutcome.WITHHELD


def _seal_cut2(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> FragmentElaborationComputation:
    outcome, account = _build_expected_cut2_account(request, genesis, original_inputs=original_inputs)
    profile = FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1 if original_inputs is None else FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    subject = cut_checker_subject_root_for(
        cut="cut2",
        profile_id=profile,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=account.int_p_bank_root,
        claimed_legal_value_root=None,
        claimed_binding_root=None,
        claimed_elaboration_account_root=account.account_root,
    )
    # Seal cut-2, then validate through the independent relational checker.
    provisional = FragmentElaborationComputation(
        profile_id=profile,
        outcome=outcome,
        account=account,
        elaboration_root=(
            fragment_elaboration_root_for(
                request_root=request.request_root,
                account_root=account.account_root,
                outcome=outcome,
                profile_id=profile,
            )
            if outcome is FragmentElaborationOutcome.PRODUCED
            else None
        ),
        checker_subject_root=subject,
        check_result_root="",  # filled after check
        check_violations=(),
    )
    violations = _check_fragment_elaboration_from_inputs(request, genesis, provisional, _original_inputs=original_inputs)
    verdict = "pass" if not violations else "fail"
    if violations and outcome is FragmentElaborationOutcome.PRODUCED:
        # Should not happen for honest builder; demote to contradicted.
        outcome = FragmentElaborationOutcome.CONTRADICTED
        provisional = FragmentElaborationComputation(
            profile_id=provisional.profile_id,
            outcome=outcome,
            account=account,
            elaboration_root=None,
            checker_subject_root=subject,
            check_result_root="",
            check_violations=violations,
        )
    result_root = cut_check_result_root_for(
        subject_root=subject,
        verdict=verdict,
        violations=violations,
    )
    return FragmentElaborationComputation(
        profile_id=provisional.profile_id,
        outcome=outcome,
        account=account,
        elaboration_root=(
            fragment_elaboration_root_for(
                request_root=request.request_root,
                account_root=account.account_root,
                outcome=outcome,
                profile_id=profile,
            )
            if outcome is FragmentElaborationOutcome.PRODUCED
            else None
        ),
        checker_subject_root=subject,
        check_result_root=result_root,
        check_violations=violations,
    )


def _seal_cut3(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    *,
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> ContributionConstructionComputation:
    outcome, product = _build_expected_cut3_product(request, genesis, cut2, original_inputs=original_inputs)
    profile = FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1 if original_inputs is None else FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    subject = cut_checker_subject_root_for(
        cut="cut3",
        profile_id=profile,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        claimed_legal_value_root=(
            None if product is None else product.legal_value_root
        ),
        claimed_binding_root=None if product is None else product.binding_root,
        claimed_elaboration_account_root=cut2.account.account_root,
    )
    provisional = ContributionConstructionComputation(
        profile_id=profile,
        outcome=outcome,
        product=product,
        checker_subject_root=subject,
        check_result_root="",
        check_violations=(),
        construction_root=None,
    )
    violations = _check_contribution_construction_from_inputs(
        request, genesis, cut2, provisional, _original_inputs=original_inputs
    )
    if violations and outcome is ContributionConstructionOutcome.PRODUCED:
        outcome = ContributionConstructionOutcome.CONTRADICTED
        product = None
    result_root = cut_check_result_root_for(
        subject_root=subject,
        verdict="pass" if not violations else "fail",
        violations=violations,
    )
    construction_root = None
    if outcome is ContributionConstructionOutcome.PRODUCED and product is not None:
        construction_root = contribution_construction_root_for(
            request_root=request.request_root,
            legal_value_root=product.legal_value_root,
            binding_root=product.binding_root,
            check_result_root=result_root,
            outcome=outcome,
        )
    return ContributionConstructionComputation(
        profile_id=profile,
        outcome=outcome,
        product=product,
        checker_subject_root=subject,
        check_result_root=result_root,
        check_violations=violations,
        construction_root=construction_root,
    )


def _seal_cut4(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    cut3: ContributionConstructionComputation,
    *,
    checked_account: "FragmentProgrammeClaimComputation | None" = None,
) -> ProgrammeClosureComputation:
    """Historical J3 construction; modern composition uses its received owner."""
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    )

    expected = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    account = _receive_programme_claim_account(
        request,
        genesis,
        cut2,
        checked_account,
        expected_profile_id=expected,
        cut3=cut3,
    )
    ready = _ready_programme_account(
        account, ordered_contribution_keys=cut2.account.ordered_contribution_keys, expected_profile_id=expected
    )
    return _seal_cut4_from_account(request, genesis, cut2, cut3, ready_account=ready)


def _seal_cut4_from_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    cut3: ContributionConstructionComputation,
    *,
    ready_account: "FragmentProgrammeClaimAccount | None",
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> ProgrammeClosureComputation:
    profile = FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1 if original_inputs is None else FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    outcome, commitment = _build_cut4_from_account(
        request, genesis, cut2, cut3, ready_account=ready_account, original_inputs=original_inputs,
    )
    subject = cut_checker_subject_root_for(
        cut="cut4",
        profile_id=profile,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        claimed_legal_value_root=(
            None if commitment is None else commitment.genesis_contribution_legal_value_root
        ),
        claimed_binding_root=(
            None if commitment is None else commitment.genesis_contribution_binding_root
        ),
        claimed_elaboration_account_root=cut2.account.account_root,
    )
    provisional = ProgrammeClosureComputation(
        profile_id=profile,
        outcome=outcome,
        commitment=commitment,
        checker_subject_root=subject,
        check_result_root="",
        check_violations=(),
        closure_root=None,
    )
    violations = _check_programme_closure_from_account(
        request,
        genesis,
        cut2,
        cut3,
        provisional,
        ready_account=ready_account, original_inputs=original_inputs,
    )
    if violations and outcome is ProgrammeClosureOutcome.PRODUCED:
        outcome = ProgrammeClosureOutcome.CONTRADICTED
        commitment = None
    elif violations and outcome is ProgrammeClosureOutcome.WITHHELD:
        # Keep residual commitment for accounting; mark contradicted only when
        # the carried withhold account itself fails independent validation.
        outcome = ProgrammeClosureOutcome.CONTRADICTED
    result_root = cut_check_result_root_for(
        subject_root=subject,
        verdict="pass" if not violations else "fail",
        violations=violations,
    )
    closure_root = None
    if outcome is ProgrammeClosureOutcome.PRODUCED and commitment is not None:
        closure_root = programme_closure_root_for(
            request_root=request.request_root,
            exact_root=commitment.enactment_genesis_programme_exact_root,
            check_result_root=result_root,
            outcome=outcome,
        )
    return ProgrammeClosureComputation(
        profile_id=profile,
        outcome=outcome,
        commitment=commitment,
        checker_subject_root=subject,
        check_result_root=result_root,
        check_violations=violations,
        closure_root=closure_root,
    )


def compute_finland_body_fragment_composition(
    request: FinlandEnactmentGenesisRequest,
    *,
    observation_genesis: FinlandEnactmentGenesisComputation | None = None,
    checked_account_profile_id: str | None = None,
) -> FinlandBaseBodyFragmentComputation:
    """Compute the connected fragment composition candidate for ``request``.

    A completeness re-entry keeps the withheld source-owned closure and does
    not cite a programme. The readiness opt-in does not project that closure
    either: doing so would re-enter this composition from the owner it cites.
    The default composition carries the projection.
    """
    return _enter_body_fragment_composition(
        request,
        observation_genesis=observation_genesis,
        checked_account_profile_id=checked_account_profile_id,
        genesis_check=None,
    )


def _compute_body_fragment_composition_given_genesis_check(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    genesis_check: "EnactmentGenesisCheckResult",
) -> FinlandBaseBodyFragmentComputation:
    """Default composition of ``genesis`` consuming its genesis check.

    ``genesis_check`` must have checked exactly ``request`` and ``genesis``;
    any other value raises here, before composition starts.
    """
    _require_bound_genesis_check(genesis_check, request, genesis)
    return _enter_body_fragment_composition(
        request,
        observation_genesis=genesis,
        checked_account_profile_id=None,
        genesis_check=genesis_check,
    )


def _enter_body_fragment_composition(
    request: FinlandEnactmentGenesisRequest,
    *,
    observation_genesis: FinlandEnactmentGenesisComputation | None,
    checked_account_profile_id: str | None,
    genesis_check: "EnactmentGenesisCheckResult | None",
) -> FinlandBaseBodyFragmentComputation:
    nested = _composition_depth.get() > 0 or _source_owned_close_depth.get() > 0
    token = _composition_depth.set(_composition_depth.get() + 1)
    try:
        return _compute_finland_body_fragment_composition(
            request,
            observation_genesis=observation_genesis,
            checked_account_profile_id=checked_account_profile_id,
            nested=nested,
            genesis_check=genesis_check,
        )
    finally:
        _composition_depth.reset(token)


def _require_bound_genesis_check(
    genesis_check: "EnactmentGenesisCheckResult",
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> None:
    from lawvm.finland.enactment_genesis.check import (
        enactment_genesis_check_violations_for,
    )

    enactment_genesis_check_violations_for(genesis_check, request, genesis)


def _genesis_check_violations(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    genesis_check: "EnactmentGenesisCheckResult | None",
) -> "tuple[EnactmentGenesisCheckFinding, ...]":
    """Recompute the genesis check, or consume the one bound to this subject."""
    from lawvm.finland.enactment_genesis.check import (
        check_finland_enactment_genesis,
        enactment_genesis_check_violations_for,
    )

    if genesis_check is None:
        return check_finland_enactment_genesis(request, genesis)
    return enactment_genesis_check_violations_for(genesis_check, request, genesis)


def _consume_original(
    genesis: FinlandEnactmentGenesisComputation,
    genesis_check: "EnactmentGenesisCheckResult | None",
    *,
    content_profile_id: str | None = None,
) -> "WholeWorkOriginalConsumption":
    """Receive the original, consuming the genesis check bound to ``genesis``."""
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        _consume_whole_work_original_given_genesis_check,
        consume_whole_work_original,
    )

    if genesis_check is None:
        return consume_whole_work_original(genesis, content_profile_id=content_profile_id)
    return _consume_whole_work_original_given_genesis_check(
        genesis, genesis_check, content_profile_id=content_profile_id
    )


def _compute_finland_body_fragment_composition(
    request: FinlandEnactmentGenesisRequest,
    *,
    observation_genesis: FinlandEnactmentGenesisComputation | None = None,
    checked_account_profile_id: str | None = None,
    nested: bool = False,
    genesis_check: "EnactmentGenesisCheckResult | None" = None,
) -> FinlandBaseBodyFragmentComputation:
    """Construct cuts and citation from one received source claim account.

    The qualified default uses Source5 over all original BODY requirements.
    Explicit Source4/J3 retain their historical construction and verification;
    other sources stay unqualified unless that requested profile qualifies.
    Re-entry remains withheld. No route mints full-work origin or legal state.
    """
    if observation_genesis is None:
        # Lazy import: compute.py re-exports this entry and would cycle at
        # module import time if genesis compute were a top-level dependency.
        from lawvm.finland.enactment_genesis.compute import (
            compute_finland_enactment_genesis,
        )

        genesis = compute_finland_enactment_genesis(request)
    else:
        genesis = observation_genesis
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
        _compute_original_body_claims,
        GridSourceUnavailableError,
        _source_bytes_from_request,
        compute_fragment_programme_claims,
    )

    expected_profile = _expected_programme_profile(request, checked_account_profile_id, nested=nested)
    body9 = expected_profile == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5
    modern = expected_profile in (FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4, FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5)
    composition_profile = FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1 if body9 else FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1
    pairing = (
        _original_body_profile_pairing()
        if body9
        else _plain_section_profile_pairing(request)
    )
    original_inputs = None
    if body9:
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
            _OriginalBodyInputs, _construct_modern_original_inputs,
        )
        genesis_violations = _genesis_check_violations(request, genesis, genesis_check)
        if genesis.outcome is EnactmentGenesisOutcome.PRODUCED and not genesis_violations:
            original_inputs = _construct_modern_original_inputs(genesis)
        else:
            original_inputs = _OriginalBodyInputs(_consume_original(genesis, genesis_check), (), ())
    cut2 = _seal_cut2(request, genesis, original_inputs=original_inputs)
    cut3 = _seal_cut3(request, genesis, cut2, original_inputs=original_inputs)
    expected_profile = _plain_section_claim_profile(
        expected_profile,
        cut2,
        cut3,
        nested=nested,
        genesis=genesis,
        allow_rich_successor=checked_account_profile_id is None,
    )
    unavailable = None
    plain_source_scope = None
    if expected_profile in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    ):
        plain_source_scope = _plain_section_source_scope(request, genesis, cut2, cut3)
    if expected_profile == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST:
        cut4 = _seal_cut4_from_account(request, genesis, cut2, cut3, ready_account=None)
        fpcp = compute_fragment_programme_claims(
            request, genesis, cut2_account_root=cut2.account.account_root,
            ordered_contribution_keys=cut2.account.ordered_contribution_keys,
        )
    else:
        # The wrapper produces and freshly checks this account once. The
        # producer's later join check independently receives it again.
        try:
            if body9:
                if original_inputs is None or cut2.outcome is not FragmentElaborationOutcome.PRODUCED or cut2.check_violations:
                    raise GridSourceUnavailableError("original_body_member_context_unavailable")
                fpcp = _compute_original_body_claims(
                    request, genesis, cut2, original_inputs.original,
                    source_bytes=_source_bytes_from_request(request), original_inputs=original_inputs,
                )
            else:
                fpcp = compute_fragment_programme_claims(
                    request, genesis, cut2_account_root=cut2.account.account_root,
                    ordered_contribution_keys=cut2.account.ordered_contribution_keys,
                    profile_id=expected_profile, source_bytes=_source_bytes_from_request(request),
                    source_scope=plain_source_scope,
                )
        except GridSourceUnavailableError as error:
            if not modern:
                raise
            # Intended pinned source with unavailable custody is rejected on
            # the modern path, never rebuilt as FIRST or another profile.
            fpcp = None
            unavailable = f"source_construction_unavailable:{error}"
        account = None if fpcp is None or fpcp.check_violations else fpcp.account
        ready_account = _ready_programme_account(account, ordered_contribution_keys=cut2.account.ordered_contribution_keys, expected_profile_id=expected_profile)
        cut4 = _seal_cut4_from_account(request, genesis, cut2, cut3, ready_account=ready_account, original_inputs=original_inputs)

    frontier: list[str] = list(cut2.account.frontier_notes)
    if cut2.outcome is not FragmentElaborationOutcome.PRODUCED:
        frontier.append(f"cut2:{cut2.outcome}")
    if cut3.outcome is not ContributionConstructionOutcome.PRODUCED:
        frontier.append(f"cut3:{cut3.outcome}")
    if cut4.outcome is not ProgrammeClosureOutcome.PRODUCED:
        frontier.append(f"cut4:{cut4.outcome}")
        # Prefer typed FPCP residual ids when the account WITHHOLDS with named
        # blockers; banked missing-relation frontier ids remain while helpers
        # are literal False.
        if fpcp is not None:
            for residual in fpcp.account.named_residuals:
                frontier.append(f"fpcp_residual:{residual.residual_id}")
            frontier.append(f"fpcp_outcome:{fpcp.account.outcome}")
            for violation in fpcp.check_violations:
                frontier.append(f"fpcp_violation:{violation}")
        if unavailable is not None:
            frontier.append(unavailable)
        frontier.extend((MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION, MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION, MISSING_EMPTY_CLAIM_EVIDENCE))

    bss_outcome = str(request.base_source_set.outcome)
    outcome = _fragment_composition_outcome(request, genesis, cut2, cut3, cut4)
    if outcome is FragmentCompositionOutcome.OBSERVATION_ONLY_CONTINUATION:
        # Observation continues; composition withholds — explicit tag.
        frontier.append("observation_produced_not_composition_clear")

    account = BodyFragmentCompositionAccount(
        composition_profile_id=composition_profile,
        profile_pairing_id=pairing,
        work_id=request.work_id,
        cut1_bss_outcome=bss_outcome,
        cut2_outcome=cut2.outcome,
        cut3_outcome=cut3.outcome,
        cut4_outcome=cut4.outcome,
        frontier_notes=tuple(frontier),
        observation_genesis_outcome=str(genesis.outcome),
        observation_programme_root=genesis.programme_root,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        checked_finland_base_origin=None,
        checked_fragment_reference=None,
        legal_state_value=None,
        base_history_origin=None,
        account_root="",
    )
    account_root = body_fragment_composition_account_root_for(
        composition_profile_id=account.composition_profile_id,
        profile_pairing_id=account.profile_pairing_id,
        work_id=account.work_id,
        cut1_bss_outcome=account.cut1_bss_outcome,
        cut2_outcome=account.cut2_outcome,
        cut3_outcome=account.cut3_outcome,
        cut4_outcome=account.cut4_outcome,
        frontier_notes=account.frontier_notes,
        observation_genesis_outcome=account.observation_genesis_outcome,
        observation_programme_root=account.observation_programme_root,
        int_p_bank_root=account.int_p_bank_root,
    )
    account = BodyFragmentCompositionAccount(
        composition_profile_id=account.composition_profile_id,
        profile_pairing_id=account.profile_pairing_id,
        work_id=account.work_id,
        cut1_bss_outcome=account.cut1_bss_outcome,
        cut2_outcome=account.cut2_outcome,
        cut3_outcome=account.cut3_outcome,
        cut4_outcome=account.cut4_outcome,
        frontier_notes=account.frontier_notes,
        observation_genesis_outcome=account.observation_genesis_outcome,
        observation_programme_root=account.observation_programme_root,
        int_p_bank_root=account.int_p_bank_root,
        checked_finland_base_origin=None,
        checked_fragment_reference=None,
        legal_state_value=None,
        base_history_origin=None,
        account_root=account_root,
    )

    subject = cut_checker_subject_root_for(
        cut="composition",
        profile_id=composition_profile,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=account.int_p_bank_root,
        claimed_legal_value_root=(
            None if cut3.product is None else cut3.product.legal_value_root
        ),
        claimed_binding_root=(
            None if cut3.product is None else cut3.product.binding_root
        ),
        claimed_elaboration_account_root=cut2.account.account_root,
    )
    composition_root = None
    if outcome is FragmentCompositionOutcome.PRODUCED:
        composition_root = body_fragment_composition_root_for(
            request_root=request.request_root,
            account_root=account.account_root,
            outcome=outcome,
            cut2_elaboration_root=cut2.elaboration_root,
            cut3_construction_root=cut3.construction_root,
            cut4_closure_root=cut4.closure_root,
            cut2_check_result_root=cut2.check_result_root,
            cut3_check_result_root=cut3.check_result_root,
            cut4_check_result_root=cut4.check_result_root,
            profile_id=composition_profile,
        )
    from lawvm.finland.enactment_genesis.original_section_construction import (
        FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1,
        FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3,
    )

    whole_work_original = original_inputs.original if original_inputs is not None else _consume_original(
        genesis,
        genesis_check,
        content_profile_id=FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1 if modern else FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3,
    )
    # Provisional result root (empty violations) so claim binding can be checked
    # after the independent join checker returns.
    provisional_result = cut_check_result_root_for(
        subject_root=subject,
        verdict="pass",
        violations=(),
    )
    provisional_claim = body_fragment_composition_claim_root_for(
        request_root=request.request_root,
        outcome=outcome,
        account_root=account.account_root,
        composition_root=composition_root,
        check_result_root=provisional_result,
        profile_id=composition_profile,
    )
    provisional = FinlandBaseBodyFragmentComputation(
        composition_profile_id=composition_profile,
        request=request,
        observation_genesis=genesis,
        cut2=cut2,
        cut3=cut3,
        cut4=cut4,
        outcome=outcome,
        account=account,
        composition_root=composition_root,
        claim_root=provisional_claim,
        checker_subject_root=subject,
        check_result_root=provisional_result,
        check_violations=(),
        fpcp=fpcp,
        whole_work_original=whole_work_original,
    )
    checked_programme_profile = modern or expected_profile in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    )
    if (
        checked_programme_profile
        and not nested
        and fpcp is not None
        and not fpcp.check_violations
    ):
        from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import _citation_subject_from_received_composition, _reference_from_subject
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import WholeWorkOriginalConsumptionStatus

        if cut4.outcome is ProgrammeClosureOutcome.PRODUCED and whole_work_original.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED:
            reference = _reference_from_subject(_citation_subject_from_received_composition(request, genesis, provisional, blockers=()))
            whole_work_original = replace(whole_work_original, checked_programme=reference)
            provisional = replace(provisional, whole_work_original=whole_work_original)
    owner_check = not nested
    owner_token = _owner_check.set(True) if owner_check else None
    try:
        violations = _composition_shape_violations(provisional) or _enter_body_fragment_composition_check(
            request,
            provisional,
            checked_account_profile_id=checked_account_profile_id,
            genesis_check=genesis_check,
        )
    finally:
        if owner_token is not None:
            _owner_check.reset(owner_token)
    if violations and whole_work_original.checked_programme is not None:
        whole_work_original = replace(whole_work_original, checked_programme=None)
    if violations and outcome is FragmentCompositionOutcome.PRODUCED:
        outcome = FragmentCompositionOutcome.CONTRADICTED
        composition_root = None
    result_root = cut_check_result_root_for(
        subject_root=subject,
        verdict="pass" if not violations else "fail",
        violations=violations,
    )
    claim_root = body_fragment_composition_claim_root_for(
        request_root=request.request_root,
        outcome=outcome,
        account_root=account.account_root,
        composition_root=composition_root,
        check_result_root=result_root,
        profile_id=composition_profile,
    )
    return FinlandBaseBodyFragmentComputation(
        composition_profile_id=composition_profile,
        request=request,
        observation_genesis=genesis,
        cut2=cut2,
        cut3=cut3,
        cut4=cut4,
        outcome=outcome,
        account=account,
        composition_root=composition_root,
        claim_root=claim_root,
        checker_subject_root=subject,
        check_result_root=result_root,
        check_violations=violations,
        fpcp=fpcp,
        whole_work_original=whole_work_original,
    )


def _cut_check_binding_matches(
    *,
    cut: str,
    profile_id: str,
    request: FinlandEnactmentGenesisRequest,
    int_p_bank_root: str,
    claimed_legal_value_root: str | None,
    claimed_binding_root: str | None,
    claimed_elaboration_account_root: str | None,
    checker_subject_root: str,
    check_result_root: str,
    independent_violations: tuple[FragmentCompositionCheckViolation, ...],
    carried_violations: tuple[FragmentCompositionCheckViolation, ...],
) -> bool:
    """True when carried cut subject/result bind this exact request subject."""
    expected_subject = cut_checker_subject_root_for(
        cut=cut,
        profile_id=profile_id,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=int_p_bank_root,
        claimed_legal_value_root=claimed_legal_value_root,
        claimed_binding_root=claimed_binding_root,
        claimed_elaboration_account_root=claimed_elaboration_account_root,
    )
    if checker_subject_root != expected_subject:
        return False
    if carried_violations != independent_violations:
        return False
    expected_result = cut_check_result_root_for(
        subject_root=expected_subject,
        verdict="pass" if not independent_violations else "fail",
        violations=independent_violations,
    )
    return check_result_root == expected_result


def _successor_profile_account(
    fpcp: "FragmentProgrammeClaimComputation | None",
) -> "FragmentProgrammeClaimComputation | None":
    """Pass the account through only when its profile id is the successor id."""
    if fpcp is None:
        return None
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    )

    if (
        fpcp.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    ):
        return fpcp
    return None


def _checked_programme_reference_payload(programme):
    """Citation payload whose hash is ``reference_root``. Not a cut rebuild."""
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        _stored_reference_payload,
    )

    return _stored_reference_payload(programme)


def check_finland_body_fragment_composition(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseBodyFragmentComputation,
    *,
    checked_account_profile_id: str | None = None,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent composition join checker.

    A re-entered call, or the readiness opt-in, keeps the withheld
    source-owned closure. The default composition's own check projects it.
    """
    if shape_violations := _composition_shape_violations(computation):
        return shape_violations
    return _enter_body_fragment_composition_check(
        request,
        computation,
        checked_account_profile_id=checked_account_profile_id,
        genesis_check=None,
    )


def _check_body_fragment_composition_given_genesis_check(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseBodyFragmentComputation,
    genesis_check: "EnactmentGenesisCheckResult",
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Composition join check consuming the genesis check of its observation.

    Malformed composition headers are refused before binding. For an admitted
    header, ``genesis_check`` must have checked exactly ``request`` and
    ``computation.observation_genesis``; any other check raises here.
    """
    if not _original_body_header_species_holds(computation):
        return (FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH,)
    _require_bound_genesis_check(genesis_check, request, computation.observation_genesis)
    if shape_violations := _composition_cut_shape_violations(computation):
        return shape_violations
    return _enter_body_fragment_composition_check(
        request,
        computation,
        checked_account_profile_id=None,
        genesis_check=genesis_check,
    )


def _enter_body_fragment_composition_check(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseBodyFragmentComputation,
    *,
    checked_account_profile_id: str | None,
    genesis_check: "EnactmentGenesisCheckResult | None",
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Check a locally constructed or shape-admitted composition."""
    reentered = _check_depth.get() > 0 or (
        not _owner_check.get()
        and (_composition_depth.get() > 0 or _source_owned_close_depth.get() > 0)
    )
    token = _check_depth.set(_check_depth.get() + 1)
    try:
        return _check_finland_body_fragment_composition(
            request,
            computation,
            reentered=reentered,
            checked_account_profile_id=checked_account_profile_id,
            genesis_check=genesis_check,
        )
    finally:
        _check_depth.reset(token)


def _original_body_header_species_holds(computation: FinlandBaseBodyFragmentComputation) -> bool:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        FragmentProgrammeClaimComputation,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import WholeWorkOriginalConsumption

    try:
        if type(computation) is not FinlandBaseBodyFragmentComputation or type(computation.account) is not BodyFragmentCompositionAccount:
            return False
        if type(computation.request) is not FinlandEnactmentGenesisRequest or type(computation.observation_genesis) is not FinlandEnactmentGenesisComputation:
            return False
        if type(computation.whole_work_original) is not WholeWorkOriginalConsumption:
            return False
        fpcp = computation.fpcp
        if fpcp is not None and (
            type(fpcp) is not FragmentProgrammeClaimComputation
            or type(fpcp.profile_id) is not str
            or type(fpcp.check_violations) is not tuple
            or type(fpcp.account) is not FragmentProgrammeClaimAccount
            or type(fpcp.account.profile_id) is not str
            or type(fpcp.account.account_root) is not str
        ):
            return False
        if not any(computation.outcome is member for member in FragmentCompositionOutcome):
            return False
        if not all(type(value) is str for value in (computation.composition_profile_id, computation.claim_root, computation.checker_subject_root, computation.check_result_root)):
            return False
        if computation.composition_root is not None and type(computation.composition_root) is not str:
            return False
        if type(computation.check_violations) is not tuple or not all(any(value is member for member in FragmentCompositionCheckViolation) for value in computation.check_violations):
            return False
        account = computation.account
        if not all(type(value) is str for value in (account.composition_profile_id, account.profile_pairing_id, account.work_id, account.cut1_bss_outcome, account.observation_genesis_outcome, account.int_p_bank_root, account.account_root)):
            return False
        if account.observation_programme_root is not None and type(account.observation_programme_root) is not str:
            return False
        if type(account.frontier_notes) is not tuple or not all(type(value) is str for value in account.frontier_notes):
            return False
        if not any(account.cut2_outcome is member for member in FragmentElaborationOutcome) or not any(account.cut3_outcome is member for member in ContributionConstructionOutcome) or not any(account.cut4_outcome is member for member in ProgrammeClosureOutcome):
            return False
        # Read every declared non-mint slot without invoking its value.
        _nonmint_composition_violations(account)
        return (
            type(computation.cut2) is FragmentElaborationComputation
            and type(computation.cut3) is ContributionConstructionComputation
            and type(computation.cut4) is ProgrammeClosureComputation
        )
    except AttributeError:
        return False


def _composition_cut_shape_violations(
    computation: FinlandBaseBodyFragmentComputation,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    if not _original_body_cut2_species_holds(computation.cut2):
        return (
            FragmentCompositionCheckViolation.CUT2_CHECK_FAILED,
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH,
            *_nonmint_composition_violations(computation.account),
        )
    if not _original_body_cut3_species_holds(computation.cut3) or not _original_body_cut4_species_holds(computation.cut4):
        return (
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH,
            *_nonmint_composition_violations(computation.account),
        )
    return ()


def _composition_shape_violations(
    computation: FinlandBaseBodyFragmentComputation,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    if not _original_body_header_species_holds(computation):
        return (FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH,)
    return _composition_cut_shape_violations(computation)


def _nonmint_composition_violations(account: BodyFragmentCompositionAccount) -> tuple[FragmentCompositionCheckViolation, ...]:
    violations: list[FragmentCompositionCheckViolation] = []
    if account.checked_finland_base_origin is not None:
        violations.append(FragmentCompositionCheckViolation.CHECKED_ORIGIN_MINTED)
    if account.checked_fragment_reference is not None:
        violations.append(FragmentCompositionCheckViolation.CHECKED_FRAGMENT_REFERENCE_MINTED)
    if account.legal_state_value is not None:
        violations.append(FragmentCompositionCheckViolation.LEGAL_STATE_VALUE_EMITTED)
    if account.base_history_origin is not None:
        violations.append(FragmentCompositionCheckViolation.BASE_HISTORY_ORIGIN_EMITTED)
    return tuple(violations)


def _check_finland_body_fragment_composition(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseBodyFragmentComputation,
    *,
    reentered: bool,
    checked_account_profile_id: str | None = None,
    genesis_check: "EnactmentGenesisCheckResult | None" = None,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent composition join checker.

    Requires cut-1..4 evidence on the same subject. Refuses the rejected
    observation-wrapper path (``Produced`` + empty local violations alone).
    Never accepts a minted checked fragment reference or full-work origin.
    """
    violations: list[FragmentCompositionCheckViolation] = []
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    )
    expected_profile = _expected_programme_profile(request, checked_account_profile_id, nested=reentered)
    body9 = expected_profile == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5
    if not body9:
        expected_profile = _plain_section_claim_profile(
            expected_profile,
            computation.cut2,
            computation.cut3,
            nested=reentered,
            genesis=computation.observation_genesis,
            allow_rich_successor=checked_account_profile_id is None,
        )
    modern = expected_profile in (FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4, FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5)
    plain_scope_profile = expected_profile in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    )
    composition_profile = FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1 if body9 else FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1
    pairing = (
        _original_body_profile_pairing()
        if body9
        else _plain_section_profile_pairing(request)
    )
    genesis = computation.observation_genesis

    if computation.request != request:
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    if (
        computation.composition_profile_id
        != composition_profile
    ):
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if computation.account.composition_profile_id != composition_profile:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if (
        computation.account.profile_pairing_id
        != pairing
    ):
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if computation.account.work_id != request.work_id:
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )

    # Cut 1: independent BSS check on the bound computation.
    bss_violations = check_finland_base_source_set(
        request.base_source_set.request,
        request.base_source_set,
    )
    if bss_violations:
        violations.append(FragmentCompositionCheckViolation.CUT1_BSS_CHECK_FAILED)

    # Hard rule: observation Produced + empty genesis violations is NOT join CLEAR.
    genesis_violations = _genesis_check_violations(request, genesis, genesis_check)
    # Upstream conservation / observation refusals must not launder to
    # composition Produced with an empty join violation tuple.
    if genesis_violations:
        violations.append(FragmentCompositionCheckViolation.UPSTREAM_CHECK_FAILED)
        if computation.outcome is FragmentCompositionOutcome.PRODUCED:
            violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
    if (
        genesis.outcome is EnactmentGenesisOutcome.PRODUCED
        and not genesis_violations
        and computation.outcome is FragmentCompositionOutcome.PRODUCED
        and (
            computation.cut2.outcome is not FragmentElaborationOutcome.PRODUCED
            or computation.cut3.outcome
            is not ContributionConstructionOutcome.PRODUCED
            or computation.cut4.outcome is not ProgrammeClosureOutcome.PRODUCED
        )
    ):
        violations.append(FragmentCompositionCheckViolation.WRAPPER_SUBSTITUTE_PATH)
        violations.append(
            FragmentCompositionCheckViolation.OBSERVATION_PRODUCED_AS_JOIN
        )

    original_inputs = None
    if body9:
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
            WholeWorkOriginalWithholdReason, _receive_original_body_inputs,
            _withheld_original_receipt_holds,
        )
        if genesis_violations or genesis.outcome is not EnactmentGenesisOutcome.PRODUCED:
            if (
                computation.outcome is FragmentCompositionOutcome.PRODUCED
                or computation.composition_root is not None
                or computation.cut2.outcome is FragmentElaborationOutcome.PRODUCED
                or computation.cut3.outcome is ContributionConstructionOutcome.PRODUCED
                or computation.cut4.outcome is ProgrammeClosureOutcome.PRODUCED
            ):
                violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
            if computation.fpcp is not None:
                violations.append(FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH)
            reason = WholeWorkOriginalWithholdReason.CHECK_REFUSED if genesis_violations else WholeWorkOriginalWithholdReason.OUTCOME_NOT_PRODUCED
            if not _withheld_original_receipt_holds(genesis, computation.whole_work_original, reason=reason):
                violations.append(FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH)
            violations.extend(_nonmint_composition_violations(computation.account))
            return tuple(dict.fromkeys(violations))
        original_inputs = _receive_original_body_inputs(genesis, computation.whole_work_original)
        if original_inputs is None:
            violations.append(FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH)
            violations.extend(_nonmint_composition_violations(computation.account))
            return tuple(dict.fromkeys(violations))

    cut2_violations = _check_fragment_elaboration_from_inputs(
        request, genesis, computation.cut2, _original_inputs=original_inputs
    )
    if cut2_violations or computation.cut2.check_violations:
        violations.append(FragmentCompositionCheckViolation.CUT2_CHECK_FAILED)
        violations.extend(cut2_violations)

    cut3_violations = _check_contribution_construction_from_inputs(
        request, genesis, computation.cut2, computation.cut3, _original_inputs=original_inputs
    )
    if cut3_violations or computation.cut3.check_violations:
        violations.append(FragmentCompositionCheckViolation.CUT3_CHECK_FAILED)
        violations.extend(cut3_violations)

    received_account = None
    if expected_profile != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST and (not body9 or not cut2_violations):
        received_account = _receive_programme_claim_account(
            request,
            genesis,
            computation.cut2,
            computation.fpcp,
            expected_profile_id=expected_profile,
            original_inputs=original_inputs,
            cut3=computation.cut3,
        )
    ready_account = _ready_programme_account(received_account, ordered_contribution_keys=computation.cut2.account.ordered_contribution_keys, expected_profile_id=expected_profile)
    if modern and received_account is None and (not body9 or computation.cut2.outcome is FragmentElaborationOutcome.PRODUCED):
        violations.append(FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH)
    if computation.fpcp is None or computation.fpcp.profile_id != expected_profile:
        if not (modern and computation.fpcp is None):
            violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    cut4_violations = _check_programme_closure_from_account(
        request, genesis, computation.cut2, computation.cut3, computation.cut4,
        ready_account=ready_account, original_inputs=original_inputs,
    )
    if cut4_violations or computation.cut4.check_violations:
        violations.append(FragmentCompositionCheckViolation.CUT4_CHECK_FAILED)
        violations.extend(cut4_violations)

    # Independently rebind cut subjects/results — hash-envelope agreement
    # with a foreign resealed cut is not sufficient.
    cut2_product_ok = _cut_check_binding_matches(
        cut="cut2",
        profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1 if body9 else FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
        request=request,
        int_p_bank_root=computation.cut2.account.int_p_bank_root,
        claimed_legal_value_root=None,
        claimed_binding_root=None,
        claimed_elaboration_account_root=computation.cut2.account.account_root,
        checker_subject_root=computation.cut2.checker_subject_root,
        check_result_root=computation.cut2.check_result_root,
        independent_violations=cut2_violations,
        carried_violations=computation.cut2.check_violations,
    )
    if not cut2_product_ok:
        violations.append(FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE)

    cut3_legal = (
        None
        if computation.cut3.product is None
        else computation.cut3.product.legal_value_root
    )
    cut3_binding = (
        None
        if computation.cut3.product is None
        else computation.cut3.product.binding_root
    )
    cut3_product_ok = _cut_check_binding_matches(
        cut="cut3",
        profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1 if body9 else FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
        request=request,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        claimed_legal_value_root=cut3_legal,
        claimed_binding_root=cut3_binding,
        claimed_elaboration_account_root=computation.cut2.account.account_root,
        checker_subject_root=computation.cut3.checker_subject_root,
        check_result_root=computation.cut3.check_result_root,
        independent_violations=cut3_violations,
        carried_violations=computation.cut3.check_violations,
    )
    if not cut3_product_ok:
        violations.append(FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE)

    cut4_legal = (
        None
        if computation.cut4.commitment is None
        else computation.cut4.commitment.genesis_contribution_legal_value_root
    )
    cut4_binding = (
        None
        if computation.cut4.commitment is None
        else computation.cut4.commitment.genesis_contribution_binding_root
    )
    cut4_product_ok = _cut_check_binding_matches(
        cut="cut4",
        profile_id=FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1 if body9 else FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1,
        request=request,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        claimed_legal_value_root=cut4_legal,
        claimed_binding_root=cut4_binding,
        claimed_elaboration_account_root=computation.cut2.account.account_root,
        checker_subject_root=computation.cut4.checker_subject_root,
        check_result_root=computation.cut4.check_result_root,
        independent_violations=cut4_violations,
        carried_violations=computation.cut4.check_violations,
    )
    if not cut4_product_ok:
        violations.append(FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE)

    expected_composition_subject = cut_checker_subject_root_for(
        cut="composition",
        profile_id=composition_profile,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=computation.account.int_p_bank_root,
        claimed_legal_value_root=cut3_legal,
        claimed_binding_root=cut3_binding,
        claimed_elaboration_account_root=computation.cut2.account.account_root,
    )
    # Outer subject/result binding against the independent join assessment.
    # Producer provisional sealing uses pass+() with empty carried violations
    # then reseals; do not require the provisional pass digest to match a
    # non-empty independent set (cut failures already refuse CLEAR). Sealed
    # accounts must carry exactly the independent violation tuple and the
    # matching pass/fail digest — hashing a caller-invented tuple is not
    # assessment correctness.
    independent_before_outer = tuple(dict.fromkeys(violations))
    expected_pass = cut_check_result_root_for(
        subject_root=expected_composition_subject,
        verdict="pass",
        violations=(),
    )
    if computation.checker_subject_root != expected_composition_subject:
        violations.append(FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE)
    elif not computation.check_result_root:
        violations.append(FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE)
    elif computation.check_violations == ():
        if independent_before_outer:
            # Provisional producer first pass may carry pass+() while join
            # already failed (cut failures refuse CLEAR). Any other digest
            # with empty carried — including a fail digest — is incomplete.
            if computation.check_result_root != expected_pass:
                violations.append(
                    FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE
                )
        elif computation.check_result_root != expected_pass:
            violations.append(
                FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE
            )
    else:
        if tuple(computation.check_violations) != independent_before_outer:
            violations.append(
                FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE
            )
        expected_from_independent = cut_check_result_root_for(
            subject_root=expected_composition_subject,
            verdict="pass" if not independent_before_outer else "fail",
            violations=independent_before_outer,
        )
        if computation.check_result_root != expected_from_independent:
            violations.append(
                FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE
            )

    # Subject identity across cuts.
    if computation.cut2.account.int_p_bank_root != (
        genesis.bounded_plain_section_content_bank.bank_root
    ):
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    if (
        computation.cut3.product is not None
        and computation.cut3.product.work_id != request.work_id
    ):
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    if (
        computation.cut4.commitment is not None
        and computation.cut4.commitment.cut3_check_result_root
        != computation.cut3.check_result_root
    ):
        violations.append(
            FragmentCompositionCheckViolation.FOREIGN_CUT_RESULT_SPLICE
        )

    # Non-mint / non-state / non-history invariants on the account.
    violations.extend(_nonmint_composition_violations(computation.account))

    # Positive arm requires all cuts Produced with empty cut violations.
    if computation.outcome is FragmentCompositionOutcome.PRODUCED:
        if (
            computation.cut2.outcome is not FragmentElaborationOutcome.PRODUCED
            or computation.cut3.outcome
            is not ContributionConstructionOutcome.PRODUCED
            or computation.cut4.outcome is not ProgrammeClosureOutcome.PRODUCED
            or computation.cut2.check_violations
            or computation.cut3.check_violations
            or computation.cut4.check_violations
            or computation.composition_root is None
            or computation.cut3.product is None
            or computation.cut4.commitment is None
        ):
            violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
        else:
            expected_composition_root = body_fragment_composition_root_for(
                request_root=request.request_root,
                account_root=computation.account.account_root,
                outcome=computation.outcome,
                cut2_elaboration_root=computation.cut2.elaboration_root,
                cut3_construction_root=computation.cut3.construction_root,
                cut4_closure_root=computation.cut4.closure_root,
                cut2_check_result_root=computation.cut2.check_result_root,
                cut3_check_result_root=computation.cut3.check_result_root,
                cut4_check_result_root=computation.cut4.check_result_root,
                profile_id=composition_profile,
            )
            if computation.composition_root != expected_composition_root:
                violations.append(
                    FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH
                )
    elif computation.composition_root is not None:
        violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)

    expected_account_root = body_fragment_composition_account_root_for(
        composition_profile_id=computation.account.composition_profile_id,
        profile_pairing_id=computation.account.profile_pairing_id,
        work_id=computation.account.work_id,
        cut1_bss_outcome=computation.account.cut1_bss_outcome,
        cut2_outcome=computation.account.cut2_outcome,
        cut3_outcome=computation.account.cut3_outcome,
        cut4_outcome=computation.account.cut4_outcome,
        frontier_notes=computation.account.frontier_notes,
        observation_genesis_outcome=computation.account.observation_genesis_outcome,
        observation_programme_root=computation.account.observation_programme_root,
        int_p_bank_root=computation.account.int_p_bank_root,
    )
    if computation.account.account_root != expected_account_root:
        violations.append(FragmentCompositionCheckViolation.ACCOUNT_ROOT_MISMATCH)

    # Producer provisional sealing already carries a claim rooted on the
    # provisional pass result — empty or mismatched claim_root must refuse.
    if computation.check_result_root:
        expected_claim = body_fragment_composition_claim_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=computation.account.account_root,
            composition_root=computation.composition_root,
            check_result_root=computation.check_result_root,
            profile_id=composition_profile,
        )
        if computation.claim_root != expected_claim:
            violations.append(
                FragmentCompositionCheckViolation.CLAIM_ROOT_MISMATCH
            )

    # Forbid promoting observation role members as fragment legal members.
    if any(
        member.member_id.startswith("member:")
        and member.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
        for member in genesis.account.members
    ):
        # Presence on observation plane is fine; crossing into cut-4 members
        # under role ids would be plane crossing — check cut-4 member ids.
        if computation.cut4.commitment is not None and any(
            not row.member_id.startswith("fragment_member:")
            for row in computation.cut4.commitment.members
        ):
            violations.append(FragmentCompositionCheckViolation.PLANE_CROSSING)

    # Acyclic commitment: cut3 result must not equal legal value.
    if (
        computation.cut3.product is not None
        and computation.cut3.check_result_root
        == computation.cut3.product.legal_value_root
    ):
        violations.append(FragmentCompositionCheckViolation.COMMITMENT_CYCLE)

    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumption,
        WholeWorkOriginalConsumptionStatus,
        _modern_original_receipt_holds,
        _original_receipt_header_species_holds,
        _withheld_original_receipt_holds,
    )

    received = computation.whole_work_original
    from lawvm.finland.enactment_genesis.original_section_construction import (
        FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3,
    )
    expected_reference = None
    if (
        (modern or plain_scope_profile)
        and ready_account is not None
        and not violations
        and _original_receipt_header_species_holds(received)
    ):
        from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import _citation_subject_from_received_composition, _reference_from_subject
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import WholeWorkOriginalConsumptionStatus

        if received.consumption_status is WholeWorkOriginalConsumptionStatus.CONSUMED and computation.outcome is FragmentCompositionOutcome.PRODUCED:
            expected_reference = _reference_from_subject(_citation_subject_from_received_composition(request, genesis, computation, blockers=()))
    if modern:
        # Genesis was freshly checked in this boundary. Directly receive the
        # submitted rich IR; do not run its converter or repeat that ancestor.
        if genesis.outcome is not EnactmentGenesisOutcome.PRODUCED or genesis_violations:
            from lawvm.finland.enactment_genesis.whole_work_original_consumption import WholeWorkOriginalWithholdReason

            reason = (
                WholeWorkOriginalWithholdReason.OUTCOME_NOT_PRODUCED if genesis.outcome is not EnactmentGenesisOutcome.PRODUCED
                else WholeWorkOriginalWithholdReason.CHECK_REFUSED
            )
            original_holds = _withheld_original_receipt_holds(genesis, received, reason=reason)
        elif body9:
            # Source applications/actual local values were received once
            # before the cuts. Citation is the separate, acyclic descendant.
            original_holds = original_inputs is not None and received.checked_programme == expected_reference
        else:
            original_holds = _modern_original_receipt_holds(genesis, received, expected_programme=expected_reference)
        if not original_holds:
            violations.append(FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH)
    else:
        expected_work = _consume_original(
            genesis, genesis_check, content_profile_id=FI_ORIGINAL_SECTION_SOURCE_PROJECTION_V3
        )
        if (
            plain_scope_profile
            and expected_work.consumption_status
            is WholeWorkOriginalConsumptionStatus.CONSUMED
            and computation.outcome is FragmentCompositionOutcome.PRODUCED
        ):
            expected_work = replace(
                expected_work,
                checked_programme=expected_reference,
            )
        if type(received) is not WholeWorkOriginalConsumption or received != expected_work:
            violations.append(FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH)

    return tuple(dict.fromkeys(violations))


def observation_wrapper_is_insufficient_for_composition(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> bool:
    """True when observation Produced + empty violations must not join-CLEAR.

    Public helper for the mandatory hostile floor: the rejected substitute path.
    """
    from lawvm.finland.enactment_genesis.check import (
        check_finland_enactment_genesis,
    )

    if genesis.outcome is not EnactmentGenesisOutcome.PRODUCED:
        return True
    if check_finland_enactment_genesis(request, genesis):
        return True
    # Observation alone is never composition CLEAR.
    return True
