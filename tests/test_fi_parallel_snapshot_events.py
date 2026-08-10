"""Tests for ``fi-parallel-snapshot-events`` (QA3 Tranche 4 snapshot-to-event resolver).

Exercises the offline resolver over a dict-backed fake farchive: the tag-window
candidate-pairing, the status classifier (republication / exact_single_event /
multi_event_snapshot / unresolved / contradicted), the ancestor-aware compiled
affected-set match, determinism, parser wiring and the ``main`` evidence-emit
path. A corpus-gated test covers the real archive when the canonical finlex
farchive is linked.
"""
from __future__ import annotations

import json
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_snapshot_events as fpse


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


def _pit(version: str, sections: list[str]) -> bytes:
    secs = "".join(f"<section><num>{n}</num><p>x</p></section>" for n in sections)
    return (
        f"<akomaNtoso><act><meta>"
        f'<FRBRthis value="/akn/fi/act/statute-consolidated/2200/1/swe@{version}/!main"/>'
        f"</meta><body><chapter><num>1</num>{secs}</chapter></body></act></akomaNtoso>"
    ).encode()


def _pit_archive() -> _FakeArchive:
    store: dict[str, bytes] = {
        # 2200/1 — two SV versions with DIFFERENT content: a real semantic change.
        # Tags are the zero-padded amendment ids (2021/5 -> 20210005), matching
        # the real corpus convention (pre tag numerically equals its amendment id).
        "finlex://sd-cons/2200/1/swe@20210005/main.xml": _pit("20210005", ["1"]),
        "finlex://sd-cons/2200/1/swe@20220007/main.xml": _pit("20220007", ["1", "2"]),
        # 2200/2 — two SV versions with IDENTICAL content: a republication.
        "finlex://sd-cons/2200/2/swe@20210005/main.xml": _pit("20210005", ["1"]),
        "finlex://sd-cons/2200/2/swe@20220007/main.xml": _pit("20220007", ["1"]),
    }
    return _FakeArchive(store)


def _parents_index() -> dict[str, tuple[str, ...]]:
    # 2200/1 events: 2021/0005 (tag 20210005) and 2022/0007 (tag 20220007).
    return {"2200/1": ("2021/5", "2022/7")}


# ---------------------------------------------------------------------------
# Tag-window candidate pairing
# ---------------------------------------------------------------------------


def test_tag_window_pre_exclusive_post_inclusive() -> None:
    ids = ("2013/1179", "2019/1485", "2022/1362", "2023/671")
    # pre tag numerically equals 2019/1485 -> that event is already reflected in
    # the pre snapshot; the candidate is the post-tag event only.
    assert fpse._events_in_tag_window(ids, "20191485", "20221362") == ("2022/1362",)
    assert fpse._events_in_tag_window(ids, "20221362", "20230671") == ("2023/671",)


def test_tag_window_empty_for_non_numeric_tags() -> None:
    assert fpse._events_in_tag_window(("2022/7",), "abc", "20220007") == ()
    assert fpse._events_in_tag_window((), "20210005", "20220007") == ()


def test_amendment_id_to_tag_zero_pads() -> None:
    assert fpse._amendment_id_to_tag("2023/671") == "20230671"
    assert fpse._amendment_id_to_tag("2022/1362") == "20221362"
    assert fpse._amendment_id_to_tag("not/an-id") == ""


# ---------------------------------------------------------------------------
# Status classifier
# ---------------------------------------------------------------------------


def test_pair_classification_republication() -> None:
    status, basis, paired, note = fpse._pair_classification("root-a", "root-a", (), (), "20220101")
    assert status == fpse.SnapshotEventBindingStatus.NO_SEMANTIC_CHANGE_REPUBLICATION.value
    assert basis == fpse.BindingBasis.DELTA_ONLY.value


def test_pair_classification_exact_single_event() -> None:
    status, basis, paired, _note = fpse._pair_classification(
        "root-a", "root-b", ("section:2",), ("2022/7",), "20220007"
    )
    assert status == fpse.SnapshotEventBindingStatus.EXACT_SINGLE_EVENT.value
    assert basis == fpse.BindingBasis.CANDIDATE_PAIRING.value
    assert paired == "2022/7"


def test_pair_classification_multi_event() -> None:
    status, basis, paired, _note = fpse._pair_classification(
        "root-a", "root-b", ("section:2",), ("2021/5", "2022/7"), "20220007"
    )
    assert status == fpse.SnapshotEventBindingStatus.MULTI_EVENT_SNAPSHOT.value
    assert paired == ""


def test_pair_classification_unresolved() -> None:
    status, basis, paired, _note = fpse._pair_classification(
        "root-a", "root-b", ("section:2",), (), "20220007"
    )
    assert status == fpse.SnapshotEventBindingStatus.UNRESOLVED.value
    assert basis == fpse.BindingBasis.DELTA_ONLY.value


def test_pair_classification_contradicted() -> None:
    status, basis, paired, _note = fpse._pair_classification(
        "root-a", "root-b", ("section:2",), ("2021/5",), "20220007"
    )
    assert status == fpse.SnapshotEventBindingStatus.CONTRADICTED.value


# ---------------------------------------------------------------------------
# Compiled affected-set match (ancestor-aware)
# ---------------------------------------------------------------------------


def test_affected_set_matches_delta_ancestor_aware() -> None:
    affected = ("chapter:6/section:41/subsection:2",)
    # Parent paths change when the child changes; the delta carries them.
    changed = ("chapter:6", "chapter:6/section:41", "chapter:6/section:41/subsection:2")
    assert fpse._affected_set_matches_delta(affected, changed) is True


def test_affected_set_matches_delta_rejects_unexplained_change() -> None:
    affected = ("chapter:6/section:41/subsection:2",)
    changed = ("chapter:6/section:41/subsection:2", "chapter:9/section:99")
    assert fpse._affected_set_matches_delta(affected, changed) is False


def test_affected_set_matches_delta_rejects_empty() -> None:
    assert fpse._affected_set_matches_delta((), ("chapter:1",)) is False
    assert fpse._affected_set_matches_delta(("chapter:1",), ()) is False


# ---------------------------------------------------------------------------
# assess() over the synthetic archive
# ---------------------------------------------------------------------------


def test_assess_classifies_pairs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fpse, "_load_amendment_parents", _parents_index)
    account = fpse.assess(_pit_archive())
    by_work: dict[str, list[fpse.SnapshotEventBindingRow]] = {}
    for row in account.rows:
        by_work.setdefault(row.work_id, []).append(row)

    # 2200/1 changed; exactly one event (2022/7) in the window, post tag pairs it.
    row = by_work["2200/1"][0]
    assert row.status == fpse.SnapshotEventBindingStatus.EXACT_SINGLE_EVENT.value
    assert row.basis == fpse.BindingBasis.CANDIDATE_PAIRING.value
    assert row.paired_event_id == "2022/7"
    assert row.changed_addresses

    # 2200/2 content-identical across tags -> republication (delta-only).
    row = by_work["2200/2"][0]
    assert row.status == fpse.SnapshotEventBindingStatus.NO_SEMANTIC_CHANGE_REPUBLICATION.value
    assert row.basis == fpse.BindingBasis.DELTA_ONLY.value
    assert row.changed_addresses == ()


def test_assess_determinism(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fpse, "_load_amendment_parents", _parents_index)
    a = fpse.assess(_pit_archive())
    b = fpse.assess(_pit_archive())
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [fpse._row_to_dict(r) for r in a.rows] == [fpse._row_to_dict(r) for r in b.rows]


def test_main_emits_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _pit_archive()
    monkeypatch.setattr(
        "lawvm.corpus_store.open_corpus_archive",
        lambda name: (fake, Path("finlex.farchive"), "test"),
    )
    monkeypatch.setattr(fpse, "_load_amendment_parents", _parents_index)
    out_dir = tmp_path / "ev"
    rc = fpse.main(
        Namespace(archive=None, out_dir=str(out_dir), limit=None, works=None,
                  compile_events=False, json=False)
    )
    assert rc == 0
    jsonl_path = out_dir / fpse.JSONL_NAME
    summary_path = out_dir / fpse.SUMMARY_NAME
    assert jsonl_path.exists() and summary_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["schema"] == fpse.SCHEMA
    assert summary["pairs_classified"] == 2


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-snapshot-events", "--works", "2012/688", "--compile-events"])
    assert args.command == "fi-parallel-snapshot-events"
    assert args.works == ["2012/688"]
    assert args.compile_events is True


# ---------------------------------------------------------------------------
# Corpus-gated real-archive smoke
# ---------------------------------------------------------------------------


def _canonical_corpus_available() -> bool:
    from lawvm.corpus_store import _repo_root

    candidate = _repo_root() / "data" / "finlex.farchive"
    return candidate.exists()


@pytest.mark.skipif(not _canonical_corpus_available(), reason="canonical finlex.farchive not linked")
def test_real_archive_2012_688() -> None:
    from lawvm.corpus_store import open_corpus_archive

    archive, _path, _rule = open_corpus_archive("finlex.farchive")
    try:
        account = fpse.assess(archive, works=["2012/688"])
    finally:
        archive.close()
    assert len(account.rows) == 2  # 3 SV versions -> 2 consecutive pairs
    statuses = {r.status for r in account.rows}
    assert statuses == {fpse.SnapshotEventBindingStatus.EXACT_SINGLE_EVENT.value}
    assert {r.paired_event_id for r in account.rows} == {"2022/1362", "2023/671"}
