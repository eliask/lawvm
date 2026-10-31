"""Tests for ``fi-parallel-p4-select`` (QA3 Tranche 5 P4-0 fixture selection).

Exercises the grade ladder (Gold / Silver / Rejected) over a dict-backed fake
archive: target-subtree intersection, payload-binding equality, intervening-event
accounting, the ``main`` emit path, and the tracked fixture-manifest update.
A corpus-gated test covers the real 2012/688 <- 2013/1179 Silver fixture.
"""
import json
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_p4_select as fp4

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


def _sv_source(section_text: str) -> bytes:
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        '<act><meta/></act>'
        "<body>"
        f'<section><num>38</num><content><p>{section_text}</p></content></section>'
        "</body></akomaNtoso>"
    ).encode()


def _pit(version: str, section_text: str) -> bytes:
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        '<act><meta><FRBRthis value="/akn/fi/act/statute-consolidated/2200/1/'
        f'swe@{version}/!main"/></meta></act>'
        "<body>"
        f'<section><num>38</num><content><p>{section_text}</p></content></section>'
        "</body></akomaNtoso>"
    ).encode()


def _fixture_archive() -> _FakeArchive:
    store: dict[str, bytes] = {
        # Original SV source: OLD section 38.
        "finlex://sd/2200/1/swe/main.xml": _sv_source("old section 38"),
        # Earliest observed SV snapshot: NEW section 38 (post-amendment).
        "finlex://sd-cons/2200/1/swe@20220007/main.xml": _pit("20220007", "new section 38"),
        # Amender SV payload: NEW section 38 (the replacement payload).
        "finlex://sd/2000/7/swe/main.xml": _sv_source("new section 38"),
    }
    return _FakeArchive(store)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_touches_target_subtree() -> None:
    target = "chapter:5/section:38"
    assert fp4._touches_target(("chapter:5/section:38",), target) is True
    assert fp4._touches_target(("chapter:5",), target) is True  # ancestor
    assert fp4._touches_target(("chapter:5/section:38/subsection:1",), target) is True
    assert fp4._touches_target(("chapter:2/section:9/subsection:1",), target) is False


def test_akn_section_text() -> None:
    payload = _sv_source("unique payload text")
    assert fp4._akn_section_text(payload, "38") == "38 unique payload text"
    assert fp4._akn_section_text(payload, "99") == ""
    assert fp4._akn_section_text(payload, "chapter:5/section:38") == "38 unique payload text"


def _akn_body(body: str) -> bytes:
    return (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        f"<body>{body}</body></akomaNtoso>"
    ).encode()


def test_akn_section_text_keeps_the_named_chapter() -> None:
    payload = _akn_body(
        "<chapter><num>1 luku</num>"
        "<section><num>12</num><content><p>WRONGCHAPTER</p></content></section>"
        "<section><num>12 a §</num><content><p>LETTERSECTION</p></content></section>"
        "<section><num>120</num><content><p>HUNDREDSECTION</p></content></section>"
        "</chapter>"
        "<chapter><num>2 luku</num>"
        "<section><subsection><num>12</num><content><p>DESCENDANT</p></content></subsection>"
        "<content><p>NOTASECTION</p></content></section>"
        "<section><num>12</num><content><p>NAMEDCHAPTER</p></content></section>"
        "</chapter>"
    )
    named = fp4._akn_section_text(payload, "chapter:2/section:12")
    assert "NAMEDCHAPTER" in named
    assert "WRONGCHAPTER" not in named
    assert "LETTERSECTION" not in named
    assert "HUNDREDSECTION" not in named
    assert "DESCENDANT" not in named
    assert "NOTASECTION" not in named
    assert fp4._akn_section_text(payload, "section:12") == ""
    assert fp4._akn_section_text(payload, "12") == ""
    assert fp4._akn_section_text(payload, "chapter:9/section:12") == ""
    assert "LETTERSECTION" in fp4._akn_section_text(payload, "chapter:1/section:12a")
    assert "HUNDREDSECTION" in fp4._akn_section_text(payload, "section:120")


def test_akn_section_text_same_chapter_under_two_parts_stays_unread() -> None:
    payload = _akn_body(
        "<part><num>1 osa</num><chapter><num>2 luku</num>"
        "<section><num>12</num><content><p>PARTONE</p></content></section>"
        "</chapter></part>"
        "<part><num>2 osa</num><chapter><num>2 luku</num>"
        "<section><num>12</num><content><p>PARTTWO</p></content></section>"
        "</chapter></part>"
    )
    assert fp4._akn_section_text(payload, "chapter:2/section:12") == ""
    one = fp4._akn_section_text(payload, "part:1/chapter:2/section:12")
    assert "PARTONE" in one
    assert "PARTTWO" not in one


# ---------------------------------------------------------------------------
# Grade ladder
# ---------------------------------------------------------------------------


def test_silver_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        fp4,
        "_load_amendment_parents",
        lambda: {"2200/1": ("2000/7",)},
    )

    def _fake_compile(archive, sid, parent_index):
        return {
            "2000/7": {"affected_addresses": ["chapter:5/section:38"], "effective": "2001-01-01"},
        }

    monkeypatch.setattr(fp4, "_compile_event_proof", _fake_compile)

    row = fp4.select_fixture(
        _fixture_archive(),
        affected_work="2200/1",
        affecting_work="2000/7",
        target_address="chapter:5/section:38",
    )
    assert row.grade == "silver"
    assert row.selection_status == "accepted_silver"
    assert row.proof["no_intervening_target_effect"]["holds"] is True
    assert row.proof["payload_binding"]["payload_target_text_equals_post_state"] is True
    assert row.proof["payload_binding"]["payload_target_text_differs_from_pre_state"] is True
    assert row.pre_state["kind"] == "original_sv_source"
    assert row.post_state["kind"] == "sv_pit_earliest"


def test_silver_rejected_when_intervening_event_touches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        fp4,
        "_load_amendment_parents",
        lambda: {"2200/1": ("2000/7", "2001/8")},
    )

    def _fake_compile(archive, sid, parent_index):
        return {
            "2000/7": {"affected_addresses": ["chapter:5/section:38"], "effective": "2001-01-01"},
            # Intervening event (before the earliest snapshot) TOUCHES section 38.
            "2001/8": {"affected_addresses": ["chapter:5/section:38/subsection:1"], "effective": "2002-01-01"},
        }

    monkeypatch.setattr(fp4, "_compile_event_proof", _fake_compile)
    archive = _fixture_archive()
    archive._store["finlex://sd-cons/2200/1/swe@20010008/main.xml"] = _pit(
        "20010008", "intervening section 38 edit"
    )

    row = fp4.select_fixture(
        archive,
        affected_work="2200/1",
        affecting_work="2000/7",
        target_address="chapter:5/section:38",
    )
    # The intervening event touches the target subtree -> not a closed Silver proof.
    assert row.grade == "rejected"
    assert row.proof["no_intervening_target_effect"]["holds"] is False
    assert row.proof["no_intervening_target_effect"]["intervening_events"][0]["touches_target"] is True


# ---------------------------------------------------------------------------
# main() emit path + fixture-manifest update
# ---------------------------------------------------------------------------


def test_main_emits_and_updates_manifest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _fixture_archive()
    monkeypatch.setattr(
        "lawvm.corpus_store.open_corpus_archive",
        lambda name: (fake, Path("finlex.farchive"), "test"),
    )
    monkeypatch.setattr(
        fp4,
        "_load_amendment_parents",
        lambda: {"2200/1": ("2000/7",)},
    )
    monkeypatch.setattr(
        fp4,
        "_compile_event_proof",
        lambda archive, sid, parent_index: {
            "2000/7": {"affected_addresses": ["chapter:5/section:38"], "effective": "2001-01-01"}
        },
    )
    manifest = tmp_path / "fixture.json"
    manifest.write_text(
        json.dumps(
            {
                "fixture_id": "fi_sv_p4_0_v0",
                "fixture_status": "payload_binding_candidate",
                "checkpoint_status": "unresolved",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(fp4, "FIXTURE_MANIFEST", manifest)

    out_dir = tmp_path / "ev"
    rc = fp4.main(
        Namespace(archive=None, out_dir=str(out_dir), work="2200/1", event="2000/7",
                  target="chapter:5/section:38", write_manifest=True, json=False)
    )
    assert rc == 0
    jsonl_path = out_dir / fp4.JSONL_NAME
    assert jsonl_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["selection_status"] == "accepted_silver"

    updated = json.loads(manifest.read_text(encoding="utf-8"))
    assert updated["fixture_status"] == "accepted_silver"
    assert updated["checkpoint_status"] == "silver"


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(
        ["fi-parallel-p4-select", "--work", "2012/688", "--event", "2013/1179", "--write-manifest"]
    )
    assert args.command == "fi-parallel-p4-select"
    assert args.work == "2012/688"
    assert args.event == "2013/1179"
    assert args.write_manifest is True


# ---------------------------------------------------------------------------
# Corpus-gated real-archive selection
# ---------------------------------------------------------------------------


def _canonical_corpus_available() -> bool:
    from lawvm.corpus_store import _repo_root

    return (_repo_root() / "data" / "finlex.farchive").exists()


@pytest.mark.skipif(not _canonical_corpus_available(), reason="canonical finlex.farchive not linked")
def test_real_archive_silver_selection() -> None:
    from lawvm.corpus_store import open_corpus_archive

    archive, _path, _rule = open_corpus_archive("finlex.farchive")
    try:
        row = fp4.select_fixture(
            archive,
            affected_work="2012/688",
            affecting_work="2013/1179",
            target_address="chapter:5/section:38",
        )
    finally:
        archive.close()
    assert row.grade == "silver"
    assert row.selection_status == "accepted_silver"
    assert row.proof["no_intervening_target_effect"]["holds"] is True
    assert row.proof["payload_binding"]["payload_target_text_equals_post_state"] is True
    assert row.proof["target_affecting_event"]["effect_date"] == "2014-01-01"
