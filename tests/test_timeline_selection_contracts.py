from dataclasses import replace
from itertools import permutations
from typing import Any, cast

import pytest

from lawvm.core.branch_authority import BranchContext
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ScopePredicate,
)
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import (
    PENDING_CONDITION_KIND,
    ActivationRule,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalEventKind,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.timeline import (
    TimelineCompilePhaseOrderEvaluation,
    compile_timelines_ex,
    evaluate_compile_phase_order,
    materialize_pit_ex,
)
from lawvm.core.timeline_plan import TimelineHistoryOrderPolicy
from lawvm.core.timeline_results import TimelineIssue, timeline_issue_to_finding
from lawvm.core.timeline_selection import (
    VERSION_SELECTION_COVERAGE_RULE_ID,
    TimelineOccurrenceCompetitionOutcome,
    TimelinePitPhaseOrderEvaluation,
    VersionSelectionCoverage,
    VersionSelectionCandidateState,
    VersionSelectionConflict,
    VersionSelectionRail,
    VersionSelectionResult,
    evaluate_pit_phase_order,
    select_active_version_ex,
)
from lawvm.core.timeline_temporal_events import (
    TemporalAuthorityField,
    TemporalEventSelectionAccount,
    TemporalEventSupersession,
    TemporalOperationSelectionRow,
    TemporalOperationSelectionInput,
    TemporalStandaloneEvent,
    TemporalSourceStampAgreementDisposition,
    TemporalSourceStampField,
    build_temporal_event_selection_account,
)

def _address() -> LegalAddress:
    return LegalAddress(path=(("section", "1"),))


def _version(*, effective: str = "2024-01-01", enacted: str = "2023-12-01") -> ProvisionVersion:
    return ProvisionVersion(
        effective=effective,
        enacted=enacted,
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Selected text."),
    )


def test_version_selection_coverage_normalizes_required_dimensions() -> None:
    cert = VersionSelectionCoverage(
        address=_address(),
        as_of="2024-06-01",
        query_type="governing",
        selected_rail="ambiguous_missing_scope",
        candidate_count=2,
        required_dimensions=cast(Any, ["territory"]),
    )

    assert cert.required_dimensions == ("territory",)


def test_version_selection_coverage_rejects_scalar_string_dimensions() -> None:
    with pytest.raises(TypeError, match="required_dimensions must be an iterable of strings, not a string"):
        VersionSelectionCoverage(
            address=_address(),
            as_of="2024-06-01",
            query_type="governing",
            required_dimensions=cast(Any, "territory"),
        )


def test_version_selection_result_rejects_scalar_string_dimensions() -> None:
    with pytest.raises(TypeError, match="required_dimensions must be an iterable of strings, not a string"):
        VersionSelectionResult(
            selection_status="ambiguous_missing_scope",
            required_dimensions=cast(Any, "territory"),
        )


def test_version_selection_coverage_rejects_invalid_rail() -> None:
    with pytest.raises(ValueError, match="selected_rail"):
        VersionSelectionCoverage(
            address=_address(),
            as_of="2024-06-01",
            query_type="governing",
            selected_rail=cast(Any, "list_order"),
        )


@pytest.mark.parametrize("as_of", ["not-a-date", "2024-2-1", "2024-02-30"])
def test_version_selection_coverage_rejects_invalid_query_date(as_of: str) -> None:
    with pytest.raises(ValueError, match=VERSION_SELECTION_COVERAGE_RULE_ID):
        VersionSelectionCoverage(
            address=_address(),
            as_of=as_of,
            query_type="governing",
        )


def test_version_selection_coverage_rejects_unknown_query_type() -> None:
    with pytest.raises(ValueError, match=VERSION_SELECTION_COVERAGE_RULE_ID):
        VersionSelectionCoverage(
            address=_address(),
            as_of="2024-06-01",
            query_type="unknown",
        )


@pytest.mark.parametrize(
    ("selected_effective", "selected_enacted"),
    [("2024-2-1", "2023-12-01"), ("2024-01-01", "2023-02-30")],
)
def test_version_selection_coverage_rejects_invalid_selected_dates(
    selected_effective: str, selected_enacted: str
) -> None:
    with pytest.raises(ValueError, match=VERSION_SELECTION_COVERAGE_RULE_ID):
        VersionSelectionCoverage(
            address=_address(),
            as_of="2024-06-01",
            query_type="governing",
            selected_rail="background",
            candidate_count=1,
            selected_effective=selected_effective,
            selected_enacted=selected_enacted,
        )


def test_version_selection_coverage_rejects_negative_candidate_count() -> None:
    with pytest.raises(ValueError, match="candidate_count"):
        VersionSelectionCoverage(
            address=_address(),
            as_of="2024-06-01",
            query_type="governing",
            candidate_count=-1,
        )


@pytest.mark.parametrize(
    ("selected_rail", "candidate_count", "required_dimensions", "match"),
    [
        (
            "background",
            0,
            (),
            "selected rails require at least one candidate",
        ),
        (
            "ambiguous_missing_scope",
            1,
            (),
            "ambiguous_missing_scope requires required_dimensions",
        ),
        (
            "ambiguous_equal_rank",
            1,
            (),
            "ambiguous_equal_rank requires at least two candidates",
        ),
        (
            "absent",
            1,
            ("territory",),
            "absent rail cannot carry required_dimensions",
        ),
    ],
)
def test_version_selection_coverage_rejects_incomplete_rail_account(
    selected_rail: VersionSelectionRail,
    candidate_count: int,
    required_dimensions: tuple[str, ...],
    match: str,
) -> None:
    with pytest.raises(ValueError, match=match):
        VersionSelectionCoverage(
            address=_address(),
            as_of="2024-06-01",
            query_type="governing",
            selected_rail=selected_rail,
            candidate_count=candidate_count,
            required_dimensions=required_dimensions,
            selected_effective=(
                "2024-01-01" if selected_rail == "background" and candidate_count == 0 else ""
            ),
        )


def test_version_selection_coverage_rejects_ambiguity_with_selected_dates() -> None:
    with pytest.raises(ValueError, match="cannot carry selected dates"):
        VersionSelectionCoverage(
            address=_address(),
            as_of="2024-06-01",
            query_type="governing",
            selected_rail="ambiguous_equal_rank",
            candidate_count=2,
            selected_effective="2024-01-01",
        )


def test_version_selection_result_rejects_selected_without_version() -> None:
    with pytest.raises(ValueError, match="requires a version"):
        VersionSelectionResult(selection_status="selected")


def test_version_selection_result_rejects_scope_dimensions_on_selected_result() -> None:
    with pytest.raises(ValueError, match="require ambiguous_missing_scope"):
        VersionSelectionResult(
            selection_status="selected",
            version=_version(),
            required_dimensions=("territory",),
        )


@pytest.mark.parametrize("selection_status", ("absent", "ambiguous_equal_rank"))
def test_version_selection_result_rejects_scope_dimensions_outside_missing_scope(
    selection_status: str,
) -> None:
    kwargs: dict[str, Any] = {
        "selection_status": selection_status,
        "required_dimensions": ("territory",),
    }
    with pytest.raises(ValueError, match="require ambiguous_missing_scope"):
        VersionSelectionResult(**cast(Any, kwargs))


def test_version_selection_result_rejects_certificate_scope_drift() -> None:
    with pytest.raises(ValueError, match="certificate required_dimensions"):
        VersionSelectionResult(
            selection_status="ambiguous_missing_scope",
            required_dimensions=("territory",),
            certificate=VersionSelectionCoverage(
                address=_address(),
                as_of="2024-06-01",
                query_type="governing",
                selected_rail="ambiguous_missing_scope",
                candidate_count=1,
                required_dimensions=("region",),
            ),
        )


def test_version_selection_result_rejects_certificate_version_drift() -> None:
    version = _version(effective="2024-01-01")
    cert = VersionSelectionCoverage(
        address=_address(),
        as_of="2024-06-01",
        query_type="governing",
        selected_rail="background",
        candidate_count=1,
        selected_effective="2024-02-01",
        selected_enacted=version.enacted,
    )

    with pytest.raises(ValueError, match="selected_effective"):
        VersionSelectionResult(selection_status="selected", version=version, certificate=cert)


def test_version_selection_result_rejects_ambiguous_without_scope_dimensions() -> None:
    with pytest.raises(ValueError, match="required_dimensions"):
        VersionSelectionResult(selection_status="ambiguous_missing_scope")


def test_version_selection_result_rejects_equal_rank_without_conflict_witness() -> None:
    with pytest.raises(ValueError, match="precedence_conflicts"):
        VersionSelectionResult(selection_status="ambiguous_equal_rank")


def test_version_selection_result_carries_equal_rank_conflict_witness() -> None:
    conflict = VersionSelectionConflict(
        address=_address(),
        conflict_kind="same_source_equal_rank",
        effective="2024-01-01",
        enacted="2023-12-01",
        variant_kind="permanent",
        candidate_states=(
            VersionSelectionCandidateState(
                source=OperationSource(statute_id="2023/10"),
                operation_sequence=1,
                content_hash="first",
                expires="",
                applicability=(),
            ),
            VersionSelectionCandidateState(
                source=OperationSource(statute_id="2023/10"),
                operation_sequence=1,
                content_hash="second",
                expires="",
                applicability=(),
            ),
        ),
    )
    result = VersionSelectionResult(
        selection_status="ambiguous_equal_rank",
        precedence_conflicts=(conflict,),
        certificate=VersionSelectionCoverage(
            address=_address(),
            as_of="2024-06-01",
            query_type="governing",
            selected_rail="ambiguous_equal_rank",
            candidate_count=2,
        ),
    )

    assert result.version is None
    assert result.is_ambiguous()
    assert result.precedence_conflicts == (conflict,)


def test_version_selection_conflict_rejects_kind_source_mismatch() -> None:
    candidates = (
        VersionSelectionCandidateState(
            source=OperationSource(statute_id="2023/10"),
            operation_sequence=1,
            content_hash="first",
            expires="",
            applicability=(),
        ),
        VersionSelectionCandidateState(
            source=OperationSource(statute_id="2023/10"),
            operation_sequence=1,
            content_hash="second",
            expires="",
            applicability=(),
        ),
    )

    with pytest.raises(ValueError, match="at least two source statutes"):
        VersionSelectionConflict(
            address=_address(),
            conflict_kind="cross_source_same_moment",
            effective="2024-01-01",
            enacted="2023-12-01",
            variant_kind="permanent",
            candidate_states=candidates,
        )


def test_version_selection_conflict_rejects_duplicate_candidate_witness() -> None:
    candidate = VersionSelectionCandidateState(
        source=OperationSource(statute_id="2023/10"),
        operation_sequence=1,
        content_hash="same",
        expires="",
        applicability=(),
    )

    with pytest.raises(ValueError, match="distinct candidate states"):
        VersionSelectionConflict(
            address=_address(),
            conflict_kind="same_source_equal_rank",
            effective="2024-01-01",
            enacted="2023-12-01",
            variant_kind="permanent",
            candidate_states=(candidate, candidate),
        )


def test_active_selection_withholds_cross_source_same_moment_in_any_input_order() -> None:
    address = _address()
    versions = (
        ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="First act text."),
            source=OperationSource(statute_id="2023/10"),
            operation_sequence=4,
        ),
        ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Second act text."),
            source=OperationSource(statute_id="2023/11"),
            operation_sequence=2,
        ),
    )

    for ordering in permutations(versions):
        result = select_active_version_ex(
            ProvisionTimeline(address=address, versions=ordering),
            "2024-06-01",
        )

        assert result.selection_status == "ambiguous_equal_rank"
        assert result.version is None
        assert len(result.precedence_conflicts) == 1
        conflict = result.precedence_conflicts[0]
        assert conflict.conflict_kind == "cross_source_same_moment"
        assert conflict.source_statutes() == ("2023/10", "2023/11")
        assert conflict.operation_sequences() == (2, 4)


def test_pit_phase_order_evaluator_reproduces_cross_source_conflict() -> None:
    """The PIT-phase evaluator reproduces the same cross-source outcome.

    ``evaluate_pit_phase_order`` must reproduce the exact incumbent
    ``_selection_conflicts`` outcome under the shared order policy identity
    -- it is evidence, not a second independent computation.
    """
    address = _address()
    candidates = [
        ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="First act text."),
            source=OperationSource(statute_id="2023/10"),
            operation_sequence=4,
        ),
        ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Second act text."),
            source=OperationSource(statute_id="2023/11"),
            operation_sequence=2,
        ),
    ]

    evaluation = evaluate_pit_phase_order(address, candidates)

    assert isinstance(evaluation, TimelinePitPhaseOrderEvaluation)
    assert evaluation.policy_id == TimelineHistoryOrderPolicy().policy_id
    assert evaluation.is_withheld() is True
    assert evaluation.outcome == TimelineOccurrenceCompetitionOutcome.WITHHELD_CONFLICT
    assert len(evaluation.conflicts) == 1
    assert evaluation.conflicts[0].conflict_kind == "cross_source_same_moment"

    # Reproduces select_active_version_ex's own withholding exactly.
    result = select_active_version_ex(
        ProvisionTimeline(address=address, versions=tuple(candidates)),
        "2024-06-01",
    )
    assert result.precedence_conflicts == evaluation.conflicts


def test_pit_phase_order_evaluator_empty_for_non_competing_candidates() -> None:
    address = _address()
    candidates = [_version()]

    evaluation = evaluate_pit_phase_order(address, candidates)

    assert evaluation.is_withheld() is False
    assert evaluation.conflicts == ()
    assert evaluation.outcome == TimelineOccurrenceCompetitionOutcome.NOT_COMPETING


def test_pit_phase_order_evaluator_state_equivalent_same_source_repeat() -> None:
    """Two same-source candidates with identical content state never conflict."""
    address = _address()
    source = OperationSource(statute_id="2023/10")
    same_content = IRNode(kind=IRNodeKind.SECTION, label="1", text="Identical text.")
    candidates = [
        ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=same_content,
            source=source,
            operation_sequence=1,
        ),
        ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=same_content,
            source=source,
            operation_sequence=1,
        ),
    ]

    evaluation = evaluate_pit_phase_order(address, candidates)

    assert evaluation.is_withheld() is False
    assert evaluation.conflicts == ()
    assert (
        evaluation.outcome
        == TimelineOccurrenceCompetitionOutcome.SUPPRESSED_STATE_EQUIVALENT
    )


def test_equal_text_with_different_structure_or_ownership_is_not_equivalent() -> None:
    address = _address()
    source = OperationSource(statute_id="2023/10")
    with_subsection = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="Same words.",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text=""),),
    )
    with_paragraph = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="Same words.",
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text=""),),
    )

    def _version(content: IRNode, ownership: str = "complete_subtree") -> ProvisionVersion:
        return ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=content,
            source=source,
            operation_sequence=1,
            snapshot_ownership=ownership,
        )

    for ordering in (
        (_version(with_subsection), _version(with_paragraph)),
        (_version(with_paragraph), _version(with_subsection)),
    ):
        result = select_active_version_ex(
            ProvisionTimeline(address=address, versions=ordering),
            "2024-06-01",
        )
        assert result.selection_status == "ambiguous_equal_rank"
        assert result.version is None

    owned = _version(with_subsection, "complete_subtree")
    sparse = _version(with_subsection, "sparse_overlay")
    ownership = select_active_version_ex(
        ProvisionTimeline(address=address, versions=(owned, sparse)),
        "2024-06-01",
    )
    assert ownership.selection_status == "ambiguous_equal_rank"


def test_obsolete_temporary_conflict_does_not_block_a_later_replacement() -> None:
    address = _address()
    older = "2020-01-01"
    later = "2024-01-01"

    def _temporary(statute_id: str, text: str) -> ProvisionVersion:
        return ProvisionVersion(
            effective=older,
            enacted=older,
            expires="2030-01-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text=text),
            source=OperationSource(statute_id=statute_id),
            variant_kind="temporary",
            operation_sequence=1,
        )

    replacement = ProvisionVersion(
        effective=later,
        enacted=later,
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Replacement."),
        source=OperationSource(statute_id="2024/1"),
        variant_kind="permanent",
        operation_sequence=1,
    )
    one_overlay = select_active_version_ex(
        ProvisionTimeline(
            address=address,
            versions=(_temporary("2019/1", "Old A."), replacement),
        ),
        "2025-01-01",
    )
    assert one_overlay.selection_status == "selected"
    assert one_overlay.version is not None
    assert one_overlay.version.content is not None
    assert one_overlay.version.content.text == "Replacement."

    both = select_active_version_ex(
        ProvisionTimeline(
            address=address,
            versions=(
                _temporary("2019/1", "Old A."),
                _temporary("2019/2", "Old B."),
                replacement,
            ),
        ),
        "2025-01-01",
    )
    assert both.selection_status == "selected"
    assert both.version is not None
    assert both.version.content is not None
    assert both.version.content.text == "Replacement."

    live = select_active_version_ex(
        ProvisionTimeline(
            address=address,
            versions=(
                _temporary("2019/1", "Old A."),
                _temporary("2019/2", "Old B."),
            ),
        ),
        "2025-01-01",
    )
    assert live.selection_status == "ambiguous_equal_rank"


def test_obsolete_territorial_split_does_not_require_a_territory() -> None:
    address = _address()
    split_a = ProvisionVersion(
        effective="2020-01-01",
        enacted="2020-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Territory A."),
        source=OperationSource(statute_id="2020/1"),
        applicability=(ScopePredicate(dimension="territory", includes=frozenset({"A"})),),
    )
    split_b = ProvisionVersion(
        effective="2020-01-01",
        enacted="2020-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Territory B."),
        source=OperationSource(statute_id="2020/2"),
        applicability=(ScopePredicate(dimension="territory", includes=frozenset({"B"})),),
    )
    replacement = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Everywhere."),
        source=OperationSource(statute_id="2024/9"),
    )
    result = select_active_version_ex(
        ProvisionTimeline(address=address, versions=(split_a, split_b, replacement)),
        "2025-01-01",
    )
    assert result.selection_status == "selected"
    assert result.version is not None
    assert result.version.content is not None
    assert result.version.content.text == "Everywhere."

    live_split = select_active_version_ex(
        ProvisionTimeline(address=address, versions=(split_a, split_b)),
        "2025-01-01",
    )
    assert live_split.selection_status == "ambiguous_missing_scope"
    assert live_split.required_dimensions == ("territory",)


def test_omitted_territory_does_not_select_through_a_cross_source_conflict() -> None:
    """A higher sequence in another work is not precedence over a shared moment.

    Territory A withholds the equal-moment conflict. Territory B selects the
    unconditional row. Omitting territory must not turn that conflict into the
    unconditional selection. Both input orders are the same relation.
    """
    address = _address()
    moment = "2024-01-01"
    unconditional = ProvisionVersion(
        effective=moment,
        enacted=moment,
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Current"),
        source=OperationSource(statute_id="2024/1"),
        operation_sequence=5,
    )
    territorial = ProvisionVersion(
        effective=moment,
        enacted=moment,
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Territory A"),
        source=OperationSource(statute_id="2024/2"),
        operation_sequence=1,
        applicability=(ScopePredicate(dimension="territory", includes=frozenset({"A"})),),
    )
    base = IRStatute(
        statute_id="test/cross-source-territory",
        title="Cross-source territory",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
        ),
    )
    for versions in ((unconditional, territorial), (territorial, unconditional)):
        timeline = ProvisionTimeline(address=address, versions=versions)
        omitted = select_active_version_ex(timeline, "2025-01-01")
        assert omitted.selection_status == "ambiguous_missing_scope"
        assert omitted.version is None
        assert omitted.required_dimensions == ("territory",)
        territory_a = select_active_version_ex(timeline, "2025-01-01", territory="A")
        assert territory_a.selection_status == "ambiguous_equal_rank"
        assert territory_a.version is None
        assert [conflict.conflict_kind for conflict in territory_a.precedence_conflicts] == [
            "cross_source_same_moment"
        ]
        territory_b = select_active_version_ex(timeline, "2025-01-01", territory="B")
        assert territory_b.selection_status == "selected"
        assert territory_b.version is not None
        assert territory_b.version.content is not None
        assert territory_b.version.content.text == "Current"
        timelines = {address: timeline}
        omitted_pit = materialize_pit_ex(timelines, "2025-01-01", base=base)
        assert omitted_pit.materialization_status == "degraded_missing_scope"
        assert omitted_pit.required_dimensions == ("territory",)
        assert omitted_pit.statute.body.children == ()
        territory_a_pit = materialize_pit_ex(timelines, "2025-01-01", base=base, territory="A")
        assert territory_a_pit.materialization_status == "degraded_timeline_issues"
        assert territory_a_pit.statute.body.children == ()
        assert any(
            issue.kind == "cross_source_same_moment_selection_conflict"
            for issue in territory_a_pit.issues
        )
        territory_b_pit = materialize_pit_ex(timelines, "2025-01-01", base=base, territory="B")
        assert territory_b_pit.materialization_status == "materialized"
        assert [child.text for child in territory_b_pit.statute.body.children] == ["Current"]


def test_same_source_later_sequence_still_retires_a_territorial_candidate() -> None:
    """Sequence remains precedence inside one source work."""
    address = _address()
    moment = "2024-01-01"
    source = OperationSource(statute_id="2024/1")
    unconditional = ProvisionVersion(
        effective=moment,
        enacted=moment,
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Current"),
        source=source,
        operation_sequence=5,
    )
    territorial = ProvisionVersion(
        effective=moment,
        enacted=moment,
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Old territorial"),
        source=source,
        operation_sequence=1,
        applicability=(ScopePredicate(dimension="territory", includes=frozenset({"A"})),),
    )
    for versions in ((unconditional, territorial), (territorial, unconditional)):
        timeline = ProvisionTimeline(address=address, versions=versions)
        for territory in (None, "A", "B"):
            result = select_active_version_ex(timeline, "2025-01-01", territory=territory)
            assert result.selection_status == "selected"
            assert result.version is not None
            assert result.version.content is not None
            assert result.version.content.text == "Current"
            assert result.version.operation_sequence == 5


def test_later_replacement_retires_a_territorial_temporary_split() -> None:
    """A complete later replacement still governs every named territory."""
    address = _address()
    older = "2020-01-01"
    later = "2024-01-01"

    def _temporary(statute_id: str, territory: str, text: str) -> ProvisionVersion:
        return ProvisionVersion(
            effective=older,
            enacted=older,
            expires="2030-01-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text=text),
            source=OperationSource(statute_id=statute_id),
            variant_kind="temporary",
            operation_sequence=1,
            applicability=(ScopePredicate(dimension="territory", includes=frozenset({territory})),),
        )

    replacement = ProvisionVersion(
        effective=later,
        enacted=later,
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Replacement."),
        source=OperationSource(statute_id="2024/1"),
        operation_sequence=1,
    )
    timeline = ProvisionTimeline(
        address=address,
        versions=(
            _temporary("2019/1", "A", "Old A."),
            _temporary("2019/2", "B", "Old B."),
            replacement,
        ),
    )
    for territory in (None, "A", "B"):
        result = select_active_version_ex(timeline, "2025-01-01", territory=territory)
        assert result.selection_status == "selected"
        assert result.version is not None
        assert result.version.content is not None
        assert result.version.content.text == "Replacement."


def test_pit_phase_order_evaluator_is_the_live_decision_path_in_materialize_pit() -> None:
    """Guard-liveness (`AGENTS.md` §2.9): drive a real cross-source same-moment
    conflict through the actual ``materialize_pit_ex`` -> ``select_active_
    version_ex`` -> ``select_active_version_ex_prevalidated`` production
    path and confirm ``evaluate_pit_phase_order`` is the live decision,
    not a shadow post-hoc classifier reproduced beside it.
    """
    import lawvm.core.timeline_selection as selection_module

    address = _address()
    candidates = (
        ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="First act text."),
            source=OperationSource(statute_id="2023/10"),
            operation_sequence=4,
        ),
        ProvisionVersion(
            effective="2024-01-01",
            enacted="2023-12-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Second act text."),
            source=OperationSource(statute_id="2023/11"),
            operation_sequence=2,
        ),
    )
    timelines = {address: ProvisionTimeline(address=address, versions=candidates)}
    base = IRStatute(
        statute_id="test/pit-phase-liveness",
        title="PIT phase liveness",
        body=IRNode(kind=IRNodeKind.BODY),
    )

    calls: list[int] = []
    real_evaluator = selection_module.evaluate_pit_phase_order

    def spy(address: LegalAddress, candidates: list[Any], *, policy: Any = None) -> Any:
        calls.append(len(candidates))
        return real_evaluator(address, candidates, policy=policy)

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(selection_module, "evaluate_pit_phase_order", spy)
        result = materialize_pit_ex(timelines, "2024-06-01", base=base)
    finally:
        monkeypatch.undo()

    assert calls, (
        "the PIT active-frontier selection path did not call "
        "evaluate_pit_phase_order"
    )
    # Once per frontier on the production materialize path: overlay then
    # background, invoked twice for the conflict address (selection + issue
    # projection / second materialization pass). Exact sequence — no permissive
    # ``[2] or [2, 2]`` alternative.
    assert calls == [0, 2, 0, 2], calls
    assert any(
        issue.kind == "cross_source_same_moment_selection_conflict"
        for issue in result.issues
    )


def test_select_active_version_single_version_routes_through_pit_evaluator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Single-version timelines still call evaluate_pit_phase_order."""
    import lawvm.core.timeline_selection as selection_module
    from lawvm.core.timeline_selection import select_active_version_ex_prevalidated

    address = _address()
    version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Only."),
        source=OperationSource(statute_id="2023/10"),
        variant_kind="permanent",
    )
    timeline = ProvisionTimeline(address=address, versions=(version,))
    calls: list[int] = []
    real_evaluator = selection_module.evaluate_pit_phase_order

    def spy(address: LegalAddress, candidates: list[Any], *, policy: Any = None) -> Any:
        calls.append(len(candidates))
        return real_evaluator(address, candidates, policy=policy)

    monkeypatch.setattr(selection_module, "evaluate_pit_phase_order", spy)
    result = select_active_version_ex_prevalidated(timeline, "2024-06-01")
    assert result.selection_status == "selected"
    # Overlay frontier empty, background frontier size 1.
    assert calls == [0, 1], calls


def test_select_background_and_temporary_route_through_pit_evaluator_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Background and temporary selectors use the phase-local evaluator.

    Each public selector calls ``evaluate_pit_phase_order`` exactly once per
    frontier and never reaches ``_selection_conflicts`` outside it.
    """
    import lawvm.core.timeline_selection as selection_module
    from lawvm.core.timeline_selection import (
        select_background_version,
        select_temporary_version,
    )

    address = _address()
    permanent = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Permanent."),
        source=OperationSource(statute_id="2023/10"),
        variant_kind="permanent",
    )
    temporary = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-01",
        expires="2025-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Temporary."),
        source=OperationSource(statute_id="2023/11"),
        variant_kind="temporary",
    )
    timeline = ProvisionTimeline(address=address, versions=(permanent, temporary))

    evaluator_calls: list[str] = []
    real_evaluator = selection_module.evaluate_pit_phase_order
    real_conflicts = selection_module._selection_conflicts

    def spy_evaluator(
        address: LegalAddress, candidates: list[Any], *, policy: Any = None
    ) -> Any:
        evaluator_calls.append("evaluate")
        return real_evaluator(address, candidates, policy=policy)

    def guarded_conflicts(
        address: LegalAddress, candidates: list[ProvisionVersion]
    ) -> Any:
        # Only the evaluator may reach the shared conflict proof.
        import inspect

        caller = inspect.stack()[1].function
        assert caller == "evaluate_pit_phase_order", caller
        return real_conflicts(address, candidates)

    monkeypatch.setattr(selection_module, "evaluate_pit_phase_order", spy_evaluator)
    monkeypatch.setattr(selection_module, "_selection_conflicts", guarded_conflicts)

    assert select_background_version(timeline, "2024-06-01") is permanent
    assert select_temporary_version(timeline, "2024-06-01") is temporary
    assert evaluator_calls == ["evaluate", "evaluate"]


def test_compile_phase_order_evaluator_withholds_on_non_unique_producer() -> None:
    """The live compile-phase decision path withholds non-unique producers.

    ``evaluate_compile_phase_order`` takes the already-computed cited/
    competing-writer counts from ``compile_timelines``'s one
    same-moment-dependency-ambiguity decision point and decides withholding
    directly -- it performs no separate recomputation of those counts.
    """
    evaluation = evaluate_compile_phase_order(
        cited_count=0,
        competing_writer_count=0,
    )

    assert isinstance(evaluation, TimelineCompilePhaseOrderEvaluation)
    assert evaluation.policy_id == TimelineHistoryOrderPolicy().policy_id
    assert evaluation.is_withheld() is True
    assert evaluation.cited_count == 0
    assert evaluation.competing_writer_count == 0


def test_compile_phase_order_evaluator_withholds_on_competing_writer() -> None:
    evaluation = evaluate_compile_phase_order(
        cited_count=1,
        competing_writer_count=1,
    )

    assert evaluation.is_withheld() is True


def test_compile_phase_order_evaluator_admits_unique_uncontested_producer() -> None:
    evaluation = evaluate_compile_phase_order(
        cited_count=1,
        competing_writer_count=0,
    )

    assert evaluation.is_withheld() is False


def test_compile_phase_order_evaluator_is_the_live_decision_path_in_compile_timelines() -> None:
    """Guard-liveness (`AGENTS.md` §2.9): drive a real same-moment dependency
    conflict (a competing writer overlapping the cited producer's region)
    through the actual ``compile_timelines`` production path and confirm the
    live evaluator -- not a shadow post-hoc classifier -- decides
    withholding.
    """
    import lawvm.core.timeline as timeline_module
    from lawvm.core.ir import TargetVersionDependency

    section = LegalAddress(path=(("section", "1"),))
    first = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    second = LegalAddress(path=(("section", "1"), ("subsection", "2")))
    base = IRStatute(
        statute_id="test/compile-phase-liveness",
        title="Compile phase liveness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="base first"),
                    ),
                ),
            ),
        ),
    )
    producer = LegalOperation(
        op_id="producer",
        sequence=10,
        action=StructuralAction.REPLACE,
        target=section,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(
                IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="producer first"),
            ),
        ),
        source=OperationSource(
            statute_id="2020/1", enacted="2020-01-01", effective="2021-01-01"
        ),
        group_id="g:producer",
    )
    competing_writer = LegalOperation(
        op_id="competing-child",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=first,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="competitor"),
        source=OperationSource(
            statute_id="2020/3", enacted="2020-03-01", effective="2021-01-01"
        ),
        group_id="g:competing",
    )
    dependent = LegalOperation(
        op_id="dependent",
        sequence=1,
        action=StructuralAction.INSERT,
        target=second,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="forbidden"),
        source=OperationSource(
            statute_id="2020/2", enacted="2020-02-01", effective="2021-01-01"
        ),
        group_id="g:dependent",
        target_version_dependency=TargetVersionDependency(
            source_statute_id="2020/1",
            target=section,
            rule_id="test.target_version",
            source_span=(1, 2),
        ),
    )
    events = tuple(
        TemporalEvent(
            event_id=f"{op.group_id}:commence",
            kind="commence",
            group_id=op.group_id,
            effective="2021-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
        )
        for op in (producer, competing_writer, dependent)
    )

    calls: list[tuple[int, int]] = []
    real_evaluator = timeline_module.evaluate_compile_phase_order

    def spy(*, cited_count: int, competing_writer_count: int, policy: Any = None) -> Any:
        calls.append((cited_count, competing_writer_count))
        return real_evaluator(
            cited_count=cited_count,
            competing_writer_count=competing_writer_count,
            policy=policy,
        )

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(timeline_module, "evaluate_compile_phase_order", spy)
        result = compile_timelines_ex(
            base,
            [producer, competing_writer, dependent],
            temporal_events=events,
        )
    finally:
        monkeypatch.undo()

    assert calls, (
        "compile_timelines did not call evaluate_compile_phase_order at its "
        "same-moment target-version-dependency decision point"
    )
    assert any(
        cited == 1 and competing == 1 for cited, competing in calls
    ), calls
    assert any(
        issue.kind == "same_moment_target_version_dependency_ambiguous"
        and issue.blocking
        for issue in result.issues
    )
    assert second not in result.timelines


def test_timeline_history_order_policy_rejects_unregistered_id() -> None:
    with pytest.raises(ValueError, match="not a registered"):
        TimelineHistoryOrderPolicy(
            policy_id="timeline.history_order_policy.internal.rogue"
        )


def test_active_selection_ignores_superseded_equal_rank_collision() -> None:
    address = _address()
    old_source = OperationSource(statute_id="2020/1")
    timeline = ProvisionTimeline(
        address=address,
        versions=(
            ProvisionVersion(
                effective="2020-01-01",
                enacted="2019-12-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Old A."),
                source=old_source,
            ),
            ProvisionVersion(
                effective="2020-01-01",
                enacted="2019-12-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Old B."),
                source=old_source,
            ),
            ProvisionVersion(
                effective="2022-01-01",
                enacted="2021-12-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Current."),
                source=OperationSource(statute_id="2021/99"),
            ),
        ),
    )

    result = select_active_version_ex(timeline, "2024-06-01")

    assert result.selection_status == "selected"
    assert result.version is timeline.versions[-1]
    assert result.precedence_conflicts == ()


def test_active_selection_withholds_equal_rank_expiry_disagreement() -> None:
    address = _address()
    source = OperationSource(statute_id="2023/10")
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="Same text.")
    timeline = ProvisionTimeline(
        address=address,
        versions=(
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2023-12-01",
                expires="2025-01-01",
                content=content,
                source=source,
                operation_sequence=1,
            ),
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2023-12-01",
                expires="2026-01-01",
                content=content,
                source=source,
                operation_sequence=1,
            ),
        ),
    )

    result = select_active_version_ex(timeline, "2024-06-01")

    assert result.selection_status == "ambiguous_equal_rank"
    conflict = result.precedence_conflicts[0]
    assert conflict.conflict_kind == "same_source_equal_rank"
    assert {candidate.expires for candidate in conflict.candidate_states} == {
        "2025-01-01",
        "2026-01-01",
    }


def test_active_selection_withholds_equal_rank_source_witness_disagreement() -> None:
    address = _address()
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="Same text.")
    timeline = ProvisionTimeline(
        address=address,
        versions=(
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2023-12-01",
                content=content,
                source=OperationSource(statute_id="2023/10", raw_text="first witness"),
                operation_sequence=1,
            ),
            ProvisionVersion(
                effective="2024-01-01",
                enacted="2023-12-01",
                content=content,
                source=OperationSource(statute_id="2023/10", raw_text="second witness"),
                operation_sequence=1,
            ),
        ),
    )

    result = select_active_version_ex(timeline, "2024-06-01")

    assert result.selection_status == "ambiguous_equal_rank"
    conflict = result.precedence_conflicts[0]
    assert conflict.conflict_kind == "same_source_equal_rank"
    assert {
        candidate.source.raw_text
        for candidate in conflict.candidate_states
        if candidate.source is not None
    } == {"first witness", "second witness"}


def test_version_selection_result_rejects_absent_with_version() -> None:
    with pytest.raises(ValueError, match="non-selected"):
        VersionSelectionResult(selection_status="absent", version=_version())


def test_same_wave_migration_binding_has_its_own_nonblocking_finding() -> None:
    issue = TimelineIssue(
        kind="same_wave_migration_destination_bound",
        message="Bound by exact same-wave migration witness.",
    )

    finding = timeline_issue_to_finding(issue)

    assert issue.blocking is False
    assert finding.kind == "TIME.SAME_WAVE_MIGRATION_DESTINATION_BOUND"
    assert finding.role == "observation"
    assert finding.blocking is False


def test_missing_materialization_base_identity_is_an_observation() -> None:
    issue = TimelineIssue(
        kind="missing_materialization_base_identity",
        message="base identity unavailable",
        witness_source_statutes=("2024/2", "2024/1"),
    )

    finding = timeline_issue_to_finding(issue)

    assert issue.blocking is False
    assert issue.strict_disposition() == "record"
    assert issue.rule_id == "timeline.missing_materialization_base_identity"
    assert finding.kind == "TIME.MATERIALIZATION_BASE_IDENTITY_MISSING"
    assert finding.role == "observation"
    assert finding.blocking is False


def test_active_ancestor_target_binding_has_its_own_nonblocking_finding() -> None:
    issue = TimelineIssue(
        kind="target_bound_from_active_ancestor",
        message="Bound through an anonymous presentation carrier.",
    )

    finding = timeline_issue_to_finding(issue)

    assert issue.rule_id == "timeline.target_bound_from_active_ancestor"
    assert issue.blocking is False
    assert finding.kind == "TIME.TARGET_BOUND_FROM_ACTIVE_ANCESTOR"
    assert finding.role == "observation"
    assert finding.blocking is False


def test_materialize_pit_validates_selection_query_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import lawvm.core.timeline as timeline_mod

    base = IRStatute(
        statute_id="synthetic",
        title="Synthetic",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="One"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="Two"),
            ),
        ),
    )
    timelines = {
        LegalAddress(path=(("section", "1"),)): ProvisionTimeline(
            address=LegalAddress(path=(("section", "1"),)),
            versions=[_version()],
        ),
        LegalAddress(path=(("section", "2"),)): ProvisionTimeline(
            address=LegalAddress(path=(("section", "2"),)),
            versions=[
                ProvisionVersion(
                    effective="2024-01-01",
                    enacted="2023-12-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="2", text="Selected two."),
                ),
            ],
        ),
    }
    validate_calls = 0
    real_validate = timeline_mod._validate_selection_query

    def counting_validate(*args: Any, **kwargs: Any) -> None:
        nonlocal validate_calls
        validate_calls += 1
        real_validate(*args, **kwargs)

    monkeypatch.setattr(timeline_mod, "_validate_selection_query", counting_validate)

    result = materialize_pit_ex(timelines, "2024-06-01", base=base)

    assert result.materialization_status == "materialized"
    assert validate_calls == 1


_TEMPORAL_TARGET_STATUTE = "test/temporal-selection"


def _temporal_address(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _temporal_base() -> IRStatute:
    return IRStatute(
        statute_id=_TEMPORAL_TARGET_STATUTE,
        title="Temporal selection",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def _temporal_operation(
    *,
    op_id: str = "op-1",
    label: str = "1",
    sequence: int = 1,
    group_id: str | None = "group-1",
    source: OperationSource | None = None,
) -> LegalOperation:
    target = _temporal_address(label)
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=target,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            text=f"payload {op_id}",
        ),
        source=source or OperationSource(statute_id="2020/1"),
        group_id=group_id,
    )


def _temporal_event(
    *,
    event_id: str,
    kind: TemporalEventKind = "commence",
    effective: str = "",
    expires: str = "",
    group_id: str | None = "group-1",
    scope: TemporalScope | None = None,
    source: OperationSource | None = None,
    selector: TemporalOperationSelector | None = None,
    activation_rule: ActivationRule | None = None,
    binding_mode: TemporalEventBindingMode | None = None,
) -> TemporalEvent:
    return TemporalEvent(
        event_id=event_id,
        kind=kind,
        scope=scope or TemporalScope(target_statute=_TEMPORAL_TARGET_STATUTE),
        effective=effective,
        expires=expires,
        group_id=group_id,
        source=source,
        target_operation=selector,
        activation_rule=activation_rule,
        binding_mode=binding_mode,
    )


def _temporal_account(
    ops: tuple[LegalOperation, ...],
    events: tuple[TemporalEvent, ...],
) -> TemporalEventSelectionAccount:
    return build_temporal_event_selection_account(
        tuple(
            TemporalOperationSelectionInput(
                operation=op,
                touched_addresses=(
                    (op.target, op.destination)
                    if op.destination is not None
                    else (op.target,)
                ),
            )
            for op in ops
        ),
        events,
        target_statute=_TEMPORAL_TARGET_STATUTE,
    )


def test_temporal_event_account_owns_resolution_and_source_stamp_comparison() -> None:
    territory = ScopePredicate(
        dimension="territory",
        includes=frozenset({"AX"}),
    )
    op = _temporal_operation(
        source=OperationSource(
            statute_id="2020/1",
            enacted="2019-12-01",
            effective="2020-01-01",
            expires="2022-01-01",
        )
    )
    selector = TemporalOperationSelector(
        source_statute="2020/1",
        operation_id=op.op_id,
        supersedes_group_id="group-1",
    )
    events = (
        _temporal_event(event_id="group-commence", effective="2020-06-01"),
        _temporal_event(
            event_id="group-expiry",
            kind="expire",
            expires="2022-01-01",
        ),
        _temporal_event(
            event_id="territory",
            kind="set_applicability",
            scope=TemporalScope(
                target_statute=_TEMPORAL_TARGET_STATUTE,
                predicates=(territory,),
            ),
        ),
        _temporal_event(
            event_id="exact-commence",
            effective="2021-01-01",
            group_id="cross-act",
            source=OperationSource(statute_id="2021/2", enacted="2020-12-15"),
            selector=selector,
        ),
    )

    account = _temporal_account((op,), events)
    row = account.operation_rows[0]

    assert row.selected_event_ids() == (
        "exact-commence",
        "group-expiry",
        "territory",
    )
    assert row.resolution.effective == "2021-01-01"
    assert row.resolution.expires == "2022-01-01"
    assert row.resolution.applicability == (territory,)
    assert row.resolution.has_contingent is False
    assert row.operation_source_stamp is not None
    assert isinstance(row.operation_source_stamp.branch_context, BranchContext)
    assert row.selected_event_sources[0].source_stamp is not None
    assert row.selected_event_sources[0].source_stamp.statute_id == "2021/2"
    assert (
        row.source_stamp_agreement.disposition
        is TemporalSourceStampAgreementDisposition.MISMATCH
    )
    assert row.source_stamp_agreement.compared_fields == (
        TemporalSourceStampField.EFFECTIVE,
        TemporalSourceStampField.EXPIRES,
    )
    assert row.source_stamp_agreement.mismatched_fields == (
        TemporalSourceStampField.EFFECTIVE,
    )
    assert account.claimed_event_ids == (
        "exact-commence",
        "group-commence",
        "group-expiry",
        "territory",
    )
    assert account.invalid_event_ids == ()
    assert account.standalone_events == ()

    compiled = compile_timelines_ex(
        _temporal_base(),
        [op],
        base_date="2019-01-01",
        temporal_events=events,
    )
    assert not compiled.issues
    assert [
        (version.effective, version.expires)
        for version in compiled.timelines[op.target].versions
    ] == [("2021-01-01", "2022-01-01")]


def test_source_stamp_agreement_only_compares_selected_authority_families() -> None:
    source = OperationSource(
        statute_id="2020/1",
        effective="2020-01-01",
        expires="2022-01-01",
    )
    expiry = _temporal_account(
        (_temporal_operation(source=source),),
        (
            _temporal_event(
                event_id="expiry-only",
                kind="expire",
                expires="2022-01-01",
            ),
        ),
    ).operation_rows[0].source_stamp_agreement
    applicability = _temporal_account(
        (_temporal_operation(source=source),),
        (
            _temporal_event(
                event_id="applicability-only",
                kind="set_applicability",
            ),
        ),
    ).operation_rows[0].source_stamp_agreement

    assert expiry.disposition is TemporalSourceStampAgreementDisposition.AGREES
    assert expiry.compared_fields == (TemporalSourceStampField.EXPIRES,)
    assert expiry.mismatched_fields == ()
    assert (
        applicability.disposition
        is TemporalSourceStampAgreementDisposition.INSUFFICIENT
    )
    assert applicability.compared_fields == ()
    assert applicability.mismatched_fields == ()


def test_duplicate_temporal_event_identity_is_deterministically_accounted() -> None:
    op = _temporal_operation()
    events = (
        _temporal_event(
            event_id="duplicate",
            effective="2020-01-01",
            source=OperationSource(statute_id="source/Z"),
        ),
        _temporal_event(
            event_id="duplicate",
            kind="expire",
            expires="2021-01-01",
            source=OperationSource(statute_id="source/A"),
        ),
    )

    forward = _temporal_account((op,), events)
    reverse = _temporal_account((op,), tuple(reversed(events)))

    assert forward.identity_diagnostics == reverse.identity_diagnostics
    assert forward.unique_events == ()
    assert forward.duplicate_event_ids == ("duplicate",)
    assert forward.invalid_event_ids == ("duplicate",)
    issue = forward.identity_diagnostics[0]
    assert issue.kind == "temporal_event_id_duplicate"
    assert issue.message == (
        "compile_timelines: temporal event identity was not unique "
        "(event_id='duplicate', count=2); "
        "source_statutes=('source/A', 'source/Z'); "
        "all events with that identity were withheld"
    )
    assert issue.witness_event_ids == ("duplicate", "duplicate")
    assert issue.witness_source_statutes == ("source/A", "source/Z")
    assert issue.witness_execution_dates == ("2020-01-01", "2021-01-01")
    assert issue.to_jsonable_dict() == reverse.identity_diagnostics[
        0
    ].to_jsonable_dict()

    compiled = compile_timelines_ex(
        _temporal_base(),
        [op],
        base_date="2019-01-01",
        temporal_events=events,
    )
    assert op.target not in compiled.timelines
    assert issue in compiled.issues


def test_temporal_event_account_rejects_duplicate_account_lane_ids() -> None:
    account = _temporal_account(
        (_temporal_operation(),),
        (_temporal_event(event_id="commence", effective="2020-01-01"),),
    )

    with pytest.raises(
        ValueError,
        match="TemporalEventSelectionAccount selected_event_ids must not contain duplicate event IDs",
    ):
        replace(
            account,
            selected_event_ids=("commence", "commence"),
        )


def test_temporal_event_account_rejects_incomplete_selected_source_witness() -> None:
    account = _temporal_account(
        (_temporal_operation(),),
        (_temporal_event(event_id="commence", effective="2020-01-01"),),
    )
    row = account.operation_rows[0]
    assert isinstance(row, TemporalOperationSelectionRow)

    with pytest.raises(
        ValueError,
        match="selected_event_sources must provide exactly one source witness",
    ):
        replace(row, selected_event_sources=())


@pytest.mark.parametrize(
    "field_name",
    (
        "selected_event_ids",
        "claimed_event_ids",
        "invalid_event_ids",
        "superseded_event_ids",
    ),
)
def test_temporal_event_row_rejects_duplicate_disposition_ids(
    field_name: str,
) -> None:
    row = _temporal_account(
        (_temporal_operation(),),
        (_temporal_event(event_id="commence", effective="2020-01-01"),),
    ).operation_rows[0]

    with pytest.raises(
        ValueError,
        match=rf"TemporalOperationSelectionRow {field_name} must not contain duplicate event IDs",
    ):
        if field_name == "selected_event_ids":
            replace(row, selected_events=row.selected_events * 2)
        else:
            replace(row, **{field_name: ("commence", "commence")})


def test_temporal_event_row_rejects_duplicate_supersession_witnesses() -> None:
    op = _temporal_operation()
    selector = TemporalOperationSelector(
        source_statute="2020/1",
        operation_id=op.op_id,
        supersedes_group_id="group-1",
    )
    row = _temporal_account(
        (op,),
        (
            _temporal_event(event_id="group", effective="2020-01-01"),
            _temporal_event(
                event_id="exact",
                effective="2021-01-01",
                group_id="cross-act",
                selector=selector,
            ),
        ),
    ).operation_rows[0]
    assert len(row.supersessions) == 1
    assert isinstance(row.supersessions[0], TemporalEventSupersession)

    with pytest.raises(
        ValueError,
        match="supersession witnesses must not cite one superseded event more than once",
    ):
        replace(row, supersessions=row.supersessions * 2)


def test_temporal_event_account_rejects_mismatched_duplicate_identity_receipt() -> None:
    account = _temporal_account(
        (_temporal_operation(),),
        (
            _temporal_event(event_id="duplicate", effective="2020-01-01"),
            _temporal_event(event_id="duplicate", expires="2021-01-01"),
        ),
    )

    with pytest.raises(
        ValueError,
        match="duplicate event IDs do not match its input events",
    ):
        replace(account, duplicate_event_ids=())


def test_temporal_event_account_rejects_duplicate_unique_events() -> None:
    event = _temporal_event(event_id="commence", effective="2020-01-01")
    account = _temporal_account((_temporal_operation(),), (event,))

    with pytest.raises(
        ValueError,
        match="unique_events must contain each event identity at most once",
    ):
        replace(account, unique_events=(event, event))


def test_temporal_event_account_rejects_claimed_globally_invalid_event() -> None:
    event = _temporal_event(
        event_id="unmatched",
        group_id=None,
        selector=TemporalOperationSelector(
            source_statute="2020/1",
            operation_id="missing",
        ),
    )
    account = _temporal_account((_temporal_operation(),), (event,))
    assert account.invalid_event_ids == ("unmatched",)

    with pytest.raises(
        ValueError,
        match="event cannot be claimed and globally invalid",
    ):
        replace(account, claimed_event_ids=("unmatched",))


def test_temporal_event_account_rejects_standalone_event_not_matching_unique_input() -> None:
    event = _temporal_event(
        event_id="standalone",
        group_id=None,
        binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
    )
    account = _temporal_account((), (event,))
    standalone = account.standalone_events[0]
    assert isinstance(standalone, TemporalStandaloneEvent)

    with pytest.raises(
        ValueError,
        match="standalone events must cite their matching unique input event",
    ):
        replace(
            account,
            standalone_events=(replace(standalone, event_id="other"),),
        )


@pytest.mark.parametrize(
    ("case", "expected_kind", "message_fragment"),
    (
        (
            "unmatched",
            "temporal_operation_selector_unmatched",
            "matched 0 operations",
        ),
        (
            "ambiguous",
            "temporal_operation_selector_ambiguous",
            "matched 2 operations",
        ),
        (
            "scope",
            "temporal_operation_selector_scope_mismatch",
            "temporal scope excluded",
        ),
        (
            "supersession",
            "temporal_operation_selector_supersession_mismatch",
            "claimed_group_id='other-group'",
        ),
    ),
)
def test_exact_temporal_selector_validation_diagnostics_are_parity_pinned(
    case: str,
    expected_kind: str,
    message_fragment: str,
) -> None:
    if case == "unmatched":
        ops: tuple[LegalOperation, ...] = ()
        operation_id = "missing"
    elif case == "ambiguous":
        ops = (
            _temporal_operation(op_id="duplicate", label="1", sequence=1),
            _temporal_operation(op_id="duplicate", label="2", sequence=2),
        )
        operation_id = "duplicate"
    else:
        ops = (_temporal_operation(),)
        operation_id = "op-1"
    scope = (
        TemporalScope(
            target_statute=_TEMPORAL_TARGET_STATUTE,
            exact_addresses=(_temporal_address("9"),),
        )
        if case == "scope"
        else TemporalScope(target_statute=_TEMPORAL_TARGET_STATUTE)
    )
    event = _temporal_event(
        event_id=f"invalid-{case}",
        effective="2020-01-01",
        group_id=None,
        scope=scope,
        selector=TemporalOperationSelector(
            source_statute="2020/1",
            operation_id=operation_id,
            supersedes_group_id=(
                "other-group" if case == "supersession" else ""
            ),
        ),
    )

    account = _temporal_account(ops, (event,))

    assert account.selected_event_ids == ()
    assert account.invalid_event_ids == (event.event_id,)
    assert len(account.selection_diagnostics) == 1
    issue = account.selection_diagnostics[0]
    assert issue.kind == expected_kind
    assert message_fragment in issue.message
    compiled = compile_timelines_ex(
        _temporal_base(),
        list(ops),
        base_date="2019-01-01",
        temporal_events=(event,),
    )
    assert issue in compiled.issues
    assert all(op.target not in compiled.timelines for op in ops)
    if ops:
        assert any(
            compiled_issue.kind
            == "commencement_op_without_temporal_authorization"
            for compiled_issue in compiled.issues
        )


@pytest.mark.parametrize("exact_selector", (False, True))
def test_temporal_same_kind_conflict_is_deterministic_and_never_standalone(
    exact_selector: bool,
) -> None:
    op = _temporal_operation(group_id=None if exact_selector else "group-1")
    selector = (
        TemporalOperationSelector(
            source_statute="2020/1",
            operation_id=op.op_id,
        )
        if exact_selector
        else None
    )
    events = (
        _temporal_event(
            event_id="z-event",
            effective="2020-01-01",
            group_id=None if exact_selector else "group-1",
            selector=selector,
        ),
        _temporal_event(
            event_id="a-event",
            effective="2021-01-01",
            group_id=None if exact_selector else "group-1",
            selector=selector,
        ),
    )

    forward = _temporal_account((op,), events)
    reverse = _temporal_account((op,), tuple(reversed(events)))
    row = forward.operation_rows[0]
    issue = forward.selection_diagnostics[0]

    assert forward.selection_diagnostics == reverse.selection_diagnostics
    assert row.selected_event_ids() == ()
    assert row.claimed_event_ids == ("a-event", "z-event")
    assert row.invalid_event_ids == ("a-event", "z-event")
    assert row.superseded_event_ids == ()
    assert row.conflicting_fields == (TemporalAuthorityField.EFFECTIVE,)
    assert row.conflicting_kinds == ("commence",)
    assert forward.standalone_events == ()
    assert issue.kind == (
        "temporal_operation_selector_conflict"
        if exact_selector
        else "temporal_group_event_conflict"
    )
    assert issue.witness_event_ids == ("a-event", "z-event")
    assert issue.witness_execution_dates == (
        "2020-01-01",
        "2021-01-01",
    )
    assert "event_ids=('a-event', 'z-event')" in issue.message


@pytest.mark.parametrize(
    ("first_kind", "second_kind", "date_field", "authority_field"),
    (
        (
            "commence",
            "revive",
            "effective",
            TemporalAuthorityField.EFFECTIVE,
        ),
        (
            "expire",
            "suspend",
            "expires",
            TemporalAuthorityField.EXPIRES,
        ),
    ),
)
def test_cross_kind_temporal_authority_conflict_is_withheld(
    first_kind: TemporalEventKind,
    second_kind: TemporalEventKind,
    date_field: str,
    authority_field: TemporalAuthorityField,
) -> None:
    op = _temporal_operation()
    account = _temporal_account(
        (op,),
        (
            _temporal_event(
                event_id="first",
                kind=first_kind,
                effective=(
                    "2020-01-01" if date_field == "effective" else ""
                ),
                expires=(
                    "2020-01-01" if date_field == "expires" else ""
                ),
            ),
            _temporal_event(
                event_id="second",
                kind=second_kind,
                effective=(
                    "2021-01-01" if date_field == "effective" else ""
                ),
                expires=(
                    "2021-01-01" if date_field == "expires" else ""
                ),
            ),
        ),
    )

    row = account.operation_rows[0]
    assert row.selected_event_ids() == ()
    assert row.invalid_event_ids == ("first", "second")
    assert row.conflicting_fields == (authority_field,)
    assert row.conflicting_kinds == tuple(
        sorted((first_kind, second_kind))
    )
    assert account.invalid_event_ids == ()


@pytest.mark.parametrize(
    ("group_kind", "exact_kind", "date_field", "authority_field"),
    (
        (
            "revive",
            "commence",
            "effective",
            TemporalAuthorityField.EFFECTIVE,
        ),
        (
            "suspend",
            "expire",
            "expires",
            TemporalAuthorityField.EXPIRES,
        ),
    ),
)
def test_exact_supersession_displaces_grouped_authority_family(
    group_kind: TemporalEventKind,
    exact_kind: TemporalEventKind,
    date_field: str,
    authority_field: TemporalAuthorityField,
) -> None:
    op = _temporal_operation()
    selector = TemporalOperationSelector(
        source_statute="2020/1",
        operation_id=op.op_id,
        supersedes_group_id="group-1",
    )
    account = _temporal_account(
        (op,),
        (
            _temporal_event(
                event_id="grouped",
                kind=group_kind,
                effective=(
                    "2020-01-01" if date_field == "effective" else ""
                ),
                expires=(
                    "2020-01-01" if date_field == "expires" else ""
                ),
            ),
            _temporal_event(
                event_id="exact",
                kind=exact_kind,
                group_id="cross-act",
                selector=selector,
                effective=(
                    "2021-01-01" if date_field == "effective" else ""
                ),
                expires=(
                    "2021-01-01" if date_field == "expires" else ""
                ),
            ),
        ),
    )

    row = account.operation_rows[0]
    assert row.selected_event_ids() == ("exact",)
    assert row.invalid_event_ids == ()
    assert row.superseded_event_ids == ("grouped",)
    assert len(row.supersessions) == 1
    assert row.supersessions[0].authority_field is authority_field
    assert row.supersessions[0].exact_event_id == "exact"
    assert row.supersessions[0].superseded_group_event_ids == ("grouped",)


def test_group_conflict_disposition_is_per_operation() -> None:
    first = _temporal_operation(op_id="first", label="1", sequence=1)
    second = _temporal_operation(op_id="second", label="2", sequence=2)
    broad = _temporal_event(event_id="broad", effective="2020-01-01")
    first_only = _temporal_event(
        event_id="first-only",
        effective="2021-01-01",
        scope=TemporalScope(
            target_statute=_TEMPORAL_TARGET_STATUTE,
            exact_addresses=(first.target,),
        ),
    )

    account = _temporal_account((first, second), (broad, first_only))
    rows = {row.operation.op_id: row for row in account.operation_rows}

    assert rows["first"].selected_event_ids() == ()
    assert rows["first"].invalid_event_ids == ("broad", "first-only")
    assert rows["second"].selected_event_ids() == ("broad",)
    assert rows["second"].invalid_event_ids == ()
    assert account.selected_event_ids == ("broad",)
    assert account.invalid_event_ids == ()


def test_temporal_conflict_and_supersession_do_not_leak_group_events() -> None:
    op = _temporal_operation()
    conflicting = _temporal_account(
        (op,),
        (
            _temporal_event(event_id="commence", effective="2019-01-01"),
            _temporal_event(
                event_id="expiry-a",
                kind="expire",
                expires="2020-01-01",
            ),
            _temporal_event(
                event_id="expiry-b",
                kind="expire",
                expires="2021-01-01",
            ),
        ),
    )
    conflict_row = conflicting.operation_rows[0]
    assert conflict_row.selected_event_ids() == ("commence",)
    assert conflict_row.resolution.effective == "2019-01-01"
    assert conflict_row.resolution.expires == ""
    assert conflicting.standalone_events == ()

    selector = TemporalOperationSelector(
        source_statute="2020/1",
        operation_id=op.op_id,
        supersedes_group_id="group-1",
    )
    superseded = _temporal_account(
        (op,),
        (
            _temporal_event(event_id="commence", effective="2019-01-01"),
            _temporal_event(
                event_id="group-expiry",
                kind="expire",
                expires="2020-01-01",
            ),
            _temporal_event(
                event_id="exact-expiry",
                kind="expire",
                expires="2021-01-01",
                group_id=None,
                selector=selector,
            ),
        ),
    )
    superseded_row = superseded.operation_rows[0]
    assert superseded_row.selected_event_ids() == ("commence", "exact-expiry")
    assert superseded_row.resolution.expires == "2021-01-01"
    assert superseded.standalone_events == ()


def test_explicit_grouped_standalone_event_is_not_inferred_from_match_failure() -> None:
    independent = _temporal_event(
        event_id="independent-expiry",
        kind="expire",
        expires="2020-01-01",
        group_id="unclaimed",
        scope=TemporalScope(
            target_statute=_TEMPORAL_TARGET_STATUTE,
            exact_addresses=(_temporal_address("1"),),
        ),
        binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
    )
    standalone = _temporal_account((), (independent,))
    assert tuple(item.event_id for item in standalone.standalone_events) == (
        "independent-expiry",
    )

    op = _temporal_operation()
    invalid_exact = _temporal_event(
        event_id="wrong-scope",
        effective="2019-01-01",
        group_id=None,
        scope=TemporalScope(
            target_statute=_TEMPORAL_TARGET_STATUTE,
            exact_addresses=(_temporal_address("9"),),
        ),
        selector=TemporalOperationSelector(
            source_statute="2020/1",
            operation_id=op.op_id,
            supersedes_group_id="group-1",
        ),
    )
    account = _temporal_account(
        (op,),
        (
            _temporal_event(event_id="group-default", effective="2020-01-01"),
            invalid_exact,
        ),
    )
    assert account.operation_rows[0].selected_event_ids() == ("group-default",)
    assert account.operation_rows[0].resolution.effective == "2020-01-01"
    assert account.invalid_event_ids == ("wrong-scope",)
    assert account.standalone_events == ()


def test_unmatched_group_event_is_withheld_and_cannot_expire_all_state() -> None:
    address = _temporal_address("1")
    base = IRStatute(
        statute_id=_TEMPORAL_TARGET_STATUTE,
        title="Temporal selection",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="Must remain active.",
                ),
            ),
        ),
    )
    event = _temporal_event(
        event_id="typo-group-expiry",
        kind="expire",
        expires="2020-01-01",
        group_id="missing-operation-group",
    )

    account = _temporal_account((), (event,))
    assert account.standalone_events == ()
    assert account.invalid_event_ids == ("typo-group-expiry",)
    assert account.selection_diagnostics[0].kind == (
        "temporal_group_event_unmatched"
    )

    compiled = compile_timelines_ex(
        base,
        [],
        base_date="2019-01-01",
        temporal_events=(event,),
    )
    assert [
        (
            version.effective,
            version.expires,
            version.content.text if version.content is not None else None,
        )
        for version in compiled.timelines[address].versions
    ] == [("2019-01-01", "", "Must remain active.")]
    assert any(
        issue.kind == "temporal_group_event_unmatched"
        for issue in compiled.issues
    )


def test_unsuperseded_exact_group_date_and_input_permutations_are_owned() -> None:
    first = _temporal_operation(op_id="first", label="1", sequence=1)
    second = _temporal_operation(op_id="second", label="2", sequence=2)
    exact = _temporal_event(
        event_id="exact-first",
        effective="2019-06-01",
        group_id=None,
        selector=TemporalOperationSelector(
            source_statute="2020/1",
            operation_id="first",
            supersedes_group_id="group-1",
        ),
    )
    grouped = _temporal_event(event_id="group-default", effective="2020-01-01")

    def signature(
        ops: tuple[LegalOperation, ...],
        events: tuple[TemporalEvent, ...],
    ) -> tuple[tuple[str, tuple[str, ...], str], ...]:
        account = _temporal_account(ops, events)
        return tuple(
            sorted(
                (
                    row.operation.op_id,
                    row.selected_event_ids(),
                    row.resolution.effective,
                )
                for row in account.operation_rows
            )
        )

    expected = (
        ("first", ("exact-first",), "2019-06-01"),
        ("second", ("group-default",), "2020-01-01"),
    )
    for op_order in permutations((first, second)):
        for event_order in permutations((grouped, exact)):
            assert signature(tuple(op_order), tuple(event_order)) == expected

    unsuperseded = _temporal_account(
        (first,),
        (
            grouped,
            _temporal_event(
                event_id="exact-without-supersession",
                effective="2019-01-01",
                group_id=None,
                selector=TemporalOperationSelector(
                    source_statute="2020/1",
                    operation_id="first",
                ),
            ),
        ),
    )
    assert unsuperseded.operation_rows[0].selected_event_ids() == ()
    assert unsuperseded.selection_diagnostics[0].kind == (
        "temporal_operation_selector_conflict"
    )


def test_compatible_selected_event_order_and_applicability_are_canonical() -> None:
    op = _temporal_operation()
    first = ScopePredicate(
        dimension="territory",
        includes=frozenset({"AX"}),
    )
    second = ScopePredicate(
        dimension="territory",
        includes=frozenset({"FI"}),
    )
    events = (
        _temporal_event(
            event_id="z-applicability",
            kind="set_applicability",
            scope=TemporalScope(
                target_statute=_TEMPORAL_TARGET_STATUTE,
                predicates=(second,),
            ),
        ),
        _temporal_event(
            event_id="a-applicability",
            kind="set_applicability",
            scope=TemporalScope(
                target_statute=_TEMPORAL_TARGET_STATUTE,
                predicates=(first,),
            ),
        ),
    )

    signatures = {
        (
            account.operation_rows[0].selected_event_ids(),
            account.operation_rows[0].resolution.applicability,
        )
        for event_order in permutations(events)
        for account in (_temporal_account((op,), tuple(event_order)),)
    }

    assert signatures == {
        (
            ("a-applicability", "z-applicability"),
            (first, second),
        )
    }


def test_account_proves_operation_input_coverage_and_selector_addressability() -> None:
    first = _temporal_operation(op_id="duplicate", label="1", sequence=1)
    second = _temporal_operation(op_id="duplicate", label="2", sequence=2)
    unaddressable = _temporal_operation(
        op_id="",
        label="3",
        sequence=3,
        group_id=None,
        source=OperationSource(statute_id=""),
    )

    account = _temporal_account((first, second, unaddressable), ())

    assert len(account.operation_inputs) == 3
    assert len(account.operation_rows) == 3
    assert account.duplicate_operation_selector_keys == (
        account.operation_rows[0].identity.selector_key,
    )
    assert account.unaddressable_operation_identities == (
        account.operation_rows[2].identity,
    )
    assert tuple(
        issue.kind for issue in account.identity_diagnostics
    ) == (
        "temporal_operation_identity_duplicate",
        "temporal_operation_identity_unaddressable",
    )
    with pytest.raises(ValueError, match="exactly one row"):
        replace(account, operation_rows=account.operation_rows[:-1])
    compiled = compile_timelines_ex(
        _temporal_base(),
        [first, second, unaddressable],
        base_date="2019-01-01",
    )
    assert {
        issue.kind for issue in compiled.issues
    }.issuperset(
        {
            "temporal_operation_identity_duplicate",
            "temporal_operation_identity_unaddressable",
        }
    )


def test_duplicate_operation_witnesses_preserve_ordinal_target_identity() -> None:
    first = replace(
        _temporal_operation(op_id="duplicate", sequence=1),
        target=LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 1),),
        ),
    )
    second = replace(
        _temporal_operation(op_id="duplicate", sequence=1),
        target=LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 2),),
        ),
    )

    forward = _temporal_account((first, second), ())
    reverse = _temporal_account((second, first), ())

    assert forward.identity_diagnostics == reverse.identity_diagnostics
    issue = forward.identity_diagnostics[0]
    assert issue.kind == "temporal_operation_identity_duplicate"
    assert "section:1[ordinals:0=1]" in issue.message
    assert "section:1[ordinals:0=2]" in issue.message
    assert issue.message.index("0=1") < issue.message.index("0=2")


def test_d7_consumes_destination_scoped_exact_selection_without_rematching() -> None:
    source_address = _temporal_address("1")
    destination = _temporal_address("2")
    base = IRStatute(
        statute_id=_TEMPORAL_TARGET_STATUTE,
        title="Temporal selection",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="Moves to section 2.",
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="renumber",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=source_address,
        destination=destination,
        source=OperationSource(statute_id="2020/1"),
        group_id="original-group",
    )
    event = _temporal_event(
        event_id="destination-only",
        effective="2020-01-01",
        group_id="cross-act",
        scope=TemporalScope(
            target_statute=_TEMPORAL_TARGET_STATUTE,
            exact_addresses=(destination,),
        ),
        selector=TemporalOperationSelector(
            source_statute="2020/1",
            operation_id="renumber",
        ),
    )

    compiled = compile_timelines_ex(
        base,
        [op],
        base_date="2019-01-01",
        temporal_events=(event,),
    )

    assert destination in compiled.timelines
    assert not any(
        issue.kind == "commencement_op_without_temporal_authorization"
        for issue in compiled.issues
    )


def test_contingent_temporal_status_and_source_mismatch_stay_typed() -> None:
    op = _temporal_operation(
        source=OperationSource(
            statute_id="2020/1",
            effective="2020-01-01",
        )
    )
    event = _temporal_event(
        event_id="pending",
        activation_rule=ActivationRule(
            kind=PENDING_CONDITION_KIND,
            condition_ref="external-condition",
        ),
    )

    account = _temporal_account((op,), (event,))
    row = account.operation_rows[0]

    assert row.resolution.matched is True
    assert row.resolution.effective == ""
    assert row.resolution.has_contingent is True
    assert (
        row.source_stamp_agreement.disposition
        is TemporalSourceStampAgreementDisposition.MISMATCH
    )
    assert row.source_stamp_agreement.mismatched_fields == (
        TemporalSourceStampField.EFFECTIVE,
    )
    compiled = compile_timelines_ex(
        _temporal_base(),
        [op],
        base_date="2019-01-01",
        temporal_events=(event,),
    )
    assert op.target not in compiled.timelines
    assert any(
        issue.kind == "skipped_contingent_unresolved"
        for issue in compiled.issues
    )
