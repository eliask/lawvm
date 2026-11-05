"""Hostile-subclass falsifiers for the timeline_results.py class-pattern matches.

``@final`` is a static-typing marker only; it does not prevent runtime
subclasses.  An unguarded ``case SomeFinalClass():`` arm admits any runtime
subclass of ``SomeFinalClass``, so the exact-type refusals must live inside
the arm bodies.  These tests drive the real ``__post_init__`` consumer paths
with runtime subclasses and exact-type shells to prove:

1. A class pattern alone routes a subclass into the wrong branch (the
   acceptance the earlier rewrite introduced).
2. The in-body ``type(...) is ...`` checks refuse the subclass.
3. Valid exact concrete values still proceed past the check.
"""


import pytest

from lawvm.core.timeline_results import (
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionExpectedPopulation,
    TimelineCheckedHistoryOutputBindingAgreement,
    TimelineCompilationInputAccount,
    TimelineParentCheckedCompositionRelation,
    TimelineParentCheckedOutputComposition,
    TimelineParentCompositionAgreement,
    TimelineParentCompositionOutputBindingAgreement,
    TimelineParentCompositionReceivingInput,
)


def _exact_shell[T](cls: type[T]) -> T:
    """An uninitialized instance whose ``type()`` is exactly ``cls``."""

    return object.__new__(cls)


def _runtime_subclass(cls: type) -> type:
    return type(f"RuntimeSubclassOf{cls.__name__}", (cls,), {})


def _checked_relation() -> TimelineParentCheckedCompositionRelation:
    composition = _exact_shell(TimelineCheckedHistoryComposition)
    expectation = _exact_shell(TimelineCheckedHistoryCompositionExpectedPopulation)
    object.__setattr__(composition, "expected_population", expectation)
    return TimelineParentCheckedCompositionRelation(
        composition=composition,
        expected_population=expectation,
    )


def _agreement_shell(
    history: object,
) -> TimelineParentCompositionAgreement:
    shell = _exact_shell(TimelineParentCompositionAgreement)
    object.__setattr__(
        shell, "parent_receiving_input", _exact_shell(TimelineParentCompositionReceivingInput)
    )
    object.__setattr__(
        shell, "actual_input_account", _exact_shell(TimelineCompilationInputAccount)
    )
    object.__setattr__(shell, "operation_occurrence_refs", ())
    object.__setattr__(shell, "temporal_event_occurrence_refs", ())
    object.__setattr__(shell, "migration_occurrence_refs", ())
    object.__setattr__(shell, "history", history)
    return shell


def _run_agreement_post_init(shell: TimelineParentCompositionAgreement) -> None:
    TimelineParentCompositionAgreement.__post_init__(shell)


def test_class_pattern_alone_routes_a_runtime_subclass() -> None:
    """The unguarded arm would accept the subclass: this documents the defect."""

    SubRelation = _runtime_subclass(TimelineParentCheckedCompositionRelation)
    relation = _checked_relation()
    subclassed = SubRelation(
        composition=relation.composition,
        expected_population=relation.expected_population,
    )
    assert isinstance(subclassed, TimelineParentCheckedCompositionRelation)
    assert type(subclassed) is not TimelineParentCheckedCompositionRelation
    matched = False
    match subclassed:
        case TimelineParentCheckedCompositionRelation():
            matched = True
        case _:
            pass
    assert matched, "class pattern alone must admit the subclass for this falsifier"


def test_agreement_refuses_subclassed_checked_history() -> None:
    """``TimelineParentCompositionAgreement`` refuses a subclassed relation."""

    SubRelation = _runtime_subclass(TimelineParentCheckedCompositionRelation)
    relation = _checked_relation()
    subclassed = SubRelation(
        composition=relation.composition,
        expected_population=relation.expected_population,
    )
    with pytest.raises(TypeError, match="exact checked relation"):
        _run_agreement_post_init(_agreement_shell(subclassed))


def test_agreement_admits_exact_checked_history() -> None:
    """An exact relation proceeds past the exact-type check (positive case)."""

    shell = _agreement_shell(_checked_relation())
    try:
        _run_agreement_post_init(shell)
    except (TypeError, ValueError, AttributeError) as exc:
        assert "exact checked relation" not in str(exc)
        return
    raise AssertionError("expected the downstream shell checks to fire")


def _binding_agreement_shell(
    output_composition: object,
) -> TimelineParentCompositionOutputBindingAgreement:
    from lawvm.core.timeline_occurrence import TimelineMapWorkspaceFinishBundle
    from lawvm.core.timeline_results import (
        TimelineFrozenOutputProduct,
        TimelineOutputVerificationAgreement,
    )

    account = _exact_shell(TimelineCompilationInputAccount)
    agreement = _agreement_shell(_checked_relation())
    object.__setattr__(agreement, "actual_input_account", account)
    product = _exact_shell(TimelineFrozenOutputProduct)
    shell = _exact_shell(TimelineParentCompositionOutputBindingAgreement)
    object.__setattr__(shell, "parent_agreement", agreement)
    object.__setattr__(shell, "input_account", account)
    object.__setattr__(shell, "finished_product", product)
    object.__setattr__(shell, "bound_product", product)
    object.__setattr__(
        shell, "output_verification", _exact_shell(TimelineOutputVerificationAgreement)
    )
    object.__setattr__(
        shell, "finish_bundle", _exact_shell(TimelineMapWorkspaceFinishBundle)
    )
    object.__setattr__(shell, "returned_timelines", {})
    object.__setattr__(shell, "output_composition", output_composition)
    return shell


def test_output_binding_refuses_subclassed_checked_composition() -> None:
    """The output-binding match refuses a subclassed output composition."""

    SubOutput = _runtime_subclass(TimelineParentCheckedOutputComposition)
    relation = _checked_relation()
    binding = _exact_shell(TimelineCheckedHistoryOutputBindingAgreement)
    subclassed = SubOutput(relation=relation, output_binding=binding)
    with pytest.raises(TypeError, match="exact checked composition"):
        TimelineParentCompositionOutputBindingAgreement.__post_init__(
            _binding_agreement_shell(subclassed)
        )


def test_output_binding_admits_exact_checked_composition() -> None:
    """An exact output composition proceeds past the exact-type check."""

    relation = _checked_relation()
    binding = _exact_shell(TimelineCheckedHistoryOutputBindingAgreement)
    exact = TimelineParentCheckedOutputComposition(
        relation=relation, output_binding=binding
    )
    try:
        TimelineParentCompositionOutputBindingAgreement.__post_init__(
            _binding_agreement_shell(exact)
        )
    except (TypeError, ValueError, AttributeError) as exc:
        assert "exact checked composition" not in str(exc)
        return
    raise AssertionError("expected the downstream shell checks to fire")
