"""lawvm bench-residual-gate — the Fable residual-set diff report (task T7).

**EXPERIMENTAL — REPORT-ONLY. NOT A CORRECTNESS/MERGE GATE** (Sol wave review
2026-07-16 §T7). Despite the ``-gate`` command name (kept stable to avoid churning
CLI inventory), this tool is quarantined as experimental *reporting*. It can
produce **false benign passes** and its "benign" / state-loss exceptions are
**not proof-carrying** (see ``lawvm.core.bench_anchor_set.REPAIRS_NEEDED``). A
zero exit / ``RESULT: PASS`` is:

* **NOT** a certification that a change is benign;
* **NOT** a saved-run proof;
* **NOT** authority to merge, and **NOT** authority to declare an FI-apply,
  replay, or other semantic change benign;
* **NOT** replay authority of any kind.

The exit code and scalar values are **telemetry-only** — do not wire them into a
CI merge gate. Use the tool to *look at* residual movement while iterating.

Compares two anchored residual sets (BASE vs HEAD), each frozen to the SAME
``BenchAnchorSet``, and (report-only) exits non-zero on an experimental
regression signal: a new ``replay_bug``/``unknown`` residual, an unwitnessed
benign movement, or a disappearance of legal state (over-repeal). Legacy
structural/Levenshtein scalar scores are printed as telemetry only and never gate.

Inputs are JSON (local plumbing shape; parsed into the typed carriers of
``lawvm.core.bench_anchor_set`` at the boundary):

    residual-set file::

        {"anchor_set": {<BenchAnchorSet fields>},
         "records": [{"sid": ..., "verdict": {<family>: <count>},
                      "live_state_count": <int>,
                      "structural_err": <float|null>, "text_err": <float|null>}]}

    adjudications file (optional)::

        {"movement_adjudications": [{"sid","family","label","source_witness"}],
         "state_loss_adjudications": [{"sid","source_witness"}]}
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lawvm.core.bench_anchor_set import (
    BenchAnchorSet,
    MovementAdjudication,
    ResidualSet,
    ResidualSetDiff,
    StateLossAdjudication,
    UnitResidualRecord,
    diff_residual_sets,
)

if TYPE_CHECKING:
    import argparse


class ResidualGateInputError(ValueError):
    """A residual-gate JSON input was malformed."""


def _require_mapping(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ResidualGateInputError(f"{what} must be a JSON object, got {type(value).__name__}")
    return value


def parse_anchor_set(payload: Any) -> BenchAnchorSet:
    obj = _require_mapping(payload, "anchor_set")
    try:
        return BenchAnchorSet(
            source_bundle_hash=str(obj["source_bundle_hash"]),
            oracle_manifestation_hash=str(obj["oracle_manifestation_hash"]),
            oracle_zip_id=str(obj["oracle_zip_id"]),
            statute_ids=tuple(str(s) for s in obj["statute_ids"]),
            pit_queries=tuple(str(s) for s in obj.get("pit_queries", ())),
            scorer_profile=str(obj["scorer_profile"]),
            code_revision=str(obj["code_revision"]),
            source_snapshot=str(obj["source_snapshot"]),
            selection_horizon=str(obj["selection_horizon"]),
            authority_regime=str(obj["authority_regime"]),
            policy_fingerprint=str(obj["policy_fingerprint"]),
            profile_fingerprint=str(obj["profile_fingerprint"]),
            denominators={str(k): int(v) for k, v in dict(obj.get("denominators", {})).items()},
            exclusions=tuple(str(s) for s in obj.get("exclusions", ())),
            diagnostic_registry_root=str(obj["diagnostic_registry_root"]),
        )
    except KeyError as exc:
        raise ResidualGateInputError(f"anchor_set missing required field {exc}") from exc


def _parse_record(payload: Any) -> UnitResidualRecord:
    obj = _require_mapping(payload, "record")
    try:
        verdict = {str(k): int(v) for k, v in dict(obj.get("verdict", {})).items()}
        structural = obj.get("structural_err")
        text = obj.get("text_err")
        return UnitResidualRecord(
            sid=str(obj["sid"]),
            verdict=verdict,
            live_state_count=int(obj["live_state_count"]),
            structural_err=None if structural is None else float(structural),
            text_err=None if text is None else float(text),
        )
    except KeyError as exc:
        raise ResidualGateInputError(f"record missing required field {exc}") from exc


def parse_residual_set(payload: Any) -> ResidualSet:
    obj = _require_mapping(payload, "residual set")
    anchor = parse_anchor_set(obj.get("anchor_set"))
    records = tuple(_parse_record(r) for r in obj.get("records", ()))
    return ResidualSet(anchor_set=anchor, records=records)


def parse_adjudications(
    payload: Any,
) -> tuple[tuple[MovementAdjudication, ...], tuple[StateLossAdjudication, ...]]:
    if payload is None:
        return (), ()
    obj = _require_mapping(payload, "adjudications")
    movements = tuple(
        MovementAdjudication(
            sid=str(_require_mapping(m, "movement_adjudication")["sid"]),
            family=str(m["family"]),
            label=str(m["label"]),
            source_witness=str(m["source_witness"]),
        )
        for m in obj.get("movement_adjudications", ())
    )
    state_losses = tuple(
        StateLossAdjudication(
            sid=str(_require_mapping(s, "state_loss_adjudication")["sid"]),
            source_witness=str(s["source_witness"]),
        )
        for s in obj.get("state_loss_adjudications", ())
    )
    return movements, state_losses


def _load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def render_report(diff: ResidualSetDiff) -> list[str]:
    """Render the experimental report as printable lines (telemetry is non-gating).

    REPORT-ONLY: the ``RESULT: PASS``/``FAIL`` line and the exit code are an
    experimental signal, not a benign-change certification or merge/replay
    authority (Sol wave review §T7; see ``bench_anchor_set.REPAIRS_NEEDED``).
    """
    lines: list[str] = []
    lines.append(
        "EXPERIMENTAL report-only — NOT a correctness/merge gate; PASS is not a "
        "benign-change certification, saved-run proof, or merge/replay authority "
        "(Sol §T7; see bench_anchor_set.REPAIRS_NEEDED)."
    )
    lines.append(f"Anchor set : {diff.anchor_set_id}")
    tel = diff.scalar_telemetry
    if tel.delta_err is None:
        lines.append("Scalar     : (no comparable structural_err rows) — telemetry only")
    else:
        direction = "WORSE" if tel.delta_err > 0 else ("better" if tel.delta_err < 0 else "flat")
        lines.append(
            f"Scalar     : base_err={tel.base_mean_err:.6f} head_err={tel.head_mean_err:.6f} "
            f"delta={tel.delta_err:+.6f} ({direction}) — TELEMETRY ONLY, never gates"
        )
        if tel.worsened_units:
            lines.append(f"             worsened units: {', '.join(tel.worsened_units[:10])}")
    if diff.movements:
        lines.append(f"Typed movements (benign, witnessed): {len(diff.movements)}")
        for m in diff.movements:
            lines.append(
                f"  + {m.sid} {m.family} +{m.delta} -> {m.label}  [witness: {m.source_witness}]"
            )
    else:
        lines.append("Typed movements (benign, witnessed): 0")
    if diff.failures:
        lines.append(f"FAILURES: {len(diff.failures)}")
        for fail in diff.failures:
            where = fail.sid or "<run>"
            lines.append(f"  - [{fail.reason}] {where}: {fail.detail}")
        lines.append("RESULT: FAIL")
    else:
        lines.append("RESULT: PASS")
    return lines


def run_gate(
    base_path: Path,
    head_path: Path,
    adjudications_path: Path | None,
    *,
    as_json: bool = False,
) -> int:
    try:
        base = parse_residual_set(_load_json(base_path))
        head = parse_residual_set(_load_json(head_path))
        adj_payload = _load_json(adjudications_path) if adjudications_path is not None else None
        movements, state_losses = parse_adjudications(adj_payload)
    except (ResidualGateInputError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 1

    diff = diff_residual_sets(
        base,
        head,
        movement_adjudications=movements,
        state_loss_adjudications=state_losses,
    )
    if as_json:
        print(json.dumps(diff.to_dict(), indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for line in render_report(diff):
            print(line)
    return 0 if diff.passed else 1


def main(args: "argparse.Namespace") -> None:
    adjudications = getattr(args, "adjudications", None)
    raise SystemExit(
        run_gate(
            base_path=Path(args.base),
            head_path=Path(args.head),
            adjudications_path=Path(adjudications) if adjudications else None,
            as_json=bool(getattr(args, "json", False)),
        )
    )


__all__ = [
    "ResidualGateInputError",
    "main",
    "parse_adjudications",
    "parse_anchor_set",
    "parse_residual_set",
    "render_report",
    "run_gate",
]
