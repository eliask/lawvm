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
POLAND_HTML_AMBIGUOUS_UNIT: Final[str] = "POLAND.HTML.AMBIGUOUS_STRUCTURAL_UNIT"
POLAND_HTML_UNIT_OUTSIDE_BODY: Final[str] = "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"
POLAND_HTML_UNIT_REFUSALS = frozenset({POLAND_HTML_AMBIGUOUS_UNIT, POLAND_HTML_UNIT_OUTSIDE_BODY})
_SPACE_RE = re.compile(r"\s+")
_NUMBERED_UNIT_TYPES = frozenset({"arti", "para", "none", "pass", "pint", "lett", "slet"})
_PROVISION_MARKERS = {"arti": "Art.", "para": "§"}
_RAISED_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_RAISE_DIGITS = str.maketrans("0123456789", _RAISED_DIGITS)
_LOWER_DIGITS = str.maketrans(_RAISED_DIGITS, "0123456789")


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
class _PLAnnexRole:
    """A declared appendix, with an addressable label when its print agrees."""

    printed_label: str | None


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
    annex: _PLAnnexRole | None = None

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
    def unbound_html_units(self) -> tuple[PLStructureFinding, ...]:
        return tuple(row for row in self.findings if row.rule_id in POLAND_HTML_UNIT_REFUSALS)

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
    excluded: frozenset[etree._Element] = frozenset()


@dataclass(frozen=True, slots=True)
class _DeclaredHtmlUnit:
    kind: str
    label: str | None
    title: str


def _element_text(
    element: etree._Element, excluded: frozenset[etree._Element] = frozenset(),
    *, printed_number: bool = False,
) -> str:
    if not excluded and not printed_number:
        return _SPACE_RE.sub(" ", " ".join(str(value) for value in element.itertext())).strip()
    pieces: list[str] = []

    def visit(node: etree._Element, *, raised: bool = False) -> None:
        if isinstance(node.tag, str) and node not in excluded:
            raised = raised or (printed_number and node.tag == "sup")
            if node.text:
                pieces.append(node.text.translate(_RAISE_DIGITS) if raised else node.text)
            for child in node:
                visit(child, raised=raised)
                if child.tail:
                    pieces.append(child.tail.translate(_RAISE_DIGITS) if raised else child.tail)

    visit(element)
    separator = "" if printed_number else " "
    return _SPACE_RE.sub(" ", separator.join(pieces)).strip()


def _publication_part(section: etree._Element | None) -> bool:
    if section is None or section.tag != "section" or not len(section):
        return False
    parts = section.getparent()
    if parts is None or parts.tag != "div" or parts.get("class") != "parts":
        return False
    parent = parts.getparent()
    part_id = section.get("id", "")
    return (
        part_id.startswith("part_") and part_id[5:].isdecimal()
        and (parent is None or parent.tag == "body")
        and section[0].tag == "div" and section[0].get("class") == "part"
        and not (section.text or "").strip()
    )


def _publication_heading(section: etree._Element | None) -> etree._Element | None:
    if section is None or not _publication_part(section):
        return None
    wrapper = section[0]
    if len(wrapper) and wrapper[0].tag == "h2" and not (wrapper.text or "").strip():
        return wrapper[0]
    return None


def _annex_caption(title: str) -> str | None:
    caption = " ".join(title.split()).removesuffix(" -").partition(" - ")[0].casefold()
    if caption == "załącznik":
        return caption
    number = caption.removeprefix("załącznik nr ")
    return number if caption != number and number.isdecimal() else None


def _hidden_markup(element: etree._Element) -> bool:
    return any(
        "hidden" in node.attrib or {"hidden", "xHidden"}.intersection(node.get("class", "").split())
        for node in element.iter()
    )


def _gloss_shape(element: etree._Element) -> bool:
    if element.tag == "div" and element.get("class") == "gloss-section":
        parent = element.getparent()
        return (
            parent is not None and _publication_part(parent) and len(parent) == 2
            and parent[1] is element
            and set(element.attrib) <= {"class", "id"}
            and not (element.text or "").strip()
            and all(
                child.tag == "div" and child.get("class") == "gloss"
                and child.get("id", "").startswith("gloss-") and not (child.tail or "").strip()
                for child in element
            )
        )
    return (
        element.tag == "a" and set(element.get("class", "").split()) == {"gloss-link", "tooltip"}
        and set(element.attrib) <= {"class", "href", "id"}
        and element.get("href", "").startswith("#gloss-")
        and len(element) == 2 and element[0].tag == "sup"
        and len(element[0]) == 0 and (element[0].text or "").strip().removesuffix(")").isdecimal()
        and element[1].tag == "span" and element[1].get("class") == "tooltip-text"
        and not (element.text or "").strip() and all(not (child.tail or "").strip() for child in element)
    )


def _printed_gloss_text(element: etree._Element) -> str:
    """Read the visible text within an ELI note body or its inline tooltip."""
    for node in element.iter():
        if not isinstance(node.tag, str):
            continue
        attrs = set(node.attrib) - {"class"}
        classes = set(node.get("class", "").split())
        if node.tag == "a" and classes == {"pro-lexlink"} and attrs == {"href"} and not len(node):
            continue
        if (
            attrs or (node.tag == "div" and classes) or (node.tag == "br" and (classes or len(node)))
            or (node.tag == "span" and classes - {"pro-gloss-inner", "tooltip-text"})
            or node.tag not in {"div", "span", "br"}
        ):
            return ""
    return _element_text(element)


def _gloss_agrees(note: etree._Element, link: etree._Element) -> bool:
    if (
        set(note.attrib) - {"class", "id"} or len(note) != 2
        or any(child.tag != "div" or child.attrib or (child.tail or "").strip() for child in note)
        or (note.text or "").strip() or len(note[0])
    ):
        return False
    content = _printed_gloss_text(note[1])
    return bool(
        content and _element_text(note[0]) == _element_text(link[0])
        and content == _printed_gloss_text(link[1])
    )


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
        if not isinstance(element.tag, str) or element in source.excluded:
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


def _unit_identity(element: etree._Element) -> str:
    identifier = element.get("id", "")
    local = identifier.rsplit("-", 1)[-1]
    data_id = element.get("data-id", "")
    if data_id and identifier and data_id not in {local, identifier}:
        return ""
    return local or data_id


def _body_container(element: etree._Element) -> bool:
    """Recognize the HTML body and the ELI publisher's structural containers."""
    attrs = set(element.attrib) - {"id", "class"}
    classes = set(element.get("class", "").split())
    if element.tag == "html":
        return not classes and attrs <= {"lang"}
    if element.tag in {"body", "section", "article", "p", "li"}:
        return not classes and not attrs
    if element.tag == "ul":
        return classes == {"enum", "pro-text"} and attrs <= {"data-template"}
    if element.tag != "div":
        return False
    if "unit" in classes:
        kinds = {name for name in classes if name.startswith("unit_")}
        return (
            len(kinds) == 1 and classes - kinds <= {"unit", "pro-text", "false", "with-title"}
            and attrs <= {"data-id", "data-bookmark"}
        )
    return not attrs and (not classes or len(classes) == 1 and classes <= {
        "unit-inner", "block", "part", "parts", "pro-text",
    })


def _unbound_html_container(
    element: etree._Element, source_type: str, parent: etree._Element | None,
    declared: Mapping[str, _DeclaredHtmlUnit],
) -> str:
    if element.tag not in {"div", "section", "article", "p"}:
        return str(element.tag)
    if _publication_part(element) and source_type != "part":
        return "publication part contradicts the declared structural type"
    if _has_class(element, "unit") and not _has_class(element, f"unit_{source_type}"):
        return element.get("class", "")
    identity = _unit_identity(element)
    if element.get("data-id") and not identity:
        return "HTML identifiers disagree on the numbered unit"
    kind, _, label = identity.partition("_")
    unit = declared[element.get("id", "")]
    if kind in _NUMBERED_UNIT_TYPES and (kind != unit.kind or label != unit.label):
        return "HTML identity contradicts the declared structural type or label"
    nearest = next((node for node in element.iterancestors()
                    if node.get("id") in declared or _publication_part(node)), None)
    if nearest is not parent:
        return "HTML nesting contradicts the declared structural parent"
    current: etree._Element | None = element
    while current is not None:
        if not _body_container(current):
            return f"<{current.tag}> {current.get('class', '')}".strip()
        current = current.getparent()
    return ""


def _quoted_body(box: etree._Element) -> etree._Element | None:
    members = list(box)
    if len(members) == 4 and _has_class(members[-1], "trailer"):
        members.pop()
    if (
        len(members) == 3
        and _has_class(members[0], "qmark-opn")
        and _has_class(members[1], "cite-body")
        and _has_class(members[2], "qmark-cls")
        and not (box.text or "").strip() and all(not (member.tail or "").strip() for member in box)
    ):
        marks = (_element_text(members[0]), _element_text(members[2]))
        if marks == ("„", "”") or (
            marks == ("", "") and len(members[1]) > 0
            and not (members[1].text or "").strip()
            and all(row.tag in {"tr", "table"} and not (row.tail or "").strip() for row in members[1])
        ):
            return members[1]
    return None


# Operative text and quoted replacements in the ELI HTML export use these
# elements. Form controls, foreign markup and publisher interface elements
# cannot supply a unit's wording simply by containing the same characters.
_WORDING_TAGS = frozenset({
    "div", "section", "article", "p", "span", "a", "b", "i", "u", "sup", "sub", "br",
    "h1", "h2", "h3", "ul", "li", "table", "col", "colgroup", "thead", "tbody", "tr", "td", "th",
})
_WORDING_BLOCKS = frozenset({"article", "br", "div", "li", "p", "section", "table", "td", "th"})
_WORDING_CLASSES = frozenset({
    "part", "parts", "block", "unit", "unit-inner", "false", "with-title", "enum", "b", "i", "u",
    "pro-text", "pro-title-unit", "pro-align-padding-right", "pro-align-right", "pro-none",
    "pro-padding-right", "pro-lexlink", "pro-rplc-text", "pro-cite-text", "eqtn", "tex",
    "cite-box", "cite-body", "qmark-opn", "qmark-cls", "trailer", "pro-tbody", "pro-thead", "pro-trow",
})
_WORDING_ATTRS = frozenset({
    "class", "id", "data-id", "data-bookmark", "data-template", "href", "align", "valign",
    "width", "height", "nowrap", "colspan", "rowspan", "cellpadding", "cellspacing", "span", "border", "style",
})


def _publication_note(node: etree._Element, excluded: frozenset[etree._Element]) -> bool:
    """The expandable ELI reference contains journal citations between parentheses."""
    pieces = [node.text or ""]
    has_citation = False
    for child in node:
        if child in excluded:
            pass
        elif (
            child.tag == "a" and child.get("class") == "pro-lexlink" and not len(child)
            and child.get("href", "").startswith("https://api.sejm.gov.pl/eli/acts/")
            and set(child.attrib) == {"class", "href"}
        ):
            pieces.append(child.text or "")
            has_citation = True
        else:
            return False
        pieces.append(child.tail or "")
    text = " ".join(pieces).strip().casefold()
    if not (
        (has_citation or text.startswith("(dz. u.")) and text.startswith("(") and text.endswith(")")
        and any(c.isdecimal() for c in text)
        and all(c.isalnum() or c.isspace() or c in "().,/-–" for c in text)
    ):
        return False
    # The source parser still reads the citation, including the year and item
    # that can distinguish identically titled acts. Never admit a free clause.
    words = {token for token in "".join(c if c.isalpha() else " " for c in text).split()}
    return "dz" in words and words <= {
        "str", "dz", "dziennik", "u", "ust", "urz", "rz", "p", "r", "rp", "nr", "poz", "z", "i",
        "oraz", "ze", "zm", "późn", "późniejszymi", "zmianami", "m", "ue", "we", "l", "c",
    }


@dataclass(frozen=True, slots=True)
class _PrintedProvisionNumber:
    kind: str
    label: str | None
    after: str


def _printed_provision_number(text: str) -> _PrintedProvisionNumber | None:
    """Recognize a closed printed article or section number at the start of its own wording."""
    text = text.lstrip()
    for kind, prefix in _PROVISION_MARKERS.items():
        if text.startswith(prefix):
            break
    else:
        return None
    numeral, _, after = text[len(prefix):].partition(".")
    numeral = numeral.strip()
    words = numeral.split(maxsplit=1)
    # A cited article can lead a sentence. A selector or prose after its
    # number belongs to that sentence, including after a raised suffix.
    if len(words) == 2 and any(not char.isspace() and char not in _RAISED_DIGITS for char in words[1]):
        return None
    raised_at = next((index for index, char in enumerate(numeral) if char in _RAISED_DIGITS), len(numeral))
    base = numeral[:raised_at].rstrip()
    raised = numeral[raised_at:]
    if not base.isalnum() or len(base) > 16:
        return None
    label: str | None = base
    if raised:
        label = (
            f"{base}_{raised.translate(_LOWER_DIGITS)}"
            if base.isdecimal() and len(raised) <= 16 and all(char in _RAISED_DIGITS for char in raised)
            else None
        )
    # An attached numeric continuation leaves the marker's boundary unproved.
    return _PrintedProvisionNumber(kind=kind, label=None if after[:1].isdecimal() else label, after=after)


def _unbound_html_wording(
    element: etree._Element, child_ids: set[str], excluded: frozenset[etree._Element],
    declared: Mapping[str, _DeclaredHtmlUnit],
) -> str:
    """A numbered unit can contain another unit or a quotation of its proposed text."""
    has_quotation = False
    has_apparatus = False
    body_wording = False
    unit = declared[element.get("id", "")]
    provision_fragments: list[str] = []
    leading = unit.kind in _PROVISION_MARKERS

    def record(text: str | None, *, raised: bool) -> None:
        nonlocal body_wording
        if not text:
            return
        if leading:
            provision_fragments.append(text.translate(_RAISE_DIGITS) if raised else text)
        elif not body_wording:
            body_wording = any(char.isalnum() for char in text)

    def has_own_text(node: etree._Element) -> bool:
        if not isinstance(node.tag, str) or node.get("id") in child_ids:
            return False
        return bool((node.text or "").strip()) or any(
            has_own_text(child) or (child.tail or "").strip() for child in node
        )

    def visit(
        node: etree._Element, *, inside_quotation: bool = False, heading: bool = False, raised: bool = False,
    ) -> str:
        nonlocal has_quotation, has_apparatus, leading
        if not isinstance(node.tag, str):
            return ""
        if node is not element and node.get("id") in child_ids:
            leading = False
            return ""
        if node in excluded:
            has_apparatus = True
            return ""
        classes = set(node.get("class", "").split())
        if node.tag in {"h1", "h2", "h3"}:
            has_apparatus = True
            if _element_text(node, excluded) and not _label_heading(
                node, declared, excluded, inside_quotation=inside_quotation,
            ):
                return "unbound heading"
        if classes == {"xHidden"} and node.tag == "span" and set(node.attrib) <= {"class", "id"}:
            has_apparatus = True
            return "" if _publication_note(node, excluded) else "unproved expandable citation"
        if classes == {"hidden"} and heading and node.tag == "span" and not len(node):
            return ""
        known_classes = all(
            name in _WORDING_CLASSES or (
                node.tag == "div" and "unit" in classes and name.startswith("unit_")
            ) or (
                node.tag in {"td", "th"} and name.startswith("pro-t") and len(name) == 9
                and set(name[5:]) <= {"0", "1"}
            )
            for name in classes
        )
        if node.tag not in _WORDING_TAGS or not known_classes or not set(node.attrib) <= _WORDING_ATTRS:
            return f"<{node.tag}> {node.get('class', '')}".strip() if not child_ids or has_own_text(node) else ""
        style = node.get("style")
        if style is not None and not (
            node.tag == "td" and style.strip().rstrip(";") in {"padding: 0 10px", "padding-top:5px"}
        ):
            return "unrecognized inline style"
        if _has_class(node, "cite-box"):
            if _quoted_body(node) is None:
                return "undelimited quotation"
            leading = False
            has_quotation = inside_quotation = True
        if _has_class(node, "cite-body"):
            box = node.getparent()
            if box is None or not _has_class(box, "cite-box") or _quoted_body(box) is not node:
                return "detached quotation"
        heading = heading or node.tag in {"h1", "h2", "h3"}
        owns_text = not heading and not inside_quotation
        raised = raised or node.tag == "sup"
        block = owns_text and node is not element and node.tag in _WORDING_BLOCKS
        if block and leading:
            provision_fragments.append(" ")
        if owns_text:
            record(node.text, raised=raised)
        for child in node:
            if reason := visit(child, inside_quotation=inside_quotation, heading=heading, raised=raised):
                return reason
            if owns_text:
                record(child.tail, raised=raised)
        if block and leading:
            provision_fragments.append(" ")
        return ""

    if reason := visit(element):
        return reason
    if provision_fragments:
        text = "".join(provision_fragments)
        if printed := _printed_provision_number(text):
            if printed.label is None:
                return "the leading printed provision number has an unproved boundary"
            if printed.kind != unit.kind or printed.label != unit.label:
                return "the leading printed provision number contradicts the declared type or label"
            text = printed.after
            if _printed_provision_number(text) is not None:
                return "the provision has two leading printed numbers"
        body_wording = body_wording or any(char.isalnum() for char in text)
    if (has_quotation or has_apparatus or unit.kind in _NUMBERED_UNIT_TYPES) and (
        not body_wording and not child_ids
    ):
        return "no operative wording outside the quotation or publisher annotation"
    return ""


def _quoted_paragraph_spans(element: etree._Element, text: str) -> tuple[PLSourceSpan, ...]:
    """Locate two separately marked source paragraphs in the flattened unit text."""
    containers = [child for child in element if _has_class(child, "unit-inner")]
    if len(containers) != 1:
        return ()
    quotes = [child for child in containers[0] if _has_class(child, "cite-box")]
    if len(quotes) != 1:
        return ()
    quoted = _quoted_body(quotes[0])
    if quoted is None or len(quoted) != 2:
        return ()
    paragraphs: list[str] = []
    for member in quoted:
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
    delimited = f"„ {body} ”"
    if _element_text(quoted) != body or text.count(delimited) != 1:
        return ()
    start = text.index(delimited) + len("„ ")
    end_first = start + len(paragraphs[0])
    return (PLSourceSpan(start, end_first), PLSourceSpan(end_first + 1, end_first + 1 + len(paragraphs[1])))


def _label_heading(
    heading: etree._Element, declared: Mapping[str, _DeclaredHtmlUnit], excluded: frozenset[etree._Element],
    *, inside_quotation: bool = False,
) -> bool:
    """A printed ELI article or list number can prefix its unit's body."""
    text = _element_text(heading, excluded)
    owner = heading.getparent()
    if owner is None:
        return False
    if heading.tag == "h2":
        section = owner.getparent()
        unit = declared.get(section.get("id", "")) if section is not None else None
        return bool(
            unit is not None and unit.kind == "part" and _publication_heading(section) is heading
            and text == " ".join(unit.title.split())
            and (text in {"Treść ustawy", "Treść rozporządzenia", "Treść dekretu", "Treść aktu"}
                 or (_annex_caption(text) is not None and not _hidden_markup(heading)))
        )
    if heading.tag != "h3" or _hidden_markup(heading) or heading.getprevious() is not None or (owner.text or "").strip():
        return False
    kind, _, label = _unit_identity(owner).partition("_")
    unit = declared.get(owner.get("id", ""))
    if unit is None and not inside_quotation:
        return False
    if unit is not None and (unit.kind != kind or unit.label != label):
        return False
    if kind in _PROVISION_MARKERS:
        number = _printed_provision_number(_element_text(heading, excluded, printed_number=True))
        return (
            number is not None and number.kind == kind and number.label == label and not number.after.strip()
        )
    if kind == "none" and "." in label:
        return len(label) <= 16 and text == f"{label}." and all(part.isdecimal() for part in label.split("."))
    if kind not in _NUMBERED_UNIT_TYPES or len(label) > 16 or not label.removeprefix("(").isalnum():
        return False
    if label.startswith("("):
        return text == f"{label})"
    return text in {label, f"{label}.", f"{label})"}


def _publisher_glosses(root: etree._Element, elements: list[etree._Element]) -> list[etree._Element]:
    """Bind editorial links to their unique printed note at the publisher's physical location."""
    unique: dict[str, etree._Element | None] = {}
    for element in elements:
        key = element.get("id", "")
        unique[key] = None if key in unique else element

    glosses = [node for node in root.iter("div") if _gloss_shape(node)]
    notes = {child: section.getparent() for section in glosses for child in section}
    for link in root.iter("a"):
        if _gloss_shape(link):
            note = unique.get(link.get("href", "")[1:])
            if note is None or note not in notes or not _gloss_agrees(note, link):
                continue
            part = notes[note]
            if (
                part is not None and next(link.iterancestors("section"), None) is part
                and any(ancestor is part[0] for ancestor in link.iterancestors())
            ):
                glosses.append(link)
                continue
            # ELI prints notes on the publication title in the first part.
            title = link.getparent()
            if title is not None and title.tag == "span" and title.get("class") == "head-title":
                h1 = title.getparent()
                body = h1.getparent() if h1 is not None and h1.tag == "h1" else None
                if body is not None and body.tag == "body" and part is not None:
                    parts = part.getparent()
                    if parts is not None and parts.getparent() is body and parts[0] is part:
                        glosses.append(link)

    return glosses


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
    glosses = _publisher_glosses(root, elements)
    excluded = frozenset(glosses)
    projected_ancestors = {parent for node in excluded for parent in node.iterancestors()}

    for element in elements:
        element_id = element.get("id")
        if not element_id:
            continue
        text = _element_text(element, excluded) if element in projected_ancestors else _element_text(element)
        if element_id in duplicate_excerpts:
            duplicate_excerpts[element_id].append(text[:175])
            continue
        if element_id in values:
            duplicate_excerpts[element_id] = [values.pop(element_id).text[:175], text[:175]]
            continue
        values[element_id] = _HtmlUnitText(text, _quoted_paragraph_spans(element, text), element, excluded)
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
    annotations = tuple(
        PLStructureFinding(
            source_id=gloss.get("href") or next(
                (identity for node in gloss.iterancestors() if (identity := node.get("id"))), "<document>",
            ),
            rule_id="POLAND.HTML.PUBLISHER_GLOSS", kind="editorial_annotation", source_type="html",
            reason="ELI publisher annotation is separate from the structural unit's wording",
            snippet=_element_text(gloss),
        )
        for gloss in glosses if len(gloss) or (gloss.text or "").strip()
    )
    return values, findings + annotations, len(elements)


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
    # Match the nearest bound ancestor against the complete declared tree,
    # including siblings that occur later in the structure response.
    declared_units: dict[str, _DeclaredHtmlUnit] = {}
    pending = list(payload)
    while pending:
        declaration = pending.pop()
        if isinstance(declaration, dict):
            if isinstance(identifier := declaration.get("id"), str):
                kind, label, title = (declaration.get(field) for field in ("type", "name", "title"))
                declared_units[identifier] = _DeclaredHtmlUnit(
                    kind if isinstance(kind, str) else "",
                    label if isinstance(label, str) else None,
                    title if isinstance(title, str) else "",
                )
            if isinstance(descendants := declaration.get("children"), list):
                pending.extend(descendants)
    html_values, html_findings, html_count = _html_text_by_id(html_bytes)
    duplicate_html_ids = {finding.source_id for finding in html_findings
                          if finding.rule_id == "POLAND.HTML.DUPLICATE_ELEMENT_ID"}
    seen_ids: set[str] = set()
    placement_findings: list[PLStructureFinding] = []

    def parse_node(value: object, *, path: str, parent: etree._Element | None = None) -> PLStructureNode:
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
        source_html = html_values.get(element_id)
        element = source_html.element if source_html is not None else None
        title = _optional_string(row, "title")
        children = tuple(
            parse_node(child, path=f"{path}.children[{index}]", parent=element if element is not None else parent)
            for index, child in enumerate(children_value)
        )
        outside = ""
        if source_html is not None and element is not None:
            outside = (
                _unbound_html_container(element, source_type, parent, declared_units)
                or _unbound_html_wording(element, {child.element_id for child in children},
                                         source_html.excluded, declared_units)
            )
        elif html_bytes is not None and source_type in _NUMBERED_UNIT_TYPES and element_id not in duplicate_html_ids:
            outside = "the declared numbered unit has no exact HTML occurrence"
        annex = None
        title_head = title.casefold().split(maxsplit=1)
        if source_type == "part" and title_head and title_head[0] in {"załącznik", "załączniki"}:
            annex_label = _annex_caption(title)
            heading = _publication_heading(element)
            if outside or heading is None or source_html is None or annex_label is None or not _label_heading(
                heading, declared_units, source_html.excluded,
            ):
                annex = _PLAnnexRole(printed_label=None)
                if html_bytes is not None:
                    outside = outside or "the declared appendix lacks its visible publication heading"
            else:
                annex = _PLAnnexRole(printed_label=annex_label)
        if outside:
            placement_findings.append(PLStructureFinding(
                source_id=element_id, rule_id=POLAND_HTML_UNIT_OUTSIDE_BODY, kind="source_pathology",
                reason=f"HTML id {element_id!r} does not identify a unit of the operative body ({outside})",
                source_type="html", snippet=_element_text(element) if element is not None else title,
            ))
            source_html = None
        return PLStructureNode(
            source_id=f"{publication_id}:struct:{element_id}",
            element_id=element_id,
            source_type=source_type,
            label=name if isinstance(name, str) else None,
            title=title,
            html_text=source_html.text if source_html is not None else "",
            children=children,
            raw=row,
            quoted_paragraph_spans=source_html.quoted_paragraph_spans if source_html is not None else (),
            html_context=_html_context(source_html, children) if source_html is not None and children else None,
            annex=annex,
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
        ) + tuple(placement_findings),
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

    ELI commonly puts the legal body below a manifestation wrapper titled
    ``Treść ustawy``. The default preserves the ELI structure. Archive replay
    and checkpoint comparison can explicitly project the presentation
    wrappers out of the body address. Appendices retain their compartment.
    """
    findings = list(document.findings)
    annex_count = sum(node.annex is not None for node in document.nodes)

    def build(node: PLStructureNode) -> IRNode:
        kind = _TYPE_TO_KIND.get(node.source_type)
        label = node.label
        text = node.html_text
        if flatten_presentation_wrappers and node.annex is not None:
            kind = IRNodeKind.APPENDIX
            label = node.annex.printed_label
            if label == "załącznik" and annex_count != 1:
                label = None
            if node.html_context is not None:
                text = f"{node.html_context.before_children} {node.html_context.after_first_child}".strip()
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
            label=label,
            text=text,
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
        if flatten_presentation_wrappers and node.source_type == "part" and node.annex is None:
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
            return tuple(
                child
                for source_child in node.children
                for child in build_children(source_child)
            )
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
