"""Typed carriers preserving the banked transition/commit model.

These carriers bind an exact namespace head/generation to one proposed
transition. Constructing them never authorizes mutation, grants finality, or
marks a history event as current reliance. They do not establish a maintained
production owner or qualification. Authority disposition is a separate query
over the model's durable head, not a field that a commit may self-set.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    canonical_json_hash,
    is_content_hash,
)
from lawvm.substrate.canonical_json import nfc

SCHEMA_NAMESPACE_HEAD: Final[str] = "lawvm.legal_state.namespace_head.internal.v0"
SCHEMA_DEPENDENCY_HEAD_REF: Final[str] = (
    "lawvm.legal_state.dependency_head_ref.internal.v0"
)
SCHEMA_TRANSITION_BINDING: Final[str] = (
    "lawvm.legal_state.transition_binding.internal.v0"
)
SCHEMA_TRANSITION_ACCOUNT: Final[str] = (
    "lawvm.legal_state.transition_account.internal.v0"
)
SCHEMA_COMMIT_BUNDLE: Final[str] = "lawvm.legal_state.commit_bundle.internal.v0"
SCHEMA_COMMIT_RECEIPT: Final[str] = "lawvm.legal_state.commit_receipt.internal.v0"
SCHEMA_HISTORY_EVENT: Final[str] = "lawvm.legal_state.history_event.internal.v0"

_MAX_TEXT = 400
_MAX_ITEMS = 100_000


class LegalStateCommitStatus(StrEnum):
    """Closed outcomes of one commit attempt."""

    COMMITTED = "committed"
    STALE_HEAD = "stale_head"
    REJECTED = "rejected"


class LegalStateHistoryValidity(StrEnum):
    """Whether an event is present in append-only namespace history.

    Historical validity is not current authority and is not legal/official
    finality.  A recorded event may be superseded yet remain historically
    valid as a namespace commitment.
    """

    RECORDED = "recorded"
    ABSENT = "absent"


class LegalStateAuthorityDisposition(StrEnum):
    """Whether a recorded event is the live namespace head.

    This module never emits judicial, promulgation, or portable-permit
    finality.  ``CURRENT`` means only that the event hash is the namespace
    head under the model's CAS contract.
    """

    CURRENT = "current"
    SUPERSEDED = "superseded"
    NOT_CURRENT = "not_current"


def _text[T](value: T, field_name: str, *, max_length: int = _MAX_TEXT) -> str:
    if type(value) is not str or not value.strip() or value != nfc(value):
        raise ValueError(f"{field_name} must be canonical NFC text")
    if value != value.strip():
        raise ValueError(f"{field_name} must not carry surrounding whitespace")
    if len(value) > max_length:
        raise ValueError(f"{field_name} exceeds {max_length} characters")
    return value


def _hash[T](value: T, field_name: str) -> str:
    text = _text(value, field_name)
    if not is_content_hash(text):
        raise ValueError(f"{field_name} must be a sha256 content hash")
    return text


def _optional_hash[T](value: T, field_name: str) -> str | None:
    if value is None:
        return None
    return _hash(value, field_name)


def _generation[T](value: T, field_name: str) -> int:
    if type(value) is not int or isinstance(value, bool) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")
    return value


def _hash_tuple[T](values: Sequence[T], field_name: str) -> tuple[str, ...]:
    if len(values) > _MAX_ITEMS:
        raise ValueError(f"{field_name} exceeds {_MAX_ITEMS} items")
    out: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(values):
        digest = _hash(item, f"{field_name}[{index}]")
        if digest in seen:
            raise ValueError(f"{field_name} must not contain duplicate roots")
        seen.add(digest)
        out.append(digest)
    return tuple(out)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateNamespaceHead:
    """Exact namespace head/generation pair; empty is explicit."""

    namespace_id: str
    head_hash: str | None
    generation: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespace_id", _text(self.namespace_id, "namespace_id"))
        object.__setattr__(
            self, "head_hash", _optional_hash(self.head_hash, "head_hash")
        )
        object.__setattr__(
            self, "generation", _generation(self.generation, "generation")
        )
        if self.head_hash is None and self.generation != 0:
            raise ValueError("an empty namespace head must have generation zero")
        if self.head_hash is not None and self.generation == 0:
            raise ValueError("a non-empty namespace head must have generation >= 1")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_NAMESPACE_HEAD,
            "namespace_id": self.namespace_id,
            "head_hash": self.head_hash,
            "generation": self.generation,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateDependencyHeadRef:
    """One source/policy/status dependency head bound into a transition."""

    dependency_id: str
    head_hash: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "dependency_id", _text(self.dependency_id, "dependency_id")
        )
        object.__setattr__(self, "head_hash", _hash(self.head_hash, "head_hash"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_DEPENDENCY_HEAD_REF,
            "dependency_id": self.dependency_id,
            "head_hash": self.head_hash,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateTransitionBinding:
    """Exact inputs a commit must bind before CAS.

    Evidence only: constructing a binding does not reserve a head, admit a
    mutation, or authorize replay.
    """

    namespace_id: str
    expected_head_hash: str | None
    expected_generation: int
    operation_root: str
    before_state_root: str
    candidate_state_root: str
    policy_root: str
    admission_decision_root: str
    source_dependency_heads: tuple[LegalStateDependencyHeadRef, ...]
    binding_root: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespace_id", _text(self.namespace_id, "namespace_id"))
        object.__setattr__(
            self,
            "expected_head_hash",
            _optional_hash(self.expected_head_hash, "expected_head_hash"),
        )
        object.__setattr__(
            self,
            "expected_generation",
            _generation(self.expected_generation, "expected_generation"),
        )
        if self.expected_head_hash is None and self.expected_generation != 0:
            raise ValueError("empty expected head must have generation zero")
        if self.expected_head_hash is not None and self.expected_generation == 0:
            raise ValueError("non-empty expected head must have generation >= 1")
        object.__setattr__(
            self, "operation_root", _hash(self.operation_root, "operation_root")
        )
        object.__setattr__(
            self, "before_state_root", _hash(self.before_state_root, "before_state_root")
        )
        object.__setattr__(
            self,
            "candidate_state_root",
            _hash(self.candidate_state_root, "candidate_state_root"),
        )
        object.__setattr__(self, "policy_root", _hash(self.policy_root, "policy_root"))
        object.__setattr__(
            self,
            "admission_decision_root",
            _hash(self.admission_decision_root, "admission_decision_root"),
        )
        heads = tuple(self.source_dependency_heads)
        if len(heads) > _MAX_ITEMS:
            raise ValueError("source_dependency_heads exceeds item budget")
        seen_ids: set[str] = set()
        normalized: list[LegalStateDependencyHeadRef] = []
        for head in heads:
            if type(head) is not LegalStateDependencyHeadRef:
                raise TypeError(
                    "source_dependency_heads members must be LegalStateDependencyHeadRef"
                )
            if head.dependency_id in seen_ids:
                raise ValueError("source_dependency_heads ids must be unique")
            seen_ids.add(head.dependency_id)
            normalized.append(head)
        object.__setattr__(
            self,
            "source_dependency_heads",
            tuple(sorted(normalized, key=lambda item: item.dependency_id)),
        )
        computed = canonical_json_hash(self.to_canonical_dict(include_root=False))
        if self.binding_root:
            object.__setattr__(
                self, "binding_root", _hash(self.binding_root, "binding_root")
            )
            if self.binding_root != computed:
                raise ValueError("binding_root does not recompute")
        else:
            object.__setattr__(self, "binding_root", computed)

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": SCHEMA_TRANSITION_BINDING,
            "namespace_id": self.namespace_id,
            "expected_head_hash": self.expected_head_hash,
            "expected_generation": self.expected_generation,
            "operation_root": self.operation_root,
            "before_state_root": self.before_state_root,
            "candidate_state_root": self.candidate_state_root,
            "policy_root": self.policy_root,
            "admission_decision_root": self.admission_decision_root,
            "source_dependency_heads": [
                head.to_canonical_dict() for head in self.source_dependency_heads
            ],
        }
        if include_root:
            body["binding_root"] = self.binding_root
        return body


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateTransitionAccount:
    """Total model account reconstructed for one commit.

    Categories are closed and always present. This is a historical mechanism
    witness, not a production account owner or a qualified input for authority
    assessment.
    """

    binding_root: str
    applied_write_roots: tuple[str, ...]
    declared_no_op_roots: tuple[str, ...]
    tombstone_roots: tuple[str, ...]
    rejection_roots: tuple[str, ...]
    residual_roots: tuple[str, ...]
    receipt_roots: tuple[str, ...]
    observed_write_roots: tuple[str, ...]
    account_root: str = ""

    authorizes_mutation: bool = False

    def __post_init__(self) -> None:
        if self.authorizes_mutation is not False:
            raise ValueError("transition accounts never authorize mutation")
        object.__setattr__(self, "binding_root", _hash(self.binding_root, "binding_root"))
        object.__setattr__(
            self,
            "applied_write_roots",
            _hash_tuple(self.applied_write_roots, "applied_write_roots"),
        )
        object.__setattr__(
            self,
            "declared_no_op_roots",
            _hash_tuple(self.declared_no_op_roots, "declared_no_op_roots"),
        )
        object.__setattr__(
            self,
            "tombstone_roots",
            _hash_tuple(self.tombstone_roots, "tombstone_roots"),
        )
        object.__setattr__(
            self,
            "rejection_roots",
            _hash_tuple(self.rejection_roots, "rejection_roots"),
        )
        object.__setattr__(
            self,
            "residual_roots",
            _hash_tuple(self.residual_roots, "residual_roots"),
        )
        object.__setattr__(
            self, "receipt_roots", _hash_tuple(self.receipt_roots, "receipt_roots")
        )
        object.__setattr__(
            self,
            "observed_write_roots",
            _hash_tuple(self.observed_write_roots, "observed_write_roots"),
        )
        computed = canonical_json_hash(self.to_canonical_dict(include_root=False))
        if self.account_root:
            object.__setattr__(
                self, "account_root", _hash(self.account_root, "account_root")
            )
            if self.account_root != computed:
                raise ValueError("account_root does not recompute")
        else:
            object.__setattr__(self, "account_root", computed)

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": SCHEMA_TRANSITION_ACCOUNT,
            "binding_root": self.binding_root,
            "applied_write_roots": list(self.applied_write_roots),
            "declared_no_op_roots": list(self.declared_no_op_roots),
            "tombstone_roots": list(self.tombstone_roots),
            "rejection_roots": list(self.rejection_roots),
            "residual_roots": list(self.residual_roots),
            "receipt_roots": list(self.receipt_roots),
            "observed_write_roots": list(self.observed_write_roots),
            "authorizes_mutation": False,
        }
        if include_root:
            body["account_root"] = self.account_root
        return body


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateCommitBundle:
    """One recoverable publication unit: state + receipt + account + binding."""

    binding: LegalStateTransitionBinding
    account: LegalStateTransitionAccount
    state_root: str
    write_receipt_root: str
    bundle_root: str = ""

    def __post_init__(self) -> None:
        if type(self.binding) is not LegalStateTransitionBinding:
            raise TypeError("binding must be LegalStateTransitionBinding")
        if type(self.account) is not LegalStateTransitionAccount:
            raise TypeError("account must be LegalStateTransitionAccount")
        if self.account.binding_root != self.binding.binding_root:
            raise ValueError("account.binding_root must equal binding.binding_root")
        object.__setattr__(self, "state_root", _hash(self.state_root, "state_root"))
        if self.state_root != self.binding.candidate_state_root:
            raise ValueError("state_root must equal binding.candidate_state_root")
        object.__setattr__(
            self, "write_receipt_root", _hash(self.write_receipt_root, "write_receipt_root")
        )
        if self.write_receipt_root not in self.account.receipt_roots:
            raise ValueError("write_receipt_root must appear in account.receipt_roots")
        computed = canonical_json_hash(self.to_canonical_dict(include_root=False))
        if self.bundle_root:
            object.__setattr__(
                self, "bundle_root", _hash(self.bundle_root, "bundle_root")
            )
            if self.bundle_root != computed:
                raise ValueError("bundle_root does not recompute")
        else:
            object.__setattr__(self, "bundle_root", computed)

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": SCHEMA_COMMIT_BUNDLE,
            "binding": self.binding.to_canonical_dict(),
            "account": self.account.to_canonical_dict(),
            "state_root": self.state_root,
            "write_receipt_root": self.write_receipt_root,
        }
        if include_root:
            body["bundle_root"] = self.bundle_root
        return body


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateStaleHead:
    """Typed CAS loss: expected head/generation lost to a concurrent winner."""

    namespace_id: str
    expected_head_hash: str | None
    expected_generation: int
    actual_head_hash: str | None
    actual_generation: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespace_id", _text(self.namespace_id, "namespace_id"))
        object.__setattr__(
            self,
            "expected_head_hash",
            _optional_hash(self.expected_head_hash, "expected_head_hash"),
        )
        object.__setattr__(
            self,
            "expected_generation",
            _generation(self.expected_generation, "expected_generation"),
        )
        object.__setattr__(
            self,
            "actual_head_hash",
            _optional_hash(self.actual_head_hash, "actual_head_hash"),
        )
        object.__setattr__(
            self,
            "actual_generation",
            _generation(self.actual_generation, "actual_generation"),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "namespace_id": self.namespace_id,
            "expected_head_hash": self.expected_head_hash,
            "expected_generation": self.expected_generation,
            "actual_head_hash": self.actual_head_hash,
            "actual_generation": self.actual_generation,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateCommitReceipt:
    """Durable receipt for a successful namespace commit."""

    namespace_id: str
    generation: int
    head_hash: str
    event_hash: str
    bundle_root: str
    account_root: str
    state_root: str
    write_receipt_root: str
    binding_root: str
    idempotency_key: str
    committed_at: str
    replayed: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespace_id", _text(self.namespace_id, "namespace_id"))
        object.__setattr__(self, "generation", _generation(self.generation, "generation"))
        if self.generation == 0:
            raise ValueError("commit receipt generation starts at one")
        object.__setattr__(self, "head_hash", _hash(self.head_hash, "head_hash"))
        object.__setattr__(self, "event_hash", _hash(self.event_hash, "event_hash"))
        object.__setattr__(self, "bundle_root", _hash(self.bundle_root, "bundle_root"))
        object.__setattr__(self, "account_root", _hash(self.account_root, "account_root"))
        object.__setattr__(self, "state_root", _hash(self.state_root, "state_root"))
        object.__setattr__(
            self, "write_receipt_root", _hash(self.write_receipt_root, "write_receipt_root")
        )
        object.__setattr__(self, "binding_root", _hash(self.binding_root, "binding_root"))
        object.__setattr__(
            self, "idempotency_key", _text(self.idempotency_key, "idempotency_key")
        )
        object.__setattr__(self, "committed_at", _text(self.committed_at, "committed_at"))
        if type(self.replayed) is not bool:
            raise TypeError("replayed must be bool")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_COMMIT_RECEIPT,
            "namespace_id": self.namespace_id,
            "generation": self.generation,
            "head_hash": self.head_hash,
            "event_hash": self.event_hash,
            "bundle_root": self.bundle_root,
            "account_root": self.account_root,
            "state_root": self.state_root,
            "write_receipt_root": self.write_receipt_root,
            "binding_root": self.binding_root,
            "idempotency_key": self.idempotency_key,
            "committed_at": self.committed_at,
            "replayed": self.replayed,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateCommitOutcome:
    """Closed result of ``commit_transition``."""

    commit_status: LegalStateCommitStatus
    receipt: LegalStateCommitReceipt | None = None
    stale_head: LegalStateStaleHead | None = None
    rejection_detail: str = ""

    def __post_init__(self) -> None:
        if type(self.commit_status) is not LegalStateCommitStatus:
            raise TypeError("commit_status must be LegalStateCommitStatus")
        if self.commit_status is LegalStateCommitStatus.COMMITTED:
            if type(self.receipt) is not LegalStateCommitReceipt:
                raise ValueError("committed outcome requires a receipt")
            if self.stale_head is not None or self.rejection_detail:
                raise ValueError("committed outcome carries only a receipt")
        elif self.commit_status is LegalStateCommitStatus.STALE_HEAD:
            if type(self.stale_head) is not LegalStateStaleHead:
                raise ValueError("stale-head outcome requires LegalStateStaleHead")
            if self.receipt is not None or self.rejection_detail:
                raise ValueError("stale-head outcome carries only stale_head")
        elif self.commit_status is LegalStateCommitStatus.REJECTED:
            detail = _text(self.rejection_detail, "rejection_detail")
            object.__setattr__(self, "rejection_detail", detail)
            if self.receipt is not None or self.stale_head is not None:
                raise ValueError("rejected outcome carries only rejection_detail")
        else:
            raise ValueError(f"unsupported commit status: {self.commit_status!r}")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateHistoryEventView:
    """One append-only history event with disposition queries answered separately."""

    namespace_id: str
    generation: int
    event_hash: str
    previous_head_hash: str | None
    bundle: LegalStateCommitBundle
    committed_at: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "namespace_id", _text(self.namespace_id, "namespace_id"))
        object.__setattr__(self, "generation", _generation(self.generation, "generation"))
        if self.generation == 0:
            raise ValueError("history event generation starts at one")
        object.__setattr__(self, "event_hash", _hash(self.event_hash, "event_hash"))
        object.__setattr__(
            self,
            "previous_head_hash",
            _optional_hash(self.previous_head_hash, "previous_head_hash"),
        )
        if type(self.bundle) is not LegalStateCommitBundle:
            raise TypeError("bundle must be LegalStateCommitBundle")
        object.__setattr__(self, "committed_at", _text(self.committed_at, "committed_at"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_HISTORY_EVENT,
            "namespace_id": self.namespace_id,
            "generation": self.generation,
            "event_hash": self.event_hash,
            "previous_head_hash": self.previous_head_hash,
            "bundle": self.bundle.to_canonical_dict(),
            "committed_at": self.committed_at,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateEventDisposition:
    """Separates historical validity from current-authority disposition."""

    event_hash: str
    history_validity: LegalStateHistoryValidity
    authority_disposition: LegalStateAuthorityDisposition

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_hash", _hash(self.event_hash, "event_hash"))
        if type(self.history_validity) is not LegalStateHistoryValidity:
            raise TypeError("history_validity must be LegalStateHistoryValidity")
        if type(self.authority_disposition) is not LegalStateAuthorityDisposition:
            raise TypeError(
                "authority_disposition must be LegalStateAuthorityDisposition"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalStateRecoveredNamespace:
    """Crash-recovery view: complete old head or complete new publication."""

    head: LegalStateNamespaceHead
    current_event: LegalStateHistoryEventView | None

    def __post_init__(self) -> None:
        if type(self.head) is not LegalStateNamespaceHead:
            raise TypeError("head must be LegalStateNamespaceHead")
        if self.current_event is None:
            if self.head.head_hash is not None or self.head.generation != 0:
                raise ValueError("non-empty recovered head requires current_event")
            return
        if type(self.current_event) is not LegalStateHistoryEventView:
            raise TypeError("current_event must be LegalStateHistoryEventView")
        if self.current_event.event_hash != self.head.head_hash:
            raise ValueError("recovered current_event must match head_hash")
        if self.current_event.generation != self.head.generation:
            raise ValueError("recovered current_event must match generation")
        # Completeness: state, receipt, and account are co-present in the bundle.
        bundle = self.current_event.bundle
        if not bundle.account.account_root or not bundle.state_root:
            raise ValueError("recovered bundle must carry complete state and account")


def _require_string_key_dict[T](value: T, field_name: str) -> dict[str, JsonValue]:
    if type(value) is not dict:
        raise ValueError(f"{field_name} must be a mapping")
    normalized: dict[str, JsonValue] = {}
    for key, item in value.items():
        if type(key) is not str:
            raise ValueError(f"{field_name} keys must be text")
        normalized[key] = item
    return normalized


def _require_mapping[T](value: T, field_name: str) -> Mapping[str, JsonValue]:
    return _require_string_key_dict(value, field_name)


def _require_text_field(mapping: Mapping[str, JsonValue], key: str) -> str:
    value = mapping.get(key)
    if type(value) is not str:
        raise ValueError(f"{key} must be text")
    return value


def _require_generation_field(mapping: Mapping[str, JsonValue], key: str) -> int:
    value = mapping.get(key)
    if type(value) is not int or isinstance(value, bool) or value < 0:
        raise ValueError(f"{key} must be a non-negative integer")
    return value


def bundle_from_canonical_dict(payload: Mapping[str, JsonValue]) -> LegalStateCommitBundle:
    """Decode a verified commit-bundle mapping."""

    if payload.get("schema") != SCHEMA_COMMIT_BUNDLE:
        raise ValueError("commit bundle schema mismatch")
    binding_raw = _require_mapping(payload.get("binding"), "binding")
    account_raw = _require_mapping(payload.get("account"), "account")
    dependency_raw = binding_raw.get("source_dependency_heads")
    if type(dependency_raw) is not list:
        raise ValueError("source_dependency_heads must be a list")
    dependencies: list[LegalStateDependencyHeadRef] = []
    for item in dependency_raw:
        item_map = _require_mapping(item, "dependency head")
        dependencies.append(
            LegalStateDependencyHeadRef(
                dependency_id=_require_text_field(item_map, "dependency_id"),
                head_hash=_require_text_field(item_map, "head_hash"),
            )
        )
    expected_head = binding_raw.get("expected_head_hash")
    if expected_head is not None and type(expected_head) is not str:
        raise ValueError("expected_head_hash must be text or null")
    binding = LegalStateTransitionBinding(
        namespace_id=_require_text_field(binding_raw, "namespace_id"),
        expected_head_hash=expected_head,
        expected_generation=_require_generation_field(
            binding_raw, "expected_generation"
        ),
        operation_root=_require_text_field(binding_raw, "operation_root"),
        before_state_root=_require_text_field(binding_raw, "before_state_root"),
        candidate_state_root=_require_text_field(binding_raw, "candidate_state_root"),
        policy_root=_require_text_field(binding_raw, "policy_root"),
        admission_decision_root=_require_text_field(
            binding_raw, "admission_decision_root"
        ),
        source_dependency_heads=tuple(dependencies),
        binding_root=_require_text_field(binding_raw, "binding_root"),
    )

    def _roots(key: str) -> tuple[str, ...]:
        values = account_raw.get(key)
        if type(values) is not list:
            raise ValueError(f"account.{key} must be a list")
        out: list[str] = []
        for index, item in enumerate(values):
            if type(item) is not str:
                raise ValueError(f"account.{key}[{index}] must be text")
            out.append(item)
        return tuple(out)

    account = LegalStateTransitionAccount(
        binding_root=_require_text_field(account_raw, "binding_root"),
        applied_write_roots=_roots("applied_write_roots"),
        declared_no_op_roots=_roots("declared_no_op_roots"),
        tombstone_roots=_roots("tombstone_roots"),
        rejection_roots=_roots("rejection_roots"),
        residual_roots=_roots("residual_roots"),
        receipt_roots=_roots("receipt_roots"),
        observed_write_roots=_roots("observed_write_roots"),
        account_root=_require_text_field(account_raw, "account_root"),
    )
    return LegalStateCommitBundle(
        binding=binding,
        account=account,
        state_root=_require_text_field(payload, "state_root"),
        write_receipt_root=_require_text_field(payload, "write_receipt_root"),
        bundle_root=_require_text_field(payload, "bundle_root"),
    )


__all__ = [
    "SCHEMA_COMMIT_BUNDLE",
    "SCHEMA_COMMIT_RECEIPT",
    "SCHEMA_DEPENDENCY_HEAD_REF",
    "SCHEMA_HISTORY_EVENT",
    "SCHEMA_NAMESPACE_HEAD",
    "SCHEMA_TRANSITION_ACCOUNT",
    "SCHEMA_TRANSITION_BINDING",
    "LegalStateAuthorityDisposition",
    "LegalStateCommitBundle",
    "LegalStateCommitOutcome",
    "LegalStateCommitReceipt",
    "LegalStateCommitStatus",
    "LegalStateDependencyHeadRef",
    "LegalStateEventDisposition",
    "LegalStateHistoryEventView",
    "LegalStateHistoryValidity",
    "LegalStateNamespaceHead",
    "LegalStateRecoveredNamespace",
    "LegalStateStaleHead",
    "LegalStateTransitionAccount",
    "LegalStateTransitionBinding",
    "bundle_from_canonical_dict",
]
