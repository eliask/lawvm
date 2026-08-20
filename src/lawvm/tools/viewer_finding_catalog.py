"""Viewer-facing finding catalog derived from FINDING_REGISTRY.

The statute-timeline viewer shows engine finding codes to non-engineers.  This
module projects the governed registry into a small static JS catalog so every
registered kind has a human-readable description without re-exporting SQLite
artifacts.  The catalog is evidence/explanation only — it grants no replay or
publication authority.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TypedDict

from lawvm.core.observation_registry import FINDING_REGISTRY

CATALOG_SCHEMA = "lawvm.viewer.finding_catalog.v1"
DEFAULT_CATALOG_JS_PATH = (
    Path(__file__).resolve().parents[3] / "viewer" / "finding-catalog.js"
)


class ViewerFindingCatalogEntry(TypedDict):
    description: str
    family: str
    enforcement: str
    role: str
    phase: str
    owner: str


class ViewerFindingCatalog(TypedDict):
    schema: str
    count: int
    findings: dict[str, ViewerFindingCatalogEntry]


def build_viewer_finding_catalog() -> ViewerFindingCatalog:
    """Return the deterministic viewer catalog object."""
    findings: dict[str, ViewerFindingCatalogEntry] = {}
    for code in sorted(FINDING_REGISTRY):
        spec = FINDING_REGISTRY[code]
        findings[code] = {
            "description": spec.description,
            "family": spec.family,
            "enforcement": spec.default_enforcement,
            "role": spec.role,
            "phase": spec.phase,
            "owner": spec.owner,
        }
    return {
        "schema": CATALOG_SCHEMA,
        "count": len(findings),
        "findings": findings,
    }


def render_viewer_finding_catalog_js(
    catalog: ViewerFindingCatalog | None = None,
) -> str:
    """Render ``window.LAWVM_FINDING_CATALOG`` JavaScript source."""
    payload: ViewerFindingCatalog = (
        catalog if catalog is not None else build_viewer_finding_catalog()
    )
    body = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    return (
        "// Auto-generated from lawvm.core.observation_registry.FINDING_REGISTRY.\n"
        "// Do not edit by hand — regenerate via\n"
        "//   uv run python scripts/generate_viewer_finding_catalog.py\n"
        "// or the matching registry ratchet test.\n"
        "window.LAWVM_FINDING_CATALOG = "
        f"{body};\n"
    )


def write_viewer_finding_catalog_js(
    path: Path | None = None,
) -> Path:
    """Write the catalog JS file and return the path written."""
    target = path if path is not None else DEFAULT_CATALOG_JS_PATH
    target.write_text(render_viewer_finding_catalog_js(), encoding="utf-8")
    return target


__all__ = [
    "CATALOG_SCHEMA",
    "DEFAULT_CATALOG_JS_PATH",
    "ViewerFindingCatalog",
    "ViewerFindingCatalogEntry",
    "build_viewer_finding_catalog",
    "render_viewer_finding_catalog_js",
    "write_viewer_finding_catalog_js",
]
