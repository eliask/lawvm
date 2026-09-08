"""Request-free source-expression denominator for one Finnish clause parse.

Every maintained ``parse_clause`` call emits exactly one
``SourceExpressionDenominatorAccount``: a bounded, non-authorizing account over
every section expression the construction grammar recognized under a governing
verb and every parser- or API-owned residual event of that same parse.  No
caller request controls whether the account exists or which actions and
residual kinds it records; the request-shaped
``source_expression_population`` remains a separate, optional observation.

Relation table (each relation has a rejection test and a preserved-freedom
test in ``tests/test_fi_source_expression_denominator.py``):

R1  Parser emission <-> denominator unit.  Every ``ParsedSection`` handed to
    the section emitter under a governing ``SourceVerb`` yields exactly one
    ``SourceExpressionUnit``.  Every parser/API residual event is owned by
    exactly one ``SourceExpressionResidualUnit``; identical residual events
    aggregate into one unit whose ``multiplicity`` counts them.  Nothing is
    dropped or truncated: beyond the retained bound an event is committed by
    a ``SourceExpressionDenominatorOverflow`` (omitted count + streaming
    digest) and still counted in the denominator.
R2  Unit <-> identity.  An expression root commits the parser input source
    hash, the exact token span, the action, the complete detached
    ``SourceExpressionSectionDraft`` projection, and its parser-owned sentinel
    continuation span.  A residual root commits the source hash, typed kind,
    action/span when known, the bounded detail commitment, and multiplicity.
    ``source_order`` / ``first_source_order`` are accounting data and never
    enter a root.
R3  Account <-> conservation.  ``action_count``, ``expression_count``,
    ``residual_count``, ``unit_count`` and every root are constructor-derived
    (``init=False``); ``unit_count == expression_count + residual_count``.  A
    caller supplies no count, root, completeness boolean, or authority bit.
R4  Account <-> parse result.  ``ClauseParseResult`` produced by
    ``parse_clause`` always carries the account.  A result constructed outside
    the maintained parse carries the typed
    ``SourceExpressionDenominatorAbsence``, never ``None``.
R5  Independent checker.  ``source_expression_denominator_check`` rebuilds
    every root and count from the detached typed facts without calling the
    parser or this recorder, and returns a typed agreement/disagreement.
R6  Non-authorizing.  ``authorizes_mutation`` and ``replay_authorized`` are
    class constants fixed at ``False``; the account binds no work, decides no
    eligibility, and carries no ``ResolvedOp``/``LegalOperation``.
R7  Parser lane <-> residual population.  ``GRAMMAR_OWNED`` carries no
    ``PARSER_DECLINED`` / ``GRAMMAR_PARSE_NOT_ATTEMPTED`` unit;
    ``LEGACY_REFERENCE_FALLBACK`` carries exactly one ``PARSER_DECLINED`` unit;
    ``OLD_PARSER_FORCED`` carries exactly one ``GRAMMAR_PARSE_NOT_ATTEMPTED``
    unit and no grammar-owned expression, action, or parser-side residual.

Four-way field-freedom classification:

* ``SourceExpressionUnit``: ``action``, ``draft`` and
  ``sentinel_continuation_span`` are independent parser facts;
  ``source_hash`` is jointly constrained (equals the account hash);
  ``source_order`` is jointly constrained (an exact non-negative integer,
  distinct across the account); ``root`` is derived.
* ``SourceExpressionResidualUnit``: ``kind`` is independent; ``action`` and
  ``span`` are free only jointly with ``kind`` (closed allowance table);
  ``detail`` / ``detail_truncated`` / ``detail_digest`` are jointly
  constrained (an untruncated detail must digest to its commitment; a
  truncated detail retains exactly the bounded prefix); ``multiplicity`` is
  jointly constrained with ``kind`` (exactly one for parse-level rows,
  otherwise ``>= 1``); ``first_source_order`` is accounting; ``root`` is
  derived.
* ``SourceExpressionDenominatorOverflow``: ``category`` and ``omitted_count``
  are independent; ``omitted_digest`` is independent evidence that cannot be
  recomputed from retained fields; ``root`` is derived.
* ``SourceExpressionDenominatorAccount``: ``source_hash``,
  ``parser_token_count``, ``parser_lane``, ``actions``, ``expressions``,
  ``residuals`` and ``overflows`` are the admitted population; lane, residual
  kinds, unit hashes, spans, overflow categories, residual identities and
  source orders are jointly constrained; every count and ``account_root`` is
  derived; a caller-supplied parser input text is independent evidence that
  may disagree with ``source_hash`` (the checker reports it).

Order law: ``actions`` are committed in verb-group source order (semantic);
expression and residual roots are committed as sorted multisets, so the
account root is invariant under emission-order permutation of the retained
population.  An overflow digest is a streaming commitment to the omitted
sequence and is therefore order-sensitive by construction.  Multiplicity
law: expression units are distinct occurrences; residual units aggregate by
identity with explicit multiplicity.

Nonclaims: the account decides no eligibility, binds no work, and does not
compare itself with the ``SurfaceClause``; the process receiving edge joins
it to the acquired clause and work pair later.  API residual rows are
committed as bounded detail text, not decoded into a closed row vocabulary.
"""

import hashlib
from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, assert_never, final

from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionNumericInterval,
    SourceExpressionPopulationRecorder,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSectionDraft,
    SourceExpressionSubReference,
    SourceExpressionTerminalCode,
)
from lawvm.core.semantic_types import FacetKind
from lawvm.finland.johtolause.dotted_coordinate import DottedProvisionCoordinate
from lawvm.finland.source_verb import SourceVerb
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash

SOURCE_EXPRESSION_DENOMINATOR_SCHEMA = "lawvm.fi.source_expression_denominator.v1"
SOURCE_EXPRESSION_DENOMINATOR_EXPRESSION_DOMAIN = "lawvm.fi.source_expression_denominator_expression.v1"
SOURCE_EXPRESSION_DENOMINATOR_RESIDUAL_DOMAIN = "lawvm.fi.source_expression_denominator_residual.v1"
SOURCE_EXPRESSION_DENOMINATOR_OVERFLOW_DOMAIN = "lawvm.fi.source_expression_denominator_overflow.v1"
SOURCE_EXPRESSION_DENOMINATOR_DETAIL_DOMAIN = "lawvm.fi.source_expression_denominator_detail.v1"
MAX_RETAINED_EXPRESSIONS = 64
MAX_RETAINED_ORDINARY_RESIDUALS = 64
MAX_RETAINED_ACTIONS = 64
MAX_RESIDUAL_DETAIL_CHARS = 400
MAX_EXPRESSION_MEMBER_COUNT = 256
MAX_EXPRESSION_LABEL_CHARS = 200
_SOURCE_HASH_HEX_LENGTH = 64
_DIGEST_PREFIX = "sha256:"
_HEX_DIGITS = frozenset("0123456789abcdef")
_GRAMMAR_OWNED_LANE_ID = "grammar_owned"
_LEGACY_REFERENCE_FALLBACK_LANE_ID = "legacy_reference_fallback"
_OLD_PARSER_FORCED_LANE_ID = "old_parser_forced"


class SourceExpressionParserLane(Enum):
    """Which parser lane produced the surface clause of this parse."""

    GRAMMAR_OWNED = "grammar_owned"
    LEGACY_REFERENCE_FALLBACK = "legacy_reference_fallback"
    OLD_PARSER_FORCED = "old_parser_forced"


class SourceExpressionResidualKind(Enum):
    """Closed parser/API residual species owned by the denominator."""

    PARSER_DECLINED = "parser_declined"
    GRAMMAR_PARSE_NOT_ATTEMPTED = "grammar_parse_not_attempted"
    NO_EXPRESSION = "no_expression"
    NO_TYPED_ACTION = "no_typed_action"
    NON_SECTION_TARGET = "non_section_target"
    CONTINUATION_CONSUMED = "continuation_consumed"
    EXPRESSION_DETACH_OVERFLOW = "expression_detach_overflow"
    PARSE_ERROR = "parse_error"
    PARSE_RESULT_RESIDUAL = "parse_result_residual"


class SourceExpressionOverflowCategory(Enum):
    """Which bounded population an overflow commitment accounts for."""

    ACTIONS = "actions"
    EXPRESSIONS = "expressions"
    RESIDUALS = "residuals"


class SourceExpressionDenominatorAbsence(Enum):
    """Typed absence for a result not produced by the maintained parse."""

    RESULT_NOT_FROM_MAINTAINED_PARSE = "result_not_from_maintained_parse"


# Residual kinds that occur at most once per parse and are always retained so
# the lane relation (R7) and the parse-error fact never fall into overflow.
PARSE_LEVEL_RESIDUAL_KINDS = frozenset(
    {
        SourceExpressionResidualKind.PARSER_DECLINED,
        SourceExpressionResidualKind.GRAMMAR_PARSE_NOT_ATTEMPTED,
        SourceExpressionResidualKind.PARSE_ERROR,
    }
)
# Residual kinds emitted by the grammar parser itself (not by the API).
GRAMMAR_SIDE_RESIDUAL_KINDS = frozenset(
    {
        SourceExpressionResidualKind.PARSER_DECLINED,
        SourceExpressionResidualKind.NO_EXPRESSION,
        SourceExpressionResidualKind.NO_TYPED_ACTION,
        SourceExpressionResidualKind.NON_SECTION_TARGET,
        SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
    }
)
_RESIDUAL_KINDS_WITH_ACTION = frozenset(
    {
        SourceExpressionResidualKind.NO_EXPRESSION,
        SourceExpressionResidualKind.NON_SECTION_TARGET,
        SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
    }
)
_RESIDUAL_KINDS_WITH_SPAN = frozenset(
    {
        SourceExpressionResidualKind.NO_EXPRESSION,
        SourceExpressionResidualKind.NO_TYPED_ACTION,
        SourceExpressionResidualKind.NON_SECTION_TARGET,
        SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
    }
)
MAX_RETAINED_RESIDUALS = MAX_RETAINED_ORDINARY_RESIDUALS + len(PARSE_LEVEL_RESIDUAL_KINDS)


class SourceExpressionDenominatorError(ValueError):
    """A denominator carrier or recorder contract was violated."""


def _require_non_negative_int(value: int, field_name: str) -> None:
    if type(value) is not int:
        raise TypeError(f"{field_name} must be exactly int, got {type(value).__name__}")
    if value < 0:
        raise SourceExpressionDenominatorError(f"{field_name} must be non-negative")


def _require_source_hash(value: str, field_name: str) -> None:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str, got {type(value).__name__}")
    if len(value) != _SOURCE_HASH_HEX_LENGTH or any(char not in _HEX_DIGITS for char in value):
        raise SourceExpressionDenominatorError(f"{field_name} must be a 64-character lowercase sha256 hex digest")


def _require_digest(value: str, field_name: str) -> None:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str, got {type(value).__name__}")
    if len(value) != len(_DIGEST_PREFIX) + _SOURCE_HASH_HEX_LENGTH or not value.startswith(_DIGEST_PREFIX):
        raise SourceExpressionDenominatorError(f"{field_name} must be a sha256 digest")
    if any(char not in _HEX_DIGITS for char in value[len(_DIGEST_PREFIX) :]):
        raise SourceExpressionDenominatorError(f"{field_name} must be a sha256 digest")


def _require_span(value: tuple[int, int], field_name: str) -> None:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple, got {type(value).__name__}")
    if len(value) != 2:
        raise SourceExpressionDenominatorError(f"{field_name} must have exactly two coordinates")
    _require_non_negative_int(value[0], f"{field_name}.start")
    _require_non_negative_int(value[1], f"{field_name}.end")
    if value[1] <= value[0]:
        raise SourceExpressionDenominatorError(f"{field_name} must be a non-empty interval")


def _require_optional_action(value: SourceVerb | None, field_name: str) -> None:
    if value is not None and type(value) is not SourceVerb:
        raise TypeError(f"{field_name} must be exactly SourceVerb or None, got {type(value).__name__}")


def residual_detail_digest(detail: str) -> str:
    """Commit one residual detail with the versioned streaming detail codec."""
    if type(detail) is not str:
        raise TypeError(f"residual detail must be exactly str, got {type(detail).__name__}")
    digest = hashlib.sha256()
    digest.update(b"lawvm:" + SOURCE_EXPRESSION_DENOMINATOR_DETAIL_DOMAIN.encode("utf-8") + b"\x00")
    byte_length = sum(len(detail[start : start + 4096].encode("utf-8")) for start in range(0, len(detail), 4096))
    digest.update(byte_length.to_bytes(8, "big"))
    for start in range(0, len(detail), 4096):
        digest.update(detail[start : start + 4096].encode("utf-8"))
    return _DIGEST_PREFIX + digest.hexdigest()


def decode_source_expression_parser_lane(lane_id: str) -> SourceExpressionParserLane:
    """Decode the production facade's lane identifier into the closed enum."""
    if type(lane_id) is not str:
        raise TypeError(f"parser lane id must be exactly str, got {type(lane_id).__name__}")
    if lane_id == _GRAMMAR_OWNED_LANE_ID:
        return SourceExpressionParserLane.GRAMMAR_OWNED
    if lane_id == _LEGACY_REFERENCE_FALLBACK_LANE_ID:
        return SourceExpressionParserLane.LEGACY_REFERENCE_FALLBACK
    if lane_id == _OLD_PARSER_FORCED_LANE_ID:
        return SourceExpressionParserLane.OLD_PARSER_FORCED
    raise SourceExpressionDenominatorError(f"parser lane id {lane_id!r} is not a production parser lane")


def residual_kind_for_terminal_code(
    code: SourceExpressionTerminalCode,
) -> SourceExpressionResidualKind:
    """Map a parser-facing terminal code onto the closed residual species.

    Only the codes the grammar parser and section emitter report through the
    observation seam are parser-facing.  Every request-side code is a contract
    violation here because the request-shaped recorder derives those itself.
    """
    if type(code) is not SourceExpressionTerminalCode:
        raise TypeError(f"terminal code must be exactly SourceExpressionTerminalCode, got {type(code).__name__}")
    match code:
        case SourceExpressionTerminalCode.PARSER_DECLINED:
            return SourceExpressionResidualKind.PARSER_DECLINED
        case SourceExpressionTerminalCode.NO_EXPRESSION:
            return SourceExpressionResidualKind.NO_EXPRESSION
        case SourceExpressionTerminalCode.UNSUPPORTED_ACTION:
            return SourceExpressionResidualKind.NO_TYPED_ACTION
        case SourceExpressionTerminalCode.UNSUPPORTED_TARGET_SHAPE:
            return SourceExpressionResidualKind.NON_SECTION_TARGET
        case SourceExpressionTerminalCode.NON_PROFILE_CONTINUATION_CONSUMED:
            return SourceExpressionResidualKind.CONTINUATION_CONSUMED
        case SourceExpressionTerminalCode.CARDINALITY_OVERFLOW:
            return SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW
        case (
            SourceExpressionTerminalCode.MULTIPLE_VERB_GROUPS
            | SourceExpressionTerminalCode.MULTIPLE_EXPRESSIONS
            | SourceExpressionTerminalCode.UNSUPPORTED_SECTION_FORM
            | SourceExpressionTerminalCode.UNSUPPORTED_SCOPE
            | SourceExpressionTerminalCode.UNSUPPORTED_SUBREFERENCE
            | SourceExpressionTerminalCode.NON_CONJUNCTIVE_FANOUT
            | SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS
            | SourceExpressionTerminalCode.SOURCE_WITNESS_MISSING
            | SourceExpressionTerminalCode.SOURCE_REQUEST_MISMATCH
            | SourceExpressionTerminalCode.PARSER_RESULT_ERROR
            | SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL
            | SourceExpressionTerminalCode.NON_PROFILE_SURFACE_OUTPUT
            | SourceExpressionTerminalCode.TERMINAL_OVERFLOW
        ):
            raise SourceExpressionDenominatorError(
                f"terminal code {code.value!r} is request-side, not a parser-facing event"
            )
        case _:
            assert_never(code)


def _scope_projection(scope: SourceExpressionScope, field_name: str) -> dict[str, JsonValue]:
    if type(scope) is not SourceExpressionScope:
        raise TypeError(f"{field_name} must be exactly SourceExpressionScope")
    if type(scope.kind) is not SourceExpressionScopeKind:
        raise TypeError(f"{field_name}.kind must be exactly SourceExpressionScopeKind")
    if scope.value is not None and type(scope.value) is not str:
        raise TypeError(f"{field_name}.value must be exactly str or None")
    return {"kind": scope.kind.value, "value": scope.value}


def _number_projection(number: SourceExpressionNumber, field_name: str) -> dict[str, JsonValue]:
    if type(number) is not SourceExpressionNumber:
        raise TypeError(f"{field_name} must be exactly SourceExpressionNumber")
    if type(number.number) is not str or type(number.suffix) is not str:
        raise TypeError(f"{field_name} number and suffix must be exactly str")
    return {"number": number.number, "suffix": number.suffix}


def _interval_projection(
    interval: SourceExpressionNumericInterval,
    field_name: str,
) -> dict[str, JsonValue]:
    if type(interval) is not SourceExpressionNumericInterval:
        raise TypeError(f"{field_name} must be exactly SourceExpressionNumericInterval")
    _require_non_negative_int(interval.start_number, f"{field_name}.start_number")
    _require_non_negative_int(interval.end_number, f"{field_name}.end_number")
    _require_non_negative_int(
        interval.expanded_member_start_index,
        f"{field_name}.expanded_member_start_index",
    )
    if interval.chapter_label is not None and type(interval.chapter_label) is not str:
        raise TypeError(f"{field_name}.chapter_label must be exactly str or None")
    return {
        "start_number": interval.start_number,
        "end_number": interval.end_number,
        "chapter_label": interval.chapter_label,
        "expanded_member_start_index": interval.expanded_member_start_index,
    }


def _subreference_projection(
    reference: SourceExpressionSubReference,
    field_name: str,
) -> dict[str, JsonValue]:
    if type(reference) is not SourceExpressionSubReference:
        raise TypeError(f"{field_name} must be exactly SourceExpressionSubReference")
    _require_non_negative_int(reference.momentti, f"{field_name}.momentti")
    for text_name, text_value in (
        ("momentti_suffix", reference.momentti_suffix),
        ("item", reference.item),
        ("subitem", reference.subitem),
        ("special", reference.special),
    ):
        if type(text_value) is not str:
            raise TypeError(f"{field_name}.{text_name} must be exactly str")
    if reference.facet is not None and type(reference.facet) is not FacetKind:
        raise TypeError(f"{field_name}.facet must be exactly FacetKind or None")
    dotted: list[int] | None = None
    if reference.dotted_coordinate is not None:
        if type(reference.dotted_coordinate) is not DottedProvisionCoordinate:
            raise TypeError(f"{field_name}.dotted_coordinate must be exactly DottedProvisionCoordinate")
        if type(reference.dotted_coordinate.parts) is not tuple:
            raise TypeError(f"{field_name}.dotted_coordinate.parts must be exactly tuple")
        dotted = []
        for index, part in enumerate(reference.dotted_coordinate.parts):
            _require_non_negative_int(part, f"{field_name}.dotted_coordinate.parts[{index}]")
            dotted.append(part)
    return {
        "momentti": reference.momentti,
        "momentti_suffix": reference.momentti_suffix,
        "item": reference.item,
        "subitem": reference.subitem,
        "facet": reference.facet.value if reference.facet is not None else None,
        "special": reference.special,
        "dotted_coordinate": dotted,
    }


def _require_tuple(value: tuple[object, ...], field_name: str) -> None:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple, got {type(value).__name__}")


def expression_draft_projection(
    draft: SourceExpressionSectionDraft,
    *,
    sentinel_continuation_span: tuple[int, int] | None = None,
) -> dict[str, JsonValue]:
    """Project every detached section fact with exact-type admission."""
    if type(draft) is not SourceExpressionSectionDraft:
        raise TypeError(f"expression draft must be exactly SourceExpressionSectionDraft, got {type(draft).__name__}")
    if type(draft.form) is not SourceExpressionForm:
        raise TypeError("expression draft form must be exactly SourceExpressionForm")
    _require_span(draft.span, "expression draft span")
    if type(draft.witness_rule_id) is not str:
        raise TypeError("expression draft witness rule must be exactly str")
    for tuple_name, tuple_value in (
        ("numbers", draft.numbers),
        ("numeric_intervals", draft.numeric_intervals),
        ("subreferences", draft.subreferences),
        ("renumber_targets", draft.renumber_targets),
        ("renumber_backref_subreferences", draft.renumber_backref_subreferences),
    ):
        _require_tuple(tuple_value, f"expression draft {tuple_name}")
    if draft.renumber_base_span_end is not None:
        _require_non_negative_int(
            draft.renumber_base_span_end,
            "expression draft renumber_base_span_end",
        )
    if type(draft.last_separator_is_conjunction) is not bool:
        raise TypeError("expression draft conjunction flag must be exactly bool")
    if sentinel_continuation_span is not None:
        _require_span(
            sentinel_continuation_span,
            "expression sentinel_continuation_span",
        )
        if sentinel_continuation_span[0] < draft.span[0] or sentinel_continuation_span[1] > draft.span[1]:
            raise SourceExpressionDenominatorError("expression sentinel continuation is outside the expression span")
    return {
        "form": draft.form.value,
        "span": [draft.span[0], draft.span[1]],
        "witness_rule_id": draft.witness_rule_id,
        "numbers": [
            _number_projection(number, f"expression draft numbers[{index}]")
            for index, number in enumerate(draft.numbers)
        ],
        "numeric_intervals": [
            _interval_projection(interval, f"expression draft numeric_intervals[{index}]")
            for index, interval in enumerate(draft.numeric_intervals)
        ],
        "chapter_scope": _scope_projection(draft.chapter_scope, "expression draft chapter_scope"),
        "part_scope": _scope_projection(draft.part_scope, "expression draft part_scope"),
        "subreferences": [
            _subreference_projection(reference, f"expression draft subreferences[{index}]")
            for index, reference in enumerate(draft.subreferences)
        ],
        "renumber_targets": [
            _number_projection(number, f"expression draft renumber_targets[{index}]")
            for index, number in enumerate(draft.renumber_targets)
        ],
        "renumber_backref_subreferences": [
            _subreference_projection(
                reference,
                f"expression draft renumber_backref_subreferences[{index}]",
            )
            for index, reference in enumerate(draft.renumber_backref_subreferences)
        ],
        "renumber_base_span_end": draft.renumber_base_span_end,
        "last_separator_is_conjunction": draft.last_separator_is_conjunction,
        "sentinel_continuation_span": (
            [
                sentinel_continuation_span[0],
                sentinel_continuation_span[1],
            ]
            if sentinel_continuation_span is not None
            else None
        ),
    }


def expression_unit_identity(
    *,
    source_hash: str,
    action: SourceVerb,
    draft: SourceExpressionSectionDraft,
    sentinel_continuation_span: tuple[int, int] | None,
) -> str:
    """Return the expression root from its identity-bearing primitives."""
    _require_source_hash(source_hash, "expression source hash")
    if type(action) is not SourceVerb:
        raise TypeError(f"expression action must be exactly SourceVerb, got {type(action).__name__}")
    return leaf_hash(
        SOURCE_EXPRESSION_DENOMINATOR_EXPRESSION_DOMAIN,
        {
            "schema": SOURCE_EXPRESSION_DENOMINATOR_SCHEMA,
            "source_hash": source_hash,
            "action": action.value,
            "expression": expression_draft_projection(
                draft,
                sentinel_continuation_span=sentinel_continuation_span,
            ),
        },
    )


def residual_unit_identity(
    *,
    source_hash: str,
    kind: SourceExpressionResidualKind,
    action: SourceVerb | None,
    span: tuple[int, int] | None,
    detail_digest: str,
    multiplicity: int,
) -> str:
    """Return the residual root from its identity-bearing primitives."""
    _require_source_hash(source_hash, "residual source hash")
    if type(kind) is not SourceExpressionResidualKind:
        raise TypeError(f"residual kind must be exactly SourceExpressionResidualKind, got {type(kind).__name__}")
    _require_optional_action(action, "residual action")
    if span is not None:
        _require_span(span, "residual span")
    _require_digest(detail_digest, "residual detail digest")
    _require_non_negative_int(multiplicity, "residual multiplicity")
    if multiplicity == 0:
        raise SourceExpressionDenominatorError("residual multiplicity must be at least one")
    return leaf_hash(
        SOURCE_EXPRESSION_DENOMINATOR_RESIDUAL_DOMAIN,
        {
            "schema": SOURCE_EXPRESSION_DENOMINATOR_SCHEMA,
            "source_hash": source_hash,
            "kind": kind.value,
            "action": action.value if action is not None else None,
            "span": [span[0], span[1]] if span is not None else None,
            "detail_digest": detail_digest,
            "multiplicity": multiplicity,
        },
    )


def overflow_identity(
    *,
    source_hash: str,
    category: SourceExpressionOverflowCategory,
    omitted_count: int,
    omitted_digest: str,
) -> str:
    """Return the overflow root from its identity-bearing primitives."""
    _require_source_hash(source_hash, "overflow source hash")
    if type(category) is not SourceExpressionOverflowCategory:
        raise TypeError(
            f"overflow category must be exactly SourceExpressionOverflowCategory, got {type(category).__name__}"
        )
    _require_non_negative_int(omitted_count, "overflow omitted count")
    if omitted_count == 0:
        raise SourceExpressionDenominatorError("overflow omitted count must be at least one")
    _require_digest(omitted_digest, "overflow omitted digest")
    return leaf_hash(
        SOURCE_EXPRESSION_DENOMINATOR_OVERFLOW_DOMAIN,
        {
            "schema": SOURCE_EXPRESSION_DENOMINATOR_SCHEMA,
            "source_hash": source_hash,
            "category": category.value,
            "omitted_count": omitted_count,
            "omitted_digest": omitted_digest,
        },
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionUnit:
    """One recognized section expression under its governing verb (R1, R2)."""

    source_hash: str
    action: SourceVerb
    draft: SourceExpressionSectionDraft
    source_order: int
    sentinel_continuation_span: tuple[int, int] | None = None
    root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_non_negative_int(self.source_order, "expression source order")
        object.__setattr__(
            self,
            "root",
            expression_unit_identity(
                source_hash=self.source_hash,
                action=self.action,
                draft=self.draft,
                sentinel_continuation_span=self.sentinel_continuation_span,
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionOmittedNumberFact:
    """One raw parser number retained only until an overflow commitment."""

    number: str
    suffix: str

    def __post_init__(self) -> None:
        if type(self.number) is not str or type(self.suffix) is not str:
            raise TypeError("omitted expression number and suffix must be exactly str")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionOmittedNumericIntervalFact:
    """One raw parser interval retained only until an overflow commitment."""

    start_number: int
    end_number: int
    chapter_label: str | None
    expanded_member_start_index: int

    def __post_init__(self) -> None:
        for name, value in (
            ("start_number", self.start_number),
            ("end_number", self.end_number),
            ("expanded_member_start_index", self.expanded_member_start_index),
        ):
            if type(value) is not int:
                raise TypeError(f"omitted expression interval {name} must be exactly int")
        if self.chapter_label is not None and type(self.chapter_label) is not str:
            raise TypeError("omitted expression interval chapter_label must be str or None")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionOmittedScopeFact:
    """One effective parser scope retained only until an overflow commitment."""

    kind: SourceExpressionScopeKind
    value: str | None

    def __post_init__(self) -> None:
        if type(self.kind) is not SourceExpressionScopeKind:
            raise TypeError("omitted expression scope kind must be SourceExpressionScopeKind")
        if self.value is not None and type(self.value) is not str:
            raise TypeError("omitted expression scope value must be str or None")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionOmittedSubReferenceFact:
    """One raw parser subreference retained until an overflow commitment."""

    momentti: int
    momentti_suffix: str
    item: str
    subitem: str
    facet: FacetKind | None
    special: str
    dotted_coordinate_parts: tuple[int, ...] | None

    def __post_init__(self) -> None:
        if type(self.momentti) is not int:
            raise TypeError("omitted expression subreference momentti must be exactly int")
        for name, value in (
            ("momentti_suffix", self.momentti_suffix),
            ("item", self.item),
            ("subitem", self.subitem),
            ("special", self.special),
        ):
            if type(value) is not str:
                raise TypeError(f"omitted expression subreference {name} must be exactly str")
        if self.facet is not None and type(self.facet) is not FacetKind:
            raise TypeError("omitted expression subreference facet must be FacetKind or None")
        if self.dotted_coordinate_parts is not None:
            if type(self.dotted_coordinate_parts) is not tuple:
                raise TypeError("omitted expression dotted coordinate parts must be exactly tuple")
            for index, part in enumerate(self.dotted_coordinate_parts):
                if type(part) is not int:
                    raise TypeError(f"omitted expression dotted coordinate parts[{index}] must be exactly int")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionOmittedExpressionFacts:
    """Complete typed parser facts streamed into an expression overflow."""

    form: SourceExpressionForm
    span: tuple[int, int]
    witness_rule_id: str
    numbers: tuple[SourceExpressionOmittedNumberFact, ...]
    numeric_intervals: tuple[SourceExpressionOmittedNumericIntervalFact, ...]
    chapter_scope: SourceExpressionOmittedScopeFact
    part_scope: SourceExpressionOmittedScopeFact
    subreferences: tuple[SourceExpressionOmittedSubReferenceFact, ...]
    renumber_targets: tuple[SourceExpressionOmittedNumberFact, ...]
    renumber_backref_subreferences: tuple[SourceExpressionOmittedSubReferenceFact, ...]
    renumber_base_span_end: int | None
    last_separator_is_conjunction: bool
    sentinel_continuation_span: tuple[int, int] | None

    def __post_init__(self) -> None:
        if type(self.form) is not SourceExpressionForm:
            raise TypeError("omitted expression form must be SourceExpressionForm")
        _require_span(self.span, "omitted expression span")
        if type(self.witness_rule_id) is not str:
            raise TypeError("omitted expression witness_rule_id must be exactly str")
        for name, values, expected in (
            ("numbers", self.numbers, SourceExpressionOmittedNumberFact),
            (
                "numeric_intervals",
                self.numeric_intervals,
                SourceExpressionOmittedNumericIntervalFact,
            ),
            (
                "subreferences",
                self.subreferences,
                SourceExpressionOmittedSubReferenceFact,
            ),
            (
                "renumber_targets",
                self.renumber_targets,
                SourceExpressionOmittedNumberFact,
            ),
            (
                "renumber_backref_subreferences",
                self.renumber_backref_subreferences,
                SourceExpressionOmittedSubReferenceFact,
            ),
        ):
            if type(values) is not tuple:
                raise TypeError(f"omitted expression {name} must be exactly tuple")
            for index, value in enumerate(values):
                if type(value) is not expected:
                    raise TypeError(f"omitted expression {name}[{index}] must be exactly {expected.__name__}")
        if type(self.chapter_scope) is not SourceExpressionOmittedScopeFact:
            raise TypeError("omitted expression chapter_scope has invalid type")
        if type(self.part_scope) is not SourceExpressionOmittedScopeFact:
            raise TypeError("omitted expression part_scope has invalid type")
        if self.renumber_base_span_end is not None and (type(self.renumber_base_span_end) is not int):
            raise TypeError("omitted expression renumber_base_span_end must be int or None")
        if type(self.last_separator_is_conjunction) is not bool:
            raise TypeError("omitted expression last_separator_is_conjunction must be exactly bool")
        if self.sentinel_continuation_span is not None:
            _require_span(
                self.sentinel_continuation_span,
                "omitted expression sentinel_continuation_span",
            )
            if self.sentinel_continuation_span[0] < self.span[0] or self.sentinel_continuation_span[1] > self.span[1]:
                raise SourceExpressionDenominatorError("omitted expression sentinel continuation is outside its span")


def _omitted_expression_projection(
    facts: SourceExpressionOmittedExpressionFacts,
) -> dict[str, JsonValue]:
    """Project all overflowed parser facts without applying retention bounds."""
    if type(facts) is not SourceExpressionOmittedExpressionFacts:
        raise TypeError("omitted expression facts must be exactly SourceExpressionOmittedExpressionFacts")

    def number(
        value: SourceExpressionOmittedNumberFact,
    ) -> dict[str, JsonValue]:
        return {"number": value.number, "suffix": value.suffix}

    def interval(
        value: SourceExpressionOmittedNumericIntervalFact,
    ) -> dict[str, JsonValue]:
        return {
            "start_number": value.start_number,
            "end_number": value.end_number,
            "chapter_label": value.chapter_label,
            "expanded_member_start_index": value.expanded_member_start_index,
        }

    def scope(value: SourceExpressionOmittedScopeFact) -> dict[str, JsonValue]:
        return {"kind": value.kind.value, "value": value.value}

    def subreference(
        value: SourceExpressionOmittedSubReferenceFact,
    ) -> dict[str, JsonValue]:
        return {
            "momentti": value.momentti,
            "momentti_suffix": value.momentti_suffix,
            "item": value.item,
            "subitem": value.subitem,
            "facet": value.facet.value if value.facet is not None else None,
            "special": value.special,
            "dotted_coordinate": (
                list(value.dotted_coordinate_parts) if value.dotted_coordinate_parts is not None else None
            ),
        }

    continuation = facts.sentinel_continuation_span
    return {
        "form": facts.form.value,
        "span": [facts.span[0], facts.span[1]],
        "witness_rule_id": facts.witness_rule_id,
        "numbers": [number(value) for value in facts.numbers],
        "numeric_intervals": [interval(value) for value in facts.numeric_intervals],
        "chapter_scope": scope(facts.chapter_scope),
        "part_scope": scope(facts.part_scope),
        "subreferences": [subreference(value) for value in facts.subreferences],
        "renumber_targets": [number(value) for value in facts.renumber_targets],
        "renumber_backref_subreferences": [subreference(value) for value in facts.renumber_backref_subreferences],
        "renumber_base_span_end": facts.renumber_base_span_end,
        "last_separator_is_conjunction": facts.last_separator_is_conjunction,
        "sentinel_continuation_span": ([continuation[0], continuation[1]] if continuation is not None else None),
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionResidualUnit:
    """One aggregated parser/API residual event species (R1, R2)."""

    source_hash: str
    kind: SourceExpressionResidualKind
    action: SourceVerb | None
    span: tuple[int, int] | None
    detail: str
    detail_truncated: bool
    detail_digest: str
    multiplicity: int
    first_source_order: int
    root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.kind) is not SourceExpressionResidualKind:
            raise TypeError(
                f"residual kind must be exactly SourceExpressionResidualKind, got {type(self.kind).__name__}"
            )
        _require_optional_action(self.action, "residual action")
        if self.action is not None and self.kind not in _RESIDUAL_KINDS_WITH_ACTION:
            raise SourceExpressionDenominatorError(f"residual kind {self.kind.value!r} cannot carry an action")
        if self.span is not None:
            _require_span(self.span, "residual span")
            if self.kind not in _RESIDUAL_KINDS_WITH_SPAN:
                raise SourceExpressionDenominatorError(f"residual kind {self.kind.value!r} cannot carry a span")
        if type(self.detail) is not str:
            raise TypeError(f"residual detail must be exactly str, got {type(self.detail).__name__}")
        if not self.detail:
            raise SourceExpressionDenominatorError("residual detail must be non-empty")
        if len(self.detail) > MAX_RESIDUAL_DETAIL_CHARS:
            raise SourceExpressionDenominatorError("residual detail exceeds the bounded length")
        if type(self.detail_truncated) is not bool:
            raise TypeError("residual detail_truncated must be exactly bool")
        _require_digest(self.detail_digest, "residual detail digest")
        if self.detail_truncated:
            if len(self.detail) != MAX_RESIDUAL_DETAIL_CHARS:
                raise SourceExpressionDenominatorError("truncated residual detail must retain the full bounded prefix")
        elif self.detail_digest != residual_detail_digest(self.detail):
            raise SourceExpressionDenominatorError("untruncated residual detail does not match its commitment")
        _require_non_negative_int(self.first_source_order, "residual first source order")
        _require_non_negative_int(self.multiplicity, "residual multiplicity")
        if self.kind in PARSE_LEVEL_RESIDUAL_KINDS and self.multiplicity != 1:
            raise SourceExpressionDenominatorError(f"parse-level residual kind {self.kind.value!r} occurs at most once")
        object.__setattr__(
            self,
            "root",
            residual_unit_identity(
                source_hash=self.source_hash,
                kind=self.kind,
                action=self.action,
                span=self.span,
                detail_digest=self.detail_digest,
                multiplicity=self.multiplicity,
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionDenominatorOverflow:
    """Typed commitment to the members omitted beyond a retained bound (R1)."""

    source_hash: str
    category: SourceExpressionOverflowCategory
    omitted_count: int
    omitted_digest: str
    root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "root",
            overflow_identity(
                source_hash=self.source_hash,
                category=self.category,
                omitted_count=self.omitted_count,
                omitted_digest=self.omitted_digest,
            ),
        )


def _overflow_for(
    overflows: tuple[SourceExpressionDenominatorOverflow, ...],
    category: SourceExpressionOverflowCategory,
) -> SourceExpressionDenominatorOverflow | None:
    selected: SourceExpressionDenominatorOverflow | None = None
    for overflow in overflows:
        if overflow.category is category:
            if selected is not None:
                raise SourceExpressionDenominatorError(f"overflow category {category.value!r} occurs more than once")
            selected = overflow
    return selected


def _omitted_count(
    overflows: tuple[SourceExpressionDenominatorOverflow, ...],
    category: SourceExpressionOverflowCategory,
) -> int:
    overflow = _overflow_for(overflows, category)
    return overflow.omitted_count if overflow is not None else 0


def account_identity(
    *,
    source_hash: str,
    parser_token_count: int,
    parser_lane: SourceExpressionParserLane,
    actions: tuple[SourceVerb, ...],
    expression_roots: tuple[str, ...],
    residual_roots: tuple[str, ...],
    overflow_roots: tuple[str, ...],
    action_count: int,
    expression_count: int,
    residual_count: int,
    unit_count: int,
) -> str:
    """Return the account root; unit roots are committed as sorted multisets."""
    _require_source_hash(source_hash, "account source hash")
    _require_non_negative_int(parser_token_count, "account parser token count")
    if type(parser_lane) is not SourceExpressionParserLane:
        raise TypeError("account parser lane must be exactly SourceExpressionParserLane")
    _require_tuple(actions, "account actions")
    for index, action in enumerate(actions):
        if type(action) is not SourceVerb:
            raise TypeError(f"account actions[{index}] must be exactly SourceVerb")
    for roots_name, roots in (
        ("expression roots", expression_roots),
        ("residual roots", residual_roots),
        ("overflow roots", overflow_roots),
    ):
        _require_tuple(roots, f"account {roots_name}")
        for index, root in enumerate(roots):
            _require_digest(root, f"account {roots_name}[{index}]")
    for count_name, count in (
        ("action count", action_count),
        ("expression count", expression_count),
        ("residual count", residual_count),
        ("unit count", unit_count),
    ):
        _require_non_negative_int(count, f"account {count_name}")
    return leaf_hash(
        SOURCE_EXPRESSION_DENOMINATOR_SCHEMA,
        {
            "schema": SOURCE_EXPRESSION_DENOMINATOR_SCHEMA,
            "source_hash": source_hash,
            "parser_token_count": parser_token_count,
            "parser_lane": parser_lane.value,
            "actions": [action.value for action in actions],
            "expression_roots": sorted(expression_roots),
            "residual_roots": sorted(residual_roots),
            "overflow_roots": sorted(overflow_roots),
            "action_count": action_count,
            "expression_count": expression_count,
            "residual_count": residual_count,
            "unit_count": unit_count,
        },
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionDenominatorAccount:
    """The request-free denominator of one maintained clause parse (R1-R7)."""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    source_hash: str
    parser_token_count: int
    parser_lane: SourceExpressionParserLane
    actions: tuple[SourceVerb, ...]
    expressions: tuple[SourceExpressionUnit, ...]
    residuals: tuple[SourceExpressionResidualUnit, ...]
    overflows: tuple[SourceExpressionDenominatorOverflow, ...]
    action_count: int = field(init=False)
    expression_count: int = field(init=False)
    residual_count: int = field(init=False)
    unit_count: int = field(init=False)
    account_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_source_hash(self.source_hash, "account source hash")
        _require_non_negative_int(self.parser_token_count, "account parser token count")
        if type(self.parser_lane) is not SourceExpressionParserLane:
            raise TypeError("account parser lane must be exactly SourceExpressionParserLane")
        _require_tuple(self.actions, "account actions")
        _require_tuple(self.expressions, "account expressions")
        _require_tuple(self.residuals, "account residuals")
        _require_tuple(self.overflows, "account overflows")
        if len(self.actions) > MAX_RETAINED_ACTIONS:
            raise SourceExpressionDenominatorError("account actions exceed the retained bound")
        if len(self.expressions) > MAX_RETAINED_EXPRESSIONS:
            raise SourceExpressionDenominatorError("account expressions exceed the retained bound")
        if len(self.residuals) > MAX_RETAINED_RESIDUALS:
            raise SourceExpressionDenominatorError("account residuals exceed the retained bound")
        for index, action in enumerate(self.actions):
            if type(action) is not SourceVerb:
                raise TypeError(f"account actions[{index}] must be exactly SourceVerb")
        for index, overflow in enumerate(self.overflows):
            if type(overflow) is not SourceExpressionDenominatorOverflow:
                raise TypeError(f"account overflows[{index}] must be exactly SourceExpressionDenominatorOverflow")
            if overflow.source_hash != self.source_hash:
                raise SourceExpressionDenominatorError(
                    f"account overflows[{index}] source hash differs from the account"
                )
        for category in SourceExpressionOverflowCategory:
            _overflow_for(self.overflows, category)
        orders: set[int] = set()
        for index, expression in enumerate(self.expressions):
            if type(expression) is not SourceExpressionUnit:
                raise TypeError(f"account expressions[{index}] must be exactly SourceExpressionUnit")
            if expression.source_hash != self.source_hash:
                raise SourceExpressionDenominatorError(
                    f"account expressions[{index}] source hash differs from the account"
                )
            if expression.draft.span[1] > self.parser_token_count:
                raise SourceExpressionDenominatorError(
                    f"account expressions[{index}] span exceeds the parser token count"
                )
            if expression.source_order in orders:
                raise SourceExpressionDenominatorError(f"account expressions[{index}] repeats a source order")
            orders.add(expression.source_order)
        residual_roots: set[str] = set()
        kind_multiplicity: dict[SourceExpressionResidualKind, int] = {}
        for index, residual in enumerate(self.residuals):
            if type(residual) is not SourceExpressionResidualUnit:
                raise TypeError(f"account residuals[{index}] must be exactly SourceExpressionResidualUnit")
            if residual.source_hash != self.source_hash:
                raise SourceExpressionDenominatorError(
                    f"account residuals[{index}] source hash differs from the account"
                )
            if residual.span is not None and residual.span[1] > self.parser_token_count:
                raise SourceExpressionDenominatorError(
                    f"account residuals[{index}] span exceeds the parser token count"
                )
            if residual.root in residual_roots:
                raise SourceExpressionDenominatorError(f"account residuals[{index}] repeats a residual identity")
            residual_roots.add(residual.root)
            if residual.first_source_order in orders:
                raise SourceExpressionDenominatorError(f"account residuals[{index}] repeats a source order")
            orders.add(residual.first_source_order)
            kind_multiplicity[residual.kind] = kind_multiplicity.get(residual.kind, 0) + residual.multiplicity
        _validate_lane_relation(
            parser_lane=self.parser_lane,
            actions=self.actions,
            expressions=self.expressions,
            overflows=self.overflows,
            kind_multiplicity=kind_multiplicity,
        )
        action_count = len(self.actions) + _omitted_count(self.overflows, SourceExpressionOverflowCategory.ACTIONS)
        expression_count = len(self.expressions) + _omitted_count(
            self.overflows, SourceExpressionOverflowCategory.EXPRESSIONS
        )
        residual_count = sum(residual.multiplicity for residual in self.residuals) + _omitted_count(
            self.overflows, SourceExpressionOverflowCategory.RESIDUALS
        )
        unit_count = expression_count + residual_count
        object.__setattr__(self, "action_count", action_count)
        object.__setattr__(self, "expression_count", expression_count)
        object.__setattr__(self, "residual_count", residual_count)
        object.__setattr__(self, "unit_count", unit_count)
        object.__setattr__(
            self,
            "account_root",
            account_identity(
                source_hash=self.source_hash,
                parser_token_count=self.parser_token_count,
                parser_lane=self.parser_lane,
                actions=self.actions,
                expression_roots=tuple(expression.root for expression in self.expressions),
                residual_roots=tuple(residual.root for residual in self.residuals),
                overflow_roots=tuple(overflow.root for overflow in self.overflows),
                action_count=action_count,
                expression_count=expression_count,
                residual_count=residual_count,
                unit_count=unit_count,
            ),
        )


def _validate_lane_relation(
    *,
    parser_lane: SourceExpressionParserLane,
    actions: tuple[SourceVerb, ...],
    expressions: tuple[SourceExpressionUnit, ...],
    overflows: tuple[SourceExpressionDenominatorOverflow, ...],
    kind_multiplicity: dict[SourceExpressionResidualKind, int],
) -> None:
    """Enforce R7: the parser lane fixes the parse-level residual population."""
    declined = kind_multiplicity.get(SourceExpressionResidualKind.PARSER_DECLINED, 0)
    not_attempted = kind_multiplicity.get(SourceExpressionResidualKind.GRAMMAR_PARSE_NOT_ATTEMPTED, 0)
    match parser_lane:
        case SourceExpressionParserLane.GRAMMAR_OWNED:
            if declined or not_attempted:
                raise SourceExpressionDenominatorError(
                    "grammar-owned parse cannot carry a decline or not-attempted residual"
                )
        case SourceExpressionParserLane.LEGACY_REFERENCE_FALLBACK:
            if declined != 1 or not_attempted:
                raise SourceExpressionDenominatorError(
                    "legacy-fallback parse must carry exactly one parser-declined residual"
                )
        case SourceExpressionParserLane.OLD_PARSER_FORCED:
            if not_attempted != 1 or declined:
                raise SourceExpressionDenominatorError(
                    "old-parser-forced parse must carry exactly one not-attempted residual"
                )
            if actions or expressions:
                raise SourceExpressionDenominatorError(
                    "old-parser-forced parse cannot carry grammar actions or expressions"
                )
            for kind in GRAMMAR_SIDE_RESIDUAL_KINDS:
                if kind_multiplicity.get(kind, 0):
                    raise SourceExpressionDenominatorError(
                        "old-parser-forced parse cannot carry grammar-side residuals"
                    )
            if _overflow_for(overflows, SourceExpressionOverflowCategory.ACTIONS) is not None or (
                _overflow_for(overflows, SourceExpressionOverflowCategory.EXPRESSIONS) is not None
            ):
                raise SourceExpressionDenominatorError(
                    "old-parser-forced parse cannot carry action or expression overflow"
                )
        case _:
            assert_never(parser_lane)


class _OmittedLedger:
    """Streaming commitment over members omitted beyond one retained bound."""

    def __init__(self, category: SourceExpressionOverflowCategory) -> None:
        self._category = category
        self._omitted_count = 0
        self._digest = hashlib.sha256()
        self._digest.update(
            b"lawvm:"
            + SOURCE_EXPRESSION_DENOMINATOR_OVERFLOW_DOMAIN.encode("utf-8")
            + b":"
            + category.value.encode("utf-8")
            + b"\x00"
        )

    def commit(self, projection: JsonValue) -> None:
        payload = canonical_json_bytes(projection)
        self._omitted_count += 1
        self._digest.update(len(payload).to_bytes(8, "big"))
        self._digest.update(payload)

    def overflow(self, source_hash: str) -> SourceExpressionDenominatorOverflow | None:
        if not self._omitted_count:
            return None
        return SourceExpressionDenominatorOverflow(
            source_hash=source_hash,
            category=self._category,
            omitted_count=self._omitted_count,
            omitted_digest=_DIGEST_PREFIX + self._digest.hexdigest(),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _BoundedResidualDetail:
    """Named bounded residual detail and its full-text commitment."""

    retained: str
    truncated: bool
    digest: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ResidualIdentityKey:
    """Named aggregation identity for one residual event species."""

    kind: SourceExpressionResidualKind
    action: SourceVerb | None
    span: tuple[int, int] | None
    detail_digest: str


@final
@dataclass(slots=True, kw_only=True, match_args=False)
class _ResidualDraft:
    """Phase-local mutable aggregation slot for one residual identity."""

    kind: SourceExpressionResidualKind
    action: SourceVerb | None
    span: tuple[int, int] | None
    detail: str
    detail_truncated: bool
    detail_digest: str
    first_source_order: int
    multiplicity: int


def _bounded_detail(detail: str) -> _BoundedResidualDetail:
    if type(detail) is not str:
        raise TypeError(f"residual detail must be exactly str, got {type(detail).__name__}")
    if not detail:
        raise SourceExpressionDenominatorError("residual detail must be non-empty")
    digest = residual_detail_digest(detail)
    if len(detail) <= MAX_RESIDUAL_DETAIL_CHARS:
        return _BoundedResidualDetail(
            retained=detail,
            truncated=False,
            digest=digest,
        )
    return _BoundedResidualDetail(
        retained=detail[:MAX_RESIDUAL_DETAIL_CHARS],
        truncated=True,
        digest=digest,
    )


class SourceExpressionDenominatorRecorder:
    """Phase-local builder that freezes into one denominator account.

    The recorder is private to one ``parse_clause`` call.  It owns no codec,
    identity, or serving claim; ``finish`` is its single freeze boundary.
    """

    def __init__(self, *, source_hash: str, parser_token_count: int) -> None:
        _require_source_hash(source_hash, "recorder source hash")
        _require_non_negative_int(parser_token_count, "recorder parser token count")
        self._source_hash = source_hash
        self._parser_token_count = parser_token_count
        self._actions: list[SourceVerb] = []
        self._action_overflow = _OmittedLedger(SourceExpressionOverflowCategory.ACTIONS)
        self._expressions: list[SourceExpressionUnit] = []
        self._expression_overflow = _OmittedLedger(SourceExpressionOverflowCategory.EXPRESSIONS)
        self._residuals: dict[_ResidualIdentityKey, _ResidualDraft] = {}
        self._ordinary_residual_count = 0
        self._residual_overflow = _OmittedLedger(SourceExpressionOverflowCategory.RESIDUALS)
        self._next_source_order = 0
        self._closed = False

    def _ensure_open(self) -> None:
        if self._closed:
            raise SourceExpressionDenominatorError("source-expression denominator recorder is closed")

    def _take_source_order(self) -> int:
        order = self._next_source_order
        self._next_source_order += 1
        return order

    def record_verb_group(self, action: SourceVerb) -> None:
        """Record one grammar verb group in source order."""
        self._ensure_open()
        if type(action) is not SourceVerb:
            raise TypeError(f"verb group action must be exactly SourceVerb, got {type(action).__name__}")
        if len(self._actions) < MAX_RETAINED_ACTIONS:
            self._actions.append(action)
            return
        self._action_overflow.commit({"action": action.value})

    def record_expression(
        self,
        draft: SourceExpressionSectionDraft,
        *,
        action: SourceVerb,
        sentinel_continuation_span: tuple[int, int] | None = None,
    ) -> None:
        """Record one ``ParsedSection`` detached under its governing verb."""
        self._ensure_open()
        if type(draft) is not SourceExpressionSectionDraft:
            raise TypeError(
                f"expression draft must be exactly SourceExpressionSectionDraft, got {type(draft).__name__}"
            )
        if type(action) is not SourceVerb:
            raise TypeError(f"expression action must be exactly SourceVerb, got {type(action).__name__}")
        if draft.span[1] > self._parser_token_count:
            raise SourceExpressionDenominatorError("expression span exceeds the recorder's parser token count")
        order = self._take_source_order()
        if len(self._expressions) < MAX_RETAINED_EXPRESSIONS:
            self._expressions.append(
                SourceExpressionUnit(
                    source_hash=self._source_hash,
                    action=action,
                    draft=draft,
                    source_order=order,
                    sentinel_continuation_span=sentinel_continuation_span,
                )
            )
            return
        self._expression_overflow.commit(
            {
                "action": action.value,
                "expression": expression_draft_projection(
                    draft,
                    sentinel_continuation_span=sentinel_continuation_span,
                ),
                "source_order": order,
            }
        )

    def record_omitted_expression(
        self,
        facts: SourceExpressionOmittedExpressionFacts,
        *,
        action: SourceVerb,
    ) -> None:
        """Count and commit one expression withheld during typed detachment."""
        self._ensure_open()
        if type(facts) is not SourceExpressionOmittedExpressionFacts:
            raise TypeError("omitted expression facts must be exactly SourceExpressionOmittedExpressionFacts")
        if type(action) is not SourceVerb:
            raise TypeError(f"omitted expression action must be exactly SourceVerb, got {type(action).__name__}")
        if facts.span[1] > self._parser_token_count:
            raise SourceExpressionDenominatorError("omitted expression span exceeds the recorder's parser token count")
        order = self._take_source_order()
        self._expression_overflow.commit(
            {
                "action": action.value,
                "expression": _omitted_expression_projection(facts),
                "source_order": order,
            }
        )

    def record_residual(
        self,
        kind: SourceExpressionResidualKind,
        detail: str,
        *,
        action: SourceVerb | None = None,
        span: tuple[int, int] | None = None,
    ) -> None:
        """Record one parser/API residual event; identical events aggregate."""
        self._ensure_open()
        self._record_residual(kind, detail, action=action, span=span)

    def _record_residual(
        self,
        kind: SourceExpressionResidualKind,
        detail: str,
        *,
        action: SourceVerb | None,
        span: tuple[int, int] | None,
    ) -> None:
        if type(kind) is not SourceExpressionResidualKind:
            raise TypeError(f"residual kind must be exactly SourceExpressionResidualKind, got {type(kind).__name__}")
        _require_optional_action(action, "residual action")
        if span is not None:
            _require_span(span, "residual span")
            if span[1] > self._parser_token_count:
                raise SourceExpressionDenominatorError("residual span exceeds the recorder's parser token count")
        bounded = _bounded_detail(detail)
        order = self._take_source_order()
        key = _ResidualIdentityKey(
            kind=kind,
            action=action,
            span=span,
            detail_digest=bounded.digest,
        )
        existing = self._residuals.get(key)
        if existing is not None:
            existing.multiplicity += 1
            return
        if kind in PARSE_LEVEL_RESIDUAL_KINDS or (self._ordinary_residual_count < MAX_RETAINED_ORDINARY_RESIDUALS):
            if kind not in PARSE_LEVEL_RESIDUAL_KINDS:
                self._ordinary_residual_count += 1
            self._residuals[key] = _ResidualDraft(
                kind=kind,
                action=action,
                span=span,
                detail=bounded.retained,
                detail_truncated=bounded.truncated,
                detail_digest=bounded.digest,
                first_source_order=order,
                multiplicity=1,
            )
            return
        self._residual_overflow.commit(
            {
                "kind": kind.value,
                "action": action.value if action is not None else None,
                "span": [span[0], span[1]] if span is not None else None,
                "detail_digest": bounded.digest,
                "source_order": order,
            }
        )

    def finish(
        self,
        *,
        parser_lane: str,
        parse_error: str | None,
        residual_kinds: tuple[str, ...],
    ) -> SourceExpressionDenominatorAccount:
        """Close the parse's API-side facts and freeze the account exactly once."""
        self._ensure_open()
        self._closed = True
        lane = decode_source_expression_parser_lane(parser_lane)
        if parse_error is not None and type(parse_error) is not str:
            raise TypeError(f"parse error must be exactly str or None, got {type(parse_error).__name__}")
        if type(residual_kinds) is not tuple:
            raise TypeError(f"residual kinds must be exactly tuple, got {type(residual_kinds).__name__}")
        for index, residual_kind in enumerate(residual_kinds):
            if type(residual_kind) is not str:
                raise TypeError(f"residual kinds[{index}] must be exactly str")
        # API-side events are recorded through the same ledger so they share the
        # bound, aggregation, and source-order accounting of parser events.
        if lane is SourceExpressionParserLane.OLD_PARSER_FORCED:
            self._record_residual(
                SourceExpressionResidualKind.GRAMMAR_PARSE_NOT_ATTEMPTED,
                "parser_lane=" + parser_lane,
                action=None,
                span=None,
            )
        if parse_error is not None:
            self._record_residual(
                SourceExpressionResidualKind.PARSE_ERROR,
                ("parse_error=" + parse_error) if parse_error else "parse_error=<empty>",
                action=None,
                span=None,
            )
        for residual_kind in residual_kinds:
            self._record_residual(
                SourceExpressionResidualKind.PARSE_RESULT_RESIDUAL,
                ("residual_kind=" + residual_kind) if residual_kind else "residual_kind=<empty>",
                action=None,
                span=None,
            )
        residuals = tuple(
            SourceExpressionResidualUnit(
                source_hash=self._source_hash,
                kind=draft.kind,
                action=draft.action,
                span=draft.span,
                detail=draft.detail,
                detail_truncated=draft.detail_truncated,
                detail_digest=draft.detail_digest,
                multiplicity=draft.multiplicity,
                first_source_order=draft.first_source_order,
            )
            for draft in self._residuals.values()
        )
        overflows = tuple(
            overflow
            for overflow in (
                self._action_overflow.overflow(self._source_hash),
                self._expression_overflow.overflow(self._source_hash),
                self._residual_overflow.overflow(self._source_hash),
            )
            if overflow is not None
        )
        return SourceExpressionDenominatorAccount(
            source_hash=self._source_hash,
            parser_token_count=self._parser_token_count,
            parser_lane=lane,
            actions=tuple(self._actions),
            expressions=tuple(self._expressions),
            residuals=residuals,
            overflows=overflows,
        )


class SourceExpressionParseObserver:
    """The one observation seam the grammar parser and section emitter report to.

    It always records the request-free denominator.  Events that existed on the
    older optional request-shaped seam are forwarded unchanged and in order;
    denominator-only facts use explicit forwarding controls so completing the
    denominator cannot enlarge or reinterpret that request-shaped population.
    """

    def __init__(
        self,
        *,
        denominator: SourceExpressionDenominatorRecorder,
        population: SourceExpressionPopulationRecorder | None,
    ) -> None:
        if type(denominator) is not SourceExpressionDenominatorRecorder:
            raise TypeError(
                "observer denominator must be exactly SourceExpressionDenominatorRecorder, "
                f"got {type(denominator).__name__}"
            )
        if population is not None and type(population) is not SourceExpressionPopulationRecorder:
            raise TypeError(
                "observer population must be exactly SourceExpressionPopulationRecorder or None, "
                f"got {type(population).__name__}"
            )
        self._denominator = denominator
        self._population = population

    def record_verb_group(self, action: SourceVerb) -> None:
        """Record one grammar verb before its target list is emitted."""
        if self._population is not None:
            self._population.record_verb_group(action)
        self._denominator.record_verb_group(action)

    def record_section(
        self,
        draft: SourceExpressionSectionDraft,
        *,
        action: SourceVerb,
        sentinel_continuation_span: tuple[int, int] | None = None,
        forward_to_population: bool = True,
    ) -> None:
        """Record one detached ``ParsedSection`` under its governing verb."""
        if type(forward_to_population) is not bool:
            raise TypeError("section population forwarding must be exactly bool")
        if forward_to_population and self._population is not None:
            self._population.record_section(draft, action=action)
        self._denominator.record_expression(
            draft,
            action=action,
            sentinel_continuation_span=sentinel_continuation_span,
        )

    def record_terminal(
        self,
        code: SourceExpressionTerminalCode,
        detail: str,
        *,
        action: SourceVerb | None = None,
        span: tuple[int, int] | None = None,
    ) -> None:
        """Record one parser-facing terminal event under its residual species."""
        kind = residual_kind_for_terminal_code(code)
        if self._population is not None:
            self._population.record_terminal(code, detail, action=action, span=span)
        self._denominator.record_residual(kind, detail, action=action, span=span)

    def record_no_expression(
        self,
        detail: str,
        *,
        action: SourceVerb | None,
        span: tuple[int, int],
    ) -> None:
        """Own one empty verb group without changing request-shaped evidence."""
        kind = residual_kind_for_terminal_code(SourceExpressionTerminalCode.NO_EXPRESSION)
        self._denominator.record_residual(
            kind,
            detail,
            action=action,
            span=span,
        )

    def record_non_section_target(
        self,
        detail: str,
        *,
        request_action: SourceVerb | None,
        denominator_action: SourceVerb | None,
        span: tuple[int, int],
    ) -> None:
        """Bind known denominator context while preserving the old request row."""
        code = SourceExpressionTerminalCode.UNSUPPORTED_TARGET_SHAPE
        if self._population is not None:
            self._population.record_terminal(
                code,
                detail,
                action=request_action,
            )
        self._denominator.record_residual(
            residual_kind_for_terminal_code(code),
            detail,
            action=denominator_action,
            span=span,
        )

    def record_expression_detachment_overflow(
        self,
        detail: str,
        *,
        facts: SourceExpressionOmittedExpressionFacts,
        action: SourceVerb,
        span: tuple[int, int],
        forward_to_population: bool = True,
    ) -> None:
        """Count an omitted expression and retain its complete typed commitment."""
        if type(forward_to_population) is not bool:
            raise TypeError("overflow population forwarding must be exactly bool")
        if forward_to_population and self._population is not None:
            self._population.record_cardinality_overflow(detail)
        self._denominator.record_omitted_expression(facts, action=action)
        self._denominator.record_residual(
            SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
            detail,
            action=action,
            span=span,
        )

    def record_cardinality_overflow(
        self,
        detail: str,
        *,
        action: SourceVerb | None = None,
        span: tuple[int, int] | None = None,
    ) -> None:
        """Record a ``ParsedSection`` that exceeded the detachment bounds."""
        if self._population is not None:
            self._population.record_cardinality_overflow(detail)
        self._denominator.record_residual(
            SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
            detail,
            action=action,
            span=span,
        )

    def record_parser_decline(self, detail: str) -> None:
        """Record the grammar facade's decline before the legacy fallback."""
        if self._population is not None:
            self._population.record_parser_decline(detail)
        self._denominator.record_residual(SourceExpressionResidualKind.PARSER_DECLINED, detail)

    def record_non_profile_continuation(
        self,
        detail: str,
        *,
        action: SourceVerb | None = None,
        span: tuple[int, int] | None = None,
        forward_to_population: bool = True,
    ) -> None:
        """Record consumed source, optionally outside the old request stream."""
        if type(forward_to_population) is not bool:
            raise TypeError("continuation population forwarding must be exactly bool")
        if forward_to_population and self._population is not None:
            self._population.record_non_profile_continuation(detail, action=action, span=span)
        self._denominator.record_residual(
            SourceExpressionResidualKind.CONTINUATION_CONSUMED,
            detail,
            action=action,
            span=span,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class SourceExpressionObservationContext:
    """Transient context required by every canonical section-emission choke.

    ``action`` is the governing parser fact, independently of any narrower
    operational verb a retry supplies to a recognizer.  The forwarding flag
    preserves the pre-existing optional request population on nested section
    routes that the denominator newly accounts for.  This carrier is
    non-authorizing and never survives the parse phase.
    """

    observer: SourceExpressionParseObserver | None
    action: SourceVerb | None
    forward_sections_to_population: bool

    def __post_init__(self) -> None:
        if self.observer is not None and type(self.observer) is not SourceExpressionParseObserver:
            raise TypeError(
                "observation context observer must be exactly "
                "SourceExpressionParseObserver or None"
            )
        _require_optional_action(self.action, "observation context action")
        if type(self.forward_sections_to_population) is not bool:
            raise TypeError(
                "observation context section forwarding must be exactly bool"
            )

    def denominator_only_sections(self) -> "SourceExpressionObservationContext":
        """Retain governing facts without adding old request-shaped events."""
        return SourceExpressionObservationContext(
            observer=self.observer,
            action=self.action,
            forward_sections_to_population=False,
        )
