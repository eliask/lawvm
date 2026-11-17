"""Independent checker for scoped source→legal topology accounts.

Re-derives dispositions from declarative profile rules + authenticated frozen
syntax / §2.1 topology rows without calling the producer classifier
(``LAWVM_LEGAL_TOPOLOGY_PROGRAM.md`` §6). Does not import ``compute``.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.finland.exact_source_topology.account import (
    FinlandSourceTopologyAttempt,
    SourceAttemptDisposition,
    SourceTopologyOutcome,
)
from lawvm.finland.exact_source_topology.check import (
    ExactSourceTopologyCheckResult,
    check_finland_exact_source_topology,
    exact_source_topology_check_violations_for,
)
from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
    SourceCarrierMarker,
    SourcePopulationChannel,
    SourceRegionKind,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
    admit_finland_frozen_source_syntax,
    syntax_root_for,
)
from lawvm.finland.scoped_source_legal_topology.account import (
    FinlandScopedSourceToLegalTopologyComputation,
    LegalCompartmentKind,
    ScopedSourceLegalDispositionKind,
    ScopedSourceLegalDispositionRow,
    ScopedSourceToLegalOutcome,
    ScopedSupportEdgeRow,
    account_root_for,
    check_root_for,
    computation_root_for,
    disposition_residual_witness_codes,
    disposition_root_for,
    relation_root_for,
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
    scoped_source_legal_topology_request_root,
)


class ScopedSourceLegalTopologyCheckViolation(StrEnum):
    REQUEST_ROOT_MISMATCH = "request_root_mismatch"
    REQUEST_CONTENT_MISMATCH = "request_content_mismatch"
    PROFILE_MISMATCH = "profile_mismatch"
    TOPOLOGY_NOT_PRODUCED_BUT_ACCOUNT_PRESENT = (
        "topology_not_produced_but_account_present"
    )
    TOPOLOGY_CONTENT_MISMATCH = "topology_content_mismatch"
    SYNTAX_CONTENT_MISMATCH = "syntax_content_mismatch"
    OUTCOME_INCONSISTENT = "outcome_inconsistent"
    DISPOSITION_COVERAGE_GAP = "disposition_coverage_gap"
    DISPOSITION_SURPLUS = "disposition_surplus"
    DISPOSITION_OCCURRENCE_MULTIPLICITY = "disposition_occurrence_multiplicity"
    DISPOSITION_KIND_MISMATCH = "disposition_kind_mismatch"
    DISPOSITION_ROOT_MISMATCH = "disposition_root_mismatch"
    SUPPORT_EDGE_ORDER_MISMATCH = "support_edge_order_mismatch"
    SUPPORT_EDGE_SURPLUS = "support_edge_surplus"
    SUPPORT_EDGE_MISSING = "support_edge_missing"
    SUPPORT_EDGE_ROOT_MISMATCH = "support_edge_root_mismatch"
    FANOUT_NOT_ONE = "fanout_not_one"
    FORGED_LEGAL_NODE_WITHOUT_SUPPORT = "forged_legal_node_without_support"
    BLANKET_HCONTAINER_TRANSPARENCY = "blanket_hcontainer_transparency"
    PUBLICATION_PROMOTED_TO_BODY_LOCUS = "publication_promoted_to_body_locus"
    ANNEX_SILENT_OMISSION = "annex_silent_omission"
    RESIDUAL_SUMMARY_INCOMPLETE = "residual_summary_incomplete"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"
    RELATION_ROOT_MISMATCH = "relation_root_mismatch"
    RELATION_ROOT_UNEXPECTED = "relation_root_unexpected"
    RELATION_ROOT_ABSENT = "relation_root_absent"
    COMPUTATION_ROOT_MISMATCH = "computation_root_mismatch"
    COUNT_FIELD_MISMATCH = "count_field_mismatch"
    EMPTY_SUCCESS_MAP = "empty_success_map"
    REFREEZE_MISMATCH = "refreeze_mismatch"
    DUAL_AUTHORITY_INTP_CLAIM = "dual_authority_intp_claim"


@dataclass(frozen=True, slots=True)
class FinlandScopedSourceLegalTopologyCheckResult:
    """Independent check result bound to the exact subject (READY §4.3).

    Non-granting topology-evidence commitment — not a selected-state or
    permit root.
    """

    request_root: str
    computation_root: str
    account_root: str
    relation_root: str | None
    outcome: ScopedSourceToLegalOutcome
    profile_id: str
    violations: tuple[ScopedSourceLegalTopologyCheckViolation, ...]
    check_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "check_root",
            check_root_for(
                request_root=self.request_root,
                computation_root=self.computation_root,
                account_root=self.account_root,
                relation_root=self.relation_root,
                outcome=self.outcome,
                profile_id=self.profile_id,
                violations=tuple(str(item) for item in self.violations),
            ),
        )


def _checker_attr(unit: FinlandFrozenSyntaxUnit, expanded_name: str) -> str | None:
    for key, value in unit.attributes:
        if key == expanded_name:
            return value
    return None


def _checker_insignificant(value: str | None) -> bool:
    return value is None or value.strip() == ""


def _checker_index_units(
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


def _checker_is_section(occ: FinlandSourceStructuralOccurrence) -> bool:
    return (
        occ.local_name == SECTION_LOCAL_NAME
        and occ.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
    )


def _checker_is_provisions_wrapper(unit: FinlandFrozenSyntaxUnit) -> bool:
    return (
        unit.kind is FrozenSyntaxUnitKind.ELEMENT
        and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
        and unit.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
        and _checker_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
        == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _checker_wrapper_attrs_allowed(unit: FinlandFrozenSyntaxUnit) -> bool:
    for key, _value in unit.attributes:
        if key not in ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES:
            return False
    return (
        _checker_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
        == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _checker_qualify_wrapper(
    *,
    wrapper: FinlandSourceStructuralOccurrence,
    wrapper_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> tuple[bool, str | None]:
    if not _checker_wrapper_attrs_allowed(wrapper_unit):
        return False, "carrier_text_tail_or_unknown_attribute"
    if not (
        _checker_insignificant(wrapper_unit.text)
        and _checker_insignificant(wrapper_unit.tail)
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
        if not _checker_insignificant(child_unit.tail):
            return False, "carrier_text_tail_or_unknown_attribute"
        element_children.append(child)
    if not element_children:
        return False, "outside_first_family"
    if not all(_checker_is_section(child) for child in element_children):
        return False, "mixed_or_nonsection_wrapper_children"
    return True, None


def _checker_disposition_id(
    kind: ScopedSourceLegalDispositionKind, occurrence_id: str
) -> str:
    return f"scoped:{kind.value}:{occurrence_id}"


def _checker_edge_id(
    carrier_id: str, ordinal: int, child_occurrence_id: str
) -> str:
    return f"scoped-edge:{carrier_id}:{ordinal}:{child_occurrence_id}"


def _checker_seal_disposition(
    *,
    revision_id: str,
    source_occurrence_id: str,
    kind: ScopedSourceLegalDispositionKind,
    legal_compartment: LegalCompartmentKind | None = None,
    residual_code: str | None = None,
) -> ScopedSourceLegalDispositionRow:
    disposition_id = _checker_disposition_id(kind, source_occurrence_id)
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


def _checker_seal_edge(
    *,
    revision_id: str,
    carrier_occurrence_id: str,
    child_occurrence_id: str,
    child_disposition_id: str,
    ordinal: int,
) -> ScopedSupportEdgeRow:
    edge_id = _checker_edge_id(
        carrier_occurrence_id, ordinal, child_occurrence_id
    )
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


def _checker_collect_descendants(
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


def _checker_derive_attempt(
    *,
    attempt: FinlandSourceTopologyAttempt,
    units: dict[str, FinlandFrozenSyntaxUnit],
    syntax_available: bool,
) -> tuple[
    list[ScopedSourceLegalDispositionRow],
    list[ScopedSupportEdgeRow],
]:
    """Independently derive the permitted disposition + edge shape."""
    dispositions: list[ScopedSourceLegalDispositionRow] = []
    edges: list[ScopedSupportEdgeRow] = []
    by_id = {occ.occurrence_id: occ for occ in attempt.occurrences}

    if not syntax_available:
        for occ in attempt.occurrences:
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_UNAVAILABLE,
                    residual_code="syntax_unavailable",
                )
            )
        return dispositions, edges

    primary_bodies = [
        occ
        for occ in attempt.occurrences
        if occ.carrier_marker is SourceCarrierMarker.PRIMARY_BODY
    ]
    primary_body = primary_bodies[0] if len(primary_bodies) == 1 else None

    qualified_carriers: dict[str, FinlandSourceStructuralOccurrence] = {}
    section_under_carrier: dict[str, str] = {}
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
            name_attr = _checker_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
            if (
                unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and name_attr in ANNEX_HCONTAINER_NAME_ATTRS
            ):
                annex_subtree_ids.add(child.occurrence_id)
                annex_subtree_ids |= _checker_collect_descendants(
                    child.occurrence_id, by_id
                )
                continue
            if (
                unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and name_attr in PUBLICATION_ONLY_HCONTAINER_NAME_ATTRS
            ) or child.local_name in PUBLICATION_ONLY_LOCAL_NAMES:
                publication_only_subtree_ids.add(child.occurrence_id)
                publication_only_subtree_ids |= _checker_collect_descendants(
                    child.occurrence_id, by_id
                )
                continue
            if not _checker_is_provisions_wrapper(unit):
                continue
            if child.channel is not SourcePopulationChannel.IN_POPULATION:
                continue
            ok, _reason = _checker_qualify_wrapper(
                wrapper=child,
                wrapper_unit=unit,
                by_id=by_id,
                units=units,
            )
            if not ok:
                continue
            qualified_carriers[child.occurrence_id] = child
            for section_occ in (
                by_id[cid]
                for cid in child.ordered_child_ids
                if cid in by_id and _checker_is_section(by_id[cid])
            ):
                section_under_carrier[section_occ.occurrence_id] = child.occurrence_id

    for occ in attempt.occurrences:
        unit = units.get(occ.syntax_unit_id)
        if occ.region is SourceRegionKind.ATTACHMENTS:
            annex_subtree_ids.add(occ.occurrence_id)
            continue
        if unit is None:
            continue
        name_attr = _checker_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
        if (
            unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
            and name_attr in ANNEX_HCONTAINER_NAME_ATTRS
            and occ.occurrence_id not in annex_subtree_ids
        ):
            annex_subtree_ids.add(occ.occurrence_id)
            annex_subtree_ids |= _checker_collect_descendants(
                occ.occurrence_id, by_id
            )

    section_ids = set(section_under_carrier)
    section_descendants: dict[str, str] = {}
    for section_id in section_ids:
        for desc in _checker_collect_descendants(section_id, by_id):
            section_descendants[desc] = section_id

    for occ in attempt.occurrences:
        unit = units.get(occ.syntax_unit_id)
        if occ.channel is SourcePopulationChannel.OUT_OF_POPULATION:
            if occ.local_name in PUBLICATION_ONLY_LOCAL_NAMES:
                kind = (
                    ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
                )
            else:
                kind = ScopedSourceLegalDispositionKind.OUT_OF_POPULATION_RETAINED
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=kind,
                )
            )
            continue
        if occ.carrier_marker is SourceCarrierMarker.PRIMARY_BODY:
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=(
                        ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
                    ),
                    legal_compartment=LegalCompartmentKind.BODY,
                )
            )
            continue
        if occ.carrier_marker is SourceCarrierMarker.PRIMARY_ATTACHMENTS:
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=(
                        ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
                    ),
                    legal_compartment=LegalCompartmentKind.ANNEX,
                )
            )
            continue
        if occ.carrier_marker in (
            SourceCarrierMarker.NESTED_OR_REPEATED_BODY,
            SourceCarrierMarker.NESTED_OR_REPEATED_ATTACHMENTS,
        ):
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_WITHHELD_AMBIGUOUS,
                    residual_code="nested_or_repeated_region_carrier",
                )
            )
            continue
        if occ.occurrence_id in publication_only_subtree_ids:
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=(
                        ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
                    ),
                    residual_code="publication_only_named_source",
                )
            )
            continue
        if (
            occ.occurrence_id in annex_subtree_ids
            or occ.region is SourceRegionKind.ATTACHMENTS
        ):
            name_attr = (
                None
                if unit is None
                else _checker_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
            )
            if (
                unit is not None
                and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and name_attr == ATTACHMENTS_NAME_ATTR
            ):
                dispositions.append(
                    _checker_seal_disposition(
                        revision_id=occ.revision_id,
                        source_occurrence_id=occ.occurrence_id,
                        kind=(
                            ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
                        ),
                        legal_compartment=LegalCompartmentKind.ANNEX,
                        residual_code="attachments_named_hcontainer_region",
                    )
                )
            elif unit is not None and (
                occ.local_name in PUBLICATION_ONLY_LOCAL_NAMES
                or name_attr in PUBLICATION_ONLY_HCONTAINER_NAME_ATTRS
            ):
                dispositions.append(
                    _checker_seal_disposition(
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
                    _checker_seal_disposition(
                        revision_id=occ.revision_id,
                        source_occurrence_id=occ.occurrence_id,
                        kind=(
                            ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD
                        ),
                        residual_code="attachments_region_child",
                    )
                )
            continue
        if occ.occurrence_id in qualified_carriers:
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER,
                )
            )
            continue
        if occ.occurrence_id in section_under_carrier:
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE,
                )
            )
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
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=kind,
                )
            )
            continue
        if (
            unit is not None
            and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
            and _checker_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
            == ATTACHMENTS_NAME_ATTR
        ):
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_WITHHELD_AMBIGUOUS,
                    residual_code="attachments_named_hcontainer_not_transparent",
                )
            )
            continue
        if (
            unit is not None
            and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
            and _checker_attr(unit, WRAPPER_NAME_ATTR_EXPANDED)
            == PROVISIONS_WRAPPER_NAME_ATTR
        ):
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_WITHHELD_AMBIGUOUS,
                    residual_code="unqualified_or_foreign_provisions_wrapper",
                )
            )
            continue
        if occ.local_name in PUBLICATION_ONLY_LOCAL_NAMES:
            dispositions.append(
                _checker_seal_disposition(
                    revision_id=occ.revision_id,
                    source_occurrence_id=occ.occurrence_id,
                    kind=(
                        ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
                    ),
                )
            )
            continue
        dispositions.append(
            _checker_seal_disposition(
                revision_id=occ.revision_id,
                source_occurrence_id=occ.occurrence_id,
                kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_WITHHELD_AMBIGUOUS,
                residual_code="unresolved_scoped_interpretation",
            )
        )

    disposition_by_occ = {row.source_occurrence_id: row for row in dispositions}
    for carrier_id, carrier in qualified_carriers.items():
        ordinal = 0
        for child_id in carrier.ordered_child_ids:
            child = by_id.get(child_id)
            if child is None or not _checker_is_section(child):
                continue
            child_disp = disposition_by_occ[child.occurrence_id]
            edges.append(
                _checker_seal_edge(
                    revision_id=carrier.revision_id,
                    carrier_occurrence_id=carrier_id,
                    child_occurrence_id=child.occurrence_id,
                    child_disposition_id=child_disp.disposition_id,
                    ordinal=ordinal,
                )
            )
            ordinal += 1
    return dispositions, edges


def _checker_syntax_content_root(
    syntax: FinlandFrozenSourceSyntax,
) -> str:
    return syntax_root_for(
        owned_bytes_digest=syntax.owned_bytes_digest,
        parser_freeze_policy_id=syntax.parser_freeze_policy_id,
        document_element=syntax.document_element,
        leading_units=syntax.leading_units,
        trailing_units=syntax.trailing_units,
        doctype_string=syntax.doctype_string,
        unit_count=syntax.unit_count,
    )


def check_finland_scoped_source_legal_topology(
    request: FinlandScopedSourceLegalTopologyRequest,
    computation: FinlandScopedSourceToLegalTopologyComputation,
) -> FinlandScopedSourceLegalTopologyCheckResult:
    """Return independent check result for ``computation`` against ``request``.

    Recomputes the embedded §2.1 topology check; a caller never supplies it.
    """
    topology = request.exact_source_topology
    return _check_scoped_source_legal_topology_given_topology_check(
        request,
        computation,
        check_finland_exact_source_topology(topology.request, topology),
    )


def _check_scoped_source_legal_topology_given_topology_check(
    request: FinlandScopedSourceLegalTopologyRequest,
    computation: FinlandScopedSourceToLegalTopologyComputation,
    topology_check_result: ExactSourceTopologyCheckResult,
) -> FinlandScopedSourceLegalTopologyCheckResult:
    """Scoped check consuming the topology check of this same computation.

    ``topology_check_result`` must have checked exactly
    ``request.exact_source_topology``; any other result raises.
    """
    topology_check = exact_source_topology_check_violations_for(
        topology_check_result, request.exact_source_topology
    )
    violations: list[ScopedSourceLegalTopologyCheckViolation] = []
    account = computation.account
    embedded = computation.request

    if embedded.request_root != request.request_root:
        violations.append(ScopedSourceLegalTopologyCheckViolation.REQUEST_ROOT_MISMATCH)
    if embedded != request:
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.REQUEST_CONTENT_MISMATCH
        )

    recomputed_request_root = scoped_source_legal_topology_request_root(
        profile_id=request.profile_id,
        tip_pin=request.tip_pin,
        work_id=request.work_id,
        topology_profile_id=request.topology_profile_id,
        parser_freeze_policy_id=request.parser_freeze_policy_id,
        topology_request_root=request.bound_topology_request_root,
        topology_account_root=request.bound_topology_account_root,
        topology_computation_root=request.bound_topology_computation_root,
        topology_root=request.bound_topology_root,
        topology_outcome=request.topology_outcome,
        revision_syntax_bindings=request.revision_syntax_bindings,
    )
    if request.request_root != recomputed_request_root:
        violations.append(ScopedSourceLegalTopologyCheckViolation.REQUEST_ROOT_MISMATCH)

    if request.profile_id != FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0:
        violations.append(ScopedSourceLegalTopologyCheckViolation.PROFILE_MISMATCH)

    topology = request.exact_source_topology
    topology_request = topology.request
    empty_owned = (
        len(topology_request.owned_byte_rows) == 0
        or all(len(row.owned_bytes) == 0 for row in topology_request.owned_byte_rows)
    )

    # Authenticate embedded §2.1 topology via the existing owner/checker — do
    # not invent a second source-topology owner (B-I1).
    if (
        request.bound_topology_request_root != topology_request.request_root
        or request.bound_topology_account_root != topology.account.account_root
        or request.bound_topology_computation_root != topology.computation_root
        or request.bound_topology_root != topology.topology_root
        or request.topology_outcome != topology.outcome
    ):
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.TOPOLOGY_CONTENT_MISMATCH
        )
    if topology_check:
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.TOPOLOGY_CONTENT_MISMATCH
        )

    # Re-freeze owned bytes; classify from authenticated syntax only (B-I1).
    owned_by_revision = {
        row.revision_id: row for row in topology_request.owned_byte_rows
    }
    authentic_syntax_by_revision: dict[str, FinlandFrozenSourceSyntax | None] = {}
    binding_by_revision = {
        binding.revision_id: binding for binding in request.revision_syntax_bindings
    }
    for revision_id, row in owned_by_revision.items():
        admission = admit_finland_frozen_source_syntax(
            row.owned_bytes,
            parser_freeze_policy_id=request.parser_freeze_policy_id,
        )
        authentic_syntax_by_revision[revision_id] = admission.syntax
        binding = binding_by_revision.get(revision_id)
        if binding is None:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SYNTAX_CONTENT_MISMATCH
            )
            continue
        if (
            binding.owned_bytes_digest != row.observed_content_digest
            or binding.parser_freeze_policy_id != request.parser_freeze_policy_id
        ):
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SYNTAX_CONTENT_MISMATCH
            )
        if binding.admission != admission:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SYNTAX_CONTENT_MISMATCH
            )
        if binding.syntax != admission.syntax:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SYNTAX_CONTENT_MISMATCH
            )
        if binding.syntax is not None:
            recomputed = _checker_syntax_content_root(binding.syntax)
            if (
                binding.syntax.syntax_root != recomputed
                or admission.syntax is None
                or binding.syntax.syntax_root != admission.syntax.syntax_root
            ):
                violations.append(
                    ScopedSourceLegalTopologyCheckViolation.REFREEZE_MISMATCH
                )
                violations.append(
                    ScopedSourceLegalTopologyCheckViolation.SYNTAX_CONTENT_MISMATCH
                )
        elif admission.syntax is not None:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SYNTAX_CONTENT_MISMATCH
            )
    for binding in request.revision_syntax_bindings:
        if binding.revision_id not in owned_by_revision:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SYNTAX_CONTENT_MISMATCH
            )

    expected_dispositions: list[ScopedSourceLegalDispositionRow] = []
    expected_edges: list[ScopedSupportEdgeRow] = []
    denominator_ids: set[str] = set()

    if (
        topology.outcome is SourceTopologyOutcome.PRODUCED
        and not empty_owned
        and topology.topology_root is not None
        and not topology_check
    ):
        for attempt in topology.account.attempts:
            if attempt.disposition is not SourceAttemptDisposition.PRODUCED:
                continue
            for occ in attempt.occurrences:
                denominator_ids.add(occ.occurrence_id)
            syntax = authentic_syntax_by_revision.get(attempt.revision_id)
            if syntax is None:
                units: dict[str, FinlandFrozenSyntaxUnit] = {}
                syntax_available = False
            else:
                units = _checker_index_units(
                    syntax.document_element,
                    leading=syntax.leading_units,
                    trailing=syntax.trailing_units,
                )
                syntax_available = True
            derived_d, derived_e = _checker_derive_attempt(
                attempt=attempt,
                units=units,
                syntax_available=syntax_available,
            )
            expected_dispositions.extend(derived_d)
            expected_edges.extend(derived_e)
    elif account.dispositions:
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.TOPOLOGY_NOT_PRODUCED_BUT_ACCOUNT_PRESENT
        )

    # B-I2: exact one disposition per occurrence before any dict collapse.
    actual_occ_ids = [row.source_occurrence_id for row in account.dispositions]
    if len(actual_occ_ids) != len(set(actual_occ_ids)):
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.DISPOSITION_OCCURRENCE_MULTIPLICITY
        )
    if denominator_ids and len(account.dispositions) != len(denominator_ids):
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.DISPOSITION_OCCURRENCE_MULTIPLICITY
        )
    for row in account.dispositions:
        canonical_id = _checker_disposition_id(row.kind, row.source_occurrence_id)
        canonical_root = disposition_root_for(
            disposition_id=canonical_id,
            revision_id=row.revision_id,
            source_occurrence_id=row.source_occurrence_id,
            kind=row.kind,
            legal_compartment=row.legal_compartment,
            residual_code=row.residual_code,
        )
        if row.disposition_id != canonical_id or row.disposition_root != canonical_root:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.DISPOSITION_ROOT_MISMATCH
            )

    expected_by_occ = {
        row.source_occurrence_id: row for row in expected_dispositions
    }
    actual_by_occ = {row.source_occurrence_id: row for row in account.dispositions}

    if denominator_ids:
        if not denominator_ids.issubset(actual_by_occ):
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.DISPOSITION_COVERAGE_GAP
            )
            # Annex silent omission: attachments-region or expected annex rows missing.
            attachments_ids = {
                occ.occurrence_id
                for attempt in topology.account.attempts
                for occ in attempt.occurrences
                if occ.region is SourceRegionKind.ATTACHMENTS
            }
            expected_annex_ids = {
                row.source_occurrence_id
                for row in expected_dispositions
                if row.kind
                in (
                    ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD,
                    ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_UNAVAILABLE,
                    ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_CONTRADICTED,
                    ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
                    ScopedSourceLegalDispositionKind.OUTSIDE_SCOPED_ATTACHMENT,
                    ScopedSourceLegalDispositionKind.LEGAL_ANNEX_OR_ATTACHMENT_CANDIDATE,
                )
                or (
                    row.kind
                    is ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
                    and row.legal_compartment is LegalCompartmentKind.ANNEX
                )
            }
            if (attachments_ids | expected_annex_ids) - set(actual_by_occ):
                violations.append(
                    ScopedSourceLegalTopologyCheckViolation.ANNEX_SILENT_OMISSION
                )
        if not set(actual_by_occ).issubset(denominator_ids):
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.DISPOSITION_SURPLUS
            )

    for occ_id, expected in expected_by_occ.items():
        actual = actual_by_occ.get(occ_id)
        if actual is None:
            continue
        if (
            actual.kind != expected.kind
            or actual.legal_compartment != expected.legal_compartment
            or actual.residual_code != expected.residual_code
        ):
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.DISPOSITION_KIND_MISMATCH
            )
        if actual.disposition_root != expected.disposition_root:
            # Local reseal may match a false shape; still flag root mismatch
            # against independently expected root.
            if actual.disposition_root != disposition_root_for(
                disposition_id=actual.disposition_id,
                revision_id=actual.revision_id,
                source_occurrence_id=actual.source_occurrence_id,
                kind=actual.kind,
                legal_compartment=actual.legal_compartment,
                residual_code=actual.residual_code,
            ):
                violations.append(
                    ScopedSourceLegalTopologyCheckViolation.DISPOSITION_ROOT_MISMATCH
                )
            else:
                violations.append(
                    ScopedSourceLegalTopologyCheckViolation.DISPOSITION_KIND_MISMATCH
                )

        # Hostile: publication/conclusions promoted to body legal locus.
        if (
            expected.kind
            in (
                ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY,
                ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
                ScopedSourceLegalDispositionKind.OUT_OF_POPULATION_RETAINED,
            )
            and actual.kind
            is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
        ):
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.PUBLICATION_PROMOTED_TO_BODY_LOCUS
            )

        # Hostile: attachments hcontainer claimed transparent.
        if (
            expected.residual_code == "attachments_named_hcontainer_not_transparent"
            and actual.kind
            is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
        ):
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.BLANKET_HCONTAINER_TRANSPARENCY
            )

    # Support-edge order + fanout.
    expected_edge_keys = {
        (
            edge.carrier_occurrence_id,
            edge.ordinal,
            edge.child_occurrence_id,
            edge.child_disposition_id,
        ): edge
        for edge in expected_edges
    }
    actual_edge_keys = {
        (
            edge.carrier_occurrence_id,
            edge.ordinal,
            edge.child_occurrence_id,
            edge.child_disposition_id,
        ): edge
        for edge in account.support_edges
    }
    if set(expected_edge_keys) - set(actual_edge_keys):
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_MISSING
        )
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_ORDER_MISMATCH
        )
    if set(actual_edge_keys) - set(expected_edge_keys):
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_SURPLUS
        )
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_ORDER_MISMATCH
        )
    for actual_edge in account.support_edges:
        recomputed_edge_root = support_edge_root_for(
            edge_id=actual_edge.edge_id,
            revision_id=actual_edge.revision_id,
            carrier_occurrence_id=actual_edge.carrier_occurrence_id,
            child_occurrence_id=actual_edge.child_occurrence_id,
            child_disposition_id=actual_edge.child_disposition_id,
            ordinal=actual_edge.ordinal,
        )
        if actual_edge.edge_root != recomputed_edge_root:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_ROOT_MISMATCH
            )
        # Canonical edge id must bind carrier/ordinal/child — reject stale
        # labels that retain an old leaf under a forged edge_id/revision.
        canonical_edge_id = _checker_edge_id(
            actual_edge.carrier_occurrence_id,
            actual_edge.ordinal,
            actual_edge.child_occurrence_id,
        )
        if actual_edge.edge_id != canonical_edge_id:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_ROOT_MISMATCH
            )
    for key, expected_edge in expected_edge_keys.items():
        actual_edge = actual_edge_keys.get(key)
        if actual_edge is None:
            continue
        if actual_edge.edge_root != expected_edge.edge_root:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_ROOT_MISMATCH
            )
        if actual_edge.revision_id != expected_edge.revision_id:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_ROOT_MISMATCH
            )

    # Fanout: each legal-node child supported by exactly one edge.
    child_fanout: dict[str, int] = {}
    for edge in account.support_edges:
        child_fanout[edge.child_occurrence_id] = (
            child_fanout.get(edge.child_occurrence_id, 0) + 1
        )
    if any(count != 1 for count in child_fanout.values()):
        violations.append(ScopedSourceLegalTopologyCheckViolation.FANOUT_NOT_ONE)

    legal_node_ids = {
        row.source_occurrence_id
        for row in account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
    }
    supported_children = {edge.child_occurrence_id for edge in account.support_edges}
    if legal_node_ids - supported_children:
        # Only flag when expected also has those as legal nodes (forged extras).
        expected_legal = {
            row.source_occurrence_id
            for row in expected_dispositions
            if row.kind
            is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
        }
        forged = legal_node_ids - supported_children - expected_legal
        unsupported_expected = (legal_node_ids & expected_legal) - supported_children
        if forged or unsupported_expected:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.FORGED_LEGAL_NODE_WITHOUT_SUPPORT
            )

    # Independently fold expected outcome.
    if request.profile_id != FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0:
        expected_outcome = ScopedSourceToLegalOutcome.UNAVAILABLE
    elif (
        topology.outcome is not SourceTopologyOutcome.PRODUCED
        or empty_owned
        or topology.topology_root is None
    ):
        expected_outcome = ScopedSourceToLegalOutcome.UNAVAILABLE
    elif any(
        row.kind
        in (
            ScopedSourceLegalDispositionKind.SOURCE_NODE_CONTRADICTED,
            ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_CONTRADICTED,
        )
        for row in expected_dispositions
    ):
        expected_outcome = ScopedSourceToLegalOutcome.CONTRADICTED
    elif any(
        row.kind is ScopedSourceLegalDispositionKind.SOURCE_NODE_UNAVAILABLE
        for row in expected_dispositions
    ):
        expected_outcome = ScopedSourceToLegalOutcome.UNAVAILABLE
    elif len(expected_dispositions) != len(denominator_ids):
        expected_outcome = ScopedSourceToLegalOutcome.CONTRADICTED
    else:
        expected_outcome = ScopedSourceToLegalOutcome.PRODUCED

    if computation.outcome != expected_outcome:
        violations.append(ScopedSourceLegalTopologyCheckViolation.OUTCOME_INCONSISTENT)

    if (
        expected_outcome is ScopedSourceToLegalOutcome.PRODUCED
        and not expected_dispositions
        and denominator_ids
    ):
        violations.append(ScopedSourceLegalTopologyCheckViolation.EMPTY_SUCCESS_MAP)

    # Count fields.
    annex_kinds = {
        ScopedSourceLegalDispositionKind.LEGAL_ANNEX_OR_ATTACHMENT_CANDIDATE,
        ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
        ScopedSourceLegalDispositionKind.OUTSIDE_SCOPED_ATTACHMENT,
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD,
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_UNAVAILABLE,
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_CONTRADICTED,
    }
    annex_count = sum(
        1
        for row in account.dispositions
        if row.kind in annex_kinds
        or (
            row.kind
            is ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
            and row.legal_compartment is LegalCompartmentKind.ANNEX
        )
    )
    transparent = sum(
        1
        for row in account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
    )
    legal_nodes = sum(
        1
        for row in account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
    )
    publication = sum(
        1
        for row in account.dispositions
        if row.kind
        in (
            ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY,
            ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
        )
    )
    if (
        account.disposition_count != len(account.dispositions)
        or account.support_edge_count != len(account.support_edges)
        or account.transparent_carrier_count != transparent
        or account.legal_node_candidate_count != legal_nodes
        or account.annex_disposition_count != annex_count
        or account.publication_only_count != publication
    ):
        violations.append(ScopedSourceLegalTopologyCheckViolation.COUNT_FIELD_MISMATCH)

    # B-I3: residual summary must conserve disposition residual witnesses.
    expected_witnesses = set(
        disposition_residual_witness_codes(tuple(expected_dispositions))
    )
    actual_witnesses = set(disposition_residual_witness_codes(account.dispositions))
    summary_codes = set(account.residual_codes)
    if not actual_witnesses.issubset(summary_codes):
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.RESIDUAL_SUMMARY_INCOMPLETE
        )
    annex_summary = {
        code
        for code in summary_codes
        if code.startswith("AnnexInterpretation")
    }
    if annex_summary != actual_witnesses or (
        expected_witnesses and expected_witnesses != actual_witnesses
    ):
        # Expected≠actual already covered by kind mismatch; summary must not
        # invent or erase annex residual witnesses relative to dispositions.
        if annex_summary != actual_witnesses:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.RESIDUAL_SUMMARY_INCOMPLETE
            )

    expected_relation = relation_root_for(
        dispositions=account.dispositions,
        support_edges=account.support_edges,
    )
    if account.relation_root != expected_relation:
        violations.append(ScopedSourceLegalTopologyCheckViolation.RELATION_ROOT_MISMATCH)

    expected_account_root = account_root_for(
        dispositions=account.dispositions,
        support_edges=account.support_edges,
        disposition_count=account.disposition_count,
        support_edge_count=account.support_edge_count,
        transparent_carrier_count=account.transparent_carrier_count,
        legal_node_candidate_count=account.legal_node_candidate_count,
        annex_disposition_count=account.annex_disposition_count,
        publication_only_count=account.publication_only_count,
        residual_codes=account.residual_codes,
        relation_root=account.relation_root,
    )
    if account.account_root != expected_account_root:
        violations.append(ScopedSourceLegalTopologyCheckViolation.ACCOUNT_ROOT_MISMATCH)

    if computation.outcome is ScopedSourceToLegalOutcome.PRODUCED:
        if computation.relation_root is None:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.RELATION_ROOT_ABSENT
            )
        elif computation.relation_root != account.relation_root:
            violations.append(
                ScopedSourceLegalTopologyCheckViolation.RELATION_ROOT_MISMATCH
            )
    elif computation.relation_root is not None:
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.RELATION_ROOT_UNEXPECTED
        )

    expected_computation_root = computation_root_for(
        request_root=request.request_root,
        outcome=computation.outcome,
        account_root=account.account_root,
        relation_root=computation.relation_root,
    )
    if computation.computation_root != expected_computation_root:
        violations.append(
            ScopedSourceLegalTopologyCheckViolation.COMPUTATION_ROOT_MISMATCH
        )

    sealed_violations = tuple(dict.fromkeys(violations))
    return FinlandScopedSourceLegalTopologyCheckResult(
        request_root=request.request_root,
        computation_root=computation.computation_root,
        account_root=account.account_root,
        relation_root=computation.relation_root,
        outcome=computation.outcome,
        profile_id=request.profile_id,
        violations=sealed_violations,
    )
