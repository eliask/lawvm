"""Finnish replay finalization and typed repeal-placeholder consolidation.

``post_process_tree`` is the ordinary replay finalization boundary.  It has no
typed authority to delete nodes, change topology, reorder children, or
normalize text, so it returns the caller's complete IR tree object unchanged
for either profile value.

``_consolidate_kumottu_range`` remains a separate typed pass that consumes
``lawvm_repeal_placeholder`` shells only.  ``_canonicalize_section_shell_order``
remains available to product materialization; finalization does not invoke it.
"""
import re

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.helpers import _norm_num_token

def _is_repeal_placeholder(node: IRNode) -> bool:
    return node.attrs.get("lawvm_repeal_placeholder") == "1"


def post_process_tree(ir: IRNode, normalize_replay_text: bool = True) -> IRNode:
    """Return the complete replay body unchanged at finalization.

    The replay owner retains the caller's profile input and advances the
    ``ReplayState`` revision when this returned body is installed.  This
    boundary has no typed authority to delete nodes, change topology, reorder
    children, or normalize text, so it preserves every IR field and child
    occurrence.  The ``normalize_replay_text`` parameter is accepted for call
    compatibility and does not alter the returned object.
    """
    _ = normalize_replay_text
    return ir


def _canonicalize_section_shell_order(ir: IRNode) -> IRNode:
    """Keep section ``num`` before section ``heading``.

    Finnish heading insertions can rebase against older source snapshots whose
    XML encoded ``heading`` before ``num``.  The legal section identity marker is
    the ``num``; a section's own heading renders after it.
    """

    rewritten_children = tuple(_canonicalize_section_shell_order(child) for child in ir.children)
    changed = rewritten_children != ir.children
    if ir.kind is not IRNodeKind.SECTION:
        if not changed:
            return ir
        return IRNode(kind=ir.kind, label=ir.label, text=ir.text, attrs=ir.attrs, children=rewritten_children)

    first_heading_index = next(
        (idx for idx, child in enumerate(rewritten_children) if child.kind is IRNodeKind.HEADING),
        None,
    )
    first_num_index = next(
        (idx for idx, child in enumerate(rewritten_children) if child.kind is IRNodeKind.NUM),
        None,
    )
    if first_heading_index is None or first_num_index is None or first_num_index < first_heading_index:
        if not changed:
            return ir
        return IRNode(kind=ir.kind, label=ir.label, text=ir.text, attrs=ir.attrs, children=rewritten_children)

    children = list(rewritten_children)
    num = children.pop(first_num_index)
    children.insert(first_heading_index, num)
    return IRNode(kind=ir.kind, label=ir.label, text=ir.text, attrs=ir.attrs, children=tuple(children))


def _consolidate_kumottu_range(ir: IRNode) -> IRNode:
    """Merge contiguous typed repeal-placeholder shells into one range shell.

    Apply emits empty tombstone shells with ``lawvm_repeal_placeholder=1``.
    This pass only consumes that typed signal.  It does not scan or write
    editorial ``on kumottu`` sentences; those remain an oracle comparison
    concern.
    """

    def _display_section_label(label: str) -> str:
        return re.sub(r'^(\d+)([a-z])$', r'\1 \2', label, flags=re.I)

    def _parse_section_label(label: str) -> tuple[int, str] | None:
        m = re.fullmatch(r'(\d+)([a-z]?)', _norm_num_token(label), re.I)
        if not m:
            return None
        return int(m.group(1)), m.group(2).lower()

    def _contiguous_section_labels(prev_label: str, next_label: str) -> bool:
        prev = _parse_section_label(prev_label)
        nxt = _parse_section_label(next_label)
        if prev is None or nxt is None:
            return False
        prev_num, prev_suffix = prev
        next_num, next_suffix = nxt
        if next_num == prev_num + 1 and next_suffix == '':
            return prev_suffix == 'a'
        return False

    def _contiguous_subsection_labels(prev_label: str, next_label: str) -> bool:
        prev = _parse_section_label(prev_label)
        nxt = _parse_section_label(next_label)
        if prev is None or nxt is None:
            return False
        prev_num, prev_suffix = prev
        next_num, next_suffix = nxt
        return next_num == prev_num + 1 and next_suffix == prev_suffix == ""

    def _same_source_suffix_shadow(base_label: str, candidate: IRNode) -> bool:
        if (
            candidate.kind != IRNodeKind.SECTION
            or not candidate.label
            or not _is_repeal_placeholder(candidate)
        ):
            return False
        base = _parse_section_label(base_label)
        cand = _parse_section_label(candidate.label)
        if base is None or cand is None:
            return False
        base_num, base_suffix = base
        cand_num, cand_suffix = cand
        return not base_suffix and cand_num == base_num and bool(cand_suffix)

    def _section_placeholder_shell(first_label: str, last_label: str) -> IRNode:
        display_range = (
            f"{_display_section_label(first_label)}\u2013"
            f"{_display_section_label(last_label)}"
        )
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=f"{first_label}\u2013{last_label}",
            attrs={"lawvm_repeal_placeholder": "1"},
            children=(IRNode(kind=IRNodeKind.NUM, text=f"{display_range} §"),),
        )

    def _subsection_placeholder_shell(first_label: str, last_label: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=f"{first_label}\u2013{last_label}",
            attrs={"lawvm_repeal_placeholder": "1"},
        )

    def _merge_repealed_sections(children: list[IRNode]) -> list[IRNode]:
        merged: list[IRNode] = []
        run: list[tuple[str, IRNode]] = []

        def _flush_run() -> None:
            nonlocal run
            if len(run) <= 1:
                merged.extend(node for _, node in run)
                run = []
                return
            merged.append(_section_placeholder_shell(run[0][0], run[-1][0]))
            run = []

        i = 0
        while i < len(children):
            child = children[i]
            if (
                child.kind != IRNodeKind.SECTION
                or not child.label
                or not _is_repeal_placeholder(child)
            ):
                _flush_run()
                merged.append(child)
                i += 1
                continue
            j = i + 1
            while j < len(children) and _same_source_suffix_shadow(
                child.label, children[j]
            ):
                j += 1
            if j > i + 1:
                _flush_run()
                merged.append(child)
                i = j
                continue
            if run:
                prev_label, _ = run[-1]
                if _contiguous_section_labels(prev_label, child.label):
                    run.append((child.label, child))
                    i += 1
                    continue
                _flush_run()
            run.append((child.label, child))
            i += 1
        _flush_run()
        return merged

    def _rewrite(node: IRNode) -> IRNode:
        rewritten_children = [_rewrite(child) for child in node.children]
        node = IRNode(
            kind=node.kind,
            label=node.label,
            text=node.text,
            attrs=node.attrs,
            children=tuple(rewritten_children),
        )
        if node.kind in (IRNodeKind.BODY, IRNodeKind.CHAPTER):
            merged_children = _merge_repealed_sections(list(node.children))
            if merged_children != list(node.children):
                return IRNode(
                    kind=node.kind,
                    label=node.label,
                    text=node.text,
                    attrs=node.attrs,
                    children=tuple(merged_children),
                )
            return node
        if node.kind != IRNodeKind.SECTION:
            return node

        subs = [c for c in node.children if c.kind == IRNodeKind.SUBSECTION]
        non_subs = [c for c in node.children if c.kind != IRNodeKind.SUBSECTION]
        if len(subs) < 2:
            return node

        merged_subs: list[IRNode] = []
        run: list[tuple[str, IRNode]] = []

        def _flush_run() -> None:
            if len(run) <= 1:
                merged_subs.extend(sub_node for _, sub_node in run)
                return
            merged_subs.append(
                _subsection_placeholder_shell(run[0][0], run[-1][0])
            )

        for sub in subs:
            if _is_repeal_placeholder(sub) and sub.label:
                if run and _contiguous_subsection_labels(run[-1][0], sub.label):
                    run.append((sub.label, sub))
                    continue
                _flush_run()
                run = [(sub.label, sub)]
                continue
            _flush_run()
            run = []
            merged_subs.append(sub)

        _flush_run()
        return IRNode(
            kind=node.kind,
            label=node.label,
            text=node.text,
            attrs=node.attrs,
            children=tuple(non_subs + merged_subs),
        )

    return _rewrite(ir)
