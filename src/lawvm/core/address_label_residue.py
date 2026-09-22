"""Report structural labels that are not legal identifiers.

A canonical label is a number, a number with a short letter suffix, a
short code such as ``b1`` or ``k21``, a short item mark, or a Roman
numeral. A trailing dot (``1.``) is still that number. ``PART 2``, ``CHAPTER 2``,
``SCHEDULE 1``, and editorial prose fail because they are words, not
because a particular word is banned. A long Roman numeral such as
``XXXVIII`` remains an identifier. A slash means the label is another
path. This module only reports that residue. It does not strip it.
"""

import re
from dataclasses import dataclass

from lawvm.core.ir import IRNode
from lawvm.core.timeline_addresses import _iter_statute_nodes_with_address

NOT_STRUCTURAL_IDENTIFIER = "not_structural_identifier"
PATH_SHAPED_LABEL = "path_shaped_label"

# At least one Roman character, and only a well-formed numeral. ``PART``
# and ``MIXED`` fail; ``VIII`` and ``XXXVIII`` pass.
# Patterns are matched against the casefolded label. IGNORECASE is not
# used: with it, a range meant to exclude Roman letters also matches them.
_ROMAN_NUMERAL = re.compile(
    r"^(?=[ivxlcdm])m{0,4}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$"
)
# 1, 10, 10b, 4A-1, 3-1a, 1.2, and a single trailing dot (``1.``).
# Letters are a short suffix, either after the first number (``4A-1``)
# or after the whole numeric spine (``3-1a``). A longer letter run is a word.
_NUMERIC_IDENTIFIER = re.compile(
    r"^[0-9]+[a-z]{0,3}(?:[.\-][0-9]+)*[a-z]{0,3}\.?$"
)
# Short code then a number: b1, k21, a15. ``PART2`` is four letters
# and does not match. ``PART 2`` still has a space.
_LETTER_NUMBER_CODE = re.compile(r"^[a-z]{1,3}[0-9]+[a-z]{0,3}$")
# Item marks: a, b, aa, bis. Four letters is a word unless the Roman
# grammar above already accepted it.
_SHORT_ITEM_MARK = re.compile(r"^[a-z]{1,3}$")
# Korean paragraph marks and similar single circled numbers are identifiers,
# not words. A run of them, or Hangul around them, is not.
_CIRCLED_NUMBER = re.compile(r"^[①-⑳]$")
# One short non-Roman prefix plus a Roman numeral: aIII, aVIII.
# The prefix cannot be a Roman letter, or ``XXXX`` splits into X + XXX.
# Prefix letters are the alphabet minus the Roman digits. A range such
# as p-z would still include x.
_SHORT_PLUS_ROMAN = re.compile(
    r"^[abefghjknopqrstuwyz]{1,3}(?=[ivxlcdm])m{0,4}(?:cm|cd|d?c{0,3})"
    r"(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$"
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
    """Return whether a label contains another structural path."""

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


@dataclass(frozen=True, slots=True)
class AddressLabelResidue:
    """One canonical address step whose label is still a source spelling."""

    code: str
    kind: str
    label: str
    path: tuple[tuple[str, str], ...]

    def detail(self) -> str:
        rendered = "/".join(f"{kind}:{label}" for kind, label in self.path)
        return (
            f"{self.code}: canonical label still carries source decoration; "
            f"path={rendered}; label={self.label[:400]}"
        )


def address_label_residues(
    tree: IRNode,
    *,
    preserve_compartment_roots: bool = True,
) -> tuple[AddressLabelResidue, ...]:
    """Report residue on addresses from the canonical timeline-address owner.

    One finding per direct node, not once per descendant path. ``label is
    None`` carriers are not addresses and are not reported.
    """

    findings: list[AddressLabelResidue] = []
    for address, node in _iter_statute_nodes_with_address(
        _statute_of(tree),
        preserve_compartment_roots=preserve_compartment_roots,
    ):
        if node.label is None or not address.path:
            continue
        kind, label = address.path[-1]
        for code in structural_label_residue(kind, label):
            findings.append(
                AddressLabelResidue(
                    code=code,
                    kind=kind,
                    label=label,
                    path=address.path,
                )
            )
    return tuple(findings)


def _statute_of(tree: IRNode):
    from lawvm.core.ir import IRStatute

    return IRStatute(statute_id="residue", title="", body=tree)
