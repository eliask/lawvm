"""Independent check of request-free parser-denominator eligibility.

The checker reconstructs the classification, the source subjects, and the
eligibility roots this module's own producer commits — the profile, subject,
terminal and account roots — from detached typed facts.  It does not call the
classifier, parser, denominator producer/checker, receiving producer/checker,
process pipeline, or any eligibility constructor.  Independent source and
dependency review carries that non-reentry prerequisite; runtime tripwires are
supplementary observations only.

It is NOT a standalone validator of upstream commitments.  It takes the
accepted denominator as a premise and does not reconstruct the denominator,
unit or overflow roots.  A candidate account reconstructed against a
denominator whose own roots are inconsistent can therefore agree here.  The
maintained process closes that gap upstream: eligibility is reached only
through a receiving agreement, which requires the denominator checker's
agreement bound to the parser input.  Admitting arbitrary detached
denominator claims would be a wider obligation than this checker discharges,
and would need its own independently implemented input admission — calling
the upstream producer's own helpers from here would not be that, because it
would re-enter the producer this checker must stay outside of.
"""

from dataclasses import dataclass, field
from enum import Enum
import hashlib
import json
from typing import ClassVar, assert_never, final

from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorOverflow,
    SourceExpressionOverflowCategory,
    SourceExpressionResidualKind,
    SourceExpressionResidualUnit,
    SourceExpressionUnit,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionNumber,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSectionDraft,
)
from lawvm.finland.parser_denominator_eligibility import (
    FINLAND_EXACT_WHOLE_SECTION_REPLACE_PROFILE_ID,
    FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_PRODUCER_ID,
    FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_SCHEMA,
    EligibleExactWholeSectionReplace,
    ExactWholeSectionReplaceEligibilityContradicted,
    ExactWholeSectionReplaceEligibilityInvalid,
    ExactWholeSectionReplaceEligibilityUnavailable,
    FinlandEligibilityUnitKind,
    FinlandExactWholeSectionReplaceContradictionReason,
    FinlandExactWholeSectionReplaceEligibilityAccount,
    FinlandExactWholeSectionReplaceInvalidReason,
    FinlandExactWholeSectionReplaceOutsideReason,
    FinlandExactWholeSectionReplaceProfile,
    FinlandExactWholeSectionReplaceSourceSubject,
    FinlandExactWholeSectionReplaceUnavailableReason,
    OutsideExactWholeSectionReplaceFamily,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorSelectionDisposition,
)
from lawvm.finland.source_verb import SourceVerb


FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_CHECKER_ID = (
    "lawvm.finland.parser_denominator_eligibility_checker.v1"
)
_PROFILE_DOMAIN = "fi.parser_denominator_eligibility.profile.v1"
_SUBJECT_DOMAIN = "fi.parser_denominator_eligibility.source_subject.v1"
_TERMINAL_DOMAIN = "fi.parser_denominator_eligibility.terminal.v1"
_ACCOUNT_DOMAIN = "fi.parser_denominator_eligibility.account.v1"
_GUARD_COUNT = 5


@final
class FinlandParserDenominatorEligibilityDisagreementCode(Enum):
    """Closed failure families for eligibility reconstruction."""

    ACCOUNT_SPECIES = "account_species"
    AUTHORITY_CONSTANT = "authority_constant"
    INPUT_BINDING = "input_binding"
    TERMINAL_POPULATION = "terminal_population"
    SOURCE_SUBJECT = "source_subject"
    CONSERVATION = "conservation"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorEligibilityFinding:
    """One eligibility relation that did not reconstruct."""

    code: FinlandParserDenominatorEligibilityDisagreementCode
    path: str
    detail: str

    def __post_init__(self) -> None:
        if (
            type(self.code)
            is not FinlandParserDenominatorEligibilityDisagreementCode
        ):
            raise TypeError("eligibility finding code must be exactly typed")
        if type(self.path) is not str or not self.path:
            raise ValueError("eligibility finding path must be non-empty text")
        if (
            type(self.detail) is not str
            or not self.detail
            or len(self.detail) > 400
        ):
            raise ValueError("eligibility finding detail must be bounded text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorEligibilityAgreement:
    """All five eligibility relations reconstructed; evidence only."""

    account: FinlandExactWholeSectionReplaceEligibilityAccount
    account_root: str = field(init=False)
    denominator_unit_count: int = field(init=False)
    subject_count: int = field(init=False)

    checker_id: ClassVar[str] = (
        FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_CHECKER_ID
    )
    guard_count: ClassVar[int] = _GUARD_COUNT
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            type(self.account)
            is not FinlandExactWholeSectionReplaceEligibilityAccount
        ):
            raise TypeError("eligibility agreement account must be exactly typed")
        object.__setattr__(self, "account_root", self.account.account_root)
        object.__setattr__(
            self,
            "denominator_unit_count",
            self.account.denominator_unit_count,
        )
        object.__setattr__(self, "subject_count", self.account.subject_count)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorEligibilityDisagreement:
    """At least one eligibility relation failed reconstruction."""

    account: FinlandExactWholeSectionReplaceEligibilityAccount | None
    findings: tuple[FinlandParserDenominatorEligibilityFinding, ...]

    checker_id: ClassVar[str] = (
        FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_CHECKER_ID
    )
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.account is not None and (
            type(self.account)
            is not FinlandExactWholeSectionReplaceEligibilityAccount
        ):
            raise TypeError(
                "eligibility disagreement account must be exactly typed or None"
            )
        if type(self.findings) is not tuple or not self.findings:
            raise ValueError("eligibility disagreement needs at least one finding")
        for index, finding in enumerate(self.findings):
            if type(finding) is not FinlandParserDenominatorEligibilityFinding:
                raise TypeError(
                    f"eligibility disagreement findings[{index}] is not typed"
                )


type FinlandParserDenominatorEligibilityResult = (
    FinlandParserDenominatorEligibilityAgreement
    | FinlandParserDenominatorEligibilityDisagreement
)


@final
@dataclass(slots=True)
class FinlandParserDenominatorEligibilityObserver:
    """The one transport for eligibility observations out of the process.

    Eligibility evidence must never share an append target with an ordinary
    process sink, because a shared list would carry a checker result into an
    operation or failure stream.  Being a different type from a sink is not
    enough to establish that: a wrapper around a list still hands out a list.
    So this observer holds **no mutable sequence at all**.  Its retained
    sequence is a tuple, and :meth:`record` REBINDS it rather than mutating
    it, so a caller that reads the field and passes it to a sink hands over
    an inert snapshot that this observer will never write to again.  Snapshots
    and copied observers may share immutable history; none of them can receive
    a later observation.  There is no exclusion list to extend whenever a sink
    is added.

    The maintained process records the result of its eligibility checker
    here.  :meth:`record` admits only the exact agreement and disagreement
    carrier species; it does not authenticate checker provenance.  Sequential
    recordings produce immutable snapshots.
    """

    _observed: tuple[FinlandParserDenominatorEligibilityResult, ...] = field(
        init=False,
        default=(),
    )

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def record(
        self,
        result: FinlandParserDenominatorEligibilityResult,
    ) -> None:
        """Retain one checked eligibility result."""

        if type(result) not in (
            FinlandParserDenominatorEligibilityAgreement,
            FinlandParserDenominatorEligibilityDisagreement,
        ):
            raise TypeError(
                "eligibility observer records only checked eligibility results"
            )
        self._observed = (*self._observed, result)

    @property
    def observed(
        self,
    ) -> tuple[FinlandParserDenominatorEligibilityResult, ...]:
        """The results retained so far, as an immutable snapshot."""

        return self._observed


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ExpectedTerminal:
    disposition: str
    source_unit_root: str
    unit_kind: FinlandEligibilityUnitKind
    source_order: int | None
    unit_count: int
    reason: str
    labels: tuple[str, ...] | None
    conjunction: bool | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ActualTerminal:
    """One candidate terminal read back as named semantic fields."""

    disposition: str
    source_unit_root: str
    unit_kind: FinlandEligibilityUnitKind
    source_order: int | None
    unit_count: int
    reason: str

    def agrees_with(self, expected: _ExpectedTerminal) -> bool:
        return (
            self.disposition == expected.disposition
            and self.source_unit_root == expected.source_unit_root
            and self.unit_kind is expected.unit_kind
            and self.source_order == expected.source_order
            and self.unit_count == expected.unit_count
            and self.reason == expected.reason
        )


def _finding(
    code: FinlandParserDenominatorEligibilityDisagreementCode,
    path: str,
    detail: str,
) -> FinlandParserDenominatorEligibilityFinding:
    return FinlandParserDenominatorEligibilityFinding(
        code=code,
        path=path,
        detail=detail[:400],
    )


def _canonical_bytes(value: object) -> bytes:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    escaped = "".join(
        f"\\u{ord(character):04x}"
        if 0x80 <= ord(character) <= 0xFFFF
        else character
        for character in encoded
    )
    return escaped.encode("utf-8")


def _leaf_hash(domain: str, value: object) -> str:
    digest = hashlib.sha256()
    digest.update(b"lawvm:" + domain.encode("utf-8") + b"\x00")
    digest.update(_canonical_bytes(value))
    return "sha256:" + digest.hexdigest()


def _terminal_projection(expected: _ExpectedTerminal, subject_root: str | None) -> dict[str, object]:
    return {
        "schema": FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_SCHEMA,
        "disposition": expected.disposition,
        "source_unit_root": expected.source_unit_root,
        "unit_kind": expected.unit_kind.value,
        "unit_count": expected.unit_count,
        "reason": expected.reason,
        "subject_root": subject_root,
    }


def _expression_labels(unit: SourceExpressionUnit) -> tuple[str, ...] | None:
    draft = unit.draft
    if type(draft) is not SourceExpressionSectionDraft:
        return None
    if type(draft.numbers) is not tuple:
        return None
    labels: list[str] = []
    for number in draft.numbers:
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
    if (
        type(unit) is not SourceExpressionUnit
        or type(unit.source_order) is not int
        or unit.source_order < 0
        or type(unit.action) is not SourceVerb
        or type(unit.draft) is not SourceExpressionSectionDraft
    ):
        return False
    draft = unit.draft
    tuple_fields = (
        draft.numbers,
        draft.numeric_intervals,
        draft.subreferences,
        draft.renumber_targets,
        draft.renumber_backref_subreferences,
    )
    return (
        all(type(value) is tuple for value in tuple_fields)
        and type(draft.form) is SourceExpressionForm
        and type(draft.span) is tuple
        and len(draft.span) == 2
        and all(type(coordinate) is int for coordinate in draft.span)
        and 0 <= draft.span[0] < draft.span[1]
        and type(draft.witness_rule_id) is str
        and bool(draft.witness_rule_id)
        and type(draft.chapter_scope) is SourceExpressionScope
        and type(draft.part_scope) is SourceExpressionScope
        and type(draft.chapter_scope.kind) is SourceExpressionScopeKind
        and type(draft.part_scope.kind) is SourceExpressionScopeKind
        and type(draft.last_separator_is_conjunction) is bool
        and _expression_labels(unit) is not None
    )


def _expected_expression(
    unit: SourceExpressionUnit,
    selection_disposition: FinlandParserDenominatorSelectionDisposition,
) -> _ExpectedTerminal:
    if not _expression_facts_are_valid(unit):
        return _ExpectedTerminal(
            disposition="invalid",
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=(
                unit.source_order
                if type(unit.source_order) is int and unit.source_order >= 0
                else None
            ),
            unit_count=1,
            reason=(
                FinlandExactWholeSectionReplaceInvalidReason
                .EXPRESSION_FACTS.value
            ),
            labels=None,
            conjunction=None,
        )
    draft = unit.draft
    outside_reason: FinlandExactWholeSectionReplaceOutsideReason | None = None
    if unit.action is not SourceVerb.MUUTTAA:
        outside_reason = (
            FinlandExactWholeSectionReplaceOutsideReason
            .ACTION_OUTSIDE_REPLACE
        )
    elif draft.form is not SourceExpressionForm.SUFFIX:
        outside_reason = (
            FinlandExactWholeSectionReplaceOutsideReason
            .FORM_OUTSIDE_SUFFIX_SECTION
        )
    elif draft.numeric_intervals:
        outside_reason = (
            FinlandExactWholeSectionReplaceOutsideReason.NUMERIC_INTERVAL
        )
    elif (
        draft.chapter_scope.kind
        is not SourceExpressionScopeKind.UNSPECIFIED
        or draft.part_scope.kind
        is not SourceExpressionScopeKind.UNSPECIFIED
    ):
        outside_reason = (
            FinlandExactWholeSectionReplaceOutsideReason.SCOPED_SECTION
        )
    elif draft.subreferences:
        outside_reason = (
            FinlandExactWholeSectionReplaceOutsideReason.SECTION_SUBREFERENCE
        )
    elif (
        draft.renumber_targets
        or draft.renumber_backref_subreferences
        or draft.renumber_base_span_end is not None
    ):
        outside_reason = FinlandExactWholeSectionReplaceOutsideReason.RENUMBER
    elif unit.sentinel_continuation_span is not None:
        outside_reason = (
            FinlandExactWholeSectionReplaceOutsideReason
            .NON_PROFILE_CONTINUATION
        )
    if outside_reason is not None:
        return _ExpectedTerminal(
            disposition="outside",
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=outside_reason.value,
            labels=None,
            conjunction=None,
        )
    labels = _expression_labels(unit)
    if labels is None:
        return _ExpectedTerminal(
            disposition="invalid",
            source_unit_root=unit.root,
            unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
            source_order=unit.source_order,
            unit_count=1,
            reason=(
                FinlandExactWholeSectionReplaceInvalidReason
                .EXPRESSION_FACTS.value
            ),
            labels=None,
            conjunction=None,
        )
    if not labels:
        disposition = "unavailable"
        reason = (
            FinlandExactWholeSectionReplaceUnavailableReason
            .MEMBER_LABELS_UNAVAILABLE.value
        )
    elif len(set(labels)) != len(labels):
        disposition = "contradicted"
        reason = (
            FinlandExactWholeSectionReplaceContradictionReason
            .DUPLICATE_MEMBER_LABEL.value
        )
    elif draft.last_separator_is_conjunction is not (len(labels) > 1):
        disposition = "contradicted"
        reason = (
            FinlandExactWholeSectionReplaceContradictionReason
            .CONJUNCTION_CARDINALITY.value
        )
    elif (
        selection_disposition
        is FinlandParserDenominatorSelectionDisposition.WITHHELD
    ):
        disposition = "unavailable"
        reason = (
            FinlandExactWholeSectionReplaceUnavailableReason
            .SELECTION_WITHHELD.value
        )
    elif (
        selection_disposition
        is FinlandParserDenominatorSelectionDisposition.UNAVAILABLE
    ):
        disposition = "unavailable"
        reason = (
            FinlandExactWholeSectionReplaceUnavailableReason
            .SELECTION_UNAVAILABLE.value
        )
    elif (
        selection_disposition
        is FinlandParserDenominatorSelectionDisposition.SELECTED
    ):
        disposition = "eligible"
        reason = "exact_profile"
    else:
        assert_never(selection_disposition)
    return _ExpectedTerminal(
        disposition=disposition,
        source_unit_root=unit.root,
        unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
        source_order=unit.source_order,
        unit_count=1,
        reason=reason,
        labels=labels if disposition == "eligible" else None,
        conjunction=(
            draft.last_separator_is_conjunction
            if disposition == "eligible"
            else None
        ),
    )


def _residual_facts_are_valid(unit: SourceExpressionResidualUnit) -> bool:
    return (
        type(unit) is SourceExpressionResidualUnit
        and type(unit.kind) is SourceExpressionResidualKind
        and (unit.action is None or type(unit.action) is SourceVerb)
        and type(unit.first_source_order) is int
        and unit.first_source_order >= 0
        and type(unit.multiplicity) is int
        and unit.multiplicity > 0
        and type(unit.detail_digest) is str
        and unit.detail_digest.startswith("sha256:")
    )


def _expected_residual(
    unit: SourceExpressionResidualUnit,
) -> _ExpectedTerminal:
    if not _residual_facts_are_valid(unit):
        return _ExpectedTerminal(
            disposition="invalid",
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
            reason=(
                FinlandExactWholeSectionReplaceInvalidReason.RESIDUAL_FACTS.value
            ),
            labels=None,
            conjunction=None,
        )
    if (
        unit.kind is SourceExpressionResidualKind.NON_SECTION_TARGET
        and unit.action is not None
    ):
        disposition = "outside"
        reason = (
            FinlandExactWholeSectionReplaceOutsideReason.NON_SECTION_TARGET.value
        )
    elif unit.action is not None and unit.action is not SourceVerb.MUUTTAA:
        disposition = "outside"
        reason = (
            FinlandExactWholeSectionReplaceOutsideReason
            .ACTION_OUTSIDE_REPLACE.value
        )
    else:
        disposition = "unavailable"
        reason = (
            FinlandExactWholeSectionReplaceUnavailableReason
            .PARSER_RESIDUAL.value
        )
    return _ExpectedTerminal(
        disposition=disposition,
        source_unit_root=unit.root,
        unit_kind=FinlandEligibilityUnitKind.RESIDUAL,
        source_order=unit.first_source_order,
        unit_count=unit.multiplicity,
        reason=reason,
        labels=None,
        conjunction=None,
    )


def _expected_overflow(
    overflow: SourceExpressionDenominatorOverflow,
) -> _ExpectedTerminal:
    if overflow.category is SourceExpressionOverflowCategory.EXPRESSIONS:
        kind = FinlandEligibilityUnitKind.EXPRESSION_OVERFLOW
        reason = (
            FinlandExactWholeSectionReplaceUnavailableReason
            .EXPRESSION_OVERFLOW.value
        )
    else:
        kind = FinlandEligibilityUnitKind.RESIDUAL_OVERFLOW
        reason = (
            FinlandExactWholeSectionReplaceUnavailableReason
            .RESIDUAL_OVERFLOW.value
        )
    valid = (
        type(overflow.omitted_count) is int
        and overflow.omitted_count > 0
        and type(overflow.omitted_digest) is str
        and overflow.omitted_digest.startswith("sha256:")
    )
    return _ExpectedTerminal(
        disposition="unavailable" if valid else "invalid",
        source_unit_root=overflow.root,
        unit_kind=kind,
        source_order=None,
        unit_count=overflow.omitted_count if valid else 1,
        reason=(
            reason
            if valid
            else FinlandExactWholeSectionReplaceInvalidReason.OVERFLOW_FACTS.value
        ),
        labels=None,
        conjunction=None,
    )


def _expected_population(
    denominator: SourceExpressionDenominatorAccount,
    selection_disposition: FinlandParserDenominatorSelectionDisposition,
) -> tuple[_ExpectedTerminal, ...]:
    retained = sorted(
        (*denominator.expressions, *denominator.residuals),
        key=lambda unit: (
            unit.source_order
            if type(unit) is SourceExpressionUnit
            else unit.first_source_order
        ),
    )
    expected: list[_ExpectedTerminal] = []
    for unit in retained:
        if type(unit) is SourceExpressionUnit:
            expected.append(_expected_expression(unit, selection_disposition))
        elif type(unit) is SourceExpressionResidualUnit:
            expected.append(_expected_residual(unit))
        else:
            expected.append(
                _ExpectedTerminal(
                    disposition="invalid",
                    source_unit_root=unit.root,
                    unit_kind=FinlandEligibilityUnitKind.RESIDUAL,
                    source_order=None,
                    unit_count=1,
                    reason=(
                        FinlandExactWholeSectionReplaceInvalidReason
                        .RESIDUAL_FACTS.value
                    ),
                    labels=None,
                    conjunction=None,
                )
            )
    for overflow in denominator.overflows:
        if overflow.category is not SourceExpressionOverflowCategory.ACTIONS:
            expected.append(_expected_overflow(overflow))
    return tuple(expected)


def _actual_descriptor(terminal: object) -> _ActualTerminal | None:
    if type(terminal) is EligibleExactWholeSectionReplace:
        return _ActualTerminal(
            disposition="eligible",
            source_unit_root=terminal.source_unit_root,
            unit_kind=terminal.unit_kind,
            source_order=terminal.source_order,
            unit_count=terminal.unit_count,
            reason=terminal.reason,
        )
    if type(terminal) is OutsideExactWholeSectionReplaceFamily:
        disposition = "outside"
    elif type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable:
        disposition = "unavailable"
    elif type(terminal) is ExactWholeSectionReplaceEligibilityContradicted:
        disposition = "contradicted"
    elif type(terminal) is ExactWholeSectionReplaceEligibilityInvalid:
        disposition = "invalid"
    else:
        return None
    return _ActualTerminal(
        disposition=disposition,
        source_unit_root=terminal.source_unit_root,
        unit_kind=terminal.unit_kind,
        source_order=terminal.source_order,
        unit_count=terminal.unit_count,
        reason=terminal.reason.value,
    )


def _guard_authority(
    account: FinlandExactWholeSectionReplaceEligibilityAccount,
) -> tuple[FinlandParserDenominatorEligibilityFinding, ...]:
    fixed_false = (
        FinlandExactWholeSectionReplaceEligibilityAccount,
        FinlandExactWholeSectionReplaceProfile,
        FinlandExactWholeSectionReplaceSourceSubject,
        EligibleExactWholeSectionReplace,
        OutsideExactWholeSectionReplaceFamily,
        ExactWholeSectionReplaceEligibilityUnavailable,
        ExactWholeSectionReplaceEligibilityContradicted,
        ExactWholeSectionReplaceEligibilityInvalid,
    )
    if any(
        owner.authorizes_mutation is not False
        or owner.replay_authorized is not False
        for owner in fixed_false
    ):
        return (
            _finding(
                FinlandParserDenominatorEligibilityDisagreementCode
                .AUTHORITY_CONSTANT,
                "eligibility",
                "eligibility authority constants must all be exactly False",
            ),
        )
    if (
        EligibleExactWholeSectionReplace.legacy_fallback_allowed is not False
        or OutsideExactWholeSectionReplaceFamily.legacy_fallback_allowed
        is not True
        or ExactWholeSectionReplaceEligibilityUnavailable
        .legacy_fallback_allowed
        is not False
        or ExactWholeSectionReplaceEligibilityContradicted
        .legacy_fallback_allowed
        is not False
        or ExactWholeSectionReplaceEligibilityInvalid
        .legacy_fallback_allowed
        is not False
    ):
        return (
            _finding(
                FinlandParserDenominatorEligibilityDisagreementCode
                .AUTHORITY_CONSTANT,
                "eligibility.legacy_fallback_allowed",
                "only outside-family terminals may declare ordinary routing",
            ),
        )
    return ()


def _guard_input_binding(
    account: FinlandExactWholeSectionReplaceEligibilityAccount,
    *,
    denominator: SourceExpressionDenominatorAccount,
    receiving_relation_root: str,
    selection_disposition: FinlandParserDenominatorSelectionDisposition,
    affecting_work_id: str,
    affected_work_id: str,
) -> tuple[FinlandParserDenominatorEligibilityFinding, ...]:
    if (
        type(denominator) is not SourceExpressionDenominatorAccount
        or type(receiving_relation_root) is not str
        or type(selection_disposition)
        is not FinlandParserDenominatorSelectionDisposition
        or type(affecting_work_id) is not str
        or type(affected_work_id) is not str
        or account.denominator_account_root != denominator.account_root
        or account.receiving_relation_root != receiving_relation_root
        or account.selection_disposition is not selection_disposition
        or account.affecting_work_id != affecting_work_id
        or account.affected_work_id != affected_work_id
    ):
        return (
            _finding(
                FinlandParserDenominatorEligibilityDisagreementCode.INPUT_BINDING,
                "eligibility.input",
                "eligibility account differs from detached receiving facts",
            ),
        )
    return ()


def _guard_terminal_correspondence(
    account: FinlandExactWholeSectionReplaceEligibilityAccount,
    *,
    expected: tuple[_ExpectedTerminal, ...],
) -> tuple[FinlandParserDenominatorEligibilityFinding, ...]:
    """Check that candidate terminals correspond one-to-one to expected rows.

    This is the ONLY population relation the source-subject guard depends on:
    it is what makes that guard's positional join total.  Other population
    relations are checked separately so that failing one of them cannot
    suppress an independently applicable subject diagnostic.
    """
    if len(account.terminals) != len(expected):
        return (
            _finding(
                FinlandParserDenominatorEligibilityDisagreementCode
                .TERMINAL_POPULATION,
                "eligibility.terminals",
                "eligibility terminal carrier count differs from the denominator",
            ),
        )
    for index, (terminal, row) in enumerate(
        zip(account.terminals, expected, strict=True)
    ):
        actual = _actual_descriptor(terminal)
        if actual is None or not actual.agrees_with(row):
            return (
                _finding(
                    FinlandParserDenominatorEligibilityDisagreementCode
                    .TERMINAL_POPULATION,
                    f"eligibility.terminals[{index}]",
                    "terminal species or detached unit classification differs",
                ),
            )
    return ()


def _guard_action_overflow_metadata(
    account: FinlandExactWholeSectionReplaceEligibilityAccount,
    *,
    denominator: SourceExpressionDenominatorAccount,
) -> tuple[FinlandParserDenominatorEligibilityFinding, ...]:
    """Check the separately carried action-overflow account metadata.

    Actions are not denominator units, so this relation is independent of the
    terminal correspondence in both directions.
    """
    expected_action_overflows = tuple(
        overflow
        for overflow in denominator.overflows
        if overflow.category is SourceExpressionOverflowCategory.ACTIONS
    )
    if account.source_action_overflows != expected_action_overflows:
        return (
            _finding(
                FinlandParserDenominatorEligibilityDisagreementCode
                .TERMINAL_POPULATION,
                "eligibility.source_action_overflows",
                "action-overflow metadata was dropped or changed",
            ),
        )
    return ()


def _expected_profile_root(row: _ExpectedTerminal) -> str:
    if row.labels is None or row.conjunction is None:
        raise TypeError("eligible profile expectation is absent")
    return _leaf_hash(
        _PROFILE_DOMAIN,
        {
            "profile_id": FINLAND_EXACT_WHOLE_SECTION_REPLACE_PROFILE_ID,
            "action": SourceVerb.MUUTTAA.value,
            "form": SourceExpressionForm.SUFFIX.value,
            "target_labels": list(row.labels),
            "numeric_intervals": False,
            "chapter_scope": False,
            "part_scope": False,
            "subreferences": False,
            "renumber": False,
            "sentinel_continuation": False,
            "last_separator_is_conjunction": row.conjunction,
        },
    )


def _guard_source_subjects(
    account: FinlandExactWholeSectionReplaceEligibilityAccount,
    *,
    denominator: SourceExpressionDenominatorAccount,
    expected: tuple[_ExpectedTerminal, ...],
) -> tuple[FinlandParserDenominatorEligibilityFinding, ...]:
    """Check the subject relation over an ALREADY admitted correspondence.

    The caller runs this only when ``_guard_terminal_correspondence`` admitted
    the one-to-one candidate/expected correspondence, so the positional join
    below is total.  No other relation gates it.
    """
    for index, (terminal, row) in enumerate(
        zip(account.terminals, expected, strict=True)
    ):
        if row.disposition != "eligible":
            if type(terminal) is EligibleExactWholeSectionReplace:
                return (
                    _finding(
                        FinlandParserDenominatorEligibilityDisagreementCode
                        .SOURCE_SUBJECT,
                        f"eligibility.terminals[{index}].subject",
                        "non-eligible terminal carries a source subject",
                    ),
                )
            continue
        if type(terminal) is not EligibleExactWholeSectionReplace:
            # Terminal species membership is owned by
            # ``_guard_terminal_correspondence``.  This guard checks the subject
            # relation only when a candidate claims the eligible species, so
            # each relation has an isolating rejection witness.
            continue
        subject = terminal.subject
        profile = subject.profile
        expected_profile_root = _expected_profile_root(row)
        expected_subject_root = _leaf_hash(
            _SUBJECT_DOMAIN,
            {
                "affecting_work_id": account.affecting_work_id,
                "affected_work_id": account.affected_work_id,
                "parser_input_source_hash": denominator.source_hash,
                "denominator_account_root": denominator.account_root,
                "receiving_relation_root": account.receiving_relation_root,
                "expression_unit_root": row.source_unit_root,
                "profile_root": expected_profile_root,
            },
        )
        if (
            type(profile) is not FinlandExactWholeSectionReplaceProfile
            or profile.target_labels != row.labels
            or profile.last_separator_is_conjunction is not row.conjunction
            or profile.profile_root != expected_profile_root
            or subject.affecting_work_id != account.affecting_work_id
            or subject.affected_work_id != account.affected_work_id
            or subject.parser_input_source_hash != denominator.source_hash
            or subject.denominator_account_root != denominator.account_root
            or subject.receiving_relation_root != account.receiving_relation_root
            or subject.expression_unit_root != row.source_unit_root
            or subject.subject_root != expected_subject_root
        ):
            return (
                _finding(
                    FinlandParserDenominatorEligibilityDisagreementCode
                    .SOURCE_SUBJECT,
                    f"eligibility.terminals[{index}].subject",
                    "eligible source subject or exact profile did not reconstruct",
                ),
            )
    return ()


def _candidate_terminal_root(
    terminal: object,
    descriptor: _ActualTerminal,
) -> str:
    subject_root = (
        terminal.subject.subject_root
        if type(terminal) is EligibleExactWholeSectionReplace
        else None
    )
    return _leaf_hash(
        _TERMINAL_DOMAIN,
        {
            "schema": FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_SCHEMA,
            "disposition": descriptor.disposition,
            "source_unit_root": descriptor.source_unit_root,
            "unit_kind": descriptor.unit_kind.value,
            "unit_count": descriptor.unit_count,
            "reason": descriptor.reason,
            "subject_root": subject_root,
        },
    )


def _guard_conservation(
    account: FinlandExactWholeSectionReplaceEligibilityAccount,
    *,
    denominator: SourceExpressionDenominatorAccount,
) -> tuple[FinlandParserDenominatorEligibilityFinding, ...]:
    candidate_descriptors: list[_ActualTerminal] = []
    for terminal in account.terminals:
        descriptor = _actual_descriptor(terminal)
        if descriptor is None:
            return (
                _finding(
                    FinlandParserDenominatorEligibilityDisagreementCode
                    .CONSERVATION,
                    "eligibility.terminals",
                    "terminal species prevents conservation reconstruction",
                ),
            )
        candidate_descriptors.append(descriptor)
    terminal_counts = {
        disposition: sum(
            descriptor.unit_count
            for descriptor in candidate_descriptors
            if descriptor.disposition == disposition
        )
        for disposition in (
            "eligible",
            "outside",
            "unavailable",
            "contradicted",
            "invalid",
        )
    }
    expected_terminal_roots: list[str] = []
    for terminal, descriptor in zip(
        account.terminals, candidate_descriptors, strict=True
    ):
        expected_root = _candidate_terminal_root(terminal, descriptor)
        if terminal.terminal_root != expected_root:
            return (
                _finding(
                    FinlandParserDenominatorEligibilityDisagreementCode
                    .CONSERVATION,
                    "eligibility.terminal_root",
                    "a terminal root does not commit its reconstructed fields",
                ),
            )
        expected_terminal_roots.append(expected_root)
    subject_count = sum(
        descriptor.disposition == "eligible"
        for descriptor in candidate_descriptors
    )
    expected_account_root = _leaf_hash(
        _ACCOUNT_DOMAIN,
        {
            "schema": FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_SCHEMA,
            "producer_id": FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_PRODUCER_ID,
            "denominator_account_root": account.denominator_account_root,
            "receiving_relation_root": account.receiving_relation_root,
            "selection_disposition": account.selection_disposition.value,
            "affecting_work_id": account.affecting_work_id,
            "affected_work_id": account.affected_work_id,
            "terminal_roots": sorted(expected_terminal_roots),
            "source_action_overflow_roots": sorted(
                overflow.root for overflow in account.source_action_overflows
            ),
            "denominator_unit_count": sum(
                descriptor.unit_count for descriptor in candidate_descriptors
            ),
            "eligible_count": terminal_counts["eligible"],
            "outside_count": terminal_counts["outside"],
            "unavailable_count": terminal_counts["unavailable"],
            "contradicted_count": terminal_counts["contradicted"],
            "invalid_count": terminal_counts["invalid"],
            "subject_count": subject_count,
        },
    )
    if (
        account.denominator_unit_count != denominator.unit_count
        or sum(terminal_counts.values()) != denominator.unit_count
        or account.eligible_count != terminal_counts["eligible"]
        or account.outside_count != terminal_counts["outside"]
        or account.unavailable_count != terminal_counts["unavailable"]
        or account.contradicted_count != terminal_counts["contradicted"]
        or account.invalid_count != terminal_counts["invalid"]
        or account.subject_count != subject_count
        or account.account_root != expected_account_root
    ):
        return (
            _finding(
                FinlandParserDenominatorEligibilityDisagreementCode.CONSERVATION,
                "eligibility.account",
                "five-way counts or eligibility account root do not reconstruct",
            ),
        )
    return ()


def _species_disagreement(
    detail: str,
) -> FinlandParserDenominatorEligibilityDisagreement:
    return FinlandParserDenominatorEligibilityDisagreement(
        account=None,
        findings=(
            _finding(
                FinlandParserDenominatorEligibilityDisagreementCode
                .ACCOUNT_SPECIES,
                "eligibility",
                detail,
            ),
        ),
    )


def check_finland_parser_denominator_eligibility(
    account: FinlandExactWholeSectionReplaceEligibilityAccount,
    *,
    denominator: SourceExpressionDenominatorAccount,
    receiving_relation_root: str,
    selection_disposition: FinlandParserDenominatorSelectionDisposition,
    affecting_work_id: str,
    affected_work_id: str,
) -> FinlandParserDenominatorEligibilityResult:
    """Reconstruct the five-way relation from detached typed facts."""

    if (
        type(account)
        is not FinlandExactWholeSectionReplaceEligibilityAccount
    ):
        return _species_disagreement(
            "candidate is not exactly the eligibility account carrier"
        )
    if type(denominator) is not SourceExpressionDenominatorAccount or (
        type(selection_disposition)
        is not FinlandParserDenominatorSelectionDisposition
    ):
        return _species_disagreement(
            "detached receiving facts are not the exact expected carriers"
        )
    expected = _expected_population(denominator, selection_disposition)
    correspondence_findings = _guard_terminal_correspondence(
        account,
        expected=expected,
    )
    # The subject guard joins candidate terminals to expected rows positionally,
    # so it is applicable exactly when that correspondence was admitted — and
    # on nothing else.  Every other relation is reported independently.
    subject_findings = (
        ()
        if correspondence_findings
        else _guard_source_subjects(
            account,
            denominator=denominator,
            expected=expected,
        )
    )
    findings = (
        *_guard_authority(account),
        *_guard_input_binding(
            account,
            denominator=denominator,
            receiving_relation_root=receiving_relation_root,
            selection_disposition=selection_disposition,
            affecting_work_id=affecting_work_id,
            affected_work_id=affected_work_id,
        ),
        *correspondence_findings,
        *_guard_action_overflow_metadata(account, denominator=denominator),
        *subject_findings,
        *_guard_conservation(account, denominator=denominator),
    )
    if findings:
        return FinlandParserDenominatorEligibilityDisagreement(
            account=account,
            findings=findings,
        )
    return FinlandParserDenominatorEligibilityAgreement(account=account)
