"""Pre-snapshot scope and action-family recovery for Finland group lowering."""

from __future__ import annotations

import re
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from typing import Optional, Sequence, cast

from lawvm.core import tree_ops as _tops
from lawvm.core.compile_result import StrictProfile
from lawvm.core.elaboration_context import TargetUnitKind
from lawvm.core.ir import IRNode
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.johto_scope_mentions import collect_johto_chapter_scope_mentions
from lawvm.finland.lowering_scope_recovery import (
    allow_unscoped_live_section_retarget,
    group_has_scope_source,
)
from lawvm.finland.ops import (
    AmendmentOp,
    FailedOp,
    OpType,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    normalize_scope_confidence,
    projection_scope_confidence,
    move_destination_from_unit_kind,
    _lo_with_path_update,
    _op_target_subsection_label,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.statute import ReplayState
from lawvm.finland.target_selector_facades import replace_target
from lawvm.core.quirks_disposition import QuirksDisposition


_REJECTED_OPERATION_MESSAGE = "operation rejected before apply"
_STAGE = "_compile_group"
_BODY_CHAPTER_INSERT_SCOPE_RULE_ID = "LOWER.BODY_CHAPTER_INSERT_SCOPE_CORRECTION"
_BODY_CHAPTER_STEM_OWNER_RULE_ID = (
    "LOWER.BODY_CHAPTER_INSERT_SCOPE_WITHHELD_STEM_OWNER"
)
_BODY_CHAPTER_MOVE_RULE_ID = "LOWER.BODY_CHAPTER_REPLACE_TO_INSERT_MOVE"
_BODY_CHAPTER_DECLARED_MOVE_RULE_ID = "LOWER.BODY_CHAPTER_DECLARED_MOVE_REPLACE"
_BODY_CHAPTER_DESCENDANT_SCOPE_RULE_ID = "LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION"
_ITEM_AS_SUBSECTION_TARGET_REWRITE_RULE_ID = "LOWER.ITEM_AS_SUBSECTION_TARGET_REWRITE"
_LIVE_SECTION_RETARGET_RULE_ID = "LOWER.CARRY_FORWARD_LIVE_SECTION_RETARGET"
_RETARGETED_BODY_PAYLOAD_SURFACE_SCOPE_RULE_ID = (
    "LOWER.RETARGETED_BODY_PAYLOAD_SURFACE_SCOPE"
)
_FI_LABEL_TOKEN = r"\d{1,4}\s{0,3}[a-z]?"
_FI_RANGE_DASH = r"[\-\u2010-\u2015]"
_COMBINED_ROOT_INSERT_CHAPTER_SECTION_RANGE_RE = re.compile(
    rf"\buusi\s+(?P<chapter_start>{_FI_LABEL_TOKEN})\s*{_FI_RANGE_DASH}\s*"
    rf"(?P<chapter_end>{_FI_LABEL_TOKEN})\s+luku\s+ja\s+"
    rf"(?P<section_start>{_FI_LABEL_TOKEN})\s*{_FI_RANGE_DASH}\s*"
    rf"(?P<section_end>{_FI_LABEL_TOKEN})\s*§",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class CompileGroupScopeRecoveryRequest:
    """Inputs for pre-snapshot scope/action recovery."""

    master: ReplayState
    target_unit_kind: TargetUnitKind
    target_norm: str
    target_chapter: Optional[str]
    target_part: Optional[str]
    group_ops: list[AmendmentOp]
    inserted_chapter_labels: set[str]
    source_model: AmendmentSourceModel
    strict_profile: Optional[StrictProfile]
    johto: str = ""
    amendment_group_ops: tuple[AmendmentOp, ...] = ()


@dataclass(frozen=True, slots=True)
class CompileGroupScopeRecoveryResult:
    """Recovered scope/action state for later compile-group phases."""

    effective_target_chapter: Optional[str]
    effective_target_part: Optional[str]
    surface_target_chapter: Optional[str]
    surface_target_part: Optional[str]
    group_ops: list[AmendmentOp]
    blocked: bool = False


@dataclass(frozen=True, slots=True)
class _ScopeRecoveryTargetView:
    """Typed target fields used by pre-snapshot scope recovery."""

    target_unit_kind: TargetUnitKind
    target_part: str | None
    target_chapter: str | None
    target_section: str
    target_paragraph: int | None
    target_item: str | None
    target_subitem: str | None
    target_special: str | None


def _scope_recovery_target_view(op: AmendmentOp) -> _ScopeRecoveryTargetView:
    """Read scope-recovery fields from the owned typed selector."""

    selector = op.target_selector
    focus = selector.relative_path[0]
    paragraph_label = next(
        (
            segment.label
            for segment in selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )
    return _ScopeRecoveryTargetView(
        target_unit_kind=cast(TargetUnitKind, selector.major_kind),
        target_part=next(
            (segment.label for segment in selector.scope.path if segment.kind == "part"),
            None,
        ),
        target_chapter=next(
            (
                segment.label
                for segment in selector.scope.path
                if segment.kind == "chapter"
            ),
            None,
        ),
        target_section=focus.label,
        target_paragraph=(
            int(paragraph_label) if paragraph_label is not None else None
        ),
        target_item=next(
            (segment.label for segment in selector.relative_path if segment.kind == "item"),
            None,
        ),
        target_subitem=next(
            (
                segment.label
                for segment in selector.relative_path
                if segment.kind == "subitem"
            ),
            None,
        ),
        target_special=selector.special_raw,
    )


@dataclass(frozen=True, slots=True)
class SameAmendmentStemScopeOwner:
    """Typed proof that a suffix section follows its separately owned stem."""

    target_label: str
    target_chapter: str
    target_op_id: str
    stem_label: str
    stem_op_id: str
    stem_scope_rule_id: str
    stem_scope_source: ScopeResolutionSource
    stem_op_type: OpType


def _rejected_operation_findings(failed_ops: list[FailedOp]) -> tuple[Finding, ...]:
    findings: list[Finding] = []
    for failed in failed_ops:
        findings.append(
            Finding(
                kind="ELAB.REJECTED_OPERATION",
                role="observation",
                stage=_STAGE,
                detail={**failed.as_detail(), "message": _REJECTED_OPERATION_MESSAGE},
                source_statute=failed.amendment_id,
                blocking=False,
            )
        )
    for failed in failed_ops:
        findings.append(
            Finding(
                kind="ELAB.STRICT_REJECTED_OPERATION",
                role="obligation",
                stage=_STAGE,
                detail={**failed.as_detail(), "message": _REJECTED_OPERATION_MESSAGE},
                source_statute=failed.amendment_id,
                blocking=True,
            )
        )
    return tuple(findings)


def _source_statute(group_ops: list[AmendmentOp]) -> str:
    return next((str(op.source_statute or "") for op in group_ops if op.source_statute), "")


def _group_has_explicit_chapter_scope(group_ops: list[AmendmentOp]) -> bool:
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        witness = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=target.target_chapter,
        )
        if witness is not None and witness.is_explicit and witness.resolved_chapter:
            return True
    return False


def _same_amendment_stem_scope_owner(
    request: CompileGroupScopeRecoveryRequest,
) -> SameAmendmentStemScopeOwner | None:
    """Prove a suffix target's scope from typed same-amendment operations.

    A raw body wrapper may carry sections that payload normalization assigns to
    separately scoped operations.  Once the frontend has bound a letter-suffix
    insert to the same chapter as its stem, compile-group scope recovery must
    not reinterpret the raw wrapper as a competing owner.  The proof is
    deliberately narrow: one whole-section suffix INSERT with the named
    same-amendment-stem witness, plus one whole-section stem operation carrying
    the same resolved chapter.
    """

    target_match = re.fullmatch(
        r"(?P<stem>\d+)[a-z]+",
        _norm_num_token(request.target_norm),
        re.I,
    )
    target_chapter = _norm_num_token(request.target_chapter or "")
    if target_match is None or not target_chapter:
        return None

    target_ops: list[AmendmentOp] = []
    for op in request.group_ops:
        target = _scope_recovery_target_view(op)
        witness = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=target.target_chapter,
        )
        if (
            op.op_type is OpType.INSERT
            and target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "")
            == _norm_num_token(request.target_norm)
            and target.target_paragraph is None
            and not target.target_item
            and not target.target_special
            and witness is not None
            and witness.tag == "chapter_scope_from_same_amendment_stem"
            and _norm_num_token(witness.resolved_chapter or "") == target_chapter
        ):
            target_ops.append(op)
    if len(target_ops) != 1:
        return None

    stem_label = target_match.group("stem")
    stem_ops: list[tuple[AmendmentOp, ScopeConfidence]] = []
    for op in request.amendment_group_ops:
        target = _scope_recovery_target_view(op)
        witness = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=target.target_chapter,
        )
        if (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == stem_label
            and target.target_paragraph is None
            and not target.target_item
            and not target.target_special
            and witness is not None
            and _norm_num_token(witness.resolved_chapter or "") == target_chapter
            and _norm_num_token(target.target_part or "")
            == _norm_num_token(request.target_part or "")
        ):
            stem_ops.append((op, witness))
    if len(stem_ops) != 1:
        return None

    target_op = target_ops[0]
    stem_op, stem_witness = stem_ops[0]
    target_op_id = str(target_op.op_id or "")
    stem_op_id = str(stem_op.op_id or "")
    if not target_op_id or not stem_op_id:
        return None
    return SameAmendmentStemScopeOwner(
        target_label=_norm_num_token(request.target_norm),
        target_chapter=target_chapter,
        target_op_id=target_op_id,
        stem_label=stem_label,
        stem_op_id=stem_op_id,
        stem_scope_rule_id=stem_witness.tag,
        stem_scope_source=stem_witness.source,
        stem_op_type=stem_op.op_type,
    )


def _pseudo_chapter_body_scope_overrides_stem_owner(
    request: CompileGroupScopeRecoveryRequest,
    owner: SameAmendmentStemScopeOwner,
    *,
    body_chapter: str | None,
) -> bool:
    """Prove that a pseudo-chapter body scope owns the suffix insertion.

    A same-amendment stem fallback remains authoritative for an ordinary
    wrapper, but an explicitly scoped stem alongside a pseudo-chapter marker
    is a different typed shape: the source body has declared a pseudo-chapter
    container and carries the exact suffix beneath it.  Require all three
    facts (explicit-chunk stem, pseudo-chapter marker, unique exact source-body
    lookup) before allowing that source scope to outrank the late stem
    fallback.  This keeps the existing foreign-wrapper guard intact for
    live-stem cases.
    """
    if body_chapter is None:
        return False
    if owner.stem_scope_source is not ScopeResolutionSource.EXPLICIT_CHUNK:
        return False
    if not request.source_model.body_has_pseudo_chapter_marker(body_chapter):
        return False
    lookup = request.source_model.lookup_body_unit(
        "section",
        request.target_norm,
        target_chapter=body_chapter,
        target_part=request.target_part,
    )
    return lookup.lookup_status == "unique"


def _group_has_witness_rule(group_ops: list[AmendmentOp], rule_id: str) -> bool:
    return any(op.witness_rule_id == rule_id for op in group_ops)


def _group_has_scope_that_overrides_body_wrapper(
    group_ops: list[AmendmentOp],
    *,
    target_chapter: str,
) -> bool:
    """Return True when earlier scope recovery owns a non-body target chapter."""
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        witness = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=target.target_chapter,
        )
        if (
            witness is not None
            and witness.resolved_chapter == target_chapter
            and witness.source
            in {
                ScopeResolutionSource.LIVE_STEM_HOST,
                ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            }
        ):
            return True
    return False


def _group_has_live_scoped_target_path(
    master: ReplayState,
    group_ops: list[AmendmentOp],
    *,
    target_norm: str,
    target_chapter: str,
    target_part: Optional[str],
) -> bool:
    if master.find_section_path(target_norm, target_chapter, target_part) is None:
        return False
    matching_ops = []
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == target_norm
        ):
            matching_ops.append(op)
    if not matching_ops:
        return False
    for op in matching_ops:
        target = _scope_recovery_target_view(op)
        if target.target_chapter != target_chapter:
            return False
        if op.lo is None:
            return False
        lo_chapter = next((label for kind, label in op.lo.target.path if kind == "chapter"), None)
        if lo_chapter != target_chapter:
            return False
    return True


def _group_has_declared_move_destination(
    group_ops: Sequence[AmendmentOp],
    *,
    target_norm: str,
) -> bool:
    """Return whether this target is already owned by a typed move rider.

    A move-clause target is the *destination* address.  The pre-snapshot live
    tree may still contain the same-labelled provision under its old chapter,
    but that old path is the source identity consumed by replay; it is not a
    scope-recovery candidate.  Keep this check on the typed
    ``AmendmentOp``/``LegalOperation`` carriers so a raw-text predicate cannot
    authorize a destination or suppress an otherwise valid recovery.
    """
    wanted = _norm_num_token(target_norm)
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == wanted
            and op.move_clause_target_unit_kind in {"chapter", "part"}
            and op.lo is not None
            and op.lo.move_destination is not None
        ):
            return True
    return False


def _group_has_whole_section_replace(group_ops: Sequence[AmendmentOp]) -> bool:
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if (
            op.op_type == OpType.REPLACE
            and target.target_unit_kind == "section"
            and bool(target.target_section)
            and target.target_paragraph is None
            and not target.target_item
            and not target.target_special
        ):
            return True
    return False


def _source_body_is_single_mixed_chapter_wrapper(
    source_model: AmendmentSourceModel,
    body_chapter: str,
    master: ReplayState,
) -> bool:
    return source_model.body_chapter_is_single_mixed_wrapper(body_chapter, master)


def _label_in_closed_range(label: str, start: str, end: str) -> bool:
    label_key = _tops.default_label_sort_key(_norm_num_token(label))
    start_key = _tops.default_label_sort_key(_norm_num_token(start))
    end_key = _tops.default_label_sort_key(_norm_num_token(end))
    if end_key < start_key:
        start_key, end_key = end_key, start_key
    return start_key <= label_key <= end_key


def _combined_root_insert_range_owns_section(
    source_model: AmendmentSourceModel,
    *,
    body_chapter: str,
    target_norm: str,
) -> bool:
    """Return True for formulas like ``uusi 5a-5c luku ja 20a-20h §``.

    In that family the trailing section range belongs to the newly inserted
    chapter range's body wrapper.  A live stem-host guess is weaker evidence
    than this explicit combined source range.
    """
    preamble = source_model.preamble_text()
    if "luku" not in preamble or "§" not in preamble:
        return False
    # lawvm-regex: owning_parser recognizes the combined chapter-range + section-range source formula to decide range-ownership; produces a typed scope verdict + Finding, mints no op
    for match in _COMBINED_ROOT_INSERT_CHAPTER_SECTION_RANGE_RE.finditer(preamble):
        if not _label_in_closed_range(
            body_chapter,
            match.group("chapter_start"),
            match.group("chapter_end"),
        ):
            continue
        if _label_in_closed_range(
            target_norm,
            match.group("section_start"),
            match.group("section_end"),
        ):
            return True
    return False


def _live_chapter_has_no_section_children(master: ReplayState, chapter_label: str) -> bool:
    chapter = master.find_chapter(chapter_label)
    if chapter is None:
        return False
    return not any(child.kind is IRNodeKind.SECTION for child in chapter.children)


def _body_chapter_corrected_ops(
    group_ops: list[AmendmentOp],
    *,
    target_norm: str,
    target_chapter: Optional[str],
    resolved_body_part: Optional[str],
    resolved_body_chapter: str,
    body_chapter_move_from: Optional[str] = None,
) -> list[AmendmentOp]:
    rewritten: list[AmendmentOp] = []
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if not (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == target_norm
            and target.target_chapter == target_chapter
        ):
            rewritten.append(op)
            continue
        resolved_part = (
            resolved_body_part
            if resolved_body_part is not None
            else target.target_part
        )
        rewritten.append(
            dc_replace(
                op,
                **replace_target(
                    op,
                    target_part=resolved_part,
                    target_chapter=resolved_body_chapter,
                ),
                body_chapter_move_from=body_chapter_move_from or op.body_chapter_move_from,
                scope_confidence=normalize_scope_confidence(
                    projection_scope_confidence(
                        scope_confidence=op.scope_confidence,
                        scope_provenance_tags=op.scope_provenance_tags,
                        resolved_chapter=resolved_body_chapter,
                    ),
                    resolved_chapter=resolved_body_chapter,
                ),
                lo=(
                    _lo_with_path_update(
                        op.lo,
                        part=resolved_part,
                        chapter=resolved_body_chapter,
                    )
                    if op.lo is not None
                    else op.lo
                ),
            )
        )
    return rewritten


def _replace_to_insert_ops(
    group_ops: list[AmendmentOp],
    *,
    target_norm: str,
    target_chapter: str,
    replacement_chapter: str,
) -> list[AmendmentOp]:
    rewritten: list[AmendmentOp] = []
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if not (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == target_norm
            and target.target_chapter == target_chapter
            and op.op_type == OpType.REPLACE
        ):
            rewritten.append(op)
            continue
        rewritten.append(
            dc_replace(
                op,
                op_type=OpType.INSERT,
                **replace_target(
                    op,
                    target_chapter=replacement_chapter,
                    target_special=None,
                ),
                body_chapter_move_from=target_chapter,
                scope_confidence=normalize_scope_confidence(
                    projection_scope_confidence(
                        scope_confidence=op.scope_confidence,
                        scope_provenance_tags=op.scope_provenance_tags,
                        resolved_chapter=replacement_chapter,
                    ),
                    resolved_chapter=replacement_chapter,
                ),
                lo=(
                    dc_replace(
                        (_tmp_lo := _lo_with_path_update(op.lo, chapter=replacement_chapter)),
                        action=StructuralAction.INSERT,
                        target=dc_replace(_tmp_lo.target, special=None),
                    )
                    if op.lo is not None
                    else op.lo
                ),
            )
        )
    return rewritten


def _replace_to_declared_move_ops(
    group_ops: list[AmendmentOp],
    *,
    target_norm: str,
    target_chapter: str,
    replacement_chapter: str,
) -> list[AmendmentOp]:
    rewritten: list[AmendmentOp] = []
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if not (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == target_norm
            and target.target_chapter == target_chapter
            and op.op_type == OpType.REPLACE
        ):
            rewritten.append(op)
            continue
        rewritten_lo = None
        if op.lo is not None:
            moved_lo = _lo_with_path_update(op.lo, chapter=replacement_chapter)
            rewritten_lo = dc_replace(
                moved_lo,
                action=StructuralAction.REPLACE,
                target=dc_replace(moved_lo.target, special=None),
                move_destination=move_destination_from_unit_kind(
                    dc_replace(moved_lo.target, special=None), "chapter"
                ),
                provenance_tags=tuple(moved_lo.provenance_tags)
                + ("body_chapter_declared_move_replace",),
            )
        rewritten.append(
            dc_replace(
                op,
                **replace_target(
                    op,
                    target_chapter=replacement_chapter,
                    target_special=None,
                ),
                move_clause_target_unit_kind="chapter",
                body_chapter_move_from=target_chapter,
                scope_confidence=normalize_scope_confidence(
                    projection_scope_confidence(
                        scope_confidence=op.scope_confidence,
                        scope_provenance_tags=op.scope_provenance_tags,
                        resolved_chapter=replacement_chapter,
                    ),
                    resolved_chapter=replacement_chapter,
                ),
                lo=rewritten_lo,
            )
        )
    return rewritten


def _retargeted_live_section_ops(
    group_ops: list[AmendmentOp],
    *,
    target_norm: str,
    target_chapter: Optional[str],
    live_chapter: str,
    live_part: Optional[str],
    stale_part: Optional[str],
    retarget_scope_source: str,
) -> list[AmendmentOp]:
    rewritten: list[AmendmentOp] = []
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if not (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == target_norm
            and target.target_chapter == target_chapter
        ):
            rewritten.append(op)
            continue
        rewritten.append(
            dc_replace(
                op,
                **replace_target(
                    op,
                    target_part=live_part,
                    target_chapter=live_chapter,
                ),
                scope_confidence=(
                    ScopeConfidence(
                        tag="body_container_membership_rewrite",
                        source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
                        confidence=ScopeResolutionConfidence.REWRITTEN,
                        resolved_chapter=live_chapter,
                    )
                    if retarget_scope_source == "explicit_chunk"
                    else normalize_scope_confidence(
                        projection_scope_confidence(
                            scope_confidence=op.scope_confidence,
                            scope_provenance_tags=op.scope_provenance_tags,
                            resolved_chapter=live_chapter,
                        ),
                        resolved_chapter=live_chapter,
                    )
                ),
                lo=(
                    dc_replace(
                        _lo_with_path_update(op.lo, part=live_part, chapter=live_chapter),
                        provenance_tags=tuple(
                            _lo_with_path_update(
                                op.lo,
                                part=live_part,
                                chapter=live_chapter,
                            ).provenance_tags
                        )
                        + tuple(
                            tag
                            for tag in (
                                f"body_part_retargeted_from:{stale_part}" if stale_part else "",
                                f"body_chapter_retargeted_from:{target_chapter}" if target_chapter else "",
                            )
                            if tag
                        ),
                    )
                    if op.lo is not None
                    else op.lo
                ),
            )
        )
    return rewritten


def _section_has_subsection_label(section: object, label: str) -> bool:
    wanted = _norm_num_token(label)
    return any(
        child.kind is IRNodeKind.SUBSECTION
        and child.label is not None
        and _norm_num_token(child.label) == wanted
        for child in getattr(section, "children", ())
    )


def _section_subsection_has_paragraph_children(
    section: object,
    subsection_label: int | str | None,
) -> bool:
    if subsection_label is None:
        return False
    wanted = _norm_num_token(str(subsection_label))
    for child in getattr(section, "children", ()):
        if (
            child.kind is IRNodeKind.SUBSECTION
            and child.label is not None
            and _norm_num_token(child.label) == wanted
        ):
            return any(grandchild.kind is IRNodeKind.PARAGRAPH for grandchild in child.children)
    return False


def _section_is_definition_entry_list(section: object) -> bool:
    """Return True for FI sections whose numbered children are definition entries."""
    heading_text = " ".join(
        str(getattr(child, "text", "") or "")
        for child in getattr(section, "children", ())
        if child.kind is IRNodeKind.HEADING
    ).casefold()
    return "määritel" in heading_text


def _source_payload_has_subsection_label(
    source_model: AmendmentSourceModel,
    *,
    target_norm: str,
    target_chapter: Optional[str],
    target_part: Optional[str],
    subsection_label: str,
) -> bool:
    lookups = (
        source_model.lookup_payload_ir(
            "section",
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        ),
        source_model.lookup_payload_ir("section", target_norm),
    )
    wanted = _norm_num_token(subsection_label)

    def _node_text(node: IRNode) -> str:
        pieces: list[str] = []

        def _walk(current: IRNode) -> None:
            text = current.text
            if text:
                pieces.append(str(text))
            for child in current.children:
                _walk(child)

        _walk(node)
        return " ".join(" ".join(pieces).split())

    def _text_starts_with_entry_label(text: str) -> bool:
        normalized_text = " ".join(str(text or "").strip().lower().split())
        if not normalized_text:
            return False
        variants = {wanted}
        if len(wanted) > 1 and wanted[-1:].isalpha() and wanted[:-1].isdigit():
            variants.add(f"{wanted[:-1]} {wanted[-1]}")
        return any(
            normalized_text.startswith(f"{variant}.")
            or normalized_text.startswith(f"{variant} ")
            for variant in variants
        )

    return any(
        lookup.payload_ir is not None
        and any(
            (
                child.kind is IRNodeKind.SUBSECTION
                and (
                    (child.label is not None and _norm_num_token(child.label) == wanted)
                    or _text_starts_with_entry_label(_node_text(child))
                )
            )
            or (
                child.kind is IRNodeKind.SUBSECTION
                and any(
                    grandchild.kind is IRNodeKind.PARAGRAPH
                    and grandchild.label is not None
                    and _norm_num_token(grandchild.label) == wanted
                    for grandchild in child.children
                )
            )
            for child in lookup.payload_ir.children
        )
        for lookup in lookups
    )


def _item_as_subsection_rewritten_ops(
    request: CompileGroupScopeRecoveryRequest,
    result: CompileGroupScopeRecoveryResult,
) -> tuple[list[AmendmentOp], tuple[str, ...]]:
    section = request.master.find_section(
        request.target_norm,
        result.effective_target_chapter,
    )
    if section is None:
        return result.group_ops, ()
    rewritten: list[AmendmentOp] = []
    rewritten_op_ids: list[str] = []
    for op in result.group_ops:
        target = _scope_recovery_target_view(op)
        item_label = _norm_num_token(target.target_item or "")
        if not (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == request.target_norm
            and target.target_item
            and target.target_paragraph is not None
            and target.target_subitem is None
            and target.target_special is None
            and _section_is_definition_entry_list(section)
            and _source_payload_has_subsection_label(
                request.source_model,
                target_norm=request.target_norm,
                target_chapter=result.surface_target_chapter,
                target_part=result.surface_target_part,
                subsection_label=item_label,
            )
            and (
                _section_has_subsection_label(section, item_label)
                or (
                    op.op_type == OpType.INSERT
                    and not _section_subsection_has_paragraph_children(
                        section,
                        target.target_paragraph,
                    )
                )
            )
            and not _section_subsection_has_paragraph_children(section, target.target_paragraph)
        ):
            rewritten.append(op)
            continue
        rewritten_lo = (
            _lo_with_path_update(op.lo, subsection=item_label, item=None, subitem=None)
            if op.lo is not None
            else op.lo
        )
        rewritten.append(
            dc_replace(
                op,
                **replace_target(
                    op,
                    target_paragraph=None,
                    target_item=None,
                    target_subitem=None,
                ),
                lo=rewritten_lo,
            )
        )
        rewritten_op_ids.append(str(op.op_id or op.description()))
    return rewritten, tuple(rewritten_op_ids)


def _maybe_rewrite_item_targets_as_subsections(
    request: CompileGroupScopeRecoveryRequest,
    result: CompileGroupScopeRecoveryResult,
) -> PhaseResult[CompileGroupScopeRecoveryResult]:
    if request.target_unit_kind != "section":
        return PhaseResult(output=result)
    group_ops, rewritten_op_ids = _item_as_subsection_rewritten_ops(request, result)
    if not rewritten_op_ids:
        return PhaseResult(output=result)
    recovered = dc_replace(result, group_ops=group_ops)
    return PhaseResult(
        output=recovered,
        findings=(
            Finding(
                kind=_ITEM_AS_SUBSECTION_TARGET_REWRITE_RULE_ID,
                role="observation",
                stage=_STAGE,
                detail={
                    "rule_id": _ITEM_AS_SUBSECTION_TARGET_REWRITE_RULE_ID,
                    "phase": "lowering",
                    "family": "ontology_normalization",
                    "reason": "definition_section_source_and_live_encode_kohta_target_as_subsection_label",
                    "target_unit_kind": request.target_unit_kind,
                    "target_norm": request.target_norm,
                    "target_chapter": result.effective_target_chapter or "",
                    "target_part": result.effective_target_part or "",
                    "op_ids": rewritten_op_ids,
                    "strict_disposition": "allow",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
                source_statute=_source_statute(result.group_ops),
                blocking=False,
            ),
        ),
    )


def _body_chapter_is_stale_wrapper_for_unchaptered_letter_stem(
    request: CompileGroupScopeRecoveryRequest,
    *,
    body_chapter: str | None,
) -> bool:
    has_unscoped_insert = False
    for op in request.group_ops:
        target = _scope_recovery_target_view(op)
        if (
            op.op_type == OpType.INSERT
            and target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == request.target_norm
            and target.target_chapter is None
            and target.target_part == request.target_part
            and not target.target_paragraph
            and not target.target_item
            and not target.target_special
        ):
            has_unscoped_insert = True
            break
    if (
        body_chapter is None
        or request.target_unit_kind != "section"
        or request.target_chapter is not None
        or not has_unscoped_insert
    ):
        return False
    suffix_match = re.fullmatch(r"(?P<stem>\d+)[a-z]+", request.target_norm, re.I)
    if suffix_match is None:
        return False
    stem_norm = suffix_match.group("stem")
    stem_live_path = request.master.find_section_path(stem_norm, None, request.target_part)
    if stem_live_path is None and request.target_part is not None:
        stem_live_path = request.master.find_section_path(stem_norm, None, None)
    if stem_live_path is None or any(kind == "chapter" for kind, _label in stem_live_path):
        return False
    stem_body_scope = request.source_model.body_section_scope(stem_norm)
    if stem_body_scope is None:
        return False
    _stem_body_part, stem_body_chapter = stem_body_scope
    return stem_body_chapter == body_chapter


def _maybe_apply_body_chapter_insert_correction(
    request: CompileGroupScopeRecoveryRequest,
    result: CompileGroupScopeRecoveryResult,
) -> PhaseResult[CompileGroupScopeRecoveryResult]:
    if request.target_unit_kind != "section":
        return PhaseResult(output=result)
    body_scope = request.source_model.source_body_scope_for_section_target(request.target_norm)
    body_part = body_scope[0] if body_scope is not None else None
    body_chapter = body_scope[1] if body_scope is not None else None
    resolved_body_chapter = body_chapter
    carry_forward_scoped = group_has_scope_source(
        request.group_ops, ScopeResolutionSource.CARRY_FORWARD
    )
    same_amendment_stem_scoped = False
    for op in request.group_ops:
        target = _scope_recovery_target_view(op)
        witness = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=target.target_chapter,
        )
        if witness is not None and witness.tag == "chapter_scope_from_same_amendment_stem":
            same_amendment_stem_scoped = True
            break
    explicit_chapter_scoped = _group_has_explicit_chapter_scope(request.group_ops)
    body_chapter_is_subchapter = (
        body_chapter is not None
        and request.target_chapter is not None
        and re.fullmatch(rf"{re.escape(request.target_chapter)}[a-z]+", body_chapter, re.I)
        is not None
    )
    body_chapter_is_letter_suffix = (
        body_chapter is not None
        and re.fullmatch(r"\d+[a-z]+", body_chapter, re.I) is not None
    )
    inserted_chapter_labels = {
        _norm_num_token(label) for label in request.inserted_chapter_labels
    }
    body_chapter_is_inserted = (
        body_chapter is not None
        and _norm_num_token(body_chapter) in inserted_chapter_labels
    )
    body_chapter_is_source_container = (
        body_chapter is not None
        and (
            request.source_model.body_has_real_chapter_container(body_chapter)
            or request.source_model.body_has_pseudo_chapter_marker(body_chapter)
        )
    )
    stem_scope_owner = _same_amendment_stem_scope_owner(request)
    pseudo_chapter_scope_overrides_stem_owner = (
        stem_scope_owner is not None
        and _pseudo_chapter_body_scope_overrides_stem_owner(
            request,
            stem_scope_owner,
            body_chapter=body_chapter,
        )
    )
    if (
        stem_scope_owner is not None
        and body_chapter is not None
        and request.target_chapter is not None
        and _norm_num_token(body_chapter)
        != _norm_num_token(request.target_chapter)
        and body_chapter_is_inserted
        and body_chapter_is_source_container
        and not pseudo_chapter_scope_overrides_stem_owner
    ):
        finding = Finding(
            kind=_BODY_CHAPTER_STEM_OWNER_RULE_ID,
            role="observation",
            stage=_STAGE,
            detail={
                "rule_id": _BODY_CHAPTER_STEM_OWNER_RULE_ID,
                "phase": "lowering",
                "family": "target_resolution_recovery",
                "reason": (
                    "typed_same_amendment_stem_owner_blocks_raw_body_wrapper"
                ),
                "target_unit_kind": request.target_unit_kind,
                "target_norm": stem_scope_owner.target_label,
                "target_chapter": stem_scope_owner.target_chapter,
                "body_chapter": body_chapter,
                "target_op_id": stem_scope_owner.target_op_id,
                "stem_label": stem_scope_owner.stem_label,
                "stem_op_id": stem_scope_owner.stem_op_id,
                "stem_scope_rule_id": stem_scope_owner.stem_scope_rule_id,
                "stem_scope_source": stem_scope_owner.stem_scope_source.value,
                "stem_op_type": stem_scope_owner.stem_op_type.value,
                "blocking": False,
                "strict_disposition": "record",
                "quirks_disposition": QuirksDisposition.RECORD,
            },
            source_statute=_source_statute(result.group_ops),
            blocking=False,
        )
        return PhaseResult(output=result, findings=(finding,))
    live_stem_host_scoped = group_has_scope_source(
        request.group_ops, ScopeResolutionSource.LIVE_STEM_HOST
    )
    combined_root_insert_range_owns_section = (
        body_chapter is not None
        and _combined_root_insert_range_owns_section(
            request.source_model,
            body_chapter=body_chapter,
            target_norm=request.target_norm,
        )
    )
    body_chapter_is_empty_live_chapter = (
        body_chapter is not None
        and _live_chapter_has_no_section_children(request.master, body_chapter)
    )
    body_chapter_is_single_mixed_wrapper = (
        body_chapter is not None
        and _source_body_is_single_mixed_chapter_wrapper(
            request.source_model,
            body_chapter,
            request.master,
        )
    )
    body_wrapper_overridden_by_scope = (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter != request.target_chapter
        and body_chapter_is_single_mixed_wrapper
        and not (
            body_chapter_is_subchapter
            and body_chapter_is_inserted
            and live_stem_host_scoped
        )
        and _group_has_scope_that_overrides_body_wrapper(
            request.group_ops,
            target_chapter=request.target_chapter,
        )
    )
    body_wrapper_overridden_by_live_target = (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter != request.target_chapter
        and _group_has_live_scoped_target_path(
            request.master,
            request.group_ops,
            target_norm=request.target_norm,
            target_chapter=request.target_chapter,
            target_part=request.target_part,
        )
    )
    source_owned_inserted_subchapter_scope = (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter_is_subchapter
        and body_chapter_is_inserted
        and body_chapter_is_source_container
        and request.source_model.body_has_section(request.target_norm, target_chapter=body_chapter)
        and not carry_forward_scoped
    )
    source_owned_unscoped_inserted_chapter_scope = (
        body_chapter is not None
        and request.target_chapter is None
        and body_chapter_is_inserted
        and body_chapter_is_source_container
        and request.source_model.body_has_section(request.target_norm, target_chapter=body_chapter)
        and not explicit_chapter_scoped
        and not carry_forward_scoped
    )
    group_targets_whole_section = False
    for op in request.group_ops:
        target = _scope_recovery_target_view(op)
        if (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == request.target_norm
            and target.target_chapter == request.target_chapter
            and not target.target_paragraph
            and not target.target_item
            and not target.target_special
        ):
            group_targets_whole_section = True
            break
    source_owned_existing_chapter_insert_scope = (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter == request.target_chapter
        and group_targets_whole_section
        and any(op.op_type == OpType.INSERT for op in request.group_ops)
        and not explicit_chapter_scoped
        and not same_amendment_stem_scoped
        and not live_stem_host_scoped
        and request.source_model.body_has_real_chapter_container(body_chapter)
        and request.source_model.body_has_section(
            request.target_norm,
            target_chapter=body_chapter,
        )
    )
    source_owned_inserted_chapter_scope = (
        body_chapter is not None
        and request.target_chapter is not None
        and (
            source_owned_inserted_subchapter_scope
            or (
                (
                    (
                        body_chapter_is_inserted
                        and (
                            not live_stem_host_scoped
                            or combined_root_insert_range_owns_section
                        )
                    )
                    or body_chapter_is_empty_live_chapter
                )
                and not explicit_chapter_scoped
                and not carry_forward_scoped
            )
            or (
                carry_forward_scoped
                and not body_chapter_is_letter_suffix
                and body_chapter_is_inserted
            )
        )
        and body_chapter_is_source_container
        and not body_wrapper_overridden_by_scope
        and not body_wrapper_overridden_by_live_target
    )
    source_owned_existing_chapter_with_sibling_heading = (
        body_chapter is not None
        and live_stem_host_scoped
        and request.source_model.body_real_chapter_section_labels(body_chapter)
        == (_norm_num_token(request.target_norm),)
        and any(
            (
                (target := _scope_recovery_target_view(op)).target_unit_kind == "chapter"
                and target.target_section
                and _norm_num_token(target.target_section) == _norm_num_token(body_chapter)
                and str(target.target_special or "").strip() == "otsikko"
                and op.op_type in {OpType.REPLACE, OpType.INSERT}
            )
            for op in request.amendment_group_ops
        )
    )
    target_stem_match = re.fullmatch(r"(?P<stem>\d+)[a-z]+", request.target_norm, re.I)
    body_chapter_has_target_stem = (
        body_chapter is not None
        and target_stem_match is not None
        and request.source_model.body_has_section(
            target_stem_match.group("stem"),
            target_chapter=body_chapter,
        )
    )
    source_owned_existing_chapter_with_heading = (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter != request.target_chapter
        and live_stem_host_scoped
        and group_targets_whole_section
        and any(op.op_type == OpType.INSERT for op in request.group_ops)
        and not explicit_chapter_scoped
        and not carry_forward_scoped
        and request.source_model.body_has_real_chapter_container(body_chapter)
        and request.source_model.body_has_section(request.target_norm, target_chapter=body_chapter)
        and body_chapter_has_target_stem
        and any(
            (
                (target := _scope_recovery_target_view(op)).target_unit_kind == "chapter"
                and target.target_section
                and _norm_num_token(target.target_section) == _norm_num_token(body_chapter)
                and str(target.target_special or "").strip() == "otsikko"
                and op.op_type in {OpType.REPLACE, OpType.INSERT}
            )
            for op in request.amendment_group_ops
        )
        and not body_wrapper_overridden_by_scope
        and not body_wrapper_overridden_by_live_target
    )
    source_body_letter_run_scope_corroborated = (
        body_chapter is not None
        and _source_body_letter_run_scope_is_corroborated(request, body_chapter)
    )
    if (
        _group_has_whole_section_replace(request.group_ops)
        and not source_body_letter_run_scope_corroborated
    ):
        return PhaseResult(output=result)
    if _body_chapter_is_stale_wrapper_for_unchaptered_letter_stem(
        request,
        body_chapter=body_chapter,
    ):
        return PhaseResult(output=result)
    source_owned_existing_letter_run_scope = (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter != request.target_chapter
        and live_stem_host_scoped
        and group_targets_whole_section
        and any(op.op_type == OpType.INSERT for op in request.group_ops)
        and not explicit_chapter_scoped
        and not carry_forward_scoped
        and source_body_letter_run_scope_corroborated
    )
    source_owned_existing_chapter_scope = (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter != request.target_chapter
        and not explicit_chapter_scoped
        and not same_amendment_stem_scoped
        and not carry_forward_scoped
        and (
            not group_has_scope_source(
                request.group_ops, ScopeResolutionSource.LIVE_STEM_HOST
            )
            or source_owned_existing_chapter_with_sibling_heading
        )
        and request.source_model.body_has_real_chapter_container(body_chapter)
        and request.source_model.body_has_section(request.target_norm, target_chapter=body_chapter)
        and not body_wrapper_overridden_by_scope
        and not body_wrapper_overridden_by_live_target
    )
    source_owned_body_scope_over_prior_repeal_address = (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter != request.target_chapter
        and carry_forward_scoped
        and group_targets_whole_section
        and _group_has_witness_rule(
            request.group_ops,
            "fi_reinstated_section_scope_from_prior_repeal_address",
        )
        and request.source_model.body_has_real_chapter_container(body_chapter)
        and request.source_model.body_has_section(request.target_norm, target_chapter=body_chapter)
        and not body_wrapper_overridden_by_scope
        and not body_wrapper_overridden_by_live_target
    )
    if body_chapter is not None and (
        not source_owned_inserted_subchapter_scope
        and not source_owned_unscoped_inserted_chapter_scope
        and not source_owned_existing_chapter_insert_scope
        and group_targets_whole_section
        and (
            not request.target_chapter
            or body_chapter_is_subchapter
            or (not explicit_chapter_scoped and body_chapter == request.target_chapter)
        )
        and not source_body_letter_run_scope_corroborated
    ):
        sibling_consensus_scope = request.source_model.retarget_duplicate_body_section_scope_from_close_live_siblings(
            section_norm=request.target_norm,
            body_chapter=body_chapter,
            body_part=request.target_part,
            master=request.master,
        )
        if sibling_consensus_scope is not None:
            _sibling_part, sibling_chapter = sibling_consensus_scope
            if sibling_chapter != body_chapter:
                resolved_body_chapter = sibling_chapter
    if (
        body_chapter is not None
        and request.target_chapter is not None
        and body_chapter != request.target_chapter
        and carry_forward_scoped
        and group_targets_whole_section
        and _group_has_witness_rule(
            request.group_ops,
            "fi_reinstated_section_scope_from_prior_repeal_address",
        )
        and not source_owned_body_scope_over_prior_repeal_address
    ):
        return PhaseResult(output=result)
    if (
        body_chapter is not None
        and all(
            str(_scope_recovery_target_view(op).target_special or "").strip()
            == "otsikko"
            for op in result.group_ops
        )
    ):
        resolved_body_chapter = request.source_model.retarget_heading_insert_body_chapter_from_close_live_sibling(
            section_norm=request.target_norm,
            body_chapter=body_chapter,
            master=request.master,
        )
    if resolved_body_chapter is None or (
        resolved_body_chapter == (request.target_chapter or "")
        and (body_part is None or body_part == request.target_part)
    ):
        return PhaseResult(output=result)
    apply_correction = False
    if (
        body_chapter is not None
        and resolved_body_chapter != body_chapter
        and request.master.find("chapter", resolved_body_chapter) is not None
    ):
        apply_correction = True
    elif not request.target_chapter:
        apply_correction = (
            request.master.find("chapter", resolved_body_chapter) is not None
            or source_owned_unscoped_inserted_chapter_scope
        )
    elif source_owned_inserted_chapter_scope:
        apply_correction = True
    elif source_owned_existing_chapter_insert_scope:
        apply_correction = True
    elif source_owned_existing_chapter_scope:
        apply_correction = True
    elif source_owned_existing_chapter_with_heading:
        apply_correction = True
    elif source_owned_existing_letter_run_scope:
        apply_correction = True
    elif source_owned_body_scope_over_prior_repeal_address:
        apply_correction = True
    elif carry_forward_scoped:
        apply_correction = (
            re.fullmatch(rf"{re.escape(request.target_chapter)}[a-z]", resolved_body_chapter, re.I)
            is not None
        )
    if not apply_correction:
        return PhaseResult(output=result)
    corrected = dc_replace(
        result,
        effective_target_part=body_part if body_part is not None else result.effective_target_part,
        effective_target_chapter=resolved_body_chapter,
        group_ops=_body_chapter_corrected_ops(
            result.group_ops,
            target_norm=request.target_norm,
            target_chapter=request.target_chapter,
            resolved_body_part=body_part,
            resolved_body_chapter=resolved_body_chapter,
            body_chapter_move_from=(
                request.target_chapter if source_owned_existing_chapter_scope else None
            ),
        ),
    )
    finding = Finding(
        kind=_BODY_CHAPTER_INSERT_SCOPE_RULE_ID,
        role="observation",
        stage=_STAGE,
        detail={
            "rule_id": _BODY_CHAPTER_INSERT_SCOPE_RULE_ID,
            "phase": "lowering",
            "family": "target_resolution_recovery",
            "reason": "amendment_body_chapter_corrects_insert_target_scope",
            "target_unit_kind": request.target_unit_kind,
            "target_norm": request.target_norm,
            "target_chapter": request.target_chapter or "",
            "target_part": request.target_part or "",
            "body_chapter": body_chapter or "",
            "resolved_body_chapter": resolved_body_chapter,
            "stem_scope_overrides": (
                "typed_pseudo_chapter_exact_section"
                if pseudo_chapter_scope_overrides_stem_owner
                else "none"
            ),
            "blocking": True,
            "strict_disposition": "record",
            "quirks_disposition": QuirksDisposition.APPLY,
        },
        source_statute=_source_statute(result.group_ops),
        blocking=False,
    )
    return PhaseResult(output=corrected, findings=(finding,))


def _source_body_letter_run_scope_is_corroborated(
    request: CompileGroupScopeRecoveryRequest,
    body_chapter: str,
) -> bool:
    target_match = re.fullmatch(r"(?P<stem>\d+)[a-z]+", request.target_norm, re.I)
    if target_match is None:
        return False
    if not request.source_model.body_has_real_chapter_container(body_chapter):
        return False
    if not request.source_model.body_has_section(
        request.target_norm,
        target_chapter=body_chapter,
    ):
        return False

    stem = target_match.group("stem")
    target_norm = _norm_num_token(request.target_norm)
    for sibling_label in request.source_model.body_real_chapter_section_labels(body_chapter):
        sibling_norm = _norm_num_token(sibling_label)
        if sibling_norm == target_norm:
            continue
        if re.fullmatch(rf"{re.escape(stem)}[a-z]+", sibling_norm, re.I) is None:
            continue
        if request.master.find_section_path(
            sibling_norm,
            body_chapter,
            request.target_part,
        ) is not None:
            return True
    return False


def _replacement_ops(
    group_ops: list[AmendmentOp],
    *,
    target_norm: str,
    target_chapter: Optional[str],
) -> list[AmendmentOp]:
    replacements: list[AmendmentOp] = []
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == target_norm
            and target.target_chapter == target_chapter
            and op.op_type == OpType.REPLACE
            and not target.target_paragraph
            and not target.target_item
            and not target.target_special
        ):
            replacements.append(op)
    return replacements


def _johto_declares_move_destination(
    *,
    johto: str,
    section_label: str,
    destination_chapter: str,
) -> bool:
    destination_norm = _norm_num_token(destination_chapter).removesuffix("luku")
    section_norm = _norm_num_token(section_label)
    mentions = collect_johto_chapter_scope_mentions(johto)
    return any(
        _norm_num_token(moved.section_label) == section_norm
        and _norm_num_token(moved.destination_chapter_label).removesuffix("luku")
        == destination_norm
        for moved in mentions.moved_section_destinations
    )


def _maybe_apply_replace_to_insert_move(
    request: CompileGroupScopeRecoveryRequest,
    result: CompileGroupScopeRecoveryResult,
) -> PhaseResult[CompileGroupScopeRecoveryResult]:
    if (
        request.target_unit_kind != "section"
        or not request.target_chapter
        or not any(op.op_type == OpType.REPLACE for op in request.group_ops)
    ):
        return PhaseResult(output=result)
    body_chapter = request.source_model.body_section_chapter(request.target_norm)
    trigger_evidence = tuple(
        evidence
        for evidence, present in (
            (
                "pseudo_chapter_marker",
                body_chapter is not None
                and request.source_model.body_has_pseudo_chapter_marker(body_chapter),
            ),
            (
                "real_inserted_chapter",
                body_chapter is not None
                and request.master.find("chapter", body_chapter) is None
                and request.source_model.body_has_real_chapter_container(body_chapter),
            ),
            (
                "inserted_chapter_op",
                body_chapter is not None and body_chapter in request.inserted_chapter_labels,
            ),
        )
        if present
    )
    if not (
        body_chapter is not None
        and body_chapter != request.target_chapter
        and re.fullmatch(rf"{re.escape(request.target_chapter)}[a-z]+", body_chapter, re.I)
        is not None
        and trigger_evidence
    ):
        return PhaseResult(output=result)
    replacement_ops = _replacement_ops(
        result.group_ops,
        target_norm=request.target_norm,
        target_chapter=request.target_chapter,
    )
    if not replacement_ops:
        return PhaseResult(output=result)
    if _johto_declares_move_destination(
        johto=request.johto,
        section_label=request.target_norm,
        destination_chapter=body_chapter,
    ):
        finding = Finding(
            kind=_BODY_CHAPTER_DECLARED_MOVE_RULE_ID,
            role="observation",
            stage=_STAGE,
            detail={
                "rule_id": _BODY_CHAPTER_DECLARED_MOVE_RULE_ID,
                "phase": "lowering",
                "family": "action_family_recovery",
                "reason": "johtolause_declares_same_label_section_move_destination",
                "original_action": "REPLACE",
                "lowered_action": "REPLACE",
                "target_unit_kind": request.target_unit_kind,
                "target_norm": request.target_norm,
                "target_chapter": request.target_chapter,
                "target_part": request.target_part or "",
                "body_chapter": body_chapter,
                "trigger_evidence": trigger_evidence,
                "op_ids": tuple(str(op.op_id or "") for op in replacement_ops),
                "strict_disposition": "allow",
                "quirks_disposition": QuirksDisposition.RECORD,
            },
            source_statute=_source_statute(replacement_ops),
            blocking=False,
        )
        recovered = dc_replace(
            result,
            effective_target_chapter=body_chapter,
            surface_target_chapter=body_chapter,
            group_ops=_replace_to_declared_move_ops(
                result.group_ops,
                target_norm=request.target_norm,
                target_chapter=request.target_chapter,
                replacement_chapter=body_chapter,
            ),
        )
        return PhaseResult(output=recovered, findings=(finding,))
    finding = Finding(
        kind=_BODY_CHAPTER_MOVE_RULE_ID,
        role="observation",
        stage=_STAGE,
        detail={
            "rule_id": _BODY_CHAPTER_MOVE_RULE_ID,
            "phase": "lowering",
            "family": "action_family_recovery",
            "reason": "body_chapter_suffix_restructure_requires_move_bridge",
            "original_action": "REPLACE",
            "lowered_action": "INSERT",
            "target_unit_kind": request.target_unit_kind,
            "target_norm": request.target_norm,
            "target_chapter": request.target_chapter,
            "target_part": request.target_part or "",
            "body_chapter": body_chapter,
            "trigger_evidence": trigger_evidence,
            "op_ids": tuple(str(op.op_id or "") for op in replacement_ops),
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
        source_statute=_source_statute(replacement_ops),
        blocking=False,
    )
    if (
        request.strict_profile is not None
        and not request.strict_profile.allows_context_dependent_anchor_resolution
    ):
        failed_ops: list[FailedOp] = []
        for op in replacement_ops:
            target = _scope_recovery_target_view(op)
            failed_ops.append(
                FailedOp.from_scope(
                    amendment_id=str(op.source_statute or ""),
                    description=op.description(),
                    reason=(
                        "section REPLACE was lowered to INSERT+MOVE because the amendment body "
                        "placed the section under a new letter-suffix chapter"
                    ),
                    reason_code=_BODY_CHAPTER_MOVE_RULE_ID,
                    target_section=target.target_section or request.target_norm,
                    target_unit_kind=target.target_unit_kind,
                    target_chapter=request.target_chapter,
                    target_part=request.target_part,
                    target_subsection=_op_target_subsection_label(op),
                    target_item=target.target_item,
                )
            )
        return PhaseResult(
            output=dc_replace(result, blocked=True),
            findings=(finding, *_rejected_operation_findings(failed_ops)),
        )
    recovered = dc_replace(
        result,
        effective_target_chapter=body_chapter,
        surface_target_chapter=body_chapter,
        group_ops=_replace_to_insert_ops(
            result.group_ops,
            target_norm=request.target_norm,
            target_chapter=request.target_chapter,
            replacement_chapter=body_chapter,
        ),
    )
    return PhaseResult(output=recovered, findings=(finding,))


def _maybe_apply_descendant_body_chapter_scope(
    request: CompileGroupScopeRecoveryRequest,
    result: CompileGroupScopeRecoveryResult,
) -> PhaseResult[CompileGroupScopeRecoveryResult]:
    if (
        request.target_unit_kind != "section"
        or not request.target_chapter
        or not any(op.op_type == OpType.REPLACE for op in result.group_ops)
    ):
        return PhaseResult(output=result)
    descendant_replace_ops: list[AmendmentOp] = []
    for op in result.group_ops:
        target = _scope_recovery_target_view(op)
        if (
            op.op_type == OpType.REPLACE
            and target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == request.target_norm
            and target.target_chapter == request.target_chapter
            and (target.target_paragraph or target.target_item or target.target_special)
        ):
            descendant_replace_ops.append(op)
    if not descendant_replace_ops:
        return PhaseResult(output=result)
    body_scope = request.source_model.source_body_scope_for_section_target(request.target_norm)
    if body_scope is None:
        return PhaseResult(output=result)
    body_part, body_chapter = body_scope
    johto_mentions = collect_johto_chapter_scope_mentions(request.johto)
    inserted_chapter_labels = {
        _norm_num_token(label) for label in request.inserted_chapter_labels
    }
    inserted_chapter_labels.update(
        _norm_num_token(label) for label in johto_mentions.new_chapter_labels
    )
    body_chapter_is_declared_insert = (
        body_chapter is not None and _norm_num_token(body_chapter) in inserted_chapter_labels
    )
    trigger_evidence = tuple(
        evidence
        for evidence, present in (
            (
                "inserted_chapter_op",
                body_chapter_is_declared_insert,
            ),
        )
        if present
    )
    if not (
        body_chapter is not None
        and body_chapter != request.target_chapter
        and body_part == request.target_part
        and re.fullmatch(rf"{re.escape(request.target_chapter)}[a-z]+", body_chapter, re.I)
        is not None
        and request.source_model.body_has_real_chapter_container(body_chapter)
        and body_chapter_is_declared_insert
        and request.source_model.body_has_section(
            request.target_norm,
            target_chapter=body_chapter,
            target_part=body_part,
        )
        and not request.source_model.body_has_section(
            request.target_norm,
            target_chapter=request.target_chapter,
            target_part=request.target_part,
        )
        and trigger_evidence
    ):
        return PhaseResult(output=result)
    finding = Finding(
        kind=_BODY_CHAPTER_DESCENDANT_SCOPE_RULE_ID,
        role="observation",
        stage=_STAGE,
        detail={
            "rule_id": _BODY_CHAPTER_DESCENDANT_SCOPE_RULE_ID,
            "phase": "lowering",
            "family": "target_resolution_recovery",
            "reason": "amendment_body_chapter_corrects_descendant_target_scope",
            "target_unit_kind": request.target_unit_kind,
            "target_norm": request.target_norm,
            "target_chapter": request.target_chapter,
            "target_part": request.target_part or "",
            "body_chapter": body_chapter,
            "body_part": body_part or "",
            "trigger_evidence": trigger_evidence,
            "op_ids": tuple(str(op.op_id or "") for op in descendant_replace_ops),
            "blocking": True,
            "strict_disposition": "block",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
        source_statute=_source_statute(descendant_replace_ops),
        blocking=False,
    )
    if (
        request.strict_profile is not None
        and not request.strict_profile.allows_context_dependent_anchor_resolution
    ):
        failed_ops: list[FailedOp] = []
        for op in descendant_replace_ops:
            target = _scope_recovery_target_view(op)
            failed_ops.append(
                FailedOp.from_scope(
                    amendment_id=str(op.source_statute or ""),
                    description=op.description(),
                    reason=(
                        "descendant section target rebounded to the source body "
                        "chapter container"
                    ),
                    reason_code=_BODY_CHAPTER_DESCENDANT_SCOPE_RULE_ID,
                    target_section=target.target_section or request.target_norm,
                    target_unit_kind=target.target_unit_kind,
                    target_chapter=request.target_chapter,
                    target_part=request.target_part,
                    target_subsection=_op_target_subsection_label(op),
                    target_item=target.target_item,
                )
            )
        return PhaseResult(
            output=dc_replace(result, blocked=True),
            findings=(finding, *_rejected_operation_findings(failed_ops)),
        )
    recovered = dc_replace(
        result,
        effective_target_chapter=body_chapter,
        effective_target_part=body_part,
        surface_target_chapter=body_chapter,
        surface_target_part=body_part,
        group_ops=_retargeted_live_section_ops(
            result.group_ops,
            target_norm=request.target_norm,
            target_chapter=request.target_chapter,
            live_chapter=body_chapter,
            live_part=body_part,
            stale_part=request.target_part,
            retarget_scope_source="source_body_suffix_chapter",
        ),
    )
    return PhaseResult(output=recovered, findings=(finding,))


def _maybe_retarget_live_section(
    request: CompileGroupScopeRecoveryRequest,
    result: CompileGroupScopeRecoveryResult,
) -> PhaseResult[CompileGroupScopeRecoveryResult]:
    # A typed move rider owns the destination scope.  The native live section
    # at the same label is the move origin and must not win the generic
    # body-backed retarget lane merely because the destination chapter has not
    # been materialized yet.  This is intentionally checked before any live
    # lookup; the move operation proceeds through its dedicated migration
    # path, preserving source identity and lineage.
    if _group_has_declared_move_destination(
        request.group_ops,
        target_norm=request.target_norm,
    ):
        return PhaseResult(output=result)
    all_whole_section_inserts = True
    for op in request.group_ops:
        target = _scope_recovery_target_view(op)
        if not (
            op.op_type == OpType.INSERT
            and target.target_unit_kind == "section"
            and not target.target_paragraph
            and not target.target_item
            and not target.target_special
        ):
            all_whole_section_inserts = False
            break
    if (
        request.target_unit_kind != "section"
        or not (request.target_chapter or request.target_part)
        or all_whole_section_inserts
    ):
        return PhaseResult(output=result)
    scoped_path = request.master.find_section_path(
        request.target_norm,
        request.target_chapter,
        request.target_part,
    )
    authorized_retarget_scope_source = (
        allow_unscoped_live_section_retarget(request.group_ops)
        if scoped_path is None and request.target_norm not in request.master.duplicate_section_labels
        else None
    )
    if scoped_path is None and request.target_norm not in request.master.duplicate_section_labels:
        if request.target_chapter:
            source_body_chapter = request.source_model.source_body_chapter_for_scoped_section_target(
                target_norm=request.target_norm,
                target_chapter=request.target_chapter,
                target_part=request.target_part,
            )
            if (
                source_body_chapter is not None
                and source_body_chapter == request.target_chapter
                and authorized_retarget_scope_source is None
                and not _source_body_is_single_mixed_chapter_wrapper(
                    request.source_model,
                    source_body_chapter,
                    request.master,
                )
            ):
                scoped_path = ()
    retarget_scope_source = (
        authorized_retarget_scope_source
        if scoped_path is None and request.target_norm not in request.master.duplicate_section_labels
        else None
    )
    sibling_consensus_live_scope: tuple[str | None, str] | None = None
    group_targets_whole_section = False
    for op in request.group_ops:
        target = _scope_recovery_target_view(op)
        if (
            target.target_unit_kind == "section"
            and _norm_num_token(target.target_section or "") == request.target_norm
            and target.target_chapter == request.target_chapter
            and not target.target_paragraph
            and not target.target_item
            and not target.target_special
        ):
            group_targets_whole_section = True
            break
    source_owned_existing_chapter_insert_scope = False
    body_scope = request.source_model.source_body_scope_for_section_target(request.target_norm)
    if body_scope is not None:
        body_part, body_chapter = body_scope
        source_owned_existing_chapter_insert_scope = (
            body_part == request.target_part
            and body_chapter == request.target_chapter
            and group_targets_whole_section
            and any(op.op_type == OpType.INSERT for op in request.group_ops)
            and not group_has_scope_source(
                request.group_ops, ScopeResolutionSource.LIVE_STEM_HOST
            )
            and body_chapter is not None
            and request.source_model.body_has_real_chapter_container(body_chapter)
            and request.source_model.body_has_section(
                request.target_norm,
                target_chapter=body_chapter,
            )
        )
    if (
        scoped_path is None
        and request.target_norm in request.master.duplicate_section_labels
        and group_targets_whole_section
        and not source_owned_existing_chapter_insert_scope
    ):
        if body_scope is not None:
            body_part, body_chapter = body_scope
            sibling_consensus_live_scope = request.source_model.retarget_duplicate_body_section_scope_from_close_live_siblings(
                section_norm=request.target_norm,
                body_chapter=body_chapter or "",
                body_part=body_part,
                master=request.master,
            )
            if sibling_consensus_live_scope is not None:
                retarget_scope_source = "close_live_sibling_consensus"
    if retarget_scope_source is None:
        return PhaseResult(output=result)
    body_scope = request.source_model.source_body_scope_for_section_target(request.target_norm)
    body_part = None
    body_chapter = None
    live_path = None
    if body_scope is not None:
        body_part, body_chapter = body_scope
        if sibling_consensus_live_scope is not None:
            live_part_hint, live_chapter_hint = sibling_consensus_live_scope
            live_path = request.master.find_section_path(
                request.target_norm,
                live_chapter_hint,
                live_part_hint,
            )
        else:
            live_path = request.master.find_section_path(request.target_norm, body_chapter, body_part)
    if live_path is None and sibling_consensus_live_scope is None:
        live_path = request.master.find_section_path(request.target_norm, None, request.target_part)
    if (
        live_path is None
        and sibling_consensus_live_scope is None
        and retarget_scope_source == "explicit_chunk"
    ):
        live_path = request.master.find_section_path(request.target_norm, None, None)
    if live_path is None:
        return PhaseResult(output=result)
    live_part = next((label for kind, label in live_path if kind == "part"), None)
    live_chapter = next((label for kind, label in live_path if kind == "chapter"), None)
    if not live_chapter or (
        live_chapter == request.target_chapter and live_part == request.target_part
    ):
        return PhaseResult(output=result)
    retarget_detail = {
        "target_unit_kind": request.target_unit_kind,
        "target_norm": request.target_norm,
        "target_chapter": request.target_chapter or "",
        "target_part": request.target_part or "",
        "body_part": body_part or "",
        "body_chapter": body_chapter or "",
        "resolved_live_part": live_part or "",
        "resolved_live_chapter": live_chapter,
        "scope_source": retarget_scope_source,
        "blocking": True,
        "strict_disposition": "block",
        "quirks_disposition": QuirksDisposition.RECORD,
    }
    finding = Finding(
        kind=_LIVE_SECTION_RETARGET_RULE_ID,
        role="observation",
        stage=_STAGE,
        detail=retarget_detail,
        source_statute=_source_statute(result.group_ops),
        blocking=False,
    )
    if (
        request.strict_profile is not None
        and not request.strict_profile.allows_context_dependent_anchor_resolution
    ):
        failed_ops: list[FailedOp] = []
        for op in result.group_ops:
            target = _scope_recovery_target_view(op)
            if not (
                target.target_unit_kind == "section"
                and _norm_num_token(target.target_section or "") == request.target_norm
                and target.target_chapter == request.target_chapter
            ):
                continue
            failed_ops.append(
                FailedOp.from_scope(
                    amendment_id=str(op.source_statute or ""),
                    description=op.description(),
                    reason=(
                        "scoped section target rebounded to a body-backed unique live "
                        "section path outside explicit source scope"
                    ),
                    reason_code=_LIVE_SECTION_RETARGET_RULE_ID,
                    target_section=target.target_section or request.target_norm,
                    target_unit_kind=target.target_unit_kind,
                    target_chapter=request.target_chapter,
                    target_subsection=_op_target_subsection_label(op),
                    target_item=target.target_item,
                )
            )
        return PhaseResult(
            output=dc_replace(result, blocked=True),
            findings=(finding, *_rejected_operation_findings(failed_ops)),
        )
    recovered = dc_replace(
        result,
        effective_target_chapter=live_chapter,
        effective_target_part=live_part,
        surface_target_part=body_part if body_scope is not None else result.surface_target_part,
        surface_target_chapter=body_chapter if body_scope is not None else result.surface_target_chapter,
        group_ops=_retargeted_live_section_ops(
            result.group_ops,
            target_norm=request.target_norm,
            target_chapter=request.target_chapter,
            live_chapter=live_chapter,
            live_part=live_part,
            stale_part=request.target_part,
            retarget_scope_source=retarget_scope_source,
        ),
    )
    return PhaseResult(output=recovered, findings=(finding,))


def _body_chapter_insert_correction_candidate(group_ops: Sequence[AmendmentOp]) -> bool:
    for op in group_ops:
        target = _scope_recovery_target_view(op)
        if not (
            op.op_type == OpType.INSERT
            or (
                op.op_type == OpType.REPLACE
                and str(target.target_special or "").strip() == "otsikko"
            )
        ):
            return False
    return True


def resolve_compile_group_scope_recovery(
    request: CompileGroupScopeRecoveryRequest,
) -> PhaseResult[CompileGroupScopeRecoveryResult]:
    """Resolve pre-snapshot scope/action recovery for one compile group."""
    surface_target_chapter, surface_target_part = request.source_model.resolve_group_surface_scope(
        target_unit_kind=request.target_unit_kind,
        target_norm=request.target_norm,
        target_chapter=request.target_chapter,
        target_part=request.target_part,
        group_ops=request.group_ops,
    )
    result = CompileGroupScopeRecoveryResult(
        effective_target_chapter=request.target_chapter,
        effective_target_part=request.target_part,
        surface_target_chapter=surface_target_chapter,
        surface_target_part=surface_target_part,
        group_ops=request.group_ops,
    )
    findings: tuple[Finding, ...] = ()

    # Frontend scope recovery may have rebound a whole-section operation to the
    # unique live chapter/part while retaining the source wrapper as a typed
    # provenance witness.  Keep the legal target on the live path, but resolve
    # the payload through that witnessed source wrapper so a stale container
    # cannot turn a source-owned replace into a payload-less rejection.
    if (
        request.target_unit_kind == "section"
        and request.target_chapter
        and any(
            op.lo is not None
            and any(
                tag.startswith("body_part_retargeted_from:")
                for tag in op.lo.provenance_tags
            )
            for op in request.group_ops
        )
    ):
        source_scope = request.source_model.body_section_wrapper_scope(
            request.target_norm,
            target_chapter=request.target_chapter,
        )
        if source_scope is not None:
            source_part, source_chapter = source_scope
            if (
                source_part != request.target_part
                or source_chapter != request.target_chapter
            ):
                result = dc_replace(
                    result,
                    surface_target_part=source_part,
                    surface_target_chapter=source_chapter,
                )
                findings += (
                    Finding(
                        kind=_LIVE_SECTION_RETARGET_RULE_ID,
                        role="observation",
                        stage=_STAGE,
                        detail={
                            "rule_id": _RETARGETED_BODY_PAYLOAD_SURFACE_SCOPE_RULE_ID,
                            "target_unit_kind": request.target_unit_kind,
                            "target_norm": request.target_norm,
                            "target_part": request.target_part or "",
                            "target_chapter": request.target_chapter,
                            "source_body_part": source_part or "",
                            "source_body_chapter": source_chapter or "",
                            "reason": (
                                "live target was retained while source payload lookup "
                                "used its witnessed body wrapper"
                            ),
                            "strict_disposition": "record",
                        },
                        source_statute=_source_statute(request.group_ops),
                        blocking=False,
                    ),
                )
    if _body_chapter_insert_correction_candidate(request.group_ops):
        insert_result = _maybe_apply_body_chapter_insert_correction(request, result)
        result = insert_result.output
        findings += insert_result.findings()
    replace_result = _maybe_apply_replace_to_insert_move(request, result)
    result = replace_result.output
    findings += replace_result.findings()
    if result.blocked:
        return PhaseResult(output=result, findings=findings)
    descendant_scope_result = _maybe_apply_descendant_body_chapter_scope(request, result)
    result = descendant_scope_result.output
    findings += descendant_scope_result.findings()
    if result.blocked:
        return PhaseResult(output=result, findings=findings)
    retarget_result = _maybe_retarget_live_section(request, result)
    result = retarget_result.output
    findings += retarget_result.findings()
    item_rewrite_result = _maybe_rewrite_item_targets_as_subsections(request, result)
    result = item_rewrite_result.output
    findings += item_rewrite_result.findings()
    return PhaseResult(output=result, findings=findings)
