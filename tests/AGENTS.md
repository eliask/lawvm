# Tests (`tests/`) — agent contract

**Authority:** Repository root [`AGENTS.md`](../AGENTS.md) §2.9 and §3.6. This file specializes test discipline only. It does not weaken root rules.

## Positive vs synthetic

Distinguish clearly in tests and reports:

- **Production-path positive:** input reaches the assertion through the same phases and entry points users/replay use.
- **Synthetic setup:** fixtures, stubs, or direct calls that skip phases — valid for isolation, but **not** sufficient alone for guard liveness or serving claims.

## Guard liveness

Every new guard or strict-mode check needs a test that drives a **known-violating input through the full production path** and asserts the diagnostic fires. A unit test of the guard function alone is **not** enough (root `AGENTS.md` §2.9).

## Distinguishing cases

A meaningful test makes the correct relation and the incorrect one disagree on an observation the production consumer sees (root `AGENTS.md` §2.9). Select the dimensions that relation depends on:

- The same label or text under another chapter, root, or occurrence, including normalized keys that collide.
- Failure after a receipt exists, then the next operation. Eligibility follows the returned outcome. Presence or absence of an optional diagnostic sink leaves eligibility unchanged.
- Delete one required input before the accounting boundary, and after it. Duplicate an occurrence. Swap two same-shaped receipts. Change date, territory, or source revision alone.
- Cold and warm results across that context change.
- The same request through each declared surface, compared under that surface’s projection contract.
- With the new check disabled, the seeded violation is visible to the consumer. With the predecessor route unavailable, supported migrated behavior still works.
- A reusable-family claim admits a materially different real source and adds no statute-specific code. One memorized positive is exact-source qualification (root `AGENTS.md` §2.6c).

Keep at least one supported positive. Do not derive the expected target from the helper under test. Record the candidate, which tests were collected, executed, and skipped, and which archive inputs were present. A skip is not corpus qualification.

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
