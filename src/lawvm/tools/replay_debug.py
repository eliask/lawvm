"""lawvm replay-debug -- Finland replay diagnostics for source-filtered ops.

Useful for replacing ad hoc `python -c` probes that:
1. replay a Finnish parent statute,
2. filter compiled ops to one source amendment or target address,
3. and optionally print the amendment's working clause text,
4. and optionally trace replay metadata / event logs for one statute or section.
"""
import json
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from enum import Enum
from typing import Any, Literal, Protocol

from lxml import etree

from lawvm.core.ir import IRNode, LegalAddress, OperationSource
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.contracts import to_wire_jsonable
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.tools.inspect_amendment import build_amendment_bundle
from lawvm.tools.ops import _fmt_target, _matches_source, _matches_target
from lawvm.finland.corpus import get_corpus

class _ReplayOpLike(Protocol):
    @property
    def op_id(self) -> str: ...
    @property
    def sequence(self) -> int: ...
    @property
    def action(self) -> str: ...
    @property
    def target(self) -> LegalAddress: ...
    @property
    def payload(self) -> IRNode | None: ...
    @property
    def source(self) -> OperationSource | None: ...


def _serialize_replay_op(op: _ReplayOpLike) -> dict[str, Any]:
    target = {
        "path": list(op.target.path),
        "special": _jsonable(op.target.special),
    }
    payload = op.payload
    payload_text = ""
    payload_preview = ""
    if payload is not None:
        payload_text = irnode_to_text(payload).strip()
        payload_preview = payload_text[:160]
    source = op.source
    return {
        "op_id": op.op_id,
        "sequence": op.sequence,
        "action": _jsonable(op.action),
        "target": target,
        "source_statute": source.statute_id if source is not None else "",
        "payload_kind": _jsonable(payload.kind) if payload is not None else "",
        "payload_label": payload.label if payload is not None else "",
        "payload_preview": payload_preview,
        "is_repeal_placeholder": bool(
            payload is not None and payload.attrs.get("lawvm_repeal_placeholder") == "1"
        ),
    }


def _matches_replay_target(op: dict[str, Any], target: str) -> bool:
    """A requested address is one whole path segment.

    ``section:7`` matches a path that contains that section. It does not match
    section 70, section 7a, or a chapter labeled 7.
    """

    target_norm = (target or "").strip().lower()
    if not target_norm:
        return False
    target_record = op.get("target") or {}
    if not isinstance(target_record, dict):
        return False
    segments = {
        f"{kind}:{label}".strip().lower()
        for kind, label in target_record.get("path") or ()
    }
    special = str(target_record.get("special") or "").strip().lower()
    return target_norm in segments or target_norm == special


def _matches_contains(payload: dict[str, Any], needle: str) -> bool:
    needle_norm = needle.strip().lower()
    if not needle_norm:
        return True
    haystack = json.dumps(_jsonable(payload), ensure_ascii=False, sort_keys=True).lower()
    return needle_norm in haystack


def _project_debug_value(value: Any) -> Any:
    """Project one diagnostic value into exact built-in wire containers.

    Replay-debug is a reporting boundary, so it may receive typed carriers
    whose nested values are frozen mappings (or test doubles using
    ``SimpleNamespace``).  Build the plain value without ``dataclasses.asdict``
    (which deep-copies mapping proxies), then let the shared wire codec perform
    the final exact JSON-shape validation.  Unsupported objects deliberately
    reach that codec and fail; no ``repr``/``str`` value can masquerade as
    diagnostic data.
    """
    if isinstance(value, Enum):
        return _project_debug_value(value.value)
    if value is None or type(value) in (str, bool, int, float):
        return value
    if isinstance(value, Mapping):
        projected: dict[str, Any] = {}
        for key, inner in value.items():
            if type(key) is not str:
                raise TypeError(
                    "replay-debug diagnostic mappings require exact string keys"
                )
            projected[key] = _project_debug_value(inner)
        return projected
    if isinstance(value, list | tuple):
        return [_project_debug_value(item) for item in value]
    if isinstance(value, set | frozenset):
        projected_items = [_project_debug_value(item) for item in value]
        return sorted(
            projected_items,
            key=lambda item: json.dumps(
                item,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ),
        )

    to_jsonable_dict = getattr(value, "to_jsonable_dict", None)
    if callable(to_jsonable_dict):
        return _project_debug_value(to_jsonable_dict())
    as_detail = getattr(value, "as_detail", None)
    if callable(as_detail):
        return _project_debug_value(as_detail())
    if is_dataclass(value) and not isinstance(value, type):
        return _project_debug_value(
            {field.name: getattr(value, field.name) for field in fields(value)}
        )
    if hasattr(value, "__dict__") and not isinstance(value, type):
        # The replay-debug sinks accept lightweight report doubles in tests and
        # older integrations.  This is a local shape adapter only; the result
        # still crosses ``to_wire_jsonable`` below and cannot use repr fallback.
        return _project_debug_value(vars(value))
    return value


def _jsonable(value: Any) -> Any:
    """Project a diagnostic value through the canonical wire boundary."""
    return to_wire_jsonable(_project_debug_value(value), path="replay_debug")


def _matches_payload(payload: Any, source: str | None, target: str | None, contains: str | None) -> bool:
    serialized = json.dumps(_jsonable(payload), ensure_ascii=False, sort_keys=True).lower()
    if source and source.lower() not in serialized:
        return False
    if target and target.lower() not in serialized:
        return False
    if contains and contains.lower() not in serialized:
        return False
    return True


def _filter_payload_items(items: list[Any], source: str | None, target: str | None, contains: str | None) -> list[Any]:
    filtered = [_jsonable(item) for item in items if _matches_payload(item, source, target, contains)]
    return filtered


def _load_source_blocks(source_id: str) -> list[dict[str, str]]:
    xml_bytes = get_corpus().read_source(source_id)
    if xml_bytes is None:
        return []
    tree = etree.fromstring(xml_bytes)
    blocks: list[dict[str, str]] = []
    for block in tree.findall(".//{*}block"):
        name = str(block.get("name") or "").strip()
        raw_text = " ".join(str(part) for part in block.itertext())
        text = " ".join(raw_text.split())
        if not name or not text:
            continue
        blocks.append({"name": name, "text": text})
    return blocks


def build_replay_debug_bundle(
    statute_id: str,
    mode: Literal["official_consolidation", "legal_pit"],
    *,
    source: str | None = None,
    target: str | None = None,
    show_clause_text: bool = False,
    show_source_blocks: bool = False,
    show_replay_ops: bool = False,
    show_replay_meta: bool = False,
    show_temporal_events: bool = False,
    show_failed_ops: bool = False,
    failed_only: bool = False,
    show_findings: bool = False,
    contains: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Build a replay-debug report for one Finnish statute."""
    show_failed_ops = show_failed_ops or failed_only
    compiled_ops: list[dict[str, Any]] = []
    lo_ops_out: list[Any] | None = [] if show_replay_ops else None
    replay_meta_out: dict[str, Any] | None = {} if show_replay_meta else None
    temporal_events_out: list[Any] | None = [] if show_temporal_events else None
    failed_ops_out: list[Any] | None = [] if show_failed_ops else None
    master = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id=statute_id,
            mode=mode,
            quiet=True,
            build_full_products=False,
        ),
        sinks=ReplayXmlSinks(
            compiled_ops_out=compiled_ops,
            replay_meta_out=replay_meta_out,
            lo_ops_out=lo_ops_out,
            failed_ops_out=failed_ops_out,
            temporal_events_out=temporal_events_out,
        ),
    )

    ops = compiled_ops
    if source:
        ops = [op for op in ops if _matches_source(op, source)]
    if target:
        ops = [op for op in ops if _matches_target(op, target)]
    if contains:
        ops = [op for op in ops if _matches_contains(op, contains)]

    replay_ops: list[dict[str, Any]] = []
    if lo_ops_out is not None:
        replay_ops = [_serialize_replay_op(op) for op in lo_ops_out]
        if source:
            replay_ops = [op for op in replay_ops if op.get("source_statute") == source]
        if target:
            replay_ops = [op for op in replay_ops if _matches_replay_target(op, target)]
        if contains:
            replay_ops = [op for op in replay_ops if _matches_contains(op, contains)]

    replay_meta: dict[str, Any] | None = None
    if replay_meta_out is not None:
        replay_meta = {}
        for key, value in replay_meta_out.items():
            if isinstance(value, list):
                filtered_items = _filter_payload_items(list(value), source, target, contains)
                if filtered_items:
                    replay_meta[key] = filtered_items[:limit]
                elif not (source or target or contains):
                    replay_meta[key] = [_jsonable(item) for item in value[:limit]]
            else:
                replay_meta[key] = _jsonable(value)

    temporal_events: list[dict[str, Any]] = []
    if temporal_events_out is not None:
        temporal_events = _filter_payload_items(list(temporal_events_out), source, target, contains)[:limit]

    failed_ops_total = 0
    failed_ops_matched = 0
    failed_ops: list[Any] = []
    if failed_ops_out is not None:
        failed_ops_total = len(failed_ops_out)
        matched_failed_ops = _filter_payload_items(list(failed_ops_out), source, target, contains)
        failed_ops_matched = len(matched_failed_ops)
        failed_ops = matched_failed_ops[:limit]

    findings: list[Any] = []
    if show_findings:
        findings = _filter_payload_items(list(getattr(master, "findings", ()) or ()), source, target, contains)[:limit]

    report: dict[str, Any] = {
        "statute_id": statute_id,
        "title": master.title,
        "mode": mode,
        "source": source or "",
        "target": target or "",
        "contains": contains or "",
        "ops_total": len(compiled_ops),
        "ops_shown": len(ops),
        "failed_only": failed_only,
        "failed_ops_total": failed_ops_total,
        "failed_ops_matched": failed_ops_matched,
        "failed_ops_shown": len(failed_ops),
        "compiled_ops": [] if failed_only else ops,
        "replay_ops": [] if failed_only else replay_ops,
    }
    if replay_meta is not None:
        report["replay_meta"] = replay_meta
    if temporal_events:
        report["temporal_events"] = temporal_events
    if failed_ops:
        report["failed_ops"] = failed_ops
    if findings:
        report["findings"] = findings

    if show_clause_text or show_source_blocks:
        if not source:
            raise SystemExit("--show-clause-text/--show-source-blocks requires --source")
        source_bundle = build_amendment_bundle(statute_id, source, mode)
        report["source_title"] = source_bundle.get("source_title", "")
        if show_clause_text:
            report["source_clause_text"] = source_bundle.get("preamble", "")
        if show_source_blocks:
            report["source_blocks"] = _load_source_blocks(source)
        report["source_route"] = dict(source_bundle.get("route", {}) or {})
        report["source_used_preamble_body_fallback"] = bool(source_bundle.get("used_preamble_body_fallback"))

    return report


def _format_text(bundle: dict[str, Any]) -> str:
    lines = [
        f"Statute  : {bundle['statute_id']}",
        f"Title    : {bundle.get('title', '')}",
        f"Mode     : {bundle['mode']}",
        f"Ops total: {bundle['ops_total']}  shown: {bundle['ops_shown']}",
    ]
    if bundle.get("failed_only"):
        lines.append(
            "Failed  : "
            f"total={bundle.get('failed_ops_total', 0)} "
            f"matched={bundle.get('failed_ops_matched', 0)} "
            f"shown={bundle.get('failed_ops_shown', 0)}"
        )
    if bundle.get("source"):
        lines.append(f"Filter   : source={bundle['source']}")
    if bundle.get("target"):
        lines.append(f"Filter   : target={bundle['target']}")
    if bundle.get("contains"):
        lines.append(f"Filter   : contains={bundle['contains']}")

    source_clause_text = bundle.get("source_clause_text") or ""
    if source_clause_text:
        lines.append("")
        if bundle.get("source_title"):
            lines.append(f"Source title : {bundle['source_title']}")
        if bundle.get("source_route"):
            route = bundle["source_route"]
            lines.append(f"Source route : {'apply' if route.get('should_apply') else 'skip'} ({route.get('reason', '')})")
        if bundle.get("source_used_preamble_body_fallback") is not None:
            lines.append(f"Sec1 fallback: {'yes' if bundle.get('source_used_preamble_body_fallback') else 'no'}")
        lines.append("")
        lines.append("Source clause:")
        for line in source_clause_text.splitlines() or [""]:
            lines.append(f"  {line}")
    if bundle.get("source_blocks"):
        lines.append("")
        lines.append("Source blocks:")
        for block in bundle["source_blocks"]:
            lines.append(f"  [{block.get('name', '')}] {block.get('text', '')}")

    if not bundle.get("failed_only"):
        lines.append("")
        lines.append("Compiled ops:")
        if not bundle.get("compiled_ops"):
            lines.append("  (no compiled ops match filters)")
        else:
            current_source = None
            for op in bundle["compiled_ops"]:
                src = op.get("source_statute", "?")
                title = (op.get("source_title") or "")[:50]
                seq = op.get("sequence", "?")
                action = str(op.get("action", "?")).upper()
                target = op.get("target", {})
                addr = _fmt_target(target)

                if src != current_source:
                    lines.append(f"--- {src}  {title}")
                    current_source = src

                lines.append(f"  [{seq:3}] {action:<8}  {addr}")

    if not bundle.get("failed_only") and bundle.get("replay_ops"):
        lines.append("")
        lines.append("Replay ops:")
        current_source = None
        for op in bundle["replay_ops"]:
            src = op.get("source_statute", "?")
            seq = op.get("sequence", "?")
            action = str(op.get("action", "?")).upper()
            target_bits = [
                f"{kind}:{label}" for kind, label in (op.get("target", {}) or {}).get("path", [])
            ]
            target = " / ".join(target_bits) or "?"
            if src != current_source:
                lines.append(f"--- {src}")
                current_source = src
            suffix = " [placeholder]" if op.get("is_repeal_placeholder") else ""
            lines.append(f"  [{seq:3}] {action:<8}  {target}{suffix}")
            if op.get("payload_preview"):
                lines.append(f"        {op['payload_preview']}")
    elif not bundle.get("failed_only") and not bundle.get("compiled_ops"):
        lines.append("")
        lines.append("(no operations match filters)")

    if bundle.get("replay_meta"):
        lines.append("")
        lines.append("Replay meta:")
        for key, value in bundle["replay_meta"].items():
            if isinstance(value, list):
                lines.append(f"  {key} [{len(value)}]:")
                for item in value[:10]:
                    lines.append(f"    - {json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)}")
                if len(value) > 10:
                    lines.append(f"    ... {len(value) - 10} more")
            else:
                lines.append(f"  {key}: {value}")

    if bundle.get("temporal_events"):
        lines.append("")
        lines.append("Temporal events:")
        for event in bundle["temporal_events"]:
            lines.append(f"  - {json.dumps(event, ensure_ascii=False, sort_keys=True, default=str)}")

    if bundle.get("failed_ops"):
        lines.append("")
        lines.append(
            "Failed ops "
            f"({bundle.get('failed_ops_shown', len(bundle['failed_ops']))}/"
            f"{bundle.get('failed_ops_matched', len(bundle['failed_ops']))} shown):"
        )
        for op in bundle["failed_ops"]:
            lines.append(f"  - {json.dumps(op, ensure_ascii=False, sort_keys=True, default=str)}")
    elif bundle.get("failed_only"):
        lines.append("")
        lines.append("Failed ops: (none match filters)")

    if bundle.get("findings"):
        lines.append("")
        lines.append("Findings:")
        for finding in bundle["findings"]:
            lines.append(f"  - {json.dumps(finding, ensure_ascii=False, sort_keys=True, default=str)}")

    return "\n".join(lines)


def main(args) -> None:
    bundle = build_replay_debug_bundle(
        statute_id=args.statute_id,
        mode=getattr(args, "mode", "official_consolidation"),
        source=getattr(args, "source", None),
        target=getattr(args, "target", None),
        show_clause_text=getattr(args, "show_clause_text", False),
        show_source_blocks=getattr(args, "show_source_blocks", False),
        show_replay_ops=getattr(args, "show_replay_ops", False),
        show_replay_meta=getattr(args, "show_replay_meta", False),
        show_temporal_events=getattr(args, "show_temporal_events", False),
        show_failed_ops=getattr(args, "show_failed_ops", False),
        failed_only=getattr(args, "failed_only", False),
        show_findings=getattr(args, "show_findings", False),
        contains=getattr(args, "contains", None),
        limit=getattr(args, "limit", 10),
    )
    if getattr(args, "json", False):
        print(json.dumps(_jsonable(bundle), ensure_ascii=False, indent=2))
        return
    print(_format_text(bundle))
