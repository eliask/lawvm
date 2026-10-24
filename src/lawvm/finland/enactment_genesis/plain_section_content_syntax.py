"""Declarative syntax encodings for plain direct-section content.

Shared constants, expanded-name indexing, and contribution-key encoding only.
Eligibility, number parsing, normalization, and residual decisions are owned
separately by the producer and the independent checker — this module must not
grow decision helpers that authorize content values.
"""

from lawvm.finland.exact_source_topology.population import AKN_NS, FINLEX_NS
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxUnit,
    expanded_name,
)

PROVISIONS_WRAPPER_LOCAL_NAME = "hcontainer"
PROVISIONS_WRAPPER_NAME_ATTR = "statuteProvisionsWrapper"
SECTION_LOCAL_NAME = "section"
NUM_LOCAL_NAME = "num"
HEADING_LOCAL_NAME = "heading"
SUBSECTION_LOCAL_NAME = "subsection"
CONTENT_LOCAL_NAME = "content"
P_LOCAL_NAME = "p"
SECTION_EID_ATTR = "eId"
WRAPPER_NAME_ATTR_EXPANDED = "name"
WRAPPER_EID_ATTR_EXPANDED = "eId"
WRAPPER_OUTLINE_ATTR_EXPANDED = expanded_name(FINLEX_NS, "outline")
ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES: frozenset[str] = frozenset(
    {
        WRAPPER_NAME_ATTR_EXPANDED,
        WRAPPER_EID_ATTR_EXPANDED,
        WRAPPER_OUTLINE_ATTR_EXPANDED,
    }
)
POSITIVE_ELEMENT_NAMESPACES: frozenset[str] = frozenset({AKN_NS})
ATTACHMENTS_NAME_ATTR = "attachments"
XML_BOUNDARY_WHITESPACE: frozenset[str] = frozenset({" ", "\t", "\r", "\n"})
_CONSTRUCTION_DISCRIMINATOR = "plain_direct_section_content"


def index_syntax_units(
    syntax: FinlandFrozenSourceSyntax,
) -> dict[str, FinlandFrozenSyntaxUnit]:
    index: dict[str, FinlandFrozenSyntaxUnit] = {}

    def walk(unit: FinlandFrozenSyntaxUnit) -> None:
        index[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    if syntax.document_element is not None:
        walk(syntax.document_element)
    for unit in syntax.leading_units:
        walk(unit)
    for unit in syntax.trailing_units:
        walk(unit)
    return index


def exact_attr_value(
    unit: FinlandFrozenSyntaxUnit, expanded_attr_name: str
) -> str | None:
    """Return the value of an exact expanded attribute name, or None."""
    for key, value in unit.attributes:
        if key == expanded_attr_name:
            return value
    return None


def contribution_key_for(
    *,
    work_id: str,
    revision_id: str,
    source_section_eid: str,
) -> str:
    return (
        f"{work_id}|{revision_id}|eid:{source_section_eid}|"
        f"{_CONSTRUCTION_DISCRIMINATOR}"
    )
