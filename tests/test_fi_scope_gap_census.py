"""Determinism + provenance-derivation tests for the LS-05 scope-gap census (T4a).

Covers two units:

* :class:`lawvm.finland.apply_op_closure_sweeps.ScopeGapProvenance` — the additive
  typed provenance the LS-05 finding now records (producer family / frontend path
  / scope source), derived purely from a ``ResolvedOp``.
* :mod:`lawvm.tools.fi_scope_confidence_gap_census` — the pure census builder that
  groups the frozen gap population. Determinism is asserted hermetically over a
  fixed synthetic row fixture (no corpus, no replay), and pinned against a
  committed golden JSON artifact.
"""

from __future__ import annotations

import json
from pathlib import Path

from lawvm.core.target_scope import TargetUnitKind
from lawvm.finland.apply_op_closure_sweeps import ScopeGapProvenance
from lawvm.finland.ops import AmendmentOp, OpType, ResolvedOp
from lawvm.tools.fi_scope_confidence_gap_census import (
    TOP_SHAPE_LIMIT,
    RecurrenceShape,
    ScopeGapCensus,
    ScopeGapRow,
    StatuteCompileFailure,
    build_census,
)

_GOLDEN = Path(__file__).parent / "data" / "fi_scope_gap_census_golden.json"


def _rop(
    *,
    op_type: OpType = OpType.REPLACE,
    target_norm: str = "27",
    target_unit_kind: TargetUnitKind = "section",
    scope_provenance_tags: tuple[str, ...] = (),
) -> ResolvedOp:
    op = AmendmentOp(
        op_id="synthetic",
        op_type=op_type,
        target_section=target_norm,
        target_unit_kind=target_unit_kind,
        source_statute="1/1",
        scope_provenance_tags=scope_provenance_tags,
    )
    return ResolvedOp(
        op=op,
        muutos_ir=None,
        cross_ir=None,
        amend_sub_ir=None,
        target_norm=target_norm,
        target_unit_kind=target_unit_kind,
        _op_type_seed=op_type,
        scope_provenance_tags=scope_provenance_tags,
    )


# ---------------------------------------------------------------------------
# ScopeGapProvenance.for_op — the additive provenance derivation
# ---------------------------------------------------------------------------


def test_scope_gap_provenance_grammar_no_recovery() -> None:
    """A grammar-parsed op with no recovery stamp and no scope signal."""
    prov = ScopeGapProvenance.for_op(_rop())
    assert prov.producer_family == "grammar_no_recovery"
    assert prov.frontend_path == "grammar"
    assert prov.scope_source == "absent"


def test_scope_gap_provenance_recovered_scope_unresolved_tags() -> None:
    """An op carrying an unresolved scope tag is a recovered:scope gap.

    The tag is outside the recognized scope-witness namespace, so the op still
    reaches apply with ``resolved_scope_confidence is None`` (a real gap); the
    census records WHICH recovery recognizer and WHICH unresolved tag.
    """
    rop = _rop(
        op_type=OpType.RENUMBER,
        scope_provenance_tags=("chapter_scope_from_unique_live_section",),
    )
    # Precondition: this really is a gap (no resolved witness).
    assert rop.resolved_scope_confidence is None
    prov = ScopeGapProvenance.for_op(rop)
    assert prov.producer_family == "recovered:scope"
    assert prov.frontend_path == "chapter_scope_from_unique_live_section"
    assert prov.scope_source == "unresolved_tags:chapter_scope_from_unique_live_section"


# ---------------------------------------------------------------------------
# Census builder — determinism + grouping
# ---------------------------------------------------------------------------


def _synthetic_rows() -> tuple[ScopeGapRow, ...]:
    """A fixed synthetic gap population spanning several census dimensions.

    Deliberately includes more than :data:`TOP_SHAPE_LIMIT` distinct recurrence
    shapes (via the ``extra:<i>`` frontend paths) so the top-N truncation and its
    tie-break ordering are exercised.
    """
    rows: list[ScopeGapRow] = []

    def add(n: int, **kw: str) -> None:
        base = {
            "source_statute": "1990/1295",
            "op_id": "op",
            "op_type": "REPLACE",
            "target_unit_kind": "section",
            "target_norm": "27",
            "producer_family": "grammar_no_recovery",
            "frontend_path": "grammar",
            "scope_source": "absent",
        }
        base.update(kw)
        for i in range(n):
            rows.append(ScopeGapRow(**{**base, "op_id": f"{base['op_id']}_{i}"}))

    add(50)  # dominant shape
    add(20, op_type="INSERT")
    add(9, producer_family="recovered:body", frontend_path="uncovered_body_recovery")
    add(
        4,
        producer_family="recovered:scope",
        frontend_path="chapter_scope_from_unique_live_section",
        scope_source="unresolved_tags:chapter_scope_from_unique_live_section",
    )
    add(3, source_statute="2009/953", op_type="REPEAL")
    add(2, target_unit_kind="chapter")
    # 25 singleton shapes to overflow the top-20 cut.
    for i in range(25):
        add(1, frontend_path=f"extra:{i:02d}")
    return tuple(rows)


def test_census_is_deterministic_across_builds() -> None:
    """Two builds from the same rows produce byte-identical JSON."""
    rows = _synthetic_rows()
    first = build_census(rows).to_json()
    second = build_census(list(reversed(rows))).to_json()
    # Row order must not change the census (counts + total order are stable).
    assert first == second


def test_census_grouping_and_top_shape_truncation() -> None:
    rows = _synthetic_rows()
    census = build_census(rows)
    assert census.total_gaps == len(rows)
    # by_producer_family ranked by descending count then key.
    counts = dict(census.by_producer_family)
    assert counts["recovered:body"] == 9
    assert counts["recovered:scope"] == 4
    # grammar_no_recovery dominates.
    assert census.by_producer_family[0][0] == "grammar_no_recovery"
    # top shapes are truncated to the limit and sorted count-desc.
    assert len(census.top_recurrence_shapes) == TOP_SHAPE_LIMIT
    top_shape, top_count = census.top_recurrence_shapes[0]
    assert top_count == 50
    assert isinstance(top_shape, RecurrenceShape)
    ordered_counts = [c for _, c in census.top_recurrence_shapes]
    assert ordered_counts == sorted(ordered_counts, reverse=True)


def test_census_matches_committed_golden() -> None:
    """The census over the fixed fixture equals the committed golden artifact."""
    census = build_census(_synthetic_rows())
    golden = json.loads(_GOLDEN.read_text(encoding="utf-8"))
    assert census.as_jsonable() == golden


# ---------------------------------------------------------------------------
# Census ≠ coverage — the fail-loud honesty partitions (T4a)
# ---------------------------------------------------------------------------


def test_all_succeeded_census_is_complete() -> None:
    """With no failures the census is complete and succeeded == attempted."""
    census = build_census(_synthetic_rows())
    assert census.is_complete is True
    assert census.failed_statutes == ()
    # attempted defaults to the distinct source statutes of the rows.
    assert set(census.attempted_statutes) == {"1990/1295", "2009/953"}
    assert census.succeeded_statutes == census.attempted_statutes
    assert census.gap_population_scope == "succeeded_only"


def test_failed_statute_lands_in_failed_partition_and_does_not_inflate_coverage() -> None:
    """A failed statute is surfaced in ``failed`` and NOT counted as surveyed.

    This is the reliance-critical guarantee: a compilation failure must not be
    swallowed into a success that makes a partial survey look like coverage. The
    failed statute:
      * appears in ``attempted`` (it was requested),
      * does NOT appear in ``succeeded`` (the gap-count universe),
      * appears as a typed :class:`StatuteCompileFailure` in ``failed``,
      * flips ``is_complete`` to false, and
      * contributes ZERO gaps (total_gaps reflects the succeeded subset only).
    """
    rows = _synthetic_rows()  # gaps only from statutes that compiled
    failure = StatuteCompileFailure(
        statute_id="2015/1480",
        error_type="CorpusLookupError",
        message="artifact not found",
    )
    census = build_census(
        rows,
        attempted=("1990/1295", "2009/953", "2015/1480"),
        failed=(failure,),
    )
    assert census.is_complete is False
    assert census.attempted_statutes == ("1990/1295", "2009/953", "2015/1480")
    # The failed statute is excluded from the surveyed (succeeded) universe.
    assert census.succeeded_statutes == ("1990/1295", "2009/953")
    assert "2015/1480" not in census.succeeded_statutes
    assert census.failed_statutes == (failure,)
    # The failed statute contributed no gaps: total is the succeeded population.
    assert census.total_gaps == len(rows)
    # And the JSON payload makes the split explicit and consumable.
    payload = census.as_jsonable()
    assert payload["gap_population_scope"] == "succeeded_only"
    coverage = payload["coverage"]
    assert coverage["is_complete"] is False
    assert coverage["attempted_count"] == 3
    assert coverage["succeeded_count"] == 2
    assert coverage["failed_count"] == 1
    assert coverage["failed"] == [
        {
            "statute_id": "2015/1480",
            "error_type": "CorpusLookupError",
            "message": "artifact not found",
        }
    ]
    assert "2015/1480" not in coverage["succeeded"]


def test_zero_gap_succeeded_statute_is_visible_and_complete() -> None:
    """A statute that compiled with zero gaps stays in ``succeeded`` (complete)."""
    census = build_census(
        (),
        attempted=("1990/1295",),
        failed=(),
    )
    assert census.total_gaps == 0
    assert census.is_complete is True
    assert census.attempted_statutes == ("1990/1295",)
    assert census.succeeded_statutes == ("1990/1295",)
    assert census.failed_statutes == ()


def test_failures_are_sorted_deterministically() -> None:
    """The failed partition is a deterministic sorted tuple (byte-stable output)."""
    f_b = StatuteCompileFailure("2009/953", "ValueError", "b")
    f_a = StatuteCompileFailure("1990/1295", "KeyError", "a")
    census = build_census(
        (),
        attempted=("1990/1295", "2009/953"),
        failed=(f_b, f_a),
    )
    assert census.failed_statutes == (f_a, f_b)
    assert isinstance(census, ScopeGapCensus)


def test_statute_compile_failure_from_exception() -> None:
    """``from_exception`` captures the typed error name + message, not a blob."""
    failure = StatuteCompileFailure.from_exception(
        "1990/1295", ValueError("boom")
    )
    assert failure.statute_id == "1990/1295"
    assert failure.error_type == "ValueError"
    assert failure.message == "boom"
