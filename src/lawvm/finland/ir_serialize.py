"""Canonical serialization for LawVM IRNode trees.

The IRNode tree is a frozen recursive structure (``kind``, ``label``,
``text``, ``attrs``, ``children``). This module provides the stable
JSON serialization and deserialization — the canonical on-disk format
for storing parsed IR trees (attachment PDFs, OCR'd statutes, any
structured source that LawVM parsed from non-XML input).

Format::

    {
      "kind": "SECTION",
      "label": "5",
      "text": "",
      "attrs": {"eId": "sec_5"},
      "children": [
        {"kind": "HEADING", "label": null, "text": "Soveltamisala", ...},
        {"kind": "CONTENT", "label": null, "text": "Tätä asetusta...", ...}
      ]
    }

Stable: the five fields (kind, label, text, attrs, children) are the
IRNode's full public surface — no private fields leaked. New attrs
keys are additive (consumers ignore unknown keys).

Versioning: the ``ir_format_version`` field on the wrapper metadata
(not inside individual nodes) tracks schema evolution. Current v1.

Used by:
  - ``data/finland/attachment_ir/`` — checked canonical IR for
    Finlex attachment PDFs, keyed by (statute_id, pdf_name).
  - Future: OCR'd statutes, scanned-source frontends.
"""
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.corpus_store import resolve_data_path

IR_FORMAT_VERSION = 1

def ir_to_json(node: IRNode) -> dict[str, WireValue]:
    """Serialize an IRNode tree to a JSON-compatible dict.

    Pure transform — no side effects, no I/O. The dict is round-trip-safe
    via :func:`ir_from_json`.
    """
    attrs = to_wire_jsonable(
        dict(node.attrs) if node.attrs else {},
        path="FinlandIR.attrs",
    )
    if not isinstance(attrs, dict):
        raise TypeError("FinlandIR.attrs must encode as a mapping")
    children: list[WireValue] = [ir_to_json(child) for child in node.children]
    return {
        "kind": str(node.kind.name),
        "label": node.label,
        "text": node.text,
        "attrs": attrs,
        "children": children,
    }


def ir_from_json(d: Mapping[str, Any]) -> IRNode:
    """Deserialize a JSON-compatible dict back to an IRNode tree.

    Unknown ``kind`` values fall back to ``P`` (reasonable — an unknown
    structural kind is treated as a text-bearing leaf; §1.10 fail loud
    but don't crash the load).
    """
    kind_name = str(d.get("kind") or "")
    try:
        kind = IRNodeKind[kind_name]
    except KeyError:
        kind = IRNodeKind.P
    return IRNode(
        kind=kind,
        label=d.get("label"),
        text=d.get("text", ""),
        attrs=(d["attrs"] if "attrs" in d else {}),
        children=tuple(ir_from_json(c) for c in (d["children"] if "children" in d else [])),
    )


def ir_to_json_str(node: IRNode, *, indent: int = 2) -> str:
    """Serialize an IRNode tree to a JSON string."""
    return json.dumps(ir_to_json(node), ensure_ascii=False, indent=indent)


def ir_from_json_str(s: str) -> IRNode:
    """Deserialize a JSON string to an IRNode tree."""
    return ir_from_json(json.loads(s))


# ---------------------------------------------------------------------------
# Canonical file store (under the canonical data root; not git-tracked)
# ---------------------------------------------------------------------------


def attachment_ir_store_dir() -> Path:
    """Checked attachment IR store under the canonical data root.

    OPTIONAL replay input: the replay fold does not consume attachment
    supplements.  When the store is absent, supplements are parsed live from
    the selected PDF bytes and the replay records the observation
    ``FI.ATTACHMENT_IR_STORE_ABSENT``; a stored IR can differ from a live
    parse, so the absence must stay visible.
    """
    return resolve_data_path("finland", "attachment_ir")


def attachment_ir_path(statute_id: str, pdf_name: str) -> Path:
    """Canonical path for one stored attachment IR file."""
    safe_sid = statute_id.replace("/", "_")
    safe_pdf = pdf_name.replace("/", "_").replace(".pdf", ".json")
    return attachment_ir_store_dir() / safe_sid / safe_pdf


@dataclass(frozen=True, slots=True, kw_only=True)
class AttachmentIRRecord:
    """One canonical attachment IR together with its recorded source binding."""

    statute_id: str
    pdf_name: str
    ir: IRNode
    source_ref: str
    pdf_sha256: str
    extraction_method: str

    def __post_init__(self) -> None:
        if type(self.ir) is not IRNode:
            raise TypeError("attachment IR record requires an exact IRNode")
        for name, value in (
            ("statute_id", self.statute_id),
            ("pdf_name", self.pdf_name),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"attachment IR record {name} must be non-empty")
        if type(self.source_ref) is not str:
            raise TypeError("attachment IR record source ref must be text")
        if self.pdf_sha256 and not (
            len(self.pdf_sha256) == 64
            and all(character in "0123456789abcdef" for character in self.pdf_sha256)
        ):
            raise ValueError("attachment IR record digest must be empty or sha256 hex")
        if type(self.extraction_method) is not str:
            raise TypeError("attachment IR record extraction method must be text")


def load_attachment_ir_record(
    statute_id: str,
    pdf_name: str,
) -> AttachmentIRRecord | None:
    """Load one canonical attachment IR with the source metadata it records.

    Returns the IRNode tree and its source locator/digest, or ``None`` when
    no canonical file exists
    (the caller falls back to live extraction).

    Tolerates either of two on-disk wrapper shapes:

      * the canonical :func:`store_attachment_ir` schema (``{"ir": …, "meta": …}``),
      * the ``lawvm.source_document_ir.d0`` schema produced by the
        SourceDocumentIR pipeline (``{"root": …, "source": …, "extraction": …}``).

    Both wrap the same IRNode JSON tree under different keys; the loader
    reads whichever is present and falls back to ``None`` if the file is
    unreadable or carries neither. (The D0 schema is the source-document-
    level wrapper; it is not a "legacy" path the loader is asked to
    deprecate — the goal is one wrapper, but the D0 fixture predates the
    serializer, so the read-time tolerance lets the canonical store
    migrate file-by-file rather than in one big-bang rewrite.)
    """
    path = attachment_ir_path(statute_id, pdf_name)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    wrapped = data.get("ir")
    wrapped = data.get("root") if wrapped is None else wrapped
    if not isinstance(wrapped, dict):
        return None

    source_ref = ""
    pdf_sha256 = ""
    extraction_method = ""
    meta = data.get("meta")
    if isinstance(meta, dict):
        source_ref = str(meta.get("source_ref") or "")
        pdf_sha256 = str(meta.get("pdf_sha256") or "")
        extraction_method = str(meta.get("extraction_method") or "")
    else:
        source = data.get("source")
        if isinstance(source, dict):
            source_ref = str(source.get("locator") or "")
            pdf_sha256 = str(source.get("raw_sha256") or "")
        extraction = data.get("extraction")
        if isinstance(extraction, dict):
            extraction_method = str(extraction.get("producer_id") or "")
    try:
        ir = ir_from_json(wrapped)
    except (KeyError, TypeError, ValueError):
        return None
    return AttachmentIRRecord(
        statute_id=statute_id,
        pdf_name=pdf_name,
        ir=ir,
        source_ref=source_ref,
        pdf_sha256=pdf_sha256,
        extraction_method=extraction_method,
    )


def load_attachment_ir(statute_id: str, pdf_name: str) -> IRNode | None:
    """Load a git-tracked canonical attachment IR if present.

    Compatibility projection of :func:`load_attachment_ir_record`; callers
    that need the recorded source provenance use the record directly.
    """
    record = load_attachment_ir_record(statute_id, pdf_name)
    return None if record is None else record.ir


def store_attachment_ir(
    statute_id: str,
    pdf_name: str,
    ir: IRNode,
    *,
    source_ref: str = "",
    extraction_method: str = "",
    pdf_sha256: str = "",
) -> Path:
    """Persist an attachment IR tree to the canonical git-tracked store.

    Creates the directory if needed. Writes atomically (tmp + rename).
    Returns the path written to.
    """
    path = attachment_ir_path(statute_id, pdf_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "ir_format_version": IR_FORMAT_VERSION,
        "ir": ir_to_json(ir),
        "meta": {
            "statute_id": statute_id,
            "pdf_name": pdf_name,
            "source_ref": source_ref,
            "extraction_method": extraction_method,
            "pdf_sha256": pdf_sha256,
        },
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def list_stored_attachment_irs() -> list[Path]:
    """List all canonical attachment IR files in the store."""
    store = attachment_ir_store_dir()
    if not store.exists():
        return []
    return sorted(store.rglob("*.json"))


# ---------------------------------------------------------------------------
# Content-addressed runtime cache (non-git; speed only)
# ---------------------------------------------------------------------------

def attachment_ir_cache_dir() -> Path:
    """Content-addressed memo of live attachment parses, keyed by PDF sha256.

    Not a replay input: a miss re-runs the same live parse.
    """
    return resolve_data_path("finland", ".attachment_ir_cache")


def load_cached_ir(pdf_bytes: bytes) -> tuple[IRNode, dict[str, Any]] | None:
    """Load from the runtime content-addressed cache (NOT the git store).

    The cache is keyed on pdf_bytes sha256 — stable across runs as long
    as the PDF content doesn't change. This is a speed optimisation; the
    canonical store is :func:`load_attachment_ir` (git-tracked).
    """
    import hashlib

    key = hashlib.sha256(pdf_bytes).hexdigest()
    path = attachment_ir_cache_dir() / f"{key}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ir_from_json(data["ir"]), (data["meta"] if "meta" in data else {})
    except (json.JSONDecodeError, KeyError):
        return None


def store_cached_ir(
    pdf_bytes: bytes,
    ir: IRNode,
    *,
    pdf_name: str,
    source_ref: str,
    extraction_method: str,
    pdf_text_length: int | None = None,
) -> None:
    """Persist to the runtime content-addressed cache."""
    import hashlib
    from datetime import date

    key = hashlib.sha256(pdf_bytes).hexdigest()
    cache_dir = attachment_ir_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{key}.json"
    meta: dict[str, Any] = {
        "pdf_name": pdf_name,
        "source_ref": source_ref,
        "extraction_method": extraction_method,
        "cached_at": date.today().isoformat(),
        "sha256": key,
    }
    if pdf_text_length is not None:
        meta["pdf_text_length"] = pdf_text_length
    data = {
        "ir": ir_to_json(ir),
        "meta": meta,
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
