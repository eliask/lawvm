"""Detached parser evidence for one Finnish source expression.

The recorder is a parse-frame observation seam at the construction grammar.  It
copies the typed ``ParsedSection`` facts needed to describe a source expression
and its member fanout, then freezes the result when parsing returns.  Bounded
events may be recorded before a profile request is bound; only the close
transaction consults that profile.  An explicit caller request still profiles
an observation; the maintained parse may also close a producer-derived whole-
clause proposal when unique retained footing exists.  It does not retain parser
nodes, source text, legal operations, or legal identity and authority roots.
Its own versioned observation commitment is evidence only; it cannot authorize
replay.
"""

import hashlib
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeVar

from lawvm.core.semantic_types import FacetKind
from lawvm.finland.johtolause.dotted_coordinate import DottedProvisionCoordinate
from lawvm.finland.johtolause.surface_model import SurfaceClause
from lawvm.finland.source_verb import SourceVerb
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash

SOURCE_EXPRESSION_POPULATION_SCHEMA = "lawvm.fi.source_expression_population.v4"
_OBSERVATION_ROOT_DOMAIN = SOURCE_EXPRESSION_POPULATION_SCHEMA
_TERMINAL_DETAIL_ROOT_DOMAIN = "lawvm.fi.source_expression_terminal_detail.v2"
_TERMINAL_OVERFLOW_ROOT_DOMAIN = "lawvm.fi.source_expression_terminal_overflow.v3"
_TERMINAL_CATEGORY_ROOT_DOMAIN = "lawvm.fi.source_expression_terminal_category.v1"
_MAX_TERMINAL_DETAIL_CHARS = 400
_MAX_RETAINED_TERMINALS = 64
# One terminal slot is reserved for the generic omitted-terminal commitment.
# The four source-account categories are keyed and aggregate all repeated
# reports, so this is a bound on distinct categories rather than report rows.
_MAX_PRIORITY_CATEGORY_COUNT = 4
_MAX_RETAINED_ORDINARY_TERMINALS = (
    _MAX_RETAINED_TERMINALS - 1 - _MAX_PRIORITY_CATEGORY_COUNT
)
_MAX_RETAINED_SECTIONS = 64
_MAX_RETAINED_ACTIONS = 64
_MAX_RETAINED_RESIDUAL_KINDS = 64
_MAX_REQUEST_LABELS = 64
_MAX_LABEL_CHARS = 200
_MAX_MEMBER_COUNT = 256
_DETACHED_SHAPE_CATEGORY = "detached_source_shapes"

_ValueT = TypeVar("_ValueT")


class SourceExpressionCardinalityOverflow(ValueError):
    """A bounded parser observation exceeded a finite retained cardinality."""


class SourceExpressionBoundOverflow(SourceExpressionCardinalityOverflow):
    """A bounded scalar or label cannot be detached into this observation."""


def _require_exact(
    value: _ValueT,
    expected: type[_ValueT],
    field_name: str,
) -> None:
    if type(value) is not expected:
        raise TypeError(
            f"{field_name} must be exactly {expected.__name__}, "
            f"got {type(value).__name__}"
        )


def _require_non_empty_text(value: str, field_name: str) -> None:
    if type(value) is not str:
        raise TypeError(
            f"{field_name} must be exactly str, got {type(value).__name__}"
        )
    if not value:
        raise ValueError(f"{field_name} must be non-empty text")


def _require_non_negative_int(value: int, field_name: str) -> int:
    if type(value) is not int:
        raise TypeError(
            f"{field_name} must be exactly int, got {type(value).__name__}"
        )
    if value < 0:
        raise ValueError(f"{field_name} must be non-negative")
    return value


def _validate_interval(value: tuple[int, int], field_name: str) -> None:
    if type(value) is not tuple:
        raise TypeError(
            f"{field_name} must be exactly tuple, got {type(value).__name__}"
        )
    if len(value) != 2:
        raise ValueError(f"{field_name} must have exactly two coordinates")
    start = _require_non_negative_int(value[0], f"{field_name}.start")
    end = _require_non_negative_int(value[1], f"{field_name}.end")
    if end <= start:
        raise ValueError(f"{field_name} must be a non-empty interval")


def _validate_span_containment(
    outer: tuple[int, int],
    inner_end: int,
    field_name: str,
) -> None:
    """Require a nested half-open span to stay inside its source span."""
    _validate_interval(outer, f"{field_name}.outer")
    _require_non_negative_int(inner_end, f"{field_name}.end")
    if not outer[0] < inner_end <= outer[1]:
        raise ValueError(f"{field_name} is outside its enclosing span")


def _validate_digest(value: str | None, field_name: str) -> None:
    if type(value) is not str:
        raise TypeError(
            f"{field_name} must be exactly str, got {type(value).__name__}"
        )
    if not value.startswith("sha256:") or len(value) != len("sha256:") + 64:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")


def _require_bounded_non_empty_text(value: str, field_name: str) -> None:
    _require_bounded_text(value, field_name)
    if not value:
        raise ValueError(f"{field_name} must be non-empty text")


def _require_bounded_text(value: str, field_name: str) -> None:
    _require_exact(value, str, field_name)
    if len(value) > _MAX_LABEL_CHARS:
        raise SourceExpressionBoundOverflow(
            f"{field_name} exceeds the bounded text length"
        )


def _terminal_detail_digest(parts: tuple[str, ...]) -> str:
    """Commit terminal detail with one bounded, versioned streaming algorithm."""
    digest = hashlib.sha256()
    digest.update(b"lawvm:" + _TERMINAL_DETAIL_ROOT_DOMAIN.encode("utf-8") + b"\x00")
    digest.update(len(parts).to_bytes(4, "big"))
    for part in parts:
        byte_length = sum(
            len(part[start : start + 4096].encode("utf-8"))
            for start in range(0, len(part), 4096)
        )
        digest.update(byte_length.to_bytes(8, "big"))
        for start in range(0, len(part), 4096):
            digest.update(part[start : start + 4096].encode("utf-8"))
    return "sha256:" + digest.hexdigest()


def _bounded_detail(detail: str) -> tuple[str, bool, str | None]:
    """Retain a bounded terminal witness and commit any withheld suffix."""
    _require_exact(detail, str, "terminal detail")
    if len(detail) <= _MAX_TERMINAL_DETAIL_CHARS:
        return detail, False, None
    return (
        detail[:_MAX_TERMINAL_DETAIL_CHARS],
        True,
        _terminal_detail_digest((detail,)),
    )


def _bounded_prefixed_detail(
    prefix: str,
    detail: str,
) -> tuple[str, bool, str | None]:
    """Bound a composed diagnostic without materializing an unbounded join."""
    _require_exact(prefix, str, "terminal detail prefix")
    _require_exact(detail, str, "terminal detail value")
    available = max(
        0,
        _MAX_TERMINAL_DETAIL_CHARS - min(len(prefix), _MAX_TERMINAL_DETAIL_CHARS),
    )
    if len(prefix) <= _MAX_TERMINAL_DETAIL_CHARS and len(detail) <= available:
        return prefix + detail, False, None
    retained_prefix = prefix[:_MAX_TERMINAL_DETAIL_CHARS]
    retained_suffix = detail[: max(0, _MAX_TERMINAL_DETAIL_CHARS - len(retained_prefix))]
    return (
        retained_prefix + retained_suffix,
        True,
        _terminal_detail_digest((prefix, detail)),
    )


def _validate_dotted_coordinate(
    coordinate: DottedProvisionCoordinate,
    field_name: str,
) -> None:
    """Revalidate the mutable-through-escape dotted-coordinate boundary."""
    display_name = field_name.replace("_", " ")
    if type(coordinate) is not DottedProvisionCoordinate:
        raise TypeError(
            f"{display_name} must be exactly DottedProvisionCoordinate, "
            f"got {type(coordinate).__name__}"
        )
    if type(coordinate.parts) is not tuple:
        raise TypeError(f"{display_name}.parts must be exactly tuple")
    if len(coordinate.parts) < 2:
        raise ValueError(f"{display_name}.parts needs at least two components")
    if len(coordinate.parts) > _MAX_MEMBER_COUNT:
        raise SourceExpressionCardinalityOverflow(
            f"{display_name}.parts exceeds the bounded count"
        )
    for index, part in enumerate(coordinate.parts):
        normalized = _require_non_negative_int(
            part,
            f"{display_name}.parts[{index}]",
        )
        if normalized == 0:
            raise ValueError(f"{display_name}.parts must be positive integers")


class SourceExpressionForm(StrEnum):
    """Recognized section-reference production."""

    SUFFIX = "suffix"
    RENUMBER = "renumber"
    PYKALA_PREFIX = "pykala_prefix"


class SourceExpressionTerminalCode(StrEnum):
    """Typed non-positive dispositions for the parser observation."""

    PARSER_DECLINED = "parser_declined"
    NO_EXPRESSION = "no_expression"
    MULTIPLE_VERB_GROUPS = "multiple_verb_groups"
    MULTIPLE_EXPRESSIONS = "multiple_expressions"
    UNSUPPORTED_ACTION = "unsupported_action"
    UNSUPPORTED_TARGET_SHAPE = "unsupported_target_shape"
    UNSUPPORTED_SECTION_FORM = "unsupported_section_form"
    UNSUPPORTED_SCOPE = "unsupported_scope"
    UNSUPPORTED_SUBREFERENCE = "unsupported_subreference"
    NON_CONJUNCTIVE_FANOUT = "non_conjunctive_fanout"
    MEMBER_CORRESPONDENCE_AMBIGUOUS = "member_correspondence_ambiguous"
    SOURCE_WITNESS_MISSING = "source_witness_missing"
    SOURCE_REQUEST_MISMATCH = "source_request_mismatch"
    PARSER_RESULT_ERROR = "parser_result_error"
    PARSER_RESULT_RESIDUAL = "parser_result_residual"
    NON_PROFILE_CONTINUATION_CONSUMED = "non_profile_continuation_consumed"
    NON_PROFILE_SURFACE_OUTPUT = "non_profile_surface_output"
    TERMINAL_OVERFLOW = "terminal_overflow"
    CARDINALITY_OVERFLOW = "cardinality_overflow"


class SourceExpressionScopeKind(StrEnum):
    """How a source-expression scope value was obtained."""

    UNSPECIFIED = "unspecified"
    EXPLICIT = "explicit"
    INHERITED = "inherited"


@dataclass(frozen=True, slots=True)
class SourceExpressionScope:
    """A detached chapter/part scope with no empty-string root sentinel."""

    kind: SourceExpressionScopeKind
    value: str | None = None

    def __post_init__(self) -> None:
        _require_exact(self.kind, SourceExpressionScopeKind, "scope kind")
        if self.value is not None:
            _require_bounded_text(self.value, "scope value")
        if self.kind is SourceExpressionScopeKind.UNSPECIFIED:
            if self.value is not None:
                raise ValueError("unspecified source-expression scope has no value")
        elif not self.value:
            raise ValueError("specified source-expression scope requires a value")

    @classmethod
    def from_context(
        cls,
        *,
        explicit: str | None,
        inherited: str,
    ) -> SourceExpressionScope:
        """Copy explicit scope, then inherited scope, else mark unspecified."""
        if explicit is not None and type(explicit) is not str:
            raise TypeError("source-expression explicit scope must be exactly str or None")
        if type(inherited) is not str:
            raise TypeError("source-expression inherited scope must be exactly str")
        if explicit:
            return cls(SourceExpressionScopeKind.EXPLICIT, explicit)
        if inherited:
            return cls(SourceExpressionScopeKind.INHERITED, inherited)
        return cls(SourceExpressionScopeKind.UNSPECIFIED)


class SourceExpressionPopulationStatus(StrEnum):
    """Whether the requested source shape was observed completely."""

    SHAPE_MATCHED = "shape_matched"
    WITHHELD = "withheld"


class SourceExpressionIdentityStatus(StrEnum):
    """Identity is intentionally outside this parser observation."""

    NOT_COMPUTED = "not_computed"


@dataclass(frozen=True, slots=True)
class SourceExpressionNumber:
    """One source-written number/suffix pair, before any range expansion."""

    number: str
    suffix: str = ""

    def __post_init__(self) -> None:
        _require_bounded_non_empty_text(self.number, "source-expression number")
        _require_bounded_text(self.suffix, "source-expression number suffix")


@dataclass(frozen=True, slots=True)
class SourceExpressionNumericInterval:
    """Detached fact that the parser saw one numeric range before expansion."""

    start_number: int
    end_number: int
    chapter_label: str | None = None
    expanded_member_start_index: int = 0

    def __post_init__(self) -> None:
        _require_non_negative_int(self.start_number, "numeric interval start")
        _require_non_negative_int(self.end_number, "numeric interval end")
        if self.start_number >= self.end_number:
            raise ValueError("numeric interval must be strictly increasing")
        if self.end_number - self.start_number + 1 > _MAX_MEMBER_COUNT:
            raise SourceExpressionCardinalityOverflow(
                "numeric interval exceeds the bounded inclusive expansion"
            )
        _require_non_negative_int(
            self.expanded_member_start_index,
            "numeric interval expanded member start index",
        )
        if self.chapter_label is not None:
            _require_bounded_non_empty_text(
                self.chapter_label,
                "numeric interval chapter",
            )


@dataclass(frozen=True, slots=True)
class SourceExpressionSubReference:
    """Detached copy of a parsed section sub-reference."""

    momentti: int = 0
    momentti_suffix: str = ""
    item: str = ""
    subitem: str = ""
    facet: FacetKind | None = None
    special: str = ""
    dotted_coordinate: DottedProvisionCoordinate | None = None

    def __post_init__(self) -> None:
        _require_non_negative_int(self.momentti, "subreference momentti")
        _require_bounded_text(self.momentti_suffix, "subreference momentti suffix")
        _require_bounded_text(self.item, "subreference item")
        _require_bounded_text(self.subitem, "subreference subitem")
        if self.facet is not None:
            _require_exact(self.facet, FacetKind, "subreference facet")
        _require_bounded_text(self.special, "subreference special")
        if self.dotted_coordinate is not None:
            _validate_dotted_coordinate(
                self.dotted_coordinate,
                "subreference dotted coordinate",
            )


@dataclass(frozen=True, slots=True)
class SourceExpressionSectionDraft:
    """Detached facts copied at the ``ParsedSection`` emitter boundary."""

    form: SourceExpressionForm
    span: tuple[int, int]
    witness_rule_id: str
    numbers: tuple[SourceExpressionNumber, ...]
    numeric_intervals: tuple[SourceExpressionNumericInterval, ...]
    chapter_scope: SourceExpressionScope
    part_scope: SourceExpressionScope
    subreferences: tuple[SourceExpressionSubReference, ...]
    renumber_targets: tuple[SourceExpressionNumber, ...]
    renumber_backref_subreferences: tuple[SourceExpressionSubReference, ...]
    renumber_base_span_end: int | None
    last_separator_is_conjunction: bool

    def __post_init__(self) -> None:
        _require_exact(self.form, SourceExpressionForm, "section draft form")
        _validate_interval(self.span, "section draft span")
        _require_bounded_non_empty_text(
            self.witness_rule_id,
            "section draft witness rule",
        )
        _validate_numbers_deep(self.numbers, "section draft numbers")
        _validate_numeric_intervals(
            self.numeric_intervals,
            "section draft numeric intervals",
            numbers=self.numbers,
        )
        _validate_scope(self.chapter_scope, "section draft chapter scope")
        _validate_scope(self.part_scope, "section draft part scope")
        _validate_subreferences(self.subreferences, "section draft subreferences")
        _validate_numbers_deep(self.renumber_targets, "section draft renumber targets")
        _validate_subreferences(
            self.renumber_backref_subreferences,
            "section draft renumber backreferences",
        )
        if self.renumber_base_span_end is not None:
            _require_non_negative_int(
                self.renumber_base_span_end,
                "section draft renumber base span end",
            )
        _validate_renumber_consistency(
            form=self.form,
            span=self.span,
            numbers=self.numbers,
            renumber_targets=self.renumber_targets,
            renumber_backref_subreferences=self.renumber_backref_subreferences,
            renumber_base_span_end=self.renumber_base_span_end,
            field_name="section draft",
        )
        _require_exact(
            self.last_separator_is_conjunction,
            bool,
            "section draft conjunction flag",
        )


@dataclass(frozen=True, slots=True)
class SourceExpressionMemberReference:
    """One ordered source target relation; ``source_order`` is not identity."""

    source_order: int
    label: str
    chapter_scope: SourceExpressionScope
    part_scope: SourceExpressionScope
    subreferences: tuple[SourceExpressionSubReference, ...]

    def __post_init__(self) -> None:
        _require_non_negative_int(self.source_order, "member source order")
        _require_bounded_non_empty_text(self.label, "member label")
        _validate_scope(self.chapter_scope, "member chapter scope")
        _validate_scope(self.part_scope, "member part scope")
        _validate_subreferences(self.subreferences, "member subreferences")


@dataclass(frozen=True, slots=True)
class SourceExpressionRecord:
    """One source expression and its explicit member fanout relation."""

    action: SourceVerb
    form: SourceExpressionForm
    span: tuple[int, int]
    witness_rule_id: str
    numbers: tuple[SourceExpressionNumber, ...]
    numeric_intervals: tuple[SourceExpressionNumericInterval, ...]
    chapter_scope: SourceExpressionScope
    part_scope: SourceExpressionScope
    subreferences: tuple[SourceExpressionSubReference, ...]
    renumber_targets: tuple[SourceExpressionNumber, ...]
    renumber_backref_subreferences: tuple[SourceExpressionSubReference, ...]
    renumber_base_span_end: int | None
    last_separator_is_conjunction: bool
    members: tuple[SourceExpressionMemberReference, ...]

    def __post_init__(self) -> None:
        _require_exact(self.action, SourceVerb, "expression action")
        _require_exact(self.form, SourceExpressionForm, "expression form")
        _validate_interval(self.span, "expression span")
        _require_bounded_non_empty_text(
            self.witness_rule_id,
            "expression witness rule",
        )
        _validate_numbers_deep(self.numbers, "expression numbers")
        _validate_numeric_intervals(
            self.numeric_intervals,
            "expression numeric intervals",
            numbers=self.numbers,
        )
        _validate_scope(self.chapter_scope, "expression chapter scope")
        _validate_scope(self.part_scope, "expression part scope")
        _validate_subreferences(self.subreferences, "expression subreferences")
        _validate_numbers_deep(self.renumber_targets, "expression renumber targets")
        _validate_subreferences(
            self.renumber_backref_subreferences,
            "expression renumber backreferences",
        )
        if self.renumber_base_span_end is not None:
            _require_non_negative_int(
                self.renumber_base_span_end,
                "expression renumber base span end",
            )
        _validate_renumber_consistency(
            form=self.form,
            span=self.span,
            numbers=self.numbers,
            renumber_targets=self.renumber_targets,
            renumber_backref_subreferences=self.renumber_backref_subreferences,
            renumber_base_span_end=self.renumber_base_span_end,
            field_name="expression",
        )
        _require_exact(
            self.last_separator_is_conjunction,
            bool,
            "expression conjunction flag",
        )
        _require_exact(self.members, tuple, "expression members")
        if len(self.members) > _MAX_MEMBER_COUNT:
            raise SourceExpressionCardinalityOverflow(
                "expression members exceed the bounded count"
            )
        if len(self.members) != len(self.numbers):
            raise ValueError("expression member/number cardinality differs")
        for index, member in enumerate(self.members):
            _require_exact(member, SourceExpressionMemberReference, f"members[{index}]")
            _require_bounded_non_empty_text(member.label, f"members[{index}].label")
            if member.source_order != index:
                raise ValueError("expression members must retain contiguous source order")
            expected_label = self.numbers[index].number + self.numbers[index].suffix
            if member.label != expected_label:
                raise ValueError(f"members[{index}].label does not match its number")
            if member.chapter_scope != self.chapter_scope:
                raise ValueError(f"members[{index}].chapter_scope differs from expression")
            if member.part_scope != self.part_scope:
                raise ValueError(f"members[{index}].part_scope differs from expression")
            if member.subreferences != self.subreferences:
                raise ValueError(f"members[{index}].subreferences differ from expression")


def source_expression_record_matches_section_draft(
    record: SourceExpressionRecord,
    *,
    action: SourceVerb,
    draft: SourceExpressionSectionDraft,
) -> bool:
    """Exact typed-fact join of one population record to one denominator draft.

    Compares action, form, token span, witness, numbers, intervals, scopes,
    subrefs, renumber facts, and conjunction — the same relation used by the
    source-formula checked-subject join. Does not authorize replay.
    """
    if type(record) is not SourceExpressionRecord:
        return False
    if type(action) is not SourceVerb:
        return False
    if type(draft) is not SourceExpressionSectionDraft:
        return False
    return (
        record.action is action
        and record.form is draft.form
        and record.span == draft.span
        and record.witness_rule_id == draft.witness_rule_id
        and record.numbers == draft.numbers
        and record.numeric_intervals == draft.numeric_intervals
        and record.chapter_scope == draft.chapter_scope
        and record.part_scope == draft.part_scope
        and record.subreferences == draft.subreferences
        and record.renumber_targets == draft.renumber_targets
        and record.renumber_backref_subreferences
        == draft.renumber_backref_subreferences
        and record.renumber_base_span_end == draft.renumber_base_span_end
        and record.last_separator_is_conjunction
        == draft.last_separator_is_conjunction
    )


@dataclass(frozen=True, slots=True)
class SourceExpressionTerminal:
    """A typed, non-authorizing disposition for an observed parser shape."""

    code: SourceExpressionTerminalCode
    detail: str
    action: SourceVerb | None = None
    span: tuple[int, int] | None = None
    category: str | None = None
    detail_truncated: bool = False
    detail_digest: str | None = None
    overflow_count: int = 0
    overflow_digest: str | None = None

    def __post_init__(self) -> None:
        _require_exact(self.code, SourceExpressionTerminalCode, "terminal code")
        _require_non_empty_text(self.detail, "terminal detail")
        if len(self.detail) > _MAX_TERMINAL_DETAIL_CHARS:
            raise ValueError(
                "terminal detail exceeds the bounded representation; "
                "use SourceExpressionPopulationRecorder.record_terminal"
            )
        if self.action is not None:
            _require_exact(self.action, SourceVerb, "terminal action")
        if self.span is not None:
            _validate_interval(self.span, "terminal span")
        if self.category is not None:
            _require_bounded_non_empty_text(self.category, "terminal category")
        _require_exact(self.detail_truncated, bool, "terminal detail truncated flag")
        if self.detail_truncated:
            if len(self.detail) != _MAX_TERMINAL_DETAIL_CHARS:
                raise ValueError(
                    "truncated terminal detail must retain the full bounded prefix"
                )
            _validate_digest(self.detail_digest, "terminal detail digest")
        elif self.detail_digest is not None:
            raise ValueError("untruncated terminal detail cannot carry a digest")
        _require_non_negative_int(self.overflow_count, "terminal overflow count")
        if self.code in (
            SourceExpressionTerminalCode.TERMINAL_OVERFLOW,
            SourceExpressionTerminalCode.CARDINALITY_OVERFLOW,
        ):
            if self.action is not None or self.span is not None:
                raise ValueError("terminal overflow sentinel cannot carry action/span")
            if self.overflow_count == 0:
                raise ValueError("terminal overflow sentinel requires omitted count")
            _validate_digest(self.overflow_digest, "terminal overflow digest")
        elif self.overflow_count or self.overflow_digest is not None:
            raise ValueError("ordinary terminal cannot carry overflow metadata")


@dataclass(frozen=True, slots=True)
class SourceExpressionPopulationRequest:
    """Profile proposal for the bounded whole-section replacement shape.

    Callers may supply this explicitly.  The maintained parse may also derive
    one from retained parser footing.  Either way it only proposes a profile
    for the close transaction; it is not mutation authority.
    """

    statute_id: str
    expected_action: SourceVerb
    expected_labels: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_bounded_non_empty_text(
            self.statute_id,
            "source-expression request statute_id",
        )
        _require_exact(self.expected_action, SourceVerb, "source-expression request action")
        _require_exact(self.expected_labels, tuple, "source-expression request labels")
        if not self.expected_labels:
            raise ValueError("source-expression request requires target labels")
        if len(self.expected_labels) > _MAX_REQUEST_LABELS:
            raise ValueError("source-expression request labels exceed the bounded count")
        for index, label in enumerate(self.expected_labels):
            _require_bounded_non_empty_text(
                label,
                f"source-expression request labels[{index}]",
            )

    @classmethod
    def exact_whole_section_replace(
        cls,
        *,
        statute_id: str,
        labels: tuple[str, ...] = ("3", "4"),
    ) -> SourceExpressionPopulationRequest:
        """Request the bounded exact whole-section replacement shape."""
        return cls(
            statute_id=statute_id,
            expected_action=SourceVerb.MUUTTAA,
            expected_labels=labels,
        )


@dataclass(frozen=True, slots=True)
class SourceExpressionPopulation:
    """Frozen parser observation with explicit non-authorizing semantics."""

    request: SourceExpressionPopulationRequest
    observed_actions: tuple[SourceVerb, ...]
    observed_expressions: tuple[SourceExpressionRecord, ...]
    expressions: tuple[SourceExpressionRecord, ...]
    terminals: tuple[SourceExpressionTerminal, ...]
    population_status: SourceExpressionPopulationStatus
    coverage: SourceExpressionCoverage
    identity_status: SourceExpressionIdentityStatus = (
        SourceExpressionIdentityStatus.NOT_COMPUTED
    )
    observation_root: str = field(init=False)

    def __post_init__(self) -> None:
        _validate_population_structure(self)
        object.__setattr__(self, "observation_root", _compute_observation_root(self))

    @property
    def authorizes_mutation(self) -> bool:
        """Parser evidence never authorizes legal-state mutation."""
        return False

    @property
    def fanout(self) -> int:
        """Number of members in the sole observed expression, if any."""
        if len(self.expressions) != 1:
            return 0
        return len(self.expressions[0].members)

    @property
    def actions(self) -> tuple[SourceVerb, ...]:
        """Return the retained verb-group population in source order."""
        return self.observed_actions

    @property
    def terminal_count(self) -> int:
        """Total parser terminals, including any withheld overflow rows."""
        return _terminal_count(self.terminals)

    @property
    def terminal_overflow(self) -> SourceExpressionTerminal | None:
        """The final typed overflow sentinel, if terminal rows were bounded."""
        if self.terminals and self.terminals[-1].code is SourceExpressionTerminalCode.TERMINAL_OVERFLOW:
            return self.terminals[-1]
        return None

    def recompute_observation_root(self) -> str:
        """Recompute the versioned root after validating every nested carrier."""
        _validate_population_structure(self)
        return _compute_observation_root(self)


@dataclass(frozen=True, slots=True)
class _RecordedSection:
    """Call-local pair of typed section facts and its governing action."""

    draft: SourceExpressionSectionDraft
    action: SourceVerb


@dataclass(frozen=True, slots=True)
class SourceExpressionCoverage:
    """Closed bounded account for one requested whole-clause profile evaluation.

    ``terminals`` are reason rows for the one denominator unit, not additional
    denominator units.  A later source-effect account may use a per-expression
    or per-member denominator; that broader accounting is outside this parser
    observation.
    """

    total: int
    owned: int
    residual: int
    benign: int
    violation: int

    def __post_init__(self) -> None:
        values = (self.total, self.owned, self.residual, self.benign, self.violation)
        for name, value in zip(
            ("total", "owned", "residual", "benign", "violation"),
            values,
            strict=True,
        ):
            _require_non_negative_int(value, f"coverage {name}")
        if any(value < 0 for value in values):
            raise ValueError("source-expression coverage counts must be non-negative")
        if self.total != 1:
            raise ValueError(
                "bounded source-expression coverage denominator is exactly one"
            )
        if self.owned + self.residual + self.benign + self.violation != self.total:
            raise ValueError("source-expression coverage partition is not closed")


def _validate_numbers(
    values: tuple[SourceExpressionNumber, ...],
    field_name: str,
) -> None:
    _require_exact(values, tuple, field_name)
    if len(values) > _MAX_MEMBER_COUNT:
        raise SourceExpressionCardinalityOverflow(
            f"{field_name} exceeds the bounded count"
        )
    for index, value in enumerate(values):
        _require_exact(value, SourceExpressionNumber, f"{field_name}[{index}]")


def _validate_numeric_intervals(
    values: tuple[SourceExpressionNumericInterval, ...],
    field_name: str,
    *,
    numbers: tuple[SourceExpressionNumber, ...] | None = None,
) -> None:
    if type(values) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple")
    if len(values) > _MAX_MEMBER_COUNT:
        raise SourceExpressionCardinalityOverflow(
            f"{field_name} exceeds the bounded interval count"
        )
    for index, value in enumerate(values):
        if type(value) is not SourceExpressionNumericInterval:
            raise TypeError(
                f"{field_name}[{index}] must be exactly "
                "SourceExpressionNumericInterval"
            )
        _require_non_negative_int(value.start_number, f"{field_name}[{index}].start")
        _require_non_negative_int(value.end_number, f"{field_name}[{index}].end")
        if value.start_number >= value.end_number:
            raise ValueError(f"{field_name}[{index}] must be increasing")
        if value.end_number - value.start_number + 1 > _MAX_MEMBER_COUNT:
            raise SourceExpressionCardinalityOverflow(
                f"{field_name}[{index}] exceeds the bounded inclusive expansion"
            )
        _require_non_negative_int(
            value.expanded_member_start_index,
            f"{field_name}[{index}].expanded_member_start_index",
        )
        if value.chapter_label is not None:
            _require_bounded_non_empty_text(
                value.chapter_label,
                f"{field_name}[{index}].chapter",
            )
    if numbers is not None:
        _validate_numeric_interval_correspondence(numbers, values, field_name)


def _validate_subreferences(
    values: tuple[SourceExpressionSubReference, ...],
    field_name: str,
) -> None:
    _require_exact(values, tuple, field_name)
    if len(values) > _MAX_MEMBER_COUNT:
        raise SourceExpressionCardinalityOverflow(
            f"{field_name} exceeds the bounded count"
        )
    for index, value in enumerate(values):
        _require_exact(value, SourceExpressionSubReference, f"{field_name}[{index}]")
        _require_non_negative_int(value.momentti, f"{field_name}[{index}].momentti")
        _require_bounded_text(
            value.momentti_suffix,
            f"{field_name}[{index}].momentti_suffix",
        )
        _require_bounded_text(value.item, f"{field_name}[{index}].item")
        _require_bounded_text(value.subitem, f"{field_name}[{index}].subitem")
        if value.facet is not None:
            _require_exact(value.facet, FacetKind, f"{field_name}[{index}].facet")
        _require_bounded_text(value.special, f"{field_name}[{index}].special")
        if value.dotted_coordinate is not None:
            _validate_dotted_coordinate(
                value.dotted_coordinate,
                f"{field_name}[{index}].dotted_coordinate",
            )


def _validate_numbers_deep(
    values: tuple[SourceExpressionNumber, ...],
    field_name: str,
) -> None:
    _validate_numbers(values, field_name)
    for index, value in enumerate(values):
        _require_exact(value, SourceExpressionNumber, f"{field_name}[{index}]")
        _require_bounded_non_empty_text(value.number, f"{field_name}[{index}].number")
        _require_bounded_text(value.suffix, f"{field_name}[{index}].suffix")


def _validate_scope(value: SourceExpressionScope, field_name: str) -> None:
    display_name = field_name.replace("_", " ")
    if type(value) is not SourceExpressionScope:
        raise TypeError(
            f"{display_name} must be exactly SourceExpressionScope, "
            f"got {type(value).__name__}"
        )
    _require_exact(value.kind, SourceExpressionScopeKind, f"{field_name}.kind")
    if value.value is not None:
        _require_bounded_non_empty_text(value.value, f"{field_name}.value")
    if value.kind is SourceExpressionScopeKind.UNSPECIFIED:
        if value.value is not None:
            raise ValueError(f"{field_name} unspecified scope has a value")
    elif value.value is None or value.value == "":
        raise ValueError(f"{field_name} specified scope has no value")


def _validate_section_draft(
    value: SourceExpressionSectionDraft,
    field_name: str,
) -> None:
    _require_exact(value, SourceExpressionSectionDraft, field_name)
    _require_exact(value.form, SourceExpressionForm, f"{field_name}.form")
    _validate_interval(value.span, f"{field_name}.span")
    _require_bounded_non_empty_text(
        value.witness_rule_id,
        f"{field_name}.witness_rule_id",
    )
    _validate_numbers_deep(value.numbers, f"{field_name}.numbers")
    _validate_numeric_intervals(
        value.numeric_intervals,
        f"{field_name}.numeric_intervals",
        numbers=value.numbers,
    )
    _validate_scope(value.chapter_scope, f"{field_name}.chapter_scope")
    _validate_scope(value.part_scope, f"{field_name}.part_scope")
    _validate_subreferences(value.subreferences, f"{field_name}.subreferences")
    _validate_numbers_deep(
        value.renumber_targets,
        f"{field_name}.renumber_targets",
    )
    _validate_subreferences(
        value.renumber_backref_subreferences,
        f"{field_name}.renumber_backref_subreferences",
    )
    if value.renumber_base_span_end is not None:
        _require_non_negative_int(
            value.renumber_base_span_end,
            f"{field_name}.renumber_base_span_end",
        )
    _validate_renumber_consistency(
        form=value.form,
        span=value.span,
        numbers=value.numbers,
        renumber_targets=value.renumber_targets,
        renumber_backref_subreferences=value.renumber_backref_subreferences,
        renumber_base_span_end=value.renumber_base_span_end,
        field_name=field_name,
    )
    _require_exact(
        value.last_separator_is_conjunction,
        bool,
        f"{field_name}.last_separator_is_conjunction",
    )


def _validate_record(value: SourceExpressionRecord, field_name: str) -> None:
    _require_exact(value, SourceExpressionRecord, field_name)
    _require_exact(value.action, SourceVerb, f"{field_name}.action")
    _require_exact(value.form, SourceExpressionForm, f"{field_name}.form")
    _validate_interval(value.span, f"{field_name}.span")
    _require_bounded_non_empty_text(
        value.witness_rule_id,
        f"{field_name}.witness_rule_id",
    )
    _validate_numbers_deep(value.numbers, f"{field_name}.numbers")
    _validate_numeric_intervals(
        value.numeric_intervals,
        f"{field_name}.numeric_intervals",
        numbers=value.numbers,
    )
    _validate_scope(value.chapter_scope, f"{field_name}.chapter_scope")
    _validate_scope(value.part_scope, f"{field_name}.part_scope")
    _validate_subreferences(value.subreferences, f"{field_name}.subreferences")
    _validate_numbers_deep(
        value.renumber_targets,
        f"{field_name}.renumber_targets",
    )
    _validate_subreferences(
        value.renumber_backref_subreferences,
        f"{field_name}.renumber_backref_subreferences",
    )
    if value.renumber_base_span_end is not None:
        _require_non_negative_int(
            value.renumber_base_span_end,
            f"{field_name}.renumber_base_span_end",
        )
    _validate_renumber_consistency(
        form=value.form,
        span=value.span,
        numbers=value.numbers,
        renumber_targets=value.renumber_targets,
        renumber_backref_subreferences=value.renumber_backref_subreferences,
        renumber_base_span_end=value.renumber_base_span_end,
        field_name=field_name,
    )
    _require_exact(
        value.last_separator_is_conjunction,
        bool,
        f"{field_name}.last_separator_is_conjunction",
    )
    _require_exact(value.members, tuple, f"{field_name}.members")
    if len(value.members) > _MAX_MEMBER_COUNT:
        raise SourceExpressionCardinalityOverflow(
            f"{field_name}.members exceeds the bounded count"
        )
    if len(value.members) != len(value.numbers):
        raise ValueError(f"{field_name} member/number cardinality differs")
    for index, member in enumerate(value.members):
        member_name = f"{field_name}.members[{index}]"
        _require_exact(member, SourceExpressionMemberReference, member_name)
        _require_non_negative_int(member.source_order, f"{member_name}.source_order")
        _require_bounded_non_empty_text(member.label, f"{member_name}.label")
        _validate_scope(member.chapter_scope, f"{member_name}.chapter_scope")
        _validate_scope(member.part_scope, f"{member_name}.part_scope")
        _validate_subreferences(member.subreferences, f"{member_name}.subreferences")
        if member.source_order != index:
            raise ValueError(f"{member_name}.source_order is not contiguous")
        expected_label = (
            value.numbers[index].number + value.numbers[index].suffix
        )
        if member.label != expected_label:
            raise ValueError(f"{member_name}.label does not match its number")
        if member.chapter_scope != value.chapter_scope:
            raise ValueError(f"{member_name}.chapter_scope differs from expression")
        if member.part_scope != value.part_scope:
            raise ValueError(f"{member_name}.part_scope differs from expression")
        if member.subreferences != value.subreferences:
            raise ValueError(f"{member_name}.subreferences differ from expression")


def _validate_numeric_interval_correspondence(
    numbers: tuple[SourceExpressionNumber, ...],
    intervals: tuple[SourceExpressionNumericInterval, ...],
    field_name: str,
) -> None:
    """Check each range against its parser-owned expanded member slice."""
    if not intervals:
        return
    labels = tuple(number.number + number.suffix for number in numbers)
    cursor = 0
    for index, interval in enumerate(intervals):
        expected = tuple(
            str(number)
            for number in range(interval.start_number, interval.end_number + 1)
        )
        start = interval.expanded_member_start_index
        end = start + len(expected)
        if start < cursor:
            raise ValueError(
                f"{field_name}[{index}] overlaps or reorders a prior interval"
            )
        if end > len(labels):
            raise ValueError(
                f"{field_name}[{index}] expanded member slice is out of bounds"
            )
        if labels[start:end] != expected:
            raise ValueError(
                f"{field_name}[{index}] does not match its indexed expanded "
                "number slice"
            )
        cursor = end


def _validate_renumber_consistency(
    *,
    form: SourceExpressionForm,
    span: tuple[int, int],
    numbers: tuple[SourceExpressionNumber, ...],
    renumber_targets: tuple[SourceExpressionNumber, ...],
    renumber_backref_subreferences: tuple[SourceExpressionSubReference, ...],
    renumber_base_span_end: int | None,
    field_name: str,
) -> None:
    """Validate renumber fields without granting them profile authority."""
    has_renumber_fields = bool(
        renumber_targets
        or renumber_backref_subreferences
        or renumber_base_span_end is not None
    )
    if has_renumber_fields and form is not SourceExpressionForm.RENUMBER:
        raise ValueError(f"{field_name} has renumber fields outside renumber form")
    if form is SourceExpressionForm.RENUMBER:
        if not renumber_targets:
            raise ValueError(f"{field_name} renumber form has no destination targets")
        if len(renumber_targets) != len(numbers):
            raise ValueError(
                f"{field_name} renumber source/destination cardinality differs"
            )
    if renumber_base_span_end is not None:
        _validate_span_containment(
            span,
            renumber_base_span_end,
            f"{field_name}.renumber_base_span",
        )
        if renumber_backref_subreferences:
            if renumber_base_span_end >= span[1]:
                raise ValueError(
                    f"{field_name}.renumber base span does not precede its backreference"
                )
        elif renumber_base_span_end != span[1]:
            raise ValueError(
                f"{field_name}.renumber base span is incomplete without a backreference"
            )
    elif renumber_backref_subreferences:
        raise ValueError(
            f"{field_name}.renumber backreference has no base span boundary"
        )


def _exact_profile_violations(
    record: SourceExpressionRecord,
    request: SourceExpressionPopulationRequest,
) -> tuple[str, ...]:
    """Return every exact-profile violation in stable semantic order."""
    violations: list[str] = []
    if record.action is not request.expected_action:
        violations.append(f"action={record.action.value}")
    if record.form is not SourceExpressionForm.SUFFIX:
        violations.append(f"form={record.form.value}")
    if record.numeric_intervals:
        violations.append("numeric intervals are not admitted")
    try:
        _validate_numeric_interval_correspondence(
            record.numbers,
            record.numeric_intervals,
            "expression numeric intervals",
        )
    except ValueError as error:
        violations.append(str(error))
    try:
        _validate_renumber_consistency(
            form=record.form,
            span=record.span,
            numbers=record.numbers,
            renumber_targets=record.renumber_targets,
            renumber_backref_subreferences=record.renumber_backref_subreferences,
            renumber_base_span_end=record.renumber_base_span_end,
            field_name="expression",
        )
    except ValueError as error:
        violations.append(str(error))
    if record.renumber_targets:
        violations.append("renumber targets are not admitted")
    if record.renumber_backref_subreferences:
        violations.append("renumber backreferences are not admitted")
    if record.renumber_base_span_end is not None:
        violations.append("renumber base span is not admitted")
    if record.chapter_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED:
        violations.append("chapter scope is not unspecified")
    if record.part_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED:
        violations.append("part scope is not unspecified")
    if record.subreferences:
        violations.append("subreferences are not admitted")
    if record.last_separator_is_conjunction is not (len(request.expected_labels) > 1):
        violations.append("conjunction marker does not match profile cardinality")
    labels = tuple(member.label for member in record.members)
    if labels != request.expected_labels:
        violations.append(f"labels={labels!r}")
    if len(set(labels)) != len(labels):
        violations.append("member labels are not source-distinct")
    if not record.witness_rule_id or record.span[1] <= record.span[0]:
        violations.append("source witness is missing")
    return tuple(violations)


def is_exact_source_expression_profile(
    record: SourceExpressionRecord,
    request: SourceExpressionPopulationRequest,
) -> bool:
    """Return whether a detached record exactly matches the opt-in profile.

    This is deliberately a pure, non-authorizing predicate.  It is the one
    profile gate shared by the recorder, population validation, and consumers;
    it never mutates a record or relies on a rendered/raw representation.
    """
    _require_exact(record, SourceExpressionRecord, "source expression profile record")
    _require_exact(request, SourceExpressionPopulationRequest, "source expression profile request")
    _validate_record(record, "source expression profile record")
    _validate_request(request)
    return not _exact_profile_violations(record, request)


def _validate_member_reference(
    member: SourceExpressionMemberReference,
    field_name: str,
) -> None:
    _require_exact(member, SourceExpressionMemberReference, field_name)
    _require_non_negative_int(member.source_order, f"{field_name}.source_order")
    _require_bounded_non_empty_text(member.label, f"{field_name}.label")
    _validate_scope(member.chapter_scope, f"{field_name}.chapter_scope")
    _validate_scope(member.part_scope, f"{field_name}.part_scope")
    _validate_subreferences(member.subreferences, f"{field_name}.subreferences")


def source_expression_member_root(
    member: SourceExpressionMemberReference,
) -> str:
    """Return the exact detached leaf for one source expression member."""
    _require_exact(member, SourceExpressionMemberReference, "source expression member")
    _validate_member_reference(member, "source expression member")
    return leaf_hash("lawvm.fi.source_expression_member.v1", _member_projection(member))


def _validate_terminal(value: SourceExpressionTerminal, field_name: str) -> None:
    _require_exact(value, SourceExpressionTerminal, field_name)
    _require_exact(value.code, SourceExpressionTerminalCode, f"{field_name}.code")
    _require_non_empty_text(value.detail, f"{field_name}.detail")
    if len(value.detail) > _MAX_TERMINAL_DETAIL_CHARS:
        raise ValueError(f"{field_name}.detail exceeds the bounded length")
    if value.action is not None:
        _require_exact(value.action, SourceVerb, f"{field_name}.action")
    if value.span is not None:
        _validate_interval(value.span, f"{field_name}.span")
    _require_exact(value.detail_truncated, bool, f"{field_name}.detail_truncated")
    if value.detail_truncated:
        if len(value.detail) != _MAX_TERMINAL_DETAIL_CHARS:
            raise ValueError(
                f"{field_name}.detail_truncated requires the full bounded prefix"
            )
        _validate_digest(value.detail_digest, f"{field_name}.detail_digest")
    elif value.detail_digest is not None:
        raise ValueError(f"{field_name} has an untruncated detail digest")
    _require_non_negative_int(value.overflow_count, f"{field_name}.overflow_count")
    if value.code in (
        SourceExpressionTerminalCode.TERMINAL_OVERFLOW,
        SourceExpressionTerminalCode.CARDINALITY_OVERFLOW,
    ):
        if value.action is not None or value.span is not None:
            raise ValueError(f"{field_name} overflow carries action/span")
        if value.overflow_count == 0:
            raise ValueError(f"{field_name} overflow has no omitted count")
        _validate_digest(value.overflow_digest, f"{field_name}.overflow_digest")
        if value.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW:
            if value.category is None:
                raise ValueError(f"{field_name} cardinality row has no category")
        elif value.category is not None:
            raise ValueError(f"{field_name} terminal overflow has a category")
    elif value.category is not None:
        raise ValueError(f"{field_name} ordinary terminal has a category")
    elif value.overflow_count or value.overflow_digest is not None:
        raise ValueError(f"{field_name} ordinary terminal carries overflow metadata")


def _validate_coverage(value: SourceExpressionCoverage) -> None:
    _require_exact(value, SourceExpressionCoverage, "population coverage")
    values = (value.total, value.owned, value.residual, value.benign, value.violation)
    for name, count in zip(
        ("total", "owned", "residual", "benign", "violation"),
        values,
        strict=True,
    ):
        _require_non_negative_int(count, f"coverage {name}")
    if value.total != 1:
        raise ValueError("bounded source-expression coverage denominator is one")
    if value.owned + value.residual + value.benign + value.violation != value.total:
        raise ValueError("source-expression coverage partition is not closed")


def _terminal_count(terminals: tuple[SourceExpressionTerminal, ...]) -> int:
    count = 0
    for terminal in terminals:
        count += (
            terminal.overflow_count
            if terminal.code
            in (
                SourceExpressionTerminalCode.TERMINAL_OVERFLOW,
                SourceExpressionTerminalCode.CARDINALITY_OVERFLOW,
            )
            else 1
        )
    return count


def _validate_population_structure(population: SourceExpressionPopulation) -> None:
    _require_exact(population, SourceExpressionPopulation, "source-expression population")
    _require_exact(population.request, SourceExpressionPopulationRequest, "population request")
    _validate_request(population.request)
    _require_exact(population.observed_actions, tuple, "observed actions")
    if len(population.observed_actions) > _MAX_RETAINED_ACTIONS:
        raise ValueError("observed actions exceed the bounded action count")
    for index, action in enumerate(population.observed_actions):
        _require_exact(action, SourceVerb, f"observed_actions[{index}]")
    _require_exact(population.observed_expressions, tuple, "observed expressions")
    _require_exact(population.expressions, tuple, "positive expressions")
    _require_exact(population.terminals, tuple, "population terminals")
    if len(population.observed_expressions) > _MAX_RETAINED_SECTIONS:
        raise ValueError("observed expressions exceed the bounded section count")
    if len(population.expressions) > _MAX_RETAINED_SECTIONS:
        raise ValueError("positive expressions exceed the bounded section count")
    if len(population.terminals) > _MAX_RETAINED_TERMINALS:
        raise ValueError("population terminals exceed the bounded terminal ledger")
    _require_exact(
        population.population_status,
        SourceExpressionPopulationStatus,
        "population status",
    )
    _validate_coverage(population.coverage)
    _require_exact(
        population.identity_status,
        SourceExpressionIdentityStatus,
        "population identity status",
    )
    for index, record in enumerate(population.observed_expressions):
        _validate_record(record, f"observed_expressions[{index}]")
    for index, record in enumerate(population.expressions):
        _validate_record(record, f"expressions[{index}]")
    for index, terminal in enumerate(population.terminals):
        _validate_terminal(terminal, f"terminals[{index}]")
    category_rows = tuple(
        terminal
        for terminal in population.terminals
        if terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
    )
    categories = tuple(terminal.category for terminal in category_rows)
    if len(category_rows) > _MAX_PRIORITY_CATEGORY_COUNT:
        raise ValueError("population has too many cardinality categories")
    if len(set(categories)) != len(categories):
        raise ValueError("population cardinality categories are not unique")
    terminal_overflow_indices = tuple(
        index
        for index, terminal in enumerate(population.terminals)
        if terminal.code is SourceExpressionTerminalCode.TERMINAL_OVERFLOW
    )
    if len(terminal_overflow_indices) > 1 or (
        terminal_overflow_indices
        and terminal_overflow_indices[0] != len(population.terminals) - 1
    ):
        raise ValueError("terminal overflow sentinel must occur once at the end")
    if terminal_overflow_indices:
        terminal_overflow_index = terminal_overflow_indices[0]
        if any(
            index > terminal_overflow_index
            and terminal.code is SourceExpressionTerminalCode.CARDINALITY_OVERFLOW
            for index, terminal in enumerate(population.terminals)
        ):
            raise ValueError("cardinality overflow must precede terminal overflow")
    if population.population_status is SourceExpressionPopulationStatus.SHAPE_MATCHED:
        if population.observed_actions != (population.request.expected_action,):
            raise ValueError(
                "shape-matched population must retain exactly the expected action"
            )
        if len(population.observed_expressions) != 1:
            raise ValueError("shape-matched population must retain exactly one expression")
        if population.terminals:
            raise ValueError("shape-matched population cannot carry terminals")
        if population.expressions != population.observed_expressions:
            raise ValueError(
                "shape-matched positive expressions must equal observed expressions"
            )
        if not is_exact_source_expression_profile(
            population.observed_expressions[0],
            population.request,
        ):
            raise ValueError(
                "shape-matched population does not satisfy the exact source-expression profile"
            )
        if population.observed_expressions[0].action is not population.observed_actions[0]:
            raise ValueError(
                "shape-matched sole expression action differs from observed action"
            )
        if population.coverage != SourceExpressionCoverage(1, 1, 0, 0, 0):
            raise ValueError("shape-matched population has non-owned coverage")
    else:
        if not population.terminals:
            raise ValueError("withheld population must retain a terminal")
        if population.expressions:
            raise ValueError("withheld population cannot expose positive expressions")
        if population.coverage != SourceExpressionCoverage(1, 0, 1, 0, 0):
            raise ValueError("withheld population has non-residual coverage")


def _validate_request(request: SourceExpressionPopulationRequest) -> None:
    """Revalidate a detached request without invoking its child constructor."""
    _require_exact(request.statute_id, str, "population request statute_id")
    _require_bounded_non_empty_text(request.statute_id, "population request statute_id")
    _require_exact(request.expected_action, SourceVerb, "population request action")
    _require_exact(request.expected_labels, tuple, "population request labels")
    if not request.expected_labels:
        raise ValueError("population request requires target labels")
    if len(request.expected_labels) > _MAX_REQUEST_LABELS:
        raise ValueError("population request labels exceed the bounded count")
    for index, label in enumerate(request.expected_labels):
        _require_bounded_non_empty_text(label, f"population request labels[{index}]")


def _scope_projection(scope: SourceExpressionScope) -> dict[str, JsonValue]:
    return {"kind": scope.kind.value, "value": scope.value}


def _number_projection(number: SourceExpressionNumber) -> dict[str, JsonValue]:
    return {"number": number.number, "suffix": number.suffix}


def _numeric_interval_projection(
    interval: SourceExpressionNumericInterval,
) -> dict[str, JsonValue]:
    return {
        "start_number": interval.start_number,
        "end_number": interval.end_number,
        "chapter_label": interval.chapter_label,
        "expanded_member_start_index": interval.expanded_member_start_index,
    }


def _subreference_projection(
    reference: SourceExpressionSubReference,
) -> dict[str, JsonValue]:
    return {
        "momentti": reference.momentti,
        "momentti_suffix": reference.momentti_suffix,
        "item": reference.item,
        "subitem": reference.subitem,
        "facet": reference.facet.value if reference.facet is not None else None,
        "special": reference.special,
        "dotted_coordinate": (
            list(reference.dotted_coordinate.parts)
            if reference.dotted_coordinate is not None
            else None
        ),
    }


def _member_projection(
    member: SourceExpressionMemberReference,
) -> dict[str, JsonValue]:
    return {
        "source_order": member.source_order,
        "label": member.label,
        "chapter_scope": _scope_projection(member.chapter_scope),
        "part_scope": _scope_projection(member.part_scope),
        "subreferences": [
            _subreference_projection(reference) for reference in member.subreferences
        ],
    }


def _record_projection(record: SourceExpressionRecord) -> dict[str, JsonValue]:
    return {
        "action": record.action.value,
        "form": record.form.value,
        "span": list(record.span),
        "witness_rule_id": record.witness_rule_id,
        "numbers": [_number_projection(number) for number in record.numbers],
        "numeric_intervals": [
            _numeric_interval_projection(interval)
            for interval in record.numeric_intervals
        ],
        "chapter_scope": _scope_projection(record.chapter_scope),
        "part_scope": _scope_projection(record.part_scope),
        "subreferences": [
            _subreference_projection(reference) for reference in record.subreferences
        ],
        "renumber_targets": [
            _number_projection(number) for number in record.renumber_targets
        ],
        "renumber_backref_subreferences": [
            _subreference_projection(reference)
            for reference in record.renumber_backref_subreferences
        ],
        "renumber_base_span_end": record.renumber_base_span_end,
        "last_separator_is_conjunction": record.last_separator_is_conjunction,
        "members": [_member_projection(member) for member in record.members],
    }


def _section_draft_projection(
    draft: SourceExpressionSectionDraft,
    action: SourceVerb,
) -> dict[str, JsonValue]:
    """Project every detached section fact for cardinality accounting."""
    return {
        "action": action.value,
        "form": draft.form.value,
        "span": list(draft.span),
        "witness_rule_id": draft.witness_rule_id,
        "numbers": [_number_projection(number) for number in draft.numbers],
        "numeric_intervals": [
            _numeric_interval_projection(interval)
            for interval in draft.numeric_intervals
        ],
        "chapter_scope": _scope_projection(draft.chapter_scope),
        "part_scope": _scope_projection(draft.part_scope),
        "subreferences": [
            _subreference_projection(reference)
            for reference in draft.subreferences
        ],
        "renumber_targets": [
            _number_projection(number) for number in draft.renumber_targets
        ],
        "renumber_backref_subreferences": [
            _subreference_projection(reference)
            for reference in draft.renumber_backref_subreferences
        ],
        "renumber_base_span_end": draft.renumber_base_span_end,
        "last_separator_is_conjunction": draft.last_separator_is_conjunction,
    }


def _terminal_projection(terminal: SourceExpressionTerminal) -> dict[str, JsonValue]:
    return {
        "code": terminal.code.value,
        "detail": terminal.detail,
        "action": terminal.action.value if terminal.action is not None else None,
        "span": list(terminal.span) if terminal.span is not None else None,
        "category": terminal.category,
        "detail_truncated": terminal.detail_truncated,
        "detail_digest": terminal.detail_digest,
        "overflow_count": terminal.overflow_count,
        "overflow_digest": terminal.overflow_digest,
    }


def _coverage_projection(coverage: SourceExpressionCoverage) -> dict[str, JsonValue]:
    return {
        "total": coverage.total,
        "owned": coverage.owned,
        "residual": coverage.residual,
        "benign": coverage.benign,
        "violation": coverage.violation,
    }


def _population_body(population: SourceExpressionPopulation) -> dict[str, JsonValue]:
    request = population.request
    overflow = population.terminal_overflow
    return {
        "schema": SOURCE_EXPRESSION_POPULATION_SCHEMA,
        "request": {
            "statute_id": request.statute_id,
            "expected_action": request.expected_action.value,
            "expected_labels": list(request.expected_labels),
        },
        "observed_actions": [action.value for action in population.observed_actions],
        "observed_expressions": [
            _record_projection(record) for record in population.observed_expressions
        ],
        "expressions": [
            _record_projection(record) for record in population.expressions
        ],
        "terminals": [_terminal_projection(terminal) for terminal in population.terminals],
        "terminal_count": population.terminal_count,
        "terminal_overflow": (
            _terminal_projection(overflow) if overflow is not None else None
        ),
        "population_status": population.population_status.value,
        "coverage": _coverage_projection(population.coverage),
        "identity_status": population.identity_status.value,
    }


def _compute_observation_root(population: SourceExpressionPopulation) -> str:
    return leaf_hash(_OBSERVATION_ROOT_DOMAIN, _population_body(population))


def validate_source_expression_population(
    population: SourceExpressionPopulation,
) -> None:
    """Validate nested carriers and the stored observation root.

    This is the public producer/consumer boundary check.  It deliberately
    revalidates every child before projecting any enum value or computing the
    root, so a stale or tampered frozen object fails with a typed structural
    error instead of an incidental ``AttributeError``.
    """
    _validate_population_structure(population)
    if population.population_status is SourceExpressionPopulationStatus.SHAPE_MATCHED:
        if not is_exact_source_expression_profile(
            population.expressions[0],
            population.request,
        ):
            raise ValueError(
                "shape-matched population does not satisfy the exact source-expression profile"
            )
    _validate_digest(population.observation_root, "source-expression observation root")
    expected_root = _compute_observation_root(population)
    if population.observation_root != expected_root:
        raise ValueError("source-expression observation root is stale or tampered")


def _new_terminal(
    code: SourceExpressionTerminalCode,
    detail: str,
    *,
    action: SourceVerb | None = None,
    span: tuple[int, int] | None = None,
    category: str | None = None,
    overflow_count: int = 0,
    overflow_digest: str | None = None,
) -> SourceExpressionTerminal:
    bounded, truncated, digest = _bounded_detail(detail)
    return SourceExpressionTerminal(
        code=code,
        detail=bounded,
        action=action,
        span=span,
        category=category,
        detail_truncated=truncated,
        detail_digest=digest,
        overflow_count=overflow_count,
        overflow_digest=overflow_digest,
    )


def _new_prefixed_terminal(
    code: SourceExpressionTerminalCode,
    prefix: str,
    detail: str,
) -> SourceExpressionTerminal:
    bounded, truncated, digest = _bounded_prefixed_detail(prefix, detail)
    return SourceExpressionTerminal(
        code=code,
        detail=bounded,
        detail_truncated=truncated,
        detail_digest=digest,
    )


class _TerminalAccumulator:
    """Bounded terminal ledger with keyed cardinality-category aggregation."""

    _RETAINED_PREFIX_LIMIT = _MAX_RETAINED_ORDINARY_TERMINALS

    def __init__(self) -> None:
        self._retained: list[SourceExpressionTerminal] = []
        self._priority: dict[str, "_PriorityCategoryAccumulator"] = {}
        self._omitted_count = 0
        self._seen_codes: set[SourceExpressionTerminalCode] = set()
        self._omitted_digest = hashlib.sha256()
        self._omitted_digest.update(
            b"lawvm:"
            + _TERMINAL_OVERFLOW_ROOT_DOMAIN.encode("utf-8")
            + b":stream\x00"
        )

    def clone(self) -> "_TerminalAccumulator":
        """Copy the ledger so finish can build a result transactionally."""
        clone = _TerminalAccumulator()
        clone._retained = list(self._retained)
        clone._priority = {
            category: accumulator.clone()
            for category, accumulator in self._priority.items()
        }
        clone._omitted_count = self._omitted_count
        clone._seen_codes = set(self._seen_codes)
        clone._omitted_digest = self._omitted_digest.copy()
        return clone

    def add(self, terminal: SourceExpressionTerminal) -> None:
        """Retain the bounded prefix or commit one omitted terminal in order."""
        _validate_terminal(terminal, "terminal accumulator row")
        self._seen_codes.add(terminal.code)
        if len(self._retained) < self._RETAINED_PREFIX_LIMIT:
            self._retained.append(terminal)
            return
        self._omit(terminal)

    def add_priority(self, terminal: SourceExpressionTerminal) -> None:
        """Aggregate a typed cardinality account by its explicit category."""
        _validate_terminal(terminal, "priority terminal accumulator row")
        if terminal.code is not SourceExpressionTerminalCode.CARDINALITY_OVERFLOW:
            raise ValueError("priority terminal must be a cardinality row")
        if terminal.category is None:
            raise ValueError("priority terminal has no category")
        self._seen_codes.add(terminal.code)
        accumulator = self._priority.get(terminal.category)
        if accumulator is None:
            accumulator = _PriorityCategoryAccumulator(terminal.category)
            self._priority[terminal.category] = accumulator
        accumulator.add(terminal)

    def _omit(self, terminal: SourceExpressionTerminal) -> None:
        self._omitted_count += 1
        payload = canonical_json_bytes(_terminal_projection(terminal))
        self._omitted_digest.update(len(payload).to_bytes(8, "big"))
        self._omitted_digest.update(payload)

    def contains_code(self, code: SourceExpressionTerminalCode) -> bool:
        """Return whether a code occurred, including in the omitted suffix."""
        return code in self._seen_codes

    def is_empty(self) -> bool:
        """Return whether no ordinary, priority, or omitted terminal was retained."""
        return (
            not self._retained
            and not self._priority
            and self._omitted_count == 0
        )

    def snapshot(self) -> tuple[SourceExpressionTerminal, ...]:
        """Close the bounded view with one row per category and any suffix."""
        priority = tuple(
            self._priority[category].terminal()
            for category in sorted(self._priority)
        )
        retained = (*self._retained, *priority)
        if not self._omitted_count:
            return retained
        sentinel = _new_terminal(
            SourceExpressionTerminalCode.TERMINAL_OVERFLOW,
            f"terminal overflow; omitted_count={self._omitted_count}",
            overflow_count=self._omitted_count,
            overflow_digest="sha256:" + self._omitted_digest.hexdigest(),
        )
        return (*retained, sentinel)


class _PriorityCategoryAccumulator:
    """Aggregate repeated cardinality reports without losing source order."""

    def __init__(self, category: str) -> None:
        _require_bounded_non_empty_text(category, "priority category")
        self._category = category
        self._report_count = 0
        self._overflow_count = 0
        self._first_terminal: SourceExpressionTerminal | None = None
        self._digest = hashlib.sha256()
        self._digest.update(
            b"lawvm:"
            + _TERMINAL_CATEGORY_ROOT_DOMAIN.encode("utf-8")
            + b":"
            + category.encode("utf-8")
            + b"\x00"
        )

    def clone(self) -> "_PriorityCategoryAccumulator":
        clone = _PriorityCategoryAccumulator(self._category)
        clone._report_count = self._report_count
        clone._overflow_count = self._overflow_count
        clone._first_terminal = self._first_terminal
        clone._digest = self._digest.copy()
        return clone

    def add(self, terminal: SourceExpressionTerminal) -> None:
        payload = canonical_json_bytes(_terminal_projection(terminal))
        self._report_count += 1
        self._overflow_count += terminal.overflow_count
        if self._first_terminal is None:
            self._first_terminal = terminal
        self._digest.update(len(payload).to_bytes(8, "big"))
        self._digest.update(payload)

    def terminal(self) -> SourceExpressionTerminal:
        if self._report_count == 1 and self._first_terminal is not None:
            first = self._first_terminal
            return SourceExpressionTerminal(
                code=first.code,
                detail=first.detail,
                action=first.action,
                span=first.span,
                category=first.category,
                detail_truncated=first.detail_truncated,
                detail_digest=first.detail_digest,
                overflow_count=self._overflow_count,
                overflow_digest="sha256:" + self._digest.hexdigest(),
            )
        detail = (
            f"category={self._category};"
            f"report_count={self._report_count};"
            f"omitted_count={self._overflow_count}"
        )
        return _new_terminal(
            SourceExpressionTerminalCode.CARDINALITY_OVERFLOW,
            detail,
            category=self._category,
            overflow_count=self._overflow_count,
            overflow_digest="sha256:" + self._digest.hexdigest(),
        )


class _CardinalityAccumulator:
    """Keep a bounded prefix and commit omitted input in source order."""

    def __init__(self, category: str, limit: int) -> None:
        _require_non_empty_text(category, "cardinality category")
        self._category = category
        self._limit = limit
        self._retained_count = 0
        self._omitted_count = 0
        self._digest = hashlib.sha256()
        self._digest.update(
            b"lawvm:"
            + _TERMINAL_OVERFLOW_ROOT_DOMAIN.encode("utf-8")
            + b":"
            + category.encode("utf-8")
            + b"\x00"
        )

    @property
    def total_count(self) -> int:
        return self._retained_count + self._omitted_count

    @property
    def has_omitted(self) -> bool:
        """Return whether any input was committed beyond the retained prefix."""
        return self._omitted_count > 0

    def clone(self) -> "_CardinalityAccumulator":
        """Copy counters and digest state for a transactional finish."""
        clone = _CardinalityAccumulator(self._category, self._limit)
        clone._retained_count = self._retained_count
        clone._omitted_count = self._omitted_count
        clone._digest = self._digest.copy()
        return clone

    def retain_or_commit(self, value: JsonValue) -> bool:
        if self._retained_count < self._limit:
            self._retained_count += 1
            return True
        self._omitted_count += 1
        payload = canonical_json_bytes(value)
        self._digest.update(len(payload).to_bytes(8, "big"))
        self._digest.update(payload)
        return False

    def terminal(self) -> SourceExpressionTerminal | None:
        if not self._omitted_count:
            return None
        return _new_terminal(
            SourceExpressionTerminalCode.CARDINALITY_OVERFLOW,
            (
                f"category={self._category};"
                f"retained_prefix={self._retained_count};"
                f"omitted_count={self._omitted_count}"
            ),
            category=self._category,
            overflow_count=self._omitted_count,
            overflow_digest="sha256:" + self._digest.hexdigest(),
        )


class SourceExpressionPopulationRecorder:
    """Mutable call-local recorder that freezes into a population.

    Event methods record bounded parser facts without consulting a profile.
    An explicit caller request may be supplied at construction, or a producer-
    derived profile may be bound once before ``finish``.  Close still runs the
    existing one-action/one-expression, residual, and surface-conservation
    checks; binding a request only proposes a profile.
    """

    def __init__(
        self,
        request: SourceExpressionPopulationRequest | None = None,
    ) -> None:
        if request is not None:
            _require_exact(
                request,
                SourceExpressionPopulationRequest,
                "recorder request",
            )
            _validate_request(request)
        self._request = request
        self._sections: list[_RecordedSection] = []
        self._actions: list[SourceVerb] = []
        self._terminals = _TerminalAccumulator()
        self._section_cardinality = _CardinalityAccumulator(
            "source_sections",
            _MAX_RETAINED_SECTIONS,
        )
        self._action_cardinality = _CardinalityAccumulator(
            "verb_groups",
            _MAX_RETAINED_ACTIONS,
        )
        self._residual_cardinality = _CardinalityAccumulator(
            "residual_kinds",
            _MAX_RETAINED_RESIDUAL_KINDS,
        )
        self._closed = False

    def _ensure_open(self) -> None:
        if self._closed:
            raise ValueError("source-expression recorder is closed")

    def bind_profile_request(
        self,
        request: SourceExpressionPopulationRequest,
    ) -> None:
        """Bind the sole profile proposal before the close transaction."""
        self._ensure_open()
        if self._request is not None:
            raise ValueError("source-expression recorder profile is already bound")
        _require_exact(
            request,
            SourceExpressionPopulationRequest,
            "recorder request",
        )
        _validate_request(request)
        self._request = request

    def unique_whole_clause_member_labels(
        self,
        *,
        statute_id: str,
    ) -> tuple[str, ...] | None:
        """Return ordered labels when retained events admit one whole-clause proposal.

        Unique footing requires one retained action, one retained expression,
        nonempty member labels, and no residual or cardinality-overflow
        population already recorded.  The source identifier must also fit the
        request carrier before a proposal can be bound.  Returning labels does
        not prove the profile matches; ``finish`` still runs every existing
        close check.
        """
        self._ensure_open()
        _require_exact(statute_id, str, "parser statute_id")
        if not statute_id or len(statute_id) > _MAX_LABEL_CHARS:
            return None
        if not self._terminals.is_empty():
            return None
        if (
            self._section_cardinality.has_omitted
            or self._action_cardinality.has_omitted
            or self._residual_cardinality.has_omitted
        ):
            return None
        if self._section_cardinality.total_count != 1 or len(self._sections) != 1:
            return None
        if self._action_cardinality.total_count != 1 or len(self._actions) != 1:
            return None
        labels = tuple(
            number.number + number.suffix
            for number in self._sections[0].draft.numbers
        )
        if not labels:
            return None
        if len(labels) > _MAX_REQUEST_LABELS:
            return None
        return labels

    def record_verb_group(self, action: SourceVerb) -> None:
        """Record one grammar verb before its target list is emitted."""
        self._ensure_open()
        _require_exact(action, SourceVerb, "recorded verb group action")
        if self._action_cardinality.retain_or_commit(action.value):
            self._actions.append(action)

    def record_section(
        self,
        draft: SourceExpressionSectionDraft,
        *,
        action: SourceVerb,
    ) -> None:
        """Record one ``ParsedSection`` without retaining the parser object."""
        self._ensure_open()
        _require_exact(draft, SourceExpressionSectionDraft, "recorded section draft")
        _validate_section_draft(draft, "recorded section draft")
        _require_exact(action, SourceVerb, "recorded section action")
        if self._section_cardinality.retain_or_commit(
            _section_draft_projection(draft, action)
        ):
            self._sections.append(_RecordedSection(draft=draft, action=action))

    def record_terminal(
        self,
        code: SourceExpressionTerminalCode,
        detail: str,
        *,
        action: SourceVerb | None = None,
        span: tuple[int, int] | None = None,
    ) -> None:
        self._ensure_open()
        _require_exact(code, SourceExpressionTerminalCode, "recorded terminal code")
        if action is not None:
            _require_exact(action, SourceVerb, "recorded terminal action")
        if span is not None:
            _validate_interval(span, "recorded terminal span")
        self._terminals.add(
            _new_terminal(code, detail, action=action, span=span)
        )

    def record_cardinality_overflow(self, detail: str) -> None:
        """Withhold one bounded parser shape as a typed overflow account."""
        self._ensure_open()
        terminal = _new_terminal(
            SourceExpressionTerminalCode.CARDINALITY_OVERFLOW,
            detail,
            category=_DETACHED_SHAPE_CATEGORY,
            overflow_count=1,
            overflow_digest=_terminal_detail_digest((detail,)),
        )
        self._terminals.add_priority(terminal)

    def record_parser_decline(self, detail: str) -> None:
        """Retain a grammar-facade decline as a typed terminal."""
        self.record_terminal(SourceExpressionTerminalCode.PARSER_DECLINED, detail)

    def record_non_profile_continuation(
        self,
        detail: str,
        *,
        action: SourceVerb | None = None,
        span: tuple[int, int] | None = None,
    ) -> None:
        """Retain a typed continuation consumed outside the exact profile."""
        self.record_terminal(
            SourceExpressionTerminalCode.NON_PROFILE_CONTINUATION_CONSUMED,
            detail,
            action=action,
            span=span,
        )

    def finish(
        self,
        *,
        parser_lane: str,
        statute_id: str,
        surface_clause: SurfaceClause,
        parse_error: str | None = None,
        residual_kinds: tuple[str, ...] = (),
    ) -> SourceExpressionPopulation:
        """Close all parser facts exactly once into detached evidence."""
        self._ensure_open()
        if self._request is None:
            raise ValueError(
                "source-expression recorder has no bound profile request"
            )
        self._closed = True
        return self._finish_transaction(
            parser_lane=parser_lane,
            statute_id=statute_id,
            surface_clause=surface_clause,
            parse_error=parse_error,
            residual_kinds=residual_kinds,
        )

    def _finish_transaction(
        self,
        *,
        parser_lane: str,
        statute_id: str,
        surface_clause: SurfaceClause,
        parse_error: str | None,
        residual_kinds: tuple[str, ...],
    ) -> SourceExpressionPopulation:
        """Build a result using only cloned ledgers; callers close the recorder."""
        _require_bounded_non_empty_text(parser_lane, "parser lane")
        _require_bounded_non_empty_text(statute_id, "parser statute_id")
        _require_exact(surface_clause, SurfaceClause, "parser surface clause")
        if parse_error is not None:
            _require_exact(parse_error, str, "parser error")
        _require_exact(residual_kinds, tuple, "parser residual kinds")
        request = self._request
        if type(request) is not SourceExpressionPopulationRequest:
            raise ValueError(
                "source-expression recorder has no bound profile request"
            )
        terminals = self._terminals.clone()
        residual_cardinality = self._residual_cardinality.clone()
        if statute_id != request.statute_id:
            terminals.add(
                _new_terminal(
                    SourceExpressionTerminalCode.SOURCE_REQUEST_MISMATCH,
                    (
                        f"request_statute_id={request.statute_id!r};"
                        f" parse_statute_id={statute_id!r}"
                    ),
                )
            )
        if parse_error is not None:
            terminals.add(
                _new_prefixed_terminal(
                    SourceExpressionTerminalCode.PARSER_RESULT_ERROR,
                    "parse_error=",
                    parse_error,
                )
            )
        if residual_kinds:
            for residual_kind in residual_kinds:
                if type(residual_kind) is not str:
                    residual_terminal = _new_terminal(
                        SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL,
                        "residual_kind_type=" + type(residual_kind).__name__,
                    )
                elif not residual_kind:
                    residual_terminal = _new_terminal(
                        SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL,
                        "residual_kind=<empty>",
                    )
                else:
                    residual_terminal = _new_prefixed_terminal(
                        SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL,
                        "residual_kind=",
                        residual_kind,
                    )
                if residual_cardinality.retain_or_commit(
                    _terminal_projection(residual_terminal)
                ):
                    terminals.add(residual_terminal)
            residual_overflow = residual_cardinality.terminal()
            if residual_overflow is not None:
                terminals.add_priority(residual_overflow)
        if parser_lane != "grammar_owned" and not terminals.contains_code(
            SourceExpressionTerminalCode.PARSER_DECLINED
        ):
            terminals.add(
                _new_terminal(
                    SourceExpressionTerminalCode.PARSER_DECLINED,
                    f"parser_lane={parser_lane}",
                )
            )
        if not self._sections:
            terminals.add(
                _new_terminal(
                    SourceExpressionTerminalCode.NO_EXPRESSION,
                    "no ParsedSection reached the requested emitter",
                )
            )
        if self._action_cardinality.total_count != 1:
            terminals.add(
                _new_terminal(
                    SourceExpressionTerminalCode.MULTIPLE_VERB_GROUPS,
                    f"verb_group_count={self._action_cardinality.total_count}",
                )
            )
        if self._section_cardinality.total_count != 1:
            terminals.add(
                _new_terminal(
                    SourceExpressionTerminalCode.MULTIPLE_EXPRESSIONS,
                    f"expression_count={self._section_cardinality.total_count}",
                )
            )

        for cardinality in (
            self._action_cardinality,
            self._section_cardinality,
        ):
            overflow = cardinality.terminal()
            if overflow is not None:
                terminals.add_priority(overflow)

        if len(self._actions) == 1 and self._actions[0] is not request.expected_action:
            terminals.add(
                _new_terminal(
                    SourceExpressionTerminalCode.UNSUPPORTED_ACTION,
                    f"action={self._actions[0].value}",
                    action=self._actions[0],
                )
            )
        for recorded in self._sections:
            _validate_request_shape(recorded, request, terminals)
        if (
            parser_lane == "grammar_owned"
            and self._section_cardinality.total_count == 1
            and len(self._sections) == 1
            and not _surface_profile_conservation_holds(
                surface_clause,
                request=request,
                recorded=self._sections[0],
            )
        ):
            terminals.add(
                _new_terminal(
                    SourceExpressionTerminalCode.NON_PROFILE_SURFACE_OUTPUT,
                    (
                        "grammar-owned SurfaceClause is not exactly one "
                        "whole-section exact REPLACE profile"
                    ),
                )
            )

        observed_expressions = tuple(
            _record_to_expression(record) for record in self._sections
        )
        terminal_snapshot = terminals.snapshot()
        status = (
            SourceExpressionPopulationStatus.SHAPE_MATCHED
            if not terminal_snapshot
            else SourceExpressionPopulationStatus.WITHHELD
        )
        expressions = (
            observed_expressions
            if status is SourceExpressionPopulationStatus.SHAPE_MATCHED
            else ()
        )
        result = SourceExpressionPopulation(
            request=request,
            observed_actions=tuple(self._actions),
            observed_expressions=observed_expressions,
            expressions=expressions,
            terminals=terminal_snapshot,
            population_status=status,
            coverage=SourceExpressionCoverage(
                total=1,
                owned=int(status is SourceExpressionPopulationStatus.SHAPE_MATCHED),
                residual=int(status is SourceExpressionPopulationStatus.WITHHELD),
                benign=0,
                violation=0,
            ),
        )
        return result


def _surface_profile_conservation_holds(
    surface_clause: SurfaceClause,
    *,
    request: SourceExpressionPopulationRequest,
    recorded: _RecordedSection,
) -> bool:
    """Falsify hidden surface output without retaining or rebuilding it.

    The source-expression emitter remains the owner of the detached draft.  This
    check only compares that draft with the complete, transient grammar-owned
    surface result before the recorder closes; it never derives an expression
    from source text or from a later compatibility representation.
    """
    from lawvm.finland.johtolause.surface_model import (
        SurfaceTargetRef,
        TargetKind,
        VerbKind,
    )

    if len(surface_clause.verb_groups) != 1:
        return False
    if surface_clause.meta_clauses or surface_clause.text_amend_clauses:
        return False
    if surface_clause.target_version_bindings:
        return False

    group = surface_clause.verb_groups[0]
    if not isinstance(group.verb, VerbKind):
        return False
    group_action = group.verb
    try:
        expected_action = VerbKind.from_code(request.expected_action)
    except (TypeError, ValueError):
        return False
    if group_action is not expected_action or recorded.action is not request.expected_action:
        return False

    draft = recorded.draft
    labels = tuple(number.number + number.suffix for number in draft.numbers)
    if labels != request.expected_labels or len(group.nodes) != len(labels):
        return False

    for node, label in zip(group.nodes, labels, strict=True):
        if type(node) is not SurfaceTargetRef or node.kind is not TargetKind.SECTION:
            return False
        if node.label != label:
            return False
        if node.chapter != (draft.chapter_scope.value or ""):
            return False
        if node.part != (draft.part_scope.value or ""):
            return False
        if node.notes or node.is_exception:
            return False
        if (
            node.move_clause_target_unit_kind is not None
            or node.renumber_dest
            or node.renumber_dest_chapter
            or node.renumber_dest_part
        ):
            return False
        if any(
            sub_ref.momentti
            or sub_ref.momentti_suffix
            or sub_ref.item
            or sub_ref.subitem
            or sub_ref.facet is not None
            or sub_ref.special
            or sub_ref.dotted_coordinate is not None
            for sub_ref in node.sub_refs
        ):
            return False
        witness = node.witness
        if (
            witness is None
            or witness.rule_id != draft.witness_rule_id
            or witness.source_span != draft.span
        ):
            return False
    return True


def _record_to_expression(recorded: _RecordedSection) -> SourceExpressionRecord:
    draft = recorded.draft
    members = tuple(
        SourceExpressionMemberReference(
            source_order=index,
            label=number.number + number.suffix,
            chapter_scope=draft.chapter_scope,
            part_scope=draft.part_scope,
            subreferences=draft.subreferences,
        )
        for index, number in enumerate(draft.numbers)
    )
    return SourceExpressionRecord(
        action=recorded.action,
        form=draft.form,
        span=draft.span,
        witness_rule_id=draft.witness_rule_id,
        numbers=draft.numbers,
        numeric_intervals=draft.numeric_intervals,
        chapter_scope=draft.chapter_scope,
        part_scope=draft.part_scope,
        subreferences=draft.subreferences,
        renumber_targets=draft.renumber_targets,
        renumber_backref_subreferences=draft.renumber_backref_subreferences,
        renumber_base_span_end=draft.renumber_base_span_end,
        last_separator_is_conjunction=draft.last_separator_is_conjunction,
        members=members,
    )


def _validate_request_shape(
    recorded: _RecordedSection,
    request: SourceExpressionPopulationRequest,
    terminals: _TerminalAccumulator,
) -> None:
    draft = recorded.draft
    action = recorded.action
    expression = _record_to_expression(recorded)
    if not is_exact_source_expression_profile(expression, request):
        violations = _exact_profile_violations(expression, request)
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.UNSUPPORTED_TARGET_SHAPE,
                "exact source-expression profile rejected: " + "; ".join(violations),
                action=action,
                span=draft.span,
            )
        )
    if action is not request.expected_action:
        return
    if draft.form is not SourceExpressionForm.SUFFIX:
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.UNSUPPORTED_SECTION_FORM,
                f"form={draft.form.value}",
                action=action,
                span=draft.span,
            )
        )
    if (
        draft.chapter_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
        or draft.part_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
    ):
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.UNSUPPORTED_SCOPE,
                "section expression carries chapter or part scope",
                action=action,
                span=draft.span,
            )
        )
    if draft.subreferences:
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.UNSUPPORTED_SUBREFERENCE,
                "exact whole-section profile received subreferences",
                action=action,
                span=draft.span,
            )
        )
    if not draft.witness_rule_id or draft.span[1] <= draft.span[0]:
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.SOURCE_WITNESS_MISSING,
                "section expression has no non-empty parser witness",
                action=action,
                span=draft.span,
            )
        )
    if len(draft.numbers) != len(request.expected_labels):
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS,
                (
                    f"expected_member_count={len(request.expected_labels)};"
                    f" observed_member_count={len(draft.numbers)}"
                ),
                action=action,
                span=draft.span,
            )
        )
        return
    labels = tuple(number.number + number.suffix for number in draft.numbers)
    if labels != request.expected_labels:
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS,
                f"observed_labels={labels!r}",
                action=action,
                span=draft.span,
            )
        )
    if len(set(labels)) != len(labels):
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS,
                "duplicate target labels have no source discriminator",
                action=action,
                span=draft.span,
            )
        )
    if len(labels) > 1 and not draft.last_separator_is_conjunction:
        terminals.add(
            _new_terminal(
                SourceExpressionTerminalCode.NON_CONJUNCTIVE_FANOUT,
                "multi-member section expression is not conjunction-bound",
                action=action,
                span=draft.span,
            )
        )
