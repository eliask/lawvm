"""Tests for ``fi-parallel-sv-generation`` (consult-packet SV generation target census).

Exercises the 8-way universe classification and per-work generation-target rows
(primary = SV source + FI PIT + no SV PIT; secondary = FI PIT + no SV PIT + no
SV source), the amendment-chain + SV-payload accounting, determinism, parser
wiring and the ``main`` evidence-emit path over a dict-backed fake archive.
"""
from __future__ import annotations

import json
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_sv_generation as fsvg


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


def _buckets(
    fin_pits: dict[str, set[str]],
    swe_pits: dict[str, set[str]],
    fin_originals: set[str],
    swe_originals: set[str],
):
    return {
        "originals": {"fin": set(fin_originals), "swe": set(swe_originals)},
        "pits": {"fin": {k: set(v) for k, v in fin_pits.items()},
                 "swe": {k: set(v) for k, v in swe_pits.items()}},
        "attachments": {"fin": {}, "swe": {}},
        "corrigenda": {"fin": {}, "swe": {}},
    }


class _BucketsLike:
    def __init__(self, d: dict):
        self.originals = d["originals"]
        self.pits = d["pits"]
        self.attachments = d["attachments"]
        self.corrigenda = d["corrigenda"]

    def work_universe(self) -> set[str]:
        sids: set[str] = set()
        for lang in ("fin", "swe"):
            sids |= self.originals[lang]
            sids |= set(self.pits[lang])
        return sids


def _parents() -> dict[str, tuple[str, ...]]:
    return {
        "2015/1709": ("2019/1", "2020/2", "2021/3"),
        "2015/171": (),
    }


def test_primary_and_secondary_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _FakeArchive({})
    buckets = _BucketsLike(
        _buckets(
            fin_pits={
                # Primary: SV source present.
                "2015/1709": {"20151709", "20190682"},
                # Secondary: no SV source.
                "2015/171": {"20150171"},
                # Not a target: SV PIT exists too.
                "2000/1": {"20210005"},
            },
            swe_pits={"2000/1": {"20210005"}},
            fin_originals={"2015/1709", "2015/171", "2000/1"},
            swe_originals={"2015/1709", "2000/1", "2019/1", "2020/2", "2021/3"},
        )
    )
    monkeypatch.setattr(fsvg, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(fsvg, "_load_amendment_parents", _parents)
    account = fsvg.assess(archive)
    by_work = {r.work_id: r for r in account.rows}

    assert "2000/1" not in by_work  # SV PIT present -> not a target
    primary = by_work["2015/1709"]
    assert primary.target_class == "primary"
    assert primary.sv_source_present is True
    assert primary.fi_pit_count == 2
    assert primary.amendment_count == 3
    # All three amenders have SV source in this fake.
    assert primary.amendments_with_sv_payload == 3

    secondary = by_work["2015/171"]
    assert secondary.target_class == "secondary"
    assert secondary.sv_source_present is False
    assert secondary.amendment_count == 0


def test_amendment_sv_payload_accounting(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _FakeArchive({})
    buckets = _BucketsLike(
        _buckets(
            fin_pits={"2015/1709": {"20151709"}},
            swe_pits={},
            fin_originals={"2015/1709"},
            # Only 2 of 3 amenders have SV source.
            swe_originals={"2015/1709", "2019/1", "2020/2"},
        )
    )
    monkeypatch.setattr(fsvg, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(fsvg, "_load_amendment_parents", _parents)
    account = fsvg.assess(archive)
    row = account.rows[0]
    assert row.amendments_with_sv_payload == 2
    assert row.amendments_missing_sv_payload == 1


def test_universe_bucket_classification(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _FakeArchive({})
    buckets = _BucketsLike(
        _buckets(
            fin_pits={"A/1": {"1"}, "B/1": {"1"}, "C/1": {"1"}},
            swe_pits={"A/1": {"1"}},
            fin_originals={"A/1", "B/1", "C/1", "D/1"},
            swe_originals={"A/1", "D/1"},
        )
    )
    monkeypatch.setattr(fsvg, "_bucket_sources", lambda a: buckets)
    account = fsvg.assess(archive)
    ub = account.summary["universe_buckets"]
    assert ub["both_pits"] == 1  # A/1
    assert ub["fi_pit_only_no_sv_pit"] == 2  # B/1 (sv source), C/1 (no sv source)
    assert ub["no_pit_either_with_sv_source"] == 1  # D/1
    assert ub.get("no_pit_either_no_sv_source", 0) == 0


def test_determinism(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _FakeArchive({})
    buckets = _BucketsLike(
        _buckets(
            fin_pits={"2015/1709": {"20151709", "20190682"}},
            swe_pits={},
            fin_originals={"2015/1709"},
            swe_originals={"2015/1709"},
        )
    )
    monkeypatch.setattr(fsvg, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(fsvg, "_load_amendment_parents", _parents)
    a = fsvg.assess(archive)
    b = fsvg.assess(archive)
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [fsvg._row_to_dict(r) for r in a.rows] == [fsvg._row_to_dict(r) for r in b.rows]


def test_main_emits_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    archive = _FakeArchive({})
    buckets = _BucketsLike(
        _buckets(
            fin_pits={"2015/1709": {"20151709"}},
            swe_pits={},
            fin_originals={"2015/1709"},
            swe_originals={"2015/1709"},
        )
    )
    monkeypatch.setattr("lawvm.corpus_store.open_corpus_archive",
                        lambda name: (archive, Path("finlex.farchive"), "test"))
    monkeypatch.setattr(fsvg, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(fsvg, "_load_amendment_parents", _parents)
    out_dir = tmp_path / "ev"
    rc = fsvg.main(Namespace(archive=None, out_dir=str(out_dir), limit=None, json=False))
    assert rc == 0
    jsonl_path = out_dir / fsvg.JSONL_NAME
    summary_path = out_dir / fsvg.SUMMARY_NAME
    assert jsonl_path.exists() and summary_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["generation_targets"]["primary"] == 1


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-sv-generation", "--limit", "5"])
    assert args.command == "fi-parallel-sv-generation"
    assert args.limit == 5
