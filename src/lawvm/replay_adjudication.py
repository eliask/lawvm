"""Jurisdiction-facing adjudication projection models.

The core boundary exports canonical semantic contracts (bundle, finding, and
temporal models). These adjudication records are frontend-facing projection
models for replay summaries and should stay outside core.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Mapping

from lawvm.core.frozen_values import freeze_mapping


class OracleCommensurabilityStatus(StrEnum):
    """Closed benchmark disposition for one replay/oracle pairing."""

    EXACT_COMMENSURATE = "EXACT_COMMENSURATE"
    SV_ORACLE_OLDER = "SV_ORACLE_OLDER"
    SV_ORACLE_NEWER = "SV_ORACLE_NEWER"
    KEEPER_VERSION_SKEW = "KEEPER_VERSION_SKEW"
    NO_COMMENSURATE_ORACLE = "NO_COMMENSURATE_ORACLE"


@dataclass(frozen=True, slots=True)
class OracleCommensurability:
    """Typed checkpoint binding used by language-specific benchmark lanes.

    The carrier is evidence/adjudication metadata.  It never authorizes replay;
    it records the exact work/language/checkpoint and why a score is or is not
    billable.  Empty optional fields are deliberate for the explicit
    ``NO_COMMENSURATE_ORACLE`` case and must not be filled with guesses.
    """

    work_id: str
    language: str
    legal_as_of: str
    effect_event_id: str
    source_account_head: str
    included_amendment_root: str
    observed_manifestation_id: str
    keeper_version_tag: str
    keeper_date_consolidated: str
    pairing_policy: str
    status: OracleCommensurabilityStatus
    reason: str = ""

    def __post_init__(self) -> None:
        for field_name, value in (
            ("work_id", self.work_id),
            ("language", self.language),
            ("legal_as_of", self.legal_as_of),
            ("effect_event_id", self.effect_event_id),
            ("source_account_head", self.source_account_head),
            ("included_amendment_root", self.included_amendment_root),
            ("observed_manifestation_id", self.observed_manifestation_id),
            ("keeper_version_tag", self.keeper_version_tag),
            ("keeper_date_consolidated", self.keeper_date_consolidated),
            ("pairing_policy", self.pairing_policy),
            ("reason", self.reason),
        ):
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
        if type(self.status) is not OracleCommensurabilityStatus:
            raise TypeError("status must be OracleCommensurabilityStatus")
        if len(self.reason) > 400:
            raise ValueError("reason must be at most 400 characters")

    def to_dict(self) -> dict[str, str]:
        return {
            "work_id": self.work_id,
            "language": self.language,
            "legal_as_of": self.legal_as_of,
            "effect_event_id": self.effect_event_id,
            "source_account_head": self.source_account_head,
            "included_amendment_root": self.included_amendment_root,
            "observed_manifestation_id": self.observed_manifestation_id,
            "keeper_version_tag": self.keeper_version_tag,
            "keeper_date_consolidated": self.keeper_date_consolidated,
            "pairing_policy": self.pairing_policy,
            "status": self.status.value,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class SourceAdjudication:
    """Typed source/oracle comparison summary emitted by a replay frontend."""

    statute_id: str
    replay_mode: str
    cutoff_date: str = ""
    oracle_version_amendment_id: str = ""
    oracle_suspect: str = ""
    html_noncommensurable_reason: str = ""
    lineage: tuple[Mapping[str, Any], ...] = ()
    commensurability: OracleCommensurability | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "lineage",
            tuple(freeze_mapping(row) for row in self.lineage),
        )
        if self.commensurability is not None and type(
            self.commensurability
        ) is not OracleCommensurability:
            raise TypeError("commensurability must be OracleCommensurability")


@dataclass(frozen=True)
class CompileAdjudication:
    """Interop adjudication record for frontend replay surfaces.

    ``blocking`` and ``phase`` are enforcement-significant and must be supplied
    by the emitting frontend. They are intentionally non-defaulting: the
    emitter knows whether a finding blocks and which phase produced it. Reading
    them from the untyped ``detail`` payload with a permissive default would
    let an emitter that forgot to classify a finding silently inherit
    ``blocking=True`` / a substring-guessed phase, which is the boundary leak
    this carrier closes.
    """

    kind: str
    message: str
    source_statute: str
    blocking: bool
    phase: str
    op_id: str = ""
    detail: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("kind", self.kind),
            ("message", self.message),
            ("source_statute", self.source_statute),
            ("phase", self.phase),
            ("op_id", self.op_id),
        ):
            if type(value) is not str:
                raise TypeError(f"CompileAdjudication.{field_name} must be text")
        if not isinstance(self.blocking, bool):
            raise TypeError(
                f"CompileAdjudication.blocking must be a bool, got {type(self.blocking)!r}"
            )
        if not self.phase:
            raise ValueError("CompileAdjudication requires a non-empty phase")
        if not isinstance(self.detail, Mapping):
            raise TypeError("CompileAdjudication.detail must be a mapping")
        if any(type(key) is not str for key in self.detail):
            raise TypeError("CompileAdjudication.detail keys must be text")
        object.__setattr__(self, "detail", freeze_mapping(self.detail))


__all__ = [
    "OracleCommensurabilityStatus",
    "OracleCommensurability",
    "SourceAdjudication",
    "CompileAdjudication",
]
