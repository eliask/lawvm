"""EU Replay Pipeline for orchestrating statute replay using Cellar metadata."""

# Diagnostic/migration apply lane: materializes for corpus work but does not
# make a reliance-grade legal-state mutation claim while phase-local admission
# remains in observe mode.
from lawvm.core.regex_safety import compile_classifier_regex
EU_APPLY_RELIANCE_NONCLAIM = "eu_apply.apply.nonclaim.not_reliance_grade_legal_state_mutation.v1"


import hashlib
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from tempfile import NamedTemporaryFile
from typing import Any, cast
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from lxml import etree

from lawvm.core.apply_seam import (
    IR_STATUTE_PATH_METRIC,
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
from lawvm.core.temporal import TemporalEvent, TemporalOperationSelector, TemporalScope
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
from lawvm.eu.eu_acquire import celex_locator
from lawvm.eu.eu_ordering import order_eu_ops
from lawvm.eu.fmx4_amendment_grammar import LoweringResult, WholeArticleEffectDate, lower_amending_act
from lawvm.eu.grafter import parse_eu_regulation_ir
from lawvm.eu.ops_parser import (
    EU_OPS_PARSER_REGEX_RESIDUAL,
    EUOpsParser,
    EUOpsParserDiagnostic,
)
from lawvm.eu_lex.celex import is_well_formed_celex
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
# ---------------------------------------------------------------------------
# Archive mode: enacted witnesses from a local EU Cellar archive
# ---------------------------------------------------------------------------
# The acquisition lane stores the enacted source witness for a CELEX under one
# locator per format (:func:`lawvm.eu.eu_acquire.celex_locator`):
# ``cellar://celex/{CELEX}/enacted/{language}/{format}``. Archive mode reads
# exactly those locators. It never asks Cellar's manifestation selector, so a
# date-slug consolidation cannot stand in for the enacted text, and it never
# falls back to the network.
EU_ARCHIVE_ENACTED_KEY = "enacted"
EU_ARCHIVE_LANGUAGE = "eng"
EU_ARCHIVE_LOCATOR_MISSING = "eu_archive_locator_missing"
EU_ARCHIVE_AMENDMENT_DATE_INVALID = "eu_archive_amendment_date_invalid"
EU_ARCHIVE_AMENDMENT_DATE_AMBIGUOUS = "eu_archive_amendment_date_ambiguous"
EU_ARCHIVE_OPERATION_COMMENCEMENT = "eu_archive_operation_commencement"
_EU_ARCHIVE_ARTICLE_LOCATION = compile_classifier_regex(
    r"\{AR\|http://publications\.europa\.eu/resource/authority/fd_370/AR\} (?P<label>[1-9][0-9]{0,5}[a-z]?)",
    classifier_id="eu.pipeline.EU_ARCHIVE_ARTICLE_LOCATION",
    enable_prefilter=False,
)

# FRBR tree-notice elements that carry an amending or correcting act. The act
# identity is the ``SAMEAS`` link typed ``celex`` inside that element; the
# relation's own Cellar UUID is a document handle, not an act identity.
_EU_ARCHIVE_AMENDMENT_RELATION_TAGS = (
    "RESOURCE_LEGAL_AMENDED_BY_RESOURCE_LEGAL",
    "RESOURCE_LEGAL_CORRECTED_BY",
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
    state = base
    applied = 0
    skipped = 0
    _eu_op_applied = False
    bound_target: LegalAddress | None = None
    seen_invariant_violations: set[str] = set()
    seen_duplication_warnings: set[tuple[tuple[str, object], ...]] = set()
    replay_tree_invariant_families = CORE_REPLAY_DELTA_MINIMAL_FAMILIES

    def _duplication_warning_key(warning: dict[str, object]) -> tuple[tuple[str, object], ...]:
        return tuple(sorted(warning.items()))

    def _record_invariant_violations(op: LegalOperation, target: LegalAddress) -> None:
        for violation in tree_ops.iter_tree_invariant_violations(state.body, families=replay_tree_invariant_families):
            if violation.message in seen_invariant_violations:
                continue
            violation_detail = violation.to_dict()
            _append_eu_replay_adjudication(
                adjudications_out,
                kind="eu_replay_tree_invariant_violation",
                message="EU replay violated order/duplication tree invariant after applying an op.",
                op=op,
                detail={
                    "action": legacy_text_action_value(op),
                    "target": str(target),
                    "violation": violation.message,
                    "invariant_kind": violation_detail["kind"],
                    "invariant_path": violation_detail["path"],
                    "invariant": violation_detail,
                },
            )
            seen_invariant_violations.add(violation.message)

    def _record_new_duplication_warnings(
        before_body: IRNode,
        op: LegalOperation,
        target: LegalAddress,
    ) -> None:
        if adjudications_out is None:
            return
        before_warnings = {
            _duplication_warning_key(warning) for warning in tree_ops.find_text_duplication_warnings(before_body)
        }
        for warning in tree_ops.find_text_duplication_warnings(state.body):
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
                        action=legacy_text_action_value(op),
                        target=str(target),
                        detail=warning,
                    ),
                )
            )
            seen_duplication_warnings.add(warning_key)

    def _supplements_tree(statute: IRStatute) -> IRNode:
        return tree_ops.with_children(statute.body, statute.supplements)

    def _bind_target(op: LegalOperation, target: LegalAddress) -> LegalAddress | None:
        body = state.body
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
            return None

        # Formex annexes normally live in supplements. Preserve the existing
        # body-first binding for baselines that place annexes inline.
        annex_rooted = target.root_kind() == "supplements"

        def _bound_address(path: TreePath, lane: str) -> LegalAddress:
            return LegalAddress(
                path=path, special=target.special, root="supplements" if lane == "supplements" else None,
            )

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
                _eu_full_target_matches(_supplements_tree(state), path_steps)
            )
            return "supplements", found_path, status

        def _reject_unbound_target(
            verb: str,
            structural: StructuralAction,
            match_status: str,
        ) -> None:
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
                if not isinstance(disposition, Reject):
                    raise AssertionError("invariant violated: isinstance(disposition, Reject)")
                _append_eu_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message=f"EU replay skipped {verb}: target not found.",
                    op=op,
                    detail={"action": verb, "target": str(target)},
                )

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
                if not isinstance(disposition, Reject):
                    raise AssertionError("invariant violated: isinstance(disposition, Reject)")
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
                return None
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
                if not isinstance(disposition, Reject):
                    raise AssertionError("invariant violated: isinstance(disposition, Reject)")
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
                return None
            # Full address only. Annex-rooted targets try body, then supplements.
            # Ambiguous or partial paths are rejected, not a first leaf hit.
            lane, found, status = _locate_full_target()
            if found is None:
                _reject_unbound_target("replace", StructuralAction.REPLACE, status)
                return None
            return _bound_address(found, lane)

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
                if not isinstance(disposition, Reject):
                    raise AssertionError("invariant violated: isinstance(disposition, Reject)")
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
                return None
            lane, found, status = _locate_full_target()
            if found is None:
                _reject_unbound_target("repeal", StructuralAction.REPEAL, status)
                return None
            return _bound_address(found, lane)

        elif action == StructuralAction.INSERT.value:
            if op.payload is None:
                # θ: (INSERT, payload_missing) — table-sourced Reject (§2.3).
                disposition = EU_TOTALIZATION_TABLE.lookup(
                    StructuralAction.INSERT, FailureClass.PAYLOAD_MISSING
                )
                if not isinstance(disposition, Reject):
                    raise AssertionError("invariant violated: isinstance(disposition, Reject)")
                _append_eu_replay_adjudication(
                    adjudications_out,
                    kind=disposition.code,
                    message="EU replay skipped insert: payload missing.",
                    op=op,
                    detail={"action": "insert", "target": str(target)},
                )
                return None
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
                        parent_path, _supplements_tree(state)
                    )
                    if resolved_parent_path is not None:
                        parent_lane = "supplements"
                if resolved_parent_path is None:
                    parent_candidate_container = (
                        _supplements_tree(state) if annex_rooted else body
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
                        if not isinstance(disposition, Reject):
                            raise AssertionError("invariant violated: isinstance(disposition, Reject)")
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
                        return None
                    # θ: (INSERT, parent_unresolved) — table-sourced Reject (§2.3).
                    disposition = EU_TOTALIZATION_TABLE.lookup(
                        StructuralAction.INSERT, FailureClass.PARENT_UNRESOLVED
                    )
                    if not isinstance(disposition, Reject):
                        raise AssertionError("invariant violated: isinstance(disposition, Reject)")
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
                    return None
            else:
                resolved_parent_path = ()  # insert at body level
                parent_lane = "supplements" if annex_rooted else "body"
            return _bound_address(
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
            if not isinstance(disposition, Reject):
                raise AssertionError("invariant violated: isinstance(disposition, Reject)")
            _append_eu_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EU replay skipped unsupported action.",
                op=op,
                detail=skip_detail,
            )
            return None

        elif action == "unknown":
            # θ: (META, unknown_action) — an unrecognized action; table-sourced
            # Reject (§2.3).
            disposition = EU_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.UNKNOWN_ACTION
            )
            if not isinstance(disposition, Reject):
                raise AssertionError("invariant violated: isinstance(disposition, Reject)")
            _append_eu_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EU replay skipped unknown action.",
                op=op,
                detail={"target": str(target)},
            )
            return None

        else:
            # θ: (META, unknown_action) — an unrecognized action; table-sourced
            # Reject (§2.3).
            disposition = EU_TOTALIZATION_TABLE.lookup(
                StructuralAction.META, FailureClass.UNKNOWN_ACTION
            )
            if not isinstance(disposition, Reject):
                raise AssertionError("invariant violated: isinstance(disposition, Reject)")
            _append_eu_replay_adjudication(
                adjudications_out,
                kind=disposition.code,
                message="EU replay skipped unknown action.",
                op=op,
                detail={"action": str(action), "target": str(target)},
            )
            return None

    def _eu_materialize_one(before: IRStatute, op: LegalOperation) -> MaterializeResult[IRStatute]:
        nonlocal _eu_op_applied
        if bound_target is None:
            return MaterializeResult(new_state=before, applied=False)

        in_supplements = op.target.root_kind() == "supplements"
        tree = _supplements_tree(before) if in_supplements else before.body
        if op.action == StructuralAction.REPEAL:
            updated = tree_ops.remove_at_required(tree, op.target.path)
        elif op.payload is None:
            raise EUApplyInvariantError(f"Bound EU operation {op.op_id!r} has no payload")
        elif op.action == StructuralAction.REPLACE:
            updated = tree_ops.replace_at_required(tree, op.target.path, op.payload)
        elif op.action == StructuralAction.INSERT:
            updated = tree_ops.insert_sorted_required(tree, op.target.path[:-1], op.payload)
        else:
            raise EUApplyInvariantError(f"Bound EU operation {op.op_id!r} has unsupported action {op.action}")

        _eu_op_applied = True
        candidate = (
            replace(before, supplements=updated.children)
            if in_supplements
            else replace(before, body=updated)
        )
        return MaterializeResult(new_state=candidate)

    # The seam observes the full statute. Keep its findings in the observe lane.
    eu_apply_profile = ApplyProfile(
        jurisdiction="eu",
        materializer=_eu_materialize_one,
        region_metric=IR_STATUTE_PATH_METRIC,
        boundary_mode="off",
        emit_receipts=False,
        emit_coverage=False,
        authorization_resolver=_eu_execution_authorization,
        phase_local_admission_validator=default_phase_local_admission,
        phase_local_admission_mode="observe",
    )
    for op in ops:
        _eu_op_applied = False
        target = _map_address(op.target)
        bound_target = _bind_target(op, target)
        bound_op = replace(op, target=bound_target) if bound_target is not None else op
        pre_op_body = state.body
        applied_result = apply_op(
            state,
            bound_op,
            provenance=op.source,
            profile=eu_apply_profile,
            source_statute=op.source.statute_id if op.source is not None else "",
        )
        state = applied_result.new_state
        # Preserve an idempotent, bound amendment for compilation across dates.
        if applied_result.applied or (
            _eu_op_applied and not applied_result.invariant_account.invariant_rejection_codes
        ):
            if bound_target is None:
                raise EUApplyInvariantError(f"Applied EU operation {op.op_id!r} has no bound target")
            if bound_targets_out is not None:
                bound_targets_out[op.op_id] = bound_target
            applied += 1
        else:
            skipped += 1
            if bound_target is not None and adjudications_out is not None:
                adjudications_out.extend(
                    CompileAdjudication(
                        kind=str(finding.kind),
                        message=str(finding.detail.get("message") or applied_result.outcome.subtype),
                        source_statute=str(finding.source_statute or ""),
                        blocking=finding.blocking,
                        phase="apply",
                        op_id=op.op_id,
                        detail=finding.detail,
                    )
                    for finding in applied_result.findings
                )

        if applied_result.applied and state.body is not pre_op_body:
            _record_invariant_violations(op, target)
            _record_new_duplication_warnings(pre_op_body, op, target)

    metadata = dict(state.metadata)
    metadata["eu_replay_applied_op_count"] = applied
    metadata["eu_replay_skipped_op_count"] = skipped
    return replace(state, metadata=metadata)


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

    The accepted partition is determined by the apply fold's exported bindings.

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
    conservation_report: FilterConservationReport
    bound_targets: Mapping[str, LegalAddress]
    write_receipts: tuple[WriteReceipt, ...] = ()

    def __post_init__(self) -> None:
        assert_filter_conservation_report_matches_result(
            self.filter_result, self.conservation_report
        )

    @property
    def applied_ops(self) -> tuple[LegalOperation, ...]:
        return self.filter_result.accepted_items

    @property
    def skipped_items(self) -> tuple["RejectedItem[LegalOperation]", ...]:
        return self.filter_result.rejected_items


def apply_eu_ops_conserved(
    base: IRStatute,
    ops: list[LegalOperation] | tuple[LegalOperation, ...],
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
    adjudication_start = len(adjudications)
    bound_targets: dict[str, LegalAddress] = {}
    applied_statute = apply_eu_ops(
        base,
        ops_list,
        adjudications_out=adjudications,
        bound_targets_out=bound_targets,
    )
    # Use the bindings admitted for this fold. Adjudications supply the reason
    # for a withheld operation and can include findings on admitted operations.
    apply_adjudications: dict[str, CompileAdjudication] = {}
    for adjudication in adjudications[adjudication_start:]:
        apply_adjudications.setdefault(adjudication.op_id, adjudication)
    accepted: list[LegalOperation] = []
    rejected: list[RejectedItem[LegalOperation]] = []
    for op in ops_list:
        if op.op_id not in bound_targets:
            matching = apply_adjudications.get(op.op_id)
            if matching is None:
                raise EUApplyInvariantError(f"Withheld EU operation {op.op_id!r} has no adjudication")
            rejected.append(
                RejectedItem(
                    item=op,
                    reason=matching.message,
                    reason_code=matching.kind,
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


@dataclass(frozen=True, slots=True)
class EUArchiveSourceSelection:
    """One enacted source witness this pipeline selected from the archive."""

    celex: str
    role: str
    """Baseline, discovery notice, or amendment witness."""
    locator: str
    byte_count: int
    sha256: str


@dataclass(frozen=True, slots=True)
class _EUArchiveSource:
    selection: EUArchiveSourceSelection
    data: bytes


class _EUArchiveRelationKind(StrEnum):
    AMENDED_BY = "RESOURCE_LEGAL_AMENDED_BY_RESOURCE_LEGAL"
    CORRECTED_BY = "RESOURCE_LEGAL_CORRECTED_BY"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class EUArchiveAmendmentRelation:
    """One archived notice row, before the date reduction used for ordering."""

    celex: str
    kind: _EUArchiveRelationKind
    notice: EUArchiveSourceSelection
    location: LegalAddress | None
    raw_locations: tuple[str, ...]
    start_of_validity: date | None
    raw_dates: tuple[str, ...]
    roles: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _EUArchiveAmendmentDates:
    source: EUArchiveSourceSelection
    dates: Mapping[str, WholeArticleEffectDate]


@dataclass(slots=True)
class _EUArchiveCommencementInput:
    """Witnesses from this replay only, not from the materialization cache."""

    baseline: EUArchiveSourceSelection
    relations: list[EUArchiveAmendmentRelation] = field(default_factory=list)
    amendments: dict[str, _EUArchiveAmendmentDates] = field(default_factory=dict)


def _archive_celex_links(element: etree._Element) -> tuple[str, ...]:
    return tuple(
        (uri.findtext("IDENTIFIER") or "").strip()
        for uri in element.findall("./SAMEAS/URI")
        if (uri.findtext("TYPE") or "").strip().casefold() == "celex"
    )


def _archive_annotation_values(annotations: list[etree._Element], name: str) -> tuple[str, ...]:
    return tuple(
        (element.text or "").strip() if len(element) == 0 else ""
        for annotation in annotations
        for element in annotation.findall(name)
    )


_EU_ARCHIVE_REPLACEMENT_ROLE = "{R|http://publications.europa.eu/resource/authority/fd_375/R}"


def _archive_commencement_events(
    witnesses: _EUArchiveCommencementInput,
    ops: list[LegalOperation],
    bound_targets: Mapping[str, LegalAddress],
    adjudications: list[CompileAdjudication],
) -> tuple[TemporalEvent, ...]:
    """Qualify archive dates against the exact operations admitted by apply."""
    celex = witnesses.baseline.celex
    relations_by_amender: dict[str, list[EUArchiveAmendmentRelation]] = {}
    for row in witnesses.relations:
        relations_by_amender.setdefault(row.celex, []).append(row)
    target_counts = Counter(
        (op.source.statute_id, bound_targets[op.op_id]) for op in ops if op.source is not None
    )
    events: list[TemporalEvent] = []
    for op in ops:
        amender = op.source.statute_id if op.source is not None else ""
        bound = bound_targets[op.op_id]
        rows = relations_by_amender.get(amender, [])
        relevant = [row for row in rows if row.location == bound or row.location is None]
        amendment = witnesses.amendments.get(amender)
        effect = amendment.dates.get(op.op_id) if amendment is not None else None
        dates = {row.start_of_validity for row in relevant}
        event_id = ""

        if (op.action is not StructuralAction.REPLACE or op.witness_rule_id != "EU_FMX4.WHOLE_ARTICLE_REPLACE"
                or op.target.ordinals or _map_address(op.target) != bound):
            code, reason = "unsupported_operation", "The operation is not an exactly bound whole-article replacement."
        elif target_counts[amender, bound] != 1:
            code, reason = "ambiguous_operation", "The notice cannot distinguish multiple operations on this article."
        elif not relevant or any(row.location != bound for row in relevant):
            code, reason = "modified_location_mismatch", "The notice does not unambiguously name the bound article."
        elif any(row.kind is not _EUArchiveRelationKind.AMENDED_BY or (
            row.roles and row.roles != (_EU_ARCHIVE_REPLACEMENT_ROLE,)
        ) for row in relevant):
            code, reason = "unsupported_relation", "The notice row does not describe an amendment by replacement."
        elif len(dates) != 1 or None in dates:
            code, reason = "unestablished_relation_date", "The matching notice rows do not establish one application date."
        elif effect is None:
            code, reason = "operative_date_missing", "The enacted replacement does not corroborate an operative effect date."
        elif dates != {effect.effective}:
            code, reason = "operative_date_conflict", "The enacted replacement and notice disagree on the application date."
        else:
            code, reason = "qualified", "The enacted replacement corroborates the application date in the matching notice row."
            event_id = f"{EU_ARCHIVE_OPERATION_COMMENCEMENT}:{op.op_id}"
            events.append(TemporalEvent(
                event_id=event_id,
                kind="commence",
                scope=TemporalScope(target_statute=celex, exact_addresses=(bound,)),
                effective=effect.effective.isoformat(),
                source=op.source,
                target_operation=TemporalOperationSelector(source_statute=amender, operation_id=op.op_id),
            ))

        adjudications.append(_eu_adjudication_from_pipeline_diagnostic(EUPipelineDiagnostic(
            rule_id=EU_ARCHIVE_OPERATION_COMMENCEMENT,
            family="archive_operation_date",
            phase="timeline",
            reason=f"{amender} amendment to {celex} {bound}: {reason}",
            celex=amender,
            exception_type=code,
            blocking=not event_id,
            strict_disposition="record" if event_id else "block",
            detail={
                "operation_id": op.op_id,
                "bound_target": str(bound),
                "event_id": event_id,
                "baseline_locator": witnesses.baseline.locator,
                "baseline_sha256": witnesses.baseline.sha256,
                "amendment_locator": amendment.source.locator if amendment is not None else "",
                "amendment_sha256": amendment.source.sha256 if amendment is not None else "",
                "notice_rows": [
                    {
                        "locator": row.notice.locator,
                        "sha256": row.notice.sha256,
                        "kind": row.kind.value,
                        "locations": row.raw_locations,
                        "dates": row.raw_dates,
                        "roles": row.roles,
                    }
                    for row in rows
                ],
                "operative_date": effect.effective.isoformat() if effect is not None else "",
                "source_excerpt": (
                    effect.clause if effect is not None else op.payload.text if op.payload is not None else ""
                )[:400],
            },
        )))
    return tuple(events)


class EUReplayPipeline:
    # Archive mode is off unless ``__init__`` binds an explicit archive path.
    # Keep the optional default readable on instances a unit stub builds
    # without ``__init__``.
    source_archive: Path | None = None

    def __init__(
        self,
        cache_dir: Path = Path(".cache/eu_replay"),
        *,
        source_archive: Path | None = None,
    ):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        stanza_cache = self.cache_dir / "stanza_cache"
        self.parser = EUOpsParser(cache_dir=str(stanza_cache))
        self.diagnostics: list[EUPipelineDiagnostic] = []
        self.parser_diagnostics: list[tuple[str, EUOpsParserDiagnostic]] = []
        # Explicit internal archive input, not a CLI flag or a schema. ``None``
        # keeps the Cellar acquisition seam; a path points it at a local EU
        # Cellar archive for offline acquisition.
        self.source_archive = source_archive
        # One record per enacted witness this pipeline selected, with the
        # locator and digest of the bytes it read.
        self.source_selections: list[EUArchiveSourceSelection] = []
        self._archive_handle: Any | None = None

    def close(self) -> None:
        """Close the archive this pipeline opened in archive mode."""
        handle, self._archive_handle = self._archive_handle, None
        if handle is not None:
            handle.close()

    def _archive(self) -> Any:
        if self.source_archive is None:
            raise RuntimeError("archive mode is not enabled on this EU replay pipeline")
        if self._archive_handle is None:
            from farchive import Farchive

            if not self.source_archive.is_file():
                raise FileNotFoundError(str(self.source_archive))
            self._archive_handle = Farchive(self.source_archive, readonly=True)
        return self._archive_handle

    def _read_archive_source(
        self, celex: str, fmt: str, *, role: str, required: bool = False
    ) -> _EUArchiveSource | None:
        """Read one enacted English witness for ``celex`` from the local archive.

        Exactly one locator is tried: the enacted manifestation the acquisition
        lane stores for this CELEX and format. A missing locator is a typed
        coverage gap naming that locator. No other format, date-slug
        consolidation, or network fetch substitutes for the enacted bytes.
        """
        locator = celex_locator(celex, EU_ARCHIVE_ENACTED_KEY, EU_ARCHIVE_LANGUAGE, fmt)
        data = self._archive().get(locator)
        if data is None:
            self.diagnostics.append(
                EUPipelineDiagnostic(
                    rule_id=EU_ARCHIVE_LOCATOR_MISSING,
                    family="source_pathology",
                    phase="acquisition",
                    reason=f"The local EU Cellar archive holds no enacted English {fmt} witness at {locator}.",
                    celex=celex,
                    exception_type="missing_archive_locator",
                    blocking=required,
                    strict_disposition="block" if required else "record",
                    detail={"locator": locator, "role": role, "format": fmt},
                )
            )
            return None
        selection = EUArchiveSourceSelection(
            celex=celex,
            role=role,
            locator=locator,
            byte_count=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
        if selection not in self.source_selections:
            self.source_selections.append(selection)
        return _EUArchiveSource(selection=selection, data=data)

    def _fetch_archive_source(
        self,
        celex: str,
        role: str,
        format_preference: str | tuple[str, ...],
    ) -> Path | None:
        """Materialize one enacted witness from the local archive.

        The caller's format preference selects the locator instead of being
        satisfied by whatever the archive happens to hold.
        """
        preferences = (format_preference,) if isinstance(format_preference, str) else format_preference
        fmt = "fmx4" if "fmx4" in preferences else preferences[0]
        source = self._read_archive_source(celex, fmt, role=role)
        if source is None:
            return None
        source_path = self.cache_dir / f"{celex.replace('/', '_')}_{role}.{fmt}"
        source_path.write_bytes(source.data)
        return source_path

    def discover_affecting_acts(self, celex: str) -> list[str]:
        """Query Cellar for acts that modify or amend the given CELEX."""
        if self.source_archive is not None:
            return self._discover_affecting_acts_from_archive(celex)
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
                                    self._affecting_candidate_rejection(
                                        celex=celex,
                                        relation_tag=tag,
                                        candidate_celex=candidate_celex,
                                        reason_code="invalid_candidate_celex",
                                    )
                                )
                                continue
                            if candidate_celex == celex:
                                self.diagnostics.append(
                                    self._affecting_candidate_rejection(
                                        celex=celex,
                                        relation_tag=tag,
                                        candidate_celex=candidate_celex,
                                        reason_code="self_reference_candidate",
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

    def _affecting_candidate_rejection(
        self,
        *,
        celex: str,
        relation_tag: str,
        candidate_celex: str,
        reason_code: str,
    ) -> EUPipelineDiagnostic:
        """Typed rejection witness for one affecting-act candidate."""
        reasons = {
            "invalid_candidate_celex": (
                "EU Cellar affecting-act candidate was rejected because its CELEX "
                "identifier was not a usable affecting act ID."
            ),
            "self_reference_candidate": (
                "EU Cellar affecting-act candidate was rejected because it points "
                "back to the affected act itself."
            ),
        }
        return EUPipelineDiagnostic(
            rule_id="eu_affecting_candidate_celex_rejected",
            family="source_pathology",
            phase="acquisition",
            reason=reasons[reason_code],
            celex=celex,
            exception_type=reason_code,
            detail={
                "candidate_celex": candidate_celex,
                "relation_tag": relation_tag,
                "reason_code": reason_code,
            },
        )

    def _discover_affecting_acts_from_archive(self, celex: str) -> list[str]:
        """Discover amending acts from the archived enacted FRBR tree notice."""
        return sorted({relation.celex for relation in self._archive_amendment_relations(celex)})

    def _archive_amendment_relations(
        self, celex: str, *, required: bool = False
    ) -> list[EUArchiveAmendmentRelation]:
        """Read amendment and correction rows without detaching their annotations."""
        source = self._read_archive_source(celex, "notice", role="discovery-notice", required=required)
        if source is None:
            return []
        try:
            root = parse_corpus_xml(source.data)
        except (etree.XMLSyntaxError, ValueError) as e:
            self._record_diagnostic(
                rule_id="eu_affecting_discovery_failed",
                celex=celex,
                phase="acquisition",
                reason="The archived EU tree notice is not parseable XML; affecting acts cannot be read from it",
                exc=e,
            )
            return []

        works = root.findall("./WORK")
        work = works[0] if len(works) == 1 else None
        if required and (work is None or _archive_celex_links(work) != (celex,)):
            self._record_diagnostic(
                rule_id="eu_affecting_discovery_failed",
                celex=celex,
                phase="acquisition",
                reason=f"The archived notice at {source.selection.locator} does not identify the enacted base.",
                exc=ValueError("unbound archive notice WORK"),
            )

        relations: list[EUArchiveAmendmentRelation] = []
        for child in root.iter():
            tag = str(child.tag)
            if not any(keyword in tag for keyword in _EU_ARCHIVE_AMENDMENT_RELATION_TAGS):
                continue
            identities = _archive_celex_links(child)
            if required and (
                child.getparent() is not work or len(identities) != 1
                or not is_well_formed_celex(identities[0]) or identities[0] == celex
            ):
                self._record_diagnostic(
                    rule_id="eu_affecting_discovery_failed",
                    celex=celex,
                    phase="acquisition",
                    reason=f"The {tag} row does not identify one affecting act of the enacted base.",
                    exc=ValueError("unbound archive notice relation"),
                )
            for candidate_celex in identities:
                if not is_well_formed_celex(candidate_celex):
                    self.diagnostics.append(
                        self._affecting_candidate_rejection(
                            celex=celex,
                            relation_tag=tag,
                            candidate_celex=candidate_celex,
                            reason_code="invalid_candidate_celex",
                        )
                    )
                    continue
                if candidate_celex == celex:
                    self.diagnostics.append(
                        self._affecting_candidate_rejection(
                            celex=celex,
                            relation_tag=tag,
                            candidate_celex=candidate_celex,
                            reason_code="self_reference_candidate",
                        )
                    )
                    continue
                annotations = child.findall("./ANNOTATION")
                locations = _archive_annotation_values(annotations, "REFERENCE_TO_MODIFIED_LOCATION")
                dates = _archive_annotation_values(annotations, "START_OF_VALIDITY")
                roles = _archive_annotation_values(annotations, "ROLE2")
                location = _EU_ARCHIVE_ARTICLE_LOCATION.fullmatch(locations[0]) if len(locations) == 1 else None
                local_tag = etree.QName(child).localname
                kind = (
                    _EUArchiveRelationKind(local_tag)
                    if local_tag in _EU_ARCHIVE_AMENDMENT_RELATION_TAGS
                    else _EUArchiveRelationKind.UNSUPPORTED
                )
                relations.append(
                    EUArchiveAmendmentRelation(
                        celex=candidate_celex,
                        kind=kind,
                        notice=source.selection,
                        location=LegalAddress(path=(("section", location["label"]),))
                        if location is not None and len(annotations) == 1 else None,
                        raw_locations=locations,
                        start_of_validity=self._archive_relation_start_of_validity(
                            dates, base_celex=celex, relation_celex=candidate_celex
                        ),
                        raw_dates=dates,
                        roles=roles,
                    )
                )

        return relations

    def _archive_relation_start_of_validity(
        self, values: tuple[str, ...], *, base_celex: str, relation_celex: str
    ) -> date | None:
        """Read a single asserted calendar date; record malformed or repeated values."""
        if not any(values):
            return None
        try:
            (raw,) = values
            parsed = date.fromisoformat(raw.replace("/", "-"))
            iso = parsed.isoformat()
            if raw not in (iso, iso.replace("-", "/")):
                raise ValueError("non-calendar START_OF_VALIDITY spelling")
            return parsed
        except ValueError:
            self.diagnostics.append(
                EUPipelineDiagnostic(
                    rule_id=EU_ARCHIVE_AMENDMENT_DATE_INVALID,
                    family="source_pathology",
                    phase="acquisition",
                    reason=(
                        f"The archived amendment relation for {relation_celex} attests "
                        f"invalid or multiple START_OF_VALIDITY values {values!r}; the "
                        "amending operation keeps no application date."
                    ),
                    celex=base_celex,
                    exception_type="invalid_relation_date",
                    blocking=False,
                    strict_disposition="record",
                    detail={"relation_celex": relation_celex, "start_of_validity": values},
                )
            )
            return None

    def _archive_amendment_dates(
        self, relations: list[EUArchiveAmendmentRelation], base_celex: str
    ) -> dict[str, str]:
        """One attested date-of-application per amender, where the notice gives one.

        An amender whose relations disagree, or mix dated and undated rows, gets
        no date: the operation stays visibly undated rather than taking one row's
        date as every operation's date.
        """
        seen_by_celex: dict[str, set[str]] = {}
        for relation in relations:
            validity = relation.start_of_validity
            seen_by_celex.setdefault(relation.celex, set()).add(validity.isoformat() if validity else "")
        dates: dict[str, str] = {}
        for relation_celex, seen in seen_by_celex.items():
            if len(seen) > 1:
                self.diagnostics.append(
                    EUPipelineDiagnostic(
                        rule_id=EU_ARCHIVE_AMENDMENT_DATE_AMBIGUOUS,
                        family="source_pathology",
                        phase="acquisition",
                        reason=(
                            f"The archived amendment relations for {relation_celex} attest "
                            f"different START_OF_VALIDITY values ({', '.join(sorted(repr(value) for value in seen))}); "
                            "no single date-of-application is claimed and the amending "
                            "operation keeps no application date."
                        ),
                        celex=base_celex,
                        exception_type="ambiguous_relation_date",
                        blocking=False,
                        strict_disposition="record",
                        detail={"relation_celex": relation_celex, "start_of_validity": sorted(seen)},
                    )
                )
                continue
            (only,) = seen
            if only:
                dates[relation_celex] = only
        return dates

    def fetch_amendment_text(self, celex: str) -> str:
        """Read the legacy XHTML amendment prose."""
        source = self._fetch_source(celex, "amendment", "xhtml")
        return _xhtml_amendment_text(source.read_bytes()) if source is not None else ""

    def _fetch_source(
        self, celex: str, role: str, format_preference: str | tuple[str, ...] = ("fmx4", "xhtml"),
    ) -> Path | None:
        """Fetch one advertised English manifestation, preserving its markup.

        Archive mode reads the enacted English Formex witness at this same seam
        instead of asking Cellar: no notice is requested and nothing is fetched.
        """
        if self.source_archive is not None:
            return self._fetch_archive_source(celex, role, format_preference)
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
            or (diagnostic.rule_id == EU_ARCHIVE_LOCATOR_MISSING and diagnostic.blocking)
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

    def _compile_formex(
        self, data: bytes, act_celex: str, base_celex: str, *, effective: str = ""
    ) -> LoweringResult:
        if cellar.looks_like_zip(data):
            extracted = cellar.extract_primary_formex_from_zip(data, archive_hint=act_celex)
            if extracted is None or not extracted.primary_xml:
                raise BadZipFile("The Formex ZIP has no enacted ACT member.")
            if sum(member.role == cellar.FormexMemberRole.ACT for member in extracted.occurrences) != 1:
                raise BadZipFile("The Formex ZIP contains multiple ACT members.")
            data = extracted.primary_xml
        lowering = lower_amending_act(data, act_celex, base_celex=base_celex, effective=effective)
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
        return lowering

    def compile_ops_for_statute(self, celex: str) -> list[LegalOperation]:
        """Compile Formex enacting terms or the advertised legacy XHTML prose."""
        return self._compile_ops_for_statute(celex)

    def _compile_ops_for_statute(
        self, celex: str, *, archive_commencement: _EUArchiveCommencementInput | None = None
    ) -> list[LegalOperation]:
        if self.source_archive is not None:
            relations = self._archive_amendment_relations(celex, required=archive_commencement is not None)
            if archive_commencement is not None:
                archive_commencement.relations = relations
            affecting_acts = sorted({relation.celex for relation in relations})
            amendment_dates = self._archive_amendment_dates(relations, celex)
        else:
            affecting_acts = self.discover_affecting_acts(celex)
            amendment_dates = {}
        self.parser_diagnostics = []
        all_ops: list[LegalOperation] = []
        for act_celex in affecting_acts:
            try:
                archive_source = None
                if archive_commencement is not None:
                    archive_source = self._read_archive_source(act_celex, "fmx4", role="amendment", required=True)
                    if archive_source is None:
                        continue
                    data, suffix = archive_source.data, ".fmx4"
                else:
                    source = self._fetch_source(act_celex, "amendment")
                    if source is None:
                        continue
                    data, suffix = source.read_bytes(), source.suffix
                if suffix == ".fmx4":
                    lowering = self._compile_formex(
                        data, act_celex, celex, effective=amendment_dates.get(act_celex, "")
                    )
                    ops = lowering.ops
                    if archive_commencement is not None and archive_source is not None:
                        archive_commencement.amendments[act_celex] = _EUArchiveAmendmentDates(
                            source=archive_source.selection, dates=lowering.whole_article_effect_dates
                        )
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
        infer_archive_dates = self.source_archive is not None and cutoff_date is not None and not temporal_events
        archive_commencement = None
        baseline = IRStatute(statute_id=celex, title="", body=IRNode(kind=IRNodeKind.BODY))
        try:
            if infer_archive_dates:
                witness = self._read_archive_source(celex, "fmx4", role="baseline", required=True)
                if witness is not None:
                    # Graft the captured bytes through the existing path-based
                    # grafter, without relying on a shared cache pathname.
                    with NamedTemporaryFile(dir=self.cache_dir, suffix=".fmx4") as source_file:
                        source_file.write(witness.data)
                        source_file.flush()
                        baseline = parse_eu_regulation_ir(Path(source_file.name), celex=celex)
                    archive_commencement = _EUArchiveCommencementInput(baseline=witness.selection)
            else:
                stem = celex.replace("/", "_")
                baseline_path = next(
                    (path for fmt in ("fmx4", "xhtml")
                     if (path := self.cache_dir / f"{stem}_baseline.{fmt}").exists()),
                    None,
                )
                if baseline_path is None:
                    baseline_path = self._fetch_source(celex, "baseline")
                if baseline_path is not None:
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

        compiled_ops = (
            self._compile_ops_for_statute(celex, archive_commencement=archive_commencement)
            if archive_commencement is not None else self.compile_ops_for_statute(celex)
        )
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
        archive_dates_incomplete = False
        if archive_commencement is not None:
            temporal_events = _archive_commencement_events(
                archive_commencement, ops, apply_result.bound_targets, adjudications
            )
            rejected = apply_filter_result.rejected_items
            if rejected:
                adjudications.append(_eu_adjudication_from_pipeline_diagnostic(EUPipelineDiagnostic(
                    rule_id=EU_ARCHIVE_OPERATION_COMMENCEMENT,
                    family="archive_operation_date",
                    phase="timeline",
                    reason="Rejected amendments prevent dating the complete archive replay.",
                    celex=celex,
                    exception_type="unbound_operation",
                    detail={"operation_ids": [item.item.op_id for item in rejected]},
                )))
            archive_dates_incomplete = bool(rejected) or len(temporal_events) != len(ops)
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
        if cutoff_date is not None and (undated or archive_dates_incomplete):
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
