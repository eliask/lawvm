"""Finland corpus archive path resolution (semantic owner).

Shared by census modules and other Finland frontend readers that need the
Finlex farchive path without importing tooling.
"""
from __future__ import annotations

import os
from pathlib import Path

FINLEX_ARCHIVE_BASENAME = "finlex.farchive"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def finlex_archive_path() -> str:
    """Resolve path to the Finlex corpus archive.

    Precedence mirrors ``lawvm.corpus_store.resolve_farchive_path("finlex.farchive")``:

    1. ``LAWVM_FARCHIVE_DB`` explicit override
    2. ``LAWVM_CANONICAL_DATA_ROOT/data/finlex.farchive``
    3. ``<repo_root>/data/finlex.farchive``
    """
    explicit = os.environ.get("LAWVM_FARCHIVE_DB")
    if explicit:
        return explicit
    canonical_root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if canonical_root:
        return os.path.join(canonical_root, "data", FINLEX_ARCHIVE_BASENAME)
    return str(_repo_root() / "data" / FINLEX_ARCHIVE_BASENAME)
