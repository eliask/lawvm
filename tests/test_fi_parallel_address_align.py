"""Tests for ``fi-parallel-address-align`` (BL-STRUCT-01 address-universe alignment).

Exercises the offline alignment account over a dict-backed fake farchive: parser
wiring, the Swedish/Finnish label normalizer, per-work terminal verdicts (exact /
divergent / structural_divergent / unreadable / one-language / neither), the
BL-STRUCT-01 global partition arithmetic, determinism, and the ``main``
evidence-emit path. A corpus-gated ``@slow`` test covers the real archive when
``LAWVM_CANONICAL_DATA_ROOT`` is linked.
"""
from __future__ import annotations

import json
import os
import re
from argparse import Namespace
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools import cli, fi_parallel_address_align as fpa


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


def _akn(sections: list[str], chapter_label: str = "1") -> bytes:
    secs = "".join(f"<section><num>{n}</num><p>x</p></section>" for n in sections)
    return f"<akomaNtoso><act><body><chapter><num>{chapter_label}</num>{secs}</chapter></body></act></akomaNtoso>".encode()


def _pit(version: str) -> bytes:
    return (
        f'<akomaNtoso><act><meta>'
        f'<FRBRthis value="/akn/fi/act/statute/x/fin@{version}/"/>'
        f'</meta><body/></act></akomaNtoso>'
    ).encode()


def _align_archive() -> _FakeArchive:
    store: dict[str, bytes] = {
        # 2001/1 — both originals, identical structure, surface-only label differences
        #          (fi "1" vs swe "1 kap." / "1.") -> normalized universe EXACT.
        "finlex://sd/2001/1/fin/main.xml": _akn(["1", "2"], chapter_label="1"),
        "finlex://sd/2001/1/swe/main.xml": _akn(["1.", "2."], chapter_label="1 kap."),
        # 2001/2 — both originals, swe missing section 3 -> STRUCTURAL_DIVERGENT.
        "finlex://sd/2001/2/fin/main.xml": _akn(["1", "2", "3"]),
        "finlex://sd/2001/2/swe/main.xml": _akn(["1", "2"]),
        # 2001/3 — same topology, genuine label difference (fin "5a" vs swe "5") -> DIVERGENT.
        "finlex://sd/2001/3/fin/main.xml": _akn(["1", "2", "5a"]),
        "finlex://sd/2001/3/swe/main.xml": _akn(["1", "2", "5"]),
        # 2002/4 — swe original only.
        "finlex://sd/2002/4/swe/main.xml": _akn(["1"]),
        # 2002/5 — fin original only.
        "finlex://sd/2002/5/fin/main.xml": _akn(["1"]),
        # 2002/6 — PIT only, no originals -> neither_original.
        "finlex://sd-cons/2002/6/fin@20210101/main.xml": _pit("20210101"),
        # 2003/7 — both originals but malformed XML -> unreadable.
        "finlex://sd/2003/7/fin/main.xml": b"<akomaNtoso><act><body>",
        "finlex://sd/2003/7/swe/main.xml": b"not xml at all",
    }
    return _FakeArchive(store)


# ---------------------------------------------------------------------------
# Parser wiring
# ---------------------------------------------------------------------------


def test_parser_wiring() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(["fi-parallel-address-align", "--limit", "5"])
    assert args.command == "fi-parallel-address-align"
    assert args.limit == 5
    assert args.json is False


# ---------------------------------------------------------------------------
# Label normalizer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Plain Finnish/Swedish section labels (with/without trailing period).
        ("1", "1"),
        ("1.", "1"),
        ("103a", "103a"),
        ("103a.", "103a"),
        ("1 §", "1"),
        ("1§", "1"),
        # Chapter labels: Finnish "luku" / Swedish "kap." (with or without space).
        ("1 luku", "1"),
        ("1luku", "1"),
        ("1 kap.", "1"),
        ("23kap.", "23"),
        ("23luku", "23"),
        ("10aluku", "10a"),
        ("10akap.", "10a"),
        # Part labels: osa / osasto / avdelning(en), Roman ordinals case-folded.
        ("1 osa", "1"),
        ("1osa.", "1"),
        ("1 osasto", "1"),
        ("1osasto.", "1"),
        ("1 avdelningen", "1"),
        ("1avdelningen", "1"),
        ("i", "I"),
        ("IV", "IV"),
        ("iv", "IV"),
        ("iiiosasto.", "III"),
        ("iii", "III"),
        ("iiiavdelningen.", "III"),
        ("viiosa.", "VII"),
        ("vavdelningen.", "V"),
        # Address-enumeration collision artifacts are not legal labels.
        ("1#2", "1"),
        ("1#chp_1__sec_2__subsec_2__para_4", "1"),
        # Citation-bearing consolidated part labels: "I OSA (16.4.1987/411)" -> "I"
        # (uppercase suffix + trailing parenthetical citation, any case).
        ("I OSA (16.4.1987/411)", "I"),
        ("I osa (16.4.1987/411)", "I"),
        ("I avdelningen (16.4.1987/411)", "I"),
        ("I AVDELNINGEN (16.4.1987/411)", "I"),
    ],
)
def test_normalize_label(raw: str, expected: str) -> None:
    assert fpa._normalize_label(raw) == expected


def test_normalize_label_keeps_non_ordinal_labels() -> None:
    # A label that is not a numbered legal unit keeps a stripped form (not emptied).
    assert fpa._normalize_label("Bilaga") == "Bilaga"
    assert fpa._normalize_label("Appendix A.") == "Appendix A"


def test_structural_path_normalization_uses_fi_canonical_marker_waist() -> None:
    assert fpa._normalize_path((("chapter", "7kap"), ("section", "3"))) == (
        "chapter:7/section:3"
    )


# ---------------------------------------------------------------------------
# Per-work verdicts + total accounting
# ---------------------------------------------------------------------------


def test_every_work_has_one_terminal_row() -> None:
    account = fpa.assess(_align_archive())
    assert len(account.rows) == len(account.works)
    statuses = {r.align_status for r in account.rows}
    assert statuses <= set(fpa.TERMINAL_STATUSES)
    by_id = {r.work_id: r for r in account.rows}
    assert set(by_id) == set(account.works)
    # Universe = originals union PIT works (2002/6 enters via PIT).
    assert set(by_id) == {
        "2001/1", "2001/2", "2001/3", "2002/4", "2002/5", "2002/6", "2003/7",
    }


def test_exact_after_normalization() -> None:
    row = {r.work_id: r for r in fpa.assess(_align_archive()).rows}["2001/1"]
    assert row.align_status == "exact"
    assert row.topology_match is True
    # chapter + 2 sections in each language, fully matched after normalization.
    assert row.fin_universe_size == row.swe_universe_size == row.matched == 3
    assert row.fi_only == 0 and row.swe_only == 0


def test_structural_divergent() -> None:
    row = {r.work_id: r for r in fpa.assess(_align_archive()).rows}["2001/2"]
    assert row.align_status == "structural_divergent"
    assert row.topology_match is False
    assert row.matched == 3  # chapter + section:1 + section:2
    assert row.fi_only == 1  # section:3
    assert row.swe_only == 0


def test_label_divergent_same_topology() -> None:
    row = {r.work_id: r for r in fpa.assess(_align_archive()).rows}["2001/3"]
    assert row.align_status == "divergent"
    assert row.topology_match is True  # 3 sections in both
    assert row.fi_only == 1  # section:5a
    assert row.swe_only == 1  # section:5
    assert any(e.startswith("fi_only:chapter:1/section:5a") for e in row.examples)
    assert any(e.startswith("swe_only:chapter:1/section:5") for e in row.examples)


def test_one_language_and_neither_statuses() -> None:
    by_id = {r.work_id: r for r in fpa.assess(_align_archive()).rows}
    assert by_id["2002/4"].align_status == "swe_original_only"
    assert by_id["2002/5"].align_status == "fin_original_only"
    assert by_id["2002/6"].align_status == "neither_original"
    # sha is populated for the present language's original.
    assert by_id["2002/4"].swe_sha != ""
    assert by_id["2002/4"].fin_sha == ""
    assert by_id["2002/5"].fin_sha != ""


def test_unreadable_is_typed_not_a_crash() -> None:
    row = {r.work_id: r for r in fpa.assess(_align_archive()).rows}["2003/7"]
    assert row.align_status == "unreadable"
    assert row.matched == 0


# ---------------------------------------------------------------------------
# BL-STRUCT-01 partition + summary
# ---------------------------------------------------------------------------


def test_global_partition_holds() -> None:
    account = fpa.assess(_align_archive())
    pc = fpa._aggregate_partition(account.rows)
    # Only analyzable rows (2001/1, 2001/2, 2001/3) contribute counts.
    assert pc["partition_holds"] is True
    assert pc["fin_universe_total"] == 3 + 4 + 4  # chapter+secs per work
    assert pc["swe_universe_total"] == 3 + 3 + 4
    assert pc["matched_total"] == 3 + 3 + 3
    assert pc["fi_only_total"] == 0 + 1 + 1
    assert pc["swe_only_total"] == 0 + 0 + 1
    assert pc["fin_universe_total"] == pc["matched_total"] + pc["fi_only_total"]
    assert pc["swe_universe_total"] == pc["matched_total"] + pc["swe_only_total"]


def test_summary_totals_and_rates() -> None:
    account = fpa.assess(_align_archive())
    st = account.summary["statuses"]
    assert st["exact"] == 1
    assert st["structural_divergent"] == 1
    assert st["divergent"] == 1
    assert st["unreadable"] == 1
    assert st["fin_original_only"] == 1
    assert st["swe_original_only"] == 1
    assert st["neither_original"] == 1
    # modern era (all >= 2000 works).
    assert account.summary["by_era"]["modern"]["exact"] == 1
    rates = account.summary["rates"]
    assert rates["exact_of_analyzable"] == round(1 / 3, 4)
    assert rates["label_binding_compatible_of_topology_matching"] == 0.5


def test_determinism() -> None:
    a = fpa.assess(_align_archive())
    b = fpa.assess(_align_archive())
    assert json.dumps(a.summary, sort_keys=True) == json.dumps(b.summary, sort_keys=True)
    assert [fpa._row_to_dict(r) for r in a.rows] == [fpa._row_to_dict(r) for r in b.rows]


# ---------------------------------------------------------------------------
# main() emit path
# ---------------------------------------------------------------------------


def test_main_emits_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _align_archive()
    monkeypatch.setattr(
        "lawvm.corpus_store.open_corpus_archive",
        lambda name: (fake, Path("finlex.farchive"), "test"),
    )
    out_dir = tmp_path / "ev"
    rc = fpa.main(
        Namespace(
            archive=None,
            out_dir=str(out_dir),
            limit=None,
            json=False,
            jurisdiction="fi",
        )
    )
    assert rc == 0
    jsonl_path = out_dir / fpa.JSONL_NAME
    summary_path = out_dir / fpa.SUMMARY_NAME
    assert jsonl_path.exists() and summary_path.exists()
    rows = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 7  # one row per work
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["schema"] == fpa.SCHEMA
    assert summary["work_count"] == 7
    assert summary["partition_check"]["partition_holds"] is True


# ---------------------------------------------------------------------------
# Hardening (consultant QA rulings): one-sided/idempotent normalizer, fail-closed
# collisions, reparenting detection, symmetry, FRBR commensurability, bijection.
# ---------------------------------------------------------------------------


def _akn_xml(inner: str) -> bytes:
    return f"<akomaNtoso><act><body>{inner}</body></act></akomaNtoso>".encode()


def _akn_sections(sections: list[str], chapter_label: str = "1") -> bytes:
    secs = "".join(f"<section><num>{n}</num><p>x</p></section>" for n in sections)
    return _akn_xml(f"<chapter><num>{chapter_label}</num>{secs}</chapter>")


def _akn_with_frbr(sections: list[str], lang: str) -> bytes:
    secs = "".join(f"<section><num>{n}</num><p>x</p></section>" for n in sections)
    return (
        f"<akomaNtoso><act><meta><identification><FRBRExpression>"
        f'<FRBRlanguage language="{lang}"/>'
        f"</FRBRExpression></identification></meta>"
        f"<body><chapter><num>1</num>{secs}</chapter></body></act></akomaNtoso>"
    ).encode()


def test_normalizer_one_sided_and_idempotent() -> None:
    labels = [
        "1", "1.", "1 kap.", "23luku", "23kap.", "10akap.", "1 osa", "1osa.",
        "1 osasto", "1 avdelningen", "1avdelningen", "iv", "IV", "i", "iiiosasto.",
        "iiiavdelningen.", "viiosa.", "103a.", "103a", "1 §", "1#2", "1#chp_1__sec_2",
    ]
    for raw in labels:
        once = fpa._normalize_label(raw)
        twice = fpa._normalize_label(once)
        assert once == twice, f"{raw!r}: normalize({once!r}) = {twice!r} (not idempotent)"


def test_normalizer_is_pure_one_sided() -> None:
    # The normalizer must never inspect the sibling expression: it is a pure
    # function of the raw label alone, so the same raw label always yields the
    # same normalized label regardless of what the other expression contains.
    assert fpa._normalize_label("1 kap.") == fpa._normalize_label("1 kap.") == "1"


def test_distinct_raw_labels_colliding_fails_closed() -> None:
    # fin carries sections "1" and "1." — distinct raw labels that both normalize
    # to "1". This must NOT produce exact; it is a typed normalization collision.
    store = {
        "finlex://sd/2098/1/fin/main.xml": _akn_sections(["1", "1."]),
        "finlex://sd/2098/1/swe/main.xml": _akn_sections(["1", "2"]),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/1"]
    assert row.align_status == "normalization_collision"
    assert row.collision_fin == 1


def test_duplicate_label_is_not_exact() -> None:
    # fin carries two identical section "1" labels (disambiguated by #eId by the
    # address enumerator); after stripping the enumeration artifact the universe
    # is not a bijection -> normalization_collision, never exact.
    store = {
        "finlex://sd/2098/2/fin/main.xml": _akn_sections(["1", "1"]),
        "finlex://sd/2098/2/swe/main.xml": _akn_sections(["1", "2"]),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/2"]
    assert row.align_status == "normalization_collision"
    assert row.collision_fin == 1
    assert row.matched + row.fi_only + row.swe_only > 0  # still accounted, not dropped


def test_address_paths_keep_namespace_across_transparent_wrappers() -> None:
    root = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1"),
            IRNode(
                kind=IRNodeKind.CONTENT,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
            ),
        ),
    )

    paths = fpa._iter_addressed_paths(root)

    assert paths == [
        (("section", "1"),),
        (("section", "1#2"),),
    ]


def test_reparenting_section_to_subsection_is_structural() -> None:
    store = {
        "finlex://sd/2098/3/fin/main.xml": _akn_xml("<chapter><num>1</num><section><num>1</num><p>x</p></section></chapter>"),
        "finlex://sd/2098/3/swe/main.xml": _akn_xml("<chapter><num>1</num><subsection><num>1</num><p>x</p></subsection></chapter>"),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/3"]
    assert row.align_status == "structural_divergent"
    assert row.topology_match is False


def test_reparenting_child_moved_between_chapters_is_structural() -> None:
    store = {
        "finlex://sd/2098/4/fin/main.xml": _akn_xml(
            "<chapter><num>1</num><section><num>1</num><p>x</p></section></chapter>"
            "<chapter><num>2</num><section><num>2</num><p>x</p></section></chapter>"
        ),
        "finlex://sd/2098/4/swe/main.xml": _akn_xml(
            "<chapter><num>1</num><section><num>1</num><p>x</p></section>"
            "<section><num>2</num><p>x</p></section></chapter>"
        ),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/4"]
    assert row.align_status == "structural_divergent"


def test_reparenting_same_multiset_different_hierarchy_is_structural() -> None:
    # Both sides have {chapter:1, section:2, subsection:2}; only the hierarchy
    # differs (fin: one section holds both subsections; swe: one per section).
    store = {
        "finlex://sd/2098/5/fin/main.xml": _akn_xml(
            "<chapter><num>1</num>"
            "<section><num>1</num><p>x</p></section>"
            "<section><num>2</num><subsection><num>1</num><p>x</p></subsection>"
            "<subsection><num>2</num><p>x</p></subsection></section>"
            "</chapter>"
        ),
        "finlex://sd/2098/5/swe/main.xml": _akn_xml(
            "<chapter><num>1</num>"
            "<section><num>1</num><subsection><num>1</num><p>x</p></subsection></section>"
            "<section><num>2</num><subsection><num>2</num><p>x</p></subsection></section>"
            "</chapter>"
        ),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/5"]
    assert row.align_status == "structural_divergent"


def test_sibling_swap_of_identical_structure_is_address_exact() -> None:
    # Two structurally identical siblings swapped between the expressions do not
    # change the address UNIVERSE (a set): each fi address still has exactly one
    # sv counterpart. Document-order is not part of a set-based universe, so this
    # is genuinely `exact` at address level — NOT a structural divergence.
    store = {
        "finlex://sd/2098/6/fin/main.xml": _akn_xml(
            "<chapter><num>1</num>"
            "<section><num>1</num><subsection><num>1</num><p>x</p></subsection></section>"
            "<section><num>2</num><subsection><num>1</num><p>x</p></subsection></section>"
            "</chapter>"
        ),
        "finlex://sd/2098/6/swe/main.xml": _akn_xml(
            "<chapter><num>1</num>"
            "<section><num>2</num><subsection><num>1</num><p>x</p></subsection></section>"
            "<section><num>1</num><subsection><num>1</num><p>x</p></subsection></section>"
            "</chapter>"
        ),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/6"]
    assert row.align_status == "exact"


def test_supplement_moved_into_body_is_structural() -> None:
    # fin keeps the section in the body; swe moves it into an <attachment> root
    # outside the compared body -> body skeleton differs AND the gap is quantified.
    store = {
        "finlex://sd/2098/7/fin/main.xml": _akn_sections(["1"]),
        "finlex://sd/2098/7/swe/main.xml": _akn_xml(
            "<attachment><akomaNtoso><act><body><section><num>1</num><p>x</p></section></body></act></akomaNtoso></attachment>"
        ),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/7"]
    assert row.align_status == "structural_divergent"
    assert row.has_supplement_root is True


def test_compare_pair_symmetry() -> None:
    # BL-SYM-01: compare(fi, sv) == swap(compare(sv, fi)) — fi_only <-> swe_only swap.
    fin = ["chapter:1", "chapter:1/section:1", "chapter:1/section:2"]
    swe = ["chapter:1", "chapter:1/section:1", "chapter:1/section:3"]
    a = fpa._compare_pair(fin, "topo", swe, "topo")
    b = fpa._compare_pair(swe, "topo", fin, "topo")
    assert a[0] == b[0] == "divergent"
    assert a[2] == b[2]  # matched unchanged
    assert a[3] == b[4] and a[4] == b[3]  # fi_only <-> swe_only
    assert a[5] == b[6] and a[6] == b[5]  # collision sets swap


def test_frbr_language_mismatch_is_commensurability_anomaly() -> None:
    store = {
        "finlex://sd/2098/8/fin/main.xml": _akn_with_frbr(["1"], "swe"),  # wrong embedded lang
        "finlex://sd/2098/8/swe/main.xml": _akn_with_frbr(["1"], "swe"),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/8"]
    assert row.source_commensurate is False


def test_frbr_missing_is_unverifiable_not_mismatch() -> None:
    store = {
        "finlex://sd/2098/9/fin/main.xml": _akn_sections(["1"]),  # no FRBR meta
        "finlex://sd/2098/9/swe/main.xml": _akn_sections(["1"]),
    }
    row = {r.work_id: r for r in fpa.assess(_FakeArchive(store)).rows}["2098/9"]
    assert row.source_commensurate is None
    assert row.align_status == "exact"  # commensurability is orthogonal to the verdict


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
        # Target a deterministic subset of BOTH-originals works (the alignable
        # population); a lexicographic prefix is dominated by ancient fin-only
        # works with no Swedish original and would report analyzable=0.
        buckets = _bucket_sources(archive)
        both = sorted(s for s in buckets.work_universe() if s in buckets.originals["fin"] and s in buckets.originals["swe"])
        account = fpa.assess(archive, works=both[:400])
    finally:
        archive.close()
    st = account.summary["statuses"]
    assert account.summary["work_count"] == 400
    analyzable = (
        st["exact"] + st["divergent"] + st["structural_divergent"] + st["normalization_collision"]
    )
    assert analyzable == 400  # every both-originals work here is analyzable
    # Label binding is the norm: the majority of topology-matching works have
    # exact normalized universes (full corpus: 90.4%).
    assert st["exact"] / analyzable > 0.5
