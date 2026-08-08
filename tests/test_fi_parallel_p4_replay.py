"""Tests for ``fi-parallel-p4-replay`` (QA3 Tranche 6 single-REPLACE vertical).

Exercises the vertical over a dict-backed fake archive: normalized-address
resolution through wrapper nodes, payload resolution from the amender's own
drafting structure, the A3 comparison vector (exact semantics when the replay
matches the observed post-state, divergent when the payload differs), blocked
behaviour on an absent artifact, determinism, parser wiring and the ``main``
emit path. A corpus-gated test verifies the real 2012/688 <- 2013/1179 §38
Silver fixture replays EXACT.
"""
from __future__ import annotations

import json
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_p4_replay as fpr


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


def _act(sections: list[tuple[str, str]], *, chapters: bool = True) -> bytes:
    """Build a neutral AKN act with optional chapter wrappers.

    ``sections`` is [(num, text), ...]; with ``chapters`` the sections are nested
    under a ``5 kap.`` chapter inside a wrapper, mirroring the target statute.
    """
    secs = "".join(
        f'<section><num>{num}</num><heading>H</heading>'
        f'<content><p>{text}</p></content></section>'
        for num, text in sections
    )
    if chapters:
        inner = (
            '<hcontainer name="caput"><chapter><num>5 kap.</num>'
            f"{secs}</chapter></hcontainer>"
        )
    else:
        inner = f'<hcontainer name="artikel">{secs}</hcontainer>'
    return (
        f'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        f"<act><meta/></act><body>{inner}</body></akomaNtoso>"
    ).encode()


def _vertical_archive() -> _FakeArchive:
    store: dict[str, bytes] = {
        # Pre-state: original SV source, OLD section 38.
        "finlex://sd/2200/1/swe/main.xml": _act([("38", "old section 38 text")]),
        # Amender SV payload: NEW section 38 (bare section, no chapter).
        "finlex://sd/2000/7/swe/main.xml": _act([("38", "new section 38 text")], chapters=False),
        # Post-state: observed SV PIT with the NEW section 38 under the chapter.
        "finlex://sd-cons/2200/1/swe@20220007/main.xml": _act([("38", "new section 38 text")]),
    }
    return _FakeArchive(store)


# ---------------------------------------------------------------------------
# Resolution helpers
# ---------------------------------------------------------------------------


def test_resolve_normalized_path_through_wrappers() -> None:
    ir = fpr._to_ir(_act([("38", "x")]))
    path = fpr._resolve_normalized_path(ir, "chapter:5/section:38")
    assert path == (("hcontainer", ""), ("chapter", "5kap."), ("section", "38"))


def test_resolve_normalized_path_absent() -> None:
    ir = fpr._to_ir(_act([("38", "x")]))
    assert fpr._resolve_normalized_path(ir, "chapter:9/section:99") == ()


def _flat_text(node) -> str:
    parts = [node.text] if node.text else []
    for child in node.children:
        parts.append(_flat_text(child))
    return " ".join(parts)


def test_resolve_payload_node_from_amender_structure() -> None:
    ir = fpr._to_ir(_act([("38", "payload")], chapters=False))
    node = fpr._resolve_payload_node(ir, "section", "38")
    assert node is not None
    assert "payload" in _flat_text(node)


# ---------------------------------------------------------------------------
# A3 comparison vector
# ---------------------------------------------------------------------------


def test_vertical_exact_when_replay_matches() -> None:
    row = fpr.replay_vertical(
        _vertical_archive(),
        affected_work="2200/1",
        affecting_work="2000/7",
        target_address="chapter:5/section:38",
        post_version="20220007",
    )
    assert row.semantic_relation == fpr.SemanticRelation.EXACT.value
    assert row.target_subtree_structure == "exact"
    assert row.target_subtree_text == "exact"
    assert row.target_child_order == "exact"
    assert row.target_address_relation == "exact"
    assert row.occupancy_relation == "exact"
    assert row.cnf_relation == fpr.CnfRelation.NOT_COMPUTED.value
    # changed paths are the declared target subtree (section + its ancestor).
    assert "chapter:5/section:38" in row.actual_changed_paths


def test_vertical_divergent_when_payload_differs() -> None:
    archive = _vertical_archive()
    # Post-state has yet another section text -> replay diverges.
    archive._store["finlex://sd-cons/2200/1/swe@20220007/main.xml"] = _act(
        [("38", "different final text")]
    )
    row = fpr.replay_vertical(
        archive,
        affected_work="2200/1",
        affecting_work="2000/7",
        target_address="chapter:5/section:38",
        post_version="20220007",
    )
    assert row.semantic_relation == fpr.SemanticRelation.DIVERGENT.value
    assert row.target_subtree_text == "divergent"


def test_vertical_blocked_when_artifact_absent() -> None:
    archive = _vertical_archive()
    archive._store.pop("finlex://sd/2000/7/swe/main.xml")
    row = fpr.replay_vertical(
        archive,
        affected_work="2200/1",
        affecting_work="2000/7",
        target_address="chapter:5/section:38",
        post_version="20220007",
    )
    assert row.semantic_relation == fpr.SemanticRelation.BLOCKED.value
    assert row.target_address_relation == "unresolved"


def test_determinism() -> None:
    a = fpr.replay_vertical(
        _vertical_archive(), affected_work="2200/1", affecting_work="2000/7",
        target_address="chapter:5/section:38", post_version="20220007",
    )
    b = fpr.replay_vertical(
        _vertical_archive(), affected_work="2200/1", affecting_work="2000/7",
        target_address="chapter:5/section:38", post_version="20220007",
    )
    assert fpr._row_to_dict(a) == fpr._row_to_dict(b)


# ---------------------------------------------------------------------------
# main() emit path + parser wiring
# ---------------------------------------------------------------------------


def test_main_emits_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _vertical_archive()
    monkeypatch.setattr(
        "lawvm.corpus_store.open_corpus_archive",
        lambda name: (fake, Path("finlex.farchive"), "test"),
    )
    out_dir = tmp_path / "ev"
    rc = fpr.main(
        Namespace(archive=None, out_dir=str(out_dir), work="2200/1", event="2000/7",
                  target="chapter:5/section:38", post_version="20220007", json=False)
    )
    assert rc == 0
    jsonl_path = out_dir / fpr.JSONL_NAME
    assert jsonl_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["semantic_relation"] == "exact"


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-p4-replay", "--post-version", "20191485"])
    assert args.command == "fi-parallel-p4-replay"
    assert args.post_version == "20191485"


# ---------------------------------------------------------------------------
# Corpus-gated real-archive vertical
# ---------------------------------------------------------------------------


def _canonical_corpus_available() -> bool:
    from lawvm.corpus_store import _repo_root

    return (_repo_root() / "data" / "finlex.farchive").exists()


@pytest.mark.skipif(not _canonical_corpus_available(), reason="canonical finlex.farchive not linked")
def test_real_archive_vertical_exact() -> None:
    from lawvm.corpus_store import open_corpus_archive

    archive, _path, _rule = open_corpus_archive("finlex.farchive")
    try:
        row = fpr.replay_vertical(
            archive,
            affected_work="2012/688",
            affecting_work="2013/1179",
            target_address="chapter:5/section:38",
            post_version="20191485",
        )
    finally:
        archive.close()
    assert row.semantic_relation == fpr.SemanticRelation.EXACT.value
    assert row.target_subtree_structure == "exact"
    assert row.target_subtree_text == "exact"
    assert row.target_child_order == "exact"
    assert row.occupancy_relation == "exact"
