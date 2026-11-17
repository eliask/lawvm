"""Selected-cut V2 occupancy assembly over a controlled verified history."""

from dataclasses import replace
from typing import Any

import pytest

import lawvm.core.address_occupancy_materialization as occupancy
import lawvm.core.selected_legal_state_cut as owner
from lawvm.core.address_occupancy_materialization import (
    AddressOccupancyMaterializationCompleted,
    AddressOccupancyMaterializationWithheld,
)
from lawvm.core.address_occupancy_legal_state import (
    construct_address_occupancy_legal_state_value,
)
from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedForestInput,
    AttachmentCompleteness,
    LegalStateScope,
    TitleNotEstablished,
    close_address_closed_legal_state,
)
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ProvisionVersion,
    ProvisionWriteOrigin,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.statute_facets import statute_title_address
from lawvm.core.timeline_occurrence import TimelineProducedVersionOutputRole as Role
from lawvm.core.timeline_results import (
    TimelineAbsenceAdmissionContext,
    TimelineAbsenceWriteBinding,
)
from tests.test_selected_legal_state_cut import _asserted, _capture, _fragment, _request


def _compute_admitted(
    request: owner.SelectedLegalStateRequest,
) -> occupancy.AddressOccupancyMaterializationOutcome:
    """Exercise the private same-attempt occupancy owner for core fixtures.

    These controlled histories carry a test-asserted imported base, not the
    Finnish checked-origin operands.  Public parent admission must therefore
    remain withheld; this suite exercises the occupancy relation after its
    exact captured subject has already been admitted by the fixture owner.
    """

    return occupancy._compute_address_occupancy_legal_state_admitted(request)


def _check_admitted(
    request: owner.SelectedLegalStateRequest,
    outcome: occupancy.AddressOccupancyMaterializationOutcome,
) -> tuple[str, ...]:
    """Check the same admitted occupancy attempt without public re-admission."""

    return occupancy._check_address_occupancy_legal_state_admitted(request, outcome)


def _request_with_controlled_history(
    captured: Any,
    history: Any,
    instant: str,
    *,
    base: Any | None = None,
) -> Any:
    """Rebind the internal test subject after an explicit history mutation."""
    request = _request(captured, instant, base=base)
    receiving_subject = request.receiving_subject
    assert receiving_subject is not None
    return replace(
        request,
        history=history,
        receiving_subject=replace(
            receiving_subject,
            compiled=history,
            serving_timelines=history.timelines,
        ),
    )


def test_checker_rebases_surviving_siblings_without_using_selection_or_assembly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured, first, _version, first_binding = _sealed_repeal()
    _other, third, _third_version, third_binding = _sealed_repeal(
        address=LegalAddress(path=(("section", "3"),)), state_locus="body:2",
    )
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=tuple(IRNode(kind=IRNodeKind.SECTION, label=str(n), text=f"Text {n}") for n in range(1, 5)),
    )
    closed = close_address_closed_legal_state(AddressClosedForestInput(
        work_reference=captured.base.statute_id,
        expression_reference=f"{captured.base.statute_id}@fin",
        scope=LegalStateScope.BODY_FRAGMENT,
        title=TitleNotEstablished(reason="controlled body fragment"),
        body=body,
        attachments=(),
        attachment_completeness=AttachmentCompleteness.COMPLETE,
        documentary=(),
    ))
    assert type(closed) is AddressClosedClosureProduced
    context = captured.compiled.absence_admission_context
    history = replace(captured.compiled, absence_admission_context=TimelineAbsenceAdmissionContext._from_compile(
        input_account=context.input_account,
        operations=context.operations,
        compile_context_root=context.compile_context_root,
        accepted_operation_root=context.accepted_operation_root,
        write_bindings=(first_binding, third_binding),
    ))
    subject = owner._Subject(loci=(*first.loci, *third.loci), active_influence_roots=())
    request = _request_with_controlled_history(
        captured, history, "2100-01-01", base=_asserted(closed.value)
    )
    monkeypatch.setattr(occupancy, "_subject", lambda *_args: subject)
    outcome = _compute_admitted(request)
    assert type(outcome) is AddressOccupancyMaterializationCompleted
    assert tuple(node.label for node in outcome.value.positive.body.children) == ("2", "4")

    def forbidden(*_args):
        raise AssertionError("the checker used the producer's selection or IR assembly")

    monkeypatch.setattr(occupancy, "_select_locus", forbidden)
    monkeypatch.setattr(occupancy, "_relate", forbidden)
    monkeypatch.setattr(occupancy, "_assemble_positive", forbidden)
    assert _check_admitted(request, outcome) == ()
    forged_cut = replace(outcome.cut)
    object.__setattr__(forged_cut, "loci", ())
    forged = replace(outcome, cut=forged_cut)
    assert "cut" in _check_admitted(request, forged)


def test_exact_repeal_becomes_a_checked_address_vacancy() -> None:
    captured = _capture("single")
    address = LegalAddress(path=(("section", "1"),))
    source = OperationSource(
        statute_id="2099/17",
        title="Synthetic repeal",
        raw_text="kumautetaan 1 §",
    )
    operation = LegalOperation(
        op_id="op-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=source,
    )
    context = captured.compiled.absence_admission_context
    origin = ProvisionWriteOrigin._from_compilation(
        operation,
        address,
        compile_context_root=context.compile_context_root,
        accepted_operation_root=context.accepted_operation_root,
    )
    version = ProvisionVersion(
        effective="2100-01-01",
        content=None,
        source=source,
        operation_sequence=1,
        replay_origin=origin,
    )
    binding = TimelineAbsenceWriteBinding.from_version(address, version)
    assert binding is not None
    history = replace(
        captured.compiled,
        absence_admission_context=TimelineAbsenceAdmissionContext._from_compile(
            input_account=context.input_account,
            operations=context.operations,
            compile_context_root=context.compile_context_root,
            accepted_operation_root=context.accepted_operation_root,
            write_bindings=(binding,),
        ),
    )
    row = owner._SubjectLocus(
        work_id=captured.base.statute_id,
        address=address,
        state_locus="body:0",
        crosswalk_reasons=(),
        base_node=IRNode(kind=IRNodeKind.SECTION, label="1"),
        base_title=None,
        candidates=(
            owner._SubjectCandidate(
                output_occurrence_id="sha256:base",
                role=Role.BASE_STRUCTURAL_SEED,
                enriched=False,
                version=ProvisionVersion(
                    effective="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1"),
                ),
            ),
            owner._SubjectCandidate(
                output_occurrence_id="sha256:repeal",
                role=Role.OPERATION_PRIMARY,
                enriched=False,
                version=version,
            ),
        ),
    )
    subject = owner._Subject(loci=(row,), active_influence_roots=())
    request = _request_with_controlled_history(captured, history, "2100-01-01")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(owner, "_subject", lambda *_args: subject)
        monkeypatch.setattr(occupancy, "_subject", lambda *_args: subject)
        outcome = _compute_admitted(request)
        assert type(outcome) is AddressOccupancyMaterializationCompleted
        assert outcome.value.vacant[0].address == address
        assert _check_admitted(request, outcome) == ()
        for field in ("cut", "relations", "value"):
            malformed = replace(outcome)
            object.__setattr__(malformed, field, None)
            assert _check_admitted(request, malformed) == (
                "outcome_shape",
            )
        # The public V1 parent path remains unavailable; this is a versioned
        # successor exercised only after the exact synthetic admission above.
        legacy = owner.compute_selected_legal_state(request)
        assert type(legacy) is owner.MaterializationUnavailable
        assert legacy.prerequisites == (
            owner.SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,
        )


def _sealed_repeal(
    *,
    address: LegalAddress | None = None,
    state_locus: str = "body:0",
) -> tuple[
    Any,
    owner._Subject,
    ProvisionVersion,
    TimelineAbsenceWriteBinding,
]:
    captured = _capture("single")
    if address is None:
        address = LegalAddress(path=(("section", "1"),))
    source = OperationSource(
        statute_id="2099/17",
        title="Synthetic repeal",
        raw_text="kumotaan 1 §",
    )
    operation = LegalOperation(
        op_id="op-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=source,
    )
    context = captured.compiled.absence_admission_context
    origin = ProvisionWriteOrigin._from_compilation(
        operation,
        address,
        compile_context_root=context.compile_context_root,
        accepted_operation_root=context.accepted_operation_root,
    )
    version = ProvisionVersion(
        effective="2100-01-01",
        content=None,
        source=source,
        operation_sequence=1,
        replay_origin=origin,
    )
    binding = TimelineAbsenceWriteBinding.from_version(address, version)
    assert binding is not None
    row = owner._SubjectLocus(
        work_id=captured.base.statute_id,
        address=address,
        state_locus=state_locus,
        crosswalk_reasons=(),
        base_node=IRNode(kind=IRNodeKind.SECTION, label="1"),
        base_title=None,
        candidates=(
            owner._SubjectCandidate(
                output_occurrence_id="sha256:base",
                role=Role.BASE_STRUCTURAL_SEED,
                enriched=False,
                version=ProvisionVersion(
                    effective="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1"),
                ),
            ),
            owner._SubjectCandidate(
                output_occurrence_id="sha256:repeal",
                role=Role.OPERATION_PRIMARY,
                enriched=False,
                version=version,
            ),
        ),
    )
    return captured, owner._Subject(loci=(row,), active_influence_roots=()), version, binding


def _sealed_repeal_locus(
    captured: Any,
    *,
    address: LegalAddress,
    state_locus: str,
    op_id: str,
    occurrence_id: str,
) -> tuple[owner._SubjectLocus, TimelineAbsenceWriteBinding]:
    source = OperationSource(
        statute_id="2099/17",
        title="Synthetic repeal",
        raw_text="kumotaan",
    )
    operation = LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=source,
    )
    context = captured.compiled.absence_admission_context
    origin = ProvisionWriteOrigin._from_compilation(
        operation,
        address,
        compile_context_root=context.compile_context_root,
        accepted_operation_root=context.accepted_operation_root,
    )
    version = ProvisionVersion(
        effective="2100-01-01",
        content=None,
        source=source,
        operation_sequence=1,
        replay_origin=origin,
    )
    binding = TimelineAbsenceWriteBinding.from_version(address, version)
    assert binding is not None
    row = owner._SubjectLocus(
        work_id=captured.base.statute_id,
        address=address,
        state_locus=state_locus,
        crosswalk_reasons=(),
        base_node=IRNode(kind=IRNodeKind.SECTION, label="1"),
        base_title=None,
        candidates=(
            owner._SubjectCandidate(
                output_occurrence_id=f"{occurrence_id}-base",
                role=Role.BASE_STRUCTURAL_SEED,
                enriched=False,
                version=ProvisionVersion(
                    effective="0000-00-00",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1"),
                ),
            ),
            owner._SubjectCandidate(
                output_occurrence_id=occurrence_id,
                role=Role.OPERATION_PRIMARY,
                enriched=False,
                version=version,
            ),
        ),
    )
    return row, binding


def test_vacancy_under_selected_snapshot_withholds() -> None:
    parent_address = LegalAddress(path=(("section", "1"),))
    child_address = LegalAddress(
        path=(("section", "1"), ("subsection", "1"))
    )
    captured, child_subject, _child_version, binding = _sealed_repeal(
        address=child_address,
        state_locus="body:0/subsection:0",
    )
    context = captured.compiled.absence_admission_context
    history = replace(
        captured.compiled,
        absence_admission_context=TimelineAbsenceAdmissionContext._from_compile(
            input_account=context.input_account,
            operations=context.operations,
            compile_context_root=context.compile_context_root,
            accepted_operation_root=context.accepted_operation_root,
            write_bindings=(binding,),
        ),
    )
    snapshot_source = OperationSource(
        statute_id="2099/18",
        title="Synthetic parent replacement",
        raw_text="korvataan 1 §",
    )
    snapshot_version = ProvisionVersion(
        effective="2100-01-01",
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="Uusi"),),
        ),
        source=snapshot_source,
        operation_sequence=2,
        snapshot_ownership="complete_subtree",
    )
    parent_row = owner._SubjectLocus(
        work_id=captured.base.statute_id,
        address=parent_address,
        state_locus="body:0",
        crosswalk_reasons=(),
        base_node=IRNode(kind=IRNodeKind.SECTION, label="1"),
        base_title=None,
        candidates=(
            owner._SubjectCandidate(
                output_occurrence_id="sha256:parent-replace",
                role=Role.OPERATION_PRIMARY,
                enriched=False,
                version=snapshot_version,
            ),
        ),
    )
    subject = owner._Subject(
        loci=(parent_row, *child_subject.loci),
        active_influence_roots=(),
    )
    request = _request_with_controlled_history(captured, history, "2100-01-01")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(owner, "_subject", lambda *_args: subject)
        monkeypatch.setattr(occupancy, "_subject", lambda *_args: subject)
        outcome = _compute_admitted(request)
        assert type(outcome) is AddressOccupancyMaterializationWithheld
        assert outcome.reasons == ("vacancy_under_selected_snapshot",)


def test_selected_descendant_under_vacancy_withholds_and_checker_refuses() -> None:
    parent_address = LegalAddress(path=(("section", "1"),))
    child_address = LegalAddress(
        path=(("section", "1"), ("subsection", "1"))
    )
    captured, parent_subject, _parent_version, parent_binding = _sealed_repeal(
        address=parent_address,
        state_locus="body:0",
    )
    child_source = OperationSource(
        statute_id="2099/19",
        title="Synthetic child snapshot",
        raw_text="muutetaan 1 §:n 1 momentti",
    )
    child_version = ProvisionVersion(
        effective="2100-01-01",
        content=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.CONTENT, text="Uusi lapsi"),),
        ),
        source=child_source,
        operation_sequence=2,
        snapshot_ownership="complete_subtree",
    )
    child_row = owner._SubjectLocus(
        work_id=captured.base.statute_id,
        address=child_address,
        state_locus="body:0/subsection:0",
        crosswalk_reasons=(),
        base_node=IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
        base_title=None,
        candidates=(
            owner._SubjectCandidate(
                output_occurrence_id="sha256:child-selected",
                role=Role.OPERATION_PRIMARY,
                enriched=False,
                version=child_version,
            ),
        ),
    )
    context = captured.compiled.absence_admission_context
    history = replace(
        captured.compiled,
        absence_admission_context=TimelineAbsenceAdmissionContext._from_compile(
            input_account=context.input_account,
            operations=context.operations,
            compile_context_root=context.compile_context_root,
            accepted_operation_root=context.accepted_operation_root,
            write_bindings=(parent_binding,),
        ),
    )
    subject = owner._Subject(
        loci=(*parent_subject.loci, child_row),
        active_influence_roots=(),
    )
    request = _request_with_controlled_history(captured, history, "2100-01-01")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(owner, "_subject", lambda *_args: subject)
        monkeypatch.setattr(occupancy, "_subject", lambda *_args: subject)
        outcome = _compute_admitted(request)
        assert type(outcome) is AddressOccupancyMaterializationWithheld
        assert outcome.reasons == ("selected_descendant_under_vacancy",)

        relations = owner.SnapshotRelationSet(
            selected_loci=("body:0/subsection:0",),
            relations=(),
            relation_root=owner._relation_root(
                selected_loci=("body:0/subsection:0",),
                relations=(),
            ),
        )
        candidate = AddressOccupancyMaterializationCompleted(
            cut=outcome.cut,
            relations=relations,
            value=construct_address_occupancy_legal_state_value(
                positive=_fragment(captured.base),
                vacant=(),
            ),
        )
        assert _check_admitted(request, candidate) == (
            "selected_descendant_under_vacancy",
        )


def test_nested_vacancies_withhold_before_assembly() -> None:
    captured = _capture("single")
    parent_address = LegalAddress(path=(("section", "2"),))
    child_address = LegalAddress(
        path=(("section", "2"), ("subsection", "1"))
    )
    parent_row, parent_binding = _sealed_repeal_locus(
        captured,
        address=parent_address,
        state_locus="body:1",
        op_id="op-parent-repeal",
        occurrence_id="sha256:parent-repeal",
    )
    child_row, child_binding = _sealed_repeal_locus(
        captured,
        address=child_address,
        state_locus="body:1/subsection:0",
        op_id="op-child-repeal",
        occurrence_id="sha256:child-repeal",
    )
    context = captured.compiled.absence_admission_context
    history = replace(
        captured.compiled,
        absence_admission_context=TimelineAbsenceAdmissionContext._from_compile(
            input_account=context.input_account,
            operations=context.operations,
            compile_context_root=context.compile_context_root,
            accepted_operation_root=context.accepted_operation_root,
            write_bindings=(parent_binding, child_binding),
        ),
    )
    subject = owner._Subject(
        loci=(parent_row, child_row),
        active_influence_roots=(),
    )
    request = _request_with_controlled_history(captured, history, "2100-01-01")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(owner, "_subject", lambda *_args: subject)
        monkeypatch.setattr(occupancy, "_subject", lambda *_args: subject)
        outcome = _compute_admitted(request)
        assert type(outcome) is AddressOccupancyMaterializationWithheld
        assert outcome.reasons == ("nested_vacancy",)


def test_title_vacancy_withholds_outside_supported_forest() -> None:
    captured, subject, _version, binding = _sealed_repeal(
        address=statute_title_address(),
        state_locus="title:",
    )
    context = captured.compiled.absence_admission_context
    history = replace(
        captured.compiled,
        absence_admission_context=TimelineAbsenceAdmissionContext._from_compile(
            input_account=context.input_account,
            operations=context.operations,
            compile_context_root=context.compile_context_root,
            accepted_operation_root=context.accepted_operation_root,
            write_bindings=(binding,),
        ),
    )
    request = _request_with_controlled_history(captured, history, "2100-01-01")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(owner, "_subject", lambda *_args: subject)
        monkeypatch.setattr(occupancy, "_subject", lambda *_args: subject)
        outcome = _compute_admitted(request)
        assert type(outcome) is AddressOccupancyMaterializationWithheld
        assert outcome.reasons == ("vacant_locus_outside_supported_forest",)


def test_missing_history_binding_withholds() -> None:
    captured, subject, _version, _binding = _sealed_repeal()
    context = captured.compiled.absence_admission_context
    history = replace(
        captured.compiled,
        absence_admission_context=TimelineAbsenceAdmissionContext._from_compile(
            input_account=context.input_account,
            operations=context.operations,
            compile_context_root=context.compile_context_root,
            accepted_operation_root=context.accepted_operation_root,
            write_bindings=(),
        ),
    )
    request = _request_with_controlled_history(captured, history, "2100-01-01")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(owner, "_subject", lambda *_args: subject)
        monkeypatch.setattr(occupancy, "_subject", lambda *_args: subject)
        outcome = _compute_admitted(request)
        assert type(outcome) is AddressOccupancyMaterializationWithheld
        assert outcome.reasons == ("vacancy_binding_missing",)


def test_checker_rejects_a_forged_empty_vacancy_population() -> None:
    captured, subject, _version, binding = _sealed_repeal()
    context = captured.compiled.absence_admission_context
    history = replace(
        captured.compiled,
        absence_admission_context=TimelineAbsenceAdmissionContext._from_compile(
            input_account=context.input_account,
            operations=context.operations,
            compile_context_root=context.compile_context_root,
            accepted_operation_root=context.accepted_operation_root,
            write_bindings=(binding,),
        ),
    )
    request = _request_with_controlled_history(captured, history, "2100-01-01")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(owner, "_subject", lambda *_args: subject)
        monkeypatch.setattr(occupancy, "_subject", lambda *_args: subject)
        outcome = _compute_admitted(request)
        assert type(outcome) is AddressOccupancyMaterializationCompleted
        forged = replace(
            outcome,
            value=construct_address_occupancy_legal_state_value(
                positive=outcome.value.positive,
                vacant=(),
            ),
        )
        assert "vacant" in _check_admitted(request, forged)
