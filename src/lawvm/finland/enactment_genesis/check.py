"""Independent checkers for Finland base-elaboration and enactment-genesis.

Verifies occurrence/contribution conservation, elaboration→programme
dependency, multiplicity, BSS binding, exact BSS↔topology content
correspondence, role-occurrence population totality against the frozen
source-role rows and compartment facts, structural terminal totality,
predecessor-delta totality, and roots from frozen request + computation
fields. Invokes the independent
``check_finland_exact_source_topology`` and re-admits bound syntax over
request-owned bytes. Does **not** import or call elaboration/genesis
producers, topology compute/partition helpers, BSS compute, chapter seed,
replay, timeline, PIT, or oracle.
"""

from collections import Counter
from dataclasses import InitVar, dataclass, field
from enum import StrEnum
from typing import Never, SupportsIndex

from lawvm.finland.base_source_set.account import (
    BaseSourceSetFrontierTerminal,
    BaseSourceSetOutcome,
)
from lawvm.finland.base_source_set.compartments import (
    BaseCompartmentDisposition,
    BaseCompartmentKind,
)
from lawvm.finland.base_source_set.request import BaseSourceSetClaimedScope
from lawvm.finland.base_source_set.roles import BaseSourceRole, BaseSourceRoleTerminal
from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    FinlandBaseElaborationComputation,
    FinlandEnactmentGenesisComputation,
    GenesisMemberRow,
    GenesisMemberTerminal,
    LegalContentContributionRow,
    PredecessorDeltaClass,
    SourceOccurrenceRow,
    SourceOccurrenceTerminal,
    SourceToGenesisCrosswalkRow,
    StructuralDispositionRuleId,
    StructuralSourceOccurrenceRow,
    contribution_root_for,
    crosswalk_root_for,
    elaboration_account_root_for,
    elaboration_claim_root_for,
    elaboration_root_for,
    genesis_account_root_for,
    genesis_claim_root_for,
    member_root_for,
    occurrence_root_for,
    programme_root_for,
    structural_terminal_root_for,
)
from lawvm.finland.enactment_genesis.compare import classify_predecessor_deltas
from lawvm.finland.enactment_genesis.original_content_membership import (
    admit_original_content_membership,
    membership_structure_holds,
)
from lawvm.finland.enactment_genesis.interpretation_check import (
    InterpretationObservationCheckViolation,
    PlainSectionContentCheckViolation,
    check_interpretation_observation,
    check_plain_direct_section_content,
    check_bounded_plain_section_content_bank,
)
from lawvm.finland.enactment_genesis.request import (
    SUPPORTED_PARSER_FREEZE_POLICY_ID,
    SUPPORTED_TOPOLOGY_PROFILE_ID,
    FinlandEnactmentGenesisRequest,
    admit_revision_syntax_bindings,
    enactment_genesis_request_root,
    revision_syntax_binding_root_for,
)
from lawvm.finland.exact_source_topology.check import (
    ExactSourceTopologyCheckResult,
    ExactSourceTopologyCheckViolation,
    check_finland_exact_source_topology,
    exact_source_topology_check_violations_for,
)
from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
    SourcePopulationChannel,
    occurrence_leaf,
)
from lawvm.finland.exact_source_topology.syntax import (
    admission_root_for,
    syntax_root_for,
)


class EnactmentGenesisCheckViolation(StrEnum):
    REQUEST_ROOT_MISMATCH = "request_root_mismatch"
    BSS_BINDING_MISMATCH = "bss_binding_mismatch"
    BSS_NOT_PRODUCED_FORGED = "bss_not_produced_forged"
    OCCURRENCE_CONSERVATION_BROKEN = "occurrence_conservation_broken"
    CONTRIBUTION_CONSERVATION_BROKEN = "contribution_conservation_broken"
    CONTRIBUTION_ROOT_MISMATCH = "contribution_root_mismatch"
    MEMBER_CONSERVATION_BROKEN = "member_conservation_broken"
    MEMBER_CARDINALITY_MISMATCH = "member_cardinality_mismatch"
    COUNT_FIELD_MISMATCH = "count_field_mismatch"
    ELABORATION_ACCOUNT_ROOT_MISMATCH = "elaboration_account_root_mismatch"
    ELABORATION_ROOT_MISMATCH = "elaboration_root_mismatch"
    ELABORATION_CLAIM_ROOT_MISMATCH = "elaboration_claim_root_mismatch"
    ELABORATION_PROGRAMME_DEPENDENCY_BROKEN = (
        "elaboration_programme_dependency_broken"
    )
    GENESIS_ACCOUNT_ROOT_MISMATCH = "genesis_account_root_mismatch"
    PROGRAMME_ROOT_MISMATCH = "programme_root_mismatch"
    PROGRAMME_ROOT_UNEXPECTED = "programme_root_unexpected"
    PROGRAMME_ROOT_ABSENT = "programme_root_absent"
    ORIGINAL_CONTENT_MEMBERSHIP_MISMATCH = "original_content_membership_mismatch"
    CLAIM_ROOT_MISMATCH = "claim_root_mismatch"
    CROSSWALK_MISMATCH = "crosswalk_mismatch"
    CROSSWALK_DANGLING = "crosswalk_dangling"
    SELECTED_READ_PAYLOAD_MISMATCH = "selected_read_payload_mismatch"
    ROLE_OCCURRENCE_POPULATION_MISMATCH = "role_occurrence_population_mismatch"
    MEMBER_ROOT_MISMATCH = "member_root_mismatch"
    OCCURRENCE_ROOT_MISMATCH = "occurrence_root_mismatch"
    LATER_AMENDMENT_RETROJECTION = "later_amendment_retrojection"
    PROVED_ABSENCE_WITHOUT_RULE = "proved_absence_without_rule"
    FULL_WORK_GAP_NOT_WITHHELD = "full_work_gap_not_withheld"
    UNEXPLAINED_DELTA_HIDDEN = "unexplained_delta_hidden"
    DUPLICATE_COLLAPSE_WITHOUT_PROOF = "duplicate_collapse_without_proof"
    FULL_WORK_CLAIM_OVERCLAIM = "full_work_claim_overclaim"
    OUTCOME_INCONSISTENT = "outcome_inconsistent"
    EMPTY_PREDECESSOR_MANUFACTURED = "empty_predecessor_manufactured"
    INSERT_OR_WRITE_RECEIPT_MANUFACTURED = "insert_or_write_receipt_manufactured"
    TOPOLOGY_BSS_CONTENT_MISMATCH = "topology_bss_content_mismatch"
    TOPOLOGY_PROFILE_MISMATCH = "topology_profile_mismatch"
    TOPOLOGY_CHECK_VIOLATION = "topology_check_violation"
    SYNTAX_BINDING_MISMATCH = "syntax_binding_mismatch"
    STRUCTURAL_TOTALITY_BROKEN = "structural_totality_broken"
    STRUCTURAL_TERMINAL_FORBIDDEN = "structural_terminal_forbidden"
    STRUCTURAL_ROOT_MISMATCH = "structural_root_mismatch"
    STRUCTURAL_COUNT_MISMATCH = "structural_count_mismatch"
    ROLE_PROVISION_MULTIPLICITY = "role_provision_multiplicity"
    INTERPRETATION_OBSERVATION_VIOLATION = "interpretation_observation_violation"
    INTERPRETATION_MEMBER_PLANE_CROSSING = "interpretation_member_plane_crossing"
    PLAIN_SECTION_CONTENT_VIOLATION = "plain_section_content_violation"
    BOUNDED_CONTENT_BANK_VIOLATION = "bounded_content_bank_violation"
    BOUNDED_CONTENT_BANK_PLANE_CROSSING = "bounded_content_bank_plane_crossing"


# Consumer evidence may retain nominal upstream topology violations.
type EnactmentGenesisCheckFinding = (
    EnactmentGenesisCheckViolation
    | ExactSourceTopologyCheckViolation
    | InterpretationObservationCheckViolation
    | PlainSectionContentCheckViolation
)


def _dedupe_check_findings(
    findings: list[EnactmentGenesisCheckFinding],
) -> tuple[EnactmentGenesisCheckFinding, ...]:
    """Drop duplicate findings while preserving nominal enum owner identity.

    Distinct ``StrEnum`` owners can share equal string values and hashes (for
    example both expose ``REQUEST_ROOT_MISMATCH``). Ordinary
    ``dict.fromkeys`` collapses those members by value equality and erases
    one owner. Key by ``(type(member), member)`` so both survive.
    """
    deduped: dict[tuple[type, object], EnactmentGenesisCheckFinding] = {}
    for finding in findings:
        key = (type(finding), finding)
        if key not in deduped:
            deduped[key] = finding
    return tuple(deduped.values())


_ENACTMENT_GENESIS_CHECK_SEAL = object()


@dataclass(frozen=True, slots=True)
class EnactmentGenesisCheckResult:
    """Independent genesis-check findings bound to one checked subject.

    Minted only by this module's genesis check. A later step of the same
    computation may consume it through ``enactment_genesis_check_violations_for``,
    which refuses a result checked over any other request or computation
    object. Non-granting evidence; an empty ``violations`` tuple is not a permit.

    This evidence belongs to the exact objects checked in this process;
    copying or serialization requires recomputing the checker instead.
    """

    request: FinlandEnactmentGenesisRequest = field(compare=False, repr=False)
    computation: FinlandEnactmentGenesisComputation = field(compare=False, repr=False)
    request_root: str
    claim_root: str
    violations: tuple[EnactmentGenesisCheckFinding, ...]
    _seal: InitVar[object]

    def __post_init__(self, _seal: object) -> None:
        if _seal is not _ENACTMENT_GENESIS_CHECK_SEAL:
            raise TypeError(
                "EnactmentGenesisCheckResult is minted only by the enactment-genesis checker"
            )

    def __bool__(self) -> bool:
        raise TypeError(
            "EnactmentGenesisCheckResult has no truth value; read .violations"
        )

    def __copy__(self) -> Never:
        raise TypeError(
            "EnactmentGenesisCheckResult cannot be copied or serialized; "
            "recompute the checker"
        )

    def __deepcopy__(self, memo: dict[int, object]) -> Never:
        self.__copy__()

    def __reduce__(self) -> Never:
        self.__copy__()

    def __reduce_ex__(self, protocol: SupportsIndex, /) -> Never:
        self.__copy__()


def enactment_genesis_check_violations_for(
    result: EnactmentGenesisCheckResult,
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandEnactmentGenesisComputation,
) -> tuple[EnactmentGenesisCheckFinding, ...]:
    """Return ``result.violations`` only when it checked exactly this subject.

    The result must be the checker-minted carrier for this request object and
    this computation object, with the roots they held when checked. Anything
    else raises: a step never consumes a check of another subject.
    """
    if (
        type(result) is not EnactmentGenesisCheckResult
        or result.request is not request
        or result.computation is not computation
        or result.request_root != request.request_root
        or result.claim_root != computation.claim_root
    ):
        raise ValueError(
            "enactment-genesis check result is not bound to this computation"
        )
    return result.violations


def _recompute_topology_check(
    request: FinlandEnactmentGenesisRequest,
) -> ExactSourceTopologyCheckResult:
    topology = request.exact_source_topology
    return check_finland_exact_source_topology(topology.request, topology)


def check_finland_base_elaboration(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseElaborationComputation,
) -> tuple[EnactmentGenesisCheckFinding, ...]:
    """Return independent violations for elaboration against ``request``.

    Recomputes the embedded topology check; a caller never supplies it.
    """
    return _check_base_elaboration_given_topology_check(
        request, computation, _recompute_topology_check(request)
    )


def _check_base_elaboration_given_topology_check(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseElaborationComputation,
    topology_check_result: ExactSourceTopologyCheckResult,
) -> tuple[EnactmentGenesisCheckFinding, ...]:
    """Elaboration check consuming the topology check of this same computation.

    ``topology_check_result`` must have checked exactly
    ``request.exact_source_topology``; any other result raises.
    """
    if (
        type(request) is not FinlandEnactmentGenesisRequest
        or type(computation) is not FinlandBaseElaborationComputation
    ):
        raise TypeError("base-elaboration check requires exact immutable subjects")
    violations: list[EnactmentGenesisCheckFinding] = []
    account = computation.account
    bss = request.base_source_set

    violations.extend(_check_request_binding(request, computation.request))
    violations.extend(_check_topology_bss_content_correspondence(request))
    violations.extend(_check_topology_independent(request, topology_check_result))
    violations.extend(_check_syntax_bindings(request))
    violations.extend(
        _check_structural_terminal_ledger(
            request=request,
            structural_rows=account.structural_occurrence_rows,
            account=account,
        )
    )
    interpretation_violations = check_interpretation_observation(
        request, account.interpretation_observation
    )
    violations.extend(interpretation_violations)
    if interpretation_violations:
        violations.append(
            EnactmentGenesisCheckViolation.INTERPRETATION_OBSERVATION_VIOLATION
        )
    content_violations = check_plain_direct_section_content(
        request,
        account.plain_section_content,
        structural_occurrence_rows=account.structural_occurrence_rows,
    )
    violations.extend(content_violations)
    if content_violations:
        violations.append(
            EnactmentGenesisCheckViolation.PLAIN_SECTION_CONTENT_VIOLATION
        )

    emitted = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
    )
    collapsed = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.COLLAPSED_INTO_LEGAL_OCCURRENCE
    )
    evidence_only = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
    )
    publication_only = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE
    )
    proved_absence = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
    )
    source_gap = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
    )
    unsupported = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
    )
    rejected = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.REJECTED_SOURCE_OCCURRENCE
    )
    unavailable = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
    )
    contradicted = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
    )
    total = (
        emitted
        + collapsed
        + evidence_only
        + publication_only
        + proved_absence
        + source_gap
        + unsupported
        + rejected
        + unavailable
        + contradicted
    )
    if total != account.declared_occurrence_count:
        violations.append(
            EnactmentGenesisCheckViolation.OCCURRENCE_CONSERVATION_BROKEN
        )
    if (
        account.emitted_legal_count != emitted
        or account.collapsed_count != collapsed
        or account.evidence_only_count != evidence_only
        or account.publication_only_count != publication_only
        or account.proved_absence_count != proved_absence
        or account.source_gap_count != source_gap
        or account.unsupported_count != unsupported
        or account.rejected_count != rejected
        or account.unavailable_count != unavailable
        or account.contradicted_count != contradicted
        or account.declared_occurrence_count != len(account.source_occurrence_rows)
    ):
        violations.append(EnactmentGenesisCheckViolation.COUNT_FIELD_MISMATCH)

    for row in account.source_occurrence_rows:
        recomputed = occurrence_root_for(
            occurrence_id=row.occurrence_id,
            role=row.role,
            compartment=row.compartment,
            content_digest=row.content_digest,
            revision_id=row.revision_id,
            selected_use_root=row.selected_use_root,
            terminal=row.terminal,
            collapse_rule_id=row.collapse_rule_id,
        )
        if row.occurrence_root != recomputed:
            violations.append(
                EnactmentGenesisCheckViolation.OCCURRENCE_ROOT_MISMATCH
            )
        if (
            row.terminal is SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
            and not request.exact_negative_absence_rule_ids
        ):
            violations.append(
                EnactmentGenesisCheckViolation.PROVED_ABSENCE_WITHOUT_RULE
            )
        if (
            row.terminal is SourceOccurrenceTerminal.COLLAPSED_INTO_LEGAL_OCCURRENCE
            and (
                row.collapse_rule_id is None
                or row.collapse_rule_id not in request.allow_collapse_rule_ids
            )
        ):
            violations.append(
                EnactmentGenesisCheckViolation.DUPLICATE_COLLAPSE_WITHOUT_PROOF
            )

    # Selected-read → occurrence payload, and the complete role-occurrence
    # population derived from frozen role rows + compartment facts. A subset
    # that is internally consistent is still a violation.
    violations.extend(
        _check_selected_read_payload_correspondence(
            request=request,
            source_occurrence_rows=account.source_occurrence_rows,
        )
    )
    violations.extend(
        _check_role_occurrence_population(
            request=request,
            source_occurrence_rows=account.source_occurrence_rows,
        )
    )

    # Exact correspondence: legal-content contribution rows ↔ emitted legal
    # occurrences grouped by compartment (source-to-contribution totality).
    violations.extend(
        _check_legal_content_contribution_conservation(
            source_occurrence_rows=account.source_occurrence_rows,
            legal_content_rows=account.legal_content_rows,
        )
    )

    recomputed_account = elaboration_account_root_for(
        source_occurrence_rows=account.source_occurrence_rows,
        structural_occurrence_rows=account.structural_occurrence_rows,
        legal_content_rows=account.legal_content_rows,
        interpretation_observation=account.interpretation_observation,
        plain_section_content=account.plain_section_content,
        frontier_terminal=account.frontier_terminal,
        declared_occurrence_count=account.declared_occurrence_count,
        declared_structural_count=account.declared_structural_count,
        emitted_legal_count=account.emitted_legal_count,
        collapsed_count=account.collapsed_count,
        evidence_only_count=account.evidence_only_count,
        publication_only_count=account.publication_only_count,
        proved_absence_count=account.proved_absence_count,
        source_gap_count=account.source_gap_count,
        unsupported_count=account.unsupported_count,
        rejected_count=account.rejected_count,
        unavailable_count=account.unavailable_count,
        contradicted_count=account.contradicted_count,
        structural_unsupported_count=account.structural_unsupported_count,
        structural_evidence_only_count=account.structural_evidence_only_count,
        structural_unavailable_count=account.structural_unavailable_count,
        structural_source_gap_count=account.structural_source_gap_count,
        structural_other_count=account.structural_other_count,
        topology_account_root=account.topology_account_root,
        topology_computation_root=account.topology_computation_root,
        topology_root=account.topology_root,
    )
    if account.account_root != recomputed_account:
        violations.append(
            EnactmentGenesisCheckViolation.ELABORATION_ACCOUNT_ROOT_MISMATCH
        )

    if (
        source_gap > 0
        and request.claimed_scope is BaseSourceSetClaimedScope.FULL_WORK
        and computation.outcome is EnactmentGenesisOutcome.PRODUCED
    ):
        violations.append(EnactmentGenesisCheckViolation.FULL_WORK_GAP_NOT_WITHHELD)

    if bss.outcome is not BaseSourceSetOutcome.PRODUCED and (
        computation.outcome is EnactmentGenesisOutcome.PRODUCED
    ):
        violations.append(EnactmentGenesisCheckViolation.BSS_NOT_PRODUCED_FORGED)
        violations.append(EnactmentGenesisCheckViolation.OUTCOME_INCONSISTENT)

    if computation.outcome is EnactmentGenesisOutcome.PRODUCED:
        if computation.elaboration_root is None:
            violations.append(
                EnactmentGenesisCheckViolation.ELABORATION_ROOT_MISMATCH
            )
        else:
            expected = elaboration_root_for(
                request_root=request.request_root,
                account_root=account.account_root,
                outcome=computation.outcome,
            )
            if computation.elaboration_root != expected:
                violations.append(
                    EnactmentGenesisCheckViolation.ELABORATION_ROOT_MISMATCH
                )
    elif computation.elaboration_root is not None:
        violations.append(EnactmentGenesisCheckViolation.ELABORATION_ROOT_MISMATCH)

    expected_claim = elaboration_claim_root_for(
        request_root=request.request_root,
        outcome=computation.outcome,
        account_root=account.account_root,
        elaboration_root=computation.elaboration_root,
    )
    if computation.claim_root != expected_claim:
        violations.append(
            EnactmentGenesisCheckViolation.ELABORATION_CLAIM_ROOT_MISMATCH
        )

    return _dedupe_check_findings(violations)


def check_finland_enactment_genesis(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandEnactmentGenesisComputation,
) -> tuple[EnactmentGenesisCheckFinding, ...]:
    """Return independent violations for genesis programme against ``request``.

    Recomputes the embedded topology check; a caller never supplies it.
    """
    return _check_enactment_genesis_given_topology_check(
        request, computation, _recompute_topology_check(request)
    ).violations


def _check_enactment_genesis_given_topology_check(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandEnactmentGenesisComputation,
    topology_check_result: ExactSourceTopologyCheckResult,
) -> EnactmentGenesisCheckResult:
    """Genesis check consuming the topology check of this same computation.

    ``topology_check_result`` must have checked exactly
    ``request.exact_source_topology``; any other result raises. Returns the
    result bound to ``request`` and ``computation``.
    """
    if (
        type(request) is not FinlandEnactmentGenesisRequest
        or type(computation) is not FinlandEnactmentGenesisComputation
    ):
        raise TypeError("enactment-genesis check requires exact immutable subjects")
    violations: list[EnactmentGenesisCheckFinding] = []
    violations.extend(
        _check_base_elaboration_given_topology_check(
            request, computation.elaboration, topology_check_result
        )
    )
    account = computation.account
    bss = request.base_source_set

    violations.extend(_check_request_binding(request, computation.request))

    # Interpretation candidates must not cross into genesis members / LegalAddress.
    interpretation = computation.elaboration.account.interpretation_observation
    if any(member.member_id.startswith("interp:") for member in account.members):
        violations.append(
            EnactmentGenesisCheckViolation.INTERPRETATION_MEMBER_PLANE_CROSSING
        )
    if any(
        member.occurrence_id == candidate.source_occurrence_id
        for member in account.members
        for candidate in interpretation.section_candidates
    ):
        # Role occurrence ids are role:use-root; structural section ids differ.
        # Equality would mean a forged structural→member promotion.
        violations.append(
            EnactmentGenesisCheckViolation.INTERPRETATION_MEMBER_PLANE_CROSSING
        )

    # §6.2: carriers must not manufacture empty predecessors / Insert / WriteReceipts.
    for field_name in (
        "empty_predecessor",
        "insert_operations",
        "write_receipts",
        "amendment_identifiers",
        "mutation_admissions",
    ):
        if hasattr(computation, field_name) or hasattr(account, field_name):
            if field_name == "empty_predecessor":
                violations.append(
                    EnactmentGenesisCheckViolation.EMPTY_PREDECESSOR_MANUFACTURED
                )
            else:
                violations.append(
                    EnactmentGenesisCheckViolation.INSERT_OR_WRITE_RECEIPT_MANUFACTURED
                )

    compiled = sum(
        1
        for row in account.members
        if row.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
    )
    if compiled + account.nonpositive_member_count != account.declared_member_count:
        violations.append(EnactmentGenesisCheckViolation.MEMBER_CONSERVATION_BROKEN)
    if (
        account.compiled_member_count != compiled
        or account.declared_member_count != len(account.members)
        or account.unexplained_delta_count
        != sum(
            1
            for row in account.predecessor_deltas
            if row.delta_class is PredecessorDeltaClass.UNEXPLAINED
        )
    ):
        violations.append(EnactmentGenesisCheckViolation.COUNT_FIELD_MISMATCH)

    later_digests = set(bss.request.later_amendment_digests)
    for member in account.members:
        recomputed = member_root_for(
            member_id=member.member_id,
            occurrence_id=member.occurrence_id,
            role=member.role,
            compartment=member.compartment,
            content_digest=member.content_digest,
            revision_id=member.revision_id,
            selected_use_root=member.selected_use_root,
            terminal=member.terminal,
            render_equality_key=member.render_equality_key,
        )
        if member.member_root != recomputed:
            violations.append(EnactmentGenesisCheckViolation.MEMBER_ROOT_MISMATCH)
        if member.content_digest in later_digests and (
            member.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
            or computation.outcome is EnactmentGenesisOutcome.PRODUCED
        ):
            violations.append(
                EnactmentGenesisCheckViolation.LATER_AMENDMENT_RETROJECTION
            )

    # Multiplicity: emitted legal occurrences that share a render key must each
    # retain a distinct compiled member unless an allowed collapse rule exists.
    emitted_occ_ids = {
        row.occurrence_id
        for row in computation.elaboration.account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
    }
    compiled_members = tuple(
        member
        for member in account.members
        if member.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
    )
    compiled_from_emitted = {member.occurrence_id for member in compiled_members}
    if (
        emitted_occ_ids
        and not request.allow_collapse_rule_ids
        and not emitted_occ_ids.issubset(compiled_from_emitted)
        and computation.outcome is EnactmentGenesisOutcome.PRODUCED
    ):
        violations.append(
            EnactmentGenesisCheckViolation.DUPLICATE_COLLAPSE_WITHOUT_PROOF
        )

    # Elaboration → programme dependency: Produced members must be exactly the
    # contribution-covered occurrence set (empty contributions with members fail).
    contribution_occurrence_ids = {
        occurrence_id
        for row in computation.elaboration.account.legal_content_rows
        for occurrence_id in row.contributor_occurrence_ids
    }
    if (
        computation.outcome is EnactmentGenesisOutcome.PRODUCED
        and contribution_occurrence_ids != compiled_from_emitted
    ):
        violations.append(
            EnactmentGenesisCheckViolation.ELABORATION_PROGRAMME_DEPENDENCY_BROKEN
        )

    # Exact member population / cardinality under default one-to-one
    # source→member relation — set equality alone does not reject duplicates.
    violations.extend(
        _check_member_population_cardinality(
            request=request,
            outcome=computation.outcome,
            compiled_members=compiled_members,
            contribution_occurrence_ids=contribution_occurrence_ids,
        )
    )

    # Total crosswalk: validate every declared edge before any source-key
    # collapse. Last-wins indexing and occurrence-only iteration both hide
    # duplicate-source and orphan-source rows (§4.3 multiplicity/totality).
    violations.extend(
        _check_source_to_genesis_crosswalk(
            outcome=computation.outcome,
            source_occurrence_rows=(
                computation.elaboration.account.source_occurrence_rows
            ),
            members=account.members,
            compiled_members=compiled_members,
            crosswalk=account.crosswalk,
        )
    )

    # Independently reclassify from frozen request + members — do not trust
    # computation-supplied delta_class labels (hide-unexplained hostile).
    recomputed_deltas = classify_predecessor_deltas(request, account.members)
    unexplained = sum(
        1
        for row in recomputed_deltas
        if row.delta_class is PredecessorDeltaClass.UNEXPLAINED
    )
    if unexplained > 0 and computation.outcome is EnactmentGenesisOutcome.PRODUCED:
        violations.append(EnactmentGenesisCheckViolation.UNEXPLAINED_DELTA_HIDDEN)
    if account.unexplained_delta_count != unexplained:
        violations.append(EnactmentGenesisCheckViolation.UNEXPLAINED_DELTA_HIDDEN)
    if len(recomputed_deltas) != len(account.predecessor_deltas):
        violations.append(EnactmentGenesisCheckViolation.UNEXPLAINED_DELTA_HIDDEN)
    else:
        for left, right in zip(recomputed_deltas, account.predecessor_deltas, strict=True):
            if (
                left.delta_class is not right.delta_class
                or left.fingerprint != right.fingerprint
                or left.observation_id != right.observation_id
            ):
                violations.append(
                    EnactmentGenesisCheckViolation.UNEXPLAINED_DELTA_HIDDEN
                )
                break

    if bss.outcome is not BaseSourceSetOutcome.PRODUCED and (
        computation.outcome is EnactmentGenesisOutcome.PRODUCED
    ):
        violations.append(EnactmentGenesisCheckViolation.BSS_NOT_PRODUCED_FORGED)

    if (
        account.frontier_terminal is not EnactmentGenesisFrontierTerminal.NONE
        and computation.outcome is EnactmentGenesisOutcome.PRODUCED
    ):
        violations.append(EnactmentGenesisCheckViolation.OUTCOME_INCONSISTENT)

    if account.full_work_claim not in {
        EnactmentGenesisFullWorkClaim.NOT_CLAIMED,
        EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER,
        EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY,
    }:
        violations.append(EnactmentGenesisCheckViolation.FULL_WORK_CLAIM_OVERCLAIM)
    if (
        computation.outcome is EnactmentGenesisOutcome.PRODUCED
        and account.full_work_claim
        is not EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    ):
        # Positive programme observation must stay OBSERVATION_ONLY — never a
        # CHECKED_ORIGIN mint disguised as NOT_CLAIMED clearance.
        if account.full_work_claim is EnactmentGenesisFullWorkClaim.NOT_CLAIMED:
            pass  # allowed alternate observation nonclaim
        elif (
            account.full_work_claim
            is EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
        ):
            violations.append(
                EnactmentGenesisCheckViolation.FULL_WORK_CLAIM_OVERCLAIM
            )

    recomputed_account = genesis_account_root_for(
        members=account.members,
        crosswalk=account.crosswalk,
        predecessor_deltas=account.predecessor_deltas,
        frontier_terminal=account.frontier_terminal,
        full_work_claim=account.full_work_claim,
        declared_member_count=account.declared_member_count,
        compiled_member_count=account.compiled_member_count,
        nonpositive_member_count=account.nonpositive_member_count,
        unexplained_delta_count=account.unexplained_delta_count,
    )
    if account.account_root != recomputed_account:
        violations.append(
            EnactmentGenesisCheckViolation.GENESIS_ACCOUNT_ROOT_MISMATCH
        )

    plain_content = computation.elaboration.account.plain_section_content
    if computation.outcome is EnactmentGenesisOutcome.PRODUCED:
        expected_membership = admit_original_content_membership(
            request,
            plain_content,
        )
    else:
        expected_membership = None
    if (
        computation.original_content_membership != expected_membership
        or not membership_structure_holds(
            request,
            plain_content,
            computation.original_content_membership,
        )
    ):
        violations.append(
            EnactmentGenesisCheckViolation.ORIGINAL_CONTENT_MEMBERSHIP_MISMATCH
        )
    population_root = (
        None
        if expected_membership is None
        else expected_membership.population_root
    )
    if computation.outcome is EnactmentGenesisOutcome.PRODUCED:
        if computation.programme_root is None:
            violations.append(EnactmentGenesisCheckViolation.PROGRAMME_ROOT_ABSENT)
        else:
            expected = programme_root_for(
                request_root=request.request_root,
                account_root=account.account_root,
                outcome=computation.outcome,
                member_roots=tuple(
                    row.member_root
                    for row in account.members
                    if row.terminal
                    is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
                ),
                bss_source_set_root=request.bound_bss_source_set_root,
                bss_claim_root=request.bound_bss_claim_root,
                interpretation_observation_root=(
                    computation.elaboration.account.interpretation_observation.observation_root
                ),
                bounded_content_bank_root=(
                    computation.bounded_plain_section_content_bank.bank_root
                ),
                full_original_content_population_root=population_root,
            )
            if computation.programme_root != expected:
                violations.append(
                    EnactmentGenesisCheckViolation.PROGRAMME_ROOT_MISMATCH
                )
    elif computation.programme_root is not None:
        violations.append(EnactmentGenesisCheckViolation.PROGRAMME_ROOT_UNEXPECTED)

    bank_violations = check_bounded_plain_section_content_bank(
        request,
        computation.elaboration.account.plain_section_content,
        computation.bounded_plain_section_content_bank,
        structural_occurrence_rows=(
            computation.elaboration.account.structural_occurrence_rows
        ),
    )
    violations.extend(bank_violations)
    if bank_violations:
        violations.append(
            EnactmentGenesisCheckViolation.BOUNDED_CONTENT_BANK_VIOLATION
        )
    if any(
        member.member_id.startswith("plain_section:")
        for member in account.members
    ):
        violations.append(
            EnactmentGenesisCheckViolation.BOUNDED_CONTENT_BANK_PLANE_CROSSING
        )

    expected_claim = genesis_claim_root_for(
        request_root=request.request_root,
        outcome=computation.outcome,
        account_root=account.account_root,
        programme_root=computation.programme_root,
        interpretation_observation_root=(
            computation.elaboration.account.interpretation_observation.observation_root
        ),
        bounded_content_bank_root=(
            computation.bounded_plain_section_content_bank.bank_root
        ),
        full_work_claim=account.full_work_claim,
        full_original_content_population_root=population_root,
    )
    if computation.claim_root != expected_claim:
        violations.append(EnactmentGenesisCheckViolation.CLAIM_ROOT_MISMATCH)

    return EnactmentGenesisCheckResult(
        request=request,
        computation=computation,
        request_root=request.request_root,
        claim_root=computation.claim_root,
        violations=_dedupe_check_findings(violations),
        _seal=_ENACTMENT_GENESIS_CHECK_SEAL,
    )


def _check_request_binding(
    request: FinlandEnactmentGenesisRequest,
    bound_request: FinlandEnactmentGenesisRequest,
) -> list[EnactmentGenesisCheckFinding]:
    """Require full embedded-request correspondence to the fixed external request.

    Root-string equality alone is insufficient: topology computation/request and
    complete revision syntax bindings must match the receiver-supplied request.
    """
    violations: list[EnactmentGenesisCheckFinding] = []
    if bound_request != request:
        violations.append(EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH)

    bss = request.base_source_set
    topology = request.exact_source_topology
    topology_request = topology.request
    recomputed = enactment_genesis_request_root(
        profile_id=request.profile_id,
        tip_pin=request.tip_pin,
        work_id=request.work_id,
        claimed_scope=request.claimed_scope,
        source_horizon=request.source_horizon,
        bss_claim_root=request.bound_bss_claim_root,
        bss_account_root=request.bound_bss_account_root,
        bss_source_set_root=request.bound_bss_source_set_root,
        bss_outcome=bss.outcome,
        topology_request_root=request.bound_topology_request_root,
        topology_account_root=request.bound_topology_account_root,
        topology_computation_root=request.bound_topology_computation_root,
        topology_root=request.bound_topology_root,
        topology_outcome=str(topology.outcome),
        topology_profile_id=topology_request.profile_id,
        parser_freeze_policy_id=topology_request.parser_freeze_policy_id,
        revision_syntax_bindings=request.revision_syntax_bindings,
        predecessor_observations=request.predecessor_observations,
        exact_negative_absence_rule_ids=request.exact_negative_absence_rule_ids,
        allow_collapse_rule_ids=request.allow_collapse_rule_ids,
        interpretation_observation_policy_id=(
            request.interpretation_observation_policy_id
        ),
        plain_direct_section_content_profile_id=(
            request.plain_direct_section_content_profile_id
        ),
    )
    if request.request_root != recomputed:
        violations.append(EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH)

    # Independently recompute the embedded request root from its own fields.
    bound_topology = bound_request.exact_source_topology
    bound_recomputed = enactment_genesis_request_root(
        profile_id=bound_request.profile_id,
        tip_pin=bound_request.tip_pin,
        work_id=bound_request.work_id,
        claimed_scope=bound_request.claimed_scope,
        source_horizon=bound_request.source_horizon,
        bss_claim_root=bound_request.bound_bss_claim_root,
        bss_account_root=bound_request.bound_bss_account_root,
        bss_source_set_root=bound_request.bound_bss_source_set_root,
        bss_outcome=bound_request.base_source_set.outcome,
        topology_request_root=bound_request.bound_topology_request_root,
        topology_account_root=bound_request.bound_topology_account_root,
        topology_computation_root=bound_request.bound_topology_computation_root,
        topology_root=bound_request.bound_topology_root,
        topology_outcome=str(bound_topology.outcome),
        topology_profile_id=bound_topology.request.profile_id,
        parser_freeze_policy_id=bound_topology.request.parser_freeze_policy_id,
        revision_syntax_bindings=bound_request.revision_syntax_bindings,
        predecessor_observations=bound_request.predecessor_observations,
        exact_negative_absence_rule_ids=(
            bound_request.exact_negative_absence_rule_ids
        ),
        allow_collapse_rule_ids=bound_request.allow_collapse_rule_ids,
        interpretation_observation_policy_id=(
            bound_request.interpretation_observation_policy_id
        ),
        plain_direct_section_content_profile_id=(
            bound_request.plain_direct_section_content_profile_id
        ),
    )
    if bound_request.request_root != bound_recomputed:
        violations.append(EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH)

    if (
        request.bound_bss_account_root != bss.account.account_root
        or request.bound_bss_claim_root != bss.claim_root
        or request.bound_bss_source_set_root != bss.source_set_root
        or request.work_id != bss.request.work_id
        or request.bound_topology_request_root != topology_request.request_root
        or request.bound_topology_account_root != topology.account.account_root
        or request.bound_topology_computation_root != topology.computation_root
        or request.bound_topology_root != topology.topology_root
    ):
        violations.append(EnactmentGenesisCheckViolation.BSS_BINDING_MISMATCH)
    return violations


def _check_topology_bss_content_correspondence(
    request: FinlandEnactmentGenesisRequest,
) -> list[EnactmentGenesisCheckViolation]:
    """Reject topology whose BSS premise is not the genesis BSS content.

    Opaque BSS root-label equality alone is insufficient: selected-use records,
    selected-use-root membership/multiplicity, and read bindings must match.
    """
    violations: list[EnactmentGenesisCheckViolation] = []
    bss = request.base_source_set
    topology_request = request.exact_source_topology.request

    if (
        topology_request.profile_id != SUPPORTED_TOPOLOGY_PROFILE_ID
        or topology_request.parser_freeze_policy_id
        != SUPPORTED_PARSER_FREEZE_POLICY_ID
        or topology_request.tip_pin != request.tip_pin
    ):
        violations.append(EnactmentGenesisCheckViolation.TOPOLOGY_PROFILE_MISMATCH)

    if (
        topology_request.work_id != request.work_id
        or topology_request.work_id != bss.request.work_id
        or topology_request.bss_request_root != bss.request.request_root
        or topology_request.bss_account_root != bss.account.account_root
        or topology_request.bss_claim_root != bss.claim_root
        or topology_request.bss_source_set_root != bss.source_set_root
        or topology_request.bss_outcome is not bss.outcome
        or topology_request.selected_uses != bss.request.selected_uses
        or topology_request.selected_use_roots
        != tuple(use.selected_use_root for use in bss.request.selected_uses)
        or topology_request.read_bindings != bss.request.read_bindings
    ):
        violations.append(
            EnactmentGenesisCheckViolation.TOPOLOGY_BSS_CONTENT_MISMATCH
        )
    return violations


def _check_topology_independent(
    request: FinlandEnactmentGenesisRequest,
    topology_check_result: ExactSourceTopologyCheckResult,
) -> list[EnactmentGenesisCheckFinding]:
    """Compose the independent source-topology checker; preserve violations.

    Retains the nominal ``ExactSourceTopologyCheckViolation`` tuple as typed
    consumer evidence. A generic ``TOPOLOGY_CHECK_VIOLATION`` summary may
    accompany it but must not replace it.
    """
    topology_violations = exact_source_topology_check_violations_for(
        topology_check_result, request.exact_source_topology
    )
    if not topology_violations:
        return []
    return [
        EnactmentGenesisCheckViolation.TOPOLOGY_CHECK_VIOLATION,
        *topology_violations,
    ]


def _check_syntax_bindings(
    request: FinlandEnactmentGenesisRequest,
) -> list[EnactmentGenesisCheckFinding]:
    """Re-admit owned bytes and require complete frozen syntax/admission equality.

    Compares nominal admission and frozen syntax (document element, descendants,
    leading/trailing units, unit count, full admission) against canonical
    byte-bound re-admission products; enforces ``syntax`` vs ``admission.syntax``
    consistency; validates commitments. Labels/roots alone are insufficient.
    """
    violations: list[EnactmentGenesisCheckFinding] = []
    expected = admit_revision_syntax_bindings(request.exact_source_topology.request)
    carried = request.revision_syntax_bindings
    if len(carried) != len(expected):
        violations.append(EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH)
        return violations
    expected_by_rev = {row.revision_id: row for row in expected}
    for row in carried:
        peer = expected_by_rev.get(row.revision_id)
        if peer is None:
            violations.append(EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH)
            continue
        if (
            row.owned_bytes_digest != peer.owned_bytes_digest
            or row.parser_freeze_policy_id != peer.parser_freeze_policy_id
            or row.admission != peer.admission
            or row.syntax != peer.syntax
            or row.binding_root != peer.binding_root
        ):
            violations.append(EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH)
            continue
        # Carried syntax and admission.syntax must agree with each other.
        if row.syntax != row.admission.syntax:
            violations.append(EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH)
            continue
        # Validate commitments from carried frozen content (not labels alone).
        admission_syntax_root = (
            None if row.admission.syntax is None else row.admission.syntax.syntax_root
        )
        recomputed_admission_root = admission_root_for(
            kind=row.admission.kind,
            owned_bytes_digest=row.admission.owned_bytes_digest,
            parser_freeze_policy_id=row.admission.parser_freeze_policy_id,
            syntax_root=admission_syntax_root,
            doctype_witness=row.admission.doctype_witness,
            diagnostic=row.admission.diagnostic,
        )
        if row.admission.admission_root != recomputed_admission_root:
            violations.append(EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH)
            continue
        if row.syntax is not None:
            recomputed_syntax_root = syntax_root_for(
                owned_bytes_digest=row.syntax.owned_bytes_digest,
                parser_freeze_policy_id=row.syntax.parser_freeze_policy_id,
                document_element=row.syntax.document_element,
                leading_units=row.syntax.leading_units,
                trailing_units=row.syntax.trailing_units,
                doctype_string=row.syntax.doctype_string,
                unit_count=row.syntax.unit_count,
            )
            if row.syntax.syntax_root != recomputed_syntax_root:
                violations.append(
                    EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH
                )
                continue
        recomputed_binding_root = revision_syntax_binding_root_for(
            revision_id=row.revision_id,
            owned_bytes_digest=row.owned_bytes_digest,
            parser_freeze_policy_id=row.parser_freeze_policy_id,
            admission_root=row.admission.admission_root,
            syntax_root=None if row.syntax is None else row.syntax.syntax_root,
        )
        if row.binding_root != recomputed_binding_root:
            violations.append(EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH)

    # Bind syntax roots to matching produced attempts when both sides admit.
    attempt_by_rev = {
        attempt.revision_id: attempt
        for attempt in request.exact_source_topology.account.attempts
    }
    for row in carried:
        attempt = attempt_by_rev.get(row.revision_id)
        if attempt is None:
            continue
        if row.syntax is not None and attempt.syntax_root is not None:
            if row.syntax.syntax_root != attempt.syntax_root:
                violations.append(
                    EnactmentGenesisCheckViolation.SYNTAX_BINDING_MISMATCH
                )
    return violations


def check_structural_occurrence_rows_against_topology(
    *,
    request: FinlandEnactmentGenesisRequest,
    structural_rows: tuple[StructuralSourceOccurrenceRow, ...],
) -> tuple[EnactmentGenesisCheckViolation, ...]:
    """Validate structural rows against exact request/topology population.

    Single owner for population, multiplicity, allowed terminals/rules, and
    terminal roots. Used by the public elaboration ledger and by the immediate
    plain-section bank receiver before a positive bank.
    """
    violations: list[EnactmentGenesisCheckViolation] = []
    expected_keys: dict[tuple[str, str], FinlandSourceStructuralOccurrence] = {}
    for attempt in request.exact_source_topology.account.attempts:
        for occurrence in attempt.occurrences:
            expected_keys[(occurrence.revision_id, occurrence.occurrence_id)] = (
                occurrence
            )

    seen: set[tuple[str, str]] = set()
    for row in structural_rows:
        key = (row.revision_id, row.occurrence_id)
        if key in seen:
            violations.append(
                EnactmentGenesisCheckViolation.STRUCTURAL_TOTALITY_BROKEN
            )
        seen.add(key)
        occurrence = expected_keys.get(key)
        if occurrence is None:
            violations.append(
                EnactmentGenesisCheckViolation.STRUCTURAL_TOTALITY_BROKEN
            )
            continue
        matched: FinlandSourceStructuralOccurrence = occurrence
        source_leaf = occurrence_leaf(matched)
        if (
            row.parent_occurrence_id != matched.parent_occurrence_id
            or row.channel is not matched.channel
            or row.region is not matched.region
            or row.source_occurrence_leaf != source_leaf
        ):
            violations.append(
                EnactmentGenesisCheckViolation.STRUCTURAL_TOTALITY_BROKEN
            )

        # Observation structural dispositions forbid Emitted / Collapsed /
        # ProvedAbsence terminals on the structural ledger.
        forbidden = {
            SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE,
            SourceOccurrenceTerminal.COLLAPSED_INTO_LEGAL_OCCURRENCE,
            SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE,
        }
        if row.terminal in forbidden:
            violations.append(
                EnactmentGenesisCheckViolation.STRUCTURAL_TERMINAL_FORBIDDEN
            )

        if matched.channel is SourcePopulationChannel.IN_POPULATION:
            if (
                row.terminal
                is not SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
                or row.disposition_rule_id
                != StructuralDispositionRuleId.UNRESOLVED_LEGAL_INTERPRETATION.value
            ):
                violations.append(
                    EnactmentGenesisCheckViolation.STRUCTURAL_TERMINAL_FORBIDDEN
                )
        elif matched.channel is SourcePopulationChannel.OUT_OF_POPULATION:
            if (
                row.terminal
                is not SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
                or row.disposition_rule_id
                != StructuralDispositionRuleId.RETAINED_OUT_OF_POPULATION_OBSERVATION.value
            ):
                violations.append(
                    EnactmentGenesisCheckViolation.STRUCTURAL_TERMINAL_FORBIDDEN
                )

        recomputed = structural_terminal_root_for(
            revision_id=row.revision_id,
            occurrence_id=row.occurrence_id,
            parent_occurrence_id=row.parent_occurrence_id,
            channel=row.channel,
            region=row.region,
            source_occurrence_leaf=row.source_occurrence_leaf,
            terminal=row.terminal,
            disposition_rule_id=row.disposition_rule_id,
        )
        if row.terminal_root != recomputed:
            violations.append(
                EnactmentGenesisCheckViolation.STRUCTURAL_ROOT_MISMATCH
            )

    if seen != set(expected_keys):
        violations.append(EnactmentGenesisCheckViolation.STRUCTURAL_TOTALITY_BROKEN)

    return tuple(violations)


def _check_structural_terminal_ledger(
    *,
    request: FinlandEnactmentGenesisRequest,
    structural_rows: tuple[StructuralSourceOccurrenceRow, ...],
    account,
) -> list[EnactmentGenesisCheckViolation]:
    """Totality + allowed terminals against the topology population denominator."""
    violations: list[EnactmentGenesisCheckViolation] = list(
        check_structural_occurrence_rows_against_topology(
            request=request,
            structural_rows=structural_rows,
        )
    )

    structural_unsupported = sum(
        1
        for row in structural_rows
        if row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
    )
    structural_evidence = sum(
        1
        for row in structural_rows
        if row.terminal is SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
    )
    structural_unavailable = sum(
        1
        for row in structural_rows
        if row.terminal is SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
    )
    structural_gap = sum(
        1
        for row in structural_rows
        if row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
    )
    structural_other = (
        len(structural_rows)
        - structural_unsupported
        - structural_evidence
        - structural_unavailable
        - structural_gap
    )
    if (
        account.declared_structural_count != len(structural_rows)
        or account.structural_unsupported_count != structural_unsupported
        or account.structural_evidence_only_count != structural_evidence
        or account.structural_unavailable_count != structural_unavailable
        or account.structural_source_gap_count != structural_gap
        or account.structural_other_count != structural_other
        or account.topology_account_root
        != request.exact_source_topology.account.account_root
        or account.topology_computation_root
        != request.exact_source_topology.computation_root
        or account.topology_root != request.exact_source_topology.topology_root
    ):
        violations.append(EnactmentGenesisCheckViolation.STRUCTURAL_COUNT_MISMATCH)

    # Role ledger count must not be treated as structural provision copies:
    # one revision population with N role edges stays one structural population.
    role_emitted = sum(
        1
        for row in account.source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
    )
    if (
        role_emitted > 1
        and len(structural_rows) > 0
        and len(structural_rows) == role_emitted
        and all(
            row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
            for row in structural_rows
        )
    ):
        violations.append(EnactmentGenesisCheckViolation.ROLE_PROVISION_MULTIPLICITY)

    return violations


# Independent role→compartment reading. Not the elaboration producer's map.
_ROLE_COMPARTMENT: dict[BaseSourceRole, BaseCompartmentKind] = {
    BaseSourceRole.METADATA_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.BODY_STRUCTURE_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.BODY_TEXT_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.ATTACHMENT_SOURCE: BaseCompartmentKind.ATTACHMENT,
    BaseSourceRole.EVIDENCE_ONLY_SOURCE: BaseCompartmentKind.SUPPLEMENT,
}


def _occurrence_id_for_role(
    role: BaseSourceRole, selected_use_root: str | None
) -> str:
    return f"{role.value}:{selected_use_root or 'unbound'}"


def _classified_source_occurrence(
    *,
    occurrence_id: str,
    role: BaseSourceRole,
    compartment: BaseCompartmentKind,
    content_digest: str | None,
    revision_id: str | None,
    selected_use_root: str | None,
    terminal: SourceOccurrenceTerminal,
) -> SourceOccurrenceRow:
    return SourceOccurrenceRow(
        occurrence_id=occurrence_id,
        role=role,
        compartment=compartment,
        content_digest=content_digest,
        revision_id=revision_id,
        selected_use_root=selected_use_root,
        terminal=terminal,
        collapse_rule_id=None,
        occurrence_root=occurrence_root_for(
            occurrence_id=occurrence_id,
            role=role,
            compartment=compartment,
            content_digest=content_digest,
            revision_id=revision_id,
            selected_use_root=selected_use_root,
            terminal=terminal,
            collapse_rule_id=None,
        ),
    )


def _terminal_for_frozen_role(
    *,
    role_terminal: BaseSourceRoleTerminal,
    disposition: BaseCompartmentDisposition | None,
    produced: bool,
    gap: bool,
    compartment: BaseCompartmentKind,
) -> SourceOccurrenceTerminal:
    """Allowed occurrence terminal for one frozen role row and its compartment."""
    if not produced:
        if role_terminal is BaseSourceRoleTerminal.CONTRADICTED:
            return SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
        if gap and compartment is BaseCompartmentKind.BODY:
            return SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
        return SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
    if role_terminal is BaseSourceRoleTerminal.NOT_APPLICABLE:
        if disposition is BaseCompartmentDisposition.EVIDENCE_ONLY:
            return SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
        if disposition is BaseCompartmentDisposition.PUBLICATION_ONLY:
            return SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE
        return SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
    if role_terminal in (
        BaseSourceRoleTerminal.BOUND,
        BaseSourceRoleTerminal.UNRESOLVED_OWNED,
    ):
        if disposition is BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT:
            return SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
        if disposition is BaseCompartmentDisposition.EVIDENCE_ONLY:
            return SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
        if disposition is BaseCompartmentDisposition.PUBLICATION_ONLY:
            return SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE
        if disposition is BaseCompartmentDisposition.OUTSIDE_EXPLICIT_SCOPED_PRODUCT:
            return SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        if disposition is BaseCompartmentDisposition.UNAVAILABLE:
            return SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
        if disposition is BaseCompartmentDisposition.CONTRADICTED:
            return SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
        return SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
    if role_terminal is BaseSourceRoleTerminal.CONTRADICTED:
        return SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
    if role_terminal is BaseSourceRoleTerminal.AMBIGUOUS:
        return SourceOccurrenceTerminal.REJECTED_SOURCE_OCCURRENCE
    return SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE


def _expected_source_occurrence_rows(
    request: FinlandEnactmentGenesisRequest,
) -> tuple[SourceOccurrenceRow, ...]:
    """Occurrence population required by the frozen role rows and compartments.

    One row per frozen role row, in that order, plus the publication-media
    row when that compartment is publication-only on a produced source set.
    Duplicate role rows stay duplicate occurrences. This does not call the
    elaboration producer.
    """
    bss = request.base_source_set
    account = bss.account
    disposition_by_compartment: dict[
        BaseCompartmentKind, BaseCompartmentDisposition
    ] = {}
    for row in account.compartment_rows:
        disposition_by_compartment[row.compartment] = row.disposition
    produced = bss.outcome is BaseSourceSetOutcome.PRODUCED
    gap = (
        account.frontier_terminal is BaseSourceSetFrontierTerminal.SOURCE_GAP_OCCURRENCE
        or any(
            binding.abridged_gap_marker_present
            for binding in bss.request.read_bindings
        )
    )
    rows: list[SourceOccurrenceRow] = []
    for role_row in account.role_rows:
        compartment = _ROLE_COMPARTMENT.get(role_row.role, BaseCompartmentKind.BODY)
        rows.append(
            _classified_source_occurrence(
                occurrence_id=_occurrence_id_for_role(
                    role_row.role, role_row.selected_use_root
                ),
                role=role_row.role,
                compartment=compartment,
                content_digest=role_row.content_digest,
                revision_id=role_row.revision_id,
                selected_use_root=role_row.selected_use_root,
                terminal=_terminal_for_frozen_role(
                    role_terminal=role_row.terminal,
                    disposition=disposition_by_compartment.get(compartment),
                    produced=produced,
                    gap=gap,
                    compartment=compartment,
                ),
            )
        )
    if (
        produced
        and disposition_by_compartment.get(BaseCompartmentKind.PUBLICATION_MEDIA)
        is BaseCompartmentDisposition.PUBLICATION_ONLY
    ):
        rows.append(
            _classified_source_occurrence(
                occurrence_id="publication_media:declared",
                role=BaseSourceRole.METADATA_EXPRESSION,
                compartment=BaseCompartmentKind.PUBLICATION_MEDIA,
                content_digest=None,
                revision_id=None,
                selected_use_root=None,
                terminal=SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE,
            )
        )
    return tuple(rows)


def _role_occurrence_population_key(
    row: SourceOccurrenceRow,
) -> tuple[object, ...]:
    """Identity, selected use, compartment, and terminal, with multiplicity."""
    return (
        row.occurrence_id,
        row.role,
        row.compartment,
        row.content_digest,
        row.revision_id,
        row.selected_use_root,
        row.terminal,
        row.collapse_rule_id,
        row.occurrence_root,
    )


def _check_role_occurrence_population(
    *,
    request: FinlandEnactmentGenesisRequest,
    source_occurrence_rows: tuple[SourceOccurrenceRow, ...],
) -> list[EnactmentGenesisCheckViolation]:
    """Reject a candidate ledger that is not the frozen role population.

    Internal count consistency is not enough. Omitting a selected role,
    dropping the ledger, duplicating a selected use, or reclassifying a
    selected legal role is a named violation.
    """
    expected = _expected_source_occurrence_rows(request)
    actual = Counter(
        _role_occurrence_population_key(row) for row in source_occurrence_rows
    )
    required = Counter(_role_occurrence_population_key(row) for row in expected)
    if actual != required:
        return [EnactmentGenesisCheckViolation.ROLE_OCCURRENCE_POPULATION_MISMATCH]
    return []


def _check_selected_read_payload_correspondence(
    *,
    request: FinlandEnactmentGenesisRequest,
    source_occurrence_rows: tuple[SourceOccurrenceRow, ...],
) -> list[EnactmentGenesisCheckViolation]:
    """Reject occurrence digests/revisions that do not match frozen BSS uses."""
    violations: list[EnactmentGenesisCheckViolation] = []
    bss = request.base_source_set
    role_by_use_root = {
        row.selected_use_root: row
        for row in bss.account.role_rows
        if row.selected_use_root is not None
    }
    use_by_root = {
        use.selected_use_root: use for use in bss.request.selected_uses
    }
    for row in source_occurrence_rows:
        if row.selected_use_root is None:
            continue
        role_row = role_by_use_root.get(row.selected_use_root)
        selected_use = use_by_root.get(row.selected_use_root)
        if role_row is None or selected_use is None:
            violations.append(
                EnactmentGenesisCheckViolation.SELECTED_READ_PAYLOAD_MISMATCH
            )
            continue
        if (
            row.role is not role_row.role
            or row.content_digest != role_row.content_digest
            or row.revision_id != role_row.revision_id
            or row.content_digest != selected_use.content_digest
            or row.revision_id != selected_use.revision_id
            or row.role is not selected_use.role
        ):
            violations.append(
                EnactmentGenesisCheckViolation.SELECTED_READ_PAYLOAD_MISMATCH
            )
    return violations


def _check_member_population_cardinality(
    *,
    request: FinlandEnactmentGenesisRequest,
    outcome: EnactmentGenesisOutcome,
    compiled_members: tuple[GenesisMemberRow, ...],
    contribution_occurrence_ids: set[str],
) -> list[EnactmentGenesisCheckViolation]:
    """Reject duplicate/extra members under the default one-to-one relation."""
    violations: list[EnactmentGenesisCheckViolation] = []
    if outcome is not EnactmentGenesisOutcome.PRODUCED:
        return violations
    if request.allow_collapse_rule_ids:
        # Named collapse witnesses may justify non-1:1 populations; exact
        # collapse proofs remain a separate residual. Still reject a member
        # multiset that exceeds a mere occurrence-ID-set equality hole only
        # when no collapse rule is declared.
        return violations
    occurrence_ids = [member.occurrence_id for member in compiled_members]
    if len(compiled_members) != len(contribution_occurrence_ids) or len(
        occurrence_ids
    ) != len(set(occurrence_ids)):
        violations.append(
            EnactmentGenesisCheckViolation.MEMBER_CARDINALITY_MISMATCH
        )
    return violations


def _check_source_to_genesis_crosswalk(
    *,
    outcome: EnactmentGenesisOutcome,
    source_occurrence_rows: tuple[SourceOccurrenceRow, ...],
    members: tuple[GenesisMemberRow, ...],
    compiled_members: tuple[GenesisMemberRow, ...],
    crosswalk: tuple[SourceToGenesisCrosswalkRow, ...],
) -> list[EnactmentGenesisCheckViolation]:
    """Validate the complete crosswalk population before any index collapse.

    Every edge source must resolve; every non-null target must resolve and be
    payload-compatible; duplicate sources are rejected under the current
    one-terminal relation. Reverse coverage and undeclared edges are computed
    from this validated population — never from a last-wins source dict.
    """
    violations: list[EnactmentGenesisCheckViolation] = []
    occurrences_by_id = {row.occurrence_id: row for row in source_occurrence_rows}
    members_by_id = {member.member_id: member for member in members}
    seen_sources: set[str] = set()
    sources_with_edges: set[str] = set()
    # Only resolving edges (source + non-null target both resolve) contribute
    # to reverse coverage; rejected rows stay visible via diagnostics above.
    targeted_member_ids: list[str] = []

    for row in crosswalk:
        expected_cw = crosswalk_root_for(
            source_occurrence_id=row.source_occurrence_id,
            genesis_member_id=row.genesis_member_id,
            terminal=row.terminal,
        )
        if row.crosswalk_root != expected_cw:
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)

        if row.source_occurrence_id in seen_sources:
            # One-terminal: duplicate-source edges are not filtered away by
            # last-wins indexing; non-1:1 proof semantics are a separate bank.
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)
        seen_sources.add(row.source_occurrence_id)
        sources_with_edges.add(row.source_occurrence_id)

        occ = occurrences_by_id.get(row.source_occurrence_id)
        if occ is None:
            # Orphan / undeclared edge: source outside the occurrence domain.
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)
            if (
                row.genesis_member_id is not None
                and row.genesis_member_id not in members_by_id
            ):
                violations.append(EnactmentGenesisCheckViolation.CROSSWALK_DANGLING)
            continue

        if row.terminal is not occ.terminal:
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)
        if (
            occ.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
            and row.genesis_member_id is None
            and outcome is EnactmentGenesisOutcome.PRODUCED
        ):
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)
        if row.genesis_member_id is None:
            continue

        member = members_by_id.get(row.genesis_member_id)
        if member is None:
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_DANGLING)
            continue

        targeted_member_ids.append(row.genesis_member_id)
        if member.occurrence_id != row.source_occurrence_id:
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)
            continue
        if (
            member.role is not occ.role
            or member.compartment is not occ.compartment
            or member.content_digest != occ.content_digest
            or member.revision_id != occ.revision_id
            or member.selected_use_root != occ.selected_use_root
        ):
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)

    # Occurrence-side totality: every source occurrence has a declared edge.
    for occ in source_occurrence_rows:
        if occ.occurrence_id not in sources_with_edges:
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)

    # Reverse direction + edge multiplicity from the validated resolving set.
    if len(targeted_member_ids) != len(set(targeted_member_ids)):
        violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)
    targeted_set = set(targeted_member_ids)
    for member in compiled_members:
        if member.member_id not in targeted_set:
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)
            break
        if member.occurrence_id not in occurrences_by_id:
            violations.append(EnactmentGenesisCheckViolation.CROSSWALK_MISMATCH)
            break

    return violations


def _expected_legal_content_rows(
    source_occurrence_rows: tuple[SourceOccurrenceRow, ...],
) -> tuple[LegalContentContributionRow, ...]:
    """Rebuild contribution rows from emitted legal occurrences by compartment."""
    contributors_by_compartment: dict[BaseCompartmentKind, list[str]] = {}
    for row in source_occurrence_rows:
        if row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE:
            contributors_by_compartment.setdefault(row.compartment, []).append(
                row.occurrence_id
            )
    return tuple(
        LegalContentContributionRow(
            compartment=compartment,
            contributor_occurrence_ids=tuple(ids),
            contribution_root=contribution_root_for(
                compartment=compartment,
                contributor_occurrence_ids=tuple(ids),
            ),
        )
        for compartment, ids in sorted(
            contributors_by_compartment.items(), key=lambda item: str(item[0])
        )
    )


def _check_legal_content_contribution_conservation(
    *,
    source_occurrence_rows: tuple[SourceOccurrenceRow, ...],
    legal_content_rows: tuple[LegalContentContributionRow, ...],
) -> list[EnactmentGenesisCheckViolation]:
    """Reject empty/extra/mismatched contribution accounts vs elaboration value."""
    violations: list[EnactmentGenesisCheckViolation] = []
    expected = _expected_legal_content_rows(source_occurrence_rows)
    emitted_by_id = {
        row.occurrence_id: row
        for row in source_occurrence_rows
        if row.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
    }

    seen_compartments: set[BaseCompartmentKind] = set()
    for row in legal_content_rows:
        if row.compartment in seen_compartments:
            violations.append(
                EnactmentGenesisCheckViolation.CONTRIBUTION_CONSERVATION_BROKEN
            )
        seen_compartments.add(row.compartment)
        for occurrence_id in row.contributor_occurrence_ids:
            emitted = emitted_by_id.get(occurrence_id)
            if emitted is None or emitted.compartment is not row.compartment:
                violations.append(
                    EnactmentGenesisCheckViolation.CONTRIBUTION_CONSERVATION_BROKEN
                )
        recomputed_root = contribution_root_for(
            compartment=row.compartment,
            contributor_occurrence_ids=row.contributor_occurrence_ids,
        )
        if row.contribution_root != recomputed_root:
            violations.append(
                EnactmentGenesisCheckViolation.CONTRIBUTION_ROOT_MISMATCH
            )

    expected_keys = {
        (row.compartment, row.contributor_occurrence_ids) for row in expected
    }
    actual_keys = {
        (row.compartment, row.contributor_occurrence_ids)
        for row in legal_content_rows
    }
    if expected_keys != actual_keys:
        violations.append(
            EnactmentGenesisCheckViolation.CONTRIBUTION_CONSERVATION_BROKEN
        )
    return violations
