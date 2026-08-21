"""Decision-neutral comparison for the experimental stage-account artifact.

The certificate bundle owns this projection.  This comparator intentionally
compares only the fields that ``stages/stage_accounts.jsonl`` represents:
stage identity, residual rows, finding rows, and coverage rows.  Runtime value,
evidence, and authority are explicit ``not_represented`` dispositions; matching
stage-account roots must never be described as complete ``StageResult`` parity,
currentness, replay authority, or a serving permit.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal
from collections.abc import Mapping, Sequence

from lawvm.tools.certificate_bundle import (
    BundleSpecError,
    canonical_json_bytes,
    stage_account_root,
    stage_accounts_root,
    stage_coverage_subroot,
    stage_finding_subroot,
    stage_residual_subroot,
)

class StageAccountComparisonErrorCode(StrEnum):
    """Named refusal classes for malformed declared stage-account artifacts."""

    INPUT_TYPE = "stage_account_comparison_input_type"
    UNKNOWN_PART = "stage_account_comparison_unknown_part"
    MISSING_PART = "stage_account_comparison_missing_part"
    DUPLICATE_STAGE = "stage_account_comparison_duplicate_stage"
    DUPLICATE_ROW = "stage_account_comparison_duplicate_row"
    CORRUPT_PART = "stage_account_comparison_corrupt_part"
    DECLARED_ROOT = "stage_account_comparison_declared_root"


class StageAccountComparisonError(ValueError):
    """Fail-closed refusal to compare a malformed stage-account artifact."""

    def __init__(self, code: StageAccountComparisonErrorCode, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code.value}: {detail}")


StageAccountComparisonField = Literal[
    "aggregate_root",
    "stage_ids",
    "residual_rows",
    "finding_rows",
    "coverage_row",
    "residual_subroot",
    "finding_subroot",
    "coverage_subroot",
    "stage_account_root",
]
StageAccountRelationKind = Literal["set", "ordered", "named"]
StageAccountComponent = Literal[
    "value",
    "evidence",
    "residuals",
    "findings",
    "coverage",
    "authority",
]
StageAccountDispositionKind = Literal["represented", "not_represented"]


@dataclass(frozen=True, slots=True)
class StageAccountRelation:
    """The declared equality semantics for one compared component."""

    field: StageAccountComparisonField
    relation: StageAccountRelationKind


@dataclass(frozen=True, slots=True)
class StageAccountComponentDisposition:
    """Whether a ``StageResult`` component exists in the wire artifact."""

    component: StageAccountComponent
    disposition: StageAccountDispositionKind


@dataclass(frozen=True, slots=True)
class StageAccountMismatch:
    """One bounded machine-readable difference between two account surfaces."""

    field: StageAccountComparisonField
    stage: str
    relation: StageAccountRelationKind
    expected: str
    actual: str


@dataclass(frozen=True, slots=True)
class StageAccountComparison:
    """Structured, non-authorizing comparison of two stage-account surfaces."""

    equivalent: bool
    expected_root: str
    actual_root: str
    mismatches: tuple[StageAccountMismatch, ...] = ()
    relations: tuple[StageAccountRelation, ...] = ()
    dispositions: tuple[StageAccountComponentDisposition, ...] = ()

    def __post_init__(self) -> None:
        mismatches = tuple(self.mismatches)
        relations = tuple(self.relations)
        dispositions = tuple(self.dispositions)
        if not all(type(item) is StageAccountMismatch for item in mismatches):
            raise TypeError("StageAccountComparison.mismatches must contain typed rows")
        if not all(type(item) is StageAccountRelation for item in relations):
            raise TypeError("StageAccountComparison.relations must contain typed rows")
        if not all(
            type(item) is StageAccountComponentDisposition for item in dispositions
        ):
            raise TypeError("StageAccountComparison.dispositions must contain typed rows")
        if self.equivalent and mismatches:
            raise ValueError("an equivalent comparison cannot carry mismatches")
        if not self.equivalent and not mismatches:
            raise ValueError("a non-equivalent comparison must carry mismatches")
        object.__setattr__(self, "mismatches", mismatches)
        object.__setattr__(self, "relations", relations)
        object.__setattr__(self, "dispositions", dispositions)

    @property
    def replay_authorized(self) -> bool:
        """Comparisons never grant replay authority."""

        return False

    def human_projection(self, *, max_rows: int = 8) -> str:
        """Return a bounded human projection; machine rows remain canonical."""

        if type(max_rows) is not int or max_rows < 0:
            raise ValueError("max_rows must be a non-negative int")
        lines = [
            f"equivalent={self.equivalent}",
            f"aggregate_root expected={self.expected_root} actual={self.actual_root}",
            "dispositions="
            + ",".join(f"{row.component}:{row.disposition}" for row in self.dispositions),
        ]
        for mismatch in self.mismatches[:max_rows]:
            lines.append(
                f"{mismatch.field}[{mismatch.stage}] ({mismatch.relation}) "
                f"expected={mismatch.expected} actual={mismatch.actual}"
            )
        omitted = len(self.mismatches) - min(len(self.mismatches), max_rows)
        if omitted:
            lines.append(f"... {omitted} additional mismatch row(s) omitted")
        return "\n".join(lines)


_EXPECTED_ROW_KEYS = frozenset(
    {
        "stage",
        "residual_rows",
        "finding_rows",
        "coverage_row",
        "residual_subroot",
        "finding_subroot",
        "coverage_subroot",
        "stage_account_root",
    }
)
_EXPECTED_COVERAGE_KEYS = frozenset(
    {
        "unit",
        "total",
        "owned",
        "benign",
        "residual",
        "violation",
        "totality_claimed",
        "assertion_state",
        "universe_identity",
        "universe_enumeration_root",
        "is_partition",
    }
)
_RELATIONS: tuple[StageAccountRelation, ...] = (
    StageAccountRelation("aggregate_root", "set"),
    StageAccountRelation("stage_ids", "set"),
    StageAccountRelation("residual_rows", "set"),
    StageAccountRelation("finding_rows", "set"),
    StageAccountRelation("coverage_row", "named"),
    StageAccountRelation("residual_subroot", "named"),
    StageAccountRelation("finding_subroot", "named"),
    StageAccountRelation("coverage_subroot", "named"),
    StageAccountRelation("stage_account_root", "named"),
)
_DISPOSITIONS: tuple[StageAccountComponentDisposition, ...] = (
    StageAccountComponentDisposition("value", "not_represented"),
    StageAccountComponentDisposition("evidence", "not_represented"),
    StageAccountComponentDisposition("residuals", "represented"),
    StageAccountComponentDisposition("findings", "represented"),
    StageAccountComponentDisposition("coverage", "represented"),
    StageAccountComponentDisposition("authority", "not_represented"),
)


def _canonical(value: Any) -> str:
    """Bounded canonical display value for a machine mismatch row."""

    encoded = canonical_json_bytes(value).decode("ascii")
    if len(encoded) <= 320:
        return encoded
    return encoded[:304] + "...<truncated>"


def _canonical_identity(value: Any) -> bytes:
    """Exact canonical bytes for identity/equality checks.

    ``_canonical`` is intentionally bounded for human-facing mismatch rows.
    It must not be reused as an identity key: two valid ledger rows can share
    the same first 304 bytes while differing in a later diagnostic field.
    """

    return canonical_json_bytes(value)


def _canonical_row_set(rows: Sequence[Mapping[str, Any]]) -> frozenset[bytes]:
    """Return exact row identities under the declared set relation."""

    return frozenset(_canonical_identity(row) for row in rows)


def _validate_coverage_row(
    coverage: Mapping[str, Any], *, side: str, stage: str
) -> None:
    """Validate coverage shape and arithmetic before trusting its subroot."""

    keys = frozenset(coverage)
    unknown = sorted(str(key) for key in keys - _EXPECTED_COVERAGE_KEYS)
    missing = sorted(_EXPECTED_COVERAGE_KEYS - keys)
    if unknown:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.UNKNOWN_PART,
            f"{side} stage {stage!r} coverage row has unknown part(s): {unknown}",
        )
    if missing:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.MISSING_PART,
            f"{side} stage {stage!r} coverage row is missing part(s): {missing}",
        )
    unit = coverage["unit"]
    if type(unit) is not str:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage unit must be a string",
        )
    counts: dict[str, int] = {}
    for field in ("total", "owned", "benign", "residual", "violation"):
        value = coverage[field]
        if type(value) is not int or value < 0:
            raise StageAccountComparisonError(
                StageAccountComparisonErrorCode.CORRUPT_PART,
                f"{side} stage {stage!r} coverage {field} must be a non-negative integer",
            )
        counts[field] = value
    totality_claimed = coverage["totality_claimed"]
    is_partition = coverage["is_partition"]
    assertion_state = coverage["assertion_state"]
    universe_identity = coverage["universe_identity"]
    universe_enumeration_root = coverage["universe_enumeration_root"]
    if type(totality_claimed) is not bool or type(is_partition) is not bool:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage totality flags must be booleans",
        )
    if type(assertion_state) is not str or not assertion_state:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage assertion_state must be a non-empty string",
        )
    if type(universe_identity) is not str:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage universe_identity must be a string",
        )
    if type(universe_enumeration_root) is not str:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage universe_enumeration_root must be a string",
        )
    if assertion_state == "asserted_complete" and not universe_identity.strip():
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage asserts complete without universe_identity",
        )
    if assertion_state == "asserted_complete" and not universe_enumeration_root.strip():
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage asserts complete without "
            "universe_enumeration_root",
        )
    if assertion_state == "not_asserted" and totality_claimed:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage claims totality while not_asserted",
        )
    partition_total = sum(counts[field] for field in ("owned", "benign", "residual", "violation"))
    if totality_claimed and partition_total != counts["total"]:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage claims totality but classes sum to "
            f"{partition_total}, not total {counts['total']}",
        )
    expected_partition = totality_claimed and partition_total == counts["total"]
    if is_partition is not expected_partition:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage {stage!r} coverage is_partition does not recompute "
            f"(expected {expected_partition!r})",
        )


def _validate_rows(
    rows: Sequence[Mapping[str, Any]], *, side: str
) -> dict[str, Mapping[str, Any]]:
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes, bytearray)):
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.INPUT_TYPE,
            f"{side} stage-account rows must be a sequence of mappings",
        )
    by_stage: dict[str, Mapping[str, Any]] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise StageAccountComparisonError(
                StageAccountComparisonErrorCode.INPUT_TYPE,
                f"{side} row {index} must be a mapping",
            )
        keys = frozenset(row)
        unknown = sorted(str(key) for key in keys - _EXPECTED_ROW_KEYS)
        missing = sorted(_EXPECTED_ROW_KEYS - keys)
        if unknown:
            raise StageAccountComparisonError(
                StageAccountComparisonErrorCode.UNKNOWN_PART,
                f"{side} row {index} has unknown part(s): {unknown}",
            )
        if missing:
            raise StageAccountComparisonError(
                StageAccountComparisonErrorCode.MISSING_PART,
                f"{side} row {index} is missing part(s): {missing}",
            )
        stage = row["stage"]
        if type(stage) is not str or not stage:
            raise StageAccountComparisonError(
                StageAccountComparisonErrorCode.CORRUPT_PART,
                f"{side} row {index} has an invalid stage id",
            )
        if stage in by_stage:
            raise StageAccountComparisonError(
                StageAccountComparisonErrorCode.DUPLICATE_STAGE,
                f"{side} contains duplicate stage id {stage!r}",
            )
        for field in ("residual_rows", "finding_rows"):
            value = row[field]
            if type(value) is not list:
                raise StageAccountComparisonError(
                    StageAccountComparisonErrorCode.CORRUPT_PART,
                    f"{side} stage {stage!r} {field} must be a JSON array",
                )
            seen: set[bytes] = set()
            for row_index, item in enumerate(value):
                if not isinstance(item, Mapping):
                    raise StageAccountComparisonError(
                        StageAccountComparisonErrorCode.CORRUPT_PART,
                        f"{side} stage {stage!r} {field}[{row_index}] must be a mapping",
                    )
                try:
                    identity = _canonical_identity(item)
                except (TypeError, ValueError) as exc:
                    raise StageAccountComparisonError(
                        StageAccountComparisonErrorCode.CORRUPT_PART,
                        f"{side} stage {stage!r} {field}[{row_index}] is not canonical JSON: {exc}",
                    ) from exc
                if identity in seen:
                    raise StageAccountComparisonError(
                        StageAccountComparisonErrorCode.DUPLICATE_ROW,
                        f"{side} stage {stage!r} contains duplicate {field} row",
                    )
                seen.add(identity)
        if not isinstance(row["coverage_row"], Mapping):
            raise StageAccountComparisonError(
                StageAccountComparisonErrorCode.CORRUPT_PART,
                f"{side} stage {stage!r} coverage_row must be a mapping",
            )
        _validate_coverage_row(row["coverage_row"], side=side, stage=stage)
        for field in (
            "residual_subroot",
            "finding_subroot",
            "coverage_subroot",
            "stage_account_root",
        ):
            if type(row[field]) is not str or not row[field]:
                raise StageAccountComparisonError(
                    StageAccountComparisonErrorCode.CORRUPT_PART,
                    f"{side} stage {stage!r} {field} must be a non-empty string",
                )
        by_stage[stage] = row
    return by_stage


def _validated_root(rows: Sequence[Mapping[str, Any]], *, side: str) -> str:
    try:
        for row in rows:
            stage = str(row["stage"])
            if stage_residual_subroot(row["residual_rows"]) != row["residual_subroot"]:
                raise StageAccountComparisonError(
                    StageAccountComparisonErrorCode.CORRUPT_PART,
                    f"{side} stage {stage!r} residual_subroot does not recompute",
                )
            if stage_finding_subroot(row["finding_rows"]) != row["finding_subroot"]:
                raise StageAccountComparisonError(
                    StageAccountComparisonErrorCode.CORRUPT_PART,
                    f"{side} stage {stage!r} finding_subroot does not recompute",
                )
            if stage_coverage_subroot(row["coverage_row"]) != row["coverage_subroot"]:
                raise StageAccountComparisonError(
                    StageAccountComparisonErrorCode.CORRUPT_PART,
                    f"{side} stage {stage!r} coverage_subroot does not recompute",
                )
            if stage_account_root(row) != row["stage_account_root"]:
                raise StageAccountComparisonError(
                    StageAccountComparisonErrorCode.CORRUPT_PART,
                    f"{side} stage {stage!r} stage_account_root does not recompute",
                )
        return stage_accounts_root(rows)
    except StageAccountComparisonError:
        raise
    except (BundleSpecError, KeyError, TypeError, ValueError) as exc:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.CORRUPT_PART,
            f"{side} stage-account root cannot be recomputed: {exc}",
        ) from exc


def _mismatch(
    field: StageAccountComparisonField,
    stage: str,
    relation: StageAccountRelationKind,
    expected: Any,
    actual: Any,
) -> StageAccountMismatch:
    return StageAccountMismatch(field, stage, relation, _canonical(expected), _canonical(actual))


def compare_stage_account_rows(
    expected: Sequence[Mapping[str, Any]],
    actual: Sequence[Mapping[str, Any]],
    *,
    expected_declared_root: str | None = None,
    actual_declared_root: str | None = None,
) -> StageAccountComparison:
    """Compare exactly the declared stage-account artifact surface.

    The rows are validated before the root fast path.  Equal aggregate roots
    therefore mean equal validated account surfaces under the existing set/named
    semantics, never equal runtime values or an authorization to reuse them.
    """

    expected_by_stage = _validate_rows(expected, side="expected")
    actual_by_stage = _validate_rows(actual, side="actual")
    expected_root = _validated_root(tuple(expected_by_stage.values()), side="expected")
    actual_root = _validated_root(tuple(actual_by_stage.values()), side="actual")
    if expected_declared_root is not None and expected_declared_root != expected_root:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.DECLARED_ROOT,
            f"expected declared root {expected_declared_root!r} != recomputed {expected_root!r}",
        )
    if actual_declared_root is not None and actual_declared_root != actual_root:
        raise StageAccountComparisonError(
            StageAccountComparisonErrorCode.DECLARED_ROOT,
            f"actual declared root {actual_declared_root!r} != recomputed {actual_root!r}",
        )

    if expected_root == actual_root:
        return StageAccountComparison(
            equivalent=True,
            expected_root=expected_root,
            actual_root=actual_root,
            relations=_RELATIONS,
            dispositions=_DISPOSITIONS,
        )

    mismatches: list[StageAccountMismatch] = []
    expected_stages = set(expected_by_stage)
    actual_stages = set(actual_by_stage)
    if expected_stages != actual_stages:
        mismatches.append(
            _mismatch("stage_ids", "<aggregate>", "set", sorted(expected_stages), sorted(actual_stages))
        )
    for stage in sorted(expected_stages & actual_stages):
        left = expected_by_stage[stage]
        right = actual_by_stage[stage]
        if _canonical_row_set(left["residual_rows"]) != _canonical_row_set(
            right["residual_rows"]
        ):
            mismatches.append(
                _mismatch(
                    "residual_rows",
                    stage,
                    "set",
                    left["residual_rows"],
                    right["residual_rows"],
                )
            )
        if _canonical_row_set(left["finding_rows"]) != _canonical_row_set(
            right["finding_rows"]
        ):
            mismatches.append(
                _mismatch(
                    "finding_rows",
                    stage,
                    "set",
                    left["finding_rows"],
                    right["finding_rows"],
                )
            )
        if left["coverage_row"] != right["coverage_row"]:
            mismatches.append(
                _mismatch("coverage_row", stage, "named", left["coverage_row"], right["coverage_row"])
            )
        for field in (
            "residual_subroot",
            "finding_subroot",
            "coverage_subroot",
            "stage_account_root",
        ):
            if left[field] != right[field]:
                mismatches.append(
                    _mismatch(field, stage, "named", left[field], right[field])  # type: ignore[arg-type]
                )
    if expected_root != actual_root:
        mismatches.append(_mismatch("aggregate_root", "<aggregate>", "set", expected_root, actual_root))
    return StageAccountComparison(
        equivalent=False,
        expected_root=expected_root,
        actual_root=actual_root,
        mismatches=tuple(mismatches),
        relations=_RELATIONS,
        dispositions=_DISPOSITIONS,
    )


__all__ = [
    "StageAccountComparison",
    "StageAccountComparisonError",
    "StageAccountComparisonErrorCode",
    "StageAccountComparisonField",
    "StageAccountComponentDisposition",
    "StageAccountMismatch",
    "StageAccountRelation",
    "compare_stage_account_rows",
]
