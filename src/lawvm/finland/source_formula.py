"""Shared Finlex enacting-formula surface classifiers.

Finlex publishes the same AKN formula shape in both authentic expressions.
Before a language-owned recognizer runs, the metadata seam needs one cheap
answer to a structural question: does the text outside a named formula block
contain an operative-action cue, or is it only presentation prose?  This
module owns that lexical prefilter for the Finland frontend.

The predicate is deliberately not a legal-language parser.  It does not
identify an action, resolve a target, or authorize replay; callers must still
pass the retained formula text to the owning typed recognizer.  Keeping the
cue vocabulary here prevents each FI-* expression lane from growing a
language-specific copy of the same source-extraction rule.
"""

from __future__ import annotations

import re

from lawvm.core.regex_safety import compile_classifier_regex


FINLEX_FORMULA_CUE_RULE_ID = "fi.finlex.source_formula.operative_cue.v1"

# Finnish repeal clauses use both the passive drafting form (``kumotaan``)
# and the active form (``kumoaa``), especially in older body provisions.  Keep
# the pair at this shared Finlex source seam so FI-* lanes do not grow
# subtly-divergent trigger vocabularies.  This is lexical routing only; the
# owning clause/VTS recognizer still has to prove the target and action.
FINLEX_REPEAL_FORMS: tuple[str, str] = ("kumotaan", "kumoaa")
FINLEX_REPEAL_FORM_RE = compile_classifier_regex(
    r"\b(?:kumotaan|kumoaa)\b",
    flags=re.IGNORECASE | re.UNICODE,
    classifier_id="fi.finlex.source_formula.repeal_form.v1",
)

# These are surface forms used in the two authentic Finlex expressions.  The
# list is intentionally limited to action-word cues, not generic enactment
# verbs such as ``säädetään``/``stadgas``: presentation text may contain the
# latter while a named block carries the actual amendment clause.  This regex
# is a single-string predicate, not a substitute for the FI ClauseAST or a
# Swedish source-reference recognizer.
_FINLEX_OPERATIVE_FORMULA_CUE_RE = compile_classifier_regex(
    r"\b(?:"
    r"kumotaan|kumoaa|muutetaan|lisätään|poistetaan|siirretään|korvataan|otetaan|"
    r"upphävs|upphävas|upphäves|ändras|fogas|foga|"
    r"avlägsnas|flyttas|ersätts|införs"
    r")\b",
    flags=re.IGNORECASE | re.UNICODE,
    classifier_id=FINLEX_FORMULA_CUE_RULE_ID,
)


def finlex_formula_has_operative_cue(text: str) -> bool:
    """Return whether *text* has a known Finlex operative-action cue.

    This is an extraction prefilter only.  A ``True`` result means that a
    caller should retain the formula's surrounding source text for its typed
    parser; it never proves that a legal operation exists.
    """

    if type(text) is not str:
        raise TypeError("Finlex formula text must be str")
    return _FINLEX_OPERATIVE_FORMULA_CUE_RE.search(text) is not None


def finlex_repeal_has_operative_cue(text: str) -> bool:
    """Return whether *text* contains a Finnish repeal-form cue.

    This is deliberately a prefilter, not replay authority.  Callers use the
    result to retain a source candidate for the typed repeal recognizer.
    """

    if type(text) is not str:
        raise TypeError("Finlex formula text must be str")
    return FINLEX_REPEAL_FORM_RE.search(text) is not None


__all__ = [
    "FINLEX_FORMULA_CUE_RULE_ID",
    "FINLEX_REPEAL_FORMS",
    "FINLEX_REPEAL_FORM_RE",
    "finlex_formula_has_operative_cue",
    "finlex_repeal_has_operative_cue",
]
