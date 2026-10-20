"""``fi-parallel-pit-align`` — PIT-pair alignment census (BL-STRUCT-01 over consolidated history).

The originals-based address-universe alignment (``fi-parallel-address-align``) measures
the *enacted original* fin/sv expressions. This census answers Q16 from
``pro_on_fin_swe_dual_support_2026-08-07_qa1.md`` — **does that alignment hold over
consolidated PIT history?** Amendments are precisely where paths, sections and payload
structures can diverge between the two authentic expressions.

For every *commensurate* FI/SV PIT pair (a shared consolidated version tag of one work),
it loads both languages through the SAME neutral core loader and compares their
canonical address universes at topology and normalized-label levels — identical
machinery to the originals aligner, so the rates are directly comparable.

RELIANCE FRAMING (Source-plane measurement, AGENTS.md §2.10): locators, sha256 hashes,
counts and typed terminal verdicts only. A PIT pair that diverges is an *observed
paired-expression divergence to journal*, never a replay mutation. Offline-only
(determinism firewall). No schema freeze, no shared node IDs, no legal-state change.
"""
import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.finland.consolidated_artifacts import extract_consolidated_xml_identity
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_address_align import (
    _compare_pair,
    _neutral_analysis,
)
from lawvm.tools.fi_parallel_source_census import _bucket_sources

SCHEMA = "fi_parallel_pit_align.v0"
KIND = "lawvm.fi.parallel_pit_align.v0"
LANGUAGES: tuple[str, ...] = ("fin", "swe")
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_pit_align_v0.jsonl"
SUMMARY_NAME = "fi_parallel_pit_align_summary_v0.json"

#: Terminal statuses for a single FI/SV PIT pair (same vocabulary as the aligner).
TERMINAL_STATUSES: tuple[str, ...] = (
    "exact",
    "divergent",
    "structural_divergent",
    "normalization_collision",
    "unreadable",
)

@dataclass(frozen=True, slots=True)
class PitAlignRow:
    """One totally-accounted (work, shared-PIT-version) pair row."""

    schema: str
    work_id: str
    version: str  # shared consolidated version tag (the embedded version/event)
    align_status: str  # TERMINAL_STATUSES
    topology_match: bool | None
    fin_universe_size: int
    swe_universe_size: int
    matched: int
    fi_only: int
    swe_only: int
    collision_fin: int
    collision_swe: int
    fin_sha: str
    swe_sha: str
    date_consolidated_fin: str  # ISO "" when unreadable
    date_consolidated_swe: str
    date_skewed: bool | None  # dateConsolidated differs; None if either unreadable


@dataclass
class PitAlignmentAccount:
    rows: list[PitAlignRow] = field(default_factory=list)
    works: tuple[str, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)


def _sha16(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()[:16]


def _pit_locator(sid: str, lang: str, version: str) -> str:
    return f"finlex://sd-cons/{sid}/{lang}@{version}/main.xml"


def _consolidated_date(payload: bytes, lang: str) -> str:
    """Return ``dateConsolidated`` ISO for one consolidated payload.

    ``extract_consolidated_xml_identity`` is itself defensive: malformed XML
    returns the empty ``ConsolidatedXmlIdentity`` (no raise), so the result is
    ``""`` for an unreadable payload.
    """
    identity = extract_consolidated_xml_identity(payload, preferred_lang=lang)
    return identity.date_consolidated.isoformat() if identity.date_consolidated else ""


def assess(
    archive: Any,
    *,
    limit: int | None = None,
) -> PitAlignmentAccount:
    """Run the PIT-pair alignment census over a read-only archive."""
    buckets = _bucket_sources(archive)
    works = sorted(buckets.work_universe())
    if limit is not None:
        works = works[:limit]

    rows: list[PitAlignRow] = []
    status_counts = Counter()
    work_shared_pit_count: Counter = Counter()  # per work, number of shared versions assessed
    work_all_exact: Counter = Counter()
    date_skew_counts: Counter = Counter()
    divergence_examples: list[dict[str, Any]] = []

    for sid in works:
        shared = sorted(buckets.pits["fin"].get(sid, set()) & buckets.pits["swe"].get(sid, set()))
        if not shared:
            continue
        work_shared_pit_count[sid] = len(shared)
        exact_versions = 0
        for version in shared:
            fin_payload = archive.get(_pit_locator(sid, "fin", version))
            swe_payload = archive.get(_pit_locator(sid, "swe", version))
            if fin_payload is None or swe_payload is None:
                continue
            fin_raw, fin_norm, fin_topo, _frbr, _sup = _neutral_analysis(fin_payload)
            swe_raw, swe_norm, swe_topo, _frbr2, _sup2 = _neutral_analysis(swe_payload)
            date_fin = _consolidated_date(fin_payload, "fin")
            date_swe = _consolidated_date(swe_payload, "swe")
            if fin_norm is None or swe_norm is None:
                status, topology_match = "unreadable", None
                matched = fi_only = swe_only = 0
                collision_fin: set[str] = set()
                collision_swe: set[str] = set()
                fi_sample: tuple[str, ...] = ()
                swe_sample: tuple[str, ...] = ()
            else:
                status, topology_match, matched, fi_only, swe_only, collision_fin, collision_swe = (
                    _compare_pair(fin_norm, fin_topo, swe_norm, swe_topo)
                )
                fin_set = set(fin_norm)
                swe_set = set(swe_norm)
                fi_sample = tuple(sorted(fin_set - swe_set)[:6])
                swe_sample = tuple(sorted(swe_set - fin_set)[:6])
            date_skewed = None if (not date_fin or not date_swe) else date_fin != date_swe
            rows.append(
                PitAlignRow(
                    schema=SCHEMA, work_id=sid, version=version, align_status=status,
                    topology_match=topology_match,
                    fin_universe_size=len(set(fin_norm)) if fin_norm is not None else 0,
                    swe_universe_size=len(set(swe_norm)) if swe_norm is not None else 0,
                    matched=matched, fi_only=fi_only, swe_only=swe_only,
                    collision_fin=len(collision_fin), collision_swe=len(collision_swe),
                    fin_sha=_sha16(fin_payload), swe_sha=_sha16(swe_payload),
                    date_consolidated_fin=date_fin, date_consolidated_swe=date_swe,
                    date_skewed=date_skewed,
                )
            )
            status_counts[status] += 1
            if status == "exact":
                exact_versions += 1
            if date_skewed is True:
                date_skew_counts["skewed"] += 1
            elif date_skewed is False:
                date_skew_counts["aligned"] += 1
            if status in ("divergent", "structural_divergent") and len(divergence_examples) < 12:
                divergence_examples.append(
                    {
                        "work_id": sid,
                        "version": version,
                        "align_status": status,
                        "fi_only": list(fi_sample),
                        "swe_only": list(swe_sample),
                    }
                )
        if work_shared_pit_count[sid] and exact_versions == work_shared_pit_count[sid]:
            work_all_exact[sid] += 1

    summary = _build_summary(
        works=works,
        rows=rows,
        status_counts=status_counts,
        work_shared_pit_count=work_shared_pit_count,
        work_all_exact=work_all_exact,
        date_skew_counts=date_skew_counts,
        divergence_examples=divergence_examples,
    )
    return PitAlignmentAccount(rows=rows, works=tuple(works), summary=summary)


def _build_summary(
    *,
    works: list[str],
    rows: list[PitAlignRow],
    status_counts: Counter,
    work_shared_pit_count: Counter,
    work_all_exact: Counter,
    date_skew_counts: Counter,
    divergence_examples: list[dict[str, Any]],
) -> dict[str, Any]:
    total_pairs = len(rows)
    works_with_shared = len(work_shared_pit_count)
    statuses = {status: status_counts.get(status, 0) for status in TERMINAL_STATUSES}
    analyzable = sum(statuses[s] for s in ("exact", "divergent", "structural_divergent", "normalization_collision"))
    exact_rate = statuses["exact"] / analyzable if analyzable else 0.0
    fin_total = sum(r.fin_universe_size for r in rows)
    swe_total = sum(r.swe_universe_size for r in rows)
    matched_total = sum(r.matched for r in rows)
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "work_count": len(works),
        "works_with_shared_pit": works_with_shared,
        "pit_pair_count": total_pairs,
        "pairs_per_work": {
            "median": _median(list(work_shared_pit_count.values())),
            "max": max(work_shared_pit_count.values(), default=0),
        },
        "statuses": statuses,
        "rates": {
            "exact_of_analyzable_pairs": round(exact_rate, 4),
            "fin_matched_fraction": round(matched_total / fin_total, 4) if fin_total else 0.0,
            "swe_matched_fraction": round(matched_total / swe_total, 4) if swe_total else 0.0,
            "note": (
                "per SHARED FI/SV PIT pair, using the same neutral analysis + normalizer as "
                "the originals aligner (fi-parallel-address-align) so the rates are comparable. "
                "Originals: 90.07% exact (v0 hardened)."
            ),
        },
        "work_level": {
            "works_all_shared_pit_versions_exact": len(work_all_exact),
            "works_some_divergence": works_with_shared - len(work_all_exact),
            "note": "a work is all-exact when EVERY shared PIT version pair aligns exactly.",
        },
        "date_consolidation_skew": {
            "skewed": date_skew_counts["skewed"],
            "aligned": date_skew_counts["aligned"],
            "unreadable": date_skew_counts["unreadable"],
            "note": "dateConsolidated differs between the languages for the same version tag — keeper-lag hypothesis, not automatically a legal-text divergence (BL-TIME-01).",
        },
        "divergence_examples": divergence_examples,
        "known_gaps": [
            "v0 is offline-only and measures the CACHED consolidated PIT pairs.",
            "Body-root address paths only; facet/ordinal/supplement-root coverage is a documented gap (same as the originals aligner).",
            "Same version tag is assumed to denote the same consolidation event; dateConsolidated is recorded per side for the skew check.",
        ],
    }


def _median(values: list[int]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    n = len(s)
    mid = n // 2
    return float(s[mid]) if n % 2 else (s[mid - 1] + s[mid]) / 2.0


def _row_to_dict(row: PitAlignRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "version": row.version,
        "align_status": row.align_status,
        "topology_match": row.topology_match,
        "fin_universe_size": row.fin_universe_size,
        "swe_universe_size": row.swe_universe_size,
        "matched": row.matched,
        "fi_only": row.fi_only,
        "swe_only": row.swe_only,
        "collision_fin": row.collision_fin,
        "collision_swe": row.collision_swe,
        "fin_sha": row.fin_sha,
        "swe_sha": row.swe_sha,
        "date_consolidated_fin": row.date_consolidated_fin,
        "date_consolidated_swe": row.date_consolidated_swe,
        "date_skewed": row.date_skewed,
    }


def _emit(account: PitAlignmentAccount, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    rows = [_row_to_dict(r) for r in account.rows]
    write_jsonl(jsonl_path, rows)
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(account.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, summary_path


def pit_align_headline(account: PitAlignmentAccount) -> str:
    s = account.summary
    st = s["statuses"]
    lines = [
        "FI↔SV consolidated-PIT-pair alignment census (BL-STRUCT-01 over PIT history, offline v0)",
        "  Source-plane measurement. Answers Q16: does originals alignment hold over PIT history?",
        f"  works: {s['work_count']}   works-with-shared-PIT: {s['works_with_shared_pit']}   PIT pairs: {s['pit_pair_count']}",
        f"  pairs per work: median {s['pairs_per_work']['median']}   max {s['pairs_per_work']['max']}",
        "  per-PIT-pair alignment:",
        f"    exact: {st['exact']}   divergent: {st['divergent']}   structural_divergent: {st['structural_divergent']}",
        f"    normalization_collision: {st['normalization_collision']}   unreadable: {st['unreadable']}",
        f"    exact of analyzable pairs: {s['rates']['exact_of_analyzable_pairs']}",
        "  work-level:",
        f"    all shared PIT versions exact: {s['work_level']['works_all_shared_pit_versions_exact']}   "
        f"some divergence: {s['work_level']['works_some_divergence']}",
        f"  date-consolidation skew: {s['date_consolidation_skew']}",
        f"  divergence examples: {len(s['divergence_examples'])} (see summary json)",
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

    jsonl_path, summary_path = _emit(account, out_dir)
    if emit_json:
        print(json.dumps(account.summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(pit_align_headline(account))
    print(f"  wrote {len(account.rows)} PIT-pair rows → {jsonl_path}")
    print(f"  wrote summary                   → {summary_path}")
    return 0
