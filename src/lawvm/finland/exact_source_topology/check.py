"""Independent checker for Finland exact source-topology accounts.

Re-freezes request-bound bytes via the trusted freezer and independently
enumerates the expected population. Does **not** import or call the producer
``compute`` module, BSS role recompute, CSS, archive lookup, elaboration,
seed, replay, timeline, PIT, or oracle.
"""

from enum import StrEnum

from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.exact_source_topology.account import (
    FinlandExactSourceTopologyComputation,
    SourceAttemptDisposition,
    SourceTopologyOutcome,
    account_root_for,
    attempt_root_for,
    computation_root_for,
    topology_root_for,
)
from lawvm.finland.exact_source_topology.population import (
    DOCUMENT_ROOT_NAMES,
    ENVELOPE_NAMES,
    FinlandSourceStructuralOccurrence,
    SourceCarrierMarker,
    SourcePopulationChannel,
    SourceRegionKind,
    SourceWrapperKind,
    carrier_region_kind,
    occurrence_leaf,
    population_root_for,
)
from lawvm.finland.exact_source_topology.request import (
    FinlandExactSourceTopologyRequest,
    exact_source_topology_request_root,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxAdmissionKind,
    FrozenSyntaxUnitKind,
    admit_finland_frozen_source_syntax,
    syntax_root_for,
)
from lawvm.finland.source_model import content_digest_witness


class ExactSourceTopologyCheckViolation(StrEnum):
    REQUEST_ROOT_MISMATCH = "request_root_mismatch"
    SYNTAX_ROOT_MISMATCH = "syntax_root_mismatch"
    REFREEZE_MISMATCH = "refreeze_mismatch"
    POPULATION_SUBSET = "population_subset"
    POPULATION_SURPLUS = "population_surplus"
    OCCURRENCE_MISMATCH = "occurrence_mismatch"
    PARENT_INTEGRITY = "parent_integrity"
    ORDER_MISMATCH = "order_mismatch"
    REGION_MISMATCH = "region_mismatch"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"
    ATTEMPT_ROOT_MISMATCH = "attempt_root_mismatch"
    TOPOLOGY_ROOT_MISMATCH = "topology_root_mismatch"
    TOPOLOGY_ROOT_UNEXPECTED = "topology_root_unexpected"
    TOPOLOGY_ROOT_ABSENT = "topology_root_absent"
    COMPUTATION_ROOT_MISMATCH = "computation_root_mismatch"
    OUTCOME_INCONSISTENT = "outcome_inconsistent"
    EMPTY_SELECTION_NOT_UNAVAILABLE = "empty_selection_not_unavailable"
    DIGEST_MISMATCH_NOT_CONTRADICTED = "digest_mismatch_not_contradicted"
    DOCTYPE_NOT_WITHHELD = "doctype_not_withheld"
    MALFORMED_NOT_WITHHELD = "malformed_not_withheld"
    COUNT_FIELD_MISMATCH = "count_field_mismatch"
    BYTE_DIGEST_MISMATCH = "byte_digest_mismatch"
    PRODUCED_WITH_BSS_GAP = "produced_with_bss_gap"
    INVENTED_ATTEMPT_ON_EMPTY_SELECTION = "invented_attempt_on_empty_selection"


def _eid(unit: FinlandFrozenSyntaxUnit) -> str | None:
    for key, value in unit.attributes:
        local = key.rsplit("}", 1)[-1]
        if local == "eId":
            return value
    return None


def _is_descendant(
    unit: FinlandFrozenSyntaxUnit, ancestor: FinlandFrozenSyntaxUnit
) -> bool:
    for child in ancestor.children:
        if child.unit_id == unit.unit_id:
            return True
        if _is_descendant(unit, child):
            return True
    return False


def _collect_descendants(
    unit: FinlandFrozenSyntaxUnit,
) -> tuple[FinlandFrozenSyntaxUnit, ...]:
    found: list[FinlandFrozenSyntaxUnit] = []

    def walk(node: FinlandFrozenSyntaxUnit) -> None:
        for child in node.children:
            found.append(child)
            walk(child)

    walk(unit)
    return tuple(found)


def _select_d(
    document_element: FinlandFrozenSyntaxUnit,
) -> tuple[FinlandFrozenSyntaxUnit | None, tuple[str, ...]]:
    """Checker-local C1 (does not call producer helpers)."""
    key = (document_element.namespace_uri, document_element.local_name)
    if key in DOCUMENT_ROOT_NAMES:
        return document_element, ()
    if key in ENVELOPE_NAMES:
        candidates = tuple(
            child
            for child in document_element.children
            if child.kind is FrozenSyntaxUnitKind.ELEMENT
            and (child.namespace_uri, child.local_name) in DOCUMENT_ROOT_NAMES
        )
        if len(candidates) == 1:
            return candidates[0], ()
        return None, ("c1_outer_document_root_count_not_one",)
    return None, ("c1_unsupported_envelope",)


def _innermost_region(
    unit: FinlandFrozenSyntaxUnit,
    carriers_in_order: tuple[FinlandFrozenSyntaxUnit, ...],
) -> SourceRegionKind | None:
    own = carrier_region_kind(unit.namespace_uri, unit.local_name)
    if own is not None and unit.kind is FrozenSyntaxUnitKind.ELEMENT:
        return own
    for carrier in reversed(carriers_in_order):
        if carrier.unit_id == unit.unit_id:
            continue
        if _is_descendant(unit, carrier):
            return carrier_region_kind(carrier.namespace_uri, carrier.local_name)
    return None


def _checker_partition(
    *,
    revision_id: str,
    syntax: FinlandFrozenSourceSyntax,
) -> tuple[tuple[FinlandSourceStructuralOccurrence, ...], tuple[str, ...], bool]:
    """Independent population enumeration over frozen syntax (checker-owned)."""
    document = syntax.document_element
    if document is None:
        return (), ("missing_document_element",), False
    selected_root, residuals_t = _select_d(document)
    residuals = list(residuals_t)
    if selected_root is None:
        return _checker_all_out(revision_id, document), tuple(residuals), False
    document_root: FinlandFrozenSyntaxUnit = selected_root

    carriers_in_order = tuple(
        unit
        for unit in (document_root, *_collect_descendants(document_root))
        if unit.kind is FrozenSyntaxUnitKind.ELEMENT
        and carrier_region_kind(unit.namespace_uri, unit.local_name) is not None
    )
    body_seen = 0
    attachments_seen = 0
    rows: list[FinlandSourceStructuralOccurrence] = []

    def walk(
        unit: FinlandFrozenSyntaxUnit,
        *,
        parent_occurrence_id: str | None,
        under_d: bool,
    ) -> str:
        nonlocal body_seen, attachments_seen
        occurrence_id = f"{revision_id}:{unit.unit_id}"
        if unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            rows.append(
                FinlandSourceStructuralOccurrence(
                    revision_id=revision_id,
                    occurrence_id=occurrence_id,
                    parent_occurrence_id=parent_occurrence_id,
                    ordered_child_ids=(),
                    channel=SourcePopulationChannel.OUT_OF_POPULATION,
                    region=SourceRegionKind.RETAINED_NON_ELEMENT,
                    carrier_marker=SourceCarrierMarker.NONE,
                    wrapper_kind=SourceWrapperKind.NON_ELEMENT,
                    namespace_uri=unit.namespace_uri,
                    local_name=unit.local_name,
                    source_eid=None,
                    source_path=unit.source_path,
                    syntax_unit_id=unit.unit_id,
                )
            )
            return occurrence_id

        if not under_d:
            region = SourceRegionKind.OUTSIDE_DOCUMENT_ELEMENT
            channel = SourcePopulationChannel.OUT_OF_POPULATION
            marker = SourceCarrierMarker.NONE
            wrapper = SourceWrapperKind.OUT_OF_SCOPE
        else:
            own_region = carrier_region_kind(unit.namespace_uri, unit.local_name)
            if own_region is SourceRegionKind.BODY:
                body_seen += 1
                marker = (
                    SourceCarrierMarker.PRIMARY_BODY
                    if body_seen == 1
                    else SourceCarrierMarker.NESTED_OR_REPEATED_BODY
                )
                region = SourceRegionKind.BODY
                channel = SourcePopulationChannel.IN_POPULATION
                wrapper = SourceWrapperKind.REGION_CARRIER
            elif own_region is SourceRegionKind.ATTACHMENTS:
                attachments_seen += 1
                marker = (
                    SourceCarrierMarker.PRIMARY_ATTACHMENTS
                    if attachments_seen == 1
                    else SourceCarrierMarker.NESTED_OR_REPEATED_ATTACHMENTS
                )
                region = SourceRegionKind.ATTACHMENTS
                channel = SourcePopulationChannel.IN_POPULATION
                wrapper = SourceWrapperKind.REGION_CARRIER
            else:
                inherited = _innermost_region(unit, carriers_in_order)
                marker = SourceCarrierMarker.NONE
                if inherited is None:
                    region = SourceRegionKind.OUTSIDE_DECLARED_SCOPE
                    channel = SourcePopulationChannel.OUT_OF_POPULATION
                    wrapper = (
                        SourceWrapperKind.DOCUMENT_ROOT
                        if unit.unit_id == document_root.unit_id
                        else SourceWrapperKind.OUT_OF_SCOPE
                    )
                else:
                    region = inherited
                    channel = SourcePopulationChannel.IN_POPULATION
                    wrapper = SourceWrapperKind.UNKNOWN

        child_ids = [
            walk(
                child,
                parent_occurrence_id=occurrence_id,
                under_d=under_d or child.unit_id == document_root.unit_id,
            )
            for child in unit.children
        ]
        rows.append(
            FinlandSourceStructuralOccurrence(
                revision_id=revision_id,
                occurrence_id=occurrence_id,
                parent_occurrence_id=parent_occurrence_id,
                ordered_child_ids=tuple(child_ids),
                channel=channel,
                region=region,
                carrier_marker=marker,
                wrapper_kind=wrapper,
                namespace_uri=unit.namespace_uri,
                local_name=unit.local_name,
                source_eid=_eid(unit),
                source_path=unit.source_path,
                syntax_unit_id=unit.unit_id,
            )
        )
        return occurrence_id

    walk(
        document,
        parent_occurrence_id=None,
        under_d=document.unit_id == document_root.unit_id,
    )
    if body_seen == 0:
        residuals.append("b1_zero_body_carriers")
    ordered = tuple(
        sorted(rows, key=lambda row: (row.source_path, row.occurrence_id))
    )
    return ordered, tuple(residuals), not residuals


def _checker_all_out(
    revision_id: str, unit: FinlandFrozenSyntaxUnit
) -> tuple[FinlandSourceStructuralOccurrence, ...]:
    rows: list[FinlandSourceStructuralOccurrence] = []

    def walk(node: FinlandFrozenSyntaxUnit, parent: str | None) -> str:
        oid = f"{revision_id}:{node.unit_id}"
        child_ids = [walk(child, oid) for child in node.children]
        rows.append(
            FinlandSourceStructuralOccurrence(
                revision_id=revision_id,
                occurrence_id=oid,
                parent_occurrence_id=parent,
                ordered_child_ids=tuple(child_ids),
                channel=SourcePopulationChannel.OUT_OF_POPULATION,
                region=(
                    SourceRegionKind.RETAINED_NON_ELEMENT
                    if node.kind is not FrozenSyntaxUnitKind.ELEMENT
                    else SourceRegionKind.OUTSIDE_DECLARED_SCOPE
                ),
                carrier_marker=SourceCarrierMarker.NONE,
                wrapper_kind=(
                    SourceWrapperKind.NON_ELEMENT
                    if node.kind is not FrozenSyntaxUnitKind.ELEMENT
                    else SourceWrapperKind.OUT_OF_SCOPE
                ),
                namespace_uri=node.namespace_uri,
                local_name=node.local_name,
                source_eid=(
                    _eid(node) if node.kind is FrozenSyntaxUnitKind.ELEMENT else None
                ),
                source_path=node.source_path,
                syntax_unit_id=node.unit_id,
            )
        )
        return oid

    walk(unit, None)
    return tuple(sorted(rows, key=lambda row: (row.source_path, row.occurrence_id)))


def check_finland_exact_source_topology(
    request: FinlandExactSourceTopologyRequest,
    computation: FinlandExactSourceTopologyComputation,
) -> tuple[ExactSourceTopologyCheckViolation, ...]:
    """Return independent violations for ``computation`` against ``request``."""
    violations: list[ExactSourceTopologyCheckViolation] = []
    account = computation.account

    if computation.request.request_root != request.request_root:
        violations.append(ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH)

    recomputed_request_root = exact_source_topology_request_root(
        profile_id=request.profile_id,
        tip_pin=request.tip_pin,
        work_id=request.work_id,
        parser_freeze_policy_id=request.parser_freeze_policy_id,
        bss_request_root=request.bss_request_root,
        bss_account_root=request.bss_account_root,
        bss_claim_root=request.bss_claim_root,
        bss_source_set_root=request.bss_source_set_root,
        bss_outcome=request.bss_outcome,
        selected_use_roots=request.selected_use_roots,
        read_bindings=request.read_bindings,
        owned_byte_rows=request.owned_byte_rows,
        inherited_bss_gap=request.inherited_bss_gap,
    )
    if request.request_root != recomputed_request_root:
        violations.append(ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH)

    no_revision_to_attempt = len(request.selected_use_roots) == 0 or (
        request.bss_source_set_root is None and len(request.owned_byte_rows) == 0
    )
    if no_revision_to_attempt:
        if computation.outcome is not SourceTopologyOutcome.UNAVAILABLE:
            violations.append(
                ExactSourceTopologyCheckViolation.EMPTY_SELECTION_NOT_UNAVAILABLE
            )
        if account.attempts:
            violations.append(
                ExactSourceTopologyCheckViolation.INVENTED_ATTEMPT_ON_EMPTY_SELECTION
            )
        if account.empty_selection is not True:
            violations.append(ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT)

    if (
        request.inherited_bss_gap
        and computation.outcome is SourceTopologyOutcome.PRODUCED
    ):
        violations.append(ExactSourceTopologyCheckViolation.PRODUCED_WITH_BSS_GAP)

    # Re-freeze each owned byte row and compare syntax / population independently.
    attempts_by_revision = {attempt.revision_id: attempt for attempt in account.attempts}
    for row in request.owned_byte_rows:
        observed = content_digest_witness(row.owned_bytes).digest
        if observed != row.observed_content_digest:
            violations.append(ExactSourceTopologyCheckViolation.BYTE_DIGEST_MISMATCH)
        attempt = attempts_by_revision.get(row.revision_id)
        if observed != row.expected_content_digest:
            if (
                attempt is None
                or attempt.disposition is not SourceAttemptDisposition.CONTRADICTED
            ):
                violations.append(
                    ExactSourceTopologyCheckViolation.DIGEST_MISMATCH_NOT_CONTRADICTED
                )
            continue

        admission = admit_finland_frozen_source_syntax(
            row.owned_bytes,
            parser_freeze_policy_id=request.parser_freeze_policy_id,
        )
        if admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_DOCTYPE:
            if (
                attempt is None
                or attempt.disposition is not SourceAttemptDisposition.WITHHELD
            ):
                violations.append(ExactSourceTopologyCheckViolation.DOCTYPE_NOT_WITHHELD)
            continue
        if admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED:
            if (
                attempt is None
                or attempt.disposition is not SourceAttemptDisposition.WITHHELD
            ):
                violations.append(
                    ExactSourceTopologyCheckViolation.MALFORMED_NOT_WITHHELD
                )
            continue
        if admission.kind is FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE:
            if (
                attempt is None
                or attempt.disposition is not SourceAttemptDisposition.UNAVAILABLE
            ):
                violations.append(ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT)
            continue
        if admission.syntax is None or attempt is None:
            violations.append(ExactSourceTopologyCheckViolation.REFREEZE_MISMATCH)
            continue

        recomputed_syntax_root = syntax_root_for(
            owned_bytes_digest=admission.syntax.owned_bytes_digest,
            parser_freeze_policy_id=admission.syntax.parser_freeze_policy_id,
            document_element=admission.syntax.document_element,
            doctype_string=admission.syntax.doctype_string,
            unit_count=admission.syntax.unit_count,
        )
        if (
            admission.syntax.syntax_root != recomputed_syntax_root
            or attempt.syntax_root != admission.syntax.syntax_root
        ):
            violations.append(ExactSourceTopologyCheckViolation.SYNTAX_ROOT_MISMATCH)
            violations.append(ExactSourceTopologyCheckViolation.REFREEZE_MISMATCH)

        expected_rows, _residuals, _ok = _checker_partition(
            revision_id=row.revision_id,
            syntax=admission.syntax,
        )
        expected_ids = {occ.occurrence_id for occ in expected_rows}
        actual_ids = {occ.occurrence_id for occ in attempt.occurrences}
        if not expected_ids.issubset(actual_ids):
            violations.append(ExactSourceTopologyCheckViolation.POPULATION_SUBSET)
        if not actual_ids.issubset(expected_ids):
            violations.append(ExactSourceTopologyCheckViolation.POPULATION_SURPLUS)

        expected_by_id = {occ.occurrence_id: occ for occ in expected_rows}
        for actual in attempt.occurrences:
            expected = expected_by_id.get(actual.occurrence_id)
            if expected is None:
                continue
            if occurrence_leaf(actual) != occurrence_leaf(expected):
                violations.append(ExactSourceTopologyCheckViolation.OCCURRENCE_MISMATCH)
            if actual.parent_occurrence_id != expected.parent_occurrence_id:
                violations.append(ExactSourceTopologyCheckViolation.PARENT_INTEGRITY)
            if actual.ordered_child_ids != expected.ordered_child_ids:
                violations.append(ExactSourceTopologyCheckViolation.ORDER_MISMATCH)
            if actual.region != expected.region:
                violations.append(ExactSourceTopologyCheckViolation.REGION_MISMATCH)

        if attempt.syntax_root is not None and attempt.population_root is not None:
            expected_pop_root = population_root_for(
                revision_id=row.revision_id,
                syntax_root=attempt.syntax_root,
                occurrences=attempt.occurrences,
            )
            if attempt.population_root != expected_pop_root:
                # Subset/surplus already covered; still flag mismatch if roots drift.
                violations.append(ExactSourceTopologyCheckViolation.OCCURRENCE_MISMATCH)

        expected_attempt_root = attempt_root_for(
            revision_id=attempt.revision_id,
            disposition=attempt.disposition,
            owned_bytes_digest=attempt.owned_bytes_digest,
            syntax_root=attempt.syntax_root,
            population_root=attempt.population_root,
            occurrences=attempt.occurrences,
            role_use_roots=attempt.role_use_roots,
            residual_codes=attempt.residual_codes,
        )
        if attempt.attempt_root != expected_attempt_root:
            violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_ROOT_MISMATCH)

    in_count = sum(
        1
        for attempt in account.attempts
        for row in attempt.occurrences
        if row.channel is SourcePopulationChannel.IN_POPULATION
    )
    out_count = sum(
        1
        for attempt in account.attempts
        for row in attempt.occurrences
        if row.channel is SourcePopulationChannel.OUT_OF_POPULATION
    )
    produced = sum(
        1
        for a in account.attempts
        if a.disposition is SourceAttemptDisposition.PRODUCED
    )
    withheld = sum(
        1
        for a in account.attempts
        if a.disposition is SourceAttemptDisposition.WITHHELD
    )
    unavailable = sum(
        1
        for a in account.attempts
        if a.disposition is SourceAttemptDisposition.UNAVAILABLE
    )
    contradicted = sum(
        1
        for a in account.attempts
        if a.disposition is SourceAttemptDisposition.CONTRADICTED
    )
    if (
        account.in_population_count != in_count
        or account.out_of_population_count != out_count
        or account.attempt_count != len(account.attempts)
        or account.produced_attempt_count != produced
        or account.withheld_attempt_count != withheld
        or account.unavailable_attempt_count != unavailable
        or account.contradicted_attempt_count != contradicted
    ):
        violations.append(ExactSourceTopologyCheckViolation.COUNT_FIELD_MISMATCH)

    expected_account_root = account_root_for(
        attempts=account.attempts,
        in_population_count=account.in_population_count,
        out_of_population_count=account.out_of_population_count,
        attempt_count=account.attempt_count,
        produced_attempt_count=account.produced_attempt_count,
        withheld_attempt_count=account.withheld_attempt_count,
        unavailable_attempt_count=account.unavailable_attempt_count,
        contradicted_attempt_count=account.contradicted_attempt_count,
        inherited_bss_gap=account.inherited_bss_gap,
        empty_selection=account.empty_selection,
    )
    if account.account_root != expected_account_root:
        violations.append(ExactSourceTopologyCheckViolation.ACCOUNT_ROOT_MISMATCH)

    if computation.outcome is SourceTopologyOutcome.PRODUCED:
        if computation.topology_root is None:
            violations.append(ExactSourceTopologyCheckViolation.TOPOLOGY_ROOT_ABSENT)
        else:
            expected_topology = topology_root_for(
                request_root=request.request_root,
                account_root=account.account_root,
                outcome=computation.outcome,
                attempt_roots=tuple(a.attempt_root for a in account.attempts),
            )
            if computation.topology_root != expected_topology:
                violations.append(
                    ExactSourceTopologyCheckViolation.TOPOLOGY_ROOT_MISMATCH
                )
    elif computation.topology_root is not None:
        violations.append(ExactSourceTopologyCheckViolation.TOPOLOGY_ROOT_UNEXPECTED)

    expected_computation_root = computation_root_for(
        request_root=request.request_root,
        outcome=computation.outcome,
        account_root=account.account_root,
        topology_root=computation.topology_root,
    )
    if computation.computation_root != expected_computation_root:
        violations.append(ExactSourceTopologyCheckViolation.COMPUTATION_ROOT_MISMATCH)

    # Aggregate priority sanity vs attempt dispositions (nonempty).
    if account.attempts and not no_revision_to_attempt:
        if any(
            a.disposition is SourceAttemptDisposition.CONTRADICTED
            for a in account.attempts
        ):
            if computation.outcome is not SourceTopologyOutcome.CONTRADICTED:
                violations.append(ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT)
        elif any(
            a.disposition is SourceAttemptDisposition.UNAVAILABLE
            for a in account.attempts
        ):
            if computation.outcome is not SourceTopologyOutcome.UNAVAILABLE:
                violations.append(ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT)
        elif (
            any(
                a.disposition is SourceAttemptDisposition.WITHHELD
                for a in account.attempts
            )
            or request.inherited_bss_gap
        ):
            if computation.outcome is not SourceTopologyOutcome.WITHHELD:
                violations.append(ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT)
        elif all(
            a.disposition is SourceAttemptDisposition.PRODUCED for a in account.attempts
        ):
            if request.bss_outcome is BaseSourceSetOutcome.PRODUCED and (
                not request.inherited_bss_gap
            ):
                if computation.outcome is not SourceTopologyOutcome.PRODUCED:
                    violations.append(
                        ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT
                    )

    return tuple(dict.fromkeys(violations))
