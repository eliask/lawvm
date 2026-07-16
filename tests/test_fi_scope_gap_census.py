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
    ScopeGapRow,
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
