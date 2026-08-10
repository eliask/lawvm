"""One bounded Swedish source-reference recognizer for FI–SV payload binding.

The Finnish johtolause remains the sole owner of legal effects.  This module
only recognizes the coordinate printed in the Swedish expression's operative
formula so the payload can be selected without treating that coordinate as a
live legal target.  A failed or ambiguous recognition is deliberately typed;
there is no ordinal or text-similarity fallback.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast
import re

from lawvm.core.ir import LegalAddress
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.finland.helpers import (
    FINLEX_SECTION_RANGE_DASHES,
    _norm_num_token,
    canonical_structural_label,
)


SWEDISH_SOURCE_REFERENCE_RULE_ID = "fi.sv.source_reference.recognizer.v1"

_FINLEX_RANGE_CLASS = re.escape("".join(FINLEX_SECTION_RANGE_DASHES))

_SWEDISH_SOURCE_TOKEN_RE = compile_classifier_regex(
    # Finlex historical XML uses all of ASCII hyphen, en/em dash, and the
    # horizontal-bar character (U+2015) for one source span (for example
    # ``1―7 §``).  These are one lexical range marker here; expansion remains
    # bounded and source-selector-only below.
    rf"(?P<number>\d+[a-z]?)|(?P<section>§)|(?P<range>[{_FINLEX_RANGE_CLASS}])|"
    r"(?P<word>[^\W\d_]+)|(?P<slash>/)|(?P<punct>[.,:;()])",
    flags=re.IGNORECASE | re.UNICODE,
    classifier_id="fi.sv.source_reference.tokenizer",
)


@dataclass(frozen=True, slots=True)
class SwedishSourceReference:
    """One source/surface coordinate from a Swedish operative formula."""

    address: LegalAddress
    source_span: str
    start: int
    end: int

    def __post_init__(self) -> None:
        if not self.address.path:
            raise ValueError("SwedishSourceReference requires a non-empty address")
        if not self.source_span.strip():
            raise ValueError("SwedishSourceReference requires a source span")
        if self.start < 0 or self.end < self.start:
            raise ValueError("SwedishSourceReference has an invalid source span")

    def as_detail(self) -> dict[str, object]:
        return {
            "address": str(self.address),
            "source_span": self.source_span,
            "start": self.start,
            "end": self.end,
        }


@dataclass(frozen=True, slots=True)
class SwedishSourceReferenceParse:
    """Total result of the single Swedish source-reference recognizer."""

    references: tuple[SwedishSourceReference, ...]
    residual_text: str = ""
    rule_id: str = SWEDISH_SOURCE_REFERENCE_RULE_ID

    @property
    def status(self) -> Literal["recognized", "empty", "residual"]:
        if self.references:
            return "recognized"
        return "residual" if self.residual_text.strip() else "empty"

    def __post_init__(self) -> None:
        if self.rule_id != SWEDISH_SOURCE_REFERENCE_RULE_ID:
            raise ValueError("unregistered Swedish source-reference rule")
        if type(self.references) is not tuple or any(
            not isinstance(item, SwedishSourceReference) for item in self.references
        ):
            raise TypeError("references must be a tuple of SwedishSourceReference")
        if len(self.residual_text) > 400:
            raise ValueError("residual_text must be at most 400 characters")

    def as_detail(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "status": self.status,
            "references": [item.as_detail() for item in self.references],
            "residual_text": self.residual_text,
        }


@dataclass(frozen=True, slots=True)
class _Token:
    kind: Literal["number", "section", "word", "slash", "range", "punct"]
    text: str
    start: int
    end: int


def _tokens(text: str) -> tuple[_Token, ...]:
    return tuple(
        _Token(
            kind=cast(
                Literal["number", "section", "word", "slash", "range", "punct"],
                match.lastgroup or "punct",
            ),
            text=match.group(0),
            start=match.start(),
            end=match.end(),
        )
        for match in _SWEDISH_SOURCE_TOKEN_RE.finditer(text)
    )


def _next_meaningful(tokens: tuple[_Token, ...], index: int) -> int | None:
    while index < len(tokens):
        if tokens[index].kind not in {"punct"}:
            return index
        index += 1
    return None


def _label(token: str, *, kind: Literal["section", "chapter"]) -> str:
    return canonical_structural_label(kind, _norm_num_token(token))


_LIST_CONNECTORS = frozenset({"och", "eller", "samt"})
_MAX_SOURCE_RANGE_WIDTH = 1000


def _numeric_range_labels(
    start: str,
    end: str,
) -> tuple[str, ...] | None:
    """Expand one bounded numeric section range into typed labels.

    Swedish amendment formulas commonly use ``1–7 §`` to state the source
    body span.  This recognizer only expands bare numeric endpoints and keeps
    the expansion bounded; it never treats a range as a legal effect.
    """

    if not start.isdecimal() or not end.isdecimal():
        return None
    first = int(start)
    last = int(end)
    if first < 0 or last < first or last - first + 1 > _MAX_SOURCE_RANGE_WIDTH:
        return None
    return tuple(_label(str(value), kind="section") for value in range(first, last + 1))


def _list_prefix_indices(tokens: tuple[_Token, ...], index: int) -> tuple[int, ...]:
    """Return a contiguous comma/conjunction list ending at ``index``.

    Only a short coordinate list immediately before one ``§`` marker is
    admitted.  A citation, chapter marker, or arbitrary prose word terminates
    the walk, so the source recognizer cannot turn nearby prose into a payload
    selector.
    """

    indices = [index]
    cursor = index - 1
    while cursor >= 0:
        while cursor >= 0 and tokens[cursor].kind == "punct" and tokens[cursor].text in {
            ",",
            ";",
        }:
            cursor -= 1
        if cursor >= 0 and tokens[cursor].kind == "word":
            if tokens[cursor].text.casefold() not in _LIST_CONNECTORS:
                break
            cursor -= 1
            while cursor >= 0 and tokens[cursor].kind == "punct" and tokens[cursor].text in {
                ",",
                ";",
            }:
                cursor -= 1
        if cursor < 0 or tokens[cursor].kind != "number":
            break
        if _looks_like_citation(tokens, cursor):
            break
        indices.append(cursor)
        cursor -= 1
    return tuple(sorted(indices))


def _looks_like_citation(tokens: tuple[_Token, ...], index: int) -> bool:
    previous = tokens[index - 1] if index > 0 else None
    following = tokens[index + 1] if index + 1 < len(tokens) else None
    return bool(
        (previous is not None and previous.kind == "slash")
        or (following is not None and following.kind == "slash")
    )


def parse_swedish_source_references(text: str) -> SwedishSourceReferenceParse:
    """Recognize Swedish ``kap.``/``§`` source coordinates in one pass.

    The recognizer intentionally owns only the small formula grammar needed by
    the FI–SV payload seam.  It does not parse Swedish legal effects and never
    emits a replay operation.  Numbers in statute citations such as ``(360/68)``
    are excluded by the token grammar's slash guard.
    """

    if type(text) is not str:
        raise TypeError("Swedish source-reference text must be str")
    if not text.strip():
        return SwedishSourceReferenceParse(references=())

    tokens = _tokens(text)
    references: list[SwedishSourceReference] = []
    residual_fragments: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.kind != "number" or _looks_like_citation(tokens, index):
            index += 1
            continue

        after_number = _next_meaningful(tokens, index + 1)
        if after_number is None:
            index += 1
            continue
        marker = tokens[after_number]

        # A bare ``1–7 §`` source span owns all seven source coordinates.  The
        # old endpoint-only scan silently reduced this to ``7 §``, which made
        # every earlier target appear to have an ambiguous Swedish payload even
        # when the body inventory was unique.  Expansion is source-selector
        # evidence only; FI ClauseAST still owns the legal target.
        if marker.kind == "range":
            range_end_index = _next_meaningful(tokens, after_number + 1)
            section_marker_index = (
                _next_meaningful(tokens, range_end_index + 1)
                if range_end_index is not None
                else None
            )
            if (
                range_end_index is not None
                and section_marker_index is not None
                and tokens[range_end_index].kind == "number"
                and tokens[section_marker_index].kind == "section"
            ):
                labels = _numeric_range_labels(
                    token.text,
                    tokens[range_end_index].text,
                )
                if labels is not None:
                    source_span = text[token.start : tokens[section_marker_index].end].strip()
                    references.extend(
                        SwedishSourceReference(
                            address=LegalAddress(path=(("section", label),)),
                            source_span=source_span,
                            start=token.start,
                            end=tokens[section_marker_index].end,
                        )
                        for label in labels
                    )
                    index = section_marker_index + 1
                    continue
                residual_fragments.append(
                    text[token.start : tokens[section_marker_index].end].strip()
                )
                # A malformed/oversized range is a typed source residual; do
                # not fall through and reinterpret only its endpoint as a
                # valid source coordinate.
                index = section_marker_index + 1
                continue

        base_kind: Literal["section", "chapter"] | None = None
        cursor = after_number
        if marker.kind == "section":
            base_kind = "section"
        elif marker.kind == "word" and marker.text.casefold() in {"kap", "kapitel"}:
            base_kind = "chapter"
        if base_kind is None:
            index += 1
            continue

        base_label = _label(token.text, kind=base_kind)
        if not base_label:
            index += 1
            continue
        path: list[tuple[str, str]] = [(base_kind, base_label)]
        end = marker.end
        next_index = _next_meaningful(tokens, cursor + 1)
        descendant_consumed = False

        # ``1 kap. 2 §`` has a chapter prefix followed by a section.
        if base_kind == "chapter" and next_index is not None:
            section_number = tokens[next_index]
            section_marker_index = _next_meaningful(tokens, next_index + 1)
            if (
                section_number.kind == "number"
                and not _looks_like_citation(tokens, next_index)
                and section_marker_index is not None
                and tokens[section_marker_index].kind == "section"
            ):
                section_label = _label(section_number.text, kind="section")
                if section_label:
                    path.append(("section", section_label))
                    end = tokens[section_marker_index].end
                    cursor = section_marker_index
                    next_index = _next_meaningful(tokens, section_marker_index + 1)
                else:
                    next_index = None

        # ``8 § 8 punkten`` / ``3 § 1 mom.`` are source descendants.
        if next_index is not None:
            descendant_number = tokens[next_index]
            descendant_marker_index = _next_meaningful(tokens, next_index + 1)
            if (
                descendant_number.kind == "number"
                and not _looks_like_citation(tokens, next_index)
                and descendant_marker_index is not None
                and tokens[descendant_marker_index].kind == "word"
            ):
                descendant_word = tokens[descendant_marker_index].text.casefold()
                if descendant_word in {"punkt", "punkten", "punktet"}:
                    path.append(("item", _norm_num_token(descendant_number.text)))
                    end = tokens[descendant_marker_index].end
                    descendant_consumed = True
                elif descendant_word in {"mom", "moment", "momentet", "stycke", "stycket"}:
                    path.append(("subsection", _norm_num_token(descendant_number.text)))
                    end = tokens[descendant_marker_index].end
                    descendant_consumed = True

        reference_indices = (
            _list_prefix_indices(tokens, index)
            if base_kind == "section"
            and not descendant_consumed
            else (index,)
        )
        source_start = tokens[reference_indices[0]].start
        source_span = text[source_start:end].strip()
        reference_paths = (
            tuple(
                (("section", _label(tokens[reference_index].text, kind="section")),)
                for reference_index in reference_indices
            )
            if base_kind == "section" and not descendant_consumed
            else (tuple(path),)
        )
        references.extend(
            SwedishSourceReference(
                address=LegalAddress(path=reference_path),
                source_span=source_span,
                start=source_start,
                end=end,
            )
            for reference_path in reference_paths
        )
        index = max(index + 1, next_index or index + 1)

    residual = (
        " ".join(fragment for fragment in residual_fragments if fragment)[:400]
        if residual_fragments
        else ("" if references else text[:400])
    )
    return SwedishSourceReferenceParse(
        references=tuple(references),
        residual_text=residual,
    )


__all__ = [
    "SWEDISH_SOURCE_REFERENCE_RULE_ID",
    "SwedishSourceReference",
    "SwedishSourceReferenceParse",
    "parse_swedish_source_references",
]
