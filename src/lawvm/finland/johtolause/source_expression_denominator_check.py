"""Independent checker for the request-free source-expression denominator.

The checker consumes one frozen ``SourceExpressionDenominatorAccount`` and
rebuilds every commitment from the detached typed facts it carries: unit
roots from unit primitives, overflow roots from overflow primitives, counts
from the retained population plus overflow, and the account root from the
stored fields.  It never calls the parser, the section emitter, or the
recorder, and it does not import the emitter's private projection helpers;
its schema constants and projections are deliberate second implementations
so a drift in either side is reported as a disagreement.

Guard table (each guard has an isolating forgery test in
``tests/test_fi_source_expression_denominator_check.py``):

G1  authority constants are exactly ``False``;
G2  the source hash is a well-formed sha256 hex digest and, when the parser
    input text is supplied, binds to it;
G3  the parser token count is a non-negative int;
G4  actions are exact ``SourceVerb`` members within the retained bound;
G5  expression units: bound, source hash, exact non-negative source order,
    draft validity, continuation span, span range, root;
G6  residual units: bound, source hash, kind/action/span allowance, detail
    commitment, multiplicity, span range, identity distinctness, root;
G7  overflows: source hash, category distinctness, omitted count, digest, root;
G8  source orders are distinct across expression and residual units;
G9  the parser lane fixes the parse-level residual population;
G10 every derived count equals the count rebuilt from the population;
G11 the stored account root commits the stored fields.

The result is a typed ``SourceExpressionDenominatorAgreement`` or
``SourceExpressionDenominatorDisagreement`` — never a boolean.  Agreement is
structural evidence only; it authorizes nothing and decides no eligibility.
"""

import hashlib
from dataclasses import dataclass
from enum import Enum
from typing import assert_never, final

from lawvm.core.semantic_types import FacetKind
from lawvm.finland.johtolause.dotted_coordinate import DottedProvisionCoordinate
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorOverflow,
    SourceExpressionOverflowCategory,
    SourceExpressionParserLane,
    SourceExpressionResidualKind,
    SourceExpressionResidualUnit,
    SourceExpressionUnit,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionNumericInterval,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSectionDraft,
    SourceExpressionSubReference,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

# Second implementation of the denominator schema constants (see module doc).
CHECK_SCHEMA = "lawvm.fi.source_expression_denominator.v1"
CHECK_EXPRESSION_DOMAIN = "lawvm.fi.source_expression_denominator_expression.v1"
CHECK_RESIDUAL_DOMAIN = "lawvm.fi.source_expression_denominator_residual.v1"
CHECK_OVERFLOW_DOMAIN = "lawvm.fi.source_expression_denominator_overflow.v1"
CHECK_DETAIL_DOMAIN = "lawvm.fi.source_expression_denominator_detail.v1"
CHECK_MAX_RETAINED_EXPRESSIONS = 64
CHECK_MAX_RETAINED_ORDINARY_RESIDUALS = 64
CHECK_MAX_RETAINED_ACTIONS = 64
CHECK_MAX_RESIDUAL_DETAIL_CHARS = 400
CHECK_MAX_EXPRESSION_MEMBER_COUNT = 256
CHECK_MAX_EXPRESSION_LABEL_CHARS = 200
_PARSE_LEVEL_KINDS = frozenset(
    {
        SourceExpressionResidualKind.PARSER_DECLINED,
        SourceExpressionResidualKind.GRAMMAR_PARSE_NOT_ATTEMPTED,
        SourceExpressionResidualKind.PARSE_ERROR,
    }
)
_GRAMMAR_SIDE_KINDS = frozenset(
    {
        SourceExpressionResidualKind.PARSER_DECLINED,
        SourceExpressionResidualKind.NO_EXPRESSION,
        SourceExpressionResidualKind.NO_TYPED_ACTION,
        SourceExpressionResidualKind.NON_SECTION_TARGET,
        SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
    }
)
_KINDS_WITH_ACTION = frozenset(
    {
        SourceExpressionResidualKind.NO_EXPRESSION,
        SourceExpressionResidualKind.NON_SECTION_TARGET,
        SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
    }
)
_KINDS_WITH_SPAN = frozenset(
    {
        SourceExpressionResidualKind.NO_EXPRESSION,
        SourceExpressionResidualKind.NO_TYPED_ACTION,
        SourceExpressionResidualKind.NON_SECTION_TARGET,
        SourceExpressionResidualKind.CONTINUATION_CONSUMED,
        SourceExpressionResidualKind.EXPRESSION_DETACH_OVERFLOW,
    }
)
_CHECK_MAX_RETAINED_RESIDUALS = CHECK_MAX_RETAINED_ORDINARY_RESIDUALS + len(_PARSE_LEVEL_KINDS)
_HEX_DIGITS = frozenset("0123456789abcdef")
_DIGEST_PREFIX = "sha256:"


class SourceExpressionDenominatorCheckCode(Enum):
    """Closed disagreement vocabulary, one code per guarded relation."""

    ACCOUNT_TYPE = "account_type"
    AUTHORITY_CONSTANT_ALTERED = "authority_constant_altered"
    SOURCE_HASH_MALFORMED = "source_hash_malformed"
    SOURCE_HASH_UNBOUND_TO_PARSER_INPUT = "source_hash_unbound_to_parser_input"
    PARSER_TOKEN_COUNT_INVALID = "parser_token_count_invalid"
    PARSER_LANE_TYPE = "parser_lane_type"
    POPULATION_TYPE = "population_type"
    ACTION_TYPE = "action_type"
    ACTION_BOUND_EXCEEDED = "action_bound_exceeded"
    EXPRESSION_TYPE = "expression_type"
    EXPRESSION_BOUND_EXCEEDED = "expression_bound_exceeded"
    EXPRESSION_SOURCE_HASH_MISMATCH = "expression_source_hash_mismatch"
    EXPRESSION_SOURCE_ORDER_INVALID = "expression_source_order_invalid"
    EXPRESSION_DRAFT_INVALID = "expression_draft_invalid"
    EXPRESSION_SPAN_OUT_OF_RANGE = "expression_span_out_of_range"
    EXPRESSION_ROOT_MISMATCH = "expression_root_mismatch"
    RESIDUAL_TYPE = "residual_type"
    RESIDUAL_BOUND_EXCEEDED = "residual_bound_exceeded"
    RESIDUAL_SOURCE_HASH_MISMATCH = "residual_source_hash_mismatch"
    RESIDUAL_SHAPE_INVALID = "residual_shape_invalid"
    RESIDUAL_DETAIL_COMMITMENT_MISMATCH = "residual_detail_commitment_mismatch"
    RESIDUAL_MULTIPLICITY_INVALID = "residual_multiplicity_invalid"
    RESIDUAL_SPAN_OUT_OF_RANGE = "residual_span_out_of_range"
    RESIDUAL_IDENTITY_DUPLICATED = "residual_identity_duplicated"
    RESIDUAL_ROOT_MISMATCH = "residual_root_mismatch"
    OVERFLOW_TYPE = "overflow_type"
    OVERFLOW_SOURCE_HASH_MISMATCH = "overflow_source_hash_mismatch"
    OVERFLOW_CATEGORY_DUPLICATED = "overflow_category_duplicated"
    OVERFLOW_INVALID = "overflow_invalid"
    OVERFLOW_ROOT_MISMATCH = "overflow_root_mismatch"
    SOURCE_ORDER_DUPLICATED = "source_order_duplicated"
    PARSER_LANE_RELATION_VIOLATED = "parser_lane_relation_violated"
    ACTION_COUNT_MISMATCH = "action_count_mismatch"
    EXPRESSION_COUNT_MISMATCH = "expression_count_mismatch"
    RESIDUAL_COUNT_MISMATCH = "residual_count_mismatch"
    UNIT_COUNT_MISMATCH = "unit_count_mismatch"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"


class SourceExpressionSourceHashBinding(Enum):
    """Whether the checked source hash was bound to a supplied parser input."""

    BOUND_TO_PARSER_INPUT = "bound_to_parser_input"
    UNBOUND = "unbound"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionDenominatorCheckFinding:
    """One guarded relation that the account failed."""

    code: SourceExpressionDenominatorCheckCode
    subject: str
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not SourceExpressionDenominatorCheckCode:
            raise TypeError("finding code must be exactly SourceExpressionDenominatorCheckCode")
        if type(self.subject) is not str or not self.subject:
            raise ValueError("finding subject must be non-empty text")
        if type(self.detail) is not str or not self.detail:
            raise ValueError("finding detail must be non-empty text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionDenominatorAgreement:
    """Every guarded relation held; structural evidence only."""

    account_root: str
    expression_count: int
    residual_count: int
    unit_count: int
    source_hash_binding: SourceExpressionSourceHashBinding
    guard_count: int

    def __post_init__(self) -> None:
        if type(self.source_hash_binding) is not SourceExpressionSourceHashBinding:
            raise TypeError("agreement binding must be exactly SourceExpressionSourceHashBinding")
        if type(self.guard_count) is not int or self.guard_count <= 0:
            raise ValueError("agreement guard count must be a positive int")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SourceExpressionDenominatorDisagreement:
    """At least one guarded relation failed; findings are exhaustive per stage."""

    findings: tuple[SourceExpressionDenominatorCheckFinding, ...]

    def __post_init__(self) -> None:
        if type(self.findings) is not tuple or not self.findings:
            raise ValueError("disagreement requires at least one finding")
        for index, finding in enumerate(self.findings):
            if type(finding) is not SourceExpressionDenominatorCheckFinding:
                raise TypeError(f"findings[{index}] must be exactly SourceExpressionDenominatorCheckFinding")


class _ShapeRejection(Exception):
    """A detached fact has a shape the checker cannot admit (typed finding)."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _finding(
    code: SourceExpressionDenominatorCheckCode,
    subject: str,
    detail: str,
) -> SourceExpressionDenominatorCheckFinding:
    return SourceExpressionDenominatorCheckFinding(code=code, subject=subject, detail=detail)


def _is_source_hash(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(char in _HEX_DIGITS for char in value)


def _is_digest(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == len(_DIGEST_PREFIX) + 64
        and value.startswith(_DIGEST_PREFIX)
        and all(char in _HEX_DIGITS for char in value[len(_DIGEST_PREFIX) :])
    )


def _is_span(value: object) -> bool:
    return (
        type(value) is tuple
        and len(value) == 2
        and type(value[0]) is int
        and type(value[1]) is int
        and value[0] >= 0
        and value[1] > value[0]
    )


def check_detail_digest(detail: str) -> str:
    """Second implementation of the streaming residual-detail commitment."""
    digest = hashlib.sha256()
    digest.update(b"lawvm:" + CHECK_DETAIL_DOMAIN.encode("utf-8") + b"\x00")
    byte_length = sum(len(detail[start : start + 4096].encode("utf-8")) for start in range(0, len(detail), 4096))
    digest.update(byte_length.to_bytes(8, "big"))
    for start in range(0, len(detail), 4096):
        digest.update(detail[start : start + 4096].encode("utf-8"))
    return _DIGEST_PREFIX + digest.hexdigest()


def _non_negative_int(value: object, name: str) -> int:
    if type(value) is not int:
        raise _ShapeRejection(f"{name} must be exactly int")
    if value < 0:
        raise _ShapeRejection(f"{name} must be non-negative")
    return value


def _text(value: object, name: str) -> str:
    if type(value) is not str:
        raise _ShapeRejection(f"{name} must be exactly str")
    return value


def _bounded_text(value: object, name: str) -> str:
    text = _text(value, name)
    if len(text) > CHECK_MAX_EXPRESSION_LABEL_CHARS:
        raise _ShapeRejection(f"{name} exceeds {CHECK_MAX_EXPRESSION_LABEL_CHARS} characters")
    return text


def _scope(value: object, name: str) -> dict[str, JsonValue]:
    if type(value) is not SourceExpressionScope:
        raise _ShapeRejection(f"{name} must be exactly SourceExpressionScope")
    if type(value.kind) is not SourceExpressionScopeKind:
        raise _ShapeRejection(f"{name}.kind must be exactly SourceExpressionScopeKind")
    if value.value is not None:
        scope_value = _bounded_text(value.value, f"{name}.value")
        if not scope_value:
            raise _ShapeRejection(f"{name}.value must be non-empty str or None")
        if value.kind is SourceExpressionScopeKind.UNSPECIFIED:
            raise _ShapeRejection(f"{name} is unspecified but carries a value")
    elif value.kind is not SourceExpressionScopeKind.UNSPECIFIED:
        raise _ShapeRejection(f"{name} is specified but carries no value")
    return {"kind": value.kind.value, "value": value.value}


def _number(value: object, name: str) -> dict[str, JsonValue]:
    if type(value) is not SourceExpressionNumber:
        raise _ShapeRejection(f"{name} must be exactly SourceExpressionNumber")
    number = _bounded_text(value.number, f"{name}.number")
    suffix = _bounded_text(value.suffix, f"{name}.suffix")
    if not number:
        raise _ShapeRejection(f"{name}.number must be non-empty")
    return {"number": number, "suffix": suffix}


def _interval(value: object, name: str) -> dict[str, JsonValue]:
    if type(value) is not SourceExpressionNumericInterval:
        raise _ShapeRejection(f"{name} must be exactly SourceExpressionNumericInterval")
    start = _non_negative_int(value.start_number, f"{name}.start_number")
    end = _non_negative_int(value.end_number, f"{name}.end_number")
    if start >= end:
        raise _ShapeRejection(f"{name} must be strictly increasing")
    if end - start + 1 > CHECK_MAX_EXPRESSION_MEMBER_COUNT:
        raise _ShapeRejection(f"{name} inclusive expansion exceeds {CHECK_MAX_EXPRESSION_MEMBER_COUNT} members")
    member_start = _non_negative_int(
        value.expanded_member_start_index,
        f"{name}.expanded_member_start_index",
    )
    chapter_label = value.chapter_label
    if chapter_label is not None:
        chapter_label = _bounded_text(chapter_label, f"{name}.chapter_label")
        if not chapter_label:
            raise _ShapeRejection(f"{name}.chapter_label must be non-empty str or None")
    return {
        "start_number": start,
        "end_number": end,
        "chapter_label": chapter_label,
        "expanded_member_start_index": member_start,
    }


def _subreference(value: object, name: str) -> dict[str, JsonValue]:
    if type(value) is not SourceExpressionSubReference:
        raise _ShapeRejection(f"{name} must be exactly SourceExpressionSubReference")
    momentti = _non_negative_int(value.momentti, f"{name}.momentti")
    momentti_suffix = _bounded_text(
        value.momentti_suffix,
        f"{name}.momentti_suffix",
    )
    item = _bounded_text(value.item, f"{name}.item")
    subitem = _bounded_text(value.subitem, f"{name}.subitem")
    special = _bounded_text(value.special, f"{name}.special")
    facet = value.facet
    if facet is not None and type(facet) is not FacetKind:
        raise _ShapeRejection(f"{name}.facet must be exactly FacetKind or None")
    dotted: list[int] | None = None
    if value.dotted_coordinate is not None:
        if type(value.dotted_coordinate) is not DottedProvisionCoordinate:
            raise _ShapeRejection(f"{name}.dotted_coordinate must be exactly DottedProvisionCoordinate")
        parts = value.dotted_coordinate.parts
        if type(parts) is not tuple:
            raise _ShapeRejection(f"{name}.dotted_coordinate.parts must be exactly tuple")
        if len(parts) < 2:
            raise _ShapeRejection(f"{name}.dotted_coordinate.parts needs at least two components")
        if len(parts) > CHECK_MAX_EXPRESSION_MEMBER_COUNT:
            raise _ShapeRejection(
                f"{name}.dotted_coordinate.parts exceeds {CHECK_MAX_EXPRESSION_MEMBER_COUNT} components"
            )
        dotted = []
        for index, part in enumerate(parts):
            admitted_part = _non_negative_int(
                part,
                f"{name}.dotted_coordinate.parts[{index}]",
            )
            if admitted_part == 0:
                raise _ShapeRejection(f"{name}.dotted_coordinate.parts must be positive")
            dotted.append(admitted_part)
    return {
        "momentti": momentti,
        "momentti_suffix": momentti_suffix,
        "item": item,
        "subitem": subitem,
        "facet": facet.value if facet is not None else None,
        "special": special,
        "dotted_coordinate": dotted,
    }


def _tuple(value: object, name: str) -> tuple[object, ...]:
    if type(value) is not tuple:
        raise _ShapeRejection(f"{name} must be exactly tuple")
    return value


def _bounded_member_tuple(value: object, name: str) -> tuple[object, ...]:
    members = _tuple(value, name)
    if len(members) > CHECK_MAX_EXPRESSION_MEMBER_COUNT:
        raise _ShapeRejection(f"{name} exceeds {CHECK_MAX_EXPRESSION_MEMBER_COUNT} members")
    return members


def check_draft_projection(
    draft: SourceExpressionSectionDraft,
    *,
    sentinel_continuation_span: tuple[int, int] | None = None,
) -> dict[str, JsonValue]:
    """Second implementation of the expression draft projection with validity."""
    if type(draft) is not SourceExpressionSectionDraft:
        raise _ShapeRejection("draft must be exactly SourceExpressionSectionDraft")
    if type(draft.form) is not SourceExpressionForm:
        raise _ShapeRejection("draft.form must be exactly SourceExpressionForm")
    if not _is_span(draft.span):
        raise _ShapeRejection("draft.span must be a non-empty non-negative interval")
    witness_rule_id = _bounded_text(
        draft.witness_rule_id,
        "draft.witness_rule_id",
    )
    if not witness_rule_id:
        raise _ShapeRejection("draft.witness_rule_id must be non-empty")
    numbers = [
        _number(number, f"draft.numbers[{index}]")
        for index, number in enumerate(_bounded_member_tuple(draft.numbers, "draft.numbers"))
    ]
    raw_intervals = _bounded_member_tuple(
        draft.numeric_intervals,
        "draft.numeric_intervals",
    )
    intervals = [
        _interval(interval, f"draft.numeric_intervals[{index}]") for index, interval in enumerate(raw_intervals)
    ]
    labels = [number.number + number.suffix for number in draft.numbers]
    cursor = 0
    for index, interval in enumerate(raw_intervals):
        if type(interval) is not SourceExpressionNumericInterval:
            raise _ShapeRejection(f"draft.numeric_intervals[{index}] is not an interval")
        expected = [str(number) for number in range(interval.start_number, interval.end_number + 1)]
        member_start = interval.expanded_member_start_index
        member_end = member_start + len(expected)
        if member_start < cursor:
            raise _ShapeRejection(f"draft.numeric_intervals[{index}] overlaps or reorders a prior interval")
        if member_end > len(labels):
            raise _ShapeRejection(f"draft.numeric_intervals[{index}] expanded slice is out of bounds")
        if labels[member_start:member_end] != expected:
            raise _ShapeRejection(f"draft.numeric_intervals[{index}] does not match its expanded slice")
        cursor = member_end
    subreferences = [
        _subreference(reference, f"draft.subreferences[{index}]")
        for index, reference in enumerate(
            _bounded_member_tuple(
                draft.subreferences,
                "draft.subreferences",
            )
        )
    ]
    renumber_targets = [
        _number(number, f"draft.renumber_targets[{index}]")
        for index, number in enumerate(
            _bounded_member_tuple(
                draft.renumber_targets,
                "draft.renumber_targets",
            )
        )
    ]
    backrefs = [
        _subreference(reference, f"draft.renumber_backref_subreferences[{index}]")
        for index, reference in enumerate(
            _bounded_member_tuple(
                draft.renumber_backref_subreferences,
                "draft.renumber_backref_subreferences",
            )
        )
    ]
    base_span_end = draft.renumber_base_span_end
    if base_span_end is not None:
        base_span_end = _non_negative_int(base_span_end, "draft.renumber_base_span_end")
        if not draft.span[0] < base_span_end <= draft.span[1]:
            raise _ShapeRejection("draft.renumber_base_span_end is outside the span")
        if backrefs:
            if base_span_end >= draft.span[1]:
                raise _ShapeRejection("draft renumber base span does not precede its backreference")
        elif base_span_end != draft.span[1]:
            raise _ShapeRejection("draft renumber base span is incomplete without a backreference")
    elif backrefs:
        raise _ShapeRejection("draft renumber backreference has no base span boundary")
    has_renumber_fields = bool(renumber_targets or backrefs or base_span_end is not None)
    if has_renumber_fields and draft.form is not SourceExpressionForm.RENUMBER:
        raise _ShapeRejection("draft carries renumber fields outside the renumber form")
    if draft.form is SourceExpressionForm.RENUMBER:
        if not renumber_targets:
            raise _ShapeRejection("draft renumber form has no destination targets")
        if len(renumber_targets) != len(numbers):
            raise _ShapeRejection("draft renumber source/destination cardinality differs")
    if type(draft.last_separator_is_conjunction) is not bool:
        raise _ShapeRejection("draft.last_separator_is_conjunction must be exactly bool")
    continuation: list[int] | None = None
    if sentinel_continuation_span is not None:
        if not _is_span(sentinel_continuation_span):
            raise _ShapeRejection("sentinel_continuation_span must be a non-empty non-negative interval")
        if sentinel_continuation_span[0] < draft.span[0] or sentinel_continuation_span[1] > draft.span[1]:
            raise _ShapeRejection("sentinel_continuation_span is outside draft.span")
        continuation = [
            sentinel_continuation_span[0],
            sentinel_continuation_span[1],
        ]
    return {
        "form": draft.form.value,
        "span": [draft.span[0], draft.span[1]],
        "witness_rule_id": witness_rule_id,
        "numbers": numbers,
        "numeric_intervals": intervals,
        "chapter_scope": _scope(draft.chapter_scope, "draft.chapter_scope"),
        "part_scope": _scope(draft.part_scope, "draft.part_scope"),
        "subreferences": subreferences,
        "renumber_targets": renumber_targets,
        "renumber_backref_subreferences": backrefs,
        "renumber_base_span_end": base_span_end,
        "last_separator_is_conjunction": draft.last_separator_is_conjunction,
        "sentinel_continuation_span": continuation,
    }


def check_expression_root(
    *,
    source_hash: str,
    action: SourceVerb,
    draft: SourceExpressionSectionDraft,
    sentinel_continuation_span: tuple[int, int] | None = None,
) -> str:
    """Second implementation of the expression root recipe."""
    return leaf_hash(
        CHECK_EXPRESSION_DOMAIN,
        {
            "schema": CHECK_SCHEMA,
            "source_hash": source_hash,
            "action": action.value,
            "expression": check_draft_projection(
                draft,
                sentinel_continuation_span=sentinel_continuation_span,
            ),
        },
    )


def check_residual_root(
    *,
    source_hash: str,
    kind: SourceExpressionResidualKind,
    action: SourceVerb | None,
    span: tuple[int, int] | None,
    detail_digest: str,
    multiplicity: int,
) -> str:
    """Second implementation of the residual root recipe."""
    return leaf_hash(
        CHECK_RESIDUAL_DOMAIN,
        {
            "schema": CHECK_SCHEMA,
            "source_hash": source_hash,
            "kind": kind.value,
            "action": action.value if action is not None else None,
            "span": [span[0], span[1]] if span is not None else None,
            "detail_digest": detail_digest,
            "multiplicity": multiplicity,
        },
    )


def check_overflow_root(
    *,
    source_hash: str,
    category: SourceExpressionOverflowCategory,
    omitted_count: int,
    omitted_digest: str,
) -> str:
    """Second implementation of the overflow root recipe."""
    return leaf_hash(
        CHECK_OVERFLOW_DOMAIN,
        {
            "schema": CHECK_SCHEMA,
            "source_hash": source_hash,
            "category": category.value,
            "omitted_count": omitted_count,
            "omitted_digest": omitted_digest,
        },
    )


def check_account_root(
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
    """Second implementation of the account root recipe (sorted multisets)."""
    return leaf_hash(
        CHECK_SCHEMA,
        {
            "schema": CHECK_SCHEMA,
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
class _AdmittedAccount:
    """The account after stage-one exact-type admission of every member."""

    account: SourceExpressionDenominatorAccount
    actions: tuple[SourceVerb, ...]
    expressions: tuple[SourceExpressionUnit, ...]
    residuals: tuple[SourceExpressionResidualUnit, ...]
    overflows: tuple[SourceExpressionDenominatorOverflow, ...]


def _admit(
    account: SourceExpressionDenominatorAccount,
) -> tuple[_AdmittedAccount | None, tuple[SourceExpressionDenominatorCheckFinding, ...]]:
    """Stage one: exact nominal admission of the account and every member."""
    findings: list[SourceExpressionDenominatorCheckFinding] = []
    code = SourceExpressionDenominatorCheckCode
    if type(account.parser_lane) is not SourceExpressionParserLane:
        findings.append(_finding(code.PARSER_LANE_TYPE, "account.parser_lane", "not a SourceExpressionParserLane"))
    populations: list[tuple[str, object]] = [
        ("account.actions", account.actions),
        ("account.expressions", account.expressions),
        ("account.residuals", account.residuals),
        ("account.overflows", account.overflows),
    ]
    for name, population in populations:
        if type(population) is not tuple:
            findings.append(_finding(code.POPULATION_TYPE, name, "not a tuple"))
    if findings:
        return None, tuple(findings)
    actions: list[SourceVerb] = []
    for index, action in enumerate(account.actions):
        if type(action) is not SourceVerb:
            findings.append(_finding(code.ACTION_TYPE, f"account.actions[{index}]", "not a SourceVerb"))
        else:
            actions.append(action)
    expressions: list[SourceExpressionUnit] = []
    for index, expression in enumerate(account.expressions):
        if type(expression) is not SourceExpressionUnit:
            findings.append(
                _finding(code.EXPRESSION_TYPE, f"account.expressions[{index}]", "not a SourceExpressionUnit")
            )
        else:
            expressions.append(expression)
    residuals: list[SourceExpressionResidualUnit] = []
    for index, residual in enumerate(account.residuals):
        if type(residual) is not SourceExpressionResidualUnit:
            findings.append(
                _finding(code.RESIDUAL_TYPE, f"account.residuals[{index}]", "not a SourceExpressionResidualUnit")
            )
        else:
            residuals.append(residual)
    overflows: list[SourceExpressionDenominatorOverflow] = []
    for index, overflow in enumerate(account.overflows):
        if type(overflow) is not SourceExpressionDenominatorOverflow:
            findings.append(
                _finding(code.OVERFLOW_TYPE, f"account.overflows[{index}]", "not a SourceExpressionDenominatorOverflow")
            )
        else:
            overflows.append(overflow)
    if findings:
        return None, tuple(findings)
    return (
        _AdmittedAccount(
            account=account,
            actions=tuple(actions),
            expressions=tuple(expressions),
            residuals=tuple(residuals),
            overflows=tuple(overflows),
        ),
        (),
    )


def _guard_authority(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    code = SourceExpressionDenominatorCheckCode
    findings: list[SourceExpressionDenominatorCheckFinding] = []
    owner = type(admitted.account)
    if owner.authorizes_mutation is not False:
        findings.append(_finding(code.AUTHORITY_CONSTANT_ALTERED, "authorizes_mutation", "must be exactly False"))
    if owner.replay_authorized is not False:
        findings.append(_finding(code.AUTHORITY_CONSTANT_ALTERED, "replay_authorized", "must be exactly False"))
    return tuple(findings)


def _guard_source_hash(
    admitted: _AdmittedAccount,
    parser_input_text: str | None,
) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    code = SourceExpressionDenominatorCheckCode
    source_hash = admitted.account.source_hash
    if not _is_source_hash(source_hash):
        return (_finding(code.SOURCE_HASH_MALFORMED, "account.source_hash", "not a 64-hex sha256 digest"),)
    if parser_input_text is None:
        return ()
    expected = hashlib.sha256(parser_input_text.encode("utf-8")).hexdigest()
    if expected != source_hash:
        return (
            _finding(
                code.SOURCE_HASH_UNBOUND_TO_PARSER_INPUT,
                "account.source_hash",
                "does not equal sha256 of the supplied parser input text",
            ),
        )
    return ()


def _guard_token_count(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    count = admitted.account.parser_token_count
    if type(count) is not int or count < 0:
        return (
            _finding(
                SourceExpressionDenominatorCheckCode.PARSER_TOKEN_COUNT_INVALID,
                "account.parser_token_count",
                "must be a non-negative int",
            ),
        )
    return ()


def _guard_actions(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    if len(admitted.actions) > CHECK_MAX_RETAINED_ACTIONS:
        return (
            _finding(
                SourceExpressionDenominatorCheckCode.ACTION_BOUND_EXCEEDED,
                "account.actions",
                f"retained {len(admitted.actions)} > {CHECK_MAX_RETAINED_ACTIONS}",
            ),
        )
    return ()


def _guard_expressions(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    code = SourceExpressionDenominatorCheckCode
    findings: list[SourceExpressionDenominatorCheckFinding] = []
    account = admitted.account
    if len(admitted.expressions) > CHECK_MAX_RETAINED_EXPRESSIONS:
        findings.append(
            _finding(
                code.EXPRESSION_BOUND_EXCEEDED,
                "account.expressions",
                f"retained {len(admitted.expressions)} > {CHECK_MAX_RETAINED_EXPRESSIONS}",
            )
        )
    for index, expression in enumerate(admitted.expressions):
        subject = f"account.expressions[{index}]"
        if expression.source_hash != account.source_hash:
            findings.append(_finding(code.EXPRESSION_SOURCE_HASH_MISMATCH, subject, "unit source hash differs"))
        if type(expression.source_order) is not int or expression.source_order < 0:
            findings.append(
                _finding(
                    code.EXPRESSION_SOURCE_ORDER_INVALID,
                    subject,
                    "source_order must be an exact non-negative int",
                )
            )
        if type(expression.action) is not SourceVerb:
            findings.append(_finding(code.EXPRESSION_DRAFT_INVALID, subject, "action is not a SourceVerb"))
            continue
        try:
            check_draft_projection(
                expression.draft,
                sentinel_continuation_span=(expression.sentinel_continuation_span),
            )
        except _ShapeRejection as rejection:
            findings.append(_finding(code.EXPRESSION_DRAFT_INVALID, subject, rejection.detail))
            continue
        if type(account.parser_token_count) is int and expression.draft.span[1] > account.parser_token_count:
            findings.append(_finding(code.EXPRESSION_SPAN_OUT_OF_RANGE, subject, "span end exceeds parser token count"))
        if not _is_source_hash(expression.source_hash):
            continue
        expected_root = check_expression_root(
            source_hash=expression.source_hash,
            action=expression.action,
            draft=expression.draft,
            sentinel_continuation_span=expression.sentinel_continuation_span,
        )
        if expression.root != expected_root:
            findings.append(
                _finding(code.EXPRESSION_ROOT_MISMATCH, subject, "stored root differs from recomputed root")
            )
    return tuple(findings)


def _guard_residuals(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    code = SourceExpressionDenominatorCheckCode
    findings: list[SourceExpressionDenominatorCheckFinding] = []
    account = admitted.account
    if len(admitted.residuals) > _CHECK_MAX_RETAINED_RESIDUALS:
        findings.append(
            _finding(
                code.RESIDUAL_BOUND_EXCEEDED,
                "account.residuals",
                f"retained {len(admitted.residuals)} > {_CHECK_MAX_RETAINED_RESIDUALS}",
            )
        )
    ordinary = sum(
        1
        for residual in admitted.residuals
        if (type(residual.kind) is SourceExpressionResidualKind and residual.kind not in _PARSE_LEVEL_KINDS)
    )
    if ordinary > CHECK_MAX_RETAINED_ORDINARY_RESIDUALS:
        findings.append(
            _finding(
                code.RESIDUAL_BOUND_EXCEEDED,
                "account.residuals",
                f"retained ordinary {ordinary} > {CHECK_MAX_RETAINED_ORDINARY_RESIDUALS}",
            )
        )
    seen_roots: set[str] = set()
    for index, residual in enumerate(admitted.residuals):
        subject = f"account.residuals[{index}]"
        if residual.source_hash != account.source_hash:
            findings.append(_finding(code.RESIDUAL_SOURCE_HASH_MISMATCH, subject, "unit source hash differs"))
        shape_ok = True
        if type(residual.kind) is not SourceExpressionResidualKind:
            findings.append(
                _finding(code.RESIDUAL_SHAPE_INVALID, subject, "kind is not a SourceExpressionResidualKind")
            )
            continue
        if residual.action is not None and (
            type(residual.action) is not SourceVerb or residual.kind not in _KINDS_WITH_ACTION
        ):
            findings.append(_finding(code.RESIDUAL_SHAPE_INVALID, subject, "action not admitted for this kind"))
            shape_ok = False
        if residual.span is not None:
            if not _is_span(residual.span) or residual.kind not in _KINDS_WITH_SPAN:
                findings.append(_finding(code.RESIDUAL_SHAPE_INVALID, subject, "span not admitted for this kind"))
                shape_ok = False
            elif type(account.parser_token_count) is int and residual.span[1] > account.parser_token_count:
                findings.append(
                    _finding(code.RESIDUAL_SPAN_OUT_OF_RANGE, subject, "span end exceeds parser token count")
                )
        if (
            type(residual.detail) is not str
            or not residual.detail
            or len(residual.detail) > CHECK_MAX_RESIDUAL_DETAIL_CHARS
        ):
            findings.append(_finding(code.RESIDUAL_SHAPE_INVALID, subject, "detail is not bounded non-empty text"))
            shape_ok = False
        if type(residual.detail_truncated) is not bool:
            findings.append(_finding(code.RESIDUAL_SHAPE_INVALID, subject, "detail_truncated is not a bool"))
            shape_ok = False
        if not _is_digest(residual.detail_digest):
            findings.append(_finding(code.RESIDUAL_DETAIL_COMMITMENT_MISMATCH, subject, "detail digest is malformed"))
            shape_ok = False
        elif shape_ok:
            if residual.detail_truncated:
                if len(residual.detail) != CHECK_MAX_RESIDUAL_DETAIL_CHARS:
                    findings.append(
                        _finding(
                            code.RESIDUAL_DETAIL_COMMITMENT_MISMATCH,
                            subject,
                            "truncated detail is not the full bounded prefix",
                        )
                    )
                    shape_ok = False
            elif check_detail_digest(residual.detail) != residual.detail_digest:
                findings.append(
                    _finding(
                        code.RESIDUAL_DETAIL_COMMITMENT_MISMATCH, subject, "detail does not digest to its commitment"
                    )
                )
                shape_ok = False
        if type(residual.multiplicity) is not int or residual.multiplicity < 1:
            findings.append(
                _finding(code.RESIDUAL_MULTIPLICITY_INVALID, subject, "multiplicity must be a positive int")
            )
            shape_ok = False
        elif residual.kind in _PARSE_LEVEL_KINDS and residual.multiplicity != 1:
            findings.append(
                _finding(code.RESIDUAL_MULTIPLICITY_INVALID, subject, "parse-level residual occurs at most once")
            )
            shape_ok = False
        if type(residual.first_source_order) is not int or residual.first_source_order < 0:
            findings.append(
                _finding(code.RESIDUAL_SHAPE_INVALID, subject, "first_source_order must be a non-negative int")
            )
            shape_ok = False
        if not shape_ok or not _is_source_hash(residual.source_hash):
            continue
        expected_root = check_residual_root(
            source_hash=residual.source_hash,
            kind=residual.kind,
            action=residual.action,
            span=residual.span,
            detail_digest=residual.detail_digest,
            multiplicity=residual.multiplicity,
        )
        if residual.root != expected_root:
            findings.append(_finding(code.RESIDUAL_ROOT_MISMATCH, subject, "stored root differs from recomputed root"))
        if expected_root in seen_roots:
            findings.append(
                _finding(code.RESIDUAL_IDENTITY_DUPLICATED, subject, "another unit carries the same identity")
            )
        seen_roots.add(expected_root)
    return tuple(findings)


def _guard_overflows(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    code = SourceExpressionDenominatorCheckCode
    findings: list[SourceExpressionDenominatorCheckFinding] = []
    account = admitted.account
    seen: set[SourceExpressionOverflowCategory] = set()
    for index, overflow in enumerate(admitted.overflows):
        subject = f"account.overflows[{index}]"
        if overflow.source_hash != account.source_hash:
            findings.append(_finding(code.OVERFLOW_SOURCE_HASH_MISMATCH, subject, "overflow source hash differs"))
        if type(overflow.category) is not SourceExpressionOverflowCategory:
            findings.append(
                _finding(code.OVERFLOW_INVALID, subject, "category is not a SourceExpressionOverflowCategory")
            )
            continue
        if overflow.category in seen:
            findings.append(
                _finding(code.OVERFLOW_CATEGORY_DUPLICATED, subject, f"category {overflow.category.value!r} repeats")
            )
        seen.add(overflow.category)
        valid = True
        if type(overflow.omitted_count) is not int or overflow.omitted_count < 1:
            findings.append(_finding(code.OVERFLOW_INVALID, subject, "omitted_count must be a positive int"))
            valid = False
        if not _is_digest(overflow.omitted_digest):
            findings.append(_finding(code.OVERFLOW_INVALID, subject, "omitted_digest is malformed"))
            valid = False
        if not valid or not _is_source_hash(overflow.source_hash):
            continue
        expected_root = check_overflow_root(
            source_hash=overflow.source_hash,
            category=overflow.category,
            omitted_count=overflow.omitted_count,
            omitted_digest=overflow.omitted_digest,
        )
        if overflow.root != expected_root:
            findings.append(_finding(code.OVERFLOW_ROOT_MISMATCH, subject, "stored root differs from recomputed root"))
    return tuple(findings)


def _guard_source_orders(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    findings: list[SourceExpressionDenominatorCheckFinding] = []
    seen: set[int] = set()
    rows: list[tuple[str, object]] = [
        (f"account.expressions[{index}]", expression.source_order)
        for index, expression in enumerate(admitted.expressions)
    ] + [
        (f"account.residuals[{index}]", residual.first_source_order)
        for index, residual in enumerate(admitted.residuals)
    ]
    for subject, order in rows:
        if type(order) is not int or order < 0:
            continue
        if order in seen:
            findings.append(
                _finding(
                    SourceExpressionDenominatorCheckCode.SOURCE_ORDER_DUPLICATED,
                    subject,
                    f"source order {order} repeats",
                )
            )
        seen.add(order)
    return tuple(findings)


def _omitted(admitted: _AdmittedAccount, category: SourceExpressionOverflowCategory) -> int:
    total = 0
    for overflow in admitted.overflows:
        if overflow.category is category and type(overflow.omitted_count) is int:
            total += overflow.omitted_count
    return total


def _guard_lane_relation(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    code = SourceExpressionDenominatorCheckCode
    account = admitted.account
    if type(account.parser_lane) is not SourceExpressionParserLane:
        return ()
    kind_multiplicity: dict[SourceExpressionResidualKind, int] = {}
    for residual in admitted.residuals:
        if type(residual.kind) is SourceExpressionResidualKind and type(residual.multiplicity) is int:
            kind_multiplicity[residual.kind] = kind_multiplicity.get(residual.kind, 0) + residual.multiplicity
    declined = kind_multiplicity.get(SourceExpressionResidualKind.PARSER_DECLINED, 0)
    not_attempted = kind_multiplicity.get(SourceExpressionResidualKind.GRAMMAR_PARSE_NOT_ATTEMPTED, 0)
    subject = "account.parser_lane"
    match account.parser_lane:
        case SourceExpressionParserLane.GRAMMAR_OWNED:
            if declined or not_attempted:
                return (
                    _finding(
                        code.PARSER_LANE_RELATION_VIOLATED,
                        subject,
                        "grammar-owned parse carries a decline or not-attempted residual",
                    ),
                )
        case SourceExpressionParserLane.LEGACY_REFERENCE_FALLBACK:
            if declined != 1 or not_attempted:
                return (
                    _finding(
                        code.PARSER_LANE_RELATION_VIOLATED,
                        subject,
                        "legacy-fallback parse lacks exactly one parser-declined residual",
                    ),
                )
        case SourceExpressionParserLane.OLD_PARSER_FORCED:
            if not_attempted != 1 or declined:
                return (
                    _finding(
                        code.PARSER_LANE_RELATION_VIOLATED,
                        subject,
                        "old-parser-forced parse lacks exactly one not-attempted residual",
                    ),
                )
            if admitted.actions or admitted.expressions:
                return (
                    _finding(
                        code.PARSER_LANE_RELATION_VIOLATED,
                        subject,
                        "old-parser-forced parse carries grammar actions or expressions",
                    ),
                )
            for kind in _GRAMMAR_SIDE_KINDS:
                if kind_multiplicity.get(kind, 0):
                    return (
                        _finding(
                            code.PARSER_LANE_RELATION_VIOLATED,
                            subject,
                            "old-parser-forced parse carries grammar-side residuals",
                        ),
                    )
            if _omitted(admitted, SourceExpressionOverflowCategory.ACTIONS) or _omitted(
                admitted, SourceExpressionOverflowCategory.EXPRESSIONS
            ):
                return (
                    _finding(
                        code.PARSER_LANE_RELATION_VIOLATED,
                        subject,
                        "old-parser-forced parse carries action or expression overflow",
                    ),
                )
        case _:
            assert_never(account.parser_lane)
    return ()


def _guard_counts(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    code = SourceExpressionDenominatorCheckCode
    account = admitted.account
    findings: list[SourceExpressionDenominatorCheckFinding] = []
    action_count = len(admitted.actions) + _omitted(admitted, SourceExpressionOverflowCategory.ACTIONS)
    expression_count = len(admitted.expressions) + _omitted(admitted, SourceExpressionOverflowCategory.EXPRESSIONS)
    residual_count = sum(
        residual.multiplicity for residual in admitted.residuals if type(residual.multiplicity) is int
    ) + _omitted(admitted, SourceExpressionOverflowCategory.RESIDUALS)
    unit_count = expression_count + residual_count
    if account.action_count != action_count:
        findings.append(
            _finding(
                code.ACTION_COUNT_MISMATCH,
                "account.action_count",
                f"stored {account.action_count!r} != rebuilt {action_count}",
            )
        )
    if account.expression_count != expression_count:
        findings.append(
            _finding(
                code.EXPRESSION_COUNT_MISMATCH,
                "account.expression_count",
                f"stored {account.expression_count!r} != rebuilt {expression_count}",
            )
        )
    if account.residual_count != residual_count:
        findings.append(
            _finding(
                code.RESIDUAL_COUNT_MISMATCH,
                "account.residual_count",
                f"stored {account.residual_count!r} != rebuilt {residual_count}",
            )
        )
    if account.unit_count != unit_count:
        findings.append(
            _finding(
                code.UNIT_COUNT_MISMATCH, "account.unit_count", f"stored {account.unit_count!r} != rebuilt {unit_count}"
            )
        )
    return tuple(findings)


def _guard_account_root(admitted: _AdmittedAccount) -> tuple[SourceExpressionDenominatorCheckFinding, ...]:
    """G11: the stored root commits the stored fields (other guards bind those)."""
    code = SourceExpressionDenominatorCheckCode
    account = admitted.account
    if not _is_source_hash(account.source_hash) or type(account.parser_token_count) is not int:
        return ()
    if type(account.parser_lane) is not SourceExpressionParserLane:
        return ()
    stored_roots: list[tuple[str, ...]] = []
    for population in (admitted.expressions, admitted.residuals, admitted.overflows):
        roots: list[str] = []
        for member in population:
            if not _is_digest(member.root):
                return (_finding(code.ACCOUNT_ROOT_MISMATCH, "account.account_root", "a member root is malformed"),)
            roots.append(member.root)
        stored_roots.append(tuple(roots))
    for count in (account.action_count, account.expression_count, account.residual_count, account.unit_count):
        if type(count) is not int or count < 0:
            return (
                _finding(
                    code.ACCOUNT_ROOT_MISMATCH, "account.account_root", "a stored count is not a non-negative int"
                ),
            )
    expected = check_account_root(
        source_hash=account.source_hash,
        parser_token_count=account.parser_token_count,
        parser_lane=account.parser_lane,
        actions=admitted.actions,
        expression_roots=stored_roots[0],
        residual_roots=stored_roots[1],
        overflow_roots=stored_roots[2],
        action_count=account.action_count,
        expression_count=account.expression_count,
        residual_count=account.residual_count,
        unit_count=account.unit_count,
    )
    if account.account_root != expected:
        return (
            _finding(
                code.ACCOUNT_ROOT_MISMATCH, "account.account_root", "stored root does not commit the stored fields"
            ),
        )
    return ()


_GUARD_COUNT = 11


def check_source_expression_denominator(
    account: SourceExpressionDenominatorAccount,
    *,
    parser_input_text: str | None = None,
) -> SourceExpressionDenominatorAgreement | SourceExpressionDenominatorDisagreement:
    """Rebuild the account from its detached facts and report agreement.

    ``parser_input_text`` is independent evidence: when supplied, the account's
    source hash must equal its sha256; when absent the agreement reports the
    binding as ``UNBOUND``.
    """
    if parser_input_text is not None and type(parser_input_text) is not str:
        raise TypeError("parser_input_text must be exactly str or None")
    if type(account) is not SourceExpressionDenominatorAccount:
        return SourceExpressionDenominatorDisagreement(
            findings=(
                _finding(
                    SourceExpressionDenominatorCheckCode.ACCOUNT_TYPE,
                    "account",
                    f"expected SourceExpressionDenominatorAccount, got {type(account).__name__}",
                ),
            )
        )
    admitted, admission_findings = _admit(account)
    if admitted is None:
        return SourceExpressionDenominatorDisagreement(findings=admission_findings)
    findings: tuple[SourceExpressionDenominatorCheckFinding, ...] = (
        *_guard_authority(admitted),
        *_guard_source_hash(admitted, parser_input_text),
        *_guard_token_count(admitted),
        *_guard_actions(admitted),
        *_guard_expressions(admitted),
        *_guard_residuals(admitted),
        *_guard_overflows(admitted),
        *_guard_source_orders(admitted),
        *_guard_lane_relation(admitted),
        *_guard_counts(admitted),
        *_guard_account_root(admitted),
    )
    if findings:
        return SourceExpressionDenominatorDisagreement(findings=findings)
    return SourceExpressionDenominatorAgreement(
        account_root=account.account_root,
        expression_count=account.expression_count,
        residual_count=account.residual_count,
        unit_count=account.unit_count,
        source_hash_binding=(
            SourceExpressionSourceHashBinding.BOUND_TO_PARSER_INPUT
            if parser_input_text is not None
            else SourceExpressionSourceHashBinding.UNBOUND
        ),
        guard_count=_GUARD_COUNT,
    )
