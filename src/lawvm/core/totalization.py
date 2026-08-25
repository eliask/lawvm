"""The θ (theta) TotalizationTable — a typed totalization policy.

Every kernel operation ``⟦op⟧ : Σ ⇀ Σ`` is a partial function: its precondition
defines its domain, while this table records the typed disposition outside that
domain.  Frontend replay semantics differ at those precondition boundaries;
the core carrier keeps those differences explicit and auditable.  A frontend
supplies a **totalization**::

    θ : (StructuralAction, FailureClass) → Disposition

    Disposition ∈ { Reject(code)
                  , NoopIdempotent(code)
                  , Recover(rule_id, rewritten_action) }

with the strict default being ``Reject``; recoveries are explicit and each
``Recover`` row names the rule that downstream receipts cite.  This module is
jurisdiction-neutral: frontend tables import these types, while the core owns
the validated frozen snapshot and total lookup semantics.  Invalid rows fail
loudly, including recoveries with an empty ``rule_id``.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TypeVar, final, override
from collections.abc import Iterable, Iterator, Mapping, Sequence

from lawvm.core.semantic_types import StructuralAction
from lawvm.substrate.canonical_json import JsonValue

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

    The vocabulary is universal but explicitly extensible.  Estonian's
    action-admissibility lanes exhibit failures that are not a supported
    action's precondition miss but an action-admissibility failure (the
    instruction never routes to a kernel op).  These classes remain distinct
    from structural precondition failures:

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

    The EU frontend exhibits two further action-admissibility lanes whose codes
    are distinct from the classes above, so they take their own members:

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

    Finland's observation model exhibits one precondition class the
    reject/adjudicate frontends do not: a RENUMBER/RELABEL whose SOURCE address
    equals its DESTINATION address — an identity relabel that lands no write:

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
    # ── EE action-admissibility failure classes. ───────────────────────────────
    UNPARSED_OPERATION = "unparsed_operation"
    META_NON_BODY = "meta_non_body"
    UNSUPPORTED_ACTION = "unsupported_action"
    STATUTE_TITLE_UNSUPPORTED = "statute_title_unsupported"
    STATUTE_TITLE_UNCHANGED = "statute_title_unchanged"
    # ── EU action-admissibility failure classes. ───────────────────────────────
    UNKNOWN_ACTION = "unknown_action"
    PARENT_SCOPE_UNRESOLVED = "parent_scope_unresolved"
    # ── FI identity-relabel failure class. ─────────────────────────────────────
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

_TotalizationCell = tuple[StructuralAction, FailureClass]
_UntrustedCellT = TypeVar("_UntrustedCellT")
_UntrustedDispositionT = TypeVar("_UntrustedDispositionT")
_ROWS_MUTATION_DEFAULT = Reject("frozen_totalization_rows_default")


def _validate_totalization_cell(cell: _UntrustedCellT) -> _TotalizationCell:
    """Validate one semantic θ cell before it enters a rows carrier."""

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


def _validate_totalization_disposition(
    cell: _TotalizationCell | None,
    disposition: _UntrustedDispositionT,
) -> Disposition:
    """Validate one closed disposition value before it enters a rows carrier."""

    where = "default" if cell is None else f"cell {cell!r}"
    if not isinstance(disposition, (Reject, NoopIdempotent, Recover)):
        raise TypeError(
            f"TotalizationTable {where} must contain a Reject, NoopIdempotent, or Recover"
        )

    if isinstance(disposition, Reject):
        if type(disposition.code) is not str:
            raise TypeError(
                f"TotalizationTable {where} Reject.code must be exactly str"
            )
        if not disposition.code.strip():
            raise ValueError(
                f"TotalizationTable {where} has a Reject with an empty code"
            )
    elif isinstance(disposition, NoopIdempotent):
        if type(disposition.code) is not str:
            raise TypeError(
                f"TotalizationTable {where} NoopIdempotent.code must be exactly str"
            )
        if not disposition.code.strip():
            raise ValueError(
                f"TotalizationTable {where} has a NoopIdempotent with an empty code"
            )
    else:
        if type(disposition.rule_id) is not str:
            raise TypeError(
                f"TotalizationTable {where} Recover.rule_id must be exactly str"
            )
        if not disposition.rule_id.strip():
            raise ValueError(
                f"TotalizationTable {where} has a Recover with an empty rule_id; "
                "every recovery row must name the rule its WriteReceipt cites"
            )
        if type(disposition.rewritten_action) is not StructuralAction:
            raise TypeError(
                f"TotalizationTable {where} Recover.rewritten_action must be "
                "exactly StructuralAction"
            )
    return disposition


@final
@dataclass(
    frozen=True,
    slots=True,
    init=False,
    eq=False,
    repr=False,
    kw_only=True,
    match_args=False,
)
class _FrozenTotalizationRows(Mapping[_TotalizationCell, Disposition]):
    """Closed immutable storage for semantic totalization cells.

    ``FrozenDict`` is reserved for string-keyed diagnostic JSON values.
    Totalization cells have an enum-pair key and a disposition value, so they
    use this separate typed mapping carrier.  It is intentionally not a dict
    subclass: the raw ``dict`` mutator descriptors must be inapplicable at the
    semantic boundary.
    """

    # Keep this field dataclass-init-visible so ``dataclasses.replace`` can
    # replay the exact closed population through the validating constructor.
    _items: tuple[tuple[_TotalizationCell, Disposition], ...]

    def __init_subclass__(cls, **kwargs: JsonValue) -> None:
        raise TypeError(
            "_FrozenTotalizationRows is a closed carrier and cannot be subclassed"
        )

    def __init__(
        self,
        rows: Mapping[_TotalizationCell, Disposition] | None = None,
        /,
        *,
        _items: tuple[tuple[_TotalizationCell, Disposition], ...] | None = None,
    ) -> None:
        if _items is not None:
            if rows is not None:
                raise TypeError(
                    "_FrozenTotalizationRows private _items reconstruction "
                    "cannot combine with rows"
                )
            if type(_items) is not tuple:
                raise TypeError(
                    "_FrozenTotalizationRows private _items must be an exact tuple"
                )
            validated_items: list[tuple[_TotalizationCell, Disposition]] = []
            seen: set[_TotalizationCell] = set()
            for entry in _items:
                if type(entry) is not tuple or len(entry) != 2:
                    raise TypeError(
                        "_FrozenTotalizationRows private _items entries must "
                        "be exact pairs"
                    )
                cell, disposition = entry
                typed_cell = _validate_totalization_cell(cell)
                if typed_cell in seen:
                    raise ValueError(
                        "_FrozenTotalizationRows private _items contains a "
                        "duplicate cell"
                    )
                typed_disposition = _validate_totalization_disposition(
                    typed_cell, disposition
                )
                seen.add(typed_cell)
                validated_items.append((typed_cell, typed_disposition))
            closed_items = tuple(validated_items)
        else:
            if not isinstance(rows, Mapping):
                raise TypeError("_FrozenTotalizationRows requires a mapping")
            validated: dict[_TotalizationCell, Disposition] = {}
            for cell, disposition in rows.items():
                typed_cell = _validate_totalization_cell(cell)
                typed_disposition = _validate_totalization_disposition(
                    typed_cell, disposition
                )
                validated[typed_cell] = typed_disposition
            closed_items = tuple(validated.items())
        object.__setattr__(self, "_items", closed_items)

    @override
    def __getitem__(self, key: _TotalizationCell, /) -> Disposition:
        for stored_key, disposition in self._items:
            if stored_key == key:
                return disposition
        raise KeyError(key)

    @override
    def __iter__(self) -> Iterator[_TotalizationCell]:
        keys = tuple(key for key, _disposition in self._items)
        return iter(keys)

    @override
    def __len__(self) -> int:
        return len(self._items)

    def __setitem__(
        self,
        key: _TotalizationCell,
        value: Disposition,
    ) -> None:
        raise TypeError("FrozenDict is immutable")

    def __delitem__(self, key: _TotalizationCell) -> None:
        raise TypeError("FrozenDict is immutable")

    def clear(self) -> None:
        raise TypeError("FrozenDict is immutable")

    def pop(
        self,
        key: _TotalizationCell,
        default: Disposition = _ROWS_MUTATION_DEFAULT,
        /,
    ) -> Disposition:
        raise TypeError("FrozenDict is immutable")

    def popitem(self) -> tuple[_TotalizationCell, Disposition]:
        raise TypeError("FrozenDict is immutable")

    def setdefault(
        self,
        key: _TotalizationCell,
        default: Disposition | None = None,
        /,
    ) -> Disposition:
        raise TypeError("FrozenDict is immutable")

    def update(
        self,
        other: Mapping[_TotalizationCell, Disposition]
        | Iterable[tuple[_TotalizationCell, Disposition]] = (),
        /,
        **kwargs: Disposition,
    ) -> None:
        raise TypeError("FrozenDict is immutable")

    def copy(self) -> _FrozenTotalizationRows:
        """Return a fresh immutable snapshot, never a plain ``dict``."""

        return _FrozenTotalizationRows(dict(self))

    def __or__(
        self,
        other: Mapping[_TotalizationCell, Disposition],
    ) -> _FrozenTotalizationRows:
        """Merge rows into a fresh immutable carrier."""

        if not isinstance(other, Mapping):
            raise TypeError("_FrozenTotalizationRows union operand must be a mapping")
        merged = dict(self)
        merged.update(other)
        return _FrozenTotalizationRows(merged)

    def __ror__(
        self,
        other: Mapping[_TotalizationCell, Disposition],
    ) -> _FrozenTotalizationRows:
        """Support ``mapping | rows`` with the same immutable result."""

        if not isinstance(other, Mapping):
            raise TypeError("_FrozenTotalizationRows union operand must be a mapping")
        merged = dict(other)
        merged.update(self)
        return _FrozenTotalizationRows(merged)

    def __ior__(
        self,
        other: Mapping[_TotalizationCell, Disposition]
        | Iterable[tuple[_TotalizationCell, Disposition]],
    ) -> _FrozenTotalizationRows:
        raise TypeError("FrozenDict is immutable")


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
        rows_snapshot: dict[_TotalizationCell, Disposition] = {}
        for cell, disposition in self.rows.items():
            typed_cell = self._validate_cell(cell)
            self._validate_disposition(typed_cell, disposition)
            rows_snapshot[typed_cell] = disposition
        frozen_rows = _FrozenTotalizationRows(rows_snapshot)
        object.__setattr__(
            self,
            "rows",
            frozen_rows,
        )
        self._validate_disposition(None, self.default)

    @staticmethod
    def _validate_cell(cell: tuple[StructuralAction, FailureClass] | Sequence[StructuralAction | FailureClass]) -> tuple[StructuralAction, FailureClass]:
        return _validate_totalization_cell(cell)

    @staticmethod
    def _validate_disposition(
        cell: tuple[StructuralAction, FailureClass] | None,
        disposition: Disposition,
    ) -> None:
        _validate_totalization_disposition(cell, disposition)

    def lookup(
        self, action: StructuralAction, failure_class: FailureClass
    ) -> Disposition:
        """The θ disposition for ``(action, failure_class)``.

        Returns the declared row for the cell, or ``default`` (the §2.3 strict
        default) for any unlisted cell — the table is total over the grid.
        """
        cell = self._validate_cell((action, failure_class))
        # Re-validate the live fields at every semantic read.  The dataclass is
        # frozen, but ``object.__setattr__`` can still forge a field after
        # construction; a forged disposition must never become replay policy.
        default = _validate_totalization_disposition(None, self.default)
        if type(self.rows) is not _FrozenTotalizationRows:
            raise TypeError(
                "TotalizationTable.rows must remain an exact immutable rows carrier"
            )
        for row_cell, disposition in self.rows.items():
            typed_cell = _validate_totalization_cell(row_cell)
            _validate_totalization_disposition(typed_cell, disposition)
        return self.rows.get(cell, default)
