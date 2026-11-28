from datetime import date

from lawvm.japan.amendment_ast import JPSourceSpan
from lawvm.japan.commencement import (
    JPCommencementRule,
    JPCommencementSourceFact,
    JPTemporalAssessment,
    JPTemporalBranch,
)
from lawvm.japan.temporal_selection import (
    JPTemporalPrecedenceWitness,
    select_japan_temporal_branch,
)


def _assessment(
    revision_id: str,
    branches: tuple[tuple[str, str, date | None, str], ...],
) -> JPTemporalAssessment:
    typed_branches: list[JPTemporalBranch] = []
    facts: list[JPCommencementSourceFact] = []
    for index, (branch_id, kind, effective_date, status) in enumerate(branches):
        fact = JPCommencementSourceFact(
            kind=kind,
            effective_date=effective_date,
            source_span=JPSourceSpan(f"unit-{revision_id}-{index}", 0, 10),
            source_text=f"source-{branch_id}",
        )
        facts.append(fact)
        typed_branches.append(
            JPTemporalBranch(
                branch_id=branch_id,
                kind=kind,
                effective_date=effective_date,
                source_fact=fact,
                status=status,
            )
        )
    return JPTemporalAssessment(
        revision_id=revision_id,
        rule=JPCommencementRule(
            kind="synthetic",
            effective_date=typed_branches[0].effective_date,
            source_text="synthetic",
        ),
        admitted_for_replay=all(item.status == "admitted" for item in typed_branches),
        coordinate_only=not all(item.status == "admitted" for item in typed_branches),
        source_facts=tuple(facts),
        branches=tuple(typed_branches),
    )


def test_temporal_pit_selects_latest_admitted_branch_by_date() -> None:
    assessments = (
        _assessment(
            "revision-a",
            (("branch-a", "fixed_date", date(2021, 1, 1), "admitted"),),
        ),
        _assessment(
            "revision-b",
            (("branch-b", "dependent_date", date(2022, 1, 1), "admitted"),),
        ),
    )

    before = select_japan_temporal_branch(assessments, date(2020, 12, 31))
    assert before.value.status == "before_first_admitted_branch"
    assert before.coverage.is_clean()

    first = select_japan_temporal_branch(assessments, date(2021, 6, 1))
    assert first.value.status == "selected"
    assert first.value.selected_branch_ids == ("branch-a",)
    assert first.value.selected_revision_ids == ("revision-a",)

    second = select_japan_temporal_branch(assessments, date(2022, 1, 1))
    assert second.value.status == "selected"
    assert second.value.selected_branch_ids == ("branch-b",)
    assert second.value.selected_revision_ids == ("revision-b",)
    projection = second.value.as_dict()
    assert projection["replay_authorized"] is False


def test_temporal_pit_retains_same_date_conflict_until_exact_witness() -> None:
    assessments = (
        _assessment(
            "revision-a",
            (("branch-a", "fixed_date", date(2021, 1, 1), "admitted"),),
        ),
        _assessment(
            "revision-b",
            (("branch-b", "fixed_date", date(2021, 1, 1), "admitted"),),
        ),
    )
    unresolved = select_japan_temporal_branch(assessments, date(2021, 1, 2))
    assert unresolved.value.status == "same_date_unresolved"
    assert unresolved.value.selected_branch_ids == ()
    assert unresolved.residuals[0].kind == "japan_temporal_pit_same_date_unresolved"

    witness = JPTemporalPrecedenceWitness(
        effective_date=date(2021, 1, 1),
        branch_ids=("branch-b", "branch-a"),
        source_locator="jp://source/precedence",
        source_digest="sha256:precedence",
    )
    selected = select_japan_temporal_branch(
        assessments,
        date(2021, 1, 2),
        precedence_witness=witness,
    )
    assert selected.value.status == "selected_by_source_precedence"
    assert selected.value.selected_branch_ids == ("branch-a",)
    assert selected.value.precedence_witness == witness
    mismatched = select_japan_temporal_branch(
        assessments,
        date(2021, 1, 2),
        precedence_witness=JPTemporalPrecedenceWitness(
            effective_date=date(2021, 1, 1),
            branch_ids=("branch-a", "other"),
            source_locator="jp://source/wrong",
            source_digest="sha256:wrong",
        ),
    )
    assert mismatched.value.status == "same_date_unresolved"
    assert mismatched.residuals[0].kind == (
        "japan_temporal_pit_precedence_witness_mismatch"
    )


def test_temporal_pit_pending_branch_blocks_known_candidate() -> None:
    assessments = (
        _assessment(
            "revision-a",
            (("branch-a", "fixed_date", date(2021, 1, 1), "admitted"),),
        ),
        _assessment(
            "revision-b",
            (("branch-pending", "appointed_date", None, "pending"),),
        ),
    )
    result = select_japan_temporal_branch(assessments, date(2022, 1, 1))
    assert result.value.status == "pending_branch_unresolved"
    assert result.value.selected_branch_ids == ()
    assert result.value.pending_branch_ids == ("branch-pending",)
    assert result.residuals[0].kind == "japan_temporal_pit_pending_branch"
    assert result.coverage.residual == 1


def test_temporal_pit_duplicate_branch_identity_is_a_residual() -> None:
    assessments = (
        _assessment(
            "revision-a",
            (("duplicate", "fixed_date", date(2021, 1, 1), "admitted"),),
        ),
        _assessment(
            "revision-b",
            (("duplicate", "fixed_date", date(2022, 1, 1), "admitted"),),
        ),
    )
    result = select_japan_temporal_branch(assessments, date(2022, 1, 1))
    assert result.value.status == "no_admitted_branch"
    assert result.residuals[0].kind == "japan_temporal_duplicate_branch_id"
