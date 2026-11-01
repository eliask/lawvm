"""Frozen Level-2 interface carriers — the de-facsimile claim.

FROZEN at the end of Track A (§5.5 of ``notes/SOURCE_DOCUMENT_TWO_LEVEL_PIPELINE.md``).
CARRIERS ONLY — the fold / adjudication / ``verify_ledger`` logic is Track C.

Level 2 composes the stack of per-page ``PageSimulacrum`` evidence into one
coherent whole-document tree PLUS a ledger of these typed, reversible claims.
Each claim carries its own assurance tier (Decision 4) and ``SpanRef``
provenance back into the immutable simulacra, so nothing disappears silently
(AGENTS §1.8): every DROP / DEDUP / REJOIN / REORDER is auditable and reversible.
"""
import re
from dataclasses import dataclass
from enum import Enum
from collections.abc import Mapping, Sequence

from typing import override

from lawvm.core.source_document.anchors import SourceAnchor
from lawvm.core.source_document.ir import (
    AssuranceTier,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)
from lawvm.ingest.metadata import decode_metadata
from lawvm.ingest.simulacrum import PageSimulacrum, SpanRef

DE_FACSIMILE_JSON_SEQUENCE_RULE_ID = "ingest.defacsimile_json.sequence_shape"
DE_FACSIMILE_JSON_MAPPING_RULE_ID = "ingest.defacsimile_json.mapping_shape"
DE_FACSIMILE_JSON_SCALAR_RULE_ID = "ingest.defacsimile_json.scalar_shape"
_MISSING_JSON_FIELD = object()


def _json_sequence(
    payload: Mapping[str, object],
    field_name: str,
    *,
    required: bool = False,
) -> tuple[object, ...]:
    """Read a persisted array without splitting scalar evidence into characters."""
    if not isinstance(payload, Mapping) or any(
        not isinstance(key, str) for key in payload
    ):
        raise TypeError(
            f"JSON payload must be a string-key object before reading {field_name}; "
            f"rule_id={DE_FACSIMILE_JSON_MAPPING_RULE_ID}"
        )
    if field_name not in payload:
        if required:
            raise KeyError(
                f"{field_name} is required; rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
            )
        return ()
    value = payload[field_name]
    if not isinstance(value, (list, tuple)):
        raise TypeError(
            f"{field_name} must be a JSON array; "
            f"rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
        )
    return tuple(value)


def _json_string_sequence(
    payload: Mapping[str, object],
    field_name: str,
    *,
    required: bool = False,
) -> tuple[str, ...]:
    values = _json_sequence(payload, field_name, required=required)
    out: list[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str):
            raise TypeError(
                f"{field_name} entries must be strings; index={index}; "
                f"rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
            )
        out.append(value)
    return tuple(out)


def _json_mapping(value: object, *, field_name: str) -> dict:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise TypeError(
            f"{field_name} must be a string-key mapping; "
            f"rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
        )
    return dict(value)


def _json_string_field(
    payload: Mapping[str, object], field_name: str, *, default: object = _MISSING_JSON_FIELD
) -> str:
    """Read a persisted string without stringifying malformed scalar evidence."""
    if field_name not in payload:
        if default is _MISSING_JSON_FIELD:
            raise KeyError(
                f"{field_name} is required; rule_id={DE_FACSIMILE_JSON_SCALAR_RULE_ID}"
            )
        if type(default) is not str:
            raise TypeError(
                f"{field_name} default must be a string; "
                f"rule_id={DE_FACSIMILE_JSON_SCALAR_RULE_ID}"
            )
        return default
    value = payload[field_name]
    if type(value) is not str:
        raise TypeError(
            f"{field_name} must be a string; got {type(value).__name__}; "
            f"rule_id={DE_FACSIMILE_JSON_SCALAR_RULE_ID}"
        )
    return value


def _json_int_field(payload: Mapping[str, object], field_name: str) -> int:
    """Read a persisted exact integer without numeric/string coercion."""
    if field_name not in payload:
        raise KeyError(
            f"{field_name} is required; rule_id={DE_FACSIMILE_JSON_SCALAR_RULE_ID}"
        )
    value = payload[field_name]
    if type(value) is not int:
        raise TypeError(
            f"{field_name} must be an exact int; got {type(value).__name__}; "
            f"rule_id={DE_FACSIMILE_JSON_SCALAR_RULE_ID}"
        )
    return value


def _json_int_sequence(
    payload: Mapping[str, object],
    field_name: str,
    *,
    required: bool = False,
) -> tuple[int, ...]:
    values = _json_sequence(payload, field_name, required=required)
    out: list[int] = []
    for index, value in enumerate(values):
        if type(value) is not int or value < 0:
            raise TypeError(
                f"{field_name} entries must be non-negative exact ints; index={index}; "
                f"rule_id={DE_FACSIMILE_JSON_SEQUENCE_RULE_ID}"
            )
        out.append(value)
    return tuple(out)


class DeFacsimileOp(Enum):
    """The four de-facsimile operations plus the explicit legitimate-repeat KEEP.

    - ``DROP_FURNITURE`` — running headers / page numbers / footers.
    - ``DEDUP_SEAM`` — collapse GENUINE cross-seam duplication (seam-adjacency,
      never string-identity).
    - ``REJOIN`` — content split across a page/column break.
    - ``REORDER`` — coherent cross-page reading order (mostly identity; explicit).
    - ``KEEP`` — an explicit claim that a legitimately-repeated node (e.g. a
      printed table's per-page header) is NOT a duplicate.
    """

    DROP_FURNITURE = "drop_furniture"
    DEDUP_SEAM = "dedup_seam"
    REJOIN = "rejoin"
    REORDER = "reorder"
    KEEP = "keep"

    @override
    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class DeFacsimileClaim:
    """One auditable, reversible de-facsimile claim over the page simulacra.

    ``targets`` are the nodes the claim owns (exactly one claim owns each node —
    ``verify_ledger`` enforces claim-disjointness, so fold-order can't matter,
    Decision 3). ``corroborating_producers`` names the independently-produced
    signals that agree (e.g. ``"defacsimile_adjudicator"``, ``"affordance:margin_band"``);
    the tier is ``MULTI_WITNESS_ADJUDICATED`` only when a deterministic affordance
    INDEPENDENTLY fires (Decision 4). ``absorbed`` carries a REJOIN header-absorb
    sub-claim (Decision 3). ``method`` is ``"model_adjudicated"`` or
    ``"deterministic_fallback"`` (the ``compose_pages`` fallback, Decision 8) —
    a typed method, not a route switch.
    """

    op: DeFacsimileOp
    targets: tuple[SpanRef, ...]
    tier: AssuranceTier
    corroborating_producers: tuple[str, ...]
    absorbed: tuple[SpanRef, ...] = ()
    method: str = "model_adjudicated"
    rationale: str = ""

    def __post_init__(self) -> None:
        for field_name, value in (("targets", self.targets), ("absorbed", self.absorbed)):
            if type(value) is not tuple:
                raise TypeError(f"DeFacsimileClaim.{field_name} must be a tuple of SpanRef")
            if not all(isinstance(ref, SpanRef) for ref in value):
                raise TypeError(
                    f"DeFacsimileClaim.{field_name} must contain only SpanRef"
                )
        if type(self.corroborating_producers) is not tuple:
            raise TypeError(
                "DeFacsimileClaim.corroborating_producers must be a tuple of strings"
            )
        if not all(isinstance(producer, str) for producer in self.corroborating_producers):
            raise TypeError(
                "DeFacsimileClaim.corroborating_producers must contain only strings"
            )


# ===========================================================================
# Track C — Level-2 de-facsimile: ledger carrier, the PURE fold, verify_ledger,
# the orchestrator, and the deterministic (compose_pages) fallback adapter.
# ===========================================================================


@dataclass(frozen=True, slots=True)
class DeFacsimileLedger:
    """The ordered list of typed de-facsimile claims over a page-simulacra stack.

    Immutable evidence artifact (Decision 5): persisted verbatim in a sibling
    content-addressed blob; the manifest carries only histograms + the blob
    locator/digest. Exactly one destructive claim may own each ``SpanRef``
    (``verify_ledger`` enforces claim-disjointness, Decision 3), so the fold order
    can never matter — the derived document is a pure function of
    (immutable simulacra + this ledger).
    """

    claims: tuple[DeFacsimileClaim, ...] = ()


@dataclass(frozen=True, slots=True)
class DeFacsimiledDocument:
    """The Level-2 output: the coherent whole-document tree + its ledger.

    ``root`` is a ``WORK_ROOT`` ``SourceDocumentNode`` composed by the pure fold
    over the simulacra; ``ledger`` is the auditable, reversible claim list that
    produced it (nothing disappears silently — AGENTS §1.8). Re-running the fold
    over the same (simulacra, ledger) is byte-identical (idempotent).
    """

    root: SourceDocumentNode
    page_count: int
    ledger: DeFacsimileLedger


# --------------------------------------------------------------------------- #
# SpanRef resolution against the immutable simulacra                          #
# --------------------------------------------------------------------------- #

# Destructive ops REMOVE their targets from the reduced body (a REJOIN removes
# the trailing/leading fragments it stitches; a DROP/DEDUP removes the node).
# KEEP / REORDER are non-destructive (KEEP is an explicit legitimate-repeat,
# REORDER only permutes). ``absorbed`` targets (a REJOIN header-absorb) are also
# removed. Claim-disjointness is enforced over exactly this destructive set.
_DESTRUCTIVE_OPS = (
    DeFacsimileOp.DROP_FURNITURE,
    DeFacsimileOp.DEDUP_SEAM,
    DeFacsimileOp.REJOIN,
)

# Fixed fold order (Decision / §2): DROP → DEDUP → REJOIN → REORDER.
_FOLD_ORDER = {
    DeFacsimileOp.DROP_FURNITURE: 0,
    DeFacsimileOp.DEDUP_SEAM: 1,
    DeFacsimileOp.REJOIN: 2,
    DeFacsimileOp.REORDER: 3,
    DeFacsimileOp.KEEP: 4,
}

# NUMERIC-content guard: any §/euro/date/citation token must survive the fold
# unchanged (Decision / §2 validation). Conservative, LINE-LOCAL token grabbers so
# distinct numbers on distinct lines never merge into one span. A section
# REFERENCE (a number adjacent to §, either side) is captured as its OWN compound
# token so a body "14 §" is distinguished from a bare page-number "14" (the §8
# guardrail) — dropping the body loses the "14 §" reference even though a stray
# "14" survives.
_SECTION_REF = re.compile(r"(?:§\s*\d[\d.]*)|(?:\d[\d.]*\s*§)")
_NUMERIC_TOKEN = re.compile(
    r"§|€|\bEUR\b|"                      # bare section sign, euro
    r"\d{1,2}\.\d{1,2}\.\d{2,4}|"        # dd.mm.yyyy date
    r"\d[\d.,/§€-]*\d|\d"               # a number-ish run (no whitespace: line-local)
)


def _normalize_ref(tok: str) -> str:
    """Canonical form of a section-reference token (collapse internal spaces)."""
    return re.sub(r"\s+", "", tok)


def _resolve(simulacra: Sequence[PageSimulacrum], ref: SpanRef) -> SourceDocumentNode | None:
    """Resolve a ``SpanRef`` to its concrete simulacrum node, or ``None`` if dangling.

    ``page_num`` selects the page simulacrum (matched on the carrier's own
    ``page_num``, not list position); ``node_path`` walks child indices from the
    page's top-level ``nodes``. A path that does not resolve is a PHANTOM the
    verifier rejects — nothing is dropped that is not real evidence.
    """
    page: PageSimulacrum | None = None
    for p in simulacra:
        if p.page_num == ref.page_num:
            page = p
            break
    if page is None or not ref.node_path:
        return None
    nodes: tuple[SourceDocumentNode, ...] = page.nodes
    node: SourceDocumentNode | None = None
    for i, idx in enumerate(ref.node_path):
        if idx < 0 or idx >= len(nodes):
            return None
        node = nodes[idx]
        if i < len(ref.node_path) - 1:
            nodes = node.children
    return node


def _y_order(node: SourceDocumentNode) -> int:
    """Deterministic within-page ordinal from ``geom.y_order`` (0 if unset)."""
    meta = decode_metadata(node.attrs)
    return meta.y_order if meta.y_order is not None else 0


def _rejoin_text(parts: Sequence[SourceDocumentNode]) -> str:
    """The EXACT concatenation a REJOIN produces from its ordered part nodes.

    Whitespace-joined in target order (the fold's canonical join); ``verify_ledger``
    checks the produced node's text is byte-identical to this so a REJOIN can never
    invent or lose content across the seam.
    """
    return " ".join(p.text.strip() for p in parts if p.text.strip()).strip()


# --------------------------------------------------------------------------- #
# The PURE deterministic fold                                                 #
# --------------------------------------------------------------------------- #


def apply_ledger(
    simulacra: Sequence[PageSimulacrum],
    ledger: DeFacsimileLedger,
    root_anchor: SourceAnchor,
) -> SourceDocumentNode:
    """Fold immutable simulacra + ledger → one ``WORK_ROOT`` tree (PURE, idempotent).

    Fixed op order DROP → DEDUP → REJOIN → REORDER; siblings ordered by
    ``(page_num, geom.y_order)``. Destructive claims remove their targets from the
    reduced body; a REJOIN emits ONE stitched node (its ``absorbed`` header rows
    consumed, Decision 3) in the position of its first part. KEEP / REORDER are
    non-destructive. Depends ONLY on the (immutable simulacra + ledger) — running
    it twice is byte-identical.
    """
    # Index every top-level body node by (page_num, top-index) — these are the
    # fold's atoms (children ride with their parent). Furniture is kept in the
    # simulacra; the ledger's DROP claims remove it here.
    atoms: list[tuple[int, int, SourceDocumentNode]] = []
    for p in simulacra:
        for top_idx, node in enumerate(p.nodes):
            atoms.append((p.page_num, top_idx, node))

    # Which top-level refs are consumed destructively, and the REJOIN that owns
    # a given (page, top-index) as its FIRST part (the anchor position).
    removed: set[tuple[int, int]] = set()
    rejoin_at: dict[tuple[int, int], DeFacsimileClaim] = {}

    for claim in sorted(ledger.claims, key=lambda c: _FOLD_ORDER[c.op]):
        if claim.op is DeFacsimileOp.REJOIN:
            part_keys = [(t.page_num, t.node_path[0]) for t in claim.targets if t.node_path]
            for t in claim.targets:
                if t.node_path:
                    removed.add((t.page_num, t.node_path[0]))
            for a in claim.absorbed:
                if a.node_path:
                    removed.add((a.page_num, a.node_path[0]))
            if part_keys:
                # Anchor the produced node at the first part's slot.
                anchor_key = min(
                    part_keys,
                    key=lambda k: (k[0], _atom_y(atoms, k)),
                )
                rejoin_at[anchor_key] = claim
        elif claim.op in _DESTRUCTIVE_OPS:
            for t in claim.targets:
                if t.node_path:
                    removed.add((t.page_num, t.node_path[0]))

    body: list[tuple[int, int, SourceDocumentNode]] = []
    for page_num, top_idx, node in atoms:
        key = (page_num, top_idx)
        if key in rejoin_at:
            body.append((page_num, top_idx, _build_rejoined(simulacra, rejoin_at[key])))
            continue
        if key in removed:
            continue
        body.append((page_num, top_idx, node))

    # REORDER: siblings by (page_num, y_order). y_order is the within-page ordinal;
    # top-index breaks ties deterministically. (REORDER claims are explicit but the
    # canonical order IS this sort — mostly identity.)
    body.sort(key=lambda e: (e[0], _y_order(e[2]), e[1]))

    children = tuple(node for _, _, node in body)
    tier = _weakest([c.assurance_tier for c in children]) if children else AssuranceTier.UNADJUDICATED_PROPOSAL
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.WORK_ROOT,
        assurance_tier=tier,
        anchor=root_anchor,
        children=children,
    )


def _atom_y(atoms: Sequence[tuple[int, int, SourceDocumentNode]], key: tuple[int, int]) -> int:
    for page_num, top_idx, node in atoms:
        if (page_num, top_idx) == key:
            return _y_order(node)
    return 0


def _build_rejoined(
    simulacra: Sequence[PageSimulacrum], claim: DeFacsimileClaim
) -> SourceDocumentNode:
    """Materialize a REJOIN claim into one stitched node (Decision 3 absorb).

    A TABLE REJOIN GROWS the first part with every later part's rows (a multi-page
    table becomes ONE table); its ``absorbed`` header rows are consumed (a repeated
    per-page header is NOT re-emitted). A text REJOIN emits the exact ordered
    concatenation of its parts' text (``_rejoin_text``) and keeps every part's
    children in target order. Later rich children are content, not arrangement:
    joining the containers must not drop them. Anchor + label from the first
    part; tier = the claim's tier (content assurance is not rewritten here).
    """
    parts = [_resolve(simulacra, t) for t in claim.targets]
    live_parts = [p for p in parts if p is not None]
    first = live_parts[0]
    absorbed_ids = {id(_resolve(simulacra, a)) for a in claim.absorbed}
    children: list[SourceDocumentNode] = []
    for part in live_parts:
        for child in part.children:
            if id(child) in absorbed_ids:
                continue
            children.append(child)
    text = first.text if first.kind is SourceDocumentNodeKind.TABLE else _rejoin_text(live_parts)
    return SourceDocumentNode(
        kind=first.kind,
        assurance_tier=claim.tier,
        anchor=first.anchor,
        label=first.label,
        text=text,
        children=tuple(children),
        attrs=dict(first.attrs),
    )


# Assurance ordering, most-assured first — a composed node takes the weakest of
# its parts (Decision 12: existing ``_weakest``-of-parts, no new tier algebra).
_TIER_ORDER: tuple[AssuranceTier, ...] = (
    AssuranceTier.HUMAN_CONFIRMED,
    AssuranceTier.MULTI_WITNESS_ADJUDICATED,
    AssuranceTier.SINGLE_WITNESS,
    AssuranceTier.UNADJUDICATED_PROPOSAL,
)


def _weakest(tiers: Sequence[AssuranceTier]) -> AssuranceTier:
    worst = AssuranceTier.HUMAN_CONFIRMED
    worst_rank = 0
    for t in tiers:
        rank = _TIER_ORDER.index(t)
        if rank > worst_rank:
            worst, worst_rank = t, rank
    return worst


# --------------------------------------------------------------------------- #
# verify_ledger — the deterministic gate (no LLM)                             #
# --------------------------------------------------------------------------- #


class LedgerVerificationError(ValueError):
    """A ledger failed the deterministic ``verify_ledger`` gate (never emitted)."""


def _numeric_tokens(text: str) -> dict[str, int]:
    """Multiset of protected NUMERIC tokens: bare numbers/euro/dates PLUS section
    references (``14 §`` / ``§ 14``) as their own compound tokens. A section ref is
    counted DISTINCTLY from the bare number it contains, so a body ``14 §`` cannot
    be masked by a surviving page-number ``14`` (the §8 guardrail).
    """
    counts: dict[str, int] = {}
    # Section references first — a compound, distinct protected token.
    for m in _SECTION_REF.finditer(text):
        tok = _normalize_ref(m.group(0))
        if tok:
            counts["ref:" + tok] = counts.get("ref:" + tok, 0) + 1
    for m in _NUMERIC_TOKEN.finditer(text):
        tok = m.group(0).strip()
        if tok:
            counts[tok] = counts.get(tok, 0) + 1
    return counts


def _all_text(node: SourceDocumentNode) -> str:
    parts: list[str] = []

    def _walk(n: SourceDocumentNode) -> None:
        if n.text:
            parts.append(n.text)
        for c in n.children:
            _walk(c)

    _walk(node)
    return "\n".join(parts)


def _simulacra_text(simulacra: Sequence[PageSimulacrum]) -> str:
    parts: list[str] = []
    for p in simulacra:
        for n in p.nodes:
            parts.append(_all_text(n))
    return "\n".join(parts)


def verify_ledger(
    simulacra: Sequence[PageSimulacrum],
    ledger: DeFacsimileLedger,
    reduced: SourceDocumentNode,
) -> list[str]:
    """Deterministic gate over a ledger + its reduced tree — no LLM (Decision / §2).

    Returns the list of violations (empty == PASS). A record is NEVER emitted with
    a non-empty result. Checks:

    1. **claim-disjointness** — no ``SpanRef`` (target OR absorbed) is owned by more
       than one DESTRUCTIVE claim (Decision 3: exactly one claim owns each node).
    2. **phantom-drop** — every destructively-targeted / absorbed ``SpanRef``
       resolves to a REAL simulacrum node (nothing dropped that is not evidence).
    3. **REJOIN produced-text == exact concatenation** of its (resolved) parts.
    4. **body-word-multiset containment** — every word in ``reduced`` appears
       (with multiplicity) in the simulacra body (minus dropped furniture) — no
       invented content. This is one direction only and is not descendant proof.
    5. **NUMERIC-unchanged** — no §/euro/date/citation token is dropped or altered
       (the reduced numeric multiset ⊆ the simulacra numeric multiset).
    6. **non-disposed descendants** — every simulacrum node that a DROP, DEDUP,
       or absorbed span did not dispose, except a REJOIN container itself, occurs
       in ``reduced`` as a node. The joined container's text is not that account.
    """
    violations: list[str] = []

    # 1 + 2: disjointness + phantom-drop over destructive claims.
    owner: dict[tuple[int, tuple[int, ...]], int] = {}
    for i, claim in enumerate(ledger.claims):
        if claim.op not in _DESTRUCTIVE_OPS:
            continue
        for ref in (*claim.targets, *claim.absorbed):
            key = (ref.page_num, ref.node_path)
            if key in owner and owner[key] != i:
                violations.append(
                    f"claim-disjointness: {ref} owned by claims {owner[key]} and {i}"
                )
            owner.setdefault(key, i)
            if _resolve(simulacra, ref) is None:
                violations.append(f"phantom-drop: {ref} resolves to no simulacrum node")

    # 3: REJOIN produced-text == exact concatenation.
    for claim in ledger.claims:
        if claim.op is not DeFacsimileOp.REJOIN:
            continue
        parts = [_resolve(simulacra, t) for t in claim.targets]
        live = [p for p in parts if p is not None]
        if not live:
            continue
        produced = _build_rejoined(simulacra, claim)
        # A text REJOIN's produced ``text`` must be the EXACT concatenation of its
        # parts (no inventing/losing across the seam). A TABLE REJOIN grows rows,
        # so the invariant is instead body-word conservation, checked by the
        # multiset containment below — its produced ``.text`` is the first part's.
        if live[0].kind is not SourceDocumentNodeKind.TABLE and produced.text != _rejoin_text(live):
            violations.append(
                f"invented-rejoin-text: REJOIN produced text != exact concatenation "
                f"of {len(live)} parts"
            )

    # 4: body-word-multiset containment (reduced ⊆ simulacra minus dropped furniture).
    dropped_furniture = _dropped_furniture_words(simulacra, ledger)
    sim_words = _multiset_of(_simulacra_text(simulacra))
    for w, c in dropped_furniture.items():
        sim_words[w] = sim_words.get(w, 0) - c
    reduced_words = _multiset_of(_all_text(reduced))
    for w, c in reduced_words.items():
        if c > sim_words.get(w, 0):
            violations.append(
                f"multiset-violation: reduced word {w!r}×{c} exceeds simulacra "
                f"(minus dropped furniture) ×{sim_words.get(w, 0)}"
            )

    # 5: NUMERIC-unchanged — reduced numeric multiset ⊆ simulacra numeric multiset.
    sim_num = _numeric_tokens(_simulacra_text(simulacra))
    reduced_num = _numeric_tokens(_all_text(reduced))
    for tok, c in reduced_num.items():
        if c > sim_num.get(tok, 0):
            violations.append(
                f"numeric-change: reduced numeric token {tok!r}×{c} not present in "
                f"simulacra ×{sim_num.get(tok, 0)} (a §/euro/date/citation was altered)"
            )
    # A dropped numeric token (present in simulacra, absent from reduced) is only a
    # violation if it was NOT part of dropped furniture. A SECTION REFERENCE
    # (``ref:...``) is NEVER droppable furniture — furniture is page numbers /
    # running headers, which carry bare numbers, not §-references. So a body
    # ``14 §`` cannot be dropped even though a page-number ``14`` can (the §8
    # guardrail: "14 §" body vs "14" page-number).
    droppable_num = {
        tok: c
        for tok, c in _numeric_tokens(_dropped_furniture_text(simulacra, ledger)).items()
        if not tok.startswith("ref:")
    }
    for tok, c in sim_num.items():
        if reduced_num.get(tok, 0) < c - droppable_num.get(tok, 0):
            violations.append(
                f"numeric-change: simulacra numeric token {tok!r}×{c} lost from reduced "
                f"(only ×{droppable_num.get(tok, 0)} was droppable furniture)"
            )

    # 6: every non-disposed descendant is a node in ``reduced``. A word multiset
    # of the joined text does not account a child the fold failed to carry.
    violations.extend(_omitted_descendant_violations(simulacra, ledger, reduced))

    return violations


def _multiset_of(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for w in text.split():
        counts[w] = counts.get(w, 0) + 1
    return counts


def _dropped_furniture_nodes(
    simulacra: Sequence[PageSimulacrum], ledger: DeFacsimileLedger
) -> list[SourceDocumentNode]:
    """The concrete nodes a DROP_FURNITURE / DEDUP claim removes (for the multiset
    subtraction) — resolved against the immutable simulacra."""
    out: list[SourceDocumentNode] = []
    for claim in ledger.claims:
        if claim.op not in (DeFacsimileOp.DROP_FURNITURE, DeFacsimileOp.DEDUP_SEAM):
            continue
        for ref in (*claim.targets, *claim.absorbed):
            node = _resolve(simulacra, ref)
            if node is not None:
                out.append(node)
    return out


def _dropped_furniture_words(
    simulacra: Sequence[PageSimulacrum], ledger: DeFacsimileLedger
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for node in _dropped_furniture_nodes(simulacra, ledger):
        for w, c in _multiset_of(_all_text(node)).items():
            counts[w] = counts.get(w, 0) + c
    return counts


def _dropped_furniture_text(
    simulacra: Sequence[PageSimulacrum], ledger: DeFacsimileLedger
) -> str:
    return "\n".join(_all_text(n) for n in _dropped_furniture_nodes(simulacra, ledger))


def _node_account_key(node: SourceDocumentNode) -> tuple[object, ...]:
    """Structural identity of one simulacrum node, independent of joined text."""
    return (
        node.kind,
        node.assurance_tier,
        node.anchor,
        node.label,
        node.text,
        tuple(sorted(node.attrs.items())),
        tuple(_node_account_key(child) for child in node.children),
    )


def _path_is_within(path: tuple[int, ...], covered: tuple[int, ...]) -> bool:
    return len(path) >= len(covered) and path[: len(covered)] == covered


def _disposed_paths(
    ledger: DeFacsimileLedger,
) -> tuple[tuple[int, tuple[int, ...]], ...]:
    """Subtrees a DROP, DEDUP, or absorbed span removes from the body."""
    paths: list[tuple[int, tuple[int, ...]]] = []
    for claim in ledger.claims:
        if claim.op in (DeFacsimileOp.DROP_FURNITURE, DeFacsimileOp.DEDUP_SEAM):
            refs = (*claim.targets, *claim.absorbed)
        elif claim.op is DeFacsimileOp.REJOIN:
            refs = claim.absorbed
        else:
            continue
        for ref in refs:
            if ref.node_path:
                paths.append((ref.page_num, ref.node_path))
    return tuple(paths)


def _rejoin_container_paths(
    ledger: DeFacsimileLedger,
) -> tuple[tuple[int, tuple[int, ...]], ...]:
    """REJOIN containers are rearranged. Their descendants are not disposed."""
    paths: list[tuple[int, tuple[int, ...]]] = []
    for claim in ledger.claims:
        if claim.op is not DeFacsimileOp.REJOIN:
            continue
        for ref in claim.targets:
            if ref.node_path:
                paths.append((ref.page_num, ref.node_path))
    return tuple(paths)


def _accountable_nodes(
    simulacra: Sequence[PageSimulacrum], ledger: DeFacsimileLedger
) -> tuple[tuple[int, tuple[int, ...], SourceDocumentNode], ...]:
    disposed = _disposed_paths(ledger)
    containers = _rejoin_container_paths(ledger)
    found: list[tuple[int, tuple[int, ...], SourceDocumentNode]] = []

    def walk(page_num: int, nodes: Sequence[SourceDocumentNode], prefix: tuple[int, ...]) -> None:
        for index, node in enumerate(nodes):
            path = prefix + (index,)
            if any(
                page_num == disposed_page and _path_is_within(path, disposed_path)
                for disposed_page, disposed_path in disposed
            ):
                continue
            if any(
                page_num == container_page and path == container_path
                for container_page, container_path in containers
            ):
                walk(page_num, node.children, path)
                continue
            found.append((page_num, path, node))
            walk(page_num, node.children, path)

    for page in simulacra:
        walk(page.page_num, page.nodes, ())
    return tuple(found)


def _reduced_account_counts(reduced: SourceDocumentNode) -> dict[tuple[object, ...], int]:
    counts: dict[tuple[object, ...], int] = {}

    def walk(node: SourceDocumentNode) -> None:
        key = _node_account_key(node)
        counts[key] = counts.get(key, 0) + 1
        for child in node.children:
            walk(child)

    walk(reduced)
    return counts


def _omitted_descendant_violations(
    simulacra: Sequence[PageSimulacrum],
    ledger: DeFacsimileLedger,
    reduced: SourceDocumentNode,
) -> list[str]:
    available = _reduced_account_counts(reduced)
    violations: list[str] = []
    for page_num, path, node in _accountable_nodes(simulacra, ledger):
        key = _node_account_key(node)
        if available.get(key, 0) <= 0:
            violations.append(
                f"omitted-descendant: {node.kind.value} page {page_num} path {path} "
                f"text {node.text[:80]!r} is absent from the reduced tree"
            )
            continue
        available[key] -= 1
    return violations


# --------------------------------------------------------------------------- #
# The orchestrator + the compose_pages deterministic fallback (Decision 8)    #
# --------------------------------------------------------------------------- #


def defacsimile(
    simulacra: Sequence[PageSimulacrum],
    root_anchor: SourceAnchor,
    *,
    adjudicator: object = None,
    mode: str = "single_pass",
) -> DeFacsimiledDocument:
    """Level 2: compose the page simulacra into a coherent document + its ledger.

    The ADJUDICATOR (an LLM workflow over 2-page seam windows) DECIDES each
    candidate as DROP/DEDUP/REJOIN/KEEP/REORDER; deterministic affordances only
    surface candidates. When ``adjudicator`` is ``None`` (or unavailable), the
    subsystem degrades per-window to ``compose_pages`` — emitting typed
    ``method="deterministic_fallback"`` claims (Decision 8), NOT a route switch.

    ``mode`` selects the composer (ADDITIVE — M1 is the default, unchanged):
      * ``"single_pass"`` (M1) — the fixed 2-page-window one-shot fold below.
      * ``"blackboard"`` (M3) — the stigmergic blackboard composer
        (``blackboard.defacsimile_blackboard``): a shared journal of typed marks
        that knowledge sources iterate to a fixpoint. Same ``verify_ledger`` gate,
        same frozen carriers. The workspace journal is discarded here (use
        ``blackboard.defacsimile_blackboard`` directly to persist it).

    The produced ledger is ALWAYS gated by ``verify_ledger`` before the document is
    returned — a record is never emitted with an unverified ledger. If the
    adjudicated ledger fails the gate, the subsystem falls back deterministically
    (a failed model ledger never reaches the output).
    """
    if mode == "blackboard":
        from lawvm.ingest.blackboard import defacsimile_blackboard

        doc, _workspace = defacsimile_blackboard(
            simulacra, root_anchor, adjudicator=adjudicator
        )
        return doc
    if mode != "single_pass":
        raise ValueError(
            f"defacsimile mode must be 'single_pass' or 'blackboard'; got {mode!r}"
        )

    ledger: DeFacsimileLedger | None = None
    if adjudicator is not None and getattr(adjudicator, "is_available", lambda: True)():
        adjudicated = adjudicator.adjudicate_document(simulacra)  # ty: ignore[unresolved-attribute]
        reduced = apply_ledger(simulacra, adjudicated, root_anchor)
        if not verify_ledger(simulacra, adjudicated, reduced):
            ledger = adjudicated

    if ledger is None:
        ledger = _deterministic_fallback_ledger(simulacra)

    reduced = apply_ledger(simulacra, ledger, root_anchor)
    violations = verify_ledger(simulacra, ledger, reduced)
    if violations:
        raise LedgerVerificationError(
            "de-facsimile ledger failed verification even under deterministic "
            f"fallback: {violations}"
        )
    return DeFacsimiledDocument(
        root=reduced, page_count=len(simulacra), ledger=ledger
    )


def _deterministic_fallback_ledger(
    simulacra: Sequence[PageSimulacrum],
) -> DeFacsimileLedger:
    """Build a ledger equivalent to ``compose_pages`` over the simulacra (Decision 8).

    ``compose_pages`` is invoked UNCHANGED on ``[p.nodes for p in simulacra]`` to
    decide the joins; the result is re-expressed as typed
    ``method="deterministic_fallback"`` REJOIN claims (paragraph/table stitches)
    so the fallback is a first-class, auditable, verified ledger — not a bypass.
    Un-joined pages produce an empty ledger (identity fold).
    """
    from lawvm.core.source_document.composition import (
        DefaultContinuationJudge,
    )

    judge = DefaultContinuationJudge()
    claims: list[DeFacsimileClaim] = []
    # An open CHAIN of parts to be stitched into ONE REJOIN claim (a paragraph or
    # table may run across 3+ pages — a single claim owns every part, preserving
    # claim-disjointness). ``chain`` is the list of (SpanRef, node) accumulated.
    chain: list[tuple[SpanRef, SourceDocumentNode]] = []

    def _flush() -> None:
        if len(chain) >= 2:
            claims.append(
                DeFacsimileClaim(
                    op=DeFacsimileOp.REJOIN,
                    targets=tuple(ref for ref, _ in chain),
                    tier=_weakest([n.assurance_tier for _, n in chain]),
                    corroborating_producers=("compose_pages",),
                    method="deterministic_fallback",
                    rationale="compose_pages continuation join (fallback)",
                )
            )

    for p in simulacra:
        for top_idx, node in enumerate(p.nodes):
            if node.kind is SourceDocumentNodeKind.FOOTNOTE:
                continue
            ref = SpanRef(p.page_num, (top_idx,))
            open_node = chain[-1][1] if chain else None
            joins = open_node is not None and (
                (
                    open_node.kind is SourceDocumentNodeKind.TABLE
                    and node.kind is SourceDocumentNodeKind.TABLE
                    and judge.continues_table(open_node, node)
                )
                or (
                    open_node.kind is SourceDocumentNodeKind.PARAGRAPH
                    and node.kind is SourceDocumentNodeKind.PARAGRAPH
                    and judge.continues_paragraph(open_node, node)
                )
            )
            if joins:
                chain.append((ref, node))
            else:
                _flush()
                chain = [(ref, node)]
    _flush()
    return DeFacsimileLedger(claims=tuple(claims))
