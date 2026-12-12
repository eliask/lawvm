# Changelog

## v0.5.0 - 2026-12-12

About 14,800 commits since v0.1.0. The jump in number signals how much changed;
it is not a stability promise. In 0.x, import paths, CLI and HTTP JSON output,
finding identifiers and strict-profile details may still change in any release.

### Changed

- Status moves from alpha research preview to beta-stage research compiler.
- The architecture is now specified as a pipeline contract (planes, phases,
  waists, seams) and a semantic spine of owners for identity and lineage,
  legal-state values, topology, materialization, source compilation and
  effective-time planning. Start at `notes/LAWVM_ARCHITECTURE_INDEX.md`; what
  the serving path has already cut over is in
  `notes/LAWVM_SEMANTIC_SPINE_STATUS.md`.
- Conservation, determinism, naming and module-role ratchets now constrain
  changes (`notes/DISCIPLINE_GATES.md`); ownership ratchets live in `tests/`.

### Added

- Frontends for New Zealand, Poland, Switzerland, Japan, South Korea and the
  Open Law Library; see `docs/jurisdictions.md` for what each one claims.
- US federal grew from bootstrap tooling to USLM Public Law and U.S. Code
  acquisition, candidate lowering and dry-run accounts.
- HTTP API (`lawvm-api`, `api` extra): a versioned `/v1/` read surface over
  precomputed, checked projections, with every `/v1/` response carrying its
  release identity (a mutable `dev` identity until a release registry exists).
- LawVM Explorer (`viewer/statute-timeline.html`): law in force over time in
  the browser, in Finnish, Swedish and English, with each date's structure
  checked against the engine hash; it can load its catalog from the HTTP API.
- A relation-graph viewer (`viewer/law-graph.html`) over content-hashed
  substrate packs, which `src/lawvm/substrate/` builds and checks.
- `lawvm recipes`, which groups CLI commands by task.

## v0.1.0 - 2026-04-26

Released 2026-04-26. This section stayed open afterwards: the Open Law demo,
Estonia, release-hygiene, archive, package-check and local-CI entries were
added on 2026-04-28 and 2026-05-11.

### Added

- Public release docs for getting started, benchmark methodology,
  Open Law demo, jurisdiction maturity, project history, and security/privacy
  notes.
- Root roadmap and changelog for the v0.1 release line.
- MIT license and package license metadata.
- Release hygiene script for dirty-worktree checks, public-doc link checks,
  credential-pattern scans, developer-local path scans, and large tracked file
  scans.
- Tracked-file-only release archive helper that runs release hygiene before
  creating a `git archive` from `HEAD`.
- Package-build checks in release hygiene for wheel/sdist metadata, pinned
  `farchive` provenance, analytics extras, and generated rulebook package data.
- Canonical local CI now runs release hygiene in dirty-worktree mode after the
  bounded non-network test suite.
- Public framing for Finland findings as reported candidate divergences, not
  confirmed official errors.
- Estonia replayable corpus and publication SQLite export tooling for browsing
  replay-vs-Riigi-Teataja divergences beyond the small benchmark slice.
- Riigi Teataja-confirmed `Audiitortegevuse seadus` § 95^2(1) correction
  recorded as an Estonia residual-inventory correction notice.

### Changed

- Cleaned the public documentation surface by removing tracked internal notes,
  historical investigation archives, and noisy pre-v0.1 work queues from the
  repository.
- Updated README and docs indexes to point at the current public release
  surface.
- Softened legacy viewer wording from "errors" / "confirmed" framing toward
  candidate-finding framing.

### Verification

- Before this release-doc cleanup, the full test suite passed with
  `7350 passed, 100058 skipped, 46 warnings` using:
  `uv run pytest tests/ -q --override-ini='addopts='`.
- During the 2026-05-11 release-hygiene pass,
  `./scripts/release_hygiene.sh --allow-dirty` passed and the bounded local
  CI gate `./scripts/ci.sh` passed with `7762 passed, 15 skipped`. That CI gate
  excludes network, slow, pipeline-gold, and citation-routing lanes.
- This changelog does not claim that every future checkout is green; rerun the
  local tests before tagging.

### Known Limitations

- v0.1 APIs, CLI JSON output, and finding identifiers are not stable.
- Full replay workflows require local archived source artifacts that are not
  shipped in the public repository.
- Finland is the reference frontend. Other jurisdiction frontends are
  experimental unless their docs say otherwise.
