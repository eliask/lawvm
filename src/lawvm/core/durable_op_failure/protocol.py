"""Typed failure-account interface for durable, side-effecting operations.

Pro 21e §21 intervention: each side-effecting waist needs an attempt
identity, idempotency key, durable disposition, retry class, and recovery
procedure — implemented as a shared *account interface*, not one global
status enum.

PY-716: a boundary retry preserves the exact subject/operation, carries
attempt accounting, and must not invent a second proposition or silently
duplicate side effects when an idempotency key is available.  Uncertain
completion surfaces as ``SideEffectStatus.UNKNOWN``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash

DURABLE_OP_FAILURE_PROTOCOL_ID: Final[str] = "lawvm.durable_op_failure.protocol.v1"
_ATTEMPT_DOMAIN: Final[str] = "durable_op_attempt"
_ACCOUNT_DOMAIN: Final[str] = "durable_op_failure_account"
_RESIDUAL_DOMAIN: Final[str] = "durable_op_failure_residual"
_IDEMPOTENCY_DOMAIN: Final[str] = "durable_op_idempotency"
_RECOVERY_DOMAIN: Final[str] = "durable_op_recovery"


class DurableOpFailureError(ValueError):
    """Malformed durable-op failure carrier or protocol misuse."""


class RetryClass(StrEnum):
    """Whether a failed attempt may be retried under the same proposition.

    Not a universal outcome enum — owners declare the retry class of the
    *operation contract*, independent of one attempt's disposition.
    """

    SAFE_TO_RETRY = "safe_to_retry"
    AT_LEAST_ONCE = "at_least_once"
    EXACTLY_ONCE_REQUIRED = "exactly_once_required"
    NEVER_RETRY = "never_retry"
    UNKNOWN_UNTIL_RECOVERY = "unknown_until_recovery"


class DurableDisposition(StrEnum):
    """Durable account outcome for one attempt (owner-local projection)."""

    COMPLETED = "completed"
    IDEMPOTENT_REPLAY = "idempotent_replay"
    REJECTED = "rejected"
    BLOCKED = "blocked"
    CANCELLED_PARTIAL = "cancelled_partial"
    CONFLICT = "conflict"


class SideEffectStatus(StrEnum):
    """Whether external side effects are known to have applied.

    ``UNKNOWN`` is required when a failure leaves completion uncertain
    (PY-716); it is not success and not absence.
    """

    NONE = "none"
    APPLIED = "applied"
    UNKNOWN = "unknown"


class DurableOpFailureResidualCode(StrEnum):
    """Closed residual vocabulary for durable-op failure accounts."""

    IDEMPOTENCY_KEY_SUBJECT_CONFLICT = "idempotency_key_subject_conflict"
    RETRY_CHANGES_PROPOSITION = "retry_changes_proposition"
    RETRY_WITHOUT_RECOVERY_ON_UNKNOWN = "retry_without_recovery_on_unknown"
    EXACTLY_ONCE_DUPLICATE_ATTEMPT = "exactly_once_duplicate_attempt"
    NEVER_RETRY_VIOLATION = "never_retry_violation"
    MISSING_ATTEMPT_IDENTITY = "missing_attempt_identity"
    MISSING_IDEMPOTENCY_KEY = "missing_idempotency_key"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"


def _require_text(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise DurableOpFailureError(f"{field_name} must be exactly str")
    if value != nfc(value) or value != value.strip():
        raise DurableOpFailureError(f"{field_name} must be stripped NFC text")
    if not allow_empty and not value:
        raise DurableOpFailureError(f"{field_name} must be non-empty")
    return value


def _require_hash(value: JsonValue, field_name: str) -> str:
    text = _require_text(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise DurableOpFailureError(f"{field_name} must be a sha256: content hash")
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise DurableOpFailureError(f"{field_name} has non-hex digest text") from exc
    return text


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AttemptIdentity:
    """Identity of one attempt at an exact durable-op subject."""

    waist_id: str
    subject_root: str
    operation_root: str
    attempt_ordinal: int
    policy_root: str
    attempt_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "waist_id", _require_text(self.waist_id, "waist_id"))
        object.__setattr__(
            self, "subject_root", _require_hash(self.subject_root, "subject_root")
        )
        object.__setattr__(
            self, "operation_root", _require_hash(self.operation_root, "operation_root")
        )
        if type(self.attempt_ordinal) is not int or self.attempt_ordinal < 1:
            raise DurableOpFailureError("attempt_ordinal must be a positive int")
        object.__setattr__(
            self, "policy_root", _require_hash(self.policy_root, "policy_root")
        )
        object.__setattr__(self, "attempt_id", derive_attempt_id(self))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.durable_op_failure.attempt.internal.v0",
            "waist_id": self.waist_id,
            "subject_root": self.subject_root,
            "operation_root": self.operation_root,
            "attempt_ordinal": self.attempt_ordinal,
            "policy_root": self.policy_root,
            "attempt_id": self.attempt_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def derive_attempt_id(identity: AttemptIdentity) -> str:
    """Derive attempt_id from the exact subject/operation/ordinal/policy roots."""

    return leaf_hash(
        _ATTEMPT_DOMAIN,
        {
            "schema": "lawvm.durable_op_failure.attempt.internal.v0",
            "waist_id": identity.waist_id,
            "subject_root": identity.subject_root,
            "operation_root": identity.operation_root,
            "attempt_ordinal": identity.attempt_ordinal,
            "policy_root": identity.policy_root,
        },
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IdempotencyBinding:
    """Caller idempotency key bound to one exact durable-op subject."""

    key: str
    subject_root: str
    operation_root: str
    binding_id: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "key", _require_text(self.key, "idempotency.key"))
        object.__setattr__(
            self, "subject_root", _require_hash(self.subject_root, "subject_root")
        )
        object.__setattr__(
            self, "operation_root", _require_hash(self.operation_root, "operation_root")
        )
        object.__setattr__(
            self,
            "binding_id",
            leaf_hash(
                _IDEMPOTENCY_DOMAIN,
                {
                    "schema": "lawvm.durable_op_failure.idempotency.internal.v0",
                    "key": self.key,
                    "subject_root": self.subject_root,
                    "operation_root": self.operation_root,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.durable_op_failure.idempotency.internal.v0",
            "key": self.key,
            "subject_root": self.subject_root,
            "operation_root": self.operation_root,
            "binding_id": self.binding_id,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RecoveryProcedure:
    """Named recovery procedure for uncertain or cancelled attempts.

    The procedure id is an account/evidence coordinate, not executable
    authority and not a permit to mutate legal state.
    """

    procedure_id: str
    detail: str
    recovery_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "procedure_id", _require_text(self.procedure_id, "procedure_id")
        )
        object.__setattr__(self, "detail", _require_text(self.detail, "detail"))
        object.__setattr__(
            self,
            "recovery_root",
            leaf_hash(
                _RECOVERY_DOMAIN,
                {
                    "schema": "lawvm.durable_op_failure.recovery.internal.v0",
                    "procedure_id": self.procedure_id,
                    "detail": self.detail,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.durable_op_failure.recovery.internal.v0",
            "procedure_id": self.procedure_id,
            "detail": self.detail,
            "recovery_root": self.recovery_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DurableOpFailureResidual:
    """One retained disagreement on a durable-op failure account."""

    code: DurableOpFailureResidualCode
    subject: str
    detail: str
    references: tuple[str, ...] = ()
    blocking: bool = True
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, DurableOpFailureResidualCode):
            raise DurableOpFailureError(
                "DurableOpFailureResidual.code must DurableOpFailureResidualCode"
            )
        _require_text(self.subject, "DurableOpFailureResidual.subject")
        _require_text(self.detail, "DurableOpFailureResidual.detail")
        references = tuple(
            sorted(
                {
                    _require_text(value, "DurableOpFailureResidual.references[]")
                    for value in self.references
                }
            )
        )
        object.__setattr__(self, "references", references)
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                _RESIDUAL_DOMAIN,
                {
                    "schema": "lawvm.durable_op_failure.residual.internal.v0",
                    "code": self.code.value,
                    "subject": self.subject,
                    "detail": self.detail,
                    "references": list(self.references),
                    "blocking": self.blocking,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.durable_op_failure.residual.internal.v0",
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "references": list(self.references),
            "blocking": self.blocking,
            "residual_id": self.residual_id,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DurableOpFailureAccount:
    """Shared failure-account record for one durable-op attempt.

    Owners project family-local status from these fields; they must not
    collapse every waist into one global status enum.
    """

    attempt: AttemptIdentity
    retry_class: RetryClass
    disposition: DurableDisposition
    side_effect_status: SideEffectStatus
    idempotency: IdempotencyBinding | None = None
    recovery: RecoveryProcedure | None = None
    residuals: tuple[DurableOpFailureResidual, ...] = ()
    prior_attempt_id: str = ""
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.attempt) is not AttemptIdentity:
            raise DurableOpFailureError("attempt must AttemptIdentity")
        if not isinstance(self.retry_class, RetryClass):
            raise DurableOpFailureError("retry_class must RetryClass")
        if not isinstance(self.disposition, DurableDisposition):
            raise DurableOpFailureError("disposition must DurableDisposition")
        if not isinstance(self.side_effect_status, SideEffectStatus):
            raise DurableOpFailureError("side_effect_status must SideEffectStatus")
        if self.idempotency is not None and type(self.idempotency) is not IdempotencyBinding:
            raise DurableOpFailureError("idempotency must IdempotencyBinding|None")
        if self.recovery is not None and type(self.recovery) is not RecoveryProcedure:
            raise DurableOpFailureError("recovery must RecoveryProcedure|None")
        if type(self.residuals) is not tuple:
            raise DurableOpFailureError("residuals must be exactly tuple")
        for residual in self.residuals:
            if type(residual) is not DurableOpFailureResidual:
                raise DurableOpFailureError(
                    "residuals members must DurableOpFailureResidual"
                )
        if self.prior_attempt_id:
            object.__setattr__(
                self,
                "prior_attempt_id",
                _require_hash(self.prior_attempt_id, "prior_attempt_id"),
            )
        if self.idempotency is not None:
            if self.idempotency.subject_root != self.attempt.subject_root:
                raise DurableOpFailureError(
                    "idempotency.subject_root must equal attempt.subject_root"
                )
            if self.idempotency.operation_root != self.attempt.operation_root:
                raise DurableOpFailureError(
                    "idempotency.operation_root must equal attempt.operation_root"
                )
        object.__setattr__(self, "account_root", leaf_hash(_ACCOUNT_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.durable_op_failure.account.internal.v0",
            "protocol_id": DURABLE_OP_FAILURE_PROTOCOL_ID,
            "attempt": self.attempt.to_canonical_dict(),
            "retry_class": self.retry_class.value,
            "disposition": self.disposition.value,
            "side_effect_status": self.side_effect_status.value,
            "idempotency": (
                None if self.idempotency is None else self.idempotency.to_canonical_dict()
            ),
            "recovery": None if self.recovery is None else self.recovery.to_canonical_dict(),
            "residuals": [residual.to_canonical_dict() for residual in self.residuals],
            "prior_attempt_id": self.prior_attempt_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "account_root": self.account_root}

    @property
    def claims_success(self) -> bool:
        """True only for completed or explicit idempotent replay with applied/none effects."""

        if self.residuals and any(residual.blocking for residual in self.residuals):
            return False
        if self.disposition not in {
            DurableDisposition.COMPLETED,
            DurableDisposition.IDEMPOTENT_REPLAY,
        }:
            return False
        return self.side_effect_status in {
            SideEffectStatus.APPLIED,
            SideEffectStatus.NONE,
        }


def _residual(
    code: DurableOpFailureResidualCode,
    subject: str,
    detail: str,
    *references: str,
) -> DurableOpFailureResidual:
    return DurableOpFailureResidual(
        code=code,
        subject=subject,
        detail=detail,
        references=tuple(references),
    )


def record_durable_op_attempt(
    *,
    attempt: AttemptIdentity,
    retry_class: RetryClass,
    disposition: DurableDisposition,
    side_effect_status: SideEffectStatus,
    idempotency: IdempotencyBinding | None = None,
    recovery: RecoveryProcedure | None = None,
    prior_account: DurableOpFailureAccount | None = None,
) -> DurableOpFailureAccount:
    """Record one attempt disposition under the shared failure-account interface.

    Does not mint replay authority.  Blocking residuals force a non-success
    disposition when the caller would otherwise over-claim completion.
    """

    residuals: list[DurableOpFailureResidual] = []
    prior_attempt_id = ""
    if prior_account is not None:
        if type(prior_account) is not DurableOpFailureAccount:
            raise DurableOpFailureError("prior_account must DurableOpFailureAccount")
        prior_attempt_id = prior_account.attempt.attempt_id
        if (
            prior_account.attempt.subject_root != attempt.subject_root
            or prior_account.attempt.operation_root != attempt.operation_root
            or prior_account.attempt.waist_id != attempt.waist_id
        ):
            residuals.append(
                _residual(
                    DurableOpFailureResidualCode.RETRY_CHANGES_PROPOSITION,
                    attempt.attempt_id,
                    "retry attempt changed waist/subject/operation roots",
                    prior_account.attempt.attempt_id,
                )
            )
            disposition = DurableDisposition.BLOCKED
            side_effect_status = SideEffectStatus.UNKNOWN
        if (
            prior_account.side_effect_status is SideEffectStatus.UNKNOWN
            and recovery is None
            and disposition
            in {DurableDisposition.COMPLETED, DurableDisposition.IDEMPOTENT_REPLAY}
        ):
            residuals.append(
                _residual(
                    DurableOpFailureResidualCode.RETRY_WITHOUT_RECOVERY_ON_UNKNOWN,
                    attempt.attempt_id,
                    "retry after UNKNOWN side effects requires a named recovery procedure",
                    prior_account.attempt.attempt_id,
                )
            )
            disposition = DurableDisposition.BLOCKED
            side_effect_status = SideEffectStatus.UNKNOWN
        if retry_class is RetryClass.NEVER_RETRY and attempt.attempt_ordinal > 1:
            residuals.append(
                _residual(
                    DurableOpFailureResidualCode.NEVER_RETRY_VIOLATION,
                    attempt.attempt_id,
                    "operation contract forbids retry",
                    prior_account.attempt.attempt_id,
                )
            )
            disposition = DurableDisposition.BLOCKED
        if (
            retry_class is RetryClass.EXACTLY_ONCE_REQUIRED
            and prior_account.disposition
            in {DurableDisposition.COMPLETED, DurableDisposition.IDEMPOTENT_REPLAY}
            and prior_account.side_effect_status is SideEffectStatus.APPLIED
        ):
            residuals.append(
                _residual(
                    DurableOpFailureResidualCode.EXACTLY_ONCE_DUPLICATE_ATTEMPT,
                    attempt.attempt_id,
                    "exactly-once contract already recorded an applied completion",
                    prior_account.attempt.attempt_id,
                )
            )
            disposition = DurableDisposition.CONFLICT
            side_effect_status = SideEffectStatus.UNKNOWN

    if (
        retry_class
        in {RetryClass.AT_LEAST_ONCE, RetryClass.EXACTLY_ONCE_REQUIRED}
        and idempotency is None
        and disposition
        in {DurableDisposition.COMPLETED, DurableDisposition.IDEMPOTENT_REPLAY}
    ):
        residuals.append(
            _residual(
                DurableOpFailureResidualCode.MISSING_IDEMPOTENCY_KEY,
                attempt.attempt_id,
                "at-least-once / exactly-once durable writes require an idempotency key",
            )
        )
        disposition = DurableDisposition.BLOCKED
        side_effect_status = SideEffectStatus.UNKNOWN

    return DurableOpFailureAccount(
        attempt=attempt,
        retry_class=retry_class,
        disposition=disposition,
        side_effect_status=side_effect_status,
        idempotency=idempotency,
        recovery=recovery,
        residuals=tuple(residuals),
        prior_attempt_id=prior_attempt_id,
    )


def resolve_idempotent_retry(
    *,
    prior_account: DurableOpFailureAccount,
    retry_attempt: AttemptIdentity,
    idempotency: IdempotencyBinding,
    known_bindings: Sequence[IdempotencyBinding] | Mapping[str, IdempotencyBinding] = (),
) -> DurableOpFailureAccount:
    """Resolve a retry that presents an idempotency key.

    Same key + same subject/operation → ``IDEMPOTENT_REPLAY`` with no new
    side-effect claim.  Same key + different subject/operation → hard
    conflict residual (must not look like success or absence).
    """

    if type(prior_account) is not DurableOpFailureAccount:
        raise DurableOpFailureError("prior_account must DurableOpFailureAccount")
    if type(idempotency) is not IdempotencyBinding:
        raise DurableOpFailureError("idempotency must IdempotencyBinding")

    bindings: dict[str, IdempotencyBinding] = {}
    if isinstance(known_bindings, Mapping):
        for key, value in known_bindings.items():
            if type(key) is not str:
                raise DurableOpFailureError("known_bindings keys must be str")
            if type(value) is not IdempotencyBinding:
                raise DurableOpFailureError(
                    "known_bindings values must IdempotencyBinding"
                )
            bindings[key] = value
    else:
        for binding in known_bindings:
            if type(binding) is not IdempotencyBinding:
                raise DurableOpFailureError(
                    "known_bindings members must IdempotencyBinding"
                )
            bindings[binding.key] = binding
    if prior_account.idempotency is not None:
        bindings.setdefault(prior_account.idempotency.key, prior_account.idempotency)

    existing = bindings.get(idempotency.key)
    if existing is not None and (
        existing.subject_root != idempotency.subject_root
        or existing.operation_root != idempotency.operation_root
    ):
        residual = _residual(
            DurableOpFailureResidualCode.IDEMPOTENCY_KEY_SUBJECT_CONFLICT,
            idempotency.binding_id,
            "idempotency key reused for a different subject/operation",
            existing.binding_id,
            existing.subject_root,
            idempotency.subject_root,
        )
        return DurableOpFailureAccount(
            attempt=retry_attempt,
            retry_class=prior_account.retry_class,
            disposition=DurableDisposition.CONFLICT,
            side_effect_status=SideEffectStatus.UNKNOWN,
            idempotency=idempotency,
            recovery=None,
            residuals=(residual,),
            prior_attempt_id=prior_account.attempt.attempt_id,
        )

    if (
        prior_account.idempotency is not None
        and prior_account.idempotency.key == idempotency.key
        and prior_account.idempotency.subject_root == idempotency.subject_root
        and prior_account.idempotency.operation_root == idempotency.operation_root
        and prior_account.disposition
        in {DurableDisposition.COMPLETED, DurableDisposition.IDEMPOTENT_REPLAY}
        and prior_account.claims_success
    ):
        return DurableOpFailureAccount(
            attempt=retry_attempt,
            retry_class=prior_account.retry_class,
            disposition=DurableDisposition.IDEMPOTENT_REPLAY,
            side_effect_status=SideEffectStatus.NONE,
            idempotency=idempotency,
            recovery=None,
            residuals=(),
            prior_attempt_id=prior_account.attempt.attempt_id,
        )

    return record_durable_op_attempt(
        attempt=retry_attempt,
        retry_class=prior_account.retry_class,
        disposition=DurableDisposition.COMPLETED,
        side_effect_status=SideEffectStatus.APPLIED,
        idempotency=idempotency,
        prior_account=prior_account,
    )
