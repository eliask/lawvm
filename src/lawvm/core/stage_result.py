"""Canonical core stage-result types — transitional StageResult waist carrier.

Program spine:  (the goal, the target
contract, the §LEDGER, the wave plan). Doctrine: ``pro_on_architectural_coherence.md``
§2 (the stage contract) and §7 (a SMALL set of typed waists, NOT one universal
object). This module is not yet a finished endgame keystone; claim identity and
typed value availability remain open (RES-CLOSE-1).

WHAT THIS MODULE IS
===================
The target contract every LawVM pipeline waist eventually converges to::

    StageResult[T] = (value, evidence, residuals, findings, coverage, authority)
    PartitionResult[T] = (accepted, rejected, pending, residuals, findings, coverage)  # filters

This module DEFINES that shape by COMPOSING the already-canonical building
blocks — it does NOT reinvent them and (Pro §7) it is NOT a universal ``Thing``.
Each composed type keeps its narrow job:

  * findings    -> :class:`lawvm.core.phase_result.Finding` (canonical, registry-checked)
  * evidence    -> :class:`lawvm.core.source_witness.SourceWitness` /
                   :class:`~lawvm.core.source_witness.DigestWitness` (typed witnesses)
  * authority   -> :class:`lawvm.core.execution_authorization.ExecutionAuthorization`
                   + :class:`lawvm.core.source_acquisition.SourceBundleAdmission`
  * filter lane -> :class:`lawvm.core.filter_result.FilterResult` /
                   :class:`~lawvm.core.filter_result.RejectedItem`

COVERAGE DEFAULTS (Wave A2 + B1 / Pro 2026-08-21e P0 §1)
=======================================================
Coverage defaults to :attr:`CoverageAssertionState.NOT_ASSERTED`, never an
anonymous clean zero. ``StageResult(value=...)`` therefore does **not** imply a
fully owned, totality-satisfied population. An
:attr:`CoverageAssertionState.ASSERTED_COMPLETE` claim requires a non-empty
``universe_identity`` **backed by** a non-empty ``universe_enumeration_root``
from :mod:`lawvm.core.universe_accounting` (declaration + enumeration receipt),
even when the member count is zero. Constructors that still pass a non-empty
``unit`` with ``totality_claimed=True`` promote through an explicit
producer-declared partition receipt — never an anonymous clean zero.

The neutral :class:`AuthoritySurface` remains non-authoritative by construction.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.filter_result import FilterResult, PendingItem, RejectedItem
from lawvm.core.phase_result import Finding
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.universe_accounting import (
    EnumerationTermination,
    UniverseEnumerationReceipt,
    producer_declared_partition_receipt,
    universe_member_set_identity,
)
from lawvm.substrate.canonical_json import JsonValue

__all__ = [
    "Residual",
    "EvidenceBundle",
    "CoverageAssertionState",
    "CoverageCertificate",
    "AuthoritySurface",
    "StageResult",
    "PartitionResult",
    "RejectedItem",
    "PendingItem",
    "NOT_ASSERTED_COVERAGE",
    "coverage_universe_identity",
    "asserted_complete_coverage",
    "asserted_partial_coverage",
    "blocked_coverage",
    "not_asserted_coverage",
]

# A typed witness — the narrow evidence-footing waists (Pro §7). Kept as a union
# of the existing witness types rather than a new base class, so witnesses keep
# their own validation. New witness kinds extend this alias as they land.
TypedWitness = SourceWitness | DigestWitness

def _require_non_empty_string(field_name: str, value: JsonValue) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    if not value.strip():
        raise ValueError(f"{field_name} must be non-empty")


def _optional_string(field_name: str, value: JsonValue) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    return value


def _optional_int(field_name: str, value: JsonValue) -> int | None:
    if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
        raise TypeError(f"{field_name} must be an integer or None")
    return value


def _require_bool(field_name: str, value: JsonValue) -> None:
    if not isinstance(value, bool):
        raise TypeError(f"{field_name} must be a boolean")


# ---------------------------------------------------------------------------
# Residual — the canonical typed unresolved/incomplete item.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Residual:
    """A typed unresolved/incomplete item a stage could not fully own.

    The canonical core ``Residual`` the waists converge on (Pro §7's ``Residual``
    waist). It is deliberately the GENERAL shape; the existing residual notions
    are its specializations and feed into it rather than being duplicated:

      * :class:`lawvm.core.filter_result.RejectedItem` — a filter's rejected lane
        (carries the rejected payload + reason + ``blocking``); a ``PartitionResult``
        keeps rejections in that typed form and may ALSO surface coarser
        ``Residual`` spans.
      * the FI per-family residual dataclasses (e.g.
        ``finland.legal_surface.sentence_parse.Residual``,
        ``definition_parse.Residual``, …) — char-span typed-residue records; they
        map onto this core ``Residual`` via ``kind``/``reason``/``scope`` +
        ``(source_unit_id, char_start, char_end)``.
      * the forest ``residual_span`` nodes / ``UnownedViolationToken`` —
        self-evidencing unowned spans; ``kind="unowned_violation"`` here.

    A ``Residual`` is NOT a finding (a finding is a registry-checked
    classification with a role); it is the "what was left unaccounted" half of
    total-accounting. ``blocking`` says whether its presence should forbid a clean
    claim (the §LEDGER's "incompleteness can block a clean claim" requirement).

    Attributes:
        kind:           Closed-vocabulary residual class (e.g. ``"out_of_scope"``,
                        ``"typed_residual"``, ``"unowned_violation"``,
                        ``"benign_uninterpreted"``). Required.
        reason:         Human-readable, self-evidencing reason. Required.
        scope:          What the residual is scoped to (statute/unit/family id, or
                        a phase name). May be empty for stage-global residue.
        source_unit_id: The source unit the span (if any) is into.
        char_start:     0-based inclusive offset into the unit body, or ``None``.
        char_end:       0-based exclusive offset, or ``None``.
        text:           Verbatim offending span text (self-evidencing), if any.
        blocking:       Whether this residual forbids a clean claim. Default True
                        — unowned residue is blocking unless explicitly benign.
    """

    kind: str
    reason: str
    scope: str = ""
    source_unit_id: str = ""
    char_start: int | None = None
    char_end: int | None = None
    text: str = ""
    blocking: bool = True

    def __post_init__(self) -> None:
        _require_non_empty_string("Residual.kind", self.kind)
        _require_non_empty_string("Residual.reason", self.reason)
        object.__setattr__(self, 'scope',
            _optional_string("Residual.scope", self.scope),
        )
        object.__setattr__(self, 'source_unit_id',
            _optional_string("Residual.source_unit_id", self.source_unit_id),
        )
        object.__setattr__(self, 'text',
            _optional_string("Residual.text", self.text),
        )
        _optional_int("Residual.char_start", self.char_start)
        _optional_int("Residual.char_end", self.char_end)
        if self.char_start is not None and self.char_start < 0:
            raise ValueError("Residual.char_start must be non-negative")
        if self.char_end is not None and self.char_end < 0:
            raise ValueError("Residual.char_end must be non-negative")
        if (
            self.char_start is not None
            and self.char_end is not None
            and self.char_end < self.char_start
        ):
            raise ValueError(
                "Residual.char_end must be >= Residual.char_start"
            )
        _require_bool("Residual.blocking", self.blocking)


# ---------------------------------------------------------------------------
# EvidenceBundle — a typed bundle of witnesses (NOT authority).
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, match_args=False)
class EvidenceBundle:
    """A typed bundle of source/digest witnesses backing a stage's output.

    Composes the existing witness types (:class:`SourceWitness`,
    :class:`DigestWitness`) — it does not reinvent them. "Evidence is not
    authority" (Pro §8): an ``EvidenceBundle`` NEVER carries replay authority. The
    default is empty (a stage may have produced its value without footing it on a
    persisted source witness).

    Attributes:
        witnesses: The typed witnesses (any mix of SourceWitness/DigestWitness).
    """

    witnesses: tuple[TypedWitness, ...] = ()

    def __post_init__(self) -> None:
        witnesses = tuple(self.witnesses)
        for witness in witnesses:
            if not isinstance(witness, (SourceWitness, DigestWitness)):
                raise ValueError(
                    "EvidenceBundle.witnesses must contain SourceWitness/DigestWitness records"
                )
        object.__setattr__(self, "witnesses", witnesses)

    @property
    def is_empty(self) -> bool:
        return not self.witnesses


#: The identity (empty) evidence bundle — total-accounting "no witness footing".
EMPTY_EVIDENCE: EvidenceBundle = EvidenceBundle()


# ---------------------------------------------------------------------------
# CoverageCertificate — the canonical typed coverage account.
# ---------------------------------------------------------------------------


class CoverageAssertionState(StrEnum):
    """Whether a coverage account asserts completeness over a named universe.

    ``NOT_ASSERTED`` is the default: anonymous zeros do not authorize a clean
    claim. ``ASSERTED_COMPLETE`` requires a non-empty
    :attr:`CoverageCertificate.universe_identity` backed by a non-empty
    :attr:`CoverageCertificate.universe_enumeration_root` (declaration +
    enumeration receipt), even when the member count is zero.
    """

    NOT_ASSERTED = "not_asserted"
    ASSERTED_COMPLETE = "asserted_complete"
    ASSERTED_PARTIAL = "asserted_partial"
    BLOCKED = "blocked"


def coverage_universe_identity(
    member_ids: Sequence[str],
    *,
    population_kind: str,
) -> str:
    """Commit a population's member set into a non-empty universe identity.

    Delegates to :func:`lawvm.core.universe_accounting.universe_member_set_identity`
    so coverage and enumeration receipts share one member-set domain.
    """
    return universe_member_set_identity(member_ids, population_kind=population_kind)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CoverageCertificate:
    """A typed coverage account: owned/benign/residual/violation + assertion state.

    Anonymous all-zero certificates default to ``NOT_ASSERTED`` and are never
    ``is_clean``. A non-empty ``unit`` with ``totality_claimed=True`` and no
    enumeration root is promoted through an explicit producer-declared partition
    receipt so ``ASSERTED_COMPLETE`` is never anonymous.

    ``is_clean`` is residual-free total accounting, not reliance-grade population
    closure. Producer-declared receipts satisfy accounting predicates only;
    :attr:`is_reliance_grade_coverage` stays false for that policy.
    """

    unit: str = ""
    total: int = 0
    owned: int = 0
    benign: int = 0
    residual: int = 0
    violation: int = 0
    totality_claimed: bool = True
    assertion_state: CoverageAssertionState = CoverageAssertionState.NOT_ASSERTED
    universe_identity: str = ""
    universe_enumeration_root: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "unit", _optional_string("CoverageCertificate.unit", self.unit))
        for field_name, value in (
            ("total", self.total),
            ("owned", self.owned),
            ("benign", self.benign),
            ("residual", self.residual),
            ("violation", self.violation),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(
                    f"CoverageCertificate.{field_name} must be a non-negative int"
                )
        if not isinstance(self.totality_claimed, bool):
            raise ValueError("CoverageCertificate.totality_claimed must be a boolean")
        if not isinstance(self.assertion_state, CoverageAssertionState):
            raise ValueError(
                "CoverageCertificate.assertion_state must be a CoverageAssertionState"
            )
        object.__setattr__(
            self,
            "universe_identity",
            _optional_string(
                "CoverageCertificate.universe_identity", self.universe_identity
            ),
        )
        object.__setattr__(
            self,
            "universe_enumeration_root",
            _optional_string(
                "CoverageCertificate.universe_enumeration_root",
                self.universe_enumeration_root,
            ),
        )

        # Anonymous default: never claim totality while unasserted.
        if (
            self.assertion_state is CoverageAssertionState.NOT_ASSERTED
            and not self.unit.strip()
            and not self.universe_identity.strip()
            and not self.universe_enumeration_root.strip()
        ):
            if self.totality_claimed:
                object.__setattr__(self, "totality_claimed", False)
        elif (
            self.assertion_state is CoverageAssertionState.NOT_ASSERTED
            and self.totality_claimed
            and self.unit.strip()
            and not self.universe_enumeration_root.strip()
        ):
            # Named legacy partition → explicit producer-declared receipt.
            receipt = producer_declared_partition_receipt(self.unit.strip())
            object.__setattr__(self, "universe_identity", receipt.universe_identity)
            object.__setattr__(
                self, "universe_enumeration_root", receipt.receipt_root
            )
            object.__setattr__(
                self, "assertion_state", CoverageAssertionState.ASSERTED_COMPLETE
            )

        if (
            self.assertion_state is CoverageAssertionState.ASSERTED_COMPLETE
            and not self.universe_identity.strip()
        ):
            raise ValueError(
                "CoverageCertificate.ASSERTED_COMPLETE requires a non-empty "
                "universe_identity (even when total is zero)"
            )
        if (
            self.assertion_state is CoverageAssertionState.ASSERTED_COMPLETE
            and not self.universe_enumeration_root.strip()
        ):
            raise ValueError(
                "CoverageCertificate.ASSERTED_COMPLETE requires a non-empty "
                "universe_enumeration_root backed by a universe declaration/receipt"
            )
        if (
            self.assertion_state is CoverageAssertionState.NOT_ASSERTED
            and self.totality_claimed
        ):
            raise ValueError(
                "CoverageCertificate cannot claim totality while assertion_state "
                "is NOT_ASSERTED"
            )

    @property
    def partition_total(self) -> int:
        return self.owned + self.benign + self.residual + self.violation

    def is_partition(self) -> bool:
        """The four classes sum to ``total`` (no leak) — the totality check."""
        return self.totality_claimed and self.partition_total == self.total

    @property
    def is_no_violation_partition(self) -> bool:
        """Asserted partition with no violation; residuals may still remain.

        Total-accounting only. Do not treat as residual-free or reliance-grade.
        """
        return (
            self.assertion_state is CoverageAssertionState.ASSERTED_COMPLETE
            and self.is_partition()
            and self.violation == 0
        )

    @property
    def is_clean(self) -> bool:
        """Residual-free asserted partition with no violation signal.

        Still not reliance-grade when enumeration is producer-declared; see
        :attr:`is_reliance_grade_coverage`.
        """
        return self.is_no_violation_partition and self.residual == 0

    @property
    def is_producer_declared_enumeration(self) -> bool:
        """True when the enumeration root matches a producer-declared unit receipt."""
        unit = self.unit.strip()
        root = self.universe_enumeration_root.strip()
        if not unit or not root:
            return False
        return producer_declared_partition_receipt(unit).receipt_root == root

    @property
    def is_reliance_grade_coverage(self) -> bool:
        """Residual-free coverage under a non-producer-declared enumeration."""
        return self.is_clean and not self.is_producer_declared_enumeration


def not_asserted_coverage(
    *,
    unit: str = "",
    total: int = 0,
    owned: int = 0,
    benign: int = 0,
    residual: int = 0,
    violation: int = 0,
    universe_identity: str = "",
    universe_enumeration_root: str = "",
) -> CoverageCertificate:
    """Explicit unasserted coverage account (diagnostic counts only)."""
    return CoverageCertificate(
        unit=unit,
        total=total,
        owned=owned,
        benign=benign,
        residual=residual,
        violation=violation,
        totality_claimed=False,
        assertion_state=CoverageAssertionState.NOT_ASSERTED,
        universe_identity=universe_identity,
        universe_enumeration_root=universe_enumeration_root,
    )


def asserted_complete_coverage(
    *,
    receipt: UniverseEnumerationReceipt,
    unit: str,
    total: int,
    owned: int = 0,
    benign: int = 0,
    residual: int = 0,
    violation: int = 0,
) -> CoverageCertificate:
    """Complete coverage over a receipt-backed universe (member count may be zero)."""
    if type(receipt) is not UniverseEnumerationReceipt:
        raise TypeError("asserted_complete_coverage.receipt must be UniverseEnumerationReceipt")
    if not receipt.supports_asserted_complete:
        raise ValueError(
            "asserted_complete_coverage requires EnumerationTermination.COMPLETE "
            f"(got {receipt.termination_status!s})"
        )
    return CoverageCertificate(
        unit=unit,
        total=total,
        owned=owned,
        benign=benign,
        residual=residual,
        violation=violation,
        totality_claimed=True,
        assertion_state=CoverageAssertionState.ASSERTED_COMPLETE,
        universe_identity=receipt.universe_identity,
        universe_enumeration_root=receipt.receipt_root,
    )


def asserted_partial_coverage(
    *,
    universe_identity: str,
    unit: str,
    total: int,
    owned: int = 0,
    benign: int = 0,
    residual: int = 0,
    violation: int = 0,
    totality_claimed: bool = False,
    universe_enumeration_root: str = "",
    receipt: UniverseEnumerationReceipt | None = None,
) -> CoverageCertificate:
    """Partial coverage over a named universe (never ``is_clean``)."""
    identity = universe_identity
    enumeration_root = universe_enumeration_root
    if receipt is not None:
        if type(receipt) is not UniverseEnumerationReceipt:
            raise TypeError(
                "asserted_partial_coverage.receipt must be UniverseEnumerationReceipt"
            )
        identity = receipt.universe_identity
        enumeration_root = receipt.receipt_root
    if not identity.strip():
        raise ValueError(
            "asserted_partial_coverage requires a non-empty universe_identity"
        )
    return CoverageCertificate(
        unit=unit,
        total=total,
        owned=owned,
        benign=benign,
        residual=residual,
        violation=violation,
        totality_claimed=totality_claimed,
        assertion_state=CoverageAssertionState.ASSERTED_PARTIAL,
        universe_identity=identity,
        universe_enumeration_root=enumeration_root,
    )


def blocked_coverage(
    *,
    unit: str = "",
    total: int = 0,
    owned: int = 0,
    benign: int = 0,
    residual: int = 0,
    violation: int = 0,
    universe_identity: str = "",
    universe_enumeration_root: str = "",
    totality_claimed: bool = False,
    receipt: UniverseEnumerationReceipt | None = None,
) -> CoverageCertificate:
    """Coverage accounting blocked; never a clean complete claim."""
    identity = universe_identity
    enumeration_root = universe_enumeration_root
    if receipt is not None:
        if type(receipt) is not UniverseEnumerationReceipt:
            raise TypeError("blocked_coverage.receipt must be UniverseEnumerationReceipt")
        identity = receipt.universe_identity
        enumeration_root = receipt.receipt_root
        if receipt.termination_status is EnumerationTermination.COMPLETE:
            # A complete receipt may still back a blocked coverage account when
            # a later partition check fails; keep the receipt roots.
            pass
    return CoverageCertificate(
        unit=unit,
        total=total,
        owned=owned,
        benign=benign,
        residual=residual,
        violation=violation,
        totality_claimed=totality_claimed,
        assertion_state=CoverageAssertionState.BLOCKED,
        universe_identity=identity,
        universe_enumeration_root=enumeration_root,
    )


#: Unasserted default coverage — anonymous zeros are NOT a clean totality claim.
NOT_ASSERTED_COVERAGE: CoverageCertificate = CoverageCertificate(
    totality_claimed=False,
    assertion_state=CoverageAssertionState.NOT_ASSERTED,
)

# ---------------------------------------------------------------------------
# AuthoritySurface — composes the authority half (firewall by default).
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AuthoritySurface:
    """The authority half of a stage result — composed, firewalled by default.

    Composes the existing assessment carriers
    (:class:`ExecutionAuthorization` — non-granting prerequisite assessment;
    :class:`SourceBundleAdmission` — whether the source bundle is admitted) WITHOUT
    reinventing them. Both are optional, and BOTH ABSENT is the default neutral
    surface: a surface/evidence object is NON-AUTHORITATIVE by construction (Pro §8
    authority firewall) — ``assessment_satisfied`` is False precisely because there is
    no satisfied ``ExecutionAuthorization`` assessment attached. A satisfied assessment
    is still only a prerequisite; phase-local admission owns mutation.

    Attributes:
        authorization: The execution-authorization *assessment*, or ``None``
                       (neutral = no assessment attached).
        source_admission: The source-bundle admission, or ``None``.
    """

    authorization: ExecutionAuthorization | None = None
    source_admission: SourceBundleAdmission | None = None

    def __post_init__(self) -> None:
        if self.authorization is not None and not isinstance(
            self.authorization, ExecutionAuthorization
        ):
            raise ValueError(
                "AuthoritySurface.authorization must be an ExecutionAuthorization or None"
            )
        if self.source_admission is not None and not isinstance(
            self.source_admission, SourceBundleAdmission
        ):
            raise ValueError(
                "AuthoritySurface.source_admission must be a SourceBundleAdmission or None"
            )

    @property
    def assessment_satisfied(self) -> bool:
        """True when an attached assessment carries verdict ``SATISFIED``.

        This is a non-granting prerequisite signal only — not a portable
        mutation permit.  Phase-local admission remains required.
        """
        return (
            self.authorization is not None
            and self.authorization.assessment_verdict is AssessmentVerdict.SATISFIED
        )

    @property
    def effect_execution_authorization(self) -> bool:
        """Deprecated alias of :attr:`assessment_satisfied`.

        Kept only for staged callers; it is not a bearer capability and must
        not be projected as ``replay_authorized``.
        """
        return self.assessment_satisfied

    @property
    def is_neutral(self) -> bool:
        return self.authorization is None and self.source_admission is None


#: The identity (neutral) authority surface — non-authoritative by construction.
NEUTRAL_AUTHORITY: AuthoritySurface = AuthoritySurface()


# ---------------------------------------------------------------------------
# StageResult[T] — the target contract.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageResult[T]:
    """The canonical stage contract (Pro §2): value + the four accounts + authority.

    The shape every serious LawVM waist eventually converges to. A stage that
    omits coverage constructs ``StageResult(value=...)`` with
    :data:`NOT_ASSERTED_COVERAGE` — unasserted zeros, **not** a fully-owned clean
    totality claim. Empty residuals mean no residual rows were emitted; they do
    not by themselves prove universe completeness. Authority defaults to the
    neutral (non-authoritative) surface.

    Attributes:
        value:     The stage's primary output.
        evidence:  Typed witness footing (NOT authority). Default empty.
        residuals: Typed unaccounted/incomplete items. Empty = no residual rows.
        findings:  Registry-checked findings (the classification half). Default ().
        coverage:  The partition account. Default :data:`NOT_ASSERTED_COVERAGE`.
        authority: The authority surface. Default neutral (replay not authorized).
    """

    value: T
    evidence: EvidenceBundle = EMPTY_EVIDENCE
    residuals: tuple[Residual, ...] = ()
    findings: tuple[Finding, ...] = ()
    coverage: CoverageCertificate = NOT_ASSERTED_COVERAGE
    authority: AuthoritySurface = NEUTRAL_AUTHORITY

    def __post_init__(self) -> None:
        if not isinstance(self.evidence, EvidenceBundle):
            raise ValueError("StageResult.evidence must be an EvidenceBundle")
        residuals = tuple(self.residuals)
        if not all(isinstance(item, Residual) for item in residuals):
            raise ValueError("StageResult.residuals must contain Residual records")
        object.__setattr__(self, "residuals", residuals)
        findings = tuple(self.findings)
        if not all(isinstance(item, Finding) for item in findings):
            raise ValueError("StageResult.findings must contain Finding records")
        object.__setattr__(self, "findings", findings)
        if not isinstance(self.coverage, CoverageCertificate):
            raise ValueError("StageResult.coverage must be a CoverageCertificate")
        if not isinstance(self.authority, AuthoritySurface):
            raise ValueError("StageResult.authority must be an AuthoritySurface")

    @property
    def has_blocking_residual(self) -> bool:
        """Any residual that should forbid a clean claim (the §LEDGER requirement)."""
        return any(residual.blocking for residual in self.residuals)


# ---------------------------------------------------------------------------
# PartitionResult[T] — the filter-shaped stage result.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PartitionResult[T]:
    """The filter-shaped stage result (Pro §2): a ``FilterResult`` + the accounts.

    DECISION (PartitionResult vs FilterResult — for diff review): NOT an alias.
    ``PartitionResult`` COMPOSES the existing :class:`FilterResult` (it holds one
    in ``filter_result``) and adds ``residuals`` / ``findings`` / ``coverage`` on
    top. Rationale: ``FilterResult[T]`` is already the canonical accepted/rejected
    lossless lane and the Audit-C conversions (vts/body_coverage/amendment_selection/
    interlink/process_structural_prepare) will adopt ``FilterResult`` directly for
    the accept/reject split; ``PartitionResult`` is then the thin wrapper that lets
    those filters ALSO surface coverage + residuals + findings when they have them,
    WITHOUT changing ``FilterResult``'s narrow job (Pro §7) and WITHOUT forcing
    every filter to immediately produce a coverage account. Aliasing
    ``PartitionResult = FilterResult`` was rejected because it would either bloat
    ``FilterResult`` with coverage/residuals (violating §7) or leave
    ``PartitionResult`` unable to carry them.

    The ``accepted`` / ``rejected`` / ``pending`` accessors delegate to the wrapped
    ``FilterResult`` so a consumer reads the same shape Pro §2 specifies, extended
    with the §6.3 temporally-deferred pending lane
    (``accepted, rejected, pending, residuals, findings, coverage``).

    Attributes:
        filter_result: The accepted/rejected lossless lane (canonical FilterResult).
        residuals:     Typed unaccounted items beyond the rejected lane. Default ().
        findings:      Registry-checked findings. Default ().
        coverage:      The partition account. Default :data:`NOT_ASSERTED_COVERAGE`.
    """

    filter_result: FilterResult[T] = field(default_factory=FilterResult)
    residuals: tuple[Residual, ...] = ()
    findings: tuple[Finding, ...] = ()
    coverage: CoverageCertificate = NOT_ASSERTED_COVERAGE

    def __post_init__(self) -> None:
        if not isinstance(self.filter_result, FilterResult):
            raise ValueError("PartitionResult.filter_result must be a FilterResult")
        residuals = tuple(self.residuals)
        if not all(isinstance(item, Residual) for item in residuals):
            raise ValueError("PartitionResult.residuals must contain Residual records")
        object.__setattr__(self, "residuals", residuals)
        findings = tuple(self.findings)
        if not all(isinstance(item, Finding) for item in findings):
            raise ValueError("PartitionResult.findings must contain Finding records")
        object.__setattr__(self, "findings", findings)
        if not isinstance(self.coverage, CoverageCertificate):
            raise ValueError("PartitionResult.coverage must be a CoverageCertificate")

    @property
    def accepted(self) -> tuple[T, ...]:
        return self.filter_result.accepted_items

    @property
    def rejected(self) -> tuple[RejectedItem[T], ...]:
        return self.filter_result.rejected_items

    @property
    def pending(self) -> tuple[PendingItem[T], ...]:
        return self.filter_result.pending_items

    @property
    def has_blocking_residual(self) -> bool:
        return any(residual.blocking for residual in self.residuals)
