"""Lifecycle ratchet for frontend compatibility-coalescence manifests.

Concrete manifests stay with their frontend production-path tests.  This
module owns only the test-path accounting rule shared by those tests: every
declared retained/coalesced lane pair must have exactly one positive production
witness, and every observed pair must still be declared.  A deleted lane
therefore leaves a dead manifest entry instead of a silently durable
compatibility authorization.
"""

from dataclasses import dataclass

import pytest


FRONTEND_COMPATIBILITY_MANIFEST_REACHABILITY_RULE_ID = (
    "frontend.compatibility_manifest.lane_reachability.v1"
)


def _require_nonempty_exact_text(value: str, *, field_name: str) -> None:
    if type(value) is not str or not value.strip():
        raise TypeError(f"{field_name} must be exact non-empty text")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompatibilityLane:
    """One named duplicate-emitting frontend lane."""

    owner_symbol: str
    lane_id: str

    def __post_init__(self) -> None:
        _require_nonempty_exact_text(
            self.owner_symbol,
            field_name="CompatibilityLane.owner_symbol",
        )
        _require_nonempty_exact_text(
            self.lane_id,
            field_name="CompatibilityLane.lane_id",
        )

    @property
    def diagnostic_key(self) -> str:
        return f"{self.owner_symbol}#{self.lane_id}"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompatibilityManifestEntry:
    """One exact compatibility pair whose lanes must both remain reachable."""

    manifest_name: str
    subject: str
    retained_lane: CompatibilityLane
    coalesced_lane: CompatibilityLane

    def __post_init__(self) -> None:
        _require_nonempty_exact_text(
            self.manifest_name,
            field_name="CompatibilityManifestEntry.manifest_name",
        )
        _require_nonempty_exact_text(
            self.subject,
            field_name="CompatibilityManifestEntry.subject",
        )
        if type(self.retained_lane) is not CompatibilityLane:
            raise TypeError(
                "CompatibilityManifestEntry.retained_lane must be exact"
            )
        if type(self.coalesced_lane) is not CompatibilityLane:
            raise TypeError(
                "CompatibilityManifestEntry.coalesced_lane must be exact"
            )
        if self.retained_lane == self.coalesced_lane:
            raise ValueError(
                "a compatibility manifest entry must name two distinct lanes"
            )

    @property
    def diagnostic_key(self) -> str:
        return (
            f"{self.manifest_name}:{self.subject}:"
            f"retained={self.retained_lane.diagnostic_key}:"
            f"coalesced={self.coalesced_lane.diagnostic_key}"
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompatibilityManifestReachabilityWitness:
    """Positive production-path evidence for one exact manifest entry."""

    manifest_name: str
    subject: str
    retained_lane: CompatibilityLane
    coalesced_lane: CompatibilityLane
    production_path: str

    def __post_init__(self) -> None:
        _require_nonempty_exact_text(
            self.manifest_name,
            field_name=(
                "CompatibilityManifestReachabilityWitness.manifest_name"
            ),
        )
        _require_nonempty_exact_text(
            self.subject,
            field_name="CompatibilityManifestReachabilityWitness.subject",
        )
        if type(self.retained_lane) is not CompatibilityLane:
            raise TypeError(
                "CompatibilityManifestReachabilityWitness.retained_lane "
                "must be exact"
            )
        if type(self.coalesced_lane) is not CompatibilityLane:
            raise TypeError(
                "CompatibilityManifestReachabilityWitness.coalesced_lane "
                "must be exact"
            )
        _require_nonempty_exact_text(
            self.production_path,
            field_name=(
                "CompatibilityManifestReachabilityWitness.production_path"
            ),
        )

    def manifest_entry(self) -> CompatibilityManifestEntry:
        return CompatibilityManifestEntry(
            manifest_name=self.manifest_name,
            subject=self.subject,
            retained_lane=self.retained_lane,
            coalesced_lane=self.coalesced_lane,
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompatibilityManifestReachabilityReport:
    """Total difference between declared entries and production witnesses."""

    dead_entries: tuple[CompatibilityManifestEntry, ...]
    unmanifested_entries: tuple[CompatibilityManifestEntry, ...]
    duplicate_manifest_entries: tuple[CompatibilityManifestEntry, ...]
    duplicate_witness_entries: tuple[CompatibilityManifestEntry, ...]

    @property
    def is_complete(self) -> bool:
        return not (
            self.dead_entries
            or self.unmanifested_entries
            or self.duplicate_manifest_entries
            or self.duplicate_witness_entries
        )

    def diagnostic(self) -> str:
        populations = (
            ("dead manifest entries", self.dead_entries),
            ("unmanifested production witnesses", self.unmanifested_entries),
            ("duplicate manifest entries", self.duplicate_manifest_entries),
            ("duplicate production witnesses", self.duplicate_witness_entries),
        )
        lines = [FRONTEND_COMPATIBILITY_MANIFEST_REACHABILITY_RULE_ID]
        for label, entries in populations:
            if entries:
                lines.append(f"{label}:")
                lines.extend(f"  {entry.diagnostic_key}" for entry in entries)
        return "\n".join(lines)


class CompatibilityManifestReachabilityError(AssertionError):
    """A concrete compatibility manifest disagrees with its live lanes."""

    def __init__(self, report: CompatibilityManifestReachabilityReport) -> None:
        if type(report) is not CompatibilityManifestReachabilityReport:
            raise TypeError("reachability error report must be exact")
        self.report = report
        super().__init__(report.diagnostic())


def _duplicate_entries(
    entries: tuple[CompatibilityManifestEntry, ...],
) -> tuple[CompatibilityManifestEntry, ...]:
    counts: dict[CompatibilityManifestEntry, int] = {}
    for entry in entries:
        counts[entry] = counts.get(entry, 0) + 1
    return tuple(
        sorted(
            (entry for entry, count in counts.items() if count > 1),
            key=lambda entry: entry.diagnostic_key,
        )
    )


def audit_compatibility_manifest_reachability(
    manifest_entries: tuple[CompatibilityManifestEntry, ...],
    witnesses: tuple[CompatibilityManifestReachabilityWitness, ...],
) -> CompatibilityManifestReachabilityReport:
    """Compare exact declared pairs with independently observed live pairs."""

    if type(manifest_entries) is not tuple or any(
        type(entry) is not CompatibilityManifestEntry
        for entry in manifest_entries
    ):
        raise TypeError("manifest_entries must be an exact typed tuple")
    if type(witnesses) is not tuple or any(
        type(witness) is not CompatibilityManifestReachabilityWitness
        for witness in witnesses
    ):
        raise TypeError("witnesses must be an exact typed tuple")

    witnessed_entries = tuple(witness.manifest_entry() for witness in witnesses)
    manifest_population = frozenset(manifest_entries)
    witnessed_population = frozenset(witnessed_entries)
    return CompatibilityManifestReachabilityReport(
        dead_entries=tuple(
            sorted(
                manifest_population - witnessed_population,
                key=lambda entry: entry.diagnostic_key,
            )
        ),
        unmanifested_entries=tuple(
            sorted(
                witnessed_population - manifest_population,
                key=lambda entry: entry.diagnostic_key,
            )
        ),
        duplicate_manifest_entries=_duplicate_entries(manifest_entries),
        duplicate_witness_entries=_duplicate_entries(witnessed_entries),
    )


def require_compatibility_manifest_reachability(
    manifest_entries: tuple[CompatibilityManifestEntry, ...],
    witnesses: tuple[CompatibilityManifestReachabilityWitness, ...],
) -> CompatibilityManifestReachabilityReport:
    """Fail the production test path on dead, new, or repeated entries."""

    report = audit_compatibility_manifest_reachability(
        manifest_entries,
        witnesses,
    )
    if not report.is_complete:
        raise CompatibilityManifestReachabilityError(report)
    return report


def test_dead_compatibility_manifest_entry_is_reported_by_reachability_ratchet() -> None:
    """Guard liveness: one deliberately unwitnessed entry reaches the ratchet."""

    retained = CompatibilityLane(
        owner_symbol="lawvm.example.frontend::emit_retained",
        lane_id="retained-lane",
    )
    live_coalesced = CompatibilityLane(
        owner_symbol="lawvm.example.frontend::emit_duplicate",
        lane_id="live-duplicate-lane",
    )
    deleted_coalesced = CompatibilityLane(
        owner_symbol="lawvm.example.frontend::emit_deleted_duplicate",
        lane_id="deleted-duplicate-lane",
    )
    live_entry = CompatibilityManifestEntry(
        manifest_name="synthetic_frontend_manifest",
        subject="live-subject",
        retained_lane=retained,
        coalesced_lane=live_coalesced,
    )
    dead_entry = CompatibilityManifestEntry(
        manifest_name="synthetic_frontend_manifest",
        subject="dead-subject",
        retained_lane=retained,
        coalesced_lane=deleted_coalesced,
    )
    live_witness = CompatibilityManifestReachabilityWitness(
        manifest_name=live_entry.manifest_name,
        subject=live_entry.subject,
        retained_lane=retained,
        coalesced_lane=live_coalesced,
        production_path="synthetic_frontend_compile",
    )

    with pytest.raises(CompatibilityManifestReachabilityError) as raised:
        require_compatibility_manifest_reachability(
            (live_entry, dead_entry),
            (live_witness,),
        )

    assert raised.value.report.dead_entries == (dead_entry,)
    assert raised.value.report.unmanifested_entries == ()
    assert FRONTEND_COMPATIBILITY_MANIFEST_REACHABILITY_RULE_ID in str(
        raised.value
    )
    assert deleted_coalesced.lane_id in str(raised.value)
