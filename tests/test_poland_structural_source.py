from __future__ import annotations

import json

import pytest

from lawvm.core.semantic_types import IRNodeKind
from lawvm.poland.structural_source import (
    PLStructureParseError,
    build_poland_structural_ir,
    parse_poland_structure_bytes,
)


_STRUCTURE = [
    {
        "id": "part_1",
        "type": "part",
        "title": "Treść rozporządzenia",
        "children": [
            {
                "id": "para_1",
                "type": "para",
                "name": "1",
                "title": "§ 1.",
                "children": [
                    {"id": "para_1-pint_1", "type": "pint", "name": "1", "title": "1)"},
                    {"id": "para_1-pint_2", "type": "pint", "name": "2", "title": "2)"},
                ],
            }
        ],
    }
]


def test_poland_structure_parser_builds_intrinsic_ir_and_html_witness() -> None:
    structure = json.dumps(_STRUCTURE, ensure_ascii=False).encode("utf-8")
    html = "<html lang='pl'><body><div id='para_1'><span>§ 1. Text</span></div></body></html>".encode()

    document = parse_poland_structure_bytes(
        structure,
        publication_id="DU/2020/1280",
        structure_locator="pl://struct/DU/2020/1280",
        html_bytes=html,
    )
    result = build_poland_structural_ir(document)

    assert result.root.kind is IRNodeKind.BODY
    assert result.root.children[0].kind is IRNodeKind.PART
    section = result.root.children[0].children[0]
    assert section.kind is IRNodeKind.SECTION
    assert section.label == "1"
    assert section.text == "§ 1. Text"
    assert section.children[0].kind is IRNodeKind.ITEM
    assert result.root.attrs["lawvm_poland_replay_authorized"] is False


def test_poland_structure_unknown_type_is_retained_as_finding_and_block() -> None:
    structure = json.dumps([{"id": "mystery_1", "type": "mystery", "children": []}]).encode()
    document = parse_poland_structure_bytes(
        structure,
        publication_id="DU/2020/1280",
        structure_locator="pl://struct/DU/2020/1280",
    )
    result = build_poland_structural_ir(document)

    assert result.root.children[0].kind is IRNodeKind.BLOCK
    assert any(f.rule_id == "POLAND.STRUCT.UNKNOWN_TYPE" for f in result.findings)


def test_poland_structure_duplicate_ids_fail_loud() -> None:
    structure = json.dumps([
        {"id": "same", "type": "para", "children": []},
        {"id": "same", "type": "para", "children": []},
    ]).encode()

    with pytest.raises(PLStructureParseError, match="POLAND.STRUCT.DUPLICATE_ELEMENT_ID"):
        parse_poland_structure_bytes(
            structure,
            publication_id="DU/2020/1280",
            structure_locator="pl://struct/DU/2020/1280",
        )
