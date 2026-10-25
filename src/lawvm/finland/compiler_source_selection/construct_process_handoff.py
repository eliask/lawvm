"""Construct process handoff from a checked selected-family requirement.

Named owner of “build ``compiler_source_handoff`` from the maintained W3A
requirement/profile contract before ``process_muutoslaki``”. Performs one
pre-process staged admit; does not PAC-acquire and does not resurrect demo
consume helpers. Unmatched parent/amendment pairs return None so the
incumbent unbound WAIST #1 path remains available.

Retains ``FinlandCompilerSourceSelectionComputation`` and the pinned universe
on ``FinlandSelectedFamilyProcessHandoffBundle`` (D1-R1) — no reselection.
"""

from lawvm.finland.compiler_source_selection.admit_staged_input import (
    admit_selected_compiler_source_from_staged_store,
)
from lawvm.finland.compiler_source_selection.requirement import (
    CompilerSourceRequirementSet,
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    make_selected_source_read_request,
    primary_selected_use,
)
from lawvm.finland.compiler_source_selection.selection import select_compiler_sources
from lawvm.finland.compiler_source_selection.staged_selected_read import (
    SupportsStagedSourceRead,
)
from lawvm.finland.compiler_source_selection.universe import (
    PinnedUniverseMember,
    build_pinned_candidate_universe,
    reviewed_farchive_content_commitment,
)
from lawvm.finland.source_compilation_plan.handoff_bundle import (
    FinlandSelectedFamilyProcessHandoffBundle,
)

# Maintained selected-family profiles. Eligibility is claim match against these
# requirement sets (profile/requirement contract), not a bare statute-id gate.
_MAINTAINED_SELECTED_FAMILY_REQUIREMENT_SETS: tuple[CompilerSourceRequirementSet, ...] = (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
)


def maintained_selected_family_requirement_set(
    *,
    amendment_id: str,
    parent_id: str,
) -> CompilerSourceRequirementSet | None:
    """Return the maintained requirement set for this amending→affected pair.

    Match is on ``CompilerSourceCompilationClaim`` amending/affected work ids
    from the registered profiles. Unregistered pairs are unbound (None).
    """
    for requirement_set in _MAINTAINED_SELECTED_FAMILY_REQUIREMENT_SETS:
        claim = requirement_set.claim
        if (
            claim.amending_work_id == amendment_id
            and claim.affected_work_id == parent_id
        ):
            return requirement_set
    return None


def construct_selected_compiler_source_process_handoff(
    store: SupportsStagedSourceRead,
    *,
    amendment_id: str,
    parent_id: str,
) -> FinlandSelectedFamilyProcessHandoffBundle | None:
    """Build the process handoff bundle for a qualified selected-family invocation.

    Returns None when the pair is not a maintained selected-family claim
    (caller keeps unbound WAIST #1). For a matched claim, always returns a
    bundle with staged admission (CONSUMABLE or typed refusal) — never silently
    falls back to id-keyed in-process acquire for that family.
    """
    requirement_set = maintained_selected_family_requirement_set(
        amendment_id=amendment_id,
        parent_id=parent_id,
    )
    if requirement_set is None:
        return None

    tip_pin = requirement_set.claim.tip_pin
    reviewed = reviewed_farchive_content_commitment(tip_pin, amendment_id)
    if reviewed is None:
        raise RuntimeError(
            "qualified selected-family claim has no reviewed content commitment "
            f"for tip_pin={tip_pin!r} amendment_id={amendment_id!r}"
        )
    content_digest, revision_id = reviewed
    member = PinnedUniverseMember(
        amendment_id=amendment_id,
        edge_kind="amends",
        archive_present=True,
        revision_id=revision_id,
        content_digest=content_digest,
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        requirement_set,
        members=(member,),
        tip_pin=tip_pin,
    )
    selection = select_compiler_sources(universe)
    if selection.selected_set is None:
        raise RuntimeError(
            "qualified selected-family requirement matched but selection did not "
            f"produce a selected set for {amendment_id!r}→{parent_id!r} "
            f"(outcome={selection.outcome})"
        )
    use = primary_selected_use(selection.selected_set)
    admission = admit_selected_compiler_source_from_staged_store(
        store, make_selected_source_read_request(use)
    )
    return FinlandSelectedFamilyProcessHandoffBundle(
        selection_computation=selection,
        pinned_universe=universe,
        staged_admission=admission,
    )
