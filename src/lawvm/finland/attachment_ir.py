"""Structured-text IR parser for Finlex attachment PDFs.

Parses ``pdftotext`` output of Finlex attachment PDFs into LawVM
:class:`~lawvm.core.ir.IRNode` trees. Attachments must become first-class
IR (structured text in IRNode trees) BEFORE corrigenda apply against them,
so this recogniser is the entry waist for the attachment-content plane.

Discipline (per AGENTS.md):

- **Total accounting (§0).** Every non-empty input line ends up *owned*:
  page numbers and running headers are recognised *skip patterns*
  (carrying no legal content); table separator lines (``–––``) are owned
  via a typed ``TABLE`` boundary-marker node whose ``attrs["source_text"]``
  preserves the literal separator; every other non-empty line becomes the
  text content of a typed node (``PARAGRAPH`` / ``ITEM`` / ``P`` /
  ``HEADING`` / ``CELL`` / ``HEADER_CELL``).
- **Pure transform.** :func:`pdf_text_to_ir_node` takes a string and
  returns an :class:`IRNode`; no I/O, no external state, no filesystem
  access. The :class:`_Builder` mutable intermediary is module-private
  and frozen at the boundary.
- **Regex discipline (§2.4).** Each module-scope pattern here is a single
  fixed-string predicate (one phrase shape with one capture), NOT a family
  of related patterns. A regex stays the right IR for that scoped job;
  no per-provision regex construction, no N-overlapping ``re.finditer``
  scans.

The recogniser is structural-only: it does NOT decide legal action, target
scope, lifecycle, or mutation authority (§1.11). It produces a typed
inert tree; downstream phases (corrigendum application, lower) decide
mutations against it.
"""

import hashlib
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from collections.abc import Iterator

import lxml.etree as etree

from lawvm.core.ir import IRNode
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.xml_parse import parse_corpus_xml

# ---------------------------------------------------------------------------
# Module-scope compiled patterns (§2.4: compile-at-module-scope via
# ``compile_classifier_regex`` — never raw ``re.compile``; classifier
# patterns must go through the safety lint + sound required-literal
# prefilter).
# ---------------------------------------------------------------------------

# Top-level Finnish division header "I OSA" / "II OSA" / "III OSA".
# ("osa" = part; Finlex attachments are typically organised under one or
# more "osa" divisions before per-attachment "Liite" entries.)
_OSA_RE = compile_classifier_regex(
    r"^(I{1,3})\s+OSA\s*$", classifier_id="lawvm.finland.attachment_ir.osa"
)

# Schedule-entry header "Liite 1" / "Liite 2"; "liite" attachment/schedule.
_LIITE_RE = compile_classifier_regex(
    r"^Liite\s+(\d+)\s*$", classifier_id="lawvm.finland.attachment_ir.liite"
)

# Numbered paragraph "1. " / "12. " (digit(s) + dot + optional whitespace).
_PARA_NUM_RE = compile_classifier_regex(
    r"^(\d+)\.\s*", classifier_id="lawvm.finland.attachment_ir.para_num"
)

# Alpha item "a) " / "b) " (single lowercase letter + close paren).
_ITEM_ALPHA_RE = compile_classifier_regex(
    r"^([a-z])\)\s*", classifier_id="lawvm.finland.attachment_ir.item_alpha"
)

# --- Statute-spine markers (spine mode; see ``_looks_like_spine``) ----------
#
# These three arms recognise the Finnish operative-statute spine that Regime-A
# Finlex PDFs carry (e.g. ``2011/38`` Vna ilmanlaadusta) but that the appendix
# recogniser above flattens (design defects G1/G5/G6). They are ONLY consulted
# when ``_looks_like_spine`` fires; non-§ attachments never reach them, so the
# appendix path stays byte-for-byte unchanged (backward-compat requirement).

# Section mark "N §" / "24 §" / "4a §" / "1 §." — the canonical Finnish
# section shape. The label capture is the bare number (with optional single
# letter suffix, e.g. ``4a``), NEVER including ``§``, so
# ``normalized_label_key`` yields the same key replay's structure graft uses
# (mirrors ``profile/normalize._EMBEDDED_SECTION_MARK_RE``). Fixes G1: such
# lines currently fall through to the free-text ``P`` fallback.
_SECTION_RE = compile_classifier_regex(
    r"^(\d+[a-z]?)\s*§\.?\s*$",
    classifier_id="lawvm.finland.attachment_ir.section",
)

# Chapter header "N luku" / "1 LUKU" (case-insensitive on the ``luku`` token,
# word-boundary anchored so ``2 lukuisia`` never matches). Optional trailing
# chapter title is sliced from ``stripped[m.end():]`` by the caller. Fixes G6:
# emits a real ``CHAPTER`` IRNode that replay can target by ``.label``.
_LUKU_RE = compile_classifier_regex(
    r"^(\d+)\s+[Ll][Uu][Kk][Uu]\b",
    classifier_id="lawvm.finland.attachment_ir.luku",
)

# Numbered kohta "N)" — the real Finnish item form (``1)`` ``2)`` ``12)``),
# matched by NEITHER ``_ITEM_ALPHA_RE`` (letters only) NOR ``_PARA_NUM_RE``
# (needs a dot: ``N.``). Fixes G5: such kohta items currently fall through
# entirely.
_KOHTA_NUM_RE = compile_classifier_regex(
    r"^(\d+)\)\s*",
    classifier_id="lawvm.finland.attachment_ir.kohta_num",
)

# Em-dash separator "––––––––––––" (3+ em/en/ascii dashes). Marks a table
# boundary: either closes an open table block (rows already collected) or
# opens an empty marker TABLE node so the separator is owned in the IR
# (§0 total-accounting; not silently dropped).
_TABLE_SEP_RE = compile_classifier_regex(
    r"^[–—-]{3,}\s*$", classifier_id="lawvm.finland.attachment_ir.table_sep"
)

# Page number / running header: a bare digit or "219/2014"-style statute-id
# line carried by pdftotext as page furniture. Skipped (no IR node emitted).
# String-based check — avoids nested-backtracking quantifiers in regex form
# (``\d+(/\d+)?\s*$`` triggers the safety lint for variable-backtracking
# overlap; the check is trivially expressible as a string predicate).


def _is_page_num_line(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    # Either all digits, or "digits/digits".
    if "/" in s:
        left, _, right = s.partition("/")
        return left.isdigit() and right.isdigit()
    return s.isdigit()

# Table caption "Taulukko N" / "taulukko N" — opens a table block whose
# caption is captured as a HEADING child under the TABLE node.
_TAULUKKO_RE = compile_classifier_regex(
    r"^[Tt]aulukko\s+(\d+)\s*$", classifier_id="lawvm.finland.attachment_ir.taulukko"
)

# Row-cell splitter: 2+ spaces OR a tab. Used to split a table row line into
# cells. Reused at module scope (no per-loop compile).
_CELL_SPLIT_RE = compile_classifier_regex(
    r"\s{2,}|\t+", classifier_id="lawvm.finland.attachment_ir.cell_split"
)


# ---------------------------------------------------------------------------
# Mutable builder intermediary (IRNode is frozen; we accumulate during
# line-by-line parsing then freeze at the boundary via to_ir_node).
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Builder:
    """Mutable builder for an :class:`IRNode` tree.

    IRNode is a frozen dataclass; parsing pdftotext text needs to append
    continuation lines onto the current leaf's text and grow children
    incrementally, so we fabricate the tree in this mutable intermediary
    and freeze once via :meth:`to_ir_node` at the end.

    ``text_parts`` accumulates continuation fragments; ``text`` joins them
    with single spaces so the final IR node's text reads as flowing prose
    (pdftotext introduces arbitrary hard wraps that carry no semantic
    meaning — joining them restores the paragraph as a unit).
    """

    kind: IRNodeKind
    label: str | None = None
    text_parts: list[str] = field(default_factory=list)
    attrs: dict[str, Any] = field(default_factory=dict)
    children: list[_Builder] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(part for part in self.text_parts if part).strip()

    def append_text(self, segment: str) -> None:
        s = segment.strip()
        if s:
            self.text_parts.append(s)

    def to_ir_node(self) -> IRNode:
        return IRNode(
            kind=self.kind,
            label=self.label,
            text=self.text,
            attrs=dict(self.attrs) if self.attrs else {},
            children=tuple(child.to_ir_node() for child in self.children),
        )


# ---------------------------------------------------------------------------
# Predicates / classifiers (prefilters, per §1.11 — surface predicates
# only route into the typed builders; they do not authorise legal state).
# ---------------------------------------------------------------------------


def _is_caps_heading(stripped: str) -> bool:
    """Recognise an ALL-CAPS heading line.

    Accepts lines that have at least one cased alphabetic character, all of
    whose cased characters are upper-case, and are at least 3 characters
    long. Lines consisting solely of digits / punctuation never qualify
    (``"219/2014".isupper()`` is False because there are no cased chars;
    ``"--–-".isupper()`` is likewise False).
    """
    if len(stripped) < 3:
        return False
    if not stripped.isupper():
        return False
    return any(c.isalpha() for c in stripped)


def _split_row_cells(line: str) -> list[str]:
    """Split a table-row line into its cells (2+ spaces or tab separated)."""
    return [c.strip() for c in _CELL_SPLIT_RE.split(line) if c.strip()]


def _is_table_row(stripped: str) -> bool:
    """Recognise a table-row line: 2+ non-empty cells separated by 2+ spaces
    or a tab.

    Self-contained: belts-and-braces excludes lines already matched by a
    more specific structural / skip pattern, so a paragraph like
    ``70/157/ETY, 70/220/ETY, ...`` (single-space-separated, never tab or
    multi-space) is NOT misclassified as a table row.

    A cell-length guard (≤40 chars per cell) further rejects prose lines
    that happen to contain an accidental double-space — a real table cell
    is a short label/identifier/value, not a full prose fragment. This
    also classifies ALL-CAPS short-header rows (``COLUMN A   COLUMN B``)
    as table rows rather than ALL-CAPS headings, which is the correct
    behaviour for a table block opened by a ``Taulukko`` caption or
    bounded by ``–––`` separators.
    """
    if not stripped:
        return False
    if (
        _TABLE_SEP_RE.match(stripped)
        or _PARA_NUM_RE.match(stripped)
        or _ITEM_ALPHA_RE.match(stripped)
        or _OSA_RE.match(stripped)
        or _LIITE_RE.match(stripped)
        or _TAULUKKO_RE.match(stripped)
        or _is_page_num_line(stripped)
    ):
        return False
    cells = _split_row_cells(stripped)
    if len(cells) < 2:
        return False
    return all(len(c) <= 40 for c in cells)


def _is_header_row(cells: list[str]) -> bool:
    """Decide if a row should be emitted with ``HEADER_CELL`` children.

    Heuristic honouring Finlex attachment convention: header rows are short
    (≤40 chars per cell) and contain at least one ALL-CAPS cell. Covers
    e.g. ``NR`` / ``VAATIMUS`` / ``YKSIKKÖ``.
    """
    if not cells:
        return False
    if not all(len(c) <= 40 for c in cells):
        return False
    return any(c.isupper() and any(ch.isalpha() for ch in c) for c in cells)


# ---------------------------------------------------------------------------
# Spine detection + Title-case heading absorb (spine mode only)
# ---------------------------------------------------------------------------


def _looks_like_spine(text: str) -> bool:
    """Decide whether ``text`` is an operative-statute spine (spine mode) or a
    table/prose/appendix (appendix mode).

    A spine is recognised by the presence of at least one ``N §`` section
    mark on its own line. This is a *conservative* signal: non-§ attachments
    (tables, prose, ``Liite``/``Taulukko`` appendices) carry no bare ``N §``
    line and therefore never trip it, so they parse through the unchanged
    appendix path (the backward-compat requirement). The 6448.pdf-style
    ``VAATIMUKSET``/``N.``/``a)``/table attachments have no ``N §`` markers.

    Detection is line-based and side-effect-free; ``\\f`` page breaks are
    normalised the same way the parser normalises them, so a section mark on
    a page-break line still counts.
    """
    for raw in text.replace("\f", "\n").split("\n"):
        if _SECTION_RE.match(raw.strip()):
            return True
    return False


def _is_titlecase_heading(stripped: str) -> bool:
    """Recognise a per-§ Title-case heading line (spine mode).

    Finnish operative sections carry a short heading immediately under the
    ``N §`` mark (e.g. ``Lain tarkoitus`` under ``1 §``). Such a heading is a
    short line (Finnish convention: sentence-case, first word capitalised),
    NOT terminated by sentence punctuation, and NOT itself a structural
    marker. It is deliberately *not* ALL-CAPS (that is handled by the
    appendix ``_is_caps_heading`` arm, reused in spine mode for genuine
    ALL-CAPS chapter/part banners).
    """
    if not stripped or len(stripped) > 80:
        return False
    if stripped[-1] in ".:;":
        return False
    # First cased character must be upper-case (Title/sentence case).
    first_alpha = next((c for c in stripped if c.isalpha()), "")
    if not first_alpha or not first_alpha.isupper():
        return False
    # Exclude structural markers so a heading-shaped line that is really a
    # marker (``2 luku Otsikko`` would already be a CHAPTER) never absorbs.
    if (
        _SECTION_RE.match(stripped)
        or _LUKU_RE.match(stripped)
        or _KOHTA_NUM_RE.match(stripped)
        or _PARA_NUM_RE.match(stripped)
        or _ITEM_ALPHA_RE.match(stripped)
        or _OSA_RE.match(stripped)
        or _LIITE_RE.match(stripped)
        or _TAULUKKO_RE.match(stripped)
        or _is_page_num_line(stripped)
    ):
        return False
    # A heading is not a full prose sentence: reject long multi-clause lines
    # (they are body text, which becomes a positional SUBSECTION instead).
    return True


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def pdf_text_to_ir_node(
    text: str,
    *,
    source_ref: str = "",
    attachment_label: str = "",
) -> IRNode:
    """Parse ``pdftotext`` output of a Finlex attachment PDF into an IR tree.

    Recognised patterns (in dispatch order):

      1. Top-level division ``I OSA`` / ``II OSA``  → ``APPENDIX``, ``label="osa_I"``
      2. Schedule entry ``Liite N``                  → ``SCHEDULE``,  ``label="liite_N"``
      3. Table caption ``Taulukko N``                → ``TABLE`` (with ``HEADING`` caption child)
      4. Table separator ``–––`` (3+ dashes)         → table boundary (closes or opens ``TABLE``)
      5. ALL-CAPS heading lines                      → ``HEADING``
      6. Numbered paragraphs ``N. <text>``           → ``PARAGRAPH``, ``label="N"``
      7. Alpha items ``a) <text>``                   → ``ITEM``,      ``label="a"``
      8. Table row (cells split by 2+ spaces / tab)  → ``ROW`` / ``CELL`` or ``HEADER_CELL``
      9. Page number / running header                → skipped (no IR node)
     10. Anything else (unrecognised non-empty)      → continuation text on the
         open leaf, OR a fresh ``P`` node if no leaf is open (§0 total-accounting;
         §1.10 fail loud never silent-fallback).

    Returns a single root ``IRNode`` of kind ``HCONTAINER`` containing the
    full attachment structure. Unrecognised lines become typed ``P`` nodes
    carrying their text — never silently dropped.

    The parser is pure: it takes a string and returns an ``IRNode``; no I/O,
    no external state, no filesystem access. pdftotext's page-break form
    feed ``\\f`` is normalised to a newline boundary at entry, so page
    boundaries close the current paragraph leaf and surface naturally as
    structural paragraph breaks in the IR.
    """
    # --- Auto-detect spine mode vs appendix mode ----------------------------
    # A statute spine (``N §`` marks) is parsed into real SECTION/CHAPTER IR
    # (spine mode). Everything else — tables, prose, ``Liite``/``Taulukko``
    # appendices — parses through the unchanged appendix path below. This
    # dispatch is the ONLY change appendix inputs see: they never satisfy
    # ``_looks_like_spine`` so their behaviour is byte-for-byte preserved.
    if _looks_like_spine(text):
        return _spine_text_to_ir_node(
            text, source_ref=source_ref, attachment_label=attachment_label
        )

    # Normalise page breaks: pdftotext emits ``\f`` as a page boundary;
    # treating it as a blank line closes the current paragraph leaf so a
    # new paragraph starts on the next page's content.
    text = text.replace("\f", "\n")

    root_attrs: dict[str, Any] = {}
    if source_ref:
        root_attrs["source_ref"] = source_ref
    root = _Builder(
        IRNodeKind.HCONTAINER,
        label=attachment_label or None,
        attrs=root_attrs,
    )
    # Stack of open builders. Index 0 is root; deeper indices are nested.
    stack: list[_Builder] = [root]
    # The "current leaf" is whichever builder continuation-text should
    # append to (a ``PARAGRAPH``, ``ITEM``, or standalone ``P``).
    current_leaf: _Builder | None = None
    # When non-None, we are inside a table block (a ``TABLE`` builder) whose
    # rows will be emitted as ``ROW``/``CELL`` children. Either:
    #  - started by a ``Taulukko N`` caption;
    #  - started by a ``–––`` separator (boundary-marker TABLE with 0 rows);
    #  - auto-started when a table-row line appears outside any block.
    table_block: _Builder | None = None

    def close_paragraph() -> None:
        # Pop any open ``ITEM`` / ``PARAGRAPH`` off the stack so a sibling
        # ``PARAGRAPH`` or ``HEADING`` attaches at the right level. Leaves
        # ``APPENDIX`` / ``SCHEDULE`` / ``TABLE`` parents intact.
        nonlocal current_leaf
        while stack and stack[-1].kind in (IRNodeKind.PARAGRAPH, IRNodeKind.ITEM):
            stack.pop()
        current_leaf = None

    def close_table_block() -> None:
        nonlocal table_block
        table_block = None

    def current_paragraph() -> _Builder | None:
        for b in reversed(stack):
            if b.kind == IRNodeKind.PARAGRAPH:
                return b
        return None

    for raw in text.split("\n"):
        stripped = raw.strip()
        if not stripped:
            # Blank line / page-break boundary: close the current leaf so
            # subsequent plain text forms a fresh ``P`` node (when no
            # structural marker follows). The builder remains on the stack;
            # only the leaf-pointer is cleared.
            current_leaf = None
            continue

        # --- Skip: page number / running header ----------------------------
        if _is_page_num_line(stripped):
            continue

        # --- Top-level division "I OSA" -----------------------------------
        m = _OSA_RE.match(stripped)
        if m:
            close_paragraph()
            close_table_block()
            # Pop everything back to root, then push the new APPENDIX.
            del stack[1:]
            appendix = _Builder(
                IRNodeKind.APPENDIX,
                label=f"osa_{m.group(1)}",
                attrs={"osa_label": m.group(1), "source_text": stripped},
            )
            root.children.append(appendix)
            stack.append(appendix)
            continue

        # --- Schedule entry "Liite N" -------------------------------------
        m = _LIITE_RE.match(stripped)
        if m:
            close_paragraph()
            close_table_block()
            # Find or auto-create the parent APPENDIX. A ``Liite`` without
            # a preceding ``I OSA`` is a real shape (one-page attachments
            # sometimes skip the ``osa`` header); we auto-create the parent
            # with a typed witness so §1.3 (no child op falls back to
            # whole-node replacement) holds.
            if not any(b.kind == IRNodeKind.APPENDIX for b in stack):
                auto_appendix = _Builder(
                    IRNodeKind.APPENDIX,
                    label="osa_auto",
                    attrs={"auto_created": "no_osa_header_for_liite"},
                )
                root.children.append(auto_appendix)
                del stack[1:]
                stack.append(auto_appendix)
            else:
                # Pop ITEM / PARAGRAPH / SCHEDULE siblings, keep APPENDIX.
                while stack[-1].kind in (
                    IRNodeKind.SCHEDULE,
                    IRNodeKind.PARAGRAPH,
                    IRNodeKind.ITEM,
                ):
                    stack.pop()
            schedule = _Builder(
                IRNodeKind.SCHEDULE,
                label=f"liite_{m.group(1)}",
                attrs={"liite_label": m.group(1), "source_text": stripped},
            )
            stack[-1].children.append(schedule)
            stack.append(schedule)
            continue

        # --- Table separator "–––" ----------------------------------------
        if _TABLE_SEP_RE.match(stripped):
            # Boundary marker. Either closes an open table block (if one
            # exists) or opens an empty marker TABLE node so the separator
            # itself is owned in the IR (§0 total-accounting: never silently
            # dropped). The literal separator text is preserved in
            # ``attrs["source_text"]``.
            close_paragraph()
            if table_block is not None:
                close_table_block()
            else:
                marker_table = _Builder(
                    IRNodeKind.TABLE,
                    attrs={"boundary_marker": True, "source_text": stripped},
                )
                stack[-1].children.append(marker_table)
                table_block = marker_table
            continue

        # --- Table caption "Taulukko N" -----------------------------------
        m = _TAULUKKO_RE.match(stripped)
        if m:
            close_paragraph()
            close_table_block()
            caption_table = _Builder(
                IRNodeKind.TABLE,
                label=f"taulukko_{m.group(1)}",
                attrs={"caption": stripped},
            )
            table_block = caption_table
            stack[-1].children.append(caption_table)
            # Caption goes in as a HEADING child under the TABLE so the
            # text-content ownership is explicit.
            caption_table.children.append(
                _Builder(IRNodeKind.HEADING, text_parts=[stripped])
            )
            continue

        # --- Numbered paragraph "N. <text>" ------------------------------
        # Checked BEFORE _is_caps_heading so e.g. ``1. ABC`` starts a new
        # PARAGRAPH (label="1"), not a stray HEADING; ``_is_caps_heading``
        # without a numeric prefix still classifies genuine ALL-CAPS lines.
        m = _PARA_NUM_RE.match(stripped)
        if m:
            num = m.group(1)
            remainder = stripped[m.end():]
            close_paragraph()
            close_table_block()
            paragraph = _Builder(
                IRNodeKind.PARAGRAPH,
                label=num,
                attrs={"label_kind": "numeric", "source_text": m.group(0)},
            )
            paragraph.append_text(remainder)
            stack[-1].children.append(paragraph)
            stack.append(paragraph)
            current_leaf = paragraph
            continue

        # --- Alpha item "a) <text>" ---------------------------------------
        m = _ITEM_ALPHA_RE.match(stripped)
        if m:
            letter = m.group(1)
            remainder = stripped[m.end():]
            para = current_paragraph()
            if para is None:
                # No parent PARAGRAPH — auto-create one so the ITEM has its
                # typed parent per §1.3 (a child op must not fall back to
                # whole-node replacement of the schedule).
                auto_paragraph = _Builder(
                    IRNodeKind.PARAGRAPH,
                    label=None,
                    attrs={"auto_created": "no_paragraph_for_item"},
                )
                stack[-1].children.append(auto_paragraph)
                stack.append(auto_paragraph)
                para = auto_paragraph
            # Close any previously-opened ITEM under the paragraph so this
            # new ITEM is a sibling, not a child of the previous ITEM.
            while stack and stack[-1].kind == IRNodeKind.ITEM:
                stack.pop()
            item = _Builder(
                IRNodeKind.ITEM,
                label=letter,
                attrs={"label_kind": "alpha", "source_text": m.group(0)},
            )
            item.append_text(remainder)
            para.children.append(item)
            stack.append(item)
            current_leaf = item
            continue

        # --- Table row (multi-space / tab separated) ----------------------
        # Checked BEFORE _is_caps_heading so an ALL-CAPS short-header row
        # (``COLUMN A   COLUMN B``) becomes a ROW with HEADER_CELL children,
        # not a stray HEADING that would also close the open table block.
        if _is_table_row(stripped):
            # If no active table block, start one (a real table row appeared
            # outside of any separator/caption region).
            row_table = table_block
            if row_table is None:
                row_table = _Builder(
                    IRNodeKind.TABLE,
                    attrs={"auto_opened": "row_outside_separator"},
                )
                table_block = row_table
                stack[-1].children.append(row_table)
            cells = _split_row_cells(stripped)
            row = _Builder(IRNodeKind.ROW, attrs={"source_text": stripped})
            first_row = not any(
                c.kind == IRNodeKind.ROW for c in row_table.children
            )
            header_now = first_row and _is_header_row(cells)
            for cell_text in cells:
                cell_kind = IRNodeKind.HEADER_CELL if header_now else IRNodeKind.CELL
                row.children.append(_Builder(cell_kind, text_parts=[cell_text]))
            row_table.children.append(row)
            current_leaf = None
            continue

        # --- ALL-CAPS heading ---------------------------------------------
        # Last of the structural checks: a line that is genuinely ALL-CAPS,
        # longer than 3 chars, with at least one cased letter, and was not
        # matched by any of the patterns above (a PARAGRAPH ``N.`` prefix,
        # an ITEM ``a)`` prefix, or a multi-cell table row).
        if _is_caps_heading(stripped):
            close_paragraph()
            close_table_block()
            heading = _Builder(IRNodeKind.HEADING, text_parts=[stripped])
            stack[-1].children.append(heading)
            continue

        # --- Free text: continuation of current leaf OR a fresh P node ----
        # Continuation: when a paragraph / item / P was just opened, hard
        # wraps in the pdftotext output append to that leaf's text content
        # (joined with a single space at freeze time). When no leaf is open
        # (e.g. prose flowing directly under a SCHEDULE), the line becomes
        # a fresh standalone ``P`` node — §0 total-accounting forbids silent
        # drops; unrecognised non-empty input is typed.
        if current_leaf is not None:
            current_leaf.append_text(stripped)
        else:
            p_node = _Builder(IRNodeKind.P, text_parts=[stripped])
            stack[-1].children.append(p_node)
            current_leaf = p_node

    return root.to_ir_node()


# ---------------------------------------------------------------------------
# Spine-mode parser (operative statute spine → SECTION/CHAPTER IR).
# ---------------------------------------------------------------------------


def _spine_text_to_ir_node(
    text: str,
    *,
    source_ref: str = "",
    attachment_label: str = "",
) -> IRNode:
    """Parse an operative-statute spine into SECTION/CHAPTER IR.

    Emitted structure (fixes design defects G1/G5/G6):

      * ``N luku``  → ``CHAPTER``  ``label="N"`` (eId ``chp_N``); optional
        trailing Title-case chapter title absorbed as a ``HEADING`` child.
      * ``N §``     → ``SECTION``  ``label="N"`` (eId ``sec_N``); the label is
        the bare number (``normalized_label_key`` parity with replay's graft).
      * Per-§ Title-case heading line → ``HEADING`` child of the SECTION.
      * ``N)`` kohta → ``ITEM`` ``label="N"``, ``label_kind="numeric_kohta"``,
        child of the section's current SUBSECTION (or the section itself).
      * Positional body text → ``SUBSECTION`` (implicit ``1 mom.``); each
        blank-line-separated body block under a section opens the next
        positional SUBSECTION (``label="1"``, ``"2"`` …).
      * ALL-CAPS banner → ``HEADING`` (reuses the appendix ``_is_caps_heading``
        arm for OSA/part banners that a spine can still carry).

    Sections attach under the current CHAPTER when one is open, else directly
    under the root ``HCONTAINER`` (Regime-A chapterless statutes like the
    ``2011/38`` pilot). The eId scheme is ``part_N__chp_N__sec_N`` — recorded
    in ``attrs["eid"]`` on each structural node so Phase 1 (base-loader
    wiring) can graft without recomputation.
    """
    text = text.replace("\f", "\n")

    root_attrs: dict[str, Any] = {"spine_mode": True}
    if source_ref:
        root_attrs["source_ref"] = source_ref
    root = _Builder(
        IRNodeKind.HCONTAINER,
        label=attachment_label or None,
        attrs=root_attrs,
    )

    current_chapter: _Builder | None = None
    current_section: _Builder | None = None
    current_subsection: _Builder | None = None
    current_item: _Builder | None = None
    # Positional subsection counter, reset per section.
    subsec_counter = 0
    # True right after a `N §` mark, so the very next Title-case line is
    # absorbed as the section HEADING rather than opening a SUBSECTION.
    heading_pending = False
    # True after a blank line: the next body (non-kohta) line opens a fresh
    # positional SUBSECTION. Kohta lines ignore it (they stay in the intro
    # subsection so a `1) 2) 3)` list is not fragmented by pdftotext blanks).
    paragraph_break = False

    def _eid(section: _Builder | None, chapter: _Builder | None, sec_label: str) -> str:
        parts: list[str] = []
        if chapter is not None and chapter.label:
            parts.append(f"chp_{chapter.label}")
        parts.append(f"sec_{sec_label}")
        return "__".join(parts)

    def _open_subsection() -> _Builder:
        """Open a fresh positional SUBSECTION under the current section."""
        nonlocal current_subsection, subsec_counter
        subsec_counter += 1
        current_subsection = _Builder(
            IRNodeKind.SUBSECTION,
            label=str(subsec_counter),
            attrs={"label_kind": "positional", "positional": True},
        )
        if current_section is None:
            raise AssertionError("invariant violated: current_section is not None")
        current_section.children.append(current_subsection)
        return current_subsection

    def _body_subsection() -> _Builder:
        """Return the SUBSECTION a body line attaches under, opening a new one
        on a paragraph break (or when the section has none yet)."""
        nonlocal paragraph_break
        if current_subsection is None or paragraph_break:
            paragraph_break = False
            return _open_subsection()
        return current_subsection

    def _kohta_subsection() -> _Builder:
        """Return the SUBSECTION a kohta item attaches under. Kohta items
        cling to the current (intro) subsection so a `1) 2) 3)` list stays a
        single subsection even when pdftotext double-spaces the items; only if
        no subsection is open yet does one get created."""
        nonlocal paragraph_break
        paragraph_break = False
        if current_subsection is None:
            return _open_subsection()
        return current_subsection

    for raw in text.split("\n"):
        stripped = raw.strip()
        if not stripped:
            # Blank line: close any open kohta-item continuation so the next
            # kohta / body line is a sibling, and mark a paragraph boundary so
            # the next non-kohta body line opens a fresh positional
            # SUBSECTION. ``heading_pending`` is deliberately kept alive across
            # blanks: pdftotext routinely inserts a blank line between the
            # ``N §`` mark and its Title-case heading, so the heading must
            # still be absorbable after the gap.
            current_item = None
            paragraph_break = True
            continue

        if _is_page_num_line(stripped):
            continue

        # --- Chapter "N luku" ---------------------------------------------
        m = _LUKU_RE.match(stripped)
        if m:
            num = m.group(1)
            title = stripped[m.end():].strip()
            chapter = _Builder(
                IRNodeKind.CHAPTER,
                label=num,
                attrs={
                    "label_kind": "numeric",
                    "source_text": stripped,
                    "eid": f"chp_{num}",
                },
            )
            root.children.append(chapter)
            if title:
                chapter.children.append(
                    _Builder(IRNodeKind.HEADING, text_parts=[title])
                )
            current_chapter = chapter
            current_section = None
            current_subsection = None
            current_item = None
            subsec_counter = 0
            heading_pending = False
            paragraph_break = False
            continue

        # --- Section "N §" ------------------------------------------------
        m = _SECTION_RE.match(stripped)
        if m:
            num = m.group(1)
            section = _Builder(
                IRNodeKind.SECTION,
                label=num,
                attrs={
                    "label_kind": "numeric",
                    "source_text": stripped,
                    "eid": _eid(None, current_chapter, num),
                },
            )
            parent = current_chapter if current_chapter is not None else root
            parent.children.append(section)
            current_section = section
            current_subsection = None
            current_item = None
            subsec_counter = 0
            heading_pending = True
            paragraph_break = False
            continue

        # --- Per-§ Title-case heading absorb ------------------------------
        if (
            heading_pending
            and current_section is not None
            and _is_titlecase_heading(stripped)
        ):
            current_section.children.append(
                _Builder(IRNodeKind.HEADING, text_parts=[stripped])
            )
            heading_pending = False
            continue
        heading_pending = False

        # --- ALL-CAPS banner (part/chapter banner a spine may carry) ------
        if _is_caps_heading(stripped):
            target = current_section or current_chapter or root
            target.children.append(
                _Builder(IRNodeKind.HEADING, text_parts=[stripped])
            )
            continue

        # --- Numbered kohta "N)" ------------------------------------------
        m = _KOHTA_NUM_RE.match(stripped)
        if m and current_section is not None:
            num = m.group(1)
            remainder = stripped[m.end():]
            body = _kohta_subsection()
            item = _Builder(
                IRNodeKind.ITEM,
                label=num,
                attrs={"label_kind": "numeric_kohta", "source_text": m.group(0)},
            )
            item.append_text(remainder)
            body.children.append(item)
            current_item = item
            continue

        # --- Body text ----------------------------------------------------
        if current_item is not None:
            # Continuation of an open kohta item (pdftotext hard wrap).
            current_item.append_text(stripped)
            continue
        if current_section is not None:
            body = _body_subsection()
            body.append_text(stripped)
            continue
        # Preamble text before the first section: fresh P node so §0
        # total-accounting holds (never silently dropped).
        p_node = _Builder(IRNodeKind.P, text_parts=[stripped])
        root.children.append(p_node)

    return root.to_ir_node()


# ---------------------------------------------------------------------------
# Tree-walking helpers (test-visible; small enough to keep here rather than
# reach across to a different module's helper).
# ---------------------------------------------------------------------------


def iter_tree(node: IRNode) -> Iterator[IRNode]:
    """Pre-order iteration over an IRNode tree (yields the node itself, then
    each child subtree)."""
    yield node
    for child in node.children:
        yield from iter_tree(child)


def _qualified_source_ref(recorded: str, caller_prefix: str) -> str:
    """Qualify a canonical store's relative locator with the caller's prefix."""
    if not recorded:
        return caller_prefix
    if "://" in recorded or recorded.startswith("/"):
        return recorded
    if caller_prefix:
        return f"{caller_prefix.rstrip('/')}/{recorded.lstrip('/')}"
    return recorded


# ---------------------------------------------------------------------------
# Exact-source attachment-content evidence (non-authorizing)
# ---------------------------------------------------------------------------
#
# This carrier is deliberately outside the V1 origin/value plane.  It binds
# one already-extracted attachment text and its exact PDF bytes to the typed
# IR the existing parser produced.  It makes no legal/compartment disposition
# and does not authorize a V2 origin root.


class AttachmentTextParseRule(StrEnum):
    """The exact text parser route that produced an attachment IR tree."""

    PDF_TEXT_APPENDIX_V1 = "fi.attachment_text.appendix.v1"
    PDF_TEXT_SPINE_V1 = "fi.attachment_text.spine.v1"


class AttachmentAcquisitionUnavailableReason(StrEnum):
    MISSING_BYTES = "missing_bytes"
    EMPTY_TEXT = "empty_text"
    PDFTOTEXT_UNAVAILABLE = "pdftotext_unavailable"
    TEXT_NOT_DERIVED_FROM_BYTES = "text_not_derived_from_bytes"
    PARSE_RULE_MISMATCH = "parse_rule_mismatch"
    UNOWNED_INPUT_LINE = "unowned_input_line"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AttachmentAcquisitionUnavailable:
    """Typed non-positive outcome for one attachment-content construction."""

    reason: AttachmentAcquisitionUnavailableReason
    detail: str = ""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AttachmentParseAccounting:
    """Input/output accounting for one exact attachment text parse."""

    page_count: int
    owned_pages: int
    residual_pages: int
    source_line_count: int
    skipped_page_furniture_count: int
    owned_line_count: int
    text_length: int
    node_count: int
    node_counts_by_kind: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        for name, value in (
            ("page_count", self.page_count),
            ("owned_pages", self.owned_pages),
            ("residual_pages", self.residual_pages),
            ("source_line_count", self.source_line_count),
            ("skipped_page_furniture_count", self.skipped_page_furniture_count),
            ("owned_line_count", self.owned_line_count),
            ("text_length", self.text_length),
            ("node_count", self.node_count),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(f"attachment accounting {name} must be non-negative")
        if self.owned_pages + self.residual_pages != self.page_count:
            raise ValueError("attachment accounting page partition is not total")
        if self.source_line_count != (
            self.skipped_page_furniture_count + self.owned_line_count
        ):
            raise ValueError("attachment accounting line partition is not total")
        if type(self.node_counts_by_kind) is not tuple or any(
            type(item) is not tuple
            or len(item) != 2
            or type(item[0]) is not str
            or type(item[1]) is not int
            or item[1] < 0
            for item in self.node_counts_by_kind
        ):
            raise TypeError("attachment accounting kind counts must be typed pairs")
        if sum(count for _kind, count in self.node_counts_by_kind) != self.node_count:
            raise ValueError("attachment accounting node kind counts are not total")


_ATTACHMENT_CONTENT_SOURCE_DOMAIN = "fi.attachment_content.source.v1"
_ATTACHMENT_CONTENT_IR_DOMAIN = "fi.attachment_content.ir.v1"
_ATTACHMENT_CONTENT_EVIDENCE_DOMAIN = "fi.attachment_content.evidence.v1"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AttachmentContentEvidence:
    """Exact-source evidence for one attachment text parse.

    ``source_digest`` is the SHA-256 of the exact PDF bytes supplied by the
    acquisition owner; ``text_digest`` is the SHA-256 of the exact text handed
    to the parser.  The two are distinct operands: a platform-specific
    ``pdftotext`` producer/version is a named trust boundary, not silently
    re-run here.  The carrier records the parser route and the complete
    input/output accounting but makes no legal or compartment decision.

    This is exact-source qualification, not general attachment coverage.  It
    is a bridge operand for the owner-reserved V2 origin/value profile; when
    that owner lands a typed operative-attachment carrier, this evidence is
    replaced by (or consumed through) that carrier.  Until then it is used
    only by exact-source tests and must not authorize a legal state.
    """

    pdf_name: str
    attachment_label: str
    source_locator: str
    source_digest: str
    text_digest: str
    parse_rule: AttachmentTextParseRule
    ir: IRNode
    accounting: AttachmentParseAccounting
    source_root: str = field(init=False)
    ir_root: str = field(init=False)
    evidence_root: str = field(init=False)

    def __post_init__(self) -> None:
        from lawvm.substrate.roots import leaf_hash

        for name, value in (
            ("pdf_name", self.pdf_name),
            ("source_locator", self.source_locator),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"attachment evidence {name} must be non-empty text")
        if self.source_locator.rstrip("/").rsplit("/", 1)[-1] != self.pdf_name:
            raise ValueError(
                "attachment evidence pdf name does not match the source locator"
            )
        if type(self.attachment_label) is not str:
            raise TypeError("attachment evidence label must be text")
        if not _is_sha256_hex(self.source_digest):
            raise ValueError("attachment evidence source digest must be sha256 hex")
        if not _is_sha256_hex(self.text_digest):
            raise ValueError("attachment evidence text digest must be sha256 hex")
        if type(self.parse_rule) is not AttachmentTextParseRule:
            raise TypeError("attachment evidence parse rule must be typed")
        if type(self.ir) is not IRNode:
            raise TypeError("attachment evidence requires an exact IRNode")
        if type(self.accounting) is not AttachmentParseAccounting:
            raise TypeError("attachment evidence requires typed accounting")
        object.__setattr__(
            self,
            "source_root",
            leaf_hash(
                _ATTACHMENT_CONTENT_SOURCE_DOMAIN,
                {
                    "pdf_name": self.pdf_name,
                    "attachment_label": self.attachment_label,
                    "source_locator": self.source_locator,
                    "source_digest": self.source_digest,
                    "text_digest": self.text_digest,
                    "parse_rule": self.parse_rule.value,
                },
            ),
        )
        object.__setattr__(
            self,
            "ir_root",
            leaf_hash(_ATTACHMENT_CONTENT_IR_DOMAIN, self.ir.to_jsonable_dict()),
        )
        object.__setattr__(
            self,
            "evidence_root",
            leaf_hash(
                _ATTACHMENT_CONTENT_EVIDENCE_DOMAIN,
                {
                    "source_root": self.source_root,
                    "ir_root": self.ir_root,
                    "accounting": _attachment_accounting_projection(self.accounting),
                },
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AttachmentContentEvidenceCheck:
    """Independent recomputation of one exact attachment-content evidence."""

    evidence_root: str | None
    violations: tuple[str, ...]


def _attachment_accounting_projection(
    accounting: AttachmentParseAccounting,
) -> dict[str, object]:
    return {
        "page_count": accounting.page_count,
        "owned_pages": accounting.owned_pages,
        "residual_pages": accounting.residual_pages,
        "source_line_count": accounting.source_line_count,
        "skipped_page_furniture_count": accounting.skipped_page_furniture_count,
        "owned_line_count": accounting.owned_line_count,
        "text_length": accounting.text_length,
        "node_count": accounting.node_count,
        "node_counts_by_kind": [
            [kind, count] for kind, count in accounting.node_counts_by_kind
        ],
    }


def _attachment_text_parse_rule(text: str) -> AttachmentTextParseRule:
    return (
        AttachmentTextParseRule.PDF_TEXT_SPINE_V1
        if _looks_like_spine(text)
        else AttachmentTextParseRule.PDF_TEXT_APPENDIX_V1
    )


def _is_sha256_hex(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _attachment_tree_fragments(root: IRNode) -> tuple[str, ...]:
    fragments: list[str] = []
    for node in iter_tree(root):
        if node.text:
            fragments.append(node.text)
        for value in node.attrs.values():
            if isinstance(value, str) and value:
                fragments.append(value)
    return tuple(fragments)


def check_attachment_text_accounting(text: str, root: IRNode) -> tuple[str, ...]:
    """Check that every non-empty input line is owned by ``root``.

    Page furniture is the only declared skip family.  Every other non-empty
    line must be present in a node's text or string attribute, or in the
    matched structural prefix/remainder of a recognized line.  This is an
    input/output relation; it does not reparse the text.
    """
    fragments = _attachment_tree_fragments(root)

    def is_owned(line: str) -> bool:
        return any(line in fragment for fragment in fragments)

    structural_patterns = (
        _OSA_RE,
        _LIITE_RE,
        _TAULUKKO_RE,
        _PARA_NUM_RE,
        _ITEM_ALPHA_RE,
        _KOHTA_NUM_RE,
        _SECTION_RE,
        _LUKU_RE,
    )
    violations: list[str] = []
    for raw in text.replace("\f", "\n").split("\n"):
        stripped = raw.strip()
        if not stripped or _is_page_num_line(stripped):
            continue
        if _TABLE_SEP_RE.match(stripped):
            if not is_owned(stripped):
                violations.append(f"unowned_table_separator:{stripped[:80]}")
            continue
        matched_prefix = None
        for pattern in structural_patterns:
            match = pattern.match(stripped)
            if match is not None:
                matched_prefix = match.group(0)
                break
        if matched_prefix is None:
            if not is_owned(stripped):
                violations.append(f"unowned_text_line:{stripped[:80]}")
            continue
        remainder = stripped[len(matched_prefix) :]
        if not (
            is_owned(stripped)
            or (
                is_owned(matched_prefix)
                and (not remainder or is_owned(remainder))
            )
        ):
            violations.append(f"unowned_structural_line:{stripped[:80]}")
    return tuple(violations)


def _attachment_parse_accounting(
    text: str,
    root: IRNode,
) -> AttachmentParseAccounting:
    normalized = text.replace("\f", "\n")
    nonempty = tuple(line.strip() for line in normalized.split("\n") if line.strip())
    skipped = sum(1 for line in nonempty if _is_page_num_line(line))
    page_texts = text.split("\f") if text else ()
    owned_pages = sum(
        1
        for page in page_texts
        if any(
            line.strip() and not _is_page_num_line(line.strip())
            for line in page.split("\n")
        )
    )
    node_counts: dict[str, int] = {}
    node_count = 0
    for node in iter_tree(root):
        node_count += 1
        kind = str(node.kind.value)
        node_counts[kind] = node_counts.get(kind, 0) + 1
    return AttachmentParseAccounting(
        page_count=len(page_texts),
        owned_pages=owned_pages,
        residual_pages=len(page_texts) - owned_pages,
        source_line_count=len(nonempty),
        skipped_page_furniture_count=skipped,
        owned_line_count=len(nonempty) - skipped,
        text_length=len(text),
        node_count=node_count,
        node_counts_by_kind=tuple(sorted(node_counts.items())),
    )


def _attachment_content_evidence_from_parsed(
    *,
    text: str,
    pdf_bytes: bytes,
    pdf_name: str,
    attachment_label: str,
    source_locator: str,
    parse_rule: AttachmentTextParseRule,
    ir: IRNode,
) -> AttachmentContentEvidence | AttachmentAcquisitionUnavailable:
    """Build evidence from already-derived text/IR without re-parsing."""
    violations = check_attachment_text_accounting(text, ir)
    if violations:
        return AttachmentAcquisitionUnavailable(
            reason=AttachmentAcquisitionUnavailableReason.UNOWNED_INPUT_LINE,
            detail="; ".join(violations[:5]),
        )
    return AttachmentContentEvidence(
        pdf_name=pdf_name,
        attachment_label=attachment_label,
        source_locator=source_locator,
        source_digest=hashlib.sha256(pdf_bytes).hexdigest(),
        text_digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        parse_rule=parse_rule,
        ir=ir,
        accounting=_attachment_parse_accounting(text, ir),
    )


def build_attachment_content_evidence(
    *,
    text: str,
    pdf_bytes: bytes | None,
    pdf_name: str,
    attachment_label: str,
    source_locator: str,
    parse_rule: AttachmentTextParseRule | None = None,
) -> AttachmentContentEvidence | AttachmentAcquisitionUnavailable:
    """Bind one exact attachment text/PDF operand to the typed parser output.

    The caller supplies the text already extracted from the exact PDF bytes.
    This function does not acquire, decode, or re-extract the PDF.  It makes
    no legal/compartment disposition and is not a V2 origin constructor.
    """
    if not pdf_bytes:
        return AttachmentAcquisitionUnavailable(
            reason=AttachmentAcquisitionUnavailableReason.MISSING_BYTES,
            detail=source_locator,
        )
    if not text.strip():
        return AttachmentAcquisitionUnavailable(
            reason=AttachmentAcquisitionUnavailableReason.EMPTY_TEXT,
            detail=source_locator,
        )
    from lawvm.finland.pdf_text import pdf_to_text

    extracted = pdf_to_text(pdf_bytes)
    if extracted is None:
        return AttachmentAcquisitionUnavailable(
            reason=AttachmentAcquisitionUnavailableReason.PDFTOTEXT_UNAVAILABLE,
            detail=source_locator,
        )
    if extracted != text:
        return AttachmentAcquisitionUnavailable(
            reason=AttachmentAcquisitionUnavailableReason.TEXT_NOT_DERIVED_FROM_BYTES,
            detail=source_locator,
        )
    actual_rule = _attachment_text_parse_rule(text)
    if parse_rule is not None and parse_rule is not actual_rule:
        return AttachmentAcquisitionUnavailable(
            reason=AttachmentAcquisitionUnavailableReason.PARSE_RULE_MISMATCH,
            detail=f"expected {parse_rule.value}, actual {actual_rule.value}",
        )
    ir = pdf_text_to_ir_node(
        text,
        source_ref=source_locator,
        attachment_label=attachment_label,
    )
    return _attachment_content_evidence_from_parsed(
        text=text,
        pdf_bytes=pdf_bytes,
        pdf_name=pdf_name,
        attachment_label=attachment_label,
        source_locator=source_locator,
        parse_rule=actual_rule,
        ir=ir,
    )


def check_attachment_content_evidence(
    evidence: AttachmentContentEvidence,
    *,
    text: str,
    pdf_bytes: bytes | None,
) -> AttachmentContentEvidenceCheck:
    """Recompute one exact attachment-content evidence from its operands."""
    if type(evidence) is not AttachmentContentEvidence:
        raise TypeError("attachment-content check requires exact evidence")
    from lawvm.substrate.roots import leaf_hash

    violations: list[str] = []
    if not pdf_bytes:
        violations.append("missing_source_bytes")
        source_digest = ""
    else:
        source_digest = hashlib.sha256(pdf_bytes).hexdigest()
        if source_digest != evidence.source_digest:
            violations.append("source_digest_mismatch")
    text_digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if text_digest != evidence.text_digest:
        violations.append("text_digest_mismatch")
    from lawvm.finland.pdf_text import pdf_to_text

    extracted = pdf_to_text(pdf_bytes) if pdf_bytes else None
    if extracted is None:
        violations.append("pdftotext_unavailable")
    elif extracted != text:
        violations.append("text_not_derived_from_bytes")
    actual_rule = _attachment_text_parse_rule(text)
    if actual_rule is not evidence.parse_rule:
        violations.append("parse_rule_mismatch")
    recomputed_ir = pdf_text_to_ir_node(
        text,
        source_ref=evidence.source_locator,
        attachment_label=evidence.attachment_label,
    )
    if recomputed_ir != evidence.ir:
        violations.append("recomputed_ir_mismatch")
    accounting = _attachment_parse_accounting(text, recomputed_ir)
    if accounting != evidence.accounting:
        violations.append("accounting_root_mismatch")
    violations.extend(
        f"accounting:{item}"
        for item in check_attachment_text_accounting(text, recomputed_ir)
    )
    source_root = leaf_hash(
        _ATTACHMENT_CONTENT_SOURCE_DOMAIN,
        {
            "pdf_name": evidence.pdf_name,
            "attachment_label": evidence.attachment_label,
            "source_locator": evidence.source_locator,
            "source_digest": evidence.source_digest,
            "text_digest": evidence.text_digest,
            "parse_rule": evidence.parse_rule.value,
        },
    )
    ir_root = leaf_hash(
        _ATTACHMENT_CONTENT_IR_DOMAIN, evidence.ir.to_jsonable_dict()
    )
    evidence_root = leaf_hash(
        _ATTACHMENT_CONTENT_EVIDENCE_DOMAIN,
        {
            "source_root": source_root,
            "ir_root": ir_root,
            "accounting": _attachment_accounting_projection(evidence.accounting),
        },
    )
    if evidence.source_root != source_root:
        violations.append("source_root_mismatch")
    if evidence.ir_root != ir_root:
        violations.append("ir_root_mismatch")
    if evidence.evidence_root != evidence_root:
        violations.append("evidence_root_mismatch")
    return AttachmentContentEvidenceCheck(
        evidence_root=evidence_root if not violations else None,
        violations=tuple(violations),
    )


# ---------------------------------------------------------------------------
# Attachment PDF link extraction + IR supplement building
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class AttachmentPDFLink:
    """One attachment-PDF link found in the consolidated statute XML."""

    pdf_name: str
    """Bare filename, e.g. ``4484.pdf``."""
    href: str
    """Full href as stored in XML, e.g. ``media/4484.pdf``."""
    label: str
    """Human-readable label from the anchor text, e.g. ``Liitteet``."""


def extract_attachment_pdf_links(xml_bytes: bytes) -> "list[AttachmentPDFLink]":
    """Find ``<a href="media/N.pdf">`` links in consolidated XML.

    Walks ``<hcontainer name="attachments">`` → ``<hcontainer name="attachment">``
    → ``<content>`` → ``<p>`` → ``<a href="...">``. Returns one
    :class:`AttachmentPDFLink` per PDF-bearing anchor. Non-PDF media (.gif,
    .jpg) are transparently excluded — links with non-.pdf hrefs are skipped.
    """
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        return []
    links: list[AttachmentPDFLink] = []
    for anchor in root.iter():
        if _tag(anchor) != "a":
            continue
        if not _anchor_is_in_attachment_compartment(anchor):
            continue
        href = str(anchor.get("href") or "")
        if not href:
            continue
        # Extract bare filename from href
        name = href.rsplit("/", 1)[-1] if "/" in href else href
        if not name.lower().endswith(".pdf"):
            continue
        label = _collapse_text(anchor).strip()
        links.append(AttachmentPDFLink(pdf_name=name, href=href, label=label))
    return links


def _anchor_is_in_attachment_compartment(anchor: Any) -> bool:
    """Whether ``anchor`` sits anywhere inside the legal attachments compartment.

    The consolidated XML can carry PDF links in metadata, conclusions, or
    other documentary compartments.  The admitted attachment shapes include
    both ``attachments → attachment → content → p → a`` and a direct
    ``attachments → content → p → a`` (sometimes through an authorial-note
    container).  Only a link inside the legal ``attachments`` compartment is
    an attachment-content candidate; a document-wide ``href`` search would
    let documentary media into the operative attachment lane.
    """
    parent = anchor.getparent()
    while parent is not None:
        if _tag(parent) == "hcontainer" and parent.get("name") == "attachments":
            return True
        parent = parent.getparent()
    return False


@dataclass(frozen=True, slots=True)
class AttachmentIRSupplement:
    """Parsed attachment content as first-class LawVM IR.

    Built from ``read_attachment_media`` → ``pdf_to_text`` →
    ``pdf_text_to_ir_node``. The IR tree is the **pre-corrigendum**
    attachment content; corrigenda targeting attachment text apply against
    this IR via ``patch_ir_node_text`` (which rebuilds the frozen IRNode
    tree with corrected text nodes).
    """

    pdf_name: str
    ir: IRNode
    pdf_text_length: int
    """visible-text length of the pdftotext extraction."""
    source_ref: str
    """Locator for provenance, e.g. ``finlex://sd-cons/2002/1248/fin@20141291/media/6448.pdf``."""
    source_digest: str = ""
    """SHA-256 of PDF bytes read for this attempt, when they were read."""
    recorded_source_digest: str = ""
    """Canonical-store's recorded PDF digest; not verified against current bytes."""
    extraction_method: str = ""
    """Named producer of the IR, e.g. ``pdfplumber`` or ``pdftotext``."""
    content_evidence: AttachmentContentEvidence | None = None
    """Exact-source evidence for the text path, when that path produced it."""

    def __post_init__(self) -> None:
        if type(self.pdf_name) is not str or not self.pdf_name.strip():
            raise ValueError("attachment supplement pdf name must be non-empty")
        if type(self.ir) is not IRNode:
            raise TypeError("attachment supplement requires an exact IRNode")
        if type(self.pdf_text_length) is not int or self.pdf_text_length < 0:
            raise ValueError("attachment supplement text length must be non-negative")
        if type(self.source_ref) is not str:
            raise TypeError("attachment supplement source ref must be text")
        for name, value in (
            ("source_digest", self.source_digest),
            ("recorded_source_digest", self.recorded_source_digest),
        ):
            if value and not _is_sha256_hex(value):
                raise ValueError(
                    f"attachment supplement {name} must be empty or sha256 hex"
                )
        if type(self.extraction_method) is not str:
            raise TypeError("attachment supplement extraction method must be text")
        if (
            self.content_evidence is not None
            and type(self.content_evidence) is not AttachmentContentEvidence
        ):
            raise TypeError(
                "attachment supplement content evidence must be exact or None"
            )


def build_attachment_ir_supplements(
    *,
    cs: Any,
    sid: str,
    links: "list[AttachmentPDFLink]",
    source_ref_prefix: str = "",
) -> "list[AttachmentIRSupplement]":
    """Fetch and parse each attachment PDF into LawVM IR.

    For each link: read attachment bytes via ``cs.read_attachment_media``,
    verify any checked-in canonical IR against the selected bytes' digest,
    then extract layout via ``pdfplumber`` (tables/footnotes/body-separation),
    parse to IR via ``layout_to_ir_node``. Falls back to ``pdftotext`` +
    ``pdf_text_to_ir_node`` when pdfplumber fails — the pdftotext path
    doesn't produce TABLE/ROW/CELL structure but still builds a typed IR
    tree (§1.8 honest accounting: no invented sourcery).
    """
    from lawvm.finland.ir_serialize import (
        load_attachment_ir_record,
        load_cached_ir,
        store_cached_ir,
    )
    from lawvm.finland.pdf_layout import extract_pdf_layout, layout_to_ir_node
    from lawvm.finland.pdf_text import pdf_to_text

    def _text_length(node: IRNode) -> int:
        return len(node.text) + sum(_text_length(child) for child in node.children)

    def _supplement(
        *,
        pdf_name: str,
        ir: IRNode,
        source_ref: str,
        text_length: int | None = None,
        source_digest: str = "",
        recorded_source_digest: str = "",
        extraction_method: str = "",
        content_evidence: AttachmentContentEvidence | None = None,
    ) -> AttachmentIRSupplement:
        return AttachmentIRSupplement(
            pdf_name=pdf_name,
            ir=ir,
            pdf_text_length=_text_length(ir) if text_length is None else text_length,
            source_ref=source_ref,
            source_digest=source_digest,
            recorded_source_digest=recorded_source_digest,
            extraction_method=extraction_method,
            content_evidence=content_evidence,
        )

    supplements: list[AttachmentIRSupplement] = []
    for link in links:
        source_ref = f"{source_ref_prefix}/{link.pdf_name}" if source_ref_prefix else link.pdf_name

        # The checked-in canonical IR is the authoritative projection artifact.
        # Verify the selected media bytes against its recorded digest before
        # using it; a stale/mismatched artifact falls back to parsing the
        # current bytes. This avoids re-extraction without letting trusted IR
        # outrun the exact source.
        canonical = load_attachment_ir_record(sid, link.pdf_name)
        pdf_bytes = cs.read_attachment_media(sid, link.pdf_name)
        if canonical is not None:
            if (
                pdf_bytes
                and canonical.pdf_sha256
                and hashlib.sha256(pdf_bytes).hexdigest()
                != canonical.pdf_sha256
            ):
                # The checked-in IR describes a different artifact than the
                # bytes this attempt selected. Do not let trusted IR outrun
                # the exact source; parse the current bytes below.
                canonical = None
            else:
                supplements.append(
                    _supplement(
                        pdf_name=link.pdf_name,
                        ir=canonical.ir,
                        source_ref=_qualified_source_ref(
                            canonical.source_ref,
                            source_ref_prefix,
                        ),
                        source_digest=(
                            hashlib.sha256(pdf_bytes).hexdigest()
                            if pdf_bytes
                            else ""
                        ),
                        recorded_source_digest=canonical.pdf_sha256,
                        extraction_method=canonical.extraction_method,
                    )
                )
                continue

        if not pdf_bytes:
            continue

        # A non-git, content-addressed cache makes repeated projection/profile
        # runs byte-stable without retaining a parsed PDF root in a process-wide
        # cache.  The PDF digest is the key; source_ref remains the current
        # caller-owned evidence locator.
        cached = load_cached_ir(pdf_bytes)
        if cached is not None:
            cached_ir, cached_meta = cached
            cached_length = cached_meta.get("pdf_text_length")
            text_length = cached_length if isinstance(cached_length, int) else None
            supplements.append(
                _supplement(
                    pdf_name=link.pdf_name,
                    ir=cached_ir,
                    source_ref=source_ref,
                    text_length=text_length,
                    source_digest=hashlib.sha256(pdf_bytes).hexdigest(),
                    extraction_method=str(cached_meta.get("extraction_method") or ""),
                )
            )
            continue

        # Prefer deterministic pdfplumber extraction (tables/footnotes
        # separated as structured IR). Fall back to pdftotext when
        # pdfplumber fails (encrypted/scanned/corrupted PDFs).
        layout = extract_pdf_layout(pdf_bytes)
        if layout is not None and (layout.body_blocks or layout.tables):
            ir = layout_to_ir_node(layout, source_ref=source_ref)
            text_len = sum(len(b.text) for b in layout.body_blocks)
            store_cached_ir(
                pdf_bytes,
                ir,
                pdf_name=link.pdf_name,
                source_ref=source_ref,
                extraction_method=layout.extraction_method,
                pdf_text_length=text_len,
            )
            supplements.append(
                _supplement(
                    pdf_name=link.pdf_name,
                    ir=ir,
                    text_length=text_len,
                    source_ref=source_ref,
                    source_digest=hashlib.sha256(pdf_bytes).hexdigest(),
                    extraction_method=layout.extraction_method,
                )
            )
        else:
            text = pdf_to_text(pdf_bytes)
            if not text:
                continue
            ir = pdf_text_to_ir_node(text, source_ref=source_ref, attachment_label=link.label)
            evidence = _attachment_content_evidence_from_parsed(
                text=text,
                pdf_bytes=pdf_bytes,
                pdf_name=link.pdf_name,
                attachment_label=link.label,
                source_locator=source_ref,
                parse_rule=_attachment_text_parse_rule(text),
                ir=ir,
            )
            store_cached_ir(
                pdf_bytes,
                ir,
                pdf_name=link.pdf_name,
                source_ref=source_ref,
                extraction_method="pdftotext",
                pdf_text_length=len(text),
            )
            supplements.append(
                _supplement(
                    pdf_name=link.pdf_name,
                    ir=ir,
                    text_length=len(text),
                    source_ref=source_ref,
                    source_digest=hashlib.sha256(pdf_bytes).hexdigest(),
                    extraction_method="pdftotext",
                    content_evidence=(
                        evidence
                        if type(evidence) is AttachmentContentEvidence
                        else None
                    ),
                )
            )
    return supplements


# ---------------------------------------------------------------------------
# Co-located identity / tag abstraction helpers
# ---------------------------------------------------------------------------

def _tag(el: Any) -> str:
    """Return the local-name of an lxml element's tag, or ``""`` for comments."""
    if hasattr(el, "tag") and isinstance(el.tag, str):
        return el.tag.rsplit("}", 1)[-1] if "}" in el.tag else el.tag
    return ""


def _collapse_text(el: Any) -> str:
    """Collapse all descendant text of an lxml element into one string."""
    return " ".join(t.strip() for t in el.itertext()) if hasattr(el, "itertext") else ""
