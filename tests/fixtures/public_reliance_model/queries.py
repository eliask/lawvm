"""Frozen synthetic test-model module; not an active production owner.

Query surfaces for current / stale / historical / withdrawn reliance.

This module owns reliance-certificate lifecycle queries only.  It is not the
artifact-family lifecycle ledger and does not mint portable
mutation authority.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from .certificate import PublicRelianceCertificate
from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, seq_root

SCHEMA_LIFECYCLE_EVENT: Final[str] = (
    "lawvm.public_reliance.lifecycle_event.internal.v0"
)
SCHEMA_QUERY_RESULT: Final[str] = (
    "lawvm.public_reliance.query_result.internal.v0"
)

_DOMAIN_EVENT: Final[str] = "public_reliance_lifecycle_event"
_DOMAIN_LEDGER: Final[str] = "public_reliance_lifecycle_ledger"
_DOMAIN_QUERY: Final[str] = "public_reliance_query_result"


class PublicRelianceQueryError(ValueError):
    """Malformed reliance lifecycle event or query."""


class RelianceLifecycleKind(StrEnum):
    """Append-only events over reliance certificates."""

    PUBLISHED = "published"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"
    MARKED_STALE = "marked_stale"


class RelianceQueryClass(StrEnum):
    """Closed query classes required by the reliance lifecycle contract."""

    CURRENT = "current"
    STALE = "stale"
    HISTORICAL = "historical"
    WITHDRAWN = "withdrawn"


def _text[T](value: T, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != nfc(value):
        raise PublicRelianceQueryError(f"{field_name} must be canonical NFC text")
    if value != value.strip():
        raise PublicRelianceQueryError(
            f"{field_name} must not carry surrounding whitespace"
        )
    return value


def _hash[T](value: T, field_name: str) -> str:
    text = _text(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise PublicRelianceQueryError(f"{field_name} must be a sha256 content hash")
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise PublicRelianceQueryError(f"{field_name} has non-hex digest text") from exc
    return text


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RelianceLifecycleEvent:
    """One append-only lifecycle fact about a reliance certificate."""

    sequence: int
    kind: RelianceLifecycleKind
    certificate_root: str
    subject_id: str
    reason: str
    predecessor_event_id: str | None = None
    event_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.sequence) is not int or isinstance(self.sequence, bool):
            raise PublicRelianceQueryError("sequence must be exactly int")
        if self.sequence < 1:
            raise PublicRelianceQueryError("sequence must be >= 1")
        if not isinstance(self.kind, RelianceLifecycleKind):
            raise PublicRelianceQueryError("kind must be RelianceLifecycleKind")
        object.__setattr__(
            self, "certificate_root", _hash(self.certificate_root, "certificate_root")
        )
        object.__setattr__(self, "subject_id", _text(self.subject_id, "subject_id"))
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        if self.predecessor_event_id is not None:
            object.__setattr__(
                self,
                "predecessor_event_id",
                _hash(self.predecessor_event_id, "predecessor_event_id"),
            )
        object.__setattr__(self, "event_id", leaf_hash(_DOMAIN_EVENT, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_LIFECYCLE_EVENT,
            "sequence": self.sequence,
            "kind": self.kind.value,
            "certificate_root": self.certificate_root,
            "subject_id": self.subject_id,
            "reason": self.reason,
            "predecessor_event_id": self.predecessor_event_id,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "event_id": self.event_id}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RelianceQueryResult:
    """Projection of one query class over a reliance lifecycle ledger."""

    query_class: RelianceQueryClass
    subject_id: str
    certificate_roots: tuple[str, ...]
    ledger_head: str
    result_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.query_class, RelianceQueryClass):
            raise PublicRelianceQueryError("query_class must be RelianceQueryClass")
        object.__setattr__(self, "subject_id", _text(self.subject_id, "subject_id"))
        if type(self.certificate_roots) is not tuple:
            raise PublicRelianceQueryError("certificate_roots must be exactly tuple")
        cleaned = tuple(
            _hash(root, f"certificate_roots[{index}]")
            for index, root in enumerate(self.certificate_roots)
        )
        object.__setattr__(self, "certificate_roots", cleaned)
        object.__setattr__(self, "ledger_head", _hash(self.ledger_head, "ledger_head"))
        object.__setattr__(self, "result_id", leaf_hash(_DOMAIN_QUERY, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_QUERY_RESULT,
            "query_class": self.query_class.value,
            "subject_id": self.subject_id,
            "certificate_roots": list(self.certificate_roots),
            "ledger_head": self.ledger_head,
            "authorizes_mutation": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "result_id": self.result_id}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicRelianceLedger:
    """In-memory append-only ledger for reliance-certificate lifecycle queries."""

    events: tuple[RelianceLifecycleEvent, ...] = ()
    ledger_head: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.events) is not tuple:
            raise PublicRelianceQueryError("events must be exactly tuple")
        predecessor: str | None = None
        for index, event in enumerate(self.events):
            if not isinstance(event, RelianceLifecycleEvent):
                raise PublicRelianceQueryError(
                    f"events[{index}] must be RelianceLifecycleEvent"
                )
            expected_sequence = index + 1
            if event.sequence != expected_sequence:
                raise PublicRelianceQueryError(
                    f"events[{index}] sequence must be {expected_sequence}"
                )
            if event.predecessor_event_id != predecessor:
                raise PublicRelianceQueryError(
                    f"events[{index}] predecessor_event_id mismatch"
                )
            predecessor = event.event_id
        if not self.events:
            head = leaf_hash(_DOMAIN_LEDGER, {"schema": SCHEMA_LIFECYCLE_EVENT, "events": []})
        else:
            head = seq_root(_DOMAIN_LEDGER, [e.event_id for e in self.events])
        object.__setattr__(self, "ledger_head", head)

    def append(self, event: RelianceLifecycleEvent) -> PublicRelianceLedger:
        return PublicRelianceLedger(events=(*self.events, event))


def publish_certificate(
    ledger: PublicRelianceLedger,
    certificate: PublicRelianceCertificate,
    *,
    reason: str = "published",
) -> PublicRelianceLedger:
    """Append a PUBLISHED event for a minted reliance certificate."""

    if not isinstance(certificate, PublicRelianceCertificate):
        raise PublicRelianceQueryError("certificate must be PublicRelianceCertificate")
    predecessor = ledger.events[-1].event_id if ledger.events else None
    event = RelianceLifecycleEvent(
        sequence=len(ledger.events) + 1,
        kind=RelianceLifecycleKind.PUBLISHED,
        certificate_root=certificate.reliance_certificate_root,
        subject_id=certificate.subject_id,
        reason=reason,
        predecessor_event_id=predecessor,
    )
    return ledger.append(event)


def mark_stale(
    ledger: PublicRelianceLedger,
    *,
    certificate_root: str,
    subject_id: str,
    reason: str,
) -> PublicRelianceLedger:
    predecessor = ledger.events[-1].event_id if ledger.events else None
    event = RelianceLifecycleEvent(
        sequence=len(ledger.events) + 1,
        kind=RelianceLifecycleKind.MARKED_STALE,
        certificate_root=certificate_root,
        subject_id=subject_id,
        reason=reason,
        predecessor_event_id=predecessor,
    )
    return ledger.append(event)


def withdraw(
    ledger: PublicRelianceLedger,
    *,
    certificate_root: str,
    subject_id: str,
    reason: str,
) -> PublicRelianceLedger:
    predecessor = ledger.events[-1].event_id if ledger.events else None
    event = RelianceLifecycleEvent(
        sequence=len(ledger.events) + 1,
        kind=RelianceLifecycleKind.WITHDRAWN,
        certificate_root=certificate_root,
        subject_id=subject_id,
        reason=reason,
        predecessor_event_id=predecessor,
    )
    return ledger.append(event)


def supersede(
    ledger: PublicRelianceLedger,
    *,
    old_certificate_root: str,
    new_certificate: PublicRelianceCertificate,
    reason: str,
) -> PublicRelianceLedger:
    """Mark the old root historical and publish the replacement as current."""

    predecessor = ledger.events[-1].event_id if ledger.events else None
    superseded = RelianceLifecycleEvent(
        sequence=len(ledger.events) + 1,
        kind=RelianceLifecycleKind.SUPERSEDED,
        certificate_root=old_certificate_root,
        subject_id=new_certificate.subject_id,
        reason=reason,
        predecessor_event_id=predecessor,
    )
    mid = ledger.append(superseded)
    return publish_certificate(mid, new_certificate, reason=f"supersedes:{reason}")


def _subject_events(
    ledger: PublicRelianceLedger, subject_id: str
) -> tuple[RelianceLifecycleEvent, ...]:
    subject = _text(subject_id, "subject_id")
    return tuple(event for event in ledger.events if event.subject_id == subject)


def _latest_disposition(
    events: Sequence[RelianceLifecycleEvent], certificate_root: str
) -> RelianceLifecycleKind | None:
    latest: RelianceLifecycleKind | None = None
    for event in events:
        if event.certificate_root == certificate_root:
            latest = event.kind
    return latest


def _published_roots_in_order(
    events: Sequence[RelianceLifecycleEvent],
) -> tuple[str, ...]:
    ordered: list[str] = []
    seen: set[str] = set()
    for event in events:
        if event.kind is not RelianceLifecycleKind.PUBLISHED:
            continue
        if event.certificate_root in seen:
            continue
        seen.add(event.certificate_root)
        ordered.append(event.certificate_root)
    return tuple(ordered)


def selected_current_candidate(
    ordered_unique: Sequence[str],
    events: Sequence[RelianceLifecycleEvent],
) -> str | None:
    """Latest published root whose latest disposition remains PUBLISHED."""

    for root in reversed(tuple(ordered_unique)):
        if _latest_disposition(events, root) is RelianceLifecycleKind.PUBLISHED:
            return root
    return None


def query_reliance(
    ledger: PublicRelianceLedger,
    *,
    subject_id: str,
    query_class: RelianceQueryClass,
) -> RelianceQueryResult:
    """Project current / stale / historical / withdrawn roots for one subject."""

    if not isinstance(query_class, RelianceQueryClass):
        raise PublicRelianceQueryError("query_class must be RelianceQueryClass")
    events = _subject_events(ledger, subject_id)
    ordered_unique = _published_roots_in_order(events)
    current = selected_current_candidate(ordered_unique, events)

    selected: list[str] = []
    if query_class is RelianceQueryClass.CURRENT:
        if current is not None:
            selected = [current]
    elif query_class is RelianceQueryClass.STALE:
        selected = [
            root
            for root in ordered_unique
            if _latest_disposition(events, root) is RelianceLifecycleKind.MARKED_STALE
        ]
    elif query_class is RelianceQueryClass.WITHDRAWN:
        selected = [
            root
            for root in ordered_unique
            if _latest_disposition(events, root) is RelianceLifecycleKind.WITHDRAWN
        ]
    elif query_class is RelianceQueryClass.HISTORICAL:
        # Historical = once published and not the live current head. Includes
        # superseded, stale, withdrawn, and earlier publications.
        selected = [root for root in ordered_unique if root != current]
    else:
        raise PublicRelianceQueryError(f"unsupported query_class {query_class!r}")

    return RelianceQueryResult(
        query_class=query_class,
        subject_id=subject_id,
        certificate_roots=tuple(selected),
        ledger_head=ledger.ledger_head,
    )


def query_current(ledger: PublicRelianceLedger, *, subject_id: str) -> RelianceQueryResult:
    return query_reliance(
        ledger, subject_id=subject_id, query_class=RelianceQueryClass.CURRENT
    )


def query_stale(ledger: PublicRelianceLedger, *, subject_id: str) -> RelianceQueryResult:
    return query_reliance(
        ledger, subject_id=subject_id, query_class=RelianceQueryClass.STALE
    )


def query_historical(
    ledger: PublicRelianceLedger, *, subject_id: str
) -> RelianceQueryResult:
    return query_reliance(
        ledger, subject_id=subject_id, query_class=RelianceQueryClass.HISTORICAL
    )


def query_withdrawn(
    ledger: PublicRelianceLedger, *, subject_id: str
) -> RelianceQueryResult:
    return query_reliance(
        ledger, subject_id=subject_id, query_class=RelianceQueryClass.WITHDRAWN
    )
