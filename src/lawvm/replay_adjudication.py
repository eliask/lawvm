"""Jurisdiction-facing adjudication projection models.

The core boundary exports canonical semantic contracts (bundle, finding, and
temporal models). These adjudication records are frontend-facing projection
models for replay summaries and should stay outside core.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import re
from typing import Any
from collections.abc import Mapping

from lawvm.core.frozen_values import freeze_mapping


class OracleCommensurabilityStatus(StrEnum):
    """Closed benchmark disposition for one replay/oracle pairing."""

    EXACT_COMMENSURATE = "EXACT_COMMENSURATE"
    SV_ORACLE_OLDER = "SV_ORACLE_OLDER"
    SV_ORACLE_NEWER = "SV_ORACLE_NEWER"
    KEEPER_VERSION_SKEW = "KEEPER_VERSION_SKEW"
    NO_COMMENSURATE_ORACLE = "NO_COMMENSURATE_ORACLE"


class OracleCheckpointCoverage(StrEnum):
    """Selection-account state carried by a checkpoint proof."""

    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    UNRESOLVED = "unresolved"


class OracleCheckpointGap(StrEnum):
    """Typed reasons an otherwise identified checkpoint is not complete.

    These are evidence-plane facts.  They do not authorize replay or alter
    amendment selection; they let an adjudicator distinguish a known newer
    source account from an entirely unproved checkpoint.
    """

    SELECTED_EFFECT_AFTER_CUTOFF = "selected_effect_after_cutoff"
    SELECTED_EFFECT_QUALIFICATION_UNRESOLVED = (
        "selected_effect_qualification_unresolved"
    )


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class OracleCheckpointProof:
    """Proof-bearing identity for one replay/oracle checkpoint pairing.

    This is an evidence carrier, not an execution capability.  A proof is
    exact only when the selection account is complete, both manifestations are
    content-addressed, and every declared checkpoint identity field agrees.
    """

    proof_id: str
    rule_id: str
    work_id: str
    language: str
    legal_as_of: str
    effect_event_id: str
    source_account_head: str
    included_amendment_root: str
    observed_manifestation_id: str
    observed_manifestation_digest: str
    keeper_version_tag: str
    keeper_date_consolidated: str
    pairing_policy: str
    replay_account_digest: str
    selection_account_digest: str
    coverage: OracleCheckpointCoverage
    evidence_refs: tuple[str, ...] = ()
    gap_reasons: tuple[OracleCheckpointGap, ...] = ()
    selection_residual_digest: str = ""
    nonblocking_selection_residual_count: int = 0
    blocking_selection_residual_count: int = 0

    def __post_init__(self) -> None:
        for field_name in (
            "proof_id",
            "rule_id",
            "work_id",
            "language",
            "legal_as_of",
            "effect_event_id",
            "source_account_head",
            "included_amendment_root",
            "observed_manifestation_id",
            "observed_manifestation_digest",
            "keeper_version_tag",
            "keeper_date_consolidated",
            "pairing_policy",
            "replay_account_digest",
            "selection_account_digest",
        ):
            value = getattr(self, field_name)
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
            if field_name not in {
                "observed_manifestation_digest",
                "replay_account_digest",
                "selection_account_digest",
            } and not value.strip():
                raise ValueError(f"{field_name} must be non-empty")
        for field_name in (
            "observed_manifestation_digest",
            "replay_account_digest",
            "selection_account_digest",
        ):
            value = getattr(self, field_name)
            if not _SHA256_RE.fullmatch(value):
                raise ValueError(f"{field_name} must be a lowercase SHA-256 digest")
        if type(self.coverage) is not OracleCheckpointCoverage:
            raise TypeError("coverage must be OracleCheckpointCoverage")
        if type(self.evidence_refs) is not tuple or any(
            type(ref) is not str or not ref.strip() for ref in self.evidence_refs
        ):
            raise TypeError("evidence_refs must be a tuple of non-empty strings")
        if not self.evidence_refs:
            raise ValueError("checkpoint proof requires at least one evidence reference")
        if type(self.gap_reasons) is not tuple or any(
            type(reason) is not OracleCheckpointGap for reason in self.gap_reasons
        ):
            raise TypeError("gap_reasons must be a tuple of typed checkpoint gaps")
        if len(set(self.gap_reasons)) != len(self.gap_reasons):
            raise ValueError("checkpoint gap reasons must be unique")
        if (
            self.gap_reasons
            and self.coverage is OracleCheckpointCoverage.COMPLETE
        ):
            raise ValueError(
                "a complete checkpoint proof cannot carry gap reasons"
            )
        if type(self.selection_residual_digest) is not str:
            raise TypeError("selection_residual_digest must be text")
        if self.selection_residual_digest and not _SHA256_RE.fullmatch(
            self.selection_residual_digest
        ):
            raise ValueError(
                "selection_residual_digest must be a lowercase SHA-256 digest"
            )
        for field_name in (
            "nonblocking_selection_residual_count",
            "blocking_selection_residual_count",
        ):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if (
            self.nonblocking_selection_residual_count
            + self.blocking_selection_residual_count
            > 0
            and not self.selection_residual_digest
        ):
            raise ValueError(
                "selection residual counts require a selection_residual_digest"
            )

    def binds(
        self,
        *,
        work_id: str,
        language: str,
        legal_as_of: str,
        effect_event_id: str,
        source_account_head: str,
        included_amendment_root: str,
        observed_manifestation_id: str,
        keeper_version_tag: str,
        keeper_date_consolidated: str,
        pairing_policy: str,
    ) -> bool:
        """Return whether this proof binds the declared checkpoint exactly."""

        return self.coverage is OracleCheckpointCoverage.COMPLETE and all(
            actual == expected
            for actual, expected in (
                (self.work_id, work_id),
                (self.language, language),
                (self.legal_as_of, legal_as_of),
                (self.effect_event_id, effect_event_id),
                (self.source_account_head, source_account_head),
                (self.included_amendment_root, included_amendment_root),
                (self.observed_manifestation_id, observed_manifestation_id),
                (self.keeper_version_tag, keeper_version_tag),
                (self.keeper_date_consolidated, keeper_date_consolidated),
                (self.pairing_policy, pairing_policy),
            )
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "proof_id": self.proof_id,
            "rule_id": self.rule_id,
            "work_id": self.work_id,
            "language": self.language,
            "legal_as_of": self.legal_as_of,
            "effect_event_id": self.effect_event_id,
            "source_account_head": self.source_account_head,
            "included_amendment_root": self.included_amendment_root,
            "observed_manifestation_id": self.observed_manifestation_id,
            "observed_manifestation_digest": self.observed_manifestation_digest,
            "keeper_version_tag": self.keeper_version_tag,
            "keeper_date_consolidated": self.keeper_date_consolidated,
            "pairing_policy": self.pairing_policy,
            "replay_account_digest": self.replay_account_digest,
            "selection_account_digest": self.selection_account_digest,
            "coverage": self.coverage.value,
            "evidence_refs": list(self.evidence_refs),
            "gap_reasons": [reason.value for reason in self.gap_reasons],
            "selection_residual_digest": self.selection_residual_digest,
            "nonblocking_selection_residual_count": (
                self.nonblocking_selection_residual_count
            ),
            "blocking_selection_residual_count": (
                self.blocking_selection_residual_count
            ),
        }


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
    checkpoint_proof: OracleCheckpointProof | None = None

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
        if self.checkpoint_proof is not None and type(
            self.checkpoint_proof
        ) is not OracleCheckpointProof:
            raise TypeError("checkpoint_proof must be OracleCheckpointProof or None")
        if self.status is OracleCommensurabilityStatus.EXACT_COMMENSURATE:
            if self.checkpoint_proof is None:
                raise ValueError(
                    "EXACT_COMMENSURATE requires a typed checkpoint proof"
                )
            if not self.checkpoint_proof.binds(
                work_id=self.work_id,
                language=self.language,
                legal_as_of=self.legal_as_of,
                effect_event_id=self.effect_event_id,
                source_account_head=self.source_account_head,
                included_amendment_root=self.included_amendment_root,
                observed_manifestation_id=self.observed_manifestation_id,
                keeper_version_tag=self.keeper_version_tag,
                keeper_date_consolidated=self.keeper_date_consolidated,
                pairing_policy=self.pairing_policy,
            ):
                raise ValueError(
                    "EXACT_COMMENSURATE checkpoint proof does not bind declared identity"
                )

    def to_dict(self) -> dict[str, object]:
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
            "checkpoint_proof": (
                self.checkpoint_proof.to_dict()
                if self.checkpoint_proof is not None
                else None
            ),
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
    "OracleCheckpointCoverage",
    "OracleCheckpointGap",
    "OracleCheckpointProof",
    "OracleCommensurability",
    "SourceAdjudication",
    "CompileAdjudication",
]
