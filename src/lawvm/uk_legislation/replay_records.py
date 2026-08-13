"""UK replay adjudication record helpers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from typing import Any, Optional

from lawvm.core.adjudication_evidence import adjudication_diagnostic_detail
from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.filter_result import FilterResult, RejectedItem, filter_result_from_parts
from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.replay_lints import build_flattened_sublist_findings, build_text_duplication_findings
from lawvm.core.target_resolution import (
    SCOPE_CONFIDENCE_FALLBACK,
    TARGET_RECOVERED,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.core.semantic_types import StructuralAction, legacy_text_action_value
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.core.totalization import FailureClass, Reject
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.uk_legislation.phase_discipline import uk_phase_owner_for_diagnostic
from lawvm.uk_legislation.totalization_table import UK_TOTALIZATION_TABLE


UK_REPLAY_SCHEDULE_ENTRY_REPEAL_GRANULARITY_BLOCKED_RULE_ID = (
    "uk_replay_schedule_entry_repeal_granularity_blocked"
)
UK_REPLAY_UNTYPED_WHOLE_CONTAINER_STRUCTURAL_BLOCKED_RULE_ID = (
    "uk_replay_untyped_whole_container_structural_blocked"
)
UK_REPLAY_ORDERING_CYCLE_BLOCKED_RULE_ID = "uk_replay_ordering_cycle_blocked"
UK_REPLAY_TEXT_PATCH_PREIMAGE_CHAIN_BLOCKED_RULE_ID = (
    "uk_replay_text_patch_preimage_chain_blocked"
)


def _target_identity_text(target: object) -> str:
    """Render a valid address with its sparse identity, or preserve a bad witness."""

    if isinstance(target, LegalAddress):
        return legal_address_identity_token(target)
    return str(target)


@dataclass(frozen=True)
class UKReplayPrepareResult:
    accepted_ops: tuple[LegalOperation, ...]
    rejected_ops: tuple[LegalOperation, ...]
    rejected_adjudications: tuple[CompileAdjudication, ...]
    # Original input positions are preparation provenance, not legal identity.
    # They let the conserved wrapper align seam outcomes positionally even when
    # duplicate ``op_id`` values occur or alias normalization rebuilds an op.
    accepted_input_indices: tuple[int, ...] = ()
    rejected_input_indices: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        for field_name, values in (
            ("accepted_ops", self.accepted_ops),
            ("rejected_ops", self.rejected_ops),
            ("rejected_adjudications", self.rejected_adjudications),
            ("accepted_input_indices", self.accepted_input_indices),
            ("rejected_input_indices", self.rejected_input_indices),
        ):
            if type(values) is not tuple:
                raise TypeError(f"replay preparation {field_name} must be a tuple")
        if any(type(op) is not LegalOperation for op in self.accepted_ops):
            raise TypeError("replay preparation accepted_ops must contain LegalOperation values")
        if any(type(op) is not LegalOperation for op in self.rejected_ops):
            raise TypeError("replay preparation rejected_ops must contain LegalOperation values")
        if any(
            type(adjudication) is not CompileAdjudication
            for adjudication in self.rejected_adjudications
        ):
            raise TypeError(
                "replay preparation rejected_adjudications must contain CompileAdjudication values"
            )
        if len(self.rejected_ops) != len(self.rejected_adjudications):
            raise ValueError(
                "replay preparation rejected ops/adjudications must be aligned"
            )
        for field_name, indices in (
            ("accepted_input_indices", self.accepted_input_indices),
            ("rejected_input_indices", self.rejected_input_indices),
        ):
            if any(type(index) is not int or index < 0 for index in indices):
                raise ValueError(
                    f"replay preparation {field_name} must contain non-negative integers"
                )
            if len(set(indices)) != len(indices):
                raise ValueError(f"replay preparation {field_name} must be unique")
        if self.accepted_input_indices and len(self.accepted_input_indices) != len(self.accepted_ops):
            raise ValueError(
                "replay preparation accepted input indices must match accepted ops"
            )
        if self.rejected_input_indices and len(self.rejected_input_indices) != len(self.rejected_ops):
            raise ValueError(
                "replay preparation rejected input indices must match rejected ops"
            )
        if set(self.accepted_input_indices) & set(self.rejected_input_indices):
            raise ValueError("replay preparation input indices must be disjoint")

    @property
    def filter_result(self) -> FilterResult[LegalOperation]:
        """Project replay preparation into the shared lossless filter contract."""

        return filter_result_from_parts(
            accepted_items=self.accepted_ops,
            rejected_items=(
                RejectedItem(
                    item=op,
                    reason=_prepare_rejection_reason(adjudication),
                    reason_code=str(adjudication.kind or ""),
                    blocking=bool(adjudication_diagnostic_detail(adjudication)["blocking"]),
                )
                for op, adjudication in zip(
                    self.rejected_ops,
                    self.rejected_adjudications,
                    strict=True,
                )
            ),
        )


def _build_uk_replay_adjudication(
    *,
    kind: str,
    message: str,
    op: LegalOperation,
    detail: Optional[dict[str, Any]] = None,
) -> CompileAdjudication:
    """Build a typed UK replay adjudication without requiring an output sink."""
    detail_payload: dict[str, Any] = dict(detail or {})
    detail_payload.setdefault("rule_id", str(kind))
    detail_payload.setdefault("phase", "replay")
    # Replay adjudications are a residual/evidence waist just like lowering
    # records.  Stamp the owning UK phase at the single constructor so every
    # production replay lane can be grouped without each call site inventing
    # (or forgetting) an owner.  This is classification only: it does not
    # authorize, filter, or otherwise alter the operation.
    detail_payload.setdefault(
        "owner_phase", uk_phase_owner_for_diagnostic(detail_payload)
    )
    if kind == "uk_replay_unsupported_action":
        detail_payload.setdefault("family", "unsupported_or_unresolved_action")
        detail_payload.setdefault("blocking", True)
        detail_payload.setdefault("strict_disposition", "block")
        detail_payload.setdefault("quirks_disposition", "record")
    blocking = detail_payload.get("blocking")
    if not isinstance(blocking, bool):
        blocking = True
    return CompileAdjudication(
        kind=str(kind),
        message=message,
        source_statute=op.source.statute_id if op.source else "",
        op_id=op.op_id,
        blocking=blocking,
        phase=str(detail_payload.get("phase") or "replay"),
        detail=detail_payload,
    )


def _prepare_rejection_reason(adjudication: CompileAdjudication) -> str:
    reason = adjudication.detail.get("reason", "")
    if reason:
        return str(reason)
    return str(adjudication.kind or "")


def _append_uk_replay_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    kind: str,
    message: str,
    op: LegalOperation,
    detail: Optional[dict[str, Any]] = None,
) -> CompileAdjudication:
    """Append a UK replay adjudication when a sink list is available."""
    adjudication = _build_uk_replay_adjudication(
        kind=kind,
        message=message,
        op=op,
        detail=detail,
    )
    if adjudications_out is not None:
        adjudications_out.append(adjudication)
    return adjudication


def uk_replay_action_target_detail(
    op: LegalOperation,
    target: LegalAddress,
    *,
    blocking: bool,
    **extra: Any,
) -> dict[str, Any]:
    """Build the standard action/target detail payload for replay adjudications."""
    explicit_rule_id = str(extra.pop("rule_id", "") or "")
    detail = diagnostic_detail(
        rule_id=explicit_rule_id or "_pending_uk_replay_rule",
        phase="replay",
        blocking=blocking,
        action=legacy_text_action_value(op),
        target=_target_identity_text(target),
        **extra,
    )
    if not explicit_rule_id:
        detail.pop("rule_id", None)
    return detail


def uk_replay_blocking_action_target_detail(
    op: LegalOperation,
    target: LegalAddress,
    **extra: Any,
) -> dict[str, Any]:
    """Build the standard strict-blocking detail payload for replay skips."""
    return uk_replay_action_target_detail(op, target, blocking=True, **extra)


def uk_replay_recovery_action_target_detail(
    op: LegalOperation,
    target: LegalAddress,
    *,
    family: str,
    **extra: Any,
) -> dict[str, Any]:
    """Build the standard detail payload for recoveries applied only in quirks mode."""
    detail = uk_replay_action_target_detail(
        op,
        target,
        blocking=False,
        family=family,
        **extra,
    )
    detail["strict_disposition"] = "block"
    detail["quirks_disposition"] = "apply"
    recovery_target = str(extra.get("recovery_target") or "")
    if recovery_target:
        detail["target_resolution"] = TargetResolutionCoverage(
            rule_id=str(detail.get("rule_id") or family),
            phase="replay",
            reason=str(detail.get("reason") or "recovery_selected_alternate_target"),
            resolution_status=TARGET_RECOVERED,
            source_target=_target_identity_text(op.target),
            candidate_count=1,
            candidates=(
                TargetResolutionCandidate(
                    target=recovery_target,
                    reason=str(extra.get("source_shape") or family),
                    detail={"target_argument": _target_identity_text(target)},
                ),
            ),
            selected_target=recovery_target,
            scope_confidence=SCOPE_CONFIDENCE_FALLBACK,
            blocking=False,
            strict_disposition="block",
            quirks_disposition=QuirksDisposition.APPLY,
            detail={
                "action": legacy_text_action_value(op),
                "op_id": op.op_id,
                "recovery_family": family,
            },
        ).to_diagnostic_detail()
    return detail


def append_schedule_entry_repeal_granularity_blocked_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    op: LegalOperation,
) -> CompileAdjudication:
    return _append_uk_replay_adjudication(
        adjudications_out,
        kind=UK_REPLAY_SCHEDULE_ENTRY_REPEAL_GRANULARITY_BLOCKED_RULE_ID,
        message=(
            "UK replay prepare step skipped a schedule-root repeal "
            "whose source text only claims entry-level repeal."
        ),
        op=op,
        detail={
            "action": legacy_text_action_value(op),
            "target": _target_identity_text(op.target),
            "reason": "schedule_entry_repeal_widened_to_schedule",
            "family": "source_schedule_list_entry_elaboration",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def append_untyped_whole_container_structural_blocked_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    op: LegalOperation,
) -> CompileAdjudication:
    return _append_uk_replay_adjudication(
        adjudications_out,
        kind=UK_REPLAY_UNTYPED_WHOLE_CONTAINER_STRUCTURAL_BLOCKED_RULE_ID,
        message=(
            "UK replay prepare step skipped a whole-Part/Chapter replace whose "
            "same-kind payload carries no child sections: a legitimate container "
            "substitution carries its replacement sections as children, so this "
            "empty-children payload would only delete every untargeted child "
            "section of the live container."
        ),
        op=op,
        detail={
            "action": legacy_text_action_value(op),
            "target": _target_identity_text(op.target),
            "reason": "empty_children_whole_container_replace_would_clobber_children",
            "family": "source_container_replacement_payload_empty",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def append_ordering_cycle_blocked_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    op: LegalOperation,
    cycle_operation_ids: tuple[str, ...],
) -> CompileAdjudication:
    """Conserve an op when its typed before-edge program contains a cycle."""

    return _append_uk_replay_adjudication(
        adjudications_out,
        kind=UK_REPLAY_ORDERING_CYCLE_BLOCKED_RULE_ID,
        message=(
            "UK replay preparation withheld an operation because its typed "
            "dependency program contains a cycle; input order is not a legal "
            "precedence rule."
        ),
        op=op,
        detail={
            "action": legacy_text_action_value(op),
            "target": _target_identity_text(op.target),
            "cycle_operation_ids": cycle_operation_ids,
            "reason": "typed_before_edge_cycle",
            "family": "amendment_program_ordering",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def append_text_patch_preimage_chain_blocked_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    op: LegalOperation,
    chain_operation_ids: tuple[str, ...],
    chain_input_indices: tuple[int, ...],
    reason_code: str,
) -> CompileAdjudication:
    """Conserve an ambiguous/cyclic exact text chain instead of input-order replay."""

    return _append_uk_replay_adjudication(
        adjudications_out,
        kind=UK_REPLAY_TEXT_PATCH_PREIMAGE_CHAIN_BLOCKED_RULE_ID,
        message=(
            "UK replay preparation withheld a same-target text-patch group whose "
            "exact preimage dependency graph is ambiguous or cyclic; input order "
            "is not a legal precedence rule."
        ),
        op=op,
        detail={
            "action": legacy_text_action_value(op),
            "target": _target_identity_text(op.target),
            "chain_operation_ids": chain_operation_ids,
            "chain_input_indices": chain_input_indices,
            "reason": reason_code,
            "reason_code": reason_code,
            "family": "amendment_program_ordering",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def append_same_source_text_patch_overlap_disjoint_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    op: LegalOperation,
    ordered_before_op_ids: tuple[str, ...],
) -> CompileAdjudication:
    match_text = op.text_patch.selector.match_text if op.text_patch is not None else ""
    occurrence = op.text_patch.selector.occurrence if op.text_patch is not None else 0
    return _append_uk_replay_adjudication(
        adjudications_out,
        kind="uk_replay_same_source_text_patch_overlap_disjoint",
        message=(
            "UK replay allowed an ordinal text patch whose selector text appears "
            "inside broader same-source patches because the claimed occurrence is "
            "disjoint in the base target text."
        ),
        op=op,
        detail={
            "action": legacy_text_action_value(op),
            "target": _target_identity_text(op.target),
            "match_text": match_text,
            "occurrence": occurrence,
            "ordered_before_op_ids": ordered_before_op_ids,
            "reason": "base_target_occurrence_disjoint_from_broader_same_source_patch",
            "family": "text_patch_overlap_resolution",
            "blocking": False,
            "strict_disposition": "record",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def append_same_source_text_patch_overlap_blocked_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    op: LegalOperation,
) -> CompileAdjudication:
    match_text = op.text_patch.selector.match_text if op.text_patch is not None else ""
    occurrence = op.text_patch.selector.occurrence if op.text_patch is not None else 0
    return _append_uk_replay_adjudication(
        adjudications_out,
        kind="uk_replay_same_source_text_patch_overlap_blocked",
        message=(
            "UK replay prepare step skipped an ordinal text patch whose selector overlaps "
            "a broader same-source text patch on the same target."
        ),
        op=op,
        detail={
            "action": legacy_text_action_value(op),
            "target": _target_identity_text(op.target),
            "match_text": match_text,
            "occurrence": occurrence,
            "reason": "same_source_same_target_overlapping_text_patch",
            "family": "text_patch_overlap_resolution",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def append_text_patch_preimage_chain_blocked_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    op: LegalOperation,
    chain_operation_ids: tuple[str, ...],
    chain_input_indices: tuple[int, ...],
    reason_code: str,
) -> CompileAdjudication:
    """Conserve an ambiguous/cyclic exact text chain instead of input-order replay."""

    return _append_uk_replay_adjudication(
        adjudications_out,
        kind=UK_REPLAY_TEXT_PATCH_PREIMAGE_CHAIN_BLOCKED_RULE_ID,
        message=(
            "UK replay preparation withheld a same-target text-patch group whose "
            "exact preimage dependency graph is ambiguous or cyclic; input order "
            "is not a legal precedence rule."
        ),
        op=op,
        detail={
            "action": legacy_text_action_value(op),
            "target": _target_identity_text(op.target),
            "chain_operation_ids": chain_operation_ids,
            "chain_input_indices": chain_input_indices,
            "reason": reason_code,
            "reason_code": reason_code,
            "family": "amendment_program_ordering",
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def append_unsupported_whole_act_prepare_filter_adjudication(
    adjudications_out: Optional[list[CompileAdjudication]],
    *,
    op: LegalOperation,
) -> CompileAdjudication:
    # θ (§2.3): the whole-act unsupported-action reject code is sourced from the
    # UK table's action-admissibility cell — ``(META, UNSUPPORTED_ACTION)`` — so
    # the code has a single source (``uk_legislation/totalization_table.py``).
    # Byte-identical: the cell declares ``Reject("uk_replay_unsupported_action")``.
    disposition = UK_TOTALIZATION_TABLE.lookup(
        StructuralAction.META, FailureClass.UNSUPPORTED_ACTION
    )
    assert isinstance(disposition, Reject)
    return _append_uk_replay_adjudication(
        adjudications_out,
        kind=disposition.code,
        message="UK replay prepare step skipped unsupported whole-act target before replay apply.",
        op=op,
        detail={
            "action": legacy_text_action_value(op),
            "target": _target_identity_text(op.target),
            "reason": "whole_act_prepare_filter",
        },
    )


def _uk_adjudication_from_finding(finding: Finding) -> CompileAdjudication:
    """Project replay-lint findings into the UK replay compatibility bag."""
    detail = dict(finding.detail)
    message = str(detail.pop("message", "") or "")
    blocking = bool(finding.blocking)
    phase = str(detail.get("phase") or "")
    if not phase:
        raise ValueError(
            f"UK replay-lint finding kind={finding.kind!r} carries no phase; "
            "the finding emitter must set detail['phase']."
        )
    # Replay-lint findings enter the same residual/evidence waist as direct
    # replay adjudications.  Stamp the owner here too so projection through
    # this adapter cannot lose phase ownership (classification only; no
    # replay authority or legal-state effect).
    detail.setdefault("owner_phase", uk_phase_owner_for_diagnostic(detail))
    detail.setdefault("blocking", blocking)
    detail.setdefault("strict_disposition", "block" if blocking else "record")
    detail.setdefault("quirks_disposition", "record")
    return CompileAdjudication(
        kind=str(finding.kind or ""),
        message=message,
        source_statute=str(finding.source_statute or ""),
        blocking=blocking,
        phase=phase,
        detail=detail,
    )


def append_replay_fold_text_duplication_adjudications(
    adjudications_out: list[CompileAdjudication],
    *,
    frozen_statute: IRStatute,
    source_statute: str,
) -> None:
    """Project generic replay-fold lint findings into UK adjudications."""
    duplicate_findings = [
        dc_replace(finding, detail={**finding.detail, "root": "body"})
        for finding in build_text_duplication_findings(
            frozen_statute.body,
            phase="replay_fold",
            source_statute=source_statute,
        )
    ]
    duplicate_findings.extend(
        dc_replace(finding, detail={**finding.detail, "root": "body"})
        for finding in build_flattened_sublist_findings(
            frozen_statute.body,
            phase="replay_fold",
            source_statute=source_statute,
        )
    )
    for schedule in frozen_statute.supplements:
        schedule_findings = build_text_duplication_findings(
            schedule,
            phase="replay_fold",
            source_statute=source_statute,
        )
        schedule_findings.extend(
            build_flattened_sublist_findings(
                schedule,
                phase="replay_fold",
                source_statute=source_statute,
            )
        )
        duplicate_findings.extend(
            dc_replace(
                finding,
                detail={**finding.detail, "root": f"schedule:{schedule.label or '?'}"},
            )
            for finding in schedule_findings
        )

    seen_duplicate_keys = {
        (
            adjudication.kind,
            adjudication.message,
            adjudication.source_statute,
            json.dumps(adjudication.detail, sort_keys=True, ensure_ascii=False),
        )
        for adjudication in adjudications_out
    }
    for finding in duplicate_findings:
        adjudication = _uk_adjudication_from_finding(finding)
        key = (
            adjudication.kind,
            adjudication.message,
            adjudication.source_statute,
            json.dumps(adjudication.detail, sort_keys=True, ensure_ascii=False),
        )
        if key in seen_duplicate_keys:
            continue
        adjudications_out.append(adjudication)
        seen_duplicate_keys.add(key)
