"""Finland E2 parity disposition records (evidence only).

Typed outcomes for the closed Replace-family no-reexecution slice.  Green
parity does not mint a portable permit or flip serving B→C.  Prefer honest
disposition / B+ over fake pass.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.finland.e2_index_projector import FinlandE2IndexProjectionResult
from lawvm.finland.e2_shadow_history import FinlandE2ShadowHistory
from lawvm.substrate.roots import leaf_hash

_DISPOSITION_DOMAIN = "fi.e2_parity_disposition.v1"


class FinlandE2DispositionKind(StrEnum):
    """Exact E2 slice disposition classes."""

    PASSED = "passed"
    MISSING_HISTORY_FIELD = "missing_history_field"
    MISSING_CONTENT_RETENTION = "missing_content_retention"
    SEMANTIC_REEXECUTION_REQUIRED = "semantic_reexecution_required"
    INCUMBENT_INDEX_LOSS = "incumbent_index_loss"
    SUBJECT_NOT_CLOSED = "subject_not_closed"


@dataclass(frozen=True, slots=True)
class FinlandE2ParityDisposition:
    """One typed E2 disposition for strategic review (non-authority)."""

    kind: FinlandE2DispositionKind
    missing_field: str | None
    legitimate_owner: str | None
    enrichment_attempted: bool
    b_plus_selected: bool
    detail: str
    primary_witness: str
    second_witness: str
    disposition_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.kind) is not FinlandE2DispositionKind:
            raise TypeError("kind must be exactly FinlandE2DispositionKind")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("detail must be non-empty text of at most 400 characters")
        if self.b_plus_selected and self.kind not in {
            FinlandE2DispositionKind.SEMANTIC_REEXECUTION_REQUIRED,
            FinlandE2DispositionKind.INCUMBENT_INDEX_LOSS,
        }:
            raise ValueError("B+ requires semantic_reexecution_required or incumbent_index_loss")
        object.__setattr__(
            self,
            "disposition_root",
            leaf_hash(
                _DISPOSITION_DOMAIN,
                {
                    "kind": self.kind.value,
                    "missing_field": self.missing_field,
                    "legitimate_owner": self.legitimate_owner,
                    "enrichment_attempted": self.enrichment_attempted,
                    "b_plus_selected": self.b_plus_selected,
                    "detail": self.detail,
                    "primary_witness": self.primary_witness,
                    "second_witness": self.second_witness,
                },
            ),
        )


def diagnose_e2_projection_gaps(
    shadow_history: FinlandE2ShadowHistory,
    projection: FinlandE2IndexProjectionResult,
) -> FinlandE2DispositionKind | None:
    """Return the first typed gap disposition, or None when projection is intact."""

    if type(shadow_history) is not FinlandE2ShadowHistory:
        raise TypeError("shadow_history must be exactly FinlandE2ShadowHistory")
    if type(projection) is not FinlandE2IndexProjectionResult:
        raise TypeError("projection must be exactly FinlandE2IndexProjectionResult")
    if projection.coverage_missing_content > 0 or any(
        residual.startswith("e2_content_reference_unavailable")
        for residual in projection.residuals
    ):
        return FinlandE2DispositionKind.MISSING_CONTENT_RETENTION
    for wave in shadow_history.waves:
        for delta in wave.index_deltas:
            if delta.index_disposition.value != "emit_version":
                continue
            if delta.effective is None or delta.enacted is None:
                return FinlandE2DispositionKind.MISSING_HISTORY_FIELD
            if delta.after_content_ref is None:
                return FinlandE2DispositionKind.MISSING_CONTENT_RETENTION
    return None


def evaluate_e2_serving_timeline_parity(
    *,
    projection: FinlandE2IndexProjectionResult,
    serving_version_count_by_label: dict[str, int],
    enrichment_attempted: bool,
    primary_witness: str,
    second_witness: str,
) -> FinlandE2ParityDisposition:
    """Compare projected emit_version rows to serving B timeline version counts.

    Selected-family ``ResolvedOp`` deletion omitted ``lo_ops`` for the closed
    slice, so serving ``compile_timelines_ex`` often retains only base versions.
    That mismatch is ``incumbent_index_loss`` — not a fake pass and not a
    serving flip.  B+ may be recorded when reminting ops into the timeline
    compiler would recreate a second compiler / deleted bridge.
    """

    if type(projection) is not FinlandE2IndexProjectionResult:
        raise TypeError("projection must be exactly FinlandE2IndexProjectionResult")

    projected_labels = {version.label for version in projection.versions}
    if not projected_labels:
        return FinlandE2ParityDisposition(
            kind=FinlandE2DispositionKind.MISSING_CONTENT_RETENTION,
            missing_field="after_content_ref_or_emit_version",
            legitimate_owner="fi.structural_replace_transition.write_boundary",
            enrichment_attempted=enrichment_attempted,
            b_plus_selected=False,
            detail="projection emitted no versions for the claimed Replace slice",
            primary_witness=primary_witness,
            second_witness=second_witness,
        )

    incumbent_loss_labels: list[str] = []
    for label in sorted(projected_labels):
        serving_count = serving_version_count_by_label.get(label, 0)
        # Serving base-only typically has 1 version; projected amend adds >=1.
        # Loss means serving lacks a post-amend version attributable to the slice.
        if serving_count <= 1:
            incumbent_loss_labels.append(label)

    if incumbent_loss_labels:
        # Enrichment of temporal/content does not restore deleted lo_ops feed;
        # reminting LegalOperation for compile_timelines would recreate the
        # deleted selected-family history bridge → B+ for serving-history shape.
        return FinlandE2ParityDisposition(
            kind=FinlandE2DispositionKind.INCUMBENT_INDEX_LOSS,
            missing_field="serving_provision_timeline_amend_version",
            legitimate_owner="compile_timelines_ex / ProvisionTimeline (serving B)",
            enrichment_attempted=enrichment_attempted,
            b_plus_selected=enrichment_attempted,
            detail=(
                "shadow projects amend versions the incumbent timeline index lost "
                f"after selected-family lo_ops omission; labels={','.join(incumbent_loss_labels)}"
            )[:400],
            primary_witness=primary_witness,
            second_witness=second_witness,
        )

    return FinlandE2ParityDisposition(
        kind=FinlandE2DispositionKind.PASSED,
        missing_field=None,
        legitimate_owner=None,
        enrichment_attempted=enrichment_attempted,
        b_plus_selected=False,
        detail="projected amend versions have matching serving timeline population",
        primary_witness=primary_witness,
        second_witness=second_witness,
    )
