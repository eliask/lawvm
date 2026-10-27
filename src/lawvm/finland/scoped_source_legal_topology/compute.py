"""Scoped source→legal topology evidence producer (§2.2 / W4A-2).

Builds a closed disposition account from BSS-backed exact source topology and
admitted frozen syntax. Does not read fold state, oracle, PIT, or live legal
state. Disposition classification is producer-local from declarative profile
constants — not shared as executable dispatch with the checker.
"""

from lawvm.finland.exact_source_topology.account import (
    FinlandSourceTopologyAttempt,
    SourceAttemptDisposition,
    SourceTopologyOutcome,
)
from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
    SourceCarrierMarker,
    SourcePopulationChannel,
    SourceRegionKind,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
    admit_finland_frozen_source_syntax,
)
from lawvm.finland.scoped_source_legal_topology.account import (
    FinlandScopedSourceToLegalTopologyAccount,
    FinlandScopedSourceToLegalTopologyComputation,
    LegalCompartmentKind,
    ScopedSourceLegalDispositionKind,
    ScopedSourceLegalDispositionRow,
    ScopedSourceToLegalOutcome,
    ScopedSupportEdgeRow,
    account_root_for,
    computation_root_for,
    disposition_root_for,
    relation_root_for,
    residual_summary_codes_for,
    support_edge_root_for,
)
from lawvm.finland.scoped_source_legal_topology.profile import (
    ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES,
    ANNEX_HCONTAINER_NAME_ATTRS,
    ATTACHMENTS_NAME_ATTR,
    FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
    POSITIVE_ELEMENT_NAMESPACES,
    PROVISIONS_WRAPPER_LOCAL_NAME,
    PROVISIONS_WRAPPER_NAME_ATTR,
    PUBLICATION_ONLY_HCONTAINER_NAME_ATTRS,
    PUBLICATION_ONLY_LOCAL_NAMES,
    SECTION_COMPONENT_LOCAL_NAMES,
    SECTION_LOCAL_NAME,
    WRAPPER_NAME_ATTR_EXPANDED,
)
from lawvm.finland.scoped_source_legal_topology.request import (
    FinlandScopedSourceLegalTopologyRequest,
)


def _exact_attr(unit: FinlandFrozenSyntaxUnit, expanded_name: str) -> str | None:
    for key, value in unit.attributes:
        if key == expanded_name:
            return value
    return None


def _insignificant_text(value: str | None) -> bool:
    return value is None or value.strip() == ""


def _index_units(
    syntax_document: FinlandFrozenSyntaxUnit | None,
    *,
    leading: tuple[FinlandFrozenSyntaxUnit, ...],
    trailing: tuple[FinlandFrozenSyntaxUnit, ...],
) -> dict[str, FinlandFrozenSyntaxUnit]:
    index: dict[str, FinlandFrozenSyntaxUnit] = {}

    def walk(unit: FinlandFrozenSyntaxUnit) -> None:
        index[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    if syntax_document is not None:
        walk(syntax_document)
    for unit in leading:
        walk(unit)
    for unit in trailing:
        walk(unit)
    return index


def _producer_is_section(occ: FinlandSourceStructuralOccurrence) -> bool:
    return (
        occ.local_name == SECTION_LOCAL_NAME
        and occ.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
    )


def _producer_is_provisions_wrapper(unit: FinlandFrozenSyntaxUnit) -> bool:
    return (
        unit.kind is FrozenSyntaxUnitKind.ELEMENT
        and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
        and unit.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
        and _exact_attr(unit, WRAPPER_NAME_ATTR_EXPANDED) == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _producer_wrapper_attrs_allowed(unit: FinlandFrozenSyntaxUnit) -> bool:
    for key, _value in unit.attributes:
        if key not in ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES:
            return False
    return (
        _exact_attr(unit, WRAPPER_NAME_ATTR_EXPANDED) == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _producer_qualify_wrapper(
    *,
    wrapper: FinlandSourceStructuralOccurrence,
    wrapper_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> tuple[bool, str | None]:
    """Producer-local family qualification (declarative profile only)."""
    if not _producer_wrapper_attrs_allowed(wrapper_unit):
        return False, "carrier_text_tail_or_unknown_attribute"
    if not (
        _insignificant_text(wrapper_unit.text)
        and _insignificant_text(wrapper_unit.tail)
    ):
        return False, "carrier_text_tail_or_unknown_attribute"
    element_children: list[FinlandSourceStructuralOccurrence] = []
    for child_id in wrapper.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None:
            return False, "outside_first_family"
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None:
            return False, "syntax_unavailable"
        if child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return False, "outside_first_family"
        if not _insignificant_text(child_unit.tail):
            return False, "carrier_text_tail_or_unknown_attribute"
        element_children.append(child)
    if not element_children:
        return False, "outside_first_family"
    if not all(_producer_is_section(child) for child in element_children):
        return False, "mixed_or_nonsection_wrapper_children"
    return True, None


def _disposition_id(kind: ScopedSourceLegalDispositionKind, occurrence_id: str) -> str:
    return f"scoped:{kind.value}:{occurrence_id}"


def _edge_id(carrier_id: str, ordinal: int, child_occurrence_id: str) -> str:
    return f"scoped-edge:{carrier_id}:{ordinal}:{child_occurrence_id}"


def _seal_disposition(
    *,
    revision_id: str,
    source_occurrence_id: str,
    kind: ScopedSourceLegalDispositionKind,
    legal_compartment: LegalCompartmentKind | None = None,
    residual_code: str | None = None,
) -> ScopedSourceLegalDispositionRow:
    disposition_id = _disposition_id(kind, source_occurrence_id)
    return ScopedSourceLegalDispositionRow(
        disposition_id=disposition_id,
        revision_id=revision_id,
        source_occurrence_id=source_occurrence_id,
        kind=kind,
        legal_compartment=legal_compartment,
        residual_code=residual_code,
        disposition_root=disposition_root_for(
            disposition_id=disposition_id,
            revision_id=revision_id,
            source_occurrence_id=source_occurrence_id,
            kind=kind,
            legal_compartment=legal_compartment,
            residual_code=residual_code,
        ),
    )


def _seal_edge(
    *,
    revision_id: str,
    carrier_occurrence_id: str,
    child_occurrence_id: str,
    child_disposition_id: str,
    ordinal: int,
) -> ScopedSupportEdgeRow:
    edge_id = _edge_id(carrier_occurrence_id, ordinal, child_occurrence_id)
    return ScopedSupportEdgeRow(
        edge_id=edge_id,
        revision_id=revision_id,
        carrier_occurrence_id=carrier_occurrence_id,
        child_occurrence_id=child_occurrence_id,
        child_disposition_id=child_disposition_id,
        ordinal=ordinal,
        edge_root=support_edge_root_for(
            edge_id=edge_id,
            revision_id=revision_id,
            carrier_occurrence_id=carrier_occurrence_id,
            child_occurrence_id=child_occurrence_id,
            child_disposition_id=child_disposition_id,
            ordinal=ordinal,
        ),
    )


def _collect_descendants(
    root_id: str, by_id: dict[str, FinlandSourceStructuralOccurrence]
) -> set[str]:
    root = by_id.get(root_id)
    if root is None:
        return set()
    found: set[str] = set()
    stack = list(root.ordered_child_ids)
    while stack:
        child_id = stack.pop()
        if child_id in found:
            continue
        found.add(child_id)
        child = by_id.get(child_id)
        if child is not None:
            stack.extend(child.ordered_child_ids)
    return found


def _under_qualified_section(
    occurrence_id: str,
    *,
    section_ids: set[str],
    by_id: dict[str, FinlandSourceStructuralOccurrence],
) -> str | None:
    """Return owning section occurrence id if ``occurrence_id`` is a descendant."""
    current = by_id.get(occurrence_id)
    if current is None:
        return None
    ancestor = current.parent_occurrence_id
    while ancestor is not None:
        if ancestor in section_ids:
            return ancestor
        parent = by_id.get(ancestor)
        if parent is None:
            return None
        ancestor = parent.parent_occurrence_id
    return None


def _classify_attempt(
    *,
    attempt: FinlandSourceTopologyAttempt,
    units: dict[str, FinlandFrozenSyntaxUnit],
    syntax_available: bool,
) -> tuple[
    list[ScopedSourceLegalDispositionRow],
    list[ScopedSupportEdgeRow],
    list[str],
]:
    residuals: list[str] = []
    dispositions: list[ScopedSourceLegalDispositionRow] = []
    edges: list[ScopedSupportEdgeRow] = []
    by_id = {occ.occurrence_id: occ for occ in attempt.occurrences}

    primary_bodies = [
        occ
        for occ in attempt.occurrences
        if occ.carrier_marker is SourceCarrierMarker.PRIMARY_BODY
    ]
    primary_body = primary_bodies[0] if len(primary_bodies) == 1 else None
    if len(primary_bodies) > 1:
        residuals.append("multiple_primary_body_carriers")

    primary_attachments = [
        occ
        for occ in attempt.occurrences
        if occ.carrier_marker is SourceCarrierMarker.PRIMARY_ATTACHMENTS
    ]
    if len(primary_attachments) > 1:
        residuals.append("multiple_primary_attachments_carriers")

    if not syntax_available:
        for occ in attempt.occurrences:
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_UNAVAILABLE,
                    residual_code="syntax_unavailable",
                )
            )
        residuals.append("syntax_unavailable")
        return dispositions, edges, residuals

    # Pass 1: identify qualified transparent carriers + section candidates.
    # Also collect Finlex named-hcontainer annex / publication-only subtrees
    # (often body-region in §2.1; must not become body legal loci).
    qualified_carriers: dict[str, FinlandSourceStructuralOccurrence] = {}
    section_under_carrier: dict[str, str] = {}  # section_occ → carrier_occ
    annex_subtree_ids: set[str] = set()
    publication_only_subtree_ids: set[str] = set()
    if primary_body is not None:
        for child_id in primary_body.ordered_child_ids:
            child = by_id.get(child_id)
            if child is None:
                continue
            unit = units.get(child.syntax_unit_id)
            if unit is None:
                continue
            name_attr = _exact_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
            if (
                unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and name_attr in ANNEX_HCONTAINER_NAME_ATTRS
            ):
                annex_subtree_ids.add(child.occurrence_id)
                annex_subtree_ids |= _collect_descendants(child.occurrence_id, by_id)
                continue
            if (
                unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and name_attr in PUBLICATION_ONLY_HCONTAINER_NAME_ATTRS
            ) or child.local_name in PUBLICATION_ONLY_LOCAL_NAMES:
                publication_only_subtree_ids.add(child.occurrence_id)
                publication_only_subtree_ids |= _collect_descendants(
                    child.occurrence_id, by_id
                )
                continue
            if not _producer_is_provisions_wrapper(unit):
                continue
            if child.channel is not SourcePopulationChannel.IN_POPULATION:
                continue
            ok, reason = _producer_qualify_wrapper(
                wrapper=child,
                wrapper_unit=unit,
                by_id=by_id,
                units=units,
            )
            if not ok:
                residuals.append(f"wrapper_qualification:{reason}:{child.occurrence_id}")
                continue
            qualified_carriers[child.occurrence_id] = child
            for section_occ in (
                by_id[cid]
                for cid in child.ordered_child_ids
                if cid in by_id and _producer_is_section(by_id[cid])
            ):
                section_under_carrier[section_occ.occurrence_id] = child.occurrence_id

    # Also mark AKN attachments-region rows and any named annex hcontainer
    # found deeper than body-direct children.
    for occ in attempt.occurrences:
        unit = units.get(occ.syntax_unit_id)
        if occ.region is SourceRegionKind.ATTACHMENTS:
            annex_subtree_ids.add(occ.occurrence_id)
            continue
        if unit is None:
            continue
        name_attr = _exact_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
        if (
            unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
            and name_attr in ANNEX_HCONTAINER_NAME_ATTRS
            and occ.occurrence_id not in annex_subtree_ids
        ):
            annex_subtree_ids.add(occ.occurrence_id)
            annex_subtree_ids |= _collect_descendants(occ.occurrence_id, by_id)

    section_ids = set(section_under_carrier)
    section_descendants: dict[str, str] = {}
    for section_id in section_ids:
        for desc in _collect_descendants(section_id, by_id):
            section_descendants[desc] = section_id

    # Pass 2: closed disposition for every occurrence.
    assigned: set[str] = set()
    for occ in attempt.occurrences:
        if occ.occurrence_id in assigned:
            continue
        unit = units.get(occ.syntax_unit_id)

        if occ.channel is SourcePopulationChannel.OUT_OF_POPULATION:
            if occ.local_name in PUBLICATION_ONLY_LOCAL_NAMES:
                dispositions.append(
                    _seal_disposition(
                        revision_id=occ.revision_id,
                        source_occurrence_id=occ.occurrence_id,
                        kind=(
                            ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
                        ),
                    )
                )
            else:
                dispositions.append(
                    _seal_disposition(
                        revision_id=occ.revision_id,
                        source_occurrence_id=occ.occurrence_id,
                        kind=(
                            ScopedSourceLegalDispositionKind.OUT_OF_POPULATION_RETAINED
                        ),
                    )
                )
            assigned.add(occ.occurrence_id)
            continue

        if occ.carrier_marker is SourceCarrierMarker.PRIMARY_BODY:
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=(
                        ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
                    ),
                    legal_compartment=LegalCompartmentKind.BODY,
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        if occ.carrier_marker is SourceCarrierMarker.PRIMARY_ATTACHMENTS:
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=(
                        ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
                    ),
                    legal_compartment=LegalCompartmentKind.ANNEX,
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        if occ.carrier_marker in (
            SourceCarrierMarker.NESTED_OR_REPEATED_BODY,
            SourceCarrierMarker.NESTED_OR_REPEATED_ATTACHMENTS,
        ):
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_WITHHELD_AMBIGUOUS,
                    residual_code="nested_or_repeated_region_carrier",
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        if occ.occurrence_id in publication_only_subtree_ids:
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=(
                        ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
                    ),
                    residual_code="publication_only_named_source",
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        if (
            occ.occurrence_id in annex_subtree_ids
            or occ.region is SourceRegionKind.ATTACHMENTS
        ):
            # Closed annex partition — never silent drop; first family withholds
            # unclassified annex children rather than promoting to body loci.
            name_attr = (
                None if unit is None else _exact_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
            )
            if (
                unit is not None
                and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and name_attr == ATTACHMENTS_NAME_ATTR
            ):
                # Named attachments carrier under body: region→annex claim, not
                # TransparentSourceCarrier (B-H2).
                kind = (
                    ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
                )
                dispositions.append(
                    _seal_disposition(
                        revision_id=occ.revision_id,
                        source_occurrence_id=occ.occurrence_id,
                        kind=kind,
                        legal_compartment=LegalCompartmentKind.ANNEX,
                        residual_code="attachments_named_hcontainer_region",
                    )
                )
            elif unit is not None and (
                occ.local_name in PUBLICATION_ONLY_LOCAL_NAMES
                or name_attr in PUBLICATION_ONLY_HCONTAINER_NAME_ATTRS
            ):
                dispositions.append(
                    _seal_disposition(
                        revision_id=occ.revision_id,
                        source_occurrence_id=occ.occurrence_id,
                        kind=(
                            ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL
                        ),
                        residual_code="attachments_region_child",
                    )
                )
            else:
                dispositions.append(
                    _seal_disposition(
                        revision_id=occ.revision_id,
                        source_occurrence_id=occ.occurrence_id,
                        kind=(
                            ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD
                        ),
                        residual_code="attachments_region_child",
                    )
                )
            assigned.add(occ.occurrence_id)
            continue

        if occ.occurrence_id in qualified_carriers:
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER,
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        if occ.occurrence_id in section_under_carrier:
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE,
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        if occ.occurrence_id in section_descendants:
            if (
                unit is not None
                and occ.local_name in SECTION_COMPONENT_LOCAL_NAMES
                and occ.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
            ):
                kind = (
                    ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_COMPONENT
                )
            else:
                kind = ScopedSourceLegalDispositionKind.SOURCE_NODE_BENIGN_SYNTAX_ONLY
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=kind,
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        # Reject blanket hcontainer transparency (B-H2).
        if (
            unit is not None
            and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
            and _exact_attr(unit, WRAPPER_NAME_ATTR_EXPANDED) == ATTACHMENTS_NAME_ATTR
        ):
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_WITHHELD_AMBIGUOUS,
                    residual_code="attachments_named_hcontainer_not_transparent",
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        if (
            unit is not None
            and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
            and _exact_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
            == PROVISIONS_WRAPPER_NAME_ATTR
        ):
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_WITHHELD_AMBIGUOUS,
                    residual_code="unqualified_or_foreign_provisions_wrapper",
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        if occ.local_name in PUBLICATION_ONLY_LOCAL_NAMES:
            dispositions.append(
                _seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=(
                        ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
                    ),
                )
            )
            assigned.add(occ.occurrence_id)
            continue

        dispositions.append(
            _seal_disposition(
                revision_id=occ.revision_id,
                source_occurrence_id=occ.occurrence_id,
                kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_WITHHELD_AMBIGUOUS,
                residual_code="unresolved_scoped_interpretation",
            )
        )
        assigned.add(occ.occurrence_id)

    # Support edges: conserved child order under each qualified carrier.
    disposition_by_occ = {
        row.source_occurrence_id: row for row in dispositions
    }
    for carrier_id, carrier in qualified_carriers.items():
        ordinal = 0
        for child_id in carrier.ordered_child_ids:
            child = by_id.get(child_id)
            if child is None or not _producer_is_section(child):
                continue
            child_disp = disposition_by_occ.get(child.occurrence_id)
            if child_disp is None:
                residuals.append(f"missing_section_disposition:{child.occurrence_id}")
                continue
            if (
                child_disp.kind
                is not ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
            ):
                residuals.append(f"section_not_legal_node:{child.occurrence_id}")
                continue
            edges.append(
                _seal_edge(
                    revision_id=carrier.revision_id,
                    carrier_occurrence_id=carrier_id,
                    child_occurrence_id=child.occurrence_id,
                    child_disposition_id=child_disp.disposition_id,
                    ordinal=ordinal,
                )
            )
            ordinal += 1

    if len(assigned) != len(attempt.occurrences):
        residuals.append("disposition_coverage_incomplete")
    return dispositions, edges, residuals


def _empty_account(
    residual_codes: tuple[str, ...],
) -> FinlandScopedSourceToLegalTopologyAccount:
    relation = relation_root_for(dispositions=(), support_edges=())
    return FinlandScopedSourceToLegalTopologyAccount(
        dispositions=(),
        support_edges=(),
        disposition_count=0,
        support_edge_count=0,
        transparent_carrier_count=0,
        legal_node_candidate_count=0,
        annex_disposition_count=0,
        publication_only_count=0,
        residual_codes=residual_codes,
        relation_root=relation,
        account_root=account_root_for(
            dispositions=(),
            support_edges=(),
            disposition_count=0,
            support_edge_count=0,
            transparent_carrier_count=0,
            legal_node_candidate_count=0,
            annex_disposition_count=0,
            publication_only_count=0,
            residual_codes=residual_codes,
            relation_root=relation,
        ),
    )


def _seal_account(
    *,
    dispositions: tuple[ScopedSourceLegalDispositionRow, ...],
    support_edges: tuple[ScopedSupportEdgeRow, ...],
    residual_codes: tuple[str, ...],
) -> FinlandScopedSourceToLegalTopologyAccount:
    annex_kinds = {
        ScopedSourceLegalDispositionKind.LEGAL_ANNEX_OR_ATTACHMENT_CANDIDATE,
        ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
        ScopedSourceLegalDispositionKind.OUTSIDE_SCOPED_ATTACHMENT,
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD,
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_UNAVAILABLE,
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_CONTRADICTED,
        ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT,
    }
    annex_count = sum(
        1
        for row in dispositions
        if row.kind in annex_kinds
        and (
            row.kind
            is not ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
            or row.legal_compartment is LegalCompartmentKind.ANNEX
        )
    )
    relation = relation_root_for(
        dispositions=dispositions, support_edges=support_edges
    )
    return FinlandScopedSourceToLegalTopologyAccount(
        dispositions=dispositions,
        support_edges=support_edges,
        disposition_count=len(dispositions),
        support_edge_count=len(support_edges),
        transparent_carrier_count=sum(
            1
            for row in dispositions
            if row.kind is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
        ),
        legal_node_candidate_count=sum(
            1
            for row in dispositions
            if row.kind is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
        ),
        annex_disposition_count=annex_count,
        publication_only_count=sum(
            1
            for row in dispositions
            if row.kind
            in (
                ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY,
                ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
            )
        ),
        residual_codes=residual_codes,
        relation_root=relation,
        account_root=account_root_for(
            dispositions=dispositions,
            support_edges=support_edges,
            disposition_count=len(dispositions),
            support_edge_count=len(support_edges),
            transparent_carrier_count=sum(
                1
                for row in dispositions
                if row.kind
                is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
            ),
            legal_node_candidate_count=sum(
                1
                for row in dispositions
                if row.kind
                is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
            ),
            annex_disposition_count=annex_count,
            publication_only_count=sum(
                1
                for row in dispositions
                if row.kind
                in (
                    ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY,
                    ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
                )
            ),
            residual_codes=residual_codes,
            relation_root=relation,
        ),
    )


def _fold_outcome(
    *,
    topology_outcome: SourceTopologyOutcome,
    dispositions: tuple[ScopedSourceLegalDispositionRow, ...],
    denominator_count: int,
    residual_codes: tuple[str, ...],
    empty_owned_bytes: bool,
) -> ScopedSourceToLegalOutcome:
    if empty_owned_bytes:
        return ScopedSourceToLegalOutcome.UNAVAILABLE
    if topology_outcome is not SourceTopologyOutcome.PRODUCED:
        return ScopedSourceToLegalOutcome.UNAVAILABLE
    if any(
        row.kind
        in (
            ScopedSourceLegalDispositionKind.SOURCE_NODE_CONTRADICTED,
            ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_CONTRADICTED,
        )
        for row in dispositions
    ):
        return ScopedSourceToLegalOutcome.CONTRADICTED
    if any(
        row.kind is ScopedSourceLegalDispositionKind.SOURCE_NODE_UNAVAILABLE
        for row in dispositions
    ):
        return ScopedSourceToLegalOutcome.UNAVAILABLE
    if len(dispositions) != denominator_count:
        return ScopedSourceToLegalOutcome.CONTRADICTED
    if "disposition_coverage_incomplete" in residual_codes:
        return ScopedSourceToLegalOutcome.CONTRADICTED
    # Accounted withhold residuals (annex / unresolved) still allow PRODUCED
    # when every denominator row has exactly one closed disposition.
    return ScopedSourceToLegalOutcome.PRODUCED


def compute_finland_scoped_source_legal_topology(
    request: FinlandScopedSourceLegalTopologyRequest,
) -> FinlandScopedSourceToLegalTopologyComputation:
    """Produce a scoped source→legal topology evidence computation."""
    if request.profile_id != FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0:
        account = _empty_account(("unsupported_scoped_topology_profile",))
        outcome = ScopedSourceToLegalOutcome.UNAVAILABLE
        return FinlandScopedSourceToLegalTopologyComputation(
            request=request,
            outcome=outcome,
            account=account,
            relation_root=None,
            computation_root=computation_root_for(
                request_root=request.request_root,
                outcome=outcome,
                account_root=account.account_root,
                relation_root=None,
            ),
        )

    topology = request.exact_source_topology
    topology_request = topology.request
    empty_owned = (
        len(topology_request.owned_byte_rows) == 0
        or all(len(row.owned_bytes) == 0 for row in topology_request.owned_byte_rows)
    )
    if (
        topology.outcome is not SourceTopologyOutcome.PRODUCED
        or empty_owned
        or topology.topology_root is None
    ):
        residual = (
            "owned_source_bytes_missing_or_empty"
            if empty_owned
            else f"source_topology_not_produced:{topology.outcome.value}"
        )
        account = _empty_account((residual,))
        outcome = ScopedSourceToLegalOutcome.UNAVAILABLE
        return FinlandScopedSourceToLegalTopologyComputation(
            request=request,
            outcome=outcome,
            account=account,
            relation_root=None,
            computation_root=computation_root_for(
                request_root=request.request_root,
                outcome=outcome,
                account_root=account.account_root,
                relation_root=None,
            ),
        )

    owned_by_revision = {
        row.revision_id: row for row in topology_request.owned_byte_rows
    }
    all_dispositions: list[ScopedSourceLegalDispositionRow] = []
    all_edges: list[ScopedSupportEdgeRow] = []
    all_residuals: list[str] = []
    denominator_count = 0

    for attempt in topology.account.attempts:
        if attempt.disposition is not SourceAttemptDisposition.PRODUCED:
            all_residuals.append(f"attempt_not_produced:{attempt.revision_id}")
            continue
        denominator_count += len(attempt.occurrences)
        # Classify from re-admitted owned bytes — never trust caller-supplied
        # syntax trees that may diverge from their stored syntax_root label.
        owned_row = owned_by_revision.get(attempt.revision_id)
        units: dict[str, FinlandFrozenSyntaxUnit]
        if owned_row is None:
            units = {}
            syntax_available = False
        else:
            admission = admit_finland_frozen_source_syntax(
                owned_row.owned_bytes,
                parser_freeze_policy_id=request.parser_freeze_policy_id,
            )
            syntax = admission.syntax
            if syntax is None:
                units = {}
                syntax_available = False
            else:
                units = _index_units(
                    syntax.document_element,
                    leading=syntax.leading_units,
                    trailing=syntax.trailing_units,
                )
                syntax_available = True
        dispositions, edges, residuals = _classify_attempt(
            attempt=attempt,
            units=units,
            syntax_available=syntax_available,
        )
        all_dispositions.extend(dispositions)
        all_edges.extend(edges)
        all_residuals.extend(residuals)

    # Stable order: revision then source occurrence path via disposition id.
    sealed_dispositions = tuple(
        sorted(
            all_dispositions,
            key=lambda row: (row.revision_id, row.source_occurrence_id),
        )
    )
    sealed_edges = tuple(
        sorted(
            all_edges,
            key=lambda row: (
                row.revision_id,
                row.carrier_occurrence_id,
                row.ordinal,
                row.child_occurrence_id,
            ),
        )
    )
    residual_codes = residual_summary_codes_for(
        dispositions=sealed_dispositions,
        producer_residuals=tuple(dict.fromkeys(all_residuals)),
    )
    account = _seal_account(
        dispositions=sealed_dispositions,
        support_edges=sealed_edges,
        residual_codes=residual_codes,
    )
    outcome = _fold_outcome(
        topology_outcome=topology.outcome,
        dispositions=sealed_dispositions,
        denominator_count=denominator_count,
        residual_codes=residual_codes,
        empty_owned_bytes=False,
    )
    relation_root = (
        account.relation_root
        if outcome is ScopedSourceToLegalOutcome.PRODUCED
        else None
    )
    return FinlandScopedSourceToLegalTopologyComputation(
        request=request,
        outcome=outcome,
        account=account,
        relation_root=relation_root,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=outcome,
            account_root=account.account_root,
            relation_root=relation_root,
        ),
    )
