"""Checked reference to a produced plain-section fragment programme.

The reference cites the readiness opt-in on ``FinlandBaseBodyFragmentComputation``.
It is not stored on that account. It does not mint ``CheckedFinlandBaseOrigin``,
a full-work origin, ``LegalStateValue``, or ``BaseHistoryOrigin``, and it does
not authorize mutation. A plain-section fragment is not a full-work origin.
On original 2023/127 the plain-section builder emits sec_2, sec_3, sec_4,
sec_8, and sec_9. It requires a leaf paragraph. sec_1 contains an inline
``i``. sec_5 is an intro plus numbered paragraphs. sec_6 and sec_7 are a
lead paragraph plus a table. Those four stay ``unsupported_shape`` on this
reference. The existing completeness families
``fi_content_inline_preserved_paragraph_v0``,
``fi_content_multi_paragraph_subsection_v0``, and
``fi_content_operative_table_v0`` already cover those shapes. This
reference does not consume them. The checker recomputes this projection
from the request through the same construction as the citer. That is
reproducibility, not an independent reading of the statute. No downstream
consumer reads this reference yet, so it is not the checked-origin boundary.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    PlainSectionContentDispositionKind,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    FinlandBaseBodyFragmentComputation,
    FragmentCompositionOutcome,
    ProgrammeClosureOutcome,
    check_finland_body_fragment_composition,
    compute_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.check import check_finland_enactment_genesis
from lawvm.finland.enactment_genesis.compute import compute_finland_enactment_genesis
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest
from lawvm.substrate.roots import leaf_hash

FI_FRAGMENT_PROGRAMME_CHECKED_REFERENCE_V1 = "fi_fragment_programme_checked_reference_v1"


class FragmentProgrammeCitationOutcome(StrEnum):
    CITED = "cited"
    WITHHELD = "withheld"


class FragmentProgrammeCitationBlocker(StrEnum):
    GENESIS_CHECK_NONEMPTY = "genesis_check_nonempty"
    GENESIS_NOT_OBSERVATION_PRODUCED = "genesis_not_observation_produced"
    COMPOSITION_CHECK_NONEMPTY = "composition_check_nonempty"
    COMPOSITION_NOT_PRODUCED = "composition_not_produced"
    CUT4_COMMITMENT_ABSENT = "cut4_commitment_absent"
    FPCP_NOT_READY = "fpcp_not_ready"


class FragmentProgrammeReferenceCheckViolation(StrEnum):
    REFERENCE_MISMATCH = "reference_mismatch"
    MUTATION_AUTHORIZED = "mutation_authorized"
    FULL_WORK_ORIGIN_MINTED = "full_work_origin_minted"


@dataclass(frozen=True, slots=True)
class FragmentProgrammeTemporalProjection:
    member_id: str
    claim_kind: str
    claim_root: str
    evidence_root: str | None


@dataclass(frozen=True, slots=True)
class FragmentProgrammeCheckedReference:
    """External citation of one fragment programme. Full-work origin stays unset."""

    profile_id: str
    work_id: str
    outcome: FragmentProgrammeCitationOutcome
    blockers: tuple[FragmentProgrammeCitationBlocker, ...]
    full_work_checked_origin: None
    authorizes_mutation: bool
    unsupported_plain_section_occurrence_ids: tuple[str, ...]
    temporal_projections: tuple[FragmentProgrammeTemporalProjection, ...]
    calendar_dates: tuple[str, ...]
    grouping_dependency_disposition: str | None
    grouping_dependency_evidence_root: str | None
    composition_claim_root: str | None
    composition_root: str | None
    cut4_closure_root: str | None
    fpcp_profile_id: str | None
    fpcp_account_root: str | None
    observation_programme_root: str | None
    observation_full_work_claim: str
    reference_root: str

    def __post_init__(self) -> None:
        if self.full_work_checked_origin is not None:
            raise ValueError("full_work_checked_origin_minted")
        if self.authorizes_mutation:
            raise ValueError("mutation_not_authorized")
        if self.profile_id != FI_FRAGMENT_PROGRAMME_CHECKED_REFERENCE_V1:
            raise ValueError("fragment_programme_reference_profile")


def unsupported_plain_section_occurrence_ids(
    genesis_computation,
) -> tuple[str, ...]:
    """Occurrence ids the plain-section profile left ``unsupported_shape``."""
    dispositions = genesis_computation.elaboration.account.plain_section_content.dispositions
    return tuple(
        sorted(
            {
                row.occurrence_id
                for row in dispositions
                if row.disposition_kind is PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE
            }
        )
    )


def _fpcp_ready(
    request: FinlandEnactmentGenesisRequest,
    genesis,
    composition: FinlandBaseBodyFragmentComputation,
) -> bool:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        _source_bytes_from_request,
        check_fragment_programme_claims,
        shared_exact_checked_account_ready,
    )

    fpcp = composition.fpcp
    if fpcp is None:
        return False
    if fpcp.account.profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY:
        return False
    cut2_root = composition.cut2.account.account_root
    keys = composition.cut2.account.ordered_contribution_keys
    violations = check_fragment_programme_claims(
        request,
        genesis,
        fpcp.account,
        cut2_account_root=cut2_root,
        ordered_contribution_keys=keys,
        source_bytes=_source_bytes_from_request(request),
    )
    return shared_exact_checked_account_ready(
        fpcp.account,
        violations,
        request,
        genesis,
        cut2_account_root=cut2_root,
        ordered_contribution_keys=keys,
    )


def citation_blockers(
    request: FinlandEnactmentGenesisRequest,
    genesis,
    composition: FinlandBaseBodyFragmentComputation,
) -> tuple[FragmentProgrammeCitationBlocker, ...]:
    """Fixed-order reasons a fragment citation stays withheld."""
    blockers: list[FragmentProgrammeCitationBlocker] = []
    if check_finland_enactment_genesis(request, genesis):
        blockers.append(FragmentProgrammeCitationBlocker.GENESIS_CHECK_NONEMPTY)
    if (
        genesis.outcome is not EnactmentGenesisOutcome.PRODUCED
        or genesis.account.full_work_claim is not EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
        or genesis.account.frontier_terminal is not EnactmentGenesisFrontierTerminal.NONE
        or genesis.programme_root is None
    ):
        blockers.append(FragmentProgrammeCitationBlocker.GENESIS_NOT_OBSERVATION_PRODUCED)
    if check_finland_body_fragment_composition(request, composition):
        blockers.append(FragmentProgrammeCitationBlocker.COMPOSITION_CHECK_NONEMPTY)
    if (
        composition.outcome is not FragmentCompositionOutcome.PRODUCED
        or composition.cut4.outcome is not ProgrammeClosureOutcome.PRODUCED
    ):
        blockers.append(FragmentProgrammeCitationBlocker.COMPOSITION_NOT_PRODUCED)
    if composition.cut4.commitment is None:
        blockers.append(FragmentProgrammeCitationBlocker.CUT4_COMMITMENT_ABSENT)
    if not _fpcp_ready(request, genesis, composition):
        blockers.append(FragmentProgrammeCitationBlocker.FPCP_NOT_READY)
    return tuple(blockers)


def _reference_root(payload: dict) -> str:
    return leaf_hash("fi.fragment_programme.checked_reference.v1", payload)


def assemble_fragment_programme_checked_reference(
    request: FinlandEnactmentGenesisRequest,
    genesis,
    composition: FinlandBaseBodyFragmentComputation,
) -> FragmentProgrammeCheckedReference:
    """Build the reference from frozen upstream computations. Does not mint origin."""
    blockers = citation_blockers(request, genesis, composition)
    cited = not blockers
    commitment = composition.cut4.commitment
    fpcp = composition.fpcp
    projections: tuple[FragmentProgrammeTemporalProjection, ...] = ()
    calendar_dates: tuple[str, ...] = ()
    grouping_disposition: str | None = None
    grouping_evidence: str | None = None
    if cited and commitment is not None and fpcp is not None:
        projections = tuple(
            FragmentProgrammeTemporalProjection(
                member_id=row.member_id,
                claim_kind=str(row.claim_kind),
                claim_root=row.claim_root,
                evidence_root=row.evidence_root,
            )
            for row in commitment.temporal_claims
        )
        calendar_dates = tuple(row.payload.calendar_date for row in fpcp.account.temporal_occurrences)
        grouping_disposition = commitment.grouping_dependency_disposition
        grouping_evidence = commitment.grouping_dependency_evidence_root
    unsupported = unsupported_plain_section_occurrence_ids(genesis)
    payload = {
        "profile_id": FI_FRAGMENT_PROGRAMME_CHECKED_REFERENCE_V1,
        "work_id": request.work_id,
        "outcome": (
            FragmentProgrammeCitationOutcome.CITED if cited else FragmentProgrammeCitationOutcome.WITHHELD
        ).value,
        "blockers": [row.value for row in blockers],
        "full_work_checked_origin": None,
        "authorizes_mutation": False,
        "unsupported_plain_section_occurrence_ids": list(unsupported),
        "temporal_projections": [
            {
                "member_id": row.member_id,
                "claim_kind": row.claim_kind,
                "claim_root": row.claim_root,
                "evidence_root": row.evidence_root,
            }
            for row in projections
        ],
        "calendar_dates": list(calendar_dates),
        "grouping_dependency_disposition": grouping_disposition,
        "grouping_dependency_evidence_root": grouping_evidence,
        "composition_claim_root": composition.claim_root,
        "composition_root": composition.composition_root,
        "cut4_closure_root": composition.cut4.closure_root,
        "fpcp_profile_id": None if fpcp is None else fpcp.account.profile_id,
        "fpcp_account_root": None if fpcp is None else fpcp.account.account_root,
        "observation_programme_root": genesis.programme_root,
        "observation_full_work_claim": str(genesis.account.full_work_claim),
    }
    return FragmentProgrammeCheckedReference(
        profile_id=FI_FRAGMENT_PROGRAMME_CHECKED_REFERENCE_V1,
        work_id=request.work_id,
        outcome=(FragmentProgrammeCitationOutcome.CITED if cited else FragmentProgrammeCitationOutcome.WITHHELD),
        blockers=blockers,
        full_work_checked_origin=None,
        authorizes_mutation=False,
        unsupported_plain_section_occurrence_ids=unsupported,
        temporal_projections=projections,
        calendar_dates=calendar_dates,
        grouping_dependency_disposition=grouping_disposition,
        grouping_dependency_evidence_root=grouping_evidence,
        composition_claim_root=composition.claim_root,
        composition_root=composition.composition_root,
        cut4_closure_root=composition.cut4.closure_root,
        fpcp_profile_id=None if fpcp is None else fpcp.account.profile_id,
        fpcp_account_root=None if fpcp is None else fpcp.account.account_root,
        observation_programme_root=genesis.programme_root,
        observation_full_work_claim=str(genesis.account.full_work_claim),
        reference_root=_reference_root(payload),
    )


def _cite_from_request(
    request: FinlandEnactmentGenesisRequest,
) -> FragmentProgrammeCheckedReference:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    )

    genesis = compute_finland_enactment_genesis(request)
    composition = compute_finland_body_fragment_composition(
        request,
        observation_genesis=genesis,
        checked_account_profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY),
    )
    return assemble_fragment_programme_checked_reference(request, genesis, composition)


def cite_fragment_programme_checked_reference(
    request: FinlandEnactmentGenesisRequest,
) -> FragmentProgrammeCheckedReference:
    """Cite the readiness opt-in for ``request``. Withhold when it is not produced."""
    return _cite_from_request(request)


def check_fragment_programme_checked_reference(
    request: FinlandEnactmentGenesisRequest,
    reference: FragmentProgrammeCheckedReference,
) -> tuple[FragmentProgrammeReferenceCheckViolation, ...]:
    """Recompute the projection from the request. Does not call the citer.

    This uses the same construction as the citer. It checks reproducibility.
    It does not independently interpret the statute.
    """
    violations: list[FragmentProgrammeReferenceCheckViolation] = []
    if reference.authorizes_mutation:
        violations.append(FragmentProgrammeReferenceCheckViolation.MUTATION_AUTHORIZED)
    if reference.full_work_checked_origin is not None:
        violations.append(FragmentProgrammeReferenceCheckViolation.FULL_WORK_ORIGIN_MINTED)
    if _cite_from_request(request) != reference:
        violations.append(FragmentProgrammeReferenceCheckViolation.REFERENCE_MISMATCH)
    return tuple(violations)
