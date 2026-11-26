"""EU Replay Pipeline for orchestrating statute replay using Cellar metadata."""

# Diagnostic/migration apply lane: materializes for corpus work but does not
# make a reliance-grade legal-state mutation claim while phase-local admission
# remains in observe mode.
from lawvm.core.regex_safety import compile_classifier_regex
EU_APPLY_RELIANCE_NONCLAIM = "eu_apply.apply.nonclaim.not_reliance_grade_legal_state_mutation.v1"


import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from lawvm.core.apply_seam import (
    AppliedOp,
    ApplyProfile,
    MaterializeResult,
    apply_op,
    default_phase_local_admission,
)
from lawvm.core.archive_safety import ArchiveMemberTooLarge
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.filter_result import (
    FilterConservationReport,
    FilterResult,
    RejectedItem,
    assert_filter_conservation_report_matches_result,
    assert_filter_result_conservation,
    compose_filter_results,
)
from lawvm.core.invariant_profiles import CORE_REPLAY_DELTA_MINIMAL_FAMILIES
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.semantic_types import IRNodeKind, legacy_text_action_value
from lawvm.core.ir_helpers import irnode_to_text, kind_str, structural_subtree_hash
from lawvm.core.mutation_boundary import TreePath, TreePaths, diff_ir_paths_identity_pruned
from lawvm.core.temporal import TemporalEvent
from lawvm.core.timeline import (
    Timelines,
    compile_timelines_ex,
    materialize_pit,
    materialize_pit_ex,
)
from lawvm.core.timeline_results import (
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCompilationResult,
    require_materialized_statute,
)

def _compile_eu_timelines(
    base: IRStatute,
    ops: list[LegalOperation],
    *,
    temporal_events: tuple[TemporalEvent, ...],
    checked_transition_history_input: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None,
) -> TimelineCompilationResult:
    return compile_timelines_ex(
        base,
        ops,
        temporal_events=temporal_events,
        checked_transition_history_input=checked_transition_history_input,
    )
from lawvm.core.totalization import FailureClass, Reject
from lawvm.core import tree_ops
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.eu.totalization_table import EU_TOTALIZATION_TABLE
from lawvm.core.phase_result import Finding
from lawvm.core.replay_lints import build_text_duplication_findings
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.eu.eu_ordering import order_eu_ops
from lawvm.eu.fmx4_amendment_grammar import lower_amending_act
from lawvm.eu.grafter import parse_eu_regulation_ir
from lawvm.eu.ops_parser import (
    EU_OPS_PARSER_REGEX_RESIDUAL,
    EUOpsParser,
    EUOpsParserDiagnostic,
)
from lawvm.eu import cellar
from lawvm.eu.cellar import NoticeRequest, _request_notice
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.core.quirks_disposition import QuirksDisposition, coerce_quirks_disposition
from lawvm.core.frozen_values import FrozenDiagnosticValue, freeze_mapping


# ---------------------------------------------------------------------------
# Kind mapping: ops parser vocabulary → grafter IR vocabulary
# ---------------------------------------------------------------------------
# The ops parser (stanza NLP) emits EU-native kinds like "article".
# The grafter maps FMX4 tags to LawVM IR kinds: ARTICLE → "section", etc.
# This map bridges the two so a full-path bind can locate targets.
# Replace/repeal do not call ``tree_ops.find`` (first scope step + leaf).

_EU_OPS_KIND_TO_IR: dict[str, str] = {
    "article": "section",  # FMX4 ARTICLE → IR "section"
    "paragraph": "paragraph",  # same
    "point": "item",  # FMX4 ITEM → IR "item"
    "annex": "annex",  # same
    "recital": "recital",  # same
    "subparagraph": "subparagraph",  # same
    "chapter": "chapter",  # same
    "division": "division",  # same
}


@dataclass(frozen=True)
class EUPipelineDiagnostic:
    rule_id: str
    family: str
    phase: str
    reason: str
    celex: str
    exception_type: str
    blocking: bool = True
    strict_disposition: str = "block"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD
    detail: dict[str, object] = field(default_factory=dict)

    def as_detail(self) -> dict[str, FrozenDiagnosticValue]:
        payload = dict(diagnostic_detail(
            rule_id=self.rule_id,
            family=self.family,
            phase=self.phase,
            reason=self.reason,
            blocking=self.blocking,
            strict_disposition=self.strict_disposition,
            quirks_disposition=self.quirks_disposition,
            celex=self.celex,
            exception_type=self.exception_type,
        ))
        if self.detail:
            payload["detail"] = freeze_mapping(self.detail)
        return payload


def _map_address(addr: LegalAddress) -> LegalAddress:
    """Translate ops-parser kinds in a LegalAddress to grafter IR kinds."""
    mapped = tuple((_EU_OPS_KIND_TO_IR.get(kind.lower(), kind.lower()), label) for kind, label in addr.path)
    # The compartment ``root`` selector (§5.3 / §7 delta #6) is a property of
    # WHICH state root the address lives under, not a kind to be remapped, so it
    # threads through the kind translation untouched — ``None`` (body) stays
    # ``None`` (byte-identical), ``"supplements"`` (annex) stays ``"supplements"``.
    return LegalAddress(path=mapped, special=addr.special, root=addr.root)


EU_REPLAY_UNSUPPORTED_ACTION = "eu_replay_unsupported_action"
EU_REPLAY_UNKNOWN_ACTION = "eu_replay_unknown_action"
EU_REPLAY_TEXT_PAYLOAD_MISSING = "eu_replay_text_payload_missing"
EU_REPLAY_TARGET_NOT_FOUND = "eu_replay_target_not_found"
EU_REPLAY_TARGET_PATH_AMBIGUOUS = "eu_replay_target_path_ambiguous"
EU_REPLAY_PARENT_NOT_FOUND = "eu_replay_parent_not_found"
EU_REPLAY_INSERT_PARENT_SCOPE_UNRESOLVED = "eu_replay_insert_parent_scope_unresolved"
EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE = "eu_replay_regex_residual_non_executable"


class EUApplyInvariantError(RuntimeError):
    """An EU apply attempt returned an inconsistent result."""

# Discovery/fetch failures, and a nonempty source that yielded no operations.
# An empty list or empty text with one of these rules is not "no affecting
# acts" and is not a successful replay. ``eu_replay_empty_operative_extraction``
# is the same refusal for a selected source whose text is nonempty.
# A programme whose every op is a verb-regex residual is a different failure:
# ``replay_statute`` sets ``error`` to ``EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE``
# and does not return the unamended baseline as ``replayed``.
EU_ACQUISITION_FAILURE_RULES = frozenset(
    {
        "eu_affecting_discovery_failed",
        "eu_amendment_text_fetch_failed",
        "eu_amendment_text_empty",
        "eu_replay_empty_operative_extraction",
    }
)

_EU_LABEL_NOISE = compile_classifier_regex(
    r"[^0-9A-Za-z]+",
    classifier_id="eu.pipeline.EU_LABEL_NOISE",
    enable_prefilter=False,
)


def _eu_label_key(label: str) -> str:
    """Label identity used only to compare an already-found path with an address."""
    return _EU_LABEL_NOISE.sub("", label).casefold()


def _eu_op_is_regex_residual(op: LegalOperation) -> bool:
    """True when the op was minted by the verb-regex residual parser."""
    if op.witness_rule_id == EU_OPS_PARSER_REGEX_RESIDUAL:
        return True
    return EU_OPS_PARSER_REGEX_RESIDUAL in op.provenance_tags


def _eu_replay_programme_is_regex_residual_only(ops: list[LegalOperation]) -> bool:
    """True when the programme has ops and every one is a verb-regex residual."""
    return bool(ops) and all(_eu_op_is_regex_residual(op) for op in ops)


def _eu_full_target_matches(
    container: IRNode,
    steps: list[tuple[str, str]],
) -> list[tuple[tuple[str, str], ...]]:
    """Bind replace/repeal only on the full address.

    A match is a node path whose contiguous suffix is every requested step.
    Zero matches (a partial address, or a missing node) and more than one
    match are not a target. This does not call ``tree_ops.find``.
    """
    if not steps or not steps[-1][1]:
        return []
    last_kind, last_label = steps[-1]
    candidates = tree_ops.find_all(container, last_kind, last_label)
    suffix = tuple(steps)
    matches: list[tuple[tuple[str, str], ...]] = []
    for candidate in candidates:
        if len(candidate) < len(suffix):
            continue
        tail = candidate[-len(suffix) :]
        if all(
            kind_str(found_kind) == kind_str(want_kind)
            and _eu_label_key(found_label) == _eu_label_key(want_label)
            for (found_kind, found_label), (want_kind, want_label) in zip(
                tail, suffix, strict=True
            )
        ):
            matches.append(tuple(candidate))
    return matches


def _append_eu_replay_adjudication(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    kind: str,
    message: str,
    op: LegalOperation,
    detail: dict[str, Any] | None = None,
) -> None:
    """Append an EU replay adjudication when a sink list is available."""
    if adjudications_out is None:
        return
    detail_payload: dict[str, Any] = dict(detail or {})
    family = ""
    if kind == EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE:
        family = "regex_residual"
    elif kind == EU_REPLAY_TARGET_PATH_AMBIGUOUS:
        family = "ambiguous_target_path"
    elif kind in {
        EU_REPLAY_UNSUPPORTED_ACTION,
        EU_REPLAY_UNKNOWN_ACTION,
        EU_REPLAY_TEXT_PAYLOAD_MISSING,
        EU_REPLAY_TARGET_NOT_FOUND,
        EU_REPLAY_PARENT_NOT_FOUND,
        EU_REPLAY_INSERT_PARENT_SCOPE_UNRESOLVED,
    }:
        family = "unsupported_or_unresolved_action"
    elif kind == "eu_replay_tree_invariant_violation":
        family = "tree_invariant_violation"
    detail_payload = diagnostic_detail(
        rule_id=kind,
        phase="replay",
        family=family,
        blocking=bool(detail_payload.get("blocking", True)),
        detail=detail_payload,
    )
    adjudications_out.append(
        CompileAdjudication(
            kind=kind,
            message=message,
            source_statute=op.source.statute_id if op.source else "",
            op_id=op.op_id,
            blocking=bool(detail_payload["blocking"]),
            phase=str(detail_payload["phase"]),
            detail=detail_payload,
        )
    )


def _eu_adjudication_from_finding(finding: Finding) -> CompileAdjudication:
    """Project replay-lint findings into the EU replay compatibility bag."""
    detail = dict(finding.detail)
    blocking = bool(finding.blocking)
    phase = str(detail.get("phase") or "")
    if not phase:
        raise ValueError(
            f"EU replay-lint finding kind={finding.kind!r} carries no phase; "
            "the finding emitter must set detail['phase']."
        )
    detail.setdefault("blocking", blocking)
    detail.setdefault("strict_disposition", "block" if blocking else "record")
    detail.setdefault("quirks_disposition", "record")
    message = str(detail.pop("message", "") or "")
    return CompileAdjudication(
        kind=str(finding.kind or ""),
        message=message,
        source_statute=str(finding.source_statute or ""),
        blocking=blocking,
        phase=phase,
        detail=detail,
    )


def _eu_adjudication_from_pipeline_diagnostic(
    diagnostic: EUPipelineDiagnostic,
) -> CompileAdjudication:
    detail = diagnostic.as_detail()
    return CompileAdjudication(
        kind=diagnostic.rule_id,
        message=diagnostic.reason,
        source_statute=diagnostic.celex,
        blocking=bool(diagnostic.blocking),
        phase=str(diagnostic.phase),
        detail=detail,
    )


def _eu_adjudication_from_parser_diagnostic(
    act_celex: str,
    diagnostic: EUOpsParserDiagnostic,
) -> CompileAdjudication:
    detail = diagnostic.as_detail()
    detail["celex"] = act_celex
    return CompileAdjudication(
        kind=diagnostic.rule_id,
        message=diagnostic.reason,
        source_statute=act_celex,
        blocking=bool(diagnostic.blocking),
        phase=str(diagnostic.phase),
        detail=detail,
    )


# ── EV-05 execution-authorization: EU proof minting + resolver ────────────────
#
# The genuine authority for an EU state-mutating op is its AMENDING ACT — the
# act whose enacting terms directed the change. EU stamps that act's CELEX into
# ``op.source.statute_id`` at every lowering site: ``fmx4_amendment_grammar._source``
# (the real grammar lowering) sets ``statute_id=amending_celex`` and
# ``pipeline.compile_ops_for_statute`` re-stamps each parsed op with the
# discovered affecting act's CELEX (``OperationSource(statute_id=act_celex)``).
# ``_mint_eu_execution_authorization`` projects that known authority into a typed
# :class:`ExecutionAuthorization` proof; the EU resolver
# (:func:`_eu_execution_authorization`) prefers a proof already minted onto the
# op's carrier and otherwise mints one HERE from the op's source CELEX, so EU need
# not re-stamp every upstream op-construction site (byte-identity-safe).
#
# An op with NO amending-act identity has UNKNOWN authority and no proof is
# fabricated, so the EV-05 observe gate fires honestly on it (the real
# unauthorized residue). Two EU cases are unknown: (a) a blank/absent
# ``op.source`` / blank ``statute_id``, and (b) the compat ``EUOpsParser`` stub,
# which stamps the literal ``statute_id="unknown"`` sentinel (``ops_parser.py``)
# — that is NOT a real CELEX, so it is treated as unknown authority, not minted.

#: The EU execution-authorization rule family stamped into a minted proof's
#: ``authorization_rule_id``. The concrete rule_id appends the amending act CELEX,
#: so the proof points at the authorizing act (``eu_amending_act:<celex>``).
_EU_EXECUTION_AUTHORIZATION_RULE = "eu_amending_act_authorizes_apply"

#: The ``EUOpsParser`` compat-stub sentinel stamped when no real amending-act
#: CELEX is known for an op (``ops_parser.py``). It is NOT a real act id, so it is
#: treated as unknown authority — no proof is minted, the EV-05 gate fires.
_EU_UNKNOWN_SOURCE_SENTINEL = "unknown"


def _mint_eu_execution_authorization(
    op: LegalOperation,
) -> ExecutionAuthorization | None:
    """Mint a typed ``ExecutionAuthorization`` from an EU op's amending-act CELEX.

    The authority an EU op carries is its source amending act: the act whose
    enacting terms directed this change is what authorizes the apply. When the op
    carries a real ``op.source.statute_id`` (the amending act CELEX, NOT the
    ``"unknown"`` compat-stub sentinel), that is a GENUINELY KNOWN authority, so we
    mint a replay-authorized proof whose ``authorization_rule_id`` names the
    concrete act (``eu_amending_act:<celex>``) and whose ``detail`` records the
    witness rule id (read-as-witness only — §2.10). When the op carries no
    amending-act identity (no ``source`` / blank or ``"unknown"`` ``statute_id``),
    the authority is UNKNOWN: we return ``None`` and never fabricate a proof, so
    the EV-05 gate honestly witnesses that op as unauthorized.

    The proof is replay-authorized (``executable``/``effect_execution_authorization`` both
    ``True``) because the amending act IS the apply authority for EU's replay lane
    — EU's apply is the act executing its own directed changes. This is the honest
    EU footing, not a blanket pass: the gate still fires on every op whose
    authorizing act is not identified (the ``"unknown"`` compat-stub residue).
    """
    source = op.source
    statute_id = (source.statute_id if source is not None else "") or ""
    if not statute_id or statute_id == _EU_UNKNOWN_SOURCE_SENTINEL:
        return None
    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="assessment_satisfied",
        authorization_rule_id=f"eu_amending_act:{statute_id}",
        owner_phase="apply",
        strict_disposition="record",
        quirks_disposition=QuirksDisposition.RECORD,
        safe_default="execute_only_after_amending_act_identity_is_known",
        required_proofs=(),
        forbidden_shortcuts=(
            "treat_op_existence_as_replay_authority_without_amending_act",
        ),
        detail={
            "rule_family": _EU_EXECUTION_AUTHORIZATION_RULE,
            "amending_act": statute_id,
            "witness_rule_id": op.witness_rule_id or "",
            "owner": "eu/pipeline:_mint_eu_execution_authorization",
        },
    )


def _eu_execution_authorization(
    op: LegalOperation,
) -> ExecutionAuthorization | None:
    """EU ``authorization_resolver``: read a minted proof, else mint from source.

    Prefers an ``ExecutionAuthorization`` already minted onto the op's
    ``execution_authorization`` carrier (the generic
    ``core/apply_seam.read_op_execution_authorization`` path); if the op carries
    none, mints one from its amending-act CELEX via
    :func:`_mint_eu_execution_authorization`. Returns ``None`` only when the op's
    authority is genuinely unknown (no amending act / the ``"unknown"`` compat-stub
    sentinel) — the honest EV-05 residue.
    """
    if op.execution_authorization is not None:
        return op.execution_authorization
    return _mint_eu_execution_authorization(op)


# ---------------------------------------------------------------------------
# apply_eu_ops: wire LegalOperations to tree_ops
# ---------------------------------------------------------------------------


def apply_eu_ops(
    base: IRStatute,
    ops: list[LegalOperation],
    adjudications_out: list[CompileAdjudication] | None = None,
    *,
    bound_targets_out: dict[str, LegalAddress] | None = None,
) -> IRStatute:
    """Apply compiled LegalOperations to an EU baseline IRStatute.

    For each operation:
      - replace: bind the full target path, or reject it, then replace with payload
      - repeal:  bind the full target path, or reject it, then remove it
      - insert:  find parent container, insert payload at sorted position

    Operations that cannot be resolved (target not found, missing payload,
    unsupported action) are skipped and emitted as compile adjudications when
    ``adjudications_out`` is provided. Returns a new IRStatute with replay stats
    in metadata; the original is not mutated.

    Args:
        base: The parsed baseline IRStatute (from parse_eu_regulation_ir).
        ops:  List of LegalOperations (from EUOpsParser.extract_ops).

    Returns:
        A new IRStatute with all applicable operations applied.
    """
    # The shared IR is frozen; build a new tree only when applying ops.
    body = base.body
    # EU annexes are grafted into ``IRStatute.supplements`` (a flat list of
    # top-level ``annex`` IRNodes), NOT into ``body`` — see ``eu/grafter.py``
    # (``root.findall("ANNEX") → supplements``). ``annex:*`` ops therefore cannot
    # resolve against ``body``; they resolve against a synthetic BODY-kind
    # container wrapping ``supplements`` (built on demand from this running
    # list). Mutated back through ``_write_supplements`` and threaded to the
    # returned ``IRStatute``. Kept as a running ``list`` so REPLACE/REPEAL on an
    # annex compose across ops in input order, exactly as ``body`` mutations do.
    supplements: list[IRNode] = list(base.supplements)
    applied = 0
    skipped = 0
    # Per-op landed flag set by the materializer's dispatch (the seam reads the
    # body-identity ``new_state is not base_state`` signal, but EU also needs an
    # explicit flag because the post-apply side-channel audits below run only on
    # a landed write — mirrors SE/EE's ``_*_op_applied`` carrier).
    _eu_op_applied = False
    bound_target: LegalAddress | None = None
    # The mapped target/action of the op currently being dispatched, surfaced
    # from the materializer so the fold's post-apply audits (which read
    # ``action``/``target`` in their detail payloads, verbatim from the prior
    # inline fold) see the same values the dispatch did.
    target: LegalAddress = LegalAddress(path=())
    action: object = ""
    seen_invariant_violations: set[str] = set()
    seen_duplication_warnings: set[tuple[tuple[str, object], ...]] = set()
    replay_tree_invariant_families = CORE_REPLAY_DELTA_MINIMAL_FAMILIES

    def _duplication_warning_key(warning: dict[str, object]) -> tuple[tuple[str, object], ...]:
        return tuple(sorted(warning.items()))

    def _record_invariant_violations(op: LegalOperation, target: LegalAddress) -> None:
        for violation in tree_ops.iter_tree_invariant_violations(body, families=replay_tree_invariant_families):
            if violation.message in seen_invariant_violations:
                continue
            violation_detail = violation.to_dict()
            _append_eu_replay_adjudication(
                adjudications_out,
                kind="eu_replay_tree_invariant_violation",
                message="EU replay violated order/duplication tree invariant after applying an op.",
                op=op,
                detail={
                    "action": str(action),
                    "target": str(target),
                    "violation": violation.message,
                    "invariant_kind": violation_detail["kind"],
                    "invariant_path": violation_detail["path"],
                    "invariant": violation_detail,
                },
            )
            seen_invariant_violations.add(violation.message)

    def _record_new_duplication_warnings(
        before_body,
        op: LegalOperation,
        target: LegalAddress,
    ) -> None:
        if adjudications_out is None:
            return
        before_warnings = {
            _duplication_warning_key(warning) for warning in tree_ops.find_text_duplication_warnings(before_body)
        }
        for warning in tree_ops.find_text_duplication_warnings(body):
            warning_key = _duplication_warning_key(warning)
            if warning_key in before_warnings or warning_key in seen_duplication_warnings:
                continue
            adjudications_out.append(
                CompileAdjudication(
                    kind="text_duplication_warning",
                    message="Replay output contains a suspicious duplicated text tract.",
                    source_statute=op.source.statute_id if op.source else "",
                    op_id=op.op_id,
                    blocking=False,
                    phase="apply_op",
                    detail=diagnostic_detail(
                        rule_id="text_duplication_warning",
                        phase="apply_op",
                        blocking=False,
                        action=str(action),
                        target=str(target),
                        detail=warning,
                    ),
                )
            )
            seen_duplication_warnings.add(warning_key)

    # ── EU materializer (Wave 4, design §3.1/§3.5). ──────────────────────────
    # The per-op tree dispatch — EU's inline REPLACE/REPEAL/INSERT tree_ops CoW
    # (and the verbatim text_replace/text_repeal/renumber/unknown skip lanes)
    # IS the EU :class:`Materializer`. It is a thin closure over the prior
    # inline fold body: each prior ``continue`` is now a bare ``return`` and
    # the prior ``applied += 1`` is mirrored by ``_mark_applied()`` (which both
    # increments EU's ``applied`` counter and sets the per-op landed flag the
    # materializer returns). The ``continue`` → ``return`` rewrite is purely
    # control-flow; the mutation semantics — and therefore the materialized
    # body, the ``applied``/``skipped`` counters, and every skip adjudication —
    # are byte-identical. text_replace/text_repeal/renumber REMAIN skipped
    # exactly as today (the ``eu_replay_unsupported_action`` lane), and ops
    # apply in the input (Cellar-discovery) order with NO reordering.
    #
    # EU-SPECIFIC vs SEAM-OWNED. The post-apply per-op side-channel audits
    # (``_record_invariant_violations`` / ``_record_new_duplication_warnings``)
    # are WHOLE-STATUTE audits run per-op, not the universal per-op apply step;
    # they stay in the fold below (run only on a landed write, reading the
    # ``pre_op_body`` snapshot), keeping their adjudication output byte-identical.
    # The seam owns the (here-disabled) receipt/coverage outputs and the
    # boundary gate (``off``; EU runs no per-op mutation-boundary probe today,
    # so the gate is genuinely absent — byte-identical to the prior fold).
    def _eu_materialize_one(
        before_body: IRNode, op: LegalOperation
    ) -> MaterializeResult[IRNode]:
        nonlocal body, applied, skipped, target, action
        body = before_body
        target = _map_address(op.target)
        path_steps = list(target.path)
        action = legacy_text_action_value(op)

        if _eu_op_is_regex_residual(op):
            # The compat parser's verb hit is a residual witness, not a repeal
            # or replace. Refusing here is what keeps ``apply_eu_ops`` from
            # executing it, including after a CELEX restamp.
            _append_eu_replay_adjudication(
                adjudications_out,
                kind=EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE,
                message="EU replay refused a verb-regex residual; it is not apply authority.",
                op=op,
                detail={
                    "action": str(action),
                    "target": str(target),
                    "reason_code": EU_OPS_PARSER_REGEX_RESIDUAL,
                },
            )
            skipped += 1
            return MaterializeResult(new_state=body, applied=False)

        def _mark_applied(path: TreePath, lane: str) -> None:
            nonlocal applied, _eu_op_applied, bound_target
            applied += 1
            _eu_op_applied = True
            bound_target = LegalAddress(
                path=path, special=target.special, root="supplements" if lane == "supplements" else None,
            )

        # ── Annex compartment-root resolution scope (§5.3 / §7 delta #6). ─────
        # WHICH address root the op targets is a property of the ADDRESS
        # (``op.target.root_kind()``), not a leaf-kind sniff on the path. A
        # ``supplements``-rooted target (the EU annex compartment, stamped at the
        # fmx4/ops_parser mint sites, mirroring the SE bilaga) resolves in the
        # annex compartment; everything else resolves against the statute
        # ``body``. This retires the former inline ``path_steps[0][0] == "annex"``
        # sniff that re-derived the compartment from the outermost path kind — the
        # only ``supplements``-rooted ops EU mints are exactly the whole-annex ops
        # whose address had ``annex`` as the first path step, and every body op
        # carries ``root=None``, so the op→lane partition is byte-identical.
        #
        # An annex-rooted target may still resolve in EITHER lane: some frontends
        # carry the annex INLINE in ``body`` (a top-level ``annex`` body child),
        # but the EU grafter places annexes in ``IRStatute.supplements`` (a flat
        # list of top-level annex IRNodes). ``_resolve_annex_target`` tries
        # ``body`` FIRST — byte-identical to the pre-compartment behaviour, so any
        # body-hosted annex keeps resolving exactly as before — then falls back to
        # ``supplements``. Supplements are wrapped in a synthetic BODY-kind
        # container so ``replace_at`` / ``remove_at`` on a unique full path
        # apply byte-identically, then
        # ``.children`` is unwrapped back to the running supplements list.
        # Non-annex (``root=None``) targets take the unchanged ``body``-only path,
        # so the conserved partition and every non-annex byte stay exactly as
        # before.
        annex_rooted = op.target.root_kind() == "supplements"

        def _supplements_container() -> IRNode:
            return tree_ops.with_children(base.body, list(supplements))

        def _write_supplements(container: IRNode) -> None:
            nonlocal supplements
            supplements = list(container.children)

        def _locate_full_target() -> tuple[str, TreePath | None, str]:
            """Unique full address, or absent/ambiguous. Annex prefers body, then supplements."""

            def _status(
                matches: list[tuple[tuple[str, str], ...]],
            ) -> tuple[TreePath | None, str]:
                if len(matches) == 1:
                    return matches[0], "unique"
                if len(matches) > 1:
                    return None, "ambiguous"
                return None, "absent"

            body_matches = _eu_full_target_matches(body, path_steps)
            if not annex_rooted:
                found_path, status = _status(body_matches)
                return "body", found_path, status
            if len(body_matches) == 1:
                return "body", body_matches[0], "unique"
            if len(body_matches) > 1:
                return "body", None, "ambiguous"
            found_path, status = _status(
                _eu_full_target_matches(_supplements_container(), path_steps)
            )
            return "supplements", found_path, status

        def _reject_unbound_target(
            verb: str,
            structural: StructuralAction,
            match_status: str,
        ) -> MaterializeResult[IRNode]:
            nonlocal skipped
            if match_status == "ambiguous":
                _append_eu_replay_adjudication(
                    adjudications_out,
                    kind=EU_REPLAY_TARGET_PATH_AMBIGUOUS,
                    message=f"EU replay skipped {verb}: full target path is not unique.",
                    op=op,
                    detail={
                        "action": verb,
                        "target": str(target),
                        "reason_code": "ambiguous_or_partial_path",
                    },
                )
            else:
                disposition = EU_TOTALIZATION_TABLE.lookup(
                    structural, FailureClass.TARGET_ABSENT
                )
                assert isinstance(disposition, Reject)
                _append_eu_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message=f"EU replay skipped {verb}: target not found.",
                    op=op,
                    detail={"action": verb, "target": str(target)},
                )
            skipped += 1
            return MaterializeResult(new_state=body, applied=False)

        def _resolve_insert_parent_path(
            parent_path: list[tuple[str, str]],
            container: IRNode,
        ) -> TreePath | None:
            """Resolve an INSERT parent, allowing anonymous wrapper prefixes.

            EU FMX4 bodies can wrap articles in structural containers that the
            source instruction does not name (for example ``DIVISION``). Exact
            ``tree_ops.resolve(body, section:8)`` therefore misses a real
            ``division:/section:8`` parent. Bind only when the requested parent
            path is a unique suffix under its stated first scope, so unrelated
            lookalike parents remain rejected by the existing scope diagnostics.
            """
            exact = tree_ops.resolve(container, parent_path)
            if exact is not None:
                return tuple(parent_path)
            if not parent_path:
                return ()
            first_kind, first_label = parent_path[0]
            last_kind, last_label = parent_path[-1]
            if not last_label:
                return None
            if len(parent_path) == 1:
                candidates = tree_ops.find_all(container, last_kind, last_label)
            else:
                candidates = tree_ops.find_all(
                    container,
                    last_kind,
                    last_label,
                    scope_kind=first_kind,
                    scope_label=first_label,
                )
            suffix = tuple(parent_path)
            matches = [
                tuple(candidate)
                for candidate in candidates
                if len(candidate) >= len(suffix) and tuple(candidate[-len(suffix) :]) == suffix
            ]
            return matches[0] if len(matches) == 1 else None

        if action == StructuralAction.REPLACE.value:
            if op.payload is None or (
                len(path_steps) == 1
                and path_steps[0][0] == "annex"
                and not irnode_to_text(op.payload).strip()
            ):
                # θ: (REPLACE, payload_missing) — table-sourced Reject (§2.3).
                disposition = EU_TOTALIZATION_TABLE.lookup(
                    StructuralAction.REPLACE, FailureClass.PAYLOAD_MISSING
                )
                assert isinstance(disposition, Reject)
                _append_eu_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message=(
                        "EU replay skipped whole-annex replace: payload has no body text."
                        if op.payload is not None
                        else "EU replay skipped replace: payload missing."
                    ),
                    op=op,
                    detail={"action": "replace", "target": str(target)},
                )
                skipped += 1
                return MaterializeResult(new_state=body, applied=False)
            # An empty target label (e.g. the sole-annex indirect form "The Annex
            # to Regulation X is replaced ..." which the FMX4 grammar lowers to
            # ``annex:`` with no coordinate) is an UNRESOLVABLE target, not a
            # crash. ``tree_ops.find`` fail-louds on an empty label (its
            # first-match contract requires a coordinate); routed unguarded that
            # ValueError escapes the conserved fold and discards EVERY op in the
            # set (the whole replay is lost to one un-coordinated annex op).
            # Treat it as the existing typed target-not-found SKIP so the op
            # becomes a rejected witness (§1.8 conservation) and the remaining
            # ops still apply. Resolving a bare ``annex:`` to the base's single
            # annex is deferred grammar work; here the seam must not crash.
            if not path_steps or not path_steps[-1][1]:
                # θ: (REPLACE, target_absent) — table-sourced Reject (§2.3).
                disposition = EU_TOTALIZATION_TABLE.lookup(
                    StructuralAction.REPLACE, FailureClass.TARGET_ABSENT
                )
                assert isinstance(disposition, Reject)
                _append_eu_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message="EU replay skipped replace: target not found.",
                    op=op,
                    detail={
                        "action": "replace",
                        "target": str(target),
                        "reason_code": "empty_target_label",
                    },
                )
                skipped += 1
                return MaterializeResult(new_state=body, applied=False)
            # Full address only. Annex-rooted targets try body, then supplements.
            # Ambiguous or partial paths are rejected, not a first leaf hit.
            lane, found, status = _locate_full_target()
            if found is None:
                return _reject_unbound_target("replace", StructuralAction.REPLACE, status)
            if lane == "supplements":
                _write_supplements(
                    tree_ops.replace_at(_supplements_container(), found, op.payload)
                )
            else:
                body = tree_ops.replace_at(body, found, op.payload)
            _mark_applied(found, lane)

        elif action == StructuralAction.REPEAL.value:
            # Empty target label ⇒ unresolvable target, not a crash (see the
            # REPLACE branch above): ``tree_ops.find`` fail-louds on an empty
            # label, which unguarded would escape the conserved fold and discard
            # the whole op set. Route through the existing typed skip lane.
            if not path_steps or not path_steps[-1][1]:
                # θ: (REPEAL, target_absent) — table-sourced Reject (§2.3).
                disposition = EU_TOTALIZATION_TABLE.lookup(
                    StructuralAction.REPEAL, FailureClass.TARGET_ABSENT
                )
                assert isinstance(disposition, Reject)
                _append_eu_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message="EU replay skipped repeal: target not found.",
                    op=op,
                    detail={
                        "action": "repeal",
                        "target": str(target),
                        "reason_code": "empty_target_label",
                    },
                )
                skipped += 1
                return MaterializeResult(new_state=body, applied=False)
            lane, found, status = _locate_full_target()
            if found is None:
                return _reject_unbound_target("repeal", StructuralAction.REPEAL, status)
            if lane == "supplements":
                _write_supplements(tree_ops.remove_at(_supplements_container(), found))
            else:
                body = tree_ops.remove_at(body, found)
            _mark_applied(found, lane)

        elif action == StructuralAction.INSERT.value:
            if op.payload is None:
                # θ: (INSERT, payload_missing) — table-sourced Reject (§2.3).
                disposition = EU_TOTALIZATION_TABLE.lookup(
                    StructuralAction.INSERT, FailureClass.PAYLOAD_MISSING
                )
                assert isinstance(disposition, Reject)
                _append_eu_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message="EU replay skipped insert: payload missing.",
                    op=op,
                    detail={"action": "insert", "target": str(target)},
                )
                skipped += 1
                return MaterializeResult(new_state=body, applied=False)
            # For insert, the target address specifies where to insert.
            # The parent is target minus the last path element.
            if len(path_steps) > 1:
                parent_path = path_steps[:-1]
                parent_kind = parent_path[-1][0]
                parent_label = parent_path[-1][1]
                parent_lane = "body"
                resolved_parent_path = _resolve_insert_parent_path(parent_path, body)
                if resolved_parent_path is None and annex_rooted:
                    resolved_parent_path = _resolve_insert_parent_path(
                        parent_path, _supplements_container()
                    )
                    if resolved_parent_path is not None:
                        parent_lane = "supplements"
                if resolved_parent_path is None:
                    parent_candidate_container = (
                        _supplements_container() if annex_rooted else body
                    )
                    unscoped_parent_candidates = tree_ops.find_all(
                        parent_candidate_container, parent_kind, parent_label
                    )
                    if unscoped_parent_candidates and len(parent_path) > 1:
                        # θ: (INSERT, parent_scope_unresolved) — table-sourced
                        # Reject (§2.3); the scope miss, distinct code from the
                        # plain parent miss below.
                        disposition = EU_TOTALIZATION_TABLE.lookup(
                            StructuralAction.INSERT, FailureClass.PARENT_SCOPE_UNRESOLVED
                        )
                        assert isinstance(disposition, Reject)
                        _append_eu_replay_adjudication(
                            adjudications_out,
                            kind=disposition.code,
                            message=(
                                "EU replay skipped insert: scoped parent path not found; "
                                "unscoped lookalike parent candidates were ignored."
                            ),
                            op=op,
                            detail={
                                "action": "insert",
                                "target": str(target),
                                "parent_kind": parent_kind,
                                "parent_label": parent_label,
                                "parent_path": [f"{kind}:{label}" for kind, label in parent_path],
                                "unscoped_parent_candidates": [
                                    [f"{kind}:{label}" for kind, label in candidate_path]
                                    for candidate_path in unscoped_parent_candidates
                                ],
                            },
                        )
                        skipped += 1
                        return MaterializeResult(new_state=body, applied=False)
                    # θ: (INSERT, parent_unresolved) — table-sourced Reject (§2.3).
                    disposition = EU_TOTALIZATION_TABLE.lookup(
                        StructuralAction.INSERT, FailureClass.PARENT_UNRESOLVED
                    )
                    assert isinstance(disposition, Reject)
                    _append_eu_replay_adjudication(
                        adjudications_out,
                        kind=disposition.code,
                        message="EU replay skipped insert: parent target not found.",
                        op=op,
                        detail={
                            "action": "insert",
                            "target": str(target),
                            "parent_kind": parent_kind,
                            "parent_label": parent_label,
                            "parent_path": [f"{kind}:{label}" for kind, label in parent_path],
                        },
                    )
                    skipped += 1
                    return MaterializeResult(new_state=body, applied=False)
            else:
                resolved_parent_path = ()  # insert at body level
                parent_lane = "supplements" if annex_rooted else "body"
            if parent_lane == "supplements":
                _write_supplements(
                    tree_ops.insert_sorted(
                        _supplements_container(), resolved_parent_path, op.payload
                    )
                )
            else:
                body = tree_ops.insert_sorted(body, resolved_parent_path, op.payload)
            _mark_applied(
                (*resolved_parent_path, (kind_str(op.payload.kind), op.payload.label or "")),
                parent_lane,
            )

        elif action in ("text_replace", "text_repeal", "renumber"):
            # Not yet supported for EU pipeline. For a RENUMBER, the lowered op
            # carries its destination as a ``renumber_to=`` provenance tag
            # (fmx4_amendment_grammar); echo it into the skip witness so a triager
            # can see WHERE it was renumbered to, not just that it was skipped
            # (the destination would otherwise survive only on the op object).
            skip_detail: dict[str, str] = {"action": action, "target": str(target)}
            renumber_to = next(
                (
                    t.split("=", 1)[1]
                    for t in (op.provenance_tags or ())
                    if t.startswith("renumber_to=")
                ),
                None,
            )
            if renumber_to:
                skip_detail["renumber_to"] = renumber_to
            # θ: (META, unsupported_action) — a recognized action outside EU's
            # routable set; table-sourced Reject (§2.3).
            disposition = EU_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.UNSUPPORTED_ACTION
            )
            assert isinstance(disposition, Reject)
            _append_eu_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EU replay skipped unsupported action.",
                op=op,
                detail=skip_detail,
            )
            skipped += 1
            return MaterializeResult(new_state=body, applied=False)

        elif action == "unknown":
            # θ: (META, unknown_action) — an unrecognized action; table-sourced
            # Reject (§2.3).
            disposition = EU_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.UNKNOWN_ACTION
            )
            assert isinstance(disposition, Reject)
            _append_eu_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EU replay skipped unknown action.",
                op=op,
                detail={"target": str(target)},
            )
            skipped += 1
            return MaterializeResult(new_state=body, applied=False)

        else:
            # θ: (META, unknown_action) — an unrecognized action; table-sourced
            # Reject (§2.3).
            disposition = EU_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.UNKNOWN_ACTION
            )
            assert isinstance(disposition, Reject)
            _append_eu_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EU replay skipped unknown action.",
                op=op,
                detail={"action": str(action), "target": str(target)},
            )
            skipped += 1
            return MaterializeResult(new_state=body, applied=False)

        return MaterializeResult(new_state=body, applied=_eu_op_applied)

    # ── EU apply profile (Wave 4, design §3.1). ──────────────────────────────
    # ``boundary_mode="off"``: EU runs no per-op mutation-boundary probe today,
    # so the gate is genuinely absent — byte-identical to the prior fold.
    # ``emit_receipts``/``emit_coverage`` are False on the bare fold: the
    # additive per-op receipt lane is produced by the dedicated
    # ``eu_replay_write_receipts`` / ``apply_eu_ops_conserved(emit_receipts=True)``
    # callers, so the bare ``apply_eu_ops`` result (the materialized IRStatute +
    # the ``eu_replay_*_op_count`` metadata) stays byte-identical (no new
    # artifacts). ``receipt_helper_prefix="apply_eu_ops"`` +
    # ``renumber_migration_rule_ids=("eu_renumber_relabel",)`` make the
    # seam-synthesized receipt byte-identical to EU's existing
    # ``_eu_emit_one_op_receipt`` if a future caller routes receipts through the
    # seam (proven additive in ``tests/test_eu_apply_seam_parallel_run.py``).
    # ── EU EV-05 authorization resolver (this task). ─────────────────────────
    # ``authorization_resolver`` mints/reads a real ``ExecutionAuthorization``
    # proof from each op's amending-act CELEX (``_eu_execution_authorization``) so
    # the EV-05 observe gate goes QUIET for every op whose authorizing act is known
    # (the real grammar-lowered + Cellar-re-stamped ops) and fires only on the
    # genuinely unauthorized residue (the ``EUOpsParser`` compat-stub ops carrying
    # the ``"unknown"`` source sentinel). It is OBSERVE-only: the seam routes the
    # EV-05 witness to ``AppliedOp.observations`` (never production ``findings`` /
    # adjudications), so EU's materialized statute + every skip adjudication stay
    # byte-identical. EU is NOT flipped to block on the gate — that is a future
    # measure-then-promote step. AM-01 is intentionally NOT wired: EU lands ONLY
    # grammar-recognized ops (each with an explicit ``witness_rule_id``); its
    # typed residuals / uncovered-instruction shapes are DIAGNOSTICS that never
    # become landed ops, so there is no Parsed-vs-Recovered population ON landed
    # ops for the AM-01 gate to measure (unlike EE's ``scope_confidence`` rungs).
    eu_apply_profile: ApplyProfile[IRNode] = ApplyProfile(
        jurisdiction="eu",
        materializer=_eu_materialize_one,
        boundary_mode="off",
        emit_receipts=False,
        emit_coverage=False,
        renumber_migration_rule_ids=("eu_renumber_relabel",),
        receipt_helper_prefix="apply_eu_ops",
        authorization_resolver=_eu_execution_authorization,
        phase_local_admission_validator=default_phase_local_admission,
        phase_local_admission_mode="observe",
    )

    # ── Seam loop (design §3.1): apply each op through the unified per-op
    # kernel. The EU materializer carries the substantive REPLACE/REPEAL/INSERT
    # dispatch (and the skip lanes + ``applied``/``skipped`` counters via
    # closures); the seam owns the ``applied`` derivation and the (here-disabled)
    # receipt/coverage outputs. There is NO ordering: ops feed in Cellar-discovery
    # order (the input order), so the seam loop preserves it byte-for-byte. The
    # post-apply per-op side-channel audits stay in the fold (run only on a
    # landed write, reading the ``pre_op_body`` snapshot).
    # ────────────────────────────────────────────────────────────────────────
    for op in ops:
        _eu_op_applied = False
        bound_target = None
        pre_op_body = body
        applied_result: AppliedOp[IRNode] = apply_op(
            body,
            op,
            provenance=op.source,
            profile=eu_apply_profile,
            source_statute=op.source.statute_id if op.source is not None else "",
        )
        body = applied_result.new_state
        # The seam measures body changes. A supplements write still has a
        # resolved target that the timeline compiler needs.
        if applied_result.applied or _eu_op_applied:
            if bound_target is None:
                raise EUApplyInvariantError(f"Applied EU operation {op.op_id!r} has no bound target")
            if bound_targets_out is not None:
                bound_targets_out[op.op_id] = bound_target
        if applied_result.applied:
            # ``target``/``action`` were set by the materializer's dispatch for
            # this op; the audits read them (and ``pre_op_body``) exactly as the
            # prior inline fold did inside each applied branch.
            _record_invariant_violations(op, target)
            _record_new_duplication_warnings(pre_op_body, op, target)

    metadata = dict(base.metadata)
    metadata["eu_replay_applied_op_count"] = applied
    metadata["eu_replay_skipped_op_count"] = skipped

    return IRStatute(
        statute_id=base.statute_id,
        title=base.title,
        body=body,
        # ``supplements`` is the running annex list, mutated in place by any
        # applied ``annex:*`` REPLACE/REPEAL (else identical to ``base``'s).
        supplements=list(supplements),
        metadata=metadata,
    )


# ---------------------------------------------------------------------------
# Typed apply-result carrier (AGENTS.md §1.8 — replay conservation contract).
#
# The classic ``apply_eu_ops`` returns only the mutated :class:`IRStatute` and
# shuttles skipped-op evidence through an ``adjudications_out`` out-parameter.
# The AGENTS.md §1.8 contract requires the apply path to return accepted AND
# rejected carriers (``FilterResult`` shape) so a downstream consumer cannot
# silently lose track of filtered ops. ``apply_eu_ops_conserved`` is the typed
# wrapper that mirrors ``apply_eu_ops``'s behaviour and surfaces both lanes
# via the contract-shape FilterResult[LegalOperation]. Production routing to
# the conserved wrapper is a separate per-frontend decision (AGENTS.md §1.8);
# this wrapper is added WITHOUT touching callers.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EUApplyResult:
    """Typed apply-result conservation carrier (AGENTS.md §1.8).

    Mirrors the FilterResult contract shape: every op in the input set is
    either in ``applied_ops`` (its binding landed in the output statute) or
    surfaces as a :class:`RejectedItem[LegalOperation]` witness in
    ``skipped_items`` with a ``reason`` / ``reason_code`` and ``blocking``
    disposition. The mutation footprint (the IRStatute returned by
    :func:`apply_eu_ops`) is the ``statute`` field.

    The ``filter_result`` field is the canonical ``FilterResult`` projection
    of the same accepted/rejected partition, so callers that already consume
    the shared core type can reuse it without unpacking ``applied_ops`` /
    ``skipped_items`` separately.

    Note: this is distinct from :class:`EUReplayResult`, which carries the
    full replay pipeline outputs (baseline, timelines, temporal_events).
    ``EUApplyResult`` is the per-apply-fold receipt only.

    Post-apply adjudications (``eu_replay_tree_invariant_violation`` and
    ``text_duplication_warning``) are emitted by the bare variant AFTER an op
    was applied — they record findings about the resulting body, not a skip
    of the op. They are intentionally NOT in
    :data:`_EU_SKIP_ADJUDICATION_KINDS`; only the genuine per-op skip kinds
    (``eu_replay_text_payload_missing`` / ``eu_replay_target_not_found`` /
    ``eu_replay_parent_not_found`` / ``eu_replay_insert_parent_scope_unresolved``
    / ``eu_replay_unsupported_action`` / ``eu_replay_unknown_action``) mark an
    op as rejected.

    The optional ``write_receipts`` field carries per-op landed-write receipts
    (AGENTS.md §2.3 + notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md §4) when
    the conserved wrapper is invoked with ``emit_receipts=True``. Default
    ``()`` so receipt-free callers (existing tests + the cheaper apply fold)
    pay no per-op snapshot overhead. Mirrors the SE precedent at
    ``sweden/grafter.py:3800`` (``SEApplyResult.write_receipts``) and the NO
    precedent at ``norway/grafter.py:4075`` (``NOApplyResult.write_receipts``).
    """

    statute: IRStatute
    filter_result: "FilterResult[LegalOperation]"
    conservation_report: "FilterConservationReport"
    bound_targets: Mapping[str, LegalAddress]
    write_receipts: tuple["WriteReceipt", ...] = ()

    def __post_init__(self) -> None:
        assert_filter_conservation_report_matches_result(
            self.filter_result, self.conservation_report
        )

    @property
    def applied_ops(self) -> tuple["LegalOperation", ...]:
        return self.filter_result.accepted_items

    @property
    def skipped_items(self) -> tuple["RejectedItem[LegalOperation]", ...]:
        return self.filter_result.rejected_items


# Per-op skip adjudication kinds emitted by :func:`apply_eu_ops`. Each is
# emitted ONLY at a per-op skip path that emits an adjudication and then
# ``continue``s (the op is NOT applied). Post-apply findings
# (``eu_replay_tree_invariant_violation``, ``text_duplication_warning``) are
# emitted AFTER an op was applied — they are observations about the resulting
# body, not skips — and are intentionally excluded from this set.
_EU_SKIP_ADJUDICATION_KINDS = frozenset(
    {
        EU_REPLAY_TEXT_PAYLOAD_MISSING,
        EU_REPLAY_TARGET_NOT_FOUND,
        EU_REPLAY_TARGET_PATH_AMBIGUOUS,
        EU_REPLAY_PARENT_NOT_FOUND,
        EU_REPLAY_INSERT_PARENT_SCOPE_UNRESOLVED,
        EU_REPLAY_UNSUPPORTED_ACTION,
        EU_REPLAY_UNKNOWN_ACTION,
        EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE,
    }
)


def apply_eu_ops_conserved(
    base: IRStatute,
    ops: list[LegalOperation] | tuple["LegalOperation", ...],
    *,
    adjudications_out: list[CompileAdjudication] | None = None,
    emit_receipts: bool = False,
) -> EUApplyResult:
    """Apply an EU op set with a typed conservation receipt (§1.8).

    Mirrors :func:`apply_eu_ops` exactly (same replay semantics, same
    ``adjudications_out`` side channel — when the caller passes one, both the
    conserved typed result AND the existing descriptive adjudications are
    populated). Returns a :class:`EUApplyResult` whose ``filter_result``
    partitions every input op into accepted (its replay applied) or rejected
    (its replay skipped, with a witness adjudication carrying the reason).
    The contract is monotone: every input op ends up either accepted or
    rejected, never silently dropped.

    The partition keys on ``op_id`` (the EU bare variant emits one
    ``CompileAdjudication`` per skipped op carrying that op's ``op_id``). An
    op is rejected iff its ``op_id`` appears in a per-op SKIP adjudication
    (``eu_replay_text_payload_missing`` / ``eu_replay_target_not_found`` /
    ``eu_replay_parent_not_found`` /
    ``eu_replay_insert_parent_scope_unresolved`` /
    ``eu_replay_unsupported_action`` / ``eu_replay_unknown_action``).
    Post-apply findings (``eu_replay_tree_invariant_violation``,
    ``text_duplication_warning``) record observations after an op WAS applied
    and must NOT mark their op as rejected. Empty or duplicate ``op_id``
    values would mis-partition the per-op lane and are rejected with a
    ``ValueError`` rather than silently dropping or mis-bucketing an op.

    When ``emit_receipts=True`` is passed, per-op landed-write receipts
    (AGENTS.md §2.3 + notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md §4) are
    also produced via :func:`eu_replay_write_receipts` and surfaced on
    :attr:`EUApplyResult.write_receipts`. Each receipt records the landed
    footprint (created/replaced/removed/renumbered paths) plus pre/post
    structural subtree hashes for the covering region. Production lanes
    that want the §4 mutation-boundary contract auditable downstream pass
    ``emit_receipts=True``; without this, a guard that exists but is
    unreachable from production is the §2.9 worst-case silent failure.
    Mirrors the SE precedent at ``sweden/grafter.py:3862`` and the NO
    precedent at ``norway/grafter.py:4142``.
    """
    ops_list = list(ops)
    # Conservation requires a robust op IDENTITY for the accepted/rejected
    # partition. The op_id string is NOT a safe identity key: it defaults to
    # "" (a SKIPPED op with an empty op_id would be filtered out of the
    # skipped set and silently land in the accepted lane — a §1.8
    # "never silently dropped" violation) and it is not guaranteed unique
    # (a duplicate/shared op_id mis-partitions both ops). Fail loud on either
    # degenerate case so the op_id-keyed partition below is provably bijective.
    op_ids = [op.op_id for op in ops_list]
    if any(not op_id for op_id in op_ids):
        empty_positions = [i for i, op_id in enumerate(op_ids) if not op_id]
        raise ValueError(
            "apply_eu_ops_conserved requires every op to carry a non-empty op_id "
            "(the conservation partition keys on op_id and an empty op_id would be "
            f"silently dropped from the skipped lane). Empty op_id at positions {empty_positions}."
        )
    if len(set(op_ids)) != len(op_ids):
        counts = Counter(op_ids)
        duplicates = sorted(op_id for op_id, n in counts.items() if n > 1)
        raise ValueError(
            "apply_eu_ops_conserved requires op_ids to be unique (the conservation "
            "partition keys on op_id and duplicate op_ids would mis-partition). "
            f"Duplicate op_ids: {duplicates}."
        )
    # Trust the bare-apply contract: ``apply_eu_ops`` appends each per-op
    # adjudication to ``adjudications_out`` in place. Routing the caller's
    # list directly through bare apply means a mid-apply raise (any §1.10
    # fail-loud path) preserves the witnesses emitted BEFORE the raise on the
    # caller's accumulator — the caller can then diagnose via the partial
    # adjudications (AGENTS.md §1.0 evidence is not silently destroyed).
    # When the caller did not pass an ``adjudications_out``, use a throwaway
    # local buffer so bare-apply's mutations stay scoped and the partition
    # below still has a source to read from. Mirrors the EE/NO/SE wrappers
    # (conserved-wrapper consistency fix).
    adjudications: list[CompileAdjudication] = (
        adjudications_out if adjudications_out is not None else []
    )
    bound_targets: dict[str, LegalAddress] = {}
    applied_statute = apply_eu_ops(
        base,
        ops_list,
        adjudications_out=adjudications,
        bound_targets_out=bound_targets,
    )
    # Partition: an op is REJECTED iff its op_id appears on a per-op SKIP
    # adjudication. Post-apply findings (eu_replay_tree_invariant_violation,
    # text_duplication_warning) record observations after an op WAS applied
    # and must NOT mark their op as rejected. See
    # ``_EU_SKIP_ADJUDICATION_KINDS`` above.
    skipped_op_ids = {
        a.op_id
        for a in adjudications
        if a.op_id and a.kind in _EU_SKIP_ADJUDICATION_KINDS
    }
    accepted: list[LegalOperation] = []
    rejected: list[RejectedItem[LegalOperation]] = []
    for op in ops_list:
        if op.op_id in skipped_op_ids:
            matching = [a for a in adjudications if a.op_id == op.op_id and a.kind in _EU_SKIP_ADJUDICATION_KINDS]
            reason = matching[0].message if matching else "EU replay op skipped without a typed reason."
            # θ strict default (§2.3): the synthesized reason_code for a skip with
            # no recognized reason is the table's default disposition code. This
            # arm is defensive (an op_id in ``skipped_op_ids`` always has a
            # matching skip adjudication), so it is byte-identical to the prior
            # ``eu_replay_skipped_unspecified`` literal.
            assert isinstance(EU_TOTALIZATION_TABLE.default, Reject)
            reason_code = matching[0].kind if matching else EU_TOTALIZATION_TABLE.default.code
            rejected.append(
                RejectedItem(
                    item=op,
                    reason=reason,
                    reason_code=reason_code,
                    blocking=False,
                )
            )
        else:
            accepted.append(op)
    # Propagation: bare apply already mutated ``adjudications_out`` in place
    # (the caller's list when one was provided) — no local-copy / clear /
    # extend round-trip needed. The previous local-copy-then-extend pattern
    # silently dropped bare-apply's partial adjudication witness when bare
    # apply raised mid-fold (the §1.0 evidence-loss failure); routing the
    # caller's list directly closes that hole.
    write_receipts: tuple[WriteReceipt, ...] = ()
    if emit_receipts:
        # Re-apply one op at a time to snapshot before/after body trees for
        # per-op WriteReceipt construction (§2.3 receipt contract). The final
        # statute from this per-op apply matches ``applied_statute`` for EU's
        # REPLACE/INSERT/REPEAL op families — they are order-preserving and
        # have no multi-op invariants that branch on metadata state. The
        # per-op fold is the same algorithm :func:`eu_replay_write_receipts`
        # runs; routing it through the conserved wrapper here makes the receipt
        # lane reachable from production (the §2.9 fix). Mirrors SE at
        # ``sweden/grafter.py:3974`` and NO at ``norway/grafter.py:4268``.
        #
        # RENUMBER ops are listed in the EU bare variant's unsupported-action
        # set (``eu_replay_unsupported_action``), so a RENUMBER op driven
        # through ``apply_eu_ops(emit_receipts=True)`` would be SKIPPED and
        # emit no receipt (the per-op fold observes ``adjudications``
        # non-empty and skips receipt construction — mirroring SE/NO's skip
        # contract). The ``eu_renumber_relabel`` migration-rule-id stamping
        # therefore fires only when the EU bare apply lands RENUMBER support
        # in the future; until then, the ``eu_renumber_relabel`` rule id is
        # forward-registered in ``spec_ledger_eu_catalog`` so the receipt
        # helper's RENUMBER branch is named-and-witnessed ahead of the
        # RENUMBER apply implementation (deferred per the EU frontend's
        # current scope).
        _, write_receipts = eu_replay_write_receipts(base, ops_list)
    filter_result = FilterResult(
        accepted_items=tuple(accepted),
        rejected_items=tuple(rejected),
    )
    return EUApplyResult(
        statute=applied_statute,
        filter_result=filter_result,
        conservation_report=assert_filter_result_conservation(ops_list, filter_result),
        bound_targets=MappingProxyType(bound_targets),
        write_receipts=write_receipts,
    )


# ---------------------------------------------------------------------------
# Per-op WriteReceipt emission (AGENTS.md §2.3 — receipt contract, second step).
#
# Mirrors the SE helper at ``sweden/grafter.py:4035``–``sweden/grafter.py:4253``
# and the NO helper at ``norway/grafter.py:4313``–``norway/grafter.py:4497``.
# An opt-in wrapper around ``apply_eu_ops`` that applies ops one at a time,
# snapshots the before/after body trees, and synthesizes a ``WriteReceipt`` per
# *applied* op (skipped ops emit no receipt — the conserved FilterResult's
# rejected_items lane carries the witness instead). The receipt carries the
# full §2.3 contract shape:
#   - op_id / helper / action / bound_target_path / landed_primary_path
#   - categorized mutation footprint (created/replaced/removed/renumbered)
#   - pre/post structural subtree hashes for the covering region
#   - migration_rule_ids=("eu_renumber_relabel",) for RENUMBER ops
#     (the §1.6 unstated-migration invariant's identity-migration owner —
#     mirrors SE's ``("se_renumber_relabel",)`` at sweden/grafter.py:4157
#     and NO's ``("no_section_renumber_relabel",)`` at norway/grafter.py:4448)
# ---------------------------------------------------------------------------


def _eu_legal_path_to_tree_path(addr: LegalAddress) -> TreePath:
    """Coerce a LegalAddress path into the core TreePath shape.

    ``LegalAddress.path`` is a tuple of ``(kind, label | None)`` pairs; the
    core ``TreePath`` shape requires ``str`` labels (empty string for the
    root or None labels). Mirrors ``sweden/grafter.py:4105`` and
    ``norway/grafter.py:4313``.
    """
    return tuple((str(kind), str(label or "")) for kind, label in addr.path)


def _eu_emit_one_op_receipt(
    before_body: IRNode,
    after_body: IRNode,
    op: LegalOperation,
) -> WriteReceipt | None:
    """Emit a :class:`WriteReceipt` for one op's apply, or ``None`` when skipped.

    Mirrors ``sweden/grafter.py::_se_emit_one_op_receipt`` (line 4116). The
    receipt synthesizes the typed §2.3 contract fields from the actual
    before/after IR tree diff (computed via core's identity-pruned diff) and
    the op's declared target. The mutation footprint is categorized by
    ``op.action.value`` — REPLACE/text-replace → ``replaced_paths``; INSERT →
    ``created_paths``; REPEAL → ``removed_paths``; RENUMBER → ``renumbered_paths``
    sourced from ``op.target.path`` and ``op.destination.path``.

    Pre/post hashes are taken at the landed primary path's covering region
    using :func:`structural_subtree_hash` (the canonical recipe from
    CERTIFIED_TREE_TRANSITION_TRACE_V0.md §2.2). For REPEAL the pre hash is
    the section-body subtree hash that existed before; the post hash is ``""``
    (the hash of an absent subtree).

    Per §4 of the apply-resolution/receipt contract
    (notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md), a divergence between
    ``bound_target_path`` (from) and ``landed_primary_path`` (to) MUST be
    explained by a named migration rule. The RENUMBER branch sets the bound
    to the source label and the landed to the destination label — they
    diverge by construction (a relabel IS the migration). The named rule
    ``eu_renumber_relabel`` (registered in spec_ledger_eu_catalog.py)
    explains that divergence so the receipt audits as ``qualified`` (not
    ``violation``) in ``build_observed_write_audit`` and
    ``WriteReceipt.divergence_explained`` returns True. Without it, the EU
    RENUMBER receipt is a §1.6 unstated-migration violation that strict mode
    must reject. Mirrors SE's exact shape at sweden/grafter.py:4155–4157
    (``se_renumber_relabel``) and NO at norway/grafter.py:4448
    (``no_section_renumber_relabel``).
    """
    changed = diff_ir_paths_identity_pruned(before_body, after_body)
    if not changed:
        # The op was filtered/skipped (the apply path emitted an adjudication).
        # No receipt — the conserved FilterResult's rejected_items lane will
        # carry the witness instead.
        return None

    action_value = legacy_text_action_value(op)
    leaf_kind = op.target.leaf_kind() or "unknown"
    helper = f"apply_eu_ops::{action_value}::{leaf_kind}"
    bound_target_path = _eu_legal_path_to_tree_path(op.target)

    # Landed primary path: for INSERT and REPEAL the diff's identity-pruned
    # output reports the body-level change (children list) rather than the
    # created/removed node itself — the diff algorithm returns an empty-path
    # tuple because the change happened at the parent's children list, not
    # inside any one surviving child. Use the op's declared bound target
    # path directly for these action families so the receipt points at the
    # legible section coordinate, and so the pre/post hash resolves against
    # the right subtree (the section that was inserted or removed, not the
    # body's whole children list). Mirrors sweden/grafter.py:4148–4174.
    if action_value in {"insert", "repeal"}:
        landed_primary_path: TreePath | None = bound_target_path or None
    elif action_value == "renumber":
        # RENUMBER removes the source section and re-inserts it under the
        # destination label — both are parent children-list changes, so the
        # identity-pruned diff reports the body-level change as a single
        # empty-path tuple ``((),)`` rather than any surviving coordinate.
        # Mirror the INSERT/REPEAL empty-diff handling: the section LANDED at
        # the destination, so point the receipt (and its pre/post hash) at the
        # destination path. Using ``changed[0]`` here would yield the empty
        # path ``()`` (a non-coordinate), which is falsy and would silently
        # blank the pre/post hashes — a malformed receipt.
        landed_destination_path = (
            _eu_legal_path_to_tree_path(op.destination) if op.destination is not None else None
        )
        landed_primary_path = landed_destination_path or None
    else:
        landed_primary_path = changed[0] if changed else None

    created_paths: TreePaths = ()
    replaced_paths: TreePaths = ()
    removed_paths: TreePaths = ()
    renumbered_paths: tuple[tuple[TreePath, TreePath], ...] = ()

    # Same reasoning as landed_primary_path above: INSERT/REPEAL categorize
    # via the declared bound_target_path (the targeted section is the one
    # that was created/removed), not the diff's body-level change pair.
    # Mirrors sweden/grafter.py:4176–4208.
    if action_value in {"replace", "text_replace"}:
        replaced_paths = changed
    elif action_value == "insert":
        created_paths = (bound_target_path,) if bound_target_path else ()
    elif action_value == "repeal":
        removed_paths = (bound_target_path,) if bound_target_path else ()
    elif action_value == "renumber":
        if op.destination is not None:
            destination_path = _eu_legal_path_to_tree_path(op.destination)
            # The RENUMBER footprint is (from_path, to_path). The from_path
            # comes from the op's declared target; the to_path from the
            # destination. Both cover the section node's identity relabel
            # (the from_path is removed; the to_path is created with the
            # source's subtree content).
            renumbered_paths = ((bound_target_path, destination_path),)
        # Do NOT fold ``changed`` into replaced_paths here. A RENUMBER is a
        # parent children-list change (source removed, destination inserted),
        # so the identity-pruned diff reports it as a single empty-path tuple
        # ``((),)`` rather than any surviving coordinate. Assigning
        # ``replaced_paths = changed`` would put the bogus empty path ``()``
        # into the receipt footprint (a non-coordinate). The meaningful
        # RENUMBER footprint is the typed (from, to) pair carried by
        # ``renumbered_paths`` above — mirroring how INSERT/REPEAL source
        # their footprint from the declared bound target, not the body-level
        # diff pair.

    # Per §4 of the apply-resolution/receipt contract, the bound→landed
    # divergence on a RENUMBER is the typed named migration for a section
    # relabel/renumber — ``eu_renumber_relabel`` is the rule id that owns
    # the divergence (mirrors SE's ``se_renumber_relabel`` at line 4157
    # and NO's ``no_section_renumber_relabel`` at norway/grafter.py:4448).
    # Without this stamp, the receipt audits as ``violation`` in
    # ``build_observed_write_audit`` and ``WriteReceipt.divergence_explained``
    # returns False (a §1.6 unstated-migration violation that strict mode
    # must reject). For non-RENUMBER actions, no migration rule applies —
    # bound==landed for REPLACE/INSERT/REPEAL, so divergence_explained is
    # True via the equality short-circuit without a named rule.
    migration_rule_ids: tuple[str, ...] = ()
    if action_value == "renumber" and op.destination is not None:
        migration_rule_ids = ("eu_renumber_relabel",)

    # pre/post hashes at the covering region of the landed primary path.
    # For REPEAL, the landed path's post node is absent -> post_hash is "".
    # EU sections are typically top-level children of body (mirroring the SE
    # apply shape rather than NO's chapter-nested sections), so a direct
    # ``tree_ops.resolve`` against the landed primary path suffices. If a
    # future EU corpus nests sections under chapters/containers, the
    # ``tree_ops.find`` recursive fallback from ``norway/grafter.py:4468``
    # can be added here at that point (deferred — no known EU corpus needs
    # it today; the test fixtures and synthesized baseline keep sections at
    # body level).
    pre_hashes: dict[str, str] = {}
    post_hashes: dict[str, str] = {}
    if landed_primary_path:
        key = receipt_address_string(landed_primary_path)
        before_node = tree_ops.resolve(before_body, list(landed_primary_path))
        after_node = tree_ops.resolve(after_body, list(landed_primary_path))
        pre_hashes[key] = structural_subtree_hash(before_node) if before_node is not None else ""
        post_hashes[key] = structural_subtree_hash(after_node) if after_node is not None else ""

    return WriteReceipt(
        op_id=op.op_id or "",
        helper=helper,
        action=action_value,
        bound_target_path=bound_target_path,
        landed_primary_path=landed_primary_path,
        created_paths=created_paths,
        replaced_paths=replaced_paths,
        removed_paths=removed_paths,
        renumbered_paths=renumbered_paths,
        migration_rule_ids=migration_rule_ids,
        pre_hashes=pre_hashes,
        post_hashes=post_hashes,
    )


def eu_replay_write_receipts(
    statute: IRStatute,
    ops: list[LegalOperation] | tuple[LegalOperation, ...],
) -> tuple[IRStatute, tuple[WriteReceipt, ...]]:
    """Apply ops one at a time and emit per-op :class:`WriteReceipt` records (§2.3).

    Mirrors ``sweden/grafter.py::se_replay_write_receipts`` (line 4256). For
    each op, applies it via :func:`apply_eu_ops` to a single-op list,
    snapshots the before/after body trees, and synthesizes a
    :class:`WriteReceipt` using core's identity-pruned diff +
    :func:`structural_subtree_hash`. Skipped ops (those that resulted in no
    tree change — the adjudication ledger recorded the skip) emit no receipt.

    The final statute matches the result of :func:`apply_eu_ops` applied to
    the full op list (the per-op apply is associative and order-preserving
    for EU's REPLACE/INSERT/REPEAL op families, assuming the replay fold
    does not branch on multi-op invariants — RENUMBER is currently in the
    EU bare variant's unsupported-action set so per-op receipts for that
    family do not fire from production today; the ``eu_renumber_relabel``
    rule id is forward-registered for the receipt helper's future use).

    Returns ``(final_statute, receipts_tuple)``. Consumers that want both the
    typed FilterResult conservation receipt (§1.8) AND per-op write receipts
    (§2.3) call this; callers that only need the apply fold itself keep using
    the cheaper :func:`apply_eu_ops_conserved` with ``emit_receipts=False``.
    """
    current = statute
    receipts: list[WriteReceipt] = []
    for op in ops:
        adjudications: list[CompileAdjudication] = []
        next_statute = apply_eu_ops(current, [op], adjudications_out=adjudications)
        if not adjudications:
            # Op applied — emit a receipt from the before/after body diff.
            receipt = _eu_emit_one_op_receipt(current.body, next_statute.body, op)
            if receipt is not None:
                receipts.append(receipt)
        # If adjudications is non-empty, op was skipped — no receipt.
        current = next_statute
    return current, tuple(receipts)


@dataclass
class EUReplayResult:
    """Result of an EU statute replay."""

    celex: str
    baseline: IRStatute
    replayed: IRStatute | None = None
    ops: list[LegalOperation] = field(default_factory=list)
    timelines: Timelines | None = None
    cutoff_date: str | None = None
    adjudications: list[CompileAdjudication] = field(default_factory=list)
    temporal_events: tuple[TemporalEvent, ...] = ()
    # Typed apply-result conservation receipt (AGENTS.md §1.8 + §2.9
    # guard-liveness). Populated when the production apply lane routes
    # through ``apply_eu_ops_conserved``: partitions every input op into
    # ``accepted_items`` (its binding landed in ``replayed``) or
    # ``rejected_items`` (its replay skipped, with a typed ``RejectedItem``
    # witness carrying ``reason`` / ``reason_code`` / ``blocking``). Without
    # this field the conserved wrapper exists but is unreachable from
    # production — the §2.9 worst-class silent failure (a guard that exists
    # but is unreachable from the production lane).
    apply_filter_result: FilterResult[LegalOperation] | None = None
    # Apply-fold raise signal (silent-failure review HIGH #2). Mirrors the
    # EE/NO production-caller contract: when ``apply_eu_ops_conserved`` raises
    # mid-fold, the partial witnesses emitted BEFORE the raise (pipeline
    # diagnostics + parser diagnostics + bare-apply's per-op skips) ARE
    # preserved on ``adjudications`` (the conserved wrapper routes
    # ``adjudications_out`` directly through bare apply), and a typed
    # ``eu_replay_apply_raise`` orchestration adjudication is appended per
    # §1.10 with the exception embedded as a ~400 char ``clause_text`` snippet
    # so a downstream consumer can diagnose the raise without re-running
    # extraction. ``error`` carries the same exception summary as a string for
    # parity with the EE/NO ``result.error = f"Failed to apply ops: {e}"``
    # pattern (mirrors ``EEPitResult.error`` / ``NOReplayResult.error``).
    error: str | None = None


def _eu_pipeline_diagnostic_from_cellar_row(celex: str, row: dict[str, Any]) -> EUPipelineDiagnostic:
    detail = row.get("detail", {})
    if not isinstance(detail, Mapping):
        detail = {}
    return EUPipelineDiagnostic(
        rule_id=str(row.get("rule_id") or "eu_cellar_manifestation_option_skipped"),
        family=str(row.get("family") or "source_pathology"),
        phase=str(row.get("phase") or "acquisition"),
        reason=str(row.get("reason") or "EU Cellar acquisition diagnostic"),
        celex=celex,
        exception_type=str(detail.get("reason_code") or row.get("kind") or "cellar_diagnostic"),
        blocking=bool(row.get("blocking", True)),
        strict_disposition=str(row.get("strict_disposition") or "block"),
        quirks_disposition=coerce_quirks_disposition(row.get("quirks_disposition") or QuirksDisposition.RECORD),
        detail={
            "cellar_source": str(row.get("source") or ""),
            "cellar_detail": dict(detail),
        },
    )


def _xhtml_amendment_text(data: bytes) -> str:
    text = re.sub(r"<[^>]+>", " ", data.decode("utf-8", errors="replace"))
    return text.replace("&lsquo;", "'").replace("&rsquo;", "'").replace("&nbsp;", " ")


class EUReplayPipeline:
    def __init__(self, cache_dir: Path = Path(".cache/eu_replay")):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        stanza_cache = self.cache_dir / "stanza_cache"
        self.parser = EUOpsParser(cache_dir=str(stanza_cache))
        self.diagnostics: list[EUPipelineDiagnostic] = []
        self.parser_diagnostics: list[tuple[str, EUOpsParserDiagnostic]] = []

    def discover_affecting_acts(self, celex: str) -> list[str]:
        """Query Cellar for acts that modify or amend the given CELEX."""
        notice = NoticeRequest(celex=celex, notice_format="xml", notice_type="tree", decode_language="eng")
        try:
            data, meta = _request_notice(notice)
            root = parse_corpus_xml(data)

            affecting_celexes = []
            for child in root.iter():
                tag = child.tag
                if any(
                    kw in tag
                    for kw in (
                        "MODIFIED_BY_WORK",
                        "AMENDED_BY_WORK",
                        "HAS_CORRIGENDUM_WORK",
                        "WORK_HAS_MODIFICATION",
                        "CORRECTED_BY",
                    )
                ):
                    uri_el = child.find(".//URI")
                    if uri_el is not None:
                        candidate_celex = None
                        ident = uri_el.find("IDENTIFIER")
                        if ident is not None and ident.text:
                            candidate_celex = ident.text
                        else:
                            value = uri_el.find("VALUE")
                            if value is not None and value.text and "/celex/" in value.text:
                                candidate_celex = value.text.split("/celex/")[-1].split("?")[0]

                        if candidate_celex:
                            if candidate_celex.startswith("0") or not candidate_celex[0].isdigit():
                                self.diagnostics.append(
                                    EUPipelineDiagnostic(
                                        rule_id="eu_affecting_candidate_celex_rejected",
                                        family="source_pathology",
                                        phase="acquisition",
                                        reason=(
                                            "EU Cellar affecting-act candidate was rejected because its CELEX "
                                            "identifier was not a usable affecting act ID."
                                        ),
                                        celex=celex,
                                        exception_type="invalid_candidate_celex",
                                        detail={
                                            "candidate_celex": candidate_celex,
                                            "relation_tag": tag,
                                            "reason_code": "invalid_candidate_celex",
                                        },
                                    )
                                )
                                continue
                            if candidate_celex == celex:
                                self.diagnostics.append(
                                    EUPipelineDiagnostic(
                                        rule_id="eu_affecting_candidate_celex_rejected",
                                        family="source_pathology",
                                        phase="acquisition",
                                        reason=(
                                            "EU Cellar affecting-act candidate was rejected because it points "
                                            "back to the affected act itself."
                                        ),
                                        celex=celex,
                                        exception_type="self_reference_candidate",
                                        detail={
                                            "candidate_celex": candidate_celex,
                                            "relation_tag": tag,
                                            "reason_code": "self_reference_candidate",
                                        },
                                    )
                                )
                                continue
                            affecting_celexes.append(candidate_celex)

            return sorted(list(set(affecting_celexes)))
        except Exception as e:
            self._record_diagnostic(
                rule_id="eu_affecting_discovery_failed",
                celex=celex,
                phase="acquisition",
                reason="EU Cellar affecting-act discovery failed; replay cannot distinguish this from no affecting acts without the diagnostic",
                exc=e,
            )
            print(f"Error discovering affecting acts for {celex}: {e}")
            return []

    def fetch_amendment_text(self, celex: str) -> str:
        """Read the legacy XHTML amendment prose."""
        source = self._fetch_source(celex, "amendment", "xhtml")
        return _xhtml_amendment_text(source.read_bytes()) if source is not None else ""

    def _fetch_source(
        self, celex: str, role: str, format_preference: str | tuple[str, ...] = ("fmx4", "xhtml"),
    ) -> Path | None:
        """Fetch one advertised English manifestation, preserving its markup."""
        try:
            notice_path = self.cache_dir / f"{celex.replace('/', '_')}_tree.xml"
            if not notice_path.exists():
                notice = NoticeRequest(
                    celex=celex, notice_format="xml", notice_type="tree", decode_language="eng"
                )
                data, _ = _request_notice(notice)
                notice_path.write_bytes(data)

            manifestation_diagnostics: list[dict[str, Any]] = []
            option = cellar.select_manifestation_option(
                notice_path,
                language="ENG",
                manifestation_type=format_preference,
                diagnostics_out=manifestation_diagnostics,
            )
            for diagnostic in manifestation_diagnostics:
                self.diagnostics.append(_eu_pipeline_diagnostic_from_cellar_row(celex, diagnostic))
            item_uri = option["items"][0]["uri"]["value"] if option["items"] else option["manifestation_uri"]["value"]
            if not item_uri:
                raise ValueError(f"No publication URI found for {celex}")

            fmt = option["manifestation_type"].lower()
            if "/cellar/" in item_uri and "." not in item_uri.split("/")[-1]:
                item_uri += f"?format={fmt}"

            accept = "application/xml,application/zip" if fmt == "fmx4" else "application/xhtml+xml,text/html"
            data, _ = cellar._request_url(item_uri, accept=accept)
            if not data.strip():
                self.diagnostics.append(
                    EUPipelineDiagnostic(
                        rule_id="eu_amendment_text_empty",
                        family="source_pathology",
                        phase="acquisition",
                        reason=f"The selected EU {role} manifestation is empty.",
                        celex=celex,
                        exception_type="not_applicable",
                    )
                )
                return None
            source_path = self.cache_dir / f"{celex.replace('/', '_')}_{role}.{fmt}"
            source_path.write_bytes(data)
            return source_path
        except Exception as e:
            self._record_diagnostic(
                rule_id="eu_amendment_text_fetch_failed",
                celex=celex,
                phase="acquisition",
                reason=f"Could not fetch the selected EU {role} manifestation: {e}",
                exc=e,
            )
            return None

    def _record_diagnostic(
        self,
        *,
        rule_id: str,
        celex: str,
        phase: str,
        reason: str,
        exc: Exception,
    ) -> None:
        self.diagnostics.append(
            EUPipelineDiagnostic(
                rule_id=rule_id,
                family="source_pathology",
                phase=phase,
                reason=reason,
                celex=celex,
                exception_type=type(exc).__name__,
            )
        )

    def _acquisition_failures(self) -> list[EUPipelineDiagnostic]:
        return [
            diagnostic
            for diagnostic in self.diagnostics
            if diagnostic.rule_id in EU_ACQUISITION_FAILURE_RULES
            or (diagnostic.phase == "extraction" and diagnostic.blocking)
        ]

    def _acquired_adjudications(self) -> list[CompileAdjudication]:
        rows = [
            _eu_adjudication_from_pipeline_diagnostic(diagnostic)
            for diagnostic in self.diagnostics
        ]
        rows.extend(
            _eu_adjudication_from_parser_diagnostic(act_celex, diagnostic)
            for act_celex, diagnostic in self.parser_diagnostics
        )
        return rows

    def _blocked_acquisition_result(
        self,
        *,
        celex: str,
        baseline: IRStatute,
        ops: list[LegalOperation],
        cutoff_date: str | None,
        temporal_events: tuple[TemporalEvent, ...],
        adjudications: list[CompileAdjudication],
    ) -> EUReplayResult:
        rule_ids = ", ".join(diagnostic.rule_id for diagnostic in self._acquisition_failures())
        return EUReplayResult(
            celex=celex,
            baseline=baseline,
            replayed=None,
            ops=ops,
            timelines=None,
            cutoff_date=cutoff_date,
            temporal_events=temporal_events,
            adjudications=adjudications,
            apply_filter_result=None,
            error=f"EU replay acquisition failed: {rule_ids}",
        )

    def _compile_formex(self, data: bytes, act_celex: str, base_celex: str) -> list[LegalOperation]:
        if cellar.looks_like_zip(data):
            extracted = cellar.extract_primary_formex_from_zip(data, archive_hint=act_celex)
            if extracted is None or not extracted.primary_xml:
                raise BadZipFile("The Formex ZIP has no enacted ACT member.")
            if sum(member.role == cellar.FormexMemberRole.ACT for member in extracted.occurrences) != 1:
                raise BadZipFile("The Formex ZIP contains multiple ACT members.")
            data = extracted.primary_xml
        lowering = lower_amending_act(data, act_celex, base_celex=base_celex)
        for diagnostic in lowering.diagnostics:
            benign = diagnostic.family in {"non_amending_provision", "foreign_target"}
            self.diagnostics.append(
                EUPipelineDiagnostic(
                    rule_id=diagnostic.rule_id,
                    family=diagnostic.family,
                    phase="extraction",
                    reason=diagnostic.reason,
                    celex=act_celex,
                    exception_type="not_applicable",
                    blocking=not benign,
                    strict_disposition="record" if benign else "block",
                    detail={"source_excerpt": diagnostic.source_excerpt[:400]}
                    | ({"target": str(diagnostic.target)} if diagnostic.target is not None else {}),
                )
            )
        return lowering.ops

    def compile_ops_for_statute(self, celex: str) -> list[LegalOperation]:
        """Compile Formex enacting terms or the advertised legacy XHTML prose."""
        affecting_acts = self.discover_affecting_acts(celex)
        self.parser_diagnostics = []
        all_ops: list[LegalOperation] = []
        for act_celex in affecting_acts:
            source = self._fetch_source(act_celex, "amendment")
            if source is None:
                continue
            try:
                data = source.read_bytes()
                if source.suffix == ".fmx4":
                    ops = self._compile_formex(data, act_celex, celex)
                    excerpt = data[:400].decode("utf-8", errors="replace")
                else:
                    prose = _xhtml_amendment_text(data)
                    ops = [
                        replace(
                            op,
                            op_id=f"{act_celex}-{op.op_id}",
                            source=OperationSource(statute_id=act_celex),
                        )
                        for op in self.parser.extract_ops(prose)
                    ]
                    self.parser_diagnostics.extend(
                        (act_celex, diagnostic) for diagnostic in self.parser.diagnostics
                    )
                    excerpt = " ".join(prose.split())[:400]
            except (ArchiveMemberTooLarge, BadZipFile, OSError) as exc:
                self._record_diagnostic(
                    rule_id="eu_amendment_text_fetch_failed",
                    celex=act_celex,
                    phase="acquisition",
                    reason=f"Could not read the selected EU amendment manifestation: {exc}",
                    exc=exc,
                )
                continue
            if ops:
                all_ops.extend(ops)
            else:
                self.diagnostics.append(
                    EUPipelineDiagnostic(
                        rule_id="eu_replay_empty_operative_extraction",
                        family="extraction_gap",
                        phase="extraction",
                        reason="The selected EU affecting act yielded no operative operations.",
                        celex=act_celex,
                        exception_type="not_applicable",
                        detail={"source_excerpt": excerpt},
                    )
                )
        return all_ops

    def replay_statute(
        self,
        celex: str,
        cutoff_date: str | None = None,
        temporal_events: tuple[TemporalEvent, ...] = (),
        checked_transition_history_input: (
            TimelineCheckedTransitionHistoryInputAccount | None
        ) = None,
    ) -> EUReplayResult:
        """Graft the enacted source, compile affecting acts and materialize timelines."""
        self.diagnostics = []
        self.parser_diagnostics = []
        stem = celex.replace("/", "_")
        baseline_path = next(
            (path for fmt in ("fmx4", "xhtml")
             if (path := self.cache_dir / f"{stem}_baseline.{fmt}").exists()),
            None,
        )
        if baseline_path is None:
            baseline_path = self._fetch_source(celex, "baseline")

        baseline = IRStatute(statute_id=celex, title="", body=IRNode(kind=IRNodeKind.BODY))
        if baseline_path is not None:
            try:
                baseline = parse_eu_regulation_ir(baseline_path, celex=celex)
            except (ArchiveMemberTooLarge, BadZipFile, OSError, ParseError, ValueError) as exc:
                self._record_diagnostic(
                    rule_id="eu_amendment_text_fetch_failed",
                    celex=celex,
                    phase="acquisition",
                    reason=f"Could not graft the selected EU baseline: {exc}",
                    exc=exc,
                )
        if self._acquisition_failures():
            return self._blocked_acquisition_result(
                celex=celex,
                baseline=baseline,
                ops=[],
                cutoff_date=cutoff_date,
                temporal_events=temporal_events,
                adjudications=self._acquired_adjudications(),
            )

        compiled_ops = self.compile_ops_for_statute(celex)
        adjudications = self._acquired_adjudications()
        if self._acquisition_failures():
            return self._blocked_acquisition_result(
                celex=celex,
                baseline=baseline,
                ops=compiled_ops,
                cutoff_date=cutoff_date,
                temporal_events=temporal_events,
                adjudications=adjudications,
            )
        ordered = order_eu_ops(compiled_ops)
        ops = list(ordered.ops)
        adjudications.extend(ordered.findings)
        residual_only = _eu_replay_programme_is_regex_residual_only(compiled_ops)

        # Apply ops to produce replayed statute.
        # Route production through the conserved wrapper (AGENTS.md §1.8 +
        # §2.9 guard-liveness). The bare ``apply_eu_ops`` returned only the
        # IRStatute and shuttled skip-evidence through ``adjudications_out``
        # side-effect; the conserved wrapper returns a typed ``EUApplyResult``
        # whose ``filter_result`` partitions ops into accepted /
        # RejectedItem witnesses (the §1.8 "no unsupported lane disappears"
        # contract). Without routing production here, the conserved wrapper
        # would be exercised only by tests — a §2.9 worst-class silent
        # failure (a guard that exists but is unreachable from production).
        # ``adjudications`` (the local list pre-populated with pipeline +
        # parser diagnostics above) IS routed directly through bare apply by
        # the conserved wrapper; on a mid-apply raise, bare-apply's partial
        # witnesses emitted BEFORE the raise persist on this accumulator —
        # the §1.0 evidence-not-silently-destroyed contract. Mirrors the
        # NO/EE production caller pattern (silent-failure review HIGH #2 —
        # iter2 W2 closed the conserved-wrapper propagate-on-raise; this wrap
        # surfaces the partial list on the production result instead of
        # letting the raw exception discard it).
        try:
            apply_result = apply_eu_ops_conserved(
                baseline,
                ops,
                adjudications_out=adjudications,
            )
            replayed = apply_result.statute
            apply_filter_result = compose_filter_results(
                compiled_ops,
                ordered.dispositions,
                apply_result.filter_result,
            )
            # Timeline compilation may consume only operations that survived
            # BOTH ordering admission and the apply fold. Reusing the pre-apply
            # list here would silently re-authorize a rejected op downstream.
            ops = list(apply_filter_result.accepted_items)
        except Exception as e:
            # ``adjudications`` already carries pipeline + parser diagnostics
            # AND bare-apply's partial witnesses (appended in place before
            # the raise; the conserved wrapper routes ``adjudications_out``
            # directly through bare apply so partials persist — iter2 W2).
            # Emit a typed ``eu_replay_apply_raise`` orchestration adjudication
            # per §1.10 (embedding the exception truncated to a ~400 char
            # ``clause_text`` snippet via ``diagnostic_detail``) so a
            # downstream consumer can diagnose the apply raise without
            # re-running extraction. Return a typed ``EUReplayResult``
            # mirroring the EE/NO on-raise shape: ``replayed``/``timelines``
            # stay ``None`` (apply did not produce a tree), ``error`` carries
            # the exception summary (the blocking gate — the EE/NO convention
            # for apply-fold failure), and ``adjudications`` carries the
            # preserved partial ledger. The adjudication is non-blocking — it
            # is a WITNESS, not the gate; ``error`` IS the gate.
            adjudications.append(
                CompileAdjudication(
                    kind="eu_replay_apply_raise",
                    message=f"EU replay apply raised {type(e).__name__}: {e}",
                    source_statute=celex,
                    blocking=False,
                    phase="replay",
                    detail=diagnostic_detail(
                        rule_id="eu_replay_apply_raise",
                        phase="replay",
                        blocking=False,
                        family="orchestration_failure",
                        reason=(
                            "apply_eu_ops_conserved raised mid-fold; partial "
                            "witnesses preserved on adjudications"
                        ),
                        exception_type=type(e).__name__,
                        exception=str(e),
                        # iter4 W1 M2 (silent-failure review M2): ``clause_text``
                        # currently carries the apply-raise exception string
                        # (``str(e)[:400]``), NOT the §1.10 source-text snippet.
                        # The per-op source_clause_extract extraction is deferred
                        # per task #50 — at the apply_raise catch site bare-apply
                        # has raised mid-fold without exposing the failing op's
                        # source span, so the only immediately-available diagnostic
                        # snippet IS the exception string. Once task #50 lands
                        # the per-op source_anchor sink through bare-apply's raise
                        # path, this will carry source text per §1.10 embed-snippet
                        # contract (mirrors the NO precedent at
                        # norway/replay.py no_replay_apply_raise and the EE
                        # precedent at estonia/replay.py ee_replay_apply_raise).
                        clause_text=str(e)[:400],
                    ),
                )
            )
            return EUReplayResult(
                celex=celex,
                baseline=baseline,
                replayed=None,
                ops=ops,
                timelines=None,
                adjudications=adjudications,
                cutoff_date=cutoff_date,
                temporal_events=temporal_events,
                apply_filter_result=None,
                error=f"Failed to apply ops: {e}",
            )
        if residual_only:
            # Apply already refused each residual before any tree write.
            # The unamended baseline is not a successful amendment.
            return EUReplayResult(
                celex=celex,
                baseline=baseline,
                replayed=None,
                ops=list(compiled_ops),
                timelines=None,
                adjudications=adjudications,
                cutoff_date=cutoff_date,
                temporal_events=temporal_events,
                apply_filter_result=apply_filter_result,
                error=(
                    "EU replay residual-only: "
                    f"{EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE}"
                ),
            )
        replay_text_duplication_findings = build_text_duplication_findings(
            replayed.body,
            phase="replay_fold",
            source_statute=celex,
        )
        adjudications.extend(_eu_adjudication_from_finding(finding) for finding in replay_text_duplication_findings)

        # Compile timelines and materialize PIT
        compiled_timelines = _compile_eu_timelines(
            baseline,
            [replace(op, target=apply_result.bound_targets[op.op_id]) for op in ops],
            temporal_events=temporal_events,
            checked_transition_history_input=checked_transition_history_input,
        )
        undated = [issue for issue in compiled_timelines.issues if issue.kind == "missing_operation_date"]
        adjudications.extend(
            CompileAdjudication(
                kind=issue.kind,
                message=f"No application date is established for the amendment to {issue.address}.",
                source_statute=issue.source_statute,
                phase="timeline",
                blocking=True,
            )
            for issue in undated
        )
        if cutoff_date is not None and undated:
            return EUReplayResult(
                celex=celex,
                baseline=baseline,
                ops=ops,
                cutoff_date=cutoff_date,
                adjudications=adjudications,
                temporal_events=temporal_events,
                apply_filter_result=apply_filter_result,
                error="EU replay cannot answer a dated query without the amending operations' application dates.",
            )
        timelines_value = compiled_timelines.timelines
        absence_admission_context = compiled_timelines.absence_admission_context
        timelines = (
            dict(timelines_value)
            if isinstance(timelines_value, dict)
            else cast(Timelines, timelines_value)
        )
        as_of = cutoff_date or "9999-12-31"
        influence = compiled_timelines.required_effect_influence_account
        if influence is None:
            if absence_admission_context is None:
                pit = materialize_pit(timelines, as_of=as_of, base=baseline)
            else:
                pit = materialize_pit(
                    timelines,
                    as_of=as_of,
                    base=baseline,
                    admission_context=absence_admission_context,
                )
        else:
            pit_result = materialize_pit_ex(
                timelines,
                as_of=as_of,
                base=baseline,
                admission_context=absence_admission_context,
                required_effect_influence_account=influence,
            )
            pit = require_materialized_statute(
                pit_result,
                consumer="eu.replay_statute",
                as_of=as_of,
                statute_id=baseline.statute_id,
            )

        # Use PIT body as the canonical replayed body (timeline-primary,
        # same pattern as Finnish pipeline)
        replayed = IRStatute(
            statute_id=pit.statute_id,
            title=pit.title,
            body=pit.body,
            supplements=pit.supplements,
            metadata=pit.metadata,
        )
        materialized_text_duplication_findings = build_text_duplication_findings(
            replayed.body,
            phase="materialized",
            source_statute=celex,
        )
        adjudications.extend(_eu_adjudication_from_finding(finding) for finding in materialized_text_duplication_findings)

        return EUReplayResult(
            celex=celex,
            baseline=baseline,
            replayed=replayed,
            ops=ops,
            timelines=timelines,
            adjudications=adjudications,
            cutoff_date=cutoff_date,
            temporal_events=temporal_events,
            apply_filter_result=apply_filter_result,
        )
