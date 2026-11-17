"""Independent checker for Finland exact source-topology accounts.

Re-freezes request-bound bytes via the trusted freezer and independently
enumerates the expected population and attempt shape. Does **not** import or
call the producer ``compute`` module, BSS role recompute, CSS, archive lookup,
elaboration, seed, replay, timeline, PIT, or oracle.

Region classification is derived here from declarative profile constants only;
it is not shared as an executable dispatch with the producer.
"""

from dataclasses import InitVar, dataclass, field
from enum import StrEnum
from typing import Never, SupportsIndex

from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.base_source_set.request import (
    FinlandBaseSourceReadBinding,
    FinlandSelectedBaseSourceUse,
    selected_base_source_use_root,
)
from lawvm.finland.exact_source_topology.account import (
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
    occurrence_leaf,
    population_root_for,
)
from lawvm.finland.exact_source_topology.request import (
    FinlandExactSourceTopologyRequest,
    FinlandOwnedSourceByteRow,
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
    REQUEST_CONTENT_MISMATCH = "request_content_mismatch"
    SELECTED_USE_CORRESPONDENCE = "selected_use_correspondence"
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
    ATTEMPT_SHAPE_MISMATCH = "attempt_shape_mismatch"
    DUPLICATE_ATTEMPT_REVISION = "duplicate_attempt_revision"
    ATTEMPT_SET_MISMATCH = "attempt_set_mismatch"
    TOPOLOGY_ROOT_MISMATCH = "topology_root_mismatch"
    TOPOLOGY_ROOT_UNEXPECTED = "topology_root_unexpected"
    TOPOLOGY_ROOT_ABSENT = "topology_root_absent"
    COMPUTATION_ROOT_MISMATCH = "computation_root_mismatch"
    OUTCOME_INCONSISTENT = "outcome_inconsistent"
    EMPTY_SELECTION_NOT_UNAVAILABLE = "empty_selection_not_unavailable"
    DIGEST_MISMATCH_NOT_CONTRADICTED = "digest_mismatch_not_contradicted"
    DOCTYPE_NOT_WITHHELD = "doctype_not_withheld"
    MALFORMED_NOT_WITHHELD = "malformed_not_withheld"
    CAPACITY_NOT_UNAVAILABLE = "capacity_not_unavailable"
    COUNT_FIELD_MISMATCH = "count_field_mismatch"
    BYTE_DIGEST_MISMATCH = "byte_digest_mismatch"
    PRODUCED_WITH_BSS_GAP = "produced_with_bss_gap"
    INVENTED_ATTEMPT_ON_EMPTY_SELECTION = "invented_attempt_on_empty_selection"
    ACCOUNT_FLAG_MISMATCH = "account_flag_mismatch"
    REFUSAL_POPULATION_PRESENT = "refusal_population_present"


_EXACT_SOURCE_TOPOLOGY_CHECK_SEAL = object()


@dataclass(frozen=True, slots=True)
class ExactSourceTopologyCheckResult:
    """Independent topology-check violations bound to one checked subject.

    Minted only by ``check_finland_exact_source_topology``. A later step of the
    same computation may consume it through
    ``exact_source_topology_check_violations_for``, which refuses a result
    checked over any other computation object. Non-granting evidence; an empty
    ``violations`` tuple is not a permit.

    This evidence belongs to the exact objects checked in this process;
    copying or serialization requires recomputing the checker instead.
    """

    request: FinlandExactSourceTopologyRequest = field(compare=False, repr=False)
    computation: FinlandExactSourceTopologyComputation = field(
        compare=False, repr=False
    )
    request_root: str
    computation_root: str
    topology_root: str | None
    violations: tuple[ExactSourceTopologyCheckViolation, ...]
    _seal: InitVar[object]

    def __post_init__(self, _seal: object) -> None:
        if _seal is not _EXACT_SOURCE_TOPOLOGY_CHECK_SEAL:
            raise TypeError(
                "ExactSourceTopologyCheckResult is minted only by "
                "check_finland_exact_source_topology"
            )

    def __bool__(self) -> bool:
        raise TypeError(
            "ExactSourceTopologyCheckResult has no truth value; read .violations"
        )

    def __copy__(self) -> Never:
        raise TypeError(
            "ExactSourceTopologyCheckResult cannot be copied or serialized; "
            "recompute the checker"
        )

    def __deepcopy__(self, memo: dict[int, object]) -> Never:
        self.__copy__()

    def __reduce__(self) -> Never:
        self.__copy__()

    def __reduce_ex__(self, protocol: SupportsIndex, /) -> Never:
        self.__copy__()


def exact_source_topology_check_violations_for(
    result: ExactSourceTopologyCheckResult,
    computation: FinlandExactSourceTopologyComputation,
) -> tuple[ExactSourceTopologyCheckViolation, ...]:
    """Return ``result.violations`` only when it checked exactly ``computation``.

    The result must be the checker-minted carrier for this computation object
    against its own embedded request, with the roots it held when checked.
    Anything else raises: a step never consumes a check of another subject.
    """
    if (
        type(result) is not ExactSourceTopologyCheckResult
        or result.computation is not computation
        or result.request is not computation.request
        or result.request_root != computation.request.request_root
        or result.computation_root != computation.computation_root
        or result.topology_root != computation.topology_root
    ):
        raise ValueError(
            "exact source-topology check result is not bound to this computation"
        )
    return result.violations


def _checker_carrier_region_kind(
    namespace_uri: str, local_name: str
) -> SourceRegionKind | None:
    """Checker-local region classification from declarative name constants."""
    key = (namespace_uri, local_name)
    if key not in REGION_CARRIER_NAMES:
        return None
    if local_name in ATTACHMENTS_CARRIER_LOCAL_NAMES:
        return SourceRegionKind.ATTACHMENTS
    if local_name in BODY_CARRIER_LOCAL_NAMES:
        return SourceRegionKind.BODY
    return None


def _checker_selected_revisions(
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...],
) -> tuple[str, ...]:
    """Checker-local revision denominator; not shared with the producer enumerator."""
    seen: dict[str, None] = {}
    for use in selected_uses:
        seen.setdefault(use.revision_id, None)
    return tuple(seen)


def _checker_uses_for_revision(
    selected_uses: tuple[FinlandSelectedBaseSourceUse, ...],
    revision_id: str,
) -> tuple[FinlandSelectedBaseSourceUse, ...]:
    return tuple(use for use in selected_uses if use.revision_id == revision_id)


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


def _eid(unit: FinlandFrozenSyntaxUnit) -> str | None:
    for key, value in unit.attributes:
        local = key.rsplit("}", 1)[-1]
        if local == "eId":
            return value
    return None


def _select_d(
    document_element: FinlandFrozenSyntaxUnit,
) -> tuple[FinlandFrozenSyntaxUnit | None, tuple[str, ...]]:
    """Checker-local outer document selection (does not call producer helpers)."""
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
        return None, ("outer_document_root_count_not_one",)
    return None, ("unsupported_envelope",)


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


def _checker_partition(
    *,
    revision_id: str,
    syntax: FinlandFrozenSourceSyntax,
) -> SourcePopulationPartition:
    """Independent population enumeration over frozen syntax (checker-owned)."""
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
    selected_root, residuals_t = _select_d(document)
    residuals = list(residuals_t)
    if selected_root is None:
        rows = peripheral + _checker_all_out(revision_id, document)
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
    document_root: FinlandFrozenSyntaxUnit = selected_root

    body_seen = 0
    attachments_seen = 0
    rows: list[FinlandSourceStructuralOccurrence] = list(peripheral)

    def walk(
        unit: FinlandFrozenSyntaxUnit,
        *,
        parent_occurrence_id: str | None,
        under_d: bool,
        enclosing_region: SourceRegionKind | None,
    ) -> str:
        # ``enclosing_region`` is the region of the nearest strict-ancestor
        # carrier at or under the selected root, threaded down this one walk.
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

        region_for_children = enclosing_region
        if not under_d:
            region = SourceRegionKind.OUTSIDE_DOCUMENT_ELEMENT
            channel = SourcePopulationChannel.OUT_OF_POPULATION
            marker = SourceCarrierMarker.NONE
            wrapper = SourceWrapperKind.OUT_OF_SCOPE
        else:
            own_region = _checker_carrier_region_kind(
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
                region_for_children = SourceRegionKind.BODY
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
                region_for_children = SourceRegionKind.ATTACHMENTS
            elif own_region is None:
                inherited = enclosing_region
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

        child_ids = [
            walk(
                child,
                parent_occurrence_id=occurrence_id,
                under_d=under_d or child.unit_id == document_root.unit_id,
                enclosing_region=region_for_children,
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
        enclosing_region=None,
    )
    if body_seen == 0:
        residuals.append("zero_body_carriers")
    ordered = tuple(
        sorted(rows, key=lambda row: (row.source_path, row.occurrence_id))
    )
    conflict = _identifier_conflict_residual(ordered)
    if conflict is not None:
        residuals.append(conflict)
    return SourcePopulationPartition(
        occurrences=ordered,
        residual_codes=tuple(residuals),
        partition_complete=not residuals,
    )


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


def _seal_expected_attempt(
    *,
    revision_id: str,
    disposition: SourceAttemptDisposition,
    owned_bytes_digest: str | None,
    syntax_root: str | None,
    population_root: str | None,
    occurrences: tuple[FinlandSourceStructuralOccurrence, ...],
    role_use_roots: tuple[str, ...],
    residual_codes: tuple[str, ...],
) -> FinlandSourceTopologyAttempt:
    return FinlandSourceTopologyAttempt(
        revision_id=revision_id,
        disposition=disposition,
        owned_bytes_digest=owned_bytes_digest,
        syntax_root=syntax_root,
        population_root=population_root,
        occurrences=occurrences,
        role_use_roots=role_use_roots,
        residual_codes=residual_codes,
        attempt_root=attempt_root_for(
            revision_id=revision_id,
            disposition=disposition,
            owned_bytes_digest=owned_bytes_digest,
            syntax_root=syntax_root,
            population_root=population_root,
            occurrences=occurrences,
            role_use_roots=role_use_roots,
            residual_codes=residual_codes,
        ),
    )


def _derive_expected_attempt(
    request: FinlandExactSourceTopologyRequest,
    *,
    revision_id: str,
    uses: tuple[FinlandSelectedBaseSourceUse, ...],
    row: FinlandOwnedSourceByteRow | None,
) -> FinlandSourceTopologyAttempt:
    """Independently derive the complete permitted attempt shape."""
    role_use_roots = tuple(use.selected_use_root for use in uses)
    if row is None:
        return _seal_expected_attempt(
            revision_id=revision_id,
            disposition=SourceAttemptDisposition.UNAVAILABLE,
            owned_bytes_digest=None,
            syntax_root=None,
            population_root=None,
            occurrences=(),
            role_use_roots=role_use_roots,
            residual_codes=("missing_owned_bytes",),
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
        return _seal_expected_attempt(
            revision_id=revision_id,
            disposition=SourceAttemptDisposition.CONTRADICTED,
            owned_bytes_digest=observed,
            syntax_root=None,
            population_root=None,
            occurrences=(),
            role_use_roots=role_use_roots,
            residual_codes=tuple(["digest_mismatch", *residuals]),
        )

    admission = admit_finland_frozen_source_syntax(
        row.owned_bytes,
        parser_freeze_policy_id=request.parser_freeze_policy_id,
    )
    if admission.kind is FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE:
        return _seal_expected_attempt(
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
        )
    if admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_DOCTYPE:
        return _seal_expected_attempt(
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
        )
    if admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED:
        return _seal_expected_attempt(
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
        )
    if (
        admission.kind is not FrozenSyntaxAdmissionKind.ADMITTED
        or admission.syntax is None
    ):
        return _seal_expected_attempt(
            revision_id=revision_id,
            disposition=SourceAttemptDisposition.WITHHELD,
            owned_bytes_digest=admission.owned_bytes_digest,
            syntax_root=None,
            population_root=None,
            occurrences=(),
            role_use_roots=role_use_roots,
            residual_codes=("freeze_not_admitted",),
        )

    partition = _checker_partition(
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
    return _seal_expected_attempt(
        revision_id=revision_id,
        disposition=disposition,
        owned_bytes_digest=admission.owned_bytes_digest,
        syntax_root=admission.syntax.syntax_root,
        population_root=population_root,
        occurrences=partition.occurrences,
        role_use_roots=role_use_roots,
        residual_codes=tuple([*residuals, *partition.residual_codes]),
    )


def _fold_expected_outcome(
    dispositions: tuple[SourceAttemptDisposition, ...],
    *,
    empty_selection: bool,
    inherited_bss_gap: bool,
    bss_outcome: BaseSourceSetOutcome,
    bss_source_set_root: str | None,
    read_bindings: tuple[FinlandBaseSourceReadBinding, ...],
) -> SourceTopologyOutcome:
    if empty_selection:
        return SourceTopologyOutcome.UNAVAILABLE
    if not dispositions and bss_outcome is not BaseSourceSetOutcome.PRODUCED:
        return SourceTopologyOutcome.UNAVAILABLE
    if any(d is SourceAttemptDisposition.CONTRADICTED for d in dispositions):
        return SourceTopologyOutcome.CONTRADICTED
    if any(d is SourceAttemptDisposition.UNAVAILABLE for d in dispositions):
        return SourceTopologyOutcome.UNAVAILABLE
    if any(d is SourceAttemptDisposition.WITHHELD for d in dispositions):
        return SourceTopologyOutcome.WITHHELD
    if inherited_bss_gap or _retained_bss_blocks_produced(
        bss_outcome=bss_outcome,
        bss_source_set_root=bss_source_set_root,
        read_bindings=read_bindings,
    ):
        return SourceTopologyOutcome.WITHHELD
    if dispositions and all(d is SourceAttemptDisposition.PRODUCED for d in dispositions):
        return SourceTopologyOutcome.PRODUCED
    return SourceTopologyOutcome.WITHHELD


def _residual_set(codes: tuple[str, ...]) -> frozenset[str]:
    return frozenset(codes)


def _compare_attempt_shape(
    actual: FinlandSourceTopologyAttempt,
    expected: FinlandSourceTopologyAttempt,
    violations: list[ExactSourceTopologyCheckViolation],
) -> None:
    if actual.revision_id != expected.revision_id:
        violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH)
    if actual.disposition != expected.disposition:
        violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH)
        if expected.disposition is SourceAttemptDisposition.CONTRADICTED:
            violations.append(
                ExactSourceTopologyCheckViolation.DIGEST_MISMATCH_NOT_CONTRADICTED
            )
        if (
            expected.disposition is SourceAttemptDisposition.WITHHELD
            and "doctype_refusal" in expected.residual_codes
        ):
            violations.append(ExactSourceTopologyCheckViolation.DOCTYPE_NOT_WITHHELD)
        if (
            expected.disposition is SourceAttemptDisposition.WITHHELD
            and "malformed_xml" in expected.residual_codes
        ):
            violations.append(ExactSourceTopologyCheckViolation.MALFORMED_NOT_WITHHELD)
        if (
            expected.disposition is SourceAttemptDisposition.UNAVAILABLE
            and any(
                code.startswith("parser_capacity:") or code == "resource_refusal"
                for code in expected.residual_codes
            )
        ):
            violations.append(ExactSourceTopologyCheckViolation.CAPACITY_NOT_UNAVAILABLE)
    if actual.owned_bytes_digest != expected.owned_bytes_digest:
        violations.append(ExactSourceTopologyCheckViolation.BYTE_DIGEST_MISMATCH)
    if actual.syntax_root != expected.syntax_root:
        violations.append(ExactSourceTopologyCheckViolation.SYNTAX_ROOT_MISMATCH)
    if actual.population_root != expected.population_root:
        violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH)
    if tuple(actual.role_use_roots) != tuple(expected.role_use_roots):
        violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH)
    if _residual_set(actual.residual_codes) != _residual_set(expected.residual_codes):
        violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH)

    # Freeze/digest/missing-byte refusals carry no population. Partition-level
    # Withheld (id conflict, unsupported envelope, …) retains structural rows.
    if expected.syntax_root is None:
        if actual.occurrences or actual.population_root is not None:
            violations.append(
                ExactSourceTopologyCheckViolation.REFUSAL_POPULATION_PRESENT
            )
    elif expected.disposition is SourceAttemptDisposition.PRODUCED:
        if actual.population_root is None:
            violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH)

    expected_ids = {occ.occurrence_id for occ in expected.occurrences}
    actual_ids = {occ.occurrence_id for occ in actual.occurrences}
    if not expected_ids.issubset(actual_ids):
        violations.append(ExactSourceTopologyCheckViolation.POPULATION_SUBSET)
    if not actual_ids.issubset(expected_ids):
        violations.append(ExactSourceTopologyCheckViolation.POPULATION_SURPLUS)

    expected_by_id = {occ.occurrence_id: occ for occ in expected.occurrences}
    for actual_occ in actual.occurrences:
        expected_occ = expected_by_id.get(actual_occ.occurrence_id)
        if expected_occ is None:
            continue
        if occurrence_leaf(actual_occ) != occurrence_leaf(expected_occ):
            violations.append(ExactSourceTopologyCheckViolation.OCCURRENCE_MISMATCH)
        if actual_occ.parent_occurrence_id != expected_occ.parent_occurrence_id:
            violations.append(ExactSourceTopologyCheckViolation.PARENT_INTEGRITY)
        if actual_occ.ordered_child_ids != expected_occ.ordered_child_ids:
            violations.append(ExactSourceTopologyCheckViolation.ORDER_MISMATCH)
        if actual_occ.region != expected_occ.region:
            violations.append(ExactSourceTopologyCheckViolation.REGION_MISMATCH)

    if actual.attempt_root != expected.attempt_root:
        # Candidate may have resealed a false shape with a matching local hash.
        if actual.attempt_root != attempt_root_for(
            revision_id=actual.revision_id,
            disposition=actual.disposition,
            owned_bytes_digest=actual.owned_bytes_digest,
            syntax_root=actual.syntax_root,
            population_root=actual.population_root,
            occurrences=actual.occurrences,
            role_use_roots=actual.role_use_roots,
            residual_codes=actual.residual_codes,
        ):
            violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_ROOT_MISMATCH)
        else:
            violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH)


def _verify_selected_use_correspondence(
    request: FinlandExactSourceTopologyRequest,
    violations: list[ExactSourceTopologyCheckViolation],
) -> None:
    selected_revisions = set(_checker_selected_revisions(request.selected_uses))
    carried_roots = tuple(use.selected_use_root for use in request.selected_uses)
    if carried_roots != request.selected_use_roots:
        violations.append(ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE)
    if set(carried_roots) != set(request.selected_use_roots):
        violations.append(ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE)
    for use in request.selected_uses:
        canonical_root = selected_base_source_use_root(
            role=use.role,
            work_id=use.work_id,
            revision_id=use.revision_id,
            content_digest=use.content_digest,
            expression_language=use.expression_language,
        )
        if use.selected_use_root != canonical_root:
            violations.append(
                ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
            )
        if use.work_id != request.work_id:
            violations.append(
                ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
            )
    owned_revisions: set[str] = set()
    for row in request.owned_byte_rows:
        if row.revision_id in owned_revisions:
            violations.append(
                ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
            )
        owned_revisions.add(row.revision_id)
        if not request.selected_uses:
            if row.selected_use_roots or request.selected_use_roots:
                violations.append(
                    ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
                )
            if row.expected_content_digest != row.observed_content_digest:
                violations.append(
                    ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
                )
            continue
        if row.revision_id not in selected_revisions:
            violations.append(
                ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
            )
            continue
        uses = _checker_uses_for_revision(request.selected_uses, row.revision_id)
        expected_roots = tuple(use.selected_use_root for use in uses)
        expected_digest = uses[0].content_digest
        if tuple(row.selected_use_roots) != expected_roots:
            violations.append(
                ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
            )
        if row.expected_content_digest != expected_digest:
            violations.append(
                ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
            )
        if any(use.content_digest != expected_digest for use in uses):
            violations.append(
                ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE
            )


def check_finland_exact_source_topology(
    request: FinlandExactSourceTopologyRequest,
    computation: FinlandExactSourceTopologyComputation,
) -> ExactSourceTopologyCheckResult:
    """Return independent violations for ``computation`` against ``request``."""
    if (
        type(request) is not FinlandExactSourceTopologyRequest
        or type(computation) is not FinlandExactSourceTopologyComputation
    ):
        raise TypeError("exact source-topology check requires exact immutable subjects")
    violations: list[ExactSourceTopologyCheckViolation] = []
    account = computation.account
    embedded = computation.request

    if embedded.request_root != request.request_root:
        violations.append(ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH)
    if embedded != request:
        violations.append(ExactSourceTopologyCheckViolation.REQUEST_CONTENT_MISMATCH)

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
        selected_uses=request.selected_uses,
        selected_use_roots=request.selected_use_roots,
        read_bindings=request.read_bindings,
        owned_byte_rows=request.owned_byte_rows,
        inherited_bss_gap=request.inherited_bss_gap,
    )
    if request.request_root != recomputed_request_root:
        violations.append(ExactSourceTopologyCheckViolation.REQUEST_ROOT_MISMATCH)

    embedded_recomputed_root = exact_source_topology_request_root(
        profile_id=embedded.profile_id,
        tip_pin=embedded.tip_pin,
        work_id=embedded.work_id,
        parser_freeze_policy_id=embedded.parser_freeze_policy_id,
        bss_request_root=embedded.bss_request_root,
        bss_account_root=embedded.bss_account_root,
        bss_claim_root=embedded.bss_claim_root,
        bss_source_set_root=embedded.bss_source_set_root,
        bss_outcome=embedded.bss_outcome,
        selected_uses=embedded.selected_uses,
        selected_use_roots=embedded.selected_use_roots,
        read_bindings=embedded.read_bindings,
        owned_byte_rows=embedded.owned_byte_rows,
        inherited_bss_gap=embedded.inherited_bss_gap,
    )
    if embedded.request_root != embedded_recomputed_root:
        violations.append(ExactSourceTopologyCheckViolation.REQUEST_CONTENT_MISMATCH)

    _verify_selected_use_correspondence(request, violations)

    unresolved_owned_bytes = (
        not request.selected_uses and bool(request.owned_byte_rows)
    )
    empty_selection = not request.selected_uses and not unresolved_owned_bytes
    no_revision_to_attempt = empty_selection or (
        request.bss_source_set_root is None and len(request.owned_byte_rows) == 0
    )
    derived_bss_gap = _retained_bss_blocks_produced(
        bss_outcome=request.bss_outcome,
        bss_source_set_root=request.bss_source_set_root,
        read_bindings=request.read_bindings,
    )
    if request.inherited_bss_gap != derived_bss_gap:
        violations.append(ExactSourceTopologyCheckViolation.ACCOUNT_FLAG_MISMATCH)
    if account.inherited_bss_gap != request.inherited_bss_gap:
        violations.append(ExactSourceTopologyCheckViolation.ACCOUNT_FLAG_MISMATCH)
    if account.empty_selection != (no_revision_to_attempt or empty_selection):
        # empty_selection flag binds to the no-revision path used by compute.
        if account.empty_selection != no_revision_to_attempt:
            violations.append(ExactSourceTopologyCheckViolation.ACCOUNT_FLAG_MISMATCH)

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

    if derived_bss_gap and computation.outcome is SourceTopologyOutcome.PRODUCED:
        violations.append(ExactSourceTopologyCheckViolation.PRODUCED_WITH_BSS_GAP)

    # Detect duplicate attempt subjects before any dict collapse.
    attempt_revision_ids = [attempt.revision_id for attempt in account.attempts]
    if len(attempt_revision_ids) != len(set(attempt_revision_ids)):
        violations.append(ExactSourceTopologyCheckViolation.DUPLICATE_ATTEMPT_REVISION)

    if request.selected_uses:
        expected_revisions = _checker_selected_revisions(request.selected_uses)
    else:
        expected_revisions = tuple(
            row.revision_id for row in request.owned_byte_rows
        )
    if not no_revision_to_attempt:
        if tuple(sorted(attempt_revision_ids)) != tuple(sorted(expected_revisions)):
            violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SET_MISMATCH)
        if set(attempt_revision_ids) != set(expected_revisions):
            violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SET_MISMATCH)

    owned_by_revision = {row.revision_id: row for row in request.owned_byte_rows}
    expected_attempts: list[FinlandSourceTopologyAttempt] = []
    if not no_revision_to_attempt:
        for revision_id in expected_revisions:
            expected = _derive_expected_attempt(
                request,
                revision_id=revision_id,
                uses=_checker_uses_for_revision(request.selected_uses, revision_id),
                row=owned_by_revision.get(revision_id),
            )
            expected_attempts.append(expected)

        # Compare each candidate attempt against the independently derived shape
        # without collapsing duplicates into a dict first.
        expected_by_revision: dict[str, FinlandSourceTopologyAttempt] = {
            attempt.revision_id: attempt for attempt in expected_attempts
        }
        seen_revisions: set[str] = set()
        for actual in account.attempts:
            if actual.revision_id in seen_revisions:
                continue
            seen_revisions.add(actual.revision_id)
            expected = expected_by_revision.get(actual.revision_id)
            if expected is None:
                violations.append(ExactSourceTopologyCheckViolation.ATTEMPT_SET_MISMATCH)
                continue
            # Re-freeze syntax root integrity when admitted.
            if (
                expected.syntax_root is not None
                and owned_by_revision.get(actual.revision_id) is not None
            ):
                admission = admit_finland_frozen_source_syntax(
                    owned_by_revision[actual.revision_id].owned_bytes,
                    parser_freeze_policy_id=request.parser_freeze_policy_id,
                )
                if admission.syntax is not None:
                    recomputed_syntax_root = syntax_root_for(
                        owned_bytes_digest=admission.syntax.owned_bytes_digest,
                        parser_freeze_policy_id=admission.syntax.parser_freeze_policy_id,
                        document_element=admission.syntax.document_element,
                        leading_units=admission.syntax.leading_units,
                        trailing_units=admission.syntax.trailing_units,
                        doctype_string=admission.syntax.doctype_string,
                        unit_count=admission.syntax.unit_count,
                    )
                    if admission.syntax.syntax_root != recomputed_syntax_root:
                        violations.append(
                            ExactSourceTopologyCheckViolation.SYNTAX_ROOT_MISMATCH
                        )
                        violations.append(
                            ExactSourceTopologyCheckViolation.REFREEZE_MISMATCH
                        )
            _compare_attempt_shape(actual, expected, violations)

        # Independently fold verified expected dispositions — do not trust
        # candidate attempt terminals for the aggregate outcome.
        expected_outcome = _fold_expected_outcome(
            tuple(attempt.disposition for attempt in expected_attempts),
            empty_selection=False,
            inherited_bss_gap=request.inherited_bss_gap,
            bss_outcome=request.bss_outcome,
            bss_source_set_root=request.bss_source_set_root,
            read_bindings=request.read_bindings,
        )
        if computation.outcome != expected_outcome:
            violations.append(ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT)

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

    return ExactSourceTopologyCheckResult(
        request=request,
        computation=computation,
        request_root=request.request_root,
        computation_root=computation.computation_root,
        topology_root=computation.topology_root,
        violations=tuple(dict.fromkeys(violations)),
        _seal=_EXACT_SOURCE_TOPOLOGY_CHECK_SEAL,
    )
