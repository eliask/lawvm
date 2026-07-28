"""Chapter-scaffold recovery operations for Finnish uncovered-body replay."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lawvm.core.ir import IRNode, LegalAddress, OperationSource
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.amendment_chapter_precreate import ChapterMembershipMigration
from lawvm.finland.helpers import _norm_num_token

FI_RECOVERY_UNCOVERED_CHAPTER_SCAFFOLD_RULE_ID = "fi.recovery.uncovered_chapter_scaffold"
FI_RECOVERY_UNCOVERED_CHAPTER_MIGRATED_SECTION_SNAPSHOT_RULE_ID = (
    "fi.recovery.uncovered_chapter_migrated_section_snapshot"
)


@dataclass(frozen=True, slots=True)
class UncoveredChapterScaffoldDraft:
    """Draft fields for a synthetic chapter LegalOperation recovery."""

    op_id: str
    path: tuple[tuple[str, str], ...]
    payload: IRNode
    source: Optional[OperationSource]
    amendment_id: str


@dataclass(frozen=True, slots=True)
class UncoveredChapterMigratedSectionSnapshotDraft:
    """Exact destination section state proved by a chapter-membership migration."""

    migration: ChapterMembershipMigration
    payload: IRNode
    source: OperationSource
    amendment_id: str


def build_uncovered_chapter_scaffold_lo(draft: UncoveredChapterScaffoldDraft) -> _LegalOperation:
    """Build a chapter-scaffold LegalOperation with explicit recovery witness.

    Uncovered-body replay sometimes has to materialize a chapter container before
    section-level recovered ops can attach to it. That scaffold is still legal
    state, so it carries a stable recovery rule ID instead of being an anonymous
    LegalOperation side effect.
    """
    return _LegalOperation(
        op_id=draft.op_id,
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=draft.path),
        payload=draft.payload,
        source=draft.source,
        group_id=f"finland-johto:{draft.amendment_id}",
        witness_rule_id=FI_RECOVERY_UNCOVERED_CHAPTER_SCAFFOLD_RULE_ID,
    )


def build_uncovered_chapter_migrated_section_snapshot_lo(
    draft: UncoveredChapterMigratedSectionSnapshotDraft,
) -> _LegalOperation:
    """Build one exact section snapshot at a typed migration destination.

    The chapter scaffold remains only a container seam.  It does not authorize
    descendant state.  This builder accepts only an exact section destination
    already proved by ``ChapterMembershipMigration`` and stamps the resolved
    post-apply section as a complete section snapshot.
    """

    failure_reason = uncovered_chapter_migrated_section_snapshot_failure_reason(
        draft
    )
    if failure_reason is not None:
        messages = {
            "exact_section_destination_unresolved": (
                "migrated chapter child snapshot requires an exact section destination"
            ),
            "destination_payload_not_section": (
                "migrated chapter child snapshot payload must be a section"
            ),
            "source_witness_unqualified": (
                "migrated chapter child snapshot requires matching source statute "
                "and explicit effective-date witnesses"
            ),
            "destination_payload_label_mismatch": (
                "migrated chapter child snapshot payload label must match its "
                "typed migration destination"
            ),
        }
        raise ValueError(messages[failure_reason])
    destination = draft.migration.to_legal_path
    destination_label = destination[-1][1]
    attrs = dict(draft.payload.attrs)
    attrs["lawvm_tail_policy"] = "replace_if_target_scope_requires"
    attrs["lawvm_payload_completeness_kind"] = "complete"
    payload = IRNode(
        kind=draft.payload.kind,
        label=draft.payload.label,
        text=draft.payload.text,
        attrs=attrs,
        children=draft.payload.children,
    )
    chapter_label = next(
        (label for kind, label in destination if kind == "chapter"),
        "root",
    )
    return _LegalOperation(
        op_id=(
            "uncov_chapter_migrated_section_snapshot_"
            f"{chapter_label}_{destination_label}"
        ),
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=destination),
        payload=payload,
        source=draft.source,
        group_id=f"finland-johto:{draft.amendment_id}",
        witness_rule_id=(
            FI_RECOVERY_UNCOVERED_CHAPTER_MIGRATED_SECTION_SNAPSHOT_RULE_ID
        ),
    )


def uncovered_chapter_migrated_section_snapshot_failure_reason(
    draft: UncoveredChapterMigratedSectionSnapshotDraft,
) -> str | None:
    """Return the exact proof missing from a proposed migrated-section snapshot."""

    destination = draft.migration.to_legal_path
    if not destination or destination[-1][0] != "section":
        return "exact_section_destination_unresolved"
    if draft.payload.kind is not IRNodeKind.SECTION:
        return "destination_payload_not_section"
    if (
        not draft.source.statute_id
        or draft.source.statute_id != draft.amendment_id
        or not draft.source.effective
    ):
        return "source_witness_unqualified"
    destination_label = destination[-1][1]
    if (
        not draft.payload.label
        or _norm_num_token(draft.payload.label)
        != _norm_num_token(destination_label)
    ):
        return "destination_payload_label_mismatch"
    return None
