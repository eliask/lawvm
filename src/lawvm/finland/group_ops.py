"""Group-level op sorting and remapping heuristics.

Extracted from grafter.py (Phase E, lines 899–1068).  These functions are
called from ``_compile_group`` and are self-contained sorting/remapping
transforms on ``List[AmendmentOp]``.

Dependencies:
- ``AmendmentOp`` (ops.py)
- ``IRNode`` + ``irnode_to_text`` (core.ir)
- ``tree_ops`` (core.tree_ops) — read-only resolve calls
- ``_norm_num_token`` (helpers.py)
- ``_relabel_section_ir`` (apply_ir_ops.py)
- ``TargetContext``, ``ReplayLookups`` (core.elaboration_context) — typed snapshots
"""

import re
from dataclasses import dataclass, replace as dc_replace
from itertools import pairwise
from typing import TYPE_CHECKING

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.target_selector import AddressSegment
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.elaboration_context import TargetContext, ReplayLookups
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ResolvedOp,
    projection_scope_confidence,
)
from lawvm.finland.op_provenance import (
    RecognizerId,
    has_recognizer,
    serialize_provenance,
)
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.apply_ir_ops import _relabel_section_ir
from lawvm.core.regex_safety import compile_classifier_regex

if TYPE_CHECKING:
    pass

_ITEM_TARGET_STRIP_RE = compile_classifier_regex(
    r"[)\s.]",
    classifier_id="finland.group_ops.ITEM_TARGET_STRIP_RE",
    enable_prefilter=False,
)
_ITEM_TARGET_NUM_SUFFIX_RE = compile_classifier_regex(
    r"(\d+)([a-z]?)",
    flags=re.I,
    classifier_id="finland.group_ops.ITEM_TARGET_NUM_SUFFIX_RE",
    enable_prefilter=True,
)
_ITEM_TARGET_ALPHA_RE = compile_classifier_regex(
    r"[a-z]",
    flags=re.I,
    classifier_id="finland.group_ops.ITEM_TARGET_ALPHA_RE",
    enable_prefilter=True,
)

def normalize_group_ops_for_repeal_reenact(
    group_ops: list[AmendmentOp],
) -> list[AmendmentOp]:
    """Collapse a REPEAL + non-repeal group into a single REPLACE op.

    Only applies when there is exactly one whole-section repeal and other ops
    target the same section — indicating a repeal-and-reenact pattern.
    Multiple whole-section repeals in a group are pure repeals and must not be
    converted.
    """
    whole_repeals = [
        o
        for o in group_ops
        if o.op_type == OpType.REPEAL
        and not any(
            segment.kind == "subsection"
            for segment in o.target_selector.relative_path
        )
    ]
    other_ops = [o for o in group_ops if o not in whole_repeals]
    # Only convert when exactly one repeal exists and other ops target the same section
    if len(whole_repeals) == 1 and other_ops:
        repeal_op = whole_repeals[0]
        # Check that at least one other op targets the same section
        repeal_target = repeal_op.target_selector.relative_path[0].label.strip()
        same_section_ops = (
            [
                o
                for o in other_ops
                if o.target_selector.relative_path[0].label.strip() == repeal_target
            ]
            if repeal_target
            else []
        )
        if same_section_ops:
            new_lo = dc_replace(repeal_op.lo, action=StructuralAction.REPLACE) if repeal_op.lo else None
            return [
                dc_replace(
                    repeal_op,
                    op_type=OpType.REPLACE,
                    lo=new_lo,
                    extraction_provenance_tags=tuple(
                        dict.fromkeys((*repeal_op.extraction_provenance_tags, "repeal_reenact_normalized"))
                    ),
                )
            ]
    return group_ops


@dataclass(frozen=True, slots=True)
class BodyRootReplaceGroupRemap:
    """Named result for the body-root replacement recovery seam.

    The old helper returned three positionally meaningful values.  The
    compatibility iterator keeps the small test/debug surface unpackable while
    production consumers use the named fields and cannot confuse target, IR,
    and operation lanes.
    """

    target_norm: str
    muutos_ir: IRNode | None
    group_ops: list[AmendmentOp]

def remap_body_root_replace_group_before_terminal_voimaantulo(
    target_ctx: TargetContext,
    lookups: ReplayLookups,
    muutos_ir: IRNode | None,
    group_ops: list[AmendmentOp],
) -> BodyRootReplaceGroupRemap:
    """Turn malformed body-root ``REPLACE 4 §`` into ``INSERT 3a §`` before terminal voimaantulo.

    Some short decrees are restated in full and encoded as generic body-root section
    replaces. If the live statute ends with ``4 § Voimaantulo`` and the amendment body
    contains a new substantive ``4 §``, the intended effect is usually ``insert 3 a §``
    before the terminal voimaantulo section, not overwrite ``4 §``.

    Reads from ``target_ctx`` (live_node, parent_node, sibling_labels) and
    ``lookups`` (all_section_labels for existence check on the insert target).
    No direct ``master`` access.
    """
    target_unit_kind = target_ctx.target_unit_kind
    target_norm = target_ctx.target_norm
    target_chapter = target_ctx.target_chapter

    def _heading_text(node: IRNode | None) -> str:
        if node is None:
            return ""
        heading = next((c for c in node.children if c.kind == IRNodeKind.HEADING), None)
        return " ".join(irnode_to_text(heading).split()).strip().lower() if heading is not None else ""

    def _next_letter_label(label: str) -> str | None:
        norm = _norm_num_token(label)
        m = re.fullmatch(r"(\d+)([a-z]?)", norm)
        if not m:
            return None
        base, suffix = m.groups()
        if not suffix:
            return f"{base}a"
        if suffix == "z":
            return None
        return f"{base}{chr(ord(suffix) + 1)}"

    if (
        target_unit_kind != "section"
        or target_chapter is not None
        or muutos_ir is None
        or not re.fullmatch(r"\d+", target_norm)
        or not group_ops
        or any(
            op.op_type != OpType.REPLACE
            or (target := _GroupTargetView.from_amendment_op(op)).paragraph
            or target.item
            or target.special
            or not has_recognizer(op.provenance, RecognizerId.BODY_ROOT_REPLACE)
            for op in group_ops
        )
    ):
        return BodyRootReplaceGroupRemap(target_norm, muutos_ir, group_ops)

    # Use target_ctx.live_node instead of master.find_section_path + resolve
    existing = target_ctx.live_node
    if existing is None:
        return BodyRootReplaceGroupRemap(target_norm, muutos_ir, group_ops)

    if not _heading_text(existing).startswith("voimaantulo"):
        return BodyRootReplaceGroupRemap(target_norm, muutos_ir, group_ops)
    if not _heading_text(muutos_ir) or _heading_text(muutos_ir).startswith("voimaantulo"):
        return BodyRootReplaceGroupRemap(target_norm, muutos_ir, group_ops)

    # Use target_ctx.parent_node instead of resolving parent from master.ir
    parent = target_ctx.parent_node
    section_siblings = [c for c in parent.children if c.kind == IRNodeKind.SECTION] if parent is not None else []
    if existing not in section_siblings:
        return BodyRootReplaceGroupRemap(target_norm, muutos_ir, group_ops)
    existing_idx = section_siblings.index(existing)
    if existing_idx <= 0:
        return BodyRootReplaceGroupRemap(target_norm, muutos_ir, group_ops)

    insert_label = _next_letter_label(section_siblings[existing_idx - 1].label or "")
    # Use lookups.all_section_labels for existence check (no master access)
    if not insert_label or insert_label in lookups.all_section_labels:
        return BodyRootReplaceGroupRemap(target_norm, muutos_ir, group_ops)

    remapped_ops = []
    for op in group_ops:
        selector = op.target_selector
        focus = selector.relative_path[0]
        remapped_selector = dc_replace(
            selector,
            relative_path=(
                AddressSegment(focus.kind, insert_label),
                *selector.relative_path[1:],
            ),
        )
        remapped_ops.append(
            dc_replace(
                op,
                op_type=OpType.INSERT,
                target_selector=remapped_selector,
            )
        )
    return BodyRootReplaceGroupRemap(
        insert_label,
        _relabel_section_ir(muutos_ir, insert_label),
        remapped_ops,
    )


@dataclass(frozen=True)
class CompiledOpTargetScope:
    """Neutral target-scope carrier for compiled-op reporting rows."""

    target_unit_kind: str
    target_norm: str
    target_chapter: str
    target_part: str
    target_paragraph: str
    target_item: str
    target_special: str

    @classmethod
    def from_amendment_op(cls, op: AmendmentOp) -> "CompiledOpTargetScope":
        target = _GroupTargetView.from_amendment_op(op)
        return cls(
            target_unit_kind=target.unit_kind,
            target_norm=_norm_num_token(target.section) if target.section else "",
            target_chapter=_norm_num_token(target.chapter) if target.chapter else "",
            target_part=_norm_num_token(target.part) if target.part else "",
            target_paragraph=str(target.paragraph) if target.paragraph is not None else "",
            target_item=str(target.item).strip() if target.item is not None else "",
            target_special=str(target.special).strip() if target.special is not None else "",
        )

    @classmethod
    def from_resolved_op(cls, rop: ResolvedOp) -> "CompiledOpTargetScope":
        return cls(
            target_unit_kind=rop.target_unit_kind,
            target_norm=rop.resolved_target_label,
            target_chapter=_norm_num_token(rop.resolved_target_scope_chapter_label or ""),
            target_part=_norm_num_token(rop.resolved_target_scope_part_label or ""),
            target_paragraph=str(rop.effective_target_paragraph) if rop.effective_target_paragraph is not None else "",
            target_item=str(rop.effective_target_item_label).strip() if rop.effective_target_item_label is not None else "",
            target_special=str(rop.effective_target_special).strip() if rop.effective_target_special is not None else "",
        )

    def to_compiled_row_fields(self) -> dict[str, str]:
        return {
            "target_unit_kind": self.target_unit_kind,
            "target_norm": self.target_norm,
            "target_chapter": self.target_chapter,
            "target_part": self.target_part,
            "target_paragraph": self.target_paragraph,
            "target_item": self.target_item,
            "target_special": self.target_special,
        }


def _item_target_sort_key(item: str | None) -> tuple[int, int, str]:
    """Natural sort key for Finland item labels within one subsection.

    Keeps legal insertion order stable for targets like ``5a``, ``5b``, ``9``,
    ``10`` instead of lexicographic order, which would place ``10`` before
    ``5a``/``5b`` and can corrupt replay insertion order.
    """
    token = _ITEM_TARGET_STRIP_RE.sub("", item or "").strip().lower()
    if not token:
        return (0, -1, "")
    m = _ITEM_TARGET_NUM_SUFFIX_RE.fullmatch(token)
    if m:
        return (1, int(m.group(1)), m.group(2))
    if _ITEM_TARGET_ALPHA_RE.fullmatch(token):
        return (2, 0, token)
    return (3, 0, token)


@dataclass(frozen=True, slots=True)
class _GroupTargetView:
    """Typed selector view for mixed-subsection ordering decisions.

    This is deliberately local to the ordering seam.  It carries the small
    structural facts that the ordering predicates need without reconstructing
    the legacy ``target_cols`` projection (which is a compatibility codec,
    not a semantic owner).
    """

    unit_kind: str
    section: str
    chapter: str | None
    part: str | None
    paragraph: int | None
    item: str | None
    subitem: str | None
    special: str | None

    @classmethod
    def from_amendment_op(cls, op: AmendmentOp) -> "_GroupTargetView":
        selector = op.target_selector
        focus_kind: str | None = None
        focus_label = ""
        chapter: str | None = None
        part: str | None = None
        paragraph: int | None = None
        item: str | None = None
        subitem: str | None = None
        for segment in selector.scope.path:
            if segment.kind == "chapter":
                chapter = segment.label
            elif segment.kind == "part":
                part = segment.label
        for segment in selector.relative_path:
            if segment.kind in {"section", "chapter", "part"}:
                focus_kind = segment.kind
                focus_label = segment.label
            elif segment.kind == "subsection":
                paragraph = int(segment.label)
            elif segment.kind == "item":
                item = segment.label
            elif segment.kind == "subitem":
                subitem = segment.label
        if focus_kind is None:
            raise ValueError(
                "AmendmentOp target selector has no structural focus segment: "
                f"{selector.relative_path!r}"
            )
        return cls(
            unit_kind=focus_kind,
            section=focus_label,
            chapter=chapter,
            part=part,
            paragraph=paragraph,
            item=item,
            subitem=subitem,
            special=selector.special_raw,
        )


def _op_apply_sort_key(op: AmendmentOp) -> tuple[int, tuple[int, int, str]]:
    target = _GroupTargetView.from_amendment_op(op)
    return (target.paragraph or 0, _item_target_sort_key(target.item))


def sort_group_ops_for_apply(
    target_ctx: TargetContext,
    group_ops: list[AmendmentOp],
) -> list[AmendmentOp]:
    """Sort *group_ops* so that INSERT ops land after REPLACEs when needed.

    Reads from ``target_ctx.live_node`` to inspect subsection children.
    No direct ``master`` access.

    Returns a new list; does not mutate *group_ops*.
    """
    plain_moment_ops = [
        o
        for o in group_ops
        if (
            (target := _GroupTargetView.from_amendment_op(o)).unit_kind == "section"
            and target.paragraph
            and not target.item
            and not target.special
            and o.op_type in (OpType.REPLACE, OpType.INSERT)
        )
    ]
    if plain_moment_ops:
        # Narrow historical sparse-rewrite carve-out: when a pure exact-bound
        # REPLACE group includes ``1 mom`` plus a later gapped target, the
        # leading replace may absorb old live ``2 mom`` and rebase the section
        # before the later target lands. Run only that family in ascending
        # order; keep the broader reverse-order default for other pure REPLACE
        # groups so existing sparse merge behaviour stays stable.
        if all(o.op_type == OpType.REPLACE for o in plain_moment_ops):
            replace_targets = sorted(
                int(str(_GroupTargetView.from_amendment_op(o).paragraph))
                for o in plain_moment_ops
                if _GroupTargetView.from_amendment_op(o).paragraph is not None
            )
            sec = target_ctx.live_node
            live_labels = (
                sorted(
                    int(str(child.label))
                    for child in sec.children
                    if child.kind == IRNodeKind.SUBSECTION and (child.label or "").isdigit()
                )
                if sec is not None
                else []
            )
            # Consecutive tail-only sparse replacements must run ascending.
            # When replay currently has ``1,2`` and the amendment replaces
            # ``3 mom`` and ``4 mom``, descending order runs ``4 mom`` first
            # and the subsection executor treats it as a gap, dropping the
            # later moment entirely.  Keep this carve-out narrow: only pure
            # replace groups that start exactly at the next live label and
            # form one consecutive tail are reordered.
            if (
                live_labels
                and replace_targets
                and replace_targets[0] == live_labels[-1] + 1
                and replace_targets == list(range(replace_targets[0], replace_targets[-1] + 1))
            ):
                return sorted(group_ops, key=_op_apply_sort_key)
            if (
                len(replace_targets) >= 2
                and replace_targets[0] == 1
                and any(curr > prev + 1 for prev, curr in pairwise(replace_targets))
            ):
                return sorted(group_ops, key=_op_apply_sort_key)
        # When all plain moment ops are INSERTs, sort ascending so earlier
        # subsections are inserted first (each shifts later siblings).
        # This applies even when the group contains non-moment ops (e.g.
        # otsikko replaces) since those don't interact with subsection
        # ordering — they have target_paragraph=None and sort to the front.
        if all(o.op_type == OpType.INSERT for o in plain_moment_ops):
            return sorted(group_ops, key=_op_apply_sort_key)
        if (
            len(plain_moment_ops) == len(group_ops)
            and any(o.op_type == OpType.INSERT for o in plain_moment_ops)
            and any(o.op_type == OpType.REPLACE for o in plain_moment_ops)
        ):
            # Use target_ctx.live_node instead of master.find_section_path + resolve
            sec = target_ctx.live_node
            if sec is not None:
                live_labels = {
                    int(child.label or "")
                    for child in sec.children
                    if child.kind == IRNodeKind.SUBSECTION and (child.label or "").isdigit()
                }
                insert_targets = [
                    int(_GroupTargetView.from_amendment_op(o).paragraph or 0)
                    for o in plain_moment_ops
                    if o.op_type == OpType.INSERT
                    and _GroupTargetView.from_amendment_op(o).paragraph is not None
                ]
                replace_targets = {
                    int(_GroupTargetView.from_amendment_op(o).paragraph or 0)
                    for o in plain_moment_ops
                    if o.op_type == OpType.REPLACE
                    and _GroupTargetView.from_amendment_op(o).paragraph is not None
                }
                if insert_targets and live_labels and min(insert_targets) > max(live_labels):
                    return sorted(
                        group_ops,
                        key=_op_apply_sort_key,
                    )
                if not (replace_targets & live_labels):
                    return sorted(
                        group_ops,
                        key=_op_apply_sort_key,
                    )
    return sorted(
        group_ops,
        key=lambda o: (
            -(_GroupTargetView.from_amendment_op(o).paragraph or 0),
            _item_target_sort_key(_GroupTargetView.from_amendment_op(o).item),
        ),
    )


def mixed_subsection_group_requires_insert_first(
    ops: list[AmendmentOp],
    target_ctx: TargetContext,
) -> bool:
    """Return true when mixed subsection ops become valid only after inserts."""
    live_numeric_labels = {
        int(slot.label)
        for slot in target_ctx.subsection_slots
        if slot.label is not None and str(slot.label).isdigit()
    }
    if not live_numeric_labels:
        return False

    subsec_inserts = [
        o
        for o in ops
        if (
            o.op_type == OpType.INSERT
            and (target := _GroupTargetView.from_amendment_op(o)).paragraph is not None
            and not target.item
            and not target.special
        )
    ]
    subsec_replaces = [
        o
        for o in ops
        if (
            o.op_type == OpType.REPLACE
            and (target := _GroupTargetView.from_amendment_op(o)).paragraph is not None
            and not target.item
            and not target.special
        )
    ]
    descendant_replaces = [
        o
        for o in ops
        if (
            o.op_type == OpType.REPLACE
            and (target := _GroupTargetView.from_amendment_op(o)).paragraph is not None
            and (target.item or target.special)
        )
    ]
    subsec_renumbers = [
        o
        for o in ops
        if (
            o.op_type == OpType.RENUMBER
            and (target := _GroupTargetView.from_amendment_op(o)).paragraph is not None
            and not target.item
            and not target.special
        )
    ]
    if not subsec_inserts or not (subsec_replaces or descendant_replaces):
        return False

    insert_targets = {
        int(_GroupTargetView.from_amendment_op(o).paragraph or 0)
        for o in subsec_inserts
    }
    renumber_targets = {
        int(_GroupTargetView.from_amendment_op(o).paragraph or 0)
        for o in subsec_renumbers
    }
    if any(
        int(_GroupTargetView.from_amendment_op(replace_op).paragraph or 0) in insert_targets
        and int(_GroupTargetView.from_amendment_op(replace_op).paragraph or 0) not in live_numeric_labels
        for replace_op in descendant_replaces
    ):
        return True
    if insert_targets & renumber_targets:
        for replace_op in subsec_replaces:
            if not has_recognizer(replace_op.provenance, RecognizerId.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE):
                continue
            replace_target = int(_GroupTargetView.from_amendment_op(replace_op).paragraph or 0)
            if any(insert_target + 1 == replace_target for insert_target in insert_targets):
                return True

    max_live_label = max(live_numeric_labels)
    for replace_op in subsec_replaces:
        replace_target = int(_GroupTargetView.from_amendment_op(replace_op).paragraph or 0)
        if replace_target in live_numeric_labels:
            continue
        insert_count_before_target = sum(
            1
            for insert_op in subsec_inserts
            if int(_GroupTargetView.from_amendment_op(insert_op).paragraph or 0) <= replace_target
        )
        if insert_count_before_target <= 0:
            continue
        if replace_target <= max_live_label + insert_count_before_target:
            return True
    return False


def stabilize_insert_order(ops: list[AmendmentOp], target_ctx: TargetContext) -> list[AmendmentOp]:
    """Stabilize mixed subsection apply order using the live target snapshot."""
    subsec_inserts = [
        o
        for o in ops
        if (
            o.op_type == OpType.INSERT
            and (target := _GroupTargetView.from_amendment_op(o)).paragraph is not None
            and not target.item
            and not target.special
        )
    ]
    subsec_replaces = [
        o
        for o in ops
        if (
            o.op_type == OpType.REPLACE
            and (target := _GroupTargetView.from_amendment_op(o)).paragraph is not None
            and not target.item
            and not target.special
        )
    ]
    descendant_replaces = [
        o
        for o in ops
        if (
            o.op_type == OpType.REPLACE
            and (target := _GroupTargetView.from_amendment_op(o)).paragraph is not None
            and (target.item or target.special)
        )
    ]
    if not subsec_inserts or not (subsec_replaces or descendant_replaces):
        return ops

    other_ops = [o for o in ops if o not in subsec_inserts and o not in subsec_replaces]
    ordered_replaces = [o for o in ops if o in subsec_replaces]
    ascending_inserts = sorted(
        subsec_inserts,
        key=lambda o: (
            _GroupTargetView.from_amendment_op(o).paragraph or 0,
            _GroupTargetView.from_amendment_op(o).item or "",
        ),
    )
    insert_targets = {
        int(_GroupTargetView.from_amendment_op(op).paragraph or 0)
        for op in subsec_inserts
    }
    same_target_descendant_ops = [
        op
        for op in other_ops
        if (
            (target := _GroupTargetView.from_amendment_op(op)).paragraph is not None
            and int(target.paragraph) in insert_targets
            and (target.item or target.special)
        )
    ]
    same_wave_shift_renumbers = [
        o
        for o in other_ops
        if (
            o.op_type == OpType.RENUMBER
            and (target := _GroupTargetView.from_amendment_op(o)).paragraph is not None
            and not target.item
            and not target.special
            and any(
                int(_GroupTargetView.from_amendment_op(ins).paragraph or 0)
                == int(target.paragraph or 0)
                for ins in subsec_inserts
            )
            and any(
                has_recognizer(rep.provenance, RecognizerId.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE)
                for rep in subsec_replaces
            )
        )
    ]
    retained_other_ops = [
        o
        for o in other_ops
        if o not in same_wave_shift_renumbers and o not in same_target_descendant_ops
    ]
    if mixed_subsection_group_requires_insert_first(ops, target_ctx):
        return (
            retained_other_ops
            + ascending_inserts
            + same_target_descendant_ops
            + ordered_replaces
            + same_wave_shift_renumbers
        )
    return retained_other_ops + ordered_replaces + ascending_inserts + same_wave_shift_renumbers


def append_compiled_group_ops(
    compiled_ops_out: list[dict[str, object]] | None,
    resolved_ops: list[ResolvedOp],
) -> None:
    """Append *resolved_ops* as serialised dicts into *compiled_ops_out* (in-place)."""
    if compiled_ops_out is None:
        return
    for rop in resolved_ops:
        sequence = len(compiled_ops_out) + 1
        target_scope = CompiledOpTargetScope.from_resolved_op(rop)
        row: dict[str, object] = {
            "sequence": sequence,
            "op_id": rop.op_id or "",
            "action": rop.resolved_action_type.lower(),
            "source_statute": rop.resolved_source_statute,
            "source_title": rop.resolved_source_title or None,
            # Typed op-provenance is now the canonical serialized schema. The three
            # raw bag columns (extraction/target_guessing/scope provenance tags)
            # are no longer stored; a reader reconstructs any per-bag tag view from
            # this field via op_provenance.serialized_bag_tags.
            "provenance": serialize_provenance(rop.provenance),
            "witness_rule_id": rop.witness_rule_id,
            **target_scope.to_compiled_row_fields(),
        }
        scope_confidence = projection_scope_confidence(
            scope_confidence=rop.scope_confidence,
            scope_provenance_tags=rop.scope_provenance_tags,
            resolved_chapter=rop.resolved_target_scope_chapter_label,
        )
        if scope_confidence is not None:
            row["scope_source"] = scope_confidence.source
            row["scope_confidence"] = scope_confidence.confidence
        compiled_ops_out.append(row)
