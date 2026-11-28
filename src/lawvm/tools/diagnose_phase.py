"""lawvm diagnose-phase — attribute a structural violation to its first bad phase.

For one statute and one amendment, materializes intermediate state products
at each pipeline phase and runs a structural detector on each.

Phase sequence checked:
  before_state         — replay-fold tree immediately before amendment A
  direct_applied       — tree produced by applying amendment A to before_state
                         via process_muutoslaki, including invariant accounting
  replay_fold_after_A  — replay-fold tree after processing amendment A
                         (via replay_xml stopped after A)
  materialized_after_A — PIT-materialized tree after processing amendment A

The first phase where the detector fires is the first_bad_phase.

Phase attribution:
  before_state bad       → current amendment is not the introducer
  direct_applied bad     → violation introduced in apply/compile phase
  replay_fold_after bad  → fold post-process step introduced or concealed
  materialized_after bad → timeline materialization seam
  all clean              → no violation detected at this amendment

Detectors:
  duplicate_label          duplicate (kind, label) among siblings
  label_normalization_collision same-kind sibling labels that collide under
                          the Finnish slot-identity normalizer
  illegal_edge             impossible parent→child nesting
  sort_order               out-of-order same-kind labeled siblings
  mixed_hierarchy          direct lower-level provisions alongside higher containers
  all_tree                 all check_invariants violations (covers both above)
  text_duplication         large duplicated text blocks (lint-level)
  flattened_sublist_family repeated or mixed letter/roman/digit families suggesting
                           nested sublists were merged into one flat list (lint-level)

Usage:
    lawvm diagnose-phase 1995/398 --source 2013/982
    lawvm diagnose-phase 1995/398 --source 2013/982 --target chapter:4/section:20
    lawvm diagnose-phase 1995/398 --source 2013/982 --detector illegal_edge
    lawvm diagnose-phase 1995/398 --source 2013/982 --mode official_consolidation --json
    lawvm diagnose-phase 1995/398 --source 2013/982 --certificate
    lawvm diagnose-phase 1995/398 --source 2013/982 --certificate \\
        --first-bad-amendment 2013/982
"""

import contextlib
import io
import json
from typing import Any, Literal

from lawvm.core.timeline_plan import TimelineDiagnosticExplanation

# ---------------------------------------------------------------------------
# Detector helpers
# ---------------------------------------------------------------------------

def _run_tree_detector(
    ir: Any,
    detector: str,
    target_path: str = "",
) -> list[str]:
    """Run the named structural detector on an IRNode tree.

    Returns a list of violation strings.  If *target_path* is given, only
    violations whose path contains the target components are returned.
    """
    from lawvm.core.invariant_detectors import (
        run_invariant_detector_messages,
        run_label_normalization_collision_detector,
    )

    if detector == "label_normalization_collision":
        from lawvm.finland.helpers import _norm_num_token

        return [
            result.message
            for result in run_label_normalization_collision_detector(
                ir,
                _norm_num_token,
                target_path,
            )
        ]
    return run_invariant_detector_messages(ir, detector, target_path)


def _phase_result(
    ir: Any,
    detector: str,
    target_path: str,
    cap: int = 20,
) -> dict[str, Any]:
    violations = _run_tree_detector(ir, detector, target_path)
    return {
        "clean": len(violations) == 0,
        "violation_count": len(violations),
        "violations": violations[:cap],
    }


# ---------------------------------------------------------------------------
# Attribution
# ---------------------------------------------------------------------------

def _attribute(
    first_bad_phase: str | None,
) -> tuple[str, str]:
    """Return (confidence, explanation) for the given first_bad_phase."""
    if first_bad_phase is None:
        return "high", "all phases clean — no violation detected at this amendment"
    if first_bad_phase == "before_state":
        return "definite", (
            "before_state already bad — this amendment is not the introducer; "
            "use invariant-bisect to find an earlier amendment"
        )
    if first_bad_phase == "direct_applied_state":
        return "high", (
            "direct_applied_state is first bad — violation introduced in the "
            "apply/compile phase for this amendment"
        )
    if first_bad_phase == "replay_fold_after_A":
        return "medium", (
            "replay_fold_after_A is first bad but direct_applied_state is clean — "
            "a replay-fold projection step is involved; "
            "compare direct_applied vs fold trees"
        )
    if first_bad_phase == "materialized_after_A":
        return "high", (
            "materialized_after_A is first bad; fold clean — "
            "violation introduced in timeline materialization"
        )
    return "underdetermined", f"unrecognised first_bad_phase: {first_bad_phase!r}"


def _timeline_diagnostic_explanation(
    *,
    base: Any,
    legal_operations: list[Any],
    temporal_events: list[Any],
    migration_events: list[Any],
    checked_transition_history_input: Any = None,
) -> TimelineDiagnosticExplanation:
    """Consume the incumbent timeline owner through a typed diagnostic seam.

    The replay path only supplies captured typed inputs.  It never receives a
    plan, a state head, or an authorization from this observer.  Missing or
    malformed sink capture is reported as unavailable rather than treated as
    an empty legal program.
    """
    from lawvm.core.ir import IRStatute, LegalOperation
    from lawvm.core.provenance import MigrationEvent
    from lawvm.core.temporal import TemporalEvent
    from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex
    from lawvm.core.timeline_results import TimelineCheckedTransitionHistoryInputAccount

    if (
        checked_transition_history_input is not None
        and type(checked_transition_history_input)
        is not TimelineCheckedTransitionHistoryInputAccount
    ):
        return TimelineDiagnosticExplanation(
            diagnostic_status="unavailable",
            capture_status="unavailable",
            capture_code="TIMELINE_DIAGNOSTIC_CHECKED_HISTORY_TYPE_INVALID",
        )
    if any(type(operation) is not LegalOperation for operation in legal_operations):
        return TimelineDiagnosticExplanation(
            diagnostic_status="unavailable",
            capture_status="unavailable",
            capture_code="TIMELINE_DIAGNOSTIC_INPUT_OPERATION_TYPE_INVALID",
        )
    if any(type(event) is not TemporalEvent for event in temporal_events):
        return TimelineDiagnosticExplanation(
            diagnostic_status="unavailable",
            capture_status="unavailable",
            capture_code="TIMELINE_DIAGNOSTIC_INPUT_EVENT_TYPE_INVALID",
        )
    if any(type(event) is not MigrationEvent for event in migration_events):
        return TimelineDiagnosticExplanation(
            diagnostic_status="unavailable",
            capture_status="unavailable",
            capture_code="TIMELINE_DIAGNOSTIC_INPUT_MIGRATION_TYPE_INVALID",
        )
    if type(base) is not IRStatute:
        return TimelineDiagnosticExplanation(
            diagnostic_status="unavailable",
            capture_status="unavailable",
            capture_code="TIMELINE_DIAGNOSTIC_BASE_TYPE_INVALID",
        )

    compiled = compile_timelines_ex(
        base,
        legal_operations,
        temporal_events=tuple(temporal_events),
        migration_events=tuple(migration_events),
        include_plan=True,
        checked_transition_history_input=checked_transition_history_input,
    )
    input_account = compiled.input_account
    plan = compiled.timeline_plan
    if input_account is None or plan is None:
        return TimelineDiagnosticExplanation(
            diagnostic_status="unavailable",
            capture_status="unavailable",
            capture_code="TIMELINE_DIAGNOSTIC_OWNER_RESULT_UNAVAILABLE",
        )

    # The diagnostic query is explicit and intentionally separate from FI's
    # materialized product mode.  It explains the incumbent core PIT owner at
    # a fixed horizon; it does not replace or mutate the replay product.
    materialization_as_of = "9999-12-31"
    materialized = materialize_pit_ex(
        compiled.timelines,
        materialization_as_of,
        base=base,
        query_type="governing",
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    compilation_issue_rule_ids = tuple(
        sorted(issue.rule_id for issue in compiled.issues)
    )
    materialization_issue_rule_ids = tuple(
        sorted(issue.rule_id for issue in materialized.issues)
    )
    degraded = (
        not input_account.complete()
        or plan.observation_status != "complete"
        or plan.declared_population_status != "complete"
        or materialized.materialization_status != "materialized"
        or bool(compilation_issue_rule_ids)
        or bool(materialization_issue_rule_ids)
    )
    return TimelineDiagnosticExplanation(
        diagnostic_status="degraded" if degraded else "complete",
        capture_status="available",
        capture_code="TIMELINE_DIAGNOSTIC_CAPTURED_FROM_REPLAY_SINKS",
        input_account_root=input_account.account_root,
        input_account_complete=input_account.complete(),
        plan=plan,
        compilation_issue_rule_ids=compilation_issue_rule_ids,
        materialization_status=materialized.materialization_status,
        materialization_issue_rule_ids=materialization_issue_rule_ids,
        materialization_as_of=materialization_as_of,
        planner_profile_id="core.timeline.diagnostic.default.v1",
        materialization_profile_id="core.pit.diagnostic.far_future.governing.v1",
        label_policy_capture="not_captured",
        # The captured FI replay request does not currently expose every
        # frontend label/date/product policy at this diagnostic seam.  The
        # core plan is therefore useful evidence, but it must not be called
        # an exact ReplayProducts-equivalent plan.
        production_equivalence="not_claimed",
    )


# ---------------------------------------------------------------------------
# Main bundle builder
# ---------------------------------------------------------------------------

def build_diagnose_phase_bundle(
    statute_id: str,
    source_id: str,
    mode: Literal["official_consolidation", "legal_pit"],
    target_path: str = "",
    detector: str = "duplicate_label",
) -> dict[str, Any]:
    """Produce a phase-by-phase diagnostic bundle for one statute+amendment."""
    from lawvm.finland.amendment_selection import resolve_applicable_amendment_records as _resolve_applicable_amendment_records
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.process_pipeline import process_muutoslaki
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.process_request import ProcessAmendmentRequest
    from lawvm.finland.replay_request import (
        ReplayXmlRequest,
        ReplayXmlSinks,
        call_replay_xml,
    )
    from lawvm.finland.statute import StatuteContext
    from lawvm.finland.helpers import _fi_label_postprocessor
    from lawvm.core.ir import IRStatute

    cs = get_corpus()

    xml_bytes = cs.read_source(statute_id)
    if xml_bytes is None:
        raise SystemExit(f"statute not found in corpus: {statute_id!r}")

    ctx = StatuteContext.from_xml(xml_bytes, _fi_label_postprocessor)
    records, _cutoff, _oracle_version = _resolve_applicable_amendment_records(statute_id, mode)
    amendment_ids = [str(r["statute_id"]) for r in records]

    if source_id not in amendment_ids:
        raise SystemExit(
            f"amendment {source_id!r} not in replay chain for {statute_id!r}"
        )

    source_idx = amendment_ids.index(source_id)

    # ------------------------------------------------------------------
    # Phase 1: before_state
    # Full replay_xml stopped before source_id.
    # This state is the conserved replay-fold product immediately before A.
    # It is a baseline for phase attribution, not proof that the tree is clean.
    # ------------------------------------------------------------------
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        before_master = call_replay_xml(
            replay_xml,
            request=ReplayXmlRequest(
                parent_id=statute_id,
                mode=mode,
                stop_before=source_id,
                quiet=True,
            ),
        )
    before_state = before_master.replay_fold_state
    before_result = _phase_result(before_state.ir, detector, target_path)

    # ------------------------------------------------------------------
    # Phase 2: direct_applied_state
    # Apply only amendment A via process_muutoslaki to before_state.
    # This includes process_muutoslaki's post-apply invariant accounting.
    # ------------------------------------------------------------------
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        pm = process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id=source_id,
                state=before_state,
                ctx=ctx,
                replay_mode=mode,
                parent_id=statute_id,
                corpus=cs,
                explicit_outside_selected_family_compatibility=True,
            ),
        )
    direct_applied_state = pm.output
    direct_result = _phase_result(direct_applied_state.ir, detector, target_path)

    # ------------------------------------------------------------------
    # Phases 3 + 4: replay_fold_after_A and materialized_after_A
    # Full replay_xml stopped before the amendment that follows source_id.
    # This gives us the replay-fold state and the PIT-materialized state after
    # processing source_id.
    # ------------------------------------------------------------------
    next_mid = amendment_ids[source_idx + 1] if source_idx + 1 < len(amendment_ids) else ""
    timeline_legal_operations: list[Any] = []
    timeline_temporal_events: list[Any] = []
    timeline_migration_events: list[Any] = []
    timeline_sinks = ReplayXmlSinks(
        lo_ops_out=timeline_legal_operations,
        temporal_events_out=timeline_temporal_events,
        migration_ledger=timeline_migration_events,
    )
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        if next_mid:
            after_master = call_replay_xml(
                replay_xml,
                request=ReplayXmlRequest(
                    parent_id=statute_id,
                    mode=mode,
                    stop_before=next_mid,
                    quiet=True,
                ),
                sinks=timeline_sinks,
            )
        else:
            after_master = call_replay_xml(
                replay_xml,
                request=ReplayXmlRequest(parent_id=statute_id, mode=mode, quiet=True),
                sinks=timeline_sinks,
            )

    fold_result = _phase_result(after_master.replay_fold_state.ir, detector, target_path)
    materialized_result = _phase_result(after_master.state.ir, detector, target_path)
    timeline_explanation = _timeline_diagnostic_explanation(
        base=IRStatute(
            statute_id=statute_id,
            title=statute_id,
            body=ctx.base_ir,
        ),
        legal_operations=timeline_legal_operations,
        temporal_events=timeline_temporal_events,
        migration_events=timeline_migration_events,
    )

    # ------------------------------------------------------------------
    # Identify first bad phase
    # ------------------------------------------------------------------
    phase_sequence = [
        ("before_state", before_result),
        ("direct_applied_state", direct_result),
        ("replay_fold_after_A", fold_result),
        ("materialized_after_A", materialized_result),
    ]

    first_bad_phase: str | None = None
    for phase_name, result in phase_sequence:
        if not result["clean"]:
            first_bad_phase = phase_name
            break

    confidence, explanation = _attribute(first_bad_phase)

    return {
        "statute_id": statute_id,
        "source_id": source_id,
        "mode": mode,
        "target_path": target_path or "(all)",
        "detector": detector,
        "amendment_index": source_idx,
        "total_amendments": len(amendment_ids),
        "phases": {
            "before_state": before_result,
            "direct_applied_state": direct_result,
            "replay_fold_after_A": fold_result,
            "materialized_after_A": materialized_result,
        },
        "first_bad_phase": first_bad_phase or "none",
        "confidence": confidence,
        "explanation": explanation,
        "timeline_explanation": timeline_explanation.to_wire(),
    }


# ---------------------------------------------------------------------------
# Certificate builder (Phase 4 / spec section 11)
# ---------------------------------------------------------------------------

def build_certificate(
    bundle: dict[str, Any],
    first_bad_amendment: str = "",
) -> dict[str, Any]:
    """Build a compact machine-readable certificate from a phase-diagnosis bundle.

    The certificate is suitable for manual review ledger inputs and handoff notes.

    Parameters
    ----------
    bundle:
        Output of build_diagnose_phase_bundle.
    first_bad_amendment:
        Optional pre-computed first-bad-amendment ID (from invariant-bisect).
        When provided, included verbatim.  When absent, the certificate records
        the amendment that was diagnosed (source_id) as the candidate.
    """
    phases = bundle["phases"]
    evidence: list[str] = []
    for phase_name, result in phases.items():
        if result["clean"]:
            evidence.append(f"{phase_name} clean")
        else:
            count = result["violation_count"]
            evidence.append(f"{phase_name} bad ({count} violation(s))")
            # Add the first violation as a witness line
            for v in result["violations"][:1]:
                evidence.append(f"  witness: {v}")

    # Normalise first_bad_phase name for the certificate (use short form)
    _phase_short = {
        "before_state": "before_state",
        "direct_applied_state": "apply",
        "replay_fold_after_A": "fold",
        "materialized_after_A": "materialization",
        "none": "none",
    }
    raw_phase = bundle["first_bad_phase"]
    phase_short = _phase_short.get(raw_phase, raw_phase)

    return {
        "statute_id": bundle["statute_id"],
        "target": bundle["target_path"],
        "detector": bundle["detector"],
        "first_bad_amendment": first_bad_amendment or bundle["source_id"],
        "first_bad_phase": phase_short,
        "confidence": bundle["confidence"],
        "evidence": evidence,
    }


# ---------------------------------------------------------------------------
# Text formatter
# ---------------------------------------------------------------------------

_PHASE_LABELS = {
    "before_state": "before_state        ",
    "direct_applied_state": "direct_applied      ",
    "replay_fold_after_A": "replay_fold_after_A ",
    "materialized_after_A": "materialized_after_A",
}

_VIOLATION_CAP_DISPLAY = 5


def _format_text(bundle: dict[str, Any]) -> str:
    lines = [
        f"Statute    : {bundle['statute_id']}",
        f"Amendment  : {bundle['source_id']}  "
        f"(#{bundle['amendment_index'] + 1} / {bundle['total_amendments']})",
        f"Mode       : {bundle['mode']}",
        f"Target     : {bundle['target_path']}",
        f"Detector   : {bundle['detector']}",
        "",
        f"First bad phase : {bundle['first_bad_phase']}",
        f"Confidence      : {bundle['confidence']}",
        f"Explanation     : {bundle['explanation']}",
        "",
        "Phase results:",
    ]
    for phase_name, result in bundle["phases"].items():
        label = _PHASE_LABELS.get(phase_name, phase_name)
        status = "clean" if result["clean"] else f"BAD  ({result['violation_count']} violation(s))"
        lines.append(f"  {label}  {status}")
        for v in result.get("violations", [])[:_VIOLATION_CAP_DISPLAY]:
            lines.append(f"    {v}")
        remaining = result["violation_count"] - _VIOLATION_CAP_DISPLAY
        if remaining > 0:
            lines.append(f"    ... ({remaining} more — use --json for full list)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main(args) -> None:
    bundle = build_diagnose_phase_bundle(
        statute_id=args.statute_id,
        source_id=args.source,
        mode=getattr(args, "mode", "legal_pit"),
        target_path=getattr(args, "target", "") or "",
        detector=getattr(args, "detector", "duplicate_label") or "duplicate_label",
    )
    if getattr(args, "certificate", False):
        cert = build_certificate(
            bundle,
            first_bad_amendment=getattr(args, "first_bad_amendment", "") or "",
        )
        print(json.dumps(cert, ensure_ascii=False, indent=2))
        return
    if getattr(args, "json", False):
        print(json.dumps(bundle, ensure_ascii=False, indent=2, default=str))
        return
    print(_format_text(bundle))
