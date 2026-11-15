"""Shared verification/reporting contracts.

These dataclasses are shared wire/reporting shapes for verifier-style tools.
Frontends may retain local issue types internally, but machine-readable
verifier output should project into these contracts rather than serializing
ad hoc text.

API tier
--------
Stable reporting contract. Keep additive where possible.
"""
from dataclasses import dataclass, field
from typing import Literal, TypedDict
from collections.abc import Mapping

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.projection_rows import require_string_key_mapping
from lawvm.substrate.canonical_json import JsonValue

VerifySeverity = Literal["error", "warning", "info"]
VERIFY_SEVERITIES = frozenset({"error", "warning", "info"})

CurrentTextGateStatus = Literal[
    "yes",
    "no",
    "unknown",
    "not_applicable",
    "requires_public_html_review",
]
CURRENT_TEXT_GATE_STATUSES = frozenset(
    {
        "yes",
        "no",
        "unknown",
        "not_applicable",
        "requires_public_html_review",
    }
)
CURRENT_TEXT_GATE_FIELDS = (
    "current_body_text_contains_target_phrase",
    "current_status_page_check",
    "source_explicitly_omits_or_repeals_same_text",
    "commencement_in_force",
    "same_territorial_extent",
    "no_later_reinsertion_revival_or_replacement_found",
    "target_phrase_in_operative_text_not_commentary",
)

CURRENT_TEXT_VERIFICATION_DETAIL_RULE_ID = "verification_contracts.current_text_detail_mapping"
VERIFY_ISSUE_DETAIL_RULE_ID = "verification_contracts.issue_detail_mapping"
DIVERGENCE_RECORD_DETAIL_RULE_ID = "verification_contracts.divergence_detail_mapping"
COVERAGE_ATTRIBUTION_DETAIL_RULE_ID = "verification_contracts.coverage_detail_mapping"
VERIFY_SUMMARY_DETAIL_RULE_ID = "verification_contracts.summary_detail_mapping"


class CurrentTextVerificationMatrixWire(TypedDict):
    current_body_text_contains_target_phrase: CurrentTextGateStatus
    current_status_page_check: CurrentTextGateStatus
    source_explicitly_omits_or_repeals_same_text: CurrentTextGateStatus
    commencement_in_force: CurrentTextGateStatus
    same_territorial_extent: CurrentTextGateStatus
    no_later_reinsertion_revival_or_replacement_found: CurrentTextGateStatus
    target_phrase_in_operative_text_not_commentary: CurrentTextGateStatus
    blocking_gate_names: list[str]
    is_email_safe: bool
    detail: dict[str, WireValue]


class VerifyIssueWire(TypedDict):
    code: str
    message: str
    stage: str
    severity: VerifySeverity
    context: str
    detail: dict[str, WireValue]


class DivergenceRecordWire(TypedDict):
    address: str
    kind: str
    replay_text: str
    oracle_text: str
    score: float | None
    touched: bool | None
    source_signal: str
    detail: dict[str, WireValue]


class CoverageAttributionWire(TypedDict):
    touched_path_count: int
    touched_source_count: int
    touched_op_count: int
    touched_divergence_count: int
    untouched_divergence_count: int
    detail: dict[str, WireValue]


class VerifySummaryWire(TypedDict):
    jurisdiction: str
    base_id: str
    as_of: str
    verify_status: str
    error: str | None
    consistent: bool | None
    issue_count: int
    divergence_count: int
    op_count: int
    source_signal: str
    issues: list[VerifyIssueWire]
    divergences: list[DivergenceRecordWire]
    coverage: CoverageAttributionWire | None
    detail: dict[str, WireValue]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CurrentTextVerificationMatrix:
    """A-G gate for source-backed current-text review packets.

    This is a reporting/adjudication contract only. It does not authorize replay
    and does not classify an official current representation as wrong by itself.
    """

    current_body_text_contains_target_phrase: CurrentTextGateStatus
    current_status_page_check: CurrentTextGateStatus
    source_explicitly_omits_or_repeals_same_text: CurrentTextGateStatus
    commencement_in_force: CurrentTextGateStatus
    same_territorial_extent: CurrentTextGateStatus
    no_later_reinsertion_revival_or_replacement_found: CurrentTextGateStatus
    target_phrase_in_operative_text_not_commentary: CurrentTextGateStatus
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "current_body_text_contains_target_phrase",
            _current_text_gate_status(
                "current_body_text_contains_target_phrase",
                self.current_body_text_contains_target_phrase,
            ),
        )
        object.__setattr__(
            self,
            "current_status_page_check",
            _current_text_gate_status("current_status_page_check", self.current_status_page_check),
        )
        object.__setattr__(
            self,
            "source_explicitly_omits_or_repeals_same_text",
            _current_text_gate_status(
                "source_explicitly_omits_or_repeals_same_text",
                self.source_explicitly_omits_or_repeals_same_text,
            ),
        )
        object.__setattr__(
            self,
            "commencement_in_force",
            _current_text_gate_status("commencement_in_force", self.commencement_in_force),
        )
        object.__setattr__(
            self,
            "same_territorial_extent",
            _current_text_gate_status("same_territorial_extent", self.same_territorial_extent),
        )
        object.__setattr__(
            self,
            "no_later_reinsertion_revival_or_replacement_found",
            _current_text_gate_status(
                "no_later_reinsertion_revival_or_replacement_found",
                self.no_later_reinsertion_revival_or_replacement_found,
            ),
        )
        object.__setattr__(
            self,
            "target_phrase_in_operative_text_not_commentary",
            _current_text_gate_status(
                "target_phrase_in_operative_text_not_commentary",
                self.target_phrase_in_operative_text_not_commentary,
            ),
        )
        detail = require_string_key_mapping(
            self.detail,
            owner="CurrentTextVerificationMatrix",
            field_name="detail",
            rule_id=CURRENT_TEXT_VERIFICATION_DETAIL_RULE_ID,
        )
        object.__setattr__(self, "detail", freeze_mapping(detail))

    @property
    def blocking_gate_names(self) -> tuple[str, ...]:
        """Gate names that block an email-safe/public-proof candidate."""

        blocked: list[str] = []
        for field_name, status in (
            (
                "current_body_text_contains_target_phrase",
                self.current_body_text_contains_target_phrase,
            ),
            ("current_status_page_check", self.current_status_page_check),
            (
                "source_explicitly_omits_or_repeals_same_text",
                self.source_explicitly_omits_or_repeals_same_text,
            ),
            ("commencement_in_force", self.commencement_in_force),
            ("same_territorial_extent", self.same_territorial_extent),
            (
                "no_later_reinsertion_revival_or_replacement_found",
                self.no_later_reinsertion_revival_or_replacement_found,
            ),
            (
                "target_phrase_in_operative_text_not_commentary",
                self.target_phrase_in_operative_text_not_commentary,
            ),
        ):
            if field_name == "commencement_in_force":
                if status not in {"yes", "not_applicable"}:
                    blocked.append(field_name)
                continue
            if status != "yes":
                blocked.append(field_name)
        return tuple(blocked)

    @property
    def is_email_safe(self) -> bool:
        return not self.blocking_gate_names

    def to_dict(self) -> CurrentTextVerificationMatrixWire:
        return {
            "current_body_text_contains_target_phrase": self.current_body_text_contains_target_phrase,
            "current_status_page_check": self.current_status_page_check,
            "source_explicitly_omits_or_repeals_same_text": (
                self.source_explicitly_omits_or_repeals_same_text
            ),
            "commencement_in_force": self.commencement_in_force,
            "same_territorial_extent": self.same_territorial_extent,
            "no_later_reinsertion_revival_or_replacement_found": (
                self.no_later_reinsertion_revival_or_replacement_found
            ),
            "target_phrase_in_operative_text_not_commentary": (
                self.target_phrase_in_operative_text_not_commentary
            ),
            "blocking_gate_names": list(self.blocking_gate_names),
            "is_email_safe": self.is_email_safe,
            "detail": _wire_mapping(
                self.detail,
                path="CurrentTextVerificationMatrix.detail",
            ),
        }


def current_text_verification_matrix_from_mapping(
    matrix: Mapping[str, JsonValue],
) -> CurrentTextVerificationMatrix:
    """Build a typed current-text verification matrix from report rows."""

    detail_raw = matrix.get("detail")
    detail = require_string_key_mapping(
        {} if detail_raw is None else detail_raw,
        owner="CurrentTextVerificationMatrix",
        field_name="detail",
        rule_id=CURRENT_TEXT_VERIFICATION_DETAIL_RULE_ID,
    )
    return CurrentTextVerificationMatrix(
        current_body_text_contains_target_phrase=(
            matrix.get("current_body_text_contains_target_phrase") or "unknown"
        ),
        current_status_page_check=(
            matrix.get("current_status_page_check") or "unknown"
        ),
        source_explicitly_omits_or_repeals_same_text=(
            matrix.get("source_explicitly_omits_or_repeals_same_text") or "unknown"
        ),
        commencement_in_force=matrix.get("commencement_in_force") or "unknown",
        same_territorial_extent=matrix.get("same_territorial_extent") or "unknown",
        no_later_reinsertion_revival_or_replacement_found=(
            matrix.get("no_later_reinsertion_revival_or_replacement_found")
            or "unknown"
        ),
        target_phrase_in_operative_text_not_commentary=(
            matrix.get("target_phrase_in_operative_text_not_commentary") or "unknown"
        ),
        detail=detail,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VerifyIssue:
    """Shared verification issue shape."""

    code: str
    message: str
    stage: str = ""
    severity: VerifySeverity = "error"
    context: str = ""
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        _require_field(self.code, "VerifyIssue.code")
        _require_field(self.message, "VerifyIssue.message")
        if self.severity not in VERIFY_SEVERITIES:
            raise ValueError(f"VerifyIssue.severity must be one of {sorted(VERIFY_SEVERITIES)}")
        detail = require_string_key_mapping(
            self.detail,
            owner="VerifyIssue",
            field_name="detail",
            rule_id=VERIFY_ISSUE_DETAIL_RULE_ID,
        )
        object.__setattr__(self, "detail", freeze_mapping(detail))

    def to_dict(self) -> VerifyIssueWire:
        return {
            "code": self.code,
            "message": self.message,
            "stage": self.stage,
            "severity": self.severity,
            "context": self.context,
            "detail": _wire_mapping(self.detail, path="VerifyIssue.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DivergenceRecord:
    """Shared divergence row shape for replay-vs-oracle style comparisons."""

    address: str
    kind: str
    replay_text: str = ""
    oracle_text: str = ""
    score: float | None = None
    touched: bool | None = None
    source_signal: str = ""
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        _require_field(self.address, "DivergenceRecord.address")
        _require_field(self.kind, "DivergenceRecord.kind")
        if self.score is not None and not 0 <= self.score <= 1:
            raise ValueError("DivergenceRecord.score must be between 0 and 1")
        detail = require_string_key_mapping(
            self.detail,
            owner="DivergenceRecord",
            field_name="detail",
            rule_id=DIVERGENCE_RECORD_DETAIL_RULE_ID,
        )
        object.__setattr__(self, "detail", freeze_mapping(detail))

    def to_dict(self) -> DivergenceRecordWire:
        return {
            "address": self.address,
            "kind": self.kind,
            "replay_text": self.replay_text,
            "oracle_text": self.oracle_text,
            "score": self.score,
            "touched": self.touched,
            "source_signal": self.source_signal,
            "detail": _wire_mapping(self.detail, path="DivergenceRecord.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FilteredDivergenceRecord:
    """A divergence intentionally removed from the primary mismatch lane."""

    divergence: JsonValue
    rule_id: str
    reason: str

    def __post_init__(self) -> None:
        _require_field(self.rule_id, "FilteredDivergenceRecord.rule_id")
        _require_field(self.reason, "FilteredDivergenceRecord.reason")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DivergencePartition:
    """Primary divergences plus filtered divergences with explicit rule IDs."""

    primary: tuple[JsonValue, ...]
    filtered: tuple[FilteredDivergenceRecord, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "primary", tuple(self.primary))
        filtered = tuple(self.filtered)
        if not all(isinstance(record, FilteredDivergenceRecord) for record in filtered):
            raise ValueError("DivergencePartition.filtered must contain FilteredDivergenceRecord records")
        object.__setattr__(self, "filtered", filtered)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CoverageAttribution:
    """Shared summary of touched/untouched divergence attribution."""

    touched_path_count: int = 0
    touched_source_count: int = 0
    touched_op_count: int = 0
    touched_divergence_count: int = 0
    untouched_divergence_count: int = 0
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        count_fields = (
            ("touched_path_count", self.touched_path_count),
            ("touched_source_count", self.touched_source_count),
            ("touched_op_count", self.touched_op_count),
            ("touched_divergence_count", self.touched_divergence_count),
            ("untouched_divergence_count", self.untouched_divergence_count),
        )
        for field_name, value in count_fields:
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"CoverageAttribution.{field_name} must be an integer")
            if value < 0:
                raise ValueError(f"CoverageAttribution.{field_name} must be non-negative")
        detail = require_string_key_mapping(
            self.detail,
            owner="CoverageAttribution",
            field_name="detail",
            rule_id=COVERAGE_ATTRIBUTION_DETAIL_RULE_ID,
        )
        object.__setattr__(self, "detail", freeze_mapping(detail))

    def to_dict(self) -> CoverageAttributionWire:
        return {
            "touched_path_count": self.touched_path_count,
            "touched_source_count": self.touched_source_count,
            "touched_op_count": self.touched_op_count,
            "touched_divergence_count": self.touched_divergence_count,
            "untouched_divergence_count": self.untouched_divergence_count,
            "detail": _wire_mapping(self.detail, path="CoverageAttribution.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VerifySummary:
    """Shared top-level verification result shape."""

    jurisdiction: str
    base_id: str
    as_of: str = ""
    verify_status: str = "ok"
    error: str | None = None
    consistent: bool | None = None
    issue_count: int = 0
    divergence_count: int = 0
    op_count: int = 0
    source_signal: str = ""
    issues: tuple[VerifyIssue, ...] = ()
    divergences: tuple[DivergenceRecord, ...] = ()
    coverage: CoverageAttribution | None = None
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        _require_field(self.jurisdiction, "VerifySummary.jurisdiction")
        _require_field(self.base_id, "VerifySummary.base_id")
        _require_field(self.verify_status, "VerifySummary.verify_status")
        for field_name, value in (
            ("issue_count", self.issue_count),
            ("divergence_count", self.divergence_count),
            ("op_count", self.op_count),
        ):
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"VerifySummary.{field_name} must be an integer")
            if value < 0:
                raise ValueError(f"VerifySummary.{field_name} must be non-negative")
        if self.error is not None and not isinstance(self.error, str):
            raise ValueError("VerifySummary.error must be a string or None")
        if self.consistent is not None and not isinstance(self.consistent, bool):
            raise ValueError("VerifySummary.consistent must be a bool or None")
        issues = tuple(self.issues)
        if not all(isinstance(issue, VerifyIssue) for issue in issues):
            raise ValueError("VerifySummary.issues must contain VerifyIssue records")
        object.__setattr__(self, "issues", issues)
        divergences = tuple(self.divergences)
        if not all(isinstance(divergence, DivergenceRecord) for divergence in divergences):
            raise ValueError("VerifySummary.divergences must contain DivergenceRecord records")
        object.__setattr__(self, "divergences", divergences)
        if self.issue_count and self.issue_count != len(issues):
            raise ValueError("VerifySummary.issue_count must match emitted issues when non-zero")
        if self.divergence_count and self.divergence_count != len(divergences):
            raise ValueError(
                "VerifySummary.divergence_count must match emitted divergences when non-zero"
            )
        if self.consistent is True and divergences:
            raise ValueError("VerifySummary.consistent=True cannot carry divergences")
        if self.coverage is not None and not isinstance(self.coverage, CoverageAttribution):
            raise ValueError("VerifySummary.coverage must be a CoverageAttribution")
        detail = require_string_key_mapping(
            self.detail,
            owner="VerifySummary",
            field_name="detail",
            rule_id=VERIFY_SUMMARY_DETAIL_RULE_ID,
        )
        object.__setattr__(self, "detail", freeze_mapping(detail))

    def to_dict(self) -> VerifySummaryWire:
        return {
            "jurisdiction": self.jurisdiction,
            "base_id": self.base_id,
            "as_of": self.as_of,
            "verify_status": self.verify_status,
            "error": self.error,
            "consistent": self.consistent,
            "issue_count": self.issue_count,
            "divergence_count": self.divergence_count,
            "op_count": self.op_count,
            "source_signal": self.source_signal,
            "issues": [issue.to_dict() for issue in self.issues],
            "divergences": [divergence.to_dict() for divergence in self.divergences],
            "coverage": (
                self.coverage.to_dict() if self.coverage is not None else None
            ),
            "detail": _wire_mapping(self.detail, path="VerifySummary.detail"),
        }


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


def _require_field(value: str, name: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value.strip():
        raise ValueError(f"{name} must be non-empty")


def _current_text_gate_status(field_name: str, value: JsonValue) -> CurrentTextGateStatus:
    if not isinstance(value, str):
        raise TypeError(f"CurrentTextVerificationMatrix.{field_name} must be a string")
    text = value.strip()
    if text == "n/a":
        text = "not_applicable"
    if text not in CURRENT_TEXT_GATE_STATUSES:
        raise ValueError(
            f"CurrentTextVerificationMatrix.{field_name} must be one of "
            f"{sorted(CURRENT_TEXT_GATE_STATUSES)}"
        )
    return text
