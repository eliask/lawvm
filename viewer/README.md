# LawVM viewers

Two zero-build, vanilla-JS browser viewers ship here:

* **`law-graph.html`** — a **pack-native relation-graph + transclusion** viewer
  that reads a LawVM **substrate pack** (the latest plain-JSONL format) directly
  and renders the proof-graded relation graph + cross-work transclusion. See
  [Pack-native relation-graph viewer](#pack-native-relation-graph-viewer) below.
* **`statute-timeline.html`** — the replay-derived, hash-checked transition-graph timeline
  viewer (SQLite export), documented in the rest of this file.

---

## Pack-native relation-graph viewer

`law-graph.html` is **pack-native, zero-build, server-less**: it `fetch`es a
substrate pack's `manifest.json` and its plain-JSONL layers (no zstd, no SQLite —
just NDJSON, so the browser parses without decompression), renders the statute as
a readable document, and paints each **relation edge** as an anchored interlink
carrying its **proof grade** (`authority_plane` × `verification_level` — the
firewall made visible). When an edge target is a resolved EU **entity node**
(`entity:celex:32016R0679#006.001`), hovering/opening the anchor **transcludes**
the regulation article text inline, fetched from a second pack. This is §25
Step 5: the hypercodex of law made visible — a Finnish statute and the EU
regulation it points at, in one view.

It is also a **functional superset of the SQLite `statute-timeline` viewer**: the
same view carries a full **TIME lens**, driven from the pack's `trace/` layer
(`certified_tree_transition.v1` + `materialization_checkpoint.v1`) and `state/`
intervals (`applicability_fact.v1`), *not* SQLite. A real time axis (change dates
at their true temporal positions, so amendment bursts cluster), a date scrubber,
and **point-in-time text reconstruction** (the `governing_text` selection
profile: per address, the version whose half-open `effect_interval` `[start,end)`
contains the scrubbed date). Per-provision inline **history** (the transitions
that touched it — with the amending act's title when the attribution lane has
emitted a `source_artifact.v1`, degrading to *change + date* otherwise),
per-section change **badges** + micro **lifecycle strips** (in-force / repealed
duration bars + event ticks), and a **ghost tombstone** in place for a provision
repealed at the scrubbed date. § quick-jump, a TOC minimap with scroll-spy, and
filter/search complete the navigation parity. The ✓ badge **recomputes the
`materialization_checkpoint` `tree_hash` for the scrubbed date** in-browser (fold
the trace's transitions up to that date → the same `(addr, subtree_hash)` SHA-256
the engine committed) — so the self-verify tracks time. Scrub TIME and see the
relation graph / proof badges / GDPR transclusion *at that date*, one pack, no
server.

### Run

```sh
cd viewer
python3 -m http.server 8000
# open http://localhost:8000/law-graph.html
```

### Build the demo data

The demo packs under `viewer/data/` are **gitignored** (only the build script,
the manifests, and the viewer source are tracked). Reproduce them with:

```sh
systemd-run --user --scope -p MemoryMax=18G -p MemorySwapMax=0 \
    viewer/build-graph-demo.py
```

The script: (1) `lawvm pack-work 2018/1050` → `data/fi-1050-2018` (Finnish
**tietosuojalaki**, whose `edges/` layer carries 84 GDPR article cites as
**opaque** `celex:…` targets); (2) ingests the GDPR consolidated Formex
(`lawvm.substrate.eu_ingest`) → `data/eu-gdpr` (99 articles / 372 paragraphs,
each addressable as `entity:celex:32016R0679#…`); (3) **resolves** the opaque
GDPR cites against the ingested work (`resolve_fi_eu_edge` — 84/84 resolve) and
writes a viewer **sidecar** (`edges-resolved.jsonl` + `edge-anchors.json`) next
to the FI pack; (4) `check-pack`s all packs VALID; (5) writes
`law-graph-manifest.json`. It also packs **`2004/301`** → `data/fi-301-2004`
(**Ulkomaalaislaki**, ~93 change dates / ~2400 transitions) as the heavily-amended
demo for the time lens (no EU transclusion — a pure point-in-time statute).

> **Resolution wiring.** `pack-work` does **not** resolve the `celex:` targets —
> that resolution lives only in the `eu_ingest` path, not the exporter. The build
> script runs it (rather than touching shared exporter code) and keeps the
> certified `pack-work` pack byte-for-byte intact, so its `check-pack` verdict is
> over the engine's own output. The resolved edges + anchor metadata are a
> **presentation overlay** (the sidecar), not part of the certified pack.

### Files

* `substrate-pack.js` — the pack reader: fetches `manifest.json` + layer JSONL,
  indexes content leaves, address/version nodes, relation edges (by `source_ref`
  + `relation_kind`), and the EU entity-node index for transclusion. Tolerant of
  `:`-bearing layer paths (the `corpus_version` directory) via per-segment
  percent-encoding.
* `substrate-verify.js` — a tiny in-browser re-implementation of the
  canonical-JSON-v1 hashing + named roots (`semantic_hash` / `set_root`, NUL
  domain separator) that recomputes every certified row's `object_hash` (L0
  integrity) and the `content_leaf` SetRoot — the "verify with a tiny checker,
  not the engine" story shown as a live ✓ badge. **Scope:** it verifies L0 row
  integrity (665 rows for the demo) + recomputes the content-leaf set root; it
  does **not** reproduce the manifest `selection_index_root` composition (the
  8-child `state_selection_root` + `projection_root` fold) — that documented gap
  is noted in the badge tooltip.
* `law-graph.js` / `law-graph.css` — the viewer: document tree, proof-grade
  badges, edge anchors (a `target_set_semantics=all_valid` range is **one**
  anchor whose expansion lists **all** targets), inline transclusion, and the
  graph rail.
* `build-graph-demo.py` — the reproducible build script.
* `law-graph-manifest.json` — lists the demo pack(s) (like
  `statute-timeline-manifest.json`).

### Proof-grade visual encoding

Each edge's `authority_plane` × `verification_level` collapses to a badge:

| grade | icon | meaning | plane × level |
|-------|------|---------|---------------|
| verified | ✓ (green) | varmennettu johdos | `legal_state` × `delta/replay/hash` |
| resolved | → (blue) | ratkaistu viittaus | `surface` × `registry_resolved` |
| evidence | ⁇ | näyttö (claimed) | `evidence` × … |
| asserted | ≈ (amber) | lähde väittää | … × `source_asserted` |
| kinship | ≈ (amber) | sukulaisuus (arvio) | `overlay` × `induced_similarity` |

The `status` (resolved / open / ambiguous / qualified) rides alongside as a chip,
and a `range-chip` marks a one-anchor-many-targets set. A resolved EU target adds
an `EU ⇲` chip — the transcludable cross-work link.

### Smoke test

```sh
uv run --with playwright python viewer/test/law_graph_smoke.py
```

Serves `viewer/`, loads `law-graph.html`, and asserts: the statute renders;
anchored edges with proof badges (and ≥2 distinct grades) appear; a range anchor
shows multiple targets; the in-browser L0 verifier badge is OK; and opening a
GDPR-bearing anchor transcludes the EU article text. Prerequisite: run the build
script first. Not wired into `ci.sh` (needs Playwright).

---

# LawVM statute-timeline viewer

Zero-build, vanilla-JS browser viewer for a LawVM **replay-derived, hash-checked
transition graph** export (SQLite, schema `transition-graph.v1` or
`transition-graph.v2`), at the export's declared
checker level and for any jurisdiction. Reconstructs
the point-in-time text of a statute at any change-date, shows what each
amending act did and why each provision reads the way it does, and self-verifies
the reconstruction against the engine's own checkpoint hashes.

## Run

```sh
cd viewer
python3 -m http.server 8000
# open http://localhost:8000/statute-timeline.html
```

`sql.js` and `diff_match_patch` load from CDN; no build step. The statute list
comes from `statute-timeline-manifest.json`; each entry points at a per-statute
`.db` (exported by `lawvm export-transition-graph`).

A different manifest can be selected with a `?manifest=<file.json>` query param
(only a bare same-directory `.json` filename is accepted). A UK sample set ships
as `statute-timeline-manifest-uk.json`:

```sh
# open http://localhost:8000/statute-timeline.html?manifest=statute-timeline-manifest-uk.json
```

The WYSIWYG interface language is a hash permalink field: append
`&ui_lang=fi`, `&ui_lang=sv`, or `&ui_lang=en` to the viewer's existing `#…`
state (regional spellings such as `fi-FI` and `fi-SE` are normalized). This
changes only the viewer chrome and structural labels; it does not select or
translate the statute expression. The hash value takes precedence over the
remembered language-toggle preference.

When the current source expression is Swedish (or another available language),
ordinary statute/family navigation follows that expression automatically. An
explicit language-qualified target such as `301/2004~sv` remains explicit; if a
target has no matching expression, its available default is used.

The same viewer can discover every served transition graph from the LawVM HTTP
API instead of maintaining a duplicate statute manifest. Point `?api=` at an
API started with a transition-export directory:

```sh
uv run lawvm-api --transition-dir viewer/data \
  --cors-origin http://127.0.0.1:8000
cd viewer && python3 -m http.server 8000
# open http://127.0.0.1:8000/statute-timeline.html?api=http://127.0.0.1:8088
```

The viewer reads `/v1/exports`, populates the statute selector from the whole
catalog, and lazily downloads only the selected SQLite artifact. It pins that
download to the catalog's `X-LawVM-Release-Id` and checks the downloaded bytes
against the catalog's SHA-256 before opening SQLite. The existing per-date
checkpoint verification then runs unchanged. The API release is shown as a
small provenance pill in the top bar.

For a deployment-selected API, a manifest may instead contain just:

```json
{"api_url":"https://lawvm.example"}
```

An ordinary statute-array manifest may also replace an entry's `db` with
`api_url` plus `export_id`; the viewer resolves that one descriptor while
retaining the entry's presentation `title`, `lang`, and `jurisdiction`.
Cross-origin access is disabled by default in `lawvm-api`; repeat
`--cors-origin` for each trusted viewer origin. A same-origin reverse proxy does
not need that option.

Manifest entries may declare exact alternate identifiers with an `aliases`
array. Aliases are representation adapters only: selectors and rewritten
permalinks use the canonical `statute_id`. Duplicate canonical IDs, an alias
claimed by two entries, or an alias colliding with another canonical ID rejects
the manifest with a named diagnostic; array order never selects an owner.

### Statute families and legislative transitions

The viewer places independently replay-derived, hash-checked acts on one main chronological
scrubber. A compact work rail labels the segments, while a narrow amber marker
means “a separately enacted successor act begins.” This is navigation and
comparison metadata, not a merged replay: switching a segment opens that act's
own transition state and keeps its checkpoint verification separate. Clicking
the marker first opens its witnessed transition dossier, and opening the
successor origin is a separate action.

The same boundary stop is used by the keyboard and Previous/Next controls: the
first step lands on the transition dossier, the next step opens the successor's
origin state, and the reverse step returns to the predecessor's last state.
The dossier leaves the normal scrubber visible, so it cannot become a dead-end
view.

Generate the family sidecar only from reviewed successor edges:

```sh
uv run lawvm export-statute-family \
  --family-id fi:example \
  --segment OLD/ID=data/old.db \
  --segment NEW/ID=data/new.db \
  --successor-edges data/reviewed-successors.jsonl \
  --out data/example-family.json
```

Then use the object form of the viewer manifest. Family entries may be inline
`statute-family.v1` objects or paths relative to the manifest:

```json
{
  "statutes": [
    {"statute_id":"OLD/ID", "title":"Old act", "db":"data/old.db", "lang":"fi", "jurisdiction":"fi"},
    {"statute_id":"NEW/ID", "title":"New act", "db":"data/new.db", "lang":"fi", "jurisdiction":"fi"}
  ],
  "families": ["data/example-family.json"]
}
```

`export-statute-family` does not read `amendment_parents.csv` and does not
promote a Finlex `repealedBy` candidate. Its JSONL input must carry the explicit
`predecessor_work_id`, `successor_work_id`, `effective_from`, `witness_id`,
and `witness_text` for each boundary; `rule_id` is accepted when present and
otherwise uses the named canonical default `fi.reference_successor.witnessed_edge`.
The exporter binds an endpoint to an explicit segment artifact id only when it
matches exactly (or is the unique reciprocal two-component spelling such as
`1991/592` ↔ `592/1991`). Such a representation adapter is recorded in the
boundary's `work_id_normalization` object; it never infers a segment from a
title, date, or fuzzy match.
The sidecar keeps each boundary’s comparison once in the top-level
`comparisons[].matches` table; the viewer joins it to the boundary by the two
work IDs (older nested-row descriptors are still read for compatibility).

The **Compare** mode is reserved for tracked changes between two dates of one
act. Cross-work correspondence remains a neutral evidence projection in the
artifact, but is not exposed as a reading mode in the demo viewer; the
**Transition** dossier is the single public boundary view. Equal address
plus
equal hash-checked content is labelled “same content at the same address”; it
is not called unchanged and does not establish provision identity. Equal
content at a different address remains a possible-counterpart candidate,
duplicate matches remain ambiguous, and directional unmatched rows say only
that no counterpart was found in the other snapshot. They never become
insertions, removals, or repeals. Same-address different text is shown in
neutral predecessor/successor columns. The optional
`family_correspondence_candidates` projection also ranks deterministic
text-similarity candidates across addresses and shows a neutral before/after
diff for inspection in internal/review tooling. These are review aids only: they
never establish identity or a legal cross-work mapping. Only an explicit
witnessed correspondence on an accepted boundary may produce a tracked
cross-work diff. The **Transition** mode shows the boundary witness and any
independently evidenced legal effects before the successor origin is opened.

A storage-efficient family may instead use one current
`statute-family-graph.v2` SQLite artifact (legacy `v1` artifacts remain
read-only compatible). The manifest declares its exact segment identities; the
viewer projects them as normal statute choices that share the same artifact:

```sh
uv run lawvm export-statute-family-db \
  --family-id fi:example-family \
  --segment OLD/ID=data/old.db \
  --segment NEW/ID=data/new.db \
  --successor-edges data/reviewed-successors.jsonl \
  --out data/example-family.db
```

```json
{
  "statutes": [{
    "schema": "statute-family-graph.v2",
    "statute_id": "fi:example-family",
    "default_segment_id": "old",
    "family_db": "data/example-family.db",
    "aliases": ["example-family"],
    "lang": "fi", "jurisdiction": "fi",
    "segments": [
      {"segment_id":"old", "work_id":"OLD/ID", "title":"Old act"},
      {"segment_id":"new", "work_id":"NEW/ID", "title":"New act",
       "aliases":["ID/NEW"]}
    ]
  }]
}
```

The artifact is downloaded and opened once. Timeline-point activation then
rehydrates the selected segment from its namespaced `segment_*` tables without
a network request or SQLite reopen. `family_timeline_points.axis_ordinal`
supplies one normal continuous timeline; accepted boundaries are marked as
legislative transitions on that bar, without a second family rail. Checkpoint
states
still fold and verify against the active segment checkpoint. An explicit origin
point renders `segment_initial_state` against an empty act-local predecessor,
labels the original act as wholly added, and checks it against the exported
origin hash. If an identical first checkpoint already provides the dated state,
the navigation projection keeps one origin point with the checkpoint as its
verification witness, so the original act is still shown as wholly added. A
boundary closes the predecessor only when its explicit `effects` include a
typed whole-work `work_repeal`. A `partial_repeal` remains a scoped effect and
does not close the entire work lane. The UI displays calendar-inclusive ranges
(for example a predecessor checkpoint on `2018-08-15` ends on `2018-12-14`
when the witnessed whole-work repeal commences on `2018-12-15`).
Legacy JSON sidecars and separate per-act databases remain supported.

### Export a viewer corpus

The reproducible corpus command exports one replay-derived, hash-checked SQLite graph per work and
expression and writes a complete searchable manifest. The manifest exposes one
canonical selector row per work (the registered default language); other
expressions are nested under that row's `expressions` array. Their internal
language-qualified ids (for example `2018/859~sv`, with
`2018/859@sv`/`2018/859:sv` aliases) remain addressable for source-expression
switching, but do not create duplicate `~sv` rows in the picker. Successful
exports carry their byte size and SHA-256; failed jobs remain in `failures[]`
instead of being silently omitted.

Each row's `title` is a display heading, not a guessed short-name alias. When
the jurisdiction adapter exposes structured source metadata, the exporter
reads the requested expression's own title (Finlex AKN `docTitle` for FI/SV)
and records `title_source: "finlex_source_expression"` plus its source locator.
If that exact expression is absent, the manifest keeps the replay-bundle title
and records an explicit `title_status` such as
`finlex_source_expression_unavailable`; it never borrows the other language's
heading. Other jurisdictions can provide the same typed title resolver or
leave the status as `source_resolver_not_registered`.

Finlex also maintains a separate bilingual common-name registry (the names
used in everyday language). Those names are not the legal expression's AKN
`docTitle`, so a corpus export must carry them as separately sourced aliases
with their own provenance rather than silently replacing the localized title.

Generated ordinary artifacts use the jurisdiction/year-sharded layout
`<out-dir>/<jurisdiction>/<year>/<language>-<work-id>.db`. This is a clean
cutover: the exporter does not probe or reuse former flat DB paths. Family
graph artifacts remain explicit inputs, or are discovered under the dedicated
`<out-dir>/families/` subtree; they are not ordinary per-work exports.

```sh
# All FI source works + the witnessed FI→SV parallel universe where available.
uv run lawvm export-viewer-corpus \
  --out-dir viewer/data \
  --manifest viewer/statute-timeline-manifest-fi-all.json \
  --languages fi-FI,fi-SE \
  --skip-existing

# The checked-in ten-act bilingual sample set (always rebuild the bytes).
# After the segment-input command below has refreshed the witnessed family
# inputs, compose the family DB with this command:
uv run lawvm export-viewer-corpus \
  --out-dir viewer/data \
  --manifest viewer/statute-timeline-manifest.json \
  --work-list viewer/statute-timeline-fi-sample-and-family-work-list.json \
  --languages fi-FI,fi-SE \
  --family-db viewer/data/fi-family-592-1991-859-2018.db \
  --workers 2 --max-tasks-per-worker 1

# Build the Swedish counterpart from the exported Swedish segment graphs, then
# compose both language-family containers into one manifest entry.
uv run lawvm export-statute-family-db \
  --family-id sv-family/592-1991-859-2018 \
  --segment 592/1991=viewer/data/sv-592-1991.db \
  --segment 859/2018=viewer/data/sv-859-2018.db \
  --successor-edges viewer/data/fi-family-592-1991-859-2018-edges.jsonl \
  --out viewer/data/sv-family-592-1991-859-2018.db
uv run lawvm export-viewer-corpus \
  --out-dir viewer/data \
  --manifest viewer/statute-timeline-manifest.json \
  --work-list viewer/statute-timeline-fi-sample-and-family-work-list.json \
  --languages fi-FI,fi-SE \
  --family-db viewer/data/fi-family-592-1991-859-2018.db \
  --family-db viewer/data/sv-family-592-1991-859-2018.db \
  --skip-existing

# Rebuild the independently hash-checked segments used by the witnessed
# 592/1991 → 859/2018 successor-chain containers before composing those DBs.
uv run lawvm export-viewer-corpus \
  --out-dir viewer/data \
  --manifest /tmp/lawvm-family-segments-manifest.json \
  --work-list viewer/statute-timeline-family-segment-work-list.json \
  --languages fi-FI,fi-SE \
  --no-family-discovery \
  --workers 2 --max-tasks-per-worker 1

# A bounded bilingual run (useful before a full corpus export).
uv run lawvm export-viewer-corpus --scope bench --limit 25 \
  --out-dir viewer/data --manifest viewer/statute-timeline-manifest-fi-sv.json
```

`--work-list` accepts a newline file, a CSV with `sid`/`statute_id`/`work_id`,
or a JSON array (or `{ "statutes": [...] }`). Use `--dry-run` to enumerate
without writing and `--fail-on-error` to make a batch fail after writing its
accounting manifest. `exported_count` counts newly written artifacts;
`reused_count`/`skipped_count` counts only validated `--skip-existing` artifacts;
invalid existing files are failures, never both. The timeline picker is one
searchable combobox over ids, titles, work ids, language expressions, and
aliases. Search matches are ranked by descending version/change count, with
stable identifier/title tie-breakers. It renders only a bounded result window
(with a result count), so a large manifest never creates a 300k-option native
dropdown.

For Finland `--scope all`, work ids are enumerated independently from the
archive's `fin` and `swe` source-expression locators. A work may therefore be
present in the Finnish lane but absent from the Swedish lane; that absence is
kept as a failed/gap disposition rather than borrowing the other expression.
A missing Swedish amendment source inside an otherwise usable chain is
recorded in the transition graph's `source_gaps` metadata and remains visible
on that date in the viewer.
An export may therefore contain replay-derived, hash-checked transitions
without an **engine-verified transition** at the export's declared checker level
for a given language expression and date. That missing checkpoint remains
explicitly unavailable; the viewer never carries a prior verified state
forward.

Exports use separate worker processes because source/replay caches can retain
large trees. `--workers` defaults to two and is admitted against both
`--memory-budget-mib` (4 GiB) and `--worker-memory-mib` (768 MiB); the scheduler
keeps at most two batches per worker resident. Workers are recycled after one
export by default (`--max-tasks-per-worker`) so a long corpus run cannot grow a
single process's cache without bound. Lower the per-worker reservation or use
`--workers 1` on a memory-constrained machine; the manifest records the
requested and effective settings under `parallelism`.

Locale aliases `fi-FI` and `fi-SE` normalize to the Finnish and Swedish
expressions (`fi` and `sv`). A reviewed `statute-family-graph.v2` artifact (or
legacy `v1` artifact) can
be composed into the same manifest without duplicating its segment databases:

```sh
uv run lawvm export-viewer-corpus \
  --languages fi-FI,fi-SE \
  --family-db viewer/data/fi-family-592-1991-859-2018.db \
  --out-dir viewer/data \
  --manifest viewer/statute-timeline-manifest-fi-all.json \
  --skip-existing
```

The family entry carries the exact segment set and points the picker at one
shared SQLite artifact. The viewer opens that artifact once, switches between
namespaced segment states in memory, and keeps each segment's checkpoint
verification independent. When a family DB is supplied, its segment works are
owned by that family entry and are not duplicated as standalone manifest
entries; the requested/export/reuse accounting therefore stays disjoint.
When both FI and SV entries are present for a work (or for the same family
segment), the **Source text** control beside the separate interface-language
control switches expressions without treating them as one legal identity.
The **FI/SV comparison** mode is the complementary inspection view: it uses
one work-level commencement/effective-date clock for both expressions and
folds the paired export at that selected date. Publication and acquisition
dates are never used or shown as legal dates. If an older paired artifact lacks
that exact checkpoint, the pane is still folded at the shared work date but its
own checkpoint badge remains unavailable; the UI does not expose a date-skew
diagnostic. The two texts render in one shared scroll surface with
CSS-equalized paired rows, and the structural account stays visible while the
reader scrolls.
Address anchors are used when
available and ordinal position is only a visual fallback; neutral word
highlighting is a text observation, never a cross-language mutation or
provision-identity claim. The paired checkpoint hash is checked separately.
When a generated pair has the optional `parallel_findings` projection, the
gutter stays empty for matching invariant sets and shows a small warning only
for a one-sided statute reference, number, date, decimal, or context-typed
symbol. Comparison is set-based, so order and punctuation-only date formatting
do not warn; the browser renders these Python-produced observations and does
not run its own semantic linter.
The checked-in sample has paired FI and SV successor-chain containers
(`592/1991 → 859/2018`) composed under one manifest entry. Each language still
has independently hash-checked segment state and checkpoint hashes; the shared
family row is a navigation/projection surface, not a cross-language identity
claim. Other sample SV exports remain standalone bilingual counterparts. When
an amendment's Swedish source XML is absent, the corresponding graph carries a
`source_gaps` row and the viewer leaves that date explicitly unavailable; it
never substitutes Finnish source. The timeline badge is a localized
`source gap`/`källucka`/`lähdeaukko` label; source IDs and diagnostic codes are
available in its accessible tooltip rather than being shown as raw primary UI.
With `?api=https://…`, the read-only API catalog
supplies family entries and `/v1/regimes/{id}` supplies segment metadata before
the artifact is downloaded.

The UK sample is five heavily-amended, well-replaying acts (Road Traffic Act
1988, Police Act 1997, Education Act 2002, New Roads and Street Works Act 1991,
Food Safety Act 1990). Regenerate any entry with the jurisdiction flag:

```sh
uv run lawvm export-transition-graph -j uk --statute ukpga/1988/52 \
  --out viewer/data/ukpga-1988-52.db
```

`.db` artifacts under `viewer/data/` are gitignored; only the manifests and
viewer source are tracked. Re-run the exports locally to populate the data dir.

## Layout & interaction model

Two columns, no detail sidebar: a sticky **TOC minimap** on the left and the
**statute as a readable document** (chapters/sections as collapsible outline
rows, momentti/kohta as prose). Provision history opens **inline under the
clicked unit**.

- **Sticky topbar** — modes, § quick-jump, verification badge, and the date
  scrubber travel with you (a 200-§ statute is unusable otherwise).
- **Real time axis** — change dates at their true temporal positions (bursts
  visible as dense tick clusters); click or drag to scrub. Scroll position is
  preserved across date changes so you can scrub time while reading one §.
- **TOC scroll-spy** — the left minimap follows the main-pane scroll position
  (suppressed while you hover the TOC); filter box + Enter jumps.
- **§ quick jump** — "54 a" jumps to the section; if it is repealed/lapsed on
  the selected date it jumps to its ghost tombstone in place.
- **Change badges + lifecycle strips** (section rows, ghost lines) — count
  `3/12` = changes up to the scrubbed date / total over the timeline, plus a
  micro time-strip: half-height duration bars (in force / repealed gap /
  fixed-term-lapsed gap) and full-height event ticks (insert / amend / repeal /
  expiry) at real time positions, future events dimmed, current date as a
  cursor. Clicking opens the version history.
- **Per-block history chips** — a momentti/kohta that has *ever* changed shows
  a persistent `⌚ N` chip; unchanged blocks keep a quiet hover button whose
  tooltip says they are unchanged since the original act.
- **Ghost tombstones** — a §/momentti repealed or expired before the selected
  date renders as a muted line at its original position (date + repealing act),
  with its own history. Removals never silently vanish, at any depth.
- **Versiohistoria (inline)** — every version with validity interval, op-kind
  badges, amending act, preparatory-works link, and a **hierarchically
  localized diff**: decomposed into the changed sub-provisions (addressed),
  never one flat wall of chapter text. Fixed-term expiries are attributed to
  the act that scheduled them ("määräaikainen voimassaolo päättyi" + säädös),
  never shown as unexplained deletions. "Kopioi viittaus" / "Kopioi pysyvä
  linkki" produce a footnote-ready citation and a hash-anchored permalink.
- **Muutokset** — amendment-as-ops changelog; each hash-checked transition is
  decomposed into localized per-provision before/after diffs.
- **Diakroninen haku** — exact-substring search across all historical content;
  reports in-force intervals and which amendment introduced/removed the phrase.
- **Vertaa** — two-date compare: every changed provision listed with diffs
  exposed directly plus compact when/what metadata (the change dates in the
  interval and the acts effective each day).
- **Ctrl-F safe** — collapsed bodies use `hidden="until-found"`.
- **Hash-anchored permalinks** — URL hash encodes (statute, date, address,
  tree-hash prefix); on load the viewer re-folds, re-verifies, deep-links and
  shows "sitaatti todennettu" when the embedded hash matches.

## Diffs

Word-level via `diff_match_patch` (token-encoded, same engine as the
finlex/estonia viewers; dependency-free LCS fallback if the CDN is absent),
rendered as a **unified tracked-changes view**. Below a similarity threshold
(35% unchanged material) the change renders as an explicitly labelled
**wholesale replacement** — clean before/after blocks (side-by-side when there
is room) instead of word-level confetti. Oversized diffs degrade loudly, never
silently.

## Checker level vs derived localization

Transitions are checked at the export's covering-frontier granularity
(`meta.coverage_granularity`; the bundled 301/2004 export is
chapter-grained — finer tilings lose chapter/section heading scaffolding from
the covering blobs, so chapter-level checking plus derived localization is the
current sweet spot). Everything finer-grained the viewer shows — per-§/momentti
version trails, change badges, lifecycle strips, ghost tombstones, localized
diffs — is **derived in the browser by comparing the replay-derived folds**, and
the history panel says so in plain language. The browser reports hash-checked
replay evidence; it does not establish legal authority, and it never resolves
legal targets or interprets amendment language.
`expires_date` rows are unsupported and trigger a loud visible error rather
than a silent (and legally wrong) deletion — reversion must arrive as explicit
transitions.

Deliberately NOT in the viewer: a knowledge-time ("law as known on date K")
axis. Filtering transitions by annettu-date browser-side would produce folds
with no engine checkpoint to verify against; bitemporal viewing needs
engine-authored knowledge-time checkpoints in the export first. The
annettu/voimaantulo gap per change and enacted-but-not-yet-effective versions
("tuleva muutos") are already visible.

## Universality

All UI strings live in a per-language table (`fi`, `en`); jurisdiction-specific
presentation (structure-kind labels, address formatting, op-kind vocabulary,
preparatory-works link building, citation dates) lives in profiles (`fi`, `uk`,
`generic`). The active pair is chosen from DB meta (`lang`, `jurisdiction`)
with manifest fallback. Node addresses are derived from each node's own
`num`/`label` (e.g. `section:104a`), **never** positional counters, so
non-contiguous §§ address correctly. A UK/EE/NZ export needs a profile entry
and a strings table — no structural changes.

## Data contract

SQLite tables used: `meta` (incl. `coverage_granularity`,
`localization_status`, `jurisdiction`, `lang`, and the explicit original-state
metadata), `content_blobs` (BLOB node JSON, UTF-8), `initial_state`,
`transitions`, `checkpoints`, `source_artifacts`, `active_at`, `display_nodes`,
`evidence_events`, and `lawvm_interlinks`. `initial_state` is the engine's
unamended replay baseline (sentinel `0000-00-00`), not an additional in-force
date. The v1 hash-checked fold remains empty-seeded; the viewer uses this table
only for first-date before/after localization and version history, so a
commencement/first-amendment date collision cannot turn the amended text into
the original-act baseline. The viewer never
parses legal prose for citations: `lawvm_interlinks` carries LawVM-computed
semantic links, and inline painting is enabled only for rows that already carry
rendered span coordinates. See `transition-graph.v1` in
`src/lawvm/tools/export_transition_graph.py` for the authoritative definition.


### Session and required-content checks

Selecting a work clears the previous active session. The viewer reads the
candidate database, family segment, metadata and initial selected-date frame
before publishing the new session. Acquisition captures the normalized manifest
input before its first await and uses that same immutable input for URL,
release, size, pin, logical dataset selection and publication. Family-root
convenience selection uses the original normalized segment choices and requires
the chosen segment to belong to the acquired physical resource. A failed or superseded attempt cannot
publish another work's text or verification badge. Unpublished database handles
close; same-family navigation transfers the existing read-only handle only
when its URL, pin, release, size and acquisition mode match. Reloading is the
recovery path after a required-content failure.

Required content reads reject missing rows, SQL errors, malformed UTF-8/JSON,
invalid tree shapes and structural digest mismatches. Both the main document
and paired expressions use this check. Successful cached values are immutable;
failed reads are not cached. Every initial-state row is received before map
construction: addresses are nonempty strings and live content commitments are
exact lowercase 64-digit hex strings. Missing/empty hashes cannot become omitted
rows, scaffolds or tombstones. Genuine zero-row initial states, explicit removals
and absent optional presentation tables remain supported.

The three checks have distinct subjects: an artifact SHA binds file bytes, a
checkpoint hash binds the address-to-subtree-digest map, and each decoded blob
is bound to its subtree digest using Core's frozen ordered DFS recipe
(`kind NUL label NUL text SOH children STX`). That recipe intentionally ignores
attributes and equates absent/empty labels. The browser checks JSON tree shape
and the declared structural digest, including generic nonempty kind strings;
it does not duplicate Core's semantic kind registry, prove auxiliary attribute
meaning, or establish legal correctness.

The frozen V0 framing is ambiguous for fields containing its reserved NUL, SOH
or STX controls. Required viewer content therefore rejects any of these three
characters in kind, label or text with
`content_blob_v0_delimiter_domain_unsupported`. Address fields also exclude these
controls. This is an explicit unsupported input domain, not a source-text repair:
no bytes are stripped, escaped or silently rehashed. The generic historical
codec and every ordinary delimiter-free commitment remain unchanged. Attribute
contents remain outside the structural commitment. General producer admission
or a versioned hash repair requires a separate owner decision.

Paired rendering receives the captured physical resource descriptor together
with the requested statute, family segment and declared schema context. A
same-ID context change reacquires the selected data; an unavailable target or
obsolete callback cannot inherit or retire a different successful session.
Promise success and failure deliveries also bind the paired attempt generation,
so same-work mode re-entry cannot admit an older error. Queued permalink/history
and date-navigation work rechecks its original work and selection on delivery;
a stale request cannot open the new work's history. Current requests and their
errors remain visible.

Targeted regression commands (Node 24+ supplies `node:sqlite`):

```sh
node --test --test-isolation=none viewer/test/api_catalog_pin_node.test.js viewer/test/fold_memo_node.test.js viewer/test/session_content_node.test.js
uv run --no-project --with playwright python viewer/test/session_content_smoke.py
```

The browser regression uses actual SQL.js and existing exported artifacts,
including explicit family-origin navigation. Its altered private fixture has a
matching whole-file pin; the negative verifies the separate decoded-content
binding. The broader `viewer_smoke.py` remains a separate gate.
