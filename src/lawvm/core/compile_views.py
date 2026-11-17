"""Read-model projections over compile finding ledgers.

This module owns reporting/storage-oriented helper views derived from the
finding ledger. It is intentionally separate from ``compile_result``, which
owns the semantic center (bundle, verdicts, strictness derivation).
"""

from math import inf
from collections.abc import Iterable, Mapping

from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.phase_result import (
    Finding,
    OBSERVATION_ROLE,
    OBLIGATION_ROLE,
    VIOLATION_ROLE,
    phase_detail_string_or_none,
)
from lawvm.core.projection_rows import require_mapping_string
from lawvm.substrate.canonical_json import JsonValue

_QUIRKS_OBS_KINDS: frozenset[str] = frozenset({
    "APPLY.LEGACY_DISPATCH_FALLBACK",
    "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE",
    "ELAB.SPLIT_SPARSE_OMISSION_CONSECUTIVE",
    "ELAB.SPLIT_SINGLE_TARGET_SUBSECTION_CARRIED_LIVE_TAIL",
    "ELAB.SPLIT_FINAL_LIST_ITEM_TRAILING_SUBSECTION",
    "ELAB.FOLD_SINGLE_INSERT_SUBSECTION_LIST_TAIL",
    "ELAB.SPLIT_FUSED_RESTARTED_CONSECUTIVE",
    "ELAB.CONTAINER_PRUNED_SHADOWED",
    "ELAB.MIXED_SPARSE_SLOT_CROSS_PARAGRAPH",
    "ELAB.DROP_ITEM_REPLACES_MISSING",
    "ELAB.UNASSIGNED_SPARSE_SLOTS",
})

_SOURCE_COMPLETENESS_OBS_KINDS: frozenset[str] = frozenset({
    "ELAB.SOURCE_PATHOLOGY",
    "ELAB.MISSING_PAYLOAD_SURFACE",
})

_SOURCE_COMPLETENESS_OBL_KINDS: frozenset[str] = frozenset({
    "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
    "APPLY.SOURCE_CORRECTED_BY_PATCH",
    "APPLY.SOURCE_INCOMPLETE",
    "APPLY.SOURCE_PATHOLOGY_DETECTED",
})

_SOURCE_PATHOLOGY_KINDS: frozenset[str] = frozenset({
    "ELAB.SOURCE_PATHOLOGY",
    "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY",
    "APPLY.SOURCE_PATHOLOGY_DETECTED",
})

_FINDING_ROLE_ORDER: dict[str, int] = {
    OBSERVATION_ROLE: 0,
    OBLIGATION_ROLE: 1,
    VIOLATION_ROLE: 2,
}

def source_pathology_rows_from_findings(
    findings: Iterable[Finding],
) -> tuple[dict[str, JsonValue], ...]:
    """Project source-pathology finding details into a stable row summary."""

    rows_by_key: dict[tuple[str, str, str, str, str], tuple[int, dict[str, JsonValue]]] = {}

    def _pathology_preference(kind: str) -> int:
        if kind == "APPLY.SOURCE_PATHOLOGY_DETECTED":
            return 3
        if kind == "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY":
            return 2
        if kind == "ELAB.SOURCE_PATHOLOGY":
            return 1
        return 0

    def _projected_kind(finding: Finding) -> str:
        if finding.kind == "RUNTIME.VIOLATION":
            barrier_code = require_mapping_string(
                phase_detail_string_or_none(
                    finding.detail, "barrier_code", owner="CompileViews"
                ),
                owner="CompileViews",
                field_name="barrier_code",
                required=False,
            ).strip()
            if barrier_code:
                return barrier_code
        return finding.kind.strip()

    for finding in findings:
        kind = str(finding.kind or "").strip()
        projected_kind = _projected_kind(finding)
        spec = get_finding_spec(projected_kind)
        if spec is None or spec.family != "source_pathology":
            # Other families may use code/detail for their own diagnostics.
            # They remain in the ledger and general projection; those field
            # names do not make them source-pathology carriers.
            continue
        detail = dict(finding.detail)
        nested_detail = detail.get("detail")
        code = require_mapping_string(
            phase_detail_string_or_none(finding.detail, "code", owner="CompileViews"),
            owner="CompileViews",
            field_name="code",
            required=False,
        ).strip()
        # Explicit pathology carriers may place the code in their nested
        # detail. Other source-family findings need the outer code before
        # their diagnostic can be projected as a pathology row.
        if not code and kind not in _SOURCE_PATHOLOGY_KINDS and projected_kind not in _SOURCE_PATHOLOGY_KINDS:
            continue
        pathology_detail = _pathology_detail(
            detail,
            nested_detail,
            kind=kind,
            projected_kind=projected_kind,
        )
        if not code:
            code = require_mapping_string(
                pathology_detail.get("code"),
                owner="CompileViews",
                field_name="code",
                required=False,
            ).strip()
        if not code and kind not in _SOURCE_PATHOLOGY_KINDS:
            continue
        source_statute_detail = require_mapping_string(
            phase_detail_string_or_none(
                finding.detail, "source_statute", owner="CompileViews"
            ),
            owner="CompileViews",
            field_name="source_statute",
            required=False,
        ).strip()
        source_statute = (finding.source_statute or source_statute_detail).strip()
        message = require_mapping_string(
            phase_detail_string_or_none(
                finding.detail, "message", owner="CompileViews"
            ),
            owner="CompileViews",
            field_name="message",
            required=False,
        ).strip()
        target_unit_kind = require_mapping_string(
            phase_detail_string_or_none(
                finding.detail, "target_unit_kind", owner="CompileViews"
            ),
            owner="CompileViews",
            field_name="target_unit_kind",
            required=False,
        ).strip()
        target_label = require_mapping_string(
            phase_detail_string_or_none(
                finding.detail, "target_label", owner="CompileViews"
            ),
            owner="CompileViews",
            field_name="target_label",
            required=False,
        ).strip()
        key = (
            code,
            source_statute,
            target_unit_kind,
            target_label,
            repr(pathology_detail),
        )
        row = {
            "code": code,
            "message": message,
            "source_statute": source_statute,
            "target_unit_kind": target_unit_kind,
            "target_label": target_label,
            "detail": pathology_detail,
        }
        preference = _pathology_preference(projected_kind)
        current = rows_by_key.get(key)
        if current is None or preference > current[0]:
            rows_by_key[key] = (preference, row)
    return tuple(
        sorted(
            (row for _, row in rows_by_key.values()),
            key=lambda row: (
                str(row.get("code") or ""),
                str(row.get("source_statute") or ""),
                str(row.get("target_unit_kind") or ""),
                str(row.get("target_label") or ""),
                repr(row.get("detail") or {}),
            ),
        )
    )


def projection_rows_from_findings(findings: Iterable[Finding]) -> tuple[dict[str, JsonValue], ...]:
    """Project findings into the runtime row summary shape."""

    def _projected_kind(finding: Finding) -> str:
        if finding.kind == "RUNTIME.VIOLATION":
            barrier_code = require_mapping_string(
                phase_detail_string_or_none(
                    finding.detail, "barrier_code", owner="CompileViews"
                ),
                owner="CompileViews",
                field_name="barrier_code",
                required=False,
            ).strip()
            spec = get_finding_spec(barrier_code)
            if barrier_code and spec is not None and spec.role in ("barrier", "violation", "obligation"):
                return barrier_code
        return str(finding.kind or "unknown")

    rows: list[dict[str, JsonValue]] = []
    for finding in findings:
        detail = dict(finding.detail)
        source_detail = require_mapping_string(
            phase_detail_string_or_none(
                finding.detail, "source_statute", owner="CompileViews"
            ),
            owner="CompileViews",
            field_name="source_statute",
            required=False,
        ).strip()
        source = source_detail or finding.source_statute
        message = require_mapping_string(
            phase_detail_string_or_none(
                finding.detail, "message", owner="CompileViews"
            ),
            owner="CompileViews",
            field_name="message",
            required=False,
        ).strip()
        rows.append(
            {
                "role": finding.role,
                "kind": _projected_kind(finding),
                "message": message,
                "source": source,
                "detail": detail,
                "blocking": bool(finding.blocking),
            }
        )
    return tuple(
        sorted(
            rows,
            key=lambda row: (
                _FINDING_ROLE_ORDER.get(str(row.get("role") or ""), inf),
                str(row.get("kind") or ""),
                str(row.get("source") or ""),
                bool(row.get("blocking")),
                repr(row["detail"] if "detail" in row else {}),
            ),
        )
    )


def quirks_used_from_findings(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    """Return finding-ledger entries that indicate quirks-mode recovery."""
    return tuple(
        finding
        for finding in findings
        if finding.kind in _QUIRKS_OBS_KINDS
    )


def source_completeness_issues_from_findings(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    """Return finding-ledger entries related to source completeness."""

    def _wrapped_kind(finding: Finding) -> str:
        if str(finding.kind or "") != "RUNTIME.VIOLATION":
            return ""
        barrier_code = require_mapping_string(
            phase_detail_string_or_none(
                finding.detail, "barrier_code", owner="CompileViews"
            ),
            owner="CompileViews",
            field_name="barrier_code",
            required=False,
        ).strip()
        spec = get_finding_spec(barrier_code)
        if barrier_code and spec is not None and spec.role in ("barrier", "violation", "obligation"):
            return barrier_code
        return ""

    return tuple(
        finding
        for finding in findings
        if finding.kind in _SOURCE_COMPLETENESS_OBS_KINDS
        or finding.kind in _SOURCE_COMPLETENESS_OBL_KINDS
        or _wrapped_kind(finding) in _SOURCE_COMPLETENESS_OBL_KINDS
    )


def _detail_mapping(value) -> Mapping[str, JsonValue]:
    """Require nested pathology detail to retain its mapping shape."""

    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise TypeError("CompileViews.detail must be a mapping")
    return dict(value)


_SOURCE_PATHOLOGY_HEADER_KEYS: frozenset[str] = frozenset(
    {
        "code",
        "message",
        "source_statute",
        "target_unit_kind",
        "target_label",
        "barrier_code",
    }
)


def _pathology_detail(
    detail: Mapping[str, JsonValue],
    nested_detail,
    *,
    kind: str,
    projected_kind: str,
) -> Mapping[str, JsonValue]:
    """Retain flattened ``SourcePathology.as_detail`` evidence in the view.

    ``SourcePathology.as_detail`` is intentionally a flat typed carrier, while
    strict/runtime findings use a nested ``detail`` mapping.  The old view
    treated a missing nested mapping as empty and silently dropped the former's
    rule id, target witness, and source clause.  Preserve those non-header
    fields here; generic findings with scalar ``detail`` remain excluded by the
    caller before this helper is reached.
    """

    if nested_detail is not None:
        return _detail_mapping(nested_detail)
    if kind not in _SOURCE_PATHOLOGY_KINDS and projected_kind not in _SOURCE_PATHOLOGY_KINDS:
        return {}
    return {
        key: value
        for key, value in detail.items()
        if key not in _SOURCE_PATHOLOGY_HEADER_KEYS
    }
