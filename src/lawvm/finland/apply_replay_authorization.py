"""FI apply/replay APPLY-OUTCOME CONSISTENCY EVIDENCE (authority containment S0).

AUTHORITY CONTAINMENT (Pro 2026-07-17 §1.4/§1.5). This module used to mint
``effect_execution_authorization=True`` from the fact that writes LANDED cleanly — i.e. it
derived authority from a landed result. That is exactly backwards under the
settled constitution: pre-execution authority permits an attempt; a landed result
may prove CONSISTENCY, but a landed result can never retroactively create
authority. So this module now emits an :class:`ApplyOutcomeConsistency` EVIDENCE
object, NOT an authority surface.

``ApplyOutcomeConsistency`` records only, with NO authority conclusion
(``authorizes_mutation`` is hard ``False``):

  * whether a write was observed at all (``write_observed``);
  * whether every landed write stayed within its declared mutation boundary and
    its bound→landed receipt reconciled (``boundaries_respected`` — WAIST #3, an
    unexplained bound→landed divergence sets this False); and
  * whether any blocking apply-boundary-violation finding occurred
    (``no_blocking_apply_finding``).

CRITICAL — the EMPTY WRITE SET (§1.5). A replay that landed ZERO writes is
``NO_WRITE_OBSERVED``, NOT "authorized". The old aggregate treated the empty AND
as trivially authorized — the backwards case. A zero-write replay is a valid
clean no-op ONLY when an independently authorized :class:`AuthorizedNoOpDisposition`
is supplied; no such independent authority exists yet, so a zero-write replay is
not, by itself, consistent.

This evidence gates only the FI DRY-RUN certificate's clean-claim (a dry-run
dossier, never a strict consolidated-law write) and stays operationally
behaviour-preserving for real replays (every real amendment lands writes). It can
NEVER be read as authority for a strict consolidated-law artifact — the
negative-reachability ratchet (``test_authority_containment_reachability``) pins
that no strict-publication path consumes it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING
from collections.abc import Sequence

from lawvm.core.write_receipt import DivergenceKind, _paths_consistent_under_prefix

if TYPE_CHECKING:
    from lawvm.core.phase_result import Finding
    from lawvm.core.write_receipt import WriteReceipt

logger = logging.getLogger(__name__)

# Consistency-status vocabulary (evidence, NOT authority).
CONSISTENCY_STATUS_CONSISTENT = "CONSISTENT"
CONSISTENCY_STATUS_INCONSISTENT = "INCONSISTENT"
CONSISTENCY_STATUS_NO_WRITE_OBSERVED = "NO_WRITE_OBSERVED"


# The blocking finding code the apply boundary already emits for an undeclared
# mutation touch / an unexplained container boundary divergence (#3/the undeclared
# touch cross-check). Its presence on a replay's findings ledger is the
# already-load-bearing signal that a landed write touched outside its declared
# footprint — i.e. the write did NOT stay within its declared boundary.
APPLY_BOUNDARY_VIOLATION_FINDING_CODE = "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET"
#: Same code under the apply-producer's name. ``apply_resolved_op`` imports this
#: alias instead of defining its own literal, so the producer (write-receipt
#: firewall) and the consistency-evidence consumer can never silently drift apart.
WRITE_RECEIPT_VIOLATION_FINDING_CODE = APPLY_BOUNDARY_VIOLATION_FINDING_CODE


@dataclass(frozen=True, slots=True)
class ApplyOutcomeConsistency:
    """Landed-apply CONSISTENCY EVIDENCE — never authority (authority containment).

    Records whether a replay's landed writes stayed consistent with what the apply
    boundary declared. It draws NO authority conclusion: :attr:`authorizes_mutation`
    is a hard ``False`` class attribute, and there is no ``effect_execution_authorization`` field.
    A landed write proving consistency here can never be read as authority for a
    strict consolidated-law artifact.

    Fields:
      * ``write_observed``        — at least one write landed this replay.
      * ``boundaries_respected``  — every landed write stayed within its declared
        mutation boundary and its bound→landed receipt reconciled (WAIST #3; an
        unexplained bound→landed divergence sets this False). Vacuously True with
        no writes — read together with ``write_observed``.
      * ``no_blocking_apply_finding`` — no apply-boundary touch-outside-target
        blocking finding fired.
      * ``all_landed_writes_applied`` — every LANDED write's per-op disposition was
        ``APPLIED`` (P2-S0-02). This is a STRUCTURAL disposition conjunct: a landed
        non-APPLIED write (e.g. APPLY_FAILED) makes the whole replay NOT
        ``CONSISTENT`` from the disposition input ALONE, even when the finding
        sequence is empty. Vacuously ``True`` when no landed non-APPLIED disposition
        was carried.

        HONEST PROVENANCE (reliance-safety — NOT independence). The aggregate
        ACCEPTS an independent typed landed-write-outcome input via the
        ``landed_write_dispositions`` parameter of
        :func:`assess_apply_outcome_consistency`, so it SUPPORTS a fully independent
        disposition channel. TODAY'S production adapter, however, DERIVES that input
        from the mandatory firewall finding ledger:
        :func:`landed_non_applied_write_dispositions` reconstructs the dispositions
        from ``Finding.detail`` and both production call sites pass that
        reconstruction. This derivation is RELIABLE (not independent) because a strict
        landed write with no finding sink fails loud at the apply waist, so the
        firewall ``disposition`` finding is MANDATORY whenever a write lands. The
        fully independent typed ``ReplayResult`` landed-disposition channel (bypassing
        the finding ledger entirely) is a documented SCOPED HARDENING ENHANCEMENT,
        not yet wired.
    """

    write_observed: bool
    boundaries_respected: bool
    no_blocking_apply_finding: bool
    all_landed_writes_applied: bool = True

    # Authority containment: consistency evidence NEVER authorizes a mutation.
    authorizes_mutation = False

    def __post_init__(self) -> None:
        # Exact-bool validation (S0-03 overridable-waist / presence-not-proof): each
        # consistency axis MUST be a real ``bool``, never a truthy surrogate. A
        # non-bool value (e.g. a lying object with ``__bool__``, an int, a string)
        # would let a forged carrier smuggle a "consistent" verdict past the
        # ``consistency_status`` conjuncts. Reject at construction so a malformed
        # carrier can never be built and then trusted.
        for field_name in (
            "write_observed",
            "boundaries_respected",
            "no_blocking_apply_finding",
            "all_landed_writes_applied",
        ):
            value = getattr(self, field_name)
            if type(value) is not bool:
                raise ValueError(
                    f"ApplyOutcomeConsistency.{field_name} must be an exact bool, "
                    f"got {type(value).__name__}"
                )

    @property
    def consistency_status(self) -> str:
        """`NO_WRITE_OBSERVED` | `CONSISTENT` | `INCONSISTENT` (evidence only)."""
        if not self.write_observed:
            return CONSISTENCY_STATUS_NO_WRITE_OBSERVED
        if (
            self.boundaries_respected
            and self.no_blocking_apply_finding
            and self.all_landed_writes_applied
        ):
            return CONSISTENCY_STATUS_CONSISTENT
        return CONSISTENCY_STATUS_INCONSISTENT

    @property
    def consistent(self) -> bool:
        """True iff a write was observed and every consistency check held.

        NOTE the empty-write case: a zero-write replay is ``NO_WRITE_OBSERVED`` and
        therefore NOT ``consistent`` — it is a valid clean no-op only when an
        independently authorized :class:`AuthorizedNoOpDisposition` is present.
        """
        return self.consistency_status == CONSISTENCY_STATUS_CONSISTENT

    def to_row(self) -> dict[str, str | bool]:
        """Self-evidencing committed row (a checker reads WHY, not just a flag)."""
        return {
            "consistency_status": self.consistency_status,
            "write_observed": bool(self.write_observed),
            "boundaries_respected": bool(self.boundaries_respected),
            "no_blocking_apply_finding": bool(self.no_blocking_apply_finding),
            "all_landed_writes_applied": bool(self.all_landed_writes_applied),
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class AuthorizedNoOpDisposition:
    """Evidence-only stub for an independently authorized zero-write no-op.

    A ``NO_WRITE_OBSERVED`` apply outcome becomes a valid clean no-op ONLY when an
    INDEPENDENTLY authorized no-op disposition exists. No such independent authority
    exists yet, so this is a non-authorizing evidence stub:
    :attr:`authorizes_mutation` is hard ``False`` and :attr:`independently_authorized`
    can only ever be ``False`` here. It exists so the certificate gate has a typed
    place to require independent authorization for a zero-write clean claim, rather
    than treating "no writes" as trivially clean (the backwards case §1.5).
    """

    reason: str = ""

    authorizes_mutation = False

    @property
    def independently_authorized(self) -> bool:
        """Always ``False`` — no independent no-op authority issuer exists yet."""
        return False


def op_apply_outcome_consistent(
    *,
    disposition: str,
    has_blocking_structural_residual: bool,
    undeclared_touch_present: bool,
) -> bool:
    """Per-op apply-CONSISTENCY predicate (evidence, not authority).

    ``True`` ⟺ the op landed AND no blocking structural mutation-boundary
    residual AND a clean observed-vs-declared cross-check. This is a consistency
    observation about a landed write; it draws NO authority conclusion. Any other
    case is an INCONSISTENT apply outcome (the write did not stay cleanly within
    its declared boundary).
    """
    return (
        disposition == "APPLIED"
        and not has_blocking_structural_residual
        and not undeclared_touch_present
    )


def _receipt_boundary_authorized(receipt: "WriteReceipt") -> bool:
    """True unless the receipt is an UNEXPLAINED bound→landed divergence.

    A receipt with no bound target (``bound_target_path is None`` — the op-level
    apply write with no resolver binding) has no divergence to explain and is
    authorized by absence of a binding. A receipt that bound a target authorizes
    iff its bound→landed divergence is explained (``divergence_explained``: bound
    == landed, or a named recovery/migration/fallback rule), OR the divergence is
    a strict prefix-of relation (PR2 receipt-prefix-equivalence). This is the
    exact condition the #3 structural mutation-boundary residual fires on.

    PR2 receipt-prefix-equivalence (``BOUND_TARGET_PATH_NORMALIZATION_DESIGN``
    §3): the receipt-boundary arm recognizes that ``bound_target_path`` is a
    strict prefix of ``landed_primary_path`` (Pattern B — bound=section-level,
    landed=subsection-level) OR vice versa (Pattern A — bound=subsection-level,
    landed=section-level). The relation is benign-by-relation-shape because the
    undeclared-touch cross-check (``no_blocking_apply_finding`` in
    :func:`assess_apply_outcome_consistency`) — the load-bearing independent witness
    — complains when the op's declared mutation events do not cover the deeper
    side's descendant keys. The receipt arm's prefix authorization is therefore
    DESIGNED to defer to that cross-check: a dirty cross-check refuses
    authorization at the aggregate level regardless of the prefix relation.

    The receipt's typed ``divergence_kind`` (PR2) is computed at the receipt-
    construction site (``apply_resolved_op._collect_op_write_receipt``) and
    carries the witness; the named ``APPLY.RECEIPT_BOUND_PREFIX_OF_LANDED``
    observation row carrying bound/landed is emitted at construction so the
    prefix authorization is OWNED (per §0 prime directive: an *invisible*
    heuristic is forbidden). For defense-in-depth — and to keep this arm
    reachable from constructed receipts that pre-date PR2 threading — the
    helper recomputes :func:`_paths_consistent_under_prefix` directly when the
    receipt has no typed ``divergence_kind`` set (legacy / ``None``). Both bound
    and landed paths arrive in canonical form (wrapper-strip + kind-alias
    rewrite — see ``finland._receipt_path_norm._normalize_receipt_path_for_comparison``)
    from the receipt-construction site; the prefix check passes them through
    as-is so the helper trusts the typed input per §1.12.

    HONESTY NOTE (the receipt arm is now LIVE in production): the op-level
    ``_collect_op_write_receipt`` (the only producer reaching the aggregated
    ``signals.write_receipts`` sink today) threads
    ``bound_target_path = rop.resolved_target_address.path`` (canonicalized) —
    PR1 closed the 29 Pattern-C kind-label-mismatch false-positives; PR2 (this
    arm's prefix recognition) closes the 71+15 Pattern-A/B prefix-count
    false-positives. A blocking structural residual still fires when the
    undeclared-touch cross-check (the ``no_blocking_apply_finding`` conjunct of
    :func:`assess_apply_outcome_consistency`) is dirty — that is the load-bearing
    independent witness for the prefix relation's benignity.
    """
    if receipt.bound_target_path is None:
        return True
    # PR2 — typed fast path: the receipt-construction site already classified
    # the relation (PREFIX_OF_LANDED, EXACT_MATCH, EXPLAINED_BY_RULE,
    # UNEXPLAINED_DIVERGENCE). Trust the typed owner (§1.12 — no semantic
    # reach-back); fall through to the legacy recomputation for pre-PR2
    # constructed receipts (``divergence_kind is None`` — defense in depth).
    if receipt.divergence_kind is DivergenceKind.PREFIX_OF_LANDED:
        return True
    if receipt.divergence_explained:
        return True
    # Legacy reach-back (defense in depth): reconstruct the prefix relation
    # when the typed witness was not set at construction. The bound/landed
    # paths on the receipt are ALREADY in canonical form; the helper passes
    # them through without re-normalizing.
    bound = receipt.bound_target_path
    landed = receipt.landed_primary_path
    if bound is not None and landed is not None and _paths_consistent_under_prefix(bound, landed):
        return True
    return False


class ObservationPromotedToAuthorityError(AssertionError):
    """A role=="observation" finding entered the apply-path authority source set.

    EV-04: observations explain authority; they never become authority by
    existing. The apply-path authority source set is the BLOCKING findings only.
    A role=="observation" finding is structurally non-blocking, so this should be
    unreachable — it is asserted loudly so a future refactor that lets an
    observation gate authority fails fast instead of silently promoting evidence.
    """


def _apply_authority_relevant_findings(
    findings: "Sequence[Finding]",
) -> tuple["Finding", ...]:
    """Return the authority-relevant (blocking) findings; reject observation promotion.

    EV-04 closure: the apply-path authority source set is exactly the BLOCKING
    findings. Any ``role == "observation"`` finding that is also blocking is an
    observation-promoted-to-authority defect and fails loud.
    """
    relevant: list["Finding"] = []
    for finding in findings:
        if not finding.blocking:
            continue
        if getattr(finding, "role", "") == "observation":
            raise ObservationPromotedToAuthorityError(
                "a role=='observation' finding "
                f"({finding.kind!r}) is blocking and would enter the apply-path "
                "authority source set; observations explain authority, they do not "
                "become authority (EV-04)"
            )
        relevant.append(finding)
    return tuple(relevant)


def landed_non_applied_write_dispositions(
    findings: "Sequence[Finding]",
) -> tuple[str, ...]:
    """Per-landed-write dispositions that were NOT ``APPLIED``, read off the ledger.

    P2-S0-02 disposition channel. For every landed write whose disposition is not
    ``APPLIED``, the apply boundary emits a ``WRITE_RECEIPT_VIOLATION`` firewall
    finding carrying a ``disposition`` detail key
    (:func:`apply_resolved_op._emit_landed_non_applied_write_finding`). Because a
    landed write can NO LONGER skip that record — the finding sink is fail-loud
    MANDATORY at the apply waist when a write lands (see
    ``apply_resolved_op._apply_required_resolved_op``) — these findings are the
    reliable per-landed-write disposition witness the aggregate consumes to make a
    landed non-APPLIED write STRUCTURALLY NOT CONSISTENT.

    The undeclared-touch firewall reuses the SAME finding code but carries NO
    ``disposition`` detail key (its landed op is ``APPLIED``), so it is excluded
    here — this reads dispositions, not boundary violations. Both certificate-side
    and replay-side aggregate call sites derive from the same post-filter finding
    ledger, so the re-derivation and the carried evidence stay byte-identical.
    """
    dispositions: list[str] = []
    for finding in findings:
        if finding.kind != APPLY_BOUNDARY_VIOLATION_FINDING_CODE:
            continue
        detail = finding.detail
        if not isinstance(detail, Mapping) or "disposition" not in detail:
            continue
        disposition = str(detail.get("disposition") or "")
        if disposition and disposition != "APPLIED":
            dispositions.append(disposition)
    return tuple(dispositions)


def assess_apply_outcome_consistency(
    *,
    write_receipts: Sequence["WriteReceipt"],
    findings: Sequence["Finding"],
    landed_write_dispositions: Sequence[str] = (),
) -> ApplyOutcomeConsistency:
    """Assess the per-replay apply-outcome CONSISTENCY over every LANDED write.

    Returns an :class:`ApplyOutcomeConsistency` EVIDENCE object (never authority):

      * ``write_observed`` = at least one landed ``WriteReceipt``;
      * ``boundaries_respected`` = every landed ``WriteReceipt`` carries an
        explained/reconciled mutation boundary (the #3 structural residual fires
        when False);
      * ``no_blocking_apply_finding`` = no apply-boundary touch-outside-target
        violation finding was emitted.
      * ``all_landed_writes_applied`` = every entry of the supplied
        ``landed_write_dispositions`` is ``APPLIED`` (P2-S0-02). This conjunct is
        STRUCTURAL OVER ITS INPUT: given a ``landed_write_dispositions`` argument, a
        landed non-APPLIED disposition (e.g. ``APPLY_FAILED``) in it forces NOT
        ``CONSISTENT`` from the disposition ALONE, independent of the finding sequence
        — so an EXPLICIT ``landed_write_dispositions=("APPLY_FAILED",)`` with a clean
        receipt and EMPTY findings is still NOT ``CONSISTENT``.

        PREMISE (honest): that disposition-alone independence holds ONLY for a caller
        that INDEPENDENTLY supplies ``landed_write_dispositions``. Today's production
        adapters do NOT — they DERIVE the argument from the SAME finding ledger via
        :func:`landed_non_applied_write_dispositions`, so with EMPTY findings the derived
        tuple is EMPTY and this conjunct is VACUOUSLY all-applied. On the production
        derivation path a landed non-APPLIED write is therefore caught NOT because empty
        findings alone force inconsistency, but because such a write MUST emit a
        ``WRITE_RECEIPT_VIOLATION`` disposition finding (fail-loud MANDATORY at the apply
        waist), which populates the derived dispositions. The default empty tuple is
        vacuously all-applied.

    THE EMPTY-WRITE CASE (§1.5). Zero landed writes → ``write_observed=False`` →
    ``NO_WRITE_OBSERVED``, which is NOT ``consistent``. The old aggregate treated
    the empty AND as trivially authorized; that backwards case is removed. A
    zero-write replay is a clean no-op only with an independently authorized
    :class:`AuthorizedNoOpDisposition`. Real FI replays land writes for every
    applied amendment, so this is behaviour-preserving for the green corpus.

    NB on ``boundaries_respected``: a receipt with ``bound_target_path is None``
    carried NO resolver binding at this granularity (the op-level apply receipt);
    there is no bound→landed divergence to explain, and it does not fail the check.
    Only an UNEXPLAINED bound→landed divergence sets ``boundaries_respected=False``.
    """
    write_observed = bool(write_receipts)
    boundaries_respected = all(
        _receipt_boundary_authorized(receipt) for receipt in write_receipts
    )
    # EV-04 (observation-not-authority): the consistency source set is exactly the
    # BLOCKING findings. A role=="observation" finding may never gate consistency by
    # existing; it explains, it does not conclude. The check below is guarded by
    # .blocking, and a role=="observation" finding is structurally non-blocking (the
    # registry forbids a blocking observation), so it can never enter the set.
    # Assert it loudly rather than rely on that invariant.
    consistency_relevant = _apply_authority_relevant_findings(findings)
    no_blocking_apply_finding = not any(
        finding.kind == APPLY_BOUNDARY_VIOLATION_FINDING_CODE
        for finding in consistency_relevant
    )
    # P2-S0-02 structural disposition conjunct: EVERY landed write must have been
    # APPLIED. A landed non-APPLIED disposition forces NOT CONSISTENT directly from
    # the disposition input, NOT via a blocking finding — so a landed APPLY_FAILED
    # is structurally inconsistent even with an empty finding sequence.
    all_landed_writes_applied = all(
        str(disposition) == "APPLIED" for disposition in landed_write_dispositions
    )
    return ApplyOutcomeConsistency(
        write_observed=write_observed,
        boundaries_respected=boundaries_respected,
        no_blocking_apply_finding=no_blocking_apply_finding,
        all_landed_writes_applied=all_landed_writes_applied,
    )


def assess_apply_outcome_consistency_or_none(
    *,
    write_receipts: Sequence["WriteReceipt"] | None,
    findings: Sequence["Finding"] | None,
    landed_write_dispositions: Sequence[str] = (),
) -> ApplyOutcomeConsistency | None:
    """Assess, or ``None`` when no apply pass ran.

    A replay that never took an apply pass has no landed-apply outcome to assess;
    callers that cannot prove an apply pass occurred get ``None`` (absent evidence),
    never a fabricated "consistent" outcome.
    """
    if write_receipts is None or findings is None:
        return None
    return assess_apply_outcome_consistency(
        write_receipts=write_receipts,
        findings=findings,
        landed_write_dispositions=landed_write_dispositions,
    )
