"""Selected legal-state cut and pure assembly (materialization contract §5-§12).

Real-path subjects use the archived ``2023/127`` base and the controlled
checked-source histories of ``test_verified_checked_parent_timeline_compilation``
(the separate protected-family setup guard disabled there, as in that file).
The compatibility base title is the ``Unknown`` default, so the honest real
value is a BODY_FRAGMENT. Its checked-base slot is asserted by these tests;
the one src minter (the Finnish checked-origin adapter) is exercised through
the farchive main-XML census tests. None of this is genesis, a checked origin,
or a protected W2D positive.
"""

import ast
from collections.abc import Iterator
from itertools import permutations
from types import MappingProxyType
from typing import Any, Literal
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

import lawvm.core.selected_legal_state_cut as owner
from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedClosureRefusalCode,
    AddressClosedClosureUnavailable,
    AddressClosedForestInput,
    AddressClosedLegalStateValue,
    AttachmentCompleteness,
    LegalStateScope,
    TitleNotEstablished,
    close_address_closed_legal_state,
    same_address_closed_legal_value,
)
from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    IRStatute,
    LegalAddress,
    ProvisionVersion,
    ProvisionWriteOrigin,
)
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline_occurrence import TimelineProducedVersionOutputRole as Role
from lawvm.core.selected_legal_state_cut import (
    BaseOriginMode,
    BaseOriginUnavailable,
    CandidateDisposition,
    CheckedBaseLegalState,
    HistoryNotCompiled,
    LocusOutcome,
    MaterializationCompleted,
    MaterializationUnavailable,
    MaterializationWithheld,
    SelectedLegalStateOutcome,
    SelectedLegalStatePrerequisite,
    SelectedLegalStateRequest,
    SnapshotRelationKind,
    check_selected_legal_state as _public_check_selected_legal_state,
    compute_selected_legal_state as _public_compute_selected_legal_state,
)
from lawvm.core.required_effect_influence_adjudication import (
    RequiredEffectInfluenceAdjudication,
)
from lawvm.core.timeline_results import (
    TimelineIssue,
    TimelineRequiredEffectInfluence,
    VerifiedParentReceivingSubject,
    VerifiedTimelineCompilation,
)
from tests.test_verified_checked_parent_timeline_compilation import _run

_ASSERTED_ORIGIN = "test-asserted-base-origin:archived-2023-127-body"


def _receiving_args(request: SelectedLegalStateRequest) -> dict[str, object]:
    subject = request.receiving_subject
    if (
        subject is not None
        and type(request.history) is VerifiedTimelineCompilation
        and request.history.parent_output_binding is not None
    ):
        return {"receiving_original": subject.original, "receiving_base": subject.base}
    return {}


def _compute_selected_legal_state(
    request: SelectedLegalStateRequest,
    *,
    influence_adjudications: tuple[RequiredEffectInfluenceAdjudication, ...] = (),
) -> SelectedLegalStateOutcome:
    if _receiving_args(request):
        return owner._compute_selected_legal_state_admitted(
            request, influence_adjudications=influence_adjudications
        )
    return _public_compute_selected_legal_state(
        request, influence_adjudications=influence_adjudications
    )


def _check_selected_legal_state(
    request: SelectedLegalStateRequest,
    outcome: SelectedLegalStateOutcome,
    *,
    influence_adjudications: tuple[RequiredEffectInfluenceAdjudication, ...] = (),
) -> tuple[str, ...]:
    if _receiving_args(request):
        return owner._check_selected_legal_state_admitted(
            request, outcome, influence_adjudications=influence_adjudications
        )
    return _public_check_selected_legal_state(
        request,
        outcome,
        influence_adjudications=influence_adjudications,
    )


# Existing test bodies exercise the owning path through these boundary-aware
# wrappers; direct public requests remain negative coverage in the production
# implementation.
compute_selected_legal_state = _compute_selected_legal_state
check_selected_legal_state = _check_selected_legal_state


@dataclass(frozen=True)
class _Subject:
    compiled: VerifiedTimelineCompilation
    base: IRStatute
    served_body: IRNode
    receiving_subject: VerifiedParentReceivingSubject | None


def _capture(control: Literal["single", "dependent"]) -> _Subject:
    with pytest.MonkeyPatch.context() as monkeypatch:
        run = _run(monkeypatch, control=control)
    return _Subject(
        run.compiled,
        run.query.base,
        run.materialization.statute.body,
        run.materialization.receiving_subject,
    )


@pytest.fixture(scope="module")
def single() -> Iterator[_Subject]:
    yield _capture("single")


@pytest.fixture(scope="module")
def dependent() -> Iterator[_Subject]:
    yield _capture("dependent")


def _forest(base: IRStatute, scope: LegalStateScope, body: IRNode | None = None) -> AddressClosedForestInput:
    return AddressClosedForestInput(
        work_reference=base.statute_id,
        expression_reference=f"{base.statute_id}@fin",
        scope=scope,
        title=TitleNotEstablished(reason="compatibility base title default"),
        body=base.body if body is None else body,
        attachments=base.supplements,
        attachment_completeness=AttachmentCompleteness.UNRESOLVED,
        documentary=(),
    )


def _fragment(base: IRStatute, body: IRNode | None = None) -> AddressClosedLegalStateValue:
    outcome = close_address_closed_legal_state(_forest(base, LegalStateScope.BODY_FRAGMENT, body))
    assert type(outcome) is AddressClosedClosureProduced
    return outcome.value


def _asserted(value: AddressClosedLegalStateValue) -> CheckedBaseLegalState:
    """Test-asserted base-origin premise, not the Finnish checked-origin adapter's."""

    return CheckedBaseLegalState(
        value=value, origin_mode=BaseOriginMode.IMPORTED_SNAPSHOT, origin_root=_ASSERTED_ORIGIN
    )


def _request(
    subject: _Subject,
    instant: str,
    *,
    base: CheckedBaseLegalState | BaseOriginUnavailable | None = None,
    scope: LegalStateScope = LegalStateScope.BODY_FRAGMENT,
) -> SelectedLegalStateRequest:
    if base is None:
        base = _asserted(_fragment(subject.base))
    return SelectedLegalStateRequest(
        work_id=subject.base.statute_id,
        instant=instant,
        scope=scope,
        base=base,
        history=subject.compiled,
        receiving_subject=subject.receiving_subject,
    )


def test_real_compatibility_base_is_no_full_work_value() -> None:
    """The real base carries the default title and no attachment claim."""

    archive = Path(__file__).resolve().parents[1] / "data" / "finlex.farchive"
    if not archive.exists():
        pytest.skip("archived base data/finlex.farchive missing")
    with pytest.MonkeyPatch.context() as monkeypatch:
        base = _run(monkeypatch).query.base
    assert base.title == "Unknown"
    outcome = close_address_closed_legal_state(_forest(base, LegalStateScope.FULL_WORK))
    assert type(outcome) is AddressClosedClosureUnavailable
    assert {refusal.code for refusal in outcome.refusals} == {
        AddressClosedClosureRefusalCode.TITLE_NOT_ESTABLISHED,
        AddressClosedClosureRefusalCode.ATTACHMENTS_UNRESOLVED,
    }


def test_controlled_history_assembles_one_fragment_value_that_the_checker_accepts(single: _Subject) -> None:
    request = _request(single, "2100-01-01")
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationCompleted
    assert check_selected_legal_state(request, outcome) == ()
    by_label = {row.address.path[-1][1] if row.address.path else "facet": row for row in outcome.cut.loci}
    assert by_label["3"].outcome is LocusOutcome.SELECTED_VERSION
    assert by_label["4"].outcome is LocusOutcome.SELECTED_VERSION
    assert {by_label[label].outcome for label in ("1", "5", "6")} == {LocusOutcome.RETAIN_BASE_STATE}
    assert by_label["facet"].outcome is LocusOutcome.OUTSIDE_QUERY_SCOPE
    assert [c.disposition for c in by_label["3"].candidates] == [
        CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION,
        CandidateDisposition.ELIGIBLE_SELECTED,
    ]
    # Every candidate occurrence has exactly one disposition.
    assert sum(len(row.candidates) for row in outcome.cut.loci) == sum(
        len(timeline.versions) for timeline in single.compiled.timelines.values()
    )
    assert outcome.relations.relations == ()
    value = outcome.value
    assert value.scope is LegalStateScope.BODY_FRAGMENT
    # Structural sharing: unchanged sections are the base objects themselves.
    for position in (0, 3, 4):
        assert value.body.children[position] is single.base.body.children[position]
    # Comparison evidence only: the incumbent served body has the same tree.
    assert value.body == single.served_body


def test_modern_parent_rejects_replaced_issue_population(single: _Subject) -> None:
    replaced_history = replace(
        single.compiled,
        issues=(TimelineIssue(kind="temporal_event_not_matched", message="forged issue"),),
    )
    request = replace(
        _request(single, "2100-01-01"),
        history=replaced_history,
    )
    assert owner.selected_legal_state_prerequisites(request) == (
        SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,
    )
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationUnavailable


def test_modern_parent_does_not_use_run_local_diagnostics_as_eligibility(single: _Subject) -> None:
    original_issues = single.compiled.issues
    object.__setattr__(
        single.compiled,
        "issues",
        (TimelineIssue(kind="temporal_event_not_matched", message="forged blocking diagnostic"),),
    )
    try:
        request = _request(single, "2100-01-01")
        assert owner._selected_legal_state_prerequisites_bound(request) == ()
        outcome = compute_selected_legal_state(request)
        assert type(outcome) is MaterializationCompleted
        assert check_selected_legal_state(request, outcome) == ()
    finally:
        object.__setattr__(single.compiled, "issues", original_issues)


def test_public_receiving_subject_rejects_mutated_finish_map(single: _Subject) -> None:
    bundle = single.compiled.finish_bundle
    original_timelines = bundle.timelines
    object.__setattr__(bundle, "timelines", {})
    try:
        with pytest.raises(ValueError, match="frozen|serving map|product"):
            VerifiedParentReceivingSubject(
                compiled=single.compiled,
                original=single.receiving_subject.original
                if single.receiving_subject is not None
                else pytest.fail("real parent did not retain receiving custody"),
                base=single.base,
                serving_timelines=single.compiled.timelines,
            )
    finally:
        object.__setattr__(bundle, "timelines", original_timelines)


def test_public_receiving_subject_rejects_foreign_full_base(single: _Subject) -> None:
    subject = single.receiving_subject
    assert subject is not None
    foreign_bases = (
        IRStatute(
            statute_id=single.base.statute_id,
            title=single.base.title + " (forged)",
            body=single.base.body,
            supplements=single.base.supplements,
            metadata=single.base.metadata,
        ),
        IRStatute(
            statute_id=single.base.statute_id,
            title=single.base.title,
            body=single.base.body,
            supplements=single.base.supplements
            + (IRNode(kind=IRNodeKind.CONTENT, text="forged supplement"),),
            metadata=single.base.metadata,
        ),
    )
    for foreign in foreign_bases:
        with pytest.raises(ValueError, match="full base custody"):
            VerifiedParentReceivingSubject(
                compiled=single.compiled,
                original=subject.original,
                base=foreign,
                serving_timelines=subject.serving_timelines,
            )


def test_public_selected_state_does_not_re_admit_mutated_original(single: _Subject) -> None:
    subject = single.receiving_subject
    assert subject is not None
    prepared = subject.original.prepared_input_relation
    assert prepared is not None
    original_date = prepared.base_date
    object.__setattr__(prepared, "base_date", "2099-01-01")
    try:
        request = _request(single, "2100-01-01")
        outcome = _public_compute_selected_legal_state(request)
        assert outcome == MaterializationUnavailable(
            prerequisites=(SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,),
            cut=None,
        )
        assert _public_check_selected_legal_state(request, outcome) == ()
    finally:
        object.__setattr__(prepared, "base_date", original_date)


def test_public_parent_rejects_substituted_subject_instance(single: _Subject) -> None:
    subject = single.receiving_subject
    assert subject is not None
    substituted = VerifiedParentReceivingSubject(
        compiled=subject.compiled,
        original=subject.original,
        base=subject.base,
        serving_timelines=subject.serving_timelines,
    )
    assert substituted is not subject
    request = replace(
        _request(single, "2100-01-01"),
        receiving_subject=substituted,
    )
    outcome = _public_compute_selected_legal_state(request)
    assert outcome == MaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,),
        cut=None,
    )


def test_receiving_subject_replace_rechecks_snapshot_without_public_admission(
    single: _Subject,
) -> None:
    """Mechanical reconstruction reruns custody checks; it is not admission."""

    subject = single.receiving_subject
    assert subject is not None
    supplied_map = dict(subject.serving_timelines)
    reconstructed = replace(subject, serving_timelines=supplied_map)
    assert reconstructed is not subject
    assert type(reconstructed.serving_timelines) is MappingProxyType
    supplied_map.clear()
    assert dict(reconstructed.serving_timelines) == dict(subject.serving_timelines)

    with pytest.raises(ValueError, match="serving map"):
        replace(subject, serving_timelines={})

    public_request = replace(
        _request(single, "2100-01-01"), receiving_subject=reconstructed
    )
    assert _public_compute_selected_legal_state(public_request) == MaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,),
        cut=None,
    )


def test_public_parent_rejects_forged_checked_base_value_and_root(single: _Subject) -> None:
    subject = single.receiving_subject
    assert subject is not None
    honest = _request(single, "2100-01-01")
    checked_base = honest.base
    assert type(checked_base) is CheckedBaseLegalState
    from copy import copy

    from lawvm.core.address_closed_legal_state import (
        _value_root,
        address_closed_legal_value_root,
    )

    forged_state = copy(checked_base.value.state)
    forged_expression = forged_state.expression_reference + "-FORGED"
    object.__setattr__(forged_state, "expression_reference", forged_expression)
    object.__setattr__(
        forged_state,
        "value_root",
        _value_root(
            forged_state.work_reference,
            forged_expression,
            forged_state.compartments,
            forged_state.loci,
        ),
    )
    forged_value = copy(checked_base.value)
    object.__setattr__(forged_value, "state", forged_state)
    object.__setattr__(
        forged_value,
        "value_root",
        address_closed_legal_value_root(
            scope=forged_value.scope,
            work_reference=forged_state.work_reference,
            expression_reference=forged_expression,
            loci=forged_state.loci,
        ),
    )
    forged_base = copy(checked_base)
    object.__setattr__(forged_base, "value", forged_value)
    request = replace(honest, base=forged_base)
    outcome = _public_compute_selected_legal_state(request)
    assert outcome == MaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,),
        cut=None,
    )
    from lawvm.core.address_occupancy_materialization import (
        AddressOccupancyMaterializationUnavailable,
        compute_address_occupancy_legal_state,
    )

    occupancy = compute_address_occupancy_legal_state(request)
    assert occupancy == AddressOccupancyMaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,),
        cut=None,
    )


def test_modern_parent_uses_owned_snapshot_after_map_mutation(single: _Subject) -> None:
    request = _request(single, "2100-01-01")
    bundle = single.compiled.finish_bundle
    original_timelines = bundle.timelines
    object.__setattr__(bundle, "timelines", {})
    try:
        outcome = compute_selected_legal_state(request)
    finally:
        object.__setattr__(bundle, "timelines", original_timelines)
    assert type(outcome) is MaterializationCompleted
    assert outcome.value.body == single.served_body


def test_zero_output_query_is_completed_and_equals_the_base(single: _Subject) -> None:
    request = _request(single, "2099-12-31")
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationCompleted
    assert check_selected_legal_state(request, outcome) == ()
    assert same_address_closed_legal_value(outcome.value, _fragment(single.base))
    assert {row.outcome for row in outcome.cut.loci} == {
        LocusOutcome.RETAIN_BASE_STATE,
        LocusOutcome.OUTSIDE_QUERY_SCOPE,
    }
    later = compute_selected_legal_state(_request(single, "2100-01-01"))
    assert type(later) is MaterializationCompleted
    assert not same_address_closed_legal_value(outcome.value, later.value)


def test_unresolved_equal_rank_locus_is_withheld_not_zero_output() -> None:
    """Synthetic subject rows: an unresolved frontier never completes."""

    node = IRNode(kind=IRNodeKind.SECTION, label="1")
    base_version = ProvisionVersion(effective="0000-00-00", content=node)
    one = ProvisionVersion(
        effective="2100-01-01", content=replace(node, text="a"), snapshot_ownership="complete_subtree"
    )
    two = ProvisionVersion(
        effective="2100-01-01", content=replace(node, text="b"), snapshot_ownership="complete_subtree"
    )

    def row(*versions: ProvisionVersion) -> owner._SubjectLocus:
        roles = (Role.BASE_STRUCTURAL_SEED,) + (Role.OPERATION_PRIMARY,) * (len(versions) - 1)
        return owner._SubjectLocus(
            work_id="test/work/1",
            address=LegalAddress(path=(("section", "1"),)),
            state_locus="body:0",
            crosswalk_reasons=(),
            base_node=node,
            base_title=None,
            candidates=tuple(
                owner._SubjectCandidate(
                    output_occurrence_id=f"sha256:{index}", role=role, enriched=False, version=version
                )
                for index, (role, version) in enumerate(zip(roles, versions, strict=True))
            ),
        )

    zero = row(base_version)
    unresolved = row(base_version, one, two)
    for subject in (zero, unresolved):
        assert owner._select_locus(subject, "2100-01-01") == owner._check_locus(subject, "2100-01-01")
    assert owner._select_locus(zero, "2100-01-01").outcome is LocusOutcome.RETAIN_BASE_STATE
    withheld = owner._select_locus(unresolved, "2100-01-01")
    assert withheld.outcome is LocusOutcome.WITHHELD_AMBIGUOUS
    assert [c.disposition for c in withheld.candidates] == [
        CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION,
        CandidateDisposition.WITHHELD_CONFLICT,
        CandidateDisposition.WITHHELD_CONFLICT,
    ]


def _repeal_row(
    *,
    action: StructuralAction = StructuralAction.REPEAL,
    source: OperationSource | None = None,
    landed: LegalAddress | None = None,
    omit_source: bool = False,
) -> owner._SubjectLocus:
    address = LegalAddress(path=(("section", "1"),))
    node = IRNode(kind=IRNodeKind.SECTION, label="1")
    repeal_source = source or OperationSource(
        statute_id="2099/17",
        title="Synthetic repeal",
        raw_text="kumotaan 1 §",
    )
    origin = ProvisionWriteOrigin(
        op_id="op-repeal",
        action=action,
        original_target=address,
        landed_target=landed or address,
    )
    return owner._SubjectLocus(
        work_id="test/work/1",
        address=address,
        state_locus="body:0",
        crosswalk_reasons=(),
        base_node=node,
        base_title=None,
        candidates=(
            owner._SubjectCandidate(
                output_occurrence_id="sha256:base",
                role=Role.BASE_STRUCTURAL_SEED,
                enriched=False,
                version=ProvisionVersion(effective="0000-00-00", content=node),
            ),
            owner._SubjectCandidate(
                output_occurrence_id="sha256:repeal",
                role=Role.OPERATION_PRIMARY,
                enriched=False,
                version=ProvisionVersion(
                    effective="2100-01-01",
                    content=None,
                    source=None if omit_source else repeal_source,
                    replay_origin=origin,
                ),
            ),
        ),
    )


def test_exact_permanent_repeal_is_a_vacant_locus_not_an_unavailable_fact() -> None:
    row = _repeal_row()

    selected = owner._select_locus(row, "2100-01-01")

    assert selected == owner._check_locus(row, "2100-01-01")
    assert selected.outcome is LocusOutcome.VACANT
    assert selected.reasons == ("exact_permanent_whole_node_repeal",)
    assert [c.disposition for c in selected.candidates] == [
        CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION,
        CandidateDisposition.ELIGIBLE_SELECTED,
    ]


def test_forged_or_non_exact_deletion_is_not_a_vacancy() -> None:
    wrong_action = owner._select_locus(
        _repeal_row(action=StructuralAction.REPLACE),
        "2100-01-01",
    )
    assert wrong_action.outcome is LocusOutcome.UNAVAILABLE
    assert "negative_snapshot" in next(
        c.reasons
        for c in wrong_action.candidates
        if c.output_occurrence_id == "sha256:repeal"
    )

    no_source = owner._select_locus(
        _repeal_row(omit_source=True),
        "2100-01-01",
    )
    assert no_source.outcome is LocusOutcome.UNAVAILABLE
    assert "negative_snapshot" in next(
        c.reasons
        for c in no_source.candidates
        if c.output_occurrence_id == "sha256:repeal"
    )

    wrong_landing = owner._select_locus(
        _repeal_row(
            landed=LegalAddress(path=(("section", "2"),)),
        ),
        "2100-01-01",
    )
    assert wrong_landing.outcome is LocusOutcome.UNAVAILABLE
    assert "negative_snapshot" in next(
        c.reasons
        for c in wrong_landing.candidates
        if c.output_occurrence_id == "sha256:repeal"
    )


def test_exact_vacancy_withholds_the_completed_value(
    single: _Subject,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _repeal_row()
    monkeypatch.setattr(
        owner,
        "_subject",
        lambda _request, _base, _history: owner._Subject(
            loci=(row,),
            active_influence_roots=(),
        ),
    )
    request = _request(single, "2100-01-01")

    outcome = compute_selected_legal_state(request)

    assert type(outcome) is MaterializationWithheld
    assert outcome.relations is None
    assert outcome.cut is not None
    assert outcome.cut.loci[0].outcome is LocusOutcome.VACANT
    assert check_selected_legal_state(request, outcome) == ()


def test_checker_rejects_a_forged_vacancy_for_a_non_exact_deletion(
    single: _Subject,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _repeal_row(action=StructuralAction.REPLACE)
    monkeypatch.setattr(
        owner,
        "_subject",
        lambda _request, _base, _history: owner._Subject(
            loci=(row,),
            active_influence_roots=(),
        ),
    )
    request = _request(single, "2100-01-01")
    real = compute_selected_legal_state(request)
    assert type(real) is MaterializationUnavailable

    base = request.base
    assert type(base) is CheckedBaseLegalState
    selected = owner._select_locus(row, "2100-01-01")
    forged_cut = owner.selected_legal_state_cut(
        request_root=owner.selected_legal_state_request_root(request),
        base_value_root=base.value.value_root,
        loci=(
            owner._cut_locus(
                selected.address,
                selected.state_locus,
                LocusOutcome.VACANT,
                selected.reasons,
                selected.candidates,
            ),
        ),
        active_influence_roots=(),
    )
    forged = MaterializationWithheld(cut=forged_cut, relations=None)

    errors = check_selected_legal_state(request, forged)
    assert "locus_decision" in errors


def test_selected_read_payload_keeps_a_vacancy_withheld(
    single: _Subject,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.api.selected_read import state_payload_for_outcome

    row = _repeal_row()
    monkeypatch.setattr(
        owner,
        "_subject",
        lambda _request, _base, _history: owner._Subject(
            loci=(row,),
            active_influence_roots=(),
        ),
    )
    request = _request(single, "2100-01-01")
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationWithheld

    payload = state_payload_for_outcome(
        outcome,
        statute_id=request.work_id,
        jurisdiction="fi",
        provision="1 §",
        as_of=request.instant,
        query_type="governing",
        territory=None,
        rendered="",
        provision_found=True,
    )

    assert payload["provision_status"] == "withheld"
    assert payload["text"] == {"rendered": "", "available": False}


def test_same_instant_committed_contribution_overrides_base_seed() -> None:
    """An explicit checked contribution outranks the base seed at its instant."""

    node = IRNode(kind=IRNodeKind.SECTION, label="2")
    origin = CommittedContributionWriteOrigin(
        compiled_occurrence_root="sha256:" + "1" * 64,
        plan_value_root="sha256:" + "2" * 64,
        plan_member_ref="member:1",
        checked_transition_outcome_root="sha256:" + "3" * 64,
        affecting_work_id="2021/194",
        affected_work_id="2021/186",
        resolved_target_path=(("section", "2"),),
        transition_instant="2021-03-11",
        state_revision=0,
        contribution_producer_root="sha256:" + "4" * 64,
    )

    def subject(origin_value: CommittedContributionWriteOrigin) -> owner._SubjectLocus:
        return owner._SubjectLocus(
            work_id="2021/186",
            address=LegalAddress(path=(("section", "2"),)),
            state_locus="body:1",
            crosswalk_reasons=(),
            base_node=node,
            base_title=None,
            candidates=(
                owner._SubjectCandidate(
                    output_occurrence_id="sha256:base",
                    role=Role.BASE_STRUCTURAL_SEED,
                    enriched=False,
                    version=ProvisionVersion(effective="2021-03-11", content=node),
                ),
                owner._SubjectCandidate(
                    output_occurrence_id="sha256:amended",
                    role=Role.COMMITTED_CONTRIBUTION_PRIMARY,
                    enriched=False,
                    version=ProvisionVersion(
                        effective="2021-03-11",
                        content=replace(node, text="amended"),
                        snapshot_ownership="complete_subtree",
                        replay_origin=origin_value,
                    ),
                ),
            ),
        )

    row = subject(origin)
    selected = owner._select_locus(row, "2021-12-31")
    assert selected == owner._check_locus(row, "2021-12-31")
    assert selected.outcome is LocusOutcome.SELECTED_VERSION
    assert selected.reasons == ()
    rule_id = owner.FI_SELECTED_CUT_COMMITTED_CONTRIBUTION_OVERRIDES_BASE_V1
    assert {
        candidate.output_occurrence_id: (candidate.disposition, candidate.reasons)
        for candidate in selected.candidates
    } == {
        "sha256:base": (
            CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION,
            (rule_id,),
        ),
        "sha256:amended": (
            CandidateDisposition.ELIGIBLE_SELECTED,
            (rule_id,),
        ),
    }

    wrong_work = replace(origin, affected_work_id="2021/999")
    withheld = owner._select_locus(subject(wrong_work), "2021-12-31")
    assert withheld.outcome is LocusOutcome.WITHHELD_AMBIGUOUS
    assert withheld.reasons == ("equal_rank_frontier",)


def test_complete_ancestor_masks_same_instant_retained_base_descendant() -> None:
    """A complete subtree replacement also masks the base state at its instant."""

    ancestor_address = LegalAddress(path=(("section", "2"),))
    descendant_address = LegalAddress(
        path=(("section", "2"), ("subsection", "1"))
    )

    def source(
        address: LegalAddress,
        locus: str,
        role: Role,
        occurrence_id: str,
    ) -> owner._SubjectLocus:
        return owner._SubjectLocus(
            work_id="2021/186",
            address=address,
            state_locus=locus,
            crosswalk_reasons=(),
            base_node=None,
            base_title=None,
            candidates=(
                owner._SubjectCandidate(
                    output_occurrence_id=occurrence_id,
                    role=role,
                    enriched=False,
                    version=ProvisionVersion(
                        effective="2021-03-11",
                        content=IRNode(kind=IRNodeKind.SECTION, label="2"),
                    ),
                ),
            ),
        )

    def relation(descendant_outcome: LocusOutcome) -> SnapshotRelationKind:
        cut = owner.selected_legal_state_cut(
            request_root="r",
            base_value_root="b",
            loci=(
                owner._cut_locus(
                    ancestor_address,
                    "body:1",
                    LocusOutcome.SELECTED_VERSION,
                    (),
                    (
                        owner.CutCandidate(
                            output_occurrence_id="sha256:ancestor",
                            disposition=CandidateDisposition.ELIGIBLE_SELECTED,
                            reasons=(),
                        ),
                    ),
                ),
                owner._cut_locus(
                    descendant_address,
                    "body:1/1",
                    descendant_outcome,
                    (),
                    (
                        owner.CutCandidate(
                            output_occurrence_id="sha256:descendant",
                            disposition=CandidateDisposition.ELIGIBLE_SELECTED,
                            reasons=(),
                        ),
                    ),
                ),
            ),
            active_influence_roots=(),
        )
        subject = owner._Subject(
            loci=(
                source(
                    ancestor_address,
                    "body:1",
                    Role.OPERATION_PRIMARY,
                    "sha256:ancestor",
                ),
                source(
                    descendant_address,
                    "body:1/1",
                    Role.BASE_STRUCTURAL_SEED,
                    "sha256:descendant",
                ),
            ),
            active_influence_roots=(),
        )
        (row,) = owner._relate(cut, subject).relations
        return row.kind

    assert (
        relation(LocusOutcome.RETAIN_BASE_STATE)
        is SnapshotRelationKind.COMPLETE_ANCESTOR_MASKS_DESCENDANT
    )
    assert (
        relation(LocusOutcome.SELECTED_VERSION)
        is SnapshotRelationKind.CONFLICT_WITHHELD
    )


def test_later_complete_snapshot_supersedes_and_each_instant_has_its_own_value(dependent: _Subject) -> None:
    first = compute_selected_legal_state(_request(dependent, "2101-06-01"))
    second = compute_selected_legal_state(_request(dependent, "2102-01-01"))
    assert type(first) is MaterializationCompleted and type(second) is MaterializationCompleted
    for instant, outcome in (("2101-06-01", first), ("2102-01-01", second)):
        assert check_selected_legal_state(_request(dependent, instant), outcome) == ()
    assert not same_address_closed_legal_value(first.value, second.value)
    section_3 = next(row for row in second.cut.loci if row.address.path == (("section", "3"),))
    assert [c.disposition for c in section_3.candidates][-1] is CandidateDisposition.ELIGIBLE_SELECTED
    assert second.value.body == dependent.served_body


def test_history_locus_without_base_topology_is_unavailable(single: _Subject) -> None:
    """A checked base that lacks a history locus gives no placement to assemble."""

    narrowed = _fragment(single.base, replace(single.base.body, children=single.base.body.children[:-1]))
    request = _request(single, "2100-01-01", base=_asserted(narrowed))
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationUnavailable
    assert outcome.prerequisites == (SelectedLegalStatePrerequisite.LOCUS_UNAVAILABLE,)
    assert outcome.cut is not None
    orphan = next(row for row in outcome.cut.loci if row.address.path == (("section", "6"),))
    assert orphan.outcome is LocusOutcome.UNAVAILABLE and orphan.reasons == ("missing_topology",)
    assert check_selected_legal_state(request, outcome) == ()


def test_missing_prerequisites_are_named_and_never_positive(single: _Subject) -> None:
    unavailable = BaseOriginUnavailable(evidence_root="sha256:account")
    premise_only = SelectedLegalStateRequest(
        work_id="2023/127",
        instant="2100-01-01",
        scope=LegalStateScope.FULL_WORK,
        base=unavailable,
        history=HistoryNotCompiled(),
    )
    outcome = compute_selected_legal_state(premise_only)
    assert type(outcome) is MaterializationUnavailable
    assert outcome.prerequisites == (
        SelectedLegalStatePrerequisite.MISSING_CHECKED_BASE_ORIGIN,
        SelectedLegalStatePrerequisite.HISTORY_NOT_COMPILED,
    )
    assert check_selected_legal_state(premise_only, outcome) == ()
    missing_base = _request(single, "2100-01-01", base=unavailable)
    assert compute_selected_legal_state(missing_base) == MaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.MISSING_CHECKED_BASE_ORIGIN,), cut=None
    )
    # A fragment base cannot fill the full-work slot the protected consumer asks for.
    fragment_in_full = _request(single, "2100-01-01", scope=LegalStateScope.FULL_WORK)
    assert compute_selected_legal_state(fragment_in_full) == MaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.BASE_SCOPE_MISMATCH,), cut=None
    )


def test_history_compiled_against_another_base_is_unavailable(single: _Subject) -> None:
    first = single.base.body.children[0]
    edited = replace(first, children=(*first.children, IRNode(kind=first.children[-1].kind, text="lisätty")))
    other = _fragment(single.base, replace(single.base.body, children=(edited, *single.base.body.children[1:])))
    request = _request(single, "2100-01-01", base=_asserted(other))
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationUnavailable
    assert outcome.cut is not None
    section_1 = next(row for row in outcome.cut.loci if row.address.path == (("section", "1"),))
    assert section_1.reasons == ("history_base_mismatch",)
    assert check_selected_legal_state(request, outcome) == ()


def test_checker_is_independent_of_selector_relation_and_assembly(
    single: _Subject, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = _request(single, "2100-01-01")
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationCompleted
    zero = compute_selected_legal_state(_request(single, "2099-12-31"))
    assert type(zero) is MaterializationCompleted

    def poisoned(*args: object, **kwargs: object) -> None:
        raise AssertionError("checker called a producer step")

    for name in (
        "_select_locus",
        "_selected_outcome",
        "_relate",
        "_assemble",
        "_install",
        "close_address_closed_legal_state",
    ):
        monkeypatch.setattr(owner, name, poisoned)
    assert check_selected_legal_state(request, outcome) == ()
    # Coherently rehashed substitutions still fail on the relation they break.
    assert "value_root" in check_selected_legal_state(request, replace(outcome, value=zero.value))
    flipped = tuple(
        replace(row, outcome=LocusOutcome.RETAIN_BASE_STATE) if row.outcome is LocusOutcome.SELECTED_VERSION else row
        for row in outcome.cut.loci
    )
    tampered = owner.selected_legal_state_cut(
        request_root=outcome.cut.request_root,
        base_value_root=outcome.cut.base_value_root,
        loci=flipped,
        active_influence_roots=(),
    )
    assert "locus_decision" in check_selected_legal_state(request, replace(outcome, cut=tampered))
    withheld = MaterializationWithheld(cut=outcome.cut, relations=outcome.relations)
    assert "outcome" in check_selected_legal_state(request, withheld)


def test_masking_relation_is_explicit_and_overlay_is_withheld() -> None:
    """Synthetic cut rows over one nested pair: older descendant masked, newer withheld."""

    def cut_row(locus: str, outcome: LocusOutcome) -> owner.CutLocus:
        return owner.CutLocus(
            address=LegalAddress(path=(("section", locus),)),
            state_locus=locus,
            outcome=outcome,
            reasons=(),
            candidates=(
                owner.CutCandidate(
                    output_occurrence_id="sha256:x", disposition=CandidateDisposition.ELIGIBLE_SELECTED, reasons=()
                ),
            ),
        )

    def source(locus: str, effective: str) -> owner._SubjectLocus:
        version = ProvisionVersion(effective=effective, content=IRNode(kind=IRNodeKind.SECTION, label=locus))
        candidate = owner._SubjectCandidate(
            output_occurrence_id="sha256:x", role=Role.OPERATION_PRIMARY, enriched=False, version=version
        )
        return owner._SubjectLocus(
            work_id="test/work/1",
            address=LegalAddress(path=(("section", locus),)),
            state_locus=locus,
            crosswalk_reasons=(),
            base_node=None,
            base_title=None,
            candidates=(candidate,),
        )

    def relate(
        descendant_outcome: LocusOutcome,
        descendant_effective: str,
    ) -> owner.SnapshotRelationSet:
        sources = (source("body:0", "2100-01-01"), source("body:0/1", descendant_effective))
        rows = (
            cut_row("body:0", LocusOutcome.SELECTED_VERSION),
            cut_row("body:0/1", descendant_outcome),
        )
        cut = owner.selected_legal_state_cut(
            request_root="r",
            base_value_root="b",
            loci=rows,
            active_influence_roots=(),
        )
        return owner._relate(cut, owner._Subject(loci=sources, active_influence_roots=()))

    masked = relate(LocusOutcome.RETAIN_BASE_STATE, "0000-00-00")
    assert [r.kind for r in masked.relations] == [SnapshotRelationKind.COMPLETE_ANCESTOR_MASKS_DESCENDANT]
    assert owner.assembled_snapshot_loci(masked) == ("body:0",)
    overlay = relate(LocusOutcome.SELECTED_VERSION, "2100-01-01")
    assert [r.kind for r in overlay.relations] == [SnapshotRelationKind.CONFLICT_WITHHELD]


_SLOT = "CheckedBaseLegalState"
_COPY_NAMES = frozenset({"replace", "copy", "deepcopy"})


def _slot_routes(tree: ast.AST) -> list[tuple[str, str | None]]:
    """Every route that can produce a slot value: a construction, an alias of
    the class (renamed import, binding, ``getattr``), or a dataclass
    replace/copy inside a function that names the slot."""

    routes: list[tuple[str, str | None]] = []

    def names_slot(node: ast.AST) -> bool:
        return any(
            (isinstance(item, ast.Name) and item.id == _SLOT)
            or (isinstance(item, ast.Attribute) and item.attr == _SLOT)
            or (isinstance(item, ast.Constant) and isinstance(item.value, str) and _SLOT in item.value)
            for item in ast.walk(node)
        )

    def is_slot(node: ast.AST | None) -> bool:
        return (isinstance(node, ast.Name) and node.id == _SLOT) or (isinstance(node, ast.Attribute) and node.attr == _SLOT)

    def is_copy(func: ast.AST) -> bool:
        if isinstance(func, ast.Name):
            return func.id in _COPY_NAMES
        return isinstance(func, ast.Attribute) and (
            func.attr == "__replace__"
            or (func.attr in _COPY_NAMES and isinstance(func.value, ast.Name) and func.value.id in {"dataclasses", "copy"}))

    def visit(node: ast.AST, function: str | None, slot_scope: bool) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function, slot_scope = node.name, names_slot(node)
        if isinstance(node, ast.Call):
            if is_slot(node.func):
                routes.append(("construct", function))
            elif (isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) > 1
                  and isinstance(node.args[1], ast.Constant) and node.args[1].value == _SLOT):
                routes.append(("getattr", function))
            elif slot_scope and is_copy(node.func):
                routes.append(("copy", function))
        elif isinstance(node, ast.ImportFrom):
            if any(alias.name == _SLOT and alias.asname not in (None, _SLOT) for alias in node.names):
                routes.append(("alias_import", function))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and is_slot(node.value):
            routes.append(("alias_binding", function))
        for child in ast.iter_child_nodes(node):
            visit(child, function, slot_scope)

    visit(tree, None, False)
    return routes


@pytest.mark.parametrize(
    "source, route",
    [
        ("def f(v):\n    return CheckedBaseLegalState(value=v)\n", "construct"),
        ("from lawvm.core.selected_legal_state_cut import CheckedBaseLegalState as Slot\n", "alias_import"),
        ("def f(m):\n    Slot = m.CheckedBaseLegalState\n    return Slot\n", "alias_binding"),
        ("def f(m):\n    return getattr(m, 'CheckedBaseLegalState')\n", "getattr"),
        ("def f(base: 'CheckedBaseLegalState'):\n    return replace(base, origin_root='x')\n", "copy"),
        ("import dataclasses\ndef f(base: CheckedBaseLegalState):\n    return dataclasses.replace(base)\n", "copy"),
        ("import copy\ndef f(base: CheckedBaseLegalState):\n    return copy.copy(base)\n", "copy"),
        ("def f(base: CheckedBaseLegalState):\n    return base.__replace__(origin_root='x')\n", "copy"),
    ],
)
def test_slot_route_scan_sees_every_minting_route(source: str, route: str) -> None:
    assert [kind for kind, _function in _slot_routes(ast.parse(source))] == [route]


def test_slot_route_scan_ignores_reads_and_unrelated_copies() -> None:
    source = (
        "def f(base: CheckedBaseLegalState, text: str):\n"
        "    return type(base) is CheckedBaseLegalState and text.replace('a', 'b')\n"
        "def g(x):\n    return replace(x, y=1)\n"
    )
    assert _slot_routes(ast.parse(source)) == []


def test_only_the_base_origin_owner_mints_the_checked_base_slot() -> None:
    """A secondary ratchet: exactly one src route produces a slot, the Finnish
    checked-origin adapter's construction. The primary guard is the receiver
    ``receive_checked_base_legal_state``, which recomputes the slot
    (``test_cut_consumer_receives_only_the_recomputed_slot``). The
    transparent-family cut premise calls that receiver when the account
    origin is filled."""

    root = Path(owner.__file__).resolve().parents[1]
    routes = [
        (kind, str(path.relative_to(root)), function)
        for path in sorted(root.rglob("*.py"))
        for kind, function in _slot_routes(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert routes == [
        ("construct", "finland/enactment_genesis/whole_work_original_consumption.py", "_checked_base_value"),
    ]


# --- source-bound adjudication continuation --------------------------------


def _adjudicated_cut_context(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[
    SelectedLegalStateRequest,
    VerifiedTimelineCompilation,
    tuple[TimelineRequiredEffectInfluence, ...],
]:
    from tests.test_fi_outside_ordinary_composition import (
        _honest_ordinary_run,
        _permit_synthetic_parent_query_setup,
    )

    _permit_synthetic_parent_query_setup(monkeypatch)
    run, _kwargs, args, _separate = _honest_ordinary_run(
        monkeypatch,
        mode="legal_pit",
    )
    compiled = run.compilation_results[0]
    base = args[0]
    assert type(compiled) is VerifiedTimelineCompilation
    request = SelectedLegalStateRequest(
        work_id=base.statute_id,
        instant="2027-06-01",
        scope=LegalStateScope.BODY_FRAGMENT,
        base=_asserted(_fragment(base)),
        history=compiled,
        receiving_subject=run.replay_result.products.verified_parent_receiving_subject,
    )
    influences = compiled.required_effect_influence_account.influences
    assert all(type(influence) is TimelineRequiredEffectInfluence for influence in influences)
    return request, compiled, influences


def _influence_adjudication(
    influence: TimelineRequiredEffectInfluence,
    compiled: VerifiedTimelineCompilation,
    *,
    index: int,
    target_overrides: dict[str, Any] | None = None,
    value_overrides: dict[str, Any] | None = None,
    dependency_refs: tuple[Any, ...] | None = None,
    source_refs: tuple[Any, ...] | None = None,
    omit_target_keys: tuple[str, ...] = (),
    extra_attestations: tuple[Any, ...] = (),
    authorization_authorized: bool = True,
    gate_frontier_ref: str | None = None,
    influence_account_root: str | None = None,
    history_input_root: str | None = None,
) -> Any:
    from datetime import UTC, date, datetime

    from lawvm.core.evidence_kernel import AuthorizationResult
    from lawvm.core.frontier_work_item import FrontierWorkItem
    from lawvm.core.phase_replay_gate import PhaseLocalReplayGate
    from lawvm.core.provenance_graph import (
        ArtifactRef,
        Interval,
        Producer,
        ProvenanceAssertion,
        ProvenanceAttestation,
        SourceRef,
        _sha256,
        assertion_canonical_payload,
    )
    from lawvm.core.required_effect_influence_adjudication import (
        REQUIRED_EFFECT_INFLUENCE_FRONTIER_FAMILY,
        REQUIRED_EFFECT_INFLUENCE_FRONTIER_FORBIDDEN_SHORTCUT,
        REQUIRED_EFFECT_INFLUENCE_FRONTIER_SAFE_DEFAULT,
        REQUIRED_EFFECT_INFLUENCE_DISCHARGE_CLAIM_KIND,
        RequiredEffectInfluenceAdjudication,
    )

    account = compiled.required_effect_influence_account
    supplied_account_root = (
        account.influence_account_root
        if influence_account_root is None
        else influence_account_root
    )
    history_root = (
        compiled.input_account.account_root
        if history_input_root is None
        else history_input_root
    )
    frontier_ref = f"influence-frontier-{index}"
    target: dict[str, object] = {
        "source_statute": compiled.input_account.base_statute_id,
        "affected_target": f"work:{influence.affected_work_id}",
        "failure_reason_code": influence.reason_codes[0],
        "influence_root": influence.influence_root,
        "influence_account_root": supplied_account_root,
        "history_input_root": history_root,
        "frontier_ref": frontier_ref,
    }
    if target_overrides:
        target.update(target_overrides)
    for key in omit_target_keys:
        target.pop(key, None)
    value: dict[str, object] = {
        "source_quote": "synthetic outside prefix",
        "resolution_kind": "influence_inapplicable",
        "resolution_basis": "controlled source-bound adjudication",
        "mutation_boundary_proof_ref": f"mutation-proof-{index}",
    }
    if value_overrides:
        value.update(value_overrides)
    source = SourceRef(
        artifact_digest="a" * 64,
        structural_locator=f"finlex://synthetic/{influence.affected_work_id}#section:1",
        bounded_quote_hash="b" * 64,
        normalization_policy_id="v1",
        byte_range=(0, 23),
    )
    if source_refs is None:
        source_refs = (source,)
    if dependency_refs is None:
        dependency_refs = (
            ArtifactRef(
                artifact_type="influence",
                artifact_id=influence.influence_root,
                content_hash=influence.influence_root,
            ),
            ArtifactRef(
                artifact_type="history_input",
                artifact_id=history_root,
                content_hash=history_root,
            ),
        )
    partial = ProvenanceAssertion(
        assertion_id="placeholder",
        schema_version="v1",
        jurisdiction="fi",
        kind=REQUIRED_EFFECT_INFLUENCE_DISCHARGE_CLAIM_KIND,
        layer="adjudication",
        scope={"statute_id": influence.affected_work_id},
        target=target,
        value=value,
        source_refs=source_refs,
        dependency_refs=dependency_refs,
        valid_at=Interval(start=date(2024, 1, 1)),
    )
    assertion_id = _sha256(assertion_canonical_payload(partial))
    assertion = replace(partial, assertion_id=assertion_id)
    subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id=assertion_id,
        content_hash=assertion_id,
    )
    producer = Producer(
        producer_id="test.adjudication",
        producer_kind="human",
        public_key=None,
        metadata={},
    )
    attestations = (
        ProvenanceAttestation(
            attestation_id=f"submitted:{assertion_id}",
            attestation_kind="claim_submitted",
            subject=subject,
            materials=(),
            producer=producer,
            produced_at=datetime(2024, 1, 1, tzinfo=UTC),
            payload={},
        ),
        ProvenanceAttestation(
            attestation_id=f"reviewed:{assertion_id}",
            attestation_kind="reviewed",
            subject=subject,
            materials=(),
            producer=producer,
            produced_at=datetime(2024, 1, 2, tzinfo=UTC),
            payload={"accepted": True},
        ),
        *extra_attestations,
    )
    authorization = AuthorizationResult(
        subject=subject,
        policy_id=f"{REQUIRED_EFFECT_INFLUENCE_DISCHARGE_CLAIM_KIND}.strict",
        profile_name="fi_strict",
        authorized=authorization_authorized,
        satisfied_clauses=(),
        unsatisfied_clauses=(),
        forbidden_present=(),
        evidence_bundle_hash="c" * 64,
    )
    gate = PhaseLocalReplayGate(
        gate_id=f"influence-gate-{index}",
        jurisdiction="fi",
        claim_id=assertion_id,
        claim_kind=REQUIRED_EFFECT_INFLUENCE_DISCHARGE_CLAIM_KIND,
        frontier_ref=gate_frontier_ref or frontier_ref,
        owner_phase="selected_legal_state",
        authorization_rule_id="fi_influence_adjudication_phase_gate_v1",
        required_proofs=("source_binding",),
        satisfied_proofs=("source_binding",),
    )
    affected_target = str(target["affected_target"])
    frontier_work_item = FrontierWorkItem(
        work_item_id=frontier_ref,
        jurisdiction="fi",
        source_artifact_id=influence.affected_work_id,
        source_unit_id=f"influence:{influence.influence_root}",
        owner_phase="selected_legal_state",
        frontier_family=REQUIRED_EFFECT_INFLUENCE_FRONTIER_FAMILY,
        frontier_status="manual_claim_needed",
        required_claim_kind=REQUIRED_EFFECT_INFLUENCE_DISCHARGE_CLAIM_KIND,
        safe_default=REQUIRED_EFFECT_INFLUENCE_FRONTIER_SAFE_DEFAULT,
        authorization_status="blocked_manual_claim_required",
        source_witness={
            "influence_root": influence.influence_root,
            "history_input_root": history_root,
        },
        target_witness={
            "influence_root": influence.influence_root,
            "affected_target": affected_target,
        },
        compare_witness={"history_input_root": history_root},
        candidate_operation_family="required_effect_influence",
        candidate_targets=(affected_target,),
        required_proofs=("source_binding",),
        forbidden_shortcuts=(
            REQUIRED_EFFECT_INFLUENCE_FRONTIER_FORBIDDEN_SHORTCUT,
        ),
    )
    return RequiredEffectInfluenceAdjudication(
        assertion=assertion,
        attestations=attestations,
        authorization_result=authorization,
        phase_gate=gate,
        frontier_work_item=frontier_work_item,
        influence_account_root=supplied_account_root,
        history_input_root=history_root,
    )


def test_required_effect_adjudication_completes_selected_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two accepted source-bound adjudications discharge the two live influences."""

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    before = compute_selected_legal_state(request)
    assert type(before) is MaterializationWithheld
    assert before.cut is not None
    assert before.cut.active_influence_roots == tuple(
        influence.influence_root for influence in influences
    )

    adjudications = tuple(
        _influence_adjudication(influence, compiled, index=index)
        for index, influence in enumerate(influences)
    )
    after = compute_selected_legal_state(
        request,
        influence_adjudications=adjudications,
    )
    assert type(after) is MaterializationCompleted
    assert after.cut.active_influence_roots == ()
    assert len(after.influence_discharges) == 2
    assert after.influence_discharge_refusals == ()
    assert (
        check_selected_legal_state(
            request,
            after,
            influence_adjudications=adjudications,
        )
        == ()
    )


@pytest.mark.parametrize(
    ("foreign_account_root", "foreign_history_root", "expected_code"),
    (
        ("sha256:" + "0" * 64, None, "influence_account_mismatch"),
        (None, "sha256:" + "1" * 64, "history_input_mismatch"),
        (
            "sha256:" + "0" * 64,
            "sha256:" + "1" * 64,
            "influence_account_mismatch",
        ),
    ),
)
def test_coherent_foreign_context_cannot_discharge_fixed_request(
    monkeypatch: pytest.MonkeyPatch,
    foreign_account_root: str | None,
    foreign_history_root: str | None,
    expected_code: str,
) -> None:
    """Every offered context identity must join the actual selected request."""

    from lawvm.core.required_effect_influence_adjudication import (
        InfluenceDischargeRefusalCode,
    )

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    valid = tuple(
        _influence_adjudication(influence, compiled, index=index)
        for index, influence in enumerate(influences)
    )
    foreign = _influence_adjudication(
        influences[0],
        compiled,
        index=0,
        influence_account_root=foreign_account_root,
        history_input_root=foreign_history_root,
    )

    outcome = compute_selected_legal_state(
        request,
        influence_adjudications=(foreign, valid[1]),
    )
    assert type(outcome) is MaterializationWithheld
    assert outcome.cut is not None
    assert influences[0].influence_root in outcome.cut.active_influence_roots
    assert any(
        refusal.code is InfluenceDischargeRefusalCode(expected_code)
        for refusal in outcome.influence_discharge_refusals
    )
    assert check_selected_legal_state(
        request,
        outcome,
        influence_adjudications=(foreign, valid[1]),
    ) == ()


def test_lifecycle_attestations_must_name_offered_assertion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An accepted lifecycle from another claim cannot authorize this one."""

    from lawvm.core.provenance_graph import ArtifactRef
    from lawvm.core.required_effect_influence_adjudication import (
        InfluenceDischargeRefusalCode,
    )

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    valid = _influence_adjudication(influences[0], compiled, index=0)
    foreign_subject = ArtifactRef(
        artifact_type="assertion",
        artifact_id="foreign-assertion",
        content_hash="foreign-assertion",
    )
    bad = replace(
        valid,
        attestations=(
            valid.attestations[0],
            replace(valid.attestations[1], subject=foreign_subject),
        ),
    )
    outcome = compute_selected_legal_state(
        request,
        influence_adjudications=(bad,),
    )
    assert type(outcome) is MaterializationWithheld
    assert outcome.cut is not None
    assert influences[0].influence_root in outcome.cut.active_influence_roots
    assert any(
        refusal.code is InfluenceDischargeRefusalCode.LIFECYCLE
        for refusal in outcome.influence_discharge_refusals
    )
    assert check_selected_legal_state(
        request,
        outcome,
        influence_adjudications=(bad,),
    ) == ()


def test_conflicting_accepted_discharges_withhold_instead_of_first_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Incompatible accepted offers cannot be resolved by offer order."""

    from lawvm.core.required_effect_influence_adjudication import (
        InfluenceDischargeRefusalCode,
    )

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    first = _influence_adjudication(influences[0], compiled, index=0)
    conflicting = _influence_adjudication(
        influences[0],
        compiled,
        index=1,
        value_overrides={"resolution_kind": "effect_not_required"},
    )
    valid_other = _influence_adjudication(influences[1], compiled, index=2)
    offered = (first, conflicting, valid_other)
    outcome = compute_selected_legal_state(
        request,
        influence_adjudications=offered,
    )
    assert type(outcome) is MaterializationWithheld
    assert outcome.cut is not None
    assert influences[0].influence_root in outcome.cut.active_influence_roots
    assert influences[1].influence_root not in outcome.cut.active_influence_roots
    assert len(outcome.influence_discharges) == 1
    assert any(
        refusal.code is InfluenceDischargeRefusalCode.CONFLICT
        for refusal in outcome.influence_discharge_refusals
    )
    assert check_selected_legal_state(
        request,
        outcome,
        influence_adjudications=offered,
    ) == ()
    reversed_outcome = compute_selected_legal_state(
        request,
        influence_adjudications=(conflicting, first, valid_other),
    )
    assert type(reversed_outcome) is MaterializationWithheld
    assert reversed_outcome.influence_discharges == outcome.influence_discharges
    assert (
        reversed_outcome.influence_discharge_refusals
        == outcome.influence_discharge_refusals
    )


def test_independent_support_for_one_resolution_is_not_a_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Distinct claims for one exact resolution remain usable support."""

    from lawvm.core.required_effect_influence_adjudication import (
        InfluenceDischargeRefusalCode,
    )

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    first = _influence_adjudication(influences[0], compiled, index=0)
    second_support = _influence_adjudication(influences[0], compiled, index=1)
    valid_other = _influence_adjudication(influences[1], compiled, index=2)
    offered = (first, second_support, valid_other)
    outcome = compute_selected_legal_state(
        request,
        influence_adjudications=offered,
    )
    assert type(outcome) is MaterializationCompleted
    assert len(outcome.influence_discharges) == 3
    assert {
        discharge.claim_id for discharge in outcome.influence_discharges
    } == {
        first.assertion.assertion_id,
        second_support.assertion.assertion_id,
        valid_other.assertion.assertion_id,
    }
    assert not any(
        refusal.code is InfluenceDischargeRefusalCode.CONFLICT
        for refusal in outcome.influence_discharge_refusals
    )
    assert check_selected_legal_state(
        request,
        outcome,
        influence_adjudications=offered,
    ) == ()


def test_three_accepted_offers_are_permutation_stable_and_conserve_conflict_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A complete accepted population decides conflict independent of order."""

    from lawvm.core.required_effect_influence_adjudication import (
        InfluenceDischargeRefusalCode,
    )

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    first = _influence_adjudication(influences[0], compiled, index=0)
    conflicting = _influence_adjudication(
        influences[0],
        compiled,
        index=1,
        value_overrides={"resolution_kind": "effect_not_required"},
    )
    second_support = _influence_adjudication(influences[0], compiled, index=2)
    valid_other = _influence_adjudication(influences[1], compiled, index=3)
    same_influence_offers = (first, conflicting, second_support)
    outcomes = []
    for order in permutations(same_influence_offers):
        for offered in (order + (valid_other,), (valid_other,) + order):
            outcome = compute_selected_legal_state(
                request,
                influence_adjudications=offered,
            )
            assert type(outcome) is MaterializationWithheld
            assert check_selected_legal_state(
                request,
                outcome,
                influence_adjudications=offered,
            ) == ()
            outcomes.append(outcome)

    baseline = outcomes[0]
    assert all(
        outcome.influence_discharges == baseline.influence_discharges
        and outcome.influence_discharge_refusals
        == baseline.influence_discharge_refusals
        for outcome in outcomes
    )
    assert tuple(discharge.influence_root for discharge in baseline.influence_discharges) == (
        influences[1].influence_root,
    )
    conflict_refusals = tuple(
        refusal
        for refusal in baseline.influence_discharge_refusals
        if refusal.code is InfluenceDischargeRefusalCode.CONFLICT
    )
    assert len(conflict_refusals) == 3
    assert tuple(refusal.claim_id for refusal in conflict_refusals) == tuple(
        sorted(
            adjudication.assertion.assertion_id
            for adjudication in same_influence_offers
        )
    )


@pytest.mark.parametrize(
    ("target_overrides", "omit_target_keys"),
    (
        (None, ("influence_root",)),
        ({"influence_root": 42}, ()),
    ),
)
def test_unnameable_influence_offer_is_typed_and_order_stable(
    monkeypatch: pytest.MonkeyPatch,
    target_overrides: dict[str, object] | None,
    omit_target_keys: tuple[str, ...],
) -> None:
    """Missing or mistyped roots refuse by claim identity without a sentinel."""

    from lawvm.core.required_effect_influence_adjudication import (
        InfluenceDischargeRefusalCode,
    )

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    valid = _influence_adjudication(influences[0], compiled, index=0)
    malformed = _influence_adjudication(
        influences[0],
        compiled,
        index=1,
        target_overrides=target_overrides,
        omit_target_keys=omit_target_keys,
    )
    valid_other = _influence_adjudication(influences[1], compiled, index=2)
    offered_orders = (
        (valid, malformed, valid_other),
        (malformed, valid, valid_other),
        (valid_other, malformed, valid),
    )
    outcomes = tuple(
        compute_selected_legal_state(
            request,
            influence_adjudications=offered,
        )
        for offered in offered_orders
    )
    baseline = outcomes[0]
    assert type(baseline) is MaterializationCompleted
    assert all(
        outcome.influence_discharges == baseline.influence_discharges
        and outcome.influence_discharge_refusals
        == baseline.influence_discharge_refusals
        for outcome in outcomes
    )
    refusal = next(
        row
        for row in baseline.influence_discharge_refusals
        if row.claim_id == malformed.assertion.assertion_id
    )
    assert refusal.influence_root is None
    assert refusal.code is InfluenceDischargeRefusalCode.MALFORMED_CLAIM
    for offered in offered_orders:
        assert check_selected_legal_state(
            request,
            baseline,
            influence_adjudications=offered,
        ) == ()


def test_rejected_offer_does_not_erase_independent_valid_discharge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refused duplicate leaves a valid independent discharge intact."""

    from lawvm.core.required_effect_influence_adjudication import (
        InfluenceDischargeRefusalCode,
    )

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    valid = _influence_adjudication(influences[0], compiled, index=0)
    rejected = _influence_adjudication(
        influences[0],
        compiled,
        index=1,
        authorization_authorized=False,
    )
    valid_other = _influence_adjudication(influences[1], compiled, index=2)
    offered = (valid, rejected, valid_other)
    outcome = compute_selected_legal_state(
        request,
        influence_adjudications=offered,
    )
    assert type(outcome) is MaterializationCompleted
    assert len(outcome.influence_discharges) == 2
    assert any(
        refusal.code is InfluenceDischargeRefusalCode.POLICY
        for refusal in outcome.influence_discharge_refusals
    )
    assert check_selected_legal_state(
        request,
        outcome,
        influence_adjudications=offered,
    ) == ()


@pytest.mark.parametrize(
    ("attack", "expected_code"),
    (
        ("account", "influence_account_mismatch"),
        ("history", "history_input_mismatch"),
        ("scope", "scope_mismatch"),
        ("dependency", "influence_mismatch"),
        ("policy", "policy_not_authorized"),
        ("gate", "phase_gate_not_authorized"),
        ("frontier", "frontier_work_item_mismatch"),
        ("source", "source_binding_missing"),
        ("resolution", "resolution_not_discharging"),
        ("retracted", "lifecycle_not_accepted"),
        ("superseded", "lifecycle_not_accepted"),
    ),
)
def test_required_effect_adjudication_adverse_substitution_withdraws_discharge(
    monkeypatch: pytest.MonkeyPatch,
    attack: str,
    expected_code: str,
) -> None:
    """A substituted, withdrawn or incomplete claim never discharges its influence."""

    from datetime import UTC, datetime

    from lawvm.core.provenance_graph import ArtifactRef, Producer, ProvenanceAttestation
    from lawvm.core.required_effect_influence_adjudication import (
        InfluenceDischargeRefusalCode,
    )

    request, compiled, influences = _adjudicated_cut_context(monkeypatch)
    valid = tuple(
        _influence_adjudication(influence, compiled, index=index)
        for index, influence in enumerate(influences)
    )
    overrides: dict[str, Any] = {}
    extra_attestations: tuple[ProvenanceAttestation, ...] = ()
    if attack == "account":
        overrides["target_overrides"] = {
            "influence_account_root": "sha256:" + "0" * 64,
        }
    elif attack == "history":
        overrides["target_overrides"] = {
            "history_input_root": "sha256:" + "0" * 64,
        }
    elif attack == "scope":
        overrides["target_overrides"] = {"affected_target": "work:9999/1"}
    elif attack == "dependency":
        overrides["dependency_refs"] = (
            ArtifactRef(
                artifact_type="influence",
                artifact_id="sha256:" + "0" * 64,
                content_hash="sha256:" + "0" * 64,
            ),
        )
    elif attack == "policy":
        overrides["authorization_authorized"] = False
    elif attack == "gate":
        overrides["gate_frontier_ref"] = "different-frontier"
    elif attack == "frontier":
        pass
    elif attack == "source":
        overrides["source_refs"] = ()
    elif attack == "resolution":
        overrides["value_overrides"] = {"resolution_kind": "effect_occurred"}
    elif attack in {"retracted", "superseded"}:
        subject = valid[0].authorization_result.subject
        producer = Producer(
            producer_id="test.adjudication",
            producer_kind="human",
            public_key=None,
            metadata={},
        )
        extra_attestations = (
            ProvenanceAttestation(
                attestation_id=f"{attack}:{subject.artifact_id}",
                attestation_kind=attack,
                subject=subject,
                materials=(),
                producer=producer,
                produced_at=datetime(2024, 1, 3, tzinfo=UTC),
                payload={},
            ),
        )
        overrides["extra_attestations"] = extra_attestations
    else:
        raise AssertionError(attack)

    bad = _influence_adjudication(
        influences[0],
        compiled,
        index=0,
        **overrides,
    )
    if attack == "frontier":
        bad = replace(
            bad,
            frontier_work_item=replace(
                bad.frontier_work_item,
                required_claim_kind="fi.v1.INLINE_STATUTE_RESOLUTION",
            ),
        )
    outcome = compute_selected_legal_state(
        request,
        influence_adjudications=(bad, valid[1]),
    )
    assert type(outcome) is MaterializationWithheld
    assert outcome.cut is not None
    assert influences[0].influence_root in outcome.cut.active_influence_roots
    assert any(
        refusal.code is InfluenceDischargeRefusalCode(expected_code)
        for refusal in outcome.influence_discharge_refusals
    )


def test_unresolved_influence_is_inactive_for_narrower_query() -> None:
    """An influence outside the query instant or path cannot change the answer."""

    from dataclasses import replace as dc_replace

    from lawvm.core.timeline_results import (
        ExactInfluenceScope,
        KnownEffectiveInstant,
        TimelineInfluenceActivation,
        TimelineInfluenceQuery,
        TimelineInfluenceQueryType,
        classify_timeline_required_effect_influence,
    )

    import pytest as _pytest

    with _pytest.MonkeyPatch.context() as monkeypatch:
        _request, _compiled, influences = _adjudicated_cut_context(monkeypatch)
    influence = dc_replace(
        influences[0],
        scope=ExactInfluenceScope(
            write_region=(("section", "8"),),
            dependency_paths=(),
        ),
        activation=KnownEffectiveInstant(value="2027-01-01"),
    )
    earlier = TimelineInfluenceQuery(
        affected_work_id=influence.affected_work_id,
        instant="2026-01-01",
        query_type=TimelineInfluenceQueryType.GOVERNING,
        requested_path=(("section", "8"),),
    )
    later = TimelineInfluenceQuery(
        affected_work_id=influence.affected_work_id,
        instant="2028-01-01",
        query_type=TimelineInfluenceQueryType.GOVERNING,
        requested_path=(("section", "8"),),
    )
    disjoint = TimelineInfluenceQuery(
        affected_work_id=influence.affected_work_id,
        instant="2028-01-01",
        query_type=TimelineInfluenceQueryType.GOVERNING,
        requested_path=(("section", "9"),),
    )
    whole_work = TimelineInfluenceQuery(
        affected_work_id=influence.affected_work_id,
        instant="2028-01-01",
        query_type=TimelineInfluenceQueryType.GOVERNING,
        requested_path=None,
    )
    assert (
        classify_timeline_required_effect_influence(
            influence=influence,
            query=earlier,
        )
        is TimelineInfluenceActivation.INACTIVE
    )
    assert (
        classify_timeline_required_effect_influence(
            influence=influence,
            query=disjoint,
        )
        is TimelineInfluenceActivation.INACTIVE
    )
    assert (
        classify_timeline_required_effect_influence(
            influence=influence,
            query=later,
        )
        is TimelineInfluenceActivation.ACTIVE
    )
    assert (
        classify_timeline_required_effect_influence(
            influence=influence,
            query=whole_work,
        )
        is TimelineInfluenceActivation.ACTIVE
    )


def test_1988_718_outside_forward_populations_mint_no_required_effect_influence() -> None:
    """Outside-forwarded source units are ordinary, not unresolved influence."""

    from lawvm.finland.replay_entrypoint import ReplayXmlRequest, replay_xml

    result = replay_xml(
        request=ReplayXmlRequest(
            parent_id="1988/718",
            mode="legal_pit",
            as_of="1993-01-01",
            quiet=True,
        )
    )
    assert result.products.required_effect_influence_account is None
