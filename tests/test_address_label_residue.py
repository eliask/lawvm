"""Exercise heuristic structural-label observations and their addresses."""

import re
import time
from dataclasses import fields, replace
from itertools import product
from typing import Unpack

import pytest

from lawvm.api.document_invariants import (
    DocumentInvariantFinding,
    DocumentInvariantReport,
)
from lawvm.api.profiles import JurisdictionAdapter, adapter_for
from lawvm.api.service import SourceDocumentReader
from lawvm.corpus_store import CorpusStore, OraclePathIndexKwargs
from lawvm.core.address_label_residue import (
    AddressLabelResidue,
    NOT_STRUCTURAL_IDENTIFIER,
    PATH_SHAPED_LABEL,
    _CIRCLED_NUMBER,
    _LETTER_NUMBER_CODE,
    _NUMERIC_IDENTIFIER,
    _ROMAN_NUMERAL,
    _SHORT_ITEM_MARK,
    _SHORT_PLUS_ROMAN,
    address_label_residues,
    is_structural_identifier,
    structural_label_residue,
)
from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.finland.editorial_num_label import label_contains_editorial_num_prose
import lawvm.tools.fi_document_invariant_audit as fi_document_invariant_audit

_PREVIOUS_NUMERIC_IDENTIFIER = re.compile(
    r"^[0-9]+[a-z]{0,3}(?:[.\-][0-9]+)*[a-z]{0,3}\.?$"
)

_RAW_ROMAN_NUMERAL = re.compile(
    r"^(?=[ivxlcdm])m{0,4}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$"
)
_RAW_LETTER_NUMBER_CODE = re.compile(r"^[a-z]{1,3}[0-9]+[a-z]{0,3}$")
_RAW_SHORT_ITEM_MARK = re.compile(r"^[a-z]{1,3}$")
_RAW_CIRCLED_NUMBER = re.compile(r"^[①-⑳]$")
_RAW_SHORT_PLUS_ROMAN = re.compile(
    r"^[abefghjknopqrstuwyz]{1,3}(?=[ivxlcdm])m{0,4}(?:cm|cd|d?c{0,3})"
    r"(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$"
)


def test_words_are_not_identifiers_and_numbers_are() -> None:
    assert structural_label_residue("part", "PART 2") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("chapter", "CHAPTER 2") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("schedule", "SCHEDULE 1") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("part", "partition") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("section", "part") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("part", "2") == ()
    assert structural_label_residue("section", "10b") == ()
    assert structural_label_residue("section", "4A") == ()
    assert structural_label_residue("paragraph", "1.") == ()
    assert structural_label_residue("chapter", "b1") == ()
    assert structural_label_residue("chapter", "k21") == ()
    assert structural_label_residue("section", "4A-1") == ()
    assert structural_label_residue("section", "3-1a") == ()
    assert structural_label_residue("section", "11A-1a") == ()
    assert structural_label_residue("paragraph", "①") == ()
    assert structural_label_residue("article", "第一条") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("section", "aVIII") == ()
    assert structural_label_residue("section", "§14til91") == (NOT_STRUCTURAL_IDENTIFIER,)
    assert structural_label_residue("item", "a") == ()
    assert structural_label_residue("item", "bis") == ()


def test_long_roman_numerals_are_identifiers() -> None:
    assert is_structural_identifier("VIII")
    assert is_structural_identifier("XXXVIII")
    assert is_structural_identifier("xiv")
    assert not is_structural_identifier("PART")
    assert not is_structural_identifier("XXXX")
    assert structural_label_residue("part", "XXXVIII") == ()


def test_wrapped_classifiers_preserve_raw_pattern_matches() -> None:
    labels = (
        "",
        "I",
        "IV",
        "IX",
        "VIII",
        "XXXVIII",
        "MM",
        "PART",
        "XXXX",
        "IC",
        "b1",
        "B1",
        "k21",
        "part2",
        "1",
        "a",
        "bis",
        "word",
        "aix",
        "aVIII",
        "xiii",
        "①",
        "⑳",
        "㉑",
        "①①",
    )
    paired_patterns = (
        (_RAW_ROMAN_NUMERAL, _ROMAN_NUMERAL),
        (_RAW_LETTER_NUMBER_CODE, _LETTER_NUMBER_CODE),
        (_RAW_SHORT_ITEM_MARK, _SHORT_ITEM_MARK),
        (_RAW_SHORT_PLUS_ROMAN, _SHORT_PLUS_ROMAN),
    )

    for label in labels:
        folded = label.casefold()
        for raw_pattern, wrapped_pattern in paired_patterns:
            assert (raw_pattern.fullmatch(folded) is not None) == (
                wrapped_pattern.fullmatch(folded) is not None
            ), (label, raw_pattern.pattern)
        assert (_RAW_CIRCLED_NUMBER.fullmatch(label) is not None) == (
            _CIRCLED_NUMBER.fullmatch(label) is not None
        ), label


def test_statute_observer_covers_wrapped_label_families_without_mutation() -> None:
    labels = ("VIII", "PART", "b1", "PART2", "①", "㉑")
    statute = IRStatute(
        statute_id="address-label-classifier-liveness",
        title="Address label classifier liveness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=tuple(
                IRNode(kind=IRNodeKind.SECTION, label=label) for label in labels
            ),
        ),
    )
    original = statute.to_jsonable_dict()

    residues = address_label_residues(statute)

    assert [residue.address.leaf_label() for residue in residues] == [
        "PART",
        "PART2",
        "㉑",
    ]
    assert all(residue.code == NOT_STRUCTURAL_IDENTIFIER for residue in residues)
    assert statute.to_jsonable_dict() == original


def test_wrapped_identifier_classifiers_are_fast_on_hostile_labels() -> None:
    labels = (
        "i" * 12_000 + "z",
        "a" * 12_000 + "1",
        "a" * 12_000,
        "p" * 12_000 + "v",
        "①" * 12_000,
    )

    started = time.perf_counter()
    for label in labels:
        assert not is_structural_identifier(label)
    elapsed_ms = (time.perf_counter() - started) * 1_000

    assert elapsed_ms < 100, f"identifier classifier near-miss took {elapsed_ms:.1f} ms"


def test_numeric_suffix_is_bounded_without_a_numeric_separator() -> None:
    assert structural_label_residue("section", "12abc") == ()
    assert structural_label_residue("section", "12abc-3def") == ()
    assert structural_label_residue("section", "12abcd") == (
        NOT_STRUCTURAL_IDENTIFIER,
    )
    assert structural_label_residue("section", "12abcdef") == (
        NOT_STRUCTURAL_IDENTIFIER,
    )


def test_statute_observer_reports_long_numeric_suffix_without_mutation() -> None:
    statute = IRStatute(
        statute_id="address-label-observation",
        title="Address label observation",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="12abcdef"),
                IRNode(kind=IRNodeKind.SECTION, label="12abc"),
            ),
        ),
    )
    original = statute.to_jsonable_dict()

    residues = address_label_residues(statute)

    assert len(residues) == 1
    assert residues[0].code == NOT_STRUCTURAL_IDENTIFIER
    assert residues[0].address == LegalAddress(path=(("section", "12abcdef"),))
    assert "label=12abcdef" in residues[0].detail()
    assert statute.to_jsonable_dict() == original


def test_numeric_pattern_preserves_generated_separated_shapes() -> None:
    suffixes = ("", "a", "ab", "abc")
    numeric_spines = ("", "-2", ".2", ".2-3", "-2.3")
    for initial_suffix, spine, final_suffix, trailing_dot in product(
        suffixes,
        numeric_spines,
        suffixes,
        ("", "."),
    ):
        label = f"1{initial_suffix}{spine}{final_suffix}{trailing_dot}"
        previous_match = _PREVIOUS_NUMERIC_IDENTIFIER.fullmatch(label) is not None
        expected_match = previous_match and (
            bool(spine) or len(initial_suffix + final_suffix) <= 3
        )
        assert (_NUMERIC_IDENTIFIER.fullmatch(label) is not None) == expected_match, label


def test_numeric_identifier_classifier_is_fast_on_long_near_miss() -> None:
    labels = (
        "1" * 12_000 + "abcdef",
        ".".join("1" for _ in range(6_000)) + "abcd",
    )

    started = time.perf_counter()
    for _ in range(3):
        for label in labels:
            assert structural_label_residue("section", label) == (
                NOT_STRUCTURAL_IDENTIFIER,
            )
    elapsed_ms = (time.perf_counter() - started) * 1_000

    assert elapsed_ms < 100, f"numeric identifier near-miss took {elapsed_ms:.1f} ms"


def test_path_shaped_label_is_residue() -> None:
    assert structural_label_residue("section", "b1/k21/a15") == (
        NOT_STRUCTURAL_IDENTIFIER,
        PATH_SHAPED_LABEL,
    )
    assert structural_label_residue("section", "a15") == ()
    assert structural_label_residue("section", "10b") == ()


def test_walker_reports_part_residue_once() -> None:
    tree = IRNode(
        kind=IRNodeKind.PART,
        label="PART 4",
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    residues = address_label_residues(tree)
    assert [item.code for item in residues] == [NOT_STRUCTURAL_IDENTIFIER]
    assert residues[0].address.leaf_label() == "PART 4"
    assert residues[0].address.root is None
    assert "PART 4" in residues[0].detail()
    assert "does not establish legal invalidity" in residues[0].detail()


def test_statute_scan_preserves_duplicate_ordinals_and_supplement_root() -> None:
    source_label = "PART 4"
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.PART, label=source_label),
            IRNode(kind=IRNodeKind.PART, label=source_label),
        ),
    )
    statute = IRStatute(
        statute_id="address-label-residue-witness",
        title="Address label residue witness",
        body=body,
        supplements=(IRNode(kind=IRNodeKind.PART, label=source_label),),
    )
    original_statute_json = statute.to_jsonable_dict()

    residues = address_label_residues(statute)

    assert [residue.code for residue in residues] == [
        NOT_STRUCTURAL_IDENTIFIER,
        NOT_STRUCTURAL_IDENTIFIER,
        NOT_STRUCTURAL_IDENTIFIER,
    ]
    assert [residue.address.path for residue in residues] == [
        (("part", source_label),),
        (("part", source_label),),
        (("part", source_label),),
    ]
    assert [residue.address.ordinals for residue in residues] == [
        ((0, 1),),
        ((0, 2),),
        (),
    ]
    assert [residue.address.root for residue in residues] == [
        None,
        None,
        "supplements",
    ]
    assert len({residue.address for residue in residues}) == 3
    assert all(residue.address.leaf_label() == source_label for residue in residues)
    assert "root='supplements'" in residues[2].detail()
    assert "label=PART 4" in residues[2].detail()
    assert statute.to_jsonable_dict() == original_statute_json


def test_residue_keeps_complete_canonical_address() -> None:
    address = LegalAddress(
        path=(("section", "PART 4"),),
        special=FacetKind.HEADING,
        ordinals=((0, 2),),
        root="supplements",
    )

    residue = AddressLabelResidue(
        code=NOT_STRUCTURAL_IDENTIFIER,
        address=address,
    )

    assert residue.address is address
    assert residue.address.special is FacetKind.HEADING
    assert residue.address.ordinals == ((0, 2),)
    assert residue.address.root == "supplements"
    assert residue.address.path == address.path
    assert residue.address.leaf_kind() == "section"
    assert residue.address.leaf_label() == "PART 4"
    assert tuple(field.name for field in fields(AddressLabelResidue)) == (
        "code",
        "address",
    )
    assert "kind" not in AddressLabelResidue.__dict__
    assert "label" not in AddressLabelResidue.__dict__
    assert "path" not in AddressLabelResidue.__dict__
    assert residue.detail() == (
        f"{NOT_STRUCTURAL_IDENTIFIER}: observed label form matches a "
        "source-review heuristic; this does not establish legal invalidity "
        "or confirmed editorial decoration; "
        f"address={address!r}; label={address.leaf_label()[:400]}"
    )

    replacement_address = LegalAddress(
        path=(("section", "PART 5"),),
        special=FacetKind.HEADING,
        ordinals=((0, 3),),
        root="supplements",
    )
    replacement = replace(residue, address=replacement_address)
    assert replacement is not residue
    assert residue.address is address
    assert replacement.address is replacement_address
    assert replacement.address is not address
    assert "label=PART 5" in replacement.detail()


def test_residue_construction_requires_keyword_arguments() -> None:
    address = LegalAddress(path=(("section", "PART 4"),))
    residue = AddressLabelResidue(
        code=NOT_STRUCTURAL_IDENTIFIER,
        address=address,
    )

    assert residue.address is address
    pytest.raises(TypeError, AddressLabelResidue, NOT_STRUCTURAL_IDENTIFIER, address)


def test_finnish_editorial_glue_is_not_an_identifier() -> None:
    label = "10bmerkittykohtaoikaistu(v.1991,alkuperäinensanamuotokuului:10a"
    assert structural_label_residue("section", label) == (NOT_STRUCTURAL_IDENTIFIER,)
    assert label_contains_editorial_num_prose(label)


def test_document_audit_projects_synthetic_source_residues_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise parser-to-report projection, with no legal-validity claim."""

    source_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        '<act name="statute"><body>'
        '<section eId="sec_1"><num>1 a §</num><heading>First</heading>'
        "<content><p>Source fixture text.</p></content></section>"
        '<section eId="sec_2"><num>2 a §</num><heading>Second</heading>'
        "<content><p>Source fixture text.</p></content></section>"
        '<section eId="sec_3"><num>3 §</num><heading>Third</heading>'
        "<content><p>Source fixture text.</p></content></section>"
        "</body></act></akomaNtoso>"
    ).encode()
    modified_xml = source_xml
    substitutions = (
        (b"<num>1 a \xc2\xa7</num>", b"<num>PART 4</num>"),
        (b"<num>2 a \xc2\xa7</num>", b"<num>SCHEDULE 1</num>"),
    )
    for original, replacement_text in substitutions:
        assert modified_xml.count(original) == 1
        modified_xml = modified_xml.replace(original, replacement_text, 1)

    class FixtureCorpusStore(CorpusStore):
        def read_source(self, sid: str) -> bytes | None:
            raise AssertionError("fixture audit must not read corpus source")

        def read_oracle(self, sid: str) -> bytes | None:
            raise AssertionError("fixture audit must not read oracle text")

        def read_media(self, sid: str, filename: str) -> bytes | None:
            raise AssertionError("fixture audit must not read media")

        def read_corrigendum_media(self, sid: str, filename: str) -> bytes | None:
            raise AssertionError("fixture audit must not read corrigendum media")

        def read_attachment_media(self, sid: str, filename: str) -> bytes | None:
            raise AssertionError("fixture audit must not read attachments")

        def list_statute_ids(self) -> list[str]:
            raise AssertionError("fixture audit receives an explicit work list")

        def read_locator(self, locator: str) -> bytes | None:
            raise AssertionError("fixture XML is supplied through the reader")

        def oracle_path_index(
            self, **kwargs: Unpack[OraclePathIndexKwargs]
        ) -> dict[str, str]:
            raise AssertionError("fixture audit must not inspect oracle paths")

    def fixture_reader_factory(
        adapter: JurisdictionAdapter,
        *,
        cache_size: int,
    ) -> SourceDocumentReader:
        fixture_by_locator = {
            "finlex://sd/2023/19/fin/main.xml": modified_xml,
            "finlex://sd/2023/20/fin/main.xml": source_xml,
        }
        return SourceDocumentReader(
            adapter,
            locator_reader=fixture_by_locator.get,
            cache_size=cache_size,
        )

    monkeypatch.setattr(
        fi_document_invariant_audit,
        "SourceDocumentReader",
        fixture_reader_factory,
    )
    statute_ids = ("2023/19", "2023/20")
    reports: list[DocumentInvariantReport] = []
    summary = fi_document_invariant_audit.audit_fi_corpus(
        corpus=FixtureCorpusStore(),
        statute_ids=statute_ids,
        include_flat=False,
        on_report=reports.append,
    )

    assert summary.statutes_checked == 2
    assert tuple(report.work_id for report in reports) == statute_ids
    adapter = adapter_for("fi")
    source_review_code = "DOC.SOURCE.NOT_STRUCTURAL_IDENTIFIER"
    source_review_reports: list[tuple[DocumentInvariantFinding, ...]] = []
    for report, work_id, xml in zip(
        reports,
        statute_ids,
        (modified_xml, source_xml),
        strict=True,
    ):
        parsed_tree = adapter.parse_document(xml, "fi")
        residues = tuple(
            residue
            for residue in address_label_residues(parsed_tree)
            if residue.code == NOT_STRUCTURAL_IDENTIFIER
        )
        expected_rows = tuple(
            DocumentInvariantFinding(
                code=source_review_code,
                severity="error",
                work_id=work_id,
                language="fi",
                address="/".join(
                    f"{kind}:{label}" for kind, label in residue.address.path
                ),
                detail=residue.detail()[:400],
            )
            for residue in residues
        )
        actual_rows = tuple(
            finding for finding in report.findings if finding.code == source_review_code
        )
        assert actual_rows == expected_rows
        source_review_reports.append(actual_rows)

    assert tuple(
        residue.address.leaf_label()
        for residue in address_label_residues(adapter.parse_document(modified_xml, "fi"))
        if residue.code == NOT_STRUCTURAL_IDENTIFIER
    ) == ("part4", "schedule1")
    control_tree = adapter.parse_document(source_xml, "fi")
    assert tuple(child.label for child in control_tree.children) == ("1a", "2a", "3")
    assert not address_label_residues(control_tree)
    assert not source_review_reports[1]
    assert structural_label_residue("section", "1a") == ()
    assert structural_label_residue("section", "2a") == ()
