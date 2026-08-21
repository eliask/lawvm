"""Internal.v0 carriers for exact whole-node REPLACE reference semantics.

Non-authorizing translation-validation account.  Acceptance never grants
mutation, replay, portable permit, publication, or serving authority.
"""

from dataclasses import dataclass
from typing import ClassVar, Final, TypeAlias

from lawvm.core.exact_node_replace_check.carriers import (
    AddressPath,
    ExactNodeReplaceTransition,
)

SCHEMA_ID: Final[str] = "lawvm.exact_node_replace_reference_semantics.internal.v0"
PROTOCOL_ID: Final[str] = (
    "lawvm.exact_node_replace_translation_validation.internal.v0"
)
REFERENCE_ID: Final[str] = "lawvm.core.exact_node_replace_translation.reference"
VALIDATOR_ID: Final[str] = "lawvm.core.exact_node_replace_translation.validate"


def _require_nonempty_text(value: object, *, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise ValueError(f"{field_name} must be non-empty canonical text")
    return value


def _require_address_path(value: object, *, field_name: str) -> AddressPath:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple")
    steps: list[tuple[str, str]] = []
    for index, step in enumerate(value):
        if type(step) is not tuple or len(step) != 2:
            raise TypeError(f"{field_name}[{index}] must be an exact (kind, label) pair")
        kind_value = step[0]
        label_value = step[1]
        if type(kind_value) is not str or type(label_value) is not str:
            raise TypeError(f"{field_name}[{index}] must be an exact (kind, label) pair")
        if (
            not kind_value
            or kind_value != kind_value.strip()
            or label_value != label_value.strip()
        ):
            raise ValueError(f"{field_name}[{index}] must be canonical kind/label text")
        steps.append((kind_value, label_value))
    return tuple(steps)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClosedReplaceReferenceExpectation:
    """Constructive postconditions for one closed exact whole-node REPLACE.

    Derived from ``(operation, before)`` alone — deliberately does not consume
    after-state, receipt, footprint, or identity witnesses.  That keeps the
    reference trust cut generative rather than relational.
    """

    schema_id: str = SCHEMA_ID
    subject_path: AddressPath
    required_after_subject_root: str
    before_subject_root: str

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.schema_id != SCHEMA_ID:
            raise ValueError("schema_id is not caller-selectable")
        object.__setattr__(
            self,
            "subject_path",
            _require_address_path(self.subject_path, field_name="subject_path"),
        )
        object.__setattr__(
            self,
            "required_after_subject_root",
            _require_nonempty_text(
                self.required_after_subject_root,
                field_name="required_after_subject_root",
            ),
        )
        object.__setattr__(
            self,
            "before_subject_root",
            _require_nonempty_text(
                self.before_subject_root,
                field_name="before_subject_root",
            ),
        )
        if not self.subject_path:
            raise ValueError("subject_path must not be the empty root path")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReferenceHolds:
    """Produced transition matches the closed REPLACE reference expectation."""

    detail: str = "closed exact whole-node REPLACE reference holds"
    reference_id: str = REFERENCE_ID
    schema_id: str = SCHEMA_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.reference_id != REFERENCE_ID:
            raise ValueError("reference_id is not caller-selectable")
        if self.schema_id != SCHEMA_ID:
            raise ValueError("schema_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReferenceReject:
    """Typed residual: transition fails the constructive reference cut."""

    detail: str
    residual_kind: str
    reference_id: str = REFERENCE_ID
    schema_id: str = SCHEMA_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        _require_nonempty_text(self.residual_kind, field_name="residual_kind")
        if self.reference_id != REFERENCE_ID:
            raise ValueError("reference_id is not caller-selectable")
        if self.schema_id != SCHEMA_ID:
            raise ValueError("schema_id is not caller-selectable")


ReferenceMatchResult: TypeAlias = ReferenceHolds | ReferenceReject


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TranslationCutsAgree:
    """Production checker and reference cut both accept the same transition."""

    detail: str = "production checker and reference semantics agree"
    protocol_id: str = PROTOCOL_ID
    validator_id: str = VALIDATOR_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")
        if self.validator_id != VALIDATOR_ID:
            raise ValueError("validator_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TranslationCutDivergence:
    """Typed residual: production cut and reference cut disagree."""

    detail: str
    production_disposition: str
    reference_disposition: str
    protocol_id: str = PROTOCOL_ID
    validator_id: str = VALIDATOR_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        _require_nonempty_text(
            self.production_disposition,
            field_name="production_disposition",
        )
        _require_nonempty_text(
            self.reference_disposition,
            field_name="reference_disposition",
        )
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")
        if self.validator_id != VALIDATOR_ID:
            raise ValueError("validator_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TranslationBothReject:
    """Both cuts reject — not a validated production-accepted transition."""

    detail: str
    production_disposition: str
    reference_disposition: str
    protocol_id: str = PROTOCOL_ID
    validator_id: str = VALIDATOR_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        _require_nonempty_text(
            self.production_disposition,
            field_name="production_disposition",
        )
        _require_nonempty_text(
            self.reference_disposition,
            field_name="reference_disposition",
        )
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")
        if self.validator_id != VALIDATOR_ID:
            raise ValueError("validator_id is not caller-selectable")


TranslationValidationResult: TypeAlias = (
    TranslationCutsAgree | TranslationCutDivergence | TranslationBothReject
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactNodeReplaceTranslationAccount:
    """Non-authorizing account of one differential translation validation."""

    transition: ExactNodeReplaceTransition
    production_result_name: str
    reference_result: ReferenceMatchResult
    validation: TranslationValidationResult
    protocol_id: str = PROTOCOL_ID
    schema_id: str = SCHEMA_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.transition) is not ExactNodeReplaceTransition:
            raise TypeError("transition must be exactly ExactNodeReplaceTransition")
        _require_nonempty_text(
            self.production_result_name,
            field_name="production_result_name",
        )
        if type(self.reference_result) not in (ReferenceHolds, ReferenceReject):
            raise TypeError("reference_result must be a ReferenceMatchResult")
        if type(self.validation) not in (
            TranslationCutsAgree,
            TranslationCutDivergence,
            TranslationBothReject,
        ):
            raise TypeError("validation must be a TranslationValidationResult")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")
        if self.schema_id != SCHEMA_ID:
            raise ValueError("schema_id is not caller-selectable")
