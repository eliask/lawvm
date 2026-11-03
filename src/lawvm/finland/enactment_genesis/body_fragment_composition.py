"""Plain-section body-fragment origin composition (cuts 2–4 + join).

Implements ``fi_plain_section_body_fragment_origin_composition_v1`` over the
exact Int-P / cut-2 fragment subject. Joins cut-1 BSS binding (via the frozen
enactment-genesis request), cut-2 fragment elaboration, cut-3 contribution
construction, and cut-4 exact programme closure into one fragment composition
candidate.

Emission remains BANK. Does **not** mint ``CheckedFinlandBaseOrigin``, a
checked fragment reference, timeless ``LegalStateValue``, or dated
``BaseHistoryOrigin``. Observation ``Produced`` plus an empty local violation
tuple is never sufficient for a positive composition arm.
"""

import contextvars
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar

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
    FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
    FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
    FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
    FinlandEnactmentGenesisRequest,
)
from lawvm.substrate.roots import RootError, leaf_hash, set_root

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        FragmentProgrammeClaimComputation,
        SpanSupersessionRecord,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumption,
    )

# Locus-order relation id; not a construction profile.
FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1 = (
    "fi_plain_section_fragment_locus_order_v1"
)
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
        if self.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED:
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
    # WITHHOLD-honest FPCP refusal evidence (inspectable; not cut-4 authority).
    fpcp: "FragmentProgrammeClaimComputation | None"
    # Programme receipt of the observation genesis. Not an origin mint and
    # not an input of the composition account or claim roots.
    whole_work_original: "WholeWorkOriginalConsumption"
    # Source-construction dispositions. Not cut-4 authority and not an origin.
    source_owned_closure: SourceOwnedProgrammeClosure
    # Account this same projection already built. Not ``fpcp`` (that profile
    # stays /first). None when the projection returned before the account
    # existed. Not an input of composition, claim, check, or plan roots.
    source_construction_account: "FragmentProgrammeClaimAccount | None"
    # Recomputed sentence-3 supersession of the expiry residual. Observation
    # only: the residual stays on the account and the closure, and closed
    # stays false. Not an input of composition, claim, check, or plan roots.
    sentence3_supersession_observation: "SpanSupersessionRecord | None" = None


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
) -> str:
    return leaf_hash(
        "fi.body_fragment.elaboration",
        {
            "request_root": request_root,
            "account_root": account_root,
            "outcome": str(outcome),
            "profile_id": FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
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
            "profile_id": FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
        },
    )


def body_fragment_composition_claim_root_for(
    *,
    request_root: str,
    outcome: FragmentCompositionOutcome,
    account_root: str,
    composition_root: str | None,
    check_result_root: str,
) -> str:
    return leaf_hash(
        "fi.body_fragment.composition_claim",
        {
            "request_root": request_root,
            "outcome": str(outcome),
            "account_root": account_root,
            "composition_root": composition_root,
            "check_result_root": check_result_root,
            "profile_id": FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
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


def _build_expected_cut2_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> tuple[FragmentElaborationOutcome, FragmentElaborationAccount]:
    profile_id = FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1
    bank = genesis.bounded_plain_section_content_bank
    structural_count = len(
        genesis.elaboration.account.structural_occurrence_rows
    )
    frontier: list[str] = []
    carrier_count, carrier_id, ordered, withhold = (
        _ordered_contributions_under_single_carrier(genesis)
    )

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

    # Gap preservation: source-gap structural terminals must remain visible.
    gap_count = sum(
        1
        for row in genesis.elaboration.account.structural_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
    )
    if gap_count:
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
                relation_id=FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1,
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
                        relation_id=FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1,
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
        locus_order_relation_id=FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1,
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


def check_fragment_elaboration(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    computation: FragmentElaborationComputation,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent cut-2 checker — validates frozen account fields + source relations."""
    violations: list[FragmentCompositionCheckViolation] = []
    actual = computation.account
    (
        expected_outcome,
        expected_carrier_count,
        expected_carrier_id,
        expected_ordered,
        expected_withhold,
    ) = _cut2_outcome_from_source(genesis)
    expected_keys = tuple(row.contribution_key for row in expected_ordered)
    contrib_by_key = {
        row.contribution_key: row for row in expected_ordered
    }
    expected_compartments = _expected_compartment_rows(actual.profile_id)

    if actual.profile_id != FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if computation.profile_id != FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if actual.locus_order_relation_id != FI_PLAIN_SECTION_FRAGMENT_LOCUS_ORDER_V1:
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


def _build_expected_cut3_product(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
) -> tuple[ContributionConstructionOutcome, GenesisContributionProduct | None]:
    if cut2.outcome is not FragmentElaborationOutcome.PRODUCED:
        return ContributionConstructionOutcome.WITHHELD, None
    if cut2.check_violations:
        return ContributionConstructionOutcome.WITHHELD, None

    account = cut2.account
    compartment_terminals = tuple(
        (str(row.compartment), str(row.disposition))
        for row in account.compartment_rows
    )
    content_roots = tuple(
        row.content_value_root for row in account.assignments
    )
    # W-evidence: legal value uses parent/segment/order + content only —
    # not contribution keys, occurrence ids, or revision-bearing locus ids.
    locus_topology = tuple(
        (row.parent_locus_id, row.segment_kind, row.order_ordinal)
        for row in account.loci
    )
    assignment_contents = tuple(
        (ordinal, row.content_value_root)
        for ordinal, row in enumerate(account.assignments)
    )
    legal_value = genesis_contribution_legal_value_root_for(
        construction_profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
        work_id=request.work_id,
        claimed_scope="plain_section_body_fragment",
        compartment_terminals=compartment_terminals,
        content_value_roots=content_roots,
        locus_topology=locus_topology,
        assignment_contents=assignment_contents,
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
    # Placement cleared by cut-2 locus; temporal remains unresolved (no §6).
    binding = genesis_contribution_binding_root_for(
        legal_value_root=legal_value,
        support_root=support,
        evidence_root=evidence,
        unresolved_external_placement=False,
        unresolved_temporal_applicability=True,
        work_id=request.work_id,
        construction_profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
        occurrence_binding_leaves=occurrence_leaves,
    )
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
) -> tuple[str, str, str, str]:
    """Recompute cut-3 product roots from the frozen cut-2 account."""
    account = cut2.account
    compartment_terminals = tuple(
        (str(row.compartment), str(row.disposition))
        for row in account.compartment_rows
    )
    content_roots = tuple(row.content_value_root for row in account.assignments)
    locus_topology = tuple(
        (row.parent_locus_id, row.segment_kind, row.order_ordinal)
        for row in account.loci
    )
    assignment_contents = tuple(
        (ordinal, row.content_value_root)
        for ordinal, row in enumerate(account.assignments)
    )
    legal_value = genesis_contribution_legal_value_root_for(
        construction_profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
        work_id=request.work_id,
        claimed_scope="plain_section_body_fragment",
        compartment_terminals=compartment_terminals,
        content_value_roots=content_roots,
        locus_topology=locus_topology,
        assignment_contents=assignment_contents,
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
        construction_profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
        occurrence_binding_leaves=occurrence_leaves,
    )
    return legal_value, support, evidence, binding


def check_contribution_construction(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    computation: ContributionConstructionComputation,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent cut-3 checker — validates frozen product against cut-2 fields."""
    violations: list[FragmentCompositionCheckViolation] = []
    cut2_ok = (
        cut2.outcome is FragmentElaborationOutcome.PRODUCED
        and not cut2.check_violations
    )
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
    if computation.profile_id != FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1:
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
        request, cut2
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
    if product.construction_profile_id != (
        FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1
    ):
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if product.work_id != request.work_id:
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    # Bind semantic product fields against the frozen cut-2 account, not roots only.
    if (
        product.claimed_scope != "plain_section_body_fragment"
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


def _fragment_claims_checker_is_open() -> bool:
    """True when this composition was entered from the claims checker.

    A citation assembled there asks that checker again. The receipt keeps no
    programme, the same as a re-entered composition.
    """
    import traceback

    return any(
        frame.name
        in {
            "check_fragment_programme_claims",
            "shared_exact_checked_account_ready",
        }
        for frame in traceback.extract_stack()
    )


def _readiness_opt_in_account(
    fpcp: "FragmentProgrammeClaimComputation | None",
) -> bool:
    """True for the readiness profile. It does not re-project this closure."""
    if fpcp is None:
        return False
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    )

    return (
        fpcp.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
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
                    claim_kind=FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED,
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
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
        _source_bytes_from_request,
        compute_fragment_programme_claims,
    )

    owner_profile = (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2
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


def _stored_source_construction_account_disagrees(
    closure: SourceOwnedProgrammeClosure,
    account: "FragmentProgrammeClaimAccount | None",
) -> bool:
    """True when the closure is not the projection of this stored account.

    ``None`` agrees only with the closure returned before an account exists.
    A profile match uses that account's own rows. This does not call the
    claims computer.
    """
    if account is None:
        return closure != _withheld_source_owned_closure()
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
        FragmentProgrammeClaimAccount,
    )

    if type(account) is not FragmentProgrammeClaimAccount:
        return True
    projected = _source_owned_closure_from_account(
        account,
        profile_read=(
            account.profile_id
            == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2
        ),
    )
    return closure != projected


def _source_owned_classification_reread_disagrees(
    request: FinlandEnactmentGenesisRequest,
    closure: SourceOwnedProgrammeClosure,
    account: "FragmentProgrammeClaimAccount | None",
) -> bool:
    """True when a fresh source-owned classification or date read disagrees.

    The stored account supplies the atoms. ``operative_relation_id`` and
    ``furniture_relation_id`` read those atoms from frozen syntax. The fixed
    date is the date admitted from the stored account's section 9 atom by
    ``extract_meta_surface_clauses`` and ``_admit_fixed_date_commencement``.
    This does not call the claims computer. ``None`` is not an account to
    reread. The revision-bound RAVC successor checks its exact clause row and
    represented-fact population too. Signing is not this date.
    """
    if account is None:
        return False
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FragmentProgrammeClaimAccount,
        _admit_fixed_date_commencement,
        _atom_text,
        furniture_relation_id,
        operative_relation_id,
        source_revision_inline_condition_atom,
        AtomDispositionKind,
        atom_disposition_witness_root_for,
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
    )
    from lawvm.finland.enactment_genesis.furniture_source_construction import (
        DOCUMENT_NUMBER_RETAINED,
        DOCUMENT_YEAR_RETAINED,
        FORMULA_RETAINED,
        SIGNING_RETAINED,
    )
    from lawvm.finland.enactment_genesis.operative_source_construction import (
        SEC2_GROUPING_RETAINED,
        SEC2_TEMPORAL_RETAINED,
        SEC3_GROUPING_RETAINED,
        SEC3_TEMPORAL_RETAINED,
        SEC4_GROUPING_RETAINED,
        SEC4_TEMPORAL_RETAINED,
        SEC8_GROUPING_RETAINED,
        SEC8_TEMPORAL_RETAINED,
    )
    from lawvm.finland.johtolause.meta_parse import extract_meta_surface_clauses
    from lawvm.finland.regulated_action_validity import NATIVE_ATOM_ID, RETAINED_REGULATED_ACTION_CONDITION

    if type(account) is not FragmentProgrammeClaimAccount:
        return True
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2:
        expected_inline_atom = source_revision_inline_condition_atom(request)
        inline_rows = tuple(
            row for row in account.atom_dispositions
            if row.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
        )
        inline_facts = tuple(
            fact for fact in closure.represented_conditions
            if fact.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
        )
        if expected_inline_atom is None:
            if inline_rows or inline_facts:
                return True
        elif (
            len(inline_rows) != 1 or len(inline_facts) != 1
            or inline_rows[0].atom_id != expected_inline_atom.atom_id
            or inline_rows[0].relation_id != closure.applicability_relation_id
            or inline_facts[0].evidence_root != inline_rows[0].witness_root
            or inline_facts[0].calendar_date is not None
        ):
            return True
        else:
            submitted_atoms = tuple(atom for atom in account.coverage_atoms if atom.atom_id == expected_inline_atom.atom_id)
            if submitted_atoms != (expected_inline_atom,):
                return True
            row = inline_rows[0]
            if row.witness_root != atom_disposition_witness_root_for(
                atom_id=row.atom_id, relation_id=row.relation_id,
                disposition=row.disposition, irrelevance_rule_id=row.irrelevance_rule_id,
                residual_id=row.residual_id, consumed_span_start=row.consumed_span_start,
                consumed_span_end=row.consumed_span_end,
            ):
                return True
            # Historical canonical-revision span profiles have their own
            # checked consumption. The new coordinate correspondence retains
            # the alias row's blocking facts and never consumes its tail.
            if expected_inline_atom.atom_id != NATIVE_ATOM_ID and (
                row.disposition is not AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
                or row.residual_id != RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
                or row.irrelevance_rule_id is not None
                or row.consumed_span_start is not None
                or row.consumed_span_end is not None
            ):
                return True
    temporal_ids = {
        SEC2_TEMPORAL_RETAINED,
        SEC3_TEMPORAL_RETAINED,
        SEC4_TEMPORAL_RETAINED,
        SEC8_TEMPORAL_RETAINED,
    }
    grouping_ids = {
        SEC2_GROUPING_RETAINED,
        SEC3_GROUPING_RETAINED,
        SEC4_GROUPING_RETAINED,
        SEC8_GROUPING_RETAINED,
    }
    furniture_ids = {
        DOCUMENT_YEAR_RETAINED,
        DOCUMENT_NUMBER_RETAINED,
        SIGNING_RETAINED,
        FORMULA_RETAINED,
    }
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}

    def atom_for(evidence_root: str):
        found = {}
        for row in account.atom_dispositions:
            if row.witness_root != evidence_root:
                continue
            atom = atoms.get(row.atom_id)
            if atom is None:
                return None
            found[atom.atom_id] = atom
        if len(found) != 1:
            return None
        return next(iter(found.values()))

    def retained(atom) -> tuple[str | None, str | None, str | None]:
        furniture = furniture_relation_id(request, atom)
        operative = operative_relation_id(request, atom)
        return (
            None if furniture is None else furniture.retained_id,
            None if operative is None else operative.temporal_retained_id,
            None if operative is None else operative.grouping_retained_id,
        )

    for fact in closure.represented_conditions:
        classification = fact.retained_classification
        if classification not in temporal_ids:
            continue
        atom = atom_for(fact.evidence_root)
        if atom is None:
            return True
        furniture_id, temporal_id, grouping_id = retained(atom)
        if temporal_id != classification or furniture_id is not None or grouping_id is None:
            return True
    for fact in closure.grouping_facts:
        classification = fact.retained_classification
        if classification not in grouping_ids:
            return True
        atom = atom_for(fact.evidence_root)
        if atom is None:
            return True
        furniture_id, temporal_id, grouping_id = retained(atom)
        if grouping_id != classification or furniture_id is not None or temporal_id is None:
            return True
    for fact in closure.furniture_facts:
        classification = fact.retained_classification
        if classification not in furniture_ids:
            return True
        atom = atom_for(fact.evidence_root)
        if atom is None:
            return True
        furniture_id, temporal_id, grouping_id = retained(atom)
        if furniture_id != classification or temporal_id is not None or grouping_id is not None:
            return True
    # The closure date is not the stored occurrence date. Section 9 text is
    # read again. Signing text is not a section 9 atom.
    admitted_fixed_dates: list[tuple[str | None, str]] = []
    for atom in account.coverage_atoms:
        if atom.section_eid != "sec_9":
            continue
        text = _atom_text(request, atom)
        for clause in extract_meta_surface_clauses(text):
            admitted = _admit_fixed_date_commencement(clause, atom=atom, text=text)
            if admitted is None:
                continue
            admitted_fixed_dates.append(("sec_9", admitted.payload.calendar_date))
    closure_fixed_dates = tuple(
        (fact.section_eid, fact.calendar_date) for fact in closure.fixed_dates
    )
    if closure_fixed_dates != tuple(admitted_fixed_dates):
        return True
    return False


# The residual reread calls the span resolver. That resolver's completeness
# path re-enters composition. The re-entered read is not a second opinion.
# Depth is per context, same as the other composition re-entry guards.
_expiry_residual_reread_depth: contextvars.ContextVar[int] = contextvars.ContextVar(
    "fi_expiry_residual_reread_depth",
    default=0,
)
# Set inside that same reread, taken by the composition that entered it.
# One request must not clear or take another request's record.
_sentence3_supersession_observation: contextvars.ContextVar = contextvars.ContextVar(
    "fi_sentence3_supersession_observation",
    default=None,
)


def _clear_sentence3_supersession_observation() -> None:
    _sentence3_supersession_observation.set(None)


def _store_sentence3_supersession_observation(
    record: "SpanSupersessionRecord",
) -> None:
    _sentence3_supersession_observation.set(record)


def _take_sentence3_supersession_observation() -> "SpanSupersessionRecord | None":
    record = _sentence3_supersession_observation.get()
    _sentence3_supersession_observation.set(None)
    return record


def _source_owned_expiry_residual_reread_disagrees(
    request: FinlandEnactmentGenesisRequest,
    closure: SourceOwnedProgrammeClosure,
    account: "FragmentProgrammeClaimAccount | None",
) -> bool:
    """True when a checked regulated-action condition lost its residual.

    ``rebind_inline_source_condition`` does not delete
    ``expiry_strategy_plan_validity_sec_1``. The date reread does not read
    that residual. The account projector copies stored rows, so dropping
    the residual from the closure and the account still agrees with it.
    A checked rebind requires the unclosed closure to name that residual.
    That same rebind result is passed once to the sentence-3 supersession
    recomputation. A record is stored for the composition being built and
    does not remove the residual or close the programme. No binding is not
    that requirement. A closed closure is the produced projection and does
    not carry named residuals. ``None`` is not an account to reread. This
    does not call ``compute_fragment_programme_claims``.
    """
    if _expiry_residual_reread_depth.get() or account is None or closure.closed:
        return False
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
        _recompute_sentence3_supersession,
        _resolve_span_binding,
        rebind_inline_source_condition,
    )

    token = _expiry_residual_reread_depth.set(_expiry_residual_reread_depth.get() + 1)
    try:
        resolved = _resolve_span_binding(
            request,
            completeness_account=None,
            source_bytes=None,
        )
        if resolved is None:
            return False
        binding, source_bytes = resolved
        rebound = rebind_inline_source_condition(binding, source_bytes)
        if rebound is None:
            return False
        record = _recompute_sentence3_supersession(
            binding=binding,
            source_bytes=source_bytes,
            ravc_result=rebound,
        )
        if record is not None:
            _store_sentence3_supersession_observation(record)
        return RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 not in {
            row.residual_id for row in closure.named_residuals
        }
    finally:
        _expiry_residual_reread_depth.reset(token)


def _build_expected_cut4_commitment(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    cut2: FragmentElaborationComputation,
    cut3: ContributionConstructionComputation,
    *,
    checked_account: "FragmentProgrammeClaimComputation | None" = None,
) -> tuple[ProgrammeClosureOutcome, ExactProgrammeCommitment | None]:
    if (
        cut3.outcome is not ContributionConstructionOutcome.PRODUCED
        or cut3.product is None
        or cut3.check_violations
    ):
        return ProgrammeClosureOutcome.WITHHELD, None

    product = cut3.product
    members: list[FragmentProgrammeMemberRow] = []
    crosswalk: list[FragmentProgrammeCrosswalkRow] = []
    temporal: list[FragmentTemporalClaimRow] = []
    contrib_by_key = {
        row.contribution_key: row
        for row in genesis.bounded_plain_section_content_bank.contributions
    }
    temporal_owned = _source_owned_temporal_claim_available(
        request, genesis, cut2, checked_account=checked_account
    )
    grouping_owned = _grouping_dependency_evidence_available(
        request, genesis, cut2, checked_account=checked_account
    )
    ready = bool(temporal_owned and grouping_owned and checked_account is not None)
    bundles_by_key = {}
    if ready and checked_account is not None:
        bundles_by_key = {
            bundle.contribution_key: bundle
            for bundle in checked_account.account.member_bundles
        }
    for key in cut2.account.ordered_contribution_keys:
        contrib = contrib_by_key[key]
        member_id = f"fragment_member:{key}"
        member_root = fragment_programme_member_root_for(
            member_id=member_id,
            contribution_key=key,
            source_section_occurrence_id=contrib.source_section_occurrence_id,
            content_value_root=contrib.content_value_root,
            revision_id=contrib.revision_id,
        )
        members.append(
            FragmentProgrammeMemberRow(
                member_id=member_id,
                contribution_key=key,
                source_section_occurrence_id=contrib.source_section_occurrence_id,
                content_value_root=contrib.content_value_root,
                revision_id=contrib.revision_id,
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

    if ready and checked_account is not None:
        grouping_disposition = GROUPING_DEPENDENCY_EVIDENCED_EMPTY_NA
        grouping_evidence = checked_account.account.grouping.grouping_evidence_root
        outcome = ProgrammeClosureOutcome.PRODUCED
    else:
        grouping_disposition = GROUPING_DEPENDENCY_MISSING_SEMANTICS
        grouping_evidence = None
        outcome = ProgrammeClosureOutcome.WITHHELD

    exact = enactment_genesis_programme_exact_root_for(
        programme_profile_id=FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1,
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
        programme_profile_id=FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1,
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
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent cut-4 checker — validates frozen programme fields + temporal evidence.

    Recomputes the shared predicate from ``checked_account``. A bool stored
    on the commitment is not that predicate.
    """
    violations: list[FragmentCompositionCheckViolation] = []
    cut3_ok = (
        cut3.outcome is ContributionConstructionOutcome.PRODUCED
        and cut3.product is not None
        and not cut3.check_violations
    )
    temporal_owned = _source_owned_temporal_claim_available(
        request, genesis, cut2, checked_account=checked_account
    )
    grouping_owned = _grouping_dependency_evidence_available(
        request, genesis, cut2, checked_account=checked_account
    )
    ready = bool(temporal_owned and grouping_owned and checked_account is not None)
    summary_by_member: dict[str, str | None] = {}
    grouping_evidence_expected: str | None = None
    if ready and checked_account is not None:
        summary_by_member = {
            bundle.member_id: bundle.summary_evidence_root
            for bundle in checked_account.account.member_bundles
        }
        grouping_evidence_expected = (
            checked_account.account.grouping.grouping_evidence_root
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
    if computation.profile_id != FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1:
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)

    commitment = computation.commitment
    if commitment is None:
        violations.append(FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT)
        return tuple(dict.fromkeys(violations))

    product = cut3.product
    assert product is not None
    expected_keys = cut2.account.ordered_contribution_keys
    contrib_by_key = {
        row.contribution_key: row
        for row in genesis.bounded_plain_section_content_bank.contributions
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
        if (
            member.member_id != expected_member_id
            or member.contribution_key != key
            or contrib is None
            or member.source_section_occurrence_id
            != contrib.source_section_occurrence_id
            or member.content_value_root != contrib.content_value_root
            or member.revision_id != contrib.revision_id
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
    if commitment.programme_profile_id != FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1:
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


def _seal_cut2(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
) -> FragmentElaborationComputation:
    outcome, account = _build_expected_cut2_account(request, genesis)
    subject = cut_checker_subject_root_for(
        cut="cut2",
        profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
        request_root=request.request_root,
        work_id=request.work_id,
        int_p_bank_root=account.int_p_bank_root,
        claimed_legal_value_root=None,
        claimed_binding_root=None,
        claimed_elaboration_account_root=account.account_root,
    )
    # Seal cut-2, then validate through the independent relational checker.
    provisional = FragmentElaborationComputation(
        profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
        outcome=outcome,
        account=account,
        elaboration_root=(
            fragment_elaboration_root_for(
                request_root=request.request_root,
                account_root=account.account_root,
                outcome=outcome,
            )
            if outcome is FragmentElaborationOutcome.PRODUCED
            else None
        ),
        checker_subject_root=subject,
        check_result_root="",  # filled after check
        check_violations=(),
    )
    violations = check_fragment_elaboration(request, genesis, provisional)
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
) -> ContributionConstructionComputation:
    outcome, product = _build_expected_cut3_product(request, genesis, cut2)
    subject = cut_checker_subject_root_for(
        cut="cut3",
        profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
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
        profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
        outcome=outcome,
        product=product,
        checker_subject_root=subject,
        check_result_root="",
        check_violations=(),
        construction_root=None,
    )
    violations = check_contribution_construction(
        request, genesis, cut2, provisional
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
        profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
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
    outcome, commitment = _build_expected_cut4_commitment(
        request, genesis, cut2, cut3, checked_account=checked_account
    )
    subject = cut_checker_subject_root_for(
        cut="cut4",
        profile_id=FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1,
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
        profile_id=FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1,
        outcome=outcome,
        commitment=commitment,
        checker_subject_root=subject,
        check_result_root="",
        check_violations=(),
        closure_root=None,
    )
    violations = check_programme_closure(
        request,
        genesis,
        cut2,
        cut3,
        provisional,
        checked_account=checked_account,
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
        profile_id=FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1,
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
    nested = _composition_depth.get() > 0 or _source_owned_close_depth.get() > 0
    token = _composition_depth.set(_composition_depth.get() + 1)
    try:
        return _compute_finland_body_fragment_composition(
            request,
            observation_genesis=observation_genesis,
            checked_account_profile_id=checked_account_profile_id,
            nested=nested,
        )
    finally:
        _composition_depth.reset(token)


def _compute_finland_body_fragment_composition(
    request: FinlandEnactmentGenesisRequest,
    *,
    observation_genesis: FinlandEnactmentGenesisComputation | None = None,
    checked_account_profile_id: str | None = None,
    nested: bool = False,
) -> FinlandBaseBodyFragmentComputation:
    """Compute the connected fragment composition candidate for ``request``.

    ``checked_account_profile_id`` defaults to ``None``. Only the successor
    profile id, compared by full string equality, forwards that id into the
    claim wrapper and projects cut-4 from the checked account. Every other
    value keeps cut-4 before the claim population. The parameter name is a
    construction name, not a frozen API.

    Does not mint a checked fragment reference or ``CheckedFinlandBaseOrigin``.
    The source-owned closure retains the source-construction account when
    that owner produces it. It does not flip the cut-4 helpers or project
    non-missing claim kinds onto cut-4, and it does not state an effective date.
    """
    _clear_sentence3_supersession_observation()
    if observation_genesis is None:
        # Lazy import: compute.py re-exports this entry and would cycle at
        # module import time if genesis compute were a top-level dependency.
        from lawvm.finland.enactment_genesis.compute import (
            compute_finland_enactment_genesis,
        )

        genesis = compute_finland_enactment_genesis(request)
    else:
        genesis = observation_genesis
    cut2 = _seal_cut2(request, genesis)
    cut3 = _seal_cut3(request, genesis, cut2)
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        _source_bytes_from_request,
        compute_fragment_programme_claims,
    )

    successor_opt_in = (
        checked_account_profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    )
    if successor_opt_in:
        fpcp = compute_fragment_programme_claims(
            request,
            genesis,
            cut2_account_root=cut2.account.account_root,
            ordered_contribution_keys=cut2.account.ordered_contribution_keys,
            profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
            source_bytes=_source_bytes_from_request(request),
        )
        cut4 = _seal_cut4(
            request, genesis, cut2, cut3, checked_account=fpcp
        )
    else:
        # Preserved path: seal cut-4 before FPCP. profile_id stays omitted.
        cut4 = _seal_cut4(request, genesis, cut2, cut3)
        fpcp = compute_fragment_programme_claims(
            request,
            genesis,
            cut2_account_root=cut2.account.account_root,
            ordered_contribution_keys=cut2.account.ordered_contribution_keys,
        )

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
        for residual in fpcp.account.named_residuals:
            frontier.append(f"fpcp_residual:{residual.residual_id}")
        frontier.append(f"fpcp_outcome:{fpcp.account.outcome}")
        for violation in fpcp.check_violations:
            frontier.append(f"fpcp_violation:{violation}")
        helper_account = fpcp if successor_opt_in else None
        if not _source_owned_temporal_claim_available(
            request, genesis, cut2, checked_account=helper_account
        ):
            frontier.append(MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION)
        if not _grouping_dependency_evidence_available(
            request, genesis, cut2, checked_account=helper_account
        ):
            frontier.append(MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION)
            frontier.append(MISSING_EMPTY_CLAIM_EVIDENCE)

    bss_outcome = str(request.base_source_set.outcome)
    if (
        cut2.outcome is FragmentElaborationOutcome.PRODUCED
        and cut3.outcome is ContributionConstructionOutcome.PRODUCED
        and cut4.outcome is ProgrammeClosureOutcome.PRODUCED
        and not cut2.check_violations
        and not cut3.check_violations
        and not cut4.check_violations
    ):
        outcome = FragmentCompositionOutcome.PRODUCED
    elif (
        cut2.outcome is FragmentElaborationOutcome.CONTRADICTED
        or cut3.outcome is ContributionConstructionOutcome.CONTRADICTED
        or cut4.outcome is ProgrammeClosureOutcome.CONTRADICTED
    ):
        outcome = FragmentCompositionOutcome.CONTRADICTED
    elif (
        cut2.outcome is FragmentElaborationOutcome.UNAVAILABLE
        or request.base_source_set.outcome is not BaseSourceSetOutcome.PRODUCED
    ):
        outcome = FragmentCompositionOutcome.UNAVAILABLE
    elif genesis.outcome is EnactmentGenesisOutcome.PRODUCED and (
        cut2.outcome is not FragmentElaborationOutcome.PRODUCED
    ):
        # Observation continues; composition withholds — explicit tag.
        outcome = FragmentCompositionOutcome.OBSERVATION_ONLY_CONTINUATION
        frontier.append("observation_produced_not_composition_clear")
    else:
        outcome = FragmentCompositionOutcome.WITHHELD

    account = BodyFragmentCompositionAccount(
        composition_profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
        profile_pairing_id=FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_V1,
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
        profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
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
        )
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        _reference_from_subject,
        fragment_programme_citation_subject,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        _checked_programme_can_attach,
        _checked_programme_depth,
        consume_whole_work_original,
        whole_work_receipt_for_composition,
    )

    if nested or _readiness_opt_in_account(fpcp):
        whole_work_original = consume_whole_work_original(genesis)
        source_owned_closure = _withheld_source_owned_closure()
        source_construction_account = None
    else:
        # Assemble only when the receipt would keep the citation. Hold the
        # depth guard across that build so it does not assemble again. The
        # readiness profile does not cite. The subject is the readiness
        # composition just built. The reference is checked against it.
        reference = None
        readiness_composition = None
        if (
            _checked_programme_can_attach(consume_whole_work_original(genesis), fpcp)
            and not _fragment_claims_checker_is_open()
        ):
            token = _checked_programme_depth.set(_checked_programme_depth.get() + 1)
            try:
                readiness_composition = _compute_finland_body_fragment_composition(
                    request,
                    observation_genesis=genesis,
                    checked_account_profile_id=(
                        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
                    ),
                )
                reference = _reference_from_subject(
                    fragment_programme_citation_subject(
                        request,
                        genesis,
                        readiness_composition,
                    )
                )
            finally:
                _checked_programme_depth.reset(token)
        whole_work_original = whole_work_receipt_for_composition(
            request,
            genesis,
            fpcp,
            reference,
            readiness_composition,
        )
        source_owned_closure, source_construction_account = (
            _source_owned_programme_projection(request, genesis, cut2)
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
    )
    provisional = FinlandBaseBodyFragmentComputation(
        composition_profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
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
        source_owned_closure=source_owned_closure,
        source_construction_account=source_construction_account,
        sentence3_supersession_observation=None,
    )
    owner_check = not nested and not _readiness_opt_in_account(fpcp)
    owner_token = _owner_check.set(True) if owner_check else None
    try:
        violations = check_finland_body_fragment_composition(request, provisional)
    finally:
        if owner_token is not None:
            _owner_check.reset(owner_token)
        sentence3_supersession_observation = (
            _take_sentence3_supersession_observation()
        )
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
    )
    return FinlandBaseBodyFragmentComputation(
        composition_profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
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
        source_owned_closure=source_owned_closure,
        source_construction_account=source_construction_account,
        sentence3_supersession_observation=sentence3_supersession_observation,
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


def _cited_programme_roots_match(
    programme,
    *,
    closure: SourceOwnedProgrammeClosure,
    request: FinlandEnactmentGenesisRequest,
    fpcp: "FragmentProgrammeClaimComputation | None",
    genesis: FinlandEnactmentGenesisComputation,
) -> bool:
    """True when the citation roots are already on the closure, request, or fpcp.

    ``reference_root`` is the payload hash, not a second stored copy. One
    changed composition, FPCP, programme, population, or grouping root leaves
    that hash unless it is rewritten. Rewritten programme, population, and
    grouping roots still have to equal the observation and the closure.
    A rewritten FPCP account root has to equal this fpcp when the profiles
    are the same. This does not copy the candidate citation.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        _reference_root,
    )

    membership = genesis.original_content_membership
    population = None if membership is None else membership.population_root
    if programme.work_id != request.work_id:
        return False
    if programme.observation_programme_root != genesis.programme_root:
        return False
    if programme.consumed_original_content_population_root != population:
        return False
    if programme.grouping_dependency_evidence_root != closure.grouping_evidence_root:
        return False
    if (
        fpcp is not None
        and programme.fpcp_profile_id == fpcp.account.profile_id
        and programme.fpcp_account_root != fpcp.account.account_root
    ):
        return False
    return programme.reference_root == _reference_root(
        _checked_programme_reference_payload(programme)
    )


def check_finland_body_fragment_composition(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseBodyFragmentComputation,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent composition join checker.

    A re-entered call, or the readiness opt-in, keeps the withheld
    source-owned closure. The default composition's own check projects it.
    """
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
        )
    finally:
        _check_depth.reset(token)


def _check_finland_body_fragment_composition(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseBodyFragmentComputation,
    *,
    reentered: bool,
) -> tuple[FragmentCompositionCheckViolation, ...]:
    """Independent composition join checker.

    Requires cut-1..4 evidence on the same subject. Refuses the rejected
    observation-wrapper path (``Produced`` + empty local violations alone).
    Never accepts a minted checked fragment reference or full-work origin.
    """
    violations: list[FragmentCompositionCheckViolation] = []
    genesis = computation.observation_genesis

    if computation.request != request:
        violations.append(
            FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH
        )
    if (
        computation.composition_profile_id
        != FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1
    ):
        violations.append(FragmentCompositionCheckViolation.PROFILE_PAIRING_MISMATCH)
    if (
        computation.account.profile_pairing_id
        != FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_V1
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
    # Lazy import: check.py re-exports the composition checker.
    from lawvm.finland.enactment_genesis.check import (
        check_finland_enactment_genesis,
    )

    genesis_violations = check_finland_enactment_genesis(request, genesis)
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

    cut2_violations = check_fragment_elaboration(
        request, genesis, computation.cut2
    )
    if cut2_violations or computation.cut2.check_violations:
        violations.append(FragmentCompositionCheckViolation.CUT2_CHECK_FAILED)
        violations.extend(cut2_violations)

    cut3_violations = check_contribution_construction(
        request, genesis, computation.cut2, computation.cut3
    )
    if cut3_violations or computation.cut3.check_violations:
        violations.append(FragmentCompositionCheckViolation.CUT3_CHECK_FAILED)
        violations.extend(cut3_violations)

    cut4_violations = check_programme_closure(
        request,
        genesis,
        computation.cut2,
        computation.cut3,
        computation.cut4,
        checked_account=_successor_profile_account(computation.fpcp),
    )
    if cut4_violations or computation.cut4.check_violations:
        violations.append(FragmentCompositionCheckViolation.CUT4_CHECK_FAILED)
        violations.extend(cut4_violations)

    # Independently rebind cut subjects/results — hash-envelope agreement
    # with a foreign resealed cut is not sufficient.
    cut2_product_ok = _cut_check_binding_matches(
        cut="cut2",
        profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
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
        profile_id=FI_ENACTMENT_GENESIS_CONTRIBUTION_CONSTRUCTION_V1,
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
        profile_id=FI_ENACTMENT_GENESIS_PROGRAMME_CLOSURE_V1,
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
        profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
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
    if computation.account.checked_finland_base_origin is not None:
        violations.append(FragmentCompositionCheckViolation.CHECKED_ORIGIN_MINTED)
    if computation.account.checked_fragment_reference is not None:
        violations.append(
            FragmentCompositionCheckViolation.CHECKED_FRAGMENT_REFERENCE_MINTED
        )
    if computation.account.legal_state_value is not None:
        violations.append(
            FragmentCompositionCheckViolation.LEGAL_STATE_VALUE_EMITTED
        )
    if computation.account.base_history_origin is not None:
        violations.append(
            FragmentCompositionCheckViolation.BASE_HISTORY_ORIGIN_EMITTED
        )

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

    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
        FragmentProgrammeCitationOutcome,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumption,
        consume_whole_work_original,
    )

    received = computation.whole_work_original
    if reentered or _readiness_opt_in_account(computation.fpcp):
        expected_work = consume_whole_work_original(genesis)
        expected_closure = _withheld_source_owned_closure()
    else:
        # The citation stays on the receipt the producer checked. Rebuilding it
        # here would re-enter the cut candidate builders.
        expected_closure = close_source_owned_programme(
            request, genesis, computation.cut2
        )
        expected_work = consume_whole_work_original(genesis)
    # The candidate citation is not the expectation. A cited programme agrees
    # only when its roots match the closure, request, or fpcp already in hand
    # and the rest of the receipt is the consumed original.
    compare_received = received
    citation_rejected = False
    if not (reentered or _readiness_opt_in_account(computation.fpcp)) and (
        type(received) is WholeWorkOriginalConsumption
        and received.checked_programme is not None
    ):
        programme = received.checked_programme
        dates = tuple(row.calendar_date for row in expected_closure.fixed_dates)
        cited_roots_match = (
            expected_closure.closed
            and programme.outcome is FragmentProgrammeCitationOutcome.CITED
            and programme.calendar_dates == dates
            and programme.grouping_dependency_disposition
            == expected_closure.grouping_disposition
            and programme.full_work_checked_origin is None
            and programme.authorizes_mutation is False
            and _cited_programme_roots_match(
                programme,
                closure=expected_closure,
                request=request,
                fpcp=computation.fpcp,
                genesis=genesis,
            )
        )
        if cited_roots_match:
            from dataclasses import replace

            compare_received = replace(received, checked_programme=None)
        else:
            citation_rejected = True
    if (
        citation_rejected
        or type(received) is not WholeWorkOriginalConsumption
        or compare_received != expected_work
    ):
        violations.append(
            FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH
        )
    if computation.source_owned_closure != expected_closure:
        violations.append(
            FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        )
    if _stored_source_construction_account_disagrees(
        computation.source_owned_closure,
        computation.source_construction_account,
    ):
        violations.append(
            FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        )
    if _source_owned_classification_reread_disagrees(
        request,
        computation.source_owned_closure,
        computation.source_construction_account,
    ):
        violations.append(
            FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        )
    if not reentered and _source_owned_expiry_residual_reread_disagrees(
        request,
        computation.source_owned_closure,
        computation.source_construction_account,
    ):
        violations.append(
            FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        )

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
