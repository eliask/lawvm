"""Canonical recognizer for typeless UK application formulas.

This module is intentionally dependency-light so both lowering and source
adjudication can consume the same source-language production without creating a
phase cycle.  The recognizer returns evidence only; it never authorizes an
overlay claim or replay mutation.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

from lawvm.core.regex_safety import compile_classifier_regex


@dataclass(frozen=True, slots=True)
class UKApplicationFormulaEvidence:
    """Proof that source prose is an application formula, not a text rewrite."""

    production: str
    relation: str
    source_text: str


# Keep the subject vocabulary explicit so an ordinary sentence such as ``the
# period has effect ...`` does not become an application overlay merely because
# it contains the phrase.  The bounded bridge covers a citation and its
# parenthetical qualifier without turning the recognizer into a free-text scan.
_APPLICATION_FORMULA_SUBJECT_RE = (
    r"(?:section|sections|subsection|subsections|paragraph|paragraphs|"
    r"sub-?paragraph|sub-?paragraphs|schedule|schedules|part|parts|"
    r"chapter|chapters|article|articles|provision|provisions|"
    r"the\s+following\s+provisions)"
)
_APPLICATION_FORMULA_INSTEAD_RE = compile_classifier_regex(
    rf"\b{_APPLICATION_FORMULA_SUBJECT_RE}\b.{{0,220}}?"
    r"\b(?:has|have|shall\s+have)\s+effect\s+"
    r"(?P<relation>instead\s+of|in\s+place\s+of)\b",
    flags=re.I,
    classifier_id="uk.application_formula.instead_or_in_place",
)
_APPLICATION_FORMULA_RELATION_RE = compile_classifier_regex(
    rf"\b{_APPLICATION_FORMULA_SUBJECT_RE}\b.{{0,220}}?"
    r"\b(?:has|have|shall\s+have)\s+effect\s+in\s+relation\s+to\b",
    flags=re.I,
    classifier_id="uk.application_formula.in_relation_to",
)
_APPLICATION_FORMULA_TEXTUAL_ACTION_RE = compile_classifier_regex(
    r"\b(?:insert\w*|substitut\w*|replac\w*|repeal\w*|omit\w*|"
    r"renumber\w*)\b",
    flags=re.I,
    classifier_id="uk.application_formula.textual_action_guard",
)


def application_formula_source_evidence(
    source_text: str,
) -> Optional[UKApplicationFormulaEvidence]:
    """Recognize one bounded typeless application/modification formula.

    This is a source-language prefilter for the no-textual-action lane.  A
    contextual amendment verb is deliberately rejected; the canonical action
    recognizer must own a real insert/replace/repeal instruction first.
    """

    normalized = " ".join((source_text or "").split()).strip()
    if not normalized:
        return None
    if _APPLICATION_FORMULA_TEXTUAL_ACTION_RE.search(normalized) is not None:
        return None
    match = _APPLICATION_FORMULA_INSTEAD_RE.search(normalized)
    if match is not None:
        relation = " ".join((match.group("relation") or "").split()).lower()
        return UKApplicationFormulaEvidence(
            production="uk_application_formula:instead_or_in_place",
            relation=relation,
            source_text=normalized[:400],
        )
    match = _APPLICATION_FORMULA_RELATION_RE.search(normalized)
    if match is not None:
        return UKApplicationFormulaEvidence(
            production="uk_application_formula:in_relation_to",
            relation="in relation to",
            source_text=normalized[:400],
        )
    return None


__all__ = ["UKApplicationFormulaEvidence", "application_formula_source_evidence"]
