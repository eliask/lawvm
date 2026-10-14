"""Observe structural labels outside a small identifier heuristic.

The heuristic recognizes numbers with short suffixes, short codes such as
``b1`` or ``k21``, short item marks, and Roman numerals. A trailing dot
(``1.``) is accepted. Labels such as ``PART 2``, ``CHAPTER 2``,
``SCHEDULE 1``, and editorial prose fall outside that pattern; this is a
source-review signal, not a conclusion about legal validity. A slash is a
path-shape signal. This module does not strip or reinterpret labels.
"""

from dataclasses import dataclass

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.timeline_addresses import (
    _iter_nodes_with_address,
    _iter_statute_nodes_with_address,
)

NOT_STRUCTURAL_IDENTIFIER = "not_structural_identifier"
PATH_SHAPED_LABEL = "path_shaped_label"

# At least one Roman character, and only a well-formed numeral. ``PART``
# and ``MIXED`` fail; ``VIII`` and ``XXXVIII`` pass.
# Patterns are matched against the casefolded label. IGNORECASE is not
# used: with it, a range meant to exclude Roman letters also matches them.
_ROMAN_NUMERAL = compile_classifier_regex(
    r"^(?=[ivxlcdm])m{0,4}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$",
    classifier_id="core.address_label_residue.roman_numeral",
)
# Numeric suffixes may appear on the first component (``4A-1``) or after
# the whole spine (``3-1a``). Separate branches keep them from combining
# without a numeric separator; one trailing dot (``1.``) is accepted.
_NUMERIC_IDENTIFIER = compile_classifier_regex(
    r"^(?:[0-9](?:[0-9]|[.\-][0-9])*[a-z]{0,3}|"
    r"[0-9]+[a-z]{0,3}[.\-][0-9](?:[0-9]|[.\-][0-9])*[a-z]{0,3})\.?$",
    classifier_id="core.address_label_residue.numeric_identifier",
)
# Short code then a number: b1, k21, a15. ``PART2`` is four letters
# and does not match. ``PART 2`` still has a space.
_LETTER_NUMBER_CODE = compile_classifier_regex(
    r"^[a-z]{1,3}[0-9]+[a-z]{0,3}$",
    classifier_id="core.address_label_residue.letter_number_code",
)
# Item marks: a, b, aa, bis. Four letters is a word unless the Roman
# grammar above already accepted it.
_SHORT_ITEM_MARK = compile_classifier_regex(
    r"^[a-z]{1,3}$",
    classifier_id="core.address_label_residue.short_item_mark",
)
# Korean paragraph marks and similar single circled numbers are identifiers,
# not words. A run of them, or Hangul around them, is not.
_CIRCLED_NUMBER = compile_classifier_regex(
    r"^[①-⑳]$",
    classifier_id="core.address_label_residue.circled_number",
)
# One short non-Roman prefix plus a Roman numeral: aIII, aVIII.
# The prefix cannot be a Roman letter, or ``XXXX`` splits into X + XXX.
# Prefix letters are the alphabet minus the Roman digits. A range such
# as p-z would still include x.
_SHORT_PLUS_ROMAN = compile_classifier_regex(
    r"^[abefghjknopqrstuwyz]{1,3}(?=[ivxlcdm])m{0,4}(?:cm|cd|d?c{0,3})"
    r"(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$",
    classifier_id="core.address_label_residue.short_plus_roman",
)


def is_structural_identifier(label: str) -> bool:
    """Return whether ``label`` is a number, short mark, or Roman numeral.

    The empty string is not this failure; missing and present-empty are
    counted separately. A kind name such as ``part`` is not consulted.
    """

    if label == "":
        return True
    folded = label.casefold()
    if (
        _NUMERIC_IDENTIFIER.fullmatch(folded) is not None
        or _LETTER_NUMBER_CODE.fullmatch(folded) is not None
        or _SHORT_ITEM_MARK.fullmatch(folded) is not None
        or _SHORT_PLUS_ROMAN.fullmatch(folded) is not None
        or _ROMAN_NUMERAL.fullmatch(folded) is not None
        or _CIRCLED_NUMBER.fullmatch(label) is not None
    ):
        return True
    return False


def path_shaped_label(label: str) -> bool:
    """Return whether a label contains a slash path-shape signal."""

    return "/" in label


def structural_label_residue(kind: str, label: str) -> tuple[str, ...]:
    """Return residue codes for one canonical step. Empty means no residue.

    ``kind`` is retained so callers can keep the step's kind in the
    finding. The identifier grammar does not depend on it.
    """

    del kind
    codes: list[str] = []
    if not is_structural_identifier(label):
        codes.append(NOT_STRUCTURAL_IDENTIFIER)
    if path_shaped_label(label):
        codes.append(PATH_SHAPED_LABEL)
    return tuple(codes)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressLabelResidue:
    """One observed label form retained at its complete canonical address."""

    code: str
    address: LegalAddress

    def detail(self) -> str:
        return (
            f"{self.code}: observed label form matches a source-review heuristic; "
            "this does not establish legal invalidity or confirmed editorial "
            f"decoration; address={self.address!r}; "
            f"label={self.address.leaf_label()[:400]}"
        )


def address_label_residues(
    subject: IRStatute | IRNode,
) -> tuple[AddressLabelResidue, ...]:
    """Report heuristic label observations on canonical timeline addresses.

    An ``IRStatute`` scan includes its body and supplements, preserving each
    compartment root. Passing an ``IRNode`` is a body-tree-only convenience for
    existing callers; it does not synthesize a statute subject or scan
    supplements. One observation is emitted per direct labelled node, not once
    per descendant path. ``label is None`` carriers are not addresses.
    """

    findings: list[AddressLabelResidue] = []
    if isinstance(subject, IRStatute):
        addressed_nodes = _iter_statute_nodes_with_address(
            subject,
            preserve_compartment_roots=True,
        )
    else:
        addressed_nodes = _iter_nodes_with_address(subject)

    for address, node in addressed_nodes:
        if node.label is None or not address.path:
            continue
        kind, label = address.path[-1]
        for code in structural_label_residue(kind, label):
            findings.append(
                AddressLabelResidue(
                    code=code,
                    address=address,
                )
            )
    return tuple(findings)
