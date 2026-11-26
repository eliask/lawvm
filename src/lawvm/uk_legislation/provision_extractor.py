"""Provision reference parsing and XML extraction for UK legislation sources."""
import re
from lxml import etree as ET
from functools import lru_cache
from collections.abc import Iterator, Mapping
from pathlib import Path
from collections.abc import Sequence
from typing import Any, NamedTuple, cast

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.uk_legislation.xml_helpers import _RootScopedCache, _tag, _text_content
from lawvm.core.regex_safety import compile_classifier_regex

# lxml _Element objects do not support weak references; use _RootScopedCache
# so eviction is O(keys-for-this-root) via evict_source_root_caches() (§2.7).
_INSTRUCTION_TEXT_CACHE: _RootScopedCache = _RootScopedCache()
_NON_ALNUM_RE = compile_classifier_regex(r"[^0-9a-zA-Z]", classifier_id="uk_legislation.provision_extractor.module.16", enable_prefilter=False)
_FOR_SUBSTITUTE_INSTRUCTION_RE = compile_classifier_regex(r"\bfor\b.+\bsubstitute\b", classifier_id="uk_legislation.provision_extractor.module.17", enable_prefilter=True)
_TRAILING_INSERT_OR_SUBSTITUTE_RE = re.compile(r"\b(?:insert|substitute)\s*[—-]?\s*$")
_INSERT_BEFORE_AFTER_QUOTE_RE = compile_classifier_regex(r"\binsert\s+(?:before|after)\s+[“\"']", re.I, classifier_id="uk_legislation.provision_extractor.module.19", enable_prefilter=True)
_LEADING_ZERO_LABEL_RE = re.compile(r"0+([0-9]+)([a-z]*)", re.I)
_APPROPRIATE_PLACE_ALPHA_ORDER_RE = compile_classifier_regex(
    r"\bat\s+the\s+appropriate\s+place,?\s+in\s+alphabetical\s+order",
    re.I,
    classifier_id="uk_legislation.provision_extractor.module.21",
    enable_prefilter=True,
)


class UKExtractionContext(NamedTuple):
    parent_map: Mapping[ET._Element, ET._Element]
    exact_id_map: dict[str, ET._Element]
    sequence_map: dict[tuple[str, ...], ET._Element]


class _DirectParentMap(Mapping[ET._Element, ET._Element]):
    """Exact parent-map view backed by lxml's immutable direct-parent link.

    The old extraction context materialized one Python dictionary entry for
    every source node even though every production lookup asks only for the
    direct parent of one already-selected element.  Parsed source trees are
    immutable across the extraction/replay seam, so lxml's ``getparent()`` is
    the exact incumbent relation and avoids retaining every descendant twice.
    The view still implements the complete read-only Mapping surface used by
    diagnostics and tests (including comments/PIs and a root with an outer
    parent), while the hot path uses only ``get``/membership/indexing.
    """

    __slots__ = ("_root", "_attached", "_length")

    def __init__(self, root: ET._Element) -> None:
        self._root = root
        self._attached = root.getparent() is not None
        self._length: int | None = None

    def _owned_parent(self, element: object) -> ET._Element | None:
        """Return a parent only when ``element`` belongs to this root view."""
        if not isinstance(element, ET._Element):
            return None
        if self._attached:
            if element is not self._root and not any(
                ancestor is self._root for ancestor in element.iterancestors()
            ):
                return None
        elif element.getroottree().getroot() is not self._root:
            return None
        return element.getparent()

    def __getitem__(self, element: ET._Element) -> ET._Element:
        parent = self._owned_parent(element)
        if parent is None:
            raise KeyError(element)
        return parent

    def get(
        self,
        element: object,
        default: Any = None,
        /,
    ) -> ET._Element | Any:
        parent = self._owned_parent(element)
        return parent if parent is not None else default

    def __contains__(self, element: object) -> bool:
        return self._owned_parent(element) is not None

    def __iter__(self) -> Iterator[ET._Element]:
        # ``root.iter()`` is document order, matching the insertion order of
        # the former dict builder.  A parsed root normally has no parent; the
        # explicit predicate preserves the old behavior for an attached
        # subtree passed as ``root``.
        return (
            element
            for element in self._root.iter()
            if element.getparent() is not None
        )

    def __len__(self) -> int:
        cached = self._length
        if cached is None:
            cached = sum(1 for element in self._root.iter() if element.getparent() is not None)
            self._length = cached
        return cached

    def __eq__(self, other: object) -> bool:
        if isinstance(other, _DirectParentMap):
            return self._root is other._root
        if not isinstance(other, Mapping):
            return NotImplemented
        if len(other) != len(self):
            return False
        comparable = cast(Mapping[Any, Any], other)
        return all(comparable.get(element) is element.getparent() for element in self)


# ---------------------------------------------------------------------------
# §1.11 Hot-path: extraction context cache, built once per source root
#
# Profiling ukpga/1970/9 showed repeated full walks over large affecting-act
# roots.  The function is a pure function of root identity: it walks the tree
# building exact_id_map / sequence_map while the direct-parent relation is
# exposed through _DirectParentMap.  The tree is immutable during compilation,
# so the result can be cached for the lifetime of the root ET._Element.
#
# lxml _Element objects do not support weak references; use _RootScopedCache so
# eviction is O(keys-for-this-root) via evict_source_root_caches() in the
# compile loop (source_context.py).  The cached UKExtractionContext holds the
# source root through its parent-map view and descendant elements through the
# two indexes; explicit eviction releases those references at compile-loop
# boundaries.  The cache is intentionally bounded by the compile session: a
# single large statute can expose ~113 distinct affecting-act roots, but only
# a small active set is needed at any one time.
# ---------------------------------------------------------------------------

# lxml _Element objects do not support weak references; use _RootScopedCache
# so eviction is O(keys-for-this-root) via evict_source_root_caches() (§2.7).
_EXTRACTION_CONTEXT_CACHE: _RootScopedCache = _RootScopedCache()

# Duplicate-preserving raw ``id``/``eId`` buckets are shared with the
# source-table elaborators.  Building them alongside the exact/sequence maps
# avoids a second full ``source_root.iter()`` walk when a table selector needs
# to prove that a source identifier resolves uniquely.  The cache is still
# root-scoped and explicitly evicted with the extraction context.
_SOURCE_ID_ELEMENTS_CACHE: _RootScopedCache = _RootScopedCache()


def _source_elements_by_id(
    source_root: ET._Element,
) -> dict[str, tuple[ET._Element, ...]]:
    """Return duplicate-preserving raw source ``id``/``eId`` buckets."""
    cached = _SOURCE_ID_ELEMENTS_CACHE.get(source_root)
    if cached is not None:
        return cached
    by_id: dict[str, list[ET._Element]] = {}
    for element in source_root.iter():
        element_id = element.get("id") or element.get("eId")
        if element_id:
            by_id.setdefault(str(element_id), []).append(element)
    result = {element_id: tuple(elements) for element_id, elements in by_id.items()}
    _SOURCE_ID_ELEMENTS_CACHE[source_root] = result
    return result

# The optimized first-component lookup is also root-scoped: both the number
# index and the filtered match sets retain descendant ``_Element`` objects.
# Keep them on the same explicit-eviction waist as the extraction context so a
# completed affecting-act root is not retained by a hidden ``lru_cache`` key.
_FIRST_COMPONENT_NUMBER_INDEX_CACHE: _RootScopedCache = _RootScopedCache()
_FIRST_COMPONENT_MATCHES_CACHE: _RootScopedCache = _RootScopedCache()
_EMPTY_RAW_NUMBER_VALUES: tuple[str, ...] = ()
_RAW_NUMBER_TAGS = frozenset(("pnumber", "number", "num"))


def _instruction_text_before_amendment_container(el: ET._Element) -> str:
    """Collect lead-in text before the first amendment payload container."""
    cached = _INSTRUCTION_TEXT_CACHE.get(el)
    if cached is not None:
        return cached
    parts: list[str] = []
    stopped = False

    def _walk(node: ET._Element) -> None:
        nonlocal stopped
        if stopped:
            return
        if node is not el and _tag(node) in ("BlockAmendment", "InlineAmendment"):
            stopped = True
            return
        if node.text:
            parts.append(node.text)
        for child in node:
            _walk(child)
            if stopped:
                return
            if child.tail:
                parts.append(child.tail)

    _walk(el)
    text = " ".join(" ".join(parts).split())
    _INSTRUCTION_TEXT_CACHE[el] = text
    return text


@lru_cache(maxsize=131072)
def _norm_prov_ref(ref: str) -> str:
    """Normalise a provision reference for comparison."""
    return _NON_ALNUM_RE.sub("", ref).lower()


_NUM_ALPHA_RE = compile_classifier_regex(r"(\d+)([a-z]+)", flags=re.I, classifier_id="uk_legislation.provision_extractor.module.206", enable_prefilter=True)
_REF_SPLIT_RE = compile_classifier_regex(r"[\s.()]+", classifier_id="uk_legislation.provision_extractor.module.207", enable_prefilter=False)
_REF_ABBREVIATION_DOT_RE = compile_classifier_regex(
    r"\b(Sch|paras?|ss?|s|Pt|Ch|arts?|regs?)\.(?=[0-9A-Za-z])",
    flags=re.I,
    classifier_id="uk_legislation.provision_extractor.module.208",
    enable_prefilter=False,
)
_REF_NORMALIZATION_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (compile_classifier_regex(r"\bSch\.", re.I, classifier_id="uk_legislation.provision_extractor.module.213", enable_prefilter=False), "schedule"),
    (compile_classifier_regex(r"\bSch\b", re.I, classifier_id="uk_legislation.provision_extractor.module.214", enable_prefilter=False), "schedule"),
    (compile_classifier_regex(r"\bpara\.", re.I, classifier_id="uk_legislation.provision_extractor.module.215", enable_prefilter=False), "paragraph"),
    (compile_classifier_regex(r"\bparas\.", re.I, classifier_id="uk_legislation.provision_extractor.module.216", enable_prefilter=False), "paragraph"),
    (compile_classifier_regex(r"\bparas?\b", re.I, classifier_id="uk_legislation.provision_extractor.module.217", enable_prefilter=False), "paragraph"),
    (compile_classifier_regex(r"\bs\.", re.I, classifier_id="uk_legislation.provision_extractor.module.218", enable_prefilter=False), "section"),
    (compile_classifier_regex(r"\bss\.", re.I, classifier_id="uk_legislation.provision_extractor.module.219", enable_prefilter=False), "section"),
    (compile_classifier_regex(r"\bPt\.", re.I, classifier_id="uk_legislation.provision_extractor.module.220", enable_prefilter=False), "part"),
    (compile_classifier_regex(r"\bPt\b", re.I, classifier_id="uk_legislation.provision_extractor.module.221", enable_prefilter=False), "part"),
    (compile_classifier_regex(r"\bCh\.", re.I, classifier_id="uk_legislation.provision_extractor.module.222", enable_prefilter=False), "chapter"),
    (compile_classifier_regex(r"\barts\.", re.I, classifier_id="uk_legislation.provision_extractor.module.223", enable_prefilter=False), "article"),
    (compile_classifier_regex(r"\bart\.", re.I, classifier_id="uk_legislation.provision_extractor.module.224", enable_prefilter=False), "article"),
    (compile_classifier_regex(r"\bregs\.", re.I, classifier_id="uk_legislation.provision_extractor.module.225", enable_prefilter=False), "regulation"),
    (compile_classifier_regex(r"\breg\.", re.I, classifier_id="uk_legislation.provision_extractor.module.226", enable_prefilter=False), "regulation"),
    (compile_classifier_regex(r"\bannex\b", re.I, classifier_id="uk_legislation.provision_extractor.module.227", enable_prefilter=False), "schedule"),
    (compile_classifier_regex(r"\bpoints?\b", re.I, classifier_id="uk_legislation.provision_extractor.module.228", enable_prefilter=False), "paragraph"),
    (compile_classifier_regex(r"\bArticle\b", re.I, classifier_id="uk_legislation.provision_extractor.module.229", enable_prefilter=False), "article"),
    (compile_classifier_regex(r"\bRule\b", re.I, classifier_id="uk_legislation.provision_extractor.module.230", enable_prefilter=False), "rule"),
)
_SEQUENCE_KIND_TOKENS = {
    "schedule",
    "part",
    "chapter",
    "section",
    "paragraph",
    "subparagraph",
    "p1",
    "p2",
    "p3",
    "pblock",
    "wrapper",
    "article",
    "rule",
    "regulation",
}
_ROMAN_NUMERAL_LABELS = {
    "i": "1",
    "ii": "2",
    "iii": "3",
    "iv": "4",
    "v": "5",
    "vi": "6",
    "vii": "7",
    "viii": "8",
    "ix": "9",
    "x": "10",
}
_PROVISION_KIND_SYNONYMS = {
    "schedule": ("schedule", "sched", "schedules"),
    "paragraph": ("p3", "p2", "p1", "paragraph", "para", "p", "listitem"),
    "section": ("section", "p1", "p1group"),
    "regulation": ("regulation", "p1", "p1group"),
    # UK statutory instruments often call numbered provisions ``rules`` while
    # the legislation.gov.uk XML uses the generic ``P1``/``P2`` shape and an
    # ``article-*`` eId.  Keep this alias explicit and typed; do not broaden a
    # failed rule target to an arbitrary numbered paragraph.
    "rule": ("rule", "article", "p1", "p1group"),
    "part": ("part",),
    "chapter": ("pblock", "chapter"),
}


@lru_cache(maxsize=65536)
def _sequence_token_parts(part: str) -> tuple[str, ...]:
    if not part:
        return ()
    p_low = part.lower()
    if p_low in _SEQUENCE_KIND_TOKENS:
        return (p_low,)
    if p_low in _ROMAN_NUMERAL_LABELS:
        return (_ROMAN_NUMERAL_LABELS[p_low],)
    if p_low.isascii() and p_low.isdigit():
        return (p_low,)
    if p_low.isascii() and p_low.isalpha():
        return (p_low,)
    if match := _NUM_ALPHA_RE.fullmatch(p_low):
        return (match.group(1), match.group(2))
    return ()


def _append_sequence_token(seq_parts: list[str], part: str) -> None:
    seq_parts.extend(_sequence_token_parts(part))


@lru_cache(maxsize=131072)
def _sequence_tokens_cached(parts: tuple[str, ...]) -> tuple[str, ...]:
    """Normalize ID/reference parts while preserving token boundaries."""
    seq_parts: list[str] = []
    for p in parts:
        _append_sequence_token(seq_parts, p)
    return tuple(seq_parts)


def _sequence_tokens(parts: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    return _sequence_tokens_cached(tuple(parts))


@lru_cache(maxsize=131072)
def _get_id_sequence(eid: str) -> tuple[str, ...]:
    """Extract semantic components with boundary preservation."""
    normalized = eid.replace("_", "-")
    # Most XML ids are already one semantic token (``body``, ``section``, or
    # a bare number).  Reusing the token parser's cached tuple avoids creating
    # a one-element list and dispatching through ``_append_sequence_token`` for
    # those ids.  The split path below is byte-for-byte equivalent to the
    # previous ``replace(...).split(...)`` loop, including empty components.
    if "-" not in normalized:
        return _sequence_token_parts(normalized)
    seq_parts: list[str] = []
    for part in normalized.split("-"):
        seq_parts.extend(_sequence_token_parts(part))
    return tuple(seq_parts)


@lru_cache(maxsize=131072)
def _get_ref_sequence_cached(path: tuple[tuple[str | None, str], ...]) -> tuple[str, ...]:
    parts: list[str] = []
    for kind, label in path:
        if kind:
            parts.append(kind)
        if label:
            parts.append(label)
    return _sequence_tokens_cached(tuple(parts))


def _get_ref_sequence(path: list[tuple[str | None, str]] | tuple[tuple[str | None, str], ...]) -> tuple[str, ...]:
    return _get_ref_sequence_cached(tuple(path))


def _build_extraction_context(
    root: ET._Element,
) -> UKExtractionContext:
    cached = _EXTRACTION_CONTEXT_CACHE.get(root)
    if cached is not None:
        return cached
    # lxml already owns the exact immutable direct-parent relation.  Keep a
    # typed view instead of duplicating one Python dict entry per source node;
    # the extraction context's hot callers use ``get``/membership and the view
    # retains the complete Mapping contract for diagnostics/tests.
    parent_map: Mapping[ET._Element, ET._Element] = _DirectParentMap(root)
    exact_id_map: dict[str, ET._Element] = {}
    sequence_map: dict[tuple[str, ...], ET._Element] = {}
    raw_id_map: dict[str, list[ET._Element]] = {}
    # XPath performs the same document-order selection in C while skipping the
    # text-only/metadata nodes that cannot populate either index. Keep all
    # three attribute spellings: the raw sidecar accepts ``id``/``eId`` and
    # the exact/sequence maps accept ``id``/``Id``. The predicate is therefore
    # a traversal optimization only; first-wins insertion order and every map
    # key remain unchanged. Comments/PIs remain visible through
    # ``_DirectParentMap`` exactly as they were in the old eager dict.
    indexed_elements = cast(
        Iterator[ET._Element],
        root.xpath("descendant-or-self::*[@id or @eId or @Id]"),
    )
    for el in indexed_elements:
        raw_el_id = el.get("id") or el.get("eId")
        if raw_el_id:
            raw_id_map.setdefault(str(raw_el_id), []).append(el)
        el_id = el.get("id") or el.get("Id")
        if el_id:
            norm_el_id = _norm_prov_ref(el_id)
            if norm_el_id and norm_el_id not in exact_id_map:
                exact_id_map[norm_el_id] = el
            seq = _get_id_sequence(el_id)
            if seq and seq not in sequence_map:
                sequence_map[seq] = el
    if _SOURCE_ID_ELEMENTS_CACHE.get(root) is None:
        _SOURCE_ID_ELEMENTS_CACHE[root] = {
            element_id: tuple(elements) for element_id, elements in raw_id_map.items()
        }
    ctx = UKExtractionContext(parent_map, exact_id_map, sequence_map)
    _EXTRACTION_CONTEXT_CACHE[root] = ctx
    return ctx


@lru_cache(maxsize=65536)
def _parse_ref(ref: str) -> tuple[tuple[str | None, str], ...]:
    """Parse 'Sch. 2 para. 2(2)' into [('schedule', '2'), ('paragraph', '2'), (None, '2')]."""
    r = _REF_ABBREVIATION_DOT_RE.sub(r"\1. ", ref)
    for pattern, replacement in _REF_NORMALIZATION_REPLACEMENTS:
        r = pattern.sub(replacement, r)

    raw_tokens = _REF_SPLIT_RE.split(r)
    raw_tokens = [t.lower() for t in raw_tokens if t]

    kinds = {"schedule", "paragraph", "section", "part", "chapter", "article", "rule", "regulation"}
    _stop = {
        "and",
        "or",
        "of",
        "cross",
        "heading",
        "crossheading",
        "cross-heading",
        "title",
        "sidenote",
        "word",
        "words",
    }
    res = []
    i = 0

    def _normalize_label_token(token: str) -> str:
        match = _LEADING_ZERO_LABEL_RE.fullmatch(token)
        if match is None:
            return token
        return f"{int(match.group(1))}{match.group(2).lower()}"

    while i < len(raw_tokens):
        t = raw_tokens[i]
        if t in _stop:
            i += 1
        elif t in kinds and i + 1 < len(raw_tokens):
            if t == "schedule" and raw_tokens[i + 1] in kinds | _stop:
                res.append((t, ""))
                i += 1
                continue
            res.append((t, _normalize_label_token(raw_tokens[i + 1])))
            i += 2
        elif t in kinds:
            res.append((t, ""))
            i += 1
        else:
            res.append((None, _normalize_label_token(t)))
            i += 1
    return tuple(res)


def _normalized_provision_num(num: str) -> str:
    target_num = _NON_ALNUM_RE.sub("", num).lower()
    return _ROMAN_NUMERAL_LABELS.get(target_num, target_num)


def _node_raw_number_values(el: ET._Element) -> Sequence[str]:
    """Return the node's visible number values without changing XML semantics.

    This helper runs once for every element while a first-component index is
    built.  Keep the exact incumbent rules (``Number`` attribute, namespaced
    ``Pnumber``/``Number``/``Num`` children, child tails, and the distinction
    between empty text and missing text), but avoid allocating an empty list or
    routing every child through the general ``_tag`` helper on this hot path.
    """
    found_raw_nums: list[str] | None = None
    number = el.get("Number")
    if number:
        found_raw_nums = [number]
    for child in el:
        raw_tag = child.tag
        if not isinstance(raw_tag, str):
            continue
        ctag = raw_tag.split("}", 1)[1] if "}" in raw_tag else raw_tag
        if ctag.lower() not in _RAW_NUMBER_TAGS:
            continue
        raw_text = child.text or ""
        for grandchild in child:
            if grandchild.tail:
                raw_text += grandchild.tail
        if raw_text.strip():
            if found_raw_nums is None:
                found_raw_nums = []
            found_raw_nums.append(raw_text.strip())
        elif child.text is not None:
            if found_raw_nums is None:
                found_raw_nums = []
            found_raw_nums.append(child.text)
    return _EMPTY_RAW_NUMBER_VALUES if found_raw_nums is None else found_raw_nums


def _match_node_prepared(
    el: ET._Element,
    *,
    kind_synonyms: tuple[str, ...] | None,
    target_num: str,
) -> bool:
    if kind_synonyms is not None and _tag(el).lower() not in kind_synonyms:
        return False

    if not target_num:
        return True

    for raw in _node_raw_number_values(el):
        if _normalized_provision_num(raw) == target_num:
            return True
    return False


def _match_node(el: ET._Element, kind: str | None, num: str) -> bool:
    """Check if an element matches a provision kind and/or number."""
    tag = _tag(el).lower()
    if kind:
        synonyms = _PROVISION_KIND_SYNONYMS.get(kind, (kind,))
        if tag not in synonyms:
            return False

    if not num:
        return True

    target_num = _normalized_provision_num(num)
    for raw in _node_raw_number_values(el):
        if _normalized_provision_num(raw) == target_num:
            return True
    return False


def _find_provision_greedy(
    el: ET._Element, path: list[tuple[str | None, str]], depth: int = 0
) -> tuple[ET._Element | None, int]:
    """Recursively find a provision."""
    best_node = el if depth > 0 else None
    best_depth = depth
    if depth >= len(path):
        return el, depth
    target_kind, target_num = path[depth]
    for child in el:
        if _match_node(child, target_kind, target_num):
            res_node, res_depth = _find_provision_greedy(child, path, depth + 1)
            if res_depth > best_depth:
                best_node = res_node
                best_depth = res_depth
        else:
            res_node, res_depth = _find_provision_greedy(child, path, depth)
            if res_depth > best_depth:
                best_node = res_node
                best_depth = res_depth
    return best_node, best_depth


def _first_component_number_index(search_root: ET._Element) -> dict[str, tuple[ET._Element, ...]]:
    """Index provision-like elements by normalized visible number in document order."""
    cached = _FIRST_COMPONENT_NUMBER_INDEX_CACHE.get(search_root)
    if cached is not None:
        return cached
    by_num: dict[str, list[ET._Element]] = {}
    for el in search_root.iter():
        if el is search_root:
            continue
        seen_nums: set[str] = set()
        for raw in _node_raw_number_values(el):
            normalized = _normalized_provision_num(raw)
            if not normalized or normalized in seen_nums:
                continue
            seen_nums.add(normalized)
            by_num.setdefault(normalized, []).append(el)
    result = {num: tuple(elements) for num, elements in by_num.items()}
    _FIRST_COMPONENT_NUMBER_INDEX_CACHE[search_root] = result
    return result


def _first_component_matches(
    search_root: ET._Element,
    target_kind: str,
    target_num: str,
) -> tuple[ET._Element, ...]:
    """Return source nodes matching the first parsed provision component."""
    cached_by_query = _FIRST_COMPONENT_MATCHES_CACHE.get(search_root)
    if cached_by_query is None:
        cached_by_query = {}
        _FIRST_COMPONENT_MATCHES_CACHE[search_root] = cached_by_query
    query = (target_kind, target_num)
    cached = cached_by_query.get(query)
    if cached is not None:
        return cached
    kind_synonyms = _PROVISION_KIND_SYNONYMS.get(target_kind, (target_kind,))
    normalized_target_num = _normalized_provision_num(target_num)
    result = tuple(
        el
        for el in _first_component_number_index(search_root).get(normalized_target_num, ())
        if _match_node_prepared(
            el,
            kind_synonyms=kind_synonyms,
            target_num=normalized_target_num,
        )
    )
    cached_by_query[query] = result
    return result


def _find_provision_from_search_root(
    search_root: ET._Element,
    path: list[tuple[str | None, str]],
) -> tuple[ET._Element | None, int]:
    if path:
        target_kind, target_num = path[0]
        if target_kind and target_num:
            matches = _first_component_matches(search_root, target_kind, target_num)
            if not matches:
                return None, 0
            best_node: ET._Element | None = None
            best_depth = 0
            for match in matches:
                candidate_node, candidate_depth = _find_provision_greedy(match, path, 1)
                if candidate_depth > best_depth:
                    best_node = candidate_node
                    best_depth = candidate_depth
            return best_node, best_depth
    return _find_provision_greedy(search_root, path)


def _has_for_substitute_instruction(text: str) -> bool:
    return "for" in text and "substitute" in text and _FOR_SUBSTITUTE_INSTRUCTION_RE.search(text) is not None


def _has_trailing_insert_or_substitute_instruction(text: str) -> bool:
    return ("insert" in text or "substitute" in text) and _TRAILING_INSERT_OR_SUBSTITUTE_RE.search(text) is not None


def _has_block_amendment_anchor_instruction(text: str) -> bool:
    lowered = text.lower()
    return (
        "insert" in lowered
        and ("before" in lowered or "after" in lowered)
        and _INSERT_BEFORE_AFTER_QUOTE_RE.search(text) is not None
    ) or (
        "appropriate place" in lowered
        and "alphabetical order" in lowered
        and _APPROPRIATE_PLACE_ALPHA_ORDER_RE.search(text) is not None
    )


def _select_extracted_match(
    el: ET._Element,
    parent_map: Mapping[ET._Element, ET._Element] | None = None,
) -> ET._Element:
    """Prefer structural amendment containers, not naked inline quote nodes."""
    if _tag(el) in ("BlockAmendment", "InlineAmendment"):
        return el

    if parent_map is not None:
        parent = parent_map.get(el)
        if parent is not None:
            local_text = _text_content(el).strip().lower()
            lead_in_text = _instruction_text_before_amendment_container(el).strip().lower()
            if _has_for_substitute_instruction(local_text):
                for child in el.iter():
                    if child is not el and _tag(child) == "BlockAmendment":
                        return el
            if _has_trailing_insert_or_substitute_instruction(lead_in_text):
                for child in el.iter():
                    if child is not el and _tag(child) in ("BlockAmendment", "InlineAmendment"):
                        return el
            if _has_trailing_insert_or_substitute_instruction(local_text):
                siblings = list(parent)
                try:
                    idx = siblings.index(el)
                except ValueError:
                    idx = -1
                if idx >= 0:
                    for sibling in siblings[idx + 1 :]:
                        sibling_tag = _tag(sibling)
                        if sibling_tag in ("BlockAmendment", "InlineAmendment"):
                            return sibling
                        if sibling_tag in {
                            "P1",
                            "P2",
                            "P3",
                            "P4",
                            "P5",
                            "P1group",
                            "Pblock",
                            "Section",
                            "Schedule",
                            "Part",
                            "Chapter",
                            "Article",
                            "Rule",
                            "Subsection",
                        }:
                            break

    for child in el.iter():
        if child is el:
            continue
        if _tag(child) == "BlockAmendment":
            lead_in_text = _instruction_text_before_amendment_container(el) or _instruction_text_before_amendment_container(child)
            if _has_block_amendment_anchor_instruction(lead_in_text):
                return el
        if _tag(child) == "BlockAmendment":
            return child

    return el


def extract_provision_element(
    affecting_act_xml: Path,
    provision_ref: str,
) -> ET._Element | None:
    """Extract the provision element from an affecting act's XML."""
    if not affecting_act_xml.exists():
        return None
    try:
        root = ET.parse(affecting_act_xml).getroot()
    except ET.ParseError as exc:
        print(f"  WARN: XML parse error for {affecting_act_xml}: {exc}")
        return None
    parent_map, exact_id_map, sequence_map = _build_extraction_context(root)

    return _extract_provision_element_from_root(
        root,
        provision_ref,
        parent_map=parent_map,
        exact_id_map=exact_id_map,
        sequence_map=sequence_map,
    )


def _extract_provision_element_from_root(
    root: ET._Element,
    provision_ref: str,
    *,
    parent_map: Mapping[ET._Element, ET._Element] | None = None,
    exact_id_map: dict[str, ET._Element] | None = None,
    sequence_map: dict[tuple[str, ...], ET._Element] | None = None,
) -> ET._Element | None:
    if parent_map is None or exact_id_map is None or sequence_map is None:
        parent_map, exact_id_map, sequence_map = _build_extraction_context(root)

    norm_full = _norm_prov_ref(provision_ref)
    path = _parse_ref(provision_ref)
    if not path:
        return None
    target_sequence = _get_ref_sequence(path)

    exact_match = exact_id_map.get(norm_full)
    if exact_match is not None:
        return _select_extracted_match(exact_match, parent_map)
    if target_sequence:
        seq_match = sequence_map.get(target_sequence)
        # ``rule`` is a UK drafting label, but the official XML vocabulary
        # commonly records the same provision under ``article-*`` eIds.  Try
        # that one declared vocabulary alias only; a missing rule remains an
        # extraction residual rather than a live-unique fallback.
        if seq_match is None and path and path[0][0] == "rule":
            article_path = (("article", path[0][1]), *path[1:])
            seq_match = sequence_map.get(_get_ref_sequence(article_path))
        if seq_match is not None:
            return _select_extracted_match(seq_match, parent_map)

    body = None
    for el in root.iter():
        if _tag(el).lower() == "body":
            body = el
            break
    search_root = body if body is not None else root
    target_node, depth_reached = _find_provision_from_search_root(search_root, list(path))
    if target_node is not None:
        rem_tokens = [tn for _tk, tn in path[depth_reached:] if tn]
        for child in target_node.iter():
            if _tag(child) in ("BlockAmendment", "InlineAmendment"):
                if rem_tokens:
                    inner_text = _text_content(child)
                    if all(t.lower() in inner_text.lower() for t in rem_tokens):
                        return child
                else:
                    return child
        return _select_extracted_match(target_node, parent_map)
    return None


def extract_provision_element_from_bytes(
    xml_bytes: bytes,
    provision_ref: str,
    *,
    root: ET._Element | None = None,
    parent_map: Mapping[ET._Element, ET._Element] | None = None,
    exact_id_map: dict[str, ET._Element] | None = None,
    sequence_map: dict[tuple[str, ...], ET._Element] | None = None,
) -> ET._Element | None:
    """Extract a provision element from affecting act XML bytes.

    Archive-backed alternative to extract_provision_element() - accepts bytes
    directly so no temp files are needed. Delegates to the same matching logic
    once the root is parsed.
    """
    if root is None:
        try:
            root = parse_corpus_xml(xml_bytes)
        except ET.ParseError as exc:
            print(f"  WARN: XML parse error in extract_provision_element_from_bytes: {exc}")
            return None
    return _extract_provision_element_from_root(
        root,
        provision_ref,
        parent_map=parent_map,
        exact_id_map=exact_id_map,
        sequence_map=sequence_map,
    )
