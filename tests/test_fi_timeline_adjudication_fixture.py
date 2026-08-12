"""Keep pinned Finland timeline adjudications exact and reviewable."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from lawvm.corpus_store import resolve_farchive_path


_FIXTURE = Path(__file__).parent / "data" / "fi_timeline_adjudications_2026-08-12.json"
_FINLEX_ARCHIVE = resolve_farchive_path("finlex.farchive")[0]
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _load_fixture() -> dict[str, Any]:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def test_fixture_has_unique_identity_rows_and_typed_dispositions() -> None:
    data = _load_fixture()
    assert data["schema"] == "lawvm.fi.timeline_adjudication.v1"
    rows = data["rows"]
    assert isinstance(rows, list)
    assert {row["statute_id"] for row in rows} == {"1990/1247", "2002/1126"}

    for row in rows:
        assert row["classification"] == "oracle_suspect"
        assert row["oracle_locator"].startswith("finlex://sd-cons/")
        assert _SHA256_RE.fullmatch(row["oracle_manifestation_sha256"])
        assert row["amendment_id"]
        assert row["amendment_effective"] > row["oracle_cutoff"]
        assert row["witness_test"].startswith("test_")
        assert row["replay_witness"]
        assert row["oracle_witness"]


@pytest.mark.skipif(
    not _FINLEX_ARCHIVE.exists(),
    reason="canonical Finlex archive is unavailable",
)
@pytest.mark.parametrize("statute_id", ("1990/1247", "2002/1126"))
def test_fixture_matches_pinned_finlex_artifact_identity(statute_id: str) -> None:
    """The dossier's locator, embedded version, cutoff and bytes stay exact."""
    from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
    from lawvm.finland.corpus import (
        get_consolidated_oracle_inspection,
        get_ground_truth_bytes,
    )

    row = next(row for row in _load_fixture()["rows"] if row["statute_id"] == statute_id)
    selector = ConsolidatedArtifactSelector.exact_embedded_version(row["oracle_version"])
    inspection = get_consolidated_oracle_inspection(statute_id, selector=selector)
    oracle_bytes = get_ground_truth_bytes(statute_id, selector=selector)

    assert inspection.locator == row["oracle_locator"]
    assert inspection.version_tag == row["oracle_version"]
    assert str(inspection.cutoff_date) == row["oracle_cutoff"]
    assert oracle_bytes is not None
    assert hashlib.sha256(oracle_bytes).hexdigest() == row["oracle_manifestation_sha256"]
