"""Total request-free eligibility over the accepted parser denominator.

The classifier consumes only detached facts from the accepted process
receiving join.  It does not consume a source-expression request, inspect raw
text, call the parser, or activate any downstream route.

Relations (the sibling checker reconstructs each independently):

E1. Every retained expression, retained residual carrier, and omitted
    expression/residual population reaches exactly one of the five terminal
    species.  Residual multiplicity and overflow omitted counts are conserved.
E2. Exact whole-section replacement is the closed typed profile: ``MUUTTAA``,
    suffix-form section labels, no interval/scope/subreference/renumber or
    continuation facts, distinct labels, and conjunction iff cardinality is
    greater than one.
E3. Only an eligible expression derives a producer-owned source subject.  The
    subject binds the parser source, denominator and receiving roots, actual
    affecting/affected works, and the exact profile.
E4. Typed facts that establish another family are outside-domain; missing
    parser/selection facts are unavailable; inconsistent exact-profile facts
    are contradicted; malformed boundary facts are invalid.
E5. Counts and the eligibility root are constructor-derived.  Action overflow
    is preserved separately because actions are account metadata, not
    denominator units.

All carriers are internal and non-authorizing.  ``legacy_fallback_allowed`` is
a declarative later-cutover disposition only; nothing in this module changes
ordinary execution.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, assert_never, final

from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorOverflow,
    SourceExpressionOverflowCategory,
    SourceExpressionResidualKind,
    SourceExpressionResidualUnit,
    SourceExpressionUnit,
    expression_unit_identity,
    overflow_identity,
    residual_unit_identity,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionScope,
    SourceExpressionScopeKind,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorSelectionDisposition,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash


FINLAND_EXACT_WHOLE_SECTION_REPLACE_PROFILE_ID = (
    "lawvm.fi.exact_whole_section_replace_eligibility_profile.v1"
)
FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_SCHEMA = (
    "lawvm.fi.parser_denominator_eligibility.v1"
)
FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_PRODUCER_ID = (
    "lawvm.finland.parser_denominator_eligibility.classifier.v1"
)
_PROFILE_DOMAIN = "fi.parser_denominator_eligibility.profile.v1"
_SUBJECT_DOMAIN = "fi.parser_denominator_eligibility.source_subject.v1"
_TERMINAL_DOMAIN = "fi.parser_denominator_eligibility.terminal.v1"
_ACCOUNT_DOMAIN = "fi.parser_denominator_eligibility.account.v1"
_HEX_DIGITS = frozenset("0123456789abcdef")


@final
class FinlandEligibilityUnitKind(Enum):
    """Closed denominator unit species classified by this producer."""

    EXPRESSION = "expression"
    RESIDUAL = "residual"
    EXPRESSION_OVERFLOW = "expression_overflow"
    RESIDUAL_OVERFLOW = "residual_overflow"


@final
class FinlandExactWholeSectionReplaceOutsideReason(Enum):
    """Typed facts that establish a different construction family."""

    ACTION_OUTSIDE_REPLACE = "action_outside_replace"
    FORM_OUTSIDE_SUFFIX_SECTION = "form_outside_suffix_section"
    NUMERIC_INTERVAL = "numeric_interval"
    SCOPED_SECTION = "scoped_section"
    SECTION_SUBREFERENCE = "section_subreference"
    RENUMBER = "renumber"
    NON_PROFILE_CONTINUATION = "non_profile_continuation"
    NON_SECTION_TARGET = "non_section_target"


@final
class FinlandExactWholeSectionReplaceUnavailableReason(Enum):
    """Missing facts that cannot establish either eligibility or exclusion."""

    SELECTION_WITHHELD = "selection_withheld"
    SELECTION_UNAVAILABLE = "selection_unavailable"
    MEMBER_LABELS_UNAVAILABLE = "member_labels_unavailable"
    PARSER_RESIDUAL = "parser_residual"
    EXPRESSION_OVERFLOW = "expression_overflow"
    RESIDUAL_OVERFLOW = "residual_overflow"


@final
class FinlandExactWholeSectionReplaceContradictionReason(Enum):
    """Individually typed exact-profile facts that cannot hold together."""

    DUPLICATE_MEMBER_LABEL = "duplicate_member_label"
    CONJUNCTION_CARDINALITY = "conjunction_cardinality"


@final
class FinlandExactWholeSectionReplaceInvalidReason(Enum):
    """Malformed typed-boundary facts that cannot be classified semantically."""

    EXPRESSION_FACTS = "expression_facts"
    RESIDUAL_FACTS = "residual_facts"
    OVERFLOW_FACTS = "overflow_facts"


def _require_text(value: str, field_name: str, *, maximum: int = 400) -> None:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if not value:
        raise ValueError(f"{field_name} must be non-empty text")
    if len(value) > maximum:
        raise ValueError(f"{field_name} must be at most {maximum} characters")


def _require_received_work_id(value: str, field_name: str) -> None:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if not value:
        raise ValueError(f"{field_name} must be non-empty text")


def _require_root(value: str, field_name: str) -> None:
    if (
        type(value) is not str
        or len(value) != 71
        or not value.startswith("sha256:")
        or any(character not in _HEX_DIGITS for character in value[7:])
    ):
        raise ValueError(f"{field_name} must be a sha256 root")


def _require_source_hash(value: str, field_name: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(character not in _HEX_DIGITS for character in value)
    ):
        raise ValueError(f"{field_name} must be a lowercase sha256 digest")


def _require_count(value: int, field_name: str, *, positive: bool = False) -> None:
    if type(value) is not int or value < (1 if positive else 0):
        qualifier = "positive" if positive else "non-negative"
        raise ValueError(f"{field_name} must be an exact {qualifier} int")


def _require_source_order(value: int | None, field_name: str) -> None:
    if value is not None:
        _require_count(value, field_name)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandExactWholeSectionReplaceProfile:
    """The exact producer-owned profile derived from one eligible expression."""

    target_labels: tuple[str, ...]
    last_separator_is_conjunction: bool
    profile_root: str = field(init=False)

    profile_id: ClassVar[str] = FINLAND_EXACT_WHOLE_SECTION_REPLACE_PROFILE_ID
    action: ClassVar[SourceVerb] = SourceVerb.MUUTTAA
    form: ClassVar[SourceExpressionForm] = SourceExpressionForm.SUFFIX
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.target_labels) is not tuple or not self.target_labels:
            raise ValueError("exact profile target_labels must be a non-empty tuple")
        for index, label in enumerate(self.target_labels):
            _require_text(label, f"exact profile target_labels[{index}]")
        if len(set(self.target_labels)) != len(self.target_labels):
            raise ValueError("exact profile target labels must be distinct")
        if type(self.last_separator_is_conjunction) is not bool:
            raise TypeError("exact profile conjunction fact must be exactly bool")
        if self.last_separator_is_conjunction is not (len(self.target_labels) > 1):
            raise ValueError("exact profile conjunction fact disagrees with cardinality")
        object.__setattr__(
            self,
            "profile_root",
            leaf_hash(
                _PROFILE_DOMAIN,
                {
                    "profile_id": self.profile_id,
                    "action": self.action.value,
                    "form": self.form.value,
                    "target_labels": list(self.target_labels),
                    "numeric_intervals": False,
                    "chapter_scope": False,
                    "part_scope": False,
                    "subreferences": False,
                    "renumber": False,
                    "sentinel_continuation": False,
                    "last_separator_is_conjunction": (
                        self.last_separator_is_conjunction
                    ),
                },
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandExactWholeSectionReplaceSourceSubject:
    """Internal producer-owned subject for one eligible denominator unit."""

    affecting_work_id: str
    affected_work_id: str
    parser_input_source_hash: str
    denominator_account_root: str
    receiving_relation_root: str
    expression_unit_root: str
    profile: FinlandExactWholeSectionReplaceProfile
    subject_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_received_work_id(
            self.affecting_work_id,
            "source subject affecting_work_id",
        )
        _require_received_work_id(
            self.affected_work_id,
            "source subject affected_work_id",
        )
        _require_source_hash(
            self.parser_input_source_hash,
            "source subject parser_input_source_hash",
        )
        _require_root(
            self.denominator_account_root,
            "source subject denominator_account_root",
        )
        _require_root(
            self.receiving_relation_root,
            "source subject receiving_relation_root",
        )
        _require_root(
            self.expression_unit_root,
            "source subject expression_unit_root",
        )
        if type(self.profile) is not FinlandExactWholeSectionReplaceProfile:
            raise TypeError("source subject profile must be exactly typed")
        object.__setattr__(
            self,
            "subject_root",
            leaf_hash(
                _SUBJECT_DOMAIN,
                {
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "parser_input_source_hash": self.parser_input_source_hash,
                    "denominator_account_root": self.denominator_account_root,
                    "receiving_relation_root": self.receiving_relation_root,
                    "expression_unit_root": self.expression_unit_root,
                    "profile_root": self.profile.profile_root,
                },
            ),
        )


def _terminal_projection(
    *,
    disposition: str,
    source_unit_root: str,
    unit_kind: FinlandEligibilityUnitKind,
    unit_count: int,
    reason: str,
    subject_root: str | None,
) -> dict[str, JsonValue]:
    return {
        "schema": FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_SCHEMA,
        "disposition": disposition,
        "source_unit_root": source_unit_root,
        "unit_kind": unit_kind.value,
        "unit_count": unit_count,
        "reason": reason,
        "subject_root": subject_root,
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EligibleExactWholeSectionReplace:
    """One exact-profile expression and its non-authorizing source subject."""

    source_unit_root: str
    source_order: int
    subject: FinlandExactWholeSectionReplaceSourceSubject
    terminal_root: str = field(init=False)

    unit_kind: ClassVar[FinlandEligibilityUnitKind] = (
        FinlandEligibilityUnitKind.EXPRESSION
    )
    unit_count: ClassVar[int] = 1
    reason: ClassVar[str] = "exact_profile"
    legacy_fallback_allowed: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_root(self.source_unit_root, "eligible source_unit_root")
        _require_count(self.source_order, "eligible source_order")
        if type(self.subject) is not FinlandExactWholeSectionReplaceSourceSubject:
            raise TypeError("eligible subject must be exactly typed")
        if self.subject.expression_unit_root != self.source_unit_root:
            raise ValueError("eligible subject does not bind its expression unit")
        object.__setattr__(
            self,
            "terminal_root",
            leaf_hash(
                _TERMINAL_DOMAIN,
                _terminal_projection(
                    disposition="eligible",
                    source_unit_root=self.source_unit_root,
                    unit_kind=self.unit_kind,
                    unit_count=self.unit_count,
                    reason=self.reason,
                    subject_root=self.subject.subject_root,
                ),
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OutsideExactWholeSectionReplaceFamily:
    """One unit whose typed facts establish another construction family."""

    source_unit_root: str
    unit_kind: FinlandEligibilityUnitKind
    source_order: int | None
    unit_count: int
    reason: FinlandExactWholeSectionReplaceOutsideReason
    terminal_root: str = field(init=False)

    legacy_fallback_allowed: ClassVar[bool] = True
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_root(self.source_unit_root, "outside source_unit_root")
        if type(self.unit_kind) is not FinlandEligibilityUnitKind:
            raise TypeError("outside unit_kind must be exactly typed")
        _require_source_order(self.source_order, "outside source_order")
        _require_count(self.unit_count, "outside unit_count", positive=True)
        if type(self.reason) is not FinlandExactWholeSectionReplaceOutsideReason:
            raise TypeError("outside reason must be exactly typed")
        object.__setattr__(
            self,
            "terminal_root",
            leaf_hash(
                _TERMINAL_DOMAIN,
                _terminal_projection(
                    disposition="outside",
                    source_unit_root=self.source_unit_root,
                    unit_kind=self.unit_kind,
                    unit_count=self.unit_count,
                    reason=self.reason.value,
                    subject_root=None,
                ),
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactWholeSectionReplaceEligibilityUnavailable:
    """One potentially in-family unit whose required facts are unavailable."""

    source_unit_root: str
    unit_kind: FinlandEligibilityUnitKind
    source_order: int | None
    unit_count: int
    reason: FinlandExactWholeSectionReplaceUnavailableReason
    terminal_root: str = field(init=False)

    legacy_fallback_allowed: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_root(self.source_unit_root, "unavailable source_unit_root")
        if type(self.unit_kind) is not FinlandEligibilityUnitKind:
            raise TypeError("unavailable unit_kind must be exactly typed")
        _require_source_order(self.source_order, "unavailable source_order")
        _require_count(self.unit_count, "unavailable unit_count", positive=True)
        if (
            type(self.reason)
            is not FinlandExactWholeSectionReplaceUnavailableReason
        ):
            raise TypeError("unavailable reason must be exactly typed")
        object.__setattr__(
            self,
            "terminal_root",
            leaf_hash(
                _TERMINAL_DOMAIN,
                _terminal_projection(
                    disposition="unavailable",
                    source_unit_root=self.source_unit_root,
                    unit_kind=self.unit_kind,
                    unit_count=self.unit_count,
                    reason=self.reason.value,
                    subject_root=None,
                ),
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactWholeSectionReplaceEligibilityContradicted:
    """One in-family expression whose exact-profile facts contradict."""

    source_unit_root: str
    unit_kind: FinlandEligibilityUnitKind
    source_order: int | None
    unit_count: int
    reason: FinlandExactWholeSectionReplaceContradictionReason
    terminal_root: str = field(init=False)

    legacy_fallback_allowed: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_root(self.source_unit_root, "contradicted source_unit_root")
        if type(self.unit_kind) is not FinlandEligibilityUnitKind:
            raise TypeError("contradicted unit_kind must be exactly typed")
        _require_source_order(self.source_order, "contradicted source_order")
        _require_count(self.unit_count, "contradicted unit_count", positive=True)
        if (
            type(self.reason)
            is not FinlandExactWholeSectionReplaceContradictionReason
        ):
            raise TypeError("contradicted reason must be exactly typed")
        object.__setattr__(
            self,
            "terminal_root",
            leaf_hash(
                _TERMINAL_DOMAIN,
                _terminal_projection(
                    disposition="contradicted",
                    source_unit_root=self.source_unit_root,
                    unit_kind=self.unit_kind,
                    unit_count=self.unit_count,
                    reason=self.reason.value,
                    subject_root=None,
                ),
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactWholeSectionReplaceEligibilityInvalid:
    """One malformed denominator boundary unit, conservatively non-fallback."""

    source_unit_root: str
    unit_kind: FinlandEligibilityUnitKind
    source_order: int | None
    unit_count: int
    reason: FinlandExactWholeSectionReplaceInvalidReason
    terminal_root: str = field(init=False)

    legacy_fallback_allowed: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_root(self.source_unit_root, "invalid source_unit_root")
        if type(self.unit_kind) is not FinlandEligibilityUnitKind:
            raise TypeError("invalid unit_kind must be exactly typed")
        _require_source_order(self.source_order, "invalid source_order")
        _require_count(self.unit_count, "invalid unit_count", positive=True)
        if type(self.reason) is not FinlandExactWholeSectionReplaceInvalidReason:
            raise TypeError("invalid reason must be exactly typed")
        object.__setattr__(
            self,
            "terminal_root",
            leaf_hash(
                _TERMINAL_DOMAIN,
                _terminal_projection(
                    disposition="invalid",
                    source_unit_root=self.source_unit_root,
                    unit_kind=self.unit_kind,
                    unit_count=self.unit_count,
                    reason=self.reason.value,
                    subject_root=None,
                ),
            ),
        )


type FinlandExactWholeSectionReplaceEligibilityTerminal = (
    EligibleExactWholeSectionReplace
    | OutsideExactWholeSectionReplaceFamily
    | ExactWholeSectionReplaceEligibilityUnavailable
    | ExactWholeSectionReplaceEligibilityContradicted
    | ExactWholeSectionReplaceEligibilityInvalid
)


def _terminal_count(
    terminal: FinlandExactWholeSectionReplaceEligibilityTerminal,
) -> int:
    if type(terminal) is EligibleExactWholeSectionReplace:
        return terminal.unit_count
    if type(terminal) in (
        OutsideExactWholeSectionReplaceFamily,
        ExactWholeSectionReplaceEligibilityUnavailable,
        ExactWholeSectionReplaceEligibilityContradicted,
        ExactWholeSectionReplaceEligibilityInvalid,
    ):
        return terminal.unit_count
    raise TypeError("eligibility terminal is outside the closed union")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandExactWholeSectionReplaceEligibilityAccount:
    """Closed five-way account over one accepted denominator population."""

    denominator_account_root: str
    receiving_relation_root: str
    selection_disposition: FinlandParserDenominatorSelectionDisposition
    affecting_work_id: str
    affected_work_id: str
    terminals: tuple[FinlandExactWholeSectionReplaceEligibilityTerminal, ...]
    source_action_overflows: tuple[SourceExpressionDenominatorOverflow, ...]
    denominator_unit_count: int = field(init=False)
    eligible_count: int = field(init=False)
    outside_count: int = field(init=False)
    unavailable_count: int = field(init=False)
    contradicted_count: int = field(init=False)
    invalid_count: int = field(init=False)
    subject_count: int = field(init=False)
    account_root: str = field(init=False)

    producer_id: ClassVar[str] = (
        FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_PRODUCER_ID
    )
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_root(
            self.denominator_account_root,
            "eligibility denominator_account_root",
        )
        _require_root(
            self.receiving_relation_root,
            "eligibility receiving_relation_root",
        )
        if (
            type(self.selection_disposition)
            is not FinlandParserDenominatorSelectionDisposition
        ):
            raise TypeError("eligibility selection disposition must be exactly typed")
        _require_received_work_id(
            self.affecting_work_id,
            "eligibility affecting_work_id",
        )
        _require_received_work_id(
            self.affected_work_id,
            "eligibility affected_work_id",
        )
        if type(self.terminals) is not tuple:
            raise TypeError("eligibility terminals must be exactly tuple")
        terminal_types = (
            EligibleExactWholeSectionReplace,
            OutsideExactWholeSectionReplaceFamily,
            ExactWholeSectionReplaceEligibilityUnavailable,
            ExactWholeSectionReplaceEligibilityContradicted,
            ExactWholeSectionReplaceEligibilityInvalid,
        )
        for index, terminal in enumerate(self.terminals):
            if type(terminal) not in terminal_types:
                raise TypeError(
                    f"eligibility terminals[{index}] is outside the closed union"
                )
        if type(self.source_action_overflows) is not tuple:
            raise TypeError("eligibility action overflows must be exactly tuple")
        for index, overflow in enumerate(self.source_action_overflows):
            if type(overflow) is not SourceExpressionDenominatorOverflow:
                raise TypeError(
                    f"eligibility action overflows[{index}] must be exactly typed"
                )
            if overflow.category is not SourceExpressionOverflowCategory.ACTIONS:
                raise ValueError("eligibility action overflow has another category")

        def count_species(species: type[object]) -> int:
            return sum(
                _terminal_count(terminal)
                for terminal in self.terminals
                if type(terminal) is species
            )

        eligible_count = count_species(EligibleExactWholeSectionReplace)
        outside_count = count_species(OutsideExactWholeSectionReplaceFamily)
        unavailable_count = count_species(
            ExactWholeSectionReplaceEligibilityUnavailable
        )
        contradicted_count = count_species(
            ExactWholeSectionReplaceEligibilityContradicted
        )
        invalid_count = count_species(
            ExactWholeSectionReplaceEligibilityInvalid
        )
        denominator_unit_count = sum(
            _terminal_count(terminal) for terminal in self.terminals
        )
        subject_count = sum(
            type(terminal) is EligibleExactWholeSectionReplace
            for terminal in self.terminals
        )
        object.__setattr__(
            self, "denominator_unit_count", denominator_unit_count
        )
        object.__setattr__(self, "eligible_count", eligible_count)
        object.__setattr__(self, "outside_count", outside_count)
        object.__setattr__(self, "unavailable_count", unavailable_count)
        object.__setattr__(self, "contradicted_count", contradicted_count)
        object.__setattr__(self, "invalid_count", invalid_count)
        object.__setattr__(self, "subject_count", subject_count)
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                _ACCOUNT_DOMAIN,
                {
                    "schema": FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_SCHEMA,
                    "producer_id": self.producer_id,
                    "denominator_account_root": self.denominator_account_root,
                    "receiving_relation_root": self.receiving_relation_root,
                    "selection_disposition": self.selection_disposition.value,
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "terminal_roots": sorted(
                        terminal.terminal_root for terminal in self.terminals
                    ),
                    "source_action_overflow_roots": sorted(
                        overflow.root for overflow in self.source_action_overflows
                    ),
                    "denominator_unit_count": denominator_unit_count,
                    "eligible_count": eligible_count,
                    "outside_count": outside_count,
                    "unavailable_count": unavailable_count,
                    "contradicted_count": contradicted_count,
                    "invalid_count": invalid_count,
                    "subject_count": subject_count,
                },
            ),
        )


def _outside_expression_reason(
    unit: SourceExpressionUnit,
) -> FinlandExactWholeSectionReplaceOutsideReason | None:
    draft = unit.draft
    if unit.action is not SourceVerb.MUUTTAA:
        return (
            FinlandExactWholeSectionReplaceOutsideReason
            .ACTION_OUTSIDE_REPLACE
        )
    if draft.form is not SourceExpressionForm.SUFFIX:
        return (
            FinlandExactWholeSectionReplaceOutsideReason
            .FORM_OUTSIDE_SUFFIX_SECTION
        )
    if draft.numeric_intervals:
        return FinlandExactWholeSectionReplaceOutsideReason.NUMERIC_INTERVAL
    if (
        draft.chapter_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
        or draft.part_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
    ):
        return FinlandExactWholeSectionReplaceOutsideReason.SCOPED_SECTION
    if draft.subreferences:
        return FinlandExactWholeSectionReplaceOutsideReason.SECTION_SUBREFERENCE
    if (
        draft.renumber_targets
        or draft.renumber_backref_subreferences
        or draft.renumber_base_span_end is not None
    ):
        return FinlandExactWholeSectionReplaceOutsideReason.RENUMBER
    if unit.sentinel_continuation_span is not None:
        return (
            FinlandExactWholeSectionReplaceOutsideReason
            .NON_PROFILE_CONTINUATION
        )
    return None


def _expression_labels(unit: SourceExpressionUnit) -> tuple[str, ...] | None:
    numbers = unit.draft.numbers
    if type(numbers) is not tuple:
        return None
    labels: list[str] = []
    for number in numbers:
        if (
            type(number) is not SourceExpressionNumber
            or type(number.number) is not str
            or not number.number
            or type(number.suffix) is not str
        ):
            return None
        labels.append(number.number + number.suffix)
    return tuple(labels)


def _expression_facts_are_valid(unit: SourceExpressionUnit) -> bool:
    if type(unit) is not SourceExpressionUnit:
        return False
    try:
        rebuilt = expression_unit_identity(
            source_hash=unit.source_hash,
            action=unit.action,
            draft=unit.draft,
            sentinel_continuation_span=unit.sentinel_continuation_span,
        )
    except (TypeError, ValueError):
        return False
    draft = unit.draft
    return (
        rebuilt == unit.root
        and type(unit.source_order) is int
        and unit.source_order >= 0
        and type(draft.witness_rule_id) is str
        and bool(draft.witness_rule_id)
        and type(draft.chapter_scope) is SourceExpressionScope
        and type(draft.part_scope) is SourceExpressionScope
        and type(draft.last_separator_is_conjunction) is bool
        and _expression_labels(unit) is not None
    )


def _classify_expression(
    unit: SourceExpressionUnit,
    *,
    denominator: SourceExpressionDenominatorAccount,
    receiving_relation_root: str,
    selection_disposition: FinlandParserDenominatorSelectionDisposition,
    affecting_work_id: str,
    affected_work_id: str,
) -> FinlandExactWholeSectionReplaceEligibilityTerminal:
    if not _expression_facts_are_valid(unit):
        return ExactWholeSectionReplaceEligibilityInvalid(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=(
                unit.source_order
                if type(unit.source_order) is int and unit.source_order >= 0
                else None
            ),
            unit_count=1,
            reason=FinlandExactWholeSectionReplaceInvalidReason.EXPRESSION_FACTS,
        )
    outside_reason = _outside_expression_reason(unit)
    if outside_reason is not None:
        return OutsideExactWholeSectionReplaceFamily(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=outside_reason,
        )
    labels = _expression_labels(unit)
    if labels is None:
        return ExactWholeSectionReplaceEligibilityInvalid(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=FinlandExactWholeSectionReplaceInvalidReason.EXPRESSION_FACTS,
        )
    if not labels:
        return ExactWholeSectionReplaceEligibilityUnavailable(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=(
                FinlandExactWholeSectionReplaceUnavailableReason
                .MEMBER_LABELS_UNAVAILABLE
            ),
        )
    if len(set(labels)) != len(labels):
        return ExactWholeSectionReplaceEligibilityContradicted(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=(
                FinlandExactWholeSectionReplaceContradictionReason
                .DUPLICATE_MEMBER_LABEL
            ),
        )
    if unit.draft.last_separator_is_conjunction is not (len(labels) > 1):
        return ExactWholeSectionReplaceEligibilityContradicted(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=(
                FinlandExactWholeSectionReplaceContradictionReason
                .CONJUNCTION_CARDINALITY
            ),
        )
    if (
        selection_disposition
        is FinlandParserDenominatorSelectionDisposition.WITHHELD
    ):
        return ExactWholeSectionReplaceEligibilityUnavailable(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=(
                FinlandExactWholeSectionReplaceUnavailableReason
                .SELECTION_WITHHELD
            ),
        )
    if (
        selection_disposition
        is FinlandParserDenominatorSelectionDisposition.UNAVAILABLE
    ):
        return ExactWholeSectionReplaceEligibilityUnavailable(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=(
                FinlandExactWholeSectionReplaceUnavailableReason
                .SELECTION_UNAVAILABLE
            ),
        )
    if (
        selection_disposition
        is not FinlandParserDenominatorSelectionDisposition.SELECTED
    ):
        raise TypeError("selection disposition is outside the closed union")
    profile = FinlandExactWholeSectionReplaceProfile(
        target_labels=labels,
        last_separator_is_conjunction=(
            unit.draft.last_separator_is_conjunction
        ),
    )
    subject = FinlandExactWholeSectionReplaceSourceSubject(
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        parser_input_source_hash=denominator.source_hash,
        denominator_account_root=denominator.account_root,
        receiving_relation_root=receiving_relation_root,
        expression_unit_root=unit.root,
        profile=profile,
    )
    return EligibleExactWholeSectionReplace(
        source_unit_root=unit.root,
        source_order=unit.source_order,
        subject=subject,
    )


def _residual_facts_are_valid(unit: SourceExpressionResidualUnit) -> bool:
    if type(unit) is not SourceExpressionResidualUnit:
        return False
    try:
        rebuilt = residual_unit_identity(
            source_hash=unit.source_hash,
            kind=unit.kind,
            action=unit.action,
            span=unit.span,
            detail_digest=unit.detail_digest,
            multiplicity=unit.multiplicity,
        )
    except (TypeError, ValueError):
        return False
    return (
        rebuilt == unit.root
        and type(unit.first_source_order) is int
        and unit.first_source_order >= 0
        and type(unit.multiplicity) is int
        and unit.multiplicity > 0
    )


def _classify_residual(
    unit: SourceExpressionResidualUnit,
) -> FinlandExactWholeSectionReplaceEligibilityTerminal:
    if not _residual_facts_are_valid(unit):
        return ExactWholeSectionReplaceEligibilityInvalid(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.RESIDUAL,
            source_order=(
                unit.first_source_order
                if type(unit.first_source_order) is int
                and unit.first_source_order >= 0
                else None
            ),
            unit_count=(
                unit.multiplicity
                if type(unit.multiplicity) is int and unit.multiplicity > 0
                else 1
            ),
            reason=FinlandExactWholeSectionReplaceInvalidReason.RESIDUAL_FACTS,
        )
    if (
        unit.kind is SourceExpressionResidualKind.NON_SECTION_TARGET
        and unit.action is not None
    ):
        return OutsideExactWholeSectionReplaceFamily(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.RESIDUAL,
            source_order=unit.first_source_order,
            unit_count=unit.multiplicity,
            reason=(
                FinlandExactWholeSectionReplaceOutsideReason.NON_SECTION_TARGET
            ),
        )
    if unit.action is not None and unit.action is not SourceVerb.MUUTTAA:
        return OutsideExactWholeSectionReplaceFamily(
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.RESIDUAL,
            source_order=unit.first_source_order,
            unit_count=unit.multiplicity,
            reason=(
                FinlandExactWholeSectionReplaceOutsideReason
                .ACTION_OUTSIDE_REPLACE
            ),
        )
    return ExactWholeSectionReplaceEligibilityUnavailable(
        source_unit_root=unit.root,
        unit_kind=FinlandEligibilityUnitKind.RESIDUAL,
        source_order=unit.first_source_order,
        unit_count=unit.multiplicity,
        reason=FinlandExactWholeSectionReplaceUnavailableReason.PARSER_RESIDUAL,
    )


def _overflow_facts_are_valid(
    overflow: SourceExpressionDenominatorOverflow,
) -> bool:
    if type(overflow) is not SourceExpressionDenominatorOverflow:
        return False
    try:
        rebuilt = overflow_identity(
            source_hash=overflow.source_hash,
            category=overflow.category,
            omitted_count=overflow.omitted_count,
            omitted_digest=overflow.omitted_digest,
        )
    except (TypeError, ValueError):
        return False
    return rebuilt == overflow.root


def _classify_overflow(
    overflow: SourceExpressionDenominatorOverflow,
) -> ExactWholeSectionReplaceEligibilityUnavailable | ExactWholeSectionReplaceEligibilityInvalid:
    if overflow.category is SourceExpressionOverflowCategory.EXPRESSIONS:
        unit_kind = FinlandEligibilityUnitKind.EXPRESSION_OVERFLOW
        unavailable_reason = (
            FinlandExactWholeSectionReplaceUnavailableReason.EXPRESSION_OVERFLOW
        )
    elif overflow.category is SourceExpressionOverflowCategory.RESIDUALS:
        unit_kind = FinlandEligibilityUnitKind.RESIDUAL_OVERFLOW
        unavailable_reason = (
            FinlandExactWholeSectionReplaceUnavailableReason.RESIDUAL_OVERFLOW
        )
    else:
        raise TypeError("action overflow is not a denominator unit")
    if not _overflow_facts_are_valid(overflow):
        return ExactWholeSectionReplaceEligibilityInvalid(
            source_unit_root=overflow.root,
            unit_kind=unit_kind,
            source_order=None,
            unit_count=(
                overflow.omitted_count
                if type(overflow.omitted_count) is int
                and overflow.omitted_count > 0
                else 1
            ),
            reason=FinlandExactWholeSectionReplaceInvalidReason.OVERFLOW_FACTS,
        )
    return ExactWholeSectionReplaceEligibilityUnavailable(
        source_unit_root=overflow.root,
        unit_kind=unit_kind,
        source_order=None,
        unit_count=overflow.omitted_count,
        reason=unavailable_reason,
    )


def classify_finland_parser_denominator_eligibility(
    denominator: SourceExpressionDenominatorAccount,
    *,
    receiving_relation_root: str,
    selection_disposition: FinlandParserDenominatorSelectionDisposition,
    affecting_work_id: str,
    affected_work_id: str,
) -> FinlandExactWholeSectionReplaceEligibilityAccount:
    """Classify every unit of one accepted request-free denominator."""

    if type(denominator) is not SourceExpressionDenominatorAccount:
        raise TypeError("eligibility denominator must be exactly typed")
    _require_root(receiving_relation_root, "eligibility receiving_relation_root")
    if (
        type(selection_disposition)
        is not FinlandParserDenominatorSelectionDisposition
    ):
        raise TypeError("eligibility selection disposition must be exactly typed")
    _require_received_work_id(
        affecting_work_id,
        "eligibility affecting_work_id",
    )
    _require_received_work_id(
        affected_work_id,
        "eligibility affected_work_id",
    )
    retained_units = sorted(
        (*denominator.expressions, *denominator.residuals),
        key=lambda unit: (
            unit.source_order
            if type(unit) is SourceExpressionUnit
            else unit.first_source_order
        ),
    )
    terminals: list[FinlandExactWholeSectionReplaceEligibilityTerminal] = []
    for unit in retained_units:
        if type(unit) is SourceExpressionUnit:
            terminals.append(
                _classify_expression(
                    unit,
                    denominator=denominator,
                    receiving_relation_root=receiving_relation_root,
                    selection_disposition=selection_disposition,
                    affecting_work_id=affecting_work_id,
                    affected_work_id=affected_work_id,
                )
            )
        elif type(unit) is SourceExpressionResidualUnit:
            terminals.append(_classify_residual(unit))
        else:
            assert_never(unit)
    action_overflows: list[SourceExpressionDenominatorOverflow] = []
    for overflow in denominator.overflows:
        if overflow.category is SourceExpressionOverflowCategory.ACTIONS:
            action_overflows.append(overflow)
        else:
            terminals.append(_classify_overflow(overflow))
    return FinlandExactWholeSectionReplaceEligibilityAccount(
        denominator_account_root=denominator.account_root,
        receiving_relation_root=receiving_relation_root,
        selection_disposition=selection_disposition,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        terminals=tuple(terminals),
        source_action_overflows=tuple(action_overflows),
    )
