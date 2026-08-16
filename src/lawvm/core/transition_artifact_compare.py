"""Complete-account comparison for inert replay transition artifacts.

The comparator is deliberately separate from storage and replay admission.  A
shadow run can compare an incumbent and a candidate transition without turning
matching post-state bytes into permission to serve the candidate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import final
from typing import Literal

from lawvm.core.transition_artifact import ReplayTransitionArtifactV0


TransitionComparisonField = Literal[
    "schema",
    "transition_ref",
    "checkpoint_ref",
    "atomic_group_ref",
    "pre_state_root",
    "post_state_root",
    "operation_root",
    "apply_policy_root",
    "profile_root",
    "implementation_root",
    "receipt_root",
    "audit_root",
    "migration_root",
    "lineage_root",
    "temporal_root",
    "evidence_root",
    "residual_root",
    "finding_root",
    "coverage_root",
    "dependency_refs",
]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionArtifactMismatch:
    """One bounded field difference between two complete transition accounts."""

    field: TransitionComparisonField
    expected: str
    actual: str

    def __post_init__(self) -> None:
        if type(self.field) is not str or not self.field:
            raise ValueError("TransitionArtifactMismatch.field must be non-empty")
        if type(self.expected) is not str or type(self.actual) is not str:
            raise TypeError("TransitionArtifactMismatch values must be strings")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionArtifactComparison:
    """All-field comparison result for two immutable transition artifacts."""

    equivalent: bool
    mismatches: tuple[TransitionArtifactMismatch, ...] = ()

    def __post_init__(self) -> None:
        mismatches = tuple(self.mismatches)
        if not all(
            type(item) is TransitionArtifactMismatch for item in mismatches
        ):
            raise TypeError("TransitionArtifactComparison.mismatches must be typed rows")
        if self.equivalent and mismatches:
            raise ValueError("an equivalent comparison cannot carry mismatches")
        if not self.equivalent and not mismatches:
            raise ValueError("a non-equivalent comparison must carry mismatches")
        object.__setattr__(self, "mismatches", mismatches)


def compare_transition_artifacts(
    expected: ReplayTransitionArtifactV0,
    actual: ReplayTransitionArtifactV0,
) -> TransitionArtifactComparison:
    """Compare every identity, state, and account plane in stable order."""

    if type(expected) is not ReplayTransitionArtifactV0 or type(actual) is not ReplayTransitionArtifactV0:
        raise TypeError("compare_transition_artifacts expects exact transition artifacts")
    mismatches: list[TransitionArtifactMismatch] = []
    field_values: tuple[
        tuple[
            TransitionComparisonField,
            str | tuple[str, ...],
            str | tuple[str, ...],
        ],
        ...,
    ] = (
        ("schema", expected.schema, actual.schema),
        ("transition_ref", expected.transition_ref, actual.transition_ref),
        ("checkpoint_ref", expected.checkpoint_ref, actual.checkpoint_ref),
        ("atomic_group_ref", expected.atomic_group_ref, actual.atomic_group_ref),
        ("pre_state_root", expected.pre_state_root, actual.pre_state_root),
        ("post_state_root", expected.post_state_root, actual.post_state_root),
        ("operation_root", expected.operation_root, actual.operation_root),
        ("apply_policy_root", expected.apply_policy_root, actual.apply_policy_root),
        ("profile_root", expected.profile_root, actual.profile_root),
        ("implementation_root", expected.implementation_root, actual.implementation_root),
        ("receipt_root", expected.receipt_root, actual.receipt_root),
        ("audit_root", expected.audit_root, actual.audit_root),
        ("migration_root", expected.migration_root, actual.migration_root),
        ("lineage_root", expected.lineage_root, actual.lineage_root),
        ("temporal_root", expected.temporal_root, actual.temporal_root),
        ("evidence_root", expected.evidence_root, actual.evidence_root),
        ("residual_root", expected.residual_root, actual.residual_root),
        ("finding_root", expected.finding_root, actual.finding_root),
        ("coverage_root", expected.coverage_root, actual.coverage_root),
        ("dependency_refs", expected.dependency_refs, actual.dependency_refs),
    )
    for field_name, expected_value, actual_value in field_values:
        if expected_value != actual_value:
            mismatches.append(
                TransitionArtifactMismatch(
                    field=field_name,
                    expected=_display_value(expected_value),
                    actual=_display_value(actual_value),
                )
            )
    if mismatches:
        return TransitionArtifactComparison(
            equivalent=False,
            mismatches=tuple(mismatches),
        )
    return TransitionArtifactComparison(equivalent=True)


def _display_value(value: str | tuple[str, ...]) -> str:
    if type(value) is tuple:
        return "(" + ",".join(str(item) for item in value) + ")"
    if type(value) is str:
        return value
    raise TypeError(
        "transition artifact comparison encountered an unsupported field shape: "
        f"{type(value).__name__}"
    )


__all__ = [
    "TransitionArtifactComparison",
    "TransitionArtifactMismatch",
    "TransitionComparisonField",
    "compare_transition_artifacts",
]
