"""Denominator for the Finland 3546-work bench cohort.

Source-derived from ``data/finland/bench_corpus.csv`` (headerless
``amendment_count,work_id``): ``work_id``, ``amendment_count``.

Declared constant of metric version ``fi-bench-corpus-denominator-v1``:
``metric_version``.

Residuals, not values ``lawvm bench`` or the source CSV derives:
``query_checkpoint``, ``source_horizon``. The bench command binds no cohort
query checkpoint (``--mode official_consolidation`` is a comparison mode).
``--selection-as-of`` defaults to the current UTC date of a run, so it is
not this cohort's source horizon. ``BaseSourceHorizon`` is the Finland
base-source-set owner, not the bench cohort.
"""

from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_SOURCE = _REPO / "data" / "finland" / "bench_corpus.csv"
_MANIFEST = _REPO / "data" / "finland" / "bench_corpus_denominator_v1.csv"

_SOURCE_SHA256 = "1e42b9c1b2c30c7abe1af2cdb29c695fb5bfb2b450f0831bd85941e1563ca8c8"
_COHORT_ROW_COUNT = 3546
_METRIC_VERSION = "fi-bench-corpus-denominator-v1"
_RESIDUAL = "residual:not-derivable"

_REQUIRED_COLUMNS = (
    "work_id",
    "amendment_count",
    "query_checkpoint",
    "source_horizon",
    "metric_version",
)
_SOURCE_DERIVED_COLUMNS = ("work_id", "amendment_count")
_METRIC_VERSION_CONSTANT_COLUMNS = ("metric_version",)
_RESIDUAL_COLUMNS = ("query_checkpoint", "source_horizon")

_SCORING_COLUMN_MARKERS = ("score", "similar", "pass", "fail")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_BORROWED_HORIZONS = frozenset(
    {
        "OriginalEnactmentSourceHorizon",
        "ImportedSnapshotSourceHorizon",
        "SourceHorizonUnresolved",
        "official_consolidation",
        "legal_pit",
        "all_pit",
    }
)


def _read_rows(path: Path) -> list[list[str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


def test_source_cohort_is_the_pinned_3546_work_file() -> None:
    digest = hashlib.sha256(_SOURCE.read_bytes()).hexdigest()
    assert digest == _SOURCE_SHA256
    rows = _read_rows(_SOURCE)
    # The bench loader treats every row as data. There is no header.
    assert rows[0] == ["1", "1925/34"]
    assert rows[1] == ["1", "1963/598"]
    assert len(rows) == _COHORT_ROW_COUNT
    work_ids = [work_id for _count, work_id in rows]
    assert len(work_ids) == len(set(work_ids)) == _COHORT_ROW_COUNT
    for count, work_id in rows:
        assert count.isdecimal()
        assert work_id
        assert "," not in work_id


def test_denominator_manifest_pairs_every_source_work() -> None:
    """Pair each source work with its amendment count. Do not score it."""
    roles = (
        set(_SOURCE_DERIVED_COLUMNS),
        set(_METRIC_VERSION_CONSTANT_COLUMNS),
        set(_RESIDUAL_COLUMNS),
    )
    assert roles[0].isdisjoint(roles[1])
    assert roles[0].isdisjoint(roles[2])
    assert roles[1].isdisjoint(roles[2])
    assert roles[0] | roles[1] | roles[2] == set(_REQUIRED_COLUMNS)
    assert _METRIC_VERSION_CONSTANT_COLUMNS == ("metric_version",)
    assert _RESIDUAL_COLUMNS == ("query_checkpoint", "source_horizon")

    source_rows = _read_rows(_SOURCE)
    manifest_rows = _read_rows(_MANIFEST)
    manifest_header = manifest_rows[0]
    manifest_body = manifest_rows[1:]
    assert tuple(manifest_header) == _REQUIRED_COLUMNS
    joined = " ".join(manifest_header).lower()
    for marker in _SCORING_COLUMN_MARKERS:
        assert marker not in joined
    assert len(manifest_body) == len(source_rows) == _COHORT_ROW_COUNT

    for source, row in zip(source_rows, manifest_body, strict=True):
        count, work_id = source
        assert row == [
            work_id,
            count,
            _RESIDUAL,
            _RESIDUAL,
            _METRIC_VERSION,
        ]
        assert _DATE.search(row[2]) is None
        assert _DATE.search(row[3]) is None
        assert row[2] not in _BORROWED_HORIZONS
        assert row[3] not in _BORROWED_HORIZONS

    assert [row[0] for row in manifest_body] == [work_id for _count, work_id in source_rows]
