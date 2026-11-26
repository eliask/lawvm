"""lawvm eu-replay -- EU CELEX replay with adjudication summary."""
import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from lawvm.contracts import to_wire_jsonable
from lawvm.core.adjudication_evidence import adjudication_finding_evidence_rows

if TYPE_CHECKING:
    import argparse
    from lawvm.replay_adjudication import CompileAdjudication

class _AdjudicationLike(Protocol):
    @property
    def kind(self) -> str: ...
    @property
    def message(self) -> str: ...
    @property
    def source_statute(self) -> str: ...
    @property
    def op_id(self) -> str: ...
    @property
    def blocking(self) -> bool: ...
    @property
    def phase(self) -> str: ...
    @property
    def detail(self) -> object: ...


def _serialize_adjudication(adj: "CompileAdjudication | _AdjudicationLike") -> dict[str, Any]:
    detail = adj.detail
    if isinstance(detail, Mapping):
        detail_payload = to_wire_jsonable(detail)
    elif detail is None:
        detail_payload = {}
    else:
        detail_payload = {"value": str(detail)}

    return {
        "kind": str(adj.kind),
        "message": str(adj.message),
        "source_statute": str(adj.source_statute),
        "op_id": str(adj.op_id),
        "blocking": bool(adj.blocking),
        "phase": str(adj.phase),
        "detail": detail_payload,
    }


def _markdown_text(payload: dict[str, Any]) -> str:
    lines = [
        "# EU Replay Report",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| CELEX | {payload['celex']} |",
        f"| Ops | {payload['ops']} |",
        f"| Adjudications | {payload['adjudications']} |",
    ]

    timeline_count = payload.get("timelines")
    if timeline_count is not None:
        lines.append(f"| Timelines provisions | {timeline_count} |")

    if payload["text_duplication_phases"]:
        lines.append(f"| Text duplication phases | {', '.join(payload['text_duplication_phases'])} |")
    else:
        lines.append("| Text duplication phases | None |")

    lines.extend(["", "## Adjudication Kinds"])
    lines.extend(["", "| Kind | Count |", "| --- | ---: |"])
    for kind, count in payload["adjudication_kinds"].items():
        lines.append(f"| {kind} | {count} |")

    lines.extend(["", "## Adjudications"])
    lines.extend(
        [
            "| # | Kind | Source | Op | Detail |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for index, adjudication in enumerate(payload["adjudications_data"], start=1):
        detail = adjudication["detail"]
        detail_text = str(detail)
        lines.append(
            f"| {index} | {adjudication['kind']} | {adjudication['source_statute']} "
            f"| {adjudication['op_id']} | {detail_text} |"
        )

    return "\n".join(lines) + "\n"


# Same ids as ``lawvm.eu.pipeline.EU_ACQUISITION_FAILURE_RULES``. Kept local so
# the CLI refusal does not depend on the pipeline module object (tests stub it).
_ACQUISITION_FAILURE_KINDS = frozenset(
    {
        "eu_affecting_discovery_failed",
        "eu_amendment_text_fetch_failed",
        "eu_amendment_text_empty",
        "eu_replay_empty_operative_extraction",
    }
)

# Same id as ``lawvm.eu.pipeline.EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE``.
_REGEX_RESIDUAL_NON_EXECUTABLE = "eu_replay_regex_residual_non_executable"


def _residual_only_refusal(result: object) -> str | None:
    """Name a programme whose every admitted op was a refused verb-regex residual.

    An empty accepted lane is not enough: a target miss is a different refusal.
    This fires only when every rejected item carries the residual reason and
    nothing was accepted. The pipeline also sets ``error`` for that run.
    """
    filt = getattr(result, "apply_filter_result", None)
    if filt is None:
        return None
    accepted = getattr(filt, "accepted_items", None) or ()
    rejected = getattr(filt, "rejected_items", None) or ()
    if accepted or not rejected:
        return None
    for item in rejected:
        if getattr(item, "reason_code", None) != _REGEX_RESIDUAL_NON_EXECUTABLE:
            return None
    return f"EU replay residual-only: {_REGEX_RESIDUAL_NON_EXECUTABLE}"


def _success_refusal(result: object) -> str | None:
    """Why this result is not a successful replay, or None when it is.

    A non-empty ``replayed`` statute is not success when acquisition failed.
    Discovery, fetch, and empty-operative-extraction failures are blocking
    even if a body object is set. A residual-only programme is not success
    either: ``error`` names it, and so does a filter whose every rejection
    is ``eu_replay_regex_residual_non_executable``.
    """
    error = getattr(result, "error", None)
    if error:
        return str(error)
    adjudications = getattr(result, "adjudications", ()) or ()
    for adjudication in adjudications:
        kind = str(getattr(adjudication, "kind", ""))
        if kind in _ACQUISITION_FAILURE_KINDS and bool(getattr(adjudication, "blocking", False)):
            return f"EU replay acquisition failed: {kind}"
    residual_only = _residual_only_refusal(result)
    if residual_only:
        return residual_only
    if not getattr(result, "replayed", None):
        return "EU replay produced no replayed statute"
    return None


def main(args: "argparse.Namespace") -> None:
    from lawvm.eu.pipeline import EUReplayPipeline

    celex: str = args.celex
    pit_date = getattr(args, "pit_date", None)
    output_format = str(getattr(args, "format", "text")).lower()
    if getattr(args, "json", False):
        output_format = "json"
    cache_dir = Path(getattr(args, "cache_dir", ".cache/eu_replay"))

    pipeline = EUReplayPipeline(cache_dir=cache_dir)
    result = pipeline.replay_statute(celex, cutoff_date=pit_date)
    refusal = _success_refusal(result)
    if refusal:
        raise RuntimeError(refusal)

    adjudication_kinds = dict(sorted(Counter(str(adj.kind) for adj in result.adjudications).items()))
    text_duplication_phases = sorted(
        {
            str(adj.detail.get("phase"))
            for adj in result.adjudications
            if adj.kind == "text_duplication_warning"
            and isinstance(adj.detail, Mapping)
            and adj.detail.get("phase")
        }
    )
    finding_rows = adjudication_finding_evidence_rows(
        result.adjudications,
        frontend_id="eu",
        base_id=result.celex,
        as_of=pit_date or "latest",
    )
    payload = {
        "celex": result.celex,
        "ops": len(result.ops),
        "adjudications": len(result.adjudications),
        "adjudication_kinds": dict(adjudication_kinds),
        "text_duplication_phases": text_duplication_phases,
        "adjudications_data": [
            _serialize_adjudication(adj) for adj in result.adjudications
        ],
        "timelines": len(result.timelines) if result.timelines is not None else None,
        "evidence": {
            "finding_rows": [row.to_dict() for row in finding_rows],
        },
    }

    if output_format == "json":
        print(json.dumps(payload, ensure_ascii=False))
        return
    elif output_format == "markdown":
        print(_markdown_text(payload))
        return

    print("EU Replay")
    print(f"CELEX: {payload['celex']}")
    print(f"Ops: {payload['ops']}")
    print(f"Adjudications: {payload['adjudications']}")
    if payload["timelines"] is not None:
        print(f"Timelines provisions: {payload['timelines']}")
    if payload["text_duplication_phases"]:
        print("Text duplication phases: " + ", ".join(payload["text_duplication_phases"]))
    if payload["adjudication_kinds"]:
        print("Kinds:")
        for kind in sorted(payload["adjudication_kinds"]):
            print(f"  {kind}: {payload['adjudication_kinds'][kind]}")
    if result.adjudications:
        print("Sample adjudications:")
        for idx, adj in enumerate(result.adjudications[:10], 1):
            line = (
                f"  [{idx}] {adj.kind}: source={adj.source_statute}"
                f" op={adj.op_id or '-'}"
            )
            detail = getattr(adj, "detail", None)
            if isinstance(detail, Mapping):
                phase = detail.get("phase")
                if phase:
                    line += f" phase={phase}"
            print(line)
