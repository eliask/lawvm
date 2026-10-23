"""Independent checkers for Finland base-elaboration and enactment-genesis.

Verifies occurrence/contribution conservation, elaboration→programme
dependency, multiplicity, BSS binding, predecessor-delta totality, and roots
from frozen request + computation fields. Does **not** import or call
elaboration/genesis producers, BSS compute, chapter seed, replay, timeline,
PIT, or oracle.
"""

from enum import StrEnum

from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.base_source_set.compartments import BaseCompartmentKind
from lawvm.finland.base_source_set.request import BaseSourceSetClaimedScope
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
)
from lawvm.finland.enactment_genesis.compare import classify_predecessor_deltas
from lawvm.finland.enactment_genesis.request import (
    FinlandEnactmentGenesisRequest,
    enactment_genesis_request_root,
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
    CLAIM_ROOT_MISMATCH = "claim_root_mismatch"
    CROSSWALK_MISMATCH = "crosswalk_mismatch"
    CROSSWALK_DANGLING = "crosswalk_dangling"
    SELECTED_READ_PAYLOAD_MISMATCH = "selected_read_payload_mismatch"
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


def check_finland_base_elaboration(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandBaseElaborationComputation,
) -> tuple[EnactmentGenesisCheckViolation, ...]:
    """Return independent violations for elaboration against ``request``."""
    violations: list[EnactmentGenesisCheckViolation] = []
    account = computation.account
    bss = request.base_source_set

    violations.extend(_check_request_binding(request, computation.request))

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

    # Selected-read → occurrence payload: digest/revision/use-root must match
    # frozen BSS uses/role rows (BSS itself is not re-selected here).
    violations.extend(
        _check_selected_read_payload_correspondence(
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
        legal_content_rows=account.legal_content_rows,
        frontier_terminal=account.frontier_terminal,
        declared_occurrence_count=account.declared_occurrence_count,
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

    return tuple(dict.fromkeys(violations))


def check_finland_enactment_genesis(
    request: FinlandEnactmentGenesisRequest,
    computation: FinlandEnactmentGenesisComputation,
) -> tuple[EnactmentGenesisCheckViolation, ...]:
    """Return independent violations for genesis programme against ``request``."""
    violations: list[EnactmentGenesisCheckViolation] = []
    violations.extend(
        check_finland_base_elaboration(request, computation.elaboration)
    )
    account = computation.account
    bss = request.base_source_set

    violations.extend(_check_request_binding(request, computation.request))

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
            )
            if computation.programme_root != expected:
                violations.append(
                    EnactmentGenesisCheckViolation.PROGRAMME_ROOT_MISMATCH
                )
    elif computation.programme_root is not None:
        violations.append(EnactmentGenesisCheckViolation.PROGRAMME_ROOT_UNEXPECTED)

    expected_claim = genesis_claim_root_for(
        request_root=request.request_root,
        outcome=computation.outcome,
        account_root=account.account_root,
        programme_root=computation.programme_root,
        full_work_claim=account.full_work_claim,
    )
    if computation.claim_root != expected_claim:
        violations.append(EnactmentGenesisCheckViolation.CLAIM_ROOT_MISMATCH)

    return tuple(dict.fromkeys(violations))


def _check_request_binding(
    request: FinlandEnactmentGenesisRequest,
    bound_request: FinlandEnactmentGenesisRequest,
) -> list[EnactmentGenesisCheckViolation]:
    violations: list[EnactmentGenesisCheckViolation] = []
    if bound_request.request_root != request.request_root:
        violations.append(EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH)

    bss = request.base_source_set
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
        predecessor_observations=request.predecessor_observations,
        exact_negative_absence_rule_ids=request.exact_negative_absence_rule_ids,
        allow_collapse_rule_ids=request.allow_collapse_rule_ids,
    )
    if request.request_root != recomputed:
        violations.append(EnactmentGenesisCheckViolation.REQUEST_ROOT_MISMATCH)

    if (
        request.bound_bss_account_root != bss.account.account_root
        or request.bound_bss_claim_root != bss.claim_root
        or request.bound_bss_source_set_root != bss.source_set_root
        or request.work_id != bss.request.work_id
    ):
        violations.append(EnactmentGenesisCheckViolation.BSS_BINDING_MISMATCH)
    return violations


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
