"""UK replay adapter for transition-graph exports.

The Python engine is the only authority. ``run_uk_transition_graph_replay``
compiles the UK amendment program once from the archived enacted base + effects,
and ``materialize_uk_transition_graph_tree`` re-materialises the point-in-time
tree at each change-date by applying the date-filtered op subset to the enacted
base. Materialisation is **pure source replay** (no oracle/EID alignment): the
certified tree is exactly what the engine derives from the enacted text plus the
compiled amendment operations, so the viewer's self-verification against the
engine checkpoint stays internally consistent and never silently borrows EIDs
from the current legislation.gov.uk projection.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import IRNode, IRStatute, LegalOperation
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.tools.export_transition_graph import ReplayBundle
from lawvm.tools.transition_graph_profile import TransitionGraphExportProfile


def clear_uk_transition_graph_task_caches() -> None:
    """Release any source-root caches left after one UK export task.

    ``UKReplayPipeline`` normally evicts each affecting source root at its last
    effect.  The task boundary is a second ownership seam for exceptional or
    newly added paths, and is especially important when the generic exporter
    runs serially in one long-lived process.
    """
    from lawvm.uk_legislation.source_context import clear_all_source_root_caches

    clear_all_source_root_caches()

_REPO_ROOT = Path(__file__).resolve().parents[3]  # LawVM/
_DEFAULT_DB = _REPO_ROOT / "data" / "uk_legislation.farchive"
_LEG_BASE = "https://www.legislation.gov.uk"
_TITLE_RE = re.compile(rb"<dc:title>([^<]+)</dc:title>")

# Transition-graph export is a projection, but its date axis still has legal
# meaning.  An enacted-date fallback derived from a statute-id year makes an
# invented commencement look authoritative, so the adapter records the missing
# witness and leaves that axis absent instead.
UK_TRANSITION_GRAPH_ENACTMENT_DATE_UNAVAILABLE_RULE_ID = (
    "uk_transition_graph_enactment_date_unavailable"
)
UK_TRANSITION_GRAPH_UNDATED_OPERATION_WITHHELD_RULE_ID = (
    "uk_transition_graph_undated_operation_withheld"
)


@dataclass(frozen=True)
class _UKTransitionGraphReplayState:
    """Captured once-compiled UK replay program, re-applied per change-date."""

    base_ir: IRStatute
    ops: tuple[LegalOperation, ...]
    enacted_date: str


def _op_effective(op: LegalOperation) -> str:
    src = op.source
    return (src.effective if src is not None else "") or ""


def _statute_root_node(statute: IRStatute) -> IRNode:
    """Wrap body sections + schedule supplements under one addressable root.

    ``covering_units``/``_iter_addressed_nodes`` tile ``root.children``; UK
    amendments target both the body and the schedules, so both must live under
    the exported root or schedule changes would silently vanish.
    """
    children = (*statute.body.children, *statute.supplements)
    return IRNode(kind=statute.body.kind, label=None, text="", children=children)


def _resolve_title(base_ir: IRStatute, enacted_bytes: bytes, statute_id: str) -> str:
    title = (base_ir.title or "").strip()
    if title:
        return title
    match = _TITLE_RE.search(enacted_bytes)
    if match:
        return match.group(1).decode("utf-8", "ignore").strip() or statute_id
    return statute_id


def _resolve_enacted_date(enacted_bytes: bytes) -> str:
    """Return the one valid XML enactment-date witness, or ``""``.

    The statute id is deliberately not consulted: its year identifies the
    publication family, not a legally effective date.  A missing, malformed,
    or conflicting metadata witness therefore remains an explicit residual for
    the transition-graph bundle instead of becoming a guessed axis boundary.
    """
    root = parse_corpus_xml(enacted_bytes)
    candidates: set[str] = set()
    invalid_witness = False
    for element in root.iter():
        if not isinstance(element.tag, str) or element.tag.rsplit("}", 1)[-1] != "EnactmentDate":
            continue
        raw_date = (element.get("Date") or "").strip()
        if not raw_date:
            invalid_witness = True
            continue
        try:
            parsed = date.fromisoformat(raw_date)
        except ValueError:
            invalid_witness = True
            continue
        if parsed.isoformat() == raw_date:
            candidates.add(raw_date)
        else:
            invalid_witness = True
    if invalid_witness or len(candidates) != 1:
        return ""
    return next(iter(candidates))


def run_uk_transition_graph_replay(
    statute_id: str,
    *,
    profile: TransitionGraphExportProfile,
) -> ReplayBundle:
    """Compile the UK amendment program once and capture the replay state."""
    from farchive import Farchive

    from lawvm.uk_legislation import uk_amendment_replay as uk_replay_module
    from lawvm.uk_legislation.enacted_base_loader import load_enacted_base

    enacted_url = f"{_LEG_BASE}/{statute_id}/enacted/data.xml"
    with Farchive(_DEFAULT_DB, readonly=True) as archive:
        enacted_bytes = archive.get(enacted_url)
        if enacted_bytes is None:
            raise FileNotFoundError(
                f"enacted XML missing from archive for {enacted_url}; "
                f"run `lawvm uk-acquire {statute_id}` first"
            )
        # PDF-only Acts carry a NumberOfProvisions="0" stub whose XML body is
        # empty; the shared loader substitutes the PDF replay base for those,
        # and is byte-identical to parse_uk_statute_ir_bytes for real XML bodies.
        base_ir = load_enacted_base(
            statute_id,
            enacted_bytes,
            archive,
            version_label="enacted",
            source_path=enacted_url,
        ).base_ir
        pipeline = uk_replay_module.UKReplayPipeline(_REPO_ROOT)
        ops = pipeline.compile_ops_for_statute(
            statute_id,
            pit_date=None,
            archive=archive,
        )

    title = _resolve_title(base_ir, enacted_bytes, statute_id)
    enacted_date = _resolve_enacted_date(enacted_bytes)
    effective_dates = {_op_effective(op) for op in ops if _op_effective(op)}
    if enacted_date:
        effective_dates.add(enacted_date)
    change_dates = sorted(effective_dates)

    source_pathologies: list[SourcePathology] = []
    if not enacted_date:
        source_pathologies.append(
            SourcePathology(
                code=UK_TRANSITION_GRAPH_ENACTMENT_DATE_UNAVAILABLE_RULE_ID,
                message=(
                    "The enacted XML has no unique valid ukm:EnactmentDate "
                    "witness; the transition-graph commencement axis is withheld "
                    "rather than guessed from the statute id."
                ),
                source_statute=statute_id,
                detail={
                    "change_dates_excluded": True,
                    "source_preview": enacted_bytes[:400].decode("utf-8", "replace"),
                },
            )
        )

    undated_ops = tuple(op for op in ops if not _op_effective(op))
    if undated_ops:
        source_pathologies.append(
            SourcePathology(
                code=UK_TRANSITION_GRAPH_UNDATED_OPERATION_WITHHELD_RULE_ID,
                message=(
                    "UK operations without a resolved effective date remain in "
                    "the replay bundle but are withheld from every point-in-time "
                    "materialization; assigning them to all dates would invent "
                    "legal timing."
                ),
                source_statute=statute_id,
                detail={
                    "undated_op_count": len(undated_ops),
                    "undated_op_ids": tuple(op.op_id for op in undated_ops),
                    "change_dates_excluded": True,
                },
            )
        )

    state = _UKTransitionGraphReplayState(
        base_ir=base_ir,
        ops=tuple(ops),
        enacted_date=enacted_date,
    )
    return ReplayBundle(
        statute_id=profile.canonical_statute_id(statute_id),
        engine_id=statute_id,
        title=title,
        result=state,
        lo_ops=list(ops),
        timelines={},
        change_dates=change_dates,
        replay_findings=[],
        failed_ops=[],
        source_pathologies=source_pathologies,
    )


def materialize_uk_transition_graph_tree(bundle: ReplayBundle, as_of: str) -> IRNode:
    """Materialise the UK statute as of ``as_of`` by pure source replay."""
    from lawvm.uk_legislation import uk_amendment_replay as uk_replay_module

    state = bundle.result
    assert isinstance(state, _UKTransitionGraphReplayState)
    # Only ops with a RESOLVED effective date are placed on the timeline. The
    # bundle carries a typed source-pathology for every withheld undated op;
    # including one here would mis-place an undated amendment at every date
    # (e.g. an undated whole-schedule text_repeal would flatten the structured
    # schedule from date 0 onward).
    ops_in_force = [op for op in state.ops if (eff := _op_effective(op)) and eff <= as_of]
    pipeline = uk_replay_module.UKReplayPipeline(_REPO_ROOT)
    replayed = pipeline.apply_ops(
        state.base_ir,
        ops_in_force,
        eid_map=None,
        text_map=None,
        allow_oracle_alignment=False,
    )
    return _statute_root_node(replayed)
