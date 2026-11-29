"""Marked Polish leaves the parser would lower wrongly stay residuals.

An exact ``dotychczasowy`` renumber is still handed to the parser.  The
production entry is ``compile_poland_archive_pilot``; the archived witness
is read through ``extract_poland_amendment_clauses_from_archive``.
"""

import json
from pathlib import Path

import pytest

from lawvm.core.semantic_types import StructuralAction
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
                        {"id": element_id, "type": "pint", "name": str(index), "title": f"{index})"}
                        for index, (element_id, _text) in enumerate(leaves, start=1)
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
def test_withheld_leaves_do_not_become_deleting_ops(strict: bool) -> None:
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
    assert senatu.disposition is PLExtractionUnitDisposition.RESIDUAL
    assert listed.disposition is PLExtractionUnitDisposition.RESIDUAL
    assert period.disposition is PLExtractionUnitDisposition.RESIDUAL
    assert senatu.rule_id == listed.rule_id == period.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
    assert renumber.disposition is PLExtractionUnitDisposition.CLAUSE
    assert inserted.disposition is PLExtractionUnitDisposition.CLAUSE
    assert benign.disposition is PLExtractionUnitDisposition.BENIGN
    withheld = [
        item
        for item in report.residuals
        if item.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
    ]
    assert len(withheld) == 4
    assert all(item.blocking for item in withheld)
    snippets = {item.snippet for item in withheld}
    assert _SENATU in snippets
    assert _LIST in snippets
    assert _PERIOD in snippets
    assert _RENAMED_POINT in snippets

    operations = report.compilation.lowered.operations
    assert [operation.action for operation in operations] == [
        StructuralAction.INSERT,
        StructuralAction.RENUMBER,
    ]
    assert operations[1].target.path[-1][1] == "2"
    assert operations[1].destination is not None
    assert operations[1].destination.path[-1][1] == "3"
    assert all(_patch_match(operation) != "Senatu" for operation in operations)
    assert all(
        "3. A." not in (operation.payload.text if operation.payload is not None else "")
        for operation in operations
    )


def test_archived_bad_shapes_stay_residual_and_exact_renumber_is_a_clause() -> None:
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
        if item.rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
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
    assert insert_units[0].rule_id == POLAND_EXTRACTION_AMENDMENT_LEAF_UNADMITTED
    assert "mogą otrzymać" in insert_units[0].text[:400]
    renumber_units = [
        unit
        for unit in renumbered.units
        if unit.text == "b) dotychczasowy ust. 2 oznacza się jako ust. 3;"
    ]
    assert len(renumber_units) == 1
    assert renumber_units[0].disposition is PLExtractionUnitDisposition.CLAUSE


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
        "„ Art. 1. Rada Ministrów może"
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
    quoted = _SENATU.replace("i Sądu", "ustawa o ubezpieczeniach społecznych")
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
