# LawVM

> **Bottom line:** LawVM compiles published legislation and amendment histories
> into point-in-time legal text-state, together with a checkable account of how
> each transition was derived and what the compiler could not prove.

Amendment instruments are programs written in legal language. They insert,
replace, repeal, renumber, move, commence, suspend, revive, and expire parts of
an evolving statute tree. LawVM turns those instructions into typed operations,
admits only validated operations to replay, builds temporal legal state, and
keeps uncertainty visible rather than repairing it by guesswork.

> **Status:** LawVM is a beta-stage research compiler. Its invariant system,
> shared core, and principal frontend workflows are mature; public Python APIs,
> CLI output schemas, and some cross-frontend qualification surfaces still
> evolve. LawVM is not an official consolidation, legal authority, or legal
> advice.

## Frontends

LawVM has one shared legal-state core and multiple frontends for materially
different source systems. This is the current frontend map.

| Frontend | Distinguishing source and replay shape |
| --- | --- |
| **Finland** | Deep reference path from amendment sources through replay, timelines, and point-in-time text-state |
| **Estonia** | Replay as a consistency check against authoritative consolidated text |
| **United Kingdom** | Effects, extent, commencement, and version reconstruction |
| **New Zealand** | Official point-in-time versions, broad dry-run, and bounded actual replay |
| **Poland** | ELI/Sejm source stack, typed amendment lowering, and conservative replay |
| **Norway** | Structured amendment sources plus commencement evidence |
| **Sweden** | Current text, source history, and official-act evidence lanes |
| **European Union** | Cellar/EUR-Lex acquisition, instrument relationships, and amendment modeling |
| **United States federal** | USLM Public Law and U.S. Code acquisition, candidate lowering, and dry-run accounts |
| **Switzerland** | German, French, and Italian expression alignment with typed cross-language admission |
| **Japan** | e-Gov and Diet source histories, observed state, typed lowering, and bounded replay dossiers |
| **South Korea** | Observed source histories and bounded typed amendment-replay families |
| **Open Law Library** | Audit of an explicit `codify:*` operation language against publication snapshots |

Finland remains the deepest reference frontend. Other frontends reach different
compiler stages and expose different residual frontiers; none should be read as
“done.” See the [jurisdiction status and claim-boundary
guide](docs/jurisdictions.md) for the maturity model.

## Why LawVM Exists

Most legal-text systems publish a current or point-in-time text surface. That is
useful, but it hides the state transition that produced the text. When a source
is incomplete, an amendment is ambiguous, commencement is conditional, or a
consolidation disagrees with the amendment record, the final text alone cannot
explain what happened.

LawVM asks a lower-level, executable question:

> Which published source instructed which change to which legal unit, when did
> that change take effect, what mutation actually landed, and what evidence or
> unresolved condition remains?

This is the text-state layer of law. LawVM does not compute purposive
interpretation, doctrinal consequences, compliance, policy judgment, or what a
court should decide. Those systems may consume LawVM outputs; they are not what
LawVM itself claims to compile.

The objective is source-faithful state, not maximum similarity to an official
or editorial consolidation. A consolidated text is an important comparison
witness, but it may be stale, corrected on another schedule, editorially
normalized, or legally non-commensurable with replay. Agreement is evidence.
Disagreement is something to classify. Neither silently rewrites the compiler.

## How It Works

```text
published source artifacts + prior legal state
                    |
          acquire, preserve, and parse
                    |
        typed candidates + typed residuals
                    |
      validate target, payload, time, and scope
                    |
             admit exact operations
                    |
        replay + receipts + lineage events
                    |
       timelines + point-in-time text-state
                    |
      checkable dossier + consumer projections
```

The phases are forward-only. Once a typed representation owns a fact, a later
stage cannot quietly re-read raw prose or rendered text to invent different
meaning. At each boundary, every relevant input must be accepted, rejected with
a reason, retained as a typed residual, or recorded as a violation. Nothing
load-bearing is allowed to disappear merely because the compiler cannot handle
it yet.

The result is therefore not just a value. In compact form:

```text
result = value + evidence + residuals + findings + coverage + authority status
```

## What LawVM Produces

| Artifact | What it lets you ask |
| --- | --- |
| Point-in-time statute tree | What did this legal text say on a declared date? |
| Typed operation stream | Which insert, replace, repeal, move, or lifecycle instruction was compiled? |
| Mutation receipts and transition accounts | What paths actually changed, and did they stay inside the admitted target? |
| Provision timelines and lineage | Which amendment created this wording, and how did identity survive moves or renumbering? |
| Findings and residual ledgers | What was ambiguous, unsupported, rejected, source-pathological, or still manual? |
| Replay-versus-witness adjudication | Is a disagreement a deterministic compiler gap, a manual-compilation frontier, or a suspect comparison surface? |
| Dossiers and projections | Can another tool inspect or reproduce the value and its account without treating a view as the source of truth? |

## Trust Model

LawVM's central rule is: **do not silently delete, reroute, widen, reorder,
invent, or repair legal state.** The practical consequences are:

- Generators may propose rich candidates; typed validators decide whether an
  exact candidate is admissible.
- Replay consumes admitted operations. It does not reinterpret legal prose or
  turn a failed `REPLACE` into a convenient `INSERT`.
- Evidence explains a decision but does not become execution authorization by
  existing, by scoring highly, or by carrying a confidence field.
- A mutation outside an operation's target needs an explicit migration,
  recovery, or editorial-projection record—or it fails.
- Unsupported operations, ambiguous targets, filtered lanes, and comparison
  disagreements retain typed receipts instead of vanishing.
- Over-retention is the conservative failure. Destroying state to make output
  resemble a comparison source is forbidden.

The normative semantics are in [AGENTS.md](AGENTS.md). The compact architecture
map is [LawVM Architecture Index](notes/LAWVM_ARCHITECTURE_INDEX.md), and the
canonical vocabulary and authority boundaries are in [LawVM Pipeline
Contract](notes/LAWVM_PIPELINE_CONTRACT.md).

## A Beta Built for Agent-Driven Iteration

LawVM is no longer an early parser prototype. The current repository contains
more than ten thousand commits, following an earlier private experimental
history. That history is context, not proof; the stronger maturity signal is
the machinery now available to constrain change:

- typed phase, plane, and core/frontend boundaries;
- immutable tree operations, mutation accounting, timelines, and lineage;
- strict profiles, registered findings, and production fire drills;
- synthetic, property, integration, and corpus regression tests;
- architecture, naming, ownership, conservation, and determinism ratchets; and
- affected-path CI plus an adversarial multi-agent review protocol.

This makes much of frontend development agent-operable. Coding agents can
inspect a new source family, propose typed syntax and residuals, implement a
bounded frontend lane, drive it through the real core, run the relevant gates,
and iterate without waiting for hand-written orchestration at every step.

That autonomy is deliberately bounded. An agent's proposal, test result, or
confidence does not grant legal-state mutation or legal authority. New
authority-bearing semantics, unresolved legal-source judgments, and public
reliance claims still require explicit proof boundaries and accountable review.

## Quick Start

LawVM requires Python 3.14+ and uses [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
uv run lawvm --help
uv run lawvm recipes
```

`--help` is the live capability map; `recipes` groups commands by tasks such as
finding related law, reading point-in-time state, and tracing amendment history.
The top-level README intentionally does not duplicate the complete command
catalogue.

Many replay workflows require official-source archives that are too large or
too environment-specific to ship in Git. LawVM looks in the checkout's local
`data/` directory by default. If the archives live in a canonical checkout
shared by worktrees, point LawVM at that root:

```bash
export LAWVM_CANONICAL_DATA_ROOT=/path/to/canonical-lawvm-root
```

The named root must contain the relevant `data/` artifacts. The path tells
LawVM where to look; source receipts and digests—not the path alone—establish
the identity of an input.

A representative Finland value-plus-account workflow is:

```bash
uv run lawvm replay 2002/738 --as-of 2024-01-01
uv run lawvm explain 2002/738
```

For complete Finland replay text for one uniquely selectable section, add
`--section`, for example
`uv run lawvm replay 2013/588 --as-of 2026-10-08 --section section:3`.
Unselected `--show-text` output lists section previews and marks any text it
truncates. It advertises a full-text selector only when the displayed address
round-trips through the selector parser to the same typed address and identifies
one materialized section; otherwise the preview remains and explains why that
route is unavailable. Selecting a missing or ambiguous typed selector reports
an error instead of returning section text. `read --raw` displays the selected
consolidated oracle snapshot; `--as-of` does not date-select raw text. Use
`uv run lawvm oracle-text 2013/588 --section section:3 --at-amendment 2025/933`
for an explicit oracle version, or omit `--raw` for replay point-in-time text.

Comparison and diagnosis are separate operations:

```bash
uv run lawvm diff 2002/738
uv run lawvm oracle-check 2002/738
```

See [Getting Started](docs/getting-started.md) for source acquisition, an
archive-free demo, package extras, and bounded smoke checks.

## HTTP API for Local Tools

The same read surface is served over HTTP, for consumers that should not import
the Python package: the Lakitutka integration (Kitti), the browser viewers in
`viewer/`, and other local tools. The transport is a swappable adapter over the
service protocol in `src/lawvm/api/service.py`; the deterministic core runs
without it. It is read-only: no mutation route, no source upload.

```bash
uv sync --extra api
uv run lawvm-api --transition-dir viewer/data --host 127.0.0.1 --port 8088
```

`--transition-dir` names a directory of `transition-graph.v1/v2` SQLite exports
(the same files the timeline viewer reads). Work, change-date, timeline,
structure and export answers come from it; without it those routes answer `404`
(for example `detail: "transition_dir not configured"`) or an empty export
catalog. State, document and provision-text answers read the source archive the
CLI reads (see Quick Start). `--host` defaults to `127.0.0.1`, `--port` to `8088`,
each cache to 50 entries, and `--cors-origin` (repeatable) stays off until an
origin is named. `GET /openapi.json` lists the routes this pin serves; that
document is produced by the transport and is not a frozen contract.

Every successful `/v1/` response is one envelope:

```json
{
  "schema": "lawvm.resolve.v1",
  "release": {
    "release_id": "dev",
    "engine": "lawvm",
    "engine_version": "unknown",
    "data_snapshot": "unset",
    "immutable": false,
    "note": "dev identity; immutable release registry not yet built"
  },
  "generated_at": "2026-12-13T00:35:22Z",
  "data": {
    "reference": "9/2023",
    "jurisdiction": "fi",
    "outcome": {
      "kind": "work",
      "status": "resolved",
      "canonical_id": "9/2023",
      "engine_id": "2023/9",
      "address": null,
      "display": "9/2023",
      "note": ""
    }
  },
  "request_id": "5cb4606840e14eac",
  "detail": { "requested": "standard", "provided": "standard" }
}
```

That is the answer to `POST /v1/resolve {"reference": "9/2023"}`; `engine_version`
reads `unknown` on a source checkout that has no installed package metadata.
`X-LawVM-Release-Id` repeats `release.release_id`, `ETag` hashes the body without
`generated_at` and `request_id`, and `Cache-Control` is `no-cache` for the
mutable `dev` release. Send `X-LawVM-Release-Id` to pin a request: a different id
answers `410` `LAWVM_RELEASE_NOT_SERVED` everywhere except `/v1/capabilities`,
which describes capability rather than served data. The release stays `dev` with
`data_snapshot: "unset"` until an immutable release registry exists.

Statute ids use the dash form in paths (`/v1/works/9-2023`), because Starlette
leaves `%2F` unmatched, and the canonical `num/year` form in POST bodies
(`{"statute_id": "9/2023"}`). `detail` accepts `summary`, `standard` or `audit`;
a derived projection reports `detail.provided: "audit_unavailable"` instead of
falling back to a lossier level.

| Route | Answer |
| --- | --- |
| `GET /healthz`, `GET /readyz` | process liveness; `readyz` reports release, `transition_dir` and cache occupancy |
| `GET /v1/capabilities`, `GET /v1/releases/current`, `GET /v1/stats` | jurisdictions and languages, per-operation maturity (`stable`/`preview`), release identity, cache counters |
| `POST /v1/resolve` | `{reference, jurisdiction?}` → `resolved`/`ambiguous`/`unresolved`/`invalid` with canonical and engine ids |
| `POST /v1/state/query` | `{statute_id, provision, as_of, jurisdiction?, query_type?, territory?}` → selection status, text and hashes |
| `GET /v1/works/{id}`, `/change-dates`, `/versions` | work record, change dates, per-amendment versions; `?jurisdiction=` is required |
| `GET /v1/works/{id}/document` | document tree, `format=flat` rows, one `address=` subtree, or the AKN/source XML projection with `?projection=pit&as_of=` |
| `POST /v1/works/{id}/provisions/text`, `/history` | addressed text at a date; every coalesced version of an address |
| `POST /v1/timeline/query`, `/structure/query`, `/compare` | provision versions, structure at a date, two selectors with a unified diff |
| `POST /v1/documents/query`, `GET /v1/documents/{id}`, `/effects`, `/provision-links` | source artifacts, derived effects (`lawvm.effects.derived.v1`), target addresses |
| `POST /v1/effect-sets/resolve`, `POST /v1/search/diachronic` | document refs → aggregate effects with explicit unresolved refs; substring scan with a scan-completeness account |
| `GET /v1/events`, `GET /v1/upcoming-effects` | derived transition feed with a release-bound cursor; transitions effective after `as_of` |
| `GET /v1/exports`, `/v1/exports/{id}`, `/v1/exports/{id}/download` | catalog with `sha256` and `size_bytes`, one descriptor, byte download with HEAD and Range |
| `GET /v1/regimes`, `/v1/regimes/{id}/…` | statute-family (regime) artifacts when the directory holds them |
| `POST /v1/batch` | up to 100 `resolve`/`state`/`timeline`/`compare` items at one release |

Refused requests carry a `code`: `400` malformed JSON, `413` body over 1 MiB,
`404` unknown work or export, `410` a release this service does not serve, `422`
invalid parameters or an unsupported jurisdiction. Legal absence and ambiguity
stay in `data`; a selected state that cannot be materialized for the date answers
`503` with the same envelope and a `detail.note`.

Attribution: the HTTP read surface follows the Lakitutka integration design
(Kitti). The service protocol is the normative contract and this transport
only carries it.

## Architecture and Repository Map

Jurisdiction frontends own source acquisition, cleaning, local parsing,
payload normalization, elaboration, lowering, source pathology, and comparison
policy. The shared core owns legal addresses, canonical effects, immutable tree
operations, temporal state, lineage, mutation accounting, evidence contracts,
and common consumer seams. Frontends do not hide a second replay kernel, and
the core does not absorb jurisdiction idioms before their shared shape is
proved.

- [src/lawvm/core/](src/lawvm/core/) — shared legal-state and accounting kernel.
- [src/lawvm/](src/lawvm/) — jurisdiction frontends, shared ingestion,
  integrations, API adapters, substrate/checker code, and tools.
- [tests/](tests/) — semantic regressions, properties, production fire drills,
  corpus gates, and architecture ratchets.
- [notes/](notes/) — tracked architecture and semantic specifications.
- [docs/](docs/) — public setup, jurisdiction, benchmark, history, and security
  documentation.
- [jurisdictions/](jurisdictions/) — tracked source-system manifests, API
  descriptions, bench inputs, and bounded jurisdiction evidence fixtures.
- [data/](data/) — committed corpus indexes/evidence and the local archive
  boundary for large source material.
- [jurisdiction_starter/](jurisdiction_starter/) — fail-closed skeleton for a
  new frontend.

For the deeper model, read [Theory of LawVM](notes/THEORY_OF_LAWVM.md). For the
frontend/core allocation rule, read [Cross-Jurisdiction
Architecture](notes/CROSS_JURISDICTION_ARCHITECTURE.md).

## Developing LawVM

Read [AGENTS.md](AGENTS.md) before changing the repository. It is the
client-neutral operating contract: mutation boundaries, typed carriers, total
accounting, working/review convergence, and verification entrypoints. Client
invocation details are on-demand in
[docs/AGENT_CLIENTS.md](docs/AGENT_CLIENTS.md).

The ordinary change-scoped gate is:

```bash
./scripts/ci.sh --affected <touched paths>
```

Test the motivating reproduction first. A semantic change should identify its
phase, rule family, source witness, old and new behavior, emitted finding, strict
disposition, and negative boundary. If the compiler cannot prove a case, improve
the typed account; do not make the final tree look plausible by guessing.

## Choose Your Next Path

| If you want to… | Start here |
| --- | --- |
| Understand the thesis | [Theory of LawVM](notes/THEORY_OF_LAWVM.md) |
| Install and run a bounded workflow | [Getting Started](docs/getting-started.md) |
| Assess frontend maturity and source models | [Jurisdiction Status](docs/jurisdictions.md) |
| Learn the canonical architecture vocabulary | [Pipeline Contract](notes/LAWVM_PIPELINE_CONTRACT.md) |
| Review the semantic safety rules | [AGENTS.md](AGENTS.md) and [Discipline Gates](notes/DISCIPLINE_GATES.md) |
| Add a jurisdiction frontend | [Jurisdiction Starter](jurisdiction_starter/) and [Cross-Jurisdiction Architecture](notes/CROSS_JURISDICTION_ARCHITECTURE.md) |
| Evaluate benchmark claims | [Benchmark Methodology](docs/benchmark-methodology.md) |
| Inspect release direction | [Roadmap](ROADMAP.md) and [Changelog](CHANGELOG.md) |
| Review security, privacy, and release artifacts | [Security and Privacy](docs/security-privacy.md) |

## Stability, Reliance, and License

LawVM's core concepts and internal correctness discipline are mature enough for
beta use and sustained frontend development. Import paths, CLI JSON formats,
finding identifiers, certificate envelopes, and strict-profile details may
still change before a stable v1 contract.

Do not use LawVM output as the sole basis for legal compliance, legal
publication, or automated decisions affecting rights. Check the declared source
bundle, date, profile, residual ledger, and comparison role, and consult the
responsible official sources and qualified legal professionals where reliance
matters.

LawVM is released under the [MIT License](LICENSE).

> A successful LawVM result is not merely text that looks right. It is an
> admitted transition whose source, target, temporal effect, landed mutation,
> lineage, and residual account can be reconstructed—and an explicit blocked
> result when that chain cannot be completed.
