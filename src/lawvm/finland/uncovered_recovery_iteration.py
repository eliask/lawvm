"""Candidate iteration policy for Finnish uncovered-body recovery."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Protocol, Tuple

from lawvm.core.coverage import CoverageGap
from lawvm.finland.body_coverage import BodyCoveragePayloadRef
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.ops import AmendmentOp, OpType


FI_PAYLOAD_FREE_CHAPTER_REPLACE_CHILD_RULE_ID = (
    "fi.recovery.payload_free_chapter_replace_child.v1"
)


class UncoveredCandidateProcessor(Protocol):
    """The mutation surface needed by candidate iteration."""

    def record_skip(
        self,
        reason: str,
        label: str,
        amend_chapter_label: Optional[str],
        amend_part_label: Optional[str] = None,
    ) -> None: ...

    def process_section_candidate(self, candidate: "UncoveredSectionCandidate") -> None: ...


@dataclass(frozen=True, slots=True)
class PegOwnedSectionTargets:
    """Section targets already owned by PEG-compiled operations."""

    by_chapter: frozenset[Tuple[Optional[str], str]]
    labels: frozenset[str]
    descendant_by_chapter: frozenset[Tuple[Optional[str], str]]
    descendant_labels: frozenset[str]
    # A whole-chapter REPLACE with no legal payload is only a structural claim:
    # its exact source-body children still need the uncovered-body recovery lane.
    # Keep this scope typed so an unrelated same-label section in another
    # explicitly named chapter cannot suppress those children.
    payload_free_chapter_replacements: frozenset[Tuple[Optional[str], str]] = frozenset()


@dataclass(frozen=True, slots=True)
class UncoveredSectionCandidate:
    """Typed candidate identity for uncovered-body section recovery."""

    label: str
    amend_chapter_label: Optional[str]
    amend_part_label: Optional[str]
    source_ref: BodyCoveragePayloadRef
    admission_rule_id: str = ""


def _is_payloadless_section_relabel_source(op: AmendmentOp, label: str) -> bool:
    """True when a whole-section RENUMBER's source label is not a payload claim."""
    selector = op.target_selector
    if (
        op.op_type != OpType.RENUMBER
        or selector.major_kind != "section"
        or any(
            segment.kind in {"subsection", "item"}
            for segment in selector.relative_path[1:]
        )
        or selector.special_raw is not None
        or op.lo is None
        or op.lo.destination is None
        or not op.lo.destination.path
    ):
        return False
    destination_leaf = op.lo.destination.leaf_label()
    return bool(destination_leaf) and _norm_num_token(destination_leaf) != label


def peg_owned_section_targets(ops: Iterable[AmendmentOp]) -> PegOwnedSectionTargets:
    """Return section labels already owned by deterministic PEG output."""
    targeted_sections: set[Tuple[Optional[str], str]] = set()
    targeted_labels: set[str] = set()
    descendant_sections: set[Tuple[Optional[str], str]] = set()
    descendant_labels: set[str] = set()
    payload_free_chapter_replacements: set[Tuple[Optional[str], str]] = set()
    for op in ops:
        selector = op.target_selector
        focus = selector.relative_path[0]
        focus_label = focus.label
        chapter = next(
            (segment.label for segment in selector.scope.path if segment.kind == "chapter"),
            None,
        )
        part = next(
            (segment.label for segment in selector.scope.path if segment.kind == "part"),
            None,
        )
        if (
            op.op_type == OpType.REPLACE
            and focus.kind == "chapter"
            and focus_label
            and op.lo is not None
            and op.lo.payload is None
            and op.lo.target.special is None
        ):
            payload_free_chapter_replacements.add(
                (part, _norm_num_token(focus_label))
            )
        if selector.major_kind == "section" and focus_label:
            label = _norm_num_token(focus_label)
            if _is_payloadless_section_relabel_source(op, label):
                continue
            is_descendant = any(
                segment.kind in {"subsection", "item"}
                for segment in selector.relative_path[1:]
            ) or selector.special_raw is not None
            if is_descendant:
                descendant_sections.add((chapter, label))
                descendant_labels.add(label)
            else:
                targeted_sections.add((chapter, label))
                targeted_labels.add(label)
    return PegOwnedSectionTargets(
        by_chapter=frozenset(targeted_sections),
        labels=frozenset(targeted_labels),
        descendant_by_chapter=frozenset(descendant_sections),
        descendant_labels=frozenset(descendant_labels),
        payload_free_chapter_replacements=frozenset(payload_free_chapter_replacements),
    )


def run_uncovered_candidate_iteration(
    *,
    supplemental_candidates: Iterable[CoverageGap],
    peg_owned_targets: PegOwnedSectionTargets,
    processor: UncoveredCandidateProcessor,
) -> None:
    """Enumerate coverage gaps and dispatch valid section candidates.

    Non-section gaps and malformed gap records are ignored. PEG-owned sections
    are recorded as explicit skip findings because deterministic PEG output
    outranks uncovered-body recovery.
    """
    for gap in supplemental_candidates:
        unit = gap.unit
        if unit.kind != "section":
            continue
        label = unit.observed_label or ""
        if not label:
            continue
        chapter = unit.parent_label
        source_ref = unit.payload_ref
        if not isinstance(source_ref, BodyCoveragePayloadRef) or source_ref.unit_kind != "section":
            processor.record_skip("missing_source_payload_ref", label, chapter)
            continue
        if (chapter, label) in peg_owned_targets.by_chapter:
            processor.record_skip("peg_owned_same_chapter", label, chapter)
            continue
        chapter_has_payload_free_replace = (
            (source_ref.part or None, chapter)
            in peg_owned_targets.payload_free_chapter_replacements
            or (None, chapter)
            in peg_owned_targets.payload_free_chapter_replacements
        )
        if label in peg_owned_targets.labels and not chapter_has_payload_free_replace:
            processor.record_skip("peg_owned_label_collision", label, chapter)
            continue
        if (chapter, label) in peg_owned_targets.descendant_by_chapter:
            processor.record_skip("peg_owned_descendant_same_chapter", label, chapter)
            continue
        if label in peg_owned_targets.descendant_labels and not chapter_has_payload_free_replace:
            processor.record_skip("peg_owned_descendant_label_collision", label, chapter)
            continue
        processor.process_section_candidate(
            UncoveredSectionCandidate(
                label=label,
                amend_chapter_label=chapter,
                amend_part_label=source_ref.part,
                source_ref=source_ref,
                admission_rule_id=(
                    FI_PAYLOAD_FREE_CHAPTER_REPLACE_CHILD_RULE_ID
                    if chapter_has_payload_free_replace
                    else ""
                ),
            )
        )
