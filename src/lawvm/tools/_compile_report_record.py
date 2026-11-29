"""Shared facade-backed compile report record projection for tool readers."""

from collections.abc import Sequence
from typing import Any, TypedDict

from lawvm.core.compile_facade import CompileDossier
from lawvm.core.compile_result import strict_fail_reasons_from_findings_and_verdict
from lawvm.core.compile_views import (
    projection_rows_from_findings,
    source_pathology_rows_from_findings,
)
from lawvm.core.ir import LegalOperation
from lawvm.finland.ops import FailedOp
from lawvm.replay_adjudication import SourceAdjudication
from lawvm.substrate.canonical_json import JsonValue


class CompileSummaryRecord(TypedDict):
    projection_rows: tuple[dict[str, JsonValue], ...]
    canonical_ops: tuple[LegalOperation, ...]
    failed_ops: tuple[FailedOp, ...]
    strict_fail_reasons: tuple[str, ...]
    source_pathologies: tuple[dict[str, JsonValue], ...]


def compile_summary_record_from_facade(
    *,
    facade: CompileDossier,
    failed_ops: Sequence[FailedOp],
) -> CompileSummaryRecord:
    """Project the dossier and its replay failures for the reporting tools."""
    findings = facade.finding_ledger
    return CompileSummaryRecord(
        projection_rows=projection_rows_from_findings(findings),
        canonical_ops=facade.bundle.structural_ops,
        failed_ops=tuple(failed_ops),
        strict_fail_reasons=strict_fail_reasons_from_findings_and_verdict(
            findings, verdict=facade.verdict
        ),
        source_pathologies=source_pathology_rows_from_findings(findings),
    )


def report_record_from_facade(
    *,
    statute_id: str,
    facade: CompileDossier,
    compiled_ops: list[dict[str, object]],
    failed_ops: Sequence[FailedOp],
    source_adjudication: SourceAdjudication | None = None,
) -> dict[str, Any]:
    """Build a tool/read-model record from core facade authority plus replay extras."""
    return {
        **compile_summary_record_from_facade(facade=facade, failed_ops=failed_ops),
        "statute_id": statute_id,
        "profile": facade.strict_profile_name or "",
        "compiled_ops": tuple(compiled_ops),
        "source_adjudication": source_adjudication,
        "html_noncommensurable_reason": (
            source_adjudication.html_noncommensurable_reason if source_adjudication else ""
        ),
    }
