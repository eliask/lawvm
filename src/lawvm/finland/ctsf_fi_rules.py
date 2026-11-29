"""Finnish CTSF wording-elision rules (§2.3 core/frontend firewall).

``core/ctsf.to_ctsf`` used to strip three Finlex presentation conventions from
every wording facet: the "Aiempi sanamuoto kuuluu:" former-wording banner, a
momentti's own "N." ordinal, and a flat digit-item's own "N)" prefix.  Those are
facts about the Finnish language and the Finlex consolidation renderer, so the
Finland supplies the ordered wording elisions and printed-ordinal reader in
:data:`FI_CTSF_WORDING_ELISIONS` at its CTSF call sites.

The rule ids are unchanged, so FI elision witnesses and the spec-ledger lens
rows keep their names.  Their admission control pairs live in
``lawvm.finland.ctsf_fi_admission_rules``, evaluated under these elisions.
"""

import re
from dataclasses import dataclass, field

from lawvm.core.ctsf import CTSFWordingElision, CTSFWordingProfile
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_event_account import SemanticEventAccount

FORMER_WORDING_RULE_ID = "ctsf.text.aiempi_sanamuoto_elision"
MOMENTTI_ORDINAL_RULE_ID = "ctsf.text.momentti_ordinal_elision"
DIGIT_ITEM_RENESTING_RULE_ID = "ctsf.structure.digit_item_renesting_elision"

# Finlex former-wording banner; the block from the marker onward is
# the superseded prior wording a 1-D consolidation shows.  No amendment
# addresses it (§1.1); the rule cuts from the marker to end of the wording.
_FORMER_WORDING_MARKER_RE = compile_classifier_regex(
    r"\s*Aiempi sanamuoto kuuluu:.*$",
    re.IGNORECASE | re.DOTALL,
    classifier_id="finland.ctsf_fi_rules.former_wording_marker",
)

# Finlex renders a momentti's wording with its own ordinal
# prefixed ("1. <text>"); LawVM carries that number in the label only.
_MOMENTTI_ORDINAL_PREFIX_RE = compile_classifier_regex(
    r"^\s*(\d+)\s*a?\.\s+",
    re.IGNORECASE,
    classifier_id="finland.ctsf_fi_rules.momentti_ordinal_prefix",
)
_SEMANTIC_ORDINAL_PREFIX_RE = compile_classifier_regex(
    r"^\s*([0-9]+[a-zäöå]?)\.\s+",
    re.IGNORECASE,
    classifier_id="finland.ctsf_fi_rules.semantic_ordinal_prefix",
)

# A flat Finlex digit-item ("N) <text>"); LawVM renests these into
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


def fi_printed_ordinal_wording(text: str, label: str, match_basis: str = "") -> str:
    """Read the printed dot ordinal on a Finlex unit or an aligned list entry."""
    if match_basis == "alignment":
        ordinal, space, remainder = text.partition(" ")
        if space and ordinal.endswith((".", ")")) and all(part.isdecimal() for part in ordinal[:-1].split(".")):
            return remainder
        return text
    match = _SEMANTIC_ORDINAL_PREFIX_RE.match(text)
    if match is not None and (
        match[1].casefold() == label.casefold()
        or match_basis in {"content_anchor", "sequence_alignment"}
    ):
        return text[match.end():]
    return text


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlexSemanticEventAccount(SemanticEventAccount):
    """Preserve the historical normalized event witnesses on the Finlex comparison route."""

    rule_id: str = field(init=False, default="core.semantic_event_account.ctsf.v1")
    _ordinal_reader = staticmethod(fi_printed_ordinal_wording)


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
    match = _MOMENTTI_ORDINAL_PREFIX_RE.match(text)
    if match and match[1].lower() == label.lower():
        return CTSFWordingElision(rule_id=MOMENTTI_ORDINAL_RULE_ID, remaining=text[match.end():])
    match = _DIGIT_ITEM_PREFIX_RE.match(text)
    if match and match[1].casefold() == label.casefold():
        return CTSFWordingElision(rule_id=DIGIT_ITEM_RENESTING_RULE_ID, remaining=text[match.end():])
    return None


FI_CTSF_WORDING_ELISIONS = CTSFWordingProfile(
    elisions=(fi_former_wording_elision, fi_label_redundant_ordinal_elision),
    ordinal_reader=fi_printed_ordinal_wording,
)


__all__ = [
    "DIGIT_ITEM_RENESTING_RULE_ID",
    "FI_CTSF_WORDING_ELISIONS",
    "FORMER_WORDING_RULE_ID",
    "MOMENTTI_ORDINAL_RULE_ID",
    "fi_former_wording_elision",
    "fi_label_redundant_ordinal_elision",
]
