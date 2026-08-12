> **Status (2026-08-12):** R1 inventory/freeze artifact.  Read-only inventory
> performed against clean commit `5bfda213f` before the unrelated dirty FI
> normalization/build lane advanced.  This note does not authorize legacy
> replacement, identity migration, or replay authority.

# FI A3 legacy consumer and identity inventory

## Proposition boundary

`FiSourceGroupBinding` remains a legacy source-group/evidence proposition.  The
`FiOrdinaryCandidateDossier` is a distinct source/canonical population and
execution-subject proposition.  Their IDs are not aliases and are not shared
operation or provision identities.

## Production source-tree consumers

The current production references are limited to the existing evidence-sink
plumbing and the A3 construction seam:

| Path | Use | Disposition |
|---|---|---|
| `src/lawvm/finland/source_group_binding.py` | legacy binder, carrier, identity recipes, residuals | sole legacy owner; frozen |
| `src/lawvm/finland/process_call.py` | typed optional `source_group_binding_results_out` sink | preserve as evidence compatibility plumbing |
| `src/lawvm/finland/process_pipeline.py` | invokes legacy binder when its explicit sink is requested | preserve; no new semantic fields |
| `src/lawvm/finland/process_result_builder.py` | typed sink annotation | preserve; no public semantic schema |
| `src/lawvm/finland/replay_entrypoint.py` | forwards optional sink results | preserve; no apply authority |
| `src/lawvm/finland/replay_pipeline.py` | signal/result carrier and optional forwarding | preserve; no identity reinterpretation |
| `src/lawvm/finland/replay_request.py` | request/sink typing and capture routing | preserve; no durable/public join key |
| `src/lawvm/finland/ordinary_candidate_population.py` | imports the legacy binder only for independent parity/legacy evidence | preserve as a test/parity dependency; never use its selected rows as A3 population |
| `src/lawvm/core/observation_registry.py` | observation labels for the legacy sink | preserve descriptive labels only |

The `source_group_binding_results_out` field is an additive observation sink at
the replay boundary.  It is not a persisted/API legal-state field and does not
authorize apply or select a resolver.

## Test and snapshot consumers

The following are tests or machine snapshots, not semantic production owners:

- `tests/test_fi_source_group_binding.py` — legacy carrier/binder tests;
- `tests/test_fi_ordinary_candidate_population.py` — independent A3/legacy
  parity fixtures;
- `tests/test_fi_replay_products.py` — real old/new crosswalk witness;
- `tests/corpus_pin_helpers.py` — optional test sink forwarding;
- `tests/data/replay_coverage_snapshot.json` and
  `tests/data/module_roles_baseline.json` — module/accounting metadata;
- plan/architecture notes under `notes/` — descriptive evidence and deletion
  triggers.

No `lawvm.api`, public claim, manual-claim store, SQLite store, parquet/export
schema, or durable identity consumer was found for `FiSourceGroupBinding`,
`evidence_id`, or `source_group_id`.  The existing real parity test is a
test-local named matrix; no production relation carrier is required by the
current consumer inventory.

## Identity and migration findings

The legacy binder emits its own `evidence_id`, `source_group_id`, and
`canonical_intrinsic_operation_id` recipes.  The A3 dossier emits distinct
`dossier_id`, member/subject roots, and core operation identity projections.
The current test matrix intentionally records the recipe differences.  No
legacy ID is approved as a cross-proposition durable join key.

There are no legacy persisted records requiring a migration reader in the
current source tree.  If a future store/export introduces one, the migration
must carry an explicit old-ID → new-proposition relation and preserve
legacy-only/unmatched rows; deletion is not authorized by this inventory.

## Freeze acceptance and deletion trigger

`tests/test_fi_source_group_binding.py` contains the source-tree allowlist
ratchet for production references.  A new production file mentioning the
legacy module/carrier fails until this inventory and its owner disposition are
updated.  The ratchet is intentionally narrow: it does not forbid existing
legacy bug fixes or test fixtures.

The legacy binder may be deleted or reduced to a projection only after:

1. every consumer and residual population has an independent disposition;
2. the old/new parity matrix is production-live and covers qualified and
   withheld cases;
3. no durable/public field relies on a legacy ID;
4. any migration reader is tested and deployed;
5. the replacement owner remains evidence/non-authorizing at the boundary;
6. Sol reviews the deletion/projection diff.

Current result: `no production relation consumer -> no relation code`; legacy
retirement remains explicitly blocked.
