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

from collections.abc import Mapping
from typing import Any

from lawvm.substrate.canonical_json import JsonValue
from lawvm.api.domain import (
    DETAIL_AUDIT,
    DETAIL_SUMMARY,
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
    if not isinstance(payload, Mapping):
        return {}
    out: dict[str, JsonValue] = {}
    for key in ("schema", "spec_version", "provision_status", "jurisdiction", "statute_id", "title"):
        if key in payload:
            out[key] = to_jsonable(payload[key])
    out["query"] = to_jsonable(payload.get("query"))
    out["resolved_address"] = to_jsonable(payload.get("resolved_address"))
    version = payload.get("version")
    if isinstance(version, Mapping):
        out["version"] = {
            key: to_jsonable(version[key])
            for key in ("effective", "enacted", "expires", "variant_kind", "content_state")
            if key in version
        }
    elif "version" in payload:
        # The explicit null is part of the §7.5 withholding contract: a
        # blocking summary must still decode through StateResult.
        out["version"] = None
    hashes = payload.get("hashes")
    if isinstance(hashes, Mapping):
        out["hashes"] = {
            key: to_jsonable(hashes[key]) for key in ("content_hash", "derived_state_hash") if key in hashes
        }
    text = payload.get("text")
    if isinstance(text, Mapping):
        from lawvm.api.selected_read import summary_text_projection

        projected_text = summary_text_projection(
            text,
            admitted_value_root=payload.get("admitted_value_root"),
        )
        receipt = projected_text.pop("projection_loss_receipt", None)
        out["text"] = projected_text
        if receipt is not None:
            out["projection_loss_receipt"] = receipt
    selection = payload.get("selection")
    if isinstance(selection, Mapping):
        selection_status = selection.get("selection_status", selection.get("status"))
        out["selection"] = {"selection_status": to_jsonable(selection_status)}
    lineage = payload.get("lineage")
    if isinstance(lineage, Mapping):
        out["lineage"] = {"status": to_jsonable(lineage.get("status"))}
    # Carry the materialization-integrity projection verbatim: lower detail
    # may omit data but never improves a claim, and this member is
    # control-plane evidence for the non-selected statuses. (Core alone
    # conserves the complete account; this is its named lossy projection.)
    integrity = payload.get("materialization_integrity")
    if isinstance(integrity, Mapping):
        out["materialization_integrity"] = to_jsonable(integrity)
    return out


def _list_member(value: dict[str, JsonValue], key: str) -> list[JsonValue]:
    """Return a projected list member; an absent key is empty, a non-list fails loud."""

    member = value.get(key, [])
    if not isinstance(member, list):
        raise TypeError(f"projected member {key!r} must be a list, got {type(member).__name__}")
    return member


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
                for v in _list_member(value, "versions")
                if isinstance(v, dict)
            ],
        }
    if kind == "effects":
        return {
            "document_id": value.get("document_id"),
            "document_kind": value.get("document_kind"),
            "title": value.get("title"),
            "works": value.get("works", []),
            "effect_count": len(_list_member(value, "effects")),
            "derived": value.get("derived"),
        }
    if kind == "proposal_citation_effects":
        return {
            "proposal_reference": value.get("proposal_reference"),
            "jurisdiction": value.get("jurisdiction"),
            "proposal_resolution": value.get("proposal_resolution"),
            "proposal_document_available": value.get("proposal_document_available"),
            "effect_basis": value.get("effect_basis"),
            "present": value.get("present"),
            "coverage": value.get("coverage"),
            # Summary drops effect bodies, never the basis of the coverage
            # claim: the served-graph population and the one-carrier limit are
            # what make `complete` mean something to a summary consumer.
            "limits": value.get("limits", []),
            "works_scanned_count": len(_list_member(value, "works_scanned")),
            "works_with_citation": value.get("works_with_citation", []),
            "effect_count": len(_list_member(value, "effects")),
            "residual_count": len(_list_member(value, "residuals")),
            "derived": value.get("derived"),
        }
    if kind == "documents":
        return {
            "documents": [
                {"document_id": d.get("document_id"), "kind": d.get("kind"), "title": d.get("title")}
                for d in _list_member(value, "documents")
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
        summary = {
            "statute_id": value.get("statute_id"),
            "provision": value.get("provision"),
            "left_status": value.get("left_status"),
            "right_status": value.get("right_status"),
            "comparison_status": value.get("comparison_status"),
            "blocking_sides": value.get("blocking_sides", []),
            "diff": value.get("diff"),
            "atom_count": len(_list_member(value, "change_atoms")),
        }
        # Conserve the side accounts: lower detail never improves a claim.
        for key in ("left_materialization_integrity", "right_materialization_integrity"):
            if value.get(key) is not None:
                summary[key] = value.get(key)
        return summary
    if kind == "search":
        summary: dict[str, JsonValue] = {
            "q": value.get("q"),
            "hit_count": len(_list_member(value, "hits")),
            "works": value.get("works", []),
            "works_inspected": value.get("works_inspected"),
            "bytes_inspected": value.get("bytes_inspected"),
            "scan_complete": value.get("scan_complete"),
            "has_more": value.get("has_more"),
        }
        # A summary may omit hit bodies, but has_more without next_cursor
        # cannot be resumed. The cursor lives in the data object because
        # RemoteService.search returns payload["data"] only.
        if value.get("has_more") is True:
            summary["next_cursor"] = value.get("next_cursor")
        if "available" in value:
            summary["available"] = value.get("available")
        return summary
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
