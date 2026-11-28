"""Reusable documentary source slots for original Finlex acts.

Two shape-keyed constructions bind printed document identity and the signature
container's issuance line to source evidence:

* ``documentYear`` plus the sibling ``docNumber`` under the original act's
  ``preface`` and ``proprietary`` frames;
* one ``p`` under ``content`` below ``hcontainer name="signatures"`` whose
  whole text is a place followed by a dotted calendar date.

Both are documentary evidence, not legal content, commencement, or genesis
member edges. The work id is checked against the printed year/number, but no
statute-id dispatch selects the construction. Unrecognized shapes stay
unsupported.
"""

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Protocol, TypeIs

from lawvm.finland.enactment_genesis.furniture_source_construction import (
    document_identity_agrees,
)
from lawvm.finland.exact_source_topology.population import AKN_NS, FINLEX_NS
from lawvm.finland.exact_source_topology.syntax import FinlandFrozenSyntaxUnit
from lawvm.finland.fi_dates import FiDateForm, match_fi_date

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        CoverageChannel,
    )

FI_DOCUMENTARY_DOCUMENT_IDENTITY_V1 = "fi.documentary.document_identity.v1"
FI_DOCUMENTARY_SIGNING_ISSUANCE_V1 = "fi.documentary.signing_issuance.v1"


@dataclass(frozen=True, slots=True)
class ReusableDocumentIdentityEvidence:
    """Printed year, ``number/year`` and title, not legal time or office identity."""

    year: str
    number: str
    title: str

    @property
    def rule_id(self) -> str:
        return FI_DOCUMENTARY_DOCUMENT_IDENTITY_V1


@dataclass(frozen=True, slots=True)
class ReusableSigningIssuanceEvidence:
    """The complete place/date issuance line, not commencement."""

    place: str
    issued_on: date

    @property
    def rule_id(self) -> str:
        return FI_DOCUMENTARY_SIGNING_ISSUANCE_V1


type ReusableDocumentaryEvidence = (
    ReusableDocumentIdentityEvidence | ReusableSigningIssuanceEvidence
)


class _UnvalidatedReusableDocumentaryEvidence(Protocol):
    """A supplied value at the reusable documentary-evidence boundary."""


def reusable_documentary_evidence_species_holds(
    value: _UnvalidatedReusableDocumentaryEvidence,
) -> TypeIs[ReusableDocumentaryEvidence]:
    if type(value) is ReusableDocumentIdentityEvidence:
        return (
            type(value.year) is str
            and type(value.number) is str
            and type(value.title) is str
            and bool(value.year)
            and bool(value.number)
            and bool(value.title)
        )
    if type(value) is ReusableSigningIssuanceEvidence:
        return (
            type(value.place) is str
            and bool(value.place)
            and type(value.issued_on) is date
        )
    return False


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


def _is_akn(unit: FinlandFrozenSyntaxUnit, local_name: str) -> bool:
    return unit.namespace_uri == AKN_NS and unit.local_name == local_name


def _original_act(
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
) -> bool:
    act = _ancestor(parents, unit_id, local_name="act")
    return act is not None and _attribute(act, "contains") == "originalVersion"


def _document_identity(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    text: str,
    work_id: str,
) -> ReusableDocumentIdentityEvidence | None:
    unit = units.get(unit_id)
    if (
        unit is None
        or unit.namespace_uri != FINLEX_NS
        or unit.local_name != "documentYear"
        or unit.text != text
        or unit.children
        or len(text) != 4
        or not text.isdigit()
    ):
        return None
    proprietary = parents.get(unit_id)
    meta = None if proprietary is None else parents.get(proprietary.unit_id)
    if (
        proprietary is None
        or not _is_akn(proprietary, "proprietary")
        or _attribute(proprietary, "source") is None
        or meta is None
        or not _is_akn(meta, "meta")
        or not _original_act(parents, unit_id)
    ):
        return None
    candidates = tuple(
        candidate
        for candidate in units.values()
        if _is_akn(candidate, "docNumber")
        and not candidate.children
        and candidate.text is not None
        and document_identity_agrees(work_id, text, candidate.text)
    )
    if len(candidates) != 1:
        return None
    number = candidates[0]
    year_act = _ancestor(parents, unit_id, local_name="act")
    number_act = _ancestor(parents, number.unit_id, local_name="act")
    if (
        year_act is None
        or number_act is None
        or year_act.unit_id != number_act.unit_id
    ):
        return None
    paragraph = parents.get(number.unit_id)
    if (
        paragraph is None
        or not _is_akn(paragraph, "p")
        or _ancestor(parents, number.unit_id, local_name="preface") is None
        or _ancestor(parents, number.unit_id, local_name="section") is not None
    ):
        return None
    titles = tuple(
        child
        for child in paragraph.children
        if _is_akn(child, "docTitle")
        and not child.children
        and child.text is not None
        and not child.text.isspace()
    )
    if len(titles) != 1:
        return None
    number_text = number.text
    title_text = titles[0].text
    if number_text is None:
        raise AssertionError("invariant violated: number_text is not None")
    if title_text is None:
        raise AssertionError("invariant violated: title_text is not None")
    return ReusableDocumentIdentityEvidence(
        year=text,
        number=number_text,
        title=title_text,
    )


def _signing_issuance(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    text: str,
) -> ReusableSigningIssuanceEvidence | None:
    unit = units.get(unit_id)
    if (
        unit is None
        or not _is_akn(unit, "p")
        or unit.text != text
        or unit.children
    ):
        return None
    parent = parents.get(unit_id)
    if parent is None or not _is_akn(parent, "content"):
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
        or _ancestor(parents, unit_id, local_name="section") is not None
        or _ancestor(parents, unit_id, local_name="body") is None
        or _ancestor(parents, unit_id, local_name="attachment") is not None
        or _ancestor(parents, unit_id, local_name="annex") is not None
    ):
        return None
    match = match_fi_date(text, forms={FiDateForm.DOTTED})
    if (
        match is None
        or match.form is not FiDateForm.DOTTED
        or match.end != len(text)
        or match.start <= 0
    ):
        return None
    place = text[: match.start]
    if not place.endswith(" ") or place.endswith("  "):
        return None
    place = place[:-1]
    if (
        not place
        or place != place.strip()
        or not place[0].isupper()
        or "  " in place
        or any(not (character.isalpha() or character in " -'.") for character in place)
    ):
        return None
    return ReusableSigningIssuanceEvidence(place=place, issued_on=match.value)


def propose_reusable_documentary_evidence_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    section_eid: str | None,
    channel: "CoverageChannel",
    text: str,
    work_id: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> ReusableDocumentaryEvidence | None:
    """Nominate one shape-keyed documentary value, or None when unsupported."""

    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        CoverageChannel,
    )

    if section_eid is not None or channel is not CoverageChannel.ELEMENT_TEXT:
        return None
    parents = _parents(units) if _source_parents is None else _source_parents
    identity = _document_identity(
        units,
        parents,
        unit_id=unit_id,
        text=text,
        work_id=work_id,
    )
    if identity is not None:
        return identity
    return _signing_issuance(
        units,
        parents,
        unit_id=unit_id,
        text=text,
    )


def check_reusable_documentary_evidence_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    value: _UnvalidatedReusableDocumentaryEvidence,
    *,
    unit_id: str,
    section_eid: str | None,
    channel: "CoverageChannel",
    text: str,
    work_id: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> bool | None:
    """Recompute the proposal and compare typed values.

    ``None`` means the unit is not a reusable documentary slot. ``False`` means
    it is a slot but the submitted value is missing or different.
    """

    proposed = propose_reusable_documentary_evidence_in_units(
        units,
        unit_id=unit_id,
        section_eid=section_eid,
        channel=channel,
        text=text,
        work_id=work_id,
        _source_parents=_source_parents,
    )
    if proposed is None:
        return None
    return (
        reusable_documentary_evidence_species_holds(value)
        and value == proposed
    )
