"""Typed ingestion of Polish ELI ``/struct`` plus corroborating HTML.

The ELI structure response owns the source tree shape for this phase.  HTML is
used only to attach a text witness to the exact structure element id.  Unknown
source types remain represented as neutral ``BLOCK`` nodes with a typed finding;
they are never silently dropped or upgraded into a legal operation.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Final, cast

from lxml import etree, html

from lawvm.core.frozen_values import freeze_mapping
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.poland.amendment_ast import PLSourceSpan
from lawvm.substrate.canonical_json import JsonValue

POLAND_STRUCT_SOURCE_SCHEMA: Final[str] = "lawvm.poland.structural_source.v1"
POLAND_STRUCT_IR_SCHEMA: Final[str] = "lawvm.poland.structural_ir.v1"
POLAND_FLATTENED_ANNEX_ATTR: Final[str] = "lawvm_poland_flattened_annex"
POLAND_HTML_AMBIGUOUS_UNIT: Final[str] = "POLAND.HTML.AMBIGUOUS_STRUCTURAL_UNIT"
_SPACE_RE = re.compile(r"\s+")


class PLStructureParseError(ValueError):
    """A structure artifact cannot be admitted without guessing."""

    def __init__(self, *, rule_id: str, path: str, reason: str, snippet: str = "") -> None:
        self.rule_id = rule_id
        self.path = path
        self.reason = reason
        self.snippet = snippet[:400]
        detail = f"{rule_id} at {path}: {reason}"
        if self.snippet:
            detail += f"; snippet={self.snippet!r}"
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class PLStructureFinding:
    source_id: str
    rule_id: str
    kind: str
    reason: str
    source_type: str
    snippet: str = ""

    def __post_init__(self) -> None:
        if not self.source_id or not self.rule_id or not self.kind or not self.reason:
            raise ValueError("PLStructureFinding identity fields are required")
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.structure_finding.v1",
            "source_id": self.source_id,
            "rule_id": self.rule_id,
            "kind": self.kind,
            "reason": self.reason,
            "source_type": self.source_type,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLSourceContext:
    """The parent's own wording on either side of its first child unit."""

    before_children: str
    after_first_child: str
    all_children_identified: bool


@dataclass(frozen=True, slots=True)
class PLStructureNode:
    """One ELI structure node with stable source-unit identity."""

    source_id: str
    element_id: str
    source_type: str
    label: str | None
    title: str
    html_text: str
    children: tuple["PLStructureNode", ...]
    raw: Mapping[str, JsonValue]
    quoted_paragraph_spans: tuple[PLSourceSpan, ...] = ()
    html_context: PLSourceContext | None = None

    def __post_init__(self) -> None:
        for name, value in (
            ("source_id", self.source_id),
            ("element_id", self.element_id),
            ("source_type", self.source_type),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"PLStructureNode.{name} is required")
        if self.label is not None and not isinstance(self.label, str):
            raise TypeError("PLStructureNode.label must be a string or None")
        object.__setattr__(self, "children", tuple(self.children))
        object.__setattr__(self, "raw", cast(Mapping[str, JsonValue], freeze_mapping(self.raw)))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.structure_node.v1",
            "source_id": self.source_id,
            "element_id": self.element_id,
            "source_type": self.source_type,
            "label": self.label,
            "title": self.title,
            "html_text": self.html_text,
            "children": [child.to_jsonable() for child in self.children],
            "raw": dict(self.raw),
        }


@dataclass(frozen=True, slots=True)
class PLStructureDocument:
    publication_id: str
    structure_locator: str
    source_digest: str
    nodes: tuple[PLStructureNode, ...]
    html_element_count: int
    findings: tuple[PLStructureFinding, ...]

    @property
    def ambiguous_html_units(self) -> tuple[PLStructureFinding, ...]:
        return tuple(row for row in self.findings if row.rule_id == POLAND_HTML_AMBIGUOUS_UNIT)

    def __post_init__(self) -> None:
        if not self.publication_id or not self.structure_locator or not self.source_digest:
            raise ValueError("PLStructureDocument source identity is required")
        object.__setattr__(self, "nodes", tuple(self.nodes))
        object.__setattr__(self, "findings", tuple(self.findings))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_STRUCT_SOURCE_SCHEMA,
            "publication_id": self.publication_id,
            "structure_locator": self.structure_locator,
            "source_digest": self.source_digest,
            "nodes": [node.to_jsonable() for node in self.nodes],
            "html_element_count": self.html_element_count,
            "findings": [finding.to_jsonable() for finding in self.findings],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLStructuralIRResult:
    publication_id: str
    source_digest: str
    root: IRNode
    findings: tuple[PLStructureFinding, ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_STRUCT_IR_SCHEMA,
            "publication_id": self.publication_id,
            "source_digest": self.source_digest,
            "root": self.root.to_jsonable_dict(),
            "findings": [finding.to_jsonable() for finding in self.findings],
            "replay_authorized": False,
        }


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    row: dict[str, object] = {}
    for key, value in pairs:
        if key in row:
            raise PLStructureParseError(
                rule_id="POLAND.STRUCT.DUPLICATE_KEY",
                path=key,
                reason="duplicate JSON object key",
                snippet=key,
            )
        row[key] = value
    return row


def _json_value(value: object, *, path: str) -> JsonValue:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        raise PLStructureParseError(
            rule_id="POLAND.STRUCT.NON_CANONICAL_VALUE",
            path=path,
            reason="floating-point values are not accepted",
            snippet=str(value),
        )
    if isinstance(value, list):
        return [_json_value(item, path=f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, Mapping):
        return {str(key): _json_value(item, path=f"{path}.{key}") for key, item in value.items()}
    raise PLStructureParseError(
        rule_id="POLAND.STRUCT.UNSUPPORTED_VALUE",
        path=path,
        reason=f"unsupported JSON value {type(value).__name__}",
        snippet=str(value),
    )


def _object(value: object, *, path: str) -> dict[str, JsonValue]:
    if not isinstance(value, Mapping):
        raise PLStructureParseError(rule_id="POLAND.STRUCT.OBJECT_REQUIRED", path=path, reason="expected object", snippet=str(value))
    converted = _json_value(value, path=path)
    if not isinstance(converted, dict):
        raise PLStructureParseError(rule_id="POLAND.STRUCT.OBJECT_REQUIRED", path=path, reason="expected object", snippet=str(value))
    return cast(dict[str, JsonValue], converted)


def _required_string(row: Mapping[str, JsonValue], key: str, *, path: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        raise PLStructureParseError(
            rule_id="POLAND.STRUCT.REQUIRED_STRING",
            path=f"{path}.{key}",
            reason="required non-empty string",
            snippet=str(value),
        )
    return value


def _optional_string(row: Mapping[str, JsonValue], key: str) -> str:
    value = row.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise PLStructureParseError(
            rule_id="POLAND.STRUCT.STRING_TYPE",
            path=key,
            reason="optional value must be a string",
            snippet=str(value),
        )
    return value


@dataclass(frozen=True, slots=True)
class _HtmlUnitText:
    text: str
    quoted_paragraph_spans: tuple[PLSourceSpan, ...] = ()
    element: etree._Element | None = None


def _element_text(element: etree._Element) -> str:
    return _SPACE_RE.sub(" ", " ".join(str(value) for value in element.itertext())).strip()


def _html_context(source: _HtmlUnitText, children: tuple[PLStructureNode, ...]) -> PLSourceContext | None:
    """Read the words owned by the parent around its identified child units."""
    if source.element is None:
        return None
    child_ids = {child.element_id for child in children}
    seen_children: set[str] = set()

    before: list[str] = []
    after: list[str] = []
    active = before

    def visit(element: etree._Element) -> None:
        nonlocal active
        element_id = element.get("id")
        if element_id is not None and element_id in child_ids:
            seen_children.add(element_id)
            active = after
            return
        if not isinstance(element.tag, str) or _has_class(element, "gloss-section"):
            return
        if element.text:
            active.append(element.text)
        for child in element:
            visit(child)
            if child.tail:
                active.append(child.tail)

    visit(source.element)
    return PLSourceContext(
        before_children=_SPACE_RE.sub(" ", " ".join(before)).strip(),
        after_first_child=_SPACE_RE.sub(" ", " ".join(after)).strip(),
        all_children_identified=seen_children == child_ids,
    )


def _has_class(element: etree._Element, name: str) -> bool:
    return name in element.get("class", "").split()


def _quoted_paragraph_spans(element: etree._Element, text: str) -> tuple[PLSourceSpan, ...]:
    """Locate two separately marked source paragraphs in the flattened unit text."""
    containers = [child for child in element if _has_class(child, "unit-inner")]
    if len(containers) != 1:
        return ()
    quotes = [child for child in containers[0] if _has_class(child, "cite-box")]
    if len(quotes) != 1:
        return ()
    quote = list(quotes[0])
    if len(quote) == 4 and _has_class(quote[3], "trailer"):
        quote.pop()
    if (
        len(quote) != 3
        or not _has_class(quote[0], "qmark-opn") or _element_text(quote[0]) != "„"
        or not _has_class(quote[1], "cite-body") or len(quote[1]) != 2
        or not _has_class(quote[2], "qmark-cls") or _element_text(quote[2]) != "”"
    ):
        return ()
    paragraphs: list[str] = []
    for member in quote[1]:
        identifier = member.get("data-id", "")
        label = identifier.removeprefix("pass_")
        wording = _element_text(member)
        if (
            not _has_class(member, "unit_pass") or label == identifier
            or not label.isascii() or not label.isdecimal()
        ):
            return ()
        # The current payload builder cannot preserve independently addressed children.
        if any(_has_class(child, "unit") for child in member.iterdescendants()):
            return ()
        if not wording.startswith((f"{label}. ", f"{label}) ")):
            return ()
        paragraphs.append(wording)
    body = " ".join(paragraphs)
    quoted = f"„ {body} ”"
    if _element_text(quote[1]) != body or text.count(quoted) != 1:
        return ()
    start = text.index(quoted) + len("„ ")
    end_first = start + len(paragraphs[0])
    return (PLSourceSpan(start, end_first), PLSourceSpan(end_first + 1, end_first + 1 + len(paragraphs[1])))


def _html_text_by_id(html_bytes: bytes | None) -> tuple[dict[str, _HtmlUnitText], tuple[PLStructureFinding, ...], int]:
    if html_bytes is None:
        return {}, (), 0
    try:
        root = html.fromstring(html_bytes.decode("utf-8"))
    except (TypeError, ValueError, OSError) as exc:
        raise PLStructureParseError(
            rule_id="POLAND.HTML.PARSE",
            path="<bytes>",
            reason=str(exc),
            snippet=html_bytes[:400].decode("utf-8", errors="replace"),
        ) from exc
    values: dict[str, _HtmlUnitText] = {}
    duplicate_excerpts: dict[str, list[str]] = {}
    elements = cast(list[etree._Element], root.xpath("//*[@id]"))
    for element in elements:
        element_id = element.get("id")
        if not element_id:
            continue
        text = _element_text(element)
        if element_id in duplicate_excerpts:
            duplicate_excerpts[element_id].append(text[:175])
            continue
        if element_id in values:
            duplicate_excerpts[element_id] = [values.pop(element_id).text[:175], text[:175]]
            continue
        values[element_id] = _HtmlUnitText(text, _quoted_paragraph_spans(element, text), element)
    findings = tuple(
        PLStructureFinding(
            source_id=element_id,
            rule_id="POLAND.HTML.DUPLICATE_ELEMENT_ID",
            kind="source_pathology",
            reason=f"{len(excerpts)} HTML elements claim id {element_id!r}",
            source_type="html",
            snippet=" | ".join(sorted(set(excerpts))[:2]),
        )
        for element_id, excerpts in duplicate_excerpts.items()
    )
    return values, findings, len(elements)


def parse_poland_structure_bytes(
    structure_bytes: bytes,
    *,
    publication_id: str,
    structure_locator: str,
    html_bytes: bytes | None = None,
) -> PLStructureDocument:
    if type(structure_bytes) is not bytes:
        raise TypeError("parse_poland_structure_bytes expects bytes")
    try:
        payload = json.loads(structure_bytes.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except PLStructureParseError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PLStructureParseError(
            rule_id="POLAND.STRUCT.JSON_DECODE",
            path="<bytes>",
            reason=str(exc),
            snippet=structure_bytes[:400].decode("utf-8", errors="replace"),
        ) from exc
    if not isinstance(payload, list):
        raise PLStructureParseError(
            rule_id="POLAND.STRUCT.ROOT_LIST_REQUIRED",
            path="<root>",
            reason="structure response must be an array",
            snippet=str(payload),
        )
    html_values, html_findings, html_count = _html_text_by_id(html_bytes)
    seen_ids: set[str] = set()

    def parse_node(value: object, *, path: str) -> PLStructureNode:
        row = _object(value, path=path)
        element_id = _required_string(row, "id", path=path)
        source_type = _required_string(row, "type", path=path)
        if element_id in seen_ids:
            raise PLStructureParseError(
                rule_id="POLAND.STRUCT.DUPLICATE_ELEMENT_ID",
                path=f"{path}.id",
                reason="structure contains duplicate element ids",
                snippet=element_id,
            )
        seen_ids.add(element_id)
        name = row.get("name")
        if name is not None and not isinstance(name, str):
            raise PLStructureParseError(
                rule_id="POLAND.STRUCT.NAME_TYPE",
                path=f"{path}.name",
                reason="name must be a string when present",
                snippet=str(name),
            )
        children_value = row.get("children", [])
        if not isinstance(children_value, list):
            raise PLStructureParseError(
                rule_id="POLAND.STRUCT.CHILDREN_LIST_REQUIRED",
                path=f"{path}.children",
                reason="children must be an array",
                snippet=str(children_value),
            )
        children = tuple(parse_node(child, path=f"{path}.children[{index}]") for index, child in enumerate(children_value))
        source_html = html_values.get(element_id)
        return PLStructureNode(
            source_id=f"{publication_id}:struct:{element_id}",
            element_id=element_id,
            source_type=source_type,
            label=name if isinstance(name, str) else None,
            title=_optional_string(row, "title"),
            html_text=source_html.text if source_html is not None else "",
            children=children,
            raw=row,
            quoted_paragraph_spans=source_html.quoted_paragraph_spans if source_html is not None else (),
            html_context=_html_context(source_html, children) if source_html is not None and children else None,
        )

    nodes = tuple(parse_node(item, path=f"$[{index}]") for index, item in enumerate(payload))
    return PLStructureDocument(
        publication_id=publication_id,
        structure_locator=structure_locator,
        source_digest="sha256:" + sha256(structure_bytes).hexdigest(),
        nodes=nodes,
        html_element_count=html_count,
        findings=tuple(
            replace(finding, rule_id=POLAND_HTML_AMBIGUOUS_UNIT)
            if finding.rule_id == "POLAND.HTML.DUPLICATE_ELEMENT_ID" and finding.source_id in seen_ids
            else finding for finding in html_findings
        ),
    )


_TYPE_TO_KIND: dict[str, IRNodeKind] = {
    "part": IRNodeKind.PART,
    "titl": IRNodeKind.HCONTAINER,
    "chpt": IRNodeKind.CHAPTER,
    "bran": IRNodeKind.DIVISION,
    "schp": IRNodeKind.SUBDIVISION,
    "arti": IRNodeKind.SECTION,
    "para": IRNodeKind.SECTION,
    "pass": IRNodeKind.SUBSECTION,
    "pint": IRNodeKind.ITEM,
    "lett": IRNodeKind.SUBPARAGRAPH,
    "slet": IRNodeKind.SUBPARAGRAPH,
}


def build_poland_structural_ir(
    document: PLStructureDocument,
    *,
    flatten_presentation_wrappers: bool = False,
) -> PLStructuralIRResult:
    """Build the Polish IR, optionally projecting ELI presentation wrappers.

    ELI commonly puts the legal body below a ``part`` node whose title is
    ``Treść ustawy``.  That node is a manifestation wrapper rather than a
    Polish address level.  The default keeps it so source inspection remains
    byte/shape-faithful.  Archive replay may explicitly request the named
    ``POLAND.STRUCT.PRESENTATION_PART_FLATTENED`` projection so an article
    address resolves from the work body; the projection is recorded as a
    finding and never happens implicitly.
    """
    findings = list(document.findings)
    annex_parts = tuple(
        node for node in document.nodes
        if node.source_type == "part" and node.title.casefold().startswith("załącznik")
    )
    sole_unnumbered_annex = (
        annex_parts[0].element_id
        if len(annex_parts) == 1 and annex_parts[0].title.casefold().partition(" - ")[0] == "załącznik"
        else ""
    )

    def build(node: PLStructureNode) -> IRNode:
        kind = _TYPE_TO_KIND.get(node.source_type)
        if kind is None:
            kind = IRNodeKind.BLOCK
            findings.append(
                PLStructureFinding(
                    source_id=node.source_id,
                    rule_id="POLAND.STRUCT.UNKNOWN_TYPE",
                    kind="source_pathology",
                    reason="structure type has no admitted Polish IR mapping",
                    source_type=node.source_type,
                    snippet=node.title or node.html_text,
                )
            )
        children: tuple[IRNode, ...] = tuple(
            child
            for source_child in node.children
            for child in build_children(source_child)
        )
        return IRNode(
            kind=kind,
            label=node.label,
            text=node.html_text,
            attrs={
                "lawvm_poland_source_id": node.source_id,
                "lawvm_poland_element_id": node.element_id,
                "lawvm_poland_source_type": node.source_type,
                "lawvm_poland_source_title": node.title,
                "lawvm_poland_source_digest": document.source_digest,
                "lawvm_poland_replay_authorized": False,
            },
            children=children,
        )

    def build_children(node: PLStructureNode) -> tuple[IRNode, ...]:
        if flatten_presentation_wrappers and node.source_type == "part":
            findings.append(
                PLStructureFinding(
                    source_id=node.source_id,
                    rule_id="POLAND.STRUCT.PRESENTATION_PART_FLATTENED",
                    kind="normalization",
                    reason=(
                        "ELI part node is projected out of the legal body address "
                        "because it is a presentation wrapper"
                    ),
                    source_type=node.source_type,
                    snippet=node.title or node.html_text,
                )
            )
            children = tuple(
                child
                for source_child in node.children
                for child in build_children(source_child)
            )
            if node.element_id == sole_unnumbered_annex:
                return tuple(
                    replace(child, attrs={**child.attrs, POLAND_FLATTENED_ANNEX_ATTR: node.source_id})
                    for child in children
                )
            return children
        return (build(node),)

    root = IRNode(
        kind=IRNodeKind.BODY,
        attrs={
            "lawvm_poland_publication_id": document.publication_id,
            "lawvm_poland_structure_locator": document.structure_locator,
            "lawvm_poland_source_digest": document.source_digest,
            "lawvm_poland_part_wrapper_projection": flatten_presentation_wrappers,
            "lawvm_poland_replay_authorized": False,
        },
        children=tuple(
            child
            for node in document.nodes
            for child in build_children(node)
        ),
    )
    return PLStructuralIRResult(
        publication_id=document.publication_id,
        source_digest=document.source_digest,
        root=root,
        findings=tuple(findings),
    )


__all__ = [
    "PLStructureDocument",
    "PLStructureFinding",
    "PLStructureNode",
    "PLStructureParseError",
    "PLStructuralIRResult",
    "POLAND_STRUCT_IR_SCHEMA",
    "POLAND_STRUCT_SOURCE_SCHEMA",
    "build_poland_structural_ir",
    "parse_poland_structure_bytes",
]
