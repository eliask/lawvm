"""Amend-payload extraction helpers for Finland apply/grafter flows.

These helpers recover item/introduction payloads from amendment subtrees and
recognize a few Finland-specific intro-list shapes. They are used both by the
runtime executor and grafter-facing compatibility surfaces, so they live
outside ``apply.py`` once the executor starts splitting structurally.
"""

import re
from itertools import pairwise

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import normalized_label_key

from lawvm.finland.helpers import _is_omission_ir, _norm_num_token
from lawvm.finland.op_provenance import RecognizerId, has_recognizer
from lawvm.finland.ops import AmendmentOp, ResolvedOp
from lawvm.finland.apply_ir_ops import _relabel_paragraph_ir

_LEADING_ITEM_MARKER_RE = compile_classifier_regex(
    r"^\s*((?:\d+\s*[a-z]?)|[a-z])\s*[\).]\s*",
    re.I,
    classifier_id="fi.apply_payload_ops.leading_item_marker",
    enable_prefilter=True,
)
_PLAIN_INTRO_ONLY_SUBSECTION_RE = compile_classifier_regex(
    r"^\d+[.)]\s+",
    classifier_id="fi.apply_payload_ops.plain_intro_only_subsection",
    enable_prefilter=True,
)
_LEADING_SPACED_ITEM_RE = compile_classifier_regex(
    r"(\d+)\s+([a-z])",
    classifier_id="fi.apply_payload_ops.leading_spaced_item",
    enable_prefilter=False,
)
_LEADING_COMPACT_ITEM_RE = compile_classifier_regex(
    r"^(\d+[a-z]?)\s*[\).]",
    re.I,
    classifier_id="fi.apply_payload_ops.leading_compact_item",
    enable_prefilter=True,
)
# Letter-item marker shape tests on owned payload text (``a) ``).
_LETTER_ITEM_MARKER_RE = compile_classifier_regex(
    r"[a-z]\s*\)",
    classifier_id="fi.apply_payload_ops.letter_item_marker",
    enable_prefilter=True,
)
_LETTER_ITEM_LABEL_RE = compile_classifier_regex(
    r"([a-z])\s*\)",
    classifier_id="fi.apply_payload_ops.letter_item_label",
    enable_prefilter=True,
)
# Leading digit-item-marker presence test on owned payload text.
_LEADING_DIGIT_MARKER_RE = compile_classifier_regex(
    r"\d+",
    classifier_id="fi.apply_payload_ops.leading_digit_marker",
    enable_prefilter=True,
)
# Leading numeric item-marker (``12a) ``) capture on owned payload text.
_LEADING_NUMERIC_ITEM_RE = compile_classifier_regex(
    r"^(\d+[a-z]?)\s*\)",
    classifier_id="fi.apply_payload_ops.leading_numeric_item",
    enable_prefilter=True,
)
# Shared-tail recovery is deliberately sparse.  A larger unlabelled block is
# treated as item-owned payload unless a dedicated parser rule proves another
# ownership; this also bounds the sibling-witness work on large legal lists.
_MAX_SHARED_TAIL_RECOVERY_FRAGMENTS = 4

def _has_consecutive_numeric_labels(labels: list[str]) -> bool:
    """Return True when labels contain at least two consecutive numeric items."""
    if len(labels) < 2:
        return False
    if not all(label.isdigit() for label in labels):
        return False
    numbers = [int(label) for label in labels]
    return all(cur == prev + 1 for prev, cur in pairwise(numbers))


def _is_plain_intro_only_subsection(sub: IRNode) -> bool:
    """Return True when a subsection is intro/content prose without item structure."""
    if any(child.kind == IRNodeKind.PARAGRAPH for child in sub.children):
        return False
    text_parts = [
        (child.text or "").strip()
        for child in sub.children
        if child.kind in {IRNodeKind.INTRO, IRNodeKind.CONTENT}
    ]
    text = " ".join(part for part in text_parts if part).strip()
    if not text:
        return False
    # lawvm-regex: owning_parser intro-only shape test on owned payload text, not source text
    return _PLAIN_INTRO_ONLY_SUBSECTION_RE.match(text) is None


def _find_amend_paragraph(
    item_norm: str,
    amend_sub: IRNode | None,
    muutos_ir: IRNode | None,
) -> IRNode | None:
    """Find a paragraph with matching label in the amendment subsection or muutos tree."""

    def _strip_leading_item_marker(text: str) -> str:
        # lawvm-regex: owning_parser leading item-marker strip on owned payload text, not source text
        match = _LEADING_ITEM_MARKER_RE.match(text)
        if match is None:
            return text
        if normalized_label_key(match.group(1)) != item_norm:
            return text
        return text[match.end():].lstrip()

    def _as_numbered_payload_paragraph(paragraph: IRNode, *, strip_marker: bool = True) -> IRNode:
        if not strip_marker:
            return IRNode(
                kind=paragraph.kind,
                label=item_norm,
                text=paragraph.text,
                attrs=dict(paragraph.attrs),
                children=tuple(paragraph.children),
            )
        children: list[IRNode] = []
        stripped = False
        for child in paragraph.children:
            if strip_marker and not stripped and child.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT) and child.text:
                children.append(
                    IRNode(
                        kind=child.kind,
                        label=child.label,
                        text=_strip_leading_item_marker(child.text),
                        attrs=dict(child.attrs),
                        children=tuple(child.children),
                    )
                )
                stripped = True
            else:
                children.append(child)
        return _relabel_paragraph_ir(
            IRNode(
                kind=paragraph.kind,
                label=item_norm,
                text=paragraph.text,
                attrs=dict(paragraph.attrs),
                children=tuple(children),
            ),
            item_norm,
        )

    def _leading_item_label(p: IRNode) -> str | None:
        for ch in p.children:
            if ch.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT) and ch.text:
                text = ch.text.lstrip()
                compact = _LEADING_SPACED_ITEM_RE.sub(r"\1\2", text)
                # lawvm-regex: owning_parser leading compact item-marker on owned payload text, not source text
                m = _LEADING_COMPACT_ITEM_RE.match(compact)
                if m:
                    return normalized_label_key(m.group(1))
        return None

    def _paragraph_with_explicit_item_label(container: IRNode) -> IRNode | None:
        for p in container.children:
            if p.kind != IRNodeKind.PARAGRAPH:
                continue
            explicit = _leading_item_label(p)
            if explicit == item_norm:
                return _as_numbered_payload_paragraph(p, strip_marker=False)
        return None

    def _numbered_subsection_as_item_paragraph(sub: IRNode) -> IRNode | None:
        num = next((child for child in sub.children if child.kind == IRNodeKind.NUM and child.text), None)
        if num is None or normalized_label_key(num.text) != item_norm:
            return None
        body_children = tuple(
            child
            for child in sub.children
            if child.kind in (IRNodeKind.INTRO, IRNodeKind.CONTENT, IRNodeKind.SUBPARAGRAPH)
        )
        if not body_children:
            return None
        return _relabel_paragraph_ir(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=item_norm,
                children=(num, *body_children),
            ),
            item_norm,
        )

    if amend_sub is not None:
        result = _paragraph_with_explicit_item_label(amend_sub)
        if result is not None:
            return result
    if muutos_ir is not None:
        for sub_child in muutos_ir.children:
            if sub_child.kind == IRNodeKind.SUBSECTION:
                result = _paragraph_with_explicit_item_label(sub_child)
                if result is not None:
                    return result

    if amend_sub is not None:
        result = _numbered_subsection_as_item_paragraph(amend_sub)
        if result is not None:
            return result
    if muutos_ir is not None:
        for sub_child in muutos_ir.children:
            if sub_child.kind == IRNodeKind.SUBSECTION:
                result = _numbered_subsection_as_item_paragraph(sub_child)
                if result is not None:
                    return result

    if amend_sub is not None:
        for p in amend_sub.children:
            if p.kind == IRNodeKind.PARAGRAPH and p.label and normalized_label_key(p.label) == item_norm:
                return p
    if muutos_ir is not None:
        for sub_child in muutos_ir.children:
            if sub_child.kind == IRNodeKind.SUBSECTION:
                for p in sub_child.children:
                    if p.kind == IRNodeKind.PARAGRAPH and p.label and normalized_label_key(p.label) == item_norm:
                        return p

    def _check_subparagraph(container: IRNode) -> IRNode | None:
        for child in container.children:
            if child.kind in (IRNodeKind.SUBSECTION, IRNodeKind.PARAGRAPH):
                for sp in child.children:
                    if sp.kind == IRNodeKind.SUBPARAGRAPH and sp.label and normalized_label_key(sp.label) == item_norm:
                        return IRNode(kind=IRNodeKind.PARAGRAPH, label=item_norm, children=sp.children, text=sp.text)
        return None

    if amend_sub is not None:
        result = _check_subparagraph(amend_sub)
        if result is not None:
            return result
    if muutos_ir is not None:
        result = _check_subparagraph(muutos_ir)
        if result is not None:
            return result

    def _check_flattened(sub: IRNode) -> IRNode | None:
        has_paragraphs = any(c.kind == IRNodeKind.PARAGRAPH for c in sub.children)
        if has_paragraphs:
            return None
        content_node = next((c for c in sub.children if c.kind == IRNodeKind.CONTENT), None)
        if content_node is None:
            return None
        content_text = (content_node.text or "").lstrip()
        content_compact = re.sub(r"(\d+)\s+([a-z])", r"\1\2", content_text)
        # lawvm-regex: owning_parser owned-label-prefix presence test on owned payload text (dynamic re.escape(item_norm)), not source text
        if re.match(re.escape(item_norm) + r"\s*\)", content_compact):
            return _as_numbered_payload_paragraph(
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=item_norm,
                    children=(content_node,),
                )
            )
        return None

    if amend_sub is not None:
        result = _check_flattened(amend_sub)
        if result is not None:
            return result
    if muutos_ir is not None:
        subs_list = [c for c in muutos_ir.children if c.kind == IRNodeKind.SUBSECTION]
        for idx, sub_child in enumerate(subs_list):
            result = _check_flattened(sub_child)
            if result is not None:
                # Collect subsequent letter-labeled subsections as subparagraphs
                # of this digit-labeled item.  Finlex sometimes encodes:
                #   subsection "10) hankkeella:" / subsection "a) ..." / subsection "b) ..."
                # Stop at the next digit-labeled subsection or end of list.
                letter_children: list[IRNode] = []
                for later in subs_list[idx + 1:]:
                    later_content = next((c for c in later.children if c.kind in (IRNodeKind.CONTENT, IRNodeKind.INTRO)), None)
                    if later_content is None:
                        break
                    later_text = (later_content.text or "").lstrip()
                    # lawvm-regex: owning_parser letter item-marker shape test on owned payload text, not source text
                    if _LETTER_ITEM_MARKER_RE.match(later_text):
                        # lawvm-regex: owning_parser letter item-label capture on owned payload text, not source text
                        lbl_m = _LETTER_ITEM_LABEL_RE.match(later_text)
                        if lbl_m:
                            letter_children.append(IRNode(
                                kind=IRNodeKind.SUBPARAGRAPH,
                                label=lbl_m.group(1),
                                children=tuple(later.children),
                                text=later_content.text,
                            ))
                    # lawvm-regex: owning_parser leading digit-marker shape test on owned payload text, not source text
                    elif _LEADING_DIGIT_MARKER_RE.match(later_text):
                        break  # next digit-labeled item
                    else:
                        break
                if letter_children:
                    result = IRNode(
                        kind=result.kind,
                        label=result.label,
                        text=result.text,
                        attrs=dict(result.attrs),
                        children=tuple(result.children) + tuple(letter_children),
                    )
                return result

    def _check_intro_keyed(sub: IRNode) -> IRNode | None:
        for p in sub.children:
            if p.kind != IRNodeKind.PARAGRAPH:
                continue
            explicit = _leading_item_label(p)
            if explicit == item_norm:
                return _as_numbered_payload_paragraph(p)
        return None

    if amend_sub is not None:
        result = _check_intro_keyed(amend_sub)
        if result is not None:
            return result
    if muutos_ir is not None:
        for sub_child in muutos_ir.children:
            if sub_child.kind == IRNodeKind.SUBSECTION:
                result = _check_intro_keyed(sub_child)
                if result is not None:
                    return result

    return None


def _find_amend_intro(
    amend_sub: IRNode | None,
    muutos_ir: IRNode | None,
) -> IRNode | None:
    """Find an intro/content element in the amendment subsection or muutos tree."""
    if amend_sub is not None:
        intro = next((c for c in amend_sub.children if c.kind == IRNodeKind.INTRO), None)
        if intro is None:
            intro = next((c for c in amend_sub.children if c.kind == IRNodeKind.CONTENT), None)
        if intro is not None:
            return intro
    if muutos_ir is not None:
        for s in muutos_ir.children:
            if s.kind == IRNodeKind.SUBSECTION:
                intro = next((c for c in s.children if c.kind == IRNodeKind.INTRO), None)
                if intro is None:
                    intro = next((c for c in s.children if c.kind == IRNodeKind.CONTENT), None)
                if intro is not None:
                    return intro
    return None


def _sanitize_shared_tail_item_replace_paragraph_ir(
    master_sub: IRNode,
    master_para: IRNode,
    amend_para: IRNode,
    *,
    para_idx: int,
) -> IRNode | None:
    """Strip a malformed embedded shared-tail block from an item replace payload.

    The omission markers alone are not ownership evidence: Finland also uses
    the same shape for an item-owned, unlabelled list (for example a list of
    institutions).  Require a structural witness for *every* embedded
    unlabelled child in a later live sibling before treating the block as
    carried tail.  This keeps the recovery conservative: an unproved block is
    retained as authored payload rather than silently discarded.
    """
    paragraph_children = [
        child for child in master_sub.children if child.kind == IRNodeKind.PARAGRAPH
    ]
    if para_idx >= len(paragraph_children):
        return None
    target_child = paragraph_children[para_idx]
    target_child_index = next(
        (
            index
            for index, child in enumerate(master_sub.children)
            if child is target_child
        ),
        None,
    )
    if target_child_index is None:
        return None
    later_siblings = master_sub.children[target_child_index + 1 :]
    if not later_siblings:
        return None
    if any(child.kind == IRNodeKind.SUBPARAGRAPH and child.label for child in amend_para.children):
        return None
    if not any(_is_omission_ir(child) for child in amend_para.children):
        return None

    embedded_tail = [
        child for child in amend_para.children if child.kind in {IRNodeKind.SUBPARAGRAPH, IRNodeKind.CONTENT, IRNodeKind.INTRO} and not child.label
    ]
    if not any(child.kind == IRNodeKind.SUBPARAGRAPH for child in embedded_tail):
        return None

    # ``INTRO`` is the item's own replacement lead (the shared-tail fixture
    # also carries one), so only the unlabelled body fragments can be claimed
    # as carried tail.
    tail_candidates = tuple(
        child
        for child in embedded_tail
        if child.kind in {IRNodeKind.SUBPARAGRAPH, IRNodeKind.CONTENT}
    )
    if len(tail_candidates) > _MAX_SHARED_TAIL_RECOVERY_FRAGMENTS:
        return None
    # Compare typed sibling fragments directly.  Recomputing a structural hash
    # for every descendant here made this recovery probe dominate broad replay
    # runs; equality preserves the same structural witness without digest work.
    later_fragments = tuple(
        fragment
        for later_sibling in later_siblings
        for child in (later_sibling, *later_sibling.children)
        for fragment in (child, *child.children)
    )
    if not all(
        _shared_tail_fragment_has_witness(child, later_fragments)
        for child in tail_candidates
    ):
        return None

    kept_children = [child for child in amend_para.children if child.kind in {IRNodeKind.NUM, IRNodeKind.INTRO, IRNodeKind.CONTENT}]
    if not kept_children:
        return None
    if kept_children == list(amend_para.children):
        return None

    return IRNode(
        kind=amend_para.kind,
        label=amend_para.label,
        text=amend_para.text,
        attrs=dict(amend_para.attrs),
        children=tuple(kept_children),
    )


def _shared_tail_fragment_has_witness(
    candidate: IRNode,
    later_fragments: tuple[IRNode, ...],
) -> bool:
    """Prove one carried-tail fragment against a later owned IR sibling."""

    def _equivalent(left: IRNode, right: IRNode) -> bool:
        if left == right:
            return True
        # Finlex's sparse-tail normalizer may lift a CONTENT child into a
        # WRAP_UP facet. Compare only these already-owned prose facets, with
        # bounded normalized text as a typed equivalence witness; this is not a
        # source-text predicate and cannot authorize an unrelated operation.
        if {left.kind, right.kind}.issubset(
            {IRNodeKind.CONTENT, IRNodeKind.INTRO, IRNodeKind.WRAP_UP}
        ):
            left_text = " ".join(irnode_to_text(left).split()).rstrip(" .;:!?")
            right_text = " ".join(irnode_to_text(right).split()).rstrip(" .;:!?")
            return (
                len(left_text) >= 80
                and len(right_text) >= 80
                and left_text == right_text
            )
        return False

    if any(_equivalent(candidate, fragment) for fragment in later_fragments):
        return True
    return bool(candidate.children) and all(
        any(_equivalent(child, fragment) for fragment in later_fragments)
        for child in candidate.children
    )


def _flattened_item_paragraph_from_subsection_ir(sub: IRNode) -> IRNode | None:
    """Promote a content-only item subsection like ``1) ...`` into a paragraph node."""
    has_paragraphs = any(c.kind == IRNodeKind.PARAGRAPH for c in sub.children)
    if has_paragraphs:
        return None
    content_node = next((c for c in sub.children if c.kind in (IRNodeKind.CONTENT, IRNodeKind.INTRO)), None)
    if content_node is None:
        return None
    content_text = (content_node.text or "").lstrip()
    content_compact = re.sub(r"(\d+)\s+([a-z])", r"\1\2", content_text)
    # lawvm-regex: owning_parser leading numeric item-marker on owned payload text, not source text
    m = _LEADING_NUMERIC_ITEM_RE.match(content_compact)
    if not m:
        return None
    item_label = normalized_label_key(m.group(1))
    return IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=item_label,
        children=tuple(content_node.children),
        text=content_node.text,
    )


def _has_single_intro_numbered_item_list_ir(sub: IRNode) -> bool:
    """Return True when a subsection is an intro plus a numeric item list."""
    intro = next((c for c in sub.children if c.kind == IRNodeKind.INTRO), None)
    paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
    if intro is None or len(paras) < 3:
        return False
    for p in paras:
        if not (p.label and normalized_label_key(p.label).isdigit()):
            return False
        text = irnode_to_text(p).lstrip()
        compact = re.sub(r"(\d+)\s+([a-z])", r"\1\2", text, flags=re.I)
        # lawvm-regex: owning_parser own-subtree (irnode_to_text(p)) owned-label-prefix shape test (dynamic re.escape), not source-plane mint
        if not re.match(r"^" + re.escape(normalized_label_key(p.label)) + r"\s*[\).]", compact):
            return False
    return True


def _collapse_intro_list_amend_subsection_ir(muutos_ir: IRNode | None) -> IRNode | None:
    """Collapse an intro-only first subsection plus item subsections into one subsection."""
    if muutos_ir is None:
        return None
    subs = [c for c in muutos_ir.children if c.kind == IRNodeKind.SUBSECTION]
    if len(subs) < 2:
        return None
    first_sub = subs[0]
    if not _is_plain_intro_only_subsection(first_sub):
        return None

    paras: list[IRNode] = []
    for sub in subs[1:]:
        direct_paras = [c for c in sub.children if c.kind == IRNodeKind.PARAGRAPH]
        if direct_paras:
            paras.extend(direct_paras)
            continue
        flat_para = _flattened_item_paragraph_from_subsection_ir(sub)
        if flat_para is None:
            return None
        paras.append(flat_para)

    para_labels = [normalized_label_key(p.label) for p in paras if p.label]
    if not _has_consecutive_numeric_labels(para_labels):
        return None

    return IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=first_sub.label,
        text=first_sub.text,
        attrs=dict(first_sub.attrs),
        children=tuple(first_sub.children) + tuple(paras),
    )


def _make_item_repeal_placeholder_ir(paragraph: IRNode, op: AmendmentOp | ResolvedOp) -> IRNode:
    """Return a paragraph-scoped repeal placeholder preserving the visible item label."""
    if isinstance(op, ResolvedOp):
        op_target_item = op.effective_target_item_label
    else:
        op_target_item = next(
            (
                segment.label
                for segment in op.target_selector.relative_path
                if segment.kind == "item"
            ),
            None,
        )
    label = paragraph.label or (op_target_item or "")
    attrs = {"lawvm_repeal_placeholder": "1"}
    if has_recognizer(op.provenance, RecognizerId.UNIQUE_ITEM_LABEL_SUBSECTION_FALLBACK):
        attrs["lawvm_restore_materialized_stale_item_slot"] = "1"
    placeholder = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=label,
        attrs=attrs,
    )
    return _relabel_paragraph_ir(placeholder, label)


def _has_intro_list_moment_shape_ir(subsecs: list[IRNode]) -> bool:
    """True when subsection 1 is intro-only and subsection 2 carries item list of moment 1."""
    if len(subsecs) < 2:
        return False
    first_sub = subsecs[0]
    second_sub = subsecs[1]
    if not _is_plain_intro_only_subsection(first_sub):
        return False
    second_labels = [_norm_num_token(c.label) for c in second_sub.children if c.kind == IRNodeKind.PARAGRAPH and c.label]
    return _has_consecutive_numeric_labels(second_labels)
