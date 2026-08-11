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
from collections.abc import Iterable, Mapping

from lxml import etree as ET

from lawvm.uk_legislation.effects import (
    UKEffectFeedGenerationCertificate,
    UKEffectRecord,
    _effect_feed_page_number,
    _certify_effect_feed_generation,
    parse_effects_from_bytes,
)


UK_EFFECT_ACCOUNT_RULE_ID = "uk_effect_feed_account.immutable_head_v1"


@dataclass(frozen=True, slots=True)
class UKEffectPageWitness:
    locator: str
    page: int
    body_sha256: str
    body_length: int
    payload_valid: bool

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

    @property
    def complete(self) -> bool:
        """Return whether this account can be treated as a complete source set."""

        return self.generation.complete and not self.parse_rejection_rules and all(
            witness.payload_valid for witness in self.page_witnesses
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
                }
                for witness in self.page_witnesses
            ],
            "occurrence_count": len(self.occurrences),
            "record_count": len(self.records),
            "record_digests": list(self.record_digests),
            "parse_rejection_rules": list(self.parse_rejection_rules),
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
        "affected_provisions": record.affected_provisions,
        "affecting_uri": record.affecting_uri,
        "affecting_provisions": record.affecting_provisions,
        "in_force_dates": record.in_force_dates,
        "savings_references": record.savings_references,
        "affected_extent": record.affected_extent,
        "affecting_effects_extent": record.affecting_effects_extent,
        "affecting_territorial_application": record.affecting_territorial_application,
        "metadata_only": record.metadata_only,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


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
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def build_effect_feed_account(
    statute_id: str,
    feed_rows: Iterable[tuple[str, bytes | None]],
) -> UKEffectFeedAccountHead:
    """Build one deterministic account head from archive/feed page witnesses."""

    if not statute_id:
        raise ValueError(f"{UK_EFFECT_ACCOUNT_RULE_ID}: statute_id is required")
    normalized_rows = tuple(
        sorted(feed_rows, key=lambda item: (_page_number(item[0]), item[0]))
    )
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
        page_witnesses.append(
            UKEffectPageWitness(
                locator=locator,
                page=_page_number(locator),
                body_sha256=_body_digest(data),
                body_length=len(data or b""),
                payload_valid=payload_valid,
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
    rejection_rules = tuple(
        sorted(
            {
                str(row.get("rule_id"))
                for row in parse_rejections
                if row.get("blocking") is True
                and isinstance(row.get("rule_id"), str)
                and row.get("rule_id")
            }
        )
    )
    record_digests = tuple(_record_digest(record) for record in records)
    page_tuple = tuple(page_witnesses)
    occurrence_tuple = tuple(occurrences)
    root = _account_root(
        statute_id=statute_id,
        page_witnesses=page_tuple,
        occurrences=occurrence_tuple,
        record_digests=record_digests,
        generation=generation,
        parse_rejection_rules=rejection_rules,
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
    )
