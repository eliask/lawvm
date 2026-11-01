"""Operative §§2–4 and §8 constructions. Not an FPCP account discharge."""

import re
from pathlib import Path

from lawvm.finland.enactment_genesis.operative_source_construction import (
    ORIGINAL_REVISION_ID,
    ORIGINAL_WORK_ID,
    SEC2_CITE,
    SEC2_EID,
    SEC2_GROUPING_RETAINED,
    SEC2_TEMPORAL_RETAINED,
    SEC2_TEXT,
    SEC2_UNIT,
    SEC3_EID,
    SEC3_GRANT_YEAR,
    SEC3_GROUPING_RETAINED,
    SEC3_TEMPORAL_RETAINED,
    SEC3_TEXT,
    SEC3_UNIT,
    SEC4_CITE,
    SEC4_EID,
    SEC4_GROUPING_RETAINED,
    SEC4_TEMPORAL_RETAINED,
    SEC4_TEXT,
    SEC4_UNIT,
    SEC8_EID,
    SEC8_GROUPING_RETAINED,
    SEC8_TEMPORAL_RETAINED,
    SEC8_TEXT,
    SEC8_UNIT,
    operative_relations_in_units,
    sec2_partition,
    sec3_partition,
    sec4_partition,
    sec8_partition,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
)
from lawvm.finland.fi_dates import FiDateForm, match_fi_date
from lawvm.finland.references.ref_mention_extractor import (
    PlainTextStatuteCitationRecognizer,
)


def _unit(unit_id, local_name, text, children=(), attributes=()):
    return FinlandFrozenSyntaxUnit(
        unit_id=unit_id,
        kind=FrozenSyntaxUnitKind.ELEMENT,
        namespace_uri="http://docs.oasis-open.org/legaldocml/ns/akn/3.0",
        local_name=local_name,
        attributes=attributes,
        text=text,
        tail=None,
        children=children,
        source_path="",
        document_order_index=0,
    )


def _tree(unit_id, text, section_eid):
    leaf = _unit(unit_id, "p", text)
    content = _unit(unit_id.rsplit("/", 1)[0], "content", None, children=(leaf,))
    subsection = _unit(
        section_eid + "_sub",
        "subsection",
        None,
        children=(content,),
        attributes=(("eId", f"{section_eid}__subsec_1"),),
    )
    section = _unit(
        section_eid,
        "section",
        None,
        children=(subsection,),
        attributes=(("eId", section_eid),),
    )
    wrapper = _unit(
        "u://0/3/0",
        "hcontainer",
        None,
        children=(section,),
        attributes=(("name", "statuteProvisionsWrapper"),),
    )
    body = _unit("u://0/3", "body", None, children=(wrapper,))
    act = _unit(
        "u://0",
        "act",
        None,
        children=(body,),
        attributes=(("contains", "originalVersion"), ("name", "main")),
    )
    units = {}

    def walk(unit):
        units[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    walk(act)
    return units


def _relations(units, text, unit_id, section_eid, **overrides):
    values = {
        "unit_id": unit_id,
        "section_eid": section_eid,
        "channel": "element_text",
        "text": text,
        "work_id": ORIGINAL_WORK_ID,
        "revision_id": ORIGINAL_REVISION_ID,
    }
    values.update(overrides)
    return operative_relations_in_units(units, **values)


def test_sec2_keeps_the_area_grant_past_the_citation():
    assert len(SEC2_TEXT) == 318
    assert sec2_partition(SEC2_TEXT)
    changed = SEC2_TEXT.replace("AB ja C", "DE")
    assert PlainTextStatuteCitationRecognizer().scan_text(changed)[0].surface_text == SEC2_CITE
    assert not sec2_partition(changed)
    assert not sec2_partition(SEC2_CITE)
    relation = _relations(_tree(SEC2_UNIT, SEC2_TEXT, SEC2_EID), SEC2_TEXT, SEC2_UNIT, SEC2_EID)
    assert relation is not None
    assert relation.temporal_retained_id == SEC2_TEMPORAL_RETAINED
    assert relation.grouping_retained_id == SEC2_GROUPING_RETAINED
    assert relation.temporal_retained_id != relation.grouping_retained_id


def test_sec3_grant_year_is_a_possession_condition():
    assert len(SEC3_TEXT) == 606
    assert SEC3_GRANT_YEAR in SEC3_TEXT
    assert match_fi_date(SEC3_TEXT, forms={FiDateForm.DOTTED}) is None
    assert sec3_partition(SEC3_TEXT)
    moved = SEC3_TEXT.replace(
        "aktiiviviljelijän hallinnassa tuen myöntämistä koskevana vuonna",
        "tuen myöntämistä koskevana vuonna aktiiviviljelijän hallinnassa",
    )
    assert not sec3_partition(moved)
    commenced = SEC3_TEXT + " tulee voimaan 31 päivänä tammikuuta 2023"
    assert not sec3_partition(commenced)
    relation = _relations(_tree(SEC3_UNIT, SEC3_TEXT, SEC3_EID), SEC3_TEXT, SEC3_UNIT, SEC3_EID)
    assert relation is not None
    assert relation.temporal_retained_id == SEC3_TEMPORAL_RETAINED
    assert relation.grouping_retained_id == SEC3_GROUPING_RETAINED


def test_sec4_payment_quantities_are_not_the_citation():
    assert len(SEC4_TEXT) == 671
    assert sec4_partition(SEC4_TEXT)
    without_tail = SEC4_TEXT[: SEC4_TEXT.find(SEC4_CITE) + len(SEC4_CITE)]
    assert PlainTextStatuteCitationRecognizer().scan_text(SEC4_TEXT)[0].surface_text == SEC4_CITE
    assert not sec4_partition(without_tail)
    replaced = SEC4_TEXT.replace("kolmella", "kahdella")
    assert not sec4_partition(replaced)
    relation = _relations(_tree(SEC4_UNIT, SEC4_TEXT, SEC4_EID), SEC4_TEXT, SEC4_UNIT, SEC4_EID)
    assert relation is not None
    assert relation.temporal_retained_id == SEC4_TEMPORAL_RETAINED
    assert relation.grouping_retained_id == SEC4_GROUPING_RETAINED


def test_sec8_proviso_keeps_the_decision_unresolved():
    assert len(SEC8_TEXT) == 116
    assert sec8_partition(SEC8_TEXT)
    assert not PlainTextStatuteCitationRecognizer().scan_text(SEC8_TEXT)
    plan = SEC8_TEXT.replace(
        "sitä koskevasta päätöksestä",
        "strategiasuunnitelmaa vuosille 2023–2027",
    )
    assert not sec8_partition(plan)
    assert not sec8_partition(SEC8_TEXT + " tulee voimaan")
    cued = SEC8_TEXT.replace("myönnetään", "myönnetään edellyttäen")
    assert not sec8_partition(cued)
    relation = _relations(_tree(SEC8_UNIT, SEC8_TEXT, SEC8_EID), SEC8_TEXT, SEC8_UNIT, SEC8_EID)
    assert relation is not None
    assert relation.temporal_retained_id == SEC8_TEMPORAL_RETAINED
    assert relation.grouping_retained_id == SEC8_GROUPING_RETAINED
    assert (
        _relations(
            _tree(SEC8_UNIT, SEC8_TEXT, SEC8_EID),
            SEC8_TEXT,
            SEC8_UNIT,
            "sec_1",
        )
        is None
    )
    assert (
        _relations(
            _tree(SEC8_UNIT, SEC8_TEXT, SEC8_EID),
            SEC8_TEXT,
            SEC8_UNIT,
            SEC8_EID,
            work_id="2024/1",
        )
        is None
    )


def test_native_operative_paragraphs_match_the_constructions():
    from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
        index_syntax_units,
    )
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )

    _bss, _payload, revision_id = _bss_and_bytes_for_work("2023/127")
    request, _genesis = _genesis_for_produced_bss(_bss, _payload, revision_id)
    binding = next(
        item for item in request.revision_syntax_bindings if item.revision_id == revision_id and item.syntax is not None
    )
    units = index_syntax_units(binding.syntax)
    expected = (
        (SEC2_UNIT, SEC2_EID, SEC2_TEXT, SEC2_TEMPORAL_RETAINED, SEC2_GROUPING_RETAINED),
        (SEC3_UNIT, SEC3_EID, SEC3_TEXT, SEC3_TEMPORAL_RETAINED, SEC3_GROUPING_RETAINED),
        (SEC4_UNIT, SEC4_EID, SEC4_TEXT, SEC4_TEMPORAL_RETAINED, SEC4_GROUPING_RETAINED),
        (SEC8_UNIT, SEC8_EID, SEC8_TEXT, SEC8_TEMPORAL_RETAINED, SEC8_GROUPING_RETAINED),
    )
    for unit_id, eid, text, temporal_id, grouping_id in expected:
        assert units[unit_id].text == text
        relation = operative_relations_in_units(
            units,
            unit_id=unit_id,
            section_eid=eid,
            channel="element_text",
            text=text,
            work_id=request.work_id,
            revision_id=revision_id,
        )
        assert relation is not None
        assert relation.temporal_retained_id == temporal_id
        assert relation.grouping_retained_id == grouping_id


def test_reviewed_content_revision_is_admitted_exactly():
    """The reviewed content id is the same source. A prefix is not."""
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_DIGEST,
        ORIGINAL_ENACTMENT_REVISION_ID,
    )

    pins = (
        (SEC2_UNIT, SEC2_EID, SEC2_TEXT, SEC2_TEMPORAL_RETAINED, SEC2_GROUPING_RETAINED),
        (SEC3_UNIT, SEC3_EID, SEC3_TEXT, SEC3_TEMPORAL_RETAINED, SEC3_GROUPING_RETAINED),
        (SEC4_UNIT, SEC4_EID, SEC4_TEXT, SEC4_TEMPORAL_RETAINED, SEC4_GROUPING_RETAINED),
        (SEC8_UNIT, SEC8_EID, SEC8_TEXT, SEC8_TEMPORAL_RETAINED, SEC8_GROUPING_RETAINED),
    )
    for unit_id, eid, text, temporal_id, grouping_id in pins:
        relation = _relations(
            _tree(unit_id, text, eid),
            text,
            unit_id,
            eid,
            revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
        )
        assert relation is not None
        assert relation.temporal_retained_id == temporal_id
        assert relation.grouping_retained_id == grouping_id
    foreign_digest = "0" * 64
    assert foreign_digest != ORIGINAL_ENACTMENT_DIGEST
    units = _tree(SEC2_UNIT, SEC2_TEXT, SEC2_EID)
    assert (
        _relations(
            units,
            SEC2_TEXT,
            SEC2_UNIT,
            SEC2_EID,
            revision_id=f"fi_farchive_content:{foreign_digest}",
        )
        is None
    )
    assert (
        _relations(
            units,
            SEC2_TEXT,
            SEC2_UNIT,
            SEC2_EID,
            revision_id="fi_farchive_content:7e63b4f72a67c558",
        )
        is None
    )
    assert (
        _relations(
            units,
            SEC2_TEXT,
            SEC2_UNIT,
            SEC2_EID,
            revision_id=ORIGINAL_ENACTMENT_REVISION_ID[:-1],
        )
        is None
    )
    assert (
        _relations(
            units,
            SEC2_TEXT,
            SEC2_UNIT,
            SEC2_EID,
            revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
            work_id="2024/1",
        )
        is None
    )


def test_exact_source_qualification_does_not_admit_2024_716():
    """2024/716 is a different real statute and is not admitted.

    The frozen paragraph strings are absent from that statute. Every
    paragraph call uses this work and revision, so the refusal is the work
    gate. The graft presents the frozen §3 text under that work and is still
    refused. The loop is not a partition sweep of 2024/716 wording.
    """
    from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
        index_syntax_units,
    )
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )

    _bss, payload, revision_id = _bss_and_bytes_for_work("2024/716")
    request, _genesis = _genesis_for_produced_bss(_bss, payload, revision_id)
    assert request.work_id == "2024/716"
    assert revision_id != ORIGINAL_REVISION_ID
    binding = next(
        item for item in request.revision_syntax_bindings if item.revision_id == revision_id and item.syntax is not None
    )
    units = index_syntax_units(binding.syntax)
    texts = [unit.text for unit in units.values() if unit.text]
    assert SEC2_TEXT not in texts
    assert SEC3_TEXT not in texts
    assert SEC4_TEXT not in texts
    assert SEC8_TEXT not in texts
    examined = 0
    for unit in units.values():
        if unit.local_name != "p" or not unit.text:
            continue
        examined += 1
        assert (
            operative_relations_in_units(
                units,
                unit_id=unit.unit_id,
                section_eid="sec_2",
                channel="element_text",
                text=unit.text,
                work_id=request.work_id,
                revision_id=revision_id,
            )
            is None
        )
    assert examined > 0
    assert (
        operative_relations_in_units(
            _tree(SEC3_UNIT, SEC3_TEXT, SEC3_EID),
            unit_id=SEC3_UNIT,
            section_eid=SEC3_EID,
            channel="element_text",
            text=SEC3_TEXT,
            work_id="2024/716",
            revision_id=revision_id,
        )
        is None
    )


def test_exact_source_scaffolds_are_labeled_and_not_copied() -> None:
    root = Path("src/lawvm/finland")
    found = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if re.search(r"^ORIGINAL_WORK_ID\s*=", path.read_text(encoding="utf-8"), re.M)
    )
    assert found == [
        "enactment_genesis/furniture_source_construction.py",
        "enactment_genesis/operative_source_construction.py",
    ]
    for relative in found:
        text = (root / relative).read_text(encoding="utf-8")
        docstring = text.split('"""', 2)[1]
        assert "Temporary exact-source qualification" in docstring
        assert "Replacement criterion:" in docstring
