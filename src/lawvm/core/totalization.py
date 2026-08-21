"""The θ (theta) TotalizationTable — a first-class, typed totalization policy.

Design reference:  §2.3
("Totalization: the real per-jurisdiction semantic parameter") and §7 delta #2
("θ TotalizationTable on the profile … the biggest semantic unification").

WHAT THIS IS. Every kernel operation ``⟦op⟧ : Σ ⇀ Σ`` is a **partial** function:
its precondition defines its domain (§2.1), and §2.3 defines what happens
*outside* the domain. Each frontend independently decided its off-domain
behaviour, and that — NOT the shared eight-member action vocabulary — is where
the grafters diverge hardest. Formally, a frontend supplies a **totalization**::

    θ : (StructuralAction, FailureClass) → Disposition

    Disposition ∈ { Reject(code)
                  , NoopIdempotent(code)
                  , Recover(rule_id, rewritten_action) }

with the §2.3 STRICT DEFAULT being ``Reject`` (SE's stance), recoveries opt-in
and each RECOVER row naming a ``recovery_rule_id`` that the WriteReceipt /
adjudication ledger cites (NO/SE receipts already carry
``recovery_rule_ids`` / ``migration_rule_ids``).

WHAT THIS IS NOT (this increment). This module is a DECLARED, CONFORMANCE-TESTED
SPEC of the grafters' *current* off-domain behaviour. It is **parallel-first**:
the grafter control flow is NOT yet routed through the table — that load-bearing
step (making θ the single source of the off-domain disposition, replacing the
scattered implicit control flow across five grafters) is an explicit follow-up,
the same discipline CTSF used (``core/ctsf_residual_report``). The conformance
test (``tests/test_totalization_conformance.py``) binds each declared cell to the
ACTUAL runtime disposition, so the table is a *faithful* spec and will FAIL if a
grafter's off-domain behaviour later drifts from the declaration.

PLANE & DISCIPLINE (AGENTS.md §0-§2). Jurisdiction-neutral: this core module
imports NO jurisdiction package — the per-frontend θ tables live in the frontend
packages (``sweden/``, ``norway/``) and import this neutral type, mirroring the
spec-ledger's lazy self-registration registry (the kernel must not import
frontends). Typed, frozen, deterministic; fail-loud on shape-invalid input
(a RECOVER row with an empty ``rule_id`` raises at construction).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import final, Any, cast
from collections.abc import Mapping, Sequence

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.semantic_types import StructuralAction

__all__ = [
    "FailureClass",
    "Reject",
    "NoopIdempotent",
    "Recover",
    "Disposition",
    "TotalizationTable",
]

class FailureClass(StrEnum):
    """The closed vocabulary of precondition-failure classes (§2.3).

    A ``FailureClass`` names WHY an op fell outside its precondition domain
    (§2.1). The members enumerated here are exactly the classes the real
    grafters exhibit today (grounded in ``norway/grafter.py`` /
    ``sweden/grafter.py`` off-domain lanes), not a speculative superset:

    * ``target_absent`` — the op's target address does not resolve
      (NO REPLACE→INSERT recovery / REPEAL skip; SE ``se_replay_target_not_found``).
    * ``target_occupied`` — INSERT's target already resolves to a live slot
      (NO INSERT→REPLACE recovery; SE ``se_replay_unsupported_action`` on an
      occupied INSERT).
    * ``dest_occupied`` — RENUMBER's destination label is already occupied by a
      slot not vacated by the same renumber group (NO remove-occupant recovery;
      SE ``se_replay_renumber_collision``).
    * ``payload_missing`` — a structural op that needs a payload carries none, or
      the wrong kind (SE ``se_replay_payload_missing``).
    * ``selector_no_match`` — a TEXT_REPLACE selector finds no match in the
      target subtree (SE ``se_replay_text_replace_no_match``).
    * ``parent_unresolved`` — an INSERT's parent chain does not resolve (the
      container-chain miss lane).
    * ``content_identical`` — the op resolves and applies but lands NO content
      write (a byte-identical no-op; NO/SE ``*_noop`` — the I1-strong "accepted
      ⟺ landed a write" conservation cell).

    The §2.3 note names the vocabulary as ``{target_absent, target_occupied,
    dest_occupied, payload_missing, selector_no_match, parent_unresolved, …}``
    — universal but explicitly *extensible* (the trailing ``…``). EE's off-domain
    lanes (routed through the θ table in #186) exhibit precondition failures that
    are not a supported action's precondition miss but an ACTION-ADMISSIBILITY
    failure (the instruction never routes to a kernel op at all). These are the
    additive EE members — purely additive; the SE/NO tables and their dispositions
    are untouched:

    * ``unparsed_operation`` — a preserved but unparsed source-operation clause
      (EE ``ee_replay_unparsed_operation_skipped``; a META op the parser could
      not lower).
    * ``meta_non_body`` — a non-body META op preserved without mutating the body
      (EE ``ee_replay_meta_non_body_skipped``).
    * ``unsupported_action`` — the op's action is outside the frontend's routable
      action set (EE ``ee_replay_unsupported_action``).
    * ``statute_title_unsupported`` — a statute-title-address op whose action is
      not a title REPLACE / carries no payload (EE
      ``ee_replay_unsupported_statute_title_action``).
    * ``statute_title_unchanged`` — a statute-title REPLACE whose new title is
      empty or equals the live title (EE ``ee_replay_statute_title_noop``; a
      content-identical no-op on the statute-title facet, distinct in code from
      the body ``content_identical`` cell).

    The EU frontend (routed through its θ table in #186) exhibits two further
    action-admissibility lanes whose codes are distinct from the classes above,
    so they take their own additive members — purely additive; the SE/NO/EE/UK
    tables and their dispositions are untouched:

    * ``unknown_action`` — the op's action is UNKNOWN / unrecognized (it did not
      lower to any routable structural action), distinct from
      ``unsupported_action`` (a recognized action outside the routable set). EU
      surfaces this as ``eu_replay_unknown_action`` — a separate emit code from
      ``eu_replay_unsupported_action`` (text_replace/text_repeal/renumber), so it
      needs its own cell.
    * ``parent_scope_unresolved`` — an INSERT whose SCOPED parent path did not
      resolve while unscoped lookalike parent candidates exist (a scope miss,
      distinct from ``parent_unresolved`` where no parent candidate resolves at
      all). EU surfaces this as ``eu_replay_insert_parent_scope_unresolved`` — a
      separate emit code from ``eu_replay_parent_not_found``, so it needs its own
      cell alongside ``parent_unresolved``.

    FI's off-domain model (routed as a DECLARED table in #186; FI is
    observation-based, so routing is deferred) exhibits one precondition class the
    reject/adjudicate frontends do not: a RENUMBER/RELABEL whose SOURCE address
    equals its DESTINATION address — an identity relabel that lands no write. This
    is the additive FI member (purely additive; SE/NO/EE/UK tables untouched):

    * ``self_relabel`` — a RENUMBER/relabel whose parsed source address equals its
      destination address, so there is nothing to move/renumber (FI
      ``self_relabel_noop``; distinct from ``dest_occupied``, where a DIFFERENT
      occupant already holds the destination label).

    The value is the boundary/adjudication string so a resolver reading a
    frontend adjudication code can round-trip to a ``FailureClass`` without a
    jurisdiction-local map.
    """

    TARGET_ABSENT = "target_absent"
    TARGET_OCCUPIED = "target_occupied"
    DEST_OCCUPIED = "dest_occupied"
    PAYLOAD_MISSING = "payload_missing"
    SELECTOR_NO_MATCH = "selector_no_match"
    PARENT_UNRESOLVED = "parent_unresolved"
    CONTENT_IDENTICAL = "content_identical"
    # ── EE action-admissibility failure classes (#186, additive). ──────────────
    UNPARSED_OPERATION = "unparsed_operation"
    META_NON_BODY = "meta_non_body"
    UNSUPPORTED_ACTION = "unsupported_action"
    STATUTE_TITLE_UNSUPPORTED = "statute_title_unsupported"
    STATUTE_TITLE_UNCHANGED = "statute_title_unchanged"
    # ── EU action-admissibility failure classes (#186, additive). ──────────────
    UNKNOWN_ACTION = "unknown_action"
    PARENT_SCOPE_UNRESOLVED = "parent_scope_unresolved"
    # ── FI identity-relabel failure class (#186, additive). ────────────────────
    SELF_RELABEL = "self_relabel"


@dataclass(frozen=True, slots=True, match_args=False)
class Reject:
    """θ disposition: refuse the op with a typed rejection ``code`` (§2.3).

    The strict/default stance: the off-domain op lands in the conserved
    FilterResult's REJECTED lane carrying ``code`` (a frontend
    ``*_replay_*`` / ``replay_*`` code). ``code`` must be non-empty (a rejection
    without a diagnosable code is the boundary leak the algebra closes).
    """

    code: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, str):
            raise TypeError("Reject.code must be a string")
        if not self.code.strip():
            raise ValueError("Reject requires a non-empty rejection code")


@dataclass(frozen=True, slots=True, match_args=False)
class NoopIdempotent:
    """θ disposition: the op is a well-formed idempotent no-op (§2.3).

    Distinct from ``Reject`` in *intent* (the precondition is satisfied but the
    op lands no write — e.g. REPEAL on an already-tombstoned slot, or a
    content-identical REPLACE), though the frontends today surface both through
    the same rejected-lane carrier. ``code`` names the no-op adjudication
    (``*_noop``); it must be non-empty.
    """

    code: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, str):
            raise TypeError("NoopIdempotent.code must be a string")
        if not self.code.strip():
            raise ValueError("NoopIdempotent requires a non-empty code")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Recover:
    """θ disposition: rewrite the failed op into another kernel action (§2.3).

    Recovery is **op rewriting inside the algebra**, never bespoke tree code: the
    failed op is re-expressed as ``rewritten_action`` (e.g. NO's INSERT into an
    occupied target rewrites to REPLACE). Each RECOVER row MUST name a non-empty
    ``rule_id`` — the ``recovery_rule_id`` the WriteReceipt / adjudication ledger
    cites so the recovery is witnessed, never silent (§2.3: "every RECOVER row
    must name a recovery_rule_id that the WriteReceipt cites"). The constructor
    fails loud on an empty ``rule_id`` (a silent, unwitnessed recovery is
    unrepresentable — the point of the algebra).
    """

    rule_id: str
    rewritten_action: StructuralAction

    def __post_init__(self) -> None:
        if not isinstance(self.rule_id, str):
            raise TypeError("Recover.rule_id must be a string")
        if not self.rule_id.strip():
            raise ValueError(
                "Recover requires a non-empty recovery rule_id (a recovery must "
                "be witnessed by a rule the WriteReceipt/adjudication cites)"
            )
        if not isinstance(self.rewritten_action, StructuralAction):
            raise TypeError("Recover.rewritten_action must be a StructuralAction")


#: A θ disposition sum type: what the totalization does off-domain for one
#: ``(action, failure_class)`` cell.
Disposition = Reject | NoopIdempotent | Recover


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TotalizationTable:
    """A frozen θ totalization: ``(StructuralAction, FailureClass) → Disposition``.

    Constructed from an explicit ``rows`` mapping (the declared cells the
    frontend actually exhibits) plus a ``default`` for every unlisted cell — the
    §2.3 strict default is ``Reject`` (SE's stance). ``lookup`` falls back to
    ``default`` for an unlisted cell, so the table is TOTAL over the whole
    ``(action, failure_class)`` grid by construction.

    Construction validates every RECOVER row (in ``rows`` and the ``default``)
    carries a non-empty ``rule_id`` — the ``Recover.__post_init__`` invariant is
    re-asserted here so a table can never hold an unwitnessed recovery even if a
    caller constructed the ``Recover`` through an unusual path.

    ``jurisdiction`` is a free-form tag (``"se"`` / ``"no"``) so a registry /
    the spec-ledger can attribute the table without importing the frontend.
    """

    jurisdiction: str
    rows: Mapping[tuple[StructuralAction, FailureClass], Disposition]
    default: Disposition = Reject("totalization_default_reject")

    def __post_init__(self) -> None:
        if not isinstance(self.jurisdiction, str):
            raise TypeError("TotalizationTable.jurisdiction must be a string")
        if not self.jurisdiction.strip():
            raise ValueError("TotalizationTable requires a non-empty jurisdiction tag")
        if not isinstance(self.rows, Mapping):
            raise TypeError("TotalizationTable.rows must be a mapping")
        # Freeze the rows mapping to an immutable snapshot.  A frozen dataclass
        # does not freeze a plain dict field: callers could otherwise mutate the
        # table after construction and silently change the declared disposition
        # used by replay/conformance checks.
        rows_snapshot: dict[tuple[StructuralAction, FailureClass], Disposition] = {}
        for cell, disposition in self.rows.items():
            typed_cell = self._validate_cell(cell)
            self._validate_disposition(typed_cell, disposition)
            rows_snapshot[typed_cell] = disposition
        # ``FrozenDict`` is typed for the string-keyed JSON-facing metadata
        # maps used elsewhere in core; θ cells deliberately use a typed enum
        # pair as their key.  The cast documents that this local immutable
        # wrapper preserves the non-string cell key rather than serializing it.
        frozen_rows = FrozenDict(cast(Any, rows_snapshot))
        object.__setattr__(
            self,
            "rows",
            frozen_rows,
        )
        self._validate_disposition(None, self.default)

    @staticmethod
    def _validate_cell(cell: tuple[StructuralAction, FailureClass] | Sequence[StructuralAction | FailureClass]) -> tuple[StructuralAction, FailureClass]:
        if not isinstance(cell, tuple) or len(cell) != 2:
            raise TypeError(
                "TotalizationTable.rows keys must be (StructuralAction, FailureClass) tuples"
            )
        action, failure_class = cell
        if not isinstance(action, StructuralAction):
            raise TypeError("TotalizationTable cell action must be a StructuralAction")
        if not isinstance(failure_class, FailureClass):
            raise TypeError("TotalizationTable cell failure class must be a FailureClass")
        return action, failure_class

    @staticmethod
    def _validate_disposition(
        cell: tuple[StructuralAction, FailureClass] | None,
        disposition: Disposition,
    ) -> None:
        if not isinstance(disposition, (Reject, NoopIdempotent, Recover)):
            where = "default" if cell is None else f"cell {cell!r}"
            raise TypeError(
                f"TotalizationTable {where} must contain a Reject, NoopIdempotent, or Recover"
            )
        if isinstance(disposition, Recover) and not disposition.rule_id:
            where = "default" if cell is None else f"cell {cell!r}"
            raise ValueError(
                f"TotalizationTable {where} has a Recover with an empty rule_id; "
                "every recovery row must name the rule its WriteReceipt cites"
            )

    def lookup(
        self, action: StructuralAction, failure_class: FailureClass
    ) -> Disposition:
        """The θ disposition for ``(action, failure_class)``.

        Returns the declared row for the cell, or ``default`` (the §2.3 strict
        default) for any unlisted cell — the table is total over the grid.
        """
        cell = self._validate_cell((action, failure_class))
        return self.rows.get(cell, self.default)
