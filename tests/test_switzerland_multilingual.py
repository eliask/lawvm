from collections.abc import Callable
from dataclasses import replace
from datetime import date
from itertools import permutations
import time
from typing import cast

import pytest

from lawvm.core.akn_projection import AKN_NS
from lawvm.core.expression_account import LanguageTag
from lawvm.core.expression_policy import RequirementStatus
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.regex_safety import PrefilteredPattern
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.switzerland.alignment import CHAlignmentRelation, build_alignment
from lawvm.switzerland.amendment_surface import (
    CHCandidateDisposition,
    CHClauseUnit,
    CHLanguageSurfaceAccount,
)
from lawvm.switzerland.cross_language_admission import (
    CHAdmissionDisposition,
    CHSourceBoundAdmissionRequest,
    admit_cross_language,
    admit_source_bound_cross_language,
)
from lawvm.switzerland.dry_run import CHDryRunStatus, CHExpressionState, dry_run_operation
from lawvm.switzerland.evidence import build_replay_evidence_projection
from lawvm.switzerland.effect_terminal_account import CHEffectTerminalRow, CHEffectTerminalStatus, close_effect_terminal_account
from lawvm.switzerland.expected_expression import evaluate_swiss_expression
from lawvm.switzerland.identity import adapt_expression_ref, adapt_work_ref
from lawvm.switzerland.lowering import CHLoweredExpressionOperation, lower_admitted_operation
from lawvm.switzerland.parsers._common import (
    scan_article_heading,
    scan_article_labels,
    scan_paragraph_range,
)
from lawvm.switzerland.parsers.de import _ARTICLE_CONTINUATION_RE as _DE_ARTICLE_CONTINUATION_RE
from lawvm.switzerland.parsers.de import _ARTICLE_RE as _DE_ARTICLE_RE
from lawvm.switzerland.parsers.de import _PARAGRAPH_MARKER_RE as _DE_PARAGRAPH_MARKER_RE
from lawvm.switzerland.parsers.de import parse_de_clause
from lawvm.switzerland.parsers.de import parse_de_document
from lawvm.switzerland.parsers.fr import _ARTICLE_CONTINUATION_RE as _FR_ARTICLE_CONTINUATION_RE
from lawvm.switzerland.parsers.fr import _ARTICLE_RE as _FR_ARTICLE_RE
from lawvm.switzerland.parsers.fr import _PARAGRAPH_MARKER_RE as _FR_PARAGRAPH_MARKER_RE
from lawvm.switzerland.parsers.fr import parse_fr_clause
from lawvm.switzerland.parsers.fr import parse_fr_document
from lawvm.switzerland.parsers.it import _ARTICLE_CONTINUATION_RE as _IT_ARTICLE_CONTINUATION_RE
from lawvm.switzerland.parsers.it import _ARTICLE_RE as _IT_ARTICLE_RE
from lawvm.switzerland.parsers.it import _PARAGRAPH_MARKER_RE as _IT_PARAGRAPH_MARKER_RE
from lawvm.switzerland.parsers.it import parse_it_clause
from lawvm.switzerland.parsers.it import parse_it_document
from lawvm.switzerland.payload_surface import (
    payload_from_modification,
    payload_from_partial_article_item_modification,
    payload_from_partial_article_modification,
    payload_rebased_to_current_article,
    payload_from_source_unit,
)
from lawvm.switzerland.replay import dry_run_admitted_operations
from lawvm.switzerland.required_expression_profile import (
    CHExpressionRole,
    CHSourceCell,
    CHSourceCellStatus,
    DEFAULT_CH_SOURCE_PROFILE,
)
from lawvm.switzerland.source_dossier import CHSourceDossier
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHImpactWitness,
    CHLanguage,
    CHManifestationRelation,
    CHSourceRole,
    CHTransitionBundle,
    CHTransitionKey,
)
from lawvm.switzerland.source_tree import CHSourceDocument, CHSourceUnitKind, parse_source_document
from lawvm.switzerland.source_units import CHSourceUnitIndex

_WORK = "https://fedlex.data.admin.ch/eli/oc/2025/178"
_REPEAL_TARGET = "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"
_REPEAL_TITLES = {
    CHLanguage.DE: ("Musterverordnung vom 7. Oktober 1983", "Die ", "wird wie folgt geändert:"),
    CHLanguage.FR: ("Ordonnance du 7 octobre 1983", "L’", "est modifiée comme suit:"),
    CHLanguage.IT: ("Ordinanza del 7 ottobre 1983", "L’", "è modificata come segue:"),
}


def _artifact(language: CHLanguage) -> CHArtifactWitness:
    return CHArtifactWitness(
        work_uri=_WORK,
        expression_uri=f"{_WORK}/{language.value}",
        manifestation_uri=f"{_WORK}/{language.value}/xml",
        exemplar_uri=f"{_WORK}/{language.value}/xml/current",
        exemplar_relation=CHManifestationRelation.CURRENT,
        language=language,
        media_type="application/xml",
        source_role=CHSourceRole.OFFICIAL_COMPILATION_XML,
        artifact_role=CHArtifactRole.OFFICIAL_XML,
        retrieved_at="2026-08-11T12:00:00+00:00",
        archive_locator=f"farchive://ch/{language.value}/xml/current",
        sha256="sha256:" + {CHLanguage.DE: "d", CHLanguage.FR: "f", CHLanguage.IT: "a"}[language] * 64,
        byte_length=1,
    )


def _xml(language: CHLanguage) -> bytes:
    return (
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b'<act><article eId="art_61"><num>61</num><heading>Title</heading>'
        + f'<paragraph eId="art_61__para_1">{language.value} replacement</paragraph>'.encode()
        + b"</article></act></akomaNtoso>"
    )


def _account(language: CHLanguage) -> CHLanguageSurfaceAccount:
    artifact = _artifact(language)
    document = parse_source_document(artifact, _xml(language))
    article = document.by_local_name("article")[0]
    payload = payload_from_source_unit(document, article.unit_id)
    expression = adapt_expression_ref(_WORK, language)
    clause = CHClauseUnit(
        unit_id=f"clause-{language.value}",
        text={
            CHLanguage.DE: "Art. 61 wird wie folgt ersetzt",
            CHLanguage.FR: "Art. 61 est remplacé par la teneur suivante",
            CHLanguage.IT: "Art. 61 è sostituito con il seguente tenore",
        }[language],
        source_span="0:20",
        payload_unit_id=article.unit_id,
    )
    parser = {
        CHLanguage.DE: parse_de_clause,
        CHLanguage.FR: parse_fr_clause,
        CHLanguage.IT: parse_it_clause,
    }[language]
    candidate = parser(
        clause,
        expression=expression,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        payload=payload,
    )
    return CHLanguageSurfaceAccount(expression, (clause,), (candidate,))


def test_source_tree_is_lossless_and_article_maps_to_core_section() -> None:
    document = parse_source_document(_artifact(CHLanguage.DE), _xml(CHLanguage.DE))
    assert document.token_tape.coverage_complete
    assert sum(len(token.raw) for token in document.token_tape.tokens) == len(_xml(CHLanguage.DE))
    article = document.by_local_name("article")[0]
    index = CHSourceUnitIndex.build(document)
    assert index.get(article.unit_id).require_one(subject=article.unit_id) is article
    assert index.by_source_eid("art_61").require_one(subject="art_61") is article
    resolution = index.resolve_address(article.unit_id)
    assert resolution.address is not None
    assert resolution.address.path == (("section", "61"),)
    assert document.to_ir_node_for(article.unit_id).kind is IRNodeKind.SECTION


def test_source_document_rejects_nonreciprocal_parent_edges() -> None:
    artifact = _artifact(CHLanguage.DE)
    document = parse_source_document(artifact, _xml(CHLanguage.DE))
    article = document.by_local_name("article")[0]
    malformed = replace(article, parent_id="missing-parent")
    malformed_units = tuple(
        malformed if unit.unit_id == article.unit_id else unit for unit in document.units
    )
    with pytest.raises(ValueError, match="child/parent edge"):
        replace(document, units=malformed_units)


def test_source_index_normalizes_article_num_and_ir_flattens_document_wrappers() -> None:
    artifact = _artifact(CHLanguage.DE)
    xml = (
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><body><title><num>Art. 61</num><article eId=\"art_61\"><num>Art. 61</num>"
        b"<paragraph>new</paragraph></article></title></body></act></akomaNtoso>"
    )
    document = parse_source_document(artifact, xml)
    article = document.by_local_name("article")[0]
    resolution = CHSourceUnitIndex.build(document).resolve_address(article.unit_id)
    assert resolution.address is not None
    assert resolution.address.path[-1] == ("section", "61")
    assert document.to_ir_node().children
    assert document.to_ir_node().children[0].kind is not IRNodeKind.BODY


def test_source_index_recovers_article_prefix_from_editorial_num_heading() -> None:
    artifact = _artifact(CHLanguage.DE)
    xml = (
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b'<act><article eId="art_32_e_bis"><num>Art. 32ebis Eingefuegt durch '
        b'Ziff. I des BG vom 27. Sept. 2024</num><paragraph>new</paragraph>'
        b"</article></act></akomaNtoso>"
    )
    document = parse_source_document(artifact, xml)
    article = document.by_local_name("article")[0]
    assert article.label == "32ebis"
    assert any(
        finding.rule_id == "ch.source_tree.article_num_prefix_normalized.v1"
        and "32ebis" in finding.source_excerpt
        for finding in document.findings
    )
    resolution = CHSourceUnitIndex.build(document).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label="32ebis",
    )
    assert resolution.address is not None
    assert resolution.address.path == (("section", "32ebis"),)


def test_article_reference_heading_is_typed_and_selector_bearing_reference_stays_unowned() -> None:
    assert (
        scan_article_heading(
            "Art. 65a Übergangsbestimmung zur Änderung vom 27. September 2024",
            article_pattern=_DE_ARTICLE_RE,
            label="65a",
        )
        == "Übergangsbestimmung zur Änderung vom 27. September 2024"
    )
    assert (
        scan_article_heading(
            "Art. 61 Abs. 1 Bst. h",
            article_pattern=_DE_ARTICLE_RE,
            label="61",
        )
        is None
    )


def test_modification_payload_carries_exact_before_context_and_reference_heading() -> None:
    artifact = _artifact(CHLanguage.DE)
    source = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><mod><ref>Art. 61 Neuer Titel</ref><quotedStructure>"
        b"<paragraph eId='art_61__para_1'>new</paragraph>"
        b"</quotedStructure></mod></act></akomaNtoso>",
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_61'><num>Art. 61</num><heading>Alter Titel</heading>"
        b"<paragraph eId='art_61__para_1'>old</paragraph></article></act></akomaNtoso>",
    )
    modification = source.by_local_name("mod")[0]
    payload = payload_from_modification(
        source,
        modification.unit_id,
        label="61",
        before_document=before,
        heading_text="Neuer Titel",
    )

    assert [child.kind for child in payload.ir_node().children] == [
        IRNodeKind.NUM,
        IRNodeKind.HEADING,
        IRNodeKind.PARAGRAPH,
    ]
    assert payload.context_source_unit_ids
    assert payload.normalization_rule_ids == (
        "ch.payload.modification.carry_num_context.v1",
        "ch.payload.modification.reference_heading.v1",
    )


@pytest.mark.parametrize(
    ("language", "heading_clause", "parser"),
    [
        (CHLanguage.DE, "Gliederungstitel nach Art. 53", parse_de_document),
        (CHLanguage.FR, "Titres suivant l’art. 53", parse_fr_document),
        (CHLanguage.IT, "Titoli dopo l’articolo 53", parse_it_document),
    ],
)
def test_heading_after_article_is_retained_as_scope_receipt(
    language: CHLanguage,
    heading_clause: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    """A heading-after clause cannot authorize the Article 53 subtree."""

    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f"<act><mod><ref>{heading_clause}</ref></mod></act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_53'><num>53</num><paragraph>old</paragraph>"
        b"</article></act></akomaNtoso>",
    )
    account = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    )
    resolution = CHSourceUnitIndex.build(before).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label="53",
    )
    selection = account.select_target_label("53", address=resolution.address)
    assert selection.selected.candidates == ()
    assert len(selection.rejected) == 1
    candidate = account.candidates[0]
    assert candidate.disposition is CHCandidateDisposition.PATHOLOGY
    assert candidate.parser_rule_id == (
        f"ch.parser.{language.value}.heading_after_article_out_of_scope.v1"
    )
    assert any(
        residual.endswith("heading_after_article_out_of_scope.v1:53")
        for residual in candidate.residual_ids
    )
    assert "ch.surface.target_scope_rejected" in selection.rejected[0].residual_ids


@pytest.mark.parametrize(
    ("language", "heading_after", "heading_before", "article_ref", "parser"),
    [
        (
            CHLanguage.DE,
            "Gliederungstitel nach Art. 53",
            "Gliederungstitel vor Art. 54",
            "Art. 53a",
            parse_de_document,
        ),
        (
            CHLanguage.FR,
            "Titres suivant l’art. 53",
            "Titre précédant l’art. 54",
            "Art. 53a",
            parse_fr_document,
        ),
        (
            CHLanguage.IT,
            "Titoli dopo l’articolo 53",
            "Titolo prima dell’articolo 54",
            "Art. 53a",
            parse_it_document,
        ),
    ],
)
def test_adjacent_heading_placement_owns_absent_article_insertion(
    language: CHLanguage,
    heading_after: str,
    heading_before: str,
    article_ref: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f"<act><mod><ref>{heading_after}</ref></mod>"
            f"<mod><ref>{article_ref}</ref><quotedStructure>"
            "<paragraph><num>1</num><content><p>new article</p></content></paragraph>"
            "</quotedStructure></mod>"
            f"<mod><ref>{heading_before}</ref></mod></act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_53'><num>53</num><paragraph>old</paragraph></article>"
        b"<article eId='art_54'><num>54</num><paragraph>old</paragraph></article>"
        b"</act></akomaNtoso>",
    )
    account = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    )
    selected = account.select_target_label("53a").selected
    candidate = selected.ready_candidates[0]
    assert candidate.action is StructuralAction.INSERT
    assert candidate.parser_rule_id == f"ch.parser.{language.value}.whole_article_insert.v1"
    assert candidate.payload is not None
    assert "ch.payload.adjacent_heading_placement.v1" in candidate.payload.normalization_rule_ids


@pytest.mark.parametrize(
    ("language", "migration", "placement", "section_quote", "parser"),
    [
        (
            CHLanguage.DE,
            "Bisheriger Art. 59",
            "Einfügen vor dem 4. Titel",
            "5.Abschnitt: Informations- und Dokumentationssysteme",
            parse_de_document,
        ),
        (
            CHLanguage.FR,
            "Ex-art. 59",
            "Insérer avant le titre 4",
            "Section 5 Systèmes d’information et de documentation",
            parse_fr_document,
        ),
        (
            CHLanguage.IT,
            "Ex art. 59",
            "Inserire prima del titolo quarto",
            "Sezione 5: Sistemi d’informazione e di documentazione",
            parse_it_document,
        ),
    ],
)
def test_section_rebirth_compound_insert_owns_parent_write(
    language: CHLanguage,
    migration: str,
    placement: str,
    section_quote: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    """A moved old label plus a new section and same-label quote is one family."""

    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "<act>"
            f"<mod><ref>Art. 58a</ref><quotedStructure><paragraph>{migration}</paragraph></quotedStructure></mod>"
            f"<mod><ref>{placement}</ref><quotedStructure><paragraph>{section_quote}</paragraph></quotedStructure></mod>"
            "<mod><ref>Art. 59</ref><quotedStructure>"
            "<paragraph><num>1</num><content><p>new one</p></content></paragraph>"
            "<paragraph><num>2</num><content><p>new two</p></content></paragraph>"
            "</quotedStructure></mod>"
            "</act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><part><num>3</num><chapter><num>3</num><section><num>4</num>"
        b"<article><num>59</num><paragraph><num>1</num><content><p>old</p></content></paragraph>"
        b"</article></section></chapter></part></act></akomaNtoso>",
    )
    old_address = CHSourceUnitIndex.build(before).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label="59",
    ).address
    assert old_address is not None
    selected = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    ).select_target_label("59", address=old_address).selected
    assert selected.conservation_residual_ids == ()
    candidate = selected.ready_candidates[0]
    assert candidate.action is StructuralAction.INSERT
    assert candidate.parser_rule_id == f"ch.parser.{language.value}.section_rebirth_insert.v1"
    assert candidate.payload is not None
    assert candidate.payload.write_target is not None
    expected_section_label = {
        CHLanguage.DE: "5. Abschnitt:",
        CHLanguage.FR: "Section 5",
        CHLanguage.IT: "Sezione 5:",
    }[language]
    assert candidate.payload.write_target.path[-1] == ("section", expected_section_label)
    assert candidate.payload.ir_node().children[-1].label == "59"
    assert "ch.payload.section_rebirth.same_label_reborn.v1" in candidate.payload.normalization_rule_ids


def test_section_rebirth_requires_adjacent_source_rows() -> None:
    artifact = _artifact(CHLanguage.DE)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            "<act><mod><ref>Art. 58a</ref><quotedStructure><paragraph>Bisheriger Art. 59</paragraph></quotedStructure></mod>"
            "<mod><ref>Art. 10</ref><quotedStructure><paragraph>unrelated</paragraph></quotedStructure></mod>"
            "<mod><ref>Einfügen vor dem 4. Titel</ref><quotedStructure><paragraph>5.Abschnitt: Heading</paragraph></quotedStructure></mod>"
            "<mod><ref>Art. 59</ref><quotedStructure><paragraph><num>1</num><content><p>new</p></content></paragraph></quotedStructure></mod>"
            "</act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><article><num>59</num><paragraph>old</paragraph></article></act></akomaNtoso>',
    )
    selected = parse_de_document(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    ).select_target_label("59").selected
    assert not any(candidate.parser_rule_id.endswith("section_rebirth_insert.v1") for candidate in selected.candidates)


@pytest.mark.parametrize(
    ("language", "declaration", "parser"),
    [
        (CHLanguage.DE, "Art. 32ebis und 32eter Einfügen vor dem Gliederungstitel", parse_de_document),
        (CHLanguage.FR, "Insérer les art. 32ebis et 32eter avant le titre", parse_fr_document),
        (CHLanguage.IT, "Inserire gli art. 32ebis e 32eter prima del titolo", parse_it_document),
    ],
)
def test_explicit_whole_article_insertion_declaration_owns_insert_action(
    language: CHLanguage,
    declaration: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f"<act><mod><ref>{declaration}</ref><quotedStructure/></mod>"
            "<mod><ref>Art. 32ebis Heading</ref><quotedStructure>"
            "<paragraph><num>1</num><content><p>new article</p></content></paragraph>"
            "</quotedStructure></mod></act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_31'><num>Art. 31</num><paragraph>old</paragraph>"
        b"</article></act></akomaNtoso>",
    )
    account = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    )
    selected = account.select_target_label("32ebis").selected
    assert selected.conservation_residual_ids == ()
    candidate = selected.ready_candidates[0]
    assert candidate.action is StructuralAction.INSERT
    assert candidate.parser_rule_id == f"ch.parser.{language.value}.whole_article_insert.v1"
    assert candidate.payload is not None
    assert "ch.payload.whole_article_insert.quoted_article.v1" in candidate.payload.normalization_rule_ids


@pytest.mark.parametrize(
    ("language", "placement", "parser"),
    [
        (CHLanguage.DE, "Einfügen vor dem 6. Titel", parse_de_document),
        (CHLanguage.FR, "Insérer avant le titre 6", parse_fr_document),
        (CHLanguage.IT, "Inserire prima del titolo sesto", parse_it_document),
    ],
)
def test_adjacent_unlabelled_placement_declares_following_article_insert(
    language: CHLanguage,
    placement: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    """A generic placement row owns only its immediately following payload row."""

    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f"<act><mod><ref>{placement}</ref><quotedStructure/></mod>"
            "<mod><ref>Art. 62a Heading</ref><quotedStructure>"
            "<paragraph><num>1</num><content><p>new article</p></content></paragraph>"
            "</quotedStructure></mod></act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_61'><num>Art. 61</num><paragraph>old</paragraph>"
        b"</article></act></akomaNtoso>",
    )
    selected = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    ).select_target_label("62a").selected
    assert selected.conservation_residual_ids == ()
    candidate = selected.ready_candidates[0]
    assert candidate.action is StructuralAction.INSERT
    assert candidate.parser_rule_id == f"ch.parser.{language.value}.whole_article_insert.v1"


@pytest.mark.parametrize(
    ("language", "marker", "parser"),
    [
        (CHLanguage.DE, "Betrifft nur den italienischen Text.", parse_de_document),
        (CHLanguage.FR, "Ne concerne que le texte italien.", parse_fr_document),
    ],
)
def test_language_only_variant_is_typed_noop_candidate(
    language: CHLanguage,
    marker: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f"<act><mod><ref>Art. 32d Abs. 1</ref><quotedStructure>"
            f"<paragraph><num>1</num><content><p>{marker}</p></content></paragraph>"
            "</quotedStructure></mod></act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_32_d'><num>32d</num><paragraph>old</paragraph>"
        b"</article></act></akomaNtoso>",
    )
    selected = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    ).select_target_label("32d").selected
    assert selected.conservation_residual_ids == ()
    candidate = selected.ready_candidates
    assert candidate == ()
    local = selected.candidates[0]
    assert local.disposition is CHCandidateDisposition.LANGUAGE_LOCAL
    assert local.action is None
    assert local.payload is None
    assert local.parser_rule_id == f"ch.parser.{language.value}.language_local_variant.v1"


@pytest.mark.parametrize(
    ("language", "former_marker", "parser"),
    [
        (CHLanguage.DE, "Bisheriger Art. 59", parse_de_document),
        (CHLanguage.FR, "Ex-art. 59", parse_fr_document),
        (CHLanguage.IT, "Ex art. 59", parse_it_document),
    ],
)
def test_former_article_insert_carries_typed_renumber_witness(
    language: CHLanguage,
    former_marker: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f"<act><mod><ref>Art. 58a</ref><quotedStructure>"
            f"<paragraph><content><p>{former_marker}</p></content></paragraph>"
            "</quotedStructure></mod></act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_59'><num>59</num><heading>Former title</heading>"
        b"<paragraph><num>1</num><content><p>Former body</p></content></paragraph>"
        b"</article></act></akomaNtoso>",
    )
    selected = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    ).select_target_label("58a").selected

    assert selected.conservation_residual_ids == ()
    candidate = selected.ready_candidates[0]
    assert candidate.action is StructuralAction.INSERT
    assert candidate.parser_rule_id == f"ch.parser.{language.value}.article_migration_insert.v1"
    assert candidate.payload is not None
    assert candidate.payload.normalization_rule_ids == (
        "ch.payload.article_migration.renumber_existing_article.v1",
    )
    assert len(candidate.payload.migration_witnesses) == 1
    witness = candidate.payload.migration_witnesses[0]
    assert witness.event.kind == "renumber"
    assert witness.event.from_address.path == (("section", "59"),)
    assert witness.event.to_address.path == (("section", "58a"),)


@pytest.mark.parametrize(
    ("language", "selector", "parser"),
    [
        (
            CHLanguage.DE,
            "Art. 60 Sachüberschrift, Abs. 1 Bst. o und 1bis",
            parse_de_document,
        ),
        (
            CHLanguage.FR,
            "Art. 60, titre, al. 1, let. o, et 1bis",
            parse_fr_document,
        ),
        (
            CHLanguage.IT,
            "Art. 60, rubrica, cpv. 1 lett. o e 1bis",
            parse_it_document,
        ),
    ],
)
def test_article_selector_replaces_owned_heading_item_and_new_paragraph(
    language: CHLanguage,
    selector: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    """The selector family changes only its witnessed heading/item/paragraph."""

    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f"<act><mod><ref>{selector}</ref><quotedStructure>"
            "<paragraph><content><p>New heading</p></content></paragraph>"
            "<paragraph><num>1</num><content><list><listPoint>"
            "<num>o.</num><p>new item</p></listPoint></list></content></paragraph>"
            "<paragraph><num>1bis</num><content><p>new paragraph</p></content></paragraph>"
            "</quotedStructure></mod></act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_60'><num>Art. 60</num><heading>Old heading</heading>"
        b"<paragraph><num>1</num><content><list><listPoint>"
        b"<num>o.</num><p>old item</p></listPoint><listPoint>"
        b"<num>p.</num><p>retained item</p></listPoint></list></content></paragraph>"
        b"<paragraph><num>2</num><content><p>retained paragraph</p></content></paragraph>"
        b"</article></act></akomaNtoso>",
    )

    selected = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    ).select_target_label("60").selected

    assert selected.conservation_residual_ids == ()
    candidate = selected.ready_candidates[0]
    assert candidate.action is StructuralAction.REPLACE
    assert candidate.parser_rule_id == f"ch.parser.{language.value}.article_selector_replace.v1"
    assert candidate.payload is not None
    assert candidate.payload.normalization_rule_ids == (
        "ch.payload.article_selector.heading_from_quoted.v1",
        "ch.payload.article_selector.item_replace.v1",
        "ch.payload.article_selector.paragraph_insert.v1",
    )
    merged = candidate.payload.ir_node()
    assert any(child.kind is IRNodeKind.HEADING and child.text == "New heading" for child in merged.children)
    assert any(child.kind is IRNodeKind.PARAGRAPH and child.label == "1bis" for child in merged.children)


def test_absent_article_without_explicit_insertion_witness_stays_replacement() -> None:
    artifact = _artifact(CHLanguage.DE)
    source = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><mod><ref>Art. 32ebis Heading</ref><quotedStructure>"
        b"<paragraph><num>1</num><content><p>new article</p></content></paragraph>"
        b"</quotedStructure></mod></act></akomaNtoso>",
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_31'><num>Art. 31</num><paragraph>old</paragraph>"
        b"</article></act></akomaNtoso>",
    )
    selected = parse_de_document(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    ).select_target_label("32ebis").selected
    candidate = selected.ready_candidates[0]
    assert candidate.action is StructuralAction.REPLACE
    assert candidate.parser_rule_id == "ch.parser.de.mod_whole_article_replace.v1"


def test_partial_article_payload_owns_explicitly_quoted_new_paragraph() -> None:
    artifact = _artifact(CHLanguage.DE)
    source = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><mod><ref>Art. 49 Abs. 1bis</ref><quotedStructure>"
        b"<paragraph eId='art_49__para_1bis'><num>1bis</num><content>new paragraph</content></paragraph>"
        b"</quotedStructure></mod></act></akomaNtoso>",
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_49'><num>Art. 49</num>"
        b"<paragraph eId='art_49__para_1'><num>1</num><content>old one</content></paragraph>"
        b"<paragraph eId='art_49__para_2'><num>2</num><content>old two</content></paragraph>"
        b"</article></act></akomaNtoso>",
    )
    modification = source.by_local_name("mod")[0]
    payload = payload_from_partial_article_modification(
        source,
        before,
        modification.unit_id,
        article_label="49",
        paragraph_labels=("1bis",),
    )

    paragraph_labels = [
        child.label
        for child in payload.ir_node().children
        if child.kind is IRNodeKind.PARAGRAPH
    ]
    assert paragraph_labels == ["1", "1bis", "2"]
    assert payload.normalization_rule_ids == (
        "ch.payload.partial_article.insert_missing_paragraph.v1",
    )
    assert "new paragraph" in payload.source_text


def test_partial_article_payload_replaces_existing_paragraph_without_insert_rule() -> None:
    artifact = _artifact(CHLanguage.DE)
    source = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><mod><ref>Art. 49 Abs. 1</ref><quotedStructure>"
        b"<paragraph eId='art_49__para_1'><num>1</num><content>replacement</content></paragraph>"
        b"</quotedStructure></mod></act></akomaNtoso>",
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_49'><num>Art. 49</num>"
        b"<paragraph eId='art_49__para_1'><num>1</num><content>old one</content></paragraph>"
        b"</article></act></akomaNtoso>",
    )
    modification = source.by_local_name("mod")[0]
    payload = payload_from_partial_article_modification(
        source,
        before,
        modification.unit_id,
        article_label="49",
        paragraph_labels=("1",),
    )

    paragraphs = [
        child
        for child in payload.ir_node().children
        if child.kind is IRNodeKind.PARAGRAPH
    ]
    assert [child.label for child in paragraphs] == ["1"]

    def descendants(node: IRNode) -> tuple[str, ...]:
        return (node.text, *(text for child in node.children for text in descendants(child)))

    assert "replacement" in " ".join(descendants(paragraphs[0]))
    assert payload.normalization_rule_ids == ()


@pytest.mark.parametrize(
    ("language", "reference", "parser"),
    [
        (CHLanguage.DE, "Art. 61 Abs. 1 Bst. h und i", parse_de_document),
        (CHLanguage.FR, "Art. 61 al. 1 let. h et i", parse_fr_document),
        (CHLanguage.IT, "Art. 61 cpv. 1 lett. h e i", parse_it_document),
    ],
)
def test_partial_article_item_payload_replaces_only_named_items(
    language: CHLanguage,
    reference: str,
    parser: Callable[..., CHLanguageSurfaceAccount],
) -> None:
    artifact = _artifact(language)
    source = parse_source_document(
        artifact,
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            f"<act><mod><ref>{reference}</ref><quotedStructure>"
            "<paragraph eId='art_61__para_1'><num>1</num><content><blockList>"
            "<item eId='art_61__para_1__item_h'><num>h.</num><p>new h</p></item>"
            "<item eId='art_61__para_1__item_i'><num>i.</num><p>new i</p></item>"
            "</blockList></content></paragraph>"
            "</quotedStructure></mod></act></akomaNtoso>"
        ).encode(),
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_61'><num>61</num><paragraph eId='art_61__para_1'>"
        b"<num>1</num><content><blockList>"
        b"<item eId='art_61__para_1__item_g'><num>g.</num><p>keep g</p></item>"
        b"<item eId='art_61__para_1__item_h'><num>h.</num><p>old h</p></item>"
        b"<item eId='art_61__para_1__item_i'><num>i. Fassung gem\xc3\xa4ss 2020</num>"
        b"<p>old i</p></item>"
        b"<item eId='art_61__para_1__item_j'><num>j.</num><p>keep j</p></item>"
        b"</blockList></content></paragraph></article></act></akomaNtoso>",
    )
    account = parser(
        source,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        before_document=before,
    )
    candidate = account.select_target_label("61").selected.ready_candidates[0]
    assert candidate.action is StructuralAction.REPLACE
    assert candidate.parser_rule_id == f"ch.parser.{language.value}.partial_article_item_replace.v1"
    assert candidate.payload is not None
    assert candidate.payload.normalization_rule_ids == (
        "ch.payload.partial_article_item.quote_exact.v1",
        "ch.payload.partial_article_item.replace_items.v1",
    )
    paragraph = next(
        child
        for child in candidate.payload.ir_node().children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "1"
    )
    items = next(
        child
        for content in paragraph.children
        if content.kind is IRNodeKind.CONTENT
        for child in content.children
        if child.kind is IRNodeKind.BLOCK
    ).children
    by_key = {child.label.split(maxsplit=1)[0].rstrip("."): child for child in items if child.label}
    assert by_key["g"].children[-1].text == "keep g"
    assert by_key["h"].children[-1].text == "new h"
    assert by_key["i"].children[-1].text == "new i"
    assert by_key["j"].children[-1].text == "keep j"


def test_partial_article_item_payload_rejects_missing_before_item() -> None:
    artifact = _artifact(CHLanguage.DE)
    source = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><mod><ref>Art. 61 Abs. 1 Bst. h</ref><quotedStructure>"
        b"<paragraph><num>1</num><content><blockList>"
        b"<item><num>h.</num><p>new h</p></item>"
        b"</blockList></content></paragraph></quotedStructure></mod></act></akomaNtoso>",
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_61'><num>61</num><paragraph><num>1</num>"
        b"<content><blockList><item><num>g.</num><p>keep g</p></item>"
        b"</blockList></content></paragraph></article></act></akomaNtoso>",
    )
    modification = source.by_local_name("mod")[0]
    with pytest.raises(ValueError, match="before_item_missing"):
        payload_from_partial_article_item_modification(
            source,
            before,
            modification.unit_id,
            article_label="61",
            paragraph_label="1",
            item_labels=("h",),
        )


def test_partial_article_item_payload_rebase_preserves_prior_item_write() -> None:
    artifact = _artifact(CHLanguage.DE)
    source = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><mod><ref>Art. 61 Abs. 1 Bst. i</ref><quotedStructure>"
        b"<paragraph><num>1</num><content><blockList>"
        b"<item><num>i.</num><p>new i</p></item>"
        b"</blockList></content></paragraph></quotedStructure></mod></act></akomaNtoso>",
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_61'><num>61</num><paragraph><num>1</num>"
        b"<content><blockList><item><num>h.</num><p>new h</p></item>"
        b"<item><num>i.</num><p>old i</p></item></blockList></content>"
        b"</paragraph></article></act></akomaNtoso>",
    )
    modification = source.by_local_name("mod")[0]
    payload = payload_from_partial_article_item_modification(
        source,
        before,
        modification.unit_id,
        article_label="61",
        paragraph_label="1",
        item_labels=("i",),
    )
    rebased = payload_rebased_to_current_article(
        payload,
        before.to_ir_node_for(before.by_local_name("article")[0].unit_id),
        source,
        paragraph_label="1",
    )
    paragraph = next(
        child for child in rebased.ir_node().children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "1"
    )
    items = next(
        child
        for content in paragraph.children
        if content.kind is IRNodeKind.CONTENT
        for child in content.children
        if child.kind is IRNodeKind.BLOCK
    ).children
    by_key = {child.label.split(maxsplit=1)[0].rstrip("."): child for child in items if child.label}
    assert by_key["h"].children[-1].text == "new h"
    assert by_key["i"].children[-1].text == "new i"
    assert "ch.payload.partial_article_item.rebase_current_state.v1" in rebased.normalization_rule_ids


def test_partial_article_intro_witness_preserves_unquoted_list_siblings() -> None:
    """An explicit ``phrase introductive`` owns only the intro sentence."""

    artifact = _artifact(CHLanguage.IT)
    source = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><mod><ref>Art. 32c cpv. 3 frase introduttiva</ref><quotedStructure>"
        b"<paragraph eId='art_32c__para_3'><num>3</num><content>"
        b"<p>new introductory sentence</p></content></paragraph>"
        b"</quotedStructure></mod></act></akomaNtoso>",
    )
    before = parse_source_document(
        artifact,
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><article eId='art_32c'><num>32c</num>"
        b"<paragraph eId='art_32c__para_3'><num>3</num><content><blockList>"
        b"<intro>old introductory sentence</intro>"
        b"<item eId='art_32c__para_3__item_a'><num>a.</num><p>unchanged item</p></item>"
        b"</blockList></content></paragraph>"
        b"</article></act></akomaNtoso>",
    )
    modification = source.by_local_name("mod")[0]
    payload = payload_from_partial_article_modification(
        source,
        before,
        modification.unit_id,
        article_label="32c",
        paragraph_labels=("3",),
        merge_intro_only=True,
    )

    paragraph = next(
        child for child in payload.ir_node().children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "3"
    )
    def descendants(node: IRNode) -> tuple[IRNode, ...]:
        return (node, *(child for current in node.children for child in descendants(current)))

    paragraph_descendants = descendants(paragraph)
    assert any(child.text == "new introductory sentence" for child in paragraph_descendants)
    assert any(child.text == "unchanged item" for child in paragraph_descendants)
    assert payload.normalization_rule_ids == (
        "ch.payload.partial_article.merge_intro_preserve_siblings.v1",
    )


def test_paragraph_range_scanner_closes_each_native_language_spelling() -> None:
    assert scan_paragraph_range(
        "Art. 32e Abs. 3–6",
        marker_pattern=_DE_PARAGRAPH_MARKER_RE,
        article_pattern=_DE_ARTICLE_RE, continuation_pattern=_DE_ARTICLE_CONTINUATION_RE,
    ) == ("3", "4", "5", "6")
    assert scan_paragraph_range(
        "Art. 32e al. 3 à 6",
        marker_pattern=_FR_PARAGRAPH_MARKER_RE,
        article_pattern=_FR_ARTICLE_RE, continuation_pattern=_FR_ARTICLE_CONTINUATION_RE,
    ) == ("3", "4", "5", "6")
    assert scan_paragraph_range(
        "Art. 32e cpv. 3 a 6",
        marker_pattern=_IT_PARAGRAPH_MARKER_RE,
        article_pattern=_IT_ARTICLE_RE, continuation_pattern=_IT_ARTICLE_CONTINUATION_RE,
    ) == ("3", "4", "5", "6")
    assert scan_paragraph_range(
        "Art. 32e Abs. 3 bis 6",
        marker_pattern=_DE_PARAGRAPH_MARKER_RE,
        article_pattern=_DE_ARTICLE_RE, continuation_pattern=_DE_ARTICLE_CONTINUATION_RE,
    ) == ()


def _repeal_before(language: CHLanguage, articles: str) -> CHSourceDocument:
    title, _, _ = _REPEAL_TITLES[language]
    artifact = replace(
        _artifact(language), work_uri=f"{_REPEAL_TARGET}/20250101",
        artifact_role=CHArtifactRole.CLASSIFIED_XML, source_role=CHSourceRole.CLASSIFIED_COMPILATION_XML,
    )
    return parse_source_document(artifact, (
        f'<akomaNtoso xmlns="{AKN_NS}"><act name="publicLaw"><meta><identification>'
        f'<FRBRWork><FRBRuri value="{artifact.work_uri}"/><FRBRnumber value="814.01"/>'
        f'<FRBRname xml:lang="{language.value}" value="{title}"/></FRBRWork>'
        f'</identification></meta><body>{articles}</body></act></akomaNtoso>'
    ).encode())


def _repeal_numbered_level(language: CHLanguage, instruction: str, earlier_work: str = _REPEAL_TARGET) -> str:
    title, determiner, ending = _REPEAL_TITLES[language]
    return (
        '<level eId="lvl_I"><num>I</num>'
        f'<p>{determiner}{title}<authorialNote><p><ref href="{earlier_work}">RS <b>814.01</b></ref>'
        f'</p></authorialNote> {ending}</p>{instruction}</level>'
    )


def _repeal_source(
    language: CHLanguage, body: str, *, components: str = "", namespace: str = AKN_NS,
) -> CHSourceDocument:
    return parse_source_document(_artifact(language), (
        f'<akomaNtoso xmlns="{namespace}" xmlns:fedlex="http://fedlex.admin.ch/" '
        'xmlns:xlink="http://www.w3.org/1999/xlink">'
        f'<act name="publicLaw"><body>{body}</body>{components}</act></akomaNtoso>'
    ).encode())


@pytest.mark.parametrize("count", [1, 6])
def test_partial_article_repeal_payload_removes_only_explicit_range(count: int) -> None:
    source = _repeal_source(CHLanguage.DE, _repeal_numbered_level(CHLanguage.DE, (
        '<p><mod><ref href="" fedlex:role="modification-reference">Art. 32e Abs. 3–6</ref>'
        '<quotedStructure><paragraph><content><p>Aufgehoben</p></content></paragraph></quotedStructure></mod></p>'
    )))
    paragraphs = "".join(
        f"<paragraph eId='art_32e__para_{n}'><num>{n}</num><content>wording {n}</content></paragraph>"
        for n in range(1, count + 1)
    )
    before = _repeal_before(CHLanguage.DE, (
        f"<article eId='art_32e'><num>Art. 32e</num>{paragraphs}</article>"
    ))
    account = parse_de_document(
        source, before_document=before, effect_date=date(2025, 4, 1),
        target_work=adapt_work_ref(_REPEAL_TARGET),
    )
    if count == 1:
        assert not account.ready_candidates
        candidate, = account.candidates
        assert candidate.residual_ids == ("ch.parser.de.payload_unowned",)
        return
    candidate, = account.ready_candidates
    assert candidate.action is StructuralAction.REPLACE
    payload = candidate.payload
    assert payload is not None

    assert [
        child.label
        for child in payload.ir_node().children
        if child.kind is IRNodeKind.PARAGRAPH
    ] == ["1", "2"]
    assert payload.normalization_rule_ids == (
        "ch.payload.partial_article_repeal.remove_repealed_paragraphs.v1",
    )
    assert payload.source_text == "Aufgehoben"


@pytest.mark.parametrize("case", [
    "bare", "article_range", "reference_qualifier", "paragraph_qualifier", "wording", "outer_sibling",
    "paragraph_condition", "footnote", "nested_quote", "foreign_reference", "foreign_document",
    "condition_intro", "condition_level_paragraph", "condition_body_paragraph", "condition_in_title",
    "wrong_level_work", "wrong_title", "wrong_classified_number", "missing_before", "no_governing_level",
    "dated_paragraph", "dated_marker", "qualified_href", "external_citation",
    "annex_single_article", "annex_condition", "annex_wrong_level_work",
])
def test_swiss_replay_requires_a_complete_whole_article_repeal(case: str) -> None:
    lane_inputs = (
        (CHLanguage.DE, parse_de_document, "und", "Aufgehoben", "Die Verordnung bleibt aufgehoben."),
        (CHLanguage.FR, parse_fr_document, "et", "Abrogés", "L’ordonnance reste abrogée."),
        (CHLanguage.IT, parse_it_document, "e", "Abrogati", "L’ordinanza rimane abrogata."),
    )
    target = adapt_work_ref(_REPEAL_TARGET)
    effective = date(2025, 4, 1)
    accounts = []
    for language, parser, conjunction, marker, wording in lane_inputs:
        reference = f"Art. 10 {conjunction} 11"
        if case == "annex_single_article":
            reference = "Art. 10"
            marker = {
                CHLanguage.DE: "Aufgehoben", CHLanguage.FR: "Abrogé", CHLanguage.IT: "Abrogato",
            }[language]
        elif case == "article_range":
            reference = "Art. 10–11"
        elif case == "reference_qualifier":
            reference += " only in part"
        elif case == "paragraph_qualifier":
            range_reference = {CHLanguage.DE: "Abs. 3–6", CHLanguage.FR: "al. 3 à 6", CHLanguage.IT: "cpv. 3–6"}
            reference = f"Art. 10 only in part {range_reference[language]}"
        content = (
            f"<paragraph><content><p>{wording}</p></content></paragraph>"
            if case == "wording" else f"<paragraph><content><p><i>{marker}</i></p></content></paragraph>"
        )
        if case == "footnote":
            content = f"<paragraph><content><p><authorialNote>{marker}</authorialNote></p></content></paragraph>"
        extra = "<p>Only with later approval.</p>" if case == "outer_sibling" else ""
        ref_attr = ' href="" fedlex:role="modification-reference"'
        if case == "foreign_reference":
            ref_attr = ref_attr.replace('href=""', 'href="https://fedlex.data.admin.ch/eli/cc/2007/249"')
        elif case == "qualified_href":
            ref_attr += ' xlink:href="https://fedlex.data.admin.ch/eli/cc/2007/249"'
        elif case == "external_citation":
            reference = f'<inline name="external-citation">{reference}</inline>'
        if case == "dated_marker":
            content = content.replace("<i>", '<i start="#commencement">')
        mod = f"<mod><ref{ref_attr}>{reference}</ref><quotedStructure>{content}</quotedStructure>{extra}</mod>"
        if case == "nested_quote":
            mod = f"<quotedStructure><paragraph><content><p>{mod}</p></content></paragraph></quotedStructure>"
        condition = "Only with later approval:"
        paragraph = f"<p>{mod}</p>"
        if case == "paragraph_condition":
            paragraph = f"<p>{condition} {mod}</p>"
        elif case == "dated_paragraph":
            paragraph = f'<p start="#commencement" end="#expiry">{mod}</p>'
        earlier_work = (
            "https://fedlex.data.admin.ch/eli/cc/2007/249"
            if case in {"wrong_level_work", "annex_wrong_level_work"} else _REPEAL_TARGET
        )
        body = _repeal_numbered_level(language, paragraph, earlier_work)
        if case == "condition_intro":
            body = body.replace(paragraph, f"<intro><p>{condition}</p></intro>{paragraph}")
        elif case == "condition_level_paragraph":
            body = body.replace(paragraph, f"<p>{condition}</p>{paragraph}")
        elif case == "condition_body_paragraph":
            body = f"<p>{condition}</p>{body}"
        elif case == "condition_in_title":
            body = body.replace("<authorialNote>", f" {condition}<authorialNote>")
        elif case == "wrong_title":
            body = body.replace("1983", "1984")
        elif case == "wrong_classified_number":
            body = body.replace("814.01", "814.02")
        elif case == "no_governing_level":
            body = paragraph
        components = ""
        if case.startswith("annex_"):
            headings = {
                CHLanguage.DE: ("Änderung anderer Erlasse", "Die nachstehenden Erlasse werden wie folgt geändert:"),
                CHLanguage.FR: ("Modification d’autres actes", "Les actes mentionnés ci-après sont modifiés comme suit:"),
                CHLanguage.IT: ("Modifica di altri atti normativi", "Gli atti normativi qui appresso sono modificati come segue:"),
            }
            caption, intro = headings[language]
            title, _, _ = _REPEAL_TITLES[language]
            if case == "annex_condition":
                intro = f"{condition} {intro}"
            note = f'<authorialNote><p><ref href="{earlier_work}">RS 814.01</ref></p></authorialNote>'
            if language is CHLanguage.IT:
                note = f"<sup>{note}</sup>"
            components = (
                '<components><component><doc name="annex"><mainBody><p>(Art. 10)</p>'
                f'<level eId="annex"><heading>{caption}</heading><intro><p>{intro}</p></intro>'
                f'<level eId="annex_level"><num>1.</num><heading>{title}'
                f'<inline name="man-font-weight-normal">{note}</inline>'
                f'</heading>{paragraph}</level></level></mainBody></doc></component></components>'
            )
            body = ""
        namespace = "urn:other-legislation" if case == "foreign_document" else AKN_NS
        source = _repeal_source(language, body, components=components, namespace=namespace)
        paragraphs = "".join(f"<paragraph><num>{n}</num><content>old</content></paragraph>" for n in range(1, 7))
        before_document = (
            None if case == "missing_before" else _repeal_before(language, (
                f"<article><num>10</num>{paragraphs}</article><article><num>11</num><p>old</p></article>"
            ))
        )
        accounts.append(parser(source, target_work=target, effect_date=effective, before_document=before_document))

    repealed = ("10", "11") if case == "bare" else ("10",) if case == "annex_single_article" else ()
    lowered = []
    for label in ("10", "11"):
        selected = tuple(account.select_target_label(label).selected for account in accounts)
        alignment = build_alignment(selected, work_id="ch:cc:1984/1122", legal_time_scope=effective.isoformat())
        admission = admit_cross_language(selected, alignment)
        if label in repealed:
            lowered.extend(lower_admitted_operation(admission))
        else:
            assert admission.occurrence is None
            if not repealed:
                assert all(not account.ready_candidates for account in accounts)
                assert all(any(item.residual_ids for item in account.candidates) for account in accounts)

    before = IRNode(IRNodeKind.BODY, children=tuple(IRNode(IRNodeKind.SECTION, label) for label in ("10", "11", "12")))
    states = tuple(CHExpressionState.from_root(account.expression, before) for account in accounts)
    replay = dry_run_admitted_operations(states, tuple(lowered), effect_date=effective)
    expected = tuple(label for label in ("10", "11", "12") if label not in repealed)
    assert tuple(tuple(node.label for node in state.root.children) for state in replay.expression_states) == (expected,) * 3
    assert len(replay.dry_runs) == 3 * len(repealed)


def test_source_profile_is_distinct_from_unapproved_legal_policy() -> None:
    cells = DEFAULT_CH_SOURCE_PROFILE.terminal_account(())
    assert DEFAULT_CH_SOURCE_PROFILE.is_complete(cells) is False
    result = evaluate_swiss_expression(
        work_id="ch:oc:2025/178",
        work_kind="official_compilation",
        work_subkind=None,
        work_date=date(2025, 4, 1),
        expression_role="authentic_enacted_text",
        language=LanguageTag(value="de"),
        source_presence_status="present",
        strict=True,
    )
    assert result.requirement_status == RequirementStatus.UNKNOWN.value


def test_source_profile_terminal_account_marks_duplicate_and_unexpected_cells() -> None:
    cell = CHSourceCell(
        CHLanguage.DE,
        CHExpressionRole.AUTHENTIC_ENACTED_TEXT,
        CHSourceCellStatus.PRESENT,
        artifact_ids=("artifact-de",),
    )
    duplicate = CHSourceCell(
        CHLanguage.DE,
        CHExpressionRole.AUTHENTIC_ENACTED_TEXT,
        CHSourceCellStatus.PRESENT,
        artifact_ids=("artifact-de-duplicate",),
    )
    unexpected = CHSourceCell(
        CHLanguage.DE,
        CHExpressionRole.CORRECTION_NOTICE,
        CHSourceCellStatus.PRESENT,
        artifact_ids=("correction-de",),
    )
    terminal = DEFAULT_CH_SOURCE_PROFILE.terminal_account((cell, duplicate, unexpected))
    assert "ch.source.cell_duplicate.de.authentic_enacted_text" in terminal[1].residual_ids
    assert "ch.source.cell_unexpected.de.correction_notice" in terminal[2].residual_ids
    assert DEFAULT_CH_SOURCE_PROFILE.is_complete(terminal) is False


def test_three_language_alignment_is_permutation_invariant_and_admits_one_subject() -> None:
    accounts = tuple(_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    alignment = build_alignment(accounts[::-1], work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01")
    assert alignment.relation is CHAlignmentRelation.EXACT
    assert len(alignment.partition) == 3
    assert all(row.relation is CHAlignmentRelation.EXACT for row in alignment.partition)
    assert all(len(row.counterpart_unit_ids) == 2 for row in alignment.partition)
    assert all(len(row.proof_refs) == 3 for row in alignment.partition)
    assert len(alignment.proof_refs) == 3
    projection = alignment.to_jsonable()
    assert projection["authorizes_mutation"] is False
    assert projection["replay_authorized"] is False
    assert len(cast(list[object], projection["member_universes"])) == 3
    fingerprints = {
        (
            item.alignment_id,
            tuple(
                (
                    row.language.value,
                    row.source_unit_id,
                    row.relation.value,
                    row.counterpart_unit_ids,
                    row.proof_refs,
                )
                for row in item.partition
            ),
        )
        for item in (
            build_alignment(permuted, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01")
            for permuted in permutations(accounts)
        )
    }
    assert len(fingerprints) == 1
    admission = admit_cross_language(accounts, alignment)
    assert admission.disposition is CHAdmissionDisposition.ADMITTED
    assert admission.occurrence is not None
    lowered = lower_admitted_operation(admission)
    assert tuple(item.expression_id.split("@", 1)[1] for item in lowered) == ("de", "fr", "it")


def test_nary_alignment_exposes_split_and_merge_rows_without_authority() -> None:
    de, fr, it = (_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    extra_clause = replace(
        de.clauses[0],
        unit_id="clause-de-extra",
        text="Art. 61 wird in einem zweiten owned clause ersetzt",
        source_span="20:60",
    )
    extra_candidate = replace(de.candidates[0], clause=extra_clause)
    split_de = replace(
        de,
        clauses=(*de.clauses, extra_clause),
        candidates=(*de.candidates, extra_candidate),
    )
    alignment = build_alignment(
        (split_de, fr, it),
        work_id="ch:cc:1984/1122",
        legal_time_scope="2025-04-01",
    )
    assert alignment.relation is CHAlignmentRelation.SPLIT
    rows_by_language = {
        language: tuple(row for row in alignment.partition if row.language is language)
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
    }
    assert {row.relation for row in rows_by_language[CHLanguage.DE]} == {CHAlignmentRelation.SPLIT}
    assert {row.relation for row in rows_by_language[CHLanguage.FR]} == {CHAlignmentRelation.MERGE}
    assert {row.relation for row in rows_by_language[CHLanguage.IT]} == {CHAlignmentRelation.MERGE}
    assert all(
        len(row.counterpart_unit_ids) == (2 if row.language is CHLanguage.DE else 3)
        for row in alignment.partition
    )
    assert all(row.proof_refs for row in alignment.partition)
    admission = admit_cross_language((split_de, fr, it), alignment)
    assert admission.disposition is not CHAdmissionDisposition.ADMITTED
    assert admission.replay_authorized is False


def test_ambiguous_target_set_is_not_authorized_by_alignment_or_admission() -> None:
    de, fr, it = (_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    candidate = de.candidates[0]
    target = candidate.target_candidates[0]
    second_target = replace(target, address=LegalAddress((("section", "62"),)))
    ambiguous_candidate = replace(candidate, target_candidates=(target, second_target))
    ambiguous_de = replace(de, candidates=(ambiguous_candidate,))

    alignment = build_alignment(
        (ambiguous_de, fr, it),
        work_id="ch:cc:1984/1122",
        legal_time_scope="2025-04-01",
    )
    assert alignment.relation is CHAlignmentRelation.AMBIGUOUS
    admission = admit_cross_language((ambiguous_de, fr, it), alignment)
    assert admission.disposition is CHAdmissionDisposition.BLOCKED_ALIGNMENT_AMBIGUOUS
    assert "ch.admission.target_ambiguous" in admission.blocking_reasons
    assert admission.occurrence is None
    assert admission.replay_authorized is False


def test_candidate_identity_does_not_change_when_disposition_is_reclassified() -> None:
    candidate = _account(CHLanguage.DE).candidates[0]
    reclassified = replace(
        candidate,
        disposition=CHCandidateDisposition.BLOCKED,
        residual_ids=("ch.test.reclassified",),
    )
    assert reclassified.candidate_id == candidate.candidate_id


def test_source_bound_admission_rejects_cross_work_even_when_surface_agrees() -> None:
    accounts = tuple(_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    alignment = build_alignment(accounts, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01")
    # A source-bound request cannot be forged from a surface-only account: the
    # dossier transition is the exact OC/CC subject and the policy cells must
    # be bound to those same expression works.
    empty_bundle = CHTransitionBundle(
        key=CHTransitionKey(
            "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122",
            "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122/20250401",
            date(2025, 4, 1),
        ),
        impact_witnesses=(
            CHImpactWitness(
                impact_uri=f"{_WORK}/legal-analysis/LegalResourceImpact/test",
                source_node_uri=f"{_WORK}/article/61",
                source_work_uri=_WORK,
                target_node_uri="https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122/article/61",
                target_work_uri="https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122",
                impact_date=date(2025, 4, 1),
                impact_type_uri="https://fedlex.data.admin.ch/vocabulary/impact-type/amendment",
                impact_type_label="amendment",
                information_source_uri="https://fedlex.data.admin.ch/vocabulary/information-source/data-from-legiconso",
                consolidated_by_uri="https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122/20250401",
                historical_impact=False,
                target_subdivision_type="article",
                target_subdivision_label="61",
                raw_response_locator="farchive://ch/test/impact",
            ),
        ),
        affecting_publications=(),
        before_expressions=(),
        after_expressions=(),
        source_expressions=(),
        source_complete=False,
        nonclaim_reasons=("test_incomplete",),
    )
    # ``CHSourceDossier`` is intentionally non-authorizing; constructing the
    # malformed fixture still lets the production guard prove liveness.
    dossier = CHSourceDossier(
        transition=empty_bundle,
        artifacts=(),
        cells=(),
        findings=(),
        residual_ids=("test_incomplete",),
        profile_id="test",
        profile=DEFAULT_CH_SOURCE_PROFILE,
    )
    blocked = admit_source_bound_cross_language(
        CHSourceBoundAdmissionRequest(
            dossier=dossier,
            accounts=accounts,
            alignment=alignment,
            impact_id="missing-impact",
            policy_results=(),
        )
    )
    assert blocked.disposition is CHAdmissionDisposition.BLOCKED_OCCURRENCE_ASSOCIATION
    assert "ch.admission.occurrence.source_dossier_incomplete" in blocked.blocking_reasons
    assert "ch.admission.occurrence.impact_missing" in blocked.blocking_reasons
    assert blocked.replay_authorized is False


def test_source_bound_admission_rejects_unresolved_impact_metadata() -> None:
    accounts = tuple(_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    alignment = build_alignment(accounts, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01")
    target_work = "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"
    resulting = f"{target_work}/20250401"
    impact = CHImpactWitness(
        impact_uri=f"{_WORK}/legal-analysis/LegalResourceImpact/unresolved-metadata",
        source_node_uri=f"{_WORK}/article/61",
        source_work_uri=_WORK,
        target_node_uri=f"{target_work}/article/61",
        target_work_uri=target_work,
        impact_date=date(2025, 4, 1),
        impact_type_uri="https://fedlex.data.admin.ch/vocabulary/impact-type/amendment",
        impact_type_label="amendment",
        information_source_uri="https://fedlex.data.admin.ch/vocabulary/information-source/data-from-legiconso",
        consolidated_by_uri=resulting,
        historical_impact=None,
        target_subdivision_type="article",
        target_subdivision_label="61",
        raw_response_locator="farchive://ch/test/unresolved-metadata",
    )
    bundle = CHTransitionBundle(
        key=CHTransitionKey(target_work, resulting, date(2025, 4, 1)),
        impact_witnesses=(impact,),
        affecting_publications=(),
        before_expressions=(),
        after_expressions=(),
        source_expressions=(),
        source_complete=False,
        nonclaim_reasons=("test_incomplete",),
    )
    dossier = CHSourceDossier(
        transition=bundle,
        artifacts=(),
        cells=(),
        findings=(),
        residual_ids=("test_incomplete",),
        profile_id="test",
        profile=DEFAULT_CH_SOURCE_PROFILE,
    )
    blocked = admit_source_bound_cross_language(
        CHSourceBoundAdmissionRequest(
            dossier=dossier,
            accounts=accounts,
            alignment=alignment,
            impact_id=impact.impact_id,
            policy_results=(),
        )
    )
    assert blocked.disposition is CHAdmissionDisposition.BLOCKED_OCCURRENCE_ASSOCIATION
    assert "ch.admission.occurrence.historical_flag_unresolved" in blocked.blocking_reasons
    assert blocked.replay_authorized is False


@pytest.mark.parametrize(
    ("language", "text"),
    [
        (CHLanguage.DE, "Art. 61 wird aufgehoben"),
        (CHLanguage.DE, "Art. 61 wird eingefügt"),
        (CHLanguage.DE, "Art. 61 wird wie folgt ersetzt, Abs. 1 bleibt"),
        (CHLanguage.FR, "Art. 61 est abrogé"),
        (CHLanguage.FR, "Art. 61 est inséré"),
        (CHLanguage.FR, "Art. 61 est remplacé, al. 1 demeure"),
        (CHLanguage.IT, "Art. 61 è abrogato"),
        (CHLanguage.IT, "Art. 61 è inserito"),
        (CHLanguage.IT, "Art. 61 è sostituito, cpv. 1 resta"),
    ],
)
def test_parser_nearby_families_remain_typed_residuals(language: CHLanguage, text: str) -> None:
    expression = adapt_expression_ref(_WORK, language)
    clause = CHClauseUnit(f"negative-{language.value}", text, "0:40")
    parser = {
        CHLanguage.DE: parse_de_clause,
        CHLanguage.FR: parse_fr_clause,
        CHLanguage.IT: parse_it_clause,
    }[language]
    candidate = parser(
        clause,
        expression=expression,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        payload=None,
    )
    assert candidate.disposition is not CHCandidateDisposition.READY
    assert candidate.action is not StructuralAction.REPLACE or candidate.payload is None
    assert candidate.residual_ids


@pytest.mark.parametrize("language", [CHLanguage.DE, CHLanguage.FR, CHLanguage.IT])
def test_article_suffix_labels_are_resolved_without_truncation(language: CHLanguage) -> None:
    expression = adapt_expression_ref(_WORK, language)
    parser = {
        CHLanguage.DE: parse_de_clause,
        CHLanguage.FR: parse_fr_clause,
        CHLanguage.IT: parse_it_clause,
    }[language]
    candidate = parser(
        CHClauseUnit(f"suffix-{language.value}", "Art. 32dbis Abs. 1", "0:24"),
        expression=expression,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        payload=None,
    )
    assert candidate.target_candidates
    assert candidate.target_candidates[0].address.path == (("section", "32dbis"),)
    assert f"ch.parser.{language.value}.target_unresolved" not in candidate.residual_ids


@pytest.mark.parametrize(
    ("language", "text"),
    [
        (CHLanguage.DE, "Art. 35b und 35bbis"),
        (CHLanguage.FR, "Art. 35b et 35bbis"),
        (CHLanguage.IT, "Art. 35b e 35bbis"),
    ],
)
def test_multiple_article_references_remain_ambiguous_and_non_admitting(
    language: CHLanguage,
    text: str,
) -> None:
    expression = adapt_expression_ref(_WORK, language)
    parser = {
        CHLanguage.DE: parse_de_clause,
        CHLanguage.FR: parse_fr_clause,
        CHLanguage.IT: parse_it_clause,
    }[language]
    candidate = parser(
        CHClauseUnit(f"multi-{language.value}", text, "0:26"),
        expression=expression,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        payload=None,
        structural_whole_article=True,
    )
    assert candidate.disposition is CHCandidateDisposition.PATHOLOGY
    assert candidate.target_candidates == ()
    assert candidate.payload is None
    assert candidate.residual_ids == (f"ch.parser.{language.value}.target_ambiguous",)


@pytest.mark.parametrize(
    ("article_pattern", "continuation_pattern", "connector"),
    [
        (_DE_ARTICLE_RE, _DE_ARTICLE_CONTINUATION_RE, " und "),
        (_FR_ARTICLE_RE, _FR_ARTICLE_CONTINUATION_RE, " et "),
        (_IT_ARTICLE_RE, _IT_ARTICLE_CONTINUATION_RE, " e "),
    ],
)
def test_article_reference_scanner_is_bounded_on_long_near_misses(
    article_pattern: PrefilteredPattern,
    continuation_pattern: PrefilteredPattern,
    connector: str,
) -> None:
    """Suffix and conjunction recognizers stay linear on hostile source text."""

    near_miss = ("prefix Art. 9" + "a" * 13 + "; ") * 2_000
    chain = "Art. 1" + "".join(f"{connector}{label}" for label in range(2, 2_002))
    started = time.perf_counter()
    assert scan_article_labels(
        near_miss,
        article_pattern=article_pattern,
        continuation_pattern=continuation_pattern,
    ) == ()
    labels = scan_article_labels(
        chain,
        article_pattern=article_pattern,
        continuation_pattern=continuation_pattern,
    )
    elapsed = time.perf_counter() - started
    assert labels[0] == "1"
    assert labels[-1] == "2001"
    assert len(labels) == 2_001
    assert elapsed < 0.5


def test_divergent_member_blocks_without_majority_vote() -> None:
    de, fr, it = (_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    altered_clause = CHClauseUnit("clause-it", "Art. 62 è sostituito con il seguente tenore", "0:20")
    altered_candidate = parse_it_clause(
        altered_clause,
        expression=it.expression,
        target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
        effect_date=date(2025, 4, 1),
        payload=None,
    )
    altered = CHLanguageSurfaceAccount(it.expression, (altered_clause,), (altered_candidate,))
    alignment = build_alignment((de, fr, altered), work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01")
    assert alignment.relation is CHAlignmentRelation.MISSING
    assert any(row.relation is CHAlignmentRelation.MISSING for row in alignment.partition)
    admission = admit_cross_language((de, fr, altered), alignment)
    assert admission.disposition is not CHAdmissionDisposition.ADMITTED
    assert admission.occurrence is None
    assert admission.replay_authorized is False


def test_surface_conservation_blocks_when_a_clause_has_no_candidate() -> None:
    account = _account(CHLanguage.DE)
    missing_clause = CHClauseUnit("unowned", "Art. 61", "20:30")
    account_with_gap = CHLanguageSurfaceAccount(
        account.expression,
        (*account.clauses, missing_clause),
        account.candidates,
    )
    assert account_with_gap.terminal_account[-1].residual_ids == ("ch.surface.candidate_missing",)
    assert account_with_gap.conservation_residual_ids


def test_alignment_keeps_unowned_clause_unchecked_and_blocks_group() -> None:
    de = _account(CHLanguage.DE)
    missing_clause = CHClauseUnit("unowned", "Art. 61", "20:30")
    de_with_gap = CHLanguageSurfaceAccount(
        de.expression,
        (*de.clauses, missing_clause),
        de.candidates,
    )
    fr, it = (_account(language) for language in (CHLanguage.FR, CHLanguage.IT))
    alignment = build_alignment(
        (de_with_gap, fr, it),
        work_id="ch:cc:1984/1122",
        legal_time_scope="2025-04-01",
    )
    assert alignment.relation is CHAlignmentRelation.BLOCKED
    unowned = next(row for row in alignment.partition if row.source_unit_id == "unowned")
    assert unowned.relation is CHAlignmentRelation.UNCHECKED
    assert unowned.proof_refs == ()


def test_dry_run_emits_receipt_and_boundary_audit() -> None:
    accounts = tuple(_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    admission = admit_cross_language(accounts, build_alignment(accounts, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01"))
    lowered = lower_admitted_operation(admission)
    base = IRNode(IRNodeKind.BODY, children=(IRNode(IRNodeKind.SECTION, "61", "old"),))
    result = dry_run_operation(CHExpressionState.from_root(accounts[0].expression, base), lowered[0])
    assert result.status is CHDryRunStatus.APPLIED
    assert result.clean_boundary
    assert result.after_state is not None
    assert result.after_state.root.children[0].text == ""


def test_dry_run_witnesses_whole_article_insert_at_absent_target() -> None:
    expression = _account(CHLanguage.DE).expression
    base = IRNode(
        IRNodeKind.BODY,
        children=(
            IRNode(
                IRNodeKind.CHAPTER,
                label="4",
                children=(IRNode(IRNodeKind.SECTION, label="31"),),
            ),
        ),
    )
    payload = IRNode(
        IRNodeKind.SECTION,
        label="32ebis",
        children=(IRNode(IRNodeKind.PARAGRAPH, label="1", text="new"),),
    )
    operation = LegalOperation(
        op_id="insert-op",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress((("chapter", "4"), ("section", "32ebis"))),
        payload=payload,
    )
    lowered = CHLoweredExpressionOperation(
        occurrence_id="occurrence",
        expression_id=expression.derived_id(),
        candidate_id="candidate",
        operation=operation,
    )
    result = dry_run_operation(CHExpressionState.from_root(expression, base), lowered)
    assert result.status is CHDryRunStatus.APPLIED
    assert result.clean_boundary
    assert result.after_state is not None
    sections = result.after_state.root.children[0].children
    assert tuple(section.label for section in sections) == ("31", "32ebis")


def test_migration_event_ids_flow_from_lowering_to_dry_run_and_timeline() -> None:
    parsers = {
        CHLanguage.DE: parse_de_document,
        CHLanguage.FR: parse_fr_document,
        CHLanguage.IT: parse_it_document,
    }
    former_markers = {
        CHLanguage.DE: "Bisheriger Art. 59",
        CHLanguage.FR: "Ex-art. 59",
        CHLanguage.IT: "Ex art. 59",
    }
    accounts: list[CHLanguageSurfaceAccount] = []
    for language, parser in parsers.items():
        artifact = _artifact(language)
        source = parse_source_document(
            artifact,
            (
                '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
                f"<act><mod><ref>Art. 58a</ref><quotedStructure>"
                f"<paragraph><content><p>{former_markers[language]}</p></content></paragraph>"
                "</quotedStructure></mod></act></akomaNtoso>"
            ).encode(),
        )
        before = parse_source_document(
            artifact,
            b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
            b"<act><article eId='art_59'><num>59</num><paragraph>Former body</paragraph>"
            b"</article></act></akomaNtoso>",
        )
        accounts.append(
            parser(
                source,
                target_work=adapt_work_ref("https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"),
                effect_date=date(2025, 4, 1),
                before_document=before,
            )
        )
    account_tuple = tuple(accounts)
    admission = admit_cross_language(
        account_tuple,
        build_alignment(account_tuple, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01"),
    )
    lowered = lower_admitted_operation(admission)
    assert admission.disposition is CHAdmissionDisposition.ADMITTED
    assert len(lowered) == 3
    migration_ids = tuple(item.migration_event_ids[0] for item in lowered)
    assert len(set(migration_ids)) == 3

    states = tuple(
        CHExpressionState.from_root(
            account.expression,
            IRNode(IRNodeKind.BODY, children=(IRNode(IRNodeKind.SECTION, label="59"),)),
        )
        for account in account_tuple
    )
    replay = dry_run_admitted_operations(states, lowered, effect_date=date(2025, 4, 1))
    assert replay.clean
    assert tuple(result.migration_event_ids for result in replay.dry_runs) == tuple(
        (event_id,) for event_id in migration_ids
    )
    assert all(
        event.migration_event_ids == (migration_id,)
        for record, migration_id in zip(replay.dry_run_records, migration_ids, strict=True)
        for event in record.events
    )


def test_effect_terminal_account_requires_exact_closure() -> None:
    coverage = close_effect_terminal_account(
        ("occ-1", "occ-2"),
        (
            CHEffectTerminalRow("occ-1", "op-1", CHEffectTerminalStatus.APPLIED, "applied"),
            CHEffectTerminalRow("occ-2", None, CHEffectTerminalStatus.BLOCKED_SOURCE, "source missing"),
        ),
    )
    assert coverage.complete


def test_group_dry_run_keeps_three_expression_roots_and_closes_one_occurrence() -> None:
    accounts = tuple(_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    admission = admit_cross_language(
        accounts,
        build_alignment(accounts, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01"),
    )
    lowered = lower_admitted_operation(admission)
    states = tuple(
        CHExpressionState.from_root(
            account.expression,
            IRNode(IRNodeKind.BODY, children=(IRNode(IRNodeKind.SECTION, "61", "old"),)),
        )
        for account in accounts
    )
    replay = dry_run_admitted_operations(states, lowered, effect_date=date(2025, 4, 1))
    assert replay.clean
    assert replay.terminal_account.expected_occurrence_ids == (lowered[0].occurrence_id,)
    assert len(replay.expression_states) == 3
    assert len(replay.dry_run_records) == 3


def test_replay_dry_run_records_are_not_a_point_in_time_statute() -> None:
    accounts = tuple(_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    admission = admit_cross_language(
        accounts,
        build_alignment(accounts, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01"),
    )
    lowered = lower_admitted_operation(admission)
    states = tuple(
        CHExpressionState.from_root(
            account.expression,
            IRNode(IRNodeKind.BODY, children=(IRNode(IRNodeKind.SECTION, "61", "old"),)),
        )
        for account in accounts
    )
    replay = dry_run_admitted_operations(states, lowered, effect_date=date(2025, 4, 1))

    assert "timelines" not in replay.__dataclass_fields__
    assert not hasattr(replay, "timelines")
    assert replay.dry_run_records
    for record in replay.dry_run_records:
        assert record.point_in_time_statute is False
        assert not hasattr(record, "versions")
        assert not hasattr(record, "statute")
        assert not hasattr(record, "text_at")
        assert not hasattr(record, "version_at")
    evidence = build_replay_evidence_projection(replay).to_jsonable()
    assert evidence["authorizes_mutation"] is False
    assert evidence["replay_authorized"] is False
    assert "timelines" not in evidence


def test_replay_evidence_projection_keeps_receipts_proofs_and_independent_roots() -> None:
    accounts = tuple(_account(language) for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT))
    admission = admit_cross_language(
        accounts,
        build_alignment(accounts, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01"),
    )
    lowered = lower_admitted_operation(admission)
    states = tuple(
        CHExpressionState.from_root(
            account.expression,
            IRNode(IRNodeKind.BODY, children=(IRNode(IRNodeKind.SECTION, "61", "old"),)),
        )
        for account in accounts
    )
    replay = dry_run_admitted_operations(states, lowered, effect_date=date(2025, 4, 1))
    projection = build_replay_evidence_projection(replay)
    payload = projection.to_jsonable()
    assert payload["authorizes_mutation"] is False
    assert payload["replay_authorized"] is False
    assert payload["merged_root"] is False
    assert payload["independent_expression_root_count"] == 3
    terminal_rows = cast(list[object], payload["terminal_rows"])
    expression_rows = cast(list[dict[str, object]], payload["expression_rows"])
    assert len(terminal_rows) == 1
    assert all(row["mutation_boundary_proof"] is not None for row in expression_rows)
    assert all(row["write_receipt"] is not None for row in expression_rows)


def test_language_local_nested_addresses_align_without_translated_ancestor_guessing() -> None:
    paths = {
        CHLanguage.DE: LegalAddress(
            (("part", "2. Titel:"), ("chapter", "1. Kapitel:"), ("section", "4. Abschnitt:"), ("section", "61"))
        ),
        CHLanguage.FR: LegalAddress(
            (("part", "Titre 2"), ("chapter", "Chapitre 1"), ("section", "Section 4"), ("section", "61"))
        ),
        CHLanguage.IT: LegalAddress(
            (("part", "Titolo secondo:"), ("chapter", "Capitolo 1:"), ("section", "Sezione 4:"), ("section", "61"))
        ),
    }
    accounts = tuple(
        _account(language).select_target_label("61", address=paths[language]).selected
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
    )
    alignment = build_alignment(accounts, work_id="ch:cc:1984/1122", legal_time_scope="2025-04-01")
    assert alignment.relation is CHAlignmentRelation.EXACT
    admission = admit_cross_language(accounts, alignment)
    assert admission.disposition is CHAdmissionDisposition.ADMITTED
    lowered = lower_admitted_operation(admission)
    assert {item.operation.target for item in lowered} == set(paths.values())
    states = tuple(
        CHExpressionState.from_root(
            account.expression,
            IRNode(
                IRNodeKind.BODY,
                children=(
                    IRNode(
                        IRNodeKind.PART,
                        paths[language].path[0][1],
                        children=(
                            IRNode(
                                IRNodeKind.CHAPTER,
                                paths[language].path[1][1],
                                children=(
                                    IRNode(
                                        IRNodeKind.SECTION,
                                        paths[language].path[2][1],
                                        children=(IRNode(IRNodeKind.SECTION, "61", "old"),),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
        for language, account in zip((CHLanguage.DE, CHLanguage.FR, CHLanguage.IT), accounts, strict=True)
    )
    replay = dry_run_admitted_operations(states, lowered, effect_date=date(2025, 4, 1))
    assert replay.clean
    assert len({state.state_root for state in replay.expression_states}) == 3
