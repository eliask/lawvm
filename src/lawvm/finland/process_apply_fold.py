"""Post-apply fold invariant accounting for one amendment."""

from __future__ import annotations

from lawvm.core import tree_ops as _tops
from lawvm.core.phase_result import Finding
from lawvm.finland.statute import ReplayState

FI_PROCESS_POST_APPLY_DUPLICATE_PRESERVATION_RULE_ID = (
    "fi.process.post_apply_duplicate_preservation"
)


def normalize_process_apply_fold(
    state: ReplayState,
    *,
    amendment_id: str,
    process_findings: list[Finding],
) -> ReplayState:
    """Preserve and account for ambiguous duplicate-labelled siblings."""
    if not _tops.has_dedup_label_duplicates(state.ir):
        return state
    violations = tuple(
        _tops.iter_tree_invariant_violations(
            state.ir,
            families={"duplicate_label"},
        )
    )
    if not violations:
        raise RuntimeError(
            "FI_POST_APPLY_DUPLICATE_DETECTOR_DRIFT: the exact duplicate "
            "predicate fired without a typed duplicate-label violation"
        )
    process_findings.extend(
        Finding(
            kind="APPLY.TREE_INVARIANT_VIOLATION",
            role="violation",
            stage="apply",
            blocking=True,
            source_statute=amendment_id,
            detail={
                "message": (
                    "Post-apply tree contains ambiguous same-kind+label "
                    "siblings; both were preserved because no source proof "
                    "authorizes deleting either one."
                ),
                "phase": "process_muutoslaki.post_apply",
                "violation": violation.message,
                "barrier_code": "APPLY.TREE_INVARIANT_VIOLATION",
                "rule_id": FI_PROCESS_POST_APPLY_DUPLICATE_PRESERVATION_RULE_ID,
            },
        )
        for violation in violations
    )
    return state
