#!/usr/bin/env python3
"""
SV-lane bench corpus curation for the FI↔SV bench baseline.

Compiles, from first principles, the full baseline of works where a
NON-TRIVIAL consolidation exists in BOTH languages: the Finnish lane (>= 1
replayable FI amendment) AND the Swedish lane (every FI operation has a
Swedish expression),
with an extant latest SV PIT oracle to compare against.

This mirrors ``curate_corpus.py`` (the FI bench corpus compiler) but adds the
Swedish-lane conditions:

  1. SV base XML exists (finlex://sd/.../swe/main.xml), parseable, has sections
  2. FI base XML exists (finlex://sd/.../fin/main.xml), parseable, has sections
  3. >= 1 amendment in amendment_parents.csv whose FI source exists (FI replayable)
  4. Every FI-replayable amendment in amendment_parents.csv has an SV source
     (the FI johtolause operation stream must never fall back to FI payload text)
  5. Latest SV PIT oracle exists (finlex://sd-cons/.../swe@.../main.xml) and has content

Outputs data/finland/bench_corpus_sv.csv (columns: n_fi_amendments,n_sv_amendments,sid)
and data/finland/bench_corpus_sv_notes.md.

Inputs:
  - data/finland/amendment_parents.csv  (canonical amendment index)
  - data/finlex.farchive
"""

import csv
import re
from collections import defaultdict
from pathlib import Path

import farchive as _farchive

from lawvm.corpus_store import statute_url
from lawvm.tools.fi_parallel_source_census import _bucket_sources

ROOT = Path(__file__).parent.parent  # LawVM/
FARCHIVE_PATH = ROOT / "data/finlex.farchive"
AMEND_PARENTS = ROOT / "data/finland/amendment_parents.csv"
OUT_CSV = ROOT / "data/finland/bench_corpus_sv.csv"
OUT_NOTES = ROOT / "data/finland/bench_corpus_sv_notes.md"


class _FarchiveAdapter:
    """Expose the raw farchive handle through the corpus-store protocol used by
    the source census (locators + get)."""

    def __init__(self, wrapped) -> None:
        self._wrapped = wrapped

    def get(self, locator: str) -> bytes | None:
        return self._wrapped.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        return list(self._wrapped.locators(pattern))

    def close(self) -> None:
        self._wrapped.close()


def _has_sections(text: str) -> bool:
    return "akn:section" in text or "<section" in text or "<paragraph" in text


print("Loading amendment parents...")
parent_to_amendments: dict[str, list[str]] = defaultdict(list)
with open(AMEND_PARENTS) as f:
    for row in csv.DictReader(f):
        parent = row.get("parent_id", "").strip()
        amend = row.get("amendment_id", "").strip()
        if parent and amend:
            parent_to_amendments[parent].append(amend)

candidates = sorted(parent_to_amendments)
print(f"Unique parent statutes: {len(candidates)}")

print("Opening farchive...")
archive = _farchive.Farchive(str(FARCHIVE_PATH), readonly=True)

buckets = _bucket_sources(_FarchiveAdapter(archive))
fin_originals = buckets.originals["fin"]
swe_originals = buckets.originals["swe"]
swe_pit_versions = buckets.pits["swe"]

selected: list[tuple[int, int, str]] = []
stats: dict[str, int] = defaultdict(int)
excl: dict[str, str] = {}

total = len(candidates)
for i, sid in enumerate(candidates):
    if i % 1000 == 0:
        print(f"  [{i}/{total}] ok={stats['ok']}")

    amendments = parent_to_amendments[sid]

    # FI lane replayable: >= 1 amendment with FI source present.
    fi_replayable = [a for a in amendments if a in fin_originals]
    if not fi_replayable:
        excl[sid] = "no_fi_replayable_amendment"; stats["no_fi_replayable_amendment"] += 1; continue

    # Every amendment that can enter the FI operation stream must have its exact
    # Swedish expression. A mere "at least one SV" check admits parents whose
    # later FI operations have no Swedish payload; the typed lane must reject
    # those rather than fall back to FI.
    sv_replayable = [a for a in amendments if a in swe_originals]
    missing_sv_for_fi = sorted(set(fi_replayable) - set(sv_replayable))
    if missing_sv_for_fi:
        excl[sid] = "sv_missing_for_fi_operation"; stats["sv_missing_for_fi_operation"] += 1; continue

    # Both base sources parseable with sections.
    fin_base = archive.get(statute_url(sid))
    if not fin_base or len(fin_base) < 100 or not _has_sections(fin_base.decode("utf-8", errors="replace")):
        excl[sid] = "base_fi_unusable"; stats["base_fi_unusable"] += 1; continue
    swe_base = archive.get(statute_url(sid, "swe"))
    if not swe_base or len(swe_base) < 100 or not _has_sections(swe_base.decode("utf-8", errors="replace")):
        excl[sid] = "base_sv_unusable"; stats["base_sv_unusable"] += 1; continue

    # Latest SV PIT oracle exists and has content.
    swe_versions = swe_pit_versions.get(sid, set())
    if not swe_versions:
        excl[sid] = "no_sv_oracle"; stats["no_sv_oracle"] += 1; continue
    latest_tag = sorted(swe_versions)[-1]
    oracle = archive.get(f"finlex://sd-cons/{sid}/swe@{latest_tag}/main.xml")
    if not oracle or len(oracle) < 100 or not _has_sections(oracle.decode("utf-8", errors="replace")):
        excl[sid] = "sv_oracle_empty_body"; stats["sv_oracle_empty_body"] += 1; continue

    stats["ok"] += 1
    selected.append((len(fi_replayable), len(sv_replayable), sid))

archive.close()
print(f"  [{total}/{total}] done")

print("\nStats:")
for k, v in sorted(stats.items(), key=lambda x: -x[1]):
    print(f"  {k}: {v}")
print(f"\nSelected: {len(selected)}")

selected.sort(key=lambda x: (x[0], x[1], x[2]))

with open(OUT_CSV, "w", newline="") as f:
    w = csv.writer(f)
    for fi_count, sv_count, sid in selected:
        w.writerow([fi_count, sv_count, sid])
print(f"Written: {OUT_CSV}")

decade_counts: dict[str, int] = defaultdict(int)
for _fi_c, _sv_c, sid in selected:
    m = re.match(r"^(\d{4})/", sid)
    if m:
        decade_counts[f"{int(m.group(1))//10*10}s"] += 1
print("By decade:")
for dec, cnt in sorted(decade_counts.items()):
    print(f"  {dec}: {cnt}")

excl_by_reason: dict[str, int] = defaultdict(int)
for reason in excl.values():
    excl_by_reason[reason] += 1

notes = f"""# SV-lane Bench Corpus Notes

**Script**: curate_sv_bench_corpus.py (from first principles, mirroring curate_corpus.py)

## Summary

- Source: `amendment_parents.csv` — {len(candidates)} unique parent statutes
- **Final corpus: {len(selected)} works** with a non-trivial consolidation in BOTH lanes
  (>= 1 replayable FI amendment AND >= 1 replayable SV amendment) plus an extant
  latest SV PIT oracle.

## Exclusion Stats

| Reason | Count |
|--------|-------|
"""
for reason, cnt in sorted(excl_by_reason.items(), key=lambda x: -x[1]):
    notes += f"| {reason} | {cnt} |\n"

notes += """
## Known Limitations

- SV replayable = every FI operation amender has an SV original in the archive;
  the amender's payload section labels are assumed to address the target
  sections (the P4 whole-section REPLACE family). Non-REPLACE operations
  (inserts/renumbers) are out of the v0 SV bench scope and are typed, not
  silently scored.
- Oracle is the LATEST cached SV PIT (bench-comparable), not a full SV PIT
  history.
- amendment_parents.csv may be incomplete for very recent amendments.
"""
with open(OUT_NOTES, "w") as f:
    f.write(notes)
print(f"Written: {OUT_NOTES}")
