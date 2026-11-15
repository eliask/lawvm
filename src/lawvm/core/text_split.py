"""Core execution of typed source-proven structural text splits.

The helper is intentionally small and deterministic.  A frontend owns the
recognizer that mints :class:`~lawvm.core.ir.TextSplitSpec`; this module only
checks the exact preimage and constructs a copy-on-write IR subtree.  It never
interprets raw amendment prose.
"""

from dataclasses import dataclass
from collections.abc import Mapping

from lawvm.core.ir import IRNode, IRNodeKind, TextSelector, TextSplitSpec
from lawvm.substrate.canonical_json import JsonValue

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TextSplitResult:
    """Total result of applying one typed split program to one IR node."""

    node: IRNode | None
    reason_code: str
    detail: str = ""

    @property
    def applied(self) -> bool:
        return self.node is not None


def _occurrences(text: str, needle: str, start: int = 0) -> tuple[int, ...]:
    if not needle:
        return ()
    found: list[int] = []
    cursor = max(0, start)
    while True:
        index = text.find(needle, cursor)
        if index < 0:
            return tuple(found)
        found.append(index)
        cursor = index + len(needle)


def _selector_position(
    text: str,
    selector: TextSelector,
    *,
    start: int,
    require_unique_default: bool,
) -> tuple[int, int, str] | None:
    """Resolve one selector inside the still-unconsumed source text."""

    positions = _occurrences(text, selector.match_text, start)
    if not positions:
        return None
    if (
        require_unique_default
        and selector.occurrence == 0
        and selector.occurrence_mode == "Auto"
        and len(positions) != 1
    ):
        return None
    if selector.occurrence_mode == "Last" or selector.occurrence == -1:
        selected_index = len(positions) - 1
    elif selector.occurrence_mode == "First":
        selected_index = 0
    else:
        selected_index = selector.occurrence
    if selected_index < 0 or selected_index >= len(positions):
        return None
    begin = positions[selected_index]
    return begin, begin + len(selector.match_text), selector.match_text


def apply_text_split(
    node: IRNode,
    spec: TextSplitSpec,
    *,
    destination_kind: IRNodeKind,
    destination_label: str,
    destination_attrs: Mapping[str, JsonValue] | None = None,
) -> TextSplitResult:
    """Apply ``spec`` to ``node`` and return a rebuilt parent subtree.

    The source node may carry heading/number facet children; any other existing
    child would make ownership ambiguous and is rejected.  The destination
    container and its children are created only after every anchor and span has
    been proved, so a failed preimage cannot partially mutate legal state.
    """

    if not isinstance(node, IRNode):
        raise TypeError("apply_text_split.node must be an IRNode")
    if not isinstance(spec, TextSplitSpec):
        raise TypeError("apply_text_split.spec must be a TextSplitSpec")
    if not isinstance(destination_kind, IRNodeKind):
        raise TypeError("apply_text_split.destination_kind must be an IRNodeKind")
    if type(destination_label) is not str or not destination_label.strip():
        raise ValueError("apply_text_split.destination_label must be non-empty")
    if destination_label != destination_label.strip():
        raise ValueError("apply_text_split.destination_label must be canonical")

    non_facets = tuple(
        child
        for child in node.children
        if child.kind not in (IRNodeKind.HEADING, IRNodeKind.NUM)
    )
    if non_facets:
        return TextSplitResult(
            node=None,
            reason_code="existing_non_facet_children",
            detail="source node already owns non-facet children",
        )
    source_text = node.text or ""
    if not source_text:
        return TextSplitResult(
            node=None,
            reason_code="source_text_empty",
            detail="source node has no text to split",
        )

    prefix = _selector_position(
        source_text,
        spec.prefix_selector,
        start=0,
        require_unique_default=True,
    )
    if prefix is None:
        return TextSplitResult(
            node=None,
            reason_code="prefix_preimage_missing_or_ambiguous",
            detail=(
                "prefix selector did not resolve uniquely: "
                f"{spec.prefix_selector.match_text!r}"
            ),
        )
    _prefix_begin, prefix_end, _prefix_match = prefix
    prefix_text = source_text[:prefix_end].strip()
    if not prefix_text:
        return TextSplitResult(
            node=None,
            reason_code="prefix_text_empty",
            detail="prefix selector resolved to an empty destination text",
        )

    child_texts: list[str] = []
    cursor = prefix_end
    for index, child_spec in enumerate(spec.children):
        if child_spec.end_selector is None:
            child_text = source_text[cursor:].strip()
        else:
            end = _selector_position(
                source_text,
                child_spec.end_selector,
                start=cursor,
                require_unique_default=True,
            )
            if end is None:
                return TextSplitResult(
                    node=None,
                    reason_code="child_end_preimage_missing_or_ambiguous",
                    detail=(
                        f"child {index} end selector did not resolve uniquely: "
                        f"{child_spec.end_selector.match_text!r}"
                    ),
                )
            _end_begin, end_end, _end_match = end
            if end_end <= cursor:
                return TextSplitResult(
                    node=None,
                    reason_code="child_span_not_forward",
                    detail=f"child {index} end selector does not advance the split cursor",
                )
            child_text = source_text[cursor:end_end].strip()
            cursor = end_end
        if not child_text:
            return TextSplitResult(
                node=None,
                reason_code="child_text_empty",
                detail=f"child {index} resolved to empty text",
            )
        child_texts.append(child_text)

    if cursor > len(source_text):
        return TextSplitResult(
            node=None,
            reason_code="split_cursor_out_of_bounds",
            detail="split cursor passed the source text boundary",
        )

    children = tuple(
        IRNode(kind=child_spec.kind, label=child_spec.label, text=text)
        for child_spec, text in zip(spec.children, child_texts, strict=True)
    )
    destination = IRNode(
        kind=destination_kind,
        label=destination_label,
        text=prefix_text,
        attrs=dict(destination_attrs or {}),
        children=children,
    )
    replacement = IRNode(
        kind=node.kind,
        label=node.label,
        text="",
        attrs=dict(node.attrs),
        children=(*tuple(child for child in node.children if child.kind in (IRNodeKind.HEADING, IRNodeKind.NUM)), destination),
    )
    return TextSplitResult(
        node=replacement,
        reason_code="text_split_applied",
        detail=f"split {len(children)} child provision(s)",
    )
