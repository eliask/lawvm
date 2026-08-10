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
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label


SWEDISH_SOURCE_REFERENCE_RULE_ID = "fi.sv.source_reference.recognizer.v1"


_SWEDISH_SOURCE_TOKEN_RE = compile_classifier_regex(
    r"(?P<number>\d+[a-z]?)|(?P<section>§)|"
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
    kind: Literal["number", "section", "word", "slash", "punct"]
    text: str
    start: int
    end: int


def _tokens(text: str) -> tuple[_Token, ...]:
    return tuple(
        _Token(
            kind=cast(
                Literal["number", "section", "word", "slash", "punct"],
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
                elif descendant_word in {"mom", "moment", "momentet", "stycke", "stycket"}:
                    path.append(("subsection", _norm_num_token(descendant_number.text)))
                    end = tokens[descendant_marker_index].end

        references.append(
            SwedishSourceReference(
                address=LegalAddress(path=tuple(path)),
                source_span=text[token.start:end].strip(),
                start=token.start,
                end=end,
            )
        )
        index = max(index + 1, next_index or index + 1)

    residual = "" if references else text[:400]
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
