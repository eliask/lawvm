"""Immutable Polish acquisition-account manifests.

The account is the completeness boundary for acquisition.  It records the
enumerated publication universe, every response observation (including
failures), residuals, and named roots.  It never authorizes parsing or replay.
Manifest and head rows are stored under content-addressed locators in the
Poland ``Farchive`` so a later run cannot overwrite an earlier account head.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha256
from typing import Protocol

from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.source_manifestations import PLObservationStatus, PLResponseObservation
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash, set_root
from lawvm.poland.storage import poland_storage_class


POLAND_ACCOUNT_SCHEMA = "lawvm.poland.source_account.v1"
POLAND_ACCOUNT_LOCATOR_PREFIX = "pl://source-account/"


class PLSourceAccountStatus(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class PLSourceAccountResidual:
    """One acquisition gap retained in the account rather than dropped."""

    residual_id: str
    code: str
    request_id: str
    locator: str
    reason: str
    blocking: bool = True
    snippet: str = ""

    def __post_init__(self) -> None:
        for field_name, value in (
            ("residual_id", self.residual_id),
            ("code", self.code),
            ("request_id", self.request_id),
            ("locator", self.locator),
            ("reason", self.reason),
        ):
            if not value:
                raise ValueError(f"PLSourceAccountResidual.{field_name} is required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "residual_id": self.residual_id,
            "code": self.code,
            "request_id": self.request_id,
            "locator": self.locator,
            "reason": self.reason,
            "blocking": self.blocking,
            "snippet": self.snippet,
        }


@dataclass(frozen=True, slots=True)
class PLSourceAccountHead:
    """The immutable source-account summary prescribed by the Poland blueprint."""

    account_id: str
    started_at: str
    completed_at: str
    eli_openapi_hash: str
    publisher_inventory_hash: str
    publication_inventory_root: str
    response_manifest_root: str
    expected_publications: int
    acquired_publications: int
    residual_count: int
    status: PLSourceAccountStatus
    schema: str = field(default=POLAND_ACCOUNT_SCHEMA)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("account_id", self.account_id),
            ("started_at", self.started_at),
            ("eli_openapi_hash", self.eli_openapi_hash),
            ("publisher_inventory_hash", self.publisher_inventory_hash),
            ("publication_inventory_root", self.publication_inventory_root),
            ("response_manifest_root", self.response_manifest_root),
        ):
            if not value:
                raise ValueError(f"PLSourceAccountHead.{field_name} is required")
        if self.expected_publications < 0 or self.acquired_publications < 0 or self.residual_count < 0:
            raise ValueError("PLSourceAccountHead counts must be non-negative")
        if self.acquired_publications > self.expected_publications:
            raise ValueError("acquired_publications cannot exceed expected_publications")

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "account_id": self.account_id,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "eli_openapi_hash": self.eli_openapi_hash,
            "publisher_inventory_hash": self.publisher_inventory_hash,
            "publication_inventory_root": self.publication_inventory_root,
            "response_manifest_root": self.response_manifest_root,
            "expected_publications": self.expected_publications,
            "acquired_publications": self.acquired_publications,
            "residual_count": self.residual_count,
            "status": self.status.value,
        }

    @property
    def head_id(self) -> str:
        return leaf_hash("pl_source_account_head", self._identity_body())

    def to_jsonable(self) -> dict[str, JsonValue]:
        body = self._identity_body()
        body["head_id"] = self.head_id
        body["replay_authorized"] = False
        return body


@dataclass(frozen=True, slots=True)
class PLSourceAccount:
    """Complete immutable account payload before it is persisted to Farchive."""

    head: PLSourceAccountHead
    publications: tuple[PLPublicationRef, ...]
    observations: tuple[PLResponseObservation, ...]
    residuals: tuple[PLSourceAccountResidual, ...]
    schema: str = field(default=POLAND_ACCOUNT_SCHEMA)

    def __post_init__(self) -> None:
        publication_keys = [item.identity_key for item in self.publications]
        if len(publication_keys) != len(set(publication_keys)):
            raise ValueError("PLSourceAccount publications must have unique identity keys")
        observation_ids = [item.observation_id for item in self.observations]
        if len(observation_ids) != len(set(observation_ids)):
            raise ValueError("PLSourceAccount observations must have unique identities")
        if self.head.residual_count != len(self.residuals):
            raise ValueError("source-account head residual_count must match residual rows")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "head": self.head.to_jsonable(),
            "publications": [item.to_jsonable() for item in self.publications],
            "observations": [item.to_jsonable() for item in self.observations],
            "residuals": [item.to_jsonable() for item in self.residuals],
            "replay_authorized": False,
        }


class PLArchiveWriter(Protocol):
    """Small typed subset of the farchive writer used by persistence."""

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str: ...


def _root_for_publications(publications: Iterable[PLPublicationRef]) -> str:
    return set_root("pl_publication_ref", tuple(item.identity_key for item in publications))


def _root_for_observations(observations: Iterable[PLResponseObservation]) -> str:
    return set_root("pl_response_observation", tuple(item.observation_id for item in observations))


def _inventory_hash(publications: tuple[PLPublicationRef, ...]) -> str:
    return "sha256:" + sha256(
        canonical_json_bytes([item.to_jsonable() for item in publications])
    ).hexdigest()


def build_source_account(
    *,
    account_id: str,
    started_at: str,
    completed_at: str,
    eli_openapi_hash: str,
    publications: Iterable[PLPublicationRef],
    observations: Iterable[PLResponseObservation],
    residuals: Iterable[PLSourceAccountResidual],
    publisher_inventory_hash: str = "",
    status: PLSourceAccountStatus | None = None,
) -> PLSourceAccount:
    """Build a deterministic account from all terminal acquisition rows."""

    publication_rows = tuple(sorted(publications, key=lambda item: item.identity_key))
    observation_rows = tuple(sorted(observations, key=lambda item: item.observation_id))
    residual_rows = tuple(sorted(residuals, key=lambda item: item.residual_id))
    if not publisher_inventory_hash:
        publisher_inventory_hash = _inventory_hash(publication_rows)
    acquired_keys = {
        item.publication.identity_key
        for item in observation_rows
        if item.publication is not None
        and item.resource_kind.value == "act_detail"
        and item.status is PLObservationStatus.FETCHED
    }
    expected = len(publication_rows)
    acquired = len(acquired_keys)
    chosen_status = status
    if chosen_status is None:
        if residual_rows:
            chosen_status = PLSourceAccountStatus.PARTIAL if acquired else PLSourceAccountStatus.BLOCKED
        elif acquired == expected:
            chosen_status = PLSourceAccountStatus.COMPLETE
        else:
            chosen_status = PLSourceAccountStatus.PARTIAL
    head = PLSourceAccountHead(
        account_id=account_id,
        started_at=started_at,
        completed_at=completed_at,
        eli_openapi_hash=eli_openapi_hash,
        publisher_inventory_hash=publisher_inventory_hash,
        publication_inventory_root=_root_for_publications(publication_rows),
        response_manifest_root=_root_for_observations(observation_rows),
        expected_publications=expected,
        acquired_publications=acquired,
        residual_count=len(residual_rows),
        status=chosen_status,
    )
    return PLSourceAccount(
        head=head,
        publications=publication_rows,
        observations=observation_rows,
        residuals=residual_rows,
    )


def persist_source_account(account: PLSourceAccount, archive: PLArchiveWriter) -> tuple[str, str]:
    """Persist immutable head and full account rows into a ``.farchive``."""

    head_locator = (
        f"{POLAND_ACCOUNT_LOCATOR_PREFIX}{account.head.account_id}/"
        f"head/{account.head.head_id}.json"
    )
    manifest_locator = (
        f"{POLAND_ACCOUNT_LOCATOR_PREFIX}{account.head.account_id}/"
        f"manifest/{account.head.head_id}.json"
    )
    head_payload = canonical_json_bytes(account.head.to_jsonable())
    archive.store(
        head_locator,
        head_payload,
        storage_class=poland_storage_class(head_payload),
        metadata={
            "schema": POLAND_ACCOUNT_SCHEMA,
            "kind": "source_account_head",
            "head_id": account.head.head_id,
            "replay_authorized": "false",
        },
    )
    manifest_payload = canonical_json_bytes(account.to_jsonable())
    archive.store(
        manifest_locator,
        manifest_payload,
        storage_class=poland_storage_class(manifest_payload),
        metadata={
            "schema": POLAND_ACCOUNT_SCHEMA,
            "kind": "source_account_manifest",
            "head_id": account.head.head_id,
            "replay_authorized": "false",
        },
    )
    return head_locator, manifest_locator


__all__ = [
    "PLArchiveWriter",
    "PLSourceAccount",
    "PLSourceAccountHead",
    "PLSourceAccountResidual",
    "PLSourceAccountStatus",
    "POLAND_ACCOUNT_LOCATOR_PREFIX",
    "POLAND_ACCOUNT_SCHEMA",
    "build_source_account",
    "persist_source_account",
]
