"""Total FI→SV effect-terminal accounting for the expression lane.

The bilingual lane must never make a missing apply audit look like a successful
Swedish realization.  This module is deliberately a read-only projection over
the existing ``LegalOperation`` and ``APPLY.RESOLVED_OP_AUDIT`` seams.  It does
not select targets or authorize replay; it records what the apply boundary
proved (or failed to prove) for every source-backed operation.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from lawvm.core.ir import LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.finland.ops import ResolvedOp


FI_SV_EFFECT_TERMINAL_KIND = "APPLY.SV_EFFECT_TERMINAL"
FI_SV_EFFECT_TERMINAL_RULE_ID = "fi.sv.effect_terminal_account.v1"


class FiSvEffectTerminalStatus(StrEnum):
    """Closed terminal statuses for one FI operation on the SV rail."""

    APPLIED_WITH_EXACT_SV_PAYLOAD = "APPLIED_WITH_EXACT_SV_PAYLOAD"
    APPLIED_PAYLOAD_FREE = "APPLIED_PAYLOAD_FREE"
    DECLARED_NOOP = "DECLARED_NOOP"
    BLOCKED_SV_SOURCE_MISSING = "BLOCKED_SV_SOURCE_MISSING"
    BLOCKED_TARGET_BINDING_MISSING = "BLOCKED_TARGET_BINDING_MISSING"
    BLOCKED_TARGET_BINDING_AMBIGUOUS = "BLOCKED_TARGET_BINDING_AMBIGUOUS"
    BLOCKED_PAYLOAD_MISSING = "BLOCKED_PAYLOAD_MISSING"
    BLOCKED_PAYLOAD_AMBIGUOUS = "BLOCKED_PAYLOAD_AMBIGUOUS"
    UNSUPPORTED_OPERATION_FAMILY = "UNSUPPORTED_OPERATION_FAMILY"
    TEMPORAL_BINDING_UNRESOLVED = "TEMPORAL_BINDING_UNRESOLVED"
    SOURCE_EXPRESSION_CONTRADICTION = "SOURCE_EXPRESSION_CONTRADICTION"


_PAYLOAD_ACTIONS = frozenset({"insert", "replace"})
_PAYLOAD_FREE_ACTIONS = frozenset({"repeal", "renumber", "move", "meta", "text_patch"})
_KNOWN_ACTIONS = _PAYLOAD_ACTIONS | _PAYLOAD_FREE_ACTIONS | frozenset({"heading_replace"})


@dataclass(frozen=True, slots=True)
class FiSvEffectTerminal:
    """One source-backed FI operation's terminal evidence row."""

    source_statute: str
    op_id: str
    action_type: str
    target_norm: str
    disposition: str
    status: FiSvEffectTerminalStatus
    payload_mode: str
    reason: str
    witness_rule_id: str = FI_SV_EFFECT_TERMINAL_RULE_ID

    def __post_init__(self) -> None:
        for field_name in (
            "source_statute",
            "op_id",
            "action_type",
            "target_norm",
            "disposition",
            "payload_mode",
            "reason",
            "witness_rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if type(self.status) is not FiSvEffectTerminalStatus:
            raise TypeError("status must be FiSvEffectTerminalStatus")
        if len(self.reason) > 400:
            raise ValueError("reason must be at most 400 characters")

    def to_observation(self) -> dict[str, object]:
        """Project the typed row into the replay evidence observation plane."""

        return {
            "kind": FI_SV_EFFECT_TERMINAL_KIND,
            "source_statute": self.source_statute,
            "detail": {
                "rule_id": self.witness_rule_id,
                "op_id": self.op_id,
                "action_type": self.action_type,
                "target_norm": self.target_norm,
                "disposition": self.disposition,
                "status": self.status.value,
                "payload_mode": self.payload_mode,
                "reason": self.reason,
            },
        }


def _action_name(operation: LegalOperation) -> str:
    return str(operation.action.value).strip().lower()


def _resolved_action_name(operation: ResolvedOp) -> str:
    return str(operation.resolved_action_type.value).strip().lower()


def _resolved_payload_present(operation: ResolvedOp) -> bool:
    """Return whether the canonical resolved op owns a source payload subtree."""

    return (
        operation.muutos_ir is not None
        or operation.cross_ir is not None
        or operation.amend_sub_ir is not None
    )


def _observation_detail(observation: Mapping[str, object]) -> Mapping[str, object]:
    nested = observation.get("detail")
    if isinstance(nested, Mapping):
        return cast(Mapping[str, object], nested)
    return observation


def _finding_mentions_op(finding: Finding, *, source_statute: str, op_id: str) -> bool:
    if finding.source_statute and finding.source_statute != source_statute:
        return False
    detail = finding.detail
    if not isinstance(detail, Mapping):
        return False
    nested = detail.get("detail")
    if isinstance(nested, Mapping):
        detail = nested
    return str(detail.get("op_id") or detail.get("unit_id") or "") == op_id


def _binding_ambiguous(findings: Sequence[Finding], *, source_statute: str, op_id: str) -> bool:
    return any(
        _finding_mentions_op(finding, source_statute=source_statute, op_id=op_id)
        and (
            "AMBIGUOUS" in finding.kind.upper()
            or "AMBIGUOUS" in str(finding.detail).upper()
        )
        for finding in findings
    )


def _payload_ambiguous(findings: Sequence[Finding], *, source_statute: str, op_id: str) -> bool:
    return any(
        _finding_mentions_op(finding, source_statute=source_statute, op_id=op_id)
        and "PAYLOAD" in (
            finding.kind.upper() + " " + str(finding.detail).upper()
        )
        and "AMBIGU" in (
            finding.kind.upper() + " " + str(finding.detail).upper()
        )
        for finding in findings
    )


def _finding_text(finding: Finding) -> str:
    return f"{finding.kind} {finding.detail}".upper()


def _temporal_binding_unresolved(
    findings: Sequence[Finding], *, source_statute: str, op_id: str
) -> bool:
    return any(
        _finding_mentions_op(finding, source_statute=source_statute, op_id=op_id)
        and ("TEMPORAL" in _finding_text(finding) or "TIME." in _finding_text(finding))
        and "UNRESOLVED" in _finding_text(finding)
        for finding in findings
    )


def _sv_source_missing(
    findings: Sequence[Finding], *, source_statute: str, op_id: str
) -> bool:
    return any(
        _finding_mentions_op(finding, source_statute=source_statute, op_id=op_id)
        and "SOURCE" in _finding_text(finding)
        and "MISSING" in _finding_text(finding)
        for finding in findings
    )


def _status_for_audit(
    *,
    action: str,
    disposition: str,
    payload_present: bool,
    findings: Sequence[Finding],
    source_statute: str,
    op_id: str,
) -> tuple[FiSvEffectTerminalStatus, str, str]:
    if action not in _KNOWN_ACTIONS:
        return (
            FiSvEffectTerminalStatus.UNSUPPORTED_OPERATION_FAMILY,
            "not in the FI-SV terminal-account operation vocabulary",
            "not_applicable",
        )
    if _temporal_binding_unresolved(
        findings, source_statute=source_statute, op_id=op_id
    ):
        return (
            FiSvEffectTerminalStatus.TEMPORAL_BINDING_UNRESOLVED,
            "typed findings leave the operation's effective-date binding unresolved",
            "unknown",
        )
    if _sv_source_missing(findings, source_statute=source_statute, op_id=op_id):
        return (
            FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING,
            "typed findings mark the Swedish source manifestation missing",
            "missing",
        )
    if disposition == "NO_APPLY_PASS":
        return (
            FiSvEffectTerminalStatus.DECLARED_NOOP,
            "apply boundary emitted an explicit no-write terminal",
            "payload_free" if not payload_present else "payload_bound",
        )
    if disposition == "APPLIED":
        if action in _PAYLOAD_ACTIONS and payload_present:
            return (
                FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
                "apply boundary landed the source-owned payload subtree",
                "exact_sv_payload",
            )
        if action in _PAYLOAD_FREE_ACTIONS or action == "heading_replace":
            return (
                FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE,
                "operation family has no required Swedish replacement subtree",
                "payload_free",
            )
        return (
            FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
            "apply reported APPLIED but the payload-bearing operation has no payload",
            "missing",
        )
    if disposition == "APPLY_FAILED":
        if _payload_ambiguous(findings, source_statute=source_statute, op_id=op_id):
            return (
                FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
                "typed findings mark the Swedish payload binding ambiguous",
                "ambiguous",
            )
        if action in _PAYLOAD_ACTIONS and not payload_present:
            return (
                FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING,
                "payload-bearing operation reached apply without a payload",
                "missing",
            )
        if _binding_ambiguous(findings, source_statute=source_statute, op_id=op_id):
            return (
                FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS,
                "typed findings mark the target binding ambiguous",
                "unknown",
            )
        return (
            FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING,
            "apply emitted a failure without a proved target binding",
            "unknown",
        )
    return (
        FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
        f"unrecognized apply disposition {disposition!r}",
        "unknown",
    )


def build_fi_sv_effect_terminal_account(
    *,
    legal_operations: Sequence[LegalOperation],
    resolved_operations: Sequence[ResolvedOp] = (),
    observations: Sequence[Mapping[str, object]],
    findings: Sequence[Finding],
) -> tuple[FiSvEffectTerminal, ...]:
    """Build one terminal row for every source-backed legal operation.

    A missing audit is itself a blocking accounting status.  Orphan audits are
    retained as contradiction rows rather than silently discarded.
    """

    audits: dict[tuple[str, str], list[Mapping[str, object]]] = {}
    for observation in observations:
        if str(observation.get("kind") or "") != "APPLY.RESOLVED_OP_AUDIT":
            continue
        detail = _observation_detail(observation)
        source = str(observation.get("source_statute") or "").strip()
        op_id = str(detail.get("op_id") or "").strip()
        if source and op_id:
            audits.setdefault((source, op_id), []).append(detail)

    # ``LegalOperation`` is the replay/timeline projection and may contain
    # synthetic landed/snapshot rows whose ids intentionally differ from the
    # source apply audit.  When the canonical resolved-op stage is available,
    # it is the source-backed occurrence owner; fall back to LegalOperation
    # only for callers that do not expose that stage yet.
    occurrence_rows: list[tuple[str, str, str, bool, str]] = []
    if resolved_operations:
        for operation in resolved_operations:
            source_ref = operation.resolved_op_source
            source_statute = (
                operation.resolved_source_statute
                or (source_ref.statute_id if source_ref is not None else "")
                or "<unbound-source>"
            )
            op_id = str(operation.op_id or "").strip() or "<unbound-op>"
            target = operation.resolved_target_address
            occurrence_rows.append(
                (
                    source_statute,
                    op_id,
                    _resolved_action_name(operation),
                    _resolved_payload_present(operation),
                    str(target) if target is not None else operation.target_norm or "<unbound-target>",
                )
            )
    else:
        for operation in legal_operations:
            source = operation.source
            if operation.op_id.startswith("snapshot_"):
                continue
            occurrence_rows.append(
                (
                    source.statute_id if source is not None and source.statute_id else "<unbound-source>",
                    str(operation.op_id or "").strip() or "<unbound-op>",
                    _action_name(operation),
                    operation.payload is not None,
                    str(operation.target) or "<unbound-target>",
                )
            )

    expected = {(source_statute, op_id) for source_statute, op_id, *_ in occurrence_rows}
    occurrence_counts: dict[tuple[str, str], int] = {}
    for source_statute, op_id, *_ in occurrence_rows:
        key = (source_statute, op_id)
        occurrence_counts[key] = occurrence_counts.get(key, 0) + 1
    rows: list[FiSvEffectTerminal] = []
    for source_statute, op_id, action, payload_present, operation_target in occurrence_rows:
        key = (source_statute, op_id)
        if source_statute == "<unbound-source>":
            rows.append(
                FiSvEffectTerminal(
                    source_statute=source_statute,
                    op_id=op_id,
                    action_type=action,
                    target_norm=operation_target,
                    disposition="SOURCE_MISSING",
                    status=FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING,
                    payload_mode="unknown",
                    reason="source-backed occurrence has no bound source statute",
                )
            )
            continue
        if occurrence_counts[key] > 1:
            rows.append(
                FiSvEffectTerminal(
                    source_statute=source_statute,
                    op_id=op_id,
                    action_type=action,
                    target_norm=operation_target,
                    disposition="DUPLICATE_SOURCE_OCCURRENCE",
                    status=FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS,
                    payload_mode="unknown",
                    reason="more than one source-backed operation occurrence has the same identity",
                )
            )
            continue
        matching = audits.get(key, [])
        if len(matching) != 1:
            status = (
                FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING
                if not matching
                else FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS
            )
            rows.append(
                FiSvEffectTerminal(
                    source_statute=source_statute,
                    op_id=op_id,
                    action_type=action,
                    target_norm=operation_target,
                    disposition="MISSING_AUDIT" if not matching else "DUPLICATE_AUDIT",
                    status=status,
                    payload_mode="unknown",
                    reason=(
                        "no APPLY.RESOLVED_OP_AUDIT terminal was emitted"
                        if not matching
                        else "more than one APPLY.RESOLVED_OP_AUDIT matched the operation"
                    ),
                )
            )
            continue
        detail = matching[0]
        disposition = str(detail.get("disposition") or "").strip()
        status, reason, payload_mode = _status_for_audit(
            action=action,
            disposition=disposition,
            payload_present=payload_present,
            findings=findings,
            source_statute=source_statute,
            op_id=op_id,
        )
        rows.append(
            FiSvEffectTerminal(
                source_statute=source_statute,
                op_id=op_id,
                action_type=action,
                target_norm=str(detail.get("target_norm") or operation_target),
                disposition=disposition or "UNKNOWN",
                status=status,
                payload_mode=payload_mode,
                reason=reason,
            )
        )

    for key, matching in sorted(audits.items()):
        if key in expected:
            continue
        detail = matching[0]
        rows.append(
            FiSvEffectTerminal(
                source_statute=key[0],
                op_id=key[1],
                action_type=str(detail.get("action_type") or "unknown").strip().lower(),
                target_norm=str(detail.get("target_norm") or "unknown"),
                disposition=str(detail.get("disposition") or "UNKNOWN"),
                status=FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION,
                payload_mode="unknown",
                reason="apply audit has no matching source-backed legal operation",
            )
        )
    return tuple(rows)


__all__ = [
    "FI_SV_EFFECT_TERMINAL_KIND",
    "FI_SV_EFFECT_TERMINAL_RULE_ID",
    "FiSvEffectTerminal",
    "FiSvEffectTerminalStatus",
    "build_fi_sv_effect_terminal_account",
]
