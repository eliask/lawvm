"""Export a replay-derived transition-graph projection for a statute.

LawVM's Python replay engine resolves legal targets and amendment language.
This exporter runs that engine once for a statute, then re-materializes the
point-in-time tree at every change-date and emits a self-contained SQLite
projection that a browser can use to RENDER the statute and optionally
FOLD HASH-CHECKED DISPLAY PATCHES without ever resolving legal targets or
interpreting amendment text itself. The projection is evidence for that run,
not independent legal authority or publication normativity.

Three operation levels (see the module docstring chain in the design notes):

* L1 source ops (amendment language) live only inside the compiler.
* L2 resolved legal operations ("at address A, effective D, replace/insert/
  repeal payload P") are produced by the engine and carried for *display* on
  each transition (``legal_op_kind`` / ``legal_op_summary``).
* L3 replay-derived tree transitions ("at path P with subtree hash H_pre, set/delete
  to payload Q; resulting subtree hash H_post") are the cheap, safe artifacts a
  JS reducer can apply with hash assertions.

The schema is documented in ``SCHEMA_VERSION`` and the ``CREATE TABLE``
statements below. All cross-referenceable entities use canonical GLOBAL ids
(statute ids, source ids, preparatory/source-reference ids, address strings);
content subtrees are de-duplicated by sha256.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import time
from copy import deepcopy
from pathlib import Path
from typing import Any
from collections.abc import Callable, Sequence

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import structural_subtree_hash as structural_subtree_hash
from lawvm.core.observation_registry import get_finding_spec
from lawvm.finland.references.derivation_edges import (
    DerivationEdgeSet,
    DerivationResidual as FiDerivationResidual,
)
from lawvm.substrate.relation_edge import (
    AuthorityPlane,
    DeltaVerificationAssessment,
    EdgeStatus,
    DerivationEvidenceRelation,
    DerivationResidualProtocol,
    RelationKind,
    SCHEMA_RELATION_EDGE,
    TargetSetSemantics,
    VerificationLevel,
    _is_registered_delta_assessment,
    _require_content_hash,
    edge_authority_violation,
    recompute_edge_id,
)
from lawvm.substrate.model_code_derivation import (
    DerivationResidual as ModelCodeDerivationResidual,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.tools.transition_graph_interlinks import (
    InterlinkTargetPreviewContext,
    LawvmInterlinkExportProvider,
    LawvmInterlinkRow as LawvmInterlinkRow,
    RenderedTextSegment,
    enrich_lawvm_interlink_targets,
    place_lawvm_interlinks,
    placement_summary,
    rendered_text_segments,
)
from lawvm.tools.transition_graph_overlays import (
    SURFACE_OVERLAY_ROW_COLUMNS,
    LawvmSurfaceOverlayExportProvider,
    overlay_row_sql_values,
    place_lawvm_surface_overlays,
)
from lawvm.tools.transition_graph_profile import TransitionGraphExportProfile

# Typed derivation-assessment/residual tables and the removal of the generic
# execution-permission projection column require a new durable schema version;
# v1 is not changed in place.
SCHEMA_VERSION = "transition-graph.v2"
ADDRESS_NAMESPACE_RULE_ID = "transition_graph.address_namespace.transparent_wrapper"

# Base-version sentinel effective date used by compile_timelines for the
# snapshot-genesis (unamended) provision content. It is not a real calendar
# change-date.
_BASE_SENTINEL_DATE = "0000-00-00"

@dataclasses.dataclass(frozen=True, slots=True)
class TransitionRow:
    transition_id: str
    sequence: int
    effective_date: str
    expires_date: str
    action: str
    target_address: str
    pre_hash: str
    post_hash: str
    payload_hash: str
    legal_op_kind: str
    legal_op_summary: str
    source_id: str
    he_ref: str
    source_ref: str
    flags: str

    def with_source_ref(self, source_ref: str) -> "TransitionRow":
        return dataclasses.replace(self, he_ref=source_ref, source_ref=source_ref)

    def sql_values(self) -> tuple[object, ...]:
        return (
            self.transition_id,
            self.sequence,
            self.effective_date,
            self.expires_date,
            self.action,
            self.target_address,
            self.pre_hash,
            self.post_hash,
            self.payload_hash,
            self.legal_op_kind,
            self.legal_op_summary,
            self.source_id,
            self.he_ref,
            self.source_ref,
            self.flags,
        )


@dataclasses.dataclass(frozen=True, slots=True)
class SourceArtifactRow:
    source_id: str
    kind: str
    canonical_id: str
    title: str
    url: str
    content_hash: str
    date: str

    def sql_values(self) -> tuple[object, ...]:
        return (
            self.source_id,
            self.kind,
            self.canonical_id,
            self.title,
            self.url,
            self.content_hash,
            self.date,
        )


@dataclasses.dataclass(frozen=True, slots=True)
class CheckpointRow:
    date: str
    address_prefix: str
    tree_hash: str
    active_node_count: int

    def sql_values(self) -> tuple[object, ...]:
        return (self.date, self.address_prefix, self.tree_hash, self.active_node_count)


@dataclasses.dataclass(frozen=True, slots=True)
class ActiveAtRow:
    date: str
    address: str
    content_hash: str
    transition_id: str = ""

    def with_transition_id(self, transition_id: str) -> "ActiveAtRow":
        return dataclasses.replace(self, transition_id=transition_id)

    def sql_values(self) -> tuple[object, ...]:
        return (self.date, self.address, self.content_hash, self.transition_id)


@dataclasses.dataclass(frozen=True, slots=True)
class InitialStateRow:
    """One covering unit in the snapshot-genesis replay baseline.

    This is deliberately a separate lane from ``checkpoints``/``active_at``:
    the snapshot-genesis tree is the engine's replay baseline, not an invented
    in-force calendar instant.  Keeping the sentinel and provenance explicit
    lets a consumer compare the first dated checkpoint/history with the real
    pre-amendment text without pretending that there is a day before
    commencement in the statute's displayed date axis.  The v1 replay-derived
    transition stream remains empty-seeded for compatibility; this table is
    the explicit baseline lane consumed by history/localization projections.
    """

    address: str
    content_hash: str
    source_id: str
    effective_date: str = _BASE_SENTINEL_DATE
    document_order: int = 0  # display order only; address remains the identity

    def sql_values(self) -> tuple[object, ...]:
        return (
            self.address,
            self.content_hash,
            self.source_id,
            self.effective_date,
            self.document_order,
        )


@dataclasses.dataclass(frozen=True, slots=True)
class DisplayNodeRow:
    date: str
    address: str
    kind: str
    label: str
    num: str
    heading: str

    def sql_values(self) -> tuple[object, ...]:
        return (self.date, self.address, self.kind, self.label, self.num, self.heading)


@dataclasses.dataclass(frozen=True, slots=True)
class EdgeRow:
    edge_id: str
    kind: str
    from_id: str
    to_id: str
    payload: str

    def sql_values(self) -> tuple[object, ...]:
        return (self.edge_id, self.kind, self.from_id, self.to_id, self.payload)


@dataclasses.dataclass(frozen=True, slots=True)
class DerivationEdgeRow:
    """One typed FI derivation/relation edge projected into the exported graph.

    Carries the substrate ``lawvm.legal_relation_edge.v0`` identity (content-
    addressed ``edge_id``, ``relation_kind``, ``authority_plane``, and
    ``verification_level``) plus the FI-layer ``derivation_kind`` (textual |
    model_code | conformance | citation).  A typed assessment id travels with
    positive derivation relations so a viewer can render the four
    categorically-distinct relationships WITHOUT re-deriving them.  No generic
    execution-permission column is projected. The full edge body is stored as
    ``edge_json`` so the checkable claim travels intact.
    """

    edge_id: str
    derivation_kind: str
    relation_kind: str
    authority_plane: str
    verification_level: str
    assessment_id: str
    source_ref: str
    target_ref: str
    edge_status: str
    edge_json: str

    def sql_values(self) -> tuple[object, ...]:
        return (
            self.edge_id,
            self.derivation_kind,
            self.relation_kind,
            self.authority_plane,
            self.verification_level,
            self.assessment_id,
            self.source_ref,
            self.target_ref,
            self.edge_status,
            self.edge_json,
        )


@dataclasses.dataclass(frozen=True, slots=True)
class DerivationAssessmentRow:
    """One retained delta assessment, including negative outcomes."""

    assessment_id: str
    status: str
    basis_ref: str
    derived_ref: str
    assessment_json: str

    def sql_values(self) -> tuple[object, ...]:
        return (
            self.assessment_id,
            self.status,
            self.basis_ref,
            self.derived_ref,
            self.assessment_json,
        )


@dataclasses.dataclass(frozen=True, slots=True)
class DerivationResidualRow:
    """One retained derivation residual, including unpaired/duplicate rows."""

    residual_id: str
    occurrence_index: int
    kind: str
    residual_json: str

    def sql_values(self) -> tuple[object, ...]:
        return (self.residual_id, self.occurrence_index, self.kind, self.residual_json)


@dataclasses.dataclass(frozen=True, slots=True)
class EvidenceEventRow:
    event_id: str
    surface: str
    kind: str
    role: str
    severity: str
    phase: str
    source_id: str
    effective_date: str
    target_address: str
    rule_id: str
    title: str
    detail_json: str

    def sql_values(self) -> tuple[object, ...]:
        return (
            self.event_id,
            self.surface,
            self.kind,
            self.role,
            self.severity,
            self.phase,
            self.source_id,
            self.effective_date,
            self.target_address,
            self.rule_id,
            self.title,
            self.detail_json,
        )


# ---------------------------------------------------------------------------
# Structural subtree hashing (L3 proof/checking primitive)
# ---------------------------------------------------------------------------


# Canonical implementation lives in lawvm.core.ir_helpers so the apply-time
# WriteReceipt producer and this exporter share the single frozen recipe
# (CERTIFIED_TREE_TRANSITION_TRACE_V0.md §2.2). Re-exported here because this
# module historically owned it.


def _subtree_json(node: IRNode) -> bytes:
    """Canonical JSON encoding of an IRNode subtree for content_blobs storage."""
    return json.dumps(node.to_jsonable_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


# ---------------------------------------------------------------------------
# Address traversal
# ---------------------------------------------------------------------------


def _node_address_string(path: tuple[tuple[str, str], ...]) -> str:
    """Render a node path as a canonical address string ("chapter:1/section:3")."""
    return "/".join(f"{kind}:{label}" for kind, label in path)


def _unique_child_label(child: IRNode, kind: str, label: str, used: dict[tuple[str, str], int]) -> str:
    """Disambiguate a child's address label against earlier same-kind/label siblings.

    Covering/display addresses are keyed by ``kind:label``; that is unique under a
    well-formed tree but NOT under source anomalies — some enacted UK XML carries
    two siblings with the same printed number (e.g. RTA 1988 s.113 has two
    ``<Pnumber>2</Pnumber>`` subsections, ids ``section-113-2n1``/``-2n2``, and no
    (1)). Those are faithful source data that must round-trip, not be deduped. The
    first occurrence keeps the bare label (so ordinary trees — all of Finland — are
    unchanged); a colliding sibling is suffixed with its stable source id (eId/id)
    or, failing that, its occurrence ordinal, so each node gets a distinct address
    and the covering set tiles without overlap.
    """
    key = (kind, label)
    seen = used.get(key, 0)
    used[key] = seen + 1
    if seen == 0:
        return label
    source_key = str(child.attrs.get("eId") or child.attrs.get("id") or "").strip()
    candidate = f"{label}#{source_key or seen + 1}"
    # A malformed source can repeat the same eId/id as well as the printed
    # label.  Keep suffixing until the rendered label itself is unused; the
    # base-label counter alone would otherwise hand two nodes the same address
    # and the exporter would overwrite one in its address-keyed state.
    candidate_key = (kind, candidate)
    if candidate_key in used:
        ordinal = seen + 1
        while (kind, f"{candidate}#{ordinal}") in used:
            ordinal += 1
        candidate = f"{candidate}#{ordinal}"
    used[(kind, candidate)] = 1
    return candidate


def _iter_addressed_nodes(
    root: IRNode,
    prefix: tuple[tuple[str, str], ...] = (),
) -> list[tuple[str, IRNode]]:
    """Yield (address_string, node) for every labeled descendant of ``root``.

    The root body itself is unlabeled and skipped; labeled structural nodes
    (chapters, sections, subsections, ...) become addressable rows. Returned in
    document order. Colliding same-kind/label siblings are disambiguated (see
    :func:`_unique_child_label`) so addresses stay unique even over anomalous
    source.
    """
    out: list[tuple[str, IRNode]] = []

    def _walk(
        node: IRNode,
        path_prefix: tuple[tuple[str, str], ...],
        used: dict[tuple[str, str], int],
    ) -> None:
        for child in node.children:
            kind = str(child.kind)
            label = child.label or ""
            if label:
                path = path_prefix + ((kind, _unique_child_label(child, kind, label, used)),)
                out.append((_node_address_string(path), child))
                # A labeled node starts a new sibling namespace.  In contrast,
                # an unlabeled wrapper is transparent and must keep the parent
                # namespace (otherwise duplicate labels separated by a wrapper
                # silently reuse the bare address).
                _walk(child, path, {})
            else:
                _walk(child, path_prefix, used)

    _walk(root, prefix, {})
    return out


# Covering-frontier granularity. A covering unit is the deepest labeled node on
# each root-to-leaf path whose kind is in ``stop_kinds`` (the target depth) OR
# which has no labeled descendant of a ``stop_kind`` (a shallower leaf-stable
# unit). Structural ancestors (chapters, sections above a labeled subsection)
# are traversed through, never emitted, so the frontier still tiles the whole
# tree with no overlap — only the granularity of the tiling changes.
#
# "section" (legacy) tiled at chapter/top-level-section depth; "subsection"
# (default) descends to the §a:b.c subsection units the per-§ version trail
# needs, falling back to the section itself when a section has no labeled
# subsection children. The set of stop kinds is inclusive of everything down to
# the granularity so that, e.g., a section that is itself the leaf becomes a
# covering unit rather than being dropped.
_GRANULARITY_STOP_KINDS: dict[str, frozenset[str]] = {
    # Legacy whole-chapter tiling: stop at the shallowest labeled node.
    "chapter": frozenset(),
    # Section tiling: descend chapters, stop at sections.
    "section": frozenset({"section"}),
    # Subsection tiling (default): descend to labeled subsections; sections with
    # no labeled subsection child stay whole.
    "subsection": frozenset({"subsection"}),
}

DEFAULT_GRANULARITY = "subsection"


def covering_units(
    root: IRNode,
    slice_prefix: str = "",
    granularity: str = DEFAULT_GRANULARITY,
) -> list[tuple[str, IRNode]]:
    """Return the document-ordered covering set of addressable units.

    A covering unit is the deepest labeled node on each root-to-leaf path that is
    either at the requested ``granularity`` (``stop_kinds``) or is leaf-stable
    (has no labeled descendant of a stop kind). The covering units' full subtrees
    collectively reconstruct the whole (sliced) tree with no overlap, so a JS
    reducer can fold ``set_subtree`` / ``delete_subtree`` over them and rebuild +
    hash the entire tree.

    ``granularity``:
      * ``"chapter"``  — legacy: shallowest labeled node (chapters / top-level
        sections / heading). Coarse; one unit per chapter.
      * ``"section"``  — descend chapters, emit sections.
      * ``"subsection"`` (default) — descend to labeled subsections; a section
        with no labeled subsection child is itself the unit. This is what gives
        the replay-derived graph section/subsection-granular transitions.

    When ``slice_prefix`` is set, only units at or below that prefix are emitted
    (ancestors of the slice are traversed through to reach it).
    """
    stop_kinds = _GRANULARITY_STOP_KINDS.get(granularity)
    if stop_kinds is None:
        raise ValueError(f"unknown granularity {granularity!r}; expected one of {sorted(_GRANULARITY_STOP_KINDS)}")
    out: list[tuple[str, IRNode]] = []

    def _has_stop_descendant(node: IRNode) -> bool:
        """True if ``node`` has any labeled descendant whose kind is a stop kind."""
        for child in node.children:
            if (child.label or "") and str(child.kind) in stop_kinds:
                return True
            if _has_stop_descendant(child):
                return True
        return False

    def _emit_or_descend(node: IRNode, path: tuple[tuple[str, str], ...], addr: str) -> None:
        """Emit ``node`` as a covering unit, or descend if it is a structural
        ancestor of finer stop-kind units."""
        kind = str(node.kind)
        # Stop here when this node is itself at the target granularity, or when
        # nothing deeper reaches the target granularity (leaf-stable unit).
        if kind in stop_kinds or not _has_stop_descendant(node):
            out.append((addr, node))
            return
        _walk(node, path)

    def _walk(
        node: IRNode,
        prefix: tuple[tuple[str, str], ...],
        used: dict[tuple[str, str], int] | None = None,
    ) -> None:
        sibling_uses = used if used is not None else {}
        for child in node.children:
            kind = str(child.kind)
            label = child.label or ""
            if label:
                path = prefix + ((kind, _unique_child_label(child, kind, label, sibling_uses)),)
                addr = _node_address_string(path)
                if not slice_prefix:
                    _emit_or_descend(child, path, addr)
                    continue
                if addr == slice_prefix or addr.startswith(slice_prefix + "/"):
                    _emit_or_descend(child, path, addr)
                elif slice_prefix.startswith(addr + "/") or slice_prefix == addr:
                    # ancestor of the slice: descend to reach the slice
                    _walk(child, path)
                # else: outside slice, skip
            else:
                # Unlabeled wrappers are transparent for address scope.  Keep
                # the same sibling ledger so duplicate labels cannot collapse
                # when a wrapper separates the nodes.
                _walk(child, prefix, sibling_uses)

    _walk(root, ())
    return out


def _child_text(node: IRNode, kind: str) -> str:
    for child in node.children:
        if str(child.kind) == kind and child.text:
            return child.text.strip()
    return ""


def display_node_rows(
    date: str,
    root: IRNode,
    slice_prefix: str = "",
    active_addresses: frozenset[str] = frozenset(),
) -> list[DisplayNodeRow]:
    """Display metadata for every addressed node visible in a rendered slice.

    Fine-grained exports can store only subsection blobs in ``active_at``; the
    viewer then synthesizes chapter/section scaffold rows from addresses. Those
    scaffold rows still need engine-authored headings. Rows already present in
    ``active_at`` carry their own blob metadata and are intentionally skipped.
    """
    rows: list[DisplayNodeRow] = []
    for addr, node in _iter_addressed_nodes(root):
        if addr in active_addresses:
            continue
        if slice_prefix and not (
            addr == slice_prefix
            or addr.startswith(slice_prefix + "/")
            or slice_prefix.startswith(addr + "/")
        ):
            continue
        rows.append(
            DisplayNodeRow(
                date=date,
                address=addr,
                kind=str(node.kind),
                label=str(node.label or ""),
                num=_child_text(node, "num"),
                heading=_child_text(node, "heading"),
            )
        )
    return rows


def reproducible_tree_hash(units: list[tuple[str, str]]) -> str:
    """Hash an (address, subtree_hash) covering set, ordered by address.

    This is the replay checkpoint hash. It is reproducible by a JS reducer
    that folds the same covering-unit transitions, because it depends only on
    the covering set and each unit's subtree hash (sorted by address for a
    canonical order) — never on engine internals or document order. Document
    order for rendering is preserved separately via ``active_at`` rowid order.
    Renumbers/relabels change the address itself, so structural reordering that
    matters legally is still reflected in the hash.
    """
    h = hashlib.sha256()
    for addr, subtree_hash in sorted(units, key=lambda u: u[0]):
        h.update(addr.encode("utf-8"))
        h.update(b"\x00")
        h.update(subtree_hash.encode("utf-8"))
        h.update(b"\x01")
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Change-date computation
# ---------------------------------------------------------------------------


def resolve_commencement_date(
    timelines: dict[LegalAddress, Any],
    *,
    profile: TransitionGraphExportProfile | None = None,
) -> str:
    """Resolve the statute's real commencement (display axis), or ``""``.

    The engine seeds the snapshot-genesis (unamended) provision content at the
    ``0000-00-00`` base sentinel, which is load-bearing for ``--query-type
    governing`` but is NOT a real calendar date. For the viewer/cert *display*
    axis we need the real commencement so the as-enacted version anchors at the
    date the law actually came into force instead of at its first amendment.

    Source precedence:

    1. The jurisdiction profile's commencement resolver. When the jurisdiction
       has no unique legal commencement witness, it returns ``""``.
    2. The FRBR issue/signature date (``enacted``) carried on the base-version
       provisions (effective == ``0000-00-00``).
    3. Otherwise ``""`` (caller keeps the sentinel-dropping behavior).
    """
    export_profile = profile or _default_export_profile()
    commencement = export_profile.commencement_date(timelines)
    if commencement:
        return commencement

    # FRBR fallback: the enacted date stamped on base-version provisions.
    enacted: set[str] = set()
    for timeline in timelines.values():
        for version in timeline.versions:
            if version.effective == _BASE_SENTINEL_DATE and version.enacted:
                enacted.add(version.enacted)
    if len(enacted) == 1:
        return next(iter(enacted))
    return ""


def compute_change_dates(
    timelines: dict[LegalAddress, Any],
    *,
    profile: TransitionGraphExportProfile | None = None,
) -> list[str]:
    """Return the sorted list of real calendar change-dates from timelines.

    The union of every version effective/expires date. The ``0000-00-00`` base
    sentinel is the engine's placeholder for the snapshot-genesis (unamended) content;
    for the display axis it is SUBSTITUTED with the statute's real commencement
    (see :func:`resolve_commencement_date`) rather than dropped, so that
    ``change_dates[0]`` is the commencement — the as-enacted version's window
    then reads ``<commencement>–<first amendment>`` instead of starting at the
    first amendment. Empty strings are excluded. An expiry date D is itself a
    change-date: the provision is gone on/after D, so the tree at D differs.

    Only the EXPORT/display axis is affected; the engine seed and
    ``compile_timelines``' base ``effective`` keep the ``0000-00-00`` sentinel
    (load-bearing for ``--query-type governing``).
    """
    dates: set[str] = set()
    commencement = resolve_commencement_date(timelines, profile=profile)
    if commencement:
        dates.add(commencement)
    for timeline in timelines.values():
        for version in timeline.versions:
            if version.effective and version.effective != _BASE_SENTINEL_DATE:
                dates.add(version.effective)
            if version.expires:
                dates.add(version.expires)
    return sorted(dates)


# ---------------------------------------------------------------------------
# L2 op indexing (for display annotation on transitions)
# ---------------------------------------------------------------------------


def _legal_op_summary(op: Any) -> str:
    """One-line human summary of a resolved L2 LegalOperation."""
    parts = [str(op.action)]
    if op.target is not None:
        parts.append(str(op.target))
    if op.destination is not None:
        parts.append(f"-> {op.destination}")
    src = op.source
    if src is not None and src.statute_id:
        parts.append(f"[{src.statute_id}]")
    return " ".join(parts)


def _index_ops_by_date(lo_ops: list[Any]) -> dict[str, list[Any]]:
    """Map effective_date -> [ops] for L2 display annotation.

    Used only to attach L2 display metadata to L3 transitions; never to resolve
    anything. Effective date comes from the op's source provenance.
    """
    index: dict[str, list[Any]] = {}
    for op in lo_ops:
        src = op.source
        eff = (src.effective if src is not None else "") or ""
        index.setdefault(eff, []).append(op)
    return index


def _index_ops_by_expiry_date(lo_ops: list[Any]) -> dict[str, list[Any]]:
    """Map expires-date -> [ops] whose fixed-term validity ends that day.

    A temporary act's scheduled lapse produces a real L3 transition on the
    expiry date with no op *effective* that day; this index lets the exporter
    attribute that transition to the act that scheduled the expiry instead of
    exporting an unexplained deletion/reversion.
    """
    index: dict[str, list[Any]] = {}
    for op in lo_ops:
        src = op.source
        exp = (src.expires if src is not None else "") or ""
        if exp:
            index.setdefault(exp, []).append(op)
    return index


def _address_top_kind(address: str) -> str:
    """Return the kind of an address's first segment (e.g. 'section' from 'section:40')."""
    if not address:
        return ""
    return address.split("/", 1)[0].split(":", 1)[0]


def _align_address_to_kind(covering_address: str, target_kind: str) -> str:
    """Drop leading container segments from ``covering_address`` above ``target_kind``.

    UK op targets are addressed from the section/schedule level (``section:40``,
    ``schedule:24/paragraph:1``) while covering-unit addresses are the full tree
    path and carry leading container segments (``part:Part I/section:40``). To
    attribute an op to a covering unit we realign the covering address at the
    op-target's top kind. Returns "" when that kind is absent. FI op targets are
    already container-qualified to the same depth as their covering addresses, so
    this realignment is a no-op there (the first segment is already the target's
    kind).
    """
    if not target_kind:
        return ""
    segments = covering_address.split("/")
    for i, seg in enumerate(segments):
        if seg.split(":", 1)[0] == target_kind:
            return "/".join(segments[i:])
    return ""


def _ops_for_covering(ops_on_date: list[Any], covering_address: str) -> list[Any]:
    """Return ops on a date that provenance-attribute to ``covering_address``.

    An op attributes to a changed covering unit when its resolved target is:

    * exactly the covering address,
    * a descendant of it (``target`` startswith ``covering_address + "/"``) —
      e.g. a §a.2 amendment landing inside a section covering unit, or
    * an ancestor of it (``covering_address`` startswith ``target + "/"``) —
      e.g. a whole-section replace whose derived change is observed at the
      subsection units that tile that section.

    The ancestor case is what carries amendment provenance down to the finer
    subsection/paragraph transitions: when only the whole section is the op
    target but the diff materialized at subsection granularity, every changed
    subsection of that section is attributed to the amending säädös.

    The same three relations are retried after realigning the covering address
    at the op-target's top kind (see :func:`_align_address_to_kind`), so ops
    addressed from a shallower level than the covering path — UK section/schedule
    targets under part-qualified covering addresses — still attribute. FI targets
    align at the first segment already, so the retry is a no-op there.
    """
    out: list[Any] = []
    for op in ops_on_date:
        target = str(op.target) if op.target is not None else ""
        if not target:
            continue
        if (
            target == covering_address
            or target.startswith(covering_address + "/")
            or covering_address.startswith(target + "/")
        ):
            out.append(op)
            continue
        aligned = _align_address_to_kind(covering_address, _address_top_kind(target))
        if aligned and (
            target == aligned
            or target.startswith(aligned + "/")
            or aligned.startswith(target + "/")
        ):
            out.append(op)
    return out


# ---------------------------------------------------------------------------
# Engine invocation + per-date oracle materialization
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True, slots=True)
class ReplayBundle:
    """Everything captured from a single authoritative engine replay."""

    statute_id: str  # canonical "301/2004"
    engine_id: str  # engine-facing "2004/301" (drives op-target/timeline keying)
    title: str
    result: Any  # ReplayResult
    lo_ops: list[Any]
    timelines: dict[LegalAddress, Any]
    change_dates: list[str]
    replay_findings: list[Any] = dataclasses.field(default_factory=list)
    failed_ops: list[Any] = dataclasses.field(default_factory=list)
    source_pathologies: list[Any] = dataclasses.field(default_factory=list)
    materialization_cache: dict[object, object] = dataclasses.field(default_factory=dict)


def run_engine_replay(
    statute_id_yearnum: str,
    *,
    profile: TransitionGraphExportProfile | None = None,
) -> ReplayBundle:
    """Compatibility wrapper for direct callers using the Finnish adapter.

    New jurisdiction-aware callers should pass the adapter's ``replay_runner``
    into :func:`export_transition_graph`; this shim exists so older synthetic
    tests can still monkeypatch one name.
    """
    from lawvm.finland.transition_graph_replay import run_fi_transition_graph_replay

    export_profile = profile or _default_export_profile()
    return run_fi_transition_graph_replay(statute_id_yearnum, profile=export_profile)


def _op_variant_kind(op: Any) -> str:
    """Return 'temporary' when the op carries a source-side expiry, else 'permanent'."""
    src = op.source
    if src is not None and (src.expires or ""):
        return "temporary"
    return "permanent"


def _sidecar_base_body(result: Any) -> IRNode:
    """Return the unamended-statute root IRNode from an adapter replay state.

    Finnish replay states expose ``result.ctx.base_ir`` (already an IRNode body).
    Generic IRStatute-shaped states (e.g. UK) expose ``result.base_ir`` with a
    ``body`` + ``supplements`` split; both are wrapped under one addressable root
    so the browser-side L2 folder sees the same covering surface the replay-derived
    transitions tile.
    """
    ctx = getattr(result, "ctx", None)
    if ctx is not None and getattr(ctx, "base_ir", None) is not None:
        return ctx.base_ir
    base_ir = getattr(result, "base_ir", None)
    if base_ir is not None and getattr(base_ir, "body", None) is not None:
        children = (*base_ir.body.children, *getattr(base_ir, "supplements", ()))
        return IRNode(kind=base_ir.body.kind, label=None, text="", children=tuple(children))
    raise AttributeError(
        "replay state exposes neither ctx.base_ir nor an IRStatute-shaped base_ir "
        "for the L2 sidecar base body"
    )


def _sidecar_migration_events(result: Any) -> list[Any]:
    """Return the replay state's migration events, or [] when none are tracked."""
    products = getattr(result, "products", None)
    if products is None:
        return []
    return list(getattr(products, "migration_events", ()) or [])


def emit_l2_sidecar(
    bundle: ReplayBundle,
    checkpoints: list[CheckpointRow],
    *,
    profile: TransitionGraphExportProfile | None = None,
) -> dict[str, Any]:
    """Build the JSON sidecar for independent browser-side L2 replay (Exp-2).

    Carries the base body tree and the full resolved L2 operation stream with
    the temporal/structural fields a JS folder needs: effective/expires dates,
    same-day ``sequence``, action, target/destination/anchor addresses, payload
    subtree, and variant kind. Plus the engine oracle checkpoint hashes so the
    JS folder can self-score WITHOUT consulting the replay-derived transition graph.
    """
    result = bundle.result
    export_profile = profile or _default_export_profile()
    base_body = _sidecar_base_body(result)  # IRNode root at snapshot genesis
    ops_json: list[dict[str, Any]] = []
    for op in bundle.lo_ops:
        src = op.source
        text_patch = None
        if op.text_patch is not None:
            tp = op.text_patch
            text_patch = {
                "kind": str(tp.kind),
                "match_text": tp.selector.match_text,
                "occurrence": tp.selector.occurrence,
                "end_occurrence": tp.selector.end_occurrence,
                "replacement": tp.replacement,
            }
        ops_json.append(
            {
                "op_id": op.op_id,
                "sequence": op.sequence,
                "action": str(op.action),
                "target": str(op.target) if op.target is not None else "",
                "anchor": str(op.anchor) if op.anchor is not None else "",
                "destination": str(op.destination) if op.destination is not None else "",
                "effective": (src.effective if src is not None else "") or "",
                "expires": (src.expires if src is not None else "") or "",
                "enacted": (src.enacted if src is not None else "") or "",
                "source_statute": export_profile.canonical_statute_id(src.statute_id) if src is not None and src.statute_id else "",
                "variant_kind": _op_variant_kind(op),
                "group_id": op.group_id or "",
                "payload": op.payload.to_jsonable_dict() if op.payload is not None else None,
                "text_patch": text_patch,
            }
        )
    migrations_json = [
        {
            "kind": me.kind,
            "from_address": str(me.from_address),
            "to_address": str(me.to_address),
            "effective": me.effective or "",
            "source_statute": export_profile.canonical_statute_id(me.source_statute) if me.source_statute else "",
        }
        for me in _sidecar_migration_events(result)
    ]
    source_gaps = _source_expression_gap_rows(bundle, profile=export_profile)
    return {
        "statute_id": bundle.statute_id,
        "title": bundle.title,
        "schema_version": SCHEMA_VERSION,
        "change_dates": bundle.change_dates,
        "base_body": base_body.to_jsonable_dict(),
        "ops": ops_json,
        "migration_events": migrations_json,
        "oracle_checkpoints": [
            {"date": row.date, "tree_hash": row.tree_hash, "active_node_count": row.active_node_count}
            for row in checkpoints
        ],
        "source_gaps": source_gaps,
    }


def _source_expression_gap_rows(
    bundle: ReplayBundle,
    *,
    profile: TransitionGraphExportProfile,
) -> list[dict[str, str]]:
    """Project explicitly recorded missing expression sources for the viewer.

    A gap is an evidence row, not a replacement source or a replay operation.
    Keeping it in the exported metadata lets the browser preserve the shared
    work clock while making the unresolved date visible.
    """

    rows: list[dict[str, str]] = []
    for pathology in bundle.source_pathologies:
        code = str(getattr(pathology, "code", "") or "")
        if code != "fi.expression_lane.amendment_payload_source_gap":
            continue
        detail = getattr(pathology, "detail", {})
        get = getattr(detail, "get", None)
        if not callable(get):
            continue
        raw_source = str(getattr(pathology, "source_statute", "") or "")
        if not raw_source:
            continue
        source_id = profile.canonical_statute_id(raw_source)
        rows.append(
            {
                "source_id": source_id,
                "language": str(get("language") or ""),
                "effective_date": str(get("effective_date") or ""),
                "code": code,
                "message": str(getattr(pathology, "message", "") or ""),
            }
        )
    rows.sort(key=lambda row: (row["effective_date"], row["source_id"], row["language"]))
    return rows


def materialize_oracle_tree(bundle: ReplayBundle, as_of: str) -> IRNode:
    """Compatibility wrapper for direct callers using the Finnish adapter.

    New jurisdiction-aware callers should pass the adapter's materializer into
    :func:`export_transition_graph`; this shim exists so older synthetic tests
    can still monkeypatch one name.
    """
    from lawvm.finland.transition_graph_replay import materialize_fi_transition_graph_tree

    return materialize_fi_transition_graph_tree(bundle, as_of)


# ---------------------------------------------------------------------------
# Export profile and compatibility id helpers
# ---------------------------------------------------------------------------


def _default_export_profile() -> TransitionGraphExportProfile:
    """Return the compatibility profile for legacy direct Python callers.

    CLI callers must select through ``transition_graph_adapter_for_jurisdiction``;
    this fallback preserves old tests and direct calls while keeping
    viewer-facing metadata, URL, source-ref, and corpus conventions outside the
    neutral interlink/cache helpers.
    """
    from lawvm.finland.transition_graph_profile import finland_transition_graph_export_profile

    return finland_transition_graph_export_profile()


def _canonical_statute_id(statute_id: str) -> str:
    """Compatibility wrapper for existing Finland transition-graph callers."""
    from lawvm.finland.statute_id import canonical_statute_id

    return canonical_statute_id(statute_id)


def _engine_statute_id(statute_id: str) -> str:
    """Compatibility wrapper for existing Finland transition-graph callers."""
    from lawvm.finland.statute_id import engine_statute_id

    return engine_statute_id(statute_id)


def _json_safe(value: Any) -> Any:
    """Return a JSON-serializable projection without dropping evidence fields."""
    if dataclasses.is_dataclass(value):
        return _json_safe(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _detail_json(value: Any) -> str:
    return json.dumps(_json_safe(value), ensure_ascii=False, sort_keys=True)


def _finding_evidence_title(kind: str, detail: dict[str, Any]) -> str:
    """Human title for a projected finding evidence row.

    Prefer the governed registry description (kind-level gloss).  Do not prefer
    ``detail.message`` — emitters often paraphrase the same registry line there.
    Fall back to message only when the kind is unregistered, then to the code.
    """
    spec = get_finding_spec(kind)
    if spec is not None and spec.description.strip():
        return spec.description.strip()
    message = detail.get("message")
    if isinstance(message, str) and message.strip():
        return message.strip()
    return kind


def _finding_evidence_rule_id(kind: str, detail: dict[str, Any]) -> str:
    for key in ("witness_rule_id", "rule_id"):
        value = detail.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return kind


def _canonical_source_id(
    value: object,
    *,
    profile: TransitionGraphExportProfile | None = None,
) -> str:
    source_id = str(value or "").strip()
    if not source_id:
        return ""
    export_profile = profile or _default_export_profile()
    return export_profile.canonical_statute_id(source_id)


def _source_effective_dates(
    lo_ops: list[Any],
    *,
    profile: TransitionGraphExportProfile | None = None,
) -> dict[str, str]:
    """Return source_id -> effective date only when the mapping is unambiguous."""
    export_profile = profile or _default_export_profile()
    by_source: dict[str, set[str]] = {}
    for op in lo_ops:
        src = getattr(op, "source", None)
        source_id = _canonical_source_id(
            getattr(src, "statute_id", "") if src is not None else "",
            profile=export_profile,
        )
        effective_raw = getattr(src, "effective", "") if src is not None else ""
        effective = str(effective_raw or "")
        if source_id and effective:
            by_source.setdefault(source_id, set()).add(effective)
    return {source_id: next(iter(dates)) for source_id, dates in by_source.items() if len(dates) == 1}


def _address_from_scope(
    *,
    target_unit_kind: object = "",
    target_label: object = "",
    target_section: object = "",
    target_chapter: object = "",
    target_part: object = "",
) -> str:
    kind = str(target_unit_kind or "")
    label = str(target_label or target_section or "")
    chapter = str(target_chapter or "")
    part = str(target_part or "")
    if kind == "part" and (label or part):
        return f"part:{label or part}"
    if kind == "chapter" and (label or chapter):
        return f"chapter:{label or chapter}"
    if kind == "section" and label:
        return f"chapter:{chapter}/section:{label}" if chapter else f"section:{label}"
    return ""


def _target_address_from_detail(detail: dict[str, Any]) -> str:
    explicit = str(detail.get("target_address") or detail.get("address") or "")
    if explicit:
        return explicit
    # Findings at semantic seams often carry the typed path tuple rather than
    # a pre-rendered address string.  Preserve that exact witness for the
    # evidence projection; do not broaden it with a guessed chapter or convert
    # a source-local section into a global LegalAddress.
    target_path = detail.get("target_path")
    if isinstance(target_path, (tuple, list)):
        segments: list[str] = []
        for segment in target_path:
            if not isinstance(segment, (tuple, list)) or len(segment) != 2:
                segments = []
                break
            kind, label = segment
            if not isinstance(kind, str) or not isinstance(label, str):
                segments = []
                break
            if not kind.strip() or not label.strip():
                segments = []
                break
            segments.append(f"{kind.strip()}:{label.strip()}")
        if segments:
            return "/".join(segments)
    return _address_from_scope(
        target_unit_kind=detail.get("target_unit_kind", ""),
        target_label=detail.get("target_label", ""),
        target_section=detail.get("target_section", ""),
        target_chapter=detail.get("target_chapter", ""),
        target_part=detail.get("target_part", ""),
    )


def build_evidence_event_rows(
    bundle: ReplayBundle,
    *,
    profile: TransitionGraphExportProfile | None = None,
) -> list[EvidenceEventRow]:
    """Project internal LawVM uncertainty/evidence into viewer-safe rows."""
    export_profile = profile or _default_export_profile()
    source_dates = _source_effective_dates(bundle.lo_ops, profile=export_profile)
    rows: list[EvidenceEventRow] = []

    def add(
        *,
        surface: str,
        kind: str,
        role: str,
        severity: str,
        phase: str,
        source_id: str,
        target_address: str,
        rule_id: str,
        title: str,
        detail: Any,
    ) -> None:
        event_id = f"ev{len(rows) + 1:06d}"
        rows.append(
            EvidenceEventRow(
                event_id=event_id,
                surface=surface,
                kind=kind,
                role=role,
                severity=severity,
                phase=phase,
                source_id=source_id,
                effective_date=source_dates.get(source_id, ""),
                target_address=target_address,
                rule_id=rule_id,
                title=title,
                detail_json=_detail_json(detail),
            )
        )

    for finding in bundle.replay_findings:
        detail = dict(getattr(finding, "detail", {}) or {})
        source_id = _canonical_source_id(
            getattr(finding, "source_statute", "") or detail.get("source_statute", ""),
            profile=export_profile,
        )
        role = str(getattr(finding, "role", "") or "")
        blocking = bool(getattr(finding, "blocking", False))
        severity = "error" if blocking or role == "violation" else "warning" if role == "obligation" else "info"
        kind = str(getattr(finding, "kind", "") or "")
        add(
            surface="replay_finding",
            kind=kind,
            role=role,
            severity=severity,
            phase=str(getattr(finding, "stage", "") or ""),
            source_id=source_id,
            target_address=_target_address_from_detail(detail),
            rule_id=_finding_evidence_rule_id(kind, detail),
            title=_finding_evidence_title(kind, detail),
            detail=finding,
        )

    for pathology in bundle.source_pathologies:
        detail = pathology.as_detail() if hasattr(pathology, "as_detail") else _json_safe(pathology)
        detail_dict = detail if isinstance(detail, dict) else {}
        source_id = _canonical_source_id(
            getattr(pathology, "source_statute", "") or detail_dict.get("source_statute", ""),
            profile=export_profile,
        )
        kind = str(getattr(pathology, "code", "") or detail_dict.get("code", ""))
        add(
            surface="source_pathology",
            kind=kind,
            role="source_pathology",
            severity="warning",
            phase="replay",
            source_id=source_id,
            target_address=_target_address_from_detail(detail_dict),
            rule_id=kind,
            title=str(getattr(pathology, "message", "") or detail_dict.get("message", kind)),
            detail=detail,
        )

    for failed in bundle.failed_ops:
        detail = failed.as_detail() if hasattr(failed, "as_detail") else _json_safe(failed)
        detail_dict = detail if isinstance(detail, dict) else {}
        source_id = _canonical_source_id(
            getattr(failed, "amendment_id", "") or detail_dict.get("amendment_id", ""),
            profile=export_profile,
        )
        reason_code = str(getattr(failed, "reason_code", "") or detail_dict.get("reason_code", ""))
        kind = reason_code or "failed_operation"
        add(
            surface="failed_op",
            kind=kind,
            role="rejected_operation",
            severity="error",
            phase="apply",
            source_id=source_id,
            target_address=_target_address_from_detail(detail_dict),
            rule_id=kind,
            title=str(getattr(failed, "reason", "") or detail_dict.get("reason", kind)),
            detail=detail,
        )

    return rows


# ---------------------------------------------------------------------------
# Derivation / relation-edge projection (FI reference-edge extraction surface)
# ---------------------------------------------------------------------------


# Scope is a typed descriptive carrier.  Keep a closed key vocabulary per
# relation family so an execution-like alias cannot hide in an otherwise weak
# edge's free-form scope.  The checked textual profile has a stricter allowlist
# below because it carries the complete assessment commitment.
_DERIVATION_SCOPE_KEYS: dict[str, frozenset[str]] = {
    RelationKind.KINSHIP.value: frozenset(
        {
            "branch_id",
            "derivation_kind",
            "title_skeleton",
            "lineage_decided",
            "lineage_basis",
            "means",
            "does_not_imply",
        }
    ),
    RelationKind.INCORPORATES_BY_REFERENCE.value: frozenset(
        {"branch_id", "orc_section"}
    ),
    RelationKind.CONFORMANCE_ASSESSMENT.value: frozenset(
        {
            "branch_id",
            "derivation_kind",
            "assessment_present",
            "directive_binding_status",
            "directive_surface",
            "means",
            "does_not_imply",
            # Legacy substrate bridge evidence is retained as descriptive
            # aliases while the canonical controlled fields above remain
            # mandatory at this projection boundary.
            "conformance",
            "note",
        }
    ),
    RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value: frozenset(
        {
            "branch_id",
            "derivation_kind",
            "claim",
            "directive_binding_status",
            "directive_surface",
            "means",
            "does_not_imply",
            "claim_surface",
            "binding_status",
        }
    ),
    RelationKind.CITATION.value: frozenset(
        {"branch_id", "derivation_kind", "target_resolved", "means", "does_not_imply"}
    ),
    RelationKind.TIMELINESS_FACT.value: frozenset(
        {
            "branch_id",
            "commencement_date",
            "transposition_deadline",
            "timeliness_verdict",
        }
    ),
}

_REQUIRED_DERIVATION_SCOPE_KEYS: dict[str, frozenset[str]] = {
    RelationKind.KINSHIP.value: frozenset(
        {"derivation_kind", "lineage_decided", "lineage_basis", "means", "does_not_imply"}
    ),
    RelationKind.INCORPORATES_BY_REFERENCE.value: frozenset({"orc_section"}),
    RelationKind.CONFORMANCE_ASSESSMENT.value: frozenset(
        {
            "derivation_kind",
            "assessment_present",
            "directive_binding_status",
            "directive_surface",
            "means",
            "does_not_imply",
        }
    ),
    RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value: frozenset(
        {
            "derivation_kind",
            "claim",
            "directive_binding_status",
            "directive_surface",
            "means",
            "does_not_imply",
        }
    ),
    RelationKind.CITATION.value: frozenset(
        {"derivation_kind", "target_resolved", "means", "does_not_imply"}
    ),
    RelationKind.TIMELINESS_FACT.value: frozenset(
        {"commencement_date", "transposition_deadline", "timeliness_verdict"}
    ),
}


def _validate_derivation_scope_values(
    relation_kind: str, scope: dict[str, Any]
) -> None:
    """Validate controlled scope values, not only their field names.

    Descriptive source strings remain open text, but fields that describe the
    relation's means, kind, lineage posture, or nonclaims are closed values.
    This prevents an execution-grant phrase from travelling through an allowed
    key such as ``means`` or ``does_not_imply``.
    """

    required_keys = _REQUIRED_DERIVATION_SCOPE_KEYS.get(relation_kind, frozenset())
    missing_keys = required_keys.difference(scope)
    if missing_keys:
        raise ValueError(
            "DERIVATION_EDGE_SCOPE_KEYS_MISSING: required scope keys are absent "
            f"for {relation_kind!r}: {sorted(missing_keys)!r}"
        )

    def expect(key: str, expected: object) -> None:
        actual = scope[key]
        if type(actual) is not type(expected) or actual != expected:
            raise ValueError(
                "DERIVATION_EDGE_SCOPE_VALUE_INVALID: "
                f"{relation_kind}.{key} has an unrecognised controlled value"
            )

    expected_derivation_kind = {
        RelationKind.KINSHIP.value: "model_code",
        RelationKind.CONFORMANCE_ASSESSMENT.value: "conformance",
        RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value: "conformance",
        RelationKind.CITATION.value: "citation",
    }.get(relation_kind)
    if expected_derivation_kind is not None:
        expect("derivation_kind", expected_derivation_kind)

    expected_means = {
        RelationKind.KINSHIP.value: "resemblance_candidate_for_modelling",
        RelationKind.CONFORMANCE_ASSESSMENT.value: "conformance_not_assessed",
        RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value: "act_asserts_it_transposes_directive",
        RelationKind.CITATION.value: "text_points_at_target",
    }.get(relation_kind)
    if expected_means is not None:
        expect("means", expected_means)

    if relation_kind == RelationKind.TIMELINESS_FACT.value:
        verdict = scope.get("timeliness_verdict")
        if verdict not in {"on_time", "late", "deadline_unknown"}:
            raise ValueError(
                "DERIVATION_EDGE_SCOPE_VALUE_INVALID: timeliness_fact."
                "timeliness_verdict has an unrecognised controlled value"
            )
        if type(scope.get("commencement_date")) is not str:
            raise ValueError(
                "DERIVATION_EDGE_SCOPE_VALUE_INVALID: timeliness_fact."
                "commencement_date must be text"
            )
        deadline = scope.get("transposition_deadline")
        if deadline is not None and type(deadline) is not str:
            raise ValueError(
                "DERIVATION_EDGE_SCOPE_VALUE_INVALID: timeliness_fact."
                "transposition_deadline must be text or null"
            )

    expected_nonclaims = {
        RelationKind.KINSHIP.value: [
            "established_legal_lineage",
            "verified_textual_derivation",
        ],
        RelationKind.CONFORMANCE_ASSESSMENT.value: [
            "verified_conformance",
            "verified_textual_derivation",
        ],
        RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value: [
            "verified_conformance",
            "verified_textual_derivation",
        ],
        RelationKind.CITATION.value: [
            "shared_wording",
            "model_code_lineage",
            "eu_conformance",
        ],
    }.get(relation_kind)
    if expected_nonclaims is not None:
        expect("does_not_imply", expected_nonclaims)

    if relation_kind == RelationKind.KINSHIP.value:
        expect("lineage_decided", False)
        expect("lineage_basis", "bytes_only_not_lineage")
    elif relation_kind == RelationKind.CONFORMANCE_ASSESSMENT.value:
        expect("assessment_present", False)
    elif relation_kind == RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value:
        expect("claim", "act_declares_transposition")
    elif relation_kind == RelationKind.CITATION.value:
        if "target_resolved" in scope and type(scope["target_resolved"]) is not bool:
            raise ValueError(
                "DERIVATION_EDGE_SCOPE_VALUE_INVALID: citation.target_resolved "
                "must be a boolean"
            )


def _validated_derivation_edge(
    edge: Any,
    *,
    _require_scope: bool = True,
) -> dict[str, Any]:
    """Admit only a matrix-legal, self-addressed typed relation edge.

    The exporter is a projection boundary, not a relation checker. It therefore
    refuses mutable/duck-typed evidence claims and requires positive delta edges
    to carry the complete assessment body that their id names. This keeps a
    dangling ``assessment_id`` from becoming a durable product claim.
    """

    if type(edge) is not dict:
        raise TypeError("derivation edge must be an exact dict carrier")
    expected_edge_keys = {
        "schema",
        "relation_kind",
        "source_ref",
        "target_set",
        "target_set_semantics",
        "authority_plane",
        "verification_level",
        "effect_execution_authorization",
        "edge_status",
        "effective_scope",
        "corpus_version",
        "branch_id",
        "policy_id",
        "evidence_refs",
        "residual_refs",
        "finding_refs",
        "edge_id",
    }
    if set(edge) != expected_edge_keys:
        missing = sorted(expected_edge_keys.difference(edge))
        extra = sorted(set(edge).difference(expected_edge_keys))
        raise ValueError(
            "DERIVATION_EDGE_SCHEMA_KEYS_INVALID: relation edge keys must be "
            f"exact (missing={missing!r}, extra={extra!r})"
        )
    if edge.get("schema") != SCHEMA_RELATION_EDGE:
        raise ValueError("DERIVATION_EDGE_SCHEMA_INVALID: unexpected relation-edge schema")
    if edge.get("relation_kind") not in {kind.value for kind in RelationKind}:
        raise ValueError("DERIVATION_EDGE_RELATION_KIND_INVALID: unknown relation kind")
    if edge.get("authority_plane") not in {plane.value for plane in AuthorityPlane}:
        raise ValueError("DERIVATION_EDGE_AUTHORITY_PLANE_INVALID: unknown authority plane")
    if edge.get("verification_level") not in {level.value for level in VerificationLevel}:
        raise ValueError("DERIVATION_EDGE_VERIFICATION_LEVEL_INVALID: unknown verification level")
    if edge.get("target_set_semantics") not in {semantics.value for semantics in TargetSetSemantics}:
        raise ValueError("DERIVATION_EDGE_TARGET_SET_SEMANTICS_INVALID: unknown target semantics")
    if edge.get("edge_status") not in {status.value for status in EdgeStatus}:
        raise ValueError("DERIVATION_EDGE_STATUS_INVALID: unknown edge status")
    if edge.get("effect_execution_authorization") is not False:
        raise ValueError(
            "DERIVATION_EDGE_EXECUTION_AUTHORIZATION_FORBIDDEN: derivation "
            "exports are evidence/projection only and never carry execution permission"
        )
    if edge.get("relation_kind") == RelationKind.VERIFIED_TEXTUAL_DERIVATION.value and edge.get(
        "verification_level"
    ) != VerificationLevel.DELTA_VERIFIED.value:
        raise ValueError(
            "DERIVATION_EDGE_TEXTUAL_RELATION_VERIFICATION_INVALID: "
            "verified_textual_derivation requires delta_verified"
        )
    violation = edge_authority_violation(edge)
    if violation is not None:
        raise ValueError(f"DERIVATION_EDGE_AUTHORITY_INVALID: {violation}")
    source_ref = edge.get("source_ref")
    target_set = edge.get("target_set")
    if not isinstance(source_ref, str) or not source_ref:
        raise ValueError("DERIVATION_EDGE_SOURCE_REF_INVALID: source_ref is empty")
    if type(target_set) is not list or not target_set:
        raise ValueError("DERIVATION_EDGE_TARGET_SET_INVALID: target_set is empty")
    if any(type(target) is not str or not target for target in target_set):
        raise ValueError("DERIVATION_EDGE_TARGET_REF_INVALID: target_set has an empty ref")
    if len(set(target_set)) != len(target_set):
        raise ValueError(
            "DERIVATION_EDGE_TARGET_SET_DUPLICATE: target_set is a set and "
            "cannot contain duplicate fan-out targets"
        )
    edge_id = edge.get("edge_id")
    if not isinstance(edge_id, str) or recompute_edge_id(edge) != edge_id:
        raise ValueError("DERIVATION_EDGE_ID_MISMATCH: exported edge id is stale")
    scope = edge.get("effective_scope")
    if type(scope) is not dict or not scope:
        if not _require_scope:
            return edge
        raise ValueError(
            "DERIVATION_EDGE_SCOPE_INVALID: effective_scope must be a non-empty dict"
        )
    if type(scope.get("branch_id")) is not str or not scope["branch_id"]:
        raise ValueError("DERIVATION_EDGE_SCOPE_BRANCH_INVALID: scope branch_id is empty")
    if scope.get("branch_id") != edge.get("branch_id"):
        raise ValueError("DERIVATION_EDGE_SCOPE_BRANCH_MISMATCH: scope branch differs from edge")
    forbidden_scope_keys = {
        "effect_execution_authorization",
        "execution_authorization",
        "authorizes_mutation",
        "executable",
        "execution_permit",
        "execution_permission",
        "execution_allowed",
        "can_execute",
        "grants_execution_permit",
        "mutation_authority",
        "mutation_allowed",
        "mutation_permission",
        "replay_authority",
        "replay_authorized",
        "replay_allowed",
        "replay_permission",
        "allows_replay",
        "permits_mutation",
        "authorization_status",
        "authorization_rule_id",
        "authorization",
        "authority",
        "permit",
        "permit_id",
        "permit_status",
        "grant",
        "replay",
        "legal_state",
    }
    forbidden_present = forbidden_scope_keys.intersection(scope)
    if forbidden_present:
        raise ValueError(
            "DERIVATION_EDGE_SCOPE_AUTHORITY_FIELD_FORBIDDEN: effective_scope "
            f"contains authority-like fields {sorted(forbidden_present)!r}"
        )
    if edge.get("verification_level") != VerificationLevel.DELTA_VERIFIED.value:
        relation_kind = str(edge["relation_kind"])
        expected_verification_levels: dict[str, frozenset[str]] = {
            RelationKind.KINSHIP.value: frozenset(
                {VerificationLevel.INDUCED_SIMILARITY.value}
            ),
            RelationKind.INCORPORATES_BY_REFERENCE.value: frozenset(
                {VerificationLevel.SOURCE_ASSERTED.value}
            ),
            RelationKind.CONFORMANCE_ASSESSMENT.value: frozenset(
                {VerificationLevel.EXTERNAL_ASSESSMENT.value}
            ),
            RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value: frozenset(
                {VerificationLevel.SOURCE_ASSERTED.value}
            ),
            RelationKind.CITATION.value: frozenset(
                {
                    VerificationLevel.REGISTRY_RESOLVED.value,
                    VerificationLevel.SOURCE_ASSERTED.value,
                }
            ),
            RelationKind.TIMELINESS_FACT.value: frozenset(
                {VerificationLevel.DATE_COMPUTABLE.value}
            ),
        }
        allowed_verification_levels = expected_verification_levels.get(relation_kind)
        if (
            allowed_verification_levels is not None
            and edge.get("verification_level") not in allowed_verification_levels
        ):
            raise ValueError(
                "DERIVATION_EDGE_VERIFICATION_PROFILE_INVALID: "
                f"{relation_kind} cannot carry verification level "
                f"{edge.get('verification_level')!r}"
            )
        allowed_scope_keys = _DERIVATION_SCOPE_KEYS.get(relation_kind)
        if allowed_scope_keys is not None:
            unexpected_scope_keys = set(scope).difference(allowed_scope_keys)
            if unexpected_scope_keys:
                raise ValueError(
                    "DERIVATION_EDGE_SCOPE_KEYS_INVALID: scope keys are not "
                    f"allowed for {relation_kind!r}: "
                    f"{sorted(unexpected_scope_keys)!r}"
                )
            _validate_derivation_scope_values(relation_kind, scope)
        return edge
    if edge.get("relation_kind") != RelationKind.VERIFIED_TEXTUAL_DERIVATION.value:
        raise ValueError(
            "DERIVATION_EDGE_DELTA_RELATION_KIND_INVALID: delta_verified edges "
            "must be verified_textual_derivation"
        )
    if edge.get("authority_plane") != AuthorityPlane.EVIDENCE.value:
        raise ValueError(
            "DERIVATION_EDGE_DELTA_PLANE_INVALID: delta derivation exports must "
            "remain on the evidence plane"
        )
    expected_scope_keys = {
        "branch_id",
        "policy_id",
        "derivation_kind",
        "basis_value_root",
        "derived_value_root",
        "root_profile",
        "operation_commitment",
        "checker_id",
        "checker_profile",
        "assessment_id",
        "assessment",
        "relation_id",
        "means",
        "does_not_imply",
    }
    if set(scope) != expected_scope_keys:
        missing = sorted(expected_scope_keys.difference(scope))
        extra = sorted(set(scope).difference(expected_scope_keys))
        raise ValueError(
            "DERIVATION_EDGE_TEXTUAL_SCOPE_KEYS_INVALID: checked textual scope "
            f"keys must be exact (missing={missing!r}, extra={extra!r})"
        )
    assessment = scope.get("assessment")
    assessment_id = scope.get("assessment_id")
    if type(assessment) is not dict or not isinstance(assessment_id, str):
        raise ValueError(
            "DERIVATION_ASSESSMENT_UNAVAILABLE: delta edge must carry its "
            "typed assessment body and id"
        )
    required_assessment_keys = {
        "assessment_id",
        "basis_ref",
        "derived_ref",
        "basis_value_root",
        "derived_value_root",
        "operation_commitment",
        "checker_id",
        "checker_profile",
        "value_root_profile",
        "status",
        "replayed_value_root",
        "residual_code",
        "residual_detail",
    }
    if set(assessment) != required_assessment_keys:
        raise ValueError(
            "DERIVATION_ASSESSMENT_UNAVAILABLE: assessment body is incomplete"
        )
    if scope.get("derivation_kind") != "textual":
        raise ValueError(
            "DERIVATION_ASSESSMENT_DERIVATION_KIND_INVALID: delta relation must be textual"
        )
    if scope.get("means") != "independently_checked_derivation_relation":
        raise ValueError("DERIVATION_SCOPE_MEANS_INVALID: delta relation means is not the checked relation")
    if scope.get("does_not_imply") != ["mutation_permission", "legal_lineage"]:
        raise ValueError("DERIVATION_SCOPE_NONCLAIMS_INVALID: delta relation nonclaims are not canonical")
    for name in ("basis_ref", "derived_ref", "checker_id", "checker_profile", "value_root_profile"):
        if type(assessment.get(name)) is not str or not assessment[name]:
            raise ValueError(f"DERIVATION_ASSESSMENT_{name.upper()}_INVALID")
    for name in ("basis_value_root", "derived_value_root", "operation_commitment", "replayed_value_root", "assessment_id"):
        _require_content_hash(f"assessment.{name}", assessment.get(name))
    if type(assessment.get("status")) is not str:
        raise ValueError("DERIVATION_ASSESSMENT_STATUS_INVALID")
    assessment_body = {
        key: value for key, value in assessment.items() if key != "assessment_id"
    }
    if assessment.get("assessment_id") != assessment_id:
        raise ValueError(
            "DERIVATION_ASSESSMENT_ID_MISMATCH: embedded assessment id disagrees "
            "with its enclosing scope"
        )
    if leaf_hash("delta_verification_assessment", assessment_body) != assessment_id:
        raise ValueError("DERIVATION_ASSESSMENT_ID_MISMATCH: assessment body is stale")
    if assessment.get("status") != "verified":
        raise ValueError("DERIVATION_EDGE_REQUIRES_VERIFIED_ASSESSMENT")
    if assessment.get("replayed_value_root") != assessment.get("derived_value_root"):
        raise ValueError("DERIVATION_ASSESSMENT_REPLAY_ROOT_MISMATCH")
    if assessment.get("residual_code") is not None or assessment.get("residual_detail") is not None:
        raise ValueError("DERIVATION_ASSESSMENT_VERIFIED_RESIDUAL_PRESENT")
    target_set = edge.get("target_set")
    if type(target_set) is not list or target_set != [assessment.get("basis_ref")]:
        raise ValueError("DERIVATION_ASSESSMENT_BASIS_REF_MISMATCH")
    if edge.get("source_ref") != assessment.get("derived_ref"):
        raise ValueError("DERIVATION_ASSESSMENT_DERIVED_REF_MISMATCH")
    if scope.get("branch_id") != edge.get("branch_id") or scope.get("policy_id") != edge.get("policy_id"):
        raise ValueError("DERIVATION_ASSESSMENT_OUTER_SCOPE_MISMATCH")
    if scope.get("basis_value_root") != assessment.get("basis_value_root"):
        raise ValueError("DERIVATION_ASSESSMENT_BASIS_ROOT_MISMATCH")
    if scope.get("derived_value_root") != assessment.get("derived_value_root"):
        raise ValueError("DERIVATION_ASSESSMENT_DERIVED_ROOT_MISMATCH")
    for scope_key, assessment_key in (
        ("operation_commitment", "operation_commitment"),
        ("checker_id", "checker_id"),
        ("checker_profile", "checker_profile"),
        ("root_profile", "value_root_profile"),
    ):
        if scope.get(scope_key) != assessment.get(assessment_key):
            raise ValueError(
                f"DERIVATION_ASSESSMENT_{scope_key.upper()}_MISMATCH"
            )
    relation_id = scope.get("relation_id")
    _require_content_hash("relation_id", relation_id)
    for name in ("basis_value_root", "derived_value_root", "root_profile", "operation_commitment", "checker_id", "checker_profile", "assessment_id"):
        if name == "root_profile" or name in {"checker_id", "checker_profile"}:
            if type(scope.get(name)) is not str or not scope[name]:
                raise ValueError(f"DERIVATION_SCOPE_{name.upper()}_INVALID")
        elif name == "assessment_id":
            if scope.get(name) != assessment_id:
                raise ValueError("DERIVATION_ASSESSMENT_SCOPE_ID_MISMATCH")
        else:
            _require_content_hash(f"scope.{name}", scope.get(name))
    evidence_refs = edge.get("evidence_refs")
    if evidence_refs != sorted((assessment_id, assessment["operation_commitment"])):
        raise ValueError(
            "DERIVATION_ASSESSMENT_EVIDENCE_REFS_INVALID: checked textual "
            "relations require exactly assessment and operation evidence refs"
        )
    if edge.get("residual_refs") != [] or edge.get("finding_refs") != []:
        raise ValueError(
            "DERIVATION_ASSESSMENT_AUX_REFS_INVALID: checked textual relations "
            "cannot smuggle residual or finding refs"
        )
    relation_body = {
        "basis_ref": assessment["basis_ref"],
        "derived_ref": assessment["derived_ref"],
        "basis_value_root": assessment["basis_value_root"],
        "derived_value_root": assessment["derived_value_root"],
        "relation_kind": edge["relation_kind"],
        "derivation_kind": scope["derivation_kind"],
        "operation_commitment": assessment["operation_commitment"],
        "checker_id": assessment["checker_id"],
        "checker_profile": assessment["checker_profile"],
        "assessment": assessment,
        "assessment_id": assessment_id,
    }
    if leaf_hash("derivation_evidence_relation", relation_body) != relation_id:
        raise ValueError("DERIVATION_RELATION_ID_MISMATCH: relation scope is stale")
    return edge


def _require_derivation_edge_set(value: object) -> DerivationEdgeSet:
    """Admit the one typed provider-result carrier used by this exporter.

    A provider that omits any accounting ledger is a contract violation, not an
    empty result.  The concrete FI carrier owns all four edge lists plus the
    assessment/relation/residual ledgers, so this boundary never needs a
    ``getattr(..., None)`` default that could hide missing work.
    """
    if not isinstance(value, DerivationEdgeSet):
        raise TypeError(
            "DERIVATION_PROVIDER_RESULT_INVALID: provider must return a "
            "typed DerivationEdgeSet with mandatory ledgers"
        )
    if type(value.textual) is not list:
        raise TypeError("DERIVATION_PROVIDER_TEXTUAL_LEDGER_INVALID: expected list")
    if type(value.model_code) is not list:
        raise TypeError("DERIVATION_PROVIDER_MODEL_CODE_LEDGER_INVALID: expected list")
    if type(value.conformance) is not list:
        raise TypeError("DERIVATION_PROVIDER_CONFORMANCE_LEDGER_INVALID: expected list")
    if type(value.citation) is not list:
        raise TypeError("DERIVATION_PROVIDER_CITATION_LEDGER_INVALID: expected list")
    if type(value.assessments) is not list:
        raise TypeError("DERIVATION_PROVIDER_ASSESSMENT_LEDGER_INVALID: expected list")
    if type(value.relations) is not list:
        raise TypeError("DERIVATION_PROVIDER_RELATION_LEDGER_INVALID: expected list")
    if type(value.residuals) is not list:
        raise TypeError("DERIVATION_PROVIDER_RESIDUAL_LEDGER_INVALID: expected list")
    return value


def build_derivation_edge_rows(
    edge_set: DerivationEdgeSet,
    *,
    assessment_snapshot: Sequence[DeltaVerificationAssessment] | None = None,
    relation_snapshot: Sequence[DerivationEvidenceRelation] | None = None,
) -> list[DerivationEdgeRow]:
    """Flatten a FI :class:`DerivationEdgeSet` into export rows, kind-tagged.

    The FI reference-edge classifier (``lawvm.finland.references.derivation_edges``)
    is a READ/PUBLISH projection: it types each relationship into exactly one of
    {textual, model_code, conformance, citation} as a substrate
    ``lawvm.legal_relation_edge.v0`` body and keeps the four kinds in SEPARATE
    lists so the non-conflation is structural. This function carries that same
    typing into the exported graph — it reads the kind back off each edge via
    :meth:`DerivationEdgeSet.kind_of` (the same bytes a consumer reads), never a
    positional guess — so the derivation table cannot silently mislabel a byte
    match as a lineage claim. ``target_set`` is a set by name; each element
    becomes its own row (a multi-target edge fans out) so the table is a flat
    ``(source_ref, target_ref)`` relation keyed by the shared ``edge_id``.
    """
    edge_set = _require_derivation_edge_set(edge_set)
    rows: list[DerivationEdgeRow] = []
    if assessment_snapshot is None:
        assessment_snapshot = tuple(edge_set.assessments)
    assessment_ids: set[str] = set()
    assessment_by_id: dict[str, DeltaVerificationAssessment] = {}
    for assessment in assessment_snapshot:
        if type(assessment) is not DeltaVerificationAssessment:
            raise TypeError(
                "DERIVATION_ASSESSMENT_CARRIER_INVALID: assessments must contain "
                "exact DeltaVerificationAssessment values"
            )
        assessment.validate_integrity()
        if assessment.is_verified and not _is_registered_delta_assessment(
            assessment, assessment._registry_fingerprint()
        ):
            raise ValueError(
                "DERIVATION_ASSESSMENT_UNREGISTERED: assessment was not minted "
                "by its typed producer seam"
            )
        if assessment.assessment_id in assessment_ids:
            raise ValueError("DERIVATION_ASSESSMENT_DUPLICATE: duplicate assessment id")
        assessment_ids.add(assessment.assessment_id)
        assessment_by_id[assessment.assessment_id] = assessment
    if relation_snapshot is None:
        relation_snapshot = tuple(edge_set.relations)
    relation_by_id: dict[str, DerivationEvidenceRelation] = {}
    for relation in relation_snapshot:
        if type(relation) is not DerivationEvidenceRelation:
            raise TypeError(
                "DERIVATION_RELATION_CARRIER_INVALID: relations must contain "
                "exact DerivationEvidenceRelation values"
            )
        relation.validate_integrity()
        if relation.relation_id in relation_by_id:
            raise ValueError("DERIVATION_RELATION_DUPLICATE: duplicate relation id")
        relation_by_id[relation.relation_id] = relation
    edges = edge_set.all_edges()
    if type(edges) is not list:
        raise TypeError("derivation edge set must return an exact list of edges")
    seen_row_keys: set[tuple[str, str]] = set()
    for raw_edge in edges:
        # Snapshot the provider-owned carrier *before* validation.  The edge
        # set may retain and mutate its own dict while ``kind_of`` runs; the
        # admitted projection must be derived from our immutable snapshot, not
        # from that alias.
        edge = _validated_derivation_edge(deepcopy(raw_edge), _require_scope=False)
        # ``kind_of`` is a provider callback. Give it a deep copy so a hostile
        # implementation cannot mutate the already-admitted edge that will be
        # serialized below.
        from lawvm.finland.references.derivation_edges import DerivationKind

        provider_kind = edge_set.kind_of(deepcopy(edge))
        if type(provider_kind) is not DerivationKind:
            raise TypeError(
                "DERIVATION_KIND_CARRIER_INVALID: provider must return exact "
                "DerivationKind"
            )
        derivation_kind = provider_kind.value
        expected_derivation_kind = {
            RelationKind.VERIFIED_TEXTUAL_DERIVATION.value: "textual",
            RelationKind.KINSHIP.value: "model_code",
            RelationKind.CITATION.value: "citation",
            RelationKind.CONFORMANCE_ASSESSMENT.value: "conformance",
            RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value: "conformance",
            RelationKind.TIMELINESS_FACT.value: "conformance",
        }.get(edge["relation_kind"])
        if expected_derivation_kind is None:
            raise ValueError(
                "DERIVATION_RELATION_KIND_UNSUPPORTED: relation kind is not an "
                "exporter derivation profile"
            )
        if derivation_kind != expected_derivation_kind:
            raise ValueError(
                "DERIVATION_KIND_RELATION_MISMATCH: provider kind disagrees with "
                "the typed relation_kind"
            )
        relation_kind = str(edge.get("relation_kind") or "")
        authority_plane = str(edge.get("authority_plane") or "")
        verification_level = str(edge.get("verification_level") or "")
        source_ref = str(edge.get("source_ref") or "")
        edge_id = str(edge.get("edge_id") or "")
        edge_status = str(edge.get("edge_status") or "")
        scope = edge.get("effective_scope")
        assessment_id = ""
        if isinstance(scope, dict):
            assessment_id_value = scope.get("assessment_id")
            if isinstance(assessment_id_value, str):
                assessment_id = assessment_id_value
        if (
            edge["relation_kind"] == RelationKind.VERIFIED_TEXTUAL_DERIVATION.value
            and assessment_id not in assessment_ids
        ):
            raise ValueError(
                "DERIVATION_ASSESSMENT_NOT_IN_EDGE_SET: positive textual relation "
                "must have a retained typed assessment"
            )
        if edge["relation_kind"] == RelationKind.VERIFIED_TEXTUAL_DERIVATION.value:
            scope_assessment = scope.get("assessment") if isinstance(scope, dict) else None
            linked_assessment = assessment_by_id[assessment_id]
            if scope_assessment != linked_assessment.to_json():
                raise ValueError(
                    "DERIVATION_ASSESSMENT_LINK_MISMATCH: edge assessment does "
                    "not equal the retained typed assessment"
                )
        edge = _validated_derivation_edge(edge)
        if edge["relation_kind"] == RelationKind.VERIFIED_TEXTUAL_DERIVATION.value:
            scope = edge["effective_scope"]
            relation_id = scope.get("relation_id")
            if type(relation_id) is not str:
                raise ValueError(
                    "DERIVATION_RELATION_UNAVAILABLE: textual relation must carry "
                    "a typed relation id"
                )
            relation = relation_by_id.get(relation_id)
            if relation is None:
                raise ValueError(
                    "DERIVATION_RELATION_NOT_IN_EDGE_SET: positive textual relation "
                    "must have its exact registered relation carrier"
                )
            expected_relation_edge = relation.to_edge_body(
                corpus_version=edge["corpus_version"],
                branch_id=edge["branch_id"],
                policy_id=edge["policy_id"],
            )
            if expected_relation_edge != edge:
                raise ValueError(
                    "DERIVATION_RELATION_EDGE_MISMATCH: textual edge is not the "
                    "registered relation projection"
                )
        edge_json = json.dumps(edge, ensure_ascii=False, sort_keys=True)
        target_list = edge["target_set"]
        for target in target_list:
            row_key = (edge_id, str(target))
            if row_key in seen_row_keys:
                raise ValueError(
                    "DERIVATION_EDGE_DUPLICATE_ROW: repeated edge/target pair "
                    "would collapse under the export primary key"
                )
            seen_row_keys.add(row_key)
            rows.append(
                DerivationEdgeRow(
                    edge_id=edge_id,
                    derivation_kind=derivation_kind,
                    relation_kind=relation_kind,
                    authority_plane=authority_plane,
                    verification_level=verification_level,
                    assessment_id=assessment_id,
                    source_ref=source_ref,
                    target_ref=str(target),
                    edge_status=edge_status,
                    edge_json=edge_json,
                )
            )
    return rows


def build_derivation_assessment_rows(
    edge_set: DerivationEdgeSet,
    *,
    assessments: Sequence[DeltaVerificationAssessment] | None = None,
) -> list[DerivationAssessmentRow]:
    """Project every typed delta assessment, including non-verified outcomes."""
    edge_set = _require_derivation_edge_set(edge_set)
    if assessments is None:
        assessments = tuple(edge_set.assessments)
    rows: list[DerivationAssessmentRow] = []
    seen: set[str] = set()
    for assessment in assessments:
        if type(assessment) is not DeltaVerificationAssessment:
            raise TypeError(
                "DERIVATION_ASSESSMENT_CARRIER_INVALID: assessments must contain "
                "exact DeltaVerificationAssessment values"
            )
        assessment.validate_integrity()
        if assessment.is_verified and not _is_registered_delta_assessment(
            assessment, assessment._registry_fingerprint()
        ):
            raise ValueError(
                "DERIVATION_ASSESSMENT_UNREGISTERED: assessment was not minted "
                "by its typed constructor"
            )
        payload = assessment.to_json()
        assessment_id = payload.get("assessment_id")
        if type(assessment_id) is not str or assessment_id != assessment.assessment_id:
            raise ValueError("DERIVATION_ASSESSMENT_ID_INVALID: assessment id is stale")
        if assessment_id in seen:
            raise ValueError("DERIVATION_ASSESSMENT_DUPLICATE: duplicate assessment id")
        seen.add(assessment_id)
        rows.append(
            DerivationAssessmentRow(
                assessment_id=assessment_id,
                status=assessment.status.value,
                basis_ref=assessment.basis_ref,
                derived_ref=assessment.derived_ref,
                assessment_json=json.dumps(payload, ensure_ascii=False, sort_keys=True),
            )
        )
    return rows


def build_derivation_residual_rows(
    edge_set: DerivationEdgeSet,
    *,
    residuals: Sequence[DerivationResidualProtocol] | None = None,
) -> list[DerivationResidualRow]:
    """Project every typed derivation residual instead of dropping failed work."""
    edge_set = _require_derivation_edge_set(edge_set)
    residual_values: Sequence[DerivationResidualProtocol]
    if residuals is None:
        residual_values = tuple(edge_set.residuals)
    else:
        residual_values = residuals
    rows: list[DerivationResidualRow] = []
    for occurrence_index, residual in enumerate(residual_values):
        if type(residual) not in {FiDerivationResidual, ModelCodeDerivationResidual}:
            raise TypeError(
                "DERIVATION_RESIDUAL_CARRIER_INVALID: residuals must contain an "
                "exact FI or model-code DerivationResidual"
            )
        payload = residual.to_json()
        kind = payload.get("kind")
        detail = payload.get("detail")
        if type(kind) is not str:
            raise TypeError(
                "DERIVATION_RESIDUAL_JSON_INVALID: residual must expose kind/detail"
            )
        if type(detail) is not str:
            raise TypeError(
                "DERIVATION_RESIDUAL_JSON_INVALID: residual detail must be text"
            )
        residual_id = leaf_hash("derivation_residual", payload)
        rows.append(
            DerivationResidualRow(
                residual_id=residual_id,
                occurrence_index=occurrence_index,
                kind=kind,
                residual_json=json.dumps(payload, ensure_ascii=False, sort_keys=True),
            )
        )
    return rows


# ---------------------------------------------------------------------------
# SQLite schema
# ---------------------------------------------------------------------------


_SCHEMA = """
CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT  -- JSON
);
CREATE TABLE source_artifacts (
    source_id    TEXT PRIMARY KEY,  -- canonical global id (statute/amendment)
    kind         TEXT,              -- 'statute' | 'amendment'
    canonical_id TEXT,
    title        TEXT,
    url          TEXT,
    content_hash TEXT,
    date         TEXT
);
CREATE TABLE content_blobs (
    content_hash TEXT PRIMARY KEY,  -- sha256 of canonical subtree JSON
    content_json BLOB
);
CREATE TABLE initial_state (
    address        TEXT PRIMARY KEY,
    content_hash   TEXT NOT NULL,
    source_id      TEXT NOT NULL,   -- the base statute that supplied the baseline
    effective_date TEXT NOT NULL,   -- always the engine sentinel here
    document_order INTEGER NOT NULL  -- display order only; address is identity
);
CREATE TABLE transitions (
    transition_id   TEXT PRIMARY KEY,
    sequence        INTEGER,
    effective_date  TEXT,
    expires_date    TEXT,
    action          TEXT,  -- set_subtree|delete_subtree|move_subtree|tombstone|restore
    target_address  TEXT,
    pre_hash        TEXT,
    post_hash       TEXT,
    payload_hash    TEXT,
    legal_op_kind   TEXT,  -- L2 action(s) for display
    legal_op_summary TEXT, -- L2 summary for display
    source_id       TEXT,
    he_ref          TEXT,  -- legacy FI mirror of source_ref
    source_ref      TEXT,  -- jurisdiction-owned source reference token
    flags           TEXT   -- JSON
);
CREATE TABLE edges (
    edge_id  TEXT PRIMARY KEY,
    kind     TEXT,   -- supersedes | created_by | amended_by
    from_id  TEXT,
    to_id    TEXT,
    payload  TEXT    -- JSON
);
CREATE TABLE checkpoints (
    date            TEXT PRIMARY KEY,
    address_prefix  TEXT,
    tree_hash       TEXT,   -- the Python-engine ORACLE tree hash
    active_node_count INTEGER
);
CREATE TABLE active_at (
    date         TEXT,
    address      TEXT,
    content_hash TEXT,
    transition_id TEXT,
    PRIMARY KEY (date, address)
);
CREATE TABLE display_nodes (
    date    TEXT,
    address TEXT,
    kind    TEXT,
    label   TEXT,
    num     TEXT,
    heading TEXT,
    PRIMARY KEY (date, address)
);
CREATE TABLE evidence_events (
    event_id       TEXT PRIMARY KEY,
    surface        TEXT,
    kind           TEXT,
    role           TEXT,
    severity       TEXT,
    phase          TEXT,
    source_id      TEXT,
    effective_date TEXT,
    target_address TEXT,
    rule_id        TEXT,
    title          TEXT,
    detail_json    TEXT
);
CREATE TABLE derivation_edges (
    edge_id           TEXT,   -- content-addressed relation-edge id (shared per fan-out)
    derivation_kind   TEXT,   -- textual | model_code | conformance | citation
    relation_kind     TEXT,   -- substrate lawvm.legal_relation_edge.v0 relation_kind
    authority_plane   TEXT,   -- legal_state | evidence | overlay | surface
    verification_level TEXT, -- delta_verified | source_asserted | ...
    assessment_id     TEXT,  -- typed DeltaVerificationAssessment id, when present
    source_ref        TEXT,
    target_ref        TEXT,
    edge_status       TEXT,
    edge_json         TEXT,   -- full edge body (checkable claim travels intact)
    PRIMARY KEY (edge_id, target_ref)
);
CREATE TABLE derivation_assessments (
    assessment_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    basis_ref TEXT NOT NULL,
    derived_ref TEXT NOT NULL,
    assessment_json TEXT NOT NULL
);
CREATE TABLE derivation_residuals (
    residual_id TEXT NOT NULL,       -- content-derived identity (may repeat)
    occurrence_index INTEGER NOT NULL, -- deterministic input occurrence identity
    kind TEXT NOT NULL,
    residual_json TEXT NOT NULL,
    PRIMARY KEY (residual_id, occurrence_index)
);
CREATE TABLE lawvm_interlinks (
    interlink_id             TEXT PRIMARY KEY,
    source_jurisdiction      TEXT,
    source_work_kind         TEXT,
    source_local_id          TEXT,
    source_work_id           TEXT,
    source_locator           TEXT,
    surface_text             TEXT,
    surface_kind             TEXT,
    role                     TEXT,
    target_jurisdiction      TEXT,
    target_work_kind         TEXT,
    target_local_id          TEXT,
    target_work_id           TEXT,
    target_locator           TEXT,
    target_url               TEXT,
    candidate_work_ids       TEXT,
    resolution_status        TEXT,
    confidence               TEXT,
    resolver_id              TEXT,
    source_artifact_id       TEXT,
    source_span_byte_offset  INTEGER,
    source_span_byte_len     INTEGER,
    rendered_statute_id      TEXT,
    rendered_effective_date  TEXT,
    rendered_address         TEXT,
    rendered_segment_index   INTEGER,
    rendered_char_start      INTEGER,
    rendered_char_end        INTEGER,
    valid_at_start           TEXT,
    valid_at_end             TEXT,
    detail_json              TEXT
);
CREATE TABLE lawvm_interlink_targets (
    target_key          TEXT PRIMARY KEY,
    target_jurisdiction TEXT,
    target_work_kind    TEXT,
    target_local_id     TEXT,
    target_work_id      TEXT,
    target_locator      TEXT,
    target_url          TEXT,
    target_links_json   TEXT,
    preview_status      TEXT,
    preview_source      TEXT,
    title               TEXT,
    locator_label       TEXT,
    hierarchy_json      TEXT,
    preview_text        TEXT,
    detail_json         TEXT
);
CREATE TABLE lawvm_surface_overlays (
    overlay_id              TEXT PRIMARY KEY,
    statute_id              TEXT,
    kind                    TEXT,  -- closed overlay vocabulary (defined_term, ...)
    node_id                 TEXT,  -- stable Legal Surface Graph node identity
    label                   TEXT,  -- short display surface
    payload_json            TEXT,  -- typed surface facts
    links_json              TEXT,  -- co-located overlay/node affordances
    overlay_status          TEXT,  -- resolution status (reference/term_use only)
    source_span_byte_offset INTEGER,
    source_span_byte_len     INTEGER,
    rendered_statute_id     TEXT,
    rendered_effective_date TEXT,
    rendered_address        TEXT,
    rendered_segment_index  INTEGER,
    rendered_char_start     INTEGER,
    rendered_char_end       INTEGER
);
"""


# ---------------------------------------------------------------------------
# Exporter
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class ExportStats:
    statute_id: str
    title: str
    slice_prefix: str
    granularity: str
    n_change_dates: int
    n_transitions: int
    n_content_blobs: int
    n_content_blob_inserts_attempted: int
    n_checkpoints: int
    n_active_at_rows: int
    n_initial_state_rows: int
    n_display_nodes: int
    n_source_artifacts: int
    n_edges: int
    n_evidence_events: int
    n_lawvm_interlinks: int
    n_lawvm_interlink_targets: int
    n_lawvm_surface_overlays: int
    n_derivation_edges: int
    db_path: str
    db_size_bytes: int
    replay_seconds: float
    n_derivation_assessments: int = 0
    n_derivation_residuals: int = 0

    @property
    def dedup_ratio(self) -> float:
        if self.n_content_blob_inserts_attempted == 0:
            return 0.0
        return 1.0 - (self.n_content_blobs / self.n_content_blob_inserts_attempted)


def _matches_slice(address: str, slice_prefix: str) -> bool:
    if not slice_prefix:
        return True
    return address == slice_prefix or address.startswith(slice_prefix + "/")


class _OracleReadMemoizingCorpus:
    """Delegating corpus proxy that memoizes per-statute consolidated reads.

    Target-preview enrichment resolves one row per unique ``target_key``, and a
    target key embeds the *locator* (``section:5`` vs ``section:12``). Many keys
    therefore point at the SAME target statute, and each formerly triggered a
    fresh ``read_oracle`` of that statute's full consolidated XML — an N+1 read
    over the corpus (measured: 291 reads, only 76 distinct statutes; ~75% pure
    re-reads dominating export wall-clock).

    ``read_oracle``/``read_source`` return the cached PIT consolidated artifact,
    which the store treats as immutable for the duration of a run (see
    ``TransparentStore.read_oracle``); memoizing them by ``sid`` returns the
    byte-identical payload, so the exported DB is unchanged. The cache is
    process-local, lives only for one export, and is bounded by the number of
    distinct cited target statutes (the corpus already holds these bytes), so it
    adds no unbounded memory pressure. Every other corpus method is delegated
    untouched.
    """

    __slots__ = ("_corpus", "_oracle_cache", "_source_cache")

    def __init__(self, corpus: Any) -> None:
        self._corpus = corpus
        self._oracle_cache: dict[str, Any] = {}
        self._source_cache: dict[str, Any] = {}

    def read_oracle(self, sid: str) -> Any:
        cache = self._oracle_cache
        if sid not in cache:
            cache[sid] = self._corpus.read_oracle(sid)
        return cache[sid]

    def read_source(self, sid: str) -> Any:
        cache = self._source_cache
        if sid not in cache:
            cache[sid] = self._corpus.read_source(sid)
        return cache[sid]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._corpus, name)


def export_transition_graph(
    statute_id: str,
    out_path: str | Path,
    slice_prefix: str = "",
    *,
    granularity: str = DEFAULT_GRANULARITY,
    quiet: bool = False,
    profile: TransitionGraphExportProfile | None = None,
    interlink_provider: LawvmInterlinkExportProvider | None = None,
    overlay_provider: LawvmSurfaceOverlayExportProvider | None = None,
    replay_runner: Any | None = None,
    tree_materializer: Any | None = None,
    derivation_provider: Callable[[str, object, Sequence[object]], DerivationEdgeSet]
    | None = None,
) -> ExportStats:
    """Export a replay-derived transition-graph projection for ``statute_id``.

    ``statute_id`` may be either canonical 'num/year' (e.g. "301/2004") or
    engine 'year/num' (e.g. "2004/301"); both are accepted. ``slice_prefix`` is
    an optional address-prefix filter (e.g. "chapter:11"); empty = whole act.
    ``granularity`` selects the covering-frontier depth ("subsection" default,
    "section", or legacy "chapter"); see :func:`covering_units`.
    Neutral LawVM interlinks are always projected into ``lawvm_interlinks``;
    legal-reference recognition must happen in LawVM, never in the viewer.

    ``derivation_provider`` (optional) is a callable
    ``(canonical_id, corpus, lo_ops) -> DerivationEdgeSet`` that projects the
    jurisdiction's typed reference/derivation edges (textual | model_code |
    conformance | citation) for the statute. When supplied, its edges are flushed
    to the ``derivation_edges`` table so the FI reference-edge extraction reaches
    the exported product surface; when ``None`` (the default) that table is empty
    and every other surface is unchanged.
    """
    export_profile = profile or _default_export_profile()
    canonical_id = export_profile.canonical_statute_id(statute_id)
    engine_id = export_profile.engine_statute_id(canonical_id)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    t0 = time.time()
    if not quiet:
        print(f"[export] replaying {engine_id} (deterministic replay)...", flush=True)
    run_replay = replay_runner or run_engine_replay
    materialize_tree = tree_materializer or materialize_oracle_tree
    bundle = dataclasses.replace(
        run_replay(engine_id, profile=export_profile),
        statute_id=canonical_id,
        engine_id=engine_id,
    )
    replay_seconds = time.time() - t0
    if not quiet:
        print(
            f"[export] replay done in {replay_seconds:.1f}s: "
            f"{len(bundle.lo_ops)} L2 ops, {len(bundle.timelines)} timelines, "
            f"{len(bundle.change_dates)} change-dates",
            flush=True,
        )

    ops_by_date = _index_ops_by_date(bundle.lo_ops)
    expiry_ops_by_date = _index_ops_by_expiry_date(bundle.lo_ops)

    conn = sqlite3.connect(str(out_path))
    try:
        # The export DB is a freshly generated artifact; if the process is
        # interrupted, callers rerun the export rather than recovering partial
        # writes. Keep durability overhead out of the hot path.
        conn.execute("PRAGMA journal_mode=MEMORY")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA locking_mode=EXCLUSIVE")
        conn.executescript(_SCHEMA)

        blob_hashes: set[str] = set()
        blob_inserts_attempted = 0

        def _store_blob(node: IRNode) -> str:
            nonlocal blob_inserts_attempted
            h = structural_subtree_hash(node)
            blob_inserts_attempted += 1
            if h not in blob_hashes:
                blob_hashes.add(h)
                conn.execute(
                    "INSERT OR IGNORE INTO content_blobs(content_hash, content_json) VALUES (?, ?)",
                    (h, _subtree_json(node)),
                )
            return h

        # --- materialize the oracle tree at every change-date ---
        # We track the live covering set (document-ordered top-level units) per
        # date and diff consecutive dates into L3 transitions. The covering set
        # reconstructs the whole (sliced) tree with no overlap, so a JS reducer
        # folding these transitions can rebuild + hash the full tree.
        #
        # ``cur_state`` maps covering-address -> subtree_hash.
        # ``cur_order`` is the document-ordered covering-address list.
        #
        # Keep the v1 transition fold seeded from {}. The snapshot-genesis,
        # unamended
        # tree is exported separately below so history/localization consumers
        # can compare it with the first dated checkpoint. This preserves the
        # existing transition/checkpoint contract while making the baseline
        # explicit; it is not added to ``change_dates`` and never invents an
        # in-force calendar instant.
        base_body = _sidecar_base_body(bundle.result)
        prev_state: dict[str, str] = {}
        cur_order: list[str] = []
        checkpoint_rows: list[CheckpointRow] = []
        # active_rows are appended in document order so SQLite rowid preserves it.
        active_rows: list[ActiveAtRow] = []
        initial_rows: list[InitialStateRow] = []
        display_rows: list[DisplayNodeRow] = []
        transition_rows: list[TransitionRow] = []
        segments_by_date: dict[str, list[RenderedTextSegment]] = {}
        # Covering addresses are meant to be unique within a date's covering set.
        # When two distinct nodes tile to the same address (a structural pathology
        # seen in some UK acts, e.g. a duplicated subsection number), the verifiable
        # surfaces — transitions, active_at, and the browser fold — all dedupe by
        # address (last-in-document-order wins). The replay checkpoint MUST hash
        # that same deduped set or it could never match a fold; we collect the
        # colliding addresses so the silent dedup is surfaced, never hidden.
        address_collisions: set[str] = set()
        seq = 0

        initial_units = covering_units(base_body, slice_prefix, granularity)
        initial_state: dict[str, str] = {}
        for document_order, (addr, node) in enumerate(initial_units):
            h = _store_blob(node)
            if addr in initial_state:
                address_collisions.add(addr)
            initial_state[addr] = h
            initial_rows.append(
                InitialStateRow(
                    address=addr,
                    content_hash=h,
                    source_id=canonical_id,
                    document_order=document_order,
                )
            )
        for date in bundle.change_dates:
            tree = materialize_tree(bundle, date)
            segments_by_date[date] = rendered_text_segments(date, tree, slice_prefix)
            units = covering_units(tree, slice_prefix, granularity)
            active_addresses = frozenset(addr for addr, _node in units)
            display_rows.extend(
                display_node_rows(date, tree, slice_prefix, active_addresses=active_addresses)
            )
            cur_state = {}
            cur_order = []
            for addr, node in units:
                h = _store_blob(node)
                if addr in cur_state:
                    address_collisions.add(addr)
                cur_state[addr] = h
                cur_order.append(addr)
                active_rows.append(ActiveAtRow(date=date, address=addr, content_hash=h))

            # Replay checkpoint hash over the deduped covering set (keyed by
            # address), matching exactly what the transition stream reconstructs
            # and the browser folds — reproducible_tree_hash sorts by address, so
            # document order is irrelevant to the hash and preserved separately
            # via active_at rowid order.
            tree_hash = reproducible_tree_hash(list(cur_state.items()))
            checkpoint_rows.append(
                CheckpointRow(
                    date=date,
                    address_prefix=slice_prefix,
                    tree_hash=tree_hash,
                    active_node_count=len(cur_state),
                )
            )

            # --- diff prev -> cur into L3 transitions (in document order) ---
            all_addrs = list(dict.fromkeys(list(prev_state.keys()) + cur_order))
            for addr in all_addrs:
                pre = prev_state.get(addr, "")
                post = cur_state.get(addr, "")
                if pre == post:
                    continue
                seq += 1
                transition_id = f"t{seq:06d}:{date}:{addr}"
                if pre == "" and post != "":
                    action = "set_subtree"  # newly present (insert or restore)
                elif pre != "" and post == "":
                    action = "delete_subtree"  # gone (repeal/expiry)
                else:
                    action = "set_subtree"  # content changed in place

                payload_hash = post  # the resulting subtree hash

                # L2 annotation for display: any op effective on this date whose
                # target is at or below this covering address — PLUS any op whose
                # fixed-term validity EXPIRES on this date (a temporary act's
                # scheduled lapse drives a real state change here, and the
                # provenance must point at the act that scheduled it, never
                # render as an unexplained deletion/reversion).
                ops = _ops_for_covering(ops_by_date.get(date, []), addr)
                expiring = _ops_for_covering(expiry_ops_by_date.get(date, []), addr)
                kind_set = {str(o.action) for o in ops}
                summaries = [_legal_op_summary(o) for o in ops[:3]]
                src_ids = {
                    export_profile.canonical_statute_id(o.source.statute_id)
                    for o in ops
                    if o.source is not None and o.source.statute_id
                }
                if expiring:
                    kind_set.add("expiry")
                    summaries.extend(f"expiry of {_legal_op_summary(o)}" for o in expiring[:3])
                    src_ids.update(
                        export_profile.canonical_statute_id(o.source.statute_id)
                        for o in expiring
                        if o.source is not None and o.source.statute_id
                    )
                legal_op_kind = ",".join(sorted(kind_set))
                legal_op_summary = " | ".join(summaries[:4])
                source_id = sorted(src_ids)[0] if src_ids else ""

                flags: dict[str, Any] = {}
                if post == "":
                    flags["removed"] = True
                if pre == "" and post != "":
                    flags["created"] = True
                if expiring and not ops:
                    flags["temporary_expiry"] = True

                transition_rows.append(
                    TransitionRow(
                        transition_id=transition_id,
                        sequence=seq,
                        effective_date=date,
                        expires_date="",
                        action=action,
                        target_address=addr,
                        pre_hash=pre,
                        post_hash=post,
                        payload_hash=payload_hash,
                        legal_op_kind=legal_op_kind,
                        legal_op_summary=legal_op_summary,
                        source_id=source_id,
                        he_ref="",
                        source_ref="",
                        flags=json.dumps(flags, ensure_ascii=False),
                    )
                )

            prev_state = cur_state

        if address_collisions and not quiet:
            sample = ", ".join(sorted(address_collisions)[:8])
            print(
                f"[export] WARNING: {len(address_collisions)} covering address(es) "
                f"collided (two distinct nodes tiled to the same address); the "
                f"replay checkpoint and all verifiable surfaces keep the "
                f"last-in-document-order node and drop the earlier one. This is a "
                f"structural pathology in the materialized tree, not a clean "
                f"covering. Colliding: {sample}",
                flush=True,
            )

        # --- source_artifacts: statute + every amendment referenced by ops ---
        corpus = export_profile.corpus()
        projected_interlinks = (
            interlink_provider.project_interlinks(canonical_id, corpus)
            if interlink_provider is not None
            else []
        )
        target_resolver = None
        if (
            interlink_provider is not None
            and interlink_provider.resolve_target is not None
        ):
            # Target-preview resolution reads one target statute per unique
            # locator key; many keys share a statute, so memoize the consolidated
            # reads for this export to collapse the N+1 (byte-identical output;
            # see _OracleReadMemoizingCorpus).
            preview_context = InterlinkTargetPreviewContext(
                source_statute_id=canonical_id,
                corpus=(
                    _OracleReadMemoizingCorpus(corpus)
                    if corpus is not None
                    else None
                ),
            )
            resolve_target = interlink_provider.resolve_target
            assert resolve_target is not None
            def target_resolver(target_ref: Any) -> Any:
                return resolve_target(
                    target_ref,
                    preview_context,
                )
        interlink_rows, interlink_target_rows = enrich_lawvm_interlink_targets(
            projected_interlinks,
            target_resolver=target_resolver,
        )
        interlink_rows = place_lawvm_interlinks(
            interlink_rows,
            statute_id=canonical_id,
            segments_by_date=segments_by_date,
        )
        interlink_placement_summary = placement_summary(interlink_rows)

        # --- lawvm_surface_overlays: the FULL Legal Surface Graph projection ---
        # The jurisdiction adapter projects whole-body overlay rows (defined
        # terms, frames, temporal markers, references) with null rendered_*; the
        # exporter then places them onto the SAME per-date rendered segments it
        # placed interlinks onto, so the viewer paints overlays and interlinks
        # with identical rendered_address/segment/char coordinates.
        projected_overlays = (
            overlay_provider.project_overlays(canonical_id, corpus)
            if overlay_provider is not None
            else []
        )
        overlay_rows = place_lawvm_surface_overlays(
            projected_overlays,
            statute_id=canonical_id,
            segments_by_date=segments_by_date,
        )

        # --- derivation_edges: typed FI reference/derivation edges ---
        # The jurisdiction's reference-edge extractor is a READ/PUBLISH surface
        # (never a replay input). When wired, it classifies the statute's
        # relationships into the four DISTINCT typed kinds and we carry that
        # typing verbatim into the exported graph.
        derivation_rows: list[DerivationEdgeRow] = []
        derivation_assessment_rows: list[DerivationAssessmentRow] = []
        derivation_residual_rows: list[DerivationResidualRow] = []
        if derivation_provider is not None:
            derivation_edge_set = _require_derivation_edge_set(
                derivation_provider(canonical_id, corpus, bundle.lo_ops)
            )
            assessment_snapshot = tuple(derivation_edge_set.assessments)
            residual_snapshot = tuple(derivation_edge_set.residuals)
            relation_snapshot = tuple(derivation_edge_set.relations)
            # Materialize the typed accounting rows before invoking the
            # provider's edge/kind callbacks.  The callbacks receive the
            # provider object and may mutate retained residual/assessment
            # instances; rows already contain immutable JSON snapshots,
            # so such aliasing cannot rewrite the exported accounting.
            derivation_assessment_rows = build_derivation_assessment_rows(
                derivation_edge_set,
                assessments=assessment_snapshot,
            )
            derivation_residual_rows = build_derivation_residual_rows(
                derivation_edge_set,
                residuals=residual_snapshot,
            )
            derivation_rows = build_derivation_edge_rows(
                derivation_edge_set,
                assessment_snapshot=assessment_snapshot,
                relation_snapshot=relation_snapshot,
            )

        source_rows: list[SourceArtifactRow] = []
        source_ref_by_amendment: dict[str, str] = {}
        # the base statute
        source_rows.append(
            SourceArtifactRow(
                source_id=canonical_id,
                kind="statute",
                canonical_id=canonical_id,
                title=bundle.title,
                url=export_profile.statute_url(canonical_id, engine_id),
                content_hash="",
                date="",
            )
        )
        amendment_meta: dict[str, tuple[str, str]] = {}  # canonical -> (title, enacted)
        for op in bundle.lo_ops:
            src = op.source
            if src is None or not src.statute_id:
                continue
            canon = export_profile.canonical_statute_id(src.statute_id)
            if canon == canonical_id:
                continue
            if canon not in amendment_meta:
                amendment_meta[canon] = (src.title or "", src.enacted or src.effective or "")
        source_gap_rows = _source_expression_gap_rows(bundle, profile=export_profile)
        for gap in source_gap_rows:
            canon = gap["source_id"]
            if canon == canonical_id or canon in amendment_meta:
                continue
            amendment_meta[canon] = (
                f"{canon} ({gap['language']} source gap)",
                gap["effective_date"],
            )
        for canon, (title, date) in sorted(amendment_meta.items()):
            engine_amd = export_profile.engine_statute_id(canon)
            source_ref = export_profile.source_reference(corpus, engine_amd) if corpus is not None else ""
            source_ref_by_amendment[canon] = source_ref
            url = export_profile.amendment_url(canon, engine_amd)
            source_rows.append(
                SourceArtifactRow(
                    source_id=canon,
                    kind="amendment",
                    canonical_id=canon,
                    title=title,
                    url=url,
                    content_hash="",
                    date=date,
                )
            )

        conn.executemany(
            "INSERT OR REPLACE INTO source_artifacts"
            "(source_id, kind, canonical_id, title, url, content_hash, date) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [row.sql_values() for row in source_rows],
        )

        conn.executemany(
            "INSERT OR REPLACE INTO initial_state"
            "(address, content_hash, source_id, effective_date, document_order) "
            "VALUES (?, ?, ?, ?, ?)",
            [row.sql_values() for row in initial_rows],
        )

        # Backfill jurisdiction-owned source references onto transition rows.
        # ``he_ref`` is kept as a legacy mirror for existing FI viewer data.
        transition_rows = [
            row.with_source_ref(source_ref_by_amendment.get(row.source_id, ""))
            for row in transition_rows
        ]

        conn.executemany(
            "INSERT INTO transitions"
            "(transition_id, sequence, effective_date, expires_date, action, "
            " target_address, pre_hash, post_hash, payload_hash, legal_op_kind, "
            " legal_op_summary, source_id, he_ref, source_ref, flags) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [row.sql_values() for row in transition_rows],
        )
        conn.executemany(
            "INSERT INTO checkpoints(date, address_prefix, tree_hash, active_node_count) VALUES (?, ?, ?, ?)",
            [row.sql_values() for row in checkpoint_rows],
        )
        # set transition_id on active_at where a transition occurred at that date+addr
        trans_by_date_addr: dict[tuple[str, str], str] = {}
        for row in transition_rows:
            trans_by_date_addr[(row.effective_date, row.target_address)] = row.transition_id
        active_rows = [
            row.with_transition_id(trans_by_date_addr.get((row.date, row.address), ""))
            for row in active_rows
        ]
        conn.executemany(
            "INSERT OR REPLACE INTO active_at(date, address, content_hash, transition_id) VALUES (?, ?, ?, ?)",
            [row.sql_values() for row in active_rows],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO display_nodes(date, address, kind, label, num, heading) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [row.sql_values() for row in display_rows],
        )

        # --- edges: created_by / amended_by (address-version -> source) and
        #     supersedes (transition -> transition at same address) ---
        edge_rows: list[EdgeRow] = []
        eid = 0
        # created_by / amended_by
        for row in transition_rows:
            transition_id = row.transition_id
            addr = row.target_address
            source_id = row.source_id
            flags = json.loads(row.flags) if row.flags else {}
            if not source_id:
                continue
            kind = "created_by" if flags.get("created") else "amended_by"
            eid += 1
            edge_rows.append(
                EdgeRow(
                    edge_id=f"e{eid:06d}",
                    kind=kind,
                    from_id=transition_id,
                    to_id=source_id,
                    payload=json.dumps({"address": addr}),
                )
            )
        # supersedes: consecutive transitions at the same address
        by_addr: dict[str, list[TransitionRow]] = {}
        for row in transition_rows:
            by_addr.setdefault(row.target_address, []).append(row)
        for addr, rows in by_addr.items():
            rows_sorted = sorted(rows, key=lambda r: r.sequence)
            for a, b in zip(rows_sorted, rows_sorted[1:], strict=False):
                eid += 1
                edge_rows.append(
                    EdgeRow(
                        edge_id=f"e{eid:06d}",
                        kind="supersedes",
                        from_id=b.transition_id,
                        to_id=a.transition_id,
                        payload=json.dumps({"address": addr}),
                    )
                )
        conn.executemany(
            "INSERT INTO edges(edge_id, kind, from_id, to_id, payload) VALUES (?, ?, ?, ?, ?)",
            [row.sql_values() for row in edge_rows],
        )

        evidence_rows = build_evidence_event_rows(bundle, profile=export_profile)
        conn.executemany(
            "INSERT INTO evidence_events"
            "(event_id, surface, kind, role, severity, phase, source_id, "
            " effective_date, target_address, rule_id, title, detail_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [row.sql_values() for row in evidence_rows],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO lawvm_interlinks"
            "(interlink_id, source_jurisdiction, source_work_kind, source_local_id, "
            " source_work_id, source_locator, surface_text, surface_kind, role, "
            " target_jurisdiction, target_work_kind, target_local_id, target_work_id, "
            " target_locator, target_url, candidate_work_ids, resolution_status, "
            " confidence, resolver_id, source_artifact_id, source_span_byte_offset, "
            " source_span_byte_len, rendered_statute_id, rendered_effective_date, "
            " rendered_address, rendered_segment_index, rendered_char_start, "
            " rendered_char_end, valid_at_start, valid_at_end, detail_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [row.sql_values() for row in interlink_rows],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO lawvm_interlink_targets"
            "(target_key, target_jurisdiction, target_work_kind, target_local_id, "
            " target_work_id, target_locator, target_url, target_links_json, "
            " preview_status, preview_source, title, locator_label, hierarchy_json, "
            " preview_text, detail_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [row.sql_values() for row in interlink_target_rows],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO lawvm_surface_overlays("
            + ", ".join(SURFACE_OVERLAY_ROW_COLUMNS)
            + ") VALUES ("
            + ", ".join("?" for _ in SURFACE_OVERLAY_ROW_COLUMNS)
            + ")",
            [overlay_row_sql_values(row) for row in overlay_rows],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO derivation_edges"
            "(edge_id, derivation_kind, relation_kind, authority_plane, verification_level, "
            " assessment_id, source_ref, target_ref, edge_status, edge_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [row.sql_values() for row in derivation_rows],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO derivation_assessments"
            "(assessment_id, status, basis_ref, derived_ref, assessment_json) "
            "VALUES (?, ?, ?, ?, ?)",
            [row.sql_values() for row in derivation_assessment_rows],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO derivation_residuals"
            "(residual_id, occurrence_index, kind, residual_json) VALUES (?, ?, ?, ?)",
            [row.sql_values() for row in derivation_residual_rows],
        )

        # --- meta ---
        meta_rows = {
            "statute_id": canonical_id,
            "title": bundle.title,
            "slice": slice_prefix or None,
            "granularity": granularity,
            # The projection records its coverage and explicit non-authorizing
            # status. It is not itself a public certificate or legal authority.
            "coverage_granularity": granularity,
            "localization_granularity": "node",
            "localization_status": "derived_from_replay_subtree_diff",
            "exporter_invariants_passed": True,
            "certificate_root": None,
            "certificate_status": "not_certified",
            "authority_regime": "projection_evidence_only",
            # Node addresses come from engine-exported labels/nums, never from
            # positional counters in the consumer.
            "node_address_source": "exported",
            "address_namespace_rule_id": ADDRESS_NAMESPACE_RULE_ID,
            "jurisdiction": export_profile.jurisdiction,
            "lang": export_profile.lang,
            "schema_version": SCHEMA_VERSION,
            "change_dates": bundle.change_dates,
            "source_gaps": source_gap_rows,
            # ``initial_state`` is the snapshot-genesis unamended replay
            # baseline. It is
            # intentionally outside the displayed date axis: consumers may
            # compare it with the first checkpoint, but must not call it an
            # in-force version at a fabricated pre-commencement date.
            "initial_state_kind": "snapshot_genesis_unamended_baseline",
            "initial_state_effective": _BASE_SENTINEL_DATE,
            "initial_state_source_id": canonical_id,
            "initial_state_count": len(initial_rows),
            # Placement-v0 regression signal: per-status counts over distinct
            # source occurrences (range/coordination grouped to ONE occurrence).
            "interlink_placement_summary": interlink_placement_summary,
            "generated_note": (
                "LawVM transition-graph projection exported by "
                "export_transition_graph. The replay engine supplies "
                "the typed covering transitions and checkpoint evidence; this "
                "SQLite projection is not legal authority or publication "
                "normativity. L3 transitions carry pre/post structural hashes "
                "for hash-checked browser display folding; L2 legal_op_* fields "
                "are display-only."
            ),
        }
        conn.executemany(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            [(k, json.dumps(v, ensure_ascii=False)) for k, v in meta_rows.items()],
        )

        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()

    # --- L2 sidecar for independent browser-side replay (Exp-2) ---
    sidecar = emit_l2_sidecar(bundle, checkpoint_rows, profile=export_profile)
    sidecar_path = out_path.with_suffix(out_path.suffix + ".l2.json")
    sidecar_path.write_text(json.dumps(sidecar, ensure_ascii=False), encoding="utf-8")

    db_size = out_path.stat().st_size
    stats = ExportStats(
        statute_id=canonical_id,
        title=bundle.title,
        slice_prefix=slice_prefix,
        granularity=granularity,
        n_change_dates=len(bundle.change_dates),
        n_transitions=len(transition_rows),
        n_content_blobs=len(blob_hashes),
        n_content_blob_inserts_attempted=blob_inserts_attempted,
        n_checkpoints=len(checkpoint_rows),
        n_active_at_rows=len(active_rows),
        n_initial_state_rows=len(initial_rows),
        n_display_nodes=len(display_rows),
        n_source_artifacts=len(source_rows),
        n_edges=len(edge_rows),
        n_evidence_events=len(evidence_rows),
        n_lawvm_interlinks=len(interlink_rows),
        n_lawvm_interlink_targets=len(interlink_target_rows),
        n_lawvm_surface_overlays=len(overlay_rows),
        n_derivation_edges=len(derivation_rows),
        n_derivation_assessments=len(derivation_assessment_rows),
        n_derivation_residuals=len(derivation_residual_rows),
        db_path=str(out_path),
        db_size_bytes=db_size,
        replay_seconds=replay_seconds,
    )
    return stats


# ---------------------------------------------------------------------------
# CLI entry
# ---------------------------------------------------------------------------


def main(args: Any) -> None:
    from lawvm.tools.transition_graph_jurisdictions import (
        transition_graph_adapter_for_jurisdiction,
    )

    statute = getattr(args, "statute", None)
    out = getattr(args, "out", None)
    slice_prefix = getattr(args, "slice", "") or ""
    granularity = getattr(args, "granularity", DEFAULT_GRANULARITY) or DEFAULT_GRANULARITY
    jurisdiction = getattr(args, "jurisdiction", "fi") or "fi"
    if not statute or not out:
        print("error: --statute and --out are required", flush=True)
        raise SystemExit(2)
    try:
        adapter = transition_graph_adapter_for_jurisdiction(jurisdiction)
    except ValueError as exc:
        print(f"error: {exc}", flush=True)
        raise SystemExit(2) from exc
    stats = export_transition_graph(
        statute,
        out,
        slice_prefix,
        granularity=granularity,
        quiet=False,
        profile=adapter.profile,
        interlink_provider=adapter.interlink_provider,
        overlay_provider=adapter.overlay_provider,
        replay_runner=adapter.replay_runner,
        tree_materializer=adapter.tree_materializer,
    )
    print("", flush=True)
    print(f"  statute:          {stats.statute_id}  ({stats.title})", flush=True)
    print(f"  slice:            {stats.slice_prefix or '<whole act>'}", flush=True)
    print(f"  granularity:      {stats.granularity}", flush=True)
    print(f"  db path:          {stats.db_path}", flush=True)
    print(f"  db size:          {stats.db_size_bytes / 1024 / 1024:.2f} MB", flush=True)
    print(f"  change_dates:     {stats.n_change_dates}", flush=True)
    print(f"  transitions:      {stats.n_transitions}", flush=True)
    print(
        f"  content_blobs:    {stats.n_content_blobs} "
        f"(of {stats.n_content_blob_inserts_attempted} stored attempts; "
        f"dedup ratio {stats.dedup_ratio:.1%})",
        flush=True,
    )
    print(f"  checkpoints:      {stats.n_checkpoints}", flush=True)
    print(f"  initial_state rows:{stats.n_initial_state_rows}", flush=True)
    print(f"  active_at rows:   {stats.n_active_at_rows}", flush=True)
    print(f"  display_nodes:    {stats.n_display_nodes}", flush=True)
    print(f"  source_artifacts: {stats.n_source_artifacts}", flush=True)
    print(f"  edges:            {stats.n_edges}", flush=True)
    print(f"  evidence_events:  {stats.n_evidence_events}", flush=True)
    print(f"  lawvm_interlinks: {stats.n_lawvm_interlinks}", flush=True)
    print(f"  interlink_targets: {stats.n_lawvm_interlink_targets}", flush=True)
    print(f"  surface_overlays: {stats.n_lawvm_surface_overlays}", flush=True)
    print(f"  derivation_edges: {stats.n_derivation_edges}", flush=True)
    print(f"  derivation_assessments: {stats.n_derivation_assessments}", flush=True)
    print(f"  derivation_residuals: {stats.n_derivation_residuals}", flush=True)
    print(f"  replay seconds:   {stats.replay_seconds:.1f}", flush=True)
