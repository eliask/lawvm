"""``fi-parallel-sv-generation`` — SV consolidated-generation target census (consult packet).

Quantifies the exact generation targets for the consult thesis: LawVM has full
Swedish SOURCE coverage and a PROVED SV payload REPLACE vertical (P4), so it can
GENERATE Swedish consolidated text for works where Finlex publishes a Finnish
consolidation but no Swedish one.

The census classifies every work in the corpus into an 8-way bucket and emits a
per-work generation-target row for the works that matter:

  PRIMARY target  — SV source present + FI PIT present + NO SV PIT. LawVM has
                    the raw material (SV source + SV amender payloads) AND the
                    FI consolidation states to mirror.
  SECONDARY target — SV source absent + FI PIT present + NO SV PIT: a FI-only
                    consolidation whose SV counterpart cannot be generated
                    without SV source (a typed gap, not a silent skip).
  (SV-PIT-only and no-PIT-either works are enumerated in the summary, not as
  generation rows.)

Per primary target the census records the FI consolidation states that would
need SV counterparts (count + tag span), the amendment chain (from the
amendment-parents index) with per-amender SV payload availability, and the
concrete generation scope.

LIMITS (kept honest): "generation" here means LawVM constructs a derived SV
consolidated text from archived SV source + SV amender payloads — a comparison
oracle / derived text, never an official Finlex publication and never a
legal-status claim (A4). Offline, archive-only, deterministic; no replay
authority, no legal-state change.
"""
import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lawvm.corpus_store import resolve_data_path
from lawvm.tools.export_persistence import write_jsonl
from lawvm.tools.fi_parallel_source_census import _bucket_sources

SCHEMA = "fi_parallel_sv_generation.v0"
KIND = "lawvm.fi.parallel_sv_generation.v0"
DEFAULT_ARCHIVE = "finlex.farchive"
DEFAULT_OUT_DIR = resolve_data_path("fi", "evidence")

JSONL_NAME = "fi_parallel_sv_generation_v0.jsonl"
SUMMARY_NAME = "fi_parallel_sv_generation_summary_v0.json"

#: Amendment-parents index (source lane for the amendment chain).
AMENDMENT_PARENTS_CSV = resolve_data_path("finland", "amendment_parents.csv")

@dataclass(frozen=True, slots=True)
class GenerationTargetRow:
    schema: str
    work_id: str
    target_class: str  # primary | secondary
    fi_pit_tags: tuple[str, ...]
    fi_pit_count: int
    tag_span: tuple[str, str]  # (min_tag, max_tag)
    sv_source_present: bool
    amendment_count: int
    amendments_with_sv_payload: int
    amendments_missing_sv_payload: int
    amendment_ids: tuple[str, ...]
    generation_scope: str  # mirror_fi_pit_states (all tags) | ... (v0: single label)


@dataclass
class SvGenerationAccount:
    rows: list[GenerationTargetRow] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _load_amendment_parents() -> dict[str, tuple[str, ...]]:
    """Load amendment -> parent mapping as parent -> sorted amendment ids."""
    index: dict[str, list[str]] = {}
    if not AMENDMENT_PARENTS_CSV.exists():
        return {}
    for line in AMENDMENT_PARENTS_CSV.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("amendment_id"):
            continue
        amendment_id, _, parent_id = line.partition(",")
        amendment_id = amendment_id.strip()
        parent_id = parent_id.strip()
        if not (amendment_id and parent_id):
            continue
        index.setdefault(parent_id, []).append(amendment_id)
    return {sid: tuple(sorted(ids)) for sid, ids in index.items()}


def _bucket_classify(buckets: Any) -> dict[str, int]:
    """8-way classification of the whole work universe by (sv_source, fi_pit, sv_pit)."""
    counts: Counter = Counter()
    for sid in sorted(buckets.work_universe()):
        sv_src = sid in buckets.originals["swe"]
        fi_pit = sid in buckets.pits["fin"]
        sv_pit = sid in buckets.pits["swe"]
        if fi_pit and sv_pit:
            counts["both_pits"] += 1
        elif fi_pit and not sv_pit:
            counts["fi_pit_only_no_sv_pit"] += 1
        elif sv_pit and not fi_pit:
            counts["sv_pit_only_no_fi_pit"] += 1
        elif not fi_pit and not sv_pit:
            if sv_src:
                counts["no_pit_either_with_sv_source"] += 1
            else:
                counts["no_pit_either_no_sv_source"] += 1
    return dict(counts)


def assess(archive: Any, *, limit: int | None = None) -> SvGenerationAccount:
    buckets = _bucket_sources(archive)
    parents = _load_amendment_parents()

    rows: list[GenerationTargetRow] = []
    primary = 0
    secondary = 0
    for sid in sorted(buckets.work_universe()):
        fi_pit = sid in buckets.pits["fin"]
        sv_pit = sid in buckets.pits["swe"]
        if not fi_pit or sv_pit:
            continue  # not a generation target (no FI state to mirror, or SV exists)
        sv_source = sid in buckets.originals["swe"]

        fi_tags = tuple(sorted(buckets.pits["fin"][sid]))
        amendments = parents.get(sid, ())
        sv_amenders = tuple(am for am in amendments if am in buckets.originals["swe"])

        target_class = "primary" if sv_source else "secondary"
        if target_class == "primary":
            primary += 1
        else:
            secondary += 1

        rows.append(
            GenerationTargetRow(
                schema=SCHEMA,
                work_id=sid,
                target_class=target_class,
                fi_pit_tags=fi_tags,
                fi_pit_count=len(fi_tags),
                tag_span=(fi_tags[0], fi_tags[-1]) if fi_tags else ("", ""),
                sv_source_present=sv_source,
                amendment_count=len(amendments),
                amendments_with_sv_payload=len(sv_amenders),
                amendments_missing_sv_payload=len(amendments) - len(sv_amenders),
                amendment_ids=amendments,
                generation_scope="mirror_fi_pit_states",
            )
        )
        if limit is not None and len(rows) >= limit:
            break

    summary = _build_summary(rows, buckets, primary, secondary)
    return SvGenerationAccount(rows=rows, summary=summary)


def _build_summary(
    rows: list[GenerationTargetRow],
    buckets: Any,
    primary: int,
    secondary: int,
) -> dict[str, Any]:
    universe_buckets = _bucket_classify(buckets)
    primary_rows = [r for r in rows if r.target_class == "primary"]
    total_states_to_generate = sum(r.fi_pit_count for r in primary_rows)

    year_span = Counter()
    for r in primary_rows:
        year = r.work_id.split("/", 1)[0]
        year_span[year[:3] + "0"] += 1  # decade bucket

    amender_stats = Counter()
    for r in primary_rows:
        if r.amendment_count == 0:
            amender_stats["no_amendment_chain"] += 1
        elif r.amendments_with_sv_payload == r.amendment_count:
            amender_stats["all_amenders_have_sv_payload"] += 1
        elif r.amendments_with_sv_payload > 0:
            amender_stats["partial_sv_payload"] += 1
        else:
            amender_stats["no_sv_payload"] += 1

    return {
        "schema": SCHEMA,
        "kind": KIND,
        "generated_from": f"{DEFAULT_ARCHIVE} (offline cache; v0)",
        "universe_buckets": universe_buckets,
        "generation_targets": {
            "primary": primary,
            "secondary": secondary,
            "total_rows": len(rows),
            "total_fi_pit_states_to_mirror": total_states_to_generate,
            "amender_chain": dict(amender_stats),
            "primary_by_decade": dict(sorted(year_span.items())),
            "note": (
                "primary = SV source + FI PIT + no SV PIT (generatable); secondary = FI PIT + "
                "no SV PIT + no SV source (typed gap). generation_scope v0 = mirror each FI "
                "consolidation state as an SV state from SV source + SV amender payloads."
            ),
        },
        "known_gaps": [
            "Archive-only: live Finlex SV publication for the target works is not checked.",
            "Per-state generation is not executed here; this census only quantifies the targets and their amendment chains.",
            "Generated SV text is a derived comparison oracle, never an official Finlex publication.",
        ],
    }


def _row_to_dict(row: GenerationTargetRow) -> dict[str, Any]:
    return {
        "schema": row.schema,
        "work_id": row.work_id,
        "target_class": row.target_class,
        "fi_pit_tags": list(row.fi_pit_tags),
        "fi_pit_count": row.fi_pit_count,
        "tag_span": list(row.tag_span),
        "sv_source_present": row.sv_source_present,
        "amendment_count": row.amendment_count,
        "amendments_with_sv_payload": row.amendments_with_sv_payload,
        "amendments_missing_sv_payload": row.amendments_missing_sv_payload,
        "amendment_ids": list(row.amendment_ids),
        "generation_scope": row.generation_scope,
    }


def _emit(account: SvGenerationAccount, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / JSONL_NAME
    summary_path = out_dir / SUMMARY_NAME
    write_jsonl(jsonl_path, [_row_to_dict(r) for r in account.rows])
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(account.summary, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return jsonl_path, summary_path


def sv_generation_headline(account: SvGenerationAccount) -> str:
    s = account.summary
    ub = s["universe_buckets"]
    gt = s["generation_targets"]
    lines = [
        "SV consolidated-generation target census (consult packet, offline v0)",
        "  universe buckets (sv_source, fi_pit, sv_pit):",
        *[f"    {k}: {v}" for k, v in sorted(ub.items())],
        "  generation targets:",
        f"    primary (SV source + FI PIT, no SV PIT): {gt['primary']}",
        f"    secondary (FI PIT, no SV PIT, no SV source): {gt['secondary']}",
        f"    FI consolidation states to mirror as SV: {gt['total_fi_pit_states_to_mirror']}",
        f"    amender chains: {gt['amender_chain']}",
        f"    primary by decade: {dict(gt['primary_by_decade'])}",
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
        print(sv_generation_headline(account))
    print(f"  wrote {len(account.rows)} target rows → {jsonl_path}")
    print(f"  wrote summary             → {summary_path}")
    return 0
