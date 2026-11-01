"""Checked reference to a produced plain-section fragment programme.

The reference cites the readiness opt-in on ``FinlandBaseBodyFragmentComputation``.
It is not stored on that account. It does not mint ``CheckedFinlandBaseOrigin``,
a full-work origin, ``LegalStateValue``, or ``BaseHistoryOrigin``, and it does
not authorize mutation. A plain-section fragment is not a full-work origin.
On original 2023/127 the plain-section builder emits sec_2, sec_3, sec_4,
sec_8, and sec_9. It requires a leaf paragraph. sec_1 contains an inline
``i``. sec_5 is an intro plus numbered paragraphs. sec_6 and sec_7 are a
lead paragraph plus a table. Those four stay ``unsupported_shape`` on the
plain-section account. This citation consumes the original-content
population root already bound into the observation programme. When that
root is the admitted inline, list, and table membership, those section
occurrence ids leave this reference's unsupported report. A missing root
leaves them reported. The consumed root is not a second receipt and is not
``full_work_checked_origin``. The checker derives the citation subject
from the request, the genesis, and the composition. A caller-supplied
subject is not that derivation. A ``reference_root`` that matches the
stored payload is envelope integrity, not that join. The checker does not
recompute the statute and does not call the citer. The composition checker
reads the cited programme on the whole-work receipt. That read is not the
checked-origin boundary.
"""

from dataclasses import dataclass, replace
from enum import StrEnum

from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    GenesisMemberTerminal,
    PlainSectionContentDispositionKind,
    genesis_claim_root_for,
    programme_root_for,
)
from lawvm.finland.enactment_genesis.original_content_membership import (
    admit_original_content_membership,
    population_root_for,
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
class FragmentProgrammeCitationSubject:
    """Admitted programme facts for one request. Not a stored reference.

    The caller derives this from the request, genesis, and readiness
    composition it already holds. ``reference_root`` is not a field. A
    reference agrees only when its stored fields equal this subject and
    the request is the one this subject names.
    """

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
    consumed_original_content_population_root: str | None

    def __post_init__(self) -> None:
        if self.full_work_checked_origin is not None:
            raise ValueError("full_work_checked_origin_minted")
        if self.authorizes_mutation:
            raise ValueError("mutation_not_authorized")
        if self.profile_id != FI_FRAGMENT_PROGRAMME_CHECKED_REFERENCE_V1:
            raise ValueError("fragment_programme_reference_profile")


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
    consumed_original_content_population_root: str | None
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


def bound_original_content_population_root(genesis) -> str | None:
    """Population root the observation programme binds, or none.

    Re-admits membership from the request. A stored member list is not
    consumption. The root must be the one inside the programme and the
    claim. Otherwise the citation keeps the plain unsupported report.
    """
    membership = genesis.original_content_membership
    if membership is None or genesis.programme_root is None:
        return None
    if genesis.outcome is not EnactmentGenesisOutcome.PRODUCED:
        return None
    if genesis.account.full_work_claim is not EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY:
        return None
    if membership.population_root != population_root_for(membership.members):
        return None
    request = genesis.request
    plain = genesis.elaboration.account.plain_section_content
    if admit_original_content_membership(request, plain) != membership:
        return None
    population_root = membership.population_root
    member_roots = tuple(
        row.member_root
        for row in genesis.account.members
        if row.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
    )
    interpretation_root = genesis.elaboration.account.interpretation_observation.observation_root
    bank_root = genesis.bounded_plain_section_content_bank.bank_root
    bound_programme = programme_root_for(
        request_root=request.request_root,
        account_root=genesis.account.account_root,
        outcome=genesis.outcome,
        member_roots=member_roots,
        bss_source_set_root=request.bound_bss_source_set_root,
        bss_claim_root=request.bound_bss_claim_root,
        interpretation_observation_root=interpretation_root,
        bounded_content_bank_root=bank_root,
        full_original_content_population_root=population_root,
    )
    absent_programme = programme_root_for(
        request_root=request.request_root,
        account_root=genesis.account.account_root,
        outcome=genesis.outcome,
        member_roots=member_roots,
        bss_source_set_root=request.bound_bss_source_set_root,
        bss_claim_root=request.bound_bss_claim_root,
        interpretation_observation_root=interpretation_root,
        bounded_content_bank_root=bank_root,
        full_original_content_population_root=None,
    )
    if genesis.programme_root != bound_programme or genesis.programme_root == absent_programme:
        return None
    bound_claim = genesis_claim_root_for(
        request_root=request.request_root,
        outcome=genesis.outcome,
        account_root=genesis.account.account_root,
        programme_root=genesis.programme_root,
        interpretation_observation_root=interpretation_root,
        bounded_content_bank_root=bank_root,
        full_work_claim=genesis.account.full_work_claim,
        full_original_content_population_root=population_root,
    )
    if genesis.claim_root != bound_claim:
        return None
    return population_root


def cited_unsupported_plain_section_occurrence_ids(
    genesis,
    *,
    consumed_population_root: str | None,
) -> tuple[str, ...]:
    """Plain unsupported ids minus sections the bound membership root accounts."""
    raw = unsupported_plain_section_occurrence_ids(genesis)
    membership = genesis.original_content_membership
    if consumed_population_root is None or membership is None:
        return raw
    if consumed_population_root != membership.population_root:
        return raw
    consumed = {row.section_occurrence_id for row in membership.members}
    return tuple(row for row in raw if row not in consumed)


def _fpcp_ready(
    request: FinlandEnactmentGenesisRequest,
    genesis,
    composition: FinlandBaseBodyFragmentComputation,
) -> bool:
    """One checker call for this account. The predicate recomputes it.

    An empty caller tuple is not that result. This citation does not check
    and then ask the predicate to check the same account again.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        shared_exact_checked_account_ready,
    )

    fpcp = composition.fpcp
    if fpcp is None:
        return False
    if fpcp.account.profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY:
        return False
    return shared_exact_checked_account_ready(
        fpcp.account,
        (),
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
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


def _stored_reference_payload(
    reference: FragmentProgrammeCheckedReference | FragmentProgrammeCitationSubject,
) -> dict:
    """Payload ``assemble`` hashes into ``reference_root``. Not a statute reread."""
    return {
        "profile_id": reference.profile_id,
        "work_id": reference.work_id,
        "outcome": reference.outcome.value,
        "blockers": [row.value for row in reference.blockers],
        "full_work_checked_origin": reference.full_work_checked_origin,
        "authorizes_mutation": reference.authorizes_mutation,
        "unsupported_plain_section_occurrence_ids": list(
            reference.unsupported_plain_section_occurrence_ids
        ),
        "temporal_projections": [
            {
                "member_id": row.member_id,
                "claim_kind": row.claim_kind,
                "claim_root": row.claim_root,
                "evidence_root": row.evidence_root,
            }
            for row in reference.temporal_projections
        ],
        "calendar_dates": list(reference.calendar_dates),
        "grouping_dependency_disposition": reference.grouping_dependency_disposition,
        "grouping_dependency_evidence_root": reference.grouping_dependency_evidence_root,
        "composition_claim_root": reference.composition_claim_root,
        "composition_root": reference.composition_root,
        "cut4_closure_root": reference.cut4_closure_root,
        "fpcp_profile_id": reference.fpcp_profile_id,
        "fpcp_account_root": reference.fpcp_account_root,
        "observation_programme_root": reference.observation_programme_root,
        "observation_full_work_claim": reference.observation_full_work_claim,
        "consumed_original_content_population_root": (
            reference.consumed_original_content_population_root
        ),
    }


def fragment_programme_citation_subject(
    request: FinlandEnactmentGenesisRequest,
    genesis,
    composition: FinlandBaseBodyFragmentComputation,
) -> FragmentProgrammeCitationSubject:
    """Read the citation subject off facts the caller already built.

    One blocker pass decides the outcome. This does not cite and does not
    build a second composition. The returned subject carries no reference hash.
    """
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
        calendar_dates = tuple(
            row.payload.calendar_date for row in fpcp.account.temporal_occurrences
        )
        grouping_disposition = commitment.grouping_dependency_disposition
        grouping_evidence = commitment.grouping_dependency_evidence_root
    consumed_population_root = bound_original_content_population_root(genesis)
    unsupported = cited_unsupported_plain_section_occurrence_ids(
        genesis,
        consumed_population_root=consumed_population_root,
    )
    return FragmentProgrammeCitationSubject(
        profile_id=FI_FRAGMENT_PROGRAMME_CHECKED_REFERENCE_V1,
        work_id=request.work_id,
        outcome=(
            FragmentProgrammeCitationOutcome.CITED
            if cited
            else FragmentProgrammeCitationOutcome.WITHHELD
        ),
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
        consumed_original_content_population_root=consumed_population_root,
    )


def _reference_from_subject(
    subject: FragmentProgrammeCitationSubject,
) -> FragmentProgrammeCheckedReference:
    """Stamp ``reference_root`` on a subject. Does not reread the statute."""
    cited_reference = FragmentProgrammeCheckedReference(
        profile_id=subject.profile_id,
        work_id=subject.work_id,
        outcome=subject.outcome,
        blockers=subject.blockers,
        full_work_checked_origin=None,
        authorizes_mutation=False,
        unsupported_plain_section_occurrence_ids=(
            subject.unsupported_plain_section_occurrence_ids
        ),
        temporal_projections=subject.temporal_projections,
        calendar_dates=subject.calendar_dates,
        grouping_dependency_disposition=subject.grouping_dependency_disposition,
        grouping_dependency_evidence_root=subject.grouping_dependency_evidence_root,
        composition_claim_root=subject.composition_claim_root,
        composition_root=subject.composition_root,
        cut4_closure_root=subject.cut4_closure_root,
        fpcp_profile_id=subject.fpcp_profile_id,
        fpcp_account_root=subject.fpcp_account_root,
        observation_programme_root=subject.observation_programme_root,
        observation_full_work_claim=subject.observation_full_work_claim,
        consumed_original_content_population_root=(
            subject.consumed_original_content_population_root
        ),
        reference_root="",
    )
    return replace(
        cited_reference,
        reference_root=_reference_root(_stored_reference_payload(cited_reference)),
    )


def assemble_fragment_programme_checked_reference(
    request: FinlandEnactmentGenesisRequest,
    genesis,
    composition: FinlandBaseBodyFragmentComputation,
) -> FragmentProgrammeCheckedReference:
    """Build the reference from frozen upstream computations. Does not mint origin."""
    return _reference_from_subject(
        fragment_programme_citation_subject(request, genesis, composition)
    )


def _cite_from_request(
    request: FinlandEnactmentGenesisRequest,
) -> FragmentProgrammeCheckedReference:
    """External citation. Body-fragment composition does not call this.

    The depth guard is held across this build so a completeness re-entry does
    not assemble another citation.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        _checked_programme_depth,
    )

    token = _checked_programme_depth.set(_checked_programme_depth.get() + 1)
    try:
        genesis = compute_finland_enactment_genesis(request)
        composition = compute_finland_body_fragment_composition(
            request,
            observation_genesis=genesis,
            checked_account_profile_id=(
                FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
            ),
        )
        return assemble_fragment_programme_checked_reference(request, genesis, composition)
    finally:
        _checked_programme_depth.reset(token)


def cite_fragment_programme_checked_reference(
    request: FinlandEnactmentGenesisRequest,
) -> FragmentProgrammeCheckedReference:
    """Cite the readiness opt-in for ``request``. Withhold when it is not produced."""
    return _cite_from_request(request)


def check_fragment_programme_checked_reference(
    request: FinlandEnactmentGenesisRequest,
    reference: FragmentProgrammeCheckedReference,
    genesis,
    composition: FinlandBaseBodyFragmentComputation,
) -> tuple[FragmentProgrammeReferenceCheckViolation, ...]:
    """Join ``reference`` to the subject of this request's composition.

    The subject is derived here from ``request``, ``genesis``, and
    ``composition``. A caller-supplied subject is not an argument. This
    does not cite, does not compute another composition, and does not
    reread the statute. A ``reference_root`` that matches the stored
    payload is envelope integrity. ``REFERENCE_MISMATCH`` is that envelope
    failing, or any stored field differing from the derived subject, or a
    derived subject that does not name ``request.work_id``. Rewriting a
    field and the root together still mismatches. Mutation authorization
    and a minted full-work origin are refused.
    """
    citation_subject = fragment_programme_citation_subject(
        request,
        genesis,
        composition,
    )
    violations: list[FragmentProgrammeReferenceCheckViolation] = []
    if reference.authorizes_mutation:
        violations.append(FragmentProgrammeReferenceCheckViolation.MUTATION_AUTHORIZED)
    if reference.full_work_checked_origin is not None:
        violations.append(
            FragmentProgrammeReferenceCheckViolation.FULL_WORK_ORIGIN_MINTED
        )
    payload_matches = _stored_reference_payload(reference) == _stored_reference_payload(
        citation_subject
    )
    if (
        reference.reference_root != _reference_root(_stored_reference_payload(reference))
        or citation_subject.work_id != request.work_id
        or not payload_matches
    ):
        violations.append(FragmentProgrammeReferenceCheckViolation.REFERENCE_MISMATCH)
    return tuple(violations)
