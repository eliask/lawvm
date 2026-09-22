"""Detect editorial corrigendum prose glued onto a structural address label.

Finlex sometimes places an ``authorialNote`` inside ``<num>``. The structural
parser concatenates that note into the label and then strips spaces, so a
section number becomes a string such as
``10bmerkittykohtaoikaistu(v.1991,...)``. That string is not a legal address.

This check only reports the leak. It does not rewrite the label, choose a
replacement number, or authorize a source patch.
"""

from dataclasses import dataclass

from lawvm.core.ir import IRNode
from lawvm.core.timeline_addresses import _iter_nodes_with_address

EDITORIAL_NUM_LABEL_CODE = "DOC.SOURCE.EDITORIAL_NUM_LABEL"

# Stems as they survive ``_norm_num`` (whitespace removed, case folded).
_EDITORIAL_NUM_STEMS: tuple[str, ...] = (
    "merkittykohtaoikaistu",
    "alkuperäinensanamuoto",
    "alkuperainensanamuoto",
)


@dataclass(frozen=True, slots=True)
class EditorialNumLabelFinding:
    """One structural label that contains corrigendum editorial prose."""

    work_id: str
    language: str
    kind: str
    label: str
    path: tuple[tuple[str, str], ...]

    @property
    def code(self) -> str:
        return EDITORIAL_NUM_LABEL_CODE

    def detail(self) -> str:
        snippet = self.label[:400]
        rendered = "/".join(f"{kind}:{label}" for kind, label in self.path)
        return (
            f"{self.code}: structural label contains corrigendum editorial prose; "
            f"path={rendered}; label={snippet}"
        )


def label_contains_editorial_num_prose(label: str) -> bool:
    """Return whether a normalized structural label contains the editorial stem."""

    folded = label.casefold().replace(" ", "")
    return any(stem in folded for stem in _EDITORIAL_NUM_STEMS)


def editorial_num_label_findings(
    work_id: str,
    language: str,
    tree: IRNode,
) -> tuple[EditorialNumLabelFinding, ...]:
    """Report address labels the canonical walker would publish with this prose.

    ``label is None`` carriers are not addresses. A bare ``10b`` or ``10a``
    does not match. The check does not repair the tree.
    """

    findings: list[EditorialNumLabelFinding] = []
    for address, _node in _iter_nodes_with_address(tree):
        if not address.path:
            continue
        kind, label = address.path[-1]
        if not label_contains_editorial_num_prose(label):
            continue
        findings.append(
            EditorialNumLabelFinding(
                work_id=work_id,
                language=language,
                kind=kind,
                label=label,
                path=address.path,
            )
        )
    return tuple(findings)
