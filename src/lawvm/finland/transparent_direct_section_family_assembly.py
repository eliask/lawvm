"""Transparent direct-section family assembly route + non-positive refusal.

Family-scoped receiving gate for the first transparent
``statuteProvisionsWrapper`` migration subject. Route membership is decided
independently of admission success. Missing selected-state / temporal /
topology / fragment premises yield typed non-positive terminals on the family
route and must not restore fold-based placement.

Positive fold-free assembly, checked-origin mint, serving activation, and
predecessor deletion are **not** authorized here. Work identifiers are
witnesses only.
"""

import hashlib
from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    FinlandBaseSourceReadBinding,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
from lawvm.finland.enactment_genesis import (
    FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1,
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0,
    FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
    FI_PLAIN_SECTION_BODY_FRAGMENT_ELABORATION_V1,
    FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
    FI_FRAGMENT_COMPOSITION_PROFILE_PAIRING_V1,
    FragmentCompositionOutcome,
    FragmentElaborationOutcome,
    InterpretationResidualRuleId,
    InterpretationResidualScopeKind,
    check_finland_body_fragment_composition,
    check_finland_enactment_genesis,
    compute_finland_body_fragment_composition,
    compute_finland_enactment_genesis,
    make_enactment_genesis_request,
)
from lawvm.finland.exact_source_topology import (
    FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
    SourceTopologyOutcome,
    check_finland_exact_source_topology,
    compute_finland_exact_source_topology,
    make_exact_source_topology_request,
)
from lawvm.finland.exact_source_topology.syntax import (
    FI_EXACT_SOURCE_SYNTAX_FREEZE_ORIGINAL_ENACTMENT_V0,
)

# Declared consumer binding tip / assembly profile (refusal owner; not a mint).
FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_ADMISSION_V0 = (
    "fi_transparent_direct_section_family_assembly_admission_v0"
)
_TIP_PIN = FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_ADMISSION_V0
_ABRIDGED_GAP_MARKER = b"Puuttuu luvut"
_WRAPPER_LITERAL = b"statuteProvisionsWrapper"

# Independently established outside-family residual reasons for this strangler.
_OUTSIDE_FAMILY_RESIDUALS = frozenset(
    {
        InterpretationResidualRuleId.MIXED_OR_NONSECTION_WRAPPER_CHILDREN,
        InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY,
        InterpretationResidualRuleId.NESTED_OR_FOREIGN_WRAPPER,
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
class TransparentFamilyAssemblyEvaluation:
    """Route + non-positive admission account for one exact binding."""

    binding: TransparentFamilyAssemblyBinding
    route: TransparentFamilyRouteMembership
    admission: TransparentFamilyAdmissionDisposition | None
    cut2_outcome: FragmentElaborationOutcome | None
    composition_outcome: FragmentCompositionOutcome | None
    selected_legal_state_present: bool
    positive_carrier_count: int
    outside_fragment_residual_count: int
    outside_family_residual_ids: tuple[str, ...]
    reason_code: str
    detail: str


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


def _not_applicable(
    *,
    work_id: str,
    payload: bytes,
    reason_code: str,
    detail: str,
) -> TransparentFamilyAssemblyEvaluation:
    binding = _declared_binding(work_id=work_id, payload=payload)
    return TransparentFamilyAssemblyEvaluation(
        binding=binding,
        route=TransparentFamilyRouteMembership.NOT_APPLICABLE,
        admission=None,
        cut2_outcome=None,
        composition_outcome=None,
        selected_legal_state_present=False,
        positive_carrier_count=0,
        outside_fragment_residual_count=0,
        outside_family_residual_ids=(),
        reason_code=reason_code,
        detail=detail,
    )


def evaluate_transparent_direct_section_family_assembly(
    *,
    work_id: str,
    owned_bytes: bytes,
    require_profiles: TransparentFamilyAssemblyBinding | None = None,
    force_cut2_outcome: FragmentElaborationOutcome | None = None,
) -> TransparentFamilyAssemblyEvaluation:
    """Bind revision/profiles and decide route + non-positive admission.

    ``work_id`` is a witness only. Route membership does not require cut-2
    PRODUCED, selected state, or composition success. Positive assembly is not
    implemented: in-family and route-unknown subjects receive non-positive
    admission terminals (selected legal state is never supplied here).
    """
    if type(work_id) is not str or not work_id:
        raise TypeError("transparent-family assembly requires a work_id witness string")
    if type(owned_bytes) is not bytes:
        raise TypeError("transparent-family assembly requires owned source bytes")

    # Surface prefilter only: absence of the family carrier literal cannot be
    # this strangler's subject. Presence still requires typed producers.
    if _WRAPPER_LITERAL not in owned_bytes:
        return _not_applicable(
            work_id=work_id,
            payload=owned_bytes,
            reason_code="no_provisions_wrapper_literal",
            detail="owned bytes lack statuteProvisionsWrapper; strangler not applicable",
        )

    binding = _declared_binding(work_id=work_id, payload=owned_bytes)
    if require_profiles is not None:
        if type(require_profiles) is not TransparentFamilyAssemblyBinding:
            raise TypeError("require_profiles must be TransparentFamilyAssemblyBinding")
        mismatch_fields: list[str] = []
        for field_name in (
            "topology_profile_id",
            "parser_freeze_policy_id",
            "genesis_profile_id",
            "interpretation_policy_id",
            "plain_content_profile_id",
            "fragment_elaboration_profile_id",
            "composition_profile_id",
            "assembly_profile_id",
            "fragment_profile_pairing_id",
            "revision_id",
            "content_digest",
        ):
            if getattr(require_profiles, field_name) != getattr(binding, field_name):
                mismatch_fields.append(field_name)
        if mismatch_fields:
            return TransparentFamilyAssemblyEvaluation(
                binding=binding,
                route=TransparentFamilyRouteMembership.UNKNOWN,
                admission=TransparentFamilyAdmissionDisposition.UNAVAILABLE,
                cut2_outcome=None,
                composition_outcome=None,
                selected_legal_state_present=False,
                positive_carrier_count=0,
                outside_fragment_residual_count=0,
                outside_family_residual_ids=(),
                reason_code="binding_profile_or_revision_mismatch",
                detail="supplied binding does not match declared family profiles: "
                + ",".join(mismatch_fields),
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
        )
    )
    if bss.outcome is not BaseSourceSetOutcome.PRODUCED:
        return TransparentFamilyAssemblyEvaluation(
            binding=binding,
            route=TransparentFamilyRouteMembership.UNKNOWN,
            admission=TransparentFamilyAdmissionDisposition.UNAVAILABLE,
            cut2_outcome=None,
            composition_outcome=None,
            selected_legal_state_present=False,
            positive_carrier_count=0,
            outside_fragment_residual_count=0,
            outside_family_residual_ids=(),
            reason_code="base_source_set_not_produced",
            detail=f"BSS outcome={bss.outcome.value}",
        )

    topology = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP_PIN,
            bss_computation=bss,
            owned_bytes_by_revision={binding.revision_id: owned_bytes},
        )
    )
    topology_violations = check_finland_exact_source_topology(
        topology.request, topology
    )
    if topology.outcome is not SourceTopologyOutcome.PRODUCED or topology_violations:
        return TransparentFamilyAssemblyEvaluation(
            binding=binding,
            route=TransparentFamilyRouteMembership.UNKNOWN,
            admission=TransparentFamilyAdmissionDisposition.UNAVAILABLE,
            cut2_outcome=None,
            composition_outcome=None,
            selected_legal_state_present=False,
            positive_carrier_count=0,
            outside_fragment_residual_count=0,
            outside_family_residual_ids=(),
            reason_code="source_topology_not_produced",
            detail=(
                f"topology outcome={topology.outcome.value}; "
                f"violations={len(topology_violations)}"
            ),
        )

    genesis_request = make_enactment_genesis_request(
        tip_pin=_TIP_PIN,
        base_source_set=bss,
        exact_source_topology=topology,
    )
    genesis = compute_finland_enactment_genesis(genesis_request)
    genesis_violations = check_finland_enactment_genesis(genesis_request, genesis)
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
    outside_fragment_count = sum(
        1
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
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
            outside_fragment_residual_count=outside_fragment_count,
            outside_family_residual_ids=outside_family_ids,
            reason_code="enactment_genesis_check_failed",
            detail=f"genesis check violations={len(genesis_violations)}",
        )

    # Layer A — route from structural family claim / independent non-membership.
    # Do not treat cut-2 PRODUCED (or its absence) as membership.
    if positive_carrier_count >= 1 and first_family_carriers:
        route = TransparentFamilyRouteMembership.IN_FAMILY
        route_reason = "first_family_transparent_carrier_present"
    elif outside_family_ids:
        route = TransparentFamilyRouteMembership.OUTSIDE_FAMILY
        route_reason = "independent_outside_family_residual"
    elif positive_carrier_count == 0 and not first_family_carriers:
        # Typed interpretation under declared profiles found no transparent
        # first-family carrier; independent non-membership of this strangler.
        route = TransparentFamilyRouteMembership.OUTSIDE_FAMILY
        route_reason = "no_first_family_transparent_carrier"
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
            outside_fragment_residual_count=outside_fragment_count,
            outside_family_residual_ids=outside_family_ids,
            reason_code=route_reason,
            detail=";".join(residual_ids[:12]),
        )

    # Layer B — admission premises (always non-positive in this packet).
    cut2_outcome: FragmentElaborationOutcome | None = None
    composition_outcome: FragmentCompositionOutcome | None = None
    if force_cut2_outcome is not None:
        cut2_outcome = force_cut2_outcome
    else:
        composition = compute_finland_body_fragment_composition(
            genesis_request, observation_genesis=genesis
        )
        composition_check = check_finland_body_fragment_composition(
            genesis_request, composition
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
                outside_fragment_residual_count=outside_fragment_count,
                outside_family_residual_ids=outside_family_ids,
                reason_code="fragment_composition_check_failed",
                detail=f"composition check violations={len(composition_check)}",
            )

    # SelectedLegalStateCut is not supplied on this production path today.
    selected_legal_state_present = False
    if not selected_legal_state_present:
        admission = TransparentFamilyAdmissionDisposition.WITHHELD
        admission_reason = "selected_legal_state_cut_unavailable"
    else:  # pragma: no cover — positive path not authorized
        admission = TransparentFamilyAdmissionDisposition.WITHHELD
        admission_reason = "positive_assembly_not_authorized"

    if (
        cut2_outcome is not None
        and cut2_outcome is not FragmentElaborationOutcome.PRODUCED
        and admission is TransparentFamilyAdmissionDisposition.WITHHELD
    ):
        # Keep WITHHELD: loss of cut-2 proof stays in-route; do not reclassify.
        admission_reason = (
            f"{admission_reason};cut2={cut2_outcome.value};route_preserved"
        )

    if outside_fragment_count > 0 and route is TransparentFamilyRouteMembership.IN_FAMILY:
        # Outside-fragment obligations remain visible on the refusal account.
        admission_reason = (
            f"{admission_reason};outside_fragment_residuals={outside_fragment_count}"
        )

    return TransparentFamilyAssemblyEvaluation(
        binding=binding,
        route=route,
        admission=admission,
        cut2_outcome=cut2_outcome,
        composition_outcome=composition_outcome,
        selected_legal_state_present=selected_legal_state_present,
        positive_carrier_count=positive_carrier_count,
        outside_fragment_residual_count=outside_fragment_count,
        outside_family_residual_ids=outside_family_ids,
        reason_code=admission_reason
        if route is not TransparentFamilyRouteMembership.UNKNOWN
        else route_reason,
        detail=(
            f"cut2={None if cut2_outcome is None else cut2_outcome.value};"
            f"composition="
            f"{None if composition_outcome is None else composition_outcome.value}"
        ),
    )


def refuse_protected_transparent_family_assembly(
    evaluation: TransparentFamilyAssemblyEvaluation,
) -> None:
    """Raise typed refusal for protected non-positive routes; else return."""
    if evaluation.route in (
        TransparentFamilyRouteMembership.OUTSIDE_FAMILY,
        TransparentFamilyRouteMembership.NOT_APPLICABLE,
    ):
        return
    if evaluation.route in (
        TransparentFamilyRouteMembership.IN_FAMILY,
        TransparentFamilyRouteMembership.UNKNOWN,
    ):
        raise TransparentDirectSectionFamilyAssemblyRefusal(evaluation=evaluation)
    raise TypeError(f"unknown transparent-family route {evaluation.route!r}")
