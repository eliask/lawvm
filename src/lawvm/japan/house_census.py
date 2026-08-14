"""Read-only source-partition census for archived House manifestations.

The House cleaner already proves one manifestation's byte map, source-unit
partition, and contiguous span ledger.  This module owns the corpus-level
accounting seam: it scans stable House text locators in order, retains every
missing/failed/inexact artifact as a typed residual, and never turns a clean
partition into replay authority.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from lawvm.core.stage_result import Residual
from lawvm.japan.house_text import JPHouseManifestation, parse_house_manifestation
from lawvm.japan.sources import JapanArchiveReader


_HOUSE_TEXT_PATTERN = "jp://source/house/act/%/text.html"


@dataclass(frozen=True, slots=True)
class JPHousePartitionCensus:
    """Total-accounting projection over archived House HTML bytes."""

    scanned_manifest_count: int
    parsed_manifest_count: int
    missing_manifest_count: int
    parse_failure_count: int
    exact_byte_map_count: int
    inexact_byte_map_count: int
    complete_partition_count: int
    complete_ledger_count: int
    total_raw_bytes: int
    total_decoded_chars: int
    total_visible_chars: int
    total_owned_visible_chars: int
    total_ignored_chars: int
    total_source_unit_count: int
    ignored_category_counts: tuple[tuple[str, int], ...]
    artifact_digests: tuple[tuple[str, str], ...]
    residuals: tuple[Residual, ...]
    scope_limit: int | None
    omitted_manifest_count: int

    @property
    def blocking_residuals(self) -> tuple[Residual, ...]:
        return tuple(item for item in self.residuals if item.blocking)

    @property
    def accounting_complete(self) -> bool:
        """Whether aggregate counters conserve every decoded character."""

        return (
            self.total_decoded_chars
            == self.total_visible_chars + self.total_ignored_chars
            and self.total_visible_chars == self.total_owned_visible_chars
            and self.total_ignored_chars
            == sum(count for _category, count in self.ignored_category_counts)
        )

    @property
    def complete(self) -> bool:
        """Whether the selected scope proves every M3 partition condition."""

        return (
            self.omitted_manifest_count == 0
            and self.missing_manifest_count == 0
            and self.parse_failure_count == 0
            and self.inexact_byte_map_count == 0
            and self.complete_partition_count == self.parsed_manifest_count
            and self.complete_ledger_count == self.parsed_manifest_count
            and self.accounting_complete
            and not self.blocking_residuals
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "scanned_manifest_count": self.scanned_manifest_count,
            "parsed_manifest_count": self.parsed_manifest_count,
            "missing_manifest_count": self.missing_manifest_count,
            "parse_failure_count": self.parse_failure_count,
            "exact_byte_map_count": self.exact_byte_map_count,
            "inexact_byte_map_count": self.inexact_byte_map_count,
            "complete_partition_count": self.complete_partition_count,
            "complete_ledger_count": self.complete_ledger_count,
            "total_raw_bytes": self.total_raw_bytes,
            "total_decoded_chars": self.total_decoded_chars,
            "total_visible_chars": self.total_visible_chars,
            "total_owned_visible_chars": self.total_owned_visible_chars,
            "total_ignored_chars": self.total_ignored_chars,
            "total_source_unit_count": self.total_source_unit_count,
            "accounting_complete": self.accounting_complete,
            "ignored_category_counts": {
                category: count for category, count in self.ignored_category_counts
            },
            "artifact_digests": {
                locator: digest for locator, digest in self.artifact_digests
            },
            "residuals": [
                {
                    "kind": item.kind,
                    "scope": item.scope,
                    "source_unit_id": item.source_unit_id,
                    "reason": item.reason,
                    "text": item.text,
                    "blocking": item.blocking,
                }
                for item in self.residuals
            ],
            "scope_limit": self.scope_limit,
            "omitted_manifest_count": self.omitted_manifest_count,
            "complete": self.complete,
        }


def build_japan_house_partition_census(
    archive: JapanArchiveReader,
    *,
    max_manifests: int | None = None,
) -> JPHousePartitionCensus:
    """Scan House HTML in stable locator order without mutating the archive.

    ``max_manifests`` is an explicit scope cap.  A capped run owns the selected
    artifacts but is never reported as corpus-complete, even if every selected
    manifestation is exact.
    """

    if max_manifests is not None and max_manifests <= 0:
        raise ValueError("max_manifests must be positive when supplied")

    locators = tuple(sorted(archive.locators(_HOUSE_TEXT_PATTERN)))
    selected = locators if max_manifests is None else locators[:max_manifests]
    residuals: list[Residual] = []
    ignored_counts: Counter[str] = Counter()
    digests: list[tuple[str, str]] = []
    parsed_count = 0
    missing_count = 0
    parse_failures = 0
    exact_count = 0
    inexact_count = 0
    complete_partition_count = 0
    complete_ledger_count = 0
    raw_bytes = 0
    decoded_chars = 0
    visible_chars = 0
    owned_visible_chars = 0
    ignored_chars = 0
    source_units = 0

    for locator in selected:
        raw = archive.get(locator)
        if raw is None:
            missing_count += 1
            residuals.append(
                Residual(
                    kind="japan_house_census_source_missing",
                    reason=(
                        "House text locator was listed but its immutable source "
                        "bytes were not readable"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=locator[:400],
                    blocking=True,
                )
            )
            continue
        try:
            manifestation = parse_house_manifestation(
                raw,
                locator=locator,
                artifact_id=locator,
            )
        except (UnicodeError, TypeError, ValueError) as exc:
            parse_failures += 1
            residuals.append(
                Residual(
                    kind="japan_house_census_parse_unresolved",
                    reason=(
                        "House manifestation could not be parsed by the canonical "
                        "source partitioner"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=f"{type(exc).__name__}: {exc}"[:400],
                    blocking=True,
                )
            )
            continue

        _account_manifestation(
            manifestation,
            residuals=residuals,
            ignored_counts=ignored_counts,
            digests=digests,
        )
        parsed_count += 1
        raw_bytes += len(raw)
        account = manifestation.partition_account
        # ``JPHouseManifestation.decoded_text`` is the visible projection;
        # the raw decoded source length is owned by its partition account.
        decoded_chars += account.raw_decoded_chars
        visible_chars += account.visible_chars
        owned_visible_chars += account.owned_visible_chars
        ignored_chars += account.ignored_source_chars
        source_units += len(manifestation.source_units)
        if manifestation.byte_char_map.exact:
            exact_count += 1
        else:
            inexact_count += 1
        if account.complete:
            complete_partition_count += 1
        if manifestation.span_ledger.complete:
            complete_ledger_count += 1

    return JPHousePartitionCensus(
        scanned_manifest_count=len(selected),
        parsed_manifest_count=parsed_count,
        missing_manifest_count=missing_count,
        parse_failure_count=parse_failures,
        exact_byte_map_count=exact_count,
        inexact_byte_map_count=inexact_count,
        complete_partition_count=complete_partition_count,
        complete_ledger_count=complete_ledger_count,
        total_raw_bytes=raw_bytes,
        total_decoded_chars=decoded_chars,
        total_visible_chars=visible_chars,
        total_owned_visible_chars=owned_visible_chars,
        total_ignored_chars=ignored_chars,
        total_source_unit_count=source_units,
        ignored_category_counts=tuple(sorted(ignored_counts.items())),
        artifact_digests=tuple(sorted(digests)),
        residuals=tuple(residuals),
        scope_limit=max_manifests,
        omitted_manifest_count=len(locators) - len(selected),
    )


def _account_manifestation(
    manifestation: JPHouseManifestation,
    *,
    residuals: list[Residual],
    ignored_counts: Counter[str],
    digests: list[tuple[str, str]],
) -> None:
    """Carry one manifestation's typed accounting into the corpus ledger."""

    digests.append((manifestation.locator, manifestation.digest))
    account = manifestation.partition_account
    ignored_counts.update(
        {
            "markup": account.ignored_markup_chars,
            "control": account.ignored_control_chars,
            "entity": account.ignored_entity_chars,
            "whitespace": account.ignored_whitespace_chars,
            "other": account.ignored_other_chars,
        }
    )
    residuals.extend(manifestation.residuals)
    if not manifestation.byte_char_map.exact:
        residuals.append(
            Residual(
                kind="japan_house_census_byte_map_inexact",
                reason=(
                    "House manifestation has no exact byte-to-character map; "
                    "its source spans cannot qualify M3"
                ),
                scope=manifestation.locator,
                source_unit_id=manifestation.locator,
                text=manifestation.digest,
                blocking=True,
            )
        )


__all__ = ["JPHousePartitionCensus", "build_japan_house_partition_census"]
