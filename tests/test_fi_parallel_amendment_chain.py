"""Tests for ``fi-parallel-amendment-chain`` (amendment-chain binding census, QA1 4B).

Exercises the offline amendment-chain census over a dict-backed fake farchive:
amendment-act detection via the enactingClause formula, SV source availability,
per-amender payload-alignment verdicts, involvement counts, determinism, parser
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

from lawvm.tools import cli, fi_parallel_amendment_chain as fac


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


def _amender(sections: list[str], lang: str = "fin") -> bytes:
    secs = "".join(f"<section><num>{n}</num><p>x</p></section>" for n in sections)
    return (
        "<akomaNtoso><act><meta><identification><FRBRwork>"
        '<docTitle>Laki esimerkkilain 1 §:n muuttamisesta</docTitle>'
        "</FRBRwork></identification></meta>"
        f"<body><chapter><num>1</num>{secs}</chapter></body></act></akomaNtoso>"
    ).encode()


def _non_amender() -> bytes:
    return (
        "<akomaNtoso><act><meta><identification><FRBRwork>"
        '<docTitle>Esimerkkilaki</docTitle>'
        "</FRBRwork></identification></meta><body>"
        "<chapter><num>1</num><section><num>1</num><p>x</p></section></chapter>"
        "</body></act></akomaNtoso>"
    ).encode()


def _chain_archive() -> _FakeArchive:
    store: dict[str, bytes] = {
        # 2150/1 — amendment act, both originals, payloads align exactly.
        "finlex://sd/2150/1/fin/main.xml": _amender(["1", "2"]),
        "finlex://sd/2150/1/swe/main.xml": _amender(["1.", "2."], lang="swe"),
        # 2150/2 — amendment act, fin only (no SV original).
        "finlex://sd/2150/2/fin/main.xml": _amender(["1"]),
        # 2150/3 — amendment act, both originals, swe missing payload section -> divergent.
        "finlex://sd/2150/3/fin/main.xml": _amender(["1", "2"]),
        "finlex://sd/2150/3/swe/main.xml": _amender(["1"]),
        # 2150/4 — NOT an amendment act (no enacting clause) -> not detected.
        "finlex://sd/2150/4/fin/main.xml": _non_amender(),
        "finlex://sd/2150/4/swe/main.xml": _non_amender(),
        # 2150/5 — amendment act, both originals, malformed swe -> unreadable.
        "finlex://sd/2150/5/fin/main.xml": _amender(["1"]),
        "finlex://sd/2150/5/swe/main.xml": b"<akomaNtoso><act><body>",
    }
    return _FakeArchive(store)


# ---------------------------------------------------------------------------
# Parser wiring + detection
# ---------------------------------------------------------------------------


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-amendment-chain", "--limit", "5"])
    assert args.command == "fi-parallel-amendment-chain"
    assert args.limit == 5


def test_has_enacting_clause_detection() -> None:
    assert fac._is_amendment_act(_amender(["1"])) is True
    assert fac._is_amendment_act(_non_amender()) is False
    assert fac._is_amendment_act(b"<akomaNtoso><act><body>") is False  # unreadable


# ---------------------------------------------------------------------------
# Per-amender verdicts + source availability
# ---------------------------------------------------------------------------


def test_amender_detection_and_verdicts() -> None:
    account = fac.assess(_chain_archive())
    by_id = {r.work_id: r for r in account.rows}
    assert set(by_id) == {"2150/1", "2150/2", "2150/3", "2150/5"}  # 2150/4 not an amender
    assert by_id["2150/1"].align_status == "exact"
    assert by_id["2150/1"].has_sv_original is True
    assert by_id["2150/2"].align_status == "amender_no_sv_original"
    assert by_id["2150/2"].has_sv_original is False
    assert by_id["2150/3"].align_status == "structural_divergent"
    assert by_id["2150/5"].align_status == "unreadable"

    s = account.summary
    assert s["amendment_acts_detected"] == 4
    assert s["amenders_with_sv_original"] == 3
    assert s["amenders_without_sv_original"] == 1
    assert s["rates"]["sv_source_availability"] == 0.75
    assert s["statuses"]["exact"] == 1
    assert s["statuses"]["structural_divergent"] == 1
    assert s["statuses"]["unreadable"] == 1


def test_non_amenders_are_not_counted() -> None:
    store = {
        "finlex://sd/2150/4/fin/main.xml": _non_amender(),
        "finlex://sd/2150/4/swe/main.xml": _non_amender(),
    }
    account = fac.assess(_FakeArchive(store))
    assert account.rows == []
    assert account.summary["amendment_acts_detected"] == 0
    assert account.summary["fin_originals_scanned"] == 1


def test_determinism() -> None:
    a = fac.assess(_chain_archive())
    b = fac.assess(_chain_archive())
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [fac._row_to_dict(r) for r in a.rows] == [fac._row_to_dict(r) for r in b.rows]


# ---------------------------------------------------------------------------
# main() emit path
# ---------------------------------------------------------------------------


def test_main_emits_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _chain_archive()
    monkeypatch.setattr(
        "lawvm.corpus_store.open_corpus_archive",
        lambda name: (fake, Path("finlex.farchive"), "test"),
    )
    out_dir = tmp_path / "ev"
    rc = fac.main(
        Namespace(archive=None, out_dir=str(out_dir), limit=None, json=False, jurisdiction="fi")
    )
    assert rc == 0
    jsonl_path = out_dir / fac.JSONL_NAME
    summary_path = out_dir / fac.SUMMARY_NAME
    assert jsonl_path.exists() and summary_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 4
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["schema"] == fac.SCHEMA
    assert summary["amendment_acts_detected"] == 4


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
        # Target a deterministic subset of works WITH a Finnish original (amendment
        # acts are detected from the fin title); a lexicographic prefix is dominated
        # by ancient works that lack a fin original and would report near-zero.
        buckets = _bucket_sources(archive)
        fin_orig = sorted(s for s in buckets.work_universe() if s in buckets.originals["fin"])
        account = fac.assess(archive, works=fin_orig[:3000])
    finally:
        archive.close()
    s = account.summary
    assert s["fin_originals_scanned"] == 3000
    # Amendment acts exist among modern fin-original works and most have SV originals.
    assert s["amendment_acts_detected"] > 200
    assert s["rates"]["sv_source_availability"] > 0.5
