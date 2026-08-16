"""Typed parity comparison for complete stage artifacts.

The comparator is intentionally separate from cache publication.  A cache
implementation may use it as a gate, while tests and shadow runs can retain a
structured mismatch dossier instead of reducing a semantic difference to a
boolean or a payload hash.  It compares the complete six-plane envelope and
never treats a matching value plane as sufficient.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from lawvm.core.stage_artifact_store import StageArtifact


ComparisonField = Literal[
    "identity",
    "payload_schema",
    "payload",
    "plane.value",
    "plane.evidence",
    "plane.residual",
    "plane.finding",
    "plane.coverage",
    "plane.authority",
]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageArtifactMismatch:
    """One complete-envelope difference, with bounded values for triage."""

    field: ComparisonField
    expected: str
    actual: str

    def __post_init__(self) -> None:
        if not self.field:
            raise ValueError("StageArtifactMismatch.field must be non-empty")
        if not isinstance(self.expected, str) or not isinstance(self.actual, str):
            raise TypeError("StageArtifactMismatch values must be strings")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageArtifactComparison:
    """The typed result of comparing two complete stage artifacts."""

    equivalent: bool
    mismatches: tuple[StageArtifactMismatch, ...] = ()

    def __post_init__(self) -> None:
        mismatches = tuple(self.mismatches)
        if not all(isinstance(item, StageArtifactMismatch) for item in mismatches):
            raise TypeError("StageArtifactComparison.mismatches must be typed rows")
        if self.equivalent and mismatches:
            raise ValueError("an equivalent comparison cannot carry mismatches")
        if not self.equivalent and not mismatches:
            raise ValueError("a non-equivalent comparison must carry mismatches")
        object.__setattr__(self, "mismatches", mismatches)


def compare_stage_artifacts(
    expected: StageArtifact,
    actual: StageArtifact,
) -> StageArtifactComparison:
    """Compare complete typed artifact envelopes and return all mismatches."""

    if not isinstance(expected, StageArtifact) or not isinstance(actual, StageArtifact):
        raise TypeError("compare_stage_artifacts expects StageArtifact values")

    mismatches: list[StageArtifactMismatch] = []
    if expected.identity != actual.identity:
        mismatches.append(
            StageArtifactMismatch(
                field="identity",
                expected=expected.identity.digest,
                actual=actual.identity.digest,
            )
        )
    if expected.payload_schema != actual.payload_schema:
        mismatches.append(
            StageArtifactMismatch(
                field="payload_schema",
                expected=expected.payload_schema,
                actual=actual.payload_schema,
            )
        )
    if expected.payload != actual.payload:
        mismatches.append(
            StageArtifactMismatch(
                field="payload",
                expected=f"sha256:{expected.payload_digest}/len:{len(expected.payload)}",
                actual=f"sha256:{actual.payload_digest}/len:{len(actual.payload)}",
            )
        )

    expected_planes = expected.plane_roots
    actual_planes = actual.plane_roots
    for field, expected_value, actual_value in (
        ("plane.value", expected_planes.value_root, actual_planes.value_root),
        ("plane.evidence", expected_planes.evidence_root, actual_planes.evidence_root),
        ("plane.residual", expected_planes.residual_root, actual_planes.residual_root),
        ("plane.finding", expected_planes.finding_root, actual_planes.finding_root),
        ("plane.coverage", expected_planes.coverage_root, actual_planes.coverage_root),
        ("plane.authority", expected_planes.authority_root, actual_planes.authority_root),
    ):
        if expected_value != actual_value:
            mismatches.append(
                StageArtifactMismatch(
                    field=field,
                    expected=expected_value,
                    actual=actual_value,
                )
            )

    if mismatches:
        return StageArtifactComparison(equivalent=False, mismatches=tuple(mismatches))
    return StageArtifactComparison(equivalent=True)


__all__ = [
    "StageArtifactComparison",
    "StageArtifactMismatch",
    "compare_stage_artifacts",
]
