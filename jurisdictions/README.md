# Jurisdiction support surfaces

`src/lawvm/<frontend>/` contains executable frontend code.  This directory
contains the small, tracked support surfaces that belong to a source system but
are not Python package code: acquisition manifests, API descriptions, bench
inputs, claim/spec notes, and bounded evidence fixtures.

The layout is deliberately separate from the legal corpus and archive store:

- `jurisdictions/<code>/` — source-system metadata and small, reviewable support
  artifacts.  Downloaded source files and derived caches under this tree are
  ignored.
- `data/<code>/` — committed corpus indexes/evidence and local archives that
  have an explicit retention policy; large source archives remain untracked.
- `src/lawvm/<frontend>/` — the frontend implementation and its typed seams.
- `tests/` — semantic, integration, and production-path regression coverage.

The current support surfaces are:

| Directory | Contents |
| --- | --- |
| [`uk/`](uk/) | legislation.gov.uk OpenAPI snapshots and acquisition manifests |
| [`eu/`](eu/) | Cellar/EUR-Lex acquisition manifests and scope notes |
| [`us/`](us/) | federal bench input, acquisition manifests, and exploratory spec ledger |
| [`switzerland/`](switzerland/) | small multilingual fixture manifests and frontend notes |

These directories are repository assets, not importable Python packages.  The
repository-local [`jurisdiction_starter/`](../jurisdiction_starter/) remains at
the root because it is a cross-jurisdiction contract/template (documents and
example evidence rows; no Python is imported from it).  Optional process-isolated services remain under
[`subprojects/`](../subprojects/); their generated environments and caches do
not belong in the repository.
