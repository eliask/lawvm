"""Typed carriers and pure query algebra for artifact-family lifecycles."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, set_root

ARTIFACT_LIFECYCLE_PROTOCOL_ID: Final[str] = "lawvm.artifact_lifecycle.protocol.v1"
_EVENT_DOMAIN: Final[str] = "artifact_lifecycle_event"
_ACCOUNT_DOMAIN: Final[str] = "artifact_lifecycle_account"
_HEAD_DOMAIN: Final[str] = "artifact_lifecycle_account_head"
_COMMIT_DOMAIN: Final[str] = "artifact_lifecycle_current_head"
_RESIDUAL_DOMAIN: Final[str] = "artifact_lifecycle_residual"
_QUERY_DOMAIN: Final[str] = "artifact_lifecycle_query"
_EVENT_SCHEMA: Final[str] = "lawvm.artifact_lifecycle.event.internal.v0"
_ACCOUNT_SCHEMA: Final[str] = "lawvm.artifact_lifecycle.account.internal.v0"
_HEAD_SCHEMA: Final[str] = "lawvm.artifact_lifecycle.account_head.internal.v0"
_EMPTY_HEAD_ROOT: Final[str] = set_root(_HEAD_DOMAIN, ())
_UNSPECIFIED_ACTOR: Final[str] = leaf_hash(
    "artifact_lifecycle_actor",
    {"schema": "lawvm.artifact_lifecycle.actor.internal.v0", "kind": "unspecified"},
)
_UNSPECIFIED_AUTHORITY: Final[str] = leaf_hash(
    "artifact_lifecycle_authority",
    {"schema": "lawvm.artifact_lifecycle.authority.internal.v0", "kind": "unspecified"},
)
_UNSPECIFIED_TIME: Final[str] = "unspecified"


class ArtifactLifecycleError(ValueError):
    """Malformed lifecycle carrier or protocol misuse."""


class ArtifactFamilyId(StrEnum):
    """Closed registry of narrow reliance-bearing lifecycle families.

    Adding a family is an explicit change.  Families do not share a status
    enum — only this protocol's event/account/query waist.
    """

    PUBLIC_CLAIM_EVALUATION = "public_claim_evaluation"
    STAGE_ARTIFACT = "stage_artifact"


class LifecycleEventKind(StrEnum):
    """Shared typed lifecycle *events* (not a universal artifact status)."""

    PUBLICATION = "publication"
    SUPERSESSION = "supersession"
    WITHDRAWAL = "withdrawal"
    TAINT = "taint"
    RESTORATION = "restoration"
    EXPIRY = "expiry"
    CORRUPTION = "corruption"
    MIGRATION = "migration"


class LifecycleViewKind(StrEnum):
    """Whether a query claims currentness or only historical reconstruction."""

    HISTORICAL = "historical"
    CURRENT = "current"


class ArtifactLifecycleResidualCode(StrEnum):
    """Closed residual vocabulary for lifecycle account/query disagreements."""

    UNKNOWN_FAMILY = "unknown_family"
    UNKNOWN_SUBJECT = "unknown_subject"
    DUPLICATE_EVENT = "duplicate_event"
    DUPLICATE_SEQUENCE = "duplicate_sequence"
    NON_DENSE_SEQUENCE = "non_dense_sequence"
    CONFLICTING_SEQUENCE = "conflicting_sequence"
    EVENT_ID_MISMATCH = "event_id_mismatch"
    PREDECESSOR_ROOT_MISMATCH = "predecessor_root_mismatch"
    ACCOUNT_HEAD_MISMATCH = "account_head_mismatch"
    MISSING_CURRENT_HEAD = "missing_current_head"
    HISTORICAL_TUPLE_CLAIMED_AS_CURRENT = "historical_tuple_claimed_as_current"
    CURRENT_HEAD_MISMATCH = "current_head_mismatch"
    INVALID_QUERY_BOUND = "invalid_query_bound"
    DEPENDENCY_STALE = "dependency_stale"
    INVALID_SUPERSESSION = "invalid_supersession"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"


def _require_text(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise ArtifactLifecycleError(f"{field_name} must be exactly str")
    if value != nfc(value) or value != value.strip():
        raise ArtifactLifecycleError(f"{field_name} must be stripped NFC text")
    if not allow_empty and not value:
        raise ArtifactLifecycleError(f"{field_name} must be non-empty")
    return value


def _require_hash(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    text = _require_text(value, field_name, allow_empty=allow_empty)
    if not text and allow_empty:
        return text
    if len(text) != 71 or not text.startswith("sha256:"):
        raise ArtifactLifecycleError(f"{field_name} must be a sha256: content hash")
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise ArtifactLifecycleError(f"{field_name} has non-hex digest text") from exc
    return text


def _tuple_hashes(values: JsonValue, field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise ArtifactLifecycleError(f"{field_name} must be exactly tuple")
    return tuple(sorted({_require_hash(value, field_name) for value in values}))


def _normalize_root_pairs(
    name: str,
    pairs: Sequence[tuple[str, str]] | Mapping[str, str],
) -> tuple[tuple[str, str], ...]:
    if isinstance(pairs, Mapping):
        items = list(pairs.items())
    else:
        items = list(pairs)
    normalized: list[tuple[str, str]] = []
    seen: set[str] = set()
    for role, root in items:
        role_text = _require_text(role, f"{name}.role")
        root_text = _require_hash(root, f"{name}[{role_text}]")
        if role_text in seen:
            raise ArtifactLifecycleError(f"{name} roles must be unique: {role_text!r}")
        seen.add(role_text)
        normalized.append((role_text, root_text))
    return tuple(sorted(normalized))


def _permutation_root(domain: str, values: Iterable[str]) -> str:
    ordered = tuple(sorted(values))
    if len(ordered) == len(set(ordered)):
        return set_root(domain, ordered)
    return leaf_hash(domain, {"schema": f"{domain}.duplicate", "values": list(ordered)})


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LifecycleActorBinding:
    """Actor/authority evidence for one lifecycle event (non-granting)."""

    actor_id: str = _UNSPECIFIED_ACTOR
    authority_root: str = _UNSPECIFIED_AUTHORITY

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "actor_id", _require_hash(self.actor_id, "actor_id"))
        object.__setattr__(
            self,
            "authority_root",
            _require_hash(self.authority_root, "authority_root"),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.artifact_lifecycle.actor.internal.v0",
            "actor_id": self.actor_id,
            "authority_root": self.authority_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LifecycleTimeBinding:
    """Observation time and effective time for one lifecycle event."""

    observation_time: str = _UNSPECIFIED_TIME
    effective_time: str = _UNSPECIFIED_TIME

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "observation_time",
            _require_text(self.observation_time, "observation_time"),
        )
        object.__setattr__(
            self,
            "effective_time",
            _require_text(self.effective_time, "effective_time"),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.artifact_lifecycle.time.internal.v0",
            "observation_time": self.observation_time,
            "effective_time": self.effective_time,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ArtifactLifecycleResidual:
    """One retained lifecycle disagreement or blocking structural gap."""

    code: ArtifactLifecycleResidualCode
    subject: str
    detail: str
    references: tuple[str, ...] = ()
    blocking: bool = True
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, ArtifactLifecycleResidualCode):
            raise ArtifactLifecycleError(
                "ArtifactLifecycleResidual.code must ArtifactLifecycleResidualCode"
            )
        _require_text(self.subject, "ArtifactLifecycleResidual.subject")
        _require_text(self.detail, "ArtifactLifecycleResidual.detail")
        references = tuple(
            sorted(
                {
                    _require_text(value, "ArtifactLifecycleResidual.references[]")
                    for value in self.references
                }
            )
        )
        object.__setattr__(self, "references", references)
        object.__setattr__(self, "residual_id", leaf_hash(_RESIDUAL_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.artifact_lifecycle.residual.internal.v0",
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "references": list(self.references),
            "blocking": self.blocking,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "residual_id": self.residual_id}


def _residual(
    code: ArtifactLifecycleResidualCode,
    subject: str,
    detail: str,
    *references: str,
) -> ArtifactLifecycleResidual:
    return ArtifactLifecycleResidual(
        code=code,
        subject=subject,
        detail=detail,
        references=tuple(references),
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ArtifactLifecycleEventRecord:
    """One immutable append-only lifecycle event for one family subject.

    ``family_payload_root`` commits family-local status/payload bytes without
    collapsing families into one status enum.  Events never authorize replay.
    """

    family_id: ArtifactFamilyId
    account_id: str
    subject_id: str
    sequence: int
    event_kind: LifecycleEventKind
    reason_code: str
    witness_root: str
    predecessor_event_root: str
    account_head_root: str
    actor: LifecycleActorBinding = field(default_factory=LifecycleActorBinding)
    times: LifecycleTimeBinding = field(default_factory=LifecycleTimeBinding)
    replacement_subject_id: str = ""
    dependency_heads: tuple[tuple[str, str], ...] = ()
    family_payload_root: str = ""
    event_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.family_id, ArtifactFamilyId):
            raise ArtifactLifecycleError("family_id must ArtifactFamilyId")
        if type(self.sequence) is not int or self.sequence < 0:
            raise ArtifactLifecycleError("sequence must be non-negative int")
        if not isinstance(self.event_kind, LifecycleEventKind):
            raise ArtifactLifecycleError("event_kind must LifecycleEventKind")
        if type(self.actor) is not LifecycleActorBinding:
            raise ArtifactLifecycleError("actor must LifecycleActorBinding")
        if type(self.times) is not LifecycleTimeBinding:
            raise ArtifactLifecycleError("times must LifecycleTimeBinding")
        object.__setattr__(self, "account_id", _require_hash(self.account_id, "account_id"))
        object.__setattr__(self, "subject_id", _require_hash(self.subject_id, "subject_id"))
        object.__setattr__(
            self,
            "reason_code",
            _require_text(self.reason_code, "reason_code"),
        )
        object.__setattr__(
            self,
            "witness_root",
            _require_hash(self.witness_root, "witness_root"),
        )
        object.__setattr__(
            self,
            "predecessor_event_root",
            _require_hash(self.predecessor_event_root, "predecessor_event_root"),
        )
        object.__setattr__(
            self,
            "account_head_root",
            _require_hash(self.account_head_root, "account_head_root"),
        )
        if self.event_kind is LifecycleEventKind.SUPERSESSION:
            object.__setattr__(
                self,
                "replacement_subject_id",
                _require_hash(self.replacement_subject_id, "replacement_subject_id"),
            )
            if self.replacement_subject_id == self.subject_id:
                raise ArtifactLifecycleError("a subject cannot supersede itself")
        elif self.replacement_subject_id:
            raise ArtifactLifecycleError(
                "replacement_subject_id is valid only for SUPERSESSION events"
            )
        object.__setattr__(
            self,
            "dependency_heads",
            _normalize_root_pairs("dependency_heads", self.dependency_heads),
        )
        if self.family_payload_root:
            object.__setattr__(
                self,
                "family_payload_root",
                _require_hash(self.family_payload_root, "family_payload_root"),
            )
        object.__setattr__(self, "event_id", leaf_hash(_EVENT_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": _EVENT_SCHEMA,
            "protocol_id": ARTIFACT_LIFECYCLE_PROTOCOL_ID,
            "family_id": self.family_id.value,
            "account_id": self.account_id,
            "subject_id": self.subject_id,
            "sequence": self.sequence,
            "event_kind": self.event_kind.value,
            "reason_code": self.reason_code,
            "witness_root": self.witness_root,
            "predecessor_event_root": self.predecessor_event_root,
            "account_head_root": self.account_head_root,
            "actor": self.actor.to_canonical_dict(),
            "times": self.times.to_canonical_dict(),
            "replacement_subject_id": self.replacement_subject_id,
            "dependency_heads": [[role, root] for role, root in self.dependency_heads],
            "family_payload_root": self.family_payload_root,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "event_id": self.event_id}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CurrentHeadCommitment:
    """Exact current-head binding issued by a family store.

    A caller-supplied event tuple alone is never a current-head commitment.
    """

    family_id: ArtifactFamilyId
    account_id: str
    event_root: str
    account_head_root: str
    head_sequence: int
    commitment_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.family_id, ArtifactFamilyId):
            raise ArtifactLifecycleError("family_id must ArtifactFamilyId")
        if type(self.head_sequence) is not int or self.head_sequence < -1:
            raise ArtifactLifecycleError("head_sequence must be int >= -1")
        object.__setattr__(self, "account_id", _require_hash(self.account_id, "account_id"))
        object.__setattr__(self, "event_root", _require_hash(self.event_root, "event_root"))
        object.__setattr__(
            self,
            "account_head_root",
            _require_hash(self.account_head_root, "account_head_root"),
        )
        object.__setattr__(
            self,
            "commitment_id",
            leaf_hash(
                _COMMIT_DOMAIN,
                {
                    "schema": "lawvm.artifact_lifecycle.current_head.internal.v0",
                    "family_id": self.family_id.value,
                    "account_id": self.account_id,
                    "event_root": self.event_root,
                    "account_head_root": self.account_head_root,
                    "head_sequence": self.head_sequence,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.artifact_lifecycle.current_head.internal.v0",
            "family_id": self.family_id.value,
            "account_id": self.account_id,
            "event_root": self.event_root,
            "account_head_root": self.account_head_root,
            "head_sequence": self.head_sequence,
            "commitment_id": self.commitment_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ArtifactLifecycleAccount:
    """Immutable append-only event account for one family ledger."""

    family_id: ArtifactFamilyId
    account_id: str
    events: tuple[ArtifactLifecycleEventRecord, ...]
    event_root: str = field(init=False)
    account_head_root: str = field(init=False)
    head_sequence: int = field(init=False)
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.family_id, ArtifactFamilyId):
            raise ArtifactLifecycleError("family_id must ArtifactFamilyId")
        object.__setattr__(self, "account_id", _require_hash(self.account_id, "account_id"))
        if type(self.events) is not tuple or not all(
            isinstance(item, ArtifactLifecycleEventRecord) for item in self.events
        ):
            raise ArtifactLifecycleError("events must typed ArtifactLifecycleEventRecord tuple")
        for event in self.events:
            if event.family_id is not self.family_id:
                raise ArtifactLifecycleError("event family_id must match account family_id")
            if event.account_id != self.account_id:
                raise ArtifactLifecycleError("event account_id must match account_id")
        events = tuple(sorted(self.events, key=lambda item: (item.sequence, item.event_id)))
        event_root = derive_event_root(events)
        projection = project_artifact_lifecycle(
            family_id=self.family_id,
            account_id=self.account_id,
            events=events,
            view_kind=LifecycleViewKind.HISTORICAL,
        )
        object.__setattr__(self, "events", events)
        object.__setattr__(self, "event_root", event_root)
        object.__setattr__(self, "account_head_root", projection.account_head_root)
        object.__setattr__(self, "head_sequence", projection.head_sequence)
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                _ACCOUNT_DOMAIN,
                {
                    "schema": _ACCOUNT_SCHEMA,
                    "family_id": self.family_id.value,
                    "account_id": self.account_id,
                    "event_root": event_root,
                    "account_head_root": projection.account_head_root,
                    "head_sequence": projection.head_sequence,
                },
            ),
        )

    def current_head_commitment(self) -> CurrentHeadCommitment:
        return CurrentHeadCommitment(
            family_id=self.family_id,
            account_id=self.account_id,
            event_root=self.event_root,
            account_head_root=self.account_head_root,
            head_sequence=self.head_sequence,
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": _ACCOUNT_SCHEMA,
            "family_id": self.family_id.value,
            "account_id": self.account_id,
            "events": [item.to_canonical_dict() for item in self.events],
            "event_root": self.event_root,
            "account_head_root": self.account_head_root,
            "head_sequence": self.head_sequence,
            "account_root": self.account_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ArtifactLifecycleQuery:
    """Typed lifecycle query result with an explicit view kind."""

    family_id: ArtifactFamilyId
    account_id: str
    view_kind: LifecycleViewKind
    events: tuple[ArtifactLifecycleEventRecord, ...]
    subject_kinds: tuple[tuple[str, LifecycleEventKind], ...]
    residuals: tuple[ArtifactLifecycleResidual, ...]
    event_root: str
    account_head_root: str
    head_sequence: int
    claims_current: bool
    current_head: CurrentHeadCommitment | None = None
    valid: bool = field(init=False)
    query_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.family_id, ArtifactFamilyId):
            raise ArtifactLifecycleError("family_id must ArtifactFamilyId")
        if not isinstance(self.view_kind, LifecycleViewKind):
            raise ArtifactLifecycleError("view_kind must LifecycleViewKind")
        object.__setattr__(self, "account_id", _require_hash(self.account_id, "account_id"))
        if type(self.claims_current) is not bool:
            raise ArtifactLifecycleError("claims_current must bool")
        if self.view_kind is LifecycleViewKind.HISTORICAL and self.claims_current:
            raise ArtifactLifecycleError("historical views must not claim currentness")
        if self.view_kind is LifecycleViewKind.CURRENT and self.claims_current and self.residuals:
            raise ArtifactLifecycleError("blocking residuals forbid claiming currentness")
        object.__setattr__(self, "valid", not self.residuals)
        object.__setattr__(
            self,
            "query_root",
            leaf_hash(
                _QUERY_DOMAIN,
                {
                    "schema": "lawvm.artifact_lifecycle.query.internal.v0",
                    "family_id": self.family_id.value,
                    "account_id": self.account_id,
                    "view_kind": self.view_kind.value,
                    "claims_current": self.claims_current,
                    "event_root": self.event_root,
                    "account_head_root": self.account_head_root,
                    "head_sequence": self.head_sequence,
                    "current_head": (
                        None
                        if self.current_head is None
                        else self.current_head.commitment_id
                    ),
                    "residual_ids": [item.residual_id for item in self.residuals],
                    "subject_kinds": [
                        [subject_id, kind.value] for subject_id, kind in self.subject_kinds
                    ],
                },
            ),
        )

    def latest_kind_for(self, subject_id: str) -> LifecycleEventKind | None:
        for sid, kind in self.subject_kinds:
            if sid == subject_id:
                return kind
        return None

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.artifact_lifecycle.query.internal.v0",
            "family_id": self.family_id.value,
            "account_id": self.account_id,
            "view_kind": self.view_kind.value,
            "claims_current": self.claims_current,
            "event_root": self.event_root,
            "account_head_root": self.account_head_root,
            "head_sequence": self.head_sequence,
            "current_head": (
                None if self.current_head is None else self.current_head.to_canonical_dict()
            ),
            "subject_kinds": [
                {"subject_id": subject_id, "event_kind": kind.value}
                for subject_id, kind in self.subject_kinds
            ],
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "query_root": self.query_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def derive_event_root(events: Sequence[ArtifactLifecycleEventRecord]) -> str:
    if type(events) is not tuple:
        events = tuple(events)
    if not all(isinstance(event, ArtifactLifecycleEventRecord) for event in events):
        raise ArtifactLifecycleError("derive_event_root expects lifecycle events")
    return _permutation_root(_EVENT_DOMAIN, (event.event_id for event in events))


def _subject_leaf(subject_id: str, event_kind: LifecycleEventKind, replacement: str) -> str:
    return leaf_hash(
        _HEAD_DOMAIN,
        {
            "schema": _HEAD_SCHEMA,
            "subject_id": subject_id,
            "event_kind": event_kind.value,
            "replacement_subject_id": replacement,
        },
    )


def derive_account_head_root(
    subject_kinds: Sequence[tuple[str, LifecycleEventKind, str]]
    | Mapping[str, LifecycleEventKind | tuple[LifecycleEventKind, str]],
) -> str:
    """Permutation-invariant root over subject → latest event-kind map."""

    state: dict[str, tuple[LifecycleEventKind, str]] = {}
    if isinstance(subject_kinds, Mapping):
        for key, value in subject_kinds.items():
            subject_id = _require_hash(key, "subject_id")
            if isinstance(value, LifecycleEventKind):
                state[subject_id] = (value, "")
            elif (
                isinstance(value, tuple)
                and len(value) == 2
                and isinstance(value[0], LifecycleEventKind)
                and type(value[1]) is str
            ):
                replacement = value[1]
                if replacement:
                    _require_hash(replacement, "replacement_subject_id")
                state[subject_id] = (value[0], replacement)
            else:
                raise ArtifactLifecycleError(
                    "subject map must map ids to event_kind or (event_kind, replacement)"
                )
    else:
        if type(subject_kinds) is not tuple:
            subject_kinds = tuple(subject_kinds)
        for item in subject_kinds:
            if type(item) is not tuple or len(item) != 3:
                raise ArtifactLifecycleError(
                    "subject_kinds entries must be (subject_id, event_kind, replacement)"
                )
            subject_id, event_kind, replacement = item
            subject_id = _require_hash(subject_id, "subject_id")
            if not isinstance(event_kind, LifecycleEventKind):
                raise ArtifactLifecycleError("event_kind must LifecycleEventKind")
            if replacement:
                _require_hash(replacement, "replacement_subject_id")
            state[subject_id] = (event_kind, replacement)
    leaves = tuple(
        _subject_leaf(subject_id, kind, replacement)
        for subject_id, (kind, replacement) in sorted(state.items())
    )
    return set_root(_HEAD_DOMAIN, leaves) if leaves else _EMPTY_HEAD_ROOT


def project_artifact_lifecycle(
    *,
    family_id: ArtifactFamilyId,
    account_id: str,
    events: Sequence[ArtifactLifecycleEventRecord],
    view_kind: LifecycleViewKind = LifecycleViewKind.HISTORICAL,
    current_head: CurrentHeadCommitment | None = None,
    at_sequence: int | None = None,
    expected_dependency_heads: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
) -> ArtifactLifecycleQuery:
    """Purely derive a lifecycle view from immutable events.

    ``HISTORICAL`` never sets ``claims_current``.  ``CURRENT`` requires an
    exact store-issued :class:`CurrentHeadCommitment` and fails closed when the
    supplied tuple's derived head does not match that commitment.
    """

    if not isinstance(family_id, ArtifactFamilyId):
        raise ArtifactLifecycleError("family_id must ArtifactFamilyId")
    if not isinstance(view_kind, LifecycleViewKind):
        raise ArtifactLifecycleError("view_kind must LifecycleViewKind")
    account_id = _require_hash(account_id, "account_id")
    event_rows: tuple[ArtifactLifecycleEventRecord, ...] = tuple(events)
    if not all(isinstance(event, ArtifactLifecycleEventRecord) for event in event_rows):
        raise ArtifactLifecycleError("events must ArtifactLifecycleEventRecord tuple")

    residuals: list[ArtifactLifecycleResidual] = []
    if at_sequence is not None and (type(at_sequence) is not int or at_sequence < 0):
        residuals.append(
            _residual(
                ArtifactLifecycleResidualCode.INVALID_QUERY_BOUND,
                "at_sequence",
                "at_sequence must be a non-negative integer",
            )
        )
        selected: tuple[ArtifactLifecycleEventRecord, ...] = ()
    elif at_sequence is None:
        selected = event_rows
    else:
        selected = tuple(event for event in event_rows if event.sequence <= at_sequence)

    ordered_list = list(selected)
    ordered_list.sort(key=lambda item: (item.sequence, item.event_id))
    ordered: tuple[ArtifactLifecycleEventRecord, ...] = tuple(ordered_list)
    sequence_values = tuple(event.sequence for event in ordered)
    if len(sequence_values) != len(set(sequence_values)):
        residuals.append(
            _residual(
                ArtifactLifecycleResidualCode.DUPLICATE_SEQUENCE,
                "events",
                "multiple lifecycle events claim the same dense sequence",
            )
        )
    expected_sequences = tuple(range(len(sequence_values)))
    if sequence_values != expected_sequences:
        residuals.append(
            _residual(
                ArtifactLifecycleResidualCode.NON_DENSE_SEQUENCE,
                "events",
                f"expected dense sequence {expected_sequences!r}, got {sequence_values!r}",
            )
        )

    conflicting_sequences = {
        value for value in sequence_values if sequence_values.count(value) > 1
    }
    for sequence in sorted(conflicting_sequences):
        group = tuple(event for event in ordered if event.sequence == sequence)
        residuals.append(
            _residual(
                ArtifactLifecycleResidualCode.CONFLICTING_SEQUENCE,
                str(sequence),
                "same sequence has incompatible event identities; no row is selected",
                *(event.event_id for event in group),
            )
        )

    event_ids = tuple(event.event_id for event in ordered)
    for event_id in sorted({value for value in event_ids if event_ids.count(value) > 1}):
        residuals.append(
            _residual(
                ArtifactLifecycleResidualCode.DUPLICATE_EVENT,
                event_id,
                "event identity occurs more than once",
                event_id,
            )
        )

    states: dict[str, tuple[LifecycleEventKind, str]] = {}
    predecessor_root = _EMPTY_HEAD_ROOT
    applied_sequences: set[int] = set()
    for event in ordered:
        if event.family_id is not family_id:
            residuals.append(
                _residual(
                    ArtifactLifecycleResidualCode.UNKNOWN_FAMILY,
                    event.event_id,
                    "event family_id does not match query family",
                    event.family_id.value,
                    family_id.value,
                )
            )
            continue
        if event.account_id != account_id:
            residuals.append(
                _residual(
                    ArtifactLifecycleResidualCode.UNKNOWN_SUBJECT,
                    event.event_id,
                    "event account_id does not match query account",
                    event.account_id,
                    account_id,
                )
            )
            continue
        expected_event_id = leaf_hash(_EVENT_DOMAIN, event._body())
        if expected_event_id != event.event_id:
            residuals.append(
                _residual(
                    ArtifactLifecycleResidualCode.EVENT_ID_MISMATCH,
                    event.event_id,
                    "event_id does not rederive from the immutable event body",
                    event.event_id,
                )
            )
        if event.sequence in conflicting_sequences or event.sequence in applied_sequences:
            continue
        if event.predecessor_event_root != predecessor_root:
            residuals.append(
                _residual(
                    ArtifactLifecycleResidualCode.PREDECESSOR_ROOT_MISMATCH,
                    event.event_id,
                    "event predecessor root is not the canonical prior account head",
                    event.predecessor_event_root,
                    predecessor_root,
                )
            )
        if event.event_kind is LifecycleEventKind.SUPERSESSION:
            replacement_state = states.get(event.replacement_subject_id)
            live_replacement = {
                LifecycleEventKind.PUBLICATION,
                LifecycleEventKind.RESTORATION,
            }
            if replacement_state is None or replacement_state[0] not in live_replacement:
                residuals.append(
                    _residual(
                        ArtifactLifecycleResidualCode.INVALID_SUPERSESSION,
                        event.subject_id,
                        "supersession replacement must already be published/restored",
                        event.replacement_subject_id,
                    )
                )
                continue
        candidate = dict(states)
        candidate[event.subject_id] = (event.event_kind, event.replacement_subject_id)
        expected_head = derive_account_head_root(
            {
                subject_id: (kind, replacement)
                for subject_id, (kind, replacement) in candidate.items()
            }
        )
        if event.account_head_root != expected_head:
            residuals.append(
                _residual(
                    ArtifactLifecycleResidualCode.ACCOUNT_HEAD_MISMATCH,
                    event.event_id,
                    "event account_head_root does not rederive from the resulting subject map",
                    event.account_head_root,
                    expected_head,
                )
            )
        states = candidate
        predecessor_root = expected_head
        applied_sequences.add(event.sequence)

    if expected_dependency_heads is not None:
        expected_pairs = _normalize_root_pairs(
            "expected_dependency_heads", expected_dependency_heads
        )
        expected_map = dict(expected_pairs)
        for event in ordered:
            if event.sequence in conflicting_sequences:
                continue
            for role, root in event.dependency_heads:
                live = expected_map.get(role)
                if live is not None and live != root:
                    residuals.append(
                        _residual(
                            ArtifactLifecycleResidualCode.DEPENDENCY_STALE,
                            event.event_id,
                            f"dependency role {role!r} head is stale relative to live context",
                            root,
                            live,
                        )
                    )

    subject_kinds = tuple(
        (subject_id, kind) for subject_id, (kind, _replacement) in sorted(states.items())
    )
    account_head_root = derive_account_head_root(
        {
            subject_id: (kind, replacement)
            for subject_id, (kind, replacement) in states.items()
        }
    )
    head_sequence = max(sequence_values, default=-1)
    event_root = derive_event_root(ordered)

    claims_current = False
    if view_kind is LifecycleViewKind.CURRENT:
        if current_head is None:
            residuals.append(
                _residual(
                    ArtifactLifecycleResidualCode.MISSING_CURRENT_HEAD,
                    account_id,
                    "current lifecycle queries require a store-issued current-head commitment",
                )
            )
        elif type(current_head) is not CurrentHeadCommitment:
            raise ArtifactLifecycleError("current_head must CurrentHeadCommitment")
        else:
            if (
                current_head.family_id is not family_id
                or current_head.account_id != account_id
            ):
                residuals.append(
                    _residual(
                        ArtifactLifecycleResidualCode.CURRENT_HEAD_MISMATCH,
                        account_id,
                        "current-head commitment does not bind this family account",
                        current_head.commitment_id,
                    )
                )
            elif (
                current_head.event_root != event_root
                or current_head.account_head_root != account_head_root
                or current_head.head_sequence != head_sequence
            ):
                # Strongest falsifier: a historically valid truncated tuple
                # projects cleanly but does not match the store head.
                residuals.append(
                    _residual(
                        ArtifactLifecycleResidualCode.HISTORICAL_TUPLE_CLAIMED_AS_CURRENT,
                        account_id,
                        "supplied event tuple does not equal the committed current head",
                        event_root,
                        current_head.event_root,
                        account_head_root,
                        current_head.account_head_root,
                    )
                )
            elif at_sequence is not None:
                residuals.append(
                    _residual(
                        ArtifactLifecycleResidualCode.INVALID_QUERY_BOUND,
                        "at_sequence",
                        "current queries cannot use a historical sequence bound",
                    )
                )
            elif not residuals:
                claims_current = True
    elif current_head is not None:
        # Historical reconstruction may still *compare* against a head, but
        # never claims currentness from that comparison alone.
        if (
            current_head.event_root != event_root
            or current_head.account_head_root != account_head_root
            or current_head.head_sequence != head_sequence
        ):
            residuals.append(
                _residual(
                    ArtifactLifecycleResidualCode.CURRENT_HEAD_MISMATCH,
                    account_id,
                    "historical projection differs from supplied current-head commitment",
                    event_root,
                    current_head.event_root,
                )
            )

    residual_tuple = tuple(
        sorted(
            {item.residual_id: item for item in residuals}.values(),
            key=lambda item: item.residual_id,
        )
    )
    if residual_tuple:
        claims_current = False

    return ArtifactLifecycleQuery(
        family_id=family_id,
        account_id=account_id,
        view_kind=view_kind,
        events=ordered,
        subject_kinds=subject_kinds,
        residuals=residual_tuple,
        event_root=event_root,
        account_head_root=account_head_root,
        head_sequence=head_sequence,
        claims_current=claims_current,
        current_head=current_head,
    )


def query_artifact_lifecycle(
    account: ArtifactLifecycleAccount | Sequence[ArtifactLifecycleEventRecord],
    *,
    family_id: ArtifactFamilyId | None = None,
    account_id: str | None = None,
    view_kind: LifecycleViewKind,
    current_head: CurrentHeadCommitment | None = None,
    at_sequence: int | None = None,
    expected_dependency_heads: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
) -> ArtifactLifecycleQuery:
    """Query historical or current lifecycle state for one family account."""

    if isinstance(account, ArtifactLifecycleAccount):
        if family_id is not None and family_id is not account.family_id:
            raise ArtifactLifecycleError("family_id does not match account")
        if account_id is not None and account_id != account.account_id:
            raise ArtifactLifecycleError("account_id does not match account")
        return project_artifact_lifecycle(
            family_id=account.family_id,
            account_id=account.account_id,
            events=account.events,
            view_kind=view_kind,
            current_head=current_head,
            at_sequence=at_sequence,
            expected_dependency_heads=expected_dependency_heads,
        )
    if family_id is None or account_id is None:
        raise ArtifactLifecycleError(
            "family_id and account_id are required when querying a bare event tuple"
        )
    return project_artifact_lifecycle(
        family_id=family_id,
        account_id=account_id,
        events=account,
        view_kind=view_kind,
        current_head=current_head,
        at_sequence=at_sequence,
        expected_dependency_heads=expected_dependency_heads,
    )


# Re-export empty head for store construction.
EMPTY_ACCOUNT_HEAD_ROOT: Final[str] = _EMPTY_HEAD_ROOT
