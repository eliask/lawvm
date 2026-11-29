"""Op constraint predicates — filter AmendmentOps before application.

Each constraint is ``(op, all_ops, ctx) → (keep: bool, reason: str)``.
Returning ``(False, reason)`` drops the op.  The ``_FilterCtx`` dataclass
bundles all ambient data constraints may inspect.

Also contains ``_find_muutos_node``, a shared lxml helper used both here
(by ``_c_false_positive_reference``) and in grafter's ``_find_muutos_ir``.

No XMLStatute dependency — depends only on lxml (read-only), IRNode, and
AmendmentOp.
"""

import copy
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING
from collections.abc import Generator

import lxml.etree as etree

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.target_selector import TargetSelector
from lawvm.finland.ops import AmendmentOp, FailedOp, OpType, _op_target_subsection_label
from lawvm.finland.payload_normalize import SubsectionSlotAssignmentResult, SubsectionSlotMap
from lawvm.finland.helpers import _is_omission_ir, _norm_num_token
from lawvm.finland.replay_notices import replay_print
from lawvm.finland.structural_source import finlex_part_label_from_cross_heading
from lawvm.finland.swedish_source_reference import SwedishSourceReference
from lawvm.core.regex_safety import compile_classifier_regex

DEBUG = False  # set to True for per-constraint debug output

if TYPE_CHECKING:
    from lawvm.finland.source_model import AmendmentSourceModel

_NON_WORD_DIGIT_RE = compile_classifier_regex(
    r"[^\d\w]",
    classifier_id="finland.constraints.NON_WORD_DIGIT_RE",
    enable_prefilter=False,
)
_LETTER_SUFFIX_TARGET_RE = compile_classifier_regex(
    r"^(\d+)[a-z]$",
    classifier_id="finland.constraints.LETTER_SUFFIX_TARGET_RE",
    enable_prefilter=True,
)
_ITEM_LABEL_DECORATION_RE = compile_classifier_regex(
    r"[)\s.]",
    classifier_id="finland.constraints.ITEM_LABEL_DECORATION_RE",
    enable_prefilter=False,
)

@dataclass(frozen=True, slots=True)
class _ConstraintTargetView:
    """Typed target facts owned by the stored selector for constraint checks.

    Constraint predicates used to read the lossy ``target_cols`` compatibility
    projection.  Keeping this small, cached view local to the filter phase
    makes the selector the semantic owner without changing the predicate
    surface or its receipt reasons.
    """

    target_unit_kind: TargetUnitKind
    target_section: str
    target_chapter: str | None
    target_part: str | None
    target_paragraph: int | None
    target_item: str | None
    target_subitem: str | None
    target_special: str | None


@lru_cache(maxsize=4096)
def _constraint_target_view(selector: TargetSelector) -> _ConstraintTargetView:
    """Project one typed selector into the fields constraint predicates need."""
    target_chapter: str | None = None
    target_part: str | None = None
    for segment in selector.scope.path:
        if segment.kind == "chapter":
            target_chapter = segment.label
        elif segment.kind == "part":
            target_part = segment.label

    target_section = ""
    target_unit_kind: str | None = None
    target_paragraph: int | None = None
    target_item: str | None = None
    target_subitem: str | None = None
    for segment in selector.relative_path:
        if segment.kind in {"section", "chapter", "part"}:
            target_unit_kind = segment.kind
            target_section = segment.label
        elif segment.kind == "subsection":
            target_paragraph = int(segment.label)
        elif segment.kind == "item":
            target_item = segment.label
        elif segment.kind == "subitem":
            target_subitem = segment.label

    if target_unit_kind not in {"section", "chapter", "part"}:
        raise ValueError(
            "constraint target selector has no supported unit focus: "
            f"{selector.relative_path!r}"
        )
    return _ConstraintTargetView(
        target_unit_kind=target_unit_kind,
        target_section=target_section,
        target_chapter=target_chapter,
        target_part=target_part,
        target_paragraph=target_paragraph,
        target_item=target_item,
        target_subitem=target_subitem,
        target_special=selector.special_raw,
    )


# ---------------------------------------------------------------------------
# Per-label clause-pattern factory — §2.4/§2.7 cache
#
# Per-call ``re.search(rf"(?<!\d){label_pat}\s*§", text, flags=re.I)`` inside
# the constraint loops (``_johtolause_mentions_section`` /
# ``_c_internal_list_update_not_whole_section_replace``) re-compiles the same
# escaped label_pat string once per (op × constraint-predicate) evaluation.
# The set of distinct section labels (digits + optional letter suffix) is
# bounded and repeats heavily across many constraint predicates evaluated
# against a single johto in one compilation, so a bounded LRU cache is sound.
# Mirrors ``us_federal/_word_boundary_pattern``.
# ---------------------------------------------------------------------------


@lru_cache(maxsize=512)
def _label_clause_pattern(label_pat: str, suffix: str, flags: int) -> "re.Pattern[str]":
    r"""Compile and cache a ``(?<!\d){label_pat}{suffix}`` label-clause prefilter.

    ``label_pat`` is the caller-constructed escaped pattern fragment for the
    section label (digits, optional ``\s*`` + letter suffix, or a plain
    re.escape of the label).  ``suffix`` is a fixed alternation fragment tied
    to the clause shape: ``\s*§`` (section-sign membership), ``\s*(?:[,;
    —–\-]|\bja\b|\bsekä\b)`` (list-continuation membership), or
    ``\s*§\s*:ssä\s+olevaa\b`` (``§:ssä olevaa … luetteloa`` clause guard).
    """
    return re.compile(rf"(?<!\d){label_pat}{suffix}", flags=flags)

_CONSTRAINT_REASON_CODES: dict[str, str] = {
    "_c_payload_language_scope": "ELAB.REJECTED_PAYLOAD_LANGUAGE_SCOPE",
    "_c_language_variant": "ELAB.REJECTED_LANGUAGE_VARIANT_ONLY",
    "_c_false_positive_reference": "ELAB.REJECTED_FALSE_POSITIVE_REFERENCE",
    "_c_no_source_payload": "ELAB.REJECTED_NO_SOURCE_PAYLOAD",
    "_c_no_heading_payload": "ELAB.REJECTED_NO_HEADING_PAYLOAD",
    "_c_whole_section_subsumes_children": "ELAB.REJECTED_WHOLE_SECTION_SUBSUMES_CHILDREN",
    "_c_replace_when_insert_same_paragraph": "ELAB.REJECTED_REPLACE_SHADOWED_BY_INSERT",
    "_c_language_variant_replace_shadowed_by_sparse_insert": "ELAB.REJECTED_LANGUAGE_VARIANT_REPLACE_SHADOWED_BY_SPARSE_INSERT",
    "_c_language_variant_plain_replace_shadowed_by_sparse_item_payload": "ELAB.REJECTED_LANGUAGE_VARIANT_PLAIN_REPLACE_SHADOWED_BY_SPARSE_ITEM_PAYLOAD",
    "_c_fragmentary_parent_insert_shadowed_by_item_insert_payload": "ELAB.REJECTED_FRAGMENTARY_PARENT_INSERT_SHADOWED_BY_ITEM_INSERT",
    "_c_child_item_insert_covered_by_parent_snapshot": "ELAB.REJECTED_CHILD_ITEM_INSERT_COVERED_BY_PARENT_SNAPSHOT",
    "_c_internal_list_update_not_whole_section_replace": "ELAB.REJECTED_INTERNAL_LIST_UPDATE",
    "_c_phantom_subsection": "ELAB.REJECTED_PHANTOM_SUBSECTION",
}


@dataclass(slots=True)
class _MuutosNodeLookupCache:
    """Temporary per-normalization XML lookup cache.

    lxml elements are not weak-referenceable, so this cache must stay scoped to
    one frontend normalization phase and must not be global/root-retaining.
    """

    node_queries: dict[
        tuple[int, str, str, str | None, str | None],
        etree._Element | None,
    ]
    all_part_nodes: dict[int, list[etree._Element]]


_MUUTOS_NODE_LOOKUP_CACHE: ContextVar[_MuutosNodeLookupCache | None] = ContextVar(
    "lawvm_fi_muutos_node_lookup_cache",
    default=None,
)


@contextmanager
def muutos_node_lookup_cache_scope() -> Generator[None]:
    """Enable a temporary XML lookup cache for one frontend normalization run."""
    token = _MUUTOS_NODE_LOOKUP_CACHE.set(
        _MuutosNodeLookupCache(node_queries={}, all_part_nodes={})
    )
    try:
        yield
    finally:
        _MUUTOS_NODE_LOOKUP_CACHE.reset(token)


# ---------------------------------------------------------------------------
# Shared lxml helper (also re-exported into grafter for _find_muutos_ir)
# ---------------------------------------------------------------------------


def _find_muutos_node(
    muutos_tree: "etree._Element",
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None = None,
    target_part: str | None = None,
):
    cache = _MUUTOS_NODE_LOOKUP_CACHE.get()
    if cache is None:
        return _find_muutos_node_uncached(
            muutos_tree,
            target_unit_kind,
            target_norm,
            target_chapter,
            target_part,
        )
    cache_key = (
        id(muutos_tree),
        str(target_unit_kind or ""),
        target_norm,
        target_chapter,
        target_part,
    )
    if cache_key in cache.node_queries:
        return cache.node_queries[cache_key]
    result = _find_muutos_node_uncached(
        muutos_tree,
        target_unit_kind,
        target_norm,
        target_chapter,
        target_part,
    )
    cache.node_queries[cache_key] = result
    return result


def _find_muutos_node_uncached(
    muutos_tree: "etree._Element",
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None = None,
    target_part: str | None = None,
):
    """Return the lxml element in *muutos_tree* matching the target address.

    Used by both ``_find_muutos_ir`` (grafter) and ``_c_false_positive_reference``
    (constraints) to locate amendment section nodes.
    """
    target_unit_kind_text = str(target_unit_kind or "")
    _TAG = {"section": "section", "chapter": "chapter", "part": "part"}
    _SUFFIX = {"section": "", "chapter": "luku", "part": "osa"}
    wanted_tag = _TAG[target_unit_kind_text]
    suffix = _SUFFIX[target_unit_kind_text]

    def _num_norm(el):
        n = el.find("{*}num")
        return _NON_WORD_DIGIT_RE.sub("", n.text).lower() if n is not None and n.text else ""

    def _localname(el: "etree._Element") -> str:
        tag = el.tag
        return str(tag).rsplit("}", 1)[-1] if isinstance(tag, str) else ""

    def _child_num_text(el: "etree._Element") -> str:
        num_el = el.find("{*}num")
        return (num_el.text or "").strip() if num_el is not None and num_el.text else ""

    def _child_heading(el: "etree._Element") -> etree._Element | None:
        heading = el.find("{*}heading")
        return heading if heading is not None else el.find("heading")

    def _direct_text(el: "etree._Element") -> str:
        return " ".join("".join(str(_t) for _t in el.itertext()).split())

    def _qualified_tag(el: "etree._Element", local: str) -> str:
        tag = el.tag
        if isinstance(tag, str) and tag.startswith("{") and "}" in tag:
            ns = tag[1:].split("}", 1)[0]
            return f"{{{ns}}}{local}"
        return local

    def _normalize_chapter_label(raw: str) -> str:
        return _norm_num_token(raw).removesuffix("luku")

    def _normalize_part_label(raw: str) -> str:
        return _norm_num_token(raw).removesuffix("osasto").removesuffix("osa")

    def _is_pseudo_chapter_marker_section(el: "etree._Element") -> bool:
        if _localname(el) != "section":
            return False
        raw_num = _child_num_text(el)
        return bool(raw_num) and _norm_num_token(raw_num).endswith("luku")

    def _chapter_has_pseudo_markers(chapter_el: "etree._Element") -> bool:
        return any(_is_pseudo_chapter_marker_section(child) for child in chapter_el)

    def _logical_chapter_segments(chapter_el: "etree._Element") -> list[tuple[str, str, etree._Element | None, list["etree._Element"]]]:
        raw_num = _child_num_text(chapter_el)
        current_label = _normalize_chapter_label(raw_num)
        current_num_text = raw_num
        current_heading = _child_heading(chapter_el)
        current_children: list[etree._Element] = []
        segments: list[tuple[str, str, etree._Element | None, list[etree._Element]]] = []

        for child in chapter_el:
            if _localname(child) in {"num", "heading"}:
                continue
            if _is_pseudo_chapter_marker_section(child):
                segments.append((current_label, current_num_text, current_heading, current_children))
                current_num_text = _child_num_text(child)
                current_label = _normalize_chapter_label(current_num_text)
                current_heading = _child_heading(child)
                current_children = []
                continue
            current_children.append(child)

        segments.append((current_label, current_num_text, current_heading, current_children))
        return [segment for segment in segments if segment[0]]

    def _synthesized_chapter(
        template_chapter: "etree._Element",
        *,
        num_text: str,
        heading_el: etree._Element | None,
        children: list["etree._Element"],
    ) -> "etree._Element":
        chapter = copy.deepcopy(template_chapter)
        for child in list(chapter):
            chapter.remove(child)
        num_source = template_chapter.find("{*}num")
        if num_source is not None:
            copied_num = copy.deepcopy(num_source)
            copied_num.text = num_text
            chapter.append(copied_num)
        if heading_el is not None:
            chapter.append(copy.deepcopy(heading_el))
        for child in children:
            chapter.append(copy.deepcopy(child))
        return chapter

    def _synthesized_part(
        template_parent: "etree._Element",
        *,
        num_text: str,
        heading_text: str,
        children: list["etree._Element"],
    ) -> "etree._Element":
        part = template_parent.makeelement(_qualified_tag(template_parent, "part"))
        num_el = template_parent.makeelement(_qualified_tag(template_parent, "num"))
        num_el.text = num_text
        part.append(num_el)
        if heading_text:
            heading_el = template_parent.makeelement(_qualified_tag(template_parent, "heading"))
            heading_el.text = heading_text
            part.append(heading_el)
        for child in children:
            part.append(copy.deepcopy(child))
        return part

    def _logical_part_nodes(root: "etree._Element") -> list["etree._Element"]:
        logical_parts: list[etree._Element] = []
        for parent in root.iter():
            current_label = ""
            current_num_text = ""
            current_heading = ""
            current_children: list[etree._Element] = []

            for child in parent:
                part_label = finlex_part_label_from_cross_heading(child)
                if part_label:
                    if current_label and current_children:
                        logical_parts.append(
                            _synthesized_part(
                                parent,
                                num_text=current_num_text,
                                heading_text=current_heading,
                                children=current_children,
                            )
                        )
                    current_label = part_label
                    current_num_text = _direct_text(child)
                    current_heading = ""
                    current_children = []
                    continue

                if not current_label:
                    continue

                if _localname(child) == "crossHeading" and not current_children:
                    current_heading = _direct_text(child)
                    continue

                current_children.append(child)

            if current_label and current_children:
                logical_parts.append(
                    _synthesized_part(
                        parent,
                        num_text=current_num_text,
                        heading_text=current_heading,
                        children=current_children,
                    )
                )

        return logical_parts

    def _all_part_nodes(root: "etree._Element") -> list["etree._Element"]:
        cache = _MUUTOS_NODE_LOOKUP_CACHE.get()
        if cache is None:
            return list(root.findall(".//{*}part")) + _logical_part_nodes(root)
        root_id = id(root)
        cached = cache.all_part_nodes.get(root_id)
        if cached is not None:
            return cached
        nodes = list(root.findall(".//{*}part")) + _logical_part_nodes(root)
        cache.all_part_nodes[root_id] = nodes
        return nodes

    def _logical_chapter_node(chapter_el: "etree._Element", wanted_label: str) -> etree._Element | None:
        segments = _logical_chapter_segments(chapter_el)
        for label, num_text, heading_el, children in segments:
            if label != wanted_label:
                continue
            if not _chapter_has_pseudo_markers(chapter_el) and label == _normalize_chapter_label(_child_num_text(chapter_el)):
                return chapter_el
            return _synthesized_chapter(
                chapter_el,
                num_text=num_text,
                heading_el=heading_el,
                children=children,
            )
        return None

    def _find_section_in_logical_chapter(
        chapter_el: "etree._Element",
        wanted_chapter: str,
        wanted_section: str,
    ) -> tuple[bool, etree._Element | None]:
        logical = _logical_chapter_node(chapter_el, wanted_chapter)
        if logical is None:
            return False, None
        for sec in logical.findall("./{*}section"):
            if _num_norm(sec) == wanted_section:
                return True, sec
        return True, None

    # Part+chapter-scoped section search
    if target_unit_kind_text == "section" and target_part and target_chapter:
        found_part_chapter = False
        target_part_norm = _normalize_part_label(target_part)
        for part in _all_part_nodes(muutos_tree):
            part_num_el = part.find("{*}num")
            if _normalize_part_label(part_num_el.text if part_num_el is not None else "") != target_part_norm:
                continue
            for ch in part.findall("./{*}chapter"):
                found_part_chapter, sec = _find_section_in_logical_chapter(ch, target_chapter, target_norm)
                if found_part_chapter:
                    if sec is not None:
                        return sec
                    break
        return None

    # Chapter-scoped section search
    if target_unit_kind_text == "section" and target_chapter:
        found_target_chapter = False
        for ch in muutos_tree.findall(".//{*}chapter"):
            found_target_chapter, sec = _find_section_in_logical_chapter(ch, target_chapter, target_norm)
            if found_target_chapter:
                if sec is not None:
                    return sec
                break
        # If the source payload explicitly has the requested chapter but does
        # not contain the requested section under it, do not fall back to an
        # unrelated same-numbered section elsewhere in the amendment body.
        if found_target_chapter:
            return None

    if target_unit_kind_text == "chapter" and target_part:
        target_part_norm = _normalize_part_label(target_part)
        for part in _all_part_nodes(muutos_tree):
            part_num_el = part.find("{*}num")
            if _normalize_part_label(part_num_el.text if part_num_el is not None else "") != target_part_norm:
                continue
            for chapter in part.findall("./{*}chapter"):
                logical = _logical_chapter_node(chapter, target_norm)
                if logical is not None:
                    return logical
        return None

    if target_unit_kind_text == "part":
        target_part_norm = _normalize_part_label(target_norm)
        for part in _all_part_nodes(muutos_tree):
            part_num_el = part.find("{*}num")
            if _normalize_part_label(part_num_el.text if part_num_el is not None else "") == target_part_norm:
                return part

    if target_unit_kind_text == "chapter":
        for chapter in muutos_tree.findall(".//{*}chapter"):
            logical = _logical_chapter_node(chapter, target_norm)
            if logical is not None:
                return logical

    nodes = muutos_tree.findall(f".//{{*}}{wanted_tag}")
    # Exact match (with kind suffix)
    for node in nodes:
        if _num_norm(node) == f"{target_norm}{suffix}":
            return node
    # Letter-suffix fallback: 5a → try base 5
    if target_unit_kind_text == "section":
        # lawvm-regex: prefilter letter-suffix split of an already-normalized target label (5a -> base 5 fallback); pure label-token shape, mints no legal state
        m = _LETTER_SUFFIX_TARGET_RE.match(target_norm)
        if m:
            for node in nodes:
                if _num_norm(node) == m.group(1):
                    return node
    # Only sections get the single-node fallback, and only when the lone node is
    # unlabeled. If the source payload explicitly says `9 a §`, it is too dangerous
    # to silently reuse it for an unrelated target such as `4 §`: mixed
    # language-variant amendments can otherwise bind the wrong payload and replay
    # foreign text into the target section.
    if target_unit_kind_text == "section" and len(nodes) == 1:
        sole_norm = _num_norm(nodes[0])
        return nodes[0] if not sole_norm else None
    return None


# ---------------------------------------------------------------------------
# Johtolause predicates (needed by _FilterCtx lazy properties)
# ---------------------------------------------------------------------------


def _is_language_variant_only_johtolause(johto: str) -> bool:
    """Return True if the johtolause only amends a Swedish-language variant."""
    text = (johto or "").lower()
    return "ruotsinkielinen sanamuoto" in text or "svenskspråkiga lydelse" in text


def _johtolause_mentions_section(johto: str, section_label: str) -> bool:
    """Return True if *johto* explicitly mentions *section_label* (§ reference)."""
    # johto is already Zs-normalized by _normalize_fi_parse_text upstream.
    text = johto or ""
    m = re.fullmatch(r"(\d+)([a-z]?)", section_label, flags=re.I)
    if m:
        label_pat = rf"{re.escape(m.group(1))}\s*{re.escape(m.group(2))}" if m.group(2) else re.escape(m.group(1))
    else:
        label_pat = re.escape(section_label)
    # lawvm-regex: prefilter §-label membership predicate over owned (Zs-normalized) johto with dynamic re.escape'd label (cannot be hoisted); answers yes/no, mints no legal state
    if _label_clause_pattern(label_pat, r"\s*§", re.I).search(text) is not None:
        return True
    # lawvm-regex: prefilter §-label list-continuation membership predicate over owned johto with dynamic re.escape'd label; answers yes/no, mints no legal state
    m2 = _label_clause_pattern(
        label_pat, r"\s*(?:[,;—–\-]|\bja\b|\bsekä\b)", re.I
    ).search(text)
    if m2 and "§" in text[m2.start() :]:
        return True
    return False


# ---------------------------------------------------------------------------
# Filter context
# ---------------------------------------------------------------------------


@dataclass
class _FilterCtx:
    """Ambient data shared by all constraint predicates for a single group."""

    muutos_ir: IRNode | None
    johto: str
    muutos_tree: "etree._Element | None" = None
    slot_assignment: SubsectionSlotAssignmentResult | None = None
    subsec_map: SubsectionSlotMap | None = None
    source_model: "AmendmentSourceModel | None" = None
    _has_heading: bool | None = None
    _is_lang_variant: bool | None = None

    def __post_init__(self) -> None:
        if self.subsec_map is None and self.slot_assignment is not None:
            self.subsec_map = self.slot_assignment.subsec_map

    def mapped_subsection_for(self, op: AmendmentOp) -> IRNode | None:
        if self.slot_assignment is not None:
            return self.slot_assignment.resolve_for_op(op)
        return None

    def has_mapped_subsection(self, op: AmendmentOp) -> bool:
        return self.mapped_subsection_for(op) is not None

    @property
    def has_subsection_mapping(self) -> bool:
        return self.slot_assignment is not None

    def has_source_node(
        self,
        target_unit_kind: TargetUnitKind,
        target_norm: str,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> bool:
        """Return whether the source body has this target.

        ``source_model`` is the compile-time path.  ``muutos_tree`` is retained
        only as a legacy diagnostic/test fallback while XML callers migrate.
        """
        if self.source_model is not None:
            return self.source_model.has_source_node(
                target_unit_kind,
                target_norm,
                target_chapter,
                target_part,
            )
        if self.muutos_tree is None:
            return False
        return (
            _find_muutos_node(
                self.muutos_tree,
                target_unit_kind,
                target_norm,
                target_chapter,
                target_part,
            )
            is not None
        )

    @property
    def has_amendment_section(self) -> bool:
        return self.muutos_ir is not None

    @property
    def has_heading(self) -> bool:
        if self._has_heading is None:
            self._has_heading = self.muutos_ir is not None and any(c.kind == IRNodeKind.HEADING for c in self.muutos_ir.children)
        return self._has_heading

    def has_source_heading_for(self, op: AmendmentOp) -> bool:
        """Return whether the original source payload for *op* carries a heading.

        Sparse subsection projection may remove a section heading from
        ``muutos_ir`` before heading-facet ops are filtered.  For that case, use
        the source model's typed payload lookup for the same target rather than
        treating the prepared sparse payload as proof that no heading exists.
        """
        if self.source_model is None or not _constraint_target_view(op.target_selector).target_section:
            return False
        lookup = self.source_model.lookup_payload_ir(
            _constraint_target_view(op.target_selector).target_unit_kind,
            _norm_num_token(_constraint_target_view(op.target_selector).target_section),
            target_chapter=_constraint_target_view(op.target_selector).target_chapter,
            target_part=_constraint_target_view(op.target_selector).target_part,
        )
        payload = lookup.payload_ir
        return payload is not None and any(
            child.kind == IRNodeKind.HEADING for child in payload.children
        )

    def has_preceding_cross_heading_payload_for(self, op: AmendmentOp) -> bool:
        """Return the source-model proof for an explicit preceding heading.

        This is intentionally narrower than ``has_source_node``: a missing
        section body cannot authorize a normal replace/insert. Only the
        canonical ``otsikko_edella`` operation may consume the independently
        proved cross-heading carrier.
        """

        if (
            self.source_model is None
            or _constraint_target_view(op.target_selector).target_unit_kind != "section"
            or _constraint_target_view(op.target_selector).target_special not in {"otsikko", "otsikko_edella"}
            or not _constraint_target_view(op.target_selector).target_section
        ):
            return False
        return self.source_model.has_preceding_cross_heading_payload(
            _norm_num_token(_constraint_target_view(op.target_selector).target_section),
            target_chapter=_constraint_target_view(op.target_selector).target_chapter,
            target_part=_constraint_target_view(op.target_selector).target_part,
        )

    def source_payload_has_sparse_omission_single_subsection_for(
        self,
        op: AmendmentOp,
    ) -> bool:
        """Return whether the source body shows ``omission + one subsection``.

        This is source-model evidence, not a prepared-payload surface predicate:
        downstream payload preparation may remove the omission marker before op
        constraints run.
        """
        if self.source_model is None or not _constraint_target_view(op.target_selector).target_section:
            return False
        lookup = self.source_model.lookup_payload_ir(
            _constraint_target_view(op.target_selector).target_unit_kind,
            _norm_num_token(_constraint_target_view(op.target_selector).target_section),
            target_chapter=_constraint_target_view(op.target_selector).target_chapter,
            target_part=_constraint_target_view(op.target_selector).target_part,
        )
        payload = lookup.payload_ir
        if payload is None:
            return False
        return (
            sum(1 for child in payload.children if child.kind == IRNodeKind.SUBSECTION) == 1
            and any(_is_omission_ir(child) for child in payload.children)
        )

    def has_explicit_non_fi_payload(self) -> bool:
        """Return whether this group has a typed non-Finnish payload body.

        The FI→SV expression lane keeps Finnish johtolause operations as the
        structural authority while binding the operation to an explicitly
        witnessed parallel-language body.  This is source-model evidence only;
        it must never be inferred from a lane name or raw prose.
        """
        if self.source_model is None:
            return False
        payload_tree = self.source_model.payload_tree
        payload_language = self.source_model.payload_language
        return (
            payload_tree is not None
            and payload_language is not None
            and payload_language.value != "fi"
        )

    def payload_language_scope_for(
        self, op: AmendmentOp
    ) -> tuple[SwedishSourceReference, ...]:
        """Return exact payload-language scope witnesses covering ``op``."""

        if self.source_model is None or not self.has_explicit_non_fi_payload():
            return ()
        target = op.target_selector.to_legal_address_if_complete()
        if target is None:
            # The selector's enclosing scope is unresolved, but its relative
            # source coordinate is still explicit.  Use that complete typed
            # coordinate only for the payload-language evidence join; it does
            # not become a resolved legal identity.
            target = LegalAddress(
                path=tuple(
                    (segment.kind, segment.label)
                    for segment in op.target_selector.relative_path
                )
            )
        return self.source_model.payload_language_scope_for(target)

    @property
    def is_lang_variant(self) -> bool:
        if self._is_lang_variant is None:
            self._is_lang_variant = _is_language_variant_only_johtolause(self.johto)
        return self._is_lang_variant


# ---------------------------------------------------------------------------
# Constraint predicates
# ---------------------------------------------------------------------------


def _c_payload_language_scope(
    op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx
) -> tuple[bool, str]:
    """Reject body ops explicitly scoped to another language's wording.

    The Swedish payload preamble is source evidence only.  Once its typed
    coordinate is joined to the exact FI selector, an operation whose wording
    belongs to Finnish must not be applied to the selected Swedish body.  This
    is a no-op for repeals/renumbers and for unqualified or ambiguous scopes.
    """

    if (
        op.op_type not in {OpType.REPLACE, OpType.INSERT}
        or _constraint_target_view(op.target_selector).target_unit_kind != "section"
    ):
        return True, ""
    scopes = ctx.payload_language_scope_for(op)
    if not scopes:
        return True, ""
    languages = {
        scope.language_scope.language
        for scope in scopes
        if scope.language_scope is not None
    }
    if len(languages) != 1 or ctx.source_model is None:
        return True, ""
    payload_language = ctx.source_model.payload_language
    if payload_language is None:
        return True, ""
    if next(iter(languages)).value == payload_language.value:
        return True, ""
    return False, "payload source scope names another language"


def _c_language_variant(op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx) -> tuple[bool, str]:
    """Drop section REPLACE/INSERT ops that only amend another language variant."""
    if ctx.has_amendment_section or not ctx.is_lang_variant:
        return True, ""
    if op.op_type in {OpType.REPEAL, OpType.RENUMBER} or _constraint_target_view(op.target_selector).target_unit_kind != "section":
        return True, ""
    if _constraint_target_view(op.target_selector).target_special:
        return True, ""
    if _constraint_target_view(op.target_selector).target_section:
        return False, "language-variant-only, no fin payload"
    return True, ""


def _c_false_positive_reference(op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx) -> tuple[bool, str]:
    """Drop ops that reflect internal cross-references, not real targets."""
    if ctx.has_amendment_section:
        return True, ""
    target_section = _constraint_target_view(op.target_selector).target_section
    has_source_node = (
        ctx.has_source_node(_constraint_target_view(op.target_selector).target_unit_kind, _norm_num_token(target_section))
        if target_section
        else False
    )
    if (
        _constraint_target_view(op.target_selector).target_unit_kind == "section"
        and op.op_type not in {OpType.REPEAL, OpType.RENUMBER}
        and target_section
        and not _constraint_target_view(op.target_selector).target_special
        and not has_source_node
        and not _johtolause_mentions_section(ctx.johto, target_section)
    ):
        return False, "cross-reference false positive"
    return True, ""


def _c_no_source_payload(op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx) -> tuple[bool, str]:
    """Drop replace/insert section ops when no amendment section node exists."""
    if ctx.has_amendment_section:
        return True, ""
    if ctx.has_preceding_cross_heading_payload_for(op):
        return True, ""
    if _constraint_target_view(op.target_selector).target_unit_kind == "section" and op.op_type in (OpType.REPLACE, OpType.INSERT):
        return False, "no source payload node"
    return True, ""


def _c_no_heading_payload(op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx) -> tuple[bool, str]:
    """Drop heading ops when amendment section has no <heading>."""
    if not ctx.has_amendment_section:
        return True, ""
    if ctx.has_heading:
        return True, ""
    if (
        _constraint_target_view(op.target_selector).target_unit_kind == "section"
        and op.op_type in (OpType.REPLACE, OpType.INSERT)
        and _constraint_target_view(op.target_selector).target_special == "otsikko"
        and not ctx.has_source_heading_for(op)
    ):
        return False, "no heading payload"
    return True, ""


def _c_whole_section_subsumes_children(
    op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx
) -> tuple[bool, str]:
    """Drop child ops when a whole-section REPLACE already covers the section.

    This covers paragraph/item children, whole-section INSERTs that would be
    redundant under the same section, and explicit heading/intro payloads.

    Explicit child repeals are different: even under a same-group section
    replace, they carry independent executable intent and must not disappear
    silently.
    """
    if not ctx.has_amendment_section:
        return True, ""
    if (
        _constraint_target_view(op.target_selector).target_unit_kind == "section"
        and op.op_type == OpType.REPEAL
        and (_constraint_target_view(op.target_selector).target_paragraph is not None or _constraint_target_view(op.target_selector).target_item is not None)
        and not _constraint_target_view(op.target_selector).target_special
    ):
        return True, ""
    # Sparse whole-section payloads are not the same as a dense full-section
    # replace.  If the amendment body carries omission markers, keep child
    # section ops alive so the later sparse merge machinery can preserve
    # explicit plain moments instead of letting the broad replace subsume them.
    if ctx.muutos_ir is not None and any(child.kind == IRNodeKind.OMISSION for child in ctx.muutos_ir.children):
        return True, ""
    has_mapped_child_ops = any(
        _constraint_target_view(other.target_selector).target_unit_kind == "section"
        and other.op_type in (OpType.REPLACE, OpType.REPEAL, OpType.INSERT)
        and (_constraint_target_view(other.target_selector).target_paragraph is not None or _constraint_target_view(other.target_selector).target_item is not None)
        and not _constraint_target_view(other.target_selector).target_special
        and ctx.has_mapped_subsection(other)
        for other in all_ops
    )
    if has_mapped_child_ops:
        return True, ""
    has_section_facet_replace = any(
        _constraint_target_view(other.target_selector).target_unit_kind == "section"
        and other.op_type == OpType.REPLACE
        and (_constraint_target_view(other.target_selector).target_special in {"otsikko", "johd"} or getattr(other, "preserve_explicit_heading_facet", False))
        for other in all_ops
    )
    if has_section_facet_replace:
        return True, ""
    numbered_table_target_sections = {
        (
            _constraint_target_view(o.target_selector).target_unit_kind,
            _constraint_target_view(o.target_selector).target_section,
            _constraint_target_view(o.target_selector).target_chapter,
            _constraint_target_view(o.target_selector).target_part,
        )
        for o in all_ops
        if o.numbered_table_targets
    }
    has_whole = any(
        _constraint_target_view(o.target_selector).target_unit_kind == "section"
        and o.op_type == OpType.REPLACE
        and not _constraint_target_view(o.target_selector).target_paragraph
        and not _constraint_target_view(o.target_selector).target_item
        and not _constraint_target_view(o.target_selector).target_special
        and (
            _constraint_target_view(o.target_selector).target_unit_kind,
            _constraint_target_view(o.target_selector).target_section,
            _constraint_target_view(o.target_selector).target_chapter,
            _constraint_target_view(o.target_selector).target_part,
        )
        not in numbered_table_target_sections
        for o in all_ops
    )
    if not has_whole:
        return True, ""
    if ctx.muutos_ir is not None:
        payload_sub_labels = {
            str(child.label).strip()
            for child in ctx.muutos_ir.children
            if child.kind == IRNodeKind.SUBSECTION and child.label
        }
        if payload_sub_labels and any(
            _constraint_target_view(other.target_selector).target_unit_kind == "section"
            and other.op_type == OpType.RENUMBER
            and _constraint_target_view(other.target_selector).target_paragraph is not None
            and not _constraint_target_view(other.target_selector).target_item
            and not _constraint_target_view(other.target_selector).target_special
            and str(_constraint_target_view(other.target_selector).target_paragraph) in payload_sub_labels
            for other in all_ops
        ):
            return True, ""
        if payload_sub_labels and any(
            _constraint_target_view(other.target_selector).target_unit_kind == "section"
            and other.op_type == OpType.INSERT
            and _constraint_target_view(other.target_selector).target_paragraph is not None
            and not _constraint_target_view(other.target_selector).target_item
            and not _constraint_target_view(other.target_selector).target_special
            and str(_constraint_target_view(other.target_selector).target_paragraph) not in payload_sub_labels
            for other in all_ops
        ):
            return True, ""
    has_item_level_children = any(
        _constraint_target_view(o.target_selector).target_unit_kind == "section"
        and o.op_type == OpType.REPLACE
        and _constraint_target_view(o.target_selector).target_paragraph is not None
        and bool(_constraint_target_view(o.target_selector).target_item)
        and not _constraint_target_view(o.target_selector).target_special
        for o in all_ops
    )
    if (
        _constraint_target_view(op.target_selector).target_unit_kind == "section"
        and op.op_type in (OpType.REPLACE, OpType.REPEAL, OpType.INSERT)
        and (_constraint_target_view(op.target_selector).target_paragraph is not None or _constraint_target_view(op.target_selector).target_item is not None)
        and not _constraint_target_view(op.target_selector).target_special
    ):
        if has_item_level_children and op.op_type in (OpType.REPLACE, OpType.INSERT):
            return True, ""
        return False, "covered by whole-section replace"
    if (
        _constraint_target_view(op.target_selector).target_unit_kind == "section"
        and op.op_type == OpType.REPLACE
        and _constraint_target_view(op.target_selector).target_special in {"otsikko", "johd"}
    ):
        return False, "covered by whole-section replace"
    return True, ""


def _c_replace_when_insert_same_paragraph(
    op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx
) -> tuple[bool, str]:
    """Drop REPLACE when a same-paragraph INSERT is confirmed to carry the same slot.

    If subsection mapping is not yet available, collapse is deferred so the
    later payload-to-slot assignment can decide whether the REPLACE and INSERT
    really share a subsection.
    """
    if op.op_type != OpType.REPLACE or _constraint_target_view(op.target_selector).target_paragraph is None or _constraint_target_view(op.target_selector).target_item:
        return True, ""
    key = (_constraint_target_view(op.target_selector).target_unit_kind, _constraint_target_view(op.target_selector).target_section, _constraint_target_view(op.target_selector).target_paragraph, _constraint_target_view(op.target_selector).target_item)
    same_target_inserts = [
        o
        for o in all_ops
        if (
            o.op_type == OpType.INSERT
            and _constraint_target_view(o.target_selector).target_paragraph is not None
            and not _constraint_target_view(o.target_selector).target_item
            and (_constraint_target_view(o.target_selector).target_unit_kind, _constraint_target_view(o.target_selector).target_section, _constraint_target_view(o.target_selector).target_paragraph, _constraint_target_view(o.target_selector).target_item) == key
        )
    ]
    if not same_target_inserts:
        return True, ""

    # When a real amendment body exists, defer this collapse until subsection
    # payload mapping has been built. Some clauses intentionally pair
    # `REPLACE N mom` with `INSERT N mom`, where the insert occupies the new
    # slot and the replaced live moment shifts forward to N+1.
    if ctx.has_amendment_section and not ctx.has_subsection_mapping:
        return True, ""

    if ctx.has_subsection_mapping:
        replace_sub = ctx.mapped_subsection_for(op)
        if replace_sub is None:
            return True, ""
        for insert_op in same_target_inserts:
            insert_sub = ctx.mapped_subsection_for(insert_op)
            if insert_sub is replace_sub:
                return False, "same-paragraph INSERT exists"
        return True, ""

    for o in all_ops:
        if o in same_target_inserts:
            return False, "same-paragraph INSERT exists"
    return True, ""


def _c_language_variant_replace_shadowed_by_sparse_insert(
    op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx
) -> tuple[bool, str]:
    """Drop subsection replaces when a mixed language-variant clause only carries insert payload.

    Some amendment clauses combine:
    - a Swedish-language wording change for an existing moment
    - a real Finnish insert for a later new moment in the same section

    The Finnish body can then contain just:
    - omission
    - one sparse subsection payload

    In that shape, binding the lone subsection to the earlier REPLACE duplicates
    the new inserted text into the replaced live moment. Treat the payload as
    belonging only to the insert and drop the shadowed REPLACE.
    """
    if (
        not ctx.has_amendment_section
        or op.op_type != OpType.REPLACE
        or _constraint_target_view(op.target_selector).target_unit_kind != "section"
        or _constraint_target_view(op.target_selector).target_paragraph is None
        or _constraint_target_view(op.target_selector).target_item
        or _constraint_target_view(op.target_selector).target_special
    ):
        return True, ""
    if not ctx.is_lang_variant:
        return True, ""

    op_view = _constraint_target_view(op.target_selector)
    op_paragraph = op_view.target_paragraph
    if op_paragraph is None:
        return True, ""
    insert_targets: list[int] = []
    for other in all_ops:
        other_view = _constraint_target_view(other.target_selector)
        if (
            other.op_type == OpType.INSERT
            and other_view.target_unit_kind == op_view.target_unit_kind
            and other_view.target_section == op_view.target_section
            and other_view.target_chapter == op_view.target_chapter
            and other_view.target_paragraph is not None
            and not other_view.target_item
            and not other_view.target_special
        ):
            insert_targets.append(other_view.target_paragraph)
    if not insert_targets or op_paragraph >= min(insert_targets):
        return True, ""

    muutos_children = ctx.muutos_ir.children if ctx.muutos_ir is not None else []
    amend_subs = [child for child in muutos_children if child.kind == IRNodeKind.SUBSECTION]
    has_omission = any(child.kind == IRNodeKind.OMISSION for child in muutos_children)
    if (has_omission and len(amend_subs) == 1) or ctx.source_payload_has_sparse_omission_single_subsection_for(op):
        return False, "language-variant replace shadowed by sparse insert payload"
    return True, ""


def _c_language_variant_plain_replace_shadowed_by_sparse_item_payload(
    op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx
) -> tuple[bool, str]:
    """Drop language-variant context replaces that hijack a sparse item payload."""
    if (
        not ctx.has_amendment_section
        or not ctx.is_lang_variant
        or not ctx.has_subsection_mapping
        or op.op_type != OpType.REPLACE
        or _constraint_target_view(op.target_selector).target_unit_kind != "section"
        or _constraint_target_view(op.target_selector).target_item
    ):
        return True, ""
    if _constraint_target_view(op.target_selector).target_paragraph is None and _constraint_target_view(op.target_selector).target_special != "johd":
        return True, ""
    if _constraint_target_view(op.target_selector).target_special and _constraint_target_view(op.target_selector).target_special != "johd":
        return True, ""

    muutos_children = ctx.muutos_ir.children if ctx.muutos_ir is not None else ()
    amend_subs = [child for child in muutos_children if child.kind == IRNodeKind.SUBSECTION]
    if not amend_subs:
        return True, ""

    mapped_sub = ctx.mapped_subsection_for(op)
    if mapped_sub is None:
        return True, ""

    # A paired non-Finnish payload is the typed owner of a language-variant
    # intro facet.  When that exact mapped slot carries an INTRO node, retaining
    # the facet operation is safe and necessary: the sparse-item shadow rule
    # exists for unpaired/FI payloads where the variant wording has no payload
    # realization and binding it would duplicate a neighbouring item snapshot.
    if (
        _constraint_target_view(op.target_selector).target_special == "johd"
        and ctx.has_explicit_non_fi_payload()
        and any(child.kind == IRNodeKind.INTRO for child in mapped_sub.children)
    ):
        return True, ""

    # The mixed-sparse-slot split (payload_normalize) can re-bind a plain
    # language-variant moment replace from the shared item-bearing slot onto a
    # pruned copy, marked ``lawvm_split_from_shared_item_slot``. That severs the
    # ``mapped is mapped_sub`` identity the shadow detection below relies on. When
    # the plain op rides such a split copy and the group still carries a
    # same-section item REPLACE (the payload it was riding), it owns no genuine
    # content of its own — drop it as a shadowed language variant.
    if mapped_sub.attrs.get("lawvm_split_from_shared_item_slot") == "1" and any(
        other is not op
        and other.op_type == OpType.REPLACE
        and _constraint_target_view(other.target_selector).target_unit_kind == _constraint_target_view(op.target_selector).target_unit_kind
        and _constraint_target_view(other.target_selector).target_section == _constraint_target_view(op.target_selector).target_section
        and _constraint_target_view(other.target_selector).target_chapter == _constraint_target_view(op.target_selector).target_chapter
        and _constraint_target_view(other.target_selector).target_paragraph is not None
        and bool(_constraint_target_view(other.target_selector).target_item)
        and not _constraint_target_view(other.target_selector).target_special
        for other in all_ops
    ):
        return False, "language-variant context replace shadowed by split sparse item payload"

    same_scope_context_ops = [
        other
        for other in all_ops
        if (
            other.op_type == OpType.REPLACE
            and _constraint_target_view(other.target_selector).target_unit_kind == _constraint_target_view(op.target_selector).target_unit_kind
            and _constraint_target_view(other.target_selector).target_section == _constraint_target_view(op.target_selector).target_section
            and _constraint_target_view(other.target_selector).target_chapter == _constraint_target_view(op.target_selector).target_chapter
            and not _constraint_target_view(other.target_selector).target_item
            and (
                (_constraint_target_view(other.target_selector).target_paragraph is not None and not _constraint_target_view(other.target_selector).target_special)
                or _constraint_target_view(other.target_selector).target_special == "johd"
            )
            and ctx.mapped_subsection_for(other) is mapped_sub
        )
    ]
    if not same_scope_context_ops:
        return True, ""
    if _constraint_target_view(op.target_selector).target_special != "johd" and len(same_scope_context_ops) <= 1:
        return True, ""

    shared_item_ops = [
        other
        for other in all_ops
        if (
            other.op_type == OpType.REPLACE
            and _constraint_target_view(other.target_selector).target_unit_kind == _constraint_target_view(op.target_selector).target_unit_kind
            and _constraint_target_view(other.target_selector).target_section == _constraint_target_view(op.target_selector).target_section
            and _constraint_target_view(other.target_selector).target_chapter == _constraint_target_view(op.target_selector).target_chapter
            and _constraint_target_view(other.target_selector).target_paragraph is not None
            and bool(_constraint_target_view(other.target_selector).target_item)
            and not _constraint_target_view(other.target_selector).target_special
            and ctx.mapped_subsection_for(other) is mapped_sub
        )
    ]
    if not shared_item_ops:
        return True, ""

    return False, "language-variant context replace shadowed by sparse item payload"


def _normalized_item_label(label: object) -> str:
    return _ITEM_LABEL_DECORATION_RE.sub("", str(label or "")).strip().lower()


def _paragraph_labels(node: IRNode) -> tuple[str, ...]:
    return tuple(
        label
        for child in node.children
        if child.kind == IRNodeKind.PARAGRAPH and (label := _normalized_item_label(child.label))
    )


def _c_fragmentary_parent_insert_shadowed_by_item_insert_payload(
    op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx
) -> tuple[bool, str]:
    """Drop parent subsection inserts that only carry explicit child item payload.

    Finnish sparse item amendments can compile both:

    - ``INSERT N § M mom``
    - ``INSERT N § M mom K kohta``

    from one mapped subsection payload.  When that payload's paragraph labels are
    exactly the explicit child item labels, the parent subsection op is only a
    carrier for the item payload.  Replaying it as a standalone subsection insert
    creates a duplicate moment and shifts the real live subsection.
    """
    if (
        not ctx.has_subsection_mapping
        or op.op_type != OpType.INSERT
        or _constraint_target_view(op.target_selector).target_unit_kind != "section"
        or _constraint_target_view(op.target_selector).target_paragraph is None
        or _constraint_target_view(op.target_selector).target_item
        or _constraint_target_view(op.target_selector).target_special
    ):
        return True, ""
    mapped_sub = ctx.mapped_subsection_for(op)
    if mapped_sub is None:
        return True, ""

    explicit_child_labels = {
        _normalized_item_label(_constraint_target_view(other.target_selector).target_item)
        for other in all_ops
        if (
            other is not op
            and other.op_type == OpType.INSERT
            and _constraint_target_view(other.target_selector).target_unit_kind == _constraint_target_view(op.target_selector).target_unit_kind
            and _constraint_target_view(other.target_selector).target_section == _constraint_target_view(op.target_selector).target_section
            and _constraint_target_view(other.target_selector).target_chapter == _constraint_target_view(op.target_selector).target_chapter
            and _constraint_target_view(other.target_selector).target_part == _constraint_target_view(op.target_selector).target_part
            and _constraint_target_view(other.target_selector).target_paragraph == _constraint_target_view(op.target_selector).target_paragraph
            and _constraint_target_view(other.target_selector).target_item
            and not _constraint_target_view(other.target_selector).target_special
            and ctx.mapped_subsection_for(other) is mapped_sub
        )
    }
    if not explicit_child_labels:
        return True, ""

    payload_labels = set(_paragraph_labels(mapped_sub))
    if payload_labels and payload_labels == explicit_child_labels:
        return False, "fragmentary parent subsection insert shadowed by explicit item insert payload"
    return True, ""


def _c_child_item_insert_covered_by_parent_snapshot(
    op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx
) -> tuple[bool, str]:
    """Drop child item inserts already owned by a fuller parent snapshot.

    Temporary Finnish amendments can compile both:

    - ``INSERT N § M mom``
    - ``INSERT N § M mom K kohta``

    from the same mapped subsection payload.  If that payload contains the
    explicit child item plus other paragraph labels, the parent subsection
    snapshot is the source-owned mutation boundary.  Replaying the child item op
    separately can hit the occupied item slot and mutate the next live
    subsection.  Fragmentary payloads are handled by the inverse parent-carrier
    rule above and are not rejected here.
    """
    if (
        not ctx.has_subsection_mapping
        or op.op_type != OpType.INSERT
        or _constraint_target_view(op.target_selector).target_unit_kind != "section"
        or _constraint_target_view(op.target_selector).target_paragraph is None
        or not _constraint_target_view(op.target_selector).target_item
        or _constraint_target_view(op.target_selector).target_special
    ):
        return True, ""
    mapped_sub = ctx.mapped_subsection_for(op)
    if mapped_sub is None:
        return True, ""

    has_parent_snapshot_insert = any(
        other is not op
        and other.op_type == OpType.INSERT
        and _constraint_target_view(other.target_selector).target_unit_kind == _constraint_target_view(op.target_selector).target_unit_kind
        and _constraint_target_view(other.target_selector).target_section == _constraint_target_view(op.target_selector).target_section
        and _constraint_target_view(other.target_selector).target_chapter == _constraint_target_view(op.target_selector).target_chapter
        and _constraint_target_view(other.target_selector).target_part == _constraint_target_view(op.target_selector).target_part
        and _constraint_target_view(other.target_selector).target_paragraph == _constraint_target_view(op.target_selector).target_paragraph
        and not _constraint_target_view(other.target_selector).target_item
        and not _constraint_target_view(other.target_selector).target_special
        and ctx.mapped_subsection_for(other) is mapped_sub
        for other in all_ops
    )
    if not has_parent_snapshot_insert:
        return True, ""

    target_label = _normalized_item_label(_constraint_target_view(op.target_selector).target_item)
    payload_labels = set(_paragraph_labels(mapped_sub))
    if not target_label or target_label not in payload_labels:
        return True, ""

    explicit_child_labels = {
        _normalized_item_label(_constraint_target_view(other.target_selector).target_item)
        for other in all_ops
        if (
            other.op_type == OpType.INSERT
            and _constraint_target_view(other.target_selector).target_unit_kind == _constraint_target_view(op.target_selector).target_unit_kind
            and _constraint_target_view(other.target_selector).target_section == _constraint_target_view(op.target_selector).target_section
            and _constraint_target_view(other.target_selector).target_chapter == _constraint_target_view(op.target_selector).target_chapter
            and _constraint_target_view(other.target_selector).target_part == _constraint_target_view(op.target_selector).target_part
            and _constraint_target_view(other.target_selector).target_paragraph == _constraint_target_view(op.target_selector).target_paragraph
            and _constraint_target_view(other.target_selector).target_item
            and not _constraint_target_view(other.target_selector).target_special
            and ctx.mapped_subsection_for(other) is mapped_sub
        )
    }
    if payload_labels > explicit_child_labels:
        return False, "child item insert covered by parent subsection snapshot"
    return True, ""


def _c_internal_list_update_not_whole_section_replace(
    op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx
) -> tuple[bool, str]:
    """Drop literal whole-section replaces for `§:ssä olevaa ... luetteloa` clauses."""
    if (
        op.op_type != OpType.REPLACE
        or _constraint_target_view(op.target_selector).target_unit_kind != "section"
        or _constraint_target_view(op.target_selector).target_paragraph is not None
        or _constraint_target_view(op.target_selector).target_item
        or _constraint_target_view(op.target_selector).target_special
    ):
        return True, ""
    johto = (ctx.johto or "").lower().replace("\xa0", " ")
    section_pat = re.escape(str(_constraint_target_view(op.target_selector).target_section))
    # lawvm-regex: prefilter `N §:ssä olevaa ... luetteloa` clause-shape guard over owned johto with dynamic re.escape'd label; conservative drop guard, mints no legal state
    if (
        _label_clause_pattern(section_pat, r"\s*§\s*:ssä\s+olevaa\b", 0).search(johto)
        is not None
        and "luetteloa" in johto
    ):
        return False, "internal section list update is not a safe whole-section replace"
    return True, ""


def _c_phantom_subsection(op: AmendmentOp, all_ops: list[AmendmentOp], ctx: _FilterCtx) -> tuple[bool, str]:
    """Drop subsection replace/insert ops with no mapped payload."""
    if not ctx.has_subsection_mapping:
        return True, ""
    if (
        _constraint_target_view(op.target_selector).target_unit_kind == "section"
        and op.op_type in (OpType.REPLACE, OpType.INSERT)
        and _constraint_target_view(op.target_selector).target_paragraph is not None
        and not _constraint_target_view(op.target_selector).target_special
        and not ctx.has_mapped_subsection(op)
    ):
        return False, "missing subsection payload"
    return True, ""


# The constraint list — order doesn't matter (all are evaluated independently)
_OP_CONSTRAINTS = [
    _c_payload_language_scope,
    _c_language_variant,
    _c_false_positive_reference,
    _c_no_source_payload,
    _c_no_heading_payload,
    _c_whole_section_subsumes_children,
    _c_replace_when_insert_same_paragraph,
    _c_language_variant_replace_shadowed_by_sparse_insert,
    _c_language_variant_plain_replace_shadowed_by_sparse_item_payload,
    _c_fragmentary_parent_insert_shadowed_by_item_insert_payload,
    _c_child_item_insert_covered_by_parent_snapshot,
    _c_internal_list_update_not_whole_section_replace,
    _c_phantom_subsection,
]


def _filter_ops_by_constraints(
    group_ops: list[AmendmentOp],
    ctx: _FilterCtx,
    rejected_ops_out: list[FailedOp],
) -> list[AmendmentOp]:
    """Apply all constraints in one pass, dropping ops that violate any."""
    filtered: list[AmendmentOp] = []
    for op in group_ops:
        keep = True
        for constraint in _OP_CONSTRAINTS:
            ok, reason = constraint(op, group_ops, ctx)
            if not ok:
                if DEBUG:
                    replay_print(f"  [{op.source_statute}] {op.description()} → SKIP ({reason})")
                rejected_ops_out.append(
                    FailedOp.from_scope(
                        amendment_id=op.source_statute or "",
                        description=op.description(),
                        action_type=op.op_type,
                        reason=f"{constraint.__name__}: {reason}",
                        reason_code=_CONSTRAINT_REASON_CODES.get(constraint.__name__, ""),
                        target_section=_constraint_target_view(op.target_selector).target_section or "",
                        target_unit_kind=_constraint_target_view(op.target_selector).target_unit_kind,
                        target_chapter=_constraint_target_view(op.target_selector).target_chapter,
                        target_subsection=_op_target_subsection_label(op),
                        target_item=_constraint_target_view(op.target_selector).target_item,
                    )
                )
                keep = False
                break
        if keep:
            filtered.append(op)
    return filtered
