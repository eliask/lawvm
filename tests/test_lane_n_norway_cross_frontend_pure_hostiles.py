"""Lane N — Norway / cross-frontend pure synthetic hostile minimizers.

EMISSION: BANK / CLAIM: OBSERVATION / SERVING: NO

Exercises a tests-local discrimination checker against witnesses from existing
Norway frontend modules (and NZ supersession constants for N4 contrast only).
Governing bank:
.

Does not import Finland replay serving owners, does not merge Audun-fork Core,
and does not assert Norway corpus qualification.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from lawvm.norway.commencement import no_override_state
from lawvm.norway.index import (
    NO_ACQUISITION_DUPLICATE_LOGICAL_LOCATOR,
    NOAmendmentIndex,
    NOAmendmentIndexEntry,
    _no_duplicate_logical_locator_source_lane_evidence,
)
from lawvm.norway.inventory import build_no_inventory, build_no_missing_base_report
from lawvm.norway.replay import (
    NO_REPLAY_NO_MATCHING_CHANGE_GROUP,
    _no_replay_no_matching_change_group_target_resolution_coverage,
)
from lawvm.norway.sources import NOLocatedArtifact

_PINNED_TIP = "a9e120117ff6af7997aabf63eb476bb9dbd5eab1"


class CrossFrontendCollapseViolation(StrEnum):
    """Premature universal-rule shapes the Lane N bank rejects."""

    N2_ACT_COLLAPSED_TO_FI_PROVISION_SCOPED = "n2_act_collapsed_to_fi_provision_scoped"
    N2_PROVISION_KEY_ON_NO_ACT_SIDECAR = "n2_provision_key_on_no_act_sidecar"
    N3_W3A_CLOSURE_FROM_NO_EXECUTABLE_MAP = "n3_w3a_closure_from_no_executable_map"
    N4_ACQUISITION_SUPERSESSION_REPLAY_LEAK = "n4_acquisition_supersession_replay_leak"
    N4_SUPERSESSION_PHASE_ENUM_COLLAPSE = "n4_supersession_phase_enum_collapse"
    N5_MULTI_BASE_FANOUT_INSTEAD_OF_FILTER = "n5_multi_base_fanout_instead_of_filter"


CommencementModel = Literal["no_act_sidecar", "fi_provision_scoped"]
PopulationDenominator = Literal["no_executable_subset", "w3a_compiler_universe_complete"]
ReplayBasePolicy = Literal["filter_not_fanout", "apply_all_parsed_group_bases"]
SupersessionPhase = Literal["acquisition", "source_currentness", "replay_payload"]


@dataclass(frozen=True, slots=True)
class CommencementDiscriminationWitness:
    counter: Literal["N2"]
    override_keys: tuple[str, ...]
    commencement_model: CommencementModel
    tip_pin: str = _PINNED_TIP


@dataclass(frozen=True, slots=True)
class PopulationDiscriminationWitness:
    counter: Literal["N3"]
    missing_base_source_law_count: int
    claimed_denominator: PopulationDenominator
    tip_pin: str = _PINNED_TIP


@dataclass(frozen=True, slots=True)
class SupersessionDiscriminationWitness:
    counter: Literal["N4"]
    phase: SupersessionPhase
    rule_id: str
    replay_authorized: bool
    legal_effect: str
    treat_nz_superseded_as_no_duplicate_selection: bool = False
    tip_pin: str = _PINNED_TIP


@dataclass(frozen=True, slots=True)
class MultiBaseReplayWitness:
    counter: Literal["N5"]
    expected_base_id: str
    parsed_group_bases: tuple[str, ...]
    replay_policy: ReplayBasePolicy
    tip_pin: str = _PINNED_TIP


def _provision_scoped_key_shape(key: str) -> bool:
    lowered = key.lower()
    return any(
        token in lowered
        for token in ("/chapter:", "/section:", "/subsection:", "/item:", "§")
    )


def check_lane_n_cross_frontend_discrimination(
    witness: CommencementDiscriminationWitness
    | PopulationDiscriminationWitness
    | SupersessionDiscriminationWitness
    | MultiBaseReplayWitness,
) -> tuple[CrossFrontendCollapseViolation, ...]:
    violations: list[CrossFrontendCollapseViolation] = []

    if isinstance(witness, CommencementDiscriminationWitness):
        if witness.commencement_model == "fi_provision_scoped":
            if all(key.startswith("no/lovtid/") for key in witness.override_keys):
                violations.append(CrossFrontendCollapseViolation.N2_ACT_COLLAPSED_TO_FI_PROVISION_SCOPED)
        if witness.commencement_model == "no_act_sidecar":
            if any(_provision_scoped_key_shape(key) for key in witness.override_keys):
                violations.append(CrossFrontendCollapseViolation.N2_PROVISION_KEY_ON_NO_ACT_SIDECAR)

    elif isinstance(witness, PopulationDiscriminationWitness):
        if (
            witness.claimed_denominator == "w3a_compiler_universe_complete"
            and witness.missing_base_source_law_count > 0
        ):
            violations.append(CrossFrontendCollapseViolation.N3_W3A_CLOSURE_FROM_NO_EXECUTABLE_MAP)

    elif isinstance(witness, SupersessionDiscriminationWitness):
        if witness.phase == "acquisition" and witness.replay_authorized:
            violations.append(CrossFrontendCollapseViolation.N4_ACQUISITION_SUPERSESSION_REPLAY_LEAK)
        if witness.treat_nz_superseded_as_no_duplicate_selection:
            violations.append(CrossFrontendCollapseViolation.N4_SUPERSESSION_PHASE_ENUM_COLLAPSE)

    elif isinstance(witness, MultiBaseReplayWitness):
        if witness.replay_policy == "apply_all_parsed_group_bases":
            if len(witness.parsed_group_bases) > 1 or (
                len(witness.parsed_group_bases) == 1
                and witness.parsed_group_bases[0] != witness.expected_base_id
            ):
                violations.append(CrossFrontendCollapseViolation.N5_MULTI_BASE_FANOUT_INSTEAD_OF_FILTER)

    return tuple(dict.fromkeys(violations))


def test_n2_hostile_cannot_model_no_act_overrides_as_fi_provision_scoped() -> None:
    """N2: NO act-level sidecar keys must not be read as FI provision-scoped rows."""
    overrides = {
        "no/lovtid/2025-02-02-5": {
            "effective_date": "2025-02-10",
            "note": "manual",
        }
    }
    assert no_override_state("no/lovtid/2025-02-02-5", overrides)["override_state"] == "resolved"

    honest = CommencementDiscriminationWitness(
        counter="N2",
        override_keys=tuple(overrides),
        commencement_model="no_act_sidecar",
    )
    assert check_lane_n_cross_frontend_discrimination(honest) == ()

    hostile_model = CommencementDiscriminationWitness(
        counter="N2",
        override_keys=honest.override_keys,
        commencement_model="fi_provision_scoped",
    )
    assert check_lane_n_cross_frontend_discrimination(hostile_model) == (
        CrossFrontendCollapseViolation.N2_ACT_COLLAPSED_TO_FI_PROVISION_SCOPED,
    )

    hostile_keys = CommencementDiscriminationWitness(
        counter="N2",
        override_keys=(
            "no/lov/2025-01-01-1/chapter:4/section:20",
        ),
        commencement_model="no_act_sidecar",
    )
    assert check_lane_n_cross_frontend_discrimination(hostile_keys) == (
        CrossFrontendCollapseViolation.N2_PROVISION_KEY_ON_NO_ACT_SIDECAR,
    )


def test_n3_hostile_cannot_close_w3a_universe_from_no_missing_base_map(tmp_path) -> None:
    """N3: retained ``missing_base_source`` gaps forbid W3A-complete denominator claims."""
    index = NOAmendmentIndex(
        data_dir=str(tmp_path),
        archive_names=[],
        entries=[
            NOAmendmentIndexEntry(
                source_id="no/lovtid/2025-02-02-5",
                archive="lovtidend-avd1-2025.tar.bz2",
                member_name="lti/2025/nl-20250202-005.xml",
                effective_status="dated",
                effective_date="2025-02-10",
                raw_date_in_force="2025-02-10",
                title="A",
                base_ids=("no/lov/1946-12-13-21",),
                n_ops=1,
            )
        ],
    )
    inventory = build_no_inventory(tmp_path, index=index)
    inventory.current_law_ids = {"no/lov/1946-12-13-21"}
    inventory.current_law_ids_with_local_base_source = set()
    summary = inventory.to_dict()
    report = build_no_missing_base_report(inventory)

    assert summary["current_laws_with_amendments_missing_base_source"] == 1
    assert report["missing_base_source_law_count"] == 1

    honest = PopulationDiscriminationWitness(
        counter="N3",
        missing_base_source_law_count=report["missing_base_source_law_count"],
        claimed_denominator="no_executable_subset",
    )
    assert check_lane_n_cross_frontend_discrimination(honest) == ()

    hostile = PopulationDiscriminationWitness(
        counter="N3",
        missing_base_source_law_count=report["missing_base_source_law_count"],
        claimed_denominator="w3a_compiler_universe_complete",
    )
    assert check_lane_n_cross_frontend_discrimination(hostile) == (
        CrossFrontendCollapseViolation.N3_W3A_CLOSURE_FROM_NO_EXECUTABLE_MAP,
    )


def test_n4_hostile_cannot_grant_replay_on_no_acquisition_duplicate_witness() -> None:
    """N4: NO duplicate-locator acquisition selection is not NZ-style replay supersession."""
    payload = b"<amendment/>"
    artifacts = [
        NOLocatedArtifact(
            locator="no://lovtid/2025-02-02-5/amendment.xml",
            logical_id="no/lovtid/2025-02-02-5",
            source_name="lovtidend-avd1-2025.tar.bz2",
            member_name="lti/2025/nl-20250202-005.xml",
            payload=payload,
        ),
        NOLocatedArtifact(
            locator="no://lovtid/2025-02-02-5/amendment.xml",
            logical_id="no/lovtid/2025-02-02-5",
            source_name="lovtidend-avd1-2025-2026.tar.bz2",
            member_name="lti/2025/nl-20250202-005.xml",
            payload=payload,
        ),
    ]
    evidence = _no_duplicate_logical_locator_source_lane_evidence(
        logical_id="no/lovtid/2025-02-02-5",
        locator="no://lovtid/2025-02-02-5/amendment.xml",
        artifacts=artifacts,
        identical_payloads=True,
        selected=artifacts[0],
    )
    assert evidence.rule_id == NO_ACQUISITION_DUPLICATE_LOGICAL_LOCATOR
    assert evidence.phase == "acquisition"

    honest = SupersessionDiscriminationWitness(
        counter="N4",
        phase="acquisition",
        rule_id=evidence.rule_id,
        replay_authorized=False,
        legal_effect="select_byte_identical_witness",
    )
    assert check_lane_n_cross_frontend_discrimination(honest) == ()

    hostile_replay = SupersessionDiscriminationWitness(
        counter="N4",
        phase="acquisition",
        rule_id=evidence.rule_id,
        replay_authorized=True,
        legal_effect="select_byte_identical_witness",
    )
    assert check_lane_n_cross_frontend_discrimination(hostile_replay) == (
        CrossFrontendCollapseViolation.N4_ACQUISITION_SUPERSESSION_REPLAY_LEAK,
    )

    hostile_enum_collapse = SupersessionDiscriminationWitness(
        counter="N4",
        phase="source_currentness",
        rule_id="SourceCurrentnessStatus.SUPERSEDED",
        replay_authorized=False,
        legal_effect="evidence_only",
        treat_nz_superseded_as_no_duplicate_selection=True,
    )
    assert check_lane_n_cross_frontend_discrimination(hostile_enum_collapse) == (
        CrossFrontendCollapseViolation.N4_SUPERSESSION_PHASE_ENUM_COLLAPSE,
    )


def test_n5_hostile_cannot_fan_out_multi_base_amendment_across_replay_subjects() -> None:
    """N5: NO keeps filter-not-fanout when parsed groups target another base law."""
    expected_base = "no/lov/2025-01-01-1"
    parsed_bases = ("no/lov/2025-01-01-2", "no/lov/2025-01-01-3")
    typed = _no_replay_no_matching_change_group_target_resolution_coverage(
        rule_id=NO_REPLAY_NO_MATCHING_CHANGE_GROUP,
        reason="parsed_change_groups_did_not_target_indexed_base",
        expected_base_id=expected_base,
        parsed_group_bases=parsed_bases,
    )
    wire = typed.to_diagnostic_detail()
    assert wire["source_target"] == expected_base
    assert len(wire["target_candidates"]) == len(parsed_bases)

    honest = MultiBaseReplayWitness(
        counter="N5",
        expected_base_id=expected_base,
        parsed_group_bases=parsed_bases,
        replay_policy="filter_not_fanout",
    )
    assert check_lane_n_cross_frontend_discrimination(honest) == ()

    hostile = MultiBaseReplayWitness(
        counter="N5",
        expected_base_id=expected_base,
        parsed_group_bases=parsed_bases,
        replay_policy="apply_all_parsed_group_bases",
    )
    assert check_lane_n_cross_frontend_discrimination(hostile) == (
        CrossFrontendCollapseViolation.N5_MULTI_BASE_FANOUT_INSTEAD_OF_FILTER,
    )
