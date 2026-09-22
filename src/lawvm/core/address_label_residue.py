"""Report structural labels that still carry source decoration.

A canonical ``LegalAddress`` step is a kind plus the legal label. The
source spelling (``PART 2``, ``CHAPTER 2``, ``SCHEDULE 1``, or a locator
such as ``b1/k21/a15``) is provenance, not the label. This module only
reports that residue. It does not strip it, and it does not interpret
jurisdiction-local editorial prose.
"""

import re
from dataclasses import dataclass

from lawvm.core.ir import IRNode
from lawvm.core.timeline_addresses import _iter_statute_nodes_with_address

KIND_WORD_RESIDUE = "kind_word_residue"
PATH_SHAPED_LABEL = "path_shaped_label"


def _kind_word(kind: str) -> re.Pattern[str]:
    return re.compile(rf"^{re.escape(kind.casefold())}\b", re.IGNORECASE)


_KIND_WORD: dict[str, re.Pattern[str]] = {}


def kind_word_residue(kind: str, label: str) -> bool:
    """Return whether ``label`` still begins with its own kind name.

    ``part`` / ``PART 2`` matches. ``part`` / ``2`` does not. ``part`` /
    ``partition`` does not. Matching is the kind of this step only, so a
    section labelled ``part`` is not this failure.
    """

    pattern = _KIND_WORD.get(kind)
    if pattern is None:
        pattern = _kind_word(kind)
        _KIND_WORD[kind] = pattern
    return pattern.match(label) is not None


def path_shaped_label(label: str) -> bool:
    """Return whether a label contains another structural path."""

    return "/" in label


def structural_label_residue(kind: str, label: str) -> tuple[str, ...]:
    """Return residue codes for one canonical step. Empty means no residue."""

    codes: list[str] = []
    if kind_word_residue(kind, label):
        codes.append(KIND_WORD_RESIDUE)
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
