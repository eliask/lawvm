from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.core.occupancy import OccupancyAction, OccupancyClass, OccupancyTransition
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.execution_subject_reconcile import FiClaimActionFamily
from lawvm.finland.promotion_occupancy import (
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyAssessmentReason,
    FiPreApplyOccupancyAssessmentStatus,
    FiResolverLegalPathEquivalenceWitness,
)
from lawvm.finland.promotion_apply_occurrence import FiPromotionApplyOccurrence
from lawvm.tools.fi_creation_witness_census import (
    FI_CREATION_CENSUS_SCHEMA,
    FiCreationCensusDisposition,
    FiCreationCensusReason,
    build_fi_creation_witness_census,
)
from tests.corpus_pin_helpers import replay_xml_for_test


@pytest.fixture(scope="module")
def insert_occurrences() -> tuple[FiPromotionApplyOccurrence, ...]:
    occurrences: list[FiPromotionApplyOccurrence] = []
    replay_xml_for_test(
        "2021/978",
        mode="legal_pit",
        quiet=True,
        promotion_apply_occurrences_out=occurrences,
    )
    return tuple(occurrences)


@pytest.fixture(scope="module")
def replace_occurrence() -> FiPromotionApplyOccurrence:
    occurrences: list[FiPromotionApplyOccurrence] = []
    replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        promotion_apply_occurrences_out=occurrences,
    )
    if not occurrences:
        pytest.skip(
            "A5 apply subject owner is unratified; no replace occurrence "
            "is admitted from the evidence-only dossier"
        )
    return occurrences[0]


def test_real_insert_occurrences_are_retained_as_typed_residuals(
    insert_occurrences: tuple[FiPromotionApplyOccurrence, ...],
) -> None:
    census = build_fi_creation_witness_census(insert_occurrences)

    assert census.schema == FI_CREATION_CENSUS_SCHEMA
    assert census.complete
    assert census.input_count == 2
    assert census.insert_attempt_count == 2
    assert census.eligible_count == 0
    assert len(census.residual_rows) == 2
    assert all(
        FiCreationCensusReason.ASSESSMENT_MISSING in row.reasons
        for row in census.residual_rows
    )
    assert census.replay_authorized is False
    assert census.authorizes_mutation is False
    assert census.to_canonical_dict()["census_root"] == census.census_root


def test_exact_absent_to_substantive_insert_is_eligible(
    insert_occurrences: tuple[FiPromotionApplyOccurrence, ...],
) -> None:
    occurrence = insert_occurrences[0]
    target_path = tuple(occurrence.operation_frame.legal_operation.target.path)
    assessment = FiPreApplyOccupancyAssessed(
        member_ordinal=occurrence.member_ordinal,
        apply_sequence_ordinal=occurrence.apply_sequence_ordinal,
        execution_subject_root=occurrence.execution_subject_root,
        subject_leaf_hash=occurrence.subject_leaf_hash,
        resolver_binding_account_leaf_hash=(
            occurrence.resolver_binding_account_leaf_hash
        ),
        action_family=FiClaimActionFamily.INSERT,
        target_path=target_path,
        target_equivalence=FiResolverLegalPathEquivalenceWitness(
            resolver_target_path=target_path,
            legal_target_path=target_path,
        ),
        observed_before=OccupancyClass.ABSENT,
        intended_action=OccupancyAction.INSERT,
        predicted_transition=OccupancyTransition(
            from_state=OccupancyClass.ABSENT,
            to_state=OccupancyClass.SUBSTANTIVE,
            action=OccupancyAction.INSERT,
        ),
        assessment_status=FiPreApplyOccupancyAssessmentStatus.COMPATIBLE,
        reason=FiPreApplyOccupancyAssessmentReason.TRANSITION_VALIDATED,
        diagnostic="synthetic census qualification over exact apply evidence",
    )
    synthetic_positive = replace(occurrence, assessment=assessment)
    census = build_fi_creation_witness_census((synthetic_positive,))

    assert census.input_count == 1
    assert census.insert_attempt_count == 1
    assert census.eligible_count == 1
    row = census.rows[0]
    assert row.disposition is FiCreationCensusDisposition.ELIGIBLE
    assert row.reasons == ()
    assert row.occurrence.operation_frame.legal_operation.action is StructuralAction.INSERT


def test_non_insert_and_row_root_tamper_remain_visible(
    insert_occurrences: tuple[FiPromotionApplyOccurrence, ...],
    replace_occurrence: FiPromotionApplyOccurrence,
) -> None:
    non_insert_census = build_fi_creation_witness_census((replace_occurrence,))
    assert non_insert_census.insert_attempt_count == 0
    assert non_insert_census.rows[0].disposition is FiCreationCensusDisposition.RESIDUAL
    assert FiCreationCensusReason.ACTION_NOT_INSERT in non_insert_census.rows[0].reasons

    census = build_fi_creation_witness_census(insert_occurrences)
    with pytest.raises(ValueError, match="row_root does not match"):
        replace(census.rows[0], row_root="sha256:" + "0" * 64)

    swapped = build_fi_creation_witness_census(tuple(reversed(insert_occurrences)))
    assert swapped.census_root != census.census_root
