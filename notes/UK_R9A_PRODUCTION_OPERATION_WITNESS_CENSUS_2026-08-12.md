# R9a UK production-operation witness census (2026-08-12)

## Decision

**BANKED BLOCKED.** The canonical UK archive and the active `LAWVM_CANONICAL_DATA_ROOT`
are present and the real replay seam is reachable. The run below supplies a
useful production-shaped account, but it does not close the R9a qualification
gate: the source/effect-to-actual-operation relation is still producer-composed
and is not independently committed at the apply boundary. R9b must not emit a
positive qualification result until that relation and the batch terminal
surface are independently owned.

This packet is observation/evidence only. It grants no replay authority, does
not alter UK lowering or apply, and does not treat the official/current XML as
an oracle for mutation.

## Pinned environment and command

- active integration head observed: `0794a31c0`;
- repository: the active LawVM checkout;
- `LAWVM_CANONICAL_DATA_ROOT=<canonical-lawvm-root>`;
- UK archive: `data/uk_legislation.farchive` resolves to the readable
  canonical-root `data/uk_legislation.farchive` (5.5G);
- subject: affected statute `ukpga/1978/30`;
- enacted base locator:
  `https://www.legislation.gov.uk/ukpga/1978/30/enacted/data.xml`;
- replay mode: `allow_oracle_alignment=False`, `authority_mode="source_text_only"`,
  archive-backed `UKReplayPipeline.compile_ops_for_statute`, and the normal
  `replay_uk_ops` seam with receipt, mutation-event, adjudication, and positional
  apply-outcome sinks.

The bounded commands were:

```text
LAWVM_CANONICAL_DATA_ROOT=<canonical-lawvm-root> \
  UV_CACHE_DIR=/tmp/uv-cache uv run pytest \
  tests/test_uk_source_anchor.py -q

LAWVM_CANONICAL_DATA_ROOT=<canonical-lawvm-root> \
  UV_CACHE_DIR=/tmp/uv-cache uv run pytest \
  tests/test_uk_write_receipts.py tests/test_uk_effect_witness_surface.py \
  tests/test_uk_effect_accounting.py -q
```

The first run passed 8 tests in 36.35s; the receipt/effect runs passed 28
tests. The source-anchor suite proves byte re-verification and grounding
neutrality, but it does not by itself prove an apply-owned source-to-receipt
relation.

## Production census

The archive-backed run for `ukpga/1978/30` produced:

| carrier | result |
|---|---:|
| loaded effect rows | 257 |
| compiled operations | 111 |
| preparation accepted / rejected | 111 / 0 |
| operations with a typed byte anchor | 43 |
| operations whose `group_id` exactly matched an archive effect id | 111 |
| landed apply outcomes | 67 |
| no-write outcomes | 44 |
| write receipts | 67 |
| mutation events | 67 |
| replay adjudications | 87 |

The source-effect owner also exposes the following read-only roots:

```text
source_effect_id_root  = sha256:e912a7807d1d7b066363b34a21705b3022e2fe1f679fe3f69c907e91e942b1fa
source_effect_rows_root = sha256:a0a0c2434564a6a6dc4478e244367fb6cc99b954964119b3ebaaf5ba121da702
qualification_report_root = sha256:28ce228e82c0e3bb768792b7cee8e474c8819fc266888013537510759a71f59e
```

The source owner reports 256 applied rows, zero metadata-only rows, and zero
missing effect ids. Those roots commit effect-row evidence only; they are not
an apply-state or source-history head and are not currently bound into a
receipt/actual-operation identity.

Replay changed the structural body root from
`9b5842ad6727843c13bcaed2bf165af4874803b3e5db6579a8e2fe1391d8f8e3` to
`cab40d5603304493b6ab003f1ca2e42ae790e875974ec0b314ab9c469c252660`.
The run used no oracle alignment, so this delta is a replay observation rather
than an oracle-authorized result.

## Witness A — landed operation

The first bounded landed witness was:

| field | value |
|---|---|
| operation/effect id | `key-61b275bd46eec7b3bcca117ab365a3fc` |
| operation index | `5` |
| action / target | `insert` / `section:23a` |
| source artifact | `ukpga/1998/46` |
| source anchor | offset `1460889`, length `203`, quote hash `sha256:70c12799afcfc228cd63b1a9b1a198490e04bac90ca3b34b46247e2b05ffc8cb` |
| effect row | `added`, affected `ukpga/1978/30` `s. 23A`, affecting `ukpga/1998/46` `s. 125 Sch. 8 para. 16(2)` |
| mutation event | `inserted_node`, resolved path `lawvm_root/body/section:23a` |
| receipt | exact `op_id`; bound and landed path `lawvm_root/body/section:23a`; pre hash `""`; post hash `20392163289c0cdc2672be5c1f0c8e6baaf8f90db5e610acdcf4a51040864204` |

This is a real landed write with a typed source anchor, a changed-path event,
and apply-owned pre/post hashes. The receipt is exact-keyed by `op_id`, not by
an ordinal or an `op_id` prefix.

## Witness B — no-write/rejected operation

The first bounded anchored no-write witness was:

| field | value |
|---|---|
| operation/effect id | `key-a697998400fb48632eb65388d1fd899e` |
| operation index | `6` |
| action / target | `text_patch` / `@supplements schedule:1` |
| source artifact | `ukpga/1998/46` |
| source anchor | offset `1461402`, length `114`, quote hash `sha256:38b130c5787b821113577914145afea88e5c3ccc7fedcdd0bbadb28163e02617` |
| effect row | `words added`, affected `ukpga/1978/30` `Sch. 1`, affecting `ukpga/1998/46` `s. 125 Sch. 8 para. 16(3)` |
| apply outcome | `False`; no receipt and no mutation event |
| typed terminal | `uk_replay_text_patch_preimage_drift_multi_prior_same_target`, blocking; the terminal retains the target, preimage, replacement, and prior same-target operation ids |

This is a real no-write terminal, not a silently dropped operation. It is
useful negative evidence, but it is currently exposed as an adjudication plus
the positional `applied_op_outcomes` lane; it is not yet a single independently
committed batch terminal that also carries the source/effect crosswalk.

## Why R9a remains blocked

1. **The current relation is producer-composed.** `group_id` is read as the
   effect id by `effect_witness_attribution.py`, and the UK effect accounting
   helper first prefers the producer-side witness sidecar before falling back
   to an `op_id` prefix. The real run had exact `group_id == effect_id` for all
   111 operations, which is good evidence, but no independent owner recomputes
   and commits the relation from the archived effect row, source anchor, and
   actual apply result.
2. **The source anchor stops at the operation.** `LegalOperation.source` carries
   the byte anchor and the anchor suite re-verifies it. The production receipt
   constructor currently returns `WriteReceipt` with operation id, paths, and
   hashes but does not carry `op.source.source_anchor` (see
   `src/lawvm/uk_legislation/uk_write_receipts.py`, receipt construction). A
   consumer therefore has to join the receipt back to the producer operation;
   that is not an apply-owned source-to-actual commitment.
3. **The source-effect roots are not apply roots.** The two effect roots above
   are useful evidence-only source facts. They do not commit the selected
   operation multiset, actual outcome positions, receipt rows, or before/after
   roots. The existing `UKEffectWitnessAttributionRecord` is explicitly a
   read-only attribution surface, not an independent checker.
4. **Batch terminal ownership is split.** `replay_uk_ops` emits adjudications
   and positional outcomes; `replay_uk_ops_conserved` builds the accepted/
   rejected `FilterResult`, while its optional receipt lane calls the separate
   single-op `uk_replay_write_receipts` helper. That is not yet one normal
   batch-produced account containing the exact landed receipt or no-write
   terminal for each source/effect member.

These are ownership/identity gaps, not archive absence. Do not “fix” them with
an ordinal join, `op_id` prefix, oracle text, or a second apply kernel.

## R9b reopening contract

R9b may reopen only after a narrowly owned seam packet provides:

1. an apply-bound, recomputable source/effect/operation crosswalk keyed by
   stable typed identities (not display ids, ordinals, or prefixes), with a
   source-anchor byte re-verification witness;
2. one normal conserved batch result that retains every operation as landed
   receipt or typed no-write/rejected/exception terminal;
3. receipt/terminal linkage to the apply-owned before/after roots and mutation
   boundary, including the no-write disposition;
4. independent falsifiers for operation/receipt swap, source-anchor swap,
   foreign roots, duplicate/missing terminals, changed paths, oracle changes,
   and unsupported operation families;
5. sink-on/off replay parity proving no legal-state or receipt-side effect.

Until then, keep the existing UK effect-accounting and witness-attribution
surfaces observation-only, and keep R9b conditional with no positive adapter
result.
