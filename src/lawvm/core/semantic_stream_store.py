"""Durable, storage-neutral append/CAS primitives for evidence streams.

The store owns only immutable bytes, content hashes, stream linkage, and
compare-and-swap publication.  It deliberately does *not* interpret a record
as current, valid, selected, official, authoritative, or final.  NZ and FI
owners provide their own codecs and keep all domain meaning outside this
module.

SQLite is used as the first reviewed backend because one transaction can make
the object/link/head update durable with ``synchronous=FULL``.  The API is
per-stream linearizable; it never claims cross-stream atomicity.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
import hashlib
from pathlib import Path
import sqlite3
import threading
from typing import ClassVar, Protocol, TypeVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.promotion_chain_carriers.hashing import (
        canonical_json_hash,
    is_content_hash,
)
from lawvm.core.utc_clock import Clock, utc_now_iso
from lawvm.substrate.canonical_json import nfc

SEMANTIC_STREAM_STORE_SCHEMA = "lawvm.semantic_stream_store.v1"
SEMANTIC_STREAM_OBJECT_SCHEMA = "lawvm.semantic_stream_object.v1"
SEMANTIC_STREAM_EVENT_SCHEMA = "lawvm.semantic_stream_event.v1"
SEMANTIC_STREAM_RECEIPT_SCHEMA = "lawvm.semantic_stream_commit_receipt.v1"

CodecValueT = TypeVar("CodecValueT")

class SemanticStoreErrorCode(StrEnum):
    """Registered storage-boundary failure families."""

    OBJECT_NOT_FOUND = "STORE.OBJECT_NOT_FOUND"
    OBJECT_CONFLICT = "STORE.OBJECT_CONFLICT"
    STREAM_NOT_FOUND = "STORE.STREAM_NOT_FOUND"
    HEAD_CONFLICT = "STORE.HEAD_CONFLICT"
    IDEMPOTENCY_CONFLICT = "STORE.IDEMPOTENCY_CONFLICT"
    CORRUPT_OBJECT = "STORE.CORRUPT_OBJECT"
    CORRUPT_STREAM = "STORE.CORRUPT_STREAM"
    SCHEMA_UNSUPPORTED = "STORE.SCHEMA_UNSUPPORTED"
    INVALID_REQUEST = "STORE.INVALID_REQUEST"
    DURABILITY_FAILURE = "STORE.DURABILITY_FAILURE"


class SemanticStoreError(RuntimeError):
    """Typed, fail-closed storage error."""

    def __init__(self, code: SemanticStoreErrorCode, detail: str) -> None:
        if not isinstance(code, SemanticStoreErrorCode):
            raise TypeError("storage error code must be registered")
        if type(detail) is not str or not detail.strip():
            raise ValueError("storage error detail must be non-empty text")
        self.code = code
        self.detail = detail.strip()[:400]
        super().__init__(f"{code.value}: {self.detail}")


class SemanticStoreHeadConflict(SemanticStoreError):
    """A distinct contender used a stale head/generation pair."""

    def __init__(
        self,
        *,
        stream_id: str,
        expected_head_hash: str | None,
        expected_generation: int,
        actual_head_hash: str | None,
        actual_generation: int,
    ) -> None:
        self.stream_id = stream_id
        self.expected_head_hash = expected_head_hash
        self.expected_generation = expected_generation
        self.actual_head_hash = actual_head_hash
        self.actual_generation = actual_generation
        super().__init__(
            SemanticStoreErrorCode.HEAD_CONFLICT,
            (
                f"stream={stream_id!r} expected=(head={expected_head_hash!r}, "
                f"generation={expected_generation}) actual=(head={actual_head_hash!r}, "
                f"generation={actual_generation})"
            ),
        )


class SemanticStoreIdempotencyConflict(SemanticStoreError):
    """One request key was reused for a different append request."""

    def __init__(self, request_id: str) -> None:
        self.request_id = request_id
        super().__init__(
            SemanticStoreErrorCode.IDEMPOTENCY_CONFLICT,
            f"idempotency key {request_id!r} is bound to a different request",
        )


class SemanticStoreLostResponse(SemanticStoreError):
    """The CAS committed, but the caller lost its response."""

    def __init__(self, receipt: "SemanticStreamCommitReceipt") -> None:  # pep649-forward-ref: runtime-name / icontract
        self.receipt = receipt
        super().__init__(
            SemanticStoreErrorCode.DURABILITY_FAILURE,
            "append committed before the response was lost; retry the same request",
        )


class SemanticStoreFaultPhase(StrEnum):
    """Fault-injection boundaries used by conformance tests."""

    BEFORE_CAS = "before_cas"
    AFTER_CAS = "after_cas"


@dataclass(frozen=True, slots=True, match_args=False)
class SemanticStoreFault(RuntimeError):
    """Test-only injected failure with an explicit transaction boundary."""

    phase: SemanticStoreFaultPhase


def _text(value: JsonValue, field_name: str, *, max_length: int = 400) -> str:
    if type(value) is not str or value != value.strip() or value != nfc(value):
        raise ValueError(f"{field_name} must be canonical NFC text")
    if not value:
        raise ValueError(f"{field_name} is required")
    if len(value) > max_length:
        raise ValueError(f"{field_name} exceeds {max_length} characters")
    return value


def _hash(value: JsonValue, field_name: str) -> str:
    text = _text(value, field_name)
    if not is_content_hash(text):
        raise ValueError(f"{field_name} must be a sha256 content hash")
    return text


def _payload_hash(payload: bytes) -> str:
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _generation(value: JsonValue, field_name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SemanticRecordReference:
    """A schema-bound immutable object reference."""

    schema_id: str
    object_id: str
    payload_length: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "schema_id", _text(self.schema_id, "schema_id"))
        object.__setattr__(self, "object_id", _hash(self.object_id, "object_id"))
        object.__setattr__(
            self,
            "payload_length",
            _generation(self.payload_length, "payload_length"),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SEMANTIC_STREAM_OBJECT_SCHEMA,
            "schema_id": self.schema_id,
            "object_id": self.object_id,
            "payload_length": self.payload_length,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SemanticStreamHead:
    """A stream's exact hash/generation head; empty is explicit."""

    stream_id: str
    head_hash: str | None
    generation: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "stream_id", _text(self.stream_id, "stream_id"))
        if self.head_hash is not None:
            object.__setattr__(self, "head_hash", _hash(self.head_hash, "head_hash"))
        object.__setattr__(self, "generation", _generation(self.generation, "generation"))
        if self.head_hash is None and self.generation != 0:
            raise ValueError("an empty stream head must have generation zero")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SEMANTIC_STREAM_STORE_SCHEMA,
            "stream_id": self.stream_id,
            "head_hash": self.head_hash,
            "generation": self.generation,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SemanticStreamAppendRequest:
    """Caller-owned expected-head/CAS request, with explicit retry identity."""

    stream_id: str
    expected_head_hash: str | None
    expected_generation: int
    record: SemanticRecordReference
    idempotency_key: str
    actor: str
    request_hash: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "stream_id", _text(self.stream_id, "stream_id"))
        if self.expected_head_hash is not None:
            object.__setattr__(
                self,
                "expected_head_hash",
                _hash(self.expected_head_hash, "expected_head_hash"),
            )
        object.__setattr__(
            self,
            "expected_generation",
            _generation(self.expected_generation, "expected_generation"),
        )
        if self.expected_head_hash is None and self.expected_generation != 0:
            raise ValueError("empty expected head must have generation zero")
        if type(self.record) is not SemanticRecordReference:
            raise TypeError("record must be SemanticRecordReference")
        object.__setattr__(
            self, "idempotency_key", _text(self.idempotency_key, "idempotency_key")
        )
        object.__setattr__(self, "actor", _text(self.actor, "actor"))
        computed = canonical_json_hash(self.to_canonical_dict(include_request_hash=False))
        if self.request_hash:
            object.__setattr__(self, "request_hash", _hash(self.request_hash, "request_hash"))
            if self.request_hash != computed:
                raise ValueError("request_hash does not recompute")
        else:
            object.__setattr__(self, "request_hash", computed)

    def to_canonical_dict(self, *, include_request_hash: bool = True) -> dict[str, JsonValue]:
        value: dict[str, JsonValue] = {
            "schema": SEMANTIC_STREAM_EVENT_SCHEMA,
            "stream_id": self.stream_id,
            "expected_head_hash": self.expected_head_hash,
            "expected_generation": self.expected_generation,
            "record": self.record.to_canonical_dict(),
            "idempotency_key": self.idempotency_key,
            "actor": self.actor,
        }
        if include_request_hash:
            value["request_hash"] = self.request_hash
        return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SemanticStreamEvent:
    """One committed stream link, independently re-checkable on reopen."""

    stream_id: str
    generation: int
    previous_head_hash: str | None
    record: SemanticRecordReference
    idempotency_key: str
    request_hash: str
    actor: str
    committed_at: str
    event_hash: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "stream_id", _text(self.stream_id, "stream_id"))
        object.__setattr__(self, "generation", _generation(self.generation, "generation"))
        if self.generation == 0:
            raise ValueError("stream event generation starts at one")
        if self.previous_head_hash is not None:
            object.__setattr__(
                self,
                "previous_head_hash",
                _hash(self.previous_head_hash, "previous_head_hash"),
            )
        if type(self.record) is not SemanticRecordReference:
            raise TypeError("event record must be SemanticRecordReference")
        object.__setattr__(
            self, "idempotency_key", _text(self.idempotency_key, "idempotency_key")
        )
        object.__setattr__(self, "request_hash", _hash(self.request_hash, "request_hash"))
        object.__setattr__(self, "actor", _text(self.actor, "actor"))
        object.__setattr__(self, "committed_at", _text(self.committed_at, "committed_at"))
        computed = self.recompute_hash()
        if self.event_hash:
            object.__setattr__(self, "event_hash", _hash(self.event_hash, "event_hash"))
            if self.event_hash != computed:
                raise ValueError("event_hash does not recompute")
        else:
            object.__setattr__(self, "event_hash", computed)

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SEMANTIC_STREAM_EVENT_SCHEMA,
            "stream_id": self.stream_id,
            "generation": self.generation,
            "previous_head_hash": self.previous_head_hash,
            "record": self.record.to_canonical_dict(),
            "idempotency_key": self.idempotency_key,
            "request_hash": self.request_hash,
            "actor": self.actor,
            "committed_at": self.committed_at,
        }

    def recompute_hash(self) -> str:
        return canonical_json_hash(self._body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "event_hash": self.event_hash}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SemanticStreamCommitReceipt:
    """Durable append receipt; ``replayed`` only describes retry handling."""

    stream_id: str
    generation: int
    head_hash: str
    event_hash: str
    record: SemanticRecordReference
    idempotency_key: str
    committed_at: str
    replayed: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "stream_id", _text(self.stream_id, "stream_id"))
        object.__setattr__(self, "generation", _generation(self.generation, "generation"))
        if self.generation == 0:
            raise ValueError("receipt generation starts at one")
        object.__setattr__(self, "head_hash", _hash(self.head_hash, "head_hash"))
        object.__setattr__(self, "event_hash", _hash(self.event_hash, "event_hash"))
        if type(self.record) is not SemanticRecordReference:
            raise TypeError("receipt record must be SemanticRecordReference")
        object.__setattr__(
            self, "idempotency_key", _text(self.idempotency_key, "idempotency_key")
        )
        object.__setattr__(self, "committed_at", _text(self.committed_at, "committed_at"))
        if type(self.replayed) is not bool:
            raise TypeError("receipt replayed must be bool")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": SEMANTIC_STREAM_RECEIPT_SCHEMA,
            "stream_id": self.stream_id,
            "generation": self.generation,
            "head_hash": self.head_hash,
            "event_hash": self.event_hash,
            "record": self.record.to_canonical_dict(),
            "idempotency_key": self.idempotency_key,
            "committed_at": self.committed_at,
            "replayed": self.replayed,
        }


class SemanticObjectCodec(Protocol[CodecValueT]):
    """Domain-owned codec protocol; the store sees only bytes."""

    schema_id: ClassVar[str]

    def encode(self, value: CodecValueT) -> bytes: ...

    def decode(self, payload: bytes) -> CodecValueT: ...


def _sqlite_text(value: JsonValue, field_name: str) -> str:
    if type(value) is not str:
        raise SemanticStoreError(
            SemanticStoreErrorCode.CORRUPT_STREAM,
            f"stored {field_name} is not text",
        )
    return value


def _sqlite_bytes(value: JsonValue, field_name: str) -> bytes:
    if isinstance(value, memoryview):
        value = value.tobytes()
    if type(value) is not bytes:
        raise SemanticStoreError(
            SemanticStoreErrorCode.CORRUPT_OBJECT,
            f"stored {field_name} is not bytes",
        )
    return value


class SemanticStreamStore:
    """SQLite-backed immutable object and append-only stream store."""

    def __init__(
        self,
        path: Path,
        *,
        fault_injector: Callable[[SemanticStoreFaultPhase], None] | None = None,
        clock: Clock,
    ) -> None:
        if not isinstance(path, Path):
            raise TypeError("store path must be pathlib.Path")
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._fault_injector = fault_injector
        self._clock = clock
        # One connection for the store lifetime. ``Path(":memory:")`` is empty
        # on every new connection, so a per-operation connect drops the schema.
        self._lock = threading.RLock()
        self._connection: sqlite3.Connection | None = None
        self._initialize()

    def _open_new(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            str(self.path),
            timeout=30.0,
            isolation_level=None,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        connection.execute("PRAGMA synchronous=FULL")
        if str(self.path) != ":memory:":
            connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS semantic_objects (
                object_id TEXT PRIMARY KEY,
                schema_id TEXT NOT NULL,
                payload BLOB NOT NULL,
                payload_length INTEGER NOT NULL,
                payload_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS semantic_streams (
                stream_id TEXT PRIMARY KEY,
                head_hash TEXT,
                generation INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS semantic_events (
                event_hash TEXT PRIMARY KEY,
                stream_id TEXT NOT NULL,
                generation INTEGER NOT NULL,
                previous_head_hash TEXT,
                schema_id TEXT NOT NULL,
                object_id TEXT NOT NULL,
                payload_length INTEGER NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                request_hash TEXT NOT NULL,
                actor TEXT NOT NULL,
                committed_at TEXT NOT NULL,
                FOREIGN KEY(object_id) REFERENCES semantic_objects(object_id),
                UNIQUE(stream_id, generation)
            );
            CREATE TABLE IF NOT EXISTS semantic_requests (
                idempotency_key TEXT PRIMARY KEY,
                request_hash TEXT NOT NULL,
                stream_id TEXT NOT NULL,
                event_hash TEXT NOT NULL,
                generation INTEGER NOT NULL,
                committed_at TEXT NOT NULL,
                FOREIGN KEY(event_hash) REFERENCES semantic_events(event_hash)
            );
            """
        )
        connection.commit()
        return connection

    def _connect(self) -> sqlite3.Connection:
        """Return this store's connection. Caller must ``_release_connection``."""

        self._lock.acquire()
        try:
            if self._connection is None:
                self._connection = self._open_new()
            return self._connection
        finally:
            if self._connection is None:
                self._lock.release()

    def _release_connection(self) -> None:
        self._lock.release()

    def _initialize(self) -> None:
        self._connect()
        self._release_connection()

    @staticmethod
    def _validate_stream_id(stream_id: JsonValue) -> str:
        value = _text(stream_id, "stream_id")
        if ":" not in value:
            raise ValueError("stream_id must include an explicit namespace")
        return value

    @staticmethod
    def _validate_object_id(object_id: JsonValue) -> str:
        return _hash(object_id, "object_id")

    def put_object(
        self,
        *,
        schema_id: str,
        object_id: str,
        payload: bytes,
    ) -> SemanticRecordReference:
        """Publish one immutable object, idempotently by its content hash."""

        schema = _text(schema_id, "schema_id")
        identity = self._validate_object_id(object_id)
        if type(payload) is not bytes or not payload:
            raise ValueError("payload must be non-empty bytes")
        expected = _payload_hash(payload)
        if identity != expected:
            raise SemanticStoreError(
                SemanticStoreErrorCode.OBJECT_CONFLICT,
                "object_id does not equal the payload content hash",
            )
        reference = SemanticRecordReference(schema_id=schema, object_id=identity, payload_length=len(payload))
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT schema_id, payload, payload_length, payload_hash "
                "FROM semantic_objects WHERE object_id = ?",
                (identity,),
            ).fetchone()
            if row is not None:
                stored_payload = _sqlite_bytes(row["payload"], "object payload")
                if (
                    _sqlite_text(row["schema_id"], "object schema_id") != schema
                    or stored_payload != payload
                    or row["payload_length"] != len(payload)
                    or _sqlite_text(row["payload_hash"], "object payload_hash") != expected
                ):
                    raise SemanticStoreError(
                        SemanticStoreErrorCode.OBJECT_CONFLICT,
                        f"object {identity} is already bound to different bytes/schema",
                    )
            else:
                connection.execute(
                    "INSERT INTO semantic_objects "
                    "(object_id, schema_id, payload, payload_length, payload_hash, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        identity,
                        schema,
                        payload,
                        len(payload),
                        expected,
                        utc_now_iso(clock=self._clock),
                    ),
                )
            connection.commit()
        except SemanticStoreError:
            connection.rollback()
            raise
        except sqlite3.Error as error:
            connection.rollback()
            raise SemanticStoreError(
                SemanticStoreErrorCode.DURABILITY_FAILURE,
                f"immutable object publication failed: {error}",
            ) from error
        finally:
            try:
                if connection.in_transaction:
                    connection.rollback()
            finally:
                self._release_connection()
        return reference

    def read_object(self, *, schema_id: str, object_id: str) -> bytes:
        schema = _text(schema_id, "schema_id")
        identity = self._validate_object_id(object_id)
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT schema_id, payload, payload_length, payload_hash "
                "FROM semantic_objects WHERE object_id = ?",
                (identity,),
            ).fetchone()
        finally:
            self._release_connection()
        if row is None:
            raise SemanticStoreError(
                SemanticStoreErrorCode.OBJECT_NOT_FOUND,
                f"object {identity} is not present",
            )
        stored_schema = _sqlite_text(row["schema_id"], "object schema_id")
        payload = _sqlite_bytes(row["payload"], "object payload")
        stored_hash = _sqlite_text(row["payload_hash"], "object payload_hash")
        if stored_schema != schema:
            raise SemanticStoreError(
                SemanticStoreErrorCode.SCHEMA_UNSUPPORTED,
                f"object {identity} has schema {stored_schema!r}, not {schema!r}",
            )
        if row["payload_length"] != len(payload) or stored_hash != _payload_hash(payload):
            raise SemanticStoreError(
                SemanticStoreErrorCode.CORRUPT_OBJECT,
                f"object {identity} failed length/hash verification",
            )
        if identity != _payload_hash(payload):
            raise SemanticStoreError(
                SemanticStoreErrorCode.CORRUPT_OBJECT,
                f"object {identity} failed content-address verification",
            )
        return payload

    def read_head(self, *, stream_id: str) -> SemanticStreamHead:
        stream = self._validate_stream_id(stream_id)
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT head_hash, generation FROM semantic_streams WHERE stream_id = ?",
                (stream,),
            ).fetchone()
        finally:
            self._release_connection()
        if row is None:
            return SemanticStreamHead(stream_id=stream, head_hash=None, generation=0)
        head = row["head_hash"]
        try:
            return SemanticStreamHead(
                stream_id=stream,
                head_hash=None if head is None else _sqlite_text(head, "stream head_hash"),
                generation=_generation(row["generation"], "stored stream generation"),
            )
        except (TypeError, ValueError) as error:
            raise SemanticStoreError(
                SemanticStoreErrorCode.CORRUPT_STREAM,
                f"stored stream head is malformed: {error}",
            ) from error

    def append(
        self,
        request: SemanticStreamAppendRequest,
    ) -> SemanticStreamCommitReceipt:
        """Atomically link an existing object to one stream head."""

        if type(request) is not SemanticStreamAppendRequest:
            raise TypeError("append requires an exact SemanticStreamAppendRequest")
        self._validate_stream_id(request.stream_id)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            stored_request = connection.execute(
                "SELECT request_hash, event_hash, stream_id, generation, committed_at "
                "FROM semantic_requests WHERE idempotency_key = ?",
                (request.idempotency_key,),
            ).fetchone()
            if stored_request is not None:
                stored_hash = _sqlite_text(stored_request["request_hash"], "request_hash")
                if stored_hash != request.request_hash:
                    raise SemanticStoreIdempotencyConflict(request.idempotency_key)
                event = self._event_from_row(
                    connection.execute(
                        "SELECT * FROM semantic_events WHERE event_hash = ?",
                        (stored_request["event_hash"],),
                    ).fetchone()
                )
                if (
                    event.stream_id != request.stream_id
                    or event.request_hash != request.request_hash
                    or event.record != request.record
                    or stored_request["stream_id"] != event.stream_id
                    or stored_request["generation"] != event.generation
                    or stored_request["committed_at"] != event.committed_at
                    or event.idempotency_key != request.idempotency_key
                ):
                    raise SemanticStoreError(
                        SemanticStoreErrorCode.CORRUPT_STREAM,
                        "idempotency row points to a different event request",
                    )
                self._verify_event_object(connection, event)
                connection.commit()
                return self._receipt_from_event(event, replayed=True)

            object_row = connection.execute(
                "SELECT schema_id, payload, payload_length, payload_hash "
                "FROM semantic_objects WHERE object_id = ?",
                (request.record.object_id,),
            ).fetchone()
            if object_row is None:
                raise SemanticStoreError(
                    SemanticStoreErrorCode.OBJECT_NOT_FOUND,
                    f"append references missing object {request.record.object_id}",
                )
            self._verify_object_row(object_row, request.record)

            stream_row = connection.execute(
                "SELECT head_hash, generation FROM semantic_streams WHERE stream_id = ?",
                (request.stream_id,),
            ).fetchone()
            if stream_row is None:
                actual_head: str | None = None
                actual_generation = 0
                connection.execute(
                    "INSERT INTO semantic_streams(stream_id, head_hash, generation) VALUES (?, NULL, 0)",
                    (request.stream_id,),
                )
            else:
                raw_head = stream_row["head_hash"]
                actual_head = None if raw_head is None else _sqlite_text(raw_head, "stream head_hash")
                actual_generation = _generation(stream_row["generation"], "stored stream generation")
            if (
                actual_head != request.expected_head_hash
                or actual_generation != request.expected_generation
            ):
                raise SemanticStoreHeadConflict(
                    stream_id=request.stream_id,
                    expected_head_hash=request.expected_head_hash,
                    expected_generation=request.expected_generation,
                    actual_head_hash=actual_head,
                    actual_generation=actual_generation,
                )

            committed_at = utc_now_iso(clock=self._clock)
            event_body = {
                "schema": SEMANTIC_STREAM_EVENT_SCHEMA,
                "stream_id": request.stream_id,
                "generation": actual_generation + 1,
                "previous_head_hash": actual_head,
                "record": request.record.to_canonical_dict(),
                "idempotency_key": request.idempotency_key,
                "request_hash": request.request_hash,
                "actor": request.actor,
                "committed_at": committed_at,
            }
            event_hash = canonical_json_hash(event_body)
            event = SemanticStreamEvent(
                stream_id=request.stream_id,
                generation=actual_generation + 1,
                previous_head_hash=actual_head,
                record=request.record,
                idempotency_key=request.idempotency_key,
                request_hash=request.request_hash,
                actor=request.actor,
                committed_at=committed_at,
                event_hash=event_hash,
            )
            self._inject(SemanticStoreFaultPhase.BEFORE_CAS)
            connection.execute(
                "INSERT INTO semantic_events "
                "(event_hash, stream_id, generation, previous_head_hash, schema_id, object_id, "
                "payload_length, idempotency_key, request_hash, actor, committed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.event_hash,
                    event.stream_id,
                    event.generation,
                    event.previous_head_hash,
                    event.record.schema_id,
                    event.record.object_id,
                    event.record.payload_length,
                    event.idempotency_key,
                    event.request_hash,
                    event.actor,
                    event.committed_at,
                ),
            )
            connection.execute(
                "UPDATE semantic_streams SET head_hash = ?, generation = ? WHERE stream_id = ?",
                (event.event_hash, event.generation, request.stream_id),
            )
            connection.execute(
                "INSERT INTO semantic_requests "
                "(idempotency_key, request_hash, stream_id, event_hash, generation, committed_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    event.idempotency_key,
                    event.request_hash,
                    event.stream_id,
                    event.event_hash,
                    event.generation,
                    event.committed_at,
                ),
            )
            receipt = self._receipt_from_event(event, replayed=False)
            connection.commit()
            try:
                self._inject(SemanticStoreFaultPhase.AFTER_CAS)
            except SemanticStoreFault as error:
                raise SemanticStoreLostResponse(receipt) from error
            return receipt
        except SemanticStoreLostResponse:
            raise
        except SemanticStoreError:
            connection.rollback()
            raise
        except SemanticStoreFault:
            connection.rollback()
            raise
        except sqlite3.Error as error:
            connection.rollback()
            raise SemanticStoreError(
                SemanticStoreErrorCode.DURABILITY_FAILURE,
                f"stream append failed: {error}",
            ) from error
        finally:
            try:
                if connection.in_transaction:
                    connection.rollback()
            finally:
                self._release_connection()

    def read_stream(
        self,
        *,
        stream_id: str,
        target_generation: int | None = None,
    ) -> tuple[SemanticStreamEvent, ...]:
        """Verify and return a stream prefix; never skip a damaged link."""

        stream = self._validate_stream_id(stream_id)
        if target_generation is not None:
            _generation(target_generation, "target_generation")
        connection = self._connect()
        had_transaction = connection.in_transaction
        try:
            # Head, event population and request closures must come from the
            # same SQLite snapshot, including across other store instances. A
            # reentrant read already belongs to its caller's transaction.
            if not had_transaction:
                connection.execute("BEGIN")
            stream_row = connection.execute(
                "SELECT head_hash, generation FROM semantic_streams WHERE stream_id = ?",
                (stream,),
            ).fetchone()
            if stream_row is None:
                if target_generation is not None and target_generation != 0:
                    raise SemanticStoreError(
                        SemanticStoreErrorCode.STREAM_NOT_FOUND,
                        f"stream {stream!r} has no generation {target_generation}",
                    )
                if target_generation is None and connection.execute(
                    "SELECT 1 FROM semantic_events WHERE stream_id = ? LIMIT 1", (stream,)
                ).fetchone() is not None:
                    raise SemanticStoreError(
                        SemanticStoreErrorCode.CORRUPT_STREAM,
                        f"stream {stream!r} has events but no current head",
                    )
                return ()
            current_head = stream_row["head_hash"]
            current_head_hash = None if current_head is None else _sqlite_text(current_head, "stream head_hash")
            current_generation = _generation(stream_row["generation"], "stored stream generation")
            requested_generation = current_generation if target_generation is None else target_generation
            if requested_generation > current_generation:
                raise SemanticStoreError(
                    SemanticStoreErrorCode.STREAM_NOT_FOUND,
                    f"stream {stream!r} has no generation {requested_generation}",
                )
            if target_generation is None:
                rows = connection.execute(
                    "SELECT * FROM semantic_events WHERE stream_id = ? ORDER BY generation ASC",
                    (stream,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM semantic_events WHERE stream_id = ? "
                    "AND generation <= ? ORDER BY generation ASC",
                    (stream, requested_generation),
                ).fetchall()
            events: list[SemanticStreamEvent] = []
            previous: str | None = None
            for expected_generation, row in enumerate(rows, start=1):
                event = self._event_from_row(row)
                if (
                    event.generation != expected_generation
                    or event.previous_head_hash != previous
                ):
                    raise SemanticStoreError(
                        SemanticStoreErrorCode.CORRUPT_STREAM,
                        f"stream {stream!r} has a broken generation/previous-head link",
                    )
                self._verify_event_object(connection, event)
                request_row = connection.execute(
                    "SELECT request_hash, event_hash, stream_id, generation, committed_at "
                    "FROM semantic_requests WHERE idempotency_key = ?",
                    (event.idempotency_key,),
                ).fetchone()
                if request_row is None or (
                    request_row["event_hash"] != event.event_hash
                    or request_row["request_hash"] != event.request_hash
                    or request_row["stream_id"] != event.stream_id
                    or request_row["generation"] != event.generation
                    or request_row["committed_at"] != event.committed_at
                ):
                    raise SemanticStoreError(
                        SemanticStoreErrorCode.CORRUPT_STREAM,
                        f"stream {stream!r} event {event.event_hash} has no request closure",
                    )
                events.append(event)
                previous = event.event_hash
            if len(events) != requested_generation:
                raise SemanticStoreError(
                    SemanticStoreErrorCode.CORRUPT_STREAM,
                    f"stream {stream!r} does not contain the complete requested prefix",
                )
            expected_head = None if requested_generation == 0 else previous
            if target_generation is None:
                if expected_head != current_head_hash:
                    raise SemanticStoreError(
                        SemanticStoreErrorCode.CORRUPT_STREAM,
                        f"stream {stream!r} head does not match its verified event chain",
                    )
            return tuple(events)
        finally:
            try:
                if not had_transaction and connection.in_transaction:
                    connection.rollback()
            finally:
                self._release_connection()

    def rebuild_projection(
        self,
        *,
        stream_id: str,
        target_generation: int | None = None,
    ) -> tuple[SemanticStreamEvent, ...]:
        """Return the verified event prefix for a caller-owned projection."""

        return self.read_stream(
            stream_id=stream_id,
            target_generation=target_generation,
        )

    def close(self) -> None:
        """Close this store's connection.

        Later operations on the same instance open a new connection. A file
        keeps its tables. ``Path(":memory:")`` starts empty, and a second
        store does not share the first store's memory database.
        """

        self._lock.acquire()
        try:
            connection = self._connection
            self._connection = None
            if connection is not None:
                connection.close()
        finally:
            self._lock.release()

    def _inject(self, phase: SemanticStoreFaultPhase) -> None:
        if self._fault_injector is None:
            return
        self._fault_injector(phase)

    @staticmethod
    def _verify_object_row(row: sqlite3.Row, reference: SemanticRecordReference) -> bytes:
        schema = _sqlite_text(row["schema_id"], "object schema_id")
        payload = _sqlite_bytes(row["payload"], "object payload")
        payload_length = row["payload_length"]
        payload_hash = _sqlite_text(row["payload_hash"], "object payload_hash")
        if (
            schema != reference.schema_id
            or payload_length != len(payload)
            or reference.payload_length != len(payload)
        ):
            raise SemanticStoreError(
                SemanticStoreErrorCode.CORRUPT_OBJECT,
                f"object {reference.object_id} schema/length disagrees with its reference",
            )
        if payload_hash != _payload_hash(payload) or reference.object_id != payload_hash:
            raise SemanticStoreError(
                SemanticStoreErrorCode.CORRUPT_OBJECT,
                f"object {reference.object_id} failed content verification",
            )
        return payload

    @classmethod
    def _verify_event_object(cls, connection: sqlite3.Connection, event: SemanticStreamEvent) -> None:
        row = connection.execute(
            "SELECT schema_id, payload, payload_length, payload_hash "
            "FROM semantic_objects WHERE object_id = ?",
            (event.record.object_id,),
        ).fetchone()
        if row is None:
            raise SemanticStoreError(
                SemanticStoreErrorCode.CORRUPT_STREAM,
                f"event {event.event_hash} references a missing object",
            )
        cls._verify_object_row(row, event.record)

    @staticmethod
    def _event_from_row(row: sqlite3.Row | None) -> SemanticStreamEvent:
        if row is None:
            raise SemanticStoreError(
                SemanticStoreErrorCode.CORRUPT_STREAM,
                "stream event row is missing",
            )
        try:
            raw_previous = row["previous_head_hash"]
            previous = None if raw_previous is None else _sqlite_text(raw_previous, "previous_head_hash")
            record = SemanticRecordReference(
                schema_id=_sqlite_text(row["schema_id"], "event schema_id"),
                object_id=_sqlite_text(row["object_id"], "event object_id"),
                payload_length=_generation(row["payload_length"], "event payload_length"),
            )
            event = SemanticStreamEvent(
                stream_id=_sqlite_text(row["stream_id"], "event stream_id"),
                generation=_generation(row["generation"], "event generation"),
                previous_head_hash=previous,
                record=record,
                idempotency_key=_sqlite_text(row["idempotency_key"], "event idempotency_key"),
                request_hash=_sqlite_text(row["request_hash"], "event request_hash"),
                actor=_sqlite_text(row["actor"], "event actor"),
                committed_at=_sqlite_text(row["committed_at"], "event committed_at"),
                event_hash=_sqlite_text(row["event_hash"], "event_hash"),
            )
            # The stored request hash commits the prior head and the actual
            # event inputs, not merely the copy in the idempotency row.
            SemanticStreamAppendRequest(
                stream_id=event.stream_id,
                expected_head_hash=event.previous_head_hash,
                expected_generation=event.generation - 1,
                record=event.record,
                idempotency_key=event.idempotency_key,
                actor=event.actor,
                request_hash=event.request_hash,
            )
            return event
        except (TypeError, ValueError) as error:
            raise SemanticStoreError(
                SemanticStoreErrorCode.CORRUPT_STREAM,
                f"stored stream event is malformed: {error}",
            ) from error

    @staticmethod
    def _receipt_from_event(
        event: SemanticStreamEvent,
        *,
        replayed: bool,
    ) -> SemanticStreamCommitReceipt:
        return SemanticStreamCommitReceipt(
            stream_id=event.stream_id,
            generation=event.generation,
            head_hash=event.event_hash,
            event_hash=event.event_hash,
            record=event.record,
            idempotency_key=event.idempotency_key,
            committed_at=event.committed_at,
            replayed=replayed,
        )


__all__ = [
    "SEMANTIC_STREAM_EVENT_SCHEMA",
    "SEMANTIC_STREAM_OBJECT_SCHEMA",
    "SEMANTIC_STREAM_RECEIPT_SCHEMA",
    "SEMANTIC_STREAM_STORE_SCHEMA",
    "SemanticObjectCodec",
    "SemanticRecordReference",
    "SemanticStoreError",
    "SemanticStoreErrorCode",
    "SemanticStoreFault",
    "SemanticStoreFaultPhase",
    "SemanticStoreHeadConflict",
    "SemanticStoreIdempotencyConflict",
    "SemanticStoreLostResponse",
    "SemanticStreamAppendRequest",
    "SemanticStreamCommitReceipt",
    "SemanticStreamEvent",
    "SemanticStreamHead",
    "SemanticStreamStore",
]
