"""The within-work totality LENS — a THIRD verdict axis (design §23, §23.x §24.1).

Today the checker reports two orthogonal axes: ``integrity`` (did the bytes /
roots / structure verify) × ``certification`` (the legal quality of a clean
pass). This module adds the third, orthogonal to both:

    **totality** — is this a COMPLETE account of the work's own declared universe?

Integrity says *nothing was tampered*; certification says *the legal assertion
is clean / qualified / blocked*; **totality says nothing was silently omitted.**
This is *täyslaskenta* (full accounting) lifted to the package boundary: the pack
must account for everything it touches, or name precisely — with a TYPE — what it
cannot.

**The relativity principle (design §23.x, load-bearing).** Totality is NEVER
"this contains all law." It is "this is a complete account **relative to the
work's own declared universe**" — the address-tree the pack itself carries in
``base/`` and the selection universe it commits to in ``state/``. A within-work
``TOTAL`` verdict makes no claim about whether the corpus contains every work;
that is the *corpus*-level totality (``lawvm.corpus_totality.v0``), a separate
object with its own ``closed_world_claim``.

The verdict vocabulary is:

* ``TOTAL`` — every addressable node is owned by a selection entry, every
  provision is classified into exactly one coverage class with no unclassified
  remainder, and there are no residuals (a fully clean, gap-free account);
* ``TOTAL_WITH_RESIDUALS`` — the same completeness, but typed residuals exist
  (every gap is named + typed + owned). A qualified totality, never silently
  ``TOTAL``;
* ``INCOMPLETE`` — a SILENT gap was found: an addressable node with neither a
  selection entry nor a typed non-selection reason, an unclassified coverage
  remainder, or an untyped residual. A pack that cannot prove totality MUST say
  so — the same fail-loud principle the engine enforces, now a portable,
  server-lessly-checkable property of the distributed artifact.

At RC0, positive ``TOTAL`` / ``TOTAL_WITH_RESIDUALS`` activation is deferred.
The checker can independently anchor selected-address ownership, but no
checker-owned universe yet proves that every residual and coverage row was
retained. A clean observed proof layer therefore remains ``NOT_COMPUTED``;
independently detected contradictions still yield ``INCOMPLETE``.

The lens is computed from the pack rows only after the checker has independently
verified their exact selection universe against an out-of-pack trust anchor —
no new producer-emitted object is required for the within-work verdict (the
``corpus_totality`` object is the corpus-level companion). It reuses the L0.6
``selection_universe`` idea (rows == declared universe) and extends it from
"rows match the declared universe" to "the verified universe itself covers
every addressable node in the address tree. Typed non-selection ownership is
also deferred until it has a checker-owned proof lane."
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.selection_certification_rc import (
    SelectionUniverseVerificationResultRC0,
    SelectionUniverseVerificationStatusRC0,
)

# --------------------------------------------------------------------------- #
# The totality verdict + its typed shortfalls.                                #
# --------------------------------------------------------------------------- #


class TotalityVerdict(enum.Enum):
    """The third lens (design §23) — orthogonal to integrity × certification.

    ``TOTAL`` / ``TOTAL_WITH_RESIDUALS`` are the two complete states (the latter
    qualified by typed, owned gaps), but positive activation is deferred at
    RC0 pending an independently owned proof-row universe. ``INCOMPLETE`` means
    a SILENT gap was found
    (an unowned addressable node, an unclassified coverage remainder, or an
    untyped residual). ``NOT_COMPUTED`` is emitted when the pack carries no
    within-work address tree / selection layer to compute totality over (e.g. a
    corpus-only shared-leaf pack), exactly as ``certification`` is
    ``NOT_COMPUTED`` when there is no legal-state detail to fold.
    """

    TOTAL = "TOTAL"
    TOTAL_WITH_RESIDUALS = "TOTAL_WITH_RESIDUALS"
    INCOMPLETE = "INCOMPLETE"
    NOT_COMPUTED = "NOT_COMPUTED"


class TotalityShortfallCode(enum.Enum):
    """The closed set of totality shortfalls (the self-evidencing ``code``).

    Each is a distinct way a pack fails to be a complete account; every one is
    a SILENT-gap finding (design §23) and forces ``INCOMPLETE``.
    """

    # An addressable node in base/ with no selection entry AND no typed reason.
    UNOWNED_ADDRESSABLE_NODE = "UNOWNED_ADDRESSABLE_NODE"
    # A checker-derived owned address is absent from the retained base tree.
    OWNED_ADDRESS_NOT_ADDRESSABLE = "OWNED_ADDRESS_NOT_ADDRESSABLE"
    # A provision left in no coverage class (unclassified remainder).
    UNCLASSIFIED_COVERAGE_REMAINDER = "UNCLASSIFIED_COVERAGE_REMAINDER"
    # A residual with no ``kind`` (a silent / untyped drop).
    UNTYPED_RESIDUAL = "UNTYPED_RESIDUAL"


@dataclass(frozen=True, slots=True)
class TotalityShortfall:
    """One self-evidencing totality shortfall (memory ``diagnostics_self_evidencing``).

    ``subject`` carries the offending address / coverage tag / residual id; the
    ``detail`` embeds the offending value text so the finding is readable without
    the source. Mirrors :class:`lawvm.substrate.checker.TypedViolation`.
    """

    code: TotalityShortfallCode
    criterion: str
    subject: str
    detail: str

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "criterion": self.criterion,
            "subject": self.subject,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class TotalityResult:
    """The totality lens output (folded into the checker's verdict, design §23).

    Carries the verdict + the typed shortfalls + the three criterion sub-results
    (each a small audit count) so a UI can show *why* a pack is not ``TOTAL``,
    not just *that* it is. ``residual_kinds`` is the sorted, deduped set of typed
    residual kinds observed. ``typed_non_selection_nodes`` remains a reserved
    wire field and is zero until that ownership lane has a checker-owned proof.
    """

    verdict: TotalityVerdict
    shortfalls: tuple[TotalityShortfall, ...] = ()
    addressable_nodes: int = 0
    owned_nodes: int = 0
    typed_non_selection_nodes: int = 0
    residual_count: int = 0
    residual_kinds: tuple[str, ...] = ()
    coverage_classes: tuple[str, ...] = ()

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "verdict": self.verdict.value,
            "shortfalls": [s.to_canonical_dict() for s in self.shortfalls],
            "addressable_nodes": self.addressable_nodes,
            "owned_nodes": self.owned_nodes,
            "typed_non_selection_nodes": self.typed_non_selection_nodes,
            "residual_count": self.residual_count,
            "residual_kinds": list(self.residual_kinds),
            "coverage_classes": list(self.coverage_classes),
        }


# --------------------------------------------------------------------------- #
# Vocabulary.                                                                  #
# --------------------------------------------------------------------------- #

# The four coverage classes a total pack partitions every provision into
# (design §23: "every provision falls in exactly one class — owned / benign /
# residual / violation — with no unclassified remainder").
COVERAGE_CLASSES: frozenset[str] = frozenset(
    {"owned", "benign", "residual", "violation"}
)

_SCHEMA_ADDRESS_NODE = "lawvm.address_node.v1"
_SCHEMA_RESIDUAL = "lawvm.residual.v1"
_SCHEMA_COVERAGE = "lawvm.coverage_row.v1"


def _bodies(rows: Sequence[Mapping[str, JsonValue]], schema: str) -> list[Mapping[str, JsonValue]]:
    out: list[Mapping[str, JsonValue]] = []
    for row in rows:
        body = row.get("object")
        if isinstance(body, Mapping):
            typed = cast(Mapping[str, JsonValue], body)
            if typed.get("schema") == schema:
                out.append(typed)
    return out


# --------------------------------------------------------------------------- #
# The lens.                                                                    #
# --------------------------------------------------------------------------- #


def _compute_totality_observation(
    base_rows: Sequence[Mapping[str, JsonValue]],
    proof_rows: Sequence[Mapping[str, JsonValue]],
    *,
    selection_universe_verification: SelectionUniverseVerificationResultRC0,
) -> TotalityResult:
    """Analyze totality inputs supplied by the trusted checker path.

    This private helper is not an authority boundary. Its typed prerequisite is
    publicly constructible for tests; only :meth:`Checker.check` obtains the
    result from live L1 verification and may publish the returned verdict.

    Three orthogonal criteria, each a silent-gap fire drill (design §23):

    1. **universe-completeness (level D, the core):** every ``address_node`` in
       ``base/`` must be OWNED by the checker-derived exact-universe result —
       selected at that ``address_id``. Typed non-selection is deliberately
       deferred until a checker-owned proof lane exists for it. A node outside
       the verified selected-address channel is a silent gap →
       ``UNOWNED_ADDRESSABLE_NODE`` → INCOMPLETE. This extends the L0.6
       "rows == declared universe" check to "the declared universe covers the
       address tree."
    2. **coverage-exhaustiveness:** every coverage_row's ``coverage_class`` is one
       of the four closed classes; an unknown / blank class is an unclassified
       remainder → ``UNCLASSIFIED_COVERAGE_REMAINDER`` → INCOMPLETE.
    3. **residual-typedness:** every ``residual`` carries a non-empty ``kind``; an
       untyped residual is a silent drop → ``UNTYPED_RESIDUAL`` → INCOMPLETE.
       Typed residuals are reported, but cannot prove that the producer omitted
       none of their peers.

    Address-ownership analysis requires the checker-derived selection universe
    to be ``VERIFIED_EXACT``. Pack-authored
    ``selection_status`` strings are cached projections, not ownership proof;
    without the checker-local exact-universe result this lens is
    ``NOT_COMPUTED``. A pack with no address tree is likewise
    ``NOT_COMPUTED`` unless the verified ownership result names retained
    addresses, in which case their disappearance is an explicit
    ``INCOMPLETE`` contradiction.
    """
    address_nodes = _bodies(base_rows, _SCHEMA_ADDRESS_NODE)
    residuals = _bodies(proof_rows, _SCHEMA_RESIDUAL)
    coverage_rows = _bodies(proof_rows, _SCHEMA_COVERAGE)

    ownership_verified = (
        type(selection_universe_verification)
        is SelectionUniverseVerificationResultRC0
    )
    if not ownership_verified:
        return TotalityResult(verdict=TotalityVerdict.NOT_COMPUTED)
    ownership_verified = (
        selection_universe_verification.selection_universe_status
        is SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
    )
    shortfalls: list[TotalityShortfall] = []
    addressable_ids: list[str] = []
    for node in address_nodes:
        nid = node.get("struct_node_id")
        if isinstance(nid, str):
            addressable_ids.append(nid)

    # -- (2) coverage-exhaustiveness: no unclassified remainder --------------- #
    coverage_classes_seen: set[str] = set()
    for cov in coverage_rows:
        klass = cov.get("coverage_class")
        if not isinstance(klass, str) or klass not in COVERAGE_CLASSES:
            shortfalls.append(
                TotalityShortfall(
                    code=TotalityShortfallCode.UNCLASSIFIED_COVERAGE_REMAINDER,
                    criterion="coverage_exhaustiveness",
                    subject=str(klass),
                    detail=(
                        f"coverage_row declares coverage_class {klass!r} which is not "
                        f"one of the four closed classes {sorted(COVERAGE_CLASSES)!r} "
                        f"(an unclassified remainder is a silent omission)"
                    ),
                )
            )
        elif isinstance(klass, str):
            coverage_classes_seen.add(klass)

    # -- (3) residual-typedness: every residual carries a kind ---------------- #
    residual_kinds: set[str] = set()
    for res in residuals:
        kind = res.get("kind")
        if not isinstance(kind, str) or not kind:
            rid = res.get("residual_id")
            shortfalls.append(
                TotalityShortfall(
                    code=TotalityShortfallCode.UNTYPED_RESIDUAL,
                    criterion="residual_typedness",
                    subject=str(rid) if isinstance(rid, str) else "<no residual_id>",
                    detail=(
                        "residual carries no typed ``kind`` (an untyped residual is a "
                        "SILENT DROP — every gap must be typed and owned)"
                    ),
                )
            )
        else:
            residual_kinds.add(kind)

    if not ownership_verified:
        return TotalityResult(
            verdict=(
                TotalityVerdict.INCOMPLETE
                if shortfalls
                else TotalityVerdict.NOT_COMPUTED
            ),
            shortfalls=tuple(shortfalls),
            addressable_nodes=len(addressable_ids),
            residual_count=len(residuals),
            residual_kinds=tuple(sorted(residual_kinds)),
            coverage_classes=tuple(sorted(coverage_classes_seen)),
        )

    # -- (1) universe-completeness: every addressable node owned -------------- #
    owned_by_selection = set(
        selection_universe_verification.checker_derived_selected_address_ids
    )
    owned = 0
    for nid in addressable_ids:
        if nid in owned_by_selection:
            owned += 1
        else:
            addr_path = _address_path_of(address_nodes, nid)
            shortfalls.append(
                TotalityShortfall(
                    code=TotalityShortfallCode.UNOWNED_ADDRESSABLE_NODE,
                    criterion="universe_completeness",
                    subject=nid,
                    detail=(
                        f"addressable node {addr_path!r} ({nid}) has no "
                        "checker-derived selection ownership — a SILENT GAP "
                        "(the verified universe does not cover the address tree)"
                    ),
                )
            )

    for nid in sorted(owned_by_selection - set(addressable_ids)):
        shortfalls.append(
            TotalityShortfall(
                code=TotalityShortfallCode.OWNED_ADDRESS_NOT_ADDRESSABLE,
                criterion="universe_completeness",
                subject=nid,
                detail=(
                    f"checker-derived selected address {nid!r} is absent from "
                    "the retained base address tree — the two exact populations "
                    "do not agree"
                ),
            )
        )

    # -- fold ----------------------------------------------------------------- #
    if shortfalls:
        verdict = TotalityVerdict.INCOMPLETE
    else:
        # Exact selected-address ownership is necessary but not sufficient for
        # an overall positive totality claim. No checker-owned universe yet
        # proves that the producer retained every residual and coverage row, so
        # an apparently clean observed proof layer remains NOT_COMPUTED.
        verdict = TotalityVerdict.NOT_COMPUTED

    return TotalityResult(
        verdict=verdict,
        shortfalls=tuple(shortfalls),
        addressable_nodes=len(addressable_ids),
        owned_nodes=owned,
        typed_non_selection_nodes=0,
        residual_count=len(residuals),
        residual_kinds=tuple(sorted(residual_kinds)),
        coverage_classes=tuple(sorted(coverage_classes_seen)),
    )


def _address_path_of(
    address_nodes: Sequence[Mapping[str, JsonValue]], struct_node_id: str
) -> str:
    """Best-effort human address path for a struct_node_id (self-evidencing detail)."""
    for node in address_nodes:
        if node.get("struct_node_id") == struct_node_id:
            path = node.get("address_path")
            if isinstance(path, str):
                return path
    return struct_node_id
