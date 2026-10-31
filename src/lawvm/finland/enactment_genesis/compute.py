"""Observation-only Finland enactment-genesis programme computation.

Builds member population + source-to-genesis crosswalk + programme root from a
frozen BSS computation and its elaboration. Does **not** manufacture empty
predecessors, Insert ops, WriteReceipts, amendment identifiers, or mutation
admissions (``notes/LAWVM_BASE_ORIGIN_PROGRAM.md`` §6.2).
"""

from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.base_source_set.request import BaseSourceSetClaimedScope
from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    FinlandEnactmentGenesisAccount,
    FinlandEnactmentGenesisComputation,
    GenesisMemberRow,
    GenesisMemberTerminal,
    PredecessorDeltaClass,
    SourceOccurrenceTerminal,
    SourceToGenesisCrosswalkRow,
    crosswalk_root_for,
    genesis_account_root_for,
    genesis_claim_root_for,
    member_root_for,
    programme_root_for,
)
from lawvm.finland.enactment_genesis.compare import classify_predecessor_deltas
from lawvm.finland.enactment_genesis.elaboration import (
    compute_finland_base_elaboration,
)
from lawvm.finland.enactment_genesis.interpretation import (
    receive_bounded_plain_section_content_bank,
)
from lawvm.finland.enactment_genesis.original_content_membership import (
    admit_original_content_membership,
)
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest


def compute_finland_enactment_genesis(
    request: FinlandEnactmentGenesisRequest,
) -> FinlandEnactmentGenesisComputation:
    """Compute an observation enactment-genesis programme for ``request``."""
    elaboration = compute_finland_base_elaboration(request)
    bounded_bank = receive_bounded_plain_section_content_bank(
        request,
        elaboration.account.plain_section_content,
        structural_occurrence_rows=elaboration.account.structural_occurrence_rows,
    )
    bss = request.base_source_set

    members: list[GenesisMemberRow] = []
    crosswalk: list[SourceToGenesisCrosswalkRow] = []

    # Refuse later-amendment digests as genesis member content (N1).
    later_digests = set(bss.request.later_amendment_digests)
    retrojection = False

    for occ in elaboration.account.source_occurrence_rows:
        member_id: str | None = None
        if occ.terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE:
            unresolved_owned_member = (
                occ.selected_use_root is None
                and occ.content_digest is not None
                and occ.revision_id is not None
                and not bss.request.selected_uses
                and bss.request.unresolved_owned_digest == occ.content_digest
                and bss.request.unresolved_owned_revision_id == occ.revision_id
            )
            if (
                occ.content_digest is None
                or occ.revision_id is None
                or (occ.selected_use_root is None and not unresolved_owned_member)
            ):
                terminal = GenesisMemberTerminal.CONTRADICTED
                # Still emit a non-positive accounting row? Prefer crosswalk-only.
                crosswalk.append(
                    SourceToGenesisCrosswalkRow(
                        source_occurrence_id=occ.occurrence_id,
                        genesis_member_id=None,
                        terminal=occ.terminal,
                        crosswalk_root=crosswalk_root_for(
                            source_occurrence_id=occ.occurrence_id,
                            genesis_member_id=None,
                            terminal=occ.terminal,
                        ),
                    )
                )
                continue
            if occ.content_digest in later_digests:
                retrojection = True
                terminal = GenesisMemberTerminal.CONTRADICTED
            else:
                terminal = GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
            member_id = f"member:{occ.occurrence_id}"
            # Multiplicity: intrinsic id from occurrence; render equality is
            # observational only and never merges members (§6.1).
            render_key = occ.content_digest
            member_root = member_root_for(
                member_id=member_id,
                occurrence_id=occ.occurrence_id,
                role=occ.role,
                compartment=occ.compartment,
                content_digest=occ.content_digest,
                revision_id=occ.revision_id,
                selected_use_root=occ.selected_use_root,
                terminal=terminal,
                render_equality_key=render_key,
            )
            members.append(
                GenesisMemberRow(
                    member_id=member_id,
                    occurrence_id=occ.occurrence_id,
                    role=occ.role,
                    compartment=occ.compartment,
                    content_digest=occ.content_digest,
                    revision_id=occ.revision_id,
                    selected_use_root=occ.selected_use_root,
                    terminal=terminal,
                    render_equality_key=render_key,
                    member_root=member_root,
                )
            )
        # Non-emitted terminals: crosswalk only (no fabricated Insert/WriteReceipt).
        if member_id is None:
            crosswalk.append(
                SourceToGenesisCrosswalkRow(
                    source_occurrence_id=occ.occurrence_id,
                    genesis_member_id=None,
                    terminal=occ.terminal,
                    crosswalk_root=crosswalk_root_for(
                        source_occurrence_id=occ.occurrence_id,
                        genesis_member_id=None,
                        terminal=occ.terminal,
                    ),
                )
            )
        else:
            crosswalk.append(
                SourceToGenesisCrosswalkRow(
                    source_occurrence_id=occ.occurrence_id,
                    genesis_member_id=member_id,
                    terminal=occ.terminal,
                    crosswalk_root=crosswalk_root_for(
                        source_occurrence_id=occ.occurrence_id,
                        genesis_member_id=member_id,
                        terminal=occ.terminal,
                    ),
                )
            )

    member_tuple = tuple(members)
    predecessor_deltas = classify_predecessor_deltas(request, member_tuple)
    unexplained = sum(
        1
        for row in predecessor_deltas
        if row.delta_class is PredecessorDeltaClass.UNEXPLAINED
    )

    compiled_count = sum(
        1
        for row in member_tuple
        if row.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
    )
    contradicted_members = sum(
        1
        for row in member_tuple
        if row.terminal is GenesisMemberTerminal.CONTRADICTED
    )
    nonpositive = len(member_tuple) - compiled_count

    if retrojection or contradicted_members > 0:
        outcome = EnactmentGenesisOutcome.CONTRADICTED
        frontier = EnactmentGenesisFrontierTerminal.LATER_AMENDMENT_RETROJECTION
        full_work_claim = EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
    elif bss.outcome is not BaseSourceSetOutcome.PRODUCED:
        if bss.outcome is BaseSourceSetOutcome.CONTRADICTED:
            outcome = EnactmentGenesisOutcome.CONTRADICTED
        elif bss.outcome is BaseSourceSetOutcome.UNAVAILABLE:
            outcome = EnactmentGenesisOutcome.UNAVAILABLE
        else:
            outcome = EnactmentGenesisOutcome.WITHHELD
        frontier = EnactmentGenesisFrontierTerminal.BSS_NOT_PRODUCED
        if elaboration.account.frontier_terminal is (
            EnactmentGenesisFrontierTerminal.SOURCE_GAP_OCCURRENCE
        ):
            frontier = EnactmentGenesisFrontierTerminal.SOURCE_GAP_OCCURRENCE
        full_work_claim = EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
    elif elaboration.outcome is not EnactmentGenesisOutcome.PRODUCED:
        outcome = elaboration.outcome
        frontier = elaboration.account.frontier_terminal
        full_work_claim = EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
    elif unexplained > 0:
        outcome = EnactmentGenesisOutcome.WITHHELD
        frontier = EnactmentGenesisFrontierTerminal.UNEXPLAINED_PREDECESSOR_DELTA
        full_work_claim = EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
    elif (
        request.claimed_scope is BaseSourceSetClaimedScope.FULL_WORK
        and elaboration.account.source_gap_count > 0
    ):
        outcome = EnactmentGenesisOutcome.WITHHELD
        frontier = EnactmentGenesisFrontierTerminal.SOURCE_GAP_OCCURRENCE
        full_work_claim = EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
    else:
        outcome = EnactmentGenesisOutcome.PRODUCED
        frontier = EnactmentGenesisFrontierTerminal.NONE
        # Observation programme Produced still does not mint CHECKED_ORIGIN.
        full_work_claim = EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY

    account = FinlandEnactmentGenesisAccount(
        members=member_tuple,
        crosswalk=tuple(crosswalk),
        predecessor_deltas=predecessor_deltas,
        frontier_terminal=frontier,
        full_work_claim=full_work_claim,
        declared_member_count=len(member_tuple),
        compiled_member_count=compiled_count,
        nonpositive_member_count=nonpositive,
        unexplained_delta_count=unexplained,
        account_root=genesis_account_root_for(
            members=member_tuple,
            crosswalk=tuple(crosswalk),
            predecessor_deltas=predecessor_deltas,
            frontier_terminal=frontier,
            full_work_claim=full_work_claim,
            declared_member_count=len(member_tuple),
            compiled_member_count=compiled_count,
            nonpositive_member_count=nonpositive,
            unexplained_delta_count=unexplained,
        ),
    )

    programme_root: str | None
    if outcome is EnactmentGenesisOutcome.PRODUCED:
        original_content_membership = admit_original_content_membership(
            request,
            elaboration.account.plain_section_content,
        )
        population_root = (
            None
            if original_content_membership is None
            else original_content_membership.population_root
        )
        programme_root = programme_root_for(
            request_root=request.request_root,
            account_root=account.account_root,
            outcome=outcome,
            member_roots=tuple(
                row.member_root
                for row in member_tuple
                if row.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
            ),
            bss_source_set_root=request.bound_bss_source_set_root,
            bss_claim_root=request.bound_bss_claim_root,
            interpretation_observation_root=(
                elaboration.account.interpretation_observation.observation_root
            ),
            bounded_content_bank_root=bounded_bank.bank_root,
            full_original_content_population_root=population_root,
        )
    else:
        original_content_membership = None
        population_root = None
        programme_root = None

    return FinlandEnactmentGenesisComputation(
        request=request,
        elaboration=elaboration,
        outcome=outcome,
        account=account,
        programme_root=programme_root,
        claim_root=genesis_claim_root_for(
            request_root=request.request_root,
            outcome=outcome,
            account_root=account.account_root,
            programme_root=programme_root,
            interpretation_observation_root=(
                elaboration.account.interpretation_observation.observation_root
            ),
            bounded_content_bank_root=bounded_bank.bank_root,
            full_work_claim=full_work_claim,
            full_original_content_population_root=population_root,
        ),
        bounded_plain_section_content_bank=bounded_bank,
        original_content_membership=original_content_membership,
    )
