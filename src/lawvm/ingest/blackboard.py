"""Level-2 de-facsimile — the stigmergic (blackboard) composer (M3 keystone).

This is the §7 blackboard track. It REPLACES the fixed one-shot 2-page-window
adjudication of ``defacsimile()`` (M1) with a classic BLACKBOARD: a shared,
persisted, provenance-carrying workspace that bounded-context knowledge-source
subagents READ and POST typed marks to, iterating to a fixpoint. It is NOT a chat
agent harness — the subagents coordinate ONLY through the workspace (the marks)
and the deterministic verifier (``verify_ledger`` in ``defacsimile``).

The design (AGENTS §1.8, spec guiding principle "always intelligence, never
mechanical heuristics for the semantic call"): mechanics deterministically
PRE-SEED candidate/epistemic marks from the §3 metadata already on the simulacra;
knowledge sources (the seam adjudicator as the first, others behind the extensible
dispatch table) READ the marks in their bounded region and POST decision marks +
affordance CONTROL lines the harness acts on (PAGE / EXPAND / VIEW / NOTES /
PREFIX). The controller schedules the next source on the highest-value
UNDECIDED/OPEN/CONTESTED region; no live work is a fixpoint. A selected no-op
with unresolved work is stalled; external conditions and budget exhaustion stay
distinct. On bounded termination,
the residue is decided with what is visible — typed
``context_exhausted`` — falling back to the deterministic ``compose_pages`` claim
for that region, NEVER a silent drop.

The journal is CONTENT-ADDRESSED and append-mostly: the same simulacra ⇒ a
byte-identical journal ⇒ a byte-identical ledger (the determinism-firewall
discipline). ``verify_ledger`` remains the hard gate — a failed model ledger never
reaches output; the promoted ledger is re-verified and, on failure, the whole
region degrades to the deterministic fallback.

SEAM NORM (architecture review, non-negotiable): **Level 1 owns BYTES (what text a
region contains); Level 2 owns ARRANGEMENT (which nodes survive, in what order).
Level 2 may NEVER originate or alter text.** The fold copies node text VERBATIM (a
REJOIN is exact concatenation); ``verify_ledger``'s word-multiset containment
MECHANICALLY enforces this. Two consequences:
  * The composer DETECTS a garble (a ``GARBLE`` routing mark) but NEVER repairs it —
    a garble is a FINDING routed BACK to Level 1's §8 re-read (through the existing
    ``ExtractionAssertion`` → ``core.source_document.adjudication`` kernel), which
    mints a NEW versioned simulacrum; then the cheap cached fold re-runs. There is
    NO "visual transcriber" subagent (it would originate off-simulacrum text and
    ``verify_ledger`` check 4 must reject it).
  * ``VIEW`` is a DETECTION-ONLY context read; it can inform a GARBLE finding but
    never originates composed text.

The composer's real residual value (after conservative M1 + §8) is narrow and is
delivered as small verifiable increments: (a) 3+-page structures (multi-page
tables) via the bounded ``EXPAND`` affordance + the carried-open-tail fold; (b)
``CONTESTED`` resolution. Plus an ESCALATE lane (below).

ESCALATE = a first-class conditions-and-restarts lane (spec §10.1): an unexpected,
out-of-vocabulary concern is SIGNALED (the signaler does not unwind — it stays live
carrying resume state + the RESTARTS it offers as data) and routed UP (composer →
orchestrator → human, the terminal handler); the chosen ``(condition, restart,
handler)`` resolution is journaled for byte-identical replay. Never swallowed.

FROZEN §5.5 carriers (``DeFacsimileClaim`` / ``DeFacsimileOp`` / ``SpanRef``) are
extended ONLY additively — every new type here is a NEW dataclass, never a
field-mutation of a frozen one; ``DeFacsimileClaim`` NEVER carries corrected text.
"""
import hashlib
import json
from dataclasses import dataclass, field, replace
from enum import Enum
from collections.abc import Callable, Iterable, Mapping, Sequence
from itertools import chain

from typing import override

from lawvm.core.source_document.anchors import BBox, SourceAnchor
from lawvm.core.source_document.extraction import SourceManifestation
from lawvm.core.source_document.ir import AssuranceTier, SourceDocumentNode
from lawvm.ingest.defacsimile import (
    DeFacsimileClaim,
    DeFacsimileLedger,
    DeFacsimileOp,
    DeFacsimiledDocument,
    DE_FACSIMILE_JSON_SEQUENCE_RULE_ID,
    _json_int_field,
    _deterministic_fallback_ledger,
    _json_int_sequence,
    _json_mapping,
    _json_sequence,
    _json_string_field,
    _json_string_sequence,
    apply_ledger,
    verify_ledger,
)
from lawvm.ingest.metadata import decode_metadata
from lawvm.ingest.simulacrum import PageSimulacrum, SpanRef

RegionKey = tuple[tuple[int, tuple[int, ...]], ...]

def _json_region_key(value: object) -> tuple[int, tuple[int, ...]]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise TypeError(
            "region key must be [page_num, node_path]; "
            f"rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
        )
    page_num, node_path = value
    if type(page_num) is not int or page_num < 0:
        raise TypeError(
            "region key page_num must be a non-negative exact int; "
            f"rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
        )
    if not isinstance(node_path, (list, tuple)):
        raise TypeError(
            "region key node_path must be a JSON array; "
            f"rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
        )
    path: list[int] = []
    for index, child_index in enumerate(node_path):
        if type(child_index) is not int or child_index < 0:
            raise TypeError(
                "region key node_path entries must be non-negative exact ints; "
                f"index={index}; rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
            )
        path.append(child_index)
    return page_num, tuple(path)


# --------------------------------------------------------------------------- #
# Mark vocabulary (§7.1). Three families keyed by a SpanRef REGION.           #
# --------------------------------------------------------------------------- #


class MarkKind(Enum):
    """The typed marks a knowledge source may post to the workspace.

    CANDIDATE family (a surfaced possibility, decided later):
      * ``DROP_Q`` / ``DEDUP_Q`` / ``REJOIN_Q`` / ``KEEP_Q`` / ``REORDER_Q`` /
        ``FURNITURE_Q`` — a candidate op the region MIGHT warrant.

    DECISION family (a resolved call → promoted to a ``DeFacsimileClaim``):
      * ``DECIDE_DROP`` / ``DECIDE_DEDUP`` / ``DECIDE_REJOIN`` / ``DECIDE_KEEP`` /
        ``DECIDE_REORDER``.

    EPISTEMIC family (the region's live status):
      * ``OPEN`` — needs more work (e.g. an unresolved continuation chain).
      * ``CONTESTED`` — two sources posted conflicting decisions.
      * ``DEFER`` — a source asked to be re-scheduled with more context.

    ROUTING family (a finding that leaves the composer — NEVER a repair; the
    composer detects, it does not correct — SEAM NORM: L2 owns arrangement, never
    bytes):
      * ``GARBLE`` — a freeform-flagged region (math / image-baked / garbled). This
        is a FINDING routed BACK to Level 1: it triggers the §8 re-read (which
        produces a NEW versioned simulacrum, then the cheap cached fold re-runs).
        The blackboard may DETECT a garble; it may NOT repair it.
      * ``ESCALATE`` — an UNEXPECTED concern the typed vocabulary can't express
        (out-of-scope defect, contradiction, "this looks like a Level-1 problem").
        Routes UPWARD (composer → orchestrator → human) and is NEVER silently
        swallowed — a first-class lane distinct from claims/findings.

    Serialization uses the descriptive ``.value`` label (the LLM-guide rule:
    internal codes never leak; the journal blob carries descriptive labels).
    """

    # candidate
    DROP_Q = "candidate_drop"
    DEDUP_Q = "candidate_dedup"
    REJOIN_Q = "candidate_rejoin"
    KEEP_Q = "candidate_keep"
    REORDER_Q = "candidate_reorder"
    FURNITURE_Q = "candidate_furniture"
    # decision
    DECIDE_DROP = "decide_drop"
    DECIDE_DEDUP = "decide_dedup"
    DECIDE_REJOIN = "decide_rejoin"
    DECIDE_KEEP = "decide_keep"
    DECIDE_REORDER = "decide_reorder"
    # epistemic
    OPEN = "open"
    CONTESTED = "contested"
    DEFER = "defer"
    # routing (leaves the composer — never a repair)
    GARBLE = "garble"
    ESCALATE = "escalate"

    @override
    def __str__(self) -> str:
        return self.value


_CANDIDATE_KINDS = frozenset(
    {
        MarkKind.DROP_Q,
        MarkKind.DEDUP_Q,
        MarkKind.REJOIN_Q,
        MarkKind.KEEP_Q,
        MarkKind.REORDER_Q,
        MarkKind.FURNITURE_Q,
    }
)
_DECISION_KINDS = frozenset(
    {
        MarkKind.DECIDE_DROP,
        MarkKind.DECIDE_DEDUP,
        MarkKind.DECIDE_REJOIN,
        MarkKind.DECIDE_KEEP,
        MarkKind.DECIDE_REORDER,
    }
)
_EPISTEMIC_KINDS = frozenset(
    {MarkKind.OPEN, MarkKind.CONTESTED, MarkKind.DEFER}
)
# ROUTING marks LEAVE the composer (a finding routed elsewhere, never an in-tree
# repair). GARBLE → back to Level 1 (§8 re-read); ESCALATE → up to orchestrator/
# human. Neither is a decision; neither originates or alters composed text.
_ROUTING_KINDS = frozenset({MarkKind.GARBLE, MarkKind.ESCALATE})

# Which decision mark a resolved op promotes from.
_OP_TO_DECISION = {
    DeFacsimileOp.DROP_FURNITURE: MarkKind.DECIDE_DROP,
    DeFacsimileOp.DEDUP_SEAM: MarkKind.DECIDE_DEDUP,
    DeFacsimileOp.REJOIN: MarkKind.DECIDE_REJOIN,
    DeFacsimileOp.KEEP: MarkKind.DECIDE_KEEP,
    DeFacsimileOp.REORDER: MarkKind.DECIDE_REORDER,
}


@dataclass(frozen=True, slots=True)
class Mark:
    """One typed, provenance-carrying mark over a region (§7.1).

    ``region`` is the tuple of ``SpanRef`` the mark is about (a candidate/decision
    over one or more nodes; an epistemic mark over the region it applies to).
    ``producer_id`` + ``round`` + ``evidence_refs`` + ``rationale`` make every mark
    auditable and reversible — the workspace is append-mostly, never a silent
    overwrite. A promoted decision may carry the concrete ``DeFacsimileClaim`` it
    stands for (so the controller can lift the ledger straight off the journal).
    """

    kind: MarkKind
    region: tuple[SpanRef, ...]
    producer_id: str
    round: int
    evidence_refs: tuple[SpanRef, ...] = ()
    rationale: str = ""
    claim: DeFacsimileClaim | None = None
    # Present only on an ESCALATE mark: the full condition carrier (restarts as
    # data, resume state, suggested owner). A CONDITION stays live until a handler
    # picks a restart (journaled as an ``EscalationResolution``).
    escalation: Escalation | None = None
    resolves: tuple[str, ...] = ()

    @property
    def mark_id(self) -> str:
        return hashlib.sha256(b"lawvm.blackboard.mark.v1\0" + _assertion_bytes(self, include_round=True)).hexdigest()

    @property
    def region_key(self) -> RegionKey:
        """Order-independent canonical identity of the region (for grouping)."""
        return tuple(sorted((r.page_num, r.node_path) for r in self.region))


# --------------------------------------------------------------------------- #
# Escalation as a CONDITION (conditions-and-restarts, spec §10.1).             #
# --------------------------------------------------------------------------- #


# The condition / restart carriers (``Restart`` / ``OwnerLevel`` / ``Escalation`` /
# ``EscalationResolution``) are LEVEL-NEUTRAL (a Level-1 reader, the composer, or the
# orchestrator may each signal / handle one), so they live in ``lawvm.ingest.conditions``
# and are re-exported here VERBATIM — every existing ``from lawvm.ingest.blackboard
# import Escalation`` (etc.) keeps working unchanged.
from lawvm.ingest.conditions import (  # noqa: E402,F401
    Escalation,
    EscalationResolution,
    OwnerLevel,
    Restart,
)


# --------------------------------------------------------------------------- #
# Affordance dispatch (§7.2) — the typed, EXTENSIBLE control-line table.       #
# --------------------------------------------------------------------------- #


class AffordanceKind(Enum):
    """The control lines a knowledge source emits and the harness ACTS on.

    READS (bounded by budget):
      * ``PAGE`` — request one page's blocks be rendered into the next prompt.
      * ``EXPAND`` — widen the region window to pages [lo, hi] (``max_context_pages``).
        THE keystone increment: a multi-page (3+) table is joined by EXPANDing the
        seam window across the carried-open table tail.
      * ``VIEW`` — request a rasterized crop of a page bbox (``max_views``). A
        DETECTION-ONLY context read: the crop can inform a GARBLE finding but NEVER
        originates composed text (SEAM NORM — L2 owns arrangement, never bytes).
      * ``NOTES`` — read the notes already posted on a region.
      * ``PREFIX`` — read the reduced-so-far document prefix (running context).
    WRITES:
      * ``NOTE`` — post a free note onto a region (shared scratch).
      * ``DEFER`` — ask to be re-scheduled with more context.
      * ``ESCALATE`` — raise an UNEXPECTED, out-of-vocabulary concern UP the stack
        (composer → orchestrator → human); a first-class lane, never swallowed.
    """

    PAGE = "page"
    EXPAND = "expand"
    VIEW = "view"
    NOTES = "notes"
    PREFIX = "prefix"
    NOTE = "note"
    DEFER = "defer"
    ESCALATE = "escalate"


@dataclass(frozen=True, slots=True)
class AffordanceRequest:
    """A parsed control line: the kind + its positional args + optional bbox.

    ``args`` are the raw string tokens after the verb (page numbers, ids); ``bbox``
    is the optional 4-float region for a ``VIEW``. The harness dispatches on
    ``kind`` through ``AFFORDANCE_DISPATCH`` — an extensible table, so a new
    affordance is one registration, not a control-flow edit.
    """

    kind: AffordanceKind
    args: tuple[str, ...] = ()
    # VIEW coordinates: PDF points, origin bottom-left; never normalized or
    # implicitly copied from SourceAnchor's differently framed bbox.
    bbox: tuple[float, float, float, float] | None = None
    page_num: int | None = None
    note_text: str = ""


@dataclass(frozen=True, slots=True)
class BlackboardBudget:
    """The bounded-context budget (§7.2). Every read affordance is rate-limited.

    Defaults are conservative — the composer is input-heavy / output-sparse; a
    source should rarely need to VIEW or EXPAND. ``max_rounds`` bounds the whole
    controller loop so a pathological non-fixpoint terminates.
    """

    max_context_pages: int = 4
    max_expansions: int = 2
    max_views: int = 3
    max_rounds: int = 8

    def __post_init__(self) -> None:
        for value in (self.max_context_pages, self.max_expansions, self.max_views, self.max_rounds):
            if type(value) is not int or value < 0:
                raise ValueError("blackboard budgets must be non-negative exact integers")


@dataclass
class BudgetLedger:
    """Mutable per-run tally of consumed budget (checked before each read)."""

    expansions_used: int = 0
    views_used: int = 0  # actual crop attempts; successful observations are separate
    pages_read: int = 0

    def can_expand(self, budget: BlackboardBudget) -> bool:
        return self.expansions_used < budget.max_expansions

    def can_view(self, budget: BlackboardBudget) -> bool:
        return self.views_used < budget.max_views

    def can_page(self, budget: BlackboardBudget) -> bool:
        return self.pages_read < budget.max_context_pages


# --------------------------------------------------------------------------- #
# The workspace journal (§7.1) — append-mostly, content-addressed.            #
# --------------------------------------------------------------------------- #


@dataclass
class Workspace:
    """The shared blackboard: the ordered mark journal + the notes scratch.

    Append-mostly (a mark is never mutated in place; a decision SUPERSEDES a
    candidate by being posted; exact resolution references close its named
    conflict). ``notes`` is the free-note scratch a NOTE affordance writes / a NOTES
    affordance reads. ``digest`` is content-addressed over the whole journal so the
    same simulacra ⇒ a byte-identical workspace.
    """

    marks: list[Mark] = field(default_factory=list)
    notes: dict[RegionKey, list[str]] = field(
        default_factory=dict
    )
    # region_key → the set of extra page numbers an EXPAND affordance widened the
    # region's window to (the multi-page-table carried-open-tail increment). Persisted
    # so a re-scheduling of the region sees the widened window.
    expansions: dict[RegionKey, list[int]] = field(
        default_factory=dict
    )
    # The journaled (condition, chosen_restart, handler) resolutions — a cache-HIT
    # re-run replays the same resolution byte-identically (conditions-and-restarts).
    resolutions: list["EscalationResolution"] = field(default_factory=list)
    round: int = 0

    def post(self, mark: Mark) -> bool:
        """Retain changed assertions; only an identical payload is a retry.

        Observation round is excluded from retry equality, but retained in the
        original mark's intrinsic ID when a later decision cites it.
        """
        _validate_decision(mark, None)
        assertion = _assertion_bytes(mark)
        ident = (mark.kind, mark.region_key, mark.producer_id)
        for existing in self.marks:
            if (existing.kind, existing.region_key, existing.producer_id) == ident:
                if _assertion_bytes(existing) == assertion:
                    return False
        if mark.kind in _DECISION_KINDS:
            _active_decisions(chain(self.marks, (mark,)))
        self.marks.append(mark)
        return True

    def conflict_refs(self, region: tuple[SpanRef, ...]) -> tuple[str, ...]:
        active = _active_decisions(self.marks)
        key = _region_key(region)
        candidates = active.get(key, [])
        if len({m.claim for m in candidates}) < 2:
            return ()
        return tuple(m.mark_id for m in candidates)

    def add_note(self, region: tuple[SpanRef, ...], text: str) -> None:
        key = tuple(sorted((r.page_num, r.node_path) for r in region))
        notes = self.notes.setdefault(key, [])
        if text not in notes:
            notes.append(text)

    def notes_for(self, region: tuple[SpanRef, ...]) -> tuple[str, ...]:
        key = tuple(sorted((r.page_num, r.node_path) for r in region))
        return tuple(self.notes.get(key, ()))

    def add_expansion(self, region: tuple[SpanRef, ...], pages: Sequence[int]) -> None:
        key = tuple(sorted((r.page_num, r.node_path) for r in region))
        cur = self.expansions.setdefault(key, [])
        for p in pages:
            if p not in cur:
                cur.append(p)
        cur.sort()

    def expansion_for(self, region: tuple[SpanRef, ...]) -> tuple[int, ...]:
        key = tuple(sorted((r.page_num, r.node_path) for r in region))
        return tuple(self.expansions.get(key, ()))

    def signal_escalation(self, condition: "Escalation") -> bool:
        """SIGNAL an escalation CONDITION onto the journal (does NOT unwind).

        The condition stays live (carrying its ``resume_state`` + offered
        ``restarts``) until a handler resolves it. Idempotent per
        (producer, region, expectation). Returns whether it was newly signaled.
        """
        return self.post(
            Mark(
                kind=MarkKind.ESCALATE,
                region=condition.region,
                producer_id=condition.origin_producer,
                round=self.round,
                rationale=condition.rationale or condition.violated_expectation,
                escalation=condition,
            )
        )

    def resolve_escalation(
        self, condition: "Escalation", chosen_restart: "Restart", handler: "OwnerLevel"
    ) -> None:
        """HANDLE a signaled condition by choosing one of its offered restarts.

        Journals the ``(condition, chosen_restart, handler)`` triple so a cache-HIT
        re-run replays the SAME resolution. Fail-loud if the chosen restart is not
        one the signaler offered (a handler may only pick an offered restart).
        """
        if condition not in {m.escalation for m in self.marks if m.kind is MarkKind.ESCALATE}:
            raise ValueError("cannot resolve an unsignaled condition; rule_id=blackboard.escalation_binding")
        if chosen_restart not in condition.restarts:
            raise ValueError(
                f"restart {chosen_restart} not offered by the condition "
                f"(offered: {[str(r) for r in condition.restarts]})"
            )
        self.resolutions.append(
            EscalationResolution(
                condition=condition, chosen_restart=chosen_restart, handler=handler
            )
        )

    def unhandled_escalations(self) -> tuple["Escalation", ...]:
        """The signaled conditions with NO journaled resolution (surfaced upward).

        A condition with no resolution is UNHANDLED — routed up until the terminal
        (human) handler picks a restart; NEVER silently swallowed.
        """
        signaled = {m.escalation for m in self.marks if m.kind is MarkKind.ESCALATE and m.escalation is not None}
        for resolution in self.resolutions:
            if resolution.condition not in signaled or resolution.chosen_restart not in resolution.condition.restarts:
                raise ValueError("resolution does not bind a signaled offered restart; rule_id=blackboard.escalation_binding")
        resolved = {r.condition for r in self.resolutions}
        out: list["Escalation"] = []
        for m in self.marks:
            if m.kind is MarkKind.ESCALATE and m.escalation is not None:
                if m.escalation not in resolved:
                    out.append(m.escalation)
        return tuple(out)

    def marks_for_region(
        self, region_key: RegionKey
    ) -> list[Mark]:
        return [m for m in self.marks if m.region_key == region_key]

    def digest(self) -> str:
        """Content-address the whole journal (sorted-keys JSON → SHA-256)."""
        return hashlib.sha256(serialize_workspace(self)).hexdigest()


# --------------------------------------------------------------------------- #
# Deterministic mark pre-seeding (§7.1) from the §3 metadata.                  #
# --------------------------------------------------------------------------- #

# band_count at/above which a node is pre-seeded FURNITURE? (a running header
# recurs across the document — the §3 recurrence affordance).
_FURNITURE_BAND_THETA = 2

# Freeform reasons that pre-seed a GARBLE? epistemic mark.
_GARBLE_REASONS = frozenset({"math", "image_baked", "garbled_source"})

_PRESEED_PRODUCER = "preseed:metadata"


def _open_continuation_crosses_edge(
    prev_page: PageSimulacrum, next_page: PageSimulacrum
) -> tuple[SpanRef, SpanRef] | None:
    """Does an open continuation cue-chain cross the page edge between two pages?

    The last body node of ``prev_page`` ending WITHOUT terminal punctuation and the
    first body node of ``next_page`` starting lower-case is an OPEN continuation
    across the seam (a mid-sentence paragraph split at the page edge). Returns the
    (tail, head) SpanRef pair, or ``None`` when no such cue-chain exists.
    """
    tail: tuple[int, SourceDocumentNode] | None = None
    for top_idx, node in enumerate(prev_page.nodes):
        meta = decode_metadata(node.attrs)
        if meta.furniture or not node.text.strip():
            continue
        tail = (top_idx, node)
    if tail is None:
        return None
    head: tuple[int, SourceDocumentNode] | None = None
    for top_idx, node in enumerate(next_page.nodes):
        meta = decode_metadata(node.attrs)
        if meta.furniture or not node.text.strip():
            continue
        head = (top_idx, node)
        break
    if head is None:
        return None
    tail_meta = decode_metadata(tail[1].attrs)
    head_meta = decode_metadata(head[1].attrs)
    # An open cue-chain: the tail does NOT end on terminal punctuation AND the head
    # starts lower-case (a genuine mid-sentence split). Both cues must fire — a
    # single cue is not enough to call the seam OPEN.
    if not tail_meta.ends_terminal and head_meta.starts_lower:
        return (
            SpanRef(prev_page.page_num, (tail[0],)),
            SpanRef(next_page.page_num, (head[0],)),
        )
    return None


def preseed_workspace(simulacra: Sequence[PageSimulacrum]) -> Workspace:
    """Deterministically pre-seed the workspace from the §3 simulacra metadata.

    Three seed rules (spec §7.1):
      1. ``rec.band_count >= θ`` → ``FURNITURE?`` candidate on that node.
      2. ``freeform.reason ∈ {math, image_baked, garbled_source}`` → ``GARBLE``
         epistemic mark on that node.
      3. an OPEN continuation cue-chain crossing a page edge → ``OPEN`` on the
         (tail, head) seam pair.

    Pure — the same simulacra always seed the same workspace (round 0).
    """
    ws = Workspace()
    for p in simulacra:
        for top_idx, node in enumerate(p.nodes):
            meta = decode_metadata(node.attrs)
            ref = SpanRef(p.page_num, (top_idx,))
            if meta.band_count is not None and meta.band_count >= _FURNITURE_BAND_THETA:
                ws.post(
                    Mark(
                        kind=MarkKind.FURNITURE_Q,
                        region=(ref,),
                        producer_id=_PRESEED_PRODUCER,
                        round=0,
                        rationale=f"rec.band_count={meta.band_count} >= {_FURNITURE_BAND_THETA}",
                    )
                )
            if meta.freeform_reason in _GARBLE_REASONS:
                ws.post(
                    Mark(
                        kind=MarkKind.GARBLE,
                        region=(ref,),
                        producer_id=_PRESEED_PRODUCER,
                        round=0,
                        rationale=f"freeform.reason={meta.freeform_reason}",
                    )
                )
    pages = list(simulacra)
    for prev, nxt in zip(pages, pages[1:], strict=False):
        seam = _open_continuation_crosses_edge(prev, nxt)
        if seam is not None:
            ws.post(
                Mark(
                    kind=MarkKind.OPEN,
                    region=seam,
                    producer_id=_PRESEED_PRODUCER,
                    round=0,
                    rationale="open continuation cue-chain crosses page edge",
                )
            )
    return ws


# --------------------------------------------------------------------------- #
# Knowledge-source protocol (§7.3) — a bounded single-purpose subagent.        #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class SourceOutput:
    """What a knowledge source returns for ONE scheduled region.

    ``marks`` are the typed marks it posts (candidate / decision / epistemic);
    ``affordances`` are the control lines the harness must act on before the source
    can decide (READs) or that mutate the workspace (WRITEs). A source that fully
    decides its region posts a DECISION mark and no live epistemic mark.
    """

    marks: tuple[Mark, ...] = ()
    affordances: tuple[AffordanceRequest, ...] = ()


class KnowledgeSource:
    """Base class for a bounded single-purpose blackboard knowledge source (§7.3).

    A source is scheduled on ONE region; it READs the marks + notes visible for
    that region and POSTs typed marks + affordance control lines. It coordinates
    with other sources ONLY through the workspace — never by direct call. Concrete
    sources: the seam adjudicator (below), plus the furniture classifier / visual
    transcriber / chain-closer / contest-resolver (some DEFERRED, see §7.3).
    """

    source_id: str = "knowledge_source"

    def wants(self, workspace: Workspace, region_key: RegionKey) -> bool:
        """Is this source applicable to the scheduled region? (default: yes)."""
        return True

    def run(
        self,
        workspace: Workspace,
        region: tuple[SpanRef, ...],
        simulacra: Sequence[PageSimulacrum],
        *, views: Sequence[ViewObservation] = (),
    ) -> SourceOutput:
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# The affordance dispatch table (§7.2) — typed, extensible.                    #
# --------------------------------------------------------------------------- #

# A crop function has the FROZEN signature of ``visual.render_region_crop``:
#   (manifestation, page_num, bbox, dpi) -> bytes
CropFn = Callable[[object, int, BBox, int], bytes]


@dataclass(frozen=True, slots=True)
class ViewFailure:
    """Typed witness for a detection-only VIEW affordance failure."""

    page_num: int
    region: tuple[SpanRef, ...]
    detail: str
    rule_id: str = "lawvm_blackboard_view_failed"

    def __post_init__(self) -> None:
        object.__setattr__(self, "detail", self.detail[:400])
        object.__setattr__(self, "rule_id", self.rule_id[:120])

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "page_num": self.page_num,
            "region": tuple((ref.page_num, ref.node_path) for ref in self.region),
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ViewObservation:
    """Run-local detection image; bbox is PDF points, origin bottom-left.

    The renderer's operational frame differs from SourceAnchor's generic bbox
    convention. These coordinates come only from an explicit VIEW control line.
    Original page objects are shared, never a second source representation.
    """
    region: tuple[SpanRef, ...]
    page: PageSimulacrum
    source_artifact_digest: str
    bbox: BBox
    dpi: int
    png: bytes

    def __post_init__(self) -> None:
        if type(self.png) is not bytes or not self.png:
            raise ValueError("VIEW must produce nonempty PNG bytes")
        if self.bbox.x1 <= self.bbox.x0 or self.bbox.y1 <= self.bbox.y0:
            raise ValueError("VIEW requires a positive explicit PDF-point crop")
        if type(self.dpi) is not int or self.dpi <= 0:
            raise ValueError("VIEW DPI must be a positive exact integer")
        digests = {node.anchor.artifact_digest for node in self.page.nodes}
        if digests != {self.source_artifact_digest}:
            raise ValueError("VIEW source artifact does not bind original page")


def receive_views(
    views: Sequence[ViewObservation], region: Sequence[SpanRef], pages: Sequence[PageSimulacrum],
) -> None:
    """Bind images to independently supplied original input at the receiver."""
    by_num = _original_page_index(pages)
    for view in views:
        if view.region != tuple(region) or by_num.get(view.page.page_num) is not view.page:
            raise ValueError("VIEW belongs to another source revision/region; rule_id=blackboard.view_binding")
        if {node.anchor.artifact_digest for node in view.page.nodes} != {view.source_artifact_digest}:
            raise ValueError("VIEW source artifact mismatch; rule_id=blackboard.view_binding")


class _ContextBudgetExceeded(ValueError):
    """The exact source input cannot fit the declared page budget."""


def _source_window(
    simulacra: Sequence[PageSimulacrum], region: tuple[SpanRef, ...],
    expansion: Sequence[int], budget: BlackboardBudget,
) -> tuple[PageSimulacrum, ...]:
    by_num = _original_page_index(simulacra)
    _require_original_refs(region, by_num)
    if not region or any(ref.page_num not in by_num for ref in region):
        raise ValueError("region page unavailable; rule_id=blackboard.context_binding")
    if any(type(n) is not int or n not in by_num for n in expansion):
        raise ValueError("requested context page unavailable; rule_id=blackboard.context_binding")
    wanted = {ref.page_num for ref in region}
    wanted.update(n + 1 for n in tuple(wanted) if n + 1 in by_num)
    wanted.update(expansion)
    if len(wanted) > budget.max_context_pages:
        raise _ContextBudgetExceeded("cumulative context page budget exceeded; rule_id=blackboard.context_budget")
    return tuple(by_num[n] for n in sorted(wanted))


@dataclass
class DispatchContext:
    """Affordance results for the same run, requesting source and region."""
    workspace: Workspace
    region: tuple[SpanRef, ...]
    simulacra: Sequence[PageSimulacrum]
    budget: BlackboardBudget
    used: BudgetLedger
    manifestation: SourceManifestation | None = None
    crop_fn: CropFn | None = None
    view_dpi: int = 200
    views: list[ViewObservation] = field(default_factory=list)
    attempted_views: set[tuple[int, AffordanceRequest]] = field(default_factory=set)
    view_failures: list[ViewFailure] = field(default_factory=list)
    deferred: bool = False

    @property
    def view_bytes(self) -> list[bytes]:
        return [view.png for view in self.views]

    @property
    def expanded_pages(self) -> list[int]:
        return list(self.workspace.expansion_for(self.region))


def _context_residue(ctx: DispatchContext, detail: str) -> None:
    ctx.deferred = True
    ctx.workspace.post(Mark(
        kind=MarkKind.DEFER, region=ctx.region, producer_id="controller:context",
        round=ctx.workspace.round, rationale=detail,
    ))


def _admit_pages(ctx: DispatchContext, pages: Sequence[int]) -> bool:
    try:
        _source_window(ctx.simulacra, ctx.region, (*ctx.workspace.expansion_for(ctx.region), *pages), ctx.budget)
    except ValueError as exc:
        _context_residue(ctx, str(exc))
        return False
    return True


def _handle_view(ctx: DispatchContext, req: AffordanceRequest) -> None:
    page_num = req.page_num if req.page_num is not None else (ctx.region[0].page_num if ctx.region else 0)
    if req.bbox is None:
        detail = "VIEW requires explicit PDF-point bottom-left bbox; rule_id=blackboard.view_bbox_unavailable"
        ctx.view_failures.append(ViewFailure(page_num=page_num, region=ctx.region, detail=detail))
        _context_residue(ctx, detail)
        return
    try:
        bbox = BBox(*req.bbox)
        if bbox.x1 <= bbox.x0 or bbox.y1 <= bbox.y0:
            raise ValueError("degenerate VIEW bbox")
    except (ValueError, TypeError) as exc:
        _context_residue(ctx, f"invalid VIEW bbox: {exc}")
        return
    if any(view.page.page_num == page_num and view.bbox == bbox and view.dpi == ctx.view_dpi for view in ctx.views):
        return
    if type(ctx.view_dpi) is not int or ctx.view_dpi <= 0:
        _context_residue(ctx, "invalid VIEW DPI")
        return
    request = (ctx.view_dpi, replace(req, page_num=page_num, args=(), note_text=""))
    if request in ctx.attempted_views:
        ctx.deferred = True  # the retained failed attempt remains unresolved
        return
    if not ctx.used.can_view(ctx.budget):
        _context_residue(ctx, "VIEW budget exhausted; rule_id=blackboard.view_budget")
        return
    if not _admit_pages(ctx, (page_num,)):
        return
    page = next(p for p in ctx.simulacra if p.page_num == page_num)
    try:
        digests = {node.anchor.artifact_digest for node in page.nodes}
        if len(digests) != 1:
            raise ValueError("VIEW page has no unique source artifact")
        digest, = digests
        if ctx.manifestation is not None and ctx.manifestation.artifact_digest != digest:
            raise ValueError("VIEW manifestation differs from original page")
        if ctx.crop_fn is None and ctx.manifestation is None:
            raise ValueError("VIEW crop capability unavailable")
        ctx.attempted_views.add(request)
        ctx.used.views_used += 1
        if ctx.crop_fn is not None:
            data = ctx.crop_fn(ctx.manifestation, page_num, bbox, ctx.view_dpi)
        elif ctx.manifestation is not None:
            from lawvm.ingest.visual import render_region_crop
            data = render_region_crop(ctx.manifestation, page_num, bbox, ctx.view_dpi)
        else:
            raise ValueError("VIEW crop capability unavailable")
        observation = ViewObservation(region=ctx.region, page=page, source_artifact_digest=digest,
                                      bbox=bbox, dpi=ctx.view_dpi, png=data)
    except Exception as exc:
        ctx.view_failures.append(ViewFailure(page_num=page_num, region=ctx.region, detail=f"{type(exc).__name__}: {exc}"))
        _context_residue(ctx, f"VIEW failed: {type(exc).__name__}: {exc}")
        return
    ctx.views.append(observation)
    ctx.workspace.add_expansion(ctx.region, (page_num,))


def _handle_expand(ctx: DispatchContext, req: AffordanceRequest) -> None:
    try:
        lo, hi = int(req.args[0]), int(req.args[1])
    except (IndexError, ValueError):
        _context_residue(ctx, "invalid EXPAND request")
        return
    if lo < 0 or hi < lo:
        _context_residue(ctx, "invalid EXPAND page bounds")
        return
    # Reject oversized ranges before allocating them, then check the real union.
    if hi - lo + 1 > ctx.budget.max_context_pages:
        _context_residue(ctx, "cumulative context page budget exceeded; rule_id=blackboard.context_budget")
        return
    pages = tuple(range(lo, hi + 1))
    if set(pages).issubset(ctx.workspace.expansion_for(ctx.region)):
        return
    if not ctx.used.can_expand(ctx.budget):
        _context_residue(ctx, "EXPAND budget exhausted")
        return
    if _admit_pages(ctx, pages):
        ctx.used.expansions_used += 1
        ctx.workspace.add_expansion(ctx.region, pages)


def _handle_page(ctx: DispatchContext, req: AffordanceRequest) -> None:
    if type(req.page_num) is not int or req.page_num < 0:
        _context_residue(ctx, "invalid PAGE request")
        return
    if req.page_num in ctx.workspace.expansion_for(ctx.region):
        return
    if not ctx.used.can_page(ctx.budget):
        _context_residue(ctx, "PAGE acquisition budget exhausted")
        return
    if _admit_pages(ctx, (req.page_num,)):
        ctx.used.pages_read += 1
        ctx.workspace.add_expansion(ctx.region, (req.page_num,))


def _handle_notes(ctx: DispatchContext, req: AffordanceRequest) -> None:
    """NOTES <region> — a READ; the notes are surfaced into the next prompt.

    A no-op mutation of the workspace (notes are read straight off ``ctx.workspace``
    when the region is next scheduled); recorded here as an explicit dispatch so
    the table stays total.
    """
    return


def _handle_prefix(ctx: DispatchContext, req: AffordanceRequest) -> None:
    """This bounded profile has no settled-prefix input channel."""
    _context_residue(ctx, "PREFIX unavailable; rule_id=blackboard.prefix_unavailable")


def _handle_note(ctx: DispatchContext, req: AffordanceRequest) -> None:
    """NOTE — WRITE a free note onto the region's shared scratch."""
    if req.note_text:
        ctx.workspace.add_note(ctx.region, req.note_text)


def _handle_defer(ctx: DispatchContext, req: AffordanceRequest) -> None:
    """DEFER — WRITE a DEFER epistemic mark (re-schedule with more context)."""
    ctx.deferred = True
    ctx.workspace.post(
        Mark(
            kind=MarkKind.DEFER,
            region=ctx.region,
            producer_id="affordance:defer",
            round=ctx.workspace.round,
            rationale=req.note_text or "source requested deferral",
        )
    )


# The default restarts a bare ESCALATE control line offers when the signaler did
# not enumerate its own (a safe, non-destructive superset — the human terminal
# handler can always DEFER_TO_HUMAN).
_DEFAULT_ESCALATE_RESTARTS = (
    Restart.ROUTE_TO_LEVEL_1,
    Restart.MARK_UNRESOLVED_AND_CONTINUE,
    Restart.DEFER_TO_HUMAN,
)


def _handle_escalate(ctx: DispatchContext, req: AffordanceRequest) -> None:
    """ESCALATE — SIGNAL a first-class condition UP the stack (never swallowed).

    An unexpected, out-of-vocabulary concern (an out-of-scope defect, a
    contradiction, "this looks like a Level-1 problem") is SIGNALED as an
    ``Escalation`` condition (conditions-and-restarts, spec §10.1): it carries the
    violated expectation (here ``"unanticipated"`` for a bare control line), the
    default restarts as data, and a suggested owner. It stays live until a handler
    resolves it; the controller surfaces every unhandled condition in
    ``BlackboardResult.escalations`` — NEVER silently dropped, never a tree edit.
    """
    ctx.workspace.signal_escalation(
        Escalation(
            origin_producer="affordance:escalate",
            origin_level=OwnerLevel.COMPOSER,
            region=ctx.region,
            violated_expectation="unanticipated",
            restarts=_DEFAULT_ESCALATE_RESTARTS,
            suggested_owner=OwnerLevel.ORCHESTRATOR,
            rationale=req.note_text or "source raised an out-of-vocabulary concern",
        )
    )


# The EXTENSIBLE dispatch table: a new affordance is one registration here, not a
# control-flow edit. Every handler is (DispatchContext, AffordanceRequest) -> None.
AFFORDANCE_DISPATCH: dict[
    AffordanceKind, Callable[[DispatchContext, AffordanceRequest], None]
] = {
    AffordanceKind.VIEW: _handle_view,
    AffordanceKind.EXPAND: _handle_expand,
    AffordanceKind.PAGE: _handle_page,
    AffordanceKind.NOTES: _handle_notes,
    AffordanceKind.PREFIX: _handle_prefix,
    AffordanceKind.NOTE: _handle_note,
    AffordanceKind.DEFER: _handle_defer,
    AffordanceKind.ESCALATE: _handle_escalate,
}


def dispatch_affordance(ctx: DispatchContext, req: AffordanceRequest) -> None:
    """Route one control line through the extensible table (fail-loud on unknown)."""
    handler = AFFORDANCE_DISPATCH.get(req.kind)
    if handler is None:
        raise KeyError(f"no affordance handler registered for {req.kind!r}")
    handler(ctx, req)


def parse_affordance_line(line: str) -> AffordanceRequest | None:
    """Parse ONE control line into a typed ``AffordanceRequest`` (or ``None``).

    Line grammar (the LLM-guide line-based discipline — never JSON):
      ``PAGE <n>`` · ``EXPAND <lo> <hi>`` · ``VIEW <n> [x0 y0 x1 y1]`` ·
      ``NOTES`` · ``PREFIX`` · ``NOTE <text...>`` · ``DEFER [text...]`` ·
      ``ESCALATE <text...>``
    """
    toks = line.strip().split()
    if not toks:
        return None
    verb = toks[0].upper()
    try:
        kind = AffordanceKind(verb.lower())
    except ValueError:
        return None
    rest = toks[1:]
    if kind is AffordanceKind.VIEW:
        page_num = int(rest[0]) if rest and rest[0].lstrip("-").isdigit() else None
        bbox: tuple[float, float, float, float] | None = None
        if len(rest) >= 5:
            try:
                bbox = (float(rest[1]), float(rest[2]), float(rest[3]), float(rest[4]))
            except ValueError:
                bbox = None
        return AffordanceRequest(kind=kind, args=tuple(rest), page_num=page_num, bbox=bbox)
    if kind is AffordanceKind.PAGE:
        page_num = int(rest[0]) if rest and rest[0].lstrip("-").isdigit() else None
        return AffordanceRequest(kind=kind, args=tuple(rest), page_num=page_num)
    if kind in (AffordanceKind.NOTE, AffordanceKind.DEFER, AffordanceKind.ESCALATE):
        return AffordanceRequest(kind=kind, args=tuple(rest), note_text=" ".join(rest))
    return AffordanceRequest(kind=kind, args=tuple(rest))


# --------------------------------------------------------------------------- #
# The controller loop (§7) — deterministic scheduling to a stigmergic fixpoint. #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ScheduledRegion:
    """A region the controller schedules, with its scheduling priority."""

    region_key: RegionKey
    region: tuple[SpanRef, ...]
    priority: int  # lower = scheduled first


# Scheduling priority (chosen default; §7 open decision). CONTESTED is the most
# urgent — an unresolved conflict blocks the fixpoint and must be adjudicated
# first. OPEN (an unresolved continuation chain) is next. A live CANDIDATE with no
# decision yet is last. GARBLE / DEFER are NOT independently scheduled — GARBLE is
# a status carried into whatever region it sits on; DEFER re-opens its region as a
# candidate the next sweep. Ties break on region_key (lexicographic) so the schedule
# is deterministic.
_PRIORITY_CONTESTED = 0
_PRIORITY_OPEN = 1
_PRIORITY_CANDIDATE = 2


def _assertion_bytes(mark: Mark, *, include_round: bool = False) -> bytes:
    row = _mark_json(mark)
    if not include_round:
        del row["round"]
    return json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _validate_decision(mark: Mark, simulacra: Sequence[PageSimulacrum] | None) -> None:
    if (type(mark) is not Mark or type(mark.kind) is not MarkKind
        or type(mark.producer_id) is not str or type(mark.round) is not int or mark.round < 0
        or type(mark.rationale) is not str):
        raise ValueError("mark must retain exact scalar species; rule_id=blackboard.decision_binding")
    if type(mark.resolves) is not tuple or any(type(ref) is not str or not ref for ref in mark.resolves):
        raise ValueError("resolution references must be exact strings; rule_id=blackboard.resolution_binding")
    if mark.kind is MarkKind.ESCALATE:
        if mark.escalation is None or mark.escalation.region != mark.region or mark.escalation.origin_producer != mark.producer_id:
            raise ValueError("escalation must bind its exact signaled subject; rule_id=blackboard.escalation_binding")
    elif mark.escalation is not None:
        raise ValueError("only ESCALATE carries a condition; rule_id=blackboard.escalation_binding")
    if mark.kind not in _DECISION_KINDS:
        if mark.claim is not None or mark.resolves:
            raise ValueError("nondecision carries claim/resolution; rule_id=blackboard.decision_binding")
        return
    claim = mark.claim
    if type(claim) is not DeFacsimileClaim:
        raise ValueError("decision requires a typed claim; rule_id=blackboard.decision_binding")
    if (type(claim.targets) is not tuple or type(claim.absorbed) is not tuple
        or type(claim.corroborating_producers) is not tuple
        or any(type(producer) is not str for producer in claim.corroborating_producers)
        or type(claim.tier) is not AssuranceTier
        or type(claim.method) is not str or type(claim.rationale) is not str):
        raise ValueError("decision claim must retain exact field species; rule_id=blackboard.decision_binding")
    if type(claim.op) is not DeFacsimileOp or _OP_TO_DECISION[claim.op] is not mark.kind:
        raise ValueError("decision kind/claim operation mismatch; rule_id=blackboard.decision_binding")
    refs = (*claim.targets, *claim.absorbed)
    if (type(mark.region) is not tuple or any(type(ref) is not SpanRef for ref in (*mark.region, *refs))
        or any(type(ref.page_num) is not int or ref.page_num < 0 or type(ref.node_path) is not tuple or not ref.node_path
               or any(type(index) is not int or index < 0 for index in ref.node_path) for ref in (*mark.region, *refs))):
        raise ValueError("decision references must retain exact species; rule_id=blackboard.decision_binding")
    if not refs or len(set(refs)) != len(refs) or len(set(mark.region)) != len(mark.region) or set(refs) != set(mark.region):
        raise ValueError("decision region must exactly bind duplicate-free claim; rule_id=blackboard.decision_binding")
    if simulacra is not None:
        _require_original_refs(refs, _original_page_index(simulacra))


def _original_page_index(simulacra: Sequence[PageSimulacrum]) -> dict[int, PageSimulacrum]:
    pages = {p.page_num: p for p in simulacra}
    if len(pages) != len(simulacra):
        raise ValueError("duplicate original page numbers; rule_id=blackboard.context_binding")
    return pages


def _require_original_refs(refs: Sequence[SpanRef], pages: Mapping[int, PageSimulacrum]) -> None:
    for ref in refs:
        page = pages.get(ref.page_num)
        if page is None or not ref.node_path:
            raise ValueError("region addresses absent source; rule_id=blackboard.decision_binding")
        children = page.nodes
        for index in ref.node_path:
            if index >= len(children):
                raise ValueError("region addresses absent node; rule_id=blackboard.decision_binding")
            children = children[index].children


def _active_decisions(
    marks: Iterable[Mark], simulacra: Sequence[PageSimulacrum] | None = None,
) -> dict[RegionKey, list[Mark]]:
    """Receive the complete journal; no mutable-list qualification is cached."""
    active: dict[RegionKey, list[Mark]] = {}
    seen: set[bytes] = set()
    pages = _original_page_index(simulacra) if simulacra is not None else None
    for mark in marks:
        _validate_decision(mark, None)
        if pages is not None:
            _require_original_refs(mark.region, pages)
        if mark.kind not in _DECISION_KINDS:
            continue
        assertion = _assertion_bytes(mark)
        if assertion in seen:
            continue
        seen.add(assertion)
        current = active.setdefault(mark.region_key, [])
        if mark.resolves:
            refs = mark.resolves
            if (type(refs) is not tuple or any(type(ref) is not str for ref in refs)
                or len(set(refs)) != len(refs)
                or set(refs) != {m.mark_id for m in current}
                or len({m.claim for m in current}) < 2):
                raise ValueError("resolution must bind entire current conflict; rule_id=blackboard.resolution_binding")
            current.clear()
        current.append(mark)
    return active


def _overlaps(first: tuple[SpanRef, ...], second: tuple[SpanRef, ...]) -> bool:
    return any(
        a.page_num == b.page_num
        and (a.node_path[:len(b.node_path)] == b.node_path or b.node_path[:len(a.node_path)] == a.node_path)
        for a in first for b in second
    )


def _conflicting_regions(active: dict[RegionKey, list[Mark]]) -> set[RegionKey]:
    conflicts = {key for key, marks in active.items() if len({m.claim for m in marks}) > 1}
    # Index tree prefixes once: an actually owned parent conflicts with every
    # region owning a descendant. Siblings alone do not conflict. This avoids
    # rescanning all pairs of growing region populations.
    owners: dict[tuple[int, tuple[int, ...]], set[RegionKey]] = {}
    addressed: set[tuple[int, tuple[int, ...]]] = set()
    for key, marks in active.items():
        for ref in marks[0].region:
            addressed.add((ref.page_num, ref.node_path))
            for length in range(1, len(ref.node_path) + 1):
                owners.setdefault((ref.page_num, ref.node_path[:length]), set()).add(key)
    for address in addressed:
        if len(owners[address]) > 1:
            conflicts.update(owners[address])
    return conflicts


def _live_regions(ws: Workspace, pending: Sequence[tuple[SpanRef, ...]] = ()) -> list[ScheduledRegion]:
    return _live_from_active(ws, _active_decisions(ws.marks), pending)


def _live_from_active(
    ws: Workspace, active: dict[RegionKey, list[Mark]],
    pending: Sequence[tuple[SpanRef, ...]] = (),
) -> list[ScheduledRegion]:
    # Private derivation inside the computation that just received this journal;
    # the public mutable journal is checked afresh at every receiving cut.
    conflicts = _conflicting_regions(active)
    positions: dict[int, int] = {}
    for index, mark in enumerate(ws.marks):
        positions.setdefault(id(mark), index)
    latest_owned: dict[SpanRef, int] = {}
    for key, marks in active.items():
        if key not in conflicts:
            position = max(positions[id(mark)] for mark in marks)
            latest_owned.update((ref, position) for ref in marks[0].region)
    best: dict[RegionKey, ScheduledRegion] = {
        _region_key(region): ScheduledRegion(region_key=_region_key(region), region=region, priority=_PRIORITY_OPEN)
        for region in pending
    }
    for key in conflicts:
        mark = active[key][0]
        best[key] = ScheduledRegion(region_key=key, region=mark.region, priority=_PRIORITY_CONTESTED)
    for index, mark in enumerate(ws.marks):
        if mark.kind in {MarkKind.OPEN, MarkKind.DEFER}:
            # An earlier decision cannot answer a later explicit request. Only
            # a new admitted assertion after it owns that epistemic population.
            if mark.region and all(ref in latest_owned and latest_owned[ref] > index for ref in mark.region):
                continue
        elif mark.region_key in active or (mark.region and all(ref in latest_owned for ref in mark.region)):
            # A qualified expanded claim can explicitly own every member of the
            # original narrower candidate; no target is inferred or broadened.
            continue
        priority = _PRIORITY_OPEN if mark.kind is MarkKind.OPEN else _PRIORITY_CANDIDATE
        if mark.kind not in _CANDIDATE_KINDS and mark.kind not in {MarkKind.OPEN, MarkKind.DEFER}:
            continue
        prior = best.get(mark.region_key)
        if prior is None or priority < prior.priority:
            best[mark.region_key] = ScheduledRegion(region_key=mark.region_key, region=mark.region, priority=priority)
    return sorted(best.values(), key=lambda item: (item.priority, item.region_key))


def _detect_contests(
    ws: Workspace, active: dict[RegionKey, list[Mark]] | None = None,
) -> bool:
    if active is None:
        active = _active_decisions(ws.marks)
    added = False
    for key in sorted(_conflicting_regions(active)):
        marks = active[key]
        added = ws.post(Mark(
            kind=MarkKind.CONTESTED, region=marks[0].region,
            producer_id="controller:contest_detect", round=ws.round,
            rationale="conflicting decisions: " + ",".join(m.mark_id for m in marks),
        )) or added
    return added


def _collect_routed_findings(
    ws: Workspace,
) -> tuple[tuple["RereadRequest", ...], tuple["Escalation", ...]]:
    """Lift every ROUTING mark (GARBLE / ESCALATE) off the journal — never swallowed.

    GARBLE → a ``RereadRequest`` routed BACK to Level 1 (§8 re-read); ESCALATE → an
    ``Escalation`` routed UP. Neither is a composed-tree edit; both LEAVE the
    composer. Deterministic order (journal append order) so the routed set is
    reproducible.
    """
    rereads: list["RereadRequest"] = []
    for m in ws.marks:
        if m.kind is MarkKind.GARBLE:
            reason = m.rationale
            if reason.startswith("freeform.reason="):
                reason = reason[len("freeform.reason="):]
            rereads.append(
                RereadRequest(region=m.region, reason=reason or "garble", rationale=m.rationale)
            )
    # Only the UNHANDLED conditions are surfaced upward (a resolved one is journaled
    # in ``workspace.resolutions`` and replays byte-identically on a cache HIT).
    escalations = ws.unhandled_escalations()
    return tuple(rereads), escalations


@dataclass(frozen=True, slots=True)
class RereadRequest:
    """A GARBLE finding routed BACK to Level 1 — a re-read request, NOT a repair.

    The blackboard DETECTED a garble (a math/image-baked/garbled-source region);
    it hands the region back to Level 1's §8 re-read, which produces a NEW versioned
    simulacrum (through the existing ``ExtractionAssertion`` → adjudication kernel),
    after which the cheap cached fold re-runs. The composer NEVER repairs the text
    itself (SEAM NORM — L2 owns arrangement, never bytes).
    """

    region: tuple[SpanRef, ...]
    reason: str
    rationale: str = ""


@dataclass
class BlackboardResult:
    """The blackboard run outcome: the promoted ledger + journal + routed findings.

    ``rereads`` are the GARBLE findings handed BACK to Level 1 (§8 re-read); the
    ``escalations`` are the ESCALATE findings routed UP — both LEAVE the composer
    and are never silently swallowed (a first-class lane distinct from the ledger).
    """

    ledger: DeFacsimileLedger
    workspace: Workspace
    termination: str  # fixpoint | stalled | budget_exhausted | externally_waiting
    context_exhausted_regions: tuple[RegionKey, ...]
    rereads: tuple[RereadRequest, ...] = ()
    escalations: tuple[Escalation, ...] = ()
    view_failures: tuple[ViewFailure, ...] = ()
    views: tuple[ViewObservation, ...] = ()  # run-local evidence, not journal prompt replay


class BlackboardController:
    """The deterministic controller: schedule sources to a stigmergic fixpoint.

    Round loop (§7): (1) detect contests; (2) find the highest-value live region;
    (3) schedule the applicable knowledge source on it; (4) act on its affordance
    control lines (bounded reads / workspace writes); (5) post its marks. Terminate
    when no live region remains (fixpoint), selected work stalls, an external
    condition awaits handling, or the round budget is exhausted. Residue is decided
    with what is visible, typed ``context_exhausted``, falling back to the
    deterministic ``compose_pages`` claim for that region (NEVER a silent drop).
    """

    def __init__(
        self,
        sources: Sequence[KnowledgeSource],
        *,
        budget: BlackboardBudget | None = None,
        manifestation: SourceManifestation | None = None,
        crop_fn: CropFn | None = None,
        view_dpi: int = 200,
    ) -> None:
        self._sources = list(sources)
        self._budget = budget or BlackboardBudget()
        self._manifestation = manifestation
        self._crop_fn = crop_fn
        self._view_dpi = view_dpi

    def run(
        self, simulacra: Sequence[PageSimulacrum], workspace: Workspace
    ) -> BlackboardResult:
        originals = tuple(simulacra)
        _active_decisions(workspace.marks, originals)
        used = BudgetLedger()
        view_failures: list[ViewFailure] = []
        # Runtime object identity holds custody for this invocation only; it is
        # never a serialized source/mark identity or a claim of independence.
        sources_by_custody = {id(source): source for source in self._sources}
        pending: dict[tuple[int, RegionKey], list[ViewObservation]] = {}
        attempted_views: dict[tuple[int, RegionKey], set[tuple[int, AffordanceRequest]]] = {}
        awaiting: dict[tuple[int, RegionKey], tuple[SpanRef, ...]] = {}
        termination = "fixpoint"
        for _ in range(self._budget.max_rounds):
            workspace.round += 1
            active = _active_decisions(workspace.marks, originals)
            _detect_contests(workspace, active)
            admitted_order = tuple(_assertion_bytes(m, include_round=True) for m in workspace.marks)
            live = _live_from_active(workspace, active, tuple(awaiting.values()))
            if not live:
                break
            target = live[0]
            try:
                window = _source_window(originals, target.region, workspace.expansion_for(target.region), self._budget)
            except ValueError as exc:
                _context_residue(DispatchContext(workspace=workspace, region=target.region, simulacra=originals,
                                                budget=self._budget, used=used), str(exc))
                termination = "budget_exhausted" if isinstance(exc, _ContextBudgetExceeded) else "stalled"
                break
            progressed = False
            waiting_sources = {custody for (custody, key) in awaiting if key == target.region_key}
            for source in self._sources:
                if waiting_sources and id(source) not in waiting_sources:
                    continue
                notes_before_wants = workspace.notes_for(target.region)
                expansion_before_wants = workspace.expansion_for(target.region)
                wants = source.wants(workspace, target.region_key)
                _active_decisions(workspace.marks, originals)
                if (type(wants) is not bool
                    or tuple(_assertion_bytes(m, include_round=True) for m in workspace.marks) != admitted_order
                    or notes_before_wants != workspace.notes_for(target.region)
                    or expansion_before_wants != workspace.expansion_for(target.region)):
                    raise ValueError("source applicability cannot publish/mutate input; rule_id=blackboard.context_binding")
                if not wants:
                    continue
                views = pending.setdefault((id(source), target.region_key), [])
                receive_views(views, target.region, window)
                marks_before = len(workspace.marks)
                notes_before = workspace.notes_for(target.region)
                expansion_before = workspace.expansion_for(target.region)
                views_before = len(views)
                out = source.run(workspace, target.region, window, views=tuple(views))
                awaiting.pop((id(source), target.region_key), None)
                _active_decisions(workspace.marks, originals)
                if len(workspace.marks) < len(admitted_order):
                    raise ValueError("source cannot remove journal evidence; rule_id=blackboard.journal_conservation")
                for index, mark in enumerate(workspace.marks):
                    if index < len(admitted_order):
                        if _assertion_bytes(mark, include_round=True) != admitted_order[index]:
                            raise ValueError("source cannot rewrite journal evidence; rule_id=blackboard.journal_conservation")
                    else:
                        _validate_decision(mark, window)
                        if any(ref.page_num not in {p.page_num for p in window} for ref in mark.region):
                            raise ValueError("source journal mutation outside delivered window; rule_id=blackboard.context_binding")
                ctx = DispatchContext(workspace=workspace, region=target.region, simulacra=originals,
                                      budget=self._budget, used=used, manifestation=self._manifestation,
                                      crop_fn=self._crop_fn, view_dpi=self._view_dpi, views=views,
                                      attempted_views=attempted_views.setdefault((id(source), target.region_key), set()))
                for req in out.affordances:
                    dispatch_affordance(ctx, req)
                view_failures.extend(ctx.view_failures)
                for mark in out.marks:
                    _validate_decision(mark, window)
                    if any(ref.page_num not in {p.page_num for p in window} for ref in mark.region):
                        raise ValueError("source mark outside delivered window; rule_id=blackboard.context_binding")
                    workspace.post(mark)
                    if mark.kind is MarkKind.DEFER:
                        ctx.deferred = True
                context_changed = (notes_before != workspace.notes_for(target.region)
                                   or expansion_before != workspace.expansion_for(target.region) or len(views) != views_before)
                if context_changed or ctx.deferred:
                    awaiting[(id(source), target.region_key)] = target.region
                progressed = len(workspace.marks) != marks_before or context_changed
                break
            if not progressed:
                termination = "stalled"
                break
        else:
            termination = "budget_exhausted"

        for (custody, _key), region in awaiting.items():
            workspace.post(Mark(kind=MarkKind.DEFER, region=region, producer_id=sources_by_custody[custody].source_id,
                                round=workspace.round, rationale="context_exhausted: acquired input awaits this source; run-local VIEW bytes are not persisted"))
        ledger, exhausted = self._promote(originals, workspace, tuple(awaiting.values()))
        rereads, escalations = _collect_routed_findings(workspace)
        if escalations:
            termination = "externally_waiting"
        elif not _live_regions(workspace, tuple(awaiting.values())):
            termination = "fixpoint"
        return BlackboardResult(ledger=ledger, workspace=workspace, termination=termination,
                                context_exhausted_regions=tuple(exhausted), rereads=rereads,
                                escalations=escalations, view_failures=tuple(view_failures),
                                views=tuple(view for observations in pending.values() for view in observations))

    def _promote(
        self, simulacra: Sequence[PageSimulacrum], workspace: Workspace,
        pending_context: Sequence[tuple[SpanRef, ...]] = (),
    ) -> tuple[DeFacsimileLedger, list[RegionKey]]:
        """Lift the DECISION marks off the journal into a disjoint ledger.

        Only bound, nonconflicting active claims promote. Overlapping populations
        and undelivered context remain unresolved and receive existing verified
        deterministic fallback, never append-order precedence.
        """
        active = _active_decisions(workspace.marks, simulacra)
        conflicts = _conflicting_regions(active)
        conflicts.update(key for key, marks in active.items() if any(_overlaps(marks[0].region, region) for region in pending_context))
        owned: set = set()
        claims: list[DeFacsimileClaim] = []
        for key, marks in active.items():
            if key in conflicts:
                continue
            claim = marks[0].claim
            assert claim is not None
            keys = {(r.page_num, r.node_path) for r in (*claim.targets, *claim.absorbed)}
            assert not owned.intersection(keys), "qualified claims must be disjoint"
            claims.append(claim)
            owned.update(keys)

        # Residue: any region still live (no decision) → deterministic fallback,
        # typed context_exhausted. Compute the whole-doc fallback ONCE and pick the
        # claims whose targets fall in a still-live, un-owned region.
        exhausted: list[RegionKey] = []
        live = _live_from_active(workspace, active, pending_context)
        live_keys = {item.region_key for item in live}
        live.extend(ScheduledRegion(region_key=key, region=active[key][0].region, priority=_PRIORITY_CONTESTED)
                    for key in sorted(conflicts - live_keys))
        if live:
            fallback = _deterministic_fallback_ledger(simulacra)
            live_refs = tuple(r for item in live for r in item.region)
            owned_refs = tuple(SpanRef(page, path) for page, path in owned)
            for claim in fallback.claims:
                refs = (*claim.targets, *claim.absorbed)
                keys = [
                    (r.page_num, r.node_path)
                    for r in (*claim.targets, *claim.absorbed)
                ]
                if _overlaps(refs, owned_refs):
                    if _overlaps(refs, live_refs):
                        # The fallback crosses an admitted boundary. Withhold the
                        # whole candidate rather than silently split its claim.
                        return DeFacsimileLedger(claims=tuple(
                            replace(c, method="context_exhausted", rationale="context_exhausted: overlapping fallback boundary")
                            for c in fallback.claims
                        )), [s.region_key for s in live]
                    continue
                if not _overlaps(refs, live_refs):
                    continue
                claims.append(
                    replace(
                        claim,
                        method="context_exhausted",
                        rationale="context_exhausted: deterministic fallback for undecided region",
                    )
                )
                for k in keys:
                    owned.add(k)
            for s in live:
                exhausted.append(s.region_key)
        return DeFacsimileLedger(claims=tuple(claims)), exhausted


# --------------------------------------------------------------------------- #
# The seam adjudicator as a knowledge source (§7.3, the FIRST landed source).  #
# --------------------------------------------------------------------------- #


class SeamAdjudicatorSource(KnowledgeSource):
    """Wrap the (blackboard-aware) ``DeFacsimileAdjudicator`` as a knowledge source.

    Scheduled on a live seam/candidate region, it adjudicates the 2-page window
    containing the region, reads the region's marks/notes, and POSTs one DECISION
    mark per resolved claim + affordance control lines the model emitted. It keeps
    the adjudicator's conservative honor-only-with-evidence discipline unchanged —
    a DROP is honored only against a deterministic chrome witness.
    """

    source_id = "seam_adjudicator"

    def __init__(self, adjudicator: object) -> None:
        self._adj = adjudicator

    def run(
        self, workspace: Workspace, region: tuple[SpanRef, ...],
        simulacra: Sequence[PageSimulacrum], *, views: Sequence[ViewObservation] = (),
    ) -> SourceOutput:
        # The controller supplied the one admitted window. No second widening or
        # fallback-to-all-pages can expand the actual prompt behind its budget.
        receive_views(views, region, simulacra)
        resolution_refs = workspace.conflict_refs(region)
        args = (simulacra, region, workspace.marks_for_region(_region_key(region)), workspace.notes_for(region))
        if views:
            result = self._adj.adjudicate_region(*args, views=views)  # ty: ignore[unresolved-attribute]
        else:
            result = self._adj.adjudicate_region(*args)  # ty: ignore[unresolved-attribute]
        marks: list[Mark] = []
        for claim in result.claims:
            marks.append(
                Mark(
                    kind=_OP_TO_DECISION[claim.op],
                    region=(*claim.targets, *claim.absorbed),
                    producer_id=self.source_id,
                    round=workspace.round,
                    evidence_refs=claim.targets,
                    rationale=claim.rationale,
                    claim=claim,
                    resolves=resolution_refs if _region_key((*claim.targets, *claim.absorbed)) == _region_key(region) else (),
                )
            )
        return SourceOutput(marks=tuple(marks), affordances=tuple(result.affordances))


def _region_key(
    region: tuple[SpanRef, ...]
) -> RegionKey:
    return tuple(sorted((r.page_num, r.node_path) for r in region))


# --------------------------------------------------------------------------- #
# Public entry — the blackboard-mode de-facsimile (§7, additive to M1).        #
# --------------------------------------------------------------------------- #


def defacsimile_blackboard(
    simulacra: Sequence[PageSimulacrum],
    root_anchor: SourceAnchor,
    *,
    adjudicator: object = None,
    budget: BlackboardBudget | None = None,
    manifestation: SourceManifestation | None = None,
    crop_fn: CropFn | None = None,
) -> tuple[DeFacsimiledDocument, Workspace]:
    """Level 2 via the stigmergic blackboard (M3) — additive to the M1 single pass.

    Pre-seeds the workspace deterministically from the §3 metadata, then runs the
    controller to a fixpoint (or budget exhaustion → typed ``context_exhausted``
    residue). The promoted ledger is ALWAYS gated by ``verify_ledger`` before the
    document is returned; a failed model ledger degrades to the deterministic
    ``compose_pages`` fallback (a record is NEVER emitted with an unverified
    ledger). Returns the document AND the workspace journal (persist the latter).
    Visual observations are run-local evidence on BlackboardResult; this wrapper
    does not preserve a complete visual dossier or replay images from a journal.
    """
    workspace = preseed_workspace(simulacra)

    sources: list[KnowledgeSource] = []
    if adjudicator is not None and getattr(adjudicator, "is_available", lambda: True)():
        sources.append(SeamAdjudicatorSource(adjudicator))

    ledger: DeFacsimileLedger | None = None
    if sources:
        controller = BlackboardController(
            sources,
            budget=budget,
            manifestation=manifestation,
            crop_fn=crop_fn,
        )
        result = controller.run(simulacra, workspace)
        candidate = result.ledger
        reduced = apply_ledger(simulacra, candidate, root_anchor)
        if not verify_ledger(simulacra, candidate, reduced):
            ledger = candidate

    if ledger is None:
        # No adjudicator, or the promoted ledger failed the gate: fall back to the
        # deterministic compose_pages ledger (typed, verified — never a silent drop).
        ledger = _deterministic_fallback_ledger(simulacra)

    reduced = apply_ledger(simulacra, ledger, root_anchor)
    violations = verify_ledger(simulacra, ledger, reduced)
    if violations:
        from lawvm.ingest.defacsimile import LedgerVerificationError

        raise LedgerVerificationError(
            "blackboard de-facsimile ledger failed verification even under "
            f"deterministic fallback: {violations}"
        )
    return (
        DeFacsimiledDocument(root=reduced, page_count=len(simulacra), ledger=ledger),
        workspace,
    )


# --------------------------------------------------------------------------- #
# Workspace serialization (§7 / Decision-5 mirror) — sorted-keys, content-addr. #
# --------------------------------------------------------------------------- #


def _spanref_json(ref: SpanRef) -> dict[str, object]:
    return {"page_num": ref.page_num, "node_path": list(ref.node_path)}


def _claim_json(claim: DeFacsimileClaim) -> dict[str, object]:
    return {
        "op": claim.op.value,
        "targets": [_spanref_json(t) for t in claim.targets],
        "tier": claim.tier.value,
        "corroborating_producers": list(claim.corroborating_producers),
        "absorbed": [_spanref_json(a) for a in claim.absorbed],
        "method": claim.method,
        "rationale": claim.rationale,
    }


def _escalation_json(e: "Escalation") -> dict[str, object]:
    return {
        "origin_producer": e.origin_producer,
        "origin_level": e.origin_level.value,
        "region": [_spanref_json(r) for r in e.region],
        "violated_expectation": e.violated_expectation,
        "restarts": [r.value for r in e.restarts],
        "suggested_owner": e.suggested_owner.value,
        "resume_state": e.resume_state,
        "rationale": e.rationale,
    }


def _mark_json(mark: Mark) -> dict[str, object]:
    row: dict[str, object] = {
        "kind": mark.kind.value,
        "region": [_spanref_json(r) for r in mark.region],
        "producer_id": mark.producer_id,
        "round": mark.round,
        "evidence_refs": [_spanref_json(e) for e in mark.evidence_refs],
        "rationale": mark.rationale,
        "claim": _claim_json(mark.claim) if mark.claim is not None else None,
        "escalation": _escalation_json(mark.escalation) if mark.escalation is not None else None,
    }
    if mark.resolves:
        row["resolves"] = list(mark.resolves)
    return row


def serialize_workspace(ws: Workspace) -> bytes:
    """Workspace → deterministic sorted-keys JSON bytes (content-addressable).

    The journal (marks, append order) + notes scratch + EXPAND widenings + the
    (condition, chosen_restart, handler) resolution triples. Same simulacra ⇒
    byte-identical bytes ⇒ byte-identical digest — the determinism firewall.
    """
    notes_out = [
        {"region": [list(k) for k in region_key], "notes": list(texts)}
        for region_key, texts in sorted(ws.notes.items())
    ]
    expansions_out = [
        {"region": [list(k) for k in region_key], "pages": list(pages)}
        for region_key, pages in sorted(ws.expansions.items())
    ]
    resolutions_out = [
        {
            "condition": _escalation_json(r.condition),
            "chosen_restart": r.chosen_restart.value,
            "handler": r.handler.value,
        }
        for r in ws.resolutions
    ]
    payload = {
        "marks": [_mark_json(m) for m in ws.marks],
        "notes": notes_out,
        "expansions": expansions_out,
        "resolutions": resolutions_out,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")


def deserialize_workspace(data: bytes) -> Workspace:
    """Round-trip a serialized workspace blob back to a ``Workspace``."""
    from lawvm.core.source_document.ir import AssuranceTier as _Tier

    from typing import Any

    payload: Any = json.loads(data.decode("utf-8"))

    def _ref(d: Any) -> SpanRef:
        return SpanRef(
            page_num=d["page_num"],
            node_path=_json_int_sequence(d, "node_path", required=True),
        )

    def _claim(d: Any) -> DeFacsimileClaim:
        return DeFacsimileClaim(
            op=DeFacsimileOp(d["op"]),
            targets=tuple(
                _ref(t) for t in _json_sequence(d, "targets", required=True)
            ),
            tier=_Tier(d["tier"]),
            corroborating_producers=_json_string_sequence(
                d, "corroborating_producers", required=True
            ),
            absorbed=tuple(
                _ref(a) for a in _json_sequence(d, "absorbed")
            ),
            method=_json_string_field(d, "method", default="model_adjudicated"),
            rationale=_json_string_field(d, "rationale", default=""),
        )

    def _escalation(d: Any) -> "Escalation":
        return Escalation(
            origin_producer=_json_string_field(d, "origin_producer"),
            origin_level=OwnerLevel(d["origin_level"]),
            region=tuple(_ref(r) for r in _json_sequence(d, "region", required=True)),
            violated_expectation=_json_string_field(d, "violated_expectation"),
            restarts=tuple(
                Restart(r) for r in _json_sequence(d, "restarts", required=True)
            ),
            suggested_owner=OwnerLevel(d["suggested_owner"]),
            resume_state=_json_string_field(d, "resume_state", default=""),
            rationale=_json_string_field(d, "rationale", default=""),
        )

    marks: list[Mark] = []
    for md_raw in _json_sequence(payload, "marks"):
        md = _json_mapping(md_raw, field_name="marks[]")
        marks.append(
            Mark(
                kind=MarkKind(md["kind"]),
                region=tuple(
                    _ref(r) for r in _json_sequence(md, "region", required=True)
                ),
                producer_id=_json_string_field(md, "producer_id"),
                round=_json_int_field(md, "round"),
                evidence_refs=tuple(
                    _ref(e) for e in _json_sequence(md, "evidence_refs")
                ),
                rationale=_json_string_field(md, "rationale", default=""),
                claim=_claim(md["claim"]) if md.get("claim") is not None else None,
                escalation=_escalation(md["escalation"]) if md.get("escalation") is not None else None,
                resolves=_json_string_sequence(md, "resolves"),
            )
        )
    _active_decisions(marks)
    ws = Workspace(marks=marks)
    for entry_raw in _json_sequence(payload, "notes"):
        entry = _json_mapping(entry_raw, field_name="notes[]")
        # Each region-key element is [page_num, [child, ...]] → (page_num, (child,...)).
        region_key = tuple(
            _json_region_key(k)
            for k in _json_sequence(entry, "region", required=True)
        )
        ws.notes[region_key] = list(
            _json_string_sequence(entry, "notes", required=True)
        )
    for entry_raw in _json_sequence(payload, "expansions"):
        entry = _json_mapping(entry_raw, field_name="expansions[]")
        region_key = tuple(
            _json_region_key(k)
            for k in _json_sequence(entry, "region", required=True)
        )
        ws.expansions[region_key] = [
            *_json_int_sequence(entry, "pages", required=True)
        ]
    for entry_raw in _json_sequence(payload, "resolutions"):
        entry = _json_mapping(entry_raw, field_name="resolutions[]")
        ws.resolutions.append(
            EscalationResolution(
                condition=_escalation(entry["condition"]),
                chosen_restart=Restart(entry["chosen_restart"]),
                handler=OwnerLevel(entry["handler"]),
            )
        )
    ws.unhandled_escalations()
    return ws
