"""Append-only lifecycle for evaluated public claims (PC4 foundation).

``lawvm.core.public_claim_evaluation`` owns evaluator truth and the immutable
``evaluation_id``.  This module owns only the separate status history for
those evaluations.  A lifecycle event can withdraw, taint, restore, or
supersede a result; it never changes the evaluator verdict and it never
creates a replay capability.

Family-local status projection remains here.  The shared append-only
event/account protocol and store-backed current-head owner live in
``lawvm.core.artifact_lifecycle``.  :func:`project_lifecycle` is a
**historical** reconstruction over a supplied event tuple — it must not be
read as authoritative currentness.  Current queries require a store-issued
:class:`~lawvm.core.artifact_lifecycle.CurrentHeadCommitment` via
:func:`query_public_claim_current`.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final, TypeAlias

from lawvm.core.artifact_lifecycle import (
    ArtifactFamilyId,
    ArtifactLifecycleAccount,
    ArtifactLifecycleError,
    ArtifactLifecycleEventRecord,
    ArtifactLifecycleQuery,
    ArtifactLifecycleStore,
    CurrentHeadCommitment,
    LifecycleActorBinding,
    LifecycleEventKind,
    LifecycleTimeBinding,
    LifecycleViewKind,
    query_artifact_lifecycle,
)
from lawvm.core.public_claim_evaluation import (
    PublicClaimEvaluation,
    PublicClaimLifecycleStatus,
)
from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, set_root

__all__ = [
    "PUBLIC_CLAIM_LIFECYCLE_FAMILY",
    "ClaimLifecycleLedger",
    "ClaimLifecycleProjection",
    "ClaimLifecycleStatus",
    "LifecycleEvent",
    "LifecycleIssueCode",
    "LifecycleResidual",
    "LifecycleResidualCode",
    "LifecycleStatus",
    "LifecycleStatusEntry",
    "PublicClaimLifecycleError",
    "PublicClaimLifecycleEvent",
    "PublicClaimLifecycleIssueCode",
    "PublicClaimLifecycleLedger",
    "PublicClaimLifecycleProjection",
    "PublicClaimLifecycleQuery",
    "PublicClaimLifecycleRebuild",
    "PublicClaimPublicationRefusal",
    "PublicClaimLifecycleResidual",
    "PublicClaimLifecycleStatusEvent",
    "PublicClaimStatusEvent",
    "derive_event_root",
    "derive_status_head_root",
    "make_lifecycle_event",
    "project_lifecycle",
    "project_public_claim_lifecycle",
    "public_claim_account_id",
    "public_claim_event_kind",
    "publish_public_claim_events",
    "query_current_status",
    "query_lifecycle_status",
    "query_public_claim_current",
    "query_public_claim_status",
    "rebuild_lifecycle_ledger",
    "register_lifecycle_event",
    "validate_lifecycle",
]

PUBLIC_CLAIM_LIFECYCLE_FAMILY: Final[ArtifactFamilyId] = (
    ArtifactFamilyId.PUBLIC_CLAIM_EVALUATION
)

_EVENT_DOMAIN: Final[str] = "public_claim_lifecycle_event"
_STATUS_DOMAIN: Final[str] = "public_claim_lifecycle_status"
_HEAD_DOMAIN: Final[str] = "public_claim_lifecycle_status_head"
_LEDGER_DOMAIN: Final[str] = "public_claim_lifecycle_ledger"
_RESIDUAL_DOMAIN: Final[str] = "public_claim_lifecycle_residual"
_EVENT_SCHEMA: Final[str] = "lawvm.public_claim_lifecycle.event.internal.v0"
_HEAD_SCHEMA: Final[str] = "lawvm.public_claim_lifecycle.status_head.internal.v0"
_EMPTY_HEAD_ROOT: Final[str] = set_root(_STATUS_DOMAIN, ())
_DEFAULT_WITNESS_ROOT: Final[str] = leaf_hash(
    "public_claim_lifecycle_witness",
    {"schema": "lawvm.public_claim_lifecycle.witness.internal.v0", "kind": "unspecified"},
)


class PublicClaimLifecycleError(ValueError):
    """Malformed lifecycle carrier or an explicitly requested strict failure."""


class LifecycleResidualCode(StrEnum):
    """Closed, typed lifecycle disagreement/residual vocabulary."""

    UNKNOWN_EVALUATION = "unknown_evaluation"
    DUPLICATE_EVALUATION = "duplicate_evaluation"
    EVALUATION_ID_MISMATCH = "evaluation_id_mismatch"
    DUPLICATE_EVENT = "duplicate_event"
    DUPLICATE_SEQUENCE = "duplicate_sequence"
    NON_DENSE_SEQUENCE = "non_dense_sequence"
    CONFLICTING_SEQUENCE = "conflicting_sequence"
    UNKNOWN_PREDECESSOR = "unknown_predecessor"
    PREDECESSOR_ROOT_MISMATCH = "predecessor_root_mismatch"
    STATUS_HEAD_ROOT_MISMATCH = "status_head_root_mismatch"
    STALE_HEAD = "stale_head"
    EVENT_ID_MISMATCH = "event_id_mismatch"
    INVALID_TRANSITION = "invalid_transition"
    UNKNOWN_REPLACEMENT = "unknown_replacement"
    INVALID_SUPERSESSION = "invalid_supersession"
    DUPLICATE_CURRENT_STATUS = "duplicate_current_status"
    CONFLICTING_CURRENT_STATUS = "conflicting_current_status"
    INVALID_QUERY_BOUND = "invalid_query_bound"
    LEDGER_ROOT_MISMATCH = "ledger_root_mismatch"
    EVALUATION_ROOT_MISMATCH = "evaluation_root_mismatch"
    EVENT_ROOT_MISMATCH = "event_root_mismatch"


PublicClaimLifecycleIssueCode = LifecycleResidualCode
LifecycleIssueCode = LifecycleResidualCode


LifecycleStatus = PublicClaimLifecycleStatus
ClaimLifecycleStatus = PublicClaimLifecycleStatus


def _require_text(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise PublicClaimLifecycleError(f"{field_name} must be exactly str")
    if value != nfc(value) or value != value.strip():
        raise PublicClaimLifecycleError(f"{field_name} must be stripped NFC text")
    if not allow_empty and not value:
        raise PublicClaimLifecycleError(f"{field_name} must be non-empty")
    return value


def _require_hash(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    text = _require_text(value, field_name, allow_empty=allow_empty)
    if not text and allow_empty:
        return text
    if len(text) != 71 or not text.startswith("sha256:"):
        raise PublicClaimLifecycleError(f"{field_name} must be a sha256: content hash")
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise PublicClaimLifecycleError(f"{field_name} has non-hex digest text") from exc
    return text


def _tuple_hashes(values: JsonValue, field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise PublicClaimLifecycleError(f"{field_name} must be exactly tuple")
    result = tuple(sorted({_require_hash(value, field_name) for value in values}))
    return result


def _permutation_root(domain: str, values: Iterable[str]) -> str:
    """Build a deterministic set-like root while retaining duplicate evidence.

    ``SetRoot`` is the normal root constructor and rejects duplicate leaves.
    A malformed input still needs a queryable projection, however, so a
    duplicate population receives a distinct leaf root rather than being
    silently deduplicated.
    """

    ordered = tuple(sorted(values))
    if len(ordered) == len(set(ordered)):
        return set_root(domain, ordered)
    return leaf_hash(domain, {"schema": f"{domain}.duplicate", "values": list(ordered)})


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LifecycleResidual:
    """One retained lifecycle disagreement or blocking structural gap."""

    code: LifecycleResidualCode
    subject: str
    detail: str
    references: tuple[str, ...] = ()
    blocking: bool = True
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, LifecycleResidualCode):
            raise PublicClaimLifecycleError("LifecycleResidual.code must LifecycleResidualCode")
        _require_text(self.subject, "LifecycleResidual.subject")
        _require_text(self.detail, "LifecycleResidual.detail")
        references = tuple(
            sorted(
                {
                    _require_text(value, "LifecycleResidual.references[]")
                    for value in self.references
                }
            )
        )
        object.__setattr__(self, "references", references)
        object.__setattr__(self, "residual_id", leaf_hash(_RESIDUAL_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_lifecycle.residual.internal.v0",
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "references": list(self.references),
            "blocking": self.blocking,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "residual_id": self.residual_id}


PublicClaimLifecycleResidual = LifecycleResidual


class PublicClaimPublicationRefusal(PublicClaimLifecycleError):
    """Family history was not admitted as a current or translated account.

    The residual tuple is the refusal. No current-head commitment is built,
    and the source sequence is not rewritten to manufacture density. Query
    and historical adapters raise this before translation when the family
    validator reports residuals their protocol residual channel cannot carry.
    """

    def __init__(self, residuals: tuple[LifecycleResidual, ...]) -> None:
        if (
            type(residuals) is not tuple
            or not residuals
            or not all(isinstance(item, LifecycleResidual) for item in residuals)
        ):
            raise PublicClaimLifecycleError(
                "PublicClaimPublicationRefusal requires a non-empty residual tuple"
            )
        self.residuals = residuals
        super().__init__(
            "refusing to publish a public-claim lifecycle with residuals: "
            + ", ".join(item.code.value for item in residuals)
        )

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimLifecycleEvent:
    """One immutable status event for exactly one evaluation.

    ``evaluation_id`` is the identity of the evaluator result, not a new
    lifecycle identity.  ``reason``/``witness`` and the compatibility
    ``reason_code``/``witness_root`` spellings are normalized to the latter
    canonical fields at construction.  Event identity covers every semantic
    field, including both chain roots, so mutating a frozen object through a
    hostile adapter is observable during projection.
    """

    sequence: int
    evaluation_id: str = ""
    status: PublicClaimLifecycleStatus = PublicClaimLifecycleStatus.ACTIVE
    reason_code: str = ""
    witness_root: str = _DEFAULT_WITNESS_ROOT
    predecessor_root: str = _EMPTY_HEAD_ROOT
    status_head_root: str = _EMPTY_HEAD_ROOT
    replacement_evaluation_id: str = ""
    event_id: str = field(init=False)
    # Compatibility constructor aliases.  They are normalized and do not
    # contribute a second semantic identity.
    result_id: str = ""
    reason: str = ""
    witness: str = ""
    lifecycle_status: PublicClaimLifecycleStatus | None = None
    replacement_result_id: str = ""
    predecessor_status_head_root: str = ""

    def __post_init__(self) -> None:
        if type(self.sequence) is not int or self.sequence < 0:
            raise PublicClaimLifecycleError("PublicClaimLifecycleEvent.sequence must be non-negative int")
        evaluation_id = self.evaluation_id or self.result_id
        if self.evaluation_id and self.result_id and self.evaluation_id != self.result_id:
            raise PublicClaimLifecycleError("evaluation_id and result_id must be identical")
        _require_hash(evaluation_id, "PublicClaimLifecycleEvent.evaluation_id")

        status = self.status
        if self.lifecycle_status is not None:
            if not isinstance(self.lifecycle_status, PublicClaimLifecycleStatus):
                raise PublicClaimLifecycleError(
                    "PublicClaimLifecycleEvent.lifecycle_status must PublicClaimLifecycleStatus"
                )
            if status is not PublicClaimLifecycleStatus.ACTIVE and status is not self.lifecycle_status:
                raise PublicClaimLifecycleError("status and lifecycle_status must be identical")
            status = self.lifecycle_status
        if not isinstance(status, PublicClaimLifecycleStatus):
            raise PublicClaimLifecycleError("PublicClaimLifecycleEvent.status must PublicClaimLifecycleStatus")

        # ``dataclasses.replace`` supplies the normalized compatibility alias
        # from the old instance as well as the changed canonical field.  The
        # canonical spelling therefore wins when both are present; direct
        # callers may use either spelling without creating a second identity.
        reason_code = self.reason_code or self.reason
        _require_text(reason_code, "PublicClaimLifecycleEvent.reason_code")

        witness_root = self.witness_root
        if self.witness and self.witness_root == _DEFAULT_WITNESS_ROOT:
            witness_root = self.witness
        _require_hash(witness_root, "PublicClaimLifecycleEvent.witness_root")

        predecessor_root = self.predecessor_root
        if self.predecessor_status_head_root and self.predecessor_root == _EMPTY_HEAD_ROOT:
            predecessor_root = self.predecessor_status_head_root
        _require_hash(predecessor_root, "PublicClaimLifecycleEvent.predecessor_root")
        _require_hash(self.status_head_root, "PublicClaimLifecycleEvent.status_head_root")

        replacement_id = self.replacement_evaluation_id or self.replacement_result_id
        if status is PublicClaimLifecycleStatus.SUPERSEDED:
            _require_hash(replacement_id, "PublicClaimLifecycleEvent.replacement_evaluation_id")
            if replacement_id == evaluation_id:
                raise PublicClaimLifecycleError("an evaluation cannot supersede itself")
        elif replacement_id:
            raise PublicClaimLifecycleError(
                "replacement_evaluation_id is valid only for SUPERSEDED events"
            )

        object.__setattr__(self, "evaluation_id", evaluation_id)
        object.__setattr__(self, "result_id", evaluation_id)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "lifecycle_status", status)
        object.__setattr__(self, "reason_code", reason_code)
        object.__setattr__(self, "reason", reason_code)
        object.__setattr__(self, "witness_root", witness_root)
        object.__setattr__(self, "witness", witness_root)
        object.__setattr__(self, "predecessor_root", predecessor_root)
        object.__setattr__(self, "predecessor_status_head_root", predecessor_root)
        object.__setattr__(self, "replacement_evaluation_id", replacement_id)
        object.__setattr__(self, "replacement_result_id", replacement_id)
        object.__setattr__(self, "event_id", leaf_hash(_EVENT_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _EVENT_SCHEMA,
            "sequence": self.sequence,
            "evaluation_id": self.evaluation_id,
            "status": self.status.value,
            "reason_code": self.reason_code,
            "witness_root": self.witness_root,
            "predecessor_root": self.predecessor_root,
            "status_head_root": self.status_head_root,
            "replacement_evaluation_id": self.replacement_evaluation_id,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "event_id": self.event_id}

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def replay_authorized(self) -> bool:
        return False


PublicClaimStatusEvent = PublicClaimLifecycleEvent
PublicClaimLifecycleStatusEvent = PublicClaimLifecycleEvent
LifecycleEvent = PublicClaimLifecycleEvent


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LifecycleStatusEntry:
    """Current status projection for one exact evaluation id."""

    evaluation_id: str
    status: PublicClaimLifecycleStatus
    last_sequence: int
    last_event_id: str
    reason_codes: tuple[str, ...] = ()
    witness_roots: tuple[str, ...] = ()
    replacement_evaluation_id: str = ""

    def __post_init__(self) -> None:
        _require_hash(self.evaluation_id, "LifecycleStatusEntry.evaluation_id")
        if not isinstance(self.status, PublicClaimLifecycleStatus):
            raise PublicClaimLifecycleError("LifecycleStatusEntry.status must PublicClaimLifecycleStatus")
        if type(self.last_sequence) is not int or self.last_sequence < 0:
            raise PublicClaimLifecycleError("LifecycleStatusEntry.last_sequence must be non-negative int")
        _require_hash(self.last_event_id, "LifecycleStatusEntry.last_event_id")
        reasons = tuple(sorted({_require_text(value, "LifecycleStatusEntry.reason_codes[]") for value in self.reason_codes}))
        witnesses = _tuple_hashes(self.witness_roots, "LifecycleStatusEntry.witness_roots")
        if self.replacement_evaluation_id:
            _require_hash(self.replacement_evaluation_id, "LifecycleStatusEntry.replacement_evaluation_id")
        object.__setattr__(self, "reason_codes", reasons)
        object.__setattr__(self, "witness_roots", witnesses)

    @property
    def result_id(self) -> str:
        return self.evaluation_id

    @property
    def lifecycle_status(self) -> PublicClaimLifecycleStatus:
        return self.status

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "evaluation_id": self.evaluation_id,
            "status": self.status.value,
            "last_sequence": self.last_sequence,
            "last_event_id": self.last_event_id,
            "reason_codes": list(self.reason_codes),
            "witness_roots": list(self.witness_roots),
            "replacement_evaluation_id": self.replacement_evaluation_id,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimLifecycleProjection:
    """Pure current view plus all residuals found while deriving it."""

    evaluations: tuple[PublicClaimEvaluation, ...]
    events: tuple[PublicClaimLifecycleEvent, ...]
    statuses: tuple[LifecycleStatusEntry, ...]
    residuals: tuple[LifecycleResidual, ...]
    event_root: str
    status_head_root: str
    head_sequence: int
    ledger_root: str

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def replay_authorized(self) -> bool:
        return False

    @property
    def status_entries(self) -> tuple[LifecycleStatusEntry, ...]:
        return self.statuses

    def status_for(self, evaluation_id: str) -> LifecycleStatusEntry | None:
        for entry in self.statuses:
            if entry.evaluation_id == evaluation_id:
                return entry
        return None

    def current_status(self, evaluation_id: str) -> PublicClaimLifecycleStatus | None:
        entry = self.status_for(evaluation_id)
        return None if entry is None else entry.status

    def evaluation_for(self, evaluation_id: str) -> PublicClaimEvaluation | None:
        for evaluation in self.evaluations:
            if evaluation.evaluation_id == evaluation_id:
                return evaluation
        return None

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_lifecycle.projection.internal.v0",
            "event_root": self.event_root,
            "status_head_root": self.status_head_root,
            "head_sequence": self.head_sequence,
            "ledger_root": self.ledger_root,
            "statuses": [entry.to_canonical_dict() for entry in self.statuses],
            "residuals": [residual.to_canonical_dict() for residual in self.residuals],
        }


ClaimLifecycleProjection = PublicClaimLifecycleProjection


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimLifecycleQuery:
    """Typed result of a bounded current-status query.

    ``status`` may be ``None`` for an unknown evaluation, while the full
    projection and residual tuple remain available to the caller.  This keeps
    malformed/foreign query subjects from becoming an indistinguishable
    missing row.
    """

    evaluation_id: str
    status: LifecycleStatusEntry | None
    projection: PublicClaimLifecycleProjection
    residuals: tuple[LifecycleResidual, ...]
    query_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.evaluation_id, "query.evaluation_id")
        if type(self.projection) is not PublicClaimLifecycleProjection:
            raise PublicClaimLifecycleError("query.projection must PublicClaimLifecycleProjection")
        if type(self.residuals) is not tuple or not all(
            isinstance(item, LifecycleResidual) for item in self.residuals
        ):
            raise PublicClaimLifecycleError("query.residuals must typed tuple")
        if self.status is not None and type(self.status) is not LifecycleStatusEntry:
            raise PublicClaimLifecycleError("query.status must LifecycleStatusEntry or None")
        object.__setattr__(
            self,
            "query_root",
            leaf_hash(
                "public_claim_lifecycle_query",
                {
                    "evaluation_id": self.evaluation_id,
                    "status": self.status.to_canonical_dict() if self.status is not None else None,
                    "projection_root": self.projection.ledger_root,
                    "residual_ids": [item.residual_id for item in self.residuals],
                },
            ),
        )

    @property
    def valid(self) -> bool:
        return not self.residuals

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_lifecycle.query.internal.v0",
            "evaluation_id": self.evaluation_id,
            "status": self.status.to_canonical_dict() if self.status is not None else None,
            "projection": self.projection.to_canonical_dict(),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "query_root": self.query_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimLifecycleLedger:
    """Immutable evaluation/event tuple; no storage or replay ownership."""

    evaluations: tuple[PublicClaimEvaluation, ...]
    events: tuple[PublicClaimLifecycleEvent, ...]
    evaluation_root: str = field(init=False)
    event_root: str = field(init=False)
    ledger_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.evaluations) is not tuple or not all(
            isinstance(item, PublicClaimEvaluation) for item in self.evaluations
        ):
            raise PublicClaimLifecycleError("PublicClaimLifecycleLedger.evaluations must typed tuple")
        if type(self.events) is not tuple or not all(
            isinstance(item, PublicClaimLifecycleEvent) for item in self.events
        ):
            raise PublicClaimLifecycleError("PublicClaimLifecycleLedger.events must typed tuple")
        evaluations = tuple(sorted(self.evaluations, key=lambda item: item.evaluation_id))
        events = tuple(sorted(self.events, key=lambda item: (item.sequence, item.event_id)))
        evaluation_root = _permutation_root("public_claim_evaluation", (item.evaluation_id for item in evaluations))
        event_root = derive_event_root(events)
        ledger_root = leaf_hash(
            _LEDGER_DOMAIN,
            {
                "schema": "lawvm.public_claim_lifecycle.ledger.internal.v0",
                "evaluation_root": evaluation_root,
                "event_root": event_root,
            },
        )
        object.__setattr__(self, "evaluations", evaluations)
        object.__setattr__(self, "events", events)
        object.__setattr__(self, "evaluation_root", evaluation_root)
        object.__setattr__(self, "event_root", event_root)
        object.__setattr__(self, "ledger_root", ledger_root)

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def replay_authorized(self) -> bool:
        return False

    @property
    def status_head_root(self) -> str:
        return self.project().status_head_root

    def project(
        self,
        *,
        expected_head_root: str | None = None,
        at_sequence: int | None = None,
    ) -> PublicClaimLifecycleProjection:
        return project_lifecycle(
            self.evaluations,
            self.events,
            expected_head_root=expected_head_root,
            at_sequence=at_sequence,
        )

    def status_for(self, evaluation_id: str) -> LifecycleStatusEntry | None:
        return self.project().status_for(evaluation_id)

    def current_status(self, evaluation_id: str) -> PublicClaimLifecycleStatus | None:
        return self.project().current_status(evaluation_id)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        """Persist the immutable rows and their independently derived roots."""

        return {
            "schema": "lawvm.public_claim_lifecycle.ledger.internal.v0",
            "evaluations": [item.to_canonical_dict() for item in self.evaluations],
            "events": [item.to_canonical_dict() for item in self.events],
            "evaluation_root": self.evaluation_root,
            "event_root": self.event_root,
            "ledger_root": self.ledger_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicClaimLifecycleRebuild:
    """Rebuild result for an immutable lifecycle ledger."""

    source_ledger: PublicClaimLifecycleLedger
    rebuilt_ledger: PublicClaimLifecycleLedger
    residuals: tuple[LifecycleResidual, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @property
    def valid(self) -> bool:
        return not self.residuals

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.public_claim_lifecycle.rebuild.internal.v0",
            "source_ledger_root": self.source_ledger.ledger_root,
            "rebuilt_ledger": self.rebuilt_ledger.to_canonical_dict(),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
        }


ClaimLifecycleLedger = PublicClaimLifecycleLedger


def derive_event_root(events: Sequence[PublicClaimLifecycleEvent]) -> str:
    """Return an order/permutation-invariant root over event identities."""

    if type(events) is not tuple:
        events = tuple(events)
    if not all(isinstance(event, PublicClaimLifecycleEvent) for event in events):
        raise PublicClaimLifecycleError("derive_event_root expects lifecycle events")
    return _permutation_root(_EVENT_DOMAIN, (event.event_id for event in events))


def _status_leaf(
    evaluation_id: str,
    lifecycle_status: PublicClaimLifecycleStatus,
    replacement_evaluation_id: str,
) -> str:
    return leaf_hash(
        _STATUS_DOMAIN,
        {
            "schema": "lawvm.public_claim_lifecycle.status.internal.v0",
            "evaluation_id": evaluation_id,
            "status": lifecycle_status.value,
            "replacement_evaluation_id": replacement_evaluation_id,
        },
    )


def _status_root_from_state(
    states: dict[str, tuple[PublicClaimLifecycleStatus, str]],
) -> str:
    leaves = tuple(
        _status_leaf(evaluation_id, status, replacement)
        for evaluation_id, (status, replacement) in sorted(states.items())
    )
    return set_root(_STATUS_DOMAIN, leaves)


def derive_status_head_root(
    statuses: Sequence[LifecycleStatusEntry]
    | dict[str, tuple[PublicClaimLifecycleStatus, str] | PublicClaimLifecycleStatus],
) -> str:
    """Derive the permutation-invariant root for a status head.

    A mapping is accepted only as a local construction convenience; the
    semantic projection itself carries the typed ``LifecycleStatusEntry``
    tuple.  Status entries must have unique evaluation ids.
    """

    if isinstance(statuses, dict):
        state: dict[str, tuple[PublicClaimLifecycleStatus, str]] = {}
        for key, value in statuses.items():
            if type(key) is not str:
                raise PublicClaimLifecycleError("status mapping evaluation ids must be str")
            if isinstance(value, PublicClaimLifecycleStatus):
                state[key] = (value, "")
            elif (
                isinstance(value, tuple)
                and len(value) == 2
                and isinstance(value[0], PublicClaimLifecycleStatus)
                and type(value[1]) is str
            ):
                state[key] = (value[0], value[1])
            else:
                raise PublicClaimLifecycleError(
                    "status mapping must map ids to status or (status, replacement_id)"
                )
        if not all(
            isinstance(key, str)
            and isinstance(value, tuple)
            and len(value) == 2
            and isinstance(value[0], PublicClaimLifecycleStatus)
            and type(value[1]) is str
            for key, value in state.items()
        ):
            raise PublicClaimLifecycleError("status mapping must map ids to status or (status, replacement_id)")
        for key, (_, replacement) in state.items():
            _require_hash(key, "status mapping evaluation_id")
            if replacement:
                _require_hash(replacement, "status mapping replacement_evaluation_id")
        return _status_root_from_state(state)
    if type(statuses) is not tuple:
        statuses = tuple(statuses)
    if not all(isinstance(entry, LifecycleStatusEntry) for entry in statuses):
        raise PublicClaimLifecycleError("derive_status_head_root expects LifecycleStatusEntry tuple")
    ids = tuple(entry.evaluation_id for entry in statuses)
    if len(ids) != len(set(ids)):
        raise PublicClaimLifecycleError("status head cannot contain duplicate evaluation ids")
    return _status_root_from_state(
        {entry.evaluation_id: (entry.status, entry.replacement_evaluation_id) for entry in statuses}
    )


def _evaluation_id_matches(evaluation: PublicClaimEvaluation) -> bool:
    """Recompute the package-owned semantic id without touching lifecycle status."""

    return leaf_hash("public_claim_evaluation", evaluation._semantic_body()) == evaluation.evaluation_id


def _residual(
    code: LifecycleResidualCode,
    subject: str,
    detail: str,
    *references: str,
) -> LifecycleResidual:
    return LifecycleResidual(code=code, subject=subject, detail=detail, references=tuple(references))


def _same_supersession_subject(
    old: PublicClaimEvaluation,
    replacement: PublicClaimEvaluation,
) -> bool:
    return (
        old.manifest_root == replacement.manifest_root
        and old.claim_id == replacement.claim_id
        and old.claim_body_hash == replacement.claim_body_hash
        and old.context_id == replacement.context_id
        and old.policy_root == replacement.policy_root
    )


def _allowed_transition(
    current: PublicClaimLifecycleStatus | None,
    requested: PublicClaimLifecycleStatus,
) -> bool:
    if current is None:
        return requested is PublicClaimLifecycleStatus.ACTIVE
    allowed: dict[PublicClaimLifecycleStatus, frozenset[PublicClaimLifecycleStatus]] = {
        PublicClaimLifecycleStatus.ACTIVE: frozenset(
            {
                PublicClaimLifecycleStatus.WITHDRAWN,
                PublicClaimLifecycleStatus.TAINTED,
                PublicClaimLifecycleStatus.SUPERSEDED,
            }
        ),
        PublicClaimLifecycleStatus.WITHDRAWN: frozenset({PublicClaimLifecycleStatus.ACTIVE, PublicClaimLifecycleStatus.SUPERSEDED}),
        PublicClaimLifecycleStatus.TAINTED: frozenset({PublicClaimLifecycleStatus.ACTIVE, PublicClaimLifecycleStatus.SUPERSEDED}),
        PublicClaimLifecycleStatus.SUPERSEDED: frozenset(),
    }
    return requested in allowed[current]


def _append_entry(
    statuses: dict[str, LifecycleStatusEntry],
    event: PublicClaimLifecycleEvent,
) -> None:
    previous = statuses.get(event.evaluation_id)
    reason_codes = () if previous is None else previous.reason_codes
    witness_roots = () if previous is None else previous.witness_roots
    replacement = event.replacement_evaluation_id
    statuses[event.evaluation_id] = LifecycleStatusEntry(
        evaluation_id=event.evaluation_id,
        status=event.status,
        last_sequence=event.sequence,
        last_event_id=event.event_id,
        reason_codes=(*reason_codes, event.reason_code),
        witness_roots=(*witness_roots, event.witness_root),
        replacement_evaluation_id=replacement,
    )


def _project(
    evaluations: tuple[PublicClaimEvaluation, ...],
    events: tuple[PublicClaimLifecycleEvent, ...],
    *,
    expected_head_root: str | None,
    at_sequence: int | None,
) -> PublicClaimLifecycleProjection:
    residuals: list[LifecycleResidual] = []
    evaluation_map: dict[str, PublicClaimEvaluation] = {}
    for evaluation in evaluations:
        if not _evaluation_id_matches(evaluation):
            residuals.append(
                _residual(
                    LifecycleResidualCode.EVALUATION_ID_MISMATCH,
                    evaluation.evaluation_id,
                    "evaluation_id does not rederive from the immutable evaluator body",
                )
            )
        if evaluation.evaluation_id in evaluation_map:
            residuals.append(
                _residual(
                    LifecycleResidualCode.DUPLICATE_EVALUATION,
                    evaluation.evaluation_id,
                    "evaluation tuple contains duplicate evaluation_id entries",
                    evaluation.evaluation_id,
                )
            )
        else:
            evaluation_map[evaluation.evaluation_id] = evaluation

    if at_sequence is not None and (type(at_sequence) is not int or at_sequence < 0):
        residuals.append(
            _residual(
                LifecycleResidualCode.INVALID_QUERY_BOUND,
                "at_sequence",
                "at_sequence must be a non-negative integer",
            )
        )
        selected = ()
    elif at_sequence is None:
        selected = events
    else:
        selected = tuple(event for event in events if event.sequence <= at_sequence)

    ordered = tuple(sorted(selected, key=lambda item: (item.sequence, item.event_id)))
    sequence_values = tuple(event.sequence for event in ordered)
    if len(sequence_values) != len(set(sequence_values)):
        residuals.append(
            _residual(
                LifecycleResidualCode.DUPLICATE_SEQUENCE,
                "events",
                "multiple lifecycle events claim the same dense sequence",
            )
        )
    expected_sequences = tuple(range(len(sequence_values)))
    if sequence_values != expected_sequences:
        residuals.append(
            _residual(
                LifecycleResidualCode.NON_DENSE_SEQUENCE,
                "events",
                f"expected dense sequence {expected_sequences!r}, got {sequence_values!r}",
            )
        )
    for sequence in sorted({value for value in sequence_values if sequence_values.count(value) > 1}):
        group = tuple(event for event in ordered if event.sequence == sequence)
        if len({event.event_id for event in group}) > 1:
            residuals.append(
                _residual(
                    LifecycleResidualCode.CONFLICTING_SEQUENCE,
                    str(sequence),
                    "same sequence has incompatible event identities; no row is selected by tuple order",
                    *(event.event_id for event in group),
                )
            )

    event_ids = tuple(event.event_id for event in ordered)
    for event_id in sorted({value for value in event_ids if event_ids.count(value) > 1}):
        residuals.append(
            _residual(
                LifecycleResidualCode.DUPLICATE_EVENT,
                event_id,
                "event identity occurs more than once",
                event_id,
            )
        )

    conflicting_sequences = {
        value for value in sequence_values if sequence_values.count(value) > 1
    }
    states: dict[str, tuple[PublicClaimLifecycleStatus, str]] = {}
    status_entries: dict[str, LifecycleStatusEntry] = {}
    predecessor_root = _EMPTY_HEAD_ROOT
    applied_sequences: set[int] = set()
    for event in ordered:
        expected_event_id = leaf_hash(_EVENT_DOMAIN, event._body())
        if expected_event_id != event.event_id:
            residuals.append(
                _residual(
                    LifecycleResidualCode.EVENT_ID_MISMATCH,
                    event.event_id,
                    "event_id does not rederive from the immutable event body",
                    event.event_id,
                )
            )
        if event.evaluation_id not in evaluation_map:
            residuals.append(
                _residual(
                    LifecycleResidualCode.UNKNOWN_EVALUATION,
                    event.evaluation_id,
                    "status event references an evaluation not present in the supplied immutable result tuple",
                    event.evaluation_id,
                )
            )
        # A duplicate sequence is an ambiguity, not an ordering decision.
        # Do not let the deterministic event-id sort select one conflicting
        # transition as the winner.
        if event.sequence in conflicting_sequences:
            continue
        if event.sequence in applied_sequences:
            continue
        if event.predecessor_root != predecessor_root:
            residuals.append(
                _residual(
                    LifecycleResidualCode.PREDECESSOR_ROOT_MISMATCH,
                    event.event_id,
                    "event predecessor root is not the canonical prior status head",
                    event.predecessor_root,
                    predecessor_root,
                )
            )
        current = states.get(event.evaluation_id, (None, ""))[0]
        if event.evaluation_id not in evaluation_map or not _allowed_transition(current, event.status):
            residuals.append(
                _residual(
                    LifecycleResidualCode.INVALID_TRANSITION,
                    event.evaluation_id,
                    f"cannot transition from {current.value if current is not None else 'unregistered'!r} to {event.status.value!r}",
                    event.event_id,
                )
            )
            continue

        if event.status is PublicClaimLifecycleStatus.SUPERSEDED:
            replacement = evaluation_map.get(event.replacement_evaluation_id)
            replacement_state = states.get(event.replacement_evaluation_id)
            old = evaluation_map.get(event.evaluation_id)
            if replacement is None:
                residuals.append(
                    _residual(
                        LifecycleResidualCode.UNKNOWN_REPLACEMENT,
                        event.evaluation_id,
                        "supersession references an evaluation not present in the immutable result tuple",
                        event.replacement_evaluation_id,
                    )
                )
                continue
            if replacement_state is None or replacement_state[0] is not PublicClaimLifecycleStatus.ACTIVE:
                residuals.append(
                    _residual(
                        LifecycleResidualCode.INVALID_SUPERSESSION,
                        event.evaluation_id,
                        "supersession replacement must already be active at the predecessor head",
                        event.replacement_evaluation_id,
                    )
                )
                continue
            if old is None or not _same_supersession_subject(old, replacement):
                residuals.append(
                    _residual(
                        LifecycleResidualCode.INVALID_SUPERSESSION,
                        event.evaluation_id,
                        "supersession replacement must preserve exact claim, context, policy, and declaration subject",
                        event.replacement_evaluation_id,
                    )
                )
                continue

        candidate_states = dict(states)
        candidate_states[event.evaluation_id] = (event.status, event.replacement_evaluation_id)
        expected_status_head = _status_root_from_state(candidate_states)
        if event.status_head_root != expected_status_head:
            residuals.append(
                _residual(
                    LifecycleResidualCode.STATUS_HEAD_ROOT_MISMATCH,
                    event.event_id,
                    "event status_head_root does not rederive from the resulting status map",
                    event.status_head_root,
                    expected_status_head,
                )
            )
        states = candidate_states
        _append_entry(status_entries, event)
        predecessor_root = expected_status_head
        applied_sequences.add(event.sequence)

    status_tuple = tuple(status_entries[key] for key in sorted(status_entries))
    status_head_root = _status_root_from_state(states)
    if expected_head_root is not None:
        try:
            expected = _require_hash(expected_head_root, "expected_head_root")
        except PublicClaimLifecycleError:
            residuals.append(
                _residual(
                    LifecycleResidualCode.STALE_HEAD,
                    "expected_head_root",
                    "supplied expected head is not a content hash",
                )
            )
        else:
            if expected != status_head_root:
                residuals.append(
                    _residual(
                        LifecycleResidualCode.STALE_HEAD,
                        "status_head_root",
                        "query head does not equal the freshly derived status head",
                        expected,
                        status_head_root,
                    )
                )

    # ``at_sequence`` is a query upper bound, not a newly applied event.  The
    # projected head must report the last retained sequence so callers cannot
    # mistake a future query bound for a committed lifecycle transition.
    head_sequence = max(sequence_values, default=-1)
    event_root = derive_event_root(ordered)
    # The map is only the lookup index used for event binding.  It cannot be
    # the root input: duplicate evaluation rows are a typed residual, but
    # collapsing them through the index would make the malformed projection
    # hash-identical to a clean one.  Root the retained typed tuple so the
    # duplicate population remains visible in the evidence commitment.
    evaluation_root = _permutation_root(
        "public_claim_evaluation",
        (item.evaluation_id for item in evaluations),
    )
    residual_tuple = tuple(sorted({item.residual_id: item for item in residuals}.values(), key=lambda item: item.residual_id))
    ledger_root = leaf_hash(
        _LEDGER_DOMAIN,
        {
            "schema": "lawvm.public_claim_lifecycle.ledger.internal.v0",
            "evaluation_root": evaluation_root,
            "event_root": event_root,
            "status_head_root": status_head_root,
        },
    )
    return PublicClaimLifecycleProjection(
        evaluations=evaluations,
        events=ordered,
        statuses=status_tuple,
        residuals=residual_tuple,
        event_root=event_root,
        status_head_root=status_head_root,
        head_sequence=head_sequence,
        ledger_root=ledger_root,
    )


def project_lifecycle(
    evaluations: Sequence[PublicClaimEvaluation] | PublicClaimLifecycleLedger,
    events: Sequence[PublicClaimLifecycleEvent] = (),
    *,
    expected_head_root: str | None = None,
    at_sequence: int | None = None,
) -> PublicClaimLifecycleProjection:
    """Historically reconstruct lifecycle status from immutable tuples.

    This projection is never an authoritative current-head claim.  For
    store-backed currentness use :func:`query_public_claim_current`.
    """

    if isinstance(evaluations, PublicClaimLifecycleLedger):
        if events:
            raise PublicClaimLifecycleError("events cannot be supplied alongside a lifecycle ledger")
        return evaluations.project(expected_head_root=expected_head_root, at_sequence=at_sequence)
    if type(evaluations) is not tuple:
        evaluations = tuple(evaluations)
    if type(events) is not tuple:
        events = tuple(events)
    if not all(isinstance(item, PublicClaimEvaluation) for item in evaluations):
        raise PublicClaimLifecycleError("evaluations must be PublicClaimEvaluation tuple")
    if not all(isinstance(item, PublicClaimLifecycleEvent) for item in events):
        raise PublicClaimLifecycleError("events must be PublicClaimLifecycleEvent tuple")
    evaluation_values = tuple(evaluations)
    ordered_evaluations = tuple(
        sorted(evaluation_values, key=lambda item: item.evaluation_id)
    )
    return _project(
        ordered_evaluations,
        tuple(events),
        expected_head_root=expected_head_root,
        at_sequence=at_sequence,
    )


project_public_claim_lifecycle = project_lifecycle


def validate_lifecycle(
    evaluations: Sequence[PublicClaimEvaluation] | PublicClaimLifecycleLedger,
    events: Sequence[PublicClaimLifecycleEvent] = (),
    *,
    expected_head_root: str | None = None,
    at_sequence: int | None = None,
) -> tuple[LifecycleResidual, ...]:
    """Return all typed lifecycle residuals; no invalid lane is dropped."""

    return project_lifecycle(
        evaluations,
        events,
        expected_head_root=expected_head_root,
        at_sequence=at_sequence,
    ).residuals


def query_current_status(
    evaluations: Sequence[PublicClaimEvaluation] | PublicClaimLifecycleLedger,
    events: Sequence[PublicClaimLifecycleEvent] = (),
    *,
    evaluation_id: str,
    expected_head_root: str | None = None,
    at_sequence: int | None = None,
) -> LifecycleStatusEntry | None:
    """Historical status lookup for one evaluation id over a supplied tuple.

    Despite the legacy name, this does **not** establish store-backed
    currentness.  Prefer :func:`query_public_claim_current` when the caller
    needs an authoritative current-head answer.
    """

    projection = project_lifecycle(
        evaluations,
        events,
        expected_head_root=expected_head_root,
        at_sequence=at_sequence,
    )
    return projection.status_for(evaluation_id)


query_public_claim_status = query_current_status


def query_lifecycle_status(
    evaluations: Sequence[PublicClaimEvaluation] | PublicClaimLifecycleLedger,
    events: Sequence[PublicClaimLifecycleEvent] = (),
    *,
    evaluation_id: str,
    expected_head_root: str | None = None,
    at_sequence: int | None = None,
) -> PublicClaimLifecycleQuery:
    """Return one historical status together with query-time validation evidence.

    This query reconstructs over the supplied tuple.  It does not claim
    store-backed currentness; see :func:`query_public_claim_current`.
    """

    projection = project_lifecycle(
        evaluations,
        events,
        expected_head_root=expected_head_root,
        at_sequence=at_sequence,
    )
    residuals = list(projection.residuals)
    try:
        _require_hash(evaluation_id, "query.evaluation_id")
    except PublicClaimLifecycleError:
        residuals.append(
            _residual(
                LifecycleResidualCode.UNKNOWN_EVALUATION,
                "evaluation_id",
                "query evaluation id is not a content hash",
            )
        )
    status = projection.status_for(evaluation_id)
    if status is None and not any(
        item.code is LifecycleResidualCode.UNKNOWN_EVALUATION and item.subject == evaluation_id
        for item in residuals
    ):
        residuals.append(
            _residual(
                LifecycleResidualCode.UNKNOWN_EVALUATION,
                evaluation_id,
                "query evaluation id is absent from the supplied lifecycle ledger",
            )
        )
    unique = tuple(sorted({item.residual_id: item for item in residuals}.values(), key=lambda item: item.residual_id))
    return PublicClaimLifecycleQuery(evaluation_id=evaluation_id, status=status, projection=projection, residuals=unique)


def rebuild_lifecycle_ledger(
    ledger: PublicClaimLifecycleLedger,
) -> PublicClaimLifecycleRebuild:
    """Rebuild a persisted ledger from its immutable typed rows.

    The source roots are checked after the fresh ledger is built.  A mutated
    persisted root is retained as a typed residual; rows are never silently
    discarded or re-sequenced.
    """

    if type(ledger) is not PublicClaimLifecycleLedger:
        raise PublicClaimLifecycleError("ledger must be exactly PublicClaimLifecycleLedger")
    rebuilt = PublicClaimLifecycleLedger(evaluations=ledger.evaluations, events=ledger.events)
    residuals: list[LifecycleResidual] = []
    if ledger.evaluation_root != rebuilt.evaluation_root:
        residuals.append(
            _residual(
                LifecycleResidualCode.EVALUATION_ROOT_MISMATCH,
                "evaluation_root",
                "persisted evaluation root does not rederive from immutable evaluation rows",
                rebuilt.evaluation_root,
                ledger.evaluation_root,
            )
        )
    if ledger.event_root != rebuilt.event_root:
        residuals.append(
            _residual(
                LifecycleResidualCode.EVENT_ROOT_MISMATCH,
                "event_root",
                "persisted event root does not rederive from immutable lifecycle events",
                rebuilt.event_root,
                ledger.event_root,
            )
        )
    if ledger.ledger_root != rebuilt.ledger_root:
        residuals.append(
            _residual(
                LifecycleResidualCode.LEDGER_ROOT_MISMATCH,
                "ledger_root",
                "persisted ledger root does not rederive from immutable rows",
                rebuilt.ledger_root,
                ledger.ledger_root,
            )
        )
    return PublicClaimLifecycleRebuild(source_ledger=ledger, rebuilt_ledger=rebuilt, residuals=tuple(residuals))


def make_lifecycle_event(
    evaluation: PublicClaimEvaluation,
    status: PublicClaimLifecycleStatus,
    *,
    prior_events: Sequence[PublicClaimLifecycleEvent] = (),
    evaluations: Sequence[PublicClaimEvaluation] = (),
    reason_code: str = "lifecycle_status_changed",
    witness_root: str = _DEFAULT_WITNESS_ROOT,
    replacement_evaluation: PublicClaimEvaluation | None = None,
    replacement_evaluation_id: str = "",
    sequence: int | None = None,
) -> PublicClaimLifecycleEvent:
    """Build one event with canonical predecessor and resulting head roots."""

    known_evaluations = tuple(evaluations)
    if all(item.evaluation_id != evaluation.evaluation_id for item in known_evaluations):
        known_evaluations = (*known_evaluations, evaluation)
    if replacement_evaluation is not None and all(
        item.evaluation_id != replacement_evaluation.evaluation_id for item in known_evaluations
    ):
        known_evaluations = (*known_evaluations, replacement_evaluation)
    prior = project_lifecycle(known_evaluations, tuple(prior_events))
    if prior.residuals:
        raise PublicClaimLifecycleError(
            "cannot append to a lifecycle with residuals: "
            + ", ".join(item.code.value for item in prior.residuals)
        )
    next_sequence = max((item.sequence for item in prior.events), default=-1) + 1 if sequence is None else sequence
    current = prior.status_for(evaluation.evaluation_id)
    if status is PublicClaimLifecycleStatus.SUPERSEDED:
        replacement_id = replacement_evaluation_id or (
            replacement_evaluation.evaluation_id if replacement_evaluation is not None else ""
        )
    else:
        replacement_id = ""
    candidate_states = {
        entry.evaluation_id: (entry.status, entry.replacement_evaluation_id)
        for entry in prior.statuses
    }
    candidate_states[evaluation.evaluation_id] = (status, replacement_id)
    predecessor = prior.status_head_root
    status_head = _status_root_from_state(candidate_states)
    event = PublicClaimLifecycleEvent(
        sequence=next_sequence,
        evaluation_id=evaluation.evaluation_id,
        status=status,
        reason_code=reason_code,
        witness_root=witness_root,
        predecessor_root=predecessor,
        status_head_root=status_head,
        replacement_evaluation_id=replacement_id,
    )
    projected = project_lifecycle((*known_evaluations,), (*prior_events, event))
    if projected.residuals:
        raise PublicClaimLifecycleError(
            "constructed lifecycle event is not admissible: "
            + ", ".join(item.code.value for item in projected.residuals)
        )
    del current  # current is retained above as a typed diagnostic/debug seam.
    return event


def register_lifecycle_event(
    evaluation: PublicClaimEvaluation,
    *,
    reason_code: str = "evaluation_registered",
    witness_root: str = _DEFAULT_WITNESS_ROOT,
) -> PublicClaimLifecycleEvent:
    """Create the initial ACTIVE event for one immutable evaluation."""

    return make_lifecycle_event(
        evaluation,
        PublicClaimLifecycleStatus.ACTIVE,
        reason_code=reason_code,
        witness_root=witness_root,
    )


# Type aliases retain the candidate/reference vocabulary without creating a
# second semantic carrier.
TypeLifecycleEvent: TypeAlias = PublicClaimLifecycleEvent
TypeLifecycleResidual: TypeAlias = LifecycleResidual


def public_claim_event_kind(
    lifecycle_status: PublicClaimLifecycleStatus,
) -> LifecycleEventKind:
    """Map family-local status onto the shared lifecycle event vocabulary."""

    mapping = {
        PublicClaimLifecycleStatus.ACTIVE: LifecycleEventKind.PUBLICATION,
        PublicClaimLifecycleStatus.WITHDRAWN: LifecycleEventKind.WITHDRAWAL,
        PublicClaimLifecycleStatus.TAINTED: LifecycleEventKind.TAINT,
        PublicClaimLifecycleStatus.SUPERSEDED: LifecycleEventKind.SUPERSESSION,
    }
    try:
        return mapping[lifecycle_status]
    except KeyError as exc:
        raise PublicClaimLifecycleError(
            f"unsupported public-claim lifecycle status: {lifecycle_status!r}"
        ) from exc


def public_claim_account_id(evaluations: Sequence[PublicClaimEvaluation]) -> str:
    """Derive the shared-protocol account id for one evaluation ledger."""

    if type(evaluations) is not tuple:
        evaluations = tuple(evaluations)
    if not evaluations:
        raise PublicClaimLifecycleError("public_claim_account_id requires evaluations")
    if not all(isinstance(item, PublicClaimEvaluation) for item in evaluations):
        raise PublicClaimLifecycleError("evaluations must be PublicClaimEvaluation tuple")
    evaluation_root = _permutation_root(
        "public_claim_evaluation",
        (item.evaluation_id for item in evaluations),
    )
    return leaf_hash(
        "public_claim_lifecycle_account",
        {
            "schema": "lawvm.public_claim_lifecycle.account.internal.v0",
            "family_id": PUBLIC_CLAIM_LIFECYCLE_FAMILY.value,
            "evaluation_root": evaluation_root,
        },
    )


def _family_payload_root(
    evaluation_id: str,
    lifecycle_status: PublicClaimLifecycleStatus,
    replacement_evaluation_id: str,
) -> str:
    return leaf_hash(
        "public_claim_lifecycle_payload",
        {
            "schema": "lawvm.public_claim_lifecycle.payload.internal.v0",
            "evaluation_id": evaluation_id,
            "lifecycle_status": lifecycle_status.value,
            "replacement_evaluation_id": replacement_evaluation_id,
        },
    )


def _translate_public_claim_events(
    evaluations: Sequence[PublicClaimEvaluation],
    events: Sequence[PublicClaimLifecycleEvent],
) -> tuple[str, tuple[ArtifactLifecycleEventRecord, ...]]:
    """Translate family-local events into shared-protocol records with protocol roots."""

    from lawvm.core.artifact_lifecycle.protocol import (
        EMPTY_ACCOUNT_HEAD_ROOT,
        derive_account_head_root,
    )

    account_id = public_claim_account_id(evaluations)
    event_tuple = tuple(events)
    ordered_list = list(event_tuple)
    ordered_list.sort(key=lambda item: (item.sequence, item.event_id))
    ordered: tuple[PublicClaimLifecycleEvent, ...] = tuple(ordered_list)
    translated: list[ArtifactLifecycleEventRecord] = []
    states: dict[str, tuple[LifecycleEventKind, str]] = {}
    predecessor = EMPTY_ACCOUNT_HEAD_ROOT
    for event in ordered:
        kind = public_claim_event_kind(event.status)
        if (
            kind is LifecycleEventKind.PUBLICATION
            and any(
                prior.evaluation_id == event.evaluation_id and prior.sequence < event.sequence
                for prior in ordered
            )
        ):
            kind = LifecycleEventKind.RESTORATION
        candidate = dict(states)
        candidate[event.evaluation_id] = (kind, event.replacement_evaluation_id)
        account_head = derive_account_head_root(
            {
                subject_id: (event_kind, replacement)
                for subject_id, (event_kind, replacement) in candidate.items()
            }
        )
        translated.append(
            ArtifactLifecycleEventRecord(
                family_id=PUBLIC_CLAIM_LIFECYCLE_FAMILY,
                account_id=account_id,
                subject_id=event.evaluation_id,
                sequence=event.sequence,
                event_kind=kind,
                reason_code=event.reason_code,
                witness_root=event.witness_root,
                predecessor_event_root=predecessor,
                account_head_root=account_head,
                replacement_subject_id=event.replacement_evaluation_id,
                family_payload_root=_family_payload_root(
                    event.evaluation_id,
                    event.status,
                    event.replacement_evaluation_id,
                ),
            )
        )
        states = candidate
        predecessor = account_head
    return account_id, tuple(translated)


def _translate_validated_public_claim_events(
    evaluations: Sequence[PublicClaimEvaluation],
    events: Sequence[PublicClaimLifecycleEvent],
) -> tuple[str, tuple[ArtifactLifecycleEventRecord, ...]]:
    """Validate one family history, then translate it.

    Protocol translation recomputes account roots and would otherwise hide a
    bad predecessor or status-head root. Family residuals refuse that
    translation; source sequences are not renumbered.
    """

    if type(evaluations) is not tuple:
        evaluations = tuple(evaluations)
    if type(events) is not tuple:
        events = tuple(events)
    projection = project_lifecycle(evaluations, events)
    if projection.residuals:
        raise PublicClaimPublicationRefusal(projection.residuals)
    return _translate_public_claim_events(evaluations, events)


def publish_public_claim_events(
    store: ArtifactLifecycleStore,
    evaluations: Sequence[PublicClaimEvaluation],
    events: Sequence[PublicClaimLifecycleEvent],
    *,
    actor: LifecycleActorBinding | None = None,
    times: LifecycleTimeBinding | None = None,
) -> CurrentHeadCommitment:
    """Publish a valid family history into the shared store as the current head.

    The family projection is checked before translation. Residuals, including
    a non-dense sequence, refuse publication. Source sequences are not
    renumbered, and no current-head commitment is stored for a refused history.
    """

    if type(store) is not ArtifactLifecycleStore:
        raise PublicClaimLifecycleError("store must ArtifactLifecycleStore")
    if type(evaluations) is not tuple:
        evaluations = tuple(evaluations)
    if type(events) is not tuple:
        events = tuple(events)
    account_id, translated = _translate_validated_public_claim_events(evaluations, events)
    existing = store.get(PUBLIC_CLAIM_LIFECYCLE_FAMILY, account_id)
    if existing is not None and existing.events:
        raise PublicClaimLifecycleError(
            "public-claim lifecycle account already has store-backed events"
        )
    if actor is not None or times is not None:
        rebound: list[ArtifactLifecycleEventRecord] = []
        for item in translated:
            rebound.append(
                ArtifactLifecycleEventRecord(
                    family_id=item.family_id,
                    account_id=item.account_id,
                    subject_id=item.subject_id,
                    sequence=item.sequence,
                    event_kind=item.event_kind,
                    reason_code=item.reason_code,
                    witness_root=item.witness_root,
                    predecessor_event_root=item.predecessor_event_root,
                    account_head_root=item.account_head_root,
                    actor=LifecycleActorBinding() if actor is None else actor,
                    times=LifecycleTimeBinding() if times is None else times,
                    replacement_subject_id=item.replacement_subject_id,
                    dependency_heads=item.dependency_heads,
                    family_payload_root=item.family_payload_root,
                )
            )
        translated = tuple(rebound)
    rebuilt = ArtifactLifecycleAccount(
        family_id=PUBLIC_CLAIM_LIFECYCLE_FAMILY,
        account_id=account_id,
        events=translated,
    )
    try:
        return store.install_account(rebuilt)
    except ArtifactLifecycleError as exc:
        raise PublicClaimLifecycleError(str(exc)) from exc


def query_public_claim_current(
    store: ArtifactLifecycleStore,
    evaluations: Sequence[PublicClaimEvaluation],
    events: Sequence[PublicClaimLifecycleEvent] | Sequence[ArtifactLifecycleEventRecord] | None = None,
) -> ArtifactLifecycleQuery:
    """Exact current-head query for the public-claim evaluation family.

    Family-local events are validated before translation. A residual history,
    including a replaced predecessor or status-head root, raises
    :class:`PublicClaimPublicationRefusal` and is not returned as current.
    The query result's residual channel is the shared protocol vocabulary and
    cannot carry every family code, so the refusal keeps the family residuals.

    A valid family tuple still cannot claim currentness unless it matches the
    store head. A historical prefix that omits a later withdrawal stays a
    store-head mismatch.
    """

    if type(store) is not ArtifactLifecycleStore:
        raise PublicClaimLifecycleError("store must ArtifactLifecycleStore")
    evaluation_tuple = tuple(evaluations)
    account_id = public_claim_account_id(evaluation_tuple)
    if events is None:
        return store.query_current(
            family_id=PUBLIC_CLAIM_LIFECYCLE_FAMILY,
            account_id=account_id,
        )
    event_list = list(events)
    if event_list and isinstance(event_list[0], PublicClaimLifecycleEvent):
        family_events = tuple(
            item for item in event_list if isinstance(item, PublicClaimLifecycleEvent)
        )
        if len(family_events) != len(event_list):
            raise PublicClaimLifecycleError(
                "mixed public-claim and protocol event tuples are not supported"
            )
        _account_id, translated = _translate_validated_public_claim_events(
            evaluation_tuple,
            family_events,
        )
        return store.query_current(
            family_id=PUBLIC_CLAIM_LIFECYCLE_FAMILY,
            account_id=account_id,
            events=translated,
        )
    protocol_events = tuple(
        item for item in event_list if isinstance(item, ArtifactLifecycleEventRecord)
    )
    if len(protocol_events) != len(event_list):
        raise PublicClaimLifecycleError(
            "events must be PublicClaimLifecycleEvent or ArtifactLifecycleEventRecord rows"
        )
    return store.query_current(
        family_id=PUBLIC_CLAIM_LIFECYCLE_FAMILY,
        account_id=account_id,
        events=protocol_events,
    )


def project_public_claim_historical_account(
    evaluations: Sequence[PublicClaimEvaluation],
    events: Sequence[PublicClaimLifecycleEvent],
    *,
    at_sequence: int | None = None,
) -> ArtifactLifecycleQuery:
    """Historical shared-protocol projection (never claims currentness).

    Family events are validated before translation. Invalid history raises
    :class:`PublicClaimPublicationRefusal` with the family residuals instead
    of a clean historical account. A valid projection still reports
    ``claims_current`` false.
    """

    account_id, translated = _translate_validated_public_claim_events(evaluations, events)
    return query_artifact_lifecycle(
        translated,
        family_id=PUBLIC_CLAIM_LIFECYCLE_FAMILY,
        account_id=account_id,
        view_kind=LifecycleViewKind.HISTORICAL,
        at_sequence=at_sequence,
    )
