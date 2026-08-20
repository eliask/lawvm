"""Proposition-specific source-use declarations, assessments, and occurrences.

These carriers separate three facts that older source lanes often collapsed:
what a producer proposed, whether one exact source reading is fit for a
subject under one policy, and what one exact plan actually did with it.  All
three are evidence/state-account records only.  A positive assessment or
selected occurrence never grants replay or mutation authority.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, TypeAlias

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source_history import (
    SourceAccount,
    SourceHistoryResidual,
    SourceResidualCode,
)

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
            body["declaration_id"] = self.declaration_id
        return body

    @property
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
            if self.supersedes_assessment_id == self.assessment_id:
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
            body["assessment_id"] = self.assessment_id
        return body

    @property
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
            body["occurrence_id"] = self.occurrence_id
        return body

    @property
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


def check_source_use_assessment(
    account: SourceAccount,
    declaration: SourceUseDeclaration,
    assessment: SourceUseAssessment,
) -> tuple[SourceHistoryResidual, ...]:
    """Check an assessment against a declaration and exact source account."""

    if type(account) is not SourceAccount:
        raise TypeError("account must be exactly SourceAccount")
    if type(declaration) is not SourceUseDeclaration:
        raise TypeError("declaration must be exactly SourceUseDeclaration")
    if type(assessment) is not SourceUseAssessment:
        raise TypeError("assessment must be exactly SourceUseAssessment")
    residuals: list[SourceHistoryResidual] = []
    _compare(
        residuals,
        expected=declaration.declaration_id,
        actual=assessment.declaration_id,
        subject=assessment.assessment_id,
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
            subject=assessment.assessment_id,
            detail=f"assessment {name} differs from its declaration",
            code=SourceResidualCode.SOURCE_USE_DECLARATION_MISMATCH,
        )
    head = account.account_head
    _compare(
        residuals,
        expected=head.source_ledger_head,
        actual=assessment.source_account_head,
        subject=assessment.assessment_id,
        detail="source-use assessment was evaluated at a different account head",
        code=SourceResidualCode.SOURCE_USE_ACCOUNT_HEAD_MISMATCH,
    )
    _compare(
        residuals,
        expected=head.source_account_root,
        actual=assessment.source_account_root,
        subject=assessment.assessment_id,
        detail="source-use assessment does not close over the account root",
        code=SourceResidualCode.SOURCE_USE_ACCOUNT_ROOT_MISMATCH,
    )
    revision = account.revision_map.get(assessment.revision_id)
    if revision is None:
        residuals.append(
            _residual(
                SourceResidualCode.SOURCE_USE_REVISION_UNKNOWN,
                assessment.assessment_id,
                "source-use assessment names a revision outside the retained account",
                (assessment.revision_id,),
            )
        )
    else:
        _compare(
            residuals,
            expected=revision.coordinate_id,
            actual=assessment.coordinate_id,
            subject=assessment.assessment_id,
            detail="source-use assessment coordinate does not close over the revision",
            code=SourceResidualCode.SOURCE_USE_COORDINATE_MISMATCH,
        )
        _compare(
            residuals,
            expected=revision.manifestation_id,
            actual=assessment.manifestation_id,
            subject=assessment.assessment_id,
            detail="source-use assessment manifestation does not close over the revision",
            code=SourceResidualCode.SOURCE_USE_MANIFESTATION_MISMATCH,
        )
    return tuple(residuals)


def check_source_use_occurrence(
    declaration: SourceUseDeclaration,
    assessment: SourceUseAssessment,
    occurrence: SourceUseOccurrence,
) -> tuple[SourceHistoryResidual, ...]:
    """Check one plan-bound occurrence without selecting or authorizing it."""

    if type(declaration) is not SourceUseDeclaration:
        raise TypeError("declaration must be exactly SourceUseDeclaration")
    if type(assessment) is not SourceUseAssessment:
        raise TypeError("assessment must be exactly SourceUseAssessment")
    if type(occurrence) is not SourceUseOccurrence:
        raise TypeError("occurrence must be exactly SourceUseOccurrence")
    residuals: list[SourceHistoryResidual] = []
    _compare(
        residuals,
        expected=declaration.declaration_id,
        actual=occurrence.declaration_id,
        subject=occurrence.occurrence_id,
        detail="occurrence does not name the supplied declaration",
        code=SourceResidualCode.SOURCE_USE_OCCURRENCE_MISMATCH,
    )
    _compare(
        residuals,
        expected=assessment.assessment_id,
        actual=occurrence.assessment_id,
        subject=occurrence.occurrence_id,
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
            subject=occurrence.occurrence_id,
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
            subject=occurrence.occurrence_id,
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
                occurrence.occurrence_id,
                "selected source-use occurrence requires a fit assessment",
                (assessment.assessment_id, assessment.verdict.value),
            )
        )
    if occurrence.status is SourceUseOccurrenceStatus.REPLACED and not occurrence.alternative_occurrence_ids:
        residuals.append(
            _residual(
                SourceResidualCode.SOURCE_USE_OCCURRENCE_STATUS_INVALID,
                occurrence.occurrence_id,
                "replaced occurrence has no alternative disposition",
            )
        )
    return tuple(residuals)


__all__ = [
    "SourceUseAssessment",
    "SourceUseAssessmentVerdict",
    "SourceUseDeclaration",
    "SourceUseKind",
    "SourceUseOccurrence",
    "SourceUseOccurrenceStatus",
    "check_source_use_assessment",
    "check_source_use_occurrence",
]
