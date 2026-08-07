"""``fi-parallel-observed-pits`` — Rail A: observed Finnish/Swedish PIT state inventory.

The largest trajectory correction in ``pro_on_fin_swe_dual_support_2026-08-07_qa1.md``
is the distinction between **observed Swedish history** and **replayed Swedish history**.
The cached corpus already contains broad Swedish consolidated-PIT coverage, so before
any FI-derived Swedish replay (Rail B / P4) this tool ingests the available Finnish and
Swedish PIT snapshots directly as expression-specific, source-hashed states.

CLAIM (bounded, per the consultant):

> This is the Swedish expression published in the selected Finlex consolidated
> manifestation.

with ``history_status = versioned_observed``. It does NOT claim LawVM reconstructed
the state from Swedish amending instructions.

Per observed state the tool emits: the locator, the full source ``sha256``, the
embedded ``dateConsolidated``, the neutral address-universe size + hash, a topology
fingerprint hash, whether the version tag is shared with the other language (or a
``fin_only`` / ``swe_only`` keeper-skew case), whether it is the latest state for
its (work, language), and — for shared versions — the same neutral FI↔SV alignment
verdict the aligner emits (the discrepancy-account input). The summary includes an
``ObservedStateDelta`` precursor: how many works' consecutive SV states change their
address universe (language-version change tracking).

RELIANCE FRAMING: Source-plane measurement. Offline-only (raw archive, determinism
firewall). No replay authority, no legal-state change, no schema freeze.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from lawvm.finland.consolidated_artifacts import extract_consolidated_xml_identity
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_address_align import _compare_pair, _neutral_analysis
from lawvm.tools.fi_parallel_source_census import _bucket_sources

SCHEMA = "fi_parallel_observed_pits.v0"
KIND = "lawvm.fi.parallel_observed_pits.v0"
LANGUAGES: tuple[str, ...] = ("fin", "swe")
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = Path("data/fi/evidence")

JSONL_NAME = "fi_parallel_observed_pits_v0.jsonl"
SUMMARY_NAME = "fi_parallel_observed_pits_summary_v0.json"

#: The consultant's observed-history status — the ONLY terminal history status in v0.
VERSIONED_OBSERVED = "versioned_observed"
#: Per-state read status.
STATE_STATUSES: tuple[str, ...] = ("available", "unreadable")
#: Version-tag classification vs the other language.
VERSION_CLASSES: tuple[str, ...] = ("shared", "fin_only", "swe_only")


@dataclass(frozen=True, slots=True)
class ObservedPitState:
    """One source-hashed observed (work, language, version) consolidated state."""

    schema: str
    work_id: str
    language: str  # "fin" | "swe"
    version: str  # consolidated version tag
    history_status: str  # VERSIONED_OBSERVED
    state_status: str  # "available" | "unreadable"
    locator: str
    sha256: str  # full hex of the source payload
    date_consolidated: str  # ISO "" when unreadable
    address_universe_size: int
    address_universe_hash: str  # 16-char; "" when unreadable
    topology_hash: str  # 16-char of the label-agnostic fingerprint; "" when unreadable
    version_class: str  # shared / fin_only / swe_only
    latest_for_language: bool
    alignment_verdict: Optional[str]  # shared + both readable only


@dataclass
class ObservedPitInventory:
    rows: list[ObservedPitState] = field(default_factory=list)
    works: tuple[str, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha16(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()[:16]


def _consolidated_date(payload: bytes, lang: str) -> str:
    identity = extract_consolidated_xml_identity(payload, preferred_lang=lang)
    return identity.date_consolidated.isoformat() if identity.date_consolidated else ""


def _pit_locator(sid: str, lang: str, version: str) -> str:
    return f"finlex://sd-cons/{sid}/{lang}@{version}/main.xml"


def assess(
    archive: Any,
    *,
    limit: Optional[int] = None,
    works: Optional[list[str]] = None,
) -> ObservedPitInventory:
    """Run the observed PIT state inventory over a read-only archive."""
    buckets = _bucket_sources(archive)
    if works is None:
        works = sorted(buckets.work_universe())
    if limit is not None:
        works = list(works)[:limit]

    rows: list[ObservedPitState] = []
    status_counts: Counter = Counter()
    version_class_counts: Counter = Counter()
    alignment_verdicts: Counter = Counter()
    works_with_sv_pit = 0
    works_with_sv_only_skew = 0
    observed_state_delta_works = 0
    example_skew: list[dict[str, Any]] = []

    for sid in works:
        fin_versions = set(buckets.pits["fin"].get(sid, set()))
        swe_versions = set(buckets.pits["swe"].get(sid, set()))
        if not fin_versions and not swe_versions:
            continue
        all_versions = sorted(fin_versions | swe_versions)
        if swe_versions:
            works_with_sv_pit += 1
        if swe_versions - fin_versions:
            works_with_sv_only_skew += 1
            if len(example_skew) < 10:
                example_skew.append(
                    {"work_id": sid, "swe_only_versions": sorted(swe_versions - fin_versions)[:5]}
                )

        # Per-language latest tags for the latest_for_language flag.
        latest_fin = max(fin_versions) if fin_versions else None
        latest_swe = max(swe_versions) if swe_versions else None

        # Cache neutral analysis per (version, lang) so shared versions reuse it.
        analyzed: dict[tuple[str, str], tuple[Any, Any, Any]] = {}
        for version in all_versions:
            for lang in LANGUAGES:
                if version not in (fin_versions if lang == "fin" else swe_versions):
                    continue
                payload = archive.get(_pit_locator(sid, lang, version))
                if payload is None:
                    analyzed[(version, lang)] = (None, None, None)
                    continue
                _r, norm, topo, _f, _s = _neutral_analysis(payload)
                analyzed[(version, lang)] = (payload, norm, topo)

        # ObservedStateDelta precursor: does the SV structure change across versions?
        sv_hashes = [
            _addr_hash(analyzed[(v, "swe")][1]) for v in all_versions if (v, "swe") in analyzed
        ]
        if len({h for h in sv_hashes if h}) > 1:
            observed_state_delta_works += 1

        for version in all_versions:
            for lang in LANGUAGES:
                if version not in (fin_versions if lang == "fin" else swe_versions):
                    continue
                payload, norm, topo = analyzed[(version, lang)]
                is_shared = version in fin_versions and version in swe_versions
                version_class = (
                    "shared" if is_shared else "fin_only" if lang == "fin" else "swe_only"
                )
                version_class_counts[(lang, version_class)] += 1
                if payload is None or norm is None:
                    state_status = "unreadable"
                    status_counts["unreadable"] += 1
                    state = ObservedPitState(
                        schema=SCHEMA, work_id=sid, language=lang, version=version,
                        history_status=VERSIONED_OBSERVED, state_status=state_status,
                        locator=_pit_locator(sid, lang, version), sha256="",
                        date_consolidated="", address_universe_size=0, address_universe_hash="",
                        topology_hash="", version_class=version_class,
                        latest_for_language=(version == (latest_fin if lang == "fin" else latest_swe)),
                        alignment_verdict=None,
                    )
                else:
                    state_status = "available"
                    status_counts["available"] += 1
                    verdict: Optional[str] = None
                    if is_shared:
                        other_payload, other_norm, other_topo = analyzed[(version, "swe" if lang == "fin" else "fin")]
                        if other_norm is not None:
                            verdict, _tm, _m, _fo, _so, _cf, _cs = _compare_pair(
                                norm, topo, other_norm, other_topo
                            )
                            alignment_verdicts[verdict] += 1
                    state = ObservedPitState(
                        schema=SCHEMA, work_id=sid, language=lang, version=version,
                        history_status=VERSIONED_OBSERVED, state_status=state_status,
                        locator=_pit_locator(sid, lang, version), sha256=_sha256(payload),
                        date_consolidated=_consolidated_date(payload, lang),
                        address_universe_size=len(set(norm)),
                        address_universe_hash=_addr_hash(norm),
                        topology_hash=_sha16(topo.encode("utf-8")),
                        version_class=version_class,
                        latest_for_language=(version == (latest_fin if lang == "fin" else latest_swe)),
                        alignment_verdict=verdict,
                    )
                rows.append(state)

    summary = _build_summary(
        works=works,
        status_counts=status_counts,
        version_class_counts=version_class_counts,
        alignment_verdicts=alignment_verdicts,
        works_with_sv_pit=works_with_sv_pit,
        works_with_sv_only_skew=works_with_sv_only_skew,
        observed_state_delta_works=observed_state_delta_works,
        example_skew=example_skew,
    )
    return ObservedPitInventory(rows=rows, works=tuple(works), summary=summary)


def _addr_hash(normalized: list[str] | None) -> str:
    if normalized is None:
        return ""
    return hashlib.sha256("\n".join(sorted(set(normalized))).encode("utf-8")).hexdigest()[:16]


def _build_summary(
    *,
    works: list[str],
    status_counts: Counter,
    version_class_counts: Counter,
    alignment_verdicts: Counter,
    works_with_sv_pit: int,
    works_with_sv_only_skew: int,
    observed_state_delta_works: int,
    example_skew: list[dict[str, Any]],
) -> dict[str, Any]:
    per_lang = {
        lang: {
            "states": version_class_counts[(lang, "shared")]
            + version_class_counts[(lang, "fin_only" if lang == "fin" else "swe_only")],
            "shared_versions": version_class_counts[(lang, "shared")],
            "language_only_versions": version_class_counts[(lang, "fin_only" if lang == "fin" else "swe_only")],
        }
        for lang in LANGUAGES
    }
    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "work_count": len(works),
        "state_count": sum(status_counts.values()),
        "state_statuses": dict(status_counts),
        "history_status": VERSIONED_OBSERVED,
        "per_language": per_lang,
        "version_classification": {
            "note": "version_class is per (work, language, version): shared = the other language has the same tag; language_only = keeper-skew (one language published a consolidation the other has not).",
            "fin_shared": version_class_counts[("fin", "shared")],
            "fin_only": version_class_counts[("fin", "fin_only")],
            "swe_shared": version_class_counts[("swe", "shared")],
            "swe_only": version_class_counts[("swe", "swe_only")],
        },
        "alignment_verdicts_shared": dict(alignment_verdicts),
        "coverage": {
            "works_with_any_sv_pit": works_with_sv_pit,
            "works_with_sv_only_version_skew": works_with_sv_only_skew,
            "example_sv_only_skew": example_skew,
        },
        "observed_state_delta": {
            "works_with_sv_structure_change_across_versions": observed_state_delta_works,
            "note": "ObservedStateDelta precursor: works whose consecutive SV states differ in address-universe hash. These are observed structural changes, NOT certified amendment operations.",
        },
        "known_gaps": [
            "v0 is offline-only and measures the CACHED consolidated PIT payloads.",
            "history_status is versioned_observed only — no replayed/compiled claim is made.",
            "Text-level (payload hash) change tracking between versions is a follow-up; v0 tracks the address universe + source sha256.",
            "latest_for_language is the max cached version tag, not a legal commencement/validity date.",
        ],
    }


def _row_to_dict(row: ObservedPitState) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "language": row.language,
        "version": row.version,
        "history_status": row.history_status,
        "state_status": row.state_status,
        "locator": row.locator,
        "sha256": row.sha256,
        "date_consolidated": row.date_consolidated,
        "address_universe_size": row.address_universe_size,
        "address_universe_hash": row.address_universe_hash,
        "topology_hash": row.topology_hash,
        "version_class": row.version_class,
        "latest_for_language": row.latest_for_language,
        "alignment_verdict": row.alignment_verdict,
    }


def _emit(inventory: ObservedPitInventory, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    rows = [_row_to_dict(r) for r in inventory.rows]
    write_jsonl(jsonl_path, rows)
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(inventory.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, summary_path


def observed_pits_headline(inventory: ObservedPitInventory) -> str:
    s = inventory.summary
    av = s["alignment_verdicts_shared"]
    lines = [
        "FI↔SV observed PIT state inventory (Rail A, offline v0)",
        f"  history_status: {s['history_status']}   (source-hashed checkpoints, NOT replayed history)",
        f"  works: {s['work_count']}   observed states: {s['state_count']} "
        f"(available {s['state_statuses']['available']} / unreadable {s['state_statuses'].get('unreadable', 0)})",
        "  per language:",
        f"    fin: {s['per_language']['fin']['states']} states "
        f"({s['per_language']['fin']['shared_versions']} shared / {s['per_language']['fin']['language_only_versions']} fin-only)",
        f"    swe: {s['per_language']['swe']['states']} states "
        f"({s['per_language']['swe']['shared_versions']} shared / {s['per_language']['swe']['language_only_versions']} swe-only)",
        "  shared-version alignment verdicts (discrepancy-account input):",
        f"    exact: {av.get('exact', 0)}   divergent: {av.get('divergent', 0)}   "
        f"structural_divergent: {av.get('structural_divergent', 0)}   "
        f"normalization_collision: {av.get('normalization_collision', 0)}   "
        f"unreadable: {av.get('unreadable', 0)}",
        "  coverage:",
        f"    works with any SV PIT: {s['coverage']['works_with_any_sv_pit']}   "
        f"works with SV-only version skew: {s['coverage']['works_with_sv_only_version_skew']}",
        f"  observed-state-delta (SV structure changes across versions): {s['observed_state_delta']['works_with_sv_structure_change_across_versions']} works",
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
        inventory = assess(archive, limit=limit)
    finally:
        archive.close()

    jsonl_path, summary_path = _emit(inventory, out_dir)
    if emit_json:
        print(json.dumps(inventory.summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(observed_pits_headline(inventory))
    print(f"  wrote {len(inventory.rows)} observed-state rows → {jsonl_path}")
    print(f"  wrote summary                        → {summary_path}")
    return 0
