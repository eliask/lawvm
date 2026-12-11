"""Transparent direct-section family assembly route + non-positive refusal.

Family-scoped receiving gate for the first transparent
``statuteProvisionsWrapper`` migration subject. Route membership is decided
by typed producers/checkers independently of cut-2 / selected-state /
temporal success. Protection is owned by the exact typed route: protected
non-positive subjects refuse before fold-backed product build. Only
independently established outside-family subjects may continue on
predecessors.

Positive fold-free assembly, checked-origin mint, serving activation, and
predecessor deletion are **not** authorized here. Work identifiers are
witnesses only.
"""

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING

from lawvm.core.ir import IRStatute
from lawvm.core.address_closed_legal_state import (
    DocumentaryCompartmentEvidence,
    DocumentaryCompartmentKind,
    LegalStateScope,
)
from lawvm.core.selected_legal_state_cut import (
    BaseOriginUnavailable,
    CheckedBaseLegalState,
    HistoryNotCompiled,
    MaterializationCompleted,
    MaterializationUnavailable,
    SelectedLegalStateOutcome,
    SelectedLegalStatePrerequisite,
    SelectedLegalStateRequest,
    _check_selected_legal_state_admitted,
    check_selected_legal_state,
    selected_legal_state_premise_prerequisites,
)
from lawvm.core.timeline_results import (
    TimelineParentCompositionReceivingInput,
    VerifiedParentReceivingSubject,
    VerifiedTimelineCompilation,
)
from lawvm.finland.base_source_set import (
    BaseSourceRole,
    FinlandBaseSourceReadBinding,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.base_source_set.request import BaseSourceSetClaimedScope
from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.enactment_genesis import (
    EnactmentGenesisCheckFinding,
    FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1,
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0,
    FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
    FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
    FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
    FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_V1,
    FinlandBaseBodyFragmentComputation,
    FragmentCompositionCheckViolation,
    FragmentCompositionOutcome,
    FragmentElaborationOutcome,
    InterpretationResidualRuleId,
    InterpretationResidualScopeKind,
    InterpretationResidualWitnessRow,
    compute_finland_enactment_genesis,
    make_enactment_genesis_request,
)
from lawvm.finland.exact_source_topology import (
    ExactSourceTopologyCheckViolation,
    FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
    SourceTopologyOutcome,
    check_finland_exact_source_topology,
    compute_finland_exact_source_topology,
    make_exact_source_topology_request,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    _check_body_fragment_composition_given_genesis_check,
    _compute_body_fragment_composition_given_genesis_check,
)
from lawvm.finland.enactment_genesis.check import (
    _check_enactment_genesis_given_topology_check,
)
from lawvm.finland.exact_source_topology.account import FinlandExactSourceTopologyComputation
from lawvm.finland.exact_source_topology.population import AKN_NS
from lawvm.finland.exact_source_topology.syntax import (
    FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
    FinlandFrozenSyntaxUnit,
    admit_finland_frozen_source_syntax,
)
from lawvm.finland.scoped_source_legal_topology import (
    FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
    FinlandScopedSourceToLegalTopologyComputation,
    ScopedSourceLegalDispositionKind,
    ScopedSourceLegalTopologyCheckViolation,
    ScopedSourceToLegalOutcome,
    compute_finland_scoped_source_legal_topology,
    make_scoped_source_legal_topology_request,
)
from lawvm.finland.scoped_source_legal_topology.check import (
    _check_scoped_source_legal_topology_given_topology_check,
)
from lawvm.finland.scoped_source_legal_topology.profile import (
    PROVISIONS_WRAPPER_LOCAL_NAME,
    WRAPPER_NAME_ATTR_EXPANDED,
)

if TYPE_CHECKING:
    from lawvm.core.address_occupancy_materialization import (
        AddressOccupancyMaterializationCompleted,
        AddressOccupancyMaterializationOutcome,
    )
    from lawvm.core.timeline_plan import PlannedGenesisOrigin
    from lawvm.core.timeline_results import GenesisInitialHistory
    from lawvm.finland.original_enactment_source_completeness.absence import (
        CapturedOriginalAbsenceAssessment,
        ReplayOriginalSourceCapture,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        CheckedFinlandBaseOrigin,
        GenesisBaseSeedLocusCrosswalk,
        GenesisBaseSeedProjectionReceipt,
    )
    from lawvm.finland.enactment_genesis.original_source_scope import (
        OriginalSourceScopeComputation,
        OriginalSourceScopeRequest,
    )
    from lawvm.finland.fixed_term_expiry import FixedTermExtraction
    from lawvm.finland.replay_request import _OrdinaryDatedSectionRead, _StockSectionRead
    from lawvm.finland.statute import StatuteContext


# Declared consumer binding tip / assembly profile (refusal owner; not a mint).
FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_ADMISSION_V0 = (
    "fi_transparent_direct_section_family_assembly_admission_v0"
)
_TIP_PIN = FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_ADMISSION_V0
_ABRIDGED_GAP_MARKER = b"Puuttuu luvut"

# Outside-family residual reasons retained on the refusal/continuation account.
# Nested/foreign wrapper residuals may appear on unrelated sibling subtrees;
# they are evidence only and do not by themselves authorize whole-route
# OUTSIDE_FAMILY continuation (see `_SUBJECT_OUTSIDE_FAMILY_RESIDUALS`).
_OUTSIDE_FAMILY_RESIDUALS = frozenset(
    {
        InterpretationResidualRuleId.MIXED_OR_NONSECTION_WRAPPER_CHILDREN,
        InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY,
        InterpretationResidualRuleId.NESTED_OR_FOREIGN_WRAPPER,
    }
)

# Owner ruling 2026-11-06 §2
#: preface,
# preamble and conclusions are documentary source evidence outside the
# Finnish legal-state value, retained and accounted. A compartment is read
# from the exact element name, or from the exact ``name`` attribute of a
# Finlex ``hcontainer``, of the root the scoped topology owner already
# classifies as publication-only.
FI_DOCUMENTARY_COMPARTMENT_RESIDUAL_V1 = "fi_documentary_compartment_residual_v1"
_DOCUMENTARY_COMPARTMENTS: Mapping[str, DocumentaryCompartmentKind] = MappingProxyType(
    {
        "preface": DocumentaryCompartmentKind.PREFACE,
        "preamble": DocumentaryCompartmentKind.PREAMBLE,
        "conclusions": DocumentaryCompartmentKind.CONCLUSIONS,
    }
)

# Body-direct provisions-wrapper qualification failures that prove the exact
# family subject itself is outside. Emitted only for PRIMARY_BODY-direct
# wrappers by the interpretation residual owner — not for nested siblings.
_SUBJECT_OUTSIDE_FAMILY_RESIDUALS = frozenset(
    {
        InterpretationResidualRuleId.MIXED_OR_NONSECTION_WRAPPER_CHILDREN,
        InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY,
    }
)

# Failed qualification of a body-direct carrier candidate. Dominates unrelated
# sibling outside-family residuals for whole-route membership.
_UNRESOLVED_CARRIER_QUALIFICATION_RESIDUALS = frozenset(
    {
        InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE,
    }
)


class TransparentFamilyRouteMembership(StrEnum):
    """Layer A — strangler membership (independent of admission success)."""

    IN_FAMILY = "transparent_direct_section_family_in_route"
    OUTSIDE_FAMILY = "transparent_direct_section_family_outside"
    UNKNOWN = "transparent_direct_section_family_route_unknown"
    NOT_APPLICABLE = "transparent_direct_section_family_not_applicable"


class TransparentFamilyAdmissionDisposition(StrEnum):
    """Layer B — success-dependent admission terminals (non-positive only)."""

    WITHHELD = "TransparentFamilyAssemblyAdmissionWithheld"
    UNAVAILABLE = "TransparentFamilyAssemblyAdmissionUnavailable"
    CONTRADICTED = "TransparentFamilyAssemblyAdmissionContradicted"


@dataclass(frozen=True, slots=True)
class TransparentFamilyAssemblyBinding:
    """Exact revision + declared profile pair for the selected family."""

    revision_id: str
    work_id: str
    content_digest: str
    topology_profile_id: str
    parser_freeze_policy_id: str
    genesis_profile_id: str
    interpretation_policy_id: str
    plain_content_profile_id: str
    fragment_elaboration_profile_id: str
    composition_profile_id: str
    assembly_profile_id: str
    fragment_profile_pairing_id: str


@dataclass(frozen=True, slots=True)
class DocumentaryOutsideValueResidual:
    """One outside-fragment residual inside a documentary compartment.

    The residual row stays in ``outside_fragment_residuals``; this row only
    classifies it under ``rule_id`` (``FI_DOCUMENTARY_COMPARTMENT_RESIDUAL_V1``). The
    compartment evidence binds the scoped publication-only disposition of the
    compartment root.
    """

    rule_id: str
    residual_root: str
    compartment_root_occurrence_id: str
    compartment: DocumentaryCompartmentEvidence


class PrivateHistoryRefusalKind(StrEnum):
    """Closed set of expected private-history build refusals."""

    TIMELINE_CHECKED_HISTORY_COMPOSITION = (
        "TimelineCheckedHistoryCompositionRefusal"
    )
    TIMELINE_CHECKED_HISTORY_OUTPUT_BINDING = (
        "TimelineCheckedHistoryOutputBindingRefusal"
    )
    TIMELINE_OUTPUT_VERIFICATION = "TimelineOutputVerificationRefusal"
    VERIFIED_TIMELINE_COMPILATION = "VerifiedTimelineCompilationRefusal"
    FINLAND_PARENT_COMPOSITION_RECEIVING = (
        "FinlandParentCompositionReceivingRefusal"
    )
    FINLAND_PARENT_COMPOSITION_OUTCOME = (
        "FinlandParentCompositionReceivingOutcomeRefusal"
    )
    FINLAND_PARENT_OUTSIDE_COMPOSITION_OUTCOME = (
        "FinlandParentOutsideCompositionOutcomeRefusal"
    )
    FINLAND_PARENT_OUTSIDE_ORDINARY_COMPOSITION_OUTCOME = (
        "FinlandParentOutsideOrdinaryCompositionOutcomeRefusal"
    )
    VERIFIED_COMPILATION_UNAVAILABLE = (
        "PrivateHistoryVerifiedCompilationUnavailableRefusal"
    )


@dataclass(frozen=True, slots=True)
class PrivateHistoryAttemptRefusal:
    """Typed evidence for a private history build that refused.

    ``refusal_kind`` is a closed vocabulary, not a free string. ``detail`` is
    a bounded display message; ``detail_root`` commits the full message so a
    truncated display cannot collapse two different failures.
    """

    refusal_kind: PrivateHistoryRefusalKind
    detail: str
    detail_root: str

    def __post_init__(self) -> None:
        if type(self.refusal_kind) is not PrivateHistoryRefusalKind:
            raise TypeError(
                "private-history refusal requires its exact refusal kind"
            )
        if type(self.detail) is not str or type(self.detail_root) is not str:
            raise TypeError("private-history refusal requires string evidence")


@dataclass(frozen=True, slots=True)
class TransparentFamilyAssemblyEvaluation:
    """Route + non-positive admission account for one exact binding.

    ``scoped_source_legal_topology_*`` fields are topology evidence only
    (§2.2 / W4A-2). They do not authorize ``selected_legal_state_present``.
    """

    binding: TransparentFamilyAssemblyBinding
    route: TransparentFamilyRouteMembership
    admission: TransparentFamilyAdmissionDisposition | None
    cut2_outcome: FragmentElaborationOutcome | None
    composition_outcome: FragmentCompositionOutcome | None
    selected_legal_state_present: bool
    positive_carrier_count: int
    outside_fragment_residual_count: int
    outside_fragment_residuals: tuple[InterpretationResidualWitnessRow, ...]
    documentary_outside_value_residuals: tuple[DocumentaryOutsideValueResidual, ...]
    outside_family_residual_ids: tuple[str, ...]
    topology_check_violations: tuple[ExactSourceTopologyCheckViolation, ...]
    scoped_source_legal_topology_outcome: ScopedSourceToLegalOutcome | None
    scoped_source_legal_topology_profile_id: str | None
    scoped_source_legal_topology_check_violations: tuple[
        ScopedSourceLegalTopologyCheckViolation, ...
    ]
    scoped_source_legal_topology_check_root: str | None
    scoped_source_legal_topology_residual_codes: tuple[str, ...]
    genesis_check_violations: tuple[EnactmentGenesisCheckFinding, ...]
    composition_check_violations: tuple[FragmentCompositionCheckViolation, ...]
    reason_code: str
    detail: str
    # Pre-build checked-base premise retained for the private selected-cut
    # check. It never authorizes publication by itself.
    checked_base_premise: CheckedBaseLegalState | BaseOriginUnavailable | None = None
    checked_commencement: str | None = None
    checked_origin: "CheckedFinlandBaseOrigin | None" = None
    planned_genesis_origin: "PlannedGenesisOrigin | None" = None
    genesis_base_seed_crosswalk: "GenesisBaseSeedLocusCrosswalk | None" = None
    genesis_initial_history: "GenesisInitialHistory | None" = None
    genesis_base_seed_projection_receipt: (
        "GenesisBaseSeedProjectionReceipt | None"
    ) = None
    # Attempt custody is orthogonal to the evaluated legal value.
    _replay_source: "ReplayOriginalSourceCapture | None" = field(default=None, repr=False, compare=False)
    _checked_dated_cut_custody: "_CheckedDatedCutCustody | None" = field(default=None, repr=False, compare=False)
    selected_legal_state_request: SelectedLegalStateRequest | None = None
    selected_legal_state_outcome: (
        "SelectedLegalStateOutcome | AddressOccupancyMaterializationCompleted | None"
    ) = None
    selected_legal_state_check_violations: tuple[str, ...] = ()
    selected_legal_state_occupancy_outcome: (
        "AddressOccupancyMaterializationOutcome | None"
    ) = None
    selected_legal_state_occupancy_check_violations: tuple[str, ...] = ()
    private_history_refusal: PrivateHistoryAttemptRefusal | None = None
    original_source_absence: "CapturedOriginalAbsenceAssessment | None" = None
    # Prepared in this exact source evaluation, but exposed to runtime only
    # after its existing genesis base-seed projection receipt succeeds.
    checked_original_fixed_term_expiry: "FixedTermExtraction | None" = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False, eq=False)
class _CheckedDatedCutCustody:
    """The cut producer's exact checked query, outcome and original-source operands."""

    request: SelectedLegalStateRequest
    outcome: MaterializationCompleted
    context: "StatuteContext"
    original: "CapturedOriginalAbsenceAssessment"
    original_origin: "CheckedFinlandBaseOrigin | None"
    ordinary_dated_section_read: "_OrdinaryDatedSectionRead | None" = None
    original_fixed_term_expiry: "FixedTermExtraction | None" = None
    original_condition_receipt: "GenesisBaseSeedProjectionReceipt | None" = None
    stock_section_read: "_StockSectionRead | None" = None
    stock_source_binding: TransparentFamilyAssemblyBinding | None = None


class TransparentDirectSectionFamilyAssemblyRefusal(ValueError):
    """Protected-route non-positive refusal before fold-backed product build."""

    __slots__ = ("evaluation",)

    def __init__(self, *, evaluation: TransparentFamilyAssemblyEvaluation) -> None:
        if type(evaluation) is not TransparentFamilyAssemblyEvaluation:
            raise TypeError(
                "transparent-family assembly refusal requires its typed evaluation"
            )
        if evaluation.route not in (
            TransparentFamilyRouteMembership.IN_FAMILY,
            TransparentFamilyRouteMembership.UNKNOWN,
        ):
            raise ValueError(
                "transparent-family assembly refusal requires a protected route"
            )
        if evaluation.admission is None:
            raise ValueError(
                "transparent-family assembly refusal requires a non-positive "
                "admission terminal"
            )
        self.evaluation = evaluation
        super().__init__(
            "FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_REFUSED: "
            f"{evaluation.route.value}:{evaluation.admission.value}:"
            f"{evaluation.reason_code}"
        )


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _declared_binding(*, work_id: str, payload: bytes) -> TransparentFamilyAssemblyBinding:
    digest = _digest(payload)
    revision_id = f"rev:farchive:{work_id}:{digest[:16]}"
    return TransparentFamilyAssemblyBinding(
        revision_id=revision_id,
        work_id=work_id,
        content_digest=digest,
        topology_profile_id=FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
        parser_freeze_policy_id=FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
        genesis_profile_id=FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        interpretation_policy_id=FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1,
        plain_content_profile_id=FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
        fragment_elaboration_profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
        composition_profile_id=FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
        assembly_profile_id=FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_ADMISSION_V0,
        fragment_profile_pairing_id=FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_V1,
    )


def _protective_unavailable(
    *,
    binding: TransparentFamilyAssemblyBinding,
    reason_code: str,
    detail: str,
    positive_carrier_count: int = 0,
    outside_fragment_residuals: tuple[InterpretationResidualWitnessRow, ...] = (),
    documentary_outside_value_residuals: tuple[DocumentaryOutsideValueResidual, ...] = (),
    outside_family_residual_ids: tuple[str, ...] = (),
    topology_check_violations: tuple[ExactSourceTopologyCheckViolation, ...] = (),
    scoped_source_legal_topology_outcome: ScopedSourceToLegalOutcome | None = None,
    scoped_source_legal_topology_profile_id: str | None = None,
    scoped_source_legal_topology_check_violations: tuple[
        ScopedSourceLegalTopologyCheckViolation, ...
    ] = (),
    scoped_source_legal_topology_check_root: str | None = None,
    scoped_source_legal_topology_residual_codes: tuple[str, ...] = (),
    genesis_check_violations: tuple[EnactmentGenesisCheckFinding, ...] = (),
    composition_check_violations: tuple[FragmentCompositionCheckViolation, ...] = (),
    cut2_outcome: FragmentElaborationOutcome | None = None,
    composition_outcome: FragmentCompositionOutcome | None = None,
) -> TransparentFamilyAssemblyEvaluation:
    return TransparentFamilyAssemblyEvaluation(
        binding=binding,
        route=TransparentFamilyRouteMembership.UNKNOWN,
        admission=TransparentFamilyAdmissionDisposition.UNAVAILABLE,
        cut2_outcome=cut2_outcome,
        composition_outcome=composition_outcome,
        selected_legal_state_present=False,
        positive_carrier_count=positive_carrier_count,
        outside_fragment_residual_count=len(outside_fragment_residuals),
        outside_fragment_residuals=outside_fragment_residuals,
        documentary_outside_value_residuals=documentary_outside_value_residuals,
        outside_family_residual_ids=outside_family_residual_ids,
        topology_check_violations=topology_check_violations,
        scoped_source_legal_topology_outcome=scoped_source_legal_topology_outcome,
        scoped_source_legal_topology_profile_id=scoped_source_legal_topology_profile_id,
        scoped_source_legal_topology_check_violations=(
            scoped_source_legal_topology_check_violations
        ),
        scoped_source_legal_topology_check_root=(
            scoped_source_legal_topology_check_root
        ),
        scoped_source_legal_topology_residual_codes=(
            scoped_source_legal_topology_residual_codes
        ),
        genesis_check_violations=genesis_check_violations,
        composition_check_violations=composition_check_violations,
        reason_code=reason_code,
        detail=detail,
    )


def _binding_mismatch_fields(
    *,
    declared: TransparentFamilyAssemblyBinding,
    required: TransparentFamilyAssemblyBinding,
) -> tuple[str, ...]:
    """Compare every load-bearing binding field by explicit typed access."""
    mismatch: list[str] = []
    if required.work_id != declared.work_id:
        mismatch.append("work_id")
    if required.revision_id != declared.revision_id:
        mismatch.append("revision_id")
    if required.content_digest != declared.content_digest:
        mismatch.append("content_digest")
    if required.topology_profile_id != declared.topology_profile_id:
        mismatch.append("topology_profile_id")
    if required.parser_freeze_policy_id != declared.parser_freeze_policy_id:
        mismatch.append("parser_freeze_policy_id")
    if required.genesis_profile_id != declared.genesis_profile_id:
        mismatch.append("genesis_profile_id")
    if required.interpretation_policy_id != declared.interpretation_policy_id:
        mismatch.append("interpretation_policy_id")
    if required.plain_content_profile_id != declared.plain_content_profile_id:
        mismatch.append("plain_content_profile_id")
    if required.fragment_elaboration_profile_id != declared.fragment_elaboration_profile_id:
        mismatch.append("fragment_elaboration_profile_id")
    if required.composition_profile_id != declared.composition_profile_id:
        mismatch.append("composition_profile_id")
    if required.assembly_profile_id != declared.assembly_profile_id:
        mismatch.append("assembly_profile_id")
    if required.fragment_profile_pairing_id != declared.fragment_profile_pairing_id:
        mismatch.append("fragment_profile_pairing_id")
    return tuple(mismatch)


def evaluate_transparent_direct_section_family_assembly(
    *,
    work_id: str,
    owned_bytes: bytes,
    require_profiles: TransparentFamilyAssemblyBinding | None = None,
    replay_base: IRStatute | None = None,
    scope_request: OriginalSourceScopeRequest | None = None,
    source_scope: OriginalSourceScopeComputation | None = None,
    replay_source: "ReplayOriginalSourceCapture | None" = None,
    genesis_branch_id: str | None = None,
) -> TransparentFamilyAssemblyEvaluation:
    """Bind revision/profiles and decide route + non-positive admission.

    ``work_id`` is a witness only. Route membership does not require cut-2
    PRODUCED, selected state, or composition success. This pre-compilation
    boundary returns non-positive admission; the post-compilation selected-cut
    receiver establishes any positive. ``selected_legal_state_present`` is the selected-state
    cut owner's premise answer for this pre-compilation boundary.

    ``scope_request`` and ``source_scope`` are the checked original-source
    operands for this assessment. A ``replay_source`` supplies the archive
    population and correction operands for a fresh scope assessment.
    The two input forms are exclusive. Absent operands leave the base
    premise unavailable. ``replay_base`` is the history base; history itself
    stays uncompiled.

    ``genesis_branch_id`` is the explicit branch operand for the planned
    genesis origin. When supplied with a checked original, the evaluation
    retains the origin the history/base seed consumes. Absence leaves the
    planned-origin slot empty; it is not defaulted.

    Raw surface absence and failed qualification are protective non-positive
    terminals. Continuation requires positive, scoped structural
    non-membership from the typed outside-family residual owner.
    """
    from lawvm.finland.original_enactment_source_completeness.absence import ReplayOriginalSourceCapture

    if type(work_id) is not str or not work_id:
        raise TypeError("transparent-family assembly requires a work_id witness string")
    if type(owned_bytes) is not bytes:
        raise TypeError("transparent-family assembly requires owned source bytes")
    if replay_source is not None and (
        type(replay_source) is not ReplayOriginalSourceCapture
        or scope_request is not None
        or source_scope is not None
    ):
        raise TypeError("replay source capture requires its own original-source assessment")

    binding = _declared_binding(work_id=work_id, payload=owned_bytes)
    if require_profiles is not None:
        if type(require_profiles) is not TransparentFamilyAssemblyBinding:
            raise TypeError("require_profiles must be TransparentFamilyAssemblyBinding")
        mismatch_fields = _binding_mismatch_fields(
            declared=binding, required=require_profiles
        )
        if mismatch_fields:
            return _protective_unavailable(
                binding=binding,
                reason_code="binding_profile_or_revision_mismatch",
                detail="supplied binding does not match declared family profiles: "
                + ",".join(mismatch_fields),
            )

    if not owned_bytes:
        return _protective_unavailable(
            binding=binding,
            reason_code="owned_source_bytes_missing",
            detail="owned source bytes are empty; protective non-positive residual",
        )

    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id=work_id,
            revision_id=binding.revision_id,
            content_digest=binding.content_digest,
        )
        for role in roles
    )
    abridged = _ABRIDGED_GAP_MARKER in owned_bytes
    read_bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=role,
            expected_digest=binding.content_digest,
            observed_digest=binding.content_digest,
            abridged_gap_marker_present=abridged,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    bss = compute_finland_base_source_set(
        make_base_source_set_request(
            work_id=work_id,
            tip_pin=_TIP_PIN,
            selected_uses=uses,
            read_bindings=read_bindings,
            claimed_scope=BaseSourceSetClaimedScope.FINNISH_EXPRESSION,
        )
    )
    if bss.outcome is not BaseSourceSetOutcome.PRODUCED:
        return _protective_unavailable(
            binding=binding,
            reason_code="base_source_set_not_produced",
            detail=f"BSS outcome={bss.outcome.value}",
        )

    topology_request = make_exact_source_topology_request(
        tip_pin=_TIP_PIN,
        bss_computation=bss,
        owned_bytes_by_revision={binding.revision_id: owned_bytes},
    )
    topology = compute_finland_exact_source_topology(topology_request)
    # One topology check for this immutable ``topology``; the scoped and
    # genesis steps below consume it bound to the same object.
    topology_check = check_finland_exact_source_topology(topology_request, topology)
    topology_violations = topology_check.violations
    if (
        topology.outcome is not SourceTopologyOutcome.PRODUCED
        or topology.request is not topology_request
        or topology_violations
    ):
        # B-N3: do not invent a scoped §2.2 account when §2.1 is not produced.
        return _protective_unavailable(
            binding=binding,
            reason_code="source_topology_not_produced",
            detail=(
                f"topology outcome={topology.outcome.value}; "
                f"violations={len(topology_violations)}"
            ),
            topology_check_violations=tuple(topology_violations),
            scoped_source_legal_topology_outcome=None,
            scoped_source_legal_topology_profile_id=None,
            scoped_source_legal_topology_check_violations=(),
            scoped_source_legal_topology_check_root=None,
            scoped_source_legal_topology_residual_codes=(),
        )

    # Track B topology evidence (§2.2): producer + independent checker. Named
    # topology-evidence owner on this surface — Int-P remains strangler witness
    # only and must not authorize §2.2 claims for the same occurrences.
    scoped_request = make_scoped_source_legal_topology_request(
        tip_pin=_TIP_PIN,
        exact_source_topology=topology,
        profile_id=FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
    )
    scoped_topology = compute_finland_scoped_source_legal_topology(scoped_request)
    scoped_check = _check_scoped_source_legal_topology_given_topology_check(
        scoped_request, scoped_topology, topology_check
    )
    scoped_violations = scoped_check.violations
    scoped_check_root = scoped_check.check_root
    scoped_outcome = scoped_topology.outcome
    scoped_residuals = scoped_topology.account.residual_codes
    scoped_profile_id = scoped_request.profile_id

    genesis_request = make_enactment_genesis_request(
        tip_pin=_TIP_PIN,
        base_source_set=bss,
        exact_source_topology=topology,
    )
    genesis = compute_finland_enactment_genesis(genesis_request)
    # One genesis check for this immutable ``genesis``; composition consumes it.
    genesis_check = _check_enactment_genesis_given_topology_check(
        genesis_request, genesis, topology_check
    )
    genesis_violations = genesis_check.violations
    facet = genesis.elaboration.account.interpretation_observation
    residual_ids = tuple(
        sorted({str(row.residual_rule_id) for row in facet.residual_witnesses})
    )
    outside_family_ids = tuple(
        sorted(
            {
                str(row.residual_rule_id)
                for row in facet.residual_witnesses
                if row.residual_rule_id in _OUTSIDE_FAMILY_RESIDUALS
            }
        )
    )
    # Subject-scoped outside proof only: body-direct wrapper residuals that the
    # typed owner classifies as outside the first family. Sibling/subtree
    # NESTED_OR_FOREIGN_WRAPPER rows remain in outside_family_ids as evidence
    # but do not discharge an unresolved direct-section carrier candidate.
    subject_outside_family_ids = tuple(
        sorted(
            {
                str(row.residual_rule_id)
                for row in facet.residual_witnesses
                if row.residual_rule_id in _SUBJECT_OUTSIDE_FAMILY_RESIDUALS
            }
        )
    )
    unresolved_carrier_qualification = any(
        row.residual_rule_id in _UNRESOLVED_CARRIER_QUALIFICATION_RESIDUALS
        for row in facet.residual_witnesses
    )
    outside_fragment_residuals = tuple(
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    )
    documentary_residuals = _classify_documentary_residuals(
        rows=outside_fragment_residuals,
        topology=topology,
        scoped_topology=scoped_topology,
        owned_bytes=owned_bytes,
        parser_freeze_policy_id=binding.parser_freeze_policy_id,
    )
    first_family_carriers = tuple(
        row
        for row in facet.transparent_carriers
        if row.rule_id
        == FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0
    )
    positive_carrier_count = facet.positive_carrier_count

    if genesis_violations:
        return TransparentFamilyAssemblyEvaluation(
            binding=binding,
            route=TransparentFamilyRouteMembership.UNKNOWN,
            admission=TransparentFamilyAdmissionDisposition.CONTRADICTED,
            cut2_outcome=None,
            composition_outcome=None,
            selected_legal_state_present=False,
            positive_carrier_count=positive_carrier_count,
            outside_fragment_residual_count=len(outside_fragment_residuals),
            outside_fragment_residuals=outside_fragment_residuals,
            documentary_outside_value_residuals=documentary_residuals,
            outside_family_residual_ids=outside_family_ids,
            topology_check_violations=(),
            scoped_source_legal_topology_outcome=scoped_outcome,
            scoped_source_legal_topology_profile_id=scoped_profile_id,
            scoped_source_legal_topology_check_violations=tuple(scoped_violations),
            scoped_source_legal_topology_check_root=scoped_check_root,
            scoped_source_legal_topology_residual_codes=tuple(scoped_residuals),
            genesis_check_violations=tuple(genesis_violations),
            composition_check_violations=(),
            reason_code="enactment_genesis_check_failed",
            detail=(
                "genesis check violations="
                + ",".join(str(item) for item in genesis_violations)
            ),
        )

    # Layer A — route from structural family claim / independent non-membership.
    # Do not treat cut-2 PRODUCED (or its absence) as membership. Zero carriers,
    # unknown attributes, and other failed qualifications are protective
    # non-positive unless the typed owner proves the exact subject is outside.
    # Unrelated sibling outside-family residuals never clear an unresolved
    # direct-section carrier candidate.
    if positive_carrier_count >= 1 and first_family_carriers:
        route = TransparentFamilyRouteMembership.IN_FAMILY
        route_reason = "first_family_transparent_carrier_present"
    elif unresolved_carrier_qualification:
        route = TransparentFamilyRouteMembership.UNKNOWN
        route_reason = "route_membership_undecidable"
    elif subject_outside_family_ids:
        route = TransparentFamilyRouteMembership.OUTSIDE_FAMILY
        route_reason = "independent_outside_family_residual"
    else:
        route = TransparentFamilyRouteMembership.UNKNOWN
        route_reason = "route_membership_undecidable"

    if route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY:
        return TransparentFamilyAssemblyEvaluation(
            binding=binding,
            route=route,
            admission=None,
            cut2_outcome=None,
            composition_outcome=None,
            selected_legal_state_present=False,
            positive_carrier_count=positive_carrier_count,
            outside_fragment_residual_count=len(outside_fragment_residuals),
            outside_fragment_residuals=outside_fragment_residuals,
            documentary_outside_value_residuals=documentary_residuals,
            outside_family_residual_ids=outside_family_ids,
            topology_check_violations=(),
            scoped_source_legal_topology_outcome=scoped_outcome,
            scoped_source_legal_topology_profile_id=scoped_profile_id,
            scoped_source_legal_topology_check_violations=tuple(scoped_violations),
            scoped_source_legal_topology_check_root=scoped_check_root,
            scoped_source_legal_topology_residual_codes=tuple(scoped_residuals),
            genesis_check_violations=(),
            composition_check_violations=(),
            reason_code=route_reason,
            detail=";".join(residual_ids[:12]),
            _replay_source=replay_source,
        )

    if route is TransparentFamilyRouteMembership.UNKNOWN:
        return TransparentFamilyAssemblyEvaluation(
            binding=binding,
            route=route,
            admission=TransparentFamilyAdmissionDisposition.UNAVAILABLE,
            cut2_outcome=None,
            composition_outcome=None,
            selected_legal_state_present=False,
            positive_carrier_count=positive_carrier_count,
            outside_fragment_residual_count=len(outside_fragment_residuals),
            outside_fragment_residuals=outside_fragment_residuals,
            documentary_outside_value_residuals=documentary_residuals,
            outside_family_residual_ids=outside_family_ids,
            topology_check_violations=(),
            scoped_source_legal_topology_outcome=scoped_outcome,
            scoped_source_legal_topology_profile_id=scoped_profile_id,
            scoped_source_legal_topology_check_violations=tuple(scoped_violations),
            scoped_source_legal_topology_check_root=scoped_check_root,
            scoped_source_legal_topology_residual_codes=tuple(scoped_residuals),
            genesis_check_violations=(),
            composition_check_violations=(),
            reason_code=route_reason,
            detail=";".join(residual_ids[:12])
            if residual_ids
            else "no positive outside-family structural non-membership",
        )

    # Layer B — admission premises (always non-positive in this packet).
    composition = _compute_body_fragment_composition_given_genesis_check(
        genesis_request, genesis, genesis_check
    )
    # The origin slot is a reception candidate, not a composition mint.
    # Other mint slots stay on the account the checker recomputes.
    composition_check = _check_body_fragment_composition_given_genesis_check(
        genesis_request, _composition_for_base_reception(composition), genesis_check
    )
    cut2_outcome = composition.cut2.outcome
    composition_outcome = composition.outcome
    if composition_check:
        return TransparentFamilyAssemblyEvaluation(
            binding=binding,
            route=route,
            admission=TransparentFamilyAdmissionDisposition.CONTRADICTED,
            cut2_outcome=cut2_outcome,
            composition_outcome=composition_outcome,
            selected_legal_state_present=False,
            positive_carrier_count=positive_carrier_count,
            outside_fragment_residual_count=len(outside_fragment_residuals),
            outside_fragment_residuals=outside_fragment_residuals,
            documentary_outside_value_residuals=documentary_residuals,
            outside_family_residual_ids=outside_family_ids,
            topology_check_violations=(),
            scoped_source_legal_topology_outcome=scoped_outcome,
            scoped_source_legal_topology_profile_id=scoped_profile_id,
            scoped_source_legal_topology_check_violations=tuple(scoped_violations),
            scoped_source_legal_topology_check_root=scoped_check_root,
            scoped_source_legal_topology_residual_codes=tuple(scoped_residuals),
            genesis_check_violations=(),
            composition_check_violations=tuple(composition_check),
            reason_code="fragment_composition_check_failed",
            detail=(
                "composition check violations="
                + ",".join(str(item) for item in composition_check)
            ),
        )

    # The selected-state cut owner decides whether a cut can exist. This
    # boundary runs before history compilation. ``replay_base`` is the base
    # that compilation would consume; history itself stays uncompiled, so a
    # received base is still withheld. The checked scope operands are the
    # ones supplied for this attempt. A scoped body fragment or topology
    # evidence never fills the full-work base slot.
    attempt_request = scope_request
    attempt_scope = source_scope
    captured_absence = None
    if replay_source is not None and replay_source.population is not None:
        from lawvm.finland.enactment_genesis.original_source_scope import (
            OriginalSourceScopeRequest,
            SourceRegimeProductKind,
            _source_scope_from_original,
        )

        attempt_request = OriginalSourceScopeRequest(
            genesis_request,
            replay_source,
            claimed_product=(
                SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED
            ),
        )
        attempt_scope = _source_scope_from_original(
            attempt_request,
            composition,
        )
        captured_absence = attempt_scope.absence
    checked_base_premise, checked_origin = _checked_base_premise(
        composition,
        scope_request=attempt_request,
        source_scope=attempt_scope,
        replay_base=replay_base,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        checked_commencement,
    )

    checked_base_commencement = (
        checked_commencement(checked_origin)
        if checked_origin is not None
        else None
    )
    planned_genesis_origin: "PlannedGenesisOrigin | None" = None
    genesis_base_seed_crosswalk: "GenesisBaseSeedLocusCrosswalk | None" = None
    genesis_initial_history: "GenesisInitialHistory | None" = None
    if checked_origin is not None and genesis_branch_id is not None:
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
            build_finland_genesis_base_seed_crosswalk,
            make_finland_genesis_initial_history,
            plan_finland_genesis_origin,
        )

        if composition.fpcp is None:
            raise RuntimeError(
                "checked original has no FCPS account for the planned genesis origin"
            )
        planned_genesis_origin = plan_finland_genesis_origin(
            checked_origin,
            fpcp_account=composition.fpcp.account,
            branch_id=genesis_branch_id,
        )
        if (
            replay_base is None
            or attempt_request is None
            or attempt_scope is None
        ):
            raise RuntimeError(
                "planned genesis origin has no base-seed crosswalk operands"
            )
        genesis_base_seed_crosswalk = build_finland_genesis_base_seed_crosswalk(
            planned_genesis_origin,
            checked_origin,
            composition.fpcp.account,
            base=replay_base,
            source_scope_request=attempt_request,
            composition=composition,
            source_scope=attempt_scope,
        )
        genesis_initial_history = make_finland_genesis_initial_history(
            planned_genesis_origin,
            checked_origin,
            composition.fpcp.account,
            genesis_base_seed_crosswalk,
            base=replay_base,
            source_scope_request=attempt_request,
            composition=composition,
            source_scope=attempt_scope,
        )
    missing = _family_cut_premises(
        work_id=work_id,
        base=checked_base_premise,
    )
    selected_legal_state_present = not missing
    admission = TransparentFamilyAdmissionDisposition.WITHHELD
    admission_reason = (
        "selected_legal_state_cut_unavailable:" + ",".join(str(item) for item in missing)
        if missing
        else "selected_legal_state_present;fold_free_assembly_not_wired"
    )

    if (
        cut2_outcome is not FragmentElaborationOutcome.PRODUCED
        and admission is TransparentFamilyAdmissionDisposition.WITHHELD
    ):
        # Keep WITHHELD: loss of cut-2 proof stays in-route; do not reclassify.
        admission_reason = (
            f"{admission_reason};cut2={cut2_outcome.value};route_preserved"
        )

    if outside_fragment_residuals and route is TransparentFamilyRouteMembership.IN_FAMILY:
        # Outside-fragment obligations remain visible on the refusal account;
        # documentary rows are outside the value, the rest stay unresolved.
        unresolved = len(outside_fragment_residuals) - len(documentary_residuals)
        admission_reason = (
            f"{admission_reason};outside_fragment_residuals="
            f"{len(outside_fragment_residuals)}:documentary="
            f"{len(documentary_residuals)},unresolved={unresolved}"
        )
    if (
        route is TransparentFamilyRouteMembership.IN_FAMILY
        and type(checked_base_premise) is CheckedBaseLegalState
        and not checked_base_commencement
    ):
        admission_reason = f"{admission_reason};checked_commencement=unavailable"

    from lawvm.finland.fixed_term_expiry import (
        checked_original_fixed_term_expiry_from_fpcp,
    )

    checked_original_expiry = (
        checked_original_fixed_term_expiry_from_fpcp(
            statute_id=work_id,
            request=genesis_request,
            fpcp=composition.fpcp,
            source_owned_closure=composition.source_owned_closure,
            checked_origin=checked_origin,
            planned_origin=planned_genesis_origin,
            crosswalk=genesis_base_seed_crosswalk,
        )
        if composition.fpcp is not None
        else None
    )

    return TransparentFamilyAssemblyEvaluation(
        binding=binding,
        route=route,
        admission=admission,
        cut2_outcome=cut2_outcome,
        composition_outcome=composition_outcome,
        selected_legal_state_present=selected_legal_state_present,
        positive_carrier_count=positive_carrier_count,
        outside_fragment_residual_count=len(outside_fragment_residuals),
        outside_fragment_residuals=outside_fragment_residuals,
        documentary_outside_value_residuals=documentary_residuals,
        outside_family_residual_ids=outside_family_ids,
        topology_check_violations=(),
        scoped_source_legal_topology_outcome=scoped_outcome,
        scoped_source_legal_topology_profile_id=scoped_profile_id,
        scoped_source_legal_topology_check_violations=tuple(scoped_violations),
        scoped_source_legal_topology_check_root=scoped_check_root,
        scoped_source_legal_topology_residual_codes=tuple(scoped_residuals),
        genesis_check_violations=(),
        composition_check_violations=(),
        reason_code=admission_reason,
        detail=(
            f"cut2={None if cut2_outcome is None else cut2_outcome.value};"
            f"composition="
            f"{None if composition_outcome is None else composition_outcome.value};"
            f"scoped_topology={scoped_outcome.value}"
        ),
        checked_base_premise=checked_base_premise,
        checked_commencement=checked_base_commencement,
        checked_origin=checked_origin,
        planned_genesis_origin=planned_genesis_origin,
        genesis_base_seed_crosswalk=genesis_base_seed_crosswalk,
        genesis_initial_history=genesis_initial_history,
        original_source_absence=captured_absence,
        checked_original_fixed_term_expiry=checked_original_expiry,
        _replay_source=replay_source,
    )


def _with_selected_state(
    evaluation: TransparentFamilyAssemblyEvaluation,
    *,
    selected_legal_state_present: bool,
    request: SelectedLegalStateRequest,
    outcome: "SelectedLegalStateOutcome | AddressOccupancyMaterializationCompleted | None",
    reason_code: str,
    check_violations: tuple[str, ...] = (),
    occupancy_outcome: "AddressOccupancyMaterializationOutcome | None" = None,
    occupancy_check_violations: tuple[str, ...] = (),
    dated_custody: _CheckedDatedCutCustody | None = None,
) -> TransparentFamilyAssemblyEvaluation:
    prior_suffix = evaluation.reason_code.partition(";")[2]
    if prior_suffix:
        reason_code = f"{reason_code};{prior_suffix}"
    return replace(
        evaluation,
        selected_legal_state_present=selected_legal_state_present,
        selected_legal_state_request=request,
        selected_legal_state_outcome=outcome,
        _checked_dated_cut_custody=dated_custody,
        selected_legal_state_check_violations=check_violations,
        selected_legal_state_occupancy_outcome=occupancy_outcome,
        selected_legal_state_occupancy_check_violations=(
            occupancy_check_violations
        ),
        reason_code=reason_code,
    )


def protected_family_may_compile_private_history(
    evaluation: TransparentFamilyAssemblyEvaluation,
) -> bool:
    """Whether the protected route can privately build history for the cut."""
    if type(evaluation) is not TransparentFamilyAssemblyEvaluation:
        raise TypeError("private-history admission requires its typed evaluation")
    return (
        evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY
        and evaluation.admission is TransparentFamilyAdmissionDisposition.WITHHELD
        and type(evaluation.checked_base_premise) is CheckedBaseLegalState
        # A private history may not be built while any outside-fragment row is
        # unresolved. Documentary rows are outside the value; every other row
        # remains an unaccounted obligation that a served FULL_WORK value would
        # silently discard.
        and len(evaluation.outside_fragment_residuals)
        == len(evaluation.documentary_outside_value_residuals)
        # The private history compile seeds the whole checked base at one
        # source-owned instant.  Without that single checked commencement the
        # plan would fall back to an unrelated base date, so no private
        # history may be built from this evaluation.
        and bool(evaluation.checked_commencement)
    )


def evaluate_transparent_family_selected_state(
    evaluation: TransparentFamilyAssemblyEvaluation,
    *,
    history: VerifiedTimelineCompilation,
    instant: str,
    receiving_input: TimelineParentCompositionReceivingInput | None = None,
    receiving_base: IRStatute | None = None,
    label_norm: Callable[[str], str] | None = None,
) -> TransparentFamilyAssemblyEvaluation:
    """Keep the public family entry non-authorizing for parent receiving.

    A public caller can supply the raw receiving operands but cannot supply
    the complete FI checked-base owner population.  Parent serving therefore
    stays withheld here.  The production assembly calls the private helper
    below only after the FI owner and the one timeline owner have produced
    their exact results in the same computation.
    """
    if type(evaluation) is not TransparentFamilyAssemblyEvaluation:
        raise TypeError(
            "selected-state evaluation requires its typed assembly evaluation"
        )
    if type(history) is not VerifiedTimelineCompilation:
        raise TypeError(
            "selected-state evaluation requires verified timeline compilation"
        )
    if not protected_family_may_compile_private_history(evaluation):
        return evaluation
    if (
        evaluation.composition_check_violations
        or evaluation.cut2_outcome is not FragmentElaborationOutcome.PRODUCED
        or type(evaluation.checked_base_premise) is not CheckedBaseLegalState
        or not evaluation.checked_commencement
    ):
        return evaluation
    if history.parent_output_binding is not None:
        return evaluation
    return _evaluate_transparent_family_selected_state_admitted(
        evaluation,
        history=history,
        instant=instant,
        receiving_input=receiving_input,
        receiving_base=receiving_base,
        receiving_subject=None,
        label_norm=label_norm,
    )


def _evaluate_transparent_family_selected_state_admitted(
    evaluation: TransparentFamilyAssemblyEvaluation,
    *,
    history: VerifiedTimelineCompilation,
    instant: str,
    receiving_input: TimelineParentCompositionReceivingInput | None = None,
    receiving_base: IRStatute | None = None,
    receiving_subject: VerifiedParentReceivingSubject | None,
    label_norm: Callable[[str], str] | None = None,
    dated_context: "StatuteContext | None" = None,
) -> TransparentFamilyAssemblyEvaluation:
    """Run selected/occupancy from one locally owner-produced parent subject.

    This is an internal same-attempt computation.  It does not change
    assembly admission and does not authorize publication, serving or
    predecessor deletion.  Parent consumers must receive the exact subject
    created by the reduced product build; no public caller-held subject is
    accepted here.
    """
    if type(evaluation) is not TransparentFamilyAssemblyEvaluation:
        raise TypeError(
            "selected-state evaluation requires its typed assembly evaluation"
        )
    if type(history) is not VerifiedTimelineCompilation:
        raise TypeError(
            "selected-state evaluation requires verified timeline compilation"
        )
    if receiving_input is not None and type(receiving_input) is not TimelineParentCompositionReceivingInput:
        raise TypeError(
            "selected-state evaluation requires exact parent receiving input"
        )
    if receiving_base is not None and type(receiving_base) is not IRStatute:
        raise TypeError(
            "selected-state evaluation requires the exact full parent base"
        )
    if receiving_subject is not None and type(receiving_subject) is not VerifiedParentReceivingSubject:
        raise TypeError(
            "selected-state evaluation requires the exact verified parent subject"
        )
    if (receiving_input is None) != (receiving_base is None):
        raise ValueError(
            "selected-state evaluation requires the receiving input and full base together"
        )
    if not protected_family_may_compile_private_history(evaluation):
        return evaluation
    base = evaluation.checked_base_premise
    if (
        type(base) is not CheckedBaseLegalState
        or evaluation.composition_check_violations
        or evaluation.cut2_outcome is not FragmentElaborationOutcome.PRODUCED
    ):
        return evaluation
    parent_receiving = history.parent_output_binding is not None
    if parent_receiving:
        if receiving_input is None or receiving_base is None or receiving_subject is None:
            return evaluation
        if (
            receiving_subject.compiled is not history
            or receiving_subject.original is not receiving_input
            or receiving_subject.base is not receiving_base
        ):
            return evaluation
        from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
            CheckedFinlandBaseOrigin,
        )

        if (
            type(evaluation.checked_origin) is not CheckedFinlandBaseOrigin
            or base.origin_root != evaluation.checked_origin.origin_root
            or base is not evaluation.checked_base_premise
        ):
            return evaluation
    request = SelectedLegalStateRequest(
        work_id=evaluation.binding.work_id,
        instant=instant,
        scope=LegalStateScope.FULL_WORK,
        base=base,
        history=history,
        receiving_subject=receiving_subject if parent_receiving else None,
    )
    if label_norm is None:
        from lawvm.finland.helpers import fi_label_norm

        label_norm = fi_label_norm
    from lawvm.core.address_occupancy_materialization import (
        AddressOccupancyMaterializationCompleted,
        AddressOccupancyMaterializationUnavailable,
        _check_address_occupancy_legal_state_admitted,
        _compute_address_occupancy_legal_state_admitted,
        check_address_occupancy_legal_state,
        compute_address_occupancy_legal_state,
    )

    if not parent_receiving:
        occupancy_outcome = compute_address_occupancy_legal_state(request)
    else:
        occupancy_outcome = _compute_address_occupancy_legal_state_admitted(request)
    if type(occupancy_outcome) is AddressOccupancyMaterializationCompleted:
        if parent_receiving and (receiving_input is None or receiving_base is None):
            raise RuntimeError(
                "selected-state evaluation lost the parent receiving boundary"
            )
        if parent_receiving:
            occupancy_violations = _check_address_occupancy_legal_state_admitted(
                request, occupancy_outcome
            )
        else:
            occupancy_violations = check_address_occupancy_legal_state(
                request, occupancy_outcome,
            )
        # V1 remains the explicit positive-only projection. Selection and
        # assembly are owned by the occupancy computation even on this arm.
        outcome = (
            occupancy_outcome
            if occupancy_outcome.value.vacant
            else MaterializationCompleted(
                cut=occupancy_outcome.cut,
                relations=occupancy_outcome.relations,
                value=occupancy_outcome.value.positive,
            )
        )
        if type(outcome) is MaterializationCompleted:
            if parent_receiving:
                violations = _check_selected_legal_state_admitted(request, outcome)
            else:
                violations = check_selected_legal_state(request, outcome)
        else:
            violations = ()
        if occupancy_violations:
            return _with_selected_state(
                evaluation,
                selected_legal_state_present=False,
                request=request,
                outcome=outcome,
                reason_code=(
                    "occupancy_check_failed:"
                    + ",".join(occupancy_violations)
                ),
                check_violations=violations,
                occupancy_outcome=occupancy_outcome,
                occupancy_check_violations=occupancy_violations,
            )
        if violations:
            return _with_selected_state(
                evaluation,
                selected_legal_state_present=False,
                request=request,
                outcome=outcome,
                reason_code=(
                    "selected_legal_state_check_failed:"
                    + ",".join(violations)
                ),
                check_violations=violations,
                occupancy_outcome=occupancy_outcome,
            )
        reason_code = (
            "selected_legal_state_present;checked_occupancy_v1;"
            f"occupancy_present;vacancies={len(occupancy_outcome.value.vacant)}"
        )
        original = evaluation.original_source_absence
        dated_custody = (
            _CheckedDatedCutCustody(
                request=request, outcome=outcome, context=dated_context, original=original,
                original_origin=evaluation.checked_origin,
                original_condition_receipt=evaluation.genesis_base_seed_projection_receipt,
            )
            if parent_receiving and type(outcome) is MaterializationCompleted
            and dated_context is not None and original is not None
            else None
        )
        return _with_selected_state(
            evaluation,
            selected_legal_state_present=True,
            request=request,
            outcome=outcome,
            reason_code=reason_code,
            occupancy_outcome=occupancy_outcome,
            occupancy_check_violations=occupancy_violations,
            dated_custody=dated_custody,
        )
    if type(occupancy_outcome) is AddressOccupancyMaterializationUnavailable:
        outcome = MaterializationUnavailable(
            prerequisites=occupancy_outcome.prerequisites,
            cut=occupancy_outcome.cut,
        )
        reason_code = (
            "selected_legal_state_cut_unavailable:"
            + ",".join(str(item) for item in outcome.prerequisites)
        )
    else:
        from lawvm.core.selected_legal_state_cut import MaterializationWithheld

        outcome = MaterializationWithheld(cut=occupancy_outcome.cut, relations=None)
        reason_code = "selected_legal_state_cut_withheld"
    return _with_selected_state(
        evaluation,
        selected_legal_state_present=False,
        request=request,
        outcome=outcome,
        reason_code=reason_code,
        occupancy_outcome=occupancy_outcome,
    )


def _classify_documentary_residuals(
    *,
    rows: tuple[InterpretationResidualWitnessRow, ...],
    topology: FinlandExactSourceTopologyComputation,
    scoped_topology: FinlandScopedSourceToLegalTopologyComputation,
    owned_bytes: bytes,
    parser_freeze_policy_id: str,
) -> tuple[DocumentaryOutsideValueResidual, ...]:
    """Classify the outside-fragment rows that sit in a documentary compartment.

    A row qualifies only when its region root and its own occurrence are
    publication-only under the scoped topology owner, the occurrence descends
    from that root in the exact source topology, and the root's frozen syntax
    names a documentary compartment. Every other row stays unresolved.
    """
    if not rows:
        return ()
    syntax = admit_finland_frozen_source_syntax(
        owned_bytes, parser_freeze_policy_id=parser_freeze_policy_id
    ).syntax
    if syntax is None:
        return ()
    units: dict[str, FinlandFrozenSyntaxUnit] = {}
    stack = [
        *((syntax.document_element,) if syntax.document_element is not None else ()),
        *syntax.leading_units,
        *syntax.trailing_units,
    ]
    while stack:
        unit = stack.pop()
        units[unit.unit_id] = unit
        stack.extend(unit.children)
    occurrences = {
        (occurrence.revision_id, occurrence.occurrence_id): occurrence
        for attempt in topology.account.attempts
        for occurrence in attempt.occurrences
    }
    publication_only = {
        (row.revision_id, row.source_occurrence_id): row
        for row in scoped_topology.account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
    }
    classified: list[DocumentaryOutsideValueResidual] = []
    for row in rows:
        root_id = row.source_region_root_occurrence_id
        if root_id is None:
            continue
        root = occurrences.get((row.revision_id, root_id))
        root_disposition = publication_only.get((row.revision_id, root_id))
        if (
            root is None
            or root_disposition is None
            or (row.revision_id, row.occurrence_id) not in publication_only
        ):
            continue
        cursor = occurrences.get((row.revision_id, row.occurrence_id))
        while cursor is not None and cursor.occurrence_id != root_id:
            parent = cursor.parent_occurrence_id
            cursor = None if parent is None else occurrences.get((row.revision_id, parent))
        if cursor is None:
            continue
        kind = _documentary_compartment(units.get(root.syntax_unit_id))
        if kind is None:
            continue
        classified.append(
            DocumentaryOutsideValueResidual(
                rule_id=FI_DOCUMENTARY_COMPARTMENT_RESIDUAL_V1,
                residual_root=row.residual_root,
                compartment_root_occurrence_id=root_id,
                compartment=DocumentaryCompartmentEvidence(
                    kind=kind, source_root=root_disposition.disposition_root
                ),
            )
        )
    return tuple(classified)


def _documentary_compartment(
    unit: FinlandFrozenSyntaxUnit | None,
) -> DocumentaryCompartmentKind | None:
    if unit is None or unit.namespace_uri != AKN_NS:
        return None
    if unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME:
        names = [value for key, value in unit.attributes if key == WRAPPER_NAME_ATTR_EXPANDED]
        return _DOCUMENTARY_COMPARTMENTS.get(names[0]) if len(names) == 1 else None
    return _DOCUMENTARY_COMPARTMENTS.get(unit.local_name)


def _family_cut_premises(
    *,
    work_id: str,
    base: CheckedBaseLegalState | BaseOriginUnavailable,
) -> tuple[SelectedLegalStatePrerequisite, ...]:
    """Pre-build cut premises. History is compiled privately later."""
    return selected_legal_state_premise_prerequisites(
        work_id=work_id,
        scope=LegalStateScope.FULL_WORK,
        base=base,
        history=HistoryNotCompiled(),
    )


def _composition_for_base_reception(
    composition: FinlandBaseBodyFragmentComputation,
) -> FinlandBaseBodyFragmentComputation:
    """Account the composition checker can recompute, without the origin candidate."""
    account = composition.account
    return replace(composition, account=replace(account, checked_finland_base_origin=None))


def _checked_base_premise(
    composition: FinlandBaseBodyFragmentComputation,
    *,
    scope_request: OriginalSourceScopeRequest | None = None,
    source_scope: OriginalSourceScopeComputation | None = None,
    replay_base: IRStatute | None = None,
) -> tuple[
    CheckedBaseLegalState | BaseOriginUnavailable,
    "CheckedFinlandBaseOrigin | None",
]:
    """Read the checked-origin slot the composition account owns.

    An empty slot with scope operands is recomputed by
    ``checked_base_legal_state`` and still requires ``replay_base``. An empty
    slot without those operands is ``BaseOriginUnavailable`` bound to the
    account root. A filled slot is received only by
    ``receive_checked_base_legal_state``. This function does not store a base
    on the account.
    """
    from lawvm.finland.enactment_genesis.original_source_scope import (
        OriginalSourceScopeComputation,
        OriginalSourceScopeRequest,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        CheckedFinlandBaseOrigin,
        _missing_replay_base_operand,
        checked_base_legal_state_and_origin,
        receive_checked_base_legal_state,
    )

    account = composition.account
    filled: object = account.checked_finland_base_origin
    if filled is None:
        if (
            type(scope_request) is OriginalSourceScopeRequest
            and type(source_scope) is OriginalSourceScopeComputation
        ):
            held, origin = checked_base_legal_state_and_origin(
                scope_request, composition, source_scope, replay_base=replay_base,
            )
            if replay_base is None and type(held) is CheckedBaseLegalState:
                return _missing_replay_base_operand(held.origin_root), origin
            return held, origin
        return BaseOriginUnavailable(evidence_root=account.account_root), None
    held = receive_checked_base_legal_state(
        scope_request,
        _composition_for_base_reception(composition),
        source_scope,
        filled,
        replay_base=replay_base,
    )
    return (
        held,
        filled
        if type(held) is CheckedBaseLegalState
        and type(filled) is CheckedFinlandBaseOrigin
        else None,
    )


def refuse_protected_transparent_family_assembly(
    evaluation: TransparentFamilyAssemblyEvaluation,
) -> None:
    """Raise typed refusal for protected non-positive routes; else return."""
    if evaluation.route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY:
        return
    if evaluation.route is TransparentFamilyRouteMembership.NOT_APPLICABLE:
        # Surface absence must not authorize continuation; treat as protective.
        raise TransparentDirectSectionFamilyAssemblyRefusal(
            evaluation=_protective_unavailable(
                binding=evaluation.binding,
                reason_code="not_applicable_continuation_forbidden",
                detail=(
                    "NOT_APPLICABLE cannot authorize predecessor continuation; "
                    f"prior={evaluation.reason_code}"
                ),
                positive_carrier_count=evaluation.positive_carrier_count,
                outside_fragment_residuals=evaluation.outside_fragment_residuals,
                documentary_outside_value_residuals=(
                    evaluation.documentary_outside_value_residuals
                ),
                outside_family_residual_ids=evaluation.outside_family_residual_ids,
                topology_check_violations=evaluation.topology_check_violations,
                scoped_source_legal_topology_outcome=(
                    evaluation.scoped_source_legal_topology_outcome
                ),
                scoped_source_legal_topology_profile_id=(
                    evaluation.scoped_source_legal_topology_profile_id
                ),
                scoped_source_legal_topology_check_violations=(
                    evaluation.scoped_source_legal_topology_check_violations
                ),
                scoped_source_legal_topology_check_root=(
                    evaluation.scoped_source_legal_topology_check_root
                ),
                scoped_source_legal_topology_residual_codes=(
                    evaluation.scoped_source_legal_topology_residual_codes
                ),
                genesis_check_violations=evaluation.genesis_check_violations,
                composition_check_violations=evaluation.composition_check_violations,
                cut2_outcome=evaluation.cut2_outcome,
                composition_outcome=evaluation.composition_outcome,
            )
        )
    if evaluation.route in (
        TransparentFamilyRouteMembership.IN_FAMILY,
        TransparentFamilyRouteMembership.UNKNOWN,
    ):
        raise TransparentDirectSectionFamilyAssemblyRefusal(evaluation=evaluation)
    raise TypeError(f"unknown transparent-family route {evaluation.route!r}")
