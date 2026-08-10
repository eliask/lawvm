"""Cross-language parallel-text invariant witness (fin<->swe).

Gates the three contract cases (matching invariants -> clean; a seeded digit /
confusability misread -> flagged; a pure prose difference -> NOT flagged) plus
the citation year-canonicalisation, kind selection, determinism, and the driver's
seed-injector / rendering surfaces.
"""
from __future__ import annotations

import pytest

from lawvm.ingest.parallel_text_witness import (
    ALL_KINDS,
    FINLEX_INVARIANT_SPEC,
    FINLEX_VIEWER_INVARIANT_SPEC,
    InvariantSpec,
    KIND_CITATION,
    KIND_DECIMAL,
    KIND_INTEGER,
    KIND_SYMBOL,
    KIND_DATE,
    cross_check_parallel_text,
    extract_invariant_tokens,
    witness_pair,
)


# ---------------------------------------------------------------------------
# Contract case 1 — matching invariants (with different prose) -> clean
# ---------------------------------------------------------------------------

def test_matching_citations_clean_despite_different_prose() -> None:
    fin = "Muutetaan lain (668/2013) 3 § ja asetuksen (1105/1990) 2 momentti."
    swe = "Andras 3 § i lagen 668/2013 och 2 mom. i forordningen (1105/90)."
    # Same citations, entirely different Swedish prose -> no disagreement.
    assert cross_check_parallel_text(fin, swe) == ()


def test_two_and_four_digit_year_forms_collapse() -> None:
    # The legitimate 2-digit/4-digit formatting split must not fire.
    assert cross_check_parallel_text("laki (935/1973)", "lag (935/73)") == ()
    # ... even when one document carries BOTH forms of the same statute.
    assert cross_check_parallel_text(
        "(1105/1990) ja (1105/90)", "(1105/90)"
    ) == ()


# ---------------------------------------------------------------------------
# Contract case 2 — a seeded digit / confusability misread IS flagged
# ---------------------------------------------------------------------------

def test_seeded_o_for_zero_misread_flagged() -> None:
    swe = "lagen 668/2013"
    fin_misread = "lain (668/2O13)"  # O read for 0 -> year no longer parses
    dis = cross_check_parallel_text(fin_misread, swe)
    assert len(dis) == 1
    d = dis[0]
    assert d.kind == KIND_CITATION
    assert d.canonical == "668/13"
    assert d.present_in == "swe"
    assert d.absent_from == "fin"


def test_seeded_digit_transposition_flagged_on_both_sides() -> None:
    swe = "lagen (668/2013)"
    fin_misread = "lain (688/2013)"  # 668 misread as 688
    dis = cross_check_parallel_text(fin_misread, swe)
    canon = {(d.canonical, d.present_in) for d in dis}
    assert ("688/13", "fin") in canon
    assert ("668/13", "swe") in canon


def test_seeded_number_misread_flagged_with_decimal_kind() -> None:
    spec = InvariantSpec(name="t", compare_kinds=(KIND_CITATION, KIND_DECIMAL))
    dis = cross_check_parallel_text("summa 1 500,00 euroa", "belopp 1 600,00 euro", spec=spec)
    canon = {(d.canonical, d.present_in) for d in dis}
    assert ("1500,00", "fin") in canon
    assert ("1600,00", "swe") in canon


# ---------------------------------------------------------------------------
# Contract case 3 — a pure prose difference is NOT flagged
# ---------------------------------------------------------------------------

def test_pure_prose_difference_not_flagged() -> None:
    # Different languages, NO invariant tokens at all -> nothing to compare.
    fin = "Tama laki tulee voimaan ensi tilassa kuten saadetaan."
    swe = "Denna lag trader i kraft sa snart som mojligt enligt vad som stadgas."
    assert cross_check_parallel_text(fin, swe) == ()


def test_spelled_out_numbers_are_not_tokens() -> None:
    # "kolme" / "tre" are prose, not digit tokens -> never compared.
    fin = "kolme kuukautta"
    swe = "tre manader"
    assert cross_check_parallel_text(fin, swe) == ()


def test_repetition_count_difference_does_not_fire() -> None:
    # A citation cited 3x in FI prose, 1x in SV, is still AGREEMENT (set semantics).
    fin = "(668/2013) ... (668/2013) ... (668/2013)"
    swe = "668/2013"
    assert cross_check_parallel_text(fin, swe) == ()


# ---------------------------------------------------------------------------
# Extraction / spec behaviour
# ---------------------------------------------------------------------------

def test_default_spec_compares_citations_only() -> None:
    assert FINLEX_INVARIANT_SPEC.compare_kinds == (KIND_CITATION,)
    # A bare integer difference does NOT fire under the default spec.
    assert cross_check_parallel_text("sivu 42", "sida 7") == ()


def test_viewer_profile_includes_numbers_and_context_typed_symbols() -> None:
    assert FINLEX_VIEWER_INVARIANT_SPEC.compare_kinds == (
        KIND_CITATION, KIND_DECIMAL, KIND_INTEGER, KIND_SYMBOL, KIND_DATE,
    )
    disagreements = cross_check_parallel_text(
        "A = 12,5; 42",
        "B = 13,5; 43",
        spec=FINLEX_VIEWER_INVARIANT_SPEC,
    )
    assert {item.kind for item in disagreements} == {KIND_DECIMAL, KIND_INTEGER, KIND_SYMBOL}


def test_viewer_profile_canonicalises_iso_and_dotted_dates() -> None:
    assert cross_check_parallel_text(
        "voimaan 2026-01-01", "träder i kraft 1.1.2026",
        spec=InvariantSpec(name="dates", compare_kinds=(KIND_DATE,)),
    ) == ()
    disagreements = cross_check_parallel_text(
        "voimaan 2026-01-01", "träder i kraft 2.1.2026",
        spec=InvariantSpec(name="dates", compare_kinds=(KIND_DATE,)),
    )
    assert {(item.canonical, item.present_in) for item in disagreements} == {
        ("2026-01-01", "fin"), ("2026-01-02", "swe"),
    }


def test_integer_kind_is_opt_in_and_then_fires() -> None:
    spec = InvariantSpec(name="t", compare_kinds=(KIND_INTEGER,))
    dis = cross_check_parallel_text("sivu 42", "sida 7", spec=spec)
    canon = {(d.canonical, d.present_in) for d in dis}
    assert ("42", "fin") in canon
    assert ("7", "swe") in canon


def test_integer_kind_accepts_adjacent_sentence_punctuation() -> None:
    spec = InvariantSpec(name="t", compare_kinds=(KIND_INTEGER,))
    assert cross_check_parallel_text("vuonna 2024, luku 3.", "år 2024, kapitel 3.", spec=spec) == ()


def test_symbol_profile_compares_unique_context_typed_symbols_ignoring_order() -> None:
    spec = InvariantSpec(name="symbols", compare_kinds=(KIND_SYMBOL,))
    # Formula letters and protected operators are compared as a set.  The
    # language expressions may order independent clauses differently.
    assert cross_check_parallel_text("A + B ≥ 10; ±", "B + A ≥ 10; ±", spec=spec) == ()


def test_symbol_profile_warns_only_for_context_typed_difference() -> None:
    spec = InvariantSpec(name="symbols", compare_kinds=(KIND_SYMBOL,))
    dis = cross_check_parallel_text("x = A + 1; Å.", "x = B + 1; Ä.", spec=spec)
    canon = {(item.canonical, item.present_in) for item in dis}
    assert ("A", "fin") in canon
    assert ("B", "swe") in canon
    assert ("Å", "fin") in canon
    assert ("Ä", "swe") in canon
    # Ordinary initials are not symbols without formula/enumerator context.
    assert cross_check_parallel_text("Aino ja Bert", "Anna och Bo", spec=spec) == ()


def test_grouped_thousands_normalised() -> None:
    toks = extract_invariant_tokens(
        "1 234 567,89", InvariantSpec(name="t", compare_kinds=(KIND_DECIMAL,))
    )
    assert "1234567,89" in toks[KIND_DECIMAL]


def test_out_of_window_four_digit_year_not_a_citation() -> None:
    # 1234/5678: 5678 is outside the plausible year window -> not a citation.
    assert extract_invariant_tokens("ref 1234/5678", FINLEX_INVARIANT_SPEC)[
        KIND_CITATION
    ] == {}


def test_unknown_kind_rejected() -> None:
    with pytest.raises(ValueError):
        InvariantSpec(name="bad", compare_kinds=("no_such_kind",))


def test_all_kinds_exposed() -> None:
    assert set(ALL_KINDS) == {KIND_CITATION, KIND_DECIMAL, KIND_INTEGER, KIND_SYMBOL, KIND_DATE}


# ---------------------------------------------------------------------------
# Determinism + result wrapper
# ---------------------------------------------------------------------------

def test_deterministic_ordering() -> None:
    fin = "(1/2020) (2/2020) (3/2020)"
    swe = "(9/2020)"
    a = cross_check_parallel_text(fin, swe)
    b = cross_check_parallel_text(fin, swe)
    assert a == b
    # fin-only tokens (sorted) precede the swe-only token within the citation kind.
    labels = [d.present_in for d in a]
    assert labels == ["fin", "fin", "fin", "swe"]
    assert [d.canonical for d in a[:3]] == sorted(d.canonical for d in a[:3])


def test_witness_pair_agrees_flag() -> None:
    ok = witness_pair("p1", "(668/2013)", "668/2013")
    assert ok.agrees is True
    assert ok.pair_id == "p1"
    bad = witness_pair("p2", "(668/2013)", "(669/2013)")
    assert bad.agrees is False
    assert bad.disagreements


def test_never_raises_on_junk_input() -> None:
    # Empty / non-string-shaped content must not raise.
    assert cross_check_parallel_text("", "") == ()
    assert cross_check_parallel_text("///", "()()") == ()


# ---------------------------------------------------------------------------
# Driver — seed injector + rendering (hermetic, no farchive I/O)
# ---------------------------------------------------------------------------

def test_seed_injector_corrupts_exactly_one_citation() -> None:
    from lawvm.tools.fi_parallel_witness import _inject_confusable_misread

    text = "laki (668/2013) ja asetus (1105/1990)"
    seeded = _inject_confusable_misread(text)
    assert seeded != text
    # Comparing the corrupted read against the clean text flags the misread.
    dis = cross_check_parallel_text(seeded, text)
    assert dis
    # Only the first citation with a 0 is touched (668/2013 -> 668/2O13).
    assert "668/2O13" in seeded


def test_seed_injector_noop_without_zero_year() -> None:
    from lawvm.tools.fi_parallel_witness import _inject_confusable_misread

    text = "laki (668/1999)"  # no 0 in the year
    assert _inject_confusable_misread(text) == text


def test_render_text_and_json_on_synthetic_report() -> None:
    from lawvm.tools.fi_parallel_witness import (
        CensusReport,
        PairRecord,
        render_json,
        render_text,
    )

    res = witness_pair("finlex://sd/1/2/@/main.xml", "(668/2013)", "(669/2013)")
    clean = witness_pair("finlex://sd/3/4/@/main.xml", "(1/2020)", "(1/2020)")
    report = CensusReport(
        source="statute",
        records=(
            PairRecord("finlex://sd/1/2/@/main.xml", "disagreement", 2, res),
            PairRecord("finlex://sd/3/4/@/main.xml", "clean", 0, clean),
        ),
    )
    assert report.n_pairs == 2
    assert report.n_clean == 1
    assert report.n_disagreement == 1
    text = render_text(report)
    assert "disagreement=1" in text
    assert "668/13" in text
    import json as _json

    payload = _json.loads(render_json(report))
    assert payload["counts"]["disagreement"] == 1
    assert payload["disagreements"][0]["pair_id"] == "finlex://sd/1/2/@/main.xml"


def test_enumerate_pairs_rejects_unknown_source() -> None:
    from lawvm.tools.fi_parallel_witness import enumerate_pairs

    with pytest.raises(ValueError):
        enumerate_pairs("x", source="not_a_source")
