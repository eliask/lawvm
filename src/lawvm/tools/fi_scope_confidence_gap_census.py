"""``lawvm.tools.fi_scope_confidence_gap_census`` — LS-05 scope-gap census (T4a).

READ-ONLY offline census over the ``APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP``
finding (LS-05, emitted by :mod:`lawvm.finland.apply_op_closure_sweeps`). Each
gap is a state-mutating op that landed with no typed ``ScopeConfidence`` witness
(``resolved_scope_confidence is None``); the finding now carries the additive
typed provenance (producer family / frontend path / scope source, plus op_type)
this census groups on.

This is CENSUS ONLY (sol §C). It does NOT fix any producer family — a lower gap
count is NOT the goal, and this tool changes nothing about which ops are found or
how scope is resolved. It only PARTITIONS the frozen gap population so the later
fix PR (T4b) can decide ownership per producer family. It never fabricates a
default confidence and never mints authority: it reads the emitted finding
ledger and counts.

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
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, get_args

from lawvm.core.phase_result import Finding
from lawvm.finland.apply_op_closure_sweeps import (
    SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
)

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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "LS-05 scope-confidence totality-gap census (read-only, T4a). "
            "Groups the APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP population by "
            "producer family / op_type / target kind / source statute / frontend "
            "path. Census only — it fixes nothing."
        ),
    )
    parser.add_argument(
        "--statute",
        action="append",
        dest="statutes",
        help="FI statute id to survey (repeatable; default: the fixed sample).",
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

    statutes = tuple(args.statutes) if args.statutes else DEFAULT_SAMPLE_STATUTES
    census = census_for_statutes(statutes, replay_mode=args.replay_mode)
    payload = census.to_json()
    if args.out is not None:
        args.out.write_text(payload + "\n", encoding="utf-8")
        print(
            f"wrote census of {census.total_gaps} gap(s) over "
            f"{len(census.succeeded_statutes)}/{len(census.attempted_statutes)} "
            f"compiled statute(s) -> {args.out}"
        )
    else:
        print(payload)
    for failure in census.failed_statutes:
        print(
            f"  ! FAILED {failure.statute_id}: "
            f"{failure.error_type}: {failure.message}"
        )
    if not census.is_complete:
        # Fail-loud: a partial survey must NOT exit 0 as if it were complete
        # coverage of the requested slice. The successfully-built census payload is
        # still emitted above (the succeeded subset is honest); the non-zero exit is
        # the non-silent signal that some requested statutes did not compile.
        print(
            f"PARTIAL COVERAGE: {len(census.failed_statutes)} of "
            f"{len(census.attempted_statutes)} requested statute(s) failed to "
            f"compile; gap census covers the succeeded subset only."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
