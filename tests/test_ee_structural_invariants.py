"""EE structural-invariant smoke tests.

Pin EE's replayed tree structure against the shared
``lawvm.core.invariant_detectors`` for the full detector set
(``duplicate_label``, ``text_duplication``, ``flattened_sublist_family``,
``sort_order``, ``mixed_hierarchy``, ``illegal_edge``, ``all_tree``).
Drives a known-clean EE statute (verified at zero open divergences against
the RT consolidated oracle) through the full ``replay_ee_to_pit``
production path and asserts the materialized body has zero violations on
each detector.

A broad corpus sweep (30 EE replayable pairs, 2026-06-26) confirmed
``illegal_edge`` and ``all_tree`` are zero-violation on EE — no
jurisdiction-specific edge rules are needed. (The original baseline
smoke reported 25 ``illegal_edge`` violations on the curriculum statute;
that turned out to be a transient pre-fix tree state.) The full
detector set is now CI-enforced.

Pinning these detectors turns any future structural regression in EE (a
duplicate-label collision, an out-of-order sibling, a flattened sublist,
a duplicated text block, a mixed hierarchy, or an illegal parentchild
edge) into a CI failure rather than a silent observation.

Pinned corpus: 130042020016 → 120092023003 (Sekretäri- ja kontoritöö
erialade riiklikppekava) at 2023-09-23. Verified zero open divergences
against the RT consolidated oracle.
"""
import hashlib
from typing import TYPE_CHECKING, cast

import pytest

from lawvm.core.invariant_detectors import run_invariant_detector_messages
from lawvm.core.timeline_occurrence import (
    _closed_address_projection_value,
    _full_provision_version_projection,
)
from lawvm.estonia.fetch import open_rt_archive
from lawvm.estonia.replay import replay_ee_to_pit, EEPitResult
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from tests.test_frontend_compatibility_manifest_liveness import (
    CompatibilityLane,
    CompatibilityManifestEntry,
    CompatibilityManifestReachabilityWitness,
    require_compatibility_manifest_reachability,
)

if TYPE_CHECKING:
    pass

# All structural-tree detectors in the shared core/invariant_detectors
# bundle. As of 2026-06-26 every one of these produces zero violations
# over the EE pinned corpus (and a broader 30-pair sweep), proving the
# FI-centric edge graph in ``_NESTING_ORDER`` is in fact
# EE-compatible — no jurisdiction-specific edge rules needed.
_FULL_DETECTORS = (
    "duplicate_label",
    "text_duplication",
    "flattened_sublist_family",
    "sort_order",
    "mixed_hierarchy",
    "illegal_edge",
    "all_tree",
)

_NEUTRAL_DETECTORS = _FULL_DETECTORS

_EE_SNAPSHOT_COMPATIBILITY_MANIFEST_NAME = (
    "estonia_timeline_snapshot_coalescence"
)
_EE_SNAPSHOT_LANE_OWNER = "lawvm.estonia.grafter::apply_ee_ops"
_EE_SNAPSHOT_COMPATIBILITY_PAIRS = (
    ("ee_snap_1", "ee_snap_4"),
    ("ee_snap_1", "ee_snap_6"),
    ("ee_snap_1", "ee_snap_7"),
    ("ee_snap_12", "ee_snap_20"),
    ("ee_snap_16", "ee_snap_18"),
    ("ee_snap_16", "ee_snap_17"),
    ("ee_snap_16", "ee_snap_19"),
)


def _ee_snapshot_compatibility_lane(operation_id: str) -> CompatibilityLane:
    return CompatibilityLane(
        owner_symbol=_EE_SNAPSHOT_LANE_OWNER,
        lane_id=f"post_apply_snapshot:{operation_id}",
    )


def _ee_snapshot_compatibility_subject(
    retained_operation_id: str,
    coalesced_operation_id: str,
) -> str:
    return (
        "base=130042020016;oracle=120092023003;date=2023-09-23;"
        f"retained={retained_operation_id};"
        f"coalesced={coalesced_operation_id}"
    )


def _ee_snapshot_compatibility_manifest_entry(
    retained_operation_id: str,
    coalesced_operation_id: str,
) -> CompatibilityManifestEntry:
    return CompatibilityManifestEntry(
        manifest_name=_EE_SNAPSHOT_COMPATIBILITY_MANIFEST_NAME,
        subject=_ee_snapshot_compatibility_subject(
            retained_operation_id,
            coalesced_operation_id,
        ),
        retained_lane=_ee_snapshot_compatibility_lane(
            retained_operation_id
        ),
        coalesced_lane=_ee_snapshot_compatibility_lane(
            coalesced_operation_id
        ),
    )


def _assert_ee_snapshot_compatibility_manifest_reachability(
    result: EEPitResult,
) -> None:
    manifest_entries = tuple(
        _ee_snapshot_compatibility_manifest_entry(retained, coalesced)
        for retained, coalesced in _EE_SNAPSHOT_COMPATIBILITY_PAIRS
    )
    witnesses: list[CompatibilityManifestReachabilityWitness] = []
    for account in result.timeline_snapshot_coalescence_accounts:
        retained_operation_id = account.retained_emission.operation.op_id
        for emission in account.coalesced_emissions:
            coalesced_operation_id = emission.operation.op_id
            witnesses.append(
                CompatibilityManifestReachabilityWitness(
                    manifest_name=(
                        _EE_SNAPSHOT_COMPATIBILITY_MANIFEST_NAME
                    ),
                    subject=_ee_snapshot_compatibility_subject(
                        retained_operation_id,
                        coalesced_operation_id,
                    ),
                    retained_lane=_ee_snapshot_compatibility_lane(
                        retained_operation_id
                    ),
                    coalesced_lane=_ee_snapshot_compatibility_lane(
                        coalesced_operation_id
                    ),
                    production_path=(
                        "lawvm.estonia.replay::replay_ee_to_pit"
                    ),
                )
            )

    report = require_compatibility_manifest_reachability(
        manifest_entries,
        tuple(witnesses),
    )
    assert report.is_complete
    assert len(manifest_entries) == 7
    assert len(witnesses) == 7


def _replay_curriculum() -> EEPitResult:
    archive = open_rt_archive(readonly=True)
    result = replay_ee_to_pit(
        "130042020016",
        "2023-09-23",
        archive=archive,
        oracle_id="120092023003",
    )
    assert result.error is None, f"replay_ee_to_pit errored: {result.error!r}"
    assert result.replayed is not None, "replay_ee_to_pit did not produce a tree"
    return result


def test_ee_curriculum_replay_is_clean_against_neutral_structural_detectors() -> None:
    """Drives the curriculum statute (verified 0 divergences against the
    RT consolidated oracle) through the full replay path and asserts the
    shared structural-tree detectors return zero violations.

    Pinned corpus: 130042020016 → 120092023003 at 2023-09-23
    (Sekretäri- ja kontoritöö erialade riiklikppekava, post ``bürooassistent``
    rename convergence). Any future regression in EE
    tree construction that introduces a duplicate-label collision, a
    flattened sublist family, an out-of-order sibling, a duplicated text
    block, a mixed hierarchy, or an illegal parentchild edge is caught
    here as a CI failure rather than a silent observation.

    The 2026-06-26 30-pair broad corpus sweep showed every EE statute in
    the sample was structurally clean (zero violations per detector);
    ``illegal_edge`` and ``all_tree`` are now part of the pinned check
    (no EE-specific edge rules are needed for the curriculum corpus).
    """
    result = _replay_curriculum()
    accounts = result.timeline_snapshot_coalescence_accounts
    assert len(result.applied_snapshot_ops) == 18
    assert [
        1 + len(account.coalesced_emissions) for account in accounts
    ] == [4, 2, 4]
    assert [
        account.retained_emission.operation.op_id for account in accounts
    ] == ["ee_snap_1", "ee_snap_12", "ee_snap_16"]
    assert [
        [
            emission.operation.op_id
            for emission in account.coalesced_emissions
        ]
        for account in accounts
    ] == [
        ["ee_snap_4", "ee_snap_6", "ee_snap_7"],
        ["ee_snap_20"],
        ["ee_snap_18", "ee_snap_17", "ee_snap_19"],
    ]
    assert len(result.timeline_snapshot_coalescence_findings) == 3
    assert all(
        finding.kind == "TIME.EE_SNAPSHOT_INTRINSIC_FACT_COALESCED"
        and not finding.blocking
        for finding in result.timeline_snapshot_coalescence_findings
    )
    _assert_ee_snapshot_compatibility_manifest_reachability(result)
    tree = result.replayed
    assert tree is not None, "replay_ee_to_pit did not produce a tree"
    body = tree.body
    violations_by_detector = {
        detector: run_invariant_detector_messages(body, detector, target_path="")
        for detector in _NEUTRAL_DETECTORS
    }
    failures = [
        f"{detector}: {len(violations)} violation(s)\n  "
        + "\n  ".join(violations[:3])
        for detector, violations in violations_by_detector.items()
        if violations
    ]
    assert not failures, (
        "EE curriculum replay tree has structural-invariant violations on "
        "one or more detectors (corpus pinned to "
        "130042020016 → 120092023003 at 2023-09-23, which tested zero "
        "open divergences against the RT consolidated oracle on "
        "2026-06-26). Either:\n"
        "  - the EE parser/apply introduced a structural regression — fix "
        "the regression; or\n"
        "  - the shared detector's edge graph rejects an EE-legal nest "
        "that needs an EE-specific edge rule — extend the shared "
        "detector's _NESTING_ORDER with the EE-legal parentchild pair.\n\n"
        + "\n".join(failures)
    )


def test_ee_curriculum_migrated_history_and_pit_digests_are_pinned() -> None:
    """Pin the production side of the measured EE serving parity.

    This deliberately does not recreate the deleted all-row diagnostic arm.
    Under the Core derivation proof boundary, making the seven duplicate
    snapshots coexist would require inventing causal parents that the EE
    snapshot carrier does not claim.  The raw 18-row evidence population and
    exact coalescence accounts are pinned separately; this test ratchets the
    migrated 11-row serving history and complete PIT only.
    """

    result = _replay_curriculum()
    assert result.timelines is not None
    history_rows: list[dict[str, JsonValue]] = []
    for address, timeline in result.timelines.items():
        history_rows.append(
            {
                "address": _closed_address_projection_value(address),
                "versions": [
                    _full_provision_version_projection(version)
                    for version in timeline.versions
                ],
            }
        )
    history_rows.sort(
        key=lambda row: canonical_json_bytes(row["address"])
    )
    history_bytes = canonical_json_bytes(cast(JsonValue, history_rows))
    assert sum(
        len(timeline.versions) for timeline in result.timelines.values()
    ) == 54
    assert len(history_bytes) == 28_792
    assert hashlib.sha256(history_bytes).hexdigest() == (
        "d4ef15b95819112cc0081fb4b40e42ef1a18752789c5454d2fac48d7241e950c"
    )

    assert result.replayed is not None
    pit_bytes = canonical_json_bytes(
        cast(JsonValue, result.replayed.to_jsonable_dict())
    )
    assert len(pit_bytes) == 10_639
    assert hashlib.sha256(pit_bytes).hexdigest() == (
        "ce14dce223bcd9ed3b32d60a78b58db0a83ace89398ec2eb98c73e78760fd4f4"
    )


@pytest.mark.parametrize("detector", _NEUTRAL_DETECTORS)
def test_ee_curriculum_replay_each_detector_is_clean(detector: str) -> None:
    """Per-detector parametrized form of the aggregate smoke. Makes the
    per-detector failure attribution explicit so the source of a structural
    regression is named on failure."""
    result = _replay_curriculum()
    tree = result.replayed
    assert tree is not None, "replay_ee_to_pit did not produce a tree"
    body = tree.body
    violations = run_invariant_detector_messages(body, detector, target_path="")
    assert not violations, (
        f"Detector {detector!r} returned {len(violations)} violation(s) on "
        "the pinned EE curriculum tree (130042020016 → 120092023003 at "
        "2023-09-23). First 5:\n  "
        + "\n  ".join(violations[:5])
    )
