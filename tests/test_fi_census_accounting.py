"""CI guard for the FI johtolause full-accounting census split (Pro P0 #4).

Two layers, mirroring the fallback-residue registry test:

* Structure tests (always run, corpus-free): the five bucket ids are the closed
  set the module advertises, and the result helpers behave.

* Corpus partition + invariant guard (archive-gated): runs the full-accounting
  census over the canonical corpus and asserts the HARD invariants of the
  "total accounting, not total ownership" terminal state:

    - ``legacy_fallback_unregistered == 0`` — the closed-set guarantee wired
      end-to-end: every decline the new parser surfaces to the fallback boundary
      maps to a registered residue class.
    - the five buckets PARTITION the corpus (sum == amendment-johtolause total).
    - ``genuine_delta_unclassified <= baseline`` — a NEW un-adjudicated parity
      miss fails CI (the parity regression the coarse census guards, now wired
      into the accounting partition).
    - ``grammar_owned_0delta >= floor`` — ownership regression fails CI.

  Skips cleanly when the canonical corpus is not linked, but MUST run and pass
  when it is.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lawvm.finland.johtolause.census_accounting import (
    CENSUS_ACCOUNTING_BUCKETS,
    CensusResidual,
    FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0,
    FI_JOHTOLAUSE_GENUINE_DELTA_DROP_RECOVERY_V0,
    FI_JOHTOLAUSE_GENUINE_DELTA_HUMAN_CORRECTIONS_V0,
    FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0,
    FI_JOHTOLAUSE_GENUINE_DELTA_UNCLASSIFIED_BASELINE,
    FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0,
    FI_JOHTOLAUSE_GRAMMAR_OWNED_0DELTA_FLOOR,
    census_accounting,
    format_accounting_report,
)
from lawvm.finland.johtolause.census_adjudication import (
    ADJUDICATION_SUB_REASONS,
    HUMAN_CORRECTED_OLD_WRONG,
    NEW_BETTER_RECOVERY,
    OLD_EXACT_DUPLICATE_ONLY,
    PROVENANCE_ONLY_DELTA,
)


# ---------------------------------------------------------------------------
# Structure (corpus-free, always run)
# ---------------------------------------------------------------------------
def test_bucket_ids_are_the_closed_five() -> None:
    assert CENSUS_ACCOUNTING_BUCKETS == (
        "grammar_owned_0delta",
        "legacy_fallback_registered",
        "legacy_fallback_unregistered",
        "genuine_delta_unclassified",
        "genuine_delta_adjudicated_fix",
    )
    assert len(set(CENSUS_ACCOUNTING_BUCKETS)) == 5


def test_extraction_failure_is_a_typed_census_residual(monkeypatch) -> None:
    """A corpus unit is retained when johtolause extraction fails."""
    import farchive
    import lawvm.finland.metadata as metadata
    import lawvm.finland.transparent_store as transparent_store
    import lawvm.tools.parse_bench as parse_bench

    class _Store:
        def list_statute_ids(self):
            return ["1/2020"]

        def read_source(self, _sid):
            return b"<akomaNtoso><body><p>witness</p></body></akomaNtoso>"

        def read_amendment(self, _sid):
            return None

    def _boom(_xb):
        raise RuntimeError("synthetic extraction failure")

    monkeypatch.setattr(farchive, "Farchive", lambda *_a, **_k: object())
    monkeypatch.setattr(transparent_store, "TransparentCorpusStore", lambda *_a, **_k: _Store())
    monkeypatch.setattr(parse_bench, "_archive_path", lambda: "synthetic.farchive")
    monkeypatch.setattr(metadata, "get_johtolause", _boom)

    result = census_accounting(limit=1)
    assert result.partition_total == 0
    assert len(result.residuals) == 1
    residual = result.residuals[0]
    assert isinstance(residual, CensusResidual)
    assert residual.statute_id == "1/2020"
    assert residual.reason_code == "johtolause_extraction_failure"
    assert "witness" in residual.source_snippet


def test_adjudication_ledger_holds_the_33_corrections() -> None:
    # The 2026-06-16 adjudication round moved 33 of the 37 genuine deltas into
    # the ledger as ``adjudicated_parser_correction`` (NEW right, OLD silently
    # dropped content). Of the other 4: the 3 parity_bugs {1995/551, 1991/1055,
    # 1989/117} were FIXED grammar-side (now byte-identical), and 2002/723 was
    # adjudicated as a replay-neutral witness-span normalization (its own class).
    assert len(FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0) == 33
    # The 3 fixed parity_bugs belong in NO classification set (they are 0-delta).
    fixed_parity = {"1995/551", "1991/1055", "1989/117"}
    assert FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0.isdisjoint(fixed_parity)
    assert FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0.isdisjoint(fixed_parity)
    # 2002/723 is witness-span-normalized, NOT a parser-correction.
    assert FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0 == {"2002/723"}
    assert "2002/723" not in FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0
    # The both-parser drop-recovery round added 12 NEW-better recoveries (6 nimike
    # + 4 labelled-subheading + 2 nojalla-authority), a class of its own.
    assert len(FI_JOHTOLAUSE_GENUINE_DELTA_DROP_RECOVERY_V0) == 12
    # The insertion-recovery round added NEW-better recoveries where the legacy
    # parser flattened/dropped a ``lisätään ... uusi X`` insertion to a bare ref
    # (or dropped the LISATA group); NEW emits the correct SurfaceInsertion. The
    # 2 later additions (2018/387, 2025/1253) are the same adjudicated class
    # (OLD bare ref / dropped alakohta; NEW SurfaceInsertion, 2025/1253
    # replay-pinned), taking the set from 5 to 7.
    assert len(FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0) == 7
    # The four adjudication sets are mutually disjoint (no sid double-counted).
    assert FI_JOHTOLAUSE_GENUINE_DELTA_DROP_RECOVERY_V0.isdisjoint(
        FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0
    )
    assert FI_JOHTOLAUSE_GENUINE_DELTA_DROP_RECOVERY_V0.isdisjoint(
        FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0
    )
    assert FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0.isdisjoint(
        FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0
    )
    assert FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0.isdisjoint(
        FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0
    )
    assert FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0.isdisjoint(
        FI_JOHTOLAUSE_GENUINE_DELTA_DROP_RECOVERY_V0
    )


def test_human_corrections_set_holds_the_four_category_c_cases() -> None:
    # Category-C corrections (NEW REPLACES a wrong OLD node, not pure addition)
    # cannot be soundly auto-detected by the content predicates and stay a
    # human-judged sid-list. P2's preservation check rejects each, routing them
    # here. The set is the 2 chapter-target corrections (1958/181, 1958/182) plus
    # the 2 move-group recoveries (2006/889, 2011/322).
    assert FI_JOHTOLAUSE_GENUINE_DELTA_HUMAN_CORRECTIONS_V0 == {
        "1958/181",
        "1958/182",
        "2006/889",
        "2011/322",
    }
    # Disjoint from the legacy adjudication sets (no sid double-counted).
    for other in (
        FI_JOHTOLAUSE_GENUINE_DELTA_ADJUDICATED_FIXES_V0,
        FI_JOHTOLAUSE_GENUINE_DELTA_WITNESS_SPAN_NORMALIZED_V0,
        FI_JOHTOLAUSE_GENUINE_DELTA_DROP_RECOVERY_V0,
        FI_JOHTOLAUSE_GENUINE_DELTA_INSERTION_RECOVERY_V0,
    ):
        assert FI_JOHTOLAUSE_GENUINE_DELTA_HUMAN_CORRECTIONS_V0.isdisjoint(other)


def test_adjudication_sub_reasons_are_the_closed_set() -> None:
    assert set(ADJUDICATION_SUB_REASONS) == {
        "provenance_only_delta",
        "new_better_recovery",
        "human_corrected_old_wrong",
        "span_normalized",
        "legacy_adjudicated",
        "old_exact_duplicate_only",
    }


def test_baselines_are_sane() -> None:
    assert FI_JOHTOLAUSE_GRAMMAR_OWNED_0DELTA_FLOOR > 0
    assert FI_JOHTOLAUSE_GENUINE_DELTA_UNCLASSIFIED_BASELINE >= 0


# ---------------------------------------------------------------------------
# Corpus partition + invariants (archive-gated)
# ---------------------------------------------------------------------------
def _canonical_corpus_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return False
    return (Path(root) / "data" / "finlex.farchive").exists()


@pytest.fixture(scope="module")
def _result():
    return census_accounting()


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_result_has_exactly_the_five_buckets(_result) -> None:
    assert set(_result.buckets) == set(CENSUS_ACCOUNTING_BUCKETS)


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_buckets_partition_the_corpus(_result) -> None:
    """The five buckets sum to the amendment-johtolause total — no leak."""
    assert _result.is_partition(), (
        f"PARTITION VIOLATION: buckets {_result.buckets} sum to "
        f"{_result.partition_total} but total amendment clauses = "
        f"{_result.total_amendment_clauses}"
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_legacy_fallback_unregistered_is_zero(_result) -> None:
    """Closed-set guarantee end-to-end: no un-accounted decline."""
    assert _result.buckets["legacy_fallback_unregistered"] == 0, (
        "legacy_fallback_unregistered != 0 — a decline the new parser surfaced to "
        "the fallback boundary maps to NO registered residue class. Register each "
        "in FI_JOHTOLAUSE_FALLBACK_RESIDUE_CLASSES_V0:\n  "
        + "\n  ".join(_result.unregistered_reasons)
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_genuine_delta_unclassified_within_baseline(_result) -> None:
    """A NEW un-adjudicated parity miss fails CI (parity regression guard)."""
    live = _result.buckets["genuine_delta_unclassified"]
    assert live <= FI_JOHTOLAUSE_GENUINE_DELTA_UNCLASSIFIED_BASELINE, (
        f"genuine_delta_unclassified {live} exceeds pinned baseline "
        f"{FI_JOHTOLAUSE_GENUINE_DELTA_UNCLASSIFIED_BASELINE}. A new owned clause "
        "diverges from the legacy parser without adjudication. Either fix the "
        "parity regression, adjudicate it (add its sid to the ledger), or bump "
        "the baseline deliberately. New unclassified sids include:\n  "
        + "\n  ".join(_result.unclassified_delta_sids[:20])
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_genuine_delta_adjudicated_fix_by_sub_reason(_result) -> None:
    """The adjudicated bucket is now content-driven (P1/P2) layered above the
    legacy/human sid-lists, and every adjudicated clause carries a sub-reason.

    Exact content-predicate counts are intentionally not pinned: an independent
    parser improvement may move a clause from a legacy sid-list into P1/P2/P3
    without changing the closed adjudicated total. Structural reconciliation is
    the durable assertion.
    """
    sub = _result.adjudication_sub_reason_counts
    assert set(sub) == set(ADJUDICATION_SUB_REASONS)
    assert sub[PROVENANCE_ONLY_DELTA] >= 0, sub
    assert sub[NEW_BETTER_RECOVERY] >= 0, sub
    assert sub[OLD_EXACT_DUPLICATE_ONLY] > 0, sub
    assert sub[HUMAN_CORRECTED_OLD_WRONG] == 4, sub
    # The sub-reasons sum to the adjudicated bucket (closed accounting).
    assert sum(sub.values()) == _result.buckets["genuine_delta_adjudicated_fix"]
    # The four category-C corrections all reached the human sid-list, which proves
    # P1/P2 correctly REJECTED them (fail-loud: corrections are not auto-detected).
    assert sub[HUMAN_CORRECTED_OLD_WRONG] == len(
        FI_JOHTOLAUSE_GENUINE_DELTA_HUMAN_CORRECTIONS_V0
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_grammar_owned_0delta_above_floor(_result) -> None:
    """Ownership regression guard: owned-and-byte-identical must not drop."""
    live = _result.buckets["grammar_owned_0delta"]
    assert live >= FI_JOHTOLAUSE_GRAMMAR_OWNED_0DELTA_FLOOR, (
        f"grammar_owned_0delta {live} dropped below pinned floor "
        f"{FI_JOHTOLAUSE_GRAMMAR_OWNED_0DELTA_FLOOR} — the new parser regressed on "
        "clauses it used to own byte-identically. If intended, lower the floor "
        "deliberately."
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_report_renders(_result) -> None:
    report = format_accounting_report(_result)
    assert "FULL-ACCOUNTING CENSUS" in report
    assert "partition sum" in report


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_witness_span_sid_is_structurally_equal_not_byte_equal() -> None:
    """Evidence + regression guard for the witness_span_normalized class.

    2002/723 differs OLD-vs-NEW only in witness ``source_span`` endpoints: the
    exact comparator reports a delta, but the structural comparator (which
    tolerates witness-span-only deltas) reports equal. If a future change makes
    it STRUCTURALLY diverge, this fails and the witness-span classification must
    be re-examined.
    """
    from farchive import Farchive

    from lawvm.finland.johtolause import surface_parse
    from lawvm.finland.johtolause.grammar import parser as new_parser
    from lawvm.finland.johtolause.grammar.diff import (
        compare_surface_models,
        compare_surface_models_structural,
        parse_text_with,
    )
    from lawvm.finland.metadata import get_johtolause
    from lawvm.finland.transparent_store import TransparentCorpusStore
    from lawvm.tools.parse_bench import _archive_path

    store = TransparentCorpusStore(Farchive(_archive_path(), readonly=True))
    xb = store.read_source("2002/723") or store.read_amendment("2002/723")
    assert xb is not None
    johto = get_johtolause(xb)
    old = parse_text_with(johto, surface_parse.parse)
    new = parse_text_with(johto, new_parser.parse)

    exact = compare_surface_models(old, new)
    assert not exact.equal, "expected a witness-span delta; got byte-identical"
    assert all(".witness.source_span" in d for d in exact.deltas), (
        f"2002/723 has a NON-witness-span delta: {exact.deltas}"
    )
    assert compare_surface_models_structural(old, new).equal
