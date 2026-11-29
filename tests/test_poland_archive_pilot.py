import json

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.temporal import TemporalEvent
from lawvm.poland.amendment_ast import PLTargetKind
from lawvm.poland.eli_api import official_journal_landing_locator
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.archive_pilot import (
    PLArchivePilotDisposition,
    PLExtractionUnitDisposition,
    compile_poland_archive_pilot,
    extract_poland_amendment_clauses,
    extract_poland_amendment_clauses_from_archive,
)
from lawvm.poland.compare import (
    PLCheckpointStructuralComparison,
    PLCheckpointStructuralDisposition,
    compare_poland_checkpoint_structural_archive,
)
from lawvm.poland.structural_source import parse_poland_structure_bytes

class _Archive:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads

    def get(self, locator: str) -> bytes | None:
        return self.payloads.get(locator)


def _metadata(
    publication_id: str,
    *,
    target_id: str | None = None,
    target_ids: tuple[str, ...] = (),
    title: str = "Ustawa testowa",
    announcement_date: str = "2024-01-01",
    volume: int | None = None,
) -> bytes:
    publisher, year, position = publication_id.split("/")
    row: dict[str, object] = {
        "ELI": publication_id,
        "address": f"W{publisher}{year}{int(position):05d}",
        "announcementDate": announcement_date,
        "changeDate": "2024-01-02",
        "displayAddress": f"Dz.U. {year} poz. {position}",
        "pos": int(position),
        "publisher": publisher,
        "promulgation": "2024-01-03",
        "title": title,
        "type": "Ustawa",
        "year": int(year),
        "texts": [{"fileName": "text.html", "type": "H"}],
    }
    if volume is not None:
        row["volume"] = volume
    related = target_ids or ((target_id,) if target_id is not None else ())
    if related:
        row["references"] = {"Akty zmienione": [{"id": item} for item in related]}
    return json.dumps(row, ensure_ascii=False).encode("utf-8")


def _structure(*, amendment: bool) -> bytes:
    if amendment:
        rows = [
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
                            {
                                "id": "arti_1-pint_1",
                                "type": "pint",
                                "name": "1",
                                "title": "1)",
                            }
                        ],
                    }
                ],
            }
        ]
    else:
        rows = [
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
    return json.dumps(rows, ensure_ascii=False).encode("utf-8")


def _archive(*, with_pdf: bool = True, related: bool = True) -> _Archive:
    source = "DU/2011/676"
    target = "DU/2000/718"
    source_base = f"https://api.sejm.gov.pl/eli/acts/{source}"
    target_base = f"https://api.sejm.gov.pl/eli/acts/{target}"
    clause = "1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. inserted ”;"
    source_html = (
        "<div id='arti_1'>Art. 1. W ustawie wprowadza się następujące zmiany: "
        "<div id='arti_1-pint_1'>"
        + clause
        + "</div></div>"
    ).encode("utf-8")
    target_html = b"<div id='arti_2'>Art. 2. Existing.</div>"
    source_landing = official_journal_landing_locator(PLPublicationRef.parse(source))
    source_official_pdf = f"{source_landing}/D2011117067601.pdf"
    payloads = {
        source_base: _metadata(source, target_id=target if related else None),
        source_base + "/struct": _structure(amendment=True),
        source_base + "/text.html": source_html,
        target_base: _metadata(target),
        target_base + "/struct": _structure(amendment=False),
        target_base + "/text.html": target_html,
        source_landing: f"<a href='{source_official_pdf}'>official</a>".encode(),
        source_official_pdf: b"%PDF-1.7 source",
    }
    if with_pdf:
        payloads[source_base + "/text.pdf"] = b"%PDF-1.7 source"
    return _Archive(payloads)


def _printed_part(number: int, title: str, body: str) -> str:
    return f"<section id='part_{number}'><div class='part'><h2>{title}</h2>{body}</div></section>"


def _publication_html(*parts: str) -> bytes:
    return ("<body><div class='parts'>" + "".join(parts) + "</div></body>").encode()


def _position_part_archive() -> _Archive:
    """Real-shaped ELI parts: § scope and the position list are siblings."""

    source = "DU/2013/590"
    target = "DU/2013/39"
    source_base = f"https://api.sejm.gov.pl/eli/acts/{source}"
    target_base = f"https://api.sejm.gov.pl/eli/acts/{target}"
    clause = '1) po poz. 13 dodaje się poz. 13a w brzmieniu: „ 13a. Benazir YG ” ;'
    source_structure = json.dumps(
        [
            {
                "id": "part_1",
                "type": "part",
                "title": "Treść rozporządzenia",
                "children": [
                    {
                        "id": "para_1",
                        "type": "para",
                        "name": "1",
                        "title": "§ 1.",
                        "children": [
                            {"id": "pint_1", "type": "pint", "name": "1", "title": "1)"}
                        ],
                    }
                ],
            }
        ],
        ensure_ascii=False,
    ).encode("utf-8")
    target_structure = json.dumps(
        [
            {
                "id": "part_1",
                "type": "part",
                "title": "Treść rozporządzenia",
                "children": [
                    {"id": "para_1", "type": "para", "name": "1", "title": "§ 1."}
                ],
            },
            {
                "id": "part_2",
                "type": "part",
                "title": "Załącznik",
                "children": [
                    {"id": "pass_13", "type": "pass", "name": "13", "title": "13."}
                ],
            },
        ],
        ensure_ascii=False,
    ).encode("utf-8")
    source_html = (
        "<div id='para_1'>§ 1. W załączniku wprowadza się następujące zmiany:"
        "<div id='pint_1'>" + clause + "</div></div>"
    ).encode("utf-8")
    target_html = _publication_html(
        _printed_part(1, "Treść rozporządzenia", (
            "<div id='para_1'>§ 1. Wprowadza się zakaz stosowania materiału siewnego odmian kukurydzy MON 810, "
            "wymienionych w załączniku do rozporządzenia.</div>"
        )),
        _printed_part(2, "Załącznik", "<div id='pass_13'>13. old</div>"),
    )
    source_landing = official_journal_landing_locator(PLPublicationRef.parse(source))
    official_pdf = f"{source_landing}/D2013590076001.pdf"
    payloads = {
        source_base: _metadata(source, target_id=target),
        source_base + "/struct": source_structure,
        source_base + "/text.html": source_html,
        source_base + "/text.pdf": b"%PDF-1.7 position-source",
        target_base: _metadata(target),
        target_base + "/struct": target_structure,
        target_base + "/text.html": target_html,
        target_base + "/text.pdf": b"%PDF-1.7 position-target",
        source_landing: f"<a href='{official_pdf}'>official</a>".encode(),
        official_pdf: b"%PDF-1.7 position-source",
    }
    return _Archive(payloads)


def _compound_target_archive() -> _Archive:
    """Two source leaves cite different related acts (title and journal forms)."""

    source = "DU/2020/100"
    first_target = "DU/2019/1"
    second_target = "DU/2019/2"
    source_base = f"https://api.sejm.gov.pl/eli/acts/{source}"
    first_base = f"https://api.sejm.gov.pl/eli/acts/{first_target}"
    second_base = f"https://api.sejm.gov.pl/eli/acts/{second_target}"
    source_structure = json.dumps(
        [
            {
                "id": "arti_1",
                "type": "arti",
                "name": "1",
                "children": [
                    {"id": "arti_1-pass_1", "type": "pass", "name": "1"},
                    {"id": "arti_1-pass_2", "type": "pass", "name": "2"},
                ],
            }
        ],
        ensure_ascii=False,
    ).encode("utf-8")
    source_html = (
        "<div id='arti_1'><div id='arti_1-pass_1'>"
        "1. W art. 2 ustawy z dnia 1 stycznia 2019 r. o pierwszym celu "
        "otrzymuje brzmienie: „ 2. First. ”"
        "</div><div id='arti_1-pass_2'>"
        "2. W art. 3 instrumencie (Dz. U. z 2019 r. poz. 2) "
        "uchyla się wyrazy „old”."
        "</div></div>"
    ).encode()
    source_landing = official_journal_landing_locator(PLPublicationRef.parse(source))
    official_pdf = f"{source_landing}/D2020010000001.pdf"
    payloads = {
        source_base: _metadata(
            source,
            target_ids=(first_target, second_target),
            title="Ustawa źródłowa",
        ),
        source_base + "/struct": source_structure,
        source_base + "/text.html": source_html,
        source_base + "/text.pdf": b"%PDF-1.7 compound-source",
        first_base: _metadata(
            first_target,
            title="Ustawa z dnia 1 stycznia 2019 r. o pierwszym celu",
        ),
        first_base + "/struct": _structure(amendment=False),
        first_base + "/text.html": b"<div id='arti_2'>Art. 2. Existing.</div>",
        second_base: _metadata(second_target, title="Instrument drugi"),
        second_base + "/struct": _structure(amendment=False),
        second_base + "/text.html": b"<div id='arti_3'>Art. 3. Existing.</div>",
        source_landing: f"<a href='{official_pdf}'>official</a>".encode(),
        official_pdf: b"%PDF-1.7 compound-source",
    }
    return _Archive(payloads)


def _cross_year_publication_archive(*, citation_before_operand: bool = False) -> _Archive:
    source = "DU/2020/100"
    named_target = "DU/2019/7"
    same_position_other_year = "DU/2019/44"
    later_amendment = "DU/2020/44"
    source_base = f"https://api.sejm.gov.pl/eli/acts/{source}"
    named_base = f"https://api.sejm.gov.pl/eli/acts/{named_target}"
    same_position_base = f"https://api.sejm.gov.pl/eli/acts/{same_position_other_year}"
    later_base = f"https://api.sejm.gov.pl/eli/acts/{later_amendment}"
    clause = "1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. inserted ”;"
    if citation_before_operand:
        chapeau = (
            "Na podstawie Dz. U. z 2019 r. poz. 7, "
            "w ustawie wprowadza się następujące zmiany: "
        )
    else:
        chapeau = (
            "W ustawie z dnia 1 stycznia 2018 r. o pierwszym celu "
            "(Dz. U. z 2019 r. poz. 7, z 2020 r. poz. 44) "
            "wprowadza się następujące zmiany: "
        )
    source_html = (
        "<div id='arti_1'>Art. 1. " + chapeau
        + "<div id='arti_1-pint_1'>" + clause + "</div></div>"
    ).encode("utf-8")
    source_landing = official_journal_landing_locator(PLPublicationRef.parse(source))
    official_pdf = f"{source_landing}/D2020010000001.pdf"
    payloads = {
        source_base: _metadata(
            source,
            target_ids=(named_target, same_position_other_year, later_amendment),
            title="Ustawa źródłowa",
        ),
        source_base + "/struct": _structure(amendment=True),
        source_base + "/text.html": source_html,
        source_base + "/text.pdf": b"%PDF-1.7 cross-year-source",
        named_base: _metadata(
            named_target,
            title="Ustawa z dnia 1 stycznia 2018 r. o pierwszym celu",
        ),
        named_base + "/struct": _structure(amendment=False),
        named_base + "/text.html": b"<div id='arti_2'>Art. 2. Existing.</div>",
        same_position_base: _metadata(
            same_position_other_year,
            title="Ustawa z dnia 1 marca 2019 r. o innym celu",
        ),
        same_position_base + "/struct": _structure(amendment=False),
        same_position_base + "/text.html": b"<div id='arti_2'>Art. 2. Existing.</div>",
        later_base: _metadata(
            later_amendment,
            title="Ustawa z dnia 1 stycznia 2020 r. o zmianie ustawy",
        ),
        later_base + "/struct": _structure(amendment=False),
        later_base + "/text.html": b"<div id='arti_2'>Art. 2. Existing.</div>",
        source_landing: f"<a href='{official_pdf}'>official</a>".encode(),
        official_pdf: b"%PDF-1.7 cross-year-source",
    }
    return _Archive(payloads)


def _named_original_publication_archive() -> _Archive:
    source = "DU/2020/100"
    original_target = "DU/1968/63"
    later_amender = "DU/1984/129"
    source_base = f"https://api.sejm.gov.pl/eli/acts/{source}"
    original_base = f"https://api.sejm.gov.pl/eli/acts/{original_target}"
    later_base = f"https://api.sejm.gov.pl/eli/acts/{later_amender}"
    clause = (
        "1) W ustawie z dnia 9 kwietnia 1968 r. "
        "(Dz. U. Nr 12, poz. 63 i z 1984 r. Nr 26, poz. 129) "
        "w art. 2 wyrazy „old” zastępuje się wyrazami „new”."
    )
    source_html = (
        "<div id='arti_1'>Art. 1.<div id='arti_1-pint_1'>" + clause
        + "</div></div>"
    ).encode("utf-8")
    target_structure = _structure(amendment=False)
    target_html = b"<div id='arti_2'>Art. 2. old</div>"
    landing = official_journal_landing_locator(PLPublicationRef.parse(source))
    official_pdf = f"{landing}/D2020010000001.pdf"
    payloads = {
        source_base: _metadata(
            source,
            target_ids=(original_target, later_amender),
            title="Ustawa źródłowa",
        ),
        source_base + "/struct": _structure(amendment=True),
        source_base + "/text.html": source_html,
        source_base + "/text.pdf": b"%PDF-1.7 original-target-source",
        original_base: _metadata(
            original_target,
            title="Ustawa z dnia 9 kwietnia 1968 r. o bibliotekach",
            announcement_date="1968-04-09",
            volume=12,
        ),
        original_base + "/struct": target_structure,
        original_base + "/text.html": target_html,
        later_base: _metadata(
            later_amender,
            title="Ustawa z dnia 26 kwietnia 1984 r. o późniejszym zakresie",
            announcement_date="1984-04-26",
            volume=26,
        ),
        later_base + "/struct": target_structure,
        later_base + "/text.html": target_html,
        landing: f"<a href='{official_pdf}'>official</a>".encode(),
        official_pdf: b"%PDF-1.7 original-target-source",
    }
    return _Archive(payloads)


def test_archive_pinned_extracts_leaf_units_and_preserves_context() -> None:
    report = extract_poland_amendment_clauses_from_archive(
        _archive(),
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.relation_target_confirmed
    assert len(report.clauses) == 1
    assert not any(
        residual.rule_id == "POLAND.EXTRACTION.ARTICLE_TARGET_SCOPE_UNRESOLVED"
        for residual in report.residuals
    )
    assert any(
        unit.disposition is PLExtractionUnitDisposition.CONTEXT
        for unit in report.units
    )
    assert report.official_pdf_present
    assert report.official_pdf_locator.endswith("D2011117067601.pdf")
    assert report.pdf_correspondence_status == "api_pdf_matches_official_pdf_bytes"
    assert report.to_jsonable()["replay_authorized"] is False


def test_archive_pinned_resolves_compound_leaf_target_citations() -> None:
    archive = _compound_target_archive()
    second_base = "https://api.sejm.gov.pl/eli/acts/DU/2019/2"
    second_structure = json.loads(archive.payloads[second_base + "/struct"])
    second_article = second_structure[0]["children"][0]
    second_article["id"] = "arti_3"
    second_article["name"] = "3"
    second_article["title"] = "Art. 3."
    archive.payloads[second_base + "/struct"] = json.dumps(second_structure).encode()
    archive.payloads[second_base + "/text.html"] = (
        b"<div id='arti_3'>Art. 3. Existing old.</div>"
    )

    first = extract_poland_amendment_clauses_from_archive(
        archive,
        source_work_id="DU/2020/100",
        target_work_id="DU/2019/1",
    )
    second = extract_poland_amendment_clauses_from_archive(
        archive,
        source_work_id="DU/2020/100",
        target_work_id="DU/2019/2",
    )

    assert first.target_scope_resolved
    assert first.target_element_ids == ("arti_1-pass_1",)
    assert len(first.clauses) == 1
    assert second.target_scope_resolved
    assert second.target_element_ids == ("arti_1-pass_2",)
    assert len(second.clauses) == 1
    assert not any(
        residual.rule_id.endswith("TARGET_SCOPE_UNRESOLVED")
        for residual in (*first.residuals, *second.residuals)
    )
    for target in ("DU/2019/1", "DU/2019/2"):
        compiled = compile_poland_archive_pilot(
            archive,
            source_work_id="DU/2020/100",
            target_work_id=target,
            strict=True,
        )
        assert compiled.disposition is PLArchivePilotDisposition.COMPILED
        assert compiled.operation_count == 1
        assert compiled.replay_applied_count == 1
        assert compiled.compilation is not None
        assert compiled.compilation.replay.residuals == ()


@pytest.mark.parametrize("citation", ["z 2018 r. poz. 2", "z 2019 r. Nr 2, poz. 2"])
def test_publication_witness_needs_its_stated_year_and_issue(citation: str) -> None:
    archive = _compound_target_archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2020/100/text.html"
    archive.payloads[locator] = archive.payloads[locator].replace(
        b"z 2019 r. poz. 2", citation.encode(),
    )
    result = compile_poland_archive_pilot(
        archive, source_work_id="DU/2020/100", target_work_id="DU/2019/2", strict=True,
    )
    assert result.extraction is not None
    assert not result.extraction.target_scope_resolved
    assert result.operation_count == result.replay_applied_count == 0
    assert any(
        item.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
        and item.blocking and citation in item.snippet
        for item in result.residuals
    )


@pytest.mark.parametrize("singleton", [False, True])
@pytest.mark.parametrize("with_parent", [False, True])
@pytest.mark.parametrize(
    "reference",
    [
        "ustawy z dnia 2 lutego 2018 r. o trzecim celu (Dz. U. z 2018 r. Nr 8, poz. 900)",
        "ustawy z dnia 1 stycznia 2019 r. o pierwszym celu (Dz. U. z 2018 r. Nr 8, poz. 900)",
        "ustawy z dnia 1 stycznia 2019 r. o pierwszym celu dodatkowym o innych rzeczach",
        "Ordynacji wyborczej",
    ],
)
def test_unresolved_explicit_act_does_not_inherit_an_owner(
    singleton: bool, with_parent: bool, reference: str,
) -> None:
    archive = _compound_target_archive()
    source_base = "https://api.sejm.gov.pl/eli/acts/DU/2020/100"
    if singleton:
        archive.payloads[source_base] = _metadata("DU/2020/100", target_id="DU/2019/1")
    parent = (
        "W art. 2 ustawy z dnia 1 stycznia 2019 r. o pierwszym celu wprowadza się następujące zmiany:"
        if with_parent else ""
    )
    archive.payloads[source_base + "/text.html"] = (
        f"<div id='arti_1'>{parent}<div id='arti_1-pass_1'>"
        f"1. W art. 2 {reference} otrzymuje brzmienie: „ 2. Zmiana sprzeczna. ”"
        "</div><div id='arti_1-pass_2'>Inna treść.</div></div>"
    ).encode()
    result = compile_poland_archive_pilot(
        archive, source_work_id="DU/2020/100", target_work_id="DU/2019/1", strict=True,
    )
    assert result.extraction is not None
    assert not result.extraction.target_element_ids
    assert result.operation_count == result.replay_applied_count == 0
    assert any(
        item.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
        and item.blocking and reference in item.snippet
        for item in result.residuals
    )


def test_original_journal_does_not_override_a_contradictory_printed_title() -> None:
    archive = _named_original_publication_archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2020/100/text.html"
    archive.payloads[locator] = archive.payloads[locator].replace(
        b"1968 r. (", b"1968 r. o drogach (",
    )
    result = compile_poland_archive_pilot(
        archive, source_work_id="DU/2020/100", target_work_id="DU/1968/63", strict=True,
    )
    assert result.operation_count == result.replay_applied_count == 0
    assert any(
        item.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
        and item.blocking and "o drogach (Dz. U. Nr 12, poz. 63" in item.snippet
        for item in result.residuals
    )


def test_first_missing_child_does_not_hide_an_explicit_parent_citation() -> None:
    archive = _compound_target_archive()
    source_base = "https://api.sejm.gov.pl/eli/acts/DU/2020/100"
    archive.payloads[source_base] = _metadata("DU/2020/100", target_id="DU/2019/1")
    archive.payloads[source_base + "/text.html"] = (
        "<div id='arti_1'>W ustawie z dnia 2 lutego 2018 r. o trzecim celu "
        "wprowadza się następujące zmiany:<div id='arti_1-pass_2'>"
        "W art. 2 wyrazy „Existing” zastępuje się wyrazami „Obcy” .</div></div>"
    ).encode()
    result = compile_poland_archive_pilot(
        archive, source_work_id="DU/2020/100", target_work_id="DU/2019/1", strict=True,
    )
    assert result.operation_count == result.replay_applied_count == 0
    assert any(
        item.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
        and item.blocking and "Obcy" in item.snippet
        for item in result.residuals
    )


@pytest.mark.parametrize(
    ("printed_act", "compiled"),
    [
        ("rozporządzeniu Ministra Finansów", True),
        ("rozporządzeniu Ministra Zdrowia", False),
        ("ustawie", False),
    ],
)
def test_named_act_kind_and_issuer_must_agree_with_the_original_journal(
    printed_act: str, compiled: bool,
) -> None:
    archive = _named_original_publication_archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2020/100/text.html"
    target = "https://api.sejm.gov.pl/eli/acts/DU/1968/63"
    archive.payloads[source] = archive.payloads[source].replace(b"ustawie", printed_act.encode())
    archive.payloads[source] = archive.payloads[source].replace(b"1968 r. (", b"1968 r. o bibliotekach (")
    metadata = json.loads(archive.payloads[target])
    metadata["title"] = "Rozporządzenie Ministra Finansów z dnia 9 kwietnia 1968 r. o bibliotekach"
    archive.payloads[target] = json.dumps(metadata, ensure_ascii=False).encode()
    result = compile_poland_archive_pilot(
        archive, source_work_id="DU/2020/100", target_work_id="DU/1968/63", strict=True,
    )
    assert result.operation_count == result.replay_applied_count == int(compiled)
    assert any(
        item.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
        and item.blocking and printed_act in item.snippet
        for item in result.residuals
    ) is not compiled


@pytest.mark.parametrize(
    ("title", "journal", "target_title", "compiled"),
    [
        ("o pierwszym celu „dopisek”", " (Dz. U. z 2019 r. poz. 1)", 'o pierwszym celu "dopisek"', True),
        ("o „celu w art. 9 otrzymuje brzmienie”", "", 'o "celu w art. 9 otrzymuje brzmienie"', True),
        ("o «pierwszym celu»", " (Dz. U. z 2019 r. poz. 1)", 'o "pierwszym celu"', True),
        ("o „Dz. U. z 2018 r. poz. 900”", " (Dz. U. z 2019 r. poz. 1)", 'o "Dz. U. z 2018 r. poz. 900"', True),
        ("o pierwszym celu „dopisek”", " (Dz. U. z 2018 r. Nr 8, poz. 900)", 'o pierwszym celu "dopisek"', False),
        ("o pierwszym celu „dopisek”", " (Dz. U. z 2018 r. Nr 8, poz. 900)", "o pierwszym celu", False),
        ("o pierwszym celu „dopisek”", "", "o pierwszym celu", False),
        ("o pierwszym celu w art. 9 „dopisek”", "", "o pierwszym celu", False),
        ("o pierwszym celu „dopisek", "", 'o pierwszym celu "dopisek"', False),
    ],
)
def test_complete_quoted_act_name_and_journal_govern_strict_replay(
    title: str, journal: str, target_title: str, compiled: bool,
) -> None:
    archive = _compound_target_archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2020/100"
    target = "https://api.sejm.gov.pl/eli/acts/DU/2019/1"
    archive.payloads[source] = _metadata("DU/2020/100", target_id="DU/2019/1")
    archive.payloads[target] = _metadata("DU/2019/1", title=f"Ustawa z dnia 1 stycznia 2019 r. {target_title}")
    cited_name = f"ustawy z dnia 1 stycznia 2019 r. {title}"
    clause = f"W art. 2 {cited_name}{journal} otrzymuje brzmienie: „ 2. Zmieniona. ”"
    archive.payloads[source + "/text.html"] = (
        f"<div id='arti_1'><div id='arti_1-pass_1'>{clause}</div>"
        "<div id='arti_1-pass_2'>Treść.</div></div>"
    ).encode()
    result = compile_poland_archive_pilot(
        archive, source_work_id="DU/2020/100", target_work_id="DU/2019/1", strict=True,
    )
    assert result.operation_count == result.replay_applied_count == int(compiled)
    assert result.extraction is not None
    if not compiled:
        assert result.compilation is None
        assert any(
            issue.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
            and issue.blocking and issue.snippet == clause
            for issue in result.residuals
        )
        return

    assert result.compilation is not None
    step, = result.compilation.replay.steps
    assert step.operation.raw_text == clause
    assert str(step.operation.target) == "section:2"
    assert "2. Zmieniona." in result.compilation.replay.state.children[0].text
    source_clause, = result.extraction.clauses
    assert source_clause.text == clause
    assert result.compilation.program.changes[0].source_text == clause


def test_quoted_act_words_are_separate_from_the_governed_text_edit() -> None:
    archive = _compound_target_archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2020/100"
    target = "https://api.sejm.gov.pl/eli/acts/DU/2019/1"
    archive.payloads[source] = _metadata("DU/2020/100", target_id="DU/2019/1")
    archive.payloads[target] = _metadata("DU/2019/1", title='Ustawa z dnia 1 stycznia 2019 r. o "drogach"')
    clause = (
        "W art. 2 ustawy z dnia 1 stycznia 2019 r. o „drogach” "
        "wyrazy „Existing” zastępuje się wyrazami „Nowe”."
    )
    archive.payloads[source + "/text.html"] = (
        f"<div id='arti_1'><div id='arti_1-pass_1'>{clause}</div><div id='arti_1-pass_2'>Treść.</div></div>"
    ).encode()
    result = compile_poland_archive_pilot(
        archive, source_work_id="DU/2020/100", target_work_id="DU/2019/1", strict=True,
    )
    assert result.operation_count == result.replay_applied_count == 1
    assert result.compilation is not None
    step, = result.compilation.replay.steps
    assert step.operation.raw_text == clause
    assert result.compilation.replay.state.children[0].text == "Art. 2. Nowe."


@pytest.mark.parametrize(
    "operand",
    [
        "Art. 2 ustawy z dnia 2 lutego 2018 r. o trzecim celu",
        "W art. 2 zgodnie z przepisami (Dz. U. z 2019 r. poz. 1)",
        "W art. 2 ustawy z dnia 1 stycznia 2019 r. o pierwszym celu "
        "(Dz. U. z 2019 r. poz. 1) oraz ustawy z dnia 1 stycznia 2019 r. o trzecim celu",
        "W art. 2 ustawy z dnia 1 stycznia 2019 r. o pierwszym celu "
        "(Dz. U. z 2019 r. poz. 1) oraz (Dz. U. z 2018 r. poz. 900)",
    ],
)
def test_direct_and_ancillary_act_references_do_not_take_singleton_fallback(operand: str) -> None:
    archive = _compound_target_archive()
    source_base = "https://api.sejm.gov.pl/eli/acts/DU/2020/100"
    archive.payloads[source_base] = _metadata("DU/2020/100", target_id="DU/2019/1")
    archive.payloads[source_base + "/text.html"] = (
        f"<div id='arti_1'><div id='arti_1-pass_1'>{operand} otrzymuje brzmienie: „ 2. Obcy. ”"
        "</div><div id='arti_1-pass_2'>Treść.</div></div>"
    ).encode()
    result = compile_poland_archive_pilot(
        archive, source_work_id="DU/2020/100", target_work_id="DU/2019/1", strict=True,
    )
    assert result.operation_count == result.replay_applied_count == 0
    assert any(
        item.rule_id == "POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED"
        and item.blocking and operand in item.snippet
        for item in result.residuals
    )


def test_named_act_date_and_original_issue_position_exclude_later_amender() -> None:
    archive = _named_original_publication_archive()
    original = compile_poland_archive_pilot(
        archive,
        source_work_id="DU/2020/100",
        target_work_id="DU/1968/63",
        strict=True,
    )
    later = compile_poland_archive_pilot(
        archive,
        source_work_id="DU/2020/100",
        target_work_id="DU/1984/129",
        strict=True,
    )

    assert original.disposition is PLArchivePilotDisposition.COMPILED
    assert original.extraction is not None
    assert original.extraction.target_element_ids == ("arti_1-pint_1",)
    assert original.operation_count == original.replay_applied_count == 1
    assert original.compilation is not None
    assert original.compilation.replay.residuals == ()
    assert original.compilation.replay.state.children[0].text == "Art. 2. new"

    assert later.extraction is not None
    assert "arti_1-pint_1" not in later.extraction.target_element_ids
    assert later.operation_count == later.replay_applied_count == 0
    assert later.compilation is None
    assert any(
        row.blocking
        and row.rule_id == "POLAND.EXTRACTION.NO_AMENDMENT_CLAUSES"
        for row in later.residuals
    )


def test_named_operands_exclude_same_position_and_later_amendment_citations_at_replay() -> None:
    archive = _cross_year_publication_archive()

    named = compile_poland_archive_pilot(
        archive,
        source_work_id="DU/2020/100",
        target_work_id="DU/2019/7",
        strict=True,
    )
    assert named.disposition is PLArchivePilotDisposition.COMPILED
    assert named.extraction is not None
    assert named.extraction.target_element_ids == ("arti_1-pint_1",)
    assert named.operation_count == 1
    assert named.replay_applied_count == 1

    for target in ("DU/2019/44", "DU/2020/44"):
        report = compile_poland_archive_pilot(
            archive,
            source_work_id="DU/2020/100",
            target_work_id=target,
            strict=True,
        )
        assert report.compilation is None
        assert report.operation_count == 0
        assert report.replay_applied_count == 0
        assert any(
            residual.blocking
            and residual.rule_id == "POLAND.PILOT.SOURCE_ADMISSION_BLOCKED"
            for residual in report.residuals
        )


def test_publication_citation_before_operand_does_not_bind_the_act_at_replay() -> None:
    archive = _cross_year_publication_archive(citation_before_operand=True)

    for target in ("DU/2019/7", "DU/2019/44", "DU/2020/44"):
        report = compile_poland_archive_pilot(
            archive,
            source_work_id="DU/2020/100",
            target_work_id=target,
            strict=True,
        )
        assert report.compilation is None
        assert report.operation_count == 0
        assert report.replay_applied_count == 0
        assert any(
            residual.blocking
            and residual.rule_id == "POLAND.PILOT.SOURCE_ADMISSION_BLOCKED"
            for residual in report.residuals
        )


def test_paragraph_heading_is_propagated_to_nested_leaf_units() -> None:
    structure = json.dumps(
        [
            {
                "id": "arti_1",
                "type": "arti",
                "name": "1",
                "children": [
                    {
                        "id": "para_3",
                        "type": "para",
                        "name": "3",
                        "children":[
                            {
                                "id": "pint_1",
                                "type": "pint",
                                "name": "1",
                            }
                        ],
                    }
                ],
            }
        ]
    ).encode("utf-8")
    html = (
        "<div id='arti_1'><div id='para_3'><div id='pint_1'>"
        "w art. 42 dodaje się ust. 3 w brzmieniu: „ 3. Nowa treść. ”"
        "</div></div></div>"
    ).encode()
    document = parse_poland_structure_bytes(
        structure,
        publication_id="DU/1966/151",
        structure_locator="https://example.test/struct",
        html_bytes=html,
    )

    units = extract_poland_amendment_clauses(
        document,
        source_work_id="DU/1966/151",
        target_work_id="DU/1960/121",
    )
    clause = next(unit for unit in units if unit.disposition is PLExtractionUnitDisposition.CLAUSE)
    assert clause.source_heading is not None
    assert clause.source_heading.kind.value == "section"
    assert clause.source_heading.label == "3"


def test_archive_pinned_reaches_shared_replay_with_wrapper_projection() -> None:
    report = compile_poland_archive_pilot(
        _archive(),
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.disposition is PLArchivePilotDisposition.COMPILED
    assert report.compilation is not None
    assert report.operation_count == 1
    assert report.replay_applied_count == 1
    assert [node.label for node in report.compilation.replay.state.children] == ["2", "2a"]
    assert report.replay_authorized is False


def test_archive_pinned_binds_position_across_sibling_eli_parts() -> None:
    report = compile_poland_archive_pilot(
        _position_part_archive(),
        source_work_id="DU/2013/590",
        target_work_id="DU/2013/39",
        strict=True,
    )

    assert report.disposition is PLArchivePilotDisposition.COMPILED
    assert report.compilation is not None
    assert report.replay_applied_count == 1
    body, annex = report.compilation.replay.state.children
    assert body.label == "1" and annex.kind is IRNodeKind.APPENDIX
    assert [node.label for node in annex.children] == ["13", "13a"]
    assert report.extraction is not None
    clause, = report.extraction.clauses
    assert clause.scope is not None and clause.scope.kind is PLTargetKind.ANNEX
    assert any(
        finding.rule_id == "POLAND.TARGET.EXACT_RESOLUTION" and finding.component.value == "anchor"
        for finding in report.compilation.binding.findings
    )


def test_archive_pinned_does_not_use_body_slot_for_annex_position() -> None:
    archive = _position_part_archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2013/39/struct"
    structure = json.loads(archive.payloads[locator])
    structure[1]["title"] = "Treść rozporządzenia"
    archive.payloads[locator] = json.dumps(structure, ensure_ascii=False).encode()
    html_locator = locator.removesuffix("/struct") + "/text.html"
    archive.payloads[html_locator] = archive.payloads[html_locator].decode().replace(
        "<h2>Załącznik</h2>", "<h2>Treść rozporządzenia</h2>",
    ).encode()

    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2013/590", target_work_id="DU/2013/39", strict=True,
    )

    assert report.compilation is not None
    assert report.replay_applied_count == 0
    assert [node.label for node in report.compilation.replay.state.children] == ["1", "13"]


@pytest.mark.parametrize("scope", ["W art. 9", "W § 9", "W art. 1", "W § 1", "W art. 1 ust. 2"])
@pytest.mark.parametrize("part", ["Załącznik", "Treść rozporządzenia"])
def test_archive_position_requires_the_declared_section_and_its_immediate_anchor(scope: str, part: str) -> None:
    archive = _position_part_archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2013/590/text.html"
    archive.payloads[source] = archive.payloads[source].decode().replace("W załączniku", scope).encode()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2013/39/struct"
    structure = json.loads(archive.payloads[locator])
    structure[1]["title"] = part
    archive.payloads[locator] = json.dumps(structure, ensure_ascii=False).encode()
    html_locator = locator.removesuffix("/struct") + "/text.html"
    archive.payloads[html_locator] = archive.payloads[html_locator].decode().replace(
        "<h2>Załącznik</h2>", f"<h2>{part}</h2>",
    ).encode()

    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2013/590", target_work_id="DU/2013/39", strict=True,
    )

    assert report.compilation is not None
    assert report.replay_applied_count == 0
    section, slot = report.compilation.replay.state.children
    assert section.label == "1"
    if part == "Załącznik":
        assert slot.kind is IRNodeKind.APPENDIX
        assert [node.label for node in slot.children] == ["13"]
    else:
        assert slot.label == "13"
    assert report.compilation.dry_run.would_apply_count == 0
    assert any(item.component.value == "anchor" for item in report.compilation.binding.residuals)


def test_archive_position_can_use_an_exact_immediate_section_descendant() -> None:
    archive = _position_part_archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2013/590/text.html"
    archive.payloads[source] = archive.payloads[source].decode().replace("W załączniku", "W § 1").encode()
    target = "https://api.sejm.gov.pl/eli/acts/DU/2013/39"
    structure = json.loads(archive.payloads[target + "/struct"])
    structure[0]["children"][0]["children"] = structure[1]["children"]
    structure[1]["children"] = [{"id": "pass_13a", "type": "pass", "name": "13a", "title": "13a."}]
    archive.payloads[target + "/struct"] = json.dumps(structure, ensure_ascii=False).encode()
    archive.payloads[target + "/text.html"] = _publication_html(
        _printed_part(1, "Treść rozporządzenia", "<div id='para_1'>§ 1.<div id='pass_13'>13. old</div></div>"),
        _printed_part(2, "Załącznik", "<div id='pass_13a'>13a. unrelated annex entry</div>"),
    )

    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2013/590", target_work_id="DU/2013/39", strict=True,
    )

    assert report.compilation is not None
    assert report.replay_applied_count == 1
    section, annex = report.compilation.replay.state.children
    assert [node.label for node in section.children] == ["13", "13a"]
    assert "Benazir YG" in section.children[1].text
    assert annex.kind is IRNodeKind.APPENDIX
    assert annex.children[0].text == "13a. unrelated annex entry"


def test_archive_pinned_keeps_nonblocking_metadata_candidate_out_of_error_disposition() -> None:
    archive = _archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2011/676"
    metadata = json.loads(archive.payloads[source].decode("utf-8"))
    metadata["entryIntoForce"] = "2024-02-01"
    archive.payloads[source] = json.dumps(metadata).encode("utf-8")

    report = compile_poland_archive_pilot(
        archive,
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.disposition is PLArchivePilotDisposition.COMPILED
    assert any(
        item.rule_id == "POLAND.PILOT.METADATA_EFFECTIVE_DATE_CANDIDATE"
        and not item.blocking
        for item in report.residuals
    )


def test_proved_commencement_attaches_to_replayed_programme_without_promoting_candidate() -> None:
    archive = _archive()
    source = "DU/2011/676"
    source_base = f"https://api.sejm.gov.pl/eli/acts/{source}"
    metadata = json.loads(archive.payloads[source_base].decode("utf-8"))
    metadata["entryIntoForce"] = "2024-02-01"
    metadata["legalStatusDate"] = "1999-05-05"
    archive.payloads[source_base] = json.dumps(metadata).encode("utf-8")
    structure = json.loads(archive.payloads[source_base + "/struct"].decode("utf-8"))
    structure[0]["children"].append(
        {
            "id": "arti_2",
            "type": "arti",
            "name": "2",
            "title": "Art. 2.",
            "children": [],
        }
    )
    archive.payloads[source_base + "/struct"] = json.dumps(structure).encode("utf-8")
    source_html = archive.payloads[source_base + "/text.html"].decode("utf-8")
    archive.payloads[source_base + "/text.html"] = (
        source_html + "<div id='arti_2'>Ustawa wchodzi w życie z dniem 1 stycznia 2025 r.</div>"
    ).encode("utf-8")

    report = compile_poland_archive_pilot(
        archive,
        source_work_id=source,
        target_work_id="DU/2000/718",
    )

    assert report.disposition is PLArchivePilotDisposition.COMPILED
    assert report.compilation is not None
    assert report.replay_applied_count == 1
    assert [node.label for node in report.compilation.replay.state.children] == ["2", "2a"]
    assert len(report.compilation.temporal_events) == 1
    event = report.compilation.temporal_events[0]
    assert isinstance(event, TemporalEvent)
    assert event.event_id == "DU/2011/676:commencement:0"
    assert event.kind == "commence"
    assert event.effective == "2025-01-01"
    assert event.target_operation is None
    assert event.scope.exact_addresses == ()
    assert event.scope.target_statute == "DU/2011/676"
    operation_effectives = [
        "" if operation.source is None else operation.source.effective
        for operation in report.compilation.lowered.operations
    ]
    assert operation_effectives == [""]
    assert "2024-02-01" not in {event.effective, *operation_effectives}
    assert "1999-05-05" not in {event.effective, *operation_effectives}
    assert any(
        item.rule_id == "POLAND.PILOT.METADATA_EFFECTIVE_DATE_CANDIDATE"
        and not item.blocking
        and item.snippet == "2024-02-01"
        for item in report.residuals
    )
    compiled = report.to_jsonable()["compilation"]
    assert isinstance(compiled, dict)
    assert compiled["temporal_events"] == [
        {
            "event_id": "DU/2011/676:commencement:0",
            "kind": "commence",
            "effective": "2025-01-01",
            "replay_authorized": False,
        }
    ]
    assert compiled["replay_authorized"] is False
    assert report.replay_authorized is False
    assert report.compilation.replay_authorized is False


def test_archive_pinned_blocks_html_only_source_admission() -> None:
    report = compile_poland_archive_pilot(
        _archive(with_pdf=False),
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.disposition is PLArchivePilotDisposition.PARTIAL
    assert report.compilation is None
    assert any(item.rule_id == "POLAND.PILOT.PDF_CORROBORATION_PENDING" for item in report.residuals)


def test_archive_pinned_blocks_api_official_pdf_byte_disagreement() -> None:
    archive = _archive()
    source_landing = official_journal_landing_locator(PLPublicationRef.parse("DU/2011/676"))
    archive.payloads[f"{source_landing}/D2011117067601.pdf"] = b"%PDF-different"

    report = compile_poland_archive_pilot(
        archive,
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.extraction is not None
    assert report.extraction.official_pdf_present is False
    assert any(
        item.rule_id == "POLAND.EXTRACTION.API_OFFICIAL_PDF_DISAGREEMENT"
        for item in report.residuals
    )


def test_archive_pinned_selects_unique_api_match_among_auxiliary_official_pdfs() -> None:
    archive = _archive()
    source = PLPublicationRef.parse("DU/2011/676")
    source_landing = official_journal_landing_locator(source)
    auxiliary_pdf = f"{source_landing}/D2011117067602.pdf"
    archive.payloads[source_landing] = (
        f"<a href='{source_landing}/D2011117067601.pdf'>body</a>"
        f"<a href='{auxiliary_pdf}'>cover</a>"
    ).encode()
    archive.payloads[auxiliary_pdf] = b"%PDF-1.7 auxiliary-cover"

    report = compile_poland_archive_pilot(
        archive,
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.extraction is not None
    assert report.extraction.official_pdf_present
    assert report.extraction.official_pdf_locator.endswith("D2011117067601.pdf")
    assert report.extraction.pdf_correspondence_status == (
        "api_pdf_matches_official_pdf_bytes"
    )
    auxiliary = [
        item
        for item in report.residuals
        if item.rule_id == "POLAND.EXTRACTION.OFFICIAL_PDF_AUXILIARY"
    ]
    assert len(auxiliary) == 1
    assert not auxiliary[0].blocking


def test_archive_pinned_preserves_structural_parse_rule_on_duplicate_ids() -> None:
    archive = _archive()
    source_base = "https://api.sejm.gov.pl/eli/acts/DU/2011/676"
    archive.payloads[source_base + "/struct"] = json.dumps(
        [
            {"id": "part_1", "type": "part", "children": []},
            {"id": "part_1", "type": "part", "children": []},
        ]
    ).encode()

    report = compile_poland_archive_pilot(
        archive,
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.disposition is PLArchivePilotDisposition.BLOCKED
    assert report.compilation is None
    assert len(report.residuals) == 1
    residual = report.residuals[0]
    assert residual.rule_id == "POLAND.STRUCT.DUPLICATE_ELEMENT_ID"
    assert "path=$[1].id" in residual.reason
    assert residual.snippet == "part_1"


def test_archive_pinned_preserves_target_structural_parse_rule_on_duplicate_ids() -> None:
    archive = _archive()
    target_base = "https://api.sejm.gov.pl/eli/acts/DU/2000/718"
    archive.payloads[target_base + "/struct"] = json.dumps(
        [
            {"id": "part_1", "type": "part", "children": []},
            {"id": "part_1", "type": "part", "children": []},
        ]
    ).encode()

    report = compile_poland_archive_pilot(
        archive,
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.disposition is PLArchivePilotDisposition.BLOCKED
    assert report.compilation is None
    residual = next(
        item for item in report.residuals if item.locator == target_base + "/struct"
    )
    assert residual.rule_id == "POLAND.STRUCT.DUPLICATE_ELEMENT_ID"
    assert "path=$[1].id" in residual.reason
    assert residual.snippet == "part_1"


def test_archive_pinned_does_not_infer_unrelated_target_from_relations() -> None:
    report = compile_poland_archive_pilot(
        _archive(related=False),
        source_work_id="DU/2011/676",
        target_work_id="DU/2000/718",
    )

    assert report.disposition is PLArchivePilotDisposition.PARTIAL
    assert report.compilation is None
    assert any(item.rule_id == "POLAND.EXTRACTION.TARGET_NOT_RELATION" for item in report.residuals)


def test_extraction_preserves_ambiguous_context_scope_and_visits_children() -> None:
    source = "DU/1996/350"
    target = "DU/1980/1"
    structure = json.dumps(
        [
            {
                "id": "chpt_1",
                "type": "chpt",
                "title": "Rozdział 1",
                "children": [
                    {
                        "id": "arti_1",
                        "type": "arti",
                        "name": "1",
                        "title": "Art. 1.",
                        "children": [
                            {
                                "id": "arti_1-pint_1",
                                "type": "pint",
                                "name": "1",
                                "title": "1)",
                            }
                        ],
                    }
                ],
            }
        ],
        ensure_ascii=False,
    ).encode("utf-8")
    html = (
        "<div id='chpt_1'>w art. 5 i art. 6:"
        "<div id='arti_1'>Art. 1."
        "<div id='arti_1-pint_1'>"
        "1) w art. 5 wyrazy „stare” zastępuje się wyrazami „nowe”."
        "</div></div></div>"
    ).encode()
    from lawvm.poland.structural_source import parse_poland_structure_bytes

    document = parse_poland_structure_bytes(
        structure,
        publication_id=source,
        structure_locator="https://example.test/struct",
        html_bytes=html,
    )

    units = extract_poland_amendment_clauses(
        document,
        source_work_id=source,
        target_work_id=target,
    )

    ambiguous = next(unit for unit in units if unit.element_id == "chpt_1")
    assert ambiguous.disposition is PLExtractionUnitDisposition.RESIDUAL
    assert ambiguous.rule_id == "POLAND.AST.DECLARED_SCOPE_AMBIGUOUS"
    assert "art. 5 i art. 6" in ambiguous.reason
    child = next(unit for unit in units if unit.element_id == "arti_1-pint_1")
    assert child.disposition is PLExtractionUnitDisposition.RESIDUAL
    assert child.rule_id == ambiguous.rule_id
    assert child.scope is None


@pytest.mark.parametrize("duplicate_first", [True, False])
def test_duplicate_html_leaf_withholds_both_wordings_and_preserves_its_sibling(duplicate_first: bool) -> None:
    archive = _archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2011/676"
    rows = json.loads(archive.payloads[source + "/struct"])
    rows[0]["children"][0]["children"].append({"id": "point2", "type": "pint", "name": "2"})
    archive.payloads[source + "/struct"] = json.dumps(rows).encode()
    first = '<div id="arti_1-pint_1">1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. first ”;</div>'
    second = first.replace("first", "second")
    sibling = '<div id="point2">2) po art. 2 dodaje się art. 2b w brzmieniu: „ Art. 2b. sibling ”;</div>'
    leaves = second + first if duplicate_first else first + second
    archive.payloads[source + "/text.html"] = (
        '<div id="arti_1">Art. 1. W ustawie wprowadza się następujące zmiany: ' + leaves + sibling + '</div>'
    ).encode()
    report = compile_poland_archive_pilot(archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True)
    assert report.compilation is not None
    assert [(node.label, node.text.strip()) for node in report.compilation.replay.state.children] == [
        ("2", "Art. 2. Existing."), ("2b", "Art. 2b. sibling"),
    ]
    refusal, = (r for r in report.residuals if r.rule_id == "POLAND.HTML.AMBIGUOUS_STRUCTURAL_UNIT")
    assert refusal.locator == source + "/text.html"
    assert refusal.blocking and "first" in refusal.snippet and "second" in refusal.snippet


@pytest.mark.parametrize("element", ["arti_2", "presentation"])
def test_only_a_duplicate_target_unit_prevents_use_of_the_target_text(element: str) -> None:
    archive = _archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2000/718/text.html"
    extra = f"<p id='{element}'>Other wording</p>".encode()
    archive.payloads[locator] = b"<body>" + archive.payloads[locator] + extra + extra + b"</body>"
    report = compile_poland_archive_pilot(archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True)
    if element == "arti_2":
        assert report.disposition is PLArchivePilotDisposition.BLOCKED
        assert report.compilation is None
        refusal, = (r for r in report.residuals if r.rule_id == "POLAND.HTML.AMBIGUOUS_STRUCTURAL_UNIT")
        assert refusal.locator == locator and refusal.blocking
    else:
        assert report.compilation is not None
        assert report.compilation.replay.state.children[-1].label == "2a"


@pytest.mark.parametrize("side", ["source", "target"])
@pytest.mark.parametrize("wrapper", [
    "<template>{}</template>",
    "<datalist><option>{}</option></datalist>",
    "<svg><desc>{}</desc></svg>",
    "<span class='xHidden'>{}</span>",
    "<blockquote>{}</blockquote>",
    "<div class='cite-body'>{}</div>",
    "<span style='display:none'>{}</span>",
    "<a class='gloss-link tooltip' href='#gloss-1'><sup>1)</sup>"
    "<span class='tooltip-text'>{}</span></a>",
    "<div class='cite-box'><div class='qmark-opn'>„</div><div class='cite-body'>{}</div>"
    "<div class='qmark-cls'>”</div></div>",
])
def test_numbered_unit_cannot_take_operative_words_from_another_role(side: str, wrapper: str) -> None:
    archive = _archive()
    work = "DU/2011/676" if side == "source" else "DU/2000/718"
    locator = f"https://api.sejm.gov.pl/eli/acts/{work}/text.html"
    content = archive.payloads[locator].decode()
    start = content.rindex("'>") + 2
    end = content.index("</div>", start)
    original = content[start:end]
    archive.payloads[locator] = (content[:start] + wrapper.format(original) + content[end:]).encode()
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.operation_count == report.replay_applied_count == 0
    assert any(
        row.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY" and row.blocking
        and row.locator == locator and original in row.snippet for row in report.residuals
    )


def test_numbered_instruction_in_template_cannot_take_a_siblings_authority() -> None:
    archive = _archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2011/676"
    tree = json.loads(archive.payloads[source + "/struct"])
    tree[0]["children"][0]["children"].append({"id": "point2", "type": "pint", "name": "2"})
    archive.payloads[source + "/struct"] = json.dumps(tree).encode()
    first = '<div id="arti_1-pint_1">1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. hidden ”;</div>'
    second = '<div id="point2">2) po art. 2 dodaje się art. 2b w brzmieniu: „ Art. 2b. sibling ”;</div>'
    archive.payloads[source + "/text.html"] = (
        '<div id="arti_1">Art. 1. W ustawie wprowadza się następujące zmiany: '
        '<template>' + first + '</template>' + second + '</div>'
    ).encode()
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.compilation is not None
    assert [(node.label, node.text.strip()) for node in report.compilation.replay.state.children] == [
        ("2", "Art. 2. Existing."), ("2b", "Art. 2b. sibling"),
    ]
    assert any(
        r.blocking and r.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"
        and r.locator == source + "/text.html" and "hidden" in r.snippet for r in report.residuals
    )

def test_editorial_class_cannot_remove_an_operative_restriction() -> None:
    archive = _archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2011/676/text.html"
    qualification = "wyłącznie w tabeli."
    archive.payloads[locator] = archive.payloads[locator].replace(
        b";</div>", f"<div class='gloss-section'>{qualification}</div>;</div>".encode(),
    )
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.operation_count == report.replay_applied_count == 0
    assert any(r.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY" and r.blocking
               and qualification in r.snippet for r in report.residuals)


def test_target_article_nested_in_a_declared_peer_cannot_anchor_an_insertion() -> None:
    archive = _archive()
    base = "https://api.sejm.gov.pl/eli/acts/DU/2000/718"
    structure = json.loads(archive.payloads[base + "/struct"])
    structure[0]["children"].append({"id": "arti_3", "type": "arti", "name": "3", "title": "Art. 3."})
    archive.payloads[base + "/struct"] = json.dumps(structure).encode()
    archive.payloads[base + "/text.html"] = (
        b"<div id='arti_3'>Art. 3. Real.<div id='arti_2'>Art. 2. Phantom.</div></div>"
    )
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.compilation is None and report.replay_applied_count == 0
    assert any(r.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY" and r.blocking
               and "Art. 2. Phantom." in r.snippet for r in report.residuals)

@pytest.mark.parametrize(
    ("title", "before", "after", "inserted"),
    [
        ("1)", "", " po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. New. ”;", True),
        ("Rozdział pierwszy", "", "1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. New. ”;", False),
        ("wyłącznie w tabeli.", "", "1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. New. ”;", False),
        ("wyłącznie w tabeli.", "<span>1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. New. ”</span>"
         "<div class='part'>", "</div>;", False),
        ("1) po art. 2 dodaje się art. 2a w brzmieniu: „ Art. 2a. New. ”;", "", "", False),
        ("1) po art. 2 dodaje się art. 2a w brzmieniu:", "", "„ Art. 2a. New. ”;", False),
        ("„ Art. 2a. New. ”", "1) po art. 2 dodaje się art. 2a w brzmieniu:", ";", False),
    ],
)
def test_only_the_body_of_a_numbered_unit_supplies_its_instruction(
    title: str, before: str, after: str, inserted: bool,
) -> None:
    archive = _archive()
    base = "https://api.sejm.gov.pl/eli/acts/DU/2011/676"
    rows = json.loads(archive.payloads[base + "/struct"])
    rows[0]["children"][0]["children"][0]["title"] = title
    archive.payloads[base + "/struct"] = json.dumps(rows).encode()
    archive.payloads[base + "/text.html"] = (
        "<div id='arti_1'>Art. 1. W ustawie wprowadza się następujące zmiany: "
        f"<div id='arti_1-pint_1'>{before}<h3>{title}</h3>{after}</div></div>"
    ).encode()
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.replay_applied_count == int(inserted)
    if inserted:
        assert report.compilation is not None
        assert report.compilation.replay.state.children[-1].text.strip() == "Art. 2a. New."
    else:
        assert any(r.blocking for r in report.residuals)


@pytest.mark.parametrize(
    ("notes", "foreign", "applied"),
    [((), False, False), (("unrelated",), False, False), (("wyłącznie w tabeli.",) * 2, False, False),
     (("wyłącznie w tabeli.",), True, False), (("wyłącznie w tabeli.",), False, True)],
)
def test_editorial_link_must_identify_one_matching_printed_note(
    notes: tuple[str, ...], foreign: bool, applied: bool,
) -> None:
    archive = _archive()
    base = "https://api.sejm.gov.pl/eli/acts/DU/2011/676"
    locator = base + "/text.html"
    link = (
        "<a class='gloss-link tooltip' href='#gloss-1'><sup>1)</sup>"
        "<span class='tooltip-text'>wyłącznie w tabeli.</span></a>"
    )
    entries = "".join(f"<div class='gloss' id='gloss-1'><div>1)</div><div>{item}</div></div>" for item in notes)
    body = archive.payloads[locator].decode().replace(";</div>", link + ";</div>")
    next_part = "</section><section id='part_2'><div class='part'></div>" if foreign else ""
    archive.payloads[locator] = (
        f"<div class='parts'><section id='part_1'><div class='part'>{body}</div>{next_part}"
        f"<div class='gloss-section'>{entries}</div></section></div>"
    ).encode()
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.operation_count == report.replay_applied_count == int(applied)
    if applied:
        assert report.compilation is not None
        assert report.compilation.replay.state.children[-1].text.strip() == "Art. 2a. inserted"
    else:
        assert any(r.blocking and r.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"
                   and "wyłącznie w tabeli." in r.snippet for r in report.residuals)


def _body_article_checkpoint(archive: _Archive, text: str = "Art. 2. Existing.") -> PLCheckpointStructuralComparison:
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2000/718"
    original = IRNode(kind=IRNodeKind.BODY, children=(
        IRNode(kind=IRNodeKind.SECTION, label="2", text=text),
    ))
    return compare_poland_checkpoint_structural_archive(
        original, archive, checkpoint_id="DU/2000/718", legal_as_of="2024-01-03",
        publication_id="DU/2000/718", structure_locator=locator + "/struct",
        html_locator=locator + "/text.html", flatten_presentation_wrappers=True,
    )


@pytest.mark.parametrize(("markup", "declared_type", "proved"), [
    ("Załącznik nr 7 -", "part", True),
    ("<span class='hidden' hidden>Załącznik nr 7</span> -", "part", False),
    ("Załącznik nr 7 -", "arti", False),
])
def test_printed_appendix_cannot_supply_a_body_article(
    markup: str, declared_type: str, proved: bool,
) -> None:
    archive = _archive()
    target = "https://api.sejm.gov.pl/eli/acts/DU/2000/718"
    rows = json.loads(archive.payloads[target + "/struct"])
    rows[0].update(title="Załącznik nr 7 - ", type=declared_type)
    if declared_type == "arti":
        rows[0].update(name="2", children=[])
    entry = "<div id='arti_2'>Art. 2. Existing.</div>" if declared_type == "part" else "<p>Art. 2. Existing.</p>"
    archive.payloads[target + "/struct"] = json.dumps(rows).encode()
    archive.payloads[target + "/text.html"] = _publication_html(_printed_part(1, markup, entry))
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.replay_applied_count == 0
    compare = _body_article_checkpoint(archive)
    if proved:
        assert report.compilation is not None
        annex, = report.compilation.replay.state.children
        assert annex.kind is IRNodeKind.APPENDIX and annex.label == "7"
        assert annex.children[0].text == "Art. 2. Existing."
        assert report.compilation.binding.residuals[0].rule_id == "POLAND.TARGET.EXACT_ABSENT"
        assert compare.disposition is PLCheckpointStructuralDisposition.DIVERGENCE
    else:
        assert report.compilation is None
        assert compare.residual is not None
        assert compare.residual.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"


@pytest.mark.parametrize(("declared_id", "leaf"), [
    ("arti_2", "<div id='arti_2' data-id='arti_2_1' class='unit unit_arti'><h3>Art. 2<sup>1</sup>.</h3>Existing.</div>"),
    ("arti_2_1", "<div id='arti_2_1' data-id='arti_2_1' class='unit unit_arti'><h3>Art. 2<sup>1</sup>.</h3>Existing.</div>"),
    ("arti_2", "<div id='arti_3'>Art. 3. Existing.</div>"),
    ("arti_2", "<div id='arti_2'><span class='xHidden'>(Dz. U. z 2024 r. poz. 718)</span> - </div>"),
])
def test_target_needs_its_own_numbered_wording(declared_id: str, leaf: str) -> None:
    archive = _archive()
    target = "https://api.sejm.gov.pl/eli/acts/DU/2000/718"
    rows = json.loads(archive.payloads[target + "/struct"])
    rows[0]["children"][0]["id"] = declared_id
    archive.payloads[target + "/struct"] = json.dumps(rows).encode()
    archive.payloads[target + "/text.html"] = leaf.encode()
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.compilation is None and report.replay_applied_count == 0
    assert any(row.blocking and row.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY" for row in report.residuals)
    compare = _body_article_checkpoint(archive)
    assert compare.residual is not None and compare.residual.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"


@pytest.mark.parametrize(("wording", "expected"), [
    ("<h3>Art. 2.</h3>Existing.", "Art. 2. Existing."),
    ("Art. 2. Existing.", "Art. 2. Existing."),
    ("Existing.", "Existing."),
    ("Art. 2. Art. 7 stanowi podstawę.", "Art. 2. Art. 7 stanowi podstawę."),
    (
        "<h3>Art. 2.</h3>Art. 396<sup>1</sup> § 2 i 3 nie stosuje się.",
        "Art. 2. Art. 396 1 § 2 i 3 nie stosuje się.",
    ),
    ("Art. 396<sup>1</sup> § 2 i 3 nie stosuje się.", "Art. 396 1 § 2 i 3 nie stosuje się."),
    ("<h3>Art. 7.</h3>Existing.", None),
    ("Art. 7. Existing.", None),
    ("Art. <span>7</span>. Existing.", None),
    ("§ 2. Existing.", None),
    ("Art. 2<sup>1</sup>. Existing.", None),
    ("<h3>Art. 2<sup>1</sup>.</h3>Existing.", None),
    ("Art. 2<sup>1</sup> <sup>2</sup>. Existing.", None),
    ("Art. 2.1. Existing.", None),
    ("<h3>Art. 2.</h3>Art. 7. Existing.", None),
    ("Art. 2. Art. 7. Existing.", None),
    ("Art. 2.", None),
    ("Art. 2", None),
])
def test_printed_article_number_binds_replay_and_checkpoint(wording: str, expected: str | None) -> None:
    archive = _archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2000/718/text.html"
    archive.payloads[locator] = f"<div id='arti_2'>{wording}</div>".encode()
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    comparison = _body_article_checkpoint(archive, expected or "Art. 2. Existing.")
    if expected is not None:
        assert report.compilation is not None and report.replay_applied_count == 1
        assert [(node.label, node.text.strip()) for node in report.compilation.replay.state.children] == [
            ("2", expected), ("2a", "Art. 2a. inserted"),
        ]
        assert comparison.disposition is PLCheckpointStructuralDisposition.MATCH
    else:
        assert report.compilation is None and report.replay_applied_count == 0
        assert any(row.blocking and row.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"
                   and row.locator == locator for row in report.residuals)
        assert comparison.residual is not None
        assert comparison.residual.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"


@pytest.mark.parametrize("prefix", ["<h3>Art. 7.</h3>", "Art. 7. "])
def test_contradicted_amendment_article_cannot_govern_its_children(prefix: str) -> None:
    archive = _archive()
    locator = "https://api.sejm.gov.pl/eli/acts/DU/2011/676/text.html"
    archive.payloads[locator] = archive.payloads[locator].replace(b"Art. 1. ", prefix.encode(), 1)
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.operation_count == report.replay_applied_count == 0
    assert any(row.blocking and row.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"
               and row.locator == locator and "Art. 7." in row.reason for row in report.residuals)


def test_amendment_source_heading_must_agree_with_the_declared_operand() -> None:
    archive = _archive()
    source = "https://api.sejm.gov.pl/eli/acts/DU/2011/676/text.html"
    archive.payloads[source] = archive.payloads[source].replace(
        b"id='arti_1-pint_1'>1)", b"id='arti_1-pint_1' class='unit unit_pint' data-id='none_2'><h3>2)</h3>",
    )
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.replay_applied_count == 0
    assert any(row.blocking and row.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY" and "2)" in row.snippet
               for row in report.residuals)


@pytest.mark.parametrize("side", ["source", "target"])
@pytest.mark.parametrize("printed", [True, False])
def test_matching_editorial_counterpart_must_be_visible(side: str, printed: bool) -> None:
    archive = _archive()
    work = "DU/2011/676" if side == "source" else "DU/2000/718"
    locator = f"https://api.sejm.gov.pl/eli/acts/{work}/text.html"
    qualifier = "wyłącznie w tabeli."
    link = (
        "<a class='gloss-link tooltip' href='#gloss-1'><sup>1)</sup>"
        f"<span class='tooltip-text'>{qualifier}</span></a>"
    )
    text = archive.payloads[locator].decode()
    body = text.replace(";</div>", link + ";</div>") if side == "source" else text.replace("</div>", link + "</div>")
    wording = qualifier if printed else f"<template>{qualifier}</template>"
    note = f"<div class='gloss-section'><div class='gloss' id='gloss-1'><div>1)</div><div>{wording}</div></div></div>"
    archive.payloads[locator] = _publication_html(
        _printed_part(1, "Treść ustawy", body).replace("</section>", note + "</section>"),
    )
    report = compile_poland_archive_pilot(
        archive, source_work_id="DU/2011/676", target_work_id="DU/2000/718", strict=True,
    )
    assert report.replay_applied_count == int(printed)
    if not printed:
        assert any(row.blocking and row.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY" and qualifier in row.snippet
                   for row in report.residuals)
    if side == "target":
        comparison = _body_article_checkpoint(archive)
        assert comparison.disposition is (
            PLCheckpointStructuralDisposition.MATCH if printed else PLCheckpointStructuralDisposition.RESIDUAL
        )
