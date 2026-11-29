"""New Zealand inline matching and witness comparison.

These helpers are for witness/oracle comparison only. They must not be used to
repair source XML, replay payloads, or legal tree state.

Comparison uses the core's normalization. Both comparison and replay use
whole-word boundaries for lexical endpoints. Replay uses literal offsets
inside the regions marked by the New Zealand publisher's XML.
"""

from unicodedata import category

from lawvm.core.comparison_normalization import normalize_inline_comparison_text
from lawvm.new_zealand.source_tree import NZSourceNode, NZTextSpan

__all__ = [
    "normalize_nz_inline_comparison_text",
    "normalized_nz_inline_occurrence_count",
    "normalized_nz_inline_contains",
]

def normalize_nz_inline_comparison_text(text: str) -> str:
    return normalize_inline_comparison_text(text)


def normalized_nz_inline_occurrence_count(haystack: str, needle: str) -> int:
    return len(nz_literal_text_matches(
        normalize_inline_comparison_text(haystack), normalize_inline_comparison_text(needle)
    ))


def normalized_nz_inline_contains(haystack: str, needle: str) -> bool:
    return normalized_nz_inline_occurrence_count(haystack, needle) != 0


def normalized_nz_body_occurrence_count(node: NZSourceNode, needle: str) -> int:
    return sum(normalized_nz_inline_occurrence_count(region, needle) for region in node.operative_text())


def nz_literal_text_matches(
    text: str, needle: str, *, start: int = 0, end: int | None = None,
) -> tuple[NZTextSpan, ...]:
    """Find exact non-overlapping literals confined to one source-owned region."""
    if not needle:
        return ()
    end = len(text) if end is None else end
    left_word = _word_character(needle[0])
    right_word = _word_character(needle[-1])
    matches: list[NZTextSpan] = []
    next_start = start
    while (index := text.find(needle, next_start, end)) >= 0:
        match_end = index + len(needle)
        if (
            (left_word and index > start and _word_character(text[index - 1]))
            or (right_word and match_end < end and _word_character(text[match_end]))
        ):
            next_start = index + 1
            continue
        matches.append(NZTextSpan(start=index, end=match_end))
        next_start = match_end
    return tuple(matches)


def _word_character(char: str) -> bool:
    return char.isalnum() or char == "_" or (not char.isascii() and category(char).startswith("M"))
