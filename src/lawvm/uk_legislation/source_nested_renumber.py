"""Recognizer for UK nested-renumber-and-split amendment instructions.

This is a small source-language grammar, not a replay fallback.  It accepts
only the explicit construction that creates subsection (1) and then introduces
contiguous lettered paragraphs by named text anchors.  The result is a typed
``TextSplitSpec`` consumed by core replay/timeline code.
"""

from dataclasses import dataclass
import re
from lawvm.core.regex_safety import compile_classifier_regex

from lawvm.core.ir import (
    IRNodeKind,
    LegalAddress,
    TextSelector,
    TextSplitChildSpec,
    TextSplitSpec,
)
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.target_parser import _parse_affected_target

UK_NESTED_RENUMBER_SPLIT_RULE_ID = "uk_effect_nested_renumber_split_lowered"

_NESTED_RENUMBER_LEAD_RE = compile_classifier_regex(
    r"^at\s+the\s+beginning\s+there\s+shall\s+be\s+inserted\s+"
    r"[\u201c\"'\u2018]\(1\)[\u201d\"'\u2019]\s+and\s+in\s+the\s+"
    r"subsection\s+\(1\)\s+so\s+formed\s*[\u2014\-]\s*",
    re.IGNORECASE,
    classifier_id="uk_legislation.source_nested_renumber.nested_renumber_lead_re",
    enable_prefilter=True,
)
_NESTED_RENUMBER_LEAD_WITH_ORDINAL_RE = compile_classifier_regex(
    r"^\d{1,4}[A-Za-z]?\s+at\s+the\s+beginning\s+there\s+shall\s+be\s+inserted\s+"
    r"[\u201c\"'\u2018]\(1\)[\u201d\"'\u2019]\s+and\s+in\s+the\s+"
    r"subsection\s+\(1\)\s+so\s+formed\s*[\u2014\-]\s*",
    re.IGNORECASE,
    classifier_id="uk_legislation.source_nested_renumber.nested_renumber_lead_with_ordinal_re",
    enable_prefilter=True,
)
_NESTED_RENUMBER_CLAUSE_RE = compile_classifier_regex(
    r"(?P<label>[a-z])\s+after\s+"
    r"(?P<open>[\u201c\"'\u2018])(?P<anchor>[^\u201c\"'\u201d\u2018\u2019]{1,400})"
    r"(?P<close>[\u201d\"'\u2019])\s+there\s+shall\s+be\s+inserted\s+"
    r"(?P<insert_open>[\u201c\"'\u2018])(?P<inserted>[^\u201c\"'\u201d\u2018\u2019]{1,80})"
    r"(?P<insert_close>[\u201d\"'\u2019])",
    re.IGNORECASE,
    classifier_id="uk_legislation.source_nested_renumber.nested_renumber_clause_re",
    enable_prefilter=True,
)


@dataclass(frozen=True, slots=True)
class UKNestedRenumberSplitProgram:
    """Typed lowering result for one nested UK renumber instruction."""

    source_target: LegalAddress
    destination_parent: LegalAddress
    effect_destination: LegalAddress
    split_spec: TextSplitSpec
    anchors: tuple[str, ...]
    labels: tuple[str, ...]


def _normalise_source_text(text: str) -> str:
    return " ".join(str(text).replace("\u00a0", " ").split())


def _effect_metadata_addresses(effect: UKEffectRecord) -> tuple[LegalAddress, LegalAddress] | None:
    effect_type = _normalise_source_text(effect.effect_type or "")
    before, marker, after = effect_type.partition(" renumbered as ")
    if not marker or not before.strip() or not after.strip():
        return None
    try:
        source = _parse_affected_target(before.strip())
        destination = _parse_affected_target(after.strip())
    except ValueError:
        return None
    return source, destination


def parse_uk_nested_renumber_split(
    effect: UKEffectRecord,
    extracted_text: str | None,
) -> UKNestedRenumberSplitProgram | None:
    """Parse one explicit ``at the beginning ... subsection (1)`` program.

    Any mismatch, missing anchor, non-contiguous label, or disagreement with
    the effect's named destination returns ``None``.  The caller then retains
    the ordinary unsupported-source receipt; no guessed operation is emitted.
    """

    if not isinstance(effect, UKEffectRecord) or not extracted_text:
        return None
    addresses = _effect_metadata_addresses(effect)
    if addresses is None:
        return None
    source_target, effect_destination = addresses
    text = _normalise_source_text(extracted_text)
    lead = _NESTED_RENUMBER_LEAD_WITH_ORDINAL_RE.match(text)
    if lead is None:
        lead = _NESTED_RENUMBER_LEAD_RE.match(text)
    if lead is None:
        return None

    body = text[lead.end() :].strip()
    clauses: list[tuple[str, str]] = []
    position = 0
    while position < len(body):
        while position < len(body) and body[position] in " ;,":
            position += 1
        if body[position : position + 3].lower() == "and":
            after_and = position + 3
            if after_and == len(body) or body[after_and].isspace():
                position = after_and
                while position < len(body) and body[position].isspace():
                    position += 1
        match = _NESTED_RENUMBER_CLAUSE_RE.match(body, position)
        if match is None:
            tail = body[position:].strip(" .;,")
            if not tail:
                break
            return None
        label = match.group("label").lower()
        inserted = match.group("inserted").strip().lower()
        if inserted != f"({label})":
            return None
        anchor = " ".join(match.group("anchor").split())
        if not anchor:
            return None
        clauses.append((label, anchor))
        position = match.end()

    if len(clauses) < 2:
        return None
    labels = tuple(label for label, _anchor in clauses)
    if labels[0] != "a" or any(
        ord(label) != ord(labels[index - 1]) + 1
        for index, label in enumerate(labels[1:], start=1)
    ):
        return None

    destination_parent_path = source_target.path + (("subsection", "1"),)
    if effect_destination.path[: len(destination_parent_path)] != destination_parent_path:
        return None
    destination_tail = effect_destination.path[len(destination_parent_path) :]
    if tuple(label for _kind, label in destination_tail) != labels:
        return None

    child_specs = tuple(
        TextSplitChildSpec(
            kind=IRNodeKind.PARAGRAPH,
            label=label,
            end_selector=(
                TextSelector(match_text=clauses[index + 1][1])
                if index + 1 < len(clauses)
                else None
            ),
        )
        for index, (label, _anchor) in enumerate(clauses)
    )
    split_spec = TextSplitSpec(
        prefix_selector=TextSelector(match_text=clauses[0][1]),
        children=child_specs,
        source_rule_id=UK_NESTED_RENUMBER_SPLIT_RULE_ID,
    )
    destination_parent = LegalAddress(
        path=destination_parent_path,
        ordinals=source_target.ordinals,
        root=source_target.root,
    )
    return UKNestedRenumberSplitProgram(
        source_target=source_target,
        destination_parent=destination_parent,
        effect_destination=effect_destination,
        split_spec=split_spec,
        anchors=tuple(anchor for _label, anchor in clauses),
        labels=labels,
    )
