"""Retained selected-family process handoff bundle (D1-R1).

Carries the selection computation (including universe population root) and the
pinned universe needed to recompute selection roots, plus the staged admission.
Does not reselect or rebuild the universe from a single selected use.
"""


from dataclasses import dataclass
from typing import Union

from lawvm.finland.compiler_source_selection.admit_staged_input import (
    StagedCompilerSourceAdmission,
)
from lawvm.finland.compiler_source_selection.selection import (
    FinlandCompilerSourceSelectionComputation,
)
from lawvm.finland.compiler_source_selection.universe import PinnedCandidateUniverse

SelectedFamilyProcessHandoff = Union[
    "FinlandSelectedFamilyProcessHandoffBundle",
    StagedCompilerSourceAdmission,
]


@dataclass(frozen=True, slots=True)
class FinlandSelectedFamilyProcessHandoffBundle:
    """Production custody for selected-family plan construction."""

    selection_computation: FinlandCompilerSourceSelectionComputation
    pinned_universe: PinnedCandidateUniverse
    staged_admission: StagedCompilerSourceAdmission

    def __post_init__(self) -> None:
        if (
            self.selection_computation.universe_population_root
            != self.pinned_universe.population_root
        ):
            raise ValueError(
                "selection computation universe_population_root must equal "
                "pinned_universe.population_root"
            )
        if self.selection_computation.requirement_set != self.pinned_universe.requirement_set:
            raise ValueError(
                "selection computation requirement_set must equal "
                "pinned_universe.requirement_set"
            )


def staged_admission_from_selected_family_handoff(
    handoff: SelectedFamilyProcessHandoff,
) -> StagedCompilerSourceAdmission:
    """Unwrap staged admission from a bundle or bare admission carrier."""
    if type(handoff) is FinlandSelectedFamilyProcessHandoffBundle:
        return handoff.staged_admission
    if type(handoff) is StagedCompilerSourceAdmission:
        return handoff
    raise TypeError(
        "selected-family handoff must be FinlandSelectedFamilyProcessHandoffBundle "
        "or StagedCompilerSourceAdmission"
    )
