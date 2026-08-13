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
_APPLICATION_FORMULA_AS_IF_REPEAL_RE = compile_classifier_regex(
    rf"\b{_APPLICATION_FORMULA_SUBJECT_RE}\b[^.;]{{0,220}}"
    r"\b(?:shall\s+apply|applies)\b[^.;]{0,220}"
    r"\bas\s+if\s+it\s+were\s+(?:a )?repeal\b",
    flags=re.I,
    classifier_id="uk.application_formula.as_if_repeal",
)
_APPLICATION_FORMULA_INTERPRETATION_ACT_RE = compile_classifier_regex(
    r"\bthe\s+interpretation\s+act\s+1978\b[^.;]{0,220}"
    r"\bshall\s+apply\s+for\s+the\s+interpretation\s+of\b",
    flags=re.I,
    classifier_id="uk.application_formula.interpretation_act_for_interpretation",
)
_APPLICATION_FORMULA_INTERPRETATION_ACT_APPLICATION_RE = compile_classifier_regex(
    r"\bsection\s+7\s+of\s+the\s+interpretation\s+act\s+1978\b"
    # ``(c. 30)`` and similar statutory citations contain a period inside a
    # parenthetical; a bounded lazy bridge admits that citation without
    # turning the recognizer into an unbounded sentence scan.
    r".{0,220}?\bin\s+its\s+application\s+to\b",
    flags=re.I,
    classifier_id="uk.application_formula.interpretation_act_application",
)
_APPLICATION_FORMULA_PROCEDURE_DESPITE_INTERPRETATION_ACT_RE = compile_classifier_regex(
    r"\bmay\s+\(in\s+spite\s+of\s+section\s+"
    r"[0-9A-Za-z]+\s+of\s+the\s+interpretation\s+act\s+1978\)\s+"
    r"be\s+subject\s+to\s+a\s+different\s+procedure\b",
    flags=re.I,
    classifier_id="uk.application_formula.procedure_despite_interpretation_act",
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
    # A counterfactual application formula may contain the word ``repeal``
    # without directing any printed-text repeal.  Keep this production
    # bounded to a typed subject followed by ``apply`` and the exact
    # ``as if it were a repeal`` relation; it must be recognized before the
    # generic textual-action guard below so the surface word cannot turn into
    # replay authority.
    match = _APPLICATION_FORMULA_AS_IF_REPEAL_RE.search(normalized)
    if match is not None:
        # Do not let a later ``section ... shall apply`` fragment hide an
        # earlier explicit amendment instruction in the same source clause.
        # Such a mixed clause remains on the typed action/residual lane; the
        # counterfactual production is admitted only when no textual-action
        # token precedes the matched application subject.
        if _APPLICATION_FORMULA_TEXTUAL_ACTION_RE.search(
            normalized[: match.start()]
        ) is not None:
            return None
        return UKApplicationFormulaEvidence(
            production="uk_application_formula:as_if_repeal",
            relation="as_if_repeal",
            source_text=normalized[:400],
        )
    match = _APPLICATION_FORMULA_INTERPRETATION_ACT_RE.search(normalized)
    if match is not None:
        # The application production itself contains no textual action word.
        # If an explicit amendment appears anywhere in the same extracted
        # clause, keep the clause on the canonical action/residual lane rather
        # than allowing an application observation to mask that instruction.
        if _APPLICATION_FORMULA_TEXTUAL_ACTION_RE.search(normalized) is not None:
            return None
        return UKApplicationFormulaEvidence(
            production="uk_application_formula:interpretation_act_for_interpretation",
            relation="interpretation_act_for_interpretation",
            source_text=normalized[:400],
        )
    match = _APPLICATION_FORMULA_INTERPRETATION_ACT_APPLICATION_RE.search(
        normalized
    )
    if match is not None:
        if _APPLICATION_FORMULA_TEXTUAL_ACTION_RE.search(normalized) is not None:
            return None
        return UKApplicationFormulaEvidence(
            production="uk_application_formula:interpretation_act_application",
            relation="interpretation_act_application",
            source_text=normalized[:400],
        )
    match = _APPLICATION_FORMULA_PROCEDURE_DESPITE_INTERPRETATION_ACT_RE.search(
        normalized
    )
    if match is not None:
        # This production deliberately permits contextual ``revokes``,
        # ``amends`` and ``re-enacts`` language: the typed witness is the
        # procedural exception (different procedure despite Interpretation Act
        # s. 14), not a printed-text instruction for the affected provision.
        # The explicit amendment guard still prevents a mixed clause from being
        # hidden behind the application observation.
        if _APPLICATION_FORMULA_TEXTUAL_ACTION_RE.search(normalized) is not None:
            return None
        return UKApplicationFormulaEvidence(
            production=(
                "uk_application_formula:procedure_despite_interpretation_act"
            ),
            relation="procedure_despite_interpretation_act",
            source_text=normalized[:400],
        )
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
