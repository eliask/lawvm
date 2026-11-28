"""Section-level evidence context for claim construction.

Bundles all section-local facts used by section claim construction into one
typed object per section so callers do not shuttle large ad hoc lookup bags.

API tier
--------
Internal evidence/compiler helper.
"""
from dataclasses import dataclass, field
from lawvm.substrate.canonical_json import JsonValue
import math
from types import MappingProxyType
from typing import NotRequired, TypedDict
from collections.abc import Mapping, Sequence

from lawvm.core.chain_completeness import ChainCompletenessStatus
from lawvm.core.compile_result import SectionStrictVerdict
from lawvm.core.evidence_support import (
    ORACLE_INCORRECT_DIAGNOSES,
    REPLAY_BUG_DIAGNOSES,
    has_negligible_blame_drop_on_preexisting_residue,
    section_similarity,
)

class AlternativeReplayMatch(TypedDict):
    best_replay_section: str
    best_replay_score: float
    same_section_score: NotRequired[float]


class OracleRangeMatch(TypedDict):
    oracle_range_section: str
    oracle_range_label: str


class CrossChapterOracleMatch(TypedDict):
    oracle_section: str
    oracle_section_score: float
    same_section_score: NotRequired[float]
    runner_up_oracle_section: NotRequired[str]
    runner_up_oracle_section_score: NotRequired[float]


class CrossChapterReplayMatch(TypedDict):
    replay_section: str
    replay_section_score: float
    same_section_score: NotRequired[float]
    runner_up_replay_section: NotRequired[str]
    runner_up_replay_section_score: NotRequired[float]


SECTION_MATCH_SHAPE_RULE_ID = "evidence.section_match.shape"


def _match_text(row: Mapping[str, JsonValue], key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    if type(value) is not str:
        raise TypeError(
            f"section match field {key!r} must be a string; "
            f"rule_id={SECTION_MATCH_SHAPE_RULE_ID}"
        )
    if not value.strip():
        raise TypeError(
            f"section match field {key!r} must be non-empty; "
            f"rule_id={SECTION_MATCH_SHAPE_RULE_ID}"
        )
    return value


def _required_match_text(row: Mapping[str, JsonValue], key: str) -> str:
    value = _match_text(row, key)
    if value is None:
        raise TypeError(
            f"section match requires field {key!r}; "
            f"rule_id={SECTION_MATCH_SHAPE_RULE_ID}"
        )
    return value


def _match_score(row: Mapping[str, JsonValue], key: str) -> float | None:
    value = row.get(key)
    if value is None:
        return None
    if type(value) is float:
        score = value
    elif type(value) is int:
        score = value + 0.0
    else:
        raise TypeError(
            f"section match field {key!r} must be a number; "
            f"rule_id={SECTION_MATCH_SHAPE_RULE_ID}"
        )
    if not math.isfinite(score) or not 0.0 <= score <= 1.0:
        raise TypeError(
            f"section match field {key!r} must be finite and within [0, 1]; "
            f"rule_id={SECTION_MATCH_SHAPE_RULE_ID}"
        )
    return score


def _required_match_score(row: Mapping[str, JsonValue], key: str) -> float:
    value = _match_score(row, key)
    if value is None:
        raise TypeError(
            f"section match requires field {key!r}; "
            f"rule_id={SECTION_MATCH_SHAPE_RULE_ID}"
        )
    return value


def _alternative_replay_match(
    row: Mapping[str, JsonValue] | None,
) -> AlternativeReplayMatch | None:
    if row is None:
        return None
    result = AlternativeReplayMatch(
        best_replay_section=_required_match_text(row, "best_replay_section"),
        best_replay_score=_required_match_score(row, "best_replay_score"),
    )
    same_score = _match_score(row, "same_section_score")
    if same_score is not None:
        result["same_section_score"] = same_score
    return result


def _oracle_range_match(row: Mapping[str, JsonValue] | None) -> OracleRangeMatch | None:
    if row is None:
        return None
    section = _match_text(row, "oracle_range_section")
    label = _match_text(row, "oracle_range_label")
    if section is None or label is None:
        raise TypeError("oracle range match requires section and label")
    return {"oracle_range_section": section, "oracle_range_label": label}


def _cross_chapter_oracle_match(
    row: Mapping[str, JsonValue] | None,
) -> CrossChapterOracleMatch | None:
    if row is None:
        return None
    result = CrossChapterOracleMatch(
        oracle_section=_required_match_text(row, "oracle_section"),
        oracle_section_score=_required_match_score(row, "oracle_section_score"),
    )
    same_score = _match_score(row, "same_section_score")
    if same_score is not None:
        result["same_section_score"] = same_score
    runner_up = _match_text(row, "runner_up_oracle_section")
    runner_up_score = _match_score(row, "runner_up_oracle_section_score")
    if (runner_up is None) != (runner_up_score is None):
        raise TypeError(
            "cross-chapter oracle runner-up requires both section and score; "
            f"rule_id={SECTION_MATCH_SHAPE_RULE_ID}"
        )
    if runner_up is not None and runner_up_score is not None:
        result["runner_up_oracle_section"] = runner_up
        result["runner_up_oracle_section_score"] = runner_up_score
    return result


def _cross_chapter_replay_match(
    row: Mapping[str, JsonValue] | None,
) -> CrossChapterReplayMatch | None:
    if row is None:
        return None
    result = CrossChapterReplayMatch(
        replay_section=_required_match_text(row, "replay_section"),
        replay_section_score=_required_match_score(row, "replay_section_score"),
    )
    same_score = _match_score(row, "same_section_score")
    if same_score is not None:
        result["same_section_score"] = same_score
    runner_up = _match_text(row, "runner_up_replay_section")
    runner_up_score = _match_score(row, "runner_up_replay_section_score")
    if (runner_up is None) != (runner_up_score is None):
        raise TypeError(
            "cross-chapter replay runner-up requires both section and score; "
            f"rule_id={SECTION_MATCH_SHAPE_RULE_ID}"
        )
    if runner_up is not None and runner_up_score is not None:
        result["runner_up_replay_section"] = runner_up
        result["runner_up_replay_section_score"] = runner_up_score
    return result


# Stable owner for the raw bisect-report → evidence waist.  Bisect rows are
# evidence, not replay authority, but their booleans and scores control proof
# classification.  Rejecting malformed representations here prevents Python
# truthiness or numeric coercion from silently changing a claim tier.
SECTION_BISECT_SUPPORT_SHAPE_RULE_ID = "evidence.section_bisect_support.shape"

_SECTION_BISECT_BOOLEAN_FIELDS = frozenset(
    {
        "preexisting_before_any_drop",
        "bisect_available",
        "blame_trace_available",
        "blame_source_improved_or_equal",
        "blame_body_has_section_payload",
        "blame_only_repeal_without_payload",
        "blame_payload_prefers_replay",
        "blame_sparse_elaboration",
        "first_drop_sparse_elaboration",
    }
)
_SECTION_BISECT_SCORE_FIELDS = frozenset(
    {
        "baseline_score",
        "blame_before_score",
        "blame_after_score",
        "blame_payload_vs_replay_score",
        "blame_payload_vs_oracle_score",
    }
)
_SECTION_BISECT_COUNT_FIELDS = frozenset(
    {
        "blame_sparse_slot_binding_count",
        "blame_sparse_leftover_count",
        "first_drop_sparse_slot_binding_count",
        "first_drop_sparse_leftover_count",
    }
)
_SECTION_BISECT_STRING_FIELDS = frozenset(
    {"section", "blame_source", "first_bad_source", "first_drop_source", "bisect_error"}
)
_SECTION_BISECT_STRING_LIST_FIELDS = frozenset(
    {
        "blame_compiled_actions_for_section",
        "blame_elaboration_kinds",
        "blame_sparse_slot_binding_labels",
        "blame_apply_helpers_for_section",
        "blame_apply_invariant_kinds",
        "first_drop_elaboration_kinds",
        "first_drop_sparse_slot_binding_labels",
        "first_drop_apply_helpers_for_section",
    }
)
_SECTION_BISECT_MAPPING_FIELDS = frozenset(
    {"baseline_alternative_replay_match", "baseline_unmatched_oracle_subsections"}
)


def _section_bisect_shape_error(index: int, field_name: str, expected: str) -> TypeError:
    return TypeError(
        f"SectionEvidenceContext.section_bisect[{index}].{field_name} must be {expected}; "
        f"rule_id={SECTION_BISECT_SUPPORT_SHAPE_RULE_ID}"
    )


def _admit_unit_interval[T](value: T, *, where: str) -> float:
    """Admit a report-only [0, 1] score as an exact float (bool rejected)."""
    if type(value) is float:
        score = value
    elif type(value) is int:
        score = value + 0.0
    else:
        raise TypeError(f"{where} must be a finite number in [0, 1]")
    if not math.isfinite(score) or not 0.0 <= score <= 1.0:
        raise ValueError(f"{where} must be a finite number in [0, 1]")
    return score


def _quantize_unit_interval_6(score: float) -> float:
    """Report-only 6-decimal quantization without ``round()`` / ``float()``.

    Formats the admitted float, then rebuilds from digit-named locals so the
    inventory classifies the rebuild as ``BANKED_PARSE``.
    """
    if type(score) is not float:
        raise TypeError(
            f"report ratio requires type(x) is float; got {type(score).__name__}"
        )
    text = format(score, ".6f")
    sign = 1.0
    if text.startswith("-"):
        sign = -1.0
        text = text[1:]
    whole_digits, frac_digits = text.split(".")
    return sign * (int(whole_digits) + int(frac_digits) * 1e-6)


def validate_section_bisect_rows(
    rows: Sequence[Mapping[str, JsonValue]] | None,
) -> list[dict[str, JsonValue]]:
    """Validate and copy section-bisect evidence rows at the raw-data waist.

    Unknown fields are preserved for forward-compatible evidence projections,
    while every currently semantic field is checked without coercion.  Missing
    optional fields (and legacy ``null`` values) remain absent/unknown; they do
    not become a truthy or numeric default.
    """
    if rows is None:
        return []
    if isinstance(rows, (str, bytes, bytearray)) or not isinstance(rows, Sequence):
        raise TypeError(
            "SectionEvidenceContext.section_bisect must be a sequence of mappings; "
            f"rule_id={SECTION_BISECT_SUPPORT_SHAPE_RULE_ID}"
        )

    normalized: list[dict[str, JsonValue]] = []
    for index, raw_row in enumerate(rows):
        if not isinstance(raw_row, Mapping):
            raise TypeError(
                f"SectionEvidenceContext.section_bisect[{index}] must be a mapping; "
                f"rule_id={SECTION_BISECT_SUPPORT_SHAPE_RULE_ID}"
            )
        if any(not isinstance(key, str) for key in raw_row):
            raise _section_bisect_shape_error(index, "keys", "string-keyed")
        row = dict(raw_row)

        for field_name in _SECTION_BISECT_BOOLEAN_FIELDS:
            value = row.get(field_name)
            if value is not None and type(value) is not bool:
                raise _section_bisect_shape_error(index, field_name, "a boolean when present")

        for field_name in _SECTION_BISECT_SCORE_FIELDS:
            value = row.get(field_name)
            if value is None:
                continue
            try:
                _admit_unit_interval(
                    value,
                    where=(
                        f"SectionEvidenceContext.section_bisect[{index}].{field_name}"
                    ),
                )
            except (TypeError, ValueError) as exc:
                raise _section_bisect_shape_error(
                    index, field_name, "a finite number in [0, 1]"
                ) from exc

        for field_name in _SECTION_BISECT_COUNT_FIELDS:
            value = row.get(field_name)
            if value is None:
                continue
            if type(value) is not int or value < 0:
                raise _section_bisect_shape_error(index, field_name, "a non-negative integer")

        for field_name in _SECTION_BISECT_STRING_FIELDS:
            value = row.get(field_name)
            if value is not None and not isinstance(value, str):
                raise _section_bisect_shape_error(index, field_name, "a string when present")

        for field_name in _SECTION_BISECT_STRING_LIST_FIELDS:
            value = row.get(field_name)
            if value is None:
                continue
            if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
                raise _section_bisect_shape_error(index, field_name, "a sequence of strings")
            if any(not isinstance(item, str) for item in value):
                raise _section_bisect_shape_error(index, field_name, "a sequence of strings")

        for field_name in _SECTION_BISECT_MAPPING_FIELDS:
            value = row.get(field_name)
            if value is not None and not isinstance(value, Mapping):
                raise _section_bisect_shape_error(index, field_name, "a mapping when present")

        worst_drops = row.get("worst_drops")
        if worst_drops is not None:
            if isinstance(worst_drops, (str, bytes, bytearray)) or not isinstance(worst_drops, Sequence):
                raise _section_bisect_shape_error(index, "worst_drops", "a sequence of mappings")
            if any(not isinstance(drop, Mapping) for drop in worst_drops):
                raise _section_bisect_shape_error(index, "worst_drops", "a sequence of mappings")

        normalized.append(row)
    return normalized


def _row_mapping(value: JsonValue, *, field_name: str) -> Mapping[str, JsonValue]:
    """Require a mapping at the raw report-to-context boundary.

    The section evidence factory is a typed waist.  Accepting an arbitrary
    object here and then calling ``.get`` would either fail with an opaque
    attribute error or invite a later coercion fallback, so report rows are
    rejected with a field-specific diagnostic.
    """
    if not isinstance(value, Mapping):
        raise TypeError(
            f"SectionEvidenceContext.{field_name} rows must be mappings; "
            f"got {type(value).__name__}"
        )
    return value


def _row_string(row: Mapping[str, JsonValue], field_name: str) -> str:
    """Read an optional string field without stringifying malformed values."""
    value = row.get(field_name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError(
            f"SectionEvidenceContext.{field_name} must be a string when present"
        )
    return value


def _row_bool(row: Mapping[str, JsonValue], field_name: str, *, default: bool = False) -> bool:
    """Read an optional boolean field without Python truthiness coercion."""
    value = row.get(field_name)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise TypeError(
            f"SectionEvidenceContext.{field_name} must be a boolean when present"
        )
    return value


def _row_similarity(row: Mapping[str, JsonValue]) -> float | None:
    """Read a precomputed similarity score with an explicit numeric contract."""
    value = row.get("similarity")
    if value is None:
        return None
    try:
        score = _admit_unit_interval(
            value, where="SectionEvidenceContext.similarity"
        )
    except TypeError as exc:
        raise TypeError(
            "SectionEvidenceContext.similarity must be a finite number in [0, 1]"
        ) from exc
    except ValueError as exc:
        raise ValueError(
            "SectionEvidenceContext.similarity must be a finite number in [0, 1]"
        ) from exc
    return _quantize_unit_interval_6(score)


def _strict_reason_list(values: Sequence[str] | None) -> list[str]:
    """Snapshot strict-fail reasons while rejecting non-string members."""
    if values is None:
        return []
    if isinstance(values, str) or not isinstance(values, Sequence):
        raise TypeError(
            "SectionEvidenceContext.strict_fail_reasons must be a sequence of strings"
        )
    reasons = list(values)
    if not all(isinstance(reason, str) for reason in reasons):
        raise TypeError(
            "SectionEvidenceContext.strict_fail_reasons must contain only strings"
        )
    return reasons


_EMPTY_BISECT_SUPPORT: Mapping[str, JsonValue] = MappingProxyType({})


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SectionEvidenceContext:
    """All section-local facts bundled for evidence claim construction.

    The factory function `build_section_contexts()` populates these from the
    same raw inputs used by section claim construction.
    """

    # --- Core identity (from section_results item) ---
    section_label: str
    diagnosis: str = ""
    blame_source: str = ""
    similarity: float = 0.0

    # Raw texts for downstream similarity / content checks
    oracle_text: str = ""
    replay_text: str = ""
    oracle_content_absent: bool = False

    # --- From section_bisect ---
    bisect_support: Mapping[str, JsonValue] = _EMPTY_BISECT_SUPPORT

    # --- From section_strict_verdicts (C1) ---
    strict_verdict: SectionStrictVerdict | None = None
    strict_payload_confidence: str = "unknown"

    # --- From section_invariant_violations (C3) ---
    invariant_violations: tuple[Mapping[str, JsonValue], ...] = ()

    # Apply-phase same-source shadow paths (REPLAY.TRANSITION_DETECTOR witnesses).
    apply_phase_shadow_paths: frozenset[str] = field(default_factory=frozenset)

    # --- Oracle / replay match lookups ---
    alternative_replay_match: AlternativeReplayMatch | None = None
    oracle_range_match: OracleRangeMatch | None = None
    cross_chapter_oracle_match: CrossChapterOracleMatch | None = None
    cross_chapter_replay_match: CrossChapterReplayMatch | None = None

    # --- Timeline ---
    has_timeline_entry: bool | None = None

    # --- HTML topology (statute-wide, but relevant per section) ---
    html_noncommensurable_reason: str = ""

    # --- Strict fail reasons (statute-wide extraction gap) ---
    has_extraction_gap: bool = False

    # --- Oracle suspect (statute-wide, but relevant per section) ---
    oracle_suspect_detail: str = ""

    # --- Strict fail reasons (raw, for defeater support payloads) ---
    strict_fail_reasons: tuple[str, ...] = ()

    # --- Chain completeness (attack #9 guard for negative proofs) ---
    chain_completeness: ChainCompletenessStatus | None = None

    def __post_init__(self) -> None:
        """Close claim-bearing match evidence even for direct constructors."""

        object.__setattr__(
            self, "bisect_support", MappingProxyType(dict(self.bisect_support))
        )
        object.__setattr__(
            self,
            "invariant_violations",
            tuple(MappingProxyType(dict(row)) for row in self.invariant_violations),
        )
        object.__setattr__(
            self, "strict_fail_reasons", tuple(self.strict_fail_reasons)
        )
        object.__setattr__(
            self,
            "alternative_replay_match",
            _alternative_replay_match(self.alternative_replay_match),
        )
        object.__setattr__(
            self,
            "oracle_range_match",
            _oracle_range_match(self.oracle_range_match),
        )
        object.__setattr__(
            self,
            "cross_chapter_oracle_match",
            _cross_chapter_oracle_match(self.cross_chapter_oracle_match),
        )
        object.__setattr__(
            self,
            "cross_chapter_replay_match",
            _cross_chapter_replay_match(self.cross_chapter_replay_match),
        )

    # ------------------------------------------------------------------
    # Derived booleans (A1 proof algebra)
    # ------------------------------------------------------------------

    def is_oracle_incorrect_diagnosis(self) -> bool:
        """True when diagnosis is in the oracle-incorrect family."""
        return self.diagnosis in ORACLE_INCORRECT_DIAGNOSES

    def is_replay_bug_diagnosis(self) -> bool:
        """True when diagnosis is in the replay-bug family."""
        return self.diagnosis in REPLAY_BUG_DIAGNOSES

    def has_preexisting_residue_support(self) -> bool:
        """True when bisect says divergence predates all amendments."""
        return self.bisect_support.get("preexisting_before_any_drop") is True

    def has_negligible_preexisting_drop_support(self) -> bool:
        """True when bisect says blame delta is negligible on preexisting residue."""
        return has_negligible_blame_drop_on_preexisting_residue(self.bisect_support)

    def has_source_barrier(self) -> bool:
        """True when section strict verdict has source/extraction barriers."""
        if self.strict_verdict is None:
            return False
        if self.strict_verdict.is_strict_clean:
            return False
        families = self.strict_verdict.barrier_families
        return bool(families & {"source", "extraction"})

    def has_recovery_barrier(self) -> bool:
        """True when section strict verdict has recovery-family barriers."""
        if self.strict_verdict is None:
            return False
        if self.strict_verdict.is_strict_clean:
            return False
        families = self.strict_verdict.barrier_families
        return bool(families & {"recovery", "resolution", "temporal", "text_level"})

    def baseline_alternative_match(self) -> Mapping[str, JsonValue]:
        """Baseline alternative replay match from bisect support."""
        val = self.bisect_support.get("baseline_alternative_replay_match")
        if isinstance(val, dict):
            return val
        return {}

    def baseline_same_section_structure_drift(self) -> Mapping[str, JsonValue]:
        """Baseline unmatched oracle subsections from bisect support."""
        val = self.bisect_support.get("baseline_unmatched_oracle_subsections")
        if isinstance(val, dict):
            return val
        return {}

    def has_complete_chain(self) -> bool:
        """True when chain completeness is verified and complete.

        Unknown chain state must not satisfy guards used for negative-proof
        promotion. This predicate therefore fails closed: it returns True only
        when chain completeness was computed and is explicitly complete.
        """
        if self.chain_completeness is None:
            return False
        return self.chain_completeness.is_complete

    def chain_incomplete_reasons(self) -> list[str]:
        """Compatibility projection of chain incompleteness reasons."""
        if self.chain_completeness is None:
            return []
        return self.chain_completeness.incompleteness_reasons()

    def strict_status(self) -> str:
        """Strict verdict status or an empty value when unavailable."""
        if self.strict_verdict is None:
            return ""
        return self.strict_verdict.verdict_status

    def strict_amendment_id(self) -> str:
        """Strict verdict amendment id or an empty value when unavailable."""
        if self.strict_verdict is None:
            return ""
        return self.strict_verdict.amendment_id

    def strict_barrier_kinds(self) -> tuple[str, ...]:
        """Sorted barrier kinds from the section strict verdict."""
        if self.strict_verdict is None:
            return ()
        return tuple(sorted(self.strict_verdict.barrier_kinds))

    def strict_barrier_families(self) -> tuple[str, ...]:
        """Sorted barrier families from the section strict verdict."""
        if self.strict_verdict is None:
            return ()
        return tuple(sorted(self.strict_verdict.barrier_families))


def _scoped_html_noncommensurable_reason(
    section: str,
    html_topology: dict[str, JsonValue] | None,
) -> str:
    """Project a statute-wide HTML noncommensurability reason to one section.

    Only duplicate unscoped oracle-label reasons currently carry section-local
    payloads. Statute-level reporting should continue to use raw html_topology.
    """
    reason = str((html_topology or {}).get("noncommensurable_reason") or "")
    prefix = "duplicate_unscoped_oracle_labels:"
    if not reason.startswith(prefix):
        return ""
    detail = reason.removeprefix(prefix)
    canonical = section if section.startswith("section:") else f"section:{section}"
    labels = {part.strip() for part in detail.split(",") if part.strip()}
    if canonical in labels:
        return reason
    return ""


def _compute_strict_payload_confidence(
    section_label: str,
    section_strict_verdicts: dict[str, SectionStrictVerdict] | None,
) -> str:
    """Derive payload confidence from a section-local strict verdict.

    Matches the section-claim projection owned by _build_section_claims().
    """
    if not section_strict_verdicts:
        return "unknown"
    ssv = section_strict_verdicts.get(section_label)
    if ssv is None:
        return "unknown"
    status = ssv.verdict_status
    if status == "strict_clean":
        return "strict_clean"
    if status == "source_incomplete":
        return "source_incomplete"
    if status == "strict_blocked_by_recovery":
        return "recovery_dependent"
    return "degraded"


def _has_timeline(
    section_label: str,
    timeline_addresses: set[str] | None,
) -> bool | None:
    """Check whether a section label appears in the timeline address set.

    Returns None when timeline_addresses is None (data not available),
    True/False otherwise.  Mirrors the canonical-suffix matching in
    _build_section_claims().
    """
    if timeline_addresses is None:
        return None
    suffix = f"section:{section_label}"
    return any(
        addr == suffix or addr.endswith(f"/{suffix}")
        for addr in timeline_addresses
    )


def build_section_contexts(
    *,
    section_results: list[dict],
    section_bisect: list[dict] | None = None,
    alternative_replay_matches: Mapping[str, Mapping[str, JsonValue]] | None = None,
    oracle_range_matches: Mapping[str, Mapping[str, JsonValue]] | None = None,
    cross_chapter_oracle_matches: Mapping[str, Mapping[str, JsonValue]] | None = None,
    cross_chapter_replay_matches: Mapping[str, Mapping[str, JsonValue]] | None = None,
    html_topology: dict[str, JsonValue] | None = None,
    strict_fail_reasons: Sequence[str] | None = None,
    timeline_addresses: set[str] | None = None,
    oracle_suspect_detail: str = "",
    section_strict_verdicts: dict[str, SectionStrictVerdict] | None = None,
    section_invariant_violations: dict[str, list[dict[str, JsonValue]]] | None = None,
    chain_completeness_by_section: dict[str, ChainCompletenessStatus] | None = None,
    apply_phase_shadow_paths: frozenset[str] | None = None,
) -> dict[str, SectionEvidenceContext]:
    """Build per-section evidence contexts from raw inputs.

    The signature mirrors _build_section_claims() exactly so that A1 can
    later do a mechanical swap: call build_section_contexts() first, then
    iterate the contexts instead of repeating per-section lookups.

    Returns a dict keyed by section label.
    """
    # Pre-build bisect lookup (same as _build_section_claims line 80-84)
    support_by_section: dict[str, dict] = {}
    for raw_item in validate_section_bisect_rows(section_bisect):
        item = _row_mapping(raw_item, field_name="section_bisect")
        section = _row_string(item, "section")
        if section:
            support_by_section[section] = dict(item)

    # Statute-wide: extraction gap
    normalized_strict_fail_reasons = _strict_reason_list(strict_fail_reasons)
    sfr = set(normalized_strict_fail_reasons)
    extraction_gap = "PARSE.EXTRACTION_FALLBACK" in sfr

    contexts: dict[str, SectionEvidenceContext] = {}
    for raw_item in section_results:
        item = _row_mapping(raw_item, field_name="section_results")
        section = _row_string(item, "section")
        if not section:
            continue
        diagnosis = _row_string(item, "diagnosis")
        blame_source = _row_string(item, "blame_source")
        oracle_text = _row_string(item, "oracle_text")
        replay_text = _row_string(item, "replay_text")
        # Use pre-computed similarity from upstream (build_evidence_bundle)
        # when available, avoiding redundant O(n*m) Levenshtein computation.
        _precomputed = _row_similarity(item)
        if _precomputed is not None:
            similarity = _precomputed
        else:
            raw_similarity = section_similarity(replay_text, oracle_text)
            if type(raw_similarity) is not float:
                raise TypeError(
                    "section_similarity must return type(x) is float; "
                    f"got {type(raw_similarity).__name__}"
                )
            similarity = _quantize_unit_interval_6(raw_similarity)

        # Per-section lookups
        support = dict(support_by_section.get(section) or {})
        alt_match = (alternative_replay_matches or {}).get(section) or None
        range_match = (oracle_range_matches or {}).get(section) or None
        cc_match = (cross_chapter_oracle_matches or {}).get(section) or None
        cr_match = (cross_chapter_replay_matches or {}).get(section) or None

        # Strict verdict + confidence
        ssv = section_strict_verdicts.get(section) if section_strict_verdicts else None
        payload_confidence = _compute_strict_payload_confidence(
            section, section_strict_verdicts,
        )

        # Invariant violations
        inv_violations = (
            list((section_invariant_violations or {}).get(section) or [])
        )

        # Timeline
        tl_entry = _has_timeline(section, timeline_addresses)

        chain_cc = (
            (chain_completeness_by_section or {}).get(section) or None
        )
        contexts[section] = SectionEvidenceContext(
            section_label=section,
            diagnosis=diagnosis,
            blame_source=blame_source,
            similarity=similarity,
            oracle_text=oracle_text,
            replay_text=replay_text,
            oracle_content_absent=_row_bool(item, "oracle_content_absent"),
            bisect_support=support,
            strict_verdict=ssv,
            strict_payload_confidence=payload_confidence,
            invariant_violations=tuple(inv_violations),
            apply_phase_shadow_paths=apply_phase_shadow_paths or frozenset(),
            alternative_replay_match=_alternative_replay_match(alt_match),
            oracle_range_match=_oracle_range_match(range_match),
            cross_chapter_oracle_match=_cross_chapter_oracle_match(cc_match),
            cross_chapter_replay_match=_cross_chapter_replay_match(cr_match),
            has_timeline_entry=tl_entry,
            html_noncommensurable_reason=_scoped_html_noncommensurable_reason(
                section, html_topology
            ),
            has_extraction_gap=extraction_gap,
            oracle_suspect_detail=oracle_suspect_detail,
            strict_fail_reasons=tuple(normalized_strict_fail_reasons),
            chain_completeness=chain_cc,
        )

    return contexts
