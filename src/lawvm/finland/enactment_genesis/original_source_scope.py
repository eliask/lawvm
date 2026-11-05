"""Full original source accounting with explicit unqualified semantic premises.

This owner is a prerequisite computation, not a checked origin or a complete
programme. A coherent captured census, all-read compartment absence and
Source5's T/G facts do not establish source-regime adequacy or documentary
semantics. The modern profile receives exact documentary values at their own
source construction boundary. Unqualified remaining material and the source
regime still block full scope. Historical J4/topology/Source5 and the explicit
captured-census profile retain their original propositions.
"""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.base_source_set.request import BaseSourceHorizon
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    ContributionConstructionOutcome,
    FragmentElaborationOutcome,
    FinlandBaseBodyFragmentComputation,
    check_finland_body_fragment_composition,
)
from lawvm.finland.original_enactment_source_completeness.absence import (
    original_expression_element_id, original_frbr_date_declaration,
    original_frbr_identity_value)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    CoverageChannel,
    OriginalExpressionElementId,
    OriginalFrbrDateDeclaration,
    OriginalFrbrUriIdentity,
    _syntax_parents,
    DocumentaryCheckResult,
    DocumentaryEvidence,
    check_documentary_evidence_in_units,
    documentary_evidence_species_holds,
    propose_documentary_evidence_in_units,
    TEMPORAL_APPLICABILITY_POPULATION,
    _declared_documentary_field_slots,
    _propose_declared_documentary_field,
    _check_declared_documentary_field,
    _propose_nonfield_documentary_evidence_in_units,
    _check_nonfield_documentary_evidence_in_units,
)
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest
from lawvm.finland.enactment_genesis.plain_section_content_syntax import index_syntax_units
from lawvm.finland.exact_source_topology.syntax import FinlandFrozenSyntaxUnit
from lawvm.core.source_read_result import SourceReadResult
from lawvm.finland.original_enactment_source_completeness.package import (
    CapturedOriginalPackagePopulation, PackageMemberCoordinate,
    PackageSyntaxUnitCoordinate, DeclaredOriginalManifestation,
    PackagePdfPageAccount,
    assess_package_original_absence, propose_original_manifestation, index_package_members,
    check_original_manifestation, ManifestationCheckResult,
    project_member_pdf_account, package_intake_refuses_pdf_observation,
    package_pdf_page_account_species_holds,
    package_unit_species_holds, manifestation_species_holds, package_read_graph_holds, package_capture_graph_holds,
)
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
    DOCUMENTARY_EVIDENCE = "documentary_evidence"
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
    unit_id: str | PackageSyntaxUnitCoordinate | None
    channel: str
    terminal: OriginalSourceDispositionKind
    construction_ref: str | DocumentaryEvidence | DeclaredOriginalManifestation | PackagePdfPageAccount | None


class OriginalSourceScopeProfile(StrEnum):
    CAPTURED_CENSUS_V1 = "fi.original_source_scope.captured_census.v1"
    DOCUMENTARY_V2 = "fi.original_source_scope.documentary.v2"
    DOCUMENTARY_V3 = "fi.original_source_scope.documentary.v3"
    DOCUMENTARY_V4 = "fi.original_source_scope.documentary.v4"
    DOCUMENTARY_V5 = "fi.original_source_scope.documentary.v5"
    DOCUMENTARY_V6 = "fi.original_source_scope.documentary.v6"
    PACKAGED_V3 = "fi.original_source_scope.packaged.v3"
    PACKAGED_V4 = "fi.original_source_scope.packaged.v4"


@dataclass(frozen=True, slots=True)
class OriginalSourceScopeRequest:
    original: FinlandEnactmentGenesisRequest
    capture: CapturedOriginalPopulation | CapturedOriginalPackagePopulation | None
    profile: OriginalSourceScopeProfile | None = None

    def __post_init__(self) -> None:
        if self.profile is None:
            object.__setattr__(self, "profile", (
                OriginalSourceScopeProfile.PACKAGED_V4
                if type(self.capture) is CapturedOriginalPackagePopulation
                else OriginalSourceScopeProfile.DOCUMENTARY_V6
            ))


@dataclass(frozen=True, slots=True)
class OriginalSourceScopeComputation:
    absence: CapturedOriginalAbsenceAssessment | None
    source_dispositions: tuple[OriginalSourceDisposition, ...]
    blockers: tuple[OriginalSourceScopeBlocker, ...]


class OriginalSourceScopeViolation(StrEnum):
    ORIGINAL_SUBJECT = "original_source_scope_subject_mismatch"
    BODY_CONTRIBUTION = "original_source_scope_body_refused"
    SOURCE_ACCOUNT = "original_source_scope_account_mismatch"


class _DocumentarySourceMismatch(ValueError):
    """Internal receiving disagreement, emitted as the existing scope finding."""


def _source_scope_from_original(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    *, _documentary_receiving: tuple[OriginalSourceDisposition, ...] | None = None,
) -> OriginalSourceScopeComputation:
    """Propose total source rows, keeping every currently missing legal premise.

    The original chooses the profile. V2 receives documentary values from the
    same source constructors while V1 preserves its nongranting census. In
    receiving mode candidate values are checked directly against original slots;
    no documentary proposer is invoked to build an expected value.
    """
    original = request.original
    if not any(request.profile is profile for profile in OriginalSourceScopeProfile):
        raise TypeError("source-scope request requires its expected canonical profile")
    # Receiving values are proposals only. Exact source row identity is still
    # rebuilt from every original read, with multiplicity checked below.
    submitted_documentary = {} if _documentary_receiving is None else {
        (row.source_locator, row.declared_language, row.source_digest,
         row.revision_id, row.unit_id, row.channel): row.construction_ref
        for row in _documentary_receiving
        if row.terminal is OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
    }
    blockers = [OriginalSourceScopeBlocker.SOURCE_REGIME_ADEQUACY_UNQUALIFIED]
    if original.source_horizon is not BaseSourceHorizon.ORIGINAL_ENACTMENT:
        blockers.append(OriginalSourceScopeBlocker.SOURCE_HORIZON_UNRESOLVED)
    rows: list[OriginalSourceDisposition] = []
    owned = original.exact_source_topology.request.owned_byte_rows
    absence = None
    package_contexts = ()
    contexts: tuple[tuple[CapturedReadCompartmentAssessment, dict[str, FinlandFrozenSyntaxUnit] | None], ...] = ()
    if request.capture is None:
        blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_UNAVAILABLE)
    else:
        if len(owned) != 1:
            blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_CONTRADICTED)
        if isinstance(request.capture, CapturedOriginalPackagePopulation):
            if request.profile not in (OriginalSourceScopeProfile.PACKAGED_V3, OriginalSourceScopeProfile.PACKAGED_V4):
                raise TypeError("package capture requires its explicit package profile")
            absence, package_contexts = assess_package_original_absence(request.capture, work_id=original.work_id)
        else:
            if request.profile in (OriginalSourceScopeProfile.PACKAGED_V3, OriginalSourceScopeProfile.PACKAGED_V4):
                raise TypeError("package profile requires original package capture")
            assert isinstance(request.capture, CapturedOriginalPopulation)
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
        member: PackageMemberCoordinate | None = None,
        declared_xml: bool = False,
    ) -> None:
        # The all-read freezer/index belongs to this immutable computation.
        # No submitted context or second parse participates in this projection.
        # Private scratch, computed only from this boundary's admitted units.
        source_parents = (
            _syntax_parents(units)
            if (revision_id is not None and request.profile is not OriginalSourceScopeProfile.CAPTURED_CENSUS_V1)
            or (declared_xml and request.profile is OriginalSourceScopeProfile.PACKAGED_V4)
            else None
        )
        declared_fields = (
            _declared_documentary_field_slots(units, source_parents, work_id=original.work_id)
            if (request.profile is OriginalSourceScopeProfile.PACKAGED_V4
                and declared_xml and language is not None and source_parents is not None)
            else {}
        )
        based_units: set[str] = set()
        base_free: dict[str, bool] = {}
        if request.profile in (OriginalSourceScopeProfile.DOCUMENTARY_V3,
                               OriginalSourceScopeProfile.DOCUMENTARY_V4,
                               OriginalSourceScopeProfile.DOCUMENTARY_V5,
                               OriginalSourceScopeProfile.DOCUMENTARY_V6,
                               OriginalSourceScopeProfile.PACKAGED_V4):
            eid_counts = Counter(
                attr_value for unit in units.values()
                    for attr_name, attr_value in unit.attributes if attr_name == "eId")
            # #id is internal only with no xml:base in scope: an in-scope base
            # retargets the fragment to another resource entirely. Ancestor
            # ids are unit_id prefixes (u://a/b/c -> u://a/b -> u://a -> u:).
            based_units = {
                unit.unit_id for unit in units.values()
                if any(attr_name == "{http://www.w3.org/XML/1998/namespace}base"
                       for attr_name, _value in unit.attributes)
            }
            base_free = {
                unit.unit_id: not any(
                    unit.unit_id.rsplit("/", depth)[0] in based_units
                    for depth in range(unit.unit_id.count("/"))
                )
                for unit in units.values()
            } if based_units else {}
        else:
            eid_counts = {}
        for current in sorted(units.values(), key=lambda unit: unit.document_order_index):
            coordinate = current.unit_id if member is None else PackageSyntaxUnitCoordinate(member, current.unit_id)
            rows.append(OriginalSourceDisposition(
                locator, language, digest, revision_id, coordinate, "structure",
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
                    documentary = None
                    if request.profile is OriginalSourceScopeProfile.PACKAGED_V4:
                        proposed = submitted_documentary.get((locator, language, digest, revision_id, coordinate, str(channel)))
                        value = proposed if documentary_evidence_species_holds(proposed) else None
                        field = declared_fields.get(current.unit_id) if channel is CoverageChannel.ELEMENT_TEXT else None
                        if field is not None:
                            if _documentary_receiving is None:
                                documentary = _propose_declared_documentary_field(field, text)
                            elif _check_declared_documentary_field(field, text, value) is DocumentaryCheckResult.MISMATCH:
                                raise _DocumentarySourceMismatch(current.unit_id)
                            else:
                                documentary = value
                        elif (atom is not None and atom.section_eid is None and revision_id is not None
                              and channel is CoverageChannel.ELEMENT_TEXT and source_parents is not None):
                            # These other exact-source families retain their own
                            # meaning. Failed modern fields never retry pins.
                            if _documentary_receiving is None:
                                documentary = _propose_nonfield_documentary_evidence_in_units(
                                    units, unit_id=current.unit_id, text=text, work_id=original.work_id,
                                    revision_id=revision_id, _source_parents=source_parents,
                                )
                            else:
                                checked = _check_nonfield_documentary_evidence_in_units(
                                    units, value, unit_id=current.unit_id, text=text, work_id=original.work_id,
                                    revision_id=revision_id, _source_parents=source_parents,
                                )
                                if checked is DocumentaryCheckResult.MISMATCH:
                                    raise _DocumentarySourceMismatch(current.unit_id)
                                if checked is DocumentaryCheckResult.MATCHES:
                                    documentary = value
                    elif (request.profile is not OriginalSourceScopeProfile.CAPTURED_CENSUS_V1
                        and atom is not None and revision_id is not None):
                        if _documentary_receiving is None:
                            documentary = propose_documentary_evidence_in_units(
                                units, unit_id=current.unit_id, section_eid=atom.section_eid,
                                channel=channel, text=text, work_id=original.work_id, revision_id=revision_id,
                                _source_parents=source_parents,
                            )
                        else:
                            proposed = submitted_documentary.get((locator, language, digest, revision_id, coordinate, str(channel)))
                            value = proposed if documentary_evidence_species_holds(proposed) else None
                            checked = check_documentary_evidence_in_units(
                                units, value, unit_id=current.unit_id, section_eid=atom.section_eid,
                                channel=channel, text=text, work_id=original.work_id, revision_id=revision_id,
                                _source_parents=source_parents,
                            )
                            if checked is DocumentaryCheckResult.MISMATCH:
                                raise _DocumentarySourceMismatch(current.unit_id)
                            if checked is DocumentaryCheckResult.MATCHES:
                                documentary = value
                    if documentary is not None:
                        terminal = OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
                        evidence = documentary
                    else:
                        evidence = None if atom is None else retained_by_atom.get(atom.atom_id)
                        terminal = (
                            OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
                            if evidence is not None else OriginalSourceDispositionKind.UNSUPPORTED
                        )
                        blockers.append(OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED)
                rows.append(OriginalSourceDisposition(locator, language, digest, revision_id, coordinate, str(channel), terminal, evidence))
            for name, _value in current.attributes:
                reference = (
                    _value[1:]
                    if (request.profile in (OriginalSourceScopeProfile.DOCUMENTARY_V3,
                                            OriginalSourceScopeProfile.DOCUMENTARY_V4,
                                            OriginalSourceScopeProfile.DOCUMENTARY_V5,
                                            OriginalSourceScopeProfile.DOCUMENTARY_V6)
                        and name in ("refersTo", "href") and _value.startswith("#"))
                    else None
                )
                identity = (
                    original_frbr_identity_value(
                        current,
                        None if source_parents is None else source_parents.get(current.unit_id),
                        work_id=original.work_id, language=language,
                        base_free_unit=not based_units or base_free.get(current.unit_id, False))
                    if (request.profile in (OriginalSourceScopeProfile.DOCUMENTARY_V4,
                                            OriginalSourceScopeProfile.DOCUMENTARY_V5,
                                            OriginalSourceScopeProfile.DOCUMENTARY_V6,
                                            OriginalSourceScopeProfile.PACKAGED_V4)
                        and revision_id is not None and name == "value")
                    else None
                )
                date_decl = (
                    original_frbr_date_declaration(
                        current,
                        None if source_parents is None else source_parents.get(current.unit_id))
                    if (request.profile in (OriginalSourceScopeProfile.DOCUMENTARY_V5,
                                            OriginalSourceScopeProfile.DOCUMENTARY_V6,
                                            OriginalSourceScopeProfile.PACKAGED_V4)
                        and revision_id is not None and name == "date")
                    else None
                )
                if date_decl is not None:
                    rows.append(OriginalSourceDisposition(
                        locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                        OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE,
                        OriginalFrbrDateDeclaration(*date_decl),
                    ))
                    continue
                element_id = (
                    original_expression_element_id(current, eid_counts=eid_counts)
                    if (request.profile in (OriginalSourceScopeProfile.DOCUMENTARY_V6,
                                            OriginalSourceScopeProfile.PACKAGED_V4)
                        and revision_id is not None and name == "eId")
                    else None
                )
                if element_id is not None:
                    rows.append(OriginalSourceDisposition(
                        locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                        OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE,
                        OriginalExpressionElementId(element_id),
                    ))
                    continue
                if identity is not None:
                    rows.append(OriginalSourceDisposition(
                        locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                        OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE,
                        OriginalFrbrUriIdentity(*identity),
                    ))
                    continue
                if (reference is not None and eid_counts.get(reference) == 1
                        and (not based_units or base_free.get(current.unit_id, False))):
                    # Verified internal cross-reference: the attribute is the
                    # element's own link to exactly one declared eId sibling.
                    rows.append(OriginalSourceDisposition(
                        locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                        OriginalSourceDispositionKind.SOURCE_REPRESENTATION, reference,
                    ))
                    continue
                rows.append(OriginalSourceDisposition(
                    locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                    OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, None,
                ))
                blockers.append(OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED)

    if request.profile in (OriginalSourceScopeProfile.PACKAGED_V3, OriginalSourceScopeProfile.PACKAGED_V4):
        if absence is not None:
            for read in absence.reads:
                assert type(read.read) is SourceReadResult
                rows.append(OriginalSourceDisposition(
                    read.read.claim.locator, read.declared_language, read.content_digest, None, None, "read",
                    OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, None,
                ))
        submitted_roles = {} if _documentary_receiving is None else {
            row.unit_id: row.construction_ref for row in _documentary_receiving if row.channel == "manifestation"
        }
        roles: dict[PackageMemberCoordinate, DeclaredOriginalManifestation] = {}
        member_index = index_package_members(package_contexts)
        role_rows: list[OriginalSourceDisposition] = []
        for member in package_contexts:
            coordinate = PackageSyntaxUnitCoordinate(member.coordinate, None)
            if _documentary_receiving is None:
                role = propose_original_manifestation(member, member_index, work_id=original.work_id)
            else:
                proposed = submitted_roles.get(coordinate)
                role = proposed if manifestation_species_holds(proposed) else None
                checked = check_original_manifestation(role, member, member_index, work_id=original.work_id)
                if checked is ManifestationCheckResult.MISMATCH:
                    raise _DocumentarySourceMismatch(str(coordinate))
            if role is not None:
                roles[member.coordinate] = role
                role_rows.append(OriginalSourceDisposition(
                    member.locator, member.language, member.digest, None, coordinate, "manifestation",
                    OriginalSourceDispositionKind.SOURCE_REPRESENTATION, role,
                ))
            elif member.syntax is not None:
                blockers.append(OriginalSourceScopeBlocker.SOURCE_MEMBER_UNSUPPORTED)
        linked = {role.component_target for role in roles.values() if role.component_target is not None}
        # Member-bound PDF page/residual accounts at the existing ingest owner.
        # Byte custody plus total page coverage per PDF member; region/frame
        # roles stay unqualified. One canonical byte-to-page projection per
        # boundary: produce observes once, receive freshly checks once against
        # the same original bytes. Aggregate intake refusals admit no PDF
        # backend calls at all; unexpected ingest faults propagate loudly.
        submitted_pdf = {} if _documentary_receiving is None else {
            row.unit_id: row.construction_ref for row in _documentary_receiving if row.channel == "pdf_page_account"
        }
        pdf_rows: list[OriginalSourceDisposition] = []
        # Fail closed: without the checked intake decision no PDF bytes are
        # observed. (Absence is set on every packaged path that admits members.)
        intake_refused = True
        if absence is not None:
            intake_refused = package_intake_refuses_pdf_observation(absence.assessment.unresolved_obligations)
        if not intake_refused:
            for member in package_contexts:
                coordinate = PackageSyntaxUnitCoordinate(member.coordinate, None)
                if member.issue is not None or member.syntax is not None or member.digest is None:
                    if _documentary_receiving is not None:
                        proposed = submitted_pdf.get(coordinate)
                        if proposed is not None and package_pdf_page_account_species_holds(proposed):
                            raise _DocumentarySourceMismatch(str(coordinate))
                    continue
                member_bytes = member.raw_pdf
                expected = project_member_pdf_account(member_bytes=member_bytes, member_digest=member.digest)
                if _documentary_receiving is None:
                    if expected is None:
                        continue
                    accepted = expected
                else:
                    proposed = submitted_pdf.get(coordinate)
                    value = proposed if package_pdf_page_account_species_holds(proposed) else None
                    if expected is None:
                        if value is not None:
                            raise _DocumentarySourceMismatch(str(coordinate))
                        continue
                    if value is None or value != expected:
                        raise _DocumentarySourceMismatch(str(coordinate))
                    accepted = value
                pdf_rows.append(OriginalSourceDisposition(
                    member.locator, member.language, member.digest, None, coordinate, "pdf_page_account",
                    OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, accepted,
                ))
        # Complete read/member population precedes every source unit/channel.
        for member in package_contexts:
            coordinate = PackageSyntaxUnitCoordinate(member.coordinate, None)
            rows.append(OriginalSourceDisposition(
                member.locator, member.language, member.digest, None, coordinate, "member",
                OriginalSourceDispositionKind.UNSUPPORTED if (member.issue is not None
                    or (member.coordinate not in roles and member.coordinate not in linked))
                else OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, None,
            ))
        rows.extend(role_rows)
        rows.extend(pdf_rows)
        xml_counts = Counter(coordinate.read_index for coordinate, role in roles.items() if role.format == "xml")
        selected: dict[PackageMemberCoordinate, str] = {}
        for binding in original.revision_syntax_bindings:
            syntax = binding.syntax
            matches = [member for member in package_contexts
                       if member.language == "fin" and member.coordinate in roles
                       and roles[member.coordinate].format == "xml"
                       and xml_counts[member.coordinate.read_index] == 1
                       and len(owned) == 1 and member.raw_xml == owned[0].owned_bytes
                       and syntax is not None and member.syntax is not None
                       and member.digest == binding.owned_bytes_digest
                       and member.syntax.syntax_root == syntax.syntax_root]
            if len(matches) == 1:
                selected[matches[0].coordinate] = binding.revision_id
            else:
                blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_CONTRADICTED)
                if syntax is not None:
                    append_units(locator=None, language=None, digest=binding.owned_bytes_digest,
                                 revision_id=binding.revision_id, units=index_syntax_units(syntax))
        for member in package_contexts:
            if member.units is not None:
                append_units(locator=member.locator, language=member.language, digest=member.digest,
                             revision_id=selected.get(member.coordinate), units=member.units, member=member.coordinate,
                             declared_xml=member.coordinate in roles and roles[member.coordinate].format == "xml")
        blockers.append(OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED)
    else:
        selected_contexts: set[int] = set()
        main_locator = f"finlex://sd/{original.work_id}/fin/main.xml"
        main_context_count = sum(source.locator == main_locator for source, _units in contexts)
        for binding in original.revision_syntax_bindings:
            syntax = binding.syntax
            if syntax is None or syntax.document_element is None:
                blockers.append(OriginalSourceScopeBlocker.SOURCE_SYNTAX_UNAVAILABLE)
                continue
            matches = [
                index for index, (source, units) in enumerate(contexts)
                if main_context_count == 1 and index not in selected_contexts
                and source.locator == main_locator and source.declared_language == "fin"
                and len(owned) == 1 and source.owned_bytes == owned[0].owned_bytes
                and source.content_digest == binding.owned_bytes_digest
                and source.syntax_root == syntax.syntax_root and units is not None
            ]
            if len(matches) == 1:
                index = matches[0]
                selected_contexts.add(index)
                source, units = contexts[index]
                assert units is not None
                rows.append(OriginalSourceDisposition(
                    source.locator, source.declared_language, source.content_digest, binding.revision_id, None, "read",
                    OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, None,
                ))
                append_units(locator=source.locator, language=source.declared_language,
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
                source.locator, source.declared_language, source.content_digest, None, None, "read",
                OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
                if units is not None else OriginalSourceDispositionKind.UNSUPPORTED, None,
            ))
            if units is not None:
                # Ancillary XML has exact read provenance, but no selected Finnish
                # revision or legal-contribution inference, even for equal text.
                append_units(locator=source.locator, language=source.declared_language,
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
        profile = request.profile
    except AttributeError:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if not any(profile is member for member in OriginalSourceScopeProfile):
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if type(original) is not FinlandEnactmentGenesisRequest or (
        capture is not None and type(capture) not in (CapturedOriginalPopulation, CapturedOriginalPackagePopulation)
    ) or type(received_original) is not FinlandEnactmentGenesisRequest or received_original != original:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if type(capture) is CapturedOriginalPackagePopulation:
        if (profile not in (OriginalSourceScopeProfile.PACKAGED_V3, OriginalSourceScopeProfile.PACKAGED_V4)
            or not package_capture_graph_holds(capture)):
            return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    elif capture is not None and profile in (OriginalSourceScopeProfile.PACKAGED_V3, OriginalSourceScopeProfile.PACKAGED_V4):
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if check_finland_body_fragment_composition(original, composition):
        return (OriginalSourceScopeViolation.BODY_CONTRIBUTION,)
    if type(candidate) is not OriginalSourceScopeComputation:
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    try:
        # Close retained reads before generic absence validation compares joins.
        if profile in (OriginalSourceScopeProfile.PACKAGED_V3, OriginalSourceScopeProfile.PACKAGED_V4) and candidate.absence is not None:
            if (type(candidate.absence) is not CapturedOriginalAbsenceAssessment
                or type(candidate.absence.reads) is not tuple
                or any(type(row) is not CapturedReadCompartmentAssessment
                       or not package_read_graph_holds(row.read) for row in candidate.absence.reads)):
                return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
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
                or (row.unit_id is not None and type(row.unit_id) is not str and not package_unit_species_holds(row.unit_id))
                or type(row.channel) is not str
                or not any(row.terminal is member for member in OriginalSourceDispositionKind)
                or (row.construction_ref is not None and type(row.construction_ref) is not str
                    and not documentary_evidence_species_holds(row.construction_ref)
                    and not manifestation_species_holds(row.construction_ref)
                    and not package_pdf_page_account_species_holds(row.construction_ref))
                or (row.terminal is OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
                    and not documentary_evidence_species_holds(row.construction_ref))
                or (row.terminal is not OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
                    and row.construction_ref is not None and type(row.construction_ref) is not str
                    and not (row.channel == "manifestation" and row.terminal is OriginalSourceDispositionKind.SOURCE_REPRESENTATION
                             and manifestation_species_holds(row.construction_ref))
                    and not (row.channel == "pdf_page_account"
                             and row.terminal is OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
                             and package_pdf_page_account_species_holds(row.construction_ref)))):
                return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    except AttributeError:
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    try:
        expected = _source_scope_from_original(
            request, composition, _documentary_receiving=candidate.source_dispositions,
        )
    except (_DocumentarySourceMismatch, TypeError, ValueError, AttributeError):
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    if candidate != expected:
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    return ()
