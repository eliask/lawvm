"""Named HTML/structure ingestion seam for the Poland blueprint."""

from __future__ import annotations

from lawvm.poland.structural_source import (
    PLStructureDocument,
    PLStructureFinding,
    PLStructureNode,
    PLStructureParseError,
    PLStructuralIRResult,
    build_poland_structural_ir,
    parse_poland_structure_bytes,
)


def parse_poland_html_structural_ir(
    *,
    publication_id: str,
    structure_bytes: bytes,
    html_bytes: bytes | None = None,
    structure_locator: str = "",
) -> PLStructuralIRResult:
    """Parse `/struct` and optional corroborating HTML in one explicit seam."""

    document = parse_poland_structure_bytes(
        structure_bytes,
        publication_id=publication_id,
        html_bytes=html_bytes,
        structure_locator=structure_locator,
    )
    return build_poland_structural_ir(document)


__all__ = [
    "PLStructureDocument",
    "PLStructureFinding",
    "PLStructureNode",
    "PLStructureParseError",
    "PLStructuralIRResult",
    "build_poland_structural_ir",
    "parse_poland_html_structural_ir",
    "parse_poland_structure_bytes",
]
