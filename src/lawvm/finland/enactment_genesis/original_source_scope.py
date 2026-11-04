"""Full original source accounting with explicit unqualified semantic premises.

This owner is a prerequisite computation, not a checked origin or a complete
programme. A coherent captured census, all-read compartment absence and
Source5's T/G facts do not establish source-regime adequacy or the documentary
nonlegal-contribution law. Those missing propositions remain blocking here.
Historical J4/topology/Source5 profiles are unchanged.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.base_source_set.request import BaseSourceHorizon
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    ContributionConstructionOutcome,
    FragmentElaborationOutcome,
    FinlandBaseBodyFragmentComputation,
    check_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    CoverageChannel,
    TEMPORAL_APPLICABILITY_POPULATION,
)
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest
from lawvm.finland.enactment_genesis.plain_section_content_syntax import index_syntax_units
from lawvm.finland.exact_source_topology.syntax import FinlandFrozenSyntaxUnit
from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceCompartmentStatus,
    CapturedOriginalAbsenceAssessment,
    CapturedOriginalPopulation,
    CapturedReadCompartmentAssessment,
    _assess_captured_original_absence,
    captured_absence_species_holds,
)


class OriginalSourceDispositionKind(StrEnum):
    LEGAL_CONTRIBUTION = "legal_contribution"
    SOURCE_REPRESENTATION = "source_representation"
    EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED = "evidence_retained_semantics_unqualified"
    UNSUPPORTED = "unsupported_source"


class OriginalSourceScopeBlocker(StrEnum):
    SOURCE_HORIZON_UNRESOLVED = "source_horizon_unresolved"
    SOURCE_CAPTURE_UNAVAILABLE = "source_capture_unavailable"
    SOURCE_CAPTURE_CONTRADICTED = "source_capture_contradicted"
    COMPARTMENT_ABSENCE_UNQUALIFIED = "compartment_absence_unqualified"
    SOURCE_REGIME_ADEQUACY_UNQUALIFIED = "source_regime_adequacy_unqualified"
    DOCUMENTARY_SEMANTICS_UNQUALIFIED = "documentary_semantics_unqualified"
    SOURCE_SYNTAX_UNAVAILABLE = "source_syntax_unavailable"
    SOURCE_MEMBER_UNSUPPORTED = "source_member_unsupported"


@dataclass(frozen=True, slots=True)
class OriginalSourceDisposition:
    source_locator: str | None
    declared_language: str | None
    source_digest: str | None
    revision_id: str | None
    unit_id: str | None
    channel: str
    terminal: OriginalSourceDispositionKind
    construction_ref: str | None


@dataclass(frozen=True, slots=True)
class OriginalSourceScopeRequest:
    original: FinlandEnactmentGenesisRequest
    capture: CapturedOriginalPopulation | None


@dataclass(frozen=True, slots=True)
class OriginalSourceScopeComputation:
    absence: CapturedOriginalAbsenceAssessment | None
    source_dispositions: tuple[OriginalSourceDisposition, ...]
    blockers: tuple[OriginalSourceScopeBlocker, ...]


class OriginalSourceScopeViolation(StrEnum):
    ORIGINAL_SUBJECT = "original_source_scope_subject_mismatch"
    BODY_CONTRIBUTION = "original_source_scope_body_refused"
    SOURCE_ACCOUNT = "original_source_scope_account_mismatch"


def _source_scope_from_original(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
) -> OriginalSourceScopeComputation:
    """Propose total source rows, keeping every currently missing legal premise.

    No candidate enum/retained id authorizes DocumentaryEvidence. Existing
    Source5 classifications are retained with their actual relation boundary;
    they do not remove DOCUMENTARY_SEMANTICS_UNQUALIFIED.
    """
    original = request.original
    blockers = [OriginalSourceScopeBlocker.SOURCE_REGIME_ADEQUACY_UNQUALIFIED]
    if original.source_horizon is not BaseSourceHorizon.ORIGINAL_ENACTMENT:
        blockers.append(OriginalSourceScopeBlocker.SOURCE_HORIZON_UNRESOLVED)
    rows: list[OriginalSourceDisposition] = []
    owned = original.exact_source_topology.request.owned_byte_rows
    absence = None
    contexts: tuple[tuple[CapturedReadCompartmentAssessment, dict[str, FinlandFrozenSyntaxUnit] | None], ...] = ()
    if request.capture is None:
        blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_UNAVAILABLE)
    else:
        if len(owned) != 1:
            blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_CONTRADICTED)
        absence, contexts = _assess_captured_original_absence(
            request.capture, selected_main_bytes=owned[0].owned_bytes if len(owned) == 1 else None,
        )
        assessment = absence.assessment
        if assessment.unresolved_obligations or assessment.work_id != original.work_id:
            blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_CONTRADICTED)
        if (
            assessment.attachment_status is not AbsenceCompartmentStatus.CHECKED
            or assessment.supplement_status is not AbsenceCompartmentStatus.CHECKED
        ):
            blockers.append(OriginalSourceScopeBlocker.COMPARTMENT_ABSENCE_UNQUALIFIED)
    account = None if composition.fpcp is None else composition.fpcp.account
    atom_by_slot = {} if account is None else {
        (atom.revision_id, atom.unit_id, str(atom.channel)): atom
        for atom in account.coverage_atoms
    }
    retained_by_atom = {} if account is None else {
        row.atom_id: row.retained_classification
        for row in account.atom_dispositions
        if row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
    }
    # A Source5 atom's section marker is a source coordinate, not a legal
    # admission. Bind only actual successful C2/C3 assignment/value rows.
    assignments = {
        row.source_section_occurrence_id: row.assignment_root
        for row in composition.cut2.account.assignments
    } if (
        composition.cut2.outcome is FragmentElaborationOutcome.PRODUCED
        and composition.cut3.outcome is ContributionConstructionOutcome.PRODUCED
    ) else {}
    legal_sections = {
        (row.revision_id, row.section_eid): assignments[row.section_occurrence_id]
        for row in composition.whole_work_original.sections
        if row.section_occurrence_id in assignments
    }
    def append_units(
        *,
        locator: str | None,
        language: str | None,
        digest: str | None,
        revision_id: str | None,
        units: dict[str, FinlandFrozenSyntaxUnit],
    ) -> None:
        # The all-read freezer/index belongs to this immutable computation.
        # No submitted context or second parse participates in this projection.
        for current in sorted(units.values(), key=lambda unit: unit.document_order_index):
            rows.append(OriginalSourceDisposition(
                locator, language, digest, revision_id, current.unit_id, "structure",
                OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, None,
            ))
            for channel, text in (
                (CoverageChannel.ELEMENT_TEXT, current.text),
                (CoverageChannel.ELEMENT_TAIL, current.tail),
            ):
                atom = None if revision_id is None else atom_by_slot.get((revision_id, current.unit_id, str(channel)))
                assignment = None if atom is None or atom.section_eid is None else legal_sections.get((atom.revision_id, atom.section_eid))
                if not text or text.isspace():
                    terminal = OriginalSourceDispositionKind.SOURCE_REPRESENTATION
                    evidence = None
                elif assignment is not None:
                    terminal = OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
                    evidence = assignment
                else:
                    evidence = None if atom is None else retained_by_atom.get(atom.atom_id)
                    terminal = (
                        OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
                        if evidence is not None else OriginalSourceDispositionKind.UNSUPPORTED
                    )
                    blockers.append(OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED)
                rows.append(OriginalSourceDisposition(locator, language, digest, revision_id, current.unit_id, str(channel), terminal, evidence))
            for name, _value in current.attributes:
                rows.append(OriginalSourceDisposition(
                    locator, language, digest, revision_id, current.unit_id, f"attribute:{name}",
                    OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, None,
                ))
                blockers.append(OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED)

    selected_contexts: set[int] = set()
    main_locator = f"finlex://sd/{original.work_id}/fin/main.xml"
    main_context_count = sum(source.read.locator == main_locator for source, _units in contexts)
    for binding in original.revision_syntax_bindings:
        syntax = binding.syntax
        if syntax is None or syntax.document_element is None:
            blockers.append(OriginalSourceScopeBlocker.SOURCE_SYNTAX_UNAVAILABLE)
            continue
        matches = [
            index for index, (source, units) in enumerate(contexts)
            if main_context_count == 1 and index not in selected_contexts
            and source.read.locator == main_locator and source.declared_language == "fin"
            and len(owned) == 1 and source.read.owned_bytes == owned[0].owned_bytes
            and source.content_digest == binding.owned_bytes_digest
            and source.syntax_root == syntax.syntax_root and units is not None
        ]
        if len(matches) == 1:
            index = matches[0]
            selected_contexts.add(index)
            source, units = contexts[index]
            assert units is not None
            rows.append(OriginalSourceDisposition(
                source.read.locator, source.declared_language, source.content_digest, binding.revision_id, None, "read",
                OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, None,
            ))
            append_units(locator=source.read.locator, language=source.declared_language,
                         digest=source.content_digest, revision_id=binding.revision_id, units=units)
        else:
            # An unavailable/contradicted capture cannot erase the separately
            # supplied selected original population. No locator is fabricated.
            append_units(locator=None, language=None, digest=binding.owned_bytes_digest,
                         revision_id=binding.revision_id, units=index_syntax_units(syntax))
    for index, (source, units) in enumerate(contexts):
        if index in selected_contexts:
            continue
        rows.append(OriginalSourceDisposition(
            source.read.locator, source.declared_language, source.content_digest, None, None, "read",
            OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
            if units is not None else OriginalSourceDispositionKind.UNSUPPORTED, None,
        ))
        if units is not None:
            # Ancillary XML has exact read provenance, but no selected Finnish
            # revision or legal-contribution inference, even for equal text.
            append_units(locator=source.read.locator, language=source.declared_language,
                         digest=source.content_digest, revision_id=None, units=units)
    if any(row.terminal is OriginalSourceDispositionKind.UNSUPPORTED for row in rows):
        blockers.append(OriginalSourceScopeBlocker.SOURCE_MEMBER_UNSUPPORTED)
    return OriginalSourceScopeComputation(absence, tuple(rows), tuple(dict.fromkeys(blockers)))


def produce_original_source_scope(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
) -> OriginalSourceScopeComputation:
    """Nominate the account; this entry does not authorize its consumption."""
    return _source_scope_from_original(request, composition)


def check_original_source_scope(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    candidate: OriginalSourceScopeComputation,
) -> tuple[OriginalSourceScopeViolation, ...]:
    """Original operands and actual BODY owner, never candidate issue tuples."""
    if type(request) is not OriginalSourceScopeRequest or type(composition) is not FinlandBaseBodyFragmentComputation:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    try:
        original = request.original
        capture = request.capture
        received_original = composition.request
    except AttributeError:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if type(original) is not FinlandEnactmentGenesisRequest or (
        capture is not None and type(capture) is not CapturedOriginalPopulation
    ) or type(received_original) is not FinlandEnactmentGenesisRequest or received_original != original:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if check_finland_body_fragment_composition(original, composition):
        return (OriginalSourceScopeViolation.BODY_CONTRIBUTION,)
    if type(candidate) is not OriginalSourceScopeComputation:
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    try:
        if (type(candidate.blockers) is not tuple
            or any(not any(item is member for member in OriginalSourceScopeBlocker) for item in candidate.blockers)
            or type(candidate.source_dispositions) is not tuple
            or (candidate.absence is not None and not captured_absence_species_holds(candidate.absence))):
            return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
        for row in candidate.source_dispositions:
            if (type(row) is not OriginalSourceDisposition
                or (row.source_locator is not None and type(row.source_locator) is not str)
                or (row.declared_language is not None and type(row.declared_language) is not str)
                or (row.source_digest is not None and type(row.source_digest) is not str)
                or (row.revision_id is not None and type(row.revision_id) is not str)
                or (row.unit_id is not None and type(row.unit_id) is not str)
                or type(row.channel) is not str
                or not any(row.terminal is member for member in OriginalSourceDispositionKind)
                or (row.construction_ref is not None and type(row.construction_ref) is not str)):
                return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    except AttributeError:
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    if candidate != _source_scope_from_original(request, composition):
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    return ()
