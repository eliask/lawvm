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


@dataclass(frozen=True, slots=True)
class ScopeGapCensus:
    """Deterministic census of the LS-05 scope-confidence gap population."""

    finding_code: str
    total_gaps: int
    statutes: tuple[str, ...]
    by_producer_family: tuple[tuple[str, int], ...]
    by_op_type: tuple[tuple[str, int], ...]
    by_target_unit_kind: tuple[tuple[str, int], ...]
    by_source_statute: tuple[tuple[str, int], ...]
    by_frontend_path: tuple[tuple[str, int], ...]
    top_recurrence_shapes: tuple[tuple[RecurrenceShape, int], ...]

    def as_jsonable(self) -> dict[str, Any]:
        return {
            "finding_code": self.finding_code,
            "total_gaps": self.total_gaps,
            "statutes": list(self.statutes),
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
    statutes: Sequence[str] | None = None,
) -> ScopeGapCensus:
    """Group the gap rows into a deterministic census (PURE, no replay).

    ``statutes`` records the input universe surveyed (so a statute that produced
    zero gaps is still visible in the report); it defaults to the distinct
    source statutes present in ``rows``.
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
    if statutes is not None:
        surveyed = tuple(sorted(set(statutes)))
    else:
        surveyed = tuple(sorted({row.source_statute for row in rows}))
    top_shapes = tuple(
        sorted(shapes.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_SHAPE_LIMIT]
    )
    return ScopeGapCensus(
        finding_code=SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
        total_gaps=len(rows),
        statutes=surveyed,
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
) -> tuple[tuple[ScopeGapRow, ...], tuple[str, ...]]:
    """Compile each FI statute and collect its LS-05 scope-gap rows (drives replay).

    Returns ``(rows, errors)``: a per-statute compile failure is caught and
    recorded in ``errors`` (the survey continues), so the census never crashes on
    one bad input. The FI facade import is deferred so importing this module is
    cheap (no corpus, no heavy frontend import at module load).
    """
    from lawvm.finland._compile import compile_fi_facade

    rows: list[ScopeGapRow] = []
    errors: list[str] = []
    for statute_id in statute_ids:
        try:
            facade = compile_fi_facade(statute_id, replay_mode=replay_mode)
        except Exception as exc:  # noqa: BLE001 — read-only survey, surface not crash
            errors.append(f"{statute_id}:{type(exc).__name__}:{exc}")
            continue
        rows.extend(
            scope_gap_rows_from_findings(
                facade.finding_ledger, source_statute=statute_id
            )
        )
    return tuple(rows), tuple(errors)


def census_for_statutes(
    statute_ids: Sequence[str],
    *,
    replay_mode: FiReplayMode = "legal_pit",
) -> tuple[ScopeGapCensus, tuple[str, ...]]:
    """Collect + build the census for a set of FI statutes (drives replay)."""
    rows, errors = collect_scope_gap_rows(statute_ids, replay_mode=replay_mode)
    return build_census(rows, statutes=statute_ids), errors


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
    census, errors = census_for_statutes(statutes, replay_mode=args.replay_mode)
    payload = census.to_json()
    if args.out is not None:
        args.out.write_text(payload + "\n", encoding="utf-8")
        print(f"wrote {census.total_gaps} gap(s) census -> {args.out}")
    else:
        print(payload)
    for err in errors:
        print(f"  ! {err}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
