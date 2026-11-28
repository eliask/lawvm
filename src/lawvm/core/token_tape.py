"""Shared immutable token-tape projection contracts."""

import hashlib
from dataclasses import dataclass, field
from enum import Enum
from typing import TypedDict
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.projection_rows import require_string_key_mapping

TOKEN_LEXEME_DETAIL_RULE_ID = "token_tape.lexeme_detail_mapping"
TOKEN_ANNOTATION_DETAIL_RULE_ID = "token_tape.annotation_detail_mapping"


class VisibleIndexSelection(Enum):
    """Whether ``AnnotatedTokenView`` was given an explicit index tuple.

    ``OMITTED`` is the constructor default and the stored ``visible_indices``
    value when the caller did not pass a selection. An explicit tuple,
    including the empty tuple, is a selection and is not this mode. ``None``
    is not a mode.
    """

    OMITTED = "omitted"
    EXPLICIT = "explicit"


class TokenLexemeWire(TypedDict):
    text: str
    lemma: str
    category: str
    gram_case: str
    semantic_code: str
    char_start: int
    char_end: int
    detail: dict[str, WireValue]


class TokenTapeWire(TypedDict):
    source_hash: str
    source_length: int
    tape_schema: str
    lexeme_count: int
    lexemes: list[TokenLexemeWire]


class TokenAnnotationWire(TypedDict):
    annotation_id: str
    kind: str
    start: int
    end: int
    sentinel_kind: str
    detail: dict[str, WireValue]


class AnnotatedTokenViewWire(TypedDict):
    view_schema: str
    source_hash: str
    visible_count: int
    structural_count: int
    annotation_count: int
    visible_indices: list[int]
    structural_view_to_raw: list[list[int]]
    annotations: list[TokenAnnotationWire]


@dataclass(frozen=True, slots=True, match_args=False)
class TokenLexeme:
    """One classified token in a source-preserving token tape."""

    text: str
    lemma: str
    category: str
    gram_case: str = ""
    semantic_code: str = ""
    char_start: int = -1
    char_end: int = -1
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "text", str(self.text or ""))
        object.__setattr__(self, "lemma", str(self.lemma or ""))
        object.__setattr__(self, "category", _required_string("TokenLexeme.category", self.category))
        object.__setattr__(self, "gram_case", str(self.gram_case or ""))
        object.__setattr__(self, "semantic_code", str(self.semantic_code or ""))
        _require_int("TokenLexeme.char_start", self.char_start)
        _require_int("TokenLexeme.char_end", self.char_end)
        if self.char_start >= 0 and self.char_end >= 0 and self.char_end < self.char_start:
            raise ValueError("TokenLexeme.char_end must be >= char_start when offsets are present")
        detail = require_string_key_mapping(
            self.detail,
            owner="TokenLexeme",
            field_name="detail",
            rule_id=TOKEN_LEXEME_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(detail, path="TokenLexeme.detail"),
        )

    def to_dict(self) -> TokenLexemeWire:
        return {
            "text": self.text,
            "lemma": self.lemma,
            "category": self.category,
            "gram_case": self.gram_case,
            "semantic_code": self.semantic_code,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "detail": _wire_mapping(self.detail, path="TokenLexeme.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TokenTape:
    """Immutable source-token tape shared by frontend proof surfaces."""

    source_text: str
    lexemes: tuple[TokenLexeme, ...]
    source_hash: str = ""
    tape_schema: str = "lawvm.token_tape.v1"

    def __post_init__(self) -> None:
        source_text = str(self.source_text or "")
        object.__setattr__(self, "source_text", source_text)
        source_hash = str(self.source_hash or "") or hashlib.sha256(source_text.encode("utf-8")).hexdigest()
        object.__setattr__(self, "source_hash", source_hash)
        object.__setattr__(self, "tape_schema", _required_string("TokenTape.tape_schema", self.tape_schema))
        lexemes = tuple(self.lexemes)
        if not all(isinstance(item, TokenLexeme) for item in lexemes):
            raise ValueError("TokenTape.lexemes must contain TokenLexeme objects")
        object.__setattr__(self, "lexemes", lexemes)

    @property
    def lexeme_count(self) -> int:
        """Named population size; prefer this over protocol ``len(self)``."""
        return len(self.lexemes)

    def to_dict(self) -> TokenTapeWire:
        return {
            "source_hash": self.source_hash,
            "source_length": len(self.source_text),
            "tape_schema": self.tape_schema,
            "lexeme_count": len(self.lexemes),
            "lexemes": [lexeme.to_dict() for lexeme in self.lexemes],
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TokenAnnotation:
    """Source-preserving annotation over a token tape span."""

    annotation_id: str
    kind: str
    start: int
    end: int
    sentinel_kind: str = ""
    detail: Mapping[str, FrozenDiagnosticValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "annotation_id",
            _required_string("TokenAnnotation.annotation_id", self.annotation_id),
        )
        object.__setattr__(self, "kind", _required_string("TokenAnnotation.kind", self.kind))
        _require_int("TokenAnnotation.start", self.start)
        _require_int("TokenAnnotation.end", self.end)
        if self.start < 0:
            raise ValueError("TokenAnnotation.start must be >= 0")
        if self.end < self.start:
            raise ValueError("TokenAnnotation.end must be >= start")
        object.__setattr__(self, "sentinel_kind", str(self.sentinel_kind or ""))
        detail = require_string_key_mapping(
            self.detail,
            owner="TokenAnnotation",
            field_name="detail",
            rule_id=TOKEN_ANNOTATION_DETAIL_RULE_ID,
        )
        object.__setattr__(
            self,
            "detail",
            require_frozen_diagnostic_mapping(detail, path="TokenAnnotation.detail"),
        )

    def to_dict(self) -> TokenAnnotationWire:
        return {
            "annotation_id": self.annotation_id,
            "kind": self.kind,
            "start": self.start,
            "end": self.end,
            "sentinel_kind": self.sentinel_kind,
            "detail": _wire_mapping(self.detail, path="TokenAnnotation.detail"),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AnnotatedTokenView:
    """A parser-visible view over an immutable token tape.

    Omitting ``visible_indices`` stores ``VisibleIndexSelection.OMITTED`` and
    keeps the annotation structural stream. Passing a tuple, including ``()``,
    is an explicit selection: the empty tuple shows no lexemes. The omitted
    mode stays on ``visible_indices`` so reconstruction sees it; an empty
    tuple is not that mode.
    """

    tape: TokenTape
    annotations: tuple[TokenAnnotation, ...] = ()
    visible_indices: tuple[int, ...] | VisibleIndexSelection = VisibleIndexSelection.OMITTED
    view_schema: str = "lawvm.annotated_token_view.v1"

    def __post_init__(self) -> None:
        if not isinstance(self.tape, TokenTape):
            raise ValueError("AnnotatedTokenView.tape must be a TokenTape")
        annotations = tuple(self.annotations)
        if not all(isinstance(item, TokenAnnotation) for item in annotations):
            raise ValueError("AnnotatedTokenView.annotations must contain TokenAnnotation objects")
        object.__setattr__(self, "annotations", annotations)
        requested = self.visible_indices
        if requested is VisibleIndexSelection.OMITTED:
            # Empty tuple is an explicit selection. Keep the enum on this
            # init field so replace reconstructs the omitted selection.
            pass
        elif isinstance(requested, VisibleIndexSelection):
            raise ValueError(
                "AnnotatedTokenView.visible_indices must be omitted or an explicit index tuple"
            )
        else:
            visible_indices = tuple(requested)
            for index in visible_indices:
                if type(index) is not int:
                    raise ValueError("AnnotatedTokenView.visible_indices must contain integers")
                if index < 0 or index >= self.tape.lexeme_count:
                    raise ValueError("AnnotatedTokenView.visible_indices must reference tape lexemes")
            object.__setattr__(self, "visible_indices", visible_indices)
        object.__setattr__(
            self,
            "view_schema",
            _required_string("AnnotatedTokenView.view_schema", self.view_schema),
        )

    @property
    def index_selection(self) -> VisibleIndexSelection:
        """Selection mode stored by ``visible_indices``."""

        indices = self.visible_indices
        if indices is VisibleIndexSelection.OMITTED:
            return VisibleIndexSelection.OMITTED
        if type(indices) is tuple:
            return VisibleIndexSelection.EXPLICIT
        raise ValueError("AnnotatedTokenView index selection was not normalized")

    def _explicit_indices(self) -> tuple[int, ...]:
        indices = self.visible_indices
        if type(indices) is not tuple:
            raise ValueError("AnnotatedTokenView index selection was not normalized")
        return indices

    @property
    def visible_count(self) -> int:
        """Named population size; prefer this over protocol ``len(self)``."""
        if self.index_selection is VisibleIndexSelection.OMITTED:
            return 0
        return len(self._explicit_indices())

    def structural_view(self) -> tuple[TokenLexeme, ...]:
        """Return the parser-visible lexeme stream without mutating the tape.

        An explicit ``visible_indices`` tuple is that selection, including when
        it is empty. When the selection was omitted, annotations are applied
        over the immutable tape: annotated spans are hidden and optionally
        represented by a single sentinel lexeme at the span start.
        """

        return self.structural_view_with_map()[0]

    def structural_view_with_map(
        self,
    ) -> tuple[tuple[TokenLexeme, ...], tuple[tuple[int, int], ...]]:
        """Return structural lexemes plus their raw tape span map."""

        if self.index_selection is VisibleIndexSelection.EXPLICIT:
            indices = self._explicit_indices()
            return (
                tuple(self.tape.lexemes[index] for index in indices),
                tuple((index, index + 1) for index in indices),
            )
        if self.index_selection is not VisibleIndexSelection.OMITTED:
            raise ValueError("AnnotatedTokenView index selection was not normalized")

        covered = self._annotation_cover()
        lexemes: list[TokenLexeme] = []
        view_to_raw: list[tuple[int, int]] = []
        index = 0
        while index < len(self.tape.lexemes):
            annotation = covered[index]
            if annotation is None:
                lexemes.append(self.tape.lexemes[index])
                view_to_raw.append((index, index + 1))
                index += 1
                continue
            if annotation.sentinel_kind:
                lexemes.append(_sentinel_lexeme(annotation))
                view_to_raw.append((annotation.start, annotation.end))
            index = annotation.end
        return tuple(lexemes), tuple(view_to_raw)

    def _annotation_cover(self) -> tuple[TokenAnnotation | None, ...]:
        covered: list[TokenAnnotation | None] = [None] * len(self.tape.lexemes)
        annotations = sorted(self.annotations, key=lambda item: -(item.end - item.start))
        for annotation in annotations:
            if annotation.end > len(self.tape.lexemes):
                raise ValueError("TokenAnnotation.end must not exceed tape length")
            for index in range(annotation.start, annotation.end):
                if covered[index] is None:
                    covered[index] = annotation
        return tuple(covered)

    def to_dict(self) -> AnnotatedTokenViewWire:
        structural, view_to_raw = self.structural_view_with_map()
        return {
            "view_schema": self.view_schema,
            "source_hash": self.tape.source_hash,
            "visible_count": self.visible_count,
            "structural_count": len(structural),
            "annotation_count": len(self.annotations),
            "visible_indices": (
                []
                if self.index_selection is VisibleIndexSelection.OMITTED
                else list(self._explicit_indices())
            ),
            "structural_view_to_raw": [list(span) for span in view_to_raw],
            "annotations": [annotation.to_dict() for annotation in self.annotations],
        }


def _sentinel_lexeme(annotation: TokenAnnotation) -> TokenLexeme:
    return TokenLexeme(
        text=annotation.sentinel_kind,
        lemma=annotation.kind,
        category=annotation.sentinel_kind,
        detail={
            "annotation_id": annotation.annotation_id,
            "annotation_kind": annotation.kind,
            # ``TokenAnnotation`` validates and stores this as a FrozenDict;
            # keep the public field Mapping-shaped while carrying the frozen
            # diagnostic value into the nested lexeme detail waist.
            "annotation_detail": annotation.detail,
            "source_preserving_sentinel": True,
        },
    )


def _required_string(field_name: str, value: JsonValue) -> str:
    text = str(value or "")
    if not text:
        raise ValueError(f"{field_name} is required")
    return text


def _require_int(field_name: str, value: JsonValue) -> None:
    if type(value) is not int:
        raise ValueError(f"{field_name} must be an integer")


def _wire_mapping(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded
