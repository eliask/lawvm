"""Finland compatibility projection from findings to row read models."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict, cast

from lawvm.core.phase_result import Finding
from lawvm.core.frozen_values import FrozenDiagnosticValue
from lawvm.core.observation_registry import FindingRole


class FindingProjectionRow(TypedDict):
    """Compatibility row emitted by the Finland finding projection.

    The row is a passive read-model mapping.  ``detail`` remains an opaque
    phase-owned evidence payload; this carrier names the stable outer fields
    without treating the projection as replay authority.
    """

    role: FindingRole
    kind: str
    message: str
    source: str
    detail: dict[str, FrozenDiagnosticValue]
    blocking: bool


def projection_row_from_finding(finding: Finding) -> FindingProjectionRow:
    """Project a finding into the preferred compatibility read-model row."""
    detail = cast(dict[str, FrozenDiagnosticValue], dict(finding.detail))
    source = str(detail.get("source_statute") or finding.source_statute or "")
    return {
        "role": finding.role,
        "kind": str(finding.kind or "unknown"),
        "message": str(detail.get("message") or ""),
        "source": source,
        "detail": detail,
        "blocking": bool(finding.blocking),
    }


def projection_rows(findings: Sequence[Finding]) -> tuple[FindingProjectionRow, ...]:
    """Project Finland-owned findings into compatibility read-model rows."""
    return tuple(projection_row_from_finding(finding) for finding in findings)
