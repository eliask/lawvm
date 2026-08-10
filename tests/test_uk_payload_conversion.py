from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.payload_conversion import (
    UK_PAYLOAD_MAPPING_RULE_ID,
    _to_mutable_node,
)


def test_uk_payload_conversion_preserves_kind_aliases() -> None:
    node = _to_mutable_node(
        {
            "kind": "point",
            "label": "1",
            "text": "Point text",
            "children": [],
        }
    )

    assert node.kind is IRNodeKind.ITEM
    assert node.label == "1"
    assert node.text == "Point text"


def test_uk_payload_conversion_keeps_irnode_identity() -> None:
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="Existing")

    assert _to_mutable_node(node) is node


@pytest.mark.parametrize("payload", [[], "not-an-object", None])
def test_uk_payload_conversion_rejects_non_mapping_roots(payload: object) -> None:
    with pytest.raises(TypeError, match="UK IRNode payload must be a string-key mapping") as exc_info:
        _to_mutable_node(cast(Any, payload))
    assert UK_PAYLOAD_MAPPING_RULE_ID in str(exc_info.value)


def test_uk_payload_conversion_rejects_missing_kind() -> None:
    with pytest.raises(ValueError, match="missing required field 'kind'") as exc_info:
        _to_mutable_node({"text": "kindless"})
    assert UK_PAYLOAD_MAPPING_RULE_ID in str(exc_info.value)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("label", 7, "field 'label' must be a string or null"),
        ("text", 7, "field 'text' must be a string"),
        ("attrs", [], "field 'attrs' must be a mapping"),
        ("children", {}, "field 'children' must be a sequence"),
    ],
)
def test_uk_payload_conversion_rejects_scalar_field_shapes(
    field: str, value: object, message: str
) -> None:
    with pytest.raises(TypeError, match=message):
        _to_mutable_node({"kind": "section", field: value})


def test_uk_payload_conversion_rejects_malformed_child() -> None:
    with pytest.raises(TypeError, match="children"):
        _to_mutable_node(
            {
                "kind": "section",
                "children": ["not-a-node"],
            }
        )
