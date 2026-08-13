"""Source-manifestation and search-ledger carriers for Japanese edges."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from lawvm.japan.house_text import JPSourcePartitionAccount, JPSourceSpanLedger


SourceAttemptDisposition = Literal[
    "not_queried",
    "not_applicable",
    "publisher_not_found",
    "transport_failed",
    "malformed_response",
    "candidate_found",
    "admitted",
    "rejected",
]

_TERMINAL_SOURCE_ATTEMPT_DISPOSITIONS = frozenset(
    {
        "not_applicable",
        "publisher_not_found",
        "admitted",
        "rejected",
    }
)

CorrectionDisposition = Literal[
    "not_queried",
    "none_found",
    "candidate_found",
    "admitted",
    "rejected",
    "unresolved",
    "transport_failed",
]


@dataclass(frozen=True, slots=True)
class JPSourceCorrectionReceipt:
    """Typed outcome for the separate official-correction source lane."""

    lane: str
    query: str
    disposition: CorrectionDisposition
    locator: str = ""
    digest: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        for name in ("lane", "query"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPSourceCorrectionReceipt.{name} must be non-empty")
        if self.disposition not in {
            "not_queried",
            "none_found",
            "candidate_found",
            "admitted",
            "rejected",
            "unresolved",
            "transport_failed",
        }:
            raise ValueError(
                f"unknown correction disposition: {self.disposition!r}"
            )
        for name in ("locator", "digest", "detail"):
            if type(getattr(self, name)) is not str:
                raise TypeError(f"JPSourceCorrectionReceipt.{name} must be text")

    def as_dict(self) -> dict[str, str]:
        return {
            "lane": self.lane,
            "query": self.query,
            "disposition": self.disposition,
            "locator": self.locator,
            "digest": self.digest,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class JPSourceManifestation:
    role: str
    lane: str
    locator: str
    digest: str
    artifact_id: str
    source_unit_ids: tuple[str, ...] = ()
    partition_account: JPSourcePartitionAccount | None = None
    span_ledger: JPSourceSpanLedger | None = None
    admitted: bool = False
    rejection_reason: str = ""
    encoding: str = ""
    character_count: int = 0
    byte_map_exact: bool = False
    byte_map_boundary_count: int = 0
    span_ledger_complete: bool = False
    span_interval_count: int = 0
    subject_id: str = ""

    def __post_init__(self) -> None:
        for name in ("role", "lane", "locator", "digest", "artifact_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPSourceManifestation.{name} must be non-empty text")
        if type(self.subject_id) is not str:
            raise TypeError("JPSourceManifestation.subject_id must be text")
        object.__setattr__(self, "source_unit_ids", tuple(self.source_unit_ids))
        if not all(isinstance(item, str) and item for item in self.source_unit_ids):
            raise TypeError("JPSourceManifestation.source_unit_ids must contain text IDs")
        if self.partition_account is not None and not isinstance(
            self.partition_account, JPSourcePartitionAccount
        ):
            raise TypeError("JPSourceManifestation.partition_account must be typed")
        if self.span_ledger is not None and not isinstance(
            self.span_ledger, JPSourceSpanLedger
        ):
            raise TypeError("JPSourceManifestation.span_ledger must be typed")
        if type(self.character_count) is not int or self.character_count < 0:
            raise ValueError("JPSourceManifestation.character_count must be non-negative")
        if type(self.byte_map_exact) is not bool:
            raise TypeError("JPSourceManifestation.byte_map_exact must be boolean")
        if type(self.byte_map_boundary_count) is not int or self.byte_map_boundary_count < 0:
            raise ValueError(
                "JPSourceManifestation.byte_map_boundary_count must be non-negative"
            )
        if type(self.span_ledger_complete) is not bool:
            raise TypeError("JPSourceManifestation.span_ledger_complete must be boolean")
        if type(self.span_interval_count) is not int or self.span_interval_count < 0:
            raise ValueError(
                "JPSourceManifestation.span_interval_count must be non-negative"
            )

    def as_dict(self) -> dict[str, object]:
        return {
            "role": self.role,
            "lane": self.lane,
            "locator": self.locator,
            "digest": self.digest,
            "artifact_id": self.artifact_id,
            "source_unit_ids": list(self.source_unit_ids),
            "partition_account": (
                self.partition_account.as_dict()
                if self.partition_account is not None
                else None
            ),
            "span_ledger": (
                self.span_ledger.as_dict() if self.span_ledger is not None else None
            ),
            "admitted": self.admitted,
            "rejection_reason": self.rejection_reason,
            "encoding": self.encoding,
            "character_count": self.character_count,
            "byte_map_exact": self.byte_map_exact,
            "byte_map_boundary_count": self.byte_map_boundary_count,
            "span_ledger_complete": self.span_ledger_complete,
            "span_interval_count": self.span_interval_count,
            "subject_id": self.subject_id,
        }


@dataclass(frozen=True, slots=True)
class JPSourceSearchAttempt:
    lane: str
    query: str
    disposition: SourceAttemptDisposition
    locator: str = ""
    detail: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "lane": self.lane,
            "query": self.query,
            "disposition": self.disposition,
            "locator": self.locator,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class JPSourceSearchLedger:
    attempts: tuple[JPSourceSearchAttempt, ...] = ()
    terminal_disposition: str = ""
    source_profile: str = "egov_house_attachment_preview"
    declared_lanes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.terminal_disposition and not self.attempts:
            raise ValueError("a terminal source disposition requires search attempts")
        object.__setattr__(self, "attempts", tuple(self.attempts))
        object.__setattr__(self, "declared_lanes", tuple(self.declared_lanes))
        if not all(isinstance(item, JPSourceSearchAttempt) for item in self.attempts):
            raise TypeError("JPSourceSearchLedger.attempts must contain typed attempts")
        if any(
            type(item.lane) is not str or not item.lane.strip()
            for item in self.attempts
        ):
            raise ValueError("JPSourceSearchLedger.attempt lanes must be non-empty")
        if any(
            type(lane) is not str or not lane.strip()
            for lane in self.declared_lanes
        ):
            raise ValueError(
                "JPSourceSearchLedger.declared_lanes must contain non-empty text"
            )
        if len(set(self.declared_lanes)) != len(self.declared_lanes):
            raise ValueError("JPSourceSearchLedger.declared_lanes must be unique")
        if (
            self.terminal_disposition == "source_search_lanes_accounted"
            and self.unresolved_lanes
        ):
            raise ValueError(
                "source_search_lanes_accounted requires terminal receipts for "
                f"every declared lane: {self.unresolved_lanes!r}"
            )

    @property
    def undeclared_lanes(self) -> tuple[str, ...]:
        """Attempt lanes absent from the declared source profile.

        An undeclared attempt is retained evidence, not silently folded into
        the profile.  Callers that want a closed profile must explicitly add
        the lane to ``declared_lanes`` and provide its terminal disposition.
        """

        declared = set(self.declared_lanes)
        return tuple(sorted({item.lane for item in self.attempts if item.lane not in declared}))

    @property
    def unqueried_lanes(self) -> tuple[str, ...]:
        """Declared lanes with no non-``not_queried`` attempt yet.

        This is deliberately weaker than :attr:`complete`: a lane may have a
        ``candidate_found``, ``transport_failed`` or ``malformed_response``
        receipt and therefore be queried while still requiring adjudication.
        Use :attr:`unresolved_lanes` for the stronger closure gate.
        """

        by_lane = {
            lane: tuple(item for item in self.attempts if item.lane == lane)
            for lane in self.declared_lanes
        }
        return tuple(
            lane
            for lane in self.declared_lanes
            if not by_lane[lane]
            or not any(
                item.disposition != "not_queried" for item in by_lane[lane]
            )
        )

    @property
    def unresolved_lanes(self) -> tuple[str, ...]:
        """Declared lanes that have no terminal disposition yet.

        Candidate bytes are evidence, not authority.  A lane remains open
        until a candidate is explicitly admitted/rejected, the publisher is
        explicitly not found, or the lane is typed not applicable.  Transport
        and malformed responses remain open so a retry/adjudication cannot be
        mistaken for source-profile closure.
        """

        by_lane = {
            lane: tuple(item for item in self.attempts if item.lane == lane)
            for lane in self.declared_lanes
        }
        return tuple(
            lane
            for lane in self.declared_lanes
            if not by_lane[lane]
            or not any(
                item.disposition in _TERMINAL_SOURCE_ATTEMPT_DISPOSITIONS
                for item in by_lane[lane]
            )
        )

    @property
    def complete(self) -> bool:
        """Whether every declared lane has at least one terminal receipt."""

        if not self.declared_lanes:
            return False
        return (
            bool(self.declared_lanes)
            and not self.undeclared_lanes
            and not self.unresolved_lanes
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "attempts": [attempt.as_dict() for attempt in self.attempts],
            "terminal_disposition": self.terminal_disposition,
            "source_profile": self.source_profile,
            "declared_lanes": list(self.declared_lanes),
            "undeclared_lanes": list(self.undeclared_lanes),
            "unqueried_lanes": list(self.unqueried_lanes),
            "unresolved_lanes": list(self.unresolved_lanes),
            "closure_status": "complete" if self.complete else "incomplete",
            "complete": self.complete,
        }


@dataclass(frozen=True, slots=True)
class JPSourceBundle:
    edge_id: str
    manifestations: tuple[JPSourceManifestation, ...] = ()
    search: JPSourceSearchLedger = JPSourceSearchLedger()
    correction_count: int = 0
    attachment_count: int = 0
    correction_accounted: bool = False
    correction_receipts: tuple[JPSourceCorrectionReceipt, ...] = ()

    def __post_init__(self) -> None:
        if type(self.edge_id) is not str or not self.edge_id.strip():
            raise ValueError("JPSourceBundle.edge_id must be non-empty text")
        object.__setattr__(self, "manifestations", tuple(self.manifestations))
        object.__setattr__(self, "correction_receipts", tuple(self.correction_receipts))
        if not all(
            isinstance(item, JPSourceManifestation) for item in self.manifestations
        ):
            raise TypeError(
                "JPSourceBundle.manifestations must contain typed manifestations"
            )
        if not isinstance(self.search, JPSourceSearchLedger):
            raise TypeError("JPSourceBundle.search must be a search ledger")
        if not all(
            isinstance(item, JPSourceCorrectionReceipt)
            for item in self.correction_receipts
        ):
            raise TypeError(
                "JPSourceBundle.correction_receipts must contain typed receipts"
            )
        for field_name in ("correction_count", "attachment_count"):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"JPSourceBundle.{field_name} must be a non-negative integer"
                )
        if type(self.correction_accounted) is not bool:
            raise TypeError("JPSourceBundle.correction_accounted must be boolean")
        if self.correction_accounted and (
            not self.correction_receipts
            or any(
                item.disposition == "not_queried"
                for item in self.correction_receipts
            )
        ):
            raise ValueError(
                "correction_accounted requires non-not_queried correction receipts"
            )

    @property
    def duplicate_manifestation_keys(self) -> tuple[tuple[str, str, str], ...]:
        """Return duplicate source identities without silently collapsing them."""

        counts: dict[tuple[str, str, str], int] = {}
        for item in self.manifestations:
            key = (item.role, item.locator, item.digest)
            counts[key] = counts.get(key, 0) + 1
        return tuple(sorted(key for key, count in counts.items() if count > 1))

    @property
    def correction_status(self) -> str:
        if self.correction_accounted:
            return "accounted"
        if not self.correction_receipts or all(
            item.disposition == "not_queried" for item in self.correction_receipts
        ):
            return "not_queried"
        return "residuals_present"

    @property
    def replay_authorized(self) -> bool:
        """Source manifestations are evidence and never replay authority."""

        return False

    def as_dict(self) -> dict[str, object]:
        return {
            "edge_id": self.edge_id,
            "manifestations": [item.as_dict() for item in self.manifestations],
            "search": self.search.as_dict(),
            "correction_count": self.correction_count,
            "attachment_count": self.attachment_count,
            "correction_accounted": self.correction_accounted,
            "correction_status": self.correction_status,
            "correction_receipts": [
                item.as_dict() for item in self.correction_receipts
            ],
            "duplicate_manifestation_keys": [
                {
                    "role": role,
                    "locator": locator,
                    "digest": digest,
                }
                for role, locator, digest in self.duplicate_manifestation_keys
            ],
            "replay_authorized": self.replay_authorized,
        }


__all__ = [
    "CorrectionDisposition",
    "SourceAttemptDisposition",
    "JPSourceBundle",
    "JPSourceCorrectionReceipt",
    "JPSourceManifestation",
    "JPSourceSearchAttempt",
    "JPSourceSearchLedger",
]
