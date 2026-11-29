"""Sweden later-chain reverse: removing a renumber placeholder is a named finding.

When a later act renumbered a section, the consolidated text keeps a
``Har betecknats … genom förordning (later act)`` tombstone at the old label.
Reversing that renumber removes the tombstone so the moved section can return.
The removal records the removed text and is refused under strict.
"""

from dataclasses import dataclass
import json

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.sweden.fetch import _reverse_patch_se_available_later_chain, se_official_act_locator


@dataclass
class _MemArchive:
    stored: dict[str, bytes]

    def store(self, locator: str, data: bytes, *, storage_class: str | None = None) -> str:
        self.stored[locator] = data
        return "mem"

    def get(self, locator: str) -> bytes | None:
        return self.stored.get(locator)

    def has(self, locator: str, *, max_age_hours: float = float("inf")) -> bool:
        return locator in self.stored


def _section(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        children=(IRNode(kind=IRNodeKind.SUBSECTION, text=text),),
    )


def _statute(*sections: IRNode) -> IRStatute:
    return IRStatute(
        statute_id="se/2015:284",
        title="Base",
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(sections)),
    )


def _sections(statute: IRStatute) -> list[tuple[str, str]]:
    return [
        (child.label or "", " ".join(grandchild.text or "" for grandchild in child.children))
        for child in statute.body.children
        if child.kind is IRNodeKind.SECTION
    ]


def _archive_with_later_renumber(later_sfs_id: str) -> _MemArchive:
    return _MemArchive(
        stored={
            se_official_act_locator(later_sfs_id): json.dumps({
                "sfs_id": later_sfs_id,
                "is_amending_act": True,
                "amended_act_sfs_id": "2015:284",
                "enacting_clause": "Regeringen föreskriver att nuvarande 16 § ska betecknas 17 §.",
            }).encode()
        }
    )


def _removal_findings(statute: IRStatute) -> list[dict]:
    return [
        row
        for row in statute.metadata.get("later_chain_reverse_adjudications", [])
        if row["kind"] == "se_later_chain_renumber_placeholder_removed"
    ]


def test_placeholder_named_by_the_later_act_is_removed_with_a_finding() -> None:
    placeholder = "Har betecknats 17 § genom förordning (2020:10)."
    statute = _statute(_section("16", placeholder), _section("17", "Flyttad text."))

    patched = _reverse_patch_se_available_later_chain(
        _archive_with_later_renumber("2020:10"),
        statute,
        "2018:1381",
        [{"source_sfs_id": "2020:10"}],
    )

    assert _sections(patched) == [("16", "Flyttad text.")]
    [finding] = _removal_findings(patched)
    assert finding["blocking"] is False
    detail = finding["detail"]
    assert detail["rule_id"] == "se_later_chain_renumber_placeholder_removed"
    assert detail["strict_disposition"] == "block"
    assert detail["section_label"] == "16"
    assert detail["removed_path"] == "section:16"
    assert detail["before_text"] == placeholder
    assert detail["after_text"] == ""
    assert detail["reverse_source_sfs_id"] == "2020:10"
    assert patched.metadata.get("later_chain_reverse_blocked") is not True


def test_placeholder_naming_another_act_is_not_removed() -> None:
    placeholder = "Har betecknats 17 § genom förordning (2019:5)."
    statute = _statute(_section("16", placeholder), _section("17", "Flyttad text."))

    patched = _reverse_patch_se_available_later_chain(
        _archive_with_later_renumber("2020:10"),
        statute,
        "2018:1381",
        [{"source_sfs_id": "2020:10"}],
    )

    assert _removal_findings(patched) == []
    assert ("16", placeholder) in _sections(patched)
