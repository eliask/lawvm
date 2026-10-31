"""Observation-only Finland base-source-set computation.

Assigns role terminals and compartment dispositions from a frozen request of
already-selected uses and read bindings. Does not call chapter seeding,
replay, timeline, PIT, oracle, or compiler-source selection.
"""

from lawvm.finland.base_source_set.account import (
    BaseCompartmentRow,
    BaseSourceRoleRow,
    BaseSourceSetFullWorkClaim,
    BaseSourceSetFrontierTerminal,
    BaseSourceSetOutcome,
    FinlandBaseSourceSetAccount,
    FinlandBaseSourceSetComputation,
    account_root_for,
    claim_root_for,
    source_set_root_for,
)
from lawvm.finland.base_source_set.compartments import (
    BaseCompartmentDisposition,
    BaseCompartmentKind,
)
from lawvm.finland.base_source_set.request import (
    BaseSourceHorizon,
    BaseSourceSetClaimedScope,
    FinlandBaseSourceReadBinding,
    FinlandBaseSourceSetRequest,
    FinlandSelectedBaseSourceUse,
)
from lawvm.finland.base_source_set.roles import (
    OPTIONAL_BASE_SOURCE_ROLES,
    REQUIRED_BASE_SOURCE_ROLES,
    BaseSourceRole,
    BaseSourceRoleTerminal,
)


def _uses_for_role(
    uses: tuple[FinlandSelectedBaseSourceUse, ...],
    role: BaseSourceRole,
) -> tuple[FinlandSelectedBaseSourceUse, ...]:
    return tuple(use for use in uses if use.role is role)


def _bindings_for_role(
    bindings: tuple[FinlandBaseSourceReadBinding, ...],
    role: BaseSourceRole,
) -> tuple[FinlandBaseSourceReadBinding, ...]:
    return tuple(binding for binding in bindings if binding.role is role)


def _terminal_for_role(
    request: FinlandBaseSourceSetRequest,
    role: BaseSourceRole,
) -> BaseSourceRoleRow:
    uses = _uses_for_role(request.selected_uses, role)
    bindings = _bindings_for_role(request.read_bindings, role)

    if not uses:
        # Owned bytes under an unresolved horizon are not a selected use.
        if (
            request.unresolved_owned_digest is not None
            and request.unresolved_owned_revision_id is not None
            and request.source_horizon is BaseSourceHorizon.UNRESOLVED
            and role not in OPTIONAL_BASE_SOURCE_ROLES
        ):
            digest = request.unresolved_owned_digest
            if len(bindings) != 1:
                return BaseSourceRoleRow(
                    role=role,
                    terminal=BaseSourceRoleTerminal.CONTRADICTED,
                    selected_use_root=None,
                    content_digest=None,
                    revision_id=None,
                )
            binding = bindings[0]
            if (
                binding.expected_digest != digest
                or binding.observed_digest != digest
            ):
                return BaseSourceRoleRow(
                    role=role,
                    terminal=BaseSourceRoleTerminal.CONTRADICTED,
                    selected_use_root=None,
                    content_digest=None,
                    revision_id=None,
                )
            return BaseSourceRoleRow(
                role=role,
                terminal=BaseSourceRoleTerminal.UNRESOLVED_OWNED,
                selected_use_root=None,
                content_digest=digest,
                revision_id=request.unresolved_owned_revision_id,
            )
        # Orphan / conflicting reads for a declared role (including optional
        # NotApplicable candidates) must not close as silent Produced.
        if bindings:
            return BaseSourceRoleRow(
                role=role,
                terminal=BaseSourceRoleTerminal.CONTRADICTED,
                selected_use_root=None,
                content_digest=None,
                revision_id=None,
            )
        if role in OPTIONAL_BASE_SOURCE_ROLES:
            return BaseSourceRoleRow(
                role=role,
                terminal=BaseSourceRoleTerminal.NOT_APPLICABLE,
                selected_use_root=None,
                content_digest=None,
                revision_id=None,
            )
        return BaseSourceRoleRow(
            role=role,
            terminal=BaseSourceRoleTerminal.UNAVAILABLE,
            selected_use_root=None,
            content_digest=None,
            revision_id=None,
        )

    digests = {use.content_digest for use in uses}
    revisions = {use.revision_id for use in uses}
    work_ids = {use.work_id for use in uses}
    if (
        len(uses) > 1
        and (len(digests) > 1 or len(revisions) > 1)
    ):
        return BaseSourceRoleRow(
            role=role,
            terminal=BaseSourceRoleTerminal.AMBIGUOUS,
            selected_use_root=None,
            content_digest=None,
            revision_id=None,
        )
    if work_ids != {request.work_id}:
        return BaseSourceRoleRow(
            role=role,
            terminal=BaseSourceRoleTerminal.CONTRADICTED,
            selected_use_root=None,
            content_digest=None,
            revision_id=None,
        )

    use = uses[0]
    if use.content_digest in request.later_amendment_digests:
        # Later amendment bytes cannot satisfy a missing/abridged base role.
        return BaseSourceRoleRow(
            role=role,
            terminal=BaseSourceRoleTerminal.CONTRADICTED,
            selected_use_root=None,
            content_digest=None,
            revision_id=None,
        )

    if len(bindings) != 1:
        return BaseSourceRoleRow(
            role=role,
            terminal=BaseSourceRoleTerminal.CONTRADICTED,
            selected_use_root=None,
            content_digest=None,
            revision_id=None,
        )
    binding = bindings[0]
    if (
        binding.expected_digest != use.content_digest
        or binding.observed_digest != use.content_digest
    ):
        return BaseSourceRoleRow(
            role=role,
            terminal=BaseSourceRoleTerminal.CONTRADICTED,
            selected_use_root=None,
            content_digest=None,
            revision_id=None,
        )

    return BaseSourceRoleRow(
        role=role,
        terminal=BaseSourceRoleTerminal.BOUND,
        selected_use_root=use.selected_use_root,
        content_digest=use.content_digest,
        revision_id=use.revision_id,
    )


def _compartment_rows(
    request: FinlandBaseSourceSetRequest,
    role_rows: tuple[BaseSourceRoleRow, ...],
    *,
    abridged_gap: bool,
) -> tuple[BaseCompartmentRow, ...]:
    by_role = {row.role: row for row in role_rows}
    body_structure = by_role.get(BaseSourceRole.BODY_STRUCTURE_EXPRESSION)
    body_text = by_role.get(BaseSourceRole.BODY_TEXT_EXPRESSION)
    attachment = by_role.get(BaseSourceRole.ATTACHMENT_SOURCE)
    evidence = by_role.get(BaseSourceRole.EVIDENCE_ONLY_SOURCE)

    rows: list[BaseCompartmentRow] = []
    for kind in request.declared_compartments:
        if kind is BaseCompartmentKind.BODY:
            if abridged_gap:
                disposition = BaseCompartmentDisposition.UNAVAILABLE
            elif (
                body_structure is not None
                and body_text is not None
                and body_structure.terminal
                in (
                    BaseSourceRoleTerminal.BOUND,
                    BaseSourceRoleTerminal.UNRESOLVED_OWNED,
                )
                and body_text.terminal is body_structure.terminal
            ):
                disposition = BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT
            elif (
                body_structure is not None
                and body_structure.terminal is BaseSourceRoleTerminal.CONTRADICTED
            ) or (
                body_text is not None
                and body_text.terminal is BaseSourceRoleTerminal.CONTRADICTED
            ):
                disposition = BaseCompartmentDisposition.CONTRADICTED
            elif (
                body_structure is not None
                and body_structure.terminal is BaseSourceRoleTerminal.UNAVAILABLE
            ) or (
                body_text is not None
                and body_text.terminal is BaseSourceRoleTerminal.UNAVAILABLE
            ):
                disposition = BaseCompartmentDisposition.UNAVAILABLE
            else:
                disposition = BaseCompartmentDisposition.UNCLASSIFIED
        elif kind is BaseCompartmentKind.ATTACHMENT:
            if (
                attachment is not None
                and attachment.terminal is BaseSourceRoleTerminal.BOUND
            ):
                disposition = BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT
            elif (
                attachment is not None
                and attachment.terminal is BaseSourceRoleTerminal.NOT_APPLICABLE
            ):
                disposition = (
                    BaseCompartmentDisposition.OUTSIDE_EXPLICIT_SCOPED_PRODUCT
                )
            elif (
                attachment is not None
                and attachment.terminal is BaseSourceRoleTerminal.CONTRADICTED
            ):
                disposition = BaseCompartmentDisposition.CONTRADICTED
            else:
                disposition = BaseCompartmentDisposition.UNAVAILABLE
        elif kind is BaseCompartmentKind.SUPPLEMENT:
            if (
                evidence is not None
                and evidence.terminal is BaseSourceRoleTerminal.BOUND
            ):
                disposition = BaseCompartmentDisposition.EVIDENCE_ONLY
            else:
                disposition = (
                    BaseCompartmentDisposition.OUTSIDE_EXPLICIT_SCOPED_PRODUCT
                )
        elif kind is BaseCompartmentKind.PUBLICATION_MEDIA:
            disposition = BaseCompartmentDisposition.PUBLICATION_ONLY
        else:
            disposition = BaseCompartmentDisposition.UNCLASSIFIED
        rows.append(BaseCompartmentRow(compartment=kind, disposition=disposition))
    return tuple(rows)


def _count_role(
    rows: tuple[BaseSourceRoleRow, ...],
    terminal: BaseSourceRoleTerminal,
) -> int:
    return sum(1 for row in rows if row.terminal is terminal)


def _count_compartment(
    rows: tuple[BaseCompartmentRow, ...],
    disposition: BaseCompartmentDisposition,
) -> int:
    return sum(1 for row in rows if row.disposition is disposition)


def _undeclared_inputs(request: FinlandBaseSourceSetRequest) -> bool:
    declared = set(request.declared_roles)
    return any(use.role not in declared for use in request.selected_uses) or any(
        binding.role not in declared for binding in request.read_bindings
    )


def _bound_pairing_groups(
    request: FinlandBaseSourceSetRequest,
    role_rows: tuple[BaseSourceRoleRow, ...],
) -> set[str]:
    bound_roles = {
        row.role
        for row in role_rows
        if row.terminal
        in (
            BaseSourceRoleTerminal.BOUND,
            BaseSourceRoleTerminal.UNRESOLVED_OWNED,
        )
    }
    return {
        binding.pairing_group
        for binding in request.read_bindings
        if binding.role in bound_roles
    }


def compute_finland_base_source_set(
    request: FinlandBaseSourceSetRequest,
) -> FinlandBaseSourceSetComputation:
    """Compute an observation base-source-set account for ``request``."""
    role_rows = tuple(
        _terminal_for_role(request, role) for role in request.declared_roles
    )
    abridged_gap = any(
        binding.abridged_gap_marker_present for binding in request.read_bindings
    )
    compartment_rows = _compartment_rows(
        request, role_rows, abridged_gap=abridged_gap
    )

    bound_count = _count_role(role_rows, BaseSourceRoleTerminal.BOUND)
    not_applicable_count = _count_role(
        role_rows, BaseSourceRoleTerminal.NOT_APPLICABLE
    )
    unavailable_count = _count_role(role_rows, BaseSourceRoleTerminal.UNAVAILABLE)
    ambiguous_count = _count_role(role_rows, BaseSourceRoleTerminal.AMBIGUOUS)
    contradicted_count = _count_role(
        role_rows, BaseSourceRoleTerminal.CONTRADICTED
    )

    included_legal_count = _count_compartment(
        compartment_rows, BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT
    )
    evidence_only_count = _count_compartment(
        compartment_rows, BaseCompartmentDisposition.EVIDENCE_ONLY
    )
    publication_only_count = _count_compartment(
        compartment_rows, BaseCompartmentDisposition.PUBLICATION_ONLY
    )
    outside_scoped_count = _count_compartment(
        compartment_rows,
        BaseCompartmentDisposition.OUTSIDE_EXPLICIT_SCOPED_PRODUCT,
    )
    compartment_unavailable_count = _count_compartment(
        compartment_rows, BaseCompartmentDisposition.UNAVAILABLE
    )
    unclassified_count = _count_compartment(
        compartment_rows, BaseCompartmentDisposition.UNCLASSIFIED
    )
    compartment_contradicted_count = _count_compartment(
        compartment_rows, BaseCompartmentDisposition.CONTRADICTED
    )

    undeclared_input = _undeclared_inputs(request)
    selection_contradiction = (
        (request.unresolved_owned_digest is None)
        != (request.unresolved_owned_revision_id is None)
        or (
            request.unresolved_owned_digest is not None
            and (
                bool(request.selected_uses)
                or request.source_horizon is not BaseSourceHorizon.UNRESOLVED
            )
        )
    )
    pairing_groups = _bound_pairing_groups(request, role_rows)
    pairing_conflict = len(pairing_groups) > 1
    incomplete_full_work_denominator = (
        request.claimed_scope is BaseSourceSetClaimedScope.FULL_WORK
        and not REQUIRED_BASE_SOURCE_ROLES.issubset(set(request.declared_roles))
    )

    if (
        contradicted_count > 0
        or compartment_contradicted_count > 0
        or undeclared_input
        or pairing_conflict
        or selection_contradiction
    ):
        outcome = BaseSourceSetOutcome.CONTRADICTED
        frontier = BaseSourceSetFrontierTerminal.ROLE_CONTRADICTED
        full_work_claim = BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER
    elif incomplete_full_work_denominator:
        outcome = BaseSourceSetOutcome.UNAVAILABLE
        frontier = BaseSourceSetFrontierTerminal.ROLE_UNAVAILABLE
        full_work_claim = BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER
    elif ambiguous_count > 0:
        outcome = BaseSourceSetOutcome.WITHHELD
        frontier = BaseSourceSetFrontierTerminal.ROLE_AMBIGUOUS
        full_work_claim = BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER
    elif unavailable_count > 0:
        outcome = BaseSourceSetOutcome.UNAVAILABLE
        frontier = BaseSourceSetFrontierTerminal.ROLE_UNAVAILABLE
        full_work_claim = BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER
    elif abridged_gap and request.claimed_scope is BaseSourceSetClaimedScope.FULL_WORK:
        outcome = BaseSourceSetOutcome.WITHHELD
        frontier = BaseSourceSetFrontierTerminal.SOURCE_GAP_OCCURRENCE
        full_work_claim = BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER
    elif compartment_unavailable_count > 0 and (
        request.claimed_scope is BaseSourceSetClaimedScope.FULL_WORK
    ):
        outcome = BaseSourceSetOutcome.WITHHELD
        frontier = BaseSourceSetFrontierTerminal.COMPARTMENT_UNAVAILABLE
        full_work_claim = BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER
    else:
        outcome = BaseSourceSetOutcome.PRODUCED
        frontier = BaseSourceSetFrontierTerminal.NONE
        # Observation closed source-set still does not mint genesis CLEAR.
        full_work_claim = BaseSourceSetFullWorkClaim.NOT_CLAIMED

    # Horizon remains the request claim when roles close; unresolved only when
    # the request already declared unresolved.
    source_horizon = request.source_horizon
    if (
        outcome is not BaseSourceSetOutcome.PRODUCED
        and source_horizon is BaseSourceHorizon.ORIGINAL_ENACTMENT
        and abridged_gap
    ):
        # Abridged original-enactment population still names that horizon as a
        # source-selection fact; the frontier carries the withhold.
        source_horizon = BaseSourceHorizon.ORIGINAL_ENACTMENT

    account = FinlandBaseSourceSetAccount(
        role_rows=role_rows,
        compartment_rows=compartment_rows,
        source_horizon=source_horizon,
        frontier_terminal=frontier,
        full_work_claim=full_work_claim,
        declared_role_count=len(role_rows),
        bound_count=bound_count,
        not_applicable_count=not_applicable_count,
        unavailable_count=unavailable_count,
        ambiguous_count=ambiguous_count,
        contradicted_count=contradicted_count,
        declared_compartment_count=len(compartment_rows),
        included_legal_count=included_legal_count,
        evidence_only_count=evidence_only_count,
        publication_only_count=publication_only_count,
        outside_scoped_count=outside_scoped_count,
        compartment_unavailable_count=compartment_unavailable_count,
        unclassified_count=unclassified_count,
        compartment_contradicted_count=compartment_contradicted_count,
        account_root=account_root_for(
            role_rows=role_rows,
            compartment_rows=compartment_rows,
            source_horizon=source_horizon,
            frontier_terminal=frontier,
            full_work_claim=full_work_claim,
            declared_role_count=len(role_rows),
            bound_count=bound_count,
            not_applicable_count=not_applicable_count,
            unavailable_count=unavailable_count,
            ambiguous_count=ambiguous_count,
            contradicted_count=contradicted_count,
            declared_compartment_count=len(compartment_rows),
            included_legal_count=included_legal_count,
            evidence_only_count=evidence_only_count,
            publication_only_count=publication_only_count,
            outside_scoped_count=outside_scoped_count,
            compartment_unavailable_count=compartment_unavailable_count,
            unclassified_count=unclassified_count,
            compartment_contradicted_count=compartment_contradicted_count,
        ),
    )

    bound_use_roots = tuple(
        row.selected_use_root
        for row in role_rows
        if row.terminal is BaseSourceRoleTerminal.BOUND
        and row.selected_use_root is not None
    )
    source_set_root: str | None
    if outcome is BaseSourceSetOutcome.PRODUCED:
        source_set_root = source_set_root_for(
            request_root=request.request_root,
            account_root=account.account_root,
            outcome=outcome,
            bound_use_roots=bound_use_roots,
        )
    else:
        source_set_root = None

    claim_root = claim_root_for(
        request_root=request.request_root,
        outcome=outcome,
        account_root=account.account_root,
        source_set_root=source_set_root,
        full_work_claim=full_work_claim,
    )
    return FinlandBaseSourceSetComputation(
        request=request,
        outcome=outcome,
        account=account,
        source_set_root=source_set_root,
        claim_root=claim_root,
    )
