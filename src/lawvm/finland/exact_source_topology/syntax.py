"""Trusted Finland frozen-source-syntax freezer over exact owned bytes.

Named ingress ``admit_finland_frozen_source_syntax`` is the sole parser /
freezer adapter for exact source topology (base-origin §11). Population /
region dispatch stay outside this module. Receivers re-freeze bound bytes and
require ``syntax_root`` correspondence — dataclass shape alone is not proof.
"""

from dataclasses import dataclass
from enum import StrEnum

from lxml import etree

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.source_model import content_digest_witness
from lawvm.substrate.roots import leaf_hash, seq_root

FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0 = (
    "fi_exact_source_syntax_freeze_original_enactment_v0"
)

# Typed libxml2 parser code for resource/capacity refusal (not message text).
_PARSER_CAPACITY_ERROR_CODE = etree.ErrorTypes.ERR_RESOURCE_LIMIT


class FrozenSyntaxAdmissionKind(StrEnum):
    ADMITTED = "FrozenSyntaxAdmitted"
    WITHHELD_DOCTYPE = "FrozenSyntaxWithheldDoctype"
    WITHHELD_MALFORMED = "FrozenSyntaxWithheldMalformed"
    UNAVAILABLE_RESOURCE = "FrozenSyntaxUnavailableResource"


class FrozenSyntaxUnitKind(StrEnum):
    ELEMENT = "element"
    COMMENT = "comment"
    PROCESSING_INSTRUCTION = "processing_instruction"
    ENTITY_REFERENCE = "entity_reference"


@dataclass(frozen=True, slots=True)
class FinlandFrozenSyntaxUnit:
    """One immutable syntax unit detached from mutable lxml."""

    unit_id: str
    kind: FrozenSyntaxUnitKind
    namespace_uri: str
    local_name: str
    attributes: tuple[tuple[str, str], ...]
    text: str | None
    tail: str | None
    children: tuple["FinlandFrozenSyntaxUnit", ...]
    source_path: str
    document_order_index: int

    def __post_init__(self) -> None:
        if type(self.attributes) is not tuple or any(
            type(item) is not tuple or len(item) != 2 or type(item[0]) is not str or (type(item[1]) is not str)
            for item in self.attributes
        ):
            raise TypeError("FinlandFrozenSyntaxUnit.attributes must be deeply immutable tuple[tuple[str, str], ...]")
        if type(self.children) is not tuple or any(type(item) is not FinlandFrozenSyntaxUnit for item in self.children):
            raise TypeError(
                "FinlandFrozenSyntaxUnit.children must be deeply immutable tuple['FinlandFrozenSyntaxUnit', ...]"
            )
        if (
            type(self.kind) is not FrozenSyntaxUnitKind
            or (self.text is not None and type(self.text) is not str)
            or (self.tail is not None and type(self.tail) is not str)
            or any(
                type(value) is not str
                for value in (self.unit_id, self.namespace_uri, self.local_name, self.source_path)
            )
            or (type(self.document_order_index) is not int)
        ):
            raise TypeError("FinlandFrozenSyntaxUnit requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class FinlandFrozenSourceSyntax:
    """Parser-owned frozen syntax bound to exact owned bytes + policy."""

    owned_bytes_digest: str
    parser_freeze_policy_id: str
    document_element: FinlandFrozenSyntaxUnit | None
    leading_units: tuple[FinlandFrozenSyntaxUnit, ...]
    trailing_units: tuple[FinlandFrozenSyntaxUnit, ...]
    doctype_string: str | None
    unit_count: int
    syntax_root: str

    def __post_init__(self) -> None:
        if type(self.leading_units) is not tuple or any(
            type(item) is not FinlandFrozenSyntaxUnit for item in self.leading_units
        ):
            raise TypeError(
                "FinlandFrozenSourceSyntax.leading_units must be deeply immutable tuple[FinlandFrozenSyntaxUnit, ...]"
            )
        if type(self.trailing_units) is not tuple or any(
            type(item) is not FinlandFrozenSyntaxUnit for item in self.trailing_units
        ):
            raise TypeError(
                "FinlandFrozenSourceSyntax.trailing_units must be deeply immutable tuple[FinlandFrozenSyntaxUnit, ...]"
            )
        if (
            self.document_element is not None
            and type(self.document_element) is not FinlandFrozenSyntaxUnit
            or (self.doctype_string is not None and type(self.doctype_string) is not str)
            or any(
                type(value) is not str
                for value in (self.owned_bytes_digest, self.parser_freeze_policy_id, self.syntax_root)
            )
            or (type(self.unit_count) is not int)
        ):
            raise TypeError("FinlandFrozenSourceSyntax requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class FinlandFrozenSyntaxAdmission:
    """Admission result of the trusted freezer over bound owned bytes."""

    kind: FrozenSyntaxAdmissionKind
    owned_bytes_digest: str
    parser_freeze_policy_id: str
    syntax: FinlandFrozenSourceSyntax | None
    doctype_witness: str | None
    diagnostic: str | None
    admission_root: str

    def __post_init__(self) -> None:
        if (
            type(self.kind) is not FrozenSyntaxAdmissionKind
            or (self.syntax is not None and type(self.syntax) is not FinlandFrozenSourceSyntax)
            or (self.doctype_witness is not None and type(self.doctype_witness) is not str)
            or (self.diagnostic is not None and type(self.diagnostic) is not str)
            or any(
                type(value) is not str
                for value in (self.owned_bytes_digest, self.parser_freeze_policy_id, self.admission_root)
            )
        ):
            raise TypeError("FinlandFrozenSyntaxAdmission requires exact immutable fields")


def expanded_name(namespace_uri: str, local_name: str) -> str:
    if namespace_uri:
        return f"{{{namespace_uri}}}{local_name}"
    return local_name


def _namespace_local(tag: object) -> tuple[str, str]:
    if not isinstance(tag, str):
        return ("", str(tag))
    if tag.startswith("{") and "}" in tag:
        uri, local = tag[1:].split("}", 1)
        return (uri, local)
    return ("", tag)


def _attr_pairs(element: etree._Element) -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    for key, value in sorted(element.attrib.items()):
        pairs.append((str(key), str(value)))
    return tuple(pairs)


def _unit_leaf(unit: FinlandFrozenSyntaxUnit) -> str:
    return leaf_hash(
        "fi.exact_source_topology.syntax_unit",
        {
            "unit_id": unit.unit_id,
            "kind": str(unit.kind),
            "namespace_uri": unit.namespace_uri,
            "local_name": unit.local_name,
            "attributes": [list(pair) for pair in unit.attributes],
            "text": unit.text,
            "tail": unit.tail,
            "children_root": seq_root(
                "fi.exact_source_topology.syntax_unit.children",
                [_unit_leaf(child) for child in unit.children],
            ),
            "source_path": unit.source_path,
            "document_order_index": unit.document_order_index,
        },
    )


def syntax_root_for(
    *,
    owned_bytes_digest: str,
    parser_freeze_policy_id: str,
    document_element: FinlandFrozenSyntaxUnit | None,
    leading_units: tuple[FinlandFrozenSyntaxUnit, ...] = (),
    trailing_units: tuple[FinlandFrozenSyntaxUnit, ...] = (),
    doctype_string: str | None,
    unit_count: int,
) -> str:
    document_leaf = (
        None if document_element is None else _unit_leaf(document_element)
    )
    return leaf_hash(
        "fi.exact_source_topology.syntax",
        {
            "owned_bytes_digest": owned_bytes_digest,
            "parser_freeze_policy_id": parser_freeze_policy_id,
            "document_element_leaf": document_leaf,
            "leading_units_root": seq_root(
                "fi.exact_source_topology.syntax.leading",
                [_unit_leaf(unit) for unit in leading_units],
            ),
            "trailing_units_root": seq_root(
                "fi.exact_source_topology.syntax.trailing",
                [_unit_leaf(unit) for unit in trailing_units],
            ),
            "doctype_string": doctype_string,
            "unit_count": unit_count,
        },
    )


def admission_root_for(
    *,
    kind: FrozenSyntaxAdmissionKind,
    owned_bytes_digest: str,
    parser_freeze_policy_id: str,
    syntax_root: str | None,
    doctype_witness: str | None,
    diagnostic: str | None,
) -> str:
    return leaf_hash(
        "fi.exact_source_topology.syntax_admission",
        {
            "kind": str(kind),
            "owned_bytes_digest": owned_bytes_digest,
            "parser_freeze_policy_id": parser_freeze_policy_id,
            "syntax_root": syntax_root,
            "doctype_witness": doctype_witness,
            "diagnostic": diagnostic,
        },
    )


def _detach_element(
    element: etree._Element,
    *,
    path: str,
    order_counter: list[int],
) -> FinlandFrozenSyntaxUnit:
    order = order_counter[0]
    order_counter[0] += 1
    namespace_uri, local_name = _namespace_local(element.tag)
    children: list[FinlandFrozenSyntaxUnit] = []
    child_index = 0
    # Retain comments / PIs / unresolved entities in document order with elements.
    for child in element:
        child_path = f"{path}/{child_index}"
        child_index += 1
        if isinstance(child, etree._Comment):
            children.append(
                _detach_non_element(
                    kind=FrozenSyntaxUnitKind.COMMENT,
                    text=str(child.text) if child.text is not None else "",
                    tail=str(child.tail) if child.tail is not None else None,
                    path=child_path,
                    order_counter=order_counter,
                    local_name="#comment",
                )
            )
            continue
        if isinstance(child, etree._ProcessingInstruction):
            target = child.target if isinstance(child.target, str) else ""
            children.append(
                _detach_non_element(
                    kind=FrozenSyntaxUnitKind.PROCESSING_INSTRUCTION,
                    text=str(child.text) if child.text is not None else "",
                    tail=str(child.tail) if child.tail is not None else None,
                    path=child_path,
                    order_counter=order_counter,
                    local_name=target or "#pi",
                )
            )
            continue
        if isinstance(child, etree._Entity):
            children.append(
                _detach_non_element(
                    kind=FrozenSyntaxUnitKind.ENTITY_REFERENCE,
                    text=str(child.name) if child.name is not None else "",
                    tail=str(child.tail) if child.tail is not None else None,
                    path=child_path,
                    order_counter=order_counter,
                    local_name=str(child.name) if child.name is not None else "#entity",
                )
            )
            continue
        children.append(
            _detach_element(child, path=child_path, order_counter=order_counter)
        )
    unit_id = f"u:{path}"
    return FinlandFrozenSyntaxUnit(
        unit_id=unit_id,
        kind=FrozenSyntaxUnitKind.ELEMENT,
        namespace_uri=namespace_uri,
        local_name=local_name,
        attributes=_attr_pairs(element),
        text=str(element.text) if element.text is not None else None,
        tail=str(element.tail) if element.tail is not None else None,
        children=tuple(children),
        source_path=path,
        document_order_index=order,
    )


def _detach_non_element(
    *,
    kind: FrozenSyntaxUnitKind,
    text: str,
    tail: str | None,
    path: str,
    order_counter: list[int],
    local_name: str,
) -> FinlandFrozenSyntaxUnit:
    order = order_counter[0]
    order_counter[0] += 1
    return FinlandFrozenSyntaxUnit(
        unit_id=f"u:{path}",
        kind=kind,
        namespace_uri="",
        local_name=local_name,
        attributes=(),
        text=text,
        tail=tail,
        children=(),
        source_path=path,
        document_order_index=order,
    )


def _detach_sibling_node(
    node: etree._Element,
    *,
    path: str,
    order_counter: list[int],
) -> FinlandFrozenSyntaxUnit:
    if isinstance(node, etree._Comment):
        return _detach_non_element(
            kind=FrozenSyntaxUnitKind.COMMENT,
            text=str(node.text) if node.text is not None else "",
            tail=str(node.tail) if node.tail is not None else None,
            path=path,
            order_counter=order_counter,
            local_name="#comment",
        )
    if isinstance(node, etree._ProcessingInstruction):
        target = node.target if isinstance(node.target, str) else ""
        return _detach_non_element(
            kind=FrozenSyntaxUnitKind.PROCESSING_INSTRUCTION,
            text=str(node.text) if node.text is not None else "",
            tail=str(node.tail) if node.tail is not None else None,
            path=path,
            order_counter=order_counter,
            local_name=target or "#pi",
        )
    if isinstance(node, etree._Entity):
        return _detach_non_element(
            kind=FrozenSyntaxUnitKind.ENTITY_REFERENCE,
            text=str(node.name) if node.name is not None else "",
            tail=str(node.tail) if node.tail is not None else None,
            path=path,
            order_counter=order_counter,
            local_name=str(node.name) if node.name is not None else "#entity",
        )
    return _detach_element(node, path=path, order_counter=order_counter)


def _document_level_sibling_nodes(
    root: etree._Element,
) -> tuple[tuple[etree._Element, ...], tuple[etree._Element, ...]]:
    """Collect comments/PIs (and any non-root siblings) before/after the root."""
    preceding: list[etree._Element] = []
    cursor = root.getprevious()
    while cursor is not None:
        preceding.append(cursor)
        cursor = cursor.getprevious()
    preceding.reverse()

    following: list[etree._Element] = []
    cursor = root.getnext()
    while cursor is not None:
        following.append(cursor)
        cursor = cursor.getnext()
    return tuple(preceding), tuple(following)


def _detach_document_level_siblings(
    nodes: tuple[etree._Element, ...],
    *,
    path_prefix: str,
    order_counter: list[int],
) -> tuple[FinlandFrozenSyntaxUnit, ...]:
    return tuple(
        _detach_sibling_node(
            node, path=f"{path_prefix}/{index}", order_counter=order_counter
        )
        for index, node in enumerate(nodes)
    )


def _count_units(unit: FinlandFrozenSyntaxUnit) -> int:
    return 1 + sum(_count_units(child) for child in unit.children)


def _refusal(
    *,
    kind: FrozenSyntaxAdmissionKind,
    owned_bytes_digest: str,
    parser_freeze_policy_id: str,
    doctype_witness: str | None,
    diagnostic: str | None,
) -> FinlandFrozenSyntaxAdmission:
    return FinlandFrozenSyntaxAdmission(
        kind=kind,
        owned_bytes_digest=owned_bytes_digest,
        parser_freeze_policy_id=parser_freeze_policy_id,
        syntax=None,
        doctype_witness=doctype_witness,
        diagnostic=diagnostic,
        admission_root=admission_root_for(
            kind=kind,
            owned_bytes_digest=owned_bytes_digest,
            parser_freeze_policy_id=parser_freeze_policy_id,
            syntax_root=None,
            doctype_witness=doctype_witness,
            diagnostic=diagnostic,
        ),
    )


def _is_parser_capacity_failure(exc: etree.XMLSyntaxError) -> bool:
    """True only for typed resource-limit codes, not source text in messages."""
    # ``XMLSyntaxError.code`` is present at runtime (libxml2 error code); stubs
    # omit it, so read via getattr rather than a typed attribute access.
    code = getattr(exc, "code", None)
    return isinstance(code, int) and code == int(_PARSER_CAPACITY_ERROR_CODE)


def admit_finland_frozen_source_syntax(
    owned_bytes: bytes,
    *,
    parser_freeze_policy_id: str = FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
) -> FinlandFrozenSyntaxAdmission:
    """Parse and detach immutable syntax from request-bound owned bytes.

    Any parser-attached DOCTYPE → Withheld (no population). Malformed XML →
    Withheld. Explicit resource/capacity failure → Unavailable. Document-level
    comments/PIs before and after the root are retained in document order.
    """
    if not isinstance(owned_bytes, bytes | bytearray):
        raise TypeError(
            "admit_finland_frozen_source_syntax requires owned bytes, "
            f"got {type(owned_bytes).__name__}"
        )
    raw = bytes(owned_bytes)
    digest = content_digest_witness(raw).digest

    try:
        root = parse_corpus_xml(raw, recover=False)
    except etree.XMLSyntaxError as exc:
        snippet = raw[:400].decode("utf-8", errors="replace")
        if _is_parser_capacity_failure(exc):
            return _refusal(
                kind=FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE,
                owned_bytes_digest=digest,
                parser_freeze_policy_id=parser_freeze_policy_id,
                doctype_witness=None,
                diagnostic=f"parser_capacity:{exc};snippet={snippet}",
            )
        return _refusal(
            kind=FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED,
            owned_bytes_digest=digest,
            parser_freeze_policy_id=parser_freeze_policy_id,
            doctype_witness=None,
            diagnostic=f"malformed_xml:{exc};snippet={snippet}",
        )
    except (MemoryError, OSError, RecursionError) as exc:
        return _refusal(
            kind=FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE,
            owned_bytes_digest=digest,
            parser_freeze_policy_id=parser_freeze_policy_id,
            doctype_witness=None,
            diagnostic=f"resource_refusal:{type(exc).__name__}:{exc}",
        )

    doctype = root.getroottree().docinfo.doctype
    doctype_string = doctype if doctype else None
    # Sole DOCTYPE detector: parser-recognized document declaration.
    if bool(doctype):
        return _refusal(
            kind=FrozenSyntaxAdmissionKind.WITHHELD_DOCTYPE,
            owned_bytes_digest=digest,
            parser_freeze_policy_id=parser_freeze_policy_id,
            doctype_witness=doctype_string,
            diagnostic="doctype_declaration_refused",
        )

    try:
        # Document order: leading siblings, then the root subtree, then trailing.
        order_counter = [0]
        preceding_nodes, following_nodes = _document_level_sibling_nodes(root)
        leading_units = _detach_document_level_siblings(
            preceding_nodes, path_prefix="/leading", order_counter=order_counter
        )
        document_element = _detach_element(
            root, path="/", order_counter=order_counter
        )
        trailing_units = _detach_document_level_siblings(
            following_nodes, path_prefix="/trailing", order_counter=order_counter
        )
        unit_count = (
            sum(_count_units(unit) for unit in leading_units)
            + _count_units(document_element)
            + sum(_count_units(unit) for unit in trailing_units)
        )
        syntax = FinlandFrozenSourceSyntax(
            owned_bytes_digest=digest,
            parser_freeze_policy_id=parser_freeze_policy_id,
            document_element=document_element,
            leading_units=leading_units,
            trailing_units=trailing_units,
            doctype_string=doctype_string,
            unit_count=unit_count,
            syntax_root=syntax_root_for(
                owned_bytes_digest=digest,
                parser_freeze_policy_id=parser_freeze_policy_id,
                document_element=document_element,
                leading_units=leading_units,
                trailing_units=trailing_units,
                doctype_string=doctype_string,
                unit_count=unit_count,
            ),
        )
        return FinlandFrozenSyntaxAdmission(
            kind=FrozenSyntaxAdmissionKind.ADMITTED,
            owned_bytes_digest=digest,
            parser_freeze_policy_id=parser_freeze_policy_id,
            syntax=syntax,
            doctype_witness=None,
            diagnostic=None,
            admission_root=admission_root_for(
                kind=FrozenSyntaxAdmissionKind.ADMITTED,
                owned_bytes_digest=digest,
                parser_freeze_policy_id=parser_freeze_policy_id,
                syntax_root=syntax.syntax_root,
                doctype_witness=None,
                diagnostic=None,
            ),
        )
    except (MemoryError, OSError, RecursionError) as exc:
        return _refusal(
            kind=FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE,
            owned_bytes_digest=digest,
            parser_freeze_policy_id=parser_freeze_policy_id,
            doctype_witness=doctype_string,
            diagnostic=f"freeze_refusal:{type(exc).__name__}:{exc}",
        )
