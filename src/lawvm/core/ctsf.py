"""Canonical Text-State Form (CTSF) — task #184.

A *constructive whitelist* successor to the neutralizer blacklist
(``_section_diff_is_bench_neutralized`` and the ad-hoc "ignore whitespace /
dot-leaders / RetainText / former-wording banner" rules).

Design source:  (§1) and
.

Concept
-------
Normative-for-replay content is *exactly* what the amendment grammar can
address, read, or write: unit **labels**, unit **kind**, **hierarchy /
containment** (child order), **occupancy state** (live/repealed/…), and
grammar-normalized **wording** and **heading**.  Everything a node carries that
is not one of those is editorial *by construction*.

The blacklist proves each artifact ignorable (open-ended; a bug-masking hole per
campaign).  CTSF inverts the burden of proof: it *builds* the addressable form
and declares everything outside it editorial.  Anything a node carries that is
not representable in CTSF v0 (complex tables, non-textual attachments,
format-sensitive layout) becomes a **typed residual** ``CNF_UNSUPPORTED_<kind>``
— never a silent drop.

DISCLAIMER (carried in code and docs, per the Fable rename ruling):

    CTSF-equality is the equality relation for LawVM replay text-state claims;
    it is NOT a claim that discarded presentation can never matter legally.

Scope of v0
-----------
* Constructive projection ``to_ctsf`` over ``SemanticStructureNode`` (the
  logical legal IR — *not* raw visual layout).
* The control-pair **admission gate** (``ctsf_admission_gate.py``): no editorial
  rule may enter CTSF without its four control-pair obligations.
* A parallel, READ-ONLY telemetry surface (``ctsf_equal`` + residual inventory).
  This module is *not* wired into the bench headline or any gate: importing it
  must leave default bench output byte-identical.

Out of scope for v0 (follow-ups, not built here): the full ``STATE_INDEX.*``
commensurability layer, migrating *all* neutralizer rules, and making CTSF the
gating metric.
"""

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
from typing import Literal

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue
from lawvm.semantic.diff import (
    _is_editorial_or_empty_shell,
    _is_repeal_indicator,
    _normalize_heading_for_diff,
    _normalize_wording_for_diff,
)
from lawvm.semantic.model import (
    PrintedOrdinalReader,
    SemanticStructureNode,
    _node_wording_facet,
    is_semantic_facet_kind,
)

CTSF_VERSION = "v0"

# The disclaimer, exported so telemetry surfaces and docs quote it verbatim.
CTSF_EQUALITY_DISCLAIMER = (
    "CTSF-equality is the equality relation for LawVM replay text-state claims; "
    "it is NOT a claim that discarded presentation can never matter legally."
)

# ---------------------------------------------------------------------------
# Occupancy state — the amendment-grammar-addressable occupancy field (§1.2).
# ---------------------------------------------------------------------------

OccupancyState = Literal["live", "repealed", "empty_shell"]

# ---------------------------------------------------------------------------
# Typed residuals — CNF_UNSUPPORTED_<kind>.  A node carrying something CTSF v0
# cannot represent addressably emits one of these instead of silently dropping.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CTSFResidual:
    """A typed 'CTSF v0 cannot represent this addressably' marker.

    ``kind`` is a ``CNF_UNSUPPORTED_<CONSTRUCT>`` token.  ``witness`` is a
    content-hash + snippet so a reviewer can confirm the projection did not eat a
    real divergence (witnessed elision, §1.3(4)).
    """

    kind: str
    address: str
    witness: str
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        item = {"kind": self.kind, "address": self.address, "witness": self.witness}
        if self.detail:
            item["detail"] = self.detail
        return item


def _residual_kind(construct: str) -> str:
    return f"CNF_UNSUPPORTED_{construct.upper()}"


# ---------------------------------------------------------------------------
# Projection witnesses — every elided editorial fragment emits an auditable
# witness (hash + snippet), so losslessness = the audit trail retains a section
# of the fiber (§1.3(4)).
# ---------------------------------------------------------------------------


def ctsf_witness(text: str) -> str:
    """Content hash + leading snippet for an elided fragment (self-evidencing)."""
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
    snippet = text[:60].replace("\n", " ")
    return f"{digest}/{snippet!r}"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CTSFElisionWitness:
    """One witnessed editorial elision, tagged with the rule that discarded it."""

    rule_id: str
    address: str
    witness: str

    def to_dict(self) -> dict[str, str]:
        return {"rule_id": self.rule_id, "address": self.address, "witness": self.witness}


# ---------------------------------------------------------------------------
# The CTSF node — the constructive whitelist.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CTSFNode:
    """The canonical text-state form of one addressable unit.

    Fields are *exactly* what the amendment grammar can address/read/write:

    * ``address`` — the addressing path (kind:label chain from the root).
    * ``kind`` — unit kind (section/subsection/item/…): amendments name it.
    * ``label`` — identity label ("111", "2"): amendments target it.
    * ``occupancy_state`` — live/repealed/empty_shell: repeal presupposes a live
      target; the grammar reads and writes occupancy.
    * ``normalized_heading`` — grammar-normalized heading facet.
    * ``normalized_text`` — grammar-normalized wording (the quoted-span matcher's
      own normalization defines text equality, §1.1 corollary).
    * ``child_order`` — the ordered child CTSF nodes; containment is normative
      because addressing paths traverse it.

    Anything a node carried that is not one of the above is either an editorial
    elision (witnessed) or a typed ``CNF_UNSUPPORTED_*`` residual.
    """

    address: str
    kind: str
    label: str
    occupancy_state: OccupancyState
    normalized_heading: str
    normalized_text: str
    child_order: tuple[CTSFNode, ...] = ()
    residuals: tuple[CTSFResidual, ...] = ()
    elisions: tuple[CTSFElisionWitness, ...] = ()

    def to_dict(self) -> dict[str, WireValue]:
        item: dict[str, WireValue] = {
            "address": self.address,
            "kind": self.kind,
            "label": self.label,
            "occupancy_state": self.occupancy_state,
        }
        if self.normalized_heading:
            item["normalized_heading"] = self.normalized_heading
        if self.normalized_text:
            item["normalized_text"] = self.normalized_text
        if self.child_order:
            item["child_order"] = [c.to_dict() for c in self.child_order]
        if self.residuals:
            item["residuals"] = [r.to_dict() for r in self.residuals]
        if self.elisions:
            item["elisions"] = [e.to_dict() for e in self.elisions]
        return item

    # -- CTSF-equality: exactly the addressable fields; residuals/elisions are
    # audit metadata and never participate in the equality relation. --
    def _equality_key(self) -> tuple[JsonValue, ...]:
        return (
            self.kind,
            self.label,
            self.occupancy_state,
            self.normalized_heading,
            self.normalized_text,
            tuple(c._equality_key() for c in self.child_order),
        )


def _occupancy_of(node: SemanticStructureNode) -> OccupancyState:
    if _is_repeal_indicator(node):
        return "repealed"
    if _is_editorial_or_empty_shell(node):
        # An empty shell whose repeal is explicitly marked is repealed; an
        # untyped empty shell is distinguished from live so occupancy equality is
        # meaningful, but repeal is not asserted without a basis.
        if node.label_basis in ("editorial_repeal_notice", "repeal_placeholder"):
            return "repealed"
        return "empty_shell"
    return "live"


def _addressable_child(child: SemanticStructureNode) -> bool:
    # Facet-kind children (heading/intro/wrapUp) are folded into the parent's
    # heading/text; they are not addressable *units* of their own.
    return not is_semantic_facet_kind(child.kind)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CTSFWordingElision:
    """One editorial span a frontend rule cut from a unit's wording facet.

    ``rule_id`` names the frontend rule that recognized the span; ``remaining``
    is the wording after the cut.  Core records a witness of the wording before
    the cut and does not interpret the span.
    """

    rule_id: str
    remaining: str


# A frontend wording-elision rule: given a unit's wording and the unit's own
# label, return the editorial span it recognizes, or ``None``.  The language
# and publisher conventions such a rule reads (banners, ordinal renderings)
# belong to the frontend; core runs the rules in order and treats each verdict
# as opaque.  ``to_ctsf`` applies none by default.
type CTSFWordingElider = Callable[[str, str], CTSFWordingElision | None]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CTSFWordingProfile:
    """Frontend wording cuts and the reader used by the final grammar normalization."""

    elisions: tuple[CTSFWordingElider, ...]
    ordinal_reader: PrintedOrdinalReader


type CTSFWordingRules = tuple[CTSFWordingElider, ...] | CTSFWordingProfile


def to_ctsf(
    node: SemanticStructureNode,
    *,
    wording_elisions: CTSFWordingRules = (),
    _path: str = "",
) -> CTSFNode:
    """Project a logical IR node into its Canonical Text-State Form.

    One-sided (computed from ``node`` alone, never from a pair) and idempotent on
    its addressable fields.  Editorial content is elided-with-witness; any
    construct CTSF v0 cannot represent addressably becomes a typed
    ``CNF_UNSUPPORTED_*`` residual rather than a silent drop.

    ``wording_elisions`` are the frontend's wording-elision rules, applied in
    order to each live unit's wording before grammar normalization; each cut
    emits a witness under the rule's own id.
    """
    label = "" if node.label.startswith("__") else node.label
    address = f"{_path}/{node.kind}:{label}" if _path else f"{node.kind}:{label}"

    residuals: list[CTSFResidual] = []
    elisions: list[CTSFElisionWitness] = []
    occupancy = _occupancy_of(node)

    # -- heading (grammar-normalized) --
    heading_facet = next((f for f in node.facets if f.kind == "heading"), None)
    normalized_heading = ""
    if heading_facet is not None and heading_facet.text:
        normalized_heading = _normalize_heading_for_diff(heading_facet.text)
        if normalized_heading != heading_facet.text:
            elisions.append(
                CTSFElisionWitness(
                    rule_id="ctsf.text.grammar_normalization",
                    address=address,
                    witness=ctsf_witness(heading_facet.text),
                )
            )

    # -- wording (grammar-normalized) --
    wording_facet = _node_wording_facet(node)
    raw_wording = ""
    if wording_facet is not None and wording_facet.text:
        raw_wording = wording_facet.text
    elif node.text:
        raw_wording = node.text
    normalized_text = ""
    if raw_wording and occupancy == "repealed":
        # ctsf.occupancy.repeal_tombstone_elision — a repealed unit's residual
        # wording is a consolidation tombstone banner / RetainText retained
        # phrase / publisher former-wording block.  None of it
        # is addressable (no amendment reads a repealed unit's tombstone text);
        # occupancy=repealed is the whole normative content.  Elide with witness.
        elisions.append(
            CTSFElisionWitness(
                rule_id="ctsf.occupancy.repeal_tombstone_elision",
                address=address,
                witness=ctsf_witness(raw_wording),
            )
        )
    elif raw_wording:
        stripped = raw_wording
        if isinstance(wording_elisions, CTSFWordingProfile):
            eliders = wording_elisions.elisions
            reader = wording_elisions.ordinal_reader
        else:
            eliders = wording_elisions
            reader = None
        for elide in eliders:
            cut = elide(stripped, node.label)
            if cut is None:
                continue
            elisions.append(
                CTSFElisionWitness(
                    rule_id=cut.rule_id,
                    address=address,
                    witness=ctsf_witness(stripped),
                )
            )
            stripped = cut.remaining
        normalized_text = _normalize_wording_for_diff(stripped, node.label, reader)
        if normalized_text != stripped:
            elisions.append(
                CTSFElisionWitness(
                    rule_id="ctsf.text.grammar_normalization",
                    address=address,
                    witness=ctsf_witness(stripped),
                )
            )

    # -- typed residuals for constructs CTSF v0 cannot address --
    residuals.extend(_typed_residuals(node, address))

    # -- children in order (containment is normative) --
    child_nodes: list[CTSFNode] = []
    for child in node.children:
        if not _addressable_child(child):
            continue
        child_nodes.append(
            to_ctsf(child, wording_elisions=wording_elisions, _path=address)
        )

    return CTSFNode(
        address=address,
        kind=node.kind,
        label=label,
        occupancy_state=occupancy,
        normalized_heading=normalized_heading,
        normalized_text=normalized_text,
        child_order=tuple(child_nodes),
        residuals=tuple(residuals),
        elisions=tuple(elisions),
    )


def _typed_residuals(node: SemanticStructureNode, address: str) -> list[CTSFResidual]:
    """Emit ``CNF_UNSUPPORTED_*`` residuals for constructs v0 cannot represent.

    Applied to the LOGICAL IR: physical layout is evidence, logical table/row/col
    structure is legal, cell text is text-state.  CTSF v0 does not yet model
    logical table structure addressably, so a table-bearing wording facet emits a
    typed residual rather than pretending the flat wording captured it.
    """
    out: list[CTSFResidual] = []
    for facet in node.facets:
        for table in facet.tables:
            witness_src = table.table_id or table.caption
            out.append(
                CTSFResidual(
                    kind=_residual_kind("TABLE"),
                    address=address,
                    witness=ctsf_witness(str(witness_src) or "table"),
                    detail="logical table structure not addressable in CTSF v0",
                )
            )
    return out


# ---------------------------------------------------------------------------
# The parallel metric surface — READ-ONLY telemetry (§5).  Never wired into the
# bench headline or any gate in v0.
# ---------------------------------------------------------------------------


def ctsf_equal(left: CTSFNode, right: CTSFNode) -> bool:
    """CTSF-equality: equality of the addressable fields only.

    Residuals and elision witnesses are audit metadata and do not participate.
    """
    return left._equality_key() == right._equality_key()


def ctsf_normalize_wording(
    text: str, *, label: str = "", ordinal_reader: PrintedOrdinalReader | None = None,
) -> str:
    """Apply the CTSF wording normalization used by semantic text-state.

    Comparison adapters must not grow private "CNF" normalizers that silently
    disagree with the constructive CTSF projection.  This small read-only
    helper exposes the same grammar normalization used for a node's wording
    facet; it does not decide occupancy, target scope, or replay authority.
    """

    if type(text) is not str or type(label) is not str:
        raise TypeError("ctsf_normalize_wording expects text and label strings")
    return _normalize_wording_for_diff(text, label, ordinal_reader)


def ctsf_normalize_heading(text: str) -> str:
    """Apply the CTSF heading normalization used by semantic text-state."""

    if type(text) is not str:
        raise TypeError("ctsf_normalize_heading expects a text string")
    return _normalize_heading_for_diff(text)


def ctsf_normalize_event_text(
    text: str,
    *,
    heading: bool = False,
    label: str = "",
    ordinal_reader: PrintedOrdinalReader | None = None,
) -> str:
    """Normalize a comparison event's text witness through CTSF rules.

    Heading normalization is intentionally followed by the wording grammar's
    presentation cleanup: semantic diff events may carry a heading facet whose
    source serialization contains the same line-wrap/hyphen artifacts as a
    wording facet.  This remains comparison-only and does not change a node.
    """

    if type(text) is not str or type(heading) is not bool or type(label) is not str:
        raise TypeError("ctsf_normalize_event_text received an invalid field type")
    normalized = ctsf_normalize_heading(text) if heading else text
    return ctsf_normalize_wording(normalized, label=label, ordinal_reader=ordinal_reader)


def collect_residuals(node: CTSFNode) -> tuple[CTSFResidual, ...]:
    out: list[CTSFResidual] = list(node.residuals)
    for child in node.child_order:
        out.extend(collect_residuals(child))
    return tuple(out)


def collect_elisions(node: CTSFNode) -> tuple[CTSFElisionWitness, ...]:
    out: list[CTSFElisionWitness] = list(node.elisions)
    for child in node.child_order:
        out.extend(collect_elisions(child))
    return tuple(out)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CTSFTelemetry:
    """Read-only per-statute CTSF comparison report.

    NOT a score and NOT a gate — a diagnostic surface reporting CTSF-equality
    plus the typed residual inventory of both sides.
    """

    ctsf_equal: bool
    replay_residuals: tuple[CTSFResidual, ...]
    oracle_residuals: tuple[CTSFResidual, ...]
    replay_elisions: tuple[CTSFElisionWitness, ...]
    oracle_elisions: tuple[CTSFElisionWitness, ...]
    disclaimer: str = CTSF_EQUALITY_DISCLAIMER

    def residual_inventory(self) -> dict[str, int]:
        inv: dict[str, int] = {}
        for r in (*self.replay_residuals, *self.oracle_residuals):
            inv[r.kind] = (inv[r.kind] if r.kind in inv else 0) + 1
        return inv

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "ctsf_version": CTSF_VERSION,
            "ctsf_equal": self.ctsf_equal,
            "residual_inventory": self.residual_inventory(),
            "replay_residuals": [r.to_dict() for r in self.replay_residuals],
            "oracle_residuals": [r.to_dict() for r in self.oracle_residuals],
            "replay_elisions": [e.to_dict() for e in self.replay_elisions],
            "oracle_elisions": [e.to_dict() for e in self.oracle_elisions],
            "disclaimer": self.disclaimer,
        }


def ctsf_telemetry(
    replay: SemanticStructureNode | None,
    oracle: SemanticStructureNode | None,
    *,
    wording_elisions: CTSFWordingRules = (),
) -> CTSFTelemetry:
    """Project BOTH sides to CTSF and report equality + typed residual inventory.

    Read-only telemetry: computing it changes nothing about replay, the oracle,
    or the bench headline.  ``wording_elisions`` is forwarded to ``to_ctsf``.
    """
    replay_ctsf = (
        to_ctsf(replay, wording_elisions=wording_elisions) if replay is not None else None
    )
    oracle_ctsf = (
        to_ctsf(oracle, wording_elisions=wording_elisions) if oracle is not None else None
    )
    if replay_ctsf is None or oracle_ctsf is None:
        equal = replay_ctsf is None and oracle_ctsf is None
    else:
        equal = ctsf_equal(replay_ctsf, oracle_ctsf)
    return CTSFTelemetry(
        ctsf_equal=equal,
        replay_residuals=collect_residuals(replay_ctsf) if replay_ctsf else (),
        oracle_residuals=collect_residuals(oracle_ctsf) if oracle_ctsf else (),
        replay_elisions=collect_elisions(replay_ctsf) if replay_ctsf else (),
        oracle_elisions=collect_elisions(oracle_ctsf) if oracle_ctsf else (),
    )
