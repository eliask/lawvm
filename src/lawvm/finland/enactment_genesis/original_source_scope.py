"""Full original source accounting with explicit unqualified semantic premises.

This owner is a prerequisite computation, not a checked origin or a complete
programme. A coherent captured census, all-read compartment absence and
Source5's T/G facts do not establish source-regime adequacy. One current
profile per capture species receives exact documentary values at their own
source construction boundary. The selected Finnish expression is then read
under the owner's legal-state profile (``FI_LEGAL_STATE_PROFILE_PREMISE``):
documentary-compartment content is documentary evidence, presentational
value-compartment attributes are projection evidence, value frames are
source representation, and element occurrences of admitted sections are
legal content. Meaning-bearing value attributes receive no such
disposition: they stay unqualified unless their own construction carries
them. Unqualified remaining material and the source regime still block.
"""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import TypeIs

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
    WorkTitleEvidence,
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
from lawvm.finland.enactment_genesis.request import (
    FinlandEnactmentGenesisRequest,
    FinlandRevisionSyntaxBinding,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES,
    PROVISIONS_WRAPPER_NAME_ATTR,
    SECTION_EID_ATTR,
    SECTION_LOCAL_NAME,
    WRAPPER_NAME_ATTR_EXPANDED,
    WRAPPER_OUTLINE_ATTR_EXPANDED,
    index_syntax_units,
)
from lawvm.finland.exact_source_topology.population import AKN_NS, FINLEX_NS
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
)
from lawvm.core.source_read_result import SourceReadResult, SourceReadProduced
from lawvm.core.address_closed_legal_state import DocumentaryCompartmentEvidence, DocumentaryCompartmentKind
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.roots import leaf_hash
from lawvm.finland.original_enactment_source_completeness.package import (
    CapturedOriginalPackagePopulation, PackageMemberCoordinate,
    PackageSyntaxUnitCoordinate, DeclaredOriginalManifestation,
    PackagePdfPageAccount,
    assess_package_original_absence, propose_original_manifestation, index_package_members,
    check_original_manifestation, ManifestationCheckResult,
    project_member_pdf_account, package_intake_refuses_pdf_observation,
    package_pdf_page_account_species_holds,
    package_unit_species_holds, manifestation_species_holds, package_read_graph_holds, package_capture_graph_holds,
    original_package_url,
)
from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceCompartmentStatus,
    CapturedOriginalAbsenceAssessment,
    CapturedOriginalPopulation,
    CapturedReadCompartmentAssessment,
    _assess_captured_original_absence,
    _element_hits,
    captured_absence_species_holds,
)


class OriginalSourceDispositionKind(StrEnum):
    LEGAL_CONTRIBUTION = "legal_contribution"
    DOCUMENTARY_EVIDENCE = "documentary_evidence"
    SOURCE_REPRESENTATION = "source_representation"
    EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED = "evidence_retained_semantics_unqualified"
    UNSUPPORTED = "unsupported_source"
    # Retained occurrence of a member outside the explicitly declared and
    # exactly qualified claimed product. Never a legal-irrelevance finding.
    OUTSIDE_CLAIMED_PRODUCT = "outside_claimed_product"
    # Same-expression publisher PDF named by that expression's checked
    # manifestation. Custody only: the page account stays unqualified, and
    # the PDF is not a legal contribution or a substitute for the XML.
    ALTERNATIVE_REPRESENTATION = "alternative_representation"
    # The other-language XML expression of the same work, identified from
    # that member's own FRBR work and expression. Not legal content of the
    # claimed Finnish product.
    PARALLEL_EXPRESSION = "parallel_expression"
    # Retained presentational source fact: projection evidence, never legal
    # state, under the owner's Finnish legal-state profile ruling.
    PROJECTION_EVIDENCE = "projection_evidence"


class OriginalSourceScopeBlocker(StrEnum):
    SOURCE_HORIZON_UNRESOLVED = "source_horizon_unresolved"
    SOURCE_CAPTURE_UNAVAILABLE = "source_capture_unavailable"
    SOURCE_CAPTURE_CONTRADICTED = "source_capture_contradicted"
    COMPARTMENT_ABSENCE_UNQUALIFIED = "compartment_absence_unqualified"
    SOURCE_REGIME_ADEQUACY_UNQUALIFIED = "source_regime_adequacy_unqualified"
    DOCUMENTARY_SEMANTICS_UNQUALIFIED = "documentary_semantics_unqualified"
    SOURCE_SYNTAX_UNAVAILABLE = "source_syntax_unavailable"
    SOURCE_MEMBER_UNSUPPORTED = "source_member_unsupported"


# Premise of the Finnish main-XML legal-state profile (owner ruling 2026-11-06):
# the legal-state value is title + body + operative attachments; documentary
# compartments are documentary source evidence outside the value; presentational
# body attributes are projection evidence; meaning-bearing attributes stay in.
FI_LEGAL_STATE_PROFILE_PREMISE = "fi.legal_state_profile.owner_ruling.2026-11-06"
FI_LEGAL_STATE_PROFILE_RULE_ID = "fi.original_source_scope.legal_state_profile.v1"


class OriginalSourceCompartment(StrEnum):
    """Top-level compartment of one AKN ``act`` element occurrence."""

    DOCUMENT_FRAME = "document_frame"
    METADATA = "metadata"
    PREFACE = "preface"
    PREAMBLE = "preamble"
    CONCLUSIONS = "conclusions"
    BODY = "body"
    ATTACHMENTS = "attachments"


_DOCUMENTARY_COMPARTMENTS = frozenset({
    OriginalSourceCompartment.DOCUMENT_FRAME, OriginalSourceCompartment.METADATA,
    OriginalSourceCompartment.PREFACE, OriginalSourceCompartment.PREAMBLE,
    OriginalSourceCompartment.CONCLUSIONS,
})
# Compartments whose otherwise-unconstructed text is documentary by compartment.
_TEXT_COMPARTMENTS = frozenset({
    OriginalSourceCompartment.PREFACE,
    OriginalSourceCompartment.PREAMBLE,
    OriginalSourceCompartment.CONCLUSIONS,
})
# Body element families whose identifier is legal-state value (ruling item 3),
# with the canonical FI parse's node kind that carries it. A body identifier on
# any other element has no value node.
CARRIED_ELEMENT_ID_KINDS: dict[str, IRNodeKind] = {
    "section": IRNodeKind.SECTION,
    "subsection": IRNodeKind.SUBSECTION,
    "intro": IRNodeKind.INTRO,
    "paragraph": IRNodeKind.PARAGRAPH,
}


class LegalStateProfileFamily(StrEnum):
    """Closed source-structure families the legal-state profile disposes of."""

    # An admitted documentary element family (ruling items 2 and 3): any
    # occurrence of preface or preamble, the closed identification /
    # publication / references / Finlex-proprietary families of metadata, and
    # the closed preliminary-work and signature families of conclusions.
    DOCUMENTARY_COMPARTMENT = "documentary_compartment"
    # ``class``/``style``/``finlex:outline`` on a value-compartment element.
    PRESENTATIONAL_ATTRIBUTE = "presentational_attribute"
    # Element frames of value compartments whose legal content their own
    # rows carry: the body container, its transparent provisions wrapper
    # (with its ``name`` discriminator the legal placement reads) and the
    # title element, whose text is the received work title.
    VALUE_FRAME = "value_frame"


@dataclass(frozen=True, slots=True)
class LegalStateProfileDisposition:
    """One source-structure disposition under the Finnish legal-state profile.

    The premise names the owner ruling. The disposition is recomputed from the
    original syntax at every receiving boundary; it is never a caller flag.
    """

    family: LegalStateProfileFamily
    compartment: OriginalSourceCompartment
    rule_id: str = FI_LEGAL_STATE_PROFILE_RULE_ID
    premise: str = FI_LEGAL_STATE_PROFILE_PREMISE


def legal_state_profile_species_holds(value: object) -> TypeIs[LegalStateProfileDisposition]:
    try:
        return (type(value) is LegalStateProfileDisposition
                and any(value.family is item for item in LegalStateProfileFamily)
                and any(value.compartment is item for item in OriginalSourceCompartment)
                and type(value.rule_id) is str and value.rule_id == FI_LEGAL_STATE_PROFILE_RULE_ID
                and type(value.premise) is str and value.premise == FI_LEGAL_STATE_PROFILE_PREMISE)
    except AttributeError:
        return False


_PROFILE_TERMINAL = {
    LegalStateProfileFamily.DOCUMENTARY_COMPARTMENT: OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE,
    LegalStateProfileFamily.PRESENTATIONAL_ATTRIBUTE: OriginalSourceDispositionKind.PROJECTION_EVIDENCE,
    LegalStateProfileFamily.VALUE_FRAME: OriginalSourceDispositionKind.SOURCE_REPRESENTATION,
}


@dataclass(frozen=True, slots=True)
class OriginalSourceDisposition:
    source_locator: str | None
    declared_language: str | None
    source_digest: str | None
    revision_id: str | None
    unit_id: str | PackageSyntaxUnitCoordinate | None
    channel: str
    terminal: OriginalSourceDispositionKind
    construction_ref: (str | DocumentaryEvidence | DeclaredOriginalManifestation | ParallelOriginalExpression
                       | PackagePdfPageAccount | LegalStateProfileDisposition | None)


class OriginalSourceScopeProfile(StrEnum):
    """The one current profile for each capture species, derived from it."""

    DOCUMENTARY_V6 = "fi.original_source_scope.documentary.v6"
    PACKAGED_V4 = "fi.original_source_scope.packaged.v4"


class SourceRegimeProductKind(StrEnum):
    """Closed vocabulary for the one exactly qualified source product."""

    FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED = "finnish_original_expression_as_published"


@dataclass(frozen=True, slots=True)
class ParallelOriginalExpression:
    """Swedish XML expression of the same work as the Finnish original.

    Recomputed from that member's FRBR work and expression identities and
    its ``FRBRlanguage``. The carrier does not admit Swedish legal text,
    a translation equivalence, or a multilingual product.
    """

    work_id: str
    expression_language: str

    def __post_init__(self) -> None:
        if type(self.work_id) is not str or "/" not in self.work_id or self.expression_language != "swe":
            raise TypeError("parallel expression requires the work id and the Swedish expression")


def parallel_original_expression_species_holds(value: object) -> TypeIs[ParallelOriginalExpression]:
    if type(value) is not ParallelOriginalExpression:
        return False
    try:
        ParallelOriginalExpression(value.work_id, value.expression_language)
        return True
    except (AttributeError, TypeError, ValueError):
        return False


_PARALLEL_EXPRESSION_IDENTITIES = (
    ("FRBRWork", "FRBRthis"),
    ("FRBRWork", "FRBRuri"),
    ("FRBRWork", "FRBRalias"),
    ("FRBRExpression", "FRBRthis"),
    ("FRBRExpression", "FRBRuri"),
    ("FRBRExpression", "FRBRalias"),
)


def _parallel_swedish_expression(
    *,
    work_id: str,
    language: str | None,
    role: DeclaredOriginalManifestation | None,
    units: dict[str, FinlandFrozenSyntaxUnit] | None,
) -> ParallelOriginalExpression | None:
    """Same-work Swedish expression from the member's own FRBR declaration.

    The XML manifestation role selects the expression carrier. The work and
    expression identities must be the canonical ones for this work and
    ``swe``, once each, and ``FRBRExpression/FRBRlanguage`` must be ``swe``.
    A ZIP name, the Finnish product, and the Swedish PDF do not decide it.
    """
    if (language != "swe" or units is None or not manifestation_species_holds(role)
            or role.format != "xml" or role.component_target is not None):
        return None
    parents = _syntax_parents(units)
    based_units = {
        unit.unit_id for unit in units.values()
        if any(name == "{http://www.w3.org/XML/1998/namespace}base" for name, _value in unit.attributes)
    }
    identities: list[tuple[str, str]] = []
    language_count = 0
    for unit in units.values():
        parent = parents.get(unit.unit_id)
        if (unit.namespace_uri == AKN_NS and unit.local_name == "FRBRlanguage"
                and parent is not None and parent.namespace_uri == AKN_NS
                and parent.local_name == "FRBRExpression"
                and dict(unit.attributes) == {"language": "swe"}):
            language_count += 1
        base_free = True if not based_units else not any(
            unit.unit_id.rsplit("/", depth)[0] in based_units
            for depth in range(unit.unit_id.count("/"))
        )
        identity = original_frbr_identity_value(
            unit, parent, work_id=work_id, language="swe", base_free_unit=base_free,
        )
        if identity is not None:
            identities.append(identity)
    counts = Counter(identities)
    if language_count != 1 or any(counts[item] != 1 for item in _PARALLEL_EXPRESSION_IDENTITIES):
        return None
    return ParallelOriginalExpression(work_id, "swe")


@dataclass(frozen=True, slots=True)
class OriginalSourceScopeRequest:
    """Original operands plus the product the caller declares it is claiming.

    ``claimed_product`` is a scope declaration, never a fact about law and
    never derived from the capture. ``None`` claims the whole captured source
    (every expression and manifestation). A declared product is honoured only
    when the exact-source regime for that product holds; the members outside
    it are then retained as outside the claimed product, not as legally
    irrelevant, and the scoped account never reaches the whole-work consumer.
    """

    original: FinlandEnactmentGenesisRequest
    capture: CapturedOriginalPopulation | CapturedOriginalPackagePopulation | None
    claimed_product: SourceRegimeProductKind | None = None
    profile: OriginalSourceScopeProfile = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile", _profile_for_capture(self.capture))


def _profile_for_capture(capture: object) -> OriginalSourceScopeProfile:
    return (OriginalSourceScopeProfile.PACKAGED_V4
            if type(capture) is CapturedOriginalPackagePopulation
            else OriginalSourceScopeProfile.DOCUMENTARY_V6)


@dataclass(frozen=True, slots=True)
class OriginalSourceScopeComputation:
    absence: CapturedOriginalAbsenceAssessment | None
    source_dispositions: tuple[OriginalSourceDisposition, ...]
    blockers: tuple[OriginalSourceScopeBlocker, ...]
    qualified_regime: QualifiedFinnishOriginalRegime | None = None


class OriginalSourceScopeViolation(StrEnum):
    ORIGINAL_SUBJECT = "original_source_scope_subject_mismatch"
    BODY_CONTRIBUTION = "original_source_scope_body_refused"
    SOURCE_ACCOUNT = "original_source_scope_account_mismatch"


class _DocumentarySourceMismatch(ValueError):
    """Internal receiving disagreement, emitted as the existing scope finding."""


# Reusable construction for the Finnish original expression as published
# (root AGENTS.md §2.6c). Sufficiency is the selected Finnish main XML
# equalling the owned bytes, with that expression's FRBR context and the
# manifestation roles resolved from component references, not from a fixed
# ZIP-name set. Other physical members keep one terminal each. No work id
# and no member digest is pinned. A materially different enactment is
# admitted by the same operands.
#
# The four correction fields below are the shared as-published product witness
# this carrier already documents. One publisher corrections-listing response
# was retained on 2026-11-05 (URL, fetch date, SHA256, and the filtered ledger
# base). That listing was observed once. It is not a per-work correction
# search: copying the four fields onto a qualified work does not record that
# the work was searched, and it establishes neither correction absence nor
# legal effect. The sample is not a complete correction population.
# The Finnish PDF named by the same-read wrapper manifestation is recorded
# as a non-operative alternative representation. The Swedish XML member
# whose FRBR work and expression match this work is a parallel expression.
# Neither role is legal effect, XML/PDF interchange, or Swedish legal text.
# The parallel expression's canonical FRBR identities and lifecycle date
# labels are documentary evidence on that member, with no Finnish revision.
# Its other text stays unqualified at the whole-source receiver. Opaque PDF
# text stays unqualified. The regime carrier itself still does not authorize
# a checked origin.
#
# The qualification is the checked admission proposition, not a portable
# permit. Only the package route can admit it; the package-less census route
# refuses unconditionally.
_SOURCE_REGIME_CORRECTION_COLLECTION_URL = "https://www.finlex.fi/fi/lainsaadanto/oikaisut"
_SOURCE_REGIME_CORRECTION_FETCH_UTC = "2026-11-05"
_SOURCE_REGIME_CORRECTION_LISTING_DIGEST = (
    "f5598ec636587c20bdb3487df863e57bd333408c4c1de2f813907f7d609833bb"
)
_SOURCE_REGIME_CORRECTION_LEDGER_BASE = (
    "1cd528331a528c6f2ed6a9f137091842246a62cc"
)
_ORIGINAL_PACKAGE_READ_LANGUAGES = ("fin", "swe")


@dataclass(frozen=True, slots=True)
class QualifiedFinnishOriginalRegime:
    """Checked admission proposition for one Finnish-expression product.

    Carried on the scope computation and echoed by the whole-work receiver so
    the receiving subject states what was qualified: the Finnish original
    expression as published for one work/revision/horizon. The correction
    fields are the shared as-published listing witness, not a search of this
    work. The carrier never authorizes Swedish legal text, PDF legal content,
    full-work admission, legal effect, or a checked origin. The scope
    computation records the Finnish PDF role and the Swedish expression
    relationship separately.
    """

    work_id: str
    product: SourceRegimeProductKind
    source_horizon: BaseSourceHorizon
    revision_id: str
    fin_main_xml_digest: str
    correction_collection_url: str
    correction_collection_fetch_utc: str
    correction_collection_digest: str
    correction_ledger_base: str


def _alternative_pdf_manifestation(
    *,
    language: str | None,
    coordinate: PackageMemberCoordinate,
    roles: Mapping[PackageMemberCoordinate, DeclaredOriginalManifestation],
    contexts: tuple[tuple[PackageMemberCoordinate, str | None, str | None], ...],
    selected: Mapping[PackageMemberCoordinate, str],
    accounted_pdf_members: frozenset[PackageMemberCoordinate],
) -> DeclaredOriginalManifestation | None:
    """Finnish PDF named by the same read's checked manifestation.

    The ZIP name is not the predicate. The wrapper's admitted manifestation
    must point at this member, the selected Finnish XML must be on that same
    read, and the PDF must already have an unqualified page account. A
    broken component reference or a PDF with no page account is not this
    role. The Swedish PDF is a separate manifestation of the parallel
    expression.
    """
    if language != "fin" or coordinate in selected or coordinate not in accounted_pdf_members:
        return None
    if not any(item.read_index == coordinate.read_index for item in selected):
        return None
    owners = [
        item for item in contexts
        if item[1] == "fin" and item[2] is None and item[0].read_index == coordinate.read_index
        and item[0] in roles and roles[item[0]].format == "pdf"
        and roles[item[0]].component_target == coordinate
    ]
    if len(owners) != 1:
        return None
    selected_xml = [
        item for item in contexts
        if item[0] in selected and item[1] == "fin" and item[0].read_index == coordinate.read_index
        and item[0] in roles and roles[item[0]].format == "xml"
    ]
    if len(selected_xml) != 1:
        return None
    return roles[owners[0][0]]


def _alternative_pdf_of_parallel_expression(
    *,
    work_id: str,
    language: str | None,
    coordinate: PackageMemberCoordinate,
    roles: Mapping[PackageMemberCoordinate, DeclaredOriginalManifestation],
    contexts: tuple[tuple[PackageMemberCoordinate, str | None, str | None], ...],
    units_by_coordinate: Mapping[PackageMemberCoordinate, dict[str, FinlandFrozenSyntaxUnit] | None],
    accounted_pdf_members: frozenset[PackageMemberCoordinate],
) -> DeclaredOriginalManifestation | None:
    """Swedish PDF named by the parallel expression's checked manifestation.

    The expression predicate is the Swedish XML member's own FRBR identity.
    The wrapper manifestation on that same read must point at this PDF, and
    the PDF must already have an unqualified page account. The role is not
    Swedish legal text and does not make the PDF interchangeable with either
    XML expression.
    """
    if language != "swe" or coordinate not in accounted_pdf_members:
        return None
    owners = [
        item for item in contexts
        if item[1] == "swe" and item[2] is None and item[0].read_index == coordinate.read_index
        and item[0] in roles and roles[item[0]].format == "pdf"
        and roles[item[0]].component_target == coordinate
    ]
    if len(owners) != 1:
        return None
    expressions = [
        item for item in contexts
        if item[2] is None and item[0].read_index == coordinate.read_index
        and _parallel_swedish_expression(
            work_id=work_id, language=item[1], role=roles.get(item[0]),
            units=units_by_coordinate.get(item[0]),
        ) is not None
    ]
    if len(expressions) != 1:
        return None
    return roles[owners[0][0]]


def _original_package_locators(work_id: str) -> tuple[str, str] | None:
    """The package owner's two locators, or None when the work id is not a key."""
    try:
        return (original_package_url(work_id, "fin"), original_package_url(work_id, "swe"))
    except (TypeError, ValueError):
        return None


def _finnish_original_expression_regime_holds(
    *,
    work_id: object,
    source_horizon: object,
    profile: object,
    capture_work_id: object,
    assessment_work_id: object,
    obligations_empty: object,
    read_locators: object,
    read_produced: object,
    member_keys: object,
    member_clean: object,
    fin_main_digest: object,
    fin_revision_id: object,
    owned_digest: object,
) -> bool:
    """Decide the packaged Finnish-expression adequacy premise.

    Every operand is recomputed from the original request, capture, and
    package absence assessment. Request, capture, and assessment must name
    the same non-empty work. The two produced reads must be that work's
    package locators, Finnish then Swedish. Every physical member must be
    clean, and the owned digest must equal exactly one Finnish-read member.
    Names are not roles and are not a closed six-member set. A contradictory
    work label with unchanged bytes still fails closed. Only the package
    route may admit. Any type surprise, digest disagreement, unbound Finnish
    member or revision, or non-original horizon fails closed.
    """
    if type(work_id) is not str or not work_id:
        return False
    if capture_work_id != work_id or assessment_work_id != work_id:
        return False
    if source_horizon is not BaseSourceHorizon.ORIGINAL_ENACTMENT:
        return False
    if profile is not OriginalSourceScopeProfile.PACKAGED_V4:
        return False
    if obligations_empty is not True:
        return False
    locators = _original_package_locators(work_id)
    if locators is None or type(read_locators) is not tuple or read_locators != locators:
        return False
    if type(read_produced) is not tuple or read_produced != (True, True):
        return False
    if type(member_keys) is not tuple or not member_keys:
        return False
    if type(member_clean) is not tuple or member_clean != (True,) * len(member_keys):
        return False
    observed: dict[tuple[int, str], str] = {}
    for key in member_keys:
        if type(key) is not tuple or len(key) != 5:
            return False
        index, locator, language, name, digest = key[0], key[1], key[2], key[3], key[4]
        if (type(index) is not int or index not in (0, 1)
                or type(locator) is not str or type(language) is not str
                or type(name) is not str or type(digest) is not str or not digest):
            return False
        if language != _ORIGINAL_PACKAGE_READ_LANGUAGES[index] or locator != locators[index]:
            return False
        if (index, name) in observed:
            return False
        observed[(index, name)] = digest
    if (type(fin_main_digest) is not str or type(owned_digest) is not str
            or fin_main_digest != owned_digest):
        return False
    finnish_owned = [
        name for (index, name), digest in observed.items()
        if index == 0 and digest == fin_main_digest
    ]
    if len(finnish_owned) != 1:
        return False
    if type(fin_revision_id) is not str or not fin_revision_id:
        return False
    return True


# Presentational attribute VALUES of a value compartment, closed. A ``class``
# is presentational only when every space-separated token is a CALS table
# ruling token on its table element (2023/127 carries ``frame-all`` on
# ``table`` and ``colsep-1 rowsep-1`` on ``td``). The provisions wrapper's
# ``finlex:outline`` is presentational only as the witnessed publisher caption
# of each expression. Every other value stays unqualified: ``class="omission"``
# marks omitted text and ``class="corrigendum"`` marks rectified text, which
# the as-published product must not drop, and no ``style`` value is witnessed.
_CALS_FRAME_TOKENS = frozenset({"frame-all", "frame-bottom", "frame-none", "frame-sides", "frame-top", "frame-topbot"})
_CALS_SEPARATOR_TOKENS = frozenset({"colsep-0", "colsep-1", "rowsep-0", "rowsep-1"})
_PRESENTATIONAL_CLASS_TOKENS: Mapping[str, frozenset[str]] = MappingProxyType({
    "table": _CALS_FRAME_TOKENS | _CALS_SEPARATOR_TOKENS,
    "tr": _CALS_SEPARATOR_TOKENS,
    "td": _CALS_SEPARATOR_TOKENS,
    "th": _CALS_SEPARATOR_TOKENS,
})
_PROVISIONS_WRAPPER_OUTLINES = frozenset({"Säädöksen teksti", "Förordningens text"})


@dataclass(frozen=True, slots=True)
class _LegalStateProfileIndex:
    """Boundary-local compartment reading of one selected expression."""

    compartments: dict[str, OriginalSourceCompartment]
    # docTitle occurrences: the title is legal-state value, never documentary.
    title_units: frozenset[str]
    # The body element and its transparent provisions wrapper.
    frame_units: frozenset[str]
    wrapper_units: frozenset[str]
    # Nearest enclosing (or own) AKN section eId of each element.
    section_eids: dict[str, str]


_EMPTY_PROFILE_INDEX = _LegalStateProfileIndex({}, frozenset(), frozenset(), frozenset(), {})


# Closed documentary element families of metadata. Temporal data, lifecycle,
# analysis and every other metadata family can carry legal time or status:
# they receive no documentary disposition and stay unqualified. References
# admit only the witnessed ``TLC*`` ontology leaves. ``hasAttachment`` and
# ``attachmentOf`` name an attachment the absence proof would otherwise
# contradict, and ``activeRef``/``passiveRef``/``original`` name modification
# or source relations with no construction here: each stays unqualified, so
# the origin is withheld rather than asserting attachments absent.
_META_IDENTIFICATION_PREFIX = "FRBR"
_META_REFERENCE_PREFIX = "TLC"
_META_PROPRIETARY_NAMES = frozenset({"typeStatute", "categoryStatute", "documentYear"})
# Closed documentary element families of conclusions: preliminary-work
# references and signatures (signing place/date, role, person).
_CONCLUSIONS_PART_NAMES = frozenset({"preliminaryWork", "signatures"})
_CONCLUSIONS_PART_ATTRS = frozenset({WRAPPER_NAME_ATTR_EXPANDED, WRAPPER_OUTLINE_ATTR_EXPANDED})


def _akn(unit: FinlandFrozenSyntaxUnit, *names: str) -> bool:
    return (unit.kind is FrozenSyntaxUnitKind.ELEMENT and unit.namespace_uri == AKN_NS
            and unit.local_name in names)


def _elements(unit: FinlandFrozenSyntaxUnit) -> tuple[FinlandFrozenSyntaxUnit, ...]:
    return tuple(child for child in unit.children if child.kind is FrozenSyntaxUnitKind.ELEMENT)


def _attrs_within(unit: FinlandFrozenSyntaxUnit, allowed: frozenset[str]) -> bool:
    return all(name in allowed for name, _value in unit.attributes)


def _leaf_family(
    parent: FinlandFrozenSyntaxUnit, holds: Callable[[FinlandFrozenSyntaxUnit], bool],
) -> tuple[FinlandFrozenSyntaxUnit, ...]:
    """``parent`` and its element children, each an admitted childless leaf, else ()."""
    children = _elements(parent)
    if not all(holds(child) and not _elements(child) for child in children):
        return ()
    return (parent, *children)


def _akn_prefixed(unit: FinlandFrozenSyntaxUnit, prefix: str) -> bool:
    return (unit.kind is FrozenSyntaxUnitKind.ELEMENT and unit.namespace_uri == AKN_NS
            and unit.local_name.startswith(prefix))


def _admitted_meta_family(unit: FinlandFrozenSyntaxUnit) -> tuple[FinlandFrozenSyntaxUnit, ...]:
    """The admitted element occurrences of one metadata child, whole, else ()."""
    if _akn(unit, "identification"):
        admitted: list[FinlandFrozenSyntaxUnit] = [unit]
        for frbr in _elements(unit):
            family = _leaf_family(frbr, lambda child: _akn_prefixed(child, _META_IDENTIFICATION_PREFIX))
            if not _akn_prefixed(frbr, _META_IDENTIFICATION_PREFIX) or not family:
                return ()
            admitted.extend(family)
        return tuple(admitted)
    if _akn(unit, "references"):
        return _leaf_family(unit, lambda child: _akn_prefixed(child, _META_REFERENCE_PREFIX))
    if _akn(unit, "publication"):
        return _leaf_family(unit, lambda _child: False)
    if _akn(unit, "proprietary"):
        return _leaf_family(unit, lambda child: child.kind is FrozenSyntaxUnitKind.ELEMENT
                            and child.namespace_uri == FINLEX_NS and child.local_name in _META_PROPRIETARY_NAMES)
    return ()


def _admitted_conclusions_part(part: FinlandFrozenSyntaxUnit) -> tuple[FinlandFrozenSyntaxUnit, ...]:
    """One preliminary-work or signatures part, whole, else ().

    ``hcontainer`` > ``content`` > ``p``; a preliminary-work ``p`` may hold
    ``ref href`` leaves, a signatures ``p`` may hold ``signature`` >
    ``role``/``person`` (``refersTo``) leaves.
    """
    name = dict(part.attributes).get(WRAPPER_NAME_ATTR_EXPANDED)
    if not (_akn(part, "hcontainer") and name in _CONCLUSIONS_PART_NAMES
            and _attrs_within(part, _CONCLUSIONS_PART_ATTRS)):
        return ()

    def leaf(unit: FinlandFrozenSyntaxUnit, local: str, attrs: frozenset[str]) -> bool:
        return _akn(unit, local) and _attrs_within(unit, attrs) and not _elements(unit)

    admitted: list[FinlandFrozenSyntaxUnit] = [part]
    for content in _elements(part):
        if not (_akn(content, "content") and not content.attributes):
            return ()
        admitted.append(content)
        for paragraph in _elements(content):
            if not (_akn(paragraph, "p") and not paragraph.attributes):
                return ()
            admitted.append(paragraph)
            for inline in _elements(paragraph):
                if name == "preliminaryWork":
                    if not leaf(inline, "ref", frozenset({"href"})):
                        return ()
                    admitted.append(inline)
                    continue
                if not (_akn(inline, "signature") and not inline.attributes):
                    return ()
                admitted.append(inline)
                for signatory in _elements(inline):
                    if not (leaf(signatory, "role", frozenset({"refersTo"}))
                            or leaf(signatory, "person", frozenset({"refersTo"}))):
                        return ()
                    admitted.append(signatory)
    return tuple(admitted)


def _admitted_conclusions(container: FinlandFrozenSyntaxUnit) -> tuple[FinlandFrozenSyntaxUnit, ...]:
    """The container and its admitted parts; any other part stays unqualified."""
    return (container, *(unit for part in _elements(container) for unit in _admitted_conclusions_part(part)))


def _legal_state_profile_index(units: dict[str, FinlandFrozenSyntaxUnit]) -> _LegalStateProfileIndex:
    """Read the compartment structure once from the frozen original syntax.

    One AKN ``akomaNtoso`` root with one ``act``; the act's AKN children name
    their compartments. A Finlex ``hcontainer name="conclusions"`` directly in
    the body, carrying only ``name``/``finlex:outline``, is the conclusions
    compartment. Metadata and conclusions are read by element family: only
    their closed documentary families receive the compartment. Any other root
    shape, act child, family or namespace leaves its occurrences without a
    compartment, so they stay unqualified.
    """
    compartments: dict[str, OriginalSourceCompartment] = {}
    titles: set[str] = set()
    frames: set[str] = set()
    wrappers: set[str] = set()
    section_eids: dict[str, str] = {}
    children_of = {child.unit_id for unit in units.values() for child in unit.children}

    def element(unit: FinlandFrozenSyntaxUnit, name: str) -> bool:
        return (unit.kind is FrozenSyntaxUnitKind.ELEMENT
                and unit.namespace_uri == AKN_NS and unit.local_name == name)

    def mark(unit: FinlandFrozenSyntaxUnit, compartment: OriginalSourceCompartment, section: str | None) -> None:
        if element(unit, SECTION_LOCAL_NAME):
            section = dict(unit.attributes).get(SECTION_EID_ATTR, section)
        if unit.kind is FrozenSyntaxUnitKind.ELEMENT:
            compartments[unit.unit_id] = compartment
            if section is not None:
                section_eids[unit.unit_id] = section
            if compartment is OriginalSourceCompartment.PREFACE and element(unit, "docTitle"):
                titles.add(unit.unit_id)
        for child in unit.children:
            mark(child, compartment, section)

    roots = tuple(unit for unit in units.values()
                  if unit.unit_id not in children_of and element(unit, "akomaNtoso"))
    if len(roots) != 1:
        return _EMPTY_PROFILE_INDEX
    root = roots[0]
    acts = tuple(child for child in root.children if element(child, "act"))
    if len(acts) != 1 or any(child.kind is FrozenSyntaxUnitKind.ELEMENT and child is not acts[0]
                             for child in root.children):
        return _EMPTY_PROFILE_INDEX
    act = acts[0]
    compartments[root.unit_id] = OriginalSourceCompartment.DOCUMENT_FRAME
    compartments[act.unit_id] = OriginalSourceCompartment.DOCUMENT_FRAME
    by_name = {
        "preface": OriginalSourceCompartment.PREFACE,
        "preamble": OriginalSourceCompartment.PREAMBLE,
        "attachments": OriginalSourceCompartment.ATTACHMENTS,
    }
    def admit(admitted: tuple[FinlandFrozenSyntaxUnit, ...], compartment: OriginalSourceCompartment) -> None:
        for unit in admitted:
            compartments[unit.unit_id] = compartment

    for child in act.children:
        if child.kind is not FrozenSyntaxUnitKind.ELEMENT or child.namespace_uri != AKN_NS:
            continue
        if child.local_name == "meta":
            compartments[child.unit_id] = OriginalSourceCompartment.METADATA
            for family in _elements(child):
                admit(_admitted_meta_family(family), OriginalSourceCompartment.METADATA)
        elif child.local_name == "conclusions":
            admit(_admitted_conclusions(child), OriginalSourceCompartment.CONCLUSIONS)
        elif child.local_name in by_name:
            mark(child, by_name[child.local_name], None)
        elif child.local_name == "body":
            compartments[child.unit_id] = OriginalSourceCompartment.BODY
            frames.add(child.unit_id)
            for part in child.children:
                attrs = dict(part.attributes)
                if (element(part, "hcontainer") and attrs.get(WRAPPER_NAME_ATTR_EXPANDED) == "conclusions"
                        and set(attrs) <= {WRAPPER_NAME_ATTR_EXPANDED, WRAPPER_OUTLINE_ATTR_EXPANDED}):
                    admit(_admitted_conclusions(part), OriginalSourceCompartment.CONCLUSIONS)
                    continue
                if (element(part, "hcontainer")
                        and attrs.get(WRAPPER_NAME_ATTR_EXPANDED) == PROVISIONS_WRAPPER_NAME_ATTR
                        and set(attrs) <= ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES):
                    frames.add(part.unit_id)
                    wrappers.add(part.unit_id)
                mark(part, OriginalSourceCompartment.BODY, None)
    return _LegalStateProfileIndex(compartments, frozenset(titles), frozenset(frames),
                                   frozenset(wrappers), section_eids)


def _documentary_compartment(index: _LegalStateProfileIndex | None, unit_id: str) -> OriginalSourceCompartment | None:
    """The unit's documentary compartment, never for a title occurrence."""
    if index is None or unit_id in index.title_units:
        return None
    compartment = index.compartments.get(unit_id)
    return compartment if compartment in _DOCUMENTARY_COMPARTMENTS else None


def _presentational_attribute_value(
    index: _LegalStateProfileIndex, unit: FinlandFrozenSyntaxUnit, name: str,
) -> bool:
    """The attribute's value is in the closed presentational value set."""
    if unit.namespace_uri != AKN_NS:
        return False
    values = [value for attribute, value in unit.attributes if attribute == name]
    if len(values) != 1:
        return False
    value = values[0]
    if name == "class":
        tokens = value.split()
        allowed = _PRESENTATIONAL_CLASS_TOKENS.get(unit.local_name, frozenset())
        return bool(tokens) and all(token in allowed for token in tokens)
    if name == WRAPPER_OUTLINE_ATTR_EXPANDED:
        return unit.unit_id in index.wrapper_units and value in _PROVISIONS_WRAPPER_OUTLINES
    return False


# IR kinds the checked-base close sees, for the element names
# ``_PRESENTATIONAL_CLASS_TOKENS`` already keys. Not a token list.
_IR_CLASS_ELEMENT_LOCAL_NAME: Mapping[IRNodeKind, str] = MappingProxyType({
    IRNodeKind.TABLE: "table",
    IRNodeKind.ROW: "tr",
    IRNodeKind.CELL: "td",
    IRNodeKind.HEADER_CELL: "th",
})


def presentational_ir_class(kind: IRNodeKind, value: str) -> bool:
    """Whether ``_presentational_attribute_value`` already admits this class.

    The local name is the element that IR kind parses as. Unknown kinds and
    unknown tokens refuse. This adds no class token.
    """

    if type(kind) is not IRNodeKind or type(value) is not str:
        return False
    local_name = _IR_CLASS_ELEMENT_LOCAL_NAME.get(kind)
    if local_name is None:
        return False
    unit = FinlandFrozenSyntaxUnit(
        unit_id="checked-base-class",
        kind=FrozenSyntaxUnitKind.ELEMENT,
        namespace_uri=AKN_NS,
        local_name=local_name,
        attributes=(("class", value),),
        text=None,
        tail=None,
        children=(),
        source_path="",
        document_order_index=0,
    )
    return _presentational_attribute_value(_EMPTY_PROFILE_INDEX, unit, "class")


def _attribute_profile_disposition(
    index: _LegalStateProfileIndex | None, unit: FinlandFrozenSyntaxUnit, name: str,
) -> LegalStateProfileDisposition | None:
    """Documentary, presentational or body-frame attribute, else None.

    Meaning-bearing attributes (dates, identifiers, temporal restrictions,
    references) of value compartments receive nothing here: they stay in the
    value and must be carried by their own construction or stay unqualified.
    """
    if index is None:
        return None
    documentary = _documentary_compartment(index, unit.unit_id)
    if documentary is not None:
        return LegalStateProfileDisposition(LegalStateProfileFamily.DOCUMENTARY_COMPARTMENT, documentary)
    compartment = index.compartments.get(unit.unit_id)
    if compartment is not OriginalSourceCompartment.BODY and compartment is not OriginalSourceCompartment.ATTACHMENTS:
        return None
    if _presentational_attribute_value(index, unit, name):
        return LegalStateProfileDisposition(LegalStateProfileFamily.PRESENTATIONAL_ATTRIBUTE, compartment)
    if unit.unit_id in index.wrapper_units and name == WRAPPER_NAME_ATTR_EXPANDED:
        return LegalStateProfileDisposition(LegalStateProfileFamily.VALUE_FRAME, compartment)
    return None


def _structure_disposition(
    index: _LegalStateProfileIndex | None,
    unit: FinlandFrozenSyntaxUnit,
    legal_sections: dict[tuple[str, str], str],
    *,
    locator: str | None,
    language: str | None,
    digest: str | None,
    revision_id: str | None,
    coordinate: str | PackageSyntaxUnitCoordinate,
) -> OriginalSourceDisposition:
    """One element occurrence of the selected expression, else retained.

    A documentary-compartment element is documentary evidence; a value frame
    is source representation; an element inside a section the programme
    admitted is that section's legal contribution. Everything else, including
    attachment content and body elements outside admitted sections, keeps the
    unqualified terminal.
    """
    terminal = OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
    evidence: str | LegalStateProfileDisposition | None = None
    if index is not None and revision_id is not None:
        compartment = index.compartments.get(unit.unit_id)
        documentary = _documentary_compartment(index, unit.unit_id)
        section = index.section_eids.get(unit.unit_id)
        if documentary is not None:
            terminal = OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
            evidence = LegalStateProfileDisposition(LegalStateProfileFamily.DOCUMENTARY_COMPARTMENT, documentary)
        elif compartment is not None and (unit.unit_id in index.frame_units or unit.unit_id in index.title_units):
            terminal = OriginalSourceDispositionKind.SOURCE_REPRESENTATION
            evidence = LegalStateProfileDisposition(LegalStateProfileFamily.VALUE_FRAME, compartment)
        elif (compartment is OriginalSourceCompartment.BODY and section is not None
                and (revision_id, section) in legal_sections):
            terminal = OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
            evidence = legal_sections[(revision_id, section)]
    return OriginalSourceDisposition(locator, language, digest, revision_id, coordinate, "structure", terminal, evidence)


def selected_body_sections(syntax: FinlandFrozenSourceSyntax) -> tuple[FinlandFrozenSyntaxUnit, ...] | None:
    """Every AKN section of the expression's body compartment, in document order.

    None when the compartment structure is unreadable or a body section has
    no declared eId: the body population is then not exactly enumerable.
    """
    units = index_syntax_units(syntax)
    index = _legal_state_profile_index(units)
    if not index.compartments:
        return None
    sections: list[FinlandFrozenSyntaxUnit] = []
    for unit in sorted(units.values(), key=lambda item: item.document_order_index):
        if (unit.kind is FrozenSyntaxUnitKind.ELEMENT and unit.namespace_uri == AKN_NS
                and unit.local_name == SECTION_LOCAL_NAME
                and index.compartments.get(unit.unit_id) is OriginalSourceCompartment.BODY):
            eid = dict(unit.attributes).get(SECTION_EID_ATTR)
            if type(eid) is not str or not eid:
                return None
            sections.append(unit)
    return tuple(sections)


def selected_body_section_eids(syntax: FinlandFrozenSourceSyntax) -> tuple[str, ...] | None:
    sections = selected_body_sections(syntax)
    return None if sections is None else tuple(dict(unit.attributes)[SECTION_EID_ATTR] for unit in sections)


_DOCUMENTARY_EVIDENCE_DOMAIN = "lawvm.fi.original_source_scope.documentary_compartment_evidence.v1"


def documentary_compartment_evidence(syntax: FinlandFrozenSourceSyntax) -> tuple[DocumentaryCompartmentEvidence, ...]:
    """One source root per present preface/preamble/conclusions compartment.

    The root binds the exact frozen syntax and that compartment's element
    occurrences, in document order. It is evidence outside the value.
    """
    units = index_syntax_units(syntax)
    index = _legal_state_profile_index(units)
    ordered = sorted(units.values(), key=lambda item: item.document_order_index)
    out: list[DocumentaryCompartmentEvidence] = []
    for kind in DocumentaryCompartmentKind:
        compartment = OriginalSourceCompartment(kind.value)
        members = [unit.unit_id for unit in ordered if index.compartments.get(unit.unit_id) is compartment]
        if members:
            out.append(DocumentaryCompartmentEvidence(kind=kind, source_root=leaf_hash(
                _DOCUMENTARY_EVIDENCE_DOMAIN,
                {"syntax_root": syntax.syntax_root, "compartment": kind.value, "units": members},
            )))
    return tuple(out)


def _source_scope_from_original(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
    *,
    _documentary_receiving: tuple[OriginalSourceDisposition, ...] | None = None,
    _coverage_atoms: tuple[object, ...] | None = None,
) -> OriginalSourceScopeComputation:
    """Propose total source rows, keeping every currently missing legal premise.

    The capture species chooses the profile. In receiving mode candidate
    values are checked directly against original slots; no documentary
    proposer is invoked to build an expected value. The legal-state profile
    dispositions of the selected expression are recomputed from its syntax.
    """
    original = request.original
    if request.profile is not _profile_for_capture(request.capture):
        raise TypeError("source-scope request requires its capture's profile")
    claimed = request.claimed_product
    if claimed is not None and (
        not any(claimed is member for member in SourceRegimeProductKind)
        or type(request.capture) is not CapturedOriginalPackagePopulation
        or request.profile is not OriginalSourceScopeProfile.PACKAGED_V4
    ):
        raise TypeError("a claimed product requires the exact package V4 route")
    # Receiving values are proposals only. Exact source row identity is still
    # rebuilt from every original read, with multiplicity checked below.
    submitted_documentary = {} if _documentary_receiving is None else {
        (row.source_locator, row.declared_language, row.source_digest,
         row.revision_id, row.unit_id, row.channel): row.construction_ref
        for row in _documentary_receiving
        if row.terminal is OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
        or (row.terminal is OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
            and type(row.construction_ref) is WorkTitleEvidence)
    }
    blockers: list[OriginalSourceScopeBlocker] = []
    if original.source_horizon is not BaseSourceHorizon.ORIGINAL_ENACTMENT:
        blockers.append(OriginalSourceScopeBlocker.SOURCE_HORIZON_UNRESOLVED)
    rows: list[OriginalSourceDisposition] = []
    owned = original.exact_source_topology.request.owned_byte_rows
    absence = None
    qualified_regime: QualifiedFinnishOriginalRegime | None = None
    package_contexts = ()
    contexts: tuple[tuple[CapturedReadCompartmentAssessment, dict[str, FinlandFrozenSyntaxUnit] | None], ...] = ()
    compartment_absence_unproved = False
    # Set only once the declared product's exact-source regime has held for
    # this attempt; until then every member is judged as a whole-source member.
    outside_ref: str | None = None
    if request.capture is None:
        blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_UNAVAILABLE)
    else:
        if len(owned) != 1:
            blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_CONTRADICTED)
        if isinstance(request.capture, CapturedOriginalPackagePopulation):
            if request.profile is not OriginalSourceScopeProfile.PACKAGED_V4:
                raise TypeError("package capture requires its package profile")
            absence, package_contexts = assess_package_original_absence(request.capture, work_id=original.work_id)
        else:
            if request.profile is not OriginalSourceScopeProfile.DOCUMENTARY_V6:
                raise TypeError("census capture requires its documentary profile")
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
            compartment_absence_unproved = True
    account = None if composition.fpcp is None else composition.fpcp.account
    coverage_atoms = _coverage_atoms if _coverage_atoms is not None else (
        () if account is None else account.coverage_atoms
    )
    atom_by_slot = {
        (atom.revision_id, atom.unit_id, str(atom.channel)): atom
        for atom in coverage_atoms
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
        parallel_expression: bool = False,
        component_declaration: DeclaredOriginalManifestation | None = None,
    ) -> None:
        # The all-read freezer/index belongs to this immutable computation.
        # No submitted context or second parse participates in this projection.
        # Private scratch, computed only from this boundary's admitted units.
        source_parents = (
            _syntax_parents(units)
            if revision_id is not None
            or (declared_xml and request.profile is OriginalSourceScopeProfile.PACKAGED_V4)
            else None
        )
        declared_fields = (
            _declared_documentary_field_slots(units, source_parents, work_id=original.work_id)
            if (request.profile is OriginalSourceScopeProfile.PACKAGED_V4
                and declared_xml and language is not None and source_parents is not None)
            else {}
        )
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
        # The legal-state profile reads only the selected expression: other
        # expressions and ancillary XML keep their whole-source rows.
        profile = None if revision_id is None else _legal_state_profile_index(units)
        for current in sorted(units.values(), key=lambda unit: unit.document_order_index):
            coordinate = current.unit_id if member is None else PackageSyntaxUnitCoordinate(member, current.unit_id)
            if outside_ref is not None and revision_id is None:
                rows.append(OriginalSourceDisposition(
                    locator, language, digest, revision_id, coordinate, "structure",
                    OriginalSourceDispositionKind.OUTSIDE_CLAIMED_PRODUCT, outside_ref,
                ))
            else:
                rows.append(_structure_disposition(
                    profile, current, legal_sections,
                    locator=locator, language=language, digest=digest, revision_id=revision_id,
                    coordinate=coordinate,
                ))
            if (revision_id is not None
                    and rows[-1].terminal is OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED):
                blockers.append(OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED)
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
                    elif atom is not None and revision_id is not None:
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
                    if (
                        documentary is None
                        and revision_id is not None
                        and channel is CoverageChannel.ELEMENT_TEXT
                    ):
                        # Reusable documentary slots (printed identity and
                        # signing issuance) are not source-formula atoms, so
                        # they must be offered independently of the atom
                        # branch. The proposer returns None for every other
                        # shape.
                        document_section_eid = (
                            None if atom is None else atom.section_eid
                        )
                        if _documentary_receiving is None:
                            documentary = propose_documentary_evidence_in_units(
                                units,
                                unit_id=current.unit_id,
                                section_eid=document_section_eid,
                                channel=channel,
                                text=text,
                                work_id=original.work_id,
                                revision_id=revision_id,
                                _source_parents=source_parents,
                            )
                        else:
                            proposed = submitted_documentary.get(
                                (
                                    locator,
                                    language,
                                    digest,
                                    revision_id,
                                    coordinate,
                                    str(channel),
                                )
                            )
                            value = (
                                proposed
                                if documentary_evidence_species_holds(proposed)
                                else None
                            )
                            checked = check_documentary_evidence_in_units(
                                units,
                                value,
                                unit_id=current.unit_id,
                                section_eid=document_section_eid,
                                channel=channel,
                                text=text,
                                work_id=original.work_id,
                                revision_id=revision_id,
                                _source_parents=source_parents,
                            )
                            if checked is DocumentaryCheckResult.MISMATCH:
                                raise _DocumentarySourceMismatch(current.unit_id)
                            if checked is DocumentaryCheckResult.MATCHES:
                                documentary = value
                    if (
                        documentary is None
                        and profile is not None
                        and channel is CoverageChannel.ELEMENT_TEXT
                        and text
                        and not text.isspace()
                        and current.unit_id in profile.title_units
                        and not current.children
                        and current.local_name == "docTitle"
                    ):
                        # The profile already treats the preface title as
                        # legal-state value. This is that leaf, not a pin.
                        documentary = WorkTitleEvidence(text)
                    if documentary is None and profile is not None and source_parents is not None:
                        # Remaining preface, preamble, and conclusions text is
                        # documentary source evidence; a tail belongs to its
                        # parent's context. A finer furniture owner, when it
                        # matches, has already classified the same text.
                        context = current if channel is CoverageChannel.ELEMENT_TEXT else source_parents.get(current.unit_id)
                        compartment = None if context is None else _documentary_compartment(profile, context.unit_id)
                        if compartment in _TEXT_COMPARTMENTS:
                            documentary = LegalStateProfileDisposition(
                                LegalStateProfileFamily.DOCUMENTARY_COMPARTMENT, compartment)
                    if documentary is not None:
                        # The received work title is legal-state value (ruling
                        # item 2); every other typed field stays documentary.
                        terminal = (
                            OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
                            if (type(documentary) is WorkTitleEvidence and profile is not None
                                and channel is CoverageChannel.ELEMENT_TEXT
                                and current.unit_id in profile.title_units)
                            else OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
                        )
                        evidence = documentary
                    elif outside_ref is not None and revision_id is None:
                        terminal = OriginalSourceDispositionKind.OUTSIDE_CLAIMED_PRODUCT
                        evidence = outside_ref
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
                    if (request.profile is OriginalSourceScopeProfile.DOCUMENTARY_V6
                        and name in ("refersTo", "href") and _value.startswith("#"))
                    else None
                )
                # The selected revision and the parallel Swedish expression use
                # the same identity and lifecycle-date owners. The parallel
                # rows keep revision_id None: they are that expression's
                # metadata labels, not a Finnish revision and not legal time.
                # Element identifiers stay on the revision-bound gate.
                identify = revision_id is not None or parallel_expression
                identity = (
                    original_frbr_identity_value(
                        current,
                        None if source_parents is None else source_parents.get(current.unit_id),
                        work_id=original.work_id, language=language,
                        base_free_unit=not based_units or base_free.get(current.unit_id, False))
                    if identify and name == "value"
                    else None
                )
                date_decl = (
                    original_frbr_date_declaration(
                        current,
                        None if source_parents is None else source_parents.get(current.unit_id))
                    if identify and name == "date"
                    else None
                )
                if (component_declaration is not None and name == "src"
                        and current.namespace_uri == AKN_NS and current.local_name == "componentRef"
                        and component_declaration.format == "pdf"
                        and component_declaration.component_target is not None
                        and _value == component_declaration.component_target.exact_name):
                    # The src the manifestation owner already resolved. showAs
                    # and the wrapper's other text stay outside this role.
                    rows.append(OriginalSourceDisposition(
                        locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                        OriginalSourceDispositionKind.SOURCE_REPRESENTATION, component_declaration,
                    ))
                    continue
                if date_decl is not None:
                    rows.append(OriginalSourceDisposition(
                        locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                        OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE,
                        OriginalFrbrDateDeclaration(*date_decl),
                    ))
                    continue
                if revision_id is not None and name == "eId" and profile is not None:
                    # A body identifier of a carried family inside an admitted
                    # section is that section's legal contribution: the checked
                    # origin binds it and the base value must carry it. No other
                    # body or unadmitted identifier is documentary.
                    # Well-formedness and uniqueness are the identifier
                    # construction's; only the disposition differs.
                    section = profile.section_eids.get(current.unit_id)
                    if (profile.compartments.get(current.unit_id) is OriginalSourceCompartment.BODY
                            and current.namespace_uri == AKN_NS and current.local_name in CARRIED_ELEMENT_ID_KINDS
                            and original_expression_element_id(current, eid_counts=eid_counts) is not None
                            and section is not None and (revision_id, section) in legal_sections):
                        rows.append(OriginalSourceDisposition(
                            locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                            OriginalSourceDispositionKind.LEGAL_CONTRIBUTION, legal_sections[(revision_id, section)],
                        ))
                        continue
                element_id = (
                    original_expression_element_id(current, eid_counts=eid_counts)
                    if (revision_id is not None and name == "eId" and profile is not None
                        and _documentary_compartment(profile, current.unit_id) is not None)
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
                disposition = _attribute_profile_disposition(profile, current, name)
                if disposition is not None:
                    rows.append(OriginalSourceDisposition(
                        locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                        _PROFILE_TERMINAL[disposition.family], disposition,
                    ))
                    continue
                if outside_ref is not None and revision_id is None:
                    rows.append(OriginalSourceDisposition(
                        locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                        OriginalSourceDispositionKind.OUTSIDE_CLAIMED_PRODUCT, outside_ref,
                    ))
                    continue
                rows.append(OriginalSourceDisposition(
                    locator, language, digest, revision_id, coordinate, f"attribute:{name}",
                    OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED, None,
                ))
                blockers.append(OriginalSourceScopeBlocker.DOCUMENTARY_SEMANTICS_UNQUALIFIED)

    if request.profile is OriginalSourceScopeProfile.PACKAGED_V4:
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
        xml_counts = Counter(coordinate.read_index for coordinate, role in roles.items() if role.format == "xml")
        selected: dict[PackageMemberCoordinate, str] = {}
        unmatched_bindings: list[FinlandRevisionSyntaxBinding] = []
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
                unmatched_bindings.append(binding)
        # The packaged six-member family admits when the package owner's
        # structural operands hold for this attempt. Any other horizon,
        # profile, population, or owned-byte drift keeps
        # SOURCE_REGIME_ADEQUACY_UNQUALIFIED. Census captures carry no
        # package bytes, so their adequacy premise is unavailable by
        # construction (see the unconditional blocker on that route below).
        owned_digest = owned[0].observed_content_digest if len(owned) == 1 else None
        selected_fin = tuple(
            member for member in package_contexts
            if member.coordinate in selected and member.language == "fin"
        )
        fin_revision = selected[selected_fin[0].coordinate] if len(selected_fin) == 1 else None
        regime_holds = False
        package_capture = request.capture
        if type(package_capture) is CapturedOriginalPackagePopulation:
            assessment = absence.assessment if absence is not None else None
            regime_holds = _finnish_original_expression_regime_holds(
                work_id=original.work_id,
                source_horizon=original.source_horizon,
                profile=request.profile,
                capture_work_id=package_capture.work_id,
                assessment_work_id=None if assessment is None else assessment.work_id,
                obligations_empty=None if assessment is None else assessment.unresolved_obligations == (),
                read_locators=tuple(read.claim.locator for read in package_capture.reads),
                read_produced=tuple(type(read.value) is SourceReadProduced for read in package_capture.reads),
                member_keys=tuple(
                    (member.coordinate.read_index, member.locator, member.language,
                     member.coordinate.exact_name, member.digest)
                    for member in package_contexts
                ),
                member_clean=tuple(member.issue is None for member in package_contexts),
                fin_main_digest=selected_fin[0].digest if len(selected_fin) == 1 else None,
                fin_revision_id=fin_revision,
                owned_digest=owned_digest,
            )
        if (regime_holds and type(fin_revision) is str
                and type(owned_digest) is str):
            qualified_regime = QualifiedFinnishOriginalRegime(
                work_id=original.work_id,
                product=SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED,
                source_horizon=original.source_horizon,
                revision_id=fin_revision,
                fin_main_xml_digest=owned_digest,
                correction_collection_url=_SOURCE_REGIME_CORRECTION_COLLECTION_URL,
                correction_collection_fetch_utc=_SOURCE_REGIME_CORRECTION_FETCH_UTC,
                correction_collection_digest=_SOURCE_REGIME_CORRECTION_LISTING_DIGEST,
                correction_ledger_base=_SOURCE_REGIME_CORRECTION_LEDGER_BASE,
            )
        else:
            blockers.append(OriginalSourceScopeBlocker.SOURCE_REGIME_ADEQUACY_UNQUALIFIED)
        # A declared product is honoured only after its exact-source regime
        # held for this attempt, and then only for the member that regime
        # selected. A member with an issue or an unclassified role is never
        # outside the product: it stays an unsupported population gap. The
        # Finnish PDF named by that expression's manifestation, and the
        # Swedish PDF named by the parallel expression's manifestation, are
        # alternative representations. Neither is legal text.
        if claimed is not None and qualified_regime is not None and claimed is qualified_regime.product:
            outside_ref = claimed.value
        member_facts = tuple(
            (member.coordinate, member.language, member.issue) for member in package_contexts
        )
        accounted_pdf_members = frozenset(
            row.unit_id.member for row in pdf_rows
            if package_unit_species_holds(row.unit_id) and row.unit_id.unit_id is None
            and row.terminal is OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
        )
        units_by_coordinate = {member.coordinate: member.units for member in package_contexts}
        alternative_coordinates = frozenset(
            member.coordinate for member in package_contexts
            if outside_ref is not None and (
                _alternative_pdf_manifestation(
                    language=member.language, coordinate=member.coordinate, roles=roles,
                    contexts=member_facts, selected=selected,
                    accounted_pdf_members=accounted_pdf_members,
                ) is not None
                or _alternative_pdf_of_parallel_expression(
                    work_id=original.work_id, language=member.language,
                    coordinate=member.coordinate, roles=roles, contexts=member_facts,
                    units_by_coordinate=units_by_coordinate,
                    accounted_pdf_members=accounted_pdf_members,
                ) is not None
            )
        )
        # Complete read/member population precedes every source unit/channel.
        component_declarations: dict[PackageMemberCoordinate, DeclaredOriginalManifestation] = {}
        for member in package_contexts:
            coordinate = PackageSyntaxUnitCoordinate(member.coordinate, None)
            classified = member.issue is None and (member.coordinate in roles or member.coordinate in linked)
            outside = classified and outside_ref is not None and member.coordinate not in selected
            alternative = (
                _alternative_pdf_manifestation(
                    language=member.language, coordinate=member.coordinate, roles=roles,
                    contexts=member_facts, selected=selected,
                    accounted_pdf_members=accounted_pdf_members,
                )
                if outside else None
            )
            if alternative is None and outside:
                alternative = _alternative_pdf_of_parallel_expression(
                    work_id=original.work_id, language=member.language,
                    coordinate=member.coordinate, roles=roles, contexts=member_facts,
                    units_by_coordinate=units_by_coordinate,
                    accounted_pdf_members=accounted_pdf_members,
                )
            parallel = _parallel_swedish_expression(
                work_id=original.work_id,
                language=member.language,
                role=roles.get(member.coordinate),
                units=member.units,
            )
            role = roles.get(member.coordinate)
            declaration = (
                role if outside and alternative is None and parallel is None
                and manifestation_species_holds(role) and role.format == "pdf"
                and role.component_target in alternative_coordinates
                and role.component_target != member.coordinate
                else None
            )
            if alternative is not None:
                terminal = OriginalSourceDispositionKind.ALTERNATIVE_REPRESENTATION
                evidence = alternative
            elif parallel is not None:
                terminal = OriginalSourceDispositionKind.PARALLEL_EXPRESSION
                evidence = parallel
            elif declaration is not None:
                terminal = OriginalSourceDispositionKind.SOURCE_REPRESENTATION
                evidence = declaration
                component_declarations[member.coordinate] = declaration
            elif outside:
                terminal = OriginalSourceDispositionKind.OUTSIDE_CLAIMED_PRODUCT
                evidence = outside_ref
            elif classified:
                terminal = OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
                evidence = None
            else:
                terminal = OriginalSourceDispositionKind.UNSUPPORTED
                evidence = None
            rows.append(OriginalSourceDisposition(
                member.locator, member.language, member.digest, None, coordinate, "member",
                terminal, evidence,
            ))
        rows.extend(role_rows)
        rows.extend(pdf_rows)
        for binding in unmatched_bindings:
            blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_CONTRADICTED)
            if binding.syntax is not None:
                append_units(locator=None, language=None, digest=binding.owned_bytes_digest,
                             revision_id=binding.revision_id, units=index_syntax_units(binding.syntax))
        for member in package_contexts:
            if member.units is not None:
                append_units(locator=member.locator, language=member.language, digest=member.digest,
                             revision_id=selected.get(member.coordinate), units=member.units, member=member.coordinate,
                             declared_xml=member.coordinate in roles and roles[member.coordinate].format == "xml",
                             parallel_expression=_parallel_swedish_expression(
                                 work_id=original.work_id, language=member.language,
                                 role=roles.get(member.coordinate), units=member.units,
                             ) is not None,
                             component_declaration=component_declarations.get(member.coordinate))
        # Absence of attachments and supplements is judged over the claimed
        # product's own member only when the product is declared and qualified;
        # the retained account still records every package-wide hit.
        if outside_ref is not None and len(selected_fin) == 1 and selected_fin[0].units is not None:
            compartment_absence_unproved = bool(_element_hits(selected_fin[0].units, full_source_scope=True))
        # Claiming the whole captured source keeps Swedish text, PDF page
        # accounts and wrapper text unqualified. The parallel expression's
        # FRBR identities and lifecycle dates are documentary labels.
        # For the declared and qualified Finnish product
        # the Finnish PDF and the Swedish PDF named by the parallel
        # expression are alternative representations, the Swedish XML is a
        # parallel expression, and a wrapper whose manifestation names one of
        # those PDFs is source representation. Wrapper text stays outside.
        # The selected member's content rows above decide the blocker. PDF
        # page rows stay unqualified custody, not legal content.
        if outside_ref is None or len(selected_fin) != 1:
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
        # Census captures carry no publisher package bytes, so the exact-source
        # adequacy premise above is unavailable on this route by construction.
        blockers.append(OriginalSourceScopeBlocker.SOURCE_REGIME_ADEQUACY_UNQUALIFIED)
    if compartment_absence_unproved:
        blockers.append(OriginalSourceScopeBlocker.COMPARTMENT_ABSENCE_UNQUALIFIED)
    if any(row.terminal is OriginalSourceDispositionKind.UNSUPPORTED for row in rows):
        blockers.append(OriginalSourceScopeBlocker.SOURCE_MEMBER_UNSUPPORTED)
    return OriginalSourceScopeComputation(
        absence, tuple(rows), tuple(dict.fromkeys(blockers)), qualified_regime=qualified_regime,
    )


def produce_original_source_scope(
    request: OriginalSourceScopeRequest,
    composition: FinlandBaseBodyFragmentComputation,
) -> OriginalSourceScopeComputation:
    """Nominate the account; this entry does not authorize its consumption."""
    return _source_scope_from_original(request, composition)


def finnish_main_xml_scope_for_package_attempt(
    original: FinlandEnactmentGenesisRequest,
    composition: FinlandBaseBodyFragmentComputation,
    capture: object,
) -> tuple[OriginalSourceScopeRequest, OriginalSourceScopeComputation] | None:
    """Scope operands for one Finnish main-XML attempt.

    The attempt declares the Finnish original expression as published. Only a
    closed publisher-package capture is that operand; a census population is
    not. The regime still decides. This does not fetch and does not mint an
    origin.
    """
    if type(original) is not FinlandEnactmentGenesisRequest:
        return None
    if type(composition) is not FinlandBaseBodyFragmentComputation:
        return None
    if not package_capture_graph_holds(capture):
        return None
    if capture.work_id != original.work_id:
        return None
    request = OriginalSourceScopeRequest(
        original, capture,
        claimed_product=SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED,
    )
    return request, produce_original_source_scope(request, composition)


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
        claimed = request.claimed_product
    except AttributeError:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if profile is not _profile_for_capture(capture):
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if type(original) is not FinlandEnactmentGenesisRequest or (
        capture is not None and type(capture) not in (CapturedOriginalPopulation, CapturedOriginalPackagePopulation)
    ) or type(received_original) is not FinlandEnactmentGenesisRequest or received_original != original:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if type(capture) is CapturedOriginalPackagePopulation and not package_capture_graph_holds(capture):
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if claimed is not None and (
        not any(claimed is member for member in SourceRegimeProductKind)
        or type(capture) is not CapturedOriginalPackagePopulation
        or profile is not OriginalSourceScopeProfile.PACKAGED_V4
    ):
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if check_finland_body_fragment_composition(original, composition):
        return (OriginalSourceScopeViolation.BODY_CONTRIBUTION,)
    if type(candidate) is not OriginalSourceScopeComputation:
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    try:
        # Close retained reads before generic absence validation compares joins.
        if profile is OriginalSourceScopeProfile.PACKAGED_V4 and candidate.absence is not None:
            if (type(candidate.absence) is not CapturedOriginalAbsenceAssessment
                or type(candidate.absence.reads) is not tuple
                or any(type(row) is not CapturedReadCompartmentAssessment
                       or not package_read_graph_holds(row.read) for row in candidate.absence.reads)):
                return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
        if (type(candidate.blockers) is not tuple
            or any(not any(item is member for member in OriginalSourceScopeBlocker) for item in candidate.blockers)
            or type(candidate.source_dispositions) is not tuple
            or (candidate.absence is not None and not captured_absence_species_holds(candidate.absence))
            or (candidate.qualified_regime is not None and (
                type(candidate.qualified_regime) is not QualifiedFinnishOriginalRegime
                or type(candidate.qualified_regime.work_id) is not str
                or not any(candidate.qualified_regime.product is member for member in SourceRegimeProductKind)
                or candidate.qualified_regime.source_horizon is not BaseSourceHorizon.ORIGINAL_ENACTMENT
                or type(candidate.qualified_regime.revision_id) is not str
                or type(candidate.qualified_regime.fin_main_xml_digest) is not str
                or type(candidate.qualified_regime.correction_collection_url) is not str
                or type(candidate.qualified_regime.correction_collection_fetch_utc) is not str
                or type(candidate.qualified_regime.correction_collection_digest) is not str
                or type(candidate.qualified_regime.correction_ledger_base) is not str))):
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
                    and not legal_state_profile_species_holds(row.construction_ref)
                    and not manifestation_species_holds(row.construction_ref)
                    and not package_pdf_page_account_species_holds(row.construction_ref)
                    and not parallel_original_expression_species_holds(row.construction_ref))
                or (legal_state_profile_species_holds(row.construction_ref)
                    and row.terminal is not _PROFILE_TERMINAL[row.construction_ref.family])
                or (row.terminal is OriginalSourceDispositionKind.PROJECTION_EVIDENCE
                    and not legal_state_profile_species_holds(row.construction_ref))
                or (row.terminal is OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
                    and not documentary_evidence_species_holds(row.construction_ref)
                    and not legal_state_profile_species_holds(row.construction_ref))
                or (row.terminal is not OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
                    and row.construction_ref is not None and type(row.construction_ref) is not str
                    and not legal_state_profile_species_holds(row.construction_ref)
                    and not (row.terminal is OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
                             and row.channel == str(CoverageChannel.ELEMENT_TEXT)
                             and type(row.construction_ref) is WorkTitleEvidence
                             and documentary_evidence_species_holds(row.construction_ref))
                    and not (row.channel == "manifestation" and row.terminal is OriginalSourceDispositionKind.SOURCE_REPRESENTATION
                             and manifestation_species_holds(row.construction_ref))
                    and not (row.channel == "pdf_page_account"
                             and row.terminal is OriginalSourceDispositionKind.EVIDENCE_RETAINED_SEMANTICS_UNQUALIFIED
                             and package_pdf_page_account_species_holds(row.construction_ref))
                    and not (row.channel == "member"
                             and row.terminal is OriginalSourceDispositionKind.ALTERNATIVE_REPRESENTATION
                             and row.revision_id is None
                             and package_unit_species_holds(row.unit_id) and row.unit_id.unit_id is None
                             and manifestation_species_holds(row.construction_ref)
                             and row.construction_ref.format == "pdf"
                             and row.construction_ref.component_target == row.unit_id.member)
                    and not (row.channel == "member"
                             and row.terminal is OriginalSourceDispositionKind.PARALLEL_EXPRESSION
                             and row.revision_id is None
                             and row.declared_language == "swe"
                             and package_unit_species_holds(row.unit_id) and row.unit_id.unit_id is None
                             and parallel_original_expression_species_holds(row.construction_ref)
                             and row.construction_ref.work_id == request.original.work_id)
                    and not (row.channel == "member"
                             and row.terminal is OriginalSourceDispositionKind.SOURCE_REPRESENTATION
                             and row.revision_id is None
                             and package_unit_species_holds(row.unit_id) and row.unit_id.unit_id is None
                             and manifestation_species_holds(row.construction_ref)
                             and row.construction_ref.format == "pdf"
                             and row.construction_ref.component_target is not None
                             and row.construction_ref.component_target != row.unit_id.member)
                    and not (row.channel == "attribute:src"
                             and row.terminal is OriginalSourceDispositionKind.SOURCE_REPRESENTATION
                             and row.revision_id is None
                             and package_unit_species_holds(row.unit_id) and row.unit_id.unit_id is not None
                             and manifestation_species_holds(row.construction_ref)
                             and row.construction_ref.format == "pdf"
                             and row.construction_ref.component_target is not None
                             and row.construction_ref.component_target != row.unit_id.member))):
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
