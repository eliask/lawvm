"""Shared evidence/proof artifact contracts.

These dataclasses and validators are the minimal shared wire/reporting
contracts for cross-frontend corpus evidence export. They intentionally validate
only the common row envelope: frontend-local ``detail`` and ``evidence`` payloads
remain additive and uninterpreted by core.

API tier
--------
Shared evidence contract header. Stable enough for report/query consumers, but
still deliberately small; frontends own their local semantics.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import override
from collections.abc import Mapping

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.diagnostic_records import validate_blocking_disposition
from lawvm.core.frozen_values import (
    FrozenDict,
    FrozenDiagnosticValue,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.projection_rows import (
    require_string_key_mapping,
    require_string_sequence,
)
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.substrate.canonical_json import JsonValue

EVIDENCE_SUMMARY_DETAIL_RULE_ID = "evidence_contracts.summary_detail_mapping"
CORPUS_OPERATION_EVIDENCE_DETAIL_RULE_ID = "evidence_contracts.operation_detail_mapping"
CORPUS_FINDING_EVIDENCE_EVIDENCE_RULE_ID = "evidence_contracts.finding_evidence_mapping"
CORPUS_EVIDENCE_STRING_SEQUENCE_RULE_ID = "evidence_contracts.string_sequence"
CORPUS_EVIDENCE_REQUIRED_STRING_RULE_ID = "evidence_contracts.required_string"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _StringSequenceValidation:
    """Typed result for validating an evidence-row string sequence."""

    values: tuple[str, ...]
    issues: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EvidenceSummary:
    """Reserved evidence/proof bundle summary shape."""

    jurisdiction: str
    base_id: str
    primary_tier: str = ""
    evidence_status: str = "ok"
    error: str | None = None
    claim_count: int = 0
    divergence_count: int = 0
    actionable_count: int = 0
    unresolved_count: int = 0
    tiers: tuple[str, ...] = ()
    claim_kinds: tuple[str, ...] = ()
    trigger_sources: tuple[str, ...] = ()
    artifact_families: tuple[str, ...] = ()
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        _require_dataclass_string(self.jurisdiction, "EvidenceSummary.jurisdiction")
        _require_dataclass_string(self.base_id, "EvidenceSummary.base_id")
        for field_name, value in (
            ("claim_count", self.claim_count),
            ("divergence_count", self.divergence_count),
            ("actionable_count", self.actionable_count),
            ("unresolved_count", self.unresolved_count),
        ):
            if value < 0:
                raise ValueError(f"EvidenceSummary.{field_name} must be non-negative")
        object.__setattr__(
            self,
            "tiers",
            require_string_sequence(
                self.tiers,
                owner="EvidenceSummary",
                field_name="tiers",
                allow_none=False,
            ),
        )
        object.__setattr__(
            self,
            "claim_kinds",
            require_string_sequence(
                self.claim_kinds,
                owner="EvidenceSummary",
                field_name="claim_kinds",
                allow_none=False,
            ),
        )
        object.__setattr__(
            self,
            "trigger_sources",
            require_string_sequence(
                self.trigger_sources,
                owner="EvidenceSummary",
                field_name="trigger_sources",
                allow_none=False,
            ),
        )
        object.__setattr__(
            self,
            "artifact_families",
            require_string_sequence(
                self.artifact_families,
                owner="EvidenceSummary",
                field_name="artifact_families",
                allow_none=False,
            ),
        )
        detail = require_string_key_mapping(
            self.detail,
            owner="EvidenceSummary",
            field_name="detail",
            rule_id=EVIDENCE_SUMMARY_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(
                detail,
                path="EvidenceSummary.detail",
            ),
        )

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "jurisdiction": self.jurisdiction,
                "base_id": self.base_id,
                "primary_tier": self.primary_tier,
                "evidence_status": self.evidence_status,
                "error": self.error,
                "claim_count": self.claim_count,
                "divergence_count": self.divergence_count,
                "actionable_count": self.actionable_count,
                "unresolved_count": self.unresolved_count,
                "tiers": self.tiers,
                "claim_kinds": self.claim_kinds,
                "trigger_sources": self.trigger_sources,
                "artifact_families": self.artifact_families,
                "detail": self.detail,
            },
            path="EvidenceSummary",
        )


class CorpusRowStatus(Enum):
    """Cross-frontend corpus operation/effect row disposition."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    SKIPPED = "skipped"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    MATCHED = "matched"
    DIVERGED = "diverged"

    @override
    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CorpusOperationEvidenceRow:
    """Minimal shared operation/effect row for corpus evidence exports."""

    row_id: str
    frontend_id: str
    source_artifact_id: str
    source_unit_id: str = ""
    source_locator: str = ""
    effect_family: str = ""
    canonical_family: str = ""
    original_target: str = ""
    resolved_target: str = ""
    evidence_status: CorpusRowStatus = CorpusRowStatus.ACCEPTED
    blocking: bool = False
    strict_disposition: str = ""
    quirks_disposition: QuirksDisposition = QuirksDisposition.UNSET
    finding_ids: tuple[str, ...] = ()
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        if not isinstance(self.evidence_status, CorpusRowStatus):
            raise ValueError("CorpusOperationEvidenceRow.evidence_status must be a CorpusRowStatus")
        detail = require_string_key_mapping(
            self.detail,
            owner="CorpusOperationEvidenceRow",
            field_name="detail",
            rule_id=CORPUS_OPERATION_EVIDENCE_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "finding_ids",
            require_string_sequence(
                self.finding_ids,
                owner="CorpusOperationEvidenceRow",
                field_name="finding_ids",
                allow_none=False,
            ),
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(
                detail,
                path="CorpusOperationEvidenceRow.detail",
            ),
        )
        _raise_if_issues(
            validate_corpus_operation_evidence_row(self.to_dict()),
            subject="CorpusOperationEvidenceRow",
        )

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "row_id": self.row_id,
                "frontend_id": self.frontend_id,
                "source_artifact_id": self.source_artifact_id,
                "source_unit_id": self.source_unit_id,
                "source_locator": self.source_locator,
                "effect_family": self.effect_family,
                "canonical_family": self.canonical_family,
                "original_target": self.original_target,
                "resolved_target": self.resolved_target,
                "evidence_status": self.evidence_status.value,
                "blocking": self.blocking,
                "strict_disposition": self.strict_disposition,
                "quirks_disposition": self.quirks_disposition,
                "finding_ids": self.finding_ids,
                "detail": self.detail,
            },
            path="CorpusOperationEvidenceRow",
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CorpusFindingEvidenceRow:
    """Minimal shared finding row for corpus evidence exports."""

    finding_id: str
    frontend_id: str
    family: str
    rule_id: str
    phase: str
    message: str
    source_artifact_id: str = ""
    source_unit_id: str = ""
    related_row_ids: tuple[str, ...] = ()
    blocking: bool = False
    strict_disposition: str = ""
    quirks_disposition: QuirksDisposition = QuirksDisposition.UNSET
    evidence: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        evidence = require_string_key_mapping(
            self.evidence,
            owner="CorpusFindingEvidenceRow",
            field_name="evidence",
            rule_id=CORPUS_FINDING_EVIDENCE_EVIDENCE_RULE_ID,
        )
        object.__setattr__(
            self,
            "related_row_ids",
            require_string_sequence(
                self.related_row_ids,
                owner="CorpusFindingEvidenceRow",
                field_name="related_row_ids",
                allow_none=False,
            ),
        )
        object.__setattr__(
            self,
            "evidence",
            require_frozen_diagnostic_mapping(
                evidence,
                path="CorpusFindingEvidenceRow.evidence",
            ),
        )
        _raise_if_issues(
            validate_corpus_finding_evidence_row(self.to_dict()),
            subject="CorpusFindingEvidenceRow",
        )

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "finding_id": self.finding_id,
                "frontend_id": self.frontend_id,
                "family": self.family,
                "rule_id": self.rule_id,
                "phase": self.phase,
                "message": self.message,
                "source_artifact_id": self.source_artifact_id,
                "source_unit_id": self.source_unit_id,
                "related_row_ids": self.related_row_ids,
                "blocking": self.blocking,
                "strict_disposition": self.strict_disposition,
                "quirks_disposition": self.quirks_disposition,
                "evidence": self.evidence,
            },
            path="CorpusFindingEvidenceRow",
        )


_NON_CLAIM_STATUSES = frozenset({
    CorpusRowStatus.REJECTED.value,
    CorpusRowStatus.SKIPPED.value,
    CorpusRowStatus.UNSUPPORTED.value,
    CorpusRowStatus.FAILED.value,
})


def validate_corpus_operation_evidence_row(row: Mapping[str, JsonValue]) -> tuple[str, ...]:
    """Return validation issues for a shared corpus operation/effect row dict."""

    issues: list[str] = []
    _require_non_empty_string(row, "row_id", issues)
    _require_non_empty_string(row, "frontend_id", issues)
    _require_non_empty_string(row, "source_artifact_id", issues)
    _require_non_empty_string(row, "strict_disposition", issues)
    _require_non_empty_string(row, "quirks_disposition", issues)
    status = row.get("evidence_status")
    valid_statuses = {status.value for status in CorpusRowStatus}
    if not isinstance(status, str) or not status:
        issues.append("evidence_status is required")
    elif status not in valid_statuses:
        issues.append(f"evidence_status has unsupported value: {status}")
    finding_validation = _validate_string_sequence(
        row["finding_ids"] if "finding_ids" in row else (),
        field_name="finding_ids",
    )
    issues.extend(finding_validation.issues)
    detail = row.get("detail")
    if detail is None:
        detail = {}
    if not isinstance(detail, Mapping):
        issues.append("detail must be a mapping")
        detail = {}
    if (
        isinstance(status, str)
        and status in _NON_CLAIM_STATUSES
        and not finding_validation.values
        and not _has_reason_detail(detail)
    ):
        issues.append(f"{status} row must carry finding_ids or reason-bearing detail")
    issues.extend(validate_blocking_disposition(row, subject="row"))
    blocking = bool(row.get("blocking"))
    if status == CorpusRowStatus.MATCHED.value and blocking and not detail.get("blocking_justification"):
        issues.append("matched row cannot be blocking without blocking_justification detail")
    return tuple(issues)


def validate_corpus_finding_evidence_row(row: Mapping[str, JsonValue]) -> tuple[str, ...]:
    """Return validation issues for a shared corpus finding row dict."""

    issues: list[str] = []
    _require_non_empty_string(row, "finding_id", issues)
    _require_non_empty_string(row, "frontend_id", issues)
    _require_non_empty_string(row, "rule_id", issues)
    _require_non_empty_string(row, "phase", issues)
    _require_non_empty_string(row, "message", issues)
    _require_non_empty_string(row, "strict_disposition", issues)
    _require_non_empty_string(row, "quirks_disposition", issues)
    evidence = row["evidence"] if "evidence" in row else {}
    if evidence is not None and not isinstance(evidence, Mapping):
        issues.append("evidence must be a mapping")
    related_validation = _validate_string_sequence(
        row["related_row_ids"] if "related_row_ids" in row else (),
        field_name="related_row_ids",
    )
    issues.extend(related_validation.issues)
    issues.extend(validate_blocking_disposition(row, subject="finding"))
    return tuple(issues)


def evidence_rule_ids(row: Mapping[str, JsonValue]) -> set[str]:
    """Extract stable rule ids referenced by a shared evidence-row dict."""

    values: set[str] = set()
    rule_id = row.get("rule_id")
    if isinstance(rule_id, str) and rule_id.strip():
        values.add(rule_id.strip())
    finding_ids = _validate_string_sequence(
        row["finding_ids"] if "finding_ids" in row else (),
        field_name="finding_ids",
    )
    values.update(finding_ids.values)
    for evidence in _evidence_maps(row):
        for key in _RULE_DETAIL_KEYS:
            value = evidence.get(key)
            if isinstance(value, str):
                text = value.strip()
                if text and (key != "reason" or _looks_like_rule_id(text)):
                    values.add(text)
        for key in _RULE_LIST_DETAIL_KEYS:
            value = evidence.get(key)
            if isinstance(value, (list, tuple)):
                values.update(
                    _validate_string_sequence(value, field_name=f"detail.{key}").values
                )
    return values


def evidence_row_kind(row: Mapping[str, JsonValue]) -> str:
    """Classify a shared evidence row as a finding or operation row."""

    if "finding_id" in row or "rule_id" in row:
        return "finding"
    return "operation"


def _require_non_empty_string(row: Mapping[str, JsonValue], key: str, issues: list[str]) -> None:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        # Keep the long-standing human-readable issue stable for projection
        # consumers while emitting a separate named rule witness for strict
        # accounting and machine routing.
        issues.append(f"{key} is required")
        issues.append(f"{key} violates rule_id={CORPUS_EVIDENCE_REQUIRED_STRING_RULE_ID}")


def _require_dataclass_string(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{name} must be non-empty; rule_id={CORPUS_EVIDENCE_REQUIRED_STRING_RULE_ID}"
        )


def _raise_if_issues(issues: tuple[str, ...], *, subject: str) -> None:
    if issues:
        joined = "; ".join(issues)
        raise ValueError(f"{subject} invalid: {joined}")


def _has_reason_detail(detail: Mapping[str, JsonValue]) -> bool:
    return any(detail.get(key) for key in ("reason", "error", "message", "finding", "status"))


def _evidence_maps(row: Mapping[str, JsonValue]) -> tuple[Mapping[str, JsonValue], ...]:
    return tuple(value for key in ("detail", "evidence") if isinstance((value := row.get(key)), Mapping))


def _validate_string_sequence(value, *, field_name: str) -> _StringSequenceValidation:
    """Validate a present evidence-row sequence without coercion or dropping."""

    if value is None:
        return _StringSequenceValidation(values=(), issues=())
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return _StringSequenceValidation(
            values=(),
            issues=(
                f"{field_name} must be a list or tuple; "
                f"rule_id={CORPUS_EVIDENCE_STRING_SEQUENCE_RULE_ID}",
            ),
        )
    values: list[str] = []
    issues: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            issues.append(
                f"{field_name}[{index}] must be a string; "
                f"rule_id={CORPUS_EVIDENCE_STRING_SEQUENCE_RULE_ID}"
            )
            continue
        text = item.strip()
        if not text:
            issues.append(
                f"{field_name}[{index}] must be a non-empty string; "
                f"rule_id={CORPUS_EVIDENCE_STRING_SEQUENCE_RULE_ID}"
            )
            continue
        values.append(text)
    return _StringSequenceValidation(values=tuple(values), issues=tuple(issues))


def _wire_mapping(value, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


_RULE_DETAIL_KEYS = (
    "reason",
    "blocking_rule_id",
    "candidate_blocking_rule_id",
    "batch_blocking_rule_id",
    "preflight_blocking_rule_id",
    "replay_blocking_rule_id",
    "effect_blocking_rule_id",
    "operation_target_blocking_rule_id",
    "oracle_agreement_blocking_rule_id",
    "candidate_witness_rule_id",
    "instruction_semantic_rule_id",
    "instruction_subfamily_rule_id",
    "payload_structural_subfamily_rule_id",
    "latest_oracle_text_rule_id",
    "latest_oracle_target_resolution_rule_id",
    "repeal_payload_corroboration_rule_id",
)


_RULE_LIST_DETAIL_KEYS = (
    "declared_recovery_rule_ids",
    "declared_migration_rule_ids",
    "matched_allowance_rule_ids",
)


def _looks_like_rule_id(value: str) -> bool:
    if not value or " " in value:
        return False
    return "_" in value or ":" in value or "." in value
