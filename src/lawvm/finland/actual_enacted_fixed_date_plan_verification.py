"""Independent, nonauthorizing verification of a closed fixed-date plan.

The only inputs are the constructor-valid closed population and the exact
planner result/account. This checker establishes the Phase-B relation over
those inputs. Phase A is the trusted substrate: source/date closure, terminal
reasons, W2A copying, and opaque evidence preimages are assumed. A coherently
wrong closed assertion and matching product remains indistinguishable here.
Source interpretation belongs to the source/compiler owner; a source-to-terminal
checker requires a separately adjudicated Phase-A checker. A frozen slotted
carrier whose slot is deleted after closure is forced post-closure corruption
under the threat contract: the explicit typed field read raises AttributeError
and is not translated into a named malformed-shape finding.

Claim table (each obligation has exactly one basis)
=================================================
| Obligation | Exactly one basis |
| --- | --- |
| Closed population and complete account grammar | independently reconstructed here |
| Closed terminal precedence and denominator/crosswalk conservation | independently reconstructed here |
| Membership, fixed-date schedule and write regions over closed input and product | independently reconstructed here |
| Source-member order, waves, coverage and references | independently reconstructed here |
| Closed/relation/value/account roots and outer result | independently reconstructed here |
| Faithful source/date closure, W2A copying, reasons and opaque evidence preimages | assumed from trusted closure producer (phase A) |
| Correct interpretation of source | not established (source/compiler owner) |

No obligation in this interface has basis inherited from exact upstream check:
the named W2A check is not rerun or independently bound to its original input.
Agreement is exact closed-subject + product bound, nonauthorizing. A coherently
wrong closed assertion and matching product is indistinguishable here. The
wrapper is a report and grants no execution authority.

Relation grammar
================
The following finite language was specified before implementation. Canonical
wire encodings are shared primitives; the reason, prerequisite, precedence,
and date rules are literal transcriptions of the structural adjudication.
Producer decisions, methods, and executable tables are not checker inputs.

| Relation | Inputs | Obligation | Finite meaningful cases |
| SPECIES | closed/product carrier, primitive | exact admitted runtime type before comparison/projection; root/text/date/int domains | exact / wrong species or malformed; bool != int; enum species before .value; equal detached object valid |
| OBSERVATIONS | reason, proposition, observations | literal reason->proposition, exact four population / nine relation observations, unique and canonically sorted; EXTRA_FACT residual-only | all reasons; six terminal species; missing/extra/duplicate/cross-family; evidence alternates valid |
| PREREQUISITES | combined observations, positive crosswalk | eight iff not-evaluated prerequisites from structural ruling and rework14; occurrence-profile blocked iff W2A noncurrent AND order absent | blocked/not-evaluated; unblocked/evaluated valid; opposite two invalid; subject uses W2A current AND source available AND authority coherent; root uses first two |
| TERMINAL | population+relation reasons, supplied terminal | literal Invalid > Unavailable > Contradicted > History > Applicability > Included; all-success mandatory Included | six winners and competing nonwinning reasons; unknown terminal rejects |
| DATE | law-wide ISO date/None, date reason, terminal | six literal evaluated cells; absent+UNAVAILABLE or present+AGREES/DISAGREEMENT valid; other 3 invalid; Included additionally present+AGREES; wrong-species/not-evaluated reasons remain subject to prerequisites | six evaluated cells, two special reasons, Included condition; coherent alternate dates valid |
| CROSSWALK | binding counts, relations, rows, residuals | denominator equation and partition; positive (occurrence,action) bijection before map; unreadable-slot receipt multiplicity matches WRONG_BOUNDARY_SPECIES residual multiplicity for slot roots | positive/readable nonpositive/upstream/unreadable nonpositive/unreadable upstream; duplicates missing extras; independent wrong-species fact residuals allowed |
| ORDER | crosswalk order, Included order, identity, supplied order | Included equal positive-row order; numerical source order then occurrence ID then action root for tie; relation order canonical positive crosswalk order | independent mismatch rejects; paired 99 valid; equal-order tie valid; permuted closed relations valid; canonical product order mandatory |
| MEMBERSHIP | closed Included terminal, product members | exactly one member iff Included; exact pair/works/write region/source order; effective_date=population date | empty/single/multiple; nonincluded absent; cross-occurrence swaps reject even freshly rooted |
| WRITE_REGION | closed terminal section address, product member section address | exact admitted whole-section value equality; no target broadening | same value detached accepts; different section rejects; exact nonempty labels preserve admitted freedom |
| REFERENCES | occurrence ID, action root, member ref | member-ref v3 preimage has exactly pair and schema | detached equal accepts; input-subject root inclusion rejects; same-looking distinct identities conserved |
| EMPTY_ARMS | closed/account roots and status | literal count=0 event/migration/contribution roots; exact NOT_COMPUTED enum | exact empty valid; fresh count=1 root rejects; wrong enum species rejects |
| WAVES | ordered member refs, population date, product waves | zero iff empty; otherwise one wave exact ordered refs and singleton date | empty/single/multiple; wrong count/member/date rejects |
| COVERAGE | binding counts, six terminal counts, residuals, included members/wave | all 13 exact counters; count planned included membership even unavailable/contradicted outer with hidden candidate plan | empty/excluded, positive, mixed failures; coherent wrong census rejects |
| ROOTS | exact typed primitives and canonical projections | independently encode observation/terminal/relation/closed projections; membership sorted refs, serialization ordered refs, wave/value; relation account includes residuals; account includes all declared fields | stale each domain rejects; coherent wrong product also fails earlier semantic relation; opaque Phase-A evidence roots remain free |
| OUTER | terminals, population reason categories, residuals, result/account reason | contradiction wins population, then unavailable/invalid/residual; otherwise Produced; plan root None unless Produced | 3 exact classes; benign exclusion; empty population with invalid/unavailable population reason; residual forces unavailable |

Closed-field freedom
====================
- Binding three roots: independently free within digest domain; four counts:
  jointly free with partition, relations and crosswalk.
- Observation evidence root: independently free digest; reason: jointly free
  with proposition set, prerequisites, date and winner; proposition: derived.
- WholeSectionWriteRegion.address: independently free ordinary section value.
- All terminal occurrence/action pairs: jointly free with positive crosswalk
  pair and uniqueness. Included works, region, source-use evidence root:
  independently free in their domains. Included source order: jointly free
  with matching positive crosswalk order.
- Relation terminal: jointly free with all reasons and date; observations:
  jointly free with complete proposition set and prerequisite/winner/date
  tables; relation_root: derived.
- Crosswalk owner kind: jointly free with shape and binding partitions;
  positive refs: jointly free with terminal pair; positive order: jointly free
  with Included order when Included, independently free otherwise (None allowed
  for failed positive projection). Nonpositive input/owner/order: independently
  free root/root/nonnegative-int. Upstream input ref: independently free digest;
  owner/order: derived absence. Unreadable input ref: jointly free with residual
  witness, owner/order derived absence.
- Residual reason: jointly free with permitted residual kind/slot; EXTRA_FACT
  witness independently free; unreadable-slot witness jointly free with row;
  separate wrong-species-fact witness independently free.
- Closed closure_producer_id, profile_root, policy_root, three empty roots,
  two computation statuses, closed_input_root: derived. Binding/relations/
  population observations/crosswalk/residual collections: jointly free with
  above grammar, multiplicity retained. law-wide date jointly free with DATE
  relation (any exact alternate present date is free given compatible reasons).
  fact_population_root independently free opaque digest.
- Subject/date disagreements are independent evidence that may legitimately
  disagree with other observations; they select a terminal and are not repaired.
  Their evidence-root preimages are not validated here.

Binding sources: sol_adjudication_pro_gate_response_2026-09-05, merged
checker brief; sol_adjudication_w2b1_structural_2026-09-05, finite proposition
and terminal tables; sol_adjudication_pro_reexamination_2026-09-05, conditional
Phase-B guarantee; accepted pass-16 date/order corrections. These internal
references explain this bounded checker; they do not grant replay authority.
"""

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import TYPE_CHECKING, Never, TypeGuard, TypeVar

if TYPE_CHECKING:
    from lawvm.finland.effective_time_programme_consumption import (
        EffectiveTimeProgrammeConsumption,
    )

from lawvm.core.ir import LegalAddress
from lawvm.finland.actual_enacted_fixed_date_plan import (
    ContradictedFixedDateFact,
    ExcludedApplicability,
    ExcludedHistoryDomain,
    FinlandActualEnactedFixedDateClosureObservation,
    FinlandActualEnactedFixedDateClosureProposition,
    FinlandActualEnactedFixedDateClosureReason,
    FinlandActualEnactedFixedDateClosedInput,
    FinlandActualEnactedFixedDateClosureResidual,
    FinlandActualEnactedFixedDateOccurrenceRelation,
    FinlandActualEnactedFixedDatePlan,
    FinlandActualEnactedFixedDatePlanAccount,
    FinlandActualEnactedFixedDatePlanCoverage,
    FinlandActualEnactedFixedDatePlanMember,
    FinlandActualEnactedFixedDatePlanResultReason,
    FinlandActualEnactedFixedDateWave,
    FinlandActualEnactedFixedDateWholeSectionWriteRegion,
    FinlandActualEnactedFixedDateInputCrosswalkRow,
    FinlandActualEnactedFixedDateW2ABinding,
    FinlandPlanComputationStatus,
    FinlandPlanInputOwnerKind,
    IncludedFixedDateOccurrence,
    InvalidBoundaryInput,
    PlanContradicted,
    PlanUnavailable,
    Produced,
    UnavailableFixedDateFact,
)
from lawvm.substrate.canonical_json import CanonicalJsonError, JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash


CHECKER_ID = "lawvm.finland.actual_enacted_fixed_date_plan_independent_checker.v1"
CHECKER_BOUNDARY = "closed_input_and_fixed_date_plan_result.v1"
FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_CHECKER_ID = CHECKER_ID
FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_CHECKER_BOUNDARY = CHECKER_BOUNDARY

_RELATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.occurrence_relation.v4"
_CLOSED_DOMAIN = "fi.actual_enacted_fixed_date_plan.closed_input.v3"
_MEMBER_DOMAIN = "fi.actual_enacted_fixed_date_plan.member_ref.v3"
_MEMBERSHIP_DOMAIN = "fi.actual_enacted_fixed_date_plan.membership.v2"
_SERIALIZATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.serialization.v1"
_WAVE_DOMAIN = "fi.actual_enacted_fixed_date_plan.waves.v2"
_VALUE_DOMAIN = "fi.actual_enacted_fixed_date_plan.value.v2"
_ACCOUNT_DOMAIN = "fi.actual_enacted_fixed_date_plan.account.v3"
_EVENT_DOMAIN = "fi.actual_enacted_fixed_date_plan.events.v2"
_MIGRATION_DOMAIN = "fi.actual_enacted_fixed_date_plan.migrations.v2"
_CONTRIBUTION_DOMAIN = "fi.actual_enacted_fixed_date_plan.contributions.v2"
_PROFILE_ID = "lawvm.fi.actual_enacted_fixed_date_plan.v1"
_PRODUCER_ID = "lawvm.finland.actual_enacted_fixed_date_plan_producer.v2"


def _is_exact(value: object, *species: type) -> bool:
    """Admit exact runtime species without invoking supplied equality or hashing."""
    return any(type(value) is candidate for candidate in species)


def _is_produced(value: Produced | PlanUnavailable | PlanContradicted) -> TypeGuard[Produced]:
    """Static narrowing only; the runtime decision is the identity predicate.

    A positive result states exactly what ``_is_exact`` proves: the runtime
    species is ``Produced`` itself. It establishes no semantic validity.
    """
    return _is_exact(value, Produced)


def _is_included_terminal(
    value: IncludedFixedDateOccurrence
    | ExcludedHistoryDomain
    | ExcludedApplicability
    | UnavailableFixedDateFact
    | ContradictedFixedDateFact
    | InvalidBoundaryInput,
) -> TypeGuard[IncludedFixedDateOccurrence]:
    """Static narrowing only; the runtime decision is the identity predicate."""
    return _is_exact(value, IncludedFixedDateOccurrence)


class FinlandActualEnactedFixedDatePlanDisagreementCode(Enum):
    PRODUCT_SPECIES = "product_species"
    MALFORMED_PRIMITIVE = "malformed_primitive"
    SUBJECT = "subject"
    OBSERVATIONS = "observations"
    TERMINAL = "terminal"
    CROSSWALK = "crosswalk"
    MEMBERSHIP = "membership"
    DATE = "date"
    WRITE_REGION = "write_region"
    ORDER = "order"
    REFERENCES = "references"
    EMPTY_ARMS = "empty_arms"
    WAVES = "waves"
    COVERAGE = "coverage"
    ROOTS = "roots"
    OUTER = "outer"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanVerificationDisagreement:
    code: FinlandActualEnactedFixedDatePlanDisagreementCode
    path: str
    detail: str
    checker_id: str = CHECKER_ID


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandActualEnactedFixedDatePlanVerificationAgreement:
    """Conditional nonauthorizing guarantee for this exact closed subject.

    Independently establishes closed/product grammar, precedence, membership,
    order, roots, coverage, and outer result.  It assumes Phase-A source/date
    closure, W2A copying, reasons, and opaque evidence preimages, and does not
    establish correct interpretation of source.  It cannot be serialized as a
    capability and must not route or install a plan.
    """

    checker_id: str
    boundary: str
    closed_input_root: str
    plan_value_root: str | None
    account_root: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCheckedActualEnactedFixedDatePlan:
    """Nonauthorizing exact-subject report; not an execution capability.

    | Obligation | Exactly one basis |
    | --- | --- |
    | Closed population and complete account grammar | independently reconstructed here |
    | Closed terminal precedence and denominator/crosswalk conservation | independently reconstructed here |
    | Membership, fixed-date schedule and write regions over closed input and product | independently reconstructed here |
    | Source-member order, waves, coverage and references | independently reconstructed here |
    | Closed/relation/value/account roots and outer result | independently reconstructed here |
    | Faithful source/date closure, W2A copying, reasons and opaque evidence preimages | assumed from trusted closure producer (phase A) |
    | Correct interpretation of source | not established (source/compiler owner) |

    No obligation in this interface has basis inherited from exact upstream check:
    the named W2A check is not rerun or independently bound to its original input.
    Agreement is exact closed-subject + product bound, nonauthorizing. A coherently
    wrong closed assertion and matching product is indistinguishable here. The
    wrapper is a report and grants no execution authority.
    """

    closed_input: FinlandActualEnactedFixedDateClosedInput
    product: Produced | PlanUnavailable | PlanContradicted
    agreement: FinlandActualEnactedFixedDatePlanVerificationAgreement
    # Programme receipt recorded by the process planner. It is not an input
    # of the closed-input, account, or agreement roots.
    programme_consumption: "EffectiveTimeProgrammeConsumption | None" = None

    def __post_init__(self) -> None:
        if (
            not _is_exact(self.closed_input, FinlandActualEnactedFixedDateClosedInput)
            or not _is_exact(self.product, Produced, PlanUnavailable, PlanContradicted)
            or not _is_exact(self.agreement, FinlandActualEnactedFixedDatePlanVerificationAgreement)
        ):
            raise TypeError("checked report requires exact closed/result/agreement species")
        product = self.product
        account = product.account
        if not _is_exact(account, FinlandActualEnactedFixedDatePlanAccount):
            raise TypeError("checked report requires exact account species")
        if _is_produced(product):
            if not _is_exact(product.plan, FinlandActualEnactedFixedDatePlan):
                raise TypeError("checked report requires exact plan species")
        closed_input_root = _root(
            self.closed_input.closed_input_root, "checked_report.closed_input.closed_input_root", True
        )
        account_closed_input_root = _root(
            account.closed_input_root, "checked_report.product.account.closed_input_root", True
        )
        account_root = _root(account.account_root, "checked_report.product.account.account_root", True)
        account_plan_root = (
            None
            if account.plan_value_root is None
            else _root(account.plan_value_root, "checked_report.product.account.plan_value_root", True)
        )
        plan_value_root = None
        if _is_produced(product):
            plan_value_root = _root(
                product.plan.plan_value_root, "checked_report.product.plan.plan_value_root", True
            )
        elif account_plan_root is not None:
            raise ValueError("checked report plan root does not match its result")
        _text(self.agreement.checker_id, "checked_report.agreement.checker_id", True)
        _text(self.agreement.boundary, "checked_report.agreement.boundary", True)
        _root(self.agreement.closed_input_root, "checked_report.agreement.closed_input_root", True)
        _root(self.agreement.account_root, "checked_report.agreement.account_root", True)
        if self.agreement.plan_value_root is not None:
            _root(self.agreement.plan_value_root, "checked_report.agreement.plan_value_root", True)
        if (
            self.agreement.checker_id != CHECKER_ID
            or self.agreement.boundary != CHECKER_BOUNDARY
            or self.agreement.closed_input_root != closed_input_root
            or self.agreement.closed_input_root != account_closed_input_root
            or self.agreement.account_root != account_root
        ):
            raise ValueError("checked report subject does not match its agreement")
        if self.agreement.plan_value_root != account_plan_root:
            raise ValueError("checked report plan root does not match its result")
        if self.agreement.plan_value_root != plan_value_root:
            raise ValueError("checked report plan root does not match its result")
        if self.programme_consumption is not None:
            from lawvm.finland.effective_time_programme_consumption import (
                EffectiveTimeProgrammeConsumption,
            )

            if type(self.programme_consumption) is not EffectiveTimeProgrammeConsumption:
                raise TypeError(
                    "checked report programme consumption has the wrong species"
                )
        if self.programme_consumption is not product.programme_consumption:
            raise ValueError(
                "checked report programme does not join the product programme"
            )


class FinlandActualEnactedFixedDatePlanVerificationInvariantError(RuntimeError):
    """The supposedly closed input is corrupt, rather than merely disagreeing."""


class _ProductFailure(ValueError):
    def __init__(self, code: FinlandActualEnactedFixedDatePlanDisagreementCode, path: str, detail: str) -> None:
        self.code, self.path, self.detail = code, path, detail
        super().__init__(f"{code.value}:{path}:{detail}")


_T = TypeVar("_T")


class _ClosedFailure(FinlandActualEnactedFixedDatePlanVerificationInvariantError):
    pass


@dataclass(frozen=True, slots=True)
class _CheckedObservation:
    proposition: FinlandActualEnactedFixedDateClosureProposition
    reason: FinlandActualEnactedFixedDateClosureReason
    evidence_root: str

    def projection(self) -> dict[str, str]:
        return {
            "proposition": self.proposition.value,
            "reason_code": self.reason.value,
            "evidence_commitment_root": self.evidence_root,
        }


@dataclass(frozen=True, slots=True)
class _CheckedRow:
    input_ref: str
    owner_kind: FinlandPlanInputOwnerKind
    owner_ref: str | None
    source_member_order: int | None

    def projection(self) -> dict[str, str | int | None]:
        return {
            "input_ref": self.input_ref,
            "owner_kind": self.owner_kind.value,
            "owner_ref": self.owner_ref,
            "source_member_order": self.source_member_order,
        }


@dataclass(frozen=True, slots=True)
class _CheckedResidual:
    reason: FinlandActualEnactedFixedDateClosureReason
    witness_root: str

    def projection(self) -> dict[str, str]:
        return {"reason_code": self.reason.value, "witness_commitment_root": self.witness_root}


@dataclass(frozen=True, slots=True)
class _SectionRegion:
    address: LegalAddress

    def projection(self) -> dict[str, JsonValue]:
        segment = self.address.path[0]
        return {"root": None, "path": [[segment[0], segment[1]]], "ordinals": [], "special": None}


@dataclass(frozen=True, slots=True)
class _IncludedTerminalFields:
    affecting_work_id: str
    affected_work_id: str
    write_region: _SectionRegion
    source_member_order: int
    source_use_evidence_root: str


TerminalType = (
    type[IncludedFixedDateOccurrence]
    | type[ExcludedHistoryDomain]
    | type[ExcludedApplicability]
    | type[UnavailableFixedDateFact]
    | type[ContradictedFixedDateFact]
    | type[InvalidBoundaryInput]
)


@dataclass(frozen=True, slots=True)
class _CheckedTerminal:
    occurrence_id: str
    action_root: str
    terminal_type: TerminalType
    included: _IncludedTerminalFields | None

    def projection(self) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {
            "terminal": _terminal_label(self.terminal_type),
            "occurrence_id": self.occurrence_id,
            "replace_action_root": self.action_root,
        }
        if self.included is not None:
            out.update(
                {
                    "affecting_work_id": self.included.affecting_work_id,
                    "affected_work_id": self.included.affected_work_id,
                    "write_region": self.included.write_region.projection(),
                    "source_member_order": self.included.source_member_order,
                    "source_use_evidence_root": self.included.source_use_evidence_root,
                }
            )
        return out


@dataclass(frozen=True, slots=True)
class _CheckedRelation:
    identity: tuple[str, str]
    terminal: _CheckedTerminal
    observations: tuple[_CheckedObservation, ...]
    relation_root: str


@dataclass(frozen=True, slots=True)
class _Binding:
    checked_population_root: str
    successful_population_root: str
    account_root: str
    input_member_total: int
    positive_terminal_total: int
    non_positive_terminal_total: int
    upstream_residual_terminal_total: int

    def projection(self) -> dict[str, str | int]:
        return {
            "checked_population_root": self.checked_population_root,
            "successful_population_root": self.successful_population_root,
            "account_root": self.account_root,
            "input_member_total": self.input_member_total,
            "positive_terminal_total": self.positive_terminal_total,
            "non_positive_terminal_total": self.non_positive_terminal_total,
            "upstream_residual_terminal_total": self.upstream_residual_terminal_total,
        }


@dataclass(frozen=True, slots=True)
class _ClosedFacts:
    binding: _Binding
    law_date: str | None
    population: tuple[_CheckedObservation, ...]
    relations: tuple[_CheckedRelation, ...]
    crosswalk: tuple[_CheckedRow, ...]
    residuals: tuple[_CheckedResidual, ...]
    profile_root: str
    policy_root: str
    closed_input_root: str
    event_root: str
    migration_root: str
    contribution_root: str


@dataclass(frozen=True, slots=True)
class _ExpectedMember:
    member_ref: str
    occurrence_id: str
    action_root: str
    affecting_work_id: str
    affected_work_id: str
    write_region: _SectionRegion
    source_member_order: int
    effective_date: str

    def projection(self) -> dict[str, JsonValue]:
        return {
            "member_ref": self.member_ref,
            "occurrence_id": self.occurrence_id,
            "replace_action_root": self.action_root,
            "affecting_work_id": self.affecting_work_id,
            "affected_work_id": self.affected_work_id,
            "write_region": self.write_region.projection(),
            "source_member_order": self.source_member_order,
            "effective_date": self.effective_date,
        }


@dataclass(frozen=True, slots=True)
class _ExpectedWave:
    member_refs: tuple[str, ...]
    effective_date: str

    def projection(self) -> dict[str, JsonValue]:
        return {"member_refs": list(self.member_refs), "effective_dates": [self.effective_date]}


@dataclass(frozen=True, slots=True)
class _ExpectedCoverage:
    w2a_input_member_total: int
    w2a_positive_total: int
    w2a_non_positive_total: int
    w2a_upstream_residual_total: int
    included_total: int
    history_excluded_total: int
    applicability_excluded_total: int
    unavailable_total: int
    contradicted_total: int
    invalid_total: int
    closure_residual_total: int
    planned_member_total: int
    wave_total: int

    def projection(self) -> dict[str, JsonValue]:
        return {
            "w2a_input_member_total": self.w2a_input_member_total,
            "w2a_positive_total": self.w2a_positive_total,
            "w2a_non_positive_total": self.w2a_non_positive_total,
            "w2a_upstream_residual_total": self.w2a_upstream_residual_total,
            "included_total": self.included_total,
            "history_excluded_total": self.history_excluded_total,
            "applicability_excluded_total": self.applicability_excluded_total,
            "unavailable_total": self.unavailable_total,
            "contradicted_total": self.contradicted_total,
            "invalid_total": self.invalid_total,
            "closure_residual_total": self.closure_residual_total,
            "planned_member_total": self.planned_member_total,
            "wave_total": self.wave_total,
        }


@dataclass(frozen=True, slots=True, order=True)
class _RowSortKey:
    owner_rank: int
    missing_order: int
    order_width: int
    order_text: str
    input_ref: str
    owner_ref: str | None


@dataclass(frozen=True, slots=True, order=True)
class _MemberOrderKey:
    source_member_order: int
    occurrence_id: str
    action_root: str


def _member_order_key(item: _CheckedRelation) -> _MemberOrderKey:
    included = item.terminal.included
    if included is None:
        raise _ClosedFailure("included relation lacks source-member order")
    return _MemberOrderKey(included.source_member_order, item.identity[0], item.identity[1])


@dataclass(frozen=True, slots=True)
class _ExpectedProduct:
    members: tuple[_ExpectedMember, ...]
    membership_root: str
    serialization_root: str
    waves: tuple[_ExpectedWave, ...]
    wave_root: str
    plan_value_root: str
    reason: FinlandActualEnactedFixedDatePlanResultReason
    coverage: _ExpectedCoverage
    canonical: tuple[_CheckedRelation, ...]
    relation_roots: tuple[str, ...]
    relation_account_root: str
    plan_root: str | None
    account_root: str
    profile_root: str
    policy_root: str
    crosswalk: tuple[_CheckedRow, ...]
    residuals: tuple[_CheckedResidual, ...]
    event_root: str
    migration_root: str
    contribution_root: str
    closed_input_root: str


def _bad(code: FinlandActualEnactedFixedDatePlanDisagreementCode, path: str, detail: str) -> Never:
    raise _ProductFailure(code, path, detail)


def _closed(path: str, detail: str) -> Never:
    raise _ClosedFailure(f"{path}:{detail}")


def _root(value: str, path: str, product: bool) -> str:
    if (
        not _is_exact(value, str)
        or len(value) != 71
        or not value.startswith("sha256:")
        or any(c not in "0123456789abcdef" for c in value[7:])
    ):
        if product:
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.MALFORMED_PRIMITIVE,
                path,
                "expected lowercase sha256 digest",
            )
        _closed(path, "expected lowercase sha256 digest")
    return value


def _canonical_primitive(
    value: str | int,
    path: str,
    product: bool,
    code: FinlandActualEnactedFixedDatePlanDisagreementCode =
    FinlandActualEnactedFixedDatePlanDisagreementCode.MALFORMED_PRIMITIVE,
) -> None:
    """Admit primitive encodability before a canonical projection can consume it."""
    try:
        canonical_json_bytes(value)
    except CanonicalJsonError:
        _fail_or_closed(product, code, path, "value is not canonical JSON")


def _text(value: str, path: str, product: bool, maximum: int = 400) -> str:
    if not _is_exact(value, str) or not value or value != value.strip() or len(value) > maximum:
        if product:
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.MALFORMED_PRIMITIVE,
                path,
                "expected bounded nonblank text",
            )
        _closed(path, "expected bounded nonblank text")
    _canonical_primitive(value, path, product)
    return value


def _integer(value: int, path: str, product: bool) -> int:
    if not _is_exact(value, int) or value < 0:
        if product:
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.MALFORMED_PRIMITIVE,
                path,
                "expected nonnegative integer",
            )
        _closed(path, "expected nonnegative integer")
    _canonical_primitive(value, path, product)
    return value


def _date(value: str, path: str, product: bool) -> str:
    text = _text(value, path, product, 10)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.MALFORMED_PRIMITIVE, path, "expected ISO date")
        _closed(path, "expected ISO date")
    if parsed.isoformat() != text:
        if product:
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.MALFORMED_PRIMITIVE,
                path,
                "expected canonical ISO date",
            )
        _closed(path, "expected canonical ISO date")
    return text


def _tuple(value: tuple[_T, ...], path: str, product: bool) -> tuple[_T, ...]:
    if not _is_exact(value, tuple):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES, path, "expected exact tuple")
        _closed(path, "expected exact tuple")
    return value


_POPULATION = {
    "w2a_checked_binding",
    "selected_plan_profile",
    "selected_policy",
    "claimed_fact_population_root",
}
_RELATIONS = {
    "source_availability",
    "source_domain_admission",
    "occurrence_profile_admission",
    "qualification_disposition",
    "fixed_authority_coherence",
    "subject_agreement",
    "source_use_root_agreement",
    "law_wide_date_agreement",
    "fact_multiplicity_join",
}
_NOT_EVALUATED_REASON_BY_PROPOSITION = {
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABILITY_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: FinlandActualEnactedFixedDateClosureReason.SOURCE_DOMAIN_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: FinlandActualEnactedFixedDateClosureReason.OCCURRENCE_PROFILE_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SUBJECT_AGREEMENT_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.SOURCE_USE_ROOT_NOT_EVALUATED,
    FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_DATE_NOT_EVALUATED,
}
_NOT_EVALUATED_REASONS = frozenset(_NOT_EVALUATED_REASON_BY_PROPOSITION.values())
_SUCCESS = {
    "w2a_binding_current",
    "source_available",
    "source_domain_admitted",
    "occurrence_profile_admitted",
    "plan_profile_admitted",
    "policy_admitted",
    "qualification_fixed_date",
    "fixed_authority_coherent",
    "subjects_agree",
    "source_evidence_agrees",
    "law_wide_fixed_date_agrees",
    "fact_exact",
    "fact_population_current",
}


class _TerminalCategory(Enum):
    INVALID = "invalid"
    UNAVAILABLE = "unavailable"
    CONTRADICTED = "contradicted"
    HISTORY = "history"
    APPLICABILITY = "applicability"
    RESIDUAL = "residual"


_CATEGORIES = {
    **{
        x: _TerminalCategory.INVALID
        for x in (
            "stale_w2a_binding",
            "stale_fact_population_root",
            "duplicate_fact",
            "source_evidence_disagreement",
            "qualification_evidence_mismatch",
            "fixed_authority_evidence_mismatch",
            "wrong_boundary_species",
            "source_availability_wrong_boundary_species",
            "source_domain_wrong_boundary_species",
            "occurrence_profile_wrong_boundary_species",
            "plan_profile_wrong_boundary_species",
            "policy_wrong_boundary_species",
            "qualification_wrong_boundary_species",
            "fixed_authority_wrong_boundary_species",
            "law_wide_date_wrong_boundary_species",
            "fact_join_wrong_boundary_species",
            "fact_population_wrong_boundary_species",
        )
    },
    **{
        x: _TerminalCategory.UNAVAILABLE
        for x in (
            "missing_fact",
            "source_projection_absent",
            "source_record_absent",
            "source_witness_blocked",
            "policy_unavailable",
            "qualification_absent",
            "qualification_unresolved",
            "fixed_authority_absent",
            "law_wide_fixed_date_unavailable",
        )
    },
    "source_subject_disagreement": _TerminalCategory.CONTRADICTED,
    "law_wide_fixed_date_disagreement": _TerminalCategory.CONTRADICTED,
    **{
        x: _TerminalCategory.HISTORY
        for x in (
            "plan_profile_excluded",
            "source_domain_excluded",
            "occurrence_profile_excluded",
            "temporal_family_excluded",
        )
    },
    "policy_excluded": _TerminalCategory.APPLICABILITY,
    "extra_fact": _TerminalCategory.RESIDUAL,
}
_TERMINALS = {
    _TerminalCategory.INVALID: InvalidBoundaryInput,
    _TerminalCategory.UNAVAILABLE: UnavailableFixedDateFact,
    _TerminalCategory.CONTRADICTED: ContradictedFixedDateFact,
    _TerminalCategory.HISTORY: ExcludedHistoryDomain,
    _TerminalCategory.APPLICABILITY: ExcludedApplicability,
}


def _terminal_label(terminal_type: TerminalType) -> str:
    if terminal_type is IncludedFixedDateOccurrence:
        return "included_fixed_date_occurrence"
    if terminal_type is ExcludedHistoryDomain:
        return "excluded_history_domain"
    if terminal_type is ExcludedApplicability:
        return "excluded_applicability"
    if terminal_type is UnavailableFixedDateFact:
        return "unavailable_fixed_date_fact"
    if terminal_type is ContradictedFixedDateFact:
        return "contradicted_fixed_date_fact"
    if terminal_type is InvalidBoundaryInput:
        return "invalid_boundary_input"
    raise _ClosedFailure("unknown terminal species")


def _observation(obs: FinlandActualEnactedFixedDateClosureObservation, path: str, product: bool) -> _CheckedObservation:
    if not _is_exact(obs, FinlandActualEnactedFixedDateClosureObservation):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS, path, "wrong observation species")
        _closed(path, "wrong observation species")
    if (
        not _is_exact(obs.proposition, FinlandActualEnactedFixedDateClosureProposition)
        or not _is_exact(obs.reason_code, FinlandActualEnactedFixedDateClosureReason)
    ):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS, path, "wrong enum species")
        _closed(path, "wrong enum species")
    if not any(member is obs.proposition for member in FinlandActualEnactedFixedDateClosureProposition) or not any(
        member is obs.reason_code for member in FinlandActualEnactedFixedDateClosureReason
    ):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS, path, "unknown enum member")
        _closed(path, "unknown enum member")
    return _CheckedObservation(
        obs.proposition,
        obs.reason_code,
        _root(obs.evidence_commitment_root, f"{path}.evidence_commitment_root", product),
    )


def _address(region: FinlandActualEnactedFixedDateWholeSectionWriteRegion, path: str, product: bool) -> _SectionRegion:
    if not _is_exact(region, FinlandActualEnactedFixedDateWholeSectionWriteRegion):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.WRITE_REGION, path, "wrong write-region species")
        _closed(path, "wrong write-region species")
    address = region.address
    if (
        not _is_exact(address, LegalAddress)
        or not _is_exact(address.path, tuple)
        or len(address.path) != 1
        or not _is_exact(address.ordinals, tuple)
        or address.ordinals
        or address.root is not None
        or address.special is not None
    ):
        if product:
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.WRITE_REGION, path, "not an ordinary section address"
            )
        _closed(path, "not an ordinary section address")
    segment = address.path[0]
    if (
        not _is_exact(segment, tuple)
        or len(segment) != 2
        or not _is_exact(segment[0], str)
        or not _is_exact(segment[1], str)
        or segment[0] != "section"
        or not segment[1]
    ):
        if product:
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.WRITE_REGION, path, "not an ordinary section address"
            )
        _closed(path, "not an ordinary section address")
    _canonical_primitive(
        segment[1], f"{path}.address.path[0][1]", product,
        FinlandActualEnactedFixedDatePlanDisagreementCode.WRITE_REGION,
    )
    return _SectionRegion(address)


def _terminal_fields(
    terminal: IncludedFixedDateOccurrence
    | ExcludedHistoryDomain
    | ExcludedApplicability
    | UnavailableFixedDateFact
    | ContradictedFixedDateFact
    | InvalidBoundaryInput,
    path: str,
    product: bool,
) -> _CheckedTerminal:
    allowed = (
        IncludedFixedDateOccurrence,
        ExcludedHistoryDomain,
        ExcludedApplicability,
        UnavailableFixedDateFact,
        ContradictedFixedDateFact,
        InvalidBoundaryInput,
    )
    if not _is_exact(terminal, *allowed):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.TERMINAL, path, "wrong terminal species")
        _closed(path, "wrong terminal species")
    terminal_type = next(candidate for candidate in allowed if _is_exact(terminal, candidate))
    occurrence = _root(terminal.occurrence_id, f"{path}.occurrence_id", product)
    action = _root(terminal.replace_action_root, f"{path}.replace_action_root", product)
    included: _IncludedTerminalFields | None = None
    if _is_included_terminal(terminal):
        included = _IncludedTerminalFields(
            _text(terminal.affecting_work_id, f"{path}.affecting_work_id", product),
            _text(terminal.affected_work_id, f"{path}.affected_work_id", product),
            _address(terminal.write_region, f"{path}.write_region", product),
            _integer(terminal.source_member_order, f"{path}.source_member_order", product),
            _root(terminal.source_use_evidence_root, f"{path}.source_use_evidence_root", product),
        )
    return _CheckedTerminal(occurrence, action, terminal_type, included)


def _crosswalk_row(row: FinlandActualEnactedFixedDateInputCrosswalkRow, path: str, product: bool) -> _CheckedRow:
    if not _is_exact(row, FinlandActualEnactedFixedDateInputCrosswalkRow):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path, "wrong crosswalk-row species")
        _closed(path, "wrong crosswalk-row species")
    if not _is_exact(row.owner_kind, FinlandPlanInputOwnerKind):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path, "wrong owner enum species")
        _closed(path, "wrong owner enum species")
    if not any(member is row.owner_kind for member in FinlandPlanInputOwnerKind):
        _fail_or_closed(
            product, FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path, "unknown owner enum member"
        )
    input_ref = _root(row.input_ref, f"{path}.input_ref", product)
    owner_ref = None if row.owner_ref is None else _root(row.owner_ref, f"{path}.owner_ref", product)
    source_member_order = (
        None
        if row.source_member_order is None
        else _integer(row.source_member_order, f"{path}.source_member_order", product)
    )
    if row.owner_kind is FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER and (
        owner_ref is None or source_member_order is None
    ):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path, "owned row lacks identity/order")
        _closed(path, "owned row lacks identity/order")
    if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE and owner_ref is None:
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path, "positive row lacks action identity")
        _closed(path, "positive row lacks action identity")
    if row.owner_kind in {
        FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL,
        FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
        FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
    } and (row.owner_ref is not None or row.source_member_order is not None):
        if product:
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path, "receipt row invents identity/order"
            )
        _closed(path, "receipt row invents identity/order")
    return _CheckedRow(input_ref, row.owner_kind, owner_ref, source_member_order)


def _row_sort(row: _CheckedRow) -> _RowSortKey:
    ranks = {
        "positive_occurrence": 0,
        "non_positive_member": 1,
        "unreadable_non_positive_member_slot": 2,
        "upstream_residual": 3,
        "unreadable_upstream_residual_slot": 4,
    }
    order = row.source_member_order
    text = "" if order is None else str(order)
    return _RowSortKey(
        ranks[row.owner_kind.value], 1 if order is None else 0, len(text), text, row.input_ref, row.owner_ref
    )


def _residual(residual: FinlandActualEnactedFixedDateClosureResidual, path: str, product: bool) -> _CheckedResidual:
    if not _is_exact(residual, FinlandActualEnactedFixedDateClosureResidual):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path, "wrong residual species")
        _closed(path, "wrong residual species")
    if (
        not _is_exact(residual.reason_code, FinlandActualEnactedFixedDateClosureReason)
        or not any(member is residual.reason_code for member in FinlandActualEnactedFixedDateClosureReason)
        or residual.reason_code.value not in {"extra_fact", "wrong_boundary_species"}
    ):
        if product:
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK, path, "invalid residual reason")
        _closed(path, "invalid residual reason")
    return _CheckedResidual(
        residual.reason_code, _root(residual.witness_commitment_root, f"{path}.witness_commitment_root", product)
    )


_OBS_ALLOWED = {
    "w2a_checked_binding": {"w2a_binding_current", "stale_w2a_binding", "wrong_boundary_species"},
    "source_availability": {
        "source_available",
        "source_projection_absent",
        "source_record_absent",
        "source_witness_blocked",
        "source_availability_wrong_boundary_species",
        "source_availability_not_evaluated",
    },
    "source_domain_admission": {
        "source_domain_admitted",
        "source_domain_excluded",
        "source_domain_wrong_boundary_species",
        "source_domain_not_evaluated",
    },
    "occurrence_profile_admission": {
        "occurrence_profile_admitted",
        "occurrence_profile_excluded",
        "occurrence_profile_wrong_boundary_species",
        "occurrence_profile_not_evaluated",
    },
    "selected_plan_profile": {"plan_profile_admitted", "plan_profile_excluded", "plan_profile_wrong_boundary_species"},
    "selected_policy": {"policy_admitted", "policy_excluded", "policy_unavailable", "policy_wrong_boundary_species"},
    "qualification_disposition": {
        "qualification_fixed_date",
        "qualification_absent",
        "qualification_unresolved",
        "temporal_family_excluded",
        "qualification_wrong_boundary_species",
        "qualification_evidence_mismatch",
        "qualification_not_evaluated",
    },
    "fixed_authority_coherence": {
        "fixed_authority_coherent",
        "fixed_authority_absent",
        "fixed_authority_wrong_boundary_species",
        "fixed_authority_evidence_mismatch",
        "fixed_authority_not_evaluated",
    },
    "subject_agreement": {"subjects_agree", "source_subject_disagreement", "subject_agreement_not_evaluated"},
    "source_use_root_agreement": {
        "source_evidence_agrees",
        "source_evidence_disagreement",
        "source_use_root_not_evaluated",
    },
    "law_wide_date_agreement": {
        "law_wide_fixed_date_agrees",
        "law_wide_fixed_date_unavailable",
        "law_wide_fixed_date_disagreement",
        "law_wide_date_wrong_boundary_species",
        "law_wide_date_not_evaluated",
    },
    "fact_multiplicity_join": {
        "fact_exact",
        "missing_fact",
        "duplicate_fact",
        "extra_fact",
        "fact_join_wrong_boundary_species",
    },
    "claimed_fact_population_root": {
        "fact_population_current",
        "stale_fact_population_root",
        "fact_population_wrong_boundary_species",
    },
}


def _fail_or_closed(
    product: bool, code: FinlandActualEnactedFixedDatePlanDisagreementCode, path: str, detail: str
) -> None:
    if product:
        _bad(code, path, detail)
    _closed(path, detail)


def _check_observations(
    items: tuple[FinlandActualEnactedFixedDateClosureObservation, ...], expected: set[str], path: str, product: bool
) -> tuple[_CheckedObservation, ...]:
    values = _tuple(items, path, product)
    out = tuple(_observation(item, f"{path}[{index}]", product) for index, item in enumerate(values))
    propositions = [item.proposition.value for item in out]
    if set(propositions) != expected or len(propositions) != len(expected) or propositions != sorted(propositions):
        _fail_or_closed(
            product,
            FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS,
            path,
            "observation proposition set/order is not canonical",
        )
    for item in out:
        if item.reason is FinlandActualEnactedFixedDateClosureReason.EXTRA_FACT:
            _fail_or_closed(
                product,
                FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS,
                f"{path}.{item.proposition.value}",
                "extra-fact is residual-only",
            )
        if item.proposition.value not in _OBS_ALLOWED or item.reason.value not in _OBS_ALLOWED[item.proposition.value]:
            _fail_or_closed(
                product,
                FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS,
                f"{path}.{item.proposition.value}",
                "reason is not admitted for proposition",
            )
    return out


def _terminal_expected(reasons: tuple[FinlandActualEnactedFixedDateClosureReason, ...]) -> TerminalType:
    categories: set[_TerminalCategory] = set()
    for reason_member in reasons:
        reason = reason_member.value
        if reason in _CATEGORIES:
            categories.add(_CATEGORIES[reason])
        elif reason in _SUCCESS or reason_member in _NOT_EVALUATED_REASONS:
            continue
        else:
            raise _ClosedFailure(f"unknown terminal reason:{reason}")
    for category in (
        _TerminalCategory.INVALID,
        _TerminalCategory.UNAVAILABLE,
        _TerminalCategory.CONTRADICTED,
        _TerminalCategory.HISTORY,
        _TerminalCategory.APPLICABILITY,
    ):
        if category in categories:
            return _TERMINALS[category]
    if all(reason in _SUCCESS for reason in (member.value for member in reasons)):
        return IncludedFixedDateOccurrence
    raise _ClosedFailure("terminal reasons have no admitted precedence category")


def _validate_date(
    law_date: str | None,
    date_reason: FinlandActualEnactedFixedDateClosureReason,
    terminal_type: TerminalType,
    product: bool,
) -> None:
    present = law_date is not None
    if law_date is not None:
        _date(law_date, "closed_input.law_wide_effective_date" if not product else "product.plan_date", product)
    if date_reason is FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_UNAVAILABLE:
        valid = not present
    elif date_reason in {
        FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES,
        FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_DISAGREEMENT,
    }:
        valid = present
    else:
        valid = True  # not-evaluated and wrong-species remain governed by prerequisites
    if not valid:
        _fail_or_closed(
            product,
            FinlandActualEnactedFixedDatePlanDisagreementCode.DATE,
            "law_wide_effective_date",
            "date presence disagrees with evaluated reason",
        )
    if terminal_type is IncludedFixedDateOccurrence and (
        not present or date_reason is not FinlandActualEnactedFixedDateClosureReason.LAW_WIDE_FIXED_DATE_AGREES
    ):
        _fail_or_closed(
            product,
            FinlandActualEnactedFixedDatePlanDisagreementCode.DATE,
            "law_wide_effective_date",
            "included occurrence requires agreeing present date",
        )


def _reason_for(
    observations: tuple[_CheckedObservation, ...],
    proposition: FinlandActualEnactedFixedDateClosureProposition,
) -> FinlandActualEnactedFixedDateClosureReason:
    for item in observations:
        if item.proposition is proposition:
            return item.reason
    raise _ClosedFailure(f"missing observation:{proposition.value}")


def _validate_prerequisites(
    observations: tuple[_CheckedObservation, ...], source_order: int | None, product: bool, path: str
) -> None:
    current = (
        _reason_for(observations, FinlandActualEnactedFixedDateClosureProposition.W2A_CHECKED_BINDING)
        is FinlandActualEnactedFixedDateClosureReason.W2A_BINDING_CURRENT
    )
    exact = (
        _reason_for(observations, FinlandActualEnactedFixedDateClosureProposition.FACT_MULTIPLICITY_JOIN)
        is FinlandActualEnactedFixedDateClosureReason.FACT_EXACT
    )
    available = (
        _reason_for(observations, FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY)
        is FinlandActualEnactedFixedDateClosureReason.SOURCE_AVAILABLE
    )
    qualification = (
        _reason_for(observations, FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION)
        is FinlandActualEnactedFixedDateClosureReason.QUALIFICATION_FIXED_DATE
    )
    authority = (
        _reason_for(observations, FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE)
        is FinlandActualEnactedFixedDateClosureReason.FIXED_AUTHORITY_COHERENT
    )
    blocked = {
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_AVAILABILITY: not exact,
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_DOMAIN_ADMISSION: not available,
        FinlandActualEnactedFixedDateClosureProposition.OCCURRENCE_PROFILE_ADMISSION: (
            not current and source_order is None
        ),
        FinlandActualEnactedFixedDateClosureProposition.QUALIFICATION_DISPOSITION: not exact,
        FinlandActualEnactedFixedDateClosureProposition.FIXED_AUTHORITY_COHERENCE: not qualification,
        FinlandActualEnactedFixedDateClosureProposition.SUBJECT_AGREEMENT: not (current and available and authority),
        FinlandActualEnactedFixedDateClosureProposition.SOURCE_USE_ROOT_AGREEMENT: not (current and available),
        FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT: not authority,
    }
    for proposition, expected_block in blocked.items():
        if (
            _reason_for(observations, proposition) is _NOT_EVALUATED_REASON_BY_PROPOSITION[proposition]
        ) != expected_block:
            _fail_or_closed(
                product,
                FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS,
                f"{path}.{proposition.value}",
                "not-evaluated reason disagrees with prerequisites",
            )


def _check_binding(binding: FinlandActualEnactedFixedDateW2ABinding, path: str, product: bool) -> _Binding:
    if not _is_exact(binding, FinlandActualEnactedFixedDateW2ABinding):
        _fail_or_closed(
            product, FinlandActualEnactedFixedDatePlanDisagreementCode.SUBJECT, path, "wrong W2A binding species"
        )
    result = _Binding(
        _root(binding.checked_population_root, f"{path}.checked_population_root", product),
        _root(binding.successful_population_root, f"{path}.successful_population_root", product),
        _root(binding.account_root, f"{path}.account_root", product),
        _integer(binding.input_member_total, f"{path}.input_member_total", product),
        _integer(binding.positive_terminal_total, f"{path}.positive_terminal_total", product),
        _integer(binding.non_positive_terminal_total, f"{path}.non_positive_terminal_total", product),
        _integer(binding.upstream_residual_terminal_total, f"{path}.upstream_residual_terminal_total", product),
    )
    if result.input_member_total != result.positive_terminal_total + result.non_positive_terminal_total:
        _fail_or_closed(
            product,
            FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK,
            path,
            "W2A denominator is not conserved",
        )
    return result


def _member_ref(occurrence_id: str, action_root: str) -> str:
    return leaf_hash(
        _MEMBER_DOMAIN,
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_member_ref.v3",
            "occurrence_id": occurrence_id,
            "replace_action_root": action_root,
        },
    )


def _empty(domain: str, schema: str) -> str:
    return leaf_hash(domain, {"schema": schema, "count": 0})


def _validate_closed(value: FinlandActualEnactedFixedDateClosedInput) -> _ClosedFacts:
    if not _is_exact(value, FinlandActualEnactedFixedDateClosedInput):
        raise FinlandActualEnactedFixedDatePlanVerificationInvariantError(
            "closed_input:checker requires exact closed input"
        )
    binding = _check_binding(value.w2a_binding, "closed_input.w2a_binding", False)
    law_date = value.law_wide_effective_date
    if law_date is not None:
        _date(law_date, "closed_input.law_wide_effective_date", False)
    _root(value.fact_population_root, "closed_input.fact_population_root", False)
    _root(value.event_population_root, "closed_input.event_population_root", False)
    _root(value.migration_population_root, "closed_input.migration_population_root", False)
    _root(value.committed_contribution_population_root, "closed_input.committed_contribution_population_root", False)
    population = _check_observations(
        value.population_observations, _POPULATION, "closed_input.population_observations", False
    )
    relations = _tuple(value.relations, "closed_input.relations", False)
    crosswalk_objects = _tuple(value.input_crosswalk, "closed_input.input_crosswalk", False)
    residual_objects = _tuple(value.residuals, "closed_input.residuals", False)
    crosswalk = tuple(
        _crosswalk_row(item, f"closed_input.input_crosswalk[{index}]", False)
        for index, item in enumerate(crosswalk_objects)
    )
    residuals = tuple(
        _residual(item, f"closed_input.residuals[{index}]", False) for index, item in enumerate(residual_objects)
    )
    if crosswalk != tuple(sorted(crosswalk, key=_row_sort)):
        _closed("closed_input.input_crosswalk", "crosswalk is not canonical")
    owner_counts = {kind: sum(row.owner_kind is kind for row in crosswalk) for kind in FinlandPlanInputOwnerKind}
    if (
        len(crosswalk) != binding.input_member_total + binding.upstream_residual_terminal_total
        or owner_counts[FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE] != binding.positive_terminal_total
        or owner_counts[FinlandPlanInputOwnerKind.NON_POSITIVE_MEMBER]
        + owner_counts[FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT]
        != binding.non_positive_terminal_total
        or owner_counts[FinlandPlanInputOwnerKind.UPSTREAM_RESIDUAL]
        + owner_counts[FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT]
        != binding.upstream_residual_terminal_total
    ):
        _closed("closed_input.input_crosswalk", "crosswalk denominator is not conserved")
    positive_rows = tuple(row for row in crosswalk if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE)
    positive_ids = tuple((row.input_ref, row.owner_ref) for row in positive_rows)
    if (
        len(set(positive_ids)) != len(positive_ids)
        or len(relations) != binding.positive_terminal_total
        or len(positive_ids) != len(relations)
    ):
        _closed("closed_input.relations", "positive relations are not a unique denominator")
    relation_projections: list[dict[str, JsonValue]] = []
    relation_data: list[_CheckedRelation] = []
    for index, relation in enumerate(relations):
        if not _is_exact(relation, FinlandActualEnactedFixedDateOccurrenceRelation):
            _closed(f"closed_input.relations[{index}]", "wrong relation species")
        checked_terminal = _terminal_fields(relation.terminal, f"closed_input.relations[{index}].terminal", False)
        terminal_id = checked_terminal.occurrence_id
        terminal_action = checked_terminal.action_root
        if (terminal_id, terminal_action) not in positive_ids:
            _closed(f"closed_input.relations[{index}]", "relation has no positive crosswalk owner")
        observations = _check_observations(
            relation.observations, _RELATIONS, f"closed_input.relations[{index}].observations", False
        )
        all_obs = population + observations
        _validate_prerequisites(
            all_obs,
            next(
                row.source_member_order
                for row in positive_rows
                if (row.input_ref, row.owner_ref) == (terminal_id, terminal_action)
            ),
            False,
            f"closed_input.relations[{index}]",
        )
        expected_type = _terminal_expected(tuple(item.reason for item in all_obs))
        if not _is_exact(relation.terminal, expected_type):
            _closed(f"closed_input.relations[{index}].terminal", "terminal precedence disagrees with observations")
        _validate_date(
            law_date,
            _reason_for(all_obs, FinlandActualEnactedFixedDateClosureProposition.LAW_WIDE_DATE_AGREEMENT),
            expected_type,
            False,
        )
        relation_root = _root(relation.relation_root, f"closed_input.relations[{index}].relation_root", False)
        relation_projection = {
            "schema": "lawvm.fi.actual_enacted_fixed_date_occurrence_relation.v4",
            "terminal": checked_terminal.projection(),
            "observations": [item.projection() for item in observations],
        }
        if leaf_hash(_RELATION_DOMAIN, relation_projection) != relation_root:
            _closed(f"closed_input.relations[{index}].relation_root", "relation root does not bind fields")
        if _is_exact(relation.terminal, IncludedFixedDateOccurrence):
            row = next(
                item for item in positive_rows if (item.input_ref, item.owner_ref) == (terminal_id, terminal_action)
            )
            if (
                checked_terminal.included is None
                or row.source_member_order != checked_terminal.included.source_member_order
            ):
                _closed(f"closed_input.relations[{index}]", "included source order disagrees with crosswalk")
        relation_projections.append({**relation_projection, "relation_root": relation_root})
        relation_data.append(
            _CheckedRelation((terminal_id, terminal_action), checked_terminal, observations, relation_root)
        )
    if set(positive_ids) != {item.identity for item in relation_data}:
        _closed("closed_input.relations", "positive crosswalk and relations are not a bijection")
    relation_projections = [
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_occurrence_relation.v4",
            "terminal": next(item for item in relation_data if item.identity == identity).terminal.projection(),
            "observations": [
                item.projection()
                for item in next(item for item in relation_data if item.identity == identity).observations
            ],
            "relation_root": next(item for item in relation_data if item.identity == identity).relation_root,
        }
        for identity in positive_ids
    ]
    wrong_receipts = [
        row.input_ref
        for row in crosswalk
        if row.owner_kind
        in {
            FinlandPlanInputOwnerKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
            FinlandPlanInputOwnerKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
        }
    ]
    wrong_residual_roots = [
        item.witness_root
        for item in residuals
        if item.reason is FinlandActualEnactedFixedDateClosureReason.WRONG_BOUNDARY_SPECIES
    ]
    if any(wrong_receipts.count(root) != wrong_residual_roots.count(root) for root in set(wrong_receipts)):
        _closed("closed_input.residuals", "unreadable slot receipts lack matching residual multiplicity")
    # Derived closed fields and their empty arms are part of the subject.
    _text(value.closure_producer_id, "closed_input.closure_producer_id", False)
    _root(value.profile_root, "closed_input.profile_root", False)
    _root(value.policy_root, "closed_input.policy_root", False)
    _root(value.closed_input_root, "closed_input.closed_input_root", False)
    if (
        value.closure_producer_id != "lawvm.finland.actual_enacted_fixed_date_closure.v3"
        or not _is_exact(value.whole_work_programme, FinlandPlanComputationStatus)
        or value.whole_work_programme is not FinlandPlanComputationStatus.NOT_COMPUTED
        or not _is_exact(value.base_origin, FinlandPlanComputationStatus)
        or value.base_origin is not FinlandPlanComputationStatus.NOT_COMPUTED
    ):
        _closed("closed_input", "derived closure/status fields are invalid")
    profile_root = next(
        item.evidence_root
        for item in population
        if item.proposition is FinlandActualEnactedFixedDateClosureProposition.SELECTED_PLAN_PROFILE
    )
    policy_root = next(
        item.evidence_root
        for item in population
        if item.proposition is FinlandActualEnactedFixedDateClosureProposition.SELECTED_POLICY
    )
    if value.profile_root != profile_root or value.policy_root != policy_root:
        _closed("closed_input", "profile/policy roots disagree with population observations")
    expected_event = _empty(_EVENT_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_events.v2")
    expected_migration = _empty(_MIGRATION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_migrations.v2")
    expected_contribution = _empty(_CONTRIBUTION_DOMAIN, "lawvm.fi.actual_enacted_fixed_date_contributions.v2")
    if (
        value.event_population_root != expected_event
        or value.migration_population_root != expected_migration
        or value.committed_contribution_population_root != expected_contribution
    ):
        _closed("closed_input", "empty accounting arms disagree")
    closed_projection = {
        "schema": "lawvm.fi.actual_enacted_fixed_date_closed_input.v3",
        "closure_producer_id": value.closure_producer_id,
        "w2a_binding": binding.projection(),
        "profile_root": profile_root,
        "policy_root": policy_root,
        "law_wide_effective_date": law_date,
        "fact_population_root": value.fact_population_root,
        "population_observations": [item.projection() for item in population],
        "relations": relation_projections,
        "input_crosswalk": [item.projection() for item in crosswalk],
        "residuals": [item.projection() for item in residuals],
        "event_population_root": expected_event,
        "migration_population_root": expected_migration,
        "committed_contribution_population_root": expected_contribution,
        "whole_work_programme": value.whole_work_programme.value,
        "base_origin": value.base_origin.value,
    }
    if leaf_hash(_CLOSED_DOMAIN, closed_projection) != value.closed_input_root:
        _closed("closed_input.closed_input_root", "closed root does not bind fields")
    return _ClosedFacts(
        binding=binding,
        law_date=law_date,
        population=population,
        relations=tuple(relation_data),
        crosswalk=crosswalk,
        residuals=residuals,
        profile_root=profile_root,
        policy_root=policy_root,
        closed_input_root=value.closed_input_root,
        event_root=expected_event,
        migration_root=expected_migration,
        contribution_root=expected_contribution,
    )


def _equal(actual: _T, expected: _T, code: FinlandActualEnactedFixedDatePlanDisagreementCode, path: str) -> None:
    if actual != expected:
        _bad(code, path, "supplied value differs from independently reconstructed value")


def _membership_roots(members: tuple[_ExpectedMember, ...]) -> tuple[str, str]:
    refs = tuple(item.member_ref for item in members)
    return (
        leaf_hash(
            _MEMBERSHIP_DOMAIN,
            {"schema": "lawvm.fi.actual_enacted_fixed_date_membership.v2", "member_refs": sorted(refs)},
        ),
        leaf_hash(
            _SERIALIZATION_DOMAIN,
            {"schema": "lawvm.fi.actual_enacted_fixed_date_serialization.v1", "member_refs": list(refs)},
        ),
    )


def _wave_roots(
    members: tuple[_ExpectedMember, ...], effective_date: str | None
) -> tuple[tuple[_ExpectedWave, ...], str]:
    if not members:
        waves: tuple[_ExpectedWave, ...] = ()
    elif effective_date is None:
        raise _ClosedFailure("included membership has no effective date")
    else:
        waves = (_ExpectedWave(tuple(item.member_ref for item in members), effective_date),)
    return waves, leaf_hash(
        _WAVE_DOMAIN,
        {"schema": "lawvm.fi.actual_enacted_fixed_date_waves.v2", "waves": [item.projection() for item in waves]},
    )


def _outer_reason(
    terminal_types: tuple[TerminalType, ...],
    population: tuple[_CheckedObservation, ...],
    residuals: tuple[_CheckedResidual, ...],
) -> FinlandActualEnactedFixedDatePlanResultReason:
    if ContradictedFixedDateFact in terminal_types or any(
        item.reason.value in {"source_subject_disagreement", "law_wide_fixed_date_disagreement"} for item in population
    ):
        return FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED
    unavailable_or_invalid = {
        "missing_fact",
        "source_projection_absent",
        "source_record_absent",
        "source_witness_blocked",
        "policy_unavailable",
        "qualification_absent",
        "qualification_unresolved",
        "fixed_authority_absent",
        "law_wide_fixed_date_unavailable",
        "stale_w2a_binding",
        "stale_fact_population_root",
        "duplicate_fact",
        "source_evidence_disagreement",
        "qualification_evidence_mismatch",
        "fixed_authority_evidence_mismatch",
        "wrong_boundary_species",
        "source_availability_wrong_boundary_species",
        "source_domain_wrong_boundary_species",
        "occurrence_profile_wrong_boundary_species",
        "plan_profile_wrong_boundary_species",
        "policy_wrong_boundary_species",
        "qualification_wrong_boundary_species",
        "fixed_authority_wrong_boundary_species",
        "law_wide_date_wrong_boundary_species",
        "fact_join_wrong_boundary_species",
        "fact_population_wrong_boundary_species",
    }
    if (
        UnavailableFixedDateFact in terminal_types
        or InvalidBoundaryInput in terminal_types
        or any(item.reason.value in unavailable_or_invalid for item in population)
        or residuals
    ):
        return FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE
    return FinlandActualEnactedFixedDatePlanResultReason.PRODUCED


def _coverage_from_closed(
    closed: _ClosedFacts,
    terminal_types: tuple[TerminalType, ...],
    member_total: int,
    wave_total: int,
) -> _ExpectedCoverage:
    return _ExpectedCoverage(
        w2a_input_member_total=closed.binding.input_member_total,
        w2a_positive_total=closed.binding.positive_terminal_total,
        w2a_non_positive_total=closed.binding.non_positive_terminal_total,
        w2a_upstream_residual_total=closed.binding.upstream_residual_terminal_total,
        included_total=terminal_types.count(IncludedFixedDateOccurrence),
        history_excluded_total=terminal_types.count(ExcludedHistoryDomain),
        applicability_excluded_total=terminal_types.count(ExcludedApplicability),
        unavailable_total=terminal_types.count(UnavailableFixedDateFact),
        contradicted_total=terminal_types.count(ContradictedFixedDateFact),
        invalid_total=terminal_types.count(InvalidBoundaryInput),
        closure_residual_total=len(closed.residuals),
        planned_member_total=member_total,
        wave_total=wave_total,
    )


def _expected_product(closed: _ClosedFacts) -> _ExpectedProduct:
    by_identity = {item.identity: item for item in closed.relations}
    positive_rows = tuple(
        row for row in closed.crosswalk if row.owner_kind is FinlandPlanInputOwnerKind.POSITIVE_OCCURRENCE
    )
    canonical_items: list[_CheckedRelation] = []
    for row in positive_rows:
        if row.owner_ref is None:
            raise _ClosedFailure("positive row lacks action identity")
        canonical_items.append(by_identity[(row.input_ref, row.owner_ref)])
    canonical = tuple(canonical_items)
    included = [item for item in canonical if item.terminal.terminal_type is IncludedFixedDateOccurrence]
    included.sort(key=_member_order_key)
    members: list[_ExpectedMember] = []
    member_projections: list[dict[str, JsonValue]] = []
    law_date = closed.law_date
    for item in included:
        terminal = item.terminal.included
        if terminal is None:
            raise _ClosedFailure("included terminal lacks included fields")
        if law_date is None:
            raise _ClosedFailure("included terminal has no date")
        expected_member = _ExpectedMember(
            _member_ref(item.identity[0], item.identity[1]),
            item.identity[0],
            item.identity[1],
            terminal.affecting_work_id,
            terminal.affected_work_id,
            terminal.write_region,
            terminal.source_member_order,
            law_date,
        )
        members.append(expected_member)
        member_projections.append(expected_member.projection())
    membership_root, serialization_root = _membership_roots(tuple(members))
    waves, wave_root = _wave_roots(tuple(members), law_date)
    wave_projections = [wave.projection() for wave in waves]
    value_projection = {
        "schema": "lawvm.fi.actual_enacted_fixed_date_plan_value.v2",
        "profile_id": _PROFILE_ID,
        "profile_root": closed.profile_root,
        "policy_root": closed.policy_root,
        "members": member_projections,
        "membership_root": membership_root,
        "serialization_root": serialization_root,
        "waves": list(wave_projections),
        "wave_root": wave_root,
    }
    plan_value_root = leaf_hash(_VALUE_DOMAIN, value_projection)
    terminal_types = tuple(item.terminal.terminal_type for item in closed.relations)
    reason = _outer_reason(terminal_types, closed.population, closed.residuals)
    coverage = _coverage_from_closed(closed, terminal_types, len(members), len(wave_projections))
    relation_roots = tuple(item.relation_root for item in canonical)
    relation_account_root = leaf_hash(
        _RELATION_DOMAIN + ".population.v1",
        {
            "schema": "lawvm.fi.actual_enacted_fixed_date_relation_population.v1",
            "relation_roots": list(relation_roots),
            "residuals": [item.projection() for item in closed.residuals],
        },
    )
    plan_root = plan_value_root if reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED else None
    account_projection = {
        "schema": "lawvm.fi.actual_enacted_fixed_date_plan_account.v3",
        "producer_id": _PRODUCER_ID,
        "result_reason": reason.value,
        "closed_input_root": closed.closed_input_root,
        "relation_account_root": relation_account_root,
        "plan_value_root": plan_root,
        "coverage": coverage.projection(),
        "relation_roots": list(relation_roots),
        "input_crosswalk": [item.projection() for item in closed.crosswalk],
        "residuals": [item.projection() for item in closed.residuals],
        "event_population_root": closed.event_root,
        "migration_population_root": closed.migration_root,
        "committed_contribution_population_root": closed.contribution_root,
        "whole_work_programme": "not_computed",
        "base_origin": "not_computed",
    }
    return _ExpectedProduct(
        members=tuple(members),
        membership_root=membership_root,
        serialization_root=serialization_root,
        waves=waves,
        wave_root=wave_root,
        plan_value_root=plan_value_root,
        reason=reason,
        coverage=coverage,
        canonical=canonical,
        relation_roots=relation_roots,
        relation_account_root=relation_account_root,
        plan_root=plan_root,
        account_root=leaf_hash(_ACCOUNT_DOMAIN, account_projection),
        profile_root=closed.profile_root,
        policy_root=closed.policy_root,
        crosswalk=closed.crosswalk,
        residuals=closed.residuals,
        event_root=closed.event_root,
        migration_root=closed.migration_root,
        contribution_root=closed.contribution_root,
        closed_input_root=closed.closed_input_root,
    )


def _check_product_relation(
    relation: FinlandActualEnactedFixedDateOccurrenceRelation, expected: _CheckedRelation, path: str
) -> None:
    if not _is_exact(relation, FinlandActualEnactedFixedDateOccurrenceRelation):
        _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES, path, "wrong relation species")
    terminal = _terminal_fields(relation.terminal, f"{path}.terminal", True)
    if (
        terminal.terminal_type is not expected.terminal.terminal_type
        or (terminal.occurrence_id, terminal.action_root) != expected.identity
    ):
        _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.TERMINAL, path, "terminal differs from closed relation")
    observations = _check_observations(relation.observations, _RELATIONS, f"{path}.observations", True)
    if observations != expected.observations:
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.OBSERVATIONS,
            f"{path}.observations",
            "relation observations differ",
        )
    projection = {
        "schema": "lawvm.fi.actual_enacted_fixed_date_occurrence_relation.v4",
        "terminal": terminal.projection(),
        "observations": [item.projection() for item in observations],
    }
    _root(relation.relation_root, f"{path}.relation_root", True)
    if (
        leaf_hash(_RELATION_DOMAIN, projection) != relation.relation_root
        or relation.relation_root != expected.relation_root
    ):
        _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS, f"{path}.relation_root", "relation root differs")


def _check_product_plan(plan: FinlandActualEnactedFixedDatePlan, expected: _ExpectedProduct) -> None:
    _text(plan.profile_id, "product.plan.profile_id", True)
    _equal(
        plan.profile_id,
        _PROFILE_ID,
        FinlandActualEnactedFixedDatePlanDisagreementCode.SUBJECT,
        "product.plan.profile_id",
    )
    for root_name, root_value in (
        ("profile_root", plan.profile_root),
        ("policy_root", plan.policy_root),
        ("membership_root", plan.membership_root),
        ("serialization_root", plan.serialization_root),
        ("wave_root", plan.wave_root),
        ("plan_value_root", plan.plan_value_root),
    ):
        _root(root_value, f"product.plan.{root_name}", True)
    _equal(
        plan.profile_root,
        expected.profile_root,
        FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
        "product.plan.profile_root",
    )
    _equal(
        plan.policy_root,
        expected.policy_root,
        FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
        "product.plan.policy_root",
    )
    members = _tuple(plan.members, "product.plan.members", True)
    if len(members) != len(expected.members):
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.MEMBERSHIP,
            "product.plan.members",
            "member cardinality differs",
        )
    for index, (member, wanted) in enumerate(zip(members, expected.members, strict=True)):
        if not _is_exact(member, FinlandActualEnactedFixedDatePlanMember):
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES,
                f"product.plan.members[{index}]",
                "wrong member species",
            )
        _root(member.member_ref, f"product.plan.members[{index}].member_ref", True)
        _root(member.occurrence_id, f"product.plan.members[{index}].occurrence_id", True)
        _root(member.replace_action_root, f"product.plan.members[{index}].replace_action_root", True)
        _text(member.affecting_work_id, f"product.plan.members[{index}].affecting_work_id", True)
        _text(member.affected_work_id, f"product.plan.members[{index}].affected_work_id", True)
        actual_region = _address(member.write_region, f"product.plan.members[{index}].write_region", True)
        _integer(member.source_member_order, f"product.plan.members[{index}].source_member_order", True)
        _date(member.effective_date, f"product.plan.members[{index}].effective_date", True)
        _equal(
            member.member_ref,
            wanted.member_ref,
            FinlandActualEnactedFixedDatePlanDisagreementCode.REFERENCES,
            f"product.plan.members[{index}].member_ref",
        )
        _equal(
            member.occurrence_id,
            wanted.occurrence_id,
            FinlandActualEnactedFixedDatePlanDisagreementCode.MEMBERSHIP,
            f"product.plan.members[{index}].occurrence_id",
        )
        _equal(
            member.replace_action_root,
            wanted.action_root,
            FinlandActualEnactedFixedDatePlanDisagreementCode.MEMBERSHIP,
            f"product.plan.members[{index}].replace_action_root",
        )
        _equal(
            member.affecting_work_id,
            wanted.affecting_work_id,
            FinlandActualEnactedFixedDatePlanDisagreementCode.MEMBERSHIP,
            f"product.plan.members[{index}].affecting_work_id",
        )
        _equal(
            member.affected_work_id,
            wanted.affected_work_id,
            FinlandActualEnactedFixedDatePlanDisagreementCode.MEMBERSHIP,
            f"product.plan.members[{index}].affected_work_id",
        )
        _equal(
            actual_region,
            wanted.write_region,
            FinlandActualEnactedFixedDatePlanDisagreementCode.WRITE_REGION,
            f"product.plan.members[{index}].write_region",
        )
        _equal(
            member.source_member_order,
            wanted.source_member_order,
            FinlandActualEnactedFixedDatePlanDisagreementCode.MEMBERSHIP,
            f"product.plan.members[{index}].source_member_order",
        )
        _equal(
            member.effective_date,
            wanted.effective_date,
            FinlandActualEnactedFixedDatePlanDisagreementCode.DATE,
            f"product.plan.members[{index}].effective_date",
        )
    waves = _tuple(plan.waves, "product.plan.waves", True)
    if len(waves) != len(expected.waves):
        _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.WAVES, "product.plan.waves", "wave cardinality differs")
    for index, (wave, wanted) in enumerate(zip(waves, expected.waves, strict=True)):
        if not _is_exact(wave, FinlandActualEnactedFixedDateWave):
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES,
                f"product.plan.waves[{index}]",
                "wrong wave species",
            )
        refs = _tuple(wave.member_refs, f"product.plan.waves[{index}].member_refs", True)
        dates = _tuple(wave.effective_dates, f"product.plan.waves[{index}].effective_dates", True)
        for ref_index, ref in enumerate(refs):
            _root(ref, f"product.plan.waves[{index}].member_refs[{ref_index}]", True)
        for date_index, wave_date in enumerate(dates):
            _date(wave_date, f"product.plan.waves[{index}].effective_dates[{date_index}]", True)
        _equal(
            tuple(refs),
            wanted.member_refs,
            FinlandActualEnactedFixedDatePlanDisagreementCode.WAVES,
            f"product.plan.waves[{index}].member_refs",
        )
        _equal(
            tuple(dates),
            (wanted.effective_date,),
            FinlandActualEnactedFixedDatePlanDisagreementCode.WAVES,
            f"product.plan.waves[{index}].effective_dates",
        )
    _equal(
        plan.membership_root,
        expected.membership_root,
        FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
        "product.plan.membership_root",
    )
    _equal(
        plan.serialization_root,
        expected.serialization_root,
        FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
        "product.plan.serialization_root",
    )
    _equal(
        plan.wave_root,
        expected.wave_root,
        FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
        "product.plan.wave_root",
    )
    _equal(
        plan.plan_value_root,
        expected.plan_value_root,
        FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
        "product.plan.plan_value_root",
    )


def _checked_coverage(value: FinlandActualEnactedFixedDatePlanCoverage) -> _ExpectedCoverage:
    if not _is_exact(value, FinlandActualEnactedFixedDatePlanCoverage):
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES,
            "product.account.coverage",
            "wrong coverage species",
        )
    return _ExpectedCoverage(
        w2a_input_member_total=_integer(
            value.w2a_input_member_total, "product.account.coverage.w2a_input_member_total", True
        ),
        w2a_positive_total=_integer(value.w2a_positive_total, "product.account.coverage.w2a_positive_total", True),
        w2a_non_positive_total=_integer(
            value.w2a_non_positive_total, "product.account.coverage.w2a_non_positive_total", True
        ),
        w2a_upstream_residual_total=_integer(
            value.w2a_upstream_residual_total, "product.account.coverage.w2a_upstream_residual_total", True
        ),
        included_total=_integer(value.included_total, "product.account.coverage.included_total", True),
        history_excluded_total=_integer(
            value.history_excluded_total, "product.account.coverage.history_excluded_total", True
        ),
        applicability_excluded_total=_integer(
            value.applicability_excluded_total, "product.account.coverage.applicability_excluded_total", True
        ),
        unavailable_total=_integer(value.unavailable_total, "product.account.coverage.unavailable_total", True),
        contradicted_total=_integer(value.contradicted_total, "product.account.coverage.contradicted_total", True),
        invalid_total=_integer(value.invalid_total, "product.account.coverage.invalid_total", True),
        closure_residual_total=_integer(
            value.closure_residual_total, "product.account.coverage.closure_residual_total", True
        ),
        planned_member_total=_integer(
            value.planned_member_total, "product.account.coverage.planned_member_total", True
        ),
        wave_total=_integer(value.wave_total, "product.account.coverage.wave_total", True),
    )


def _check_product_account(account: FinlandActualEnactedFixedDatePlanAccount, expected: _ExpectedProduct) -> None:
    if not _is_exact(account.result_reason, FinlandActualEnactedFixedDatePlanResultReason) or not any(
        member is account.result_reason for member in FinlandActualEnactedFixedDatePlanResultReason
    ):
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES,
            "product.account.result_reason",
            "wrong reason enum species",
        )
    if account.result_reason is not expected.reason:
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.OUTER,
            "product.account.result_reason",
            "result reason differs",
        )
    _text(account.producer_id, "product.account.producer_id", True)
    _equal(
        account.producer_id,
        _PRODUCER_ID,
        FinlandActualEnactedFixedDatePlanDisagreementCode.SUBJECT,
        "product.account.producer_id",
    )
    for path, root in (
        ("closed_input_root", account.closed_input_root),
        ("relation_account_root", account.relation_account_root),
        ("event_population_root", account.event_population_root),
        ("migration_population_root", account.migration_population_root),
        ("committed_contribution_population_root", account.committed_contribution_population_root),
        ("account_root", account.account_root),
    ):
        _root(root, f"product.account.{path}", True)
    _equal(
        account.closed_input_root,
        expected.closed_input_root,
        FinlandActualEnactedFixedDatePlanDisagreementCode.SUBJECT,
        "product.account.closed_input_root",
    )
    if account.plan_value_root is not None:
        _root(account.plan_value_root, "product.account.plan_value_root", True)
    if account.plan_value_root != expected.plan_root:
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.OUTER,
            "product.account.plan_value_root",
            "plan root presence differs",
        )
    actual_coverage = _checked_coverage(account.coverage)
    _equal(
        actual_coverage.w2a_input_member_total,
        expected.coverage.w2a_input_member_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.w2a_input_member_total",
    )
    _equal(
        actual_coverage.w2a_positive_total,
        expected.coverage.w2a_positive_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.w2a_positive_total",
    )
    _equal(
        actual_coverage.w2a_non_positive_total,
        expected.coverage.w2a_non_positive_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.w2a_non_positive_total",
    )
    _equal(
        actual_coverage.w2a_upstream_residual_total,
        expected.coverage.w2a_upstream_residual_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.w2a_upstream_residual_total",
    )
    _equal(
        actual_coverage.included_total,
        expected.coverage.included_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.included_total",
    )
    _equal(
        actual_coverage.history_excluded_total,
        expected.coverage.history_excluded_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.history_excluded_total",
    )
    _equal(
        actual_coverage.applicability_excluded_total,
        expected.coverage.applicability_excluded_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.applicability_excluded_total",
    )
    _equal(
        actual_coverage.unavailable_total,
        expected.coverage.unavailable_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.unavailable_total",
    )
    _equal(
        actual_coverage.contradicted_total,
        expected.coverage.contradicted_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.contradicted_total",
    )
    _equal(
        actual_coverage.invalid_total,
        expected.coverage.invalid_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.invalid_total",
    )
    _equal(
        actual_coverage.closure_residual_total,
        expected.coverage.closure_residual_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.closure_residual_total",
    )
    _equal(
        actual_coverage.planned_member_total,
        expected.coverage.planned_member_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.planned_member_total",
    )
    _equal(
        actual_coverage.wave_total,
        expected.coverage.wave_total,
        FinlandActualEnactedFixedDatePlanDisagreementCode.COVERAGE,
        "product.account.coverage.wave_total",
    )
    relations = _tuple(account.relations, "product.account.relations", True)
    if len(relations) != len(expected.canonical):
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.ORDER,
            "product.account.relations",
            "relation cardinality differs",
        )
    for index, (relation, wanted) in enumerate(zip(relations, expected.canonical, strict=True)):
        _check_product_relation(relation, wanted, f"product.account.relations[{index}]")
    rows = _tuple(account.input_crosswalk, "product.account.input_crosswalk", True)
    actual_rows = tuple(
        _crosswalk_row(row, f"product.account.input_crosswalk[{index}]", True) for index, row in enumerate(rows)
    )
    _equal(
        actual_rows,
        expected.crosswalk,
        FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK,
        "product.account.input_crosswalk",
    )
    residuals = _tuple(account.residuals, "product.account.residuals", True)
    actual_residuals = tuple(
        _residual(item, f"product.account.residuals[{index}]", True) for index, item in enumerate(residuals)
    )
    _equal(
        actual_residuals,
        expected.residuals,
        FinlandActualEnactedFixedDatePlanDisagreementCode.CROSSWALK,
        "product.account.residuals",
    )
    if account.relation_account_root != expected.relation_account_root:
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
            "product.account.relation_account_root",
            "relation account root differs",
        )
    if (
        account.event_population_root != expected.event_root
        or account.migration_population_root != expected.migration_root
        or account.committed_contribution_population_root != expected.contribution_root
    ):
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS,
            "product.account",
            "empty accounting arm differs",
        )
    if (
        not _is_exact(account.whole_work_programme, FinlandPlanComputationStatus)
        or not any(member is account.whole_work_programme for member in FinlandPlanComputationStatus)
        or account.whole_work_programme is not FinlandPlanComputationStatus.NOT_COMPUTED
        or not _is_exact(account.base_origin, FinlandPlanComputationStatus)
        or not any(member is account.base_origin for member in FinlandPlanComputationStatus)
        or account.base_origin is not FinlandPlanComputationStatus.NOT_COMPUTED
    ):
        _bad(
            FinlandActualEnactedFixedDatePlanDisagreementCode.EMPTY_ARMS,
            "product.account",
            "computation status is not exact NOT_COMPUTED",
        )
    _equal(
        account.account_root,
        expected.account_root,
        FinlandActualEnactedFixedDatePlanDisagreementCode.ROOTS,
        "product.account.account_root",
    )


def verify_finland_actual_enacted_fixed_date_plan(
    *, closed_input: FinlandActualEnactedFixedDateClosedInput, product: Produced | PlanUnavailable | PlanContradicted
) -> FinlandActualEnactedFixedDatePlanVerificationAgreement | FinlandActualEnactedFixedDatePlanVerificationDisagreement:
    """Verify one closed subject and result; this function grants no authority."""
    closed = _validate_closed(closed_input)
    expected = _expected_product(closed)
    try:
        if not _is_exact(product, Produced, PlanUnavailable, PlanContradicted):
            _bad(FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES, "product", "wrong result species")
        account = product.account
        if not _is_exact(account, FinlandActualEnactedFixedDatePlanAccount):
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES,
                "product.account",
                "wrong account species",
            )
        if expected.reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED:
            if _is_produced(product):
                if not _is_exact(product.plan, FinlandActualEnactedFixedDatePlan):
                    _bad(
                        FinlandActualEnactedFixedDatePlanDisagreementCode.PRODUCT_SPECIES,
                        "product.plan",
                        "wrong plan species",
                    )
                _check_product_plan(product.plan, expected)
            else:
                _bad(
                    FinlandActualEnactedFixedDatePlanDisagreementCode.OUTER,
                    "product",
                    "produced subject has non-produced result",
                )
        _check_product_account(account, expected)
        if expected.reason is FinlandActualEnactedFixedDatePlanResultReason.PRODUCED:
            # The plan has already established the semantic membership/wave
            # predicates; account checks now establish its copied binding.
            pass
        elif _is_exact(product, Produced):
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.OUTER,
                "product",
                "unavailable subject has produced result",
            )
        elif (
            expected.reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_UNAVAILABLE
            and not _is_exact(product, PlanUnavailable)
        ):
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.OUTER,
                "product",
                "unavailable subject has wrong result",
            )
        elif (
            expected.reason is FinlandActualEnactedFixedDatePlanResultReason.CLOSED_INPUT_CONTRADICTED
            and not _is_exact(product, PlanContradicted)
        ):
            _bad(
                FinlandActualEnactedFixedDatePlanDisagreementCode.OUTER,
                "product",
                "contradicted subject has wrong result",
            )
    except _ProductFailure as failure:
        return FinlandActualEnactedFixedDatePlanVerificationDisagreement(
            code=failure.code, path=failure.path, detail=failure.detail
        )
    return FinlandActualEnactedFixedDatePlanVerificationAgreement(
        checker_id=CHECKER_ID,
        boundary=CHECKER_BOUNDARY,
        closed_input_root=closed.closed_input_root,
        plan_value_root=expected.plan_root,
        account_root=expected.account_root,
    )


__all__ = (
    "CHECKER_ID",
    "CHECKER_BOUNDARY",
    "FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_CHECKER_ID",
    "FINLAND_ACTUAL_ENACTED_FIXED_DATE_PLAN_CHECKER_BOUNDARY",
    "FinlandActualEnactedFixedDatePlanDisagreementCode",
    "FinlandActualEnactedFixedDatePlanVerificationAgreement",
    "FinlandActualEnactedFixedDatePlanVerificationDisagreement",
    "FinlandActualEnactedFixedDatePlanVerificationInvariantError",
    "FinlandCheckedActualEnactedFixedDatePlan",
    "verify_finland_actual_enacted_fixed_date_plan",
)
