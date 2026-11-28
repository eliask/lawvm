"""Finland interlink and surface-overlay projection (semantic owner).

Production-owned citation/interlink and Legal Surface Graph overlay projection
for viewer/transition-graph exports. Tooling exporters import this module and
remain thin CLI/persistence shims.
"""
import dataclasses
import functools
from typing import Any

from lawvm.core.filter_result import FilterResult
from lawvm.core.stage_result import (
    NEUTRAL_AUTHORITY,
    AuthoritySurface,
    CoverageCertificate,
    PartitionResult,
    Residual,
)
from lawvm.finland.interlinks import (
    fi_interlink_from_inline_citation,
    fi_interlink_from_preparatory_reference,
    fi_interlink_from_reference_mention,
    fi_work_ref_from_canonical_id,
)
from lawvm.finland.legal_surface.overlay_projection import graph_to_overlay_rows
from lawvm.core.interlinks import legal_interlink_to_row

@dataclasses.dataclass(frozen=True, slots=True)
class FiProjectionResult(PartitionResult[dict[str, Any]]):
    """Conserving carrier for a Finnish viewer/overlay projection (WAIST #10).

    Composes the canonical :class:`PartitionResult` over the emitted projection
    rows (``accepted``), the previously-discarded extractor diagnostics + any
    dropped universe member as typed :class:`Residual` (``residuals``), and a
    :class:`CoverageCertificate` partition account (``coverage``).

    It additionally carries an :class:`AuthoritySurface`, fixed at
    :data:`NEUTRAL_AUTHORITY`: a viewer/projection row is NOT a legal-state fact
    and carries NO replay authority (Pro §8 / §13.9). This is the one waist where
    ``NEUTRAL_AUTHORITY`` is the CORRECT, load-bearing value — the firewall that
    keeps a projection from being mistaken for a legal conclusion.
    """

    authority: AuthoritySurface = NEUTRAL_AUTHORITY

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.authority, AuthoritySurface):
            raise ValueError("FiProjectionResult.authority must be an AuthoritySurface")

    @property
    def rows(self) -> tuple[dict[str, Any], ...]:
        """Convenience alias for the accepted (emitted) projection rows."""
        return self.accepted()


def _projection_residual_from_diagnostic(
    diagnostic: dict[str, Any],
    *,
    statute_id: str,
) -> Residual:
    """Map one currently-discarded extractor diagnostic onto a typed Residual."""
    family = str(diagnostic.get("family", ""))
    rule_id = str(diagnostic.get("rule_id", "")) or "fi_projection_diagnostic"
    reason = str(diagnostic.get("reason", "") or diagnostic.get("kind", ""))
    parts = [part for part in (family, rule_id, reason) if part]
    return Residual(
        kind="projection_residual",
        reason=": ".join(parts) if parts else rule_id,
        scope=f"{family or 'fi_projection'}:{statute_id}",
        source_unit_id=statute_id,
        text=str(diagnostic.get("raw_text", "")),
        blocking=bool(diagnostic.get("blocking", False)),
    )


def _build_projection_coverage(
    *,
    unit: str,
    rows: list[dict[str, Any]],
    residuals: tuple[Residual, ...],
    dropped_universe_members: int,
) -> CoverageCertificate:
    """Build the four-class coverage account for a projection.

    ``violation`` counts silently-dropped universe members (the rank-21
    silent-drop class): a statute the projector was asked to project but which
    yielded neither an emitted row nor a recorded residual.
    """
    return CoverageCertificate(
        unit=unit,
        total=len(rows) + len(residuals) + dropped_universe_members,
        owned=len(rows),
        residual=len(residuals),
        violation=dropped_universe_members,
        totality_claimed=True,
    )


def _load_corpus_store() -> Any:
    from lawvm.finland.corpus import get_corpus_store

    return get_corpus_store()


def _get_statute_xml(statute_id: str, store: Any) -> bytes | None:
    xml = store.read_oracle(statute_id)
    if xml is not None:
        return xml
    left, sep, right = statute_id.partition("/")
    if sep and len(right) == 4:
        return store.read_oracle(f"{right}/{left}")
    return None


def _stable_interlink_id(family: str, statute_id: str, index: int) -> str:
    safe_statute_id = statute_id.replace("/", "_")
    return f"fi.{family}:{safe_statute_id}:{index}"


@functools.lru_cache(maxsize=1)
def _cached_reference_registries() -> tuple[Any, Any]:
    """Build (statute_name, eu_nickname) registries ONCE per process.

    The interlink projector runs per-statute (and inside parallel workers). The
    statute-name registry is a single cheap file read of the persisted full-corpus
    artifact (:func:`references.resolve.build_default_registries`), so we cache it
    at module level — each worker builds it once, never per statute. This is a
    pure READ-side artifact (the citation graph), never a replay input.
    """
    from lawvm.finland.references.resolve import build_default_registries

    return build_default_registries()


def _candidate_work_ids_from_resolution(resolved: Any) -> tuple[str, ...]:
    """Map an AMBIGUOUS-but-resolvable resolution to a SMALL discrete work-id set.

    A ``references.resolve.ResolvedReference`` whose ``resolution_status`` is
    AMBIGUOUS carries the FULL discrete candidate set the registry returned but
    refused to pick among (e.g. several versions of a multi-version by-name act,
    or several CELEX for one EU nickname). We surface that set — normalized to the
    same canonical work-id form the resolved single-target rows use
    (``fi:normative_act:NNN/YYYY``, ``celex:…`` passed through) — as the published
    ``candidate_work_ids``. Every other status (RESOLVED single, STATUTE_ONLY miss,
    OPEN/BROKEN/UNCHANGED) carries no candidate set (empty tuple), exactly as
    before: only the genuinely one-of-K case is surfaced, never a laundered pick.
    """
    from lawvm.finland.references.resolve import ResolutionStatus

    if resolved.resolution_status is not ResolutionStatus.AMBIGUOUS:
        return ()
    work_ids: list[str] = []
    for cid in resolved.candidates:
        cid = str(cid or "")
        if not cid:
            continue
        # EU nickname candidates already arrive as ``celex:<CELEX>`` work ids and
        # any other already-namespaced id (``prefix:body``) is passed through
        # untouched. A bare Finnish statute id (``NNN/YYYY``) is normalized to its
        # canonical work id so a candidate matches the ``target_work_id`` form of a
        # resolved row.
        if ":" in cid:
            work_ids.append(cid)
            continue
        work = fi_work_ref_from_canonical_id(cid)
        work_ids.append(work.canonical_id if work is not None else cid)
    return tuple(work_ids)


def project_fi_interlinks_for_statute(
    statute_id: str,
    store: Any,
) -> FiProjectionResult:
    """Project neutral interlink rows for one Finnish statute as a conserving partition.

    Returns a :class:`FiProjectionResult`: ``accepted`` are the emitted interlink
    rows (byte-identical to the previous bare-row return), ``residuals`` carry one
    typed :class:`Residual` per previously-discarded extractor diagnostic (and one
    blocking residual when the statute XML is absent — a drop that used to be
    silent), ``coverage`` is the four-class account, and ``authority`` is the
    load-bearing :data:`NEUTRAL_AUTHORITY` (a projection row is not a legal-state
    fact).
    """
    from lawvm.finland.references.inline_citation_extractor import (
        extract_inline_citations,
    )
    from lawvm.finland.references.preparatory_reference_extractor import (
        extract_preparatory_refs,
    )
    from lawvm.finland.references.ref_mention_extractor import extract_all_reference_mentions
    from lawvm.finland.references.resolve import resolve_mentions

    xml_bytes = _get_statute_xml(statute_id, store)
    if xml_bytes is None:
        # A universe member the projector was asked to project but could not:
        # record it as a blocking residual instead of dropping it silently, and
        # count it as a coverage violation (the rank-21 silent-drop class).
        absent = Residual(
            kind="projection_residual",
            reason="fi_interlinks: statute_xml_absent: no oracle/source XML for statute",
            scope=f"fi_interlinks:{statute_id}",
            source_unit_id=statute_id,
            blocking=True,
        )
        return FiProjectionResult(
            filter_result=FilterResult(),
            residuals=(absent,),
            coverage=_build_projection_coverage(
                unit="projection_rows",
                rows=[],
                residuals=(absent,),
                dropped_universe_members=1,
            ),
        )

    rows: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []

    ref_result = extract_all_reference_mentions(xml_bytes, statute_id)
    # RESOLUTION (read/publish only): project each raw placeholder mention through
    # the reference-resolution projection so the disambiguation the resolver
    # already computes is SURFACED in the published citation graph. A ``fi-name:``
    # or ``eu-nickname:`` placeholder that resolves to a single act is rewritten to
    # that act's real id (a resolved target on the row); one that resolves to a
    # SMALL discrete candidate set (multi-version by-name, multi-CELEX nickname)
    # is carried AMBIGUOUS-but-resolvable with ``candidate_work_ids`` populated
    # rather than dropped. This is side-effect-free on replay (the resolver is a
    # pure downstream projection) and honours fail-loud (never picks one of many).
    statute_registry, eu_registry = _cached_reference_registries()
    resolutions = resolve_mentions(
        list(ref_result.mentions),
        statute_registry=statute_registry,
        eu_registry=eu_registry,
    )
    for index, resolved in enumerate(resolutions):
        candidate_work_ids = _candidate_work_ids_from_resolution(resolved)
        link = fi_interlink_from_reference_mention(
            resolved.mention,
            interlink_id=_stable_interlink_id("refs", statute_id, index),
            candidate_work_ids=candidate_work_ids,
        )
        rows.append(legal_interlink_to_row(link))
    for diag in ref_result.diagnostics:
        diagnostics.append({
            "statute_id": statute_id,
            "family": "fi_refs",
            "rule_id": diag.rule_id,
            "phase": diag.phase,
            "reason": diag.reason,
            "blocking": diag.blocking,
        })

    prep_result = extract_preparatory_refs(xml_bytes, statute_id)
    for index, ref in enumerate(prep_result.refs):
        link = fi_interlink_from_preparatory_reference(
            ref,
            interlink_id=_stable_interlink_id("preparatory_refs", statute_id, index),
        )
        rows.append(legal_interlink_to_row(link))
    for rej in prep_result.rejected:
        diagnostics.append({
            "statute_id": statute_id,
            "family": "fi_preparatory_refs",
            "kind": "rejected_preparatory_candidate",
            "rule_id": rej.rule_id,
            "phase": rej.phase,
            "reason": rej.reason,
            "raw_text": rej.raw_text[:200],
            "blocking": rej.blocking,
        })
    for obs in prep_result.lifecycle_observations:
        diagnostics.append({
            "statute_id": statute_id,
            "family": "fi_preparatory_refs",
            "kind": "committee_lifecycle_observation",
            "rule_id": obs.rule_id,
            "phase": obs.phase,
            "committee_abbrev": obs.committee_abbrev,
            "canonical_id": obs.canonical_id,
            "lifecycle_event": obs.lifecycle_event,
        })

    inline_result = extract_inline_citations(
        xml_bytes,
        doc_id=statute_id,
        doc_kind="statute",
        source_span_file=None,
    )
    for index, citation in enumerate(inline_result.citations):
        link = fi_interlink_from_inline_citation(
            citation,
            interlink_id=_stable_interlink_id("inline_citations", statute_id, index),
        )
        rows.append(legal_interlink_to_row(link))
    for match in inline_result.pattern_matches:
        diagnostics.append({
            "statute_id": statute_id,
            "family": "fi_inline_citations",
            "kind": "inline_citation_pattern_match",
            "rule_id": match.rule_id,
            "phase": match.phase,
            "reason": match.reason,
            "raw_text": match.raw_text[:200],
            "kind_attempted": match.kind_attempted,
            "blocking": match.blocking,
        })

    residuals = tuple(
        _projection_residual_from_diagnostic(diagnostic, statute_id=statute_id)
        for diagnostic in diagnostics
    )
    return FiProjectionResult(
        filter_result=FilterResult(accepted_items=tuple(rows)),
        residuals=residuals,
        coverage=_build_projection_coverage(
            unit="projection_rows",
            rows=rows,
            residuals=residuals,
            dropped_universe_members=0,
        ),
    )


def project_fi_surface_overlays_for_statute(
    statute_id: str,
    store: Any,
) -> FiProjectionResult:
    """Project FULL Legal Surface Graph overlay rows for one Finnish statute.

    Builds the whole-statute Legal Surface Graph (all 9 lenses + edges) and
    projects every renderable surface node into a ``lawvm_surface_overlays`` row.
    Returns a :class:`FiProjectionResult` whose ``accepted`` are the overlay rows
    (byte-identical to the previous bare-row return) — the overlay projection has
    no diagnostics channel of its own (the graph build's diagnostics live on the
    graph), so ``residuals`` is empty UNLESS the statute XML is absent, in which
    case the dropped universe member is recorded as a blocking residual + coverage
    violation instead of being dropped silently. ``authority`` is
    :data:`NEUTRAL_AUTHORITY`.

    The ``rendered_*`` columns are NULL here: the v0 whole-body graph anchor
    carries no effective_date / segment_index / address, so no
    ``OverlayRenderedSpanContext`` is supplied — matching the interlink export,
    which likewise emits null ``rendered_*``. A PIT-aware caller can supply the
    context to populate them.
    """
    from lawvm.finland.legal_surface.graph_build import build_legal_surface_graph

    xml_bytes = _get_statute_xml(statute_id, store)
    if xml_bytes is None:
        absent = Residual(
            kind="projection_residual",
            reason="fi_surface_overlays: statute_xml_absent: no oracle/source XML for statute",
            scope=f"fi_surface_overlays:{statute_id}",
            source_unit_id=statute_id,
            blocking=True,
        )
        return FiProjectionResult(
            filter_result=FilterResult(),
            residuals=(absent,),
            coverage=_build_projection_coverage(
                unit="overlay_rows",
                rows=[],
                residuals=(absent,),
                dropped_universe_members=1,
            ),
        )

    graph = build_legal_surface_graph(xml_bytes, statute_id)
    rows = graph_to_overlay_rows(graph)
    return FiProjectionResult(
        filter_result=FilterResult(accepted_items=tuple(rows)),
        coverage=_build_projection_coverage(
            unit="overlay_rows",
            rows=rows,
            residuals=(),
            dropped_universe_members=0,
        ),
    )


# ── Parallel-harness adapters ─────────────────────────────────────────────────
# ``_parallel_corpus.project_corpus_parallel`` (shared by every export_fi_* tool)
# fixes the per-statute projector return to ``(rows, diag_rows)`` of plain dicts.
# These adapters drive the carrier-returning projectors and flatten the typed
# ``residuals`` lane onto the diagnostics list, tagging each with the fields the
# entrypoint needs to reassemble a corpus-level CoverageCertificate (and the
# blocking flag the console branch reads). The accepted rows are returned
# unchanged → byte-identity is preserved.

_PROJECTION_RESIDUAL_DIAG_KIND = "fi_projection_residual"


def _residual_to_diag_row(residual: Residual) -> dict[str, Any]:
    return {
        "kind": _PROJECTION_RESIDUAL_DIAG_KIND,
        "residual_kind": residual.kind,
        "reason": residual.reason,
        "scope": residual.scope,
        "statute_id": residual.source_unit_id,
        "blocking": residual.blocking,
        # An xml-absent residual is a dropped universe member (the coverage
        # ``violation`` class); any other diagnostic is a ``residual``. The
        # entrypoint partitions the corpus account on this marker.
        "is_universe_drop": "statute_xml_absent" in residual.reason,
    }

