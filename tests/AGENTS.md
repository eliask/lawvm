# Tests (`tests/`) — agent contract

**Authority:** Repository root [`AGENTS.md`](../AGENTS.md) §2.9 and §3.6. This file specializes test discipline only. It does not weaken root rules.

## Positive vs synthetic

Distinguish clearly in tests and reports:

- **Production-path positive:** input reaches the assertion through the same phases and entry points users/replay use.
- **Synthetic setup:** fixtures, stubs, or direct calls that skip phases — valid for isolation, but **not** sufficient alone for guard liveness or serving claims.

## Guard liveness

Every new guard or strict-mode check needs a test that drives a **known-violating input through the full production path** and asserts the diagnostic fires. A unit test of the guard function alone is **not** enough (root `AGENTS.md` §2.9).

## Hostile and honest controls

- Add **negative / hostile** cases so rules do not fire on nearby valid shapes.
- For tip-bank attribution: include **honest controls** (e.g. candidate removed, clean tip) so reds are not mislabeled as introduced by your change.

## Gating

- **Never** gate with raw `pytest tests/` — it pulls `@network` and `@slow` and skips ruff/ty.
- Use `./scripts/ci.sh`, named shards (`--shards core_timeline`, `--shards ingest`, etc.), or `./scripts/ci.sh --affected <paths>` as the packet specifies.
- Invoke Python via `uv run pytest`, not bare `pytest`.

## Archive and skips

When `data/*.farchive` is absent, corpus tests may skip. Document skip behavior in the test or fixture; do not treat skip as green corpus proof.

## No synthetic leakage

Markers and scaffolding strings used only in tests must **not** appear in public legal output, persisted artifacts, `LegalAddress`, or `ProvisionTimeline`.

## Parser and integration

Parser or grammar changes must run **downstream integration** too — the affected-path shard selector can miss replay/integration failures when only the parser file changed.

## Contract pointers

- Root `AGENTS.md` §2.9 — test levels (synthetic, corpus, negative, strict-mode, no-leak)
- `notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md` — filter conservation / receipts
- `notes/REPLAY_INVARIANTS_AND_FAILURE_MODEL.md` — phase-appropriate assertions
- `notes/ARCHITECTURE_LEAK_LEDGER.md` — inherited red shards vs your diff
