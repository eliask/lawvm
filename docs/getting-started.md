# Getting Started

LawVM uses Python 3.14+ and `uv`. The repository and package metadata pin the
supported runtime to Python 3.14; older interpreters are not a supported
installation target.

## Install

```bash
uv sync
uv run lawvm --help
```

The package exposes the `lawvm` CLI plus a few jurisdiction-specific helper
commands through `pyproject.toml`.

## Smoke Checks

Run a small test module first:

```bash
uv run pytest tests/test_ir_jsonable.py -q --override-ini="addopts="
```

For the canonical bounded local CI gate:

```bash
./scripts/ci.sh
```

For targeted or matrix-style runs, list and run bounded pytest shards:

```bash
./scripts/test_shard.sh list
./scripts/test_shard.sh run norway
./scripts/ci_sharded.sh
./scripts/ci_sharded.sh --affected src/lawvm/norway/replay.py tests/test_norway_replay.py
```

The CI gate includes release hygiene in dirty-worktree mode. To run only the
release-surface checks while you have local edits:

```bash
./scripts/release_hygiene.sh --allow-dirty
```

Many corpus tests and replay commands depend on local archived source data.
The public repository includes small corpus indexes and fixtures, not the full
source archives. A full unfiltered pytest run is useful before major releases,
but it is heavier and may require optional local corpora or network-marked
lanes.

## Python Package Artifacts

LawVM is primarily developed from the repository with `uv sync`, but the v0.1
tree also builds ordinary Python package artifacts:

```bash
uv build --out-dir .tmp/package-build
```

The release hygiene gate builds the wheel and sdist, checks that package
metadata pins the exact `farchive` release, verifies expected CLI entry points,
and checks that package-local generated rulebook assets are included. Optional
local analytics commands such as `lawvm sql` and Parquet export need:

```bash
uv sync --extra analytics
```

## Archive-Free Demo

The Open Law Maryland demo uses public git repositories and does not require
Finlex `.farchive` data:

```bash
git clone https://github.com/maryland-dsd/law-xml.git .tmp/open_law/repos/law-xml
git clone https://github.com/maryland-dsd/law-xml-codified.git .tmp/open_law/repos/law-xml-codified

uv run lawvm open-law evidence-pack \
  --source-repo .tmp/open_law/repos/law-xml \
  --codified-repo .tmp/open_law/repos/law-xml-codified \
  --out .tmp/open_law/evidence-pack \
  --json

uv run lawvm open-law explain \
  --report-dir .tmp/open_law/evidence-pack \
  --limit 5

uv run lawvm open-law verify-pack \
  --report-dir .tmp/open_law/evidence-pack
```

See [open-law-demo.md](open-law-demo.md) for the claim boundary and follow-up
queries.

## Archive-Backed Finland Commands

```bash
uv run lawvm replay 2002/738 --as-of 2024-01-01
uv run lawvm explain 2002/738
uv run lawvm diff 2002/738
uv run lawvm oracle-check 2002/738
```

If a command reports a missing archive, install or build the relevant local
`data/*.farchive` artifact and rerun. Archive-first replay is intentional:
LawVM should know exactly which source surface produced a result.

## What To Inspect

- `replay` materializes point-in-time text-state from amendment sources.
- `explain` diagnoses replay-vs-oracle divergences for a statute; `evidence` builds the statute-level proof bundle.
- `diff` compares replay output against a witness or oracle surface.
- `oracle-check` classifies replay-vs-witness disagreement where supported.

v0.1 is a research preview. Treat command flags, JSON shapes, and import paths
as unstable until the v1.0 contracts are frozen.
