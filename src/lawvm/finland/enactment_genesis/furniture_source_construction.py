"""Temporary exact-source qualification for original Finlex 2023/127 furniture.

The work and revision gate limits these constructions to that source. The
date lexer, enacting-opening parser, statute-citation recognizer, and
authority-basis extractor remain the reusable slot owners. Applying them
only inside this module does not make the qualification reusable. Do not
copy this module for another statute.

Replacement criterion: admit the same constructions on a materially
different real enactment with no new statute-specific module, or replace
the gate with reviewed adjudication evidence bound to this revision.
Keep the exact-source tests as regressions.

Furniture source constructions for original Finlex 2023/127.

One parser for three documentary constructions that the preliminary-citation
account still leaves blocking:

* document identity of ``documentYear`` ``2023`` and ``docNumber`` ``127/2023``
* the signatures-container issuance line ``Helsingissä 26.1.2023``
* the whole preamble enacting formula, through its closing colon

The date lexer, the enacting-opening parser, the statute-citation recognizer,
and the authority-basis extractor stay the slot owners. This module binds
those slots to source role and whole-atom closure. A successful date parse,
a citation token, or a container name is not the relation.

These constructions are not statutory commencement and not genesis-member
edges. The issuance calendar value is retained as a signing event. The
enabling act ``(1333/2022)`` is retained as enacting authority. The year and
number are retained as document identity. None of them mints a temporal
occurrence.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol, TypeIs

from lawvm.finland.authority_basis import _classify_authority_kind
from lawvm.finland.exact_source_topology.syntax import FinlandFrozenSyntaxUnit
from lawvm.finland.exact_source_topology.population import AKN_NS, FINLEX_NS
from lawvm.finland.fi_dates import FiDateForm, match_fi_date
from lawvm.finland.johtolause.meta_parse import (
    EnactingFormulaOpening,
    EnactingFormulaOpeningKind,
    recognize_enacting_formula_opening,
)
from lawvm.finland.legal_surface.delegation_parse import AuthorityBasisConjunct, extract_authority_bases
from lawvm.finland.references.ref_mention_extractor import (
    PlainTextStatuteCitationRecognizer,
)

ORIGINAL_WORK_ID = "2023/127"
ORIGINAL_REVISION_ID = "rev:farchive:2023/127:7e63b4f72a67c558"
FURNITURE_FAMILY_ID = "fi.fpcp.furniture.v1"

FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1 = "fpcp_document_identity_no_tg_relation_v1"
FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1 = "fpcp_signing_issuance_no_tg_relation_v1"
FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1 = "fpcp_enacting_authority_no_tg_relation_v1"

DOCUMENT_YEAR_UNIT = "u://0/0/2/2"
DOCUMENT_YEAR_TEXT = "2023"
DOCUMENT_YEAR_RETAINED = "document_identity_year_2023_v1"
DOCUMENT_NUMBER_UNIT = "u://0/1/0/0"
DOCUMENT_NUMBER_TEXT = "127/2023"
DOCUMENT_NUMBER_RETAINED = "document_identity_number_127_2023_v1"
DOCUMENT_TITLE_TEXT = "Valtioneuvoston asetus luonnonhaittakorvauksesta"
PROPRIETARY_SOURCE = "#organization_fi.finlex"

SIGNING_UNIT = "u://0/3/1/1/0/0"
SIGNING_TEXT = "Helsingissä 26.1.2023"
SIGNING_PLACE = "Helsingissä "
SIGNING_RETAINED = "signing_issuance_date_2023_01_26_v1"
SIGNING_DATE = date(2023, 1, 26)

FORMULA_UNIT = "u://0/2/0/0"
FORMULA_OPENING = "Valtioneuvoston päätöksen mukaisesti"
FORMULA_VERB = "säädetään"
FORMULA_ENABLING_TITLE = "eräistä maaseudun kehittämisen korvauksista annetun "
FORMULA_CITE_SURFACE = "lain (1333/2022)"
FORMULA_AUTHORITY_STATUTE_ID = "2022/1333"
FORMULA_TEXT = (
    FORMULA_OPENING
    + " "
    + FORMULA_VERB
    + " "
    + FORMULA_ENABLING_TITLE
    + FORMULA_CITE_SURFACE
    + " nojalla:"
)
FORMULA_RETAINED = "enacting_authority_government_decision_act_1333_2022_v1"

FURNITURE_RETAINED_IDS = frozenset(
    {
        DOCUMENT_YEAR_RETAINED,
        DOCUMENT_NUMBER_RETAINED,
        SIGNING_RETAINED,
        FORMULA_RETAINED,
    }
)
FURNITURE_RULE_IDS = frozenset(
    {
        FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
        FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1,
        FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1,
    }
)


@dataclass(frozen=True, slots=True)
class FurnitureRelation:
    """One source construction's rule and the classification it retains."""

    rule_id: str
    retained_id: str


@dataclass(frozen=True, slots=True)
class DocumentIdentityEvidence:
    """Printed year/number agreeing with this source work, not legal time."""

    year: str
    number: str


@dataclass(frozen=True, slots=True)
class SigningIssuanceEvidence:
    """The source's complete place/date line, not commencement."""

    place: str
    issued_on: date


@dataclass(frozen=True, slots=True)
class EnactingAuthorityEvidence:
    """Stated enacting opening and authority basis, not delegation validity."""

    opening: EnactingFormulaOpening
    basis: AuthorityBasisConjunct


def _parents(
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> dict[str, FinlandFrozenSyntaxUnit]:
    parents: dict[str, FinlandFrozenSyntaxUnit] = {}
    for unit in units.values():
        for child in unit.children:
            parents[child.unit_id] = unit
    return parents


def _attribute(unit: FinlandFrozenSyntaxUnit, key: str) -> str | None:
    for name, value in unit.attributes:
        if name == key:
            return value
    return None


def _ancestor(
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
    *,
    local_name: str,
    attribute_key: str | None = None,
    attribute_value: str | None = None,
) -> FinlandFrozenSyntaxUnit | None:
    seen: set[str] = set()
    current = parents.get(unit_id)
    while current is not None and current.unit_id not in seen:
        seen.add(current.unit_id)
        if current.local_name == local_name and (
            attribute_key is None
            or _attribute(current, attribute_key) == attribute_value
        ):
            return current
        current = parents.get(current.unit_id)
    return None


def _original_act(
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
) -> bool:
    act = _ancestor(parents, unit_id, local_name="act")
    return act is not None and _attribute(act, "contains") == "originalVersion"


def document_identity_agrees(work_id: str, year_text: str, number_text: str) -> bool:
    """Year and ``number/year`` agree with ``year/number`` work identity.

    The year component is a document-identity field. It is not a calendar date.
    """

    year, separator, number = work_id.partition("/")
    if separator != "/" or not year.isdigit() or len(year) != 4 or not number.isdigit():
        return False
    if year_text != year:
        return False
    return number_text == f"{number}/{year}"


def _document_year(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    text: str,
    work_id: str,
) -> FurnitureRelation | None:
    if unit_id != DOCUMENT_YEAR_UNIT or text != DOCUMENT_YEAR_TEXT:
        return None
    unit = units.get(unit_id)
    number = units.get(DOCUMENT_NUMBER_UNIT)
    if (
        unit is None
        or number is None
        or unit.local_name != "documentYear"
        or unit.text != text
        or unit.children
        or number.local_name != "docNumber"
        or number.text != DOCUMENT_NUMBER_TEXT
    ):
        return None
    if not document_identity_agrees(work_id, text, number.text):
        return None
    proprietary = parents.get(unit_id)
    meta = None if proprietary is None else parents.get(proprietary.unit_id)
    if (
        proprietary is None
        or proprietary.local_name != "proprietary"
        or _attribute(proprietary, "source") != PROPRIETARY_SOURCE
        or meta is None
        or meta.local_name != "meta"
        or not _original_act(parents, unit_id)
    ):
        return None
    return FurnitureRelation(
        FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
        DOCUMENT_YEAR_RETAINED,
    )


def _document_number(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    text: str,
    work_id: str,
) -> FurnitureRelation | None:
    if unit_id != DOCUMENT_NUMBER_UNIT or text != DOCUMENT_NUMBER_TEXT:
        return None
    unit = units.get(unit_id)
    year = units.get(DOCUMENT_YEAR_UNIT)
    if (
        unit is None
        or year is None
        or unit.local_name != "docNumber"
        or unit.text != text
        or unit.children
        or year.local_name != "documentYear"
        or year.text != DOCUMENT_YEAR_TEXT
    ):
        return None
    if not document_identity_agrees(work_id, year.text, text):
        return None
    parent = parents.get(unit_id)
    if parent is None or parent.local_name != "p":
        return None
    title = next(
        (
            child
            for child in parent.children
            if child.local_name == "docTitle" and child.text == DOCUMENT_TITLE_TEXT
        ),
        None,
    )
    if title is None or title.unit_id == unit_id:
        return None
    if _ancestor(parents, unit_id, local_name="preface") is None:
        return None
    if not _original_act(parents, unit_id):
        return None
    return FurnitureRelation(
        FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
        DOCUMENT_NUMBER_RETAINED,
    )


def signing_line_date(text: str) -> date | None:
    """Issuance date when the dotted lexer consumes the whole signing line.

    ``FiDateForm.DOTTED`` is form-neutral. This function does not classify
    commencement. An invalid calendar date, a suffix, or a different day
    returns None.
    """

    if not text.startswith(SIGNING_PLACE):
        return None
    match = match_fi_date(text, forms={FiDateForm.DOTTED})
    if (
        match is None
        or match.form is not FiDateForm.DOTTED
        or match.start != len(SIGNING_PLACE)
        or match.end != len(text)
        or match.value != SIGNING_DATE
        or text != SIGNING_TEXT
    ):
        return None
    return match.value


def _signing_source_date(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    text: str,
) -> date | None:
    if unit_id != SIGNING_UNIT:
        return None
    unit = units.get(unit_id)
    if unit is None or unit.local_name != "p" or unit.text != text or unit.children:
        return None
    parent = parents.get(unit_id)
    if parent is None or parent.local_name != "content":
        return None
    if (
        _ancestor(
            parents,
            unit_id,
            local_name="hcontainer",
            attribute_key="name",
            attribute_value="signatures",
        )
        is None
    ):
        return None
    if _ancestor(parents, unit_id, local_name="section") is not None:
        return None
    return signing_line_date(text)


def _signing_issuance(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, text: str,
) -> FurnitureRelation | None:
    if _signing_source_date(units, parents, unit_id=unit_id, text=text) is None:
        return None
    return FurnitureRelation(FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1, SIGNING_RETAINED)


def _enacting_formula_parts(
    text: str,
) -> tuple[EnactingFormulaOpening, AuthorityBasisConjunct] | None:
    """True when the whole formula, including its colon, is one authority construction.

    The opening parser, the statute-citation recognizer, and the authority-basis
    extractor each bind a slot. A trailing temporal suffix keeps those slot
    hits and still fails this partition, because the basis must end at the colon.
    """

    if text != FORMULA_TEXT or len(text) != 124 or not text.endswith(":"):
        return None
    opening = recognize_enacting_formula_opening(FORMULA_OPENING)
    if (
        opening is None
        or opening.kind is not EnactingFormulaOpeningKind.GOVERNMENT_DECISION
        or opening.char_start != 0
        or opening.char_end != len(FORMULA_OPENING)
        or opening.surface_text != FORMULA_OPENING
    ):
        return None
    if recognize_enacting_formula_opening(text) is not None:
        return None
    verb_at = len(FORMULA_OPENING) + 1
    title_at = verb_at + len(FORMULA_VERB) + 1
    if (
        text[: len(FORMULA_OPENING)] != FORMULA_OPENING
        or text[len(FORMULA_OPENING)] != " "
        or text[verb_at : verb_at + len(FORMULA_VERB)] != FORMULA_VERB
        or text[title_at - 1] != " "
    ):
        return None
    hits = PlainTextStatuteCitationRecognizer().scan_text(text)
    if len(hits) != 1:
        return None
    hit = hits[0]
    cite_at = text.find(hit.surface_text)
    if (
        hit.statute_id != FORMULA_AUTHORITY_STATUTE_ID
        or hit.surface_text != FORMULA_CITE_SURFACE
        or hit.section_label != ""
        or hit.subsection_num is not None
        or hit.item_label is not None
        or hit.chapter is not None
        or cite_at < 0
        or text.find(hit.surface_text, cite_at + 1) >= 0
        or cite_at != title_at + len(FORMULA_ENABLING_TITLE)
        or text[title_at:cite_at] != FORMULA_ENABLING_TITLE
    ):
        return None
    bases = extract_authority_bases(text)
    if len(bases) != 1:
        return None
    basis = bases[0]
    cite_end = cite_at + len(hit.surface_text)
    if (
        basis.num != "1333"
        or basis.year != "2022"
        or basis.name_word != "lain"
        or basis.section_labels != ()
        or basis.char_start != cite_end - len("(1333/2022)")
        or basis.char_end != cite_end + len(" nojalla")
        or text[basis.char_end :] != ":"
        or _classify_authority_kind(basis.name_word) != "act"
    ):
        return None
    return (opening, basis) if basis.char_end + 1 == len(text) else None


def enacting_formula_partition(text: str) -> bool:
    """Historical whole-formula predicate using the same canonical slot owners."""
    return _enacting_formula_parts(text) is not None


def _enacting_source_parts(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    text: str,
) -> tuple[EnactingFormulaOpening, AuthorityBasisConjunct] | None:
    if unit_id != FORMULA_UNIT:
        return None
    unit = units.get(unit_id)
    if unit is None or unit.local_name != "p" or unit.text != text or unit.children:
        return None
    formula = parents.get(unit_id)
    if (
        formula is None
        or formula.local_name != "formula"
        or _attribute(formula, "name") != "enactingClause"
        or len(formula.children) != 1
        or formula.children[0].unit_id != unit_id
    ):
        return None
    preamble = parents.get(formula.unit_id)
    if preamble is None or preamble.local_name != "preamble":
        return None
    if _ancestor(parents, unit_id, local_name="section") is not None:
        return None
    return _enacting_formula_parts(text)


def _enacting_authority(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, text: str,
) -> FurnitureRelation | None:
    if _enacting_source_parts(units, parents, unit_id=unit_id, text=text) is None:
        return None
    return FurnitureRelation(FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1, FORMULA_RETAINED)


def _admits_original_source(work_id: str, revision_id: str) -> bool:
    """Exact work and either exact revision id. Not a prefix or another digest.

    The content-revision pin is imported here. Importing it at module scope
    cycles through source completeness back into enactment genesis.
    """

    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_REVISION_ID,
    )

    return work_id == ORIGINAL_WORK_ID and revision_id in {
        ORIGINAL_REVISION_ID,
        ORIGINAL_ENACTMENT_REVISION_ID,
    }


def furniture_relation_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    section_eid: str | None,
    channel: str,
    text: str,
    work_id: str,
    revision_id: str,
) -> FurnitureRelation | None:
    """The one furniture relation of this leaf, or None when the leaf is not furniture.

    Two constructions on one leaf are an overlap and qualify nothing. A wrong
    work, another content id, or a shortened prefix is a stale binding and
    qualifies nothing. The two exact revision ids of this source both qualify.
    """

    if not _admits_original_source(work_id, revision_id):
        return None
    if section_eid is not None or channel != "element_text":
        return None
    parents = _parents(units)
    found = [
        relation
        for relation in (
            _document_year(
                units, parents, unit_id=unit_id, text=text, work_id=work_id
            ),
            _document_number(
                units, parents, unit_id=unit_id, text=text, work_id=work_id
            ),
            _signing_issuance(units, parents, unit_id=unit_id, text=text),
            _enacting_authority(units, parents, unit_id=unit_id, text=text),
        )
        if relation is not None
    ]
    if len(found) != 1:
        return None
    return found[0]


FurnitureDocumentaryEvidence = DocumentIdentityEvidence | SigningIssuanceEvidence | EnactingAuthorityEvidence


class _UnvalidatedFurnitureEvidence(Protocol):
    """A supplied value at the furniture documentary-evidence boundary."""


def _identity_source_holds(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, text: str, work_id: str,
) -> bool:
    return (
        _document_year(units, parents, unit_id=unit_id, text=text, work_id=work_id) is not None
        or _document_number(units, parents, unit_id=unit_id, text=text, work_id=work_id) is not None
    )


def _documentary_expanded_context_holds(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    required_slots: tuple[tuple[str, str], ...],
) -> bool:
    """Admit expanded names on consumed slots and their source frame paths.

    Only documentYear is the legitimate Finlex extension in these exact-source
    constructions. All other consumed slots and their ancestry are AKN. This
    receiving law is separate from historical local-name-only T/G observations.
    The parent index is private scratch from the same admitted original units.
    """
    for unit_id, local_name in required_slots:
        current = units.get(unit_id)
        if current is None or current.local_name != local_name:
            return False
        seen: set[str] = set()
        while current is not None:
            if current.unit_id in seen:
                return False
            seen.add(current.unit_id)
            namespace = FINLEX_NS if current.unit_id == DOCUMENT_YEAR_UNIT else AKN_NS
            if current.namespace_uri != namespace:
                return False
            current = parents.get(current.unit_id)
    return True


def _furniture_documentary_context_holds(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
) -> bool:
    if unit_id == DOCUMENT_YEAR_UNIT:
        slots = ((DOCUMENT_YEAR_UNIT, "documentYear"), (DOCUMENT_NUMBER_UNIT, "docNumber"))
    elif unit_id == DOCUMENT_NUMBER_UNIT:
        number_parent = parents.get(unit_id)
        title = None if number_parent is None else next(
            (child for child in number_parent.children
             if child.local_name == "docTitle" and child.text == DOCUMENT_TITLE_TEXT), None,
        )
        if title is None:
            return False
        slots = ((DOCUMENT_NUMBER_UNIT, "docNumber"), (DOCUMENT_YEAR_UNIT, "documentYear"), (title.unit_id, "docTitle"))
    elif unit_id == SIGNING_UNIT or unit_id == FORMULA_UNIT:
        slots = ((unit_id, "p"),)
    else:
        return False
    return _documentary_expanded_context_holds(units, parents, slots)


def propose_furniture_documentary_evidence(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, text: str, work_id: str, revision_id: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> FurnitureDocumentaryEvidence | None:
    """Exact-source documentary values; the receiver still checks original slots.

    This extends the existing source constructions, not their historical T/G
    roots. It does not attest real-world identity, legal authority or a date wave.
    """
    if not _admits_original_source(work_id, revision_id):
        return None
    parents = _parents(units) if _source_parents is None else _source_parents
    if not _furniture_documentary_context_holds(units, parents, unit_id):
        return None
    if _identity_source_holds(units, parents, unit_id=unit_id, text=text, work_id=work_id):
        year, number = units[DOCUMENT_YEAR_UNIT].text, units[DOCUMENT_NUMBER_UNIT].text
        if not (year is not None and number is not None):
            raise AssertionError("invariant violated: year is not None and number is not None")
        return DocumentIdentityEvidence(year, number)
    issued = _signing_source_date(units, parents, unit_id=unit_id, text=text)
    if issued is not None:
        return SigningIssuanceEvidence(text[:len(SIGNING_PLACE)], issued)
    parts = _enacting_source_parts(units, parents, unit_id=unit_id, text=text)
    return None if parts is None else EnactingAuthorityEvidence(*parts)


def furniture_documentary_species_holds(
    value: _UnvalidatedFurnitureEvidence,
) -> TypeIs[FurnitureDocumentaryEvidence]:
    """Close supplied values before equality or parser-carrier field access."""
    try:
        if type(value) is DocumentIdentityEvidence:
            return type(value.year) is str and type(value.number) is str
        if type(value) is SigningIssuanceEvidence:
            return type(value.place) is str and type(value.issued_on) is date
        if type(value) is EnactingAuthorityEvidence:
            opening, basis = value.opening, value.basis
            return (
                type(opening) is EnactingFormulaOpening and type(basis) is AuthorityBasisConjunct
                and type(opening.surface_text) is str and type(opening.rule_id) is str
                and any(opening.kind is kind for kind in EnactingFormulaOpeningKind)
                and type(opening.char_start) is int and type(opening.char_end) is int
                and type(basis.num) is str and type(basis.year) is str and type(basis.name_word) is str
                and type(basis.section_labels) is tuple and all(type(item) is str for item in basis.section_labels)
                and type(basis.char_start) is int and type(basis.char_end) is int
            )
    except AttributeError:
        return False
    return False


class DocumentaryCheckResult(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    MATCHES = "matches"
    MISMATCH = "mismatch"


def check_furniture_documentary_evidence(
    units: dict[str, FinlandFrozenSyntaxUnit],
    value: FurnitureDocumentaryEvidence | None,
    *, unit_id: str, text: str, work_id: str, revision_id: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> DocumentaryCheckResult:
    """Check a nominated value; missing evidence cannot hide an applicable atom.

    Source applicability and parser slots come from the original. No documentary
    proposer, expected documentary object or T/G retained-id adapter is called.
    """
    if not _admits_original_source(work_id, revision_id):
        return DocumentaryCheckResult.NOT_APPLICABLE
    parents = _parents(units) if _source_parents is None else _source_parents
    if not _furniture_documentary_context_holds(units, parents, unit_id):
        return DocumentaryCheckResult.NOT_APPLICABLE
    matches = False
    if _identity_source_holds(units, parents, unit_id=unit_id, text=text, work_id=work_id):
        matches = (
            type(value) is DocumentIdentityEvidence
            and furniture_documentary_species_holds(value)
            and value.year == units[DOCUMENT_YEAR_UNIT].text
            and value.number == units[DOCUMENT_NUMBER_UNIT].text
        )
    else:
        issued = _signing_source_date(units, parents, unit_id=unit_id, text=text)
        if issued is not None:
            matches = (
                type(value) is SigningIssuanceEvidence
                and furniture_documentary_species_holds(value)
                and value.issued_on == issued and value.place == text[:len(SIGNING_PLACE)]
            )
        else:
            parts = _enacting_source_parts(units, parents, unit_id=unit_id, text=text)
            if parts is None:
                return DocumentaryCheckResult.NOT_APPLICABLE
            matches = (
                type(value) is EnactingAuthorityEvidence
                and furniture_documentary_species_holds(value)
                and value.opening == parts[0] and value.basis == parts[1]
            )
    return DocumentaryCheckResult.MATCHES if matches else DocumentaryCheckResult.MISMATCH
