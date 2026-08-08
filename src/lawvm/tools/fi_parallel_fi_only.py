"""``fi-parallel-fi-only`` — QA3 A6 technical census: FI-only tags + FI-only amenders.

The number that matters in the bilingual program is NOT 7,518 FI-only version
tags or 599 FI-only amenders. It is:

    FI legal-state boundaries for which no equivalent Swedish state can be found.

This offline census decomposes both sets so that number is answerable:

PART A — the 7,518 FI-only PIT version tags. For every FI-only tag of a work:

  * raw source sha256 (archive artifact digest);
  * canonical semantic state root (domain-separated per-address root, the same
    machinery as the snapshot-to-event resolver);
  * ``sv_equivalent``: NONE (no Swedish snapshot has the same state root),
    PRESENT_IN_SV (some Swedish snapshot already carries the same state), or
    REPUBLICATION (the immediately-preceding Finnish snapshot carried the same
    state — no new legal boundary);
  * ``legal_boundary``: True only for NONE-equivalent, non-republication tags.

PART B — the 599 FI-only amenders (amendment acts detected via the docTitle
``muuttamisesta`` signal with NO Swedish original source). Per amender: work
kind, year, source role, archive presence (FI source present / SV absent),
document language metadata (embedded FRBRlanguage), and known-missing-source
registry membership.

LIMITS (QA3 A6 keeps the technical half honest): live Finlex availability is
NOT measured here — this is archive-only and offline. The "distinct legal
boundary" count is tag-level state-root classification, not an event mapping
(compiled event resolution stays with the snapshot-to-event resolver). No
replay authority, no legal-state change.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Optional

from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_snapshot_events import _semantic_state_root
from lawvm.tools.fi_parallel_amendment_chain import _is_amendment_act
from lawvm.tools.fi_parallel_source_census import _bucket_sources

SCHEMA = "fi_parallel_fi_only.v0"
KIND = "lawvm.fi.parallel_fi_only.v0"
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = Path("data/fi/evidence")

JSONL_NAME = "fi_parallel_fi_only_v0.jsonl"
AMENDER_JSONL_NAME = "fi_parallel_fi_only_amenders_v0.jsonl"
SUMMARY_NAME = "fi_parallel_fi_only_summary_v0.json"


class FiOnlyEquivalence(StrEnum):
    """Closed classification for an FI-only PIT tag.

    ``SOURCE_UNAVAILABLE`` is deliberately not a legal boundary: a missing or
    unreadable source cannot prove that Finnish state differs from Swedish
    state.  Keeping it as a terminal value preserves the census row without
    turning an acquisition failure into legal-state evidence.
    """

    NONE = "none"
    PRESENT_IN_SV = "present_in_sv"
    REPUBLICATION = "republication"
    SOURCE_UNAVAILABLE = "source_unavailable"


@dataclass(frozen=True, slots=True)
class FiOnlyTagRow:
    schema: str
    work_id: str
    version: str
    raw_source_sha256: str
    canonical_state_root: str
    sv_equivalent: FiOnlyEquivalence
    nearest_sv_version: str
    legal_boundary: bool
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FiOnlyAmenderRow:
    schema: str
    work_id: str
    year: str
    work_kind: str
    source_role: str
    archive_fi_source: bool
    archive_sv_source: bool
    frbr_language: str
    in_known_missing_sources: bool


@dataclass
class FiOnlyAccount:
    tag_rows: list[FiOnlyTagRow] = field(default_factory=list)
    amender_rows: list[FiOnlyAmenderRow] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _pit_locator(sid: str, lang: str, version: str) -> str:
    return f"finlex://sd-cons/{sid}/{lang}@{version}/main.xml"


def _frbr_language(payload: bytes) -> str:
    import lxml.etree as etree

    try:
        tree = etree.fromstring(payload)
    except etree.XMLSyntaxError:
        return ""
    el = tree.find(".//{*}FRBRlanguage")
    return (el.get("language") or "") if el is not None else ""


def _assess_tags(
    archive: Any,
    buckets: Any,
) -> list[FiOnlyTagRow]:
    rows: list[FiOnlyTagRow] = []
    for sid in sorted(buckets.work_universe()):
        fin_versions = sorted(buckets.pits["fin"].get(sid, set()))
        swe_versions = sorted(buckets.pits["swe"].get(sid, set()))
        fi_only = sorted(set(fin_versions) - set(swe_versions))
        if not fi_only:
            continue

        # Canonical roots for ALL cached FI + SV snapshots of the work.
        roots: dict[tuple[str, str], str] = {}
        for version in fin_versions:
            payload = archive.get(_pit_locator(sid, "fin", version))
            if payload is not None:
                root = _semantic_state_root(payload)
                roots[("fin", version)] = root[0] if root else ""
        for version in swe_versions:
            payload = archive.get(_pit_locator(sid, "swe", version))
            if payload is not None:
                root = _semantic_state_root(payload)
                roots[("swe", version)] = root[0] if root else ""

        all_versions = sorted(set(fin_versions) | set(swe_versions))
        for version in fi_only:
            root = roots.get(("fin", version), "")
            payload = archive.get(_pit_locator(sid, "fin", version))
            raw_hash = _sha256(payload) if payload is not None else ""

            sv_equivalent = FiOnlyEquivalence.SOURCE_UNAVAILABLE
            nearest_sv = ""
            if root:
                sv_same = [v for v in swe_versions if roots.get(("swe", v)) == root]
                if sv_same:
                    sv_equivalent = FiOnlyEquivalence.PRESENT_IN_SV
                    nearest_sv = sv_same[0]
                else:
                    idx = all_versions.index(version)
                    prev = all_versions[idx - 1] if idx > 0 else None
                    if prev is not None and roots.get(("fin", prev)) == root:
                        sv_equivalent = FiOnlyEquivalence.REPUBLICATION
                        nearest_sv = prev
                    elif prev is not None and roots.get(("swe", prev)) == root:
                        sv_equivalent = FiOnlyEquivalence.PRESENT_IN_SV
                        nearest_sv = prev
                    else:
                        sv_equivalent = FiOnlyEquivalence.NONE
            legal_boundary = sv_equivalent is FiOnlyEquivalence.NONE

            rows.append(
                FiOnlyTagRow(
                    schema=SCHEMA,
                    work_id=sid,
                    version=version,
                    raw_source_sha256=raw_hash,
                    canonical_state_root=root,
                    sv_equivalent=sv_equivalent,
                    nearest_sv_version=nearest_sv,
                    legal_boundary=legal_boundary,
                    evidence_refs=(_pit_locator(sid, "fin", version),),
                )
            )
    return rows


def _assess_amenders(archive: Any, buckets: Any) -> list[FiOnlyAmenderRow]:
    from lawvm.finland.transparent_store import _KNOWN_MISSING_SOURCES

    rows: list[FiOnlyAmenderRow] = []
    for sid in sorted(buckets.work_universe()):
        if sid not in buckets.originals["fin"]:
            continue
        fin_payload = archive.get(f"finlex://sd/{sid}/fin/main.xml")
        if fin_payload is None:
            continue
        if not _is_amendment_act(fin_payload):
            continue
        has_sv = sid in buckets.originals["swe"]
        if has_sv:
            continue  # only FI-only amenders
        year = sid.split("/", 1)[0]
        rows.append(
            FiOnlyAmenderRow(
                schema=SCHEMA,
                work_id=sid,
                year=year,
                work_kind="act",
                source_role="amender",
                archive_fi_source=True,
                archive_sv_source=False,
                frbr_language=_frbr_language(fin_payload),
                in_known_missing_sources=sid in _KNOWN_MISSING_SOURCES,
            )
        )
    return rows


def assess(archive: Any, *, limit: Optional[int] = None) -> FiOnlyAccount:
    if limit is not None and limit < 0:
        raise ValueError("limit must be non-negative")
    buckets = _bucket_sources(archive)
    tag_rows = _assess_tags(archive, buckets)
    if limit is not None:
        tag_rows = tag_rows[:limit]
    amender_rows = _assess_amenders(archive, buckets)

    summary = _build_summary(tag_rows, amender_rows)
    return FiOnlyAccount(tag_rows=tag_rows, amender_rows=amender_rows, summary=summary)


def _build_summary(
    tag_rows: list[FiOnlyTagRow],
    amender_rows: list[FiOnlyAmenderRow],
) -> dict[str, Any]:
    distinct_tags = {(r.work_id, r.version) for r in tag_rows}
    distinct_hashes = {r.raw_source_sha256 for r in tag_rows if r.raw_source_sha256}
    distinct_roots = {r.canonical_state_root for r in tag_rows if r.canonical_state_root}
    sv_equiv = Counter(r.sv_equivalent for r in tag_rows)
    boundaries = [r for r in tag_rows if r.legal_boundary]
    boundary_tags = {(r.work_id, r.version) for r in boundaries}
    boundary_roots = {r.canonical_state_root for r in boundaries}

    amender_years = Counter(r.year for r in amender_rows)
    amender_frbr = Counter(r.frbr_language for r in amender_rows)

    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "fi_only_tags": {
            "rows": len(tag_rows),
            "distinct_tags": len(distinct_tags),
            "distinct_raw_source_hashes": len(distinct_hashes),
            "distinct_canonical_state_roots": len(distinct_roots),
            "sv_equivalent_classification": dict(sv_equiv),
            "legal_boundaries": {
                "count": len(boundaries),
                "distinct_tags": len(boundary_tags),
                "distinct_state_roots": len(boundary_roots),
                "note": (
                    "FI-only tags that are neither present in any Swedish snapshot "
                    "nor republications of the preceding Finnish snapshot — FI legal "
                    "state boundaries with no equivalent observed Swedish state (tag-level; "
                    "event mapping is the snapshot-to-event resolver's job)"
                ),
            },
        },
        "fi_only_amenders": {
            "rows": len(amender_rows),
            "by_year": dict(sorted(amender_years.items())),
            "document_language_metadata": dict(amender_frbr),
            "source_role": "amender",
            "note": (
                "amendment acts detected via the docTitle 'muuttamisesta' signal with no "
                "Swedish original in the archive; live Finlex availability is NOT measured "
                "(offline)"
            ),
        },
        "known_gaps": [
            "Archive-only: live Finlex availability for FI-only tags/amenders is not checked offline.",
            "legal_boundary is tag-level state-root classification, not an event mapping.",
            "Swedish manifestations present live but absent from the archive are not enumerable offline.",
            "document_language_metadata is the embedded FRBRlanguage of the FI source.",
            "source_unavailable is not a legal boundary; it records a missing or unreadable PIT payload.",
        ],
    }


def _tag_to_dict(row: FiOnlyTagRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "version": row.version,
        "raw_source_sha256": row.raw_source_sha256,
        "canonical_state_root": row.canonical_state_root,
        "sv_equivalent": row.sv_equivalent.value,
        "nearest_sv_version": row.nearest_sv_version,
        "legal_boundary": row.legal_boundary,
        "evidence_refs": list(row.evidence_refs),
    }


def _amender_to_dict(row: FiOnlyAmenderRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "year": row.year,
        "work_kind": row.work_kind,
        "source_role": row.source_role,
        "archive_fi_source": row.archive_fi_source,
        "archive_sv_source": row.archive_sv_source,
        "frbr_language": row.frbr_language,
        "in_known_missing_sources": row.in_known_missing_sources,
    }


def _emit(account: FiOnlyAccount, out_dir: Path) -> tuple[Path, Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    amender_jsonl_path = out_dir / AMENDER_JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    write_jsonl(jsonl_path, [_tag_to_dict(r) for r in account.tag_rows])
    write_jsonl(amender_jsonl_path, [_amender_to_dict(r) for r in account.amender_rows])
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(account.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, amender_jsonl_path, summary_path


def fi_only_headline(account: FiOnlyAccount) -> str:
    s = account.summary
    tags = s["fi_only_tags"]
    amenders = s["fi_only_amenders"]
    lines = [
        "FI-only technical census (QA3 A6, offline v0)",
        "  FI-only PIT version tags:",
        f"    rows: {tags['rows']}   distinct tags: {tags['distinct_tags']}   "
        f"distinct raw hashes: {tags['distinct_raw_source_hashes']}   "
        f"distinct state roots: {tags['distinct_canonical_state_roots']}",
        f"    sv-equivalent: {dict(tags['sv_equivalent_classification'])}",
        f"    LEGAL BOUNDARIES (no equivalent SV state, not republication): "
        f"{tags['legal_boundaries']['count']} rows / {tags['legal_boundaries']['distinct_tags']} "
        f"tags / {tags['legal_boundaries']['distinct_state_roots']} state roots",
        "  FI-only amenders (no SV original):",
        f"    rows: {amenders['rows']}   languages: {dict(amenders['document_language_metadata'])}",
    ]
    return "\n".join(lines)


def main(args: argparse.Namespace) -> int:
    from lawvm.corpus_store import open_corpus_archive

    archive_name = getattr(args, "archive", None) or DEFAULT_ARCHIVE
    out_dir = Path(getattr(args, "out_dir", None) or DEFAULT_OUT_DIR)
    limit = getattr(args, "limit", None)
    emit_json = bool(getattr(args, "json", False))

    archive, _path, _rule = open_corpus_archive(archive_name)
    try:
        account = assess(archive, limit=limit)
    finally:
        archive.close()

    jsonl_path, amender_jsonl_path, summary_path = _emit(account, out_dir)
    if emit_json:
        print(json.dumps(account.summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(fi_only_headline(account))
    print(f"  wrote {len(account.tag_rows)} tag rows + {len(account.amender_rows)} amender rows → {jsonl_path}")
    print(f"  wrote amender rows                → {amender_jsonl_path}")
    print(f"  wrote summary                     → {summary_path}")
    return 0
