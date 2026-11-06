"""Observation-only Finland exact source-topology producer.

Bytes → trusted freeze → outer-document selection → population partition →
aggregate terminals. Does not call BSS role recompute, CSS, chapter seed,
replay, timeline, PIT, oracle, elaboration, or genesis mint.

Region classification is derived here from declarative profile constants only;
it is not shared as an executable dispatch with the checker.
"""

from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.base_source_set.request import (
    FinlandBaseSourceReadBinding,
    FinlandSelectedBaseSourceUse,
)
from lawvm.finland.exact_source_topology.account import (
    FinlandExactSourceTopologyAccount,
    FinlandExactSourceTopologyComputation,
    FinlandSourceTopologyAttempt,
    SourceAttemptDisposition,
    SourceTopologyOutcome,
    account_root_for,
    attempt_root_for,
    computation_root_for,
    topology_root_for,
)
from lawvm.finland.exact_source_topology.population import (
    ATTACHMENTS_CARRIER_LOCAL_NAMES,
    BODY_CARRIER_LOCAL_NAMES,
    DOCUMENT_ROOT_NAMES,
    ENVELOPE_NAMES,
    REGION_CARRIER_NAMES,
    FinlandSourceStructuralOccurrence,
    SourceCarrierMarker,
    SourcePopulationChannel,
    SourcePopulationPartition,
    SourceRegionKind,
    SourceWrapperKind,
    population_root_for,
)
from lawvm.finland.exact_source_topology.request import (
    FinlandExactSourceTopologyRequest,
    FinlandOwnedSourceByteRow,
    selected_revisions_from_uses,
    uses_for_revision,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxAdmissionKind,
    FrozenSyntaxUnitKind,
    admit_finland_frozen_source_syntax,
)
from lawvm.finland.source_model import content_digest_witness


def _producer_carrier_region_kind(
    namespace_uri: str, local_name: str
) -> SourceRegionKind | None:
    """Producer-local region classification from declarative name constants."""
    key = (namespace_uri, local_name)
    if key not in REGION_CARRIER_NAMES:
        return None
    if local_name in ATTACHMENTS_CARRIER_LOCAL_NAMES:
        return SourceRegionKind.ATTACHMENTS
    if local_name in BODY_CARRIER_LOCAL_NAMES:
        return SourceRegionKind.BODY
    return None


def _eid(unit: FinlandFrozenSyntaxUnit) -> str | None:
    for key, value in unit.attributes:
        local = key.rsplit("}", 1)[-1]
        if local == "eId":
            return value
    return None


def _select_document_root(
    document_element: FinlandFrozenSyntaxUnit,
) -> tuple[FinlandFrozenSyntaxUnit | None, tuple[str, ...]]:
    """Select sole outer document root before carrier search."""
    key = (document_element.namespace_uri, document_element.local_name)
    residuals: list[str] = []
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
        residuals.append("outer_document_root_count_not_one")
        return None, tuple(residuals)
    residuals.append("unsupported_envelope")
    return None, tuple(residuals)


def _innermost_carrier_region(
    unit: FinlandFrozenSyntaxUnit,
    carriers_in_order: tuple[FinlandFrozenSyntaxUnit, ...],
) -> SourceRegionKind | None:
    own = _producer_carrier_region_kind(unit.namespace_uri, unit.local_name)
    if own is not None and unit.kind is FrozenSyntaxUnitKind.ELEMENT:
        return own
    for carrier in reversed(carriers_in_order):
        if carrier.unit_id == unit.unit_id:
            continue
        if _is_descendant(unit, carrier):
            return _producer_carrier_region_kind(
                carrier.namespace_uri, carrier.local_name
            )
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


def _collect_element_descendants(
    unit: FinlandFrozenSyntaxUnit,
) -> tuple[FinlandFrozenSyntaxUnit, ...]:
    found: list[FinlandFrozenSyntaxUnit] = []

    def walk(node: FinlandFrozenSyntaxUnit) -> None:
        for child in node.children:
            found.append(child)
            walk(child)

    walk(unit)
    return tuple(found)


def _peripheral_occurrence(
    *,
    revision_id: str,
    unit: FinlandFrozenSyntaxUnit,
) -> FinlandSourceStructuralOccurrence:
    return FinlandSourceStructuralOccurrence(
        revision_id=revision_id,
        occurrence_id=f"{revision_id}:{unit.unit_id}",
        parent_occurrence_id=None,
        ordered_child_ids=(),
        channel=SourcePopulationChannel.OUT_OF_POPULATION,
        region=(
            SourceRegionKind.RETAINED_NON_ELEMENT
            if unit.kind is not FrozenSyntaxUnitKind.ELEMENT
            else SourceRegionKind.OUTSIDE_DOCUMENT_ELEMENT
        ),
        carrier_marker=SourceCarrierMarker.NONE,
        wrapper_kind=(
            SourceWrapperKind.NON_ELEMENT
            if unit.kind is not FrozenSyntaxUnitKind.ELEMENT
            else SourceWrapperKind.OUT_OF_SCOPE
        ),
        namespace_uri=unit.namespace_uri,
        local_name=unit.local_name,
        source_eid=(
            _eid(unit) if unit.kind is FrozenSyntaxUnitKind.ELEMENT else None
        ),
        source_path=unit.source_path,
        syntax_unit_id=unit.unit_id,
    )


def _identifier_conflict_residual(
    occurrences: tuple[FinlandSourceStructuralOccurrence, ...],
) -> str | None:
    seen: dict[str, str] = {}
    for row in occurrences:
        if row.source_eid is None:
            continue
        prior = seen.get(row.source_eid)
        if prior is not None and prior != row.occurrence_id:
            return "source_identifier_conflict"
        seen[row.source_eid] = row.occurrence_id
    return None


def _partition_revision(
    *,
    revision_id: str,
    syntax: FinlandFrozenSourceSyntax,
) -> SourcePopulationPartition:
    """Producer population partition under the selected outer document root."""
    document = syntax.document_element
    peripheral = tuple(
        _peripheral_occurrence(revision_id=revision_id, unit=unit)
        for unit in (*syntax.leading_units, *syntax.trailing_units)
    )
    if document is None:
        return SourcePopulationPartition(
            occurrences=peripheral,
            residual_codes=("missing_document_element",),
            partition_complete=False,
        )

    document_root, outer_document_selection_residuals = _select_document_root(document)
    residuals = list(outer_document_selection_residuals)
    if document_root is None:
        rows = peripheral + _account_all_out(
            revision_id=revision_id,
            unit=document,
            parent_id=None,
            region=SourceRegionKind.OUTSIDE_DECLARED_SCOPE,
        )
        conflict = _identifier_conflict_residual(rows)
        if conflict is not None:
            residuals.append(conflict)
        ordered = tuple(
            sorted(rows, key=lambda row: (row.source_path, row.occurrence_id))
        )
        return SourcePopulationPartition(
            occurrences=ordered,
            residual_codes=tuple(residuals),
            partition_complete=False,
        )

    descendants = _collect_element_descendants(document_root)
    carriers_in_order = tuple(
        unit
        for unit in (document_root, *descendants)
        if unit.kind is FrozenSyntaxUnitKind.ELEMENT
        and _producer_carrier_region_kind(unit.namespace_uri, unit.local_name)
        is not None
    )
    body_seen = 0
    attachments_seen = 0
    rows: list[FinlandSourceStructuralOccurrence] = list(peripheral)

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
            own_region = _producer_carrier_region_kind(
                unit.namespace_uri, unit.local_name
            )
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
            elif own_region is None:
                inherited = _innermost_carrier_region(unit, carriers_in_order)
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
            else:
                # The carrier classifier names only body/attachments carriers.
                raise ValueError(f"carrier region classifier returned {own_region}")

        child_ids: list[str] = []
        for child in unit.children:
            child_under_d = under_d or (child.unit_id == document_root.unit_id)
            child_ids.append(
                walk(
                    child,
                    parent_occurrence_id=occurrence_id,
                    under_d=child_under_d,
                )
            )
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

    start_under_d = document.unit_id == document_root.unit_id
    walk(document, parent_occurrence_id=None, under_d=start_under_d)

    if body_seen == 0:
        residuals.append("zero_body_carriers")

    rows_sorted = tuple(
        sorted(rows, key=lambda row: (row.source_path, row.occurrence_id))
    )
    conflict = _identifier_conflict_residual(rows_sorted)
    if conflict is not None:
        residuals.append(conflict)
    return SourcePopulationPartition(
        occurrences=rows_sorted,
        residual_codes=tuple(residuals),
        partition_complete=not residuals,
    )


def _account_all_out(
    *,
    revision_id: str,
    unit: FinlandFrozenSyntaxUnit,
    parent_id: str | None,
    region: SourceRegionKind,
) -> tuple[FinlandSourceStructuralOccurrence, ...]:
    rows: list[FinlandSourceStructuralOccurrence] = []

    def walk(node: FinlandFrozenSyntaxUnit, parent: str | None) -> str:
        oid = f"{revision_id}:{node.unit_id}"
        child_ids = [walk(child, oid) for child in node.children]
        wrapper = (
            SourceWrapperKind.NON_ELEMENT
            if node.kind is not FrozenSyntaxUnitKind.ELEMENT
            else SourceWrapperKind.OUT_OF_SCOPE
        )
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
                    else region
                ),
                carrier_marker=SourceCarrierMarker.NONE,
                wrapper_kind=wrapper,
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

    walk(unit, parent_id)
    return tuple(sorted(rows, key=lambda row: (row.source_path, row.occurrence_id)))


def _attempt_for_selected_revision(
    request: FinlandExactSourceTopologyRequest,
    *,
    revision_id: str,
    uses: tuple[FinlandSelectedBaseSourceUse, ...],
    row: FinlandOwnedSourceByteRow | None,
) -> FinlandSourceTopologyAttempt:
    role_use_roots = tuple(use.selected_use_root for use in uses)
    if row is None:
        return _seal_attempt(
            FinlandSourceTopologyAttempt(
                revision_id=revision_id,
                disposition=SourceAttemptDisposition.UNAVAILABLE,
                owned_bytes_digest=None,
                syntax_root=None,
                population_root=None,
                occurrences=(),
                role_use_roots=role_use_roots,
                residual_codes=("missing_owned_bytes",),
                attempt_root="",
            )
        )

    residuals: list[str] = []
    observed = content_digest_witness(row.owned_bytes).digest
    expected_digest = (
        uses[0].content_digest if uses else row.expected_content_digest
    )
    if observed != row.observed_content_digest:
        residuals.append("owned_digest_field_mismatch")
    if row.revision_id != revision_id:
        residuals.append("owned_row_revision_mismatch")
    if tuple(row.selected_use_roots) != role_use_roots:
        residuals.append("owned_row_role_use_mismatch")
    if any(use.work_id != request.work_id for use in uses):
        residuals.append("selected_use_work_mismatch")
    if observed != expected_digest or observed != row.expected_content_digest:
        attempt = FinlandSourceTopologyAttempt(
            revision_id=revision_id,
            disposition=SourceAttemptDisposition.CONTRADICTED,
            owned_bytes_digest=observed,
            syntax_root=None,
            population_root=None,
            occurrences=(),
            role_use_roots=role_use_roots,
            residual_codes=tuple(["digest_mismatch", *residuals]),
            attempt_root="",
        )
        return _seal_attempt(attempt)

    admission = admit_finland_frozen_source_syntax(
        row.owned_bytes,
        parser_freeze_policy_id=request.parser_freeze_policy_id,
    )
    if admission.kind is FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE:
        return _seal_attempt(
            FinlandSourceTopologyAttempt(
                revision_id=revision_id,
                disposition=SourceAttemptDisposition.UNAVAILABLE,
                owned_bytes_digest=admission.owned_bytes_digest,
                syntax_root=None,
                population_root=None,
                occurrences=(),
                role_use_roots=role_use_roots,
                residual_codes=(
                    "resource_refusal",
                    *(
                        (admission.diagnostic,)
                        if admission.diagnostic is not None
                        else ()
                    ),
                ),
                attempt_root="",
            )
        )
    if admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_DOCTYPE:
        return _seal_attempt(
            FinlandSourceTopologyAttempt(
                revision_id=revision_id,
                disposition=SourceAttemptDisposition.WITHHELD,
                owned_bytes_digest=admission.owned_bytes_digest,
                syntax_root=None,
                population_root=None,
                occurrences=(),
                role_use_roots=role_use_roots,
                residual_codes=(
                    "doctype_refusal",
                    *(
                        (f"doctype:{admission.doctype_witness}",)
                        if admission.doctype_witness
                        else ()
                    ),
                ),
                attempt_root="",
            )
        )
    if admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED:
        return _seal_attempt(
            FinlandSourceTopologyAttempt(
                revision_id=revision_id,
                disposition=SourceAttemptDisposition.WITHHELD,
                owned_bytes_digest=admission.owned_bytes_digest,
                syntax_root=None,
                population_root=None,
                occurrences=(),
                role_use_roots=role_use_roots,
                residual_codes=(
                    "malformed_xml",
                    *(
                        (admission.diagnostic,)
                        if admission.diagnostic is not None
                        else ()
                    ),
                ),
                attempt_root="",
            )
        )
    if (
        admission.kind is not FrozenSyntaxAdmissionKind.ADMITTED
        or admission.syntax is None
    ):
        return _seal_attempt(
            FinlandSourceTopologyAttempt(
                revision_id=revision_id,
                disposition=SourceAttemptDisposition.WITHHELD,
                owned_bytes_digest=admission.owned_bytes_digest,
                syntax_root=None,
                population_root=None,
                occurrences=(),
                role_use_roots=role_use_roots,
                residual_codes=("freeze_not_admitted",),
                attempt_root="",
            )
        )

    partition = _partition_revision(
        revision_id=revision_id,
        syntax=admission.syntax,
    )
    population_root = population_root_for(
        revision_id=revision_id,
        syntax_root=admission.syntax.syntax_root,
        occurrences=partition.occurrences,
    )
    disposition = (
        SourceAttemptDisposition.PRODUCED
        if partition.partition_complete
        else SourceAttemptDisposition.WITHHELD
    )
    return _seal_attempt(
        FinlandSourceTopologyAttempt(
            revision_id=revision_id,
            disposition=disposition,
            owned_bytes_digest=admission.owned_bytes_digest,
            syntax_root=admission.syntax.syntax_root,
            population_root=population_root,
            occurrences=partition.occurrences,
            role_use_roots=role_use_roots,
            residual_codes=tuple([*residuals, *partition.residual_codes]),
            attempt_root="",
        )
    )


def _seal_attempt(
    attempt: FinlandSourceTopologyAttempt,
) -> FinlandSourceTopologyAttempt:
    return FinlandSourceTopologyAttempt(
        revision_id=attempt.revision_id,
        disposition=attempt.disposition,
        owned_bytes_digest=attempt.owned_bytes_digest,
        syntax_root=attempt.syntax_root,
        population_root=attempt.population_root,
        occurrences=attempt.occurrences,
        role_use_roots=attempt.role_use_roots,
        residual_codes=attempt.residual_codes,
        attempt_root=attempt_root_for(
            revision_id=attempt.revision_id,
            disposition=attempt.disposition,
            owned_bytes_digest=attempt.owned_bytes_digest,
            syntax_root=attempt.syntax_root,
            population_root=attempt.population_root,
            occurrences=attempt.occurrences,
            role_use_roots=attempt.role_use_roots,
            residual_codes=attempt.residual_codes,
        ),
    )


def _retained_bss_blocks_produced(
    *,
    bss_outcome: BaseSourceSetOutcome,
    bss_source_set_root: str | None,
    read_bindings: tuple[FinlandBaseSourceReadBinding, ...],
) -> bool:
    """Produced is blocked by retained BSS/read facts, not by a caller flag alone."""
    return (
        bss_outcome is not BaseSourceSetOutcome.PRODUCED
        or bss_source_set_root is None
        or any(binding.abridged_gap_marker_present for binding in read_bindings)
    )


def _fold_outcome(
    attempts: tuple[FinlandSourceTopologyAttempt, ...],
    *,
    empty_selection: bool,
    inherited_bss_gap: bool,
    bss_outcome: BaseSourceSetOutcome,
    bss_source_set_root: str | None,
    read_bindings: tuple[FinlandBaseSourceReadBinding, ...],
) -> SourceTopologyOutcome:
    if empty_selection:
        return SourceTopologyOutcome.UNAVAILABLE
    if not attempts and bss_outcome is not BaseSourceSetOutcome.PRODUCED:
        return SourceTopologyOutcome.UNAVAILABLE
    if any(a.disposition is SourceAttemptDisposition.CONTRADICTED for a in attempts):
        return SourceTopologyOutcome.CONTRADICTED
    if any(a.disposition is SourceAttemptDisposition.UNAVAILABLE for a in attempts):
        return SourceTopologyOutcome.UNAVAILABLE
    if any(a.disposition is SourceAttemptDisposition.WITHHELD for a in attempts):
        return SourceTopologyOutcome.WITHHELD
    if inherited_bss_gap or _retained_bss_blocks_produced(
        bss_outcome=bss_outcome,
        bss_source_set_root=bss_source_set_root,
        read_bindings=read_bindings,
    ):
        return SourceTopologyOutcome.WITHHELD
    if attempts and all(
        a.disposition is SourceAttemptDisposition.PRODUCED for a in attempts
    ):
        return SourceTopologyOutcome.PRODUCED
    return SourceTopologyOutcome.WITHHELD


def compute_finland_exact_source_topology(
    request: FinlandExactSourceTopologyRequest,
) -> FinlandExactSourceTopologyComputation:
    """Produce an observation-only exact source-topology computation."""
    if request.selected_uses:
        selected_revisions = selected_revisions_from_uses(request.selected_uses)
    else:
        selected_revisions = tuple(
            row.revision_id for row in request.owned_byte_rows
        )
    unresolved_owned_bytes = (
        not request.selected_uses and bool(request.owned_byte_rows)
    )
    empty_selection = not request.selected_uses and not unresolved_owned_bytes
    no_revision_to_attempt = empty_selection or (
        request.bss_source_set_root is None and len(request.owned_byte_rows) == 0
    )
    if no_revision_to_attempt:
        account = FinlandExactSourceTopologyAccount(
            attempts=(),
            in_population_count=0,
            out_of_population_count=0,
            attempt_count=0,
            produced_attempt_count=0,
            withheld_attempt_count=0,
            unavailable_attempt_count=0,
            contradicted_attempt_count=0,
            inherited_bss_gap=request.inherited_bss_gap,
            empty_selection=True,
            account_root="",
        )
        account = _seal_account(account)
        outcome = SourceTopologyOutcome.UNAVAILABLE
        return FinlandExactSourceTopologyComputation(
            request=request,
            outcome=outcome,
            account=account,
            topology_root=None,
            computation_root=computation_root_for(
                request_root=request.request_root,
                outcome=outcome,
                account_root=account.account_root,
                topology_root=None,
            ),
        )

    owned_by_revision = {row.revision_id: row for row in request.owned_byte_rows}
    attempts = tuple(
        _attempt_for_selected_revision(
            request,
            revision_id=revision_id,
            uses=uses_for_revision(request.selected_uses, revision_id),
            row=owned_by_revision.get(revision_id),
        )
        for revision_id in selected_revisions
    )

    outcome = _fold_outcome(
        attempts,
        empty_selection=False,
        inherited_bss_gap=request.inherited_bss_gap,
        bss_outcome=request.bss_outcome,
        bss_source_set_root=request.bss_source_set_root,
        read_bindings=request.read_bindings,
    )

    in_count = sum(
        1
        for attempt in attempts
        for row in attempt.occurrences
        if row.channel is SourcePopulationChannel.IN_POPULATION
    )
    out_count = sum(
        1
        for attempt in attempts
        for row in attempt.occurrences
        if row.channel is SourcePopulationChannel.OUT_OF_POPULATION
    )
    account = _seal_account(
        FinlandExactSourceTopologyAccount(
            attempts=attempts,
            in_population_count=in_count,
            out_of_population_count=out_count,
            attempt_count=len(attempts),
            produced_attempt_count=sum(
                1
                for a in attempts
                if a.disposition is SourceAttemptDisposition.PRODUCED
            ),
            withheld_attempt_count=sum(
                1
                for a in attempts
                if a.disposition is SourceAttemptDisposition.WITHHELD
            ),
            unavailable_attempt_count=sum(
                1
                for a in attempts
                if a.disposition is SourceAttemptDisposition.UNAVAILABLE
            ),
            contradicted_attempt_count=sum(
                1
                for a in attempts
                if a.disposition is SourceAttemptDisposition.CONTRADICTED
            ),
            inherited_bss_gap=request.inherited_bss_gap,
            empty_selection=False,
            account_root="",
        )
    )
    topology_root = None
    if outcome is SourceTopologyOutcome.PRODUCED:
        topology_root = topology_root_for(
            request_root=request.request_root,
            account_root=account.account_root,
            outcome=outcome,
            attempt_roots=tuple(a.attempt_root for a in attempts),
        )
    return FinlandExactSourceTopologyComputation(
        request=request,
        outcome=outcome,
        account=account,
        topology_root=topology_root,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=outcome,
            account_root=account.account_root,
            topology_root=topology_root,
        ),
    )


def _seal_account(
    account: FinlandExactSourceTopologyAccount,
) -> FinlandExactSourceTopologyAccount:
    return FinlandExactSourceTopologyAccount(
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
        account_root=account_root_for(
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
        ),
    )
