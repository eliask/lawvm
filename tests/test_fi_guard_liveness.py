"""Guard-liveness fire-drills.

A *guard* in LawVM is a diagnostic / finding code that is registered with
blocking enforcement and is supposed to fire from the production pipeline when
its guarded state occurs. The recurring bug shape this module defends against is
"guard-liveness failure": a guard that exists, is registered, and passes
isolated unit tests, but is *structurally unsatisfiable* from the production
lane — the only live builder / sink / group key on that lane can never put the
guard into its firing state, so the guard is dead weight that gives false
assurance.

This module encodes two things:

1. A declarative registry of *fire-drills*: each maps a finding code to a
   callable that drives the PRODUCTION lane (production intent builders,
   production sinks / pipelines, the production verdict computation) into the
   guarded state and asserts the finding reaches its consumer-visible surface
   (the PhaseResult finding ledger, or the registry-backed verdict barrier
   codes). A fire-drill must NOT hand-build a strict policy or call a private
   low-level helper to fabricate the finding — it must exercise the real guard
   so that, if the guard is silently disconnected, the drill goes red.

2. An inventory test: every finding code registered with blocking enforcement
   either has a fire-drill here or appears in ``NO_FIRE_DRILL_YET``. New blocking
   codes must consciously land in one bucket or the other; they cannot be added
   to the registry and quietly skip liveness coverage.

The ``xfail`` drills document verified, structurally-unsatisfiable guards
(guard-liveness debt). They are ``strict=False`` so they never fail CI; their
job is to keep the debt visible and to flip to a hard failure (xpass) the day
the underlying structural cause is fixed.
"""

from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any, cast, Callable, Dict, NoReturn

import pytest
from lxml import etree
from tests.test_fi_provision_scoped_expiry_lowering import (
    _compile as _compile_scoped_expiry,
    _process_archived_amendment,
)

from lawvm.core.compile_result import (
    CompileFailure,
    StrictProfile,
    compute_verdict_from_registry,
    strict_fail_reasons_from_finding_ledger,
)
from lawvm.core.elaboration_context import (
    PayloadElaborationContext,
    ReplayLookups,
    _make_subsection_slot,
)
from lawvm.core.expression_account import LanguageTag
from lawvm.core.fire_drill_registry import (
    GuardLivenessDebtEntry,
    RECORDED_DEAD,
    classify_guard_liveness,
    hard_or_strict_codes,
)
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchKindEnum,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.observation_registry import FINDING_REGISTRY, FindingSpec
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.tree_ops import check_invariants
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.uk_amendment_replay import UKReplayExecutor
from lawvm.finland.compile_amendment import compile_amendment_ops
from lawvm.finland.compile_group_scope_recovery import (
    CompileGroupScopeRecoveryRequest,
    resolve_compile_group_scope_recovery,
)
from lawvm.finland.compile_group_surface import BuildGroupSurfaceRequest, build_group_surface
from lawvm.core.named_swallow import NAMED_SWALLOW_FINDING_KIND
from lawvm.finland.corpus import get_corpus_store, list_cached_consolidated_locators
from lawvm.finland.expression_lane import (
    ExpressionLaneSourceMissing,
    FinlandExpressionLane,
    require_expression_source_reader,
)
from lawvm.finland.frontend_compile import normalize_and_compile_ops
from lawvm.finland.language import FinlandExpressionLanguage
from lawvm.finland.metadata import get_johtolause
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ReplayProfile,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    get_replay_profile,
)
from lawvm.finland.apply_loop_state import admit_final_timeline_candidates
from lawvm.finland.uncovered_kumotaan_recovery import (
    KumotaanRecoveryRequest,
    KumotaanRecoverySinks,
    _apply_uncovered_kumotaan_typed,
)
from lawvm.finland.payload_normalize import (
    elaborate_payload_against_live,
    prepare_payload_surface,
)
from lawvm.finland.process_acquisition import ProcessAcquisitionContext
from lawvm.finland.process_findings import ProcessFindingRecorder
from lawvm.finland.frontend_observations import (
    _semantic_collapse_move_or_renumber_observations,
)
from lawvm.finland.process_temporal_authority import (
    ConflictingEffectiveDateAuthority,
    ProcessTemporalAuthorityContext,
    UnresolvedAmendmentCommencementAuthority,
)
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.replay_pipeline import (
    ReplayPlan,
    build_tree_invariant_finding,
    execute_replay_plan,
)
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.sparse_tail_claims import (
    SPARSE_OMISSION_TAIL_CLAIM_RULE,
    SPARSE_OMISSION_TAIL_PRUNE_RULE,
    build_sparse_omission_tail_claims,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.target_kind import TargetKind

# ---------------------------------------------------------------------------
# Shared production-lane harness helpers
# ---------------------------------------------------------------------------

_DRILL_STRICT_PROFILE = StrictProfile(name="guard_liveness_drill_strict")


def _target_chapter(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.scope.path
            if segment.kind == "chapter"
        ),
        None,
    )


def _target_section(op: AmendmentOp) -> str:
    return op.target_selector.relative_path[0].label


def _drill_replay_plan() -> ReplayPlan:
    """Minimal but real ReplayPlan for driving ``execute_replay_plan``.

    The plan carries one amendment id. The production replay fold, the
    production tree-invariant guard (``check_invariants``), and the production
    finding projection (``build_tree_invariant_finding``) are all exercised by
    ``execute_replay_plan`` itself — the drills only supply the tree state that
    a real amendment apply would have produced.
    """
    return ReplayPlan(
        parent_id="guard-liveness/1",
        replay_mode="legal_pit",
        replay_profile=ReplayProfile(
            mode="legal_pit",
            synthesize_repeal_placeholders=False,
            replace_same_numbered_section_insert=False,
            replace_same_numbered_container_insert=False,
            normalize_replay_text=False,
        ),
        ctx=StatuteContext(
            id="guard-liveness/1",
            title="Guard Liveness Drill",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[{
            "statute_id": "1991/1",
            "effective_date": "1991-01-01",
            "source_parent_id": "guard-liveness/1",
            "edge_kind": "oracle_amendedBy",
        }],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )


def _run_replay_fold(process_muutoslaki: Callable[..., PhaseResult]) -> list[Finding]:
    """Drive the production replay fold and return its finding ledger.

    ``check_tree_invariants`` is the real production invariant detector and
    ``build_tree_invariant_finding`` (inside ``execute_replay_plan``) is the
    real production projection onto the finding ledger.
    """
    findings: list[Finding] = []
    execute_replay_plan(
        _drill_replay_plan(),
        corpus=cast(Any, object()),  # not read by these drills
        process_muutoslaki=process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )
    return findings


def _verdict_barrier_codes_from_findings(
    *,
    findings: list[Finding] | None = None,
    failures: list[CompileFailure] | None = None,
) -> tuple[str, ...]:
    """Drive the production verdict surface from a finding ledger / failures.

    Uses the real ``strict_fail_reasons_from_finding_ledger`` ->
    ``compute_verdict_from_registry`` lane and returns the consumer-visible
    ``CompileVerdict.barrier_codes``.
    """
    reasons = strict_fail_reasons_from_finding_ledger(
        _DRILL_STRICT_PROFILE,
        compiled_ops=[],
        canonical_ops=[],
        failures=failures or [],
        findings=findings or [],
    )
    verdict = compute_verdict_from_registry(_DRILL_STRICT_PROFILE, reasons)
    return verdict.barrier_codes


# ---------------------------------------------------------------------------
# Fire-drills for codes that ARE reachable today
# ---------------------------------------------------------------------------


def drill_tree_invariant_violation_duplicate_label() -> None:
    """APPLY.TREE_INVARIANT_VIOLATION reaches the replay finding ledger.

    Production lane: ``execute_replay_plan`` post-processes the fold, runs the
    real ``check_invariants`` guard, and projects a duplicate-label violation
    through ``build_tree_invariant_finding`` onto the finding ledger. The drill
    supplies the duplicate-label tree state an amendment apply would have left
    behind; the guard + projection are production code.
    """

    def process_muutoslaki(
        request: Any,
        sinks: Any,
    ) -> PhaseResult[ReplayState]:
        duplicated = IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1"),
                IRNode(kind=IRNodeKind.SECTION, label="1"),
            ),
        )
        return PhaseResult(output=request.state.with_ir(duplicated))

    findings = _run_replay_fold(process_muutoslaki)
    hits = [f for f in findings if f.kind == "APPLY.TREE_INVARIANT_VIOLATION"]
    assert hits, "duplicate-label tree invariant did not reach the finding ledger"
    finding = hits[0]
    assert finding.role == "violation"
    assert finding.blocking is True
    assert "duplicate" in str(finding.detail.get("violation") or "")


def drill_tree_invariant_violation_verdict_barrier() -> None:
    """APPLY.TREE_INVARIANT_VIOLATION reaches the strict verdict barrier codes.

    Production lane: a real tree-invariant finding flows through
    ``strict_fail_reasons_from_finding_ledger`` -> ``compute_verdict_from_registry``
    and surfaces in the consumer-visible ``CompileVerdict.barrier_codes``.
    """
    finding = build_tree_invariant_finding(
        violation="body: duplicate section:1 (2 times)",
        source_statute="1991/1",
        phase="replay_fold",
        message="Replay tree invariant violated.",
    )
    barrier_codes = _verdict_barrier_codes_from_findings(findings=[finding])
    assert "APPLY.TREE_INVARIANT_VIOLATION" in barrier_codes


def _drill_strict_rebound_apply(
    *,
    failed_ops_out: "list[Any] | None" = None,
    source_pathologies_out: "list[Any] | None" = None,
) -> Any:
    """Drive the production strict ``apply_op`` into a continuation-fragment reject.

    Builds a live section 73 whose third subsection is a stale continuation
    fragment, then replays a ``REPLACE 73 § 3 mom`` under the strict Finland
    profile. The production apply lane (the deciding guard) genuinely refuses the
    deterministic rebound: it leaves the tree unmutated and records a real
    ``FailedOp`` (``failed_ops_out``) and a real ``SourcePathology``
    (``source_pathologies_out``). These are the deciding inputs the
    APPLY.FAILED_OPERATION / APPLY.SOURCE_PATHOLOGY_DETECTED barriers consume;
    nothing is hand-built. (Mirrors test_fi_apply.py strict-rebound fixture.)
    """
    from lawvm.finland.apply import apply_op as _apply_op
    from lawvm.finland.ops import AmendmentOp as _AmendmentOp
    from lawvm.finland.ops import ResolvedOp as _ResolvedOp
    from lawvm.finland.ops import _build_canonical_intent
    from lawvm.core.ir import LegalAddress as _LegalAddress
    from lawvm.finland.strict_profile import default_finland_strict_profile

    def _content(text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.CONTENT, text=text)

    def _sub(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.SUBSECTION, label=label, children=tuple(children))

    def _para(label: str, text: str = "") -> IRNode:
        return IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label=label,
            children=(_content(text),) if text else (),
        )

    def _intro(text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.INTRO, text=text)

    def _sec(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label=label, children=tuple(children))

    state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                _sec(
                    "73",
                    _sub("1", _content("First moment.")),
                    _sub("2", _intro("List:"), _para("1", "item a;"), _para("2", "4) hallussapidetty aine.")),
                    _sub("3", _content("tuomita kokonaan tai osaksi valtiolle menetetyksi.")),
                    _sub("4", _content("Old real third moment.")),
                ),
            ),
        )
    )
    amend_sub = _sub("3", _content("Lisäksi on soveltuvin osin noudatettava, mitä rikoslain 10 luvussa säädetään."))
    op = _AmendmentOp(
        op_id="guard_liveness_strict_rebound",
        op_type=OpType.REPLACE,
        target_section="73",
        target_unit_kind="section",
        target_paragraph=3,
        source_statute="2001/880",
    )
    ctx = StatuteContext(id="0/0", title="", base_ir=state.ir, base_xml_bytes=b"<body/>")
    # Apply requires a typed CanonicalIntent (the legacy field-dispatch fallback
    # was removed as corpus-cold). Drive the production typed lane by projecting
    # the op onto a ResolvedOp and building its intent via the same production
    # op->intent map the live pipeline uses.
    muutos_ir = _sec("73", amend_sub)
    rop = _ResolvedOp.from_amendment_op(
        op,
        muutos_ir=muutos_ir,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter=None,
        target_address=_LegalAddress(path=(("section", "73"), ("subsection", "3"))),
    )
    rop.amend_sub_ir = amend_sub
    rop.intent = _build_canonical_intent(rop)
    result = _apply_op(
        state,
        None,
        ctx,
        None,
        replay_mode="legal_pit",
        failed_ops_out=failed_ops_out,
        source_pathologies_out=source_pathologies_out,
        strict_profile=default_finland_strict_profile(),
        rop=rop,
    )
    # The strict guard refused the rebound: the live tree is left unmutated.
    assert result is state
    return result


def drill_failed_operation_apply_lane() -> None:
    """APPLY.FAILED_OPERATION reaches the strict verdict barrier from the apply lane.

    Production lane: the strict ``apply_op`` deciding guard refuses a stale
    continuation-fragment rebound and records a real ``FailedOp`` in
    ``failed_ops_out``. That FailedOp is converted by the production
    ``_failed_op_to_compile_failure`` into the ``CompileFailure`` the verdict
    ledger consumes; ``strict_fail_reasons_from_finding_ledger`` then trips the
    APPLY.FAILED_OPERATION barrier and ``compute_verdict_from_registry`` surfaces
    it in ``CompileVerdict.barrier_codes``. The deciding input (the failed op) is
    produced by the real apply lane, not hand-built.
    """
    from lawvm.finland._compile import _failed_op_to_compile_failure
    from lawvm.finland.ops import FailedOp

    failed_ops: list[FailedOp] = []
    _drill_strict_rebound_apply(failed_ops_out=failed_ops)
    assert failed_ops, "strict apply lane did not record a FailedOp for the refused rebound"
    failures = [_failed_op_to_compile_failure(f) for f in failed_ops]
    barrier_codes = _verdict_barrier_codes_from_findings(failures=failures)
    assert "APPLY.FAILED_OPERATION" in barrier_codes


def drill_source_pathology_detected_apply_lane() -> None:
    """APPLY.SOURCE_PATHOLOGY_DETECTED reaches the strict verdict barrier from apply.

    Production lane: the strict ``apply_op`` deciding guard records a real
    ``SourcePathology`` in ``source_pathologies_out`` when it refuses the rebound.
    That pathology is projected to the blocking APPLY.SOURCE_PATHOLOGY_DETECTED
    finding by the LIVE production guard
    ``_strict_rejected_source_pathology_finding`` (replay_findings.py) — the same
    guard production wires from replay_evidence_projection / group elaboration. The
    finding then flows through the real verdict ledger to
    ``CompileVerdict.barrier_codes``. (The ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY
    runtime alias the old verdict-only drill mapped has no production Finding
    emitter; this drill targets the live guard instead.)
    """
    from lawvm.core.compile_result import SourcePathology
    from lawvm.finland.replay_findings import _strict_rejected_source_pathology_finding

    pathologies: list[SourcePathology] = []
    _drill_strict_rebound_apply(source_pathologies_out=pathologies)
    assert pathologies, "strict apply lane did not record a SourcePathology for the refused rebound"
    finding = _strict_rejected_source_pathology_finding(
        pathologies[0],
        stage="replay_apply",
        fallback_source_statute="2001/880",
    )
    assert finding.kind == "APPLY.SOURCE_PATHOLOGY_DETECTED"
    assert finding.blocking is True
    barrier_codes = _verdict_barrier_codes_from_findings(findings=[finding])
    assert "APPLY.SOURCE_PATHOLOGY_DETECTED" in barrier_codes


def drill_leading_subsection_heading_payload_elaboration() -> None:
    """ELAB.LEADING_SUBSECTION_HEADING_PAYLOAD reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` normalizes a whole-section
    insert payload whose first subsection is title-shaped, promotes that text to
    a section heading, and emits the blocking elaboration observation.
    """
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="11a",
        target_chapter="1",
        target_part=None,
        live_node=None,
        parent_node=None,
        subsection_slots=(),
        live_subsections=(),
        subsection_by_label={},
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset(),
        ),
    )
    op = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="11a",
        target_chapter="1",
        source_statute="2021/278",
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="11a",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="11 a §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Veroilmoituksen antamisaikaa koskeva poikkeava määräys",
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Poiketen 11 §:stä ilmoitus annetaan myöhemmin."),),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    normalized = got.muutos_ir
    assert normalized is not None
    assert [child.kind for child in normalized.children] == [
        IRNodeKind.NUM,
        IRNodeKind.HEADING,
        IRNodeKind.SUBSECTION,
    ]
    observations = got.elaboration_observations
    assert observations is not None
    assert any(
        observation.kind == "ELAB.LEADING_SUBSECTION_HEADING_PAYLOAD"
        and (observation.detail or {})["shifted_subsection_count"] == 1
        for observation in observations
    )


def drill_fold_single_insert_subsection_list_tail_payload_elaboration() -> None:
    """ELAB.FOLD_SINGLE_INSERT_SUBSECTION_LIST_TAIL reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` normalizes a single
    explicitly-inserted ``lisätään uusi N momentti`` payload that historical
    Finlex XML serialized as two post-omission subsections — an intro/list prefix
    plus a content-only sibling tail. The preamble claims exactly one new moment,
    so the production guard ``_fold_single_insert_subsection_list_tail`` folds the
    tail into that one inserted list-shaped subsection and emits the blocking
    ``strict_fail`` elaboration observation.

    The trailing subsections are left source-unlabelled (the historical serializer
    does not number an inserted moment). That matters: the earlier production
    ``_align_sparse_omission_subsections_to_live`` pass only relabels *digit*
    labelled sparse subsections, so unlabelled rows survive to the fold guard
    intact. Labelled trailing rows are instead relabelled to live-slot order
    (``[N, N+1]``), which the fold guard rejects — that relabel-vs-fold ordering
    is exactly why this code could not be cleanly drilled with labelled fixtures.
    """
    sub1 = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Ensimmäinen momentti."),),
    )
    sub2 = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="Toinen momentti."),),
    )
    live_node = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        children=(IRNode(kind=IRNodeKind.NUM, text="12 §"), sub1, sub2),
    )
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="12",
        target_chapter=None,
        target_part=None,
        live_node=live_node,
        parent_node=None,
        subsection_slots=(),
        live_subsections=(sub1, sub2),
        subsection_by_label={"1": sub1, "2": sub2},
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset(),
        ),
    )
    # Single "lisätään uusi 3 momentti": target == len(live_subsections) + 1.
    op = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="12",
        target_paragraph=3,
        source_statute="2099/1",
    )
    # Post-omission intro/list prefix + content-only sibling tail, both unlabelled.
    prefix = IRNode(
        kind=IRNodeKind.SUBSECTION,
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="Sen estämättä mitä edellä säädetään, sovelletaan seuraavia:"),
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="ensimmäinen luettelokohta;"),),
            ),
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="toinen luettelokohta."),),
            ),
        ),
    )
    tail = IRNode(
        kind=IRNodeKind.SUBSECTION,
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                text="Edellä tarkoitettu päätös tehdään viivytyksettä.",
            ),
        ),
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="12 §"),
            IRNode(kind=IRNodeKind.OMISSION),
            prefix,
            tail,
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.FOLD_SINGLE_INSERT_SUBSECTION_LIST_TAIL"
    ]
    assert hits, (
        "single inserted list-shaped subsection with a content-only sibling tail "
        "did not surface ELAB.FOLD_SINGLE_INSERT_SUBSECTION_LIST_TAIL on the "
        "payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail["target_paragraph"] == 3
    assert detail["tail_text_chars"] > 0

    # The guard genuinely folded: the two trailing subsections collapse into one
    # inserted moment slot (labelled to the insert target) carrying a wrap-up tail.
    normalized = got.muutos_ir
    assert normalized is not None
    folded_subs = [c for c in normalized.children if c.kind is IRNodeKind.SUBSECTION]
    assert len(folded_subs) == 1, "tail sibling was not folded into the inserted moment"
    assert folded_subs[0].label == "3"
    assert any(c.kind is IRNodeKind.WRAP_UP for c in folded_subs[0].children), (
        "fold fired but the content-only tail was not carried as a wrap-up"
    )

    # Bite check: a near-miss where the sibling tail is itself a list-item row
    # (``3. ...``) is NOT a content-only non-item tail, so the fold must not fire.
    near_miss_tail = IRNode(
        kind=IRNodeKind.SUBSECTION,
        children=(IRNode(kind=IRNodeKind.CONTENT, text="3. kolmas luettelokohta."),),
    )
    near_miss_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="12 §"),
            IRNode(kind=IRNodeKind.OMISSION),
            prefix,
            near_miss_tail,
        ),
    )
    near_miss_ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="12",
        target_chapter=None,
        target_part=None,
        live_node=live_node,
        parent_node=None,
        subsection_slots=(),
        live_subsections=(sub1, sub2),
        subsection_by_label={"1": sub1, "2": sub2},
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset(),
        ),
    )
    near_miss = elaborate_payload_against_live(near_miss_ctx, [op], near_miss_ir, set())
    assert not any(
        observation.kind == "ELAB.FOLD_SINGLE_INSERT_SUBSECTION_LIST_TAIL"
        for observation in (near_miss.elaboration_observations or [])
    ), "fold fired on a list-item sibling tail that it must leave as a distinct moment"


def _numbered_list_subsection(label: str) -> IRNode:
    """A live ``N momentti`` that is already an intro + numbered-list moment."""
    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=label,
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="Sovelletaan seuraavia:"),
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="ensimmäinen luettelokohta;"),),
            ),
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="toinen luettelokohta."),),
            ),
        ),
    )


def drill_fold_multi_target_subsection_list_wrapups_payload_elaboration() -> None:
    """ELAB.FOLD_MULTI_TARGET_SUBSECTION_LIST_WRAPUPS reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` normalizes a section
    payload whose preamble explicitly replaces ``N ja M momentti`` (two plain
    section-subsection REPLACE ops). Historical Finlex XML serialized each
    changed legal moment as two adjacent source subsections — an intro/numbered-
    list body followed by a content-only wrap-up. Every targeted moment is
    already a numbered-list moment in the live tree, so the production guard
    ``_fold_multi_target_subsection_list_wrapups`` folds each content-only
    wrap-up into its preceding list moment and emits the blocking ``strict_fail``
    elaboration observation.
    """
    live1 = _numbered_list_subsection("1")
    live2 = _numbered_list_subsection("2")
    live_node = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(IRNode(kind=IRNodeKind.NUM, text="5 §"), live1, live2),
    )
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
        target_part=None,
        live_node=live_node,
        parent_node=None,
        subsection_slots=(),
        live_subsections=(live1, live2),
        subsection_by_label={"1": live1, "2": live2},
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset(),
        ),
    )

    def _replace_moment(paragraph: int) -> AmendmentOp:
        return AmendmentOp(
            op_type=OpType.REPLACE,
            target_kind=TargetKind.SECTION,
            target_section="5",
            target_paragraph=paragraph,
            source_statute="2099/1",
        )

    # "muutetaan 5 §:n 1 ja 2 momentti": two plain, contiguous subsection replaces.
    group_ops = [_replace_moment(1), _replace_moment(2)]

    def _intro_list_prefix() -> IRNode:
        return IRNode(
            kind=IRNodeKind.SUBSECTION,
            children=(
                IRNode(kind=IRNodeKind.INTRO, text="Sovelletaan seuraavia:"),
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text="ensimmäinen muutettu;"),),
                ),
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text="toinen muutettu."),),
                ),
            ),
        )

    def _content_only_tail(text: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SUBSECTION,
            children=(IRNode(kind=IRNodeKind.CONTENT, text=text),),
        )

    # len(targets) * 2 == 4 source subsections, as (intro/list prefix, wrap-up) pairs.
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="5 §"),
            _intro_list_prefix(),
            _content_only_tail("Edellä tarkoitettu päätös tehdään viivytyksettä."),
            _intro_list_prefix(),
            _content_only_tail("Näitä sovelletaan vastaavasti."),
        ),
    )

    got = elaborate_payload_against_live(ctx, group_ops, muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.FOLD_MULTI_TARGET_SUBSECTION_LIST_WRAPUPS"
    ]
    assert hits, (
        "two explicit list-moment replaces with content-only sibling wrap-ups did "
        "not surface ELAB.FOLD_MULTI_TARGET_SUBSECTION_LIST_WRAPUPS on the payload "
        "elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail["target_paragraphs"] == [1, 2]
    assert detail["tail_text_chars"] and all(chars > 0 for chars in detail["tail_text_chars"])

    # The guard genuinely folded: the two wrap-up siblings collapse into the two
    # targeted list moments, each carrying a wrap-up tail.
    normalized = got.muutos_ir
    assert normalized is not None
    folded_subs = [c for c in normalized.children if c.kind is IRNodeKind.SUBSECTION]
    assert len(folded_subs) == 2, "wrap-up siblings were not folded into the targeted moments"
    assert all(
        any(c.kind is IRNodeKind.WRAP_UP for c in sub.children) for sub in folded_subs
    ), "fold fired but a content-only wrap-up was not carried into its moment"


def drill_body_chapter_descendant_scope_correction_compile_group_recovery() -> None:
    """LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION reaches the recovery ledger.

    Production lane: ``resolve_compile_group_scope_recovery`` runs the production
    pre-snapshot scope recovery over a descendant (subsection-intro) REPLACE whose
    preamble scopes ``2 luku`` but whose amendment body places ``10 b §`` under a
    freshly inserted letter-suffix chapter ``2 a luku``. The production guard
    ``_maybe_apply_descendant_body_chapter_scope`` rebounds the descendant target
    chapter to the source body chapter and emits the blocking ``strict_fail``
    recovery finding.
    """
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2a",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="10b",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="1",
                                    children=(IRNode(kind=IRNodeKind.INTRO, text="old intro"),),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>2 a luku</num>
              <section>
                <num>10 b §</num>
                <subsection>
                  <content><p>new intro:</p></content>
                  <paragraph><num>1)</num><content><p>carried item</p></content></paragraph>
                </subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    replace_intro_op = AmendmentOp(
        op_id="replace_10b_intro",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="10b",
        target_chapter="2",
        target_paragraph=1,
        target_special="johd",
        source_statute="2008/732",
        lo=LegalOperation(
            op_id="replace_10b_intro",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "2"), ("section", "10b"), ("subsection", "1")),
                special=FacetKind.INTRO,
            ),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="10b",
            target_chapter="2",
            target_part=None,
            group_ops=[replace_intro_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            johto="lisätään asetukseen uusi 9 b § ja sen edelle uusi 2 a luvun otsikko",
            strict_profile=None,
        )
    )

    kinds = [finding.kind for finding in result.findings()]
    assert "LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION" in kinds, (
        "descendant section REPLACE under a body-owned letter-suffix chapter did "
        "not surface LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION on the "
        "scope-recovery finding ledger"
    )
    finding = next(
        f
        for f in result.findings()
        if f.kind == "LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION"
    )
    assert finding.detail["body_chapter"] == "2a"
    # The guard genuinely retargeted: the descendant op rebounds onto the body chapter.
    assert result.output.effective_target_chapter == "2a"
    assert _target_chapter(result.output.group_ops[0]) == "2a"


def drill_body_chapter_replace_to_insert_move_compile_group_recovery() -> None:
    """LOWER.BODY_CHAPTER_REPLACE_TO_INSERT_MOVE reaches the recovery ledger.

    Production lane: ``resolve_compile_group_scope_recovery`` runs the production
    pseudo-chapter body move recovery over a section REPLACE whose amendment
    body places the payload under a freshly introduced ``7 c luku`` hcontainer
    (witness: ``test_compile_group_reports_body_chapter_replace_to_insert_move_recovery``).
    """
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="7",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="55", text="live"),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <hcontainer>
              <section><num>7 c luku</num><heading>Ydinjätteiden tuonti ja vienti</heading></section>
              <section><num>55 §</num><content><p>payload</p></content></section>
            </hcontainer>
          </body>
        </act>
        """
    )
    replace_op = AmendmentOp(
        op_id="replace55",
        op_type=OpType.REPLACE,
        target_section="55",
        target_unit_kind="section",
        target_chapter="7",
        source_statute="1996/473",
        lo=LegalOperation(
            op_id="replace55",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "7"), ("section", "55"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="55",
            target_chapter="7",
            target_part=None,
            group_ops=[replace_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            johto="",
            strict_profile=None,
        )
    )

    kinds = [finding.kind for finding in result.findings()]
    assert "LOWER.BODY_CHAPTER_REPLACE_TO_INSERT_MOVE" in kinds, (
        "pseudo-chapter body move did not surface "
        "LOWER.BODY_CHAPTER_REPLACE_TO_INSERT_MOVE on the scope-recovery ledger"
    )
    finding = next(
        f for f in result.findings() if f.kind == "LOWER.BODY_CHAPTER_REPLACE_TO_INSERT_MOVE"
    )
    assert finding.detail["original_action"] == "REPLACE"
    assert finding.detail["lowered_action"] == "INSERT"
    assert finding.detail["body_chapter"] == "7c"
    assert result.output.group_ops[0].op_type == OpType.INSERT
    assert _target_chapter(result.output.group_ops[0]) == "7c"


def drill_carry_forward_live_section_retarget_compile_group_recovery() -> None:
    """LOWER.CARRY_FORWARD_LIVE_SECTION_RETARGET reaches the recovery ledger.

    Production lane: ``resolve_compile_group_scope_recovery`` retargets an
    explicit scope-rewrite section REPLACE onto the unique live chapter holding
    the section (witness:
    ``test_compile_group_retargets_explicit_scope_rewrite_live_section_to_unique_current_chapter``).
    """
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="15", text="live 15"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <chapter>
            <num>3 luku</num>
            <section>
              <num>15 §</num>
              <content><p>payload</p></content>
            </section>
          </chapter>
        </body>
        """
    )
    replace_op = AmendmentOp(
        op_id="replace_15_rewrite",
        op_type=OpType.REPLACE,
        target_section="15",
        target_unit_kind="section",
        target_chapter="2",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_stripped_unique_section",
            source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            confidence=ScopeResolutionConfidence.REWRITTEN,
            resolved_chapter="2",
        ),
        source_statute="2016/533",
        lo=LegalOperation(
            op_id="replace_15_rewrite",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "2"), ("section", "15"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="15",
            target_chapter="2",
            target_part=None,
            group_ops=[replace_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            johto="",
            strict_profile=None,
        )
    )

    retarget = [
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.CARRY_FORWARD_LIVE_SECTION_RETARGET"
    ]
    assert retarget, (
        "explicit scope rewrite did not surface "
        "LOWER.CARRY_FORWARD_LIVE_SECTION_RETARGET on the scope-recovery ledger"
    )
    assert retarget[0].detail["target_chapter"] == "2"
    assert retarget[0].detail["resolved_live_chapter"] == "3"
    assert retarget[0].detail["scope_source"] == "explicit_scope_rewrite"
    assert result.output.group_ops[0].scope_confidence is not None
    assert result.output.group_ops[0].scope_confidence.resolved_chapter == "3"


def drill_restore_heading_for_explicit_facet_group_elaboration() -> None:
    """ELAB.RESTORE_HEADING_FOR_EXPLICIT_FACET reaches the group elaboration ledger.

    Production lane: ``elaborate_group`` runs the production payload-prepare lane
    (``prepare_payload_surface``) over a sparse prepared section payload that has
    been projected down to its targeted subsection — the section heading is no
    longer in the payload — and then runs the production guard
    ``_restore_source_heading_for_explicit_heading_facet``. When the group also
    carries an explicit same-section heading-facet op (``target_special ==
    "otsikko"``) and the typed source-model payload still owns the heading, the
    guard copies that source heading back onto the payload and records the typed
    ``ELAB.RESTORE_HEADING_FOR_EXPLICIT_FACET`` observation, which
    ``elaborate_group`` projects onto its ``PhaseResult`` finding ledger.

    The heading-less prepared payload is the post-sparse-prepare shape an
    omission-projected section payload leaves behind; the source-model retains
    the full source payload (heading included). The guard, the heading copy, and
    the finding projection are all production code.
    """
    from lawvm.core.payload_surface import GroupSurface
    from lawvm.core.elaboration_context import (
        snapshot_replay_lookups,
        snapshot_target_context,
    )
    from lawvm.finland.ops import get_replay_profile
    from lawvm.finland.compile_group_elaboration import (
        ElaborateGroupRequest,
        elaborate_group,
    )

    source_xml = (
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<section>"
        "<num>5 §</num>"
        "<heading>Otsikko viisi</heading>"
        "<subsection><num>2</num><content><p>Toinen momentti uusittuna.</p></content></subsection>"
        "</section>"
        "</body>"
    )
    source_model = AmendmentSourceModel.from_tree(etree.fromstring(source_xml.encode()))

    # Post-sparse-prepare payload shape: the section payload has been projected
    # down to its single targeted subsection and the heading is gone. The
    # source-model (above) still owns the section heading.
    prepared_body_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="5 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Toinen momentti uusittuna."),),
            ),
        ),
    )
    group_surface = GroupSurface(
        body_ir=prepared_body_ir,
        cross_heading_ir=None,
        source_statute="2099/1",
        target_unit_kind="section",
        target_norm="5",
        target_chapter=None,
    )

    body_op = AmendmentOp(
        op_id="replace_5_2",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        target_paragraph=2,
        source_statute="2099/1",
    )
    heading_facet_op = AmendmentOp(
        op_id="replace_5_otsikko",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        target_special="otsikko",
        source_statute="2099/1",
    )
    group_ops = [body_op, heading_facet_op]

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    lookups = snapshot_replay_lookups(state)
    result = elaborate_group(
        ElaborateGroupRequest(
            target_ctx=snapshot_target_context(state, "section", "5", None, lookups),
            lookups=lookups,
            group_surface=group_surface,
            group_ops=group_ops,
            standalone_section_targets=set(),
            foreign_scoped_standalone_section_targets=set(),
            foreign_scoped_replace_section_targets=set(),
            effective_target_part=None,
            source_model=source_model,
            johto="muutetaan 5 §:n 2 momentti ja pykälän otsikko",
            profile=get_replay_profile("legal_pit"),
            strict_profile=None,
        )
    )

    hits = [
        f for f in result.findings() if f.kind == "ELAB.RESTORE_HEADING_FOR_EXPLICIT_FACET"
    ]
    assert hits, (
        "explicit heading-facet op over a heading-less sparse payload did not "
        "surface ELAB.RESTORE_HEADING_FOR_EXPLICIT_FACET on the group elaboration "
        "finding ledger"
    )
    # The guard genuinely copied the source heading back onto the payload.
    elaborated = result.output
    assert elaborated.muutos_ir is not None
    assert any(
        child.kind is IRNodeKind.HEADING for child in elaborated.muutos_ir.children
    ), "guard fired but did not restore the source heading onto the payload"


def drill_strict_rejected_operation_group_elaboration() -> None:
    """ELAB.STRICT_REJECTED_OPERATION reaches the group elaboration ledger.

    Production lane: ``elaborate_group`` runs the production phase-1 constraint
    filter (``_filter_ops_by_constraints``) over a Swedish-only johtolause with
    no FI payload; the language-variant guard rejects the sole group op and
    ``rejected_operation_findings`` projects the blocking
    ``ELAB.STRICT_REJECTED_OPERATION`` obligation onto the ``PhaseResult``
    finding ledger (witness:
    ``test_elaborate_group_phase1_constraint_filter_records_rejected_op_obligation``).
    """
    from lawvm.core.elaboration_context import (
        snapshot_replay_lookups,
        snapshot_target_context,
    )
    from lawvm.finland.compile_group_elaboration import (
        ElaborateGroupRequest,
        elaborate_group,
    )

    muutos_tree = etree.fromstring(
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" />'
    )
    source_model = AmendmentSourceModel.from_tree(muutos_tree)
    op = AmendmentOp(
        op_id="replace_5",
        op_type=OpType.REPLACE,
        target_section="5",
        target_unit_kind="section",
        source_statute="2099/1",
    )
    group_surface_result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            target_unit_kind="section",
            target_norm="5",
            target_chapter=None,
            target_part=None,
            source_model=source_model,
        )
    )
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    lookups = snapshot_replay_lookups(state)
    result = elaborate_group(
        ElaborateGroupRequest(
            target_ctx=snapshot_target_context(state, "section", "5", None, lookups),
            lookups=lookups,
            group_surface=group_surface_result.output,
            group_ops=[op],
            standalone_section_targets=set(),
            foreign_scoped_standalone_section_targets=set(),
            foreign_scoped_replace_section_targets=set(),
            effective_target_part=None,
            source_model=source_model,
            johto="ruotsinkielinen sanamuoto",
            profile=get_replay_profile("legal_pit"),
            strict_profile=None,
        )
    )

    assert result.output.was_filtered is True
    failures = [
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
    ]
    assert failures, (
        "language-variant constraint filter did not surface "
        "ELAB.STRICT_REJECTED_OPERATION on the group elaboration finding ledger"
    )
    assert failures[0].role == "obligation"
    assert failures[0].blocking is True
    assert failures[0].detail.get("reason_code") == "ELAB.REJECTED_LANGUAGE_VARIANT_ONLY"


def drill_fi_sparse_emission_custody_unresolved_process_finish() -> None:
    """FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED reaches process findings + verdict.

    Production lane: a real projected sparse process account fails late state
    custody when its before-apply snapshot reference is replaced with an
    equal-valued fresh snapshot. ``emission_projection_findings`` emits the
    obligation; ``_finish_process_amendment`` / ``ProcessResultBuilder`` carry
    it onto the process ``PhaseResult`` ledger; registry-backed strict
    reporting and section verdicts retain the barrier. Witness:
    ``tests/test_fi_sparse_emission_projection.py::test_late_state_failure_survives_process_section_and_stored_verdict``.
    """
    from dataclasses import replace

    from lawvm.core.compile_result import (
        StrictProfile,
        compute_section_strict_verdicts,
        strict_fail_reasons_from_finding_ledger,
    )
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
    from lawvm.finland import sparse_emission_projection as projection
    from lawvm.finland.migration_ledger import MigrationLedger
    from lawvm.finland.process_pipeline import _finish_process_amendment
    from lawvm.finland.process_result_builder import (
        ProcessCompatSinks,
        ProcessResultBuilder,
        ProcessSignalBuffers,
    )
    from tests.test_fi_checked_transition_history_ingress_check import (
        _build_parent_positive_two_wave_witness,
    )
    from tests.test_fi_sparse_emission_projection import projected_receiver

    code = "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED"
    host = _build_parent_positive_two_wave_witness()
    process = projected_receiver(host).candidate.source_terminals[0].process_evidence
    assert process is not None
    assert projection.emission_projection_findings(process, "2013/910") == ()
    account = process.emission_projection_account
    fresh = ImmutableIRStateSnapshot(
        exclusively_owned_root=process.before_apply_state.to_ir_node()
    )
    bad = replace(
        process,
        emission_projection_account=replace(account, before_apply_state=fresh),
    )
    findings = projection.emission_projection_findings(bad, "2013/910")
    assert findings, "late sparse emission custody failure produced no findings"
    assert all(finding.kind == code for finding in findings), findings
    buffers = ProcessSignalBuffers.empty()
    buffers.process_findings.extend(findings)
    builder = ProcessResultBuilder(
        amendment_id="2013/910",
        buffers=buffers,
        migration_ledger=MigrationLedger(),
        migration_ledger_initial_len=0,
        composition_process_evidence=bad,
        sinks=ProcessCompatSinks(None, None, None, None, None, None, None, None),
    )
    result = _finish_process_amendment(
        ReplayState(ir=bad.returned_state.to_ir_node()),
        result_builder=builder,
        process_findings=buffers.process_findings,
        parent_id="1998/1",
        amendment_id="2013/910",
    )
    ledger = list(result.findings())
    assert any(finding.kind == code for finding in ledger), (
        "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED did not reach the process "
        "PhaseResult finding ledger"
    )
    profile = StrictProfile(name="guard_liveness_sparse_emission_custody")
    reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=(),
        canonical_ops=(),
        failures=(),
        findings=ledger,
    )
    assert code in reasons, reasons
    section_verdicts = compute_section_strict_verdicts(
        profile,
        compiled_ops=[],
        canonical_ops=[],
        failed_ops=[],
        findings=ledger,
        section_blame={"6": "2013/910", "7": "2013/910"},
    )
    assert code in section_verdicts["6"].barrier_codes
    assert section_verdicts["7"].is_strict_clean


def drill_sparse_payload_leftover_group_elaboration() -> None:
    """ELAB.SPARSE_PAYLOAD_LEFTOVER reaches the group elaboration finding ledger.

    Production lane: ``elaborate_group`` runs ``prepare_payload_surface`` and
    ``elaborate_payload_against_live``, then projects unassigned sparse payload
    slots from the production slot assignment onto blocking obligations
    (witness:
    ``test_normalize_group_payload_surfaces_unassigned_sparse_payload_slots``).
    """
    from lawvm.core.elaboration_context import (
        snapshot_replay_lookups,
        snapshot_target_context,
    )
    from lawvm.finland.compile_group_elaboration import (
        ElaborateGroupRequest,
        elaborate_group,
    )

    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="14",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="3"),
        ),
    )
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=(live_sec,)))
    lookups = snapshot_replay_lookups(state)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="14",
        target_paragraph=1,
        source_statute="2010/100",
    )
    source_xml = (
        '<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<section><num>14 §</num>"
        '<subsection><num>1</num><content><p>uusi 1 mom</p></content></subsection>'
        '<subsection><num>2</num><content><p>uusi 2 mom</p></content></subsection>'
        "<subsection><content><p>irrallinen loppu</p></content></subsection>"
        "</section></body>"
    )
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_xml.encode()),
        source_ref="2010/100",
    )
    group_surface_result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            target_unit_kind="section",
            target_norm="14",
            target_chapter=None,
            target_part=None,
            source_model=source_model,
        )
    )
    result = elaborate_group(
        ElaborateGroupRequest(
            target_ctx=snapshot_target_context(state, "section", "14", None, lookups),
            lookups=lookups,
            group_surface=group_surface_result.output,
            group_ops=[op],
            standalone_section_targets=set(),
            foreign_scoped_standalone_section_targets=set(),
            foreign_scoped_replace_section_targets=set(),
            effective_target_part=None,
            source_model=source_model,
            johto="muutetaan 14 §:n 1 momentti",
            profile=get_replay_profile("legal_pit"),
            strict_profile=None,
        )
    )

    leftovers = [
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.SPARSE_PAYLOAD_LEFTOVER"
    ]
    assert leftovers, (
        "sparse payload with unassigned subsection slots did not surface "
        "ELAB.SPARSE_PAYLOAD_LEFTOVER on the group elaboration finding ledger"
    )
    assert leftovers[0].role == "obligation"
    assert leftovers[0].blocking is False
    assert leftovers[0].detail.get("unassigned_slots") == ("2:2",)


def drill_named_row_expression_pair_bridge_group_elaboration() -> None:
    """ELAB.NAMED_ROW_EXPRESSION_PAIR_BRIDGE reaches the group elaboration ledger.

    Production lane: ``elaborate_group`` records paired FI/SV expression-row
    anchor aliases from ``AmendmentSourceModel.lookup_expression_row_anchor_aliases``
    before payload preparation (witness:
    ``test_source_model_pairs_translated_table_rows_by_unique_shared_tail``).
    """
    from lawvm.core.elaboration_context import (
        snapshot_replay_lookups,
        snapshot_target_context,
    )
    from lawvm.finland.compile_group_elaboration import (
        ElaborateGroupRequest,
        elaborate_group,
    )
    from lawvm.finland.expression_lane import FinlandExpressionLane

    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    fi_bytes = (
        """
        <akomaNtoso><act><body><section><num>1</num><subsection><content><table>
          <tr><td>Käräjäoikeus</td><td>Kanslia</td><td>Istunnot</td></tr>
          <tr><td>Oulu</td><td>Oulu</td><td>Muhos Pudasjärvi Pulkkila</td></tr>
        </table></content></subsection></section></body></act></akomaNtoso>
        """
    ).encode()
    sv_bytes = (
        """
        <akomaNtoso><act><body><section><num>1</num><subsection><content><table>
          <tr><td>Tingsrätt</td><td>Kansli</td><td>Sammanträde</td></tr>
          <tr><td>Uleåborg</td><td>Uleåborg</td><td>Muhos Pudasjärvi Pulkkila</td></tr>
        </table></content></subsection></section></body></act></akomaNtoso>
        """
    ).encode()
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(fi_bytes),
        source_ref="2004/1133",
        source_bytes=fi_bytes,
        payload_tree=lane.normalized_payload_tree(sv_bytes),
        payload_source_bytes=sv_bytes,
        payload_language=LanguageTag(value="sv"),
    )
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="1",
        target_paragraph=1,
        source_statute="2004/1133",
        named_row_targets=("oulu",),
    )
    group_surface_result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            target_unit_kind="section",
            target_norm="1",
            target_chapter=None,
            target_part=None,
            source_model=source_model,
        )
    )
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.NUM, text="1 §"),),
    )
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=(live_sec,)))
    lookups = snapshot_replay_lookups(state)
    result = elaborate_group(
        ElaborateGroupRequest(
            target_ctx=snapshot_target_context(state, "section", "1", None, lookups),
            lookups=lookups,
            group_surface=group_surface_result.output,
            group_ops=[op],
            standalone_section_targets=set(),
            foreign_scoped_standalone_section_targets=set(),
            foreign_scoped_replace_section_targets=set(),
            effective_target_part=None,
            source_model=source_model,
            johto="muutetaan 1 §",
            profile=get_replay_profile("legal_pit"),
            strict_profile=None,
        )
    )

    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.NAMED_ROW_EXPRESSION_PAIR_BRIDGE"
    ]
    assert hits, (
        "paired FI/SV table-row expression aliases did not surface "
        "ELAB.NAMED_ROW_EXPRESSION_PAIR_BRIDGE on the group elaboration ledger"
    )
    row_detail = hits[0].detail or {}
    inner = row_detail.get("detail") or {}
    assert inner.get("rule_id") == "fi.named_table_row_expression_pair_bridge.v1"
    aliases = inner.get("aliases") or []
    assert any(
        alias.get("operation_anchor") == "oulu"
        and alias.get("payload_anchor") == "uleåborg"
        for alias in aliases
    )


def drill_sparse_omission_tail_claim_group_surface() -> None:
    """ELAB.SPARSE_OMISSION_TAIL_CLAIM reaches group-surface findings.

    Production lane: ``build_sparse_omission_tail_claims`` recognizes an omitted
    carrier-section tail and ``build_group_surface`` synthesizes the missing
    descendant payload for the actual descendant target.
    """
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter>
                <num>2 luku</num>
                <section>
                  <num>29 \xc2\xa7</num>
                  <subsection><num>1 mom.</num><content>First.</content></subsection>
                  <subsection><num>2 mom.</num><content>Second.</content></subsection>
                  <hcontainer name="omission"/>
                  <subsection><num>3 mom.</num><content>Claimed tail.</content></subsection>
                </section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2099/1")
    carrier = AmendmentOp(
        op_id="replace_29",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="29",
        target_chapter="4",
        source_statute="2099/1",
    )
    descendant = AmendmentOp(
        op_id="replace_31_3",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="31",
        target_chapter="4",
        target_paragraph=3,
        source_statute="2099/1",
    )

    claims = build_sparse_omission_tail_claims([carrier, descendant], model)
    surface_result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[descendant],
            target_unit_kind="section",
            target_norm="31",
            target_chapter="4",
            target_part=None,
            source_model=model,
            sparse_omission_tail_claims=claims,
        )
    )

    assert surface_result.output.body_ir is not None
    assert surface_result.output.body_ir.label == "31"
    assert "Claimed tail." in irnode_to_text(surface_result.output.body_ir)
    assert any(finding.kind == SPARSE_OMISSION_TAIL_CLAIM_RULE for finding in surface_result.findings())


def drill_typed_descendant_payload_projection() -> None:
    """ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION reaches surface findings."""
    tree = etree.fromstring(
        b"""
        <act xmlns="urn:test"><body><hcontainer name="statuteProvisionsWrapper">
          <chapter><num>20 luku</num><section><num>225 &#xA7;</num>
            <subsection><num>1</num>
              <paragraph><num>7</num><content>selected payload</content></paragraph>
            </subsection>
            <subsection><num>2</num>
              <paragraph><num>8</num><content>other payload</content></paragraph>
            </subsection>
          </section></chapter>
        </hcontainer></body></act>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2026/178")
    op = AmendmentOp(
        op_id="guard-liveness/typed-descendant-projection",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="225",
        target_chapter="20",
        target_paragraph=1,
        target_item="7",
        source_statute="2026/178",
    )
    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[op],
            amendment_group_ops=(op,),
            target_unit_kind="section",
            target_norm="225",
            target_chapter="20",
            target_part=None,
            source_model=model,
        )
    )
    assert result.output.body_ir is not None
    assert "selected payload" in irnode_to_text(result.output.body_ir)
    assert "other payload" not in irnode_to_text(result.output.body_ir)
    assert any(
        finding.kind == "ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION"
        and finding.detail.get("disposition") == "projected_exact_typed_item_slots"
        for finding in result.findings()
    )


def drill_paired_expression_operation_structure_projection() -> None:
    """ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION reaches the live surface seam."""

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    operation_xml = b"""
        <akomaNtoso><act>
          <preamble><formula><p>muutetaan 17 &#xA7; seuraavasti:</p></formula></preamble>
          <body><section><num>17 &#xA7;</num><subsection>
            <intro><p>FI intro</p></intro>
            <paragraph><num>3)</num><content><p>FI three; 4) FI four;</p></content></paragraph>
            <paragraph><num>5)</num><content><p>FI five.</p></content></paragraph>
          </subsection></section></body>
        </act></akomaNtoso>
    """
    payload_xml = b"""
        <akomaNtoso><act>
          <preamble><formula name="enactingClause"><p>17 &#xA7; follows</p></formula></preamble>
          <body><section><num>17 &#xA7;</num><subsection>
            <intro><p>SV intro</p></intro>
            <paragraph><num>3)</num><content><p>sv three,</p></content></paragraph>
            <paragraph><num>4)</num><content><p>sv four,</p></content></paragraph>
            <paragraph><num>5)</num><content><p>sv five.</p></content></paragraph>
          </subsection></section></body>
        </act></akomaNtoso>
    """
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(operation_xml),
        source_ref="2011/266",
        source_bytes=operation_xml,
        payload_tree=lane.normalized_payload_tree(payload_xml),
        payload_source_bytes=payload_xml,
        payload_language=LanguageTag(value="sv"),
    )
    operation = AmendmentOp(
        op_id="guard-liveness/paired-expression-structure-projection",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="17",
        source_statute="2011/266",
    )
    result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=[operation],
            amendment_group_ops=(operation,),
            target_unit_kind="section",
            target_norm="17",
            target_chapter=None,
            target_part=None,
            source_model=source_model,
        )
    )
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
    ]
    assert hits, "paired-expression structure projection did not reach the finding ledger"
    assert hits[0].detail.get("projection_status") == "proved"
    # This fixture reaches the exact typed structure projector.  Embedded-item
    # marker witnesses are a separate source shape; they are covered by the
    # expression-lane integration fixtures rather than being required here.
    assert "fi.expression_payload.exact_structure_projection.v1" in hits[0].detail.get(
        "proof_refs", ()
    )
    assert result.output.body_ir is not None
    assert "sv four" in irnode_to_text(result.output.body_ir)

    # The same typed source model must reach the production compile-group
    # boundary with an explicit replay profile.  A proved projection is an
    # observation plus its proof carrier; it must not be reclassified as a
    # rejected canonical operation.
    from lawvm.finland.compile_group import compile_group_typed
    from lawvm.finland.compile_group_boundary import CompileGroupRequest
    from lawvm.finland.ops import get_replay_profile

    production_result = compile_group_typed(
        CompileGroupRequest(
            master=ReplayState(
                ir=IRNode(
                    kind=IRNodeKind.BODY,
                    children=(IRNode(kind=IRNodeKind.SECTION, label="17"),),
                )
            ),
            target_unit_kind="section",
            target_norm="17",
            target_chapter=None,
            target_part=None,
            group_ops=[operation],
            standalone_section_targets=set(),
            inserted_chapter_labels=set(),
            source_model=source_model,
            johto="",
            profile=get_replay_profile("official_consolidation"),
            strict_profile=None,
            foreign_scoped_standalone_section_targets=set(),
            foreign_scoped_replace_section_targets=set(),
        )
    )
    required = [
        finding
        for finding in production_result.findings()
        if finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED"
    ]
    assert not required


def drill_paired_expression_operation_structure_required() -> None:
    """An unresolved paired projection reaches the profile-bound guard."""

    operation_xml = b"""
        <akomaNtoso><act>
          <preamble><formula><p>muutetaan 17 &#xA7; seuraavasti:</p></formula></preamble>
          <body><section><num>17 &#xA7;</num><subsection>
            <intro><p>FI intro</p></intro>
            <paragraph><num>3)</num><content><p>FI three; 4) FI four;</p></content></paragraph>
            <paragraph><num>5)</num><content><p>FI five.</p></content></paragraph>
          </subsection></section></body>
        </act></akomaNtoso>
    """
    # The Swedish payload introduces item 6 rather than the FI-witnessed gap
    # item 4.  The paired projection must remain unresolved, so the production
    # profile guard is live and the operation is withheld.
    payload_xml = b"""
        <akomaNtoso><act>
          <preamble><formula name="enactingClause"><p>17 &#xA7; follows</p></formula></preamble>
          <body><section><num>17 &#xA7;</num><subsection>
            <intro><p>SV intro</p></intro>
            <paragraph><num>3)</num><content><p>sv three,</p></content></paragraph>
            <paragraph><num>6)</num><content><p>sv six,</p></content></paragraph>
            <paragraph><num>5)</num><content><p>sv five.</p></content></paragraph>
          </subsection></section></body>
        </act></akomaNtoso>
    """
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
    )
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(operation_xml),
        source_ref="2011/266",
        source_bytes=operation_xml,
        payload_tree=lane.normalized_payload_tree(payload_xml),
        payload_source_bytes=payload_xml,
        payload_language=LanguageTag(value="sv"),
    )
    operation = AmendmentOp(
        op_id="guard-liveness/paired-expression-structure-required",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="17",
        source_statute="2011/266",
    )
    from lawvm.finland.compile_group import compile_group_typed
    from lawvm.finland.compile_group_boundary import CompileGroupRequest
    from lawvm.finland.ops import get_replay_profile

    production_result = compile_group_typed(
        CompileGroupRequest(
            master=ReplayState(
                ir=IRNode(
                    kind=IRNodeKind.BODY,
                    children=(IRNode(kind=IRNodeKind.SECTION, label="17"),),
                )
            ),
            target_unit_kind="section",
            target_norm="17",
            target_chapter=None,
            target_part=None,
            group_ops=[operation],
            standalone_section_targets=set(),
            inserted_chapter_labels=set(),
            source_model=source_model,
            johto="",
            profile=get_replay_profile("official_consolidation"),
            strict_profile=None,
            foreign_scoped_standalone_section_targets=set(),
            foreign_scoped_replace_section_targets=set(),
        )
    )
    required = [
        finding
        for finding in production_result.findings()
        if finding.kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED"
    ]
    assert required and required[0].role == "obligation"
    assert required[0].blocking is True
    assert required[0].detail.get("projection_status") == "unresolved"
    assert required[0].detail.get("replay_profile_mode") == "official_consolidation"


def drill_sparse_omission_tail_pruned_from_carrier_compile_surface() -> None:
    """ELAB.SPARSE_OMISSION_TAIL_PRUNED_FROM_CARRIER reaches compile findings.

    Production lane: the 1995/1084 amendment has a carrier section whose source
    payload contains an omitted tail that belongs to a separately parsed
    descendant target. ``compile_amendment_ops`` routes that tail to the
    descendant payload and records the carrier-prune finding.
    """
    before = replay_xml(
        request=ReplayXmlRequest(
            parent_id="1985/336",
            mode="official_consolidation",
            stop_before="1995/1084",
            quiet=True,
            build_full_products=False,
        )
    )
    xml = get_corpus_store().read_source("1995/1084")
    assert xml is not None
    tree = etree.fromstring(xml)
    johto = get_johtolause(xml)
    source_model = AmendmentSourceModel.from_tree(tree, source_ref="1995/1084")
    phase = normalize_and_compile_ops(
        johto,
        tree,
        before.state,
        "1995/1084",
        "Asetus harjoittelukouluasetuksen muuttamisesta",
        False,
        parent_id="1985/336",
        source_model=source_model,
    )
    ops = [op for op in phase.output if _target_section(op) in {"29", "31"}]

    result = compile_amendment_ops(
        before.state,
        ops,
        source_model,
        johto,
        "official_consolidation",
        source_ref="1995/1084",
        target_statute="1985/336",
    )

    finding_kinds = {finding.kind for finding in result.findings()}
    assert SPARSE_OMISSION_TAIL_CLAIM_RULE in finding_kinds
    assert SPARSE_OMISSION_TAIL_PRUNE_RULE in finding_kinds


def drill_sparse_plain_subsection_shell_continuation_merge_payload_elaboration() -> None:
    """ELAB.SPARSE_PLAIN_SUBSECTION_SHELL_CONTINUATION_MERGE reaches elaboration.

    Production lane: ``elaborate_payload_against_live`` receives a sparse section
    payload where the source XML split an explicitly targeted previous intro
    and following plain subsection across three adjacent subsection slots.
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="31a",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="31 a §"),
            IRNode(kind=IRNodeKind.HEADING, text="Old heading"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Old first moment."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Old second moment."),),
            ),
        ),
    )
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="31a",
        target_chapter="6",
        target_part=None,
        live_node=live_sec,
        parent_node=None,
        subsection_slots=(),
        live_subsections=tuple(child for child in live_sec.children if child.kind is IRNodeKind.SUBSECTION),
        subsection_by_label={
            str(child.label): child
            for child in live_sec.children
            if child.kind is IRNodeKind.SUBSECTION and child.label
        },
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset({"31a"}),
        ),
    )
    heading_op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="31a",
        target_chapter="6",
        target_special="otsikko",
        source_statute="2019/271",
    )
    intro_op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="31a",
        target_chapter="6",
        target_paragraph=1,
        target_special="johd",
        source_statute="2019/271",
    )
    subsection_op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="31a",
        target_chapter="6",
        target_paragraph=2,
        source_statute="2019/271",
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="31a",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="31 a §"),
            IRNode(kind=IRNodeKind.HEADING, text="New heading"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="New first moment."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="This training shall consist of:"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(
                    IRNode(kind=IRNodeKind.CONTENT, text="Personnel are divided into categories."),
                    IRNode(kind=IRNodeKind.TABLE, children=(IRNode(kind=IRNodeKind.ROW, text="Category"),)),
                ),
            ),
        ),
    )

    result = elaborate_payload_against_live(
        ctx,
        [heading_op, intro_op, subsection_op],
        muutos_ir,
        set(),
    )

    kinds = {obs.kind for obs in result.elaboration_observations or ()}
    assert "ELAB.SPARSE_PLAIN_SUBSECTION_SHELL_CONTINUATION_MERGE" in kinds
    assert result.unassigned_sparse_payload_slots == ()


def drill_rebase_replaced_renumber_source_inspect_bundle() -> None:
    """ELAB.REBASE_REPLACED_RENUMBER_SOURCE reaches the inspect-amendment surface.

    Production lane: ``build_amendment_bundle`` runs the real Finland compile /
    group-elaboration path for the corpus witness ``2007/121 <- 2010/1357``.
    That path rebases the source ``REPLACE 45 § 3 mom`` to the typed
    renumber-destination slot and emits the blocking elaboration observation.
    The drill asserts the observation is consumer-visible on the same debug
    surface used during bench/divergence triage; it does not hand-build the
    observation.
    """
    from lawvm.tools.inspect_amendment import build_amendment_bundle

    bundle = build_amendment_bundle("2007/121", "2010/1357", mode="official_consolidation")
    group = next(group for group in bundle["groups"] if group["target_norm"] == "45")

    assert any(
        observation["kind"] == "ELAB.REBASE_REPLACED_RENUMBER_SOURCE"
        and observation["detail"]["rebases"] == [
            {
                "from_paragraph": 3,
                "to_paragraph": 4,
                "op_description": "REPLACE 5 luku 45 § 3 mom",
            }
        ]
        for observation in group["elaboration_observations"]
    )


def drill_effect_lifecycle_target_unresolved_apply_lane() -> None:
    """APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED reaches strict barrier from the builder.

    Production lane: ``build_finland_effect_lifecycle`` (the deciding builder) is
    driven with a commencement/expiry lifecycle override whose target effect is
    absent, so the builder genuinely produces an ``unresolved_effect_target``
    lifecycle event carrying NO ``source_finding``. The production verdict ledger
    ``strict_fail_reasons_from_finding_ledger`` then derives
    APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED from that event (compile_result.py
    effect-lifecycle branch) and ``compute_verdict_from_registry`` surfaces it in
    ``CompileVerdict.barrier_codes``. The deciding input (the unresolved event) is
    produced by the real builder, not hand-built.
    """
    from lawvm.finland.effect_lifecycle_signals import (
        EffectLifecycleOverride,
        EffectLifecycleOverrideScope,
    )
    from lawvm.finland.effect_lifecycle_projection import build_finland_effect_lifecycle

    lifecycle_projection = build_finland_effect_lifecycle(
        target_statute="1990/1",
        canonical_ops=(),
        temporal_events=(),
        lifecycle_overrides=(
            EffectLifecycleOverride(
                source_statute="2021/2",
                target_statute="2020/1",
                scope=EffectLifecycleOverrideScope.sections(("4 a",)),
                expiry="2022-12-31",
                context="accepted_amendment",
            ),
        ),
    )
    lifecycle_events = lifecycle_projection.lifecycle_events
    assert any(e.kind == "unresolved_effect_target" for e in lifecycle_events), (
        "the lifecycle builder did not produce an unresolved-effect-target event"
    )
    assert all(
        not str(e.detail.get("source_finding") or "").strip()
        for e in lifecycle_events
        if e.kind == "unresolved_effect_target"
    ), "the unresolved event already carries a source_finding; the generic barrier won't fire"

    reasons = strict_fail_reasons_from_finding_ledger(
        _DRILL_STRICT_PROFILE,
        compiled_ops=[],
        canonical_ops=[],
        failures=[],
        findings=[],
        effect_lifecycle_events=lifecycle_events,
    )
    verdict = compute_verdict_from_registry(_DRILL_STRICT_PROFILE, reasons)
    assert "APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED" in verdict.barrier_codes


def drill_apply_word_substitution_strict_fail_reasons_from_structural_enum() -> None:
    """APPLY.WORD_SUBSTITUTION reaches the strict verdict barrier from canonical ops.

    Production lane: ``strict_fail_reasons_from_finding_ledger`` (emit site
    lawvm.core.compile_result) derives APPLY.WORD_SUBSTITUTION when
    ``canonical_ops`` carries ``StructuralAction.TEXT_PATCH``; the consumer-visible
    surface is ``CompileVerdict.barrier_codes``. Witness:
    ``test_compile_result.py::TestStrictFailReasonsFromFindingLedger::test_strict_fail_reasons_detects_text_substitution_from_structural_enum``.
    """
    reasons = strict_fail_reasons_from_finding_ledger(
        _DRILL_STRICT_PROFILE,
        compiled_ops=(),
        canonical_ops=(
            LegalOperation(
                op_id="op",
                sequence=1,
                action=StructuralAction.TEXT_PATCH,
                target=LegalAddress(path=(("section", "1"),)),
            ),
        ),
        failures=(),
        findings=(),
    )
    assert reasons == ["APPLY.WORD_SUBSTITUTION"]
    verdict = compute_verdict_from_registry(_DRILL_STRICT_PROFILE, reasons)
    assert "APPLY.WORD_SUBSTITUTION" in verdict.barrier_codes


def _route_rejection_findings(
    *,
    route_reason: str,
    route_target_amendment_id: str = "",
    johto: str = "",
    source_model: AmendmentSourceModel | None = None,
) -> list[Finding]:
    """Drive Finland's production route-rejection handler and collect findings."""
    from lxml import etree

    from lawvm.finland.process_route_rejection import ProcessRouteRejectionContext

    findings: list[Finding] = []

    def record_finding(**kwargs: Any) -> Finding:
        finding = Finding(
            kind=kwargs["kind"],
            role=kwargs["role"],
            stage="process_muutoslaki.route_rejection",
            detail=kwargs.get("detail") or {},
            source_statute=kwargs["source_statute"],
            blocking=bool(kwargs.get("blocking", kwargs["role"] == "obligation")),
        )
        findings.append(finding)
        return finding

    ctx = ProcessRouteRejectionContext(
        amendment_id="2020/100",
        parent_id="2021/100",
        parent_title="Guard Liveness Parent",
        source_title="Guard Liveness Amendment",
        johto=johto,
        source_model=(
            source_model
            if source_model is not None
            else AmendmentSourceModel.from_tree(etree.Element("Laki"))
        ),
        route_reason=route_reason,
        route_target_amendment_id=route_target_amendment_id,
        strict_profile=None,
        replay_mode="legal_pit",
        lo_ops_out=None,
        vts_skipped_targets=[],
        commencement_expiry_override_notes=[],
        effect_relation_signals=[],
        record_finding=record_finding,
        replay_print=lambda _message: None,
    )
    ctx.handle()
    return findings


def drill_pending_amendment_effect_unresolved_route_rejection_barrier() -> None:
    """APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED fires from route rejection.

    Production lane: ``ProcessRouteRejectionContext.handle`` classifies a
    pending amendment-of-amendment skip, emits the typed effect-relation signal
    and blocking finding, then the real strict verdict mapping exposes the code
    in ``CompileVerdict.barrier_codes``.
    """
    findings = _route_rejection_findings(
        route_reason="pending_amendment_of_parent_skip",
        route_target_amendment_id="2019/50",
    )
    assert any(f.kind == "APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED" for f in findings)
    barrier_codes = _verdict_barrier_codes_from_findings(findings=findings)
    assert "APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED" in barrier_codes


def drill_pending_amendment_cross_act_target_mismatch_barrier() -> None:
    """Cross-act target disagreement fires through route rejection."""

    source_bytes = get_corpus_store().read_source("2018/826")
    assert source_bytes is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref="2018/826",
        source_bytes=source_bytes,
    )
    findings = _route_rejection_findings(
        route_reason="pending_amendment_of_parent_skip",
        route_target_amendment_id="2017/999",
        source_model=source_model,
    )

    mismatch = tuple(
        finding
        for finding in findings
        if finding.kind
        == "APPLY.PENDING_AMENDMENT_CROSS_ACT_TARGET_MISMATCH"
    )
    assert len(mismatch) == 1
    assert mismatch[0].blocking is True
    assert mismatch[0].detail["qualified_target_statute"] == "2018/414"
    assert mismatch[0].detail["route_target_amendment_id"] == "2017/999"
    barrier_codes = _verdict_barrier_codes_from_findings(
        findings=findings
    )
    assert (
        "APPLY.PENDING_AMENDMENT_CROSS_ACT_TARGET_MISMATCH"
        in barrier_codes
    )


def drill_meta_repeal_effect_unresolved_route_rejection_barrier() -> None:
    """APPLY.META_REPEAL_EFFECT_UNRESOLVED fires from route rejection.

    Production lane: a meta-repeal-shaped route rejection with malformed target
    citation reaches the unresolved meta-repeal branch, records the blocking
    effect-lifecycle finding, and the real strict verdict mapping exposes it.
    """
    findings = _route_rejection_findings(
        route_reason="citation_mismatch_skip",
        johto="kumotaan eräiden lakien muuttamisesta annetun lain ( 123/ ) 3 §",
    )
    assert any(f.kind == "APPLY.META_REPEAL_EFFECT_UNRESOLVED" for f in findings)
    barrier_codes = _verdict_barrier_codes_from_findings(findings=findings)
    assert "APPLY.META_REPEAL_EFFECT_UNRESOLVED" in barrier_codes


def drill_source_corrected_by_patch_execute_replay_lane() -> None:
    """APPLY.SOURCE_CORRECTED_BY_PATCH reaches the replay finding ledger.

    Production lane: ``execute_replay_plan`` extends the finding ledger with
    base-source correction obligations for each operation in the correction evidence
    on the plan (witness:
    ``test_fi_replay_pipeline::test_execute_replay_plan_emits_base_source_correction_finding``).
    """
    from lawvm.finland.corrigendum import (
        AmendmentSourceCorrectionEvidence,
        BaseSourceCorrectionApplication,
        BaseSourceCorrectionDisposition,
    )
    from lawvm.finland.process_request import ProcessAmendmentRequest
    from lawvm.finland.process_result_builder import ProcessAmendmentSinks
    from lawvm.finland.source_model import content_digest_witness

    plan = ReplayPlan(
        parent_id="1989/354",
        replay_mode="legal_pit",
        replay_profile=ReplayProfile(
            mode="legal_pit",
            synthesize_repeal_placeholders=False,
            replace_same_numbered_section_insert=False,
            replace_same_numbered_container_insert=False,
            normalize_replay_text=False,
        ),
        ctx=StatuteContext(
            id="1989/354",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[],
        amendment_ids=[],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
        base_source_correction=BaseSourceCorrectionApplication(
            "1989/354", b"<body/>", BaseSourceCorrectionDisposition.APPLIED,
            AmendmentSourceCorrectionEvidence(
                ("body_patch/1989/354/0",),
                content_digest_witness(b"<body><p>old</p></body>"),
                content_digest_witness(b"<body/>"),
            ),
            (),
        ),
    )
    findings: list[Finding] = []

    def fail_process_muutoslaki(
        _request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        raise AssertionError("no amendments should be processed")

    execute_replay_plan(
        plan,
        corpus=cast(Any, object()),
        process_muutoslaki=fail_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=lambda ir: [],
        findings_out=findings,
    )

    hits = [finding for finding in findings if finding.kind == "APPLY.SOURCE_CORRECTED_BY_PATCH"]
    assert hits, "base source correction did not reach the finding ledger"
    finding = hits[0]
    assert finding.source_statute == "1989/354"
    assert finding.detail["op_id"] == "body_patch/1989/354/0"
    assert finding.detail["source_role"] == "base_statute_xml"


def drill_source_incomplete_num_collision_route_rejection_barrier() -> None:
    """APPLY.SOURCE_INCOMPLETE fires from NUM-collision route rejection.

    Production lane: ``ProcessRouteRejectionContext.handle`` classifies a
    ``num_collision_skip`` routing rejection, records the blocking
    ``APPLY.SOURCE_INCOMPLETE`` finding, and the real strict verdict mapping
    exposes it in ``CompileVerdict.barrier_codes``.
    """
    findings = _route_rejection_findings(route_reason="num_collision_skip")
    incomplete = [finding for finding in findings if finding.kind == "APPLY.SOURCE_INCOMPLETE"]
    assert len(incomplete) == 1
    assert incomplete[0].detail["route_reason"] == "num_collision_skip"
    assert incomplete[0].detail["rule_id"] == "fi.route_rejection.num_collision"
    barrier_codes = _verdict_barrier_codes_from_findings(findings=findings)
    assert "APPLY.SOURCE_INCOMPLETE" in barrier_codes


def drill_frontend_internal_error_parse_surface() -> None:
    """PARSE.FRONTEND_INTERNAL_ERROR reaches the parse-layer findings surface.

    Production lane: the Finnish clause compiler ``parse_clause`` wraps the
    production resolver / lowerer in a RuntimeError guard. When the resolver
    raises (a real internal compiler fault), the production guard records a
    ``severity="bug"`` frontend diagnostic, which ``frontend_diagnostic_findings``
    projects to PARSE.FRONTEND_INTERNAL_ERROR in ``ClauseParseResult.findings``.

    The fault is injected by making the production resolver raise; the guard,
    the diagnostic, and the finding projection are all production code. This is
    the surface where the code IS visible. (The separate, known frontend-ingress
    loss of this code is documented as xfail debt below.)
    """
    import lawvm.finland.johtolause.surface_resolve as surface_resolve
    from lawvm.finland.johtolause import api

    from unittest.mock import patch as _patch

    def raising_resolver(clause: surface_resolve.SurfaceClause) -> NoReturn:
        raise RuntimeError("synthetic internal resolver fault for guard-liveness drill")

    with _patch.object(surface_resolve, "resolve_surface_clause", raising_resolver):
        result = api.parse_clause("Muutetaan lain 1 §.")

    hits = [f for f in result.findings if f.kind == "PARSE.FRONTEND_INTERNAL_ERROR"]
    assert hits, "internal resolver fault did not surface PARSE.FRONTEND_INTERNAL_ERROR"
    finding = hits[0]
    assert finding.role == "violation"
    assert finding.blocking is True


def _drill_renumber_rop():
    """Build a real RENUMBER ResolvedOp + Relabel intent over a small statute.

    Returns ``(state, ctx, op, rop)`` ready for the production ``apply_op`` /
    ``apply_ops_to_tree`` lane. The op renumbers section 73 -> 61 inside chapter 7,
    which the production apply genuinely performs (a real ``applied`` mutation
    event with renumbered paths), so the mutation-accounting and observed-vs-
    declared guards have a real apply to reason over.
    """
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyPolicy,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
    from lawvm.finland.ops import AmendmentOp, ResolvedOp

    def _num(text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.NUM, text=text)

    def _sec(label: str, text: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            children=(_num(f"{label} §"), IRNode(kind=IRNodeKind.CONTENT, text=text)),
        )

    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(_num("7 luku"), _sec("60", "sixty"), _sec("62", "sixty-two"), _sec("73", "old73")),
            ),
        ),
    )
    state = ReplayState(ir=body)
    ctx = StatuteContext(id="0/0", title="", base_ir=body, base_xml_bytes=b"<body/>")

    lo = LegalOperation(
        op_id="renumber_73_to_61",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "7"), ("section", "73"))),
        destination=LegalAddress(path=(("chapter", "7"), ("section", "61"))),
        source=OperationSource(statute_id="1994/318"),
    )
    op = AmendmentOp(
        op_id="renumber_73_to_61",
        op_type=OpType.RENUMBER,
        target_section="73",
        target_unit_kind="section",
        target_chapter="7",
        source_statute="1994/318",
        lo=lo,
    )
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=LegalAddress(path=(("chapter", "7"), ("section", "73")))),
        destination=NodeTarget(address=LegalAddress(path=(("chapter", "7"), ("section", "61")))),
        contract=ExecutionContract(occupancy=OccupancyPolicy.same_slot_replace(), coverage=CoverageMode.EXACT),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter="7",
    )
    rop.intent = intent
    return state, ctx, op, rop


def drill_replay_unknown_mutation_outcome_apply_lane() -> None:
    """REPLAY_UNKNOWN_MUTATION_OUTCOME surfaces from the production apply lane.

    Production lane: ``apply_op`` performs a real RENUMBER and stamps the mutation
    event via the production helper ``_emit_apply_mutation_event_for_rop``. The
    drill patches that production stamping helper to force an outcome label that
    is absent from APPLIED/FAILED/SKIPPED outcome sets, then runs the production
    mutation-accounting guard ``check_apply_mutation_accounting`` over the real
    events. An unknown outcome would otherwise silently bypass all boundary
    accounting; the guard must fail loudly with REPLAY_UNKNOWN_MUTATION_OUTCOME.
    """
    from unittest.mock import patch as _patch

    import lawvm.finland.apply_typed_dispatch as apply_typed_dispatch
    from lawvm.finland.apply import apply_op
    from lawvm.finland.apply_events import (
        ApplyMutationEvent,
        check_apply_mutation_accounting,
        _emit_apply_mutation_event_from_receipt as _real_receipt_emit,
    )

    state, ctx, _op, rop = _drill_renumber_rop()
    events: list[ApplyMutationEvent] = []

    def _unknown_outcome_emit(
        mutation_events_out: list[ApplyMutationEvent] | None,
        *,
        receipt: Any,
        outcome: str,
        rop: Any = None,
        op: Any = None,
        used_fallback_tags: tuple[str, ...] = (),
        **kwargs: Any,
    ) -> None:
        # Force an outcome label outside the registered outcome sets while leaving
        # the rest of the real production event construction intact.
        return _real_receipt_emit(
            mutation_events_out,
            receipt=receipt,
            outcome="freshly_invented_outcome",
            rop=rop,
            op=op,
            used_fallback_tags=used_fallback_tags,
        )

    with _patch.object(apply_typed_dispatch, "_emit_apply_mutation_event_from_receipt", _unknown_outcome_emit):
        apply_op(state, None, ctx, None, rop=rop, replay_mode="legal_pit", mutation_events_out=events)

    assert events, "production apply did not emit a mutation event"
    assert events[-1].outcome == "freshly_invented_outcome"
    violations = check_apply_mutation_accounting(events)
    hits = [v for v in violations if v.split(" ", 1)[0] == "REPLAY_UNKNOWN_MUTATION_OUTCOME"]
    assert hits, (
        "unknown mutation outcome label did not surface REPLAY_UNKNOWN_MUTATION_OUTCOME "
        "from the production mutation-accounting guard"
    )


def drill_replay_undeclared_tree_touch_apply_lane() -> None:
    """APPLY.REPLAY_UNDECLARED_TREE_TOUCH observes an undeclared touch from production.

    Production lane: ``apply_ops_to_tree`` performs a real RENUMBER and, inside
    the resolved-op apply boundary, runs the production passive
    observed-vs-declared cross-check (gated by
    ``OBSERVED_MUTATION_CROSS_CHECK_ENABLED``) against the op's declared mutation
    events. The drill patches the production stamping helper to under-declare
    (drop the renumbered/target/parent paths) so the genuine observed tree change
    is no longer explained by the declared event paths. The cross-check is
    passive (observation role, never gates replay); the drill asserts it records
    a REPLAY_UNDECLARED_TREE_TOUCH result carrying the undeclared path payload.
    """
    from unittest.mock import patch as _patch

    from lxml import etree

    import lawvm.finland.apply_typed_dispatch as apply_typed_dispatch
    import lawvm.finland.apply_resolved_op as apply_resolved_op
    import lawvm.finland.apply_ops_executor as apply_ops_executor
    from lawvm.core.mutation_accounting import MutationAccountingResult
    from lawvm.finland.apply_events import (
        ApplyMutationEvent,
        _emit_apply_mutation_event_for_rop as _real_emit,
    )
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks

    assert apply_resolved_op.OBSERVED_MUTATION_CROSS_CHECK_ENABLED, (
        "observed-vs-declared cross-check is disabled; the K1 gate cannot observe"
    )

    state, ctx, op, rop = _drill_renumber_rop()
    events: list[ApplyMutationEvent] = []
    observed: list[MutationAccountingResult] = []

    def _underdeclaring_emit(
        mutation_events_out: list[ApplyMutationEvent] | None,
        **kwargs: Any,
    ) -> None:
        # Keep the real apply, but emit an event that declares none of the paths
        # the apply actually touched — the observed diff is then unexplained.
        kwargs["renumbered_paths"] = ()
        kwargs["resolved_target_path"] = None
        kwargs["parent_path"] = None
        return _real_emit(mutation_events_out, **kwargs)

    def _underdeclaring_receipt_emit(
        mutation_events_out: list[ApplyMutationEvent] | None,
        *,
        receipt: Any,
        outcome: str,
        rop: Any = None,
        op: Any = None,
        used_fallback_tags: tuple[str, ...] = (),
    ) -> None:
        assert rop is not None
        _underdeclaring_emit(
            mutation_events_out,
            rop=rop,
            helper=receipt.helper,
            outcome=outcome,
            consumed_paths=(),
            created_paths=(),
            removed_paths=(),
            replaced_paths=(),
            renumbered_paths=(),
            placeholder_created_paths=(),
            placeholder_consumed_paths=(),
            used_fallback_tags=used_fallback_tags,
        )

    muutos_tree = etree.fromstring(b"<body/>")
    with _patch.object(
        apply_typed_dispatch,
        "_emit_apply_mutation_event_from_receipt",
        _underdeclaring_receipt_emit,
    ):
        apply_ops_executor._apply_ops_to_tree_typed(
            ApplyOpsRequest(
                state=state,
                ctx=ctx,
                resolved=[rop],
                ops=[op],
                source_model=AmendmentSourceModel.from_tree(muutos_tree),
                johto="muutetaan",
                amendment_id="1994/318",
                source_title="Laki",
                amendment_issue_date=None,
                amendment_effective_date=None,
                amendment_expiry_date=None,
                replay_mode="legal_pit",
                strict_profile=None,
                vts_ops_enrich_done=True,
            ),
            ApplyOpsSinks(
                mutation_events_out=events,
                observed_touch_results_out=observed,
            ),
        )

    hits = [r for r in observed if r.code == "REPLAY_UNDECLARED_TREE_TOUCH"]
    assert hits, (
        "production apply touched an undeclared tree path but the observed-vs-"
        "declared cross-check did not record REPLAY_UNDECLARED_TREE_TOUCH"
    )
    result = hits[0]
    assert result.out_of_scope_paths, "undeclared-touch observation carried no path payload"
    assert result.out_of_scope_paths == ((("chapter", "7"),),)


def _run_mutation_boundary_drill(
    perturb: Callable[[Dict[str, Any]], None],
) -> list[Finding]:
    """Drive the production apply + replay-evidence projection lanes for a drill.

    Runs the production ``apply_op`` over a real RENUMBER ResolvedOp so a genuine
    ``ApplyMutationEvent`` with a real landed footprint is produced, then patches
    the production stamping helper ``_emit_apply_mutation_event_from_receipt`` to
    perturb only the outcome / declared paths (the rest of the event is built by
    the real production receipt-derivation). The resulting events are then fed to
    the production ``project_replay_evidence`` projector, which runs the real
    mutation-accounting guard (``check_mutation_accounting``) and projects any
    violation onto ``request.replay_findings``. The returned ledger is the
    consumer-visible replay finding surface.
    """
    from unittest.mock import patch as _patch

    import lawvm.finland.apply_typed_dispatch as apply_typed_dispatch
    from lawvm.finland.apply import apply_op
    from lawvm.finland.apply_events import (
        ApplyMutationEvent,
        _emit_apply_mutation_event_for_rop as _real_for_rop,
    )
    from lawvm.finland.replay_evidence_projection import (
        ReplayEvidenceProjectionRequest,
        project_replay_evidence,
    )

    state, ctx, _op, rop = _drill_renumber_rop()
    events: list[ApplyMutationEvent] = []

    def _perturbing_receipt_emit(
        mutation_events_out: list[ApplyMutationEvent] | None,
        *,
        receipt: Any,
        outcome: str,
        rop: Any = None,
        op: Any = None,
        used_fallback_tags: tuple[str, ...] = (),
    ) -> None:
        # Rebuild exactly what the real receipt-derivation would pass, then let
        # the drill perturb only the fields under test (outcome / paths).
        assert rop is not None
        landed = receipt.landed_primary_path
        fields: Dict[str, Any] = dict(
            rop=rop,
            helper=receipt.helper,
            outcome=outcome,
            resolved_target_path=landed,
            parent_path=(landed[:-1] if landed else None),
            consumed_paths=receipt.consumed_paths,
            created_paths=receipt.created_paths,
            removed_paths=receipt.removed_paths,
            replaced_paths=receipt.replaced_paths,
            renumbered_paths=receipt.renumbered_paths,
            placeholder_created_paths=receipt.placeholder_created_paths,
            placeholder_consumed_paths=receipt.placeholder_consumed_paths,
            used_fallback_tags=used_fallback_tags,
        )
        perturb(fields)
        _real_for_rop(mutation_events_out, **fields)

    with _patch.object(
        apply_typed_dispatch,
        "_emit_apply_mutation_event_from_receipt",
        _perturbing_receipt_emit,
    ):
        apply_op(
            state,
            None,
            ctx,
            None,
            rop=rop,
            replay_mode="legal_pit",
            mutation_events_out=events,
        )

    assert events, "production apply did not emit a mutation event"
    findings: list[Finding] = []
    project_replay_evidence(
        ReplayEvidenceProjectionRequest(
            parent_id="1994/318",
            replay_findings=findings,
            source_pathologies=[],
            elaboration_observations=[],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            regex_recognition_coverages=[],
            commencement_expiry_overrides=[],
            write_audits=[],
            mutation_events=events,
            restructure_plans=[],
            source_pathologies_out=None,
            replay_meta_out=None,
            strict_profile=None,
            replay_print=lambda _message: None,
        )
    )
    return findings


def _assert_blocking_replay_finding(findings: list[Finding], code: str) -> None:
    hits = [f for f in findings if f.kind == code]
    assert hits, (
        f"production apply mutation-boundary guard did not surface {code} on the "
        f"replay finding ledger; saw {sorted({f.kind for f in findings})}"
    )
    finding = hits[0]
    assert finding.role == "violation", f"{code} reached the ledger non-blocking (role={finding.role})"
    assert finding.blocking is True, f"{code} reached the ledger with blocking=False"


def drill_replay_skipped_op_mutated_tree_apply_lane() -> None:
    """REPLAY_SKIPPED_OP_MUTATED_TREE reaches the replay finding ledger as blocking.

    Production lane: ``apply_op`` performs a real RENUMBER (a genuine renumbered
    footprint), but the production stamping is perturbed to record the outcome as
    ``skipped`` while still carrying the touched paths. A skipped op that mutated
    the tree is a mutation-boundary violation; the production
    ``check_mutation_accounting`` guard inside ``project_replay_evidence`` must
    project it onto ``replay_findings`` as blocking.
    """

    def _perturb(fields: Dict[str, Any]) -> None:
        fields["outcome"] = "skipped"

    findings = _run_mutation_boundary_drill(_perturb)
    _assert_blocking_replay_finding(findings, "REPLAY_SKIPPED_OP_MUTATED_TREE")


def drill_replay_failed_op_mutated_tree_apply_lane() -> None:
    """REPLAY_FAILED_OP_MUTATED_TREE reaches the replay finding ledger as blocking.

    Production lane: a real RENUMBER apply whose production stamping is perturbed
    to record the outcome as ``failed`` while still carrying the touched paths. A
    failed op that nonetheless mutated the tree is a mutation-boundary violation
    the production guard must surface as blocking.
    """

    def _perturb(fields: Dict[str, Any]) -> None:
        fields["outcome"] = "failed"

    findings = _run_mutation_boundary_drill(_perturb)
    _assert_blocking_replay_finding(findings, "REPLAY_FAILED_OP_MUTATED_TREE")


def drill_replay_missing_primary_target_consumption_apply_lane() -> None:
    """REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION reaches the ledger as blocking.

    Production lane: a real RENUMBER apply whose production stamping is perturbed
    to record an ``applied`` outcome that declares no touched paths at all. An
    applied op that consumed none of its primary target is a mutation-boundary
    violation the production guard must surface as blocking.
    """

    def _perturb(fields: Dict[str, Any]) -> None:
        fields["outcome"] = "applied"
        fields["renumbered_paths"] = ()
        fields["consumed_paths"] = ()
        fields["created_paths"] = ()
        fields["removed_paths"] = ()
        fields["replaced_paths"] = ()
        fields["placeholder_created_paths"] = ()
        fields["placeholder_consumed_paths"] = ()

    findings = _run_mutation_boundary_drill(_perturb)
    _assert_blocking_replay_finding(findings, "REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION")


def drill_replay_apply_boundary_unresolved_apply_lane() -> None:
    """REPLAY_APPLY_BOUNDARY_UNRESOLVED reaches the replay finding ledger as blocking.

    Production lane: a real RENUMBER apply that genuinely touched the tree, but
    whose production stamping is perturbed to declare neither a resolved target
    path nor a parent path. With no allowed effect region the apply boundary is
    unresolvable, so the production guard cannot account for the observed change
    and must surface the violation as blocking.
    """

    def _perturb(fields: Dict[str, Any]) -> None:
        fields["outcome"] = "applied"
        fields["resolved_target_path"] = None
        fields["parent_path"] = None

    findings = _run_mutation_boundary_drill(_perturb)
    _assert_blocking_replay_finding(findings, "REPLAY_APPLY_BOUNDARY_UNRESOLVED")


def drill_replay_apply_boundary_touch_outside_target_apply_lane() -> None:
    """REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET reaches the ledger as blocking.

    Production lane: a real RENUMBER apply that touched chapter 7, but whose
    production stamping is perturbed to declare an unrelated target/parent
    (chapter 99). The genuine touched paths then fall outside the declared
    allowed region, so the production boundary guard must surface the
    out-of-target touch as a blocking violation.
    """

    def _perturb(fields: Dict[str, Any]) -> None:
        fields["outcome"] = "applied"
        fields["resolved_target_path"] = (("chapter", "99"), ("section", "1"))
        fields["parent_path"] = (("chapter", "99"),)

    findings = _run_mutation_boundary_drill(_perturb)
    _assert_blocking_replay_finding(findings, "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET")


# ---------------------------------------------------------------------------
# xfail drills: verified structurally-unsatisfiable guards (liveness debt)
# ---------------------------------------------------------------------------


def drill_occupancy_policy_violation_finland_production() -> None:
    """APPLY.OCCUPANCY_POLICY_VIOLATION fires from the Finland apply lane.

    Production lane: the intent is built by the real ``_build_canonical_intent``
    (no hand-built policy), so the occupancy contract is the per-action policy
    the production builder assigns to a REPLACE. The drill puts the target slot
    into the tombstone occupancy class — the legitimate-but-non-primary
    reenactment lane — and runs the production ``_check_occupancy_policy``
    guard, asserting it records the observational finding. (Before the
    per-action policies, REPLACE carried ``allowed_from = frozenset(
    OccupancyClass)`` and the guard was structurally unsatisfiable.)
    """
    from lawvm.core.canonical_intent import NodeTarget, Replace
    from lawvm.core.ir import IRNode, LegalAddress
    from lawvm.core.occupancy import OccupancyClass
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.finland.apply_policy import _check_occupancy_policy
    from lawvm.finland.ops import AmendmentOp, ResolvedOp, _build_canonical_intent

    op = AmendmentOp(
        op_id="guard-liveness/occupancy",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="1",
        source_statute="1991/1",
    )
    rop = ResolvedOp(
        op=op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"),
        cross_ir=None,
        amend_sub_ir=None,
        op_id=op.op_id,
        target_unit_kind="section",
        target_norm="1",
        _op_type_seed=OpType.REPLACE,
        _source_statute_override="1991/1",
        _target_address_override=LegalAddress(path=(("section", "1"),)),
    )

    intent = _build_canonical_intent(rop)
    assert isinstance(intent, Replace), (
        "production builder did not produce a Replace intent for a REPLACE op"
    )
    assert isinstance(intent.target, NodeTarget)
    # Production REPLACE policy must be able to reject some occupancy class;
    # an all-classes allowed_from is the vacuity bug this drill guards against.
    assert intent.contract.occupancy.allowed_from != frozenset(OccupancyClass), (
        "production REPLACE policy permits every occupancy class; the occupancy "
        "guard would be structurally unsatisfiable again"
    )

    # Tombstone slot: REPLACE is allowed (reenactment lane) but non-primary, so
    # the production guard records the observational finding.
    tombstone = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                attrs={"lawvm_repeal_placeholder": "1"},
            ),
        ),
    )
    state = ReplayState(ir=tombstone)
    findings: list[Finding] = []
    _check_occupancy_policy(
        state,
        rop,
        intent,
        (("section", "1"),),
        "guard-liveness/occupancy",
        findings_out=findings,
    )

    hits = [f for f in findings if f.kind == "APPLY.OCCUPANCY_POLICY_VIOLATION"]
    assert hits, (
        "production REPLACE-on-tombstone did not record an occupancy policy "
        "observation"
    )
    finding = hits[0]
    assert finding.role == "observation"
    assert finding.blocking is False
    assert finding.detail["current_occupancy"] == "tombstone"


def drill_occupancy_temporally_disjoint_insert_finland_production() -> None:
    """APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT fires from the Finland apply lane.

    Production lane: a temporary gap-filler INSERT in force 2023-01-01 through
    2023-06-30 (exclusive kernel cutoff expires=2023-07-01) whose exact slot is
    occupied in fold order by a deferred-commencement twin effective 2023-07-01
    (the 2010/1326 ← 2022/1281 + 2022/1282 staggered twin-law family). The
    windows share the boundary day's midnight but are disjoint in legal time;
    the production ``_check_occupancy_policy`` guard must record the typed
    disjoint-window observation INSTEAD of an occupancy policy violation.
    """
    from lawvm.core.canonical_intent import Insert
    from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.finland.apply_policy import _check_occupancy_policy
    from lawvm.finland.ops import AmendmentOp, ResolvedOp, _build_canonical_intent

    op = AmendmentOp(
        op_id="guard-liveness/occupancy-disjoint",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="78c",
        target_chapter="8",
        source_statute="2022/1282",
    )
    rop = ResolvedOp(
        op=op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="78c"),
        cross_ir=None,
        amend_sub_ir=None,
        op_id=op.op_id,
        target_unit_kind="section",
        target_norm="78c",
        _op_type_seed=OpType.INSERT,
        _source_statute_override="2022/1282",
        _target_address_override=LegalAddress(
            path=(("chapter", "8"), ("section", "78c"))
        ),
        _op_source_override=OperationSource(
            statute_id="2022/1282",
            title="väliaikainen",
            effective="2023-01-01",
            # Exclusive kernel cutoff: prose "voimassa 30.6.2023" ⇒ 2023-07-01.
            expires="2023-07-01",
        ),
    )

    intent = _build_canonical_intent(rop)
    assert isinstance(intent, Insert), (
        "production builder did not produce an Insert intent for an INSERT op"
    )

    live = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="8",
                children=(IRNode(kind=IRNodeKind.SECTION, label="78c"),),
            ),
        ),
    )
    history = [
        LegalOperation(
            op_id="guard-liveness/occupancy-disjoint-occupant",
            sequence=0,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "8"), ("section", "78c"))),
            source=OperationSource(
                statute_id="2022/1281",
                title="pysyvä",
                effective="2023-07-01",
            ),
        )
    ]
    state = ReplayState(ir=live)
    findings: list[Finding] = []
    _check_occupancy_policy(
        state,
        rop,
        intent,
        (("chapter", "8"), ("section", "78c")),
        "guard-liveness/occupancy-disjoint",
        findings_out=findings,
        replay_history_ops=history,
    )

    violations = [f for f in findings if f.kind == "APPLY.OCCUPANCY_POLICY_VIOLATION"]
    assert not violations, (
        "temporally disjoint twin insert was still recorded as an occupancy "
        "policy violation"
    )
    hits = [
        f for f in findings if f.kind == "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT"
    ]
    assert hits, (
        "temporally disjoint twin insert did not record the typed "
        "disjoint-window observation"
    )
    finding = hits[0]
    assert finding.role == "observation"
    assert finding.blocking is False
    assert finding.detail["occupant_effective"] == "2023-07-01"


def drill_replay_product_invariant_violation_cross_act() -> None:
    """APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION cross-act conflict surface.

    Structural cause (xfail): the UK same-day order-normalization diagnostic in
    uk_legislation/ordering.py groups effects by an ``_EffectOrderingGroupKey``
    that includes ``affecting_act_id``. Cross-act conflicts therefore always
    land in different groups and can never be compared, so the same-day
    conflict guard is structurally unable to observe a cross-act ordering
    violation. There is no production input that drives this guard into its
    firing state for the cross-act case.
    """
    raise AssertionError(
        "UK same-day ordering groups by affecting_act_id, so cross-act ordering "
        "conflicts are partitioned into separate groups and the guard can never "
        "compare them; the cross-act invariant is structurally unobservable"
    )


def drill_frontend_internal_error_finland_ingress() -> None:
    """PARSE.FRONTEND_INTERNAL_ERROR survives the Finland frontend ingress.

    Production lane: the Finland frontend ``normalize_and_compile_ops`` runs the
    real PEG / clause compile, and ``parse_johtolause_clause`` records a blocking
    PARSE.FRONTEND_INTERNAL_ERROR violation when the production surface resolver
    crashes. The fault is injected by making the production resolver raise; the
    guard, the parse-layer finding, and the frontend ingress finding-conservation
    are all production code.

    Previously this lane dropped the violation twice: ``normalize_and_compile_ops``
    never read ``parse_result.findings`` and the grafter sink projected only
    observation/obligation roles. Both layers now carry the violation, so the
    code reaches the frontend ``PhaseResult`` ledger with ``has_blocking`` set.

    The frontend-boundary correctness is also asserted by
    ``test_fi_decomposition.py::test_blocking_parse_violation_carries_through_frontend``;
    this drill is the guard-liveness surface assertion for the same lane.
    """
    import copy

    from lxml import etree

    import lawvm.finland.johtolause.surface_resolve as surface_resolve
    from lawvm.finland.frontend_compile import normalize_and_compile_ops
    from lawvm.finland.helpers import _fi_label_postprocessor

    from unittest.mock import patch as _patch

    def _statute_xml(date: str) -> bytes:
        return (
            "<akomaNtoso><act>"
            f'<meta><lifecycle><eventRef date="{date}"/></lifecycle></meta>'
            "<body><section><num>3 §</num>"
            "<subsection><num>1</num><content><p>Vanha teksti.</p></content></subsection>"
            "</section></body></act></akomaNtoso>"
        ).encode()

    ctx = StatuteContext.from_xml(_statute_xml("2000-01-01"), _fi_label_postprocessor)
    master = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    muutos_tree = etree.fromstring(_statute_xml("2010-01-01"))

    def raising_resolver(clause: surface_resolve.SurfaceClause) -> NoReturn:
        raise RuntimeError("synthetic internal resolver fault for guard-liveness drill")

    with _patch.object(surface_resolve, "resolve_surface_clause", raising_resolver):
        result = normalize_and_compile_ops(
            johto="muutetaan 3 §:n 1 momentti seuraavasti:",
            muutos_tree=muutos_tree,
            master=master,
            amendment_id="2010/100",
            source_title="Laki muuttamisesta",
            used_preamble_body_fallback=False,
            parent_id="2000/1",
        )

    hits = [
        f
        for f in result.findings()
        if f.role == "violation" and f.kind == "PARSE.FRONTEND_INTERNAL_ERROR"
    ]
    assert hits, (
        "PARSE.FRONTEND_INTERNAL_ERROR was dropped at the Finland frontend ingress; "
        "it must reach the frontend PhaseResult finding ledger"
    )
    assert hits[0].blocking is True
    assert result.has_blocking


def drill_strict_rejected_target_guessing_frontend_compile() -> None:
    """PARSE.STRICT_REJECTED_TARGET_GUESSING reaches the frontend ledger.

    Production lane: ``normalize_and_compile_ops`` with
    ``allows_target_guessing=False`` rejects parse_ops fallback candidates via
    ``_strict_rejected_op_findings``. The drill forces an empty typed parse and
    a non-empty fallback candidate so the registered PARSE barrier fires from
    the live compile path.
    """
    from unittest.mock import patch as _patch

    from lxml import etree

    import lawvm.finland.frontend_compile as frontend_compile_module

    amendment_tree = etree.fromstring(
        "<akomaNtoso><act><body><section><num>1 §</num></section>"
        "</body></act></akomaNtoso>".encode()
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
        )
    )
    fallback_op = AmendmentOp(
        op_id="fallback-op",
        op_type=OpType.REPLACE,
        target_section="1",
        target_unit_kind="section",
        source_statute="2099/2",
        source_issue_date=None,
    )
    strict = StrictProfile(
        name="strict_rejected_target_guessing_fire_drill",
        allows_target_guessing=False,
        allows_uncovered_body_recovery=False,
        allows_omission_expansion=False,
        allows_estimated_dates=False,
        allows_context_dependent_anchor_resolution=False,
        allows_fallback_whole_section_replace=False,
        allows_word_substitution=False,
    )
    with (
        _patch.object(
            frontend_compile_module,
            "extract_johtolause_legal_ops_from_parse_result",
            lambda _result, diagnostics_out=None: [],
        ),
        _patch.object(
            frontend_compile_module,
            "parse_ops_title_fallback",
            lambda _title: [fallback_op],
        ),
    ):
        result = normalize_and_compile_ops(
            "Puuttuu johtolause.",
            amendment_tree,
            master,
            "2099/2",
            "Strict target-guessing guard drill",
            False,
            parent_id="2000/1",
            strict_profile=strict,
        )
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "PARSE.STRICT_REJECTED_TARGET_GUESSING"
    ]
    assert hits, (
        "strict target-guessing refuse did not reach the frontend PhaseResult "
        "finding ledger as PARSE.STRICT_REJECTED_TARGET_GUESSING"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert result.has_blocking
    assert result.output == []


def drill_unowned_body_section_normalize_and_compile_ops() -> None:
    """PARSE.UNOWNED_BODY_SECTION reaches the frontend compile ledger.

    Production lane: ``normalize_and_compile_ops`` records body sections that
    survive after insert-fallback targeting when plain-number sections are not
    owned by accepted insert targets (witness:
    ``test_fi_compile.py::test_normalize_and_compile_ops_records_unowned_enacting_formula_body_sections``).
    """
    from unittest.mock import patch as _patch

    import lawvm.finland.frontend_compile as frontend_compile_module

    muutos_tree = etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <section><num>5 §</num><subsection><content><p>existing section body</p></content></subsection></section>
            <section><num>5 a §</num><subsection><content><p>new section body</p></content></subsection></section>
          </body>
        </act>
        """
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
        )
    )
    with (
        _patch.object(
            frontend_compile_module,
            "extract_johtolause_legal_ops_from_parse_result",
            lambda _result, diagnostics_out=None: [],
        ),
        _patch.object(
            frontend_compile_module,
            "_extract_root_replace_ops_from_body_fallback",
            lambda _johto, _tree: [],
        ),
        _patch.object(
            frontend_compile_module,
            "parse_ops_title_fallback",
            lambda _title: [],
        ),
    ):
        result = normalize_and_compile_ops(
            johto="Eduskunnan päätöksen mukaisesti",
            muutos_tree=muutos_tree,
            master=master,
            amendment_id="2020/3",
            source_title="Test title",
            used_preamble_body_fallback=False,
            parent_id="2019/1",
            strict_profile=None,
        )

    assert [_target_section(op) for op in result.output] == ["5a"]
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "PARSE.UNOWNED_BODY_SECTION"
    ]
    assert len(hits) == 1, (
        "plain-number insert fallback did not surface PARSE.UNOWNED_BODY_SECTION "
        "on the frontend PhaseResult finding ledger"
    )
    assert hits[0].detail["reason_code"] == "plain_number_not_owned_by_insert_fallback"
    assert hits[0].detail["num_text"] == "5 §"
    assert hits[0].detail["accepted_insert_targets"] == ("5a",)


def drill_dotted_subprovision_source_proof_blocked_frontend_compile() -> None:
    """Dotted sub-provision source proof reaches the frontend ledger.

    Production lane: ``normalize_and_compile_ops`` parses the real Finnish
    clause, invokes the source-IR proof resolver, and emits a blocking finding
    when the cited dotted descendant is absent.  The drill intentionally gives
    the resolver a section with no ``3.3.2`` chain; it must preserve that
    source-footing failure rather than manufacture a repeal operation.
    """
    from lxml import etree

    amendment_tree = etree.fromstring(
        "<akomaNtoso><act><body><section><num>1 §</num></section>"
        "</body></act></akomaNtoso>".encode()
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
        )
    )
    result = normalize_and_compile_ops(
        "kumotaan 1 §:n 3.3.2. kohta",
        amendment_tree,
        master,
        "2099/1",
        "Dotted source-proof guard drill",
        False,
        parent_id="2000/1",
    )
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "FI.DOTTED_SUBPROVISION_SOURCE_PROOF_BLOCKED"
    ]
    assert hits, (
        "dotted source-proof residual did not reach the frontend PhaseResult "
        "finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].detail["reason_code"] == "DOTTED_COORDINATE_CHILD_NOT_FOUND"
    assert result.has_blocking


def drill_operation_group_expiry_representative_unresolved_frontend_compile() -> None:
    """Equal maximal expiry keys reach the frontend ledger as a blocking obligation.

    Production lane: ``normalize_and_compile_ops`` coalesces duplicate
    operation-group expiry emissions only under a unique canonical
    representative; equal maximal compatibility keys must retain every
    emission and emit the blocking unresolved-representative obligation.
    One parsed operation cannot emit two equal expiry emissions, so the drill
    wraps the production emission builder to stamp a synthetic expiry and add
    one equal-value duplicate of each expiry emission; the coalescence owner,
    the typed residual, and the finding wiring stay production-real.
    """
    import copy
    import dataclasses

    from unittest.mock import patch as _patch

    import lawvm.finland.frontend_compile as frontend_compile_module
    from lawvm.finland.frontend_compile import TemporaryEventEmission
    from lawvm.finland.helpers import _fi_label_postprocessor

    def _statute_xml(date: str) -> bytes:
        return (
            "<akomaNtoso><act>"
            f'<meta><lifecycle><eventRef date="{date}"/></lifecycle></meta>'
            "<body><section><num>3 §</num>"
            "<subsection><num>1</num><content><p>Vanha teksti.</p></content></subsection>"
            "</section></body></act></akomaNtoso>"
        ).encode()

    ctx = StatuteContext.from_xml(_statute_xml("2000-01-01"), _fi_label_postprocessor)
    master = ReplayState(ir=copy.deepcopy(ctx.base_ir))
    muutos_tree = etree.fromstring(_statute_xml("2010-01-01"))

    real_events_for_op = frontend_compile_module._temporary_events_for_op

    def duplicating_events_for_op(
        op: AmendmentOp,
        amendment_id: str,
        *,
        target_statute: str = "",
    ) -> tuple[TemporaryEventEmission, ...]:
        if op.lo is not None and op.lo.source is not None and not op.lo.source.expires:
            op = dataclasses.replace(
                op,
                lo=dataclasses.replace(
                    op.lo,
                    source=dataclasses.replace(
                        op.lo.source,
                        expires="2015-12-31",
                    ),
                ),
            )
        emissions = real_events_for_op(
            op,
            amendment_id,
            target_statute=target_statute,
        )
        return (
            *emissions,
            *(
                dataclasses.replace(emission)
                for emission in emissions
                if emission.event.kind == "expire"
            ),
        )

    with _patch.object(
        frontend_compile_module,
        "_temporary_events_for_op",
        duplicating_events_for_op,
    ):
        result = normalize_and_compile_ops(
            johto="muutetaan väliaikaisesti 3 §:n 1 momentti seuraavasti:",
            muutos_tree=muutos_tree,
            master=master,
            amendment_id="2010/100",
            source_title="Laki väliaikaisesta muuttamisesta",
            used_preamble_body_fallback=False,
            parent_id="2000/1",
        )

    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "TEMPORAL.OPERATION_GROUP_EXPIRY_REPRESENTATIVE_UNRESOLVED"
    ]
    assert hits, (
        "equal maximal expiry representative keys did not reach the frontend "
        "PhaseResult finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].detail["reason_code"] == "equal_maximal_compatibility_keys"
    assert hits[0].detail["retained_event_count"] == 2
    assert result.has_blocking


def drill_temporary_scope_unresolved_frontend_compile() -> None:
    """An unread temporariness mention reaches the frontend ledger as a blocking obligation.

    Production lane: ``normalize_and_compile_ops`` reads the temporary scope
    from the johtolause. Here ``väliaikaisesti`` sits in a back-reference, so
    no target is read and the adverb does not modify the verb. The operations
    must stay untagged and the residual must block strict mode, instead of the
    whole amendment being treated as temporary.
    """
    from lxml import etree

    from lawvm.finland.ops import temporary_signal_for_op

    johto = (
        "muutetaan testilain (1/2000) 5 §, sellaisena kuin se on väliaikaisesti "
        "muutettuna laissa 2/2000, seuraavasti:"
    )
    amendment_tree = etree.fromstring(
        (
            '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act>'
            f'<preamble><formula name="enactingClause"><p>{johto}</p></formula></preamble>'
            '<body><section eId="sec_5"><num>5 §</num><subsection><content>'
            "<p>Uusi teksti.</p></content></subsection></section></body></act></akomaNtoso>"
        ).encode()
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
        )
    )
    result = normalize_and_compile_ops(
        johto,
        amendment_tree,
        master,
        "2001/9",
        "Temporary scope guard drill",
        False,
        parent_id="2000/1",
    )
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "TIME.TEMPORARY_SCOPE_UNRESOLVED"
    ]
    assert len(hits) == 1, "unread temporariness did not reach the frontend finding ledger"
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert "väliaikaisesti muutettuna" in str(hits[0].detail["johto_excerpt"])
    assert result.has_blocking
    assert result.output
    assert not any(temporary_signal_for_op(op) for op in result.output)
    assert "TIME.TEMPORARY_SCOPE_UNRESOLVED" in _verdict_barrier_codes_from_findings(
        findings=list(result.findings())
    )


def drill_provision_scoped_expiry_unlowered() -> None:
    """A provision's validity ends without expiring its whole amendment."""
    johto = "Lain 5 § on voimassa 31 päivään joulukuuta 2025."
    result = _compile_scoped_expiry(johto, source_ref="2026/2", strict=True)
    [residual] = [
        finding for finding in result.findings()
        if finding.kind == "PARSE.PROVISION_SCOPED_EXPIRY_UNLOWERED"
    ]
    assert residual.role == "obligation" and residual.blocking
    assert residual.detail["reason_code"] == "provision_scoped_expiry_not_law_wide"
    assert residual.detail["raw_text"] == johto
    assert result.has_blocking
    assert result.temporal_events == ()


def drill_scoped_commencement_refused() -> None:
    """A commencement that depends on a decree stays out of strict replay."""
    ctx, result, operations = _process_archived_amendment("1994/719", "2001/124", strict=True)
    [refusal] = [
        finding for finding in result.findings() if finding.kind == "TIME.SCOPED_COMMENCEMENT_REFUSED"
    ]
    assert refusal.role == "obligation" and refusal.blocking
    assert "13 b §:n 1 ja 2 momentti" in refusal.detail["clause_text"]
    assert "asetuksella säädettävänä ajankohtana" in refusal.detail["clause_text"]
    assert result.has_blocking
    assert operations == []
    assert result.temporal_events == ()
    assert result.output.ir == ctx.base_ir


def drill_commencement_provision_saving_exception_unparsed_replay() -> None:
    """A withheld VTS repeal reaches the replay ledger and the strict verdict.

    Production lane: ``execute_replay_plan`` runs the real future-repeal
    pre-scan over the amendment source. The voimaantulosäännös repeals 5–10 §
    with a ``lukuun ottamatta`` exception after a ``sellaisena kuin`` cut,
    which no production parses. The repeal must be withheld and the residual
    must block strict mode.
    """
    from lawvm.finland.future_repeal_prescan import _pre_scan_repeal_targets
    from lawvm.finland.vts import extract_vts_repeals_fallback

    amendment_xml = (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act>'
        '<body><section eId="sec_2"><num>2 §</num><subsection><content><p>'
        "Tällä lailla kumotaan testilain (925/1979) 5–10 §, sellaisina kuin ne ovat "
        "laissa (456/2005), lukuun ottamatta 7 §:ää.</p></content></subsection>"
        "</section></body></act></akomaNtoso>"
    ).encode()
    assert extract_vts_repeals_fallback("säädetään:", amendment_xml, "1979/925", "", None) == []

    plan = ReplayPlan(
        parent_id="1979/925",
        replay_mode="legal_pit",
        replay_profile=_drill_replay_plan().replay_profile,
        ctx=StatuteContext(
            id="1979/925",
            title="Testilaki",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[{
            "statute_id": "2006/1",
            "effective_date": "2006-01-01",
            "source_parent_id": "1979/925",
            "edge_kind": "oracle_amendedBy",
        }],
        amendment_ids=["2006/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []
    execute_replay_plan(
        plan,
        corpus=cast(Any, SimpleNamespace(read_source=lambda sid: amendment_xml if sid == "2006/1" else None)),
        process_muutoslaki=lambda request, sinks: PhaseResult(output=request.state),
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=_pre_scan_repeal_targets,
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )
    hits = [
        finding
        for finding in findings
        if finding.kind == "FI.COMMENCEMENT_PROVISION_SAVING_EXCEPTION_UNPARSED"
    ]
    assert len(hits) == 1, "withheld VTS repeal did not reach the replay finding ledger"
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].detail["reason_code"] == "saving_exception_unparsed"
    assert "lukuun ottamatta 7 §:ää" in str(hits[0].detail["source_excerpt"])
    assert "FI.COMMENCEMENT_PROVISION_SAVING_EXCEPTION_UNPARSED" in (
        _verdict_barrier_codes_from_findings(findings=findings)
    )


def drill_coverage_claim_unmatched_totality_audit() -> None:
    """Unmatched coverage references reach the core audit surface.

    Production lane: ``assert_coverage_totality`` retains the accepted claim
    but emits ``COVERAGE.CLAIM_UNMATCHED`` when its reference resolves in
    neither the source nor target-unit universe.  This is the claim-reference
    arm of the coverage-totality algebra; the drill proves that the new
    blocking registry code is reachable from the audit producer.
    """
    from lawvm.core.coverage import CoverageClaim
    from lawvm.core.coverage_totality import assert_coverage_totality

    claim = CoverageClaim(
        claim_kind="explicit",
        target=LegalAddress(path=(("section", "999"),)),
        covered_unit_ids=frozenset({"section_999"}),
    )
    observations, report = assert_coverage_totality(
        [],
        [],
        [],
        [claim],
        source_statute="guard-liveness/coverage",
    )
    hits = [
        observation
        for observation in observations
        if observation.kind == "COVERAGE.CLAIM_UNMATCHED"
    ]
    assert hits, "unmatched coverage claim did not reach the audit observation surface"
    assert hits[0].source_statute == "guard-liveness/coverage"
    assert hits[0].detail["covered_unit_id"] == "section_999"
    assert report.claims == (claim,)


def drill_coverage_unit_unclassified_totality_audit() -> None:
    """Unclassified source units reach the core coverage-totality audit surface.

    Production lane: ``assert_coverage_totality`` emits
    ``COVERAGE.UNIT_UNCLASSIFIED`` when a source unit is neither covered by a
    claim nor classified by the gap classifier.  The default classifier always
    places units, so the drill injects a strict refuse-all classifier — the
    same shape as the synthetic unit tests — and asserts the observation
    reaches the audit consumer surface.
    """
    from typing import Optional

    from lawvm.core.coverage import CoverageDisposition, CoverageUnit
    from lawvm.core.coverage_totality import assert_coverage_totality

    unit = CoverageUnit(
        unit_id="section_9",
        kind="section",
        observed_label="9",
        parent_label=None,
        payload_ref=None,
        tags=frozenset({"weird"}),
    )

    def _reject_none(_unit: CoverageUnit) -> Optional[CoverageDisposition]:
        return None

    observations, report = assert_coverage_totality(
        [unit],
        [],
        [],
        [],
        classify=_reject_none,
        source_statute="guard-liveness/coverage-unclassified",
    )
    hits = [
        observation
        for observation in observations
        if observation.kind == "COVERAGE.UNIT_UNCLASSIFIED"
    ]
    assert hits, "unclassified source unit did not reach the audit observation surface"
    assert hits[0].source_statute == "guard-liveness/coverage-unclassified"
    assert hits[0].detail["unit_id"] == "section_9"
    assert hits[0].detail["reason"] == "source_unit_neither_covered_nor_classified"
    assert len(report.gaps) == 1
    assert report.gaps[0].disposition == "ambiguous_uncovered"
    assert report.gaps[0].unit is unit


def drill_provenance_source_anchor_missing_totality_audit() -> None:
    """Provenance-orphaned ops reach the core provenance-totality audit surface.

    Production lane: ``assert_op_provenance_totality`` emits
    ``PROVENANCE.SOURCE_ANCHOR_MISSING`` when a ``LegalOperation`` carries no
    typed provenance footing (no source object and no per-op raw_text).  The
    drill drives that audit with a synthetic orphan and asserts the
    observation reaches the audit consumer surface.
    """
    from lawvm.core.provenance_totality_audit import assert_op_provenance_totality

    op = LegalOperation(
        op_id="guard-orphan",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=None,
        raw_text="",
    )
    observations = assert_op_provenance_totality(
        [op],
        source_statute="guard-liveness/provenance",
    )
    hits = [
        observation
        for observation in observations
        if observation.kind == "PROVENANCE.SOURCE_ANCHOR_MISSING"
    ]
    assert hits, "provenance-orphaned op did not reach the audit observation surface"
    assert hits[0].source_statute == "guard-liveness/provenance"
    assert hits[0].detail["op_id"] == "guard-orphan"
    assert hits[0].detail["has_source"] is False
    assert hits[0].detail["provenance_present"] == {
        "op_raw_text": False,
        "source_anchor": False,
        "source_raw_text": False,
        "source_statute_id": False,
    }


def drill_lineage_cycle_replay_products_build() -> None:
    """LINEAGE.CYCLE fires loud from the production migration-ledger build (LS-11).

    Production lane: ``ReplayProducts.__post_init__`` is the central seal for the
    finished migration ledger — every replay product passes through it, and it
    already type-checks and effect-graph-validates ``migration_events`` before the
    bundle is published. The drill builds a real ``ReplayProducts`` with a
    synthetic 2-node migration cycle (section 1 → section 2 → section 1) and
    asserts the production ``assert_acyclic`` guard raises ``LineageCycleError``
    carrying the ``LINEAGE.CYCLE`` code. Without the guard the address resolvers
    silently truncate the walk at their ``visited`` set, so the non-terminating
    lineage would otherwise reach materialization as repeated-PIT hash drift.
    """
    from lawvm.core.ir import LegalAddress
    from lawvm.core.provenance import MigrationEvent
    from lawvm.core.timeline_lineage import LineageCycleError
    from lawvm.finland.replay_products import ReplayProducts
    from lawvm.finland.statute import ReplayState

    def _section(label: str) -> LegalAddress:
        return LegalAddress(path=(("section", label),))

    def _renumber(from_label: str, to_label: str) -> MigrationEvent:
        # A missing instant may coincide with the opposite edge. A known
        # same-date swap is one wave and is not this cycle.
        return MigrationEvent(
            event_id=f"mig:2024/1:{from_label}->{to_label}",
            kind="renumber",
            from_address=_section(from_label),
            to_address=_section(to_label),
            effective="",
            source_statute="2024/1",
        )

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    cyclic_events = (_renumber("1", "2"), _renumber("2", "1"))

    with pytest.raises(LineageCycleError, match="LINEAGE.CYCLE") as excinfo:
        ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=None,
            migration_events=cyclic_events,
        )

    # The raise is self-evidencing: it carries the address cycle witness.
    assert excinfo.value.cycle, "LineageCycleError must carry the cycle witness"
    assert excinfo.value.cycle[0] == excinfo.value.cycle[-1]

    # A DAG ledger over the same addresses builds without raising (no false fire).
    ReplayProducts(
        replay_fold_state=state,
        materialized_state=state,
        timelines=None,
        migration_events=(_renumber("1", "2"),),
    )


def drill_lineage_branch_ambiguity_path_hint() -> None:
    """LINEAGE.BRANCH_AMBIGUITY reaches the production apply finding sink.

    Production lane: ``refresh_group_path_hint`` is called by the typed apply
    fold after target resolution. A migration ledger with two successors for
    one source must retain the exact branch witness and return only the
    already-explicit raw path; it must never choose a successor by iteration
    order. The finding is then projected through the real strict verdict
    barrier so the drill proves consumer-visible blocking behavior as well as
    producer reachability.
    """
    from lawvm.finland.apply_group_replay import (
        RefreshGroupPathHintRequest,
        refresh_group_path_hint,
    )
    from lawvm.finland.migration_ledger import MigrationLedger

    state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="7", text="live"),),
        )
    )
    source = LegalAddress(path=(("section", "7"),))
    ledger = MigrationLedger()
    ledger.record_renumber(
        source,
        LegalAddress(path=(("section", "9"),)),
        effective="2020-01-01",
        source_statute="guard-liveness/lineage",
    )
    ledger.record_renumber(
        source,
        LegalAddress(path=(("section", "268"),)),
        effective="2020-01-01",
        source_statute="guard-liveness/lineage",
    )
    findings: list[Finding] = []
    hint = refresh_group_path_hint(
        RefreshGroupPathHintRequest(
            state=state,
            target_unit_kind="section",
            target_norm="7",
            target_chapter=None,
            target_part=None,
            path_hint=None,
            rop=None,
            migration_ledger=ledger,
            findings_out=findings,
        )
    )

    assert hint == (("section", "7"),)
    hits = [finding for finding in findings if finding.kind == "LINEAGE.BRANCH_AMBIGUITY"]
    assert len(hits) == 1
    assert hits[0].blocking is True
    assert hits[0].detail["diagnostic_id"] == "LINEAGE.BRANCH_AMBIGUITY"
    assert "section:9" in hits[0].detail["error"]
    assert "section:268" in hits[0].detail["error"]
    assert "LINEAGE.BRANCH_AMBIGUITY" in _verdict_barrier_codes_from_findings(findings=hits)


# ---------------------------------------------------------------------------
# SURF-04 / SURF-05 surface-totality observation drills
# ---------------------------------------------------------------------------


def drill_commencement_op_without_temporal_authorization_apply_lane() -> None:
    """COMMENCEMENT.OP_WITHOUT_TEMPORAL_AUTHORIZATION fires from the production
    compile-timelines lane (D7 / LS-23).

    Production lane: ``compile_timelines_ex`` selects executable ops + temporal
    events, then invokes the D7 audit ``assert_effect_totality`` (vendored from
    ``core.commencement_totality_audit``) which emits one Observation per op
    that is neither commenced (matching ``commence``/``revive`` TemporalEvent
    via ``group_id`` + scope) nor carries an explicit pending/unresolved/
    manual-frontier classification. The wire in ``compile_timelines`` then
    routes each Observation to a TimelineIssue on the issue_sink with
    ``kind="commencement_op_without_temporal_authorization"``. Without the
    audit an op with no temporal authority would silently receive a guessed
    effective date — the §0 forbidden over-repeal direction by way of an
    unowned temporal op.
    """
    from lawvm.core.commencement_totality_audit import (
        COMMENCEMENT_OP_WITHOUT_TEMPORAL_AUTHORIZATION,
    )
    from lawvm.core.ir import IRNode, IRNodeKind, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.timeline import compile_timelines_ex

    body = IRNode(kind=IRNodeKind.SECTION, label="1")
    base = IRStatute(statute_id="ukpga/2020/1", title="d7-drill", body=body)
    # A REPLACE op with no matching commencement TemporalEvent and no pending
    # tag — the known-violating input that must surface as a TimelineIssue.
    op = LegalOperation(
        op_id="d7-drill-op",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(statute_id="ukpga/2020/1", effective="2024-01-01"),
        group_id="d7-drill-no-event",
    )
    result = compile_timelines_ex(base, [op])
    d7_issues = [
        issue
        for issue in result.issues
        if issue.kind == "commencement_op_without_temporal_authorization"
    ]
    assert len(d7_issues) == 1, (
        "D7 audit must fire through the production compile_timelines lane for "
        f"an op with no commencement event and no pending classification; got "
        f"{len(d7_issues)} matching issues out of {len(result.issues)}"
    )
    issue = d7_issues[0]
    assert "d7-drill-op" in issue.message
    assert "d7-drill-no-event" in issue.message
    assert issue.source_statute == "ukpga/2020/1"
    # Sanity: the registered FindingSpec code matches the audit module constant
    # so thending-registry anti-drift check at test_finding_registry.py stays
    # consistent with this drill's targeted code.
    assert COMMENCEMENT_OP_WITHOUT_TEMPORAL_AUTHORIZATION == (
        "COMMENCEMENT.OP_WITHOUT_TEMPORAL_AUTHORIZATION"
    )


def drill_overlay_unauthorized_promotion_apply_lane() -> None:
    """OVERLAY.UNAUTHORIZED_PROMOTION fires from the production compile-timelines
    lane (D8).

    Production lane: ``compile_timelines_ex`` is the public compile-timelines
    entrypoint that surfaces the D8 audit's TimelineIssues via
    ``iter_overlay_default_effect_execution_authorization_false_violations`` (vendored from
    ``core.overlay_default_effect_execution_authorization_false_audit``). The wire in
    ``compile_timelines`` routes each Observation to a TimelineIssue on the
    ``issue_sink`` with ``kind="overlay_unauthorized_promotion"``. The drill
    drives a known-violating input (an overlay-tagged IRNode carrying
    ``effect_execution_authorization=True`` WITHOUT a matching ExecutionAuthorization
    promotion) through the production lane; without the audit the overlay
    plane would silently mutate legal state — the §2.10 deterministic-firewall
    breach surface (a §0 silent-state mutation by an unowned overlay lane).
    """
    from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
    from lawvm.core.ir import IRNode, IRNodeKind, IRStatute
    from lawvm.core.overlay_default_effect_execution_authorization_false_audit import (
        OVERLAY_UNAUTHORIZED_PROMOTION_FINDING_CODE,
    )
    from lawvm.core.timeline import compile_timelines_ex

    overlay_node = IRNode(
        kind=IRNodeKind.SECTION,
        label="d8-drill-target",
        attrs={
            "overlay_kind": "test_overlay",
            "effect_execution_authorization": True,
            "source_unit": "d8-drill-overlay",
        },
    )
    base = IRStatute(
        statute_id="ukpga/2020/1-d8-drill",
        title="d8 overlay-default fire-drill",
        body=overlay_node,
    )
    # An overlay-tagged node claiming replay authority, with an empty
    # authorizations tuple — the known-violating input that must surface as a
    # TimelineIssue (the §2.10 deterministic firewall breach).
    result = compile_timelines_ex(base, [], authorizations=())
    d8_issues = [
        issue
        for issue in result.issues
        if issue.kind == "overlay_unauthorized_promotion"
    ]
    assert len(d8_issues) == 1, (
        "D8 audit must fire through the production compile_timelines lane for "
        "an overlay-tagged node carrying effect_execution_authorization=True without a "
        f"matching ExecutionAuthorization promotion; got {len(d8_issues)} "
        f"matching issues out of {len(result.issues)}"
    )
    issue = d8_issues[0]
    assert "d8-drill-target" in issue.message
    assert "effect_execution_authorization=True" in issue.message
    assert issue.source_statute == "ukpga/2020/1-d8-drill"
    # The overlay-suppressed branch: attaching a matching ExecutionAuthorization
    # promotion suppresses the issue so legitimate promotion traffic stays quiet
    # (the §2.10 promotion ladder pays for replay authority). Subject-id mirrors
    # `_overlay_subject_id`: statute_id|source_unit|overlay_kind|node_kind|node_label.
    promoted_subject = (
        "ukpga/2020/1-d8-drill|d8-drill-overlay|test_overlay|section|d8-drill-target"
    )
    promotion = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="promoted",
        authorization_rule_id=promoted_subject,
        owner_phase="d8_fire_drill",
        strict_disposition="block",
        safe_default="skip_replay_until_promotion_explicit",
        detail={"subject_id": promoted_subject},
    )
    quiet_result = compile_timelines_ex(
        base, [], authorizations=(promotion,)
    )
    quiet_d8 = [
        issue
        for issue in quiet_result.issues
        if issue.kind == "overlay_unauthorized_promotion"
    ]
    assert not quiet_d8, (
        "D8 audit MUST NOT fire when a matching ExecutionAuthorization "
        f"promotion is attached; got: {quiet_d8}"
    )
    # Sanity: the registered FindingSpec code matches the audit module constant.
    assert OVERLAY_UNAUTHORIZED_PROMOTION_FINDING_CODE == (
        "OVERLAY.UNAUTHORIZED_PROMOTION"
    )


def drill_compare_eid_double_classified_apply_lane() -> None:
    """COMPARE.EID_DOUBLE_CLASSIFIED fires from the production broad-baseline
    summarize_results lane (D10).

    Production lane: ``summarize_results`` aggregates per-statute
    ``compare_adjudication_rows`` (surfaced on each scored result row at
    ``score_one`` after the per-EID triple-classification sets
    ``manual_frontier_records`` + ``oracle_only_eids`` + ``replay_only_eids``
    are built). The audit ``assert_classification_exclusive`` runs over the
    aggregated set; a known-violating input where one EID appears in >=2 of
    {deterministic_gap, manual_compilation_frontier, oracle_suspect} for the
    same statute MUST surface on the summary dict
    (``compare_eid_double_classified_count`` +
    ``compare_eid_double_classified_observations``). Without the wire a
    double-classified EID would silently count twice in
    ``agreement_residual_family_counts`` — the §0 disjoint-partition contract
    break would be invisible.
    """
    import scripts.uk_broad_baseline as uk_broad_baseline

    statute_id = "ukpga/2020/1-d10-drill"
    # A known-violating cross-statute EID: ``section-5`` lands in BOTH
    # ``deterministic_gap`` (replay_extra_eid) and
    # ``manual_compilation_frontier`` (manual_frontier rule_id).
    double_class_rows = (
        uk_broad_baseline.AdjudicationRow(
            statute_id=statute_id,
            eid="section-5",
            classification="deterministic_gap",
            source_rule_id="uk_compare_deterministic_gap_replay_extra_eid",
            witness="EID produced by replay but absent from oracle comparison set",
        ),
        uk_broad_baseline.AdjudicationRow(
            statute_id=statute_id,
            eid="section-5",
            classification="manual_compilation_frontier",
            source_rule_id="uk_manual_frontier_missing_payload_source_insufficient",
            witness="manual-frontier rule id cited",
        ),
        # Plus a single-class EID that MUST NOT fire (the negative witness).
        uk_broad_baseline.AdjudicationRow(
            statute_id=statute_id,
            eid="section-6",
            classification="oracle_suspect",
            source_rule_id="uk_compare_oracle_suspect_extra_eid",
            witness="EID present in oracle alone",
        ),
    )
    summary = uk_broad_baseline.summarize_results(
        [
            {
                "statute_id": statute_id,
                "score_status": "scored",
                "compare_adjudication_rows": double_class_rows,
                "effect_diagnostics": (),
                "deterministic_frontend_candidates": (),
            }
        ]
    )
    assert summary["compare_eid_double_classified_count"] == 1, (
        "the D10 audit MUST fire through summarize_results for an EID in >=2 "
        "of the three disjoint-partition classes; got "
        f"{summary['compare_eid_double_classified_count']} conflicts"
    )
    observations = summary["compare_eid_double_classified_observations"]
    assert len(observations) == 1
    obs = observations[0]
    assert obs["statute_id"] == statute_id
    assert obs["eid"] == "section-5"
    assert set(obs["classes"]) == {
        "deterministic_gap",
        "manual_compilation_frontier",
    }
    assert set(obs["sources"]) == {
        "uk_compare_deterministic_gap_replay_extra_eid",
        "uk_manual_frontier_missing_payload_source_insufficient",
    }
    assert "§0 disjoint-partition contract break" in obs["reason"]


def drill_replay_nondeterminism_replay_twice_gate() -> None:
    """REPLAY.NONDETERMINISM fires from the production replay-twice corpus gate (F).

    Production lane: the F audit ``core.replay_determinism_audit.
    assert_replay_deterministic`` is the universal "materialize the same
    ``(base, ops, pit)`` twice and prove byte-identity" guard; its natural
    production call-site is the LS-30 replay-twice gate, which runs the REAL
    Finland replay (``pinned_replay`` -> ``replay_xml`` -> materialize over a
    frozen corpus triple) and projects it onto ``compute_fingerprint``. The drill
    feeds that production fingerprint thunk into the audit as ``materialize_fn``
    and drives the audit into its firing state by monkeypatching the replay
    serialization spine to leak a run-to-run-varying value (a stand-in for a
    clock / set-order / unseeded-random leak). The deciding guard — not a
    hand-built Observation — must EMIT one ``REPLAY.NONDETERMINISM`` finding.

    Without the wire a nondeterministic replay would silently produce a different
    certificate root run-to-run — the §0/§2.10 determinism contract every
    certificate root assumes, broken invisibly. (The clean-corpus arm lives in
    ``tests/test_replay_determinism.py``; this drill proves the guard fires.)
    """
    from unittest import mock

    from lawvm.core.replay_determinism_audit import (
        REPLAY_NONDETERMINISM,
        assert_replay_deterministic,
    )
    from lawvm.finland import statute as statute_module
    from tests.test_replay_determinism import (
        SAMPLE_STATUTES,
        require_materialized_fingerprint,
        compute_fingerprint,
    )

    statute_id = SAMPLE_STATUTES[0]
    # This drill perturbs the materialized-text spine; it needs a tree.
    require_materialized_fingerprint(statute_id)

    # Baseline: the production replay (pinned_replay-backed compute_fingerprint)
    # is deterministic, so the audit is silent — the finding below is the leak.
    clean = assert_replay_deterministic(
        lambda: compute_fingerprint(statute_id).as_json(),
        (statute_id,),
        source_statute=statute_id,
    )
    assert clean == (), (
        "baseline production replay is not deterministic; cannot attribute the "
        f"drill finding to the injected leak: {[f.detail for f in clean]}"
    )

    # Inject a run-to-run-varying value onto the real replay/serialization spine.
    counter = {"n": 0}
    original_serialize = statute_module.ReplayResult.serialize_text

    def _nondeterministic_serialize(self: Any) -> str:
        counter["n"] += 1
        return original_serialize(self) + f"\n<<guard-liveness-perturb:{counter['n']}>>"

    with mock.patch.object(
        statute_module.ReplayResult, "serialize_text", _nondeterministic_serialize
    ):
        findings = assert_replay_deterministic(
            lambda: compute_fingerprint(statute_id).as_json(),
            (statute_id,),
            source_statute=statute_id,
        )

    assert len(findings) == 1, (
        "the F replay-determinism audit must emit exactly one finding when the "
        f"production replay spine leaks a run-to-run-varying value; got {len(findings)}"
    )
    finding = findings[0]
    assert finding.kind == REPLAY_NONDETERMINISM
    assert finding.source_statute == statute_id
    assert finding.detail["content_hash_diverged"] is True
    assert finding.detail["content_hash_a"] != finding.detail["content_hash_b"]

    # Determinism is restored after the patch context exits (perturbation scoped).
    restored = assert_replay_deterministic(
        lambda: compute_fingerprint(statute_id).as_json(),
        (statute_id,),
        source_statute=statute_id,
    )
    assert restored == (), "determinism not restored after the scoped perturbation"


def drill_projection_rederivation_drift_seam_projection_producer() -> None:
    """PROJECTION.REDERIVATION_DRIFT fires from the production seam-projection producer (D9).

    Production lane: the D9 audit ``core.projection_rederivation_audit.
    assert_projection_rows_rederivable`` asserts every committed projection row's
    committed ``projection_hash`` recomputes from its own committed
    ``projection_payload`` under the dossier's pinned §3.4 hash view. The seam
    projection family is produced by ``tools.provision_state.
    build_provision_state_response`` (the per-row payload producer the certificate
    dossier writer ``build_certificate_bundle`` calls) hashed with
    ``projection_payload_hash`` — the exact wrapper-row shape the audit consumes.

    The drill drives that REAL producer: it compiles a small timeline, builds a
    genuine seam ``projection_payload`` via ``build_provision_state_response``,
    hashes it with the production ``projection_payload_hash``, and assembles the
    committed wrapper row exactly as ``build_certificate_bundle`` does. A faithful
    row re-derives (no finding); a hand-edited payload (committed hash left
    intact) is the firing state — the deciding guard must EMIT one
    ``PROJECTION.REDERIVATION_DRIFT`` finding. (The corpus-bundle arm lives in
    ``tests/test_projection_rederivation_firedrill.py``.)
    """
    import copy

    from lawvm.core.ir import IRNode, IRNodeKind, IRStatute
    from lawvm.core.projection_rederivation_audit import (
        PROJECTION_REDERIVATION_DRIFT,
        assert_projection_rows_rederivable,
    )
    from lawvm.core.timeline import compile_timelines
    from lawvm.tools.certificate_bundle import (
        SEAM_HASH_EXCLUDED_MEMBERS,
        SEAM_SCHEMA,
        projection_payload_hash,
    )
    from lawvm.tools.provision_state import build_provision_state_response

    statute_id = "482/2024"
    # A small real base statute -> one provision timeline -> one seam payload.
    base = IRStatute(
        statute_id=statute_id,
        title="D9 seam-projection fire-drill",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text="First section."),),
                ),
            ),
        ),
    )
    timelines = compile_timelines(base, [], base_date="2024-01-01")
    provision = "section:1"
    payload = build_provision_state_response(
        timelines=timelines,
        statute_id=statute_id,
        jurisdiction="fi",
        provision=provision,
        as_of="2024-01-01",
        query_type="governing",
        title=base.title,
    )
    # §3.4: only the payload's hash view is hashed (run-provenance excluded). This
    # is the production projection_hash the dossier writer commits per row.
    projection_hash = projection_payload_hash(payload, SEAM_HASH_EXCLUDED_MEMBERS)
    # The committed wrapper row, exactly as build_certificate_bundle assembles it.
    wrapper_row: dict[str, Any] = {
        "projection_payload": payload,
        "certification_status": "selected_only",
        "universe": {"address": provision, "interval": ["2024-01-01", None]},
        "certificate": {
            "projection_kind": "lawvm.provision_state",
            "projection_schema": SEAM_SCHEMA,
            "projection_hash": projection_hash,
        },
    }

    # A faithful committed row re-derives cleanly -> the audit is silent.
    clean = assert_projection_rows_rederivable(
        [wrapper_row],
        hash_excluded_members=SEAM_HASH_EXCLUDED_MEMBERS,
        source_statute=statute_id,
    )
    assert clean == (), (
        "PROJECTION.REDERIVATION_DRIFT fired over a faithfully produced seam row: "
        f"{[f.detail for f in clean]}"
    )

    # Hand-edit the committed payload but keep its committed hash — the row's
    # lineage is now opaque (stale / externally-edited). The deciding guard fires.
    tampered = copy.deepcopy(wrapper_row)
    tampered_payload = tampered["projection_payload"]
    assert isinstance(tampered_payload, dict)
    tampered_payload["provision_status"] = "HAND-EDITED-AFTER-COMMIT"
    findings = assert_projection_rows_rederivable(
        [tampered],
        hash_excluded_members=SEAM_HASH_EXCLUDED_MEMBERS,
        source_statute=statute_id,
    )
    assert len(findings) == 1, (
        "the D9 re-derivation audit must emit exactly one finding for a "
        f"hand-edited committed row; got {len(findings)}"
    )
    finding = findings[0]
    assert finding.kind == PROJECTION_REDERIVATION_DRIFT
    assert finding.source_statute == statute_id
    assert finding.detail["expected_hash"] != finding.detail["actual_hash"]
    assert finding.detail["expected_hash"] == projection_hash
    assert tuple(finding.detail["hash_excluded_members"]) == tuple(
        SEAM_HASH_EXCLUDED_MEMBERS
    )


def drill_definition_duplicate_definition_surface_totality() -> None:
    """Drive the production SURF-04 sweep into a DUPLICATE_DEFINITION firing.

    Exercises the real ``sweep_definition_totality_from_bindings`` over two
    bindings of the same (term, scope); the finding must reach the sweep's typed
    output. The drill exercises the production sweep, not a hand-built Finding.
    """
    from lawvm.core.reference_mention import SourceSpan
    from lawvm.finland.references.defined_terms import (
        BINDING_TARKOITETAAN,
        DefinedTermBinding,
    )
    from lawvm.finland.references.surface_totality import (
        DEFINITION_DUPLICATE_DEFINITION,
        sweep_definition_totality_from_bindings,
    )

    def _b(off: int) -> DefinedTermBinding:
        return DefinedTermBinding(
            term="sivutuote",
            target_ref=None,
            expansion="x",
            scope="statute",
            source_span=SourceSpan(source_file="drill", byte_offset=off, byte_len=8),
            binding_kind=BINDING_TARKOITETAAN,
        )

    findings = sweep_definition_totality_from_bindings(
        [_b(10), _b(99)], [], statute_id="drill/1"
    )
    assert any(f.code == DEFINITION_DUPLICATE_DEFINITION for f in findings), (
        "DUPLICATE_DEFINITION sweep did not fire on a duplicate (term, scope) binding"
    )


def drill_definition_orphan_reference_surface_totality() -> None:
    """Drive the production SURF-04 sweep into an ORPHAN_DEFINITION_REFERENCE firing."""
    from lawvm.core.reference_mention import SourceSpan
    from lawvm.finland.references.surface_totality import (
        DEFINITION_ORPHAN_DEFINITION_REFERENCE,
        sweep_definition_totality_from_bindings,
    )
    from lawvm.finland.references.term_use import (
        RULE_BEFORE_BINDING,
        STATUS_OPEN,
        TermUse,
    )

    open_use = TermUse(
        term_surface="sivutuotteisiin",
        lemma="sivutuote",
        binding=None,
        source_span=SourceSpan(source_file="drill", byte_offset=5, byte_len=15),
        use_status=STATUS_OPEN,
        rule_id=RULE_BEFORE_BINDING,
    )
    findings = sweep_definition_totality_from_bindings(
        [], [open_use], statute_id="drill/2"
    )
    assert any(
        f.code == DEFINITION_ORPHAN_DEFINITION_REFERENCE for f in findings
    ), "ORPHAN_DEFINITION_REFERENCE sweep did not fire on an open (unresolvable) use"


def drill_reference_unclassified_reference_surface_totality() -> None:
    """Drive the production SURF-05 sweep into an UNCLASSIFIED_REFERENCE firing."""
    from lawvm.core.reference_mention import (
        CiteConfidence,
        CiteKind,
        ProvisionRef,
        ReferenceMention,
        SourceSpan,
    )
    from lawvm.finland.references.ref_mention_extractor import ExtractionResult
    from lawvm.finland.references.surface_totality import (
        REFERENCE_UNCLASSIFIED_REFERENCE,
        sweep_citation_totality,
    )

    mention = ReferenceMention(
        source_provision_ref=ProvisionRef(statute_id="1/2020", section_label="3"),
        target_provision_ref=ProvisionRef(statute_id="2/2020", section_label="5"),
        cite_kind=CiteKind.CROSS_STATUTE,
        cite_confidence=CiteConfidence.EXACT,
        phrase_lemma="ref_element",
        source_span=SourceSpan(source_file="1/2020", byte_offset=7, byte_len=4),
        valid_at_interval=(None, None),
        edge_subtype="CITES",
    )
    # Simulate a silently-widened classification set (out-of-closed-set value).
    object.__setattr__(
        mention, "cite_confidence", SimpleNamespace(value="FORGED_STATE")
    )
    findings = sweep_citation_totality(
        ExtractionResult(mentions=[mention]), statute_id="1/2020"
    )
    assert any(f.code == REFERENCE_UNCLASSIFIED_REFERENCE for f in findings), (
        "UNCLASSIFIED_REFERENCE sweep did not fire on an out-of-closed-set confidence"
    )


# ---------------------------------------------------------------------------
# SURF-01 / SURF-02 / SURF-07 surface-totality observation drills
# ---------------------------------------------------------------------------


def _drill_token_partition_cert(*, total: int, owned: int):
    """A real TokenPartitionCoverage whose buckets sum to ``owned`` (≤ total).

    Built via the PRODUCTION projection ``build_token_partition_coverage`` over a
    synthetic forest with a deliberately-undersummed census, so a non-zero
    realization gap is driven through the real sweep — not a hand-built finding.
    """
    from lawvm.finland.legal_surface.source_syntax_graph import (
        SourceSyntaxGraph,
        SurfaceGraphSubject,
        SyntaxCoverage,
    )
    from lawvm.finland.legal_surface.token_partition_coverage import (
        build_token_partition_coverage,
    )

    cov = SyntaxCoverage(
        total_tokens=total,
        owned_tokens=owned,
        benign_tokens=0,
        residual_tokens=0,
        silent_tokens=0,
    )
    forest = SourceSyntaxGraph(
        graph_id="drill-forest",
        subject=SurfaceGraphSubject(
            jurisdiction="fi",
            work_id="drill/1",
            scope={},
            surface_time=None,
            source_bundle_hash="deadbeef",
            language="fi",
        ),
        source_units=(),
        text_hash="h",
        text_len=100,
        syntax_nodes={},
        syntax_edges=(),
        parse_status="parsed",
        residuals=(),
        coverage=cov,
    )
    return build_token_partition_coverage(forest, statute_id="drill/1")


def drill_surface_token_realization_gap_surface_totality() -> None:
    """Drive the production SURF-01 sweep into a TOKEN_REALIZATION_GAP firing."""
    from lawvm.finland.legal_surface.surface_token_totality import (
        SURFACE_TOKEN_REALIZATION_GAP,
        sweep_token_realization,
    )

    # total=10 but only 6 owned and the other buckets empty -> 4-token gap.
    cert = _drill_token_partition_cert(total=10, owned=6)
    findings = sweep_token_realization(cert)
    assert any(f.code == SURFACE_TOKEN_REALIZATION_GAP for f in findings), (
        "TOKEN_REALIZATION_GAP sweep did not fire on an under-summed partition"
    )
    # and STAYS SILENT on a balanced partition (clean input)
    clean = _drill_token_partition_cert(total=10, owned=10)
    assert not sweep_token_realization(clean), (
        "TOKEN_REALIZATION_GAP sweep fired on a balanced partition"
    )


def drill_waist_handoff_parity_source_to_token_surface_totality() -> None:
    """Drive the production SURF-02 sweep into a HANDOFF_PARITY firing."""
    from lawvm.finland.legal_surface.surface_token_totality import (
        WAIST_HANDOFF_PARITY_SOURCE_TO_TOKEN,
        assert_handoff_parity,
    )

    cert = _drill_token_partition_cert(total=12, owned=5)
    findings = assert_handoff_parity(cert)
    assert any(
        f.code == WAIST_HANDOFF_PARITY_SOURCE_TO_TOKEN for f in findings
    ), "HANDOFF_PARITY sweep did not fire on a source->token parity break"
    clean = _drill_token_partition_cert(total=12, owned=12)
    assert not assert_handoff_parity(clean), (
        "HANDOFF_PARITY sweep fired on a balanced handoff"
    )


def drill_surface_orphan_entity_node_surface_totality() -> None:
    """Drive the production SURF-07 sweep into an ORPHAN_ENTITY_NODE firing."""
    from lawvm.core.legal_surface_graph import (
        LegalSurfaceGraph,
        SurfaceEdge,
        SurfaceGraphSubject,
        SurfaceNode,
    )
    from lawvm.finland.legal_surface.surface_token_totality import (
        SURFACE_ORPHAN_ENTITY_NODE,
        sweep_orphan_entity_nodes,
    )

    subject = SurfaceGraphSubject(
        jurisdiction="fi",
        work_id="drill/1",
        scope={},
        surface_time=None,
        source_bundle_hash="deadbeef",
        language="fi",
    )

    def _entity(node_id: str, term: str) -> SurfaceNode:
        return SurfaceNode(
            node_id=node_id,
            node_kind="term_symbol_entity",
            authority_role="entity_handle",
            jurisdiction="fi",
            source_ref=None,
            lens_id="lens.def",
            rule_id="r",
            node_status="asserted",
            payload_hash="p",
            payload={"term": term},
        )

    covered = _entity("covered", "sivutuote")
    orphan = _entity("orphan", "jäte")
    binding = SurfaceNode(
        node_id="binding",
        node_kind="definition_binding",
        authority_role="surface_fact",
        jurisdiction="fi",
        source_ref=None,
        lens_id="lens.def",
        rule_id="r",
        node_status="resolved",
        payload_hash="p",
        payload={},
    )
    edge = SurfaceEdge(
        edge_id="e1",
        edge_kind="defines_term",
        src="binding",
        dst="covered",  # only `covered` is an edge endpoint; `orphan` is not
        rule_id="r",
        surface_edge_status="asserted",
        payload_hash="p",
        payload={},
    )
    graph = LegalSurfaceGraph(
        schema="lawvm.legal_surface_graph.v0",
        graph_id="g-drill",
        subject=subject,
        source_units=(),
        lens_runs=(),
        nodes={n.node_id: n for n in (binding, covered, orphan)},
        edges=(edge,),
        build_diagnostics=(),
    )
    findings = sweep_orphan_entity_nodes(graph)
    assert [f.node_id for f in findings] == ["orphan"], (
        "ORPHAN_ENTITY_NODE sweep did not isolate the uncovered entity handle"
    )
    assert findings[0].code == SURFACE_ORPHAN_ENTITY_NODE
    # and STAYS SILENT when every entity is covered (drop the orphan)
    clean = LegalSurfaceGraph(
        schema="lawvm.legal_surface_graph.v0",
        graph_id="g-clean",
        subject=subject,
        source_units=(),
        lens_runs=(),
        nodes={n.node_id: n for n in (binding, covered)},
        edges=(edge,),
        build_diagnostics=(),
    )
    assert not sweep_orphan_entity_nodes(clean), (
        "ORPHAN_ENTITY_NODE sweep fired when every entity handle was covered"
    )


def drill_sched_window_unmaterialized_schedule_window_totality() -> None:
    """Drive the production SCHED-01/02/03 sweep into a WINDOW_UNMATERIALIZED firing.

    Builds a synthetic replay output (``ReplayProducts``) carrying a temporary
    legal-effect window on the temporal-event plane (a commence + expire pair
    sharing a ``group_id``, the expire event scoped to a target address) whose
    ``[effective, expires)`` interval is NOT present in the materialized timeline
    — the timeline instead holds a later-effective fold occupant (the disjoint-
    window case). The real ``sweep_disjoint_window_materialization`` must surface
    that window. Then a CLEAN variant materializes the same interval as a version
    row and the sweep STAYS SILENT. The drill exercises the production sweep, not
    a hand-built finding.
    """
    from lawvm.core.ir import LegalAddress, ProvisionTimeline, ProvisionVersion
    from lawvm.core.temporal import (
        FIXED_DATE_KIND,
        ActivationRule,
        TemporalEvent,
        TemporalScope,
    )
    from lawvm.finland.legal_surface.schedule_window_totality import (
        SCHED_WINDOW_UNMATERIALIZED,
        sweep_disjoint_window_materialization,
    )
    from lawvm.finland.replay_products import ReplayProducts
    from lawvm.finland.statute import ReplayState

    address = LegalAddress(path=(("section", "5"),))
    scope = TemporalScope(target_statute="0001/2024")
    expire_scope = TemporalScope(
        target_statute="0001/2024", exact_addresses=(address,)
    )
    commence = TemporalEvent(
        event_id="fi-temporal:grp-w:commence",
        kind="commence",
        scope=scope,
        effective="2024-01-01",
        activation_rule=ActivationRule(
            kind=FIXED_DATE_KIND, effective_date="2024-01-01"
        ),
        group_id="grp-w",
    )
    expire = TemporalEvent(
        event_id="fi-temporal:grp-w:expire:section/5",
        kind="expire",
        scope=expire_scope,
        expires="2024-07-01",
        group_id="grp-w",
    )

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))

    # Disjoint case: the timeline holds ONLY a later-effective permanent occupant
    # (effective 2025, i.e. fold-order placed a later occupant in the slot); the
    # temporary [2024-01-01, 2024-07-01) window is NOT a version interval.
    disjoint_timeline = ProvisionTimeline(
        address=address,
        versions=[ProvisionVersion(effective="2025-01-01", variant_kind="permanent")],
    )
    disjoint = ReplayProducts(
        replay_fold_state=state,
        materialized_state=state,
        timelines={address: disjoint_timeline},
        temporal_events=(commence, expire),
    )
    findings = sweep_disjoint_window_materialization(disjoint)
    assert any(f.code == SCHED_WINDOW_UNMATERIALIZED for f in findings), (
        "SCHED window sweep did not fire on a disjoint, unmaterialized window"
    )
    fired = next(f for f in findings if f.code == SCHED_WINDOW_UNMATERIALIZED)
    assert fired.window_effective == "2024-01-01"
    assert fired.window_expires == "2024-07-01"
    assert fired.fold_occupant_effective == "2025-01-01"

    # Clean case: the SAME window IS materialized as a version interval -> silent.
    clean_timeline = ProvisionTimeline(
        address=address,
        versions=[
            ProvisionVersion(
                effective="2024-01-01",
                expires="2024-07-01",
                variant_kind="temporary",
            ),
            ProvisionVersion(effective="2025-01-01", variant_kind="permanent"),
        ],
    )
    clean = ReplayProducts(
        replay_fold_state=state,
        materialized_state=state,
        timelines={address: clean_timeline},
        temporal_events=(commence, expire),
    )
    assert not sweep_disjoint_window_materialization(clean), (
        "SCHED window sweep fired when the window was materialized as a version interval"
    )


def drill_scope_overlap_without_disjoint_scope_scope_lattice_totality() -> None:
    """Drive the production SCOPE-01/02 sweep into an OVERLAP firing.

    Builds a synthetic replay output (``ReplayProducts``) whose timeline holds two
    co-effective versions at the SAME address sharing the precedence-rail rank key
    (same variant/effective/enacted/source) with DISTINCT legal content and NO
    scope predicate to admit the overlap — the equal-rank collision the precedence
    rail cannot resolve. The real ``sweep_scope_lattice`` must surface it. Then a
    DISJOINT-SCOPE variant gives the two rows distinct ``territory`` predicates
    (non-overlapping includes) so the overlap is admitted by scope, and the sweep
    STAYS SILENT. The drill exercises the production sweep, not a hand-built
    finding.
    """
    from lawvm.core.ir import (
        LegalAddress,
        ProvisionTimeline,
        ProvisionVersion,
        ScopePredicate,
    )
    from lawvm.core.provenance import OperationSource
    from lawvm.finland.legal_surface.scope_lattice_totality import (
        SCOPE_OVERLAP_WITHOUT_DISJOINT_SCOPE,
        sweep_scope_lattice,
    )
    from lawvm.finland.replay_products import ReplayProducts
    from lawvm.finland.statute import ReplayState

    address = LegalAddress(path=(("section", "9"),))
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    source = OperationSource(statute_id="0001/2024", effective="2024-01-01")

    def _content(text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label="9", text=text)

    # Collision case: two permanent versions at the SAME (effective, enacted,
    # source) rank key with DISTINCT content and no scope predicate -> the
    # precedence rail cannot separate them; list order would decide.
    collision_timeline = ProvisionTimeline(
        address=address,
        versions=[
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2024-01-01",
                variant_kind="permanent",
                content=_content("variant A"),
                source=source,
            ),
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2024-01-01",
                variant_kind="permanent",
                content=_content("variant B (distinct)"),
                source=source,
            ),
        ],
    )
    collision = ReplayProducts(
        replay_fold_state=state,
        materialized_state=state,
        timelines={address: collision_timeline},
    )
    findings = sweep_scope_lattice(collision)
    assert any(f.code == SCOPE_OVERLAP_WITHOUT_DISJOINT_SCOPE for f in findings), (
        "SCOPE lattice sweep did not fire on a co-effective equal-rank collision "
        "with no disjoint scope predicate"
    )
    fired = next(f for f in findings if f.code == SCOPE_OVERLAP_WITHOUT_DISJOINT_SCOPE)
    assert fired.address == str(address)
    assert fired.effective == "2024-01-01"
    assert fired.candidate_count == 2
    assert fired.left_content_hash != fired.right_content_hash
    assert not fired.scope_disjoint

    # Disjoint-scope case: the SAME co-effective rows carry distinct, disjoint
    # territory predicates -> the query's scope chooses, not list order -> silent.
    disjoint_timeline = ProvisionTimeline(
        address=address,
        versions=[
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2024-01-01",
                variant_kind="permanent",
                content=_content("variant A"),
                source=source,
                applicability=[
                    ScopePredicate(dimension="territory", includes=frozenset({"mainland"}))
                ],
            ),
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2024-01-01",
                variant_kind="permanent",
                content=_content("variant B (distinct)"),
                source=source,
                applicability=[
                    ScopePredicate(dimension="territory", includes=frozenset({"aland"}))
                ],
            ),
        ],
    )
    disjoint = ReplayProducts(
        replay_fold_state=state,
        materialized_state=state,
        timelines={address: disjoint_timeline},
    )
    assert not sweep_scope_lattice(disjoint), (
        "SCOPE lattice sweep fired when disjoint territory predicates admit the "
        "co-effective overlap"
    )


def drill_residual_ledger_nonmonotone_stage_account_totality() -> None:
    """Drive the production EV-03 sweep into a RESIDUAL_LEDGER_NONMONOTONE firing.

    Exercises the real ``sweep_stage_residual_ledger`` over committed-shaped stage
    account rows: a stage whose coverage counts a ``violation`` but whose residual
    ledger holds no blocking residual record (a residual counted then dropped). The
    finding must reach the sweep's typed output; the sweep STAYS SILENT on a balanced
    account. The drill exercises the production sweep, not a hand-built Finding.
    """
    from lawvm.core.stage_residual_monotonicity import (
        RESIDUAL_LEDGER_NONMONOTONE,
        sweep_stage_residual_ledger,
    )

    # violation=1 counted, but the residual ledger is empty -> counted-not-recorded.
    counted_not_recorded = {
        "stage": "drill.stage",
        "coverage_row": {"violation": 1, "owned": 0, "residual": 0, "benign": 0},
        "residual_rows": [],
    }
    findings = sweep_stage_residual_ledger([counted_not_recorded])
    assert any(f.code == RESIDUAL_LEDGER_NONMONOTONE for f in findings), (
        "RESIDUAL_LEDGER_NONMONOTONE sweep did not fire on a counted-but-unrecorded "
        "stage residual"
    )
    assert findings[0].direction == "counted_not_recorded"

    # the dual: a blocking residual record present while coverage counts 0.
    recorded_not_counted = {
        "stage": "drill.stage2",
        "coverage_row": {"violation": 0, "owned": 1, "residual": 0, "benign": 0},
        "residual_rows": [{"kind": "unowned_violation", "blocking": True}],
    }
    dual = sweep_stage_residual_ledger([recorded_not_counted])
    assert dual and dual[0].direction == "recorded_not_counted", (
        "RESIDUAL_LEDGER_NONMONOTONE sweep did not fire on a recorded-but-uncounted "
        "stage residual"
    )

    # and STAYS SILENT on a balanced account (violation discharged by a blocking record).
    balanced = {
        "stage": "drill.clean",
        "coverage_row": {"violation": 1, "owned": 0, "residual": 0, "benign": 0},
        "residual_rows": [{"kind": "unowned_violation", "blocking": True}],
    }
    assert not sweep_stage_residual_ledger([balanced]), (
        "RESIDUAL_LEDGER_NONMONOTONE sweep fired on a balanced (counted+recorded) account"
    )


def drill_diagnostic_not_self_evidencing_residual_totality() -> None:
    """Drive the production EV-07 sweep into a DIAGNOSTIC_NOT_SELF_EVIDENCING firing.

    Exercises the real ``sweep_source_text_failure_self_evidencing`` over core
    ``Residual`` records: a source-text-failure residual (``unowned_violation`` /
    ``typed_residual``) with an empty ``text`` snippet must fire; a snippet-carrying
    residual and an out-of-family residual STAY SILENT. The drill exercises the
    production sweep, not a hand-built Finding.
    """
    from lawvm.core.diagnostic_self_evidencing import (
        DIAGNOSTIC_NOT_SELF_EVIDENCING,
        sweep_source_text_failure_self_evidencing,
    )
    from lawvm.core.stage_result import Residual

    snippetless = Residual(
        kind="unowned_violation",
        reason="forest_silent_unowned_cheap_signal:drill",
        scope="drill/1",
        source_unit_id="drill/1",
        char_start=0,
        char_end=5,
        text="",  # the opaque-diagnostic defect: no verbatim offending snippet
        blocking=True,
    )
    findings = sweep_source_text_failure_self_evidencing([snippetless])
    assert any(f.code == DIAGNOSTIC_NOT_SELF_EVIDENCING for f in findings), (
        "DIAGNOSTIC_NOT_SELF_EVIDENCING sweep did not fire on a snippet-less "
        "source-text-failure residual"
    )
    assert findings[0].kind == "unowned_violation"

    # STAYS SILENT on a self-evidencing residual (verbatim text present)...
    self_evidencing = Residual(
        kind="unowned_violation",
        reason="forest_silent_unowned_cheap_signal:drill",
        scope="drill/1",
        source_unit_id="drill/1",
        char_start=0,
        char_end=5,
        text="3 §:n 2 momentti",
        blocking=True,
    )
    assert not sweep_source_text_failure_self_evidencing([self_evidencing]), (
        "DIAGNOSTIC_NOT_SELF_EVIDENCING sweep fired on a residual carrying its snippet"
    )
    # ...and on an OUT-OF-FAMILY residual (out_of_scope carries no source text by design).
    out_of_family = Residual(
        kind="out_of_scope",
        reason="amendment_cutoff_excluded",
        scope="drill/1",
        text="",
        blocking=False,
    )
    assert not sweep_source_text_failure_self_evidencing([out_of_family]), (
        "DIAGNOSTIC_NOT_SELF_EVIDENCING sweep fired on an out-of-family residual"
    )


# ---------------------------------------------------------------------------
# Per-op apply-authority gate drills (audit lane L1: LS-01, LS-03, EV-05/FW-01)
# ---------------------------------------------------------------------------


def _drive_per_op_apply_gate(
    *,
    rop: Any,
    new_ir: IRNode,
    state: ReplayState,
    strict: bool,
) -> list[Finding]:
    """Drive the PRODUCTION apply_resolved_op_with_audit and return its findings.

    The per-op gate (``_enforce_per_op_apply_authority``) runs from inside the
    production ``apply_resolved_op_with_audit`` after a landed write; its actual
    attempt-recorder seam is stubbed only to land ``new_ir`` (the same pattern
    the boundary drills use), so the GUARD being tested is production code, not
    a hand-built finding.
    """
    from unittest.mock import patch as _patch

    import lawvm.finland.apply_resolved_op as apply_resolved_op
    from lawvm.finland.apply_resolved_op import (
        ApplyResolvedOpRequest,
        ApplyResolvedOpSinks,
        apply_resolved_op_with_audit,
    )

    def _fake_apply_op(current_state: ReplayState, *_a: Any, **_k: Any) -> ReplayState:
        return current_state.with_ir(new_ir)

    findings: list[Finding] = []
    sinks = ApplyResolvedOpSinks(findings_out=findings, mutation_events_out=[])
    request = ApplyResolvedOpRequest(
        state=state,
        ctx=StatuteContext(
            id="100/2010", title="Guard Liveness", base_ir=state.ir, base_xml_bytes=b"<akn/>"
        ),
        rop=rop,
        amendment_id="12/2015",
        replay_mode="official_consolidation",
        strict_profile=_DRILL_STRICT_PROFILE if strict else None,
    )
    with _patch.object(
        apply_resolved_op,
        "_apply_op_with_attempt_recorder",
        _fake_apply_op,
    ):
        apply_resolved_op_with_audit(request, sinks)
    return findings


def _per_op_gate_rop(
    *,
    op_id: str = "replace_1",
    with_lo: bool = False,
    substantive_payload: bool = False,
) -> Any:
    from typing import Any as _Any, cast as _cast

    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.finland.ops import AmendmentOp, ResolvedOp
    from lawvm.finland.target_kind import TargetKind

    lo = None
    if with_lo:
        lo = LegalOperation(
            op_id=op_id or "replace_1",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=LegalAddress(path=(("section", "1"),)),
            source=OperationSource(statute_id="12/2015"),
        )
    op = AmendmentOp(
        op_id=op_id,
        op_type=_cast(_Any, "REPLACE"),
        target_kind=TargetKind.SECTION,
        target_section="1",
        lo=lo,
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="body"),)
        if substantive_payload
        else (),
    )
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )


def drill_recovered_op_rejected_in_strict_apply_lane() -> None:
    """APPLY.RECOVERED_OP_REJECTED_IN_STRICT fires from the production apply lane (AM-01).

    M3 typed-acceptance wiring: an op whose typed ``OpProvenance`` is ``Recovered``
    (here via the ``extraction_fallback_heuristic`` recovery tag, a BODY-surface
    recovery) is rejected at the PRODUCTION per-op apply gate
    (``_gate_provenance_acceptance_at_op``) under the default strict profile, which
    forbids target guessing. Acceptance is decided by ``mode_for`` / ``admits`` over
    the typed provenance, so the rejection is the type boundary firing, not an
    ad-hoc tag check.
    """
    from lawvm.core.ir import LegalAddress
    from lawvm.finland.apply_resolved_op import (
        RECOVERED_OP_REJECTED_IN_STRICT_FINDING_CODE,
    )
    from lawvm.finland.op_provenance import Recovered

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    landed = IRNode(
        kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),)
    )
    rop = _closure_rop(
        op_id="op_am01",
        target_address=LegalAddress(path=(("section", "1"),)),
        extraction_provenance_tags=("extraction_fallback_heuristic",),
    )
    # Precondition: the op genuinely carries a Recovered typed provenance.
    assert isinstance(rop.provenance, Recovered)
    findings = _drive_per_op_apply_gate(rop=rop, new_ir=landed, state=state, strict=True)
    hits = [
        f
        for f in findings
        if f.kind == RECOVERED_OP_REJECTED_IN_STRICT_FINDING_CODE and f.blocking
    ]
    assert hits, (
        "strict path did not reject a Recovered op at the typed-acceptance gate "
        "(AM-01); mode_for/admits wiring is not live at the production apply lane"
    )


def drill_strict_rejected_corrigendum_patch_full_replay() -> None:
    """A real corrected amendment reaches the strict rejection finding ledger."""
    result = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2002/672",
            mode="legal_pit",
            strict_profile=StrictProfile(name="corrigendum_rejection_fire_drill"),
            quiet=True,
        )
    )
    hits = [
        finding
        for finding in result.findings
        if finding.kind == "APPLY.STRICT_REJECTED_CORRIGENDUM_PATCH"
        and finding.source_statute == "2021/1331"
    ]
    assert len(hits) == 1
    evidence = hits[0].detail.get("source_correction_evidence")
    assert isinstance(evidence, Mapping)
    assert evidence["correction_op_ids"] == ("body_patch/2021/1331/0",)
    assert hits[0].detail["correction_disposition"] == (
        "rejected_raw_source_retained"
    )


def _drive_temporal_authority_guard(
    *,
    source_bytes: bytes,
    operative_formula: str,
    expected_code: str,
    expected_exception: type[Exception] | None,
    amendment_id: str = "2000/1021",
) -> None:
    recorder = ProcessFindingRecorder(process_findings=[])
    context = ProcessTemporalAuthorityContext(
        amendment_id=amendment_id,
        parse_result=parse_clause(operative_formula),
        source_model=AmendmentSourceModel.from_tree(
            etree.fromstring(source_bytes),
            source_ref=amendment_id,
            source_bytes=source_bytes,
        ),
        record_finding=recorder.record,
    )
    if expected_exception is None:
        context.derive()
    else:
        with pytest.raises(expected_exception) as raised:
            context.derive()
        if isinstance(raised.value, UnresolvedAmendmentCommencementAuthority):
            assert raised.value.code == expected_code
    hits = [
        finding
        for finding in recorder.process_findings
        if finding.kind == expected_code
        or (
            finding.kind == "RUNTIME.VIOLATION"
            and finding.detail.get("barrier_code") == expected_code
        )
    ]
    assert len(hits) == 1
    assert hits[0].source_statute == amendment_id


def drill_entry_into_force_authority_unresolved() -> None:
    _drive_temporal_authority_guard(
        source_bytes=b"<akomaNtoso><act><body/><body/></act></akomaNtoso>",
        operative_formula="",
        expected_code="TIME.ENTRY_INTO_FORCE_AUTHORITY_UNRESOLVED",
        expected_exception=UnresolvedAmendmentCommencementAuthority,
    )


def drill_unresolved_commencement_trigger() -> None:
    # Corpus 2000/1184 is the typed pending-decree witness
    # (``fi_cross_act_commencement_pending_decree_unresolved``). Under its
    # real statute id a later separate-commencement instrument admits a
    # cross-source trigger and upgrades the qualification; drive the same
    # source bytes under an unmatched ref so the live process path still
    # sees the unresolved pending-decree reason. Barrier role remaps the
    # ledger kind to RUNTIME.VIOLATION + barrier_code (handled by helper).
    source_bytes = get_corpus_store().read_source("2000/1184")
    assert source_bytes is not None
    _drive_temporal_authority_guard(
        source_bytes=source_bytes,
        operative_formula="",
        expected_code="TIME.UNRESOLVED_COMMENCEMENT_TRIGGER",
        expected_exception=UnresolvedAmendmentCommencementAuthority,
        amendment_id="2099/pending-decree-drill",
    )


def drill_entry_into_force_legacy_compatibility_deferred() -> None:
    _drive_temporal_authority_guard(
        source_bytes=(
            b"<akomaNtoso><act><body>"
            b'<hcontainer name="entryIntoForce"><content>'
            b"<p>T\xc3\xa4m\xc3\xa4 laki tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 tammikuuta 2002.</p>"
            b"<p>Siirtym\xc3\xa4s\xc3\xa4\xc3\xa4nn\xc3\xb6s.</p>"
            b"</content></hcontainer></body></act></akomaNtoso>"
        ),
        operative_formula="",
        expected_code="TIME.ENTRY_INTO_FORCE_LEGACY_COMPATIBILITY_DEFERRED",
        expected_exception=None,
    )


def drill_amendment_commencement_scope_unresolved() -> None:
    _drive_temporal_authority_guard(
        source_bytes=b"<akomaNtoso><act><body/></act></akomaNtoso>",
        operative_formula="Lain 5 § tulee voimaan 1 päivänä tammikuuta 2025.",
        expected_code="TIME.AMENDMENT_COMMENCEMENT_SCOPE_UNRESOLVED",
        expected_exception=UnresolvedAmendmentCommencementAuthority,
    )


def drill_complex_amendment_commencement_unresolved() -> None:
    _drive_temporal_authority_guard(
        source_bytes=b"<akomaNtoso><act><body/></act></akomaNtoso>",
        operative_formula=(
            "Tämä laki tulee voimaan 5 §:n osalta 1 päivänä tammikuuta 2025 "
            "ja muilta osin 1 päivänä maaliskuuta 2025."
        ),
        expected_code="TIME.COMPLEX_AMENDMENT_COMMENCEMENT_UNRESOLVED",
        expected_exception=UnresolvedAmendmentCommencementAuthority,
    )


def drill_amendment_effective_date_unresolved() -> None:
    _drive_temporal_authority_guard(
        source_bytes=b"<akomaNtoso><act><body/></act></akomaNtoso>",
        operative_formula="Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.",
        expected_code="TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED",
        expected_exception=UnresolvedAmendmentCommencementAuthority,
    )


def drill_conflicting_effective_date_authority() -> None:
    _drive_temporal_authority_guard(
        source_bytes=(
            b"<akomaNtoso><act><meta><identification><FRBRWork>"
            b'<FRBRdate name="dateIssued" date="2000-11-30"/>'
            b"</FRBRWork></identification><lifecycle>"
            b'<dateEntryIntoForce date="2000-12-08"/>'
            b"</lifecycle></meta><body/></act></akomaNtoso>"
        ),
        operative_formula="Tämä laki tulee voimaan 7 päivänä joulukuuta 2000.",
        expected_code="TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY",
        expected_exception=ConflictingEffectiveDateAuthority,
    )


def drill_contingent_effective_date() -> None:
    """TIME.CONTINGENT_EFFECTIVE_DATE fires from process temporal-authority derive.

    Production lane: ``ProcessTemporalAuthorityContext.derive`` bridges a legacy
    body-level ``contingent_text`` effective step (decree-set voimaantulo with no
    fixed date) onto the contingent finding when the typed activation rule is
    not itself contingent. Empty operative formula keeps the path off the
    unresolved pending-decree barrier; the process finding ledger is the
    consumer surface.
    """
    _drive_temporal_authority_guard(
        source_bytes=(
            b"<akomaNtoso><act><body>"
            b'<hcontainer name="entryIntoForce"><content>'
            b"<p>T\xc3\xa4m\xc3\xa4 laki tulee voimaan valtioneuvoston asetuksella "
            b"s\xc3\xa4\xc3\xa4dett\xc3\xa4v\xc3\xa4n\xc3\xa4 ajankohtana.</p>"
            b"</content></hcontainer></body></act></akomaNtoso>"
        ),
        operative_formula="",
        expected_code="TIME.CONTINGENT_EFFECTIVE_DATE",
        expected_exception=None,
    )


def drill_estimated_effective_date() -> None:
    """TIME.ESTIMATED_EFFECTIVE_DATE fires from process temporal-authority derive.

    Production lane: ``ProcessTemporalAuthorityContext.derive`` records an
    estimated-date obligation when the legacy source-model lane falls back to
    publication metadata (no ``dateEntryIntoForce``, no voimaantulo text).
    Empty operative formula keeps the path off commencement-clause barriers;
    the process finding ledger is the consumer surface.
    """
    _drive_temporal_authority_guard(
        source_bytes=(
            b"<akomaNtoso><act><meta><identification><FRBRWork>"
            b'<FRBRdate name="dateIssued" date="2000-11-30"/>'
            b"</FRBRWork></identification></meta><body/></act></akomaNtoso>"
        ),
        operative_formula="",
        expected_code="TIME.ESTIMATED_EFFECTIVE_DATE",
        expected_exception=None,
    )


def drill_missing_effective_date() -> None:
    """TIME.MISSING_EFFECTIVE_DATE fires from process temporal-authority derive.

    Production lane: ``ProcessTemporalAuthorityContext.derive`` records the
    timeline barrier when the source-model effective-date ladder reaches step
    ``absent`` (no metadata, voimaantulo text, or publication date). Empty
    operative formula keeps the path off commencement-clause barriers; the
    process finding ledger is the consumer surface (barrier codes are projected
    through ``strict_fail_reasons_from_finding_ledger`` at compile time).
    """
    _drive_temporal_authority_guard(
        source_bytes=b"<akomaNtoso><act><body/></act></akomaNtoso>",
        operative_formula="",
        expected_code="TIME.MISSING_EFFECTIVE_DATE",
        expected_exception=None,
    )


def drill_trigger_coverage_incomplete_process_compile_signals() -> None:
    """TIME.TRIGGER_COVERAGE_INCOMPLETE fires from process compile-signal projection.

    Production lane: ``ProcessCompileSignalsContext.project`` covers johto-grouped
    structural ops against commence events bound to the same operation group. A
    synthetic ResolvedOp with a Finland johto group and no matching commence event
    must surface the blocking obligation on the process finding ledger.
    """
    from lawvm.core.temporal import ActivationRule
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.process_compile_signals import ProcessCompileSignalsContext
    from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority

    amendment_id = "1996/1261"
    parent_id = "1995/1"
    source_statute = "1996/1260"
    expected_group = f"finland-johto:{source_statute}"

    op = AmendmentOp(
        op_id="synthetic_temporal_coverage",
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="1",
        source_statute=source_statute,
    )
    resolved = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1", text="synthetic"),
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )
    recorder = ProcessFindingRecorder(process_findings=[])
    ProcessCompileSignalsContext(
        amendment_id=amendment_id,
        parent_id=parent_id,
        resolved=[resolved],
        compile_result=PhaseResult(output=[resolved], temporal_events=()),
        temporal_authority=AmendmentTemporalAuthority(
            effective_date=None,
            expiry_date=None,
            issue_date=None,
            effective_step="test_no_fixed_authority",
            primary_activation_rule=ActivationRule(kind="immediate"),
            typed_contingent=False,
        ),
        amendment_temporal_events=[],
        source_effects=[],
        effect_relations=[],
        effect_lifecycle_events=[],
        source_pathologies=[],
        elaboration_observations=[],
        sparse_slot_bindings=[],
        sparse_leftovers=[],
        process_findings=recorder.process_findings,
        record_finding=recorder.record,
    ).project()

    hits = [
        finding
        for finding in recorder.process_findings
        if finding.kind == "TIME.TRIGGER_COVERAGE_INCOMPLETE"
    ]
    assert hits, (
        "missing johto-group commence coverage did not surface "
        "TIME.TRIGGER_COVERAGE_INCOMPLETE on the process finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].source_statute == amendment_id
    assert hits[0].detail["coverage_prefix"] == "finland-johto:"
    assert hits[0].detail["missing_group_ids"] == (expected_group,)
    assert hits[0].detail["structural_group_count"] == 1
    assert hits[0].detail["temporal_group_count"] == 0


def test_recovered_op_acceptance_is_strict_only_at_apply_lane() -> None:
    """AM-01: strict rejects a ``Recovered`` op; quirks admits it; Parsed always admitted.

    The strict-blocking arm is drilled by
    ``drill_recovered_op_rejected_in_strict_apply_lane``; this complements it with
    the QUIRKS-admit and Parsed-admit arms, proving a certified/strict claim rests
    only on grammar-recognized (``Parsed``) ops and the gate is 0-delta on the
    permissive bench/corpus replay.
    """
    from lawvm.core.ir import LegalAddress
    from lawvm.finland.apply_resolved_op import (
        RECOVERED_OP_REJECTED_IN_STRICT_FINDING_CODE,
    )
    from lawvm.finland.op_provenance import Recovered

    landed = IRNode(
        kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),)
    )

    # The strict-blocking arm itself (so this test also fails if wiring regresses).
    drill_recovered_op_rejected_in_strict_apply_lane()

    recovered_rop = _closure_rop(
        op_id="op_am01_quirks",
        target_address=LegalAddress(path=(("section", "1"),)),
        extraction_provenance_tags=("extraction_fallback_heuristic",),
    )
    assert isinstance(recovered_rop.provenance, Recovered)
    # QUIRKS (permissive profile) -> the SAME recovered op is admitted: 0-delta.
    quirks_findings = _drive_per_op_apply_gate(
        rop=recovered_rop,
        new_ir=landed,
        state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        strict=False,
    )
    assert not [
        f
        for f in quirks_findings
        if f.kind == RECOVERED_OP_REJECTED_IN_STRICT_FINDING_CODE
    ], "quirks path rejected a Recovered op (AM-01 should only block under strict)"

    # A grammar-recognized (Parsed/None-provenance) op is admitted under STRICT.
    parsed_rop = _closure_rop(
        op_id="op_am01_parsed",
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    assert parsed_rop.provenance is None
    parsed_findings = _drive_per_op_apply_gate(
        rop=parsed_rop,
        new_ir=landed,
        state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        strict=True,
    )
    assert not [
        f
        for f in parsed_findings
        if f.kind == RECOVERED_OP_REJECTED_IN_STRICT_FINDING_CODE
    ], "strict path rejected a non-recovered op (AM-01 must admit Parsed/None provenance)"


def drill_mutation_boundary_violation_at_op_apply_lane() -> None:
    """APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP fires from the production apply lane.

    Production lane: a strict apply whose declared op targets section 1 but whose
    landed write changes section 2 (a sibling). The production per-op
    mutation-boundary gate (``verify_per_op``) must surface the out-of-boundary
    write as a blocking finding (LS-01).
    """
    sec1 = IRNode(kind=IRNodeKind.SECTION, label="1", text="old one")
    sec2 = IRNode(kind=IRNodeKind.SECTION, label="2", text="old two")
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=(sec1, sec2)))
    rop = _per_op_gate_rop(op_id="replace_1", with_lo=True)
    sibling_landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(sec1, IRNode(kind=IRNodeKind.SECTION, label="2", text="changed")),
    )
    findings = _drive_per_op_apply_gate(
        rop=rop, new_ir=sibling_landed, state=state, strict=True
    )
    hits = [
        f
        for f in findings
        if f.kind == "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP" and f.blocking
    ]
    assert hits, (
        "a sibling-path edit did not surface APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP "
        "from the production per-op apply boundary gate"
    )
    assert hits[0].detail["out_of_boundary_paths"]


def drill_occupancy_transition_blocked_apply_lane() -> None:
    """APPLY.OCCUPANCY_TRANSITION_BLOCKED fires from the production apply lane.

    Production lane: a strict REPLACE on an ABSENT section slot (no valid
    occupancy transition) that lands a write. The production occupancy gate must
    BLOCK the invalid (replace, absent) transition (LS-03).
    """
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    rop = _per_op_gate_rop(op_id="replace_1", with_lo=False)
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    findings = _drive_per_op_apply_gate(rop=rop, new_ir=landed, state=state, strict=True)
    hits = [
        f for f in findings if f.kind == "APPLY.OCCUPANCY_TRANSITION_BLOCKED" and f.blocking
    ]
    assert hits, (
        "REPLACE-on-absent did not surface APPLY.OCCUPANCY_TRANSITION_BLOCKED from "
        "the production strict occupancy gate"
    )
    assert hits[0].detail["current_occupancy"] == "absent"


def drill_occupancy_policy_unresolved_apply_lane() -> None:
    """APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED fires through strict production apply.

    An INSERT reaches an already-substantive slot without replay-history evidence.
    The FI policy owner cannot exclude the temporally-disjoint-twin family, so the
    strict lane preserves that uncertainty instead of raw-table rejection.
    """
    from typing import Any as _Any, cast as _cast

    from lawvm.core.ir import OperationSource
    from lawvm.finland.ops import AmendmentOp, ResolvedOp
    from lawvm.finland.target_kind import TargetKind

    old = IRNode(kind=IRNodeKind.SECTION, label="1", text="old")
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=(old,)))
    op = AmendmentOp(
        op_id="insert_1",
        op_type=_cast(_Any, "INSERT"),
        target_kind=TargetKind.SECTION,
        target_section="1",
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="new")
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=payload,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
    )
    rop._op_source_override = OperationSource(
        statute_id="12/2015",
        effective="2020-01-01",
        expires="2020-06-01",
    )
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
    findings = _drive_per_op_apply_gate(
        rop=rop, new_ir=landed, state=state, strict=True
    )
    hits = [
        finding
        for finding in findings
        if finding.kind == "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED"
        and finding.blocking
    ]
    assert hits
    assert hits[0].detail["rule_id"] == "temporal_insert_history_unavailable"


def test_occupancy_named_exception_receipt_apply_lane() -> None:
    """A strict FI base-frame exception emits its positive proof receipt."""

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    rop = _per_op_gate_rop(
        op_id="base_frame_replace_1", substantive_payload=True
    )
    payload = rop.muutos_ir
    assert payload is not None
    landed = IRNode(kind=IRNodeKind.BODY, children=(payload,))
    findings = _drive_per_op_apply_gate(
        rop=rop, new_ir=landed, state=state, strict=True
    )
    hits = [
        finding
        for finding in findings
        if finding.kind == "APPLY.FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT"
    ]
    assert len(hits) == 1
    assert hits[0].role == "observation"
    assert hits[0].blocking is False
    assert hits[0].detail["rule_id"] == "replace_installs_base_frame_section"
    assert hits[0].detail["observed_occupancy"] == "absent"
    assert hits[0].detail["base_frame_payload_kind"] == "section"
    assert hits[0].detail["base_frame_substantive_child_kinds"] == ("subsection",)


def drill_replay_authorization_proof_required_apply_lane() -> None:
    """EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED fires from the production apply lane.

    Production lane: a strict state-mutating op carrying NO stable op_id, so no
    ExecutionAuthorization rule can be resolved for the landed write. The
    production execution-authorization closure must BLOCK (EV-05/FW-01).
    """
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    rop = _per_op_gate_rop(op_id="", with_lo=False)
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )
    findings = _drive_per_op_apply_gate(rop=rop, new_ir=landed, state=state, strict=True)
    hits = [
        f
        for f in findings
        if f.kind == "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED" and f.blocking
    ]
    assert hits, (
        "an op with no resolvable authorization rule did not surface "
        "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED from the production closure gate"
    )
    assert hits[0].detail["required_proofs"]


def drill_mutation_boundary_finding_at_op_quirks_apply_lane() -> None:
    """APPLY.MUTATION_BOUNDARY_FINDING_AT_OP (observation) records under quirks.

    Production lane: the same sibling-path escape as the strict drill, but with a
    permissive (None) strict profile. The production gate records the non-blocking
    accounting observation instead of blocking.
    """
    sec1 = IRNode(kind=IRNodeKind.SECTION, label="1", text="old one")
    sec2 = IRNode(kind=IRNodeKind.SECTION, label="2", text="old two")
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=(sec1, sec2)))
    rop = _per_op_gate_rop(op_id="replace_1", with_lo=True)
    sibling_landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(sec1, IRNode(kind=IRNodeKind.SECTION, label="2", text="changed")),
    )
    findings = _drive_per_op_apply_gate(
        rop=rop, new_ir=sibling_landed, state=state, strict=False
    )
    hits = [
        f
        for f in findings
        if f.kind == "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP" and not f.blocking
    ]
    assert hits, (
        "quirks-mode per-op boundary escape did not record "
        "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP (non-blocking accounting)"
    )
    assert not [f for f in findings if f.kind == "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP"]


# ---------------------------------------------------------------------------
# Wave-2 apply-authority closure drills (LS-05/06/07/09/10, EV-06, FW-01, OV-01/02)
# ---------------------------------------------------------------------------


def _closure_rop(
    *,
    op_id: str = "op_closure_1",
    op_type: OpType = OpType.REPLACE,
    target_paragraph: Any = None,
    target_item: Any = None,
    target_special: Any = None,
    target_address: Any = None,
    scope_provenance_tags: tuple[str, ...] = (),
    extraction_provenance_tags: tuple[str, ...] = (),
    with_lo: bool = False,
    lo_action: Any = None,
    lo_target: Any = None,
) -> Any:
    """Build a ResolvedOp for the per-op closure sweeps with explicit target bind.

    ``target_address`` is bound verbatim as the resolved address; the declared
    AmendmentOp descendant fields (paragraph/item/special) and provenance tags are
    set independently so the sweeps' declared-vs-resolved comparisons are driven.
    """
    from typing import Any as _Any, cast as _cast

    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
    from lawvm.finland.ops import AmendmentOp, ResolvedOp
    from lawvm.finland.target_kind import TargetKind

    lo = None
    if with_lo:
        lo = LegalOperation(
            op_id=op_id or "op_closure_1",
            sequence=1,
            action=lo_action,
            target=lo_target if lo_target is not None else LegalAddress(path=(("section", "1"),)),
            source=OperationSource(statute_id="12/2015"),
        )
    op = AmendmentOp(
        op_id=op_id,
        op_type=_cast(_Any, op_type),
        target_kind=TargetKind.SECTION,
        target_section="1",
        target_paragraph=target_paragraph,
        target_item=target_item,
        target_special=target_special,
        scope_provenance_tags=scope_provenance_tags,
        extraction_provenance_tags=extraction_provenance_tags,
        lo=lo,
    )
    # Direct construction with an explicit ``_target_address_override`` so the
    # resolved address is bound VERBATIM (bypassing
    # ``_augment_replay_address_with_op_descendant_scope``, which would otherwise
    # re-add the descendant step the LS-07/LS-09 escalation cases need absent).
    # The escalation gate is the backstop for ANY producer that hands a descendant
    # op resolved to a bare host; this drills exactly that input.
    return ResolvedOp(
        op=op,
        muutos_ir=IRNode(kind=IRNodeKind.SECTION, label="1"),
        cross_ir=None,
        amend_sub_ir=None,
        target_norm="1",
        target_unit_kind="section",
        op_id=op_id,
        _op_type_seed=op_type,
        scope_provenance_tags=scope_provenance_tags,
        extraction_provenance_tags=extraction_provenance_tags,
        _target_address_override=target_address,
    )


def drill_scope_confidence_totality_gap_at_op_apply_lane() -> None:
    """APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP records from the production apply lane (LS-05)."""
    from lawvm.core.ir import LegalAddress

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    rop = _closure_rop(
        op_id="op_ls05",
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    landed = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),))
    findings = _drive_per_op_apply_gate(rop=rop, new_ir=landed, state=state, strict=False)
    hits = [
        f
        for f in findings
        if f.kind == "APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP" and not f.blocking
    ]
    assert hits, (
        "an op with no scope-confidence witness did not record "
        "APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP from the production sweep"
    )


def drill_verb_conversion_unwitnessed_at_op_apply_lane() -> None:
    """LOWER.VERB_CONVERSION_UNWITNESSED_AT_OP records from the production apply lane (LS-06)."""
    from lawvm.core.ir import LegalAddress
    from lawvm.core.semantic_types import StructuralAction

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    # Parsed action REPEAL (via lo) but resolved op_type REPLACE, no witness tag.
    rop = _closure_rop(
        op_id="op_ls06",
        op_type=OpType.REPLACE,
        target_address=LegalAddress(path=(("section", "1"),)),
        with_lo=True,
        lo_action=StructuralAction.REPEAL,
        lo_target=LegalAddress(path=(("section", "1"),)),
    )
    landed = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),))
    findings = _drive_per_op_apply_gate(rop=rop, new_ir=landed, state=state, strict=False)
    hits = [
        f
        for f in findings
        if f.kind == "LOWER.VERB_CONVERSION_UNWITNESSED_AT_OP" and not f.blocking
    ]
    assert hits, (
        "an unwitnessed verb conversion (REPEAL parsed -> REPLACE resolved) did not "
        "record LOWER.VERB_CONVERSION_UNWITNESSED_AT_OP from the production sweep"
    )
    # Negative (clean) case: the same conversion WITH a named witness tag does not fire.
    #
    # RETENTION PROOF (FI_OP_PROVENANCE_CONSOLIDATION_SPEC §2.1): the suppressing
    # tag ``semantic_collapse_move_renumber`` is DELIBERATELY OUTSIDE the closed
    # ``RecognizerId`` namespace — it is a conversion-witness tag, not a recovery
    # recognizer. The whole-bag ``_has_conversion_witness`` read therefore CANNOT be
    # collapsed onto the typed ``OpProvenance`` (``isinstance(Recovered)`` /
    # ``has_recognizer``): an op carrying only this witness tag has NO typed
    # ``Recovered`` provenance, so a typed-only check would mis-fire the sweep. This
    # is the committed load-bearing proof that the three ``*_provenance_tags`` bags
    # are RETAINED (not deletable) for the dual-purpose witness reads.
    from lawvm.finland.op_provenance import RecognizerId, Recovered as _Recovered

    _conversion_witness_tag = "semantic_collapse_move_renumber"
    _recognizer_values = {m.value for m in RecognizerId}
    assert _conversion_witness_tag not in _recognizer_values, (
        "the conversion-witness tag gained a RecognizerId home; the bag retention "
        "rationale (§2.1) no longer holds — re-evaluate whether the witness reads "
        "can now route through the typed provenance"
    )
    witnessed = _closure_rop(
        op_id="op_ls06_clean",
        op_type=OpType.REPLACE,
        target_address=LegalAddress(path=(("section", "1"),)),
        extraction_provenance_tags=(_conversion_witness_tag,),
        with_lo=True,
        lo_action=StructuralAction.REPEAL,
        lo_target=LegalAddress(path=(("section", "1"),)),
    )
    # The witness tag carries NO typed Recovered provenance (it is outside the
    # closed namespace), so the suppression below rides ONLY on the whole-bag read.
    assert not isinstance(witnessed.provenance, _Recovered), (
        "an out-of-namespace conversion-witness tag synthesized a typed Recovered "
        "provenance; the whole-bag witness read would then be collapsible and the "
        "bag retention would be unnecessary"
    )
    clean_findings = _drive_per_op_apply_gate(
        rop=witnessed, new_ir=landed, state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)), strict=False
    )
    assert not [
        f for f in clean_findings if f.kind == "LOWER.VERB_CONVERSION_UNWITNESSED_AT_OP"
    ], "verb-conversion sweep fired despite a named conversion witness tag"


def drill_granularity_escalation_at_op_apply_lane() -> None:
    """APPLY.GRANULARITY_ESCALATION_AT_OP fires from the production apply lane (LS-07)."""
    from lawvm.core.ir import LegalAddress

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    # Declared at paragraph granularity, but the resolved address is a bare section
    # (no subsection step) — escalation to overwrite the host whole-unit.
    rop = _closure_rop(
        op_id="op_ls07",
        target_paragraph=2,
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    landed = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),))
    findings = _drive_per_op_apply_gate(rop=rop, new_ir=landed, state=state, strict=True)
    hits = [
        f for f in findings if f.kind == "APPLY.GRANULARITY_ESCALATION_AT_OP" and f.blocking
    ]
    assert hits, (
        "a descendant op resolved to its bare host unit did not surface "
        "APPLY.GRANULARITY_ESCALATION_AT_OP from the strict production gate"
    )
    assert hits[0].detail["declared_paragraph"] == 2
    # Negative (clean) case: a paragraph op resolving WITH its subsection step does not fire.
    clean = _closure_rop(
        op_id="op_ls07_clean",
        target_paragraph=2,
        target_address=LegalAddress(path=(("section", "1"), ("subsection", "2"))),
    )
    clean_findings = _drive_per_op_apply_gate(
        rop=clean, new_ir=landed, state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)), strict=True
    )
    assert not [
        f for f in clean_findings if f.kind == "APPLY.GRANULARITY_ESCALATION_AT_OP"
    ], "granularity gate fired on a descendant op that kept its descendant slot"


def drill_payload_smuggling_at_op_apply_lane() -> None:
    """APPLY.PAYLOAD_SMUGGLING_AT_OP records from the production apply lane (LS-09)."""
    from lawvm.core.ir import LegalAddress

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    rop = _closure_rop(
        op_id="op_ls09",
        target_paragraph=3,
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    landed = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),))
    findings = _drive_per_op_apply_gate(rop=rop, new_ir=landed, state=state, strict=False)
    hits = [
        f for f in findings if f.kind == "APPLY.PAYLOAD_SMUGGLING_AT_OP" and not f.blocking
    ]
    assert hits, (
        "a descendant-claiming op resolved to its bare host unit did not record "
        "APPLY.PAYLOAD_SMUGGLING_AT_OP from the production sweep"
    )


def test_apply_descendant_closure_sweeps_use_typed_selector_without_legacy_projection(
    monkeypatch,
) -> None:
    from lawvm.finland.target_selector_codec import TargetSelectorCodecV1

    granularity_rop = _closure_rop(
        op_id="op_ls07_codec_free",
        target_paragraph=2,
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    payload_smuggle_rop = _closure_rop(
        op_id="op_ls09_codec_free",
        target_paragraph=3,
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    landed = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("apply closure sweeps must not read target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    granularity_findings = _drive_per_op_apply_gate(
        rop=granularity_rop,
        new_ir=landed,
        state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        strict=True,
    )
    assert any(
        finding.kind == "APPLY.GRANULARITY_ESCALATION_AT_OP"
        for finding in granularity_findings
    )
    payload_findings = _drive_per_op_apply_gate(
        rop=payload_smuggle_rop,
        new_ir=landed,
        state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        strict=False,
    )
    assert any(
        finding.kind == "APPLY.PAYLOAD_SMUGGLING_AT_OP"
        for finding in payload_findings
    )


def drill_unstated_migration_at_op_apply_lane() -> None:
    """APPLY.UNSTATED_MIGRATION_AT_OP records from the production apply lane (LS-10)."""
    from lawvm.core.ir import LegalAddress
    from lawvm.core.semantic_types import StructuralAction

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    # Nominal address section 1; resolved address section 9 (an address-key delta)
    # with no migration ledger, scope tag, or witness rule id to back it.
    rop = _closure_rop(
        op_id="op_ls10",
        target_address=LegalAddress(path=(("section", "9"),)),
        with_lo=True,
        lo_action=StructuralAction.REPLACE,
        lo_target=LegalAddress(path=(("section", "1"),)),
    )
    landed = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="9"),))
    findings = _drive_per_op_apply_gate(rop=rop, new_ir=landed, state=state, strict=False)
    hits = [
        f for f in findings if f.kind == "APPLY.UNSTATED_MIGRATION_AT_OP" and not f.blocking
    ]
    assert hits, (
        "an unbacked nominal->resolved address-key delta did not record "
        "APPLY.UNSTATED_MIGRATION_AT_OP from the production sweep"
    )
    # Negative (clean) case: the same delta WITH a scope provenance tag does not fire.
    backed = _closure_rop(
        op_id="op_ls10_clean",
        target_address=LegalAddress(path=(("section", "9"),)),
        scope_provenance_tags=("chapter_scope_stripped_unique_section",),
        with_lo=True,
        lo_action=StructuralAction.REPLACE,
        lo_target=LegalAddress(path=(("section", "1"),)),
    )
    clean_findings = _drive_per_op_apply_gate(
        rop=backed, new_ir=landed, state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)), strict=False
    )
    assert not [
        f for f in clean_findings if f.kind == "APPLY.UNSTATED_MIGRATION_AT_OP"
    ], "unstated-migration sweep fired despite a typed scope/rekey witness"


def drill_unknown_attestation_policy_at_op_apply_lane() -> None:
    """EVID.UNKNOWN_ATTESTATION_POLICY fires from the production EV-06 gate.

    Production lane: ``gate_unknown_attestation_policy`` (called from the
    production ``_gate_execution_authorization_at_op``) validates an
    ExecutionAuthorization's cited evidence-policy id against the known set. The
    drill builds a real authorization that cites an unknown policy id and drives
    the production gate; the apply-path authorizations cite no policy id (0-delta),
    so the forged cited id is what exercises the gate.
    """
    from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
    from lawvm.finland.apply_op_closure_sweeps import gate_unknown_attestation_policy

    forged = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="apply_op_authorized",
        authorization_rule_id="op_ev06",
        owner_phase="apply",
        strict_disposition="record",
        safe_default="block_until_known_policy",
        forbidden_shortcuts=("cited_policy_existence_as_known_policy",),
        detail={"evidence_kernel": {"policy_id": "totally_unknown_policy_id"}},
    )
    findings: list[Finding] = []
    gate_unknown_attestation_policy(
        authorization=forged,
        known_policy_ids=frozenset({"some_known_policy"}),
        is_strict=True,
        source_statute="12/2015",
        op_id="op_ev06",
        findings_out=findings,
    )
    hits = [f for f in findings if f.kind == "EVID.UNKNOWN_ATTESTATION_POLICY" and f.blocking]
    assert hits, (
        "an authorization citing an unknown policy id did not surface "
        "EVID.UNKNOWN_ATTESTATION_POLICY from the production EV-06 gate"
    )
    assert hits[0].detail["cited_policy_id"] == "totally_unknown_policy_id"
    # Negative (clean) case: a known cited policy id does not fire.
    clean = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="apply_op_authorized",
        authorization_rule_id="op_ev06_clean",
        owner_phase="apply",
        strict_disposition="record",
        safe_default="block_until_known_policy",
        forbidden_shortcuts=("cited_policy_existence_as_known_policy",),
        detail={"evidence_kernel": {"policy_id": "some_known_policy"}},
    )
    clean_findings: list[Finding] = []
    gate_unknown_attestation_policy(
        authorization=clean,
        known_policy_ids=frozenset({"some_known_policy"}),
        is_strict=True,
        source_statute="12/2015",
        op_id="op_ev06_clean",
        findings_out=clean_findings,
    )
    assert not clean_findings, "EV-06 gate fired on a known cited policy id"


def _closure_replay_products(*, surface_attrs: dict[str, str]) -> None:
    """Build a real ReplayProducts whose materialized tree carries a marked node.

    Drives the production ``ReplayProducts.__post_init__`` whole-tree closure
    sweep over a tree with one node carrying the supplied surface/overlay attrs.
    """
    from lawvm.finland.replay_products import ReplayProducts

    marked = IRNode(kind=IRNodeKind.SECTION, label="1", attrs=surface_attrs)
    materialized = ReplayState(
        ir=IRNode(kind=IRNodeKind.BODY, children=(marked,))
    )
    ReplayProducts(
        replay_fold_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        materialized_state=materialized,
        timelines=None,
    )


def drill_surface_node_replay_authority_unwitnessed_tree_closure() -> None:
    """FW.SURFACE_NODE_REPLAY_AUTHORITY_UNWITNESSED fires from the ReplayProducts build (FW-01)."""
    from lawvm.finland.apply_tree_closure import SurfaceAuthorityClosureError

    with pytest.raises(SurfaceAuthorityClosureError, match="FW.SURFACE_NODE_REPLAY_AUTHORITY_UNWITNESSED"):
        _closure_replay_products(
            surface_attrs={"lawvm_surface_only": "1", "lawvm_effect_execution_authorization": "1"}
        )
    # Negative (clean) case: a surface_only node that is NOT replay-authorized builds clean.
    _closure_replay_products(surface_attrs={"lawvm_surface_only": "1"})


def drill_overlay_effect_execution_authorization_without_promotion_tree_closure() -> None:
    """OVERLAY.EFFECT_EXECUTION_AUTHORIZATION_WITHOUT_PROMOTION fires from the ReplayProducts build (OV-01)."""
    from lawvm.finland.apply_tree_closure import OverlayPromotionClosureError

    with pytest.raises(OverlayPromotionClosureError, match="OVERLAY.EFFECT_EXECUTION_AUTHORIZATION_WITHOUT_PROMOTION") as exc:
        _closure_replay_products(
            surface_attrs={"lawvm_overlay_origin": "1", "lawvm_effect_execution_authorization": "1"}
        )
    assert exc.value.code == "OVERLAY.EFFECT_EXECUTION_AUTHORIZATION_WITHOUT_PROMOTION"


def drill_overlay_promotion_witness_incomplete_tree_closure() -> None:
    """OVERLAY.PROMOTION_WITNESS_INCOMPLETE fires from the ReplayProducts build (OV-02)."""
    from lawvm.finland.apply_tree_closure import OverlayPromotionClosureError

    with pytest.raises(OverlayPromotionClosureError, match="OVERLAY.PROMOTION_WITNESS_INCOMPLETE") as exc:
        _closure_replay_products(
            surface_attrs={
                "lawvm_overlay_origin": "1",
                "lawvm_effect_execution_authorization": "1",
                "lawvm_overlay_promotion_event": "promote_1",
                # Promotion event present but cites NEITHER provider+model NOR registry+entry.
            }
        )
    assert exc.value.code == "OVERLAY.PROMOTION_WITNESS_INCOMPLETE"
    # Negative (clean) case: a complete provider-cited promotion builds clean.
    _closure_replay_products(
        surface_attrs={
            "lawvm_overlay_origin": "1",
            "lawvm_effect_execution_authorization": "1",
            "lawvm_overlay_promotion_event": "promote_1",
            "lawvm_overlay_provider_id": "prov_x",
            "lawvm_overlay_model_version": "v1",
        }
    )


def drill_timeline_execution_issue_replay_products_stage() -> None:
    """TIME.TIMELINE_EXECUTION_ISSUE reaches assembly, FI facade, and certificate."""
    from contextlib import ExitStack
    from unittest.mock import patch

    from lawvm.core.temporal import (
        TemporalEvent,
        TemporalOperationSelector,
        TemporalScope,
    )
    from lawvm.finland import replay_product_assembly as assembly_module
    from lawvm.finland._compile import compile_fi_facade_from_replay
    from lawvm.finland.replay_capture import ReplayCaptureSinks
    from lawvm.finland.replay_pipeline import ReplaySignalBuffers
    from lawvm.finland.ops import get_replay_profile
    from lawvm.finland.replay_product_assembly import (
        ReplayProductAssemblyRequest,
        assemble_replay_products,
    )
    from lawvm.finland.statute import ReplayResult
    from lawvm.tools.certificate_bundle import (
        BundleSelfCheckError,
        _require_clean_materialization_stage,
    )

    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
    )
    ctx = StatuteContext(
        id="guard-liveness/timeline-execution-issue",
        title="Timeline execution issue",
        base_ir=body,
        base_xml_bytes=b"<body/>",
    )
    target = LegalAddress(path=(("section", "1"),))
    event_source = OperationSource(statute_id="2020/1")
    plan = ReplayPlan(
        parent_id=ctx.id,
        replay_mode="legal_pit",
        replay_profile=ReplayProfile(
            mode="legal_pit",
            synthesize_repeal_placeholders=False,
            replace_same_numbered_section_insert=False,
            replace_same_numbered_container_insert=False,
            normalize_replay_text=False,
        ),
        ctx=ctx,
        initial_state=ReplayState(ir=body),
        amendment_records=[],
        amendment_ids=[],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    signals = ReplaySignalBuffers.empty()
    signals.temporal_events.append(
        TemporalEvent(
            event_id="guard-liveness-unmatched-selector",
            kind="commence",
            effective="2020-01-01",
            scope=TemporalScope(
                target_statute=ctx.id,
                exact_addresses=(target,),
            ),
            source=event_source,
            target_operation=TemporalOperationSelector(
                source_statute="2020/1",
                operation_id="missing-op",
            ),
        )
    )
    capture_sinks = ReplayCaptureSinks(
        compiled_ops=[],
        legal_operations=[],
        failed_ops=[],
    )
    class _WeakrefableCorpus:
        pass

    request = ReplayProductAssemblyRequest(
        parent_id=ctx.id,
        mode="legal_pit",
        as_of="2021-01-01",
        profile=get_replay_profile("legal_pit"),
        plan=plan,
        corpus=_WeakrefableCorpus(),
        oracle_selector=None,
        replay_fold_state=plan.initial_state,
        capture_sinks=capture_sinks,
        signals=signals,
        build_full_products=True,
        strict_johto_temporal=True,
        replay_meta_out={},
        replay_print=lambda _message: None,
        debug_enabled=False,
        debug_log=lambda _label, _value: None,
    )
    with ExitStack() as stack:
        for name in (
            "get_consolidated_oracle_absent_repeal_target_versions",
            "get_consolidated_oracle_reflected_section_original_versions",
            "get_consolidated_oracle_single_future_repeal_overlay_versions",
        ):
            stack.enter_context(patch.object(assembly_module, name, return_value=set()))
        products = assemble_replay_products(request)

    assert any(
        issue.kind == "temporal_operation_selector_unmatched"
        for issue in products.materialization_issues
    )
    assembly_findings = [
        finding
        for finding in signals.findings
        if finding.kind == "TIME.TIMELINE_EXECUTION_ISSUE"
    ]
    assert assembly_findings
    replay_result = ReplayResult(
        ctx=ctx,
        products=products,
        findings=tuple(signals.findings),
    )
    facade = compile_fi_facade_from_replay(
        parent_id=ctx.id,
        replay_result=replay_result,
        replay_mode="legal_pit",
        compile_mode="quirks",
        compiled_ops=[],
        replay_meta={},
        canonical_ops=[],
        failed_ops=[],
    )
    facade_findings = [
        finding
        for finding in facade.finding_ledger
        if finding.kind == "TIME.TIMELINE_EXECUTION_ISSUE"
    ]
    assert facade_findings
    assert facade.verdict is not None
    assert "TIME.TIMELINE_EXECUTION_ISSUE" in facade.verdict.barrier_codes

    stage = products.materialization_stage
    assert stage is not None
    assert stage.coverage.violation > 0
    assert stage.has_blocking_residual()
    with pytest.raises(BundleSelfCheckError):
        _require_clean_materialization_stage(stage)


def drill_renumber_destination_payload_root_mismatch_timeline_issue() -> None:
    """Misbound renumber payload reaches its exact blocking finding surface."""
    from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_results import timeline_issues_to_findings

    source = LegalAddress(path=(("section", "27f"),))
    destination = LegalAddress(path=(("section", "27g"),))
    op_source = OperationSource(
        statute_id="guard-liveness/renumber-payload-root",
        enacted="2003-06-06",
        effective="2003-09-01",
    )
    base = IRStatute(
        statute_id="guard-liveness/renumber-payload-root",
        title="renumber payload root",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="27f", text="source"),),
        ),
    )
    result = compile_timelines_ex(
        base,
        [
            LegalOperation(
                op_id="misbound-renumber-payload",
                sequence=1,
                action=StructuralAction.RENUMBER,
                target=source,
                destination=destination,
                payload=IRNode(kind=IRNodeKind.SECTION, label="27h", text="must not land"),
                group_id="guard-liveness:renumber-payload-root",
                source=op_source,
            )
        ],
        base_date="1999-09-01",
        temporal_events=(
            TemporalEvent(
                event_id="guard-liveness:renumber-payload-root:commence",
                group_id="guard-liveness:renumber-payload-root",
                kind="commence",
                effective="2003-09-01",
                activation_rule=ActivationRule(
                    kind="fixed_date",
                    effective_date="2003-09-01",
                ),
                scope=TemporalScope(
                    target_statute=base.statute_id,
                    exact_addresses=(source, destination),
                ),
                source=op_source,
            ),
        ),
    )
    findings = list(timeline_issues_to_findings(result.issues))
    hits = [
        finding
        for finding in findings
        if finding.kind == "TIME.RENUMBER_DESTINATION_PAYLOAD_ROOT_MISMATCH"
    ]
    assert len(hits) == 1
    assert hits[0].role == "violation"
    assert hits[0].blocking is True
    assert "payload root" in str(hits[0].detail["message"])
    assert (
        "TIME.RENUMBER_DESTINATION_PAYLOAD_ROOT_MISMATCH"
        in _verdict_barrier_codes_from_findings(findings=findings)
    )


def drill_compile_value_unavailable_from_absent_phase_output() -> None:
    """Absent PhaseResult.output reaches COMPILE.VALUE_UNAVAILABLE on the dossier.

    Production lane: ``CompileDossier.from_phase_result`` refuses to mint an
    empty successful bundle when compiler output is missing; the public
    processing status is ``blocked`` with the exact barrier code.
    """
    from lawvm.core.compile_facade import CompileDossier

    facade = CompileDossier.from_phase_result(
        PhaseResult(output=None),
        replay_mode="legal_pit",
    )
    hits = [
        finding
        for finding in facade.finding_ledger
        if finding.kind == "COMPILE.VALUE_UNAVAILABLE"
    ]
    assert len(hits) == 1
    assert hits[0].blocking is True
    assert hits[0].role == "obligation"
    assert facade.value_availability == "unavailable"
    status = facade.processing_status()
    assert status.kind == "blocked"
    assert "COMPILE.VALUE_UNAVAILABLE" in status.blockers
    assert "COMPILE.VALUE_UNAVAILABLE" in _verdict_barrier_codes_from_findings(
        findings=list(facade.finding_ledger)
    )


def drill_atomic_subsection_relabel_wave_blocked_apply_lane() -> None:
    """Atomic-wave preflight denial reaches the real per-op apply emitter."""
    from lawvm.core.provenance import OperationSource
    from lawvm.finland.apply_resolved_op import (
        ApplyResolvedOpRequest,
        ApplyResolvedOpSinks,
        apply_resolved_op_with_audit,
    )
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.relabel_identity import (
        AtomicSubsectionWaveBlock,
        AtomicSubsectionWaveFailureCode,
    )

    target = LegalAddress(
        path=(
            ("chapter", "1"),
            ("section", "3"),
            ("subsection", "3"),
        )
    )
    destination = LegalAddress(
        path=(
            ("chapter", "1"),
            ("section", "3"),
            ("subsection", "4"),
        )
    )
    legal_op = LegalOperation(
        op_id="guard-atomic-wave-member",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=target,
        destination=destination,
        source=OperationSource(
            statute_id="2023/1173",
            effective="2023-12-29",
            raw_text="jolloin 3 momentti siirtyy 4 momentiksi",
        ),
    )
    compatibility_op = AmendmentOp(
        op_id=legal_op.op_id,
        op_type=OpType.RENUMBER,
        target_section="3",
        target_paragraph=3,
        source_statute="2023/1173",
        lo=legal_op,
    )
    rop = ResolvedOp.from_amendment_op(
        compatibility_op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter="1",
        target_address=target,
        destination_address=destination,
    )
    body = IRNode(kind=IRNodeKind.BODY)
    findings: list[Finding] = []
    result = apply_resolved_op_with_audit(
        ApplyResolvedOpRequest(
            state=ReplayState(ir=body),
            ctx=StatuteContext(
                id="guard-liveness/atomic-wave",
                title="Atomic wave",
                base_ir=body,
                base_xml_bytes=b"<body/>",
            ),
            rop=rop,
            amendment_id="2023/1173",
            replay_mode="legal_pit",
            atomic_subsection_wave_block=AtomicSubsectionWaveBlock(
                wave_id="guard-wave",
                parent_path=target.path[:-1],
                member_op_ids=(legal_op.op_id,),
                failure_code=(
                    AtomicSubsectionWaveFailureCode.EXACT_PARENT_MISSING
                ),
                reason="exact parent missing",
            ),
        ),
        ApplyResolvedOpSinks(findings_out=findings),
    )

    assert result.state.ir == body
    assert result.disposition == "APPLY_FAILED"
    emitted = [
        finding
        for finding in findings
        if finding.kind == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
    ]
    assert len(emitted) == 1
    assert emitted[0].blocking
    assert (
        "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
        in _verdict_barrier_codes_from_findings(findings=emitted)
    )


def drill_fold_timeline_authority_residual_product_projection() -> None:
    """Fold-only state remains residual evidence through product projection."""
    from lawvm.finland.replay_product_projection import (
        ReplayProductProjectionRequest,
        project_replay_products,
    )
    from lawvm.finland.replay_products import build_replay_products

    base = IRNode(kind=IRNodeKind.BODY)
    fold = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="fold only"),),
    )
    ctx = StatuteContext(
        id="guard-liveness/fold-timeline-residual",
        title="Fold timeline residual",
        base_ir=base,
        base_xml_bytes=b"<body/>",
    )
    products = build_replay_products(
        ctx=ctx,
        statute_id=ctx.id,
        replay_fold_state=ReplayState(ir=fold),
        lo_ops_out=[],
        as_of="2021-01-01",
    )
    assert products.fold_timeline_authority_residuals
    findings: list[Finding] = []
    project_replay_products(
        ReplayProductProjectionRequest(
            ctx=ctx,
            products=products,
            parent_id=ctx.id,
            replay_findings=findings,
            replay_meta_out={},
            replay_print=lambda _message: None,
            debug_enabled=False,
            debug_log=lambda _label, _value: None,
        )
    )

    emitted = [
        finding
        for finding in findings
        if finding.kind == "REPLAY.FOLD_TIMELINE_AUTHORITY_RESIDUAL"
    ]
    assert emitted
    assert all(finding.blocking for finding in emitted)
    assert (
        "REPLAY.FOLD_TIMELINE_AUTHORITY_RESIDUAL"
        in _verdict_barrier_codes_from_findings(findings=emitted)
    )


def drill_kumotaan_live_unique_scope_strict_rejected() -> None:
    """Strict replay withholds an unscoped live-unique repeal before mutation."""

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="still live"),),
    )
    body = IRNode(kind=IRNodeKind.BODY, children=(section,))
    state = ReplayState(ir=body)
    findings: list[Finding] = []
    result = _apply_uncovered_kumotaan_typed(
        KumotaanRecoveryRequest(
            state=state,
            ctx=StatuteContext(
                id="guard-liveness/kumotaan-strict",
                title="Kumotaan strict drill",
                base_ir=body,
                base_xml_bytes=b"<body/>",
            ),
            ops=[],
            johto="Tällä lailla kumotaan 9 §.",
            amendment_id="2099/57",
            strict_profile=_DRILL_STRICT_PROFILE,
        ),
        KumotaanRecoverySinks(findings_out=findings),
    )
    emitted = [
        finding
        for finding in findings
        if finding.kind
        == "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE_STRICT_REJECTED"
    ]
    assert result.state.ir == state.ir
    assert emitted and emitted[0].blocking
    assert (
        "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE_STRICT_REJECTED"
        in _verdict_barrier_codes_from_findings(findings=emitted)
    )


def drill_kumotaan_live_unique_scope_observation() -> None:
    """Default replay records the inferred scope while applying the repeal."""

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="still live"),),
    )
    body = IRNode(kind=IRNodeKind.BODY, children=(section,))
    findings: list[Finding] = []
    result = _apply_uncovered_kumotaan_typed(
        KumotaanRecoveryRequest(
            state=ReplayState(ir=body),
            ctx=StatuteContext(
                id="guard-liveness/kumotaan-observation",
                title="Kumotaan observation drill",
                base_ir=body,
                base_xml_bytes=b"<body/>",
            ),
            ops=[],
            johto="Tällä lailla kumotaan 9 §.",
            amendment_id="2099/56",
        ),
        KumotaanRecoverySinks(findings_out=findings),
    )
    emitted = [
        finding
        for finding in findings
        if finding.kind == "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE"
    ]
    landed = result.state.find_section("9")
    assert landed is not None
    assert landed.attrs.get("lawvm_repeal_placeholder") == "1"
    assert emitted and not emitted[0].blocking


def drill_kumotaan_source_date_invalid() -> None:
    """The production recovery gate rejects a non-ISO source date."""

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="9",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="still live"),),
    )
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(section,),
            ),
        ),
    )
    state = ReplayState(ir=body)
    findings: list[Finding] = []
    result = _apply_uncovered_kumotaan_typed(
        KumotaanRecoveryRequest(
            state=state,
            ctx=StatuteContext(
                id="guard-liveness/kumotaan-date",
                title="Kumotaan date drill",
                base_ir=body,
                base_xml_bytes=b"<body/>",
            ),
            ops=[],
            johto="Tällä lailla kumotaan lain 1 luvun 9 §.",
            amendment_id="2099/58",
            op_source=OperationSource(
                statute_id="2099/58",
                enacted="not-an-iso-date",
                effective="2099-01-01",
            ),
        ),
        KumotaanRecoverySinks(findings_out=findings),
    )
    emitted = [
        finding
        for finding in findings
        if finding.kind == "APPLY.KUMOTAAN_SOURCE_DATE_INVALID"
    ]
    assert result.state.ir == state.ir
    assert emitted and emitted[0].blocking
    assert (
        "APPLY.KUMOTAAN_SOURCE_DATE_INVALID"
        in _verdict_barrier_codes_from_findings(findings=emitted)
    )


def drill_timeline_candidate_identity_unresolved() -> None:
    """The canonical publication gate withholds the complete invalid ledger."""

    candidates = (
        LegalOperation(
            op_id="",
            sequence=0,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "1"),)),
        ),
        LegalOperation(
            op_id="duplicate",
            sequence=1,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "2"),)),
        ),
        LegalOperation(
            op_id="duplicate",
            sequence=2,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", "3"),)),
        ),
    )
    admission = admit_final_timeline_candidates(
        candidates,
        amendment_id="2099/59",
    )
    assert admission.accepted_items == ()
    assert tuple(row.item for row in admission.rejected_items) == candidates
    emitted = list(admission.findings)
    assert emitted and emitted[0].blocking
    assert (
        "TIME.CANDIDATE_IDENTITY_UNRESOLVED"
        in _verdict_barrier_codes_from_findings(findings=emitted)
    )


def drill_receipt_totality_required_apply_lane() -> None:
    """The canonical seam rolls back a write whose required receipt vanished."""
    from unittest.mock import patch

    import lawvm.core.apply_seam as apply_seam_module
    from lawvm.core.apply_seam import ApplyProfile, MaterializeResult, apply_op

    before = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="before"),
        ),
    )
    after = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="after"),
        ),
    )
    op = LegalOperation(
        op_id="guard-liveness/missing-receipt",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=after.children[0],
        source=OperationSource(statute_id="2099/60"),
    )
    profile = ApplyProfile[IRNode](
        jurisdiction="guard_liveness",
        materializer=lambda _state, _op: MaterializeResult(new_state=after),
        boundary_mode="off",
        emit_receipts=True,
        emit_coverage=False,
    )

    with patch.object(
        apply_seam_module,
        "_synthesize_receipt",
        lambda *_args, **_kwargs: None,
    ):
        applied = apply_op(
            before,
            op,
            provenance=op.source,
            profile=profile,
            source_statute="2099/60",
        )

    emitted = [
        finding
        for finding in applied.findings
        if isinstance(finding, Finding)
        and finding.kind == "APPLY.RECEIPT_TOTALITY_REQUIRED"
    ]
    assert applied.new_state is before
    assert applied.applied is False
    assert emitted and emitted[0].blocking
    assert (
        "APPLY.RECEIPT_TOTALITY_REQUIRED"
        in _verdict_barrier_codes_from_findings(findings=emitted)
    )


def drill_phase_local_admission_required_apply_lane() -> None:
    """The canonical seam rejects a write without exact-state admission."""
    from lawvm.core.apply_seam import (
        ApplyProfile,
        MaterializeResult,
        apply_op,
    )

    before = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="before"),),
    )
    after = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="after"),),
    )
    op = LegalOperation(
        op_id="guard-liveness/missing-admission",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=after.children[0],
        source=OperationSource(statute_id="2099/61"),
    )
    profile = ApplyProfile[IRNode](
        jurisdiction="guard_liveness",
        materializer=lambda _state, _op: MaterializeResult(new_state=after),
        boundary_mode="off",
        emit_receipts=False,
        emit_coverage=False,
        phase_local_admission_mode="block",
    )
    applied = apply_op(
        before,
        op,
        provenance=op.source,
        profile=profile,
        source_statute="2099/61",
    )
    emitted = [
        finding
        for finding in applied.findings
        if isinstance(finding, Finding)
        and finding.kind == "APPLY.PHASE_LOCAL_ADMISSION_REQUIRED"
    ]
    assert applied.new_state is before
    assert applied.applied is False
    assert emitted and emitted[0].blocking
    assert "APPLY.PHASE_LOCAL_ADMISSION_REQUIRED" in _verdict_barrier_codes_from_findings(
        findings=emitted
    )


def drill_operation_closure_required_apply_lane() -> None:
    """The production apply seam blocks an operation before materialization."""

    from lawvm.core.apply_seam import ApplyProfile, MaterializeResult, apply_op

    before = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="before"),),
    )
    operation = LegalOperation(
        op_id="guard-liveness/operation-closure",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(
            statute_id="2099/operation-closure",
            raw_text="replace section 1",
        ),
    )
    materialized = False

    def must_not_run(_state: IRNode, _op: LegalOperation) -> MaterializeResult[IRNode]:
        nonlocal materialized
        materialized = True
        return MaterializeResult(new_state=before)

    result = apply_op(
        before,
        operation,
        provenance=operation.source,
        profile=ApplyProfile(
            jurisdiction="guard_liveness",
            materializer=must_not_run,
            boundary_mode="off",
            closure_mode="block",
            emit_receipts=True,
            emit_coverage=False,
        ),
        source_statute="2099/operation-closure",
    )
    emitted = [
        finding
        for finding in result.findings
        if isinstance(finding, Finding)
        and finding.kind == "APPLY.OPERATION_CLOSURE_REQUIRED"
    ]
    assert materialized is False
    assert result.new_state is before
    assert result.applied is False
    assert result.operation_closure.is_blocked()
    assert emitted and emitted[0].blocking
    assert "APPLY.OPERATION_CLOSURE_REQUIRED" in _verdict_barrier_codes_from_findings(
        findings=emitted
    )


def drill_operation_footprint_required_apply_lane() -> None:
    """The production apply seam blocks an undeclared sibling tree write."""

    from lawvm.core import tree_ops
    from lawvm.core.apply_seam import ApplyProfile, MaterializeResult, apply_op

    before = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="before"),
            IRNode(kind=IRNodeKind.SECTION, label="2", text="untouched"),
        ),
    )
    replacement = IRNode(kind=IRNodeKind.SECTION, label="1", text="after")
    operation = LegalOperation(
        op_id="guard-liveness/operation-footprint",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=replacement,
        source=OperationSource(
            statute_id="2099/operation-footprint",
            raw_text="replace section 1",
        ),
    )

    def writes_sibling(state: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
        path = tree_ops.find(state, "section", op.target.leaf_label())
        assert path is not None
        assert op.payload is not None
        replaced = tree_ops.replace_at(state, path, op.payload)
        return MaterializeResult(
            new_state=IRNode(
                kind=replaced.kind,
                label=replaced.label,
                text=replaced.text,
                attrs=replaced.attrs,
                children=replaced.children[:-1]
                + (IRNode(kind=IRNodeKind.SECTION, label="2", text="illegal"),),
            )
        )

    result = apply_op(
        before,
        operation,
        provenance=operation.source,
        profile=ApplyProfile(
            jurisdiction="guard_liveness",
            materializer=writes_sibling,
            boundary_mode="off",
            footprint_mode="block",
            emit_receipts=True,
            emit_coverage=False,
        ),
        source_statute="2099/operation-footprint",
    )
    emitted = [
        finding
        for finding in result.findings
        if isinstance(finding, Finding)
        and finding.kind == "APPLY.OPERATION_FOOTPRINT_REQUIRED"
    ]
    assert result.new_state is before
    assert result.applied is False
    assert emitted and emitted[0].blocking
    assert "APPLY.OPERATION_FOOTPRINT_REQUIRED" in _verdict_barrier_codes_from_findings(
        findings=emitted
    )


def drill_expression_source_missing_replay_lane() -> None:
    """A missing SV expression reaches the production source-gap guard."""

    corpus = get_corpus_store()
    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV,
        allow_missing_payload_source=True,
    )
    try:
        lane.source_pair(require_expression_source_reader(corpus), "2026/480")
    except ExpressionLaneSourceMissing as exc:
        assert exc.language is FinlandExpressionLanguage.SV
    else:
        pytest.skip("the local corpus contains the Swedish 2026/480 expression")

    result = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2004/301",
            mode="legal_pit",
            as_of="2026-02-01",
            corpus=corpus,
            quiet=True,
            build_full_products=True,
            expression_lane=lane,
        )
    )
    hits = [
        finding
        for finding in result.findings
        if finding.kind == "SOURCE.EXPRESSION_SOURCE_MISSING"
        and finding.source_statute == "2026/480"
        and finding.detail.get("code") == "SV_SOURCE_MISSING"
    ]
    assert hits and all(finding.blocking for finding in hits)


def drill_uk_replay_text_patch_preimage_drift() -> None:
    """uk_replay_text_patch_preimage_drift reaches the UK replay adjudication sink.

    Production lane: ``UKReplayExecutor.apply_op`` applies real text patches and,
    when a later same-target patch misses because an earlier patch changed the
    preimage, classifies the miss via ``classify_uk_replay_text_miss`` and appends
    through ``_append_uk_replay_adjudication``. The drill asserts the blocking
    adjudication reaches the corpus evidence projection
    (``adjudication_finding_evidence_rows``).
    """
    from lawvm.core.adjudication_evidence import adjudication_finding_evidence_rows
    from lawvm.uk_legislation.source_adjudication import classify_uk_replay_adjudication_bucket

    adjudications: list[CompileAdjudication] = []
    statute = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Alpha old Beta"),),
        ),
        supplements=(),
    )
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    source = OperationSource(statute_id="ukpga/2026/1", title="Amending Act")
    target = LegalAddress(path=(("section", "1"),))

    executor.apply_op(
        LegalOperation(
            op_id="uk_guard_liveness_text_replace_first",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="new",
            ),
            source=source,
        )
    )
    executor.apply_op(
        LegalOperation(
            op_id="uk_guard_liveness_text_replace_preimage_drift",
            sequence=2,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text="old", occurrence=0),
                replacement="other",
            ),
            source=source,
        )
    )

    hits = [adj for adj in adjudications if adj.kind == "uk_replay_text_patch_preimage_drift"]
    assert len(hits) == 1, (
        "same-target text patch preimage drift did not reach the UK replay adjudication sink"
    )
    adjudication = hits[0]
    assert adjudication.blocking is True
    assert adjudication.detail["blocking"] is True
    assert adjudication.detail["strict_disposition"] == "block"
    assert adjudication.detail["prior_same_target_text_patch_count"] == 1
    assert classify_uk_replay_adjudication_bucket(adjudication.kind) == "text_surface"

    evidence_rows = adjudication_finding_evidence_rows(
        hits,
        frontend_id="uk",
        base_id="ukpga/2000/1",
        as_of="2026-05-12",
    )
    assert len(evidence_rows) == 1
    assert evidence_rows[0].family == "uk_replay_text_patch_preimage_drift"
    assert evidence_rows[0].blocking is True
    assert evidence_rows[0].strict_disposition == "block"


def drill_unexpected_phase_failure_named_swallow_corpus_locators() -> None:
    """Archive IO failure reaches the caller findings sink via ``named_swallow``.

    Production lane: ``list_cached_consolidated_locators`` routes archive
    ``locators`` failures through ``swallow_call`` (``lawvm.core.named_swallow``)
    so a typed ``UNEXPECTED_PHASE_FAILURE`` lands in ``findings_out`` when the
    caller plumbs an audit-trail sink — not a silent ``[]`` default.
    """

    class _BoomArchive:
        def locators(self, pattern: str) -> list[str]:
            raise RuntimeError("guard-liveness archive locator probe sentinel")

    findings: list[Finding] = []
    result = list_cached_consolidated_locators(
        _BoomArchive(),
        sid="guard-liveness/1",
        findings_out=findings,
    )
    assert result == []
    hits = [finding for finding in findings if finding.kind == NAMED_SWALLOW_FINDING_KIND]
    assert len(hits) == 1, (
        "named_swallow corpus locator lane did not surface UNEXPECTED_PHASE_FAILURE "
        "on the caller findings sink"
    )
    finding = hits[0]
    assert finding.blocking is True
    assert finding.detail["rule_id"] == "fi_corpus_list_cached_consolidated_locators"
    assert finding.detail["exception_type"] == "RuntimeError"
    assert finding.detail["exception_message"] == "guard-liveness archive locator probe sentinel"
    assert finding.detail["jurisdiction"] == "fi"
    assert finding.detail["source_artifact"] == "guard-liveness/1"
    assert "glob pattern=" in finding.detail["clause_text"]


def drill_expression_pair_contradiction_acquisition() -> None:
    """SOURCE.EXPRESSION_PAIR_CONTRADICTION fires from ProcessAcquisitionContext.acquire.

    Production lane: a FI/SV expression pair whose operation text names a section
    absent from the payload expression reaches
    ``_record_expression_pair_finding`` and surfaces the blocking contradiction on
    the process finding ledger.
    """
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    operation_bytes = (
        b"<akomaNtoso><act><body><section><num>12</num></section></body></act>"
        b"</akomaNtoso>"
    )
    payload_bytes = (
        b"<akomaNtoso><act><formula name=\"enactingClause\">"
        b"<p>\xc3\xa4ndras 12 \xc2\xa7</p></formula>"
        b"<body></body></act></akomaNtoso>"
    )
    pair = lane.source_pair_from_bytes(
        "1974/911",
        operation_bytes=operation_bytes,
        payload_bytes=payload_bytes,
    )
    assert pair.missing_payload_section_labels == ("12",)
    recorder = ProcessFindingRecorder(process_findings=[])
    ProcessAcquisitionContext(
        amendment_id="1974/911",
        parent_id="1974/1",
        parent_title="",
        parent_issue_date="1974-01-01",
        xml_bytes=operation_bytes,
        strict_profile=None,
        processed_amendment_titles={},
        effect_relation_signals=[],
        finding_recorder=recorder,
        record_finding=recorder.record,
        replay_print=lambda _message: None,
        tree_title=lambda _tree: "",
        amendment_lacks_operative_structure=lambda _tree: (False, []),
        expression_source_pair=pair,
    ).acquire()
    hits = [
        finding
        for finding in recorder.process_findings
        if finding.kind == "SOURCE.EXPRESSION_PAIR_CONTRADICTION"
        and finding.source_statute == "1974/911"
    ]
    assert hits, (
        "paired FI/SV section-coverage contradiction did not surface "
        "SOURCE.EXPRESSION_PAIR_CONTRADICTION on the process finding ledger"
    )
    assert all(finding.blocking for finding in hits)
    assert hits[0].detail.get("missing_payload_section_labels") == ("12",)


def drill_expression_base_pair_contradiction_replay_lane() -> None:
    """SOURCE.EXPRESSION_BASE_PAIR_CONTRADICTION fires from execute_replay_plan.

    Production lane: when ``ReplayPlan.base_expression_source_pair`` carries
    missing payload section labels, ``execute_replay_plan`` projects the blocking
    contradiction onto the replay finding ledger during base source acquisition.
    Cousin of ``drill_expression_pair_contradiction_acquisition`` /
    ``ProcessAcquisitionContext.expression_source_pair``.
    """
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    operation_bytes = (
        b"<akomaNtoso><act><body><section><num>12</num></section></body></act>"
        b"</akomaNtoso>"
    )
    payload_bytes = (
        b"<akomaNtoso><act><formula name=\"enactingClause\">"
        b"<p>\xc3\xa4ndras 12 \xc2\xa7</p></formula>"
        b"<body></body></act></akomaNtoso>"
    )
    pair = lane.source_pair_from_bytes(
        "1974/911",
        operation_bytes=operation_bytes,
        payload_bytes=payload_bytes,
    )
    assert pair.missing_payload_section_labels == ("12",)

    plan = ReplayPlan(
        parent_id="1974/911",
        replay_mode="legal_pit",
        replay_profile=ReplayProfile(
            mode="legal_pit",
            synthesize_repeal_placeholders=False,
            replace_same_numbered_section_insert=False,
            replace_same_numbered_container_insert=False,
            normalize_replay_text=False,
        ),
        ctx=StatuteContext(
            id="1974/911",
            title="Base expression pair guard drill",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=operation_bytes,
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[],
        amendment_ids=[],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
        base_expression_source_pair=pair,
    )
    findings: list[Finding] = []

    def fail_process_muutoslaki(_request: Any, _sinks: Any) -> PhaseResult[ReplayState]:
        raise AssertionError("no amendments should be processed")

    execute_replay_plan(
        plan,
        corpus=cast(Any, object()),
        process_muutoslaki=fail_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=lambda ir: [],
        findings_out=findings,
    )

    hits = [
        finding
        for finding in findings
        if finding.kind == "SOURCE.EXPRESSION_BASE_PAIR_CONTRADICTION"
        and finding.source_statute == "1974/911"
    ]
    assert hits, (
        "base paired-expression contradiction did not surface "
        "SOURCE.EXPRESSION_BASE_PAIR_CONTRADICTION on the replay finding ledger"
    )
    assert all(finding.blocking for finding in hits)
    assert hits[0].detail.get("missing_payload_section_labels") == ("12",)
    assert hits[0].detail.get("source_role") == "base_statute_body_xml"


def drill_split_final_list_item_trailing_subsection_payload_elaboration() -> None:
    """ELAB.SPLIT_FINAL_LIST_ITEM_TRAILING_SUBSECTION reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` normalizes a whole-section
    payload whose final list item glues the next moment's leading sentence into
    the item tail (1994/1143 <- 1994/1477 / 17 § witness).
    """
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="17",
        target_chapter="4",
        target_part=None,
        live_node=None,
        parent_node=None,
        subsection_slots=(),
        live_subsections=(),
        subsection_by_label={},
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset(),
        ),
    )
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="17",
        target_chapter="4",
        source_statute="1994/1477",
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="17",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="17 §"),
            IRNode(kind=IRNodeKind.HEADING, text="Erityismyynti ja käyttölupa"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Tukkumyyjä saa myydä:"),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1)"),
                            IRNode(kind=IRNodeKind.CONTENT, text="etikan valmistukseen;"),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2)"),
                            IRNode(
                                kind=IRNodeKind.CONTENT,
                                text=(
                                    "apteekeille lääkintätarkoituksiin. "
                                    "Erityismyynti 1 momentin 1 kohdassa tarkoitettuun "
                                    "tarkoitukseen on sallittu käyttöluvalla."
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Tuotevalvontakeskus voi myöntää käyttöluvan luotettavalle hakijalle.",
                    ),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    normalized = got.muutos_ir
    assert normalized is not None
    subsections = [child for child in normalized.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1", "2", "3"]
    assert "apteekeille lääkintätarkoituksiin." in irnode_to_text(subsections[0])
    assert "Erityismyynti 1 momentin" not in irnode_to_text(subsections[0])
    assert "Erityismyynti 1 momentin" in irnode_to_text(subsections[1])
    assert "Tuotevalvontakeskus voi myöntää" in irnode_to_text(subsections[2])
    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.SPLIT_FINAL_LIST_ITEM_TRAILING_SUBSECTION"
    ]
    assert hits, (
        "whole-section payload with glued final list-item tail did not surface "
        "ELAB.SPLIT_FINAL_LIST_ITEM_TRAILING_SUBSECTION on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail["inserted_subsection_label"] == "2"
    assert detail["shifted_subsection_count"] == 1


def drill_split_single_target_subsection_carried_live_tail_payload_elaboration() -> None:
    """ELAB.SPLIT_SINGLE_TARGET_SUBSECTION_CARRIED_LIVE_TAIL reaches payload elaboration.

    Production lane: ``elaborate_payload_against_live`` splits a single-target
    sparse subsection whose amendment text accidentally carries trailing live
    subsection content (witness:
    ``test_normalize_group_payload_splits_single_target_carried_live_tail``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Tietosuojavaltuutetun nimittää tasavallan presidentti "
                            "valtioneuvoston esityksestä."
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Tietosuojavaltuutetuksi nimitetty vapautuu hoitamasta muuta virkaa "
                            "tai tointa siksi ajaksi, jonka hän toimii tietosuojavaltuutettuna."
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Tietosuojavaltuutetusta ja toimistosta säädetään asetuksella.",
                    ),
                ),
            ),
        ),
    )
    live_subsections = tuple(
        child for child in live_sec.children if child.kind is IRNodeKind.SUBSECTION
    )
    subsection_by_label = {
        str(child.label): child for child in live_subsections if child.label
    }
    subsection_slots = tuple(
        _make_subsection_slot(index + 1, subsection)
        for index, subsection in enumerate(live_subsections)
    )
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="6",
        target_chapter=None,
        target_part=None,
        live_node=live_sec,
        parent_node=None,
        subsection_slots=subsection_slots,
        live_subsections=live_subsections,
        subsection_by_label=subsection_by_label,
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset({"6"}),
        ),
    )
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="6",
        target_paragraph=1,
    )
    carried_second = irnode_to_text(live_sec.children[1])
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="6 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Tietosuojavaltuutetun nimittää valtioneuvosto virkaa haettavaksi "
                            f"julistamatta määräajaksi. {carried_second}"
                        ),
                    ),
                ),
            ),
            IRNode(kind=IRNodeKind.OMISSION),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    normalized = got.muutos_ir
    assert normalized is not None
    target_sub = next(
        child
        for child in normalized.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    target_text = irnode_to_text(target_sub)
    assert "valtioneuvosto virkaa haettavaksi" in target_text
    assert carried_second not in target_text
    assert got.subsec_map[id(got.group_ops[0])] is target_sub
    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.SPLIT_SINGLE_TARGET_SUBSECTION_CARRIED_LIVE_TAIL"
    ]
    assert hits, (
        "single-target sparse subsection with carried live tail did not surface "
        "ELAB.SPLIT_SINGLE_TARGET_SUBSECTION_CARRIED_LIVE_TAIL on the payload "
        "elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail["target_subsection"] == "1"
    assert detail["first_carried_subsection"] == "2"


def drill_drop_item_replaces_missing_payload_elaboration() -> None:
    """ELAB.DROP_ITEM_REPLACES_MISSING reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` drops item-level REPLACE
    ops whose targets are absent from a sparse subsection payload while retaining
    sibling item replaces that have amendment bodies (1985/336 <- witness in
    ``test_normalize_group_payload_drops_sparse_item_replace_without_amendment_body``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="2 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Tässä laissa tarkoitetaan:"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="4"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="12"),
                ),
            ),
        ),
    )
    live_subsections = tuple(
        child for child in live_sec.children if child.kind is IRNodeKind.SUBSECTION
    )
    subsection_by_label = {
        str(child.label): child
        for child in live_subsections
        if child.label
    }
    item_index: dict[tuple[int, str], IRNode] = {}
    for ordinal, subsection in enumerate(live_subsections, start=1):
        for grandchild in subsection.children:
            if grandchild.kind is IRNodeKind.PARAGRAPH and grandchild.label:
                item_index[(ordinal, grandchild.label)] = grandchild
    subsection_slots = tuple(
        _make_subsection_slot(index + 1, subsection)
        for index, subsection in enumerate(live_subsections)
    )
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_part=None,
        live_node=live_sec,
        parent_node=None,
        subsection_slots=subsection_slots,
        live_subsections=live_subsections,
        subsection_by_label=subsection_by_label,
        item_index=item_index,
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset({"2"}),
        ),
    )
    op_missing = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="2",
        target_paragraph=1,
        target_item="4",
    )
    op_present = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="2",
        target_paragraph=1,
        target_item="12",
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="2 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Tässä laissa tarkoitetaan:"),
                    IRNode(kind=IRNodeKind.OMISSION),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="12"),
                    IRNode(kind=IRNodeKind.OMISSION),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op_missing, op_present], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.DROP_ITEM_REPLACES_MISSING"
    ]
    assert hits, (
        "sparse subsection payload with missing item-replace body did not surface "
        "ELAB.DROP_ITEM_REPLACES_MISSING on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("dropped_targets") == ["2 § 1 mom 4 kohta"]
    rejected = [
        failed
        for failed in got.rejected_ops
        if getattr(failed, "reason", None) == "ELAB.DROP_ITEM_REPLACES_MISSING"
    ]
    assert rejected, (
        "missing sparse item-replace did not reject the op with "
        "ELAB.DROP_ITEM_REPLACES_MISSING"
    )


def drill_normalize_item_like_target_payload_elaboration() -> None:
    """ELAB.NORMALIZE_ITEM_LIKE_TARGET reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` rewrites a mis-targeted
    subsection label that should bind as an item when the amendment payload
    carries item-shaped content (witness:
    ``test_elaborate_payload_against_live_observes_item_like_target_rewrite``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
                ),
            ),
        ),
    )
    live_subsections = tuple(
        child for child in live_sec.children if child.kind is IRNodeKind.SUBSECTION
    )
    subsection_by_label = {
        str(child.label): child
        for child in live_subsections
        if child.label
    }
    item_index: dict[tuple[int, str], IRNode] = {}
    for ordinal, subsection in enumerate(live_subsections, start=1):
        for grandchild in subsection.children:
            if grandchild.kind is IRNodeKind.PARAGRAPH and grandchild.label:
                item_index[(ordinal, grandchild.label)] = grandchild
    subsection_slots = tuple(
        _make_subsection_slot(index + 1, subsection)
        for index, subsection in enumerate(live_subsections)
    )
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="2",
        target_chapter=None,
        target_part=None,
        live_node=live_sec,
        parent_node=None,
        subsection_slots=subsection_slots,
        live_subsections=live_subsections,
        subsection_by_label=subsection_by_label,
        item_index=item_index,
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset(),
        ),
    )
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="2",
        target_paragraph=10,
        lo=LegalOperation(
            op_id="t1",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"), ("subsection", "10"))),
        ),
    )
    amend_sub = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="10) uusi kohta"),),
    )
    muutos_ir = IRNode(kind=IRNodeKind.SECTION, label="2", children=(amend_sub,))

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.NORMALIZE_ITEM_LIKE_TARGET"
    ]
    assert hits, (
        "item-like subsection mis-target did not surface "
        "ELAB.NORMALIZE_ITEM_LIKE_TARGET on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("rewrite_count") == 1
    assert detail["rewrites"][0]["target_item"] == "10"


def drill_rebase_item_target_to_sparse_slot_label_payload_elaboration() -> None:
    """ELAB.REBASE_ITEM_TARGET_TO_SPARSE_SLOT_LABEL reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` rebases a mis-targeted
    item replace onto the sparse slot label after item-like normalization
    (witness:
    ``test_elaborate_payload_against_live_observes_item_like_target_rewrite``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("2", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="2",
        target_paragraph=10,
        lo=LegalOperation(
            op_id="t1",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"), ("subsection", "10"))),
        ),
    )
    amend_sub = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="10) uusi kohta"),),
    )
    muutos_ir = IRNode(kind=IRNodeKind.SECTION, label="2", children=(amend_sub,))

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.REBASE_ITEM_TARGET_TO_SPARSE_SLOT_LABEL"
    ]
    assert hits, (
        "item-like sparse replace did not surface "
        "ELAB.REBASE_ITEM_TARGET_TO_SPARSE_SLOT_LABEL on the payload elaboration ledger"
    )
    assert hits[0].detail is not None


def drill_rebase_sparse_stale_predecessor_payload_elaboration() -> None:
    """ELAB.REBASE_SPARSE_STALE_PREDECESSOR reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` rebases a sparse replace
    from a stale predecessor slot when the payload label matches a higher moment
    (witness:
    ``test_payload_normalize_rebases_sparse_replace_from_stale_predecessor_slot``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="3",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="ensimmainen"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="toinen"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Maatilatalouden kehittamisrahaston varoja kaytettaessa on erityisesti "
                            "edistettava aiempaa tukikautta koskevia tavoitteita."
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="4",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Rahaston varoja voidaan kayttaa maidon viitemaarien ostamiseen kansalliseen varantoon.",
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="5",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Valtioneuvosto voi vastikkeetta luovuttaa maatilatalouden kehittamisrahaston varoilla hankittua omaisuutta.",
                    ),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("3", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="3",
        target_paragraph=4,
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="3",
        children=(
            IRNode(kind=IRNodeKind.OMISSION),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="4",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Maatilatalouden kehittamisrahaston varoja kaytettaessa on erityisesti "
                            "edistettava rahoituskauden 2023-2027 tavoitteita."
                        ),
                    ),
                ),
            ),
            IRNode(kind=IRNodeKind.OMISSION),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.REBASE_SPARSE_STALE_PREDECESSOR"
    ]
    assert hits, (
        "stale-predecessor sparse replace did not surface "
        "ELAB.REBASE_SPARSE_STALE_PREDECESSOR on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("from_paragraph") == 4
    assert detail.get("to_paragraph") == 3
    assert detail.get("predecessor_label") == "3"
    assert detail.get("nominal_label") == "4"


def drill_named_row_compound_expression_bridge_payload_elaboration() -> None:
    """ELAB.NAMED_ROW_COMPOUND_EXPRESSION_BRIDGE reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` bridges paired-expression
    compound named-row repeals through ``_rewrite_named_row_table_repeals`` when
    the amendment payload carries a hyphenated row anchor spanning live table rows
    (witness: ``test_named_row_repeal_bridges_paired_expression_compound_payload``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="10",
                        attrs={"row_anchor": "kemi"},
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="Kemi"),),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="11",
                        attrs={"row_anchor": "torneå"},
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="Torneå"),),
                    ),
                ),
            ),
        ),
    )
    live_subsections = tuple(
        child for child in live_sec.children if child.kind is IRNodeKind.SUBSECTION
    )
    subsection_by_label = {
        str(child.label): child
        for child in live_subsections
        if child.label
    }
    item_index: dict[tuple[int, str], IRNode] = {}
    row_anchor_index: dict[str, IRNode] = {}
    for ordinal, subsection in enumerate(live_subsections, start=1):
        for grandchild in subsection.children:
            if grandchild.kind is IRNodeKind.PARAGRAPH and grandchild.label:
                item_index[(ordinal, grandchild.label)] = grandchild
                row_anchor = grandchild.attrs.get("row_anchor", "")
                if row_anchor:
                    row_anchor_index[row_anchor] = grandchild
    subsection_slots = tuple(
        _make_subsection_slot(index + 1, subsection)
        for index, subsection in enumerate(live_subsections)
    )
    ctx = PayloadElaborationContext(
        target_unit_kind="section",
        target_norm="1",
        target_chapter=None,
        target_part=None,
        live_node=live_sec,
        parent_node=None,
        subsection_slots=subsection_slots,
        live_subsections=live_subsections,
        subsection_by_label=subsection_by_label,
        item_index=item_index,
        row_anchor_index=row_anchor_index,
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset({"1"}),
        ),
    )
    ops = [
        AmendmentOp(
            op_type=OpType.REPEAL,
            target_kind=TargetKind.SECTION,
            target_section="1",
            source_statute="2001/1172",
            named_row_targets=("tornion",),
        ),
        AmendmentOp(
            op_type=OpType.REPLACE,
            target_kind=TargetKind.SECTION,
            target_section="1",
            source_statute="2001/1172",
            named_row_targets=("kemin",),
        ),
    ]
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        attrs={"row_anchor": "kemi-torneå"},
                        children=(
                            IRNode(kind=IRNodeKind.CONTENT, text="Kemi–Torneå"),
                        ),
                    ),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, ops, muutos_ir, set())

    assert got.rejected_ops == ()
    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.NAMED_ROW_COMPOUND_EXPRESSION_BRIDGE"
    ]
    assert hits, (
        "paired-expression compound named-row repeal did not surface "
        "ELAB.NAMED_ROW_COMPOUND_EXPRESSION_BRIDGE on the payload elaboration ledger"
    )
    bridge = hits[0]
    assert bridge.detail is not None
    assert bridge.detail["rule_id"] == "fi.named_table_row_compound_expression_bridge.v1"
    assert bridge.detail["bridges"][0]["live_row_anchor"] == "torneå"


def _payload_elaboration_ctx_for_live_section(
    target_norm: str,
    live_sec: IRNode,
    *,
    target_chapter: str | None = None,
) -> PayloadElaborationContext:
    live_subsections = tuple(
        child for child in live_sec.children if child.kind is IRNodeKind.SUBSECTION
    )
    subsection_by_label = {
        str(child.label): child
        for child in live_subsections
        if child.label
    }
    item_index: dict[tuple[int, str], IRNode] = {}
    for ordinal, subsection in enumerate(live_subsections, start=1):
        for grandchild in subsection.children:
            if grandchild.kind is IRNodeKind.PARAGRAPH and grandchild.label:
                item_index[(ordinal, grandchild.label)] = grandchild
    subsection_slots = tuple(
        _make_subsection_slot(index + 1, subsection)
        for index, subsection in enumerate(live_subsections)
    )
    return PayloadElaborationContext(
        target_unit_kind="section",
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=None,
        live_node=live_sec,
        parent_node=None,
        subsection_slots=subsection_slots,
        live_subsections=live_subsections,
        subsection_by_label=subsection_by_label,
        item_index=item_index,
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset(),
        ),
    )


def drill_prune_carried_subsections_outside_target_moment_payload_elaboration() -> None:
    """ELAB.PRUNE_CARRIED_SUBSECTIONS_OUTSIDE_TARGET_MOMENT reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` prunes payload subsections
    carried outside the targeted moment when sibling item replaces bind inside one
    moment (witness:
    ``test_elaborate_payload_against_live_observes_pruned_carried_subsections``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="149",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="live 2"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="live 3"),),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("149", live_sec)
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="149",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="149 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="oikeus avata tekninen käyttöyhteys:"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="carried 2"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="carried 3"),),
            ),
        ),
    )
    ops = [
        AmendmentOp(
            op_type=OpType.REPLACE,
            target_kind=TargetKind.SECTION,
            target_section="149",
            target_paragraph=1,
        ),
        AmendmentOp(
            op_type=OpType.REPLACE,
            target_kind=TargetKind.SECTION,
            target_section="149",
            target_paragraph=1,
            target_item="2",
        ),
    ]

    got = elaborate_payload_against_live(ctx, ops, muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.PRUNE_CARRIED_SUBSECTIONS_OUTSIDE_TARGET_MOMENT"
    ]
    assert hits, (
        "payload with carried subsections outside the targeted moment did not surface "
        "ELAB.PRUNE_CARRIED_SUBSECTIONS_OUTSIDE_TARGET_MOMENT on the payload "
        "elaboration ledger"
    )
    assert hits[0].detail == {"removed_subsections": ["2", "3"]}


def drill_drop_redundant_item_ops_in_sparse_slot_payload_elaboration() -> None:
    """ELAB.DROP_REDUNDANT_ITEM_OPS_IN_SPARSE_SLOT reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` rejects redundant item-level
    ops when a sparse subsection slot already carries the same item from the plain
    replace (witness:
    ``test_normalize_group_payload_drops_redundant_item_op_when_plain_sparse_slot_already_carries_item``).
    """
    op_plain = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="20",
        target_paragraph=2,
    )
    op_item = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="20",
        target_paragraph=2,
        target_item="5a",
    )
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="20",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="20 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Liitteet:"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Liitteet:"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="5a"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Tail"),),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("20", live_sec)
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="20",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="20 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Liitteet:"),
                    IRNode(kind=IRNodeKind.OMISSION),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="5a"),
                    IRNode(kind=IRNodeKind.OMISSION),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op_plain, op_item], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.DROP_REDUNDANT_ITEM_OPS_IN_SPARSE_SLOT"
    ]
    assert hits, (
        "sparse slot with redundant item insert did not surface "
        "ELAB.DROP_REDUNDANT_ITEM_OPS_IN_SPARSE_SLOT on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("dropped_ops") == ["INSERT 20 § 2 mom 5a kohta"]
    rejected = [
        failed
        for failed in got.rejected_ops
        if getattr(failed, "reason", None) == "ELAB.DROP_REDUNDANT_ITEM_OPS_IN_SPARSE_SLOT"
    ]
    assert rejected, (
        "redundant sparse-slot item insert did not reject the op with "
        "ELAB.DROP_REDUNDANT_ITEM_OPS_IN_SPARSE_SLOT"
    )


def drill_split_sparse_omission_consecutive_payload_elaboration() -> None:
    """ELAB.SPLIT_SPARSE_OMISSION_CONSECUTIVE reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` splits consecutive sparse
    omission-backed replaces when live sentence anchors diverge (witness:
    ``test_normalize_group_payload_splits_sparse_replaces_on_changed_live_sentence_anchor``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="7",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Vanha ensimmäinen momentti."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Verotoimisto antaa verovelvolliselle todistuksen "
                            "investointitalletuksen nosto-oikeudesta 18 §:n 1 momentissa "
                            "ja 21 §:ssä tarkoitetuissa tapauksissa."
                        ),
                    ),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("7", live_sec)
    group_ops = [
        AmendmentOp(
            op_type=OpType.REPLACE,
            target_kind=TargetKind.SECTION,
            target_section="7",
            target_paragraph=1,
        ),
        AmendmentOp(
            op_type=OpType.REPLACE,
            target_kind=TargetKind.SECTION,
            target_section="7",
            target_paragraph=2,
        ),
    ]
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="7",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Uusi ensimmäinen momentti. "
                            "Verotoimisto antaa verovelvolliselle todistuksen "
                            "investointitalletuksen nosto-oikeudesta 21 §:ssä "
                            "tarkoitetuissa tapauksissa."
                        ),
                    ),
                ),
            ),
            IRNode(kind=IRNodeKind.OMISSION),
        ),
    )

    got = elaborate_payload_against_live(ctx, group_ops, muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.SPLIT_SPARSE_OMISSION_CONSECUTIVE"
    ]
    assert hits, (
        "sparse consecutive omission payload did not surface "
        "ELAB.SPLIT_SPARSE_OMISSION_CONSECUTIVE on the payload elaboration ledger"
    )


def drill_split_target_subsection_intro_list_tail_payload_elaboration() -> None:
    """ELAB.SPLIT_TARGET_SUBSECTION_INTRO_LIST_TAIL reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` folds a split-target
    payload whose intro and list tail belong to one legal moment (witness:
    ``test_normalize_group_payload_folds_split_target_subsection_intro_list_tail``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="34",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Vanha vahingonkorvausintro:"),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1)"),
                            IRNode(kind=IRNodeKind.CONTENT, text="vanha ensimmainen kohta;"),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2)"),
                            IRNode(kind=IRNodeKind.CONTENT, text="vanha toinen kohta."),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Erillinen toinen momentti."),),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("34", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="34",
        target_paragraph=1,
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="34",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="34 §"),
            IRNode(kind=IRNodeKind.HEADING, text="Korvattava vahinko"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Uusi korvauspaalause."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Vahingonkorvausta ei kuitenkaan suoriteta:"),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1)"),
                            IRNode(kind=IRNodeKind.CONTENT, text="valtiolle aiheutuneesta vahingosta;"),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2)"),
                            IRNode(kind=IRNodeKind.CONTENT, text="muusta vahingosta."),
                        ),
                    ),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.SPLIT_TARGET_SUBSECTION_INTRO_LIST_TAIL"
    ]
    assert hits, (
        "split-target intro/list tail payload did not surface "
        "ELAB.SPLIT_TARGET_SUBSECTION_INTRO_LIST_TAIL on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("prefix_payload_slot_label") == "1"
    assert detail.get("tail_payload_slot_label") == "2"


def drill_align_sparse_omission_to_live_payload_elaboration() -> None:
    """ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` relabels sparse
    omission-backed subsection payloads to live moment labels before split
    (witness:
    ``test_normalize_group_payload_splits_sparse_single_subsection_across_consecutive_replaces``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Ensimmainen."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Vanha toinen momentti. Se jatkuu viela."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Arvo-osuustilille kirjattuun panttioikeuteen ei voida kirjata panttausta. "
                            "Vanha viimeinen virke."
                        ),
                    ),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("6", live_sec)
    group_ops = [
        AmendmentOp(
            op_type=OpType.REPLACE,
            target_kind=TargetKind.SECTION,
            target_section="6",
            target_paragraph=2,
        ),
        AmendmentOp(
            op_type=OpType.REPLACE,
            target_kind=TargetKind.SECTION,
            target_section="6",
            target_paragraph=3,
        ),
    ]
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="6 §"),
            IRNode(kind=IRNodeKind.OMISSION),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text=(
                            "Uusi toinen momentti. Se jatkuu viela. "
                            "Arvo-osuustilille kirjattuun panttioikeuteen ei voida kirjata panttausta. "
                            "Uusi viimeinen virke."
                        ),
                    ),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, group_ops, muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE"
    ]
    assert hits, (
        "sparse omission payload did not surface "
        "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE on the payload elaboration ledger"
    )


def drill_container_pruned_shadowed_payload_elaboration() -> None:
    """ELAB.CONTAINER_PRUNED_SHADOWED reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` prunes shadowed
    container sections that duplicate live member labels on a new chapter
    replace (witness:
    ``test_normalize_group_payload_treats_new_container_prune_as_expected_split``).
    """
    ctx = PayloadElaborationContext(
        target_unit_kind="chapter",
        target_norm="5c",
        target_chapter=None,
        target_part=None,
        live_node=None,
        parent_node=None,
        subsection_slots=(),
        live_subsections=(),
        subsection_by_label={},
        item_index={},
        row_anchor_index={},
        container_member_labels=None,
        lookups=ReplayLookups(
            snapshot_rev=0,
            unique_section_paths={},
            chapter_members={},
            part_members={},
            all_section_labels=frozenset(),
        ),
    )
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.CHAPTER,
        target_section="5c",
        source_statute="2001/999",
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="5c",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="5 c luku"),
            IRNode(kind=IRNodeKind.SECTION, label="19j"),
            IRNode(kind=IRNodeKind.SECTION, label="20a"),
            IRNode(kind=IRNodeKind.SECTION, label="20h"),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, {"20a", "20h"})

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.CONTAINER_PRUNED_SHADOWED"
    ]
    assert hits, (
        "new chapter container with shadowed live sections did not surface "
        "ELAB.CONTAINER_PRUNED_SHADOWED on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("pruned_sections") == ["20a", "20h"]


def drill_rebase_duplicate_target_shifted_replace_payload_elaboration() -> None:
    """ELAB.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` rebases a shifted replace
    that collides with a renumber destination (witness:
    ``test_payload_normalize_rebases_duplicate_target_shifted_replace_after_renumber``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="20j",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="20 j §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Mom 1"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Mom 2"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Vanha mom 3"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="4",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Vanha mom 4"),),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("20j", live_sec, target_chapter="6a")
    renumber = AmendmentOp(
        op_type=OpType.RENUMBER,
        target_kind=TargetKind.SECTION,
        target_section="20j",
        target_chapter="6a",
        target_paragraph=3,
        source_statute="2017/169",
    )
    replace2 = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="20j",
        target_chapter="6a",
        target_paragraph=2,
        source_statute="2017/169",
    )
    replace3 = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="20j",
        target_chapter="6a",
        target_paragraph=3,
        source_statute="2017/169",
    )
    insert3 = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="20j",
        target_chapter="6a",
        target_paragraph=3,
        source_statute="2017/169",
    )
    insert5 = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="20j",
        target_chapter="6a",
        target_paragraph=5,
        source_statute="2017/169",
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="20j",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="20 j §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Uusi mom 2"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Uusi mom 3"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="4",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Uusi mom 4"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="5",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Uusi mom 5"),),
            ),
        ),
    )

    got = elaborate_payload_against_live(
        ctx,
        [renumber, replace2, replace3, insert3, insert5],
        muutos_ir,
        set(),
    )

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE"
    ]
    assert hits, (
        "renumber plus shifted replace collision did not surface "
        "ELAB.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE on the payload elaboration ledger"
    )


def drill_split_flattened_insert_subsection_tail_payload_elaboration() -> None:
    """ELAB.SPLIT_FLATTENED_INSERT_SUBSECTION_TAIL reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` splits a flattened insert
    payload whose list items and tail belong to separate moments (witness:
    ``test_normalize_group_payload_splits_flattened_insert_subsection_tail``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="15h",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
    )
    ctx = _payload_elaboration_ctx_for_live_section("15h", live_sec, target_chapter="2")
    ops = [
        AmendmentOp(
            op_id="insert_15h_2",
            op_type=OpType.INSERT,
            target_kind=TargetKind.SECTION,
            target_section="15h",
            target_chapter="2",
            target_paragraph=2,
            lo=LegalOperation(
                op_id="insert_15h_2",
                sequence=1,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("chapter", "2"), ("section", "15h"), ("subsection", "2"))),
            ),
        ),
        AmendmentOp(
            op_id="insert_15h_3",
            op_type=OpType.INSERT,
            target_kind=TargetKind.SECTION,
            target_section="15h",
            target_chapter="2",
            target_paragraph=3,
            lo=LegalOperation(
                op_id="insert_15h_3",
                sequence=2,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("chapter", "2"), ("section", "15h"), ("subsection", "3"))),
            ),
        ),
    ]
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="15h",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="15 h §"),
            IRNode(kind=IRNodeKind.HEADING, text="Heading"),
            IRNode(kind=IRNodeKind.OMISSION),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="First new moment intro:"),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="1)"),
                            IRNode(kind=IRNodeKind.CONTENT, text="first item"),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="2)"),
                            IRNode(kind=IRNodeKind.CONTENT, text="second item"),
                        ),
                    ),
                    IRNode(kind=IRNodeKind.WRAP_UP, text="Second new moment tail."),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, ops, muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.SPLIT_FLATTENED_INSERT_SUBSECTION_TAIL"
    ]
    assert hits, (
        "flattened insert subsection tail did not surface "
        "ELAB.SPLIT_FLATTENED_INSERT_SUBSECTION_TAIL on the payload elaboration ledger"
    )


def drill_mixed_sparse_slot_cross_paragraph_payload_elaboration() -> None:
    """ELAB.MIXED_SPARSE_SLOT_CROSS_PARAGRAPH reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` keeps directly-targeted
    item ops on their source paragraph and emits a cross-paragraph slot-sharing
    observation when a plain op shares the slot (witness:
    ``test_normalize_group_payload_observes_mixed_sparse_slot_cross_paragraph``).
    """
    op_replace_8 = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=1,
        target_item="8",
    )
    op_replace_9 = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=1,
        target_item="9",
    )
    op_insert_10 = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=1,
        target_item="10",
    )
    op_insert_2 = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=2,
    )
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="4 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Tässä laissa tarkoitetaan:"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="3"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="4"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="5"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="6"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="7"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="8"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="9"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Edellä 1 momentin 1 kohdassa tarkoitettuun omistajaan...",
                    ),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("4", live_sec)
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="4 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Tässä laissa tarkoitetaan:"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="8"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="9"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="10"),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(
        ctx,
        [op_replace_8, op_replace_9, op_insert_10, op_insert_2],
        muutos_ir,
        set(),
    )

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.MIXED_SPARSE_SLOT_CROSS_PARAGRAPH"
    ]
    assert hits, (
        "mixed sparse slot with cross-paragraph plain op did not surface "
        "ELAB.MIXED_SPARSE_SLOT_CROSS_PARAGRAPH on the payload elaboration ledger"
    )
    assert hits[0].detail is not None


def drill_split_mixed_sparse_slot_cross_paragraph_payload_elaboration() -> None:
    """ELAB.SPLIT_MIXED_SPARSE_SLOT_CROSS_PARAGRAPH_PAYLOAD reaches payload elaboration.

    Production lane: ``elaborate_payload_against_live`` prunes cross-paragraph item
    bodies out of a plain moment slot that shared one sparse payload (witness:
    ``test_normalize_group_payload_observes_mixed_sparse_slot_cross_paragraph``).
    """
    op_replace_8 = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=1,
        target_item="8",
    )
    op_replace_9 = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=1,
        target_item="9",
    )
    op_insert_10 = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=1,
        target_item="10",
    )
    op_insert_2 = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=2,
    )
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="4 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Tässä laissa tarkoitetaan:"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="3"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="4"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="5"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="6"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="7"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="8"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="9"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Edellä 1 momentin 1 kohdassa tarkoitettuun omistajaan...",
                    ),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("4", live_sec)
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="4 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(kind=IRNodeKind.INTRO, text="Tässä laissa tarkoitetaan:"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="8"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="9"),
                    IRNode(kind=IRNodeKind.PARAGRAPH, label="10"),
                ),
            ),
        ),
    )

    got = elaborate_payload_against_live(
        ctx,
        [op_replace_8, op_replace_9, op_insert_10, op_insert_2],
        muutos_ir,
        set(),
    )

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.SPLIT_MIXED_SPARSE_SLOT_CROSS_PARAGRAPH_PAYLOAD"
    ]
    assert hits, (
        "mixed sparse slot with cross-paragraph plain op did not surface "
        "ELAB.SPLIT_MIXED_SPARSE_SLOT_CROSS_PARAGRAPH_PAYLOAD on the payload "
        "elaboration ledger"
    )
    assert hits[0].detail is not None


def drill_heading_tagged_subsection_payload_elaboration() -> None:
    """ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` admits a body-bearing
    section heading as an explicitly targeted subsection replacement (witness:
    ``test_inspect_amendment_1966_611_1981_20_recovers_heading_tagged_subsection_payload``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="vanha 1 mom"),),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("4", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=1,
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="4 §"),
            IRNode(kind=IRNodeKind.HEADING, text="uusi 1 mom otsikkona"),
            IRNode(kind=IRNodeKind.OMISSION),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD"
    ]
    assert hits, (
        "heading-tagged omission shell did not surface "
        "ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD on the payload elaboration ledger"
    )
    assert hits[0].detail is not None
    assert got.muutos_ir is not None
    stamped = [
        child
        for child in got.muutos_ir.children
        if child.kind is IRNodeKind.SUBSECTION
        and child.attrs.get("lawvm_payload_normalization_rule")
        == ("ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD",)
    ]
    assert stamped, (
        "heading-tagged subsection payload did not stamp "
        "ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD on the prepared payload IR"
    )


def drill_text_table_row_continuation_payload_elaboration() -> None:
    """ELAB.TEXT_TABLE_ROW_CONTINUATION reaches payload elaboration output.

    Production lane: ``prepare_payload_surface`` folds prose table rows into the
    targeted moment before ``elaborate_payload_against_live`` binds slots (witness:
    ``test_text_table_row_subsections_fold_into_single_targeted_moment``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
    )
    ctx = _payload_elaboration_ctx_for_live_section("6", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="6",
        target_paragraph=1,
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="6",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="6 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Museot seuraavasti: Museo mk",
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Alikartano 15"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Hvitträsk 25"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="4",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Olavinlinna 30"),),
            ),
        ),
    )
    prepared = prepare_payload_surface(
        ctx,
        [op],
        muutos_ir,
        get_replay_profile("legal_pit"),
        None,
    )
    got = elaborate_payload_against_live(ctx, [op], prepared, set())

    assert got.muutos_ir is not None
    subsection_hits = [
        child
        for child in got.muutos_ir.children
        if child.kind is IRNodeKind.SUBSECTION
        and child.attrs.get("lawvm_payload_normalization_rule")
        == ("ELAB.TEXT_TABLE_ROW_CONTINUATION",)
    ]
    assert subsection_hits, (
        "prose table row continuation did not stamp "
        "ELAB.TEXT_TABLE_ROW_CONTINUATION on the prepared payload IR"
    )


def drill_collapse_flattened_first_subsection_list_payload_elaboration() -> None:
    """ELAB.COLLAPSE_FLATTENED_FIRST_SUBSECTION_LIST reaches payload elaboration output.

    Production lane: ``prepare_payload_surface`` collapses flattened intro-list
    subsections into one targeted moment (witness:
    ``test_prepare_group_payload_collapses_first_moment_intro_list_with_lettered_subitems``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
    )
    ctx = _payload_elaboration_ctx_for_live_section("4", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="4",
        target_paragraph=1,
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="4 §"),
            IRNode(kind=IRNodeKind.HEADING, text="Arviointiselostuksen sisältö"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Selostuksessa esitetään:"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                children=(IRNode(kind=IRNodeKind.CONTENT, text="1) hankkeen kuvaus erityisesti:"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                children=(IRNode(kind=IRNodeKind.CONTENT, text="a) sijainti;"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                children=(IRNode(kind=IRNodeKind.CONTENT, text="b) koko;"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                children=(IRNode(kind=IRNodeKind.CONTENT, text="2) aikataulu;"),),
            ),
        ),
    )
    prepared = prepare_payload_surface(
        ctx,
        [op],
        muutos_ir,
        get_replay_profile("legal_pit"),
        None,
    )
    assert prepared is not None
    subsection_hits = [
        child
        for child in prepared.children
        if child.kind is IRNodeKind.SUBSECTION
        and child.attrs.get("lawvm_payload_normalization_rule")
        == ("ELAB.COLLAPSE_FLATTENED_FIRST_SUBSECTION_LIST",)
    ]
    assert subsection_hits, (
        "flattened first-moment intro list did not stamp "
        "ELAB.COLLAPSE_FLATTENED_FIRST_SUBSECTION_LIST on the prepared payload IR"
    )


def drill_local_dense_subsection_numbering_payload_elaboration() -> None:
    """ELAB.LOCAL_DENSE_SUBSECTION_NUMBERING reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` binds a singleton sparse
    payload slot to a higher live moment via local dense numbering (witness:
    ``test_assign_subsection_slots_marks_singleton_higher_moment_local_dense_binding_owned``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="21b",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="mom 1"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="mom 2"),),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("21b", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="21b",
        target_paragraph=2,
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="21b",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="uusi 2 mom paikallinen slot 1"),),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.LOCAL_DENSE_SUBSECTION_NUMBERING"
    ]
    assert hits, (
        "singleton higher-moment sparse payload did not surface "
        "ELAB.LOCAL_DENSE_SUBSECTION_NUMBERING on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("target_paragraphs") == [2]
    assert detail.get("payload_slot_labels") == ["1"]


def drill_insert_before_moved_same_target_slot_payload_elaboration() -> None:
    """ELAB.INSERT_BEFORE_MOVED_SAME_TARGET_SLOT reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` binds a same-target sparse
    insert to the payload slot before an explicitly moved replacement target
    (witness:
    ``test_assign_subsection_slots_binds_same_target_insert_before_moved_renumber``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="7b",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 b §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="mom 1"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="mom 2"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="mom 3"),),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("7b", live_sec)
    insert3 = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="7b",
        target_paragraph=3,
    )
    renumber3 = AmendmentOp(
        op_id="renumber_3_to_4",
        op_type=OpType.RENUMBER,
        target_kind=TargetKind.SECTION,
        target_section="7b",
        target_paragraph=3,
        lo=LegalOperation(
            op_id="renumber_3_to_4",
            sequence=0,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "7b"), ("subsection", "3"))),
            destination=LegalAddress(path=(("section", "7b"), ("subsection", "4"))),
        ),
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="7b",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="7 b §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                text="New inserted third moment.",
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                text="Carried old third moment.",
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, [renumber3, insert3], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.INSERT_BEFORE_MOVED_SAME_TARGET_SLOT"
    ]
    assert hits, (
        "same-target insert before moved renumber did not surface "
        "ELAB.INSERT_BEFORE_MOVED_SAME_TARGET_SLOT on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("target_paragraph") == 3
    assert detail.get("insert_payload_slot_label") == "2"
    assert detail.get("replace_payload_slot_label") == "3"
    assert detail.get("renumber_destination") == 4


def drill_renumber_destination_payload_slot_payload_elaboration() -> None:
    """ELAB.RENUMBER_DESTINATION_PAYLOAD_SLOT reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` binds subsection renumber
    destinations to explicit carried payload slots (witness:
    ``test_assign_subsection_slots_binds_carried_renumber_destination_payload_slots``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="12 §"),
            *(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label=str(moment),
                    children=(IRNode(kind=IRNodeKind.CONTENT, text=f"mom {moment}"),),
                )
                for moment in range(1, 5)
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("12", live_sec)
    insert2 = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="12",
        target_paragraph=2,
    )
    replace3 = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="12",
        target_paragraph=3,
    )

    def _renumber(source: str, destination: str) -> AmendmentOp:
        lo = LegalOperation(
            op_id=f"renumber_{source}_to_{destination}",
            sequence=0,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "12"), ("subsection", source))),
            destination=LegalAddress(
                path=(("section", "12"), ("subsection", destination))
            ),
        )
        return AmendmentOp(
            op_id=lo.op_id,
            op_type=OpType.RENUMBER,
            target_kind=TargetKind.SECTION,
            target_section="12",
            target_paragraph=int(source),
            lo=lo,
        )

    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="12 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                text="New inserted moment.",
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                text="Changed old second moment.",
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="4",
                text="Carried old third moment.",
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="5",
                text="Carried old fourth moment.",
            ),
        ),
    )

    got = elaborate_payload_against_live(
        ctx,
        [insert2, replace3, _renumber("3", "4"), _renumber("4", "5")],
        muutos_ir,
        set(),
    )

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.RENUMBER_DESTINATION_PAYLOAD_SLOT"
    ]
    assert hits, (
        "carried renumber destination payload slots did not surface "
        "ELAB.RENUMBER_DESTINATION_PAYLOAD_SLOT on the payload elaboration ledger"
    )


def drill_numbered_table_target_merge_payload_elaboration() -> None:
    """ELAB.NUMBERED_TABLE_TARGET_MERGE reaches payload elaboration output.

    Production lane: ``prepare_payload_surface`` merges an explicit numbered-table
    target into the live section payload (witness:
    ``test_numbered_table_target_merge_replaces_only_table_child``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="13",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Live heading"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="live prose"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Taulukko 4. Paloluokat",
                        children=(
                            IRNode(
                                kind=IRNodeKind.TABLE,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ROW,
                                        children=(
                                            IRNode(kind=IRNodeKind.CELL, text="old table"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="trailing prose"),),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("13", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="13",
        numbered_table_targets=("4",),
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="13",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Copied heading"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Taulukko 4. Paloluokat",
                        children=(
                            IRNode(
                                kind=IRNodeKind.TABLE,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ROW,
                                        children=(
                                            IRNode(kind=IRNodeKind.CELL, text="new table"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    prepared = prepare_payload_surface(
        ctx,
        [op],
        muutos_ir,
        get_replay_profile("legal_pit"),
        None,
    )
    assert prepared is not None
    table_hits = [
        child
        for child in prepared.children
        if child.kind is IRNodeKind.SUBSECTION
        and child.attrs.get("lawvm_payload_normalization_rule")
        == ("ELAB.NUMBERED_TABLE_TARGET_MERGE",)
    ]
    assert table_hits, (
        "numbered table target merge did not stamp "
        "ELAB.NUMBERED_TABLE_TARGET_MERGE on the prepared payload IR"
    )


def drill_duplicate_table_note_block_pruned_payload_elaboration() -> None:
    """ELAB.DUPLICATE_TABLE_NOTE_BLOCK_PRUNED reaches payload elaboration output.

    Production lane: ``prepare_payload_surface`` merges a numbered-table target and
    prunes a duplicated table-note block from the amendment payload (witness:
    ``test_numbered_table_target_merge_prunes_duplicate_table_note_block``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="13",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Live heading"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Taulukko 4. Paloluokat",
                        children=(
                            IRNode(
                                kind=IRNodeKind.TABLE,
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ROW,
                                        children=(
                                            IRNode(kind=IRNodeKind.CELL, text="old row"),
                                        ),
                                    ),
                                    IRNode(
                                        kind=IRNodeKind.ROW,
                                        children=(
                                            IRNode(kind=IRNodeKind.CELL, text="Qfi,k on vanha."),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="13",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="Copied heading"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Taulukko 4. Paloluokat",
                        children=(
                            IRNode(
                                kind=IRNodeKind.TABLE,
                                children=tuple(
                                    IRNode(
                                        kind=IRNodeKind.ROW,
                                        children=(IRNode(kind=IRNodeKind.CELL, text=row_text),),
                                    )
                                    for row_text in (
                                        "new row",
                                        "Qfi,k on tilastollisesti määritetty.",
                                        "Kellarikerrokset mitoitetaan palo- ja jäähtymisvaiheen rasituksille.",
                                        "1) Ylin kellarikerros, vähintään 600 MJ/m2.",
                                        (
                                            "2) Ylimmän kellarikerroksen alapuolella sijaitsevat "
                                            "kellarikerrokset, 2,0*Qfi,k, vähintään 900 MJ/m2."
                                        ),
                                        "Q fi,k on tilastollisesti määritetty.",
                                        "Kellarikerrokset mitoitetaan palo- ja jäähtymisvaiheen rasituksille.",
                                        "1) Ylin kellarikerros, vähintään 600 MJ/m 2.",
                                        (
                                            "2) Ylimmän kellarikerroksen alapuolella sijaitsevat "
                                            "kellarikerrokset, 2,0*Q fi,k, vähintään 900 MJ/m 2."
                                        ),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("13", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="13",
        numbered_table_targets=("4",),
    )
    prepared = prepare_payload_surface(
        ctx,
        [op],
        muutos_ir,
        get_replay_profile("legal_pit"),
        None,
    )
    assert prepared is not None
    table_child = next(
        child
        for child in prepared.children
        if child.kind is IRNodeKind.SUBSECTION
        and "Taulukko 4" in irnode_to_text(child)
    )
    rules = table_child.attrs.get("lawvm_payload_normalization_rule")
    assert rules and "ELAB.DUPLICATE_TABLE_NOTE_BLOCK_PRUNED" in rules, (
        "duplicate table note pruning did not stamp "
        "ELAB.DUPLICATE_TABLE_NOTE_BLOCK_PRUNED on the prepared payload IR"
    )


def drill_sparse_descendant_label_omission_merge_payload_elaboration() -> None:
    """ELAB.SPARSE_DESCENDANT_LABEL_OMISSION_MERGE reaches payload elaboration output.

    Production lane: ``prepare_payload_surface`` expands a section-level omission
    payload and merges a uniquely labelled inner descendant (witness:
    ``test_merge_section_inner_omission_replaces_unique_labelled_descendant``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Ajokorttimerkinnöissä käytettävät koodit ovat:",
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="3",
                        children=(
                            IRNode(kind=IRNodeKind.CONTENT, text="HALLINNOLLISET KYSYMYKSET"),
                            IRNode(
                                kind=IRNodeKind.SUBPARAGRAPH,
                                label="78",
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.CONTENT,
                                        text="Old automatic transmission text.",
                                    ),
                                ),
                            ),
                            IRNode(
                                kind=IRNodeKind.SUBPARAGRAPH,
                                label="79",
                                children=(
                                    IRNode(kind=IRNodeKind.CONTENT, text="Preserved code 79."),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="4",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="4 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Ajokorttimerkinnöissä käytettävät koodit ovat:",
                    ),
                    IRNode(kind=IRNodeKind.OMISSION),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="78.",
                        children=(
                            IRNode(kind=IRNodeKind.CONTENT, text="New no-clutch text."),
                        ),
                    ),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("4", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="4",
    )
    prepared = prepare_payload_surface(
        ctx,
        [op],
        muutos_ir,
        get_replay_profile("legal_pit"),
        None,
    )
    assert prepared is not None
    result_sub = next(
        child for child in prepared.children if child.kind is IRNodeKind.SUBSECTION
    )
    assert result_sub.attrs.get("lawvm_payload_normalization_rule") == (
        "ELAB.SPARSE_DESCENDANT_LABEL_OMISSION_MERGE",
    ), (
        "sparse descendant omission merge did not stamp "
        "ELAB.SPARSE_DESCENDANT_LABEL_OMISSION_MERGE on the prepared payload IR"
    )


def drill_leading_omission_anchor_prefix_merge_payload_elaboration() -> None:
    """ELAB.LEADING_OMISSION_ANCHOR_PREFIX_MERGE reaches payload elaboration output.

    Production lane: ``prepare_payload_surface`` expands a leading section omission
    while preserving the live prefix inside the same subsection anchor (witness:
    ``test_merge_section_with_leading_omission_preserves_same_subsection_anchor_prefix``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Vuoden 1961 huumausaineyleissopimuksen luettelo I",
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.CONTENT, text="Old 1961 substance"),
                        ),
                    ),
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Psykotrooppisia aineita koskevan yleissopimuksen luettelo I",
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="2",
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="Old DET line"),),
                    ),
                ),
            ),
        ),
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.OMISSION),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.CONTENT,
                        text="Psykotrooppisia aineita koskevan yleissopimuksen luettelo I",
                    ),
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="1",
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="New DET line"),),
                    ),
                ),
            ),
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("1", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="1",
    )
    prepared = prepare_payload_surface(
        ctx,
        [op],
        muutos_ir,
        get_replay_profile("legal_pit"),
        None,
    )
    assert prepared is not None
    result_sub = next(
        child for child in prepared.children if child.kind is IRNodeKind.SUBSECTION
    )
    assert result_sub.attrs.get("lawvm_payload_normalization_rule") == (
        "ELAB.LEADING_OMISSION_ANCHOR_PREFIX_MERGE",
    ), (
        "leading omission anchor-prefix merge did not stamp "
        "ELAB.LEADING_OMISSION_ANCHOR_PREFIX_MERGE on the prepared payload IR"
    )


def drill_unlabeled_adjacent_section_continuation_payload_lookup() -> None:
    """ELAB.UNLABELED_ADJACENT_SECTION_CONTINUATION reaches amendment payload IR.

    Production lane: ``_find_muutos_ir`` merges a following unlabeled amendment-body
    section into the selected section payload (witness:
    ``test_find_muutos_ir_merges_real_unlabeled_adjacent_section_continuation``).
    """
    from lawvm.finland.amendment_payload_lookup import _find_muutos_ir

    root = etree.fromstring(
        """
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <section>
            <num>1 §</num>
            <subsection>
              <content><p>First moment body.</p></content>
            </subsection>
          </section>
          <section>
            <subsection>
              <content><p>Second moment continuation.</p></content>
            </subsection>
          </section>
        </body>
        """
    )
    got, _ = _find_muutos_ir(root, "section", "1")
    assert got is not None
    assert got.attrs.get("lawvm_payload_normalization_rule") == (
        "ELAB.UNLABELED_ADJACENT_SECTION_CONTINUATION",
    ), (
        "unlabeled adjacent section continuation did not stamp "
        "ELAB.UNLABELED_ADJACENT_SECTION_CONTINUATION on the amendment payload IR"
    )
    subsections = [child for child in got.children if child.kind is IRNodeKind.SUBSECTION]
    assert [child.label for child in subsections] == ["1", "2"]


def drill_wrapper_orphan_subsection_continuation_payload_lookup() -> None:
    """ELAB.WRAPPER_ORPHAN_SUBSECTION_CONTINUATION reaches amendment payload IR.

    Production lane: ``_find_muutos_ir`` attaches wrapper-level orphan subsection
    siblings to the preceding numbered section payload (witness:
    ``test_wrapper_level_orphan_subsections_are_attached_in_inventory_view_only``).
    """
    from lawvm.finland.amendment_payload_lookup import _find_muutos_ir

    root = etree.fromstring(
        """
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <hcontainer name="statuteProvisionsWrapper">
            <section>
              <num>2 §</num>
              <content><p>1) ensimmäinen kohta</p></content>
            </section>
            <subsection>
              <content><p>2) jatkokohta</p></content>
            </subsection>
            <section>
              <num>3 §</num>
              <content><p>Toinen pykälä.</p></content>
            </section>
          </hcontainer>
        </body>
        """
    )
    got, _ = _find_muutos_ir(root, "section", "2")
    assert got is not None
    assert got.attrs.get("lawvm_payload_normalization_rule") == (
        "ELAB.WRAPPER_ORPHAN_SUBSECTION_CONTINUATION",
    ), (
        "wrapper-level orphan subsection continuation did not stamp "
        "ELAB.WRAPPER_ORPHAN_SUBSECTION_CONTINUATION on the amendment payload IR"
    )
    assert "2) jatkokohta" in irnode_to_text(got)


def drill_ambiguous_binding_payload_elaboration() -> None:
    """ELAB.AMBIGUOUS_BINDING reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` binds sparse subsection
    slots and records a genuine label-tie when two payload moments share the
    same visible label (witness: ``test_multiple_same_label_slots_gets_ambiguous``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
    )
    ctx = _payload_elaboration_ctx_for_live_section("1", live_sec)
    op = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="1",
        target_paragraph=1,
        source_statute="2099/1",
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.NUM, text="1 §"),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Ensimmäinen sama label."),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="Toinen sama label."),),
            ),
        ),
    )
    got = elaborate_payload_against_live(ctx, [op], muutos_ir, set())
    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.AMBIGUOUS_BINDING"
    ]
    assert hits, (
        "duplicate-labelled sparse payload slots did not surface "
        "ELAB.AMBIGUOUS_BINDING on the payload elaboration ledger"
    )
    assert hits[0].detail is not None
    assert hits[0].detail.get("admissibility") == "ambiguous"
    assert hits[0].detail.get("candidate_count") == 2


def drill_trailing_sparse_insert_binding_payload_elaboration() -> None:
    """ELAB.TRAILING_SPARSE_INSERT_BINDING reaches payload elaboration output.

    Production lane: ``elaborate_payload_against_live`` binds a trailing sparse
    insert to the last unused payload slot (witness:
    ``test_assign_subsection_slots_keeps_exact_first_target_and_owned_trailing_insert_binding``).
    """
    live_sec = IRNode(
        kind=IRNodeKind.SECTION,
        label="87",
        children=tuple(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label=str(moment),
                children=(IRNode(kind=IRNodeKind.CONTENT, text=f"mom {moment}"),),
            )
            for moment in range(1, 7)
        ),
    )
    ctx = _payload_elaboration_ctx_for_live_section("87", live_sec)
    op_replace = AmendmentOp(
        op_type=OpType.REPLACE,
        target_kind=TargetKind.SECTION,
        target_section="87",
        target_paragraph=1,
    )
    op_insert = AmendmentOp(
        op_type=OpType.INSERT,
        target_kind=TargetKind.SECTION,
        target_section="87",
        target_paragraph=6,
    )
    muutos_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label="87",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="uusi 1 mom"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="uusi 6 mom"),),
            ),
        ),
    )

    got = elaborate_payload_against_live(ctx, [op_replace, op_insert], muutos_ir, set())

    observations = got.elaboration_observations
    assert observations is not None
    hits = [
        observation
        for observation in observations
        if observation.kind == "ELAB.TRAILING_SPARSE_INSERT_BINDING"
    ]
    assert hits, (
        "trailing sparse insert binding did not surface "
        "ELAB.TRAILING_SPARSE_INSERT_BINDING on the payload elaboration ledger"
    )
    detail = hits[0].detail or {}
    assert detail.get("target_paragraph") == 6
    assert detail.get("payload_slot_label") == "2"


def drill_elab_omission_expansion_uncovered_body_recovery() -> None:
    """ELAB.OMISSION_EXPANSION reaches the uncovered-body recovery finding ledger.

    Production lane: ``recover_uncovered_body_ops`` emits a merge recovery op
    (``uncovered_merge_*``) for a sparse omission-bearing amendment section and
    records the blocking omission-expansion obligation on ``findings_out`` (witness:
    ``test_uncovered_body_omission_merge_allows_explicit_section_johto_witness``).
    """
    from lawvm.finland.uncovered_body_recovery import (
        UncoveredBodyRecoveryRequest,
        UncoveredBodyRecoverySinks,
        recover_uncovered_body_ops,
    )

    state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="13",
                    children=(
                        IRNode(kind=IRNodeKind.NUM, text="13 §"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="live one"),
                    ),
                ),
            ),
        )
    )
    ctx = StatuteContext(
        id="guard-liveness/omission-expansion",
        title="Omission expansion drill",
        base_ir=state.ir,
        base_xml_bytes=b"<body/>",
    )
    muutos_tree = etree.fromstring(
        """
        <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <preamble>muutetaan asetuksen 13 § seuraavasti:</preamble>
          <body>
            <section>
              <num>13 §</num>
              <hcontainer name="omission"/>
              <subsection><content><p>sparse addition</p></content></subsection>
            </section>
          </body>
        </akn>
        """
    )
    findings: list[Finding] = []
    result = recover_uncovered_body_ops(
        UncoveredBodyRecoveryRequest(
            state=state,
            ctx=ctx,
            ops=[
                AmendmentOp(
                    op_id="unrelated_replace_99",
                    op_type=OpType.REPLACE,
                    target_section="99",
                    target_unit_kind="section",
                    source_statute="2010/625",
                )
            ],
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            amendment_id="2010/625",
        ),
        UncoveredBodyRecoverySinks(findings_out=findings),
    )
    assert [rop.op_id for rop in result.recovered_ops] == ["uncovered_merge_13"]
    hits = [finding for finding in findings if finding.kind == "ELAB.OMISSION_EXPANSION"]
    assert hits, (
        "uncovered-body merge recovery did not surface ELAB.OMISSION_EXPANSION "
        "on the recovery finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].detail.get("barrier_code") == "ELAB.OMISSION_EXPANSION"
    assert (
        "ELAB.OMISSION_EXPANSION"
        in _verdict_barrier_codes_from_findings(findings=hits)
    )


def drill_parse_extraction_fallback_normalize_and_compile_ops() -> None:
    """PARSE.EXTRACTION_FALLBACK reaches the strict verdict barrier from compile.

    Production lane: ``normalize_and_compile_ops`` admits a fallback-heuristic op
    tagged with ``extraction_title_fallback`` when the typed parse is empty;
    the production ``strict_fail_reasons_from_finding_ledger`` surfaces
    ``PARSE.EXTRACTION_FALLBACK`` in consumer-visible ``CompileVerdict.barrier_codes``.
    """
    from unittest.mock import patch as _patch

    import lawvm.finland.frontend_compile as frontend_compile_module
    from lawvm.finland.op_provenance import serialized_provenance_from_bags

    amendment_tree = etree.fromstring(
        "<akomaNtoso><act><body><section><num>1 §</num></section>"
        "</body></act></akomaNtoso>".encode()
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
        )
    )
    fallback_op = AmendmentOp(
        op_id="fallback-op",
        op_type=OpType.REPLACE,
        target_section="1",
        target_unit_kind="section",
        source_statute="2099/2",
        source_issue_date=None,
    )
    permissive = StrictProfile(
        name="extraction_fallback_fire_drill",
        allows_target_guessing=True,
    )
    with (
        _patch.object(
            frontend_compile_module,
            "extract_johtolause_legal_ops_from_parse_result",
            lambda _result, diagnostics_out=None: [],
        ),
        _patch.object(
            frontend_compile_module,
            "parse_ops_title_fallback",
            lambda _title: [fallback_op],
        ),
    ):
        result = normalize_and_compile_ops(
            "Puuttuu johtolause.",
            amendment_tree,
            master,
            "2099/2",
            "Extraction fallback guard drill",
            False,
            parent_id="2000/1",
            strict_profile=permissive,
        )
    ops = result.output or []
    assert ops, "fallback compile path did not admit any ops"
    assert "extraction_title_fallback" in ops[0].extraction_provenance_tags
    reasons = strict_fail_reasons_from_finding_ledger(
        _DRILL_STRICT_PROFILE,
        compiled_ops=[
            {
                "provenance": serialized_provenance_from_bags(
                    extraction_tags=tuple(ops[0].extraction_provenance_tags),
                ),
            }
        ],
        canonical_ops=[],
        failures=[],
        findings=list(result.findings()),
    )
    verdict = compute_verdict_from_registry(_DRILL_STRICT_PROFILE, reasons)
    assert "PARSE.EXTRACTION_FALLBACK" in verdict.barrier_codes, (
        "extraction_title_fallback provenance did not surface "
        "PARSE.EXTRACTION_FALLBACK on the strict verdict barrier"
    )


def drill_parse_target_guessing_normalize_and_compile_ops() -> None:
    """PARSE.TARGET_GUESSING reaches the strict verdict barrier from compile.

    Production lane: ``normalize_and_compile_ops`` admits a fallback-heuristic op
    carrying ``normalize_item_like_target`` target-guessing provenance; the
    production ``strict_fail_reasons_from_finding_ledger`` surfaces
    ``PARSE.TARGET_GUESSING`` in consumer-visible ``CompileVerdict.barrier_codes``.
    Witness: ``test_fi_compile.py::test_strict_fail_reasons_accept_typed_target_guessing_provenance_tags``.
    """
    from unittest.mock import patch as _patch

    import lawvm.finland.frontend_compile as frontend_compile_module
    from lawvm.finland.op_provenance import serialized_provenance_from_bags

    amendment_tree = etree.fromstring(
        "<akomaNtoso><act><body><section><num>1 §</num></section>"
        "</body></act></akomaNtoso>".encode()
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
        )
    )
    fallback_op = AmendmentOp(
        op_id="target-guess-op",
        op_type=OpType.REPLACE,
        target_section="1",
        target_unit_kind="section",
        source_statute="2099/5",
        source_issue_date=None,
        target_guessing_provenance_tags=("normalize_item_like_target",),
    )
    permissive = StrictProfile(
        name="target_guessing_fire_drill",
        allows_target_guessing=True,
    )
    with (
        _patch.object(
            frontend_compile_module,
            "extract_johtolause_legal_ops_from_parse_result",
            lambda _result, diagnostics_out=None: [],
        ),
        _patch.object(
            frontend_compile_module,
            "parse_ops_title_fallback",
            lambda _title: [fallback_op],
        ),
    ):
        result = normalize_and_compile_ops(
            "Puuttuu johtolause.",
            amendment_tree,
            master,
            "2099/5",
            "Target guessing guard drill",
            False,
            parent_id="2000/1",
            strict_profile=permissive,
        )
    ops = result.output or []
    assert ops, "fallback compile path did not admit any ops"
    assert "normalize_item_like_target" in ops[0].target_guessing_provenance_tags
    reasons = strict_fail_reasons_from_finding_ledger(
        _DRILL_STRICT_PROFILE,
        compiled_ops=[
            {
                "provenance": serialized_provenance_from_bags(
                    target_guessing_tags=tuple(ops[0].target_guessing_provenance_tags),
                ),
            }
        ],
        canonical_ops=[],
        failures=[],
        findings=list(result.findings()),
    )
    verdict = compute_verdict_from_registry(_DRILL_STRICT_PROFILE, reasons)
    assert "PARSE.TARGET_GUESSING" in verdict.barrier_codes, (
        "normalize_item_like_target provenance did not surface "
        "PARSE.TARGET_GUESSING on the strict verdict barrier"
    )


def drill_lower_explicit_scope_rewrite_normalize_and_compile_ops() -> None:
    """LOWER.EXPLICIT_SCOPE_REWRITE reaches the frontend compile finding ledger.

    Production lane: typed johtolause extraction plus
    ``_strip_unjustified_chapter_scope_from_unique_sections`` stamps
    ``chapter_scope_stripped_unique_section`` on lowered ops; ``normalize_and_compile_ops``
    then projects ``_scope_anchor_dependence_observations`` onto the PhaseResult
    finding ledger. Witness:
    ``test_fi_grafter_fallback.py::test_strip_unjustified_chapter_scope_from_unique_sections``.
    """
    johto = (
        "muutetaan 3 §:n 3 momentti, 4, 7-9 ja 13 §, 3 luku, 23-25 §, "
        "26 §:n 3 momentti sekä 43 §"
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="3"),
                        IRNode(kind=IRNodeKind.SECTION, label="4"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="7"),
                        IRNode(kind=IRNodeKind.SECTION, label="8"),
                        IRNode(kind=IRNodeKind.SECTION, label="9"),
                        IRNode(kind=IRNodeKind.SECTION, label="13"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="14"),
                        IRNode(kind=IRNodeKind.SECTION, label="15"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="23"),
                        IRNode(kind=IRNodeKind.SECTION, label="24"),
                        IRNode(kind=IRNodeKind.SECTION, label="25"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="26"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="9",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="43"),),
                ),
            ),
        )
    )
    amendment_tree = etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    result = normalize_and_compile_ops(
        johto,
        amendment_tree,
        master,
        "2099/7",
        "Explicit scope rewrite guard drill",
        False,
        parent_id="2000/1",
        strict_profile=None,
    )
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.EXPLICIT_SCOPE_REWRITE"
    ]
    assert hits, (
        "chapter scope stripping did not surface LOWER.EXPLICIT_SCOPE_REWRITE "
        "on the frontend PhaseResult finding ledger"
    )
    assert hits[0].detail.get("tag") == "chapter_scope_stripped_unique_section"
    assert hits[0].stage == "frontend_scope"


def drill_lower_scope_carry_forward_normalize_and_compile_ops() -> None:
    """LOWER.SCOPE_CARRY_FORWARD reaches the frontend compile finding ledger.

    Production lane: typed johtolause lowering stamps
    ``chapter_scope_carry_forward`` on a scoped op; ``normalize_and_compile_ops``
    then projects ``_scope_anchor_dependence_observations`` onto the PhaseResult
    finding ledger. Witness:
    ``test_fi_grafter_fallback.py::test_scope_anchor_dependence_observations_flag_heuristic_scope_tags``.
    """
    johto = (
        "muutetaan II osan 1 luvun 2 §:n numero 4:ksi ja mainitun pykälän 1 momentti, "
        "3 §:n numero 5:ksi ja mainitun pykälän 3 momentti"
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.SECTION, label="2"),
                                IRNode(kind=IRNodeKind.SECTION, label="3"),
                                IRNode(kind=IRNodeKind.SECTION, label="4"),
                                IRNode(kind=IRNodeKind.SECTION, label="5"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    amendment_tree = etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    result = normalize_and_compile_ops(
        johto,
        amendment_tree,
        master,
        "2099/8",
        "Scope carry-forward guard drill",
        False,
        parent_id="2000/1",
        strict_profile=None,
    )
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.SCOPE_CARRY_FORWARD"
    ]
    assert hits, (
        "chapter-scope carry-forward did not surface LOWER.SCOPE_CARRY_FORWARD "
        "on the frontend PhaseResult finding ledger"
    )
    assert hits[0].detail.get("tag") == "chapter_scope_carry_forward"
    assert hits[0].detail.get("scope_source") == "carry_forward"
    assert hits[0].stage == "frontend_scope"


def drill_lower_explicit_chunk_scope_normalize_and_compile_ops() -> None:
    """LOWER.EXPLICIT_CHUNK_SCOPE reaches the frontend compile finding ledger.

    Production lane: typed johtolause lowering stamps
    ``chapter_scope_from_explicit_chunk`` on lowered ops; ``normalize_and_compile_ops``
    then projects ``_scope_anchor_dependence_observations`` onto the PhaseResult
    finding ledger. Witness:
    ``test_fi_frontend_observations.py::test_scope_anchor_observations_surface_explicit_chunk_scope_tag``.
    """
    johto = "muutetaan 3 luvun 15 §:n numero 16:ksi ja 16 §"
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="15"),
                        IRNode(kind=IRNodeKind.SECTION, label="16"),
                    ),
                ),
            ),
        )
    )
    amendment_tree = etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    result = normalize_and_compile_ops(
        johto,
        amendment_tree,
        master,
        "2099/9",
        "Explicit chunk scope guard drill",
        False,
        parent_id="2000/1",
        strict_profile=None,
    )
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.EXPLICIT_CHUNK_SCOPE"
    ]
    assert hits, (
        "explicit chunk scope did not surface LOWER.EXPLICIT_CHUNK_SCOPE "
        "on the frontend PhaseResult finding ledger"
    )
    assert hits[0].detail.get("tag") == "chapter_scope_from_explicit_chunk"
    assert hits[0].detail.get("scope_source") == "explicit_chunk"
    assert hits[0].stage == "frontend_scope"


def drill_lower_explicit_scope_rewrite_required_normalize_and_compile_ops() -> None:
    """LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED reaches the strict verdict barrier.

    Production lane: the same typed johtolause lowering + chapter-scope stripping
    path as ``drill_lower_explicit_scope_rewrite_normalize_and_compile_ops`` stamps
    scope provenance on lowered ops; the production
    ``strict_fail_reasons_from_finding_ledger`` then surfaces
    ``LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED`` in consumer-visible
    ``CompileVerdict.barrier_codes``. Witness:
    ``test_fi_compile.py::test_strict_fail_reasons_accept_chapter_scope_stripping_tags``.
    """
    from lawvm.finland.op_provenance import serialized_provenance_from_bags

    johto = (
        "muutetaan 3 §:n 3 momentti, 4, 7-9 ja 13 §, 3 luku, 23-25 §, "
        "26 §:n 3 momentti sekä 43 §"
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="3"),
                        IRNode(kind=IRNodeKind.SECTION, label="4"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="7"),
                        IRNode(kind=IRNodeKind.SECTION, label="8"),
                        IRNode(kind=IRNodeKind.SECTION, label="9"),
                        IRNode(kind=IRNodeKind.SECTION, label="13"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="14"),
                        IRNode(kind=IRNodeKind.SECTION, label="15"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="23"),
                        IRNode(kind=IRNodeKind.SECTION, label="24"),
                        IRNode(kind=IRNodeKind.SECTION, label="25"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="26"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="9",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="43"),),
                ),
            ),
        )
    )
    amendment_tree = etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    result = normalize_and_compile_ops(
        johto,
        amendment_tree,
        master,
        "2099/7",
        "Explicit scope rewrite required guard drill",
        False,
        parent_id="2000/1",
        strict_profile=None,
    )
    rewrite_hits = [
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.EXPLICIT_SCOPE_REWRITE"
    ]
    assert rewrite_hits, (
        "chapter scope stripping did not surface LOWER.EXPLICIT_SCOPE_REWRITE "
        "on the frontend PhaseResult finding ledger"
    )
    witness = rewrite_hits[0]
    scope_tag = str(witness.detail.get("tag") or "")
    assert scope_tag.startswith("chapter_scope_stripped")
    reasons = strict_fail_reasons_from_finding_ledger(
        _DRILL_STRICT_PROFILE,
        compiled_ops=[
            {
                "provenance": serialized_provenance_from_bags(scope_tags=(scope_tag,)),
                "target_unit_kind": str(witness.detail.get("target_unit_kind") or "section"),
                "target_section": str(witness.detail.get("target_norm") or ""),
                "target_chapter": str(witness.detail.get("target_chapter") or ""),
            }
        ],
        canonical_ops=[],
        failures=[],
        findings=list(result.findings()),
    )
    verdict = compute_verdict_from_registry(_DRILL_STRICT_PROFILE, reasons)
    assert "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED" in verdict.barrier_codes, (
        "chapter scope stripping provenance did not surface "
        "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED on the strict verdict barrier"
    )


def drill_chapter_seed_repair_execute_replay_lane() -> None:
    """ELAB.CHAPTER_SEED_REPAIR reaches the replay finding ledger.

    Production lane: ``execute_replay_plan`` records chapter-seed repair
    observations from ``seed_missing_chapters`` diagnostics before replay
    (witness:
    ``test_fi_replay_pipeline.py::test_execute_replay_plan_records_chapter_seed_repair_findings``).
    """
    from lawvm.core.quirks_disposition import QuirksDisposition
    from lawvm.finland.chapter_seed import ChapterSeedDiagnostic
    from lawvm.finland.process_request import ProcessAmendmentRequest
    from lawvm.finland.process_result_builder import ProcessAmendmentSinks

    findings: list[Finding] = []

    def fake_seed_missing_chapters(
        ir: IRNode,
        mids: list[str],
        corpus: object,
        diagnostics_out: list[ChapterSeedDiagnostic] | None = None,
        ingest_findings_out: list[object] | None = None,
    ) -> tuple[IRNode, set[tuple[str, str]]]:
        assert mids == ["1991/1"]
        assert diagnostics_out is not None
        diagnostics_out.append(
            ChapterSeedDiagnostic(
                rule_id="fi_chapter_seed_inserted_from_amendment_body",
                family="ontology_normalization",
                phase="payload_normalization",
                reason="seeded missing chapter",
                source_statute="1991/1",
                chapter_label="7",
                blocking=False,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.APPLY,
            )
        )
        return ir, {("7", "1991/1")}

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.chapter_seed_skip == {("7", "1991/1")}
        return PhaseResult(output=request.state)

    execute_replay_plan(
        _drill_replay_plan(),
        corpus=cast(Any, object()),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=fake_seed_missing_chapters,
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )

    hits = [finding for finding in findings if finding.kind == "ELAB.CHAPTER_SEED_REPAIR"]
    assert hits, (
        "chapter seed repair diagnostic did not surface ELAB.CHAPTER_SEED_REPAIR "
        "on the replay finding ledger"
    )
    assert hits[0].source_statute == "1991/1"
    assert hits[0].detail["rule_id"] == "fi_chapter_seed_inserted_from_amendment_body"
    assert hits[0].detail["chapter_label"] == "7"


def drill_chapter_seed_source_pathology_execute_replay_lane() -> None:
    """ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY reaches the replay finding ledger.

    Production lane: ``execute_replay_plan`` records blocking chapter-seed
    source-pathology obligations from ``seed_missing_chapters`` diagnostics
    before replay (witness:
    ``test_fi_replay_pipeline.py::test_execute_replay_plan_records_chapter_seed_source_pathology_findings``).
    """
    from lawvm.core.quirks_disposition import QuirksDisposition
    from lawvm.finland.chapter_seed import ChapterSeedDiagnostic
    from lawvm.finland.process_request import ProcessAmendmentRequest
    from lawvm.finland.process_result_builder import ProcessAmendmentSinks

    findings: list[Finding] = []

    def fake_seed_missing_chapters(
        ir: IRNode,
        mids: list[str],
        corpus: object,
        diagnostics_out: list[ChapterSeedDiagnostic] | None = None,
        ingest_findings_out: list[object] | None = None,
    ) -> tuple[IRNode, set[tuple[str, str]]]:
        assert mids == ["1991/1"]
        assert diagnostics_out is not None
        diagnostics_out.append(
            ChapterSeedDiagnostic(
                rule_id="fi_chapter_seed_source_missing",
                family="source_pathology",
                phase="acquisition",
                reason="source unavailable during chapter seed scan",
                source_statute="1991/1",
                blocking=True,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.RECORD,
            )
        )
        return ir, set()

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        return PhaseResult(output=request.state)

    execute_replay_plan(
        _drill_replay_plan(),
        corpus=cast(Any, object()),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=fake_seed_missing_chapters,
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )

    hits = [
        finding for finding in findings if finding.kind == "ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY"
    ]
    assert hits, (
        "chapter seed source-pathology diagnostic did not surface "
        "ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY on the replay finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].source_statute == "1991/1"
    assert hits[0].detail["rule_id"] == "fi_chapter_seed_source_missing"
    assert hits[0].detail["family"] == "source_pathology"
    assert hits[0].detail["phase"] == "acquisition"
    assert hits[0].detail["strict_disposition"] == "block"


def drill_lower_explicit_chunk_scope_required_normalize_and_compile_ops() -> None:
    """LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED reaches the strict verdict barrier.

    Production lane: typed johtolause lowering stamps
    ``chapter_scope_from_explicit_chunk`` on lowered ops; the production
    ``strict_fail_reasons_from_finding_ledger`` then surfaces
    ``LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED`` in consumer-visible
    ``CompileVerdict.barrier_codes``. Witness:
    ``test_fi_compile.py::test_strict_fail_reasons_accept_explicit_chunk_scope_tags``.
    """
    from lawvm.finland.op_provenance import serialized_provenance_from_bags

    johto = "muutetaan 3 luvun 15 §:n numero 16:ksi ja 16 §"
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="15"),
                        IRNode(kind=IRNodeKind.SECTION, label="16"),
                    ),
                ),
            ),
        )
    )
    amendment_tree = etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    result = normalize_and_compile_ops(
        johto,
        amendment_tree,
        master,
        "2099/10",
        "Explicit chunk scope required guard drill",
        False,
        parent_id="2000/1",
        strict_profile=None,
    )
    chunk_hits = [
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.EXPLICIT_CHUNK_SCOPE"
    ]
    assert chunk_hits, (
        "explicit chunk scope did not surface LOWER.EXPLICIT_CHUNK_SCOPE "
        "on the frontend PhaseResult finding ledger"
    )
    witness = chunk_hits[0]
    scope_tag = str(witness.detail.get("tag") or "")
    assert scope_tag == "chapter_scope_from_explicit_chunk"
    reasons = strict_fail_reasons_from_finding_ledger(
        _DRILL_STRICT_PROFILE,
        compiled_ops=[
            {
                "provenance": serialized_provenance_from_bags(scope_tags=(scope_tag,)),
                "target_unit_kind": str(witness.detail.get("target_unit_kind") or "section"),
                "target_section": str(witness.detail.get("target_norm") or ""),
                "target_chapter": str(witness.detail.get("target_chapter") or ""),
            }
        ],
        canonical_ops=[],
        failures=[],
        findings=list(result.findings()),
    )
    verdict = compute_verdict_from_registry(_DRILL_STRICT_PROFILE, reasons)
    assert "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED" in verdict.barrier_codes, (
        "explicit chunk scope provenance did not surface "
        "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED on the strict verdict barrier"
    )


def drill_lower_context_dependent_anchor_normalize_and_compile_ops() -> None:
    """LOWER.CONTEXT_DEPENDENT_ANCHOR reaches the frontend compile finding ledger.

    Production lane: typed johtolause lowering stamps
    ``chapter_scope_from_preamble`` on a grouped part/chapter op;
    ``normalize_and_compile_ops`` then projects
    ``_scope_anchor_dependence_observations`` onto the PhaseResult finding
    ledger. Witness:
    ``test_fi_scope.py::test_assign_chapter_scope_from_johtolause_respects_part_scope``
    and ``test_fi_frontend_observations.py::test_scope_anchor_observations_surface_grouped_part_scope_witness``.
    """
    johto = (
        "muutetaan II osan 1 luvun 1 §:n numero 3:ksi, 2 §:n numero 4:ksi "
        "ja 3 §:n numero 5:ksi, 2 luvun 1 §:n numero 19:ksi"
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="I",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.SECTION, label="1"),
                                IRNode(kind=IRNodeKind.SECTION, label="2"),
                            ),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="II",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.SECTION, label="1"),
                                IRNode(kind=IRNodeKind.SECTION, label="2"),
                                IRNode(kind=IRNodeKind.SECTION, label="3"),
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="2",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="3"),),
                        ),
                    ),
                ),
            ),
        )
    )
    amendment_tree = etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    result = normalize_and_compile_ops(
        johto,
        amendment_tree,
        master,
        "2099/11",
        "Context-dependent anchor guard drill",
        False,
        parent_id="2000/1",
        strict_profile=None,
    )
    hits = [
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.CONTEXT_DEPENDENT_ANCHOR"
    ]
    assert hits, (
        "preamble chapter scope did not surface LOWER.CONTEXT_DEPENDENT_ANCHOR "
        "on the frontend PhaseResult finding ledger"
    )
    assert hits[0].detail.get("tag") == "chapter_scope_from_preamble"
    assert hits[0].detail.get("scope_source") == "preamble"
    assert hits[0].stage == "frontend_scope"


def drill_lower_context_dependent_anchor_resolution_normalize_and_compile_ops() -> None:
    """LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION reaches the strict verdict barrier.

    Production lane: the same typed johtolause lowering path stamps
    ``chapter_scope_from_preamble`` on compiled ops; the production
    ``strict_fail_reasons_from_finding_ledger`` then surfaces
    ``LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION`` in consumer-visible
    ``CompileVerdict.barrier_codes``. Witness:
    ``test_fi_compile.py::test_strict_fail_reasons_detect_known_recovery_paths``.
    """
    from lawvm.finland.op_provenance import serialized_provenance_from_bags

    johto = (
        "muutetaan II osan 1 luvun 1 §:n numero 3:ksi, 2 §:n numero 4:ksi "
        "ja 3 §:n numero 5:ksi, 2 luvun 1 §:n numero 19:ksi"
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="I",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.SECTION, label="1"),
                                IRNode(kind=IRNodeKind.SECTION, label="2"),
                            ),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="II",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.SECTION, label="1"),
                                IRNode(kind=IRNodeKind.SECTION, label="2"),
                                IRNode(kind=IRNodeKind.SECTION, label="3"),
                            ),
                        ),
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="2",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="3"),),
                        ),
                    ),
                ),
            ),
        )
    )
    amendment_tree = etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    result = normalize_and_compile_ops(
        johto,
        amendment_tree,
        master,
        "2099/12",
        "Context-dependent anchor resolution guard drill",
        False,
        parent_id="2000/1",
        strict_profile=None,
    )
    anchor_hits = [
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.CONTEXT_DEPENDENT_ANCHOR"
    ]
    assert anchor_hits, (
        "preamble chapter scope did not surface LOWER.CONTEXT_DEPENDENT_ANCHOR "
        "on the frontend PhaseResult finding ledger"
    )
    witness = anchor_hits[0]
    scope_tag = str(witness.detail.get("tag") or "")
    assert scope_tag == "chapter_scope_from_preamble"
    reasons = strict_fail_reasons_from_finding_ledger(
        _DRILL_STRICT_PROFILE,
        compiled_ops=[
            {
                "provenance": serialized_provenance_from_bags(scope_tags=(scope_tag,)),
                "target_unit_kind": str(witness.detail.get("target_unit_kind") or "section"),
                "target_section": str(witness.detail.get("target_norm") or ""),
                "target_chapter": str(witness.detail.get("target_chapter") or ""),
            }
        ],
        canonical_ops=[],
        failures=[],
        findings=list(result.findings()),
    )
    verdict = compute_verdict_from_registry(_DRILL_STRICT_PROFILE, reasons)
    assert "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION" in verdict.barrier_codes, (
        "chapter_scope_from_preamble provenance did not surface "
        "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION on the strict verdict barrier"
    )


def drill_preamble_body_pre_routing_fallback_acquisition() -> None:
    """FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK reaches the process finding ledger.

    Production lane: ``ProcessAcquisitionContext.acquire`` runs the real sec1
    pre-routing fallback acquisition path (witness:
    ``test_build_amendment_acquisition_result_uses_sec1_pre_routing_fallback``)
    and ``ProcessFindingRecorder.record_sec1_fallback`` projects the blocking
    obligation onto ``process_findings``.
    """
    xml_bytes = (
        b'<akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b'<formula name="enactingClause">Ymp\xc3\xa4rist\xc3\xb6ministerin esittelyst\xc3\xa4 s\xc3\xa4\xc3\xa4det\xc3\xa4\xc3\xa4n:</formula>'
        b"<body>"
        b'<section eId="sec_1"><num>1 \xc2\xa7</num>'
        b"<content>muutetaan rakennuslain (370/1958) 3 \xc2\xa7 seuraavasti:</content>"
        b"</section></body></akn>"
    )
    recorder = ProcessFindingRecorder(process_findings=[])
    ProcessAcquisitionContext(
        amendment_id="1993/949",
        parent_id="1958/370",
        parent_title="Rakennuslaki",
        parent_issue_date="1958-01-01",
        xml_bytes=xml_bytes,
        strict_profile=None,
        processed_amendment_titles={},
        effect_relation_signals=[],
        finding_recorder=recorder,
        record_finding=recorder.record,
        replay_print=lambda _message: None,
        tree_title=lambda _tree: "Rakennuslain muuttamisesta",
        amendment_lacks_operative_structure=lambda _tree: (False, []),
    ).acquire()
    hits = [
        finding
        for finding in recorder.process_findings
        if finding.kind == "FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK"
        and finding.source_statute == "1993/949"
    ]
    assert hits, (
        "sec1 pre-routing fallback acquisition did not surface "
        "FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK on the process finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].detail.get("fallback_stage") == "pre_routing"
    assert hits[0].detail.get("fallback_applied") is True
    assert hits[0].detail.get("original_johtolause") == (
        "Ympäristöministerin esittelystä säädetään:"
    )
    assert "rakennuslain (370/1958) 3 §" in str(hits[0].detail.get("sec1_fallback_text"))


def drill_semantic_collapse_move_renumber_frontend_extraction() -> None:
    """PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER reaches the frontend extraction ledger.

    Production lane: ``_semantic_collapse_move_or_renumber_observations`` (wired from
    frontend compile) emits when a move/renumber clause collapses to duplicate
    scoped REPLACE ops (witness:
    ``test_semantic_collapse_move_or_renumber_observations_flag_renumber_backref_clauses``).
    """
    ops = [
        AmendmentOp(
            op_id="",
            op_type=OpType.REPLACE,
            target_section="2",
            target_kind=TargetKind.SECTION,
            target_chapter="1",
        ),
        AmendmentOp(
            op_id="",
            op_type=OpType.REPLACE,
            target_section="2",
            target_kind=TargetKind.SECTION,
            target_chapter="1",
            target_paragraph=1,
        ),
        AmendmentOp(
            op_id="",
            op_type=OpType.REPLACE,
            target_section="3",
            target_kind=TargetKind.SECTION,
            target_chapter="1",
        ),
        AmendmentOp(
            op_id="",
            op_type=OpType.REPLACE,
            target_section="3",
            target_kind=TargetKind.SECTION,
            target_chapter="1",
            target_paragraph=3,
        ),
    ]
    johto = (
        "muutetaan II osan 1 luvun 2 §:n numero 4:ksi ja mainitun pykälän 1 momentti, "
        "3 §:n numero 5:ksi ja mainitun pykälän 3 momentti"
    )
    findings = _semantic_collapse_move_or_renumber_observations(ops, johto, "2019/371")
    hits = sorted(
        [finding for finding in findings if finding.kind == "PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER"],
        key=lambda item: str(item.detail.get("target_norm") or ""),
    )
    assert len(hits) == 2
    assert hits[0].role == "observation"
    assert hits[0].stage == "frontend_extraction"
    assert hits[0].source_statute == "2019/371"
    assert hits[0].detail.get("collapse_kind") == "renumber_backref_clause"
    assert hits[0].detail.get("target_norm") == "2"
    assert hits[1].detail.get("target_norm") == "3"


def drill_coverage_unresolved_body_gap_uncovered_body_recovery() -> None:
    """COVERAGE.UNRESOLVED_BODY_GAP reaches the recovery finding ledger.

    Production lane: ``recover_uncovered_body_ops`` surfaces an unresolved
    ambiguous body-coverage gap on ``findings_out`` when typed recovery cannot
    adopt the unit (witness:
    ``test_uncovered_body_surfaces_unresolved_coverage_gap_obligations``).
    """
    from unittest.mock import patch as _patch

    from lawvm.core.coverage import CoverageClaim, CoverageGap, CoverageReport, CoverageUnit
    from lawvm.finland.uncovered_body_recovery import (
        UncoveredBodyRecoveryRequest,
        UncoveredBodyRecoverySinks,
        recover_uncovered_body_ops,
    )

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    ctx = StatuteContext(
        id="guard-liveness/unresolved-body-gap",
        title="Unresolved body gap drill",
        base_ir=state.ir,
        base_xml_bytes=b"<body/>",
    )
    muutos_tree = etree.fromstring(
        """
        <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <section>
              <num>4 a §</num>
              <subsection><content><p>foo</p></content></subsection>
            </section>
          </body>
        </akn>
        """
    )

    def _fake_analyze_coverage(
        _units: list[CoverageUnit],
        _claims: list[CoverageClaim],
        **_kwargs: object,
    ) -> CoverageReport:
        unit = CoverageUnit(
            unit_id="section_4a",
            kind="section",
            observed_label="4a",
            parent_label=None,
            payload_ref=None,
            tags=frozenset(),
        )
        return CoverageReport(
            units=(unit,),
            claims=(),
            gaps=(
                CoverageGap(
                    unit=unit,
                    disposition="ambiguous_uncovered",
                    suggested_target=None,
                    evidence=("ambiguous_uncovered",),
                ),
            ),
        )

    findings: list[Finding] = []
    with _patch(
        "lawvm.finland.uncovered_body_recovery.analyze_coverage",
        _fake_analyze_coverage,
    ):
        result = recover_uncovered_body_ops(
            UncoveredBodyRecoveryRequest(
                state=state,
                ctx=ctx,
                ops=[],
                source_model=AmendmentSourceModel.from_tree(muutos_tree),
                amendment_id="2021/1215",
            ),
            UncoveredBodyRecoverySinks(findings_out=findings),
        )
    assert result.recovered_ops == ()
    hits = [finding for finding in findings if finding.kind == "COVERAGE.UNRESOLVED_BODY_GAP"]
    assert hits, (
        "uncovered-body recovery did not surface COVERAGE.UNRESOLVED_BODY_GAP "
        "on the recovery finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].source_statute == "2021/1215"
    assert hits[0].detail.get("disposition") == "ambiguous_uncovered"
    assert hits[0].detail.get("unit_kind") == "section"
    assert hits[0].detail.get("observed_label") == "4a"
    assert "COVERAGE.UNRESOLVED_BODY_GAP" in _verdict_barrier_codes_from_findings(
        findings=hits
    )


def drill_apply_uncovered_body_recovery_recover_uncovered_body_ops() -> None:
    """APPLY.UNCOVERED_BODY_RECOVERY reaches the recovery finding ledger.

    Production lane: ``recover_uncovered_body_ops`` appends uncovered-body INSERT
    candidates and records the blocking recovery obligation on ``findings_out``
    (witness: ``test_uncovered_body_insert_accepts_spaced_lettered_sibling_section_refs``).
    """
    from lawvm.finland.uncovered_body_recovery import (
        UncoveredBodyRecoveryRequest,
        UncoveredBodyRecoverySinks,
        recover_uncovered_body_ops,
    )

    state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="4",
                    children=(IRNode(kind=IRNodeKind.NUM, text="4 §"),),
                ),
            ),
        )
    )
    ctx = StatuteContext(
        id="guard-liveness/uncovered-body-recovery",
        title="Uncovered body recovery drill",
        base_ir=state.ir,
        base_xml_bytes=b"<body/>",
    )
    muutos_tree = etree.fromstring(
        """
        <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <preamble>
            <formula>
              <blockContainer>
                <block name="insertions">
                  lisätään lakiin uusi 4 a ja 4 b § seuraavasti:
                </block>
              </blockContainer>
            </formula>
          </preamble>
          <body>
            <section>
              <num>4 a §</num>
              <subsection><content><p>foo</p></content></subsection>
            </section>
            <section>
              <num>4 b §</num>
              <subsection><content><p>bar</p></content></subsection>
            </section>
          </body>
        </akn>
        """
    )
    findings: list[Finding] = []
    result = recover_uncovered_body_ops(
        UncoveredBodyRecoveryRequest(
            state=state,
            ctx=ctx,
            ops=[],
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            amendment_id="2021/1215",
        ),
        UncoveredBodyRecoverySinks(findings_out=findings),
    )
    assert [rop.op_id for rop in result.recovered_ops] == [
        "uncovered_insert_4a",
        "uncovered_insert_4b",
    ]
    hits = [finding for finding in findings if finding.kind == "APPLY.UNCOVERED_BODY_RECOVERY"]
    assert len(hits) == 2
    assert all(hit.role == "obligation" and hit.blocking for hit in hits)
    assert all(hit.source_statute == "2021/1215" for hit in hits)
    assert {hit.detail.get("op_id") for hit in hits} == {
        "uncovered_insert_4a",
        "uncovered_insert_4b",
    }
    assert "APPLY.UNCOVERED_BODY_RECOVERY" in _verdict_barrier_codes_from_findings(
        findings=hits
    )


def drill_coverage_high_uncovered_body_degraded_recover_uncovered_body_ops() -> None:
    """COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED reaches the recovery finding ledger.

    Production lane: ``recover_uncovered_body_ops`` builds a chapter-level INSERT
    plan with a high uncovered-body ratio and records the blocking degradation
    obligation on ``findings_out`` (witness:
    ``test_recover_uncovered_body_ops_emits_high_uncovered_observation``).
    """
    from lawvm.finland.uncovered_body_recovery import (
        UncoveredBodyRecoveryRequest,
        UncoveredBodyRecoverySinks,
        recover_uncovered_body_ops,
    )

    ns = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
    n_sections = 12
    section_elems = "".join(
        f'<section xmlns="{ns}"><num>{i} §</num>'
        f'<subsection><content><p>text {i}</p></content></subsection></section>'
        for i in range(1, n_sections + 1)
    )
    muutos_bytes = (
        f'<akn xmlns="{ns}">'
        f'<preamble><formula><blockContainer><block name="insertions">'
        f"lisätään {n_sections} uutta pykälää</block></blockContainer></formula></preamble>"
        f'<body><chapter><num>3 luku</num>{section_elems}</chapter></body>'
        f"</akn>"
    ).encode()
    muutos_tree = etree.fromstring(muutos_bytes)
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    ctx = StatuteContext(
        id="guard-liveness/high-uncovered-body",
        title="High uncovered body degradation drill",
        base_ir=state.ir,
        base_xml_bytes=b"<body/>",
    )
    findings: list[Finding] = []
    observations: list[dict[str, object]] = []
    recover_uncovered_body_ops(
        UncoveredBodyRecoveryRequest(
            state=state,
            ctx=ctx,
            ops=[
                AmendmentOp(
                    op_id="",
                    op_type=OpType.INSERT,
                    target_kind=TargetKind.CHAPTER,
                    target_section="3",
                )
            ],
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            amendment_id="2002/1244",
        ),
        UncoveredBodyRecoverySinks(
            findings_out=findings,
            observations_out=observations,
        ),
    )
    assert any(
        observation.get("kind") == "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED"
        for observation in observations
    )
    hits = [
        finding
        for finding in findings
        if finding.kind == "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED"
    ]
    assert len(hits) == 1
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].source_statute == "2002/1244"
    assert hits[0].detail.get("total_units", 0) > 10
    assert hits[0].detail.get("uncov_ratio", 0) > 0.5
    assert "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED" in _verdict_barrier_codes_from_findings(
        findings=hits
    )


def drill_apply_relabel_skipped_apply_lane() -> None:
    """APPLY.RELABEL_SKIPPED reaches the process finding ledger.

    Production lane: ``apply_op`` stamps a governed relabel skip on the mutation
    event when the typed relabel source section is absent, and
    ``ProcessResultBuilder.build`` projects the fallback tag onto the amendment
    finding ledger (witness:
    ``test_apply_op_typed_section_relabel_missing_source_emits_target_address``).
    """
    from lawvm.core.canonical_intent import (
        CoverageMode,
        ExecutionContract,
        IntentKind,
        NodeTarget,
        OccupancyClass,
        OccupancyPolicy,
        Relabel,
    )
    from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
    from lawvm.finland.apply import apply_op
    from lawvm.finland.apply_events import ApplyMutationEvent
    from lawvm.finland.migration_ledger import MigrationLedger
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.process_result_builder import (
        ProcessCompatSinks,
        ProcessResultBuilder,
        ProcessSignalBuffers,
    )

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    ctx = StatuteContext(
        id="guard-liveness/relabel-skipped",
        title="Relabel skipped drill",
        base_ir=state.ir,
        base_xml_bytes=b"<body/>",
    )
    lo = LegalOperation(
        op_id="renumber_73_to_61_missing",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("chapter", "7"), ("section", "73"))),
        destination=LegalAddress(path=(("chapter", "7"), ("section", "61"))),
        source=OperationSource(statute_id="1994/318"),
    )
    op = AmendmentOp(
        op_id="renumber_73_to_61_missing",
        op_type=OpType.RENUMBER,
        target_section="73",
        target_unit_kind="section",
        target_chapter="7",
        source_statute="1994/318",
        lo=lo,
    )
    intent = Relabel(
        kind=IntentKind.RELABEL,
        source=NodeTarget(address=LegalAddress(path=(("chapter", "7"), ("section", "73")))),
        destination=NodeTarget(address=LegalAddress(path=(("chapter", "7"), ("section", "61")))),
        contract=ExecutionContract(
            occupancy=OccupancyPolicy(
                primary_expected_from=frozenset(
                    {
                        OccupancyClass.ABSENT,
                        OccupancyClass.SUBSTANTIVE,
                        OccupancyClass.TOMBSTONE,
                        OccupancyClass.SCAFFOLD,
                    }
                ),
                allowed_from=frozenset(OccupancyClass),
                result=OccupancyClass.SUBSTANTIVE,
            ),
            coverage=CoverageMode.EXACT,
        ),
    )
    rop = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="73",
        target_chapter="7",
        target_address=LegalAddress(path=(("chapter", "7"), ("section", "73"))),
        destination_address=LegalAddress(path=(("chapter", "7"), ("section", "61"))),
    )
    rop.intent = intent
    mutation_events: list[ApplyMutationEvent] = []
    apply_op(
        state,
        op,
        ctx,
        None,
        replay_mode="legal_pit",
        mutation_events_out=mutation_events,
        rop=rop,
    )
    assert mutation_events
    event = mutation_events[0]
    assert event.used_fallback_tags == ("APPLY.RELABEL_SKIPPED", "source_section_missing")

    result = ProcessResultBuilder(
        amendment_id="1994/318",
        buffers=ProcessSignalBuffers.empty(),
        migration_ledger=MigrationLedger(),
        migration_ledger_initial_len=0,
        sinks=ProcessCompatSinks(
            failed_ops_out=None,
            source_pathologies_out=None,
            elaboration_observations_out=None,
            sparse_slot_bindings_out=None,
            sparse_leftovers_out=None,
            commencement_expiry_overrides_out=None,
            mutation_events_out=mutation_events,
            mutation_invariant_reports_out=None,
        ),
    ).build(output_state=state)

    hits = [finding for finding in result.findings() if finding.kind == "APPLY.RELABEL_SKIPPED"]
    assert len(hits) == 1
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].source_statute == "1994/318"
    assert hits[0].detail.get("reason_code") == "source_section_missing"
    assert hits[0].detail.get("op_id") == "renumber_73_to_61_missing"
    assert "APPLY.RELABEL_SKIPPED" in _verdict_barrier_codes_from_findings(findings=hits)


def drill_apply_strict_rejected_uncovered_body_apply_lane() -> None:
    """APPLY.STRICT_REJECTED_UNCOVERED_BODY reaches the apply finding ledger.

    Production lane: ``_apply_ops_to_tree_typed`` runs supplemental uncovered-body
    recovery under a strict profile with ``allows_uncovered_body_recovery=False``
    and records the blocking rejection on ``findings_out`` (witness:
    ``test_fi_decomposition::test_apply_ops_to_tree_emits_uncovered_body_strict_rejection_as_finding``).
    """
    import lawvm.finland.apply_ops_executor as apply_ops_executor
    from lawvm.core.compile_result import StrictProfile
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    ctx = StatuteContext(
        id="guard-liveness/strict-uncovered-body",
        title="Strict uncovered-body rejection drill",
        base_ir=state.ir,
        base_xml_bytes=b"<body/>",
    )
    muutos_tree = etree.fromstring(
        """
        <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <section>
              <num>3 §</num>
              <subsection><content><p>Uusi teksti.</p></content></subsection>
            </section>
          </body>
        </akn>
        """
    )
    findings: list[Finding] = []
    apply_ops_executor._apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=ctx,
            resolved=[],
            ops=[
                AmendmentOp(
                    op_id="replace_3",
                    op_type=OpType.REPLACE,
                    target_kind=TargetKind.SECTION,
                    target_section="3",
                )
            ],
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            johto="muutetaan 3 § seuraavasti:",
            amendment_id="2010/100",
            source_title="Laki",
            amendment_issue_date=None,
            amendment_effective_date=None,
            amendment_expiry_date=None,
            replay_mode="official_consolidation",
            strict_profile=StrictProfile(
                name="strict",
                allows_uncovered_body_recovery=False,
            ),
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(findings_out=findings),
    )
    hits = [
        finding for finding in findings if finding.kind == "APPLY.STRICT_REJECTED_UNCOVERED_BODY"
    ]
    assert hits, (
        "strict apply lane did not surface APPLY.STRICT_REJECTED_UNCOVERED_BODY "
        "on the finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].source_statute == "2010/100"
    assert "APPLY.STRICT_REJECTED_UNCOVERED_BODY" in _verdict_barrier_codes_from_findings(
        findings=hits
    )


def drill_apply_fallback_whole_section_replace_uncovered_body_recovery() -> None:
    """APPLY.FALLBACK_WHOLE_SECTION_REPLACE reaches the recovery finding ledger.

    Production lane: ``recover_uncovered_body_ops`` emits a whole-section replace
    recovery op (``uncovered_replace_*``) and records the blocking fallback
    obligation on ``findings_out`` (witness:
    ``test_fi_grafter_fallback::test_uncovered_body_whole_chapter_replace_stamps_exact_tail_policy``).
    """
    from lawvm.finland.uncovered_body_recovery import (
        UncoveredBodyRecoveryRequest,
        UncoveredBodyRecoverySinks,
        recover_uncovered_body_ops,
    )

    state = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="16",
                    children=(
                        IRNode(kind=IRNodeKind.NUM, text="16 luku"),
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="6",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="6 §"),
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="4",
                                    children=(),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    ctx = StatuteContext(
        id="guard-liveness/fallback-whole-section-replace",
        title="Fallback whole-section replace drill",
        base_ir=state.ir,
        base_xml_bytes=b"<body/>",
    )
    muutos_tree = etree.fromstring(
        """
        <akn xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <preamble>
            <formula>
              <blockContainer>
                <block name="modifications">
                  muutetaan 16 luku seuraavasti:
                </block>
              </blockContainer>
            </formula>
          </preamble>
          <body>
            <chapter>
              <num>16 luku</num>
              <section>
                <num>6 §</num>
                <subsection>
                  <content><p>new first moment</p></content>
                </subsection>
              </section>
            </chapter>
          </body>
        </akn>
        """
    )
    findings: list[Finding] = []
    result = recover_uncovered_body_ops(
        UncoveredBodyRecoveryRequest(
            state=state,
            ctx=ctx,
            ops=[],
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            amendment_id="2006/1363",
        ),
        UncoveredBodyRecoverySinks(findings_out=findings),
    )
    assert [rop.op_id for rop in result.recovered_ops] == ["uncovered_replace_6"]
    hits = [
        finding
        for finding in findings
        if finding.kind == "APPLY.FALLBACK_WHOLE_SECTION_REPLACE"
    ]
    assert hits, (
        "uncovered-body replace recovery did not surface "
        "APPLY.FALLBACK_WHOLE_SECTION_REPLACE on the recovery finding ledger"
    )
    assert hits[0].role == "obligation"
    assert hits[0].blocking is True
    assert hits[0].source_statute == "2006/1363"
    assert hits[0].detail.get("op_id") == "uncovered_replace_6"
    assert hits[0].detail.get("target_norm") == "6"
    assert "APPLY.FALLBACK_WHOLE_SECTION_REPLACE" in _verdict_barrier_codes_from_findings(
        findings=hits
    )


def drill_chapter_membership_residual_apply_ledger() -> None:
    """APPLY.CHAPTER_MEMBERSHIP_RESIDUAL reaches the production apply ledger.

    Production lane: ``_apply_ops_to_tree_typed`` runs the chapter-membership
    precreate against a typed move whose destination chapter is not declared.
    The live residual recorder projects the withheld candidate onto the apply
    finding sink, and the strict verdict lane surfaces the code. A separate
    raw-only run remains negative: johtolause text without a resolved transfer
    is evidence, not an apply authority carrier.
    """
    import datetime as dt

    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.johtolause import extract_legal_ops
    from lawvm.finland.ops import ResolvedOp
    from tests.test_fi_session_regressions_2026_04 import _body, _chapter, _sec

    state = ReplayState(ir=_body(_chapter("6", _sec("1a")), _chapter("9")))
    transfer_clause = (
        "muutetaan 6 luvun 1 a §, joka samalla siirretään 9 lukuun "
        "seuraavasti:"
    )
    lo = extract_legal_ops(transfer_clause)[0]
    op = AmendmentOp.from_lo(lo, 0)[0]
    resolved = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1a",
        target_chapter="6",
        target_address=lo.target,
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <chapter>
                <num>8 luku</num>
                <section><num>1 §</num></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    findings: list[Finding] = []
    failed_ops = []
    lo_ops = []
    mutation_events = []
    output_state = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=StatuteContext(
                id="2025/909",
                title="Synthetic parent",
                base_ir=state.ir,
                base_xml_bytes=b"<akomaNtoso/>",
            ),
            resolved=[resolved],
            ops=[op],
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            johto=transfer_clause,
            amendment_id="2025/909",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2025, 9, 9),
            amendment_effective_date=dt.date(2025, 9, 10),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(
            lo_ops_out=lo_ops,
            failed_ops_out=failed_ops,
            source_pathologies_out=[],
            mutation_events_out=mutation_events,
            findings_out=findings,
        ),
    )
    hits = [
        finding
        for finding in findings
        if finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
    ]
    assert hits, "withheld chapter-membership candidate did not reach the apply ledger"
    assert hits[0].blocking is True
    assert hits[0].detail.get("reason_code") == "move_destination_not_bound"
    assert output_state is state
    assert lo_ops == []
    assert mutation_events == []
    assert [failure.reason_code for failure in failed_ops] == [
        "required_chapter_transfer_unresolved"
    ]
    assert "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL" in _verdict_barrier_codes_from_findings(
        findings=hits
    )

    raw_only_findings: list[Finding] = []
    _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=StatuteContext(
                id="2025/909-raw-only",
                title="Synthetic parent",
                base_ir=state.ir,
                base_xml_bytes=b"<akomaNtoso/>",
            ),
            resolved=[],
            ops=[],
            source_model=AmendmentSourceModel.from_tree(
                etree.fromstring(
                    """
                    <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
                      <act><body><chapter><num>9 luku</num>
                        <section><num>1 §</num></section>
                      </chapter></body></act>
                    </akomaNtoso>
                    """
                )
            ),
            johto="muutetaan 1 a §, joka samalla siirretään 9 lukuun seuraavasti:",
            amendment_id="2025/909-raw-only",
            source_title="Synthetic raw-only amendment",
            amendment_issue_date=dt.date(2025, 9, 9),
            amendment_effective_date=dt.date(2025, 9, 10),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(
            lo_ops_out=[],
            failed_ops_out=[],
            source_pathologies_out=[],
            mutation_events_out=[],
            findings_out=raw_only_findings,
        ),
    )
    assert not [
        finding
        for finding in raw_only_findings
        if finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
    ]


def drill_operation_identity_ambiguous_ordering_kernel() -> None:
    """APPLY.OPERATION_IDENTITY_AMBIGUOUS reaches the shared ordering surface.

    Production lane: ``order_ops`` is the frontend-neutral ordering kernel the
    EE/SE/NO/US/EU grafters call. A duplicate-op-id population is withheld with
    one blocking adjudication per occurrence and conserved rejection receipts;
    the EE grafter copies these findings into its ``adjudications_out``.
    """
    from lawvm.core.op_ordering import order_ops
    from lawvm.estonia.ordering import ee_ordering_profile

    def replace_op(sequence: int, label: str) -> LegalOperation:
        return LegalOperation(
            op_id="shared-id",
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", label),)),
            source=OperationSource(
                statute_id=f"2025/{sequence}",
                effective="2026-01-01",
            ),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label=label,
                text=f"{label} § live",
            ),
        )

    result = order_ops(
        [replace_op(1, "1"), replace_op(2, "2")],
        ee_ordering_profile(),
    )
    assert result.ops == ()
    assert {
        rejected.reason_code for rejected in result.dispositions.rejected_items
    } == {"APPLY.OPERATION_IDENTITY_AMBIGUOUS"}
    hits = [
        finding
        for finding in result.findings
        if finding.kind == "APPLY.OPERATION_IDENTITY_AMBIGUOUS"
    ]
    assert hits, "identity-ambiguous ordering did not surface its adjudication"
    assert all(finding.blocking for finding in hits)
    assert {finding.op_id for finding in hits} == {""}


def drill_maintained_binding_missing_process_ledger() -> None:
    """EVID.FI_AMENDMENT_VERTICAL_MAINTAINED_BINDING_MISSING reaches the process ledger.

    Production lane: ``process_muutoslaki`` sees the maintained selected-family
    requirement for ``2026/87`` / ``2023/127`` but no complete handoff bundle;
    the amendment-vertical gate emits the blocking obligation and the strict
    verdict lane surfaces it.
    """
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        MAINTAINED_BINDING_MISSING_FINDING_KIND,
    )
    from tests.test_fi_parser_denominator_eligibility import _run_process

    run = _run_process(
        "2026/87",
        "2023/127",
        request_present=True,
        attach_maintained_handoff=False,
    )
    ledger = run.result.findings()
    hits = [
        finding
        for finding in ledger
        if finding.kind == MAINTAINED_BINDING_MISSING_FINDING_KIND
    ]
    assert hits, "missing maintained binding did not reach the process ledger"
    assert hits[0].blocking is True
    assert "EVID.FI_AMENDMENT_VERTICAL_MAINTAINED_BINDING_MISSING" in (
        _verdict_barrier_codes_from_findings(findings=list(ledger))
    )


def drill_original_operation_capture_denominator_hash_unbound_process_ledger() -> None:
    """FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND reaches the ledger.

    Production lane: ``process_muutoslaki`` parses a real amendment clause and
    the capture guard sees a denominator account bound to a different parser
    input; the live refusal custody projects the blocking finding onto the
    process ledger, and the strict verdict lane surfaces the code.
    """
    from lawvm.finland.frontend_compile import (
        FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
    )
    from tests.test_fi_parser_denominator_receiving import (
        _install_foreign_account_parse,
        _run_process,
    )

    monkeypatch = pytest.MonkeyPatch()
    try:
        _install_foreign_account_parse(monkeypatch)
        run = _run_process(
            "2019/222",
            "2004/699",
            strict_profile=StrictProfile(name="strict"),
        )
    finally:
        monkeypatch.undo()
    ledger = run.surface.result.findings()
    hits = [
        finding
        for finding in ledger
        if finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
    ]
    assert hits, "unbound capture denominator did not reach the process ledger"
    assert hits[0].blocking is True
    assert FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND in (
        _verdict_barrier_codes_from_findings(
            findings=list(ledger),
        )
    )


# ---------------------------------------------------------------------------
# Declarative fire-drill registry
# ---------------------------------------------------------------------------

# code -> fire-drill callable that drives the production lane to the guarded
# state and asserts the finding reaches its consumer-visible surface.
FIRE_DRILLS: Dict[str, Callable[[], None]] = {
    "LINEAGE.CYCLE": drill_lineage_cycle_replay_products_build,
    "LINEAGE.BRANCH_AMBIGUITY": drill_lineage_branch_ambiguity_path_hint,
    "APPLY.TREE_INVARIANT_VIOLATION": drill_tree_invariant_violation_duplicate_label,
    "APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED": drill_effect_lifecycle_target_unresolved_apply_lane,
    "APPLY.FAILED_OPERATION": drill_failed_operation_apply_lane,
    "APPLY.META_REPEAL_EFFECT_UNRESOLVED": drill_meta_repeal_effect_unresolved_route_rejection_barrier,
    "APPLY.PENDING_AMENDMENT_CROSS_ACT_TARGET_MISMATCH": (
        drill_pending_amendment_cross_act_target_mismatch_barrier
    ),
    "APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED": drill_pending_amendment_effect_unresolved_route_rejection_barrier,
    "APPLY.SOURCE_CORRECTED_BY_PATCH": drill_source_corrected_by_patch_execute_replay_lane,
    "APPLY.SOURCE_INCOMPLETE": drill_source_incomplete_num_collision_route_rejection_barrier,
    "APPLY.SOURCE_PATHOLOGY_DETECTED": drill_source_pathology_detected_apply_lane,
    "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED": (
        drill_atomic_subsection_relabel_wave_blocked_apply_lane
    ),
    "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL": (
        drill_chapter_membership_residual_apply_ledger
    ),
    "APPLY.OPERATION_IDENTITY_AMBIGUOUS": (
        drill_operation_identity_ambiguous_ordering_kernel
    ),
    "ELAB.LEADING_SUBSECTION_HEADING_PAYLOAD": drill_leading_subsection_heading_payload_elaboration,
    "ELAB.FOLD_SINGLE_INSERT_SUBSECTION_LIST_TAIL": drill_fold_single_insert_subsection_list_tail_payload_elaboration,
    "ELAB.FOLD_MULTI_TARGET_SUBSECTION_LIST_WRAPUPS": drill_fold_multi_target_subsection_list_wrapups_payload_elaboration,
    "ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD": (
        drill_heading_tagged_subsection_payload_elaboration
    ),
    "ELAB.INSERT_BEFORE_MOVED_SAME_TARGET_SLOT": (
        drill_insert_before_moved_same_target_slot_payload_elaboration
    ),
    "ELAB.MIXED_SPARSE_SLOT_CROSS_PARAGRAPH": (
        drill_mixed_sparse_slot_cross_paragraph_payload_elaboration
    ),
    "LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION": drill_body_chapter_descendant_scope_correction_compile_group_recovery,
    "LOWER.BODY_CHAPTER_REPLACE_TO_INSERT_MOVE": (
        drill_body_chapter_replace_to_insert_move_compile_group_recovery
    ),
    "LOWER.CARRY_FORWARD_LIVE_SECTION_RETARGET": (
        drill_carry_forward_live_section_retarget_compile_group_recovery
    ),
    "LOWER.CONTEXT_DEPENDENT_ANCHOR": (
        drill_lower_context_dependent_anchor_normalize_and_compile_ops
    ),
    "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION": (
        drill_lower_context_dependent_anchor_resolution_normalize_and_compile_ops
    ),
    "LOWER.EXPLICIT_SCOPE_REWRITE": (
        drill_lower_explicit_scope_rewrite_normalize_and_compile_ops
    ),
    "LOWER.SCOPE_CARRY_FORWARD": (
        drill_lower_scope_carry_forward_normalize_and_compile_ops
    ),
    "LOWER.EXPLICIT_CHUNK_SCOPE": (
        drill_lower_explicit_chunk_scope_normalize_and_compile_ops
    ),
    "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED": (
        drill_lower_explicit_chunk_scope_required_normalize_and_compile_ops
    ),
    "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED": (
        drill_lower_explicit_scope_rewrite_required_normalize_and_compile_ops
    ),
    "ELAB.CHAPTER_SEED_REPAIR": drill_chapter_seed_repair_execute_replay_lane,
    "ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY": drill_chapter_seed_source_pathology_execute_replay_lane,
    "ELAB.RESTORE_HEADING_FOR_EXPLICIT_FACET": drill_restore_heading_for_explicit_facet_group_elaboration,
    "ELAB.STRICT_REJECTED_OPERATION": drill_strict_rejected_operation_group_elaboration,
    "ELAB.SPARSE_PAYLOAD_LEFTOVER": drill_sparse_payload_leftover_group_elaboration,
    "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED": (
        drill_fi_sparse_emission_custody_unresolved_process_finish
    ),
    "ELAB.NAMED_ROW_EXPRESSION_PAIR_BRIDGE": (
        drill_named_row_expression_pair_bridge_group_elaboration
    ),
    "ELAB.SPARSE_OMISSION_TAIL_CLAIM": drill_sparse_omission_tail_claim_group_surface,
    "ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION": (
        drill_typed_descendant_payload_projection
    ),
    "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED": (
        drill_paired_expression_operation_structure_required
    ),
    "ELAB.SPARSE_OMISSION_TAIL_PRUNED_FROM_CARRIER": drill_sparse_omission_tail_pruned_from_carrier_compile_surface,
    "ELAB.SPARSE_PLAIN_SUBSECTION_SHELL_CONTINUATION_MERGE": (
        drill_sparse_plain_subsection_shell_continuation_merge_payload_elaboration
    ),
    "ELAB.DROP_ITEM_REPLACES_MISSING": drill_drop_item_replaces_missing_payload_elaboration,
    "ELAB.DROP_REDUNDANT_ITEM_OPS_IN_SPARSE_SLOT": (
        drill_drop_redundant_item_ops_in_sparse_slot_payload_elaboration
    ),
    "ELAB.NORMALIZE_ITEM_LIKE_TARGET": drill_normalize_item_like_target_payload_elaboration,
    "ELAB.NUMBERED_TABLE_TARGET_MERGE": (
        drill_numbered_table_target_merge_payload_elaboration
    ),
    "ELAB.DUPLICATE_TABLE_NOTE_BLOCK_PRUNED": (
        drill_duplicate_table_note_block_pruned_payload_elaboration
    ),
    "ELAB.LEADING_OMISSION_ANCHOR_PREFIX_MERGE": (
        drill_leading_omission_anchor_prefix_merge_payload_elaboration
    ),
    "ELAB.SPARSE_DESCENDANT_LABEL_OMISSION_MERGE": (
        drill_sparse_descendant_label_omission_merge_payload_elaboration
    ),
    "ELAB.UNLABELED_ADJACENT_SECTION_CONTINUATION": (
        drill_unlabeled_adjacent_section_continuation_payload_lookup
    ),
    "ELAB.WRAPPER_ORPHAN_SUBSECTION_CONTINUATION": (
        drill_wrapper_orphan_subsection_continuation_payload_lookup
    ),
    "ELAB.AMBIGUOUS_BINDING": drill_ambiguous_binding_payload_elaboration,
    "ELAB.REBASE_ITEM_TARGET_TO_SPARSE_SLOT_LABEL": (
        drill_rebase_item_target_to_sparse_slot_label_payload_elaboration
    ),
    "ELAB.REBASE_SPARSE_STALE_PREDECESSOR": (
        drill_rebase_sparse_stale_predecessor_payload_elaboration
    ),
    "ELAB.PRUNE_CARRIED_SUBSECTIONS_OUTSIDE_TARGET_MOMENT": (
        drill_prune_carried_subsections_outside_target_moment_payload_elaboration
    ),
    "ELAB.SPLIT_FINAL_LIST_ITEM_TRAILING_SUBSECTION": (
        drill_split_final_list_item_trailing_subsection_payload_elaboration
    ),
    "ELAB.SPLIT_SINGLE_TARGET_SUBSECTION_CARRIED_LIVE_TAIL": (
        drill_split_single_target_subsection_carried_live_tail_payload_elaboration
    ),
    "ELAB.NAMED_ROW_COMPOUND_EXPRESSION_BRIDGE": (
        drill_named_row_compound_expression_bridge_payload_elaboration
    ),
    "ELAB.SPLIT_SPARSE_OMISSION_CONSECUTIVE": (
        drill_split_sparse_omission_consecutive_payload_elaboration
    ),
    "ELAB.SPLIT_TARGET_SUBSECTION_INTRO_LIST_TAIL": (
        drill_split_target_subsection_intro_list_tail_payload_elaboration
    ),
    "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE": (
        drill_align_sparse_omission_to_live_payload_elaboration
    ),
    "ELAB.CONTAINER_PRUNED_SHADOWED": (
        drill_container_pruned_shadowed_payload_elaboration
    ),
    "ELAB.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE": (
        drill_rebase_duplicate_target_shifted_replace_payload_elaboration
    ),
    "ELAB.RENUMBER_DESTINATION_PAYLOAD_SLOT": (
        drill_renumber_destination_payload_slot_payload_elaboration
    ),
    "ELAB.SPLIT_FLATTENED_INSERT_SUBSECTION_TAIL": (
        drill_split_flattened_insert_subsection_tail_payload_elaboration
    ),
    "ELAB.SPLIT_MIXED_SPARSE_SLOT_CROSS_PARAGRAPH_PAYLOAD": (
        drill_split_mixed_sparse_slot_cross_paragraph_payload_elaboration
    ),
    "ELAB.TEXT_TABLE_ROW_CONTINUATION": (
        drill_text_table_row_continuation_payload_elaboration
    ),
    "ELAB.TRAILING_SPARSE_INSERT_BINDING": (
        drill_trailing_sparse_insert_binding_payload_elaboration
    ),
    "ELAB.COLLAPSE_FLATTENED_FIRST_SUBSECTION_LIST": (
        drill_collapse_flattened_first_subsection_list_payload_elaboration
    ),
    "ELAB.LOCAL_DENSE_SUBSECTION_NUMBERING": (
        drill_local_dense_subsection_numbering_payload_elaboration
    ),
    "ELAB.OMISSION_EXPANSION": drill_elab_omission_expansion_uncovered_body_recovery,
    "ELAB.REBASE_REPLACED_RENUMBER_SOURCE": drill_rebase_replaced_renumber_source_inspect_bundle,
    "PARSE.EXTRACTION_FALLBACK": drill_parse_extraction_fallback_normalize_and_compile_ops,
    "PARSE.TARGET_GUESSING": drill_parse_target_guessing_normalize_and_compile_ops,
    "PARSE.FRONTEND_INTERNAL_ERROR": drill_frontend_internal_error_parse_surface,
    "PARSE.PROVISION_SCOPED_EXPIRY_UNLOWERED": drill_provision_scoped_expiry_unlowered,
    "PARSE.STRICT_REJECTED_TARGET_GUESSING": (
        drill_strict_rejected_target_guessing_frontend_compile
    ),
    "PARSE.UNOWNED_BODY_SECTION": drill_unowned_body_section_normalize_and_compile_ops,
    "PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER": (
        drill_semantic_collapse_move_renumber_frontend_extraction
    ),
    "FI.DOTTED_SUBPROVISION_SOURCE_PROOF_BLOCKED": (
        drill_dotted_subprovision_source_proof_blocked_frontend_compile
    ),
    "FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK": (
        drill_preamble_body_pre_routing_fallback_acquisition
    ),
    "TEMPORAL.OPERATION_GROUP_EXPIRY_REPRESENTATIVE_UNRESOLVED": (
        drill_operation_group_expiry_representative_unresolved_frontend_compile
    ),
    "TIME.TEMPORARY_SCOPE_UNRESOLVED": drill_temporary_scope_unresolved_frontend_compile,
    "TIME.SCOPED_COMMENCEMENT_REFUSED": drill_scoped_commencement_refused,
    "FI.COMMENCEMENT_PROVISION_SAVING_EXCEPTION_UNPARSED": (
        drill_commencement_provision_saving_exception_unparsed_replay
    ),
    "COVERAGE.CLAIM_UNMATCHED": drill_coverage_claim_unmatched_totality_audit,
    "COVERAGE.UNIT_UNCLASSIFIED": drill_coverage_unit_unclassified_totality_audit,
    "COVERAGE.UNRESOLVED_BODY_GAP": drill_coverage_unresolved_body_gap_uncovered_body_recovery,
    "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED": (
        drill_coverage_high_uncovered_body_degraded_recover_uncovered_body_ops
    ),
    "APPLY.RELABEL_SKIPPED": drill_apply_relabel_skipped_apply_lane,
    "PROVENANCE.SOURCE_ANCHOR_MISSING": (
        drill_provenance_source_anchor_missing_totality_audit
    ),
    "REPLAY_UNKNOWN_MUTATION_OUTCOME": drill_replay_unknown_mutation_outcome_apply_lane,
    "REPLAY_SKIPPED_OP_MUTATED_TREE": drill_replay_skipped_op_mutated_tree_apply_lane,
    "REPLAY_FAILED_OP_MUTATED_TREE": drill_replay_failed_op_mutated_tree_apply_lane,
    "REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION": drill_replay_missing_primary_target_consumption_apply_lane,
    "REPLAY_APPLY_BOUNDARY_UNRESOLVED": drill_replay_apply_boundary_unresolved_apply_lane,
    "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET": drill_replay_apply_boundary_touch_outside_target_apply_lane,
    "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP": drill_mutation_boundary_violation_at_op_apply_lane,
    "APPLY.OCCUPANCY_TRANSITION_BLOCKED": drill_occupancy_transition_blocked_apply_lane,
    "APPLY.RECEIPT_TOTALITY_REQUIRED": drill_receipt_totality_required_apply_lane,
    "APPLY.PHASE_LOCAL_ADMISSION_REQUIRED": drill_phase_local_admission_required_apply_lane,
    "APPLY.OPERATION_CLOSURE_REQUIRED": drill_operation_closure_required_apply_lane,
    "APPLY.OPERATION_FOOTPRINT_REQUIRED": drill_operation_footprint_required_apply_lane,
    "SOURCE.EXPRESSION_SOURCE_MISSING": drill_expression_source_missing_replay_lane,
    "SOURCE.EXPRESSION_PAIR_CONTRADICTION": drill_expression_pair_contradiction_acquisition,
    "SOURCE.EXPRESSION_BASE_PAIR_CONTRADICTION": (
        drill_expression_base_pair_contradiction_replay_lane
    ),
    "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED": drill_occupancy_policy_unresolved_apply_lane,
    "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED": drill_replay_authorization_proof_required_apply_lane,
    "EVID.FI_AMENDMENT_VERTICAL_MAINTAINED_BINDING_MISSING": (
        drill_maintained_binding_missing_process_ledger
    ),
    "FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND": (
        drill_original_operation_capture_denominator_hash_unbound_process_ledger
    ),
    # AM-01: typed-acceptance gate rejects a Recovered op under a strict profile.
    "APPLY.RECOVERED_OP_REJECTED_IN_STRICT": drill_recovered_op_rejected_in_strict_apply_lane,
    "APPLY.UNCOVERED_BODY_RECOVERY": drill_apply_uncovered_body_recovery_recover_uncovered_body_ops,
    "APPLY.WORD_SUBSTITUTION": (
        drill_apply_word_substitution_strict_fail_reasons_from_structural_enum
    ),
    "APPLY.STRICT_REJECTED_UNCOVERED_BODY": (
        drill_apply_strict_rejected_uncovered_body_apply_lane
    ),
    "APPLY.FALLBACK_WHOLE_SECTION_REPLACE": (
        drill_apply_fallback_whole_section_replace_uncovered_body_recovery
    ),
    "APPLY.STRICT_REJECTED_CORRIGENDUM_PATCH": (
        drill_strict_rejected_corrigendum_patch_full_replay
    ),
    "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE_STRICT_REJECTED": (
        drill_kumotaan_live_unique_scope_strict_rejected
    ),
    "APPLY.KUMOTAAN_SOURCE_DATE_INVALID": (
        drill_kumotaan_source_date_invalid
    ),
    "TIME.AMENDMENT_COMMENCEMENT_SCOPE_UNRESOLVED": (
        drill_amendment_commencement_scope_unresolved
    ),
    "TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED": (
        drill_amendment_effective_date_unresolved
    ),
    "TIME.COMPLEX_AMENDMENT_COMMENCEMENT_UNRESOLVED": (
        drill_complex_amendment_commencement_unresolved
    ),
    "TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY": (
        drill_conflicting_effective_date_authority
    ),
    "TIME.CONTINGENT_EFFECTIVE_DATE": drill_contingent_effective_date,
    "TIME.ESTIMATED_EFFECTIVE_DATE": drill_estimated_effective_date,
    "TIME.MISSING_EFFECTIVE_DATE": drill_missing_effective_date,
    "TIME.ENTRY_INTO_FORCE_AUTHORITY_UNRESOLVED": (
        drill_entry_into_force_authority_unresolved
    ),
    "TIME.UNRESOLVED_COMMENCEMENT_TRIGGER": (
        drill_unresolved_commencement_trigger
    ),
    "TIME.TRIGGER_COVERAGE_INCOMPLETE": (
        drill_trigger_coverage_incomplete_process_compile_signals
    ),
    "TIME.ENTRY_INTO_FORCE_LEGACY_COMPATIBILITY_DEFERRED": (
        drill_entry_into_force_legacy_compatibility_deferred
    ),
    "TIME.TIMELINE_EXECUTION_ISSUE": (
        drill_timeline_execution_issue_replay_products_stage
    ),
    "TIME.RENUMBER_DESTINATION_PAYLOAD_ROOT_MISMATCH": (
        drill_renumber_destination_payload_root_mismatch_timeline_issue
    ),
    "COMPILE.VALUE_UNAVAILABLE": (
        drill_compile_value_unavailable_from_absent_phase_output
    ),
    "TIME.CANDIDATE_IDENTITY_UNRESOLVED": (
        drill_timeline_candidate_identity_unresolved
    ),
    "REPLAY.FOLD_TIMELINE_AUTHORITY_RESIDUAL": (
        drill_fold_timeline_authority_residual_product_projection
    ),
    # Wave-2 apply-authority closure (blocking arms).
    "APPLY.GRANULARITY_ESCALATION_AT_OP": drill_granularity_escalation_at_op_apply_lane,
    "EVID.UNKNOWN_ATTESTATION_POLICY": drill_unknown_attestation_policy_at_op_apply_lane,
    "FW.SURFACE_NODE_REPLAY_AUTHORITY_UNWITNESSED": drill_surface_node_replay_authority_unwitnessed_tree_closure,
    "OVERLAY.EFFECT_EXECUTION_AUTHORIZATION_WITHOUT_PROMOTION": drill_overlay_effect_execution_authorization_without_promotion_tree_closure,
    "OVERLAY.PROMOTION_WITNESS_INCOMPLETE": drill_overlay_promotion_witness_incomplete_tree_closure,
    # D7 / LS-23 COMMENCEMENT.EFFECT_TOTALITY — drives the production
    # compile_timelines lane to surface COMMENCEMENT.OP_WITHOUT_TEMPORAL_
    # AUTHORIZATION for an op with no commence/revive event and no pending
    # classification. Audit-vendored in core/commencement_totality_audit.py;
    # wired in compile_timelines.
    "COMMENCEMENT.OP_WITHOUT_TEMPORAL_AUTHORIZATION": (
        drill_commencement_op_without_temporal_authorization_apply_lane
    ),
    # D8 OVERLAY.DEFAULT_EFFECT_EXECUTION_AUTHORIZATION_FALSE — drives the production
    # compile_timelines lane to surface OVERLAY.UNAUTHORIZED_PROMOTION for
    # an overlay-tagged IRNode carrying effect_execution_authorization=True without a
    # matching ExecutionAuthorization promotion. Audit-vendored in
    # core/overlay_default_effect_execution_authorization_false_audit.py; wired in
    # compile_timelines alongside the D7 commencement audit.
    "OVERLAY.UNAUTHORIZED_PROMOTION": (
        drill_overlay_unauthorized_promotion_apply_lane
    ),
    # D10 COMPARE.DETERMINISTIC_GAP_VS_MANUAL_FRONTIER_PARITY — drives the
    # production broad-baseline summarize_results lane to surface
    # COMPARE.EID_DOUBLE_CLASSIFIED for a statute whose EID appears in >=2 of
    # {deterministic_gap, manual_compilation_frontier, oracle_suspect}. Audit
    # vendored in scripts/uk_broad_baseline.py::assert_classification_exclusive;
    # wired at summarize_results.
    "COMPARE.EID_DOUBLE_CLASSIFIED": (
        drill_compare_eid_double_classified_apply_lane
    ),
    # F REPLAY.NONDETERMINISM — drives the production replay-twice gate
    # (pinned_replay-backed compute_fingerprint) through the F audit
    # ``assert_replay_deterministic`` (vendored from
    # core/replay_determinism_audit.py); the audit fires when the real replay
    # spine leaks a run-to-run-varying value. Corpus-gate liveness: the audit's
    # production-representative call-site is the LS-30 replay-twice gate, not a
    # strict-pipeline barrier (replay determinism is a cross-frontend property of
    # the materializer, checked over the corpus, not a per-op apply verdict).
    "REPLAY.NONDETERMINISM": (
        drill_replay_nondeterminism_replay_twice_gate
    ),
    # E/D9 PROJECTION.REDERIVATION_DRIFT — drives the production seam-projection
    # producer (``build_provision_state_response`` + ``projection_payload_hash``,
    # the per-row producers ``build_certificate_bundle`` calls) through the D9
    # audit ``assert_projection_rows_rederivable`` (vendored from
    # core/projection_rederivation_audit.py); the audit fires when a committed
    # row's payload is hand-edited away from its committed hash. Corpus/producer
    # gate liveness: the audit's call-site is the committed-dossier verify lane,
    # not a per-op apply barrier.
    "PROJECTION.REDERIVATION_DRIFT": (
        drill_projection_rederivation_drift_seam_projection_producer
    ),
    "uk_replay_text_patch_preimage_drift": (
        drill_uk_replay_text_patch_preimage_drift
    ),
    "UNEXPECTED_PHASE_FAILURE": (
        drill_unexpected_phase_failure_named_swallow_corpus_locators
    ),
}

# A second, distinct surface for an already-covered code. Tracked separately so
# the inventory still treats the code as covered, but the verdict-surface lane
# gets its own liveness assertion.
SECONDARY_FIRE_DRILLS: Dict[str, Callable[[], None]] = {
    "APPLY.TREE_INVARIANT_VIOLATION": drill_tree_invariant_violation_verdict_barrier,
}

# Additional distinct production surfaces for an already-covered code, where a
# single code is keyed by more than one secondary lane. Tracked here (rather than
# in SECONDARY_FIRE_DRILLS, which is one-drill-per-code) so each lane still gets
# its own liveness assertion while the inventory keeps treating the code as
# covered. The Finland frontend ingress lane is a second surface for
# PARSE.FRONTEND_INTERNAL_ERROR (the parse surface is in FIRE_DRILLS): the B1 fix
# made the parse-layer violation survive normalize_and_compile_ops + the grafter
# sink, so this lane is now reachable and is no longer guard-liveness debt.
EXTRA_SURFACE_FIRE_DRILLS: Dict[str, Callable[[], None]] = {
    "PARSE.FRONTEND_INTERNAL_ERROR": drill_frontend_internal_error_finland_ingress,
}

# Active fire-drills for codes registered as observation (non-blocking) rather
# than blocking enforcement. They still exercise the production guard lane, but
# they are tracked separately from FIRE_DRILLS because the blocking-code
# inventory tests only police blocking codes.
OBSERVATION_FIRE_DRILLS: Dict[str, Callable[[], None]] = {
    "DEFINITION.DUPLICATE_DEFINITION": drill_definition_duplicate_definition_surface_totality,
    "DEFINITION.ORPHAN_DEFINITION_REFERENCE": drill_definition_orphan_reference_surface_totality,
    "REFERENCE.UNCLASSIFIED_REFERENCE": drill_reference_unclassified_reference_surface_totality,
    "SURFACE.TOKEN_REALIZATION_GAP": drill_surface_token_realization_gap_surface_totality,
    "WAIST.HANDOFF_PARITY_SOURCE_TO_TOKEN": drill_waist_handoff_parity_source_to_token_surface_totality,
    "SURFACE.ORPHAN_ENTITY_NODE": drill_surface_orphan_entity_node_surface_totality,
    "SCHED.WINDOW_UNMATERIALIZED": drill_sched_window_unmaterialized_schedule_window_totality,
    "SCOPE.OVERLAP_WITHOUT_DISJOINT_SCOPE": drill_scope_overlap_without_disjoint_scope_scope_lattice_totality,
    "APPLY.OCCUPANCY_POLICY_VIOLATION": drill_occupancy_policy_violation_finland_production,
    "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT": drill_occupancy_temporally_disjoint_insert_finland_production,
    "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE": (
        drill_kumotaan_live_unique_scope_observation
    ),
    "APPLY.REPLAY_UNDECLARED_TREE_TOUCH": drill_replay_undeclared_tree_touch_apply_lane,
    "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP": drill_mutation_boundary_finding_at_op_quirks_apply_lane,
    # Wave-2 apply-authority closure (non-blocking observation arms).
    "APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP": drill_scope_confidence_totality_gap_at_op_apply_lane,
    "LOWER.VERB_CONVERSION_UNWITNESSED_AT_OP": drill_verb_conversion_unwitnessed_at_op_apply_lane,
    "APPLY.PAYLOAD_SMUGGLING_AT_OP": drill_payload_smuggling_at_op_apply_lane,
    "APPLY.UNSTATED_MIGRATION_AT_OP": drill_unstated_migration_at_op_apply_lane,
    "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION": (
        drill_paired_expression_operation_structure_projection
    ),
    # EVIDENCE-LEDGER wave (EV-03, EV-07) totality sweeps.
    "EVID.RESIDUAL_LEDGER_NONMONOTONE": drill_residual_ledger_nonmonotone_stage_account_totality,
    "EVID.DIAGNOSTIC_NOT_SELF_EVIDENCING": drill_diagnostic_not_self_evidencing_residual_totality,
}

# code -> (reason, xfail-drill). These guards are verified structurally
# unsatisfiable from the production lane today; the drill raises to document the
# debt and would xpass (hard-fail) if the structural cause were fixed.
XFAIL_FIRE_DRILLS: Dict[str, tuple[str, Callable[[], None]]] = {
    "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION": (
        "UK same-day ordering group key includes affecting_act_id; cross-act "
        "conflicts are partitioned into different groups and never compared",
        drill_replay_product_invariant_violation_cross_act,
    ),
}


# ---------------------------------------------------------------------------
# Inventory: which blocking codes consciously lack a fire-drill (for now)
# ---------------------------------------------------------------------------

# A finding code is treated as "blocking enforcement" for inventory purposes
# when it can hard-stop or strict-fail a compile: default_enforcement is
# hard_fail / strict_fail, or its registry role is violation / obligation.
def _is_blocking_code(spec: FindingSpec) -> bool:
    return spec.default_enforcement in ("hard_fail", "strict_fail") or spec.role in (
        "violation",
        "obligation",
    )


# Codes that block but do not yet have a fire-drill. The point of the inventory
# test is that NEW blocking codes must consciously land here or in FIRE_DRILLS —
# they cannot be added to the registry and silently skip liveness coverage.
# Pruning entries from this allowlist (by writing a fire-drill) is the intended
# direction of travel.
#
# This is a debt registry, not a bare set: each entry is a typed
# ``GuardLivenessDebtEntry`` carrying owner + reason + deletion_condition +
# last_reviewed, so the debt is owned, consciously maintained, and carries an
# explicit exit plan (deletion_condition) rather than being a permanent silent
# whitelist. ``NO_FIRE_DRILL_CEILING`` is a committed
# monotone-decreasing ceiling: the allowlist may shrink (pay down debt) but may
# never grow past the ceiling, and the ceiling itself only ratchets down. To add
# a new entry you must first lower the ceiling somewhere else (drill an existing
# entry); the allowlist can never silently grow.
NO_FIRE_DRILL_YET: Dict[str, GuardLivenessDebtEntry] = {
    "TEMPORAL.FIXED_TERM_EXPIRY_AMBIGUOUS": GuardLivenessDebtEntry(
        owner="lawvm.finland.fixed_term_expiry",
        reason="fixed-term seam; flag-gated, drill when default-on",
        deletion_condition="a production fire-drill drives TEMPORAL.FIXED_TERM_EXPIRY_AMBIGUOUS from its live emit "
        "site (lawvm.finland.fixed_term_expiry) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "TEMPORAL.FIXED_TERM_EXPIRY_ANAPHORA_AMBIGUOUS": GuardLivenessDebtEntry(
        owner="lawvm.finland.fixed_term_expiry",
        reason="fixed-term seam; flag-gated, drill when default-on",
        deletion_condition="a production fire-drill drives TEMPORAL.FIXED_TERM_EXPIRY_ANAPHORA_AMBIGUOUS from its "
        "live emit site (lawvm.finland.fixed_term_expiry) into its guarded state and asserts it "
        "reaches its consumer surface (PhaseResult finding ledger / verdict barrier code), then "
        "move it from NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "TEMPORAL.FIXED_TERM_EXPIRY_UNPARSEABLE": GuardLivenessDebtEntry(
        owner="lawvm.finland.fixed_term_expiry",
        reason="fixed-term seam; flag-gated, drill when default-on",
        deletion_condition="a production fire-drill drives TEMPORAL.FIXED_TERM_EXPIRY_UNPARSEABLE from its live emit "
        "site (lawvm.finland.fixed_term_expiry) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "TEMPORAL.DURATION_ARITHMETIC_AUTHORITY_MISSING": GuardLivenessDebtEntry(
        owner="lawvm.finland.fixed_term_expiry",
        reason="fixed-term residue; seam-surfaced",
        deletion_condition="a production fire-drill drives TEMPORAL.DURATION_ARITHMETIC_AUTHORITY_MISSING from its "
        "live emit site (lawvm.finland.fixed_term_expiry) into its guarded state and asserts it "
        "reaches its consumer surface (PhaseResult finding ledger / verdict barrier code), then "
        "move it from NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "TEMPORAL.DURATION_COMMENCEMENT_UNRESOLVED": GuardLivenessDebtEntry(
        owner="lawvm.finland.fixed_term_expiry",
        reason="fixed-term residue; seam-surfaced",
        deletion_condition="a production fire-drill drives TEMPORAL.DURATION_COMMENCEMENT_UNRESOLVED from its live "
        "emit site (lawvm.finland.fixed_term_expiry) into its guarded state and asserts it reaches "
        "its consumer surface (PhaseResult finding ledger / verdict barrier code), then move it "
        "from NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "TEMPORAL.EVENT_BOUND_RESOLVER_MISSING": GuardLivenessDebtEntry(
        owner="lawvm.finland.fixed_term_expiry",
        reason="fixed-term residue; seam-surfaced",
        deletion_condition="a production fire-drill drives TEMPORAL.EVENT_BOUND_RESOLVER_MISSING from its live emit "
        "site (lawvm.finland.fixed_term_expiry) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "TEMPORAL.EVENT_BOUND_OUT_OF_DOCTRINE": GuardLivenessDebtEntry(
        owner="lawvm.finland.fixed_term_expiry",
        reason="fixed-term residue; seam-surfaced",
        deletion_condition="a production fire-drill drives TEMPORAL.EVENT_BOUND_OUT_OF_DOCTRINE from its live emit "
        "site (lawvm.finland.fixed_term_expiry) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "TEMPORAL.SOURCE_IMPOSSIBLE_DATE": GuardLivenessDebtEntry(
        owner="lawvm.finland.fixed_term_expiry",
        reason="fixed-term residue; seam-surfaced",
        deletion_condition="a production fire-drill drives TEMPORAL.SOURCE_IMPOSSIBLE_DATE from its live emit site "
        "(lawvm.finland.fixed_term_expiry) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "APPLY.LEGACY_DISPATCH_FALLBACK": GuardLivenessDebtEntry(
        owner="lawvm.finland.apply_intent_facade",
        reason="fallback-tag finding; needs a legacy-dispatch fixture",
        deletion_condition="a production fire-drill drives APPLY.LEGACY_DISPATCH_FALLBACK from its live emit site "
        "(lawvm.finland.apply_intent_facade) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "APPLY.METADATA_ATTRIBUTION_CORRECTED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs attestation fixture",
        deletion_condition="a production fire-drill drives APPLY.METADATA_ATTRIBUTION_CORRECTED_BY_ATTESTATION from "
        "its live emit site (lawvm.core.compile_result) into its guarded state and asserts it "
        "reaches its consumer surface (PhaseResult finding ledger / verdict barrier code), then "
        "move it from NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "APPLY.REF_TARGET_CORRECTED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs attestation fixture",
        deletion_condition="a production fire-drill drives APPLY.REF_TARGET_CORRECTED_BY_ATTESTATION from its live "
        "emit site (lawvm.core.compile_result) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION": GuardLivenessDebtEntry(
        owner="lawvm.finland.replay_findings",
        reason="also in XFAIL (cross-act case)",
        deletion_condition="a production fire-drill drives APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION from its live "
        "emit site (lawvm.finland.replay_findings) into its guarded state and asserts it reaches "
        "its consumer surface (PhaseResult finding ledger / verdict barrier code), then move it "
        "from NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "COMPARE.UNADJUDICATED_ORACLE_DIVERGENCE.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "COMPARE.UNADJUDICATED_ORACLE_DIVERGENCE.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.POSITIONAL_FALLBACK_ORDER_MISMATCH": GuardLivenessDebtEntry(
        owner="lawvm.finland.payload_normalize",
        reason="positional fallback barrier; emitted by payload_normalize sparse subsection fallback, "
        "needs stable production-lane ordering fixture",
        deletion_condition="a production fire-drill drives ELAB.POSITIONAL_FALLBACK_ORDER_MISMATCH from its live emit "
        "site (lawvm.finland.payload_normalize) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-07-01",
    ),
    "ELAB.SPLIT_FUSED_RESTARTED_CONSECUTIVE": GuardLivenessDebtEntry(
        owner="lawvm.finland.payload_normalize",
        reason="payload-normalize recovery; needs fixture",
        deletion_condition="a production fire-drill drives ELAB.SPLIT_FUSED_RESTARTED_CONSECUTIVE from its live emit "
        "site (lawvm.finland.payload_normalize) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_views",
        reason="consumer APPLY.SOURCE_PATHOLOGY_DETECTED has a drill",
        deletion_condition="a production fire-drill drives ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY from its live emit "
        "site (lawvm.core.compile_views) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.TARGET_AMBIGUITY_UNCLASSIFIED.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "ELAB.TARGET_AMBIGUITY_UNCLASSIFIED.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.TARGET_SELECTION_REQUIRED.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "ELAB.TARGET_SELECTION_REQUIRED.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.UNCLASSIFIED_MODAL_SURFACE.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "ELAB.UNCLASSIFIED_MODAL_SURFACE.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.UNLOCATED_SOURCE_LABELED_PURPOSE.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "ELAB.UNLOCATED_SOURCE_LABELED_PURPOSE.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.UNRESOLVED_COMMITTEE_REPORT_REFERENCE.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "ELAB.UNRESOLVED_COMMITTEE_REPORT_REFERENCE.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.UNRESOLVED_EU_ACT_REFERENCE.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "ELAB.UNRESOLVED_EU_ACT_REFERENCE.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.UNRESOLVED_INLINE_STATUTE_CITATION.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "ELAB.UNRESOLVED_INLINE_STATUTE_CITATION.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "ELAB.UNRESOLVED_POOL_ADDRESS.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "ELAB.UNRESOLVED_POOL_ADDRESS.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "LINEAGE.UNCLASSIFIED_PROVISION_MIGRATION.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "LINEAGE.UNCLASSIFIED_PROVISION_MIGRATION.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "PARSE.FRONTEND_BLOCKING_DIAGNOSTIC": GuardLivenessDebtEntry(
        owner="lawvm.core.frontend_phase_surface",
        reason="frontend phase barrier; needs fixture",
        deletion_condition="a production fire-drill drives PARSE.FRONTEND_BLOCKING_DIAGNOSTIC from its live emit site "
        "(lawvm.core.frontend_phase_surface) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "PARSE.PREAMBLE_CLAUSE_FAILED.RESOLVED_BY_ATTESTATION": GuardLivenessDebtEntry(
        owner="lawvm.core.compile_result",
        reason="attestation-resolved; needs fixture",
        deletion_condition="a production fire-drill exercises the attestation-resolution path for "
        "PARSE.PREAMBLE_CLAUSE_FAILED.RESOLVED_BY_ATTESTATION (emit site "
        "lawvm.core.compile_result) through the strict-mode consumer and asserts the finding "
        "surfaces on the PhaseResult finding ledger, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "RUNTIME.VIOLATION": GuardLivenessDebtEntry(
        owner="lawvm.finland.uncovered_body_findings",
        reason="generic runtime violation; needs fixture",
        deletion_condition="a production fire-drill drives RUNTIME.VIOLATION from its live emit site "
        "(lawvm.finland.uncovered_body_findings) into its guarded state and asserts it reaches its "
        "consumer surface (PhaseResult finding ledger / verdict barrier code), then move it from "
        "NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-20",
    ),
    "EVID.OBSERVATION_PROMOTED_TO_AUTHORITY": GuardLivenessDebtEntry(
        owner="lawvm.core.execution_authorization",
        reason="audit module landed; wire into assess_apply_outcome_consistency/uk amendment replay "
        "authority_mode staged as follow-up; drill through production once wired",
        deletion_condition="a production fire-drill drives EVID.OBSERVATION_PROMOTED_TO_AUTHORITY from its live emit "
        "site (lawvm.core.execution_authorization) into its guarded state and asserts it reaches "
        "its consumer surface (PhaseResult finding ledger / verdict barrier code), then move it "
        "from NO_FIRE_DRILL_YET to FIRE_DRILLS",
        last_reviewed="2026-06-27",
    ),
    "APPLY.US_CHAR_SPAN_BOUNDARY_VIOLATION": GuardLivenessDebtEntry(
        owner="lawvm.us_federal.apply_profile",
        reason="US apply char-span REJECT; emit live in us_federal/apply_profile, US-lane, needs US "
        "fixture",
        deletion_condition="a US apply fire-drill drives APPLY.US_CHAR_SPAN_BOUNDARY_VIOLATION from its live emit "
        "site (lawvm.us_federal.apply_profile) into the char-span REJECT state and asserts it "
        "surfaces at the US strict-mode consumer, then move it from NO_FIRE_DRILL_YET to "
        "FIRE_DRILLS (US apply lane is owned elsewhere; also parked in _KNOWN_NO_PRODUCTION_EMIT "
        "while outside the FI scan roots)",
        last_reviewed="2026-06-30",
    ),
}

# Committed monotone-decreasing debt ceiling for NO_FIRE_DRILL_YET. The allowlist
# may never contain more than this many entries, and the ceiling itself may only
# be edited downward. Lowering it (by drilling an entry) is the intended
# direction of travel; raising it requires a deliberate, reviewed exception (and
# the gate below makes silently raising it a test failure as long as the constant
# is committed at its current value).
# Committed literal, not ``len(NO_FIRE_DRILL_YET)``: the self-sizing form makes
# the growth gate a tautology. Edit this number only downward, and only after
# moving an entry to FIRE_DRILLS.
NO_FIRE_DRILL_CEILING: int = 30


def _blocking_codes() -> set[str]:
    return {code for code, spec in FINDING_REGISTRY.items() if _is_blocking_code(spec)}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("code", sorted(FIRE_DRILLS))
def test_fire_drill_reaches_consumer_surface(code: str) -> None:
    """Each registered fire-drill drives the production lane to its guard surface."""
    FIRE_DRILLS[code]()


@pytest.mark.parametrize("code", sorted(SECONDARY_FIRE_DRILLS))
def test_secondary_fire_drill_reaches_consumer_surface(code: str) -> None:
    """Secondary surfaces for already-covered codes also reach their guard surface."""
    SECONDARY_FIRE_DRILLS[code]()


@pytest.mark.parametrize("code", sorted(EXTRA_SURFACE_FIRE_DRILLS))
def test_extra_surface_fire_drill_reaches_consumer_surface(code: str) -> None:
    """Extra production surfaces for an already-covered code reach their guard surface."""
    EXTRA_SURFACE_FIRE_DRILLS[code]()


@pytest.mark.parametrize("code", sorted(OBSERVATION_FIRE_DRILLS))
def test_observation_fire_drill_reaches_consumer_surface(code: str) -> None:
    """Non-blocking observation guards still reach their production surface."""
    OBSERVATION_FIRE_DRILLS[code]()


@pytest.mark.parametrize("code", sorted(XFAIL_FIRE_DRILLS))
def test_known_unsatisfiable_guard_is_documented(code: str, request: pytest.FixtureRequest) -> None:
    """Document verified guard-liveness debt.

    These guards cannot be driven into their firing state from production today.
    Marked xfail(strict=False): they never fail CI, and would xpass (signal a
    fix) the day the structural cause is removed.
    """
    reason, drill = XFAIL_FIRE_DRILLS[code]
    request.applymarker(pytest.mark.xfail(reason=reason, strict=False))
    drill()


def test_every_fire_drill_targets_a_registered_blocking_code() -> None:
    """Fire-drills must target real, blocking registry codes (no dead drills)."""
    drilled = set(FIRE_DRILLS) | set(SECONDARY_FIRE_DRILLS) | set(EXTRA_SURFACE_FIRE_DRILLS)
    blocking = _blocking_codes()
    for code in sorted(drilled):
        spec = FINDING_REGISTRY.get(code)
        assert spec is not None, f"fire-drill targets unregistered finding code: {code}"
        assert code in blocking, (
            f"fire-drill targets non-blocking code {code!r}; guard-liveness only "
            "covers codes with blocking enforcement"
        )


def test_xfail_drills_name_real_codes_or_synthetic_ingress_markers() -> None:
    """xfail drills must reference a registered finding code (or a documented ingress marker)."""
    # Synthetic markers document a loss point for an already-registered code on a
    # specific lane; they are suffixed and resolve to a real registered code.
    # (None active right now: the Finland-ingress marker was retired once the
    # PARSE.FRONTEND_INTERNAL_ERROR ingress lane became reachable.)
    synthetic_to_real: Dict[str, str] = {}
    blocking = _blocking_codes()
    for code in sorted(XFAIL_FIRE_DRILLS):
        real_code = synthetic_to_real.get(code, code)
        spec = FINDING_REGISTRY.get(real_code)
        assert spec is not None, f"xfail drill references unregistered code: {real_code}"
        assert real_code in blocking, (
            f"xfail drill references non-blocking code: {real_code}"
        )


def test_observation_fire_drills_name_real_non_blocking_codes() -> None:
    """Observation fire-drills must name registered, non-blocking observation codes."""
    blocking = _blocking_codes()
    for code in sorted(OBSERVATION_FIRE_DRILLS):
        spec = FINDING_REGISTRY.get(code)
        assert spec is not None, f"observation fire-drill references unregistered code: {code}"
        assert code not in blocking, (
            f"observation fire-drill {code!r} is a blocking code; move it to FIRE_DRILLS"
        )


def test_paired_expression_projection_registry_matches_producer_contract() -> None:
    """Paired projection residuals stay visible without aborting later groups.

    The producer emits this code as a non-blocking observation for both proved
    and unresolved shape results.  Historical paired expressions commonly leave
    an unresolved structural residual while later groups still carry exact
    proofs, so registry metadata must not classify the observation as a strict
    barrier by accident.
    """

    spec = FINDING_REGISTRY["ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"]
    assert spec.role == "observation"
    assert spec.default_enforcement == "warn"


def test_blocking_code_inventory_is_fully_partitioned() -> None:
    """Every blocking finding code is covered by a fire-drill or the explicit allowlist.

    This is the liveness ratchet: a NEW blocking code added to FINDING_REGISTRY
    must consciously gain a fire-drill (FIRE_DRILLS) or be listed in
    NO_FIRE_DRILL_YET. It cannot silently skip guard-liveness coverage.
    """
    blocking = _blocking_codes()
    covered = set(FIRE_DRILLS)
    uncovered = blocking - covered - set(NO_FIRE_DRILL_YET)
    assert not uncovered, (
        "blocking finding codes lack both a fire-drill and a NO_FIRE_DRILL_YET "
        f"entry: {sorted(uncovered)}. Add a fire-drill to FIRE_DRILLS or, if it is "
        "not yet drillable, add it to NO_FIRE_DRILL_YET (consciously)."
    )


def test_blocking_set_equals_fire_drills_union_allowlist() -> None:
    """Ratchet (Gate 1b): BLOCKING == set(FIRE_DRILLS) | NO_FIRE_DRILL_YET.

    The blocking-code set must be exactly partitioned into the drilled codes and
    the consciously-maintained debt allowlist — neither side may carry a code the
    other does not account for. This is the equality form of the inventory
    ratchet: a new blocking code cannot land without consciously joining one
    bucket, and a drilled/allowlisted code cannot linger after it stops being a
    blocking registry code.
    """
    blocking = _blocking_codes()
    accounted = set(FIRE_DRILLS) | set(NO_FIRE_DRILL_YET)
    assert blocking == accounted, (
        "BLOCKING != set(FIRE_DRILLS) | NO_FIRE_DRILL_YET.\n"
        f"  blocking-but-unaccounted: {sorted(blocking - accounted)}\n"
        f"  accounted-but-not-blocking: {sorted(accounted - blocking)}"
    )


def test_no_fire_drill_allowlist_has_no_stale_entries() -> None:
    """Allowlist entries must be real blocking codes that are NOT already drilled.

    Keeps the allowlist honest: it cannot list non-existent codes, non-blocking
    codes, or codes that already have a fire-drill (which would be stale debt).
    """
    blocking = _blocking_codes()
    drilled = set(FIRE_DRILLS)
    for code in sorted(NO_FIRE_DRILL_YET):
        spec = FINDING_REGISTRY.get(code)
        assert spec is not None, f"NO_FIRE_DRILL_YET lists unregistered code: {code}"
        assert code in blocking, f"NO_FIRE_DRILL_YET lists non-blocking code: {code}"
        assert code not in drilled, (
            f"NO_FIRE_DRILL_YET lists {code!r} but it already has a fire-drill; "
            "remove it from the allowlist"
        )


def test_no_fire_drill_allowlist_entries_are_well_formed_debt() -> None:
    """Gate 1c (shape): each allowlist entry is a well-formed owned-debt record.

    The allowlist is a debt registry, not a bare set: every entry is a typed
    ``GuardLivenessDebtEntry`` that must record a non-empty owner, a non-empty
    reason/ticket, a non-empty deletion_condition (the concrete exit plan), and
    an ISO-8601 ``YYYY-MM-DD`` last-reviewed date, so the debt is owned,
    consciously maintained, and carries an explicit retirement condition rather
    than being a permanent silent whitelist.
    """
    from datetime import date

    for code in sorted(NO_FIRE_DRILL_YET):
        entry = NO_FIRE_DRILL_YET[code]
        assert isinstance(entry, GuardLivenessDebtEntry), (
            f"NO_FIRE_DRILL_YET[{code!r}] must be a GuardLivenessDebtEntry"
        )
        assert isinstance(entry.owner, str) and entry.owner.strip(), (
            f"NO_FIRE_DRILL_YET[{code!r}] has an empty owner"
        )
        assert isinstance(entry.reason, str) and entry.reason.strip(), (
            f"NO_FIRE_DRILL_YET[{code!r}] has an empty reason/ticket"
        )
        assert isinstance(entry.deletion_condition, str) and entry.deletion_condition.strip(), (
            f"NO_FIRE_DRILL_YET[{code!r}] has an empty deletion_condition (owned debt "
            "must carry an exit plan, not be a permanent silent whitelist)"
        )
        assert isinstance(entry.last_reviewed, str), (
            f"NO_FIRE_DRILL_YET[{code!r}] last_reviewed must be an ISO date string"
        )
        # Raises ValueError (test failure) on a malformed date.
        date.fromisoformat(entry.last_reviewed)


def test_no_fire_drill_allowlist_within_monotone_ceiling() -> None:
    """Gate 1c (ratchet): the allowlist size never exceeds the committed ceiling.

    ``NO_FIRE_DRILL_CEILING`` is a committed constant that may only ratchet
    downward. The allowlist may shrink (drill an entry, then lower the ceiling)
    but may never grow past the ceiling, so the debt set cannot silently
    accumulate new entries. To add an entry you must first pay one down.
    """
    count = len(NO_FIRE_DRILL_YET)
    assert count <= NO_FIRE_DRILL_CEILING, (
        f"NO_FIRE_DRILL_YET grew to {count} entries, above the committed ceiling "
        f"{NO_FIRE_DRILL_CEILING}. Drill an existing entry instead of adding debt; "
        "the ceiling may only ratchet down."
    )


# ---------------------------------------------------------------------------
# Gate 1d: every primary fire-drill drives a PRODUCTION builder
# ---------------------------------------------------------------------------

# Production builder entrypoints (functions / classes in lawvm.finland.* /
# lawvm.core.*) a PRIMARY fire-drill must drive into the guarded state. A drill
# satisfies the gate when its body — or a shared harness helper it calls —
# invokes one of these. The verdict-mapping helper
# ``_verdict_barrier_codes_from_findings`` is deliberately NOT in this set: a
# drill whose only production touch is the verdict mapping is a SECONDARY /
# verdict-mapping drill (see ``_VERDICT_SURFACE_PRIMARY_DRILLS``).
_PRODUCTION_BUILDER_CALLS = (
    "replay_xml(",
    "ProcessTemporalAuthorityContext(",
    # Process compile-signal projection covers johto-group temporal coverage
    # (TIME.TRIGGER_COVERAGE_INCOMPLETE) over resolved ops + commence events.
    "ProcessCompileSignalsContext(",
    "execute_replay_plan",
    "apply_op",
    "ProcessResultBuilder(",
    # Sparse emission custody obligations finish through the process amendment
    # builder onto the PhaseResult ledger (FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED).
    "_finish_process_amendment(",
    "apply_ops_executor._apply_ops_to_tree_typed",
    "_apply_ops_to_tree_typed",
    "project_replay_evidence",
    "check_apply_mutation_accounting",
    "ProcessRouteRejectionContext",
    "normalize_and_compile_ops",
    # Frontend extraction emit for PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER
    # (wired from frontend_compile into the finding ledger).
    "_semantic_collapse_move_or_renumber_observations(",
    # Amendment-body payload lookup emits ELAB.UNLABELED_ADJACENT_SECTION_CONTINUATION.
    "_find_muutos_ir(",
    "build_group_surface",
    "build_finland_effect_lifecycle",
    "assemble_replay_products(",
    "apply_resolved_op_with_audit(",
    "_apply_uncovered_kumotaan_typed(",
    "recover_uncovered_body_ops(",
    "admit_final_timeline_candidates(",
    "project_replay_products(",
    "compile_amendment_ops",
    "process_muutoslaki(",
    # named_swallow IO boundary: archive locator listing with findings_out sink.
    "list_cached_consolidated_locators(",
    # Paired FI/SV expression contradiction is recorded during acquisition.
    "ProcessAcquisitionContext(",
    # The typed same-target compiler is the production deciding guard for
    # profile-bound paired-expression structure obligations.
    "compile_group_typed(",
    "elaborate_group",
    "elaborate_payload_against_live",
    # Shared frontend-neutral ordering kernel (EE/SE/NO/US/EU grafters).
    "order_ops(",
    # Payload surface prep collapses/folds before live elaboration (e.g.
    # ELAB.COLLAPSE_FLATTENED_FIRST_SUBSECTION_LIST); production entrypoint in
    # payload_normalize, called from compile_group_elaboration.
    "prepare_payload_surface(",
    # Consumer-visible production/debug bundle used by divergence triage; it
    # drives the real compile/group-elaboration path and exposes observations.
    "build_amendment_bundle",
    # Pre-snapshot scope/action recovery for one compile group: the production
    # entrypoint that runs every LOWER.* scope-recovery guard
    # (_maybe_apply_descendant_body_chapter_scope etc.) over the lowered group ops.
    "resolve_compile_group_scope_recovery",
    "api.parse_clause",
    "parse_clause(",
    "_check_occupancy_policy",
    # ReplayProducts.__post_init__ is the central production seal for the finished
    # replay product (migration ledger, effect graph): constructing it runs the
    # production validation guards (type checks, effect-graph closure, lineage
    # acyclicity) over the sealed ledger.
    "ReplayProducts(",
    "refresh_group_path_hint(",
    # D7 / LS-23 COMMENCEMENT.EFFECT_TOTALITY: ``compile_timelines_ex`` is the
    # public explicit-result compile-timelines entrypoint that surfaces the
    # D7 audit's TimelineIssues; the wire lives in ``compile_timelines``
    # itself, which ``compile_timelines_ex`` invokes with an issue_sink.
    "compile_timelines_ex(",
    # D10 COMPARE.DETERMINISTIC_GAP_VS_MANUAL_FRONTIER_PARITY:
    # ``summarize_results`` is the broad-baseline summary lane that aggregates
    # per-statute ``compare_adjudication_rows`` and invokes the D10 audit
    # ``assert_classification_exclusive`` over them; the wire emits one
    # ``COMPARE.EID_DOUBLE_CLASSIFIED`` Observation per statute whose EID
    # lands in >=2 of the three disjoint-partition classes.
    "summarize_results(",
    # Wave-2 apply-authority closure: the EV-06 gate is the production
    # attestation-policy validator called from _gate_execution_authorization_at_op.
    "gate_unknown_attestation_policy",
    # F REPLAY.NONDETERMINISM: ``compute_fingerprint`` is the production
    # replay-twice fingerprint producer (pinned_replay -> replay_xml ->
    # materialize over a frozen corpus triple) that the F audit
    # ``assert_replay_deterministic`` drives as its materialize thunk; the LS-30
    # gate is the audit's production-representative call-site.
    "compute_fingerprint(",
    # E/D9 PROJECTION.REDERIVATION_DRIFT: ``build_provision_state_response`` is the
    # production seam projection-payload producer (the per-row producer
    # ``build_certificate_bundle`` calls) the D9 audit
    # ``assert_projection_rows_rederivable`` drives; ``compile_timelines`` is the
    # timeline join point feeding it.
    "build_provision_state_response(",
    "compile_timelines(",
    # Coverage-totality audit is the production report-lane builder for
    # COVERAGE.CLAIM_UNMATCHED and COVERAGE.UNIT_UNCLASSIFIED. It is
    # intentionally evidence-only, but the guard must still be reachable and
    # inventoried.
    "assert_coverage_totality(",
    # Provenance-totality audit is the production report-lane builder for
    # PROVENANCE.SOURCE_ANCHOR_MISSING (evidence-only; same inventory rule).
    "assert_op_provenance_totality(",
    # Absent PhaseResult.output is sealed at the public CompileDossier boundary;
    # from_phase_result mints COMPILE.VALUE_UNAVAILABLE rather than an empty
    # successful bundle.
    "CompileDossier.from_phase_result(",
    # APPLY.WORD_SUBSTITUTION: the TEXT_PATCH scan in
    # ``strict_fail_reasons_from_finding_ledger`` is the production emit site.
    "strict_fail_reasons_from_finding_ledger(",
)

# Codes whose ONLY honest production surface is the strict verdict mapping (a
# runtime-finding -> strict-barrier-code projection through
# ``compute_verdict_from_registry``). These primary drills legitimately drive the
# production verdict builder rather than a deeper apply/replay builder; they are
# the verdict-surface primary lane. Every OTHER primary drill must drive a
# builder from ``_PRODUCTION_BUILDER_CALLS``.
#
# Empty after the dead-gate reconciliation: the three former verdict-only drills
# (APPLY.FAILED_OPERATION, APPLY.SOURCE_PATHOLOGY_DETECTED,
# APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED) now drive their production-deciding
# guard — the strict ``apply_op`` lane (real FailedOp / SourcePathology) and the
# ``build_finland_effect_lifecycle`` builder (real unresolved-target event) — so
# none remains a verdict-mapping-only drill.
_VERDICT_SURFACE_PRIMARY_DRILLS: frozenset[str] = frozenset()


def _drill_effective_source(drill: Callable[[], None]) -> str:
    """Return the drill body plus the bodies of module-level harness helpers it calls.

    A primary drill often drives production through a shared harness helper
    (``_run_replay_fold``, ``_run_mutation_boundary_drill``,
    ``_route_rejection_findings``), so the production builder call lives in the
    helper, not the drill. Inline-expand one level of such helpers so the
    production-builder check sees the real driving call.
    """
    import inspect

    source = inspect.getsource(drill)
    module = inspect.getmodule(drill)
    for name, obj in vars(module).items():
        if not callable(obj) or not name.startswith("_"):
            continue
        if f"{name}(" in source and obj is not drill:
            try:
                source += "\n" + inspect.getsource(obj)
            except (OSError, TypeError):
                continue
    return source


def test_every_primary_fire_drill_drives_a_production_builder() -> None:
    """Gate 1d: each FIRE_DRILLS entry drives a production builder.

    A primary fire-drill must drive a real ``lawvm.finland.*`` / ``lawvm.core.*``
    production builder into the guarded state — not merely construct a Finding and
    push it through the verdict mapping. Drills whose only production surface is
    the verdict mapping are the explicit, small ``_VERDICT_SURFACE_PRIMARY_DRILLS``
    lane; every other primary drill must call a builder from
    ``_PRODUCTION_BUILDER_CALLS`` (directly or via a shared harness helper). This
    is what makes the primary set a genuine end-to-end guard-liveness proof
    rather than a registry-shaped tautology.
    """
    # Keep the verdict-helper symbols live (they are the SECONDARY surface).
    _ = (_verdict_barrier_codes_from_findings, compute_verdict_from_registry)

    offenders: list[str] = []
    for code in sorted(FIRE_DRILLS):
        if code in _VERDICT_SURFACE_PRIMARY_DRILLS:
            continue
        source = _drill_effective_source(FIRE_DRILLS[code])
        drives_builder = any(call in source for call in _PRODUCTION_BUILDER_CALLS)
        if not drives_builder:
            offenders.append(code)
    assert not offenders, (
        "primary fire-drills that do not drive a production builder (no call into "
        f"{_PRODUCTION_BUILDER_CALLS} directly or via a harness helper): "
        f"{offenders}. Give the code a drill that drives a production builder, or "
        "(if the verdict mapping is genuinely its only surface) add it to "
        "_VERDICT_SURFACE_PRIMARY_DRILLS."
    )


def test_verdict_surface_primary_drills_are_blocking_codes() -> None:
    """The verdict-surface primary lane must name real, blocking, drilled codes."""
    blocking = _blocking_codes()
    for code in sorted(_VERDICT_SURFACE_PRIMARY_DRILLS):
        assert code in FIRE_DRILLS, (
            f"{code} is marked verdict-surface but is not in FIRE_DRILLS"
        )
        assert code in blocking, f"{code} is not a blocking registry code"


# ---------------------------------------------------------------------------
# Gate 1e: every blocking code has a real production emit site
# ---------------------------------------------------------------------------

# Codes whose production emit lives outside src/lawvm/{core,finland} (other
# jurisdiction frontends). They still must have a production emit site, just in a
# different package; the grep widens to the whole src tree for these.
_NON_FI_CORE_EMIT_PREFIXES = ("uk_", "TIME.")

# Known pre-existing registry/producer mismatches: blocking-registered codes that
# currently have NO production emit site anywhere in src/lawvm (only the registry
# declares them). These are the same structural class as the TIME consistency
# codes (rank 18) but are out of scope for this gate's first reconciliation pass;
# they are listed here so the producer-consistency gate lands green while still
# failing on any NEW mismatch. Each should eventually be reconciled (downgrade or
# wire a producer) and removed from this allowlist.
_KNOWN_NO_PRODUCTION_EMIT: Dict[str, GuardLivenessDebtEntry] = {
    # COMPARE.EID_DOUBLE_CLASSIFIED removed: the audit now has an in-tree
    # production emit site at ``src/lawvm/core/compare_eid_parity_audit.py``
    # (plus ``core/oracle_divergence.py``), so it is no longer emit-less under
    # the ``src/lawvm/{core,finland}`` scan roots. It stays accounted via its
    # FIRE_DRILLS entry (``drill_compare_eid_double_classified_apply_lane``).
    # TIME.UNRESOLVED_COMMENCEMENT_TRIGGER removed: live emit from
    # ``ProcessTemporalAuthorityContext.derive`` for pending-decree
    # ``fi_cross_act_commencement_pending_decree_unresolved`` qualifications;
    # covered by ``drill_unresolved_commencement_trigger``.
    # APPLY.US_CHAR_SPAN_BOUNDARY_VIOLATION: the per-op US char-span
    # mutation-boundary REJECT (US §3.4) is emitted only from
    # ``src/lawvm/us_federal/apply_profile.py`` — outside the
    # ``src/lawvm/{core,finland}`` scan roots, and the code does not carry a
    # ``uk_``/``TIME.`` prefix that would widen the scan to ``src/lawvm``. The
    # emit site is genuinely live in the US apply profile (verified by grep);
    # the scan-root-contract limitation keeps this entry honest rather than
    # artificially green. us_federal/ is owned elsewhere and intentionally not
    # added to the scan roots here. Drop this entry if the US emitter moves
    # under core/finland or the scan roots are widened.
    "APPLY.US_CHAR_SPAN_BOUNDARY_VIOLATION": GuardLivenessDebtEntry(
        owner="lawvm.us_federal.apply_profile",
        reason="emit site is src/lawvm/us_federal/apply_profile.py, outside the "
        "src/lawvm/{core,finland} scan roots",
        deletion_condition="when the US char-span emitter moves under src/lawvm/{core,finland} "
        "or the producer-consistency scan roots widen to include src/lawvm/us_federal, remove "
        "this entry from _KNOWN_NO_PRODUCTION_EMIT",
    ),
}


def _production_emit_grep(code: str, roots: tuple[str, ...]) -> list[str]:
    """Return non-test production files under *roots* that mention *code*.

    The match is the literal code constant in a non-test ``.py`` file. This is
    the producer side of the registry/producer-consistency check: a
    blocking-registered code must have at least one place in production that emits
    it.
    """
    import pathlib

    here = pathlib.Path(__file__).resolve().parent.parent
    hits: list[str] = []
    needle = f'"{code}"'
    alt_needle = f"'{code}'"
    for root in roots:
        base = here / root
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            spath = str(path)
            if "/test" in spath or spath.endswith("_test.py"):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if needle in text or alt_needle in text:
                hits.append(spath)
    return hits


def test_every_blocking_code_has_a_production_emit_site() -> None:
    """Gate 1e: each blocking code is emitted from at least one production site.

    For every blocking-registered code there must be at least one non-test
    production file that mentions the code constant (its emit site). This catches
    the registry/producer-mismatch class (the downgraded TIME.* codes): a code
    registered blocking whose only producer emits it non-blocking / off-pipeline
    is structurally unsatisfiable and must be reconciled in the registry, not
    left as a dead blocking guard.

    A bare registry entry (``observation_registry.py`` only) does not count as an
    emit site — the registry declares the code, it does not emit it.
    """
    blocking = _blocking_codes()
    missing: list[str] = []
    for code in sorted(blocking):
        roots: tuple[str, ...] = ("src/lawvm/core", "src/lawvm/finland")
        if code.startswith(_NON_FI_CORE_EMIT_PREFIXES):
            roots = ("src/lawvm",)
        emit_sites = [
            site
            for site in _production_emit_grep(code, roots)
            if not site.endswith("observation_registry.py")
        ]
        if not emit_sites and code not in _KNOWN_NO_PRODUCTION_EMIT:
            missing.append(code)
    assert not missing, (
        "blocking-registered codes with no production emit site (registry/producer "
        f"mismatch — reconcile in the registry or wire a producer): {missing}. "
        "If this is a known pre-existing mismatch out of scope, add it to "
        "_KNOWN_NO_PRODUCTION_EMIT consciously."
    )


def test_known_no_production_emit_allowlist_is_honest() -> None:
    """The pre-existing-mismatch allowlist must be real, blocking, and still emit-less.

    Keeps ``_KNOWN_NO_PRODUCTION_EMIT`` from rotting: every listed code must be a
    registered blocking code that genuinely still has no production emit site. The
    moment a producer is wired (or the code is downgraded), the entry becomes
    stale and must be removed — this test fails until it is.
    """
    blocking = _blocking_codes()
    for code, entry in sorted(_KNOWN_NO_PRODUCTION_EMIT.items()):
        assert entry.reason.strip(), f"_KNOWN_NO_PRODUCTION_EMIT[{code!r}] has an empty reason"
        spec = FINDING_REGISTRY.get(code)
        assert spec is not None, f"_KNOWN_NO_PRODUCTION_EMIT lists unregistered code: {code}"
        assert code in blocking, (
            f"_KNOWN_NO_PRODUCTION_EMIT lists non-blocking code {code!r}; remove it"
        )
        roots: tuple[str, ...] = ("src/lawvm/core", "src/lawvm/finland")
        if code.startswith(_NON_FI_CORE_EMIT_PREFIXES):
            roots = ("src/lawvm",)
        emit_sites = [
            site
            for site in _production_emit_grep(code, roots)
            if not site.endswith("observation_registry.py")
        ]
        assert not emit_sites, (
            f"_KNOWN_NO_PRODUCTION_EMIT lists {code!r} but it now has a production "
            f"emit site ({emit_sites}); remove the stale allowlist entry"
        )


def test_downgraded_consistency_codes_match_their_only_producer() -> None:
    """Gate 1e (rank-18 reconciliation): the TIME consistency codes are non-blocking.

    TIME.SECTION_NO_TIMELINE / TIME.TIMELINE_NO_SECTION / TIME.CONTENT_DRIFT have
    exactly one producer (tools/consistency.py:ConsistencyResult.to_phase_result)
    which emits them role=observation/blocking=False and is not wired into the
    compile/replay pipeline. They were registered hard_fail (blocking) and so
    were structurally unsatisfiable as guards. This pins the reconciliation:
    their registry enforcement is downgraded to a non-blocking observation that
    matches the only real producer, so the producer-consistency gate above holds.
    """
    blocking = _blocking_codes()
    for code in (
        "TIME.SECTION_NO_TIMELINE",
        "TIME.TIMELINE_NO_SECTION",
        "TIME.CONTENT_DRIFT",
    ):
        spec = FINDING_REGISTRY.get(code)
        assert spec is not None, f"{code} missing from FINDING_REGISTRY"
        assert spec.role == "observation", f"{code} must reconcile to role=observation"
        assert spec.default_enforcement == "warn", (
            f"{code} must reconcile to non-blocking enforcement matching its producer"
        )
        assert code not in blocking, (
            f"{code} is still classified blocking; the rank-18 reconciliation did "
            "not take effect"
        )


# ---------------------------------------------------------------------------
# Guard-liveness coverage gate: the three-state FireDrillRegistry partition
# ---------------------------------------------------------------------------
#
# The classifier in lawvm.core.fire_drill_registry partitions every hard/strict
# finding code into exactly one of {live_drill, recorded_dead, no_drill_yet}.
# The drilled set and the debt allowlist are owned HERE (with the drills); the
# owned-deadness set is owned in the core module (RECORDED_DEAD). A code that is
# both drilled here AND recorded-dead is classified recorded_dead: the
# production-call-site honesty (no execution path reaches the gate) dominates the
# weaker "a drill can drive the gate function" claim.


def _guard_liveness_live_drill_codes() -> frozenset[str]:
    """The drilled codes that count as live_drill for the three-state partition.

    A FIRE_DRILLS code is live_drill UNLESS it is recorded-dead: the
    promotion-chain gates have a drill that drives the gate FUNCTION, but no
    production call site reaches the emit site, so production-reachability honesty
    reclassifies them as recorded_dead (see RECORDED_DEAD).
    """
    in_range = hard_or_strict_codes()
    return (frozenset(FIRE_DRILLS) & in_range) - frozenset(RECORDED_DEAD)


def test_guard_liveness_three_state_partition_is_consistent() -> None:
    """Coverage gate: every hard/strict finding lands in exactly one of three states.

    The guard-liveness states are {live_drill, recorded_dead, no_drill_yet}. This
    asserts the partition over all hard_fail/strict_fail finding codes is
    exhaustive (no code is silently un-accounted) and mutually exclusive (no code
    is in two states). This is the structural guard-liveness coverage gate: a new
    hard/strict guard cannot be added without consciously landing in one state.

    HONESTY BOUNDARY: live_drill proves the guard FIRES from production, not that
    it is semantically correct. recorded_dead is an OWNED deadness (no production
    call site), not a fix. no_drill_yet is declared debt. Never "all guards fire".
    """
    classification = classify_guard_liveness(
        live_drill_codes=_guard_liveness_live_drill_codes(),
        no_drill_yet_codes=frozenset(NO_FIRE_DRILL_YET) & hard_or_strict_codes(),
    )
    assert not classification.unaccounted, (
        "hard/strict finding codes silently un-accounted by the guard-liveness "
        f"three-state partition: {sorted(classification.unaccounted)}. Each must "
        "gain a fire-drill (live_drill), be recorded dead (recorded_dead, owned), "
        "or be declared debt (no_drill_yet)."
    )
    assert not classification.overlapping, (
        "hard/strict finding codes in more than one guard-liveness state (the "
        f"states must be mutually exclusive): {sorted(classification.overlapping)}"
    )
    assert classification.is_consistent()


def test_recorded_dead_entries_are_real_hard_or_strict_codes() -> None:
    """RECORDED_DEAD must name registered hard/strict codes with owner+reason+exit plan."""
    in_range = hard_or_strict_codes()
    for code in sorted(RECORDED_DEAD):
        spec = FINDING_REGISTRY.get(code)
        assert spec is not None, f"RECORDED_DEAD names unregistered code: {code}"
        assert code in in_range, (
            f"RECORDED_DEAD names non-hard/strict code {code!r}; the classifier "
            "ranges over hard_fail/strict_fail only"
        )
        entry = RECORDED_DEAD[code]
        assert isinstance(entry, GuardLivenessDebtEntry), (
            f"RECORDED_DEAD[{code!r}] must be a GuardLivenessDebtEntry"
        )
        assert entry.owner.strip(), f"RECORDED_DEAD[{code!r}] has an empty owner"
        assert entry.reason.strip(), f"RECORDED_DEAD[{code!r}] has an empty reason"
        assert entry.deletion_condition.strip(), (
            f"RECORDED_DEAD[{code!r}] has an empty deletion_condition (owned deadness "
            "must carry an exit plan, not be a permanent silent whitelist)"
        )


# ---------------------------------------------------------------------------
# T15 ratchet: every guard-liveness debt exemption carries an exit plan
# ---------------------------------------------------------------------------


def test_every_guard_liveness_exemption_has_owner_reason_and_deletion_condition() -> None:
    """T15: every exempt/deferred guard-liveness debt row is owned debt WITH an exit plan.

    The three guard-liveness exemption stores — ``NO_FIRE_DRILL_YET`` (drillable
    codes without a drill yet), ``RECORDED_DEAD`` (owned-dead gates with no
    production call site), and ``_KNOWN_NO_PRODUCTION_EMIT`` (blocking codes with
    no in-scope production emit site) — must never degrade into a permanent silent
    whitelist. Every entry has to name three things:

    * ``owner`` — the production module/family that owns the code's emit site;
    * ``reason`` — why the debt exists;
    * ``deletion_condition`` — the concrete condition that retires the entry.

    A new exemption added without a deletion_condition (or with an empty owner /
    reason) fails here: owned debt must come with a stated way out.
    """
    stores: dict[str, dict[str, GuardLivenessDebtEntry]] = {
        "NO_FIRE_DRILL_YET": NO_FIRE_DRILL_YET,
        "RECORDED_DEAD": RECORDED_DEAD,
        "_KNOWN_NO_PRODUCTION_EMIT": _KNOWN_NO_PRODUCTION_EMIT,
    }
    offenders: list[str] = []
    for store_name, store in stores.items():
        for code, entry in sorted(store.items()):
            if not isinstance(entry, GuardLivenessDebtEntry):
                offenders.append(f"{store_name}[{code!r}]: not a GuardLivenessDebtEntry")
                continue
            for field in ("owner", "reason", "deletion_condition"):
                value = getattr(entry, field)
                if not isinstance(value, str) or not value.strip():
                    offenders.append(f"{store_name}[{code!r}].{field} is empty")
    assert not offenders, (
        "guard-liveness debt exemptions missing an owner/reason/deletion_condition "
        "(owned debt must carry an exit plan, not be a permanent silent whitelist): "
        f"{offenders}"
    )
