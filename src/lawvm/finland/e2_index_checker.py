"""Independent Finland E2 checker (not the projector called twice).

Verifies conservation and subject binding from sealed shadow history +
projected index + content domain.  Must not import the projector's row-
construction loop, semantic executors, timeline compilers, or tree mutation.
Checker ACCEPT is never admission, portable authority, or serving cutover.
"""

from dataclasses import dataclass, field
from typing import ClassVar

from lawvm.finland.e2_shadow_history import (
    FinlandE2IndexDisposition,
    FinlandE2ShadowHistory,
)
from lawvm.finland.e2_index_projector import FinlandE2IndexProjectionResult
from lawvm.substrate.roots import leaf_hash

_CHECK_DOMAIN = "fi.e2_index_check_account.v1"

FINLAND_E2_INDEX_CHECKER_RULE_ID = (
    "fi.e2_index_checker.exact_whole_section_replace.v1"
)


@dataclass(frozen=True, slots=True)
class FinlandE2IndexCheckAccount:
    """Independent checker account for one E2 projection."""

    history_root: str
    projection_root: str
    attempt_count: int
    emit_version_deltas: int
    projected_versions: int
    non_indexed_count: int
    blocking_residuals: tuple[str, ...]
    accepted: bool
    detail: str
    check_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "check_root",
            leaf_hash(
                _CHECK_DOMAIN,
                {
                    "history_root": self.history_root,
                    "projection_root": self.projection_root,
                    "attempt_count": self.attempt_count,
                    "emit_version_deltas": self.emit_version_deltas,
                    "projected_versions": self.projected_versions,
                    "non_indexed_count": self.non_indexed_count,
                    "blocking_residuals": list(self.blocking_residuals),
                    "accepted": self.accepted,
                    "detail": self.detail,
                    "rule_id": FINLAND_E2_INDEX_CHECKER_RULE_ID,
                },
            ),
        )


def check_finland_e2_index_projection(
    *,
    shadow_history: FinlandE2ShadowHistory,
    projection: FinlandE2IndexProjectionResult,
) -> FinlandE2IndexCheckAccount:
    """Independently check projection conservation against sealed shadow history."""

    if type(shadow_history) is not FinlandE2ShadowHistory:
        raise TypeError("shadow_history must be exactly FinlandE2ShadowHistory")
    if type(projection) is not FinlandE2IndexProjectionResult:
        raise TypeError("projection must be exactly FinlandE2IndexProjectionResult")

    residuals: list[str] = []
    attempt_count = 0
    emit_deltas = 0
    non_indexed = 0
    content_refs = {entry.content_ref for entry in shadow_history.content_entries}

    for wave in shadow_history.waves:
        attempt_count += len(wave.attempt_records)
        if len(wave.attempt_records) != len(wave.index_deltas):
            residuals.append("attempt_delta_cardinality_mismatch")
        seen_orders = [record.attempt_order for record in wave.attempt_records]
        if seen_orders != sorted(seen_orders):
            residuals.append("attempt_order_not_monotonic")
        for delta in wave.index_deltas:
            if delta.index_disposition is FinlandE2IndexDisposition.EMIT_VERSION:
                emit_deltas += 1
                if delta.after_content_ref is None:
                    residuals.append(
                        f"emit_version_missing_content:label={delta.label}"
                    )
                elif delta.after_content_ref not in content_refs:
                    residuals.append(
                        f"emit_version_content_outside_domain:label={delta.label}"
                    )
            elif delta.index_disposition is FinlandE2IndexDisposition.NON_INDEXED:
                non_indexed += 1
            else:
                residuals.append(
                    f"unsupported_delta_disposition:{delta.index_disposition.value}"
                )

    # Reverse-version conservation: every emit_version with resolvable content
    # must appear exactly once in the projection (by delta_root).
    projected_delta_roots = {version.delta_root for version in projection.versions}
    for wave in shadow_history.waves:
        for delta in wave.index_deltas:
            if delta.index_disposition is not FinlandE2IndexDisposition.EMIT_VERSION:
                continue
            if delta.after_content_ref is None:
                continue
            if delta.after_content_ref not in content_refs:
                continue
            if delta.delta_root not in projected_delta_roots:
                residuals.append(
                    f"reverse_version_missing:delta={delta.delta_root}"
                )

    if len(projection.versions) != len(projected_delta_roots):
        residuals.append("projected_version_delta_root_collision")

    for residual in projection.residuals:
        if residual.startswith("e2_content_reference_unavailable"):
            residuals.append(residual)

    # Subject binding: projected labels must be within claimed subject.
    subject = set(shadow_history.subject_labels)
    for version in projection.versions:
        if version.label not in subject:
            residuals.append(f"subject_binding_violation:label={version.label}")

    # Availability: missing content blocks positive verdict.
    if projection.coverage_missing_content > 0:
        residuals.append("availability_blocked_missing_content")

    if shadow_history.authorizes_mutation or projection.authorizes_mutation:
        residuals.append("authority_smuggle_authorizes_mutation")
    if shadow_history.replay_authorized or projection.replay_authorized:
        residuals.append("authority_smuggle_replay_authorized")
    if shadow_history.grants_execution_permit or projection.grants_execution_permit:
        residuals.append("authority_smuggle_grants_execution_permit")

    accepted = not residuals
    detail = (
        "E2 index conservation accepted (observation only; not serving authority)"
        if accepted
        else f"E2 index conservation blocked: {';'.join(residuals)[:360]}"
    )
    return FinlandE2IndexCheckAccount(
        history_root=shadow_history.history_root,
        projection_root=projection.projection_root,
        attempt_count=attempt_count,
        emit_version_deltas=emit_deltas,
        projected_versions=len(projection.versions),
        non_indexed_count=non_indexed,
        blocking_residuals=tuple(residuals),
        accepted=accepted,
        detail=detail,
    )
