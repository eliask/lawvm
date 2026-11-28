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
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lawvm.core.timeline_results import TimelineCompilationResult

from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.semantic_types import StructuralAction, is_text_patch_replace
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.substrate.transition_graph_replay import ReplayBundle, ReplayMaterializationCache
from lawvm.substrate.transition_graph_export_profile import TransitionGraphExportProfile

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
# These statutes' text history is table geometry or schedule-list recovery.
# Neither is a core PIT bind, so the whole materialization stays on the UK fold.
_UK_TRANSITION_GRAPH_CORE_EXCLUDED_STATUTE_IDS = frozenset({
    "ukpga/1970/9",
    "ukpga/2008/17",
})
_UK_CORE_TEXT_HISTORY_BIND_FAILURE_KINDS = frozenset({
    "missing_replace_payload",
    "missing_replace_target",
    "unsupported_text_action",
    "missing_operation_date",
    "temporal_event_not_matched",
    "commencement_op_without_temporal_authorization",
    "skipped_contingent_unresolved",
    "unsupported_facet_target",
})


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
    return IRNode(kind=statute.body.kind, label=None, text=statute.body.text, children=children)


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


def _uk_executor_only_note(op: LegalOperation) -> bool:
    """Table geometry and schedule-list recovery stay on the UK fold."""
    from lawvm.uk_legislation.provenance_notes import (
        NOTE_HISTORICAL_TABLE_REPLACE_SELECTOR,
        NOTE_SCHEDULE_LIST_ENTRY_REPEAL_SELECTOR,
        NOTE_SCHEDULE_LIST_ENTRY_REPLACE_SELECTOR,
        NOTE_SCHEDULE_LIST_ENTRY_SELECTOR,
        NOTE_SCHEDULE_LIST_ENTRY_TABLE_ROWS_SELECTOR,
        NOTE_SCHEDULE_TABLE_END_ROWS_SELECTOR,
        NOTE_TABLE_CELL_CHILD_LIST_INSERT_SELECTOR,
        NOTE_TABLE_CELL_SELECTOR,
        NOTE_TABLE_COLUMN_INSERT_SELECTOR,
        NOTE_TABLE_ROW_INSERT_SELECTOR,
        NOTE_TABLE_ROW_REPLACE_SELECTOR,
    )

    prefixes = (
        NOTE_HISTORICAL_TABLE_REPLACE_SELECTOR,
        NOTE_SCHEDULE_LIST_ENTRY_REPEAL_SELECTOR,
        NOTE_SCHEDULE_LIST_ENTRY_REPLACE_SELECTOR,
        NOTE_SCHEDULE_LIST_ENTRY_SELECTOR,
        NOTE_SCHEDULE_LIST_ENTRY_TABLE_ROWS_SELECTOR,
        NOTE_SCHEDULE_TABLE_END_ROWS_SELECTOR,
        NOTE_TABLE_CELL_CHILD_LIST_INSERT_SELECTOR,
        NOTE_TABLE_CELL_SELECTOR,
        NOTE_TABLE_COLUMN_INSERT_SELECTOR,
        NOTE_TABLE_ROW_INSERT_SELECTOR,
        NOTE_TABLE_ROW_REPLACE_SELECTOR,
    )
    return any(str(note).startswith(prefixes) for note in op.provenance_tags)


def _payload_has_table_selector(op: LegalOperation) -> bool:
    pending: list[IRNode] = []
    if op.payload is not None:
        pending.append(op.payload)
    while pending:
        node = pending.pop()
        if "table_cell_selector" in node.attrs or "table_selector" in node.attrs:
            return True
        pending.extend(node.children)
    return False


def _labelled_transition_target(op: LegalOperation) -> bool:
    if op.target.special is not None or not op.target.path:
        return False
    return bool(op.target.path[-1][1])


def _core_text_history_candidate(op: LegalOperation) -> bool:
    if not _labelled_transition_target(op):
        return False
    if op.action is StructuralAction.TEXT_PATCH:
        return True
    return op.action in {StructuralAction.REPLACE, StructuralAction.REPEAL}


def _core_text_history_can_bind(op: LegalOperation) -> bool:
    """Core writes a payload or a repeal only when the temporal event can match."""
    if not op.group_id or not _op_effective(op):
        return False
    if op.action is StructuralAction.REPEAL:
        return True
    if op.action is StructuralAction.REPLACE:
        return op.payload is not None
    return is_text_patch_replace(op) and op.payload is not None


def _seeded_transition_addresses(
    statute: IRStatute,
) -> tuple[set[LegalAddress], set[tuple[object, ...]]]:
    from lawvm.core.timeline_addresses import _iter_statute_nodes_with_address

    exact: set[LegalAddress] = set()
    paths: set[tuple[object, ...]] = set()
    for address, _node in _iter_statute_nodes_with_address(statute):
        exact.add(address)
        paths.add((address.path, address.root, address.special))
    return exact, paths


def _transition_graph_statute_ids(bundle: ReplayBundle, base: IRStatute) -> frozenset[str]:
    return frozenset(
        statute_id
        for statute_id in (base.statute_id, bundle.statute_id, bundle.engine_id)
        if statute_id
    )


def _partition_uk_transition_graph_ops(
    bundle: ReplayBundle,
    base: IRStatute,
    ops: list[LegalOperation],
) -> tuple[tuple[LegalOperation, ...], tuple[LegalOperation, ...]]:
    """Split in-force ops into core text history and the UK fold.

    A labelled text patch, repeal, or replace whose target is already seeded
    binds through ``compile_timelines_ex``. A candidate whose target is absent
    would land only by eId synthesis or recovery-as-insert, so it is withheld
    from both lanes. Table selectors, schedule-list recovery, and the excluded
    statutes stay on the UK fold.
    """
    if _transition_graph_statute_ids(bundle, base) & _UK_TRANSITION_GRAPH_CORE_EXCLUDED_STATUTE_IDS:
        return (), tuple(ops)
    exact, paths = _seeded_transition_addresses(base)
    core: list[LegalOperation] = []
    executor: list[LegalOperation] = []
    for op in ops:
        if (
            not _core_text_history_candidate(op)
            or _uk_executor_only_note(op)
            or _payload_has_table_selector(op)
        ):
            executor.append(op)
            continue
        if op.target in exact and _core_text_history_can_bind(op):
            core.append(op)
            continue
        path_key = (op.target.path, op.target.root, op.target.special)
        if path_key not in paths:
            continue
        executor.append(op)
    return tuple(core), tuple(executor)


def _core_text_history_bound(
    compiled: "TimelineCompilationResult",
    ops: tuple[LegalOperation, ...],
) -> bool:
    from lawvm.core.timeline_results import TimelineCompilationResult

    if type(compiled) is not TimelineCompilationResult:
        raise TypeError("UK text-history compile did not return TimelineCompilationResult")
    if any(issue.kind in _UK_CORE_TEXT_HISTORY_BIND_FAILURE_KINDS for issue in compiled.issues):
        return False
    for op in ops:
        timeline = compiled.timelines.get(op.target)
        if timeline is None:
            return False
        effective = _op_effective(op)
        matched = tuple(
            version for version in timeline.versions if version.effective == effective
        )
        if len(matched) != 1:
            return False
        content = matched[0].content
        if op.action is StructuralAction.REPEAL:
            if content is not None:
                return False
        elif content != op.payload:
            return False
    return True


def _materialize_uk_core_text_history(
    state: _UKTransitionGraphReplayState,
    ops: tuple[LegalOperation, ...],
    as_of: str,
) -> IRStatute:
    """Materialise bound text history through the core PIT, or refuse the fold."""
    from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex
    from lawvm.uk_legislation.witness_builders import _uk_temporal_events_from_ops

    temporal_events = _uk_temporal_events_from_ops(
        ops,
        target_statute=state.base_ir.statute_id,
    )
    compiled = compile_timelines_ex(
        state.base_ir,
        list(ops),
        base_date=state.enacted_date,
        temporal_events=temporal_events,
    )
    if not _core_text_history_bound(compiled, ops):
        kinds = tuple(issue.kind for issue in compiled.issues)
        raise ValueError(
            "UK text-history ops did not bind on the core timeline "
            f"(issues={kinds!r}); refusing to present the UK fold as core history"
        )
    pit = materialize_pit_ex(
        dict(compiled.timelines),
        as_of,
        base=state.base_ir,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    if pit.materialization_status != "materialized":
        raise ValueError(
            "UK text-history core PIT did not materialize "
            f"(status={pit.materialization_status!r}); refusing to present the UK fold as core history"
        )
    return pit.statute


def materialize_uk_transition_graph_tree(
    bundle: ReplayBundle,
    as_of: str,
    _materialization_cache: ReplayMaterializationCache,
) -> IRNode:
    """Materialise the UK statute as of ``as_of`` by pure source replay.

    UK replay keeps no rematerialization acceleration; the cache is unused.
    """
    from lawvm.uk_legislation import uk_amendment_replay as uk_replay_module

    state = bundle.result
    assert isinstance(state, _UKTransitionGraphReplayState)
    # Only ops with a RESOLVED effective date are placed on the timeline. The
    # bundle carries a typed source-pathology for every withheld undated op;
    # including one here would mis-place an undated amendment at every date
    # (e.g. an undated whole-schedule text_repeal would flatten the structured
    # schedule from date 0 onward).
    ops_in_force = [op for op in state.ops if (eff := _op_effective(op)) and eff <= as_of]
    core_ops, executor_ops = _partition_uk_transition_graph_ops(
        bundle,
        state.base_ir,
        ops_in_force,
    )
    statute = state.base_ir
    if core_ops:
        statute = _materialize_uk_core_text_history(state, core_ops, as_of)
    if executor_ops or not core_ops:
        pipeline = uk_replay_module.UKReplayPipeline(_REPO_ROOT)
        statute = pipeline.apply_ops(
            statute,
            list(executor_ops),
            eid_map=None,
            text_map=None,
            allow_oracle_alignment=False,
        )
    return _statute_root_node(statute)
