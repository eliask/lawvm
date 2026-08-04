"""CI guard for the whole-corpus legacy_reference_fallback coverage census.

This is the retained-residual evidence the typed-path goal names: the
``legacy_reference_fallback`` lane is retained ONLY with full-corpus coverage
proof that each firing is load-bearing. The census
(:mod:`lawvm.finland.johtolause.fallback_coverage_census`) is that proof; this
guard pins it.

Two layers:

* Registry/JSON-shape tests (always run, corpus-free): the bucket set is closed,
  the MIGRATABLE TODO is the pinned set, the JSON serialization is deterministic
  and round-trips the partition.

* Corpus census guard (archive-gated): runs the whole-corpus census via the
  production ``parse_clause`` and asserts:
    (a) the three buckets PARTITION the fallback firings (no leak);
    (b) MIGRATABLE == the pinned baseline (0) — any NEW migratable-shaped firing
        beyond the pinned TODO fails loudly rather than hiding in LOAD_BEARING;
    (c) LOAD_BEARING <= its pinned baseline — no silent growth in the retained,
        deletion-blocking residue;
    (d) every LOAD_BEARING firing carries >= 1 production op (the load-bearing
        witness) and every NON_AMENDMENT firing carries 0 ops (no-op fallback) —
        enforced structurally by the census classifier and re-asserted here via
        the per-reason witness samples being well-formed.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import lawvm.finland.johtolause.fallback_coverage_census as coverage_census
from lawvm.finland.johtolause.fallback_coverage_census import (
    FALLBACK_COVERAGE_BUCKETS,
    FI_FALLBACK_MIGRATABLE_TODO_V0,
    FallbackCoverageScanRow,
    FallbackParentReplayImpact,
    FallbackReplayImpactStatus,
    census_fallback_coverage,
    rank_load_bearing_replay_impact,
    result_to_json,
)


# ---------------------------------------------------------------------------
# Pinned baselines. A human bumps these deliberately when the census
# legitimately changes (e.g. after migrating a sub-shape into the grammar, which
# REMOVES firings from LOAD_BEARING, the count drops and the ceiling can be
# tightened). The guard fails on un-bumped growth in the wrong direction.
#
# Measured live on the full canonical corpus at semantic head
# 1a68d9683591e32c44a9cfc4f9ad3f1906b16e3e (the current census orchestration
# head is cf35af70f6e52280f1ee65ba28c4d481d84c6a03).
# ---------------------------------------------------------------------------
#: Ceiling on the genuinely deletion-blocking residue (legacy fallback emits
#: >= 1 production op the grammar declines). Growth above this without a
#: deliberate bump means a NEW shape started firing the fallback with real ops —
#: a regression the typed-path goal must catch.
FI_FALLBACK_LOAD_BEARING_CEILING: int = 611

#: The MIGRATABLE bucket must equal the pinned TODO size. Today 0: every
#: op-bearing fallback firing is either genuinely LOAD_BEARING or already
#: migrated out of the fallback. A NEW cleanly-migratable shape pushes this above
#: the pinned size and fails CI, forcing an explicit human disposition.
FI_FALLBACK_MIGRATABLE_BASELINE: int = len(FI_FALLBACK_MIGRATABLE_TODO_V0)


# ---------------------------------------------------------------------------
# Registry / JSON-shape (corpus-free, always run)
# ---------------------------------------------------------------------------
def test_bucket_set_is_closed_three() -> None:
    assert FALLBACK_COVERAGE_BUCKETS == ("NON_AMENDMENT", "LOAD_BEARING", "MIGRATABLE")
    assert len(set(FALLBACK_COVERAGE_BUCKETS)) == 3


def test_migratable_todo_is_pinned_set() -> None:
    # The MIGRATABLE TODO is a deliberate human-curated set; baseline tracks it.
    assert isinstance(FI_FALLBACK_MIGRATABLE_TODO_V0, frozenset)
    assert FI_FALLBACK_MIGRATABLE_BASELINE == len(FI_FALLBACK_MIGRATABLE_TODO_V0)


def test_parallel_census_uses_finite_bounded_pool_generations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production mapping recycles children without the executor exit race."""
    pool_kwargs: list[dict[str, int]] = []
    imap_chunksizes: list[int] = []

    class FakePool:
        def __init__(self, **kwargs: int) -> None:
            pool_kwargs.append(kwargs)

        def __enter__(self) -> "FakePool":
            return self

        def __exit__(self, *args: object) -> None:
            del args

        def imap(
            self,
            worker,
            items,
            *,
            chunksize: int,
        ):
            imap_chunksizes.append(chunksize)
            return map(worker, items)

    class FakeContext:
        Pool = FakePool

    requested_contexts: list[str] = []

    def fake_get_context(name: str) -> FakeContext:
        requested_contexts.append(name)
        return FakeContext()

    monkeypatch.setattr(
        coverage_census.multiprocessing,
        "get_context",
        fake_get_context,
    )
    results = tuple(
        coverage_census._map_in_recycling_pool(
            str.upper,
            ("a", "b", "c"),
            workers=1,
            max_tasks_per_child=1,
            chunksize=2,
        )
    )

    assert results == ("A", "B", "C")
    assert requested_contexts == ["spawn"]
    assert pool_kwargs == [{"processes": 1}, {"processes": 1}]
    assert imap_chunksizes == [2, 2]


def test_scan_store_reuses_one_read_only_handle_per_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The scan worker does not reopen the multi-gigabyte archive per statute."""

    archive_calls: list[tuple[object, bool]] = []

    class FakeArchive:
        def __init__(self, path: object, *, readonly: bool) -> None:
            archive_calls.append((path, readonly))

    class FakeStore:
        def __init__(self, archive: FakeArchive) -> None:
            self.archive = archive

    import farchive
    import lawvm.finland.transparent_store as transparent_store
    import lawvm.tools.parse_bench as parse_bench

    monkeypatch.setattr(coverage_census, "_FALLBACK_SCAN_STORE", None)
    monkeypatch.setattr(farchive, "Farchive", FakeArchive)
    monkeypatch.setattr(transparent_store, "TransparentCorpusStore", FakeStore)
    monkeypatch.setattr(parse_bench, "_archive_path", lambda: "archive.farchive")

    first = coverage_census._fallback_scan_store()
    second = coverage_census._fallback_scan_store()

    assert first is second
    assert archive_calls == [("archive.farchive", True)]


def _load_bearing_row(
    statute_id: str,
    *,
    candidate_op_count: int,
) -> FallbackCoverageScanRow:
    return FallbackCoverageScanRow(
        statute_id=statute_id,
        parser_lane="legacy_reference_fallback",
        candidate_op_count=candidate_op_count,
        generalized_reason=f"reason:{statute_id}",
        candidate_op_kind_counts=(("M|P", candidate_op_count),),
    )


def test_replay_impact_ranking_uses_real_products_before_candidate_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A one-op PIT result outranks a hundred un-applied candidates."""

    def fake_replay(
        task: tuple[str, tuple[str, ...]],
    ) -> tuple[FallbackParentReplayImpact, ...]:
        parent_id, amendment_ids = task
        return tuple(
            FallbackParentReplayImpact(
                amendment_id=amendment_id,
                parent_statute_id=parent_id,
                status=(
                    FallbackReplayImpactStatus.PIT_VERSION_EMITTED
                    if amendment_id == "2002/2"
                    else FallbackReplayImpactStatus.COMPILED_NOT_APPLIED
                ),
                canonical_op_ids=(f"{amendment_id}:op",),
                pit_addresses=(
                    ("section:1",)
                    if amendment_id == "2002/2"
                    else ()
                ),
            )
            for amendment_id in amendment_ids
        )

    monkeypatch.setattr(
        coverage_census,
        "_replay_parent_impacts",
        fake_replay,
    )
    rows = (
        _load_bearing_row("2001/1", candidate_op_count=100),
        _load_bearing_row("2002/2", candidate_op_count=1),
        _load_bearing_row("2003/3", candidate_op_count=50),
    )
    ranked = rank_load_bearing_replay_impact(
        rows,
        workers=1,
        amendment_children={
            "parent/A": ("2001/1",),
            "parent/B": ("2002/2",),
        },
    )

    assert tuple(row.statute_id for row in ranked) == (
        "2002/2",
        "2001/1",
        "2003/3",
    )
    assert tuple(row.status for row in ranked) == (
        FallbackReplayImpactStatus.PIT_VERSION_EMITTED,
        FallbackReplayImpactStatus.COMPILED_NOT_APPLIED,
        FallbackReplayImpactStatus.NOT_INDEXED,
    )
    assert ranked[2].parent_impacts[0].diagnostic_code == (
        "fi_fallback_impact_amendment_not_indexed"
    )


def test_replay_exception_is_a_localized_typed_partition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A production replay/compiler exception does not drop either amendment."""

    def raising_replay(*, request: object, sinks: object) -> object:
        del request, sinks
        raise RuntimeError("synthetic compile boundary failure")

    monkeypatch.setattr(
        "lawvm.finland.replay_entrypoint.replay_xml",
        raising_replay,
    )
    impacts = coverage_census._replay_parent_impacts(
        ("parent/A", ("2001/1", "2001/2"))
    )

    assert tuple(item.amendment_id for item in impacts) == (
        "2001/1",
        "2001/2",
    )
    assert all(
        item.status is FallbackReplayImpactStatus.REPLAY_FAILED
        and item.diagnostic_code == "fi_fallback_impact_replay_failed"
        and "synthetic compile boundary failure" in item.diagnostic
        for item in impacts
    )


def test_unresolved_parent_is_not_reported_as_compiler_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing historical base is a source-availability residual, not replay loss."""

    def raising_replay(*, request: object, sinks: object) -> object:
        del request, sinks
        raise RuntimeError(
            "FI_STATUTE_ID_UNRESOLVED: säädös id '1983/150' did not resolve"
        )

    monkeypatch.setattr(
        "lawvm.finland.replay_entrypoint.replay_xml",
        raising_replay,
    )
    impacts = coverage_census._replay_parent_impacts(("1983/150", ("2001/1",)))

    assert impacts[0].status is FallbackReplayImpactStatus.PARENT_SOURCE_UNAVAILABLE
    assert impacts[0].diagnostic_code == (
        "fi_fallback_impact_parent_source_unavailable"
    )


def test_completed_replay_impact_status_partition_is_closed() -> None:
    def status(
        *,
        timelines: bool = True,
        pit: int = 0,
        applied: int = 0,
        receipts: int = 0,
        failed_ops: int = 0,
        failed_mutations: int = 0,
        canonical: int = 0,
    ) -> FallbackReplayImpactStatus:
        return coverage_census._parent_impact_status(
            timelines_available=timelines,
            pit_address_count=pit,
            applied_mutation_count=applied,
            anchored_write_receipt_count=receipts,
            failed_operation_count=failed_ops,
            failed_mutation_count=failed_mutations,
            canonical_op_count=canonical,
        )

    assert status(timelines=False) is FallbackReplayImpactStatus.PIT_PRODUCTS_UNAVAILABLE
    assert status(pit=1) is FallbackReplayImpactStatus.PIT_VERSION_EMITTED
    assert status(applied=1) is FallbackReplayImpactStatus.LANDED_WRITE_NO_PIT_VERSION
    assert status(receipts=1) is FallbackReplayImpactStatus.LANDED_WRITE_NO_PIT_VERSION
    assert status(failed_ops=1) is FallbackReplayImpactStatus.OPERATION_FAILED
    assert status(canonical=1) is FallbackReplayImpactStatus.COMPILED_NOT_APPLIED
    assert status() is FallbackReplayImpactStatus.NO_CANONICAL_OPERATION


# ---------------------------------------------------------------------------
# Corpus census guard (archive-gated)
# ---------------------------------------------------------------------------
def _canonical_corpus_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return False
    return (Path(root) / "data" / "finlex.farchive").exists()


@pytest.fixture(scope="module")
def _census():
    # Serial (workers=1) so the gated test stays robust under -n0 small shards and
    # does not spawn its own pool inside the test runner's worker.
    return census_fallback_coverage(workers=1)


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_census_partitions_fallback_firings(_census) -> None:
    """The three buckets sum to the total fallback firings (no leak)."""
    assert _census.is_partition(), (
        f"buckets {_census.buckets} sum to {_census.partition_total} but fallback "
        f"firings = {_census.total_fallback_firings}"
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_census_migratable_at_pinned_baseline(_census) -> None:
    """No un-disposed cleanly-migratable firing hides in the retained residue."""
    n = _census.buckets["MIGRATABLE"]
    assert n == FI_FALLBACK_MIGRATABLE_BASELINE, (
        f"MIGRATABLE count {n} != pinned baseline {FI_FALLBACK_MIGRATABLE_BASELINE}. "
        "A firing entered/left the MIGRATABLE TODO; update "
        "FI_FALLBACK_MIGRATABLE_TODO_V0 and this baseline deliberately."
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_census_load_bearing_does_not_exceed_ceiling(_census) -> None:
    """No silent growth in the retained deletion-blocking residue."""
    n = _census.buckets["LOAD_BEARING"]
    assert n <= FI_FALLBACK_LOAD_BEARING_CEILING, (
        f"LOAD_BEARING count {n} exceeds pinned ceiling "
        f"{FI_FALLBACK_LOAD_BEARING_CEILING}. A new shape started firing the legacy "
        "fallback with real ops — characterize it (migrate, or bump the ceiling "
        "deliberately with a witness)."
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_census_buckets_carry_op_witness(_census) -> None:
    """LOAD_BEARING reasons each have a sample; counts reconcile with buckets."""
    # Per-bucket reason counts must sum to the bucket totals (the witness ledger
    # is complete: every firing contributed its reason).
    assert (
        sum(_census.load_bearing_reason_counts.values())
        == _census.buckets["LOAD_BEARING"]
    )
    assert (
        sum(_census.non_amendment_reason_counts.values())
        == _census.buckets["NON_AMENDMENT"]
    )
    # Every LOAD_BEARING reason has a spot-audit sample drawn from its own bucket.
    for reason in _census.load_bearing_reason_counts:
        assert ("LOAD_BEARING", reason) in _census.reason_samples
    assert (
        set(_census.load_bearing_reason_candidate_op_counts)
        == set(_census.load_bearing_reason_counts)
    )
    assert all(
        _census.load_bearing_reason_candidate_op_counts[reason] >= statute_count
        for reason, statute_count in _census.load_bearing_reason_counts.items()
    )
    assert (
        sum(_census.load_bearing_reason_candidate_op_counts.values())
        == _census.load_bearing_candidate_op_count
    )
    assert (
        sum(_census.load_bearing_candidate_op_kind_counts.values())
        == _census.load_bearing_candidate_op_count
    )
    assert len(_census.load_bearing_rows) == _census.buckets["LOAD_BEARING"]
    assert tuple(row.statute_id for row in _census.load_bearing_rows) == tuple(
        sorted(row.statute_id for row in _census.load_bearing_rows)
    )
    assert all(
        row.parser_lane == "legacy_reference_fallback"
        and row.candidate_op_count >= 1
        and row.generalized_reason
        for row in _census.load_bearing_rows
    )
    assert (
        sum(row.candidate_op_count for row in _census.load_bearing_rows)
        == _census.load_bearing_candidate_op_count
    )


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_census_json_is_deterministic_and_complete(_census) -> None:
    """The machine-readable JSON round-trips the partition and is reproducible."""
    j1 = result_to_json(_census)
    j2 = result_to_json(_census)
    assert j1 == j2
    assert j1["schema"] == "fi_fallback_coverage_census.v3"
    assert j1["partition_ok"] is True
    assert set(j1["buckets"]) == set(FALLBACK_COVERAGE_BUCKETS)
    assert sum(j1["buckets"].values()) == j1["total_fallback_firings"]
    assert (
        sum(j1["load_bearing_reason_candidate_op_counts"].values())
        == j1["load_bearing_candidate_op_count"]
    )
    assert (
        sum(j1["load_bearing_candidate_op_kind_counts"].values())
        == j1["load_bearing_candidate_op_count"]
    )
    assert len(j1["load_bearing_rows"]) == j1["buckets"]["LOAD_BEARING"]
    assert all(
        "grammar_decline_evidence" in row
        for row in j1["load_bearing_rows"]
    )
    assert sum(
        row["candidate_op_count"] for row in j1["load_bearing_rows"]
    ) == j1["load_bearing_candidate_op_count"]
    assert j1["replay_impact_measured"] is False
    assert j1["replay_impact_partition_ok"] is None
    assert j1["load_bearing_replay_impact_rows"] is None


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)
@pytest.mark.slow
def test_replay_impact_drives_one_real_production_parent() -> None:
    """Bounded real witness: fallback → index → replay → timeline owners."""
    scan_row = coverage_census._scan_one("1950/359")
    assert scan_row is not None
    assert scan_row.parser_lane == "legacy_reference_fallback"
    assert scan_row.candidate_op_count >= 1

    ranked = rank_load_bearing_replay_impact(
        (scan_row,),
        workers=1,
        amendment_children={"1948/404": ("1950/359",)},
    )

    assert len(ranked) == 1
    row = ranked[0]
    assert row.statute_id == "1950/359"
    assert row.parent_impacts[0].parent_statute_id == "1948/404"
    assert row.status not in {
        FallbackReplayImpactStatus.NOT_INDEXED,
        FallbackReplayImpactStatus.REPLAY_FAILED,
        FallbackReplayImpactStatus.PIT_PRODUCTS_UNAVAILABLE,
    }
    assert (
        row.pit_address_count
        + row.applied_mutation_count
        + row.canonical_op_count
        + row.failed_operation_count
        > 0
    )
