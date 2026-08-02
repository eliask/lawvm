"""Chapter-scaffold recovery operations for Finnish uncovered-body replay."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lawvm.core import tree_ops as _tops
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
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


@dataclass(frozen=True, slots=True)
class UncoveredChapterMigratedSectionSnapshotOmissionProof:
    """Typed proof that a complete migrated snapshot omits prior subsections."""

    migration: ChapterMembershipMigration
    base_subsection_labels: tuple[str, ...]
    payload_subsection_labels: tuple[str, ...]
    omitted_subsection_labels: tuple[str, ...]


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


def prove_uncovered_chapter_migrated_section_snapshot_omissions(
    *,
    snapshot: LegalOperation,
    migration: ChapterMembershipMigration,
    base_ir: IRNode,
) -> UncoveredChapterMigratedSectionSnapshotOmissionProof | None:
    """Prove direct subsection omissions against the exact migrated source.

    The proof is deliberately downstream of the emitted snapshot operation: only
    an operation carrying this lane's witness rule and explicit complete-payload
    marker can report a destructive shape-loss risk.  A live-state comparison
    alone is not enough because it would conflate an incomplete recovery payload
    with a source-owned complete snapshot.
    """

    if (
        snapshot.witness_rule_id
        != FI_RECOVERY_UNCOVERED_CHAPTER_MIGRATED_SECTION_SNAPSHOT_RULE_ID
        or snapshot.action is not StructuralAction.REPLACE
        or snapshot.payload is None
        or snapshot.payload.kind is not IRNodeKind.SECTION
        or snapshot.payload.attrs.get("lawvm_payload_completeness_kind")
        != "complete"
        or snapshot.target.path != migration.to_legal_path
    ):
        return None
    base_section = _tops.resolve(base_ir, migration.from_path)
    if base_section is None or base_section.kind is not IRNodeKind.SECTION:
        return None

    def _direct_subsection_labels(node: IRNode) -> tuple[str, ...]:
        labels: list[str] = []
        seen: set[str] = set()
        for child in node.children:
            if child.kind is not IRNodeKind.SUBSECTION or not child.label:
                continue
            normalized = _norm_num_token(child.label)
            if normalized in seen:
                continue
            seen.add(normalized)
            labels.append(child.label)
        return tuple(labels)

    base_labels = _direct_subsection_labels(base_section)
    payload_labels = _direct_subsection_labels(snapshot.payload)
    payload_norms = {_norm_num_token(label) for label in payload_labels}
    omitted_labels = tuple(
        label
        for label in base_labels
        if _norm_num_token(label) not in payload_norms
    )
    if not omitted_labels:
        return None
    return UncoveredChapterMigratedSectionSnapshotOmissionProof(
        migration=migration,
        base_subsection_labels=base_labels,
        payload_subsection_labels=payload_labels,
        omitted_subsection_labels=omitted_labels,
    )
