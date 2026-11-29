"""Finnish CTSF wording-elision rules (§2.3 core/frontend firewall).

``core/ctsf.to_ctsf`` used to strip three Finlex presentation conventions from
every wording facet: the "Aiempi sanamuoto kuuluu:" former-wording banner, a
momentti's own "N." ordinal, and a flat digit-item's own "N)" prefix.  Those are
facts about the Finnish language and the Finlex consolidation renderer, so the
kernel no longer knows them.  It takes an ordered tuple of frontend wording
elisions (default empty) and treats each verdict as opaque; Finland supplies
:data:`FI_CTSF_WORDING_ELISIONS` at its CTSF call sites.

The rule ids are unchanged, so FI elision witnesses and the spec-ledger lens
rows keep their names.  Their admission control pairs live in
``lawvm.finland.ctsf_fi_admission_rules``, evaluated under these elisions.
"""

import re

from lawvm.core.ctsf import CTSFWordingElider, CTSFWordingElision
from lawvm.core.regex_safety import compile_classifier_regex

FORMER_WORDING_RULE_ID = "ctsf.text.aiempi_sanamuoto_elision"
MOMENTTI_ORDINAL_RULE_ID = "ctsf.text.momentti_ordinal_elision"
DIGIT_ITEM_RENESTING_RULE_ID = "ctsf.structure.digit_item_renesting_elision"

# lawvm-regex: Finlex former-wording banner; the block from the marker onward is
# the superseded prior wording a 1-D consolidation shows.  No amendment
# addresses it (§1.1); the rule cuts from the marker to end of the wording.
_FORMER_WORDING_MARKER_RE = compile_classifier_regex(
    r"\s*Aiempi sanamuoto kuuluu:.*$",
    re.IGNORECASE | re.DOTALL,
    classifier_id="finland.ctsf_fi_rules.former_wording_marker",
)

# lawvm-regex: Finlex renders a momentti's wording with its own ordinal
# prefixed ("1. <text>"); LawVM carries that number in the label only.
_MOMENTTI_ORDINAL_PREFIX_RE = compile_classifier_regex(
    r"^\s*(\d+)\s*a?\.\s+",
    re.IGNORECASE,
    classifier_id="finland.ctsf_fi_rules.momentti_ordinal_prefix",
)

# lawvm-regex: a flat Finlex digit-item ("N) <text>"); LawVM renests these into
# item children carrying the number in the label only.
_DIGIT_ITEM_PREFIX_RE = compile_classifier_regex(
    r"^\s*(\d+[a-zäöå]?)\)\s+",
    re.IGNORECASE,
    classifier_id="finland.ctsf_fi_rules.digit_item_prefix",
)


def fi_former_wording_elision(text: str, label: str) -> CTSFWordingElision | None:
    """Cut a Finlex former-wording banner from the marker to end of wording."""
    remaining = _FORMER_WORDING_MARKER_RE.sub("", text)
    if remaining == text:
        return None
    return CTSFWordingElision(rule_id=FORMER_WORDING_RULE_ID, remaining=remaining)


def fi_label_redundant_ordinal_elision(
    text: str, label: str
) -> CTSFWordingElision | None:
    """Cut a leading "N. " or "N) " prefix only when ``N`` equals ``label``.

    The label is addressed separately by the amendment grammar, so a leading
    number equal to it is presentation.  A leading number that differs from the
    label (a date, a cross-reference) is kept.  The momentti ordinal is tried
    first and at most one prefix is cut.
    """
    if not label:
        return None
    for pattern, rule_id in (
        (_MOMENTTI_ORDINAL_PREFIX_RE, MOMENTTI_ORDINAL_RULE_ID),
        (_DIGIT_ITEM_PREFIX_RE, DIGIT_ITEM_RENESTING_RULE_ID),
    ):
        m = pattern.match(text)
        if m and m.group(1).lower() == label.lower():
            return CTSFWordingElision(rule_id=rule_id, remaining=text[m.end():])
    return None


FI_CTSF_WORDING_ELISIONS: tuple[CTSFWordingElider, ...] = (
    fi_former_wording_elision,
    fi_label_redundant_ordinal_elision,
)


__all__ = [
    "DIGIT_ITEM_RENESTING_RULE_ID",
    "FI_CTSF_WORDING_ELISIONS",
    "FORMER_WORDING_RULE_ID",
    "MOMENTTI_ORDINAL_RULE_ID",
    "fi_former_wording_elision",
    "fi_label_redundant_ordinal_elision",
]
