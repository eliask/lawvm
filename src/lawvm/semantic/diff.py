from functools import lru_cache
import re

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.semantic.align import align_semantic_facets, align_semantic_trees
from lawvm.semantic.model import (
    SemanticDiffEvent,
    SemanticDiffResult,
    SemanticDiffStats,
    SemanticPath,
    SemanticStructureNode,
    _node_wording_facet,
    is_semantic_facet_kind,
)
from lawvm.semantic.projection import PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE

# Non-repeal residual.  One side looked empty only because projection dropped
# unrecognized structure, so an editorial_repeal_notice agreement is false.
DROPPED_UNRECOGNIZED_STRUCTURE_RESIDUAL = "projection_dropped_unrecognized_structure"

_HEADING_ATTRIBUTION_RE = compile_classifier_regex(
    r"\s*\(\d{1,2}\.\d{1,2}\.\d{4}/\d+\)\s*$",
    classifier_id="semantic.diff.heading_attribution",
    enable_prefilter=False,
)
_DASH_VARIANTS_RE = compile_classifier_regex(
    r"[\u2010-\u2015\u2212\uFE58\uFE63\uFF0D\u00AD]",
    classifier_id="semantic.diff.dash_variants",
    enable_prefilter=False,
)
_ORDINAL_LABEL_RE = compile_classifier_regex(
    r"^\d+[a-zäöå]?$",
    re.IGNORECASE,
    classifier_id="semantic.diff.ordinal_label",
    enable_prefilter=False,
)
_SECTION_LABEL_SPACING_RE = compile_classifier_regex(
    r"§\s+",
    classifier_id="semantic.diff.section_label_spacing",
    enable_prefilter=False,
)
_MOMENTTI_ORDINAL_PREFIX_RE = compile_classifier_regex(
    r"^\s*([0-9]+[a-zäöå]?)\.\s+",
    re.IGNORECASE,
    classifier_id="semantic.diff.momentti_ordinal_prefix",
    enable_prefilter=False,
)
_SECTION_SIGN_SPACING_RE = compile_classifier_regex(
    r"\s*§\s*",
    classifier_id="semantic.diff.section_sign_spacing",
    enable_prefilter=False,
)
_SECTION_SUFFIX_SPACING_RE = compile_classifier_regex(
    r"§\s*:\s+([A-Za-zÅÄÖåäö]+)",
    classifier_id="semantic.diff.section_suffix_spacing",
    enable_prefilter=False,
)
_DIGIT_SLASH_SPACING_RE = compile_classifier_regex(
    r"(?<=\d)\s*/\s*(?=\d)",
    classifier_id="semantic.diff.digit_slash_spacing",
    enable_prefilter=False,
)
_DOT_LEADER_RE = compile_classifier_regex(
    r"\.{3,}",
    classifier_id="semantic.diff.dot_leader",
    enable_prefilter=False,
)
_CHEMICAL_LIST_QUALIFIER_TAIL_RE = compile_classifier_regex(
    r"\s*(?:tämän luettelon aineiden suolat mikäli sellaisten olemassaol|tässä mainittuja aineita sisältävät valmisteet lukuun ottama).*$",
    flags=re.IGNORECASE,
    classifier_id="semantic.diff.chemical_list_qualifier_tail",
    enable_prefilter=False,
)
_DEGREE_C_SPACING_RE = compile_classifier_regex(
    r"(?<=\d)\s*[oº˚°]\s*C\b",
    classifier_id="semantic.diff.degree_c_spacing",
    enable_prefilter=False,
)
# Historical Finlex exports occasionally serialize the degree sign as the
# Scandinavian ``ø`` glyph (for example ``60ø framåt``) alongside the usual
# ``º``/``˚`` variants.  Keep this comparison-only and bounded to a glyph
# immediately following a digit and ending at a token boundary; an ordinary
# ``ø`` in a word must never be rewritten.  This helper owns presentation
# equality only and is not used by parsing, payload normalization, or replay.
_DEGREE_GLYPH_RE = compile_classifier_regex(
    r"(?<=\d)[º˚°ø](?=\s|[.,;:!?()\[\]{}]|$)",
    classifier_id="semantic.diff.degree_glyph",
)
_DOUBLE_QUOTE_VARIANTS_RE = compile_classifier_regex(
    r'[\u201c\u201d\u201e\u201f\u2033\u2036]',
    classifier_id="semantic.diff.double_quote_variants",
    enable_prefilter=False,
)
_SINGLE_QUOTE_VARIANTS_RE = compile_classifier_regex(
    r"[\u2018\u2019\u201a\u201b\u2032\u2035]",
    classifier_id="semantic.diff.single_quote_variants",
    enable_prefilter=False,
)
# Older Finlex body serializers split a vehicle-category token (``M 1`` /
# ``N 2``) or a squared speed unit (``m/s 2``) at the same place as a normal
# word space.  These are bounded comparison-only presentation folds: they do
# not enter parsing, target resolution, or replay, and the category/unit
# vocabulary is deliberately small so ordinary prose is left alone.
_VEHICLE_CATEGORY_SPACING_RE = compile_classifier_regex(
    r"\b([LMNO])\s+([1-9][0-9]?)\b",
    classifier_id="semantic.diff.vehicle_category_spacing",
)
_SQUARED_SPEED_UNIT_SPACING_RE = compile_classifier_regex(
    r"\b(m/s|km/h)\s+2\b",
    re.IGNORECASE,
    classifier_id="semantic.diff.squared_speed_unit_spacing",
)
_DOUBLE_QUOTE_RUN_RE = compile_classifier_regex(
    r'"{2,}',
    classifier_id="semantic.diff.double_quote_run",
)
_SPACE_BEFORE_PUNCTUATION_RE = compile_classifier_regex(
    r"\s+([.,;:)])",
    classifier_id="semantic.diff.space_before_punctuation",
    enable_prefilter=False,
)
_HYPHEN_SPACED_BOTH_RE = compile_classifier_regex(
    r"(\w)\s+-\s+(\w)",
    classifier_id="semantic.diff.hyphen_spaced_both",
    enable_prefilter=False,
)
_HYPHEN_SPACED_LEFT_RE = compile_classifier_regex(
    r"(\w)\s+-(\w)",
    classifier_id="semantic.diff.hyphen_spaced_left",
    enable_prefilter=False,
)
_HYPHEN_SPACED_RIGHT_RE = compile_classifier_regex(
    r"(\w)-\s+(\w)",
    classifier_id="semantic.diff.hyphen_spaced_right",
    enable_prefilter=False,
)
_COMPOUND_HYPHEN_RE = compile_classifier_regex(
    r"(\w)-(\w)",
    classifier_id="semantic.diff.compound_hyphen",
    enable_prefilter=False,
)

def _normalize_heading_for_diff(text: str) -> str:
    """Strip trailing period and Finlex attribution suffix for heading comparison.

    Also normalizes Unicode dash variants (em-dash, en-dash, etc.) to ASCII hyphen,
    consistent with _normalize_wording_for_diff. Year-range headings like
    "2012—2016" vs "2012–2016" differ only in dash variant and should compare equal.

    Additionally canonicalizes whitespace around the § label. This handles both
    oracle presentation padding ("2 §          Title" vs clean "2 § Title") and
    source serialization that glues the sign to the number ("2§ Title" vs
    "2 § Title"). These are the same presentation artifact and must not become
    a substantive heading mismatch when the heading content is identical.
    """
    text = _HEADING_ATTRIBUTION_RE.sub("", text)
    text = _DASH_VARIANTS_RE.sub("-", text)
    # Canonicalize both sides of the section sign. The comparison waist owns
    # this presentation rule; legal-state labels remain untouched.
    text = _SECTION_SIGN_SPACING_RE.sub(" § ", text)
    return text.rstrip(". ")


def _strip_momentti_ordinal_prefix(text: str, label: str) -> str:
    """Strip a leading momentti ordinal prefix that duplicates the unit's own label.

    Finlex renders a momentti's wording with its own ordinal number prefixed
    (``"1. <text>"``) while LawVM replay carries that number only in the label /
    badge.  The prefix is therefore presentational noise redundant with the
    momentti label, which is compared separately.

    Label-aware on purpose: strips only when the leading ``N.`` (or ``N a.``)
    exactly equals ``label``.  This avoids masking a genuine leading number — a
    date like ``"1. tammikuuta"`` or a list item ``"3. kohta"`` under a
    differently-numbered momentti — which would NOT match the unit's own label.
    """
    if not label:
        return text
    m = _MOMENTTI_ORDINAL_PREFIX_RE.match(text)
    if m and m.group(1).lower() == label.lower():
        return text[m.end():]
    return text


@lru_cache(maxsize=8192)
def _normalize_wording_for_diff(text: str, label: str = "") -> str:
    """Normalize encoding artifacts for wording comparison.

    Normalizes:
    - Leading momentti ordinal prefix that duplicates the unit's own ``label``
      (Finlex renders ``"1. <text>"``; LawVM carries the number in the badge only).
      Label-aware: stripped only when the leading number equals ``label``.
    - Unicode dash variants → ASCII hyphen (em-dash, en-dash, etc. are equivalent)
    - Space around § signs (5§:ssä vs 5 §:ssä)
    - Presentation spaces in § inflection suffixes and numeric citations
      (40 §: n vs 40 §:n, 216/ 69 vs 216/69)
    - Quote mark variants (curly quotes → ASCII quotes)
    - Bounded legacy vehicle-category/unit token spacing (``M 1`` → ``M1``,
      ``m/s 2`` → ``m/s2``) and doubled ASCII quote runs
    - Degree-sign presentation variants after digits (20 o C vs 20°C)
    - Trailing whitespace before punctuation (artifact of some serializers)
    - Space before/after hyphens in compounds (EU -asianajaja → EU-asianajaja)
    - Line-break hyphenation artifacts (jalostuskel-poisiksi → jalostuskelpoisiksi).
      Also collapses Finnish compound-word hyphen variants (vuokra-alue = vuokraalue).
      Safe: coordination hyphens (myynti- tai) have adjacent spaces and don't match.
    - Trailing Finlex amendment attribution suffixes like ``(9.7.1982/540)``

    Preserves verbatim text in emitted diff events.
    """
    text = _strip_momentti_ordinal_prefix(text, label)
    text = _DASH_VARIANTS_RE.sub("-", text)
    text = _SECTION_SIGN_SPACING_RE.sub(" § ", text)
    text = _SECTION_SUFFIX_SPACING_RE.sub(r"§:\1", text)
    text = _DIGIT_SLASH_SPACING_RE.sub("/", text)
    # Dot leaders in oracle table/fee schedule formatting (presentation only;
    # "henkilö.........." for alignment in printed decisions). Safe for comparison
    # because we only use in _normalize_*_for_diff which is for semantic diff stats.
    text = _DOT_LEADER_RE.sub("", text)
    # Greek letter variants common in FI chemical lists (presentation/form in
    # convention appendices). Normalize to consistent form for comparison.
    # (Not universal; motivated by FI oracle but harmless general transform.)
    text = text.replace("α", "alpha").replace("β", "beta").replace("γ", "gamma")
    text = text.replace("Α", "Alpha").replace("Β", "Beta")
    # Common list qualifier boilerplate normalization for chemical/controlled
    # substance lists (salts, preparations notes). FI oracle presentation.
    text = _CHEMICAL_LIST_QUALIFIER_TAIL_RE.sub("", text)
    text = _DEGREE_C_SPACING_RE.sub("°C", text)
    text = _DEGREE_GLYPH_RE.sub("°", text)
    text = _DOUBLE_QUOTE_VARIANTS_RE.sub('"', text)  # curly/fancy → ASCII "
    text = _SINGLE_QUOTE_VARIANTS_RE.sub("'", text)  # curly single → ASCII '
    text = text.replace("''", '"')
    text = _DOUBLE_QUOTE_RUN_RE.sub('"', text)
    text = _VEHICLE_CATEGORY_SPACING_RE.sub(r"\1\2", text)
    text = _SQUARED_SPEED_UNIT_SPACING_RE.sub(
        lambda match: f"{match.group(1)}2", text
    )
    text = _SPACE_BEFORE_PUNCTUATION_RE.sub(r"\1", text)
    text = _SECTION_SUFFIX_SPACING_RE.sub(r"§:\1", text)
    text = _HYPHEN_SPACED_BOTH_RE.sub(r"\1-\2", text)  # "EU - asianajaja" → "EU-asianajaja"
    text = _HYPHEN_SPACED_LEFT_RE.sub(r"\1-\2", text)  # "EU -asianajaja" → "EU-asianajaja"
    text = _HYPHEN_SPACED_RIGHT_RE.sub(r"\1-\2", text)  # "2- kohdassa" → "2-kohdassa"
    text = _COMPOUND_HYPHEN_RE.sub(r"\1\2", text)
    text = _HEADING_ATTRIBUTION_RE.sub("", text)
    text = text.rstrip(". ")  # trailing period presence varies between sources
    return text.strip()


def _normalize_aligned_wording(text: str, label: str, match_basis: str) -> str:
    """Normalize wording after a comparison-only content/sequence pairing.

    A malformed oracle list may retain a printed ordinal in the wording while
    replay stores it in the structural label.  The alignment basis is the
    typed witness that permits removing that one presentation prefix; ordinary
    exact-label comparisons remain label-aware and unchanged.
    """

    normalized = _normalize_wording_for_diff(text, label)
    if match_basis in {"content_anchor", "sequence_alignment"}:
        normalized = _MOMENTTI_ORDINAL_PREFIX_RE.sub("", normalized, count=1)
    return normalized


_REPEAL_LABEL_BASES = frozenset({"editorial_repeal_notice", "repeal_placeholder"})


def _is_repeal_indicator(node: SemanticStructureNode) -> bool:
    """True when a node signals repeal — either editorial kumottu or LawVM placeholder."""
    return node.label_basis in _REPEAL_LABEL_BASES


def _has_retained_wording(node: SemanticStructureNode) -> bool:
    if (node.text or "").strip():
        return True
    return any((facet.text or "").strip() for facet in node.facets)


def _empty_because_projection_dropped_structure(
    node: SemanticStructureNode | None,
) -> bool:
    """True when this node has no retained wording because projection dropped some.

    A num-only repeal placeholder has no wording and no drop token, so it stays
    a repeal witness.  Retained wording (including a real kumottu notice) is
    not this case, even if a sibling was dropped.
    """
    if node is None or _has_retained_wording(node):
        return False
    if PROJECTION_DROPPED_UNRECOGNIZED_STRUCTURE in node.defects:
        return True
    return any(
        _empty_because_projection_dropped_structure(child) for child in node.children
    )


def _confirmed_repeal_agreement(
    left: SemanticStructureNode, right: SemanticStructureNode
) -> bool:
    if _is_repeal_indicator(left) and (
        _is_repeal_indicator(right) or _is_editorial_or_empty_shell(right)
    ):
        return True
    return _is_repeal_indicator(right) and (
        _is_repeal_indicator(left) or _is_editorial_or_empty_shell(left)
    )


def _false_repeal_from_dropped_structure(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
) -> bool:
    if left is not None and right is not None and _confirmed_repeal_agreement(left, right):
        return _empty_because_projection_dropped_structure(
            left
        ) or _empty_because_projection_dropped_structure(right)
    present = left if left is not None else right
    return (
        present is not None
        and present.label_basis == "editorial_repeal_notice"
        and _empty_because_projection_dropped_structure(present)
    )


def _is_editorial_or_empty_shell(node: SemanticStructureNode) -> bool:
    """True when a node is editorial noise or an empty shell (expired temp law).

    A node qualifies if:
    - It has no text, no facets with text, and no children with text (empty shell), OR
    - It is itself an editorial_repeal_notice or repeal_placeholder, OR
    - All of its children are editorial/empty shells (parent of editorial-only subtree)
    """
    if node.label_basis in _REPEAL_LABEL_BASES:
        return True
    # Finlex's XML serializer frequently preserves alignment/newline padding in
    # an otherwise empty oracle shell.  Whitespace is not visible legal text;
    # treating it as substantive here turns a presentation-only shell into a
    # missing-unit diff and inflates both structural and wording residuals.
    has_own_text = bool((node.text or "").strip()) or any(
        bool((facet.text or "").strip()) for facet in node.facets
    )
    if has_own_text:
        return False
    if not node.children:
        return True  # no text, no children = empty shell
    return all(_is_editorial_or_empty_shell(c) for c in node.children)


_DOT_LEADER_TEXT_RE = compile_classifier_regex(
    r'^[\w\säöåÄÖÅ,() -]{0,500}\.{3,80}$',
    classifier_id="semantic.diff.dot_leader_text",
    enable_prefilter=True,
)


def _is_presentation_artifact_text(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if len(stripped) >= 2 and all(ch == "." for ch in stripped):
        return True
    return bool(_DOT_LEADER_TEXT_RE.match(stripped))


def _is_presentation_artifact(node: SemanticStructureNode) -> bool:
    """True for oracle-only presentation artifacts (ws padding after §, dot-leader
    table rows in old fee schedules/decisions, empty formatting units).

    These cause "structure" diffs in tree comparison (extra units/facets from
    how Finlex renders printed tables or padded headings) but have no legal
    semantic content. Treating them as editorial allows bench metrics to report
    low structure err for cases that are text-identical at content level (low lev).
    Only oracle side (right) typically has them.
    """
    if node is None:
        return False
    # Check own text or facets
    texts = [node.text or ""] + [f.text or "" for f in node.facets]
    for t in texts:
        if not _is_presentation_artifact_text(t):
            return False
    # If no real text, or all children are also artifacts
    if not node.children:
        return True
    return all(_is_presentation_artifact(c) for c in node.children)


def semantic_diff_stats(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
) -> SemanticDiffStats:
    structural = 0
    label = 0
    text = 0
    editorial = 0

    def visit(node) -> None:
        nonlocal structural, label, text, editorial
        if node is None:
            return
        lhs = node.left
        rhs = node.right
        if lhs is None or rhs is None:
            present = lhs if lhs is not None else rhs
            if present is not None and is_semantic_facet_kind(present.kind):
                # facets that are pure presentation ws/dots count editorial not text
                if _is_presentation_artifact(present):
                    editorial += 1
                else:
                    text += 1
            elif present is not None and _is_repeal_indicator(present):
                if _false_repeal_from_dropped_structure(lhs, rhs):
                    structural += 1
                else:
                    editorial += 1
                return
            elif present is not None and _is_editorial_or_empty_shell(present):
                editorial += 1
                return
            elif present is not None and _is_presentation_artifact(present):
                editorial += 1
                return
            else:
                structural += 1
            return
        # Both sides present: if both confirm repeal, skip entirely.
        # An empty side caused by dropped unrecognized structure is not a
        # repeal witness; count that as structure, not editorial repeal.
        if _is_repeal_indicator(lhs) or _is_repeal_indicator(rhs):
            if _confirmed_repeal_agreement(lhs, rhs):
                if _false_repeal_from_dropped_structure(lhs, rhs):
                    structural += 1
                else:
                    editorial += 1
                return
            # One side repealed, other has real content — genuine disagreement
        if lhs.kind != rhs.kind:
            structural += 1
        elif (lhs.label != rhs.label and lhs.display_badge() != rhs.display_badge()) or (
            lhs.label == rhs.label and lhs.visible_label != rhs.visible_label
        ):
            label += 1
        for left_facet, right_facet, _ in align_semantic_facets(lhs, rhs):
            if left_facet is None or right_facet is None:
                text += 1
                continue
            lt = left_facet.text
            rt = right_facet.text
            if left_facet.kind == "heading":
                lt = _normalize_heading_for_diff(lt)
                rt = _normalize_heading_for_diff(rt)
            else:
                lt = _normalize_wording_for_diff(lt, lhs.label)
                rt = _normalize_wording_for_diff(rt, rhs.label)
            if lt != rt:
                text += 1
        left_wording = _node_wording_facet(lhs)
        right_wording = _node_wording_facet(rhs)
        if (left_wording is None) != (right_wording is None):
            text += 1
        elif (
            left_wording is not None
            and right_wording is not None
            and _normalize_wording_for_diff(left_wording.text, lhs.label)
            != _normalize_wording_for_diff(right_wording.text, rhs.label)
        ):
            text += 1
        for child in node.children:
            if is_semantic_facet_kind(child.kind()):
                continue
            visit(child)

    visit(align_semantic_trees(left, right))
    return SemanticDiffStats(structural=structural, label=label, text=text, editorial=editorial)


def semantic_diff_kind(stats: SemanticDiffStats) -> str:
    if stats.structural == 0 and stats.label == 0 and stats.text == 0:
        if stats.editorial > 0:
            return "editorial_only"
        return "identical"
    if stats.structural == 0 and stats.label == 0 and stats.text > 0:
        return "text_only"
    if stats.structural == 0 and stats.label > 0 and stats.text == 0:
        return "label_only"
    if stats.structural == 0 and stats.label > 0 and stats.text > 0:
        return "label_and_text"
    if stats.structural > 0 and stats.text == 0 and stats.label == 0:
        return "structure_only"
    return "structure_and_text"


def semantic_diff_summary(stats: SemanticDiffStats) -> str:
    kind = semantic_diff_kind(stats)
    if kind == "identical":
        return "Sama rakenne ja sanamuoto."
    if kind == "editorial_only":
        return "Toimituksellinen ero (kumottu/poistettu)."
    if kind == "text_only":
        return "Sama rakenne, eri sanamuoto."
    if kind == "label_only":
        return "Sama rakenne, eri tunnus."
    if kind == "label_and_text":
        return "Sama rakenne, eri tunnus ja sanamuoto."
    if kind == "structure_only":
        return "Rakenne eroaa."
    return "Rakenne ja sanamuoto eroavat."


def semantic_diff(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
) -> SemanticDiffResult:
    stats = semantic_diff_stats(left, right)
    return SemanticDiffResult(
        stats=stats,
        kind=semantic_diff_kind(stats),
        summary=semantic_diff_summary(stats),
    )


def semantic_diff_events(
    left: SemanticStructureNode | None,
    right: SemanticStructureNode | None,
) -> tuple[SemanticDiffEvent, ...]:
    events: list[SemanticDiffEvent] = []

    def missing_event_kind(unit_kind: str, side: str) -> str:
        if is_semantic_facet_kind(unit_kind):
            return "facet_removed" if side == "right" else "facet_added"
        return "unit_missing_right" if side == "right" else "unit_missing_left"

    def text_event_kind(unit_kind: str) -> str:
        if unit_kind == "heading":
            return "heading_text_changed"
        if unit_kind == "intro":
            return "intro_text_changed"
        if unit_kind == "wrapUp":
            return "wrapup_text_changed"
        return "wording_text_changed"

    def visit(node, path: SemanticPath) -> None:
        if node is None:
            return
        unit_kind = node.kind()
        unit_label = node.label()
        badge_node = node.left if node.left is not None else node.right
        badge = badge_node.display_badge() if badge_node is not None else ""
        node_path = path.append(unit_kind, unit_label)

        if node.left is None and node.right is not None:
            if _false_repeal_from_dropped_structure(node.left, node.right):
                event_kind = DROPPED_UNRECOGNIZED_STRUCTURE_RESIDUAL
            elif node.right.label_basis == "editorial_repeal_notice":
                event_kind = "editorial_repeal_notice"
            elif _is_editorial_or_empty_shell(node.right):
                event_kind = "empty_oracle_shell"
            else:
                event_kind = missing_event_kind(unit_kind, "left")
            events.append(
                SemanticDiffEvent(
                    kind=event_kind,
                    semantic_path=node_path,
                    match_basis=node.match_basis,
                    unit_kind=unit_kind,
                    unit_label=unit_label,
                    right_text=node.right.text,
                    right_badge=badge,
                )
            )
            return
        if node.right is None and node.left is not None:
            if _false_repeal_from_dropped_structure(node.left, node.right):
                event_kind = DROPPED_UNRECOGNIZED_STRUCTURE_RESIDUAL
            else:
                event_kind = (
                    "editorial_repeal_notice"
                    if node.left.label_basis == "editorial_repeal_notice"
                    else missing_event_kind(unit_kind, "right")
                )
            events.append(
                SemanticDiffEvent(
                    kind=event_kind,
                    semantic_path=node_path,
                    match_basis=node.match_basis,
                    unit_kind=unit_kind,
                    unit_label=unit_label,
                    left_text=node.left.text,
                    left_badge=badge,
                )
            )
            return

        assert node.left is not None and node.right is not None
        # Both sides confirm repeal → editorial convention, not a real diff.
        # Covers: replay repeal_placeholder vs oracle editorial_repeal_notice,
        # and both-side editorial repeals.  A side that is empty only because
        # projection dropped unrecognized structure is not that agreement.
        if _confirmed_repeal_agreement(node.left, node.right):
            events.append(
                SemanticDiffEvent(
                    kind=(
                        DROPPED_UNRECOGNIZED_STRUCTURE_RESIDUAL
                        if _false_repeal_from_dropped_structure(node.left, node.right)
                        else "editorial_repeal_notice"
                    ),
                    semantic_path=node_path,
                    match_basis=node.match_basis,
                    unit_kind=unit_kind,
                    unit_label=unit_label,
                    left_text=node.left.text,
                    right_text=node.right.text,
                    left_badge=badge,
                    right_badge=badge,
                )
            )
            return
        if node.left.kind != node.right.kind:
            events.append(
                SemanticDiffEvent(
                    kind="unit_kind_changed",
                    semantic_path=node_path,
                    match_basis=node.match_basis,
                    unit_kind=unit_kind,
                    unit_label=unit_label,
                    left_text=node.left.text,
                    right_text=node.right.text,
                    left_badge=node.left.display_badge(),
                    right_badge=node.right.display_badge(),
                )
            )
        elif node.left.label != node.right.label:
            left_badge = node.left.display_badge()
            right_badge = node.right.display_badge()
            # A content/sequence alignment may deliberately pair an explicit
            # replay label with a synthetic ordinal label from an oracle
            # projection.  That ordinal is a positional witness, not a legal
            # address; once the content anchor has established the comparison
            # pair, do not charge the synthetic number as a canonical-label
            # divergence.  The alignment basis remains in the surrounding
            # evidence for auditability.
            synthetic_alignment = node.match_basis in {
                "content_anchor",
                "sequence_alignment",
            }
            if left_badge != right_badge and not synthetic_alignment:
                events.append(
                    SemanticDiffEvent(
                        kind="canonical_label_changed",
                        semantic_path=node_path,
                        match_basis=node.match_basis,
                        unit_kind=unit_kind,
                        unit_label=unit_label,
                        left_text=node.left.text,
                        right_text=node.right.text,
                        left_badge=left_badge,
                        right_badge=right_badge,
                    )
                )
        elif node.left.visible_label != node.right.visible_label:
            events.append(
                SemanticDiffEvent(
                    kind="visible_label_changed",
                    semantic_path=node_path,
                    match_basis=node.match_basis,
                    unit_kind=unit_kind,
                    unit_label=unit_label,
                    left_text=node.left.text,
                    right_text=node.right.text,
                    left_badge=node.left.display_badge(),
                    right_badge=node.right.display_badge(),
                )
            )
        for left_facet, right_facet, facet_basis in align_semantic_facets(node.left, node.right):
            facet_kind = (
                left_facet.kind
                if left_facet is not None
                else right_facet.kind
                if right_facet is not None
                else ""
            )
            facet_path = node_path.append(facet_kind)
            if left_facet is None and right_facet is None:
                continue
            if left_facet is None and right_facet is not None:
                oracle_diagnosis = ""
                if facet_kind == "heading":
                    m = _HEADING_ATTRIBUTION_RE.search(right_facet.text)
                    if m:
                        raw = m.group(0).strip().strip("()")
                        oracle_diagnosis = f"replay_gap:amendment_heading:{raw}"
                events.append(
                    SemanticDiffEvent(
                        kind="facet_added",
                        semantic_path=facet_path,
                        match_basis=facet_basis,
                        unit_kind=facet_kind,
                        facet_kind=facet_kind,
                        right_text=right_facet.text,
                        right_badge=right_facet.display_badge(),
                        oracle_diagnosis=oracle_diagnosis,
                    )
                )
                continue
            if right_facet is None and left_facet is not None:
                events.append(
                    SemanticDiffEvent(
                        kind="facet_removed",
                        semantic_path=facet_path,
                        match_basis=facet_basis,
                        unit_kind=facet_kind,
                        facet_kind=facet_kind,
                        left_text=left_facet.text,
                        left_badge=left_facet.display_badge(),
                    )
                )
                continue
            assert left_facet is not None and right_facet is not None
            lt = left_facet.text
            rt = right_facet.text
            if facet_kind == "heading":
                lt = _normalize_heading_for_diff(lt)
                rt = _normalize_heading_for_diff(rt)
            else:
                lt = _normalize_aligned_wording(lt, node.left.label, node.match_basis)
                rt = _normalize_aligned_wording(rt, node.right.label, node.match_basis)
            if lt != rt:
                events.append(
                    SemanticDiffEvent(
                        kind=text_event_kind(facet_kind),
                        semantic_path=facet_path,
                        match_basis=facet_basis,
                        unit_kind=facet_kind,
                        facet_kind=facet_kind,
                        left_text=left_facet.text,
                        right_text=right_facet.text,
                        left_badge=left_facet.display_badge(),
                        right_badge=right_facet.display_badge(),
                    )
                )
        left_wording = _node_wording_facet(node.left)
        right_wording = _node_wording_facet(node.right)
        if (
            (left_wording is None) != (right_wording is None)
            or (
                left_wording is not None
                and right_wording is not None
                and _normalize_aligned_wording(
                    left_wording.text, node.left.label, node.match_basis
                )
                != _normalize_aligned_wording(
                    right_wording.text, node.right.label, node.match_basis
                )
            )
        ):
            events.append(
                SemanticDiffEvent(
                    kind=text_event_kind(unit_kind),
                    semantic_path=node_path,
                    match_basis=node.match_basis,
                    unit_kind=unit_kind,
                    unit_label=unit_label,
                    facet_kind="wording",
                    left_text=left_wording.text if left_wording is not None else "",
                    right_text=right_wording.text if right_wording is not None else "",
                    left_badge=node.left.display_badge(),
                    right_badge=node.right.display_badge(),
                )
            )
        for child in node.children:
            if is_semantic_facet_kind(child.kind()):
                continue
            visit(child, node_path)

    visit(align_semantic_trees(left, right), SemanticPath())
    return tuple(events)
