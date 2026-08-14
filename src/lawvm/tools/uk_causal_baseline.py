"""Typed run manifest for the UK source-first causal baseline.

The historical UK broad baseline is a score/projection tool.  This module is
the smaller evidence waist required by the reconciled UK plan: it records the
named replay regime, comparison schema, resource witness, and one complete
``UKDivergenceAccount`` per requested statute.  It never computes a score and
never promotes a comparison result to legal-state authority.

An account with an omitted legal-state coordinate is still useful diagnostic
evidence, but the run remains explicitly blocked from assurance.  This is
intentional: a missing coordinate must not be turned into a guessed ``current``
or ``today`` state merely to make a baseline appear clean.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
import hashlib
import json
from pathlib import Path

from lawvm.tools.uk_divergence_account import (
    UKDivergenceAccount,
    UKDivergenceSourceStatus,
    UKDivergenceTerminal,
)
from lawvm.tools.uk_replay_regime import UKReplayLane, UKReplayRegime
from lawvm.tools.uk_structural_comparison_v2 import UKComparisonProfile


UK_CAUSAL_BASELINE_RULE_ID = "uk_causal_baseline.source_first_account_v1"
UK_CAUSAL_BASELINE_SCHEMA = "lawvm.uk_causal_baseline.v1"


class UKCausalBaselineEntryStatus(StrEnum):
    """Terminal status for one requested statute in a run."""

    ACCOUNTED = "accounted"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class UKBaselineResourceWitness:
    """Read-only resource identity captured by a baseline run."""

    locator: str
    resolved_locator: str
    size_bytes: int
    modified_ns: int

    def __post_init__(self) -> None:
        if not self.locator.strip() or not self.resolved_locator.strip():
            raise ValueError("baseline resource witness requires locators")
        if self.size_bytes < 0 or self.modified_ns < 0:
            raise ValueError("baseline resource witness metadata must be non-negative")

    @classmethod
    def from_path(cls, path: Path) -> "UKBaselineResourceWitness":
        """Capture an archive path without reading or mutating its contents."""

        resolved = path.resolve(strict=True)
        resolved_stat = resolved.stat()
        return cls(
            locator=str(path),
            resolved_locator=str(resolved),
            size_bytes=resolved_stat.st_size,
            modified_ns=resolved_stat.st_mtime_ns,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "locator": self.locator,
            "resolved_locator": self.resolved_locator,
            "size_bytes": self.size_bytes,
            "modified_ns": self.modified_ns,
        }


@dataclass(frozen=True, slots=True)
class UKCausalBaselineEntry:
    """One statute's account or an explicitly conserved collection error."""

    statute_id: str
    status: UKCausalBaselineEntryStatus
    account: UKDivergenceAccount | None = None
    error: str = ""
    review_output_sha256: str = ""

    def __post_init__(self) -> None:
        if not self.statute_id.strip():
            raise ValueError("baseline entry requires statute_id")
        if type(self.status) is not UKCausalBaselineEntryStatus:
            raise TypeError("baseline entry status must be UKCausalBaselineEntryStatus")
        if self.account is not None and self.account.statute_id != self.statute_id:
            raise ValueError("baseline entry/account statute ids must agree")
        if self.status is UKCausalBaselineEntryStatus.ACCOUNTED:
            if self.account is None:
                raise ValueError("accounted baseline entry requires an account")
            if self.error:
                raise ValueError("accounted baseline entry must not carry an error")
        elif self.status is UKCausalBaselineEntryStatus.ERROR:
            if self.account is not None:
                raise ValueError("error baseline entry must not carry an account")
            if not self.error.strip():
                raise ValueError("error baseline entry requires a bounded error")
        if self.review_output_sha256 and (
            len(self.review_output_sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.review_output_sha256)
        ):
            raise ValueError("review_output_sha256 must be lowercase SHA-256")

    @property
    def assurance_blockers(self) -> tuple[str, ...]:
        """Return stable blockers; an empty tuple is not a clean claim by itself."""

        if self.status is UKCausalBaselineEntryStatus.ERROR:
            return ("entry_error",)
        if self.account is None:  # defensive; construction forbids this
            return ("account_missing",)
        account = self.account
        blockers: list[str] = []
        if not account.accounting_complete:
            blockers.append("accounting_partition_incomplete")
        if not account.comparable:
            blockers.append("coordinate_noncommensurate")
        if not account.effect_account_complete:
            blockers.append("effect_account_incomplete")
        if not account.effect_coordinate_complete:
            blockers.append("effect_coordinate_incomplete")
        if account.source.status is not UKDivergenceSourceStatus.PARSED_NONEMPTY:
            blockers.append(f"source_status:{account.source.status.value}")
        if any(
            row.terminal is UKDivergenceTerminal.COMPARISON_IDENTITY_COLLISION
            for row in account.rows
        ):
            blockers.append("comparison_identity_collision")
        return tuple(dict.fromkeys(blockers))

    def to_dict(self) -> dict[str, object]:
        return {
            "statute_id": self.statute_id,
            "status": self.status.value,
            "error": self.error,
            "review_output_sha256": self.review_output_sha256,
            "assurance_blockers": list(self.assurance_blockers),
            "account": self.account.to_dict() if self.account is not None else None,
        }


@dataclass(frozen=True, slots=True)
class UKCausalBaselineRun:
    """Content-addressed manifest for a source-first comparison run."""

    regime: UKReplayRegime
    comparison_version: str
    comparison_profile: UKComparisonProfile
    resource: UKBaselineResourceWitness
    statute_ids: tuple[str, ...]
    entries: tuple[UKCausalBaselineEntry, ...]
    command_line: str = ""
    git_commit: str = ""
    generated_at: str = ""
    run_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.regime) is not UKReplayRegime:
            raise TypeError("baseline regime must be UKReplayRegime")
        if self.comparison_version != "v2":
            raise ValueError("causal baseline requires comparison version v2")
        if type(self.comparison_profile) is not UKComparisonProfile:
            raise TypeError("baseline comparison_profile must be UKComparisonProfile")
        if self.comparison_profile is not UKComparisonProfile.EXACT:
            raise ValueError("causal baseline must use the exact comparison profile")
        statute_ids = tuple(self.statute_ids)
        if not statute_ids or any(not statute_id.strip() for statute_id in statute_ids):
            raise ValueError("causal baseline requires non-empty statute ids")
        if len(set(statute_ids)) != len(statute_ids):
            raise ValueError("causal baseline statute ids must be unique")
        entries = tuple(sorted(self.entries, key=lambda entry: entry.statute_id))
        if tuple(entry.statute_id for entry in entries) != tuple(sorted(statute_ids)):
            raise ValueError("baseline entries must account for exactly the requested statutes")
        object.__setattr__(self, "statute_ids", tuple(sorted(statute_ids)))
        object.__setattr__(self, "entries", entries)
        object.__setattr__(self, "run_root", f"sha256:{self._compute_root()}")

    @property
    def assurance_blockers(self) -> tuple[str, ...]:
        """Return all named reasons this run cannot enter assurance."""

        blockers: list[str] = []
        if self.regime.lane is not UKReplayLane.SOURCE_FIRST:
            blockers.append(f"replay_lane:{self.regime.lane.value}")
        for entry in self.entries:
            blockers.extend(
                f"{entry.statute_id}:{reason}"
                for reason in entry.assurance_blockers
            )
        return tuple(dict.fromkeys(blockers))

    @property
    def assurance_eligible(self) -> bool:
        """Whether all independent gates permit an assurance comparison."""

        return self.regime.assurance_eligible and not self.assurance_blockers

    @property
    def account_roots(self) -> tuple[str, ...]:
        return tuple(
            entry.account.account_root
            for entry in self.entries
            if entry.account is not None
        )

    def _payload(self) -> dict[str, object]:
        return {
            "schema": UK_CAUSAL_BASELINE_SCHEMA,
            "rule_id": UK_CAUSAL_BASELINE_RULE_ID,
            "regime": self.regime.to_dict(),
            "comparison_version": self.comparison_version,
            "comparison_profile": self.comparison_profile.value,
            "resource": self.resource.to_dict(),
            "statute_ids": list(self.statute_ids),
            "entries": [entry.to_dict() for entry in self.entries],
            "command_line": self.command_line,
            "git_commit": self.git_commit,
            "generated_at": self.generated_at,
        }

    def _compute_root(self) -> str:
        encoded = json.dumps(
            self._payload(), sort_keys=True, separators=(",", ":"), default=str
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def to_dict(self) -> dict[str, object]:
        payload = self._payload()
        payload.update(
            {
                "run_root": self.run_root,
                "assurance_eligible": self.assurance_eligible,
                "assurance_blockers": list(self.assurance_blockers),
                "account_roots": list(self.account_roots),
            }
        )
        return payload


def build_uk_causal_baseline_run(
    *,
    statute_ids: Sequence[str],
    entries: Sequence[UKCausalBaselineEntry],
    resource: UKBaselineResourceWitness,
    regime: UKReplayRegime | None = None,
    command_line: str = "",
    git_commit: str = "",
    generated_at: str = "",
) -> UKCausalBaselineRun:
    """Build a v2 exact-profile run manifest from already-owned accounts."""

    return UKCausalBaselineRun(
        regime=UKReplayRegime.source_first() if regime is None else regime,
        comparison_version="v2",
        comparison_profile=UKComparisonProfile.EXACT,
        resource=resource,
        statute_ids=tuple(statute_ids),
        entries=tuple(entries),
        command_line=command_line,
        git_commit=git_commit,
        generated_at=generated_at,
    )


__all__ = [
    "UKBaselineResourceWitness",
    "UKCausalBaselineEntry",
    "UKCausalBaselineEntryStatus",
    "UKCausalBaselineRun",
    "UK_CAUSAL_BASELINE_RULE_ID",
    "UK_CAUSAL_BASELINE_SCHEMA",
    "build_uk_causal_baseline_run",
]
