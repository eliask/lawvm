# Poland frontend

The Poland frontend owns the official source acquisition boundary and the first
conservative semantic vertical. Every acquired response is evidence; source
relations and checkpoint candidates never grant replay authority. The v1
amendment AST/lowering lane emits only typed canonical operations, and replay
runs through the shared apply seam with exact-target and mutation-boundary
checks.

The source footing is the official ELI/Sejm surface:

- `https://api.sejm.gov.pl/eli/acts/{journal}/{year}/{position}` — JSON act
  metadata;
- `https://api.sejm.gov.pl/eli/acts` — publisher/year universe;
- `https://api.sejm.gov.pl/eli/changes/acts` — bounded incremental keeper
  change feed (not proof of a legal-text change);
- the same path with `/struct` — JSON source structure;
- the same path with `/text.html` or `/text.pdf` — API text representations;
- `https://eli.gov.pl/eli/{journal}/{year}/{position}/{ogl|tj|uj}/pol/{html|pdf}` —
  explicit published, consolidated, or codified text locators.

`uj` is codified text without legal force.  The locator type keeps it separate
from published and consolidated text instead of silently treating all text as
one oracle.

`PLPolandAcquirer` is the production source seam. It pins the OpenAPI
document, publisher/year inventory, act details, references, struct/HTML/PDF,
every metadata-listed text file, official journal landing pages, and every PDF
link exposed by those pages into `data/poland.farchive` (or an explicit test
archive). Farchive retains new observations behind an existing locator.
Failures, missing optional lanes, parser residuals, and bounded validation
limits remain typed rows in an immutable source-account manifest.

`inventory_poland_metadata(...)` remains the local metadata-only seam: every
response becomes an accepted metadata row or a rejected row with a stable
finding and bounded source snippet. The blocked P5 helper in `starter.py`
preserves source units outside the admitted grammar without inventing
operations. `compile_poland_program(...)` is the thin source-to-replay waist:
it returns the parsed program, lowering account, non-mutating dry-run report,
and shared apply-seam replay result together.

`PLPolandSourceStackAcquirer` is the corresponding bounded transport seam for
explicit Sejm, ISAP, PPIoP/TK, RPL, and EU-relation requests. It writes fetched
bytes plus content-addressed account head/manifest rows to an Farchive, while
cache, HTTP, transport, and content-length failures remain typed residuals.
These observations are preparatory/metadata evidence only and never authorize
Polish replay. `scripts/acquire_poland_source_stack.py` is the checked-in
operator command for bounded Sejm term pages/print plans and explicit
external-locator or JSON-manifest batches; later pages are explicit
`--sejm-term-page TERM/OFFSET/LIMIT` requests. It refuses to derive a PPIoP,
RPL, ISAP, or EU URL from an act ID. The official Sejm print/process payload
shape is documented in
the [Sejm API contract](https://api.sejm.gov.pl/prints.html).

`census_poland_eu_relations_farchive(...)` and
`scripts/census_poland_eu_relations.py` provide the corresponding read-only EU
relation account. They preserve opaque/CELEX-like identifier shape, date
presence, duplicate edges, and archive parse gaps without turning a metadata
edge into a Polish temporal event.

For a small end-to-end validation run:

```bash
systemd-run --user --scope -p MemoryMax=24G \
  uv run python scripts/import_poland_eli.py \
  --archive .tmp/poland-tiny.farchive --year-from 2020 --year-to 2020 \
  --max-publications 1 --workers 2 --min-interval 0.5 --pretty
```

The long DU crawl uses the same command with the default `data/poland.farchive`
and no `--max-publications`; keep the process under an explicit systemd memory
cap and use the conservative global request limiter.

The current v1 deliberately leaves tables/forms, external-event commencement,
constitutional effects, inflection-aware global rewrites, and other source
families as typed residuals. Exact numeric range/list replacement is admitted
only when every source-enumerated member is present and ordered; incomplete
groups remain residuals. The complete implementation contract and widening
sequence remain.
