"""Tests for ``fi-parallel-pit-align`` (PIT-pair alignment census, Q16).

Exercises the offline PIT-pair census over a dict-backed fake farchive: shared
version-pair discovery, per-pair verdicts (exact/divergent/unreadable), work-level
all-exact aggregation, date-consolidation skew detection, determinism, parser
wiring and the ``main`` evidence-emit path. A corpus-gated ``@slow`` test covers
the real archive when ``LAWVM_CANONICAL_DATA_ROOT`` is linked.
"""
from __future__ import annotations

import json
import os
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_pit_align as fpp


class _FakeArchive:
    def __init__(self, store: dict[str, bytes]):
        self._store = store

    def get(self, locator: str) -> bytes | None:
        return self._store.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        rx = re.compile("^" + re.escape(pattern).replace("%", ".*") + "$")
        return sorted(url for url in self._store if rx.match(url))

    def close(self) -> None:
        pass


def _pit(version: str, date: str, sections: list[str] | None = None) -> bytes:
    body = ""
    if sections is not None:
        secs = "".join(f"<section><num>{n}</num><p>x</p></section>" for n in sections)
        body = f"<body><chapter><num>1</num>{secs}</chapter></body>"
    return (
        f"<akomaNtoso><act><meta>"
        f'<FRBRthis value="/akn/fi/act/statute/x/fin@{version}/"/>'
        f'<FRBRdate name="dateConsolidated" date="{date}"/>'
        f"</meta>{body}</act></akomaNtoso>"
    ).encode()


def _original(sid: str, sections: list[str]) -> bytes:
    secs = "".join(f"<section><num>{n}</num><p>x</p></section>" for n in sections)
    return f"<akomaNtoso><act><body><chapter><num>1</num>{secs}</chapter></body></act></akomaNtoso>".encode()


def _pit_archive() -> _FakeArchive:
    store: dict[str, bytes] = {
        # 2100/1 — two shared PIT versions, both exactly aligned.
        "finlex://sd-cons/2100/1/fin@20210101/main.xml": _pit("20210101", "2021-01-01", ["1", "2"]),
        "finlex://sd-cons/2100/1/swe@20210101/main.xml": _pit("20210101", "2021-01-01", ["1", "2"]),
        "finlex://sd-cons/2100/1/fin@20220101/main.xml": _pit("20220101", "2022-01-01", ["1", "2", "3"]),
        "finlex://sd-cons/2100/1/swe@20220101/main.xml": _pit("20220101", "2022-01-01", ["1", "2", "3"]),
        # 2100/2 — one shared version where the swe PIT omits section 3 -> divergent.
        "finlex://sd-cons/2100/2/fin@20210101/main.xml": _pit("20210101", "2021-01-01", ["1", "2", "3"]),
        "finlex://sd-cons/2100/2/swe@20210101/main.xml": _pit("20210101", "2021-01-01", ["1", "2"]),
        # 2100/3 — same version tag but different dateConsolidated -> skew (keeper lag).
        "finlex://sd-cons/2100/3/fin@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2100/3/swe@20210101/main.xml": _pit("20210101", "2022-02-02", ["1"]),
        # 2100/4 — swe PIT is malformed -> unreadable pair.
        "finlex://sd-cons/2100/4/fin@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2100/4/swe@20210101/main.xml": b"<akomaNtoso><act><body>",
        # originals for all of the above so they enter the work universe (shared PIT
        # discovery also works without originals, but this mirrors the real archive).
        "finlex://sd/2100/1/fin/main.xml": _original("2100/1", ["1"]),
        "finlex://sd/2100/1/swe/main.xml": _original("2100/1", ["1"]),
        "finlex://sd/2100/2/fin/main.xml": _original("2100/2", ["1"]),
        "finlex://sd/2100/2/swe/main.xml": _original("2100/2", ["1"]),
        "finlex://sd/2100/3/fin/main.xml": _original("2100/3", ["1"]),
        "finlex://sd/2100/3/swe/main.xml": _original("2100/3", ["1"]),
        "finlex://sd/2100/4/fin/main.xml": _original("2100/4", ["1"]),
        "finlex://sd/2100/4/swe/main.xml": _original("2100/4", ["1"]),
    }
    return _FakeArchive(store)


# ---------------------------------------------------------------------------
# Parser wiring
# ---------------------------------------------------------------------------


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-pit-align", "--limit", "5"])
    assert args.command == "fi-parallel-pit-align"
    assert args.limit == 5


# ---------------------------------------------------------------------------
# Per-pair verdicts + work-level aggregation
# ---------------------------------------------------------------------------


def test_per_pair_verdicts_and_work_level() -> None:
    account = fpp.assess(_pit_archive())
    by_key = {(r.work_id, r.version): r for r in account.rows}
    # 2100/1: two exact pairs -> work all-exact.
    assert by_key[("2100/1", "20210101")].align_status == "exact"
    assert by_key[("2100/1", "20220101")].align_status == "exact"
    # 2100/2: swe PIT is MISSING a whole section -> structural divergence.
    assert by_key[("2100/2", "20210101")].align_status == "structural_divergent"
    assert by_key[("2100/2", "20210101")].fi_only == 1
    # 2100/3: same version tag, same structure, different dateConsolidated -> exact + skew.
    assert by_key[("2100/3", "20210101")].align_status == "exact"
    # 2100/4: malformed swe PIT -> unreadable.
    assert by_key[("2100/4", "20210101")].align_status == "unreadable"

    st = account.summary["statuses"]
    assert st["exact"] == 3  # 2100/1 x2 + 2100/3
    assert st["structural_divergent"] == 1  # 2100/2
    assert st["unreadable"] == 1  # 2100/4
    wl = account.summary["work_level"]
    assert wl["works_all_shared_pit_versions_exact"] == 2  # 2100/1, 2100/3
    assert wl["works_some_divergence"] == 2  # 2100/2, 2100/4


def test_date_consolidation_skew_detected() -> None:
    account = fpp.assess(_pit_archive())
    by_key = {(r.work_id, r.version): r for r in account.rows}
    row = by_key[("2100/3", "20210101")]
    assert row.date_consolidated_fin == "2021-01-01"
    assert row.date_consolidated_swe == "2022-02-02"
    assert row.date_skewed is True
    assert account.summary["date_consolidation_skew"]["skewed"] == 1


def test_no_shared_pit_works_are_skipped_cleanly() -> None:
    store = {
        # a work with originals but NO shared PIT versions in either language
        "finlex://sd/2100/9/fin/main.xml": _original("2100/9", ["1"]),
        "finlex://sd/2100/9/swe/main.xml": _original("2100/9", ["1"]),
    }
    account = fpp.assess(_FakeArchive(store))
    assert account.rows == []  # no shared PIT pair -> no rows (documented, not a drop of a pair)
    assert account.summary["works_with_shared_pit"] == 0


def test_determinism() -> None:
    a = fpp.assess(_pit_archive())
    b = fpp.assess(_pit_archive())
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [fpp._row_to_dict(r) for r in a.rows] == [fpp._row_to_dict(r) for r in b.rows]


# ---------------------------------------------------------------------------
# main() emit path
# ---------------------------------------------------------------------------


def test_main_emits_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _pit_archive()
    monkeypatch.setattr(
        "lawvm.corpus_store.open_corpus_archive",
        lambda name: (fake, Path("finlex.farchive"), "test"),
    )
    out_dir = tmp_path / "ev"
    rc = fpp.main(
        Namespace(archive=None, out_dir=str(out_dir), limit=None, json=False, jurisdiction="fi")
    )
    assert rc == 0
    jsonl_path = out_dir / fpp.JSONL_NAME
    summary_path = out_dir / fpp.SUMMARY_NAME
    assert jsonl_path.exists() and summary_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 5  # 2100/1 x2 + 2100/2 + 2100/3 + 2100/4
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["schema"] == fpp.SCHEMA
    assert summary["pit_pair_count"] == 5


# ---------------------------------------------------------------------------
# Corpus-gated real-archive smoke
# ---------------------------------------------------------------------------


def _canonical_corpus_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return False
    return (Path(root) / "data" / "finlex.farchive").exists()


@pytest.mark.skipif(not _canonical_corpus_available(), reason="canonical finlex.farchive not linked")
@pytest.mark.slow
def test_real_archive_smoke() -> None:
    from lawvm.corpus_store import open_corpus_archive

    archive, _path, _rule = open_corpus_archive("finlex.farchive")
    try:
        account = fpp.assess(archive, limit=3000)
    finally:
        archive.close()
    s = account.summary
    assert s["work_count"] == 3000
    assert s["works_with_shared_pit"] > 100
    assert s["pit_pair_count"] >= s["works_with_shared_pit"]
    # The majority of shared PIT pairs should align exactly (originals rate ~90%).
    analyzable = sum(
        s["statuses"][k] for k in ("exact", "divergent", "structural_divergent", "normalization_collision")
    )
    assert s["statuses"]["exact"] / analyzable > 0.5
