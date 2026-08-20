"""Ratchet: viewer finding catalog stays synced with FINDING_REGISTRY."""

from __future__ import annotations

from pathlib import Path

from lawvm.tools.viewer_finding_catalog import (
    DEFAULT_CATALOG_JS_PATH,
    build_viewer_finding_catalog,
    render_viewer_finding_catalog_js,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = REPO_ROOT / "viewer" / "finding-catalog.js"


def test_viewer_finding_catalog_path_matches_default() -> None:
    assert CATALOG_PATH.resolve() == DEFAULT_CATALOG_JS_PATH.resolve()


def test_viewer_finding_catalog_matches_registry() -> None:
    """Fail loudly when FINDING_REGISTRY drifts from the committed viewer catalog.

    Regenerate with:
      uv run python scripts/generate_viewer_finding_catalog.py
    """
    expected = render_viewer_finding_catalog_js(build_viewer_finding_catalog())
    assert CATALOG_PATH.is_file(), (
        f"missing {CATALOG_PATH}; run "
        "uv run python scripts/generate_viewer_finding_catalog.py"
    )
    actual = CATALOG_PATH.read_text(encoding="utf-8")
    assert actual == expected, (
        "viewer/finding-catalog.js is stale relative to FINDING_REGISTRY; "
        "regenerate with uv run python scripts/generate_viewer_finding_catalog.py"
    )


def test_viewer_finding_catalog_covers_fold_timeline_residual() -> None:
    catalog = build_viewer_finding_catalog()
    entry = catalog["findings"]["REPLAY.FOLD_TIMELINE_AUTHORITY_RESIDUAL"]
    description = entry["description"]
    assert "fold" in description.lower()
    assert "timeline" in description.lower()
