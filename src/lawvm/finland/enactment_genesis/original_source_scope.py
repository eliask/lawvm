"""Full original source accounting with explicit unqualified semantic premises.

This owner is a prerequisite computation, not a checked origin or a complete
programme. A coherent captured census, all-read compartment absence and
Source5's T/G facts do not establish source-regime adequacy. One current
documentary scope receives exact values at their own source construction
boundary. The selected Finnish expression is then read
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
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Protocol, TypeIs

from lawvm.finland.base_source_set.request import BaseSourceHorizon
from lawvm.finland.corrigendum import BaseSourceCorrectionDisposition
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
    _nonfurniture_documentary_context_holds,
)
from lawvm.finland.enactment_genesis.request import (
    FinlandEnactmentGenesisRequest,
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
from lawvm.core.address_closed_legal_state import DocumentaryCompartmentEvidence, DocumentaryCompartmentKind
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.roots import leaf_hash
from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceCompartmentStatus,
    CapturedOriginalAbsenceAssessment,
    CapturedOriginalPopulation,
    CapturedReadCompartmentAssessment,
    ReplayOriginalSourceCapture,
    _assess_captured_original_absence,
    captured_absence_species_holds,
)

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        CoverageAtom,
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


class _UnvalidatedLegalStateProfileDisposition(Protocol):
    """A supplied value at the legal-state profile disposition boundary."""


def legal_state_profile_species_holds(
    value: _UnvalidatedLegalStateProfileDisposition,
) -> TypeIs[LegalStateProfileDisposition]:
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
    unit_id: str | None
    channel: str
    terminal: OriginalSourceDispositionKind
    construction_ref: (
        str | DocumentaryEvidence | LegalStateProfileDisposition | None
    )


class SourceRegimeProductKind(StrEnum):
    """Closed vocabulary for the one exactly qualified source product."""

    FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED = "finnish_original_expression_as_published"


@dataclass(frozen=True, slots=True)
class OriginalSourceScopeRequest:
    """Original operands plus the product the caller declares it is claiming.

    ``claimed_product`` is a scope declaration, never a fact about law and
    never derived from the capture. ``None`` claims the whole captured source.
    A declared product is honoured only when the exact-source regime for that
    product holds; the members outside it are then retained as outside the
    claimed product, not as legally irrelevant, and the scoped account never
    reaches the whole-work consumer.

    The farchive ``fin/main.xml`` census is the only capture species. Its
    ``fin/swe main.xml`` reads are one backend snapshot; the Swedish XML is a
    parallel expression and never legal contribution.

    A replay capture requires both correction operands, even when the
    selected and captured main bytes match. A checked applied or rejected
    correction does not qualify the as-published regime.
    """

    original: FinlandEnactmentGenesisRequest
    capture: CapturedOriginalPopulation | ReplayOriginalSourceCapture | None
    claimed_product: SourceRegimeProductKind | None = None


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
# equalling the owned bytes, with that expression's FRBR context read from the
# farchive `fin/main.xml` census. Other census reads keep one terminal each.
# No work id and no source digest is pinned. A materially different enactment
# is admitted by the same operands.
#
# The four correction fields below are the shared as-published product witness
# this carrier already documents. One publisher corrections-listing response
# was retained on 2026-11-05 (URL, fetch date, SHA256, and the filtered ledger
# base). That listing was observed once. It is not a per-work correction
# search: copying the four fields onto a qualified work does not record that
# the work was searched, and it establishes neither correction absence nor
# legal effect. The sample is not a complete correction population.
# The Swedish main.xml read whose FRBR work and expression match this work is a
# parallel expression: it is never legal contribution or Swedish legal text.
# Its other text stays unqualified at the whole-source receiver. The regime
# carrier itself still does not authorize a checked origin. The qualification
# is the checked admission proposition, not a portable permit; the farchive
# main-XML census is the only route that can admit it.
_SOURCE_REGIME_CORRECTION_COLLECTION_URL = "https://www.finlex.fi/fi/lainsaadanto/oikaisut"
_SOURCE_REGIME_CORRECTION_FETCH_UTC = "2026-11-05"
_SOURCE_REGIME_CORRECTION_LISTING_DIGEST = (
    "f5598ec636587c20bdb3487df863e57bd333408c4c1de2f813907f7d609833bb"
)
_SOURCE_REGIME_CORRECTION_LEDGER_BASE = (
    "1cd528331a528c6f2ed6a9f137091842246a62cc"
)
@dataclass(frozen=True, slots=True)
class QualifiedFinnishOriginalRegime:
    """Checked admission proposition for one Finnish-expression product.

    Carried on the scope computation and echoed by the whole-work receiver so
    the receiving subject states what was qualified: the Finnish original
    expression as published for one work/revision/horizon. The correction
    fields are the shared as-published listing witness, not a search of this
    work. The carrier never authorizes Swedish legal text, PDF legal content,
    full-work admission, legal effect, or a checked origin. The scope
    computation records the selected Finnish main-XML revision and the Swedish
    expression relationship separately.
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
        if unit.local_name not in _PRESENTATIONAL_CLASS_TOKENS:
            return False
        allowed = _PRESENTATIONAL_CLASS_TOKENS[unit.local_name]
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
    coordinate: str,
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
    _coverage_atoms: tuple[CoverageAtom, ...] | None = None,
) -> OriginalSourceScopeComputation:
    """Propose total source rows, keeping every currently missing legal premise.

    The capture species chooses the profile. In receiving mode candidate
    values are checked directly against original slots; no documentary
    proposer is invoked to build an expected value. The legal-state profile
    dispositions of the selected expression are recomputed from its syntax.
    """
    original = request.original
    claimed = request.claimed_product
    capture = request.capture
    if claimed is not None and (
        not any(claimed is member for member in SourceRegimeProductKind)
        or type(capture) not in (CapturedOriginalPopulation, ReplayOriginalSourceCapture)
    ):
        raise TypeError("a claimed product requires a supported source route")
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
    contexts: tuple[tuple[CapturedReadCompartmentAssessment, dict[str, FinlandFrozenSyntaxUnit] | None], ...] = ()
    compartment_absence_unproved = False
    # Set only once the declared product's exact-source regime has held for
    # this attempt; until then every member is judged as a whole-source member.
    outside_ref: str | None = None
    if capture is None or (type(capture) is ReplayOriginalSourceCapture and capture.population is None):
        blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_UNAVAILABLE)
    else:
        if len(owned) != 1:
            blockers.append(OriginalSourceScopeBlocker.SOURCE_CAPTURE_CONTRADICTED)
        if type(capture) not in (CapturedOriginalPopulation, ReplayOriginalSourceCapture):
            raise AssertionError("invariant violated: type(capture) in (CapturedOriginalPopulation, ReplayOriginalSourceCapture)")
        absence, contexts = _assess_captured_original_absence(
            capture, selected_main_bytes=owned[0].owned_bytes if len(owned) == 1 else None,
            selected_work_id=original.work_id,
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
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    )

    if (
        account is not None
        and account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE
        and account.inline_source_scope_root
    ):
        from lawvm.finland.enactment_genesis.rich_inline_source_scope import (
            inline_section_owner_roots,
            produce_inline_source_scope_evidence,
        )

        inline = produce_inline_source_scope_evidence(
            original, composition.observation_genesis
        )
        if inline.evidence_root == account.inline_source_scope_root:
            for key, section_root in inline_section_owner_roots(inline).items():
                if key not in legal_sections:
                    legal_sections[key] = section_root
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
        # Private scratch, computed only from this boundary's admitted units.
        source_parents = _syntax_parents(units) if revision_id is not None else None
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
            coordinate = current.unit_id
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
                atom_section_eid = None if atom is None else atom.section_eid
                if atom is None or atom_section_eid is None:
                    assignment = None
                else:
                    assignment = legal_sections.get(
                        (atom.revision_id, atom_section_eid)
                    )
                if not text or text.isspace():
                    terminal = OriginalSourceDispositionKind.SOURCE_REPRESENTATION
                    evidence = None
                elif assignment is not None:
                    terminal = OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
                    evidence = assignment
                else:
                    documentary = None
                    if atom is not None and revision_id is not None:
                        atom_section_eid = atom.section_eid
                        if _documentary_receiving is None:
                            documentary = propose_documentary_evidence_in_units(
                                units, unit_id=current.unit_id, section_eid=atom_section_eid,
                                channel=channel, text=text, work_id=original.work_id, revision_id=revision_id,
                                _source_parents=source_parents,
                            )
                        else:
                            proposed = submitted_documentary.get((locator, language, digest, revision_id, coordinate, str(channel)))
                            value = proposed if documentary_evidence_species_holds(proposed) else None
                            checked = check_documentary_evidence_in_units(
                                units, value, unit_id=current.unit_id, section_eid=atom_section_eid,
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
                        and revision_id is not None
                        and source_parents is not None
                        and channel is CoverageChannel.ELEMENT_TEXT
                        and text
                        and not text.isspace()
                        and current.unit_id in profile.title_units
                        and not current.children
                        and current.local_name == "docTitle"
                        and _nonfurniture_documentary_context_holds(
                            units, source_parents, current.unit_id
                        )
                    ):
                        # The profile already treats the preface title as
                        # legal-state value. It is still the same source leaf:
                        # its expanded-name context must hold before admission.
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
                    if name in ("refersTo", "href") and _value.startswith("#")
                    else None
                )
                identify = revision_id is not None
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

    selected_contexts: set[int] = set()
    selected_fin_binding: tuple[CapturedReadCompartmentAssessment, str] | None = None
    main_locator = f"finlex://sd/{original.work_id}/fin/main.xml"
    main_context_count = sum(source.locator == main_locator for source, _units in contexts)
    correction = None if absence is None else absence.base_source_correction
    applied_evidence = (
        correction.evidence if correction is not None
        and correction.disposition is BaseSourceCorrectionDisposition.APPLIED else None
    )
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
        if (
            applied_evidence is not None
            and applied_evidence.corrected_digest.digest == binding.owned_bytes_digest
        ):
            # The topology owns the derived syntax. The archive locator and
            # the raw syntax remain on the separately accounted capture read.
            append_units(locator=None, language="fin", digest=binding.owned_bytes_digest,
                         revision_id=binding.revision_id, units=index_syntax_units(syntax))
        elif len(matches) == 1:
            index = matches[0]
            selected_contexts.add(index)
            source, units = contexts[index]
            if units is None:
                raise AssertionError("invariant violated: units is not None")
            selected_fin_binding = (source, binding.revision_id)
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
    if absence is not None:
        assessment = absence.assessment
        if (
            assessment.attachment_status is not AbsenceCompartmentStatus.CHECKED
            or assessment.supplement_status is not AbsenceCompartmentStatus.CHECKED
        ):
            compartment_absence_unproved = True
        if (
            claimed is SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED
            and selected_fin_binding is not None
            and (correction is None or correction.disposition is BaseSourceCorrectionDisposition.UNCHANGED)
            and original.source_horizon is BaseSourceHorizon.ORIGINAL_ENACTMENT
            and assessment.unresolved_obligations == ()
            and assessment.attachment_status is AbsenceCompartmentStatus.CHECKED
            and assessment.supplement_status is AbsenceCompartmentStatus.CHECKED
        ):
            selected_source, selected_revision = selected_fin_binding
            selected_digest = selected_source.content_digest
            if type(selected_digest) is str:
                qualified_regime = QualifiedFinnishOriginalRegime(
                    work_id=original.work_id,
                    product=claimed,
                    source_horizon=original.source_horizon,
                    revision_id=selected_revision,
                    fin_main_xml_digest=selected_digest,
                    correction_collection_url=_SOURCE_REGIME_CORRECTION_COLLECTION_URL,
                    correction_collection_fetch_utc=_SOURCE_REGIME_CORRECTION_FETCH_UTC,
                    correction_collection_digest=_SOURCE_REGIME_CORRECTION_LISTING_DIGEST,
                    correction_ledger_base=_SOURCE_REGIME_CORRECTION_LEDGER_BASE,
                )
                outside_ref = claimed.value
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
    if qualified_regime is None:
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
        claimed = request.claimed_product
    except AttributeError:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if type(original) is not FinlandEnactmentGenesisRequest or (
        capture is not None and type(capture) not in (CapturedOriginalPopulation, ReplayOriginalSourceCapture)
    ) or type(received_original) is not FinlandEnactmentGenesisRequest or received_original != original:
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if claimed is not None and (
        not any(claimed is member for member in SourceRegimeProductKind)
        or capture is None
    ):
        return (OriginalSourceScopeViolation.ORIGINAL_SUBJECT,)
    if check_finland_body_fragment_composition(original, composition):
        return (OriginalSourceScopeViolation.BODY_CONTRIBUTION,)
    if type(candidate) is not OriginalSourceScopeComputation:
        return (OriginalSourceScopeViolation.SOURCE_ACCOUNT,)
    try:
        # Close retained reads before generic absence validation compares joins.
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
                or (row.unit_id is not None and type(row.unit_id) is not str)
                or type(row.channel) is not str
                or not any(row.terminal is member for member in OriginalSourceDispositionKind)
                or (row.construction_ref is not None and type(row.construction_ref) is not str
                    and not documentary_evidence_species_holds(row.construction_ref)
                    and not legal_state_profile_species_holds(row.construction_ref))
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
                             and documentary_evidence_species_holds(row.construction_ref)))):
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
