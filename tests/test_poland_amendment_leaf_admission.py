"""Marked Polish leaves the parser would lower wrongly stay residuals.

An exact ``dotychczasowy`` renumber is still handed to the parser.  The
production entry is ``compile_poland_archive_pilot``; the archived witness
is read through ``extract_poland_amendment_clauses_from_archive``.
"""

import json
from pathlib import Path

import pytest

from lawvm.core import tree_ops
from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum
from lawvm.poland.amendment_parser import POLAND_GOVERNING_CHAPEAU_UNPROVED
from lawvm.poland.archive_pilot import (
    PLArchivePilotDisposition,
    PLExtractionUnitDisposition,
    POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED,
    compile_poland_archive_pilot,
    extract_poland_amendment_clauses_from_archive,
)
from lawvm.poland.eli_api import official_journal_landing_locator
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.replay import replay_poland_operations
from lawvm.poland.structural_source import (
    build_poland_structural_ir,
    parse_poland_structure_bytes,
)

_ARCHIVE = Path("data/poland.farchive")
_SENATU = "w art. 2 po wyrazie „Senatu” wstawia się wyrazy „i Sądu”"
_LIST = "ust. 3 i 4 otrzymują brzmienie: „3. A.” „4. B.”"
_RENUMBER = "b) dotychczasowy ust. 2 oznacza się jako ust. 3;"
_RENAMED_POINT = "dotychczasowy pkt 5.2 „Strefa” oznacza się jako pkt 5.3 „Nowa strefa”;"
_PERIOD = "3) dotychczasowy ust. 3 oznacza się jako ust. 2."
_INSERT = "1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. inserted ”;"


class _Archive:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads

    def get(self, locator: str) -> bytes | None:
        return self.payloads.get(locator)


def _metadata(publication_id: str, *, target_id: str | None = None) -> bytes:
    publisher, year, position = publication_id.split("/")
    row: dict[str, object] = {
        "ELI": publication_id,
        "address": f"W{publisher}{year}{int(position):05d}",
        "announcementDate": "2024-01-01",
        "changeDate": "2024-01-02",
        "displayAddress": f"Dz.U. {year} poz. {position}",
        "pos": int(position),
        "publisher": publisher,
        "promulgation": "2024-01-03",
        "title": "Ustawa testowa",
        "type": "Ustawa",
        "year": int(year),
        "texts": [{"fileName": "text.html", "type": "H"}],
    }
    if target_id is not None:
        row["references"] = {"Akty zmienione": [{"id": target_id}]}
    return json.dumps(row, ensure_ascii=False).encode("utf-8")


def _pilot_archive() -> _Archive:
    source = "DU/2011/676"
    target = "DU/2000/718"
    source_base = f"https://api.sejm.gov.pl/eli/acts/{source}"
    target_base = f"https://api.sejm.gov.pl/eli/acts/{target}"
    leaves = (
        ("arti_1-pint_1", _INSERT),
        ("arti_1-pint_3", _SENATU),
        ("arti_1-pint_4", _LIST),
        ("arti_1-pint_5", _PERIOD),
        ("arti_1-pint_7", _RENAMED_POINT),
        ("arti_1-pint_6", "Przepisy wprowadzające nie zmieniają ustawy."),
    )
    structure = [
        {
            "id": "part_1",
            "type": "part",
            "title": "Treść ustawy",
            "children": [
                {
                    "id": "arti_1",
                    "type": "arti",
                    "name": "1",
                    "title": "Art. 1.",
                    "children": [
                        {"id": element_id, "type": "pint", "name": element_id.rsplit("_", 1)[-1]}
                        for element_id, _text in leaves
                    ] + [{
                        "id": "arti_1-pint_2", "type": "pint", "name": "2", "title": "2)",
                        "children": [{"id": "arti_1-pint_2-lett_b", "type": "lett", "name": "b", "title": "b)"}],
                    }],
                }
            ],
        }
    ]
    html = "<div id='arti_1'>Art. 1." + "".join(
        f"<div id='{element_id}'>{text}</div>" for element_id, text in leaves
    ) + f"<div id='arti_1-pint_2'>2) w art. 6: <div id='arti_1-pint_2-lett_b'>{_RENUMBER}</div></div></div>"
    target_structure = [
        {
            "id": "part_1",
            "type": "part",
            "title": "Treść ustawy",
            "children": [
                {
                    "id": "arti_2",
                    "type": "arti",
                    "name": "2",
                    "title": "Art. 2.",
                    "children": [],
                }
            ],
        }
    ]
    landing = official_journal_landing_locator(PLPublicationRef.parse(source))
    official_pdf = f"{landing}/D2011117067601.pdf"
    return _Archive(
        {
            source_base: _metadata(source, target_id=target),
            source_base + "/struct": json.dumps(structure, ensure_ascii=False).encode("utf-8"),
            source_base + "/text.html": html.encode("utf-8"),
            source_base + "/text.pdf": b"%PDF-1.7 source",
            target_base: _metadata(target),
            target_base + "/struct": json.dumps(target_structure).encode("utf-8"),
            target_base + "/text.html": b"<div id='arti_2'>Art. 2. Existing.</div>",
            landing: f"<a href='{official_pdf}'>official</a>".encode(),
            official_pdf: b"%PDF-1.7 source",
        }
    )


def _leaf(report, text: str):
    matches = [unit for unit in report.extraction.units if unit.text == text]
    assert len(matches) == 1
    return matches[0]


def _patch_match(operation) -> str:
    patch = operation.text_patch
    if patch is None or patch.selector is None:
        return ""
    return patch.selector.match_text or ""


@pytest.mark.parametrize("strict", [False, True])
def test_unproved_leaves_stay_residual_when_word_insertion_is_admitted(strict: bool) -> None:
    report = compile_poland_archive_pilot(
        _pilot_archive(),
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
        strict=strict,
    )

    assert report.extraction is not None
    assert report.compilation is not None
    senatu = _leaf(report, _SENATU)
    listed = _leaf(report, _LIST)
    period = _leaf(report, _PERIOD)
    renumber = _leaf(report, _RENUMBER)
    inserted = _leaf(report, _INSERT)
    benign = _leaf(report, "Przepisy wprowadzające nie zmieniają ustawy.")
    assert senatu.disposition is PLExtractionUnitDisposition.CLAUSE
    assert listed.disposition is PLExtractionUnitDisposition.RESIDUAL
    assert period.disposition is PLExtractionUnitDisposition.RESIDUAL
    assert listed.rule_id == period.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
    assert renumber.disposition is PLExtractionUnitDisposition.CLAUSE
    assert inserted.disposition is PLExtractionUnitDisposition.CLAUSE
    assert benign.disposition is PLExtractionUnitDisposition.BENIGN
    withheld = [
        item
        for item in report.residuals
        if item.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
    ]
    assert len(withheld) == 3
    assert all(item.blocking for item in withheld)
    snippets = {item.snippet for item in withheld}
    assert _LIST in snippets
    assert _PERIOD in snippets
    assert _RENAMED_POINT in snippets

    operations = report.compilation.lowered.operations
    assert [operation.action for operation in operations] == [
        StructuralAction.INSERT,
        StructuralAction.TEXT_PATCH,
        StructuralAction.RENUMBER,
    ]
    assert operations[2].target.path[-1][1] == "2"
    assert operations[2].destination is not None
    assert operations[2].destination.path[-1][1] == "3"
    assert _patch_match(operations[1]) == "Senatu"
    assert operations[1].text_patch is not None
    assert operations[1].text_patch.kind is TextPatchKindEnum.REPLACE
    assert operations[1].text_patch.replacement == "Senatu i Sądu"
    assert all(
        "3. A." not in (operation.payload.text if operation.payload is not None else "")
        for operation in operations
    )


def test_archived_leaves_preserve_distinct_unproved_source_relations() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        listed = extract_poland_amendment_clauses_from_archive(
            archive,
            source_work_id="DU/1927/298",
            target_work_id="DU/1921/491",
        )
        inserted = extract_poland_amendment_clauses_from_archive(
            archive,
            source_work_id="DU/1933/247",
            target_work_id="DU/1921/447",
        )
        renumbered = extract_poland_amendment_clauses_from_archive(
            archive,
            source_work_id="DU/1958/5",
            target_work_id="DU/1949/40",
        )

    list_units = [
        unit
        for unit in listed.units
        if unit.disposition is not PLExtractionUnitDisposition.CONTEXT
        and "a) ust. 1 i 2 otrzymują brzmienie" in unit.text
    ]
    assert list_units
    assert all(unit.disposition is PLExtractionUnitDisposition.RESIDUAL for unit in list_units)
    assert all(unit.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED for unit in list_units)
    list_snippets = [
        item.snippet
        for item in listed.residuals
        if item.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
        and item.blocking
        and "a) ust. 1 i 2 otrzymują brzmienie" in item.snippet
    ]
    assert len(list_snippets) == 1
    assert len(list_snippets[0]) >= 300
    insert_units = [
        unit
        for unit in inserted.units
        if unit.disposition is not PLExtractionUnitDisposition.CONTEXT
        and "po wyrazach" in unit.text
        and "mogą otrzymać" in unit.text
        and "wstawia się" in unit.text
    ]
    assert len(insert_units) == 1
    assert insert_units[0].disposition is PLExtractionUnitDisposition.RESIDUAL
    assert insert_units[0].rule_id == POLAND_GOVERNING_CHAPEAU_UNPROVED
    assert "zmienionem rozporządzeniem" in insert_units[0].reason
    assert "mogą otrzymać" in insert_units[0].text[:400]
    renumber_units = [
        unit
        for unit in renumbered.units
        if unit.text == "b) dotychczasowy ust. 2 oznacza się jako ust. 3;"
    ]
    assert len(renumber_units) == 1
    assert renumber_units[0].disposition is PLExtractionUnitDisposition.CLAUSE


@pytest.mark.parametrize(
    ("prefix", "suffix", "repeals"),
    [
        ("2) w art. 2:", "", True),
        ("2) po uzyskaniu zgody ministra w art. 2:", "", False),
        ("2) w art. 2:", " po uzyskaniu zgody ministra.", False),
        ("2) w art. 6:", "", False),
    ],
)
def test_archive_strict_checks_the_governing_chapeau_of_an_explicit_leaf(
    prefix: str, suffix: str, repeals: bool,
) -> None:
    archive = _pilot_archive()
    source_html = "https://api.sejm.gov.pl/eli/acts/DU/2011/676/text.html"
    markup = archive.payloads[source_html].decode()
    markup = markup.replace("2) w art. 6:", prefix).replace(
        f"{_RENUMBER}</div></div>", f"b) art. 2 uchyla się.</div>{suffix}</div>",
    )
    archive.payloads[source_html] = markup.encode()

    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )

    assert report.compilation is not None
    replayed = report.compilation.replay.state
    assert (tree_ops.resolve(replayed, (("section", "2"),)) is None) is repeals
    assert tree_ops.resolve(replayed, (("section", "2a"),)) is not None
    if not repeals:
        assert any(row.rule_id == POLAND_GOVERNING_CHAPEAU_UNPROVED for row in report.residuals) or any(
            row.rule_id == POLAND_GOVERNING_CHAPEAU_UNPROVED for row in report.compilation.program.residuals
        )


def test_scoped_article_cannot_authorize_a_sibling_article_insertion() -> None:
    archive = _pilot_archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2011/676/text.html"
    archive.payloads[locator] = archive.payloads[locator].decode().replace("2) w art. 6:", "2) w art. 2:").replace(
        _RENUMBER, "b) po art. 2 dodaje się art. 2b w brzmieniu: „ Art. 2b. Nowe brzmienie. ”;",
    ).encode()

    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )

    assert report.compilation is not None
    assert tree_ops.resolve(report.compilation.replay.state, (("section", "2a"),)) is not None
    assert tree_ops.resolve(report.compilation.replay.state, (("section", "2b"),)) is None
    assert any(row.rule_id == POLAND_GOVERNING_CHAPEAU_UNPROVED for row in report.compilation.program.residuals)


@pytest.mark.parametrize(
    ("source", "target", "address", "source_heading"),
    [
        ("DU/1967/220", "DU/1961/164", "chapter:I/section:13", "Art. 212."),
        ("DU/1974/230", "DU/1960/303", "chapter:II/section:22", "Art. 140."),
        ("DU/1974/231", "DU/1960/309", "chapter:9/section:22", "Art. 93."),
        ("DU/1980/6", "DU/1974/230", "division:VII/section:122", "Art. 116."),
    ],
)
def test_archived_governing_act_separates_heading_from_postposed_repeal_target(
    source: str, target: str, address: str, source_heading: str,
) -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(
            archive, source_work_id=source, target_work_id=target, strict=True,
        )

    assert report.compilation is not None
    step, = report.compilation.replay.steps
    assert step.result.applied and step.operation.action is StructuralAction.REPEAL
    assert str(step.operation.target) == address
    assert (step.operation.raw_text or "").startswith(source_heading)
    assert tree_ops.resolve(report.compilation.replay.state, step.operation.target.path) is None


@pytest.mark.parametrize(
    ("parent", "paired_text", "expected"),
    [
        ("w art. 2", "„3. A.” „4. B.”", ("3. A.", "4. B.")),
        ("w art. 2", "„4. B.” „3. A.”", ("3. Stare A.", "4. Stare B.")),
        ("w art. 2", "„3. A. 4. B.”", ("3. Stare A.", "4. Stare B.")),
        ("w art. 1 i art. 2", "„3. A.” „4. B.”", ("3. Stare A.", "4. Stare B.")),
    ],
)
def test_word_insertion_and_numbered_paragraphs_reach_strict_replay(
    parent: str, paired_text: str, expected: tuple[str, str],
) -> None:
    archive = _pilot_archive()
    source_html = "https://api.sejm.gov.pl/eli/acts/DU/2011/676/text.html"
    target_base = "https://api.sejm.gov.pl/eli/acts/DU/2000/718"
    clause = f"{parent} ust. 3 i 4 otrzymują brzmienie: {paired_text}"
    archive.payloads[source_html] = archive.payloads[source_html].replace(_LIST.encode(), clause.encode())
    target_structure = json.loads(archive.payloads[target_base + "/struct"])
    target_structure[0]["children"][0]["children"] = [
        {"id": f"arti_2-pass_{number}", "type": "pass", "name": str(number)}
        for number in (3, 4)
    ]
    archive.payloads[target_base + "/struct"] = json.dumps(target_structure).encode()
    archive.payloads[target_base + "/text.html"] = (
        "<div id='arti_2'>Art. 2. Zadania Senatu wskazano niżej."
        "<div id='arti_2-pass_3'>3. Stare A.</div>"
        "<div id='arti_2-pass_4'>4. Stare B.</div></div>"
    ).encode()
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.compilation is not None
    first_article = report.compilation.replay.state.children[0]
    assert "Senatu i Sądu" in first_article.text
    assert tuple(section.text for section in first_article.children) == expected
    assert any(
        item.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
        and item.blocking and item.snippet == clause
        for item in report.residuals
    ) == ("Stare" in expected[0])


def test_archived_quote_owns_both_numbered_paragraph_replacements() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        supported = compile_poland_archive_pilot(
            archive, source_work_id="DU/1984/269", target_work_id="DU/1982/268", strict=True,
        )
        unnumbered = compile_poland_archive_pilot(
            archive, source_work_id="DU/1927/298", target_work_id="DU/1921/491", strict=True,
        )

    assert supported.disposition is PLArchivePilotDisposition.COMPILED
    assert supported.extraction is not None
    assert supported.extraction.target_element_ids == ("arti_10",)
    assert supported.replay_applied_count == supported.operation_count == 2
    assert supported.compilation is not None
    assert [str(step.operation.target) for step in supported.compilation.replay.steps] == [
        "chapter:1/section:13/subsection:2", "chapter:1/section:13/subsection:3",
    ]
    article = next(node for node in supported.compilation.replay.state.children[0].children if node.label == "13")
    expected = (
        "2. Wydatki na zasiłki rodzinne są pokrywane z funduszu gminnego.",
        "3. Rada Ministrów, w drodze rozporządzenia, określa zasady, tryb przyznawania i wysokość zasiłku rodzinnego",
    )
    assert tuple(node.label for node in article.children) == ("1", "2", "3")
    assert article.children[0].text.startswith("1. Zasiłek rodzinny przysługuje ubezpieczonemu")
    assert tuple(node.text for node in article.children[1:]) == expected
    change, = supported.compilation.program.changes
    assert tuple(member.source_text for member in change.members) == expected
    for member in change.members:
        assert member.source_span is not None
        assert change.source_text[member.source_span.start:member.source_span.end] == member.source_text

    assert unnumbered.operation_count == unnumbered.replay_applied_count == 0
    assert unnumbered.extraction is not None
    assert any(
        unit.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
        and "ust. 1 i 2 otrzymują brzmienie" in unit.text
        for unit in unnumbered.extraction.units
    )
    assert any(
        row.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED" and row.blocking
        and "ust. 1 i 2 otrzymują brzmienie" in row.snippet
        for row in unnumbered.residuals
    )


def test_numbered_quote_with_nested_legal_units_stays_out_of_flat_replay() -> None:
    archive = _pilot_archive()
    source_html = "https://api.sejm.gov.pl/eli/acts/DU/2011/676/text.html"
    clause = (
        "<div class='unit-inner'>w art. 2 ust. 3 i 4 otrzymują brzmienie: "
        "<div class='cite-box'><div class='qmark-opn'>„</div><div class='cite-body'>"
        "<div class='unit unit_pass' data-id='pass_3'>3. Obejmuje: "
        "<div class='unit unit_pint' data-id='pint_1'>1) treść punktu.</div></div>"
        "<div class='unit unit_pass' data-id='pass_4'>4. Własna treść.</div>"
        "</div><div class='qmark-cls'>”</div></div></div>"
    )
    archive.payloads[source_html] = archive.payloads[source_html].replace(_LIST.encode(), clause.encode())
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.compilation is not None
    assert not any("otrzymują brzmienie" in operation.raw_text for operation in report.compilation.lowered.operations)
    assert any(
        item.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
        and item.blocking and "1) treść punktu." in item.snippet
        for item in report.residuals
    )


def test_archive_withheld_leaves_follow_their_target_and_keep_the_full_source_account() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        for target, expected in (("DU/1971/116", 0), ("DU/1961/160", 1), ("DU/1964/59", 3), ("DU/1964/296", 4)):
            report = extract_poland_amendment_clauses_from_archive(
                archive, source_work_id="DU/1975/234", target_work_id=target,
            )
            assert sum(u.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED for u in report.units) == 8
            assert sum(r.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED for r in report.residuals) == expected
        real_positive = compile_poland_archive_pilot(
            archive,
            source_work_id="DU/1975/234",
            target_work_id="DU/1971/116",
            strict=True,
        )
        annex = extract_poland_amendment_clauses_from_archive(
            archive, source_work_id="DU/2013/1326", target_work_id="DU/2003/2181",
        )
    assert real_positive.disposition.value == "compiled"
    assert real_positive.operation_count == 1
    assert real_positive.replay_applied_count == 1
    assert real_positive.compilation is not None
    assert real_positive.compilation.replay.residuals == ()
    cycle = [u for u in annex.units if u.element_id in {
        "para_1-pint_1-lett_b", "para_1-pint_1-lett_c", "para_1-pint_1-lett_d",
    }]
    assert len(cycle) == 3
    assert all(u.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED for u in cycle)
    for leaf in cycle:
        assert all(clause.text != leaf.text for clause in annex.clauses)
        assert any(row.blocking and row.snippet == leaf.text for row in annex.residuals)


def test_archived_przepis_art_target_reaches_replay_and_day_mismatch_stays_withheld() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        supported = compile_poland_archive_pilot(
            archive,
            source_work_id="DU/1952/38",
            target_work_id="DU/1951/38",
            strict=True,
        )
        date_mismatch = compile_poland_archive_pilot(
            archive,
            source_work_id="DU/1989/155",
            target_work_id="DU/1968/63",
            strict=True,
        )

    assert supported.disposition is PLArchivePilotDisposition.COMPILED
    assert supported.extraction is not None
    assert supported.extraction.target_element_ids == ("bran_X-arti_74",)
    assert supported.compilation is not None
    assert len(supported.compilation.binding.operations) == 1
    assert supported.compilation.binding.operations[0].action is StructuralAction.REPLACE
    assert supported.replay_applied_count == 1
    assert supported.compilation.replay.residuals == ()
    assert supported.compilation.replay.state.children[0].text.startswith(
        " Art. 1. Rada Ministrów może"
    )

    assert date_mismatch.extraction is not None
    assert "bran_IV-arti_44" not in date_mismatch.extraction.target_element_ids
    assert date_mismatch.operation_count == date_mismatch.replay_applied_count == 0
    assert date_mismatch.compilation is None
    assert any(
        row.blocking
        and row.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
        and "19 kwietnia 1968" in row.snippet
        and "Nr 12, poz. 63" in row.snippet
        for row in date_mismatch.residuals
    )


def test_archived_quoted_act_title_and_original_publication_reach_their_own_target() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        supported = compile_poland_archive_pilot(
            archive, source_work_id="DU/2016/1750", target_work_id="DU/2015/1581", strict=True,
        )
        unresolved = compile_poland_archive_pilot(
            archive, source_work_id="DU/1951/108", target_work_id="DU/1926/568", strict=True,
        )

    assert supported.disposition is PLArchivePilotDisposition.COMPILED
    assert supported.operation_count == supported.replay_applied_count == 1
    assert supported.extraction is not None and supported.compilation is not None
    (clause,) = supported.extraction.clauses
    assert "„Wsparcie inwestycji w przetwarzanie produktów rolnych, obrót nimi lub ich rozwój”" in clause.text
    assert "( Dz. U. poz. 1581 oraz z 2016 r. poz. 1191 )" in clause.text
    (step,) = supported.compilation.replay.steps
    assert step.operation.raw_text == clause.text
    assert str(step.operation.target) == "section:32a"
    assert str(step.operation.anchor) == "section:32"
    added = next(node for node in supported.compilation.replay.state.children if node.label == "32a")
    assert "upływa z dniem 31 stycznia 2017 r." in added.text

    assert unresolved.operation_count == unresolved.replay_applied_count == 0
    assert any(
        issue.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED" and issue.blocking
        and "„Polskie Koleje Państwowe”" in issue.snippet
        and "z 1948 r. Nr 43, poz. 312" in issue.snippet
        for issue in unresolved.residuals
    )


def test_archived_quoted_table_name_keeps_its_governing_regulation() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(
            archive, source_work_id="DU/2015/1118", target_work_id="DU/2012/326", strict=True,
        )

    assert report.extraction is not None and report.compilation is not None
    assert "para_1-pint_5" in report.extraction.target_element_ids
    assert report.operation_count == report.replay_applied_count == 3
    assert any(
        row.rule_id == "POLAND.AST.WHOLE_REPLACEMENT_SCOPE_UNPROVED"
        and "wprowadzenie do wyliczenia" in row.source_text
        for row in report.compilation.program.residuals
    )
    section_two = next(
        node for node in report.compilation.replay.state.children[0].children
        if node.label == "2"
    )
    assert len(section_two.children[0].children) >= 2
    assert any(
        row.rule_id == "POLAND.AST.NAMED_PROVISION_SELECTOR_UNADMITTED"
        and "„Dopuszczone standardy pasów/kamizelek ratunkowych”" in row.source_text
        for row in report.compilation.program.residuals
    )


def test_rent_deduction_in_new_wording_does_not_repeal_the_article() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive
    from lawvm.core.ir_helpers import irnode_to_text

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(
            archive, source_work_id="DU/1919/516", target_work_id="DU/1919/335", strict=True,
        )
    assert report.compilation is not None
    residuals = report.compilation.program.residuals
    assert any(
        row.rule_id == "POLAND.AST.REPLACE_UNIT_INCOMPLETE"
        and "skreśla się dla mieszkań" in row.source_text
        for row in residuals
    )
    # The archived pre-amendment Art. 8 remains until the bare payload is proved.
    nodes = [report.compilation.replay.state]
    while nodes:
        node = nodes.pop()
        if node.kind.value == "section" and node.label == "8":
            assert "Jeśli wypuszczający w najem dostarcza" in irnode_to_text(node)
            break
        nodes.extend(node.children)
    else:
        pytest.fail("Art. 8 was repealed")


def test_ambiguous_receipt_path_is_a_blocking_residual_without_state_change() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(
            archive,
            source_work_id="DU/1974/157",
            target_work_id="DU/1964/296",
        )
        assert report.disposition is PLArchivePilotDisposition.PARTIAL
        assert report.compilation is not None
        operation = next(
            operation
            for operation in report.compilation.binding.operations
            if operation.op_id == "DU/1974/157:pl:char:0:370:insert_unit"
        )
        residual = next(
            finding
            for finding in report.compilation.replay.residuals
            if finding.op_id == operation.op_id
        )
        assert residual.rule_id == "POLAND.REPLAY.APPLY_RECEIPT_PATH_AMBIGUOUS"
        assert residual.blocking
        assert "w art. 761 dodaje się § 3" in residual.reason

        structure_locator = "https://api.sejm.gov.pl/eli/acts/DU/1964/296/struct"
        html_locator = "https://api.sejm.gov.pl/eli/acts/DU/1964/296/text.html"
        structure_bytes = archive.get(structure_locator)
        assert structure_bytes is not None
        structure = parse_poland_structure_bytes(
            structure_bytes,
            publication_id="DU/1964/296",
            structure_locator=structure_locator,
            html_bytes=archive.get(html_locator),
        )
        original_state = build_poland_structural_ir(
            structure,
            flatten_presentation_wrappers=True,
        ).root
        isolated = replay_poland_operations(original_state, (operation,))
        assert isolated.state == original_state
        assert isolated.steps == ()
        assert isolated.residuals == (residual,)

        supported = compile_poland_archive_pilot(
            archive,
            source_work_id="DU/1975/234",
            target_work_id="DU/1971/116",
            strict=True,
        )
    assert supported.disposition is PLArchivePilotDisposition.COMPILED
    assert supported.compilation is not None
    assert len(supported.compilation.binding.operations) == 1
    assert supported.replay_applied_count == 1
    assert supported.compilation.replay.residuals == ()


def test_quoted_act_title_cannot_assign_a_withheld_instruction_to_that_act() -> None:
    archive = _pilot_archive()
    base = "https://api.sejm.gov.pl/eli/acts/"
    first, second, source = "DU/2000/718", "DU/2001/719", "DU/2011/676"
    for work, title in ((first, "Ustawa z dnia 1 stycznia 2000 r. o emeryturach powszechnych"), (second, "Ustawa o ubezpieczeniach społecznych")):
        detail = json.loads(_metadata(work))
        detail["title"] = title
        archive.payloads[base + work] = json.dumps(detail).encode()
    detail = json.loads(archive.payloads[base + source])
    detail["references"] = {"Akty zmienione": [{"id": first}, {"id": second}]}
    archive.payloads[base + source] = json.dumps(detail).encode()
    for suffix in ("/struct", "/text.html"):
        archive.payloads[base + second + suffix] = archive.payloads[base + first + suffix]
    locator = base + source + "/text.html"
    quoted = _SENATU.replace(
        "wyrazy „i Sądu”", "przecinek i wyrazy „ustawa o ubezpieczeniach społecznych”",
    )
    archive.payloads[locator] = archive.payloads[locator].decode().replace(
        "Art. 1.", "Art. 1. W ustawie z dnia 1 stycznia 2000 r. o emeryturach powszechnych wprowadza się zmiany:",
    ).replace(_SENATU, quoted).encode()

    for work in (first, second):
        report = compile_poland_archive_pilot(archive, source_work_id=source, target_work_id=work, strict=True)
        assert any(
            row.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED and row.snippet == quoted
            for row in report.residuals
        ) == (work == first)
        if work == second:
            assert report.operation_count == report.replay_applied_count == 0

    # With neither an exact title nor a publication citation in the chapeau,
    # an act name in quoted wording cannot assign even an admitted sibling.
    archive.payloads[locator] = archive.payloads[locator].replace(
        b"z dnia 1 stycznia 2000 r. ", b"",
    )
    for work in (first, second):
        report = compile_poland_archive_pilot(archive, source_work_id=source, target_work_id=work, strict=True)
        assert report.operation_count == report.replay_applied_count == 0
        assert any(
            row.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED" and row.snippet == _INSERT
            for row in report.residuals
        )


def test_an_existing_point_cannot_contain_a_renumbered_subsection() -> None:
    archive = _pilot_archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2011/676/text.html"
    archive.payloads[locator] = archive.payloads[locator].replace(b"2) w art. 6:", b"2) w pkt 5:")
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert _leaf(report, _RENUMBER).rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
    assert report.compilation is not None
    assert all(op.action != StructuralAction.RENUMBER for op in report.compilation.lowered.operations)


def test_archived_compact_repeal_list_cannot_delete_just_its_first_article() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(
            archive, source_work_id="DU/1987/181", target_work_id="DU/1979/7", strict=True,
        )
    assert report.compilation is not None
    assert report.compilation.replay.steps == ()
    assert any(
        row.rule_id == "POLAND.AST.STRUCTURAL_FRAME_UNPROVED"
        and "art. 16, 23, 26 i 29 skreśla się" in row.source_text
        for row in report.compilation.program.residuals
    )
    chapter = next(node for node in report.compilation.replay.state.children if node.label == "3")
    assert next(node for node in chapter.children if node.label == "16").text


def test_archived_chapter_insertion_keeps_the_named_predecessor() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(
            archive, source_work_id="DU/1989/178", target_work_id="DU/1985/98", strict=True,
        )
    assert report.compilation is not None
    step = next(
        step for step in report.compilation.replay.steps
        if "po rozdziale 4 dodaje się rozdział 4a" in step.operation.raw_text
    )
    assert step.result.applied
    assert str(step.operation.anchor) == "chapter:4"
    assert str(step.operation.target) == "chapter:4a"
    chapters = report.compilation.replay.state.children
    preceding = next(index for index, node in enumerate(chapters) if node.label == "4")
    assert chapters[preceding + 1].label == "4a"


@pytest.mark.parametrize(("source", "target"), [
    ("DU/2013/1092", "DU/1984/201"), ("DU/2014/8", "DU/1997/825"),
])
def test_archived_duplicate_html_paragraphs_cannot_supply_operative_wording(source: str, target: str) -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(archive, source_work_id=source, target_work_id=target, strict=True)
    assert report.operation_count == 0
    assert any(
        row.rule_id == "POLAND.HTML.AMBIGUOUS_STRUCTURAL_UNIT" and "'pass_1'" in row.reason
        and row.locator.endswith("/text.html") and row.snippet and row.blocking
        for row in report.residuals
    )


@pytest.mark.parametrize(("source", "target", "address", "wording"), [
    ("DU/1960/70", "DU/1939/476", "division:II/chapter:I/section:8", "Poszczególne okręgowe sądy"),
    ("DU/1980/8", "DU/1962/54", "chapter:1/section:4", "Izbę Karną"),
    ("DU/2013/130", "DU/2012/446", "section:1/subsection:1/item:97a", "odpadach wytworzonych"),
    ("DU/2015/1432", "DU/2014/211", "chapter:4/section:14/subsection:1a", "Szkolenie kandydatów"),
])
def test_archived_historical_labels_and_annex_titles_preserve_target_wording(
    source: str, target: str, address: str, wording: str,
) -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(archive, source_work_id=source, target_work_id=target, strict=True)
    assert report.compilation is not None
    step = next(s for s in report.compilation.replay.steps if s.result.applied and str(s.operation.target) == address)
    provision = tree_ops.resolve_address(report.compilation.replay.state, step.operation.target)
    assert provision is not None and wording in provision.text


def test_archived_position_inserts_stay_in_their_printed_appendix() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(
            archive, source_work_id="DU/2013/590", target_work_id="DU/2013/39", strict=True,
        )
    assert report.compilation is not None
    applied = tuple(step.operation for step in report.compilation.replay.steps if step.result.applied)
    expected = ("13a", "14a", "105a", "122a", "150a", "175a", "176a")
    assert tuple(str(op.target) for op in applied) == tuple(f"appendix:załącznik/subsection:{n}" for n in expected)
    state = report.compilation.replay.state
    first = tree_ops.resolve_address(state, applied[0].target)
    assert first is not None and first.text.strip() == "13a. Benazir YG"
    assert tree_ops.resolve(state, (("subsection", "13a"),)) is None


def test_archived_article_body_can_open_with_another_article_citation() -> None:
    if not _ARCHIVE.is_file():
        pytest.skip("Poland archive unavailable")
    from farchive import Farchive

    with Farchive(_ARCHIVE, readonly=True) as archive:
        report = compile_poland_archive_pilot(
            archive, source_work_id="DU/1964/297", target_work_id="DU/1958/75", strict=True,
        )
    assert report.target_structure_digest
    assert report.disposition is PLArchivePilotDisposition.PARTIAL
    assert "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY" not in report.target_findings
