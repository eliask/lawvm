from __future__ import annotations

from dataclasses import replace as dc_replace
import re
from lxml import etree as ET
from typing import Any, NamedTuple, Optional

from lawvm.core.ir import LegalAddress
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import _append_uk_effect_lowering_observation
from lawvm.uk_legislation.nlp_parser import US
from lawvm.uk_legislation.provision_extractor import _instruction_text_before_amendment_container
from lawvm.uk_legislation.source_context import (
    _source_ancestor_chain,
    _source_text_before_extracted_child,
)
from lawvm.uk_legislation.source_fragment_context import _source_lead_text_before_subordinate_rows
from lawvm.uk_legislation.uk_grafter import _clean_num
from lawvm.uk_legislation.xml_helpers import _tag


_SOURCE_DEFINITION_TERM_RE = re.compile(
    r"\b(?:in|of)\s+the\s+definition\s+of\s+[“\"'‘](?P<term>.*?)[”\"'’]",
    flags=re.I | re.S,
)
_SOURCE_SECTION_DEFINITION_CHILD_CONTEXT_RE = re.compile(
    r"\bin\s+section\s+(?P<section>[0-9A-Za-z]+)\b"
    r"(?:(?!\bin\s+section\b).){0,500}?"
    r"\bin\s+the\s+definition\s+of\s+[“\"'‘](?P<term>.*?)[”\"'’]"
    r"(?:(?!\bin\s+the\s+definition\b).){0,260}?"
    r"\bin\s+paragraph\s+\((?P<label>[0-9A-Za-z]+)\)",
    flags=re.I | re.S,
)
_SOURCE_DEFINITION_CHILD_CONTEXT_RE = re.compile(
    r"\bin\s+the\s+definition\s+of\s+[“\"'‘](?P<term>.*?)[”\"'’]"
    r"(?:(?!\bin\s+the\s+definition\b).){0,260}?"
    r"\bin\s+paragraph\s+\((?P<label>[0-9A-Za-z]+)\)"
    r"(?:\((?P<sublabel>[0-9A-Za-z]+)\))?",
    flags=re.I | re.S,
)
_SOURCE_DEFINITION_CHILD_RANGE_TO_END_RE = re.compile(
    r"^(?P<label>[A-Za-z]|[ivxlcdm]{1,8})\s+for\s+(?:the\s+)?words?\s+from\s+"
    r"[“\"'‘](?P<start>[^”\"'’]{1,300})[”\"'’]\s+to\s+the\s+end"
    r"(?:\s+of\s+(?:the\s+)?definition)?\s*,?\s+"
    r"substitut(?:e|ed)\s+[“\"'‘](?P<replacement>[^”\"'’]{1,500})"
    r"[”\"'’]\s*[;,.]?\s*$",
    flags=re.I | re.S,
)


UK_SOURCE_PARENT_DEFINITION_CHILD_AT_END_TEXT_INSERT_RULE_ID = (
    "uk_effect_source_parent_definition_child_at_end_text_insertion_patch"
)
UK_SOURCE_PARENT_DEFINITION_RANGE_TO_END_TEXT_PATCH_RULE_ID = (
    "uk_effect_source_parent_definition_range_to_end_text_patch"
)


class SourceDefinitionChildContext(NamedTuple):
    term: str
    label: str
    sublabel: str
    source_parent_id: str


class SourceDefinitionDirectChildContext(NamedTuple):
    term: str
    label: str


class SourceDefinitionParentChildContext(NamedTuple):
    term: str
    label: str
    sublabel: str


def _source_definition_term_from_ancestors(ancestors: tuple[ET._Element, ...]) -> str:
    for ancestor in ancestors:
        candidate_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not candidate_text:
            candidate_text = _instruction_text_before_amendment_container(ancestor)
        match = _SOURCE_DEFINITION_TERM_RE.search(candidate_text)
        if match is not None:
            return " ".join(match.group("term").split()).strip()
    return ""


def _source_definition_term_from_local_ancestor_context(
    ancestors: tuple[ET._Element, ...],
    *,
    start_index: int,
    extracted_el: Optional[ET._Element],
) -> str:
    """Find a definition term only in local instruction context for a child row.

    This deliberately avoids broad containers such as ``Pblock`` because they
    can contain unrelated sibling amendment paragraphs whose definition context
    must not be smuggled into the current row.
    """

    for ancestor in ancestors[start_index:]:
        if _tag(ancestor) not in {"P1para", "P2para", "P3para", "P4para", "P5para"}:
            continue
        candidate_text = _source_text_before_extracted_child(ancestor, extracted_el)
        if not candidate_text:
            candidate_text = _instruction_text_before_amendment_container(ancestor)
        match = _SOURCE_DEFINITION_TERM_RE.search(candidate_text)
        if match is not None:
            return " ".join(match.group("term").split()).strip()
    return ""


def _source_definition_term_from_parent_context(parent_context_text: str) -> str:
    """Return the first named definition term carried by one parent instruction.

    CLML occasionally wraps a quoted list of alternative definienda in a
    second pair of quotes (``definition of “ “X” or “Y””``).  The ordinary
    term regex quite correctly handles the common one-term form but would
    otherwise stop at the outer quote and return a malformed prefix.  The
    nested form is source syntax, so normalize only that bounded carrier and
    keep the first quoted term; replay's definition matcher owns the optional
    ``or “Y”`` continuation.
    """
    nested = re.search(
        r"\b(?:in|of)\s+the\s+definition\s+of\s+[“\"'‘]\s*"
        r"[“\"'‘](?P<term>[^”\"'’]{1,240})[”\"'’]",
        parent_context_text,
        flags=re.I | re.S,
    )
    if nested is not None:
        term = " ".join(nested.group("term").split()).strip()
        if term:
            return term
    match = _SOURCE_DEFINITION_TERM_RE.search(parent_context_text)
    if match is None:
        return ""
    return " ".join(match.group("term").split()).strip()


def _source_definition_term_from_payload(text: str) -> str:
    """Return the first quoted term of one source-carried definition entry.

    A ``BlockAmendment`` can carry only the new definition row while its
    parent owns the ``at the appropriate place`` instruction.  The payload is
    already parsed as a definition-entry carrier by the source lowering lane;
    this helper exposes its typed term for target binding without making
    replay rescan the raw formula.  It deliberately requires a definition
    predicate after the quote and bounds the term to the same width as the
    definition-entry grammar.
    """
    normalized = " ".join((text or "").split()).strip()
    if not normalized:
        return ""
    for match in re.finditer(
        r"[\u201c\"'\u2018]\s*(?P<term>[^\u201d\"'\u2019;]{1,240}?)\s*"
        r"[\u201d\"'\u2019]",
        normalized,
        flags=re.I | re.S,
    ):
        term = " ".join(match.group("term").split()).strip()
        if not term:
            continue
        tail = normalized[match.end() : match.end() + 320].lower()
        if re.search(
            r"\b(?:means|includes|has\s+the\s+meaning(?:\s+given)?|"
            r"has\s+the\s+same\s+meaning|have\s+the\s+same\s+meaning|"
            r"is\s+to\s+be\s+construed|shall\s+be\s+construed)\b",
            tail,
            flags=re.I,
        ):
            return term
    return ""


UK_SOURCE_DEFINITION_ENTRY_TARGET_REFINED_RULE_ID = (
    "uk_effect_source_definition_entry_target_refined"
)


def refine_source_definition_entry_target(
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
    fragment: dict[str, str],
    target_ref: str,
    extracted_el: Optional[ET._Element],
    extracted_text: Optional[str],
    lowering_rejections_out: Optional[list[dict[str, Any]]],
) -> LegalAddress:
    """Bind a source-proved broad schedule target to one definition entry.

    The source parser may know the exact definition term while the effect feed
    only supplies ``Schedule 1``.  Refinement is admitted only for a typed
    source fragment explicitly marked ``source_definition_entry`` and only
    when the target is the supplements schedule itself.  A missing term,
    child/facet target, or already-refined target remains unchanged so the
    normal replay resolver can preserve a blocking residual.
    """
    fragment_rule_id = str(fragment.get("rule_id") or "")
    if str(fragment.get("target_refinement") or "") != "source_definition_entry" and (
        fragment_rule_id
        not in {
            "uk_effect_appropriate_place_definition_entry_insert_text_patch",
            "uk_effect_source_carried_deictic_definition_entry_insert_text_patch",
            "uk_effect_source_carried_definition_entry_insert_text_patch",
            "uk_effect_source_carried_definition_entry_substitution_text_patch",
            "uk_effect_source_definition_entry_internal_text_omission",
            "uk_effect_source_definition_entry_internal_text_insertion",
            "uk_effect_source_definition_entry_internal_text_substitution",
            "uk_effect_source_definition_entry_after_insert",
            "uk_effect_source_definition_entry_before_insert",
            "uk_effect_source_definition_entry_repeal",
        }
    ):
        return target
    if target.special is not None or target.root != "supplements":
        return target
    original = str(fragment.get("original") or "")
    # Appropriate-place insertions resolve their own alphabetical boundary
    # against the marked definition carrier.  The inserted term is absent by
    # construction, so making it a target would turn a valid insertion into a
    # target-not-found residual.
    if (
        fragment_rule_id == "uk_effect_appropriate_place_definition_entry_insert_text_patch"
        or original.startswith("TEXT_APPROPRIATE_DEFINITION_ENTRY_")
    ):
        return target
    # A substitution must prove that the old definition entry exists before a
    # schedule_entry target can be admitted.  Lowering has only source facts;
    # leave a broad target for replay's typed definition rewrite/residual lane
    # instead of converting a missing live entry into a guessed target.
    if fragment_rule_id == "uk_effect_source_carried_definition_entry_substitution_text_patch":
        return target
    if not target.path or str(target.path[-1][0]).lower() != "schedule":
        return target
    if original.startswith("TEXT_AFTER_DEFINITION_"):
        # An after-definition insertion targets the existing anchor entry; the
        # inserted definition itself is intentionally absent before replay.
        term = " ".join(
            str(fragment.get("source_anchor_definition_term") or "").split()
        ).strip()
        if not term:
            return target
    else:
        term = " ".join(
            str(
                fragment.get("source_definition_term")
                or fragment.get("definition_term")
                or ""
            ).split()
        ).strip()
    if not term:
        return target
    if target.path and str(target.path[-1][0]).lower() == "schedule_entry":
        return target
    refined = dc_replace(
        target,
        path=target.path + (("schedule_entry", term),),
        special=None,
    )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_SOURCE_DEFINITION_ENTRY_TARGET_REFINED_RULE_ID,
        family="target_resolution_recovery",
        reason_code="source_definition_entry_target_refined",
        reason=(
            "The affecting source names one definition entry while the feed "
            "target is a broad supplements schedule.  Lowering carries the "
            "typed definition term into a rooted schedule-entry target; replay "
            "must still prove one matching enacted entry."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "original_target": legal_address_identity_token(target),
            "refined_target": legal_address_identity_token(refined),
            "source_definition_term": term,
            "source_rule_id": str(fragment.get("rule_id") or ""),
        },
    )
    return refined


def source_definition_child_range_to_end_fragment(
    *,
    extracted_el: Optional[ET._Element],
    source_root: Optional[ET._Element],
    extracted_text: Optional[str],
) -> Optional[dict[str, str]]:
    """Lower a term-less child row using its immediate definition parent.

    The affecting source can split ``in the definition of “X”`` into a parent
    row and a child ``P4`` such as ``ii for the words from “Y” to the end ...``.
    The child alone is not replay authority.  This carrier is admitted only
    when the exact immediate parent supplies a unique definition term; it then
    emits the same bounded selector used by the canonical definition-range
    parser, with source-parent provenance for the evidence ledger.
    """
    if extracted_el is None or source_root is None:
        return None
    if str(_tag(extracted_el) or "") not in {"P1", "P2", "P3", "P4", "P5", "P6"}:
        return None
    row_text = " ".join((extracted_text or "").split()).strip()
    match = _SOURCE_DEFINITION_CHILD_RANGE_TO_END_RE.fullmatch(row_text)
    if match is None:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return None
    parent = ancestors[0]
    parent_context_text = _source_text_before_extracted_child(parent, extracted_el)
    term = _source_definition_term_from_parent_context(parent_context_text)
    if not term:
        return None
    source_parent_id = str(parent.get("id") or "")
    if not source_parent_id:
        source_parent_id = next(
            (str(candidate.get("id")) for candidate in ancestors[1:] if candidate.get("id")),
            "",
        )
    start = " ".join(match.group("start").split()).strip()
    replacement = " ".join(match.group("replacement").split()).strip()
    if not source_parent_id or not start or not replacement:
        return None
    return {
        "original": f"TEXT_IN_DEFINITION_{term}{US}FROM{US}{start}{US}TO_END",
        "replacement": replacement,
        "source_parent_id": source_parent_id,
        "source_definition_term": term,
        "source_unscoped_match_text": row_text,
        "source_child_label": " ".join(match.group("label").split()).strip(),
        "rule_id": UK_SOURCE_PARENT_DEFINITION_RANGE_TO_END_TEXT_PATCH_RULE_ID,
    }


def _source_definition_child_context_for_direct_section_paragraph(
    *,
    target: LegalAddress,
    parent_context_text: str,
) -> SourceDefinitionDirectChildContext:
    path = target.path
    if len(path) != 2:
        return SourceDefinitionDirectChildContext(term="", label="")
    section_kind, section_label = path[0]
    child_kind, child_label = path[1]
    if str(section_kind or "").lower() != "section" or str(child_kind or "").lower() != "paragraph":
        return SourceDefinitionDirectChildContext(term="", label="")
    match = _SOURCE_SECTION_DEFINITION_CHILD_CONTEXT_RE.search(parent_context_text)
    if match is None:
        return SourceDefinitionDirectChildContext(term="", label="")
    if _clean_num(match.group("section")) != _clean_num(str(section_label or "")):
        return SourceDefinitionDirectChildContext(term="", label="")
    label = _clean_num(match.group("label"))
    if label != _clean_num(str(child_label or "")):
        return SourceDefinitionDirectChildContext(term="", label="")
    term = " ".join(match.group("term").split()).strip()
    return SourceDefinitionDirectChildContext(term=term, label=label)


def _source_definition_child_context_from_parent(
    parent_context_text: str,
) -> SourceDefinitionParentChildContext:
    match = _SOURCE_DEFINITION_CHILD_CONTEXT_RE.search(parent_context_text)
    if match is None:
        return SourceDefinitionParentChildContext(term="", label="", sublabel="")
    term = " ".join(match.group("term").split()).strip()
    label = _clean_num(match.group("label"))
    sublabel = " ".join((match.group("sublabel") or "").split()).strip()
    return SourceDefinitionParentChildContext(term=term, label=label, sublabel=sublabel)


def _source_row_names_explicit_target_context(row_text: str) -> bool:
    # Quoted payloads often contain legal references ("in section 2A") that are
    # inserted text, not a competing source target. Strip quoted segments before
    # deciding that the child row overrides parent definition context.
    text_without_quotes = re.sub(r"[“\"'‘][^”\"'’]{0,800}[”\"'’]", "", row_text)
    return bool(
        re.search(
            r"\bin\s+(?:section|schedule|subsection|paragraph|article|regulation)\b",
            text_without_quotes,
            flags=re.I,
        )
    )


def _scope_fragment_substitutions_to_source_definition_parent(
    *,
    fragments: list[dict[str, str]],
    extracted_el: Optional[ET._Element],
    source_root: Optional[ET._Element],
    extracted_text: Optional[str],
    target: LegalAddress,
) -> list[dict[str, str]]:
    """Scope generic child-row text patches when the source parent names a definition."""
    if not fragments:
        return fragments
    row_text = " ".join((extracted_text or "").split())
    row_definition_term = _source_definition_term_from_parent_context(row_text)
    if _source_row_names_explicit_target_context(row_text) and not (
        row_definition_term
        and target.special is None
        and target.root == "supplements"
        and target.path
        and str(target.path[-1][0]).lower() == "schedule"
    ):
        return fragments
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return fragments
    parent = ancestors[0]
    parent_context_text = _source_text_before_extracted_child(parent, extracted_el)
    # A directly extracted P1/P2/P3 row often carries the complete formula in
    # ``extracted_text`` rather than in a preceding sibling.  Keep that typed
    # source context in the fragment as well; otherwise a broad Schedule 1
    # target loses the definition term before replay and is forced back into a
    # whole-schedule text search.
    source_definition_context_text = parent_context_text
    if not source_definition_context_text:
        source_definition_context_text = " ".join((extracted_text or "").split())
    direct_child_context = _source_definition_child_context_for_direct_section_paragraph(
        target=target,
        parent_context_text=parent_context_text,
    )
    child_definition_term = direct_child_context.term
    child_definition_label = direct_child_context.label
    child_definition_sublabel = ""
    if not child_definition_term:
        parent_child_context = _source_definition_child_context_from_parent(parent_context_text)
        child_definition_term = parent_child_context.term
        child_definition_label = parent_child_context.label
        child_definition_sublabel = parent_child_context.sublabel
    definition_term = _source_definition_term_from_parent_context(
        source_definition_context_text
    )
    if not definition_term:
        return fragments
    # A child amendment row is excluded from ``parent_context_text`` by
    # construction, so a parent such as ``in the definition of ...`` cannot
    # itself carry the child label.  For the narrow source production
    # ``at the end of paragraph (a), insert ...``, bind that label only when the
    # typed target's terminal paragraph agrees with the explicit source label.
    # This keeps the source-parent definition proof while refusing a bare
    # repeated ``paragraph (a)`` mention to widen an unrelated target.
    if not child_definition_term:
        at_end_child_match = re.search(
            r"\bat\s+the\s+end\s+of\s+paragraph\s*"
            r"\((?P<label>[0-9A-Za-z]+)\)",
            row_text,
            flags=re.I,
        )
        target_path = target.path
        target_terminal_kind = (
            str(target_path[-1][0] or "").lower() if target_path else ""
        )
        target_terminal_label = (
            _clean_num(str(target_path[-1][1] or "")) if target_path else ""
        )
        if (
            at_end_child_match is not None
            and target_terminal_kind == "paragraph"
            and target_terminal_label
            and target_terminal_label
            == _clean_num(at_end_child_match.group("label"))
        ):
            child_definition_term = definition_term
            child_definition_label = target_terminal_label
    scoped: list[dict[str, str]] = []
    changed = False
    source_parent_id = str(parent.get("id") or "")
    if not source_parent_id:
        source_parent_id = next(
            (str(candidate.get("id")) for candidate in ancestors[1:] if candidate.get("id")),
            "",
        )
    for fragment in fragments:
        original = str(fragment.get("original") or "")
        replacement = str(fragment.get("replacement") or "")
        scoped_fragment = dict(fragment)
        # Preserve the exact source-owned definition term for broad schedule
        # text patches.  This is evidence for a later typed target refinement,
        # not replay authority by itself; replay still requires one live,
        # source-marked schedule entry with the same typed discriminator.
        if (
            definition_term
            and target.special is None
            and target.root == "supplements"
            and target.path
            and str(target.path[-1][0]).lower() == "schedule"
        ):
            scoped_fragment.setdefault("source_definition_term", definition_term)
            scoped_fragment.setdefault("source_parent_id", source_parent_id)
            # Generic fragment substitutions retain the source term as
            # evidence, but do not acquire target-binding authority merely
            # because a raw row contains ``definition of``.  The canonical
            # source-carried definition parsers stamp a stable rule id; only
            # those typed carriers may request schedule_entry refinement.
            if str(scoped_fragment.get("rule_id") or "") in {
                "uk_effect_appropriate_place_definition_entry_insert_text_patch",
                "uk_effect_source_carried_deictic_definition_entry_insert_text_patch",
                "uk_effect_source_carried_definition_entry_insert_text_patch",
                "uk_effect_source_carried_definition_entry_substitution_text_patch",
            }:
                scoped_fragment.setdefault("target_refinement", "source_definition_entry")
        omit_paragraph_match = re.fullmatch(r"TEXT_OMIT_PARAGRAPH_(?P<lbl>.+)", original)
        range_match = re.fullmatch(r"TEXT_FROM_(?P<start>.+)_TO_(?P<end>.+)", original)
        if omit_paragraph_match is not None:
            lbl = omit_paragraph_match.group("lbl").strip()
            if definition_term:
                scoped_fragment["original"] = (
                    f"TEXT_DEFINITION_CHILD_PARAGRAPH_{definition_term}{US}{lbl}"
                )
                scoped_fragment["source_parent_id"] = source_parent_id
                scoped_fragment["source_definition_term"] = definition_term
                scoped_fragment["source_child_label"] = lbl
                scoped_fragment["rule_id"] = "uk_effect_definition_child_repeal_text_patch"
                changed = True
                tail_connector = str(fragment.get("tail_connector") or "").strip().lower()
                if tail_connector in {"and", "or"}:
                    scoped.append(
                        {
                            "original": (
                                f"TEXT_DEFINITION_CHILD_PARAGRAPH_{definition_term}"
                                f"{US}{lbl}{US}BEFORE_FINAL{US}{tail_connector}"
                            ),
                            "replacement": "",
                            "source_parent_id": source_parent_id,
                            "source_definition_term": definition_term,
                            "source_child_label": lbl,
                            "source_child_preceding_connector": tail_connector,
                            "rule_id": "uk_effect_definition_child_repeal_text_patch",
                        }
                    )
        elif range_match is not None:
            start = range_match.group("start").strip()
            end = range_match.group("end").strip()
            if start and end and end != "END":
                scoped_fragment["original"] = (
                    f"TEXT_IN_DEFINITION_{definition_term}{US}FROM{US}{start}{US}TO{US}{end}"
                )
                scoped_fragment["source_parent_id"] = source_parent_id
                scoped_fragment["source_definition_term"] = definition_term
                scoped_fragment["source_unscoped_match_text"] = original
                scoped_fragment["rule_id"] = "uk_effect_source_parent_definition_range_text_patch"
                changed = True
        elif original and replacement.startswith(original):
            if child_definition_term and child_definition_label:
                scoped_fragment["original"] = (
                    f"TEXT_IN_DEFINITION_CHILD_PARAGRAPH_{child_definition_term}"
                    f"{US}{child_definition_label}{US}AFTER{US}{original}"
                )
                scoped_fragment["source_child_label"] = child_definition_label
                scoped_fragment["rule_id"] = (
                    "uk_effect_source_parent_definition_child_after_quoted_anchor_insert_text_patch"
                )
            else:
                scoped_fragment["original"] = f"TEXT_IN_DEFINITION_{definition_term}{US}AFTER{US}{original}"
                scoped_fragment["rule_id"] = "uk_effect_source_parent_definition_after_quoted_anchor_insert_text_patch"
            scoped_fragment["source_parent_id"] = source_parent_id
            scoped_fragment["source_definition_term"] = child_definition_term or definition_term
            scoped_fragment["source_unscoped_match_text"] = original
            changed = True
        elif (
            original == "TEXT_FROM__TO_END"
            and str(fragment.get("rule_id") or "")
            == "uk_effect_at_end_text_insertion_patch"
            and child_definition_term
            and child_definition_label
        ):
            scoped_fragment["original"] = (
                f"TEXT_IN_DEFINITION_CHILD_PARAGRAPH_{child_definition_term}"
                f"{US}{child_definition_label}{US}AT_END"
            )
            scoped_fragment["source_parent_id"] = source_parent_id
            scoped_fragment["source_definition_term"] = child_definition_term
            scoped_fragment["source_child_label"] = child_definition_label
            scoped_fragment["source_unscoped_match_text"] = original
            scoped_fragment["rule_id"] = (
                UK_SOURCE_PARENT_DEFINITION_CHILD_AT_END_TEXT_INSERT_RULE_ID
            )
            changed = True
        elif (
            original
            and replacement
            and child_definition_term
            and child_definition_label
            and not original.startswith("TEXT_")
        ):
            scoped_fragment["original"] = (
                f"TEXT_IN_DEFINITION_CHILD_PARAGRAPH_{child_definition_term}"
                f"{US}{child_definition_label}{US}{original}"
            )
            scoped_fragment["source_parent_id"] = source_parent_id
            scoped_fragment["source_definition_term"] = child_definition_term
            scoped_fragment["source_child_label"] = child_definition_label
            if child_definition_sublabel:
                scoped_fragment["source_child_sublabel"] = child_definition_sublabel
            scoped_fragment["source_unscoped_match_text"] = original
            scoped_fragment["rule_id"] = (
                "uk_effect_source_parent_definition_child_substitution_text_patch"
            )
            changed = True
        scoped.append(scoped_fragment)
    return scoped if changed else fragments


def _source_definition_child_refined_target(
    *,
    target: LegalAddress,
    fragment: dict[str, str],
) -> Optional[LegalAddress]:
    fragment_rule_id = str(fragment.get("rule_id") or "")
    if fragment_rule_id not in {
        "uk_effect_source_parent_definition_child_after_quoted_anchor_insert_text_patch",
        "uk_effect_source_carried_definition_child_at_end_insert_text_patch",
        UK_SOURCE_PARENT_DEFINITION_CHILD_AT_END_TEXT_INSERT_RULE_ID,
    }:
        return None
    path = target.path
    if len(path) < 2:
        return None
    if str(path[0][0] or "").lower() != "section":
        return None
    if fragment_rule_id == UK_SOURCE_PARENT_DEFINITION_CHILD_AT_END_TEXT_INSERT_RULE_ID:
        if str(path[-1][0] or "").lower() != "paragraph":
            return None
        if len(path) > 2 and any(
            str(kind or "").lower() != "subsection" for kind, _label in path[1:-1]
        ):
            return None
        source_child_label = str(path[-1][1] or "")
    else:
        if str(path[1][0] or "").lower() != "paragraph":
            return None
        source_child_label = str(path[1][1] or "")
    if _clean_num(source_child_label) != _clean_num(str(fragment.get("source_child_label") or "")):
        return None
    return dc_replace(
        target,
        path=(path[0],),
        ordinals=tuple((index, ordinal) for index, ordinal in target.ordinals if index == 0),
    )


def _source_definition_child_context_from_ancestors(
    ancestors: tuple[ET._Element, ...],
) -> SourceDefinitionChildContext:
    for ancestor in ancestors:
        candidate_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not candidate_text:
            candidate_text = _instruction_text_before_amendment_container(ancestor)
        parent_child_context = _source_definition_child_context_from_parent(candidate_text)
        if parent_child_context.term and parent_child_context.label:
            return SourceDefinitionChildContext(
                parent_child_context.term,
                parent_child_context.label,
                parent_child_context.sublabel,
                str(ancestor.get("id") or ""),
            )
    return SourceDefinitionChildContext("", "", "", "")
