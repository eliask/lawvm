"""Proposition-specific source-use declarations, assessments, and occurrences.

These carriers separate three facts that older source lanes often collapsed:
what a producer proposed, whether one exact source reading is fit for a
subject under one policy, and what one exact plan actually did with it.  All
three are evidence/state-account records only.  A positive assessment or
selected occurrence never grants replay or mutation authority.

Public/replay consumers close referential integrity through
:func:`check_source_use_closure`.  Pairwise field-agreement helpers remain
private implementation details and are not an authority path.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, TypeAlias, TypeVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source_history import (
    SourceAccount,
    SourceHistoryResidual,
    SourceResidualCode,
    SourceWorkBindingAssessment,
    check_source_work_binding_assessment,
)

_T = TypeVar("_T")
_HASH_PREFIX = "sha256:"
_HASH_LENGTH = len(_HASH_PREFIX) + 64


def _hash(value: str, field_name: str) -> None:
    if type(value) is not str or not value.startswith(_HASH_PREFIX) or len(value) != _HASH_LENGTH:
        raise ValueError(f"{field_name} must be a sha256: identifier")
    try:
        int(value[len(_HASH_PREFIX) :], 16)
    except ValueError as exc:
        raise ValueError(f"{field_name} must contain hexadecimal digest text") from exc


def _token(value: str, field_name: str) -> None:
    if type(value) is not str or not value or value != value.strip() or any(
        char.isspace() for char in value
    ):
        raise ValueError(f"{field_name} must be non-empty token text")


def _text(value: str, field_name: str) -> None:
    if type(value) is not str or not value or value != value.strip():
        raise ValueError(f"{field_name} must be non-empty stripped text")


def _refs(values: tuple[str, ...], field_name: str, *, hashes: bool = False) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise TypeError(f"{field_name} must be tuple[str, ...]")
    ordered = tuple(sorted(values))
    if len(ordered) != len(set(ordered)):
        raise ValueError(f"{field_name} contains duplicates")
    for value in ordered:
        if hashes:
            _hash(value, field_name)
        else:
            _text(value, field_name)
    return ordered


def _head(value: int, field_name: str) -> None:
    if type(value) is not int or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")


class SourceUseKind(StrEnum):
    """Closed source-use propositions shared by the pilot."""

    LEGAL_STATE_INPUT = "legal_state_input"
    COMPARISON_DISPLAY = "comparison_display"
    REVIEW_EVIDENCE = "review_evidence"
    DERIVED_ARTIFACT = "derived_artifact"


class SourceUseAssessmentVerdict(StrEnum):
    """Fitness outcomes; none is a permission."""

    FIT = "fit"
    UNFIT = "unfit"
    UNRESOLVED = "unresolved"
    WITHDRAWN = "withdrawn"


class SourceUseOccurrenceStatus(StrEnum):
    """Terminal plan dispositions for one declared source use."""

    SELECTED = "selected"
    OMITTED = "omitted"
    REPLACED = "replaced"
    WITHHELD = "withheld"
    REPEATED = "repeated"


_Comparable: TypeAlias = (
    str
    | int
    | SourceUseKind
    | SourceUseAssessmentVerdict
    | SourceUseOccurrenceStatus
    | None
)


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUseDeclaration:
    """A producer's proposal to use one exact source reading."""

    coordinate_id: str
    revision_id: str
    manifestation_id: str
    work_binding_assessment_id: str
    use_kind: SourceUseKind
    subject_id: str
    state_root: str
    proposition: str
    source_account_head: int
    source_account_root: str
    policy_id: str
    protocol_id: str
    declared_by: str
    declared_at: str
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.source_use_declaration.internal.v1"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for value, field_name in (
            (self.coordinate_id, "coordinate_id"),
            (self.revision_id, "revision_id"),
            (self.manifestation_id, "manifestation_id"),
            (self.work_binding_assessment_id, "work_binding_assessment_id"),
            (self.state_root, "state_root"),
            (self.source_account_root, "source_account_root"),
        ):
            _hash(value, field_name)
        if not isinstance(self.use_kind, SourceUseKind):
            raise TypeError("use_kind must be SourceUseKind")
        for value, field_name in (
            (self.subject_id, "subject_id"),
            (self.proposition, "proposition"),
            (self.policy_id, "policy_id"),
            (self.protocol_id, "protocol_id"),
            (self.declared_by, "declared_by"),
        ):
            _token(value, field_name)
        _head(self.source_account_head, "source_account_head")
        _text(self.declared_at, "declared_at")
        object.__setattr__(
            self,
            "source_evidence_refs",
            _refs(self.source_evidence_refs, "source_evidence_refs"),
        )

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": self.schema,
            "coordinate_id": self.coordinate_id,
            "revision_id": self.revision_id,
            "manifestation_id": self.manifestation_id,
            "work_binding_assessment_id": self.work_binding_assessment_id,
            "use_kind": self.use_kind.value,
            "subject_id": self.subject_id,
            "state_root": self.state_root,
            "proposition": self.proposition,
            "source_account_head": self.source_account_head,
            "source_account_root": self.source_account_root,
            "policy_id": self.policy_id,
            "protocol_id": self.protocol_id,
            "declared_by": self.declared_by,
            "declared_at": self.declared_at,
            "source_evidence_refs": list(self.source_evidence_refs),
        }
        if include_id:
            body["declaration_id"] = self.declaration_id()
        return body

    def declaration_id(self) -> str:
        return leaf_hash("source_use_declaration", self.to_canonical_dict(include_id=False))


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUseAssessment:
    """Fitness of one declaration for one exact subject/state/policy."""

    declaration_id: str
    coordinate_id: str
    revision_id: str
    manifestation_id: str
    work_binding_assessment_id: str
    use_kind: SourceUseKind
    subject_id: str
    state_root: str
    proposition: str
    source_account_head: int
    source_account_root: str
    policy_id: str
    protocol_id: str
    verdict: SourceUseAssessmentVerdict
    assessed_by: str
    assessed_at: str
    source_evidence_refs: tuple[str, ...] = ()
    supersedes_assessment_id: str | None = None
    schema: str = "lawvm.source_use_assessment.internal.v1"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.declaration_id, "declaration_id")
        for value, field_name in (
            (self.coordinate_id, "coordinate_id"),
            (self.revision_id, "revision_id"),
            (self.manifestation_id, "manifestation_id"),
            (self.work_binding_assessment_id, "work_binding_assessment_id"),
            (self.state_root, "state_root"),
            (self.source_account_root, "source_account_root"),
        ):
            _hash(value, field_name)
        if not isinstance(self.use_kind, SourceUseKind):
            raise TypeError("use_kind must be SourceUseKind")
        if not isinstance(self.verdict, SourceUseAssessmentVerdict):
            raise TypeError("verdict must be SourceUseAssessmentVerdict")
        for value, field_name in (
            (self.subject_id, "subject_id"),
            (self.proposition, "proposition"),
            (self.policy_id, "policy_id"),
            (self.protocol_id, "protocol_id"),
            (self.assessed_by, "assessed_by"),
        ):
            _token(value, field_name)
        _head(self.source_account_head, "source_account_head")
        _text(self.assessed_at, "assessed_at")
        object.__setattr__(
            self,
            "source_evidence_refs",
            _refs(self.source_evidence_refs, "source_evidence_refs"),
        )
        if self.supersedes_assessment_id is not None:
            _hash(self.supersedes_assessment_id, "supersedes_assessment_id")
            if self.supersedes_assessment_id == self.assessment_id():
                raise ValueError("assessment cannot supersede itself")

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": self.schema,
            "declaration_id": self.declaration_id,
            "coordinate_id": self.coordinate_id,
            "revision_id": self.revision_id,
            "manifestation_id": self.manifestation_id,
            "work_binding_assessment_id": self.work_binding_assessment_id,
            "use_kind": self.use_kind.value,
            "subject_id": self.subject_id,
            "state_root": self.state_root,
            "proposition": self.proposition,
            "source_account_head": self.source_account_head,
            "source_account_root": self.source_account_root,
            "policy_id": self.policy_id,
            "protocol_id": self.protocol_id,
            "verdict": self.verdict.value,
            "assessed_by": self.assessed_by,
            "assessed_at": self.assessed_at,
            "source_evidence_refs": list(self.source_evidence_refs),
            "supersedes_assessment_id": self.supersedes_assessment_id,
        }
        if include_id:
            body["assessment_id"] = self.assessment_id()
        return body

    def assessment_id(self) -> str:
        return leaf_hash("source_use_assessment", self.to_canonical_dict(include_id=False))


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUseOccurrence:
    """One plan-bound actual disposition of a source-use assessment."""

    plan_id: str
    plan_root: str
    declaration_id: str
    assessment_id: str
    coordinate_id: str
    revision_id: str
    manifestation_id: str
    work_binding_assessment_id: str
    use_kind: SourceUseKind
    subject_id: str
    state_root: str
    proposition: str
    source_account_head: int
    source_account_root: str
    policy_id: str
    protocol_id: str
    status: SourceUseOccurrenceStatus
    decided_by: str
    decided_at: str
    alternative_occurrence_ids: tuple[str, ...] = ()
    excluded_occurrence_ids: tuple[str, ...] = ()
    decision_reason: str = ""
    repeated_from_occurrence_id: str | None = None
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.source_use_occurrence.internal.v1"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.plan_id, "plan_id")
        for value, field_name in (
            (self.plan_root, "plan_root"),
            (self.declaration_id, "declaration_id"),
            (self.assessment_id, "assessment_id"),
            (self.coordinate_id, "coordinate_id"),
            (self.revision_id, "revision_id"),
            (self.manifestation_id, "manifestation_id"),
            (self.work_binding_assessment_id, "work_binding_assessment_id"),
            (self.state_root, "state_root"),
            (self.source_account_root, "source_account_root"),
        ):
            _hash(value, field_name)
        if not isinstance(self.use_kind, SourceUseKind):
            raise TypeError("use_kind must be SourceUseKind")
        if not isinstance(self.status, SourceUseOccurrenceStatus):
            raise TypeError("status must be SourceUseOccurrenceStatus")
        for value, field_name in (
            (self.subject_id, "subject_id"),
            (self.proposition, "proposition"),
            (self.policy_id, "policy_id"),
            (self.protocol_id, "protocol_id"),
            (self.decided_by, "decided_by"),
        ):
            _token(value, field_name)
        _head(self.source_account_head, "source_account_head")
        _text(self.decided_at, "decided_at")
        object.__setattr__(
            self,
            "alternative_occurrence_ids",
            _refs(self.alternative_occurrence_ids, "alternative_occurrence_ids", hashes=True),
        )
        object.__setattr__(
            self,
            "excluded_occurrence_ids",
            _refs(self.excluded_occurrence_ids, "excluded_occurrence_ids", hashes=True),
        )
        if type(self.decision_reason) is not str or self.decision_reason != self.decision_reason.strip():
            raise ValueError("decision_reason must be stripped text")
        if self.status in {
            SourceUseOccurrenceStatus.OMITTED,
            SourceUseOccurrenceStatus.REPLACED,
            SourceUseOccurrenceStatus.WITHHELD,
        } and not self.decision_reason:
            raise ValueError("non-selected occurrence requires a decision reason")
        if self.status is SourceUseOccurrenceStatus.REPLACED and not self.alternative_occurrence_ids:
            raise ValueError("replaced occurrence requires an alternative occurrence")
        if self.status is SourceUseOccurrenceStatus.REPEATED:
            if self.repeated_from_occurrence_id is None:
                raise ValueError("repeated occurrence requires its predecessor occurrence")
            _hash(self.repeated_from_occurrence_id, "repeated_from_occurrence_id")
        elif self.repeated_from_occurrence_id is not None:
            raise ValueError("only repeated occurrence may name a predecessor")
        object.__setattr__(
            self,
            "source_evidence_refs",
            _refs(self.source_evidence_refs, "source_evidence_refs"),
        )

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": self.schema,
            "plan_id": self.plan_id,
            "plan_root": self.plan_root,
            "declaration_id": self.declaration_id,
            "assessment_id": self.assessment_id,
            "coordinate_id": self.coordinate_id,
            "revision_id": self.revision_id,
            "manifestation_id": self.manifestation_id,
            "work_binding_assessment_id": self.work_binding_assessment_id,
            "use_kind": self.use_kind.value,
            "subject_id": self.subject_id,
            "state_root": self.state_root,
            "proposition": self.proposition,
            "source_account_head": self.source_account_head,
            "source_account_root": self.source_account_root,
            "policy_id": self.policy_id,
            "protocol_id": self.protocol_id,
            "status": self.status.value,
            "decided_by": self.decided_by,
            "decided_at": self.decided_at,
            "alternative_occurrence_ids": list(self.alternative_occurrence_ids),
            "excluded_occurrence_ids": list(self.excluded_occurrence_ids),
            "decision_reason": self.decision_reason,
            "repeated_from_occurrence_id": self.repeated_from_occurrence_id,
            "source_evidence_refs": list(self.source_evidence_refs),
        }
        if include_id:
            body["occurrence_id"] = self.occurrence_id()
        return body

    def occurrence_id(self) -> str:
        return leaf_hash("source_use_occurrence", self.to_canonical_dict(include_id=False))


def _residual(
    code: SourceResidualCode,
    subject: str,
    detail: str,
    refs: tuple[str, ...] = (),
) -> SourceHistoryResidual:
    return SourceHistoryResidual(
        code=code,
        subject=subject,
        detail=detail,
        source_evidence_refs=refs,
    )


def _compare(
    residuals: list[SourceHistoryResidual],
    *,
    expected: _Comparable,
    actual: _Comparable,
    subject: str,
    detail: str,
    code: SourceResidualCode,
) -> None:
    if expected != actual:
        refs = tuple(value for value in (str(expected), str(actual)) if value)
        residuals.append(_residual(code, subject, detail, refs))


def _check_source_use_assessment(
    account: SourceAccount,
    declaration: SourceUseDeclaration,
    assessment: SourceUseAssessment,
) -> tuple[SourceHistoryResidual, ...]:
    """Private pairwise helper; public authority is :func:`check_source_use_closure`."""

    if type(account) is not SourceAccount:
        raise TypeError("account must be exactly SourceAccount")
    if type(declaration) is not SourceUseDeclaration:
        raise TypeError("declaration must be exactly SourceUseDeclaration")
    if type(assessment) is not SourceUseAssessment:
        raise TypeError("assessment must be exactly SourceUseAssessment")
    residuals: list[SourceHistoryResidual] = []
    _compare(
        residuals,
        expected=declaration.declaration_id(),
        actual=assessment.declaration_id,
        subject=assessment.assessment_id(),
        detail="assessment does not name the supplied declaration",
        code=SourceResidualCode.SOURCE_USE_DECLARATION_MISMATCH,
    )
    for name, expected, actual in (
        ("coordinate_id", declaration.coordinate_id, assessment.coordinate_id),
        ("revision_id", declaration.revision_id, assessment.revision_id),
        ("manifestation_id", declaration.manifestation_id, assessment.manifestation_id),
        ("work_binding_assessment_id", declaration.work_binding_assessment_id, assessment.work_binding_assessment_id),
        ("use_kind", declaration.use_kind, assessment.use_kind),
        ("subject_id", declaration.subject_id, assessment.subject_id),
        ("state_root", declaration.state_root, assessment.state_root),
        ("proposition", declaration.proposition, assessment.proposition),
        ("source_account_head", declaration.source_account_head, assessment.source_account_head),
        ("source_account_root", declaration.source_account_root, assessment.source_account_root),
        ("policy_id", declaration.policy_id, assessment.policy_id),
        ("protocol_id", declaration.protocol_id, assessment.protocol_id),
    ):
        _compare(
            residuals,
            expected=expected,
            actual=actual,
            subject=assessment.assessment_id(),
            detail=f"assessment {name} differs from its declaration",
            code=SourceResidualCode.SOURCE_USE_DECLARATION_MISMATCH,
        )
    head = account.account_head()
    _compare(
        residuals,
        expected=head.source_ledger_head,
        actual=assessment.source_account_head,
        subject=assessment.assessment_id(),
        detail="source-use assessment was evaluated at a different account head",
        code=SourceResidualCode.SOURCE_USE_ACCOUNT_HEAD_MISMATCH,
    )
    _compare(
        residuals,
        expected=head.source_account_root,
        actual=assessment.source_account_root,
        subject=assessment.assessment_id(),
        detail="source-use assessment does not close over the account root",
        code=SourceResidualCode.SOURCE_USE_ACCOUNT_ROOT_MISMATCH,
    )
    revision = account.revision_map().get(assessment.revision_id)
    if revision is None:
        residuals.append(
            _residual(
                SourceResidualCode.SOURCE_USE_REVISION_UNKNOWN,
                assessment.assessment_id(),
                "source-use assessment names a revision outside the retained account",
                (assessment.revision_id,),
            )
        )
    else:
        _compare(
            residuals,
            expected=revision.coordinate_id,
            actual=assessment.coordinate_id,
            subject=assessment.assessment_id(),
            detail="source-use assessment coordinate does not close over the revision",
            code=SourceResidualCode.SOURCE_USE_COORDINATE_MISMATCH,
        )
        _compare(
            residuals,
            expected=revision.manifestation_id,
            actual=assessment.manifestation_id,
            subject=assessment.assessment_id(),
            detail="source-use assessment manifestation does not close over the revision",
            code=SourceResidualCode.SOURCE_USE_MANIFESTATION_MISMATCH,
        )
    return tuple(residuals)


def _check_source_use_occurrence(
    declaration: SourceUseDeclaration,
    assessment: SourceUseAssessment,
    occurrence: SourceUseOccurrence,
) -> tuple[SourceHistoryResidual, ...]:
    """Private pairwise helper; public authority is :func:`check_source_use_closure`."""

    if type(declaration) is not SourceUseDeclaration:
        raise TypeError("declaration must be exactly SourceUseDeclaration")
    if type(assessment) is not SourceUseAssessment:
        raise TypeError("assessment must be exactly SourceUseAssessment")
    if type(occurrence) is not SourceUseOccurrence:
        raise TypeError("occurrence must be exactly SourceUseOccurrence")
    residuals: list[SourceHistoryResidual] = []
    _compare(
        residuals,
        expected=declaration.declaration_id(),
        actual=occurrence.declaration_id,
        subject=occurrence.occurrence_id(),
        detail="occurrence does not name the supplied declaration",
        code=SourceResidualCode.SOURCE_USE_OCCURRENCE_MISMATCH,
    )
    _compare(
        residuals,
        expected=assessment.assessment_id(),
        actual=occurrence.assessment_id,
        subject=occurrence.occurrence_id(),
        detail="occurrence does not name the supplied assessment",
        code=SourceResidualCode.SOURCE_USE_OCCURRENCE_MISMATCH,
    )
    for name, expected, actual in (
        ("coordinate_id", declaration.coordinate_id, occurrence.coordinate_id),
        ("revision_id", declaration.revision_id, occurrence.revision_id),
        ("manifestation_id", declaration.manifestation_id, occurrence.manifestation_id),
        ("work_binding_assessment_id", declaration.work_binding_assessment_id, occurrence.work_binding_assessment_id),
        ("use_kind", declaration.use_kind, occurrence.use_kind),
        ("subject_id", declaration.subject_id, occurrence.subject_id),
        ("state_root", declaration.state_root, occurrence.state_root),
        ("proposition", declaration.proposition, occurrence.proposition),
        ("source_account_head", declaration.source_account_head, occurrence.source_account_head),
        ("source_account_root", declaration.source_account_root, occurrence.source_account_root),
        ("policy_id", declaration.policy_id, occurrence.policy_id),
        ("protocol_id", declaration.protocol_id, occurrence.protocol_id),
    ):
        _compare(
            residuals,
            expected=expected,
            actual=actual,
            subject=occurrence.occurrence_id(),
            detail=f"occurrence {name} differs from its declaration",
            code=SourceResidualCode.SOURCE_USE_OCCURRENCE_MISMATCH,
        )
    for name, expected, actual in (
        ("assessment.coordinate_id", assessment.coordinate_id, occurrence.coordinate_id),
        ("assessment.revision_id", assessment.revision_id, occurrence.revision_id),
        ("assessment.manifestation_id", assessment.manifestation_id, occurrence.manifestation_id),
        (
            "assessment.work_binding_assessment_id",
            assessment.work_binding_assessment_id,
            occurrence.work_binding_assessment_id,
        ),
        ("assessment.use_kind", assessment.use_kind, occurrence.use_kind),
        ("assessment.subject_id", assessment.subject_id, occurrence.subject_id),
        ("assessment.state_root", assessment.state_root, occurrence.state_root),
        ("assessment.proposition", assessment.proposition, occurrence.proposition),
        ("assessment.source_account_head", assessment.source_account_head, occurrence.source_account_head),
        ("assessment.source_account_root", assessment.source_account_root, occurrence.source_account_root),
        ("assessment.policy_id", assessment.policy_id, occurrence.policy_id),
        ("assessment.protocol_id", assessment.protocol_id, occurrence.protocol_id),
    ):
        _compare(
            residuals,
            expected=expected,
            actual=actual,
            subject=occurrence.occurrence_id(),
            detail=f"occurrence {name} differs from its assessment",
            code=SourceResidualCode.SOURCE_USE_OCCURRENCE_MISMATCH,
        )
    if occurrence.status in {
        SourceUseOccurrenceStatus.SELECTED,
        SourceUseOccurrenceStatus.REPEATED,
    } and assessment.verdict is not SourceUseAssessmentVerdict.FIT:
        residuals.append(
            _residual(
                SourceResidualCode.SOURCE_USE_OCCURRENCE_NOT_FIT,
                occurrence.occurrence_id(),
                "selected source-use occurrence requires a fit assessment",
                (assessment.assessment_id(), assessment.verdict.value),
            )
        )
    if occurrence.status is SourceUseOccurrenceStatus.REPLACED and not occurrence.alternative_occurrence_ids:
        residuals.append(
            _residual(
                SourceResidualCode.SOURCE_USE_OCCURRENCE_STATUS_INVALID,
                occurrence.occurrence_id(),
                "replaced occurrence has no alternative disposition",
            )
        )
    return tuple(residuals)


class SourceUseMultiplicityPolicy(StrEnum):
    """Closed multiplicity policies for one plan's declaration dispositions."""

    EXACTLY_ONE_OCCURRENCE_PER_DECLARATION = "exactly_one_occurrence_per_declaration"


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUsePlanAccount:
    """Checker input: one plan's complete occurrence universe.

    This is an aggregate-check input, not a durable source-use row type.
    """

    plan_id: str
    plan_root: str
    occurrence_ids: tuple[str, ...]
    multiplicity_policy: SourceUseMultiplicityPolicy = (
        SourceUseMultiplicityPolicy.EXACTLY_ONE_OCCURRENCE_PER_DECLARATION
    )

    def __post_init__(self) -> None:
        _token(self.plan_id, "plan_id")
        _hash(self.plan_root, "plan_root")
        if type(self.occurrence_ids) is not tuple:
            raise TypeError("occurrence_ids must be tuple[str, ...]")
        ordered = tuple(sorted(self.occurrence_ids))
        if len(ordered) != len(set(ordered)):
            raise ValueError("occurrence_ids contains duplicates")
        for occurrence_id in ordered:
            _hash(occurrence_id, "occurrence_ids")
        object.__setattr__(self, "occurrence_ids", ordered)
        if not isinstance(self.multiplicity_policy, SourceUseMultiplicityPolicy):
            raise TypeError("multiplicity_policy must be SourceUseMultiplicityPolicy")


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUseClosureInput:
    """Closed inputs for referential source-use aggregate checking.

    Carriers remain evidence-only.  A green closure never grants replay or
    mutation authority.
    """

    source_account: SourceAccount
    work_binding_assessments: tuple[SourceWorkBindingAssessment, ...]
    declarations: tuple[SourceUseDeclaration, ...]
    assessments: tuple[SourceUseAssessment, ...]
    plan: SourceUsePlanAccount
    occurrences: tuple[SourceUseOccurrence, ...]

    def __post_init__(self) -> None:
        if type(self.source_account) is not SourceAccount:
            raise TypeError("source_account must be exactly SourceAccount")
        if type(self.work_binding_assessments) is not tuple:
            raise TypeError("work_binding_assessments must be a tuple")
        if type(self.declarations) is not tuple:
            raise TypeError("declarations must be a tuple")
        if type(self.assessments) is not tuple:
            raise TypeError("assessments must be a tuple")
        if type(self.plan) is not SourceUsePlanAccount:
            raise TypeError("plan must be exactly SourceUsePlanAccount")
        if type(self.occurrences) is not tuple:
            raise TypeError("occurrences must be a tuple")
        if any(type(item) is not SourceWorkBindingAssessment for item in self.work_binding_assessments):
            raise TypeError("work_binding_assessments must contain exact SourceWorkBindingAssessment values")
        if any(type(item) is not SourceUseDeclaration for item in self.declarations):
            raise TypeError("declarations must contain exact SourceUseDeclaration values")
        if any(type(item) is not SourceUseAssessment for item in self.assessments):
            raise TypeError("assessments must contain exact SourceUseAssessment values")
        if any(type(item) is not SourceUseOccurrence for item in self.occurrences):
            raise TypeError("occurrences must contain exact SourceUseOccurrence values")


def _index_unique(
    residuals: list[SourceHistoryResidual],
    *,
    items: tuple[_T, ...],
    id_of: Callable[[_T], str],
    label: str,
) -> dict[str, _T]:
    indexed: dict[str, _T] = {}
    for item in items:
        item_id = id_of(item)
        if type(item_id) is not str:
            raise TypeError(f"{label} id must be str")
        if item_id in indexed:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_DUPLICATE_ID,
                    item_id,
                    f"{label} id appears more than once in the supplied account",
                )
            )
            continue
        indexed[item_id] = item
    return indexed


def _supersession_cycles(
    residuals: list[SourceHistoryResidual],
    *,
    by_id: dict[str, _T],
    predecessor_attr: str,
    subject_label: str,
) -> None:
    """Emit residuals for supersession cycles in one account."""

    for start_id in by_id:
        seen: list[str] = []
        current: str | None = start_id
        visiting: set[str] = set()
        while current is not None:
            if current in visiting:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_SUPERSESSION_CYCLE,
                        current,
                        f"{subject_label} supersession cycle",
                        tuple(seen),
                    )
                )
                break
            if current not in by_id:
                break
            visiting.add(current)
            seen.append(current)
            predecessor = getattr(by_id[current], predecessor_attr)
            current = predecessor if type(predecessor) is str else None


def _current_ids(
    by_id: dict[str, _T],
    *,
    predecessor_attr: str,
) -> set[str]:
    superseded: set[str] = set()
    for item in by_id.values():
        predecessor = getattr(item, predecessor_attr)
        if type(predecessor) is str:
            superseded.add(predecessor)
    return set(by_id) - superseded


def _repetition_cycle(
    residuals: list[SourceHistoryResidual],
    occurrence: SourceUseOccurrence,
    occurrences_by_id: dict[str, SourceUseOccurrence],
) -> None:
    seen: list[str] = []
    current: str | None = occurrence.occurrence_id()
    visiting: set[str] = set()
    while current is not None:
        if current in visiting:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_REPETITION_CYCLE,
                    occurrence.occurrence_id(),
                    "repeated occurrence chain is cyclic",
                    tuple(seen),
                )
            )
            return
        row = occurrences_by_id.get(current)
        if row is None:
            return
        visiting.add(current)
        seen.append(current)
        current = row.repeated_from_occurrence_id


def check_source_use_closure(
    closure_input: SourceUseClosureInput,
) -> tuple[SourceHistoryResidual, ...]:
    """Referential closure over source-use / work-binding / plan accounts.

    Pairwise field-equality is insufficient: a fabricated hash duplicated across
    declaration, assessment, and occurrence must still fail here as unresolved.
    """

    if type(closure_input) is not SourceUseClosureInput:
        raise TypeError("closure_input must be exactly SourceUseClosureInput")
    residuals: list[SourceHistoryResidual] = []
    account = closure_input.source_account
    plan = closure_input.plan

    bindings_by_id = _index_unique(
        residuals,
        items=closure_input.work_binding_assessments,
        id_of=SourceWorkBindingAssessment.assessment_id,
        label="work-binding assessment",
    )
    declarations_by_id = _index_unique(
        residuals,
        items=closure_input.declarations,
        id_of=SourceUseDeclaration.declaration_id,
        label="source-use declaration",
    )
    assessments_by_id = _index_unique(
        residuals,
        items=closure_input.assessments,
        id_of=SourceUseAssessment.assessment_id,
        label="source-use assessment",
    )
    occurrences_by_id = _index_unique(
        residuals,
        items=closure_input.occurrences,
        id_of=SourceUseOccurrence.occurrence_id,
        label="source-use occurrence",
    )

    for binding_id, binding in bindings_by_id.items():
        residuals.extend(check_source_work_binding_assessment(account, binding))
        predecessor = binding.supersedes_assessment_id
        if predecessor is not None and predecessor not in bindings_by_id:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_SUPERSESSION_UNRESOLVED,
                    binding_id,
                    "work-binding assessment supersedes an unknown assessment",
                    (predecessor,),
                )
            )
    _supersession_cycles(
        residuals,
        by_id=bindings_by_id,
        predecessor_attr="supersedes_assessment_id",
        subject_label="work-binding",
    )
    current_bindings = _current_ids(bindings_by_id, predecessor_attr="supersedes_assessment_id")

    for declaration_id, declaration in declarations_by_id.items():
        binding_id = declaration.work_binding_assessment_id
        if binding_id not in bindings_by_id:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_WORK_BINDING_UNRESOLVED,
                    declaration_id,
                    "declaration names a work-binding assessment outside the supplied account",
                    (binding_id,),
                )
            )
        elif binding_id not in current_bindings:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_ASSESSMENT_NOT_CURRENT,
                    declaration_id,
                    "declaration closes over a superseded work-binding assessment",
                    (binding_id,),
                )
            )
        head = account.account_head()
        if declaration.source_account_head != head.source_ledger_head:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_ACCOUNT_HEAD_MISMATCH,
                    declaration_id,
                    "declaration was evaluated at a different account head",
                    (str(declaration.source_account_head), str(head.source_ledger_head)),
                )
            )
        if declaration.source_account_root != head.source_account_root:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_ACCOUNT_ROOT_MISMATCH,
                    declaration_id,
                    "declaration does not close over the account root",
                    (declaration.source_account_root, head.source_account_root),
                )
            )
        revision = account.revision_map().get(declaration.revision_id)
        if revision is None:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_REVISION_UNKNOWN,
                    declaration_id,
                    "declaration names a revision outside the retained account",
                    (declaration.revision_id,),
                )
            )
        else:
            if revision.coordinate_id != declaration.coordinate_id:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_COORDINATE_MISMATCH,
                        declaration_id,
                        "declaration coordinate does not close over the revision",
                        (declaration.coordinate_id, revision.coordinate_id),
                    )
                )
            if revision.manifestation_id != declaration.manifestation_id:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_MANIFESTATION_MISMATCH,
                        declaration_id,
                        "declaration manifestation does not close over the revision",
                        (declaration.manifestation_id, revision.manifestation_id),
                    )
                )

    for assessment_id, assessment in assessments_by_id.items():
        declaration = declarations_by_id.get(assessment.declaration_id)
        if declaration is None:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_DECLARATION_UNRESOLVED,
                    assessment_id,
                    "assessment names a declaration outside the supplied account",
                    (assessment.declaration_id,),
                )
            )
        else:
            residuals.extend(_check_source_use_assessment(account, declaration, assessment))
        binding_id = assessment.work_binding_assessment_id
        if binding_id not in bindings_by_id:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_WORK_BINDING_UNRESOLVED,
                    assessment_id,
                    "assessment names a work-binding assessment outside the supplied account",
                    (binding_id,),
                )
            )
        predecessor = assessment.supersedes_assessment_id
        if predecessor is not None and predecessor not in assessments_by_id:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_SUPERSESSION_UNRESOLVED,
                    assessment_id,
                    "assessment supersedes an unknown assessment",
                    (predecessor,),
                )
            )
    _supersession_cycles(
        residuals,
        by_id=assessments_by_id,
        predecessor_attr="supersedes_assessment_id",
        subject_label="source-use assessment",
    )
    current_assessments = _current_ids(
        assessments_by_id, predecessor_attr="supersedes_assessment_id"
    )

    actual_occurrence_ids = set(occurrences_by_id)
    expected_occurrence_ids = set(plan.occurrence_ids)
    if actual_occurrence_ids != expected_occurrence_ids:
        missing = tuple(sorted(expected_occurrence_ids - actual_occurrence_ids))
        surplus = tuple(sorted(actual_occurrence_ids - expected_occurrence_ids))
        residuals.append(
            _residual(
                SourceResidualCode.SOURCE_USE_PLAN_MEMBERSHIP,
                plan.plan_id,
                "occurrence universe does not match the plan account exactly",
                missing + surplus,
            )
        )

    declaration_occurrence_counts: dict[str, int] = {
        declaration_id: 0 for declaration_id in declarations_by_id
    }
    for occurrence_id, occurrence in occurrences_by_id.items():
        if occurrence.plan_id != plan.plan_id or occurrence.plan_root != plan.plan_root:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_PLAN_MISMATCH,
                    occurrence_id,
                    "occurrence does not close over the supplied plan account",
                    (occurrence.plan_id, occurrence.plan_root, plan.plan_id, plan.plan_root),
                )
            )
        declaration = declarations_by_id.get(occurrence.declaration_id)
        assessment = assessments_by_id.get(occurrence.assessment_id)
        if declaration is None:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_DECLARATION_UNRESOLVED,
                    occurrence_id,
                    "occurrence names a declaration outside the supplied account",
                    (occurrence.declaration_id,),
                )
            )
        if assessment is None:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_ASSESSMENT_UNRESOLVED,
                    occurrence_id,
                    "occurrence names an assessment outside the supplied account",
                    (occurrence.assessment_id,),
                )
            )
        elif occurrence.assessment_id not in current_assessments:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_ASSESSMENT_NOT_CURRENT,
                    occurrence_id,
                    "occurrence closes over a superseded source-use assessment",
                    (occurrence.assessment_id,),
                )
            )
        if occurrence.work_binding_assessment_id not in bindings_by_id:
            residuals.append(
                _residual(
                    SourceResidualCode.SOURCE_USE_WORK_BINDING_UNRESOLVED,
                    occurrence_id,
                    "occurrence names a work-binding assessment outside the supplied account",
                    (occurrence.work_binding_assessment_id,),
                )
            )
        if declaration is not None and assessment is not None:
            residuals.extend(_check_source_use_occurrence(declaration, assessment, occurrence))
            declaration_occurrence_counts[declaration.declaration_id()] = (
                declaration_occurrence_counts.get(declaration.declaration_id(), 0) + 1
            )
        for edge_id in occurrence.alternative_occurrence_ids:
            peer = occurrences_by_id.get(edge_id)
            if peer is None:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_OCCURRENCE_UNRESOLVED,
                        occurrence_id,
                        "alternative occurrence is outside the plan universe",
                        (edge_id,),
                    )
                )
            elif peer.plan_id != plan.plan_id or peer.plan_root != plan.plan_root:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_PLAN_MEMBERSHIP,
                        occurrence_id,
                        "alternative occurrence is not in the same plan universe",
                        (edge_id,),
                    )
                )
        for edge_id in occurrence.excluded_occurrence_ids:
            peer = occurrences_by_id.get(edge_id)
            if peer is None:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_OCCURRENCE_UNRESOLVED,
                        occurrence_id,
                        "excluded occurrence is outside the plan universe",
                        (edge_id,),
                    )
                )
            elif peer.plan_id != plan.plan_id or peer.plan_root != plan.plan_root:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_PLAN_MEMBERSHIP,
                        occurrence_id,
                        "excluded occurrence is not in the same plan universe",
                        (edge_id,),
                    )
                )
        if occurrence.repeated_from_occurrence_id is not None:
            predecessor = occurrences_by_id.get(occurrence.repeated_from_occurrence_id)
            if predecessor is None:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_OCCURRENCE_UNRESOLVED,
                        occurrence_id,
                        "repeated-from occurrence is outside the plan universe",
                        (occurrence.repeated_from_occurrence_id,),
                    )
                )
            else:
                if predecessor.plan_id != plan.plan_id or predecessor.plan_root != plan.plan_root:
                    residuals.append(
                        _residual(
                            SourceResidualCode.SOURCE_USE_PLAN_MEMBERSHIP,
                            occurrence_id,
                            "repeated-from occurrence is not in the same plan universe",
                            (occurrence.repeated_from_occurrence_id,),
                        )
                    )
                for name, expected, actual in (
                    ("subject_id", predecessor.subject_id, occurrence.subject_id),
                    ("use_kind", predecessor.use_kind, occurrence.use_kind),
                    ("proposition", predecessor.proposition, occurrence.proposition),
                    ("state_root", predecessor.state_root, occurrence.state_root),
                    ("policy_id", predecessor.policy_id, occurrence.policy_id),
                ):
                    if expected != actual:
                        residuals.append(
                            _residual(
                                SourceResidualCode.SOURCE_USE_REPETITION_CONTEXT_MISMATCH,
                                occurrence_id,
                                f"repeated occurrence {name} is not context-equivalent to its predecessor",
                                (str(expected), str(actual)),
                            )
                        )
            _repetition_cycle(residuals, occurrence, occurrences_by_id)

    if (
        plan.multiplicity_policy
        is SourceUseMultiplicityPolicy.EXACTLY_ONE_OCCURRENCE_PER_DECLARATION
    ):
        for declaration_id, count in declaration_occurrence_counts.items():
            if count == 0:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_DECLARATION_WITHOUT_DISPOSITION,
                        declaration_id,
                        "declaration has no terminal occurrence disposition in the plan",
                    )
                )
            elif count != 1:
                residuals.append(
                    _residual(
                        SourceResidualCode.SOURCE_USE_MULTIPLICITY_INVALID,
                        declaration_id,
                        "declaration has multiple plan occurrences under exactly-one policy",
                        (str(count),),
                    )
                )
    return tuple(residuals)


__all__ = [
    "SourceUseAssessment",
    "SourceUseAssessmentVerdict",
    "SourceUseClosureInput",
    "SourceUseDeclaration",
    "SourceUseKind",
    "SourceUseMultiplicityPolicy",
    "SourceUseOccurrence",
    "SourceUseOccurrenceStatus",
    "SourceUsePlanAccount",
    "check_source_use_closure",
]
