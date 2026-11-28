from dataclasses import dataclass, replace as dc_replace
import re
from lxml import etree as ET
from typing import Any, NamedTuple

from lawvm.core.ir import LegalAddress
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.definition_grammar import (
    predicate_substring_regex,
    predicate_substrings,
)
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.nlp_parser import US
from lawvm.uk_legislation.provision_extractor import _instruction_text_before_amendment_container
from lawvm.uk_legislation.source_context import (
    _source_ancestor_chain,
    _source_text_before_extracted_child,
    _unique_source_ancestor_chain_by_tag_text,
)
from lawvm.uk_legislation.source_definition_context import (
    UK_SOURCE_PARENT_DEFINITION_CHILD_AT_END_TEXT_INSERT_RULE_ID,
    UK_SOURCE_PARENT_DEFINITION_RANGE_TO_END_TEXT_PATCH_RULE_ID,
    _source_definition_child_context_from_ancestors,
    _source_definition_child_refined_target,
    _source_definition_term_from_payload,
    _source_definition_term_from_ancestors,
    _source_definition_term_from_local_ancestor_context,
)
from lawvm.uk_legislation.source_fragment_context import (
    _source_lead_text_before_subordinate_rows,
    _source_local_instruction_text_for_carried_payload,
)
from lawvm.uk_legislation.uk_grafter import _clean_num
from lawvm.uk_legislation.xml_helpers import _direct_structural_num, _tag, _text_content

_SOURCE_CARRIED_FRAGMENT_ACTION_RE = compile_classifier_regex(
    r"\b(?:omit|repeal|substitute|insert)\b",
    flags=re.I,
          classifier_id="uk_legislation.source_definition_fragments.source_carried_fragment_action_re",
          enable_prefilter=True,
)

# A carried definition payload may borrow an instruction from its nearest
# source carrier, but broad document containers are not source ownership
# boundaries.  Their flattened text includes unrelated sibling amendments;
# searching them can bind a complete inserted section to an earlier
# ``after the definition of ...`` clause.  Keep the local P*/Pblock carriers
# eligible and stop at the first document-wide containers.
_SOURCE_DEFINITION_CONTEXT_DOCUMENT_TAGS = frozenset(
    {
        "Legislation",
        "Primary",
        "Secondary",
        "Body",
        "Part",
        "Chapter",
        "Schedule",
        "ScheduleBody",
    }
)


def _source_definition_context_is_local(ancestor: ET._Element) -> bool:
    return _tag(ancestor) not in _SOURCE_DEFINITION_CONTEXT_DOCUMENT_TAGS

# Source-owned definition-entry edits that are easy to misclassify as a
# schedule-list mutation.  These productions deliberately require a named
# definition entry in the same source clause; a bare quoted-word omission or
# insertion remains owned by the ordinary text-fragment parser.  The returned
# selectors are still legacy-compatible sentinels at the phase waist, but the
# source formula (term, anchor, and action) is captured here once and replay
# consumes only that typed fragment.
UK_SOURCE_DEFINITION_ENTRY_INTERNAL_OMISSION_RULE_ID = (
    "uk_effect_source_definition_entry_internal_text_omission"
)
UK_SOURCE_DEFINITION_ENTRY_INTERNAL_INSERT_RULE_ID = (
    "uk_effect_source_definition_entry_internal_text_insertion"
)
UK_SOURCE_DEFINITION_ENTRY_AFTER_INSERT_RULE_ID = (
    "uk_effect_source_definition_entry_after_insert"
)
UK_SOURCE_DEFINITION_ENTRY_BEFORE_INSERT_RULE_ID = (
    "uk_effect_source_definition_entry_before_insert"
)
UK_SOURCE_DEFINITION_ENTRY_REPEAL_RULE_ID = (
    "uk_effect_source_definition_entry_repeal"
)
UK_SOURCE_DEFINITION_ENTRY_INTERNAL_SUBSTITUTION_RULE_ID = (
    "uk_effect_source_definition_entry_internal_text_substitution"
)

_SOURCE_DEFINITION_ENTRY_QUOTED_TERM = r"[\u201c\"'\u2018](?P<term>[^\u201d\"'\u2019]{1,240})[\u201d\"'\u2019]"
_SOURCE_DEFINITION_ENTRY_QUOTED_TEXT = r"[\u201c\"'\u2018](?P<text>[^\u201d\"'\u2019]{1,500})[\u201d\"'\u2019]"
# Pattern sources for the definition-entry recognizers below.  They interpolate
# only module constants and the fixed predicate vocabulary, so each is composed
# once at import.
_SOURCE_DEFINITION_ENTRY_ANCHORED_INSERT_PATTERN = (
    rf"\bin\s+(?:the\s+)?(?:definition\s+of|entry\s+(?:headed|that\s+begins))\s+"
    rf"{_SOURCE_DEFINITION_ENTRY_QUOTED_TERM}"
    rf"[^.;]{{0,320}}?\b(?P<direction>before|after)\s+"
    rf"[\u201c\"'\u2018](?P<anchor>[^\u201d\"'\u2019]{{1,300}})[\u201d\"'\u2019]"
    rf"[^.;]{{0,100}}?\binsert(?:ed|ion)?\s*[^\u201c\"'\u2018\u2019\u201d]*"
    rf"{_SOURCE_DEFINITION_ENTRY_QUOTED_TEXT}"
)
_SOURCE_DEFINITION_ENTRY_PAYLOAD_INSERT_PATTERN = (
    rf"\b(?P<direction>after|before)\s+(?:the\s+)?entry\s+(?P<entry_form>that\s+begins|headed|for)\s+"
    rf"{_SOURCE_DEFINITION_ENTRY_QUOTED_TERM}"
    rf".{{0,500}}?\binsert\s*[\u2014\u2013-]\s*(?P<payload>.+?)\s*\.?$"
)
_SOURCE_DEFINITION_COMPLETE_SUBSTITUTION_PATTERN = (
    rf"\bfor\s+(?:the\s+)?definition\s+of\s+"
    rf"{_SOURCE_DEFINITION_ENTRY_QUOTED_TERM}"
    rf".{{0,260}}?\bsubstitute\s*[\u2014\u2013-]?\s*"
    rf"(?P<payload>.+?)\s*\.?$"
)
_SOURCE_DEFINITION_PAYLOAD_INSERT_PATTERN = (
    rf"\b(?P<direction>after|before)\s+(?:the\s+)?definition\s+of\s+"
    rf"{_SOURCE_DEFINITION_ENTRY_QUOTED_TERM}"
    rf".{{0,500}}?\binsert\s*[\u2014\u2013-]?\s*(?P<payload>.+?)\s*\.?$"
)
_APPROPRIATE_PLACE_DEFINITION_ENTRY_PATTERN = (
    r"[\"“][^\"”]{1,160}[\"”]\s*(?:,\s*[^;]{1,180})?\s+"
    rf"(?:{predicate_substring_regex(with_includes=True)})\b"
)
_SOURCE_DEFINITION_ENTRY_TRAILING_CONJUNCTION_RE = compile_classifier_regex(
    r"^(?:[,;]\s*+)?+(?:and|or)$",
    flags=re.I,
    classifier_id="uk.source_definition.trailing_conjunction",
)
_SOURCE_DEFINITION_ENTRY_SUBSTITUTION_RE = compile_classifier_regex(
    r"(?:\bin\s++(?:the\s++)?+definition\s++of|\bof\s++the\s++definition\s++of)\s++"
    r"[\u201c\"'\u2018](?P<definition_term>[^\u201d\"'\u2019]{1,240})"
    r"[\u201d\"'\u2019]"
    # Some Parliamentary drafting inserts the abbreviation ``etc.`` between
    # the named definition and the operative ``for ... substitute`` formula.
    # Consume that one bounded abbreviation explicitly; the ordinary bounded
    # span then remains unable to cross an unrelated sentence boundary.
    r"(?:\s++etc\.)?+"
    r"[^.;]{0,320}?\bfor\s++(?:the\s++)?+(?:words?\s++)?+"
    r"[\u201c\"'\u2018](?P<anchor>[^\u201d\"'\u2019]{1,500})"
    r"[\u201d\"'\u2019]"
    r"[^.;]{0,120}?(?:there\s++shall\s++be\s++)?+substitut(?:e|ed)\s++"
    r"(?:(?:the\s++)?+words?\s++)?+"
    r"[\u201c\"'\u2018](?P<replacement>[^\u201d\"'\u2019]{1,500})"
    r"[\u201d\"'\u2019]",
    flags=re.I | re.S,
    classifier_id="uk.source_definition.entry_substitution",
)
_SOURCE_DEFINITION_ENTRY_FOR_SUBSTITUTION_RE = compile_classifier_regex(
    r"\bin\s++(?:the\s++)?+entry\s++(?:headed|that\s++begins|for)\s++"
    r"[\u201c\"'\u2018](?P<definition_term>[^\u201d\"'\u2019]{1,240})"
    r"[\u201d\"'\u2019]"
    r"[^.;]{0,320}?\bfor\s++(?:the\s++)?+(?:words?\s++)?+"
    r"[\u201c\"'\u2018](?P<anchor>[^\u201d\"'\u2019]{1,500})"
    r"[\u201d\"'\u2019]"
    r"[^.;]{0,120}?(?:there\s++shall\s++be\s++)?+substitut(?:e|ed)\s++"
    r"(?:(?:the\s++)?+words?\s++)?+"
    r"[\u201c\"'\u2018](?P<replacement>[^\u201d\"'\u2019]{1,500})"
    r"[\u201d\"'\u2019]",
    flags=re.I | re.S,
    classifier_id="uk.source_definition.entry_for_substitution",
)
_SOURCE_DEFINITION_CONTEXT_RE = compile_classifier_regex(
    r"\b(?:definitions?|words?\s+and\s+expressions?\s+defined)\b",
    flags=re.I,
    classifier_id="uk.source_definition.definition_context",
)


def _has_definition_entry_context(
    *,
    text: str,
    source_root: ET._Element | None,
    extracted_el: ET._Element | None,
) -> bool:
    """Require source-owned definition-list context for a bare entry repeal.

    Some UK source rows carry only ``omit the entry for ...`` while their
    immediate parent says ``In Schedule 1 (words and expressions defined)``.
    The row alone is indistinguishable from a schedule/table entry repeal, so
    the parent carrier is part of the typed source witness.  Restrict the
    context vocabulary to explicit definitions phrases; ``defined expressions``
    in an index schedule does not qualify.
    """
    if _SOURCE_DEFINITION_CONTEXT_RE.search(text):
        return True
    for ancestor in _source_ancestor_chain(source_root, extracted_el):
        lead = _source_text_before_extracted_child(ancestor, extracted_el)
        if _SOURCE_DEFINITION_CONTEXT_RE.search(lead):
            return True
    return False


def source_definition_entry_text_fragments(
    *,
    effect_type: str,
    extracted_text: str | None,
    source_root: ET._Element | None = None,
    extracted_el: ET._Element | None = None,
) -> tuple[dict[str, str], ...]:
    """Parse direct source formulas that edit a named definition entry.

    The effects feed often describes these rows only as ``words inserted`` or
    ``words omitted`` and points at the containing Schedule 1.  A structural
    schedule-list lowerer must not consume them: the source explicitly owns a
    text anchor inside one named entry.  This parser is source-local and
    bounded; it emits no operation authority by itself.
    """
    normalized_effect_type = " ".join(str(effect_type or "").lower().split())
    if normalized_effect_type not in {
        "word inserted",
        "words inserted",
        "word omitted",
        "words omitted",
        "word repealed",
        "words repealed",
        "word substituted",
        "words substituted",
        # Some archived P3 rows are typed only as ``amended`` even though the
        # source clause itself carries the complete quoted substitution.
        "amended",
    }:
        return ()
    text = " ".join((extracted_text or "").split()).strip()
    if not text:
        return ()

    # ``In the entry that begins/headed X, omit Y`` and the longer
    # ``in Schedule 1 ..., in the definition of X, omit Y`` forms.
    omission_patterns = (
        rf"\bin\s+(?:the\s+)?entry\s+(?:that\s+begins|headed)\s+{_SOURCE_DEFINITION_ENTRY_QUOTED_TERM}"
        rf"[^.;]{{0,220}}?\bomit\s+(?:the\s+)?(?:words?\s+)?{_SOURCE_DEFINITION_ENTRY_QUOTED_TEXT}",
        rf"\bin\s+(?:the\s+)?definition\s+of\s+{_SOURCE_DEFINITION_ENTRY_QUOTED_TERM}"
        rf"[^.;]{{0,260}}?\b(?:omit|repeal)\s+(?:the\s+)?(?:words?\s+)?{_SOURCE_DEFINITION_ENTRY_QUOTED_TEXT}",
    )
    for pattern in omission_patterns:
        match = re.search(pattern, text, flags=re.I | re.S)
        if match is None:
            continue
        term = " ".join(match.group("term").split()).strip()
        anchor = " ".join(match.group("text").split()).strip()
        if not term or not anchor:
            continue
        return (
            {
                "original": f"TEXT_IN_DEFINITION_{term}{US}DELETE{US}{anchor}",
                "replacement": "",
                "source_definition_term": term,
                "source_definition_anchor": anchor,
                "target_refinement": "source_definition_entry",
                "rule_id": UK_SOURCE_DEFINITION_ENTRY_INTERNAL_OMISSION_RULE_ID,
            },
        )

    # ``in the definition of X, for Y substitute Z`` (including the OPC
    # ``for words Y there shall be substituted Z`` spelling) is an exact
    # source-owned edit inside one named definition entry.  Keep this
    # production separate from the generic substitution parser: the named
    # term and quoted preimage are the proof that the broad feed target may be
    # refined, while replay still proves one live entry and one anchor.
    text_casefold = text.casefold()
    substitution_match = (
        _SOURCE_DEFINITION_ENTRY_SUBSTITUTION_RE.search(text)
        if "for " in text_casefold and "substitut" in text_casefold
        else None
    )
    if substitution_match is None and "entry " in text_casefold and "for " in text_casefold:
        entry_substitution_match = _SOURCE_DEFINITION_ENTRY_FOR_SUBSTITUTION_RE.search(text)
        if entry_substitution_match is not None and _has_definition_entry_context(
            text=text,
            source_root=source_root,
            extracted_el=extracted_el,
        ):
            substitution_match = entry_substitution_match
    if substitution_match is not None and re.search(
        r"\b(?:first|second|third|fourth|fifth)\s+place\b"
        r"|\(\s*before\s+[\u201c\"'\u2018]",
        text[substitution_match.start() : substitution_match.end()],
        flags=re.I,
    ):
        # An occurrence/parenthetical qualifier is semantic selector scope,
        # not incidental definition context.  The canonical fragment parser
        # owns that qualifier and carries its occurrence into replay; letting
        # the broader definition-entry carrier win here would erase it while
        # retaining the same quoted preimage.
        substitution_match = None
    if substitution_match is not None:
        trailing_source = text[substitution_match.end() :].strip().strip(".;").strip()
        if not trailing_source or _SOURCE_DEFINITION_ENTRY_TRAILING_CONJUNCTION_RE.fullmatch(
            trailing_source
        ):
            term = " ".join(substitution_match.group("definition_term").split()).strip()
            anchor = " ".join(substitution_match.group("anchor").split()).strip()
            replacement = " ".join(
                substitution_match.group("replacement").split()
            ).strip()
            if term and anchor and replacement:
                return (
                    {
                        "original": f"TEXT_IN_DEFINITION_{term}{US}REPLACE{US}{anchor}",
                        "replacement": replacement,
                        "source_definition_term": term,
                        "source_definition_anchor": anchor,
                        "target_refinement": "source_definition_entry",
                        "rule_id": UK_SOURCE_DEFINITION_ENTRY_INTERNAL_SUBSTITUTION_RULE_ID,
                    },
                )

    # ``in the definition/entry X, before|after Y insert Z``.  The paragraph
    # qualifier, when present, is source context; replay still proves the
    # unique named definition entry and anchor before changing text.
    insert_match = re.search(
        _SOURCE_DEFINITION_ENTRY_ANCHORED_INSERT_PATTERN,
        text,
        flags=re.I | re.S,
    )
    if insert_match is not None:
        # The bounded quote capture above deliberately does not attempt to
        # parse nested quoted definitions.  If material text remains after the
        # captured closing quote, this is a nested-quote source clause owned by
        # the canonical fragment parser, not this simple definition-entry
        # production; reject the candidate rather than truncating the payload
        # at the first inner quote.
        trailing_source = text[insert_match.end() :].strip().strip(".;").strip()
        if trailing_source and not _SOURCE_DEFINITION_ENTRY_TRAILING_CONJUNCTION_RE.fullmatch(
            trailing_source
        ):
            insert_match = None
        # ``after ... in both places where it appears`` is the canonical
        # all-occurrences construction.  Leave that richer selector to the
        # existing text-fragment parser instead of collapsing it to one
        # ordinary ``AFTER`` anchor here.
        if insert_match is not None and re.search(
            r"\b(?:both\s+places(?:\s+where\s+it\s+appears)?|each\s+(?:occurrence|occasion))\b",
            text[insert_match.start() :],
            flags=re.I,
        ):
            insert_match = None
    if insert_match is not None:
        term = " ".join(insert_match.group("term").split()).strip()
        anchor = " ".join(insert_match.group("anchor").split()).strip()
        inserted = " ".join(insert_match.group("text").split()).strip()
        direction = str(insert_match.group("direction") or "").lower()
        if term and anchor and inserted and direction in {"before", "after"}:
            replacement = inserted
            if direction == "after":
                joiner = "" if inserted.startswith((" ", ",", ".", ";", ":", ")")) else " "
                replacement = f"{anchor}{joiner}{inserted}"
            return (
                {
                    "original": f"TEXT_IN_DEFINITION_{term}{US}{direction.upper()}{US}{anchor}",
                    "replacement": replacement,
                    "source_definition_term": term,
                    "source_definition_anchor": anchor,
                    "source_definition_inserted_text": inserted,
                    "target_refinement": "source_definition_entry",
                    "rule_id": UK_SOURCE_DEFINITION_ENTRY_INTERNAL_INSERT_RULE_ID,
                },
            )

    # ``After/before the entry that begins/for X insert— [definition payload]``
    # is an entry-level insertion, but its anchor is still a named definition
    # term.  The ``entry for`` form may carry a bounded parenthetical heading
    # qualifier before ``insert``; that qualifier is source context, not part
    # of the inserted payload.
    entry_insert_match = re.search(
        _SOURCE_DEFINITION_ENTRY_PAYLOAD_INSERT_PATTERN,
        text,
        flags=re.I | re.S,
    )
    if (
        entry_insert_match is not None
        and str(entry_insert_match.group("entry_form") or "").casefold() == "for"
        and not _has_definition_entry_context(
            text=text,
            source_root=source_root,
            extracted_el=extracted_el,
        )
    ):
        # Generic ``entry for`` rows are usually schedule/table-list edits.
        # A definition-entry claim needs an explicit definitions witness (in
        # the clause or its source context); otherwise the ordinary structural
        # lowerer retains ownership.
        entry_insert_match = None
    if entry_insert_match is not None:
        direction = str(entry_insert_match.group("direction") or "").lower()
        term = " ".join(entry_insert_match.group("term").split()).strip()
        payload = " ".join(entry_insert_match.group("payload").split()).strip()
        if term and payload and _looks_like_definition_entry_payload(payload):
            if direction == "before":
                selector = f"TEXT_BEFORE_DEFINITION_{term}"
                rule_id = UK_SOURCE_DEFINITION_ENTRY_BEFORE_INSERT_RULE_ID
            else:
                selector = f"TEXT_AFTER_DEFINITION_{term}"
                rule_id = UK_SOURCE_DEFINITION_ENTRY_AFTER_INSERT_RULE_ID
            return (
                {
                    "original": selector,
                    "replacement": payload,
                    "source_definition_term": term,
                    "source_anchor_definition_term": term,
                    "source_definition_inserted_text": payload,
                    "target_refinement": "source_definition_entry",
                    "source_definition_insert_direction": direction,
                    "rule_id": rule_id,
                },
            )

    # A complete replacement can name only the definition term and then carry
    # the new entry after ``substitute—`` (without a quoted old-word anchor).
    # Keep this distinct from the anchored ``for the words ... substitute``
    # production: the complete payload owns the replacement entry, while the
    # target still requires replay to prove one live definition preimage.
    complete_substitution_match = re.search(
        _SOURCE_DEFINITION_COMPLETE_SUBSTITUTION_PATTERN,
        text,
        flags=re.I | re.S,
    )
    if complete_substitution_match is not None:
        term = " ".join(
            str(complete_substitution_match.group("term") or "").split()
        ).strip()
        payload = " ".join(
            str(complete_substitution_match.group("payload") or "").split()
        ).strip()
        if term and payload and _looks_like_definition_entry_payload(payload):
            return (
                {
                    "original": f"TEXT_DEFINITION_ENTRY_{term}",
                    "replacement": payload,
                    "source_definition_term": term,
                    "target_refinement": "source_definition_entry",
                    "rule_id": UK_SOURCE_DEFINITION_ENTRY_INTERNAL_SUBSTITUTION_RULE_ID,
                },
            )

    # The same source-owned insertion is also published as ``before the
    # definition of X insert`` (without the word ``entry``).  This is an
    # explicit named-definition witness, not a generic schedule insertion:
    # retain the existing typed definition-entry selector and let lowering
    # refine the broad schedule target only after this parser has proved the
    # term/payload boundary.  Keep the production bounded so a neighbouring
    # instruction cannot be absorbed into the payload.
    definition_insert_match = re.search(
        _SOURCE_DEFINITION_PAYLOAD_INSERT_PATTERN,
        text,
        flags=re.I | re.S,
    )
    if definition_insert_match is not None:
        direction = str(definition_insert_match.group("direction") or "").lower()
        term = " ".join(definition_insert_match.group("term").split()).strip()
        payload = " ".join(definition_insert_match.group("payload").split()).strip()
        if term and payload and _looks_like_definition_entry_payload(payload):
            selector = (
                f"TEXT_BEFORE_DEFINITION_{term}"
                if direction == "before"
                else f"TEXT_AFTER_DEFINITION_{term}"
            )
            rule_id = (
                UK_SOURCE_DEFINITION_ENTRY_BEFORE_INSERT_RULE_ID
                if direction == "before"
                else UK_SOURCE_DEFINITION_ENTRY_AFTER_INSERT_RULE_ID
            )
            return (
                {
                    "original": selector,
                    "replacement": payload,
                    "source_definition_term": term,
                    "source_anchor_definition_term": term,
                    "source_definition_inserted_text": payload,
                    "target_refinement": "source_definition_entry",
                    "source_definition_insert_direction": direction,
                    "rule_id": rule_id,
                },
            )

    # ``omit the entry for X, Y ...`` is a structural-looking feed row, but
    # the source names definition terms rather than an arbitrary schedule
    # child.  Emit one typed whole-entry text selector per quoted term.
    entry_repeal_match = re.search(
        r"\bomit\s+(?:the\s+)?(?:entry|entries)\s+for\s+(?P<terms>.+?)\s*[;.]?$",
        text,
        flags=re.I | re.S,
    )
    # A bare ``omit the entry for ...`` is the ordinary schedule-list family
    # (including tables and index schedules).  Require an explicit
    # ``definition(s)`` context before claiming that the quoted labels are
    # definition entries; source wording such as ``defined expressions`` is
    # intentionally left to the existing schedule-list recognizer.
    if entry_repeal_match is not None and _has_definition_entry_context(
        text=text,
        source_root=source_root,
        extracted_el=extracted_el,
    ):
        terms = tuple(
            " ".join(match.group("term").split()).strip()
            for match in re.finditer(
                _SOURCE_DEFINITION_ENTRY_QUOTED_TERM,
                entry_repeal_match.group("terms"),
                flags=re.I | re.S,
            )
        )
        terms = tuple(term for term in terms if term)
        if terms:
            return tuple(
                {
                    "original": f"TEXT_DEFINITION_ENTRY_{term}",
                    "replacement": "",
                    "source_definition_term": term,
                    "target_refinement": "source_definition_entry",
                    "rule_id": UK_SOURCE_DEFINITION_ENTRY_REPEAL_RULE_ID,
                }
                for term in terms
            )
    return ()


def _source_definition_parent_prefix_before_payload(
    parent: ET._Element,
    extracted_el: ET._Element | None,
) -> str:
    """Collect the parent instruction without prior carried payload rows.

    A CLML instruction may put one shared formula in a ``Text`` child and
    several sibling ``BlockAmendment`` rows after it.  The generic source-lead
    helper intentionally treats only numbered ``P*`` rows as subordinate, so
    it would include the first definition payload while compiling the second
    one.  Definition-entry lowering needs the immediate parent prefix only;
    carried amendment rows are payload, never context for their siblings.
    """
    extracted_id = extracted_el.get("id") if extracted_el is not None else None
    parts: list[str] = []
    if parent.text:
        parts.append(parent.text)
    for child in parent:
        if child is extracted_el or (extracted_id and child.get("id") == extracted_id):
            break
        if _tag(child) in {"BlockAmendment", "InlineAmendment"}:
            # A tail can carry punctuation joining the next source clause, but
            # the amendment body itself is never an instruction witness.
            if child.tail:
                parts.append(child.tail)
            continue
        parts.append(_text_content(child))
        if child.tail:
            parts.append(child.tail)
    return " ".join(" ".join(parts).split())
UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_RULE_ID = (
    "uk_effect_definition_child_range_substitution_text_patch"
)
UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_PAYLOAD_SHAPE_REJECTED_RULE_ID = (
    "uk_effect_definition_child_range_substitution_payload_shape_rejected"
)
UK_SOURCE_CARRIED_DEICTIC_DEFINITION_ENTRY_INSERT_RULE_ID = (
    "uk_effect_source_carried_deictic_definition_entry_insert_text_patch"
)
UK_APPROPRIATE_PLACE_DEFINITION_ENTRY_INSERT_RULE_ID = (
    "uk_effect_appropriate_place_definition_entry_insert_text_patch"
)
UK_DEFINITION_LIST_ALPHABETICAL_ORDER_RULE_ID = (
    "uk_definition_list_alphabetical_order_verified"
)
_UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_RE = re.compile(
    r"^\s*(?:(?:[0-9A-Za-z]+|[ivxlcdm]+)\s+){0,2}"
    r"In\s+section\s+(?P<section>[0-9A-Za-z]+)\s*"
    r"\((?P<subsection>[0-9A-Za-z]+)\).*?"
    r"\bfor\s+paragraphs\s+\((?P<start>[a-z])\)\s+to\s+\((?P<end>[a-z])\)\s+"
    r"of\s+the\s+definition\s+of\s+[“\"'‘](?P<term>[^”\"'’]+)[”\"'’],?\s+"
    r"substitute\s*[—–-]\s*(?P<payload>.+?)\s*\.?\s*$",
    flags=re.I | re.S,
)
_UK_SECTION_SUBSECTION_TARGET_RE = compile_classifier_regex(
    r"^\s*s\.\s*(?P<section>[0-9A-Za-z]+)\s*\((?P<subsection>[0-9A-Za-z]+)\)\s*$",
    flags=re.I,
          classifier_id="uk_legislation.source_definition_fragments.uk_section_subsection_target_re",
          enable_prefilter=True,
)
_UK_DEICTIC_DEFINITION_ENTRY_DANGLING_OPEN_QUOTE_RE = re.compile(
    r"^(?P<prefix>\s*(?:[,;]\s*)?(?:(?:and|or)\s+)?)"
    r"(?P<term>[^“”\"';]{1,180}?)[”\"]\s+"
    r"(?P<predicate>"
    r"means|includes|has\s+the\s+same\s+meaning|is\s+to\s+be\s+construed|"
    r"shall\s+be\s+construed"
    r")\b",
    flags=re.I,
)
_UK_DEFINITION_CHILD_RANGE_PAYLOAD_ITEM_RE = re.compile(
    r"(?:^|;\s*)(?P<label>[a-z])\s+(?P<text>.*?)(?=(?:;\s*[a-z]\s+)|$)",
    flags=re.I | re.S,
)
_UK_DEFINITION_CHILD_TEXT_OMISSION_RE = re.compile(
    r"^\s*(?:(?:[0-9A-Za-z]+|[ivxlcdm]+)\s+){0,2}"
    r"in\s+paragraph\s+\((?P<label>[0-9A-Za-z]+)\),?\s+"
    r"omit\s+(?:(?:the\s+)?words?\s+)?[“\"'‘](?P<original>.*?)[”\"'’]\s*,?\.?\s*$",
    flags=re.I | re.S,
)


def _has_following_words_repeal_instruction(
    normalized_text: str,
    *,
    lowered_text: str | None = None,
) -> bool:
    """Match the fixed parent instruction without scanning large text by regex."""
    lowered = normalized_text.lower() if lowered_text is None else lowered_text
    start = 0
    while True:
        index = lowered.find("following word", start)
        if index < 0:
            return False
        if index > 0 and lowered[index - 1].isalnum():
            start = index + 1
            continue
        rest = lowered[index + len("following word") :]
        if rest.startswith("s"):
            rest = rest[1:]
        if not rest.startswith(" "):
            start = index + 1
            continue
        rest = rest.lstrip()
        if rest.startswith("are "):
            rest = rest[4:].lstrip()
        if rest.startswith("repealed") or rest.startswith("omitted"):
            return True
        start = index + 1


@dataclass(frozen=True)
class UKDefinitionTextPatchLowering:
    target: LegalAddress
    curr_action: str
    content_ir: dict[str, Any] | None
    fragment_subs: list[dict[str, str]] | None
    op_text_match: str | None
    op_text_replacement: str | None


@dataclass(frozen=True)
class UKPseudoDefinitionChildTextPatch:
    target: LegalAddress
    fragment: dict[str, str]
    op_text_match: str
    op_text_replacement: str


def _source_definition_child_range_labels(start: str, end: str) -> tuple[str, ...]:
    start_label = _clean_num(start)
    end_label = _clean_num(end)
    if not re.fullmatch(r"[a-z]", start_label or "") or not re.fullmatch(r"[a-z]", end_label or ""):
        return ()
    start_ord = ord(start_label)
    end_ord = ord(end_label)
    if end_ord < start_ord:
        return ()
    return tuple(chr(label_ord) for label_ord in range(start_ord, end_ord + 1))


def _source_definition_child_range_payloads(payload: str) -> tuple[dict[str, str], ...]:
    text = re.sub(r"\s+\.\s*$", "", " ".join((payload or "").split())).strip()
    if not text:
        return ()
    items: list[dict[str, str]] = []
    for match in _UK_DEFINITION_CHILD_RANGE_PAYLOAD_ITEM_RE.finditer(text):
        label = _clean_num(match.group("label"))
        replacement = " ".join(match.group("text").split()).strip()
        replacement = replacement.rstrip(" .")
        if not label or not replacement:
            return ()
        items.append({"label": label, "text": replacement})
    return tuple(items)


def source_definition_child_range_substitution(
    *,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    affected_provisions: str,
) -> dict[str, Any] | None:
    """Parse same-label definition-child range substitutions into text patches."""
    if extracted_el is None or _tag(extracted_el) not in {"P1", "P2", "P3", "P4"}:
        return None
    target_match = _UK_SECTION_SUBSECTION_TARGET_RE.match(affected_provisions or "")
    if target_match is None:
        return None
    text = " ".join((extracted_text or "").split()).strip()
    match = _UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_RE.match(text)
    if match is None:
        return None
    section = match.group("section")
    subsection = match.group("subsection")
    if (
        _clean_num(section) != _clean_num(target_match.group("section"))
        or _clean_num(subsection) != _clean_num(target_match.group("subsection"))
    ):
        return None
    expected_labels = _source_definition_child_range_labels(match.group("start"), match.group("end"))
    payloads = _source_definition_child_range_payloads(match.group("payload"))
    if not expected_labels or tuple(payload["label"] for payload in payloads) != expected_labels:
        return None
    term = " ".join(match.group("term").split()).strip()
    if not term:
        return None
    fragments = tuple(
        {
            "original": f"TEXT_DEFINITION_CHILD_PARAGRAPH_{term}{US}{payload['label']}",
            "replacement": payload["text"],
            "source_definition_term": term,
            "source_child_label": payload["label"],
            "rule_id": UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_RULE_ID,
        }
        for payload in payloads
    )
    return {
        "rule_id": UK_DEFINITION_CHILD_RANGE_SUBSTITUTION_RULE_ID,
        "source_id": str(extracted_el.get("id") or ""),
        "target_ref": affected_provisions,
        "section": section,
        "subsection": subsection,
        "definition_term": term,
        "start_label": expected_labels[0],
        "end_label": expected_labels[-1],
        "fragments": fragments,
    }


@dataclass(frozen=True)
class UKPseudoDefinitionEntryRangeTextPatches:
    target: LegalAddress
    fragments: tuple[dict[str, str], ...]
    at_end_entries: tuple[dict[str, str], ...] = ()


UK_SOURCE_RANGE_DEFINITION_ENTRY_INSERT_RULE_ID = (
    "uk_effect_source_range_definition_entry_insert_text_patch"
)
UK_METADATA_PSEUDO_DEFINITION_ENTRY_INSERT_RULE_ID = (
    "uk_effect_metadata_pseudo_definition_entry_insert_text_patch"
)
UK_SOURCE_RANGE_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID = (
    "uk_effect_source_range_definition_entry_list_end_schedule_entry_insert"
)
UK_DIRECT_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID = (
    "uk_effect_direct_definition_entry_list_end_schedule_entry_insert"
)
UK_SOURCE_RANGE_DEFINITION_ENTRY_AT_END_REJECTION_RULE_ID = (
    "uk_effect_source_range_definition_entry_at_end_insert_rejected"
)


_SOURCE_RANGE_AFTER_DEFINITION_INSERT_RE = re.compile(
    r"^\s*(?:and\s+)?(?:(?:[0-9A-Za-z]+|[ivxlcdm]+)\s+)?"
    r"after\s+the\s+definition\s+of\s+(?:the\s+)?[“\"'‘](?P<anchor>.*?)[”\"'’],?\s+"
    r"(?:there\s+is\s+inserted|there\s+are\s+inserted|there\s+shall\s+be\s+inserted|insert)"
    r"\s*[—–-]?\s*(?P<inserted>.+?)\s*\.?\s*$",
    flags=re.I | re.S,
)
_PSEUDO_DEFINITION_ENTRY_INSERT_RE = re.compile(
    r"\b(?P<direction>before|after)\s+the\s+definition\s+of\s+(?:the\s+)?"
    r"[“\"'‘](?P<anchor>.*?)[”\"'’],?\s+"
    r"(?:there\s+is\s+inserted|there\s+are\s+inserted|there\s+shall\s+be\s+inserted|insert)"
    r"\s*[—–-]?\s*(?P<inserted>.+?)\s*\.?\s*$",
    flags=re.I | re.S,
)
_SOURCE_RANGE_AT_END_DEFINITION_INSERT_RE = re.compile(
    r"^\s*(?:and\s+)?(?:(?:[0-9A-Za-z]+|[ivxlcdm]+)\s+)?"
    r"at\s+the\s+end\s+(?:there\s+is\s+inserted|there\s+are\s+inserted|"
    r"there\s+shall\s+be\s+inserted|insert)\s*[—–-]?\s*(?P<inserted>.+?)\s*\.?\s*$",
    flags=re.I | re.S,
)


def _clean_pseudo_definition_target_label(label: str) -> str:
    return str(label or "").strip().strip("\"'“”‘’").strip()


def _pseudo_definition_base_target(target: LegalAddress) -> LegalAddress | None:
    pseudo_index = next(
        (
            index
            for index, (_kind, label) in enumerate(target.path)
            if str(label).strip().lower() in {"defn", "defns"}
        ),
        -1,
    )
    if pseudo_index < 0:
        return None
    base_target = dc_replace(
        target,
        path=target.path[:pseudo_index],
        special=None,
        ordinals=tuple(
            (index, ordinal)
            for index, ordinal in target.ordinals
            if index < pseudo_index
        ),
    )
    if not base_target.path:
        return None
    return base_target


class _PseudoDefinitionChildTargetParts(NamedTuple):
    base_target: LegalAddress
    term: str
    child_label: str


def _pseudo_definition_child_target_parts(
    target: LegalAddress,
) -> _PseudoDefinitionChildTargetParts | None:
    pseudo_index = next(
        (
            index
            for index, (_kind, label) in enumerate(target.path)
            if str(label).strip().lower() == "defn"
        ),
        -1,
    )
    if pseudo_index < 0:
        return None
    raw_parts = [
        _clean_pseudo_definition_target_label(label)
        for _kind, label in target.path[pseudo_index + 1 :]
    ]
    parts = [part for part in raw_parts if part]
    if len(parts) < 2:
        return None
    child_label = _clean_num(parts[-1])
    if not re.fullmatch(r"[0-9A-Za-z]+", child_label):
        return None
    term = " ".join(parts[:-1]).strip()
    if not term:
        return None
    base_target = dc_replace(
        target,
        path=target.path[:pseudo_index],
        special=None,
        ordinals=tuple(
            (index, ordinal)
            for index, ordinal in target.ordinals
            if index < pseudo_index
        ),
    )
    if not base_target.path:
        return None
    return _PseudoDefinitionChildTargetParts(
        base_target=base_target,
        term=term,
        child_label=child_label,
    )


def _target_ref_names_pseudo_definition_entries(target_ref: str) -> bool:
    lowered = str(target_ref or "").lower()
    return "defn" in lowered or "defns" in lowered


def _target_ref_names_pseudo_definition_child(target_ref: str) -> bool:
    lowered = str(target_ref or "").lower()
    pseudo_index = max(lowered.rfind("defn"), lowered.rfind("defns"))
    if pseudo_index < 0:
        return False
    pseudo_tail = lowered[pseudo_index:]
    return bool(re.search(r"\bpara(?:graph)?\.?\s*\(", pseudo_tail))


def _quoted_terms(text: str) -> tuple[str, ...]:
    terms: list[str] = []
    normalized = str(text or "")
    for pos, char in enumerate(normalized):
        close_quote = _SOURCE_DEFINITION_QUOTE_CLOSE.get(char)
        if close_quote is None:
            continue
        if (
            char == "'"
            and pos > 0
            and pos + 1 < len(normalized)
            and normalized[pos - 1].isalnum()
            and normalized[pos + 1].isalnum()
        ):
            continue
        close = normalized.find(close_quote, pos + 1)
        if close < 0:
            if char == "'":
                continue
            break
        if close - pos > 240:
            continue
        term = " ".join(normalized[pos + 1 : close].split()).strip()
        if term and term not in terms:
            terms.append(term)
    return tuple(terms)


def _source_range_definition_entry_insert_fragment(
    row_text: str,
    *,
    metadata_terms: tuple[str, ...],
) -> dict[str, str] | None:
    normalized = " ".join(str(row_text or "").split()).strip()
    if not normalized:
        return None
    match = _SOURCE_RANGE_AFTER_DEFINITION_INSERT_RE.match(normalized)
    if match is None:
        return None
    anchor = " ".join(match.group("anchor").split()).strip()
    inserted = " ".join(match.group("inserted").split()).strip()
    inserted = re.sub(r"(?<=;)\s*,\s*(?:and\s*)?$", "", inserted).strip()
    if not anchor or not inserted or not _looks_like_definition_entry_payload(inserted):
        return None
    inserted_terms = _quoted_terms(inserted)
    extra_terms = tuple(term for term in inserted_terms if term not in metadata_terms)
    return {
        "original": f"TEXT_AFTER_DEFINITION_{anchor}",
        "replacement": inserted,
        "source_anchor_definition_term": anchor,
        "source_inserted_definition_terms": US.join(inserted_terms),
        "source_payload_additional_definition_terms": US.join(extra_terms),
        "rule_id": UK_SOURCE_RANGE_DEFINITION_ENTRY_INSERT_RULE_ID,
    }


def _source_range_definition_entry_list_end_fragment(
    row_text: str,
    *,
    metadata_terms: tuple[str, ...],
    source_row_id: str,
    rule_id: str = UK_SOURCE_RANGE_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID,
) -> dict[str, str] | None:
    normalized = " ".join(str(row_text or "").split()).strip()
    if not normalized:
        return None
    match = _SOURCE_RANGE_AT_END_DEFINITION_INSERT_RE.match(normalized)
    if match is None:
        return None
    inserted = " ".join(match.group("inserted").split()).strip()
    inserted = re.sub(r"(?<=;)\s*,\s*(?:and\s*)?$", "", inserted).strip()
    if not inserted or not _looks_like_definition_entry_payload(inserted):
        return None
    inserted_terms = _quoted_terms(inserted)
    extra_terms = tuple(term for term in inserted_terms if term not in metadata_terms)
    return {
        "inserted_text": inserted,
        "source_inserted_definition_terms": US.join(inserted_terms),
        "source_payload_additional_definition_terms": US.join(extra_terms),
        "source_row_id": source_row_id,
        "source_row_text": normalized[:500],
        "rule_id": rule_id,
    }


def direct_definition_entry_list_end_fragment(
    *,
    row_text: str,
    source_row_id: str,
) -> dict[str, str] | None:
    """Parse a direct source row that inserts definition entries at list end."""
    return _source_range_definition_entry_list_end_fragment(
        row_text,
        metadata_terms=(),
        source_row_id=source_row_id,
        rule_id=UK_DIRECT_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID,
    )


def _metadata_pseudo_definition_entry_insert_fragment(
    row_text: str,
    *,
    metadata_terms: tuple[str, ...],
) -> dict[str, str] | None:
    normalized = " ".join(str(row_text or "").split()).strip()
    if not normalized:
        return None
    match = _PSEUDO_DEFINITION_ENTRY_INSERT_RE.search(normalized)
    if match is None:
        return None
    anchor = " ".join(match.group("anchor").split()).strip()
    inserted = " ".join(match.group("inserted").split()).strip()
    inserted = re.sub(r"(?<=;)\s*,\s*(?:and\s*)?$", "", inserted).strip()
    if not anchor or not inserted or not _looks_like_definition_entry_payload(inserted):
        return None
    direction = match.group("direction").lower()
    selector = "TEXT_BEFORE_DEFINITION" if direction == "before" else "TEXT_AFTER_DEFINITION"
    inserted_terms = _quoted_terms(inserted)
    extra_terms = tuple(term for term in inserted_terms if term not in metadata_terms)
    return {
        "original": f"{selector}_{anchor}",
        "replacement": inserted,
        "source_anchor_definition_term": anchor,
        "source_inserted_definition_terms": US.join(inserted_terms),
        "source_payload_additional_definition_terms": US.join(extra_terms),
        "source_definition_insert_direction": direction,
        "rule_id": UK_METADATA_PSEUDO_DEFINITION_ENTRY_INSERT_RULE_ID,
    }


def lower_metadata_pseudo_definition_entry_insertions(
    *,
    effect: UKEffectRecord,
    action: str,
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKPseudoDefinitionEntryRangeTextPatches | None:
    """Lower one pseudo-definition entry target with an explicit source anchor."""
    if action != "insert":
        return None
    if not _target_ref_names_pseudo_definition_entries(target_ref):
        return None
    if extracted_el is None or _tag(extracted_el) == "SourceRange":
        return None
    base_target = _pseudo_definition_base_target(target)
    if base_target is None:
        return None
    metadata_terms = _quoted_terms(target_ref)
    fragment = _metadata_pseudo_definition_entry_insert_fragment(
        extracted_text or _text_content(extracted_el),
        metadata_terms=metadata_terms,
    )
    if fragment is None:
        return None
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_METADATA_PSEUDO_DEFINITION_ENTRY_INSERT_RULE_ID,
        family="definition_entry_elaboration",
        reason_code="metadata_definition_insert_anchor_resolved_from_source",
        reason=(
            "UK effect metadata encodes a definition entry as a pseudo "
            "structural target path, while the affecting source gives an "
            "explicit before/after-definition placement anchor and a "
            "definition-entry payload. Lowering strips the pseudo metadata "
            "path and emits a bounded definition-entry text insertion."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "original_target": legal_address_identity_token(target),
            "target": legal_address_identity_token(base_target),
            "text_match": str(fragment.get("original") or ""),
            "replacement": str(fragment.get("replacement") or ""),
            "source_anchor_definition_term": str(
                fragment.get("source_anchor_definition_term") or ""
            ),
            "source_definition_insert_direction": str(
                fragment.get("source_definition_insert_direction") or ""
            ),
            "source_inserted_definition_terms": tuple(
                term
                for term in str(
                    fragment.get("source_inserted_definition_terms") or ""
                ).split(US)
                if term
            ),
            "source_payload_additional_definition_terms": tuple(
                term
                for term in str(
                    fragment.get("source_payload_additional_definition_terms") or ""
                ).split(US)
                if term
            ),
        },
    )
    return UKPseudoDefinitionEntryRangeTextPatches(
        target=base_target,
        fragments=(fragment,),
    )


def lower_metadata_pseudo_definition_entry_range_insertions(
    *,
    effect: UKEffectRecord,
    action: str,
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKPseudoDefinitionEntryRangeTextPatches | None:
    """Lower source-range pseudo-definition inserts with explicit row anchors."""
    if action != "insert":
        return None
    if not _target_ref_names_pseudo_definition_entries(target_ref):
        return None
    if extracted_el is None or _tag(extracted_el) != "SourceRange":
        return None
    base_target = _pseudo_definition_base_target(target)
    if base_target is None:
        return None

    metadata_terms = _quoted_terms(target_ref)
    fragments: list[dict[str, str]] = []
    at_end_entries: list[dict[str, str]] = []
    unsupported_rows: list[dict[str, str]] = []
    for child in list(extracted_el):
        source_row_id = str(child.get("id") or child.get("Id") or "")
        row_text = " ".join(_text_content(child).split()).strip()
        fragment = _source_range_definition_entry_insert_fragment(
            row_text,
            metadata_terms=metadata_terms,
        )
        if fragment is not None:
            fragments.append(fragment)
            continue
        at_end_entry = _source_range_definition_entry_list_end_fragment(
            row_text,
            metadata_terms=metadata_terms,
            source_row_id=source_row_id,
        )
        if at_end_entry is not None:
            at_end_entries.append(at_end_entry)
            continue
        if _SOURCE_RANGE_AT_END_DEFINITION_INSERT_RE.match(row_text):
            unsupported_rows.append(
                {
                    "source_row_id": source_row_id,
                    "source_row_text": row_text[:500],
                }
            )
    if not fragments and not at_end_entries:
        return None

    for fragment in fragments:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_RANGE_DEFINITION_ENTRY_INSERT_RULE_ID,
            family="definition_entry_elaboration",
            reason_code="source_range_definition_insert_anchor_resolved_from_row",
            reason=(
                "UK effect metadata encodes inserted definition entries as a "
                "pseudo structural target path, while the bounded source range "
                "contains row-local 'after the definition of ...' placement "
                "instructions. Lowering strips the pseudo metadata path and "
                "emits one bounded definition-entry text insertion per explicit "
                "source row."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(base_target),
                "text_match": str(fragment.get("original") or ""),
                "replacement": str(fragment.get("replacement") or ""),
                "source_anchor_definition_term": str(
                    fragment.get("source_anchor_definition_term") or ""
                ),
                "source_inserted_definition_terms": tuple(
                    term
                    for term in str(
                        fragment.get("source_inserted_definition_terms") or ""
                    ).split(US)
                    if term
                ),
                "source_payload_additional_definition_terms": tuple(
                    term
                    for term in str(
                        fragment.get("source_payload_additional_definition_terms") or ""
                    ).split(US)
                    if term
                ),
            },
        )

    for entry in at_end_entries:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_RANGE_DEFINITION_ENTRY_LIST_END_INSERT_RULE_ID,
            family="definition_entry_elaboration",
            reason_code="source_range_definition_at_end_insert_structural_list_end",
            reason=(
                "UK effect metadata encodes inserted definition entries as a "
                "pseudo structural target path, while the bounded source range "
                "contains a row-local 'at the end there is inserted' placement "
                "instruction. Lowering strips the pseudo metadata path and "
                "emits a typed schedule-entry insert at the end of the direct "
                "definition-list children; replay must prove that carrier "
                "before mutating structure."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(base_target),
                "inserted_text": str(entry.get("inserted_text") or ""),
                "source_row_id": str(entry.get("source_row_id") or ""),
                "source_row_text": str(entry.get("source_row_text") or ""),
                "source_inserted_definition_terms": tuple(
                    term
                    for term in str(
                        entry.get("source_inserted_definition_terms") or ""
                    ).split(US)
                    if term
                ),
                "source_payload_additional_definition_terms": tuple(
                    term
                    for term in str(
                        entry.get("source_payload_additional_definition_terms") or ""
                    ).split(US)
                    if term
                ),
            },
        )

    if unsupported_rows:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=UK_SOURCE_RANGE_DEFINITION_ENTRY_AT_END_REJECTION_RULE_ID,
            family="definition_entry_elaboration",
            reason_code="source_range_definition_at_end_insert_requires_list_end_compiler",
            reason=(
                "UK source range contains a definition-entry insertion at the "
                "end of the definition list. LawVM does not yet prove a safe "
                "definition-list-end target distinct from arbitrary target text, "
                "so this row is left as an explicit blocked frontier instead of "
                "silently appending text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(base_target),
                "unsupported_rows": tuple(unsupported_rows),
            },
        )

    return UKPseudoDefinitionEntryRangeTextPatches(
        target=base_target,
        fragments=tuple(fragments),
        at_end_entries=tuple(at_end_entries),
    )


def lower_metadata_pseudo_definition_child_substitution(
    *,
    effect: UKEffectRecord,
    action: str,
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKPseudoDefinitionChildTextPatch | None:
    """Lower feed pseudo-definition child replacements into bounded text patches."""
    if action != "replace":
        return None
    if not _target_ref_names_pseudo_definition_child(target_ref):
        return None
    if extracted_el is None or _tag(extracted_el) not in {"BlockAmendment", "InlineAmendment"}:
        return None
    replacement = " ".join((extracted_text or "").split()).strip()
    if not replacement or _SOURCE_CARRIED_FRAGMENT_ACTION_RE.search(replacement):
        return None
    target_parts = _pseudo_definition_child_target_parts(target)
    if target_parts is None:
        return None
    text_match = (
        f"TEXT_DEFINITION_CHILD_PARAGRAPH_{target_parts.term}"
        f"{US}{target_parts.child_label}"
    )
    fragment = {
        "original": text_match,
        "replacement": replacement,
        "source_definition_term": target_parts.term,
        "source_child_label": target_parts.child_label,
        "rule_id": "uk_effect_metadata_pseudo_definition_child_substitution_text_patch",
    }
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_metadata_pseudo_definition_child_substitution_text_patch",
        family="definition_entry_elaboration",
        reason_code="metadata_definition_child_target_with_source_payload",
        reason=(
            "UK effect metadata names a definition entry child paragraph as a "
            "pseudo structural path, while the affecting source supplies only "
            "the replacement child text. Lowering strips the pseudo metadata "
            "segments and emits a bounded definition-child text replacement "
            "instead of replaying the pseudo path as legal structure."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "original_target": legal_address_identity_token(target),
            "target": legal_address_identity_token(target_parts.base_target),
            "source_definition_term": target_parts.term,
            "source_child_label": target_parts.child_label,
            "text_match": text_match,
            "replacement": replacement,
        },
    )
    return UKPseudoDefinitionChildTextPatch(
        target=target_parts.base_target,
        fragment=fragment,
        op_text_match=text_match,
        op_text_replacement=replacement,
    )


def refine_source_definition_child_target(
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
    fragment: dict[str, str],
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> LegalAddress:
    refined_target = _source_definition_child_refined_target(
        target=target,
        fragment=fragment,
    )
    if refined_target is None:
        return target

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_source_parent_definition_child_target_refined",
        family="source_context_elaboration",
        reason_code="source_parent_definition_child_refines_direct_section_paragraph",
        reason=(
            "UK affected-provision metadata names a direct section paragraph, "
            "while the source parent explicitly says that paragraph is inside "
            "a named definition entry; lowering targets the containing section "
            "and preserves the child paragraph as a scoped text selector."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "original_target": legal_address_identity_token(target),
            "refined_target": legal_address_identity_token(refined_target),
            "source_definition_term": str(fragment.get("source_definition_term") or ""),
            "source_child_label": str(fragment.get("source_child_label") or ""),
        },
    )
    return refined_target


def append_source_definition_fragment_observations(
    *,
    effect: UKEffectRecord,
    target: LegalAddress,
    target_ref: str,
    fragment_subs: list[dict[str, Any]] | None,
    op_text_match: str | None,
    op_text_replacement: str | None,
    op_text_occurrence: int,
    op_text_end_occurrence: int,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    for source_definition_fragment in fragment_subs or []:
        source_definition_rule_id = str(source_definition_fragment.get("rule_id") or "")
        if source_definition_rule_id not in {
            "uk_effect_source_parent_definition_range_text_patch",
            UK_SOURCE_PARENT_DEFINITION_RANGE_TO_END_TEXT_PATCH_RULE_ID,
            "uk_effect_source_parent_definition_after_quoted_anchor_insert_text_patch",
            "uk_effect_source_parent_definition_child_after_quoted_anchor_insert_text_patch",
            "uk_effect_source_parent_definition_child_substitution_text_patch",
            UK_SOURCE_PARENT_DEFINITION_CHILD_AT_END_TEXT_INSERT_RULE_ID,
        }:
            continue
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=source_definition_rule_id,
            family="source_context_elaboration",
            reason_code="text_patch_scoped_to_source_parent_definition",
            reason=(
                "UK child-row source gives a generic text patch while the parent "
                "instruction explicitly names a definition entry; lowering scopes "
                "the text patch to that definition instead of searching the whole "
                "target subsection."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "source_parent_id": str(source_definition_fragment.get("source_parent_id") or ""),
                "source_definition_term": str(source_definition_fragment.get("source_definition_term") or ""),
                "source_unscoped_match_text": str(
                    source_definition_fragment.get("source_unscoped_match_text") or ""
                ),
                "source_child_label": str(source_definition_fragment.get("source_child_label") or ""),
                "source_child_sublabel": str(source_definition_fragment.get("source_child_sublabel") or ""),
                "text_match": op_text_match,
                "replacement": op_text_replacement,
                "occurrence": op_text_occurrence,
                "end_occurrence": op_text_end_occurrence,
            },
        )

    for definition_entry_context_fragment in fragment_subs or []:
        rule_id = str(definition_entry_context_fragment.get("rule_id") or "")
        if rule_id in {
            "uk_effect_source_carried_definition_entry_insert_text_patch",
            UK_SOURCE_CARRIED_DEICTIC_DEFINITION_ENTRY_INSERT_RULE_ID,
        }:
            if rule_id == UK_SOURCE_CARRIED_DEICTIC_DEFINITION_ENTRY_INSERT_RULE_ID:
                reason_code = "definition_insert_anchor_resolved_from_deictic_sibling_source"
                reason = (
                    "UK source payload contains an inserted definition entry and "
                    "the row says 'after that definition'; the immediately "
                    "preceding same-parent source row names the definition anchor. "
                    "Lowering combines those source-local facts instead of "
                    "guessing definition placement from live text."
                )
            else:
                reason_code = "definition_insert_anchor_resolved_from_parent_source"
                reason = (
                    "UK source payload contains only the inserted definition entry, "
                    "while the parent source instruction names the definition anchor; "
                    "lowering combines those source-local facts instead of guessing "
                    "definition placement from live text."
                )
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=rule_id,
                family="source_context_elaboration",
                reason_code=reason_code,
                reason=reason,
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "source_parent_id": str(definition_entry_context_fragment.get("source_parent_id") or ""),
                    "source_anchor_definition_term": str(
                        definition_entry_context_fragment.get("source_anchor_definition_term") or ""
                    ),
                    "source_deictic_sibling_id": str(
                        definition_entry_context_fragment.get("source_deictic_sibling_id") or ""
                    ),
                    "text_match": op_text_match,
                    "replacement": op_text_replacement,
                    "payload_normalization_rule_ids": tuple(
                        rule_id
                        for rule_id in str(
                            definition_entry_context_fragment.get("payload_normalization_rule_ids") or ""
                        ).split(US)
                        if rule_id
                    ),
                },
            )
        elif rule_id == UK_SOURCE_RANGE_DEFINITION_ENTRY_INSERT_RULE_ID:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=rule_id,
                family="definition_entry_elaboration",
                reason_code="source_range_definition_insert_anchor_resolved_from_row",
                reason=(
                    "UK effect metadata encodes inserted definition entries as "
                    "a pseudo structural target path, while the bounded source "
                    "range contains row-local 'after the definition of ...' "
                    "placement instructions. Lowering strips the pseudo metadata "
                    "path and emits a bounded definition-entry text insertion."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "source_anchor_definition_term": str(
                        definition_entry_context_fragment.get(
                            "source_anchor_definition_term"
                        )
                        or ""
                    ),
                    "source_inserted_definition_terms": tuple(
                        term
                        for term in str(
                            definition_entry_context_fragment.get(
                                "source_inserted_definition_terms"
                            )
                            or ""
                        ).split(US)
                        if term
                    ),
                    "source_payload_additional_definition_terms": tuple(
                        term
                        for term in str(
                            definition_entry_context_fragment.get(
                                "source_payload_additional_definition_terms"
                            )
                            or ""
                        ).split(US)
                        if term
                    ),
                    "text_match": str(
                        definition_entry_context_fragment.get("original") or op_text_match or ""
                    ),
                    "replacement": str(
                        definition_entry_context_fragment.get("replacement")
                        or op_text_replacement
                        or ""
                    ),
                },
            )
        elif rule_id == "uk_effect_source_carried_definition_entry_substitution_text_patch":
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=rule_id,
                family="source_context_elaboration",
                reason_code="definition_substitution_anchor_resolved_from_parent_source",
                reason=(
                    "UK source payload contains only the replacement definition entry, "
                    "while the parent source instruction names the definition being "
                    "substituted; lowering combines those source-local facts instead "
                    "of guessing the old definition term from live text."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "source_parent_id": str(definition_entry_context_fragment.get("source_parent_id") or ""),
                    "source_original_definition_term": str(
                        definition_entry_context_fragment.get("source_original_definition_term") or ""
                    ),
                    "text_match": op_text_match,
                    "replacement": op_text_replacement,
                },
            )
        elif rule_id == "uk_effect_source_carried_definition_child_text_omission_text_patch":
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=rule_id,
                family="source_context_elaboration",
                reason_code="definition_child_text_omission_resolved_from_parent_source",
                reason=(
                    "UK child-row source names only a definition paragraph and quoted "
                    "omitted text, while the parent source instruction names the "
                    "definition term; lowering combines those source-local facts into "
                    "a bounded definition-child text omission instead of deleting the "
                    "quoted word from the whole target subsection."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "source_parent_id": str(definition_entry_context_fragment.get("source_parent_id") or ""),
                    "source_definition_term": str(
                        definition_entry_context_fragment.get("source_definition_term") or ""
                    ),
                    "source_child_label": str(definition_entry_context_fragment.get("source_child_label") or ""),
                    "text_match": op_text_match,
                    "replacement": op_text_replacement,
                },
            )
        elif rule_id in {
            "uk_effect_source_carried_after_quoted_anchor_insert_text_patch",
            "uk_effect_source_carried_quoted_text_substitution_text_patch",
        }:
            reason_code = (
                "quoted_insert_anchor_resolved_from_parent_source"
                if rule_id == "uk_effect_source_carried_after_quoted_anchor_insert_text_patch"
                else "quoted_substitution_preimage_resolved_from_parent_source"
            )
            reason = (
                "UK source payload contains only the inserted text, while "
                "the parent source instruction names the quoted after-anchor; "
                "lowering combines those source-local facts instead of guessing "
                "the anchor from live text."
                if rule_id == "uk_effect_source_carried_after_quoted_anchor_insert_text_patch"
                else "UK source payload contains only the replacement text, while "
                "the parent source instruction names the quoted preimage; lowering "
                "combines those source-local facts instead of guessing the old text "
                "from live state."
            )
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=rule_id,
                family="source_context_elaboration",
                reason_code=reason_code,
                reason=reason,
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": legal_address_identity_token(target),
                    "source_parent_id": str(definition_entry_context_fragment.get("source_parent_id") or ""),
                    "source_definition_term": str(
                        definition_entry_context_fragment.get("source_definition_term") or ""
                    ),
                    "source_inserted_text": str(
                        definition_entry_context_fragment.get("source_inserted_text") or ""
                    ),
                    "text_match": op_text_match,
                    "replacement": op_text_replacement,
                },
            )


_SOURCE_CARRIED_AFTER_THAT_DEFINITION_CHILD_INSERT_RE = re.compile(
    r"^\s*(?:(?:[0-9A-Za-z]+|[ivxlcdm]+)\s+){1,2}after\s+that\s+paragraph,?\s+"
    r"insert\s*[—-]\s*(?P<inserted>.+?)\s*$",
    flags=re.I | re.S,
)
_SOURCE_CARRIED_AT_END_DEFINITION_CHILD_INSERT_RE = re.compile(
    r"^\s*(?:(?:[0-9A-Za-z]+|[ivxlcdm]+)\s+){1,2}at\s+the\s+end\s+of\s+paragraph\s+"
    r"\((?P<label>[0-9A-Za-z]+)\),?\s+insert\s*[—-]\s*(?P<inserted>.+?)\s*$",
    flags=re.I | re.S,
)
_SOURCE_FOR_DEFINITION_SUBSTITUTE_RE = re.compile(
    r"\bfor\s+the\s+definition\s+of\s+(?:the\s+)?[“\"'‘](?P<term>.*?)[”\"'’],?\s+"
    r"(?:there\s+is\s+substituted|there\s+shall\s+be\s+substituted|substitute)",
    flags=re.I | re.S,
)
_SOURCE_AFTER_QUOTED_ANCHOR_INSERT_RE = re.compile(
    r"\bafter\s+(?:the\s+)?(?:word|words)?\s*[“\"'‘](?P<anchor>.*?)[”\"'’],?\s+"
    r"(?:there\s+is\s+inserted|there\s+are\s+inserted|there\s+shall\s+be\s+inserted|insert)",
    flags=re.I | re.S,
)
_SOURCE_AFTER_QUOTED_ANCHOR_INLINE_INSERT_RE = re.compile(
    r"\bafter\s+(?:the\s+)?(?:word|words)?\s*[“\"'‘](?P<anchor>.*?)[”\"'’],?\s+"
    r"(?:there\s+is\s+inserted|there\s+are\s+inserted|there\s+shall\s+be\s+inserted|insert)"
    r"\s*(?:[—–-]\s*)?[“\"'‘](?P<inserted>.*?)[”\"'’]",
    flags=re.I | re.S,
)
_SOURCE_FOR_QUOTED_TEXT_SUBSTITUTE_RE = re.compile(
    r"\bfor\s+(?:the\s+words?\s+)?[“\"'‘](?P<original>.*?)[”\"'’],?\s+"
    r"(?:there\s+is\s+substituted|there\s+shall\s+be\s+substituted|substitute)",
    flags=re.I | re.S,
)

_SOURCE_DEFINITION_QUOTE_CLOSE = {
    "“": "”",
    '"': '"',
    "'": "'",
    "‘": "’",
}
_SOURCE_DEFINITION_INSERT_PHRASES = (
    "there is inserted",
    "there are inserted",
    "there shall be inserted",
    "insert",
)


def _is_appropriate_place_instruction_prefix_token(token: str) -> bool:
    return bool(
        re.fullmatch(r"(?:[ivxlcdm]+|[a-z]{1,3}|\d+[A-Za-z]?)", token, flags=re.I)
    )


def _strip_appropriate_place_definition_entry_instruction(text: str) -> str | None:
    """Return body when a child payload embeds an unsupported appropriate-place instruction."""
    normalized = " ".join((text or "").split()).strip()
    if not normalized:
        return None
    tokens = normalized.split()
    for prefix_len in range(1, min(3, len(tokens) - 4) + 1):
        if not all(
            _is_appropriate_place_instruction_prefix_token(token)
            for token in tokens[:prefix_len]
        ):
            continue
        rest = " ".join(tokens[prefix_len:]).strip()
        lower = rest.lower()
        matched_phrase = ""
        for phrase in ("at the appropriate place inserted", "at the appropriate place insert"):
            if lower.startswith(phrase):
                matched_phrase = phrase
                break
        if not matched_phrase:
            continue
        body_start = len(matched_phrase)
        while body_start < len(rest) and rest[body_start].isspace():
            body_start += 1
        if body_start >= len(rest) or rest[body_start] not in {"-", "—"}:
            continue
        body = rest[body_start + 1 :].strip()
        if body:
            return body
    return None


_UK_APPROPRIATE_PLACE_DEFINITION_FORMULA_RE = re.compile(
    r"(?:"
    r"\b(?:at|in)\s+(?:(?:an?|the)\s+)?appropriate\s+place\s*"
    # Some historical instruments name the definition list between the
    # placement phrase and ``insert`` (``at the appropriate place in Schedule
    # 1 (list of definitions) insert—``).  Keep that qualifier bounded and
    # source-local; the typed replay carrier still proves the live
    # source-marked list and unique alphabetical boundary.
    r"(?:[^.;]{0,180}?\b(?:in|within)\s+(?:Schedule|Part|section)\s+[^.;]{0,100}?)?"
    # UK drafting commonly places a comma between the placement phrase and
    # ``insert`` (``at the appropriate place, insert—``).  The comma is
    # formula punctuation, not a source-named anchor; keep it inside this
    # canonical grammar so the typed definition-entry marker can reach the
    # existing source-marked alphabetical-list replay carrier.
    r",?\s*insert(?:ed|ion)?\s*[—–-]\s*"
    r"|\binsert(?:ed|ion)?\s*,?\s+"
    r"(?:(?:an?|the)\s+following\s+definitions?\s+)?"
    r"(?:at|in)\s+(?:(?:an?|the)\s+)?"
    r"appropriate\s+place(?:s)?\b[^.;]{0,180}?[—–-]\s*"
    r")",
    flags=re.I,
)
_UK_MULTIPLE_DEFINITION_ENTRY_TAIL_RE = compile_classifier_regex(
    r";\s*[“\"'‘][^”\"'’]{1,240}[”\"'’]\s+"
    r"(?:means|has\s+the\s+same\s+meaning|includes|is|are|shall\s+be)\b",
    flags=re.I,
    classifier_id="uk.source_definition.multiple_entry_tail",
)


def parse_uk_appropriate_place_definition_entry(
    text: str,
) -> dict[str, str] | None:
    """Parse one complete UK appropriate-place definition insertion.

    The source formula supplies the definition payload but deliberately omits
    its ordinal anchor.  This parser owns only the source-language fact: the
    quoted term and its definition body.  Replay still requires a source-marked
    definition-list carrier and verifies the live alphabetical preimage before
    it chooses an insertion boundary.
    """
    normalized = " ".join((text or "").split()).strip()
    if not normalized:
        return None
    formula = _UK_APPROPRIATE_PLACE_DEFINITION_FORMULA_RE.search(normalized)
    if formula is None:
        return None
    payload = normalized[formula.end() :].strip()
    if not payload:
        return None
    open_quote_index = next(
        (index for index, char in enumerate(payload) if char in _SOURCE_DEFINITION_QUOTE_CLOSE),
        -1,
    )
    if open_quote_index < 0:
        return None
    open_quote = payload[open_quote_index]
    close_quote = _SOURCE_DEFINITION_QUOTE_CLOSE.get(open_quote)
    if close_quote is None:
        return None
    close_index = payload.find(close_quote, open_quote_index + 1)
    if close_index <= open_quote_index + 1 or close_index - open_quote_index > 240:
        return None
    term = " ".join(payload[open_quote_index + 1 : close_index].split()).strip()
    body = payload[close_index + 1 :].strip()
    # Feed extraction often leaves a comma followed by a full stop outside the
    # definition.  It is punctuation around the payload, not legal body text.
    body = re.sub(r"\s*[,;]?\s*\.\s*$", "", body).strip(" ,;")
    if not term or not body:
        return None
    entry_text = f"{open_quote} {term} {close_quote} {body}"
    # A BlockAmendment can contain several independent definition rows.  They
    # require an explicit list/anchor elaboration, so do not let the first row
    # absorb its sibling merely because the bounded alias grammar permits more
    # than one quoted expression.  Alias entries remain admissible because the
    # second quote is joined by ``and`` rather than starting after a semicolon.
    if _UK_MULTIPLE_DEFINITION_ENTRY_TAIL_RE.search(entry_text):
        return None
    if not _looks_like_definition_entry_payload(entry_text):
        return None
    # A single definition-list entry may introduce aliases (for example two
    # quoted police-service expressions joined by ``and``).  The first quoted
    # term owns the typed alphabetical selector; the complete replacement
    # carries the alias text.  Keep the grammar bounded rather than requiring
    # one quote pair and silently rejecting a legally single entry.
    if not 1 <= len(re.findall(r"[“\"'‘]", entry_text)) <= 4:
        return None
    return {
        "original": f"TEXT_APPROPRIATE_DEFINITION_ENTRY_{term}",
        "replacement": entry_text,
        "definition_term": term,
        "definition_entry_text": entry_text,
        "ordering_rule_id": UK_DEFINITION_LIST_ALPHABETICAL_ORDER_RULE_ID,
        "rule_id": UK_APPROPRIATE_PLACE_DEFINITION_ENTRY_INSERT_RULE_ID,
    }


def _looks_like_definition_entry_payload(text: str, *, include_includes: bool = False) -> bool:
    """Return whether text contains a bounded quoted definition entry payload."""
    normalized = " ".join((text or "").split())
    if not normalized:
        return False
    lower = normalized.lower()
    predicates = predicate_substrings(with_includes=include_includes)
    for pos, char in enumerate(normalized):
        close_quote = _SOURCE_DEFINITION_QUOTE_CLOSE.get(char)
        if close_quote is None:
            continue
        close = normalized.find(close_quote, pos + 1)
        if close < 0:
            if char == "'":
                continue
            return False
        if close - pos > 240:
            continue
        semicolon = normalized.find(";", close + 1)
        tail_end = close + 320
        if semicolon >= 0:
            tail_end = min(tail_end, semicolon)
        tail = lower[close + 1 : tail_end]
        if any(predicate in tail for predicate in predicates):
            return True
    return False


def _looks_like_complete_schedule_payload(text: str) -> bool:
    """Reject whole-schedule source payloads from definition-entry recovery.

    A UK ``for Schedule N ... substitute the Schedule set out in Schedule M``
    clause carries the replacement schedule as a ``BlockAmendment`` child.  A
    broad source-context walk can otherwise see a neighbouring ``after the
    definition of ...`` clause and mis-own that complete payload as one
    definition entry.  The structural replacement lowerer owns this shape;
    the definition-entry family must remain leaf-scoped.
    """

    normalized = " ".join((text or "").split()).strip()
    if not normalized or len(normalized) < 240:
        return False
    if not re.match(r"^SCHEDULE\s+[0-9A-Z]+\b", normalized, flags=re.I):
        return False
    return bool(
        re.search(r"\bPART\s+1\b", normalized, flags=re.I)
        and re.search(r"\b(?:PART|SCHEDULE)\s+2\b", normalized, flags=re.I)
    )


def _looks_like_complete_section_payload(text: str) -> bool:
    """Keep a complete numbered section in the structural payload lane.

    A ``BlockAmendment`` child can carry the replacement body for a whole
    section while a nearby parent contains a definition-entry instruction.
    The child text may therefore look like a quoted ``means`` definition to
    the source-context classifier even though it owns the section node.  A
    heading, section number, and several numbered clauses are a deliberately
    narrow witness for that shape; leaf definition payloads do not satisfy the
    heading/numbered-clause sequence and remain eligible for the definition
    recognizer.
    """

    normalized = " ".join((text or "").split()).strip()
    if len(normalized) < 120:
        return False
    if re.match(
        r"^.{3,180}?\.\s+[0-9]+[A-Za-z]?\s+1\s+(?=[A-Z])",
        normalized,
        flags=re.S,
    ) is None:
        return False
    numbered_clause_count = len(
        re.findall(
            r"(?:^|[.;])\s*(?:[0-9]+[A-Za-z]?\s+)?"
            r"[0-9]+[A-Za-z]?\s+(?=[A-Z])",
            normalized,
            flags=re.S,
        )
    )
    return numbered_clause_count >= 3


UK_SOURCE_COMPLETE_SECTION_PAYLOAD_STRUCTURAL_RULE_ID = (
    "uk_effect_source_complete_section_payload_structural"
)


def _normalize_trailing_double_comma(text: str) -> str:
    """Normalize source payloads ending in a duplicated comma without regex backtracking."""
    stripped = text.rstrip()
    if not stripped.endswith(","):
        return text
    before_last = stripped[:-1].rstrip()
    if not before_last.endswith(","):
        return text
    return f"{before_last[:-1].rstrip()},"


def _normalize_definition_payload_dangling_open_quote(text: str) -> tuple[str, bool]:
    """Repair a definition-list payload whose first term lost its opening quote."""
    match = _UK_DEICTIC_DEFINITION_ENTRY_DANGLING_OPEN_QUOTE_RE.search(text)
    if match is None:
        return text, False
    prefix = match.group("prefix")
    term = " ".join(match.group("term").split()).strip()
    if not term:
        return text, False
    replacement = f"{prefix}“{term}” {match.group('predicate')}"
    return f"{text[: match.start()]}{replacement}{text[match.end():]}", True


def _source_after_definition_insert_term(text: str) -> str:
    """Extract the anchor term from a bounded definition-entry insert formula."""
    normalized = " ".join((text or "").split())
    if not normalized:
        return ""
    lower = normalized.lower()
    needle = "after the definition of"
    start = 0
    while True:
        idx = lower.find(needle, start)
        if idx < 0:
            return ""
        pos = idx + len(needle)
        while pos < len(normalized) and normalized[pos].isspace():
            pos += 1
        if lower.startswith("the ", pos):
            pos += len("the ")
            while pos < len(normalized) and normalized[pos].isspace():
                pos += 1
        if pos >= len(normalized):
            return ""
        close_quote = _SOURCE_DEFINITION_QUOTE_CLOSE.get(normalized[pos])
        if close_quote is None:
            start = idx + 1
            continue
        close = normalized.find(close_quote, pos + 1)
        if close < 0:
            return ""
        if close - pos > 240:
            start = pos + 1
            continue
        next_formula = lower.find(needle, close + 1)
        tail_end = close + 220
        if next_formula >= 0:
            tail_end = min(tail_end, next_formula)
        tail = lower[close + 1 : tail_end]
        if any(phrase in tail for phrase in _SOURCE_DEFINITION_INSERT_PHRASES):
            return normalized[pos + 1 : close].strip()
        start = close + 1


def _looks_like_appropriate_place_definition_entry_insert_text(text: str) -> bool:
    norm = " ".join((text or "").split())
    if not re.search(
        r"\b(?:at|in)\s+(?:an?|the)\s+appropriate\s+places?\b",
        norm,
        flags=re.I,
    ):
        return False
    if not re.search(r"\binsert(?:ed|ion)?\b", norm, flags=re.I):
        return False
    # Predicate vocabulary is single-sourced from definition_grammar; the
    # substring form (no trailing "as", plural have/are variants included) is the
    # one this membership check wants.
    return bool(
        re.search(
            _APPROPRIATE_PLACE_DEFINITION_ENTRY_PATTERN,
            norm,
            flags=re.I,
        )
    )


def _source_parent_appropriate_place_definition_entry_insert_context(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Detect parent-owned appropriate-place definition entry insertions.

    The extracted payload may be only the definition entry, while the parent
    formula supplies "insert ... at the appropriate place". That is a real
    source instruction, but not a deterministic placement without an explicit
    anchor or claim.
    """
    inserted = " ".join((extracted_text or "").split()).strip()
    if not inserted or not _looks_like_definition_entry_payload(inserted):
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        if not _source_definition_context_is_local(ancestor):
            continue
        # The immediate parent may contain several sibling BlockAmendments.
        # Use only the text preceding this payload so one definition cannot
        # absorb the next sibling while proving the shared placement formula.
        candidate_text = (
            _source_definition_parent_prefix_before_payload(ancestor, extracted_el)
            if ancestor_index == 0
            else _source_local_instruction_text_for_carried_payload(ancestor)
        )
        if not candidate_text:
            candidate_text = _source_local_instruction_text_for_carried_payload(ancestor)
        if not _looks_like_appropriate_place_definition_entry_insert_text(
            f"{candidate_text} {inserted}"
        ):
            continue
        source_parent_id = str(ancestor.get("id") or "")
        if not source_parent_id:
            source_parent_id = next(
                (
                    str(candidate.get("id"))
                    for candidate in ancestors[ancestor_index + 1 :]
                    if candidate.get("id")
                ),
                "",
            )
        return {
            "source_parent_id": source_parent_id,
            "source_parent_context_preview": candidate_text[:500],
        }
    return None


def _source_parent_definition_entry_insert_fragment(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    inserted: str,
) -> dict[str, str] | None:
    """Parse an appropriate-place definition entry from a carried payload.

    CLML often puts the operative formula on the parent ``P1para`` and leaves
    the ``BlockAmendment`` with only the quoted definition entry.  The source
    parent is the authority for the placement production; replay receives a
    typed marker and proves the live Definition-list boundary separately.
    """
    normalized_inserted = " ".join((inserted or "").split()).strip()
    if not normalized_inserted:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        if not _source_definition_context_is_local(ancestor):
            continue
        # The immediate parent may contain several sibling BlockAmendments.
        # Use only the text preceding this payload so one definition cannot
        # absorb the next sibling while proving the shared placement formula.
        candidate_text = (
            _source_definition_parent_prefix_before_payload(ancestor, extracted_el)
            if ancestor_index == 0
            else _source_local_instruction_text_for_carried_payload(ancestor)
        )
        if not candidate_text:
            candidate_text = _source_local_instruction_text_for_carried_payload(ancestor)
        if not candidate_text:
            continue
        candidate_norm = " ".join(candidate_text.split()).strip()
        # The local-context helper normally carries the BlockAmendment text;
        # synthetic/source adapters may return only the parent formula.  Do not
        # duplicate a payload that is already present in that witness.
        parse_text = (
            candidate_norm
            if normalized_inserted in candidate_norm
            else f"{candidate_norm} {normalized_inserted}"
        )
        parsed = parse_uk_appropriate_place_definition_entry(parse_text)
        if parsed is None:
            continue
        source_parent_id = str(ancestor.get("id") or "")
        if not source_parent_id:
            source_parent_id = next(
                (
                    str(candidate.get("id"))
                    for candidate in ancestors[ancestor_index + 1 :]
                    if candidate.get("id")
                ),
                "",
            )
        return {
            **parsed,
            "source_parent_id": source_parent_id,
            "source_parent_context_preview": candidate_norm[:500],
        }
    return None


def _source_definition_term_from_quoted_definition_phrase(text: str) -> str:
    """Extract a quoted term from a bounded ``definition of "X"`` phrase."""
    normalized = " ".join((text or "").split())
    if not normalized:
        return ""
    lower = normalized.lower()
    needle = "definition of"
    start = 0
    while True:
        idx = lower.find(needle, start)
        if idx < 0:
            return ""
        pos = idx + len(needle)
        while pos < len(normalized) and normalized[pos].isspace():
            pos += 1
        if lower.startswith("the ", pos):
            pos += len("the ")
            while pos < len(normalized) and normalized[pos].isspace():
                pos += 1
        if pos >= len(normalized):
            return ""
        close_quote = _SOURCE_DEFINITION_QUOTE_CLOSE.get(normalized[pos])
        if close_quote is None:
            start = idx + 1
            continue
        close = normalized.find(close_quote, pos + 1)
        if close < 0:
            return ""
        if close - pos > 240:
            start = pos + 1
            continue
        return normalized[pos + 1 : close].strip()


def _source_definition_term_from_substitution_formula(text: str) -> str:
    """Extract the old definition term from a bounded substitution formula.

    Some CLML rows have a dangling or split quote around the old term.  A
    greedy quote regex then consumes the replacement payload and can invent a
    cross-sibling selector.  This source-local recognizer instead bounds the
    term between ``for the definition of`` and the substitution verb.
    """
    normalized = " ".join((text or "").split()).strip()
    if not normalized:
        return ""
    lower = normalized.lower()
    start = 0
    end_phrases = (
        "there shall be substituted",
        "there is substituted",
        "shall be substituted",
        "is substituted",
        "substitute",
    )
    while True:
        formula_index = lower.find("for the definition of", start)
        if formula_index < 0:
            return ""
        term_start = formula_index + len("for the definition of")
        # The statutory term is normally the first quoted token after the
        # formula, even when a qualifier follows it (``“Registered” in
        # relation to nurses and midwives, substitute—``).  Stop at that
        # closing quote before considering the longer fallback span; otherwise
        # the qualifier is silently smuggled into the legal address and the
        # later replay selector can no longer name the definition entry.
        while term_start < len(normalized) and normalized[term_start].isspace():
            term_start += 1
        opening_quote = normalized[term_start : term_start + 1]
        closing_quote = _SOURCE_DEFINITION_QUOTE_CLOSE.get(opening_quote)
        if closing_quote is not None:
            closing_index = normalized.find(closing_quote, term_start + 1)
            if closing_index > term_start and closing_index - term_start <= 240:
                quoted_term = normalized[term_start + 1 : closing_index].strip()
                if quoted_term:
                    return quoted_term
        end_candidates = [
            lower.find(phrase, term_start)
            for phrase in end_phrases
            if lower.find(phrase, term_start) >= 0
        ]
        if not end_candidates:
            return ""
        term_end = min(end_candidates)
        if term_end - term_start > 320:
            start = formula_index + 1
            continue
        term = normalized[term_start:term_end].strip(" ,;:—–-.")
        # Quotes are punctuation around the source phrase, including the
        # malformed ``“Registered” in relation ...`` shape; the legal term
        # selector is the normalized wording, not those delimiters.
        term = term.replace("“", "").replace("”", "")
        term = term.replace("‘", "").replace("’", "")
        term = term.replace('"', "").replace("'", "")
        term = " ".join(term.split()).strip(" ,;:—–-.")
        if term and len(term) <= 260:
            return term
        start = formula_index + 1


def _previous_same_parent_structural_sibling(el: ET._Element) -> ET._Element | None:
    parent = el.getparent()
    if parent is None:
        return None
    siblings = [child for child in parent if isinstance(child.tag, str) and _direct_structural_num(child)]
    try:
        index = siblings.index(el)
    except ValueError:
        return None
    if index <= 0:
        return None
    return siblings[index - 1]


def _nearest_id_bearing_ancestor(el: ET._Element) -> str:
    current: ET._Element | None = el.getparent()
    while current is not None:
        source_id = current.get("id")
        if source_id:
            return str(source_id)
        current = current.getparent()
    return ""


def _source_carried_deictic_definition_entry_insert(
    *,
    extracted_el: ET._Element | None,
) -> dict[str, str] | None:
    """Resolve ``after that definition`` from an immediate same-parent sibling."""
    if extracted_el is None:
        return None
    instruction_text = _instruction_text_before_amendment_container(extracted_el)
    if not re.search(r"\bafter\s+that\s+definition\s+insert(?:ed)?\b", instruction_text, re.I):
        return None
    previous = _previous_same_parent_structural_sibling(extracted_el)
    if previous is None:
        return None
    previous_text = _source_local_instruction_text_for_carried_payload(previous)
    anchor_term = _source_definition_term_from_quoted_definition_phrase(previous_text)
    if not anchor_term:
        return None
    block_amendments = [
        descendant for descendant in extracted_el.iter() if _tag(descendant) == "BlockAmendment"
    ]
    if len(block_amendments) != 1:
        return None
    inserted = " ".join(_text_content(block_amendments[0]).split()).strip()
    payload_rule_ids: list[str] = []
    inserted, quote_normalized = _normalize_definition_payload_dangling_open_quote(inserted)
    if quote_normalized:
        payload_rule_ids.append(
            "uk_effect_source_carried_definition_entry_payload_open_quote_normalized"
        )
    if not inserted or not _looks_like_definition_entry_payload(inserted):
        return None
    return {
        "original": f"TEXT_AFTER_DEFINITION_{anchor_term}",
        "replacement": inserted,
        "source_parent_id": _nearest_id_bearing_ancestor(previous),
        "source_anchor_definition_term": anchor_term,
        "source_deictic_sibling_id": str(previous.get("id") or ""),
        "payload_normalization_rule_ids": US.join(payload_rule_ids),
        "rule_id": UK_SOURCE_CARRIED_DEICTIC_DEFINITION_ENTRY_INSERT_RULE_ID,
    }


def _fragment_substitution_source_carried_definition_child_at_end_insert(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve BlockAmendment payloads inserted at the end of a carried definition child."""
    if extracted_el is None or _tag(extracted_el) not in {"BlockAmendment", "InlineAmendment"}:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return None
    row_context = _instruction_text_before_amendment_container(ancestors[0])
    if not re.match(r"^\s*at\s+the\s+end\s+there\s+is\s+inserted\b", row_context, flags=re.I | re.S):
        return None
    definition_context = _source_definition_child_context_from_ancestors(ancestors)
    if not definition_context.term or not definition_context.label:
        return None
    inserted = " ".join((extracted_text or "").split()).strip()
    if not inserted:
        inserted = _text_content(extracted_el)
    inserted = " ".join(inserted.split()).strip()
    if not inserted:
        return None
    return {
        "original": (
            f"TEXT_IN_DEFINITION_CHILD_PARAGRAPH_"
            f"{definition_context.term}{US}{definition_context.label}{US}AT_END"
        ),
        "replacement": inserted,
        "source_parent_id": definition_context.source_parent_id,
        "source_definition_term": definition_context.term,
        "source_child_label": definition_context.label,
        "source_child_sublabel": definition_context.sublabel,
        "source_inserted_text": inserted,
        "rule_id": "uk_effect_source_carried_definition_child_at_end_insert_text_patch",
    }


def _previous_source_sibling_label(
    *,
    parent: ET._Element,
    extracted_el: ET._Element | None,
) -> str:
    children = list(parent)
    extracted_id = extracted_el.get("id") if extracted_el is not None else None
    for index, child in enumerate(children):
        if child is extracted_el or (extracted_id and child.get("id") == extracted_id):
            if index == 0:
                return ""
            return _clean_num(_direct_structural_num(children[index - 1]))
    return ""


def _fragment_substitution_source_carried_definition_child_insert(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve definition-child insertions whose child row says only "that paragraph"."""
    text = " ".join((extracted_text or "").split()).strip()
    if not text:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return None
    term = _source_definition_term_from_ancestors(ancestors)
    if not term:
        return None

    parent = ancestors[0]
    after_that_match = _SOURCE_CARRIED_AFTER_THAT_DEFINITION_CHILD_INSERT_RE.match(text)
    if after_that_match is not None:
        anchor_label = _previous_source_sibling_label(parent=parent, extracted_el=extracted_el)
        inserted = after_that_match.group("inserted").strip()
    else:
        at_end_match = _SOURCE_CARRIED_AT_END_DEFINITION_CHILD_INSERT_RE.match(text)
        if at_end_match is None:
            return None
        anchor_label = _clean_num(at_end_match.group("label"))
        inserted = at_end_match.group("inserted").strip()
    if not anchor_label or not inserted:
        return None

    source_parent_id = str(parent.get("id") or "")
    if not source_parent_id:
        source_parent_id = next(
            (str(candidate.get("id")) for candidate in ancestors[1:] if candidate.get("id")),
            "",
        )
    return {
        "original": f"TEXT_AFTER_DEFINITION_PARAGRAPH_{term}_AFTER_{anchor_label}",
        "replacement": inserted,
        "source_parent_id": source_parent_id,
        "source_anchor_child_label": anchor_label,
        "rule_id": "uk_effect_source_carried_definition_child_insert_text_patch",
    }


def _fragment_substitution_source_carried_definition_child_text_omission(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve definition-child word omissions whose parent supplies the term."""
    text = " ".join((extracted_text or "").split()).strip()
    if not text:
        return None
    match = _UK_DEFINITION_CHILD_TEXT_OMISSION_RE.match(text)
    if match is None:
        return None
    label = _clean_num(match.group("label"))
    original = " ".join(match.group("original").split()).strip()
    if not label or not original:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        return None
    term = _source_definition_term_from_local_ancestor_context(
        ancestors,
        start_index=0,
        extracted_el=extracted_el,
    )
    if not term:
        return None
    parent = ancestors[0]
    source_parent_id = str(parent.get("id") or "")
    if not source_parent_id:
        source_parent_id = next(
            (str(candidate.get("id")) for candidate in ancestors[1:] if candidate.get("id")),
            "",
        )
    return {
        "original": f"TEXT_IN_DEFINITION_CHILD_PARAGRAPH_{term}{US}{label}{US}{original}",
        "replacement": "",
        "source_parent_id": source_parent_id,
        "source_definition_term": term,
        "source_child_label": label,
        "source_child_original_text": original,
        "rule_id": "uk_effect_source_carried_definition_child_text_omission_text_patch",
    }


def lower_source_carried_definition_child_text_omission(
    *,
    effect: UKEffectRecord,
    curr_action: str,
    content_ir: dict[str, Any] | None,
    fragment_subs: list[dict[str, str]] | None,
    op_text_match: str | None,
    op_text_replacement: str | None,
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKDefinitionTextPatchLowering:
    detail = (
        _fragment_substitution_source_carried_definition_child_text_omission(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
        )
        if extracted_text
        else None
    )
    if detail is None:
        return UKDefinitionTextPatchLowering(
            target=target,
            curr_action=curr_action,
            content_ir=content_ir,
            fragment_subs=fragment_subs,
            op_text_match=op_text_match,
            op_text_replacement=op_text_replacement,
        )

    text_match = detail["original"]
    replacement = detail["replacement"]
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_source_carried_definition_child_text_omission_text_patch",
        family="source_context_elaboration",
        reason_code="definition_child_text_omission_resolved_from_parent_source",
        reason=(
            "UK child-row source names only a definition paragraph and quoted "
            "omitted text, while the parent source instruction names the "
            "definition term; lowering combines those source-local facts into "
            "a bounded definition-child text omission instead of deleting the "
            "quoted word from the whole target subsection."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
                "target": legal_address_identity_token(target),
            "source_parent_id": str(detail.get("source_parent_id") or ""),
            "source_definition_term": str(detail.get("source_definition_term") or ""),
            "source_child_label": str(detail.get("source_child_label") or ""),
            "text_match": text_match,
            "replacement": replacement,
        },
    )
    return UKDefinitionTextPatchLowering(
        target=target,
        curr_action="text_repeal" if replacement == "" else "text_replace",
        content_ir=None,
        fragment_subs=[detail],
        op_text_match=text_match,
        op_text_replacement=replacement,
    )


def lower_source_carried_definition_child_at_end_insert(
    *,
    effect: UKEffectRecord,
    curr_action: str,
    content_ir: dict[str, Any] | None,
    fragment_subs: list[dict[str, str]] | None,
    op_text_match: str | None,
    op_text_replacement: str | None,
    target: LegalAddress,
    target_ref: str,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKDefinitionTextPatchLowering:
    detail = (
        _fragment_substitution_source_carried_definition_child_at_end_insert(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
        )
        if extracted_text and curr_action == "insert"
        else None
    )
    if detail is None:
        return UKDefinitionTextPatchLowering(
            target=target,
            curr_action=curr_action,
            content_ir=content_ir,
            fragment_subs=fragment_subs,
            op_text_match=op_text_match,
            op_text_replacement=op_text_replacement,
        )

    text_match = detail["original"]
    replacement = detail["replacement"]
    lowered_target = refine_source_definition_child_target(
        effect=effect,
        target=target,
        fragment=detail,
        target_ref=target_ref,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    )

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id="uk_effect_source_carried_definition_child_at_end_insert_text_patch",
        family="source_context_elaboration",
        reason_code="definition_child_at_end_insert_resolved_from_parent_source",
        reason=(
            "UK source payload contains only the inserted definition-child tail, "
            "while the parent source instruction names the definition term and "
            "paragraph; lowering combines those source-local facts into a bounded "
            "definition-child text append instead of inserting an unreachable "
            "address-only subparagraph."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(lowered_target),
            "source_parent_id": str(detail.get("source_parent_id") or ""),
            "source_definition_term": str(detail.get("source_definition_term") or ""),
            "source_child_label": str(detail.get("source_child_label") or ""),
            "source_child_sublabel": str(detail.get("source_child_sublabel") or ""),
            "text_match": text_match,
            "replacement": replacement,
        },
    )
    return UKDefinitionTextPatchLowering(
        target=lowered_target,
        curr_action="text_replace",
        content_ir=None,
        fragment_subs=[detail],
        op_text_match=text_match,
        op_text_replacement=replacement,
    )


def _fragment_substitution_source_carried_definition_entry_insert(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve definition-entry insertions whose payload omits the parent anchor."""
    inserted = " ".join((extracted_text or "").split()).strip()
    payload_rule_ids: list[str] = []
    appropriate_place_without_anchor = False
    instruction_body = _strip_appropriate_place_definition_entry_instruction(inserted)
    if instruction_body is not None:
        inserted = instruction_body
        payload_rule_ids.append(
            "uk_effect_source_carried_definition_entry_payload_instruction_stripped"
        )
        appropriate_place_without_anchor = True
    normalized_inserted = _normalize_trailing_double_comma(inserted).strip()
    if normalized_inserted != inserted:
        inserted = normalized_inserted
        payload_rule_ids.append(
            "uk_effect_source_carried_definition_entry_payload_punctuation_normalized"
        )
    # A complete schedule replacement is structurally owned by the schedule
    # lowerer, even when its payload contains quoted ``means`` definitions.
    # Do this gate before the source-context ancestor walk: that walk may find
    # an unrelated neighbouring definition formula and would otherwise smuggle
    # a whole schedule through a leaf text selector.
    if _looks_like_complete_schedule_payload(inserted) or _looks_like_complete_section_payload(
        inserted
    ):
        return None
    if not inserted or not _looks_like_definition_entry_payload(inserted):
        deictic_fragment = _source_carried_deictic_definition_entry_insert(
            extracted_el=extracted_el,
        )
        if deictic_fragment is not None:
            return deictic_fragment
        return None

    parent_appropriate_place_fragment = _source_parent_definition_entry_insert_fragment(
        extracted_el=extracted_el,
        source_root=source_root,
        inserted=inserted,
    )
    if parent_appropriate_place_fragment is not None:
        if payload_rule_ids:
            parent_appropriate_place_fragment = {
                **parent_appropriate_place_fragment,
                "payload_normalization_rule_ids": US.join(payload_rule_ids),
            }
        return parent_appropriate_place_fragment
    if appropriate_place_without_anchor:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        if not _source_definition_context_is_local(ancestor):
            continue
        candidate_text = _source_local_instruction_text_for_carried_payload(ancestor)
        anchor_term = _source_after_definition_insert_term(candidate_text)
        if not anchor_term:
            continue
        source_parent_id = str(ancestor.get("id") or "")
        if not source_parent_id:
            source_parent_id = next(
                (str(candidate.get("id")) for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")),
                "",
            )
        return {
            "original": f"TEXT_AFTER_DEFINITION_{anchor_term}",
            "replacement": inserted,
            "definition_term": _source_definition_term_from_payload(inserted),
            "source_parent_id": source_parent_id,
            "source_anchor_definition_term": anchor_term,
            "payload_normalization_rule_ids": US.join(payload_rule_ids),
            "rule_id": "uk_effect_source_carried_definition_entry_insert_text_patch",
        }
    return None


def _fragment_substitution_source_carried_definition_entry_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve definition substitutions whose block payload omits the old term."""
    replacement = " ".join((extracted_text or "").split()).strip()
    if _looks_like_appropriate_place_definition_entry_insert_text(replacement):
        return None
    # Whole-schedule substitutions are complete structural payloads.  They
    # must not be reduced to a definition-entry text selector merely because
    # the replacement schedule happens to contain quoted ``means`` clauses.
    if _looks_like_complete_schedule_payload(
        replacement
    ) or _looks_like_complete_section_payload(replacement):
        return None
    if not replacement or not _looks_like_definition_entry_payload(
        replacement,
        include_includes=True,
    ):
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    if not ancestors:
        ancestors = _unique_source_ancestor_chain_by_tag_text(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        if not _source_definition_context_is_local(ancestor):
            continue
        candidate_text = _source_local_instruction_text_for_carried_payload(ancestor)
        original_term = _source_definition_term_from_substitution_formula(candidate_text)
        if not original_term:
            match = _SOURCE_FOR_DEFINITION_SUBSTITUTE_RE.search(candidate_text)
            if match is None:
                continue
            original_term = " ".join(match.group("term").split()).strip()
        if not original_term:
            return None
        source_parent_id = str(ancestor.get("id") or "")
        if not source_parent_id:
            source_parent_id = next(
                (str(candidate.get("id")) for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")),
                "",
            )
        return {
            "original": f"TEXT_DEFINITION_ENTRY_{original_term}",
            "replacement": replacement,
            "definition_term": _source_definition_term_from_payload(replacement),
            "source_parent_id": source_parent_id,
            "source_original_definition_term": original_term,
            "rule_id": "uk_effect_source_carried_definition_entry_substitution_text_patch",
        }
    return None


def _fragment_substitution_source_carried_following_words_repeal(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve block payloads whose parent says the following words are repealed."""
    original = " ".join((extracted_text or "").split()).strip()
    if not original or _SOURCE_CARRIED_FRAGMENT_ACTION_RE.search(original):
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        candidate_text = _instruction_text_before_amendment_container(ancestor)
        if not candidate_text:
            candidate_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not candidate_text:
            continue
        if not _has_following_words_repeal_instruction(
            candidate_text,
            lowered_text=candidate_text.lower(),
        ):
            continue
        source_parent_id = str(ancestor.get("id") or "")
        if not source_parent_id:
            source_parent_id = next(
                (str(candidate.get("id")) for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")),
                "",
            )
        return {
            "original": original,
            "replacement": "",
            "source_parent_id": source_parent_id,
            "rule_id": "uk_effect_source_carried_following_words_repeal_text_patch",
        }
    return None


def _fragment_substitution_source_carried_after_quoted_anchor_insert(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve block payloads whose parent instruction gives the after-anchor."""
    inserted = " ".join((extracted_text or "").split()).strip()
    if not inserted:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        candidate_text = _instruction_text_before_amendment_container(ancestor)
        if not candidate_text:
            candidate_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not candidate_text:
            continue
        inline_match = _SOURCE_AFTER_QUOTED_ANCHOR_INLINE_INSERT_RE.search(candidate_text)
        match = inline_match or _SOURCE_AFTER_QUOTED_ANCHOR_INSERT_RE.search(candidate_text)
        if match is None:
            return None
        anchor = " ".join(match.group("anchor").split()).strip()
        if not anchor:
            return None
        inline_inserted = (
            " ".join(inline_match.group("inserted").split()).strip()
            if inline_match is not None
            else ""
        )
        inserted_text = inline_inserted or inserted
        source_parent_id = str(ancestor.get("id") or "")
        if not source_parent_id:
            source_parent_id = next(
                (str(candidate.get("id")) for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")),
                "",
            )
        joiner = "" if inserted_text.startswith((" ", ",", ".", ";", ":", ")")) else " "
        definition_term = _source_definition_term_from_local_ancestor_context(
            ancestors,
            start_index=ancestor_index,
            extracted_el=extracted_el,
        )
        original = anchor
        if definition_term:
            original = f"TEXT_IN_DEFINITION_{definition_term}{US}AFTER{US}{anchor}"
        return {
            "original": original,
            "replacement": f"{anchor}{joiner}{inserted_text}",
            "source_parent_id": source_parent_id,
            "source_anchor_text": anchor,
            "source_definition_term": definition_term,
            "source_inserted_text": inserted_text,
            "rule_id": "uk_effect_source_carried_after_quoted_anchor_insert_text_patch",
        }
    return None


def _fragment_substitution_source_carried_quoted_text_substitution(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> dict[str, str] | None:
    """Resolve block payloads whose parent instruction gives the quoted preimage."""
    if extracted_el is None or _tag(extracted_el) not in {"BlockAmendment", "InlineAmendment"}:
        return None
    replacement = " ".join((extracted_text or "").split()).strip()
    if not replacement:
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        candidate_text = _instruction_text_before_amendment_container(ancestor)
        if not candidate_text:
            candidate_text = _source_lead_text_before_subordinate_rows(ancestor)
        if not candidate_text:
            continue
        match = _SOURCE_FOR_QUOTED_TEXT_SUBSTITUTE_RE.search(candidate_text)
        if match is None:
            return None
        original = " ".join(match.group("original").split()).strip()
        if not original:
            return None
        source_parent_id = str(ancestor.get("id") or "")
        if not source_parent_id:
            source_parent_id = next(
                (str(candidate.get("id")) for candidate in ancestors[ancestor_index + 1 :] if candidate.get("id")),
                "",
            )
        return {
            "original": original,
            "replacement": replacement,
            "source_parent_id": source_parent_id,
            "source_original_text": original,
            "rule_id": "uk_effect_source_carried_quoted_text_substitution_text_patch",
        }
    return None
