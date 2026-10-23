"""Independent checker for Finland base-source-set accounts.

Verifies conservation, role/use/read correspondence, and claim/source-set roots
from the frozen request + computation fields. Does **not** import or call the
producer, chapter seed, replay, timeline, PIT, or oracle.
"""

from enum import StrEnum

from lawvm.finland.base_source_set.account import (
    BaseSourceSetFullWorkClaim,
    BaseSourceSetFrontierTerminal,
    BaseSourceSetOutcome,
    FinlandBaseSourceSetComputation,
    account_root_for,
    claim_root_for,
    source_set_root_for,
)
from lawvm.finland.base_source_set.compartments import BaseCompartmentDisposition
from lawvm.finland.base_source_set.request import (
    BaseSourceSetClaimedScope,
    FinlandBaseSourceSetRequest,
    base_source_set_request_root,
    selected_base_source_use_root,
)
from lawvm.finland.base_source_set.roles import (
    OPTIONAL_BASE_SOURCE_ROLES,
    BaseSourceRole,
    BaseSourceRoleTerminal,
)


class BaseSourceSetCheckViolation(StrEnum):
    REQUEST_ROOT_MISMATCH = "request_root_mismatch"
    ROLE_POPULATION_MISMATCH = "role_population_mismatch"
    COMPARTMENT_POPULATION_MISMATCH = "compartment_population_mismatch"
    ROLE_CONSERVATION_BROKEN = "role_conservation_broken"
    COMPARTMENT_CONSERVATION_BROKEN = "compartment_conservation_broken"
    COUNT_FIELD_MISMATCH = "count_field_mismatch"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"
    SOURCE_SET_ROOT_MISMATCH = "source_set_root_mismatch"
    CLAIM_ROOT_MISMATCH = "claim_root_mismatch"
    SOURCE_SET_UNEXPECTED = "source_set_unexpected"
    SOURCE_SET_ABSENT = "source_set_absent"
    BOUND_USE_MISMATCH = "bound_use_mismatch"
    BOUND_READ_MISMATCH = "bound_read_mismatch"
    SELECTED_USE_ROOT_MISMATCH = "selected_use_root_mismatch"
    LATER_AMENDMENT_RETROJECTION = "later_amendment_retrojection"
    FULL_WORK_GAP_NOT_WITHHELD = "full_work_gap_not_withheld"
    POSITIVE_FULL_WORK_ON_FRONTIER = "positive_full_work_on_frontier"
    FULL_WORK_CLAIM_OVERCLAIM = "full_work_claim_overclaim"
    OUTCOME_INCONSISTENT = "outcome_inconsistent"
    WORK_BINDING_MISMATCH = "work_binding_mismatch"


def check_finland_base_source_set(
    request: FinlandBaseSourceSetRequest,
    computation: FinlandBaseSourceSetComputation,
) -> tuple[BaseSourceSetCheckViolation, ...]:
    """Return independent violations for ``computation`` against ``request``."""
    violations: list[BaseSourceSetCheckViolation] = []
    account = computation.account

    if computation.request.request_root != request.request_root:
        violations.append(BaseSourceSetCheckViolation.REQUEST_ROOT_MISMATCH)

    recomputed_request_root = base_source_set_request_root(
        profile_id=request.profile_id,
        tip_pin=request.tip_pin,
        work_id=request.work_id,
        claimed_scope=request.claimed_scope,
        source_horizon=request.source_horizon,
        declared_roles=request.declared_roles,
        declared_compartments=request.declared_compartments,
        selected_uses=request.selected_uses,
        read_bindings=request.read_bindings,
        later_amendment_digests=request.later_amendment_digests,
    )
    if request.request_root != recomputed_request_root:
        violations.append(BaseSourceSetCheckViolation.REQUEST_ROOT_MISMATCH)

    role_ids = [row.role for row in account.role_rows]
    if role_ids != list(request.declared_roles) or len(role_ids) != len(set(role_ids)):
        violations.append(BaseSourceSetCheckViolation.ROLE_POPULATION_MISMATCH)

    compartment_ids = [row.compartment for row in account.compartment_rows]
    if compartment_ids != list(request.declared_compartments) or len(
        compartment_ids
    ) != len(set(compartment_ids)):
        violations.append(
            BaseSourceSetCheckViolation.COMPARTMENT_POPULATION_MISMATCH
        )

    bound = sum(
        1
        for row in account.role_rows
        if row.terminal is BaseSourceRoleTerminal.BOUND
    )
    not_applicable = sum(
        1
        for row in account.role_rows
        if row.terminal is BaseSourceRoleTerminal.NOT_APPLICABLE
    )
    unavailable = sum(
        1
        for row in account.role_rows
        if row.terminal is BaseSourceRoleTerminal.UNAVAILABLE
    )
    ambiguous = sum(
        1
        for row in account.role_rows
        if row.terminal is BaseSourceRoleTerminal.AMBIGUOUS
    )
    contradicted = sum(
        1
        for row in account.role_rows
        if row.terminal is BaseSourceRoleTerminal.CONTRADICTED
    )
    if (
        bound + not_applicable + unavailable + ambiguous + contradicted
        != account.declared_role_count
    ):
        violations.append(BaseSourceSetCheckViolation.ROLE_CONSERVATION_BROKEN)
    if (
        account.bound_count != bound
        or account.not_applicable_count != not_applicable
        or account.unavailable_count != unavailable
        or account.ambiguous_count != ambiguous
        or account.contradicted_count != contradicted
        or account.declared_role_count != len(account.role_rows)
    ):
        violations.append(BaseSourceSetCheckViolation.COUNT_FIELD_MISMATCH)

    included = sum(
        1
        for row in account.compartment_rows
        if row.disposition is BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT
    )
    evidence_only = sum(
        1
        for row in account.compartment_rows
        if row.disposition is BaseCompartmentDisposition.EVIDENCE_ONLY
    )
    publication_only = sum(
        1
        for row in account.compartment_rows
        if row.disposition is BaseCompartmentDisposition.PUBLICATION_ONLY
    )
    outside = sum(
        1
        for row in account.compartment_rows
        if row.disposition
        is BaseCompartmentDisposition.OUTSIDE_EXPLICIT_SCOPED_PRODUCT
    )
    compartment_unavailable = sum(
        1
        for row in account.compartment_rows
        if row.disposition is BaseCompartmentDisposition.UNAVAILABLE
    )
    unclassified = sum(
        1
        for row in account.compartment_rows
        if row.disposition is BaseCompartmentDisposition.UNCLASSIFIED
    )
    compartment_contradicted = sum(
        1
        for row in account.compartment_rows
        if row.disposition is BaseCompartmentDisposition.CONTRADICTED
    )
    if (
        included
        + evidence_only
        + publication_only
        + outside
        + compartment_unavailable
        + unclassified
        + compartment_contradicted
        != account.declared_compartment_count
    ):
        violations.append(
            BaseSourceSetCheckViolation.COMPARTMENT_CONSERVATION_BROKEN
        )
    if (
        account.included_legal_count != included
        or account.evidence_only_count != evidence_only
        or account.publication_only_count != publication_only
        or account.outside_scoped_count != outside
        or account.compartment_unavailable_count != compartment_unavailable
        or account.unclassified_count != unclassified
        or account.compartment_contradicted_count != compartment_contradicted
        or account.declared_compartment_count != len(account.compartment_rows)
    ):
        violations.append(BaseSourceSetCheckViolation.COUNT_FIELD_MISMATCH)

    recomputed_account_root = account_root_for(
        role_rows=account.role_rows,
        compartment_rows=account.compartment_rows,
        source_horizon=account.source_horizon,
        frontier_terminal=account.frontier_terminal,
        full_work_claim=account.full_work_claim,
        declared_role_count=account.declared_role_count,
        bound_count=account.bound_count,
        not_applicable_count=account.not_applicable_count,
        unavailable_count=account.unavailable_count,
        ambiguous_count=account.ambiguous_count,
        contradicted_count=account.contradicted_count,
        declared_compartment_count=account.declared_compartment_count,
        included_legal_count=account.included_legal_count,
        evidence_only_count=account.evidence_only_count,
        publication_only_count=account.publication_only_count,
        outside_scoped_count=account.outside_scoped_count,
        compartment_unavailable_count=account.compartment_unavailable_count,
        unclassified_count=account.unclassified_count,
        compartment_contradicted_count=account.compartment_contradicted_count,
    )
    if account.account_root != recomputed_account_root:
        violations.append(BaseSourceSetCheckViolation.ACCOUNT_ROOT_MISMATCH)

    uses_by_role = {
        use.role: use for use in request.selected_uses if use.role in role_ids
    }
    # If multiple uses share a role, producer must not claim Bound for that role.
    role_use_counts: dict[BaseSourceRole, int] = {}
    for use in request.selected_uses:
        role_use_counts[use.role] = role_use_counts.get(use.role, 0) + 1

    bindings_by_role = {binding.role: binding for binding in request.read_bindings}
    bound_use_roots: list[str] = []
    for row in account.role_rows:
        if row.terminal is BaseSourceRoleTerminal.BOUND:
            use = uses_by_role.get(row.role)
            binding = bindings_by_role.get(row.role)
            if use is None or binding is None:
                violations.append(BaseSourceSetCheckViolation.BOUND_USE_MISMATCH)
                continue
            if role_use_counts.get(row.role, 0) != 1:
                violations.append(BaseSourceSetCheckViolation.BOUND_USE_MISMATCH)
            if use.work_id != request.work_id:
                violations.append(BaseSourceSetCheckViolation.WORK_BINDING_MISMATCH)
            recomputed_use_root = selected_base_source_use_root(
                role=use.role,
                work_id=use.work_id,
                revision_id=use.revision_id,
                content_digest=use.content_digest,
                expression_language=use.expression_language,
            )
            if use.selected_use_root != recomputed_use_root:
                violations.append(
                    BaseSourceSetCheckViolation.SELECTED_USE_ROOT_MISMATCH
                )
            if (
                row.selected_use_root != use.selected_use_root
                or row.content_digest != use.content_digest
                or row.revision_id != use.revision_id
            ):
                violations.append(BaseSourceSetCheckViolation.BOUND_USE_MISMATCH)
            if (
                binding.expected_digest != use.content_digest
                or binding.observed_digest != use.content_digest
            ):
                violations.append(BaseSourceSetCheckViolation.BOUND_READ_MISMATCH)
            if use.content_digest in request.later_amendment_digests:
                violations.append(
                    BaseSourceSetCheckViolation.LATER_AMENDMENT_RETROJECTION
                )
            if row.selected_use_root is not None:
                bound_use_roots.append(row.selected_use_root)
        elif row.terminal is BaseSourceRoleTerminal.NOT_APPLICABLE:
            if row.role not in OPTIONAL_BASE_SOURCE_ROLES:
                violations.append(BaseSourceSetCheckViolation.OUTCOME_INCONSISTENT)
            if row.selected_use_root is not None:
                violations.append(BaseSourceSetCheckViolation.BOUND_USE_MISMATCH)
        elif row.selected_use_root is not None:
            violations.append(BaseSourceSetCheckViolation.BOUND_USE_MISMATCH)

    abridged_gap = any(
        binding.abridged_gap_marker_present for binding in request.read_bindings
    )
    if (
        abridged_gap
        and request.claimed_scope is BaseSourceSetClaimedScope.FULL_WORK
        and computation.outcome is BaseSourceSetOutcome.PRODUCED
    ):
        violations.append(BaseSourceSetCheckViolation.FULL_WORK_GAP_NOT_WITHHELD)
    if (
        abridged_gap
        and request.claimed_scope is BaseSourceSetClaimedScope.FULL_WORK
        and account.frontier_terminal
        is not BaseSourceSetFrontierTerminal.SOURCE_GAP_OCCURRENCE
        and computation.outcome is not BaseSourceSetOutcome.CONTRADICTED
    ):
        # Gap must surface as source-gap frontier unless a stronger contradiction
        # already dominates.
        if account.frontier_terminal is BaseSourceSetFrontierTerminal.NONE:
            violations.append(BaseSourceSetCheckViolation.FULL_WORK_GAP_NOT_WITHHELD)

    if (
        account.frontier_terminal is not BaseSourceSetFrontierTerminal.NONE
        and computation.outcome is BaseSourceSetOutcome.PRODUCED
    ):
        violations.append(
            BaseSourceSetCheckViolation.POSITIVE_FULL_WORK_ON_FRONTIER
        )

    if account.full_work_claim not in {
        BaseSourceSetFullWorkClaim.NOT_CLAIMED,
        BaseSourceSetFullWorkClaim.WITHHELD_FRONTIER,
    }:
        violations.append(BaseSourceSetCheckViolation.FULL_WORK_CLAIM_OVERCLAIM)
    if (
        computation.outcome is BaseSourceSetOutcome.PRODUCED
        and account.full_work_claim is not BaseSourceSetFullWorkClaim.NOT_CLAIMED
    ):
        violations.append(BaseSourceSetCheckViolation.FULL_WORK_CLAIM_OVERCLAIM)
    if (
        computation.outcome is not BaseSourceSetOutcome.PRODUCED
        and account.full_work_claim is BaseSourceSetFullWorkClaim.NOT_CLAIMED
        and account.frontier_terminal is not BaseSourceSetFrontierTerminal.NONE
    ):
        violations.append(BaseSourceSetCheckViolation.FULL_WORK_CLAIM_OVERCLAIM)

    if computation.outcome is BaseSourceSetOutcome.PRODUCED:
        if computation.source_set_root is None:
            violations.append(BaseSourceSetCheckViolation.SOURCE_SET_ABSENT)
        else:
            recomputed_source_set = source_set_root_for(
                request_root=request.request_root,
                account_root=account.account_root,
                outcome=computation.outcome,
                bound_use_roots=tuple(bound_use_roots),
            )
            if computation.source_set_root != recomputed_source_set:
                violations.append(
                    BaseSourceSetCheckViolation.SOURCE_SET_ROOT_MISMATCH
                )
    elif computation.source_set_root is not None:
        violations.append(BaseSourceSetCheckViolation.SOURCE_SET_UNEXPECTED)

    recomputed_claim = claim_root_for(
        request_root=request.request_root,
        outcome=computation.outcome,
        account_root=account.account_root,
        source_set_root=computation.source_set_root,
        full_work_claim=account.full_work_claim,
    )
    if computation.claim_root != recomputed_claim:
        violations.append(BaseSourceSetCheckViolation.CLAIM_ROOT_MISMATCH)

    return tuple(dict.fromkeys(violations))
