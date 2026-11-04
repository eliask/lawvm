import pytest
from typing import Any, cast

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.ir_helpers import kind_for_tag, is_zombie, kind_str
from lawvm.core.ir_helpers import (
    IR_JSON_MAPPING_RULE_ID,
    IR_RESTRICTION_DATE_SHAPE_RULE_ID,
    ir_statute_from_dict,
    irnode_content_hash,
    irnode_from_dict,
    irnode_to_text,
    materialize_ir_statute_as_of,
    materialize_irnode_as_of,
    structural_subtree_hash,
    structural_subtree_hash_cache_scope,
)
from lawvm.core.semantic_types import IRNodeKind

def test_kind_for_tag_returns_known_enum_members() -> None:
    assert kind_for_tag("section") is IRNodeKind.SECTION
    assert kind_for_tag("body") is IRNodeKind.BODY
    assert kind_for_tag("not-a-tag") is None


def test_kind_str_accepts_enum_and_plain_strings() -> None:
    assert kind_str(IRNodeKind.SECTION) == "section"
    assert kind_str("section") == "section"


def test_irnode_to_text_flattens_text_and_children() -> None:
    node = IRNode(
        kind=IRNodeKind.SECTION,
        text="Parent",
        children=(
            IRNode(kind=IRNodeKind.CONTENT, text="first"),
            IRNode(kind=IRNodeKind.CONTENT, text="second"),
        ),
    )

    assert irnode_to_text(node) == "Parent first second"


def test_irnode_to_text_leaf_returns_its_text_without_children() -> None:
    assert irnode_to_text(IRNode(kind=IRNodeKind.CONTENT, text="leaf")) == "leaf"
    assert irnode_to_text(IRNode(kind=IRNodeKind.CONTENT)) == ""


def test_irnode_content_hash_matches_text_and_is_tombstone_safe() -> None:
    node = IRNode(kind=IRNodeKind.SECTION, text="A section")
    assert irnode_content_hash(node) == irnode_content_hash(node)
    assert len(irnode_content_hash(node)) == 64
    assert irnode_content_hash(None) == ""


def test_structural_hash_cache_scope_preserves_canonical_digest() -> None:
    node = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="body"),),
    )
    uncached = structural_subtree_hash(node)
    with structural_subtree_hash_cache_scope(max_entries=2):
        assert structural_subtree_hash(node) == uncached
        assert structural_subtree_hash(node) == uncached
    # The scope is replay-local; leaving it must not alter the canonical value.
    assert structural_subtree_hash(node) == uncached


def test_irnode_from_dict_rejects_unknown_kind_strings() -> None:
    with pytest.raises(ValueError, match="not-a-tag"):
        irnode_from_dict({"kind": "not-a-tag"})


def test_irnode_from_dict_requires_kind() -> None:
    with pytest.raises(ValueError, match="missing required field 'kind'"):
        irnode_from_dict({})


@pytest.mark.parametrize("payload", [[], "not-an-object", None])
def test_irnode_from_dict_rejects_non_mapping_roots(payload: object) -> None:
    with pytest.raises(TypeError, match="IRNode payload must be a mapping") as exc_info:
        irnode_from_dict(cast(Any, payload))
    assert IR_JSON_MAPPING_RULE_ID in str(exc_info.value)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("label", 7, "field 'label' must be a string or null"),
        ("text", 7, "field 'text' must be a string"),
        ("attrs", [], "field 'attrs' must be a mapping"),
        ("children", {}, "field 'children' must be a sequence"),
    ],
)
def test_irnode_from_dict_rejects_wrong_field_shapes(
    field: str, value: object, message: str
) -> None:
    with pytest.raises(TypeError, match=message):
        irnode_from_dict({"kind": "body", field: value})


def test_irnode_from_dict_rejects_non_string_attribute_keys() -> None:
    with pytest.raises(TypeError, match="field 'attrs' must be a mapping with string keys") as exc_info:
        irnode_from_dict({"kind": "body", "attrs": {1: "not-a-json-key"}})
    assert IR_JSON_MAPPING_RULE_ID in str(exc_info.value)


def test_irnode_from_dict_rejects_artifact_envelopes() -> None:
    with pytest.raises(ValueError, match="unpack the artifact envelope first"):
        irnode_from_dict(
            {
                "schema": "lawvm.ir",
                "producer": "test",
                "version": "1",
                "payload": {},
                "status": {"kind": "complete"},
            }
        )


def test_ir_statute_from_dict_rejects_artifact_envelopes() -> None:
    with pytest.raises(ValueError, match="unpack the artifact envelope first"):
        ir_statute_from_dict(
            {
                "schema": "lawvm.ir",
                "producer": "test",
                "version": "1",
                "payload": {},
                "status": {"kind": "complete"},
            }
        )


@pytest.mark.parametrize("missing", ["statute_id", "title", "body"])
def test_ir_statute_from_dict_rejects_missing_required_fields(missing: str) -> None:
    payload: dict[str, object] = {
        "statute_id": "1/2000",
        "title": "Test statute",
        "body": {"kind": "body"},
    }
    del payload[missing]

    with pytest.raises(ValueError, match=f"missing required field '{missing}'"):
        ir_statute_from_dict(payload)


def test_ir_statute_from_dict_rejects_wrong_identity_types() -> None:
    with pytest.raises(TypeError, match="field 'statute_id' must be a string"):
        ir_statute_from_dict(
            {"statute_id": 2000, "title": "Test statute", "body": {"kind": "body"}}
        )
    with pytest.raises(TypeError, match="field 'body' must be a mapping"):
        ir_statute_from_dict(
            {"statute_id": "1/2000", "title": "Test statute", "body": None}
        )


def test_ir_statute_from_dict_rejects_wrong_nested_shapes() -> None:
    base = {"statute_id": "1/2000", "title": "Test statute", "body": {"kind": "body"}}
    with pytest.raises(TypeError, match="field 'supplements' must be a sequence"):
        ir_statute_from_dict({**base, "supplements": {}})
    with pytest.raises(TypeError, match="field 'metadata' must be a mapping"):
        ir_statute_from_dict({**base, "metadata": []})
    with pytest.raises(TypeError, match=r"supplements\[0\].*must be a mapping"):
        ir_statute_from_dict({**base, "supplements": ["not-a-node"]})


@pytest.mark.parametrize("payload", [[], "not-an-object", None])
def test_ir_statute_from_dict_rejects_non_mapping_roots(payload: object) -> None:
    with pytest.raises(TypeError, match="IRStatute payload must be a mapping") as exc_info:
        ir_statute_from_dict(cast(Any, payload))
    assert IR_JSON_MAPPING_RULE_ID in str(exc_info.value)


def test_ir_statute_from_dict_rejects_non_string_metadata_keys() -> None:
    with pytest.raises(
        TypeError,
        match="field 'metadata' must be a mapping with string keys",
    ) as exc_info:
        ir_statute_from_dict(
            {
                "statute_id": "1/2000",
                "title": "Test statute",
                "body": {"kind": "body"},
                "metadata": {1: "not-a-json-key"},
            }
        )
    assert IR_JSON_MAPPING_RULE_ID in str(exc_info.value)


def test_is_zombie_matches_irnode_method_semantics() -> None:
    node = IRNode(kind=IRNodeKind.SECTION, text="....")
    child = IRNode(kind=IRNodeKind.CONTENT, text="live")
    parent = IRNode(kind=IRNodeKind.SECTION, children=(node, child))

    assert is_zombie(node)
    assert not is_zombie(child)
    assert not is_zombie(parent)


def test_core_restriction_materializer_filters_nested_nodes_and_supplements() -> None:
    old = IRNode(
        kind=IRNodeKind.SECTION,
        label="old",
        attrs={"RestrictEndDate": "2026-04-15"},
    )
    current = IRNode(
        kind=IRNodeKind.SECTION,
        label="current",
        attrs={"RestrictStartDate": "2026-04-15"},
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                label="expired-child",
                attrs={"RestrictEndDate": "2026-04-15"},
                text="expired",
            ),
            IRNode(kind=IRNodeKind.CONTENT, label="live-child", text="live"),
        ),
    )
    statute = IRStatute(
        statute_id="test/1",
        title="Test",
        body=IRNode(kind=IRNodeKind.BODY, children=(old, current)),
        supplements=(
            IRNode(
                kind=IRNodeKind.APPENDIX,
                label="annex",
                attrs={"RestrictStartDate": "2026-04-15"},
            ),
        ),
    )

    pre = materialize_ir_statute_as_of(statute, "2026-04-14")
    post = materialize_ir_statute_as_of(statute, "2026-04-15")

    assert [node.label for node in pre.body.children] == ["old"]
    assert [node.label for node in post.body.children] == ["current"]
    assert [node.label for node in post.body.children[0].children] == ["live-child"]
    assert pre.supplements == ()
    assert [node.label for node in post.supplements] == ["annex"]
    assert pre.metadata["materialized_as_of"] == "2026-04-14"
    assert statute.body.children[1].children[0].label == "expired-child"


def test_core_restriction_materializer_rejects_untyped_dates() -> None:
    malformed = IRNode(
        kind=IRNodeKind.SECTION,
        attrs={"RestrictStartDate": 20260415},
    )
    with pytest.raises(TypeError, match="RestrictStartDate.*string") as exc_info:
        materialize_irnode_as_of(malformed, "2026-04-15")
    assert IR_RESTRICTION_DATE_SHAPE_RULE_ID in str(exc_info.value)

    with pytest.raises(TypeError, match="as_of.*string") as exc_info:
        materialize_irnode_as_of(IRNode(kind=IRNodeKind.SECTION), cast(Any, 20260415))
    assert IR_RESTRICTION_DATE_SHAPE_RULE_ID in str(exc_info.value)


def test_core_restriction_materializer_rejects_malformed_dates_and_reversed_bounds() -> None:
    for malformed in ("not-a-date", "2026-2-1", "2026-02-30"):
        node = IRNode(
            kind=IRNodeKind.SECTION,
            attrs={"RestrictStartDate": malformed},
        )
        with pytest.raises(ValueError, match="YYYY-MM-DD|real calendar date") as exc_info:
            materialize_irnode_as_of(node, "2026-04-15")
        assert "core.ir.restriction_date.value" in str(exc_info.value)

    with pytest.raises(ValueError, match="YYYY-MM-DD|real calendar date") as exc_info:
        materialize_irnode_as_of(IRNode(kind=IRNodeKind.SECTION), "2026-02-30")
    assert "core.ir.restriction_date.value" in str(exc_info.value)

    reversed_bounds = IRNode(
        kind=IRNodeKind.SECTION,
        attrs={
            "RestrictStartDate": "2027-01-01",
            "RestrictEndDate": "2026-12-31",
        },
    )
    with pytest.raises(ValueError, match="precedes RestrictStartDate") as exc_info:
        materialize_irnode_as_of(reversed_bounds, "2026-06-01")
    assert "core.ir.restriction_date.range" in str(exc_info.value)


@pytest.mark.parametrize("value", [False, 0, 0.0, [], {}, True, 1])
def test_irnode_from_dict_does_not_normalize_non_string_text_to_empty(value) -> None:
    from lawvm.core.ir_helpers import IR_JSON_TEXT_RULE_ID

    with pytest.raises(TypeError, match="field 'text' must be a string") as exc:
        irnode_from_dict({"kind": "content", "text": value})
    assert IR_JSON_TEXT_RULE_ID in str(exc.value)


@pytest.mark.parametrize("payload", [{"kind": "content"}, {"kind": "content", "text": None}, {"kind": "content", "text": ""}])
def test_irnode_from_dict_preserves_historical_empty_text_equivalence(payload) -> None:
    assert irnode_from_dict(payload).text == ""
    assert structural_subtree_hash(irnode_from_dict(payload)) == structural_subtree_hash(IRNode(kind=IRNodeKind.CONTENT))
