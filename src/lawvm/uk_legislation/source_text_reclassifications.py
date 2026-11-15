"""UK source-text classifiers used during lowering.

These helpers identify when source wording contradicts or refines broad effect
metadata. They return evidence only; the lowering caller owns the typed record
and any action reclassification.
"""

from dataclasses import dataclass, replace as dc_replace
import re
from lawvm.core.regex_safety import compile_classifier_regex
from lxml import etree as ET
from typing import Any, NamedTuple

from lawvm.core.ir import LegalAddress
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.addressing import _addr_leaf_kind, _addr_leaf_label
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import _append_uk_effect_lowering_observation
from lawvm.uk_legislation.provision_extractor import _instruction_text_before_amendment_container
from lawvm.uk_legislation.source_context import _source_ancestor_chain
from lawvm.uk_legislation.uk_grafter import _clean_num
from lawvm.uk_legislation.xml_helpers import _tag

class StructuredTailSubstitutionTrimSelector(NamedTuple):
    selector: str
    anchor: str
    mode: str


class QuoteOnlyDefinitionListOmissionPayload(NamedTuple):
    definition_term: str
    source_parent_id: str


@dataclass(frozen=True)
class UKTextReclassificationResult:
    curr_action: str
    content_ir: dict[str, Any] | None
    detail: dict[str, str] | None
    target: LegalAddress | None = None


@dataclass(frozen=True)
class UKQuoteOnlyOmissionLowering:
    applied: bool
    curr_action: str
    content_ir: dict[str, Any] | None
    fragment_subs: list[dict[str, str]] | None
    op_text_match: str | None
    op_text_replacement: str | None
    op_text_occurrence: int | None = None
    target: LegalAddress | None = None


UK_EFFECT_WORD_SUBSTITUTION_STRUCTURAL_CHILD_REPLACEMENT_RULE_ID = (
    "uk_effect_word_substitution_structural_child_replacement_reclassified"
)
UK_EFFECT_WORD_SUBSTITUTION_PARENT_CHILD_REPLACEMENT_RULE_ID = (
    "uk_effect_word_substitution_parent_child_replacement_reclassified"
)
_DEFINITION_CONTEXT_RE = compile_classifier_regex(r"\bin\s+the\s+definition\s+of\b", flags=re.I, classifier_id="uk_legislation.source_text_reclassifications.definition_context_re", enable_prefilter=True)


def _word_level_structural_subsection_omission(
    *,
    effect_type: str,
    extracted_text: str | None,
    target: LegalAddress,
) -> dict[str, str] | None:
    """Identify word-level feed rows whose source explicitly repeals a subsection."""
    effect_type_norm = (effect_type or "").strip().lower()
    if effect_type_norm not in {"words omitted", "word omitted", "words repealed", "word repealed"}:
        return None
    if _addr_leaf_kind(target) != "subsection":
        return None
    text = " ".join((extracted_text or "").split())
    if not text:
        return None
    match = re.search(
        r"\bomit\s+(?:the\s+)?subsection\s*\(\s*(?P<label>[0-9A-Za-z]+)\s*\)(?=\W|$)",
        text,
        flags=re.I,
    )
    if match is None:
        match = re.search(
            r"\bsubsection\s*\(\s*(?P<label>[0-9A-Za-z]+)\s*\)\s+is\s+"
            r"(?:omitted|repealed)\b",
            text,
            flags=re.I,
        )
    if match is None:
        return None
    source_label = _clean_num(str(match.group("label") or ""))
    target_label = _clean_num(_addr_leaf_label(target) or "")
    if not source_label or source_label != target_label:
        return None
    return {
        "source_target_kind": "subsection",
        "source_target_label": source_label,
        "matched_instruction": match.group(0),
    }


def reclassify_word_level_structural_subsection_omission(
    *,
    effect: UKEffectRecord,
    curr_action: str,
    content_ir: dict[str, Any] | None,
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTextReclassificationResult:
    detail = _word_level_structural_subsection_omission(
        effect_type=effect.effect_type,
        extracted_text=extracted_text,
        target=target,
    )
    if detail is None:
        return UKTextReclassificationResult(curr_action=curr_action, content_ir=content_ir, detail=None)

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_word_omission_structural_subsection_repeal_reclassified",
        family="lowering_normalization",
        reason_code="word_level_feed_row_explicitly_omits_target_subsection",
        reason=(
            "UK effect feed labels the row as word-level omission, but "
            "the affecting source explicitly omits the exact affected subsection"
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            **detail,
        },
    )
    return UKTextReclassificationResult(curr_action="repeal", content_ir=None, detail=detail)


_WORD_LEVEL_STRUCTURAL_CHILD_SUBSTITUTION_RE = re.compile(
    r"\bfor\s+(?:the\s+)?"
    r"(?P<source_kind>sub-?paragraph|paragraph|subsection|item)\s*"
    r"\(\s*(?P<label>[0-9A-Za-z]+)\s*\)\s+"
    r"substitute\s*[—–-]\s*(?P<payload>.+?)\s*$",
    flags=re.I | re.S,
)


def _normalize_child_substitution_source_kind(text: str) -> str:
    normalized = re.sub(r"[^a-z]+", "", str(text or "").lower())
    if normalized == "subparagraph":
        return "subparagraph"
    return normalized


def _word_level_structural_child_substitution(
    *,
    effect_type: str,
    extracted_text: str | None,
    target: LegalAddress,
) -> tuple[dict[str, str], LegalAddress | None] | None:
    """Identify word-level feed rows whose source replaces the exact child unit."""
    effect_type_norm = (effect_type or "").strip().lower()
    if effect_type_norm not in {"words substituted", "word substituted"}:
        return None
    target_kind = str(_addr_leaf_kind(target) or "").lower()
    if target_kind not in {"subsection", "paragraph", "subparagraph", "item"}:
        return None
    target_label = _clean_num(_addr_leaf_label(target) or "")
    if not target_label:
        return None
    text = " ".join((extracted_text or "").split()).strip()
    if not text:
        return None
    if _DEFINITION_CONTEXT_RE.search(text) is not None:
        return None
    match = _WORD_LEVEL_STRUCTURAL_CHILD_SUBSTITUTION_RE.search(text)
    if match is None:
        return None
    source_kind = _normalize_child_substitution_source_kind(match.group("source_kind"))
    source_label = _clean_num(match.group("label"))
    payload = " ".join(match.group("payload").split()).strip()
    payload = re.sub(rf"^\s*{re.escape(source_label)}\s+", "", payload, count=1).strip()
    payload = re.sub(r"\s*;\s*$", "", payload).strip()
    payload = re.sub(r"\s+\.$", "", payload).strip()
    if not payload:
        return None
    detail = {
        "source_target_kind": source_kind,
        "source_target_label": source_label,
        "matched_instruction": match.group(0),
        "payload_text": payload,
    }
    if source_kind == target_kind and source_label == target_label:
        return detail, None
    if target_kind == "subsection" and source_kind == "paragraph":
        refined_target = dc_replace(
            target,
            path=(*target.path, ("paragraph", source_label)),
            special=None,
        )
        return {
            **detail,
            "source_parent_kind": target_kind,
            "source_parent_label": target_label,
            "target_refinement": "effect_parent_plus_source_child",
            "refined_target": legal_address_identity_token(refined_target),
        }, refined_target
    return None


def reclassify_word_level_structural_child_substitution(
    *,
    effect: UKEffectRecord,
    curr_action: str,
    content_ir: dict[str, Any] | None,
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTextReclassificationResult:
    if curr_action != "replace":
        return UKTextReclassificationResult(curr_action=curr_action, content_ir=content_ir, detail=None)
    result = _word_level_structural_child_substitution(
        effect_type=effect.effect_type,
        extracted_text=extracted_text,
        target=target,
    )
    if result is None:
        return UKTextReclassificationResult(curr_action=curr_action, content_ir=content_ir, detail=None)
    detail, refined_target = result
    target_for_payload = refined_target if refined_target is not None else target
    target_kind = str(_addr_leaf_kind(target_for_payload) or "")
    target_label = str(_addr_leaf_label(target_for_payload) or "")
    parent_refinement = refined_target is not None
    rule_id = (
        UK_EFFECT_WORD_SUBSTITUTION_PARENT_CHILD_REPLACEMENT_RULE_ID
        if parent_refinement
        else UK_EFFECT_WORD_SUBSTITUTION_STRUCTURAL_CHILD_REPLACEMENT_RULE_ID
    )
    reason_code = (
        "word_level_feed_parent_row_source_substitutes_child"
        if parent_refinement
        else "word_level_feed_row_explicitly_substitutes_target_child"
    )
    reason = (
        "UK effect feed labels the row as word-level substitution and names a "
        "parent target, but the affecting source explicitly substitutes a "
        "labelled child provision; lowering refines the target to that child "
        "before emitting a structural replacement."
        if parent_refinement
        else (
            "UK effect feed labels the row as word-level substitution, but "
            "the affecting source explicitly substitutes the exact affected "
            "child provision with a labelled structural payload."
        )
    )
    lowered_content_ir = {
        "kind": target_kind,
        "label": target_label,
        "text": detail["payload_text"],
        "attrs": {
            "source_rule_id": rule_id,
            "source_target_kind": detail["source_target_kind"],
            "source_target_label": detail["source_target_label"],
        },
        "children": [],
    }
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=rule_id,
        family="target_resolution_recovery" if parent_refinement else "lowering_normalization",
        reason_code=reason_code,
        reason=reason,
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "refined_target": (
                legal_address_identity_token(refined_target)
                if refined_target is not None
                else ""
            ),
            **detail,
        },
    )
    return UKTextReclassificationResult(
        curr_action="replace",
        content_ir=lowered_content_ir,
        detail=detail,
        target=refined_target,
    )


def _empty_effect_type_as_if_words_omitted(text: str) -> bool:
    norm = " ".join(str(text or "").split()).lower()
    if not norm:
        return False
    return (
        "shall have effect" in norm
        and "as if" in norm
        and re.search(r"\bwords?\b", norm) is not None
        and re.search(r"\b(?:were|was)\s+omitted\b", norm) is not None
    )


_DOUBLE_QUOTED_FRAGMENT_RE = compile_classifier_regex(r'["\u201c]([^"\u201d]+)["\u201d]', classifier_id="uk_legislation.source_text_reclassifications.double_quoted_fragment_re", enable_prefilter=True)
_CHILD_QUALIFIED_WORD_OMISSION_RE = re.compile(
    r"^\s*(|(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? |(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? (?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? )"
    r"the\s+words?\s+[\"\u201c](?P<fragment>.*?)[\"\u201d]\s+"
    r"in\s+(?P<child_kind>paragraph|sub-?paragraph|subsection|section)\s+"
    r"\(?(?P<child_label>[0-9A-Za-z]+)\)?\s*,?\s*(?:and)?\s*\.?\s*$",
    flags=re.I | re.S,
)
_PREFIX_SUBSECTION_PARAGRAPH_WORD_OMISSION_RE = re.compile(
    r"^\s*(|(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? |(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? (?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? )"
    r"in\s+(?P<parent_kind>subsection|sub-?paragraph)\s+\(\s*(?P<parent_label>[0-9A-Za-z]+)\s*\)"
    r"\s*\(\s*(?P<child_label>[0-9A-Za-z]+)\s*\)\s*,?\s+"
    r"the\s+words?\s+[\"\u201c](?P<fragment>.*?)[\"\u201d]\s*,?\s*(?:and)?\s*\.?\s*$",
    flags=re.I | re.S,
)
_PREFIX_CHILD_WORD_OMISSION_RE = re.compile(
    r"^\s*(|(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? |(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? (?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? )"
    r"in\s+(?P<child_kind>subsection|paragraph|sub-?paragraph)\s+\(\s*(?P<child_label>[0-9A-Za-z]+)\s*\)"
    r"\s*,?\s+the\s+words?\s+[\"\u201c](?P<fragment>.*?)[\"\u201d]\s*,?\s*(?:and)?\s*;?\s*\.?\s*$",
    flags=re.I | re.S,
)
_PREFIX_SECTION_WORD_OMISSION_RE = re.compile(
    r"^\s*(|(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? |(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? (?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? )"
    r"in\s+section\s+(?P<section_label>[0-9]+[A-Za-z]?)"
    r"(\((?P<subsection_label>[0-9A-Za-z]+)\)|),? "
    r"(|the words? )[\"\u201c](?P<fragment>.*?)[\"\u201d]\s*,?\s*(?:and)?\s*;?\s*\.?\s*$",
    flags=re.I | re.S,
)
_PREFIX_SUBSECTION_CONJOINED_PARAGRAPH_WORD_OMISSION_RE = re.compile(
    r"^\s*(|(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? |(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? (?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? )"
    r"in\s+subsection\s+\(\s*(?P<subsection_label>[0-9A-Za-z]+)\s*\)\s*,?\s+"
    r"paragraph\s+\(\s*(?P<other_paragraph_label>[0-9A-Za-z]+)\s*\)\s+and\s+"
    r"in\s+paragraph\s+\(\s*(?P<paragraph_label>[0-9A-Za-z]+)\s*\)\s+"
    r"the\s+words?\s+[\"\u201c](?P<fragment>.*?)[\"\u201d]\s+"
    r"(?:shall\s+cease\s+to\s+have\s+effect|(?:are|is)\s+(?:omitted|repealed))\s*\.?\s*$",
    flags=re.I | re.S,
)
_CHILD_QUALIFIED_FINAL_WORD_OMISSION_RE = re.compile(
    r"^\s*(|(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? |(?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? (?:[0-9A-Za-z]+|[ivxlcdm]+)[.)]? )"
    r"(?:omit\s+)?(|the )(?:word )?[\"\u201c](?P<fragment>.*?)[\"\u201d]\s+"
    r"at\s+the\s+end\s+of\s+"
    r"(?P<child_kind>paragraph|sub-?paragraph|subsection|section)\s+"
    r"\(?(?P<child_label>[0-9A-Za-z]+)\)?\s*,?\s*(?:and)?\s*;?\s*\.?\s*$",
    flags=re.I | re.S,
)

UK_EFFECT_CHILD_QUALIFIED_FINAL_WORD_OMISSION_TARGET_REFINED_RULE_ID = (
    "uk_effect_child_qualified_final_word_omission_target_refined"
)


def _quote_only_omission_payload_match(extracted_text: str) -> str | None:
    """Return a quoted deletion fragment when the payload contains no instruction text."""
    normalized = " ".join((extracted_text or "").split())
    if not normalized:
        return None
    matches = list(_DOUBLE_QUOTED_FRAGMENT_RE.finditer(normalized))
    if len(matches) != 1:
        return None
    match = matches[0]
    residue = (normalized[: match.start()] + normalized[match.end() :]).strip()
    residue = re.sub(r"^(?:[ivxlcdm]+|[a-z]|\d+)[.)]?\s*", "", residue, flags=re.I)
    residue = residue.strip(" \t\r\n,;.")
    if residue.lower() not in {"", "and", "or"}:
        return None
    fragment = " ".join(match.group(1).split()).strip()
    return fragment or None


def _child_qualified_word_omission_payload_match(
    *,
    effect_type: str,
    extracted_text: str | None,
    target: LegalAddress,
) -> dict[str, str] | None:
    """Return a deletion fragment when source names the exact affected child."""
    effect_type_norm = (effect_type or "").strip().lower()
    if effect_type_norm not in {"words omitted", "word omitted", "words repealed", "word repealed"}:
        return None
    normalized = " ".join((extracted_text or "").split()).strip()
    if not normalized:
        return None
    match = _CHILD_QUALIFIED_WORD_OMISSION_RE.match(normalized)
    if match is None:
        match = _PREFIX_SUBSECTION_PARAGRAPH_WORD_OMISSION_RE.match(normalized)
        if match is not None:
            parent_kind = match.group("parent_kind").replace("-", "").lower()
            parent_kind = "subparagraph" if parent_kind == "subparagraph" else parent_kind
            child_kind = "item" if parent_kind == "subparagraph" else "paragraph"
            parent_label = _source_child_label(match.group("parent_label"))
            child_label = _source_child_label(match.group("child_label"))
            target_path = tuple(target.path or ())
            target_parent_kind = target_path[-2][0] if len(target_path) >= 2 else ""
            target_parent_label = _source_child_label(target_path[-2][1]) if len(target_path) >= 2 else ""
            target_kind = _addr_leaf_kind(target)
            target_label = _source_child_label(_addr_leaf_label(target) or "")
            if (
                target_parent_kind != parent_kind
                or target_parent_label != parent_label
                or target_kind != child_kind
                or target_label != child_label
            ):
                return None
            fragment = " ".join(match.group("fragment").split()).strip()
            if not fragment:
                return None
            return {
                "fragment": fragment,
                "source_child_kind": child_kind,
                "source_child_label": child_label,
                "source_parent_kind": parent_kind,
                "source_parent_label": parent_label,
                "matched_instruction": match.group(0),
            }
    if match is None:
        match = _PREFIX_CHILD_WORD_OMISSION_RE.match(normalized)
        if match is not None:
            child_kind = match.group("child_kind").replace("-", "").lower()
            child_kind = "subparagraph" if child_kind == "subparagraph" else child_kind
            child_label = _source_child_label(match.group("child_label"))
            target_kind = _addr_leaf_kind(target)
            target_label = _source_child_label(_addr_leaf_label(target) or "")
            if target_kind != child_kind or target_label != child_label:
                return None
            fragment = " ".join(match.group("fragment").split()).strip()
            if not fragment:
                return None
            return {
                "fragment": fragment,
                "source_child_kind": child_kind,
                "source_child_label": child_label,
                "matched_instruction": match.group(0),
            }
    if match is None:
        match = _PREFIX_SECTION_WORD_OMISSION_RE.match(normalized)
        if match is not None:
            section_label = _source_child_label(match.group("section_label"))
            subsection_label = _source_child_label(match.group("subsection_label") or "")
            target_path = tuple(target.path or ())
            target_kind = _addr_leaf_kind(target)
            target_label = _source_child_label(_addr_leaf_label(target) or "")
            if subsection_label:
                target_parent_kind = target_path[-2][0] if len(target_path) >= 2 else ""
                target_parent_label = (
                    _source_child_label(target_path[-2][1]) if len(target_path) >= 2 else ""
                )
                if (
                    target_parent_kind != "section"
                    or target_parent_label != section_label
                    or target_kind != "subsection"
                    or target_label != subsection_label
                ):
                    return None
                source_kind = "subsection"
                source_label = subsection_label
            else:
                if target_kind != "section" or target_label != section_label:
                    return None
                source_kind = "section"
                source_label = section_label
            fragment = " ".join(match.group("fragment").split()).strip()
            if not fragment:
                return None
            return {
                "fragment": fragment,
                "source_child_kind": source_kind,
                "source_child_label": source_label,
                "source_section_label": section_label,
                "matched_instruction": match.group(0),
            }
    if match is None:
        match = _PREFIX_SUBSECTION_CONJOINED_PARAGRAPH_WORD_OMISSION_RE.match(normalized)
        if match is not None:
            subsection_label = _source_child_label(match.group("subsection_label"))
            paragraph_label = _source_child_label(match.group("paragraph_label"))
            target_path = tuple(target.path or ())
            target_parent_kind = target_path[-2][0] if len(target_path) >= 2 else ""
            target_parent_label = _source_child_label(target_path[-2][1]) if len(target_path) >= 2 else ""
            target_kind = _addr_leaf_kind(target)
            target_label = _source_child_label(_addr_leaf_label(target) or "")
            if (
                target_parent_kind != "subsection"
                or target_parent_label != subsection_label
                or target_kind != "paragraph"
                or target_label != paragraph_label
            ):
                return None
            fragment = " ".join(match.group("fragment").split()).strip()
            if not fragment:
                return None
            return {
                "fragment": fragment,
                "source_child_kind": "paragraph",
                "source_child_label": paragraph_label,
                "source_parent_kind": "subsection",
                "source_parent_label": subsection_label,
                "source_sibling_label": _source_child_label(match.group("other_paragraph_label")),
                "matched_instruction": match.group(0),
            }
    if match is None:
        return None
    source_kind = match.group("child_kind").replace("-", "").lower()
    source_kind = "subparagraph" if source_kind == "subparagraph" else source_kind
    source_label = _source_child_label(match.group("child_label"))
    target_kind = _addr_leaf_kind(target)
    target_label = _source_child_label(_addr_leaf_label(target) or "")
    if source_kind != target_kind or not source_label or source_label != target_label:
        return None
    fragment = " ".join(match.group("fragment").split()).strip()
    if not fragment:
        return None
    return {
        "fragment": fragment,
        "source_child_kind": source_kind,
        "source_child_label": source_label,
        "matched_instruction": match.group(0),
    }


def _child_qualified_final_word_omission_payload_match(
    *,
    effect_type: str,
    extracted_text: str | None,
    target: LegalAddress,
) -> dict[str, str] | None:
    """Return a final-occurrence deletion when source names the exact affected child."""
    effect_type_norm = (effect_type or "").strip().lower()
    if effect_type_norm not in {"words omitted", "word omitted", "words repealed", "word repealed"}:
        return None
    normalized = " ".join((extracted_text or "").split()).strip()
    if not normalized:
        return None
    match = _CHILD_QUALIFIED_FINAL_WORD_OMISSION_RE.match(normalized)
    if match is None:
        return None
    source_kind = match.group("child_kind").replace("-", "").lower()
    source_kind = "subparagraph" if source_kind == "subparagraph" else source_kind
    source_label = _source_child_label(match.group("child_label"))
    target_kind = _addr_leaf_kind(target)
    target_label = _source_child_label(_addr_leaf_label(target) or "")
    source_target_kind_matches = source_kind == target_kind
    source_target_kind_is_refinable = (
        source_kind == "paragraph"
        and target_kind == "subsection"
        and len(target.path) >= 2
        and target.path[-2][0] == "section"
    )
    # UK schedule drafting often calls a lettered item under a numbered
    # subparagraph a ``paragraph (a)`` in the amendment instruction, while the
    # enacted IR carries that same node as ``item:a``.  Admit this only when
    # the parent is an explicit subparagraph and the labels agree; it is a
    # source-witnessed kind alias, not a broad parent/child fallback.
    source_target_kind_is_schedule_item_alias = (
        source_kind == "paragraph"
        and target_kind == "item"
        and len(target.path) >= 2
        and target.path[-2][0] == "subparagraph"
    )
    if (
        not source_target_kind_matches
        and not source_target_kind_is_refinable
        and not source_target_kind_is_schedule_item_alias
    ) or not source_label or source_label != target_label:
        return None
    fragment = " ".join(match.group("fragment").split()).strip()
    if not fragment:
        return None
    return {
        "fragment": fragment,
        "source_child_kind": source_kind,
        "source_child_label": source_label,
        "source_target_kind_alias": (
            "item" if source_target_kind_is_schedule_item_alias else ""
        ),
        "matched_instruction": match.group(0),
    }


def _refine_child_qualified_final_word_omission_target(
    *,
    target: LegalAddress,
    omission: dict[str, str],
) -> LegalAddress | None:
    """Refine a one-parenthetical section target when source names a paragraph.

    UK section bodies commonly carry lettered paragraphs directly under the
    section (for example ``s. 103ZA(d)``).  The generic citation parser keeps a
    one-parenthetical target at the subsection waist, so an explicit source
    phrase ``paragraph (d)`` is the typed evidence that changes only that leaf
    kind.  The refinement is deliberately narrow: section → one-letter
    subsection, source paragraph with the same label.  Any other shape remains
    unresolved rather than broadening the target.
    """
    source_kind = str(omission.get("source_child_kind") or "").strip().lower()
    source_label = _source_child_label(str(omission.get("source_child_label") or ""))
    if source_kind != "paragraph" or not source_label:
        return None
    if len(target.path) < 2 or target.path[-2][0] != "section":
        return None
    target_kind, target_label = target.path[-1]
    if target_kind != "subsection" or _source_child_label(target_label) != source_label:
        return None
    refined_path = (*target.path[:-1], ("paragraph", source_label))
    refined_ordinals = tuple(
        (index, ordinal)
        for index, ordinal in target.ordinals
        if index < len(target.path) - 1
    )
    return LegalAddress(
        path=refined_path,
        special=target.special,
        ordinals=refined_ordinals,
        root=target.root,
    )


def _source_child_label(label: str) -> str:
    return str(label or "").strip().strip("()").lower()


def source_claims_child_qualified_word_omission(
    *,
    effect_type: str,
    extracted_text: str | None,
) -> bool:
    """Return true when source text explicitly scopes a word omission to a child."""
    effect_type_norm = (effect_type or "").strip().lower()
    if effect_type_norm not in {"words omitted", "word omitted", "words repealed", "word repealed"}:
        return False
    normalized = " ".join((extracted_text or "").split()).strip()
    if not normalized:
        return False
    return any(
        pattern.match(normalized) is not None
        for pattern in (
            _CHILD_QUALIFIED_WORD_OMISSION_RE,
            _PREFIX_SUBSECTION_PARAGRAPH_WORD_OMISSION_RE,
            _PREFIX_CHILD_WORD_OMISSION_RE,
            _PREFIX_SECTION_WORD_OMISSION_RE,
            _PREFIX_SUBSECTION_CONJOINED_PARAGRAPH_WORD_OMISSION_RE,
            _CHILD_QUALIFIED_FINAL_WORD_OMISSION_RE,
        )
    )


SOURCE_FOLLOWING_ANCHOR_STRUCTURED_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bfor\s+the\s+words\s+(?:following|after)\s+[“\"'‘](?P<anchor>.*?)[”\"'’]\s+"
    r"substitute\b",
    flags=re.I | re.S,
          classifier_id="uk_legislation.source_text_reclassifications.source_following_anchor_structured_substitution_re",
          enable_prefilter=True,
)
SOURCE_FROM_ANCHOR_STRUCTURED_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bfor\s+the\s+words\s+from\s+[“\"'‘](?P<anchor>.*?)[”\"'’]\s+"
    r"to\s+the\s+end\b.+?\bsubstitute\b",
    flags=re.I | re.S,
          classifier_id="uk_legislation.source_text_reclassifications.source_from_anchor_structured_substitution_re",
          enable_prefilter=True,
)


def source_following_anchor_structured_substitution_anchor(source_text: str) -> str:
    text = str(source_text or "")
    if not text:
        return ""
    match = SOURCE_FOLLOWING_ANCHOR_STRUCTURED_SUBSTITUTION_RE.search(text)
    if match is None:
        return ""
    return " ".join(match.group("anchor").split()).strip()


def source_structured_tail_substitution_trim_selector(
    source_text: str,
) -> StructuredTailSubstitutionTrimSelector:
    """Return replay selector, anchor, and range mode for source-carried children."""
    text = str(source_text or "")
    if not text:
        return StructuredTailSubstitutionTrimSelector("", "", "")
    from_match = SOURCE_FROM_ANCHOR_STRUCTURED_SUBSTITUTION_RE.search(text)
    if from_match is not None:
        anchor = " ".join(from_match.group("anchor").split()).strip()
        if anchor:
            return StructuredTailSubstitutionTrimSelector(
                f"TEXT_FROM_{anchor}_TO_END",
                anchor,
                "from_quoted_text_to_end",
            )
    following_match = SOURCE_FOLLOWING_ANCHOR_STRUCTURED_SUBSTITUTION_RE.search(text)
    if following_match is None:
        return StructuredTailSubstitutionTrimSelector("", "", "")
    anchor = " ".join(following_match.group("anchor").split()).strip()
    if not anchor:
        return StructuredTailSubstitutionTrimSelector("", "", "")
    return StructuredTailSubstitutionTrimSelector(
        f"TEXT_AFTER_{anchor}_TO_END",
        anchor,
        "after_quoted_text_to_end",
    )


_DEFINITION_LIST_OMISSION_CONTEXT_RE = compile_classifier_regex(
    r"(?:^|\b)omit\s+(|the\s+)definitions?\s+of(?:\b|[\u2014-])",
    flags=re.I,
          classifier_id="uk_legislation.source_text_reclassifications.definition_list_omission_context_re",
          enable_prefilter=True,
)


def _quote_only_definition_list_omission_payload_match(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> QuoteOnlyDefinitionListOmissionPayload | None:
    """Return a definition term inherited from a parent definition-list omission."""
    fragment = _quote_only_omission_payload_match(extracted_text or "")
    if not fragment:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        ancestor_text = _instruction_text_before_amendment_container(ancestor)
        if _DEFINITION_LIST_OMISSION_CONTEXT_RE.search(ancestor_text):
            source_parent_id = str(ancestor.get("id") or "")
            if not source_parent_id:
                source_parent_id = next(
                    (str(candidate.get("id")) for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")),
                    "",
                )
            return QuoteOnlyDefinitionListOmissionPayload(
                definition_term=fragment,
                source_parent_id=source_parent_id,
            )
    return None


def lower_quote_only_word_omission(
    *,
    effect: UKEffectRecord,
    effect_type: str,
    curr_action: str,
    content_ir: dict[str, Any] | None,
    is_word_level: bool,
    targets_str: list[str],
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKQuoteOnlyOmissionLowering:
    if not (
        is_word_level
        and effect_type in {"words omitted", "word omitted", "words repealed", "word repealed"}
        and len(targets_str) == 1
    ):
        return UKQuoteOnlyOmissionLowering(
            applied=False,
            curr_action=curr_action,
            content_ir=content_ir,
            fragment_subs=None,
            op_text_match=None,
            op_text_replacement=None,
        )

    child_qualified_omission = _child_qualified_word_omission_payload_match(
        effect_type=effect_type,
        extracted_text=extracted_text,
        target=target,
    )
    if child_qualified_omission is not None:
        op_text_match = child_qualified_omission["fragment"]
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_child_qualified_word_omission_text_patch",
            family="text_rewrite_lowering",
            reason_code="word_omission_payload_names_exact_child_target",
            reason=(
                "UK word-level omission source row quotes the deleted words and "
                "names the exact child already selected by the effect feed; "
                "lowering uses the feed action and target without widening scope."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                **child_qualified_omission,
            },
        )
        return UKQuoteOnlyOmissionLowering(
            applied=True,
            curr_action="text_repeal",
            content_ir=None,
            fragment_subs=[
                {
                    "original": op_text_match,
                    "replacement": "",
                    "rule_id": "uk_effect_child_qualified_word_omission_text_patch",
                }
            ],
            op_text_match=op_text_match,
            op_text_replacement="",
        )

    child_qualified_final_omission = _child_qualified_final_word_omission_payload_match(
        effect_type=effect_type,
        extracted_text=extracted_text,
        target=target,
    )
    if child_qualified_final_omission is not None:
        op_text_match = child_qualified_final_omission["fragment"]
        refined_target = _refine_child_qualified_final_word_omission_target(
            target=target,
            omission=child_qualified_final_omission,
        )
        omission_target = refined_target or target
        source_target_kind_alias = str(
            child_qualified_final_omission.get("source_target_kind_alias") or ""
        )
        if refined_target is not None or source_target_kind_alias:
            is_schedule_item_alias = source_target_kind_alias == "item"
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_EFFECT_CHILD_QUALIFIED_FINAL_WORD_OMISSION_TARGET_REFINED_RULE_ID,
                family="target_resolution_recovery",
                reason_code=(
                    "source_explicit_paragraph_matches_schedule_item_target_alias"
                    if is_schedule_item_alias
                    else "source_explicit_paragraph_refines_one_parenthetical_section_target"
                ),
                reason=(

                        "UK schedule source calls a lettered item a paragraph; "
                        "the explicit subparagraph parent and label agreement "
                        "bind the existing item target without widening scope."
                        if is_schedule_item_alias
                        else "UK source explicitly names a paragraph child while the "
                        "generic citation parser represented the one-parenthetical "
                        "section target at subsection level; lowering replaces only "
                        "that leaf kind after exact-label agreement."

                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "original_target": legal_address_identity_token(target),
                    "refined_target": (
                        legal_address_identity_token(refined_target)
                        if refined_target is not None
                        else ""
                    ),
                    "source_child_kind": child_qualified_final_omission.get(
                        "source_child_kind", ""
                    ),
                    "source_child_label": child_qualified_final_omission.get(
                        "source_child_label", ""
                    ),
                },
            )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_child_qualified_final_word_omission_text_patch",
            family="text_rewrite_lowering",
            reason_code="word_omission_payload_names_exact_child_target_and_final_occurrence",
            reason=(
                "UK word-level omission source row quotes the deleted final word "
                "and names the exact child already selected by the effect feed; "
                "lowering uses a final-occurrence text patch without widening scope."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(omission_target),
                "original_target": legal_address_identity_token(target),
                "occurrence": -1,
                **child_qualified_final_omission,
            },
        )
        return UKQuoteOnlyOmissionLowering(
            applied=True,
            curr_action="text_repeal",
            content_ir=None,
            fragment_subs=[
                {
                    "original": op_text_match,
                    "replacement": "",
                    "occurrence": "-1",
                    "rule_id": "uk_effect_child_qualified_final_word_omission_text_patch",
                }
            ],
            op_text_match=op_text_match,
            op_text_replacement="",
            op_text_occurrence=-1,
            target=omission_target,
        )

    quote_only_definition_omission = _quote_only_definition_list_omission_payload_match(
        extracted_el=extracted_el,
        source_root=source_root,
        extracted_text=extracted_text,
    )
    if quote_only_definition_omission is not None:
        op_text_match = (
            f"TEXT_DEFINITION_ENTRY_{quote_only_definition_omission.definition_term}"
        )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_quote_only_definition_list_omission_text_patch",
            family="text_rewrite_lowering",
            reason_code="quote_only_payload_in_parent_definition_omission_list",
            reason=(
                "UK word-level omission source row contains only a quoted "
                "definition term, and its parent source instruction explicitly "
                "omits definitions; lowering preserves a bounded definition-entry "
                "selector instead of deleting every phrase occurrence."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "definition_term": quote_only_definition_omission.definition_term,
                "source_parent_id": quote_only_definition_omission.source_parent_id,
            },
        )
        return UKQuoteOnlyOmissionLowering(
            applied=True,
            curr_action="text_repeal",
            content_ir=None,
            fragment_subs=[
                {
                    "original": op_text_match,
                    "replacement": "",
                    "rule_id": "uk_effect_quote_only_definition_list_omission_text_patch",
                }
            ],
            op_text_match=op_text_match,
            op_text_replacement="",
        )

    quote_only_omission = _quote_only_omission_payload_match(extracted_text or "")
    if not quote_only_omission:
        return UKQuoteOnlyOmissionLowering(
            applied=False,
            curr_action=curr_action,
            content_ir=content_ir,
            fragment_subs=None,
            op_text_match=None,
            op_text_replacement=None,
        )
    return UKQuoteOnlyOmissionLowering(
        applied=True,
        curr_action="text_repeal",
        content_ir=None,
        fragment_subs=[
            {
                "original": quote_only_omission,
                "replacement": "",
                "rule_id": "uk_effect_quote_only_omission_payload_text_patch",
            }
        ],
        op_text_match=quote_only_omission,
        op_text_replacement="",
    )


# Compiled at module scope per §1.11.  Site #7 (census): greedy .* between
# two anchors in _source_parent_application_modification_context — bound to
# .{0,400}? (lazy).  IGNORECASE set via flag argument.  Fast-guard: "shall"
# is required by the first anchor; "modification" is required by the terminal.
# context_norm may be long (ancestor instruction text from source XML).
_SHALL_APPLY_MODIFICATION_THAT_RE = compile_classifier_regex(
    r"\bshall\s+apply\b.{0,400}?"
    r"\bsubject\s+to\s+(|the )modification\s+that\b",
    re.I,
    classifier_id="uk_legislation.source_text_reclassifications.shall_apply_modification_that_re",
    enable_prefilter=True,
)


def _source_parent_application_modification_context(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
) -> str:
    if extracted_el is None or _tag(extracted_el) not in {"BlockAmendment", "InlineAmendment"}:
        return ""
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    for ancestor in ancestors:
        context_text = _instruction_text_before_amendment_container(ancestor)
        context_norm = " ".join(context_text.split()).strip()
        if not context_norm:
            continue
        # Fast-guards before bounded-regex (§1.11).
        context_lower = context_norm.lower()
        if "shall" not in context_lower or "modification" not in context_lower:
            continue
        if _SHALL_APPLY_MODIFICATION_THAT_RE.search(context_norm):
            return context_norm
    return ""


def _empty_effect_type_commencement_source(text: str) -> bool:
    normalized = " ".join((text or "").split()).strip().lower()
    if not normalized:
        return False
    return bool(re.search(r"\bshall\s+come\s+into\s+force\b|\bcomes?\s+into\s+force\b", normalized))


# "Incorporation of enactments" articles in SI Orders (e.g. railway/transport
# works orders) read "The following provisions of [the Act] shall be
# incorporated in this Order:— section X (...); section Y (...), except for the
# words from '...' to the end; ...". This is the Order pulling named host
# provisions *into the Order's own scheme* (an application/incorporation of
# enactments), not an amendment of the host Act. It must never be lowered to a
# structural mutation of the host provisions. The leading "from '...' to the
# end" caveats in such lists otherwise false-match the range-substitution
# heuristic and overwrite host bodies with the Order's incorporation prose.
_INCORPORATION_OF_ENACTMENTS_RE = compile_classifier_regex(
    r"\bshall\s+be\s+incorporated\s+(?:with|in|into)\b",
    flags=re.I,
          classifier_id="uk_legislation.source_text_reclassifications.incorporation_of_enactments_re",
          enable_prefilter=True,
)


def _empty_effect_type_incorporation_of_enactments_source(text: str) -> bool:
    """Return True for an Order's "shall be incorporated" enactments-uptake clause."""
    normalized = " ".join((text or "").split()).strip()
    if not normalized:
        return False
    # Fast substring guard before the bounded regex (§1.11).
    if "incorporated" not in normalized.lower():
        return False
    return bool(_INCORPORATION_OF_ENACTMENTS_RE.search(normalized))


_EXTERNAL_ACT_TARGET_RE = compile_classifier_regex(
    r"\bto\s+the\s+(?P<title>[A-Z][^.;]*?\bAct\s+(?:1[0-9]{3}|20[0-9]{2}))\b",
    flags=re.I,
          classifier_id="uk_legislation.source_text_reclassifications.external_act_target_re",
          enable_prefilter=True,
)
_PARTIAL_WHOLE_ACT_REPEAL_RE = compile_classifier_regex(
    r"\b(|the )whole Act \(other than (?P<exceptions>[^)]{1,500})\) is repealed\b",
    flags=re.I,
          classifier_id="uk_legislation.source_text_reclassifications.partial_whole_act_repeal_re",
          enable_prefilter=True,
)


def _external_act_target_from_source_text(extracted_text: str | None) -> str:
    """Return an external Act title named as the amendment target, if obvious."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return ""
    match = _EXTERNAL_ACT_TARGET_RE.search(text)
    if match is None:
        return ""
    title = " ".join(match.group("title").split()).strip(" ,")
    if not title or title.lower().startswith("this act"):
        return ""
    return title


def _partial_whole_act_repeal_exceptions(extracted_text: str | None) -> str:
    """Return exception text for unsupported whole-Act partial repeal, if explicit."""
    text = " ".join((extracted_text or "").split())
    if not text:
        return ""
    match = _PARTIAL_WHOLE_ACT_REPEAL_RE.search(text)
    if match is None:
        return ""
    exceptions = " ".join(match.group("exceptions").split()).strip(" ,;")
    return exceptions
