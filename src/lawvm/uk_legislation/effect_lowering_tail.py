"""Post-loop helpers for UK effect lowering."""

from __future__ import annotations

from dataclasses import dataclass, replace as dc_replace
import re
from lxml import etree as ET
from typing import Any, Optional

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.canonicalize import canonicalize_uk_address
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.provision_extractor import (
    _instruction_text_before_amendment_container,
)
from lawvm.uk_legislation.source_parent_payloads import (
    UK_SOURCE_PARENT_AT_END_ADDED_PAYLOAD_RULE_ID as _UK_SOURCE_PARENT_AT_END_ADDED_PAYLOAD_RULE_ID,
    UK_SOURCE_PARENT_SUBSTITUTION_RANGE_PAYLOAD_RULE_ID as _UK_SOURCE_PARENT_SUBSTITUTION_RANGE_PAYLOAD_RULE_ID,
)
from lawvm.uk_legislation.source_context import (
    _source_ancestor_chain,
    _source_text_before_extracted_child,
)
from lawvm.uk_legislation.table_selectors import (
    _uk_source_parent_table_entry_following_replacement_context,
)
from lawvm.uk_legislation.source_definition_fragments import (
    _looks_like_definition_entry_payload,
    _looks_like_appropriate_place_definition_entry_insert_text,
    _source_parent_appropriate_place_definition_entry_insert_context,
)
from lawvm.uk_legislation.source_payload_elaboration import (
    _extract_crossheading_payload_from_extracted,
)
from lawvm.uk_legislation.heading_facets import (
    UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
    _crossheading_structural_insert_fragment,
    _is_crossheading_ref,
    _is_crossheading_only_ref,
)
from lawvm.uk_legislation.specified_provisions import (
    target_appears_in_specified_provisions_preview,
)
from lawvm.uk_legislation.target_parser import _parse_affected_target
from lawvm.uk_legislation.target_anchors import (
    _fallback_target_eid,
    _source_after_insertion_anchor,
    _source_before_insertion_anchor,
)
from lawvm.uk_legislation.witness_builders import (
    _uk_insertion_anchor_witness,
    _uk_target_expansion_witness,
    _uk_temporal_group_id,
)
from lawvm.uk_legislation.witness_sidecars import (
    _payload_with_rewrite_witness,
    _uk_lowered_op_provenance_tags,
)
from lawvm.uk_legislation.witnesses import (
    UKEffectWitness,
    UKLoweredOperationWitness,
    UKProvisionExtractionWitness,
)
from lawvm.uk_legislation.uk_grafter import _clean_num
from lawvm.uk_legislation.xml_helpers import _tag


@dataclass(frozen=True)
class UKInsertionAnchorContext:
    preceding_eid: Optional[str]
    preceding_eid_source: str
    following_eid: Optional[str]
    following_eid_source: Optional[str]
    used_chained_insert_anchor: bool


@dataclass(frozen=True)
class UnloweredOverlapSourceShapeClassification:
    rule_id: str
    family: str
    reason_code: str
    reason: str


_PRE_TARGET_OVERLAP_REJECTION_RULE_IDS = frozenset(
    {
        "uk_effect_multi_enactment_specified_provisions_text_patch_rejected",
    }
)


def source_shape_blocks_before_text_patch_lowering(
    extracted_text: Optional[str],
    original_targets_str: list[str],
) -> bool:
    """Return True when source shape is ambiguous even if a text parser succeeds."""
    source_shape_classification = _unlowered_overlap_source_shape_classification(
        extracted_text,
        original_targets_str,
    )
    if (
        source_shape_classification.rule_id
        == "uk_effect_multi_enactment_specified_provisions_text_patch_rejected"
        and _multi_enactment_specified_target_membership_proved(
            extracted_text=extracted_text,
            original_targets_str=original_targets_str,
        )
    ):
        return False
    return source_shape_classification.rule_id in _PRE_TARGET_OVERLAP_REJECTION_RULE_IDS


def _multi_enactment_specified_target_membership_proved(
    *,
    extracted_text: Optional[str],
    original_targets_str: list[str],
) -> bool:
    source_preview = str(extracted_text or "")
    if not source_preview:
        return False
    return any(
        target_appears_in_specified_provisions_preview(
            target=target,
            source_preview=source_preview,
        )
        for target in original_targets_str
    )


def _looks_like_appropriate_place_insert_text(text: str) -> bool:
    normalized = " ".join((text or "").split())
    if not normalized:
        return False
    return bool(
        re.search(
            r"(?:\bat\s+(?:an?|the)\s+appropriate\s+place\b.*\binsert(?:ed)?\b|"
            r"\binsert(?:ed)?\s+at\s+(?:an?|the)\s+appropriate\s+place\b)",
            normalized,
            re.I,
        )
    )


def resolve_uk_insertion_anchor_context(
    *,
    effect: UKEffectRecord,
    curr_action: str,
    target: LegalAddress,
    chained_insert_preceding_eid: Optional[str],
    chained_insert_preceding_eid_source: str,
    extracted_el: Optional[ET._Element],
    extracted_text: Optional[str],
) -> UKInsertionAnchorContext:
    preceding_eid = None
    preceding_eid_source = "effect_comments_after_clause"
    used_chained_insert_anchor = False
    if chained_insert_preceding_eid:
        preceding_eid = chained_insert_preceding_eid
        preceding_eid_source = chained_insert_preceding_eid_source
        used_chained_insert_anchor = True

    source_anchor_text = ""
    if extracted_el is not None:
        source_anchor_text = _instruction_text_before_amendment_container(extracted_el) or (
            extracted_text or ""
        )
    source_preceding_anchor = _source_after_insertion_anchor(
        source_anchor_text,
        target,
    )
    if source_preceding_anchor.eid and not preceding_eid:
        preceding_eid = source_preceding_anchor.eid
        preceding_eid_source = source_preceding_anchor.source or preceding_eid_source

    following_eid = None
    following_eid_source = None
    if curr_action == "insert":
        following_anchor = _source_before_insertion_anchor(
            source_anchor_text,
            target,
        )
        following_eid = following_anchor.eid
        following_eid_source = following_anchor.source

    if "after " in effect.comments.lower():
        rel_m = re.search(
            r"after (?:paragraph|section|ss\.|s\.)\s?\(?([0-9a-zA-Z]+)\)?",
            effect.comments,
            re.I,
        )
        if rel_m and not preceding_eid:
            num = rel_m.group(1)
            preceding_eid = (
                f"p1-{num}" if "paragraph" in effect.comments.lower() else f"section-{num}"
            )

    return UKInsertionAnchorContext(
        preceding_eid=preceding_eid,
        preceding_eid_source=preceding_eid_source,
        following_eid=following_eid,
        following_eid_source=following_eid_source,
        used_chained_insert_anchor=used_chained_insert_anchor,
    )


# First production adopter of the sound required-literal prefilter
# (compile_classifier_regex): this classifier is `.search`ed over source
# instruction context that very often contains no amendment verb at all, so the
# prefilter short-circuits those misses without running the alternation. The
# prefilter is sound (never a false negative), so `.search()` results are identical.
_UK_OVERLAP_ACTION_WORD_RE = compile_classifier_regex(
    r"\b(?:insert|inserted|inserting|omit|omitted|omitting|repeal|repealed|"
    r"substitute|substituted|substituting|replace|replaced|replacing|"
    r"amend|amended|amending|change|changed|changing|add|added|adding)\b",
    flags=re.I,
    classifier_id="uk_overlap_action_word",
)


def _source_payload_parent_instruction_context(
    *,
    extracted_el: Optional[ET._Element],
    source_root: Optional[ET._Element],
    extracted_text: Optional[str],
) -> dict[str, str]:
    """Return nearest source parent instruction context for payload-only failures."""
    payload_text = " ".join(str(extracted_text or "").split()).strip()
    if extracted_el is None or source_root is None or not payload_text:
        return {}
    ancestor, context_text = _source_payload_parent_instruction_ancestor(
        extracted_el=extracted_el,
        source_root=source_root,
        extracted_text=extracted_text,
    )
    if ancestor is None:
        return {}
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    ancestor_index = next(
        (i for i, a in enumerate(ancestors) if a is ancestor),
        -1,
    )
    source_parent_id = str(ancestor.get("id") or ancestor.get("eId") or "")
    if not source_parent_id:
        source_parent_id = next(
            (
                str(candidate.get("id") or candidate.get("eId"))
                for candidate in ancestors[ancestor_index + 1 :]
                if candidate.get("id") or candidate.get("eId")
            ),
            "",
        )
    return {
        "source_parent_id": source_parent_id,
        "source_parent_context_preview": context_text[:500],
    }


def _source_payload_parent_instruction_ancestor(
    *,
    extracted_el: Optional[ET._Element],
    source_root: Optional[ET._Element],
    extracted_text: Optional[str],
) -> tuple[Optional[ET._Element], str]:
    """Return the nearest ancestor that supplies a complete amendment instruction.

    The element and its full instruction text are returned so callers can augment
    a bare payload fragment (e.g. one item of a multi-enumeration repeal list)
    with the parent instruction and action verb.
    """
    payload_text = " ".join(str(extracted_text or "").split()).strip()
    if extracted_el is None or source_root is None or not payload_text:
        return None, ""
    for ancestor in _source_ancestor_chain(source_root, extracted_el):
        instruction_text = " ".join(
            _instruction_text_before_amendment_container(ancestor).split()
        ).strip()
        context_text = instruction_text or " ".join(
            " ".join(str(part) for part in ancestor.itertext()).split()
        ).strip()
        if not context_text or context_text == payload_text:
            continue
        if _UK_OVERLAP_ACTION_WORD_RE.search(context_text) is None:
            continue
        return ancestor, context_text
    return None, ""


_UK_ENUMERATED_ITEM_PREFIX_RE = re.compile(
    r"^\s*(?:[a-z]|[ivx]+|\d+)\s*[).]?\s+",
    re.I,
)


def augment_extracted_text_with_instruction_context(
    *,
    extracted_text: Optional[str],
    extracted_el: Optional[ET._Element],
    source_root: Optional[ET._Element],
    target_ref: Optional[str] = None,
) -> Optional[str]:
    """Recover a complete instruction when only a payload fragment was extracted.

    UK source extraction sometimes resolves a word-level amendment to a single
    enumerated payload child of a multi-item instruction (e.g. one item of
    ``omit— a ``X``; b ``Y`` ``).  The child text has no action verb, so the
    overlap classifier rejects it as ``source_payload_without_instruction_context``.
    When the parent container clearly supplies the missing verb and the child
    is a recognisable continuation, prepend the parent instruction so normal
    fragment parsing can proceed.

    Returns ``None`` when no safe augmentation is possible, leaving the original
    rejection path intact.
    """
    payload_text = " ".join(str(extracted_text or "").split()).strip()
    if not payload_text:
        return None
    if _UK_OVERLAP_ACTION_WORD_RE.search(payload_text) is not None:
        return None
    # One historical table-entry family carries the complete action formula
    # on the source parent while the BlockAmendment child contains only the
    # replacement entries.  Admit that exact typed source-parent context; the
    # generic flat-table guard below remains fail-closed for every other shape.
    source_following_context = (
        _uk_source_parent_table_entry_following_replacement_context(
            target_ref=target_ref,
            extracted_el=extracted_el,
            source_root=source_root,
        )
        if target_ref
        else None
    )
    if source_following_context is not None:
        return (
            f"{source_following_context.source_parent_instruction} "
            f"{payload_text}"
        ).strip()
    ancestor, instruction_text = _source_payload_parent_instruction_ancestor(
        extracted_el=extracted_el,
        source_root=source_root,
        extracted_text=extracted_text,
    )
    if not instruction_text:
        return None
    # ``after the definition of ... insert—`` is a definition-entry family,
    # not a generic word insertion.  If the carried payload does not contain a
    # bounded definition predicate, leave it for the typed source-payload
    # rejection rather than smuggling the parent formula into a generic text
    # patch.  Valid definition-child lowerers run earlier on the raw child and
    # are unaffected by this guard.
    if (
        re.search(r"\bafter\s+the\s+definition\s+of\b", instruction_text, re.I)
        and not _looks_like_definition_entry_payload(payload_text)
    ):
        return None
    # A flat Text-only payload under a table-entry substitution is not a typed
    # cell/row payload.  Keep it on the source-payload residual lane so the
    # diagnostic retains the parent instruction instead of smuggling the
    # parent formula into the generic text-rewrite/table classifier.
    if (
        extracted_el is not None
        and _tag(extracted_el) in {"BlockAmendment", "InlineAmendment"}
        and {_tag(child) for child in list(extracted_el)} == {"Text"}
        and re.search(
            r"\b(?:in\s+the\s+)?table\b.*\bfor\s+the\s+entry\b.*\bsubstitut",
            instruction_text,
            re.I,
        )
    ):
        return None
    # Find overlap between instruction suffix and payload prefix so they are
    # not duplicated when concatenated.
    instruction_norm = " ".join(instruction_text.split())
    payload_norm = " ".join(payload_text.split())
    overlap_len = 0
    for length in range(min(len(instruction_norm), len(payload_norm)), 0, -1):
        if instruction_norm[-length:].lower() == payload_norm[:length].lower():
            overlap_len = length
            break
    if overlap_len and len(instruction_norm) <= overlap_len + 2:
        # The payload is essentially already covered by the instruction text;
        # no augmentation needed and the raw payload is enough context.
        return None
    payload_part = payload_norm[overlap_len:].strip()
    if not payload_part:
        return None
    # If the payload begins with a leading enumeration marker (``a ``,
    # ``i )``, etc.) and the instruction ends with a dash or colon list
    # introducer, drop the marker so the result reads as a single instruction.
    stripped_payload = _UK_ENUMERATED_ITEM_PREFIX_RE.sub("", payload_part, count=1)
    if stripped_payload == payload_part:
        # No enumeration marker removed; keep the payload as-is but still
        # prepend the instruction only when it is a list-introduction that
        # clearly expects continuation.
        if not re.search(r"[—:–-]\s*$", instruction_norm):
            return None
        candidate = f"{instruction_norm} {payload_part}"
    else:
        candidate = f"{instruction_norm} {stripped_payload}"
    candidate = re.sub(r"\s+([,;:.])", r"\1", candidate)
    candidate = " ".join(candidate.split())
    if _UK_OVERLAP_ACTION_WORD_RE.search(candidate) is None:
        return None
    if candidate.lower() == payload_norm.lower():
        return None
    return candidate


def augment_omission_extracted_text_with_instruction_context(
    *,
    extracted_text: Optional[str],
    extracted_el: Optional[ET._Element],
    source_root: Optional[ET._Element],
) -> Optional[str]:
    """Recover an omission lead-in from the exact source parent/child seam.

    Some CLML rows extract only the first enumerated child of a section-reference
    omission instruction.  The child is not an instruction by itself, but the
    immediate parent carries a lead-in such as ``In section 196, omit—``.  Only
    the text before that exact child is admitted: preceding/succeeding sibling
    rows and broader ancestors are deliberately excluded so a sibling cannot
    smuggle payload into the operation.  The section-reference payload guard
    keeps table-entry omission families on their existing typed table lane.
    The dash/colon requirement is the source witness that the parent is opening
    the child list, not merely mentioning an omission elsewhere in the
    container.
    """
    payload_text = " ".join(str(extracted_text or "").split()).strip()
    if not payload_text or extracted_el is None or source_root is None:
        return None
    if _UK_OVERLAP_ACTION_WORD_RE.search(payload_text) is not None:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return None
    parent = ancestors[0]
    # The helper is intentionally restricted to the immediate parent.  If the
    # extracted element was detached, its id may appear in a broader ancestor,
    # but that broader text is not an admissible source-prefix witness.
    if not any(
        child is extracted_el
        or (
            extracted_el.get("id")
            and child.get("id") == extracted_el.get("id")
        )
        for child in parent
    ):
        return None
    prefix = " ".join(
        _source_text_before_extracted_child(parent, extracted_el).split()
    ).strip()
    if not prefix or prefix == payload_text:
        return None
    if _UK_OVERLAP_ACTION_WORD_RE.search(prefix) is None:
        return None
    if re.search(r"\bomit(?:ted|ting)?\b", prefix, re.I) is None:
        return None
    if re.search(r"[—:–-]\s*$", prefix) is None:
        return None
    payload_part = _UK_ENUMERATED_ITEM_PREFIX_RE.sub("", payload_text, count=1)
    if not payload_part or payload_part == payload_text:
        return None
    # Section-reference omissions have a dedicated typed parser production.
    # Keep table-entry and other omission payloads on their own source-owned
    # lanes instead of allowing this generic parent-prefix helper to smuggle
    # them into a text patch.
    if re.match(r"the\s+reference\s+to\s+sections?\b", payload_part, re.I) is None:
        return None
    candidate = " ".join(f"{prefix} {payload_part}".split())
    return candidate if candidate != payload_text else None


# Compiled at module scope per §1.11.
# Site #4 (census): three chained greedy .* between anchors in
# _unlowered_overlap_source_shape_classification — same shape as ukpga/1970/9
# incident previously fixed.  Bound each segment to .{0,400}? (lazy).
# Fast-guard: "where", "substitute", "but this" are all required by the pattern.
_SCOPED_OCCURRENCE_WITH_EXCLUSIONS_RE = re.compile(
    r"\bwhere\s+it\s+occurs\s+without\b.{0,400}?"
    r"\bsubstitute\b.{0,400}?"
    r"\bbut\s+this\s+does\s+not\s+apply\b"
)
# Site #5 (census): two chained greedy .* in the amendment-table pattern.
# re.match is used so pattern is anchored at start; bound each .* to .{0,400}?.
# Fast-guard: "column 1" and "column 2" required.
_AMENDMENT_TABLE_PAYLOAD_RE = re.compile(
    r"^(?:[0-9A-Za-z]+|[ivxlcdm]+)?\s*part\s+\d+\s+amendments?\s+of\b"
    r".{0,400}?\bcolumn\s+1\b.{0,400}?\bcolumn\s+2\b"
)


def _unlowered_overlap_source_shape_classification(
    extracted_text: Optional[str],
    original_targets_str: list[str],
) -> UnloweredOverlapSourceShapeClassification:
    text = " ".join(str(extracted_text or "").split()).strip()
    lowered = text.lower()
    target_surface = " ".join(str(target or "") for target in original_targets_str).lower()
    source_or_target_names_table = "table" in lowered or "table" in target_surface
    if source_or_target_names_table and re.search(
        r"\b(?:at\s+the\s+end|after\s+the\s+final\s+entry|before\s+the\s+entry\s+for|"
        r"after\s+the\s+paragraph\s+at\s+the\s+end\s+of\s+the\s+table)\b"
        r".*\binsert(?:ed)?\b",
        lowered,
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_table_entry_placement_insert_rejected",
            "source_table_elaboration",
            "table_entry_insert_requires_row_or_cell_placement_model",
            (
                "UK source inserts material into a table entry/list position; "
                "lowering requires an owned row/cell placement model and must "
                "not append the payload to the broad table carrier."
            ),
        )
    if re.search(
        r"\bin\s+the\s+definition\s+of\s+[“\"'‘][^”\"'’]+[”\"'’].*"
        r"\bafter\s+paragraph\s*\([0-9A-Za-z]+\).*"
        r"\bbefore\s+the\s+[“\"'‘](?:and|or)[”\"'’]\s+at\s+the\s+end\b.*"
        r"\binsert(?:ed)?\b",
        text,
        re.I,
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_definition_child_structural_insert_rejected",
            "source_payload_elaboration",
            "definition_child_structural_insert_requires_child_and_tail_claim",
            (
                "UK source inserts a structural definition child and explicitly "
                "references the existing child-tail connector; lowering blocks "
                "until a compiler or claim owns the inserted child shape and "
                "connector boundary."
            ),
        )
    if (
        re.search(
            r"\b(?:after|before)\s+(?:paragraph|sub-?paragraph|subsection)\s*"
            r"\([0-9A-Za-z]+\)\s+insert(?:\b|\s*[—-])",
            lowered,
        )
        or re.search(
            r"\bat\s+the\s+end\s+of\s+"
            r"(?:paragraph|sub-?paragraph|subsection)\s*\([0-9A-Za-z]+\)\s+"
            r"insert\s+[,;:]?\s*(?:and|or)\s+[a-z]\b",
            lowered,
        )
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_structural_sibling_insert_rejected",
            "source_payload_elaboration",
            "structural_sibling_insert_requires_owned_parent_anchor_payload",
            (
                "UK source inserts structural siblings after a named child, but "
                "lowering cannot prove the parent, anchor, and inserted child "
                "payload shape; replay must not append the payload to the anchor "
                "or broad target text."
            ),
        )
    if (
        re.search(r"\bomit\s+subsections?\b", lowered)
        and re.search(r"\bwords?\s+from\b", lowered)
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_mixed_structural_text_rewrite_rejected",
            "source_payload_elaboration",
            "mixed_structural_and_text_rewrite_requires_split",
            (
                "UK source combines a structural repeal with a text rewrite in "
                "one instruction; lowering requires an owned split into separate "
                "canonical operations before replay."
            ),
        )
    if (
        re.search(r"\bomit\s+subsections?\b", lowered)
        and re.search(r"\bdefinition\s+in\s+subsection\b", lowered)
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_mixed_structural_definition_repeal_rejected",
            "source_payload_elaboration",
            "mixed_structural_and_definition_repeal_requires_split",
            (
                "UK source combines a structural subsection repeal with a "
                "definition-entry repeal in one instruction; lowering requires "
                "an owned split into separate canonical operations before replay."
            ),
        )
    if re.search(
        r"\bfor\s+(?:paragraphs|sub-?paragraphs|subsections)\s+"
        r"\([0-9A-Za-z]+\)\s+(?:and|to)\s+\([0-9A-Za-z]+\)"
        r"(?:\s+of\s+the\s+definition\s+of\s+[“\"'‘][^”\"'’]+[”\"'’])?"
        r".*\bsubstitut(?:e|ed)\b",
        text,
        re.I,
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_structural_child_range_substitution_rejected",
            "source_payload_elaboration",
            "structural_child_range_substitution_requires_owned_payload",
            (
                "UK source substitutes a structural child range; lowering "
                "requires ownership of removed child identities, replacement "
                "payload shape, and connector/tail semantics before replay."
            ),
        )
    if (
        re.search(r"\bfor\s+[“\"'‘][^”\"'’]+[”\"'’].*\bsubstitute\b", text, re.I)
        and (
            re.search(
                r"\bincluding\s+in\s+(?:the\s+)?(?:italic\s+)?heading\b",
                lowered,
            )
            or (
                re.search(
                    r"\bin\s+(?:subsections?|paragraphs?|sub-?paragraphs?)\b",
                    lowered,
                )
                and re.search(
                    r"\bin\s+(?:the\s+)?(?:italic\s+)?heading\b",
                    lowered,
                )
            )
        )
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_mixed_body_heading_text_substitution_rejected",
            "unsupported_target_facet",
            "mixed_body_heading_text_substitution_requires_split",
            (
                "UK source applies a quoted text substitution to both body text "
                "and a heading facet; lowering requires an owned split so replay "
                "does not silently apply heading claims to the host body text."
            ),
        )
    if source_or_target_names_table and re.search(
        r"\bthis\s+subsection\s+inserted\s+at\s+the\s+end\s+of\s+the\s+"
        r"(?:first|second)\s+column\s+of\s+the\s+table\b",
        lowered,
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_table_deictic_this_subsection_insert_rejected",
            "source_table_elaboration",
            "table_deictic_this_subsection_insert_requires_source_context",
            (
                "UK source inserts a deictic reference to 'this subsection' "
                "into a table column; lowering requires source-section context "
                "and owned row/cell placement rather than a broad table text patch."
            ),
        )
    if re.search(r"\bin\s+the\s+specified\s+provisions\b", lowered) and re.search(
        r"\bfor\s+[“\"'‘][^”\"'’]+[”\"'’]\s+\(or\s+[“\"'‘][^”\"'’]+[”\"'’]\)\s+"
        r"substitute\s+[“\"'‘][^”\"'’]+[”\"'’]",
        text,
        re.I,
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_multi_enactment_specified_provisions_text_patch_rejected",
            "source_payload_elaboration",
            "multi_enactment_specified_provisions_text_patch_requires_target_row_claim",
            (
                "UK source applies one text substitution across a table/list of "
                "specified provisions and supplies alternate preimages; lowering "
                "requires proving the affected provision is one listed row and "
                "selecting the matching preimage before replay."
            ),
        )
    if (
        # Fast-guards before bounded-regex (§1.11).
        "where" in lowered
        and "substitute" in lowered
        and "but this" in lowered
        and _SCOPED_OCCURRENCE_WITH_EXCLUSIONS_RE.search(lowered)
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_scoped_occurrence_substitution_with_exclusions_rejected",
            "text_rewrite_lowering",
            "scoped_occurrence_substitution_with_exclusions_requires_selector_model",
            (
                "UK source substitutes occurrences only when a negative "
                "left-context condition holds and excludes named provisions; "
                "lowering requires an owned scoped-occurrence selector rather "
                "than all-occurrences replay."
            ),
        )
    if (
        # Fast-guards before bounded-regex (§1.11).
        "column 1" in lowered
        and "column 2" in lowered
        and _AMENDMENT_TABLE_PAYLOAD_RE.match(lowered)
    ):
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_amendment_table_payload_without_row_context_rejected",
            "source_extraction_context",
            "amendment_table_payload_without_row_context",
            (
                "UK extracted source is an amendment table payload rather than "
                "the specific row for the affected target; lowering blocks "
                "until acquisition/extraction supplies row-level context."
            ),
        )
    if text and _UK_OVERLAP_ACTION_WORD_RE.search(text) is None:
        return UnloweredOverlapSourceShapeClassification(
            "uk_effect_source_payload_without_instruction_context_rejected",
            "source_extraction_context",
            "source_payload_without_instruction_context",
            (
                "UK extracted source appears to be a payload fragment rather "
                "than a complete operative instruction; lowering blocks instead "
                "of replaying the fragment as a broad text patch."
            ),
        )
    return UnloweredOverlapSourceShapeClassification(
        "uk_effect_overlap_substitution_unlowered",
        "lowering_filter",
        "overlap_substitution_parse_failed",
        (
            "UK word-level overlap substitution lowered to no replay operations "
            "because the source instruction could not be parsed into a safe text patch"
        ),
    )


def append_unlowered_overlap_substitution_rejection(
    lowering_rejections_out: Optional[list[dict[str, Any]]],
    *,
    effect: UKEffectRecord,
    extracted_el: Optional[ET._Element],
    extracted_text: Optional[str],
    effect_type: str,
    original_targets_str: list[str],
    target_candidate_count: int,
    unlowered_overlap_substitution_targets: list[str],
    unlowered_overlap_substitution_reason: str,
    source_root: Optional[ET._Element] = None,
) -> None:
    source_parent_appropriate_place_definition_entry = (
        _source_parent_appropriate_place_definition_entry_insert_context(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
        )
    )
    appropriate_place_definition_entry = (
        _looks_like_appropriate_place_definition_entry_insert_text(extracted_text or "")
        or source_parent_appropriate_place_definition_entry is not None
    )
    appropriate_place_insert = (
        not appropriate_place_definition_entry
        and _looks_like_appropriate_place_insert_text(extracted_text or "")
    )
    if appropriate_place_definition_entry:
        lowering_rule_id = "uk_effect_appropriate_place_definition_entry_insert_rejected"
        family = "lowering_filter"
        reason_code = "appropriate_place_definition_entry_requires_anchor_claim"
        reason = (
            "UK source inserts a definition entry at an appropriate place without "
            "naming an anchor; lowering requires a validated placement claim and "
            "must not infer an insertion point from live text or oracle order."
        )
    elif appropriate_place_insert:
        lowering_rule_id = "uk_effect_appropriate_place_insert_rejected"
        family = "lowering_filter"
        reason_code = "appropriate_place_insert_requires_anchor_claim"
        reason = (
            "UK source inserts material at an appropriate place without naming "
            "an anchor or ordering rule; lowering requires a validated placement "
            "claim and must not infer the insertion point from live text or oracle order."
        )
    elif unlowered_overlap_substitution_reason == "child_qualified_word_omission_target_mismatch":
        lowering_rule_id = "uk_effect_child_qualified_word_omission_target_mismatch_rejected"
        family = "target_resolution_recovery"
        reason_code = "child_qualified_word_omission_target_mismatch"
        reason = (
            "UK source explicitly scopes the quoted word omission to a child "
            "provision that does not match the effect-feed target; lowering "
            "blocks instead of applying a broad quoted-word deletion to the "
            "feed target."
        )
    elif unlowered_overlap_substitution_reason == "amount_specified_source_target_mismatch":
        lowering_rule_id = "uk_effect_amount_specified_source_target_mismatch_rejected"
        family = "target_resolution_recovery"
        reason_code = "amount_specified_source_target_mismatch"
        reason = (
            "UK source explicitly names the section whose specified amount is "
            "to be replaced, but that source target does not match the effect-feed "
            "target; lowering blocks instead of applying a unique-fee selector to "
            "a different target."
        )
    else:
        source_shape_classification = _unlowered_overlap_source_shape_classification(
            extracted_text,
            original_targets_str,
        )
        lowering_rule_id = source_shape_classification.rule_id
        family = source_shape_classification.family
        reason_code = source_shape_classification.reason_code
        reason = source_shape_classification.reason
        if lowering_rule_id == "uk_effect_overlap_substitution_unlowered":
            reason_code = unlowered_overlap_substitution_reason
    source_payload_parent_context = (
        _source_payload_parent_instruction_context(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
        )
        if (
            lowering_rule_id
            == "uk_effect_source_payload_without_instruction_context_rejected"
        )
        else {}
    )
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id=lowering_rule_id,
        family=family,
        reason_code=reason_code,
        reason=reason,
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "effect_type_normalized": effect_type,
            "original_affected_provisions": effect.affected_provisions,
            "original_target_candidates": original_targets_str,
            "unlowered_target_candidates": unlowered_overlap_substitution_targets,
            "target_candidate_count": target_candidate_count,
            "parser": "parse_fragment_substitution",
            "placement_family": (
                "appropriate_place_definition_entry_requires_anchor_claim"
                if appropriate_place_definition_entry
                else "appropriate_place_insert_requires_anchor_claim"
                if appropriate_place_insert
                else ""
            ),
            "source_parent_id": (
                source_parent_appropriate_place_definition_entry.get("source_parent_id", "")
                if source_parent_appropriate_place_definition_entry is not None
                else source_payload_parent_context.get("source_parent_id", "")
            ),
            "source_parent_context_preview": (
                source_parent_appropriate_place_definition_entry.get(
                    "source_parent_context_preview", ""
                )
                if source_parent_appropriate_place_definition_entry is not None
                else source_payload_parent_context.get("source_parent_context_preview", "")
            ),
        },
    )


def append_source_parent_at_end_added_observation(
    lowering_rejections_out: Optional[list[dict[str, Any]]],
    *,
    effect: UKEffectRecord,
    extracted_el: Optional[ET._Element],
    extracted_text: Optional[str],
    source_parent_at_end_added_payload: Optional[dict[str, Any]],
) -> None:
    if source_parent_at_end_added_payload is None:
        return
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_SOURCE_PARENT_AT_END_ADDED_PAYLOAD_RULE_ID,
        family="source_context_elaboration",
        reason_code="payload_fragment_combined_with_parent_at_end_added",
        reason=(
            "UK effect feed row has no effect type and the extracted "
            "BlockAmendment contains only an inserted structural payload, "
            "but the source-local parent instruction explicitly adds it at "
            "the end of the affected provision; lowering keeps the metadata "
            "target and payload identity as one source-owned insert."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            key: value
            for key, value in source_parent_at_end_added_payload.items()
            if key != "rule_id"
        },
    )


def append_no_targets_rejection(
    lowering_rejections_out: Optional[list[dict[str, Any]]],
    *,
    effect: UKEffectRecord,
    extracted_el: Optional[ET._Element],
    extracted_text: Optional[str],
) -> None:
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id="uk_effect_lowering_no_targets_rejected",
        family="target_resolution_recovery",
        reason_code="no_affected_targets",
        reason=(
            "UK effect lowered to no replay operations because affected "
            "provisions produced no target candidates"
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={"original_affected_provisions": effect.affected_provisions},
    )


def append_chained_insertion_anchor_observation(
    lowering_rejections_out: Optional[list[dict[str, Any]]],
    *,
    effect: UKEffectRecord,
    target_ref: str,
    target: LegalAddress,
    preceding_eid: Optional[str],
    preceding_eid_source: str,
    used_chained_insert_anchor: bool,
    extracted_el: Optional[ET._Element],
    extracted_text: Optional[str],
) -> None:
    if not used_chained_insert_anchor:
        return
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_chained_insertion_anchor_lowered",
        family="target_resolution_recovery",
        reason_code="same_effect_insert_targets_ordered_by_prior_generated_target",
        reason=(
            "UK effect expands one insertion instruction into multiple sibling "
            "insert operations; later operations are anchored after the prior "
            "generated target rather than the original source anchor."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "preceding_eid": preceding_eid,
            "preceding_eid_source": preceding_eid_source,
        },
    )


def _first_crossheading_payload_anchor_label(
    extracted_el: Optional[ET._Element],
) -> str:
    """Return the first numbered structural child carried by a Pblock payload.

    A combined ``... and cross-heading`` amendment can name several section
    targets. When the standalone Pblock contains multiple payload groups, its
    first numbered child is the source-owned witness for which named section
    receives the preceding heading; an absent or non-unique witness stays
    unresolved rather than falling back to list order.
    """
    if extracted_el is None:
        return ""
    candidate = extracted_el
    if _tag(candidate) in {"BlockAmendment", "InlineAmendment"} and len(list(candidate)) == 1:
        candidate = list(candidate)[0]
    if _tag(candidate) != "Pblock":
        return ""
    for descendant in candidate.iter():
        if _tag(descendant) not in {"P1", "P2", "P3", "P4"}:
            continue
        for child in descendant:
            if _tag(child) != "Pnumber":
                continue
            text = " ".join(str(part) for part in child.itertext()).strip()
            if text:
                return _clean_num(text)
    return ""


def build_crossheading_insert_ops(
    *,
    effect: UKEffectRecord,
    extracted_el: Optional[ET._Element],
    extracted_text: Optional[str] = None,
    target_refs: Optional[list[str]] = None,
    typed_targets: Optional[tuple[LegalAddress, ...]] = None,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    lowering_rejections_out: Optional[list[dict[str, Any]]] = None,
    carrier_failure_out: Optional[list[bool]] = None,
) -> list[LegalOperation]:
    crossheading_payload = _extract_crossheading_payload_from_extracted(
        effect.affected_provisions,
        extracted_el,
    )
    structural_fragment = None
    if crossheading_payload is None:
        structural_fragment = _crossheading_structural_insert_fragment(extracted_text)
        crossheading_ref_hint = any(
            _is_crossheading_ref(candidate_ref) for candidate_ref in (target_refs or [])
        )
        if structural_fragment is None and not crossheading_ref_hint:
            return []

    candidate_refs = target_refs or []
    if typed_targets is not None and len(typed_targets) != len(candidate_refs):
        if carrier_failure_out is not None:
            carrier_failure_out.append(True)
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_crossheading_typed_target_carrier_mismatch",
            family="target_resolution_recovery",
            reason_code="typed_target_carrier_count_mismatch",
            reason=(
                "UK cross-heading lowering received a typed target carrier list "
                "whose cardinality does not match the preprocessed target list; "
                "the structural insert is withheld rather than pairing a target "
                "with the wrong source reference."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref_count": len(candidate_refs),
                "typed_target_count": len(typed_targets),
            },
        )
        return []

    if typed_targets is not None:
        if candidate_refs and not typed_targets:
            if carrier_failure_out is not None:
                carrier_failure_out.append(True)
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id="uk_effect_crossheading_typed_target_carrier_missing",
                family="target_resolution_recovery",
                reason_code="typed_target_carrier_unavailable",
                reason=(
                    "UK cross-heading lowering could not obtain a complete typed "
                    "target carrier from target preprocessing; the structural "
                    "insert is withheld rather than re-parsing a display target."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={"target_ref_count": len(candidate_refs)},
            )
            return []
        typed_candidate_pairs = list(zip(candidate_refs, typed_targets, strict=True))
    else:
        # Direct callers from the source-lowering test waist predate the typed
        # target-prelude carrier.  Parsing here remains a typed parser operation
        # (never a raw path constructor), but production compilation always
        # supplies ``typed_targets`` and therefore cannot silently re-derive
        # identity in this tail.
        typed_candidate_pairs = []
        for candidate_ref in candidate_refs:
            try:
                typed_candidate_pairs.append(
                    (
                        candidate_ref,
                        canonicalize_uk_address(_parse_affected_target(candidate_ref)),
                    )
                )
            except ValueError:
                continue

    crossheading_target: LegalAddress | None = None
    structural_target_ref = None
    if crossheading_payload is None:
        if structural_fragment is None:
            # A target may carry the cross-heading facet while its source
            # payload belongs to another normalizer (for example a schedule
            # P1group wrapper).  That lane remains the source-owned residual;
            # the carrier checks above have already run when applicable.
            return []
        for candidate_ref, parsed_candidate in typed_candidate_pairs:
            if _is_crossheading_only_ref(candidate_ref):
                candidate_path = tuple(parsed_candidate.path)
                if (
                    candidate_path
                    and candidate_path[-1][0] == structural_fragment["target_kind"]
                    and _clean_num(candidate_path[-1][1])
                    == _clean_num(structural_fragment["target_label"])
                ):
                    structural_target_ref = candidate_ref
                    crossheading_target = parsed_candidate
                    break
        if structural_target_ref is None:
            return []
        crossheading_payload = IRNode(
            kind=IRNodeKind.CROSSHEADING,
            label=None,
            text=structural_fragment["title"],
            attrs={
                "source_rule_id": UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                "placement_mode": structural_fragment["placement"],
                "target_ref": structural_target_ref,
                "target_kind": structural_fragment["target_kind"],
                "target_label": structural_fragment["target_label"],
                # This is a stable identity crosswalk for the newly introduced
                # facet.  It is derived from the named target, never from a
                # sibling ordinal or live-tree position.
                "identity_key": (
                    "crossheading-before-"
                    f"{structural_fragment['target_kind']}-"
                    f"{_clean_num(structural_fragment['target_label'])}"
                ),
            },
        )
    else:
        # A standalone Pblock payload is source-owned only when the effect feed
        # names the existing section/article whose preceding cross-heading is
        # being inserted.  The old synthetic ``crossheading:`` target carried
        # no placement identity and was intentionally blocked by replay, so it
        # could never materialize the source payload (and could not safely pick
        # a compartment when body and schedule headings shared labels).
        candidate_targets: list[tuple[str, LegalAddress]] = []
        for candidate_ref, parsed_candidate in typed_candidate_pairs:
            candidate_path = tuple(parsed_candidate.path)
            if not candidate_path or candidate_path[-1][0] not in {"section", "article"}:
                continue
            candidate_targets.append((candidate_ref, parsed_candidate))
        if len(candidate_targets) == 1:
            structural_target_ref, crossheading_target = candidate_targets[0]
        elif len(candidate_targets) > 1:
            first_payload_label = _first_crossheading_payload_anchor_label(extracted_el)
            matching_targets = [
                item
                for item in candidate_targets
                if _clean_num(item[1].path[-1][1]) == first_payload_label
            ]
            if len(matching_targets) == 1:
                structural_target_ref, crossheading_target = matching_targets[0]
        if structural_target_ref is None:
            # Pblock text without a named section/article anchor remains a
            # typed source residual; never mint an empty crossheading address
            # that replay can only reject after lowering.
            return []
        if crossheading_target is None:
            return []
        target_kind, target_label = crossheading_target.path[-1]
        crossheading_payload = dc_replace(
            crossheading_payload,
            attrs={
                **dict(crossheading_payload.attrs),
                "source_rule_id": UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
                "placement_mode": "before",
                "target_ref": structural_target_ref,
                "target_kind": target_kind,
                "target_label": target_label,
                "identity_key": (
                    "crossheading-before-"
                    f"{target_kind}-{_clean_num(target_label)}"
                ),
            },
        )

    # The structural branch can only authorize an insertion after it has
    # resolved the source-named target.  Keep that proof boundary explicit so
    # an incomplete candidate can never fall through to a guessed address.
    if crossheading_target is None:
        return []

    target_expansion_ref = structural_target_ref or "cross-heading"
    crossheading_target_witness = _uk_target_expansion_witness(
        target_expansion_ref,
        [target_expansion_ref],
    )
    insertion_anchor_witness = (
        _uk_insertion_anchor_witness(
            None,
            following_eid=_fallback_target_eid(crossheading_target),
            anchor_source="source_structural_crossheading_before_named_target",
        )
        if structural_target_ref is not None
        else None
    )
    crossheading_lowered_witness = UKLoweredOperationWitness(
        op_id=f"{effect.effect_id}_crossheading",
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=crossheading_target,
        payload=crossheading_payload,
        source=OperationSource(
            statute_id=effect.affecting_act_id,
            title=effect.affecting_title,
            effective=effect_witness.applicability.effective_date or "",
            raw_text=extraction_witness.extracted_text,
        ),
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=crossheading_target_witness,
        text_rewrite_witness=None,
        insertion_anchor_witness=insertion_anchor_witness,
    )
    if structural_target_ref is not None:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_CROSSHEADING_STRUCTURAL_INSERT_RULE_ID,
            family="crossheading_structural_insert",
            reason_code="explicit_crossheading_before_named_target",
            reason=(
                "UK source carries one standalone cross-heading payload and the "
                "effect feed names its section/article anchor; lowering emits a "
                "typed wrapper payload with an exact target and stable identity "
                "key."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": structural_target_ref,
                "target": legal_address_identity_token(crossheading_target),
                "identity_key": crossheading_payload.attrs.get("identity_key", ""),
                "placement_mode": str(
                    crossheading_payload.attrs.get("placement_mode") or "before"
                ),
                "strict_disposition": "record",
            },
        )
    return [
        LegalOperation(
            op_id=crossheading_lowered_witness.op_id,
            sequence=sequence,
            action=StructuralAction.INSERT,
            target=crossheading_target,
            payload=_payload_with_rewrite_witness(
                crossheading_payload,
                crossheading_lowered_witness,
            ),
            source=crossheading_lowered_witness.source,
            group_id=_uk_temporal_group_id(effect),
            provenance_tags=_uk_lowered_op_provenance_tags(crossheading_lowered_witness),
        )
    ]


def build_trailing_repeal_ops(
    *,
    effect: UKEffectRecord,
    sequence: int,
    trailing_repeal_refs: list[str],
    typed_targets: tuple[LegalAddress, ...],
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    source_parent_substitution_range_payload: Optional[dict[str, Any]],
) -> list[LegalOperation]:
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    ops: list[LegalOperation] = []
    for repeal_idx, (repeal_ref, repeal_target) in enumerate(
        zip(trailing_repeal_refs, typed_targets, strict=True)
    ):
        target_expansion_witness = _uk_target_expansion_witness(
            repeal_ref,
            [repeal_ref],
            original_targets_str=original_targets_str,
        )
        lowered_witness = UKLoweredOperationWitness(
            op_id=f"{effect.effect_id}_repeal_{repeal_idx}",
            sequence=sequence,
            action=StructuralAction.REPEAL,
            target=repeal_target,
            payload=None,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=target_expansion_witness,
            text_rewrite_witness=None,
            insertion_anchor_witness=None,
        )
        ops.append(
            LegalOperation(
                op_id=lowered_witness.op_id,
                sequence=lowered_witness.sequence,
                action=lowered_witness.action,
                target=lowered_witness.target,
                payload=None,
                source=lowered_witness.source,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=_uk_lowered_op_provenance_tags(lowered_witness),
                witness_rule_id=(
                    _UK_SOURCE_PARENT_SUBSTITUTION_RANGE_PAYLOAD_RULE_ID
                    if source_parent_substitution_range_payload is not None
                    else None
                ),
            )
        )
    return ops
