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

import contextlib
from dataclasses import replace as dc_replace
import io
import json
from pathlib import Path

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.resolver_binding import (
    RUNG_SCOPED_FIND,
    RUNG_UNIQUE_GLOBAL_FALLBACK,
    ResolverBinding,
    binding_id_for,
)
from lawvm.core.semantic_types import FacetKind
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.target_scope import TargetUnitKind
from lawvm.finland.apply_op_closure_sweeps import (
    SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE,
    SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
    SCOPE_CONFIDENCE_TOTALITY_OWNER,
    ScopeConfidenceEvidenceReason,
    ScopeConfidenceResidualReason,
    ScopeConfidenceTotalityFacts,
    ScopeGapProvenance,
    scope_confidence_totality_facts,
    scope_confidence_totality_finding,
    scope_confidence_totality_finding_from_facts,
)
from lawvm.finland.apply_policy import (
    SECTION_LADDER_POLICY_ID,
    FiSectionResolverAttempt,
)
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ResolvedOp,
    SectionPathResolution,
)
from lawvm.finland.target_selector_facades import (
    fi_chapter_target,
    fi_part_target,
    fi_section_target,
)
from lawvm.tools.fi_scope_confidence_gap_census import (
    TOP_SHAPE_LIMIT,
    RecurrenceShape,
    ScopeConfidenceProducerRow,
    ScopeGapCensus,
    ScopeGapRow,
    StatuteCompileFailure,
    _scope_census_worker_context,
    build_census,
    build_producer_map,
    collect_scope_confidence_producer_rows,
    main,
    producer_map_for_statutes,
)


def test_scope_census_uses_runnable_posix_worker_context() -> None:
    """The bounded corpus census avoids forkserver socket setup when possible."""
    import multiprocessing as mp

    context = _scope_census_worker_context()
    if "fork" in mp.get_all_start_methods():
        assert context is not None
        assert context.get_start_method() == "fork"
    else:
        assert context is None

_GOLDEN = Path(__file__).parent / "data" / "fi_scope_gap_census_golden.json"
_PRODUCER_MAP_GOLDEN = (
    Path(__file__).parent / "data" / "fi_scope_confidence_producer_map_golden.json"
)


def _rop(
    *,
    op_type: OpType = OpType.REPLACE,
    target_norm: str = "27",
    target_unit_kind: TargetUnitKind = "section",
    scope_provenance_tags: tuple[str, ...] = (),
) -> ResolvedOp:
    target = {
        "chapter": fi_chapter_target,
        "part": fi_part_target,
        "section": fi_section_target,
    }[target_unit_kind](target_norm)
    op = AmendmentOp(
        op_id="synthetic",
        op_type=op_type,
        **target,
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


def test_scope_gap_provenance_unique_live_scope_has_typed_inferred_witness() -> None:
    """The runtime witness owns the tag before the gap-only audit classifier."""
    rop = _rop(
        op_type=OpType.RENUMBER,
        scope_provenance_tags=("chapter_scope_from_unique_live_section",),
    )
    assert rop.resolved_scope_confidence is not None
    assert rop.resolved_scope_confidence.rung_id == "inferred_from_live_unique"
    prov = ScopeGapProvenance.for_op(rop)
    assert prov.producer_family == "recovered:scope"
    assert prov.frontend_path == "chapter_scope_from_unique_live_section"
    # ``ScopeGapProvenance`` projects raw inputs for rows that reach the gap
    # branch. This op no longer reaches that branch because the runtime witness
    # above is present, but the classifier itself remains representation-stable.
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


# ---------------------------------------------------------------------------
# T4b — highest-volume grammar family: real evidence or typed residual
# ---------------------------------------------------------------------------


def _canonical_grammar_rop(
    *,
    canonical_target: LegalAddress,
    resolved_target: LegalAddress | None = None,
    source_statute: str = "2099/1",
) -> ResolvedOp:
    lo = LegalOperation(
        op_id="grammar/direct/5",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=canonical_target,
        source=OperationSource(statute_id=source_statute),
    )
    op = AmendmentOp(
        op_id=lo.op_id,
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        source_statute=source_statute,
        lo=lo,
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_address=canonical_target,
    )
    # Keep the canonical LegalOperation target distinct from the resolved
    # address consumed by replay.  ``from_amendment_op`` intentionally applies
    # the production heading-host projection while constructing a real op;
    # this fixture must exercise the post-write scope evidence classifier's
    # comparison against an independently supplied landed target.
    if resolved_target is not None:
        rop = dc_replace(rop, _target_address_override=resolved_target, intent=None)
    return rop


def test_grammar_canonical_target_passthrough_emits_real_evidence_not_gap() -> None:
    target = LegalAddress(path=(("section", "5"),))
    rop = _canonical_grammar_rop(canonical_target=target)
    finding = scope_confidence_totality_finding(rop=rop, source_statute="2099/1")
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE
    assert finding.blocking is False
    evidence = finding.detail["scope_evidence"]
    assert evidence["owner"] == SCOPE_CONFIDENCE_TOTALITY_OWNER
    assert evidence["reason_code"] == ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH.value
    assert evidence["rung_id"] == "explicit_source"
    assert evidence["canonical_target"] == evidence["resolved_target"]
    assert evidence["evidence_only"] is True
    assert evidence["authorizes_replay"] is False


def test_grammar_part_label_normalization_emits_typed_evidence_not_gap() -> None:
    """Roman source part labels may normalize to the live-tree identity label."""
    rop = _canonical_grammar_rop(
        canonical_target=LegalAddress(
            path=(("part", "IV"),),
            special=None,
        ),
        resolved_target=LegalAddress(
            path=(("part", "4"),),
            special=None,
        ),
        source_statute="2099/2",
    )
    finding = scope_confidence_totality_finding(rop=rop, source_statute="2099/2")
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE
    evidence = finding.detail["scope_evidence"]
    assert (
        evidence["reason_code"]
        == ScopeConfidenceEvidenceReason.CANONICAL_TARGET_NORMALIZED_EQUIVALENT.value
    )
    assert evidence["evidence_kind"] == "canonical_target_normalized_equivalence"
    assert evidence["canonical_target"]["path"] == (("part", "IV"),)
    assert evidence["resolved_target"]["path"] == (("part", "4"),)
    assert evidence["authorizes_replay"] is False


def test_grammar_part_label_non_equivalence_remains_typed_residual() -> None:
    """A different part is not hidden by the representation normalization."""
    rop = _canonical_grammar_rop(
        canonical_target=LegalAddress(path=(("part", "IV"),)),
        resolved_target=LegalAddress(path=(("part", "5"),)),
        source_statute="2099/3",
    )
    finding = scope_confidence_totality_finding(rop=rop, source_statute="2099/3")
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE
    residual = finding.detail["scope_residual"]
    assert residual["reason_code"] == ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED.value
    assert residual["authorizes_replay"] is False


def test_grammar_section_heading_host_normalization_emits_evidence_not_gap() -> None:
    """A body replace may normalize its heading facet onto the same section host."""
    rop = _canonical_grammar_rop(
        canonical_target=LegalAddress(
            path=(("section", "5"),),
            special=FacetKind.HEADING,
        ),
        resolved_target=LegalAddress(path=(("section", "5"),)),
        source_statute="2099/4",
    )
    finding = scope_confidence_totality_finding(rop=rop, source_statute="2099/4")
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE
    evidence = finding.detail["scope_evidence"]
    assert (
        evidence["reason_code"]
        == ScopeConfidenceEvidenceReason.CANONICAL_TARGET_FACET_NORMALIZED_EQUIVALENT.value
    )
    assert evidence["evidence_kind"] == "canonical_target_facet_normalized_equivalence"
    assert evidence["authorizes_replay"] is False


def test_grammar_section_intro_facet_change_remains_typed_residual() -> None:
    """Only the named heading-host projection is equivalent; intro is not."""
    rop = _canonical_grammar_rop(
        canonical_target=LegalAddress(
            path=(("section", "5"),),
            special=FacetKind.INTRO,
        ),
        resolved_target=LegalAddress(path=(("section", "5"),)),
        source_statute="2099/5",
    )
    finding = scope_confidence_totality_finding(rop=rop, source_statute="2099/5")
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE
    assert (
        finding.detail["scope_residual"]["reason_code"]
        == ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED.value
    )


def test_detached_typed_facts_use_the_same_canonical_finding_owner() -> None:
    target = LegalAddress(path=(("section", "5"),))
    rop = _canonical_grammar_rop(canonical_target=target)
    facts = scope_confidence_totality_facts(
        rop=rop,
        source_statute="2099/1",
    )

    assert type(facts) is ScopeConfidenceTotalityFacts
    assert facts.canonical_target == target
    assert facts.resolved_target == target
    assert scope_confidence_totality_finding_from_facts(facts) == (
        scope_confidence_totality_finding(
            rop=rop,
            source_statute="2099/1",
        )
    )


def test_selected_recovery_missing_canonical_operation_remains_residual() -> None:
    """A selected recovery family still fails closed without a canonical op."""

    facts = ScopeConfidenceTotalityFacts(
        scope_confidence_present=False,
        provenance=ScopeGapProvenance(
            producer_family="recovered:payload",
            frontend_path="rebase_duplicate_target_shifted_replace",
            scope_source="absent",
        ),
        op_id="recovered-op",
        op_type="INSERT",
        target_unit_kind="section",
        target_norm="3",
        source_statute="2099/8",
        legal_operation_present=False,
        canonical_operation_id="",
        bound_source_statute="",
        canonical_target=None,
        resolved_target=LegalAddress(path=(("chapter", "24"), ("section", "3"))),
    )

    finding = scope_confidence_totality_finding_from_facts(facts)
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE
    residual = finding.detail["scope_residual"]
    assert (
        residual["reason_code"]
        == ScopeConfidenceResidualReason.CANONICAL_LEGAL_OPERATION_MISSING.value
    )
    assert (
        residual["deferred_reason_code"]
        == ""
    )
    assert residual["canonical_target"]["path"] == ()
    assert residual["resolved_target"]["path"] == (
        ("chapter", "24"),
        ("section", "3"),
    )
    assert residual["authorizes_replay"] is False


def test_body_recovery_with_neutral_target_is_evidence_only() -> None:
    """The promoted body lane proves identity without minting scope authority."""

    target = LegalAddress(path=(("chapter", "24"), ("section", "3")))
    facts = ScopeConfidenceTotalityFacts(
        scope_confidence_present=False,
        provenance=ScopeGapProvenance(
            producer_family="recovered:body",
            frontend_path="uncovered_body_recovery",
            scope_source="absent",
        ),
        op_id="recovered-op",
        op_type="INSERT",
        target_unit_kind="section",
        target_norm="3",
        source_statute="2099/8",
        legal_operation_present=True,
        canonical_operation_id="recovered-op",
        bound_source_statute="2099/8",
        canonical_target=target,
        resolved_target=target,
    )

    finding = scope_confidence_totality_finding_from_facts(facts)
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE
    evidence = finding.detail["scope_evidence"]
    assert evidence["producer_family"] == "recovered:body"
    assert evidence["rung_id"] == ""
    assert evidence["authorizes_replay"] is False


def test_payload_recovery_with_neutral_target_is_evidence_only() -> None:
    """The promoted payload lane proves identity without replay authority."""

    target = LegalAddress(path=(("chapter", "24"), ("section", "3")))
    facts = ScopeConfidenceTotalityFacts(
        scope_confidence_present=False,
        provenance=ScopeGapProvenance(
            producer_family="recovered:payload",
            frontend_path="rebase_duplicate_target_shifted_replace",
            scope_source="absent",
        ),
        op_id="payload-recovered-op",
        op_type="REPLACE",
        target_unit_kind="section",
        target_norm="3",
        source_statute="2099/8",
        legal_operation_present=True,
        canonical_operation_id="payload-recovered-op",
        bound_source_statute="2099/8",
        canonical_target=target,
        resolved_target=target,
    )

    finding = scope_confidence_totality_finding_from_facts(facts)
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE
    evidence = finding.detail["scope_evidence"]
    assert evidence["producer_family"] == "recovered:payload"
    assert evidence["reason_code"] == ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH.value
    assert evidence["authorizes_replay"] is False


def test_payload_recovery_changed_target_remains_typed_residual() -> None:
    """Selecting payload accounting does not waive a target mismatch."""

    facts = ScopeConfidenceTotalityFacts(
        scope_confidence_present=False,
        provenance=ScopeGapProvenance(
            producer_family="recovered:payload",
            frontend_path="rebase_replaced_renumber_source",
            scope_source="absent",
        ),
        op_id="payload-recovered-op",
        op_type="REPLACE",
        target_unit_kind="section",
        target_norm="3",
        source_statute="2099/8",
        legal_operation_present=True,
        canonical_operation_id="payload-recovered-op",
        bound_source_statute="2099/8",
        canonical_target=LegalAddress(path=(("section", "3"),)),
        resolved_target=LegalAddress(path=(("chapter", "24"), ("section", "3"))),
    )

    finding = scope_confidence_totality_finding_from_facts(facts)
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE
    assert (
        finding.detail["scope_residual"]["reason_code"]
        == ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED.value
    )


def test_selected_scope_paths_are_evidence_only() -> None:
    """Named recovered-scope paths prove transport, never replay authority."""

    target = LegalAddress(path=(("section", "4"), ("subsection", "24")))
    for frontend_path in (
        "fi.historical_top_level_kohta_as_subsection",
        "item_and_moment_target_supplement",
        "repeal_reenact_normalized",
    ):
        facts = ScopeConfidenceTotalityFacts(
            scope_confidence_present=False,
            provenance=ScopeGapProvenance(
                producer_family="recovered:scope",
                frontend_path=frontend_path,
                scope_source="absent",
            ),
            op_id=f"scope-{frontend_path}",
            op_type="REPLACE",
            target_unit_kind="subsection",
            target_norm="4",
            source_statute="2099/8",
            legal_operation_present=True,
            canonical_operation_id=f"scope-{frontend_path}",
            bound_source_statute="2099/8",
            canonical_target=target,
            resolved_target=target,
        )

        finding = scope_confidence_totality_finding_from_facts(facts)
        assert finding is not None
        assert finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE
        assert finding.detail["scope_evidence"]["authorizes_replay"] is False


def test_real_historical_scope_path_is_evidence_only() -> None:
    """The 1992/147 historical producer reaches the real LS-05 seam."""

    with contextlib.redirect_stdout(io.StringIO()):
        rows, failures = collect_scope_confidence_producer_rows(
            ("1992/147",), replay_mode="legal_pit", workers=1
        )
    assert failures == ()
    historical = [
        row
        for row in rows
        if row.frontend_path == "fi.historical_top_level_kohta_as_subsection"
    ]
    assert len(historical) == 3
    assert all(row.disposition == "evidence" for row in historical)
    assert {row.source_statute for row in historical} == {"1995/337"}


def test_changed_target_remains_owned_typed_residual() -> None:
    canonical = LegalAddress(path=(("section", "5"),))
    resolved = LegalAddress(path=(("chapter", "2"), ("section", "5")))
    rop = _canonical_grammar_rop(
        canonical_target=canonical,
        resolved_target=resolved,
    )
    finding = scope_confidence_totality_finding(rop=rop, source_statute="2099/1")
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE
    residual = finding.detail["scope_residual"]
    assert residual["owner"] == SCOPE_CONFIDENCE_TOTALITY_OWNER
    assert residual["reason_code"] == ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED.value
    assert residual["canonical_target"] != residual["resolved_target"]
    assert residual["authorizes_replay"] is False


def test_part_prefix_change_remains_owned_typed_residual() -> None:
    """A live part binding is not evidence until its resolver witness is carried."""
    canonical = LegalAddress(path=(("section", "5"),))
    resolved = LegalAddress(
        path=(("hcontainer", ""), ("part", "4"), ("section", "5"))
    )
    rop = _canonical_grammar_rop(
        canonical_target=canonical,
        resolved_target=resolved,
        source_statute="2099/6",
    )
    finding = scope_confidence_totality_finding(rop=rop, source_statute="2099/6")
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE
    residual = finding.detail["scope_residual"]
    assert residual["reason_code"] == ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED.value
    assert residual["authorizes_replay"] is False


def _section_resolver_attempt(
    *,
    resolved: LegalAddress,
    rung_id: str = RUNG_SCOPED_FIND,
    binding_target: LegalAddress | None = None,
    fallback_used: bool = False,
    fallback_rule_id: str | None = None,
) -> FiSectionResolverAttempt:
    resolution = SectionPathResolution(path=resolved.path, rung_id=rung_id)
    target = binding_target or resolved
    binding_id = binding_id_for(
        op_label="[2099/7] REPLACE 5 §",
        target_text="section:5",
        rung_id=rung_id,
        target_path=target.path,
    )
    binding = ResolverBinding(
        binding_id=binding_id,
        op_label="[2099/7] REPLACE 5 §",
        target_text="section:5",
        target_path=target.path,
        binding_status="resolved",
        policy_id=SECTION_LADDER_POLICY_ID,
        rung_id=rung_id,
        fallback_used=fallback_used,
        fallback_rule_id=fallback_rule_id,
    )
    return FiSectionResolverAttempt(resolution=resolution, binding=binding)


def test_resolver_bound_part_prefix_emits_evidence_only() -> None:
    canonical = LegalAddress(path=(("section", "5"),))
    resolved = LegalAddress(
        path=(("hcontainer", ""), ("part", "4"), ("section", "5"))
    )
    rop = _canonical_grammar_rop(
        canonical_target=canonical,
        resolved_target=resolved,
        source_statute="2099/7",
    )
    finding = scope_confidence_totality_finding(
        rop=rop,
        source_statute="2099/7",
        resolver_attempt=_section_resolver_attempt(resolved=resolved),
    )
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE
    evidence = finding.detail["scope_evidence"]
    assert (
        evidence["reason_code"]
        == ScopeConfidenceEvidenceReason.CANONICAL_TARGET_RESOLVER_BOUND_EQUIVALENT.value
    )
    assert evidence["evidence_kind"] == "canonical_target_resolver_bound_equivalence"
    assert evidence["rung_id"] == RUNG_SCOPED_FIND
    assert evidence["resolver_binding"]["policy_id"] == SECTION_LADDER_POLICY_ID
    assert evidence["authorizes_replay"] is False


def test_resolver_fallback_binding_does_not_prove_scope_equivalence() -> None:
    canonical = LegalAddress(path=(("section", "5"),))
    resolved = LegalAddress(
        path=(("hcontainer", ""), ("part", "4"), ("section", "5"))
    )
    rop = _canonical_grammar_rop(
        canonical_target=canonical,
        resolved_target=resolved,
        source_statute="2099/8",
    )
    finding = scope_confidence_totality_finding(
        rop=rop,
        source_statute="2099/8",
        resolver_attempt=_section_resolver_attempt(
            resolved=resolved,
            rung_id=RUNG_UNIQUE_GLOBAL_FALLBACK,
            fallback_used=True,
            fallback_rule_id="live_unique_global_fallback",
        ),
    )
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE
    assert (
        finding.detail["scope_residual"]["reason_code"]
        == ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED.value
    )


def test_resolver_binding_target_mismatch_does_not_prove_scope_equivalence() -> None:
    canonical = LegalAddress(path=(("section", "5"),))
    resolved = LegalAddress(
        path=(("hcontainer", ""), ("part", "4"), ("section", "5"))
    )
    binding_target = LegalAddress(
        path=(("hcontainer", ""), ("part", "4"), ("section", "6"))
    )
    rop = _canonical_grammar_rop(
        canonical_target=canonical,
        resolved_target=resolved,
        source_statute="2099/9",
    )
    finding = scope_confidence_totality_finding(
        rop=rop,
        source_statute="2099/9",
        resolver_attempt=_section_resolver_attempt(
            resolved=resolved,
            binding_target=binding_target,
        ),
    )
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE


def test_resolver_bound_chapter_prefix_remains_typed_residual() -> None:
    canonical = LegalAddress(path=(("section", "5"),))
    resolved = LegalAddress(
        path=(("hcontainer", ""), ("chapter", "2"), ("section", "5"))
    )
    rop = _canonical_grammar_rop(
        canonical_target=canonical,
        resolved_target=resolved,
        source_statute="2099/10",
    )
    finding = scope_confidence_totality_finding(
        rop=rop,
        source_statute="2099/10",
        resolver_attempt=_section_resolver_attempt(resolved=resolved),
    )
    assert finding is not None
    assert finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE


def _synthetic_producer_rows() -> tuple[ScopeConfidenceProducerRow, ...]:
    """Partition the existing 113-row fixture into 70 proved + 43 residual rows."""

    out: list[ScopeConfidenceProducerRow] = []
    proved = 0
    for row in _synthetic_rows():
        can_prove = (
            row.producer_family == "grammar_no_recovery"
            and row.frontend_path == "grammar"
            and row.op_type in {"REPLACE", "INSERT"}
            and proved < 70
        )
        if can_prove:
            proved += 1
            out.append(
                ScopeConfidenceProducerRow(
                    disposition="evidence",
                    source_statute=row.source_statute,
                    compiled_statute=row.source_statute,
                    op_id=row.op_id,
                    op_type=row.op_type,
                    target_unit_kind=row.target_unit_kind,
                    target_norm=row.target_norm,
                    producer_family=row.producer_family,
                    frontend_path=row.frontend_path,
                    scope_source=row.scope_source,
                    owner=SCOPE_CONFIDENCE_TOTALITY_OWNER,
                    reason_code=ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH.value,
                    evidence_kind="canonical_target_passthrough",
                    rung_id="explicit_source",
                )
            )
            continue
        reason = (
            ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED.value
            if row.producer_family == "grammar_no_recovery"
            else ScopeConfidenceResidualReason.PRODUCER_FAMILY_NOT_SELECTED.value
        )
        out.append(
            ScopeConfidenceProducerRow(
                disposition="residual",
                source_statute=row.source_statute,
                compiled_statute=row.source_statute,
                op_id=row.op_id,
                op_type=row.op_type,
                target_unit_kind=row.target_unit_kind,
                target_norm=row.target_norm,
                producer_family=row.producer_family,
                frontend_path=row.frontend_path,
                scope_source=row.scope_source,
                owner=SCOPE_CONFIDENCE_TOTALITY_OWNER,
                reason_code=reason,
            )
        )
    assert proved == 70
    return tuple(out)


def test_producer_map_is_deterministic_and_top_family_drops() -> None:
    rows = _synthetic_producer_rows()
    first = build_producer_map(rows).to_json()
    second = build_producer_map(tuple(reversed(rows))).to_json()
    assert first == second
    report = build_producer_map(rows)
    deltas = {row.producer_family: row for row in report.selected_family_deltas()}
    assert set(deltas) == {"grammar_no_recovery", "recovered:body"}
    delta = deltas["grammar_no_recovery"]
    assert delta.before_fix_count == 100
    assert delta.evidence_count == 70
    assert delta.remaining_gap_count == 30
    assert delta.drop_count == 70
    assert deltas["recovered:body"].before_fix_count == 9
    assert deltas["recovered:body"].remaining_gap_count == 9
    assert report.total_before_fix == 113
    assert report.evidence_count == 70
    assert report.remaining_gap_count == 43
    assert report.by_residual_deferred_reason == (("", 43),)


def test_producer_row_preserves_selected_family_residual_reason() -> None:
    finding = scope_confidence_totality_finding_from_facts(
        ScopeConfidenceTotalityFacts(
            scope_confidence_present=False,
            provenance=ScopeGapProvenance(
                producer_family="recovered:payload",
                frontend_path="rebase_duplicate_target_shifted_replace",
                scope_source="absent",
            ),
            op_id="recovered-op",
            op_type="INSERT",
            target_unit_kind="section",
            target_norm="3",
            source_statute="2099/8",
            legal_operation_present=False,
            canonical_operation_id="",
            bound_source_statute="",
            canonical_target=None,
            resolved_target=LegalAddress(
                path=(("chapter", "24"), ("section", "3"))
            ),
        )
    )
    assert finding is not None
    row = ScopeConfidenceProducerRow.from_finding(finding)
    assert row.reason_code == ScopeConfidenceResidualReason.CANONICAL_LEGAL_OPERATION_MISSING.value
    assert row.deferred_reason_code == ""


def test_producer_map_matches_committed_golden() -> None:
    report = build_producer_map(_synthetic_producer_rows())
    golden = json.loads(_PRODUCER_MAP_GOLDEN.read_text(encoding="utf-8"))
    assert report.as_jsonable() == golden


def test_real_scope_gap_witness_statutes_have_no_unowned_residuals() -> None:
    report = producer_map_for_statutes(("1990/1295", "2009/953"))

    assert report.is_complete
    assert report.succeeded_statutes == ("1990/1295", "2009/953")
    assert report.remaining_gap_count == 0


def test_real_roman_part_scope_normalization_is_evidence_only() -> None:
    """The live 2015/303 part-heading witness is normalized, never guessed."""
    from lawvm.finland._compile import compile_fi_facade

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        facade = compile_fi_facade("2008/521", replay_mode="legal_pit")
    scope_rows = [
        finding
        for finding in facade.finding_ledger
        if finding.source_statute == "2015/303"
        and finding.kind
        in {SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE, SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE}
        and finding.detail.get("op_id") in {"op_1", "op_16"}
    ]
    assert len(scope_rows) == 2
    assert all(finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE for finding in scope_rows)
    assert {
        finding.detail["scope_evidence"]["reason_code"]
        for finding in scope_rows
    } == {ScopeConfidenceEvidenceReason.CANONICAL_TARGET_NORMALIZED_EQUIVALENT.value}
    assert all(
        finding.detail["scope_evidence"]["authorizes_replay"] is False
        for finding in scope_rows
    )


def test_real_mixed_chapter_insert_continuation_is_owned_by_chapter_payload() -> None:
    """A nested continuation must not become a duplicate sibling operation.

    ``2025/303`` has a mixed lead clause (new chapter ``2a`` plus a reference
    to section ``262``).  The source body places that section under the new
    chapter, so the chapter insertion owns it.  The grammar decline remains a
    typed residual; promoting it to a second item operation would violate
    payload ownership and mutation-boundary accounting.
    """
    from lawvm.finland._compile import compile_fi_facade

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        facade = compile_fi_facade("2017/320", replay_mode="legal_pit")

    chapter_ops = [
        op
        for op in facade.bundle.structural_ops
        if op.source.statute_id == "2025/303"
    ]
    assert len(chapter_ops) == 1
    chapter_op = chapter_ops[0]
    assert chapter_op.action == StructuralAction.INSERT
    assert chapter_op.target.path[-1] == ("chapter", "2a")
    assert not any(
        path == (("chapter", "2a"), ("section", "262"))
        for path in (op.target.path for op in chapter_ops)
    )

    grammar_declines = [
        finding
        for finding in facade.finding_ledger
        if finding.source_statute == "2025/303"
        and finding.kind == "PARSE.FRONTEND_DIAGNOSTIC"
        and finding.detail.get("detail", finding.detail).get("diagnostic_id")
        == "fi-johtolause-legacy-reference-fallback-used"
    ]
    assert len(grammar_declines) == 1
    assert (
        grammar_declines[0].detail.get("detail", grammar_declines[0].detail)[
            "diagnostic_detail"
        ]["grammar_decline_reason"]
        == "undecodable insertion continuation"
    )

    owned_candidates = [
        finding
        for finding in facade.finding_ledger
        if finding.source_statute == "2025/303"
        and finding.kind == "APPLY.UNCOVERED_BODY_CANDIDATE_AUDIT"
        and finding.detail.get("detail", finding.detail).get("target_section")
        == "262"
    ]
    assert len(owned_candidates) == 1
    candidate_detail = owned_candidates[0].detail.get(
        "detail", owned_candidates[0].detail
    )
    assert candidate_detail["target_chapter"] == "2a"
    assert candidate_detail["disposition"] == "SKIP"
    assert candidate_detail["reason"] == "chapter_payload_owned"

    owned_findings = [
        finding
        for finding in facade.finding_ledger
        if finding.source_statute == "2025/303"
        and finding.kind == "APPLY.UNCOVERED_BODY_CHAPTER_PAYLOAD_OWNED"
        and finding.detail.get("target_section") == "262"
    ]
    assert len(owned_findings) == 1
    assert owned_findings[0].detail["target_chapter"] == "2a"


def test_real_cross_verb_pykala_insert_lands_the_declared_new_subsection() -> None:
    """1988/1272 must preserve both the replacement and the new subsection."""
    from lawvm.finland._compile import compile_fi_facade

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        facade = compile_fi_facade("1984/866", replay_mode="legal_pit")

    ops = [
        op
        for op in facade.bundle.structural_ops
        if op.source.statute_id == "1988/1272"
    ]
    assert [(op.action, op.target.path) for op in ops] == [
        (StructuralAction.REPLACE, (("section", "5"), ("subsection", "3"))),
        (StructuralAction.INSERT, (("section", "5"), ("subsection", "4"))),
    ]
    assert ops[0].payload is not None
    assert ops[0].payload.children[0].text.startswith(
        "Valtion viranomaiset ovat vapaat maksujen suorittamisesta."
    )
    assert ops[1].payload is not None
    assert ops[1].payload.children[0].text.startswith(
        "Sakko ja uhkasakko peritään maksuitta."
    )
    assert ops[1].witness_rule_id == "fi.anaphoric_pykala_ill"

    assert not any(
        finding.source_statute == "1988/1272"
        and finding.kind == "PARSE.FRONTEND_DIAGNOSTIC"
        for finding in facade.finding_ledger
    )
    applied = [
        finding
        for finding in facade.finding_ledger
        if finding.source_statute == "1988/1272"
        and finding.kind == "APPLY.RESOLVED_OP_AUDIT"
        and finding.detail.get("detail", finding.detail).get("op_id") == "op_1"
    ]
    assert len(applied) == 1
    assert applied[0].detail.get("detail", applied[0].detail)["action_type"] == "INSERT"


def test_real_section_heading_host_normalization_is_evidence_only() -> None:
    """Heading targets remain exact or projection evidence, never scope guesses."""
    from lawvm.finland._compile import compile_fi_facade
    from lawvm.core.compile_facade import CompileFacade

    cases = (
        ("1994/1071", "2021/1278", "op_6"),
        ("2011/407", "2025/990", "op_2"),
        ("1998/145", "2015/1305", "op_11"),
        ("1998/145", "2015/1305", "op_23"),
    )
    findings = []
    facades_by_parent: dict[str, CompileFacade] = {}
    for parent, source, op_id in cases:
        facade = facades_by_parent.get(parent)
        if facade is None:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                facade = compile_fi_facade(parent, replay_mode="legal_pit")
            facades_by_parent[parent] = facade
        findings.extend(
            finding
            for finding in facade.finding_ledger
            if finding.source_statute == source
            and finding.detail.get("op_id") == op_id
            and finding.kind
            in {SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE, SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE}
        )
    assert len(findings) == len(cases)
    assert all(finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE for finding in findings)
    reason_by_subject = {
        (finding.source_statute, finding.detail["op_id"]): finding.detail[
            "scope_evidence"
        ]["reason_code"]
        for finding in findings
    }
    assert reason_by_subject == {
        ("2021/1278", "op_6"): (
            ScopeConfidenceEvidenceReason.CANONICAL_TARGET_FACET_NORMALIZED_EQUIVALENT.value
        ),
        ("2025/990", "op_2"): (
            ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH.value
        ),
        ("2015/1305", "op_11"): (
            ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH.value
        ),
        ("2015/1305", "op_23"): (
            ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH.value
        ),
    }
    assert all(
        finding.detail["scope_evidence"]["authorizes_replay"] is False
        for finding in findings
    )


def test_real_section_resolver_bound_part_rows_are_localized_evidence() -> None:
    """Part-qualified section rows retain exact typed resolution evidence."""
    from lawvm.finland._compile import compile_fi_facade
    from lawvm.core.compile_facade import CompileFacade

    cases = (
        ("1932/242", "2019/1126", ("op_0",)),
        (
            "1968/360",
            "1988/1248",
            ("op_11",),
        ),
        ("1968/360", "1989/661", ("op_14",)),
        ("1968/360", "1992/1539", ("op_8", "op_34")),
        ("1968/360", "1996/1109", ("op_1", "op_2")),
        ("1968/360", "2005/1137", ("op_0", "op_1")),
        ("1968/360", "2005/1146", ("op_0",)),
        ("1968/360", "2006/1424", ("op_1",)),
        ("1968/360", "2019/1577", ("op_1",)),
        ("1992/1535", "1995/1734", ("op_2",)),
        ("1992/1535", "1999/1220", ("op_0",)),
        ("1992/1535", "2001/896", ("op_30",)),
        ("1992/1535", "2006/1425", ("op_1",)),
    )
    findings = []
    # Several rows deliberately exercise different amendments to the same
    # parent statute.  The facade is immutable after compilation, so compiling
    # each parent once preserves the evidence assertions while avoiding a
    # repeated full replay for every row.
    facades_by_parent: dict[str, CompileFacade] = {}
    for parent, source, op_ids in cases:
        facade = facades_by_parent.get(parent)
        if facade is None:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                facade = compile_fi_facade(parent, replay_mode="legal_pit")
            facades_by_parent[parent] = facade
        findings.extend(
            finding
            for finding in facade.finding_ledger
            if finding.source_statute == source
            and finding.detail.get("op_id") in op_ids
            and finding.kind
            in {
                SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE,
                SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
            }
        )
    assert len(findings) == 16
    assert all(finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE for finding in findings)
    evidence_by_subject = {
        (finding.source_statute, finding.detail["op_id"]): finding.detail[
            "scope_evidence"
        ]
        for finding in findings
    }
    assert len(evidence_by_subject) == len(findings)
    passthrough_subject = ("2006/1425", "op_1")
    assert evidence_by_subject[passthrough_subject]["reason_code"] == (
        ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH.value
    )
    resolver_bound_subjects = set(evidence_by_subject) - {passthrough_subject}
    assert all(
        evidence_by_subject[subject]["reason_code"]
        == ScopeConfidenceEvidenceReason.CANONICAL_TARGET_RESOLVER_BOUND_EQUIVALENT.value
        for subject in resolver_bound_subjects
    )
    assert evidence_by_subject[passthrough_subject]["resolver_binding"] is None
    assert all(
        evidence_by_subject[subject]["resolver_binding"]["rung_id"]
        == RUNG_SCOPED_FIND
        for subject in resolver_bound_subjects
    )
    assert all(
        finding.detail["scope_evidence"]["authorizes_replay"] is False
        for finding in findings
    )


def test_cli_corpus_selector_binds_explicit_universe_and_workers(
    monkeypatch, tmp_path: Path
) -> None:
    corpus = tmp_path / "scope.csv"
    corpus.write_text("2,1990/1295\n1,2009/953\n", encoding="utf-8")
    output = tmp_path / "scope.json"
    captured: dict[str, object] = {}

    def fake_producer_map(
        statute_ids,
        *,
        replay_mode,
        workers,
    ):
        captured["statute_ids"] = tuple(statute_ids)
        captured["replay_mode"] = replay_mode
        captured["workers"] = workers
        return build_producer_map((), attempted=tuple(statute_ids))

    monkeypatch.setattr(
        "lawvm.tools.fi_scope_confidence_gap_census.producer_map_for_statutes",
        fake_producer_map,
    )

    assert (
        main(
            [
                "--corpus",
                str(corpus),
                "--workers",
                "3",
                "--out",
                str(output),
            ]
        )
        == 0
    )
    assert captured == {
        "statute_ids": ("1990/1295", "2009/953"),
        "replay_mode": "legal_pit",
        "workers": 3,
    }
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["remaining_gaps"]["coverage"]["attempted"] == [
        "1990/1295",
        "2009/953",
    ]
