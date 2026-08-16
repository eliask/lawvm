"""``lawvm.tools.fi_scope_confidence_gap_census`` — LS-05 producer map (T4a/T4b).

READ-ONLY offline census over the ``APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP``
finding (LS-05, emitted by :mod:`lawvm.finland.apply_op_closure_sweeps`). Each
gap is a state-mutating op that landed with no typed ``ScopeConfidence`` witness
(``resolved_scope_confidence is None``); the finding now carries the additive
typed provenance (producer family / frontend path / scope source, plus op_type)
this census groups on.

The T4a census remains available as a pure deterministic partition. T4b adds
an actionable producer map over the same finding ledger: evidence rows reconstruct
the pre-fix population alongside the remaining owner/reason-typed residuals. The
report never changes which ops are found or how replay resolves a target; it never
fabricates default confidence and never mints authority.

**Census ≠ coverage (fail-loud honesty, T4a).** The gap population is a census
over the statutes that *actually compiled*, NOT over the statutes *requested*. A
statute whose compilation raises is NOT silently dropped and does NOT let the run
report success: it becomes a typed :class:`StatuteCompileFailure` in the census's
``failed`` partition, the surveyed universe is split into explicit typed
``attempted`` / ``succeeded`` / ``failed`` partitions inside the JSON payload, and
the gap counts are declared to cover the ``succeeded`` subset only. The CLI exits
non-zero (partial coverage) when any requested statute failed, so a partial survey
can never be consumed as a complete one.

Groupings (all deterministic, sorted):

* by **producer_family** — which producer minted the gap op (recovered:<surface>
  / parsed:<rule> / grammar_no_recovery);
* by **op_type** — the op's resolved action family;
* by **target_unit_kind** — the target's structural kind (section/chapter/part/…);
* by **source_statute** — the compiled statute the gap landed in;
* by **frontend_path** — the fine lowering path within the producer family;
* the **top-20 recurrence shapes** — the most frequent
  (producer_family, op_type, target_unit_kind, frontend_path, scope_source)
  tuples across the population.

The census builder (:func:`build_census`) is a PURE function of a typed row
sequence, so a caller (or the determinism test) can rebuild it byte-for-byte from
the same rows. The corpus collector (:func:`collect_scope_gap_rows`) is the only
part that drives replay; it lazily imports the FI facade so importing this module
stays cheap.

Run::

    LAWVM_CANONICAL_DATA_ROOT=/path/to/LawVM \\
        uv run python -m lawvm.tools.fi_scope_confidence_gap_census \\
        --statute 1990/1295 --statute 2009/953 --out /tmp/scope_gap_census.json
For a reproducible corpus sweep, pass the corpus explicitly and opt into a
bounded worker pool (the default remains the small sequential probe)::

    uv run python -m lawvm.tools.fi_scope_confidence_gap_census --corpus \
        data/finland/bench_corpus.csv --workers 4 \
        --out /tmp/scope_gap_census.full.json
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from multiprocessing.context import BaseContext
from pathlib import Path
from typing import Any, Literal, cast, get_args

from lawvm.core.phase_result import Finding, phase_detail_mapping_or_none
from lawvm.finland.apply_op_closure_sweeps import (
    SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE,
    SCOPE_CONFIDENCE_SELECTED_FIX_PATHS,
    SCOPE_CONFIDENCE_SELECTED_FIX_FAMILIES,
    SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
)
from lawvm.tools.corpus_io import CorpusSource, load_statute_ids

# The FI facade replay-mode vocabulary (mirrors compile_fi_facade's Literal). A
# census is a legal-PIT read by default.
FiReplayMode = Literal["official_consolidation", "legal_pit"]
_FI_REPLAY_MODES: tuple[FiReplayMode, ...] = get_args(FiReplayMode)

# Default fixed sample — the same tiny FI slice the coverage/provenance surveys
# use, so the census describes a comparable corpus cut when no --statute is given.
DEFAULT_SAMPLE_STATUTES: tuple[str, ...] = ("1990/1295", "2009/953", "2015/1480")

# How many recurrence shapes the census surfaces (sol §C: "top-20 recurrence
# shapes").
TOP_SHAPE_LIMIT = 20


def _scope_census_worker_context() -> BaseContext | None:
    """Use inherited workers where available instead of Python 3.14 forkserver.

    The census workers only read the archive and compile independent statutes.
    On constrained runners forkserver cannot bind its helper socket, while fork
    gives the same bounded, deterministic worker semantics without that extra
    resource.  Platforms without fork retain the executor's portable default.
    """

    if "fork" not in mp.get_all_start_methods():
        return None
    return mp.get_context("fork")


@dataclass(frozen=True, slots=True)
class ScopeGapRow:
    """One LS-05 scope-confidence gap observation, projected for the census.

    A typed projection of the finding detail (§1.9 typed carrier over a dict):
    every census dimension is an explicit field, so the grouping never re-reads a
    stringly detail bag positionally.
    """

    source_statute: str
    op_id: str
    op_type: str
    target_unit_kind: str
    target_norm: str
    producer_family: str
    frontend_path: str
    scope_source: str

    @classmethod
    def from_finding(cls, finding: Finding) -> "ScopeGapRow":
        detail = finding.detail
        return cls(
            source_statute=str(finding.source_statute or ""),
            op_id=_detail_str(detail, "op_id"),
            op_type=_detail_str(detail, "op_type"),
            target_unit_kind=_detail_str(detail, "target_unit_kind"),
            target_norm=_detail_str(detail, "target_norm"),
            producer_family=_detail_str(detail, "producer_family"),
            frontend_path=_detail_str(detail, "frontend_path"),
            scope_source=_detail_str(detail, "scope_source"),
        )

    @property
    def recurrence_shape(self) -> "RecurrenceShape":
        return RecurrenceShape(
            producer_family=self.producer_family,
            op_type=self.op_type,
            target_unit_kind=self.target_unit_kind,
            frontend_path=self.frontend_path,
            scope_source=self.scope_source,
        )


@dataclass(frozen=True, slots=True, order=True)
class RecurrenceShape:
    """A recurring scope-gap shape — the census's top-N recurrence key.

    ``order=True`` (fields declared most-significant first) gives a total,
    deterministic tie-break when two shapes have the same count.
    """

    producer_family: str
    op_type: str
    target_unit_kind: str
    frontend_path: str
    scope_source: str

    def as_jsonable(self) -> dict[str, str]:
        return {
            "producer_family": self.producer_family,
            "op_type": self.op_type,
            "target_unit_kind": self.target_unit_kind,
            "frontend_path": self.frontend_path,
            "scope_source": self.scope_source,
        }


@dataclass(frozen=True, slots=True, order=True)
class StatuteCompileFailure:
    """A typed record that one requested statute FAILED to compile/process.

    The census records the failure as a first-class, JSON-visible fact instead of
    swallowing the exception to a stringly side-channel: a failed statute is
    surfaced in the ``failed`` partition, never counted toward the surveyed
    (``succeeded``) universe, and never allowed to make a partial run look complete.

    ``order=True`` (statute id first) gives a deterministic sort for byte-stable
    output.
    """

    statute_id: str
    error_type: str
    message: str

    @classmethod
    def from_exception(cls, statute_id: str, exc: BaseException) -> "StatuteCompileFailure":
        return cls(
            statute_id=statute_id,
            error_type=type(exc).__name__,
            message=str(exc),
        )

    def as_jsonable(self) -> dict[str, str]:
        return {
            "statute_id": self.statute_id,
            "error_type": self.error_type,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class ScopeGapCensus:
    """Deterministic census of the LS-05 scope-confidence gap population.

    The surveyed universe is split into three typed partitions so the census can
    never be read as coverage of the requested slice:

    * ``attempted_statutes`` — every statute the run was ASKED to survey;
    * ``succeeded_statutes`` — the subset that compiled; the gap counts below cover
      THIS subset only (``gap_population_scope == "succeeded_only"``);
    * ``failed_statutes`` — typed :class:`StatuteCompileFailure` records for
      statutes that did not compile (surfaced, not hidden).

    ``is_complete`` is true iff ``failed_statutes`` is empty. When it is false the
    gap census is a partial survey and the CLI signals that with a non-zero exit.
    """

    finding_code: str
    total_gaps: int
    attempted_statutes: tuple[str, ...]
    succeeded_statutes: tuple[str, ...]
    failed_statutes: tuple[StatuteCompileFailure, ...]
    by_producer_family: tuple[tuple[str, int], ...]
    by_op_type: tuple[tuple[str, int], ...]
    by_target_unit_kind: tuple[tuple[str, int], ...]
    by_source_statute: tuple[tuple[str, int], ...]
    by_frontend_path: tuple[tuple[str, int], ...]
    top_recurrence_shapes: tuple[tuple[RecurrenceShape, int], ...]

    # The gap counts in this census cover the SUCCEEDED subset only; a failed
    # statute contributes zero gaps and is surfaced separately. This literal is
    # emitted into the payload so a downstream consumer reads the scope explicitly.
    gap_population_scope: str = "succeeded_only"

    @property
    def is_complete(self) -> bool:
        """True iff every attempted statute compiled (no failed partition)."""
        return not self.failed_statutes

    def as_jsonable(self) -> dict[str, Any]:
        return {
            "finding_code": self.finding_code,
            "total_gaps": self.total_gaps,
            "gap_population_scope": self.gap_population_scope,
            "coverage": {
                "is_complete": self.is_complete,
                "attempted_count": len(self.attempted_statutes),
                "succeeded_count": len(self.succeeded_statutes),
                "failed_count": len(self.failed_statutes),
                "attempted": list(self.attempted_statutes),
                "succeeded": list(self.succeeded_statutes),
                "failed": [f.as_jsonable() for f in self.failed_statutes],
            },
            "by_producer_family": [list(row) for row in self.by_producer_family],
            "by_op_type": [list(row) for row in self.by_op_type],
            "by_target_unit_kind": [list(row) for row in self.by_target_unit_kind],
            "by_source_statute": [list(row) for row in self.by_source_statute],
            "by_frontend_path": [list(row) for row in self.by_frontend_path],
            "top_recurrence_shapes": [
                {"shape": shape.as_jsonable(), "count": count}
                for shape, count in self.top_recurrence_shapes
            ],
        }

    def to_json(self) -> str:
        return json.dumps(self.as_jsonable(), indent=2, sort_keys=True)


def _detail_str(detail: Mapping[str, Any], key: str) -> str:
    value = detail.get(key)
    return str(value) if value is not None else ""


def _ranked(counter: Counter[str]) -> tuple[tuple[str, int], ...]:
    """Return ``(key, count)`` rows sorted by descending count then key.

    A total deterministic order (count DESC, key ASC) so the census output is
    byte-stable across runs regardless of insertion order.
    """
    return tuple(sorted(counter.items(), key=lambda kv: (-kv[1], kv[0])))


def build_census(
    rows: Sequence[ScopeGapRow],
    *,
    attempted: Sequence[str] | None = None,
    failed: Sequence[StatuteCompileFailure] = (),
) -> ScopeGapCensus:
    """Group the gap rows into a deterministic census (PURE, no replay).

    ``rows`` MUST be the gaps of the SUCCEEDED statutes only — the gap counts this
    census reports are declared to cover the ``succeeded`` subset (a failed statute
    contributes zero rows here and is instead recorded in ``failed``).

    ``attempted`` records the full requested universe (so a statute that produced
    zero gaps is still visible); it defaults to the distinct source statutes in
    ``rows`` unioned with the failed statute ids. ``failed`` carries the typed
    per-statute compile failures. The ``succeeded`` partition is derived as
    ``attempted`` minus the failed statute ids so the three partitions are always a
    consistent split of the requested universe.
    """
    producer = Counter[str]()
    op_type = Counter[str]()
    unit_kind = Counter[str]()
    statute = Counter[str]()
    frontend_path = Counter[str]()
    shapes = Counter[RecurrenceShape]()
    for row in rows:
        producer[row.producer_family] += 1
        op_type[row.op_type] += 1
        unit_kind[row.target_unit_kind] += 1
        statute[row.source_statute] += 1
        frontend_path[row.frontend_path] += 1
        shapes[row.recurrence_shape] += 1

    failed_sorted = tuple(sorted(failed))
    failed_ids = {f.statute_id for f in failed_sorted}
    row_statutes = {row.source_statute for row in rows}
    if attempted is not None:
        attempted_set = set(attempted)
    else:
        attempted_set = row_statutes | failed_ids
    attempted_sorted = tuple(sorted(attempted_set))
    succeeded_sorted = tuple(sorted(attempted_set - failed_ids))

    top_shapes = tuple(
        sorted(shapes.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_SHAPE_LIMIT]
    )
    return ScopeGapCensus(
        finding_code=SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
        total_gaps=len(rows),
        attempted_statutes=attempted_sorted,
        succeeded_statutes=succeeded_sorted,
        failed_statutes=failed_sorted,
        by_producer_family=_ranked(producer),
        by_op_type=_ranked(op_type),
        by_target_unit_kind=_ranked(unit_kind),
        by_source_statute=_ranked(statute),
        by_frontend_path=_ranked(frontend_path),
        top_recurrence_shapes=top_shapes,
    )


def scope_gap_rows_from_findings(
    findings: Iterable[Finding],
    *,
    source_statute: str | None = None,
) -> tuple[ScopeGapRow, ...]:
    """Project the LS-05 findings in a ledger into typed census rows.

    Only the ``APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP`` findings are kept.
    ``source_statute`` overrides the finding's own statute id when a caller
    compiles per-statute and wants the survey key it drove the compile with.
    """
    rows: list[ScopeGapRow] = []
    for finding in findings:
        if finding.kind != SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE:
            continue
        row = ScopeGapRow.from_finding(finding)
        if source_statute is not None:
            row = ScopeGapRow(
                source_statute=source_statute,
                op_id=row.op_id,
                op_type=row.op_type,
                target_unit_kind=row.target_unit_kind,
                target_norm=row.target_norm,
                producer_family=row.producer_family,
                frontend_path=row.frontend_path,
                scope_source=row.scope_source,
            )
        rows.append(row)
    return tuple(rows)


def collect_scope_gap_rows(
    statute_ids: Sequence[str],
    *,
    replay_mode: FiReplayMode = "legal_pit",
) -> tuple[tuple[ScopeGapRow, ...], tuple[StatuteCompileFailure, ...]]:
    """Compile each FI statute and collect its LS-05 scope-gap rows (drives replay).

    Returns ``(rows, failures)``. A per-statute compile failure is NOT swallowed to
    success: it is turned into a typed :class:`StatuteCompileFailure` (a
    production-visible fact the census carries in its ``failed`` partition) and that
    statute contributes NO rows, so the gap counts stay honestly scoped to the
    statutes that actually compiled. The survey continues across the remaining
    statutes rather than aborting the whole run, but the failure is surfaced — the
    caller (CLI) signals partial coverage. The FI facade import is deferred so
    importing this module is cheap (no corpus, no heavy frontend import at load).
    """
    from lawvm.finland._compile import compile_fi_facade

    rows: list[ScopeGapRow] = []
    failures: list[StatuteCompileFailure] = []
    for statute_id in statute_ids:
        try:
            facade = compile_fi_facade(statute_id, replay_mode=replay_mode)
        except Exception as exc:  # noqa: BLE001 — recorded as a typed StatuteCompileFailure below (fail-loud: surfaced, not swallowed)
            failures.append(StatuteCompileFailure.from_exception(statute_id, exc))
            continue
        rows.extend(
            scope_gap_rows_from_findings(
                facade.finding_ledger, source_statute=statute_id
            )
        )
    return tuple(rows), tuple(failures)


def census_for_statutes(
    statute_ids: Sequence[str],
    *,
    replay_mode: FiReplayMode = "legal_pit",
) -> ScopeGapCensus:
    """Collect + build the census for a set of FI statutes (drives replay).

    The requested ``statute_ids`` are the ``attempted`` universe; any that fail to
    compile land in the census's typed ``failed`` partition (not silently dropped).
    """
    rows, failures = collect_scope_gap_rows(statute_ids, replay_mode=replay_mode)
    return build_census(rows, attempted=statute_ids, failed=failures)


ScopeConfidenceDisposition = Literal["evidence", "residual"]
SCOPE_CONFIDENCE_PRODUCER_MAP_SCHEMA = "fi.scope_confidence_producer_map.v2"


@dataclass(frozen=True, slots=True)
class ScopeConfidenceProducerRow:
    """One would-have-been LS-05 gap, after the T4b evidence/residual split."""

    disposition: ScopeConfidenceDisposition
    source_statute: str
    compiled_statute: str
    op_id: str
    op_type: str
    target_unit_kind: str
    target_norm: str
    producer_family: str
    frontend_path: str
    scope_source: str
    owner: str
    reason_code: str
    evidence_kind: str = ""
    rung_id: str = ""
    # Evidence-only structural explanation for a residual whose controlling
    # policy reason is producer-family selection.  This is intentionally kept
    # separate from ``reason_code``: the latter is the admission policy owner,
    # while this field records the next blocker a future promotion review would
    # have to clear.  It never grants replay authority.
    deferred_reason_code: str = ""

    @classmethod
    def from_finding(cls, finding: Finding) -> "ScopeConfidenceProducerRow":
        if finding.kind == SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE:
            disposition: ScopeConfidenceDisposition = "evidence"
            nested = finding.detail.get("scope_evidence")
        elif finding.kind == SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE:
            disposition = "residual"
            nested = finding.detail.get("scope_residual")
        else:
            raise ValueError(
                "ScopeConfidenceProducerRow requires a scope-confidence "
                f"evidence/gap finding, got {finding.kind!r}"
            )
        typed_nested = phase_detail_mapping_or_none(
            nested,
            field_name="scope_evidence" if disposition == "evidence" else "scope_residual",
        )
        if typed_nested is None:
            typed_nested = cast(Mapping[str, Any], {})
        return cls(
            disposition=disposition,
            source_statute=str(finding.source_statute or ""),
            compiled_statute="",
            op_id=_detail_str(finding.detail, "op_id"),
            op_type=_detail_str(finding.detail, "op_type"),
            target_unit_kind=_detail_str(finding.detail, "target_unit_kind"),
            target_norm=_detail_str(finding.detail, "target_norm"),
            producer_family=_detail_str(finding.detail, "producer_family"),
            frontend_path=_detail_str(finding.detail, "frontend_path"),
            scope_source=_detail_str(finding.detail, "scope_source"),
            owner=_detail_str(typed_nested, "owner"),
            reason_code=_detail_str(typed_nested, "reason_code"),
            evidence_kind=_detail_str(typed_nested, "evidence_kind"),
            rung_id=_detail_str(typed_nested, "rung_id"),
            deferred_reason_code=_detail_str(
                typed_nested, "deferred_reason_code"
            ),
        )

    @property
    def recurrence_shape(self) -> RecurrenceShape:
        return RecurrenceShape(
            producer_family=self.producer_family,
            op_type=self.op_type,
            target_unit_kind=self.target_unit_kind,
            frontend_path=self.frontend_path,
            scope_source=self.scope_source,
        )

    def as_gap_row(self) -> ScopeGapRow:
        if self.disposition != "residual":
            raise ValueError("only residual producer rows are remaining scope gaps")
        return ScopeGapRow(
            source_statute=self.source_statute,
            op_id=self.op_id,
            op_type=self.op_type,
            target_unit_kind=self.target_unit_kind,
            target_norm=self.target_norm,
            producer_family=self.producer_family,
            frontend_path=self.frontend_path,
            scope_source=self.scope_source,
        )


@dataclass(frozen=True, slots=True)
class ScopeConfidenceWorkerRequest:
    """One independently compilable statute in an explicit scope census."""

    statute_id: str
    replay_mode: FiReplayMode

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str or not self.statute_id.strip():
            raise ValueError("scope census worker statute_id must be non-empty")
        if self.replay_mode not in _FI_REPLAY_MODES:
            raise ValueError(
                f"unsupported FI scope census replay mode: {self.replay_mode!r}"
            )


@dataclass(frozen=True, slots=True)
class ScopeConfidenceWorkerResult:
    """Typed, deterministic result from one scope-census worker."""

    statute_id: str
    rows: tuple[ScopeConfidenceProducerRow, ...] = ()
    failure: StatuteCompileFailure | None = None

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str or not self.statute_id.strip():
            raise ValueError("scope census worker result statute_id must be non-empty")
        if type(self.rows) is not tuple or not all(
            type(row) is ScopeConfidenceProducerRow for row in self.rows
        ):
            raise TypeError("scope census worker rows must be typed producer rows")
        if self.failure is not None:
            if type(self.failure) is not StatuteCompileFailure:
                raise TypeError("scope census worker failure must be typed")
            if self.failure.statute_id != self.statute_id:
                raise ValueError("scope census failure statute does not match result")
            if self.rows:
                raise ValueError("failed scope census worker cannot return producer rows")


def _collect_scope_confidence_for_one(
    request: ScopeConfidenceWorkerRequest,
) -> ScopeConfidenceWorkerResult:
    """Compile one statute; preserve a typed failure instead of dropping it."""

    from lawvm.finland._compile import compile_fi_facade

    try:
        facade = compile_fi_facade(request.statute_id, replay_mode=request.replay_mode)
    except Exception as exc:  # noqa: BLE001 - typed failure partition below
        return ScopeConfidenceWorkerResult(
            statute_id=request.statute_id,
            failure=StatuteCompileFailure.from_exception(request.statute_id, exc),
        )
    return ScopeConfidenceWorkerResult(
        statute_id=request.statute_id,
        rows=scope_confidence_producer_rows_from_findings(
            facade.finding_ledger,
            source_statute=request.statute_id,
        ),
    )


@dataclass(frozen=True, slots=True, order=True)
class ProducerFamilyDelta:
    """Before/evidence/remaining account for one producer family."""

    producer_family: str
    before_fix_count: int
    evidence_count: int
    remaining_gap_count: int

    @property
    def drop_count(self) -> int:
        return self.before_fix_count - self.remaining_gap_count

    def as_jsonable(self) -> dict[str, object]:
        return {
            "producer_family": self.producer_family,
            "before_fix_count": self.before_fix_count,
            "evidence_count": self.evidence_count,
            "remaining_gap_count": self.remaining_gap_count,
            "drop_count": self.drop_count,
        }


@dataclass(frozen=True, slots=True)
class ScopeConfidenceProducerMap:
    """Deterministic T4b map of the pre-fix population and remaining residuals."""

    selected_fix_families: tuple[str, ...]
    selected_fix_paths: tuple[str, ...]
    total_before_fix: int
    evidence_count: int
    remaining_gap_count: int
    by_producer_family_before_fix: tuple[tuple[str, int], ...]
    by_producer_family_evidence: tuple[tuple[str, int], ...]
    by_producer_family_remaining: tuple[tuple[str, int], ...]
    by_op_type_before_fix: tuple[tuple[str, int], ...]
    by_target_unit_kind_before_fix: tuple[tuple[str, int], ...]
    by_source_statute_before_fix: tuple[tuple[str, int], ...]
    by_compiled_statute_before_fix: tuple[tuple[str, int], ...]
    by_frontend_path_before_fix: tuple[tuple[str, int], ...]
    by_residual_owner: tuple[tuple[str, int], ...]
    by_residual_reason: tuple[tuple[str, int], ...]
    by_residual_deferred_reason: tuple[tuple[str, int], ...]
    by_evidence_reason: tuple[tuple[str, int], ...]
    top_recurrence_shapes_before_fix: tuple[tuple[RecurrenceShape, int], ...]
    family_deltas: tuple[ProducerFamilyDelta, ...]
    remaining_gaps: ScopeGapCensus
    schema: str = SCOPE_CONFIDENCE_PRODUCER_MAP_SCHEMA

    @property
    def is_complete(self) -> bool:
        return self.remaining_gaps.is_complete

    @property
    def attempted_statutes(self) -> tuple[str, ...]:
        return self.remaining_gaps.attempted_statutes

    @property
    def succeeded_statutes(self) -> tuple[str, ...]:
        return self.remaining_gaps.succeeded_statutes

    @property
    def failed_statutes(self) -> tuple[StatuteCompileFailure, ...]:
        return self.remaining_gaps.failed_statutes

    def selected_family_deltas(self) -> tuple[ProducerFamilyDelta, ...]:
        selected = set(self.selected_fix_families)
        return tuple(
            row for row in self.family_deltas if row.producer_family in selected
        )

    def as_jsonable(self) -> dict[str, Any]:
        selected = self.selected_family_deltas()
        return {
            "schema": self.schema,
            "finding_codes": {
                "evidence": SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE,
                "remaining_gap": SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
            },
            "selected_fix_families": list(self.selected_fix_families),
            "selected_fix_paths": list(self.selected_fix_paths),
            "population": {
                "before_fix_count": self.total_before_fix,
                "evidence_count": self.evidence_count,
                "remaining_gap_count": self.remaining_gap_count,
                "drop_count": self.total_before_fix - self.remaining_gap_count,
            },
            "selected_family_deltas": [row.as_jsonable() for row in selected],
            "by_producer_family_before_fix": [list(row) for row in self.by_producer_family_before_fix],
            "by_producer_family_evidence": [list(row) for row in self.by_producer_family_evidence],
            "by_producer_family_remaining": [list(row) for row in self.by_producer_family_remaining],
            "by_op_type_before_fix": [list(row) for row in self.by_op_type_before_fix],
            "by_target_unit_kind_before_fix": [list(row) for row in self.by_target_unit_kind_before_fix],
            "by_source_statute_before_fix": [list(row) for row in self.by_source_statute_before_fix],
            "by_compiled_statute_before_fix": [list(row) for row in self.by_compiled_statute_before_fix],
            "by_frontend_path_before_fix": [list(row) for row in self.by_frontend_path_before_fix],
            "by_residual_owner": [list(row) for row in self.by_residual_owner],
            "by_residual_reason": [list(row) for row in self.by_residual_reason],
            "by_residual_deferred_reason": [
                list(row) for row in self.by_residual_deferred_reason
            ],
            "by_evidence_reason": [list(row) for row in self.by_evidence_reason],
            "top_recurrence_shapes_before_fix": [
                {"shape": shape.as_jsonable(), "count": count}
                for shape, count in self.top_recurrence_shapes_before_fix
            ],
            "family_deltas": [row.as_jsonable() for row in self.family_deltas],
            "remaining_gaps": self.remaining_gaps.as_jsonable(),
        }

    def to_json(self) -> str:
        return json.dumps(self.as_jsonable(), indent=2, sort_keys=True)


def build_producer_map(
    rows: Sequence[ScopeConfidenceProducerRow],
    *,
    attempted: Sequence[str] | None = None,
    failed: Sequence[StatuteCompileFailure] = (),
) -> ScopeConfidenceProducerMap:
    """Build a byte-stable before/evidence/residual producer map.

    Evidence rows are precisely the operations that would have emitted the LS-05
    gap before T4b. Therefore before_fix is reconstructed without historical replay
    by counting evidence + remaining residual rows from the same run.
    """

    before_family = Counter[str]()
    evidence_family = Counter[str]()
    remaining_family = Counter[str]()
    op_type = Counter[str]()
    target_kind = Counter[str]()
    statute = Counter[str]()
    compiled_statute = Counter[str]()
    frontend = Counter[str]()
    residual_owner = Counter[str]()
    residual_reason = Counter[str]()
    residual_deferred_reason = Counter[str]()
    evidence_reason = Counter[str]()
    shapes = Counter[RecurrenceShape]()
    gap_rows: list[ScopeGapRow] = []

    for row in rows:
        before_family[row.producer_family] += 1
        op_type[row.op_type] += 1
        target_kind[row.target_unit_kind] += 1
        statute[row.source_statute] += 1
        if row.compiled_statute:
            compiled_statute[row.compiled_statute] += 1
        frontend[row.frontend_path] += 1
        shapes[row.recurrence_shape] += 1
        if row.disposition == "evidence":
            evidence_family[row.producer_family] += 1
            evidence_reason[row.reason_code] += 1
        else:
            remaining_family[row.producer_family] += 1
            residual_owner[row.owner] += 1
            residual_reason[row.reason_code] += 1
            residual_deferred_reason[row.deferred_reason_code] += 1
            gap_rows.append(row.as_gap_row())

    remaining = build_census(gap_rows, attempted=attempted, failed=failed)
    all_families = set(before_family) | set(evidence_family) | set(remaining_family)
    deltas = tuple(
        sorted(
            (
                ProducerFamilyDelta(
                    producer_family=family,
                    before_fix_count=before_family[family],
                    evidence_count=evidence_family[family],
                    remaining_gap_count=remaining_family[family],
                )
                for family in all_families
            ),
            key=lambda row: (-row.before_fix_count, row.producer_family),
        )
    )
    top_shapes = tuple(
        sorted(shapes.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_SHAPE_LIMIT]
    )
    return ScopeConfidenceProducerMap(
        selected_fix_families=tuple(sorted(SCOPE_CONFIDENCE_SELECTED_FIX_FAMILIES)),
        selected_fix_paths=tuple(sorted(SCOPE_CONFIDENCE_SELECTED_FIX_PATHS)),
        total_before_fix=len(rows),
        evidence_count=sum(evidence_family.values()),
        remaining_gap_count=len(gap_rows),
        by_producer_family_before_fix=_ranked(before_family),
        by_producer_family_evidence=_ranked(evidence_family),
        by_producer_family_remaining=_ranked(remaining_family),
        by_op_type_before_fix=_ranked(op_type),
        by_target_unit_kind_before_fix=_ranked(target_kind),
        by_source_statute_before_fix=_ranked(statute),
        by_compiled_statute_before_fix=_ranked(compiled_statute),
        by_frontend_path_before_fix=_ranked(frontend),
        by_residual_owner=_ranked(residual_owner),
        by_residual_reason=_ranked(residual_reason),
        by_residual_deferred_reason=_ranked(residual_deferred_reason),
        by_evidence_reason=_ranked(evidence_reason),
        top_recurrence_shapes_before_fix=top_shapes,
        family_deltas=deltas,
        remaining_gaps=remaining,
    )


def scope_confidence_producer_rows_from_findings(
    findings: Iterable[Finding],
    *,
    source_statute: str | None = None,
) -> tuple[ScopeConfidenceProducerRow, ...]:
    """Project evidence + remaining LS-05 residuals from one finding ledger."""

    rows: list[ScopeConfidenceProducerRow] = []
    for finding in findings:
        if finding.kind not in {
            SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE,
            SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
        }:
            continue
        row = ScopeConfidenceProducerRow.from_finding(finding)
        if source_statute is not None:
            row = ScopeConfidenceProducerRow(
                disposition=row.disposition,
                source_statute=row.source_statute,
                compiled_statute=source_statute,
                op_id=row.op_id,
                op_type=row.op_type,
                target_unit_kind=row.target_unit_kind,
                target_norm=row.target_norm,
                producer_family=row.producer_family,
                frontend_path=row.frontend_path,
                scope_source=row.scope_source,
                owner=row.owner,
                reason_code=row.reason_code,
                evidence_kind=row.evidence_kind,
                rung_id=row.rung_id,
                deferred_reason_code=row.deferred_reason_code,
            )
        rows.append(row)
    return tuple(rows)


def collect_scope_confidence_producer_rows(
    statute_ids: Sequence[str],
    *,
    replay_mode: FiReplayMode = "legal_pit",
    workers: int = 1,
) -> tuple[tuple[ScopeConfidenceProducerRow, ...], tuple[StatuteCompileFailure, ...]]:
    """Compile FI statutes and collect T4b rows with bounded opt-in parallelism."""

    if type(workers) is not int or isinstance(workers, bool) or workers < 1:
        raise ValueError("scope census workers must be a positive integer")
    requests = tuple(
        ScopeConfidenceWorkerRequest(statute_id=statute_id, replay_mode=replay_mode)
        for statute_id in statute_ids
    )
    if workers == 1:
        results = tuple(_collect_scope_confidence_for_one(request) for request in requests)
    else:
        # executor.map preserves request order, making the resulting account
        # deterministic while the caller bounds process count externally.
        with ProcessPoolExecutor(
            max_workers=workers, mp_context=_scope_census_worker_context()
        ) as executor:
            results = tuple(
                executor.map(
                    _collect_scope_confidence_for_one,
                    requests,
                    chunksize=1,
                )
            )
    rows: list[ScopeConfidenceProducerRow] = []
    failures: list[StatuteCompileFailure] = []
    for result in results:
        if result.failure is None:
            rows.extend(result.rows)
        else:
            failures.append(result.failure)
    return tuple(rows), tuple(failures)


def producer_map_for_statutes(
    statute_ids: Sequence[str],
    *,
    replay_mode: FiReplayMode = "legal_pit",
    workers: int = 1,
) -> ScopeConfidenceProducerMap:
    """Collect and build the actionable T4b producer map."""

    rows, failures = collect_scope_confidence_producer_rows(
        statute_ids,
        replay_mode=replay_mode,
        workers=workers,
    )
    return build_producer_map(rows, attempted=statute_ids, failed=failures)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "LS-05 scope-confidence producer map (T4a census + T4b evidence fix). "
            "Groups the before-fix population and remaining typed residuals by "
            "producer family / op_type / target kind / source statute / frontend "
            "path, with top recurrence shapes and family deltas."
        ),
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--statute",
        action="append",
        dest="statutes",
        help="FI statute id to survey (repeatable; default: the fixed sample).",
    )
    scope.add_argument(
        "--corpus",
        type=Path,
        help="CSV corpus whose statute ids define the survey universe.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="bounded process workers for an explicit corpus sweep (default: 1).",
    )
    parser.add_argument(
        "--replay-mode",
        default="legal_pit",
        choices=list(_FI_REPLAY_MODES),
        help="Finland replay mode (default: legal_pit).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="Write the census JSON artifact to this path.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.workers < 1:
        parser.error("--workers must be a positive integer")
    if args.corpus is not None:
        if not args.corpus.exists():
            parser.error(f"corpus does not exist: {args.corpus}")
        statutes = tuple(
            load_statute_ids(CorpusSource(path=args.corpus, kind="custom"))
        )
        if not statutes:
            parser.error(f"corpus contains no statute ids: {args.corpus}")
    else:
        statutes = tuple(args.statutes) if args.statutes else DEFAULT_SAMPLE_STATUTES
    report = producer_map_for_statutes(
        statutes,
        replay_mode=args.replay_mode,
        workers=args.workers,
    )
    payload = report.to_json()
    if args.out is not None:
        args.out.write_text(payload + "\n", encoding="utf-8")
        print(
            f"wrote producer map: {report.total_before_fix} before, "
            f"{report.evidence_count} proved, {report.remaining_gap_count} residual "
            f"over {len(report.succeeded_statutes)}/{len(report.attempted_statutes)} "
            f"compiled statute(s) -> {args.out}"
        )
    else:
        print(payload)
    for failure in report.failed_statutes:
        print(
            f"  ! FAILED {failure.statute_id}: "
            f"{failure.error_type}: {failure.message}"
        )
    if not report.is_complete:
        print(
            f"PARTIAL COVERAGE: {len(report.failed_statutes)} of "
            f"{len(report.attempted_statutes)} requested statute(s) failed to "
            "compile; producer map covers the succeeded subset only."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
