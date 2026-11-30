"""Estonia target-resolution helpers.

This module is the first mechanical extraction from the old target-resolution
cluster in ``grafter.py``. It currently hosts the strict/title matching helpers
that feed the registry-backed target gates.
"""
import copy
import re
from bisect import bisect_left
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from typing import TYPE_CHECKING, Literal, cast
from collections.abc import Callable, Iterable, Sequence
import xml.etree.ElementTree as ET
import html as html_lib

from lxml import etree

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.target_resolution import (
    TARGET_REJECTED,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.xml_parse import parse_corpus_xml, parse_corpus_xml_target

if TYPE_CHECKING:
    XmlElement = ET.Element[str]
else:
    XmlElement = ET.Element

from lawvm.estonia.act_identity_registry import (
    EEActIdentityRecord,
    act_identity_matches_title,
    lookup_ee_act_identity,
)
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.estonia.peg import (
    _EE_MONTH_FORMS,
    _EE_REGULATION_CITATION_DATE,
    _EE_WORDING_QUOTE_CLOSERS,
    _read_ee_repeal_subject,
    _strip_leading_quoted_act_reference,
    _ee_has_relative_section_target,
    _ee_parse_residual_op,
    _ee_mask_quoted_spans,
    _ee_scoped_wording_operand,
    _ee_standard_wording_matches_source,
    _extract_quoted_content,
    _instruction_preamble,
    _normalize_num,
    _parse_complete_ee_label_list,
    _quoted_span_end,
    ee_has_appendix_subject,
    extract_ee_ops,
    parse_html_op_items,
    split_html_op_items,
)

_EE_HTML_FILE_BOUNDARY = "\x02"
_EE_HTML_FILE_PAYLOAD_RULE = "ee_new_format_html_file_payload_unread"
_EE_HTML_FILE_QUOTE_TAIL_RE = compile_classifier_regex(
    r"\s{0,2}[.;]?\s{0,2}",
    classifier_id="estonia.target_resolution.html_file_quote_tail",
    enable_prefilter=False,
)
_EE_PAYLOAD_QUOTE_INTRO_RE = compile_classifier_regex(
    r"(?:järgmises\s+sõnastuses|järgnevas\s+sõnastuses|järgmiselt)\s*:\s*",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.payload_quote_intro",
    enable_prefilter=False,
)

_EE_REGULATION_CITATION_RE = compile_classifier_regex(
    r"(?P<issuer>Vabariigi Valitsuse|(?:[a-zõäöüšž]{1,32}+- ja )?[a-zõäöüšž-]{1,48}ministri) "
    r"(?P<enactment>" + _EE_REGULATION_CITATION_DATE + r")(?P<year_word>a )?määrus(?P<case>ega|es|e|t) nr (?P<number>[0-9]{1,6}) ",
    re.IGNORECASE,
    classifier_id="estonia.grafter.cross_act_repeal.regulation_citation",
    enable_prefilter=False,
)
_EE_CITED_REGULATION_PARAGRAPH_RE = compile_classifier_regex(
    r"\s{0,200}<p>(?P<intro>[^<]{1,1800})</p>",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.cited_regulation_paragraph",
    enable_prefilter=False,
)
_EE_SINGULAR_REGULATION_WORDING_RE = compile_classifier_regex(
    r"\s{0,200}<p>(?P<intro>[^<]{1,1800})</p>\s{0,200}<p>(?P<clause>[^<]{1,3600})</p>\s{0,200}",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.singular_regulation_wording",
    enable_prefilter=False,
)
_EE_CITED_ITEMS_SUBJECT_SURFACE = r"§ [0-9]{1,4} lõike [0-9]{1,4} punktid "
_EE_CITED_ITEMS_SUBJECT_RE = compile_classifier_regex(
    _EE_CITED_ITEMS_SUBJECT_SURFACE,
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.cited_items_subject",
    enable_prefilter=False,
)
_EE_CITED_ITEMS_WORDING_RE = compile_classifier_regex(
    _EE_CITED_ITEMS_SUBJECT_SURFACE + r"(?P<labels>[0-9 ,ja–-]{1,120}) sõnastatakse järgmiselt: ",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.cited_items_wording",
    enable_prefilter=False,
)
_EE_ENACTMENT_BASIS_RE = compile_classifier_regex(
    r'Määrus kehtestatakse (?:[„«"][^„«"“”»]{1,260}[”"»]|Vabariigi Valitsuse seaduse|'
    r'perioodi [0-9]{4}[–-][0-9]{4} struktuuritoetuse seaduse) § [0-9]{1,4}(?: lõike [0-9]{1,4}+)?',
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.regulation_enactment_basis",
    enable_prefilter=False,
)
_EE_ENACTMENT_SECTION_RE = compile_classifier_regex(
    r"[0-9]{1,4}(?: lõike [0-9]{1,4}+)?",
    classifier_id="estonia.target_resolution.regulation_enactment_section",
    enable_prefilter=False,
)
_EE_REGULATION_APPLICATION_RE = compile_classifier_regex(
    r"(?:Määrust|Paragrahvi (?P<section>[0-9]{1,4})) rakendatakse tagasiulatuvalt "
    r"(?P<year>[0-9]{4})\. aasta (?P<day>[0-9]{1,2})\. (?P<month>[a-zõäöüšž]{4,12})\.",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.regulation_retroactive_application",
    enable_prefilter=False,
)
_EE_REGULATION_COMMENCEMENT_RE = compile_classifier_regex(
    r"Määrus jõustub (?P<day>[0-9]{1,2})\. (?P<month>[a-zõäöüšž]{4,12}) (?P<year>[0-9]{4})\. a\.",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.regulation_commencement",
    enable_prefilter=False,
)
_EE_PUBLISHED_CALENDAR_DAY_RE = compile_classifier_regex(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[+-](?:0[0-9]|1[0-4]):[0-5][0-9])?",
    classifier_id="estonia.target_resolution.published_calendar_day",
    enable_prefilter=False,
)
_EE_PREAMBLE_OTHER_LAW_RE = compile_classifier_regex(
    r"[a-zõäöüšž-]{1,64}seaduse",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.regulation_enactment_other_law",
    enable_prefilter=False,
)
_EE_WORK_TITLE_QUOTES = str.maketrans({"„": '"', "“": '"', "”": '"', "«": '"', "»": '"'})
_EE_REGULATION_MONTHS = (
    "jaanuari", "veebruari", "märtsi", "aprilli", "mai", "juuni",
    "juuli", "augusti", "septembri", "oktoobri", "novembri", "detsembri",
)

def ee_complete_genitive_regulation_citation(text: str) -> bool:
    citation = _EE_REGULATION_CITATION_RE.fullmatch(text)
    return (
        citation is not None and citation["year_word"] is not None
        and citation["case"].casefold() == "e" and "- ja " not in citation["issuer"].casefold()
    )


_EE_DIRECT_TARGET_PREFIX_STRIP_RULE = "ee_direct_target_title_prefix_stripped_for_structural_repeal"
_EE_PRINTED_JOURNALS = (
    "RT III", "RT II", "RT IV", "RT I", "RTL", "RT",
    "ENSV Teataja", "ENSV ÜVT", "Eesti Vabariigi Teataja",
)
_EE_JOURNAL_DATE_RE = compile_classifier_regex(
    r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}",
    classifier_id="estonia.target_resolution.published_journal_date",
    enable_prefilter=False,
)
_EE_JOURNAL_ITEM_RE = compile_classifier_regex(
    r"[0-9]{1,6}|[0-9]{1,6}[/–-][0-9]{1,6}",
    classifier_id="estonia.target_resolution.published_journal_item",
    enable_prefilter=False,
)
_EE_OLD_FORMAT_DIRECT_TARGET_PREFIX_STRIP_BEFORE_CARRY_RULE = (
    "ee_old_format_direct_target_title_prefix_stripped_before_carry"
)
_EE_OLD_FORMAT_CARRIED_SECTION_SCOPE_RULE = "ee_old_format_carried_section_scope"
_EE_OLD_FORMAT_EXPLICIT_SECTION_BLOCK_RULE = "ee_old_format_explicit_section_block"
_EE_PARENTHESIZED_SECTION_WITNESS = "parenthesized section heading "
_EE_PARENTHESIZED_SECTION_HEADING_RE = compile_classifier_regex(
    r"<p\b[^>]*>\s*<(?:b|strong)>\s*\(\d{1,3}\)\s*</(?:b|strong)>\s*"
    r"Paragrahv(?:i|is)?[^<]{0,60}</p>",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.parenthesized_section_heading",
    enable_prefilter=False,
)
_EE_OLD_FORMAT_EXPLICIT_SECTION_BLOCK_RE = compile_classifier_regex(
    r"paragrahv(?:i|is)? (?P<section>\d{1,4}|\d{1,4} \d{1,3}|\d{1,4}[¹²³⁴⁵⁶⁷⁸⁹⁰]{1,3})"
    r"(?: ?| tehakse järgmised muudatused):",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.explicit_section_block",
    enable_prefilter=False,
)
_EE_OLD_FORMAT_DOTTED_ITEM_RE = compile_classifier_regex(
    r"(?P<number>[1-9][0-9]{0,2})\. (?P<clause>\S.*)",
    classifier_id="estonia.target_resolution.old_format_dotted_item",
    enable_prefilter=False,
)
_EE_RELATIVE_SECTION_TEXT_RE = compile_classifier_regex(
    r"(?:pealkir(?:i|jas?|jast)|senine tekst|tekstis|sissejuhata\w{1,6} lauseosa)\b",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.relative_section_text",
    enable_prefilter=False,
)
_EE_SECTION_BLOCK_TEXT_CHANGE_RE = compile_classifier_regex(
    r"(?:asendatakse|jäetakse välja)\s{1,5}(?:sõna(?:d|ga)?|tekstiosa|arv(?:ud)?)\b",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.section_block_text_change",
    enable_prefilter=False,
)
_EE_SECTION_BLOCK_ORDINAL_REPEAL_RE = compile_classifier_regex(
    r"tunnistatakse kehtetuks [1-9][0-9]{0,3}\. lõige[.;]?",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.section_block_ordinal_repeal",
    enable_prefilter=False,
)
_EE_OLD_FORMAT_WRAPPER_SCOPE_INHERITED_RULE = "ee_old_format_wrapper_scope_inherited"
_EE_OLD_FORMAT_DIRECT_HEADER_TARGET_SECTION_RULE = "ee_old_format_direct_header_target_section"
_EE_OLD_FORMAT_PREAMBLE_CLAUSE_NON_BODY_RULE = "ee_old_format_preamble_clause_non_body"
_EE_PREAMBLE_OPERAND_RE = compile_classifier_regex(
    r"\bpreambul(?:is|ist|it)?\s{1,5}(?:asendatakse|muudetakse|täiendatakse|jäetakse|sõnastatakse)\b",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.preamble_operand",
    enable_prefilter=False,
)
_EE_OLD_FORMAT_CONTAINER_HEADING_TARGET_BLOCKS_SECTION_CARRY_RULE = (
    "ee_old_format_container_heading_target_blocks_section_carry"
)
_EE_PREAMBLE_CLAUSE_NON_BODY_RULE = "ee_preamble_clause_non_body"
_EE_STATUTE_TITLE_REPLACE_RULE = "ee_statute_title_replace"
_EE_TITLE_CLAUSE_UNRESOLVED_NON_BODY_RULE = "ee_title_clause_unresolved_non_body"
_EE_NEW_FORMAT_OP_TEXT_TARGET_TITLE_MISMATCH_RULE = "ee_new_format_op_text_target_title_mismatch"
_EE_OLD_FORMAT_OUT_OF_BODY_APPENDIX_CLAUSE_RULE = "ee_old_format_out_of_body_appendix_clause_not_section_scoped"
_EE_OUT_OF_BODY_APPENDIX_CLAUSE_RULE = "ee_out_of_body_appendix_clause_not_section_scoped"
_EE_UNPARSED_OPERATION_CLAUSE_RULE = "ee_unparsed_operation_clause"
_EE_OLD_FORMAT_UNPARSED_META_REJECTED_RULE = "ee_old_format_unparsed_meta_rejected"
_EE_NEW_FORMAT_TARGET_ACT_HEADER_NOT_WRAPPER_RULE = "ee_new_format_target_act_header_not_wrapper_instruction"
_EE_HTML_AMENDMENT_SECTION_HEADING_WRAPPER_STRIPPED_RULE = "ee_html_amendment_section_heading_wrapper_stripped"
_EE_EMBEDDED_OPEN_QUOTE_SECTION_HEADER_RULE = "ee_embedded_open_quote_payload_section_header"
_EE_OLD_FORMAT_OPEN_QUOTE_SECTION_HEADER_RULE = "ee_old_format_open_quote_payload_section_header"
_EE_NESTED_DIRECT_TARGET_LAW_CLAUSE_RULE = "ee_nested_direct_target_law_clause"
_EE_NESTED_DIRECT_TARGET_HEADER_CARRY_RULE = "ee_nested_direct_target_law_clause_header_carry"
_OP_TEXT_RULE_PREFIX = "\x1eLAWVM_RULE:"
_OP_TEXT_RULE_SUFFIX = "\x1f"

def _ee_parse_rejection_target_resolution_coverage(
    *,
    rule_id: str,
    reason: str,
    source_id: str,
    target_title: str = "",
    statute_fragment: str = "",
    candidates: tuple[TargetResolutionCandidate, ...] = (),
) -> TargetResolutionCoverage:
    """Build parse-rejection target-resolution coverage as the typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return TargetResolutionCoverage(
        rule_id=rule_id,
        phase="parse",
        reason=reason,
        resolution_status=TARGET_REJECTED,
        source_target=target_title or statute_fragment or source_id,
        candidate_count=len(candidates),
        candidates=candidates,
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        detail={
            "jurisdiction_status": reason,
            "target_title": target_title,
            "statute_fragment": statute_fragment,
        },
    )


def _record_ee_parse_rejection(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    kind: str,
    message: str,
    source_id: str,
    rule_id: str,
    reason: str,
    family: str,
    target_title: str = "",
    statute_fragment: str = "",
) -> None:
    if adjudications_out is None:
        return
    candidates = (
        (
            TargetResolutionCandidate(
                target=statute_fragment,
                reason="source_statute_fragment",
            ),
        )
        if statute_fragment
        else ()
    )
    typed_target_resolution = _ee_parse_rejection_target_resolution_coverage(
        rule_id=rule_id,
        reason=reason,
        source_id=source_id,
        target_title=target_title,
        statute_fragment=statute_fragment,
        candidates=candidates,
    )
    adjudications_out.append(
        CompileAdjudication(
            kind=kind,
            message=message,
            source_statute=source_id,
            blocking=True,
            phase="parse",
            detail=diagnostic_detail(
                rule_id=rule_id,
                phase="parse",
                family=family,
                reason=reason,
                blocking=True,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.RECORD,
                detail={
                    "target_title": target_title,
                    "statute_fragment": statute_fragment,
                    "target_resolution": typed_target_resolution.to_diagnostic_detail(),
                },
            ),
        )
    )


def _record_ee_old_format_unparsed_meta_rejection(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    op: LegalOperation,
    source_id: str,
    effective_text: str,
    target_title: str,
) -> None:
    if adjudications_out is None:
        return
    adjudications_out.append(
        CompileAdjudication(
            kind="ee_parse_old_format_unparsed_meta_rejected",
            message=(
                "Estonia old-format lowering rejected an unparsed META operation "
                "instead of silently treating it as executable body law."
            ),
            source_statute=source_id,
            op_id=op.op_id,
            blocking=True,
            phase="parse",
            detail=diagnostic_detail(
                rule_id=_EE_OLD_FORMAT_UNPARSED_META_REJECTED_RULE,
                phase="parse",
                family="unsupported_source_lane",
                reason="unparsed_meta_not_executable",
                blocking=True,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.RECORD,
                target_title=target_title,
                source_text=effective_text[:500],
            ),
        )
    )


def _with_op_text_rule(text: str, rule_id: str) -> str:
    return f"{_OP_TEXT_RULE_PREFIX}{rule_id}{_OP_TEXT_RULE_SUFFIX}{text}"


def _registry_record_matches_all(record: object, *surfaces: str) -> bool:
    """Return True only when every non-empty surface belongs to the same registry record."""
    narrowed_record = cast(EEActIdentityRecord, record)
    checked = [surface for surface in surfaces if surface]
    return bool(checked) and all(act_identity_matches_title(narrowed_record, surface) for surface in checked)


def _strip_old_format_item_prefix(text: str) -> str:
    return re.sub(r"^\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\)\s*", "", text).strip()


def _is_out_of_body_appendix_or_note_clause(text: str) -> bool:
    stripped = _strip_old_format_item_prefix(text).replace("\xa0", " ").lower()
    return bool(
        ee_has_appendix_subject(stripped)
        or re.match(r"^(?:määrust|seadust)\s+täiendatakse\s+(?:senise\s+)?lisa(?:ga|dega)?\b", stripped)
        or re.search(
            r"[„\"“][^”\"]+[”\"]\s+lisa(?:s|d|ga)?\s*\d*"
            r"\s+(?:kehtestatakse|sõnastatakse|tunnistatakse)\b",
            stripped,
        )
        or re.match(r"^(?:määruse|seaduse)\s+(?:kolmas\s+)?normitehnili\w*\s+märkus", stripped)
    )


def _is_preamble_clause_non_body(text: str) -> bool:
    stripped = _strip_old_format_item_prefix(text).lower()
    return bool(re.match(r"^(?:määruse|seaduse)\s+preambul(?:is|ist|it)?\b", stripped))


def _is_relative_section_instruction(text: str, *, section_block: bool = False) -> bool:
    preamble = _instruction_preamble(old_format_strip_item_label(text), mask_quoted=True).lstrip()
    return (
        _ee_has_relative_section_target(preamble)
        # lawvm-regex: owning_parser recognizes section-level subjects before lowering.
        or _EE_RELATIVE_SECTION_TEXT_RE.match(preamble) is not None
        # lawvm-regex: owning_parser a bare text edit is relative only in an explicit block.
        or (section_block and _EE_SECTION_BLOCK_TEXT_CHANGE_RE.match(preamble) is not None)
        or (section_block and _EE_SECTION_BLOCK_ORDINAL_REPEAL_RE.fullmatch(preamble) is not None)
    )


def _is_title_clause_non_body(text: str) -> bool:
    stripped = _strip_old_format_item_prefix(text).lower()
    if re.match(
        r"^(?:määruse|seaduse)\s+pealkirjas\s+(?:ja|ning)\s+"
        r"(?:(?:määruse|seaduse)\s+)?teksti[s]?\b",
        stripped,
    ):
        return False
    return bool(re.match(r"^(?:määruse|seaduse)\s+pealkir(?:i|jas|jast)\b", stripped))


def _is_container_heading_target_clause(text: str) -> bool:
    stripped = _strip_old_format_item_prefix(text).lower()
    return bool(
        re.search(
            r"\b(?:"
            r"\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*[.]?\s*"
            r"|esimese\s+|teise\s+|kolmanda\s+|neljanda\s+|viienda\s+|kuuenda\s+|"
            r"seitsmenda\s+|kaheksanda\s+|üheksanda\s+|kümnenda\s+"
            r")?peatüki\s+pealkir(?:i|ja(?:s|st)?)\b"
            r"|\b\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*[.]?\s*osa\s+"
            r"\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*[.]?\s*peatüki\s+pealkir(?:i|ja(?:s|st)?)\b"
            r"|\b\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*[.]?\s*peatüki\s+"
            r"\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*[.]?\s*jao\s+pealkir(?:i|ja(?:s|st)?)\b",
            stripped,
            re.IGNORECASE,
        )
    )


def _looks_like_legal_title_surface(text: str) -> bool:
    """Return True for target titles whose surface names a legal act kind."""
    lowered = text.lower()
    return any(kind in lowered for kind in ("seadus", "seadustik", "koodeks", "määrus"))


def _non_body_meta_op(
    *,
    source: OperationSource,
    source_text: str,
    sequence: int,
    rule_id: str,
) -> LegalOperation:
    return LegalOperation(
        op_id=f"ee-non-body-clause-{sequence}-{source.statute_id}",
        sequence=sequence,
        action=StructuralAction.META,
        target=LegalAddress(path=()),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=source_text,
            attrs={"source_family": rule_id},
        ),
        source=replace(source, raw_text=source_text[:200]),
        provenance_tags=(source_text[:200], rule_id),
        witness_rule_id=rule_id,
    )


def _statute_title_replace_op(
    *,
    source: OperationSource,
    source_text: str,
    sequence: int,
) -> LegalOperation:
    title = (_extract_quoted_content(source_text) or "").strip()
    return LegalOperation(
        op_id=f"ee-statute-title-replace-{sequence}-{source.statute_id}",
        sequence=sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(), special=FacetKind.HEADING),
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=title,
            attrs={"source_family": _EE_STATUTE_TITLE_REPLACE_RULE},
        ),
        source=replace(source, raw_text=source_text[:200]),
        provenance_tags=(source_text[:200], _EE_STATUTE_TITLE_REPLACE_RULE),
        witness_rule_id=_EE_STATUTE_TITLE_REPLACE_RULE,
    )


def _mark_old_format_out_of_body_clause(op: LegalOperation, source_text: str) -> LegalOperation:
    tags = tuple((*op.provenance_tags, _EE_OLD_FORMAT_OUT_OF_BODY_APPENDIX_CLAUSE_RULE))
    # The META relabel moves a body op into the out-of-body evidence lane.
    # Body-replay-only fields (text_patch/anchor/destination) are forbidden on
    # META by LegalOperation.__post_init__, so they must be cleared here. The
    # source-text witness is preserved on the META payload (spec rule 78).
    return replace(
        op,
        action=StructuralAction.META,
        target=LegalAddress(path=()),
        anchor=None,
        destination=None,
        text_patch=None,
        payload=IRNode(
            kind=IRNodeKind.CONTENT,
            text=source_text,
            attrs={"source_family": _EE_OLD_FORMAT_OUT_OF_BODY_APPENDIX_CLAUSE_RULE},
        ),
        provenance_tags=tags,
        witness_rule_id=_EE_OLD_FORMAT_OUT_OF_BODY_APPENDIX_CLAUSE_RULE,
    )


def _is_unparsed_operation_meta(op: LegalOperation) -> bool:
    return (
        op.action is StructuralAction.META
        and op.payload is not None
        and op.payload.attrs.get("source_family") == _EE_UNPARSED_OPERATION_CLAUSE_RULE
    )


def _strip_following_amendment_section_from_out_of_body_clause(text: str) -> str:
    """Keep non-body appendix/note clauses from absorbing following § sections."""
    return re.split(
        r"\s+§\s*\d[\d\s_]*\.(?:\s|\x01)+",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip()


def _title_numeric_measure_markers(text: str) -> frozenset[str]:
    """Return source-identifying numeric programme/measure markers from an EE title."""
    normalized = text.lower().replace("\xa0", " ")
    markers = {
        re.sub(r"\s+", " ", match.group(0)).strip()
        for match in re.finditer(
            r"\b(?:meetme|meede|tegevuse)\s+\d+(?:\.\d+)+\b",
            normalized,
            re.IGNORECASE,
        )
    }
    return frozenset(markers)


def _title_numeric_measure_markers_compatible(target_title: str, candidate_title: str) -> bool:
    target_markers = _title_numeric_measure_markers(target_title)
    candidate_markers = _title_numeric_measure_markers(candidate_title)
    return not target_markers or not candidate_markers or bool(target_markers & candidate_markers)


def _title_temporal_identity_surfaces(text: str) -> tuple[str, ...]:
    quoted = [match.group(1) for match in re.finditer(r'[„"“]([^„”“"]{4,260})[”“"]', text or "")]
    if quoted:
        return tuple(quoted)
    return (text,)


def _title_temporal_identity_markers(text: str) -> frozenset[str]:
    """Return title-owned year/range markers used to distinguish similar programme acts."""
    markers: set[str] = set()
    for surface in _title_temporal_identity_surfaces(text):
        normalized = surface.lower().replace("\xa0", " ")
        normalized = normalized.replace("−", "-").replace("–", "-").replace("—", "-")
        for match in re.finditer(r"\b(?P<start>19\d{2}|20\d{2})\s*-\s*(?P<end>\d{2}|19\d{2}|20\d{2})\b", normalized):
            start = match.group("start")
            end = match.group("end")
            if len(end) == 2:
                end = start[:2] + end
            markers.add(f"range:{start}-{end}")
        for match in re.finditer(r"\b(?P<year>19\d{2}|20\d{2})\.\s*aasta\b", normalized):
            markers.add(f"year:{match.group('year')}")
    return frozenset(markers)


def _title_temporal_identity_markers_compatible(target_title: str, candidate_title: str) -> bool:
    target_markers = _title_temporal_identity_markers(target_title)
    candidate_markers = _title_temporal_identity_markers(candidate_title)
    return not target_markers or not candidate_markers or bool(target_markers & candidate_markers)


def numeric_measure_markers_compatible(target_title: str, candidate_title: str) -> bool:
    """Public gate for avoiding cross-routing between numbered programme measures."""
    return _title_numeric_measure_markers_compatible(target_title, candidate_title)


@dataclass(frozen=True)
class NewFormatGateFlags:
    """Root-level new-format amendment routing flags."""

    is_omnibus: bool
    dedicated_kws: tuple[str, ...]
    has_dedicated: bool


@dataclass(frozen=True)
class NewFormatParagraphContext:
    """Per-paragraph routing context for new-format amendment parsing."""

    para_label: str
    para_title: str
    first_tava: str
    has_direct_target_clause: bool
    embedded_target_sections: tuple[str, ...]
    base_act_name: str
    source: OperationSource


@lru_cache(maxsize=8192)
def title_matches_para(target_title: str, para_title: str) -> bool:
    """Return True if para_title refers to the same statute as target_title.

    Morphology decides the match. An act-identity registry hit does not.
    """
    if not para_title:
        return False
    if not _title_numeric_measure_markers_compatible(target_title, para_title):
        return False
    if not _title_temporal_identity_markers_compatible(target_title, para_title):
        return False
    # Normalize: strip "muutmine", convert genitive endings
    para_norm = re.sub(r'\s+muutmine\s*$', '', para_title.strip(), flags=re.IGNORECASE)
    para_norm = re.sub(r'\bseaduse\b', 'seadus', para_norm)
    para_norm = re.sub(r'\bseadust\b', 'seadus', para_norm)
    para_norm = re.sub(r'\bseadustiku\b', 'seadustik', para_norm)
    para_norm = re.sub(r'\bseadustikku\b', 'seadustik', para_norm)
    para_norm = re.sub(r'\bkoodeksi\b', 'koodeks', para_norm)
    para_norm = re.sub(r'\bkoodeksit\b', 'koodeks', para_norm)
    para_norm = re.sub(r'\bseaduste\b', 'seadus', para_norm)
    para_norm = re.sub(r'\bmäärust\b', 'määrus', para_norm)
    para_norm = re.sub(r'\bmääruse\b', 'määrus', para_norm)
    para_norm = para_norm.lower().strip()
    target_norm = target_title.lower().strip()
    if ("rakendamise seadus" in para_norm) != ("rakendamise seadus" in target_norm):
        return False
    # Direct substring match (most common case)
    if target_norm in para_norm or para_norm in target_norm:
        return True
    # Word-overlap: all meaningful words in target must appear exactly after
    # normalization. Avoid loose prefix fallback here because it causes
    # cross-statute contamination such as "Kohtutäituri" matching "Kohtute".
    _SKIP = {'seadus', 'seadustik', 'koodeks', 'ja', 'ning', 'või', 'nende'}
    target_words = [w for w in re.split(r'\W+', target_norm) if len(w) > 3 and w not in _SKIP]
    if not target_words:
        return False
    para_words = {w for w in re.split(r'\W+', para_norm) if w}

    def _word_matches(target_word: str) -> bool:
        if target_word in para_words:
            return True
        if target_word.endswith("ne") and (target_word[:-2] + "se") in para_words:
            return True
        return False

    return all(_word_matches(w) for w in target_words)


@lru_cache(maxsize=8192)
def strict_title_match_para(target: str, para: str) -> bool:
    """Strict title match for wrapper headers that must name the same statute.

    Morphology decides the match. An act-identity registry hit does not.
    """
    if not para or not target:
        return False
    if not _title_numeric_measure_markers_compatible(target, para):
        return False
    if not _title_temporal_identity_markers_compatible(target, para):
        return False

    def _normalize_word(word: str) -> str:
        replacements = (
            ("seadustes", "seadus"),
            ("seaduses", "seadus"),
            ("seaduste", "seadus"),
            ("seaduse", "seadus"),
            ("seadust", "seadus"),
            ("seadustikus", "seadustik"),
            ("seadustiku", "seadustik"),
            ("seadustikku", "seadustik"),
            ("koodeksis", "koodeks"),
            ("koodeksi", "koodeks"),
            ("koodeksit", "koodeks"),
            ("määruses", "määrus"),
            ("määruse", "määrus"),
            ("määrust", "määrus"),
        )
        for suffix, repl in replacements:
            if word.endswith(suffix):
                return word[: -len(suffix)] + repl
        return word

    para_norm = re.sub(r'\s+muutmine\s*$', '', para.strip(), flags=re.IGNORECASE).lower()
    target_norm = target.strip().lower()
    if ("rakendamise seadus" in para_norm) != ("rakendamise seadus" in target_norm):
        return False
    _SKIP = {'seadus', 'seadustik', 'koodeks', 'ja', 'ning', 'või', 'nende'}
    target_words = [
        _normalize_word(w)
        for w in re.split(r'\W+', target_norm)
        if len(_normalize_word(w)) > 3 and _normalize_word(w) not in _SKIP
    ]
    if not target_words:
        return False
    para_words = {
        _normalize_word(w)
        for w in re.split(r'\W+', para_norm)
        if _normalize_word(w)
    }
    return all(w in para_words for w in target_words)


def matches_target_statute_header(target_title: str, para_title: str) -> bool:
    """Match statute-targeting paragraph headers without overfitting to nominative form.

    Morphology decides the match. An act-identity registry hit does not.
    """
    return strict_title_match_para(target_title, para_title) or title_matches_para(target_title, para_title)


def intro_fragment_matches_target(
    *,
    target_title: str,
    stat_fragment: str,
    source_id: str = "",
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
) -> bool:
    """Return True when an untitled intro fragment still targets the requested statute."""
    if not target_title or not stat_fragment:
        return False
    lookup_kwargs: dict[str, object] = {
        "title": target_title,
        "alias": stat_fragment,
    }
    if source_id:
        lookup_kwargs["akt_viide"] = source_id
    registry_record = lookup_act_identity(**lookup_kwargs)
    if registry_record is not None and _registry_record_matches_all(registry_record, target_title, stat_fragment):
        return True
    return title_matches_para(target_title, stat_fragment)


def registry_supports_target_statute(
    *,
    para_title: str,
    first_tava: str,
    target_title: str,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
) -> bool:
    """Return True when the paragraph title or intro fragment resolve to the target statute."""
    if not target_title:
        return False
    stat_fragment = extract_intro_statute_fragment(first_tava)
    registry_record = lookup_act_identity(
        title=para_title,
        alias=stat_fragment or target_title,
    )
    return bool(
        registry_record is not None
        and (
            _registry_record_matches_all(registry_record, target_title, stat_fragment)
            or _registry_record_matches_all(registry_record, target_title, para_title)
        )
    )


def detect_dedicated_target_gate(
    *,
    paragraph_infos: Sequence[tuple[str, str]],
    target_title: str,
    dedicated_kws: Sequence[str],
) -> bool:
    """Return True when any paragraph looks like a dedicated target-statute gate."""
    if not target_title:
        return False
    for para_title, first_tava in paragraph_infos:
        para_title_lower = para_title.lower()
        stat_fragment = extract_intro_statute_fragment(first_tava)
        if registry_supports_target_statute(
            para_title=para_title,
            first_tava=first_tava,
            target_title=target_title,
        ):
            return True
        if any(kw in para_title_lower for kw in dedicated_kws) and strict_title_match_para(target_title, para_title):
            return True
        if stat_fragment and title_matches_para(target_title, stat_fragment):
            return True
    return False


def prepare_new_format_gate_flags(
    *,
    root: XmlElement,
    ns_str: str,
    target_title: str,
    first_tavatekst_text: Callable[[XmlElement, str], str],
    text_finder: Callable[[XmlElement | None], str],
    find_child: Callable[[XmlElement, str, str], XmlElement | None],
    is_omnibus_amendment: Callable[[XmlElement, str, str], bool],
) -> NewFormatGateFlags:
    """Collect root-level gate flags for new-format amendment parsing."""
    dedicated_kws = ("muutmine", "kehtetuks tunnistamine", "täiendamine")
    is_omnibus = is_omnibus_amendment(root, ns_str, target_title) if target_title else False
    has_dedicated = detect_dedicated_target_gate(
        paragraph_infos=[
            (
                text_finder(find_child(para, ns_str, "paragrahvPealkiri")) or "",
                first_tavatekst_text(para, ns_str),
            )
            for para in root.iter(_ns(ns_str, "paragrahv"))
        ],
        target_title=target_title,
        dedicated_kws=dedicated_kws,
    )
    return NewFormatGateFlags(
        is_omnibus=is_omnibus,
        dedicated_kws=dedicated_kws,
        has_dedicated=has_dedicated,
    )


def plain_html_text(html_block: str) -> str:
    """Normalize one HTML block to plain text for target-routing heuristics."""
    text = re.sub(r"<[^>]+>", " ", html_block)
    text = html_lib.unescape(text)
    text = text.replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _looks_like_embedded_act_section_intro(plain: str) -> bool:
    """Return True for embedded act wrappers, not payload cross-references.

    Some quoted replacement payloads cite another regulation by full title.
    Those citations are legal text inside the payload; they must not reroute
    the rest of the current paragraph into the cited regulation.
    """
    if not extract_intro_statute_fragment(plain.lstrip('„"« ')):
        return False
    lowered = plain.lower()
    if re.search(
        r"\btehakse\s+(?:järgmised\s+)?muudatused\b",
        lowered,
        re.IGNORECASE,
    ):
        return True
    return bool(
        re.search(
            r"\b(?:§|paragrahv(?:i|is|ist)?)\s*\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*"
            r"(?:(?![.;:]).){0,180}"
            r"\b(?:sõnastatakse|muudetakse|täiendatakse|tunnistatakse|"
            r"asendatakse|jäetakse\s+välja|lisatakse)\b",
            lowered,
            re.IGNORECASE | re.DOTALL,
        )
    )


def _nested_payload_contains_direct_target_instruction(
    *,
    text: str,
    target_title: str,
    lookup_act_identity: Callable[..., object | None],
    title_matcher: Callable[[str, str], bool],
) -> bool:
    nested = _extract_quoted_content(text)
    if not nested:
        return False
    nested_preamble = _instruction_preamble(nested)
    if not re.search(
        r"\b(?:asendatakse|täiendatakse|tunnistatakse|sõnastatakse|"
        r"muudetakse|jäetakse\s+välja|lisatakse)\b",
        nested_preamble,
        re.IGNORECASE,
    ):
        return False
    nested_fragment = extract_intro_statute_fragment(nested_preamble)
    if direct_target_clause_matches_registry(
        fragment=nested_fragment,
        target_title=target_title,
        lookup_act_identity=lookup_act_identity,
        title_matcher=title_matcher,
    ):
        return True
    return bool(is_specific_direct_target_fragment(nested_fragment) and title_matcher(target_title, nested_fragment))


def split_embedded_act_sections(html_block: str) -> list[str]:
    """Split hybrid new-format HTML blocks that embed internal §-act sections."""
    paras = re.findall(r"<p\b[^>]*>.*?</p>", html_block, flags=re.DOTALL | re.IGNORECASE)
    if not paras:
        return []

    sections: list[str] = []
    current: list[str] = []
    saw_header = False
    current_started_from_intro = False
    quote_balance = 0

    def _current_has_unclosed_payload_quote() -> bool:
        text = "\n".join(plain_html_text(para) for para in current)
        return _has_unclosed_payload_quote_after_formula(text)

    def _current_claims_inner_section_insert() -> bool:
        text = "\n".join(plain_html_text(para) for para in current)
        return bool(
            re.search(
                r"\b(?:sinna\s+)?lisatakse\s+§\s*\d",
                text,
                re.IGNORECASE,
            )
        )

    for para_html in paras:
        plain = plain_html_text(para_html)
        intro_fragment = extract_intro_statute_fragment(plain.lstrip('„"« '))
        starts_with_quote = plain.lstrip().startswith(("„", '"', "«"))
        starts_from_paragraph_header = bool(
            re.match(r"^§\s*\d+\.\s+", plain)
            and any(kw in plain.lower() for kw in ("muutmine", "kehtetuks tunnistamine", "täiendamine"))
        ) or bool(intro_fragment and _looks_like_embedded_act_section_intro(plain))
        if (
            starts_from_paragraph_header
            and current
            and (_current_has_unclosed_payload_quote() or _current_claims_inner_section_insert())
        ):
            current.append(para_html)
            continue
        if starts_from_paragraph_header:
            if current:
                sections.append("\n".join(current))
            current = [para_html]
            saw_header = True
            current_started_from_intro = (
                bool(intro_fragment) and starts_with_quote
            )
            quote_balance = (
                plain.count("„") + plain.count("«") + plain.count('"')
                - plain.count("”") - plain.count("»")
            )
            continue
        if current:
            bare_section_header = bool(re.match(r"^§\s*\d+\.\s+", plain))
            if (
                bare_section_header
                and not current_started_from_intro
                and not _current_has_unclosed_payload_quote()
            ):
                sections.append("\n".join(current))
                current = []
                current_started_from_intro = False
                quote_balance = 0
                continue
            if current_started_from_intro:
                m_outer_resume = re.match(r"^\s*(\d+)\)", plain)
                if m_outer_resume and int(m_outer_resume.group(1)) >= 20:
                    sections.append("\n".join(current))
                    current = []
                    current_started_from_intro = False
                    quote_balance = 0
                    continue
            current.append(para_html)
            if current_started_from_intro:
                quote_balance += (
                    plain.count("„") + plain.count("«") + plain.count('"')
                    - plain.count("”") - plain.count("»")
                )
                if quote_balance <= 0 and not _current_claims_inner_section_insert():
                    sections.append("\n".join(current))
                    current = []
                    current_started_from_intro = False
                    quote_balance = 0
    if current:
        sections.append("\n".join(current))
    return sections if saw_header else []


def split_embedded_paragraph_headers(html_block: str) -> list[str]:
    """Fallback split on any paragraph-level §-header in giant omnibus blocks."""
    paras = re.findall(r"<p\b[^>]*>.*?</p>", html_block, flags=re.DOTALL | re.IGNORECASE)
    if not paras:
        return []

    sections: list[str] = []
    current: list[str] = []
    saw_header = False
    for para_html in paras:
        plain = plain_html_text(para_html)
        if re.match(r"^§\s*\d+\.\s+", plain):
            if current:
                sections.append("\n".join(current))
            current = [para_html]
            saw_header = True
            continue
        if current:
            current.append(para_html)
    if current:
        sections.append("\n".join(current))
    return sections if saw_header else []


def _has_embedded_open_quote_payload_section_header(html_block: str) -> bool:
    """Detect paragraph-level section headers that belong to an open quoted payload."""
    paras = re.findall(r"<p\b[^>]*>.*?</p>", html_block, flags=re.DOTALL | re.IGNORECASE)
    if not paras:
        return False
    accumulated: list[str] = []
    for para_html in paras:
        plain = plain_html_text(para_html)
        if re.match(r"^§\s*\d+\.\s+", plain):
            text = "\n".join(accumulated)
            marker_matches = list(re.finditer(
                r"(?:järgmises\s+sõnastuses|järgnevas\s+sõnastuses|järgmiselt)\s*:\s*",
                text,
                re.IGNORECASE | re.DOTALL,
            ))
            if marker_matches:
                tail = text[marker_matches[-1].end():].lstrip()
                if tail.startswith(("„", '"', "“", "«", "ˮ")) and not re.search(
                    r'[“”"»ˮ]\s*[.;:]?\s*$',
                    tail,
                ):
                    return True
            if text.count("„") > text.count("“") + text.count("”"):
                return True
        accumulated.append(plain)
    return False


def _has_unclosed_payload_quote_after_formula(text: str, *, account_nested: bool = False) -> bool:
    """True iff ``text`` carries a quoted payload whose opening quote has not
    been locally closed after its opening marker.

    EE old-format amendment HTML wraps inserted payloads in quoted text:

      ``paragrahvi N täiendatakse lõikega M järgmises sõnastuses:
      „(M) ..."`` ...

    When the wrapper-section splitter considers a split at the next ``§ N.``
    boundary, the current block is unsafe to split iff such a payload marker
    has opened but not yet locally closed.

    A strict balanced quote count (``open_count > close_count``) is too
    conservative: it considers ANY global imbalance as "unclosed". That
    breaks per-section extraction for acts whose source HTML carries a
    single unmatched ``„`` somewhere mid-document (corpus witness:
    ``123122021012`` produced 0 wrapper splits vs pre-balanced-count's 5,
    dropping its bench row ``112102018008`` from 93.5%/13-open to
    74.2%/39-open).

    The marker-local heuristic instead looks at the tail AFTER the last
    ``järgmises sõnastuses:`` marker and asks whether that quote has
    locally closed:

      * No marker found → fall back to balanced quote count. If opens
        exceed closes, treat as still-open (conservative). Otherwise safe.
      * Marker found but tail doesn't start with an open-quote char → the
        marker doesn't open a quoted payload in this block → safe to split.
      * Marker found, tail starts with an opener AND that opener's
        *matching* closer appears later in the tail (after the opening
        delimiter) → the marker's payload has closed at
        some point in the tail; the rest of the tail is non-quoted content
        → safe to split. Pre-fix only considered the tail *end* as the
        close site, which dropped legitimate mid-tail closes and absorbed
        legitimate wrapper sections (corpus witness: ``128062014035``
        §2-§4 against ``Kinnipidamiskeskuse sisekorraeeskirja
        kehtestamine`` produced ``ops=0`` pre-fix).
      * Marker found, tail starts with an opener AND that opener's
        matching closer never appears after it → the marker's payload is
        still open across the block boundary (the close sits in a later
        ``§ N`` body) → split is unsafe.

    Quote character sets (EE source is irregular; a closer is searched for
    only PAST the opening delimiter so an opener can never close itself):

      * openers: ``„`` (``\\u201e`` low-9), ``“`` (``\\u201c`` left-double),
        ``«`` (``\\u00ab`` guillemet), ASCII ``\\u0022``, ``ˮ`` (``\\u02ee``
        modifier).
      * closers: ``”`` (``\\u201d`` close-9), ``“`` (``\\u201c`` left-double
        — EE also uses it as a CLOSE, e.g. ``„...“``), ``»`` (``\\u00bb``
        guillemet close), ASCII ``\\u0022``, ``ˮ`` (``\\u02ee``).
      * The symmetric quotes (ASCII ``\\u0022`` and ``ˮ``) close with the
        SAME character as they open. An earlier docstring claimed ASCII
        ``\\u0022`` was *not* counted, but it was present in both the open
        set and the close regex and matched *itself* at index 0, so an
        unclosed ASCII-quoted (or ``“``/``ˮ``-opened) payload looked
        closed. Searching ``tail[1:]`` for a closer fixes that while
        keeping the irregular ``„...“`` close working.

    Pre-balanced-count this function used a "tail-ends-with-close-quote"
    heuristic that broke ``128062014035``. Post-balanced-count this
    function used a global "open_count > close_count" check that broke
    ``123122021012``. This implementation combines the marker-local close
    check (handles ``128062014035`` mid-tail close) with the balanced
    count as a fallback for non-marker blocks (handles ``123122021012``
    quoting with no nearby marker).
    """
    marker_matches = list(_EE_PAYLOAD_QUOTE_INTRO_RE.finditer(text))
    if marker_matches:
        tail = text[marker_matches[-1].end():].lstrip()
        # A payload is "still open" iff the tail begins with an opener whose
        # closer never appears AFTER the opening delimiter. The bug being
        # fixed: three chars (\u201c left-double, ASCII \u0022, \u02ee
        # modifier) sat in BOTH the open set and the close set, so for a
        # payload opening with one of them the close-search matched the
        # OPENING char itself and reported "closed" -> the wrapper-splitter
        # absorbed a later ``\u00a7 N`` body and dropped its ops. The fix is
        # to search for a closer only in tail[1:], i.e. PAST the opening
        # delimiter, so an opener can never close itself.
        #
        # Openers (EE source): \u201e low-9, \u201c left-double, \u00ab
        # guillemet, ASCII \u0022, \u02ee modifier.
        # Closers (EE source): \u201d close-9, \u201c left-double (EE also
        # uses it as a CLOSE, e.g. ``\u201e...\u201c``), \u00bb guillemet,
        # ASCII \u0022, \u02ee modifier. The asymmetric pairs are
        # \u201e/\u201c -> \u201d|\u201c and \u00ab -> \u00bb; the symmetric
        # quotes (ASCII \u0022, \u02ee) close with the same character, which
        # is exactly why the close-search must skip index 0.
        open_quote_chars = ("\u201e", "\u0022", "\u201c", "\u00ab", "\u02ee")
        if tail.startswith(open_quote_chars):
            if account_nested:
                return _quoted_span_end(tail, 0, tail[0], _EE_WORDING_QUOTE_CLOSERS[tail[0]]) is None
            return not bool(
                re.search(r"[\u201c\u201d\u0022\u00bb\u02ee]", tail[1:])
            )
        return False
    open_quote = text.count("\u201e") + text.count("\u00ab")
    close_quote = text.count("\u201d") + text.count("\u201c") + text.count("\u00bb")
    return open_quote > close_quote


def _item_has_embedded_open_quote_payload_section_header(item_text: str) -> bool:
    marker_matches = list(re.finditer(
        r"(?:järgmises\s+sõnastuses|järgnevas\s+sõnastuses|järgmiselt)\s*:\s*",
        item_text,
        re.IGNORECASE | re.DOTALL,
    ))
    if not marker_matches:
        return False
    tail = item_text[marker_matches[-1].end():].lstrip()
    if not tail.startswith(("„", '"', "“", "«", "ˮ")):
        return False
    return bool(re.search(r"§\s*\d+\s*\.\s+", tail))


def collect_embedded_target_sections(
    *,
    html_blocks: Iterable[str],
    target_title: str,
) -> list[str]:
    """Collect embedded HTML sections that target the requested statute."""
    embedded_target_sections: list[str] = []
    if not target_title:
        return embedded_target_sections
    for html_block in html_blocks:
        split_sections = split_embedded_act_sections(html_block)
        if len(split_sections) == 1:
            full_item_count = len(parse_html_op_items(html_block))
            split_item_count = len(parse_html_op_items(split_sections[0]))
            first_para_m = re.match(r"\s*(<p\b[^>]*>.*?</p>)", html_block, re.DOTALL | re.IGNORECASE)
            first_para_plain = plain_html_text(first_para_m.group(1) if first_para_m else html_block)
            first_para_fragment = extract_intro_statute_fragment(first_para_plain.lstrip('„"« '))
            block_matches_target = bool(
                first_para_fragment and title_matches_para(target_title, first_para_fragment)
            )
            if full_item_count > split_item_count and block_matches_target:
                split_sections = [html_block]
        if not split_sections:
            split_sections = split_embedded_paragraph_headers(html_block)
        if not split_sections:
            continue
        for section_html in split_sections:
            first_para_m = re.match(r"\s*(<p\b[^>]*>.*?</p>)", section_html, re.DOTALL | re.IGNORECASE)
            header_plain = plain_html_text(first_para_m.group(1) if first_para_m else section_html)
            header_fragment = extract_intro_statute_fragment(header_plain.lstrip('„"« '))
            is_paragraph_header = bool(re.match(r"^§\s*\d+\.\s+", header_plain))
            if (
                (is_paragraph_header and strict_title_match_para(target_title, header_plain))
                or (
                    header_fragment
                    and _looks_like_embedded_act_section_intro(header_plain)
                    and title_matches_para(target_title, header_fragment)
                )
            ):
                embedded_target_sections.append(section_html)
    if embedded_target_sections and all(
        plain_html_text(section_html).lstrip().startswith(("„", '"', "«"))
        and not parse_html_op_items(section_html)
        and (
            "§" not in plain_html_text(section_html)
            or any(
                kw in plain_html_text(section_html).lower()
                for kw in ("asendatakse", "muudetakse", "täiendatakse", "tunnistatakse", "jäetakse välja", "lisatakse")
            )
        )
        for section_html in embedded_target_sections
    ):
        return []
    return embedded_target_sections


def filter_direct_target_clause_op_texts(
    *,
    op_texts: Sequence[str],
    target_title: str,
    para_title: str,
    has_direct_target_clause: bool,
    embedded_target_sections: Sequence[str],
    first_tava: str,
) -> list[str]:
    """Keep only op texts that still belong to the requested direct-target statute."""
    if not (
        target_title
        and has_direct_target_clause
        and not embedded_target_sections
        and not matches_target_statute_header(target_title, para_title)
    ):
        return list(op_texts)

    stat_fragment = extract_intro_statute_fragment(first_tava)
    if stat_fragment and title_matches_para(target_title, stat_fragment):
        return list(op_texts)

    filtered_op_texts: list[str] = []
    for op_text in op_texts:
        op_text_plain = re.sub(r"^\(?\d[\d\s_]*\)\s*", "", op_text).strip()
        plain_fragment = extract_intro_statute_fragment(op_text_plain)
        if (
            title_matches_para(target_title, op_text_plain)
            or direct_target_clause_matches_registry(fragment=plain_fragment, target_title=target_title)
        ):
            filtered_op_texts.append(op_text)
    return filtered_op_texts


def _strip_html_amendment_section_heading_wrapper(
    op_text: str,
    target_title: str,
    *,
    title_matcher: Callable[[str, str], bool],
) -> tuple[str, bool]:
    """Remove a top-level amendment-act section title before the real target clause."""
    if not target_title:
        return op_text, False
    match = re.match(
        r"^§\s*\d[\d\s_]*\.\s+"
        r"(?P<header>.{0,500}?\b(?:muutmine|täiendamine|kehtetuks\s+tunnistamine)\b)"
        r"(?:\s|\x01)+"
        r"(?P<body>.+)$",
        op_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if match is None:
        return op_text, False
    body = match.group("body").strip()
    if not body:
        return op_text, False
    fragment = extract_intro_statute_fragment(body)
    if (
        direct_target_clause_matches_registry(fragment=fragment, target_title=target_title)
        or title_matcher(target_title, body)
        or (fragment and title_matcher(target_title, fragment))
    ):
        return body, True
    return op_text, False


def new_format_lower_op_texts(
    *,
    op_texts: Sequence[str],
    source: OperationSource,
    target_title: str,
    base_act_name: str,
    amendment_section_label: str,
    seq_start: int,
    title_matcher: Callable[[str, str], bool] = title_matches_para,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
    extract_ops: Callable[[str, OperationSource, int], list[LegalOperation]],
    has_section_ref: Callable[[str], bool],
    section_from_ops: Callable[[list[LegalOperation]], str | None],
    normalize_act_id: Callable[[str], str],
    adjudications_out: list[CompileAdjudication] | None = None,
) -> tuple[list[LegalOperation], int]:
    """Lower new-format op texts with carried section context and cross-statute guard."""
    lowered: list[LegalOperation] = []
    global_seq = seq_start
    last_section: str | None = None

    for op_text in op_texts:
        rule_tags: list[str] = []
        while op_text.startswith(_OP_TEXT_RULE_PREFIX):
            end = op_text.find(_OP_TEXT_RULE_SUFFIX)
            if end < 0:
                break
            rule_id = op_text[len(_OP_TEXT_RULE_PREFIX):end]
            if rule_id:
                rule_tags.append(rule_id)
            op_text = op_text[end + len(_OP_TEXT_RULE_SUFFIX):]
        original_op_text = op_text
        if _EE_HTML_FILE_PAYLOAD_RULE in rule_tags:
            residual = _ee_parse_residual_op(
                op_text, source, global_seq, rule_id=_EE_HTML_FILE_PAYLOAD_RULE,
                parser_action="html_file_payload", unconsumed=op_text,
            )
            provenance = [*residual.provenance_tags, *(
                tag for tag in rule_tags if tag != _EE_HTML_FILE_PAYLOAD_RULE
            )]
            if amendment_section_label:
                provenance.append(f"old_format_amendment_section:{amendment_section_label}")
            if base_act_name:
                provenance.append(f"base_act: {base_act_name}")
            lowered.append(replace(residual, raw_text=op_text[:400], provenance_tags=tuple(provenance)))
            global_seq += 1
            last_section = None
            continue
        amendment_item_label = old_format_item_label(op_text)
        if target_title and _looks_like_legal_title_surface(target_title):
            target_guard_text = old_format_strip_item_label(op_text)
            m_stat_ref = re.match(
                r'^([A-ZÜÕÖÄ][^\n.]{2,120}?(?:seaduse|seadustiku|koodeksi|määruse))'
                r'[^\n]{0,10}?'
                r'(?:§\s*\d|paragrahvi?\s+\d)',
                target_guard_text,
            )
            if m_stat_ref:
                stat_fragment = m_stat_ref.group(1)
                if not stat_fragment.lower().startswith(("käesoleva ", "sama ")):
                    registry_record = lookup_act_identity(
                        akt_viide=source.statute_id,
                        title=target_title,
                        alias=stat_fragment,
                    )
                    if registry_record is not None and (
                        _registry_record_matches_all(registry_record, target_title, stat_fragment)
                    ):
                        pass
                    elif normalize_act_id(stat_fragment) == normalize_act_id(target_title):
                        pass
                    elif not title_matcher(target_title, stat_fragment):
                        _record_ee_parse_rejection(
                            adjudications_out,
                            kind="ee_parse_new_format_op_text_rejected",
                            message=(
                                "Estonia new-format op text was not parsed because its explicit "
                                "statute fragment did not match the requested target title."
                            ),
                            source_id=source.statute_id,
                            rule_id=_EE_NEW_FORMAT_OP_TEXT_TARGET_TITLE_MISMATCH_RULE,
                            reason="target_title_mismatch",
                            family="target_resolution_recovery",
                            target_title=target_title,
                            statute_fragment=stat_fragment,
                        )
                        continue

        effective = re.sub(r'^\(?\d[\d\s_]*\)\s*', '', op_text).strip()
        if _is_title_clause_non_body(original_op_text):
            if (_extract_quoted_content(original_op_text) or "").strip():
                lowered.append(
                    _statute_title_replace_op(
                        source=source,
                        source_text=original_op_text,
                        sequence=global_seq,
                    )
                )
            else:
                lowered.append(
                    _non_body_meta_op(
                        source=source,
                        source_text=original_op_text,
                        sequence=global_seq,
                        rule_id=_EE_TITLE_CLAUSE_UNRESOLVED_NON_BODY_RULE,
                    )
                )
            global_seq += 1
            continue
        if _is_preamble_clause_non_body(original_op_text):
            lowered.append(
                _non_body_meta_op(
                    source=source,
                    source_text=original_op_text,
                    sequence=global_seq,
                    rule_id=_EE_PREAMBLE_CLAUSE_NON_BODY_RULE,
                )
            )
            global_seq += 1
            continue
        if _is_out_of_body_appendix_or_note_clause(original_op_text):
            meta_op = _non_body_meta_op(
                source=source,
                source_text=original_op_text,
                sequence=global_seq,
                rule_id=_EE_OUT_OF_BODY_APPENDIX_CLAUSE_RULE,
            )
            if rule_tags:
                meta_op = replace(meta_op, provenance_tags=(*meta_op.provenance_tags, *rule_tags))
            lowered.append(meta_op)
            global_seq += 1
            continue
        effective, section_heading_stripped = _strip_html_amendment_section_heading_wrapper(
            effective,
            target_title,
            title_matcher=title_matcher,
        )
        if section_heading_stripped:
            rule_tags.append(_EE_HTML_AMENDMENT_SECTION_HEADING_WRAPPER_STRIPPED_RULE)
        direct_prefix_stripped = False
        effective, direct_prefix_stripped = strip_direct_target_title_prefix(
            effective,
            target_title,
            title_matcher=title_matcher,
            repeal_work_heading=source.title,
        )
        if last_section and not has_section_ref(original_op_text) and _is_relative_section_instruction(effective):
            last_sect_raw = last_section.replace("_", " ")
            effective = f"paragrahvi {last_sect_raw} {old_format_strip_item_label(effective)}"
        ops = extract_ops(effective, source, global_seq)
        sect = section_from_ops(ops)
        if sect or _incomplete_repeal_invalidates_section_carry(ops):
            last_section = sect
        tagged_ops: list[LegalOperation] = []
        for op in ops:
            tags = list(op.provenance_tags)
            if amendment_section_label:
                tags.append(f"old_format_amendment_section:{amendment_section_label}")
            if amendment_item_label:
                tags.append(f"old_format_amendment_item:{amendment_item_label}")
            if base_act_name:
                tags.append(f"base_act: {base_act_name}")
            tags.extend(rule_tags)
            witness_rule_id = op.witness_rule_id
            if direct_prefix_stripped:
                tags.append(_EE_DIRECT_TARGET_PREFIX_STRIP_RULE)
                if op.action is not StructuralAction.META:
                    witness_rule_id = _EE_DIRECT_TARGET_PREFIX_STRIP_RULE
            if rule_tags and op.action is not StructuralAction.META and witness_rule_id is None:
                witness_rule_id = rule_tags[0]
            tagged_ops.append(
                replace(
                    op,
                    provenance_tags=tuple(tags),
                    witness_rule_id=witness_rule_id,
                )
            )
        ops = tagged_ops
        lowered.extend(ops)
        global_seq += len(ops)

    return lowered, global_seq


def new_format_collect_all_ops(
    *,
    root: XmlElement,
    ns_str: str,
    source_id: str,
    target_title: str,
    seq_start: int,
    prepare_new_format_gate_flags: Callable[..., NewFormatGateFlags],
    prepare_new_format_paragraph_context: Callable[..., NewFormatParagraphContext],
    should_admit_new_format_paragraph: Callable[..., bool],
    new_format_collect_op_texts: Callable[..., list[str]],
    filter_direct_target_clause_op_texts: Callable[..., list[str]],
    new_format_lower_op_texts: Callable[..., tuple[list[LegalOperation], int]],
    first_tavatekst_text: Callable[[XmlElement, str], str],
    text_finder: Callable[[XmlElement | None], str],
    find_child: Callable[[XmlElement, str, str], XmlElement | None],
    is_omnibus_amendment: Callable[[XmlElement, str, str], bool],
    para_contains_direct_target_clause: Callable[[XmlElement, str, str], bool],
    collect_embedded_target_sections: Callable[..., list[str]],
    normalize_act_id: Callable[[str], str],
    title_matcher: Callable[[str, str], bool],
    lookup_act_identity: Callable[..., object | None],
    extract_ops: Callable[[str, OperationSource, int], list[LegalOperation]],
    has_section_ref: Callable[[str], bool],
    section_from_ops: Callable[[list[LegalOperation]], str | None],
    adjudications_out: list[CompileAdjudication] | None = None,
) -> tuple[list[LegalOperation], int]:
    """Collect all lowered ops for a new-format amendment act."""
    all_ops: list[LegalOperation] = []
    global_seq = seq_start

    gate_flags = prepare_new_format_gate_flags(
        root=root,
        ns_str=ns_str,
        target_title=target_title,
        first_tavatekst_text=first_tavatekst_text,
        text_finder=text_finder,
        find_child=find_child,
        is_omnibus_amendment=is_omnibus_amendment,
    )

    for para in root.iter(_ns(ns_str, "paragrahv")):
        context = prepare_new_format_paragraph_context(
            para=para,
            ns_str=ns_str,
            source_id=source_id,
            target_title=target_title,
            text_finder=text_finder,
            find_child=find_child,
            first_tavatekst_text=first_tavatekst_text,
            para_contains_direct_target_clause=para_contains_direct_target_clause,
            collect_embedded_target_sections=collect_embedded_target_sections,
            normalize_act_id=normalize_act_id,
        )
        if not should_admit_new_format_paragraph(
            target_title=target_title,
            context=context,
            gate_flags=gate_flags,
            source_id=source_id,
            lookup_act_identity=lookup_act_identity,
        ):
            continue

        op_texts = new_format_collect_op_texts(
            para=para,
            ns_str=ns_str,
            embedded_target_sections=context.embedded_target_sections,
        )
        op_texts = filter_direct_target_clause_op_texts(
            op_texts=op_texts,
            target_title=target_title,
            para_title=context.para_title,
            has_direct_target_clause=context.has_direct_target_clause,
            embedded_target_sections=context.embedded_target_sections,
            first_tava=context.first_tava,
        )
        ops, global_seq = new_format_lower_op_texts(
            op_texts=op_texts,
            source=context.source,
            target_title=target_title,
            base_act_name=context.base_act_name,
            amendment_section_label=context.para_label,
            seq_start=global_seq,
            title_matcher=title_matcher,
            lookup_act_identity=lookup_act_identity,
            extract_ops=extract_ops,
            has_section_ref=has_section_ref,
            section_from_ops=section_from_ops,
            normalize_act_id=normalize_act_id,
            adjudications_out=adjudications_out,
        )
        all_ops.extend(ops)

    return all_ops, global_seq


def should_admit_new_format_paragraph(
    *,
    target_title: str,
    context: NewFormatParagraphContext,
    gate_flags: NewFormatGateFlags,
    source_id: str,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
) -> bool:
    """Return True when a new-format amendment paragraph should be parsed for the target statute."""
    para_title = context.para_title
    first_tava = context.first_tava
    has_direct_target_clause = context.has_direct_target_clause
    embedded_target_sections = context.embedded_target_sections
    has_dedicated = gate_flags.has_dedicated
    is_omnibus = gate_flags.is_omnibus
    dedicated_kws = gate_flags.dedicated_kws
    if any(kw in para_title.lower() for kw in ("jõustumise", "jõustumine", "rakendussätted")):
        return False
    if target_title and first_tava and not numeric_measure_markers_compatible(target_title, first_tava):
        return False

    if has_dedicated:
        if looks_like_self_referential_amendment_act_para(
            target_title,
            para_title,
            first_tava,
            lookup_act_identity=lookup_act_identity,
        ):
            return False
        pt_lower = para_title.lower()
        stat_fragment = extract_intro_statute_fragment(first_tava)
        registry_supports_target = registry_supports_target_statute(
            para_title=para_title,
            first_tava=first_tava,
            target_title=target_title,
            lookup_act_identity=lookup_act_identity,
        )
        is_dedicated = (
            registry_supports_target
            or (
                any(kw in pt_lower for kw in dedicated_kws)
                and matches_target_statute_header(target_title, para_title)
            )
            or (bool(stat_fragment) and title_matches_para(target_title, stat_fragment))
        )
        if not is_dedicated and not has_direct_target_clause:
            return False

    if target_title and para_title and not embedded_target_sections:
        if looks_like_self_referential_amendment_act_para(
            target_title,
            para_title,
            first_tava,
            lookup_act_identity=lookup_act_identity,
        ):
            return False
        pt_lower = para_title.lower()
        stat_fragment = extract_intro_statute_fragment(first_tava)
        registry_supports_target = registry_supports_target_statute(
            para_title=para_title,
            first_tava=first_tava,
            target_title=target_title,
            lookup_act_identity=lookup_act_identity,
        )
        is_statute_specific = (
            registry_supports_target
            or (
                any(kw in pt_lower for kw in dedicated_kws)
                and matches_target_statute_header(target_title, para_title)
            )
            or (bool(stat_fragment) and title_matches_para(target_title, stat_fragment))
        )
        if is_omnibus and not is_statute_specific and not has_direct_target_clause:
            return False
    elif target_title and not para_title and is_omnibus and not embedded_target_sections:
        stat_fragment = extract_intro_statute_fragment(first_tava)
        if not intro_fragment_matches_target(
            target_title=target_title,
            stat_fragment=stat_fragment,
            lookup_act_identity=lookup_act_identity,
        ) and stat_fragment:
            return False
    elif target_title and not para_title and not embedded_target_sections:
        stat_fragment = extract_intro_statute_fragment(first_tava)
        if not intro_fragment_matches_target(
            target_title=target_title,
            stat_fragment=stat_fragment,
            source_id=source_id,
            lookup_act_identity=lookup_act_identity,
        ) and stat_fragment:
            return False

    return True


def _new_format_file_item_texts(
    sources: Sequence[XmlElement], ns_str: str, embedded_target_sections: Sequence[str],
) -> list[str] | None:
    """Read numbered HTML as one source frame where RT split it around an embedded file."""
    file_tag = _ns(ns_str, "fail")
    html_tag = _ns(ns_str, "HTMLKonteiner")
    if not any(child.tag == file_tag for source in sources for child in source):
        return None
    if not any(child.tag == html_tag and child.text for source in sources for child in source):
        return None

    def withheld(text: str, *, item_label: str | None = None) -> str:
        witness = text.replace(_EE_HTML_FILE_BOUNDARY, "[fail]")
        if item_label:
            witness = _with_op_text_rule(witness, f"old_format_amendment_item:{item_label}")
        return _with_op_text_rule(witness, _EE_HTML_FILE_PAYLOAD_RULE)

    fragments: list[str] = []
    unknown_source = bool(embedded_target_sections)
    for source in sources:
        for child in source:
            if child.tag == html_tag:
                fragments.append(child.text or "")
            elif child.tag == file_tag:
                fragments.append(_EE_HTML_FILE_BOUNDARY)
            else:
                text = " ".join("".join(child.itertext()).split())
                if text:
                    unknown_source |= bool(fragments) or not (
                        text.endswith(" tehakse järgmised muudatused:")
                        and ee_single_work_fragment(text)
                    )
                    fragments.append(html_lib.escape(text))

    if unknown_source:
        return [withheld(plain_html_text("\n".join(fragments)))]

    # Join before splitting, so a leading (N) in a resumed HTML fragment remains
    # attached to the item carrying the formula. The file itself is unsupported.
    split = split_html_op_items("\n".join(fragments), require_marked_start=True)
    followers: dict[int | None, list[str]] = {}
    for block in split.discarded:
        followers.setdefault(block.after_item, []).append(block.text)
    leading = " ".join(followers.get(None, ()))
    items = [
        " ".join((item, *followers.get(index, ())))
        for index, item in enumerate(split.items)
    ]
    if not items or (leading and not (
        leading.endswith(" tehakse järgmised muudatused:") and ee_single_work_fragment(leading)
    )):
        # There is no established item frame for the whole source prefix.
        return [withheld(" ".join((leading, *items)).strip())]

    starts = [0]
    for item in items:
        starts.append(starts[-1] + len(item) + 1)
    surface = " ".join(items)
    resolved: list[str] = []
    index = 0
    while index < len(items):
        item = items[index]
        if _EE_HTML_FILE_BOUNDARY not in item and not _has_unclosed_payload_quote_after_formula(item):
            resolved.append(item)
            index += 1
            continue
        before_file, _, _ = item.partition(_EE_HTML_FILE_BOUNDARY)
        formula = next(reversed(list(_EE_PAYLOAD_QUOTE_INTRO_RE.finditer(before_file))), None)
        if formula is not None and formula.end() < len(before_file):
            start = starts[index] + formula.end()
            opener = surface[start]
            closers = _EE_WORDING_QUOTE_CLOSERS.get(opener)
            end = _quoted_span_end(surface, start, opener, closers) if closers else None
            if end is not None:
                next_index = bisect_left(starts, end)
                end_of_item = starts[next_index] - 1
                if _EE_HTML_FILE_QUOTE_TAIL_RE.fullmatch(surface, end, end_of_item):
                    resolved.append(withheld(
                        surface[starts[index]:end_of_item], item_label=old_format_item_label(item),
                    ))
                    index = next_index
                    continue
        # A marked item still inside an unclosed quote cannot start a sibling.
        resolved.append(withheld(" ".join(items[index:])))
        break
    return resolved


def new_format_collect_op_texts(
    *,
    para: XmlElement,
    ns_str: str,
    embedded_target_sections: Sequence[str],
    allow_plain_paragraph_items: bool = False,
) -> list[str]:
    """Assemble new-format amendment instruction texts before lowering."""
    sources = tuple(para.iter(_ns(ns_str, "sisuTekst")))
    file_items = _new_format_file_item_texts(sources, ns_str, embedded_target_sections)
    if file_items is not None:
        return file_items
    op_texts: list[str] = []
    html_blocks: list[str] = []

    def _b_sentinel_fallback(m: re.Match[str]) -> str:
        inner = m.group(1)
        inner_plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner)).strip()
        inner_plain = html_lib.unescape(inner_plain)
        if "§" in inner_plain:
            return inner_plain + "\x01"
        return inner

    def _strip_html(html_block: str) -> str:
        text = re.sub(r"<b>(.*?)</b>", _b_sentinel_fallback, html_block, flags=re.DOTALL)
        text = re.sub(r"<[^>]+>", " ", text)
        text = html_lib.unescape(text)
        text = text.replace("\xa0", " ")
        return re.sub(r"\s+", " ", text).strip()

    op_kws = (
        "paragrahvi", "paragrahvist", "lõiget", "lõikest", "lõikes",
        "muudetakse", "täiendatakse", "tunnistatakse", "sõnastatakse",
        "asendatakse", "jäetakse välja", "lisatakse",
        "§-ga", "§-dega",
    )

    for item in para.iter(_ns(ns_str, "alampunkt")):
        item_parts: list[str] = []
        for st in item.findall(_ns(ns_str, "sisuTekst")):
            for t in st.findall(_ns(ns_str, "tavatekst")):
                txt = " ".join(str(_t) for _t in t.itertext()).replace("\xa0", " ")
                txt = re.sub(r"\s+", " ", txt).strip()
                if txt:
                    item_parts.append(txt)
        item_text = " ".join(item_parts).strip()
        if item_text and (
            any(kw in item_text.lower() for kw in op_kws)
            or re.search(r"§\s*\d", item_text)
        ):
            op_texts.append(item_text)

    def _is_target_act_routing_intro(intro: str) -> bool:
        """True for an act-level amendment header, not an executable wrapper."""
        if not intro:
            return False
        plain = re.sub(r"\s+", " ", intro).strip()
        if not re.search(r"[„\"“][^„”“\"]+[”“\"]", plain):
            return False
        if not re.search(
            r"\b(?:seadus|seaduse|seaduses|seadust|määrus|määruse|määruses|määrust)\b",
            plain,
            re.IGNORECASE,
        ):
            return False
        return bool(
            re.search(
                r"\b(?:muudetakse|tehakse)\s+(?:järgmiselt|järgmised\s+muudatused)\s*:?\s*$",
                plain,
                re.IGNORECASE,
            )
        )

    def _html_wrapper_instruction(html_block: str) -> str:
        m = re.split(
            r"(?=<[pb][^>]*>\s*<(?:b|strong)>\(?\d+\)\s*[^<]*</(?:b|strong)>|<(?:b|strong)>\(?\d+\)\s*[^<]*</(?:b|strong)>)",
            html_block,
            maxsplit=1,
            flags=re.IGNORECASE,
        )
        if len(m) < 2:
            return ""
        intro = _strip_html(m[0])
        intro = re.sub(
            r"^§\s*\d+\.\s+[^§]{0,200}?\b(?:muutmine|kehtetuks tunnistamine|täiendamine)\b\s*",
            "",
            intro,
            flags=re.IGNORECASE,
        ).strip()
        if not intro:
            return ""
        if not (
            any(kw in intro.lower() for kw in op_kws)
            or re.search(r"§(?:-[a-zõäöüšž]+)?\s*\d", intro, re.IGNORECASE)
        ):
            return ""
        return intro

    tava_instructions: list[str] = []
    for st in sources:
        st_html: list[str] = []
        for hk in st.findall(_ns(ns_str, "HTMLKonteiner")):
            raw_html = hk.text or ""
            html_sections = embedded_target_sections or [raw_html]
            for html in html_sections:
                st_html.append(html)
                html_blocks.append(html)
                html_has_open_quote_section_header = _has_embedded_open_quote_payload_section_header(html)
                html_has_embedded_target_header = bool(
                    embedded_target_sections
                    and re.search(
                        r"\btehakse\s+(?:järgmised\s+)?muudatused\b",
                        plain_html_text(html),
                        re.IGNORECASE,
                    )
                )
                item_texts = parse_html_op_items(
                    html,
                    allow_plain_paragraph_items=allow_plain_paragraph_items,
                )
                wrapper_instruction = _html_wrapper_instruction(html)
                if item_texts and wrapper_instruction:
                    for item_text in item_texts:
                        if _is_target_act_routing_intro(wrapper_instruction) and (
                            old_format_has_section_ref(item_text)
                            or _is_out_of_body_appendix_or_note_clause(item_text)
                        ):
                            combined = _with_op_text_rule(item_text, _EE_NEW_FORMAT_TARGET_ACT_HEADER_NOT_WRAPPER_RULE)
                        else:
                            combined = f"{wrapper_instruction} {item_text}".strip()
                        if (
                            html_has_open_quote_section_header
                            and _item_has_embedded_open_quote_payload_section_header(combined)
                        ):
                            combined = _with_op_text_rule(
                                combined,
                                _EE_EMBEDDED_OPEN_QUOTE_SECTION_HEADER_RULE,
                            )
                        if combined not in op_texts:
                            op_texts.append(combined)
                else:
                    for item_text in item_texts:
                        if html_has_embedded_target_header:
                            item_text = _with_op_text_rule(
                                _with_op_text_rule(
                                    item_text,
                                    _EE_NESTED_DIRECT_TARGET_LAW_CLAUSE_RULE,
                                ),
                                _EE_NESTED_DIRECT_TARGET_HEADER_CARRY_RULE,
                            )
                        if (
                            html_has_open_quote_section_header
                            and _item_has_embedded_open_quote_payload_section_header(item_text)
                        ):
                            item_text = _with_op_text_rule(
                                item_text,
                                _EE_EMBEDDED_OPEN_QUOTE_SECTION_HEADER_RULE,
                            )
                        op_texts.append(item_text)

        st_tava: list[str] = []
        for t in st.findall(_ns(ns_str, "tavatekst")):
            txt = " ".join(str(_t) for _t in t.itertext()).replace("\xa0", " ")
            txt = re.sub(r"\s+", " ", txt).strip()
            if txt:
                st_tava.append(txt)

        if st_tava and not st_html:
            tava_text = " ".join(st_tava)
            if any(kw in tava_text.lower() for kw in op_kws) or re.search(r"§\s*\d", tava_text):
                split_tava = split_plaintext_numbered_op_texts(tava_text)
                if split_tava:
                    op_texts.extend(split_tava)
                else:
                    tava_instructions = [tava_text]
        elif st_html and not st_tava and tava_instructions:
            for html_block in st_html:
                content_plain = _strip_html(html_block)
                is_quoted_payload = bool(
                    content_plain and content_plain[0] in ('"', "\u201e", "\u00ab", "\u201c")
                )
                if (
                    content_plain
                    and (is_quoted_payload or not any(kw in content_plain.lower() for kw in op_kws))
                    and not parse_html_op_items(
                        html_block,
                        allow_plain_paragraph_items=allow_plain_paragraph_items,
                    )
                ):
                    for instr in tava_instructions:
                        combined = f"{instr} {content_plain}"
                        if combined not in op_texts:
                            op_texts.append(combined)

    if not op_texts and html_blocks:
        for html_block in html_blocks:
            text = _strip_html(html_block)
            if text and (text[0] in ('"', "\u201e", "\u00ab", "\u201c") or text.startswith("(")):
                continue
            if text and any(kw in text.lower() for kw in op_kws):
                op_texts.append(text)

    if not op_texts:
        text_parts: list[str] = []
        for st in para.iter(_ns(ns_str, "sisuTekst")):
            for t in st.findall(_ns(ns_str, "tavatekst")):
                txt = " ".join(str(_t) for _t in t.itertext()).replace("\xa0", " ")
                txt = re.sub(r"\s+", " ", txt).strip()
                if txt:
                    text_parts.append(txt)
        full_text = " ".join(text_parts)
        if full_text and (
            any(
                kw in full_text.lower()
                for kw in (
                    "paragrahvi", "paragrahvist", "lõiget", "lõikest", "lõikes",
                    "muudetakse", "täiendatakse", "tunnistatakse",
                    "asendatakse", "jäetakse välja", "lisatakse",
                )
            )
            or re.search(r"§\s*\d", full_text)
        ):
            split_full_text = split_plaintext_numbered_op_texts(full_text)
            if split_full_text:
                op_texts.extend(split_full_text)
            else:
                op_texts.append(full_text)

    if not op_texts and tava_instructions:
        op_texts.extend(tava_instructions)

    return op_texts


def prepare_new_format_paragraph_context(
    *,
    para: XmlElement,
    ns_str: str,
    source_id: str,
    target_title: str,
    text_finder: Callable[[XmlElement | None], str],
    find_child: Callable[[XmlElement, str, str], XmlElement | None],
    first_tavatekst_text: Callable[[XmlElement, str], str],
    para_contains_direct_target_clause: Callable[[XmlElement, str, str], bool],
    collect_embedded_target_sections: Callable[..., list[str]],
    normalize_act_id: Callable[[str], str],
) -> NewFormatParagraphContext:
    """Collect the per-paragraph context needed before new-format lowering."""
    para_label = text_finder(find_child(para, ns_str, "paragrahvNr")) or ""
    para_title = text_finder(find_child(para, ns_str, "paragrahvPealkiri")) or ""
    first_tava = first_tavatekst_text(para, ns_str)
    if not first_tava:
        for st in para.iter(_ns(ns_str, "sisuTekst")):
            for hk in st.findall(_ns(ns_str, "HTMLKonteiner")):
                html_text = plain_html_text(hk.text or "")
                if html_text:
                    first_tava = html_text
                    break
            if first_tava:
                break
    has_direct_target_clause = (
        para_contains_direct_target_clause(para, ns_str, target_title)
        if target_title
        else False
    )
    embedded_target_sections = collect_embedded_target_sections(
        html_blocks=[
            hk.text or ""
            for st in para.iter(_ns(ns_str, "sisuTekst"))
            for hk in st.findall(_ns(ns_str, "HTMLKonteiner"))
        ],
        target_title=target_title,
    )
    base_act_name = normalize_act_id(para_title)
    source = OperationSource(statute_id=source_id, title=para_title, raw_text=para_title)
    return NewFormatParagraphContext(
        para_label=_normalize_num(para_label) if para_label else "",
        para_title=para_title,
        first_tava=first_tava,
        has_direct_target_clause=has_direct_target_clause,
        embedded_target_sections=tuple(embedded_target_sections),
        base_act_name=base_act_name,
        source=source,
    )


def old_format_section_matches_target(
    target: str,
    header: str,
    *,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
) -> bool:
    """Return True when an old-format section header names the same statute.

    Morphology decides the match. An act-identity registry hit does not.
    """
    del lookup_act_identity
    if not target or not header:
        return False
    if not _title_numeric_measure_markers_compatible(target, header):
        return False

    def _normalize_word(word: str) -> str:
        replacements = (
            ("seaduses", "seadus"),
            ("seaduse", "seadus"),
            ("seadust", "seadus"),
            ("seadustikus", "seadustik"),
            ("seadustiku", "seadustik"),
            ("seadustikku", "seadustik"),
            ("koodeksi", "koodeks"),
            ("koodeksit", "koodeks"),
            ("määruses", "määrus"),
            ("määruse", "määrus"),
            ("määrust", "määrus"),
        )
        for suffix, repl in replacements:
            if word.endswith(suffix):
                return word[: -len(suffix)] + repl
        return word

    skip = {"seadus", "seadustik", "koodeks", "määrus", "ja", "ning", "või", "nende"}
    target_words = [
        _normalize_word(w)
        for w in re.split(r"\W+", target.lower())
        if _normalize_word(w) and len(_normalize_word(w)) > 3 and _normalize_word(w) not in skip
    ]
    header_words = {
        _normalize_word(w)
        for w in re.split(r"\W+", header.lower())
        if _normalize_word(w)
    }
    return bool(target_words) and all(w in header_words for w in target_words)


def old_format_is_section_header_text(header_text: str) -> bool:
    """Return True when normalized old-format header text looks like an act section header."""
    if not header_text:
        return False
    return bool(
        re.search(r"§\s*\d", header_text)
        or re.match(r"^[IVXLCDM]+\.", header_text, re.IGNORECASE)
    )


def old_format_section_targets_title(
    *,
    header_text: str,
    target_title: str,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
) -> bool:
    """Return True when an old-format section header targets the requested statute."""
    if not target_title:
        return True
    return old_format_section_matches_target(
        target_title,
        header_text,
        lookup_act_identity=lookup_act_identity,
    )


def strip_old_format_html_text(html_block: str) -> str:
    """Strip old-format amendment HTML to plain text while preserving bold section sentinels."""

    def _b_sentinel_fallback(m: re.Match[str]) -> str:
        inner = m.group(1)
        inner_plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner)).strip()
        if "§" in inner_plain:
            return inner_plain + "\x01"
        return inner

    text = re.sub(r"<b>(.*?)</b>", _b_sentinel_fallback, html_block, flags=re.DOTALL)
    text = re.sub(r"<strong>(.*?)</strong>", _b_sentinel_fallback, text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    text = text.replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def split_old_format_paragraph_sections(html: str) -> list[str]:
    """Split old-format HTML into statute sections using paragraph headers."""
    paras = re.findall(r"<p\b[^>]*>.*?</p>", html, flags=re.DOTALL | re.IGNORECASE)
    if not paras:
        return []

    act_markers = (
        "seadus",
        "seaduse",
        "seaduses",
        "seadust",
        "seadustik",
        "seadustiku",
        "seadustikus",
        "koodeks",
        "koodeksi",
        "määrus",
        "määruse",
        "määruses",
        "määrust",
    )
    header_pat = compile_classifier_regex(
        r"^(?:§\s*\d+\.?|[IVXLCDM]+\.)\s+",
        re.IGNORECASE,
        classifier_id="estonia.target_resolution.split_old_format_paragraph_sections.header_pat",
        enable_prefilter=True,
    )

    sections_out: list[str] = []
    current: list[str] = []
    saw_header = False

    def _current_has_unclosed_payload_quote() -> bool:
        text = "\n".join(strip_old_format_html_text(para) for para in current)
        return _has_unclosed_payload_quote_after_formula(text)

    for para in paras:
        plain = strip_old_format_html_text(para)
        starts_section = bool(header_pat.match(plain)) and any(
            marker in plain[:220].lower() for marker in act_markers
        )
        if starts_section and not _current_has_unclosed_payload_quote():
            if current:
                sections_out.append("\n".join(current))
            current = [para]
            saw_header = True
            continue
        if current:
            current.append(para)

    if current:
        sections_out.append("\n".join(current))

    return sections_out if saw_header and len(sections_out) > 1 else []


def split_old_format_wrapper_blocks(section_html: str) -> list[str]:
    """Split a target old-format act section by nested §-wrapper paragraphs."""
    if dotted_blocks := _split_old_format_dotted_item_blocks(section_html):
        return dotted_blocks
    paras = re.findall(r"<p\b[^>]*>.*?</p>", section_html, flags=re.DOTALL | re.IGNORECASE)
    if not paras:
        return []

    wrapper_pat = compile_classifier_regex(
        r"^§\s{0,5}\d{1,5}\s{0,5}\.",
        re.IGNORECASE,
        classifier_id="estonia.target_resolution.split_old_format_wrapper_blocks.wrapper_pat",
        enable_prefilter=True,
    )

    def _current_has_unclosed_payload_quote(explicit_section: str | None) -> bool:
        preceding_paragraphs = current or (prefix if explicit_section is not None else ())
        text = "\n".join(strip_old_format_html_text(para) for para in preceding_paragraphs)
        return _has_unclosed_payload_quote_after_formula(text)

    blocks: list[str] = []
    current: list[str] = []
    prefix: list[str] = []
    saw_section_block = False

    for para in paras:
        plain = strip_old_format_html_text(para)
        explicit_section = _old_format_explicit_section_block(plain)
        if (wrapper_pat.match(plain) or explicit_section) and not _current_has_unclosed_payload_quote(explicit_section):
            if current:
                blocks.append("\n".join(current))
            current = [para]
            saw_section_block |= explicit_section is not None
            continue
        if current:
            current.append(para)
        else:
            prefix.append(para)

    if current:
        blocks.append("\n".join(current))
    if saw_section_block and prefix:
        blocks.insert(0, "\n".join(prefix))
    return blocks if saw_section_block or len(blocks) > 1 else []


def split_old_format_top_level_parenthesized_blocks(content_html: str) -> list[str]:
    """Split wrapper content at later top-level `(N)` markers while keeping inner items grouped."""
    paras = re.findall(r"<p\b[^>]*>.*?</p>", content_html, flags=re.DOTALL | re.IGNORECASE)
    if not paras:
        return []

    top_pat_html = compile_classifier_regex(
        r"^\s*<p\b[^>]*>\s*<(?:b|strong)>\s*\(\d+\)\s*</(?:b|strong)>",
        re.IGNORECASE,
        classifier_id="estonia.target_resolution.split_old_format_top_level_parenthesized_blocks.top_pat_html",
        enable_prefilter=True,
    )
    blocks: list[str] = []
    current: list[str] = []
    saw_top = False

    for para in paras:
        if top_pat_html.match(para):
            if current:
                blocks.append("\n".join(current))
            current = [para]
            saw_top = True
            continue
        current.append(para)

    if current:
        blocks.append("\n".join(current))

    return blocks if saw_top and len(blocks) > 1 else []


def old_format_has_section_ref(text: str) -> bool:
    """True if the instruction preamble already contains an explicit structural reference."""
    preamble_end = len(text)
    for marker in ("\u201e", "\u00ab", "järgmises sõnastuses:", "järgmiselt:"):
        idx = text.find(marker)
        if 0 <= idx < preamble_end:
            preamble_end = idx
    preamble = text[:preamble_end]
    return bool(
        re.search(
            r"\bparagrahvid(?:e(?:s|st)?|es|est)?\s+\d|\bparagrahvi(?:s|st)?\s+\d|\bparagrahv\s+\d|"
            r"§(?:-d|-s|-ga|-iga|-des|-dega)?\s*\d|"
            r"\blisa(?:d|de|sid|ga)?\s+\d|"
            r"\bpeatüki\s+\d|\bjao\s+\d|\bjaotis(?:e|es|t)?\s+\d|"
            r"\bpeatükiga\s+\d|"
            r"\b\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\s*[.]\s*peatük|\b\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\s*[.]\s*jao|"
            r"\b\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\s*[.]\s*jaotis",
            preamble,
            re.IGNORECASE,
        )
    )


def _old_format_has_title_prefixed_section_ref(text: str) -> bool:
    """Detect direct targets after a quoted target-act title.

    Old-format clauses can start with a full act citation, including a quoted
    target title, followed by the actual provision target: ``..." (RT ...) § 5``.
    The generic detector stops at the first quote to avoid payload text, so this
    narrow detector prevents carried section scope from overriding explicit
    source scope in those title-prefixed clauses.
    """
    preamble_end = len(text)
    for marker in ("järgmises sõnastuses:", "järgmiselt:"):
        idx = text.find(marker)
        if 0 <= idx < preamble_end:
            preamble_end = idx
    preamble = text[:preamble_end]
    return bool(
        re.search(
            r"[”\"“»]\s*(?:\([^)]*\)\s*)?"
            r"(?:§(?:-d|-s|-ga|-iga|-des|-dega)?\s*\d|"
            r"\bparagrahvi(?:s|st)?\s+\d|\bparagrahv\s+\d)",
            preamble,
            re.IGNORECASE,
        )
    )


def _old_format_effective_has_section_ref(text: str) -> bool:
    """Return whether old-format carry must respect an explicit target."""
    return old_format_has_section_ref(text) or _old_format_has_title_prefixed_section_ref(text)


def _is_printed_journal_citation(citation: str) -> bool:
    for index, entry in enumerate(citation.split("; ")):
        fields = entry.split(", ")
        named_journal = next((journal for journal in _EE_PRINTED_JOURNALS
                              if fields[0] == journal or fields[0].startswith(journal + " ")), "")
        if named_journal and fields[0] == named_journal:
            return len(fields) == 3 and index == 0 and ";" not in citation and bool(
                _EE_JOURNAL_DATE_RE.fullmatch(fields[1])
                and _EE_JOURNAL_ITEM_RE.fullmatch(fields[2])
            )
        if named_journal:
            fields[0] = fields[0][len(named_journal) + 1:]
        if index == 0 and (not named_journal or len(fields) != 3):
            return False
        if len(fields) == 3:
            year = fields.pop(0)
            if len(year) != 4 or not year.isascii() or not year.isdecimal():
                return False
        if len(fields) != 2 or not _EE_JOURNAL_ITEM_RE.fullmatch(fields[0]):
            return False
        article = fields[1]
        if article != "õiend" and not all(
            _EE_JOURNAL_ITEM_RE.fullmatch(value) for value in article.split(" ja ", 1)
        ):
            return False
    return bool(citation)


def _has_scoped_publication_operand(text: str) -> bool:
    return _read_ee_repeal_subject(text) is not None or _ee_scoped_wording_operand(text)


def _strip_bound_publication_citation(text: str) -> str:
    if not text.startswith("("):
        return text
    citation, separator, tail = text[1:].partition(") ")
    if separator and _is_printed_journal_citation(citation) and _has_scoped_publication_operand(tail):
        return tail
    return text


def strip_direct_target_title_prefix(
    text: str,
    target_title: str,
    *,
    title_matcher: Callable[[str, str], bool] = title_matches_para,
    quoted_title_context: str = "",
    repeal_work_heading: str = "",
) -> tuple[str, bool]:
    """Strip an explicit target-act lead-in before a structural target."""
    if not text or not (target_title or quoted_title_context or repeal_work_heading):
        return text, False
    normalized = " ".join(text.split())
    title = " ".join(target_title.casefold().split())
    work_heading = " ".join(repeal_work_heading.casefold().split())
    genitives = {
        title.removesuffix(nominative) + genitive
        for nominative, genitive in (
            ("seadus", "seaduse"), ("seadustik", "seadustiku"),
            ("koodeks", "koodeksi"), ("määrus", "määruse"),
        )
        if title.endswith(nominative)
    }
    if not title and work_heading.endswith(" muutmine"):
        governed_title = work_heading.removesuffix(" muutmine")
        if is_specific_direct_target_fragment(governed_title):
            genitives.add(governed_title)
    for prefix in tuple(genitives):
        # Historical titles abbreviate Eesti NSV as ENSV. The rest of the
        # title still has to agree exactly with the selected work.
        if prefix.startswith("eesti nsv "):
            genitives.add("ensv " + prefix.removeprefix("eesti nsv "))
        elif prefix.startswith("ensv "):
            genitives.add("eesti nsv " + prefix.removeprefix("ensv "))
    if normalized.startswith("(") and repeal_work_heading:
        # The source heading supplies the work name before the journal history.
        operand = _strip_bound_publication_citation(normalized)
        if operand != normalized and (
            (
                title and work_heading.removesuffix(" muutmine") in genitives
                and _ee_scoped_wording_operand(operand)
            ) or (
                _strip_leading_quoted_act_reference(repeal_work_heading) == ""
                and (not target_title or title_matcher(target_title, repeal_work_heading))
            )
        ):
            return operand, True
    for prefix in sorted(genitives):
        parts = normalized.split(" ", len(prefix.split()))
        if len(parts) != len(prefix.split()) + 1 or " ".join(parts[:-1]).casefold() != prefix:
            continue
        operand = _strip_bound_publication_citation(parts[-1])
        if _has_scoped_publication_operand(operand):
            return operand, True
    quoted_work = target_title or quoted_title_context
    if not quoted_work:
        return text, False
    match = re.match(
        r"^[A-ZÜÕÖÄ].{0,360}?\b"
        r"(?:seaduse|seadustiku|koodeksi|määruse)\b"
        r"(?:\s+nr\.?\s*[\w./-]+)?\s+[„\"“](?P<title>[^„”“\"]+)[”“\"]\s+"
        r"(?P<tail>.+)$",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if match is None:
        return text, False
    quoted_title = re.sub(r"\s+", " ", match.group("title")).strip()
    tail = re.sub(r"\s+", " ", match.group("tail")).strip()
    if not tail or not title_matcher(quoted_work, quoted_title):
        return text, False
    operative_tail = _strip_bound_publication_citation(tail)
    if _has_scoped_publication_operand(operative_tail):
        # The complete issuer/title grammar must consume this exact prefix.
        # The permissive legacy title finder also matches fronted restrictions.
        cited = _strip_leading_quoted_act_reference(text)
        if cited is None or " ".join(cited.split()) != tail:
            return text, False
        return operative_tail, True
    if not re.match(
        r"(?:\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\.\s*,?\s*)?"
        r"(?:\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*(?:\.\s*,?\s*(?:ja\s+)?)?|"
        r"§|paragrahv|paragrahvi|peatükk|peatüki|osa|jagu|jaotis|"
        r"tunnistatakse|muudetakse|asendatakse|täiendatakse|jäetakse|lisatakse)",
        tail,
        flags=re.IGNORECASE,
    ):
        return text, False
    return tail, True


def _incomplete_repeal_invalidates_section_carry(ops: Sequence[LegalOperation]) -> bool:
    return any(
        op.payload is not None
        and _is_unparsed_operation_meta(op)
        and op.payload.attrs.get("parser_action") == "repeal"
        for op in ops
    )


def old_format_section_from_ops(ops: list[LegalOperation]) -> str | None:
    """Return the section label from the first op that has one, else None."""
    for op in ops:
        d = dict(op.target.path)
        if "section" in d:
            return d["section"]
    return None


def old_format_section_from_header_text(header_text: str) -> str | None:
    """Extract an initial target section label from an old-format section header."""
    if not header_text:
        return None

    paragrahv_match = re.search(
        r"\bparagrahvi\s+(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹]*)",
        header_text,
        re.IGNORECASE,
    )
    if paragrahv_match:
        return _normalize_num(paragrahv_match.group(1))

    section_refs = re.findall(r"§\s*(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹]*)", header_text)
    if len(section_refs) >= 2:
        return _normalize_num(section_refs[1])
    return None


def _old_format_explicit_section_block(header_text: str) -> str | None:
    """Read the target from a standalone Paragrahvis heading, after any wrapper."""
    if header_text.startswith("§"):
        wrapper, _, heading_text = header_text.partition(".")
        if not wrapper[1:].strip().isdecimal():
            return None
        header_text = heading_text.lstrip(" \x01")
    elif (numbered := _EE_OLD_FORMAT_DOTTED_ITEM_RE.fullmatch(header_text)) is not None:
        header_text = numbered["clause"]
    heading = _EE_OLD_FORMAT_EXPLICIT_SECTION_BLOCK_RE.fullmatch(header_text)
    return _normalize_num(heading.group("section")) if heading is not None else None


def old_format_direct_header_target_section_instruction(
    op_text: str,
) -> tuple[str, str, bool] | None:
    """Strip an old-format wrapper section when the header names a direct target section."""
    marker_match = re.search(r"\b(?:muudetakse|täiendatakse|asendatakse)\b", op_text, re.IGNORECASE)
    if marker_match is None:
        return None
    header = op_text[: marker_match.start()]
    target_match = re.search(
        r"§\s*(?P<section>\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)"
        r"(?P<tail>\s+(?:tekst|pealkiri)"
        r"|\s+l[oõ]i(?:ge|kes|ke)\s+\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*"
        r"(?:\s+punkt(?:i|is)?\s+\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)?"
        r"|\s+punkt(?:i|is)?\s+\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)?\s*$",
        header,
        re.IGNORECASE,
    )
    if target_match is None:
        return None
    wrapper_match = re.match(r"^\s*§\s*\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\.", op_text)
    if wrapper_match is None:
        return None
    target_label = _normalize_num(target_match.group("section"))
    if not target_label:
        return None
    target_tail = re.sub(r"\s+", " ", target_match.group("tail") or "").strip()
    target_surface = f"paragrahvi {target_label}"
    if target_tail:
        target_surface = f"{target_surface} {target_tail}"

    def _strip_duplicate_direct_header_tail(tail: str) -> str:
        duplicate_header_match = re.search(
            r"[”“\"»]\.\s+(?=[A-ZÜÕÖÄ].{0,360}?\b(?:seaduse|seadustiku|koodeksi|määruse)\b"
            r".{0,260}?\s§\s*\d)",
            tail,
            re.IGNORECASE | re.DOTALL,
        )
        if duplicate_header_match is None:
            return tail
        return tail[: duplicate_header_match.start() + 2].strip()

    payload_markers = list(re.finditer(
        r"(?:järgmises\s+sõnastuses|järgmiselt)\s*:\s*",
        op_text,
        re.IGNORECASE | re.DOTALL,
    ))
    if payload_markers:
        verb_phrase = op_text[marker_match.start() : payload_markers[0].end()].strip()
        payload_tail = op_text[payload_markers[0].end():].lstrip()
        if re.search(r"\basendatakse\b", verb_phrase, re.IGNORECASE):
            payload_tail = _strip_duplicate_direct_header_tail(payload_tail)
        normalized = f"{target_surface} {verb_phrase} {payload_tail}".strip()
    else:
        payload_tail = ""
        instruction_tail = op_text[marker_match.start():].strip()
        if re.search(r"\basendatakse\b", instruction_tail, re.IGNORECASE):
            instruction_tail = _strip_duplicate_direct_header_tail(instruction_tail)
        normalized = f"{target_surface} {instruction_tail}"
    strip_outer_payload_quote = payload_tail.startswith(("„", '"', "“", "ˮ"))
    return normalized, _EE_OLD_FORMAT_DIRECT_HEADER_TARGET_SECTION_RULE, strip_outer_payload_quote


def _strip_old_format_outer_payload_quote(op: LegalOperation) -> LegalOperation:
    """Remove one old-format payload wrapper quote while preserving inner legal-title quotes."""
    if op.payload is None or not op.payload.text:
        return op
    payload_text = op.payload.text.strip()
    if not (
        payload_text.startswith(("„", '"', "“", "ˮ"))
        and payload_text.endswith(("“", "”", '"', "ˮ"))
    ):
        return op
    if not any(char in payload_text[1:-1] for char in ("“", "”", '"', "ˮ")):
        return op
    return replace(op, payload=replace(op.payload, text=payload_text[:-1].rstrip()))


def old_format_act_section_from_header_text(header_text: str) -> str | None:
    """Extract the amendment-act section label from an old-format section header."""
    if not header_text:
        return None
    match = re.search(r"§\s*(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)", header_text)
    if not match:
        return None
    return _normalize_num(match.group(1))


def old_format_item_label(op_text: str) -> str | None:
    """Extract the leading old-format amendment item label from one op text."""
    if not op_text:
        return None
    match = re.match(r"^\(?(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)\)\s*", op_text.strip())
    if not match:
        return None
    return _normalize_num(match.group(1))


def old_format_strip_item_label(op_text: str) -> str:
    """Remove only the leading old-format amendment item label from an item body."""
    return re.sub(
        r"^\(?\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\)\s*",
        "",
        op_text.strip(),
        count=1,
    )


def old_format_section_from_intro_context(content_block: str) -> str | None:
    """Extract a carried target section from intro prose before numbered items."""
    paras = re.findall(r"<p\b[^>]*>.*?</p>", content_block, flags=re.DOTALL | re.IGNORECASE)
    if not paras:
        return None
    item_start = compile_classifier_regex(
        r"^\s*\(?\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\)\s+",
        re.IGNORECASE,
        classifier_id="estonia.target_resolution.old_format_section_from_intro_context.item_start",
        enable_prefilter=False,
    )
    labels: list[str] = []
    for idx, para in enumerate(paras):
        plain = strip_old_format_html_text(para)
        if idx == 0 and old_format_is_section_header_text(plain):
            continue
        if item_start.match(plain):
            break
        for match in re.finditer(
            r"(?:§(?:-s|-st|-le|-ga|-des|-dega)?|paragrahvi(?:s|st)?|paragrahv)\s*"
            r"(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)",
            plain,
            re.IGNORECASE,
        ):
            labels.append(_normalize_num(match.group(1)))
    return labels[-1] if labels else None


def split_plaintext_numbered_op_texts(text: str) -> list[str]:
    """Split a flat plaintext amendment body into top-level numbered clauses."""
    if not text:
        return []
    normalized = re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()
    normalized = re.split(
        r"\s§\s*\d+\.\s+Määrus(?:t)?\s+(?:jõustub|rakendatakse)\b",
        normalized,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip()
    start_pattern = compile_classifier_regex(
        r"(?:^|\s)(\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*)\)\s+"
        r"(?=(?:paragrahv(?:i|id|is|ist|ile)?|määruse|määrust|seaduse|seadust|lisa|lisad|§)\b)",
        re.IGNORECASE,
        classifier_id="estonia.target_resolution.split_plaintext_numbered_op_texts.start_pattern",
        enable_prefilter=False,
    )

    def _inside_open_quote(pos: int) -> bool:
        open_quote = False
        for char in normalized[:pos]:
            if char in {"„", "“", "”"}:
                open_quote = not open_quote
        return open_quote

    starts = [
        match.start(1)
        for match in start_pattern.finditer(normalized)
        if not _inside_open_quote(match.start(1))
    ]
    if not starts:
        return []
    clauses: list[str] = []
    for idx, start in enumerate(starts):
        end = starts[idx + 1] if idx + 1 < len(starts) else len(normalized)
        clause = normalized[start:end].strip()
        if clause:
            clauses.append(clause)
    return clauses if len(clauses) > 1 else []


def _old_format_read_parenthesized_context(content: str, items: list[str]) -> list[str]:
    """Attach a source-proved parent to the existing item stream."""
    headings: dict[str, bool] = {}
    previous_end = 0
    for source in _EE_PARENTHESIZED_SECTION_HEADING_RE.finditer(content):
        heading = strip_old_format_html_text(source.group())
        if _old_format_explicit_section_block(old_format_strip_item_label(heading)) is None:
            continue
        before = strip_old_format_html_text(content[previous_end:source.start()])
        if _has_unclosed_payload_quote_after_formula(before, account_nested=True):
            headings[heading] = False
            continue
        headings[heading] = heading not in headings
        previous_end = source.end()
    if not headings:
        return items

    bound: list[str] = []
    current = ""
    for item in items:
        if item.startswith("("):
            current = item if item in headings else ""
        if current and not item.startswith("("):
            heading = current if headings[current] else "?" + current
            item = _with_op_text_rule(item, _EE_PARENTHESIZED_SECTION_WITNESS + heading)
        bound.append(item)
    return bound


def old_format_extract_op_texts(content_block: str, block_header_text: str) -> list[str]:
    """Extract instruction texts from an old-format wrapper block.

    Prefer numbered HTML items when present. Otherwise recover a single effective
    instruction from the stripped block body, mirroring the legacy fallback in
    ``grafter.py``.
    """
    if _EE_OLD_FORMAT_DOTTED_ITEM_RE.fullmatch(block_header_text) is not None:
        if _old_format_explicit_section_block(block_header_text) is None:
            # The dot-numbered sibling is a whole instruction. Its quotation
            # ends inside this block, before any later sibling is considered.
            body = strip_old_format_html_text(content_block)
            return [body if body.startswith(block_header_text) else f"{block_header_text} {body}".strip()]
    item_source_block = content_block
    if _old_format_header_names_specific_act(block_header_text):
        first_para_m = re.match(r"\s*(<p\b[^>]*>.*?</p>)", content_block, re.DOTALL | re.IGNORECASE)
        if first_para_m is not None:
            first_para_plain = strip_old_format_html_text(first_para_m.group(1))
            rest = content_block[first_para_m.end():]
            rest_first_para_m = re.match(r"\s*(<p\b[^>]*>.*?</p>)", rest, re.DOTALL | re.IGNORECASE)
            rest_first_plain = (
                strip_old_format_html_text(rest_first_para_m.group(1))
                if rest_first_para_m is not None
                else ""
            )
            if not old_format_item_label(first_para_plain) and not old_format_is_section_header_text(rest_first_plain):
                item_source_block = rest
    op_texts = _parse_html_op_items_with_plain_recovery(
        item_source_block, section_block=_old_format_explicit_section_block(block_header_text) is not None,
    )
    if op_texts:
        return [
            _with_op_text_rule(text, _EE_OLD_FORMAT_OPEN_QUOTE_SECTION_HEADER_RULE)
            if _item_has_embedded_open_quote_payload_section_header(text)
            else text
            for text in _old_format_read_parenthesized_context(item_source_block, op_texts)
        ]

    body_html = re.sub(
        r"^\s*(?:<[^>]+>\s*)?<(?:b|strong)>.*?</(?:b|strong)>\s*(?:</[^>]+>\s*<[^>]+>\s*)?",
        "",
        content_block,
        count=1,
        flags=re.DOTALL,
    )
    plain_text = strip_old_format_html_text(body_html)
    if plain_text.startswith("§") and "\x01" in plain_text:
        plain_text = plain_text.split("\x01", 1)[1].strip()

    plain_preamble_end = len(plain_text)
    for marker in ("\u201e", "\u00ab", "järgmises sõnastuses:", "järgmiselt:"):
        idx = plain_text.find(marker)
        if 0 <= idx < plain_preamble_end:
            plain_preamble_end = idx
    plain_preamble = plain_text[:plain_preamble_end]
    plain_has_instruction = bool(plain_preamble) and any(
        kw in plain_preamble.lower()
        for kw in (
            "muudetakse",
            "täiendatakse",
            "tunnistatakse",
            "asendatakse",
            "jäetakse välja",
            "lisatakse",
        )
    )
    plain_is_quoted_payload = bool(
        plain_text and plain_text[0] in ('"', "\u201e", "\u00ab", "\u201c")
    )
    header_has_instruction = bool(block_header_text) and any(
        kw in block_header_text.lower()
        for kw in (
            "muudetakse",
            "täiendatakse",
            "tunnistatakse",
            "asendatakse",
            "jäetakse välja",
            "lisatakse",
        )
    )
    if plain_is_quoted_payload and header_has_instruction:
        return [f"{block_header_text} {plain_text}".strip()]
    if plain_has_instruction or _EE_PREAMBLE_OPERAND_RE.search(  # lawvm-regex: owning_parser separates a named preamble from its wrapper label.
        _instruction_preamble(plain_text, mask_quoted=True)
    ):
        return [plain_text]
    if plain_text and (
        any(
            kw in plain_text.lower()
            for kw in (
                "paragrahvi",
                "paragrahvist",
                "lõiget",
                "lõikest",
                "lõikes",
                "muudetakse",
                "täiendatakse",
                "tunnistatakse",
                "asendatakse",
                "jäetakse välja",
                "lisatakse",
            )
        )
        or re.search(r"§\s*\d", plain_text)
    ):
        return [f"{block_header_text} {plain_text}".strip()]
    if block_header_text and any(
        kw in block_header_text.lower()
        for kw in (
            "tunnistatakse kehtetuks",
            "muudetakse",
            "täiendatakse",
            "asendatakse",
            "jäetakse välja",
            "lisatakse",
        )
    ):
        return [block_header_text]
    return []


def old_format_extract_section_header_text(section_html: str) -> str:
    """Extract and normalize the first section header text from an old-format section block."""
    sect_p = r"(?:§|&sect;)(?:&nbsp;)*"
    bold_open_p = r"<(?:b|strong)\b[^>]*>"
    bold_close_p = r"</(?:b|strong)>"

    first_para_m = re.match(r"\s*(<p\b[^>]*>.*?</p>)", section_html, re.DOTALL | re.IGNORECASE)
    if first_para_m:
        header_raw = first_para_m.group(1)
    else:
        bold_m = re.match(
            bold_open_p
            + r"\s*"
            + sect_p
            + r"\s*\d+[^<]*?"
            + bold_close_p
            + r"(.*?)(?="
            + bold_open_p
            + r"\s*1\)|tehakse)",
            section_html,
            re.DOTALL,
        )
        if not bold_m:
            header_raw = re.split(r"<(?:b|strong)>\s*1\)\s*</(?:b|strong)>", section_html)[0]
        else:
            header_raw = bold_m.group(0) + bold_m.group(1)

    header_text = re.sub(r"<[^>]+>", " ", header_raw)
    header_text = re.sub(r"&sect;", "§", header_text)
    header_text = html_lib.unescape(header_text)
    header_text = re.sub(r"\s+", " ", header_text).strip()
    return header_text


def old_format_extract_base_act_name(header_text: str) -> str:
    """Extract the provenance title from an old-format section header."""
    base_act_name = header_text.split("(", 1)[0].strip()
    base_act_name = re.sub(r"§\s*\d+\.?\s*", "", base_act_name).strip()
    return base_act_name


def old_format_make_source(*, source_id: str, base_act_name: str, work_header_text: str) -> OperationSource:
    """Build an OperationSource for one old-format work section."""
    return OperationSource(
        statute_id=source_id,
        title=base_act_name,
        raw_text=work_header_text[:200],
    )


def _old_format_header_names_specific_act(header_text: str) -> bool:
    """Return True when an old-format section header names a specific act.

    Generic wrappers such as ``§ 2. Seadust täiendatakse ...`` inherit the
    surrounding roman statute header; they must not split into standalone act
    sections merely because they contain the word ``seadust``.
    """
    text = re.sub(r"^\s*(?:§|&sect;)\s*\d+\.?\s*", "", header_text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip().lower()
    act_noun_p = (
        r"(?:seadus|seaduse|seadust|seadustik|seadustiku|seadustikku|"
        r"koodeks|koodeksi|koodeksit|määrus|määruse|määrust|määruses)"
    )
    generic = {
        "seadus",
        "seaduse",
        "seadust",
        "seadustiku",
        "seadustikku",
        "koodeksi",
        "koodeksit",
        "määruse",
        "määrust",
        "määruses",
    }
    first_word = text.split(" ", 1)[0].strip(".,;:()")
    if first_word in generic:
        return False
    if re.search(r"\bmäärus(?:t|e|es)?\s+nr\b", text):
        return True
    if re.search(r"\b(?:määrus|määruse|määrust|seadus|seaduse|seadust)\s+[„\"“]", text):
        return True
    return bool(
        re.search(rf"\b[a-zäöõüšž]{{3,}}{act_noun_p}\b", text)
        or re.search(rf"\b[a-zäöõüšž]{{3,}}\s+{act_noun_p}\b", text)
    )


def old_format_split_sections(full_html: str) -> list[str]:
    """Split old-format amendment HTML into act-targeting sections.

    First prefer bold section headers immediately followed by an RT reference.
    If that does not produce multiple sections, fall back to any bold section
    header that explicitly names a law/code, and finally to paragraph-based
    statute-section splitting.
    """
    sect_p = r"(?:§|&sect;)(?:&nbsp;)*"
    rt_ref_p = r"\(RT\s+[IV]+[\s,]"
    bold_open_p = r"<(?:b|strong)\b[^>]*>"
    bold_close_p = r"</(?:b|strong)>"
    # Prefer the outer paragraph boundary when old-format headers are encoded
    # as <p><b>§ ...</b>. Matching both <p> and the nested <b> creates orphan
    # paragraph fragments that can merge unrelated statutes into one section.
    header_start_p = r"(?:<p\b[^>]*>\s*" + bold_open_p + r"|(?<!>)" + bold_open_p + r")"
    header_terms_p = (
        r"(?:seadus|seaduse|seadust|seadustik|seadustiku|seadustikku|"
        r"koodeks|koodeksi|koodeksit|määrus|määruse|määrust|määruses)\b"
    )

    sections = re.split(
        r"(?="
        + header_start_p
        + r"\s*"
        + sect_p
        + r"\s*\d+[^<]*?"
        + bold_close_p
        + r"\s*"
        + rt_ref_p
        + r")",
        full_html,
        flags=re.IGNORECASE,
    )
    if len(sections) == 1:
        candidates = re.split(
            r"(?="
            + header_start_p
            + r"\s*"
            + sect_p
            + r"\s*\d+[^<]*?"
            + bold_close_p
            + r")",
            full_html,
            flags=re.IGNORECASE,
        )
        if len(candidates) > 1:
            filtered = [candidates[0]]

            def _filtered_tail_has_unclosed_payload_quote() -> bool:
                text = strip_old_format_html_text(filtered[-1])
                return _has_unclosed_payload_quote_after_formula(text)

            for sec in candidates[1:]:
                m = re.match(
                    header_start_p + r"\s*" + sect_p + r"\s*\d+[^<]*?" + bold_close_p,
                    sec,
                    flags=re.IGNORECASE,
                )
                if m and not _filtered_tail_has_unclosed_payload_quote():
                    first_para_m = re.match(
                        r"\s*(<p\b[^>]*>.*?</p>)",
                        sec,
                        flags=re.DOTALL | re.IGNORECASE,
                    )
                    header_probe = first_para_m.group(1) if first_para_m is not None else sec[: m.end()]
                    hdr = re.sub(r"<[^>]+>", " ", header_probe)
                    hdr = html_lib.unescape(hdr).lower()
                    if re.search(header_terms_p, hdr) and _old_format_header_names_specific_act(hdr):
                        filtered.append(sec)
                        continue
                filtered[-1] += sec
            if len(filtered) > 1:
                sections = filtered
    if len(sections) == 1:
        paragraph_sections = split_old_format_paragraph_sections(full_html)
        if paragraph_sections:
            sections = paragraph_sections
    return sections


def old_format_normalize_header_text(raw_header_html: str) -> str:
    """Normalize an old-format header paragraph or fragment to plain text."""
    header_text = re.sub(r"<[^>]+>", " ", raw_header_html)
    header_text = html_lib.unescape(header_text)
    header_text = re.sub(r"\s+", " ", header_text).strip()
    return header_text


def old_format_split_content_blocks(content_section: str, work_header_text: str, *, has_subblocks: bool) -> tuple[list[str], bool]:
    """Split a work section into content blocks and indicate whether block-local headers apply."""
    content_blocks = [content_section]
    use_block_header = False
    if (
        not has_subblocks
        and re.search(
            r"<(?:b|strong)>\s*\(\d+\)\s*</(?:b|strong)>\s*Paragrahvi\s+\d",
            content_section,
            re.IGNORECASE,
        )
    ):
        split_blocks = split_old_format_top_level_parenthesized_blocks(content_section)
        if split_blocks:
            return split_blocks, True
    elif old_format_section_from_header_text(work_header_text):
        split_blocks = split_old_format_top_level_parenthesized_blocks(content_section)
        if split_blocks:
            return split_blocks, False
    return content_blocks, use_block_header


def _split_old_format_dotted_item_blocks(content: str) -> list[str]:
    """Keep dot-numbered siblings separate from parenthesized child clauses."""
    starts: list[int] = []
    saw_parent = False
    start = 0
    for paragraph in re.finditer(r"<p\b[^>]*>.*?</p>", content, flags=re.IGNORECASE | re.DOTALL):
        surface = strip_old_format_html_text(paragraph.group())
        dotted = _EE_OLD_FORMAT_DOTTED_ITEM_RE.fullmatch(surface)
        if dotted is None:
            continue
        explicit_parent = _old_format_explicit_section_block(surface) is not None
        preceding = strip_old_format_html_text(content[start:paragraph.start()])
        if _has_unclosed_payload_quote_after_formula(preceding):
            continue
        start = paragraph.start()
        starts.append(start)
        saw_parent |= explicit_parent
    # A relative parent is the evidence for this two-level layout.
    if not saw_parent or len(starts) < 2:
        return []
    if starts[0] > 0:
        starts.insert(0, 0)
    return [content[start:end] for start, end in zip(starts, [*starts[1:], len(content)], strict=True)]


def old_format_prepare_work_section(
    work_section: str,
    *,
    has_subblocks: bool,
) -> tuple[str, str, list[str], bool] | None:
    """Normalize one old-format work section into header text and content blocks.

    Returns ``None`` when the work section is a normitehniline märkus block that
    should be skipped.
    """
    work_first_para_m = re.match(r"\s*(<p\b[^>]*>.*?</p>)", work_section, re.DOTALL | re.IGNORECASE)
    work_header_raw = work_first_para_m.group(1) if work_first_para_m else work_section
    work_header_text = old_format_normalize_header_text(work_header_raw)
    if re.search(r"normitehnili\w*\s+märkus\w*", work_header_text, re.IGNORECASE):
        return None

    first_para_has_items = bool(
        work_first_para_m is not None
        and parse_html_op_items(work_first_para_m.group(1), allow_plain_paragraph_items=True)
    )
    content_section = (
        work_section[work_first_para_m.end():]
        if has_subblocks and work_first_para_m is not None and not first_para_has_items
        else work_section
    )
    content_blocks, use_block_header = old_format_split_content_blocks(
        content_section,
        work_header_text,
        has_subblocks=has_subblocks,
    )
    return work_header_text, content_section, content_blocks, use_block_header


def old_format_resolve_block_header_text(content_block: str, work_header_text: str, *, use_block_header: bool) -> str:
    """Resolve the effective header text for one old-format content block."""
    if not use_block_header:
        return work_header_text
    block_first_para_m = re.match(
        r"\s*(<p\b[^>]*>.*?</p>)",
        content_block,
        re.DOTALL | re.IGNORECASE,
    )
    if block_first_para_m:
        return old_format_normalize_header_text(block_first_para_m.group(1))
    return work_header_text


def old_format_lower_op_texts(
    op_texts: list[str],
    source: OperationSource,
    *,
    seq_start: int,
    base_act_name: str = "",
    target_title: str = "",
    initial_last_section: str | None = None,
    amendment_section_label: str | None = None,
    section_block_header: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> tuple[list[LegalOperation], int, str | None]:
    """Lower old-format op texts with carried section context."""
    lowered: list[LegalOperation] = []
    global_seq = seq_start
    last_section = initial_last_section
    ordinary_block_section = _old_format_explicit_section_block(section_block_header)
    dotted = _EE_OLD_FORMAT_DOTTED_ITEM_RE.fullmatch(section_block_header)

    for op_text in op_texts:
        rule_tags: list[str] = []
        parent_heading = ""
        while op_text.startswith(_OP_TEXT_RULE_PREFIX):
            end = op_text.find(_OP_TEXT_RULE_SUFFIX)
            if end < 0:
                break
            rule_id = op_text[len(_OP_TEXT_RULE_PREFIX):end]
            if rule_id.startswith(_EE_PARENTHESIZED_SECTION_WITNESS):
                parent_heading = rule_id.removeprefix(_EE_PARENTHESIZED_SECTION_WITNESS)
            elif rule_id:
                rule_tags.append(rule_id)
            op_text = op_text[end + len(_OP_TEXT_RULE_SUFFIX):]
        amendment_item_label = old_format_item_label(op_text)
        block_section = ordinary_block_section
        if parent_heading:
            block_section = _old_format_explicit_section_block(old_format_strip_item_label(parent_heading))
            if block_section is None:
                residual = _ee_parse_residual_op(
                    op_text, source, global_seq, rule_id="ee_relative_block_operand_unresolved",
                    parser_action="parenthesized_item", unconsumed=op_text,
                )
                lowered.append(replace(residual, raw_text=op_text[:400]))
                global_seq += 1
                last_section = None
                continue
        effective = op_text
        unproved_dotted_clause = False
        if dotted is not None:
            if op_text.startswith(section_block_header) and block_section is None:
                effective = op_text.removeprefix(dotted["number"] + ". ")
                amendment_item_label = dotted["number"]
                unproved_dotted_clause = not dotted["clause"].casefold().startswith((
                    "paragrahv ", "paragrahvi ", "paragrahvid ", "paragrahvist ", "§",
                    "tunnistatakse kehtetuks ",
                ))
        normalization_rule_id: str | None = None
        strip_outer_payload_quote = False
        direct_prefix_stripped = False
        inherited_wrapper_scope = False
        carried_section_scope = False
        inherited_block_section = False
        container_heading_blocked_section_carry = False
        out_of_body_appendix_or_note_clause = _is_out_of_body_appendix_or_note_clause(op_text)
        if out_of_body_appendix_or_note_clause:
            effective = _strip_following_amendment_section_from_out_of_body_clause(effective)
        if re.match(
            r"^(?:\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\)\s+)?määruse\s+preambul\s+sõnastatakse\b",
            op_text,
            re.IGNORECASE,
        ):
            meta_op = LegalOperation(
                op_id=f"ee-old-format-preamble-clause-{global_seq}-{source.statute_id}",
                sequence=global_seq,
                action=StructuralAction.META,
                target=LegalAddress(path=()),
                payload=IRNode(
                    kind=IRNodeKind.CONTENT,
                    text=op_text,
                    attrs={"source_family": _EE_OLD_FORMAT_PREAMBLE_CLAUSE_NON_BODY_RULE},
                ),
                source=replace(source, raw_text=op_text[:200]),
                provenance_tags=(op_text[:200], _EE_OLD_FORMAT_PREAMBLE_CLAUSE_NON_BODY_RULE),
                witness_rule_id=_EE_OLD_FORMAT_PREAMBLE_CLAUSE_NON_BODY_RULE,
            )
            lowered.append(meta_op)
            global_seq += 1
            continue
        is_container_heading_relabel = bool(
            re.search(r"\btekstiosa[a-z]*\s+[„\"“][^”\"]*?\bpeatükk\b", op_text, re.IGNORECASE)
            and re.search(r"\basendatakse\s+tekstiosaga\b", op_text, re.IGNORECASE)
        )
        is_container_heading_target = _is_container_heading_target_clause(op_text)
        effective, section_heading_stripped = _strip_html_amendment_section_heading_wrapper(
            effective,
            target_title or source.title,
            title_matcher=title_matches_para,
        )
        if section_heading_stripped:
            normalization_rule_id = _EE_HTML_AMENDMENT_SECTION_HEADING_WRAPPER_STRIPPED_RULE
            if target_title:
                effective = _strip_bound_publication_citation(effective)
        effective, direct_prefix_stripped = strip_direct_target_title_prefix(
            effective,
            target_title,
            title_matcher=title_matches_para,
            quoted_title_context=source.title,
            repeal_work_heading=source.title,
        )
        explicit_target = _old_format_effective_has_section_ref(effective)
        section = block_section if block_section is not None else last_section
        if (
            section
            and (block_section is None or amendment_item_label is not None)
            and not explicit_target
            and _is_relative_section_instruction(effective, section_block=block_section is not None)
            and not is_container_heading_relabel
            and not is_container_heading_target
            and not out_of_body_appendix_or_note_clause
        ):
            section_text = section.replace("_", " ")
            item_body = old_format_strip_item_label(effective)
            effective = f"paragrahvi {section_text} {item_body}"
            carried_section_scope = block_section is None
            inherited_block_section = block_section is not None
        elif section and not explicit_target and is_container_heading_target:
            container_heading_blocked_section_carry = True
        elif (
            not section
            and not explicit_target
            and re.match(r"^\(?\d[\d\s¹²³⁴⁵⁶⁷⁸⁹⁰]*\)\s*asendatakse\b|^asendatakse\b", op_text.strip(), re.IGNORECASE)
        ):
            item_body = old_format_strip_item_label(effective)
            effective = f"määruses {item_body}"
            inherited_wrapper_scope = True
        else:
            direct_header_instruction = old_format_direct_header_target_section_instruction(effective)
            if direct_header_instruction is not None:
                effective, normalization_rule_id, strip_outer_payload_quote = direct_header_instruction
        if unproved_dotted_clause:
            ops = [_ee_parse_residual_op(
                op_text, source, global_seq, rule_id=_EE_UNPARSED_OPERATION_CLAUSE_RULE,
                parser_action="dotted_item", unconsumed=op_text,
            )]
        else:
            ops = extract_ee_ops(effective, source, seq_start=global_seq)
        if parent_heading and inherited_block_section and not (
            len(ops) == 1 and (patch := ops[0]).action is StructuralAction.TEXT_PATCH
            and patch.payload is not None and patch.text_patch is not None
            and patch.target.path[:1] == (("section", block_section),)
            and _ee_standard_wording_matches_source(effective, patch.target, patch.payload, patch.text_patch)
        ):
            ops = [_ee_parse_residual_op(
                op_text, source, global_seq, rule_id="ee_relative_block_operand_unresolved",
                parser_action="parenthesized_item", unconsumed=op_text,
            )]
        if dotted is not None and any(
            op.action is not StructuralAction.META
            and (
                not op.target.path
                or (block_section is not None and op.target.path[0] != ("section", block_section))
            )
            for op in ops
        ):
            ops = [_ee_parse_residual_op(
                op_text, source, global_seq, rule_id="ee_relative_block_operand_unresolved",
                parser_action="dotted_item", unconsumed=op_text,
            )]
        if inherited_block_section:
            clause = old_format_strip_item_label(op_text)
            # A block supplies a parent. Only a more specific operand or
            # an explicitly governed section text/heading can receive a write.
            unsafe = next((
                op for op in ops
                if len(op.target.path) == 1 and (
                    op.action in {StructuralAction.INSERT, StructuralAction.REPEAL}
                    or (op.action is StructuralAction.REPLACE and op.target.special is not FacetKind.HEADING)
                    or (
                        op.action is StructuralAction.TEXT_PATCH and op.target.special is None
                        and op.witness_rule_id != "ee_section_heading_and_text_replace_split"
                        and not clause.casefold().startswith(("tekstis ", "paragrahvi teksti ", "paragrahvist jäetakse "))
                        and _EE_SECTION_BLOCK_TEXT_CHANGE_RE.match(clause) is None
                    )
                )
            ), None)
            if unsafe is not None:
                ops = [_ee_parse_residual_op(
                    clause, source, global_seq, rule_id="ee_relative_block_operand_unresolved",
                    parser_action=unsafe.action.value, unconsumed=clause,
                )]
        if strip_outer_payload_quote:
            ops = [_strip_old_format_outer_payload_quote(op) for op in ops]
        executable_ops: list[LegalOperation] = []
        for op in ops:
            if (
                op.action == StructuralAction.META
                and (op.payload is None or _is_unparsed_operation_meta(op))
                and op.op_id.startswith("ee-unknown-")
                and not out_of_body_appendix_or_note_clause
            ):
                _record_ee_old_format_unparsed_meta_rejection(
                    adjudications_out,
                    op=op,
                    source_id=source.statute_id,
                    effective_text=effective,
                    target_title=target_title or source.title,
                )
                continue
            executable_ops.append(op)
        ops = executable_ops
        if out_of_body_appendix_or_note_clause:
            ops = [_mark_old_format_out_of_body_clause(op, effective) for op in ops]
        sect = old_format_section_from_ops(ops)
        if sect or _incomplete_repeal_invalidates_section_carry(ops):
            last_section = sect
        tagged_ops: list[LegalOperation] = []
        for op in ops:
            tags = list(op.provenance_tags)
            if amendment_section_label:
                tags.append(f"old_format_amendment_section:{amendment_section_label}")
            if amendment_item_label:
                tags.append(f"old_format_amendment_item:{amendment_item_label}")
            if base_act_name:
                tags.append(f"base_act: {base_act_name}")
            tags.extend(rule_tags)
            witness_rule_id = op.witness_rule_id
            if rule_tags and op.action is not StructuralAction.META and witness_rule_id is None:
                witness_rule_id = rule_tags[0]
            if normalization_rule_id is not None:
                tags.append(normalization_rule_id)
                if op.action is not StructuralAction.META and witness_rule_id is None:
                    witness_rule_id = normalization_rule_id
            if inherited_wrapper_scope:
                tags.append(_EE_OLD_FORMAT_WRAPPER_SCOPE_INHERITED_RULE)
                if op.action is not StructuralAction.META and witness_rule_id is None:
                    witness_rule_id = _EE_OLD_FORMAT_WRAPPER_SCOPE_INHERITED_RULE
            if carried_section_scope:
                tags.append(_EE_OLD_FORMAT_CARRIED_SECTION_SCOPE_RULE)
                if op.action is not StructuralAction.META and witness_rule_id is None:
                    witness_rule_id = _EE_OLD_FORMAT_CARRIED_SECTION_SCOPE_RULE
            if inherited_block_section:
                tags.extend((_EE_OLD_FORMAT_EXPLICIT_SECTION_BLOCK_RULE, parent_heading or section_block_header))
                if op.action is not StructuralAction.META and witness_rule_id is None:
                    witness_rule_id = _EE_OLD_FORMAT_EXPLICIT_SECTION_BLOCK_RULE
                op = replace(op, raw_text=old_format_strip_item_label(op_text)[:200])
            if container_heading_blocked_section_carry:
                tags.append(_EE_OLD_FORMAT_CONTAINER_HEADING_TARGET_BLOCKS_SECTION_CARRY_RULE)
                if op.action is not StructuralAction.META and witness_rule_id is None:
                    witness_rule_id = _EE_OLD_FORMAT_CONTAINER_HEADING_TARGET_BLOCKS_SECTION_CARRY_RULE
            if direct_prefix_stripped:
                tags.append(_EE_OLD_FORMAT_DIRECT_TARGET_PREFIX_STRIP_BEFORE_CARRY_RULE)
                if op.action is not StructuralAction.META and witness_rule_id is None:
                    witness_rule_id = _EE_OLD_FORMAT_DIRECT_TARGET_PREFIX_STRIP_BEFORE_CARRY_RULE
            tagged_ops.append(replace(op, provenance_tags=tuple(tags), witness_rule_id=witness_rule_id))
        ops = tagged_ops
        lowered.extend(ops)
        global_seq += len(ops)

    return lowered, global_seq, last_section


def old_format_collect_section_ops(
    section: str,
    *,
    source_id: str,
    target_title: str,
    seq_start: int,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
    split_wrapper_blocks: Callable[[str], list[str]],
    adjudications_out: list[CompileAdjudication] | None = None,
) -> tuple[list[LegalOperation], int]:
    """Collect lowered operations for one old-format act-target section."""
    header_text = old_format_extract_section_header_text(section)
    if not old_format_is_section_header_text(header_text):
        return [], seq_start
    if not old_format_section_targets_title(
        header_text=header_text,
        target_title=target_title,
        lookup_act_identity=lookup_act_identity,
    ):
        return [], seq_start

    all_ops: list[LegalOperation] = []
    global_seq = seq_start
    subblocks = split_wrapper_blocks(section)
    work_sections = subblocks or [section]
    amendment_section_label = old_format_act_section_from_header_text(header_text)

    for work_section in work_sections:
        prepared = old_format_prepare_work_section(
            work_section,
            has_subblocks=bool(subblocks),
        )
        if prepared is None:
            continue
        work_header_text, _content_section, content_blocks, use_block_header = prepared
        base_act_name = old_format_extract_base_act_name(header_text)
        source = old_format_make_source(
            source_id=source_id,
            base_act_name=base_act_name,
            work_header_text=work_header_text,
        )

        for content_block in content_blocks:
            block_header_text = old_format_resolve_block_header_text(
                content_block,
                work_header_text,
                use_block_header=use_block_header,
            )
            op_texts = old_format_extract_op_texts(content_block, block_header_text)
            initial_section = (
                old_format_section_from_header_text(block_header_text)
                or old_format_section_from_intro_context(content_block)
            )
            ops, global_seq, _ = old_format_lower_op_texts(
                op_texts,
                source,
                seq_start=global_seq,
                base_act_name=base_act_name,
                target_title=target_title,
                initial_last_section=initial_section,
                amendment_section_label=amendment_section_label,
                section_block_header=block_header_text,
                adjudications_out=adjudications_out,
            )
            all_ops.extend(ops)

    return all_ops, global_seq


@dataclass(frozen=True, slots=True)
class _EECitedRegulation:
    instrument: str
    title: str
    case: str
    remainder: str


@dataclass(frozen=True, slots=True)
class EERegulationChapeau:
    target_title: str
    refusal: str = ""
    section_label: str = ""
    wording_clauses: tuple[str, ...] = ()
    effective: str = ""
    refusal_action: Literal["named_regulation_chapeau", "regulation_commencement"] = "named_regulation_chapeau"


def _ee_read_regulation_name(text: str, *, allow_unmarked_year: bool = False) -> _EECitedRegulation | None:
    heading = " ".join(text.split())
    citation = _EE_REGULATION_CITATION_RE.match(heading)
    if (
        citation is None or citation.end() == len(heading)
        or (citation["year_word"] is None and not allow_unmarked_year)
    ):
        return None
    start = citation.end()
    opening = heading[start]
    closers = {"„": '“”"', "“": "”", "«": "»", '"': '"'}.get(opening)
    end = _quoted_span_end(heading, start, opening, closers) if closers else None
    if end is None or end - start < 3 or (end < len(heading) and heading[end] != " "):
        return None
    return _EECitedRegulation(
        instrument=f"{citation['issuer']} {citation['enactment']}a nr {citation['number']}".casefold(),
        title=heading[start + 1:end - 1].strip(),
        case=citation["case"].casefold(),
        remainder=heading[end:].strip(),
    )


def _ee_closed_cited_item_wording(clause: _EECitedRegulation) -> bool:
    subject = _EE_CITED_ITEMS_WORDING_RE.match(clause.remainder)
    if subject is None or not _parse_complete_ee_label_list(subject["labels"]):
        return False
    return _ee_closed_regulation_quote(clause.remainder[subject.end():])


def _ee_published_title(root: XmlElement, ns_str: str) -> str:
    titles = root.findall(f"{_ns(ns_str, 'aktinimi')}/{_ns(ns_str, 'nimi')}/{_ns(ns_str, 'pealkiri')}")
    return " ".join("".join(titles[0].itertext()).split()) if len(titles) == 1 else ""


def ee_published_single_work_title(root: XmlElement, ns_str: str) -> str:
    """Read the original title of a formally named single-work amendment."""
    title = _ee_published_title(root, ns_str)
    if title.endswith("seaduse muutmise seadus"):
        return title.removesuffix(" muutmise seadus")
    citation = _ee_read_regulation_name(title)
    if citation is not None and citation.case == "e" and citation.remainder == "muutmine":
        return citation.title
    return ""


def _ee_normalized_work_title(text: str) -> str:
    return " ".join(text.translate(_EE_WORK_TITLE_QUOTES).casefold().split())


def ee_check_published_regulation_chapeau(
    root: XmlElement, ns_str: str, target_title: str, target_source_xml: bytes | None,
    *, ref_effective: str = "",
) -> EERegulationChapeau:
    """Check the named HTML chapeaux that need an exact printed work identity."""
    if not target_title:
        return EERegulationChapeau(target_title)
    structured = _ee_split_regulation_chapeau(root, ns_str, target_title, target_source_xml, ref_effective)
    if structured is not None:
        return structured
    title = _ee_published_title(root, ns_str)
    declared = _ee_read_regulation_name(title)
    if declared is None or declared.case != "e" or declared.remainder != "muutmine":
        return EERegulationChapeau(target_title)
    quotation_in_title = any(quote in declared.title for quote in '„“«"')
    contents = root.findall(_ns(ns_str, "sisu"))
    if len(contents) != 1:
        return EERegulationChapeau(target_title, title if quotation_in_title else "")
    body = contents[0]
    direct_blocks = body.findall(f"{_ns(ns_str, 'sisuTekst')}/{_ns(ns_str, 'HTMLKonteiner')}")
    section_blocks = body.findall(
        f"{_ns(ns_str, 'paragrahv')}/{_ns(ns_str, 'sisuTekst')}/{_ns(ns_str, 'HTMLKonteiner')}",
    )
    checked_title = target_title
    for block in (*direct_blocks, *section_blocks):
        html = block.text or ""
        first = _EE_CITED_REGULATION_PARAGRAPH_RE.match(html)
        if first is None:
            continue
        intro = plain_html_text(first["intro"])
        cited = _ee_read_regulation_name(intro)
        nested = False
        if (
            quotation_in_title and block in direct_blocks and cited is not None and cited.case == "t"
            and cited.remainder.casefold().endswith("muudetakse järgmiselt:")
        ):
            items = split_html_op_items(html, require_marked_start=True).items
            nested = bool(items and _ee_scoped_wording_operand(old_format_strip_item_label(items[0])))
        if not nested:
            continue
        if not (
            cited is not None and cited.instrument == declared.instrument
            and _ee_normalized_work_title(cited.title) == _ee_normalized_work_title(declared.title)
            == _ee_normalized_work_title(target_title)
        ):
            return EERegulationChapeau(target_title, f"{title}\n{intro}")
        journal, separator, tail = cited.remainder.removeprefix("(").partition(") ")
        marked_content = body.findall(_ns(ns_str, "sisuTekst"))
        if (
            not cited.remainder.startswith("(") or not separator or tail.casefold() != "muudetakse järgmiselt:"
            or not _is_printed_journal_citation(journal)
            or len(marked_content) != 1 or list(marked_content[0]) != [block]
            or [node.tag for node in body] != [_ns(ns_str, "preambul"), _ns(ns_str, "sisuTekst")]
            or not _ee_neutral_enactment_basis(body[0], ns_str)
            or any((node.tail or "").strip() for node in (*body, block))
            or (body.text or "").strip() or (marked_content[0].text or "").strip()
            or not _ee_closed_numbered_regulation_paragraphs(html)
            or target_source_xml is None
            or not _ee_target_publication_matches(target_source_xml, cited, journal)
        ):
            return EERegulationChapeau(target_title, f"{title}\n{plain_html_text(html)}")
        checked_title = cited.title
    return EERegulationChapeau(checked_title)


def _ee_neutral_enactment_basis(preamble: XmlElement, ns_str: str) -> bool:
    if (
        preamble.attrib or len(preamble) != 1 or preamble[0].tag != _ns(ns_str, "tavatekst")
        or preamble[0].attrib
        or (preamble.text or "").strip() or (preamble[0].tail or "").strip()
    ):
        return False
    basis_text = preamble[0]
    if any(
        sup.tag != _ns(ns_str, "sup") or sup.attrib or len(sup)
        or (sup.text or "") not in "123456789" or len(sup.text or "") != 1
        for sup in basis_text
    ):
        return False
    text = " ".join("".join(basis_text.itertext()).split())
    basis, marker, tail = text.partition(" alusel")
    if not marker:
        return False
    main_basis = _EE_ENACTMENT_BASIS_RE.match(basis)
    if main_basis is None:
        return False
    further_basis = basis[main_basis.end():]
    if further_basis:
        if not further_basis.startswith(" ja "):
            return False
        law, separator, refs = further_basis.removeprefix(" ja ").partition(" § ")
        labels = refs.replace(" ja § ", ", § ").split(", § ") if separator else []
        if _EE_PREAMBLE_OTHER_LAW_RE.fullmatch(law) is None or not 1 <= len(labels) <= 16 or any(
            _EE_ENACTMENT_SECTION_RE.fullmatch(label) is None for label in labels
        ):
            return False
    if tail == ".":
        return True
    if not tail.startswith(" ning kooskõlas ") or not tail.endswith("."):
        return False
    law, connector, regulation = tail.removeprefix(" ning kooskõlas ")[:-1].partition(" ja ")
    cited = _ee_read_regulation_name(regulation)
    return bool(
        connector and _EE_PREAMBLE_OTHER_LAW_RE.fullmatch(law) and cited is not None
        and cited.case == "ega" and not cited.remainder
    )


@dataclass(frozen=True, slots=True)
class _EERegulationWordingSection:
    heading: _EECitedRegulation
    chapeau: _EECitedRegulation
    clauses: tuple[str, ...]
    section: str


@dataclass(frozen=True, slots=True)
class _EERegulationTemporalClause:
    day: date
    retroactive_application: bool
    section: str | None = None


def _ee_read_regulation_temporal_clause(text: str) -> _EERegulationTemporalClause | None:
    application = _EE_REGULATION_APPLICATION_RE.fullmatch(text)
    value = application if application is not None else _EE_REGULATION_COMMENCEMENT_RE.fullmatch(text)
    if value is None:
        return None
    for month, (_, elative) in enumerate(_EE_MONTH_FORMS, 1):
        spelling = elative if application is not None else elative.removesuffix("st") + "l"
        if value["month"].casefold() == spelling:
            try:
                day = date(int(value["year"]), month, int(value["day"]))
            except ValueError:
                return None
            return _EERegulationTemporalClause(day, application is not None, application["section"] if application else None)
    return None


def _ee_publication_scalar(metadata: XmlElement | etree._Element, path: str) -> str:
    nodes = metadata.findall(path)
    if len(nodes) != 1 or len(nodes[0]):
        return ""
    return (nodes[0].text or "").strip()


def _ee_published_regulation_day(metadata: XmlElement | etree._Element, path: str) -> date | None:
    value = _ee_publication_scalar(metadata, path)
    if _EE_PUBLISHED_CALENDAR_DAY_RE.fullmatch(value) is None:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _ee_only_content_child(container: XmlElement) -> XmlElement | None:
    if len(container) != 1 or (container.text or "").strip() or container.attrib:
        return None
    child = container[0]
    return child if not child.attrib and not (child.tail or "").strip() else None


def _ee_read_regulation_wording_section(
    paragraph: XmlElement, ns_str: str, section: str, heading: _EECitedRegulation,
) -> _EERegulationWordingSection | None:
    blocks = paragraph.findall(_ns(ns_str, "sisuTekst"))
    content = tuple(_ee_only_content_child(block) for block in blocks)
    if len(content) == 1 and (single := content[0]) is not None:
        frame = _EE_SINGULAR_REGULATION_WORDING_RE.fullmatch(single.text or "")
        if single.tag != _ns(ns_str, "HTMLKonteiner") or len(single) or frame is None:
            return None
        chapeau = _ee_read_regulation_name(plain_html_text(frame["intro"]))
        clauses = (plain_html_text(frame["clause"]),)
    elif len(content) == 2 and (first := content[0]) is not None and (second := content[1]) is not None:
        if first.tag != _ns(ns_str, "tavatekst") or len(first) != 1:
            return None
        br = first[0]
        if br.tag != _ns(ns_str, "reavahetus") or len(br) or br.attrib or (br.text or "").strip() or (br.tail or "").strip():
            return None
        chapeau = _ee_read_regulation_name(first.text or "")
        if second.tag == _ns(ns_str, "HTMLKonteiner") and len(second) == 0:
            clauses = _ee_closed_numbered_regulation_paragraphs(second.text or "", has_heading=False)
        elif second.tag == _ns(ns_str, "tavatekst") and len(second) == 1 and not (second.text or "").strip():
            marker = second[0]
            if marker.tag != _ns(ns_str, "b") or marker.attrib or len(marker) or (marker.text or "").strip() != "1)":
                return None
            clauses = (" ".join((marker.tail or "").split()),)
        else:
            return None
    else:
        return None
    if not (
        chapeau is not None and chapeau.case == "es"
        and chapeau.remainder == "tehakse järgmine muudatus:"
        and clauses and all(_ee_scoped_wording_operand(clause) for clause in clauses)
    ):
        return None
    if len(content) == 2:
        clauses = tuple(f"{index}) {clause}" for index, clause in enumerate(clauses, 1))
    return _EERegulationWordingSection(heading, chapeau, clauses, section)


def _ee_has_split_regulation_wording(paragraph: XmlElement, ns_str: str) -> bool:
    """Select the wording family even if its surrounding source cannot qualify."""
    blocks = paragraph.findall(_ns(ns_str, "sisuTekst"))
    heading = _ee_read_regulation_name(paragraph.findtext(_ns(ns_str, "paragrahvPealkiri"), ""))
    for container in blocks:
        for child in container:
            if child.tag == _ns(ns_str, "HTMLKonteiner"):
                html = child.text or ""
                if "järgmine muudatus" in html.casefold():
                    cited = _ee_read_regulation_name(plain_html_text(html))
                    if (cited is not None and cited.case == "es") or (
                        heading is not None and heading.case == "e" and heading.remainder == "muutmine"
                    ):
                        return True
            if child.tag == _ns(ns_str, "tavatekst"):
                cited = _ee_read_regulation_name(child.text or "")
                if cited is not None and cited.case == "es" and "järgmine muudatus" in cited.remainder:
                    return any(
                        _ee_scoped_wording_operand(" ".join((element.tail or "").split()))
                        for block in blocks for element in block.iter(_ns(ns_str, "b"))
                    ) or any(
                        _ee_closed_numbered_regulation_paragraphs(element.text or "", has_heading=False)
                        for block in blocks for element in block.findall(_ns(ns_str, "HTMLKonteiner"))
                    )
    return False


def _ee_read_cited_item_section(
    paragraph: XmlElement, ns_str: str, section: str, heading: _EECitedRegulation,
) -> _EERegulationWordingSection | None:
    """Account for the cited heading and the physical bounds of a separately named section."""
    if len(paragraph) != 4:
        return None
    content = _ee_only_content_child(paragraph[3])
    if content is None or len(content):
        return None
    owned: tuple[str, ...] = ()
    if content.tag == _ns(ns_str, "HTMLKonteiner"):
        html = _ee_cited_item_html_paragraphs(content.text or "")
        if not html:
            return None
        cited = _ee_read_regulation_name(_ee_render_item_paragraphs(html[:1]), allow_unmarked_year=True)
        if cited is None:
            return None
        if cited.case == "es" and cited.remainder == "tehakse järgmised muudatused:":
            if not _ee_closed_cited_item_list(html[1:]):
                return None
        elif cited.case == "e" and cited.remainder.startswith("§ ") and len(html) == 2:
            payload = _ee_render_item_paragraphs(html[1:])
            if not _ee_closed_regulation_quote(payload):
                return None
            clause = replace(cited, remainder=f"{cited.remainder} {payload}")
            if _ee_closed_cited_item_wording(clause):
                owned = (clause.remainder,)
        else:
            return None
    elif content.tag == _ns(ns_str, "tavatekst"):
        cited = _ee_read_regulation_name(content.text or "", allow_unmarked_year=True)
        if cited is None or cited.case != "e" or not _ee_scoped_wording_operand(cited.remainder):
            return None
    else:
        return None
    if cited.instrument != heading.instrument or cited.title != heading.title:
        return None
    return _EERegulationWordingSection(heading, cited, owned, section)


def _ee_cited_item_html_paragraphs(html: str) -> tuple[etree._Element, ...]:
    try:
        body = parse_corpus_xml(f"<body>{html}</body>".encode())
    except etree.XMLSyntaxError:
        return ()
    if (
        len(body) < 2 or (body.text or "").strip()
        or any(child.tag != "p" or child.attrib or (child.tail or "").strip() for child in body)
        or len(body[0])
        or any(
            inline.attrib or inline.tag not in {"b", "br", "sup"}
            or (inline.tag == "br" and (len(inline) or (inline.text or "").strip()))
            or (inline.tag == "sup" and (len(inline) or not (inline.text or "").strip().isdecimal()))
            for paragraph in body for inline in paragraph.iterdescendants()
        )
    ):
        return ()
    return tuple(body)


def _ee_render_item_paragraphs(paragraphs: Sequence[etree._Element]) -> str:
    return plain_html_text(" ".join(etree.tostring(node, encoding="unicode", with_tail=False) for node in paragraphs))


def _ee_closed_regulation_quote(payload: str) -> bool:
    if not payload.startswith("„"):
        return False
    end = _quoted_span_end(payload, 0, "„", '”"')
    return end is not None and payload[end:] in {".", ";", ""}


def _ee_closed_cited_item_list(paragraphs: Sequence[etree._Element]) -> bool:
    items: list[list[etree._Element]] = []
    for paragraph in paragraphs:
        if (
            len(paragraph) and paragraph[0].tag == "b" and not (paragraph.text or "").strip()
            and paragraph[0].text == f"{len(items) + 1})"
        ):
            items.append([paragraph])
        elif items:
            items[-1].append(paragraph)
        else:
            return False
    for introduction, *payload in items:
        text = old_format_strip_item_label(_ee_render_item_paragraphs((introduction,))).casefold()
        if not text.startswith(("paragrahv", "määrust ", "§ ")):
            return False
        if payload and (
            not text.endswith(("järgmiselt:", "sõnastuses:"))
            or not _ee_closed_regulation_quote(_ee_render_item_paragraphs(payload))
        ):
            return False
    return bool(items)


def _ee_split_regulation_chapeau(
    root: XmlElement, ns_str: str, target_title: str, target_source_xml: bytes | None, ref_effective: str,
) -> EERegulationChapeau | None:
    title = _ee_published_title(root, ns_str)
    formal = _ee_read_regulation_name(title)
    single = formal is not None and formal.case == "e" and formal.remainder == "muutmine"
    paragraphs = root.findall(f"{_ns(ns_str, 'sisu')}/{_ns(ns_str, 'paragrahv')}")
    heading_tag = _ns(ns_str, "paragrahvPealkiri")
    record = lookup_ee_act_identity(alias=target_title)
    relabel = bool(
        record is not None and record.source_family == "title_relabel_alias"
        and _ee_normalized_work_title(record.canonical_title) != _ee_normalized_work_title(target_title)
        and any(
            (heading := _ee_read_regulation_name(paragraph.findtext(heading_tag, ""), allow_unmarked_year=True))
            is not None and _registry_record_matches_all(record, heading.title, target_title)
            and any(
                _EE_CITED_ITEMS_SUBJECT_RE.search(plain_html_text(block.text or ""))
                for block in paragraph.findall(f"{_ns(ns_str, 'sisuTekst')}/{_ns(ns_str, 'HTMLKonteiner')}")
            )
            for paragraph in paragraphs
        )
    )
    if not relabel and not any(_ee_has_split_regulation_wording(paragraph, ns_str) for paragraph in paragraphs):
        return None

    def refuse(
        node: XmlElement, *, temporal: bool = False,
    ) -> EERegulationChapeau:
        witness = plain_html_text(" ".join(node.itertext()))
        return EERegulationChapeau(
            target_title, witness or title or target_title,
            refusal_action="regulation_commencement" if temporal else "named_regulation_chapeau",
        )

    contents = root.findall(_ns(ns_str, "sisu"))
    if len(contents) != 1 or (not single and not title.endswith(" määruste muutmine")):
        return refuse(root)
    body = contents[0]
    if (
        (root.text or "").strip()
        or [child.tag for child in root[:3]] != [_ns(ns_str, tag) for tag in ("metaandmed", "aktinimi", "sisu")]
        or any(child.tag != _ns(ns_str, "allkiri") for child in root[3:])
        or any((child.tail or "").strip() for child in root)
    ):
        return refuse(root)
    if (
        len(body) == 0 or body[0].tag != _ns(ns_str, "preambul") or list(body[1:]) != paragraphs
        or body.attrib or (body.text or "").strip()
        or any((node.tail or "").strip() for node in body)
    ):
        return refuse(body)
    if not _ee_neutral_enactment_basis(body[0], ns_str):
        return refuse(body[0])
    metadata = root[0]
    effective = _ee_published_regulation_day(
        metadata, f"{_ns(ns_str, 'kehtivus')}/{_ns(ns_str, 'kehtivuseAlgus')}",
    )
    publication = _ee_published_regulation_day(
        metadata, f"{_ns(ns_str, 'avaldamismarge')}/{_ns(ns_str, 'avaldamineKuupaev')}",
    )
    if effective is None or publication is None or effective < publication:
        return refuse(metadata, temporal=True)
    groups: list[_EERegulationWordingSection] = []
    seen_sections: set[str] = set()
    prefix = [_ns(ns_str, name) for name in ("paragrahvNr", "kuvatavNr", "paragrahvPealkiri")]
    content_tag = _ns(ns_str, "sisuTekst")
    for paragraph in paragraphs:
        if (
            (paragraph.text or "").strip() or set(paragraph.attrib) - {"id"}
            or any((node.tail or "").strip() for node in paragraph)
            or [node.tag for node in paragraph[:3]] != prefix
            or any(len(node) or node.attrib for node in paragraph[:3])
            or any(node.tag != content_tag for node in paragraph[3:])
        ):
            return refuse(paragraph)
        section = (paragraph[0].text or "").strip()
        heading_text = " ".join((paragraph[2].text or "").split())
        if not section.isascii() or not section.isdecimal() or section in seen_sections:
            return refuse(paragraph)
        seen_sections.add(section)
        if (paragraph[1].text or "").strip() != f"§ {section}.":
            return refuse(paragraph)
        if heading_text in {"Määruse jõustumine", "Rakendussäte"}:
            application = _ee_only_content_child(paragraph[3]) if len(paragraph) == 4 else None
            if (application is None or application.tag != _ns(ns_str, "tavatekst")
                or len(application) or paragraph is not paragraphs[-1]):
                return refuse(paragraph, temporal=True)
            note = _ee_read_regulation_temporal_clause(" ".join((application.text or "").split()))
            if note is None or (note.section is not None and note.section not in {group.section for group in groups}):
                return refuse(paragraph, temporal=True)
            # Retrospective application can attach to the operative version only
            # after that version has commenced.
            if (
                (note.retroactive_application and note.day >= effective)
                or (not note.retroactive_application and note.day != effective)
            ):
                return refuse(paragraph, temporal=True)
            continue
        heading = _ee_read_regulation_name(heading_text, allow_unmarked_year=relabel)
        if heading is None or heading.case != "e" or heading.remainder != "muutmine":
            return refuse(paragraph)
        group = (
            _ee_read_cited_item_section(paragraph, ns_str, section, heading) if relabel
            else _ee_read_regulation_wording_section(paragraph, ns_str, section, heading)
        )
        if group is None:
            return refuse(paragraph)
        groups.append(group)
    expected = _ee_normalized_work_title(record.canonical_title if relabel and record is not None else target_title)
    owned = [
        group for group in groups
        if expected in {_ee_normalized_work_title(group.heading.title), _ee_normalized_work_title(group.chapeau.title)}
    ]
    if len(owned) != 1 or (single and (len(groups) != 1 or owned[0].heading != formal)):
        return refuse(body)
    group = owned[0]
    if (
        not group.clauses or _ee_normalized_work_title(group.heading.title) != _ee_normalized_work_title(group.chapeau.title)
        or group.heading.instrument != group.chapeau.instrument
        or target_source_xml is None
        or not _ee_target_publication_matches(
            target_source_xml, replace(group.chapeau, title=target_title) if relabel else group.chapeau, "",
        )
    ):
        return refuse(next(node for node in paragraphs if (node[0].text or "").strip() == group.section))
    if ref_effective and ref_effective != effective.isoformat():
        return refuse(metadata, temporal=True)
    return EERegulationChapeau(
        target_title, section_label=group.section, wording_clauses=group.clauses, effective=effective.isoformat(),
    )


def _ee_closed_numbered_regulation_paragraphs(
    html: str, *, has_heading: bool = True,
) -> tuple[str, ...]:
    """Read one closed paragraph per heading or numbered body operand."""
    try:
        root = parse_corpus_xml(f"<body>{html}</body>".encode())
    except etree.XMLSyntaxError:
        return ()
    if len(root) <= int(has_heading) or (root.text or "").strip():
        return ()
    clauses: list[str] = []
    for ordinal, paragraph in enumerate(root):
        if paragraph.tag != "p" or paragraph.attrib or (paragraph.tail or "").strip():
            return ()
        if ordinal == 0 and has_heading:
            if len(paragraph):
                return ()
            continue
        if (paragraph.text or "").strip() or len(paragraph) != 1:
            return ()
        marker = paragraph[0]
        clause = plain_html_text(marker.tail or "")
        if (
            marker.tag != "b" or marker.attrib or len(marker)
            or (marker.text or "").strip() != f"{ordinal + int(not has_heading)})"
            or not (_ee_scoped_wording_operand(clause) or _is_out_of_body_appendix_or_note_clause(clause))
        ):
            return ()
        clauses.append(clause)
    return tuple(clauses)


class _EEPublicationXmlError(ValueError):
    """The source exceeds the publication reader's XML profile."""


class _EEPublicationProjection:
    """Keep the original direct metadata and title branches while parsing the whole act."""

    def __init__(self) -> None:
        self._tree = etree.TreeBuilder()
        self._depth = 0
        self._retaining = False
        self._retained_chars = 0
        self._root_closed = False

    def _charge(self, length: int) -> None:
        self._retained_chars += length
        # Legal publication fields are short. Large annex payloads belong outside
        # this retained projection, and a large retained branch must fail closed.
        if self._retained_chars > 1024 * 1024:
            raise _EEPublicationXmlError("Publication metadata exceeds the retained XML budget.")

    def start(self, tag: str | bytes, attrib: dict[str | bytes, str | bytes]) -> None:
        self._depth += 1
        if self._depth == 1:
            self._tree.start(tag, {})
        elif self._depth == 2:
            self._retaining = etree.QName(tag).localname in {"metaandmed", "aktinimi"}
        if self._retaining:
            self._charge(len(tag) + sum(len(k) + len(v) for k, v in attrib.items()))
            self._tree.start(tag, attrib)

    def end(self, tag: str | bytes) -> None:
        if self._retaining or self._depth == 1:
            self._tree.end(tag)
        if self._depth == 2:
            self._retaining = False
        if self._depth == 1:
            self._root_closed = True
        self._depth -= 1

    def data(self, data: str | bytes) -> None:
        if self._retaining:
            self._charge(len(data))
            self._tree.data(data)

    def comment(self, text: str | bytes) -> None:
        if self._retaining:
            self._charge(len(text) + 1)
            self._tree.comment(text)

    def pi(self, target: str, text: str) -> None:
        if self._retaining:
            self._charge(len(target) + len(text))
            self._tree.pi(target, text)

    def doctype(self, _name: str, _public_id: str | None, _system_id: str | None) -> None:
        raise _EEPublicationXmlError("Publication metadata cannot declare a document type.")

    def close(self) -> etree._Element | None:
        # lxml calls close on malformed input too. Do not mask its syntax error
        # by closing an incomplete retained tree.
        return self._tree.close() if self._root_closed else None


def _ee_target_publication_matches(raw: bytes, cited: _EECitedRegulation, printed: str) -> bool:
    try:
        target = parse_corpus_xml_target(raw, _EEPublicationProjection())
    except (etree.XMLSyntaxError, _EEPublicationXmlError):
        return False
    if target is None:
        return False
    titles = target.findall("{*}aktinimi/{*}nimi/{*}pealkiri")
    if len(titles) != 1:
        return False
    title = "".join(cast(Iterable[str], titles[0].itertext()))
    if _ee_normalized_work_title(title) != _ee_normalized_work_title(cited.title):
        return False
    metadata = target.findall("{*}metaandmed")
    if len(metadata) != 1:
        return False
    meta = metadata[0]
    issuer = _ee_publication_scalar(meta, "{*}valjaandja").casefold()
    if issuer == "vabariigi valitsus":
        issuer = "vabariigi valitsuse"
    elif issuer.endswith("minister"):
        issuer = issuer.removesuffix("minister") + "ministri"
    else:
        return False
    enacted = _ee_published_regulation_day(meta, "{*}vastuvoetud/{*}aktikuupaev")
    number = _ee_publication_scalar(meta, "{*}vastuvoetud/{*}aktiNr")
    if enacted is None or not number:
        return False
    if cited.instrument != f"{issuer} {enacted.day}. {_EE_REGULATION_MONTHS[enacted.month - 1]} {enacted.year}. a nr {number}":
        return False
    if not printed:
        return True
    editions = meta.findall("{*}avaldamismarge")
    if len(editions) != 1:
        return False
    edition = editions[0]
    published = _ee_published_regulation_day(edition, "{*}avaldamineKuupaev")
    journal = _ee_publication_scalar(edition, "{*}RTosa")
    article = _ee_publication_scalar(edition, "{*}RTartikkel")
    return bool(published and journal and article and printed == f"{journal}, {published:%d.%m.%Y}, {article}")


_EE_SINGLE_WORK_AMENDMENT_LIST_RE = compile_classifier_regex(
    r"(?P<work>[^§]{3,220}(?:seaduse|seadustiku|koodeksi|määruse))\s{1,4}§\s{0,4}"
    r"(?P<labels>[\d,_¹²³⁴⁵⁶⁷⁸⁹⁰ ja–-]{1,150}) (?:muutmine|muudatused:)",
    re.IGNORECASE,
    classifier_id="estonia.target_resolution.single_work_amendment_list",
    enable_prefilter=False,
)


def ee_single_work_fragment(text: str) -> str:
    """Read the work in an operative chapeau, before its provision operand."""
    if text.lstrip().startswith(("„", "“", "«", '"')):
        return ""
    fragment = extract_intro_statute_fragment(text)
    work = fragment.partition(" §")[0].strip()
    if not work and (intro := _EE_SINGLE_WORK_AMENDMENT_LIST_RE.fullmatch(text)):
        if _parse_complete_ee_label_list(intro["labels"].strip()):
            work = intro["work"]
    return work if is_specific_direct_target_fragment(work) else ""


def ee_html_work_fragments(text: str) -> tuple[str, ...]:
    """Read direct published HTML chapeaux, excluding quoted payload passages."""
    fragments: list[str] = []
    preceding_paragraphs: list[str] = []
    for paragraph in re.findall(r"<p\b[^>]*>.*?</p>", text, flags=re.IGNORECASE | re.DOTALL):
        candidate = plain_html_text(paragraph)
        if preceding_paragraphs and _has_unclosed_payload_quote_after_formula(" ".join(preceding_paragraphs)):
            preceding_paragraphs.append(candidate)
            continue
        preceding_paragraphs = [candidate]
        fragment = ee_single_work_fragment(candidate)
        if fragment:
            fragments.append(fragment)
    return tuple(fragments)


def _published_work_nominative(work: str) -> str:
    for suffix, cases in (
        ("seadus", ("seaduse", "seaduses", "seadust")),
        ("seadustik", ("seadustiku", "seadustikus", "seadustikku")),
        ("koodeks", ("koodeksi", "koodeksis", "koodeksit")),
        ("määrus", ("määruse", "määruses", "määrust")),
    ):
        for case in cases:
            if work.endswith(case):
                return work.removesuffix(case) + suffix
    return work


def ee_source_work_names_target(
    fragment: str,
    target_title: str,
    *,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
) -> bool:
    """Compare a complete, independently read work name with a requested title."""
    if not is_specific_direct_target_fragment(fragment):
        return False
    actual = " ".join(fragment.casefold().split())
    expected = " ".join(target_title.casefold().split())
    if actual == expected or _published_work_nominative(actual) == expected:
        return True
    registry_record = lookup_act_identity(title=fragment, alias=target_title)
    return registry_record is not None and _registry_record_matches_all(registry_record, target_title, fragment)


def old_format_collect_fallback_ops(
    *,
    full_html: str,
    source_id: str,
    target_title: str,
    seq_start: int,
    enclosing_work_heading: str = "",
    adjudications_out: list[CompileAdjudication] | None = None,
) -> tuple[list[LegalOperation], int]:
    """Lower source-bound old-format single-act instructions."""
    source_work = ""
    if target_title:
        first_heading = old_format_extract_section_header_text(full_html)
        source_work = ee_single_work_fragment(first_heading) or enclosing_work_heading
        if not source_work:
            return [], seq_start
        fragments = [source_work, *ee_html_work_fragments(full_html)]
        if enclosing_work_heading and enclosing_work_heading != source_work:
            fragments.append(enclosing_work_heading)
        rejected_fragment = next((
            fragment for fragment in fragments
            if not ee_source_work_names_target(fragment, target_title)
        ), None)
        if rejected_fragment is not None:
            _record_ee_parse_rejection(
                adjudications_out,
                kind="ee_parse_preambul_single_target_rejected",
                message="The Estonian single-work source does not bind the requested work.",
                source_id=source_id,
                rule_id="ee_parse_preambul_single_target_title_mismatch",
                reason="target_title_mismatch",
                family="target_resolution_recovery",
                target_title=target_title,
                statute_fragment=rejected_fragment,
            )
            return [], seq_start
    source = OperationSource(statute_id=source_id, title=source_work)
    blocks = split_old_format_wrapper_blocks(full_html)
    headings = [old_format_extract_section_header_text(block) for block in blocks]
    if not any(_old_format_explicit_section_block(heading) for heading in headings):
        blocks = [full_html]
        headings = [old_format_extract_section_header_text(full_html)]
    all_ops: list[LegalOperation] = []
    global_seq = seq_start
    for block, heading in zip(blocks, headings, strict=True):
        ops, global_seq, _ = old_format_lower_op_texts(
            _parse_html_op_items_with_plain_recovery(
                block, section_block=_old_format_explicit_section_block(heading) is not None,
            ),
            source,
            seq_start=global_seq,
            target_title=target_title,
            initial_last_section=old_format_section_from_intro_context(block),
            section_block_header=heading,
            adjudications_out=adjudications_out,
        )
        all_ops.extend(ops)
    return all_ops, global_seq


def _parse_html_op_items_with_plain_recovery(html: str, *, section_block: bool) -> list[str]:
    """Use plain paragraph item recovery only when it preserves extra items."""
    default_items = parse_html_op_items(html)
    plain_items = parse_html_op_items(html, allow_plain_paragraph_items=True)
    items = plain_items if len(plain_items) > len(default_items) else default_items
    if not section_block:
        return items
    governed: list[str] = []
    for item in items:
        # A numbered paragraph inside the previous item's quotation is payload.
        if governed and _has_unclosed_payload_quote_after_formula(_ee_mask_quoted_spans(governed[-1])):
            governed[-1] = f"{governed[-1]} {item}"
        else:
            governed.append(item)
    return governed


def old_format_collect_nested_direct_target_ops(
    *,
    full_html: str,
    source_id: str,
    target_title: str,
    seq_start: int,
    adjudications_out: list[CompileAdjudication] | None = None,
) -> tuple[list[LegalOperation], int]:
    """Recover embedded direct target-law clauses inside old-format wrapper inserts.

    Some old-format omnibus acts amend an amendment-and-implementation act by
    inserting a provision whose body is itself an explicit amendment to another
    statute. This helper only admits the nested instruction when the quoted body
    names ``target_title`` directly, so a wrapper insert such as ``§ 89^1`` does
    not get replayed against the nested target statute.
    """
    if not target_title:
        return [], seq_start

    source = OperationSource(statute_id=source_id, title=target_title)
    lowered: list[LegalOperation] = []
    global_seq = seq_start
    active_outer_label: int | None = None

    def _numeric_item_label(op_text: str) -> int | None:
        label = old_format_item_label(op_text)
        if not label:
            return None
        digits = label.replace("_", "")
        return int(digits) if digits.isdigit() else None

    def _nested_header_matches_target(nested_text: str) -> str:
        if "\x01" not in nested_text:
            return ""
        nested_instruction = nested_text.split("\x01", 1)[1].strip()
        if nested_instruction and title_matches_para(target_title, nested_instruction):
            return nested_instruction
        return ""

    def _is_target_routing_header(nested_instruction: str) -> bool:
        return bool(
            re.search(
                r"\btehakse\s+(?:järgmised\s+)?muudatused\b",
                nested_instruction,
                re.IGNORECASE,
            )
        )

    def _ends_nested_wrapper_payload(op_text: str) -> bool:
        """Return True when this inner item closes the outer inserted § body."""
        return bool(
            re.search(
                r'[”"ˮ]\s*[.;]?\s*[”"ˮ]\s*[.;]?\s*$',
                op_text,
            )
        )

    def _tag_nested_ops(
        ops: list[LegalOperation],
        *,
        amendment_item_label: str | None,
        header_carried: bool,
        effective_text: str,
    ) -> list[LegalOperation]:
        tagged: list[LegalOperation] = []
        for op in ops:
            if (
                op.action == StructuralAction.META
                and (op.payload is None or _is_unparsed_operation_meta(op))
                and op.op_id.startswith("ee-unknown-")
            ):
                _record_ee_old_format_unparsed_meta_rejection(
                    adjudications_out,
                    op=op,
                    source_id=source_id,
                    effective_text=effective_text,
                    target_title=target_title,
                )
                continue
            tags = [
                *op.provenance_tags,
                _EE_NESTED_DIRECT_TARGET_LAW_CLAUSE_RULE,
            ]
            if header_carried:
                tags.append(_EE_NESTED_DIRECT_TARGET_HEADER_CARRY_RULE)
            item_tag = f"old_format_amendment_item:{amendment_item_label}" if amendment_item_label else ""
            if item_tag and item_tag not in tags:
                tags.append(item_tag)
            witness_rule_id = op.witness_rule_id
            if header_carried and op.action is not StructuralAction.META and witness_rule_id is None:
                witness_rule_id = _EE_NESTED_DIRECT_TARGET_HEADER_CARRY_RULE
            tagged.append(
                replace(
                    op,
                    provenance_tags=tuple(tags),
                    witness_rule_id=witness_rule_id,
                )
            )
        return tagged

    for op_text in parse_html_op_items(full_html):
        item_label = old_format_item_label(op_text)
        item_label_value = _numeric_item_label(op_text)
        if (
            active_outer_label is not None
            and item_label_value is not None
            and item_label_value > active_outer_label
        ):
            active_outer_label = None

        nested = _extract_quoted_content(op_text)
        if nested:
            nested_instruction = _nested_header_matches_target(nested)
            if nested_instruction:
                if _is_target_routing_header(nested_instruction):
                    active_outer_label = item_label_value
                    continue
                ops = extract_ee_ops(
                    nested_instruction,
                    replace(source, raw_text=nested_instruction[:200]),
                    seq_start=global_seq,
                )
                tagged = _tag_nested_ops(
                    ops,
                    amendment_item_label=item_label,
                    header_carried=False,
                    effective_text=nested_instruction,
                )
                lowered.extend(tagged)
                global_seq += len(tagged)
                continue

        if active_outer_label is None:
            continue

        ops, global_seq, _ = old_format_lower_op_texts(
            [op_text],
            replace(source, raw_text=op_text[:200]),
            seq_start=global_seq,
            base_act_name=target_title,
            target_title=target_title,
            adjudications_out=adjudications_out,
        )
        tagged = _tag_nested_ops(
            ops,
            amendment_item_label=item_label,
            header_carried=True,
            effective_text=op_text,
        )
        lowered.extend(tagged)
        if _ends_nested_wrapper_payload(op_text):
            active_outer_label = None

    return lowered, global_seq


def old_format_collect_all_ops(
    *,
    full_html: str,
    source_id: str,
    target_title: str,
    enclosing_work_heading: str = "",
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
    split_wrapper_blocks: Callable[[str], list[str]],
    adjudications_out: list[CompileAdjudication] | None = None,
) -> list[LegalOperation]:
    """Collect all operations from an old-format amendment HTML body."""
    sections = old_format_split_sections(full_html)
    all_ops: list[LegalOperation] = []
    global_seq = 1

    for section in sections:
        ops, global_seq = old_format_collect_section_ops(
            section,
            source_id=source_id,
            target_title=target_title,
            seq_start=global_seq,
            lookup_act_identity=lookup_act_identity,
            split_wrapper_blocks=split_wrapper_blocks,
            adjudications_out=adjudications_out,
        )
        all_ops.extend(ops)

    if not all_ops and target_title:
        ops, global_seq = old_format_collect_nested_direct_target_ops(
            full_html=full_html,
            source_id=source_id,
            target_title=target_title,
            seq_start=global_seq,
            adjudications_out=adjudications_out,
        )
        all_ops.extend(ops)

    if not all_ops and (not target_title or len(sections) == 1):
        ops, global_seq = old_format_collect_fallback_ops(
            full_html=full_html,
            source_id=source_id,
            target_title=target_title,
            seq_start=global_seq,
            enclosing_work_heading=enclosing_work_heading,
            adjudications_out=adjudications_out,
        )
        all_ops.extend(ops)

    if not all_ops and target_title and len(sections) > 1:
        _record_ee_parse_rejection(
            adjudications_out,
            kind="ee_parse_preambul_single_target_rejected",
            message="No printed Estonian amendment section binds the requested work.",
            source_id=source_id,
            rule_id="ee_parse_preambul_single_target_title_mismatch",
            reason="target_title_mismatch",
            family="target_resolution_recovery",
            target_title=target_title,
            statute_fragment=old_format_extract_section_header_text(next(
                (section for section in sections if section.strip()), "",
            ))[:400],
        )

    return all_ops


def _ns(ns_str: str, tag: str) -> str:
    return f"{{{ns_str}}}{tag}"


def _first_tavatekst_text(para: XmlElement, ns_str: str) -> str:
    for st in para.iter(_ns(ns_str, "sisuTekst")):
        for t in st.findall(_ns(ns_str, "tavatekst")):
            txt = " ".join(str(_t) for _t in t.itertext()).replace("\xa0", " ")
            txt = re.sub(r"\s+", " ", txt).strip()
            if txt:
                return txt
    return ""


def extract_intro_statute_fragment(text: str) -> str:
    """Extract a leading target-statute phrase from an untitled amendment clause."""
    if not text:
        return ""
    text = re.sub(r"\s*\(RT[^)]*\)", "", text, flags=re.IGNORECASE)
    year_prefix = ""
    year_match = re.match(r"^(\d{4}\.\s*aasta\s+)", text, re.IGNORECASE)
    if year_match is not None:
        year_prefix = year_match.group(1)
        text = text[year_match.end():]
    fragment = ""
    fragment_from_quoted_title = False
    # The quoted statute title may itself NEST an inner „…" pair (a ministerial
    # regulation whose own name embeds a quoted programme title, e.g. grupi_id
    # 1048615: ``määrust nr 1 „2020. aastal toetatavate „Euroopa Merendus- ja
    # Kalandusfondi rakenduskava 2014‒2020" …liigid"``). A flat ``[^„”“"]+`` title
    # class stops at the first inner „, failing the whole match and orphaning the
    # amendment from its target statute. Allow one balanced level of nesting so the
    # outer title is captured whole.
    quoted_title_match = re.match(
        r"^[A-ZÜÕÖÄ][^\n]{0,240}?\b(?:seaduse|seaduses|seadust|seadustiku|koodeksi|määruse|määruses|määrust)\b"
        r"(?:\s+nr\.?\s*[\w./-]+)?\s+[„\"“]"
        r"(?P<title>(?:[^„”“\"]|[„\"“][^„”“\"]*[”“\"])+)[”“\"]"
        r"\s+(?:§|paragrahv|\btehakse\b|\bmuudetakse\b|\btunnistatakse\b|\btäiendatakse\b|\bjäetakse\b)",
        text,
        re.IGNORECASE,
    )
    if quoted_title_match:
        fragment = quoted_title_match.group("title").strip()
        fragment_from_quoted_title = True
    section_scoped_match = re.match(
        r"^([A-ZÜÕÖÄ][^\n.]{4,180}?\b(?:seadus|seaduse|seadust|"
        r"seadustik|seadustiku|seadustikku|koodeks|koodeksi|koodeksit|"
        r"määrus|määruse|määrust)\b)"
        r"(\s+§[^.]*)?\s+"
        r"(muudetakse|asendatakse|tunnistatakse|täiendatakse|jäetakse)",
        text,
        re.IGNORECASE,
    )
    if not fragment and section_scoped_match:
        fragment = section_scoped_match.group(1).strip()
        if section_scoped_match.group(3).lower() == "jäetakse" and section_scoped_match.group(2):
            fragment = f"{fragment}{section_scoped_match.group(2)}"
    elif not fragment:
        direct_match = re.match(
            r"^([A-ZÜÕÖÄ][^\n.]{4,180}?)"
            r"(?:tehakse|tehtakse|asendatakse|tunnistatakse|täiendatakse|jäetakse)",
            text,
            re.IGNORECASE,
        )
        if direct_match:
            fragment = direct_match.group(1).strip()
    if not fragment:
        return ""
    if year_prefix:
        fragment = f"{year_prefix}{fragment}".strip()
    if not fragment_from_quoted_title and not any(
        token in fragment.lower()
        for token in (
            "seadus",
            "seaduse",
            "seadust",
            "seadustik",
            "seadustiku",
            "seadustikku",
            "koodeks",
            "koodeksi",
            "koodeksit",
            "määrus",
            "määruse",
            "määrust",
        )
    ):
        return ""
    return fragment


def is_specific_direct_target_fragment(fragment: str) -> bool:
    """Return True when a clause fragment names a statute, not just a generic law noun."""
    if not fragment:
        return False
    cleaned = re.sub(r"\s+", " ", fragment.strip())
    lowered = cleaned.lower()
    generic_only = {
        "seadus", "seaduse", "seadust",
        "seadustik", "seadustiku", "seadustikku",
        "koodeks", "koodeksi", "koodeksit",
        "määrus", "määruse", "määrust",
    }
    if lowered in generic_only:
        return False
    if re.match(
        r"^(?:käesolev|nimetatud|see|sama|kõnealune|nimetatud)\s+"
        r"(?:seadus|seaduse|seadust|seadustik|seadustiku|seadustikku|koodeks|koodeksi|koodeksit|määrus|määruse|määrust)\b",
        lowered,
        re.IGNORECASE,
    ):
        return False
    return True


def direct_target_clause_matches_registry(
    *,
    fragment: str,
    target_title: str,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
    title_matcher: Callable[[str, str], bool] = title_matches_para,
) -> bool:
    """Resolve a direct-target fragment against the act-identity registry."""
    if not is_specific_direct_target_fragment(fragment):
        return False
    registry_record = lookup_act_identity(alias=fragment or "")
    if registry_record is not None:
        if _registry_record_matches_all(registry_record, target_title, fragment):
            return True
    registry_record = lookup_act_identity(title=fragment, alias=target_title)
    if registry_record is not None:
        if _registry_record_matches_all(registry_record, target_title, fragment):
            return True
    return title_matcher(target_title, fragment)


def paragrahv_to_act_id(title: str) -> str:
    """Heuristically derive a short base act name from a paragrahv title."""
    title = re.sub(r"\s+muutmine\s*$", "", title.strip(), flags=re.IGNORECASE)
    title = re.sub(r"\s+§.*$", "", title, flags=re.IGNORECASE)
    title = re.sub(
        r"(seadustiku|seaduse|koodeksi)$",
        lambda m: {
            "seadustiku": "seadustik",
            "seaduse": "seadus",
            "koodeksi": "koodeks",
        }.get(m.group(1), m.group(1)),
        title,
        flags=re.IGNORECASE,
    )
    return title.lower().strip()


def looks_like_self_referential_amendment_act_para(
    target_title: str,
    para_title: str,
    first_tava: str,
    *,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
) -> bool:
    """Return True when a para title contains the target only as part of a longer act title."""
    if not target_title or not para_title or not first_tava:
        return False

    def _normalize(text: str) -> str:
        text = text.strip().lower()
        text = re.sub(r"\s+", " ", text)
        text = re.sub(r"\s+muutmine\s*$", "", text)
        return text

    target_norm = _normalize(target_title)
    para_norm = _normalize(para_title)
    first_norm = re.sub(r"\s+", " ", first_tava.strip().lower())
    derived_target = paragrahv_to_act_id(para_title)
    registry_record = lookup_act_identity(title=para_title, alias=target_title)
    quoted_target = _extract_quoted_content(para_title)

    if para_norm == target_norm or (derived_target and derived_target == target_norm):
        return False
    if quoted_target and title_matches_para(target_title, quoted_target):
        return False
    if registry_record is not None and getattr(registry_record, "source_family", "") == "self_referential_amendment_act":
        return True

    return (
        bool(target_norm)
        and target_norm in para_norm
        and para_norm != target_norm
        and first_norm.startswith(para_norm)
    )


def para_contains_direct_target_clause(
    para: XmlElement,
    ns_str: str,
    target_title: str,
    *,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
    title_matcher: Callable[[str, str], bool] = title_matches_para,
) -> bool:
    """Detect direct target-statute clauses embedded inside a non-target paragraph."""
    if not target_title:
        return False
    for st in para.iter(_ns(ns_str, "sisuTekst")):
        for hk in st.findall(_ns(ns_str, "HTMLKonteiner")):
            for item_text in parse_html_op_items(hk.text or ""):
                item_plain = re.sub(r"^\(?\d[\d\s_]*\)\s*", "", item_text).strip()
                stat_fragment = extract_intro_statute_fragment(_instruction_preamble(item_plain))
                if direct_target_clause_matches_registry(
                    fragment=stat_fragment,
                    target_title=target_title,
                    lookup_act_identity=lookup_act_identity,
                    title_matcher=title_matcher,
                ):
                    return True
                if is_specific_direct_target_fragment(stat_fragment) and title_matcher(target_title, stat_fragment):
                    return True
                if _nested_payload_contains_direct_target_instruction(
                    text=item_plain,
                    target_title=target_title,
                    lookup_act_identity=lookup_act_identity,
                    title_matcher=title_matcher,
                ):
                    return True
        for t in st.findall(_ns(ns_str, "tavatekst")):
            txt = " ".join(str(_t) for _t in t.itertext()).replace("\xa0", " ")
            txt = re.sub(r"\s+", " ", txt).strip()
            stat_fragment = extract_intro_statute_fragment(txt)
            if direct_target_clause_matches_registry(
                fragment=stat_fragment,
                target_title=target_title,
                lookup_act_identity=lookup_act_identity,
                title_matcher=title_matcher,
            ):
                return True
            if is_specific_direct_target_fragment(stat_fragment) and title_matcher(target_title, stat_fragment):
                return True
    return False


def is_omnibus_amendment(
    root: XmlElement,
    ns_str: str,
    target_title: str,
    *,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
    strict_title_matcher: Callable[[str, str], bool] = strict_title_match_para,
) -> bool:
    """Return True if this amendment act contains paragrahvs targeting different statutes."""
    if not target_title:
        return False
    for para in root.iter(_ns(ns_str, "paragrahv")):
        ptitle_el = para.find(_ns(ns_str, "paragrahvPealkiri"))
        ptitle = ((ptitle_el.text or "").replace("\xa0", " ").strip() if ptitle_el is not None else "")
        first_tava = _first_tavatekst_text(para, ns_str)
        stat_fragment = extract_intro_statute_fragment(first_tava)
        is_statute_specific = False
        candidate_title = ptitle
        registry_record = lookup_act_identity(title=ptitle, alias=stat_fragment or target_title)
        if ptitle:
            pt_lower = ptitle.lower()
            is_statute_specific = any(kw in pt_lower for kw in ("muutmine", "kehtetuks tunnistamine", "täiendamine"))
        elif stat_fragment:
            candidate_title = stat_fragment
            is_statute_specific = True
        if not is_statute_specific:
            continue
        if registry_record is not None:
            if (
                _registry_record_matches_all(registry_record, target_title, stat_fragment)
                or _registry_record_matches_all(registry_record, target_title, ptitle)
            ):
                continue
        if not strict_title_matcher(target_title, candidate_title):
            return True
    return False


def _judgment_decision(root: XmlElement) -> str:
    """Read the one operative paragraph, up to the start of the court's reasons."""
    containers = root.findall("{*}sisu/{*}sisuTekst/{*}HTMLKonteiner")
    if len(containers) != 1 or not containers[0].text:
        return ""
    try:
        document = etree.fromstring(containers[0].text, parser=etree.HTMLParser(no_network=True, recover=False))
    except etree.XMLSyntaxError:
        return ""
    body = document.find("body") if document is not None else None
    if body is None:
        return ""
    elements = [(child, " ".join("".join(str(part) for part in child.itertext()).split())) for child in body]
    headings = [i for i, (child, text) in enumerate(elements) if child.tag == "p" and text == "RESOLUTSIOON"]
    if len(headings) != 1:
        return ""
    heading = headings[0]
    if (elements[heading][0].tail or "").strip():
        return ""
    paragraphs = [(child, text) for child, text in elements[heading + 1:] if text or (child.tail or "").strip()]
    if not paragraphs:
        return ""
    decision, text = paragraphs[0]
    if decision.tag != "p" or (decision.tail or "").strip():
        return ""
    if any(inline.tag not in {"b", "strong", "i", "em"} for inline in decision.iterdescendants()):
        return ""
    if len(paragraphs) > 1:
        following, heading_text = paragraphs[1]
        if following.tag != "p" or heading_text != "ASJAOLUD JA MENETLUSE KÄIK":
            return ""
    return text


def _judgment_title_matches(target: str, citation: str) -> bool:
    title = " ".join(target.casefold().split())
    cited = " ".join(citation.casefold().split())
    if title == cited:
        return True
    prefix, opening, quoted = cited.partition("„")
    if opening:
        # A coordinated ministerial title ends in the same issuing-minister form.
        ministry, coordinated, rest = prefix.partition("- ja ")
        if coordinated and ministry.isalpha():
            prefix = rest
        return (
            ee_complete_genitive_regulation_citation(prefix)
            and quoted.endswith("”") and quoted[:-1] == title
        )
    subject_words, cited_words = title.split(), cited.split()
    return len(subject_words) == len(cited_words) and all(
        word == actual or (word.endswith("ne") and actual == word[:-2] + "se")
        or (word.endswith("seadus") and actual == word + "e")
        for word, actual in zip(subject_words, cited_words, strict=True)
    )


def _invalidation_operand(decision: str) -> tuple[str, LegalAddress] | None:
    intro = "Tunnistada "
    result = " põhiseadusega vastuolus olevaks ja kehtetuks."
    if not decision.startswith(intro) or not decision.endswith(result):
        return None
    title, section, operand = decision[len(intro):-len(result)].partition(" § ")
    if not title or not section:
        return None
    match operand.split():
        case [section_nr]:
            path = (("section", section_nr),)
        case [section_nr, ("lõige" | "lõike"), sub]:
            path = (("section", section_nr), ("subsection", sub))
        case [section_nr, ("punkt" | "punkti"), item]:
            path = (("section", section_nr), ("item", item))
        case [section_nr, ("lõige" | "lõike"), sub, ("punkt" | "punkti"), item]:
            path = (("section", section_nr), ("subsection", sub), ("item", item))
        case _:
            return None
    if not all(label.isascii() and label.isdecimal() for _, label in path):
        return None
    return title, LegalAddress(path=path)


def parse_constitutional_review_ops(
    root: XmlElement,
    *,
    source_id: str,
    target_title: str,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
    adjudications_out: list[CompileAdjudication] | None = None,
) -> list[LegalOperation] | None:
    """Read the dispositive paragraph of a Supreme Court judgment; other sources return None."""
    title = root.findtext("{*}aktinimi/{*}nimi/{*}pealkiri", "").strip()
    issuer = root.findtext("{*}metaandmed/{*}valjaandja", "").casefold().split()
    kind = root.findtext("{*}metaandmed/{*}dokumentLiik", "").casefold().strip()
    if kind != "otsus" or not issuer or issuer[0] not in {"riigikohus", "riigikohtu"}:
        if not title.casefold().endswith("põhiseaduspärasuse kontroll"):
            return None
        _record_ee_parse_rejection(
            adjudications_out, kind="ee_parse_constitutional_review_rejected",
            message="The source does not identify a Supreme Court judgment.",
            source_id=source_id, rule_id="ee_parse_constitutional_review_unconfirmed_issuer",
            reason="unconfirmed_issuer", family="source_pathology", statute_fragment=title,
        )
        return []
    if not target_title:
        _record_ee_parse_rejection(
            adjudications_out,
            kind="ee_parse_constitutional_review_rejected",
            message="Estonia constitutional-review source was not parsed because no target title was available.",
            source_id=source_id,
            rule_id="ee_parse_constitutional_review_missing_target_title",
            reason="missing_target_title",
            family="target_resolution_recovery",
        )
        return []
    # The opinion and the quoted parties' requests may repeat a proposed
    # invalidation verbatim. Only the court's operative part can supply one.
    decision = _judgment_decision(root)
    operand = _invalidation_operand(decision)
    if operand is None:
        _record_ee_parse_rejection(
            adjudications_out,
            kind="ee_parse_constitutional_review_rejected",
            message="Estonia constitutional-review source was not parsed because the invalidation target sentence did not match.",
            source_id=source_id,
            rule_id="ee_parse_constitutional_review_target_sentence_unmatched",
            reason="target_sentence_unmatched",
            family="source_pathology",
            target_title=target_title,
            statute_fragment=decision or title,
        )
        return []
    statute_fragment, target = operand
    registry_record = lookup_act_identity(akt_viide=source_id, title=statute_fragment, alias=target_title)
    if not (
        (registry_record is not None and _registry_record_matches_all(registry_record, target_title, statute_fragment))
        or _judgment_title_matches(target_title, statute_fragment)
    ):
        if registry_record is None:
            reason = "target_title_mismatch"
            rule_id = "ee_parse_constitutional_review_target_title_mismatch"
        else:
            reason = "registry_mismatch"
            rule_id = "ee_parse_constitutional_review_registry_mismatch"
        _record_ee_parse_rejection(
            adjudications_out,
            kind="ee_parse_constitutional_review_rejected",
            message="The judgment's operative citation does not identify the requested act.",
            source_id=source_id,
            rule_id=rule_id,
            reason=reason,
            family="target_resolution_recovery",
            target_title=target_title,
            statute_fragment=statute_fragment,
        )
        return []

    source = OperationSource(statute_id=source_id, title="põhiseaduspärasuse kontroll", raw_text=decision)
    return [LegalOperation(
        op_id=f"ee-repeal-{target}-1-{source_id}", sequence=1, action=StructuralAction.REPEAL,
        target=target, source=source, raw_text=decision,
        witness_rule_id="ee_constitutional_judgment_provision_invalidated",
        provenance_tags=(decision, "ee_constitutional_judgment_provision_invalidated"),
    )]


def parse_preambul_single_target_ops(
    root: XmlElement,
    source_id: str,
    ns_str: str,
    target_title: str,
    *,
    lookup_act_identity: Callable[..., object | None] = lookup_ee_act_identity,
    tavatekst_text: Callable[[XmlElement, str], str],
    parse_muutmisseadus_ops: Callable[[XmlElement, str, str, str], list[LegalOperation]],
    adjudications_out: list[CompileAdjudication] | None = None,
) -> list[LegalOperation]:
    """Handle single-target amendment acts expressed as preambul plus one content block."""
    if not target_title:
        return []
    sisu = root.find(_ns(ns_str, "sisu"))
    if sisu is None:
        return []
    preambul = sisu.find(_ns(ns_str, "preambul"))
    if preambul is None:
        return []
    pre_tava_el = preambul.find(_ns(ns_str, "tavatekst"))
    pre_tava = tavatekst_text(pre_tava_el, ns_str) if pre_tava_el is not None else ""
    if not pre_tava:
        _record_ee_parse_rejection(
            adjudications_out,
            kind="ee_parse_preambul_single_target_rejected",
            message="Estonia preambul single-target source was not parsed because preambul tavatekst was empty.",
            source_id=source_id,
            rule_id="ee_parse_preambul_single_target_empty_intro",
            reason="empty_intro",
            family="source_pathology",
            target_title=target_title,
        )
        return []
    preambul_work = ee_single_work_fragment(pre_tava)
    stat_fragment = preambul_work
    direct_sisu_blocks = sisu.findall(_ns(ns_str, "sisuTekst"))
    body_fragments: list[str] = []
    for child in direct_sisu_blocks:
        for text_el in child.findall(_ns(ns_str, "tavatekst")):
            candidate = tavatekst_text(text_el, ns_str)
            candidate_intro = re.sub(r"^§\s*\d+\.\s*", "", candidate).strip()
            target_intro_match = re.match(
                r"(.{0,500}?\btehakse\s+järgmised\s+muudatused:)",
                candidate_intro,
                re.IGNORECASE,
            )
            if target_intro_match is not None:
                candidate_intro = target_intro_match.group(1).strip()
            candidate_fragment = ee_single_work_fragment(candidate_intro)
            if candidate_fragment:
                body_fragments.append(candidate_fragment)
                if not stat_fragment:
                    stat_fragment = candidate_fragment
        for html_el in child.findall(_ns(ns_str, "HTMLKonteiner")):
            html_text = "".join(str(part) for part in html_el.itertext())
            sections = old_format_split_sections(html_text)
            section_headers = [
                old_format_extract_section_header_text(section)
                for section in sections if section.strip()
            ]
            operative_headers = [
                header for header in section_headers
                if not re.fullmatch(r"§\s*\d+\.\s+(?:määruse |seaduse )?jõustumine\.?", header, re.IGNORECASE)
            ]
            if len(operative_headers) > 1:
                # They have separate published owners, so the old-format
                # section reader must bind and lower each on its own.
                return []
            html_fragments = ee_html_work_fragments(html_text)
            body_fragments.extend(html_fragments)
            if not stat_fragment and html_fragments:
                stat_fragment = html_fragments[0]

    published_work = ee_published_single_work_title(root, ns_str)
    if not stat_fragment and published_work and ee_source_work_names_target(
        published_work, target_title, lookup_act_identity=lookup_act_identity,
    ):
        # Only the old-format body reader may use the published title alone.
        return []
    if published_work and published_work != stat_fragment:
        body_fragments.append(published_work)
    rejected_fragment = next((
        fragment for fragment in (stat_fragment, *body_fragments)
        if not ee_source_work_names_target(fragment, target_title, lookup_act_identity=lookup_act_identity)
    ), None)
    if rejected_fragment is not None:
        _record_ee_parse_rejection(
            adjudications_out,
            kind="ee_parse_preambul_single_target_rejected",
            message="The Estonian preamble and its direct content do not bind the requested work.",
            source_id=source_id,
            rule_id="ee_parse_preambul_single_target_title_mismatch",
            reason="target_title_mismatch",
            family="target_resolution_recovery",
            target_title=target_title,
            statute_fragment=rejected_fragment,
        )
        return []

    if not direct_sisu_blocks:
        if not preambul_work:
            return []
        return extract_ee_ops(
            pre_tava,
            OperationSource(statute_id=source_id, title=stat_fragment, raw_text=pre_tava),
        )

    synthetic_root = ET.Element(root.tag)
    synthetic_sisu = ET.SubElement(synthetic_root, _ns(ns_str, "sisu"))
    synthetic_para = ET.SubElement(synthetic_sisu, _ns(ns_str, "paragrahv"))
    para_title = ET.SubElement(synthetic_para, _ns(ns_str, "paragrahvPealkiri"))
    para_title.text = _published_work_nominative(stat_fragment)

    if preambul_work:
        first_st = ET.SubElement(synthetic_para, _ns(ns_str, "sisuTekst"))
        first_t = ET.SubElement(first_st, _ns(ns_str, "tavatekst"))
        first_t.text = pre_tava
    for child in direct_sisu_blocks:
        # ``copy.deepcopy`` preserves tag / text / tail / attrib / children /
        # nsmap exactly while producing a fully independent subtree (a true
        # deep copy — descendants are value-equal but identity-distinct). The
        # prior ``ET.fromstring(ET.tostring(child, encoding="utf-8"))`` form
        # round-tripped through serialization which (a) is O(N) in tree size
        # for what is an in-memory operation and (b) loses nsmap inheritance
        # on namespace-tagged descendants on certain CPython versions. The
        # deepcopy migration preserves byte-identical serialization (pinned
        # in ``tests/test_ee_target_resolution_deepcopy.py`` — mirrors the
        # iter2 W5 M6 ``_clone_element`` precedent at tests/test_uk_xml_helpers.py).
        cloned_child = copy.deepcopy(child)
        for text_el in cloned_child.iter(_ns(ns_str, "tavatekst")):
            extracted_text = tavatekst_text(text_el, ns_str)
            text_el.clear()
            text_el.text = extracted_text
        synthetic_para.append(cloned_child)
    return parse_muutmisseadus_ops(synthetic_root, source_id, ns_str, target_title)


__all__ = [
    "NewFormatGateFlags",
    "NewFormatParagraphContext",
    "direct_target_clause_matches_registry",
    "extract_intro_statute_fragment",
    "is_omnibus_amendment",
    "is_specific_direct_target_fragment",
    "looks_like_self_referential_amendment_act_para",
    "matches_target_statute_header",
    "new_format_collect_all_ops",
    "new_format_lower_op_texts",
    "numeric_measure_markers_compatible",
    "old_format_section_matches_target",
    "parse_constitutional_review_ops",
    "parse_preambul_single_target_ops",
    "para_contains_direct_target_clause",
    "paragrahv_to_act_id",
    "prepare_new_format_gate_flags",
    "prepare_new_format_paragraph_context",
    "strict_title_match_para",
    "title_matches_para",
]
