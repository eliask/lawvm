"""Finland-local compiler-source selection programme (W3A).

Implements the first maintained owners for
``notes/LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md`` under the 2026-10-22
owner YES-WITH-CONDITIONS disposition.

Steps landed: requirement + pinned universe (2), pure selection (3),
selected-read binding (4), staged I/O adapter + SelectedCompilerSourceInput (5 prep),
PAC consume helper (pre-cutover), and pure §13.3 selected compilation account
carrier (open-slot seed/complete), typed compilation failure (C1v4 retention;
no process wiring yet). Does not yet replace
process_pipeline or delete ``amendment_selection`` choosers. Emission remains
BANK; parent Outside-ordinary / receiving / PIT remain OPEN.
"""

from lawvm.finland.compiler_source_selection.admit_staged_input import (
    StagedCompilerSourceAdmission,
    admit_selected_compiler_source_from_staged_store,
)
from lawvm.finland.compiler_source_selection.check_consume_selected_input import (
    SelectedInputConsumeViolation,
    check_selected_compiler_source_consume,
)
from lawvm.finland.compiler_source_selection.check_compiler_source_input import (
    CompilerSourceInputCheckViolation,
    check_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.check_selected_read import (
    SelectedReadCheckViolation,
    check_selected_source_read_binding,
)
from lawvm.finland.compiler_source_selection.check_selection import (
    SelectionCheckViolation,
    check_compiler_source_selection,
)
from lawvm.finland.compiler_source_selection.check_universe import (
    PinnedUniverseViolation,
    check_pinned_candidate_universe,
)
from lawvm.finland.compiler_source_selection.consume_selected_input import (
    SelectedCompilerSourceConsumeResult,
    consume_selected_compiler_source_input,
    isolate_raw_source_correction_disposition,
    process_acquisition_context_from_selected_input,
)
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    CompilerSourceInputComputation,
    CompilerSourceInputOutcome,
    SelectedCompilerSourceInput,
    build_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.requirement import (
    CompilerSourceCompilationClaim,
    CompilerSourceRequirement,
    CompilerSourceRequirementSet,
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
)
from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
    SelectedCompilerSourceCompilationFailure,
)
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    OpenSelectedCompilerSourceCompilationSlot,
    SelectedCompilerSourceCompilationAccount,
    SelectedSourceCompilationOutcome,
    bind_policy_on_open_slot,
    build_selected_compilation_account_compilation_contradicted,
    build_selected_compilation_account_compilation_unavailable,
    build_selected_compilation_account_compilation_withheld,
    build_selected_compilation_account_consumed,
    build_selected_compilation_account_read_contradicted,
    build_selected_compilation_account_read_unavailable,
    build_selected_compilation_account_refused_before_policy,
    complete_open_selected_compilation_account,
    seed_open_selected_compilation_account,
    validate_selected_compiler_source_compilation_account,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAccount,
    SelectedSourceReadAttempt,
    SelectedSourceReadOutcome,
    SelectedSourceReadRequest,
    bind_selected_source_read,
    make_selected_source_read_request,
    primary_selected_use,
)
from lawvm.finland.compiler_source_selection.selection import (
    FinlandCompilerSourceSelectionComputation,
    FinlandSelectedCompilerSourceSet,
    FinlandSelectedCompilerSourceUse,
    SelectionSetOutcome,
    select_compiler_sources,
)
from lawvm.finland.compiler_source_selection.staged_selected_read import (
    ValidatedStagedSourceAttempt,
    bind_selected_compiler_source_from_staged_result,
    read_selected_compiler_source_staged,
    validate_selected_staged_source,
)
from lawvm.finland.compiler_source_selection.universe import (
    PinnedCandidateUniverse,
    PinnedUniverseMember,
    build_pinned_candidate_universe,
    population_root_for_members,
    reviewed_farchive_revision_id,
)

__all__ = (
    "CompilerSourceCompilationClaim",
    "CompilerSourceInputCheckViolation",
    "CompilerSourceInputComputation",
    "CompilerSourceInputOutcome",
    "CompilerSourceRequirement",
    "CompilerSourceRequirementSet",
    "FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0",
    "FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0",
    "FinlandCompilerSourceSelectionComputation",
    "FinlandSelectedCompilerSourceSet",
    "FinlandSelectedCompilerSourceUse",
    "PinnedCandidateUniverse",
    "PinnedUniverseMember",
    "PinnedUniverseViolation",
    "SelectedCompilerSourceInput",
    "OpenSelectedCompilerSourceCompilationSlot",
    "SelectedCompilerSourceCompilationAccount",
    "SelectedCompilerSourceCompilationFailure",
    "SelectedSourceCompilationOutcome",
    "bind_policy_on_open_slot",
    "build_selected_compilation_account_compilation_contradicted",
    "build_selected_compilation_account_compilation_unavailable",
    "build_selected_compilation_account_compilation_withheld",
    "build_selected_compilation_account_consumed",
    "build_selected_compilation_account_read_contradicted",
    "build_selected_compilation_account_read_unavailable",
    "build_selected_compilation_account_refused_before_policy",
    "complete_open_selected_compilation_account",
    "seed_open_selected_compilation_account",
    "validate_selected_compiler_source_compilation_account",
    "SelectedReadCheckViolation",
    "SelectedSourceAttemptOutcome",
    "SelectedSourceReadAccount",
    "SelectedSourceReadAttempt",
    "SelectedSourceReadOutcome",
    "SelectedSourceReadRequest",
    "SelectionCheckViolation",
    "SelectionSetOutcome",
    "StagedCompilerSourceAdmission",
    "ValidatedStagedSourceAttempt",
    "admit_selected_compiler_source_from_staged_store",
    "process_acquisition_context_from_selected_input",
    "consume_selected_compiler_source_input",
    "check_selected_compiler_source_consume",
    "isolate_raw_source_correction_disposition",
    "SelectedInputConsumeViolation",
    "SelectedCompilerSourceConsumeResult",
    "bind_selected_compiler_source_from_staged_result",
    "bind_selected_source_read",
    "build_pinned_candidate_universe",
    "build_selected_compiler_source_input",
    "check_compiler_source_selection",
    "check_pinned_candidate_universe",
    "check_selected_compiler_source_input",
    "check_selected_source_read_binding",
    "make_selected_source_read_request",
    "population_root_for_members",
    "primary_selected_use",
    "read_selected_compiler_source_staged",
    "reviewed_farchive_revision_id",
    "select_compiler_sources",
    "validate_selected_staged_source",
)
