"""Tests for ``fi-parallel-observed-pits`` (Rail A observed PIT state inventory).

Exercises the offline observed-PIT inventory over a dict-backed fake farchive:
per-(work, language, version) source-hashed state rows, version-classification
(shared / fin_only / swe_only), shared-version alignment verdicts, the
latest_for_language flag, the ObservedStateDelta precursor, determinism, parser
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

from lawvm.tools import cli, fi_parallel_observed_pits as fpo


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


def _pit_archive() -> _FakeArchive:
    store: dict[str, bytes] = {
        # 2200/1 — two shared versions (both languages), one exact + one where the
        #          swe PIT adds a section -> divergent; second version is latest.
        "finlex://sd-cons/2200/1/fin@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2200/1/swe@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2200/1/fin@20220101/main.xml": _pit("20220101", "2022-01-01", ["1", "2"]),
        "finlex://sd-cons/2200/1/swe@20220101/main.xml": _pit("20220101", "2022-01-01", ["1", "2"]),
        # 2200/2 — swe-only version 2023 (keeper skew: no fin counterpart) + a shared one.
        "finlex://sd-cons/2200/2/fin@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2200/2/swe@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2200/2/swe@20230101/main.xml": _pit("20230101", "2023-01-01", ["1", "2"]),
        # 2200/3 — fin-only version 2023 (reverse skew).
        "finlex://sd-cons/2200/3/fin@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2200/3/swe@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2200/3/fin@20230101/main.xml": _pit("20230101", "2023-01-01", ["1", "2"]),
        # 2200/4 — swe PIT malformed -> unreadable state.
        "finlex://sd-cons/2200/4/fin@20210101/main.xml": _pit("20210101", "2021-01-01", ["1"]),
        "finlex://sd-cons/2200/4/swe@20210101/main.xml": b"<akomaNtoso><act><body>",
    }
    return _FakeArchive(store)


# ---------------------------------------------------------------------------
# Parser wiring
# ---------------------------------------------------------------------------


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-observed-pits", "--limit", "5"])
    assert args.command == "fi-parallel-observed-pits"
    assert args.limit == 5


# ---------------------------------------------------------------------------
# Per-state rows + classification
# ---------------------------------------------------------------------------


def test_state_rows_and_version_classification() -> None:
    inventory = fpo.assess(_pit_archive())
    by_key = {(r.work_id, r.language, r.version): r for r in inventory.rows}
    # 2200/1: both versions shared; 20220101 is the latest for each language.
    assert by_key[("2200/1", "fin", "20210101")].version_class == "shared"
    assert by_key[("2200/1", "fin", "20220101")].latest_for_language is True
    assert by_key[("2200/1", "fin", "20210101")].latest_for_language is False
    assert by_key[("2200/1", "swe", "20220101")].alignment_verdict == "exact"
    # source hash is the full sha256 and non-empty for available states
    assert len(by_key[("2200/1", "fin", "20210101")].sha256) == 64
    assert by_key[("2200/1", "fin", "20210101")].history_status == fpo.VERSIONED_OBSERVED
    # 2200/2: swe version 2023 is swe_only (keeper skew) and latest for swe.
    assert by_key[("2200/2", "swe", "20230101")].version_class == "swe_only"
    assert by_key[("2200/2", "swe", "20230101")].alignment_verdict is None
    assert by_key[("2200/2", "swe", "20230101")].latest_for_language is True
    # 2200/3: fin version 2023 is fin_only.
    assert by_key[("2200/3", "fin", "20230101")].version_class == "fin_only"
    # 2200/4: unreadable swe state.
    assert by_key[("2200/4", "swe", "20210101")].state_status == "unreadable"
    assert by_key[("2200/4", "swe", "20210101")].sha256 == ""

    s = inventory.summary
    vc = s["version_classification"]
    assert vc["fin_shared"] == 5  # 2200/1 x2 + 2200/2 + 2200/3 + 2200/4
    assert vc["swe_only"] == 1  # 2200/2 swe 20230101
    assert vc["fin_only"] == 1  # 2200/3 fin 20230101
    assert s["coverage"]["works_with_sv_only_version_skew"] == 1  # 2200/2
    assert s["alignment_verdicts_shared"]["exact"] >= 1


def test_observed_state_delta_detected() -> None:
    inventory = fpo.assess(_pit_archive())
    # 2200/1 has two SV versions with different address universes (["1"] vs ["1","2"])
    assert inventory.summary["observed_state_delta"]["works_with_sv_structure_change_across_versions"] >= 1


def test_determinism() -> None:
    a = fpo.assess(_pit_archive())
    b = fpo.assess(_pit_archive())
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [fpo._row_to_dict(r) for r in a.rows] == [fpo._row_to_dict(r) for r in b.rows]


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
    rc = fpo.main(
        Namespace(archive=None, out_dir=str(out_dir), limit=None, json=False, jurisdiction="fi")
    )
    assert rc == 0
    jsonl_path = out_dir / fpo.JSONL_NAME
    summary_path = out_dir / fpo.SUMMARY_NAME
    assert jsonl_path.exists() and summary_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    # 2200/1: 4 states, 2200/2: 3, 2200/3: 3, 2200/4: 2
    assert len(rows) == 12
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["schema"] == fpo.SCHEMA
    assert summary["state_count"] == 12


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
    from lawvm.tools.fi_parallel_source_census import _bucket_sources

    archive, _path, _rule = open_corpus_archive("finlex.farchive")
    try:
        # Target works that actually have PITs (a lexicographic prefix is ancient
        # and PIT-sparse); scope to a deterministic PIT-bearing subset.
        buckets = _bucket_sources(archive)
        with_pits = sorted(s for s in buckets.work_universe() if buckets.pits["swe"].get(s))
        inventory = fpo.assess(archive, works=with_pits[:1500])
    finally:
        archive.close()
    s = inventory.summary
    assert s["state_count"] > 1000
    assert s["per_language"]["swe"]["states"] > 0
    assert s["per_language"]["fin"]["states"] > 0
    assert s["history_status"] == fpo.VERSIONED_OBSERVED
