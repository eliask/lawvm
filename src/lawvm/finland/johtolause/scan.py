"""Immutable scan artifacts for Finnish amendment clause parsing.

This module provides the annotation-based token view layer that replaces
destructive filter-and-skip patterns.  The key insight (from the Pro PEG3
review): instead of producing new token lists by deleting/replacing tokens,
keep one immutable token tape and overlay annotations.  The grammar then
consumes a view that hides annotated spans — eliminating the need for
manual span-token skip sites throughout the parser.

Architecture:
    tokenize(text) → list[Token]           (immutable tape, unchanged)
    annotate(tokens) → AnnotatedStream     (annotations over tape)
    stream.structural_view() → list[Token] (what the parser sees)

The structural view produces the SAME output as the current apply_filters()
pipeline.  This enables incremental migration: filters are converted to
annotation producers one at a time, with round-trip verification.

Design:
    - Annotations carry kind, span, and optional detail
    - Multiple annotations may overlap (nested provenance + citation)
    - The structural view replaces each annotation span with a single
      sentinel token (CITATION_SPAN, PROVENANCE_SPAN, etc.) — exactly
      what the current filters do, but derivable from annotations rather
      than baked into a mutated token list
    - Future: the parser can consume annotations directly (checking
      "is this position inside an annotation?" instead of "is this a
      span sentinel token?"), eliminating ALL skip sites
"""

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from lawvm.finland.johtolause.jolloin_pair import JolloinRenumberPair
from lawvm.finland.johtolause.lexicon import Token

if TYPE_CHECKING:
    from lawvm.finland.johtolause.grammar.insertions import AppendixItemInsertion
    from lawvm.finland.johtolause.surface_model import SurfaceTargetVersionBinding

# ---------------------------------------------------------------------------
# Span and Annotation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Span:
    """Half-open index range into the original token list."""

    start: int  # inclusive
    end: int  # exclusive

    def __len__(self) -> int:
        return self.end - self.start

    def __contains__(self, idx: int) -> bool:
        return self.start <= idx < self.end


@dataclass(frozen=True, slots=True)
class Annotation:
    """An overlay on the immutable token tape.

    Attributes:
        kind: Classification of the annotated span.  Current kinds:
            "citation"       — statute citation (YYYY/NNN) + backwards name
            "statute_name"   — statute name without citation anchor
            "provenance"     — reinstatement history clause
            "reinstatement"  — reinstatement preamble
            "jolloin"        — consequence clause
            "end_sentinel"   — seuraavasti: terminal
        span: Token index range covered by this annotation.
        sentinel_cat: Token category for the sentinel emitted in structural
            view.  Maps to the existing span token categories:
            "CITATION_SPAN", "PROVENANCE_SPAN", "REINST_SPAN", etc.
        detail: Optional structured data carried by the annotation
            (e.g. the citation text, the provenance clause text).
    """

    kind: str
    span: Span
    sentinel_cat: str
    detail: dict[str, object] | None = None


# ---------------------------------------------------------------------------
# Sentinel tokens — built from sentinels.py (single source of truth)
# ---------------------------------------------------------------------------

from lawvm.finland.johtolause.sentinels import _SENTINEL_SPECS

_SENTINEL_TOKENS: dict[str, Token] = {
    spec.cat: Token(text=spec.text, lemma=spec.lemma, cat=spec.cat, case="", verb_code=None) for spec in _SENTINEL_SPECS
}


# ---------------------------------------------------------------------------
# AnnotatedStream
# ---------------------------------------------------------------------------


@dataclass
class AnnotatedStream:
    """Immutable token tape with annotation overlays.

    The token list is never modified.  Annotations describe which spans
    are non-structural (provenance, citations, etc.).  The structural_view()
    method produces a filtered token list compatible with the current parser,
    replacing each annotation span with a single sentinel token.
    """

    tokens: list[Token]
    annotations: list[Annotation] = field(default_factory=list)

    def _build_covered_mask(self) -> list[Annotation | None]:
        """Build per-position annotation mask (outer-wins for overlaps)."""
        n = len(self.tokens)
        covered: list[Annotation | None] = [None] * n
        sorted_anns = sorted(self.annotations, key=lambda a: -(a.span.end - a.span.start))
        for ann in sorted_anns:
            for i in range(ann.span.start, min(ann.span.end, n)):
                if covered[i] is None:
                    covered[i] = ann
        return covered

    def structural_view(self) -> list[Token]:
        """Produce the token list the grammar sees.

        For each annotation, the spanned tokens are hidden and replaced
        by a single sentinel token at the span's start position.
        Non-annotated tokens pass through unchanged.

        When multiple annotations overlap, the outermost (longest) span
        wins — inner annotations are subsumed.
        """
        covered = self._build_covered_mask()
        n = len(self.tokens)
        result: list[Token] = []
        i = 0
        while i < n:
            ann = covered[i]
            if ann is None:
                result.append(self.tokens[i])
                i += 1
            else:
                sentinel = _SENTINEL_TOKENS.get(ann.sentinel_cat)
                if sentinel is not None:
                    result.append(sentinel)
                i = ann.span.end
        return result

    def structural_view_with_map(self) -> tuple[list[Token], list[tuple[int, int]]]:
        """Produce structural view with position mapping back to raw tape.

        Returns:
            (view_tokens, view_to_raw) where view_to_raw[i] = (raw_start, raw_end)
            gives the half-open range of raw token positions that map to view
            position i.  For pass-through tokens this is (pos, pos+1).  For
            annotation sentinels this is the full annotation span.
        """
        covered = self._build_covered_mask()
        n = len(self.tokens)
        result: list[Token] = []
        view_to_raw: list[tuple[int, int]] = []
        i = 0
        while i < n:
            ann = covered[i]
            if ann is None:
                result.append(self.tokens[i])
                view_to_raw.append((i, i + 1))
                i += 1
            else:
                sentinel = _SENTINEL_TOKENS.get(ann.sentinel_cat)
                if sentinel is not None:
                    result.append(sentinel)
                    view_to_raw.append((ann.span.start, ann.span.end))
                i = ann.span.end
        return result, view_to_raw


# ---------------------------------------------------------------------------
# Annotation producers — one per filter, same logic as peg3.strip_*
# ---------------------------------------------------------------------------


def _remap_annotation(
    ann: Annotation,
    view_to_raw: list[tuple[int, int]],
) -> Annotation:
    """Map an annotation from structural-view coordinates to raw-tape coordinates.

    Uses the view_to_raw position map from structural_view_with_map() to
    translate span boundaries.  The raw span is the union of raw ranges
    covered by view positions [ann.span.start, ann.span.end).
    """
    if ann.span.end <= 0 or ann.span.start >= len(view_to_raw):
        return ann
    raw_start = view_to_raw[ann.span.start][0]
    # ann.span.end is exclusive; last covered view position is end-1
    last_view = min(ann.span.end - 1, len(view_to_raw) - 1)
    raw_end = view_to_raw[last_view][1]
    return Annotation(
        kind=ann.kind,
        span=Span(raw_start, raw_end),
        sentinel_cat=ann.sentinel_cat,
        detail=ann.detail,
    )


_STRUCT_CATS = frozenset({"PYKALA", "MOMENTTI", "KOHTA", "LIITE", "OTSIKKO", "JOHD"})


def _normalize_cited_statute_id(raw: str) -> str:
    """Normalize a textual statute citation like ``575/2018`` to ``2018/575``."""
    value = str(raw or "").strip().strip("()")
    parts = value.split("/", 1)
    if len(parts) != 2:
        return value
    left, right = parts
    if left.isdigit() and right.isdigit():
        return f"{right}/{int(left)}"
    return value


def _section_labels_from_tokens(tokens: list[Token], start: int, end: int) -> tuple[str, ...]:
    """Return the nearest complete section-label batch in a provenance span.

    A provenance tail can contain earlier subsection references and calendar
    dates before its cited statute.  Accumulating every ``NUM`` until every
    later ``PYKALA`` therefore lets those unrelated numbers masquerade as
    section labels.  The binding grammar owns only the nearest connected
    sequence of ``labels + PYKALA`` productions; comma/conjunction-linked
    productions such as ``14 § ja 14 b §`` remain one citation, while an
    earlier unlinked production does not.
    """

    pyakala_index = next(
        (
            index
            for index in range(end - 1, start - 1, -1)
            if tokens[index].cat == "PYKALA"
        ),
        None,
    )
    if pyakala_index is None:
        return ()

    allowed = {"NUM", "LETTER", "DASH", "COMMA", "CONJ"}
    batches: list[tuple[str, ...]] = []
    current_pykala = pyakala_index
    while True:
        batch_start = current_pykala
        while batch_start > start:
            previous = tokens[batch_start - 1]
            if previous.cat not in allowed:
                break
            if (
                previous.cat in {"COMMA", "CONJ"}
                and batch_start - 1 > start
                and tokens[batch_start - 2].cat == "PYKALA"
            ):
                break
            batch_start -= 1

        pending: list[str] = []
        pending_has_dash = False
        index = batch_start
        while index < current_pykala:
            token = tokens[index]
            if token.cat == "NUM":
                label = token.text
                index += 1
                if (
                    index < current_pykala
                    and tokens[index].cat == "LETTER"
                ):
                    label += tokens[index].text
                    index += 1
                pending.append(label)
                continue
            if token.cat == "DASH":
                pending_has_dash = True
            index += 1
        batches.append(
            _expand_section_label_range(pending)
            if pending_has_dash
            else tuple(pending)
        )

        connector_start = batch_start
        while (
            connector_start > start
            and tokens[connector_start - 1].cat in {"COMMA", "CONJ"}
        ):
            connector_start -= 1
        if (
            connector_start == batch_start
            or connector_start <= start
            or tokens[connector_start - 1].cat != "PYKALA"
        ):
            break
        current_pykala = connector_start - 1

    labels = tuple(label for batch in reversed(batches) for label in batch)
    normalized: list[str] = []
    for label in labels:
        value = re.sub(r"\s+", "", label).lower()
        if value and value not in normalized:
            normalized.append(value)
    return tuple(normalized)


def _expand_section_label_range(labels: list[str]) -> tuple[str, ...]:
    """Expand a bounded Finnish section-label range such as ``4a-4c``."""
    if len(labels) != 2:
        return tuple(labels)
    left, right = labels
    left_match = re.fullmatch(r"(\d+)([a-z])?", left.lower())
    right_match = re.fullmatch(r"(\d+)([a-z])?", right.lower())
    if left_match is None or right_match is None:
        return tuple(labels)
    left_num, left_suffix = left_match.groups()
    right_num, right_suffix = right_match.groups()
    if left_num == right_num and left_suffix and right_suffix:
        start_ord = ord(left_suffix)
        end_ord = ord(right_suffix)
        if 0 <= end_ord - start_ord <= 25:
            return tuple(f"{left_num}{chr(value)}" for value in range(start_ord, end_ord + 1))
    if not left_suffix and not right_suffix:
        start_int = int(left_num)
        end_int = int(right_num)
        if 0 <= end_int - start_int <= 100:
            return tuple(str(value) for value in range(start_int, end_int + 1))
    return tuple(labels)


_TARGET_VERSION_SOURCE_WORDS = frozenset(
    {
        "laissa",
        "laeissa",
        "lailla",
        "laeilla",
        "lakiin",
        "lakeihin",
        "asetuksessa",
        "asetuksissa",
        "asetuksella",
        "asetuksilla",
        "asetukseen",
        "asetuksiin",
        "päätöksessä",
        "päätöksissä",
        "päätöksellä",
        "päätöksillä",
        "päätökseen",
        "päätöksiin",
    }
)


def _is_target_version_source_word(token: Token) -> bool:
    return token.text.lower() in _TARGET_VERSION_SOURCE_WORDS


def _target_version_cite_chain(
    tokens: list[Token],
    source_word_index: int,
    span_end: int,
) -> tuple[int, ...]:
    """Return the source-ordered CITE indexes owned by one provenance word.

    The chain form ``laeissa 1360/2010 ja 1242/2011`` is one construction.
    Only the immediately following CITE list, joined by comma/conjunction, is
    admitted; a structural target or another source word ends the chain.
    """

    def _cite_at(index: int) -> int | None:
        if index < span_end and tokens[index].cat == "CITE":
            return index
        if (
            index + 1 < span_end
            and tokens[index].cat == "PUNCT"
            and tokens[index].text == "("
            and tokens[index + 1].cat == "CITE"
        ):
            return index + 1
        return None

    first = _cite_at(source_word_index + 1)
    if first is None:
        return ()
    chain = [first]
    index = first + 1
    while index < span_end:
        if tokens[index].cat in {"COMMA", "CONJ"}:
            index += 1
            continue
        following = _cite_at(index)
        if following is None:
            break
        chain.append(following)
        index = following + 1
    return tuple(chain)


def _source_word_has_target_version_cite(
    tokens: list[Token],
    source_word_index: int,
    span_end: int,
) -> bool:
    return (
        _is_target_version_source_word(tokens[source_word_index])
        and bool(_target_version_cite_chain(tokens, source_word_index, span_end))
    )


def _target_version_subsection_target(
    tokens: list[Token],
    start: int,
    end: int,
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """Read one local ``N §:n K momentti`` provenance target.

    This is deliberately narrower than the general section-label scanner.
    It fires only when the local phrase contains exactly one PYKALA and every
    token after that PYKALA is a numeric momentti list. Phrases with leading
    dates, ``johdantokappale`` or multiple section labels stay on the
    incumbent section-wide scanner.
    """

    pykala_indexes = tuple(
        index
        for index in range(start, end)
        if tokens[index].cat == "PYKALA"
    )
    if len(pykala_indexes) != 1:
        return None
    pykala_index = pykala_indexes[0]
    if sum(
        1
        for index in range(start, pykala_index)
        if tokens[index].cat == "NUM"
    ) != 1:
        return None

    label_index = pykala_index - 1
    letters: list[str] = []
    while label_index >= start and tokens[label_index].cat == "LETTER":
        letters.append(tokens[label_index].text)
        label_index -= 1
    if label_index < start or tokens[label_index].cat != "NUM":
        return None
    section_label = (
        tokens[label_index].text
        + "".join(reversed(letters))
    ).lower()

    subsections: list[str] = []
    saw_momentti = False
    index = pykala_index + 1
    while index < end:
        token = tokens[index]
        if token.cat == "NUM":
            subsections.append(token.text)
        elif token.cat in {"COMMA", "CONJ"}:
            pass
        elif token.cat == "MOMENTTI":
            saw_momentti = True
        else:
            return None
        index += 1
    if subsections and not saw_momentti:
        return None
    return (section_label,), tuple(subsections)


def _previous_section_labels_for_provenance(tokens: list[Token], end: int) -> tuple[str, ...]:
    """Return the section batch ending before the provenance separator."""
    if end <= 0:
        return ()

    start = end - 1
    seen_pykala = False
    while start >= 0:
        cat = tokens[start].cat
        if cat == "PYKALA":
            seen_pykala = True
            start -= 1
            continue
        if cat in {"NUM", "LETTER", "DASH"} or (seen_pykala and cat == "CONJ"):
            start -= 1
            continue
        if seen_pykala:
            break
        start -= 1
    if not seen_pykala:
        return ()
    return _section_labels_from_tokens(tokens, start + 1, end)


def extract_target_version_bindings(
    tokens: list[Token],
    *,
    appendix_item_insertions: tuple[AppendixItemInsertion, ...] = (),
) -> tuple["SurfaceTargetVersionBinding", ...]:
    """Extract explicit per-target cited-version selectors from raw tokens."""
    from lawvm.finland.johtolause.surface_model import (
        SurfaceTargetVersionBinding,
        SurfaceWitness,
        TargetVersionLanguage,
    )
    from lawvm.finland.source_language import (
        FI_TARGET_VERSION_BINDING_RULE_ID,
        TargetVersionConstruction,
    )

    appendix_hosts = {arm.qualifier_index: arm.appendix_label for arm in appendix_item_insertions}

    def target_version_construction(target_end: int, *, anaphoric: bool) -> TargetVersionConstruction:
        """Classify the structural target immediately owning a provenance cue."""

        if anaphoric and target_end > 0:
            host = tokens[target_end - 1]
            if host.cat == "PYKALA" and host.case == "ILL":
                # An explicit section host starts a new insertion target. A
                # preceding sibling's item list does not qualify its citation.
                return TargetVersionConstruction.GENERIC

        start = target_end - 1
        while start >= 0 and tokens[start].cat not in {"VERB", "END"}:
            start -= 1
        if any(
            token.cat == "KOHTA"
            for token in tokens[start + 1 : target_end]
        ):
            return TargetVersionConstruction.ITEM_SCOPED
        return TargetVersionConstruction.GENERIC

    def target_version_language(
        start: int,
        cite_index: int,
    ) -> TargetVersionLanguage:
        languages = {
            TargetVersionLanguage.FINNISH
            if token.lemma == "suomenkielinen"
            else TargetVersionLanguage.SWEDISH
            for token in tokens[start:cite_index]
            if token.cat == "LANGQUAL"
            and token.lemma in {"suomenkielinen", "ruotsinkielinen"}
        }
        if len(languages) == 1:
            return next(iter(languages))
        return TargetVersionLanguage.UNSPECIFIED

    n = len(tokens)
    results: "list[SurfaceTargetVersionBinding]" = []
    i = 0
    while i < n:
        if tokens[i].cat != "PROV":
            i += 1
            continue
        j = i + 1
        while j < n and tokens[j].cat not in {"VERB", "END", "UUSI"}:
            j += 1
        span_end = j

        target_end = i
        while target_end > 0 and tokens[target_end - 1].cat == "COMMA":
            target_end -= 1

        k = i + 1
        while k < span_end:
            labels_start = k
            while k < span_end and not _source_word_has_target_version_cite(tokens, k, span_end):
                k += 1
            if k >= span_end:
                break
            cite_chain = _target_version_cite_chain(tokens, k, span_end)
            if not cite_chain:
                break
            cite_index = cite_chain[-1]
            local_target = _target_version_subsection_target(
                tokens,
                labels_start,
                k,
            )
            if local_target is not None:
                target_labels, target_subsection_labels = local_target
            else:
                target_labels = _section_labels_from_tokens(
                    tokens,
                    labels_start,
                    k,
                )
                target_subsection_labels = ()
            anaphoric = not target_labels
            subsection_insert_host = False
            appendix_host = appendix_hosts.get(i) if anaphoric else None
            if appendix_host is not None:
                target_labels = (appendix_host,)
            elif anaphoric:
                target_labels = _previous_section_labels_for_provenance(tokens, target_end)
                subsection_insert_host = (
                    len(target_labels) == 1
                    and span_end < n and tokens[span_end].cat == "UUSI"
                    and target_end >= 4
                    and tokens[target_end - 3].cat == "PYKALA"
                    and tokens[target_end - 3].case == "GEN"
                    and tokens[target_end - 2].cat == "NUM"
                    and tokens[target_end - 1].cat == "MOMENTTI"
                    and tokens[target_end - 1].case == "ILL"
                )
                # In “N §:n K momenttiin, sellaisena kuin se on …, uusi …”,
                # the citation belongs to K, not an item in an earlier sibling.
                if subsection_insert_host:
                    target_subsection_labels = (tokens[target_end - 2].text,)
            if target_labels:
                cited_statute_chain = tuple(
                    _normalize_cited_statute_id(tokens[chain_index].text)
                    for chain_index in cite_chain
                )
                results.append(
                    SurfaceTargetVersionBinding(
                        target_labels=target_labels,
                        cited_statute_id=cited_statute_chain[-1],
                        language=target_version_language(
                            labels_start,
                            cite_index,
                        ),
                        construction=(
                            TargetVersionConstruction.GENERIC
                            if subsection_insert_host or appendix_host is not None
                            else target_version_construction(target_end, anaphoric=anaphoric)
                        ),
                        witness=SurfaceWitness(
                            rule_id=FI_TARGET_VERSION_BINDING_RULE_ID,
                            source_span=(labels_start, cite_index + 1),
                        ),
                        target_subsection_labels=target_subsection_labels,
                        cited_statute_chain=cited_statute_chain,
                    )
                )
            k = cite_index + 1
            while k < span_end and tokens[k].cat in {"COMMA", "CONJ"}:
                k += 1
        i = span_end
    return tuple(results)


def target_version_binding_names_section_heading(
    tokens: list[Token], binding: "SurfaceTargetVersionBinding",
) -> bool:
    """Recognize the heading subject of an exact, locally named predecessor."""
    if binding.witness is None or binding.witness.source_span is None or len(binding.cited_statute_chain) != 1:
        return False
    start, end = binding.witness.source_span
    if not 0 < start < end <= len(tokens) or tokens[start - 1].cat != "PROV":
        return False
    prefix = tuple(token.lemma for token in tokens[start:start + 3])
    return (
        prefix in (("kuin", "niistä", "on"), ("kuin", "se", "on"))
        and end - start >= 8
        and tokens[end - 4].cat == "PYKALA"
        and tokens[end - 4].case == "GEN"
        and tokens[end - 3].cat == "OTSIKKO"
        and tokens[end - 3].case == "NOM"
        and tokens[end - 2].text.lower() == "laissa"
        and tokens[end - 1].cat == "CITE"
        and tokens[start + 3].cat == "NUM"
        and all(token.cat == "LETTER" for token in tokens[start + 4:end - 4])
        and _section_labels_from_tokens(tokens, start + 3, end - 3) == binding.target_labels
    )


def _trailing_comma_precedes_structural_target(tokens: list[Token], comma_idx: int, n: int) -> bool:
    """Return True when the comma at *comma_idx* is followed by a structural target.

    A structural target is a ``NUM`` run (optionally with ``LETTER``/``DASH``/
    ``COMMA``/``CONJ`` connectors) that resolves to a ``PYKALA``/``LUKU``/
    ``LIITE``/``NIMIKE`` unit token.  Used to decide whether a provenance
    appositive's trailing comma is the sole separator to the next target in the
    list (in which case it must be preserved, not absorbed into the citation).
    """
    k = comma_idx + 1
    # Skip a following conjunction ("..., ja N §"): the conjunction is itself a
    # separator, so the comma is redundant and safe to absorb.
    if k < n and tokens[k].cat == "CONJ":
        return False
    if k >= n or tokens[k].cat != "NUM":
        return False
    # Bounded forward scan over the NUM run to its unit token.
    limit = min(k + 6, n)
    while k < limit:
        cat = tokens[k].cat
        if cat in ("PYKALA", "LUKU", "LIITE", "NIMIKE"):
            return True
        if cat in ("NUM", "LETTER", "DASH", "COMMA", "CONJ"):
            k += 1
            continue
        break
    return False


def annotate_statute_citations(tokens: list[Token]) -> list[Annotation]:
    """Produce citation annotations — annotation equivalent of strip_statute_citations.

    For each (YYYY/NNN) citation, walks backwards consuming the statute name
    until a VERB or structural keyword.  Returns one Annotation per citation span.
    """
    n = len(tokens)
    annotations: list[Annotation] = []

    i = 0
    while i < n:
        # Detect citation
        cite_start = cite_end = -1
        t = tokens[i]
        if t.cat == "CITE":
            cite_start, cite_end = i, i + 1
        elif t.text == "(" and i + 2 < n and tokens[i + 1].cat == "CITE" and tokens[i + 2].text == ")":
            cite_start, cite_end = i, i + 3
        elif t.text == "(" and i + 1 < n and tokens[i + 1].cat == "CITE":
            cite_start, cite_end = i, i + 2

        if cite_start < 0:
            i += 1
            continue

        # Walk backwards to find statute name start
        j = cite_start - 1
        _saw_structural_before_prov = False
        while j >= 0:
            bt = tokens[j]
            if bt.cat == "VERB":
                break
            if bt.cat == "REINST":
                break
            if bt.cat == "PROV":
                if _saw_structural_before_prov:
                    break
            if bt.cat in ("LUKU", "PYKALA"):
                _saw_structural_before_prov = True
            if bt.cat == "LUKU" and bt.case == "ILL":
                break
            if bt.cat in _STRUCT_CATS:
                if (
                    bt.cat == "PYKALA"
                    and bt.case == "NOM"
                    and bt.text.endswith((":ssä", ":stä", ":ssa", ":sta", ":ää", ":ksi"))
                ):
                    j -= 1
                    continue
                if j + 1 < n and tokens[j + 1].text.endswith(("sta", "stä", "ssa", "ssä")):
                    j -= 1
                    continue
                break
            j -= 1
        name_start = j + 1

        # Trim leading conj/comma
        while name_start < cite_start and tokens[name_start].cat in ("CONJ", "COMMA"):
            name_start += 1

        # Consume trailing comma — but NOT when this is a provenance appositive
        # ("X §[:n N momentti] sellaisena kuin se on ... laissa (NNN/YY), Y §")
        # whose trailing comma is the ONLY separator to the next structural
        # target.  Absorbing it would leave the CITATION_SPAN sentinel directly
        # adjacent to the following NUM, and the target-list separator scan
        # would stop, silently dropping every later target (Y §, Z §, ...).
        # A later conjunction (", ja Y §") keeps a real separator, so trailing
        # comma absorption there stays harmless and is preserved as before.
        if cite_end < n and tokens[cite_end].cat == "COMMA":
            span_is_provenance = name_start < n and tokens[name_start].cat == "PROV"
            comma_is_sole_separator_to_target = (
                span_is_provenance
                and _trailing_comma_precedes_structural_target(tokens, cite_end, n)
            )
            if not comma_is_sole_separator_to_target:
                cite_end += 1

        if name_start < cite_end:
            annotations.append(
                Annotation(
                    kind="citation",
                    span=Span(name_start, cite_end),
                    sentinel_cat="CITATION_SPAN",
                    detail={"cite_text": tokens[cite_start].text if cite_start < n else ""},
                )
            )
        i = cite_end

    return annotations


def annotate_statute_names(
    tokens: list[Token],
    prior_annotations: list[Annotation],
) -> list[Annotation]:
    """Produce statute-name annotations — annotation equivalent of strip_statute_names.

    Complements annotate_statute_citations: handles citation-less statute names
    by scanning forward from VERB tokens and masking WORD tokens until the
    first structural target.

    Unlike the legacy filter which reads CITATION_SPAN tokens, this takes
    prior_annotations explicitly to determine which positions are already claimed.
    """
    _STRUCT = frozenset({"PYKALA", "LUKU", "OSA", "LIITE", "NIMIKE"})
    n = len(tokens)

    # Build coverage mask from prior annotations
    _covered = set()
    for ann in prior_annotations:
        for k in range(ann.span.start, ann.span.end):
            _covered.add(k)

    def _is_structural_num(i: int) -> bool:
        if tokens[i].cat != "NUM":
            return False
        for k in range(i + 1, n):
            tk = tokens[k]
            if tk.cat in _STRUCT:
                return True
            if tk.cat in ("NUM", "LETTER", "DASH", "COMMA", "CONJ"):
                continue
            break
        return False

    annotations: list[Annotation] = []
    i = 0

    while i < n:
        t = tokens[i]
        if t.cat != "VERB":
            i += 1
            continue

        i += 1  # skip past VERB

        # Skip positions already covered by prior annotations (citations)
        while i < n and i in _covered:
            i += 1

        # Temporal modifiers like "väliaikaisesti" belong to the verb phrase,
        # not the following statute-name span. Leave them on the tape and let
        # the parser skip them as verb-local adverbs.
        while i < n and tokens[i].cat == "TEMPORAL":
            i += 1
            while i < n and i in _covered:
                i += 1

        # Check if we're already at a structural position
        if i < n:
            ti = tokens[i]
            if ti.cat in ("DOC", "UUSI") or ti.cat in _STRUCT:
                continue
            if ti.cat == "LUKU":
                continue
            if ti.cat == "NUM" and _is_structural_num(i):
                continue

        # Scan forward for statute name + structural target
        skip_to = None
        has_word_before = False
        j = i
        while j < n:
            if j in _covered:
                j += 1
                continue
            tj = tokens[j]
            if tj.cat == "VERB":
                break
            if tj.cat == "PROV":
                break
            if tj.cat == "DOC" and tj.case == "ILL":
                if has_word_before:
                    skip_to = j
                break
            if tj.cat == "UUSI":
                if has_word_before:
                    skip_to = j
                break
            if tj.cat == "WORD":
                has_word_before = True
            if (
                tj.cat == "LUKU"
                and tj.case == "ILL"
                and j + 1 < n
                and tokens[j + 1].cat == "NUM"
                and has_word_before
            ):
                skip_to = j
                break
            if _is_structural_num(j) and tj.text[:1].isdigit() and has_word_before:
                skip_to = j
                break
            j += 1

        if skip_to is not None and skip_to > i:
            annotations.append(
                Annotation(
                    kind="statute_name",
                    span=Span(i, skip_to),
                    sentinel_cat="STATUTE_NAME_SPAN",
                )
            )
            i = skip_to
        # else: i already advanced past VERB, continue loop

    return annotations


def annotate_provenance(
    tokens: list[Token],
    prior_annotations: list[Annotation] | None = None,
) -> list[Annotation]:
    """Produce provenance annotations — annotation equivalent of strip_provenance.

    Reuses the existing _skip_prov_span helper for span boundary
    computation.  The detection logic mirrors strip_provenance exactly.

    In the legacy pipeline, provenance runs AFTER citation stripping.
    prior_annotations tells this annotator which positions are already claimed
    so that overlapping citation+provenance produces the same result.
    """
    from lawvm.finland.johtolause.provenance_span import _skip_prov_span

    _PROV_CONTINUATION = frozenset(
        {
            "mainitulla",
            "mainittu",
            "mainituilla",
            "mainitun",
            "annetulla",
            "annettu",
            "annetuilla",
            "annetun",
            "viimeksi",
            "osittain",
        }
    )

    n = len(tokens)
    annotations: list[Annotation] = []

    def _is_prov_start(i: int) -> bool:
        return i < n and tokens[i].cat == "PROV"

    def _is_prov_continuation(i: int) -> bool:
        if i >= n:
            return False
        t = tokens[i]
        if t.cat == "BACKREF":
            if i + 1 < n and tokens[i + 1].cat == "PYKALA":
                return False
            return True
        return t.lemma in _PROV_CONTINUATION or t.text.lower() in _PROV_CONTINUATION

    i = 0
    while i < n:
        t = tokens[i]
        span_start = i
        skip_to = None

        # CONJ before provenance
        if t.cat == "CONJ" and i + 1 < n and _is_prov_start(i + 1):
            skip_to = _skip_prov_span(tokens, i + 1, n)
        # COMMA before provenance
        elif t.cat == "COMMA" and i + 1 < n and _is_prov_start(i + 1):
            skip_to = _skip_prov_span(tokens, i + 1, n)
        # CONJ + continuation word
        elif t.cat == "CONJ" and i + 1 < n and _is_prov_continuation(i + 1):
            skip_to = _skip_prov_span(tokens, i + 1, n)
        # COMMA + CONJ + continuation
        elif (
            t.cat == "COMMA"
            and i + 1 < n
            and tokens[i + 1].cat == "CONJ"
            and i + 2 < n
            and _is_prov_continuation(i + 2)
        ):
            skip_to = _skip_prov_span(tokens, i + 2, n)
        # Direct PROV start
        elif _is_prov_start(i):
            skip_to = _skip_prov_span(tokens, i, n)

        if skip_to is not None:
            annotations.append(
                Annotation(
                    kind="provenance",
                    span=Span(span_start, skip_to),
                    sentinel_cat="PROVENANCE_SPAN",
                )
            )
            i = skip_to
        else:
            i += 1

    return annotations


def annotate_reinstatement(tokens: list[Token]) -> list[Annotation]:
    """Produce reinstatement annotations — annotation equivalent of strip_reinstatement."""
    n = len(tokens)
    annotations: list[Annotation] = []
    i = 0

    while i < n:
        t = tokens[i]
        # Pattern 1: REINST/kumota ... TILALLE/UUSI
        if t.cat == "REINST" or (t.lemma == "kumota" and t.cat != "VERB"):
            j = i + 1
            found_end = False
            while j < n:
                if tokens[j].cat == "TILALLE":
                    annotations.append(
                        Annotation(
                            kind="reinstatement",
                            span=Span(i, j + 1),
                            sentinel_cat="REINST_SPAN",
                        )
                    )
                    i = j + 1
                    found_end = True
                    break
                if tokens[j].cat == "UUSI":
                    annotations.append(
                        Annotation(
                            kind="reinstatement",
                            span=Span(i, j),  # stop before UUSI
                            sentinel_cat="REINST_SPAN",
                        )
                    )
                    i = j
                    found_end = True
                    break
                if tokens[j].cat == "VERB":
                    break
                j += 1
            if found_end:
                continue

        # Pattern 2: NUM [LETTER] (ja/, NUM [LETTER])* (PYKALA|LUKU):GEN TILALLE
        # (section- or chapter-level reinstatement preamble, e.g.
        #  "kumottavan 5 luvun tilalle uusi 5 luku", or the multi-section
        #  "kumottujen 63 ja 65 §:n tilalle uusi 63 ja 65 §" where a number
        #  list precedes the shared GEN section unit).
        if t.cat == "NUM":
            k = i + 1
            if k < n and tokens[k].cat == "LETTER":
                k += 1
            # Walk a coordinated number list "63 ja 65" / "63, 65" sharing one
            # trailing "§:n tilalle" so the whole preamble is consumed and the
            # parser resumes on a clean "uusi N (ja M) §".
            while (
                k + 1 < n
                and tokens[k].cat in ("CONJ", "COMMA", "DASH")
                and tokens[k + 1].cat == "NUM"
            ):
                k += 2
                if k < n and tokens[k].cat == "LETTER":
                    k += 1
            if (
                k < n
                and tokens[k].cat in ("PYKALA", "LUKU")
                and tokens[k].case == "GEN"
                and k + 1 < n
                and tokens[k + 1].cat == "TILALLE"
                and k + 2 < n
                and tokens[k + 2].cat in ("UUSI", "NUM")
            ):
                annotations.append(
                    Annotation(
                        kind="reinstatement",
                        span=Span(i, k + 2),  # consume through TILALLE
                        sentinel_cat="REINST_SPAN",
                    )
                )
                i = k + 2
                continue

        i += 1

    return annotations


def annotate_end_sentinels(tokens: list[Token]) -> list[Annotation]:
    """Produce end-sentinel annotations — covers END tokens to next VERB.

    The sentinel span runs from the first END token (e.g. 'seuraavasti')
    up to but NOT including the next VERB token.  Stopping before the next
    verb preserves compound johtolause verb groups such as
    'muutetaan X seuraavasti sekä lisätään Y' where the second verb group
    starts after the END.  When no VERB follows the END, the span extends
    to the end of the stream (original behaviour for simple clauses).
    """
    n = len(tokens)
    annotations: list[Annotation] = []

    for i in range(n):
        if tokens[i].cat == "END":
            # Stop the sentinel at the next VERB so subsequent verb groups
            # remain in the structural token stream.
            end = i + 1
            while end < n and tokens[end].cat != "VERB":
                end += 1
            annotations.append(
                Annotation(
                    kind="end_sentinel",
                    span=Span(i, end),
                    sentinel_cat="END_SENTINEL_SPAN",
                )
            )
            break

    return annotations


def annotate_qualifiers(tokens: list[Token]) -> list[Annotation]:
    """Produce qualifier annotations — annotation equivalent of strip_qualifiers.

    Handles:
    - Language qualifiers (LANGQUAL) → removed (no sentinel)
    - Temporal modifiers (TEMPORAL) → removed
    - Malformed orphan ALAKOHTA refinements → removed
    - Participial adjectives (muutettu, kumotun, ...) → removed
    - Valiotsikko-qualifier phrases → replaced with VALIOTSIKKO sentinel

    Annotations with sentinel_cat="" produce no sentinel token in the
    structural view (pure removal).  VALIOTSIKKO annotations produce a
    replacement VALIOTSIKKO token.
    """
    _PARTICIPIAL_ADJS = frozenset(
        {
            "muutettu",
            "muutetun",
            "muutettujen",
            "kumottu",
            "kumotun",
            "kumottujen",
            # Gerundive ("to-be-repealed") participles seen in
            # "lisätään ... kumottavan N luvun/§:n tilalle uusi N luku/§"
            # reinsertion johtolauseet (e.g. 518/1995 <- 1997/451).
            "kumottava",
            "kumottavan",
            "kumottavien",
        }
    )
    # "sen"/"pykälän" = singular anaphor; "niiden" = plural anaphor for a
    # preceding section range ("7—9 § ja niiden edellä oleva väliotsikko").
    _VALIOTSIKKO_SKIP = frozenset({"sen", "pykälän", "niiden"})

    n = len(tokens)
    annotations: list[Annotation] = []
    i = 0
    while i < n:
        t = tokens[i]

        # Language qualifier: "suomenkielinen sanamuoto"
        if t.cat == "LANGQUAL":
            end = i + 1
            if end < n and tokens[end].cat == "LANGQUAL":
                end += 1
            annotations.append(Annotation(kind="qualifier", span=Span(i, end), sentinel_cat=""))
            i = end
            continue

        # Temporal modifier
        if t.cat == "TEMPORAL":
            annotations.append(Annotation(kind="qualifier", span=Span(i, i + 1), sentinel_cat=""))
            i += 1
            continue

        # Orphan alakohta words are stripped, but labeled alakohta targets
        # (``2 kohdan h alakohta``) and ``uusi c alakohta`` insertion payloads
        # must remain visible to the grammar.
        if (
            t.cat == "ALAKOHTA"
            and not (i > 0 and tokens[i - 1].cat in {"LETTER", "NUM"})
            and not (i > 1 and tokens[i - 1].cat == "DASH" and tokens[i - 2].cat in {"LETTER", "NUM"})
            and not (i > 0 and tokens[i - 1].cat == "UUSI")
            and not (i > 1 and tokens[i - 1].cat == "LETTER" and tokens[i - 2].cat == "UUSI")
        ):
            annotations.append(Annotation(kind="qualifier", span=Span(i, i + 1), sentinel_cat=""))
            i += 1
            continue

        # Orphan letter before CONJ when alakohta pattern partially stripped
        if (
            t.cat == "LETTER"
            and i + 1 < n
            and tokens[i + 1].cat == "CONJ"
            and (i + 2 >= n or tokens[i + 2].cat in ("CONJ", "NUM", "PYKALA", "COMMA"))
            and i > 0
            and tokens[i - 1].cat == "KOHTA"
        ):
            annotations.append(Annotation(kind="qualifier", span=Span(i, i + 1), sentinel_cat=""))
            i += 1
            continue

        # Participial adjective
        if t.text.lower() in _PARTICIPIAL_ADJS:
            annotations.append(Annotation(kind="qualifier", span=Span(i, i + 1), sentinel_cat=""))
            i += 1
            continue

        # Valiotsikko heading: "sen/pykälän edellä olevan/oleva väliotsikon/väliotsikko"
        if (
            t.text.lower() in _VALIOTSIKKO_SKIP
            and i + 3 < n
            and tokens[i + 1].cat == "EDELLA"
            and tokens[i + 2].lemma == "olla"
            and tokens[i + 3].cat == "OTSIKKO"
        ):
            annotations.append(
                Annotation(
                    kind="valiotsikko_qualifier",
                    span=Span(i, i + 4),
                    sentinel_cat="VALIOTSIKKO",
                )
            )
            i += 4
            continue

        # CONJ + valiotsikko: "ja sen edellä olevan väliotsikon"
        # Keep CONJ (not annotated), replace rest with VALIOTSIKKO
        if (
            t.cat == "CONJ"
            and i + 4 < n
            and tokens[i + 1].text.lower() in _VALIOTSIKKO_SKIP
            and tokens[i + 2].cat == "EDELLA"
            and tokens[i + 3].lemma == "olla"
            and tokens[i + 4].cat == "OTSIKKO"
        ):
            # CONJ at position i passes through; annotate i+1..i+5
            annotations.append(
                Annotation(
                    kind="valiotsikko_qualifier",
                    span=Span(i + 1, i + 5),
                    sentinel_cat="VALIOTSIKKO",
                )
            )
            i += 5
            continue

        # "sekä pykälän edellä olevan väliotsikon"
        if (
            t.cat == "CONJ"
            and i + 4 < n
            and tokens[i + 1].cat == "PYKALA"
            and tokens[i + 1].case == "GEN"
            and tokens[i + 2].cat == "EDELLA"
            and tokens[i + 3].lemma == "olla"
            and tokens[i + 4].cat == "OTSIKKO"
        ):
            # CONJ at position i passes through; annotate i+1..i+5
            annotations.append(
                Annotation(
                    kind="valiotsikko_qualifier",
                    span=Span(i + 1, i + 5),
                    sentinel_cat="VALIOTSIKKO",
                )
            )
            i += 5
            continue

        i += 1

    return annotations


def annotate_punct(tokens: list[Token]) -> list[Annotation]:
    """Produce annotations for PUNCT tokens (pure removal, no sentinel).

    In the legacy pipeline, strip_end_sentinels removes PUNCT tokens.
    This annotation producer handles them separately so that PUNCT removal
    and END sentinel emission are independent concerns.
    """
    annotations: list[Annotation] = []
    for i, t in enumerate(tokens):
        if t.cat == "PUNCT":
            annotations.append(Annotation(kind="punct", span=Span(i, i + 1), sentinel_cat=""))
    return annotations


# Formal title-suffix words that indicate a prior amendment act is being cited
# by its Finnish legislative title: "N §:n kumoamisesta annetun lain"
_FORMAL_TITLE_SUFFIX_WORDS = frozenset({"kumoamisesta", "muuttamisesta"})
_FORMAL_TITLE_ANCHOR_WORDS = frozenset({"annetun", "annetuilla"})


def annotate_formal_title_suffix(tokens: list[Token]) -> list[Annotation]:
    """Annotate formal title-suffix citation patterns as CITATION_SPAN.

    Finnish amendment acts are often cited by their formal legislative title:
      "N §:n kumoamisesta annetun lain (YYYY/NNN)"
      "N §:n muuttamisesta annetun lain"
      "N §:n kumoamisesta DD päivänä MM YYYY annetun lain"

    In these phrases, the section number N is a structural reference to the
    base statute's section, NOT an operative target of the current amendment.
    The operative target follows the "annetun lain [citation?]" phrase.

    The Phase 1 annotation pipeline (citation + name stripping) absorbs the
    base statute name but leaves "N §:n kumoamisesta/muuttamisesta ... annetun
    lain" exposed when the citation is absent or comes AFTER the section ref.
    This producer catches those remaining spans.

    Pattern detected (in the Phase 1 structural view):
        [VERB | CITATION_SPAN | STATUTE_NAME_SPAN]
        NUM [LETTER?] PYKALA:GEN
        WORD(kumoamisesta|muuttamisesta)
        [NUM? WORD* ...]        # optional date words
        WORD(annetun|annetuilla)
        DOC:GEN                 # lain / asetuksen / säädöksen
        [CITE?]                 # optional trailing citation

    The annotated span covers NUM through DOC:GEN (and trailing CITE if present),
    and emits a CITATION_SPAN sentinel so the grammar sees nothing structural.
    """
    n = len(tokens)
    annotations: list[Annotation] = []

    _PRECEDING_CATS = frozenset({"VERB", "CITATION_SPAN", "STATUTE_NAME_SPAN"})

    i = 0
    while i < n:
        t = tokens[i]

        # We need to be positioned just after a VERB/CITATION_SPAN/STATUTE_NAME_SPAN,
        # OR at position 0 (start of stream).  The trigger is NUM at this position
        # where a structural reference would be unexpected as an operative target.
        # Gate: current token must be NUM and the preceding token (if any) must be
        # a VERB, CITATION_SPAN, STATUTE_NAME_SPAN, or COMMA/CONJ (for multi-target
        # clauses — but in those cases this pattern would be the first target so we
        # still need the preceding-context guard).
        if t.cat != "NUM":
            i += 1
            continue

        # Guard: check the preceding token is a known context boundary
        if i > 0:
            prev = tokens[i - 1]
            if prev.cat not in _PRECEDING_CATS:
                i += 1
                continue

        # Try to match: NUM [LETTER?] PYKALA:GEN WORD(kum|muut) ... WORD(annetun) DOC:GEN [CITE?]
        span_start = i
        j = i + 1  # next position after NUM

        # Optional LETTER suffix (e.g. "2 a §")
        if j < n and tokens[j].cat == "LETTER":
            j += 1

        # PYKALA:GEN required
        if j >= n or tokens[j].cat != "PYKALA" or tokens[j].case != "GEN":
            i += 1
            continue
        j += 1  # past PYKALA:GEN

        # WORD(kumoamisesta|muuttamisesta) required
        if j >= n or tokens[j].cat != "WORD" or tokens[j].text.lower() not in _FORMAL_TITLE_SUFFIX_WORDS:
            i += 1
            continue
        j += 1  # past kumoamisesta/muuttamisesta

        # Scan forward through date words, numbers, and plain words until we find
        # WORD(annetun|annetuilla) followed by DOC:GEN
        found_anchor = False
        while j < n:
            tj = tokens[j]
            # Stop conditions: another VERB, PYKALA (structural), or end
            if tj.cat == "VERB":
                break
            if tj.cat in ("PYKALA", "LUKU", "OSA", "LIITE", "NIMIKE") and tj.case != "GEN":
                break
            # Found anchor word?
            if tj.cat == "WORD" and tj.text.lower() in _FORMAL_TITLE_ANCHOR_WORDS:
                # Next must be DOC:GEN
                if j + 1 < n and tokens[j + 1].cat == "DOC" and tokens[j + 1].case == "GEN":
                    j += 2  # consume anchor + DOC:GEN
                    # Optionally consume a trailing CITE
                    if j < n and tokens[j].cat in ("CITE", "CITATION_SPAN"):
                        j += 1
                    found_anchor = True
                    break
            j += 1

        if not found_anchor:
            i += 1
            continue

        # Emit annotation covering NUM through DOC:GEN [+ optional CITE]
        annotations.append(
            Annotation(
                kind="formal_title_suffix",
                span=Span(span_start, j),
                sentinel_cat="CITATION_SPAN",
            )
        )
        i = j  # resume scan after the consumed span

    return annotations


def _extract_single_renumber_pairs_from_jolloin_tokens(
    tokens: list[Token], start: int, end: int
) -> list[JolloinRenumberPair]:
    """Extract renumber pairs from one movement clause in a jolloin span.

    Handles three patterns:
      - Chapter renumber: NUM [CONJ NUM]* LUKU VERB NUM [CONJ NUM]* LUKU
        e.g. "jolloin nykyinen 3 luku siirtyy 4 luvuksi"
      - Section renumber: NUM [CONJ NUM [LETTER]]* PYKALA VERB NUM [LETTER] PYKALA
        e.g. "jolloin nykyinen 10 § siirtyy 10 a §:ksi"
      - Moment renumber: NUM [CONJ NUM]* MOMENTTI VERB NUM [CONJ NUM]* MOMENTTI
        e.g. "jolloin nykyinen 4 momentti siirtyy 5 momentiksi"

    Returns typed source/destination pairs where kind is 'L' (chapter), 'P'
    (section), or 'M' (moment).  Section destinations may additionally carry a
    destination chapter for shapes like ``siirtyy uuteen 7 lukuun 50 §:ksi``.

    This replaces the regex-based _extract_jolloin_chapter_renumber_pairs()
    in peg3.py — same semantics but operating on classified tokens instead
    of raw text, eliminating the dual-parse smell.
    """
    span = tokens[start:end]
    n = len(span)

    def _is_chapter_token(tok: Token) -> bool:
        text = (tok.text or "").lower()
        return tok.cat == "LUKU" or text.startswith(("luku", "luvu"))

    def _is_section_token(tok: Token) -> bool:
        text = (tok.text or "").lower()
        return tok.cat == "PYKALA" or "§" in text

    def _is_moment_token(tok: Token) -> bool:
        text = (tok.text or "").lower()
        return tok.cat == "MOMENTTI" or text.startswith("moment")

    # Find the movement/change verb (siirtyy/siirtyvät/siirretään, muuttuu/muuttuvat).
    verb_idx = -1
    for i, t in enumerate(span):
        if t.text.lower() in (
            "muuttuu",
            "muuttuvat",
            "siirtyvät",
            "siirtyy",
            "siirtyvat",
            "siirretään",
        ):
            verb_idx = i
            break
    if verb_idx < 0:
        return []

    # Determine kind: CHAPTER (LUKU before verb), SECTION (PYKALA before verb),
    # or MOMENT (MOMENTTI before verb).
    has_luku_before_verb = any(_is_chapter_token(span[i]) for i in range(verb_idx))
    has_pykala_before_verb = any(_is_section_token(span[i]) for i in range(verb_idx))
    has_momentti_before_verb = any(_is_moment_token(span[i]) for i in range(verb_idx))
    if not has_luku_before_verb and not has_pykala_before_verb and not has_momentti_before_verb:
        return []

    if has_luku_before_verb:
        kind = "L"
    elif has_pykala_before_verb:
        kind = "P"
    else:
        kind = "M"

    # Collect number groups anchored immediately to the source/destination unit
    # tokens rather than flattening the whole jolloin span.  This keeps
    # appositive qualifiers like ``sellaisena kuin se on ... annetussa laissa``
    # from polluting the source-side label extraction.

    def _collect_groups_tokens(group_tokens: list[Token]) -> list[list[str]]:
        """Collect number groups from an anchored token run.

        Returns a list of groups, where each group is a list of labels.
        A single number → ["5"].  A range 3–5 → ["3", "4", "5"].
        """

        def _expand_same_number_suffix_range(
            start_label: str,
            start_suffix: str,
            end_label: str,
            end_suffix: str,
        ) -> list[str] | None:
            """Expand ``32e-32h``-style section-label ranges conservatively."""
            if start_label != end_label or not start_suffix or not end_suffix:
                return None
            if len(start_suffix) != 1 or len(end_suffix) != 1:
                return None
            start_ch = start_suffix.lower()
            end_ch = end_suffix.lower()
            if not ("a" <= start_ch <= "z" and "a" <= end_ch <= "z"):
                return None
            if start_ch > end_ch:
                return None
            return [
                f"{start_label}{chr(code)}"
                for code in range(ord(start_ch), ord(end_ch) + 1)
            ]

        groups: list[list[str]] = []
        n_group = len(group_tokens)
        i = 0
        while i < n_group:
            if group_tokens[i].cat != "NUM":
                i += 1
                continue
            label = group_tokens[i].text
            # Check for letter suffix on this NUM
            letter = ""
            if i + 1 < n_group and group_tokens[i + 1].cat == "LETTER":
                letter = group_tokens[i + 1].text

            # Check if this is the start of a range: NUM DASH NUM
            # (look past optional LETTER suffix)
            next_pos = i + 1 + (1 if letter else 0)
            if (
                next_pos < n_group
                and group_tokens[next_pos].cat == "DASH"
                and next_pos + 1 < n_group
                and group_tokens[next_pos + 1].cat == "NUM"
            ):
                # Range: expand start..end inclusive
                range_end_pos = next_pos + 1
                end_label = group_tokens[range_end_pos].text
                end_letter = ""
                if range_end_pos + 1 < n_group and group_tokens[range_end_pos + 1].cat == "LETTER":
                    end_letter = group_tokens[range_end_pos + 1].text

                try:
                    start_num = int(label)
                    end_num = int(end_label)
                except ValueError:
                    # Non-integer range — treat as two separate labels
                    groups.append([label + letter])
                    i = next_pos  # will pick up end_label on next iteration
                    continue

                suffix_range = _expand_same_number_suffix_range(
                    label,
                    letter,
                    end_label,
                    end_letter,
                )
                if suffix_range is not None:
                    groups.append(suffix_range)
                    i = range_end_pos + 1 + (1 if end_letter else 0)
                    continue

                # Expand the numeric range; letter suffixes only on first/last
                expanded: list[str] = []
                for v in range(start_num, end_num + 1):
                    if v == start_num and letter:
                        expanded.append(str(v) + letter)
                    elif v == end_num and end_letter:
                        expanded.append(str(v) + end_letter)
                    else:
                        expanded.append(str(v))
                groups.append(expanded)
                # Advance past the range: NUM [LETTER] DASH NUM [LETTER]
                i = range_end_pos + 1 + (1 if end_letter else 0)
            else:
                # Single number
                groups.append([label + letter])
                i += 1 + (1 if letter else 0)
        return groups

    unit_matcher = {
        "L": _is_chapter_token,
        "P": _is_section_token,
        "M": _is_moment_token,
    }[kind]

    src_unit_indices = [i for i in range(verb_idx) if unit_matcher(span[i])]
    dst_unit_indices = [i for i in range(verb_idx + 1, n) if unit_matcher(span[i])]
    if not src_unit_indices or not dst_unit_indices:
        return []

    src_groups = _collect_groups_tokens(span[: src_unit_indices[-1]])
    destination_chapter = ""
    destination_group_start = verb_idx + 1
    if kind == "P":
        chapter_indices = [
            i
            for i in range(verb_idx + 1, dst_unit_indices[0])
            if _is_chapter_token(span[i])
        ]
        if chapter_indices:
            chapter_idx = chapter_indices[-1]
            chapter_groups = _collect_groups_tokens(span[verb_idx + 1 : chapter_idx])
            chapter_nums = [lbl for g in chapter_groups for lbl in g]
            if len(chapter_nums) == 1:
                destination_chapter = chapter_nums[0]
                destination_group_start = chapter_idx + 1
    dst_groups = _collect_groups_tokens(span[destination_group_start : dst_unit_indices[0]])

    # Flatten groups into individual labels
    src_nums: list[str] = [lbl for g in src_groups for lbl in g]
    dst_nums: list[str] = [lbl for g in dst_groups for lbl in g]

    if len(src_nums) != len(dst_nums) or not src_nums:
        return []

    def _is_contiguous_numeric_range(labels: list[str]) -> bool:
        if not labels or any(not label.isdigit() for label in labels):
            return False
        values = [int(label) for label in labels]
        return values == list(range(values[0], values[0] + len(values)))

    sorted_src_nums = sorted(src_nums, key=int) if all(label.isdigit() for label in src_nums) else []
    if (
        kind == "M"
        and sorted_src_nums
        and src_nums != sorted_src_nums
        and _is_contiguous_numeric_range(dst_nums)
        and _is_contiguous_numeric_range(sorted_src_nums)
    ):
        src_nums = sorted_src_nums

    return [
        JolloinRenumberPair(
            source_label=src,
            destination_label=dst,
            kind=kind,
            destination_chapter=destination_chapter,
        )
        for src, dst in zip(src_nums, dst_nums, strict=True)
    ]


def _extract_renumber_pairs_from_jolloin_tokens(
    tokens: list[Token], start: int, end: int
) -> list[JolloinRenumberPair]:
    """Extract every typed movement clause from one ``jolloin`` span.

    A single consequence span may contain more than one complete movement
    clause, for example ``9–15 ... siirtyvät 11–17 momentiksi, muutettu 16
    momentti ja nykyinen 17 momentti siirtyvät 20 ja 22 momentiksi``.  Each
    clause owns its own source list, verb, destination list, and unit token.
    Segmenting at those typed landmarks prevents the preceding destination
    labels from leaking into the next source list.
    """

    movement_verbs = {
        "muuttuu",
        "muuttuvat",
        "siirtyvät",
        "siirtyy",
        "siirtyvat",
        "siirretään",
    }

    def _unit_kind(tok: Token) -> str:
        text = (tok.text or "").lower()
        if tok.cat == "LUKU" or text.startswith(("luku", "luvu")):
            return "L"
        if tok.cat == "PYKALA" or "§" in text:
            return "P"
        if tok.cat == "MOMENTTI" or text.startswith("moment"):
            return "M"
        return ""

    pairs: list[JolloinRenumberPair] = []
    clause_start = start

    def _extract_coordinated_elided_pair(
        elided_start: int,
        *,
        preceding_kind: str,
    ) -> tuple[JolloinRenumberPair, int] | None:
        """Parse ``ja nykyinen N momentti M momentiksi`` after a full clause.

        Finnish coordination may elide the second movement verb:
        ``muutettu 2 momentti siirtyy 3 momentiksi ja nykyinen 3 momentti
        4 momentiksi``.  The first conjunct establishes the movement predicate;
        the second still has two complete, same-kind structural arguments.
        Admit only that exact typed production: a conjunction, an explicit
        changed/current status word, one source label and unit, and one
        translative destination label and matching unit.  Anything less stays
        residue rather than borrowing the preceding verb.
        """

        cursor = elided_start
        while cursor < end and tokens[cursor].cat == "COMMA":
            cursor += 1
        if cursor >= end or tokens[cursor].cat != "CONJ":
            return None
        cursor += 1
        if cursor >= end:
            return None
        status = (tokens[cursor].text or "").lower()
        if not status.startswith(("nykyi", "muutet")):
            return None
        cursor += 1
        if cursor >= end or tokens[cursor].cat != "NUM":
            return None
        source_label = tokens[cursor].text
        cursor += 1
        if cursor >= end or _unit_kind(tokens[cursor]) != preceding_kind:
            return None
        source_unit = tokens[cursor]
        if (source_unit.text or "").lower().endswith("ksi"):
            return None
        cursor += 1
        if cursor >= end or tokens[cursor].cat != "NUM":
            return None
        destination_label = tokens[cursor].text
        cursor += 1
        if cursor >= end or _unit_kind(tokens[cursor]) != preceding_kind:
            return None
        destination_unit = tokens[cursor]
        if not (destination_unit.text or "").lower().endswith("ksi"):
            return None
        return (
            JolloinRenumberPair(
                source_label=source_label,
                destination_label=destination_label,
                kind=preceding_kind,
            ),
            cursor + 1,
        )

    while clause_start < end:
        verb_index = next(
            (
                index
                for index in range(clause_start, end)
                if tokens[index].text.lower() in movement_verbs
            ),
            -1,
        )
        if verb_index < 0:
            break

        source_kinds = tuple(
            kind
            for index in range(clause_start, verb_index)
            if (kind := _unit_kind(tokens[index]))
        )
        if not source_kinds:
            clause_start = verb_index + 1
            continue
        kind = (
            "L"
            if "L" in source_kinds
            else "P"
            if "P" in source_kinds
            else "M"
        )
        destination_unit = next(
            (
                index
                for index in range(verb_index + 1, end)
                if _unit_kind(tokens[index]) == kind
            ),
            -1,
        )
        if destination_unit < 0:
            break

        pairs.extend(
            _extract_single_renumber_pairs_from_jolloin_tokens(
                tokens,
                clause_start,
                destination_unit + 1,
            )
        )
        clause_start = destination_unit + 1
        while pairs and (
            elided := _extract_coordinated_elided_pair(
                clause_start,
                preceding_kind=pairs[-1].kind,
            )
        ) is not None:
            pair, clause_start = elided
            pairs.append(pair)
    return pairs


def annotate_jolloin(tokens: list[Token]) -> list[Annotation]:
    """Produce jolloin consequence annotations — equivalent of strip_jolloin.

    Also extracts chapter renumber pairs from the jolloin span and stores
    them in annotation.detail["renumber_pairs"]. This unifies the two
    jolloin channels (strip_jolloin + _extract_jolloin_chapter_renumber_pairs).
    """
    n = len(tokens)
    annotations: list[Annotation] = []

    def _is_structural_after(i: int) -> bool:
        if i >= n:
            return False
        t = tokens[i]
        t_text = (t.text or "").lower()
        if t.cat == "CONJ" and i + 1 < n:
            t = tokens[i + 1]
            i = i + 1
            t_text = (t.text or "").lower()
        # Skip a leading provenance/citation span that introduces the next
        # structural target, e.g. "..., ja mainitulla lailla 989/1992 kumotun
        # 91 §:n tilalle uusi 91 §" where "mainitulla lailla 989/1992" has
        # been collapsed into a CITATION_SPAN sentinel before the fresh target.
        while t.cat in ("CITATION_SPAN", "PROVENANCE_SPAN", "STATUTE_NAME_SPAN") and i + 1 < n:
            t = tokens[i + 1]
            i = i + 1
            t_text = (t.text or "").lower()
        if t.cat in ("DOC", "UUSI", "VERB", "PYKALA", "LIITE"):
            return True
        # Replacement-insert continuation opened by a "to-be-repealed"
        # participle, e.g. "... siirtyy 5 momentiksi, ja kumotun 91 §:n
        # tilalle uusi 91 §".  The leading participial WORD ("kumotun",
        # "kumottujen", ...) introduces a fresh structural insert target, so
        # it must terminate the preceding jolloin renumber span rather than be
        # swallowed by it.  Recognize it via a short lookahead to the TILALLE
        # marker that anchors the idiom.
        if t.cat == "WORD" and t_text.startswith(("kumot", "muutet")):
            for k in range(i + 1, min(i + 6, n)):
                if tokens[k].cat == "TILALLE":
                    return True
                if tokens[k].cat in ("NUM", "LETTER", "DASH", "COMMA", "CONJ", "PYKALA", "LUKU", "WORD"):
                    continue
                break
        if (t.cat == "LUKU" and t.case == "ILL") or t_text.startswith(("luku", "luvu")) and t_text.endswith("ksi"):
            return True
        if (t.cat == "MOMENTTI" and t.case == "ILL") or t_text.startswith("moment") and t_text.endswith("ksi"):
            return True
        if t.cat == "NUM":
            for k in range(i + 1, min(i + 6, n)):
                tk = tokens[k]
                tk_text = (tk.text or "").lower()
                if tk.cat == "PYKALA" or "§" in tk_text:
                    return True
                if (
                    tk.cat == "LUKU"
                    and k + 1 < n
                    and tokens[k + 1].cat == "OTSIKKO"
                ):
                    return True
                if (tk.cat == "LUKU" and tk.case == "ILL") or tk_text.startswith(("luku", "luvu")) and tk_text.endswith("ksi"):
                    return True
                if (tk.cat == "MOMENTTI" and tk.case == "ILL") or tk_text.startswith("moment") and tk_text.endswith("ksi"):
                    return True
                if tk.cat in ("LUKU", "MOMENTTI", "OSA"):
                    # Fresh structural targets may carry a chapter/part prefix
                    # after the leading number, e.g. "17 luvun 2 §:ään".
                    # Keep scanning through that prefix instead of treating it
                    # as a non-structural break.
                    continue
                if tk.cat in ("NUM", "LETTER", "DASH", "COMMA", "CONJ"):
                    continue
                break
        return False

    def _is_move_word(tok: Token) -> bool:
        text = tok.text.lower()
        return text in ("siirtyvät", "siirtyy", "siirtyvat", "siirretään")

    def _conj_belongs_to_jolloin_renumber(span_start: int, conj_idx: int) -> bool:
        saw_move = any(_is_move_word(tok) for tok in tokens[span_start:conj_idx])
        if not saw_move:
            return True

        k = conj_idx + 1
        while k < n:
            tk = tokens[k]
            tk_text = (tk.text or "").lower()
            if tk.cat == "NUM":
                k += 1
                continue
            if tk.cat in ("LETTER", "DASH", "COMMA", "CONJ"):
                k += 1
                continue
            if (
                tk.cat in ("PYKALA", "LUKU", "MOMENTTI")
                or "§" in tk_text
                or tk_text.startswith(("luku", "luvu", "moment"))
            ):
                if tk_text.endswith("ksi"):
                    return True
                if tk.cat == "LUKU" and tk.case == "ILL":
                    return True
                if tk.cat == "MOMENTTI" and tk.case == "ILL":
                    return True
                return False
            break
        return False

    def _comma_belongs_to_jolloin_renumber(span_start: int, comma_idx: int) -> bool:
        saw_move = any(_is_move_word(tok) for tok in tokens[span_start:comma_idx])
        saw_unit_before = any(
            tok.cat in ("PYKALA", "LUKU", "MOMENTTI")
            or "§" in (tok.text or "")
            or (tok.text or "").lower().startswith(("luku", "luvu", "moment"))
            for tok in tokens[span_start:comma_idx]
        )
        saw_num_after = False
        k = comma_idx + 1
        while k < n:
            tk = tokens[k]
            tk_text = (tk.text or "").lower()
            if _is_move_word(tk):
                return True
            if tk.cat == "NUM":
                saw_num_after = True
                k += 1
                continue
            if tk.cat in ("LETTER", "DASH", "CONJ", "COMMA"):
                k += 1
                continue
            if (
                tk.cat in ("PYKALA", "LUKU", "MOMENTTI")
                or "§" in tk_text
                or tk_text.startswith(("luku", "luvu", "moment"))
            ):
                if saw_move:
                    # After the movement verb, a comma belongs to the renumber
                    # clause only when the following structural run is still a
                    # destination list ending in translative form (e.g.
                    # ``11 ja 12 §:ksi`` / ``2 ja 3 momentiksi``). A fresh
                    # outer target such as ``7 §:ään`` must terminate the span.
                    return saw_num_after and tk_text.endswith("ksi")
                if saw_unit_before:
                    # Qualified renumber clauses can insert an appositive after
                    # the source unit before the movement verb, e.g.
                    # ``jolloin nykyinen 8 luku, sellaisena kuin se on ...,
                    # siirtyy 9 luvuksi``. Keep that comma inside the jolloin
                    # span instead of terminating the renumber scan early.
                    return True
                k += 1
                continue
            if tk.cat in ("UUSI", "VERB", "DOC", "LIITE", "END", "PROV", "CITE", "PROVENANCE_SPAN", "CITATION_SPAN"):
                return False
            if _is_structural_after(k):
                return False
            k += 1
        return False

    i = 0
    while i < n:
        if tokens[i].cat != "JOLLOIN":
            i += 1
            continue
        span_start = i
        i += 1
        while i < n:
            jt = tokens[i]
            if jt.cat == "VERB":
                break
            # No-comma trailing insert continuation:
            # "... jolloin nykyinen 4 momentti siirtyy 5 momentiksi ja uusi 6 momentti"
            # The trailing "ja uusi ..." belongs to the outer structural clause,
            # not the jolloin consequence span.
            if jt.cat == "CONJ" and i + 1 < n:
                next_tok = tokens[i + 1]
                if next_tok.cat == "UUSI":
                    break
                if next_tok.cat == "DOC" and i + 2 < n and tokens[i + 2].cat == "UUSI":
                    break
                if _is_structural_after(i + 1) and not _conj_belongs_to_jolloin_renumber(span_start, i):
                    break
            if (
                jt.cat == "COMMA"
                and i + 1 < n
                and _is_structural_after(i + 1)
                and not _comma_belongs_to_jolloin_renumber(span_start, i)
            ):
                break
            i += 1
        renumber_pairs = _extract_renumber_pairs_from_jolloin_tokens(tokens, span_start, i)
        annotations.append(
            Annotation(
                kind="jolloin",
                span=Span(span_start, i),
                sentinel_cat="JOLLOIN_MOVE",
                detail={"renumber_pairs": renumber_pairs} if renumber_pairs else None,
            )
        )

    return annotations


def apply_annotations(tokens: list[Token]) -> list[Token]:
    """Full annotation pipeline — equivalent of apply_filters().

    Pure annotation implementation: no legacy strip_* filter imports.
    All producers run as annotation generators; their spans are combined
    on the immutable raw token tape and the final structural_view() produces
    the output.

    Architecture
    ============

    Phase 1 — citations + names (raw tape)
        annotate_statute_citations and annotate_statute_names run on the raw
        token tape.  Their annotations are combined into a Phase 1
        AnnotatedStream, which produces a structural view with CITATION_SPAN
        and STATUTE_NAME_SPAN sentinels via structural_view_with_map().

    Phase 2 — remaining producers on the Phase 1 structural view
        annotate_provenance, annotate_reinstatement, annotate_jolloin,
        annotate_qualifiers, annotate_end_sentinels, and annotate_punct all
        run on the Phase 1 structural view (so they see CITATION_SPAN
        sentinels, matching the legacy ordering).  Their annotation spans
        are then mapped back to raw-tape coordinates using the position map
        from structural_view_with_map().

    Final assembly
        All annotations (Phase 1 + remapped Phase 2) are combined on the
        raw token tape.  A single structural_view() call produces the final
        output, which is token-by-token identical to the legacy
        apply_filters() pipeline.

    Returns:
        Token list equivalent to apply_filters(tokens).
    """
    # Phase 1: citation + names on raw tokens
    cite_anns = annotate_statute_citations(tokens)
    name_anns = annotate_statute_names(tokens, cite_anns)
    phase1_anns = cite_anns + name_anns
    phase1_stream = AnnotatedStream(tokens=tokens, annotations=phase1_anns)
    view, view_to_raw = phase1_stream.structural_view_with_map()

    # Phase 2: all remaining producers on the Phase 1 structural view
    # annotate_formal_title_suffix runs first in Phase 2 so that provenance,
    # jolloin, and other Phase-2 producers see clean CITATION_SPAN sentinels
    # where formal title suffixes ("N §:n kumoamisesta annetun lain") appeared.
    title_suffix_anns_v = annotate_formal_title_suffix(view)
    prov_anns_v = annotate_provenance(view)
    reinst_anns_v = annotate_reinstatement(view)
    jolloin_anns_v = annotate_jolloin(view)
    qual_anns_v = annotate_qualifiers(view)
    end_anns_v = annotate_end_sentinels(view)
    punct_anns_v = annotate_punct(view)

    # Map Phase 2 annotations from view coordinates → raw-tape coordinates
    phase2_view_anns = (
        title_suffix_anns_v + prov_anns_v + reinst_anns_v + jolloin_anns_v + qual_anns_v + end_anns_v + punct_anns_v
    )
    phase2_raw_anns = [_remap_annotation(a, view_to_raw) for a in phase2_view_anns]

    # Combine all annotations on raw tape → final structural view
    all_anns = phase1_anns + phase2_raw_anns
    final_stream = AnnotatedStream(tokens=tokens, annotations=all_anns)
    return final_stream.structural_view()


def apply_annotations_with_jolloin_pairs(
    tokens: list[Token],
    *,
    view_to_raw_out: list[tuple[int, int]] | None = None,
) -> tuple[list[Token], dict[int, list[JolloinRenumberPair]]]:
    """Full annotation pipeline with jolloin renumber pair map.

    Runs the same pipeline as apply_annotations() but additionally returns
    a mapping from JOLLOIN_MOVE sentinel position (in the filtered output)
    to the renumber pairs extracted from that jolloin span.

    This enables the surface parser to emit SurfaceRenumberTail nodes natively
    when it encounters a JOLLOIN_MOVE token, rather than requiring post-parse
    enrichment in api.py.

    Returns:
        (filtered_tokens, jolloin_pair_map) where:
            filtered_tokens: same as apply_annotations(tokens)
            jolloin_pair_map: dict mapping JOLLOIN_MOVE token position in
                filtered_tokens → typed source/destination pairs.
                Only positions with non-empty renumber_pairs appear in the dict.
    """
    # Phase 1: citation + names on raw tokens (identical to apply_annotations)
    cite_anns = annotate_statute_citations(tokens)
    name_anns = annotate_statute_names(tokens, cite_anns)
    phase1_anns = cite_anns + name_anns
    phase1_stream = AnnotatedStream(tokens=tokens, annotations=phase1_anns)
    view, view_to_raw = phase1_stream.structural_view_with_map()

    # Phase 2: all remaining producers on the Phase 1 structural view
    title_suffix_anns_v = annotate_formal_title_suffix(view)
    prov_anns_v = annotate_provenance(view)
    reinst_anns_v = annotate_reinstatement(view)
    jolloin_anns_v = annotate_jolloin(view)
    qual_anns_v = annotate_qualifiers(view)
    end_anns_v = annotate_end_sentinels(view)
    punct_anns_v = annotate_punct(view)

    phase2_view_anns = (
        title_suffix_anns_v + prov_anns_v + reinst_anns_v + jolloin_anns_v + qual_anns_v + end_anns_v + punct_anns_v
    )
    phase2_raw_anns = [_remap_annotation(a, view_to_raw) for a in phase2_view_anns]

    all_anns = phase1_anns + phase2_raw_anns
    final_stream = AnnotatedStream(tokens=tokens, annotations=all_anns)
    if view_to_raw_out is None:
        filtered_tokens = final_stream.structural_view()
    else:
        filtered_tokens, final_view_to_raw = final_stream.structural_view_with_map()
        view_to_raw_out.extend(final_view_to_raw)

    # Build the JOLLOIN_MOVE position → renumber_pairs map.
    # jolloin_anns_v contains jolloin annotations in token-stream order.
    # The JOLLOIN_MOVE sentinels in filtered_tokens appear in the same order.
    # We match them positionally.
    jolloin_pair_map: dict[int, list[JolloinRenumberPair]] = {}
    jm_ann_idx = 0
    for pos, tok in enumerate(filtered_tokens):
        if tok.cat == "JOLLOIN_MOVE":
            if jm_ann_idx < len(jolloin_anns_v):
                ann = jolloin_anns_v[jm_ann_idx]
                if ann.detail and ann.detail.get("renumber_pairs"):
                    pairs_raw = ann.detail["renumber_pairs"]
                    if isinstance(pairs_raw, list):
                        pairs: list[JolloinRenumberPair] = []
                        for item in pairs_raw:
                            if isinstance(item, JolloinRenumberPair):
                                pairs.append(item)
                        if pairs:
                            jolloin_pair_map[pos] = pairs
            jm_ann_idx += 1

    return filtered_tokens, jolloin_pair_map
