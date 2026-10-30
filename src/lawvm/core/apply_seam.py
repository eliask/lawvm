"""Unified core apply seam (apply-seam calculus of the pipeline-unification plan).

Design reference: ``notes/CORE_PIPELINE_UNIFICATION_DESIGN.md`` §3.1 (the
``apply_op`` seam signature), §3.4 (metric-agnostic boundary), §3.5 (core /
frontend seam), §4 apply-seam calculus + §4.1 (why NO first).

WHAT THIS IS. The single per-op apply kernel every tree frontend will eventually
route through. It generalizes FI's
``finland/apply_resolved_op.py::apply_resolved_op_with_audit`` — the de-facto
reference contract (per-op ``WriteReceipt``, LS-01 mutation-boundary gate, the
soft-fail recovery disposition) — into a jurisdiction-neutral kernel. **FI is
DELEGATED**: this module reads FI as the reference and does NOT import or modify
``finland/``. It reuses the SAME core mechanisms FI calls
(``core/mutation_boundary_proof.audit_op_mutation_boundary``,
``core/write_receipt.WriteReceipt``, ``core/tree_ops`` CoW,
``core/mutation_boundary.diff_ir_paths_identity_pruned``) so the kernel and FI's
apply lane cannot drift.

THE SHAPE. ``apply_op(base_state, typed_op, *, provenance, profile)`` runs the
universal per-op stages (design §3.1):

  1. resolve the op's **declared region** via ``profile.region_metric``;
  2. **mutate** via ``profile.materializer`` (tree CoW over ``core/tree_ops``);
  3. compute the **observed region** (identity-pruned IR-path diff) and
     synthesize the :class:`~lawvm.core.write_receipt.WriteReceipt`;
  4. run the per-op **gate battery** (mutation-boundary via
     ``audit_op_mutation_boundary`` with the profile's ``boundary_mode``
     disposition — the block that FI's ``_enforce_per_op_apply_authority`` runs);
  5. on a materializer-signalled failure, call ``profile.recover`` →
     skip / rewrite / raise.

GENERIC + PARAMETRIC. ``apply_op`` / :class:`AppliedOp` are generic over
``State`` (``IRStatute``/``IRNode`` for tree frontends; section text for a future
US char-span lane) and parametric over a :class:`RegionMetric` (§3.4), so US can
later plug a char-span metric with zero kernel changes. This module ships the
IR-path metric + tree-CoW materializer pair (the only one apply-seam calculus needs).

THE FRONTEND SEAM (§3.5). The materializer (the per-op tree dispatch + the
frontend's jurisdiction-specific recovery transforms) and the profile's recovery
**policy** stay in the frontend. The kernel owns the boundary audit, the receipt
synthesis, the coverage delta, and the recovery **mechanism**. NO's three strict
flags map onto :class:`ApplyProfile` dispositions (the design's "strictness =
profile policy").

PLANE & DISCIPLINE (AGENTS.md §0-§2). The kernel mutates legal state ONLY through
the supplied materializer (which itself goes through ``core/tree_ops`` CoW); it
never mutates a passed tree in place. Typed, frozen, deterministic; fail-loud on
shape-invalid input (§1.10). The receipt + coverage outputs are ADDITIVE evidence
— a frontend that had none before gains them without its pre-existing
materialized state or findings changing.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Generic, Literal, Protocol, TypeVar

from lawvm.core.char_span_metric import (
    CharSpanBoundaryVerdict,
    CharSpanRegionMetric,
    CharSpanState,
    char_span_boundary_holds,
)
from lawvm.core.coverage import CoverageClaim
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.semantic_types import legacy_text_action_value
from lawvm.core.state_head import StateHeadCache
from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    OccupancyAction,
    OccupancyClass,
    validate_transition,
)
from lawvm.core.phase_result import Finding
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    diff_ir_paths_identity_pruned,
)
from lawvm.core.mutation_boundary_proof import (
    PerOpMutationBoundaryAudit,
    audit_op_mutation_boundary,
)
from lawvm.core.mutation_events import (
    DeclaredMutationAllowance,
    validate_declared_mutation_allowance,
)
from lawvm.core.observed_write_audit import build_observed_write_audit
from lawvm.core.operation_account import (
    DeclaredFootprint,
    FootprintComparison,
    NeutralTransitionAccount,
    ObservedFootprint,
    ReceiptObservationRelation,
    build_neutral_transition_account,
    compare_footprints,
)
from lawvm.core.operation_calculus import (
    NoOpDeclaration,
    NoOpRecord,
    OperationIdentityProjection,
    OperationOutcome,
    OperationOutcomeResidual,
    OperationStateCarrier,
    StateHeadMemo,
    derive_operation_outcome,
)
from lawvm.core.operation_closure import (
    ClosureRequirements,
    OperationClosureResult,
    close_operation,
)
from lawvm.core.operation_observation import (
    OperationObservationCapture,
    capture_operation_observation,
)
from lawvm.core.receipt_totality import (
    RECEIPT_TOTALITY_OBSERVED_FINDING_CODE,
    RECEIPT_TOTALITY_REQUIRED_FINDING_CODE,
    ReceiptLedgerEntry,
    ReceiptTotalityReport,
    ReceiptTotalityMode,
    check_receipt_totality,
)
from lawvm.core.statute_tree_paths import (
    diff_ir_statute_paths_identity_pruned,
    resolve_ir_statute_tree_path,
    rooted_operation_for_statute_audit,
    rooted_tree_path_from_legal_address,
)
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.frozen_values import FrozenDict, freeze_mapping

__all__ = [
    "State",
    "RegionMetricInput",
    "Region",
    "RegionMetric",
    "IR_PATH_METRIC",
    "IR_STATUTE_PATH_METRIC",
    "MaterializeResult",
    "Materializer",
    "NoOpRecord",
    "ApplyOutcome",
    "BoundaryMode",
    "ApplyFailure",
    "RecoveryAction",
    "RecoveryDecision",
    "ApplySeamRecoveryRaised",
    "ApplySeamRecoveryContractViolation",
    "default_recover",
    "CoverageDelta",
    "AuthorizationResolver",
    "REPLAY_AUTHORIZATION_PROOF_OBSERVED_FINDING_CODE",
    "no_op_execution_authorization",
    "read_op_execution_authorization",
    "PhaseLocalAdmissionMode",
    "PhaseLocalAdmissionRequest",
    "PhaseLocalAdmissionDecision",
    "PhaseLocalAdmissionValidator",
    "no_phase_local_admission",
    "default_phase_local_admission",
    "DEFAULT_PHASE_LOCAL_ADMISSION_RULE_ID",
    "PHASE_LOCAL_ADMISSION_OBSERVED_FINDING_CODE",
    "PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE",
    "OccupancyResolver",
    "OccupancyMode",
    "OCCUPANCY_TRANSITION_OBSERVED_FINDING_CODE",
    "OCCUPANCY_TRANSITION_BLOCKED_FINDING_CODE",
    "no_op_occupancy",
    "STRUCTURAL_ACTION_TO_OCCUPANCY_ACTION",
    "OpAcceptance",
    "ProvenanceResolver",
    "RECOVERED_OP_OBSERVED_FINDING_CODE",
    "FAILED_OP_MUTATED_TREE_FINDING_CODE",
    "OPERATION_CLOSURE_OBSERVED_FINDING_CODE",
    "OPERATION_CLOSURE_REQUIRED_FINDING_CODE",
    "OPERATION_FOOTPRINT_OBSERVED_FINDING_CODE",
    "OPERATION_FOOTPRINT_REQUIRED_FINDING_CODE",
    "no_op_provenance",
    "RECEIPT_TOTALITY_OBSERVED_FINDING_CODE",
    "RECEIPT_TOTALITY_REQUIRED_FINDING_CODE",
    "ApplyProfile",
    "ClosureMode",
    "FootprintMode",
    "ApplyInvariantAccount",
    "AppliedOp",
    "NoOpDeclaration",
    "NoOpRecord",
    "OperationIdentityProjection",
    "OperationOutcome",
    "OperationClosureResult",
    "OperationObservationCapture",
    "NeutralTransitionAccount",
    "apply_op",
]

RECOVERY_ALLOWANCE_REJECTED_FINDING_CODE = (
    "APPLY.RECOVERY_ALLOWANCE_REJECTED"
)

# The materializer's ``applied`` bit is a legal-state outcome claim, not a
# hint the seam may ignore.  If the independent state metric observes a write
# while the materializer claims that the op was skipped, this is the shared
# replay invariant's failed-op-mutation case.  Keep the vocabulary aligned with
# the mutation-accounting/event surfaces so one witness remains recognizable
# across every replay projection.
FAILED_OP_MUTATED_TREE_FINDING_CODE = "REPLAY_FAILED_OP_MUTATED_TREE"

# Closure is a lowering/apply seam obligation, not a parser-side suggestion.
# Observe mode routes this finding to the additive observation lane; block mode
# routes it to production findings and returns the exact pre-op state.
OPERATION_CLOSURE_OBSERVED_FINDING_CODE = "APPLY.OPERATION_CLOSURE_OBSERVED"
OPERATION_CLOSURE_REQUIRED_FINDING_CODE = "APPLY.OPERATION_CLOSURE_REQUIRED"

# The neutral account's declared-vs-observed comparison is deliberately a
# separate gate from the existing mutation-boundary proof.  The latter proves
# storage containment; this one also checks expected operation paths and can
# remain an observe-only residual during migration.
OPERATION_FOOTPRINT_OBSERVED_FINDING_CODE = "APPLY.OPERATION_FOOTPRINT_OBSERVED"
OPERATION_FOOTPRINT_REQUIRED_FINDING_CODE = "APPLY.OPERATION_FOOTPRINT_REQUIRED"


# ── EV-05/FW-01/OV-01 universal ExecutionAuthorization OBSERVE gate ───────────
#
# The firewall TYPE (``core/execution_authorization.ExecutionAuthorization``)
# exists, but ``apply`` never checked it: the audit-registry's #2 highest-EV
# OPEN item names "apply_structure_ops/apply_runtime_support have ZERO references
# to ExecutionAuthorization" (EV-05 / FW-01 / OV-01). FI's
# ``finland/apply_resolved_op._gate_execution_authorization_at_op`` is the ONLY
# producer today and it fires per-frontend (FI only) + strict-only. This seam
# gate hoists the CHECK to the universal kernel and runs it for ALL 6 frontends,
# OBSERVE-first (design §5): a mutating op carrying no ``ExecutionAuthorization``
# proof emits a non-blocking ``EVID.REPLAY_AUTHORIZATION_PROOF_OBSERVED``
# observation to the SEPARATE :attr:`AppliedOp.observations` lane — never to
# :attr:`AppliedOp.findings` (which the byte-identity gates assert on). This
# respects EV-04 (observation is not authority) and keeps every gate green.

#: The non-blocking observation code the seam emits per mutating op lacking an
#: ExecutionAuthorization proof. Its strict-blocking twin (FI-only today) is
#: ``EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED``; promoting this observe gate to
#: promoting this observe gate to a blocking profile policy remains staged work.
REPLAY_AUTHORIZATION_PROOF_OBSERVED_FINDING_CODE = (
    "EVID.REPLAY_AUTHORIZATION_PROOF_OBSERVED"
)

# A resolver answers: does THIS op carry/resolve an ExecutionAuthorization proof?
# ``(op) -> ExecutionAuthorization | None``. ``None`` is the honest firewall-hole
# witness — no op carries a proof today (``core/ir.LegalOperation`` has no
# authorization field), so the kernel-default resolver returns ``None`` for every
# op and the gap is ~100% by construction. A frontend that begins minting proofs
# supplies a resolver that returns the op's ExecutionAuthorization.
AuthorizationResolver = Callable[[LegalOperation], ExecutionAuthorization | None]


def no_op_execution_authorization(
    _op: LegalOperation,
) -> ExecutionAuthorization | None:
    """The honest default resolver: NO op carries an ExecutionAuthorization.

    Returning ``None`` for every op makes the EV-05/FW-01 firewall hole VISIBLE
    and MEASURABLE (≈100% of mutating ops, the real gap size) without fabricating
    a proof. This stays the kernel default — a frontend that mints proofs onto
    ``LegalOperation.execution_authorization`` (the proof carrier added to
    ``core/ir``) replaces this on its profile with
    :func:`read_op_execution_authorization`.
    """
    return None


def read_op_execution_authorization(
    op: LegalOperation,
) -> ExecutionAuthorization | None:
    """The generic carrier-reading resolver: return ``op.execution_authorization``.

    The framework-level counterpart to :func:`no_op_execution_authorization`,
    enabled by the EV-05 proof carrier on ``core/ir.LegalOperation`` (the
    additive ``execution_authorization`` rider). It is jurisdiction-neutral — it
    simply hands the seam whatever typed :class:`ExecutionAuthorization` proof the
    op carries (``None`` when the op carries none). A frontend that MINTS proofs
    onto its ops wires this onto its ``ApplyProfile.authorization_resolver``; the
    EV-05 observe gate then goes QUIET only for every op carrying a proof with a
    non-empty ``authorization_rule_id`` and both explicit authority booleans set
    to ``True``; a blocked proof with a rule id remains visible as residue. This
    is the carrier-read seam the audit registry's #2
    item and ``notes/CROSS_JURISDICTION_PARITY.md`` name as the EV-05 closure
    prerequisite ("a proof carrier on core/ir.LegalOperation — a framework
    change"). The kernel reads the carrier; it never fabricates a proof (§2.10
    evidence-is-not-authority — the carrier is minted by the authority-knowing
    frontend, not invented at the seam).
    """
    return op.execution_authorization


# ── LS-03 universal occupancy-transition OBSERVE gate ─────────────────────────
#
# The occupancy TYPE + the raising ``validate_transition`` exist in
# ``core/occupancy`` (the (action, from)->to ``VALID_TRANSITIONS`` table), but
# the audit-registry flags LS-03 as a GUARD-LIVENESS hole: "the type+raise exist
# but no frontend currently BLOCKS; the gate is telemetry." FI's
# ``finland/apply_resolved_op._gate_occupancy_transition_at_op`` is the only
# producer and it is FI-only + strict-only. This seam gate hoists the CHECK to
# the universal kernel, OBSERVE-first (design §5): when a profile supplies an
# ``occupancy_resolver`` (FI is the reference for the (action, from)->to table
# semantics; the kernel does NOT import ``finland/``), a mutating op whose
# (action, from-occupancy) pair is not in ``VALID_TRANSITIONS`` emits a
# non-blocking ``APPLY.OCCUPANCY_TRANSITION_OBSERVED`` observation to the SEPARATE
# :attr:`AppliedOp.observations` lane — never to :attr:`AppliedOp.findings`. The
# kernel-default resolver models no occupancy (``None``), so all 6 production
# profiles are 0-delta by construction (no occupancy model → no-op, exactly like
# ``no_op_execution_authorization``). EV-04: observation is not authority.

#: The non-blocking observation code the seam emits for a mutating op whose
#: (action, from-occupancy) pair is an invalid occupancy transition. Its
#: strict-blocking twin (FI-only today) is ``APPLY.OCCUPANCY_TRANSITION_BLOCKED``;
#: promoting this observe gate to that block per-profile is staged work.
OCCUPANCY_TRANSITION_OBSERVED_FINDING_CODE = "APPLY.OCCUPANCY_TRANSITION_OBSERVED"

#: The strict-blocking violation code the seam emits for an invalid occupancy
#: transition when a profile sets ``occupancy_mode="block"`` (the FI-defined
#: violation twin of the observe code above). EE is the first frontend to set
#: block mode — only after its corpus is MEASURED occupancy-clean (zero would-
#: reject transitions), so block mode is byte-identical on the corpus (it emits
#: this violation only on an invalid transition, which the clean corpus has none
#: of). Routed to production ``findings`` (role=violation, blocking).
OCCUPANCY_TRANSITION_BLOCKED_FINDING_CODE = "APPLY.OCCUPANCY_TRANSITION_BLOCKED"

#: Per-profile disposition for the LS-03 occupancy-transition gate. ``"observe"``
#: (the default — all current profiles) routes an invalid transition to the
#: non-blocking ``observations`` lane; ``"block"`` routes it to production
#: ``findings`` as the strict blocking ``APPLY.OCCUPANCY_TRANSITION_BLOCKED``
#: violation (the EV-04 promote-after-clean-bench landing). ``"off"`` disables the
#: gate entirely (no resolver call). A profile with the default no-op
#: ``occupancy_resolver`` is 0-delta under ANY mode (the resolver yields ``None``
#: so nothing is validated); the mode only matters once a real resolver is wired.
OccupancyMode = Literal["off", "observe", "block"]

#: The jurisdiction-neutral map from a structural ``op.action.value`` to the
#: occupancy-modelled :class:`~lawvm.core.occupancy.OccupancyAction`. Only the
#: occupancy-relevant actions are mapped (REPLACE/INSERT/REPEAL — the same three
#: FI's ``finland/apply_policy._OP_TYPE_TO_ACTION`` maps; FI is the reference for
#: this table). A structural action with no occupancy meaning (RENUMBER, META,
#: TEXT_*, HEADING_REPLACE — these do not change whole-slot occupancy) is absent,
#: so the gate is a no-op for it, mirroring FI's ``action_value is None`` skip.
STRUCTURAL_ACTION_TO_OCCUPANCY_ACTION: dict[str, OccupancyAction] = {
    "replace": OccupancyAction.REPLACE,
    "insert": OccupancyAction.INSERT,
    "repeal": OccupancyAction.REPEAL,
}

# An occupancy resolver answers: what is the CURRENT (before-state) occupancy of
# the slot THIS op targets? ``(op, before_state, after_state) -> OccupancyClass |
# None``. ``None`` means the profile does not model occupancy for this op (the
# slot is not whole-unit-addressable, the action carries no occupancy meaning, or
# the frontend has no occupancy model at all) — the gate is then a no-op,
# matching FI's per-op skip conditions (``action_value is None`` / not a
# whole-section target). The default kernel resolver models no occupancy at all.
State = TypeVar("State")

OccupancyResolver = Callable[[LegalOperation, State, State], OccupancyClass | None
]


def _require_exact_tree_state(state: State, *, role: str) -> None:
    """Reject subclass-shaped tree carriers before evidence can be skipped.

    The structural observation and mutation-audit owners require the exact
    immutable IR carriers.  Letting an ``IRNode`` subclass reach them would
    make the candidate look like an ordinary tree for metrics, then silently
    omit the observation/audit because the exact-carrier narrowing cannot
    admit it.  Reject that shape at the apply seam instead.
    """

    if isinstance(state, IRNode) and type(state) is not IRNode:
        raise TypeError(
            f"apply seam {role} must be exactly IRNode; "
            "IRNode subclasses are not admissible"
        )
    if isinstance(state, IRStatute) and type(state) is not IRStatute:
        raise TypeError(
            f"apply seam {role} must be exactly IRStatute; "
            "IRStatute subclasses are not admissible"
        )


def _exact_ir_statute_pair(
    before: State,
    after: State,
) -> tuple[IRStatute, IRStatute] | None:
    """Narrow a generic seam pair to the exact statute carrier."""

    _require_exact_tree_state(before, role="before state")
    _require_exact_tree_state(after, role="after state")
    if not isinstance(before, IRStatute) or not isinstance(after, IRStatute):
        return None
    return before, after


def _exact_tree_pair(
    before: State,
    after: State,
) -> tuple[IRNode | IRStatute, IRNode | IRStatute] | None:
    """Narrow a generic seam pair to one exact tree carrier family."""

    _require_exact_tree_state(before, role="before state")
    _require_exact_tree_state(after, role="after state")
    if isinstance(before, IRNode) and isinstance(after, IRNode):
        return before, after
    if isinstance(before, IRStatute) and isinstance(after, IRStatute):
        return before, after
    return None


def _operation_state_carrier(state: State) -> OperationStateCarrier:
    if isinstance(state, (IRNode, IRStatute, CharSpanState)):
        return state
    raise TypeError(
        "apply seam state must be IRNode, IRStatute, or CharSpanState; "
        f"got {type(state).__name__}"
    )


def no_op_occupancy(
    _op: LegalOperation,
    _before: State,
    _after: State,
) -> OccupancyClass | None:
    """The honest default resolver: the kernel models NO slot occupancy.

    No core IR type carries a typed occupancy class today, and Norway/Sweden do
    not model slot occupancy at all (per ``core/occupancy`` module docs), so the
    universal kernel resolves none — exactly the LS-03 guard-liveness hole the
    audit registry names ("the type+raise exist but no frontend BLOCKS; the gate
    is telemetry"). Returning ``None`` for every op makes that hole VISIBLE and
    keeps all 6 production profiles 0-delta (no occupancy model → the gate is a
    no-op). A frontend that models occupancy (FI is the reference) supplies a
    resolver returning the targeted slot's before-occupancy.
    """
    return None


# ── AM-01 universal provenance-acceptance OBSERVE gate ────────────────────────
#
# The typed-acceptance closure (AM-01) decides whether a strict consumer may
# accept a state-mutating op given HOW the op was derived: a ``Recovered``
# (recognizer-guessed) op is refused under a strict acceptance mode, while a
# ``Parsed`` (grammar-recognized) op is always admitted. FI owns the typed
# acceptance machinery (``finland/op_provenance`` — ``OpProvenance`` /
# ``mode_for`` / ``admits``) and its strict-only gate
# (``finland/apply_resolved_op._gate_provenance_acceptance_at_op``), so today the
# gate fires NOWHERE for the universal kernel. This seam gate hoists the DECISION
# to the kernel, OBSERVE-first (design §5), WITHOUT importing ``finland/``: the
# acceptance verdict is a jurisdiction-owned computation, so — unlike the
# execution-authorization (core ``ExecutionAuthorization``) and occupancy (core
# ``OccupancyClass`` + ``validate_transition``) gates whose decision types live in
# ``core`` — the provenance resolver returns the already-computed acceptance
# VERDICT (the core-neutral :class:`OpAcceptance`), and the seam simply routes a
# non-admitted verdict to an observation. The default kernel resolver models no
# provenance (``None``), so all 6 production profiles are 0-delta by construction.

#: The non-blocking observation code the seam emits for a mutating op whose typed
#: provenance is NOT admitted under its profile's acceptance mode. Its
#: strict-blocking twin (FI-only today) is
#: ``APPLY.RECOVERED_OP_REJECTED_IN_STRICT``; promoting this observe gate to that
#: block per-profile is staged work.
RECOVERED_OP_OBSERVED_FINDING_CODE = "APPLY.RECOVERED_OP_OBSERVED"


@dataclass(frozen=True, slots=True, match_args=False)
class OpAcceptance:
    """A core-neutral provenance-acceptance verdict for one op (AM-01).

    The seam cannot decide acceptance itself: the typed ``OpProvenance`` sum type
    and the ``mode_for``/``admits`` closure that decides it are jurisdiction-owned
    (FI's ``finland/op_provenance``), and the kernel must NOT import ``finland/``.
    So a profile's ``provenance_resolver`` computes the acceptance with its own
    typed machinery and hands the kernel only this small, dependency-free verdict:

    * ``admitted`` — whether the op's provenance is accepted under the resolver's
      acceptance mode. ``False`` is the witness case (a recovered/guessed op a
      strict consumer would refuse); ``True`` met the closure (nothing observed).
    * ``acceptance_mode`` — the mode the verdict was decided under (e.g.
      ``"strict"`` / ``"quirks"``), for the observation detail. Free-form so the
      kernel stays jurisdiction-neutral.
    * ``provenance_kind`` — a short tag for the provenance shape (e.g.
      ``"recovered"`` / ``"parsed"``), for the observation detail.
    * ``detail`` — extra jurisdiction-specific diagnostics (recovery surface,
      confidence tier, recognizer ids) folded verbatim into the observation.

    This mirrors how FI's ``_gate_provenance_acceptance_at_op`` decides via
    ``admits(mode_for(profile, prov), prov)`` — the kernel just records the
    decision FI already makes, never re-deriving it.
    """

    admitted: bool
    acceptance_mode: str = ""
    provenance_kind: str = ""
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        if not isinstance(self.detail, Mapping):
            raise TypeError("OpAcceptance.detail must be a mapping")
        for key in self.detail:
            if not isinstance(key, str):
                raise TypeError("OpAcceptance.detail keys must be strings")
        object.__setattr__(self, "detail", freeze_mapping(self.detail))


# A provenance resolver answers: under THIS profile's acceptance mode, is the op's
# typed provenance admitted? ``(op) -> OpAcceptance | None``. ``None`` means the
# profile models no provenance for this op (no typed provenance carrier, or the
# default kernel resolver) — the gate is then a no-op. A non-``None`` verdict whose
# ``admitted`` is ``False`` is the AM-01 witness.
ProvenanceResolver = Callable[[LegalOperation], OpAcceptance | None]


def no_op_provenance(_op: LegalOperation) -> OpAcceptance | None:
    """The honest default resolver: the kernel models NO op provenance.

    ``core/ir.LegalOperation`` carries no typed ``OpProvenance`` field today (it is
    a cross-jurisdiction type), and the typed acceptance machinery is FI-owned, so
    the universal kernel resolves none — exactly the AM-01 hole the FI battery
    names (the provenance-acceptance gate fires FI-only + strict-only). Returning
    ``None`` for every op keeps all 6 production profiles 0-delta (no provenance
    model → the gate is a no-op). A frontend that mints typed provenance supplies
    a resolver returning the op's acceptance verdict (FI is the reference).
    """
    return None


# ``State`` is the per-op apply state the kernel threads. For the tree frontends
# (NO/SE/EE/EU/UK/FI) it is the frozen ``IRNode`` body; a future US lane would
# bind a section-text blob. The kernel never inspects ``State`` internals — it
# only hands it to the materializer and the metric.


class RegionMetricInput(Protocol):
    """Opaque before/after state at the generic metric plug-in seam.

    ``apply_op`` is parametric over the jurisdiction's state carrier.  The
    metric protocol therefore cannot name one legal-state shape here; each
    metric validates its concrete input at runtime before computing a region.
    This marker keeps that deliberate opacity named and typed instead of
    exposing a bare ``object`` at the public protocol boundary.
    """

    pass

ValidatorState = TypeVar("ValidatorState", contravariant=True)


PhaseLocalAdmissionMode = Literal["off", "observe", "block"]

PHASE_LOCAL_ADMISSION_OBSERVED_FINDING_CODE = (
    "APPLY.PHASE_LOCAL_ADMISSION_OBSERVED"
)
PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE = (
    "APPLY.PHASE_LOCAL_ADMISSION_REQUIRED"
)
DEFAULT_PHASE_LOCAL_ADMISSION_RULE_ID = (
    "core.apply.phase_local_admission.exact_subject_state.v1"
)


@dataclass(frozen=True, slots=True, match_args=False)
class PhaseLocalAdmissionRequest(Generic[State]):
    """Ephemeral exact-subject, exact-state request presented to a validator.

    The seam creates this after the immutable candidate and mutation-boundary
    proof exist. It is never serialized or carried by the operation. A validator
    must return this exact request object in its decision, so a decision for one
    op/state transition cannot become a portable capability for another.
    """

    op: LegalOperation
    before_state: State
    candidate_state: State
    authorization_assessment: ExecutionAuthorization | None
    mutation_boundary_status: Literal[
        "not_applicable", "proved", "violated", "uncheckable"
    ]
    mutation_boundary_proof: PerOpMutationBoundaryAudit | CharSpanBoundaryVerdict | None


@dataclass(frozen=True, slots=True, match_args=False)
class PhaseLocalAdmissionDecision(Generic[State]):
    """One validator's decision for exactly one active apply request."""

    request: PhaseLocalAdmissionRequest[State]
    admitted: bool
    rule_id: str
    reason_code: str
    required_proofs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.rule_id.strip():
            raise ValueError("phase-local admission decision requires a rule_id")
        if not self.reason_code.strip():
            raise ValueError("phase-local admission decision requires a reason_code")
        if not self.admitted and not self.required_proofs:
            raise ValueError(
                "rejected phase-local admission requires missing required_proofs"
            )
        if any(not proof.strip() for proof in self.required_proofs):
            raise ValueError("phase-local admission required proofs must be non-empty")


PhaseLocalAdmissionValidator = Callable[
    [PhaseLocalAdmissionRequest[State]],
    PhaseLocalAdmissionDecision[State] | None,
]


def no_phase_local_admission(
    _request: PhaseLocalAdmissionRequest[State],
) -> PhaseLocalAdmissionDecision[State] | None:
    """Honest compatibility default: no exact-state admission owner is wired."""
    return None


def default_phase_local_admission(
    request: PhaseLocalAdmissionRequest[State],
) -> PhaseLocalAdmissionDecision[State] | None:
    """Validate the core exact-subject/exact-state admission contract.

    The validator is jurisdiction-neutral and deliberately narrow.  It does
    not mint or interpret authority: the frontend supplies a non-granting
    ``ExecutionAuthorization`` assessment, while the seam supplies the exact
    operation, before/candidate state pair, and independently computed
    mutation-boundary proof.  Admission requires all three typed witnesses:

    * the candidate is a distinct state for an exact ``LegalOperation``;
    * the authorization assessment is positive (evidence only, never a permit);
    * the boundary proof is present and proves containment.

    A failed condition is returned as a typed negative decision with each
    missing proof named, so ``observe`` and ``block`` modes share one proof
    obligation and cannot turn an unchecked condition into a pass.
    """
    required: list[str] = []
    if type(request.op) is not LegalOperation:
        required.append("typed_legal_operation")
    if request.candidate_state is request.before_state:
        required.append("candidate_state_distinct_from_before_state")
    if not _is_positive_execution_assessment(request.authorization_assessment):
        required.append("execution_authorization_assessment")
    if request.mutation_boundary_status != "proved":
        required.append("mutation_boundary_proof")
    proof = request.mutation_boundary_proof
    if isinstance(proof, PerOpMutationBoundaryAudit):
        if not proof.within_boundary:
            required.append("mutation_boundary_containment")
    elif isinstance(proof, CharSpanBoundaryVerdict):
        if not proof.within_boundary:
            required.append("mutation_boundary_containment")
    else:
        required.append("mutation_boundary_proof")

    if required:
        return PhaseLocalAdmissionDecision(
            request=request,
            admitted=False,
            rule_id=DEFAULT_PHASE_LOCAL_ADMISSION_RULE_ID,
            reason_code="phase_local_admission_proofs_missing",
            required_proofs=tuple(dict.fromkeys(required)),
        )
    return PhaseLocalAdmissionDecision(
        request=request,
        admitted=True,
        rule_id=DEFAULT_PHASE_LOCAL_ADMISSION_RULE_ID,
        reason_code="phase_local_admission_proofs_verified",
        required_proofs=(
            "typed_legal_operation",
            "candidate_state_distinct_from_before_state",
            "execution_authorization_assessment",
            "mutation_boundary_proof",
            "mutation_boundary_containment",
        ),
    )


class RecoveryAllowanceValidator(Protocol[ValidatorState]):
    """Exact-operation, exact-state checker for one proposed recovery allowance."""

    def __call__(
        self,
        op: LegalOperation,
        allowance: DeclaredMutationAllowance,
        before_state: ValidatorState,
        candidate_state: ValidatorState,
        /,
    ) -> bool: ...

# A region named in some metric. ``frozenset[TreePath]`` for the IR-path metric;
# ``tuple[int, int]`` for a future char-span metric. The kernel treats it
# opaquely — only the metric interprets it.
Region = TypeVar("Region")


# ── §3.4 metric-agnostic boundary ────────────────────────────────────────────


class RegionMetric(Protocol[Region]):
    """Pluggable metric for naming/comparing the region an op touches (§3.4).

    The mutation-boundary invariant — *the op changed only its declared region,
    nothing outside it* — is abstract over the metric used to name a region. The
    IR-path metric (tree frontends) names a region as a set of ``TreePath``s; a
    future US char-span metric names it as a ``(start, end)`` span. ``apply_op``
    is parametric over this so US joins at char-span granularity with no kernel
    change (design §3.4 open detail).
    """

    def observed_region(
        self, before: RegionMetricInput, after: RegionMetricInput
    ) -> Region:
        """The region the op actually edited (before → after)."""
        ...

    def is_empty(self, region: Region) -> bool:
        """Whether an observed region represents a content-identical no-op."""
        ...


@dataclass(frozen=True, slots=True, match_args=False)
class _IRPathMetric:
    """IR-path region metric: a region is the identity-pruned changed-path set.

    The tree-frontend instantiation of :class:`RegionMetric`. ``observed_region``
    is exactly the ``diff_ir_paths_identity_pruned`` the env-gated per-op probes
    (``_<j>_probe_op_mutation_boundary``) and FI's ``_collect_op_write_receipt``
    compute today — so a frontend migrating onto the seam reuses its existing
    diff, not a parallel one.
    """

    def observed_region(
        self, before: RegionMetricInput, after: RegionMetricInput
    ) -> frozenset[TreePath]:
        if not isinstance(before, IRNode) or not isinstance(after, IRNode):
            raise TypeError(
                "IR_PATH_METRIC.observed_region requires IRNode before/after state"
            )
        return frozenset(diff_ir_paths_identity_pruned(before, after))

    def is_empty(self, region: frozenset[TreePath]) -> bool:
        return not region


#: The IR-path / tree-CoW region metric (design §3.4 ``IR_PATH_METRIC``). NO is
#: IR-path (design §3.4: "NO uses the IR-path metric").
IR_PATH_METRIC: _IRPathMetric = _IRPathMetric()


@dataclass(frozen=True, slots=True, match_args=False)
class _IRStatutePathMetric:
    """Collision-free IR-path metric over every ``IRStatute`` compartment.

    Unlike :data:`IR_PATH_METRIC`, this metric threads the exact immutable
    statute rather than only its body.  Changed paths carry a reserved
    ``lawvm_root`` step, so an equal-looking body and supplement address remain
    distinct evidence coordinates.
    """

    def observed_region(
        self, before: RegionMetricInput, after: RegionMetricInput
    ) -> frozenset[TreePath]:
        if type(before) is not IRStatute or type(after) is not IRStatute:
            raise TypeError(
                "IR_STATUTE_PATH_METRIC.observed_region requires exact "
                "IRStatute before/after state"
            )
        return frozenset(diff_ir_statute_paths_identity_pruned(before, after))

    def is_empty(self, region: frozenset[TreePath]) -> bool:
        return not region


#: The multi-root tree metric for frontends whose legal state is the full
#: ``IRStatute`` forest (body + supplements), rather than one body ``IRNode``.
IR_STATUTE_PATH_METRIC: _IRStatutePathMetric = _IRStatutePathMetric()


# ── Compatibility outcome projection ───────────────────────────────────────

# ``OperationOutcome`` is the canonical apply-seam account.  This small
# compatibility carrier remains for the structured U.S. result, which is an
# additive projection that predates the universal outcome calculus.  It is not
# used as ``AppliedOp.outcome`` and never authorizes replay.


@dataclass(frozen=True, slots=True, match_args=False)
class ApplyOutcome:
    """Small, additive outcome projection for the universal apply seam."""

    no_op_record: NoOpRecord | None = None

    def __post_init__(self) -> None:
        if self.no_op_record is not None and type(self.no_op_record) is not NoOpRecord:
            raise TypeError("ApplyOutcome.no_op_record must be NoOpRecord or None")


# ── Materializer: the per-op tree mutation (frontend-pluggable) ───────────────


@dataclass(frozen=True, slots=True, match_args=False)
class MaterializeResult(Generic[State]):
    """Result of one op's materialization (the frontend per-op tree dispatch).

    The materializer is the ONLY surface that mutates legal state, and it does so
    exclusively through ``core/tree_ops`` CoW (so the returned ``new_state`` is a
    new frozen tree sharing untouched subtrees by identity). It returns:

    * ``new_state`` — the post-op state (``is`` the input when the op was a
      no-op / skip);
    * ``findings`` — the per-op adjudications the frontend dispatch produced
      (skip reasons, recovery records, invariant violations), as the frontend's
      interop adjudication carrier (the kernel treats them opaquely and threads
      them onto :attr:`AppliedOp.findings`);
    * ``applied`` — whether the op landed a write (``True``) or was skipped
      (``False``); drives receipt emission (a skipped op emits no receipt — the
      conserved FilterResult's rejected lane carries the witness instead);
    * ``failure`` — set when the materializer wants the kernel's recovery
      mechanism to decide skip/rewrite/raise; ``None`` on the normal path
      (the frontend already handled its own recovery inline and reported it via
      ``findings``);
    * ``declared_recovery_allowances`` — paired path/rule proposals for an
      intentional recovery retarget. The profile's validator must accept each
      proposal against this exact op and before/candidate state before any path
      can widen the mutation boundary.
    * ``declared_recovery_prefixes`` / ``declared_recovery_rule_ids`` — legacy
      compatibility evidence. They never authorize boundary widening and cause
      a typed rejected-declaration finding when used without paired allowances.
    * ``no_op`` — optional typed evidence that the operation intentionally
      produced an idempotent, zero-write result; the independent region metric
      remains authoritative for landed reality.
    """

    new_state: State
    findings: tuple[Finding, ...] = ()
    applied: bool = True
    failure: ApplyFailure[State] | None = None
    declared_recovery_prefixes: tuple[TreePath, ...] = ()
    declared_recovery_rule_ids: tuple[str, ...] = ()
    #: Paired path→rule ownership carriers. Every metric admits only allowances
    #: accepted by the profile's exact-operation, exact-state validator.
    declared_recovery_allowances: tuple[DeclaredMutationAllowance, ...] = ()
    #: Explicit idempotent no-write declaration. ``applied=False`` alone is
    #: intentionally not enough to claim a successful no-op: legacy materializers
    #: use it for skipped, unresolved, and failed attempts as well. The typed
    #: declaration is evidence consumed by the outcome mapper and never grants
    #: replay authority or overrides the independent state metric.
    no_op: NoOpRecord | None = None

    def __post_init__(self) -> None:
        if self.no_op is not None and type(self.no_op) is not NoOpRecord:
            raise TypeError(
                "MaterializeResult.no_op must be a NoOpRecord when provided"
            )


# A Materializer is the frontend per-op tree dispatch: ``(before_state, op) ->
# MaterializeResult``. It encapsulates the jurisdiction-specific apply +
# inline-recovery logic (NO's REPLACE/INSERT/REPEAL/RENUMBER/text_replace
# dispatch with its sentence-materialization, container-chain, occupied-target
# recovery transforms). The kernel wraps it with the universal boundary /
# receipt / coverage machinery.
Materializer = Callable[[State, LegalOperation], MaterializeResult[State]]


# ── Recovery: the strict disposition mechanism (policy stays in the profile) ──


@dataclass(frozen=True, slots=True, match_args=False)
class ApplyFailure(Generic[State]):
    """A materializer-signalled per-op failure handed to ``profile.recover``.

    Carries the op, a typed ``reason_code`` (the frontend's failure kind), a
    human ``message``, and the pre-failure ``state`` so a rewrite policy can
    re-derive. The kernel never raises on this by itself — ``profile.recover``
    decides the disposition (design §3.1 step 5).
    """

    op: LegalOperation
    reason_code: str
    message: str
    state: State

    def __post_init__(self) -> None:
        if not isinstance(self.op, LegalOperation):
            raise TypeError("ApplyFailure.op must be LegalOperation")
        if not isinstance(self.reason_code, str) or not self.reason_code.strip():
            raise ValueError("ApplyFailure.reason_code must be a non-empty string")
        if not isinstance(self.message, str) or not self.message.strip():
            raise ValueError("ApplyFailure.message must be a non-empty string")


RecoveryAction = Literal["skip", "rewrite", "raise"]
_RECOVERY_ACTIONS = frozenset({"skip", "rewrite", "raise"})


@dataclass(frozen=True, slots=True, match_args=False)
class RecoveryDecision(Generic[State]):
    """The disposition ``profile.recover`` returns for an :class:`ApplyFailure`.

    * ``skip`` — drop the op; the state is unchanged (the frontend already
      recorded a skip finding). The conserved FilterResult's rejected lane is
      the witness.
    * ``rewrite`` — re-run with ``rewritten_op`` (a corrected op the policy
      supplies). The kernel re-materializes once with it.
    * ``raise`` — fail loud: the kernel raises :class:`ApplySeamRecoveryRaised`
      with the failure detail (the strict-mode block). Mirrors NO's ``strict_*``
      flags raising ``ValueError`` mid-fold.
    """

    action: RecoveryAction
    rewritten_op: LegalOperation | None = None

    def __post_init__(self) -> None:
        if self.action not in _RECOVERY_ACTIONS:
            raise ValueError(
                "RecoveryDecision.action must be one of: skip, rewrite, raise"
            )
        if self.rewritten_op is not None and not isinstance(
            self.rewritten_op, LegalOperation
        ):
            raise TypeError(
                "RecoveryDecision.rewritten_op must be LegalOperation or None"
            )
        if self.action == "rewrite" and self.rewritten_op is None:
            raise ValueError(
                "RecoveryDecision(action='rewrite') requires rewritten_op"
            )
        if self.action != "rewrite" and self.rewritten_op is not None:
            raise ValueError(
                "RecoveryDecision.rewritten_op is valid only for action='rewrite'"
            )


def default_recover(failure: ApplyFailure) -> RecoveryDecision[State]:
    """Permissive default disposition: skip the failed op (record, don't block).

    Models FI's permissive (quirks) soft-fail ``APPLY_FAILED`` disposition and
    NO's default (all three strict flags off) "emit-and-continue" recovery. A
    frontend supplies a stricter ``recover`` to map specific failures onto
    ``raise`` (NO's ``strict_invariants`` / ``strict_action_family`` /
    ``strict_recovery``).
    """
    return RecoveryDecision(action="skip")


class ApplySeamRecoveryRaised(RuntimeError):
    """Raised when ``profile.recover`` returns ``action="raise"`` (strict block).

    Carries the originating :class:`ApplyFailure` so the strict caller (a NO
    ``strict_*`` lane) can diagnose. This is the kernel's fail-loud path — it is
    never swallowed inside ``apply_op``.
    """

    def __init__(self, failure: ApplyFailure) -> None:
        super().__init__(
            f"apply_op recovery raised for op {failure.op.op_id or '<no-id>'}: "
            f"{failure.reason_code}: {failure.message}"
        )
        self.failure = failure


class ApplySeamRecoveryContractViolation(RuntimeError):
    """Raised when an explicit recovery decision violates the seam contract.

    A default ``skip`` of a failed materialization is represented as a complete
    typed rejection/account (including any changed-candidate witness) and does
    not raise.  An explicit rewrite may not leave a second failure for the
    normal landed-write path to interpret.  This exception is intentionally
    distinct from :class:`ApplySeamRecoveryRaised`, which is the profile's
    explicit strict disposition.
    """

    def __init__(
        self,
        failure: ApplyFailure,
        *,
        action: RecoveryAction,
        detail: str,
    ) -> None:
        self.failure = failure
        self.action = action
        self.detail = detail
        super().__init__(
            "apply_op recovery contract violation "
            f"({action}): {detail}; "
            f"{failure.reason_code}: {failure.message}"
        )


BoundaryMode = Literal["off", "observe", "block"]
ClosureMode = Literal["off", "observe", "block"]
FootprintMode = Literal["off", "observe", "block"]

# A frontend may own a typed structural projection whose declared target is a
# containing host while the landed primary receipt path is one child in that
# observed region.  The resolver receives only the already-typed operation and
# observed diff; it may not inspect raw source text or re-resolve legal meaning.
ReceiptLandedPathResolver = Callable[[LegalOperation, TreePaths], TreePath | None]


# ── Coverage delta (the §3.1 coverage_delta feeding §3.3) ─────────────────────


@dataclass(frozen=True, slots=True, match_args=False)
class CoverageDelta:
    """The coverage units one op claimed (design §3.1 ``coverage_delta``).

    A thin carrier of the :class:`~lawvm.core.coverage.CoverageClaim`s this op
    produced, accumulated by the apply loop into the ledger that feeds
    ``core/coverage_totality.assert_coverage_totality`` (§3.3). For a frontend
    with no op-level coverage today (NO), the delta is additive: each applied op
    contributes one claim on the unit it landed on. Empty for a skipped op.
    """

    claims: tuple[CoverageClaim, ...] = ()


# ── The apply profile + per-op result ─────────────────────────────────────────


@dataclass(frozen=True, slots=True, match_args=False)
class ApplyProfile(Generic[State]):
    """Per-jurisdiction apply policy fed to :func:`apply_op` (design §3.1).

    * ``jurisdiction`` — the frontend tag (stamped into receipts/findings).
    * ``materializer`` — the frontend per-op tree dispatch (§3.5; the only
      state-mutating surface). Required.
    * ``region_metric`` — the §3.4 metric; defaults to :data:`IR_PATH_METRIC`
      (NO is IR-path).
    * ``boundary_mode`` — the per-op mutation-boundary gate disposition:
      ``"off"`` (no audit — byte-identical to a frontend that never ran the
      probe), ``"observe"`` (run + emit non-blocking accounting findings), or
      ``"block"`` (run + emit blocking violation findings and reject the
      candidate mutation, returning the exact pre-op state). Maps NO's
      ``LAWVM_NO_MUTATION_BOUNDARY_PER_OP`` env gate + its strict lanes onto a
      profile field (design §2.1 #3 "strictness = profile policy").
    * ``closure_mode`` — the family-closure disposition.  The seam always
      computes the typed closure result before invoking the materializer; an
      ``"observe"`` profile preserves an incomplete candidate as residual
      evidence, while ``"block"`` returns a typed rejection before replay.
      ``"off"`` retains the result for diagnostics without emitting a gate
      finding.  Observe is the migration-safe default for existing frontends.
    * ``footprint_mode`` — the declared-vs-observed footprint disposition.
      This is deliberately separate from ``boundary_mode``: the mutation
      boundary proves containment, while this account also checks expected
      paths and complete observation.  Observe is the migration-safe default;
      block rejects a candidate whose comparison is not proved.
    * ``recover`` — the frontend recovery POLICY: maps an :class:`ApplyFailure`
      to a :class:`RecoveryDecision`. Defaults to :func:`default_recover`
      (skip). NO's three strict flags compose into this.
    * ``emit_receipts`` — whether to synthesize the per-op
      :class:`~lawvm.core.write_receipt.WriteReceipt`. Default ``True`` (the
      seam makes the receipt the OUTPUT of the universal apply step, design
      §2.1 #5); a frontend that wants the cheaper fold sets it ``False``.
    * ``receipt_totality_mode`` — whether a broken landed-write↔receipt
      bijection is observed or blocks and rolls back the candidate. Defaults to
      ``"block"`` for every receipt-emitting profile.
    * ``phase_local_admission_validator`` — exact-operation, exact-state
      validator invoked after the candidate and boundary proof exist. Its
      decision is bound to the ephemeral request object and cannot be carried as
      a portable permit.
    * ``phase_local_admission_mode`` — ``off``/``observe``/``block`` disposition
      for a missing, stale, or negative phase-local decision. Existing profiles
      remain explicitly migratable; a profile may claim enforced admission only
      in ``block`` mode.
    * ``emit_coverage`` — whether to synthesize the additive per-op
      :class:`CoverageDelta`. Default ``True``.
    * ``renumber_migration_rule_ids`` — the named migration rule that explains a
      RENUMBER's bound→landed divergence (NO's ``no_section_renumber_relabel``);
      stamped onto the receipt so ``WriteReceipt.divergence_explained`` holds
      for the relabel.
    * ``receipt_helper_prefix`` — the helper-string prefix stamped onto the
      synthesized :class:`~lawvm.core.write_receipt.WriteReceipt` (the
      ``helper`` field is ``f"{prefix}::{action}::{leaf_kind}"``). Defaults to
      ``None``, which yields the kernel-canonical ``f"{jurisdiction}::apply_op"``
      prefix. A frontend whose pre-existing receipt emitter used a different
      helper prefix (SE's ``apply_se_ops``, NO's ``apply_no_ops``) sets this so
      the seam-synthesized receipt is byte-identical to that emitter — the
      strangler byte-identity contract (the receipt helper is the only
      jurisdiction-named string in the receipt; everything else is computed from
      the IR diff + the op).
    * ``receipt_landed_path_resolver`` — an optional typed frontend hook for a
      host-scoped structural operation whose primary landed node is a child in
      the observed diff region.  The hook cannot authorize a path outside an
      observed path prefix; ``receipt_landed_path_rule_id`` names the
      projection rule carried on the receipt when it is used.
    """

    jurisdiction: str
    materializer: Materializer[State]
    region_metric: RegionMetric = IR_PATH_METRIC
    boundary_mode: BoundaryMode = "observe"
    closure_mode: ClosureMode = "observe"
    closure_requirements: ClosureRequirements = field(
        default_factory=ClosureRequirements
    )
    footprint_mode: FootprintMode = "observe"
    #: Typed owner for recovery allowances.  ``None`` means no recovery path is
    #: executable through this profile; a full-statute frontend must register
    #: its jurisdiction-local rule catalog and path association here.
    recovery_allowance_validator: RecoveryAllowanceValidator[State] | None = None
    recover: Callable[[ApplyFailure], RecoveryDecision[State]] = default_recover
    emit_receipts: bool = True
    receipt_totality_mode: ReceiptTotalityMode = "block"
    emit_coverage: bool = True
    renumber_migration_rule_ids: tuple[str, ...] = ()
    receipt_helper_prefix: str | None = None
    receipt_landed_path_resolver: ReceiptLandedPathResolver | None = None
    receipt_landed_path_rule_id: str = ""
    #: EV-05/FW-01/OV-01 ExecutionAuthorization OBSERVE gate resolver. Answers
    #: ``(op) -> ExecutionAuthorization | None`` per op; a mutating op whose
    #: resolver yields ``None`` (or an authorization with an empty
    #: ``authorization_rule_id``) emits the non-blocking
    #: ``EVID.REPLAY_AUTHORIZATION_PROOF_OBSERVED`` observation to the seam's
    #: separate :attr:`AppliedOp.observations` lane. Defaults to
    #: :func:`no_op_execution_authorization` (no op carries a proof today — the
    #: honest ~100% firewall-hole default). Universal: all 6 profiles inherit it.
    authorization_resolver: AuthorizationResolver = no_op_execution_authorization
    phase_local_admission_validator: PhaseLocalAdmissionValidator[State] = (
        no_phase_local_admission
    )
    phase_local_admission_mode: PhaseLocalAdmissionMode = "off"
    #: LS-03 occupancy-transition OBSERVE gate resolver. Answers ``(op,
    #: before_state, after_state) -> OccupancyClass | None``: the CURRENT
    #: (before) occupancy of the slot the op targets, or ``None`` when the
    #: profile does not model occupancy for this op. When the resolver yields a
    #: non-``None`` occupancy AND ``op.action`` maps to an occupancy-modelled
    #: action (REPLACE/INSERT/REPEAL via
    #: :data:`STRUCTURAL_ACTION_TO_OCCUPANCY_ACTION`), the seam validates the
    #: (action, from-occupancy) transition against the core
    #: :data:`~lawvm.core.occupancy.VALID_TRANSITIONS` table; an invalid
    #: transition emits the non-blocking ``APPLY.OCCUPANCY_TRANSITION_OBSERVED``
    #: observation to the seam's separate :attr:`AppliedOp.observations` lane.
    #: Defaults to :func:`no_op_occupancy` (the kernel models no occupancy — the
    #: LS-03 guard-liveness hole; all 6 current profiles inherit it and are
    #: 0-delta). FI is the reference for the table semantics; the kernel does
    #: NOT import ``finland/``.
    occupancy_resolver: OccupancyResolver = no_op_occupancy
    #: LS-03 occupancy-transition gate disposition.
    #: ``"observe"`` (default) routes an invalid (action, from-occupancy)
    #: transition to the non-blocking :attr:`AppliedOp.observations` lane (the
    #: inc-3 observe code); ``"block"`` rejects the candidate mutation and
    #: routes it to production
    #: :attr:`AppliedOp.findings` as the strict blocking
    #: ``APPLY.OCCUPANCY_TRANSITION_BLOCKED`` violation; ``"off"`` disables the
    #: gate. EE is the first frontend to set ``"block"`` — only after its corpus
    #: is MEASURED occupancy-clean (zero would-reject transitions), so block mode
    #: is byte-identical on the corpus. A profile carrying the default no-op
    #: ``occupancy_resolver`` is 0-delta under any mode.
    occupancy_mode: OccupancyMode = "observe"
    #: AM-01 provenance-acceptance OBSERVE gate resolver. Answers ``(op) ->
    #: OpAcceptance | None``: the profile's already-computed typed-acceptance
    #: verdict for the op (the FI battery decides this via ``admits(mode_for(
    #: profile, prov), prov)`` over a typed ``OpProvenance``), or ``None`` when the
    #: profile models no provenance for this op. When the resolver yields a verdict
    #: whose ``admitted`` is ``False`` (a recovered/guessed op a strict consumer
    #: would refuse), the seam emits the non-blocking ``APPLY.RECOVERED_OP_OBSERVED``
    #: observation to the seam's separate :attr:`AppliedOp.observations` lane.
    #: Defaults to :func:`no_op_provenance` (the kernel models no provenance — the
    #: AM-01 hole; all 6 current profiles inherit it and are 0-delta). The typed
    #: acceptance machinery is FI-owned; the kernel does NOT import ``finland/`` —
    #: the resolver hands the kernel only the core-neutral :class:`OpAcceptance`
    #: verdict.
    provenance_resolver: ProvenanceResolver = no_op_provenance

    def __post_init__(self) -> None:
        value = self.closure_mode
        if value not in {"off", "observe", "block"}:
            raise ValueError(
                "ApplyProfile.closure_mode must be off, observe, or block"
            )
        value = self.footprint_mode
        if value not in {"off", "observe", "block"}:
            raise ValueError(
                "ApplyProfile.footprint_mode must be off, observe, or block"
            )
        if type(self.closure_requirements) is not ClosureRequirements:
            raise TypeError(
                "ApplyProfile.closure_requirements must be ClosureRequirements"
            )


MaterializerClaimStatus = Literal["consistent", "contradicted"]
RecoveryDisposition = Literal["not_invoked", "skipped", "rewritten"]
RecoveryDeclarationStatus = Literal[
    "not_applicable", "validated", "rejected"
]
MutationBoundaryAccountStatus = Literal[
    "not_applicable", "proved", "violated", "uncheckable"
]
ReceiptTotalityAccountStatus = Literal["proved", "violated", "not_asserted"]
AuthorizationAssessmentStatus = Literal[
    "not_applicable", "positive_assessment", "missing_or_nonpositive_assessment"
]
PhaseLocalAdmissionStatus = Literal[
    "not_applicable", "not_evaluated", "admitted", "rejected"
]
OccupancyAccountStatus = Literal[
    "not_applicable", "not_evaluated", "not_modeled", "valid", "invalid"
]
ProvenanceAccountStatus = Literal[
    "not_applicable", "not_modeled", "admitted", "not_admitted"
]
CoverageAccountStatus = Literal[
    "not_applicable", "emitted", "not_asserted", "unidentifiable"
]
ClosureAccountStatus = Literal["not_evaluated", "closed", "blocked"]
MutationBoundaryProof = PerOpMutationBoundaryAudit | CharSpanBoundaryVerdict


def _is_positive_execution_assessment(
    assessment: ExecutionAuthorization | None,
) -> bool:
    """Whether the non-granting assessment is a satisfied admission prerequisite.

    This predicate is deliberately named *assessment*, not authorization or
    admission.  ``ExecutionAuthorization`` is an evidence/reporting carrier;
    AGENTS.md §2.10 forbids treating it as a portable replay permit.  Positivity
    is ``assessment_verdict == SATISFIED`` plus a non-empty rule id — never
    permission-shaped booleans.  Phase-local admission remains a separate field
    in :class:`ApplyInvariantAccount`; a profile must explicitly wire its
    exact-state validator and select ``phase_local_admission_mode="block"`` to
    enforce it.
    """
    return bool(
        assessment is not None
        and assessment.authorization_rule_id
        and assessment.assessment_verdict is AssessmentVerdict.SATISFIED
    )


@dataclass(frozen=True, slots=True, match_args=False)
class ApplyInvariantAccount:
    """Total typed invariant account for one canonical apply attempt.

    Every :class:`AppliedOp` carries this account, including clean writes,
    invariant-rejected candidates, and no-ops. ``candidate_write`` records what
    the materializer attempted; ``landed_write`` records whether that candidate
    survived every enforcing invariant gate and left the seam. Consequently, an
    absent finding can no longer ambiguously mean either "proved" or "never
    checked". Existing proof owners are embedded
    verbatim: tree writes carry :class:`PerOpMutationBoundaryAudit`, char-span
    writes carry :class:`CharSpanBoundaryVerdict`, and receipt accounting carries
    :class:`ReceiptTotalityReport`.  This class does not create replay authority:
    a positive ``ExecutionAuthorization`` assessment and phase-local admission
    are intentionally separate fields.

    ``uncheckable`` and ``not_evaluated`` are first-class outcomes, never folded
    into success.  ``not_asserted`` means the profile explicitly disabled
    receipts; it must not be confused with a proved landed-write↔receipt
    bijection.
    """

    materializer_claimed_applied: bool
    materializer_claim_status: MaterializerClaimStatus
    candidate_write: bool
    #: A failed materializer returned a changed candidate before the recovery
    #: policy selected ``skip``.  This is not a landed candidate: it is a
    #: separate attempted-write witness that must remain visible after rollback.
    failed_candidate_write: bool
    landed_write: bool
    invariant_rejection_codes: tuple[str, ...]
    recovery_disposition: RecoveryDisposition
    recovery_reason_code: str
    recovery_declaration_status: RecoveryDeclarationStatus
    recovery_declaration_issues: tuple[str, ...]
    mutation_boundary_status: MutationBoundaryAccountStatus
    mutation_boundary_proof: MutationBoundaryProof | None
    receipts_expected: bool
    receipt_totality_status: ReceiptTotalityAccountStatus
    receipt_totality_report: ReceiptTotalityReport
    authorization_assessment_status: AuthorizationAssessmentStatus
    authorization_assessment: ExecutionAuthorization | None
    phase_local_admission_mode: PhaseLocalAdmissionMode
    phase_local_admission_status: PhaseLocalAdmissionStatus
    phase_local_admission_rule_id: str
    phase_local_admission_reason_code: str
    occupancy_status: OccupancyAccountStatus
    current_occupancy: OccupancyClass | None
    provenance_status: ProvenanceAccountStatus
    provenance_acceptance: OpAcceptance | None
    coverage_status: CoverageAccountStatus
    coverage_delta: CoverageDelta
    closure_status: ClosureAccountStatus = "not_evaluated"
    closure_residual_codes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.closure_status not in {"not_evaluated", "closed", "blocked"}:
            raise ValueError("closure_status must be not_evaluated, closed, or blocked")
        if type(self.closure_residual_codes) is not tuple or any(
            type(code) is not str or not code.strip()
            for code in self.closure_residual_codes
        ):
            raise TypeError("closure_residual_codes must be non-empty strings")
        if self.closure_status == "closed" and self.closure_residual_codes:
            raise ValueError("closed closure status cannot carry residual codes")
        if self.closure_status == "blocked" and not self.closure_residual_codes:
            raise ValueError("blocked closure status requires residual codes")
        expected_claim_status = (
            "consistent"
            if self.materializer_claimed_applied == self.candidate_write
            else "contradicted"
        )
        if self.materializer_claim_status != expected_claim_status:
            raise ValueError(
                "materializer_claim_status contradicts claimed/observed write state"
            )
        if self.landed_write and not self.candidate_write:
            raise ValueError("a landed write requires a materialized candidate write")
        if self.failed_candidate_write:
            if self.recovery_disposition != "skipped":
                raise ValueError(
                    "a failed candidate write requires a skipped recovery disposition"
                )
            if self.candidate_write or self.landed_write:
                raise ValueError(
                    "a failed candidate write cannot be a live or landed candidate"
                )
            if "failed_materializer_mutation" not in self.invariant_rejection_codes:
                raise ValueError(
                    "a failed candidate write requires its rejection code"
                )
        elif "failed_materializer_mutation" in self.invariant_rejection_codes:
            raise ValueError(
                "failed-materializer rejection code requires a failed candidate write"
            )
        if self.candidate_write == self.landed_write:
            if (
                self.invariant_rejection_codes
                and not self.failed_candidate_write
                and self.closure_status != "blocked"
            ):
                raise ValueError(
                    "invariant rejection codes require a rejected candidate write"
                )
        if self.candidate_write != self.landed_write and not self.invariant_rejection_codes:
            raise ValueError(
                "a rejected candidate write requires invariant rejection codes"
            )
        if any(not code.strip() for code in self.invariant_rejection_codes):
            raise ValueError("invariant rejection codes must be non-empty")

        if self.recovery_disposition == "not_invoked":
            if self.recovery_reason_code:
                raise ValueError(
                    "not-invoked recovery cannot carry a recovery reason code"
                )
        elif not self.recovery_reason_code:
            raise ValueError("invoked recovery requires a reason code")
        if self.recovery_declaration_status == "rejected":
            if not self.recovery_declaration_issues:
                raise ValueError("rejected recovery declarations require issues")
        elif self.recovery_declaration_issues:
            raise ValueError(
                "only rejected recovery declarations may carry validation issues"
            )

        proof = self.mutation_boundary_proof
        if self.mutation_boundary_status in {"not_applicable", "uncheckable"}:
            if proof is not None:
                raise ValueError(
                    "non-evaluated mutation-boundary status cannot carry a proof"
                )
        else:
            if proof is None:
                raise ValueError("evaluated mutation boundary requires its typed proof")
            within_boundary = proof.within_boundary
            expected_boundary_status = "proved" if within_boundary else "violated"
            if self.mutation_boundary_status != expected_boundary_status:
                raise ValueError(
                    "mutation_boundary_status contradicts the embedded proof"
                )
        if not self.candidate_write and self.mutation_boundary_status != "not_applicable":
            raise ValueError("a no-candidate mutation boundary must be not_applicable")
        if self.candidate_write and self.mutation_boundary_status == "not_applicable":
            raise ValueError("a candidate write cannot skip mutation-boundary accounting")

        report_violated = not self.receipt_totality_report.is_total
        expected_receipt_status: ReceiptTotalityAccountStatus
        if report_violated:
            expected_receipt_status = "violated"
        elif self.receipts_expected:
            expected_receipt_status = "proved"
        else:
            expected_receipt_status = "not_asserted"
        if self.receipt_totality_status != expected_receipt_status:
            raise ValueError(
                "receipt_totality_status contradicts the receipt report/profile"
            )

        if not self.candidate_write:
            if self.authorization_assessment_status != "not_applicable":
                raise ValueError("a no-candidate authorization assessment must be not_applicable")
            if self.authorization_assessment is not None:
                raise ValueError("a no-candidate result cannot carry an authorization assessment")
            if self.phase_local_admission_status != "not_applicable":
                raise ValueError("a no-candidate phase-local admission must be not_applicable")
            if self.phase_local_admission_rule_id or self.phase_local_admission_reason_code:
                raise ValueError("a no-candidate result cannot carry admission detail")
        else:
            expected_assessment_status: AuthorizationAssessmentStatus = (
                "positive_assessment"
                if _is_positive_execution_assessment(self.authorization_assessment)
                else "missing_or_nonpositive_assessment"
            )
            if self.authorization_assessment_status != expected_assessment_status:
                raise ValueError(
                    "authorization_assessment_status contradicts its carrier"
                )
            if self.phase_local_admission_status == "not_applicable":
                raise ValueError(
                    "a candidate write requires phase-local admission accounting"
                )
            if self.phase_local_admission_status == "admitted":
                if not self.phase_local_admission_rule_id:
                    raise ValueError("admitted phase-local decision requires its rule id")
            elif self.phase_local_admission_rule_id and self.phase_local_admission_status == "not_evaluated":
                raise ValueError("an unevaluated admission cannot carry an admission rule")
            if self.phase_local_admission_mode == "block":
                if self.phase_local_admission_status != "admitted" and self.landed_write:
                    raise ValueError("block mode cannot land an unadmitted candidate")
                if (
                    self.phase_local_admission_status != "admitted"
                    and "phase_local_admission_required"
                    not in self.invariant_rejection_codes
                ):
                    raise ValueError(
                        "blocked phase-local admission requires its rejection code"
                    )

        occupancy_has_carrier = self.occupancy_status in {"valid", "invalid"}
        if occupancy_has_carrier != (self.current_occupancy is not None):
            raise ValueError(
                "occupancy status/carrier mismatch in apply invariant account"
            )
        provenance_has_carrier = self.provenance_status in {
            "admitted",
            "not_admitted",
        }
        if provenance_has_carrier != (self.provenance_acceptance is not None):
            raise ValueError(
                "provenance status/carrier mismatch in apply invariant account"
            )
        if self.provenance_acceptance is not None:
            expected_provenance = (
                "admitted" if self.provenance_acceptance.admitted else "not_admitted"
            )
            if self.provenance_status != expected_provenance:
                raise ValueError(
                    "provenance_status contradicts the embedded acceptance verdict"
                )

        if not self.landed_write:
            if self.coverage_status != "not_applicable":
                raise ValueError("a no-op coverage status must be not_applicable")
            if self.coverage_delta.claims:
                raise ValueError("a no-op cannot carry coverage claims")
        elif self.coverage_status == "emitted":
            if not self.coverage_delta.claims:
                raise ValueError("emitted coverage status requires at least one claim")
        elif self.coverage_status in {"not_asserted", "unidentifiable"}:
            if self.coverage_delta.claims:
                raise ValueError(
                    "non-emitting coverage status cannot carry coverage claims"
                )
        else:
            raise ValueError("a landed write requires explicit coverage accounting")


@dataclass(frozen=True, slots=True, match_args=False)
class _PhaseLocalAdmissionEvaluation:
    """Internal result of the exact-request admission seam."""

    status: PhaseLocalAdmissionStatus
    rule_id: str = ""
    reason_code: str = ""
    findings: tuple[Finding, ...] = ()


def _evaluate_phase_local_admission(
    op: LegalOperation,
    before_state: State,
    candidate_state: State,
    *,
    authorization_assessment: ExecutionAuthorization | None,
    mutation_boundary_status: MutationBoundaryAccountStatus,
    mutation_boundary_proof: MutationBoundaryProof | None,
    profile: ApplyProfile[State],
    source_statute: str,
) -> _PhaseLocalAdmissionEvaluation:
    """Run the profile's exact-subject/exact-state admission validator.

    ``ExecutionAuthorization`` is deliberately only an input witness. The
    validator receives a fresh request containing the exact op and immutable
    before/candidate states, and its decision is accepted only when it points to
    that same request object. A missing validator decision is typed as
    ``not_evaluated`` instead of being mistaken for a positive assessment.
    """
    mode = profile.phase_local_admission_mode
    if mode not in {"off", "observe", "block"}:
        raise ValueError("phase-local admission mode must be off, observe, or block")
    if mode == "off":
        return _PhaseLocalAdmissionEvaluation(status="not_evaluated")

    request = PhaseLocalAdmissionRequest(
        op=op,
        before_state=before_state,
        candidate_state=candidate_state,
        authorization_assessment=authorization_assessment,
        mutation_boundary_status=mutation_boundary_status,
        mutation_boundary_proof=mutation_boundary_proof,
    )
    decision = profile.phase_local_admission_validator(request)
    rule_id = ""
    if decision is None:
        status: PhaseLocalAdmissionStatus = "not_evaluated"
        reason_code = "phase_local_validator_returned_no_decision"
        required_proofs = ("phase_local_exact_subject_exact_state_admission",)
    elif decision.request is not request:
        status = "rejected"
        rule_id = decision.rule_id
        reason_code = "phase_local_decision_not_bound_to_exact_request"
        required_proofs = ("phase_local_exact_subject_exact_state_admission",)
    elif decision.admitted:
        return _PhaseLocalAdmissionEvaluation(
            status="admitted",
            rule_id=decision.rule_id,
            reason_code=decision.reason_code,
        )
    else:
        status = "rejected"
        rule_id = decision.rule_id
        reason_code = decision.reason_code
        required_proofs = decision.required_proofs

    kind = (
        PHASE_LOCAL_ADMISSION_REQUIRED_FINDING_CODE
        if mode == "block"
        else PHASE_LOCAL_ADMISSION_OBSERVED_FINDING_CODE
    )
    finding = Finding(
        kind=kind,
        role="violation" if mode == "block" else "observation",
        stage="apply",
        blocking=mode == "block",
        source_statute=source_statute,
        detail={
            "message": (
                "A state-mutating op reached the universal apply seam without "
                "an admitted exact-subject, exact-state phase-local decision. "
                + (
                    "The profile blocks the candidate before return."
                    if mode == "block"
                    else "This remains an explicit admission residual."
                )
            ),
            "op_id": op.op_id or "",
            "jurisdiction": profile.jurisdiction,
            "rule_id": rule_id,
            "reason_code": reason_code,
            "required_proofs": required_proofs,
            "mutation_boundary_status": mutation_boundary_status,
            "authorization_assessment_status": (
                "positive_assessment"
                if _is_positive_execution_assessment(authorization_assessment)
                else "missing_or_nonpositive_assessment"
            ),
            "owner": "apply_seam_phase_local_admission",
        },
    )
    return _PhaseLocalAdmissionEvaluation(
        status=status,
        rule_id=rule_id,
        reason_code=reason_code,
        findings=(finding,),
    )


@dataclass(frozen=True, slots=True, match_args=False)
class AppliedOp(Generic[State]):
    """The result of one :func:`apply_op` call (design §3.1).

    * ``new_state`` — the admitted post-op state (``is`` the input when the op
      was skipped, was a no-op, or its candidate mutation was invariant-rejected).
    * ``write_receipt`` — the per-op landed-write receipt, or ``None`` when the
      op landed no write or ``profile.emit_receipts`` is ``False``.
    * ``findings`` — the materializer's per-op findings PLUS any boundary-gate
      findings, in that order.
    * ``coverage_delta`` — the units this op claimed (additive; empty for a
      skip).
    * ``applied`` — whether the op landed a write.
    * ``declared_recovery_prefixes`` / ``declared_recovery_rule_ids`` — only the
      path/rule associations admitted by the profile's exact-operation,
      exact-state recovery validator. Legacy unpaired tuples remain visible on
      :class:`MaterializeResult` only as rejected compatibility evidence; they
      never widen the mutation boundary.
    """

    new_state: State
    write_receipt: WriteReceipt | None
    findings: tuple[Finding, ...]
    coverage_delta: CoverageDelta
    applied: bool
    invariant_account: ApplyInvariantAccount
    #: Intrinsic operation identity and legacy-id compatibility crosswalk. The
    #: projection is evidence-only; replay continues to consume ``typed_op`` and
    #: the existing state/receipt paths.
    operation_identity: OperationIdentityProjection
    #: Total non-authorizing disposition for this apply attempt. Existing
    #: ``applied``/receipt/findings fields remain unchanged for compatibility.
    outcome: OperationOutcome
    #: Typed family-closure assessment performed before materialization.  The
    #: carrier is evidence only; a strict blocked result returns before the
    #: frontend materializer is called.
    operation_closure: OperationClosureResult
    #: Neutral declared/observed footprint and outcome account composed from
    #: this attempt's existing seam evidence.  It never authorizes replay.
    transition_account: NeutralTransitionAccount
    declared_recovery_prefixes: tuple[TreePath, ...] = ()
    declared_recovery_rule_ids: tuple[str, ...] = ()
    declared_recovery_allowances: tuple[DeclaredMutationAllowance, ...] = ()
    #: The SEPARATE observe lane. Carries the
    #: universal apply-seam OBSERVE-mode findings: (1) the
    #: ``EVID.REPLAY_AUTHORIZATION_PROOF_OBSERVED`` firewall-hole witness emitted
    #: per mutating op lacking an ExecutionAuthorization proof (inc 1); (2)
    #: the always-on ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP`` per-op
    #: mutation-boundary witness (LS-01, inc 2) the seam now emits for EVERY
    #: landed write under a ``boundary_mode="off"`` tree profile — the single
    #: always-on boundary producer that replaces the per-frontend in-fold
    #: env-probes; and (3) the ``APPLY.OCCUPANCY_TRANSITION_OBSERVED`` LS-03
    #: guard-liveness witness (inc 3) emitted per mutating op whose (action,
    #: from-occupancy) pair is an invalid occupancy transition, when the profile
    #: supplies an ``occupancy_resolver`` (the kernel-default resolver models no
    #: occupancy → 0-delta for all 6 current profiles); and (4) the
    #: ``APPLY.RECOVERED_OP_OBSERVED`` AM-01 provenance-acceptance witness (inc 4)
    #: emitted per mutating op whose typed-provenance acceptance verdict is NOT
    #: admitted, when the profile supplies a ``provenance_resolver`` (the
    #: kernel-default resolver models no provenance → 0-delta for all 6 current
    #: profiles). These are ADDITIVE evidence (role=observation, non-blocking) and
    #: are routed here, NEVER into
    #: :attr:`findings`, so the production findings/adjudication multiset the
    #: byte-identity gates assert on is UNCHANGED (EV-04: an observation explains,
    #: it never becomes authority). Empty when the op landed no write (or, for
    #: the authorization witness, carried a resolvable authorization; for the
    #: boundary witness, stayed within its declared mutation boundary; for the
    #: occupancy witness, made a valid transition or the profile models no
    #: occupancy).
    observations: tuple[Finding, ...] = ()
    #: Apply-owned primitive before/after observation and independent CO7 check.
    #: This carrier is optional for non-tree state lanes and never authorizes
    #: replay; it deliberately does not consume ``transition_account``.
    operation_observation: OperationObservationCapture | None = None

    @property
    def closure(self) -> OperationClosureResult:
        """Compatibility spelling for callers using the short closure name."""

        return self.operation_closure

    @property
    def account(self) -> NeutralTransitionAccount:
        """Compatibility spelling for callers using the short account name."""

        return self.transition_account


def _closure_outcome_residuals(
    closure: OperationClosureResult,
) -> tuple[OperationOutcomeResidual, ...]:
    """Carry closure residuals into the total outcome without reinterpreting them."""

    return tuple(
        OperationOutcomeResidual(
            code=f"operation_closure:{residual.code}",
            detail=residual.detail,
            source="apply",
        )
        for residual in closure.residuals
    )


def _closure_finding(
    closure: OperationClosureResult,
    *,
    profile: ApplyProfile[State],
    source_statute: str,
    mode: ClosureMode,
) -> Finding | None:
    """Build one stable closure finding for the additive or strict lane."""

    if mode == "off" or closure.is_closed:
        return None
    operation = (
        closure.closed.operation
        if closure.closed is not None
        else closure.blocked.operation
        if closure.blocked is not None
        else None
    )
    if operation is None:
        raise ValueError("blocked closure finding has no operation subject")
    kind = (
        OPERATION_CLOSURE_REQUIRED_FINDING_CODE
        if mode == "block"
        else OPERATION_CLOSURE_OBSERVED_FINDING_CODE
    )
    return Finding(
        kind=kind,
        role="violation" if mode == "block" else "observation",
        stage="apply",
        blocking=mode == "block",
        source_statute=source_statute,
        detail={
            "message": (
                "The typed operation is not family-closed at the apply seam. "
                + (
                    "The strict profile blocks replay before materialization."
                    if mode == "block"
                    else "The operation remains a residual while this profile observes closure."
                )
            ),
            "op_id": operation.op_id,
            "jurisdiction": profile.jurisdiction,
            "residuals": tuple(
                {
                    "code": str(residual.code),
                    "field": residual.field,
                    "detail": residual.detail,
                    "blocking": residual.blocking,
                }
                for residual in closure.residuals
            ),
            "rule_id": "core.operation_closure.family_closed.v1",
            "owner": "apply_seam_operation_closure",
        },
    )


def _tree_observed_footprint(
    *,
    observed_paths: TreePaths | None,
    candidate_write: bool,
) -> ObservedFootprint:
    """Map the seam's independent metric witness into the neutral account."""

    if observed_paths is not None:
        return ObservedFootprint(
            changed_paths=observed_paths,
            source="tree_diff",
            complete=True,
        )
    # A custom/char-span metric cannot be projected into TreePath coordinates
    # without inventing a structural address.  Preserve that gap explicitly;
    # a zero-delta custom metric remains a complete empty observation.
    return ObservedFootprint(
        changed_paths=(),
        source="char_span",
        complete=not candidate_write,
    )


def _footprint_finding(
    comparison: FootprintComparison,
    *,
    profile: ApplyProfile[State],
    source_statute: str,
    mode: FootprintMode,
) -> Finding | None:
    """Build the mode-owned finding for a non-proved footprint comparison."""

    if mode == "off":
        return None
    # Keep this helper's public input typed at the call site while avoiding a
    # second account/checker vocabulary.  ``FootprintComparison`` is imported
    # through the operation-account owner, and its fields are stable here.
    status = comparison.status
    if status.value == "proved":
        return None
    kind = (
        OPERATION_FOOTPRINT_REQUIRED_FINDING_CODE
        if mode == "block"
        else OPERATION_FOOTPRINT_OBSERVED_FINDING_CODE
    )
    return Finding(
        kind=kind,
        role="violation" if mode == "block" else "observation",
        stage="apply",
        blocking=mode == "block",
        source_statute=source_statute,
        detail={
            "message": (
                "The independent observed footprint did not prove the declared "
                "operation footprint. "
                + (
                    "The strict profile blocks the candidate before return."
                    if mode == "block"
                    else "The comparison remains an explicit account residual."
                )
            ),
            "jurisdiction": profile.jurisdiction,
            "status": status.value,
            "declared_paths": comparison.declared_paths,
            "observed_paths": comparison.observed_paths,
            "expected_paths": comparison.expected_paths,
            "unexplained_paths": comparison.unexplained_paths,
            "unobserved_paths": comparison.unobserved_paths,
            "rule_id": "core.operation_footprint.declared_observed.v1",
            "owner": "apply_seam_operation_footprint",
        },
    )


def _empty_invariant_account(
    *,
    profile: ApplyProfile[State],
    receipt_report: ReceiptTotalityReport,
    closure_status: ClosureAccountStatus,
    closure_residual_codes: tuple[str, ...],
    invariant_rejection_codes: tuple[str, ...] = (),
) -> ApplyInvariantAccount:
    """Construct the total non-candidate invariant account for early closure block."""

    return ApplyInvariantAccount(
        materializer_claimed_applied=False,
        materializer_claim_status="consistent",
        candidate_write=False,
        failed_candidate_write=False,
        landed_write=False,
        invariant_rejection_codes=invariant_rejection_codes,
        recovery_disposition="not_invoked",
        recovery_reason_code="",
        recovery_declaration_status="not_applicable",
        recovery_declaration_issues=(),
        mutation_boundary_status="not_applicable",
        mutation_boundary_proof=None,
        receipts_expected=profile.emit_receipts,
        receipt_totality_status=(
            "violated"
            if not receipt_report.is_total
            else "proved"
            if profile.emit_receipts
            else "not_asserted"
        ),
        receipt_totality_report=receipt_report,
        authorization_assessment_status="not_applicable",
        authorization_assessment=None,
        phase_local_admission_mode=profile.phase_local_admission_mode,
        phase_local_admission_status="not_applicable",
        phase_local_admission_rule_id="",
        phase_local_admission_reason_code="",
        occupancy_status="not_applicable",
        current_occupancy=None,
        provenance_status="not_applicable",
        provenance_acceptance=None,
        coverage_status="not_applicable",
        coverage_delta=CoverageDelta(),
        closure_status=closure_status,
        closure_residual_codes=closure_residual_codes,
    )


def _identity_from_closure(
    closure: OperationClosureResult,
) -> OperationIdentityProjection:
    """Return the closure-owned identity for one exact apply attempt.

    ``close_operation`` always constructs one of these typed branches with an
    identity projection.  Keeping the extraction in one small helper makes the
    reuse explicit and preserves a fail-loud diagnostic if a hostile caller
    ever manufactures an invalid closure carrier.
    """

    if closure.closed is not None:
        return closure.closed.identity
    blocked = closure.blocked
    if blocked is not None and blocked.identity is not None:
        return blocked.identity
    raise ValueError("operation closure has no typed identity projection")


def _footprint_operation_for_state_metric(
    operation: LegalOperation,
    *,
    profile: ApplyProfile[State],
) -> LegalOperation:
    """Project a statute operation into the metric's collision-free frame.

    ``IR_STATUTE_PATH_METRIC`` observes paths rooted at ``lawvm_root/body`` or
    ``lawvm_root/supplements``.  The legal operation itself must retain its
    native address, but the neutral declared-vs-observed footprint account
    compares coordinates in one frame.  Keep this projection local to the
    evidence account; it never changes the operation sent to the materializer.
    """

    if isinstance(profile.region_metric, _IRStatutePathMetric):
        return rooted_operation_for_statute_audit(operation)
    return operation


def _blocked_before_replay(
    base_state: State,
    typed_op: LegalOperation,
    *,
    provenance: OperationSource | None,
    profile: ApplyProfile[State],
    source_statute: str,
    closure: OperationClosureResult,
    extra_findings: tuple[Finding, ...] = (),
    state_head_cache: StateHeadCache | None = None,
    state_head_memo: StateHeadMemo | None = None,
) -> AppliedOp[State]:
    """Return a complete typed rejection without invoking the materializer."""

    del provenance  # closure blocking is source-bound to ``typed_op`` already
    # ``close_operation`` already projected this exact typed operation and
    # retained the non-authorizing identity carrier on its closed/blocked
    # branch. Reuse that carrier inside this apply attempt; the independent
    # account/checker seams still re-project the operation when they validate
    # their supplied identity. A missing closure identity is an impossible
    # result of the typed constructor and fails loud rather than falling back.
    identity = _identity_from_closure(closure)
    effective_state_head_memo = (
        state_head_memo if state_head_memo is not None else StateHeadMemo()
    )
    outcome = derive_operation_outcome(
        operation=typed_op,
        identity=identity,
        before_state=_operation_state_carrier(base_state),
        after_state=_operation_state_carrier(base_state),
        candidate_write=False,
        landed_write=False,
        materializer_claimed_applied=False,
        failed_candidate_write=False,
        invariant_rejection_codes=("operation_closure_blocked",),
        recovery_disposition="not_invoked",
        recovery_reason_code="",
        no_op=None,
        receipt_present=False,
        additional_residuals=_closure_outcome_residuals(closure),
        state_head_memo=effective_state_head_memo,
        state_head_cache=state_head_cache,
    )
    declared = DeclaredFootprint.from_operation(
        _footprint_operation_for_state_metric(typed_op, profile=profile),
        complete=True,
    )
    observed = _tree_observed_footprint(
        observed_paths=()
        if isinstance(base_state, (IRNode, IRStatute))
        else None,
        candidate_write=False,
    )
    receipt_report = check_receipt_totality(
        (
            ReceiptLedgerEntry(
                op_id=typed_op.op_id,
                landed=False,
                receipt=None,
            ),
        ),
        receipts_expected=profile.emit_receipts,
        source_statute=source_statute,
        jurisdiction=profile.jurisdiction,
        mode=profile.receipt_totality_mode,
    )
    invariant_account = _empty_invariant_account(
        profile=profile,
        receipt_report=receipt_report,
        closure_status="blocked",
        closure_residual_codes=tuple(str(item.code) for item in closure.residuals),
        invariant_rejection_codes=("operation_closure_blocked",),
    )
    account = build_neutral_transition_account(
        operation=typed_op,
        outcome=outcome,
        identity=identity,
        declared_footprint=declared,
        observed_footprint=observed,
    )
    operation_observation = (
        capture_operation_observation(
            typed_op,
            base_state,
            base_state,
            outcome_residuals=outcome.residuals,
            outcome_subtype=outcome.subtype,
            state_head_cache=(
                state_head_cache
                if state_head_cache is not None
                else effective_state_head_memo
            ),
        )
        if isinstance(base_state, (IRNode, IRStatute))
        else None
    )
    finding = _closure_finding(
        closure,
        profile=profile,
        source_statute=source_statute,
        mode="block",
    )
    findings: tuple[Finding, ...] = (
        *extra_findings,
        *((finding,) if finding is not None else ()),
        *receipt_report.findings,
    )
    return AppliedOp(
        new_state=base_state,
        write_receipt=None,
        findings=findings,
        coverage_delta=CoverageDelta(),
        applied=False,
        invariant_account=invariant_account,
        operation_identity=identity,
        outcome=outcome,
        operation_closure=closure,
        transition_account=account,
        observations=(),
        operation_observation=operation_observation,
    )


def apply_op(
    base_state: State,
    typed_op: LegalOperation,
    *,
    provenance: OperationSource | None,
    profile: ApplyProfile[State],
    source_statute: str = "",
    state_head_cache: StateHeadCache | None = None,
    _state_head_cache: StateHeadCache | None = None,
) -> AppliedOp[State]:
    """Apply one fully-resolved typed op through the universal per-op kernel.

    Runs the design §3.1 stages: materialize via ``profile.materializer`` (which
    resolves the declared region and mutates via ``core/tree_ops`` CoW), compute
    the observed region + synthesize the receipt, run the mutation-boundary gate
    under ``profile.boundary_mode``, and on a materializer-signalled failure call
    ``profile.recover`` for the skip/rewrite/raise disposition.

    ``provenance`` is the op's :class:`~lawvm.core.ir.OperationSource` (carried
    for the receipt/finding provenance; the affecting act). ``source_statute`` is
    the base statute id stamped into the boundary findings.

    Returns an :class:`AppliedOp`. The kernel never mutates ``base_state`` in
    place; the only mutation is the materializer's CoW. Deterministic: the
    output is a pure function of the inputs.
    """
    if profile.phase_local_admission_mode not in {"off", "observe", "block"}:
        raise ValueError("phase-local admission mode must be off, observe, or block")
    if profile.closure_mode not in {"off", "observe", "block"}:
        raise ValueError("closure mode must be off, observe, or block")
    if profile.footprint_mode not in {"off", "observe", "block"}:
        raise ValueError("footprint mode must be off, observe, or block")
    if type(typed_op) is not LegalOperation:
        raise TypeError("typed_op must be exactly LegalOperation")
    _require_exact_tree_state(base_state, role="base state")
    if (
        state_head_cache is not None
        and _state_head_cache is not None
        and state_head_cache is not _state_head_cache
    ):
        raise ValueError("state head cache supplied through two distinct carriers")
    if state_head_cache is None:
        state_head_cache = _state_head_cache
    state_head_memo = StateHeadMemo()

    # CO2 production seam: close the typed operation before replay.  In
    # observe/off profiles the materializer remains the compatibility owner,
    # but the blocked result and every residual are carried forward.  In block
    # mode no frontend materializer is called, so a missing payload/source
    # contract cannot be repaired by replay or by a raw-text fallback.
    operation_closure = close_operation(
        typed_op,
        requirements=profile.closure_requirements,
    )
    if operation_closure.is_blocked and profile.closure_mode == "block":
        return _blocked_before_replay(
            base_state,
            typed_op,
            provenance=provenance,
            profile=profile,
            source_statute=source_statute,
            closure=operation_closure,
            state_head_cache=state_head_cache,
            state_head_memo=state_head_memo,
        )
    closure_observation = _closure_finding(
        operation_closure,
        profile=profile,
        source_statute=source_statute,
        mode=profile.closure_mode,
    )
    closure_outcome_residuals = (
        _closure_outcome_residuals(operation_closure)
        if profile.closure_mode != "off"
        else ()
    )
    closure_observations: list[Finding] = []
    if closure_observation is not None:
        closure_observations.append(closure_observation)
    result = profile.materializer(base_state, typed_op)
    if not isinstance(result, MaterializeResult):
        raise TypeError("profile.materializer must return MaterializeResult")
    _require_exact_tree_state(result.new_state, role="materialized state")
    recovery_disposition: RecoveryDisposition = "not_invoked"
    recovery_reason_code = ""
    failed_candidate_write = False
    failed_candidate_region: JsonValue = ()

    # Recovery disposition (design §3.1 step 5). The materializer signals a
    # failure only when it wants the kernel's mechanism to decide; the common
    # case (frontend handled its own inline recovery and reported it via
    # findings) leaves ``failure is None`` and the kernel proceeds.
    if result.failure is not None:
        if not isinstance(result.failure, ApplyFailure):
            raise TypeError("MaterializeResult.failure must be ApplyFailure or None")
        failure = result.failure
        recovery_reason_code = failure.reason_code
        decision = profile.recover(failure)
        if not isinstance(decision, RecoveryDecision):
            raise TypeError("profile.recover must return RecoveryDecision")
        if decision.action == "raise":
            raise ApplySeamRecoveryRaised(failure)
        if decision.action == "rewrite":
            # One bounded re-materialization with the corrected op. A rewrite
            # that itself fails is a second explicit failure, not a result that
            # may silently flow into replay.  Fail loud; there is no recursive
            # recovery or hidden third interpretation of the original op.
            rewritten_op = decision.rewritten_op
            if rewritten_op is None:
                raise ValueError(
                    "RecoveryDecision rewrite action requires rewritten_op"
                )
            rewritten_closure = close_operation(
                rewritten_op,
                requirements=profile.closure_requirements,
            )
            if rewritten_closure.is_blocked and profile.closure_mode == "block":
                return _blocked_before_replay(
                    base_state,
                    rewritten_op,
                    provenance=provenance,
                    profile=profile,
                    source_statute=source_statute,
                    closure=rewritten_closure,
                    extra_findings=tuple(result.findings),
                    state_head_cache=state_head_cache,
                    state_head_memo=state_head_memo,
                )
            if rewritten_closure.is_blocked:
                rewritten_finding = _closure_finding(
                    rewritten_closure,
                    profile=profile,
                    source_statute=source_statute,
                    mode=profile.closure_mode,
                )
                if rewritten_finding is not None:
                    # The rewrite is still observable, but remains an
                    # additive residual in non-strict profiles.
                    closure_observations.append(rewritten_finding)
                closure_outcome_residuals = (
                    _closure_outcome_residuals(rewritten_closure)
                    if profile.closure_mode != "off"
                    else ()
                )
            else:
                closure_outcome_residuals = ()
            operation_closure = rewritten_closure
            result = profile.materializer(base_state, rewritten_op)
            if not isinstance(result, MaterializeResult):
                raise TypeError("profile.materializer must return MaterializeResult")
            _require_exact_tree_state(
                result.new_state,
                role="rewritten materialized state",
            )
            typed_op = rewritten_op
            recovery_disposition = "rewritten"
            if result.failure is not None:
                if not isinstance(result.failure, ApplyFailure):
                    raise TypeError(
                        "MaterializeResult.failure must be ApplyFailure or None"
                    )
                raise ApplySeamRecoveryContractViolation(
                    result.failure,
                    action="rewrite",
                    detail="rewritten materialization returned a second failure",
                )
        else:
            # ``skip`` always rolls the candidate back before legal state leaves
            # the seam.  A changed candidate is retained as a typed invariant
            # witness below; it is never silently admitted to replay.  The
            # independent region metric proves whether the failed attempt wrote
            # anything, for every supported state representation.
            recovery_disposition = "skipped"
            failed_candidate_region = profile.region_metric.observed_region(
                base_state,
                result.new_state,
            )
            failed_candidate_write = not profile.region_metric.is_empty(
                failed_candidate_region
            )
            # Preserve the materializer's typed skip findings while normalizing
            # an equal-but-fresh state to exact input identity.  A failed op is
            # never a landed write, regardless of the materializer's claim.
            result = MaterializeResult(
                new_state=base_state,
                findings=result.findings,
                applied=False,
                no_op=result.no_op,
            )

    new_state = result.new_state
    materializer_claimed_applied = result.applied
    findings: list[Finding] = list(result.findings)
    recovery_observations: list[Finding] = []
    if failed_candidate_write:
        findings.append(
            Finding(
                kind=FAILED_OP_MUTATED_TREE_FINDING_CODE,
                role="violation",
                stage="apply",
                blocking=True,
                source_statute=source_statute,
                detail={
                    "message": (
                        "The materializer signalled failure after returning a "
                        "changed candidate. The failed operation is rolled back "
                        "before leaving the universal apply seam."
                    ),
                    "op_id": typed_op.op_id or "",
                    "jurisdiction": profile.jurisdiction,
                    "action": legacy_text_action_value(typed_op)
                    if typed_op.action
                    else "",
                    "failure_reason_code": recovery_reason_code,
                    "observed_region": failed_candidate_region,
                    "owner": "apply_seam_failed_recovery_accounting",
                },
            )
        )

    # Recovery ownership is a paired typed carrier, never two independently
    # non-empty tuples. Every profile must validate each path/rule association
    # against the exact operation and candidate state before the boundary audit
    # can admit it; malformed, legacy, or unregistered declarations stay visible
    # as residue and are excluded from the allowed region.
    admitted_recovery_prefixes: tuple[TreePath, ...] = ()
    admitted_recovery_rule_ids: tuple[str, ...] = ()
    recovery_allowances = result.declared_recovery_allowances
    recovery_allowance_issues: list[str] = []
    if recovery_allowances:
        for allowance in recovery_allowances:
            allowance_issues = list(validate_declared_mutation_allowance(allowance))
            if not allowance.paths:
                allowance_issues.append(
                    "apply recovery allowance requires at least one declared path"
                )
            if allowance.kind not in {"recovery", "recovery_path"}:
                allowance_issues.append(
                    f"apply recovery allowance has unsupported kind: {allowance.kind}"
                )
            if profile.recovery_allowance_validator is None:
                allowance_issues.append(
                    "recovery allowance has no registered profile validator"
                )
            elif not allowance_issues and not profile.recovery_allowance_validator(
                typed_op,
                allowance,
                base_state,
                new_state,
            ):
                allowance_issues.append(
                    "recovery allowance rule/path is not valid for the exact "
                    f"operation candidate: {allowance.rule_id}"
                )
            recovery_allowance_issues.extend(allowance_issues)
        if not recovery_allowance_issues:
            admitted_recovery_prefixes = tuple(
                path for allowance in recovery_allowances for path in allowance.paths
            )
            admitted_recovery_rule_ids = tuple(
                dict.fromkeys(allowance.rule_id for allowance in recovery_allowances)
            )
    elif result.declared_recovery_prefixes or result.declared_recovery_rule_ids:
        recovery_allowance_issues.append(
            "recovery declarations must use paired DeclaredMutationAllowance records"
        )
    if recovery_allowance_issues:
        admitted_recovery_prefixes = ()
        admitted_recovery_rule_ids = ()
        recovery_observations.append(
            Finding(
                kind=RECOVERY_ALLOWANCE_REJECTED_FINDING_CODE,
                role="observation",
                stage="apply",
                blocking=False,
                source_statute=source_statute,
                detail={
                    "op_id": typed_op.op_id or "",
                    "issues": tuple(recovery_allowance_issues),
                    "declared_recovery_rule_ids": tuple(
                        result.declared_recovery_rule_ids
                    ),
                },
            )
        )
    has_recovery_declaration = bool(
        recovery_allowances
        or result.declared_recovery_prefixes
        or result.declared_recovery_rule_ids
    )
    recovery_declaration_status: RecoveryDeclarationStatus
    if recovery_allowance_issues:
        recovery_declaration_status = "rejected"
    elif not has_recovery_declaration:
        recovery_declaration_status = "not_applicable"
    else:
        recovery_declaration_status = "validated"

    # Candidate-write reality is owned by the profile's typed metric, not by a
    # mutable boolean supplied by the materializer. The candidate remains
    # distinct from the write that is ultimately admitted to the returned state:
    # an enforcing invariant gate may reject the candidate and restore the exact
    # input head without losing the attempted-write proof.
    # The tree metrics expose a stable path tuple that is consumed by all
    # three landed-write accounts below (candidate reality, boundary proof,
    # and receipt synthesis).  Compute it once and retain that exact witness;
    # re-diffing the same persistent trees in each consumer was redundant and
    # made the accounting cost scale with the number of proof surfaces rather
    # than with the touched region.  Custom metrics keep their original
    # protocol path and are not coerced through this optimization.
    observed_paths: TreePaths | None = None
    if (
        isinstance(profile.region_metric, _IRPathMetric)
        and isinstance(base_state, IRNode)
        and isinstance(new_state, IRNode)
    ):
        observed_paths = diff_ir_paths_identity_pruned(base_state, new_state)
        observed_region = frozenset(observed_paths)
    elif isinstance(profile.region_metric, _IRStatutePathMetric):
        statute_pair = _exact_ir_statute_pair(base_state, new_state)
        if statute_pair is None:
            raise TypeError(
                "IR statute metric requires exact IRStatute before/after state"
            )
        statute_base, statute_new = statute_pair
        observed_paths = diff_ir_statute_paths_identity_pruned(
            statute_base,
            statute_new,
        )
        observed_region = frozenset(observed_paths)
    else:
        observed_region = profile.region_metric.observed_region(base_state, new_state)
    candidate_write = not profile.region_metric.is_empty(observed_region)
    if not candidate_write:
        # An equal CoW result is normalized back to the exact input identity so
        # the no-op carrier contract cannot leak a fresh state object.
        new_state = base_state

    # CO4 production accounting starts from the same independently observed
    # metric witness used by boundary/receipt synthesis.  The declared side is
    # projected only from typed operation fields; no source text is consulted.
    declared_footprint = DeclaredFootprint.from_operation(
        _footprint_operation_for_state_metric(typed_op, profile=profile)
    )
    observed_footprint = _tree_observed_footprint(
        observed_paths=observed_paths,
        candidate_write=candidate_write,
    )
    footprint_comparison = compare_footprints(
        declared_footprint,
        observed_footprint,
        require_expected=candidate_write,
    )
    footprint_finding = _footprint_finding(
        footprint_comparison,
        profile=profile,
        source_statute=source_statute,
        mode=profile.footprint_mode,
    )
    if (
        footprint_finding is not None
        and profile.footprint_mode == "block"
        and candidate_write
    ):
        findings.append(footprint_finding)
    elif footprint_finding is not None:
        # An observe finding is deliberately kept out of the production
        # findings multiset. It remains visible in the separate observations
        # lane and in the neutral transition account residuals.
        closure_observations.append(footprint_finding)

    # The state metric is the independent source of landed reality.  A
    # materializer that reports ``applied=False`` while returning a changed
    # candidate has described a failed/skipped op that still mutated legal
    # state.  Never allow that contradiction to flow into replay: retain the
    # attempted-write witness, emit the registered hard invariant finding, and
    # let the common rejection/rollback path below restore the exact input
    # state.  The positive-claim/no-diff contradiction remains a harmless typed
    # no-op (there is no mutation to roll back) and is retained in the account
    # for auditability.
    materializer_claim_contradiction = (
        candidate_write and not materializer_claimed_applied
    )
    if materializer_claim_contradiction:
        findings.append(
            Finding(
                kind=FAILED_OP_MUTATED_TREE_FINDING_CODE,
                role="violation",
                stage="apply",
                blocking=True,
                source_statute=source_statute,
                detail={
                    "message": (
                        "The materializer claimed that this operation did not "
                        "apply, but the independent state metric observed a "
                        "mutation. The failed operation is rolled back before "
                        "leaving the universal apply seam."
                    ),
                    "op_id": typed_op.op_id or "",
                    "jurisdiction": profile.jurisdiction,
                    "action": legacy_text_action_value(typed_op)
                    if typed_op.action
                    else "",
                    "observed_region": observed_region,
                    "owner": "apply_seam_materializer_claim_accounting",
                },
            )
        )

    write_receipt: WriteReceipt | None = None
    coverage_delta = CoverageDelta()
    observations: tuple[Finding, ...] = (
        *recovery_observations,
        *closure_observations,
    )
    authorization_assessment: ExecutionAuthorization | None = None
    authorization_assessment_status: AuthorizationAssessmentStatus = "not_applicable"
    phase_local_admission_status: PhaseLocalAdmissionStatus = "not_applicable"
    phase_local_admission_rule_id = ""
    phase_local_admission_reason_code = ""
    occupancy_status: OccupancyAccountStatus = "not_applicable"
    current_occupancy: OccupancyClass | None = None
    provenance_status: ProvenanceAccountStatus = "not_applicable"
    provenance_acceptance: OpAcceptance | None = None
    mutation_boundary_status: MutationBoundaryAccountStatus = "not_applicable"
    mutation_boundary_proof: MutationBoundaryProof | None = None

    if candidate_write:
        # ── EV-05/FW-01/OV-01 ExecutionAuthorization OBSERVE gate (universal). ──
        # A candidate write would mutate state. Record the non-granting
        # ExecutionAuthorization assessment here, while keeping actual
        # phase-local admission separate as required by §2.10. We check it for
        # ALL 6 frontends, OBSERVE-first: a mutating op with no resolvable proof
        # emits a non-blocking observation to the SEPARATE ``observations`` lane,
        # never to ``findings`` — so the production findings multiset the byte-
        # identity gates assert on is unchanged. Non-blocking, additive evidence.
        authorization_assessment = profile.authorization_resolver(typed_op)
        authorization_assessment_status = (
            "positive_assessment"
            if _is_positive_execution_assessment(authorization_assessment)
            else "missing_or_nonpositive_assessment"
        )
        # Keep the non-granting assessment separate from the exact-state admission
        # validator below. A positive carrier alone never admits this candidate.
        phase_local_admission_status = "not_evaluated"
        observations = (
            *observations,
            *_execution_authorization_observe(
                typed_op,
                assessment=authorization_assessment,
                profile=profile,
                source_statute=source_statute,
            ),
        )

        # ── LS-03 occupancy-transition gate (universal). ────────────────────
        # A candidate write is a prospective slot transition; the occupancy table
        # (``core/occupancy.VALID_TRANSITIONS``) names which (action,
        # from-occupancy) pairs are valid. The apply path never enforced this
        # outside FI (the audit-registry LS-03 guard-liveness hole). When a
        # profile supplies an ``occupancy_resolver`` (FI is the reference), the
        # seam validates the transition. Under ``occupancy_mode="observe"`` (the
        # default) an invalid transition emits a non-blocking observation to the
        # SEPARATE ``observations`` lane — never to ``findings``. Under
        # ``occupancy_mode="block"`` (EE, after its corpus was MEASURED
        # occupancy-clean) it emits the strict ``APPLY.OCCUPANCY_TRANSITION_BLOCKED``
        # violation to production ``findings`` — the first ENFORCING seam gate.
        # Default-resolver profiles (all but EE today) model no occupancy → no-op
        # → 0-delta under any mode.
        occupancy_evaluation = _occupancy_transition_check(
            typed_op,
            base_state,
            new_state,
            profile=profile,
            source_statute=source_statute,
        )
        occupancy_status = occupancy_evaluation.status
        current_occupancy = occupancy_evaluation.current
        occupancy_findings = occupancy_evaluation.findings
        if profile.occupancy_mode == "block":
            findings.extend(occupancy_findings)
        elif profile.occupancy_mode == "observe":
            observations = (*observations, *occupancy_findings)
        # occupancy_mode == "off": gate disabled, nothing emitted.

        # ── AM-01 provenance-acceptance OBSERVE gate (universal). ───────────
        # A candidate write would mutate state; the typed-acceptance closure
        # (``mode_for``/``admits`` over the op's ``OpProvenance``) decides whether
        # a strict consumer may accept it given how it was derived. The apply path
        # never enforced this outside FI (FI-only + strict-only). When a profile
        # supplies a ``provenance_resolver`` (FI is the reference; the typed
        # acceptance machinery is FI-owned and the kernel does NOT import
        # ``finland/`` — the resolver hands the kernel only the core-neutral
        # ``OpAcceptance`` verdict), the seam routes a NOT-admitted verdict to a
        # non-blocking observation on the SEPARATE ``observations`` lane — never
        # to ``findings``. Default-resolver profiles (all 6 today) model no
        # provenance → no-op → 0-delta. Non-blocking, additive evidence.
        provenance_acceptance = profile.provenance_resolver(typed_op)
        provenance_status = (
            "not_modeled"
            if provenance_acceptance is None
            else "admitted"
            if provenance_acceptance.admitted
            else "not_admitted"
        )
        observations = (
            *observations,
            *_provenance_acceptance_observe(
                typed_op,
                acceptance=provenance_acceptance,
                profile=profile,
                source_statute=source_statute,
            ),
        )

    if candidate_write:
        # ── Per-op mutation-boundary gate (design §3.1 step 4; §3.4). ────────
        # The tree instantiation covers both a single ``IRNode`` root and the
        # full multi-root ``IRStatute`` forest.  The latter is projected through
        # the collision-free ``lawvm_root:<compartment>`` coordinate frame; no
        # body/supplement write can disappear merely because the other root was
        # threaded through the seam.
        boundary_evaluation = _evaluate_mutation_boundary(
            base_state,
            new_state,
            typed_op,
            profile=profile,
            source_statute=source_statute,
            declared_recovery_prefixes=admitted_recovery_prefixes,
            declared_recovery_rule_ids=admitted_recovery_rule_ids,
            is_strict=(profile.boundary_mode == "block"),
            observed_paths=observed_paths,
        )
        mutation_boundary_status = boundary_evaluation.status
        mutation_boundary_proof = boundary_evaluation.proof
        boundary_findings = boundary_evaluation.findings
        if profile.boundary_mode != "off":
            findings.extend(boundary_findings)
        elif boundary_findings:
            # ── LS-01: the UNIVERSAL always-on
            # mutation-boundary observer. ``boundary_mode="off"`` means the
            # profile does NOT want the boundary in its PRODUCTION ``findings``
            # (byte-identity), but the seam still runs the SAME core audit
            # (``is_strict=False``) on every landed write and routes the
            # resulting ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP`` observation to
            # the SEPARATE ``observations`` lane — NEVER to ``findings``. This
            # makes the seam the single always-on LS-01 producer for all tree
            # frontends — the universal observer the per-frontend in-fold
            # env-probes (NO/SE/EE/UK) duplicate as an env-gated adjudication
            # surface — while the production findings/adjudication multiset the
            # byte-identity gates assert on stays UNCHANGED (EV-04: observation
            # is not authority; design §5 observe-first). The probes and this
            # observer call the IDENTICAL core producer, so there is no drift
            # (proven in tests/test_apply_seam_boundary_unification.py).
            # ``declared_recovery_prefixes`` are threaded so an authorized
            # recovery retarget reads as within-boundary, exactly as the probes do.
            observations = (*observations, *boundary_findings)

    phase_local_admission_evaluation = _PhaseLocalAdmissionEvaluation(
        status="not_applicable"
    )
    if candidate_write:
        phase_local_admission_evaluation = _evaluate_phase_local_admission(
            typed_op,
            base_state,
            new_state,
            authorization_assessment=authorization_assessment,
            mutation_boundary_status=mutation_boundary_status,
            mutation_boundary_proof=mutation_boundary_proof,
            profile=profile,
            source_statute=source_statute,
        )
        phase_local_admission_status = phase_local_admission_evaluation.status
        phase_local_admission_rule_id = phase_local_admission_evaluation.rule_id
        phase_local_admission_reason_code = (
            phase_local_admission_evaluation.reason_code
        )
        if profile.phase_local_admission_mode == "block":
            findings.extend(phase_local_admission_evaluation.findings)
        elif profile.phase_local_admission_mode == "observe":
            observations = (
                *observations,
                *phase_local_admission_evaluation.findings,
            )

    # Enforcing gates reject the candidate before it can leave the canonical
    # seam. A blocking finding without this state rollback is guard theatre: the
    # caller would still receive and potentially publish the illegal mutation.
    invariant_rejection_codes: list[str] = []
    if (
        candidate_write
        and profile.boundary_mode == "block"
        and mutation_boundary_status == "violated"
    ):
        invariant_rejection_codes.append("mutation_boundary_violation")
    if (
        candidate_write
        and profile.occupancy_mode == "block"
        and occupancy_status == "invalid"
    ):
        invariant_rejection_codes.append("invalid_occupancy_transition")
    if (
        candidate_write
        and profile.phase_local_admission_mode == "block"
        and phase_local_admission_status != "admitted"
    ):
        invariant_rejection_codes.append("phase_local_admission_required")
    if (
        candidate_write
        and profile.footprint_mode == "block"
        and not footprint_comparison.holds
    ):
        invariant_rejection_codes.append("operation_footprint_not_proved")
    if materializer_claim_contradiction:
        invariant_rejection_codes.append("materializer_claim_contradiction")
    if failed_candidate_write:
        invariant_rejection_codes.append("failed_materializer_mutation")
    # A declared no-op is only admissible when the independent metric observes
    # no write and the materializer did not claim one.  Keep this contradiction
    # in the existing invariant account; the new outcome projection then
    # distinguishes it from a valid declared no-op without changing rollback.
    if result.no_op is not None and (
        candidate_write or materializer_claimed_applied or failed_candidate_write
    ):
        invariant_rejection_codes.append("declared_noop_contradiction")
    landed = candidate_write and not invariant_rejection_codes
    if not landed:
        new_state = base_state
    else:
        if profile.emit_receipts:
            write_receipt = _synthesize_receipt(
                base_state,
                new_state,
                typed_op,
                profile=profile,
                observed_paths=observed_paths,
            )
        if profile.emit_coverage:
            coverage_delta = _coverage_delta_for_op(typed_op, profile=profile)

    # ── Receipt-totality enforcement: landed writes ↔ receipts. ──────────────
    # The seam already SYNTHESIZES the per-op WriteReceipt above (gated on
    # ``profile.emit_receipts``). This runs the receipt-totality contract — the
    # receipt analogue of coverage-totality — over the per-op slice of the
    # accumulated ledger: a one-entry ledger of THIS op's (landed, receipt)
    # outcome. The bijection it asserts is "every landed write ⇒ exactly one
    # receipt; no receipt without a landed write". ``receipts_expected`` is the
    # profile's ``emit_receipts``: a profile that emits no receipts INTENTIONALLY
    # lands writes with none (a declared no-receipt fold, not a broken bijection),
    # so the missing-RHS arm only bites when receipts are expected; the spurious-
    # RHS arm (a receipt with no landed write) bites under any setting (a receipt
    # is the record of a LANDED write — write_receipt §4).
    # ``receipt_totality_mode="block"`` routes a broken arm to production
    # findings and rejects the candidate state. Explicit ``"observe"`` remains
    # available for a migration audit. Clean receipt-emitting profiles remain
    # 0-delta; profiles that deliberately emit no receipts record
    # ``not_asserted`` rather than pretending the invariant was proved.
    receipt_report = check_receipt_totality(
        (
            ReceiptLedgerEntry(
                op_id=typed_op.op_id or "",
                landed=landed,
                receipt=write_receipt,
                observed_changed_paths=(
                    None
                    if write_receipt is None
                    else tuple(dict.fromkeys(observed_paths or ()))
                ),
            ),
        ),
        receipts_expected=profile.emit_receipts,
        source_statute=source_statute,
        jurisdiction=profile.jurisdiction,
        mode=profile.receipt_totality_mode,
    )
    if profile.receipt_totality_mode == "block":
        findings.extend(receipt_report.findings)
    else:
        observations = (*observations, *receipt_report.findings)
    receipt_totality_status: ReceiptTotalityAccountStatus = (
        "violated"
        if not receipt_report.is_total
        else "proved"
        if profile.emit_receipts
        else "not_asserted"
    )
    if (
        candidate_write
        and profile.receipt_totality_mode == "block"
        and not receipt_report.is_total
    ):
        invariant_rejection_codes.append("receipt_totality_violation")
        landed = False
        new_state = base_state
        write_receipt = None
        coverage_delta = CoverageDelta()
    materializer_claim_status: MaterializerClaimStatus = (
        "consistent"
        if materializer_claimed_applied == candidate_write
        else "contradicted"
    )
    coverage_status: CoverageAccountStatus = (
        "not_applicable"
        if not landed
        else "not_asserted"
        if not profile.emit_coverage
        else "emitted"
        if coverage_delta.claims
        else "unidentifiable"
    )
    invariant_account = ApplyInvariantAccount(
        materializer_claimed_applied=materializer_claimed_applied,
        materializer_claim_status=materializer_claim_status,
        candidate_write=candidate_write,
        failed_candidate_write=failed_candidate_write,
        landed_write=landed,
        invariant_rejection_codes=tuple(invariant_rejection_codes),
        recovery_disposition=recovery_disposition,
        recovery_reason_code=recovery_reason_code,
        recovery_declaration_status=recovery_declaration_status,
        recovery_declaration_issues=tuple(recovery_allowance_issues),
        mutation_boundary_status=mutation_boundary_status,
        mutation_boundary_proof=mutation_boundary_proof,
        receipts_expected=profile.emit_receipts,
        receipt_totality_status=receipt_totality_status,
        receipt_totality_report=receipt_report,
        authorization_assessment_status=authorization_assessment_status,
        authorization_assessment=authorization_assessment,
        phase_local_admission_mode=profile.phase_local_admission_mode,
        phase_local_admission_status=phase_local_admission_status,
        phase_local_admission_rule_id=phase_local_admission_rule_id,
        phase_local_admission_reason_code=phase_local_admission_reason_code,
        occupancy_status=occupancy_status,
        current_occupancy=current_occupancy,
        provenance_status=provenance_status,
        provenance_acceptance=provenance_acceptance,
        coverage_status=coverage_status,
        coverage_delta=coverage_delta,
        closure_status=(
            "closed"
            if operation_closure.is_closed
            else "blocked"
            if profile.closure_mode != "off"
            else "not_evaluated"
        ),
        closure_residual_codes=(
            tuple(str(item.code) for item in operation_closure.residuals)
            if profile.closure_mode != "off"
            else ()
        ),
    )

    # apply-seam calculus projection.  This is deliberately built from the seam's
    # already-computed metric/account facts: it never resolves a target, reads
    # raw prose, or turns an assessment into mutation authority.
    # The closure seam is the first typed owner of the operation identity in
    # this apply attempt. Reuse its exact carrier instead of projecting the
    # same immutable operation a second time; account/checker validation below
    # remains independent and continues to recompute its expected identity.
    operation_identity = _identity_from_closure(operation_closure)
    # Reuse the same call-local provider for the outcome and independent
    # observation lanes.  The legacy ``StateHeadMemo`` remains the default so
    # its identity-checked lookup is observable in the production seam; callers
    # that supply the bounded two-entry ``StateHeadCache`` retain that explicit
    # cache contract.
    transition_state_head_cache = state_head_cache
    transition_state_head_memo = (
        state_head_memo if transition_state_head_cache is None else None
    )
    outcome = derive_operation_outcome(
        operation=typed_op,
        identity=operation_identity,
        before_state=_operation_state_carrier(base_state),
        after_state=_operation_state_carrier(new_state),
        candidate_write=candidate_write,
        landed_write=landed,
        materializer_claimed_applied=materializer_claimed_applied,
        failed_candidate_write=failed_candidate_write,
        invariant_rejection_codes=tuple(invariant_rejection_codes),
        recovery_disposition=recovery_disposition,
        recovery_reason_code=recovery_reason_code,
        no_op=result.no_op,
        receipt_present=write_receipt is not None,
        additional_residuals=closure_outcome_residuals,
        state_head_cache=transition_state_head_cache,
        state_head_memo=transition_state_head_memo,
    )

    # CO7 production capture is deliberately independent of the producer-side
    # neutral account below.  It recomputes the tree diff and state heads from
    # the final seam states, then treats the receipt only as a claim.  A
    # char-span profile remains outside this bounded structural owner and
    # carries an explicit ``None`` rather than receiving a guessed path frame.
    operation_observation = None
    tree_pair = _exact_tree_pair(base_state, new_state)
    if tree_pair is not None:
        before_tree, after_tree = tree_pair
        operation_observation = capture_operation_observation(
            typed_op,
            before_tree,
            after_tree,
            receipt=write_receipt,
            no_op_record=outcome.no_op_record,
            outcome_residuals=outcome.residuals,
            outcome_subtype=outcome.subtype,
            state_head_cache=(
                transition_state_head_cache
                if transition_state_head_cache is not None
                else state_head_memo
            ),
        )

    observed_audit = None
    if (
        write_receipt is not None
        and observed_paths is not None
        and tree_pair is not None
    ):
        before_tree, after_tree = tree_pair
        observed_audit = build_observed_write_audit(
            before_tree,
            after_tree,
            write_receipt,
            observed_paths=observed_paths,
        )
    transition_account = build_neutral_transition_account(
        operation=typed_op,
        outcome=outcome,
        identity=operation_identity,
        declared_footprint=declared_footprint,
        observed_footprint=observed_footprint,
        receipt=write_receipt,
        receipt_observation=(
            ReceiptObservationRelation(
                producer_paths=operation_observation.receipt_binding.producer_paths,
                effective_paths=operation_observation.receipt_binding.effective_paths,
                rule=operation_observation.receipt_binding.rule,
            )
            if (
                operation_observation is not None
                and operation_observation.receipt_binding.rule is not None
            )
            else None
        ),
        observed_audit=observed_audit,
    )

    return AppliedOp(
        new_state=new_state,
        write_receipt=write_receipt,
        findings=tuple(findings),
        coverage_delta=coverage_delta,
        applied=landed,
        invariant_account=invariant_account,
        operation_identity=operation_identity,
        outcome=outcome,
        operation_closure=operation_closure,
        transition_account=transition_account,
        operation_observation=operation_observation,
        # Expose only validator-admitted path/rule associations to downstream
        # compatibility probes. Keep the original paired proposals separately so
        # the evidence ledger retains accepted and rejected declarations alike.
        declared_recovery_prefixes=admitted_recovery_prefixes,
        declared_recovery_rule_ids=admitted_recovery_rule_ids,
        declared_recovery_allowances=recovery_allowances,
        # The SEPARATE observe lane: the universal ExecutionAuthorization
        # firewall-hole witness, ADDITIVE and never folded into ``findings``.
        observations=observations,
    )


def _is_tree_metric(metric: RegionMetric) -> bool:
    """True when the profile uses the IR-path/tree metric (boundary-audit-ready).

    The core ``audit_op_mutation_boundary`` operates on ``IRNode`` before/after
    snapshots, so the boundary gate runs only under the tree metric. A future
    char-span metric carries its own boundary instantiation (§3.4) and is not
    routed here.
    """
    return isinstance(metric, (_IRPathMetric, _IRStatutePathMetric))


@dataclass(frozen=True, slots=True, match_args=False)
class _BoundaryInvariantEvaluation:
    status: MutationBoundaryAccountStatus
    proof: MutationBoundaryProof | None
    findings: tuple[Finding, ...] = ()


def _evaluate_mutation_boundary(
    before_state: State,
    after_state: State,
    op: LegalOperation,
    *,
    profile: ApplyProfile[State],
    source_statute: str,
    declared_recovery_prefixes: tuple[TreePath, ...],
    declared_recovery_rule_ids: tuple[str, ...],
    is_strict: bool,
    observed_paths: TreePaths | None = None,
) -> _BoundaryInvariantEvaluation:
    """Evaluate the profile metric once and retain its exact typed proof."""
    if _is_tree_metric(profile.region_metric):
        audit = _tree_mutation_boundary_audit(
            before_state,
            after_state,
            op,
            profile=profile,
            source_statute=source_statute,
            declared_recovery_prefixes=declared_recovery_prefixes,
            declared_recovery_rule_ids=declared_recovery_rule_ids,
            is_strict=is_strict,
            observed_paths=observed_paths,
        )
        return _BoundaryInvariantEvaluation(
            status="proved" if audit.within_boundary else "violated",
            proof=audit,
            findings=audit.findings,
        )
    if isinstance(profile.region_metric, CharSpanRegionMetric):
        if not isinstance(before_state, CharSpanState) or not isinstance(
            after_state, CharSpanState
        ):
            raise TypeError(
                "CharSpanRegionMetric requires CharSpanState before/after state"
            )
        verdict = char_span_boundary_holds(
            before_state.section_text,
            after_state.section_text,
            before_state,
            op_id=op.op_id or "",
            metric=profile.region_metric,
        )
        return _BoundaryInvariantEvaluation(
            status="proved" if verdict.within_boundary else "violated",
            proof=verdict,
        )
    # A custom metric can still establish landed reality, but the canonical
    # seam does not know how to prove its declared-region containment.  Preserve
    # that distinction instead of silently treating an absent finding as clean.
    return _BoundaryInvariantEvaluation(status="uncheckable", proof=None)


def _tree_mutation_boundary_audit(
    before_state: State,
    after_state: State,
    op: LegalOperation,
    *,
    profile: ApplyProfile[State],
    source_statute: str,
    declared_recovery_prefixes: tuple[TreePath, ...],
    declared_recovery_rule_ids: tuple[str, ...],
    is_strict: bool,
    observed_paths: TreePaths | None = None,
) -> PerOpMutationBoundaryAudit:
    """Audit one tree-state transition in its metric's exact coordinate frame."""
    if (
        isinstance(profile.region_metric, _IRPathMetric)
        and isinstance(before_state, IRNode)
        and isinstance(after_state, IRNode)
    ):
        return audit_op_mutation_boundary(
            before_state,
            after_state,
            op,
            op_id=op.op_id or "",
            source_statute=source_statute,
            is_strict=is_strict,
            declared_recovery_prefixes=declared_recovery_prefixes,
            observed_paths=observed_paths,
        )
    statute_pair = _exact_ir_statute_pair(before_state, after_state)
    if isinstance(profile.region_metric, _IRStatutePathMetric) and statute_pair is not None:
        # A full-statute recovery declaration must carry a named rule. Keep the
        # raw paths in the result for diagnosis, but do not admit them into the
        # legal mutation boundary when the ownership carrier is absent.
        admitted_recovery_prefixes = (
            declared_recovery_prefixes
            if declared_recovery_prefixes and declared_recovery_rule_ids
            else ()
        )
        rooted_op = rooted_operation_for_statute_audit(op)
        before_statute, after_statute = statute_pair
        if observed_paths is None:
            observed_paths = diff_ir_statute_paths_identity_pruned(
                before_statute,
                after_statute,
            )
        # ``audit_op_mutation_boundary`` consumes supplied ``observed_paths``
        # without re-diffing these IRNode arguments.  The body nodes are honest
        # typed carriers for the existing verifier API; every observed path and
        # every allowed path is already in the full-statute rooted frame.
        detail_extra: dict[str, JsonValue] = {
            "address_frame": "ir_statute_rooted_v1",
            "original_target": str(op.target),
            "original_target_root": str(op.target.root or "body"),
            "declared_recovery_rule_ids": list(declared_recovery_rule_ids),
            "recovery_paths_without_rule_id": bool(
                declared_recovery_prefixes and not declared_recovery_rule_ids
            ),
        }
        return audit_op_mutation_boundary(
            before_statute.body,
            after_statute.body,
            rooted_op,
            op_id=op.op_id or "",
            source_statute=source_statute,
            is_strict=is_strict,
            declared_recovery_prefixes=admitted_recovery_prefixes,
            observed_paths=observed_paths,
            detail_extra=detail_extra,
        )
    raise TypeError(
        "tree RegionMetric does not match the materialized state type: "
        f"metric={type(profile.region_metric).__name__}, "
        f"before={type(before_state).__name__}, after={type(after_state).__name__}"
    )


# ── EV-05/FW-01/OV-01 ExecutionAuthorization OBSERVE gate ─────────────────────


def _execution_authorization_observe(
    op: LegalOperation,
    *,
    assessment: ExecutionAuthorization | None,
    profile: ApplyProfile[State],
    source_statute: str,
) -> tuple[Finding, ...]:
    """Observe whether a landed (mutating) op carries an ExecutionAuthorization.

    The universal, metric-agnostic ExecutionAuthorization closure (EV-05/FW-01/
    OV-01) hoisted to the kernel from FI's per-frontend
    ``_gate_execution_authorization_at_op``. ``profile.authorization_resolver``
    answers ``(op) -> ExecutionAuthorization | None``; an op that resolves an
    assessment with a non-empty rule id AND ``assessment_verdict=SATISFIED``
    has a positive reporting carrier and
    emits nothing.  This does not admit the op. A rule id on a blocked/nonpositive
    carrier is still a firewall-hole witness.
    Otherwise — the ~100% common case today, because no op carries a proof — one
    non-blocking ``EVID.REPLAY_AUTHORIZATION_PROOF_OBSERVED``
    observation witnesses the firewall hole.

    The returned findings are role=observation, ``blocking=False``, and are
    routed to the SEPARATE :attr:`AppliedOp.observations` lane by the caller —
    NEVER to :attr:`AppliedOp.findings`. This is the byte-identity mechanism: the
    production findings/adjudication multiset the seam gates assert on is
    untouched, while the firewall hole becomes visible and gated (design §5
    observe-first; EV-04 observation-is-not-authority).
    """
    if _is_positive_execution_assessment(assessment):
        # The op resolves a positive non-granting assessment, so this telemetry
        # is quiet. A blocked/nonpositive carrier remains visible even if
        # it has a rule id, so a status string cannot masquerade as authority.
        # (Increment 2 promotes the no-proof case to the strict block
        # ``EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED`` per profile.)
        return ()
    return (
        Finding(
            kind=REPLAY_AUTHORIZATION_PROOF_OBSERVED_FINDING_CODE,
            role="observation",
            stage="apply",
            blocking=False,
            source_statute=source_statute,
            detail={
                "message": (
                    "A state-mutating op landed through the universal apply seam "
                    "without resolving an ExecutionAuthorization (no rule_id + "
                    "required proofs). Surfaced as a non-blocking firewall-hole "
                    "witness; not promoted to authority."
                ),
                "op_id": op.op_id or "",
                "jurisdiction": profile.jurisdiction,
                "action": legacy_text_action_value(op) if op.action else "",
                "owner": "apply_seam_execution_authorization_observe",
            },
        ),
    )


# ── LS-03 occupancy-transition gate (observe + block) ─────────────────────────


@dataclass(frozen=True, slots=True, match_args=False)
class _OccupancyInvariantEvaluation:
    status: OccupancyAccountStatus
    current: OccupancyClass | None
    findings: tuple[Finding, ...] = ()


def _occupancy_transition_check(
    op: LegalOperation,
    before_state: State,
    after_state: State,
    *,
    profile: ApplyProfile[State],
    source_statute: str,
) -> _OccupancyInvariantEvaluation:
    """Check whether a landed op made a VALID occupancy transition (LS-03).

    The universal occupancy-transition closure hoisted to the kernel from FI's
    per-frontend ``_gate_occupancy_transition_at_op``. The gate runs only when
    the profile supplies an ``occupancy_resolver`` that yields a non-``None``
    before-occupancy for the op's targeted slot AND ``op.action`` maps to an
    occupancy-modelled action (REPLACE/INSERT/REPEAL — the same three FI's
    ``_OP_TYPE_TO_ACTION`` maps). For every other op — no occupancy model (the
    default ``no_op_occupancy`` → ``None``, the 0-delta production case), or an
    action with no occupancy meaning (RENUMBER/META/TEXT_*/HEADING_REPLACE) — the
    gate is a no-op, mirroring FI's per-op skip conditions.

    When it runs, the seam validates the (action, from-occupancy) transition
    against the core ``VALID_TRANSITIONS`` table via the SAME
    ``validate_transition`` helper FI calls — so the kernel and FI's occupancy
    gate cannot drift, and the kernel does not import ``finland/``. A VALID
    transition emits nothing (only the invalid case is the witness, matching FI's
    strict-block-on-invalid).

    An INVALID transition emits ONE finding whose CODE + role depend on the
    caller's ``profile.occupancy_mode``:

    * ``"observe"`` → the non-blocking ``APPLY.OCCUPANCY_TRANSITION_OBSERVED``
      observation, routed by the caller to the SEPARATE
      :attr:`AppliedOp.observations` lane (never ``findings``) — the byte-identity
      observe path (design §5; EV-04 observation-is-not-authority);
    * ``"block"`` → the strict blocking ``APPLY.OCCUPANCY_TRANSITION_BLOCKED``
      violation (FI's twin), routed by the caller to production
      :attr:`AppliedOp.findings`. EE sets block ONLY after its corpus is MEASURED
      occupancy-clean, so this fires on no corpus op (byte-identical) yet fails
      loud on any future invalid transition — the first ENFORCING seam gate.

    The CODE-vs-mode mapping is decided here so the (action, occupancy) detail is
    built once; the caller routes the finding to the right lane by mode.
    """
    if profile.occupancy_mode == "off":
        return _OccupancyInvariantEvaluation(
            status="not_evaluated", current=None
        )
    occupancy_action = (
        STRUCTURAL_ACTION_TO_OCCUPANCY_ACTION.get(op.action.value)
        if op.action is not None
        else None
    )
    if occupancy_action is None:
        # The op's action carries no whole-slot occupancy meaning (RENUMBER /
        # META / TEXT_* / HEADING_REPLACE); FI's gate skips it the same way.
        return _OccupancyInvariantEvaluation(
            status="not_applicable", current=None
        )
    current = profile.occupancy_resolver(op, before_state, after_state)
    if current is None:
        # The profile models no occupancy for this op (the default kernel
        # resolver, or a frontend whose slot is not whole-unit-addressable): the
        # gate is a no-op — exactly FI's per-op skip. 0-delta for all but EE.
        return _OccupancyInvariantEvaluation(status="not_modeled", current=None)
    try:
        validate_transition(occupancy_action, current)
    except InvalidOccupancyTransition as exc:
        blocking = profile.occupancy_mode == "block"
        kind = (
            OCCUPANCY_TRANSITION_BLOCKED_FINDING_CODE
            if blocking
            else OCCUPANCY_TRANSITION_OBSERVED_FINDING_CODE
        )
        message = (
            "A state-mutating op landed through the universal apply seam on an "
            "invalid (action, occupancy) transition (LS-03). "
            + (
                "Blocked: the profile enforces the occupancy table after a clean-"
                "corpus measurement."
                if blocking
                else "Surfaced as a non-blocking guard-liveness witness; not "
                "promoted to authority."
            )
        )
        return _OccupancyInvariantEvaluation(
            status="invalid",
            current=current,
            findings=(Finding(
                kind=kind,
                role="violation" if blocking else "observation",
                stage="apply",
                blocking=blocking,
                source_statute=source_statute,
                detail={
                    "message": message,
                    "op_id": op.op_id or "",
                    "jurisdiction": profile.jurisdiction,
                    "action": occupancy_action.value,
                    "current_occupancy": current.value,
                    "transition_error": str(exc),
                    "owner": "apply_seam_occupancy_transition_check",
                },
            ),),
        )
    # Valid transition: closure met, nothing emitted.
    return _OccupancyInvariantEvaluation(status="valid", current=current)


# ── AM-01 provenance-acceptance OBSERVE gate ──────────────────────────────────


def _provenance_acceptance_observe(
    op: LegalOperation,
    *,
    acceptance: OpAcceptance | None,
    profile: ApplyProfile[State],
    source_statute: str,
) -> tuple[Finding, ...]:
    """Observe whether a landed op's provenance is ADMITTED (AM-01).

    The universal provenance-acceptance closure hoisted to the kernel from FI's
    per-frontend ``_gate_provenance_acceptance_at_op``. The gate runs only when
    the profile supplies a ``provenance_resolver`` that yields a non-``None``
    :class:`OpAcceptance` verdict for the op. For every other op — no provenance
    model (the default ``no_op_provenance`` → ``None``, the 0-delta production
    case) — the gate is a no-op, mirroring FI's per-op skip (a ``Parsed`` / no-
    recovery op is admitted under every mode, so FI's gate returns early).

    When the resolver yields a verdict, the seam records the DECISION FI already
    made: an ``admitted`` verdict met the closure and emits nothing (observe-
    first: only the not-admitted case is the witness, matching FI's strict-block-
    on-non-admit). A NOT-admitted verdict (a recovered/guessed op a strict
    consumer would refuse) emits one non-blocking ``APPLY.RECOVERED_OP_OBSERVED``
    observation. The kernel does NOT re-derive acceptance (the typed
    ``OpProvenance`` + ``mode_for``/``admits`` machinery is FI-owned and the kernel
    must not import ``finland/``); the resolver hands the kernel only the core-
    neutral verdict.

    The returned findings are role=observation, ``blocking=False``, and are routed
    to the SEPARATE :attr:`AppliedOp.observations` lane by the caller — NEVER to
    :attr:`AppliedOp.findings`. Byte-identity mechanism: the production
    findings/adjudication multiset is untouched while the AM-01 provenance-
    acceptance hole becomes universally observable (design §5 observe-first;
    EV-04 observation-is-not-authority).
    """
    if acceptance is None:
        # The profile models no provenance for this op (the default kernel
        # resolver, or a frontend with no typed provenance carrier): the gate is
        # a no-op — exactly FI's per-op skip. 0-delta for all 6 profiles.
        return ()
    if acceptance.admitted:
        # The op's provenance is admitted under the resolver's acceptance mode
        # (a Parsed/grammar-recognized op, or a recovery surface the profile
        # allows): closure met, nothing observed.
        return ()
    detail: dict[str, JsonValue] = {
        "message": (
            "A state-mutating op landed through the universal apply seam whose "
            "typed provenance is not admitted under its profile's acceptance mode "
            "(a recovered/guessed op a strict consumer would refuse) (AM-01). "
            "Surfaced as a non-blocking provenance-acceptance witness; not "
            "promoted to authority."
        ),
        "op_id": op.op_id or "",
        "jurisdiction": profile.jurisdiction,
        "action": legacy_text_action_value(op) if op.action else "",
        "acceptance_mode": acceptance.acceptance_mode,
        "provenance_kind": acceptance.provenance_kind,
        "owner": "apply_seam_provenance_acceptance_observe",
    }
    # Fold the resolver's jurisdiction-specific diagnostics in verbatim (recovery
    # surface / confidence tier / recognizer ids), without overwriting the
    # kernel-owned keys above.
    for key, value in acceptance.detail.items():
        detail.setdefault(str(key), value)
    return (
        Finding(
            kind=RECOVERED_OP_OBSERVED_FINDING_CODE,
            role="observation",
            stage="apply",
            blocking=False,
            source_statute=source_statute,
            detail=detail,
        ),
    )


# ── Receipt synthesis (generalizes NO's ``_no_emit_one_op_receipt``, which
# mirrors FI's ``_collect_op_write_receipt``). ────────────────────────────────


def _legal_path_to_tree_path(addr: LegalAddress) -> TreePath:
    """Coerce a ``LegalAddress`` path into the core ``TreePath`` shape.

    ``LegalAddress.path`` is a tuple of ``(kind, label | None)`` pairs; the core
    ``TreePath`` requires ``str`` labels (empty string for None). Mirrors
    ``norway/grafter._no_legal_path_to_tree_path`` /
    ``sweden/grafter._se_legal_path_to_tree_path`` so the seam's receipt path
    shape matches the frontends' verbatim.
    """
    path = addr.path
    return tuple((str(kind), str(label or "")) for kind, label in path)


def _resolve_or_find(body: IRNode, path: TreePath) -> IRNode | None:
    """Resolve ``path`` against ``body``; fall back to a depth-search by label.

    Mirrors the NO/SE receipt hash resolution: a single-segment landed path
    sourced from the op's declared address may not resolve directly against a
    body where the section lives nested under a chapter; the recursive
    label-find recovers it (the production-lane case). Local re-expression of the
    frontend helper so the seam does not reach into ``norway/grafter``.
    """
    from lawvm.core import tree_ops

    node = tree_ops.resolve(body, list(path))
    if node is None and len(path) == 1:
        kind, label = path[0]
        if label:
            find_path = tree_ops.find(body, str(kind), str(label))
            if find_path is not None:
                node = tree_ops.resolve(body, list(find_path))
    return node


def _synthesize_receipt(
    before_state: State,
    after_state: State,
    op: LegalOperation,
    *,
    profile: ApplyProfile[State],
    observed_paths: TreePaths | None = None,
) -> WriteReceipt | None:
    """Synthesize the per-op :class:`WriteReceipt` from the landed IR diff.

    Generalizes ``norway/grafter._no_emit_one_op_receipt`` (which mirrors FI's
    ``apply_resolved_op._collect_op_write_receipt`` and SE's
    ``_se_emit_one_op_receipt``). The footprint is categorized by
    ``op.action.value``. Each action bucket records the observed changed-path
    tuple. A renumber records its bound→landed pairs only when those legs are
    that tuple; otherwise the observed paths are ``replaced_paths`` and the
    pairs remain the migration/hash witness. pre/post structural subtree hashes
    are taken at the landed primary path's covering region.

    A RENUMBER's bound→landed divergence is the typed named migration for a
    relabel; ``profile.renumber_migration_rule_ids`` (NO's
    ``no_section_renumber_relabel``) owns it so ``divergence_explained`` holds.

    Callable with either tree metric: a single ``IRNode`` root retains the
    historical relative receipt paths, while a full ``IRStatute`` emits
    compartment-prefixed paths.  A char-span lane would carry a span receipt
    view (§3.4 open detail).  Returns ``None`` only when the op landed no diff
    (a skip the caller already excluded; defensive).
    """
    # Bind concrete locals at the metric boundary so the generic ``State``
    # type is narrowed before the typed diff/path helpers are called.  A
    # boolean shape flag is not enough for static analysis: it loses the
    # relationship between the metric and each concrete state value.
    statute_before: IRStatute | None = None
    statute_after: IRStatute | None = None
    node_before: IRNode | None = None
    node_after: IRNode | None = None
    if isinstance(profile.region_metric, _IRStatutePathMetric):
        if not isinstance(before_state, IRStatute) or not isinstance(after_state, IRStatute):
            raise TypeError(
                "_synthesize_receipt requires IRStatute states for the statute metric"
            )
        statute_before = before_state
        statute_after = after_state
        changed = (
            observed_paths
            if observed_paths is not None
            else diff_ir_statute_paths_identity_pruned(statute_before, statute_after)
        )
    elif isinstance(profile.region_metric, _IRPathMetric):
        if not isinstance(before_state, IRNode) or not isinstance(after_state, IRNode):
            raise TypeError(
                "_synthesize_receipt requires IRNode states for the tree metric"
            )
        node_before = before_state
        node_after = after_state
        changed = (
            observed_paths
            if observed_paths is not None
            else diff_ir_paths_identity_pruned(node_before, node_after)
        )
    else:
        raise TypeError(
            "_synthesize_receipt requires a matching IRNode/IRStatute tree metric"
        )
    changed = tuple(dict.fromkeys(changed))
    if not changed:
        return None

    action_value = legacy_text_action_value(op) if op.action else "unknown"
    leaf_kind = op.target.leaf_kind() or "unknown"
    helper_prefix = (
        profile.receipt_helper_prefix
        if profile.receipt_helper_prefix is not None
        else f"{profile.jurisdiction}::apply_op"
    )
    helper = f"{helper_prefix}::{action_value}::{leaf_kind}"
    bound_target_path = (
        rooted_tree_path_from_legal_address(op.target)
        if statute_before is not None
        else _legal_path_to_tree_path(op.target)
    )

    projected_landed_path: TreePath | None = None
    projection_rule_ids: tuple[str, ...] = ()
    if profile.receipt_landed_path_resolver is not None:
        projected_landed_path = profile.receipt_landed_path_resolver(op, changed)
        if projected_landed_path is not None:
            if not any(
                projected_landed_path[: len(observed_path)] == observed_path
                for observed_path in changed
            ):
                raise ValueError(
                    "apply_op.receipt_landed_path_projection_outside_observed_region"
                )
            rule_id = profile.receipt_landed_path_rule_id.strip()
            if not rule_id:
                raise ValueError(
                    "apply_op.receipt_landed_path_projection_rule_id_missing"
                )
            projection_rule_ids = (rule_id,)

    landed_primary_path: TreePath | None
    if action_value in {"repeal", "replace", "text_replace"}:
        landed_primary_path = bound_target_path or None
    elif action_value == "insert":
        landed_primary_path = projected_landed_path or bound_target_path or None
    elif action_value == "renumber":
        landed_primary_path = (
            (
                rooted_tree_path_from_legal_address(op.destination)
                if statute_before is not None
                else _legal_path_to_tree_path(op.destination)
            )
            if op.destination is not None
            else None
        ) or None
    else:
        landed_primary_path = changed[0] if changed else None

    created_paths: TreePaths = ()
    replaced_paths: TreePaths = ()
    removed_paths: TreePaths = ()
    renumbered_paths: tuple[tuple[TreePath, TreePath], ...] = ()
    # Semantic renumber legs stay available for migration rule ids and hashes
    # even when they are not the observed diff. The receipt bucket records
    # ``changed`` unless those legs ARE the diff.
    semantic_renumbered_paths: tuple[tuple[TreePath, TreePath], ...] = ()
    if action_value == "renumber" and op.destination is not None:
        destination_path = (
            rooted_tree_path_from_legal_address(op.destination)
            if statute_before is not None
            else _legal_path_to_tree_path(op.destination)
        )
        if op.range_migration is not None:
            if statute_before is not None:
                semantic_renumbered_paths = tuple(
                    (
                        rooted_tree_path_from_legal_address(step.source),
                        rooted_tree_path_from_legal_address(step.destination),
                    )
                    for step in op.range_migration.steps
                )
            else:
                semantic_renumbered_paths = tuple(
                    (
                        _legal_path_to_tree_path(step.source),
                        _legal_path_to_tree_path(step.destination),
                    )
                    for step in op.range_migration.steps
                )
        else:
            semantic_renumbered_paths = ((bound_target_path, destination_path),)

    if action_value in {"replace", "text_replace"}:
        replaced_paths = changed
    elif action_value == "insert":
        created_paths = changed
    elif action_value == "repeal":
        removed_paths = changed
    elif semantic_renumbered_paths:
        leg_footprint = tuple(
            dict.fromkeys(
                path
                for pair in semantic_renumbered_paths
                for path in pair
            )
        )
        if leg_footprint == changed:
            renumbered_paths = semantic_renumbered_paths
        else:
            replaced_paths = changed
    else:
        replaced_paths = changed

    migration_rule_ids: tuple[str, ...] = ()
    if action_value == "renumber" and op.destination is not None:
        if op.range_migration is not None:
            migration_rule_ids = tuple(
                dict.fromkeys(
                    (
                        op.range_migration.rule_id,
                        *profile.renumber_migration_rule_ids,
                    )
                )
            )
        else:
            migration_rule_ids = profile.renumber_migration_rule_ids

    pre_hashes: dict[str, str] = {}
    post_hashes: dict[str, str] = {}
    hash_paths: TreePaths = (landed_primary_path,) if landed_primary_path else ()
    if op.range_migration is not None:
        range_paths: list[TreePath] = []
        for source_path, destination_path in semantic_renumbered_paths:
            range_paths.extend((source_path, destination_path))
        hash_paths = tuple(dict.fromkeys((*range_paths, *hash_paths)))
    if (
        statute_before is not None
        and str(op.target.special or "") == "whole_act"
    ):
        # Hash each concrete compartment root; the synthetic forest path has
        # no IRNode to resolve and must not be the sole receipt evidence.
        hash_paths = changed
    for hash_path in hash_paths:
        key = receipt_address_string(hash_path)
        if statute_before is not None and statute_after is not None:
            before_node = resolve_ir_statute_tree_path(statute_before, hash_path)
            after_node = resolve_ir_statute_tree_path(statute_after, hash_path)
        else:
            if node_before is None or node_after is None:
                raise TypeError("tree receipt states were not narrowed")
            before_node = _resolve_or_find(node_before, hash_path)
            after_node = _resolve_or_find(node_after, hash_path)
        pre_hashes[key] = (
            structural_subtree_hash(before_node) if before_node is not None else ""
        )
        post_hashes[key] = (
            structural_subtree_hash(after_node) if after_node is not None else ""
        )

    return WriteReceipt(
        op_id=op.op_id or "",
        helper=helper,
        action=action_value,
        bound_target_path=bound_target_path,
        landed_primary_path=landed_primary_path,
        created_paths=created_paths,
        replaced_paths=replaced_paths,
        removed_paths=removed_paths,
        renumbered_paths=renumbered_paths,
        migration_rule_ids=migration_rule_ids,
        fallback_rule_ids=projection_rule_ids,
        pre_hashes=pre_hashes,
        post_hashes=post_hashes,
    )


# ── Coverage delta synthesis (additive; feeds §3.3) ───────────────────────────


def _coverage_delta_for_op(
    op: LegalOperation,
    *,
    profile: ApplyProfile[State],
) -> CoverageDelta:
    """One ``explicit`` coverage claim on the unit an applied op landed on.

    The additive op-level coverage NO lacks today (design §4.1 / §3.3): an
    applied op explicitly covers the unit named by its (destination for a
    RENUMBER, else target) leaf. The claim's ``covered_unit_ids`` uses the
    ``<kind>_<label>`` chapter-free id so it matches
    ``coverage_totality._unit_is_covered`` (which keys on ``<kind>_<label>``).
    Empty when the op carries no labelled leaf to claim (the kernel never
    fabricates a claim on an unidentifiable unit — §0).
    """
    addr = (
        op.destination
        if (op.action and op.action.value == "renumber" and op.destination is not None)
        else op.target
    )
    leaf_kind = addr.leaf_kind()
    leaf_label = addr.leaf_label()
    if not leaf_kind or not leaf_label:
        return CoverageDelta()
    unit_id = f"{leaf_kind}_{leaf_label}"
    claim = CoverageClaim(
        claim_kind="explicit",
        target=op.target,
        covered_unit_ids=frozenset({unit_id}),
        evidence=(
            f"op_id={op.op_id or ''}",
            f"action={op.action.value if op.action else ''}",
        ),
    )
    return CoverageDelta(claims=(claim,))
