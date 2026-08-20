"""Shared builders for diagnostic detail envelopes.

This module standardizes the outward detail fields used by replay, lowering,
source-pathology, and audit records. It deliberately does not replace
frontend-local finding/adjudication classes.
"""

from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, register_wire_codec
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.frozen_values import (
    require_frozen_diagnostic_mapping,
)

BLOCKING_STRICT_DISPOSITIONS = frozenset({"block", "reject", "fail", "hard_fail", "strict_block"})
DIAGNOSTIC_DETAIL_ENVELOPE_KEYS = frozenset(
    {
        "rule_id",
        "phase",
        "blocking",
        "strict_disposition",
        "quirks_disposition",
        "family",
        "reason",
        "message",
    }
)
DIAGNOSTIC_DETAIL_REQUIRED_STRING_RULE_ID = "diagnostic_records.required_string"


class DiagnosticDetail(dict[str, JsonValue]):
    """Legacy mutable diagnostic envelope with a validated initial payload.

    The shared builder freezes and validates every value it creates, but a few
    older frontend adapters append one explicitly owned projection field after
    construction.  Naming that compatibility waist keeps the mutation visible
    without pretending those adapters already share a final fixed-field detail
    schema.  The carrier is evidence/projection only and never grants replay
    authority.
    """


def _diagnostic_detail_wire_codec(value) -> WireValue:
    """Project the named compatibility carrier through the exact wire waist."""

    if type(value) is not DiagnosticDetail:
        raise TypeError("diagnostic detail codec received the wrong value type")
    return dict(value)


def diagnostic_detail(
    *,
    rule_id: str,
    phase: str,
    blocking: bool,
    family: str = "",
    reason: str = "",
    message: str = "",
    strict_disposition: str | None = None,
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD,
    detail: Mapping[str, JsonValue] | None = None,
    **extra: JsonValue,
) -> DiagnosticDetail:
    """Build a standard diagnostic detail dictionary.

    The envelope is a projection contract only. Source-pathology, replay, and
    compile adjudication classes remain phase-local owners of their semantics.
    """
    rule_id_text = _require_builder_string(rule_id, "rule_id")
    phase_text = _require_builder_string(phase, "phase")
    if strict_disposition is not None:
        _require_builder_string(strict_disposition, "strict_disposition")
    _reject_envelope_overrides("detail", detail or {})
    _reject_envelope_overrides("extra", extra)
    payload: dict[str, JsonValue] = {
        "rule_id": rule_id_text,
        "phase": phase_text,
        "blocking": bool(blocking),
        "strict_disposition": strict_disposition or ("block" if blocking else "record"),
        "quirks_disposition": str(quirks_disposition or "record"),
    }
    if family:
        payload["family"] = str(family)
    if reason:
        payload["reason"] = str(reason)
    if message:
        payload["message"] = str(message)
    if detail:
        payload.update(dict(detail))
    payload.update(extra)
    # Keep the legacy top-level mapping mutable because phase-local callers
    # still append one explicitly owned projection field after construction.
    # Nested values nevertheless cross this shared evidence waist only after
    # the frozen diagnostic algebra has validated and recursively frozen them.
    # The broad legacy return annotation is intentional compatibility at this
    # in-memory envelope: older frontend callers append local ``detail`` rows
    # before their own typed projection.  Runtime values are nevertheless
    # recursively frozen above; core carriers that own the frozen boundary
    # cast this result to ``dict[str, FrozenDiagnosticValue]``.
    frozen = require_frozen_diagnostic_mapping(payload, path="diagnostic_detail")
    return DiagnosticDetail(frozen)


def _reject_envelope_overrides(source: str, values: Mapping[str, JsonValue]) -> None:
    overlaps = sorted(DIAGNOSTIC_DETAIL_ENVELOPE_KEYS.intersection(values.keys()))
    if overlaps:
        joined = ", ".join(overlaps)
        raise ValueError(f"diagnostic_detail {source} must not override envelope keys: {joined}")


def validate_diagnostic_detail(row: Mapping[str, JsonValue]) -> tuple[str, ...]:
    """Return validation issues for the shared diagnostic detail envelope.

    This validates only the common projection fields. Frontend-local payload
    fields remain additive and phase-owned.
    """
    issues: list[str] = []
    _require_non_empty_string(row, "rule_id", issues)
    _require_non_empty_string(row, "phase", issues)
    _require_non_empty_string(row, "strict_disposition", issues)
    _require_non_empty_string(row, "quirks_disposition", issues)
    family = row.get("family")
    if family is not None and family != "" and not isinstance(family, str):
        issues.append("family must be a string when present")
    reason = row.get("reason")
    if reason is not None and reason != "" and not isinstance(reason, str):
        issues.append("reason must be a string when present")
    message = row.get("message")
    if message is not None and message != "" and not isinstance(message, str):
        issues.append("message must be a string when present")
    issues.extend(validate_blocking_disposition(row, subject="diagnostic"))
    return tuple(issues)


def validate_blocking_disposition(row: Mapping[str, JsonValue], *, subject: str) -> tuple[str, ...]:
    """Validate the shared blocking/strict-disposition invariant."""

    blocking = row.get("blocking")
    if not isinstance(blocking, bool):
        return ("blocking must be a boolean",)
    if blocking and row.get("strict_disposition") not in BLOCKING_STRICT_DISPOSITIONS:
        return (f"blocking {subject} must have blocking strict_disposition",)
    return ()


def _require_non_empty_string(row: Mapping[str, JsonValue], key: str, issues: list[str]) -> None:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        # Preserve the established issue text while emitting a stable rule
        # witness that callers can route and strict mode can recognize.
        issues.append(f"{key} is required")
        issues.append(f"{key} violates rule_id={DIAGNOSTIC_DETAIL_REQUIRED_STRING_RULE_ID}")


def _require_builder_string(value, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"diagnostic_detail {field_name} requires a non-blank string; "
            f"rule_id={DIAGNOSTIC_DETAIL_REQUIRED_STRING_RULE_ID}"
        )
    return value


register_wire_codec(DiagnosticDetail, _diagnostic_detail_wire_codec)
