"""Step 7 of the Finnish amendment pipeline: post-process IR tree.

Extracted from grafter.py as a pure module with no grafter import cycle.
The only dependencies are tree_ops and IRNode — no lxml, no corpus access.
"""
from __future__ import annotations

import re
from typing import Optional

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core import tree_ops as _tops
from lawvm.finland.helpers import _norm_num_token


def _is_repeal_placeholder(node: IRNode) -> bool:
    return node.attrs.get("lawvm_repeal_placeholder") == "1"


def _is_omission_ir(node: IRNode) -> bool:
    """Return True for omission-marker nodes.

    Handles three encodings:
    - ``kind='omission'`` (standard AKN element)
    - ``hcontainer`` with ``name='omission'`` (named container form)
    - ``p`` with ``class='omission'`` (alternate form in older Finnish amendment XMLs)
    """
    if node.kind == IRNodeKind.OMISSION:
        return True
    if node.kind == IRNodeKind.HCONTAINER and node.attrs.get("name") == "omission":
        return True
    if node.kind == IRNodeKind.P and node.attrs.get("class") == "omission":
        return True
    return False


def post_process_tree(ir: IRNode, normalize_replay_text: bool = True) -> IRNode:
    """Step 7: strip boilerplate, normalize labels, hoist.

    Post-process on IRNode — no lxml mutations, no rebuild needed.

    Operations applied in order:
    1. Strip omission marker nodes (``kind='omission'`` or hcontainer name='omission').
    2. Strip conclusions hcontainers.
    3. Hoist trailing sections into the preceding chapter (skip voimaantulo).
    4. Hoist trailing chapters into the preceding part.
    5. Optionally normalize whitespace in text nodes.

    The function is idempotent: ``post_process_tree(post_process_tree(t)) == post_process_tree(t)``.
    """
    # Strip omission and conclusions nodes
    ir = _tops.strip_nodes(ir, _is_omission_ir)
    ir = _tops.strip_nodes(
        ir,
        lambda n: n.kind == IRNodeKind.HCONTAINER and n.attrs.get("name") == "conclusions",
    )
    # Hoist trailing sections/chapters.
    # skip_heading_prefixes=['voimaantulo'] prevents Finnish entry-into-force
    # sections (heading starts with "voimaantulo") from being hoisted into a
    # preceding chapter — they are statute-level, not chapter-level content.
    ir = _tops.hoist_trailing_into_container(
        ir,
        "chapter",
        "section",
        skip_heading_prefixes=["voimaantulo"],
    )
    ir = _tops.hoist_trailing_into_container(ir, "part", "chapter")
    ir = _canonicalize_section_shell_order(ir)
    # Normalize text
    if normalize_replay_text:
        ir = _tops.normalize_text(ir)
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

    def _parse_section_label(label: str) -> Optional[tuple[int, str]]:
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
