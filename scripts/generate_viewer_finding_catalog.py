#!/usr/bin/env python3
"""Regenerate viewer/finding-catalog.js from FINDING_REGISTRY."""

from __future__ import annotations

import argparse
from pathlib import Path

from lawvm.tools.viewer_finding_catalog import (
    DEFAULT_CATALOG_JS_PATH,
    write_viewer_finding_catalog_js,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_CATALOG_JS_PATH,
        help="Path to write finding-catalog.js",
    )
    args = parser.parse_args()
    path = write_viewer_finding_catalog_js(args.output)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
