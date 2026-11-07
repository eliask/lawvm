"""Observation-only Finland base-elaboration over BSS + exact source topology.

Maps frozen BSS role/compartment rows into typed role-level source-occurrence
terminals and legal-content contribution rows. Separately consumes the checked
exact-source-topology population
(``account.attempts[*].occurrences``) into a structural terminal ledger —
without re-enumerating source structure, inventing a second parser, or
promoting structural rows to genesis members.
"""

from typing import assert_never

from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.base_source_set.compartments import (
    BaseCompartmentDisposition,
    BaseCompartmentKind,
)
from lawvm.finland.base_source_set.request import BaseSourceSetClaimedScope
from lawvm.finland.base_source_set.roles import (
    BaseSourceRole,
    BaseSourceRoleTerminal,
)
from lawvm.finland.enactment_genesis.account import (
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisOutcome,
    FinlandBaseElaborationAccount,
    FinlandBaseElaborationComputation,
    InterpretationObservationFacet,
    LegalContentContributionRow,
    PlainSectionContentAccount,
    SourceOccurrenceRow,
    SourceOccurrenceTerminal,
    StructuralDispositionRuleId,
    StructuralSourceOccurrenceRow,
    contribution_root_for,
    elaboration_account_root_for,
    elaboration_claim_root_for,
    elaboration_root_for,
    occurrence_root_for,
    structural_terminal_root_for,
)
from lawvm.finland.enactment_genesis.interpretation import (
    propose_interpretation_observation,
    propose_plain_direct_section_content,
)
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest
from lawvm.finland.exact_source_topology.account import (
    FinlandExactSourceTopologyComputation,
    SourceTopologyOutcome,
)
from lawvm.finland.exact_source_topology.population import (
    SourcePopulationChannel,
    occurrence_leaf,
)

# Role → compartment contribution map for original-enactment observation.
_ROLE_COMPARTMENT: dict[BaseSourceRole, BaseCompartmentKind] = {
    BaseSourceRole.METADATA_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.BODY_STRUCTURE_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.BODY_TEXT_EXPRESSION: BaseCompartmentKind.BODY,
    BaseSourceRole.ATTACHMENT_SOURCE: BaseCompartmentKind.ATTACHMENT,
    BaseSourceRole.EVIDENCE_ONLY_SOURCE: BaseCompartmentKind.SUPPLEMENT,
}


def _count_terminal(
    rows: tuple[SourceOccurrenceRow, ...],
    terminal: SourceOccurrenceTerminal,
) -> int:
    return sum(1 for row in rows if row.terminal is terminal)


def _count_structural_terminal(
    rows: tuple[StructuralSourceOccurrenceRow, ...],
    terminal: SourceOccurrenceTerminal,
) -> int:
    return sum(1 for row in rows if row.terminal is terminal)


def _occurrence_id(role: BaseSourceRole, selected_use_root: str | None) -> str:
    use_part = selected_use_root or "unbound"
    return f"{role.value}:{use_part}"


def _structural_rows_from_topology(
    request: FinlandEnactmentGenesisRequest,
) -> tuple[StructuralSourceOccurrenceRow, ...]:
    """Assign §4.3 observation terminals for each declared structural occurrence.

    Consumes the topology account population only — does not partition XML.
    In-population structure whose legal contribution is not yet qualified is
    ``UnsupportedSourceOccurrence``. Out-of-population retained syntax is
    evidence-only under a named observation-scope rule (not legal exclusion).
    """
    rows: list[StructuralSourceOccurrenceRow] = []
    for attempt in request.exact_source_topology.account.attempts:
        for occurrence in attempt.occurrences:
            if occurrence.channel is SourcePopulationChannel.IN_POPULATION:
                terminal = SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
                rule_id = (
                    StructuralDispositionRuleId.UNRESOLVED_LEGAL_INTERPRETATION.value
                )
            else:
                terminal = SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
                rule_id = (
                    StructuralDispositionRuleId.RETAINED_OUT_OF_POPULATION_OBSERVATION.value
                )
            source_leaf = occurrence_leaf(occurrence)
            terminal_root = structural_terminal_root_for(
                revision_id=occurrence.revision_id,
                occurrence_id=occurrence.occurrence_id,
                parent_occurrence_id=occurrence.parent_occurrence_id,
                channel=occurrence.channel,
                region=occurrence.region,
                source_occurrence_leaf=source_leaf,
                terminal=terminal,
                disposition_rule_id=rule_id,
            )
            rows.append(
                StructuralSourceOccurrenceRow(
                    revision_id=occurrence.revision_id,
                    occurrence_id=occurrence.occurrence_id,
                    parent_occurrence_id=occurrence.parent_occurrence_id,
                    channel=occurrence.channel,
                    region=occurrence.region,
                    source_occurrence_leaf=source_leaf,
                    terminal=terminal,
                    disposition_rule_id=rule_id,
                    terminal_root=terminal_root,
                )
            )
    return tuple(rows)


def compute_finland_base_elaboration(
    request: FinlandEnactmentGenesisRequest,
) -> FinlandBaseElaborationComputation:
    """Elaborate frozen BSS uses/reads + topology population into typed terminals."""
    bss = request.base_source_set
    bss_account = bss.account
    disposition_by_compartment = {
        row.compartment: row.disposition for row in bss_account.compartment_rows
    }
    structural_rows = _structural_rows_from_topology(request)
    interpretation_observation = propose_interpretation_observation(request)
    plain_section_content = propose_plain_direct_section_content(
        request,
        structural_occurrence_rows=structural_rows,
    )
    topology = request.exact_source_topology

    # Non-Produced BSS: withhold elaboration; do not re-decide roles.
    if bss.outcome is not BaseSourceSetOutcome.PRODUCED:
        withheld_rows: list[SourceOccurrenceRow] = []
        for role_row in bss_account.role_rows:
            compartment = _ROLE_COMPARTMENT.get(
                role_row.role, BaseCompartmentKind.BODY
            )
            terminal = SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
            if role_row.terminal is BaseSourceRoleTerminal.CONTRADICTED:
                terminal = SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
            elif (
                bss_account.frontier_terminal.value == "SourceGapOccurrence"
                or any(
                    binding.abridged_gap_marker_present
                    for binding in bss.request.read_bindings
                )
            ):
                if compartment is BaseCompartmentKind.BODY:
                    terminal = SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
            occ_id = _occurrence_id(role_row.role, role_row.selected_use_root)
            occ_root = occurrence_root_for(
                occurrence_id=occ_id,
                role=role_row.role,
                compartment=compartment,
                content_digest=role_row.content_digest,
                revision_id=role_row.revision_id,
                selected_use_root=role_row.selected_use_root,
                terminal=terminal,
                collapse_rule_id=None,
            )
            withheld_rows.append(
                SourceOccurrenceRow(
                    occurrence_id=occ_id,
                    role=role_row.role,
                    compartment=compartment,
                    content_digest=role_row.content_digest,
                    revision_id=role_row.revision_id,
                    selected_use_root=role_row.selected_use_root,
                    terminal=terminal,
                    collapse_rule_id=None,
                    occurrence_root=occ_root,
                )
            )
        source_rows = tuple(withheld_rows)
        frontier = EnactmentGenesisFrontierTerminal.BSS_NOT_PRODUCED
        if any(
            row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
            for row in source_rows
        ):
            frontier = EnactmentGenesisFrontierTerminal.SOURCE_GAP_OCCURRENCE
        if bss.outcome is BaseSourceSetOutcome.CONTRADICTED:
            outcome = EnactmentGenesisOutcome.CONTRADICTED
        elif bss.outcome is BaseSourceSetOutcome.UNAVAILABLE:
            outcome = EnactmentGenesisOutcome.UNAVAILABLE
        else:
            outcome = EnactmentGenesisOutcome.WITHHELD
        account = _build_elaboration_account(
            source_rows=source_rows,
            structural_rows=structural_rows,
            legal_content_rows=(),
            interpretation_observation=interpretation_observation,
            plain_section_content=plain_section_content,
            frontier_terminal=frontier,
            topology=topology,
        )
        return FinlandBaseElaborationComputation(
            request=request,
            outcome=outcome,
            account=account,
            elaboration_root=None,
            claim_root=elaboration_claim_root_for(
                request_root=request.request_root,
                outcome=outcome,
                account_root=account.account_root,
                elaboration_root=None,
            ),
        )

    source_rows_list: list[SourceOccurrenceRow] = []
    contributors_by_compartment: dict[BaseCompartmentKind, list[str]] = {}

    for role_row in bss_account.role_rows:
        compartment = _ROLE_COMPARTMENT.get(role_row.role, BaseCompartmentKind.BODY)
        disposition = disposition_by_compartment.get(compartment)
        occ_id = _occurrence_id(role_row.role, role_row.selected_use_root)

        if role_row.terminal is BaseSourceRoleTerminal.NOT_APPLICABLE:
            match disposition:
                case BaseCompartmentDisposition.EVIDENCE_ONLY:
                    terminal = SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
                case BaseCompartmentDisposition.PUBLICATION_ONLY:
                    terminal = SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE
                case (
                    BaseCompartmentDisposition.OUTSIDE_EXPLICIT_SCOPED_PRODUCT
                    | BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT
                    | BaseCompartmentDisposition.UNAVAILABLE
                    | BaseCompartmentDisposition.UNCLASSIFIED
                    | BaseCompartmentDisposition.CONTRADICTED
                    | None
                ):
                    # Outside-scoped optional roles, and a not-applicable role
                    # under any other disposition, remain accounted, non-emitted.
                    terminal = SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
                case _:
                    assert_never(disposition)
        elif role_row.terminal in (
            BaseSourceRoleTerminal.BOUND,
            BaseSourceRoleTerminal.UNRESOLVED_OWNED,
        ):
            match disposition:
                case BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT:
                    terminal = SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
                case BaseCompartmentDisposition.EVIDENCE_ONLY:
                    terminal = SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
                case BaseCompartmentDisposition.PUBLICATION_ONLY:
                    terminal = SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE
                case BaseCompartmentDisposition.OUTSIDE_EXPLICIT_SCOPED_PRODUCT:
                    terminal = SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
                case BaseCompartmentDisposition.UNAVAILABLE:
                    terminal = SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
                case BaseCompartmentDisposition.CONTRADICTED:
                    terminal = SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
                case BaseCompartmentDisposition.UNCLASSIFIED | None:
                    terminal = SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
                case _:
                    assert_never(disposition)
        elif role_row.terminal is BaseSourceRoleTerminal.CONTRADICTED:
            terminal = SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
        elif role_row.terminal is BaseSourceRoleTerminal.AMBIGUOUS:
            terminal = SourceOccurrenceTerminal.REJECTED_SOURCE_OCCURRENCE
        else:
            terminal = SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE

        # N2: omission / gap stays SourceGapOccurrence. ProvedLegalAbsence is
        # never inferred from a gap marker alone (checker rejects that forge).

        occ_root = occurrence_root_for(
            occurrence_id=occ_id,
            role=role_row.role,
            compartment=compartment,
            content_digest=role_row.content_digest,
            revision_id=role_row.revision_id,
            selected_use_root=role_row.selected_use_root,
            terminal=terminal,
            collapse_rule_id=None,
        )
        source_rows_list.append(
            SourceOccurrenceRow(
                occurrence_id=occ_id,
                role=role_row.role,
                compartment=compartment,
                content_digest=role_row.content_digest,
                revision_id=role_row.revision_id,
                selected_use_root=role_row.selected_use_root,
                terminal=terminal,
                collapse_rule_id=None,
                occurrence_root=occ_root,
            )
        )
        if terminal is SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE:
            contributors_by_compartment.setdefault(compartment, []).append(occ_id)

    # Publication-media compartment has no dedicated role; account via disposition.
    pub_disposition = disposition_by_compartment.get(
        BaseCompartmentKind.PUBLICATION_MEDIA
    )
    if pub_disposition is BaseCompartmentDisposition.PUBLICATION_ONLY:
        pub_id = "publication_media:declared"
        pub_root = occurrence_root_for(
            occurrence_id=pub_id,
            role=BaseSourceRole.METADATA_EXPRESSION,
            compartment=BaseCompartmentKind.PUBLICATION_MEDIA,
            content_digest=None,
            revision_id=None,
            selected_use_root=None,
            terminal=SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE,
            collapse_rule_id=None,
        )
        source_rows_list.append(
            SourceOccurrenceRow(
                occurrence_id=pub_id,
                role=BaseSourceRole.METADATA_EXPRESSION,
                compartment=BaseCompartmentKind.PUBLICATION_MEDIA,
                content_digest=None,
                revision_id=None,
                selected_use_root=None,
                terminal=SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE,
                collapse_rule_id=None,
                occurrence_root=pub_root,
            )
        )

    source_rows = tuple(source_rows_list)
    legal_content_rows = tuple(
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

    source_gap_count = _count_terminal(
        source_rows, SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
    )
    contradicted_count = _count_terminal(
        source_rows, SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
    )
    proved_absence = _count_terminal(
        source_rows, SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
    )

    if contradicted_count > 0:
        outcome = EnactmentGenesisOutcome.CONTRADICTED
        frontier = EnactmentGenesisFrontierTerminal.LATER_AMENDMENT_RETROJECTION
    elif proved_absence > 0 and not request.exact_negative_absence_rule_ids:
        outcome = EnactmentGenesisOutcome.CONTRADICTED
        frontier = EnactmentGenesisFrontierTerminal.PROVED_ABSENCE_WITHOUT_RULE
    elif (
        source_gap_count > 0
        and request.claimed_scope is BaseSourceSetClaimedScope.FULL_WORK
    ):
        outcome = EnactmentGenesisOutcome.WITHHELD
        frontier = EnactmentGenesisFrontierTerminal.SOURCE_GAP_OCCURRENCE
    elif topology.outcome is not SourceTopologyOutcome.PRODUCED:
        # Structural denominator incomplete — role ledger may still be
        # observation-Produced; frontier records topology non-production.
        # Keep role outcome Produced when roles closed; structural account
        # remains distinguishable via topology_root / structural counts.
        outcome = EnactmentGenesisOutcome.PRODUCED
        frontier = EnactmentGenesisFrontierTerminal.NONE
    else:
        outcome = EnactmentGenesisOutcome.PRODUCED
        frontier = EnactmentGenesisFrontierTerminal.NONE

    account = _build_elaboration_account(
        source_rows=source_rows,
        structural_rows=structural_rows,
        legal_content_rows=legal_content_rows,
        interpretation_observation=interpretation_observation,
        plain_section_content=plain_section_content,
        frontier_terminal=frontier,
        topology=topology,
    )
    elaboration_root: str | None
    if outcome is EnactmentGenesisOutcome.PRODUCED:
        elaboration_root = elaboration_root_for(
            request_root=request.request_root,
            account_root=account.account_root,
            outcome=outcome,
        )
    else:
        elaboration_root = None
    return FinlandBaseElaborationComputation(
        request=request,
        outcome=outcome,
        account=account,
        elaboration_root=elaboration_root,
        claim_root=elaboration_claim_root_for(
            request_root=request.request_root,
            outcome=outcome,
            account_root=account.account_root,
            elaboration_root=elaboration_root,
        ),
    )


def _build_elaboration_account(
    *,
    source_rows: tuple[SourceOccurrenceRow, ...],
    structural_rows: tuple[StructuralSourceOccurrenceRow, ...],
    legal_content_rows: tuple[LegalContentContributionRow, ...],
    interpretation_observation: InterpretationObservationFacet,
    plain_section_content: PlainSectionContentAccount,
    frontier_terminal: EnactmentGenesisFrontierTerminal,
    topology: FinlandExactSourceTopologyComputation,
) -> FinlandBaseElaborationAccount:
    structural_unsupported = _count_structural_terminal(
        structural_rows, SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
    )
    structural_evidence = _count_structural_terminal(
        structural_rows, SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
    )
    structural_unavailable = _count_structural_terminal(
        structural_rows, SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
    )
    structural_gap = _count_structural_terminal(
        structural_rows, SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
    )
    structural_other = (
        len(structural_rows)
        - structural_unsupported
        - structural_evidence
        - structural_unavailable
        - structural_gap
    )
    return FinlandBaseElaborationAccount(
        source_occurrence_rows=source_rows,
        structural_occurrence_rows=structural_rows,
        legal_content_rows=legal_content_rows,
        interpretation_observation=interpretation_observation,
        plain_section_content=plain_section_content,
        frontier_terminal=frontier_terminal,
        declared_occurrence_count=len(source_rows),
        declared_structural_count=len(structural_rows),
        emitted_legal_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
        ),
        collapsed_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.COLLAPSED_INTO_LEGAL_OCCURRENCE
        ),
        evidence_only_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
        ),
        publication_only_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE
        ),
        proved_absence_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
        ),
        source_gap_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
        ),
        unsupported_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        ),
        rejected_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.REJECTED_SOURCE_OCCURRENCE
        ),
        unavailable_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
        ),
        contradicted_count=_count_terminal(
            source_rows, SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
        ),
        structural_unsupported_count=structural_unsupported,
        structural_evidence_only_count=structural_evidence,
        structural_unavailable_count=structural_unavailable,
        structural_source_gap_count=structural_gap,
        structural_other_count=structural_other,
        topology_account_root=topology.account.account_root,
        topology_computation_root=topology.computation_root,
        topology_root=topology.topology_root,
        account_root=elaboration_account_root_for(
            source_occurrence_rows=source_rows,
            structural_occurrence_rows=structural_rows,
            legal_content_rows=legal_content_rows,
            interpretation_observation=interpretation_observation,
            plain_section_content=plain_section_content,
            frontier_terminal=frontier_terminal,
            declared_occurrence_count=len(source_rows),
            declared_structural_count=len(structural_rows),
            emitted_legal_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.EMITTED_LEGAL_OCCURRENCE
            ),
            collapsed_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.COLLAPSED_INTO_LEGAL_OCCURRENCE
            ),
            evidence_only_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.EVIDENCE_ONLY_SOURCE_OCCURRENCE
            ),
            publication_only_count=_count_terminal(
                source_rows,
                SourceOccurrenceTerminal.PUBLICATION_ONLY_SOURCE_OCCURRENCE,
            ),
            proved_absence_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
            ),
            source_gap_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
            ),
            unsupported_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
            ),
            rejected_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.REJECTED_SOURCE_OCCURRENCE
            ),
            unavailable_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.UNAVAILABLE_SOURCE_OCCURRENCE
            ),
            contradicted_count=_count_terminal(
                source_rows, SourceOccurrenceTerminal.CONTRADICTED_SOURCE_OCCURRENCE
            ),
            structural_unsupported_count=structural_unsupported,
            structural_evidence_only_count=structural_evidence,
            structural_unavailable_count=structural_unavailable,
            structural_source_gap_count=structural_gap,
            structural_other_count=structural_other,
            topology_account_root=topology.account.account_root,
            topology_computation_root=topology.computation_root,
            topology_root=topology.topology_root,
        ),
    )
