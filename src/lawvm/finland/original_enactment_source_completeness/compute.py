"""Producer join for Finnish 2023/127 original-enactment source completeness.

Wires the sibling requirement, the selected read, the second base-source-set
request, the plain-section producer, the shape-preserving content families,
the closed-universe absence rule, and the Track B cite. The account outcome
is ``SOURCE_DENOMINATOR_ACCOUNTED`` only when the complete predicate holds.
It does not close J4, mint a checked origin, or produce selected legal state.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, assert_never

from lawvm.finland.base_source_set.account import (
    BaseSourceRoleRow,
    BaseSourceSetFullWorkClaim,
    BaseSourceSetOutcome,
)
from lawvm.finland.base_source_set.check import check_finland_base_source_set
from lawvm.finland.base_source_set.compartments import (
    BaseCompartmentDisposition,
    BaseCompartmentKind,
)
from lawvm.finland.base_source_set.compute import compute_finland_base_source_set
from lawvm.finland.base_source_set.request import (
    BaseSourceHorizon,
    BaseSourceSetClaimedScope,
    FinlandBaseSourceReadBinding,
    FinlandBaseSourceSetRequest,
    FinlandSelectedBaseSourceUse,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.base_source_set.roles import (
    BaseSourceRole,
    BaseSourceRoleTerminal,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceReadOutcome,
)
from lawvm.finland.compiler_source_selection.universe import (
    reviewed_farchive_revision_id,
)
from lawvm.finland.enactment_genesis.account import (
    PlainSectionContentDispositionKind,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    _fragment_composition_outcome,
    _seal_cut2,
    _seal_cut3,
)
from lawvm.finland.enactment_genesis.compute import (
    compute_finland_enactment_genesis,
)
from lawvm.finland.enactment_genesis.check import (
    _check_enactment_genesis_given_topology_check,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    exact_attr_value,
    index_syntax_units,
)
from lawvm.finland.enactment_genesis.request import make_enactment_genesis_request
from lawvm.finland.exact_source_topology.account import SourceTopologyOutcome
from lawvm.finland.exact_source_topology.check import (
    check_finland_exact_source_topology,
)
from lawvm.finland.exact_source_topology.compute import (
    compute_finland_exact_source_topology,
)
from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
)
from lawvm.finland.exact_source_topology.request import (
    make_exact_source_topology_request,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxUnit,
)
from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceAssessment,
    AbsenceLocatorSource,
    absence_compartment_is_checked,
    assess_absence_from_units,
)
from lawvm.finland.original_enactment_source_completeness.account import (
    CompletenessComputationDisposition,
    CompletenessOutcome,
    CompletenessRowTerminal,
    DenominatorRow,
    ExclusionListContribution,
    FamilyCheckRefusal,
    InlinePreservedParagraphContribution,
    OperativeTableContribution,
    OriginalEnactmentCompletenessComputation,
    OriginalEnactmentSourceCompletenessAccount,
    PopulationRecord,
    RemainderRow,
    UnclassifiedContentOccurrence,
    denominator_rows_are_source_accounted,
)
from lawvm.finland.original_enactment_source_completeness.content_families import (
    ProjectedSectionTerminal,
    project_unsupported_section,
)
from lawvm.finland.original_enactment_source_completeness.check import (
    check_original_enactment_source_completeness,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    ABRIDGED_GAP_MARKER,
    ACT_SURFACE_IDS,
    AMENDMENT_DIGEST,
    AMENDMENT_LABELS,
    AMENDMENT_REQUIREMENT_ID,
    ASSEMBLY_REVISION_PREFIX_LEN,
    CANONICAL_REQUIREMENT_IDS,
    DENOMINATOR_MEMBER_IDS,
    FRAGMENT_COMPOSITION_PROFILE_ID,
    FRAGMENT_CONTENT_PROFILE_ID,
    HTML_PUBLICATION_DIGEST,
    HTML_PUBLICATION_LOCATOR,
    LATER_AMENDMENT_DIGESTS,
    OPEN_STOPS,
    ORIGINAL_ENACTMENT_DIGEST,
    ORIGINAL_ENACTMENT_LANGUAGE,
    ORIGINAL_ENACTMENT_LOCATOR,
    ORIGINAL_ENACTMENT_REQUIREMENT_SET_ID,
    ORIGINAL_ENACTMENT_REVISION_ID,
    ORIGINAL_ENACTMENT_WORK_ID,
    PAIRING_GROUP,
    POPULATION_AMENDMENT,
    POPULATION_FRAGMENT,
    POPULATION_ORIGINAL,
    RECORDING_INCLUDED_LEGAL_CONTENT,
    RECORDING_PUBLICATION_WITNESS,
    REMAINDER_ROWS,
    SECTION_IDS,
)
from lawvm.finland.original_enactment_source_completeness.requirement import (
    fi_original_enactment_source_w3a_primary_v0,
)
from lawvm.finland.original_enactment_source_completeness.selected_read import (
    OriginalEnactmentReadAccount,
    OriginalEnactmentReadAttempt,
    bind_original_enactment_read,
)
from lawvm.finland.original_enactment_source_completeness.selection import (
    OriginalEnactmentSelectionOutcome,
    select_original_enactment_sources,
)
from lawvm.finland.original_enactment_source_completeness.universe import (
    original_enactment_universe,
)
from lawvm.finland.scoped_source_legal_topology.account import (
    ScopedSourceLegalDispositionKind,
    ScopedSourceToLegalOutcome,
)
from lawvm.finland.scoped_source_legal_topology.check import (
    _check_scoped_source_legal_topology_given_topology_check,
)
from lawvm.finland.scoped_source_legal_topology.compute import (
    compute_finland_scoped_source_legal_topology,
)
from lawvm.finland.scoped_source_legal_topology.profile import (
    WRAPPER_NAME_ATTR_EXPANDED,
)
from lawvm.finland.scoped_source_legal_topology.request import (
    make_scoped_source_legal_topology_request,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_direct_section_family_assembly import (
    evaluate_transparent_direct_section_family_assembly,
)
from lawvm.substrate.roots import leaf_hash

ActClaim = Literal["denominator", "fragment_count"]
ClosureClaim = Literal["none", "base_source_set_produced"]
SelectedStateClaim = Literal["none", "track_b_produced"]
AbsenceClaim = Literal["uncertified", "zero_element_count"]

_TIP_PIN = ORIGINAL_ENACTMENT_REQUIREMENT_SET_ID
_REQUIRED_ROLES: tuple[BaseSourceRole, ...] = (
    BaseSourceRole.METADATA_EXPRESSION,
    BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
    BaseSourceRole.BODY_TEXT_EXPRESSION,
)


class ProposedFamilyValueKind(StrEnum):
    FLATTENED_CONTENT_STRING = "flattened_content_string"
    DROPPED_INLINE = "dropped_inline"
    DROPPED_PARAGRAPH = "dropped_paragraph"


@dataclass(frozen=True, slots=True)
class ProposedContentFamilyValue:
    """A shape the plain producer must not accept as emission."""

    section_eid: str
    kind: ProposedFamilyValueKind
    paragraph_eid: str | None = None


@dataclass(frozen=True, slots=True)
class RoleByteOffer:
    """Bytes offered as one base role. The amendment digest contradicts."""

    role: BaseSourceRole
    owned_bytes: bytes


@dataclass(frozen=True, slots=True)
class OriginalEnactmentCompletenessRequest:
    attempts: tuple[OriginalEnactmentReadAttempt, ...]
    requirement_ids: tuple[str, ...] | None = None
    denominator_member_ids: tuple[str, ...] | None = None
    offered_revision_identity: str | None = None
    role_byte_offers: tuple[RoleByteOffer, ...] = ()
    proposed_family_values: tuple[ProposedContentFamilyValue, ...] = ()
    act_claim: ActClaim = "denominator"
    closure_claim: ClosureClaim = "none"
    selected_state_claim: SelectedStateClaim = "none"
    benign_emission_claim: bool = False
    absence_claim: AbsenceClaim = "uncertified"
    absence_locator_source: AbsenceLocatorSource | None = None
    admit_despite_shape_eid: str | None = None
    dispose_by_sec_9_heading: bool = False


def offered_revision_identity_is_prefix(offered: str, digest: str) -> bool:
    """True when the offered revision identity is only the 16-hex prefix scheme."""
    prefix = digest[:ASSEMBLY_REVISION_PREFIX_LEN]
    if len(prefix) != ASSEMBLY_REVISION_PREFIX_LEN or len(digest) != 64:
        return False
    assembly_form = f"rev:farchive:{ORIGINAL_ENACTMENT_WORK_ID}:{prefix}"
    return offered == prefix or offered == assembly_form


def _remainder() -> tuple[RemainderRow, ...]:
    return tuple(
        RemainderRow(locator=locator, content_digest=digest, reason=reason)
        for locator, digest, reason in REMAINDER_ROWS
    )


def _populations(fragment_keys: tuple[str, ...]) -> tuple[PopulationRecord, ...]:
    return (
        PopulationRecord(
            population_id=POPULATION_ORIGINAL,
            identity=f"{ORIGINAL_ENACTMENT_LOCATOR}|{ORIGINAL_ENACTMENT_DIGEST}",
            member_keys=ACT_SURFACE_IDS + SECTION_IDS,
        ),
        PopulationRecord(
            population_id=POPULATION_FRAGMENT,
            identity=f"{FRAGMENT_CONTENT_PROFILE_ID}|{FRAGMENT_COMPOSITION_PROFILE_ID}",
            member_keys=fragment_keys,
        ),
        PopulationRecord(
            population_id=POPULATION_AMENDMENT,
            identity=f"{AMENDMENT_REQUIREMENT_ID}|{AMENDMENT_DIGEST}",
            member_keys=("label:3", "label:4"),
        ),
    )


def _account_root(
    *,
    semantic_digest: str | None,
    rows: tuple[DenominatorRow, ...],
    fragment_keys: tuple[str, ...],
    check_root: str | None,
    reason: str,
    revision_join_refused: bool,
    completeness_outcome: CompletenessOutcome,
    inline_sections: tuple[str, ...] = (),
    exclusion_sections: tuple[str, ...] = (),
    table_sections: tuple[str, ...] = (),
) -> str:
    return leaf_hash(
        "fi.j4.original_enactment.completeness_account",
        {
            "semantic_digest": semantic_digest,
            "rows": [
                [
                    row.row_id,
                    None if row.terminal is None else str(row.terminal),
                    row.recording,
                ]
                for row in rows
            ],
            "fragment_keys": list(fragment_keys),
            "check_root": check_root,
            "reason": reason,
            "revision_join_refused": revision_join_refused,
            "completeness_outcome": str(completeness_outcome),
            "inline_sections": list(inline_sections),
            "exclusion_sections": list(exclusion_sections),
            "table_sections": list(table_sections),
            "selected_legal_state_present": False,
        },
    )


def _seal(
    *,
    requirement_set_root: str,
    read: OriginalEnactmentReadAccount | None,
    reason: str,
    rows: tuple[DenominatorRow, ...] = (),
    use_roots: tuple[str, ...] = (),
    revision_id: str | None = None,
    bss_root: str | None = None,
    bss_outcome: str | None = None,
    pairing_group: str | None = None,
    full_work_claim: str | None = None,
    role_terminals: tuple[tuple[str, str], ...] = (),
    topology_root: str | None = None,
    check_root: str | None = None,
    assembly_digest: str | None = None,
    assembly_revision_id: str | None = None,
    owner_selected: bool | None = None,
    revision_join_refused: bool = False,
    fragment_keys: tuple[str, ...] = (),
    fragment_eids: tuple[str, ...] = (),
    fragment_scope: str | None = None,
    fragment_outcome: str | None = None,
    body_recording: str | None = None,
    attachment_count: int | None = None,
    family_refusals: tuple[FamilyCheckRefusal, ...] = (),
    eid_refused: tuple[str, ...] = (),
    heading_refused: bool = False,
    fragment_refused: bool = False,
    closure_refused: bool = False,
    benign_refused: bool = False,
    absence_refused: bool = False,
    completeness_outcome: CompletenessOutcome = CompletenessOutcome.OPEN,
    inline_contributions: tuple[InlinePreservedParagraphContribution, ...] = (),
    exclusion_contributions: tuple[ExclusionListContribution, ...] = (),
    operative_table_contributions: tuple[OperativeTableContribution, ...] = (),
    unclassified_content: tuple[UnclassifiedContentOccurrence, ...] = (),
    absence_assessment: AbsenceAssessment | None = None,
) -> OriginalEnactmentSourceCompletenessAccount:
    semantic = None if read is None else read.semantic_digest
    read_root = None if read is None else read.account_root
    read_outcome = "not_run" if read is None else str(read.outcome)
    return OriginalEnactmentSourceCompletenessAccount(
        requirement_set_id=ORIGINAL_ENACTMENT_REQUIREMENT_SET_ID,
        requirement_ids=CANONICAL_REQUIREMENT_IDS,
        requirement_set_root=requirement_set_root,
        selected_read_root=read_root,
        selected_read_outcome=read_outcome,
        semantic_digest=semantic,
        selected_use_roots=use_roots,
        selected_revision_id=revision_id,
        base_source_set_root=bss_root,
        base_source_set_outcome=bss_outcome,
        base_source_pairing_group=pairing_group,
        full_work_claim=full_work_claim,
        later_amendment_digests=LATER_AMENDMENT_DIGESTS,
        role_terminals=role_terminals,
        exact_topology_root=topology_root,
        scoped_topology_check_root=check_root,
        assembly_content_digest=assembly_digest,
        assembly_revision_id=assembly_revision_id,
        track_b_owner_selected_legal_state_present=owner_selected,
        revision_join_refused=revision_join_refused,
        denominator_rows=rows,
        fragment_contribution_keys=fragment_keys,
        fragment_contribution_eids=fragment_eids,
        fragment_claimed_scope=fragment_scope,
        fragment_composition_outcome=fragment_outcome,
        amendment_citation_requirement_id=AMENDMENT_REQUIREMENT_ID,
        amendment_citation_digest=AMENDMENT_DIGEST,
        amendment_citation_labels=AMENDMENT_LABELS,
        remainder_rows=_remainder(),
        populations=_populations(fragment_keys),
        completeness_outcome=completeness_outcome,
        selected_legal_state_present=False,
        j1_open=True,
        open_stops=OPEN_STOPS,
        body_recording=body_recording,
        publication_witness_locator=HTML_PUBLICATION_LOCATOR,
        publication_witness_digest=HTML_PUBLICATION_DIGEST,
        publication_witness_is_selected_read=False,
        attachment_element_count=attachment_count,
        family_refusals=family_refusals,
        eid_admission_refused=eid_refused,
        heading_disposal_refused=heading_refused,
        fragment_count_refused_as_act=fragment_refused,
        closure_claim_refused=closure_refused,
        benign_emission_refused=benign_refused,
        absence_claim_refused=absence_refused,
        inline_contributions=inline_contributions,
        exclusion_contributions=exclusion_contributions,
        operative_table_contributions=operative_table_contributions,
        unclassified_content=unclassified_content,
        absence_assessment=absence_assessment,
        account_root=_account_root(
            semantic_digest=semantic,
            rows=rows,
            fragment_keys=fragment_keys,
            check_root=check_root,
            reason=reason,
            revision_join_refused=revision_join_refused,
            completeness_outcome=completeness_outcome,
            inline_sections=tuple(item.section_eid for item in inline_contributions),
            exclusion_sections=tuple(
                item.section_eid for item in exclusion_contributions
            ),
            table_sections=tuple(
                item.section_eid for item in operative_table_contributions
            ),
        ),
    )


def _finish(
    disposition: CompletenessComputationDisposition,
    account: OriginalEnactmentSourceCompletenessAccount | None,
    reason: str,
) -> OriginalEnactmentCompletenessComputation:
    computation = OriginalEnactmentCompletenessComputation(
        disposition=disposition,
        account=account,
        reason=reason,
    )
    violations = check_original_enactment_source_completeness(computation)
    if violations:
        raise RuntimeError(
            "original-enactment completeness check failed: "
            + ",".join(str(item) for item in violations)
        )
    return computation


def _refused(reason: str) -> OriginalEnactmentCompletenessComputation:
    return _finish(CompletenessComputationDisposition.REFUSED, None, reason)


@dataclass(frozen=True, slots=True)
class _ClaimFlags:
    fragment_refused: bool
    closure_refused: bool
    benign_refused: bool
    absence_refused: bool
    heading_refused: bool


def _flags(request: OriginalEnactmentCompletenessRequest) -> _ClaimFlags:
    return _ClaimFlags(
        fragment_refused=request.act_claim == "fragment_count",
        closure_refused=request.closure_claim == "base_source_set_produced",
        benign_refused=request.benign_emission_claim,
        absence_refused=request.absence_claim == "zero_element_count",
        heading_refused=request.dispose_by_sec_9_heading,
    )


def _bss_request(
    uses: tuple[FinlandSelectedBaseSourceUse, ...],
    bindings: tuple[FinlandBaseSourceReadBinding, ...],
) -> FinlandBaseSourceSetRequest:
    return make_base_source_set_request(
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        tip_pin=_TIP_PIN,
        selected_uses=uses,
        read_bindings=bindings,
        claimed_scope=BaseSourceSetClaimedScope.FULL_WORK,
        source_horizon=BaseSourceHorizon.ORIGINAL_ENACTMENT,
        later_amendment_digests=LATER_AMENDMENT_DIGESTS,
        profile_id="fi_base_source_set_original_enactment_observation_v0",
    )


def _uses_for(
    *,
    owned: bytes,
    offers: tuple[RoleByteOffer, ...],
) -> tuple[tuple[FinlandSelectedBaseSourceUse, ...], tuple[FinlandBaseSourceReadBinding, ...]]:
    by_role = {offer.role: offer.owned_bytes for offer in offers}
    uses: list[FinlandSelectedBaseSourceUse] = []
    bindings: list[FinlandBaseSourceReadBinding] = []
    for role in _REQUIRED_ROLES:
        payload = by_role.get(role, owned)
        digest = content_digest_witness(payload).digest
        revision_id = reviewed_farchive_revision_id(digest)
        uses.append(
            make_selected_base_source_use(
                role=role,
                work_id=ORIGINAL_ENACTMENT_WORK_ID,
                revision_id=revision_id,
                content_digest=digest,
                expression_language=ORIGINAL_ENACTMENT_LANGUAGE,
            )
        )
        bindings.append(
            FinlandBaseSourceReadBinding(
                role=role,
                expected_digest=digest,
                observed_digest=digest,
                abridged_gap_marker_present=ABRIDGED_GAP_MARKER in payload,
                pairing_group=PAIRING_GROUP,
            )
        )
    return tuple(uses), tuple(bindings)


def _role_terminals(
    rows: tuple[BaseSourceRoleRow, ...],
) -> tuple[tuple[str, str], ...]:
    return tuple((str(row.role), str(row.terminal)) for row in rows)


def _parent_local(
    occurrence: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
) -> str | None:
    parent_id = occurrence.parent_occurrence_id
    if parent_id is None:
        return None
    parent = by_id.get(parent_id)
    return None if parent is None else parent.local_name


def _named(
    occurrences: tuple[FinlandSourceStructuralOccurrence, ...],
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    *,
    local_name: str,
    parent_local: str,
    name_attr: str | None = None,
) -> FinlandSourceStructuralOccurrence | None:
    matches: list[FinlandSourceStructuralOccurrence] = []
    for occurrence in occurrences:
        if occurrence.local_name != local_name:
            continue
        if _parent_local(occurrence, by_id) != parent_local:
            continue
        if name_attr is not None:
            unit = units.get(occurrence.syntax_unit_id)
            if unit is None or exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED) != name_attr:
                continue
        matches.append(occurrence)
    if len(matches) != 1:
        return None
    return matches[0]


def _missing(row_id: str) -> DenominatorRow:
    return DenominatorRow(
        row_id=row_id,
        terminal=CompletenessRowTerminal.CONTRADICTED,
        recording=None,
        occurrence_id=None,
        topology_kind=None,
    )


def _scoped_terminal(
    kind: ScopedSourceLegalDispositionKind | None,
) -> CompletenessRowTerminal | None:
    if kind is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY:
        return CompletenessRowTerminal.PUBLICATION_ONLY_TOPOLOGY
    if kind is ScopedSourceLegalDispositionKind.OUT_OF_POPULATION_RETAINED:
        return CompletenessRowTerminal.OUT_OF_POPULATION_RETAINED
    if kind is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER:
        return CompletenessRowTerminal.TRANSPARENT_CARRIER
    return None


def _with_absence(
    rows: tuple[DenominatorRow, ...],
    assessment: AbsenceAssessment,
) -> tuple[DenominatorRow, ...]:
    updated: list[DenominatorRow] = []
    for row in rows:
        checked = (
            row.row_id == "compartment:attachment"
            and absence_compartment_is_checked(assessment, "attachment")
        ) or (
            row.row_id == "compartment:supplement"
            and absence_compartment_is_checked(assessment, "supplement")
        )
        if checked:
            updated.append(
                DenominatorRow(
                    row_id=row.row_id,
                    terminal=CompletenessRowTerminal.ABSENCE_CHECKED,
                    recording=row.recording,
                    occurrence_id=row.occurrence_id,
                    topology_kind=row.topology_kind,
                )
            )
        else:
            updated.append(row)
    return tuple(updated)


def _predicate_would_account(
    rows: tuple[DenominatorRow, ...],
    role_terminals: tuple[tuple[str, str], ...],
) -> bool:
    return denominator_rows_are_source_accounted(rows, role_terminals)


@dataclass(frozen=True, slots=True)
class _BuiltDenominator:
    rows: tuple[DenominatorRow, ...]
    unexpected_sections: bool
    attachment_element_count: int
    inline_contributions: tuple[InlinePreservedParagraphContribution, ...]
    exclusion_contributions: tuple[ExclusionListContribution, ...]
    operative_table_contributions: tuple[OperativeTableContribution, ...]
    unclassified_content: tuple[UnclassifiedContentOccurrence, ...]


def _build_rows(
    *,
    occurrences: tuple[FinlandSourceStructuralOccurrence, ...],
    units: dict[str, FinlandFrozenSyntaxUnit],
    plain_by_occurrence: dict[str, PlainSectionContentDispositionKind],
    scoped_by_occurrence: dict[str, ScopedSourceLegalDispositionKind],
    metadata_bound: bool,
    body_included: bool,
    proposals: tuple[ProposedContentFamilyValue, ...] = (),
) -> _BuiltDenominator:
    by_id = {occurrence.occurrence_id: occurrence for occurrence in occurrences}
    rows: dict[str, DenominatorRow] = {}

    def surface(
        row_id: str,
        occurrence: FinlandSourceStructuralOccurrence | None,
        *,
        terminal: CompletenessRowTerminal | None,
        recording: str | None,
    ) -> None:
        if occurrence is None or terminal is CompletenessRowTerminal.CONTRADICTED:
            rows[row_id] = _missing(row_id) if occurrence is None else DenominatorRow(
                row_id=row_id,
                terminal=CompletenessRowTerminal.CONTRADICTED,
                recording=None,
                occurrence_id=occurrence.occurrence_id,
                topology_kind=None,
            )
            return
        kind = scoped_by_occurrence.get(occurrence.occurrence_id)
        rows[row_id] = DenominatorRow(
            row_id=row_id,
            terminal=terminal,
            recording=recording,
            occurrence_id=occurrence.occurrence_id,
            topology_kind=None if kind is None else str(kind),
        )

    meta = _named(occurrences, by_id, units, local_name="meta", parent_local="act")
    meta_kind = None if meta is None else scoped_by_occurrence.get(meta.occurrence_id)
    if (
        meta is not None
        and metadata_bound
        and meta_kind is ScopedSourceLegalDispositionKind.OUT_OF_POPULATION_RETAINED
    ):
        surface("meta", meta, terminal=CompletenessRowTerminal.METADATA_BOUND, recording=None)
    else:
        surface("meta", meta, terminal=CompletenessRowTerminal.CONTRADICTED, recording=None)

    for row_id, local_name in (("preface", "preface"), ("preamble", "preamble")):
        occurrence = _named(
            occurrences, by_id, units, local_name=local_name, parent_local="act"
        )
        kind = None if occurrence is None else scoped_by_occurrence.get(occurrence.occurrence_id)
        mapped = _scoped_terminal(kind)
        surface(
            row_id,
            occurrence,
            terminal=mapped if mapped is not None else CompletenessRowTerminal.CONTRADICTED,
            recording=None,
        )

    body = _named(occurrences, by_id, units, local_name="body", parent_local="act")
    body_kind = None if body is None else scoped_by_occurrence.get(body.occurrence_id)
    if (
        body is not None
        and body_included
        and body_kind is ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
    ):
        surface(
            "body",
            body,
            terminal=None,
            recording=RECORDING_INCLUDED_LEGAL_CONTENT,
        )
    else:
        surface("body", body, terminal=CompletenessRowTerminal.CONTRADICTED, recording=None)

    wrapper = _named(
        occurrences,
        by_id,
        units,
        local_name="hcontainer",
        parent_local="body",
        name_attr="statuteProvisionsWrapper",
    )
    wrapper_kind = (
        None if wrapper is None else scoped_by_occurrence.get(wrapper.occurrence_id)
    )
    if wrapper_kind is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER:
        surface(
            "statuteProvisionsWrapper",
            wrapper,
            terminal=CompletenessRowTerminal.TRANSPARENT_CARRIER,
            recording=None,
        )
    else:
        surface(
            "statuteProvisionsWrapper",
            wrapper,
            terminal=CompletenessRowTerminal.CONTRADICTED,
            recording=None,
        )

    conclusions = _named(
        occurrences,
        by_id,
        units,
        local_name="hcontainer",
        parent_local="body",
        name_attr="conclusions",
    )
    conclusions_kind = (
        None
        if conclusions is None
        else scoped_by_occurrence.get(conclusions.occurrence_id)
    )
    mapped_conclusions = _scoped_terminal(conclusions_kind)
    surface(
        "conclusions",
        conclusions,
        terminal=(
            mapped_conclusions
            if mapped_conclusions is not None
            else CompletenessRowTerminal.CONTRADICTED
        ),
        recording=None,
    )

    section_occurrences = [
        occurrence for occurrence in occurrences if occurrence.local_name == "section"
    ]
    observed_eids = [occurrence.source_eid for occurrence in section_occurrences]
    unexpected = (
        len(section_occurrences) != len(SECTION_IDS)
        or sorted(eid for eid in observed_eids if eid is not None) != sorted(SECTION_IDS)
    )
    by_eid = {
        occurrence.source_eid: occurrence
        for occurrence in section_occurrences
        if occurrence.source_eid in SECTION_IDS
    }
    blocked = {proposal.section_eid for proposal in proposals}
    inline_contributions: list[InlinePreservedParagraphContribution] = []
    exclusion_contributions: list[ExclusionListContribution] = []
    operative_table_contributions: list[OperativeTableContribution] = []
    unclassified_content: list[UnclassifiedContentOccurrence] = []
    for section_id in SECTION_IDS:
        occurrence = by_eid.get(section_id)
        if occurrence is None or observed_eids.count(section_id) != 1:
            rows[section_id] = _missing(section_id)
            continue
        plain_kind = plain_by_occurrence.get(occurrence.occurrence_id)
        match plain_kind:
            case PlainSectionContentDispositionKind.EMITTED_SECTION_CONTENT:
                terminal = CompletenessRowTerminal.EMITTED_PLAIN_SECTION
            case PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE:
                projection = project_unsupported_section(
                    section_eid=section_id,
                    section=occurrence,
                    by_id=by_id,
                    units=units,
                    blocked=section_id in blocked,
                )
                if (
                    projection.terminal is ProjectedSectionTerminal.INLINE
                    and projection.inline is not None
                ):
                    terminal = CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH
                    inline_contributions.append(projection.inline)
                elif (
                    projection.terminal is ProjectedSectionTerminal.EXCLUSION
                    and projection.exclusion is not None
                ):
                    terminal = CompletenessRowTerminal.EMITTED_MULTI_PARAGRAPH_SUBSECTION
                    exclusion_contributions.append(projection.exclusion)
                elif (
                    projection.terminal is ProjectedSectionTerminal.TABLE
                    and projection.table is not None
                ):
                    terminal = CompletenessRowTerminal.EMITTED_OPERATIVE_TABLE
                    operative_table_contributions.append(projection.table)
                else:
                    terminal = CompletenessRowTerminal.UNSUPPORTED_SHAPE
                    unclassified_content.extend(projection.unclassified)
            case (
                PlainSectionContentDispositionKind.MAPPED_COMPONENT
                | PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
                | PlainSectionContentDispositionKind.OUT_OF_CONTENT_SCOPE
                | PlainSectionContentDispositionKind.RETAINED_EVIDENCE
                | PlainSectionContentDispositionKind.DUPLICATE_IDENTIFIER_BLOCKED
                | PlainSectionContentDispositionKind.UNSUPPORTED_PROFILE
                | None
            ):
                # A section occurrence without a section-level plain
                # disposition contradicts the completeness row.
                terminal = CompletenessRowTerminal.CONTRADICTED
            case _:
                assert_never(plain_kind)
        kind = scoped_by_occurrence.get(occurrence.occurrence_id)
        rows[section_id] = DenominatorRow(
            row_id=section_id,
            terminal=terminal,
            recording=None,
            occurrence_id=occurrence.occurrence_id,
            topology_kind=None if kind is None else str(kind),
        )

    attachment_count = sum(
        1
        for occurrence in occurrences
        if occurrence.local_name in {"attachment", "attachments"}
    )
    rows["compartment:attachment"] = DenominatorRow(
        row_id="compartment:attachment",
        terminal=CompletenessRowTerminal.ABSENCE_NOT_PROVED,
        recording=None,
        occurrence_id=None,
        topology_kind=None,
    )
    rows["compartment:supplement"] = DenominatorRow(
        row_id="compartment:supplement",
        terminal=CompletenessRowTerminal.ABSENCE_NOT_PROVED,
        recording=None,
        occurrence_id=None,
        topology_kind=None,
    )
    if body_included:
        rows["compartment:body"] = DenominatorRow(
            row_id="compartment:body",
            terminal=None,
            recording=RECORDING_INCLUDED_LEGAL_CONTENT,
            occurrence_id=None if body is None else body.occurrence_id,
            topology_kind=None if body_kind is None else str(body_kind),
        )
    else:
        rows["compartment:body"] = _missing("compartment:body")
    rows["compartment:publication_media"] = DenominatorRow(
        row_id="compartment:publication_media",
        terminal=None,
        recording=RECORDING_PUBLICATION_WITNESS,
        occurrence_id=None,
        topology_kind=None,
    )
    ordered = tuple(rows[row_id] for row_id in DENOMINATOR_MEMBER_IDS)
    return _BuiltDenominator(
        rows=ordered,
        unexpected_sections=unexpected,
        attachment_element_count=attachment_count,
        inline_contributions=tuple(inline_contributions),
        exclusion_contributions=tuple(exclusion_contributions),
        operative_table_contributions=tuple(operative_table_contributions),
        unclassified_content=tuple(unclassified_content),
    )


def _family_refusals(
    rows: tuple[DenominatorRow, ...],
    proposals: tuple[ProposedContentFamilyValue, ...],
) -> tuple[FamilyCheckRefusal, ...]:
    by_id = {row.row_id: row for row in rows}
    refusals: list[FamilyCheckRefusal] = []
    for proposal in proposals:
        row = by_id.get(proposal.section_eid)
        if row is None or row.terminal is None:
            terminal = "absent"
        else:
            terminal = str(row.terminal)
        refusals.append(
            FamilyCheckRefusal(
                section_eid=proposal.section_eid,
                proposal_kind=str(proposal.kind),
                row_terminal=terminal,
                paragraph_eid=proposal.paragraph_eid,
            )
        )
    return tuple(refusals)


def _declared_contradicted(
    *,
    requirement_set_root: str,
    read: OriginalEnactmentReadAccount,
    declared: tuple[str, ...],
    request: OriginalEnactmentCompletenessRequest,
) -> OriginalEnactmentCompletenessComputation:
    flags = _flags(request)
    rows = tuple(
        DenominatorRow(
            row_id=row_id,
            terminal=CompletenessRowTerminal.CONTRADICTED,
            recording=None,
            occurrence_id=None,
            topology_kind=None,
        )
        for row_id in declared
    )
    account = _seal(
        requirement_set_root=requirement_set_root,
        read=read,
        reason="denominator_not_the_act",
        rows=rows,
        fragment_refused=flags.fragment_refused,
        closure_refused=flags.closure_refused,
        benign_refused=flags.benign_refused,
        absence_refused=flags.absence_refused,
        heading_refused=flags.heading_refused,
    )
    return _finish(
        CompletenessComputationDisposition.ACCOUNT_CONTRADICTED,
        account,
        "denominator_not_the_act",
    )


def compute_original_enactment_source_completeness(
    request: OriginalEnactmentCompletenessRequest,
) -> OriginalEnactmentCompletenessComputation:
    """Join the original-enactment producers. Outcome stays OPEN."""
    if request.act_claim not in ("denominator", "fragment_count"):
        return _refused("act_claim")
    if request.closure_claim not in ("none", "base_source_set_produced"):
        return _refused("closure_claim")
    if request.selected_state_claim not in ("none", "track_b_produced"):
        return _refused("selected_state_claim")
    if request.absence_claim not in ("uncertified", "zero_element_count"):
        return _refused("absence_claim")

    requirement_ids = (
        CANONICAL_REQUIREMENT_IDS
        if request.requirement_ids is None
        else request.requirement_ids
    )
    if (
        len(requirement_ids) != len(CANONICAL_REQUIREMENT_IDS)
        or set(requirement_ids) != set(CANONICAL_REQUIREMENT_IDS)
    ):
        return _refused("requirement_set_collapsed")

    requirement_set = fi_original_enactment_source_w3a_primary_v0()
    selection = select_original_enactment_sources(
        original_enactment_universe(requirement_set)
    )
    if selection.outcome is not OriginalEnactmentSelectionOutcome.PRODUCED:
        return _refused("selection_not_produced")
    if len({row.requirement_id for row in selection.selected}) != 3:
        return _refused("requirement_set_collapsed")

    read = bind_original_enactment_read(request.attempts)
    declared = (
        DENOMINATOR_MEMBER_IDS
        if request.denominator_member_ids is None
        else request.denominator_member_ids
    )
    if declared != DENOMINATOR_MEMBER_IDS:
        return _declared_contradicted(
            requirement_set_root=requirement_set.requirement_set_root,
            read=read,
            declared=declared,
            request=request,
        )

    flags = _flags(request)
    if read.outcome is SelectedSourceReadOutcome.UNAVAILABLE:
        account = _seal(
            requirement_set_root=requirement_set.requirement_set_root,
            read=read,
            reason="selected_read_unavailable",
            fragment_refused=flags.fragment_refused,
            closure_refused=flags.closure_refused,
            benign_refused=flags.benign_refused,
            absence_refused=flags.absence_refused,
            heading_refused=flags.heading_refused,
        )
        return _finish(
            CompletenessComputationDisposition.ACCOUNT_UNAVAILABLE,
            account,
            "selected_read_unavailable",
        )
    if read.outcome is not SelectedSourceReadOutcome.PRODUCED or read.owned_bytes is None:
        account = _seal(
            requirement_set_root=requirement_set.requirement_set_root,
            read=read,
            reason="selected_read_contradicted",
            fragment_refused=flags.fragment_refused,
            closure_refused=flags.closure_refused,
            benign_refused=flags.benign_refused,
            absence_refused=flags.absence_refused,
            heading_refused=flags.heading_refused,
        )
        return _finish(
            CompletenessComputationDisposition.ACCOUNT_CONTRADICTED,
            account,
            "selected_read_contradicted",
        )

    uses, bindings = _uses_for(owned=read.owned_bytes, offers=request.role_byte_offers)
    bss_request = _bss_request(uses, bindings)
    bss = compute_finland_base_source_set(bss_request)
    bss_violations = check_finland_base_source_set(bss_request, bss)
    role_terminals = _role_terminals(bss.account.role_rows)
    use_roots = tuple(use.selected_use_root for use in uses)
    claim = str(bss.account.full_work_claim)
    if bss_violations or bss.outcome is not BaseSourceSetOutcome.PRODUCED:
        reason = (
            "base_source_set_check_failed"
            if bss_violations
            else "base_role_contradicted"
        )
        account = _seal(
            requirement_set_root=requirement_set.requirement_set_root,
            read=read,
            reason=reason,
            use_roots=use_roots,
            revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
            bss_root=bss.source_set_root,
            bss_outcome=str(bss.outcome),
            pairing_group=PAIRING_GROUP,
            full_work_claim=claim,
            role_terminals=role_terminals,
            fragment_refused=flags.fragment_refused,
            closure_refused=flags.closure_refused,
            benign_refused=flags.benign_refused,
            absence_refused=flags.absence_refused,
            heading_refused=flags.heading_refused,
        )
        return _finish(
            CompletenessComputationDisposition.ACCOUNT_CONTRADICTED,
            account,
            reason,
        )
    if any(use.content_digest != ORIGINAL_ENACTMENT_DIGEST for use in uses):
        account = _seal(
            requirement_set_root=requirement_set.requirement_set_root,
            read=read,
            reason="base_role_digest",
            use_roots=use_roots,
            bss_root=bss.source_set_root,
            bss_outcome=str(bss.outcome),
            pairing_group=PAIRING_GROUP,
            full_work_claim=claim,
            role_terminals=role_terminals,
            fragment_refused=flags.fragment_refused,
            closure_refused=flags.closure_refused,
            benign_refused=flags.benign_refused,
            absence_refused=flags.absence_refused,
            heading_refused=flags.heading_refused,
        )
        return _finish(
            CompletenessComputationDisposition.ACCOUNT_CONTRADICTED,
            account,
            "base_role_digest",
        )

    topology_request = make_exact_source_topology_request(
        tip_pin=_TIP_PIN,
        bss_computation=bss,
        owned_bytes_by_revision={ORIGINAL_ENACTMENT_REVISION_ID: read.owned_bytes},
    )
    topology = compute_finland_exact_source_topology(topology_request)
    # One topology check for this immutable ``topology``; the genesis and
    # scoped steps below consume it bound to the same object.
    topology_check = check_finland_exact_source_topology(topology_request, topology)
    topology_violations = topology_check.violations
    if (
        topology_violations
        or topology.request is not topology_request
        or topology.outcome is not SourceTopologyOutcome.PRODUCED
    ):
        account = _seal(
            requirement_set_root=requirement_set.requirement_set_root,
            read=read,
            reason="source_topology_not_produced",
            use_roots=use_roots,
            revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
            bss_root=bss.source_set_root,
            bss_outcome=str(bss.outcome),
            pairing_group=PAIRING_GROUP,
            full_work_claim=claim,
            role_terminals=role_terminals,
            topology_root=topology.topology_root,
            fragment_refused=flags.fragment_refused,
            closure_refused=flags.closure_refused,
            benign_refused=flags.benign_refused,
            absence_refused=flags.absence_refused,
            heading_refused=flags.heading_refused,
        )
        return _finish(
            CompletenessComputationDisposition.ACCOUNT_CONTRADICTED,
            account,
            "source_topology_not_produced",
        )

    genesis_request = make_enactment_genesis_request(
        tip_pin=_TIP_PIN,
        base_source_set=bss,
        exact_source_topology=topology,
    )
    genesis = compute_finland_enactment_genesis(genesis_request)
    genesis_violations = _check_enactment_genesis_given_topology_check(
        genesis_request, genesis, topology_check
    ).violations
    if genesis_violations:
        account = _seal(
            requirement_set_root=requirement_set.requirement_set_root,
            read=read,
            reason="enactment_genesis_check_failed",
            use_roots=use_roots,
            revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
            bss_root=bss.source_set_root,
            bss_outcome=str(bss.outcome),
            pairing_group=PAIRING_GROUP,
            full_work_claim=claim,
            role_terminals=role_terminals,
            topology_root=topology.topology_root,
            fragment_refused=flags.fragment_refused,
            closure_refused=flags.closure_refused,
            benign_refused=flags.benign_refused,
            absence_refused=flags.absence_refused,
            heading_refused=flags.heading_refused,
        )
        return _finish(
            CompletenessComputationDisposition.ACCOUNT_CONTRADICTED,
            account,
            "enactment_genesis_check_failed",
        )

    plain = genesis.elaboration.account.plain_section_content
    # V0 records the historical shape-only cut2/3 probe, including its
    # withheld composition outcome. Descendant programme readiness is not
    # this ancestor's proposition or a candidate-selected fallback.
    fragment_cut2 = _seal_cut2(genesis_request, genesis)
    fragment_cut3 = _seal_cut3(genesis_request, genesis, fragment_cut2)
    fragment_outcome = _fragment_composition_outcome(
        genesis_request, genesis, fragment_cut2, fragment_cut3, cut4=None,
    )
    product = fragment_cut3.product
    fragment_scope = None if product is None else product.claimed_scope
    fragment_keys = tuple(
        contribution.contribution_key for contribution in plain.contributions
    )
    fragment_eids = tuple(
        contribution.source_section_eid for contribution in plain.contributions
    )
    if (
        request.admit_despite_shape_eid is not None
        and request.admit_despite_shape_eid not in fragment_eids
    ):
        eid_refused = (request.admit_despite_shape_eid,)
    else:
        eid_refused = ()

    scoped_request = make_scoped_source_legal_topology_request(
        tip_pin=_TIP_PIN,
        exact_source_topology=topology,
    )
    scoped = compute_finland_scoped_source_legal_topology(scoped_request)
    scoped_check = _check_scoped_source_legal_topology_given_topology_check(
        scoped_request, scoped, topology_check
    )
    if (
        scoped_check.violations
        or scoped.outcome is not ScopedSourceToLegalOutcome.PRODUCED
    ):
        account = _seal(
            requirement_set_root=requirement_set.requirement_set_root,
            read=read,
            reason="scoped_topology_not_produced",
            use_roots=use_roots,
            revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
            bss_root=bss.source_set_root,
            bss_outcome=str(bss.outcome),
            pairing_group=PAIRING_GROUP,
            full_work_claim=claim,
            role_terminals=role_terminals,
            topology_root=topology.topology_root,
            fragment_keys=fragment_keys,
            fragment_eids=fragment_eids,
            fragment_scope=fragment_scope,
            fragment_outcome=str(fragment_outcome),
            eid_refused=eid_refused,
            fragment_refused=flags.fragment_refused,
            closure_refused=flags.closure_refused,
            benign_refused=flags.benign_refused,
            absence_refused=flags.absence_refused,
            heading_refused=flags.heading_refused,
        )
        return _finish(
            CompletenessComputationDisposition.ACCOUNT_CONTRADICTED,
            account,
            "scoped_topology_not_produced",
        )

    syntax = None
    for binding in genesis_request.revision_syntax_bindings:
        if binding.revision_id == ORIGINAL_ENACTMENT_REVISION_ID:
            syntax = binding.syntax
            break
    if not isinstance(syntax, FinlandFrozenSourceSyntax):
        raise RuntimeError("original-enactment genesis request has no frozen syntax")
    units = index_syntax_units(syntax)
    produced_attempts = [
        attempt
        for attempt in topology.account.attempts
        if attempt.disposition.value == "SourceAttemptProduced"
    ]
    if len(produced_attempts) != 1:
        raise RuntimeError("original-enactment topology attempt is not singular")
    plain_by_occurrence: dict[str, PlainSectionContentDispositionKind] = {}
    for row in plain.dispositions:
        plain_by_occurrence.setdefault(row.occurrence_id, row.disposition_kind)
    scoped_by_occurrence = {
        row.source_occurrence_id: row.kind for row in scoped.account.dispositions
    }
    metadata_bound = any(
        role == str(BaseSourceRole.METADATA_EXPRESSION)
        and terminal == str(BaseSourceRoleTerminal.BOUND)
        for role, terminal in role_terminals
    )
    body_included = any(
        row.compartment is BaseCompartmentKind.BODY
        and row.disposition is BaseCompartmentDisposition.INCLUDED_LEGAL_CONTENT
        for row in bss.account.compartment_rows
    ) and claim == str(BaseSourceSetFullWorkClaim.NOT_CLAIMED)
    built = _build_rows(
        occurrences=produced_attempts[0].occurrences,
        units=units,
        plain_by_occurrence=plain_by_occurrence,
        scoped_by_occurrence=scoped_by_occurrence,
        metadata_bound=metadata_bound,
        body_included=body_included,
        proposals=request.proposed_family_values,
    )
    absence_source = (
        None
        if request.absence_claim == "zero_element_count"
        else request.absence_locator_source
    )
    absence_assessment = assess_absence_from_units(
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        units=units,
        source=absence_source,
    )
    rows = _with_absence(built.rows, absence_assessment)
    unexpected = built.unexpected_sections
    attachment_count = built.attachment_element_count

    prefix_refused = (
        request.offered_revision_identity is not None
        and offered_revision_identity_is_prefix(
            request.offered_revision_identity,
            ORIGINAL_ENACTMENT_DIGEST,
        )
    )
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id=ORIGINAL_ENACTMENT_WORK_ID,
        owned_bytes=read.owned_bytes,
    )
    assembly_digest = evaluation.binding.content_digest
    assembly_revision_id = evaluation.binding.revision_id
    digest_joined = (
        assembly_digest == ORIGINAL_ENACTMENT_DIGEST and len(assembly_digest) == 64
    )
    store_root = (
        digest_joined
        and not prefix_refused
        and evaluation.selected_legal_state_present is False
    )
    check_root = (
        evaluation.scoped_source_legal_topology_check_root if store_root else None
    )
    rows_ok = (
        not unexpected
        and not any(
            row.terminal is CompletenessRowTerminal.CONTRADICTED for row in rows
        )
        and any(
            row.row_id == "compartment:body"
            and row.recording == RECORDING_INCLUDED_LEGAL_CONTENT
            for row in rows
        )
        and tuple(row.row_id for row in rows) == DENOMINATOR_MEMBER_IDS
    )
    rows_accounted = _predicate_would_account(rows, role_terminals)
    if rows_ok and (store_root or prefix_refused):
        disposition = CompletenessComputationDisposition.ACCOUNT_OPEN
        if (
            rows_accounted
            and not flags.fragment_refused
            and not built.unclassified_content
            and read.semantic_digest == ORIGINAL_ENACTMENT_DIGEST
            and claim == str(BaseSourceSetFullWorkClaim.NOT_CLAIMED)
        ):
            reason = "source_denominator_accounted"
            completeness_outcome = CompletenessOutcome.SOURCE_DENOMINATOR_ACCOUNTED
        else:
            reason = "open"
            completeness_outcome = CompletenessOutcome.OPEN
    elif not rows_ok:
        reason = "denominator_contradicted"
        disposition = CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
        completeness_outcome = CompletenessOutcome.OPEN
    else:
        reason = "track_b_cite_refused"
        disposition = CompletenessComputationDisposition.ACCOUNT_CONTRADICTED
        completeness_outcome = CompletenessOutcome.OPEN
    account = _seal(
        requirement_set_root=requirement_set.requirement_set_root,
        read=read,
        reason=reason,
        rows=rows,
        use_roots=use_roots,
        revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
        bss_root=bss.source_set_root,
        bss_outcome=str(bss.outcome),
        pairing_group=PAIRING_GROUP,
        full_work_claim=claim,
        role_terminals=role_terminals,
        topology_root=topology.topology_root,
        check_root=check_root,
        assembly_digest=assembly_digest,
        assembly_revision_id=assembly_revision_id,
        owner_selected=evaluation.selected_legal_state_present,
        revision_join_refused=prefix_refused,
        fragment_keys=fragment_keys,
        fragment_eids=fragment_eids,
        fragment_scope=fragment_scope,
        fragment_outcome=str(fragment_outcome),
        body_recording=(
            RECORDING_INCLUDED_LEGAL_CONTENT if body_included else None
        ),
        attachment_count=attachment_count,
        family_refusals=_family_refusals(rows, request.proposed_family_values),
        eid_refused=eid_refused,
        fragment_refused=flags.fragment_refused,
        closure_refused=flags.closure_refused,
        benign_refused=flags.benign_refused,
        absence_refused=flags.absence_refused,
        heading_refused=flags.heading_refused,
        completeness_outcome=completeness_outcome,
        inline_contributions=built.inline_contributions,
        exclusion_contributions=built.exclusion_contributions,
        operative_table_contributions=built.operative_table_contributions,
        unclassified_content=built.unclassified_content,
        absence_assessment=absence_assessment,
    )
    return _finish(disposition, account, reason)
