"""Shared transition-graph replay carriers and export helpers."""

from __future__ import annotations

import dataclasses
import hashlib
from typing import Any

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.substrate.transition_graph_export_profile import TransitionGraphExportProfile

BASE_SENTINEL_DATE = "0000-00-00"
_BASE_SENTINEL_DATE = BASE_SENTINEL_DATE


def _default_export_profile() -> TransitionGraphExportProfile:
    from lawvm.finland.transition_graph_profile import finland_transition_graph_export_profile

    return finland_transition_graph_export_profile()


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


@dataclasses.dataclass(frozen=True, slots=True, match_args=False)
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

    def clear_materialization_cache(self) -> None:
        """Drop bundle-lifetime materialization acceleration entries."""

        self.materialization_cache.clear()
