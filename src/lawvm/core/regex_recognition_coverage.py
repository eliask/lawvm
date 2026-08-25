"""Typed coverage rows for regex-backed recognizers.

These rows answer a narrow question: which source spans did a regex recognizer
claim, and did it skip any intervening text that is not owned by the rule?
They are passive evidence. They do not authorize replay.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Literal, TypedDict
from collections.abc import Iterable, Mapping, Sequence

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.projection_rows import require_typed_rows
from lawvm.substrate.canonical_json import JsonValue

RegexRecognitionCoverageStatus = Literal[
    "fully_classified",
    "unclassified_gap",
    "no_match",
]

REGEX_RECOGNITION_FULLY_CLASSIFIED: RegexRecognitionCoverageStatus = "fully_classified"
REGEX_RECOGNITION_UNCLASSIFIED_GAP: RegexRecognitionCoverageStatus = "unclassified_gap"
REGEX_RECOGNITION_NO_MATCH: RegexRecognitionCoverageStatus = "no_match"

_VALID_STATUSES = frozenset(
    {
        REGEX_RECOGNITION_FULLY_CLASSIFIED,
        REGEX_RECOGNITION_UNCLASSIFIED_GAP,
        REGEX_RECOGNITION_NO_MATCH,
    }
)
_STATUS_BY_VALUE: dict[str, RegexRecognitionCoverageStatus] = {
    REGEX_RECOGNITION_FULLY_CLASSIFIED: REGEX_RECOGNITION_FULLY_CLASSIFIED,
    REGEX_RECOGNITION_UNCLASSIFIED_GAP: REGEX_RECOGNITION_UNCLASSIFIED_GAP,
    REGEX_RECOGNITION_NO_MATCH: REGEX_RECOGNITION_NO_MATCH,
}


def _require_coverage_status(value: str) -> RegexRecognitionCoverageStatus:
    try:
        return _STATUS_BY_VALUE[value]
    except KeyError as exc:
        raise ValueError(
            "RegexRecognitionCoverage.coverage_status must be one of "
            f"{sorted(_VALID_STATUSES)}"
        ) from exc
_REGEX_RECOGNITION_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "regex_match_as_complete_parse",
    "bounded_wildcard_as_semantic_proof",
    "regex_coverage_as_replay_authorization",
)


class RegexRecognitionCoverageWire(TypedDict):
    """Stable wire shape for one coverage row.

    ``semantic_slots`` and ``detail`` are intentionally open *wire mappings*:
    their keys vary by recognizer family, while ``to_dict`` still validates
    every nested value through :func:`to_wire_jsonable` before it crosses this
    boundary.  The explicit row carrier keeps that runtime-closed metadata
    distinct from an untyped public ``dict[str, JsonValue]`` return.
    """

    coverage_id: str
    jurisdiction: str
    recognizer_id: str
    owner_phase: str
    source_artifact_id: str
    source_text_hash: str
    matched_span: list[int]
    coverage_status: RegexRecognitionCoverageStatus
    semantic_slots: dict[str, JsonValue]
    ignored_spans: list[dict[str, JsonValue]]
    required_proofs: list[str]
    safe_default: str
    forbidden_shortcuts: list[str]
    detail: dict[str, JsonValue]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RegexRecognitionCoverage:
    """Passive coverage certificate for one regex recognizer match."""

    coverage_id: str
    jurisdiction: str
    recognizer_id: str
    owner_phase: str
    source_artifact_id: str
    source_text_hash: str
    matched_span: tuple[int, int]
    coverage_status: RegexRecognitionCoverageStatus
    semantic_slots: Mapping[str, JsonValue] = field(default_factory=FrozenDict)
    ignored_spans: tuple[Mapping[str, JsonValue], ...] = ()
    required_proofs: tuple[str, ...] = ()
    safe_default: str = "treat_regex_recognition_as_parse_evidence_not_replay_authority"
    forbidden_shortcuts: tuple[str, ...] = _REGEX_RECOGNITION_FORBIDDEN_SHORTCUTS
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "coverage_id",
            _required_string("coverage_id", self.coverage_id),
        )
        object.__setattr__(
            self,
            "jurisdiction",
            _required_string("jurisdiction", self.jurisdiction),
        )
        object.__setattr__(
            self,
            "recognizer_id",
            _required_string("recognizer_id", self.recognizer_id),
        )
        object.__setattr__(
            self,
            "owner_phase",
            _required_string("owner_phase", self.owner_phase),
        )
        object.__setattr__(
            self,
            "source_text_hash",
            _required_string("source_text_hash", self.source_text_hash),
        )
        object.__setattr__(
            self,
            "coverage_status",
            _required_string("coverage_status", self.coverage_status),
        )
        object.__setattr__(
            self,
            "source_artifact_id",
            _optional_string("source_artifact_id", self.source_artifact_id),
        )
        if self.coverage_status not in _VALID_STATUSES:
            raise ValueError(
                "RegexRecognitionCoverage.coverage_status must be one of "
                f"{sorted(_VALID_STATUSES)}"
            )
        matched_span = _ordered_span("matched_span", self.matched_span)
        object.__setattr__(self, "matched_span", matched_span)
        if not isinstance(self.semantic_slots, Mapping):
            raise ValueError("RegexRecognitionCoverage.semantic_slots must be a mapping")
        object.__setattr__(
            self,
            "semantic_slots",
            freeze_mapping(
                self.semantic_slots,
                path="RegexRecognitionCoverage.semantic_slots",
            ),
        )
        if not isinstance(self.ignored_spans, tuple):
            raise TypeError("RegexRecognitionCoverage.ignored_spans must be a tuple")
        ignored_spans = _validated_ignored_span_rows(self.ignored_spans, matched_span)
        object.__setattr__(
            self,
            "ignored_spans",
            tuple(
                freeze_mapping(
                    row,
                    path=f"RegexRecognitionCoverage.ignored_spans[{index}]",
                )
                for index, row in enumerate(ignored_spans)
            ),
        )
        required_proofs = _string_tuple("required_proofs", self.required_proofs)
        _validate_gap_status(
            coverage_status=self.coverage_status,
            ignored_spans=ignored_spans,
            required_proofs=required_proofs,
        )
        object.__setattr__(self, "required_proofs", required_proofs)
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple("forbidden_shortcuts", self.forbidden_shortcuts),
        )
        object.__setattr__(
            self,
            "safe_default",
            _required_string("safe_default", self.safe_default),
        )
        if not self.forbidden_shortcuts:
            raise ValueError("RegexRecognitionCoverage.forbidden_shortcuts is required")
        object.__setattr__(
            self,
            "detail",
            freeze_mapping(
                self.detail,
                path="RegexRecognitionCoverage.detail",
            ),
        )

    def to_dict(self) -> RegexRecognitionCoverageWire:
        return {
            "coverage_id": self.coverage_id,
            "jurisdiction": self.jurisdiction,
            "recognizer_id": self.recognizer_id,
            "owner_phase": self.owner_phase,
            "source_artifact_id": self.source_artifact_id,
            "source_text_hash": self.source_text_hash,
            "matched_span": list(self.matched_span),
            "coverage_status": self.coverage_status,
            "semantic_slots": _wire_mapping(
                self.semantic_slots,
                path="RegexRecognitionCoverage.semantic_slots",
            ),
            "ignored_spans": [
                _wire_mapping(row, path=f"RegexRecognitionCoverage.ignored_spans[{index}]")
                for index, row in enumerate(self.ignored_spans)
            ],
            "required_proofs": list(self.required_proofs),
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": _wire_mapping(
                self.detail,
                path="RegexRecognitionCoverage.detail",
            ),
        }


def regex_recognition_coverage_evidence_report(
    coverage_rows: (
        RegexRecognitionCoverage
        | Mapping[str, JsonValue]
        | tuple[RegexRecognitionCoverage | Mapping[str, JsonValue], ...]
    ),
    *,
    jurisdiction: str,
    report_kind: str = "regex_recognition_coverage",
) -> EvidenceSurfaceReport:
    rows = tuple(_coverage_mapping(row) for row in _coverage_sequence(coverage_rows))
    status_counts = _counts(str(row.get("coverage_status") or "") for row in rows)
    recognizer_counts = _counts(str(row.get("recognizer_id") or "") for row in rows)
    unclassified_gap_count = status_counts.get(REGEX_RECOGNITION_UNCLASSIFIED_GAP) or 0
    summary = {
        "regex_recognition_coverage_count": len(rows),
        "coverage_status_counts": status_counts,
        "recognizer_counts": recognizer_counts,
        "unclassified_gap_count": unclassified_gap_count,
        "claim_flags": {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction,
        report_kind=report_kind,
        schema="lawvm.regex_recognition_coverage.v1",
        truth_claim="regex recognizer span coverage rows",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=tuple(_coverage_report_row(row) for row in rows),
        detail={
            "safe_default": "treat_regex_coverage_as_parse_diagnostics_not_replay_authority",
            "forbidden_shortcuts": _REGEX_RECOGNITION_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("regex_recognition_coverage",),
        },
    )


def regex_source_text_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _coverage_sequence(
    value: (
        RegexRecognitionCoverage
        | Mapping[str, JsonValue]
        | tuple[RegexRecognitionCoverage | Mapping[str, JsonValue], ...]
    ),
) -> tuple[RegexRecognitionCoverage | Mapping[str, JsonValue], ...]:
    return require_typed_rows(
        value,
        owner="RegexRecognitionCoverage",
        field_name="coverage_rows",
        row_types=(RegexRecognitionCoverage,),
        row_description="coverage row",
    )


def _coverage_mapping(value: RegexRecognitionCoverage | Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    if isinstance(value, RegexRecognitionCoverage):
        return value.to_dict()
    row = dict(value)
    return RegexRecognitionCoverage(
        coverage_id=_required_string("coverage_id", row.get("coverage_id")),
        jurisdiction=_required_string("jurisdiction", row.get("jurisdiction")),
        recognizer_id=_required_string("recognizer_id", row.get("recognizer_id")),
        owner_phase=_required_string("owner_phase", row.get("owner_phase")),
        source_artifact_id=_mapping_optional_string(
            "source_artifact_id",
            row.get("source_artifact_id"),
        ),
        source_text_hash=_required_string("source_text_hash", row.get("source_text_hash")),
        matched_span=_span_tuple(row.get("matched_span")),
        coverage_status=_coverage_status(row.get("coverage_status")),
        semantic_slots=_mapping("semantic_slots", row.get("semantic_slots")),
        ignored_spans=_mapping_sequence("ignored_spans", row.get("ignored_spans")),
        required_proofs=_mapping_string_tuple(
            "required_proofs",
            row.get("required_proofs"),
        ),
        safe_default=_required_string("safe_default", row.get("safe_default")),
        forbidden_shortcuts=_mapping_string_tuple(
            "forbidden_shortcuts",
            row.get("forbidden_shortcuts"),
        ),
        detail=_mapping("detail", row.get("detail")),
    ).to_dict()


def _coverage_status(value: JsonValue | None) -> RegexRecognitionCoverageStatus:
    text = _required_string("coverage_status", value)
    return _require_coverage_status(text)


def _coverage_report_row(row: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    return {
        "surface": "regex_recognition_coverage",
        "row_id": str(row.get("coverage_id") or ""),
        "coverage_ref": str(row.get("coverage_id") or ""),
        "recognizer_id": str(row.get("recognizer_id") or ""),
        "row_status": str(row.get("coverage_status") or ""),
        "coverage_status": str(row.get("coverage_status") or ""),
        "owner_phase": str(row.get("owner_phase") or ""),
        "source_artifact_id": str(row.get("source_artifact_id") or ""),
        "matched_span": _ordered_span("matched_span", row.get("matched_span")),
        "source_text_hash": str(row.get("source_text_hash") or ""),
        "semantic_slots": _mapping("semantic_slots", row.get("semantic_slots")),
        "ignored_spans": _mapping_sequence("ignored_spans", row.get("ignored_spans")),
        "required_proofs": tuple(
            str(item)
            for item in _sequence(
                row.get("required_proofs"),
                field_name="required_proofs",
            )
        ),
        "safe_default": str(row.get("safe_default") or ""),
        "forbidden_shortcuts": tuple(
            dict.fromkeys(
                (
                    *tuple(
                        str(item)
                        for item in _sequence(
                            row.get("forbidden_shortcuts"),
                            field_name="forbidden_shortcuts",
                        )
                    ),
                    *_REGEX_RECOGNITION_FORBIDDEN_SHORTCUTS,
                )
            )
        ),
        "detail": _mapping("detail", row.get("detail")),
    }


def _span_tuple(value: JsonValue | None) -> tuple[int, int]:
    return _ordered_span("matched_span", value)


def _ordered_span(field_name: str, value: JsonValue | None) -> tuple[int, int]:
    seq = _sequence(value, field_name=field_name)
    if len(seq) != 2:
        raise ValueError(f"RegexRecognitionCoverage.{field_name} must contain exactly two offsets")
    start = _offset(f"{field_name}[0]", seq[0])
    end = _offset(f"{field_name}[1]", seq[1])
    if end < start:
        raise ValueError(
            f"RegexRecognitionCoverage.{field_name} must be ordered non-negative offsets"
        )
    return (start, end)


def _offset(field_name: str, value: JsonValue | None) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"RegexRecognitionCoverage.{field_name} must be an integer offset")
    if value < 0:
        raise ValueError(f"RegexRecognitionCoverage.{field_name} must be non-negative")
    return value


def _validated_ignored_span_rows(
    rows: JsonValue | Sequence[Mapping[str, JsonValue]] | None,
    matched_span: tuple[int, int],
) -> tuple[Mapping[str, JsonValue], ...]:
    validated: list[Mapping[str, JsonValue]] = []
    if rows is None:
        return ()
    if not isinstance(rows, (list, tuple)):
        raise TypeError("RegexRecognitionCoverage.ignored_spans must be a sequence")
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("RegexRecognitionCoverage.ignored_spans rows must be mappings")
        normalized = dict(row)
        if "span" in normalized and normalized["span"] is not None:
            ignored_span = _ordered_span("ignored_spans[].span", normalized["span"])
            if ignored_span[0] < matched_span[0] or ignored_span[1] > matched_span[1]:
                raise ValueError(
                    "RegexRecognitionCoverage.ignored_spans must stay within matched_span"
                )
            normalized["span"] = ignored_span
        validated.append(normalized)
    return tuple(validated)


def _validate_gap_status(
    *,
    coverage_status: RegexRecognitionCoverageStatus,
    ignored_spans: tuple[Mapping[str, JsonValue], ...],
    required_proofs: tuple[str, ...],
) -> None:
    meaning_gap_count = sum(1 for row in ignored_spans if _ignored_span_needs_proof(row))
    if coverage_status == REGEX_RECOGNITION_FULLY_CLASSIFIED and meaning_gap_count:
        raise ValueError(
            "RegexRecognitionCoverage.coverage_status cannot be fully_classified "
            "when ignored_spans contain unclassified or meaning-altering text"
        )
    if coverage_status == REGEX_RECOGNITION_UNCLASSIFIED_GAP and not meaning_gap_count:
        raise ValueError(
            "RegexRecognitionCoverage.coverage_status unclassified_gap requires "
            "an unclassified or meaning-altering ignored span"
        )
    if (
        coverage_status == REGEX_RECOGNITION_UNCLASSIFIED_GAP
        and "regex_skipped_span_classification" not in required_proofs
    ):
        raise ValueError(
            "RegexRecognitionCoverage.required_proofs must include "
            "regex_skipped_span_classification for unclassified_gap rows"
        )


def _ignored_span_needs_proof(row: Mapping[str, JsonValue]) -> bool:
    classification = row.get("classification")
    if classification is not None and not isinstance(classification, str):
        raise TypeError(
            "RegexRecognitionCoverage.ignored_spans[].classification must be a string"
        )
    could_alter_meaning = row.get("could_alter_meaning")
    if could_alter_meaning is not None and not isinstance(could_alter_meaning, bool):
        raise TypeError(
            "RegexRecognitionCoverage.ignored_spans[].could_alter_meaning must be boolean"
        )
    return (
        classification == "unclassified"
        or could_alter_meaning is True
    )


def _sequence(value: JsonValue | None, *, field_name: str) -> tuple[JsonValue, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise TypeError(
            f"RegexRecognitionCoverage.{field_name} must be a list/tuple"
        )
    return tuple(value)


def _mapping(field_name: str, value: JsonValue | None) -> Mapping[str, JsonValue]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise TypeError(f"RegexRecognitionCoverage.{field_name} must be a mapping")
    return value


def _mapping_sequence(field_name: str, value: JsonValue | None) -> tuple[Mapping[str, JsonValue], ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise TypeError(
            f"RegexRecognitionCoverage.{field_name} must be a list/tuple of mappings"
        )
    rows: list[Mapping[str, JsonValue]] = []
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            raise TypeError(
                f"RegexRecognitionCoverage.{field_name}[{index}] must be a mapping"
            )
        rows.append(item)
    return tuple(rows)


def _mapping_optional_string(field_name: str, value: JsonValue | None) -> str:
    if value is None:
        return ""
    return _optional_string(field_name, value)


def _strict_mapping_string_tuple(field_name: str, value: JsonValue | None) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise TypeError(
            f"RegexRecognitionCoverage.{field_name} must be a list/tuple of strings"
        )
    normalized: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise TypeError(
                f"RegexRecognitionCoverage.{field_name}[{index}] must be a string"
            )
        text = item.strip()
        if not text:
            raise ValueError(
                f"RegexRecognitionCoverage.{field_name}[{index}] must be non-empty"
            )
        normalized.append(text)
    return tuple(normalized)


def _required_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"RegexRecognitionCoverage.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"RegexRecognitionCoverage.{field_name} is required")
    return text


def _optional_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"RegexRecognitionCoverage.{field_name} must be a string")
    return value


def _string_tuple(field_name: str, value: JsonValue | None) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, tuple):
        raise TypeError(f"RegexRecognitionCoverage.{field_name} must be a tuple of strings")
    if not all(isinstance(item, str) for item in value):
        raise TypeError(f"RegexRecognitionCoverage.{field_name} must contain strings")
    return value


def _mapping_string_tuple(field_name: str, value: JsonValue | None) -> tuple[str, ...]:
    """Validate report-wire sequences before constructing the typed carrier."""
    return _strict_mapping_string_tuple(field_name, value)


def _counts(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        if value:
            counts[value] = (counts[value] if value in counts else 0) + 1
    return dict(sorted(counts.items()))


def _wire_mapping(value: Mapping[str, JsonValue] | JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project coverage metadata through the exact public/storage wire waist."""

    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
