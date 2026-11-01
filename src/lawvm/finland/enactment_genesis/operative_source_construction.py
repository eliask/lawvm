"""Temporary exact-source qualification for original Finlex 2023/127 §§2–4 and §8.

This module binds that revision, those atoms, and their frozen paragraph
text to dispositions decided for this source. Downstream accounting can be
exercised on a completely qualified example. The positive result is evidence
about this source and that path. It is not a reusable construction, and it
is not evidence that Finnish legal language compiles in general.

The recognizer is qualified on this revision's frozen paragraph text, unit
paths, and ids. It is not a general Finnish-language grammar. A different
statute, including one with similar compensation wording, is not admitted.
Admission of this source does not establish that a semantically equivalent
paraphrase would be understood. A generality claim needs a materially
different real positive witness.

Do not copy this module for another statute.

Replacement criterion: replace these hardcoded paragraph classifications
with reusable source-construction rules for the same family, or with
reviewed adjudication evidence bound to this revision and these atoms.
Keep the exact-source tests, including the refusal of 2024/716, as
regressions.

T, as the FPCP producer admits it, is a fixed-date commencement of the
instrument. On this revision that commencement is §9 on 2023-01-31. These
four paragraphs are domain conditions of the compensation rule. They are
not commencement occurrences, and they name no genesis-fragment member.

The statute-citation recognizer binds an anchor when one is present. The
anchor is not the paragraph. The account admits these witnesses as further
records on the source-construction profile. This module does not mint a
temporal occurrence, resolve an external decree or Commission decision, or
decide whether any farmer is paid.

Once the paragraph is required to equal its frozen text, a second length
check or a lexical scan of that same text adds no further meaning.
"""

from dataclasses import dataclass

from lawvm.finland.exact_source_topology.syntax import FinlandFrozenSyntaxUnit
from lawvm.finland.references.ref_mention_extractor import (
    PlainTextStatuteCitationRecognizer,
)

ORIGINAL_WORK_ID = "2023/127"
ORIGINAL_REVISION_ID = "rev:farchive:2023/127:7e63b4f72a67c558"

FPCP_DOMAIN_CONDITION_NO_TEXT_STATE_COMMENCEMENT_V1 = "fpcp_domain_condition_no_text_state_commencement_v1"
FPCP_OPERATIVE_NO_GENESIS_MEMBER_EDGE_V1 = "fpcp_operative_no_genesis_member_edge_v1"
OPERATIVE_FAMILY_ID = "fi.fpcp.operative_domain_condition.v1"

SEC2_UNIT = "u://0/3/0/1/2/0/0"
SEC2_EID = "sec_2"
SEC2_CITE = "asetuksen (1379/2022)"
SEC2_STATUTE_ID = "2022/1379"
SEC2_TAIL = " liitteessä 1 tarkoitetuilla tukialueilla AB ja C. "
SEC2_TEXT = (
    "Luonnonhaittakorvausta myönnetään eräiden maaseudun kehittämisen "
    "korvauksien, suorien viljelijätukien ja maa- ja puutarhatalouden "
    "kansallisten tukien korvaus- ja tukialueista ja niiden saaristoksi "
    "luettavista osa-alueista annetun valtioneuvoston " + SEC2_CITE + SEC2_TAIL
)
SEC2_TEMPORAL_RETAINED = "domain_condition_support_areas_ab_c_v1"
SEC2_GROUPING_RETAINED = "no_genesis_member_edge_support_areas_v1"

SEC3_UNIT = "u://0/3/0/2/2/0/0"
SEC3_EID = "sec_3"
SEC3_CITE = "asetuksen (77/2023)"
SEC3_STATUTE_ID = "2023/77"
SEC3_FIRST = (
    "Luonnonhaittakorvausta voidaan myöntää eräiden maatalouden "
    "pinta-alaperusteisten tukien myöntämisen yleisistä edellytyksistä "
    "annetun valtioneuvoston " + SEC3_CITE + " 14 §:ssä tarkoitetusta korvauskelpoisesta alasta."
)
SEC3_POSSESSION = "aktiiviviljelijän hallinnassa"
SEC3_GRANT_YEAR = "tuen myöntämistä koskevana vuonna"
SEC3_DEADLINE = "viimeistään sinä päivänä"
SEC3_SECOND = (
    "Luonnonhaittakorvausta voidaan myöntää luonnonhaittakorvaukseen "
    "oikeuttavasta maatalousmaasta, joka on ilmoitettu tukihakemuksella "
    "Ruokaviraston määräämällä tavalla ja joka on "
    + SEC3_POSSESSION
    + " "
    + SEC3_GRANT_YEAR
    + " "
    + SEC3_DEADLINE
    + ", jolloin Euroopan unionin pinta-alaperusteisia viljelijätukia "
    "koskeva vuosittainen tukihakemus voidaan viimeistään jättää."
)
SEC3_TEXT = SEC3_FIRST + " " + SEC3_SECOND
SEC3_TEMPORAL_RETAINED = "domain_condition_eligibility_grant_year_v1"
SEC3_GROUPING_RETAINED = "no_genesis_member_edge_eligibility_v1"

SEC4_UNIT = "u://0/3/0/3/2/0/0"
SEC4_EID = "sec_4"
SEC4_CITE = "asetuksen (1384/2022)"
SEC4_STATUTE_ID = "2022/1384"
SEC4_PAYMENT = "Luonnonhaittakorvausta voidaan maksaa luonnonhaittakorvaukseen oikeuttavasta maatalousmaasta."
SEC4_LIMIT = (
    "Kesannon ja luonnonhoitonurmien osuus maatilan korvauskelpoisesta "
    "maankäyttölajltaan peltoa olevasta alasta voi olla enintään 25 prosenttia."
)
SEC4_EXCLUSION = (
    "Edellä mainitussa osuudessa ei oteta huomioon Euroopan unionin ja "
    "kansallisten viljelijätukien hyvän maatalouden ja ympäristön "
    "vaatimuksista annetun valtioneuvoston " + SEC4_CITE + " 11 §:ssä tarkoitettuja tuottamattomia aloja."
)
SEC4_CALCULATION = (
    "Jos osuus on tätä suurempi, kesannosta ja luonnonhoitonurmista voidaan "
    "kuitenkin maksaa korvausta siitä alasta, joka saadaan jakamalla maatilan "
    "muiden korvaukseen oikeuttavien peltoalojen summa kolmella."
)
SEC4_TEXT = SEC4_PAYMENT + " " + SEC4_LIMIT + " " + SEC4_EXCLUSION + " " + SEC4_CALCULATION + " "
SEC4_TEMPORAL_RETAINED = "domain_condition_payment_share_calculation_v1"
SEC4_GROUPING_RETAINED = "no_genesis_member_edge_payment_calculation_v1"

SEC8_UNIT = "u://0/3/0/7/2/0/0"
SEC8_EID = "sec_8"
SEC8_GRANT = "Tässä asetuksessa tarkoitettu korvaus myönnetään"
SEC8_PROVISO = "jollei Euroopan komission sitä koskevasta päätöksestä muuta johdu."
SEC8_TEXT = SEC8_GRANT + ", " + SEC8_PROVISO
SEC8_TEMPORAL_RETAINED = "domain_condition_commission_proviso_unresolved_v1"
SEC8_GROUPING_RETAINED = "no_genesis_member_edge_commission_proviso_v1"

OPERATIVE_RETAINED_IDS = frozenset(
    {
        SEC2_TEMPORAL_RETAINED,
        SEC2_GROUPING_RETAINED,
        SEC3_TEMPORAL_RETAINED,
        SEC3_GROUPING_RETAINED,
        SEC4_TEMPORAL_RETAINED,
        SEC4_GROUPING_RETAINED,
        SEC8_TEMPORAL_RETAINED,
        SEC8_GROUPING_RETAINED,
    }
)
OPERATIVE_RULE_IDS = frozenset(
    {
        FPCP_DOMAIN_CONDITION_NO_TEXT_STATE_COMMENCEMENT_V1,
        FPCP_OPERATIVE_NO_GENESIS_MEMBER_EDGE_V1,
    }
)


@dataclass(frozen=True, slots=True)
class OperativeRelations:
    """Domain condition kept on T, and the separate no-member-edge witness on G."""

    temporal_rule_id: str
    temporal_retained_id: str
    grouping_rule_id: str
    grouping_retained_id: str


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
        if name == key or name.endswith(key):
            return value
    return None


def _ancestor_eid(
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
    *,
    local_name: str,
    eid: str,
) -> bool:
    seen: set[str] = set()
    current = parents.get(unit_id)
    while current is not None and current.unit_id not in seen:
        seen.add(current.unit_id)
        if current.local_name == local_name and _attribute(current, "eId") == eid:
            return True
        current = parents.get(current.unit_id)
    return False


def _under_original_statute_provisions(
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
) -> bool:
    seen: set[str] = set()
    current = parents.get(unit_id)
    wrapper = False
    original = False
    while current is not None and current.unit_id not in seen:
        seen.add(current.unit_id)
        if current.local_name == "hcontainer" and _attribute(current, "name") == "statuteProvisionsWrapper":
            wrapper = True
        if current.local_name == "act" and _attribute(current, "contains") == "originalVersion":
            original = True
        current = parents.get(current.unit_id)
    return wrapper and original


def _unique(text: str, part: str) -> int | None:
    start = text.find(part)
    if start < 0 or text.find(part, start + 1) >= 0:
        return None
    return start


def _citation(
    text: str,
    *,
    surface: str,
    statute_id: str,
    section_label: str,
) -> tuple[int, int] | None:
    hits = PlainTextStatuteCitationRecognizer().scan_text(text)
    matched = [
        hit
        for hit in hits
        if hit.surface_text == surface and hit.statute_id == statute_id and hit.section_label == section_label
    ]
    if len(hits) != 1 or len(matched) != 1:
        return None
    start = _unique(text, surface)
    if start is None:
        return None
    return start, start + len(surface)


def sec2_partition(text: str) -> bool:
    """Whole §2 grant, including the trailing space and the annex tail."""

    if text != SEC2_TEXT:
        return False
    slot = _citation(text, surface=SEC2_CITE, statute_id=SEC2_STATUTE_ID, section_label="")
    if slot is None:
        return False
    start, end = slot
    return (
        text.startswith("Luonnonhaittakorvausta myönnetään ")
        and text[end:] == SEC2_TAIL
        and text[:start].endswith("valtioneuvoston ")
        and "AB ja C." in SEC2_TAIL
    )


def sec3_partition(text: str) -> bool:
    """Whole §3 eligibility sentence. The grant year stays inside possession."""

    if text != SEC3_TEXT:
        return False
    slot = _citation(text, surface=SEC3_CITE, statute_id=SEC3_STATUTE_ID, section_label="14")
    if slot is None or not text.startswith(SEC3_FIRST + " "):
        return False
    _start, end = slot
    if not text[end:].startswith(" 14 §:ssä tarkoitetusta korvauskelpoisesta alasta. "):
        return False
    possession = _unique(text, SEC3_POSSESSION)
    year = _unique(text, SEC3_GRANT_YEAR)
    deadline = _unique(text, SEC3_DEADLINE)
    if possession is None or year is None or deadline is None:
        return False
    return year == possession + len(SEC3_POSSESSION) + 1 and deadline == year + len(SEC3_GRANT_YEAR) + 1 and year > end


def sec4_partition(text: str) -> bool:
    """Whole §4 payment condition, including limit, exclusion, and one-third."""

    if text != SEC4_TEXT:
        return False
    slot = _citation(text, surface=SEC4_CITE, statute_id=SEC4_STATUTE_ID, section_label="11")
    if slot is None:
        return False
    start, end = slot
    exclusion_at = text.find(SEC4_EXCLUSION)
    return (
        text == SEC4_PAYMENT + " " + SEC4_LIMIT + " " + SEC4_EXCLUSION + " " + SEC4_CALCULATION + " "
        and exclusion_at <= start
        and end <= exclusion_at + len(SEC4_EXCLUSION)
        and SEC4_CITE not in SEC4_PAYMENT
        and SEC4_CITE not in SEC4_LIMIT
        and SEC4_CITE not in SEC4_CALCULATION
        and _unique(text, "enintään 25 prosenttia") is not None
        and _unique(text, "jakamalla") is not None
        and text.endswith("kolmella. ")
    )


def sec8_partition(text: str) -> bool:
    """Whole §8 proviso. The Commission decision stays unidentified."""

    if text != SEC8_TEXT:
        return False
    if PlainTextStatuteCitationRecognizer().scan_text(text):
        return False
    if _unique(text, SEC8_PROVISO) is None or not text.startswith(SEC8_GRANT + ", "):
        return False
    return "(" not in text and ")" not in text


def _leaf_context(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    text: str,
    section_eid: str,
    subsection_eid: str,
) -> bool:
    unit = units.get(unit_id)
    if unit is None or unit.local_name != "p" or unit.text != text or unit.children:
        return False
    parent = parents.get(unit_id)
    if (
        parent is None
        or parent.local_name != "content"
        or len(parent.children) != 1
        or parent.children[0].unit_id != unit_id
    ):
        return False
    return (
        _ancestor_eid(parents, unit_id, local_name="subsection", eid=subsection_eid)
        and _ancestor_eid(parents, unit_id, local_name="section", eid=section_eid)
        and _under_original_statute_provisions(parents, unit_id)
    )


def _relations(temporal_retained: str, grouping_retained: str) -> OperativeRelations:
    return OperativeRelations(
        temporal_rule_id=FPCP_DOMAIN_CONDITION_NO_TEXT_STATE_COMMENCEMENT_V1,
        temporal_retained_id=temporal_retained,
        grouping_rule_id=FPCP_OPERATIVE_NO_GENESIS_MEMBER_EDGE_V1,
        grouping_retained_id=grouping_retained,
    )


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


def operative_relations_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    section_eid: str | None,
    channel: str,
    text: str,
    work_id: str,
    revision_id: str,
) -> OperativeRelations | None:
    """Both relation witnesses for one operative leaf, or None.

    The gate is the original 2023/127 work and one of the two exact revision
    ids for that source. Another work, another content id, or a shortened
    prefix is refused before any paragraph constant is consulted. The two
    retained ids differ. A miss does not classify the paragraph as having
    no legal content.
    """

    if not _admits_original_source(work_id, revision_id):
        return None
    if channel != "element_text" or section_eid is None:
        return None
    parents = _parents(units)
    found: list[OperativeRelations] = []
    candidates = (
        (SEC2_UNIT, SEC2_EID, SEC2_TEXT, sec2_partition, SEC2_TEMPORAL_RETAINED, SEC2_GROUPING_RETAINED),
        (SEC3_UNIT, SEC3_EID, SEC3_TEXT, sec3_partition, SEC3_TEMPORAL_RETAINED, SEC3_GROUPING_RETAINED),
        (SEC4_UNIT, SEC4_EID, SEC4_TEXT, sec4_partition, SEC4_TEMPORAL_RETAINED, SEC4_GROUPING_RETAINED),
        (SEC8_UNIT, SEC8_EID, SEC8_TEXT, sec8_partition, SEC8_TEMPORAL_RETAINED, SEC8_GROUPING_RETAINED),
    )
    for pin, eid, pin_text, partition, temporal_retained, grouping_retained in candidates:
        if (
            unit_id == pin
            and section_eid == eid
            and text == pin_text
            and partition(text)
            and _leaf_context(
                units,
                parents,
                unit_id=unit_id,
                text=text,
                section_eid=eid,
                subsection_eid=f"{eid}__subsec_1",
            )
        ):
            found.append(_relations(temporal_retained, grouping_retained))
    if len(found) != 1:
        return None
    relation = found[0]
    if relation.temporal_retained_id == relation.grouping_retained_id:
        return None
    return relation
