"""Level-1 page-level orchestration — metadata, convergence, faithful simulacra.

Track B of the two-level PDF→IR pipeline (``notes/SOURCE_DOCUMENT_TWO_LEVEL_PIPELINE.md``
§1, §3, §5 Decisions 1/2/7/9/10). Turns a page's cold ``propose_page_struct`` read
into a faithful, immutable ``PageSimulacrum``:

* **Metadata capture** (Decision 7): each node gets deterministic ``NodeMetadata``
  (geometry band/indent/y-order from ``PageLine``, continuation cues + content
  hints as pure string fns) encoded onto ``attrs`` — an AFFORDANCE Level 2 uses,
  never authority shown to the model.
* **Recurrence pre-pass** (§4): a whole-doc cross-page band-recurrence map written
  as ``rec.band_count`` — a running-header / page-number furniture affordance.
* **Furniture kept** (§1 reversal / §4): a bare page number / recurring header is
  TAGGED ``hint.furniture`` and KEPT as a node — "this is furniture" is a
  cross-page judgment, so the DROP is Level 2's call, never Level 1's.
* **Convergence** (Decisions 2/10): round 1 cold; refine rounds ONLY if the closed
  gate fires; each round patches the model's OWN rendered reconstruction against
  the page image; terminate on empty-patch / fixpoint (SHA over the resolved
  tree) / oscillation / max_iters=4 / truncation.
* **Faithfulness** (Decision 1): ``_page_assurance`` runs before the gate; freeform
  regions are EXCLUDED from text-witness corroboration; the ``unwitnessed_content``
  tripwire caps a governed node whose text is in NEITHER the reading-order witness
  NOR a freeform region at ``UNADJUDICATED_PROPOSAL``.

The orchestration is EXPOSED (``converge_page`` / ``build_page_simulacra``); the
central integration step (Track C merge) wires ``struct_document_ingest`` to call
it — this module does NOT rewire the existing compose orchestration (scope guard).
"""
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from math import isfinite
from typing import cast
from collections.abc import Mapping, Sequence

from lawvm.core.source_document.adjudication import Adjudicator
from lawvm.core.source_document.anchors import BBox, SourceAnchor
from lawvm.core.source_document.ir import (
    AssuranceTier,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)
from lawvm.ingest.llm_backends.token_meter import meter_unit
from lawvm.ingest.metadata import NodeMetadata, encode_metadata
from lawvm.ingest.page_elements import (
    PageElements,
    PageLine,
    line_ends_terminal,
    line_has_hyphen_tail,
    line_has_section_ref,
    line_is_bare_page_number,
    line_is_caps,
    line_is_numeric_heavy,
    line_list_marker,
    line_section_number,
    line_starts_lower,
)
from lawvm.ingest.simulacrum import (
    ConvergenceInfo,
    FreeformRegion,
    PageSimulacrum,
)
from lawvm.ingest.suspect_region import (
    SuspectRegion,
    cross_reader_disagrees,
    lexical_implausibility,
)
from lawvm.ingest.struct_wire import (
    ImageElement,
    NodePatch,
    StructBuildNode,
    StructBuildResult,
    _FREEFORM_KINDS,
    _STRUCT_KINDS,
    _apply_patches,
    _parse_char_ref,
    _parse_command_line,
    _parse_line_ref,
    _resolve_freeform,
    _resolve_src_text,
    _struct_units,
    collect_node_patches,
)

# The Level-1 producer id stamped on ``prov.producer``.
_PRODUCER_ID = "vision_struct.v1"

# Convergence loop bound (Decision 10). max_iters counts REFINE rounds after the
# cold round-1 read.
MAX_CONVERGE_ITERS = 4

# Terminator-compliance floor below which the gate fires (Decision 2).
_TERMINATOR_COMPLIANCE_FLOOR = 0.98

# §8 agentic re-read: the DPI a suspect region is re-rendered + re-read at. The
# recovery lever is ISOLATION, not DPI: cropping the region into its OWN image lets
# its text command a large share of the vision encoder's fixed token grid (a glyph
# lost as a tiny fraction of the whole page is resolved once it fills a crop —
# measured on a scanned gazette, correct even at a 400 px crop). This DPI just sets
# the crop's sharpness once isolated; see ``visual.DEFAULT_REREAD_DPI``.
_REREAD_DPI = 300
# Cap the re-reads per page — output-sparsity guard (a page with a dozen garbles
# is a page-level failure, not a re-read case; the residue stays typed-suspect).
_MAX_REREADS_PER_PAGE = 8

# Default per-PDF Level-1 page concurrency (§ pipeline concurrency): each page's
# ``converge_page`` runs in its own worker so the independent per-page vision HTTP
# calls overlap and keep the GPU fed while ONE PDF is processed. Bounded — the
# vision backend serves a fixed batch of requests, so more workers than that just
# queue. Overridable per-call (``build_page_simulacra(max_workers=…)``) or by env
# (``LAWVM_INGEST_PAGE_CONCURRENCY``). Determinism is INDEPENDENT of this value:
# results are assembled strictly by page index, never by completion order.
_DEFAULT_PAGE_CONCURRENCY = int(
    os.environ.get("LAWVM_INGEST_PAGE_CONCURRENCY", "8") or "8"
)

# --------------------------------------------------------------------------- #
# Metadata capture (Decision 7) — geometry + cues + hints, deterministic.      #
# --------------------------------------------------------------------------- #


def _metadata_for_text(
    text: str,
    *,
    line: PageLine | None,
    y_order: int | None,
    band_count: int | None,
    furniture: bool,
    freeform_reason: str | None,
    converged: bool,
) -> NodeMetadata:
    """Deterministic ``NodeMetadata`` for one node — geometry + string cues + hints.

    Geometry (band/indent/col/y-order) comes from the matched ``PageLine``; the
    continuation cues + content hints are PURE string functions of ``text``; the
    ``meta.v2`` typography (font / size_class / bold / italic) rides on the matched
    ``PageLine`` (the pdfplumber char lane aligned to it), OPTIONAL — absent when
    unaligned. All affordances, never authority.
    """
    band = line.band if line is not None else None
    indent = line.indent if line is not None else None
    col = line.col if line is not None else None
    font = line.font if line is not None else None
    size_class = line.size_class if line is not None else None
    bold = line.bold if line is not None else False
    italic = line.italic if line is not None else False
    stripped = text.strip()
    return NodeMetadata(
        band=band,
        col=col,
        indent=indent,
        y_order=y_order,
        caps=line_is_caps(stripped),
        font=font,
        size_class=size_class,
        bold=bold,
        italic=italic,
        ends_terminal=line_ends_terminal(stripped),
        starts_lower=line_starts_lower(stripped),
        hyphen_tail=line_has_hyphen_tail(stripped),
        list_marker=line_list_marker(stripped),
        section_number=line_section_number(stripped),
        band_count=band_count,
        numeric=line_is_numeric_heavy(stripped),
        section_ref=line_has_section_ref(stripped),
        furniture=furniture,
        freeform_reason=freeform_reason,
        producer=_PRODUCER_ID,
        converged=converged,
    )


def _line_index_by_text(page_lines: Sequence[PageLine]) -> dict[str, PageLine]:
    """Map a page line's normalized text → its ``PageLine`` (first wins).

    Node text is span-copied from the reading-order lines, so a node's leading
    physical line matches a ``PageLine`` by text — the deterministic bridge from
    the geometry-free node text to its per-line geometry. Kept as the SECONDARY
    (fallback) bridge only; the PRIMARY bridge is the source-line index (reading
    order rank) via ``_resolve_page_line`` — see Decision 8.
    """
    out: dict[str, PageLine] = {}
    for pl in page_lines:
        key = " ".join(pl.text.split())
        if key and key not in out:
            out[key] = pl
    return out


def _normalized_leading_line(text: str) -> str:
    """The leaf's first physical line, whitespace-normalized. Empty when blank."""
    first_line = text.split("\n", 1)[0].strip() if text else ""
    return " ".join(first_line.split())


# A structural delete or a text edit that empties a leaf changes which nodes are
# text-bearing. Post-edit rank is not source identity, and text equality does not
# recognize a survivor. The binding is the source-line occurrence captured when
# the leaf was read. One delta keeps the address mapping the producer was shown.
PAGE_LINE_RANK_SHIFT_RULE_ID = "lawvm_ingest_page_line_rank_shift"
PAGE_LINE_UNBOUND_RULE_ID = "lawvm_ingest_page_line_unbound"
PAGE_LINE_BINDING_LOST_RULE_ID = "lawvm_ingest_page_line_binding_lost"
_SOURCE_INDEX_UNSET: object = object()


class PageLineRankShift(RuntimeError):
    """Strict-mode rejection of a rank that no longer names the leaf."""

    rule_id = PAGE_LINE_RANK_SHIFT_RULE_ID

    def __init__(self, findings: tuple[str, ...]) -> None:
        self.findings = findings
        super().__init__(
            f"{self.rule_id}: " + ("; ".join(findings) if findings else "rank shift")
        )


@dataclass(frozen=True, slots=True)
class _PageLineResolution:
    """A source-line binding, an explicit unbind, or a shift that attaches nothing."""

    line: PageLine | None
    finding: str | None = None
    unbound: bool = False


def _rank_shift_finding(rank: int, leaf: str, rank_line: str) -> str:
    return (
        f"rule_id={PAGE_LINE_RANK_SHIFT_RULE_ID} "
        f"rank={rank} leaf={leaf[:120]!r} rank_line={rank_line[:120]!r}"
    )


def _unbound_line_finding(rank: int, leaf: str) -> str:
    return (
        f"rule_id={PAGE_LINE_UNBOUND_RULE_ID} "
        f"rank={rank} leaf={leaf[:120]!r} source_line=unbound"
    )


def _binding_lost_finding(addressed: int, bound: int, remaining: int) -> str:
    """The producer address map and the binding list are not the same population."""
    return (
        f"rule_id={PAGE_LINE_BINDING_LOST_RULE_ID} "
        f"addressed={addressed} bindings={bound} text_leaves={remaining}"
    )


def _resolve_page_line(
    text: str,
    rank: int,
    page_lines: Sequence[PageLine],
    line_index: Mapping[str, PageLine],
    source_index: int | None | object = _SOURCE_INDEX_UNSET,
) -> _PageLineResolution:
    """Bridge a text leaf to the source line it was bound to, not to its post-edit rank.

    The cold read records a source-line occurrence per text leaf (the ``L`` ref, or
    the 1:1 occurrence when the wire cannot be aligned). A later nonempty text
    correction keeps that binding. Emptying a leaf drops it from the text-bearing
    population and does not give its source line to the next leaf. A structural
    delete removes the deleted leaf's binding and does not renumber the survivors
    onto the next source line. An insertion whose wire token is not a source line
    stays unbound: post-edit rank is not identity, and text equality does not
    claim a neighbor's line.

    ``source_index is _SOURCE_INDEX_UNSET`` is the direct-helper path that has not
    established bindings yet (suspect checks on a freshly parsed tree). It still
    refuses to retarget an in-range rank onto a different line by text equality.
    When the text matches no source line, that path keeps the rank line: a
    garbled cold leaf has no other occurrence to name. An established binding
    does not use this path, so a correction cannot inherit a neighbor's line.
    """
    leading = _normalized_leading_line(text)
    if source_index is not _SOURCE_INDEX_UNSET:
        if isinstance(source_index, int) and 0 <= source_index < len(page_lines):
            return _PageLineResolution(page_lines[source_index])
        if source_index is None:
            return _PageLineResolution(
                None, _unbound_line_finding(rank, leading), unbound=True
            )
        # A source index with no page-line geometry attaches nothing and is not a
        # shift: the lines exist, the boxes do not.
        if isinstance(source_index, int) and not page_lines:
            return _PageLineResolution(None)
        rank_key = ""
        if 0 <= rank < len(page_lines):
            rank_key = " ".join(page_lines[rank].text.split())
        return _PageLineResolution(None, _rank_shift_finding(rank, leading, rank_key))
    if 0 <= rank < len(page_lines):
        rank_line = page_lines[rank]
        rank_key = " ".join(rank_line.text.split())
        if leading == rank_key:
            return _PageLineResolution(rank_line)
        other = line_index.get(leading) if leading else None
        if other is not None and other is not rank_line:
            return _PageLineResolution(
                None, _rank_shift_finding(rank, leading, rank_key)
            )
        return _PageLineResolution(rank_line)
    return _PageLineResolution(line_index.get(leading) if leading else None)


def _source_index_for_token(src_token: str, line_count: int) -> int | None:
    """0-based source line for an ``L`` ref, or ``None`` when the token is not one."""
    char_ref = _parse_char_ref(src_token)
    if char_ref is not None:
        line_no = char_ref[0]
        if 1 <= line_no <= line_count:
            return line_no - 1
        return None
    line_ref = _parse_line_ref(src_token)
    if line_ref is not None:
        start, end = line_ref
        if 1 <= start and end <= line_count:
            return start - 1
    return None


def _text_leaf_source_indexes(
    content: str,
    lines: Sequence[str],
    images: Sequence[ImageElement] = (),
) -> tuple[int | None, ...] | None:
    """Source-line occurrence per text leaf, in the assembled tree's pre-order.

    ``None`` for the whole result means the wire could not be aligned (the caller
    falls back). ``None`` for one leaf means that leaf has no source line — an
    inline insertion — and must stay unbound. Line patches change text before
    span-copy; the ``L`` ref is still the occurrence.
    """
    image_by_index = {img.index: img for img in images}
    commands = []
    for unit, _terminated in _struct_units(content):
        cmd = _parse_command_line(unit)
        if cmd is not None:
            commands.append(cmd)
    patch_cmds = [cmd for cmd in commands if cmd.kind_token == "PATCH"]
    node_patches, line_patch_cmds, _patch_findings = collect_node_patches(patch_cmds)
    patched_lines, _line_findings, _patch_count = _apply_patches(list(lines), line_patch_cmds)

    bindings_by_id: dict[int, int | None] = {}
    parent_of: dict[int, int] = {}
    emission: list[int] = []
    payloads: set[int] = set()
    for cmd in commands:
        if cmd.kind_token == "PATCH":
            continue
        kind = _STRUCT_KINDS.get(cmd.kind_token)
        if kind is None or cmd.node_id in payloads:
            continue
        if kind in _FREEFORM_KINDS:
            _spec, literal, finding = _resolve_freeform(
                cmd.src_token, cmd.reason_token, cmd.inline_text
            )
            if finding is not None:
                continue
            payloads.add(cmd.node_id)
            parent_of[cmd.node_id] = cmd.parent_id
            emission.append(cmd.node_id)
            if literal.strip():
                bindings_by_id[cmd.node_id] = None
            continue
        if cmd.reason_token:
            continue
        text, _image, finding = _resolve_src_text(
            cmd.src_token, cmd.inline_text, patched_lines, image_by_index
        )
        if finding is not None:
            continue
        payloads.add(cmd.node_id)
        parent_of[cmd.node_id] = cmd.parent_id
        emission.append(cmd.node_id)
        if text.strip():
            if cmd.src_token == "T" or cmd.src_token.startswith("V"):
                bindings_by_id[cmd.node_id] = None
            elif _parse_line_ref(cmd.src_token) is not None or _parse_char_ref(cmd.src_token) is not None:
                bindings_by_id[cmd.node_id] = _source_index_for_token(
                    cmd.src_token, len(lines)
                )
            else:
                bindings_by_id[cmd.node_id] = None

    kids_of: dict[int, list[int]] = {}
    for nid, pid in parent_of.items():
        kids_of.setdefault(pid, []).append(nid)
    dead: set[int] = set()
    for patch in node_patches:
        if patch.kind is not None or patch.node_id not in payloads:
            continue
        stack = [patch.node_id]
        while stack:
            nid = stack.pop()
            if nid in dead:
                continue
            dead.add(nid)
            stack.extend(kids_of.get(nid, ()))
    if dead:
        emission = [nid for nid in emission if nid not in dead]
        for nid in dead:
            parent_of.pop(nid, None)
            bindings_by_id.pop(nid, None)

    alive = set(emission)
    child_ids: dict[int, list[int]] = {}
    root_ids: list[int] = []
    for nid in emission:
        parent_id = parent_of.get(nid, 0)
        if parent_id == 0 or parent_id == nid or parent_id not in alive:
            root_ids.append(nid)
        else:
            child_ids.setdefault(parent_id, []).append(nid)

    ordered: list[int | None] = []
    seen: set[int] = set()

    def _walk(nid: int) -> bool:
        if nid in seen:
            return False
        seen.add(nid)
        if nid in bindings_by_id:
            ordered.append(bindings_by_id[nid])
        for child in child_ids.get(nid, ()):
            if not _walk(child):
                return False
        return True

    for root in root_ids:
        if not _walk(root):
            return None
    if len(seen) != len(emission):
        return None
    return tuple(ordered)


def _establish_source_line_bindings(
    nodes: Sequence[StructBuildNode], page_lines: Sequence[PageLine]
) -> tuple[int | None, ...]:
    """Fallback occurrence alignment when the cold wire cannot be read.

    Exact text consumes the next unused source line in order, so repeated
    identical lines stay distinct. A 1:1 tree whose text no longer matches
    (a garbled cold leaf) keeps that occurrence. A different leaf count does
    not rank-fill: an extra leaf is an unbound insertion.
    """
    leaves = _text_leaves_in_order(nodes)
    keys = [" ".join(line.text.split()) for line in page_lines]
    bindings: list[int | None] = []
    cursor = 0
    for _path, node in leaves:
        leading = _normalized_leading_line(node.text or "")
        found = None
        if leading:
            for index in range(cursor, len(keys)):
                if keys[index] == leading:
                    found = index
                    break
        if found is None:
            bindings.append(None)
        else:
            bindings.append(found)
            cursor = found + 1
    if len(leaves) == len(page_lines) and all(
        binding is None or binding == index for index, binding in enumerate(bindings)
    ):
        bindings = [
            index if binding is None else binding
            for index, binding in enumerate(bindings)
        ]
    return tuple(bindings)


def _image_elements(page_elements: PageElements) -> tuple[ImageElement, ...]:
    images = getattr(page_elements, "images", ())
    out: list[ImageElement] = []
    for image in images:
        element = getattr(image, "element", image)
        if isinstance(element, ImageElement):
            out.append(element)
    return tuple(out)


def _bindings_for_cold_read(
    nodes: Sequence[StructBuildNode],
    page_elements: PageElements,
    cold_wire: str,
) -> list[int | None]:
    wired = _text_leaf_source_indexes(
        cold_wire, page_elements.lines, _image_elements(page_elements)
    )
    leaf_count = len(_text_leaves_in_order(nodes))
    # An ``L`` ref is an established occurrence. A wire with none (every leaf is
    # inline text) has not declared insertions; the occurrence fallback applies.
    if (
        wired is not None
        and len(wired) == leaf_count
        and any(index is not None for index in wired)
    ):
        return list(wired)
    return list(_establish_source_line_bindings(nodes, page_elements.page_lines))


# --------------------------------------------------------------------------- #
# Recurrence pre-pass (§4) — cross-page band recurrence, computed once.        #
# --------------------------------------------------------------------------- #


def band_recurrence_map(pages: Sequence[PageElements]) -> dict[str, int]:
    """Whole-doc cross-page recurrence of a ``(band, normalized-text)`` line (§4).

    A line's text recurring at the SAME margin band across pages is a running
    header / footer / page-number FURNITURE affordance (``rec.band_count``). Bare
    page numbers are counted by band alone (the digit varies per page) so a
    ``12 / 13 / 14`` footer still recurs. Computed ONCE as shared context; the
    model confirms furniture across pages, never obeys the count.
    """
    counts: dict[str, int] = {}
    for pe in pages:
        seen_on_page: set = set()
        for pl in pe.page_lines:
            if pl.band is None:
                continue
            if line_is_bare_page_number(pl.text):
                key = f"{pl.band}\x00#pageno"
            else:
                key = f"{pl.band}\x00{' '.join(pl.text.split())}"
            if key in seen_on_page:
                continue
            seen_on_page.add(key)
            counts[key] = counts.get(key, 0) + 1
    return counts


def _recurrence_key(text: str, line: PageLine | None) -> str | None:
    if line is None or line.band is None:
        return None
    if line_is_bare_page_number(line.text):
        return f"{line.band}\x00#pageno"
    return f"{line.band}\x00{' '.join(text.split())}"


# --------------------------------------------------------------------------- #
# Furniture hint (§1/§4) — bare page number OR recurring header, KEPT.         #
# --------------------------------------------------------------------------- #


def _is_furniture_candidate(
    text: str, line: PageLine | None, band_count: int | None, page_count: int
) -> bool:
    """Is this node a likely-furniture candidate (KEPT, tagged ``hint.furniture``)?

    Two deterministic affordances: a bare page number in a margin band, OR a line
    recurring at the same band on >= half the document's pages (>=2). A pure
    candidate — Level 2 confirms and DROPS; Level 1 only tags + keeps.
    """
    if line is None or line.band is None or line.band == "body":
        return False
    if line_is_bare_page_number(line.text):
        return True
    if band_count is not None and band_count >= 2 and band_count * 2 >= page_count:
        return True
    return False


# --------------------------------------------------------------------------- #
# Convergence (Decisions 2 / 10) — gate + patch-to-fixpoint refine loop.       #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ConvergedPage:
    """Result of ``converge_page``: the resolved forest + convergence + freeform + assurance."""

    nodes: tuple[StructBuildNode, ...]
    convergence: ConvergenceInfo
    freeform: tuple[FreeformRegion, ...]
    assurance: AssuranceTier
    raw_wire_digests: tuple[str, ...]
    # One source-line occurrence per text leaf. ``None`` at an entry is an
    # explicit unbind. ``None`` for the whole field means this tree has no
    # source-line identity (a stitched region read).
    source_line_bindings: tuple[int | None, ...] | None = None


def _resolved_tree_hash(nodes: Sequence[StructBuildNode]) -> str:
    """SHA-256 over the canonical RESOLVED forest (Decision 10 fixpoint key).

    Hashes kind + text + freeform + image-digest + child structure — NOT the raw
    wire (two wires that resolve to the same tree are the same fixpoint)."""
    h = hashlib.sha256()

    def _walk(n: StructBuildNode) -> None:
        h.update(n.kind.value.encode("utf-8"))
        h.update(b"\x00")
        h.update(n.text.encode("utf-8"))
        h.update(b"\x00")
        if n.freeform is not None:
            h.update(f"{n.freeform.bbox}|{n.freeform.reason}".encode())
        if n.image is not None:
            h.update(n.image.digest.encode("utf-8"))
        h.update(b"\x01")  # open children
        for c in n.children:
            _walk(c)
        h.update(b"\x02")  # close children

    for n in nodes:
        _walk(n)
    return h.hexdigest()


def _text_leaf_paths(nodes: Sequence[StructBuildNode]) -> list[tuple[int, ...]]:
    """Pre-order paths of the text-bearing leaves — the PATCH address space.

    Mirrors ``render_simulacrum_as_numbered_lines``: one entry per text-bearing
    node in pre-order. The refine round's numbered lines are 1:1 with these paths,
    so a PATCH on line N rewrites the node at path[N-1]."""
    paths: list[tuple[int, ...]] = []

    def _walk(n: StructBuildNode, path: tuple[int, ...]) -> None:
        if n.text.strip():
            paths.append(path)
        for i, c in enumerate(n.children):
            _walk(c, path + (i,))

    for i, n in enumerate(nodes):
        _walk(n, (i,))
    return paths


def _node_at(nodes: Sequence[StructBuildNode], path: tuple[int, ...]) -> StructBuildNode:
    node = nodes[path[0]]
    for idx in path[1:]:
        node = node.children[idx]
    return node


def _rewrite_text_at(
    nodes: tuple[StructBuildNode, ...],
    replacements: Mapping[tuple[int, ...], str],
) -> tuple[StructBuildNode, ...]:
    """Return a new forest with text-leaf substitutions applied (text-PATCH only).

    Only ``.text`` changes here — the tree SHAPE is invariant. Structural change
    (delete/relabel, milestone 2) is applied SEPARATELY by
    ``_apply_structural_patches`` AFTER this, so the text delta always addresses a
    stable line-index space within one round."""

    def _walk(n: StructBuildNode, path: tuple[int, ...]) -> StructBuildNode:
        new_text = replacements.get(path, n.text)
        children = tuple(_walk(c, path + (i,)) for i, c in enumerate(n.children))
        if new_text == n.text and children == n.children:
            return n
        return StructBuildNode(
            kind=n.kind, text=new_text, image=n.image, freeform=n.freeform, children=children
        )

    return tuple(_walk(n, (i,)) for i, n in enumerate(nodes))


def _numbered_lines_for_paths(
    nodes: Sequence[StructBuildNode], paths: Sequence[tuple[int, ...]]
) -> list[str]:
    """The text-leaf lines for one captured address mapping — the PATCH targets."""
    return [" ".join(_node_at(nodes, path).text.split("\n")) for path in paths]


def _apply_structural_patches(
    nodes: tuple[StructBuildNode, ...],
    node_patches: Sequence[NodePatch],
    paths: Sequence[tuple[int, ...]],
) -> tuple[tuple[StructBuildNode, ...], int, tuple[str, ...]]:
    """Apply node-addressed structural PATCHes → (new forest, count, findings).

    Milestone-2 structural PATCH in the converge refine loop (§5 Decision 1): the
    address ``N<id>`` is the 1-based text-leaf LINE index (1:1 with the numbered
    lines the model just patched, ``render_simulacrum_as_numbered_lines``). A
    delete drops the addressed node + its whole subtree; a relabel swaps its kind.
    A delete/relabel RENUMBERS the rendered lines the NEXT round patches against —
    the second oscillation axis (Decision 10); the resolved-tree hash already
    covers structural change, so the caller's oscillation guard handles it.

    ``paths`` is the address mapping presented to the producer for this delta.
    A text edit that empties a leaf changes text-bearing membership but must not
    recompute these addresses: ``N3`` still names the third line the producer saw.

    Deletes are resolved to STABLE node identities (by their pre-op path) before
    any mutation, so multiple ops in one round never trip over each other's
    renumbering; relabels are then applied by path. A line index that doesn't
    resolve is skipped and returned as a finding on THIS path — the refine loop
    does not otherwise see the upstream struct-wire finding list.
    """
    delete_paths: set[tuple[int, ...]] = set()
    relabel_by_path: dict[tuple[int, ...], SourceDocumentNodeKind] = {}
    dropped: list[str] = []
    applied = 0
    for patch in node_patches:
        idx = patch.node_id - 1  # N<id> is the 1-based text-leaf line index
        if not (0 <= idx < len(paths)):
            dropped.append(
                f"node PATCH N{patch.node_id} dropped "
                f"(line index out of range; leaves={len(paths)})"
            )
            continue
        path = paths[idx]
        if patch.kind is None:
            delete_paths.add(path)
            applied += 1
        else:
            relabel_by_path[path] = patch.kind
            applied += 1

    def _rebuild(
        n: StructBuildNode, path: tuple[int, ...]
    ) -> StructBuildNode | None:
        # A deleted node (or one under a deleted ancestor) collapses to None; its
        # whole subtree goes with it.
        if path in delete_paths:
            return None
        children: list[StructBuildNode] = []
        for i, c in enumerate(n.children):
            kid = _rebuild(c, path + (i,))
            if kid is not None:
                children.append(kid)
        kind = relabel_by_path.get(path, n.kind)
        new_children = tuple(children)
        if kind == n.kind and new_children == n.children:
            return n
        return StructBuildNode(
            kind=kind, text=n.text, image=n.image, freeform=n.freeform, children=new_children
        )

    new_roots: list[StructBuildNode] = []
    for i, n in enumerate(nodes):
        kid = _rebuild(n, (i,))
        if kid is not None:
            new_roots.append(kid)
    return tuple(new_roots), applied, tuple(dropped)


def _delete_paths_for(
    paths: Sequence[tuple[int, ...]], node_patches: Sequence[NodePatch]
) -> set[tuple[int, ...]]:
    """Producer-addressed paths a structural delete removes. Relabels stay."""
    deleted: set[tuple[int, ...]] = set()
    for patch in node_patches:
        index = patch.node_id - 1
        if patch.kind is None and 0 <= index < len(paths):
            deleted.add(paths[index])
    return deleted


def _path_removed(path: tuple[int, ...], delete_paths: set[tuple[int, ...]]) -> bool:
    return any(path[:depth] in delete_paths for depth in range(1, len(path) + 1))


def _retain_source_bindings(
    nodes: Sequence[StructBuildNode],
    bindings: list[int | None],
    pre_paths: Sequence[tuple[int, ...]],
    node_patches: Sequence[NodePatch],
) -> None:
    """Keep survivors on the source lines of the producer address map.

    ``pre_paths`` is that map for the whole delta, in text-bearing order, and
    ``bindings`` is parallel to it. A structural delete drops the deleted leaf.
    A text edit that leaves no text drops that leaf from the text-bearing
    population the same way, so later leaves do not slide onto its source line.
    A nonempty correction keeps the binding it arrived with. The caller only
    invokes this when the two lists are the same population.
    """
    delete_paths = _delete_paths_for(pre_paths, node_patches)
    kept: list[int | None] = []
    for path, binding in zip(pre_paths, bindings, strict=True):
        if _path_removed(path, delete_paths):
            continue
        if not (_node_at(nodes, path).text or "").strip():
            continue
        kept.append(binding)
    bindings[:] = kept


def _apply_delta_wire(
    nodes: tuple[StructBuildNode, ...],
    delta_wire: str,
    bindings: list[int | None] | None = None,
) -> tuple[tuple[StructBuildNode, ...], int, tuple[str, ...]]:
    """Parse a refine round's PATCH-delta wire and apply it → (new forest, patch count).

    The delta wire's PATCH commands address the CURRENT numbered lines (1:1 with
    the text-leaf pre-order). Two op families share the ``PATCH`` command:

    * ``L<n>`` / ``L<n>.a-b`` — a TEXT delta (reuses ``_apply_patches`` verbatim,
      Decision 1's single-line no-shift invariant), mapped back onto the leaves;
    * ``N<id>`` — a STRUCTURAL delta (milestone 2): delete node ``<id>`` + subtree
      (empty inline) or relabel its kind. Applied AFTER the text delta. Both
      families address the text-leaf mapping captured before either edit: emptying
      a line changes text-bearing membership but does not renumber this delta.
      The structural delta renumbers the tree for the NEXT round — the
      resolved-tree hash covers it, Decision 10.

    Count = text patches + structural ops applied (both drive convergence).
    The third value is every struct-wire finding from this delta, including an
    out-of-range ``N<id>`` dropped here and a binding that cannot be preserved.
    The caller keeps that tuple; it is not discarded on the refine path."""
    patch_cmds = []
    findings: list[str] = []
    for unit, _terminated in _struct_units(delta_wire):
        cmd = _parse_command_line(unit)
        if cmd is not None and cmd.kind_token.upper() == "PATCH":
            patch_cmds.append(cmd)
    node_patches, line_patch_cmds, node_findings = collect_node_patches(patch_cmds)
    findings.extend(node_findings)

    # One address mapping for the whole delta — the lines the producer just saw.
    paths = _text_leaf_paths(nodes)
    lines = _numbered_lines_for_paths(nodes, paths)
    patched, text_findings, text_count = _apply_patches(lines, line_patch_cmds)
    findings.extend(text_findings)
    if text_count:
        replacements = {
            paths[i]: patched[i]
            for i in range(min(len(paths), len(patched)))
            if patched[i] != lines[i]
        }
        nodes = _rewrite_text_at(nodes, replacements)

    # Bindings follow text-bearing membership, not only structural deletes.
    # A list that is not the producer map cannot be realigned onto a neighbor.
    binding_count = len(bindings) if bindings is not None else 0
    misaligned = bindings is not None and binding_count != len(paths)
    if bindings is not None and not misaligned:
        _retain_source_bindings(nodes, bindings, paths, node_patches)

    struct_count = 0
    if node_patches:
        nodes, struct_count, struct_findings = _apply_structural_patches(
            nodes, node_patches, paths
        )
        findings.extend(struct_findings)
    if bindings is not None:
        remaining = _text_leaf_paths(nodes)
        if misaligned or len(bindings) != len(remaining):
            # The leaf stays. Its crop does not: another line's box is not a binding.
            bindings[:] = [None] * len(remaining)
            findings.append(
                _binding_lost_finding(len(paths), binding_count, len(remaining))
            )
    return nodes, text_count + struct_count, tuple(findings)


def _freeform_index(nodes: Sequence[StructBuildNode]) -> tuple[FreeformRegion, ...]:
    """Index every MATH / VERBATIM region in the resolved forest as a ``FreeformRegion``."""
    out: list[FreeformRegion] = []

    def _walk(n: StructBuildNode, path: tuple[int, ...]) -> None:
        if n.freeform is not None and n.kind in (
            SourceDocumentNodeKind.MATH_REGION,
            SourceDocumentNodeKind.VERBATIM_REGION,
        ):
            x0, y0, x1, y1 = n.freeform.bbox
            out.append(
                FreeformRegion(
                    node_path=path,
                    kind="math" if n.kind is SourceDocumentNodeKind.MATH_REGION else "verbatim",
                    reason=n.freeform.reason,
                    bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1),
                )
            )
        for i, c in enumerate(n.children):
            _walk(c, path + (i,))

    for i, n in enumerate(nodes):
        _walk(n, (i,))
    return tuple(out)


def _struct_text_of(node: StructBuildNode) -> str:
    parts = [node.text] if node.text else []
    for c in node.children:
        t = _struct_text_of(c)
        if t:
            parts.append(t)
    return "\n".join(parts)


def _gate_reasons(
    build,
    assurance: AssuranceTier,
    freeform: Sequence[FreeformRegion],
    reading_order_text: str,
    suspects: Sequence[SuspectRegion] = (),
) -> tuple[str, ...]:
    """The Decision-2 closed trigger set fired on the cold round-1 artifacts.

    Clean pages fire NOTHING → single-pass. Any of: >=1 freeform region; any
    build findings; patches_applied>0 (text OR structural node PATCH); terminator
    compliance <0.98; SINGLE_WITNESS DESPITE a non-empty reading-order witness;
    >=1 deterministic suspect region (§8 — a confidently-garbled read that looks
    clean, so NONE of the other signals fire; this admits the page to the re-read
    pass); (truncation is handled by the caller, which passes a ``truncated``
    reason)."""
    reasons: list[str] = []
    if freeform:
        reasons.append("freeform_region")
    if build.findings:
        reasons.append("findings")
    if build.patches_applied > 0 or getattr(build, "node_patches_applied", 0) > 0:
        reasons.append("patches_applied")
    total = build.total_command_lines
    if total and (build.terminated_command_lines / total) < _TERMINATOR_COMPLIANCE_FLOOR:
        reasons.append("terminator_below_floor")
    if assurance is AssuranceTier.SINGLE_WITNESS and reading_order_text.strip():
        reasons.append("single_witness_with_witness")
    if suspects:
        reasons.append("suspect_region")
    return tuple(reasons)


# --------------------------------------------------------------------------- #
# §8 Level-1 agentic re-read — deterministic suspect surfacing + gated re-read. #
# --------------------------------------------------------------------------- #


def _text_leaves_in_order(
    nodes: Sequence[StructBuildNode],
) -> list[tuple[tuple[int, ...], StructBuildNode]]:
    """Pre-order (path, node) of every text-bearing leaf — the reading-order rank.

    Same order + count as ``render_simulacrum_as_numbered_lines`` / the page's
    reading-order ``page_lines`` when the read is faithful, so the Nth text leaf
    aligns to the Nth page line positionally (the bridge that survives a GARBLED
    leaf whose text no longer matches any page line by string)."""
    out: list[tuple[tuple[int, ...], StructBuildNode]] = []

    def _walk(n: StructBuildNode, path: tuple[int, ...]) -> None:
        if (n.text or "").strip():
            out.append((path, n))
        for i, c in enumerate(n.children):
            _walk(c, path + (i,))

    for i, n in enumerate(nodes):
        _walk(n, (i,))
    return out


def _detect_suspects(
    nodes: Sequence[StructBuildNode],
    page_elements: PageElements,
    bindings: Sequence[int | None] | None = None,
) -> tuple[SuspectRegion, ...]:
    """Surface deterministic re-read candidates over the resolved text leaves (§8).

    For each text-bearing leaf (skipping freeform / image regions — those already
    have a faithful home): fire the PRIMARY cross-reader-disagreement signal (the
    pdfium text layer over the leaf's region is an INDEPENDENT read) and the
    SECONDARY lexical-implausibility signals. A leaf with NO fired signal is not a
    suspect (clean pages → zero suspects → zero re-reads). SURFACES only — never
    edits.

    The leaf is aligned to its ``PageLine`` FIRST by text (the span-copy bridge),
    and — crucially for a GARBLED leaf whose text no longer matches any line — by
    reading-order RANK as a fallback (the Nth text leaf ↔ the Nth reading-order
    line). The matched line yields both the leaf's bbox (for the crop) and the
    independent pdfium read of the region (for cross-reader disagreement)."""
    line_index = _line_index_by_text(page_elements.page_lines)
    page_lines = page_elements.page_lines
    leaves = _text_leaves_in_order(nodes)
    out: list[SuspectRegion] = []

    for rank, (path, n) in enumerate(leaves):
        is_special = n.kind in (
            SourceDocumentNodeKind.MATH_REGION,
            SourceDocumentNodeKind.VERBATIM_REGION,
            SourceDocumentNodeKind.IMAGE_REGION,
        )
        text = n.text or ""
        if not text.strip() or is_special:
            continue
        # Established source-line occurrence when the converge loop has one.
        # Post-edit rank is not that identity: a delete must not point this leaf
        # at the removed line's box.
        source_index: int | None | object = _SOURCE_INDEX_UNSET
        if bindings is not None and rank < len(bindings):
            source_index = bindings[rank]
        page_line = _resolve_page_line(
            text, rank, page_lines, line_index, source_index
        ).line
        bbox = page_line.bbox if page_line is not None else None
        # Independent read of the region: the pdfium line at this rank/region.
        # A shifted rank contributes neither bbox nor text (that would re-read
        # the deleted line into the survivor).
        independent = page_line.text if page_line is not None else ""
        signals: list[str] = []
        cross: str | None = None
        if cross_reader_disagrees(text, independent):
            signals.append("cross_reader_disagreement")
            cross = independent
        signals.extend(lexical_implausibility(text))
        if signals:
            out.append(
                SuspectRegion(
                    node_path=path,
                    bbox=bbox,
                    vision_text=text,
                    signals=tuple(signals),
                    cross_reader=cross,
                )
            )
    return tuple(out)


def _line_binding_findings(
    nodes: Sequence[StructBuildNode],
    page_elements: PageElements,
    page_num: int,
    bindings: Sequence[int | None] | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """``(rank-shift findings, explicit-unbound findings)`` for the final leaves.

    A correction that still carries its source line is neither. An insertion
    with no source line is unbound and does not take the rank line. Rank-shift
    is only an identity that does not name a source line.
    """
    line_index = _line_index_by_text(page_elements.page_lines)
    page_lines = page_elements.page_lines
    shifts: list[str] = []
    unbound: list[str] = []
    for rank, (_path, node) in enumerate(_text_leaves_in_order(nodes)):
        text = node.text or ""
        if not text.strip():
            continue
        source_index: int | None | object = _SOURCE_INDEX_UNSET
        if bindings is not None and rank < len(bindings):
            source_index = bindings[rank]
        resolution = _resolve_page_line(text, rank, page_lines, line_index, source_index)
        if resolution.finding is None:
            continue
        prefixed = f"page={page_num} {resolution.finding}"
        if resolution.unbound:
            unbound.append(prefixed)
        else:
            shifts.append(prefixed)
    return tuple(shifts), tuple(unbound)


def _apply_rereads(
    vision,
    manifestation,
    page_num: int,
    nodes: tuple[StructBuildNode, ...],
    suspects: Sequence[SuspectRegion],
) -> tuple[tuple[StructBuildNode, ...], int]:
    """Re-read each suspect region and replace its leaf iff ≥2 independent reads AGREE.

    For each suspect with a renderable bbox: render a high-DPI crop + re-read JUST
    that region (``vision.reread_region``). Apply the re-read through the EXISTING
    text-leaf substitution (``_rewrite_text_at``) — the same mechanism a text
    PATCH rides — ONLY when the fresh re-read AGREES with the INDEPENDENT cross-reader
    that flagged the disagreement (a ≥2-independent corroboration). A re-read that merely
    looks *more plausible* than the incumbent is a SINGLE reader's opinion: it may propose
    / escalate but NEVER certifies a substitution on its own (the ≥2-independent repair
    rule lives in ``text_layer_repair``; the re-read is never authority, only a gated
    candidate). Truncation / render failure on one region is skipped (typed-suspect
    residue), never sinks the page. Returns ``(new_nodes, applied_count)``."""
    from lawvm.ingest.llm_backends.vision_producer import (
        VisionProducerFailure,
        VisionProducerTruncated,
    )
    from lawvm.ingest.suspect_region import _token_agreement

    replacements: dict[tuple[int, ...], str] = {}
    applied = 0
    for suspect in suspects[:_MAX_REREADS_PER_PAGE]:
        if suspect.bbox is None:
            continue  # un-renderable region — recorded suspect, no crop possible
        try:
            reread = vision.reread_region(
                manifestation,
                page_num,
                suspect.bbox,
                suspect.vision_text,
                dpi=_REREAD_DPI,
            )
        except (VisionProducerTruncated, VisionProducerFailure):
            continue  # this region stays a typed suspect; the rest proceed
        if not reread or reread == suspect.vision_text:
            continue  # model kept the incumbent (empty) or produced no change
        # Gate: certify a substitution ONLY on ≥2-independent agreement — the fresh
        # re-read AGREES with the independent cross-reader that flagged the disagreement.
        # Single-reader "more plausible" is a proposal, not a certification, so it never
        # applies here (the un-corroborated suspect stays typed residue / escalates).
        agrees_reader = (
            suspect.cross_reader is not None
            and _token_agreement(reread, suspect.cross_reader) >= 0.6
        )
        if agrees_reader:
            replacements[suspect.node_path] = reread
            applied += 1
    if not replacements:
        return nodes, 0
    return _rewrite_text_at(nodes, replacements), applied


def _cold_read_ladder(appraisal: object, requested_leaf_mode: str) -> tuple[str, ...]:
    """The ordered cold-read rungs for a page, routed from its appraisal.

    The static ``patch`` default is dead (it silently empties dense pages — the
    controller, not a fixed assumption, chooses the mode). With no appraisal (a
    minimal/fake vision producer) the legacy single read stands. Otherwise: route the
    first rung from the appraisal — untrustworthy lines ⇒ transcribe from the image
    (``inline``), else reference the lines (``span``); an explicit ``span``/``inline``
    request (the A/B-fair modalities) is honoured. Then the ladder the reader climbs
    ONLY on a degenerate (empty) read: route → retry-identical (the MTP decoder is
    nondeterministic, so the cheapest rung is the same call again) → switch mode."""
    if appraisal is None:
        return (requested_leaf_mode,)
    if requested_leaf_mode in ("span", "inline"):
        first = requested_leaf_mode
    else:
        first = "span" if getattr(appraisal, "lines_trustworthy", True) else "inline"
    other = "inline" if first == "span" else "span"
    return (first, first, other)


def _is_degenerate_read(appraisal: object, reconstructed: str) -> bool:
    """A read the appraisal KNOWS is wrong: it saw content but the model returned no
    text-bearing structure (the intermittent empty completion). Non-circular because
    the appraisal is an independent image-first call — this is the signal that makes
    an empty structural read a retry trigger instead of a silently-cached blank."""
    return (
        appraisal is not None
        and getattr(appraisal, "has_content", False)
        and not reconstructed.strip()
    )


# §9 region-decomposition (region-subdivide as a ladder rung). When a whole-page
# cold read TRUNCATES (too dense for the token budget), the whole-page read is the
# coarsest — and lossiest — tiling; subdividing the page into a small number of
# geometric regions and reading each on its OWN crop is more faithful (§9). Bound
# the region count so a page that is STILL too dense per region is typed truncated,
# never subdivided into an unbounded fan-out.
_MAX_SUBDIVIDE_REGIONS = 8
# The DPI a region crop is read at — the same zoom the §8 re-read uses. What matters
# is that a region crop concentrates the encoder's fixed token grid on a SMALLER area
# (isolation), so its text is transcribed faithfully; the DPI just sets crop sharpness.
_SUBDIVIDE_DPI = _REREAD_DPI

# --------------------------------------------------------------------------- #
# Batched "thumbnail + tiles" scanned-page read (§9, SOTA high-res-VLM path).   #
# --------------------------------------------------------------------------- #
#
# The per-region subdivide reads each region on its OWN request — correct, but it
# re-sends the system prompt + an image N times (input tokens ≈ N× a single read).
# The batched path sends ONE request carrying a low-res whole-page THUMBNAIL (global
# context + reading order, cheap) plus the high-res region TILES (each isolated so
# its glyphs command the encoder grid), and parses the per-region transcriptions
# back by their ``I{N}`` label. ONE system-prompt overhead + one round-trip + one
# failure roll on the flaky backend, at a fraction of the input tokens — while
# KEEPING the isolation that recovers small glyphs. Gated to the scanned residual;
# the per-region path stays the fallback (a producer without ``read_page_tiled``, a
# truncated batch, or ``LAWVM_INGEST_TILED_READ=0`` all route to it).
_TILED_READ_ENABLED = (os.environ.get("LAWVM_INGEST_TILED_READ", "1") or "1") != "0"
# Whole-page thumbnail render scale (≈0.5 ⇒ ~36 DPI on an A4 gazette) — smallest
# that still conveys reading order / layout; the crops carry the readable pixels.
_TILED_THUMBNAIL_SCALE = float(
    os.environ.get("LAWVM_INGEST_TILED_THUMB_SCALE", "0.5") or "0.5"
)
# Per-tile crop DPI (isolation, not DPI, is the fidelity lever — see _SUBDIVIDE_DPI).
_TILED_CROP_DPI = _REREAD_DPI
# Chunk threshold: at most this many tiles per batched request. Beyond it the crops
# are split across several batched requests (each still one shared prompt) so one
# request never exceeds the backend's context / pixel budget.
_TILED_MAX_TILES = _MAX_SUBDIVIDE_REGIONS


def _union_bbox(lines: Sequence[PageLine]) -> BBox | None:
    """The union bbox of a group of page lines (None when none carry geometry)."""
    boxes = [pl.bbox for pl in lines if pl.bbox is not None]
    if not boxes:
        return None
    return BBox(
        x0=min(b.x0 for b in boxes),
        y0=min(b.y0 for b in boxes),
        x1=max(b.x1 for b in boxes),
        y1=max(b.y1 for b in boxes),
    )


def _split_contiguous(
    seq: Sequence[PageLine], k: int
) -> list[Sequence[PageLine]]:
    """Split a reading-ordered line sequence into ``k`` near-equal contiguous chunks."""
    n = len(seq)
    k = max(1, min(k, n))
    size = -(-n // k)  # ceil division → chunks of size, last shorter
    return [seq[i : i + size] for i in range(0, n, size)]


def _propose_regions(
    page_elements: PageElements, max_regions: int
) -> tuple[tuple[BBox, int], ...]:
    """Deterministic geometric read regions for a truncated page (§9).

    Subdivides by COLUMN (``geom.col``, left→right) then by vertical BAND within a
    column (contiguous reading-order chunks, top→bottom). Region count is bounded by
    ``max_regions`` (bands-per-column budget = ``max_regions // n_columns``), so a
    dense single-column page is sliced vertically and a multi-column page is split by
    column first. Returns ``(bbox, expected_line_count)`` pairs in the deterministic
    (column, band, y) reading order — NEVER completion order. Empty when the page has
    no usable geometry or cannot be split into >= 2 regions (→ the caller types the
    page truncated rather than pretend-subdivide)."""
    geo = [pl for pl in page_elements.page_lines if pl.bbox is not None]
    if len(geo) < 2:
        return ()
    # Columns: distinct ``col`` values (None → a single implicit column), ordered
    # left→right by their leftmost edge (a deterministic reading order for columns).
    cols: dict[int, list[PageLine]] = {}
    for pl in geo:
        cols.setdefault(pl.col if pl.col is not None else 0, []).append(pl)
    # Every ``pl`` here has a non-None bbox (``geo`` was filtered above); the min/sort
    # keys read ``bbox`` fields directly (ty can't narrow across the comprehension).
    col_keys = sorted(
        cols, key=lambda c: min(pl.bbox.x0 for pl in cols[c] if pl.bbox is not None)
    )
    n_cols = len(col_keys)
    bands_per_col = max(1, max_regions // n_cols)
    regions: list[tuple[tuple[int, int], BBox, int]] = []
    for ci, ck in enumerate(col_keys):
        # Reading order within a column: top→bottom (descending y), then left edge,
        # then the extractor's own y_order as a stable tiebreak.
        col_lines = sorted(
            cols[ck],
            key=lambda pl: (
                (-pl.bbox.y1, pl.bbox.x0, pl.y_order)
                if pl.bbox is not None
                else (0.0, 0.0, pl.y_order)
            ),
        )
        for bi, chunk in enumerate(_split_contiguous(col_lines, bands_per_col)):
            bbox = _union_bbox(chunk)
            if bbox is None or not chunk:
                continue
            regions.append(((ci, bi), bbox, len(chunk)))
    if len(regions) < 2:
        return ()
    regions.sort(key=lambda r: r[0])  # (column, band) — deterministic reading order
    return tuple((bbox, n) for _key, bbox, n in regions)


def _read_regions_for(
    manifestation,
    page_num: int,
    page_elements: PageElements,
    max_regions: int,
) -> tuple[tuple[BBox, int], ...]:
    """The read regions for a page (§9), shared by the per-region + batched readers.

    Prefers the pdfium text-layer GEOMETRY (``_propose_regions`` — column → band); a
    genuinely SCANNED page has none, so it falls back to the page-IMAGE segmentation
    (``visual.segment_page_regions`` — recursive XY-cut over the ink projection).
    Empty when the page has no usable geometry AND cannot be image-segmented."""
    regions = _propose_regions(page_elements, max_regions)
    if not regions:
        # No pdfium text-layer geometry (a genuinely SCANNED page) — derive the read
        # regions from the page IMAGE instead (recursive XY-cut over the ink
        # projection), so the scanned residual can subdivide too. Empty when the
        # image cannot be segmented, and the caller then types the page truncated.
        from lawvm.ingest.visual import segment_page_regions

        regions = segment_page_regions(manifestation, page_num)
    return regions


def _region_unreadable_finding(page_num: int, bbox: object) -> str:
    """Named residual for a region crop that came back empty or UNREADABLE."""
    if isinstance(bbox, BBox):
        token = f"{bbox.x0},{bbox.y0},{bbox.x1},{bbox.y1}"
    elif isinstance(bbox, tuple) and len(bbox) == 4:
        token = ",".join(str(part) for part in bbox)
    else:
        token = "unknown"
    return (
        f"region_unreadable page={page_num} bbox={token} "
        "reason=empty_or_unreadable"
    )


def _subdivide_page_read(
    vision,
    manifestation,
    page_num: int,
    page_elements: PageElements,
    *,
    max_regions: int = _MAX_SUBDIVIDE_REGIONS,
    dpi: int = _SUBDIVIDE_DPI,
) -> tuple[tuple[StructBuildNode, ...], int, bool, tuple[str, ...]]:
    """Read a truncated page region-by-region and stitch the trees.

    Returns ``(nodes, regions_read, complete, findings)``.

    §9: the whole-page read truncated (dropped the page tail), so read each geometric
    region on its OWN crop via the EXISTING cold region reader
    (``vision.read_region_cold`` — content-addressed, under ``PDFIUM_LOCK``) and
    stitch every transcribed physical line into a flat PARAGRAPH forest, assembled in
    the deterministic region order (``_propose_regions`` — column, band, y), NEVER
    completion order (determinism firewall). When the page has NO pdfium text-layer
    geometry (a genuinely SCANNED page), the regions are instead derived from the
    page IMAGE (``visual.segment_page_regions`` — recursive XY-cut), so the scanned
    stratum subdivides too. A minimal/fake vision producer WITHOUT
    ``read_region_cold`` cannot subdivide → ``((), 0, False, ())`` (the caller types the
    page truncated). ``complete`` is False when ANY region itself truncated / failed
    OR came back empty / UNREADABLE (``read_region_cold`` returns ``""`` for that;
    callers of the reader depend on the empty string, so this path records a finding
    instead of turning it into a raise). The caller then does not treat the page as
    a finished subdivided read, while KEEPING whatever was read (never a silent drop)."""
    if not hasattr(vision, "read_region_cold"):
        return (), 0, False, ()
    regions = _read_regions_for(manifestation, page_num, page_elements, max_regions)
    if not regions:
        return (), 0, False, ()
    from lawvm.ingest.llm_backends.vision_producer import (
        VisionProducerFailure,
        VisionProducerTruncated,
    )

    nodes: list[StructBuildNode] = []
    findings: list[str] = []
    regions_read = 0
    complete = True
    from lawvm.ingest.visual import reuse_page_bitmap

    # One page bitmap for the region crops. The reader still returns each region's
    # own text; an empty crop stays empty.
    with reuse_page_bitmap():
        for bbox, expected in regions:  # already in deterministic reading order
            try:
                text = vision.read_region_cold(
                    manifestation, page_num, bbox, dpi=dpi, expected_lines=expected
                )
            except (VisionProducerTruncated, VisionProducerFailure):
                # This region is still too dense (or un-renderable) → the page is not
                # fully subdivided. Keep the other regions; the caller types it truncated.
                complete = False
                continue
            if not str(text).strip():
                complete = False
                findings.append(_region_unreadable_finding(page_num, bbox))
                continue
            regions_read += 1
            for physical_line in text.split("\n"):
                s = physical_line.strip()
                if s:
                    nodes.append(
                        StructBuildNode(
                            kind=SourceDocumentNodeKind.PARAGRAPH, text=s
                        )
                    )
    return tuple(nodes), regions_read, complete, tuple(findings)


def _region_bbox_token(bbox: object) -> str:
    if isinstance(bbox, BBox):
        return f"{bbox.x0},{bbox.y0},{bbox.x1},{bbox.y1}"
    if isinstance(bbox, tuple) and len(bbox) == 4:
        return ",".join(str(part) for part in bbox)
    return "unknown"


def _nonempty_region_text(text: str | None) -> str | None:
    if text is None or not str(text).strip():
        return None
    return str(text)


def _select_region_text(
    tiled: str | None, cold: str | None
) -> tuple[str | None, str, str]:
    """One region's text from the two lanes, or an explicit conflict / unread.

    A nonempty reading is kept. Whitespace-normalized equality of two successes
    is one copy. Two different successes are a conflict: neither text is chosen.
    An empty or missing lane does not erase the other lane's success.
    """
    tiled_text = _nonempty_region_text(tiled)
    cold_text = _nonempty_region_text(cold)
    if tiled_text is not None and cold_text is not None:
        if " ".join(tiled_text.split()) == " ".join(cold_text.split()):
            return tiled_text, "read", "tiled"
        return None, "conflict", "tiled+cold"
    if tiled_text is not None:
        return tiled_text, "read", "tiled"
    if cold_text is not None:
        return cold_text, "read", "cold"
    if tiled is not None and cold is not None:
        source = "tiled+cold"
    elif tiled is not None:
        source = "tiled"
    elif cold is not None:
        source = "cold"
    else:
        source = "none"
    return None, "unread", source


def _region_coverage_finding(
    page_num: int, region_index: int, bbox: object, coverage_status: str, source: str
) -> str:
    return (
        f"region_coverage page={page_num} region={region_index} "
        f"bbox={_region_bbox_token(bbox)} status={coverage_status} source={source}"
    )


def _region_conflict_finding(
    page_num: int, region_index: int, bbox: object, tiled: str, cold: str
) -> str:
    return (
        f"region_conflict page={page_num} region={region_index} "
        f"bbox={_region_bbox_token(bbox)} tiled={tiled[:80]!r} cold={cold[:80]!r}"
    )


def _paragraphs_for_region_text(text: str) -> list[StructBuildNode]:
    nodes: list[StructBuildNode] = []
    for physical_line in text.split("\n"):
        stripped = physical_line.strip()
        if stripped:
            nodes.append(
                StructBuildNode(kind=SourceDocumentNodeKind.PARAGRAPH, text=stripped)
            )
    return nodes


def _merge_region_readings(
    page_num: int,
    regions: Sequence[tuple[BBox, int]],
    tiled_slots: Sequence[str | None],
    cold_slots: Sequence[str | None],
) -> tuple[tuple[StructBuildNode, ...], int, bool, tuple[str, ...]]:
    """Keep each declared region's own reading. Do not concatenate the two lanes.

    Slot ``i`` is region ``i`` in declared order. A length mismatch is unread:
    positions are not reassigned. A conflict or an unread region leaves the page
    incomplete and contributes no paragraph.
    """
    if len(tiled_slots) != len(regions) or len(cold_slots) != len(regions):
        return (
            (),
            0,
            False,
            (
                f"region_unreadable page={page_num} bbox=unknown "
                "reason=region_slot_mismatch",
            ),
        )
    nodes: list[StructBuildNode] = []
    findings: list[str] = []
    regions_read = 0
    complete = True
    for index, ((bbox, _expected), tiled, cold) in enumerate(
        zip(regions, tiled_slots, cold_slots, strict=True)
    ):
        region_index = index + 1
        chosen, status, source = _select_region_text(tiled, cold)
        if status == "conflict":
            complete = False
            findings.append(
                _region_conflict_finding(
                    page_num, region_index, bbox, str(tiled), str(cold)
                )
            )
            findings.append(
                _region_coverage_finding(
                    page_num, region_index, bbox, "conflict", source
                )
            )
            continue
        findings.append(
            _region_coverage_finding(page_num, region_index, bbox, status, source)
        )
        if status != "read" or chosen is None:
            complete = False
            continue
        regions_read += 1
        nodes.extend(_paragraphs_for_region_text(chosen))
    return tuple(nodes), regions_read, complete, tuple(findings)


def _tiled_region_slots(
    vision,
    manifestation,
    page_num: int,
    regions: Sequence[tuple[BBox, int]],
    *,
    crop_dpi: int = _TILED_CROP_DPI,
    thumbnail_scale: float = _TILED_THUMBNAIL_SCALE,
    max_tiles: int = _TILED_MAX_TILES,
) -> tuple[list[str | None], list[str]]:
    """One tiled slot per declared region. ``None`` means that region was not read.

    A reply whose length differs from the chunk is not assigned by position.
    """
    from lawvm.ingest.llm_backends.vision_producer import (
        VisionProducerFailure,
        VisionProducerTruncated,
    )

    slots: list[str | None] = [None] * len(regions)
    findings: list[str] = []
    if not hasattr(vision, "read_page_tiled"):
        return slots, findings
    for start in range(0, len(regions), max_tiles):
        chunk = regions[start : start + max_tiles]
        try:
            texts = vision.read_page_tiled(
                manifestation,
                page_num,
                chunk,
                thumbnail_scale=thumbnail_scale,
                crop_dpi=crop_dpi,
            )
        except (VisionProducerTruncated, VisionProducerFailure):
            continue
        if len(texts) != len(chunk):
            findings.append(
                f"region_unreadable page={page_num} bbox=unknown "
                f"reason=tiled_reply_length texts={len(texts)} regions={len(chunk)}"
            )
            continue
        for offset, ((bbox, _expected), text) in enumerate(
            zip(chunk, texts, strict=True)
        ):
            slots[start + offset] = str(text)
            if not str(text).strip():
                findings.append(_region_unreadable_finding(page_num, bbox))
    return slots, findings


def _cold_region_slots(
    vision,
    manifestation,
    page_num: int,
    regions: Sequence[tuple[BBox, int]],
    failed: Sequence[int],
    *,
    dpi: int = _SUBDIVIDE_DPI,
) -> tuple[list[str | None], list[str]]:
    """Cold-read only the declared indexes that the tiled lane did not read."""
    from lawvm.ingest.llm_backends.vision_producer import (
        VisionProducerFailure,
        VisionProducerTruncated,
    )
    from lawvm.ingest.visual import reuse_page_bitmap

    slots: list[str | None] = [None] * len(regions)
    findings: list[str] = []
    if not hasattr(vision, "read_region_cold"):
        return slots, findings
    with reuse_page_bitmap():
        for index in failed:
            bbox, expected = regions[index]
            try:
                text = vision.read_region_cold(
                    manifestation,
                    page_num,
                    bbox,
                    dpi=dpi,
                    expected_lines=expected,
                )
            except (VisionProducerTruncated, VisionProducerFailure):
                continue
            slots[index] = str(text)
            if not str(text).strip():
                findings.append(_region_unreadable_finding(page_num, bbox))
    return slots, findings


def _scanned_region_read(
    vision,
    manifestation,
    page_num: int,
    page_elements: PageElements,
) -> tuple[tuple[StructBuildNode, ...], int, bool, tuple[str, ...]]:
    """Scanned-stratum region read, keyed by the declared region, not by lane.

    The batched thumbnail+tiles path is the default. A region it already read
    stays. Only a failed region is retried on the per-region reader. Two
    successful readings of one region are kept when they agree and left unread,
    with a conflict finding, when they do not. A nonempty cold page does not
    replace the tiled regions. The page is incomplete while any region is unread.
    """
    regions = _read_regions_for(
        manifestation, page_num, page_elements, _MAX_SUBDIVIDE_REGIONS
    )
    if not regions:
        return (), 0, False, ()
    findings: list[str] = []
    if _TILED_READ_ENABLED and hasattr(vision, "read_page_tiled"):
        tiled_slots, tiled_findings = _tiled_region_slots(
            vision, manifestation, page_num, regions
        )
        findings.extend(tiled_findings)
    else:
        tiled_slots = [None] * len(regions)
    failed = [
        index
        for index, text in enumerate(tiled_slots)
        if _nonempty_region_text(text) is None
    ]
    if failed:
        cold_slots, cold_findings = _cold_region_slots(
            vision, manifestation, page_num, regions, failed
        )
        findings.extend(cold_findings)
    else:
        cold_slots = [None] * len(regions)
    nodes, regions_read, complete, merge_findings = _merge_region_readings(
        page_num, regions, tiled_slots, cold_slots
    )
    return nodes, regions_read, complete, tuple(findings) + merge_findings


def _synthetic_subdivide_build(
    nodes: tuple[StructBuildNode, ...],
    *,
    findings: tuple[str, ...] = (),
) -> StructBuildResult:
    """A stitched-region forest as a ``StructBuildResult`` (no wire — code-assembled).

    The region stitch is assembled by code, not parsed from a model wire, so it has
    no command-line accounting: zero patches, and ``total_command_lines = 0`` so the
    terminator-compliance floor is skipped (``_gate_reasons``). Region residuals are
    passed in ``findings`` (empty on a complete stitch). The ``subdivided`` gate
    reason is added by the caller."""
    return StructBuildResult(
        roots=nodes,
        findings=findings,
        terminator_used=False,
        total_command_lines=0,
        terminated_command_lines=0,
        patches_applied=0,
        node_patches_applied=0,
    )


def _page_lacks_text_geometry(page_elements: PageElements) -> bool:
    """True when the page has NO pdfium text-layer geometry — a genuinely SCANNED page.

    The whole-page vision read loses small text on such a page (the encoder grid),
    and the geometry-driven §9 subdivide cannot run (no per-line bboxes). Detecting
    this routes the page to the IMAGE-segmented region read (``segment_page_regions``)
    by default. A page whose extractor bound ANY per-line bbox is NOT scanned in this
    sense — its geometry lane is left untouched."""
    return not any(pl.bbox is not None for pl in page_elements.page_lines)


def converge_page(
    vision,
    manifestation,
    page_num: int,
    page_elements: PageElements,
    *,
    reading_order_text: str = "",
    adjudicator: Adjudicator | None = None,
    leaf_mode: str = "patch",
    max_iters: int = MAX_CONVERGE_ITERS,
    strict: bool = False,
) -> ConvergedPage:
    """Patch-to-convergence for one page (Decisions 2 / 10).

    Round 1 is a COLD ``propose_page_struct`` read. ``_page_assurance`` runs, then
    the closed Decision-2 gate: if NOTHING fires the page stays single-pass
    (``gated_single_pass``). Otherwise refine rounds render the model's OWN
    resolved reconstruction back as numbered lines + the page image → a PATCH
    delta; terminate on empty-patch / fixpoint (SHA over the resolved tree) /
    oscillation (an earlier-round hash re-entry → keep last, flag) / max_iters /
    truncation. A refine round may now change STRUCTURE (milestone 2): a ``N<id>``
    node PATCH deletes a duplicated/hallucinated node + subtree or relabels a
    mis-kinded block. A delete/relabel RENUMBERS the rendered lines, adding a
    second oscillation axis (Decision 10) — the resolved-tree fixpoint hash already
    covers structural change, so a delete↔re-add cycle terminates via the
    earlier-round hash re-entry guard (keep-last, flagged)."""
    from lawvm.ingest.adjudicated_ingest import _page_assurance
    from lawvm.ingest.llm_backends.vision_producer import (
        VisionProducerTruncated,
        render_simulacrum_as_numbered_lines,
    )

    region = SourceAnchor(
        artifact_digest=manifestation.artifact_digest,
        locator=f"page={page_num}",
        page_num=page_num,
    )

    # Appraise-first (§ agentic, image-first): a cheap verdict the ladder routes on.
    # OPTIONAL — a minimal/fake vision producer without ``appraise_page`` keeps the
    # legacy single cold read (appraisal is None → ladder is just the requested mode).
    appraisal = None
    if hasattr(vision, "appraise_page"):
        appraisal = vision.appraise_page(manifestation, page_num, page_elements)
        if not appraisal.has_content:
            # The MODEL saw a blank page — zero cold reads, and (crucially) this is
            # never confusable with a degenerate empty read (that needs has_content).
            return ConvergedPage(
                nodes=(),
                convergence=ConvergenceInfo(
                    rounds=0,
                    round_hashes=(),
                    termination="appraised_blank",
                    gate_reasons=("appraised_blank",),
                    patches_total=0,
                    rereads=0,
                    read_attempts=0,
                ),
                freeform=(),
                assurance=AssuranceTier.SINGLE_WITNESS,
                raw_wire_digests=(),
            )

    # Cold-read ladder: climb a rung ONLY on a degenerate read (appraisal saw content
    # but the model returned no structure). The static ``patch`` default is gone.
    raw_digests: list[str] = []
    build = None
    nodes: tuple[StructBuildNode, ...] = ()
    reconstructed = ""
    read_attempts = 0
    subdivided = False
    regions_read = 0
    truncated_cold = False
    region_findings: list[str] = []
    refine_findings: list[str] = []
    cold_wire = ""
    binding_list: list[int | None] | None = None

    # §9 SCANNED-page default: a page with no pdfium text geometry is read whole ONLY
    # by the vision model, whose encoder under-samples small text (a 6-8 pt italic
    # heading misreads at ANY whole-page render scale — the grid, not the DPI). Read
    # it region-by-region FROM THE PAGE IMAGE up front (``segment_page_regions``) so
    # each region's text commands enough of the encoder grid to transcribe faithfully
    # — the same fidelity lever the §8 re-read uses, applied by DEFAULT to the scanned
    # residual rather than only on a suspect flag. ``_scanned_region_read`` prefers the
    # BATCHED thumbnail+tiles path (one shared prompt + one round-trip per tile-chunk),
    # falling back to the per-region reader. Only when the image cannot be segmented
    # (or a batch/region truncates all the way) does the whole-page ladder below run.
    if (
        appraisal is not None
        and _page_lacks_text_geometry(page_elements)
        and (hasattr(vision, "read_region_cold") or hasattr(vision, "read_page_tiled"))
    ):
        sub_nodes, regions_read, complete, scanned_findings = _scanned_region_read(
            vision, manifestation, page_num, page_elements
        )
        region_findings.extend(scanned_findings)
        if sub_nodes and complete:
            subdivided = True
            nodes = sub_nodes
            build = _synthetic_subdivide_build(nodes, findings=scanned_findings)
            reconstructed = "\n".join(_struct_text_of(n) for n in nodes)
            read_attempts = regions_read
        elif sub_nodes:
            # One empty or UNREADABLE crop must not discard the regions already
            # read. The whole-page ladder is the fallback only when nothing was read.
            return ConvergedPage(
                nodes=sub_nodes,
                convergence=ConvergenceInfo(
                    rounds=1,
                    round_hashes=(_resolved_tree_hash(sub_nodes),),
                    termination="truncated",
                    gate_reasons=("truncated",)
                    + tuple(region_findings)
                    + (("subdivided",) if regions_read else ()),
                    patches_total=0,
                    rereads=0,
                    read_attempts=regions_read,
                    regions_read=regions_read,
                ),
                freeform=_freeform_index(sub_nodes),
                assurance=AssuranceTier.UNADJUDICATED_PROPOSAL,
                raw_wire_digests=tuple(raw_digests),
            )

    ladder = () if subdivided else _cold_read_ladder(appraisal, leaf_mode)
    for attempt_leaf_mode in ladder:
        try:
            result = vision.propose_page_struct(
                manifestation, page_num, page_elements, leaf_mode=attempt_leaf_mode
            )
        except VisionProducerTruncated:
            # The whole-page cold read is too dense for the token budget — accepting
            # its tree DROPS the page tail. Break to the §9 region-subdivide rung
            # (below) instead of accepting a truncated read.
            truncated_cold = True
            break
        read_attempts += 1
        build = result.build
        nodes = build.roots
        cold_wire = result.raw_content
        raw_digests.append(hashlib.sha256(result.raw_content.encode("utf-8")).hexdigest())
        reconstructed = "\n".join(_struct_text_of(n) for n in nodes)
        if not _is_degenerate_read(appraisal, reconstructed):
            break
    else:
        if not subdivided:
            # Every rung came back degenerate → a TYPED unreadable page (fail-loud),
            # NOT a silently-cached empty read.
            return ConvergedPage(
                nodes=nodes,
                convergence=ConvergenceInfo(
                    rounds=1,
                    round_hashes=(_resolved_tree_hash(nodes),),
                    termination="unreadable_page",
                    gate_reasons=("unreadable_page",) + tuple(region_findings),
                    patches_total=build.patches_applied if build is not None else 0,
                    rereads=0,
                    read_attempts=read_attempts,
                ),
                freeform=(),
                assurance=AssuranceTier.UNADJUDICATED_PROPOSAL,
                raw_wire_digests=tuple(raw_digests),
            )

    # §9 region-subdivide rung: a truncated whole-page cold read is the COARSEST,
    # lossiest tiling. Subdivide the page into a bounded number of geometric regions
    # (column → vertical band), read each on its OWN crop via the existing cold region
    # reader, and stitch the region trees into the forest in a deterministic (column,
    # band, y) order. The stitched forest then flows through the SAME gate + refine +
    # §8 re-read pass as any cold read (firewall preserved).
    if truncated_cold:
        sub_nodes, regions_read, complete, sub_findings = _subdivide_page_read(
            vision, manifestation, page_num, page_elements
        )
        region_findings.extend(sub_findings)
        if not (sub_nodes and complete):
            # Subdivision impossible (no region reader / no usable geometry), a
            # region is STILL too dense, or a region came back empty/UNREADABLE.
            # Typed truncated (fail-loud), keeping any regions that WERE read.
            # NEVER a silent drop of the page tail or a finished subdivided page.
            return ConvergedPage(
                nodes=sub_nodes,
                convergence=ConvergenceInfo(
                    rounds=1,
                    round_hashes=(_resolved_tree_hash(sub_nodes),),
                    termination="truncated",
                    gate_reasons=("truncated",)
                    + tuple(region_findings)
                    + (("subdivided",) if regions_read else ()),
                    patches_total=0,
                    rereads=0,
                    read_attempts=read_attempts,
                    regions_read=regions_read,
                ),
                freeform=_freeform_index(sub_nodes),
                assurance=AssuranceTier.UNADJUDICATED_PROPOSAL,
                raw_wire_digests=tuple(raw_digests),
            )
        subdivided = True
        nodes = sub_nodes
        build = _synthetic_subdivide_build(nodes, findings=tuple(sub_findings))
        reconstructed = "\n".join(_struct_text_of(n) for n in nodes)

    # Past the ladder + subdivide rung, a non-degenerate read always set ``build``
    # (a truncated / degenerate ladder returned early above).
    assert build is not None
    if not subdivided and cold_wire:
        binding_list = _bindings_for_cold_read(nodes, page_elements, cold_wire)
    freeform = _freeform_index(nodes)
    assurance = _page_assurance(reconstructed, reading_order_text, adjudicator, region)

    # §8: surface deterministic re-read candidates on the cold read. A confidently
    # garbled leaf fires NONE of the other gate signals (looks clean), so a suspect
    # is its OWN gate trigger — the page enters the refine + re-read pass.
    suspects = _detect_suspects(nodes, page_elements, binding_list)
    gate_reasons = _gate_reasons(build, assurance, freeform, reading_order_text, suspects)
    if region_findings:
        gate_reasons = gate_reasons + tuple(region_findings)
    if subdivided:
        # A subdivided page always records the §9 rung (even if no other gate fired),
        # so it enters the normal refine/re-read pass rather than single-passing.
        gate_reasons = gate_reasons + ("subdivided",)
    round_hashes: list[str] = [_resolved_tree_hash(nodes)]
    patches_total = build.patches_applied
    rereads = 0

    if not gate_reasons:
        shift_findings, unbound_findings = _line_binding_findings(
            nodes, page_elements, page_num, binding_list
        )
        if shift_findings and strict:
            raise PageLineRankShift(shift_findings)
        return ConvergedPage(
            nodes=nodes,
            convergence=ConvergenceInfo(
                rounds=1,
                round_hashes=tuple(round_hashes),
                termination="gated_single_pass",
                gate_reasons=shift_findings + unbound_findings,
                patches_total=patches_total,
                rereads=0,
                read_attempts=read_attempts,
                regions_read=regions_read,
            ),
            freeform=freeform,
            assurance=assurance,
            raw_wire_digests=tuple(raw_digests),
            source_line_bindings=(
                tuple(binding_list) if binding_list is not None else None
            ),
        )

    termination = "max_iters"
    rounds = 1
    for _ in range(max_iters):
        numbered = render_simulacrum_as_numbered_lines(nodes)
        if not numbered.strip():
            termination = "empty_patch"
            break
        try:
            delta_wire = vision.propose_page_patch_delta(manifestation, page_num, numbered)
        except VisionProducerTruncated:
            termination = "truncated"
            break
        raw_digests.append(hashlib.sha256(delta_wire.encode("utf-8")).hexdigest())
        new_nodes, count, delta_findings = _apply_delta_wire(
            nodes, delta_wire, binding_list
        )
        refine_findings.extend(delta_findings)
        rounds += 1
        patches_total += count
        if count == 0:
            termination = "empty_patch"
            break
        new_hash = _resolved_tree_hash(new_nodes)
        if new_hash == round_hashes[-1]:
            nodes = new_nodes
            round_hashes.append(new_hash)
            termination = "fixpoint"
            break
        if new_hash in round_hashes:
            # An earlier-round tree re-entry — oscillation. Keep the LAST result,
            # flag it, no tier effect (Decision 10).
            nodes = new_nodes
            round_hashes.append(new_hash)
            termination = "oscillation"
            break
        nodes = new_nodes
        round_hashes.append(new_hash)
    else:
        termination = "max_iters"

    # §8 agentic re-read pass: re-detect suspects on the CONVERGED tree (the refine
    # rounds may have already fixed some) and re-read each renderable garble at high
    # DPI, replacing its leaf through the SAME gated text-substitution the refine
    # loop uses (firewall: never authority). A re-read that lands mutates the
    # resolved tree, so its hash is appended (the fixpoint key stays honest).
    if hasattr(vision, "reread_region"):
        final_suspects = _detect_suspects(nodes, page_elements, binding_list)
        if final_suspects:
            reread_nodes, applied = _apply_rereads(
                vision, manifestation, page_num, nodes, final_suspects
            )
            if applied:
                nodes = reread_nodes
                patches_total += applied
                rereads += applied
                round_hashes.append(_resolved_tree_hash(nodes))

    freeform = _freeform_index(nodes)
    if refine_findings:
        gate_reasons = gate_reasons + tuple(refine_findings)
    shift_findings, unbound_findings = _line_binding_findings(
        nodes, page_elements, page_num, binding_list
    )
    if shift_findings:
        gate_reasons = gate_reasons + shift_findings
        if strict:
            raise PageLineRankShift(shift_findings)
    if unbound_findings:
        gate_reasons = gate_reasons + unbound_findings
    return ConvergedPage(
        nodes=nodes,
        convergence=ConvergenceInfo(
            rounds=rounds,
            round_hashes=tuple(round_hashes),
            termination=termination,
            gate_reasons=gate_reasons,
            patches_total=patches_total,
            rereads=rereads,
            read_attempts=read_attempts,
            regions_read=regions_read,
        ),
        freeform=freeform,
        assurance=assurance,
        raw_wire_digests=tuple(raw_digests),
        source_line_bindings=(
            tuple(binding_list) if binding_list is not None else None
        ),
    )


# --------------------------------------------------------------------------- #
# Faithfulness tripwire (Decision 1) — unwitnessed_content cap.                #
# --------------------------------------------------------------------------- #


def _witness_words(reading_order_text: str) -> set:
    """Normalized word multiset (as a set) of the independent reading-order witness."""
    return {w for w in reading_order_text.lower().split() if w}


def _is_witnessed(text: str, witness_words: set) -> bool:
    """Is a node's text corroborated by the reading-order witness (word containment)?

    A governed node whose words are ALL present in the reading-order witness is
    corroborated. A node with NO text (pure container / image) is vacuously
    witnessed (nothing to corroborate)."""
    words = [w for w in text.lower().split() if w]
    if not words:
        return True
    return all(w in witness_words for w in words)


# --------------------------------------------------------------------------- #
# Simulacrum producer (§1 interface out) — StructBuildNode forest → PageSimulacrum. #
# --------------------------------------------------------------------------- #


def _lower_with_metadata(
    node: StructBuildNode,
    *,
    region: SourceAnchor,
    digest: str,
    page_num: int,
    tier: AssuranceTier,
    line_index: Mapping[str, PageLine],
    page_lines: Sequence[PageLine],
    recurrence: Mapping[str, int],
    page_count: int,
    witness_words: set,
    converged: bool,
    y_counter: list[int],
    leaf_counter: list[int],
    bindings: Sequence[int | None] | None = None,
) -> SourceDocumentNode:
    """Lower one ``StructBuildNode`` subtree → a metadata-annotated ``SourceDocumentNode``.

    Attaches deterministic ``NodeMetadata`` (geometry from the matched ``PageLine``,
    string cues/hints, recurrence, furniture hint) and applies the
    ``unwitnessed_content`` tripwire: a governed node whose text is in NEITHER the
    reading-order witness NOR a freeform region is capped at
    ``UNADJUDICATED_PROPOSAL`` (Decision 1). Freeform regions are EXCLUDED from the
    witness check (default their page tier)."""
    is_freeform = node.kind in (
        SourceDocumentNodeKind.MATH_REGION,
        SourceDocumentNodeKind.VERBATIM_REGION,
    )
    is_image = node.kind is SourceDocumentNodeKind.IMAGE_REGION

    y_order = y_counter[0]
    y_counter[0] += 1

    # Geometry follows the source-line occurrence captured with the cold leaf.
    # A text correction keeps that binding. An explicit ``None`` binding is an
    # insertion with no source line and does not inherit the post-edit rank.
    # With no binding list, rank remains the direct-helper fallback.
    has_text = bool(node.text and node.text.strip())
    if has_text:
        rank = leaf_counter[0]
        leaf_counter[0] += 1
        source_index: int | None | object = _SOURCE_INDEX_UNSET
        if bindings is not None:
            source_index = bindings[rank] if rank < len(bindings) else None
        page_line = _resolve_page_line(
            node.text, rank, page_lines, line_index, source_index
        ).line
    else:
        page_line = None
    band_count = None
    if page_line is not None:
        rk = _recurrence_key(node.text, page_line)
        if rk is not None:
            band_count = recurrence.get(rk)

    furniture = (
        not is_freeform
        and not is_image
        and _is_furniture_candidate(node.text, page_line, band_count, page_count)
    )
    freeform_reason = node.freeform.reason if (is_freeform and node.freeform) else None

    # Tripwire (Decision 1): a text-bearing governed node that is NOT freeform and
    # NOT image, whose words are in neither the witness nor a freeform region, is
    # capped at UNADJUDICATED_PROPOSAL. Freeform / image / furniture-page-number
    # text is EXCLUDED from the witness requirement.
    node_tier = tier
    if (
        node.text.strip()
        and not is_freeform
        and not is_image
        and not furniture
        and not _is_witnessed(node.text, witness_words)
    ):
        node_tier = AssuranceTier.UNADJUDICATED_PROPOSAL

    meta = _metadata_for_text(
        node.text,
        line=page_line,
        y_order=y_order,
        band_count=band_count,
        furniture=furniture,
        freeform_reason=freeform_reason,
        converged=converged,
    )
    attrs: dict[str, str] = dict(encode_metadata(meta))

    anchor = region
    if is_image and node.image is not None:
        x0, y0, x1, y1 = node.image.bbox
        anchor = SourceAnchor(
            artifact_digest=digest,
            locator=f"page={page_num};bbox={x0},{y0},{x1},{y1}",
            page_num=page_num,
            bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1),
        )
        attrs.update(
            {
                "image_digest": node.image.digest,
                "image_index": str(node.image.index),
                "media_type": node.image.media_type,
                "px_width": str(node.image.width),
                "px_height": str(node.image.height),
                "role": node.image.role,
            }
        )
    elif is_freeform and node.freeform is not None:
        x0, y0, x1, y1 = node.freeform.bbox
        anchor = SourceAnchor(
            artifact_digest=digest,
            locator=f"page={page_num};bbox={x0},{y0},{x1},{y1}",
            page_num=page_num,
            bbox=BBox(x0=x0, y0=y0, x1=x1, y1=y1),
        )
    elif page_line is not None and page_line.bbox is not None:
        b = page_line.bbox
        anchor = SourceAnchor(
            artifact_digest=digest,
            locator=f"page={page_num};bbox={b.x0},{b.y0},{b.x1},{b.y1}",
            page_num=page_num,
            bbox=b,
        )

    children = tuple(
        _lower_with_metadata(
            c,
            region=region,
            digest=digest,
            page_num=page_num,
            tier=tier,
            line_index=line_index,
            page_lines=page_lines,
            recurrence=recurrence,
            page_count=page_count,
            witness_words=witness_words,
            converged=converged,
            y_counter=y_counter,
            leaf_counter=leaf_counter,
            bindings=bindings,
        )
        for c in node.children
    )
    return SourceDocumentNode(
        kind=node.kind,
        assurance_tier=node_tier,
        anchor=anchor,
        text=node.text,
        children=children,
        attrs=attrs,
    )


def build_page_simulacrum(
    converged: ConvergedPage,
    manifestation,
    page_num: int,
    page_elements: PageElements,
    *,
    reading_order_text: str = "",
    recurrence: Mapping[str, int] | None = None,
    page_count: int = 1,
) -> PageSimulacrum:
    """Produce the immutable ``PageSimulacrum`` evidence record for one converged page.

    Lowers the converged forest to metadata-annotated ``SourceDocumentNode``s
    (geometry + cues + hints + recurrence + furniture hint + convergence flag),
    applies the ``unwitnessed_content`` tripwire, and re-indexes the freeform
    regions against the FINAL tree (Decision 10: ledger addresses only the final
    simulacrum). The ``FreeformRegion.node_path`` matches the lowered tree paths."""
    digest = manifestation.artifact_digest
    region = SourceAnchor(
        artifact_digest=digest, locator=f"page={page_num}", page_num=page_num
    )
    line_index = _line_index_by_text(page_elements.page_lines)
    page_lines = page_elements.page_lines
    rec = recurrence if recurrence is not None else {}
    witness_words = _witness_words(reading_order_text)
    converged_flag = converged.convergence.termination in ("empty_patch", "fixpoint")

    y_counter = [0]
    # Reading-order rank of the next text-bearing leaf — the source-line index the
    # geometry bridge binds by (Decision 8). Threaded (not per-node) so the pre-order
    # leaf sequence stays 1:1 with ``page_lines`` across the whole forest.
    leaf_counter = [0]
    nodes = tuple(
        _lower_with_metadata(
            n,
            region=region,
            digest=digest,
            page_num=page_num,
            tier=converged.assurance,
            line_index=line_index,
            page_lines=page_lines,
            recurrence=rec,
            page_count=page_count,
            witness_words=witness_words,
            converged=converged_flag,
            y_counter=y_counter,
            leaf_counter=leaf_counter,
            bindings=converged.source_line_bindings,
        )
        for n in converged.nodes
    )
    return PageSimulacrum(
        page_num=page_num,
        nodes=nodes,
        freeform=converged.freeform,
        convergence=converged.convergence,
        assurance=converged.assurance,
        raw_wire_digests=converged.raw_wire_digests,
    )


# --------------------------------------------------------------------------- #
# PageSimulacrum ↔ JSON codec (Decision 11 persistence — round-trippable).      #
# --------------------------------------------------------------------------- #

PAGE_SIMULACRUM_JSON_SEQUENCE_RULE_ID = "ingest.page_simulacrum_json.sequence_shape"
PAGE_SIMULACRUM_JSON_MAPPING_RULE_ID = "ingest.page_simulacrum_json.mapping_shape"
PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID = "ingest.page_simulacrum_json.scalar_shape"
_MISSING_JSON_FIELD = object()


def _json_sequence(
    raw: Mapping[str, object],
    field_name: str,
    *,
    required: bool = False,
) -> tuple[object, ...]:
    """Read a persisted sequence without allowing scalar iteration to rewrite it.

    JSON arrays are the only wire representation owned by this codec.  A scalar
    string, mapping, or explicit ``null`` is malformed evidence, not an empty
    sequence and not a sequence of characters/keys.  The typed carriers below
    validate members after this shape check.
    """
    if not isinstance(raw, Mapping) or any(not isinstance(key, str) for key in raw):
        raise TypeError(
            f"JSON payload must be a string-key object before reading {field_name}; "
            f"rule_id={PAGE_SIMULACRUM_JSON_MAPPING_RULE_ID}"
        )
    if field_name not in raw:
        if required:
            raise KeyError(
                f"{field_name} is required; rule_id={PAGE_SIMULACRUM_JSON_SEQUENCE_RULE_ID}"
            )
        return ()
    value = raw[field_name]
    if not isinstance(value, (list, tuple)):
        raise TypeError(
            f"{field_name} must be a JSON array; "
            f"rule_id={PAGE_SIMULACRUM_JSON_SEQUENCE_RULE_ID}"
        )
    return tuple(value)


def _json_mapping(value: object, *, field_name: str) -> dict:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise TypeError(
            f"{field_name} must be a string-key mapping; "
            f"rule_id={PAGE_SIMULACRUM_JSON_MAPPING_RULE_ID}"
        )
    return dict(value)


def _json_string_field(
    raw: Mapping[str, object],
    field_name: str,
    *,
    default: object = _MISSING_JSON_FIELD,
) -> str:
    """Read a persisted string without stringifying malformed evidence."""
    if field_name not in raw:
        if default is _MISSING_JSON_FIELD:
            raise KeyError(
                f"{field_name} is required; rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
            )
        if type(default) is not str:
            raise TypeError(
                f"{field_name} default must be a string; "
                f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
            )
        return default
    value = raw[field_name]
    if type(value) is not str:
        raise TypeError(
            f"{field_name} must be a string; got {type(value).__name__}; "
            f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
        )
    return value


def _json_optional_string_field(
    raw: Mapping[str, object], field_name: str
) -> str | None:
    if field_name not in raw or raw[field_name] is None:
        return None
    value = raw[field_name]
    if type(value) is not str:
        raise TypeError(
            f"{field_name} must be a string or null; got {type(value).__name__}; "
            f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
        )
    return value


def _json_int_field(
    raw: Mapping[str, object],
    field_name: str,
    *,
    default: object = _MISSING_JSON_FIELD,
) -> int:
    """Read a persisted exact integer without numeric/string coercion."""
    if field_name not in raw:
        if default is _MISSING_JSON_FIELD:
            raise KeyError(
                f"{field_name} is required; rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
            )
        if type(default) is not int:
            raise TypeError(
                f"{field_name} default must be an exact int; "
                f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
            )
        return default
    value = raw[field_name]
    if type(value) is not int:
        raise TypeError(
            f"{field_name} must be an exact int; got {type(value).__name__}; "
            f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
        )
    return value


def _json_optional_int_field(
    raw: Mapping[str, object], field_name: str
) -> int | None:
    if field_name not in raw or raw[field_name] is None:
        return None
    value = raw[field_name]
    if type(value) is not int:
        raise TypeError(
            f"{field_name} must be an exact int or null; got {type(value).__name__}; "
            f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
        )
    return value


def _json_string_sequence(
    raw: Mapping[str, object],
    field_name: str,
    *,
    required: bool = False,
) -> tuple[str, ...]:
    values = _json_sequence(raw, field_name, required=required)
    out: list[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str) or not value:
            raise TypeError(
                f"{field_name} entries must be non-empty strings; index={index}; "
                f"rule_id={PAGE_SIMULACRUM_JSON_SEQUENCE_RULE_ID}"
            )
        out.append(value)
    return tuple(out)


def _json_int_sequence(
    raw: Mapping[str, object],
    field_name: str,
    *,
    required: bool = False,
) -> tuple[int, ...]:
    values = _json_sequence(raw, field_name, required=required)
    out: list[int] = []
    for index, value in enumerate(values):
        if type(value) is not int or value < 0:
            raise TypeError(
                f"{field_name} entries must be non-negative exact ints; index={index}; "
                f"rule_id={PAGE_SIMULACRUM_JSON_SEQUENCE_RULE_ID}"
            )
        out.append(value)
    return tuple(out)


def _bbox_to_json(bbox: BBox | None) -> list | None:
    return None if bbox is None else [bbox.x0, bbox.y0, bbox.x1, bbox.y1]


def _bbox_from_json(raw: object) -> BBox | None:
    if raw is None:
        return None
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise TypeError(
            "bbox must be a four-item JSON array or null; "
            f"rule_id={PAGE_SIMULACRUM_JSON_SEQUENCE_RULE_ID}"
        )
    coords: list[float] = []
    for index, value in enumerate(raw):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(
                f"bbox[{index}] must be a JSON number; "
                f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
            )
        if not isfinite(value):
            raise ValueError(
                f"bbox[{index}] must be finite; "
                f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
            )
        coords.append(float(value))
    try:
        return BBox(x0=coords[0], y0=coords[1], x1=coords[2], y1=coords[3])
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"bbox geometry is invalid; rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
        ) from exc


def _anchor_to_json(anchor: SourceAnchor) -> dict:
    return {
        "artifact_digest": anchor.artifact_digest,
        "locator": anchor.locator,
        "page_num": anchor.page_num,
        "bbox": _bbox_to_json(anchor.bbox),
        "byte_range": list(anchor.byte_range) if anchor.byte_range is not None else None,
    }


def _anchor_from_json(raw: object) -> SourceAnchor:
    anchor = _json_mapping(raw, field_name="anchor")
    br = anchor.get("byte_range")
    byte_range: tuple[int, int] | None
    if br is None:
        byte_range = None
    elif not isinstance(br, (list, tuple)) or len(br) != 2:
        raise TypeError(
            "byte_range must be a two-item JSON array or null; "
            f"rule_id={PAGE_SIMULACRUM_JSON_SEQUENCE_RULE_ID}"
        )
    elif any(type(value) is not int for value in br):
        raise TypeError(
            "byte_range entries must be exact ints; "
            f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
        )
    else:
        byte_range = (cast(int, br[0]), cast(int, br[1]))
    return SourceAnchor(
        artifact_digest=_json_string_field(anchor, "artifact_digest"),
        locator=_json_string_field(anchor, "locator"),
        page_num=_json_optional_int_field(anchor, "page_num"),
        bbox=_bbox_from_json(anchor.get("bbox")),
        byte_range=byte_range,
    )


def _node_to_json(node: SourceDocumentNode) -> dict:
    return {
        "kind": node.kind.value,
        "assurance_tier": node.assurance_tier.value,
        "anchor": _anchor_to_json(node.anchor),
        "label": node.label,
        "text": node.text,
        "attrs": dict(node.attrs),
        "children": [_node_to_json(c) for c in node.children],
    }


def _node_from_json(raw: object) -> SourceDocumentNode:
    node = _json_mapping(raw, field_name="node")
    attrs_raw = node.get("attrs", {})
    attrs = _json_mapping(attrs_raw, field_name="attrs")
    for key, value in attrs.items():
        if type(key) is not str or type(value) is not str:
            raise TypeError(
                "attrs keys and values must be strings; "
                f"rule_id={PAGE_SIMULACRUM_JSON_SCALAR_RULE_ID}"
            )
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind(_json_string_field(node, "kind")),
        assurance_tier=AssuranceTier(_json_string_field(node, "assurance_tier")),
        anchor=_anchor_from_json(node["anchor"]),
        label=_json_optional_string_field(node, "label"),
        text=_json_string_field(node, "text", default=""),
        children=tuple(
            _node_from_json(_json_mapping(c, field_name="children[]"))
            for c in _json_sequence(node, "children")
        ),
        attrs=attrs,
    )


def page_simulacrum_to_json(sim: PageSimulacrum) -> dict:
    """Serialize a ``PageSimulacrum`` to a JSON-able dict (round-trips exactly)."""
    return {
        "page_num": sim.page_num,
        "nodes": [_node_to_json(n) for n in sim.nodes],
        "freeform": [
            {
                "node_path": list(f.node_path),
                "kind": f.kind,
                "reason": f.reason,
                "bbox": _bbox_to_json(f.bbox),
            }
            for f in sim.freeform
        ],
        "convergence": {
            "rounds": sim.convergence.rounds,
            "round_hashes": list(sim.convergence.round_hashes),
            "termination": sim.convergence.termination,
            "gate_reasons": list(sim.convergence.gate_reasons),
            "patches_total": sim.convergence.patches_total,
            "rereads": sim.convergence.rereads,
            "read_attempts": sim.convergence.read_attempts,
            "regions_read": sim.convergence.regions_read,
        },
        "assurance": sim.assurance.value,
        "raw_wire_digests": list(sim.raw_wire_digests),
    }


def page_simulacrum_from_json(raw: dict) -> PageSimulacrum:
    """Reconstruct a ``PageSimulacrum`` from ``page_simulacrum_to_json`` output."""
    payload = _json_mapping(raw, field_name="page_simulacrum")
    conv = _json_mapping(payload["convergence"], field_name="convergence")
    return PageSimulacrum(
        page_num=_json_int_field(payload, "page_num"),
        nodes=tuple(
            _node_from_json(_json_mapping(n, field_name="nodes[]"))
            for n in _json_sequence(payload, "nodes")
        ),
        freeform=tuple(
            FreeformRegion(
                node_path=_json_int_sequence(f, "node_path", required=True),
                kind=_json_string_field(f, "kind"),
                reason=_json_string_field(f, "reason"),
                bbox=_bbox_from_json(f.get("bbox")),
            )
            for f in (
                _json_mapping(item, field_name="freeform[]")
                for item in _json_sequence(payload, "freeform")
            )
        ),
        convergence=ConvergenceInfo(
            rounds=_json_int_field(conv, "rounds"),
            round_hashes=_json_string_sequence(conv, "round_hashes", required=True),
            termination=_json_string_field(conv, "termination"),
            gate_reasons=_json_string_sequence(conv, "gate_reasons", required=True),
            patches_total=_json_int_field(conv, "patches_total"),
            rereads=_json_int_field(conv, "rereads", default=0),
            read_attempts=_json_int_field(conv, "read_attempts", default=1),
            regions_read=_json_int_field(conv, "regions_read", default=0),
        ),
        assurance=AssuranceTier(_json_string_field(payload, "assurance")),
        raw_wire_digests=_json_string_sequence(payload, "raw_wire_digests"),
    )


def build_page_simulacra(
    vision,
    manifestation,
    page_element_producer,
    reading_order_pages: Sequence[str],
    *,
    adjudicator: Adjudicator | None = None,
    leaf_mode: str = "patch",
    max_iters: int = MAX_CONVERGE_ITERS,
    max_pages: int = 5000,
    max_workers: int | None = None,
    struct_geom: bool = False,
) -> tuple[PageSimulacrum, ...]:
    """Produce the ``Sequence[PageSimulacrum]`` for a manifestation (§1 interface out).

    **Born-digital fast path (``struct_geom=True``, default OFF).** When enabled,
    every page whose pdfium text layer is dense enough (``born_digital.page_is_born_digital``)
    is read DETERMINISTICALLY from geometry + the text layer — NO image sent to the
    vision model (``ingest.born_digital``). Text-poor pages fall back to the vision
    ``converge_page`` lane unchanged. This is an OPT-IN token lever (~8.7k image
    tokens/page saved per born-digital page); it must be A/B-proven not-worse before
    it is ever made default and NEVER silently replaces the vision lane.

    Runs the recurrence pre-pass over ALL pages first (whole-doc furniture
    affordance, §4), then processes the pages through ``converge_page`` (gate +
    patch-to-fixpoint) → ``build_page_simulacrum`` (metadata + tripwire) in a
    BOUNDED ``ThreadPoolExecutor``. The result is the Level-1 → Level-2 bridge;
    persist it via ``ParsedIrStore.put_page_simulacrum`` so re-running Level 2
    never re-runs the model (Decision 11).

    **Per-PDF GPU saturation (§ pipeline concurrency).** Level-1 per-page simulacra
    are INDEPENDENT by design (§1: no cross-page reasoning at Level 1), so the
    per-page vision work is embarrassingly parallel. Each worker runs the existing
    ``converge_page`` SYNCHRONOUSLY — its vision HTTP calls (``propose_page_struct``
    / ``propose_page_patch_delta`` / ``reread_region`` / ``read_region_cold``) then
    overlap across workers, keeping the GPU fed instead of idling between serial
    pages. pdfium rendering inside those calls is serialized by the shared
    ``ingest.visual.PDFIUM_LOCK``, so concurrent workers parallelize inference while
    still serializing every pdfium touch safely.

    **Determinism is index-ordered, never completion-ordered (review Decision 7).**
    Each page's simulacrum is already deterministic (temp=0, content-addressed); the
    workers write into an index-slotted list and the tuple is assembled STRICTLY by
    page index (reading order). The output is therefore BYTE-IDENTICAL to the serial
    version for the same inputs regardless of worker count or which page finishes
    first. ``max_workers`` (or ``LAWVM_INGEST_PAGE_CONCURRENCY``) is a throughput
    knob ONLY — it cannot change the result. A per-page exception is contained to its
    own worker (siblings still complete) and re-raised deterministically at the
    LOWEST failing page index, matching the serial loop's fail-at-first-bad-page
    order (fail-loud — never a silently dropped page)."""
    page_count = min(len(reading_order_pages), max_pages)
    if page_count == 0:
        return ()
    all_elements: list[PageElements] = [
        page_element_producer.page_elements(manifestation.source_bytes, i + 1)
        for i in range(page_count)
    ]
    recurrence = band_recurrence_map(all_elements)

    def _simulacrum_for_index(idx: int) -> PageSimulacrum:
        page_num = idx + 1
        pe = all_elements[idx]
        ro_text = reading_order_pages[idx]
        # Attribute every vision model call this worker issues to its (pdf, page)
        # unit for the token/throughput ledger. The tag MUST be set here — inside the
        # ThreadPool worker body — because the meter's unit stack is thread-local and
        # a worker thread does not inherit the submitting thread's context. This is a
        # transparent observability wrapper: it changes no result (determinism firewall).
        # Born-digital fast path (opt-in): a dense-text-layer page is read
        # deterministically from geometry — NO vision call (the token lever). A
        # text-poor page falls through to the vision converge lane unchanged.
        if struct_geom:
            from lawvm.ingest.born_digital import born_digital_page, page_is_born_digital

            if page_is_born_digital(pe):
                return born_digital_page(
                    manifestation,
                    page_num,
                    pe,
                    recurrence=recurrence,
                    page_count=page_count,
                ).simulacrum
        with meter_unit(pdf=manifestation.locator, page=page_num):
            converged = converge_page(
                vision,
                manifestation,
                page_num,
                pe,
                reading_order_text=ro_text,
                adjudicator=adjudicator,
                leaf_mode=leaf_mode,
                max_iters=max_iters,
            )
            return build_page_simulacrum(
                converged,
                manifestation,
                page_num,
                pe,
                reading_order_text=ro_text,
                recurrence=recurrence,
                page_count=page_count,
            )

    workers = max_workers if max_workers is not None else _DEFAULT_PAGE_CONCURRENCY
    workers = max(1, min(workers, page_count))

    # Submit every page, then collect BY INDEX (never completion order). Calling
    # ``.result()`` in index order re-raises the lowest-index failure first — the
    # same page the serial loop would have raised on — so the fail-loud behavior is
    # deterministic and byte-identical for the successful prefix. Siblings already
    # ran concurrently, so one bad page never prevents the others from computing.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_simulacrum_for_index, idx) for idx in range(page_count)]
        out: list[PageSimulacrum] = [f.result() for f in futures]
    return tuple(out)
