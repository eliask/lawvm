> **Status (2026-08-12):** R6b observation census banked as
> `archive_head_not_computed`.  The canonical Finlex farchive is present and
> readable through the worktree symlink and `LAWVM_CANONICAL_DATA_ROOT`, but it
> does not expose a closed, independently ordered per-work manifestation
> history or keeper-current head.

# FI R6b archive-history census

## Pinned archive and API

The census used the canonical archive resolved from:

```text
data/finlex.farchive
→ data/finlex.farchive (under the configured canonical data root)
```

The read-only `farchive.Farchive` API exposes `locators`, `history(locator)`,
`resolve(locator)`, `events(...)`, and `stats()`.  `history()` returns
`StateSpan` rows; each row aggregates an observation count but is not itself an
independently ordered observation record.

Archive snapshot:

```text
schema_version     3
generator           farchive 2.0.0
locator_count       353935
blob_count          462096
span_count          459536
last-confirmed run   2026-08-10
```

## Exact work rows

| work / locator | spans | current digest | observation count | last confirmed | metadata |
|---|---:|---|---:|---|---|
| `2026/87` / `finlex://sd/2026/87/fin/main.xml` | 1 | `5945a7a544d7a9db67c4099a4712539d13c034eda8a5a1e23abefe8c2e3a23ae` | 8 | `2026-08-10T08:35:24.543Z` | statute ZIP, `akn/fi/act/statute/2026/87/fin@/main.xml`, ZIP mtime `2026-01-26T06:35:48Z` |
| `2023/127` / `finlex://sd/2023/127/fin/main.xml` | 1 | `7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39` | 8 | `2026-08-10T08:36:10.399Z` | statute ZIP, `akn/fi/act/statute/2023/127/fin@/main.xml`, ZIP mtime `2025-09-05T19:03:30Z` |

Both rows have an open current span (`observed_until=None`) and a valid
`observed_from <= last_confirmed_at` interval.  The event-log query is empty
for these locators; the observation count is therefore not a replayable event
or revision sequence.

## Owner-fit ruling

The archive proves that bytes were observed and gives a current local span,
raw digest, locator, source lane, ZIP-entry metadata, and an aggregate
observation count.  It does **not** prove:

- a closed per-work set of independently materialized observations;
- keeper-live currentness or a server-side version validator;
- a monotonic generation/head that can be compared across independent runs;
- that the local latest row is the legal/current manifestation.

Accordingly R6b banks `archive_head_not_computed`, not an
`archive_latest_observation` currentness result.  The existing
`source_history_qualification.py` two-work historical bundle remains
evidence-only and `NOT_COMPUTED` for source-account/universe/currentness
ownership.  No R6c keeper observation or R6d correction/legal-effect work is
opened by this census.

## Reopening trigger

Reopen R6b only when the archive owner can expose, per work and language,
every observed manifestation/revision with stable locator, bytes/digest,
observation time or generation, availability, and a closure statement.  A
future adapter must retain missing/surplus/duplicate/reordered rows and must
never relabel the local latest span as keeper-live.
