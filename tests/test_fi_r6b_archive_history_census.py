"""Bounded read-only census for the real FI archive-history owner boundary."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def _canonical_farchive() -> Path:
    configured_root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    root = Path(configured_root) if configured_root else Path(__file__).resolve().parents[1]
    return root / "data" / "finlex.farchive"


_ARCHIVE = _canonical_farchive()


@pytest.mark.skipif(not _ARCHIVE.exists(), reason="canonical Finlex farchive is unavailable")
def test_real_fi_work_rows_have_observed_spans_but_no_closed_revision_owner() -> None:
    """The archive exposes current local spans, not a keeper-current history."""

    from farchive import Farchive

    archive = Farchive(str(_ARCHIVE), readonly=True)
    try:
        expected = {
            "2026/87": "finlex://sd/2026/87/fin/main.xml",
            "2023/127": "finlex://sd/2023/127/fin/main.xml",
        }
        for work_id, locator in expected.items():
            spans = archive.history(locator)
            assert spans, f"{work_id} must have an observed archive span"
            current = archive.resolve(locator)
            assert current is not None
            assert current.locator == locator
            assert current.observed_until is None
            assert current.observed_from <= current.last_confirmed_at
            assert current.observation_count >= 1
            metadata = current.last_metadata
            assert metadata is not None
            assert metadata.get("source_surface") == "statute-zip"
            assert metadata.get("entry_name", "").endswith("/main.xml")
    finally:
        archive.close()
