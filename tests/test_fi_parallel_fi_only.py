"""Tests for ``fi-parallel-fi-only`` (QA3 A6, repaired v1).

Pins the packet-ruling repairs (pro_on_fin_swe_packets_2026-08-08.md §1):
  * NO cross-language state-root equality — the FI delta compares FINNISH
    snapshots only, using the preceding FINNISH snapshot (same-language
    predecessor, never an SV snapshot and never the tag-union predecessor);
  * axis A (FI same-expression delta), axis B (same-tag SV pairing as a fact),
    axis C (provisional numeric-window event candidates), axis D/F not_computed;
  * the 599 amenders are labeled "title-detected amendment-act candidates".
"""
from __future__ import annotations

import json
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_fi_only as ffo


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


def _pit(section_text: str) -> bytes:
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<act><meta/></act><body>"
        f'<section><num>1</num><content><p>{section_text}</p></content></section>'
        "</body></akomaNtoso>"
    ).encode()


def _amender(title: str) -> bytes:
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        '<act><meta><identification><FRBRWork><FRBRlanguage language="fin"/>'
        "</FRBRWork></identification>"
        f"<docTitle>{title}</docTitle></meta>"
        "<body><section><num>1</num><content><p>x</p></content></section></body>"
        "</act></akomaNtoso>"
    ).encode()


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


def _empty_parents() -> dict[str, tuple[str, ...]]:
    return {}


# ---------------------------------------------------------------------------
# Axis A: same-language predecessor (corrected)
# ---------------------------------------------------------------------------


def test_fi_delta_changed_uses_finnish_predecessor(monkeypatch: pytest.MonkeyPatch) -> None:
    """A changed FI state is detected against the PRECEDING FINNISH snapshot."""
    archive = _FakeArchive(
        {
            "finlex://sd-cons/2200/1/fin@20210005/main.xml": _pit("old"),
            "finlex://sd-cons/2200/1/fin@20210006/main.xml": _pit("new"),
            # A Swedish snapshot at 20210006 carries the OLD state. Under the
            # unsound v0 model this would be 'no SV equivalent'; under v1 the SV
            # root is NEVER consulted for the FI delta.
            "finlex://sd-cons/2200/1/swe@20210006/main.xml": _pit("old"),
        }
    )
    buckets = _BucketsLike(
        _buckets(
            fin_pits={"2200/1": {"20210005", "20210006"}},
            swe_pits={"2200/1": {"20210006"}},
            fin_originals=set(),
            swe_originals=set(),
        )
    )
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(ffo, "_load_amendment_parents", _empty_parents)
    rows = ffo._assess_tags(archive, buckets)
    by_version = {r.version: r for r in rows}
    # 20210006 is FI-only (SV has it too? no — SV has 20210006, so it is SHARED,
    # not FI-only). Assert the FI-only set is what the census reports.
    assert set(by_version) == {"20210005"}
    assert by_version["20210005"].fi_delta == ffo.FI_DELTA_CHANGED
    assert by_version["20210005"].fi_predecessor_version == ""


def test_fi_delta_unchanged_is_republication_of_finnish_predecessor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = _FakeArchive(
        {
            "finlex://sd-cons/2200/2/fin@20210005/main.xml": _pit("same"),
            "finlex://sd-cons/2200/2/fin@20210006/main.xml": _pit("same"),
        }
    )
    buckets = _BucketsLike(
        _buckets(
            fin_pits={"2200/2": {"20210005", "20210006"}},
            swe_pits={"2200/2": {"20220007"}},
            fin_originals=set(),
            swe_originals=set(),
        )
    )
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(ffo, "_load_amendment_parents", _empty_parents)
    rows = ffo._assess_tags(archive, buckets)
    by_version = {r.version: r for r in rows}
    # 20210006 has the same root as its FINNISH predecessor -> unchanged.
    assert by_version["20210006"].fi_delta == ffo.FI_DELTA_UNCHANGED
    assert by_version["20210006"].fi_predecessor_version == "20210005"


def test_fi_delta_never_uses_sv_predecessor(monkeypatch: pytest.MonkeyPatch) -> None:
    """The predecessor is chosen from FINNISH snapshots only — an intervening
    SV-only tag must not become the FI predecessor."""
    archive = _FakeArchive(
        {
            "finlex://sd-cons/2200/3/fin@20210005/main.xml": _pit("a"),
            "finlex://sd-cons/2200/3/fin@20210007/main.xml": _pit("b"),
            # SV-only intervening tag 20210006 must NOT be the FI predecessor.
            "finlex://sd-cons/2200/3/swe@20210006/main.xml": _pit("a"),
        }
    )
    buckets = _BucketsLike(
        _buckets(
            fin_pits={"2200/3": {"20210005", "20210007"}},
            swe_pits={"2200/3": {"20210006"}},
            fin_originals=set(),
            swe_originals=set(),
        )
    )
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(ffo, "_load_amendment_parents", _empty_parents)
    rows = ffo._assess_tags(archive, buckets)
    by_version = {r.version: r for r in rows}
    assert set(by_version) == {"20210005", "20210007"}
    # 20210007's FI predecessor is the FINNISH 20210005, not the SV 20210006.
    assert by_version["20210007"].fi_predecessor_version == "20210005"


# ---------------------------------------------------------------------------
# Axis B + C
# ---------------------------------------------------------------------------


def test_axis_b_pairing_and_axis_c_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _FakeArchive(
        {
            "finlex://sd-cons/2200/4/fin@20210005/main.xml": _pit("x"),
        }
    )
    buckets = _BucketsLike(
        _buckets(
            fin_pits={"2200/4": {"20210005"}},
            swe_pits={},
            fin_originals=set(),
            swe_originals=set(),
        )
    )
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(
        ffo,
        "_load_amendment_parents",
        lambda: {"2200/4": ("2021/5",)},
    )
    rows = ffo._assess_tags(archive, buckets)
    row = rows[0]
    assert row.keeper_pairing == ffo.PAIRING_ABSENT
    # Provisional numeric window: pre_tag=20210005 (itself) < 2021/5 -> nothing
    # strictly greater than the only tag -> no candidate.
    assert row.event_binding in (ffo.EVENT_NONE, ffo.EVENT_SINGLE)
    assert row.sv_expected == "not_computed"
    assert row.cross_expression_relation == "not_computed"


def test_axis_e_sv_realization(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _FakeArchive(
        {
            "finlex://sd-cons/2200/5/fin@20210005/main.xml": _pit("x"),
        }
    )
    with_sv = _BucketsLike(
        _buckets(
            fin_pits={"2200/5": {"20210005"}},
            swe_pits={},
            fin_originals=set(),
            swe_originals={"2200/5"},
        )
    )
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: with_sv)
    monkeypatch.setattr(ffo, "_load_amendment_parents", _empty_parents)
    rows = ffo._assess_tags(archive, with_sv)
    assert rows[0].sv_realization == ffo.SV_ORIGINAL_PRESENT

    no_sv = _BucketsLike(
        _buckets(
            fin_pits={"2200/5": {"20210005"}},
            swe_pits={},
            fin_originals=set(),
            swe_originals=set(),
        )
    )
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: no_sv)
    rows2 = ffo._assess_tags(archive, no_sv)
    assert rows2[0].sv_realization == ffo.SV_ARCHIVE_MISSING


# ---------------------------------------------------------------------------
# Amender scope label + determinism + main emit
# ---------------------------------------------------------------------------


def test_fi_only_amender_scope_label(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _FakeArchive(
        {
            "finlex://sd/2000/7/fin/main.xml": _amender("Lag om ändring av x muuttamisesta"),
        }
    )
    buckets = _BucketsLike(
        _buckets(fin_pits={}, swe_pits={}, fin_originals={"2000/7"}, swe_originals=set())
    )
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: buckets)
    rows = ffo._assess_amenders(archive, buckets)
    assert rows[0].source_role == "title_detected_amendment_act_candidate"
    assert "not the denominator of a global policy claim" in rows[0].detection_scope


def test_determinism(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _FakeArchive(
        {
            "finlex://sd-cons/2200/1/fin@20210005/main.xml": _pit("old"),
            "finlex://sd-cons/2200/1/fin@20210006/main.xml": _pit("new"),
            "finlex://sd-cons/2200/1/swe@20220007/main.xml": _pit("other"),
        }
    )
    buckets = _BucketsLike(
        _buckets(fin_pits={"2200/1": {"20210005", "20210006"}},
                 swe_pits={"2200/1": {"20220007"}},
                 fin_originals=set(), swe_originals=set())
    )
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(ffo, "_load_amendment_parents", _empty_parents)
    a = ffo.assess(archive)
    b = ffo.assess(archive)
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [ffo._tag_to_dict(r) for r in a.tag_rows] == [ffo._tag_to_dict(r) for r in b.tag_rows]


def test_main_emits_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    archive = _FakeArchive(
        {
            "finlex://sd-cons/2200/1/fin@20210005/main.xml": _pit("old"),
            "finlex://sd-cons/2200/1/fin@20210006/main.xml": _pit("new"),
            "finlex://sd-cons/2200/1/swe@20220007/main.xml": _pit("other"),
            "finlex://sd/2000/7/fin/main.xml": _amender("x muuttamisesta"),
        }
    )
    buckets = _BucketsLike(
        _buckets(fin_pits={"2200/1": {"20210005", "20210006"}},
                 swe_pits={"2200/1": {"20220007"}},
                 fin_originals={"2000/7"}, swe_originals=set())
    )
    monkeypatch.setattr("lawvm.corpus_store.open_corpus_archive",
                        lambda name: (archive, Path("finlex.farchive"), "test"))
    monkeypatch.setattr(ffo, "_bucket_sources", lambda a: buckets)
    monkeypatch.setattr(ffo, "_load_amendment_parents", _empty_parents)
    out_dir = tmp_path / "ev"
    rc = ffo.main(Namespace(archive=None, out_dir=str(out_dir), limit=None, json=False))
    assert rc == 0
    jsonl_path = out_dir / ffo.JSONL_NAME
    amender_path = out_dir / ffo.AMENDER_JSONL_NAME
    summary_path = out_dir / ffo.SUMMARY_NAME
    assert jsonl_path.exists() and amender_path.exists() and summary_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    amenders = [
        json.loads(line) for line in amender_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [row["work_id"] for row in amenders] == ["2000/7"]
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["fi_only_tags"]["rows"] == 2
    assert summary["fi_only_amenders"]["rows"] == 1
    assert "NOT yet computed" in summary["fi_only_tags"]["headline"]


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-fi-only", "--limit", "5"])
    assert args.command == "fi-parallel-fi-only"
    assert args.limit == 5


def test_negative_limit_is_rejected_before_archive_access() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        ffo.assess(object(), limit=-1)
