"""Tests for ``fi-parallel-collision-classify`` (QA2 §5 / D4 source-occurrence classifier).

Exercises the deterministic classification of colliding normalized addresses from
their raw ``#eId`` / ``#ordinal`` disambiguators, plus the archive-level inventory
over a fake farchive (blocking semantics, determinism, main emit, parser wiring).
"""
from __future__ import annotations

import json
import os
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_collision_classify as fcc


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
    # sections may carry explicit eId attributes to drive versioned collisions.
    secs = "".join(f"<section><num>{n}</num><p>x</p></section>" for n in sections)
    return (
        f"<akomaNtoso><act><meta><FRBRthis value=\"/akn/fi/act/statute/x/fin@{version}/\"/>"
        f"</meta><body><chapter><num>1</num>{secs}</chapter></body></act></akomaNtoso>"
    ).encode()


# ---------------------------------------------------------------------------
# Pure classification
# ---------------------------------------------------------------------------


def test_classify_revision_suffix_only() -> None:
    raws = [
        "2#chp_17v19480571__sec_18v19970690__subsec_2v19970690__para_2v20100758",
        "2#chp_17v19480571__sec_18v19970690__subsec_2v19970690__para_2v19970690",
    ]
    assert fcc.classify_collision_shape(raws) == "revision_suffix_only"


def test_classify_one_bare_one_versioned() -> None:
    raws = [
        "2",
        "2#chp_17v19480571__sec_18v19970690__para_2v20100758",
    ]
    assert fcc.classify_collision_shape(raws) == "one_bare_one_versioned"


def test_classify_version_stacked_structural() -> None:
    raws = [
        "2#chp_17v19480571__sec_18v19970690__para_2v20100758",
        "2#chp_17v19480571__sec_19v19970690__para_2v19970690",  # different structural skeleton
    ]
    assert fcc.classify_collision_shape(raws) == "version_stacked_structural"


def test_classify_duplicate_label() -> None:
    raws = ["1#2", "1#3"]
    assert fcc.classify_collision_shape(raws) == "duplicate_label"


def test_classify_normalizer_collision() -> None:
    # Distinct printed labels with no version token collapsing to the same value.
    assert fcc.classify_collision_shape(["1", "1."]) == "normalizer_collision"


def test_classify_shape_has_no_unclassified_bucket() -> None:
    # QA3 §6: there is deliberately no unclassified SHAPE bucket — every non-empty
    # input maps to a shape, so "unclassified=0" is NOT evidence a state is clean
    # (operative role is the separate blocking axis, and it is never computed in v0).
    with pytest.raises(ValueError):
        fcc.classify_collision_shape([])  # defensive: production never passes empty


# ---------------------------------------------------------------------------
# Archive-level inventory (two-axis role/admission + determinism + emit)
# ---------------------------------------------------------------------------


def test_inventory_two_axis_role_and_admission(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store: dict[str, bytes] = {
        # a shared PIT pair whose fin side carries a duplicate section label -> duplicate_label shape
        "finlex://sd-cons/2300/1/fin@20210101/main.xml": _pit("20210101", ["1", "1"]),
        "finlex://sd-cons/2300/1/swe@20210101/main.xml": _pit("20210101", ["1", "2"]),
    }
    inventory = fcc.assess(_FakeArchive(store))
    assert inventory.summary["collision_count"] == 1
    assert inventory.summary["collision_shapes"]["duplicate_label"] == 1
    # QA3 §6: operative-role is NOT computed in v0, so nothing is admitted to a clean claim.
    assert inventory.summary["operative_role_resolution"]["not_computed"] == 1
    assert inventory.summary["legal_state_admission"]["admitted"] == 0
    assert inventory.summary["legal_state_admission"]["qualified"] == 1
    row = inventory.rows[0]
    assert row.collision_shape == "duplicate_label"
    assert row.operative_role_resolution == "not_computed"
    assert row.legal_state_admission == "qualified"

    # main emit path
    monkeypatch.setattr(
        "lawvm.corpus_store.open_corpus_archive",
        lambda name: (_FakeArchive(store), Path("finlex.farchive"), "test"),
    )
    out_dir = tmp_path / "ev"
    rc = fcc.main(
        Namespace(archive=None, out_dir=str(out_dir), limit=None, json=False, jurisdiction="fi")
    )
    assert rc == 0
    assert (out_dir / fcc.JSONL_NAME).exists()
    assert (out_dir / fcc.SUMMARY_NAME).exists()


def test_determinism() -> None:
    store = {
        "finlex://sd-cons/2300/2/fin@20210101/main.xml": _pit("20210101", ["1", "1."]),
        "finlex://sd-cons/2300/2/swe@20210101/main.xml": _pit("20210101", ["1", "2"]),
    }
    a = fcc.assess(_FakeArchive(store))
    b = fcc.assess(_FakeArchive(store))
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [fcc._row_to_dict(r) for r in a.rows] == [fcc._row_to_dict(r) for r in b.rows]


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-collision-classify", "--limit", "5"])
    assert args.command == "fi-parallel-collision-classify"
    assert args.limit == 5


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
        inventory = fcc.assess(archive, limit=3000)
    finally:
        archive.close()
    s = inventory.summary
    assert s["collision_count"] >= 0
    # Every row uses the closed collision-shape vocabulary + the two-axis model.
    assert set(s["collision_shapes"]) == set(fcc.COLLISION_SHAPES)
    assert sum(s["collision_shapes"].values()) == s["collision_count"]
    assert s["operative_role_resolution"]["not_computed"] == s["collision_count"]
