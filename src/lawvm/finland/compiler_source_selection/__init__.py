"""Finland-local compiler-source selection programme (W3A).

Implements the first maintained owners for
``notes/LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md`` under the 2026-10-22
owner YES-WITH-CONDITIONS disposition.

This package does not yet select revisions, read bytes into the compiler, or
delete ``amendment_selection`` / ``read_source_staged`` choosers. Emission remains
BANK; parent Outside-ordinary / receiving / PIT remain OPEN.
"""

from lawvm.finland.compiler_source_selection.requirement import (
    CompilerSourceCompilationClaim,
    CompilerSourceRequirement,
    CompilerSourceRequirementSet,
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
)
from lawvm.finland.compiler_source_selection.universe import (
    PinnedCandidateUniverse,
    PinnedUniverseMember,
    build_pinned_candidate_universe,
    population_root_for_members,
)
from lawvm.finland.compiler_source_selection.check_universe import (
    PinnedUniverseViolation,
    check_pinned_candidate_universe,
)

__all__ = (
    "CompilerSourceCompilationClaim",
    "CompilerSourceRequirement",
    "CompilerSourceRequirementSet",
    "FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0",
    "FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0",
    "PinnedCandidateUniverse",
    "PinnedUniverseMember",
    "PinnedUniverseViolation",
    "build_pinned_candidate_universe",
    "check_pinned_candidate_universe",
    "population_root_for_members",
)
