"""Immutable UK effect-feed account heads.

``effects.py`` already proves page completeness and withholds conflicting
duplicates.  This module adds the missing source-account waist: page/body
digests, occurrence witnesses, canonical record fingerprints, and a stable
account root.  The account is evidence only; ``complete`` is derived from the
generation certificate and parse outcomes and never grants replay authority.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from enum import StrEnum
from typing import Protocol

from lxml import etree as ET

from lawvm.uk_legislation.effects import (
    UK_EFFECT_FEED_DUPLICATE_ID_CONFLICT_RULE_ID,
    UK_EFFECT_FEED_DUPLICATE_ID_DEDUP_RULE_ID,
    UKEffectFeedGenerationCertificate,
    UKEffectRecord,
    _effect_feed_page_number,
    _effect_feed_declared_page_count,
    _parse_effects_feed_payload,
    _certify_effect_feed_generation,
    parse_effects_from_bytes,
)


UK_EFFECT_ACCOUNT_RULE_ID = "uk_effect_feed_account.immutable_head_v1"
UK_EFFECT_ACCOUNT_OCCURRENCE_ID_MISSING_RULE_ID = (
    "uk_effect_feed_account.occurrence_id_missing"
)
UK_EFFECT_ACCOUNT_OCCURRENCE_UNPARSED_RULE_ID = (
    "uk_effect_feed_account.occurrence_unparsed"
)
UK_EFFECT_ACCOUNT_INTEGRITY_INVALID_RULE_ID = (
    "uk_effect_feed_account.record_integrity_invalid"
)
UK_EFFECT_ACCOUNT_OCCURRENCE_VERSION_RULE_ID = (
    "uk_effect_feed_account.occurrence_version_v1"
)


class UKEffectFeedConvergenceStatus(StrEnum):
    """Whether page-one stability was proved at acquisition."""

    PINNED_OFFLINE = "pinned_offline"
    STABLE = "stable"
    UNSTABLE = "unstable"
    PARTIAL = "partial"


@dataclass(frozen=True, slots=True)
class UKEffectPageResponse:
    """One acquisition response, retained separately from parsed effects."""

    locator: str
    body: bytes | None
    retrieved_at: str = ""
    etag: str = ""
    last_modified: str = ""

    def __post_init__(self) -> None:
        if not self.locator.strip():
            raise ValueError("effect page response requires locator")
        for field_name in ("retrieved_at", "etag", "last_modified"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")


class UKEffectPageFetcher(Protocol):
    """Callback protocol for the acquisition seam."""

    def __call__(self, locator: str) -> UKEffectPageResponse: ...


@dataclass(frozen=True, slots=True)
class UKEffectPageWitness:
    locator: str
    page: int
    body_sha256: str
    body_length: int
    payload_valid: bool
    retrieved_at: str = ""
    etag: str = ""
    last_modified: str = ""

    def __post_init__(self) -> None:
        if not self.locator:
            raise ValueError(f"{UK_EFFECT_ACCOUNT_RULE_ID}: page locator is required")
        if self.page < 1:
            raise ValueError(f"{UK_EFFECT_ACCOUNT_RULE_ID}: page must be positive")
        if self.body_length < 0:
            raise ValueError(f"{UK_EFFECT_ACCOUNT_RULE_ID}: body length cannot be negative")


@dataclass(frozen=True, slots=True)
class UKEffectOccurrence:
    occurrence_id: str
    effect_id: str
    locator: str
    page: int
    row_index: int
    body_sha256: str

    def __post_init__(self) -> None:
        if not self.occurrence_id or not self.locator:
            raise ValueError(f"{UK_EFFECT_ACCOUNT_RULE_ID}: occurrence locator is required")
        if self.page < 1 or self.row_index < 0:
            raise ValueError(f"{UK_EFFECT_ACCOUNT_RULE_ID}: invalid occurrence position")


class UKEffectOccurrenceVersionStatus(StrEnum):
    """Source-account status for one occurrence/version row.

    SUPERSEDED_WITH_WITNESS is intentionally not inferred by this account
    builder: the current feed schema exposes no authoritative chronology
    relation. A future source-owned adapter may emit it only with an explicit
    witness; absent that witness, competing variants stay CONFLICT_BLOCKED.
    """

    SINGLE_SOURCE = "single_source"
    IDENTICAL = "identical"
    SUPERSEDED_WITH_WITNESS = "superseded_with_witness"
    CONFLICT_BLOCKED = "conflict_blocked"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class UKEffectOccurrenceVersion:
    """One occurrence/version witness retained before replay lowering."""

    occurrence_id: str
    effect_id: str
    body_sha256: str
    record_digest: str
    modified: str
    status: UKEffectOccurrenceVersionStatus

    def __post_init__(self) -> None:
        if not self.occurrence_id:
            raise ValueError(
                f"{UK_EFFECT_ACCOUNT_OCCURRENCE_VERSION_RULE_ID}: occurrence_id is required"
            )
        if type(self.status) is not UKEffectOccurrenceVersionStatus:
            raise TypeError(
                f"{UK_EFFECT_ACCOUNT_OCCURRENCE_VERSION_RULE_ID}: invalid status"
            )
        for field_name in ("body_sha256", "record_digest"):
            value = getattr(self, field_name)
            if value and (
                len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)
            ):
                raise ValueError(
                    f"{UK_EFFECT_ACCOUNT_OCCURRENCE_VERSION_RULE_ID}: "
                    f"{field_name} must be lowercase SHA-256"
                )


@dataclass(frozen=True, slots=True)
class UKEffectFeedAccountHead:
    statute_id: str
    page_witnesses: tuple[UKEffectPageWitness, ...]
    occurrences: tuple[UKEffectOccurrence, ...]
    records: tuple[UKEffectRecord, ...]
    record_digests: tuple[str, ...]
    generation: UKEffectFeedGenerationCertificate
    parse_rejection_rules: tuple[str, ...]
    account_root: str
    convergence_status: UKEffectFeedConvergenceStatus = (
        UKEffectFeedConvergenceStatus.PINNED_OFFLINE
    )
    convergence_witnesses: tuple[str, ...] = ()
    occurrence_versions: tuple[UKEffectOccurrenceVersion, ...] = ()

    @property
    def integrity_valid(self) -> bool:
        """Return whether the published root still covers the account contents.

        ``UKEffectRecord`` remains mutable for compatibility with the existing
        feed parser.  The account head therefore rechecks its record digests at
        the evidence boundary instead of treating ``frozen=True`` on the head
        as sufficient immutability.  A post-publication record edit makes the
        account incomplete and cannot silently retain replay/comparison
        authority.
        """

        current_digests = tuple(_record_digest(record) for record in self.records)
        if current_digests != self.record_digests:
            return False
        expected_root = _account_root(
            statute_id=self.statute_id,
            page_witnesses=self.page_witnesses,
            occurrences=self.occurrences,
            record_digests=current_digests,
            generation=self.generation,
            parse_rejection_rules=self.parse_rejection_rules,
            convergence_status=self.convergence_status,
            convergence_witnesses=self.convergence_witnesses,
            occurrence_versions=self.occurrence_versions,
        )
        return expected_root == self.account_root

    @property
    def complete(self) -> bool:
        """Return whether this account can be treated as a complete source set."""

        record_ids = frozenset(record.effect_id for record in self.records)
        return (
            self.generation.complete
            and self.convergence_status
            in {
                UKEffectFeedConvergenceStatus.PINNED_OFFLINE,
                UKEffectFeedConvergenceStatus.STABLE,
            }
            and not self.parse_rejection_rules
            and all(
                witness.payload_valid for witness in self.page_witnesses
            )
            and all(
                occurrence.effect_id
                and occurrence.effect_id in record_ids
                for occurrence in self.occurrences
            )
            and len(self.occurrence_versions) == len(self.occurrences)
            and all(
                version.occurrence_id == occurrence.occurrence_id
                for version, occurrence in zip(
                    self.occurrence_versions,
                    self.occurrences,
                    strict=True,
                )
            )
            and not any(
                version.status
                in {
                    UKEffectOccurrenceVersionStatus.CONFLICT_BLOCKED,
                    UKEffectOccurrenceVersionStatus.UNRESOLVED,
                }
                for version in self.occurrence_versions
            )
            and self.integrity_valid
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": UK_EFFECT_ACCOUNT_RULE_ID,
            "statute_id": self.statute_id,
            "account_root": self.account_root,
            "complete": self.complete,
            "page_witnesses": [
                {
                    "locator": witness.locator,
                    "page": witness.page,
                    "body_sha256": witness.body_sha256,
                    "body_length": witness.body_length,
                    "payload_valid": witness.payload_valid,
                    "retrieved_at": witness.retrieved_at,
                    "etag": witness.etag,
                    "last_modified": witness.last_modified,
                }
                for witness in self.page_witnesses
            ],
            "occurrence_count": len(self.occurrences),
            "occurrence_versions": [
                {
                    "occurrence_id": version.occurrence_id,
                    "effect_id": version.effect_id,
                    "body_sha256": version.body_sha256,
                    "record_digest": version.record_digest,
                    "modified": version.modified,
                    "status": version.status.value,
                }
                for version in self.occurrence_versions
            ],
            "record_count": len(self.records),
            "record_digests": list(self.record_digests),
            "integrity_valid": self.integrity_valid,
            "parse_rejection_rules": list(self.parse_rejection_rules),
            "convergence_status": self.convergence_status.value,
            "convergence_witnesses": list(self.convergence_witnesses),
        }


def _page_number(locator: str) -> int:
    """Use the effect-feed owner’s locator grammar for stable page ordering."""

    page = _effect_feed_page_number(locator)
    # Malformed locators remain generation evidence; page one is only a
    # deterministic, non-authorizing coordinate for the account witness.
    return page if page is not None else 1


def _body_digest(data: bytes | None) -> str:
    return hashlib.sha256(data or b"").hexdigest()


def _record_digest(record: UKEffectRecord) -> str:
    """Hash source fields without deriving a replay target or act slug."""

    payload: Mapping[str, object] = {
        "effect_id": record.effect_id,
        "effect_type": record.effect_type,
        "applied": record.applied,
        "requires_applied": record.requires_applied,
        "modified": record.modified,
        "affected_uri": record.affected_uri,
        "affected_class": record.affected_class,
        "affected_year": record.affected_year,
        "affected_number": record.affected_number,
        "affected_provisions": record.affected_provisions,
        "affected_title": record.affected_title,
        "affecting_uri": record.affecting_uri,
        "affecting_class": record.affecting_class,
        "affecting_year": record.affecting_year,
        "affecting_number": record.affecting_number,
        "affecting_provisions": record.affecting_provisions,
        "affecting_title": record.affecting_title,
        "in_force_dates": record.in_force_dates,
        "savings_references": record.savings_references,
        "affected_extent": record.affected_extent,
        "affecting_effects_extent": record.affecting_effects_extent,
        "affecting_territorial_application": record.affecting_territorial_application,
        "metadata_only": record.metadata_only,
        "comments": record.comments,
        "source_payload_provision": record.source_payload_provision,
        "source_table_column_recovery_rule_id": (
            record.source_table_column_recovery_rule_id
        ),
        "source_table_column_recovery": [
            item.to_dict() for item in record.source_table_column_recovery
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _occurrence_versions(
    occurrences: tuple[UKEffectOccurrence, ...],
    records: tuple[UKEffectRecord, ...],
    parse_rejections: Sequence[Mapping[str, object]],
) -> tuple[UKEffectOccurrenceVersion, ...]:
    """Build a lossless occurrence/version ledger without choosing precedence."""

    record_by_id = {
        record.effect_id: record
        for record in records
        if record.effect_id
    }
    occurrence_counts = Counter(
        occurrence.effect_id for occurrence in occurrences if occurrence.effect_id
    )
    duplicate_status: dict[str, UKEffectOccurrenceVersionStatus] = {}
    for rejection in parse_rejections:
        effect_id = rejection.get("effect_id")
        rule_id = rejection.get("rule_id")
        if not isinstance(effect_id, str) or not effect_id:
            continue
        if rule_id == UK_EFFECT_FEED_DUPLICATE_ID_CONFLICT_RULE_ID:
            duplicate_status[effect_id] = (
                UKEffectOccurrenceVersionStatus.CONFLICT_BLOCKED
            )
        elif (
            rule_id == UK_EFFECT_FEED_DUPLICATE_ID_DEDUP_RULE_ID
            and effect_id not in duplicate_status
        ):
            duplicate_status[effect_id] = UKEffectOccurrenceVersionStatus.IDENTICAL

    rows: list[UKEffectOccurrenceVersion] = []
    for occurrence in occurrences:
        effect_id = occurrence.effect_id
        record = record_by_id.get(effect_id)
        status = duplicate_status.get(effect_id)
        if status is None:
            if not effect_id or record is None:
                status = UKEffectOccurrenceVersionStatus.UNRESOLVED
            elif occurrence_counts[effect_id] > 1:
                # A repeated source identity with no explicit dedup receipt is
                # not silently treated as precedence; retain it as unresolved.
                status = UKEffectOccurrenceVersionStatus.UNRESOLVED
            else:
                status = UKEffectOccurrenceVersionStatus.SINGLE_SOURCE
        rows.append(
            UKEffectOccurrenceVersion(
                occurrence_id=occurrence.occurrence_id,
                effect_id=effect_id,
                body_sha256=occurrence.body_sha256,
                record_digest=_record_digest(record) if record is not None else "",
                modified=record.modified if record is not None else "",
                status=status,
            )
        )
    return tuple(rows)


def _occurrences_from_payload(
    *,
    locator: str,
    page: int,
    data: bytes,
) -> tuple[UKEffectOccurrence, ...]:
    try:
        root = ET.fromstring(data)
    except ET.XMLSyntaxError:
        return ()
    digest = _body_digest(data)
    occurrences: list[UKEffectOccurrence] = []
    row_index = 0
    for element in root.iter():
        local_name = str(element.tag).rsplit("}", 1)[-1]
        if local_name.casefold() != "effect":
            continue
        effect_id = str(element.get("EffectId") or element.get("id") or "")
        occurrences.append(
            UKEffectOccurrence(
                occurrence_id=f"{locator}#{row_index}",
                effect_id=effect_id,
                locator=locator,
                page=page,
                row_index=row_index,
                body_sha256=digest,
            )
        )
        row_index += 1
    return tuple(occurrences)


def _account_root(
    *,
    statute_id: str,
    page_witnesses: tuple[UKEffectPageWitness, ...],
    occurrences: tuple[UKEffectOccurrence, ...],
    record_digests: tuple[str, ...],
    generation: UKEffectFeedGenerationCertificate,
    parse_rejection_rules: tuple[str, ...],
    convergence_status: UKEffectFeedConvergenceStatus,
    convergence_witnesses: tuple[str, ...],
    occurrence_versions: tuple[UKEffectOccurrenceVersion, ...],
) -> str:
    payload = {
        "statute_id": statute_id,
        "pages": [
            {
                "locator": witness.locator,
                "page": witness.page,
                "body_sha256": witness.body_sha256,
                "body_length": witness.body_length,
                "payload_valid": witness.payload_valid,
                "retrieved_at": witness.retrieved_at,
                "etag": witness.etag,
                "last_modified": witness.last_modified,
            }
            for witness in page_witnesses
        ],
        "occurrences": [
            {
                "occurrence_id": occurrence.occurrence_id,
                "effect_id": occurrence.effect_id,
                "locator": occurrence.locator,
                "page": occurrence.page,
                "row_index": occurrence.row_index,
                "body_sha256": occurrence.body_sha256,
            }
            for occurrence in occurrences
        ],
        "occurrence_versions": [
            {
                "occurrence_id": version.occurrence_id,
                "effect_id": version.effect_id,
                "body_sha256": version.body_sha256,
                "record_digest": version.record_digest,
                "modified": version.modified,
                "status": version.status.value,
            }
            for version in occurrence_versions
        ],
        "record_digests": list(record_digests),
        "generation": {
            "page_one_locator": generation.page_one_locator,
            "declared_page_count": generation.declared_page_count,
            "observed_pages": list(generation.observed_pages),
            "missing_pages": list(generation.missing_pages),
            "duplicate_pages": list(generation.duplicate_pages),
            "invalid_locators": list(generation.invalid_locators),
            "missing_payload_pages": list(generation.missing_payload_pages),
            "invalid_payload_locators": list(generation.invalid_payload_locators),
            "conflicting_page_count_locators": list(
                generation.conflicting_page_count_locators
            ),
            "page_one_payload_valid": generation.page_one_payload_valid,
        },
        "parse_rejection_rules": list(parse_rejection_rules),
        "convergence_status": convergence_status.value,
        "convergence_witnesses": list(convergence_witnesses),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def build_effect_feed_account(
    statute_id: str,
    feed_rows: Iterable[tuple[str, bytes | None]],
    *,
    page_responses: Mapping[str, UKEffectPageResponse] | None = None,
    convergence_status: UKEffectFeedConvergenceStatus = (
        UKEffectFeedConvergenceStatus.PINNED_OFFLINE
    ),
    convergence_witnesses: Sequence[str] = (),
) -> UKEffectFeedAccountHead:
    """Build one deterministic account head from archive/feed page witnesses."""

    if not statute_id:
        raise ValueError(f"{UK_EFFECT_ACCOUNT_RULE_ID}: statute_id is required")
    normalized_rows = tuple(
        sorted(feed_rows, key=lambda item: (_page_number(item[0]), item[0]))
    )
    response_map = page_responses or {}
    witnesses = tuple(convergence_witnesses)
    if any(type(item) is not str or not item for item in witnesses):
        raise ValueError("convergence_witnesses must contain non-empty text")
    generation = _certify_effect_feed_generation(statute_id, list(normalized_rows))
    page_witnesses: list[UKEffectPageWitness] = []
    payloads: list[bytes] = []
    locators: list[str] = []
    occurrences: list[UKEffectOccurrence] = []
    for locator, data in normalized_rows:
        payload_valid = False
        if data is not None:
            payload_valid = bool(data)
            if payload_valid:
                payloads.append(data)
                locators.append(locator)
                occurrences.extend(
                    _occurrences_from_payload(
                        locator=locator,
                        page=_page_number(locator),
                        data=data,
                    )
                )
        response = response_map.get(locator)
        if response is None:
            response = UKEffectPageResponse(locator=locator, body=data)
        page_witnesses.append(
            UKEffectPageWitness(
                locator=locator,
                page=_page_number(locator),
                body_sha256=_body_digest(data),
                body_length=len(data or b""),
                payload_valid=payload_valid,
                retrieved_at=response.retrieved_at,
                etag=response.etag,
                last_modified=response.last_modified,
            )
        )

    parse_rejections: list[dict[str, object]] = []
    records = tuple(
        parse_effects_from_bytes(
            payloads,
            parse_rejections_out=parse_rejections,
            feed_locators=locators,
            statute_id=statute_id,
        )
    )
    page_tuple = tuple(page_witnesses)
    occurrence_tuple = tuple(occurrences)
    rejection_rule_set = {
        str(row.get("rule_id"))
        for row in parse_rejections
        if row.get("blocking") is True
        and isinstance(row.get("rule_id"), str)
        and row.get("rule_id")
    }
    record_ids = frozenset(record.effect_id for record in records)
    if any(not occurrence.effect_id for occurrence in occurrence_tuple):
        rejection_rule_set.add(UK_EFFECT_ACCOUNT_OCCURRENCE_ID_MISSING_RULE_ID)
    if any(
        occurrence.effect_id and occurrence.effect_id not in record_ids
        for occurrence in occurrence_tuple
    ):
        rejection_rule_set.add(UK_EFFECT_ACCOUNT_OCCURRENCE_UNPARSED_RULE_ID)
    rejection_rules = tuple(sorted(rejection_rule_set))
    record_digests = tuple(_record_digest(record) for record in records)
    occurrence_version_rows = _occurrence_versions(
        occurrence_tuple,
        records,
        parse_rejections,
    )
    root = _account_root(
        statute_id=statute_id,
        page_witnesses=page_tuple,
        occurrences=occurrence_tuple,
        record_digests=record_digests,
        generation=generation,
        parse_rejection_rules=rejection_rules,
        convergence_status=convergence_status,
        convergence_witnesses=witnesses,
        occurrence_versions=occurrence_version_rows,
    )
    return UKEffectFeedAccountHead(
        statute_id=statute_id,
        page_witnesses=page_tuple,
        occurrences=occurrence_tuple,
        records=records,
        record_digests=record_digests,
        generation=generation,
        parse_rejection_rules=rejection_rules,
        account_root=root,
        convergence_status=convergence_status,
        convergence_witnesses=witnesses,
        occurrence_versions=occurrence_version_rows,
    )


@dataclass(frozen=True, slots=True)
class UKConvergentEffectFeedResult:
    """Acquisition result whose account is complete only after convergence."""

    account: UKEffectFeedAccountHead
    attempts: int
    finding_rule_ids: tuple[str, ...] = ()


def acquire_convergent_effect_feed(
    statute_id: str,
    fetch_page: UKEffectPageFetcher,
    *,
    max_attempts: int = 2,
    base_url: str | None = None,
) -> UKConvergentEffectFeedResult:
    """Fetch and prove one stable feed generation without replay authority.

    Page one is fetched before every attempt and once again after all declared
    pages.  A body or declared-count change is an unstable generation, not a
    first/last-row precedence decision.  The final account remains useful as
    evidence, but ``complete`` stays false unless a stable pass is proved.
    """

    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    root_url = base_url or (
        f"https://www.legislation.gov.uk/changes/affected/{statute_id}/"
        "data.feed?results-count=50&sort=modified"
    )
    last_rows: tuple[tuple[str, bytes | None], ...] = ()
    last_responses: dict[str, UKEffectPageResponse] = {}
    last_witnesses: tuple[str, ...] = ()
    for attempt in range(1, max_attempts + 1):
        first = fetch_page(root_url)
        if first.locator != root_url:
            raise ValueError(
                f"{UK_EFFECT_ACCOUNT_RULE_ID}: fetcher returned wrong page-one locator"
            )
        rows: list[tuple[str, bytes | None]] = [(root_url, first.body)]
        responses = {root_url: first}
        root, payload_error = (
            _parse_effects_feed_payload(first.body)
            if first.body
            else (None, "missing_payload")
        )
        declared = (
            _effect_feed_declared_page_count(first.body)
            if root is not None and payload_error is None and first.body
            else None
        )
        if declared is None:
            account = build_effect_feed_account(
                statute_id,
                rows,
                page_responses=responses,
                convergence_status=UKEffectFeedConvergenceStatus.PARTIAL,
                convergence_witnesses=(_body_digest(first.body),),
            )
            return UKConvergentEffectFeedResult(
                account=account,
                attempts=attempt,
                finding_rule_ids=(
                    "uk_effect_feed_generation_page_count_missing_rejected"
                    if payload_error is None
                    else "uk_effect_feed_generation_page_one_invalid_rejected",
                ),
            )
        for page in range(2, declared + 1):
            locator = f"{root_url}&page={page}"
            response = fetch_page(locator)
            rows.append((locator, response.body))
            responses[locator] = response
        second = fetch_page(root_url)
        # Page one is the generation coordinate, but a stable head/count does
        # not prove that an already-fetched body page stayed unchanged.  Refetch
        # every numbered page and compare its body digest as well; otherwise a
        # mid-run page mutation can be silently admitted under the same count.
        refetched_page_digests: list[str] = []
        pages_stable = True
        for page in range(2, declared + 1):
            locator = f"{root_url}&page={page}"
            refetched = fetch_page(locator)
            refetched_page_digests.append(_body_digest(refetched.body))
            initial_body = next(
                body for row_locator, body in rows if row_locator == locator
            )
            if _body_digest(initial_body) != refetched_page_digests[-1]:
                pages_stable = False
        stable = (
            _body_digest(first.body) == _body_digest(second.body)
            and second.body is not None
            and _effect_feed_declared_page_count(second.body) == declared
            and pages_stable
        )
        last_rows = tuple(rows)
        last_responses = responses
        last_witnesses = (
            _body_digest(first.body),
            _body_digest(second.body),
            *refetched_page_digests,
        )
        if stable:
            account = build_effect_feed_account(
                statute_id,
                rows,
                page_responses=responses,
                convergence_status=UKEffectFeedConvergenceStatus.STABLE,
                convergence_witnesses=last_witnesses,
            )
            return UKConvergentEffectFeedResult(account=account, attempts=attempt)

    account = build_effect_feed_account(
        statute_id,
        last_rows,
        page_responses=last_responses,
        convergence_status=UKEffectFeedConvergenceStatus.UNSTABLE,
        convergence_witnesses=last_witnesses,
    )
    return UKConvergentEffectFeedResult(
        account=account,
        attempts=max_attempts,
        finding_rule_ids=("uk_effect_feed_generation_unstable_rejected",),
    )
