"""Declarative profile constants for scoped source→legal topology evidence.

Shared expanded-name / allowlist constants only. Disposition classification is
derived independently in the producer and the checker from these constants
(legal-topology program §6). No fold / oracle / PIT / live-state imports.
"""

from lawvm.finland.exact_source_topology.population import AKN_NS, FINLEX_NS
from lawvm.finland.exact_source_topology.syntax import expanded_name

FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0 = (
    "fi_scoped_source_legal_topology_transparent_direct_section_v0"
)

PROVISIONS_WRAPPER_LOCAL_NAME = "hcontainer"
PROVISIONS_WRAPPER_NAME_ATTR = "statuteProvisionsWrapper"
SECTION_LOCAL_NAME = "section"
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

# Family-scoped transparency applies only to this named wrapper. Blanket
# hcontainer transparency is forbidden (W4A-FI-TOP1 §3.3 / READY §4.2).
ATTACHMENTS_NAME_ATTR = "attachments"
ATTACHMENT_ITEM_NAME_ATTR = "attachment"

# AKN element local names that are publication-only / non-body siblings.
PUBLICATION_ONLY_LOCAL_NAMES: frozenset[str] = frozenset(
    {
        "conclusions",
        "signatures",
        "preface",
        "preamble",
        "coverPage",
        "publication",
    }
)

# Finlex often encodes conclusions/signatures/attachments as named hcontainers
# under body rather than AKN region elements. Profile constants only — producer
# and checker each apply them independently.
PUBLICATION_ONLY_HCONTAINER_NAME_ATTRS: frozenset[str] = frozenset(
    {
        "conclusions",
        "signatures",
        "preface",
        "preamble",
        "coverPage",
        "publication",
    }
)
ANNEX_HCONTAINER_NAME_ATTRS: frozenset[str] = frozenset(
    {
        ATTACHMENTS_NAME_ATTR,
        ATTACHMENT_ITEM_NAME_ATTR,
        "schedules",
        "schedule",
    }
)

# Nested section content roles that stay components / benign under a locus
# candidate (not a second section locus).
SECTION_COMPONENT_LOCAL_NAMES: frozenset[str] = frozenset(
    {
        "num",
        "heading",
        "subsection",
        "content",
        "p",
        "authorialNote",
        "intro",
        "wrapUp",
        "list",
        "point",
        "alinea",
    }
)
