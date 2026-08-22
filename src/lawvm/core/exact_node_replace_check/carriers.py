"""Language-neutral carriers for exact whole-node REPLACE transition checks.

Inputs are hashes, address paths, footprint populations, and identity tokens.
They deliberately exclude FI AST nodes, live trees, and executor handles.
"""

from dataclasses import dataclass
from typing import ClassVar, Final, TypeAlias

AddressPath: TypeAlias = tuple[tuple[str, str], ...]

PROTOCOL_ID: Final[str] = "lawvm.exact_node_replace_check.v1"
CHECKER_ID: Final[str] = "lawvm.core.exact_node_replace_check"


def _is_sha256_digest(value: object) -> bool:
    return (
        type(value) is str
        and value.startswith("sha256:")
        and len(value) == 71
        and all(character in "0123456789abcdef" for character in value[7:])
    )


def _require_sha256(value: object, *, field_name: str) -> str:
    if type(value) is not str or not _is_sha256_digest(value):
        raise ValueError(f"{field_name} must be a lowercase sha256 digest")
    return value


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


def _require_path_population(
    value: object,
    *,
    field_name: str,
) -> tuple[AddressPath, ...]:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple")
    paths: list[AddressPath] = []
    seen: set[AddressPath] = set()
    for index, path in enumerate(value):
        normalized = _require_address_path(path, field_name=f"{field_name}[{index}]")
        if normalized in seen:
            raise ValueError(f"{field_name}[{index}] duplicates an earlier path")
        seen.add(normalized)
        paths.append(normalized)
    return tuple(paths)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClosedReplaceOperation:
    """Closed exact whole-node REPLACE subject as detached commitments."""

    operation_id: str
    subject_path: AddressPath
    payload_root: str
    replace_action_root: str
    operation_root: str

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "operation_id",
            _require_nonempty_text(self.operation_id, field_name="operation_id"),
        )
        object.__setattr__(
            self,
            "subject_path",
            _require_address_path(self.subject_path, field_name="subject_path"),
        )
        object.__setattr__(
            self,
            "payload_root",
            _require_sha256(self.payload_root, field_name="payload_root"),
        )
        object.__setattr__(
            self,
            "replace_action_root",
            _require_sha256(self.replace_action_root, field_name="replace_action_root"),
        )
        object.__setattr__(
            self,
            "operation_root",
            _require_sha256(self.operation_root, field_name="operation_root"),
        )
        if not self.subject_path:
            raise ValueError("subject_path must not be the empty root path")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactStateSnapshot:
    """Exact before/after state facts for one subject path."""

    state_root: str
    subject_path: AddressPath
    subject_root: str | None

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "state_root",
            _require_sha256(self.state_root, field_name="state_root"),
        )
        object.__setattr__(
            self,
            "subject_path",
            _require_address_path(self.subject_path, field_name="subject_path"),
        )
        if self.subject_root is not None:
            object.__setattr__(
                self,
                "subject_root",
                _require_sha256(self.subject_root, field_name="subject_root"),
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplaceTransitionReceipt:
    """Detached write receipt covering observed changed paths."""

    receipt_root: str
    operation_id: str
    changed_paths: tuple[AddressPath, ...]

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "receipt_root",
            _require_sha256(self.receipt_root, field_name="receipt_root"),
        )
        object.__setattr__(
            self,
            "operation_id",
            _require_nonempty_text(self.operation_id, field_name="operation_id"),
        )
        object.__setattr__(
            self,
            "changed_paths",
            _require_path_population(self.changed_paths, field_name="changed_paths"),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationFootprint:
    """Declared versus independently observed changed-path population."""

    declared_paths: tuple[AddressPath, ...]
    observed_paths: tuple[AddressPath, ...]
    population_complete: bool

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "declared_paths",
            _require_path_population(self.declared_paths, field_name="declared_paths"),
        )
        object.__setattr__(
            self,
            "observed_paths",
            _require_path_population(self.observed_paths, field_name="observed_paths"),
        )
        if type(self.population_complete) is not bool:
            raise TypeError("population_complete must be exactly bool")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IdentityAddressEffect:
    """One declared or observed identity/address assignment."""

    path: AddressPath
    identity_token: str

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "path",
            _require_address_path(self.path, field_name="path"),
        )
        object.__setattr__(
            self,
            "identity_token",
            _require_nonempty_text(self.identity_token, field_name="identity_token"),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IdentityAddressEffects:
    """Declared versus observed identity/address effect populations."""

    declared: tuple[IdentityAddressEffect, ...]
    observed: tuple[IdentityAddressEffect, ...]

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.declared) is not tuple or any(
            type(item) is not IdentityAddressEffect for item in self.declared
        ):
            raise TypeError("declared must contain IdentityAddressEffect")
        if type(self.observed) is not tuple or any(
            type(item) is not IdentityAddressEffect for item in self.observed
        ):
            raise TypeError("observed must contain IdentityAddressEffect")
        declared_keys = tuple((item.path, item.identity_token) for item in self.declared)
        if len(set(declared_keys)) != len(declared_keys):
            raise ValueError("declared identity effects must be unique")
        observed_keys = tuple((item.path, item.identity_token) for item in self.observed)
        if len(set(observed_keys)) != len(observed_keys):
            raise ValueError("observed identity effects must be unique")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactNodeReplaceTransition:
    """Complete detached subject for one exact whole-node REPLACE check."""

    operation: ClosedReplaceOperation
    before: ExactStateSnapshot
    after: ExactStateSnapshot
    receipt: ReplaceTransitionReceipt
    footprint: MutationFootprint
    identity_effects: IdentityAddressEffects

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation) is not ClosedReplaceOperation:
            raise TypeError("operation must be exactly ClosedReplaceOperation")
        if type(self.before) is not ExactStateSnapshot:
            raise TypeError("before must be exactly ExactStateSnapshot")
        if type(self.after) is not ExactStateSnapshot:
            raise TypeError("after must be exactly ExactStateSnapshot")
        if type(self.receipt) is not ReplaceTransitionReceipt:
            raise TypeError("receipt must be exactly ReplaceTransitionReceipt")
        if type(self.footprint) is not MutationFootprint:
            raise TypeError("footprint must be exactly MutationFootprint")
        if type(self.identity_effects) is not IdentityAddressEffects:
            raise TypeError("identity_effects must be exactly IdentityAddressEffects")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Checked:
    """Accepted exact whole-node REPLACE transition relation."""

    detail: str = "exact whole-node replace transition holds"
    checker_id: str = CHECKER_ID
    protocol_id: str = PROTOCOL_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.checker_id != CHECKER_ID:
            raise ValueError("checker_id is not caller-selectable")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class InvalidInput:
    """Malformed or incomplete checker input."""

    detail: str
    checker_id: str = CHECKER_ID
    protocol_id: str = PROTOCOL_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.checker_id != CHECKER_ID:
            raise ValueError("checker_id is not caller-selectable")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SubjectMismatch:
    """Operation subject does not bind the supplied before/after snapshots."""

    detail: str
    checker_id: str = CHECKER_ID
    protocol_id: str = PROTOCOL_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.checker_id != CHECKER_ID:
            raise ValueError("checker_id is not caller-selectable")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PayloadMismatch:
    """After-state subject root does not equal the closed REPLACE payload."""

    detail: str
    checker_id: str = CHECKER_ID
    protocol_id: str = PROTOCOL_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.checker_id != CHECKER_ID:
            raise ValueError("checker_id is not caller-selectable")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UndeclaredMutation:
    """Observed changed path is outside the declared footprint."""

    detail: str
    undeclared_paths: tuple[AddressPath, ...]
    checker_id: str = CHECKER_ID
    protocol_id: str = PROTOCOL_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        object.__setattr__(
            self,
            "undeclared_paths",
            _require_path_population(
                self.undeclared_paths,
                field_name="undeclared_paths",
            ),
        )
        if not self.undeclared_paths:
            raise ValueError("undeclared_paths must be non-empty")
        if self.checker_id != CHECKER_ID:
            raise ValueError("checker_id is not caller-selectable")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReceiptMismatch:
    """Receipt does not cover the observed transition, or claims an unchanged path."""

    detail: str
    checker_id: str = CHECKER_ID
    protocol_id: str = PROTOCOL_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.checker_id != CHECKER_ID:
            raise ValueError("checker_id is not caller-selectable")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IdentityMismatch:
    """Declared and observed identity/address effects disagree."""

    detail: str
    checker_id: str = CHECKER_ID
    protocol_id: str = PROTOCOL_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.checker_id != CHECKER_ID:
            raise ValueError("checker_id is not caller-selectable")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncompletePopulation:
    """Declared or observed transition population is incomplete."""

    detail: str
    checker_id: str = CHECKER_ID
    protocol_id: str = PROTOCOL_ID

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_nonempty_text(self.detail, field_name="detail")
        if self.checker_id != CHECKER_ID:
            raise ValueError("checker_id is not caller-selectable")
        if self.protocol_id != PROTOCOL_ID:
            raise ValueError("protocol_id is not caller-selectable")
