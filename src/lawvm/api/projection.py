"""Detail-level projection for large API results (CONSULT_QUERIES.md Q4).

``project_detail(kind, result, requested)`` returns ``(jsonable, provided,
note)``:

- ``summary`` — subject IDs/selector/time, disposition + maturity, short text
  or content hash, primary links, coverage/residual disposition.
- ``standard`` (default) — full result.
- ``audit`` — only ``state`` carries a full audit account (the provision-state
  seam payload already embeds findings/diagnostics when present); every other
  (derived) projection has no separate audit ledger and answers a **typed
  ``audit_unavailable``**, never a silent fallback to standard.

A lower detail level may omit data but never improves a claim, coverage, or
certificate disposition. Detail level does not change any hash.
"""

from typing import Any

from lawvm.substrate.canonical_json import JsonValue
from lawvm.api.domain import (
    DETAIL_AUDIT,
    DETAIL_SUMMARY,
    JsonValue,
    normalize_detail,
    to_jsonable,
)

# Result kinds that can actually provide audit data today.
_AUDIT_CAPABLE: frozenset[str] = frozenset({"state"})

def _truncate(text: str, limit: int = 400) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def _state_summary(payload: Any) -> dict[str, JsonValue]:
    if not isinstance(payload, dict):
        return {}
    out: dict[str, JsonValue] = {}
    for key in ("schema", "spec_version", "provision_status", "jurisdiction", "statute_id", "title"):
        if key in payload:
            out[key] = to_jsonable(payload[key])
    out["query"] = to_jsonable(payload.get("query"))
    out["resolved_address"] = to_jsonable(payload.get("resolved_address"))
    version = payload.get("version")
    if isinstance(version, dict):
        out["version"] = {
            key: to_jsonable(version[key])
            for key in ("effective", "enacted", "expires", "variant_kind", "content_state")
            if key in version
        }
    hashes = payload.get("hashes")
    if isinstance(hashes, dict):
        out["hashes"] = {
            key: to_jsonable(hashes[key]) for key in ("content_hash", "derived_state_hash") if key in hashes
        }
    text = payload.get("text")
    if isinstance(text, dict):
        rendered = text.get("rendered")
        out["text"] = {
            "available": to_jsonable(text.get("available")),
            "rendered": _truncate(str(rendered)) if isinstance(rendered, str) else None,
        }
    selection = payload.get("selection")
    if isinstance(selection, dict):
        out["selection"] = {"status": to_jsonable(selection.get("status"))}
    lineage = payload.get("lineage")
    if isinstance(lineage, dict):
        out["lineage"] = {"status": to_jsonable(lineage.get("status"))}
    return out


def _summarize(kind: str, result: Any) -> dict[str, JsonValue]:
    if kind == "state":
        return _state_summary(result)
    value = to_jsonable(result)
    if not isinstance(value, dict):
        return {}
    if kind == "timeline":
        return {
            "statute_id": value.get("statute_id"),
            "provision": value.get("provision"),
            "change_dates": value.get("change_dates", []),
            "versions": [
                {
                    "effective": v.get("effective"),
                    "expires": v.get("expires"),
                    "content_state": v.get("content_state"),
                }
                for v in value.get("versions", [])
                if isinstance(v, dict)
            ],
        }
    if kind == "effects":
        return {
            "document_id": value.get("document_id"),
            "document_kind": value.get("document_kind"),
            "title": value.get("title"),
            "works": value.get("works", []),
            "effect_count": len(value.get("effects", [])),
            "derived": value.get("derived"),
        }
    if kind == "documents":
        return {
            "documents": [
                {"document_id": d.get("document_id"), "kind": d.get("kind"), "title": d.get("title")}
                for d in value.get("documents", [])
                if isinstance(d, dict)
            ]
        }
    if kind == "document":
        return {
            "document_id": value.get("document_id"),
            "kind": value.get("kind"),
            "title": value.get("title"),
        }
    if kind == "compare":
        return {
            "statute_id": value.get("statute_id"),
            "provision": value.get("provision"),
            "left_status": value.get("left_status"),
            "right_status": value.get("right_status"),
            "diff": value.get("diff"),
            "atom_count": len(value.get("change_atoms", [])),
        }
    if kind == "search":
        return {
            "q": value.get("q"),
            "hit_count": len(value.get("hits", [])),
            "works": value.get("works", []),
            "works_inspected": value.get("works_inspected"),
            "bytes_inspected": value.get("bytes_inspected"),
            "scan_complete": value.get("scan_complete"),
            "has_more": value.get("has_more"),
        }
    return value


def project_detail(kind: str, result: Any, requested: object) -> tuple[JsonValue, str, str]:
    """Project a large result to the requested detail level.

    Returns ``(jsonable_data, detail_provided, note)``. ``note`` is non-empty
    only for an explicit qualified outcome (e.g. audit unavailable).
    """
    level = normalize_detail(requested)
    if level == DETAIL_SUMMARY:
        return _summarize(kind, result), DETAIL_SUMMARY, ""
    if level == DETAIL_AUDIT and kind not in _AUDIT_CAPABLE:
        return to_jsonable(result), "audit_unavailable", "no audit ledger for this derived projection"
    return to_jsonable(result), level, ""
