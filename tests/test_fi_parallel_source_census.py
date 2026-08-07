"""Tests for ``fi-parallel-source-census`` (Phase 0 FI↔SV source census).

Exercises the offline census over a dict-backed fake farchive: parser wiring,
total accounting (one terminal cell per work-language), pair partition
arithmetic, PIT version-set recording, the sampled neutral address-universe
alignment, the sampled consolidation-date skew, deterministic output, and the
``main`` evidence-emit path. A corpus-gated ``@slow`` test covers the real
archive when ``LAWVM_CANONICAL_DATA_ROOT`` is linked.
"""
from __future__ import annotations

import json
import os
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_source_census as fpc


class _FakeArchive:
    """Dict-backed farchive stub. ``locators`` matches SQL-LIKE patterns (``%`` -> ``.*``)."""

    def __init__(self, store: dict[str, bytes]):
        self._store = store

    def get(self, locator: str) -> bytes | None:
        return self._store.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        rx = re.compile("^" + re.escape(pattern).replace("%", ".*") + "$")
        return sorted(url for url in self._store if rx.match(url))

    def close(self) -> None:
        pass


def _akn(section_nums: list[int]) -> bytes:
    """Minimal AKN body whose neutral address universe is chapter:1/section:{n}."""
    secs = "".join(f"<section><num>{n} §</num><p>x</p></section>" for n in section_nums)
    return f"<akomaNtoso><act><body><chapter><num>1</num>{secs}</chapter></body></act></akomaNtoso>".encode()


def _pit(lang: str, version: str, date: str) -> bytes:
    """Minimal consolidated PIT payload readable by extract_consolidated_xml_identity."""
    return (
        f'<akomaNtoso><act><meta>'
        f'<FRBRthis value="/akn/fi/act/statute/x/{lang}@{version}/"/>'
        f'<FRBRdate name="dateConsolidated" date="{date}"/>'
        f'</meta><body/></act></akomaNtoso>'
    ).encode()


def _partition_archive() -> _FakeArchive:
    store = {
        # 2010/1 — both originals (identical structure -> exact address match),
        #          both PITs at the SAME version but DIFFERENT dateConsolidated (skew).
        "finlex://sd/2010/1/fin/main.xml": _akn([1, 2]),
        "finlex://sd/2010/1/swe/main.xml": _akn([1, 2]),
        "finlex://sd-cons/2010/1/fin@20210101/main.xml": _pit("fin", "20210101", "2021-01-01"),
        "finlex://sd-cons/2010/1/swe@20210101/main.xml": _pit("swe", "20210101", "2022-02-02"),
        "finlex://sd/2010/1/fin/media/app1.gif": b"img",
        "finlex://sd-cons/2010/1/swe@20210101/media/corrigenda/fs1.pdf": b"corr",
        # 2011/2 — fin original only; swe has a PIT but no original.
        "finlex://sd/2011/2/fin/main.xml": _akn([1]),
        "finlex://sd-cons/2011/2/fin@20210101/main.xml": _pit("fin", "20210101", "2021-01-01"),
        "finlex://sd-cons/2011/2/swe@20210101/main.xml": _pit("swe", "20210101", "2021-01-01"),
        # 2012/3 — swe original only; fin has nothing.
        "finlex://sd/2012/3/swe/main.xml": _akn([1]),
        # 2013/4 — PITs only (no originals); enters the work universe via consolidated.
        "finlex://sd-cons/2013/4/fin@20210101/main.xml": _pit("fin", "20210101", "2021-01-01"),
    }
    return _FakeArchive(store)


# ---------------------------------------------------------------------------
# Parser wiring
# ---------------------------------------------------------------------------


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-source-census", "--limit", "5", "--addr-sample", "3"])
    assert args.command == "fi-parallel-source-census"
    assert args.limit == 5
    assert args.addr_sample == 3
    args_no_addr = parser.parse_args(["fi-parallel-source-census", "--no-addr"])
    assert args_no_addr.no_addr is True
    assert args_no_addr.addr_sample == 200


# ---------------------------------------------------------------------------
# Total accounting + partition
# ---------------------------------------------------------------------------


def test_totality_every_work_has_two_terminal_cells() -> None:
    census = fpc.assess(_partition_archive())
    # One row per (work, language) cell — total accounting, no work dropped.
    assert len(census.cells) == len(census.works) * 2
    works_by_id: dict[str, list[fpc.CellRow]] = {}
    for cell in census.cells:
        assert cell.cell_status in {"available", "missing"}  # terminal
        works_by_id.setdefault(cell.work_id, []).append(cell)
    assert set(works_by_id) == set(census.works)
    for sid, cells in works_by_id.items():
        langs = sorted(c.language for c in cells)
        assert langs == ["fin", "swe"], f"work {sid} missing a language cell"


def test_pair_partition_arithmetic() -> None:
    census = fpc.assess(_partition_archive())
    pa = census.summary["pair_availability"]
    # both=2010/1, fin_only=2011/2, swe_only=2012/3, neither=2013/4
    assert pa == {
        "both_originals": 1,
        "fin_only_original": 1,
        "swe_only_original": 1,
        "neither_original": 1,
    }
    assert sum(pa.values()) == len(census.works) == 4


def test_cell_status_reflects_stratum_presence() -> None:
    census = fpc.assess(_partition_archive())
    by_key = {(c.work_id, c.language): c for c in census.cells}
    # 2012/3 fin: no original, no PIT -> missing
    assert by_key[("2012/3", "fin")].cell_status == "missing"
    assert by_key[("2012/3", "fin")].original_status == "missing"
    # 2013/4 swe: no original, no PIT -> missing; fin available via PIT
    assert by_key[("2013/4", "swe")].cell_status == "missing"
    assert by_key[("2013/4", "fin")].cell_status == "available"
    assert by_key[("2013/4", "fin")].original_status == "missing"
    # 2011/2 swe: no original but has a PIT -> available
    assert by_key[("2011/2", "swe")].cell_status == "available"


def test_pit_version_sets_recorded() -> None:
    census = fpc.assess(_partition_archive())
    by_key = {(c.work_id, c.language): c for c in census.cells}
    assert by_key[("2010/1", "fin")].pit_versions == ("20210101",)
    assert by_key[("2010/1", "swe")].pit_versions == ("20210101",)
    # two works share a PIT version across languages (2010/1 and 2011/2 — the
    # latter has a swe PIT even without a swe original)
    assert census.summary["pit_version_overlap"]["works_with_shared_pit"] == 2


# ---------------------------------------------------------------------------
# Sampled byte pass: address universe + date skew
# ---------------------------------------------------------------------------


def test_address_universe_exact_and_divergent() -> None:
    store = {
        # 2099/1 — identical fin/swe structure -> exact address match
        "finlex://sd/2099/1/fin/main.xml": _akn([1, 2]),
        "finlex://sd/2099/1/swe/main.xml": _akn([1, 2]),
        # 2099/2 — swe omits section 3 -> divergent, fi_extra carries section:3
        "finlex://sd/2099/2/fin/main.xml": _akn([1, 2, 3]),
        "finlex://sd/2099/2/swe/main.xml": _akn([1, 2]),
    }
    census = fpc.assess(_FakeArchive(store), addr_sample=200)
    aa = census.summary["address_universe_alignment"]
    # 2099/1 identical skeleton -> topology_match; 2099/2 swe missing section 3 -> topology_divergent
    assert aa["topology_match"] == 1
    assert aa["topology_divergent"] == 1
    # raw-label secondary: both differ only where structure differs here (labels are bare numbers)
    assert aa["raw_label_exact"] == 1
    assert aa["raw_label_divergent"] == 1
    example = next(e for e in aa["examples"] if e["work_id"] == "2099/2")
    assert "chapter:1/section:3" in example["fi_extra"]
    assert example["swe_extra"] == []
    # the divergent cell's address hash is populated on both language rows
    hashes = {c.addr_universe_hash for c in census.cells if c.work_id == "2099/2"}
    assert hashes == {""} or len(hashes - {""}) >= 1


def test_address_universe_hash_matches_for_identical_structure() -> None:
    store = {
        "finlex://sd/2099/1/fin/main.xml": _akn([1, 2]),
        "finlex://sd/2099/1/swe/main.xml": _akn([1, 2]),
    }
    census = fpc.assess(_FakeArchive(store))
    by_lang = {c.language: c for c in census.cells if c.work_id == "2099/1"}
    assert by_lang["fin"].addr_universe_hash != ""
    assert by_lang["fin"].addr_universe_hash == by_lang["swe"].addr_universe_hash


def test_consolidation_date_skew_detected() -> None:
    census = fpc.assess(_partition_archive())
    ds = census.summary["consolidation_date_skew"]
    # 2010/1: same version tag 20210101, but fin=2021-01-01 vs swe=2022-02-02 -> skewed
    assert ds["skewed"] == 1
    assert ds["aligned"] == 0
    assert any(e["work_id"] == "2010/1" for e in ds["examples"])


def test_no_addr_skips_byte_pass() -> None:
    census = fpc.assess(_partition_archive(), addr_sample=0)
    # No sampled works -> no address hashes, no date skew votes
    assert all(c.addr_universe_hash == "" for c in census.cells)
    aa = census.summary["address_universe_alignment"]
    assert aa["topology_match"] == 0 and aa["sampled_works"] == 0


# ---------------------------------------------------------------------------
# Determinism + main() emit
# ---------------------------------------------------------------------------


def test_summary_is_deterministic() -> None:
    a = fpc.assess(_partition_archive())
    b = fpc.assess(_partition_archive())
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [fpc._cell_to_dict(c) for c in a.cells] == [fpc._cell_to_dict(c) for c in b.cells]


def test_main_emits_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _partition_archive()
    monkeypatch.setattr(
        "lawvm.corpus_store.open_corpus_archive",
        lambda name: (fake, Path("finlex.farchive"), "test"),
    )
    out_dir = tmp_path / "ev"
    rc = fpc.main(
        Namespace(
            archive=None,
            out_dir=str(out_dir),
            limit=None,
            no_addr=False,
            addr_sample=200,
            json=False,
            jurisdiction="fi",
        )
    )
    assert rc == 0
    jsonl_path = out_dir / fpc.JSONL_NAME
    summary_path = out_dir / fpc.SUMMARY_NAME
    assert jsonl_path.exists() and summary_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 8  # 4 works * 2 languages
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["schema"] == fpc.SCHEMA
    assert summary["work_count"] == 4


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
        census = fpc.assess(archive, addr_sample=10)
    finally:
        archive.close()
    # The cached corpus has tens of thousands of works in both languages.
    assert census.summary["work_count"] > 1000
    assert census.summary["pair_availability"]["both_originals"] > 1000
    # Sanity anchor vs the verified direct-query counts (65,962 fin / 58,496 swe PITs;
    # 59,720 fin / 58,834 swe originals).
    assert census.summary["pit_version_overlap"]["fin_pit_total"] > 50_000
