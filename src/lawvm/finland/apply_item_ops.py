"""Item and special-target executor helpers for Finland apply.

This module owns the level-K and level-S executor bodies plus the local shape
helpers they share. The deterministic subsection dispatcher stays in
``apply.py`` for now, but the remaining item/special executor mass no longer
needs to cohabit with typed/legacy routing.
"""

from dataclasses import dataclass
import logging
import re
from typing import TYPE_CHECKING, cast
from collections.abc import Sequence

from lawvm.core.compile_result import SourcePathology
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.compile_result import StrictProfile
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.elaboration_context import TargetUnitKind
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core import tree_ops as _tops
from lawvm.core.tree_ops import normalized_label_key
from lawvm.finland.op_provenance import OpProvenance, RecognizerId, has_recognizer
from lawvm.finland.ops import (
    AmendmentOp,
    PostRepealItemShiftEffect,
    ReplayProfile,
    ResolvedOp,
)
from lawvm.finland.helpers import _is_omission_ir, _norm_num_token, _previous_item_token
from lawvm.finland.johtolause.dotted_coordinate import (
    DOTTED_SOURCE_PROOF_RULE_ID,
)
from lawvm.finland.source_pathology import (
    build_destructive_shape_loss_risk_pathology,
    build_item_target_anchor_absent_pathology,
    build_item_shift_migration_unresolved_pathology,
    build_item_target_positional_rebind_pathology,
    build_item_target_structure_absent_pathology,
    build_item_target_slot_occupied_pathology,
    build_subsection_target_rebound_pathology,
)
from lawvm.finland.apply_ir_ops import (

    _relabel_paragraph_ir,
    _relabel_subsection_ir,
    _rebuild_section_with_subsections_ir,
    _insert_item_with_suffix_renumber_ir,
)
from lawvm.finland.apply_payload_ops import (
    _has_intro_list_moment_shape_ir,
    _find_amend_paragraph,
    _find_amend_intro,
    _sanitize_shared_tail_item_replace_paragraph_ir,
)
from lawvm.finland.apply_runtime_support import (
    _is_exact_post_repeal_item_shift_authority,
    _legacy_target_section_for_scope,
    _legacy_target_special_for_scope,
)
from lawvm.finland.apply_subsection_ops import (
    InsertTargetResolutionError,
    _resolve_insert_occupant_index,
    _resolve_item_subsection_index,
)
from lawvm.finland.merge import (
    _paragraph_to_subparagraph_ir,
    _merge_sparse_alakohta_insert_ir,
    _merge_sparse_alakohta_replace_ir,
    _merge_letter_item_into_content_only_subsection_ir,
    _merge_letter_item_from_content_subsection_ir,
)
from lawvm.core.regex_safety import compile_classifier_regex

if TYPE_CHECKING:
    from lawvm.finland.migration_ledger import MigrationLedger
    from lawvm.finland.statute import ReplayState

logger = logging.getLogger(__name__)
_COMPOUND_SUBPARAGRAPH_LABEL_RE = compile_classifier_regex(
    r"^\d+[a-z]+$",
    classifier_id="finland.apply_item_ops.COMPOUND_SUBPARAGRAPH_LABEL_RE",
    enable_prefilter=True,
)
# Splits a compound numeric+letter label token (e.g. ``12a``) into its digit and
# letter parts. Static shape predicate on an already-normalized label token.
_COMPOUND_LABEL_SPLIT_RE = compile_classifier_regex(
    r"^(\d+)([a-z])$",
    classifier_id="finland.apply_item_ops.COMPOUND_LABEL_SPLIT_RE",
    enable_prefilter=True,
)
# Counts capital-letter sentence markers (``A.``) in owned payload text.
_CONTENT_ROW_MARKER_RE = compile_classifier_regex(
    r"(?<!\w)[A-ZÅÄÖ]\.",
    classifier_id="finland.apply_item_ops.CONTENT_ROW_MARKER_RE",
    enable_prefilter=True,
)
_INTRO_REPLACEMENT_NODE_KINDS: frozenset[IRNodeKind] = frozenset(
    {IRNodeKind.INTRO, IRNodeKind.CONTENT}
)
_PRESERVED_INTRO_TAIL_NODE_KINDS: frozenset[IRNodeKind] = frozenset(
    {IRNodeKind.BLOCK, IRNodeKind.HCONTAINER, IRNodeKind.TABLE}
)
_EQUIVALENT_OCCUPIED_ITEM_INSERT_NOOP_RULE_ID = (
    "fi.item_insert.occupied_equivalent_payload_noop.v1"
)

def _occupied_item_target_address_path(
    section_path: Sequence[tuple[str, str]],
    subsection: IRNode,
    paragraph: IRNode,
    *,
    fallback_subsection: int | None,
    fallback_item: str,
) -> tuple[tuple[str, str], ...]:
    """Return the exact structural target proven by the live apply lookup.

    ``section_path`` is an IR lookup path and can include body/container
    wrappers.  The pathology is an evidence-plane carrier, so retain only the
    canonical legal structural levels and append the concrete live subsection
    and paragraph labels selected by the executor.  The part level is omitted
    here to match the public FI target-address convention used by replay
    consumers; it remains present in the apply receipt/full-tree witness.
    """

    structural = tuple(
        (kind, label)
        for kind, label in section_path
        if kind in {"chapter", "section"}
    )
    subsection_label = subsection.label or (
        str(fallback_subsection) if fallback_subsection is not None else ""
    )
    item_label = paragraph.label or fallback_item
    if not structural or not subsection_label or not item_label:
        return ()
    return structural + (
        ("subsection", subsection_label),
        ("item", item_label),
    )


def _intro_replacement_with_preserved_structural_tail(
    live_intro_child: IRNode,
    amend_intro: IRNode,
) -> IRNode:
    """Replace an explicit johd facet without deleting live structural tail."""
    if amend_intro.kind is IRNodeKind.CONTENT:
        amend_intro = IRNode(
            kind=IRNodeKind.INTRO,
            label=amend_intro.label,
            text=amend_intro.text,
            attrs=dict(amend_intro.attrs),
            children=tuple(amend_intro.children),
        )
    if live_intro_child.kind not in _INTRO_REPLACEMENT_NODE_KINDS:
        return amend_intro
    preserved_tail = tuple(
        child
        for child in live_intro_child.children
        if child.kind in _PRESERVED_INTRO_TAIL_NODE_KINDS
    )
    if not preserved_tail:
        return amend_intro
    return IRNode(
        kind=amend_intro.kind,
        label=amend_intro.label,
        text=amend_intro.text,
        attrs=dict(amend_intro.attrs),
        children=tuple(amend_intro.children) + preserved_tail,
    )


def _is_lettered_subparagraph_payload(child: IRNode) -> bool:
    if child.kind != IRNodeKind.SUBPARAGRAPH or not child.label:
        return False
    return not normalized_label_key(child.label)[:1].isdigit()


def _compound_item_subitem_parts(item_norm: str) -> tuple[str, str] | None:
    match = re.fullmatch(r"(\d+)([a-z])", item_norm)
    if match is None:
        return None
    return match.group(1), match.group(2)


def _find_sparse_compound_subitem_payload(
    amend_sub: IRNode,
    parent_item_norm: str,
    subitem_norm: str,
) -> IRNode | None:
    anchor = next(
        (
            child
            for child in amend_sub.children
            if child.kind is IRNodeKind.PARAGRAPH
            and child.label
            and normalized_label_key(child.label) == parent_item_norm
        ),
        None,
    )
    if anchor is not None:
        nested = next(
            (
                child
                for child in anchor.children
                if child.kind is IRNodeKind.SUBPARAGRAPH
                and child.label
                and normalized_label_key(child.label) == subitem_norm
            ),
            None,
        )
        if nested is not None:
            return nested

    if anchor is None:
        return None
    flat = next(
        (
            child
            for child in amend_sub.children
            if child.kind is IRNodeKind.PARAGRAPH
            and child.label
            and normalized_label_key(child.label) == subitem_norm
        ),
        None,
    )
    if flat is None:
        return None
    return _paragraph_to_subparagraph_ir(flat, subitem_norm)


@dataclass(frozen=True)
class _ItemApplyView:
    op_type: str
    source_statute: str
    source_effective: str
    target_unit_kind: TargetUnitKind
    target_section: str
    target_paragraph: int | None
    target_item: str | None
    target_subitem: str | None
    target_special: str | None
    post_repeal_item_shift_label: str | None
    post_repeal_item_shift_effect: PostRepealItemShiftEffect | None
    target_guessing_provenance_tags: tuple[str, ...] = ()
    provenance: OpProvenance | None = None
    witness_rule_id: str | None = None


def _coerce_item_apply_view(op: "_ItemApplyView | AmendmentOp | ResolvedOp") -> _ItemApplyView:
    if isinstance(op, _ItemApplyView):
        return op
    return _item_apply_view_for_op(op)


def _item_apply_view_for_op(op: AmendmentOp | ResolvedOp) -> _ItemApplyView:
    if isinstance(op, ResolvedOp):
        scope = op.resolved_target_scope_view
        source_statute = op.resolved_source_statute
        source = op.resolved_op_source
        source_effective = (
            source.effective or source.enacted if source is not None else ""
        )
        op_type = op.resolved_action_type
        target_section = _legacy_target_section_for_scope(scope, op.target_unit_kind)
        target_paragraph = scope.target_paragraph
        target_item = scope.target_item
        target_subitem = scope.target_subitem
        target_special = _legacy_target_special_for_scope(scope, op.effective_target_special)
    else:
        source_statute = op.source_statute or ""
        source = op.lo.source if op.lo is not None else None
        source_effective = (
            source.effective or source.enacted if source is not None else ""
        )
        op_type = op.op_type
        selector = op.target_selector
        focus = selector.relative_path[0]
        target_section = focus.label
        target_paragraph: int | None = None
        target_item: str | None = None
        target_subitem: str | None = None
        for segment in selector.relative_path[1:]:
            if segment.kind == "subsection":
                target_paragraph = int(segment.label)
            elif segment.kind == "item":
                target_item = segment.label
            elif segment.kind == "subitem":
                target_subitem = segment.label
        target_special = selector.special_raw
    return _ItemApplyView(
        op_type=op_type,
        source_statute=source_statute,
        source_effective=source_effective,
        target_unit_kind=(
            op.target_unit_kind
            if isinstance(op, ResolvedOp)
            else cast(TargetUnitKind, op.target_selector.relative_path[0].kind)
        ),
        target_section=target_section,
        target_paragraph=target_paragraph,
        target_item=target_item,
        target_subitem=target_subitem,
        target_special=target_special,
        post_repeal_item_shift_label=(
            op.resolved_post_repeal_item_shift_label if isinstance(op, ResolvedOp) else op.post_repeal_item_shift_label
        ),
        post_repeal_item_shift_effect=(
            op.resolved_post_repeal_item_shift_effect
            if isinstance(op, ResolvedOp)
            else op.post_repeal_item_shift_effect
        ),
        target_guessing_provenance_tags=op.target_guessing_provenance_tags,
        provenance=op.provenance,
        witness_rule_id=op.witness_rule_id,
    )


_SINGLE_LETTER_ITEM_RE = compile_classifier_regex(
    r"^[a-z]$",
    classifier_id="finland.apply_item_ops.SINGLE_LETTER_ITEM_RE",
    enable_prefilter=True,
)


def _reconcile_letter_item_to_digit_index(
    item_norm: str,
    paras: list[IRNode],
) -> int | None:
    """Map a single-letter kohta target onto a uniformly digit-labelled live list.

    Some amendments author a kohta target with a *letter* scheme (``a)``, ``e)``)
    while the live consolidation numbers the same items with *digits*
    (``1)``..``13)``). The two schemes line up positionally: ``a`` is the first
    item, ``e`` the fifth, etc. When the live momentti is uniformly digit-labelled
    we can resolve the letter to its ordinal digit unambiguously.

    Returns the index into ``paras`` of the matched digit-labelled item, or
    ``None`` when reconciliation is unsafe:
      * ``item_norm`` is not a bare ``a``-``z`` letter (compound ``4a`` etc. is
        handled by the dedicated compound paths, never here);
      * the live items are not *all* digit-labelled (mixed letter/digit schemes
        are ambiguous — refuse rather than guess);
      * the letter's ordinal falls outside the live digit range, or no live item
        actually carries that ordinal as its digit label.
    """
    # lawvm-regex: owning_parser single-letter shape test on an already-normalized label token (item_norm), not source text
    if not _SINGLE_LETTER_ITEM_RE.match(item_norm):
        return None
    if not paras:
        return None
    digit_labels: list[str] = []
    for para in paras:
        key = normalized_label_key(para.label) if para.label else ""
        if not key.isdigit():
            # A non-digit (letter / compound / empty) live label means the list
            # is not a clean digit enumeration; letter→ordinal would be a guess.
            return None
        digit_labels.append(key)
    ordinal = ord(item_norm) - ord("a") + 1
    target_digit = str(ordinal)
    return next((i for i, key in enumerate(digit_labels) if key == target_digit), None)


def _tail_norm(text: str) -> str:
    return (
        text.replace("―", "-")
        .replace("–", "-")
        .replace("§", "")
        .replace(" ", "")
        .strip(" .;,:")
        .lower()
    )


def _report_item_intro_list_rebound(
    *,
    source_pathologies_out: list[SourcePathology] | None,
    view: _ItemApplyView,
    subsecs: list[IRNode],
    amend_sub: IRNode | None,
    strict_profile: StrictProfile | None = None,
) -> bool:
    if view.target_paragraph != 1 or not _has_intro_list_moment_shape_ir(subsecs):
        return False
    if source_pathologies_out is not None:
        source_pathologies_out.append(
            build_subsection_target_rebound_pathology(
                source_statute=view.source_statute,
                target_section=view.target_section,
                target_paragraph=str(view.target_paragraph or ""),
                rebound_kind=RecoveryKind.INTRO_LIST_MOMENT_SHAPE,
                stale_fragment_idx=-1,
                live_has_paragraphs=any(
                    any(child.kind == IRNodeKind.PARAGRAPH for child in subsec.children) for subsec in subsecs
                ),
                amend_has_paragraphs=bool(
                    amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                ),
            )
        )
    return bool(
        strict_profile is not None and not strict_profile.allows_context_dependent_anchor_resolution
    )


def _report_item_johd_subsection_rebound(
    *,
    source_pathologies_out: list[SourcePathology] | None,
    view: _ItemApplyView,
    subsecs: list[IRNode],
    amend_sub: IRNode | None,
    target_idx: int,
) -> None:
    if source_pathologies_out is None or view.target_paragraph is None:
        return
    if not (0 <= target_idx < len(subsecs)):
        return
    rebound_sub = subsecs[target_idx]
    if rebound_sub.label and _norm_num_token(rebound_sub.label) == str(view.target_paragraph):
        return
    source_pathologies_out.append(
        build_subsection_target_rebound_pathology(
            source_statute=view.source_statute,
            target_section=view.target_section,
            target_paragraph=str(view.target_paragraph or ""),
            rebound_kind=RecoveryKind.MISSING_EXACT_SUBSECTION_LABEL,
            stale_fragment_idx=-1,
            live_has_paragraphs=any(
                any(child.kind == IRNodeKind.PARAGRAPH for child in subsec.children) for subsec in subsecs
            ),
            amend_has_paragraphs=bool(
                amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
            ),
        )
    )


def _report_item_missing_exact_subsection_label_rebound(
    *,
    source_pathologies_out: list[SourcePathology] | None,
    view: _ItemApplyView,
    subsecs: list[IRNode],
    amend_sub: IRNode | None,
    target_idx: int,
    strict_profile: StrictProfile | None = None,
) -> bool:
    if view.target_paragraph is None:
        return False
    if not (0 <= target_idx < len(subsecs)):
        return False
    if len(subsecs) == 1 and view.target_paragraph == 1 and view.target_item:
        only_sub = subsecs[0]
        if _subsection_exposes_targetable_item_structure(
            only_sub,
            re.sub(r"[)\s.]", "", view.target_item).strip().lower(),
        ):
            return False
    if len(subsecs) == 1 and view.target_paragraph > len(subsecs):
        return False
    if view.target_paragraph == 1 and _has_intro_list_moment_shape_ir(subsecs):
        return False
    rebound_sub = subsecs[target_idx]
    if rebound_sub.label and _norm_num_token(rebound_sub.label) == str(view.target_paragraph):
        return False
    if source_pathologies_out is not None:
        source_pathologies_out.append(
            build_subsection_target_rebound_pathology(
                source_statute=view.source_statute,
                target_section=view.target_section,
                target_paragraph=str(view.target_paragraph or ""),
                rebound_kind=RecoveryKind.MISSING_EXACT_SUBSECTION_LABEL,
                stale_fragment_idx=-1,
                live_has_paragraphs=any(
                    any(child.kind == IRNodeKind.PARAGRAPH for child in subsec.children) for subsec in subsecs
                ),
                amend_has_paragraphs=bool(
                    amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                ),
            )
        )
    return bool(
        strict_profile is not None and not strict_profile.allows_context_dependent_anchor_resolution
    )


def _collapse_absorbed_tail_subsection_ir(
    sec: IRNode,
    subsection_idx: int,
    merged_para: IRNode,
    source_statute: str = "",
    source_pathologies_out: list[SourcePathology] | None = None,
) -> IRNode | None:
    """Drop a stale carried subsection whose text was absorbed under an item tail.

    Some sparse item amendments move the closing sentence of a malformed
    content-only subsection under the inserted/replaced item as a subparagraph.
    When that happens, the immediately following carried subsection becomes
    stale residue and later numbered subsections should shift down by one.
    """
    subsecs = [child for child in sec.children if child.kind == IRNodeKind.SUBSECTION]
    if not (0 <= subsection_idx < len(subsecs) - 1):
        return None

    last_subparagraph = next(
        (child for child in reversed(merged_para.children) if child.kind == IRNodeKind.SUBPARAGRAPH),
        None,
    )
    if last_subparagraph is None:
        return None

    absorbed_tail_text = " ".join(irnode_to_text(last_subparagraph).split())
    absorbed_norm = _tail_norm(absorbed_tail_text)
    if not absorbed_norm:
        return None

    stale_subsection = subsecs[subsection_idx + 1]
    stale_text = " ".join(irnode_to_text(stale_subsection).split())
    stale_norm = _tail_norm(stale_text)
    if not stale_norm or not (
        absorbed_norm.startswith(stale_norm) or stale_norm.startswith(absorbed_norm)
    ):
        return None

    removed_label_norm = normalized_label_key(stale_subsection.label)
    removed_numeric = int(removed_label_norm) if removed_label_norm.isdigit() else None

    rebuilt_subsections: list[IRNode] = []
    for idx, subsection in enumerate(subsecs):
        if idx == subsection_idx + 1:
            continue
        relabelled = subsection
        subsection_norm = normalized_label_key(subsection.label)
        if (
            removed_numeric is not None
            and idx > subsection_idx + 1
            and subsection_norm.isdigit()
            and int(subsection_norm) > removed_numeric
            ):
            relabelled = _relabel_subsection_ir(subsection, str(int(subsection_norm) - 1))
        rebuilt_subsections.append(relabelled)

    if source_pathologies_out is not None:
        source_pathologies_out.append(
            build_destructive_shape_loss_risk_pathology(
                source_statute=source_statute,
                target_unit_kind="section",
                target_label=stale_subsection.label or str(subsection_idx + 2),
                recovery_kind=RecoveryKind.ABSORBED_TAIL_SUBSECTION_COLLAPSE,
                live_sibling_count=len(subsecs),
                payload_sibling_count=1,
            )
        )

    return _rebuild_section_with_subsections_ir(sec, rebuilt_subsections)
def _count_content_row_markers(node: IRNode) -> int:
    """Approximate count of lettered content rows in content-only list text."""
    text = irnode_to_text(node)
    # lawvm-regex: owning_parser own-subtree row-count over the apply path's own IRNode (irnode_to_text), no source-plane mint
    return len(_CONTENT_ROW_MARKER_RE.findall(text))


def _subsection_exposes_targetable_item_structure(sub: IRNode | None, item_norm: str) -> bool:
    """Whether a subsection exposes explicit structure for the targeted item."""
    if sub is None:
        return False
    paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
    if not paras:
        return False
    # lawvm-regex: owning_parser static shape split of an already-normalized label token (item_norm), not source text
    compound = _COMPOUND_LABEL_SPLIT_RE.match(item_norm)
    if compound:
        para_digit, sub_label = compound.groups()
        for para in paras:
            if not para.label or normalized_label_key(para.label) != para_digit:
                continue
            if any(
                child.kind == IRNodeKind.SUBPARAGRAPH
                and child.label
                and normalized_label_key(child.label) == sub_label
                for child in para.children
            ):
                return True
        return False
    return any(para.label and normalized_label_key(para.label) == item_norm for para in paras)


def _equivalent_occupied_item_insert_payload(
    live_para: IRNode,
    amend_para: IRNode,
    item_norm: str,
) -> bool:
    """Recognize an already-materialized, exact insert payload.

    Some amendment streams repeat an item insertion after an earlier temporary
    act already inserted the same labelled text.  This is a governed no-write,
    not a request to merge or overwrite the occupied slot.  Relabelling through
    the canonical IR helper keeps the comparison independent of display-label
    formatting while retaining a strict structural/text equality check.
    """
    return live_para == _relabel_paragraph_ir(
        amend_para,
        item_norm,
        preserve_implicit_numbering=True,
    )


def _prune_duplicate_tail_subsection_after_sparse_item_merge(
    sec: IRNode,
    subsection_index: int,
    merged_para: IRNode,
    source_statute: str = "",
    source_pathologies_out: list[SourcePathology] | None = None,
) -> IRNode:
    """Remove an immediately following duplicate tail subsection after item merge.

    Sparse 1994/1420 section 21 style payloads absorb the carried tail sentence
    into the new subparagraph under item 7. If the live section still has the
    same sentence as the next content-only subsection, keep the merged item and
    drop the stale subsection so replay does not materialize the tail twice.
    """
    next_idx = subsection_index + 1
    if next_idx >= len(sec.children):
        return sec

    next_sub = sec.children[next_idx]
    if next_sub.kind != IRNodeKind.SUBSECTION:
        return sec
    if any(child.kind == IRNodeKind.PARAGRAPH for child in next_sub.children):
        return sec

    merged_subparagraphs = [child for child in merged_para.children if child.kind == IRNodeKind.SUBPARAGRAPH]
    if len(merged_subparagraphs) != 1:
        return sec

    merged_text = " ".join(irnode_to_text(merged_subparagraphs[0]).split())
    next_text = " ".join(irnode_to_text(next_sub).split())
    if not merged_text or merged_text != next_text:
        return sec

    new_children = list(sec.children)
    del new_children[next_idx]
    if source_pathologies_out is not None:
        source_pathologies_out.append(
            build_destructive_shape_loss_risk_pathology(
                source_statute=source_statute,
                target_unit_kind="section",
                target_label=next_sub.label or str(next_idx + 1),
                recovery_kind=RecoveryKind.SPARSE_ITEM_TAIL_SUBSECTION_PRUNE,
                live_sibling_count=len([c for c in sec.children if c.kind == IRNodeKind.SUBSECTION]),
                payload_sibling_count=1,
            )
        )
    logger.debug(
        "  sparse alakohta merge pruned consumed tail subsection %s",
        next_sub.label or str(next_idx + 1),
    )
    return _tops._with_children(sec, new_children)


def _source_wrapup_tail_text(amend_sub: IRNode | None) -> str:
    if amend_sub is None:
        return ""
    pending = list(reversed(amend_sub.children))
    while pending:
        child = pending.pop()
        if child.kind is IRNodeKind.WRAP_UP and child.attrs.get("__tail_subsection__"):
            text = irnode_to_text(child).strip()
            if text:
                return " ".join(text.split())
        pending.extend(reversed(child.children))
    return ""


def _content_only_tail_subsection_text(node: IRNode) -> str:
    if node.kind is not IRNodeKind.SUBSECTION:
        return ""
    if any(child.kind is IRNodeKind.PARAGRAPH for child in node.children):
        return ""
    text_children = [
        child
        for child in node.children
        if child.kind in (IRNodeKind.CONTENT, IRNodeKind.INTRO, IRNodeKind.WRAP_UP)
        and irnode_to_text(child).strip()
    ]
    if len(text_children) != 1:
        return ""
    text = " ".join(irnode_to_text(text_children[0]).split())
    if not text or not text[:1].isalpha() or not text[:1].islower():
        return ""
    return text


def _source_tail_subsection_text_after_amend_sub(
    muutos_ir: IRNode | None,
    amend_sub: IRNode | None,
) -> str:
    if muutos_ir is None or amend_sub is None:
        return ""
    children = list(muutos_ir.children)
    for idx, child in enumerate(children):
        if child is not amend_sub:
            continue
        if idx + 2 >= len(children) or children[idx + 2].kind is not IRNodeKind.OMISSION:
            return ""
        return _content_only_tail_subsection_text(children[idx + 1])
    return ""


def _tail_subsection_equivalence_proved(
    source_tail_text: str,
    live_tail_text: str,
) -> bool:
    """Prove exact carried text or one source-owned conjunction extension."""

    source_norm = _tail_norm(source_tail_text)
    live_norm = _tail_norm(live_tail_text)
    if not source_norm or not live_norm:
        return False
    if source_norm == live_norm:
        return True
    translation = str.maketrans(
        {
            char: " "
            for char in ".,;:!?()[]{}§―–-/"
        }
    )
    source_words = tuple(
        source_tail_text.casefold().translate(translation).split()
    )
    live_words = tuple(
        live_tail_text.casefold().translate(translation).split()
    )
    return (
        len(live_words) >= 6
        and len(source_words) > len(live_words)
        and source_words[: len(live_words)] == live_words
        and source_words[len(live_words)] in {"ja", "sekä", "eikä", "tai"}
    )


def _quarantine_tail_subsection_absorb_candidate_after_item_replace(
    sec: IRNode,
    subsection_index: int,
    new_sub: IRNode,
    amend_sub: IRNode | None,
    muutos_ir: IRNode | None,
    item_norm: str,
    source_statute: str = "",
    source_pathologies_out: list[SourcePathology] | None = None,
) -> tuple[IRNode, bool]:
    """Preserve an unproved compound-tail candidate as a typed refusal."""

    exact_item_replace = _tops.replace_nth(
        sec,
        "subsection",
        subsection_index,
        new_sub,
    )
    source_items = tuple(
        child
        for child in amend_sub.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label
    ) if amend_sub is not None else ()
    if (
        not source_items
        or normalized_label_key(source_items[-1].label) != item_norm
    ):
        return exact_item_replace, False
    source_tail_text = _source_wrapup_tail_text(amend_sub) or _source_tail_subsection_text_after_amend_sub(
        muutos_ir,
        amend_sub,
    )
    if not source_tail_text:
        return exact_item_replace, False

    subsecs = [child for child in sec.children if child.kind == IRNodeKind.SUBSECTION]
    if not (0 <= subsection_index < len(subsecs) - 1):
        return exact_item_replace, False

    stale_subsection = subsecs[subsection_index + 1]
    stale_text = " ".join(irnode_to_text(stale_subsection).split())
    if not _tail_subsection_equivalence_proved(
        source_tail_text,
        stale_text,
    ):
        return exact_item_replace, False

    if source_pathologies_out is not None:
        source_pathologies_out.append(
            build_destructive_shape_loss_risk_pathology(
                source_statute=source_statute,
                target_unit_kind="section",
                target_label=stale_subsection.label or str(subsection_index + 2),
                recovery_kind=RecoveryKind.ITEM_REPLACE_TAIL_SUBSECTION_ABSORB,
                live_sibling_count=len(subsecs),
                payload_sibling_count=1,
                mutation_executed=False,
            )
        )

    return exact_item_replace, True


def _build_compound_item_omission_children(master_para: IRNode, amend_para_src: IRNode) -> list[IRNode]:
    """Build replacement children for the compound item omission path."""
    amend_sp_children = amend_para_src.children
    omission_idx_sp = next((i for i, c in enumerate(amend_sp_children) if _is_omission_ir(c)), None)
    if omission_idx_sp is None:
        merged = _paragraph_to_subparagraph_ir(amend_para_src)
        return list(master_para.children) if merged is None else list(merged.children)

    trailing_sp: list[IRNode] = [c for c in amend_sp_children[omission_idx_sp + 1 :] if not _is_omission_ir(c)]
    trailing_sp_map: dict[str, IRNode] = {
        c.label: c for c in trailing_sp if c.kind == IRNodeKind.SUBPARAGRAPH and c.label
    }
    master_subparas = [c for c in master_para.children if c.kind == IRNodeKind.SUBPARAGRAPH]
    master_non_sp = [c for c in master_para.children if c.kind != IRNodeKind.SUBPARAGRAPH]
    merged_sp: list[IRNode] = []
    replaced_sp_labels: set[str] = set()
    for sp in master_subparas:
        if sp.label and sp.label in trailing_sp_map:
            merged_sp.append(trailing_sp_map[sp.label])
            replaced_sp_labels.add(sp.label)
        else:
            merged_sp.append(sp)
    for lbl, sp in trailing_sp_map.items():
        if lbl not in replaced_sp_labels:
            merged_sp.append(sp)
    amend_intro_sp = next(
        (c for c in amend_sp_children[:omission_idx_sp] if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT)),
        None,
    )
    if amend_intro_sp is not None:
        return [amend_intro_sp] + [c for c in master_non_sp if c.kind not in (IRNodeKind.INTRO, IRNodeKind.CONTENT)] + merged_sp
    return master_non_sp + merged_sp


def _is_carried_tail_subparagraph(sp: IRNode) -> bool:
    """Return True for sparse carried-tail residue, not genuine lettered subitems."""
    if sp.kind != IRNodeKind.SUBPARAGRAPH:
        return False
    label_norm = normalized_label_key(sp.label)
    return not label_norm or label_norm.isdigit()


def _is_standalone_tail_payload_node(node: IRNode) -> bool:
    if node.kind == IRNodeKind.WRAP_UP:
        return bool(irnode_to_text(node).strip())
    if node.kind != IRNodeKind.SUBSECTION:
        return False
    if any(child.kind == IRNodeKind.PARAGRAPH for child in node.children):
        return False
    content_children = [
        child
        for child in node.children
        if child.kind in (IRNodeKind.CONTENT, IRNodeKind.INTRO, IRNodeKind.WRAP_UP)
        and irnode_to_text(child).strip()
    ]
    if len(content_children) != 1:
        return False
    text = " ".join(irnode_to_text(content_children[0]).split())
    return bool(text) and text[:1].isalpha() and text[:1].islower()


def _has_standalone_tail_payload_after_amend_sub(muutos_ir: IRNode | None, amend_sub: IRNode | None) -> bool:
    if muutos_ir is None:
        return False
    seen_target = amend_sub is None
    for child in muutos_ir.children:
        if child is amend_sub:
            seen_target = True
            continue
        if not seen_target or _is_omission_ir(child):
            continue
        if _is_standalone_tail_payload_node(child):
            return True
    return False


def _apply_dotted_subparagraph_repeal(
    state: "ReplayState",
    view: _ItemApplyView,
    sec_path: Sequence[tuple[str, str]],
    sec: IRNode,
    subsecs: list[IRNode],
    profile: ReplayProfile,
    ctx_label: str,
    source_pathologies_out: list[SourcePathology] | None,
) -> "ReplayState | None":
    """Apply a source-proven numeric subparagraph repeal without widening scope."""

    if (
        view.op_type != "REPEAL"
        or view.witness_rule_id != DOTTED_SOURCE_PROOF_RULE_ID
        or not view.target_paragraph
        or not view.target_item
    ):
        return None
    subitem_norm = normalized_label_key(view.target_subitem or "")
    if not subitem_norm:
        return None
    item_norm = re.sub(r"[)\s.]", "", view.target_item).strip().lower()
    parent_item_norm = (
        item_norm[: -len(subitem_norm)]
        if item_norm.endswith(subitem_norm) and len(item_norm) > len(subitem_norm)
        else item_norm
    )
    exact_subsections = tuple(
        index
        for index, subsection in enumerate(subsecs)
        if subsection.label
        and normalized_label_key(subsection.label) == str(view.target_paragraph)
    )

    def _record_decline(reason: str) -> None:
        if source_pathologies_out is None:
            return
        source_pathologies_out.append(
            build_item_target_structure_absent_pathology(
                source_statute=view.source_statute,
                target_section=view.target_section,
                target_paragraph=str(view.target_paragraph),
                target_item=f"{parent_item_norm}.{subitem_norm}",
                live_has_paragraphs=any(
                    any(child.kind is IRNodeKind.PARAGRAPH for child in subsection.children)
                    for subsection in subsecs
                ),
                amend_has_paragraphs=False,
                diagnostic_reason=reason,
            )
        )

    if len(exact_subsections) != 1:
        _record_decline(
            "dotted_subprovision_subsection_scope_ambiguous"
            if len(exact_subsections) > 1
            else "dotted_subprovision_subsection_absent"
        )
        return state
    subsection_index = exact_subsections[0]
    subsection = subsecs[subsection_index]
    # ``replace_nth`` indexes only children of the requested kind.  Keep the
    # ordinal in that same filtered coordinate space: this source shape carries
    # an ``intro`` sibling before the numbered subparagraphs, so using the raw
    # child index would replace the following subparagraph (and leave the
    # targeted one alive).
    paragraph_children = tuple(
        child for child in subsection.children if child.kind is IRNodeKind.PARAGRAPH
    )
    parent_matches = tuple(
        (index, paragraph)
        for index, paragraph in enumerate(paragraph_children)
        if paragraph.label
        and normalized_label_key(paragraph.label) == parent_item_norm
    )
    if len(parent_matches) != 1:
        _record_decline(
            "dotted_subprovision_parent_item_ambiguous"
            if len(parent_matches) > 1
            else "dotted_subprovision_parent_item_absent"
        )
        return state
    parent_index, parent = parent_matches[0]
    subparagraph_children = tuple(
        child for child in parent.children if child.kind is IRNodeKind.SUBPARAGRAPH
    )
    subitem_matches = tuple(
        (index, child)
        for index, child in enumerate(subparagraph_children)
        if child.label
        and normalized_label_key(child.label) == subitem_norm
    )
    if len(subitem_matches) != 1:
        _record_decline(
            "dotted_subprovision_subitem_ambiguous"
            if len(subitem_matches) > 1
            else "dotted_subprovision_subitem_absent"
        )
        return state
    subitem_index, subitem = subitem_matches[0]
    if profile.synthesize_repeal_placeholders:
        replacement = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label=subitem.label,
            attrs={"lawvm_repeal_placeholder": "1"},
        )
        next_parent = _tops.replace_nth(parent, "subparagraph", subitem_index, replacement)
    else:
        next_parent = _tops.remove_nth(parent, "subparagraph", subitem_index)
    next_subsection = _tops.replace_nth(subsection, "paragraph", parent_index, next_parent)
    next_section = _tops.replace_nth(sec, "subsection", subsection_index, next_subsection)
    logger.debug("  %s → dotted subparagraph repeal", ctx_label)
    return state.with_ir(_tops.replace_at(state.ir, _tops._as_path(sec_path), next_section))


def _apply_item_repeal(
    state: "ReplayState",
    op: "_ItemApplyView | AmendmentOp | ResolvedOp",
    sec_path: Sequence[tuple[str, str]],
    sec: IRNode,
    subsecs: list[IRNode],
    profile: ReplayProfile,
    ctx_label: str,
    source_pathologies_out: list[SourcePathology] | None = None,
    strict_profile: StrictProfile | None = None,
    migration_ledger: "MigrationLedger | None" = None,
) -> "ReplayState | None":
    """REPEAL an item (kohta) within a subsection. Returns updated state or None if not applicable."""
    sec_path = _tops._as_path(sec_path)
    view = _coerce_item_apply_view(op)
    if view.op_type != "REPEAL" or not view.target_paragraph or not view.target_item:
        return None
    n = _resolve_item_subsection_index(subsecs, view.target_paragraph)
    item_norm = re.sub(r"[)\s.]", "", view.target_item).strip().lower()
    if (
        view.target_subitem
        and view.witness_rule_id == DOTTED_SOURCE_PROOF_RULE_ID
    ):
        dotted_result = _apply_dotted_subparagraph_repeal(
            state,
            view,
            sec_path,
            sec,
            subsecs,
            profile,
            ctx_label,
            source_pathologies_out,
        )
        if dotted_result is not None:
            return dotted_result
    explicit_post_repeal_shift = _is_exact_post_repeal_item_shift_authority(
        action=view.op_type,
        target_unit_kind=view.target_unit_kind,
        target_subsection=view.target_paragraph,
        target_item=view.target_item,
        target_subitem=view.target_subitem,
        target_special=view.target_special,
        shift_label=view.post_repeal_item_shift_label,
        shift_effect=view.post_repeal_item_shift_effect,
    )
    if 0 <= n < len(subsecs):
        if view.target_special != "johd":
            intro_list_blocked = False
            if view.target_paragraph == 1:
                intro_list_blocked = _report_item_intro_list_rebound(
                    source_pathologies_out=source_pathologies_out,
                    view=view,
                    subsecs=subsecs,
                    amend_sub=None,
                    strict_profile=strict_profile,
                )
            if intro_list_blocked:
                return None
            if _report_item_missing_exact_subsection_label_rebound(
                source_pathologies_out=source_pathologies_out,
                view=view,
                subsecs=subsecs,
                amend_sub=None,
                target_idx=n,
                strict_profile=strict_profile,
            ):
                return None
        sub = subsecs[n]
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        para_idx = next((i for i, p in enumerate(paras) if p.label and normalized_label_key(p.label) == item_norm), None)
        if para_idx is not None:
            if explicit_post_repeal_shift:
                shift_effect = view.post_repeal_item_shift_effect
                if shift_effect is None:
                    raise RuntimeError(
                        "exact item-shift authority lost its typed effect"
                    )
                if migration_ledger is None:
                    raise RuntimeError(
                        "FI_POST_REPEAL_ITEM_SHIFT_MIGRATION_LEDGER_REQUIRED"
                    )
                effective = view.source_effective
                if not effective:
                    raise RuntimeError(
                        "FI_POST_REPEAL_ITEM_SHIFT_EFFECTIVE_DATE_REQUIRED"
                    )
                live_label_counts = {
                    normalized_label_key(source): sum(
                        1
                        for paragraph in paras
                        if normalized_label_key(paragraph.label or "")
                        == normalized_label_key(source)
                    )
                    for source in shift_effect.source_items
                }
                unresolved_sources = tuple(
                    source
                    for source, count in live_label_counts.items()
                    if count != 1
                )
                if unresolved_sources:
                    if source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_item_shift_migration_unresolved_pathology(
                                source_statute=view.source_statute,
                                target_section=view.target_section,
                                target_subsection=str(
                                    view.target_paragraph or ""
                                ),
                                target_item=view.target_item or "",
                                missing_source_items=unresolved_sources,
                                source_clause=shift_effect.source_clause,
                            )
                        )
                    return None
            # Always synthesize a placeholder when the profile requests it.
            # Repeal and visibility are separate questions: the placeholder
            # retains the address and label so later amendments can resolve
            # anchors like "insert after kohta 15" even after kohta 15 is
            # repealed.  (PRO_RESPONSE_5_1 §8, bug: 2008/878 → 2025/163)
            synthesize_item_placeholder = (
                not explicit_post_repeal_shift
                and profile.synthesize_repeal_placeholders
            )
            if synthesize_item_placeholder:
                para = paras[para_idx]
                label = para.label or (view.target_item or "")
                placeholder_attrs = {"lawvm_repeal_placeholder": "1"}
                if has_recognizer(view.provenance, RecognizerId.UNIQUE_ITEM_LABEL_SUBSECTION_FALLBACK):
                    placeholder_attrs["lawvm_restore_materialized_stale_item_slot"] = "1"
                placeholder = _relabel_paragraph_ir(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label=label,
                        attrs=placeholder_attrs,
                    ),
                    label,
                )
                new_sub = _tops.replace_nth(sub, "paragraph", para_idx, placeholder)
            else:
                new_sub = _tops.remove_nth(sub, "paragraph", para_idx)
                if explicit_post_repeal_shift:
                    shift_effect = view.post_repeal_item_shift_effect
                    if shift_effect is None:
                        raise RuntimeError(
                            "exact item-shift authority lost its typed effect"
                        )
                    migration_by_source = {
                        normalized_label_key(source): target
                        for source, target in zip(
                            shift_effect.source_items,
                            shift_effect.target_items,
                            strict=True,
                        )
                    }
                    new_sub = _tops._with_children(
                        new_sub,
                        [
                            (
                                _relabel_paragraph_ir(
                                    child,
                                    migration_by_source[
                                        normalized_label_key(child.label or "")
                                    ],
                                )
                                if child.kind is IRNodeKind.PARAGRAPH
                                and normalized_label_key(child.label or "")
                                in migration_by_source
                                else child
                            )
                            for child in new_sub.children
                        ],
                    )
            new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
            logger.debug("  %s → kohta repeal", ctx_label)
            result = state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
            if explicit_post_repeal_shift and migration_ledger is not None:
                shift_effect = view.post_repeal_item_shift_effect
                if shift_effect is None:
                    raise RuntimeError(
                        "exact item-shift authority lost its typed effect"
                    )
                subsection_label = normalized_label_key(sub.label or "")
                effective = view.source_effective
                for source_item, target_item in zip(
                    shift_effect.source_items,
                    shift_effect.target_items,
                    strict=True,
                ):
                    source_path = tuple(sec_path) + (
                        ("subsection", subsection_label),
                        ("paragraph", source_item),
                    )
                    target_path = tuple(sec_path) + (
                        ("subsection", subsection_label),
                        ("paragraph", target_item),
                    )
                    migration_ledger.record_renumber(
                        LegalAddress(path=source_path),
                        LegalAddress(path=target_path),
                        effective=effective,
                        source_statute=view.source_statute,
                        witness=shift_effect,
                    )
            return result
        # The subsection was resolved but the targeted item label is absent from
        # its live paragraphs. The repeal is structurally a no-op, but it must
        # not vanish from the account: witness the absent anchor as a typed
        # source pathology on the production replay-findings ledger rather than
        # returning state silently. (EXIT_REAUDIT_2 V4)
        if source_pathologies_out is not None:
            source_pathologies_out.append(
                build_item_target_anchor_absent_pathology(
                    source_statute=view.source_statute,
                    target_section=view.target_section,
                    target_paragraph=str(view.target_paragraph or ""),
                    target_item=str(view.target_item or ""),
                    live_label=sub.label or "",
                    live_has_paragraphs=bool(paras),
                    amend_has_paragraphs=False,
                )
            )
    return state


def _apply_item_replace(
    state: "ReplayState",
    op: "_ItemApplyView | AmendmentOp | ResolvedOp",
    sec_path: Sequence[tuple[str, str]],
    sec: IRNode,
    subsecs: list[IRNode],
    amend_sub: IRNode | None,
    muutos_ir: IRNode | None,
    ctx_label: str,
    source_pathologies_out: list[SourcePathology] | None = None,
    strict_profile: StrictProfile | None = None,
) -> "ReplayState | None":
    """REPLACE an item (kohta) — all variants including compound and OOR."""
    sec_path = _tops._as_path(sec_path)
    view = _coerce_item_apply_view(op)
    if view.op_type != "REPLACE" or not view.target_paragraph or not view.target_item:
        return None
    # Item-level johtolause (intro) replacement: "N kohdan johtolause"
    # Replace only the intro/content of the matched paragraph while preserving
    # existing subparagraph children. Without this guard the whole paragraph
    # would be replaced, destroying subitems.
    _is_item_johd = view.target_special == "johd"
    item_johd_absent_attempted = False
    unlabelled_relabel_attempted = False
    n = _resolve_item_subsection_index(subsecs, view.target_paragraph)
    item_norm = re.sub(r"[)\s.]", "", view.target_item).strip().lower()
    compound_target = _compound_item_subitem_parts(item_norm)
    if compound_target is not None and 0 <= n < len(subsecs) and amend_sub is not None:
        parent_item_norm, subitem_norm = compound_target
        sub = subsecs[n]
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        flat_item_idx = next(
            (i for i, p in enumerate(paras) if p.label and normalized_label_key(p.label) == item_norm),
            None,
        )
        parent_idx = next(
            (i for i, p in enumerate(paras) if p.label and normalized_label_key(p.label) == parent_item_norm),
            None,
        )
        if flat_item_idx is None and parent_idx is not None:
            master_para = paras[parent_idx]
            existing_subitem = next(
                (
                    child
                    for child in master_para.children
                    if child.kind is IRNodeKind.SUBPARAGRAPH
                    and child.label
                    and normalized_label_key(child.label) == subitem_norm
                ),
                None,
            )
            replacement_subitem = _find_sparse_compound_subitem_payload(
                amend_sub,
                parent_item_norm,
                subitem_norm,
            )
            if existing_subitem is not None and replacement_subitem is not None:
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_destructive_shape_loss_risk_pathology(
                            source_statute=view.source_statute,
                            target_unit_kind=view.target_unit_kind,
                            target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                            recovery_kind=RecoveryKind.SPARSE_ALAKOHTA_REPLACE_MERGE,
                            live_sibling_count=len(
                                [c for c in master_para.children if c.kind == IRNodeKind.SUBPARAGRAPH]
                            ),
                            payload_sibling_count=1,
                        )
                    )
                if strict_profile is not None:
                    return None
                new_para = IRNode(
                    kind=master_para.kind,
                    label=master_para.label,
                    text=master_para.text,
                    attrs=dict(master_para.attrs),
                    children=tuple(
                        replacement_subitem if child is existing_subitem else child
                        for child in master_para.children
                    ),
                )
                new_sub = _tops.replace_nth(sub, "paragraph", parent_idx, new_para)
                new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                logger.debug(
                    "  %s → sparse compound alakohta replace (%s/%s)",
                    ctx_label,
                    parent_item_norm,
                    subitem_norm,
                )
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
    if _is_item_johd and 0 <= n < len(subsecs):
        sub = subsecs[n]
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        para_idx = next((i for i, p in enumerate(paras) if p.label and normalized_label_key(p.label) == item_norm), None)
        if para_idx is not None:
            master_para = paras[para_idx]
            amend_para = _find_amend_paragraph(item_norm, amend_sub, muutos_ir)
            amend_intro = None
            amend_subparagraphs: list[IRNode] = []
            if amend_para is not None:
                amend_subparagraphs = [
                    c for c in amend_para.children if _is_lettered_subparagraph_payload(c)
                ]
                amend_intro = next((c for c in amend_para.children if c.kind == IRNodeKind.INTRO), None)
                if amend_intro is None:
                    amend_content = next((c for c in amend_para.children if c.kind == IRNodeKind.CONTENT), None)
                    master_has_subparagraphs = any(c.kind == IRNodeKind.SUBPARAGRAPH for c in master_para.children)
                    if amend_content is not None and (master_has_subparagraphs or amend_subparagraphs):
                        amend_intro = IRNode(
                            kind=IRNodeKind.INTRO,
                            label=amend_content.label,
                            text=amend_content.text,
                            attrs=dict(amend_content.attrs),
                            children=tuple(amend_content.children),
                        )
            if amend_intro is None:
                amend_intro = _find_amend_intro(amend_sub, muutos_ir)
            if amend_intro is None and muutos_ir is not None:
                amend_intro = _find_amend_intro(None, muutos_ir)
            if amend_intro is not None:
                replaced = False
                subparagraphs_by_label = {
                    normalized_label_key(child.label): child
                    for child in amend_subparagraphs
                    if child.label
                }
                used_subparagraph_labels: set[str] = set()
                new_children = []
                for c in master_para.children:
                    if c.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT) and not replaced:
                        new_children.append(amend_intro)
                        replaced = True
                    elif c.kind == IRNodeKind.SUBPARAGRAPH and c.label:
                        subparagraph_label = normalized_label_key(c.label)
                        replacement = subparagraphs_by_label.get(subparagraph_label)
                        if replacement is not None:
                            new_children.append(replacement)
                            used_subparagraph_labels.add(subparagraph_label)
                        else:
                            new_children.append(c)
                    else:
                        new_children.append(c)
                for subparagraph_label, child in subparagraphs_by_label.items():
                    if subparagraph_label not in used_subparagraph_labels:
                        new_children.append(child)
                if amend_subparagraphs:
                    if source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_destructive_shape_loss_risk_pathology(
                                source_statute=view.source_statute,
                                target_unit_kind=view.target_unit_kind,
                                target_label=(
                                    f"{view.target_section} § {view.target_paragraph} mom "
                                    f"{view.target_item} kohta johd"
                                ),
                                recovery_kind=RecoveryKind.ITEM_JOHD_CLAIMED_SUBPARAGRAPH_MERGE,
                                live_sibling_count=len(
                                    [c for c in master_para.children if c.kind == IRNodeKind.SUBPARAGRAPH]
                                ),
                                payload_sibling_count=len(amend_subparagraphs),
                            )
                        )
                    if strict_profile is not None:
                        return None
                new_para = IRNode(
                    kind=master_para.kind,
                    label=master_para.label,
                    text=master_para.text,
                    attrs=dict(master_para.attrs),
                    children=tuple(new_children),
                )
                new_sub = _tops.replace_nth(sub, "paragraph", para_idx, new_para)
                new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                logger.debug("  %s → kohta johd replace (intro-only, preserving subitems)", ctx_label)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
            item_johd_absent_attempted = True
    if 0 <= n < len(subsecs):
        if view.target_paragraph == 1 and _has_intro_list_moment_shape_ir(subsecs):
            if _report_item_intro_list_rebound(
                source_pathologies_out=source_pathologies_out,
                view=view,
                subsecs=subsecs,
                amend_sub=amend_sub,
                strict_profile=strict_profile,
            ):
                return None
        elif view.target_special != "johd" and _report_item_missing_exact_subsection_label_rebound(
            source_pathologies_out=source_pathologies_out,
            view=view,
            subsecs=subsecs,
            amend_sub=amend_sub,
            target_idx=n,
            strict_profile=strict_profile,
        ):
            return None
        sub = subsecs[n]
        paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        if not paras and amend_sub is not None:
            merged_content_sub = _merge_letter_item_from_content_subsection_ir(sub, amend_sub, item_norm)
            if merged_content_sub is not None:
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_destructive_shape_loss_risk_pathology(
                            source_statute=view.source_statute,
                            target_unit_kind=view.target_unit_kind,
                            target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                            recovery_kind=RecoveryKind.CONTENT_ONLY_ROW_MERGE,
                            live_sibling_count=_count_content_row_markers(sub),
                            payload_sibling_count=_count_content_row_markers(amend_sub),
                        )
                    )
                if strict_profile is not None:
                    return None
                new_sec = _tops.replace_nth(sec, "subsection", n, merged_content_sub)
                logger.debug("  %s → kohta replace (content-only row merge)", ctx_label)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
        para_idx = next((i for i, p in enumerate(paras) if p.label and normalized_label_key(p.label) == item_norm), None)
        # When the amendment body contains multiple explicitly-labeled subsections,
        # use target_paragraph to select the correct one.  Without this, the slot
        # assignment can assign an item op for subsection N to the wrong amendment
        # subsection when two subsections both carry a paragraph with the same label
        # (e.g. both subsection 1 and subsection 2 have a "2)" paragraph).
        if amend_sub is None and muutos_ir is not None and view.target_paragraph is not None:
            _amend_subs_multi = [c for c in muutos_ir.children if c.kind == IRNodeKind.SUBSECTION]
            if len(_amend_subs_multi) > 1:
                _tp_norm = normalized_label_key(str(view.target_paragraph))
                _matched = next(
                    (s for s in _amend_subs_multi if normalized_label_key(s.label) == _tp_norm),
                    None,
                )
                if _matched is not None:
                    amend_sub = _matched
        amend_para = _find_amend_paragraph(item_norm, amend_sub, muutos_ir)
        # Letter-vs-digit kohta reconciliation: an op may author the target with a
        # letter scheme (a/e) while the live consolidation numbers the same items
        # with digits (1..13). Resolve the letter to its ordinal digit slot only
        # when the live list is uniformly digit-labelled, then relabel the payload
        # to the live digit so the rewritten tree stays in the live numbering.
        if para_idx is None and amend_para is not None:
            reconciled_idx = _reconcile_letter_item_to_digit_index(item_norm, paras)
            if reconciled_idx is not None:
                live_digit_label = normalized_label_key(paras[reconciled_idx].label)
                source_letter_label = item_norm
                # Identity was assigned by ordinal position (letter → ordinal
                # digit slot), not by an intrinsic label match. Witness the
                # positional guess on the production source-pathology ledger
                # rather than only emitting a console logger.debug.
                # (EXIT_REAUDIT_2 V5; LAWVM_PIPELINE_CONTRACT §1/§8.)
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_item_target_positional_rebind_pathology(
                            source_statute=view.source_statute,
                            target_section=view.target_section,
                            target_paragraph=str(view.target_paragraph or ""),
                            source_item_label=source_letter_label,
                            assigned_item_label=live_digit_label,
                            ordinal=ord(source_letter_label) - ord("a") + 1,
                            live_item_count=len(paras),
                        )
                    )
                para_idx = reconciled_idx
                item_norm = live_digit_label
                amend_para = _relabel_paragraph_ir(amend_para, live_digit_label)
                logger.debug(
                    "  %s → kohta letter→digit reconcile (%s→%s)",
                    ctx_label,
                    view.target_item,
                    live_digit_label,
                )
        if para_idx is not None and amend_para is not None:
            if amend_sub is not None:
                merged_para = _merge_sparse_alakohta_replace_ir(paras[para_idx], amend_sub, item_norm)
                if merged_para is not None:
                    if source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_destructive_shape_loss_risk_pathology(
                                source_statute=view.source_statute,
                                target_unit_kind=view.target_unit_kind,
                                target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                                recovery_kind=RecoveryKind.SPARSE_ALAKOHTA_REPLACE_MERGE,
                                live_sibling_count=len(
                                    [c for c in paras[para_idx].children if c.kind == IRNodeKind.SUBPARAGRAPH]
                                ),
                                payload_sibling_count=len(
                                    [
                                        c
                                        for c in amend_sub.children
                                        if c.kind == IRNodeKind.PARAGRAPH
                                        and c.label
                                        and re.fullmatch(r"[a-z]", normalized_label_key(c.label))
                                    ]
                                ),
                            )
                        )
                    if strict_profile is not None:
                        return None
                    new_sub = _tops.replace_nth(sub, "paragraph", para_idx, merged_para)
                    new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                    new_sec = _prune_duplicate_tail_subsection_after_sparse_item_merge(
                        new_sec,
                        n,
                        merged_para,
                        source_statute=view.source_statute,
                        source_pathologies_out=source_pathologies_out,
                    )
                    logger.debug("  %s → sparse alakohta replace", ctx_label)
                    return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
                sanitized_para = _sanitize_shared_tail_item_replace_paragraph_ir(
                    sub, paras[para_idx], amend_para, para_idx=para_idx
                )
                if sanitized_para is not None:
                    if source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_destructive_shape_loss_risk_pathology(
                                source_statute=view.source_statute,
                                target_unit_kind=view.target_unit_kind,
                                target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                                recovery_kind=RecoveryKind.SHARED_TAIL_ITEM_REPLACE_SANITIZE,
                                live_sibling_count=len([c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]),
                                payload_sibling_count=len(
                                    [
                                        c
                                        for c in amend_para.children
                                        if c.kind in (
                                            IRNodeKind.SUBPARAGRAPH,
                                            IRNodeKind.CONTENT,
                                            IRNodeKind.INTRO,
                                        )
                                    ]
                                ),
                            )
                        )
                    if strict_profile is not None:
                        return None
                    new_sub = _tops.replace_nth(sub, "paragraph", para_idx, sanitized_para)
                    new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                    logger.debug("  %s → kohta replace (shared-tail sanitize)", ctx_label)
                    return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
            # Provenance: 2006/603 section:2 — amendment 2014/1186 REPLACE(4)+INSERT(4a) duplication
            # Strip compound-label subparagraphs (digit+letter, e.g. "4a") from the
            # replacement payload. The Finlex AKN body XML nests <subparagraph num="4 a)">
            # inside <paragraph num="4)"> when a sibling INSERT op introduces item:4a.
            # Those subparagraphs will be materialized by the INSERT op as flat paragraph
            # siblings, so including them here would produce a duplicate.
            # Pure letter subparagraphs (a, b, c …) are legitimate sub-enumerations and
            # must NOT be stripped.
            _has_compound_sp = any(
                c.kind == IRNodeKind.SUBPARAGRAPH
                and c.label
                # lawvm-regex: owning_parser compound-label shape test on owned child.label, not source text
                and _COMPOUND_SUBPARAGRAPH_LABEL_RE.match(normalized_label_key(c.label))
                for c in amend_para.children
            )
            if _has_compound_sp:
                orig_children = amend_para.children
                stripped_children = tuple(
                    c for c in orig_children
                    if not (
                        c.kind == IRNodeKind.SUBPARAGRAPH
                        and c.label
                        # lawvm-regex: owning_parser compound-label shape test on owned child.label, not source text
                        and _COMPOUND_SUBPARAGRAPH_LABEL_RE.match(normalized_label_key(c.label))
                    )
                )
                amend_para = IRNode(
                    kind=amend_para.kind,
                    label=amend_para.label,
                    text=amend_para.text,
                    attrs=dict(amend_para.attrs),
                    children=stripped_children,
                )
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_destructive_shape_loss_risk_pathology(
                            source_statute=view.source_statute,
                            target_unit_kind=view.target_unit_kind,
                            target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                            recovery_kind=RecoveryKind.COMPOUND_LABEL_SUBPARAGRAPH_STRIP,
                            live_sibling_count=len(
                                [c for c in orig_children if c.kind == IRNodeKind.SUBPARAGRAPH]
                            ),
                            payload_sibling_count=len(
                                [
                                    c
                                    for c in orig_children
                                    if c.kind == IRNodeKind.SUBPARAGRAPH
                                    and c.label
                                    # lawvm-regex: owning_parser compound-label shape test on owned child.label, not source text
                                    and _COMPOUND_SUBPARAGRAPH_LABEL_RE.match(normalized_label_key(c.label))
                                ]
                            ),
                        )
                    )
                if strict_profile is not None:
                    return None
                logger.debug(
                    "  %s → stripped %d compound-label subparagraph(s) from REPLACE payload",
                    ctx_label,
                    len(orig_children) - len(stripped_children),
                )
            # Safety net: when the master paragraph has subparagraph children
            # but the replacement does not, preserve them only for true
            # intro-only payloads. A normal content replace must be allowed to
            # delete obsolete subparagraphs (e.g. 1987/990 §2 / 2008/342 item 4).
            master_sps = [c for c in paras[para_idx].children if c.kind == IRNodeKind.SUBPARAGRAPH]
            amend_sps = [c for c in amend_para.children if c.kind == IRNodeKind.SUBPARAGRAPH]
            amend_has_intro = any(c.kind == IRNodeKind.INTRO for c in amend_para.children)
            amend_has_content = any(c.kind == IRNodeKind.CONTENT for c in amend_para.children)
            amend_has_omission = amend_sub is not None and any(c.kind == IRNodeKind.OMISSION for c in amend_sub.children)
            preserve_master_sps = False
            if master_sps and not amend_sps:
                if not amend_has_content and amend_has_intro:
                    preserve_master_sps = True
                elif amend_has_omission and len(master_sps) == 1 and _is_carried_tail_subparagraph(master_sps[0]):
                    preserve_master_sps = not _has_standalone_tail_payload_after_amend_sub(muutos_ir, amend_sub)
                    if not preserve_master_sps:
                        if source_pathologies_out is not None:
                            source_pathologies_out.append(
                                build_destructive_shape_loss_risk_pathology(
                                    source_statute=view.source_statute,
                                    target_unit_kind=view.target_unit_kind,
                                    target_label=(
                                        f"{view.target_section} § {view.target_paragraph} mom "
                                        f"{view.target_item} kohta"
                                    ),
                                    recovery_kind=RecoveryKind.ITEM_REPLACE_STANDALONE_TAIL_PRUNE,
                                    live_sibling_count=len(master_sps),
                                    payload_sibling_count=1,
                                )
                            )
                        if strict_profile is not None:
                            return None
                        logger.debug(
                            "  %s → pruned stale carried-tail subparagraph; source has standalone tail payload",
                            ctx_label,
                        )
            if preserve_master_sps:
                amend_para = IRNode(
                    kind=amend_para.kind,
                    label=amend_para.label,
                    text=amend_para.text,
                    attrs=dict(amend_para.attrs),
                    children=tuple(amend_para.children) + tuple(master_sps),
                )
                logger.debug(
                    "  %s → preserved %d master subparagraph(s) during bounded omission-aware item replace",
                    ctx_label,
                    len(master_sps),
                )
            if item_johd_absent_attempted and source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_item_target_structure_absent_pathology(
                        source_statute=view.source_statute,
                        target_section=view.target_section,
                        target_paragraph=str(view.target_paragraph or ""),
                        target_item=str(view.target_item or ""),
                        live_has_paragraphs=any(
                            any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children) for sub in subsecs
                        ),
                        amend_has_paragraphs=bool(
                            amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                        ),
                    )
                )
            new_sub = _tops.replace_nth(sub, "paragraph", para_idx, amend_para)
            (
                new_sec,
                unproved_tail_subsection_absorb_candidate,
            ) = _quarantine_tail_subsection_absorb_candidate_after_item_replace(
                sec,
                n,
                new_sub,
                amend_sub,
                muutos_ir,
                item_norm,
                source_statute=view.source_statute,
                source_pathologies_out=source_pathologies_out,
            )
            if (
                unproved_tail_subsection_absorb_candidate
                and strict_profile is not None
            ):
                return None
            logger.debug("  %s → kohta replace", ctx_label)
            return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
        if para_idx is None and amend_para is not None and not paras and amend_sub is not None:
            merged_text_sub = _merge_letter_item_into_content_only_subsection_ir(sub, amend_para, item_norm)
            if merged_text_sub is not None:
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_destructive_shape_loss_risk_pathology(
                            source_statute=view.source_statute,
                            target_unit_kind=view.target_unit_kind,
                            target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                            recovery_kind=RecoveryKind.CONTENT_ONLY_LETTER_ROW_MERGE,
                            live_sibling_count=_count_content_row_markers(sub),
                            payload_sibling_count=1,
                        )
                    )
                if strict_profile is not None:
                    return None
                new_sec = _tops.replace_nth(sec, "subsection", n, merged_text_sub)
                logger.debug("  %s → kohta replace (content-only letter-row merge)", ctx_label)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_item_target_structure_absent_pathology(
                        source_statute=view.source_statute,
                        target_section=view.target_section,
                        target_paragraph=str(view.target_paragraph),
                        target_item=str(view.target_item or ""),
                        live_has_paragraphs=False,
                        amend_has_paragraphs=any(c.kind == IRNodeKind.PARAGRAPH for c in amend_sub.children),
                    )
                )
        if (
            para_idx is None
            and amend_para is not None
            and paras
            and sub.label == str(view.target_paragraph)
            and (
                re.fullmatch(r"\d+", item_norm)
                or (
                    re.fullmatch(r"[a-z]", item_norm)
                    and all(
                        p.label and re.fullmatch(r"[a-z]", normalized_label_key(p.label))
                        for p in paras
                    )
                )
            )
        ):
            prev_tok = _previous_item_token(item_norm)
            anchor_idx = None
            if prev_tok is not None:
                anchor_idx = next(
                    (i for i, p in enumerate(paras) if p.label and normalized_label_key(p.label) == prev_tok), None
                )
            if anchor_idx is not None or item_norm == "1":
                new_sub = _insert_item_with_suffix_renumber_ir(
                    sub,
                    amend_para,
                    item_norm,
                    anchor_idx,
                    source_statute=view.source_statute,
                    source_pathologies_out=source_pathologies_out,
                )
                new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                recovery_kind = (
                    RecoveryKind.LETTER_ITEM_REPLACE_AS_INSERT
                    if re.fullmatch(r"[a-z]", item_norm)
                    else RecoveryKind.NUMERIC_ITEM_REPLACE_AS_INSERT
                )
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_destructive_shape_loss_risk_pathology(
                            source_statute=view.source_statute,
                            target_unit_kind=view.target_unit_kind,
                            target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                            recovery_kind=recovery_kind,
                            live_sibling_count=len(paras),
                            payload_sibling_count=1,
                        )
                    )
                if strict_profile is not None:
                    return None
                logger.debug("  %s → kohta replace-as-insert (%s recovery)", ctx_label, recovery_kind)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
        if para_idx is not None and amend_para is None and amend_sub is not None:
            unlabelled_relabel_attempted = True
            amend_unlabelled_paras = [c for c in amend_sub.children if c.kind == IRNodeKind.PARAGRAPH and not c.label]
            amend_labelled_paras = [c for c in amend_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label]
            if len(amend_unlabelled_paras) == 1 and not amend_labelled_paras:
                unlabelled_para = amend_unlabelled_paras[0]
                relabelled = _relabel_paragraph_ir(unlabelled_para, item_norm)
                new_sub = _tops.replace_nth(sub, "paragraph", para_idx, relabelled)
                new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                logger.debug("  %s → kohta replace (unlabelled amend para)", ctx_label)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
    item_norm_cmpd = re.sub(r"[)\s.]", "", view.target_item).strip().lower()
    # lawvm-regex: owning_parser static shape split of an already-normalized label token (item_norm_cmpd), not source text
    m_cmpd = _COMPOUND_LABEL_SPLIT_RE.match(item_norm_cmpd)
    if m_cmpd:
        para_digit = m_cmpd.group(1)
        n = view.target_paragraph - 1
        if 0 <= n < len(subsecs):
            sub = subsecs[n]
            paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
            master_para_idx = next(
                (i for i, p in enumerate(paras) if p.label and normalized_label_key(p.label) == para_digit),
                None,
            )
            amend_para_src = _find_amend_paragraph(para_digit, amend_sub, muutos_ir)
            _amend_has_sp = amend_para_src is not None and any(
                c.kind in (IRNodeKind.SUBPARAGRAPH, IRNodeKind.OMISSION)
                for c in amend_para_src.children
            )
            if master_para_idx is not None and _amend_has_sp and amend_para_src is not None:
                master_para = paras[master_para_idx]
                new_para_children = _build_compound_item_omission_children(master_para, amend_para_src)
                replacement = IRNode(
                    kind=master_para.kind,
                    label=master_para.label,
                    text=master_para.text,
                    attrs=dict(master_para.attrs),
                    children=tuple(new_para_children),
                )
                new_sub = _tops.replace_nth(sub, "paragraph", master_para_idx, replacement)
                new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                logger.debug("  %s → compound kohta replace (%s→subpara)", ctx_label, para_digit)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))

    if amend_sub is not None:
        n = view.target_paragraph - 1
        if n >= len(subsecs):
            item_norm_oor = re.sub(r"[)\s.]", "", view.target_item).strip().lower()
            amend_para_oor = _find_amend_paragraph(item_norm_oor, amend_sub, muutos_ir)
            if amend_para_oor is not None and source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_destructive_shape_loss_risk_pathology(
                        source_statute=view.source_statute,
                        target_unit_kind=view.target_unit_kind,
                        target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                        recovery_kind=RecoveryKind.BLOCKED_OOR_SUBSECTION_APPEND,
                        live_sibling_count=len(subsecs),
                        payload_sibling_count=1,
                    )
                )
    if source_pathologies_out is not None:
        live_has_structure = any(_subsection_exposes_targetable_item_structure(sub, item_norm) for sub in subsecs)
        amend_has_structure = _subsection_exposes_targetable_item_structure(amend_sub, item_norm)
        if not live_has_structure and not amend_has_structure:
            source_pathologies_out.append(
                build_item_target_structure_absent_pathology(
                    source_statute=view.source_statute,
                    target_section=view.target_section,
                    target_paragraph=str(view.target_paragraph or ""),
                    target_item=str(view.target_item or ""),
                    live_has_paragraphs=any(any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children) for sub in subsecs),
                    amend_has_paragraphs=bool(
                        amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                    ),
                )
            )
    if (item_johd_absent_attempted or unlabelled_relabel_attempted) and source_pathologies_out is not None:
        source_pathologies_out.append(
            build_item_target_structure_absent_pathology(
                source_statute=view.source_statute,
                target_section=view.target_section,
                target_paragraph=str(view.target_paragraph or ""),
                target_item=str(view.target_item or ""),
                live_has_paragraphs=any(
                    any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children) for sub in subsecs
                ),
                amend_has_paragraphs=bool(
                    amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                ),
            )
        )
    return None


def _resolve_item_insert_subsection_index(subsecs: list[IRNode], target: int) -> int:
    exact_idx = _resolve_insert_occupant_index(
        subsecs, IRNodeKind.SUBSECTION, str(target),
        reason_code="item_insert_parent_ambiguous",
    )
    if target == 1 and _has_intro_list_moment_shape_ir(subsecs):
        return 1
    return exact_idx if exact_idx is not None else target - 1


def _resolve_item_insert_live_parent(
    subsecs: list[IRNode],
    index: int,
    requested_subsection: int,
    live_subsecs: list[IRNode] | None,
) -> IRNode:
    """Check the actual parent selected by exact, positional or recovery routing."""
    parent = subsecs[index]
    label = parent.label or ""
    key = normalized_label_key(label)
    if key:
        # The requested label was checked when resolving the preferred index.
        if key != str(requested_subsection):
            _resolve_insert_occupant_index(
                subsecs, IRNodeKind.SUBSECTION, key,
                reason_code="item_insert_parent_ambiguous",
            )
        if live_subsecs is not None:
            live_idx = _resolve_insert_occupant_index(
                live_subsecs, IRNodeKind.SUBSECTION, key,
                reason_code="item_insert_parent_ambiguous",
            )
            if live_idx is not None:
                return live_subsecs[live_idx]
    elif (
        live_subsecs is not None
        and index < len(live_subsecs)
        and not normalized_label_key(live_subsecs[index].label)
    ):
        return live_subsecs[index]
    if live_subsecs is not None:
        raise InsertTargetResolutionError(
            "item_insert_live_parent_not_found",
            f"Item Insert merge base subsection {label!r} has no corresponding live parent",
        )
    return parent


def _apply_item_insert(
    state: "ReplayState",
    op: "_ItemApplyView | AmendmentOp | ResolvedOp",
    sec_path: Sequence[tuple[str, str]],
    sec: IRNode,
    subsecs: list[IRNode],
    amend_sub: IRNode | None,
    muutos_ir: IRNode | None,
    ctx_label: str,
    source_pathologies_out: list[SourcePathology] | None = None,
    strict_profile: StrictProfile | None = None,
    *,
    live_subsecs: list[IRNode] | None = None,
) -> "ReplayState | None":
    """INSERT an item (kohta) — standard and compound variants."""
    sec_path = _tops._as_path(sec_path)
    view = _coerce_item_apply_view(op)
    target_subsection = view.target_paragraph
    if view.op_type != "INSERT" or not target_subsection or not view.target_item:
        return None
    n = _resolve_item_insert_subsection_index(subsecs, target_subsection)
    item_norm = normalized_label_key(view.target_item)
    if live_subsecs is not None:
        # The historical base cannot settle ambiguity in the live request.
        live_n = _resolve_item_insert_subsection_index(live_subsecs, target_subsection)
        if 0 <= live_n < len(live_subsecs):
            live_parent = _resolve_item_insert_live_parent(live_subsecs, live_n, target_subsection, None)
            _resolve_insert_occupant_index(
                live_parent.children, IRNodeKind.PARAGRAPH, item_norm,
                reason_code="item_insert_target_ambiguous",
            )
    amend_para = _find_amend_paragraph(item_norm, amend_sub, muutos_ir)
    numeric_anchor_missing = False
    if amend_para is not None:
        if view.target_special != "johd":
            intro_list_blocked = False
            if view.target_paragraph == 1:
                intro_list_blocked = _report_item_intro_list_rebound(
                    source_pathologies_out=source_pathologies_out,
                    view=view,
                    subsecs=subsecs,
                    amend_sub=amend_sub,
                    strict_profile=strict_profile,
                )
            if intro_list_blocked:
                return None
            if _report_item_missing_exact_subsection_label_rebound(
                source_pathologies_out=source_pathologies_out,
                view=view,
                subsecs=subsecs,
                amend_sub=amend_sub,
                target_idx=n,
                strict_profile=strict_profile,
            ):
                return None
        compound_slot_collision_label: str | None = None
        compound_slot_collision_reported = False
        candidates = []
        if 0 <= n < len(subsecs):
            candidates.append((n, subsecs[n]))
        for alt_i, alt_sub in enumerate(subsecs):
            if alt_i != n and any(c.kind == IRNodeKind.PARAGRAPH for c in alt_sub.children):
                candidates.append((alt_i, alt_sub))
        for sub_i, sub in candidates:
            live_parent = _resolve_item_insert_live_parent(subsecs, sub_i, target_subsection, live_subsecs)
            if live_subsecs is not None:
                _resolve_insert_occupant_index(
                    live_parent.children, IRNodeKind.PARAGRAPH, item_norm,
                    reason_code="item_insert_target_ambiguous",
                )
            paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
            existing_idx = _resolve_insert_occupant_index(
                paras, IRNodeKind.PARAGRAPH, item_norm,
                reason_code="item_insert_target_ambiguous",
            )
            if existing_idx is not None and paras[existing_idx].attrs.get("lawvm_repeal_placeholder") == "1":
                # INSERT targets a slot that was previously repealed and now
                # has only a placeholder.  The placeholder must be replaced
                # (not inserted alongside) so the label stays in place and
                # subsequent items keep their numbers.  Inserting *after* the
                # predecessor anchor would push the placeholder one slot
                # forward and trigger a cascade renumber.
                # (PRO_RESPONSE_5_1 §8 follow-up; bug: 2008/878 insert 16 after
                # repeal of 16 cascades 17→18, 18→19 … shifting all later kohdas)
                relabelled = _relabel_paragraph_ir(amend_para, item_norm)
                new_sub = _tops.replace_nth(sub, "paragraph", existing_idx, relabelled)
                new_sec = _tops.replace_nth(sec, "subsection", sub_i, new_sub)
                logger.debug("  %s → kohta insert-over-repeal-placeholder (sub %s)", ctx_label, sub_i + 1)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
            if (
                sub_i == n
                and existing_idx is not None
                and _equivalent_occupied_item_insert_payload(
                    paras[existing_idx], amend_para, item_norm
                )
            ):
                # The source instruction is an idempotent repeat of an item
                # already present in its explicitly targeted subsection.  Keep
                # the occupied-slot pathology as proof; permissive replay may
                # account for the operation as a typed no-write, while strict
                # mode still rejects the source pathology.
                if source_pathologies_out is not None:
                    occupied_target_address_path = _occupied_item_target_address_path(
                        sec_path,
                        sub,
                        paras[existing_idx],
                        fallback_subsection=view.target_paragraph,
                        fallback_item=view.target_item,
                    )
                    source_pathologies_out.append(
                        build_item_target_slot_occupied_pathology(
                            source_statute=view.source_statute,
                            target_section=view.target_section,
                            target_paragraph=str(view.target_paragraph or ""),
                            target_item=str(view.target_item or ""),
                            occupied_item_label=paras[existing_idx].label or item_norm,
                            live_has_paragraphs=any(
                                any(child.kind == IRNodeKind.PARAGRAPH for child in candidate.children)
                                for candidate in subsecs
                            ),
                            amend_has_paragraphs=bool(
                                amend_sub is not None
                                and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                            ),
                            resolution_rule_id=_EQUIVALENT_OCCUPIED_ITEM_INSERT_NOOP_RULE_ID,
                            occupied_target_address_path=occupied_target_address_path,
                        )
                    )
                if strict_profile is not None:
                    return None
                logger.debug(
                    "  %s → equivalent occupied item insert no-op (sub %s)",
                    ctx_label,
                    sub_i + 1,
                )
                return state
            if existing_idx is not None and amend_sub is not None:
                merged_para = _merge_sparse_alakohta_insert_ir(paras[existing_idx], amend_sub, item_norm)
                if merged_para is not None:
                    if source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_destructive_shape_loss_risk_pathology(
                                source_statute=view.source_statute,
                                target_unit_kind=view.target_unit_kind,
                                target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                                recovery_kind=RecoveryKind.SPARSE_ALAKOHTA_INSERT_MERGE,
                                live_sibling_count=len(
                                    [c for c in paras[existing_idx].children if c.kind == IRNodeKind.SUBPARAGRAPH]
                                ),
                                payload_sibling_count=len(
                                    [
                                        c
                                        for c in amend_sub.children
                                        if c.kind == IRNodeKind.PARAGRAPH
                                        and c.label
                                        and re.fullmatch(r"[a-z]", normalized_label_key(c.label))
                                    ]
                                ),
                            )
                        )
                    if strict_profile is not None:
                        return None
                    new_sub = _tops.replace_nth(sub, "paragraph", existing_idx, merged_para)
                    new_sec = _tops.replace_nth(sec, "subsection", sub_i, new_sub)
                    new_sec = _prune_duplicate_tail_subsection_after_sparse_item_merge(
                        new_sec,
                        sub_i,
                        merged_para,
                        source_statute=view.source_statute,
                        source_pathologies_out=source_pathologies_out,
                    )
                    logger.debug("  %s → sparse alakohta insert (sub %s)", ctx_label, sub_i + 1)
                    return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
            if existing_idx is not None and re.fullmatch(r"\d+[a-z]", item_norm):
                compound_slot_collision_label = paras[existing_idx].label or item_norm
                if source_pathologies_out is not None and not compound_slot_collision_reported:
                    occupied_target_address_path = _occupied_item_target_address_path(
                        sec_path,
                        sub,
                        paras[existing_idx],
                        fallback_subsection=view.target_paragraph,
                        fallback_item=view.target_item,
                    )
                    source_pathologies_out.append(
                        build_item_target_slot_occupied_pathology(
                            source_statute=view.source_statute,
                            target_section=view.target_section,
                            target_paragraph=str(view.target_paragraph or ""),
                            target_item=str(view.target_item or ""),
                            occupied_item_label=compound_slot_collision_label,
                            live_has_paragraphs=any(
                                any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children)
                                for sub in subsecs
                            ),
                            amend_has_paragraphs=bool(
                                amend_sub is not None
                                and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                            ),
                            occupied_target_address_path=occupied_target_address_path,
                        )
                    )
                    compound_slot_collision_reported = True
                continue
            prev_tok = _previous_item_token(item_norm)
            anchor_idx = None
            if prev_tok is not None:
                anchor_idx = next(
                    (i for i, p in enumerate(paras) if p.label and normalized_label_key(p.label) == prev_tok), None
                )
            if anchor_idx is not None or sub_i == n:
                pathology_count_before = len(source_pathologies_out) if source_pathologies_out is not None else 0
                new_sub = _insert_item_with_suffix_renumber_ir(
                    sub,
                    amend_para,
                    item_norm,
                    anchor_idx,
                    source_statute=view.source_statute,
                    source_pathologies_out=source_pathologies_out,
                )
                if strict_profile is not None and source_pathologies_out is not None:
                    new_pathologies = source_pathologies_out[pathology_count_before:]
                    if any(
                        pathology.code == "DESTRUCTIVE_SHAPE_LOSS_RISK"
                        and pathology.detail.get("recovery_kind")
                        in {
                            RecoveryKind.ITEM_INSERT_SUFFIX_RENUMBER,
                            RecoveryKind.ITEM_INSERT_TAIL_WRAPUP_ABSORB,
                        }
                        for pathology in new_pathologies
                    ):
                        return None
                merged_para = next(
                    (
                        child
                        for child in new_sub.children
                        if child.kind == IRNodeKind.PARAGRAPH and child.label and normalized_label_key(child.label) == item_norm
                    ),
                    None,
                )
                new_sec = _tops.replace_nth(sec, "subsection", sub_i, new_sub)
                collapsed_sec = (
                    _collapse_absorbed_tail_subsection_ir(
                        new_sec,
                        sub_i,
                        merged_para,
                        source_statute=view.source_statute,
                        source_pathologies_out=source_pathologies_out,
                    )
                    if merged_para is not None
                    else None
                )
                logger.debug("  %s → kohta insert (sub %s)", ctx_label, sub_i + 1)
                final_sec = collapsed_sec if collapsed_sec is not None else new_sec
                new_ir = _tops.replace_at(state.ir, sec_path, final_sec)
                return state.with_ir(new_ir)
            if prev_tok is not None and anchor_idx is None and item_norm != "1":
                numeric_anchor_missing = True

    # lawvm-regex: owning_parser static shape split of an already-normalized label token (item_norm), not source text
    m_ci = _COMPOUND_LABEL_SPLIT_RE.match(item_norm)
    compound_recovery_attempted = False
    compound_slot_collision_label: str | None = None
    compound_slot_collision_reported = False
    if m_ci:
        para_digit_ci = m_ci.group(1)
        sub_letter_ci = m_ci.group(2)
        if 0 <= n < len(subsecs):
            compound_recovery_attempted = True
            sub = subsecs[n]
            live_parent = _resolve_item_insert_live_parent(subsecs, n, target_subsection, live_subsecs)
            paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
            master_para_idx_ci = _resolve_insert_occupant_index(
                paras, IRNodeKind.PARAGRAPH, para_digit_ci,
                reason_code="item_insert_parent_ambiguous",
            )
            amend_para_ci = _find_amend_paragraph(para_digit_ci, amend_sub, muutos_ir)
            if master_para_idx_ci is not None and amend_para_ci is not None:
                master_para_ci = paras[master_para_idx_ci]
                new_sp = next(
                    (c for c in amend_para_ci.children if c.kind == IRNodeKind.SUBPARAGRAPH and c.label == sub_letter_ci),
                    None,
                )
                if new_sp is None and amend_sub is not None:
                    flat_sp = next(
                        (
                            c
                            for c in amend_sub.children
                            if c.kind == IRNodeKind.PARAGRAPH
                            and c.label
                            and normalized_label_key(c.label) == sub_letter_ci
                        ),
                        None,
                    )
                    if flat_sp is not None:
                        new_sp = _paragraph_to_subparagraph_ir(flat_sp, sub_letter_ci)
                if new_sp is not None:
                    if live_subsecs is not None:
                        live_item_idx = _resolve_insert_occupant_index(
                            live_parent.children, IRNodeKind.PARAGRAPH, para_digit_ci,
                            reason_code="item_insert_parent_ambiguous",
                        )
                        if live_item_idx is None:
                            raise InsertTargetResolutionError(
                                "item_insert_live_parent_not_found",
                                f"Item Insert merge base item {para_digit_ci!r} has no corresponding live parent",
                            )
                        _resolve_insert_occupant_index(
                            live_parent.children[live_item_idx].children,
                            IRNodeKind.SUBPARAGRAPH, sub_letter_ci,
                            reason_code="item_insert_target_ambiguous",
                        )
                    existing_sps = [c for c in master_para_ci.children if c.kind == IRNodeKind.SUBPARAGRAPH]
                    # Idempotent compound INSERT: when an earlier op in the same
                    # amendment already carried this alakohta into the master
                    # paragraph (e.g. a whole-item REPLACE whose source snapshot
                    # already includes the newly-inserted sub-item), the explicit
                    # "lisätään … uusi <letter> alakohta" INSERT is redundant.
                    # Appending it anyway double-emits the label and materializes a
                    # duplicate_label invariant violation in later PIT snapshots.
                    # Replace the already-present sub-item in place instead, which is
                    # loss-free (INSERT content is authoritative) and label-stable.
                    occupied_sp_idx = _resolve_insert_occupant_index(
                        master_para_ci.children, IRNodeKind.SUBPARAGRAPH, sub_letter_ci,
                        reason_code="item_insert_target_ambiguous",
                    )
                    prev_letter = _previous_item_token(sub_letter_ci)
                    anchor_sp_idx = None
                    if prev_letter is not None:
                        anchor_sp_idx = next((i for i, sp in enumerate(existing_sps) if sp.label == prev_letter), None)
                    if occupied_sp_idx is not None:
                        new_sp_children = list(master_para_ci.children)
                        new_sp_children[occupied_sp_idx] = new_sp
                    elif anchor_sp_idx is not None:
                        new_sp_children = []
                        for i, c in enumerate(master_para_ci.children):
                            new_sp_children.append(c)
                            if c.kind == IRNodeKind.SUBPARAGRAPH and c is existing_sps[anchor_sp_idx]:
                                new_sp_children.append(new_sp)
                    else:
                        new_sp_children = list(master_para_ci.children) + [new_sp]
                    if occupied_sp_idx is None and source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_destructive_shape_loss_risk_pathology(
                                source_statute=view.source_statute,
                                target_unit_kind="section",
                                target_label=f"{view.target_section} § {view.target_paragraph} mom {view.target_item} kohta",
                                recovery_kind=RecoveryKind.COMPOUND_ITEM_INSERT_APPEND,
                                live_sibling_count=len(existing_sps),
                                payload_sibling_count=1,
                            )
                        )
                    merged_para_ci = IRNode(
                        kind=master_para_ci.kind,
                        label=master_para_ci.label,
                        text=master_para_ci.text,
                        attrs=dict(master_para_ci.attrs),
                        children=tuple(new_sp_children),
                    )
                    if strict_profile is not None:
                        return None
                    new_sub = _tops.replace_nth(sub, "paragraph", master_para_idx_ci, merged_para_ci)
                    new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                    logger.debug("  %s → compound kohta insert (%s→%s)", ctx_label, para_digit_ci, sub_letter_ci)
                    return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
    if compound_recovery_attempted and source_pathologies_out is not None and compound_slot_collision_label is None:
        source_pathologies_out.append(
            build_item_target_structure_absent_pathology(
                source_statute=view.source_statute,
                target_section=view.target_section,
                target_paragraph=str(view.target_paragraph or ""),
                target_item=str(view.target_item or ""),
                live_has_paragraphs=any(
                    any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children) for sub in subsecs
                ),
                amend_has_paragraphs=bool(
                    amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                ),
            )
        )
    if compound_slot_collision_label is not None and source_pathologies_out is not None and not compound_slot_collision_reported:
        source_pathologies_out.append(
            build_item_target_slot_occupied_pathology(
                source_statute=view.source_statute,
                target_section=view.target_section,
                target_paragraph=str(view.target_paragraph or ""),
                target_item=str(view.target_item or ""),
                occupied_item_label=compound_slot_collision_label,
                live_has_paragraphs=any(
                    any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children) for sub in subsecs
                ),
                amend_has_paragraphs=bool(
                    amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                ),
            )
        )
    if numeric_anchor_missing and source_pathologies_out is not None:
        source_pathologies_out.append(
            build_item_target_anchor_absent_pathology(
                source_statute=view.source_statute,
                target_section=view.target_section,
                target_paragraph=str(view.target_paragraph or ""),
                target_item=str(view.target_item or ""),
                live_label="",
                live_has_paragraphs=any(
                    any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children) for sub in subsecs
                ),
                amend_has_paragraphs=bool(
                    amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                ),
            )
        )
    return None


def _apply_special_targets(
    state: "ReplayState",
    op: "_ItemApplyView | AmendmentOp | ResolvedOp",
    sec_path: Sequence[tuple[str, str]],
    sec: IRNode,
    subsecs: list[IRNode],
    amend_sub: IRNode | None,
    muutos_ir: IRNode | None,
    ctx_label: str,
    source_pathologies_out: list[SourcePathology] | None = None,
    strict_profile: StrictProfile | None = None,
) -> "ReplayState | None":
    """Apply heading, intro, and structural fallback operations."""
    sec_path = _tops._as_path(sec_path)
    view = _coerce_item_apply_view(op)
    if view.op_type in ("REPLACE", "INSERT") and view.target_special == "otsikko" and muutos_ir is not None:
        amend_heading = next((c for c in muutos_ir.children if c.kind == IRNodeKind.HEADING), None)
        if amend_heading is not None:
            has_existing_heading = any(c.kind == IRNodeKind.HEADING for c in sec.children)
            if has_existing_heading:
                # Replace existing heading in place
                new_children = [amend_heading if c.kind == IRNodeKind.HEADING else c for c in sec.children]
            else:
                # Keep the canonical rendering order: section NUM, then its
                # own heading, then the substantive children.  A heading-only
                # section without NUM retains the historical front insertion.
                new_children = []
                heading_placed = False
                for child in sec.children:
                    new_children.append(child)
                    if not heading_placed and child.kind == IRNodeKind.NUM:
                        new_children.append(amend_heading)
                        heading_placed = True
                if not heading_placed:
                    new_children.insert(0, amend_heading)
            logger.debug("  %s → otsikko %s", ctx_label, view.op_type.lower())
            return state.with_ir(_tops.replace_at(state.ir, sec_path, _tops._with_children(sec, new_children)))
    if view.op_type == "REPEAL" and view.target_special == "otsikko":
        if any(c.kind == IRNodeKind.HEADING for c in sec.children):
            new_children = [c for c in sec.children if c.kind != IRNodeKind.HEADING]
            logger.debug("  %s → otsikko repeal", ctx_label)
            return state.with_ir(_tops.replace_at(state.ir, sec_path, _tops._with_children(sec, new_children)))
        # The heading-repeal target is structurally absent (no live HEADING child).
        # The repeal is a satisfied-intent no-op, but it must not vanish from the
        # legal-state account: witness the absent target as a typed source
        # pathology before returning state. (EXIT_REAUDIT_3 N1)
        logger.debug("  %s → otsikko repeal noop (no heading)", ctx_label)
        if source_pathologies_out is not None:
            source_pathologies_out.append(
                build_item_target_structure_absent_pathology(
                    source_statute=view.source_statute,
                    target_section=view.target_section,
                    target_paragraph=str(view.target_paragraph or ""),
                    target_item="",
                    live_has_paragraphs=any(
                        any(child.kind == IRNodeKind.PARAGRAPH for child in current.children)
                        for current in subsecs
                    ),
                    amend_has_paragraphs=False,
                    target_special="otsikko",
                    diagnostic_reason="otsikko_repeal_no_live_heading",
                )
            )
        return state

    if view.op_type == "REPEAL" and view.target_special == "johd":
        intro_kinds = {IRNodeKind.INTRO, IRNodeKind.CONTENT}
        if view.target_paragraph is None:
            new_children = [c for c in sec.children if c.kind not in intro_kinds]
            if len(new_children) != len(sec.children):
                logger.debug("  %s → section johd repeal", ctx_label)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, _tops._with_children(sec, new_children)))
            # The section-level intro (johd) repeal target is structurally absent
            # (no live INTRO/CONTENT child). Satisfied-intent no-op, but witness it
            # on the source-pathology ledger rather than returning state silently.
            # (EXIT_REAUDIT_3 N2)
            logger.debug("  %s → section johd repeal noop (no intro)", ctx_label)
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_item_target_structure_absent_pathology(
                        source_statute=view.source_statute,
                        target_section=view.target_section,
                        target_paragraph=str(view.target_paragraph or ""),
                        target_item="",
                        live_has_paragraphs=any(
                            any(child.kind == IRNodeKind.PARAGRAPH for child in current.children)
                            for current in subsecs
                        ),
                        amend_has_paragraphs=False,
                        target_special="johd",
                        diagnostic_reason="section_johd_repeal_no_live_intro",
                    )
                )
            return state

        target_label = str(view.target_paragraph)
        exact_live_idx = next(
            (
                idx
                for idx, sub in enumerate(subsecs)
                if sub.label and _norm_num_token(sub.label) == target_label
            ),
            None,
        )
        n = exact_live_idx if exact_live_idx is not None else _resolve_item_subsection_index(subsecs, view.target_paragraph)
        if 0 <= n < len(subsecs):
            sub = subsecs[n]
            new_sub_children = [c for c in sub.children if c.kind not in intro_kinds]
            if len(new_sub_children) != len(sub.children):
                new_sub = _tops._with_children(sub, new_sub_children)
                new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                logger.debug("  %s → subsection johd repeal", ctx_label)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
            # The resolved subsection has no live INTRO/CONTENT child, so the
            # subsection-level intro (johd) repeal is a satisfied-intent no-op.
            # Witness the absent target on the source-pathology ledger rather than
            # returning state silently. (EXIT_REAUDIT_3 N3)
            logger.debug("  %s → subsection johd repeal noop (no intro)", ctx_label)
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_item_target_structure_absent_pathology(
                        source_statute=view.source_statute,
                        target_section=view.target_section,
                        target_paragraph=str(view.target_paragraph or ""),
                        target_item="",
                        live_has_paragraphs=any(
                            child.kind == IRNodeKind.PARAGRAPH for child in sub.children
                        ),
                        amend_has_paragraphs=False,
                        target_special="johd",
                        diagnostic_reason="subsection_johd_repeal_no_live_intro",
                    )
                )
            return state

    if view.op_type == "REPLACE" and view.target_special == "johd" and muutos_ir is not None:
        target_label = str(view.target_paragraph or "")
        exact_live_idx = next(
            (
                idx
                for idx, sub in enumerate(subsecs)
                if sub.label and _norm_num_token(sub.label) == target_label
            ),
            None,
        )
        n = exact_live_idx if exact_live_idx is not None else _resolve_item_subsection_index(subsecs, view.target_paragraph or 1)
        if 0 <= n < len(subsecs):
            sub = subsecs[n]
            amend_intro = _find_amend_intro(amend_sub, muutos_ir)
            if amend_intro is not None:
                if (
                    exact_live_idx is None
                    and view.target_paragraph is not None
                    and view.target_paragraph == 1
                    and _has_intro_list_moment_shape_ir(subsecs)
                ):
                    blocked = _report_item_intro_list_rebound(
                        source_pathologies_out=source_pathologies_out,
                        view=view,
                        subsecs=subsecs,
                        amend_sub=amend_sub,
                        strict_profile=strict_profile,
                    )
                    if blocked:
                        return None
                elif exact_live_idx is None:
                    _report_item_johd_subsection_rebound(
                        source_pathologies_out=source_pathologies_out,
                        view=view,
                        subsecs=subsecs,
                        amend_sub=amend_sub,
                        target_idx=n,
                    )
                if not any(c.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT} for c in sub.children):
                    paragraph_children = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
                    if paragraph_children and amend_intro is not None:
                        if source_pathologies_out is not None:
                            source_pathologies_out.append(
                                build_destructive_shape_loss_risk_pathology(
                                    source_statute=view.source_statute,
                                    target_unit_kind=view.target_unit_kind,
                                    target_label=f"{view.target_section} § {view.target_paragraph} mom johd",
                                    recovery_kind=RecoveryKind.INTRO_PREPEND_LETTER_LIST_MOMENT,
                                    live_sibling_count=len(paragraph_children),
                                    payload_sibling_count=1,
                                )
                            )
                        if strict_profile is not None:
                            return None
                        new_sub = _tops._with_children(sub, (amend_intro, *sub.children))
                        new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                        logger.debug("  %s → johd prepend (letter-list moment)", ctx_label)
                        return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
                    if source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_item_target_structure_absent_pathology(
                                source_statute=view.source_statute,
                                target_section=view.target_section,
                                target_paragraph=str(view.target_paragraph or ""),
                                target_item=str(view.target_item or ""),
                                live_has_paragraphs=any(
                                    any(child.kind == IRNodeKind.PARAGRAPH for child in current.children)
                                    for current in subsecs
                                ),
                                amend_has_paragraphs=bool(
                                    amend_sub is not None
                                    and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                                ),
                            )
                        )
                    return None
                replaced = False
                skipping_leading_intro_block = False
                new_children = []
                for c in sub.children:
                    if c.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT} and not replaced:
                        new_children.append(
                            _intro_replacement_with_preserved_structural_tail(c, amend_intro)
                        )
                        replaced = True
                        skipping_leading_intro_block = True
                        continue
                    if c.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT} and skipping_leading_intro_block:
                        continue
                    if c.kind not in {IRNodeKind.INTRO, IRNodeKind.CONTENT}:
                        skipping_leading_intro_block = False
                    if c.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT} and not skipping_leading_intro_block:
                        new_children.append(c)
                    else:
                        new_children.append(c)
                new_sub = _tops._with_children(sub, new_children)
                new_sec = _tops.replace_nth(sec, "subsection", n, new_sub)
                logger.debug("  %s → johd replace", ctx_label)
                return state.with_ir(_tops.replace_at(state.ir, sec_path, new_sec))
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_item_target_structure_absent_pathology(
                        source_statute=view.source_statute,
                        target_section=view.target_section,
                        target_paragraph=str(view.target_paragraph or ""),
                        target_item=str(view.target_item or ""),
                        live_has_paragraphs=any(
                            any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children) for sub in subsecs
                        ),
                        amend_has_paragraphs=bool(
                            amend_sub is not None and any(child.kind == IRNodeKind.PARAGRAPH for child in amend_sub.children)
                        ),
                    )
                )
    return None
