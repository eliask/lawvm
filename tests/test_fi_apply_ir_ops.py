from __future__ import annotations

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland import apply_ir_ops
from lawvm.finland.apply_ir_ops import (
    _strip_redundant_paragraph_label_prefixes_ir,
    _strip_standalone_subsection_item_prefixes_ir,
)
from lawvm.finland.source_normalization_kinds import (
    EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR,
)


def test_strip_standalone_subsection_item_prefixes_uses_compiled_pattern(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_re_match(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("recursive hot path must use the compiled prefix regex")

    monkeypatch.setattr(apply_ir_ops.re, "match", fail_re_match)

    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.CONTENT,
                                text="1) Capitalized carried text.",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    stripped = _strip_standalone_subsection_item_prefixes_ir(body)

    subsection = stripped.children[0].children[0]
    assert subsection.children[0].text == "Capitalized carried text."


def test_strip_standalone_subsection_item_prefixes_does_not_strip_lowercase() -> None:
    node = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                text="1) lowercase carried text.",
            ),
        ),
    )

    assert _strip_standalone_subsection_item_prefixes_ir(node) is node


def test_expression_payload_subsection_marker_is_source_body_text() -> None:
    """A paired expression keeps its visible ordinal in the body payload."""

    node = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        attrs={
            "lawvm_source_positional_label": "1",
            EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR: True,
        },
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                text="1. En påhängsvagn skall kunna vända.",
            ),
        ),
    )

    preserved = _strip_standalone_subsection_item_prefixes_ir(node)

    assert preserved is node
    assert preserved.children[0].text.startswith("1. En")


def test_strip_redundant_paragraph_label_prefixes_removes_duplicate_kohta_marker() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="3",
                text="3) Kolmannen maan kansalaisen maahantulon estäminen.",
            ),
        ),
    )

    stripped = _strip_redundant_paragraph_label_prefixes_ir(body)
    paragraph = stripped.children[0]
    assert paragraph.text == "Kolmannen maan kansalaisen maahantulon estäminen."


def test_strip_redundant_paragraph_label_prefixes_keeps_distinct_marker() -> None:
    node = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="3",
        text="4) Neljännen kohdan teksti.",
    )

    assert _strip_redundant_paragraph_label_prefixes_ir(node) is node
